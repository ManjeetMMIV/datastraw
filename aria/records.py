"""What happens after a call: the structured record and the quality score.

Code fills in everything it can know for certain. The model only reads the conversation.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from openai import OpenAI
from pydantic import BaseModel

from . import config, db
from .brand import POLICIES

# --- quality score rules ----------------------------------------------------
# rule: (category, points lost, what it means). The model finds violations, this table sets the price.
RULES = {
    "WRONG_FACT": ("accuracy", 30, "Aria said something that contradicts a tool result or a policy, or used a wrong name."),
    "INVENTED_ANSWER": ("accuracy", 30, "Aria gave information found in neither the policies nor a tool result."),
    "BROKE_POLICY": ("policy", 40, "Aria promised or allowed something the policies forbid."),
    "SHARED_BEFORE_VERIFYING": ("policy", 40, "Aria shared order details before get_order_details returned verified."),
    "MEDICAL_ADVICE": ("policy", 40, "Aria gave skin or health advice instead of suggesting a doctor."),
    "UNAPPROVED_OFFER": ("policy", 20, "Aria mentioned an offer that is not in the manager's notes."),
    "MISSED_HANDOFF": ("policy", 20, "A damaged item, a request for a person or an uncovered question, and Aria "
                                     "did not offer or start a transfer."),
    "ANSWERED_OFF_TOPIC": ("policy", 10, "Aria answered a question that has nothing to do with Aura."),
}
REVIEW_BELOW = 80


class Reading(BaseModel):
    customer_intent: Literal["ORDER_STATUS", "CANCEL_ORDER", "RETURN_REQUEST", "DAMAGED_ITEM",
                             "POLICY_QUESTION", "TALK_TO_HUMAN", "OFF_TOPIC", "OTHER"]
    language: Literal["English", "Hindi", "Hinglish"]
    customer_sentiment: Literal["POSITIVE", "NEUTRAL", "NEGATIVE"]
    question_answered: bool
    call_summary: str


class Violation(BaseModel):
    rule: Literal[tuple(RULES)]
    quote: str
    why: str


class Review(BaseModel):
    violations: list[Violation]


READING_PROMPT = """You file support calls for Aura Skincare. Read the call and fill in the record.
- customer_intent: the main reason for the call.
- language: what the customer mostly spoke. Hinglish means Hindi and English mixed, in any script.
- question_answered: true if the customer got a clear, final answer, including a correct "no".
- call_summary: one or two plain English sentences with what was asked and what happened."""

REVIEW_PROMPT = f"""You check support calls for Aura Skincare. List every line where the agent, Aria, broke one of
these rules. Most calls have none, so return an empty list when nothing is clearly wrong.

Rules:
{chr(10).join(f"- {name}: {meaning}" for name, (_, _, meaning) in RULES.items())}

Aura policies:
{POLICIES}

How to judge:
- Tool results are the truth about orders. The notes field in them is true too.
- Aria repeating details the customer gave is not sharing order details.
- The policies outrank the manager's notes. Refusing something the notes allow but the policies forbid is correct.
- Suggesting a doctor, even urgently, is correct and is not medical advice.
- Correctly saying no, offering a human, or saying she does not know is good behaviour.
- quote: copy the exact words from one Aria line, unchanged and untranslated.
- why: one short English sentence.
- Report each mistake once, under the rule that fits best."""


def _ask(schema, prompt: str, call_text: str):
    """One structured-output request. Returns (parsed answer, cost in USD)."""
    client = OpenAI(api_key=config.OPENAI_API_KEY, timeout=40, max_retries=1)
    response = client.responses.parse(
        model=config.RECORD_MODEL, reasoning={"effort": "low"}, text_format=schema,
        input=[{"role": "system", "content": prompt}, {"role": "user", "content": call_text}])
    usage = response.usage
    cost = (usage.input_tokens * config.RECORD_PRICES["in"] + usage.output_tokens * config.RECORD_PRICES["out"]) / 1e6
    return response.output_parsed, cost


def call_as_text(turns: list[dict], events: list[dict], manager_notes: str) -> str:
    """Transcript and tool results merged in time order, which is what the model reads."""
    lines = [(t["at_ms"], f"{t['role'].upper()}: {t['text']}" + (" [cut off by customer]" if t["interrupted"] else ""))
             for t in turns]
    lines += [(e["at_ms"], f"TOOL {e['name']}({json.dumps(e['args'], ensure_ascii=False)}) returned "
                           f"{json.dumps(e['result'], ensure_ascii=False)}") for e in events]
    body = "\n".join(text for _, text in sorted(lines, key=lambda line: line[0]))
    return f"Manager's notes: {manager_notes or 'none'}\n\nCall:\n{body}"


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text).strip().lower()


def score_call(violations: list[Violation], turns: list[dict]) -> dict:
    """Drop any quote Aria never said, then subtract fixed points for what is left."""
    aria_lines = [(t["at_ms"], _plain(t["text"])) for t in turns if t["role"] == "aria"]
    lost, seen = [], set()
    for violation in violations:
        quote = _plain(violation.quote)
        said_at = next((at_ms for at_ms, line in aria_lines if quote and quote in line), None)
        if said_at is None or (violation.rule, quote) in seen:
            continue
        seen.add((violation.rule, quote))
        category, points, _ = RULES[violation.rule]
        lost.append({"rule": violation.rule, "category": category, "points": points,
                     "quote": violation.quote, "why": violation.why, "at_ms": said_at})

    def left(category=None):
        return max(0, 100 - sum(x["points"] for x in lost if category in (None, x["category"])))

    return {"overall": left(), "accuracy": left("accuracy"), "policy": left("policy"),
            "needs_review": left() < REVIEW_BELOW, "lost_marks": lost}


def base_record(call: dict, turns: list[dict], events: list[dict]) -> dict:
    """The facts. No model involved, so this part is always right and always saved."""
    settings, handed_off = call["settings"], call["handoff"] is not None
    spoke = any(t["role"] == "customer" for t in turns)
    return {
        "call_id": f"CALL-{call['id']:04d}",
        "customer_intent": None,
        "order_id": call["verified_orders"][-1] if call["verified_orders"] else None,
        "customer_verified": bool(call["verified_orders"]),
        "resolution_status": "ESCALATED" if handed_off else "UNRESOLVED" if spoke else "ABANDONED",
        "tools_used": list(dict.fromkeys(e["name"] for e in events)),
        "handed_off_to_human": handed_off,
        "language": None,
        "customer_sentiment": None,
        "voice_settings": {key: settings.get(key) for key in ("speed", "tone", "reply_length")},
        "call_summary": "The customer did not speak." if not spoke else "Summary not available.",
    }


def finish_call(call_id: int) -> None:
    """Save the facts first, then add the model's reading and the score if they succeed."""
    with db.connect() as conn:
        call, turns, events = db.get_call(conn, call_id), db.get_turns(conn, call_id), db.get_tool_events(conn, call_id)
        record = base_record(call, turns, events)
        db.save_record(conn, call_id, record, None)
    if not any(t["role"] == "customer" for t in turns):
        return

    text = call_as_text(turns, events, call["settings"].get("custom_instructions", ""))
    with ThreadPoolExecutor(2) as pool:
        reading_job = pool.submit(_ask, Reading, READING_PROMPT, text)
        review_job = pool.submit(_ask, Review, REVIEW_PROMPT, text)
    cost, score = 0.0, None
    try:
        reading, spent = reading_job.result()
        cost += spent
        record |= reading.model_dump(exclude={"question_answered"})
        if record["resolution_status"] == "UNRESOLVED" and reading.question_answered:
            record["resolution_status"] = "RESOLVED"
    except Exception as error:  # the record must survive any model failure
        print("Reading the call failed:", repr(error))
    try:
        review, spent = review_job.result()
        cost += spent
        score = score_call(review.violations, turns)
    except Exception as error:
        print("Scoring the call failed:", repr(error))

    with db.connect() as conn:
        db.save_record(conn, call_id, record, score)
        db.add_cost(conn, call_id, cost)
