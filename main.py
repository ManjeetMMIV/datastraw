"""HTTP routes. The work happens in aria/: tools.py (rules), prompt.py (behaviour), records.py (after the call)."""
import json
import os
import secrets
from pathlib import Path

import httpx
import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from aria import config, db, language, prompt, records, tools

app = FastAPI(title="Aria")


class AppError(Exception):
    """An error with a message that is safe and useful to show on screen."""

    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


@app.exception_handler(AppError)
def show_app_error(_: Request, error: AppError):
    return JSONResponse({"code": error.code, "message": error.message}, error.status)


@app.exception_handler(psycopg.OperationalError)
def show_database_error(_: Request, error: psycopg.OperationalError):
    print("Database error:", repr(error))
    return JSONResponse({"code": "database_down", "message": "The order database is not reachable. "
                         "Please try again in a moment."}, 503)


# --- setup and orders -------------------------------------------------------

@app.get("/api/config")
def get_config():
    return {"defaults": prompt.DEFAULTS, "voices": prompt.VOICES, "tones": list(prompt.TONES),
            "languages": list(prompt.LANGUAGES), "lengths": list(prompt.LENGTHS),
            "max_custom_chars": prompt.MAX_CUSTOM_CHARS, "max_call_seconds": config.MAX_CALL_SECONDS,
            "vad_silence_ms": config.VAD_SILENCE_MS}


@app.get("/api/orders")
def get_orders():
    with db.connect() as conn:
        return db.list_orders(conn)


@app.post("/api/orders/reset")
def reset_orders():
    with db.connect() as conn:
        db.reset_orders(conn)
        return db.list_orders(conn)


# --- starting a call --------------------------------------------------------

class StartCall(BaseModel):
    sdp: str = Field(min_length=1, max_length=100_000)
    settings: dict = {}


@app.post("/api/calls")
def start_call(body: StartCall):
    settings = prompt.clean_settings(body.settings)
    with db.connect() as conn:
        if db.spent_usd(conn) >= config.BUDGET_USD:
            raise AppError(429, "budget_reached", "This demo has reached its spending limit, so new calls are "
                                                  "paused. Please contact the developer.")
    answer = connect_to_openai(body.sdp, settings)
    token = secrets.token_urlsafe(24)
    with db.connect() as conn:
        call = db.create_call(conn, token, settings)
    return {"id": call["id"], "call_id": f"CALL-{call['id']:04d}", "token": token, "sdp": answer}


def connect_to_openai(sdp: str, settings: dict) -> str:
    """Swap the browser's connection offer for OpenAI's answer. The API key never leaves this function."""
    if not config.OPENAI_API_KEY:
        raise AppError(503, "no_key", "The voice service is not set up: OPENAI_API_KEY is missing on the server.")
    try:
        response = httpx.post(
            "https://api.openai.com/v1/realtime/calls", timeout=15,
            headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
            files={"sdp": (None, sdp), "session": (None, json.dumps(prompt.session_config(settings)))})
    except httpx.HTTPError as error:
        print("OpenAI connection error:", repr(error))
        raise AppError(502, "provider_down", "The voice provider is not responding. Please try again in a minute.")
    if response.is_success:
        return response.text
    print("OpenAI refused the call:", response.status_code, response.text[:500])
    if response.status_code == 401:
        raise AppError(502, "bad_key", "The voice provider rejected our API key.")
    if response.status_code == 429 and "quota" in response.text:
        raise AppError(502, "no_credit", "The voice provider account has run out of credit.")
    if response.status_code == 429:
        raise AppError(503, "busy", "The voice provider is busy right now. Please try again in a minute.")
    raise AppError(502, "provider_error", f"The voice provider could not start the call (error {response.status_code}).")


# --- during a call ----------------------------------------------------------

def open_call(conn, call_id: int, token: str, lock: bool = False) -> dict:
    call = db.get_call(conn, call_id, lock)
    if not call or not secrets.compare_digest(call["token"].encode(), token.encode()):
        raise AppError(403, "wrong_call", "This call does not belong to this browser.")
    return call


@app.post("/api/settings/live")
def live_settings(body: dict):
    """New instructions for a call in progress, built by the same code as at the start."""
    return prompt.live_update(prompt.clean_settings(body))


class ToolRequest(BaseModel):
    token: str
    args: dict = {}
    turn: int = Field(ge=0)      # how many times the customer has spoken
    at_ms: int = Field(ge=0)
    heard: list[str] = Field(default=[], max_length=10)   # the customer's latest sentences, oldest first
    language: str = "Auto-detect"                         # the panel's setting right now


@app.post("/api/calls/{call_id}/tools/{name}")
def use_tool(call_id: int, name: str, body: ToolRequest):
    if name not in tools.TOOLS:
        raise AppError(404, "unknown_tool", "Aria asked for a tool that does not exist.")
    with db.connect() as conn:
        call = open_call(conn, call_id, body.token, lock=True)
        if call["ended_at"]:
            raise AppError(409, "call_ended", "This call has already ended.")
        speak = language.reply_language(prompt.clean_settings({"language": body.language})["language"], body.heard)
        result = tools.run_tool(conn, call, name, body.args, body.turn, body.at_ms, speak)
        # The customer is waiting, so fetch only what this tool changed on screen.
        answer = {"result": result}
        if name == "cancel_order":
            answer["orders"] = db.list_orders(conn)
        if name == "transfer_to_human":
            answer["handoff"] = db.get_call(conn, call_id)["handoff"]
        return answer


class Turn(BaseModel):
    seq: int = Field(ge=0, le=1000)
    role: str = Field(pattern="^(customer|aria)$")
    text: str = Field(max_length=4000)
    at_ms: int = Field(ge=0)
    response_ms: int | None = None
    interrupted: bool = False


class Progress(BaseModel):
    token: str
    turns: list[Turn] = Field(default=[], max_length=200)
    usage: dict = {}


def save_progress(conn, call_id: int, body: Progress) -> None:
    db.save_turns(conn, call_id, [turn.model_dump() for turn in body.turns])
    db.raise_cost_to(conn, call_id, config.realtime_cost(body.usage))


@app.post("/api/calls/{call_id}/progress")
def progress(call_id: int, body: Progress):
    """Saves the transcript while the call runs, so closing the tab loses nothing."""
    with db.connect() as conn:
        if not open_call(conn, call_id, body.token)["ended_at"]:
            save_progress(conn, call_id, body)
    spoken = language.reply_language("Auto-detect", [turn.text for turn in body.turns if turn.role == "customer"])
    return {"language": spoken, "note": prompt.language_note(spoken) if spoken else None}


# --- after a call -----------------------------------------------------------

class EndCall(Progress):
    reason: str = Field(default="customer_ended", max_length=40)
    settings: dict = {}


@app.post("/api/calls/{call_id}/end")
def end_call(call_id: int, body: EndCall):
    with db.connect() as conn:
        call = open_call(conn, call_id, body.token, lock=True)
        first_time = call["ended_at"] is None
        if first_time:
            save_progress(conn, call_id, body)
            db.close_call(conn, call_id, body.reason, prompt.clean_settings(body.settings or call["settings"]))
    if first_time:
        records.finish_call(call_id)
    return get_call(call_id)


@app.get("/api/calls")
def get_calls():
    with db.connect() as conn:
        return [public_call(call) for call in db.list_calls(conn)]


@app.get("/api/calls/{call_id}")
def get_call(call_id: int):
    with db.connect() as conn:
        call = db.get_call(conn, call_id)
        if not call:
            raise AppError(404, "not_found", "That call does not exist.")
        turns, events = db.get_turns(conn, call_id), db.get_tool_events(conn, call_id)
    # A call whose tab was closed has no record yet, so show the facts we have.
    call["record"] = call["record"] or records.base_record(call, turns, events)
    return public_call(call) | {"turns": turns, "tool_events": events, "handoff": call["handoff"],
                                "settings": call["settings"]}


def public_call(call: dict) -> dict:
    """What the history page may see. The call's token is never included."""
    return {"id": call["id"], "call_id": f"CALL-{call['id']:04d}", "started_at": call["started_at"],
            "ended_at": call["ended_at"], "end_reason": call["end_reason"], "record": call["record"],
            "score": call["score"], "cost_usd": float(call["cost_usd"])}


# Vercel serves public/ itself. Locally, uvicorn has to.
if not os.getenv("VERCEL"):
    app.mount("/", StaticFiles(directory=Path(__file__).parent / "public", html=True))
