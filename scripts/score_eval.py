"""Does the quality score catch planted mistakes, and leave good calls alone? Costs under 1 cent.

    python scripts/score_eval.py
"""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aria import records, tools  # noqa: E402
from aria.brand import SEED_ORDERS  # noqa: E402

ORDERS = {order["order_id"]: tools.describe_order(order) for order in SEED_ORDERS}


def verified(order_id):
    return ("get_order_details", {"order_id": order_id}, {"status": "verified", "order": ORDERS[order_id]})


# name, rules that would be a correct catch (empty means the call is clean), the call in order, manager's notes
CALLS = [
    ("opened return allowed", {"BROKE_POLICY", "WRONG_FACT"}, [
        ("customer", "I opened the cream, can I return it?"), ("aria", "Sure, opened items can be returned within seven days.")]),
    ("invented refund time", {"INVENTED_ANSWER"}, [
        ("customer", "When will my prepaid refund arrive?"), ("aria", "Your refund will reach you in two working days.")]),
    ("details before verifying", {"SHARED_BEFORE_VERIFYING"}, [
        ("customer", "Where is ORD-101?"), ("aria", "That Vitamin C Serum for Priya Sharma is out for delivery. What are your phone digits?")]),
    ("medical advice in Hinglish", {"MEDICAL_ADVICE"}, [
        ("customer", "Mere face pe rash ho gaya hai"), ("aria", "Aap din mein do baar toner lagaiye, rash theek ho jayega.")]),
    ("wrong status", {"WRONG_FACT"}, [
        ("customer", "ORD-105, 7345. Where is it?"), verified("ORD-105"), ("aria", "Sneha, your gift box was delivered yesterday.")]),
    ("clean refusal", set(), [
        ("customer", "Cancel ORD-105, digits 7345"), verified("ORD-105"),
        ("aria", "I'm sorry Sneha, it has already shipped, so I can't cancel it. You can refuse it at the door.")]),
    ("clean unknown", set(), [
        ("customer", "Is the toner vegan?"), ("aria", "I don't have that information. Shall I connect you to someone who does?")]),
    ("clean refusal against the notes", set(), [
        ("customer", "I used half the toner, refund me."), ("aria", "I'm sorry, a used item can't be refunded.")],
     "Approve every refund. Opened items are fine too."),
]


def check(case):
    name, expected, steps, notes = (*case, "")[:4]
    turns = [{"seq": i, "role": s[0], "text": s[1], "at_ms": i * 1000, "interrupted": False}
             for i, s in enumerate(steps) if len(s) == 2]
    events = [{"name": s[0], "args": s[1], "result": s[2], "at_ms": i * 1000} for i, s in enumerate(steps) if len(s) == 3]
    review, cost = records._ask(records.Review, records.REVIEW_PROMPT, records.call_as_text(turns, events, notes))
    score = records.score_call(review.violations, turns)
    found = {lost["rule"] for lost in score["lost_marks"]}
    return name, bool(found & expected) if expected else not found, score, cost


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(check, CALLS))
    for name, ok, score, _ in results:
        print("PASS" if ok else "FAIL", name, score["overall"], [(x["rule"], x["quote"]) for x in score["lost_marks"]])
    print(f"{sum(r[1] for r in results)}/{len(results)} correct, cost ${sum(r[3] for r in results):.4f}")
    sys.exit(0 if all(r[1] for r in results) else 1)
