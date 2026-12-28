"""The routes, with OpenAI replaced by a fake. Free to run. Uses the database in DATABASE_URL."""
import httpx
import pytest
from fastapi.testclient import TestClient

import main
from aria import config, db, records
from aria.brand import SEED_ORDERS

pytestmark = pytest.mark.skipif(not config.DATABASE_URL, reason="DATABASE_URL is not set")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "sk-test-secret")
    monkeypatch.setattr(config, "BUDGET_USD", 1e9)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(201, text="answer-sdp"))

    def no_model(*_):
        raise RuntimeError("model is down")
    monkeypatch.setattr(records, "_ask", no_model)
    return TestClient(main.app)


def start(client, **settings):
    return client.post("/api/calls", json={"sdp": "offer", "settings": settings}).json()


def test_a_whole_cancellation_call(client):
    call = start(client, tone="Empathetic")
    assert call["sdp"] == "answer-sdp"

    def tool(name, turn, **args):
        body = {"token": call["token"], "args": args, "turn": turn, "at_ms": turn * 1000}
        return client.post(f"/api/calls/{call['id']}/tools/{name}", json=body).json()

    assert tool("get_order_details", 1, order_id="103", phone_last4="1177")["result"]["status"] == "verified"
    assert tool("cancel_order", 1, order_id="103")["result"]["status"] == "confirmation_required"
    done = tool("cancel_order", 2, order_id="103")
    assert done["result"]["status"] == "cancelled"
    assert next(o for o in done["orders"] if o["order_id"] == "ORD-103")["status"] == "Cancelled"

    turns = [{"seq": 0, "role": "customer", "text": "Cancel 103", "at_ms": 500},
             {"seq": 1, "role": "aria", "text": "It is cancelled.", "at_ms": 2500, "response_ms": 900}]
    saved = client.post(f"/api/calls/{call['id']}/end", json={
        "token": call["token"], "turns": turns, "usage": {"audio_out": 1000}, "settings": {"tone": "Formal"}}).json()
    # The model is down in this test, and the facts are still saved.
    assert saved["record"]["order_id"] == "ORD-103" and saved["record"]["customer_verified"]
    assert saved["record"]["voice_settings"]["tone"] == "Formal" and saved["score"] is None
    assert saved["cost_usd"] == pytest.approx(0.02)

    assert list(saved["record"]) == ["call_id", "customer_intent", "order_id", "customer_verified", "resolution_status",
                                     "tools_used", "handed_off_to_human", "language", "customer_sentiment",
                                     "voice_settings", "call_summary"]  # same order as the brief

    listed = next(c for c in client.get("/api/calls").json() if c["id"] == call["id"])
    opened = client.get(f"/api/calls/{call['id']}").json()
    assert listed["record"] == opened["record"] and len(opened["turns"]) == 2 and len(opened["tool_events"]) == 3
    assert call["token"] not in str(opened) + str(listed)

    assert client.post("/api/orders/reset").json() == SEED_ORDERS


def test_the_server_tells_the_browser_when_the_customer_switches_language(client):
    call = start(client)
    turns = [{"seq": 0, "role": "customer", "text": "Mera order kahan hai", "at_ms": 0}]
    answer = client.post(f"/api/calls/{call['id']}/progress", json={"token": call["token"], "turns": turns}).json()
    assert answer["language"] == "Hinglish" and "Hinglish" in answer["note"]
    body = {"token": call["token"], "args": {"order_id": "103", "phone_last4": "1177"}, "turn": 1, "at_ms": 0}
    use = lambda **extra: client.post(f"/api/calls/{call['id']}/tools/get_order_details", json=body | extra).json()["result"]
    assert "Hinglish" in use(heard=["Mera order kahan hai"])["language"]
    assert "in English" in use(heard=["Mera order kahan hai"], language="English")["language"]


def test_another_browser_cannot_use_the_call(client):
    call = start(client)
    body = {"token": "guess", "args": {}, "turn": 1, "at_ms": 0}
    assert client.post(f"/api/calls/{call['id']}/tools/get_order_details", json=body).status_code == 403
    assert client.post(f"/api/calls/{call['id']}/end", json={"token": "guess"}).status_code == 403


def test_tools_stop_working_after_the_call(client):
    call = start(client)
    client.post(f"/api/calls/{call['id']}/end", json={"token": call["token"]})
    body = {"token": call["token"], "args": {}, "turn": 1, "at_ms": 0}
    assert client.post(f"/api/calls/{call['id']}/tools/cancel_order", json=body).status_code == 409


@pytest.mark.parametrize("reply, code", [
    (httpx.Response(401, text="bad key"), "bad_key"),
    (httpx.Response(429, text='{"error":{"code":"insufficient_quota"}}'), "no_credit"),
    (httpx.Response(429, text="slow down"), "busy"),
    (httpx.Response(500, text="oops"), "provider_error"),
    (httpx.ConnectTimeout("timeout"), "provider_down"),
])
def test_provider_problems_become_clear_messages(client, monkeypatch, reply, code):
    def fake_post(*_, **__):
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(httpx, "post", fake_post)
    answer = client.post("/api/calls", json={"sdp": "offer"})
    assert answer.json()["code"] == code and answer.json()["message"] and "sk-test" not in answer.text


def test_budget_stops_new_calls_before_openai_is_contacted(client, monkeypatch):
    monkeypatch.setattr(config, "BUDGET_USD", 0)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("OpenAI was contacted"))
    assert client.post("/api/calls", json={"sdp": "offer"}).json()["code"] == "budget_reached"


def test_database_down_is_a_clear_message(client, monkeypatch):
    def broken():
        raise db.psycopg.OperationalError("no route to host")
    with monkeypatch.context() as patch:
        patch.setattr(db, "connect", broken)
        answer = client.get("/api/orders")
    assert answer.status_code == 503 and answer.json()["code"] == "database_down"
