"""The order rules, tested against a real Postgres. No OpenAI calls, so these are free.

Each test runs in one transaction that is rolled back, so tests cannot affect each other.
"""
import pytest

from aria import config, db, tools
from aria.brand import SEED_ORDERS

pytestmark = pytest.mark.skipif(not config.DATABASE_URL, reason="DATABASE_URL is not set")
PHONES = {order["order_id"]: order["phone_last4"] for order in SEED_ORDERS}


@pytest.fixture
def conn():
    connection = db.connect()
    yield connection
    connection.rollback()
    connection.close()


class Caller:
    """A pretend call: say() is the customer speaking, use() is Aria using a tool."""

    def __init__(self, conn):
        self.conn, self.turn = conn, 0
        self.id = db.create_call(conn, "test-token", {})["id"]

    def say(self):
        self.turn += 1
        return self

    def use(self, name, **args):
        return tools.run_tool(self.conn, db.get_call(self.conn, self.id), name, args, self.turn, 0)

    def verify(self, order_id):
        return self.use("get_order_details", order_id=order_id, phone_last4=PHONES[order_id])


@pytest.fixture
def caller(conn):
    return Caller(conn).say()


@pytest.mark.parametrize("spoken", ["ORD-103", "ord 103", "103", "Order number 1 0 3", " ORD-103. "])
def test_messy_order_ids_are_understood(caller, spoken):
    assert caller.use("get_order_details", order_id=spoken, phone_last4="11 77")["status"] == "verified"


@pytest.mark.parametrize("order_id, phone", [("", "1177"), (None, None), ("ORD-103", ""), ("abc", "12"), ("10345", "1177")])
def test_missing_or_garbled_input_asks_again(caller, order_id, phone):
    result = caller.use("get_order_details", order_id=order_id, phone_last4=phone)
    assert result["status"] == "need_info" and "order" not in result


def test_wrong_id_and_wrong_digits_look_the_same(caller):
    wrong_digits = caller.use("get_order_details", order_id="ORD-103", phone_last4="9999")
    wrong_id = caller.use("get_order_details", order_id="ORD-999", phone_last4="1177")
    assert wrong_digits == wrong_id and wrong_id["status"] == "no_match"


def test_guessing_is_locked_after_five_failures(caller):
    for _ in range(tools.MAX_FAILED_CHECKS):
        caller.use("get_order_details", order_id="ORD-103", phone_last4="0000")
    assert caller.verify("ORD-103")["status"] == "too_many_attempts"


def test_cancel_needs_verification_first(caller):
    assert caller.use("cancel_order", order_id="ORD-103")["status"] == "not_verified"
    caller.verify("ORD-101")  # verifying one order gives no rights over another
    assert caller.use("cancel_order", order_id="ORD-103")["status"] == "not_verified"


def test_cancel_only_after_the_customer_answers(conn, caller):
    caller.verify("ORD-103")
    assert caller.use("cancel_order", order_id="ORD-103")["status"] == "confirmation_required"
    # The model tries again without the customer saying anything.
    assert caller.use("cancel_order", order_id="ORD-103")["status"] == "confirmation_required"
    assert db.get_order(conn, "ORD-103")["status"] == "Processing"

    assert caller.say().use("cancel_order", order_id="ORD-103")["status"] == "cancelled"
    assert db.get_order(conn, "ORD-103")["status"] == "Cancelled"
    # The next caller sees the real result, and a second cancel is refused.
    assert Caller(conn).say().verify("ORD-103")["order"]["status"] == "Cancelled"
    assert caller.say().use("cancel_order", order_id="ORD-103")["status"] == "refused"


def test_an_old_question_does_not_count_as_confirmation(caller):
    caller.verify("ORD-103")
    caller.use("cancel_order", order_id="ORD-103")
    caller.say().say().say()  # the conversation moved on
    assert caller.use("cancel_order", order_id="ORD-103")["status"] == "confirmation_required"


@pytest.mark.parametrize("order_id", [o["order_id"] for o in SEED_ORDERS if o["status"] != "Processing"])
def test_orders_past_processing_are_never_cancelled(conn, caller, order_id):
    before = db.get_order(conn, order_id)
    caller.verify(order_id)
    assert caller.use("cancel_order", order_id=order_id)["status"] == "refused"
    assert caller.say().use("cancel_order", order_id=order_id)["status"] == "refused"
    assert db.get_order(conn, order_id) == before


def test_policy_windows(caller):
    windows = {oid: caller.verify(oid)["order"] for oid in PHONES}
    assert [o for o, d in windows.items() if d["return_window_open"]] == ["ORD-104", "ORD-106"]
    assert [o for o, d in windows.items() if d["damage_window_open"]] == ["ORD-106"]
    assert [o for o, d in windows.items() if "at the door" in d["if_asked"]["cancel"]] == ["ORD-101", "ORD-105"]
    assert [o for o, d in windows.items() if d["if_asked"]["cancel"].startswith("Allowed")] == ["ORD-103"]
    assert "48 hours" in windows["ORD-104"]["if_asked"]["damage"] and "14 days" in windows["ORD-102"]["if_asked"]["return"]


def test_results_name_the_reply_language_but_the_log_does_not(conn, caller):
    call = db.get_call(conn, caller.id)
    result = tools.run_tool(conn, call, "get_order_details", {"order_id": "103", "phone_last4": "1177"}, 1, 0, "Hinglish")
    assert "Hinglish" in result["language"] and "language" not in db.get_tool_events(conn, caller.id)[0]["result"]


def test_handoff_uses_the_verified_record_not_the_models_claim(conn, caller):
    caller.use("transfer_to_human", reason="ASKED_FOR_HUMAN", summary="x", customer="Priya", order_id="ORD-101")
    handoff = db.get_call(conn, caller.id)["handoff"]
    assert handoff["customer"] == "Not verified" and handoff["order_id"] is None

    caller.verify("ORD-106")
    caller.use("transfer_to_human", reason="DAMAGED_ITEM", summary="Bottle broken")
    handoff = db.get_call(conn, caller.id)["handoff"]
    assert handoff["customer"] == "Imran Khan" and "Photos" in handoff["policy_note"]


def test_reset_restores_the_original_orders(conn, caller):
    caller.verify("ORD-103")
    caller.use("cancel_order", order_id="ORD-103")
    caller.say().use("cancel_order", order_id="ORD-103")
    db.reset_orders(conn)
    assert db.list_orders(conn) == SEED_ORDERS


def test_budget_counts_reported_cost_and_charges_silent_calls_by_the_minute(conn):
    start = db.spent_usd(conn)
    reported, silent = Caller(conn), Caller(conn)
    db.raise_cost_to(conn, reported.id, 0.05)
    db.raise_cost_to(conn, reported.id, 0.01)  # a lower total cannot reduce the bill
    conn.execute("UPDATE calls SET started_at = now() - interval '1 hour' WHERE id = %s", (silent.id,))
    longest = config.MAX_CALL_SECONDS / 60 * config.FALLBACK_USD_PER_MINUTE
    assert db.spent_usd(conn) - start == pytest.approx(0.05 + longest, abs=1e-3)
