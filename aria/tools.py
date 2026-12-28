"""Aria's three tools. The model asks for them, but every rule is decided here.

Each tool takes the open database connection, the call row, the model's arguments and
the number of times the customer has spoken so far. It returns a dict the model reads.
"""
import re

from psycopg.types.json import Jsonb

from . import db
from .brand import DAMAGE_WINDOW_DAYS, RETURN_WINDOW_DAYS

MAX_FAILED_CHECKS = 5
CONFIRM_WITHIN_TURNS = 2   # a "yes" counts only if it comes right after the question


def clean_order_id(value) -> str | None:
    """'103', 'ORD 103' and 'ord-103' all become 'ORD-103'. Anything else is None."""
    digits = re.sub(r"\D", "", str(value or ""))
    return f"ORD-{digits}" if len(digits) == 3 else None


def clean_phone(value) -> str | None:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits if len(digits) == 4 else None


def describe_order(order: dict) -> dict:
    """What Aria may say about a verified order, with the policy answers already worked out."""
    days = order["delivered_days_ago"]
    delivered = order["status"] == "Delivered" and days is not None
    return {
        "order_id": order["order_id"],
        "customer": order["customer"],
        "item": order["item"],
        "value_rupees": order["value_inr"],
        "payment": order["payment"],
        "status": order["status"],
        "notes": order["notes"],
        "return_window_open": delivered and days <= RETURN_WINDOW_DAYS,
        "damage_window_open": delivered and days <= DAMAGE_WINDOW_DAYS,
        "if_asked": {"cancel": _cancel_answer(order["status"]),
                     "return": _return_answer(delivered, days),
                     "damage": _damage_answer(delivered, days)},
    }


def _cancel_answer(status: str) -> str:
    if status == "Processing":
        return "Allowed. Call cancel_order right now, before asking for a yes. It will tell you when to ask."
    if status in ("Shipped", "Out for Delivery"):
        return "Not possible any more. The customer may refuse it at the door."
    return f"Not possible. The order is already {status}."


def _return_answer(delivered: bool, days: int | None) -> str:
    if not delivered:
        return "Does not apply, because it has not been delivered."
    if days > RETURN_WINDOW_DAYS:
        return f"Not possible. It was delivered {days} days ago and the limit is {RETURN_WINDOW_DAYS} days."
    return "Possible only if unopened, unused and in original packaging. Offer a human to arrange it."


def _damage_answer(delivered: bool, days: int | None) -> str:
    if not delivered:
        return "Does not apply, because it has not been delivered."
    if days > DAMAGE_WINDOW_DAYS:
        return ("Too late for a replacement. Tell the customer damage must be reported within 48 hours and this was "
                f"delivered {days} days ago. Promise nothing. Call transfer_to_human right away.")
    return ("In time. Call transfer_to_human right now, without waiting for photos. The person on the other end "
            "collects them.")


def get_order_details(conn, call: dict, args: dict, turn: int) -> dict:
    if call["failed_checks"] >= MAX_FAILED_CHECKS:
        return {"status": "too_many_attempts",
                "next": "Do not try again. Offer to connect the customer to a human."}

    order_id, phone = clean_order_id(args.get("order_id")), clean_phone(args.get("phone_last4"))
    missing = [label for label, value in (("order ID, like ORD-101", order_id),
                                          ("last 4 digits of the phone number", phone)) if not value]
    if missing:
        return {"status": "need_info", "missing": missing, "next": "Ask the customer for what is missing."}

    order = db.get_order(conn, order_id)
    if not order or order["phone_last4"] != phone:
        # Same answer for a wrong ID and wrong digits, so nobody can test which orders exist.
        conn.execute("UPDATE calls SET failed_checks = failed_checks + 1 WHERE id = %s", (call["id"],))
        return {"status": "no_match",
                "next": "Say the order ID and phone digits do not match our records and ask for both "
                        "again. Do not say which one is wrong."}

    # Re-adding moves it to the end, so the last entry is always the order being discussed.
    conn.execute("""UPDATE calls SET verified_orders = array_append(array_remove(verified_orders, %s), %s)
                    WHERE id = %s""", (order_id, order_id, call["id"]))
    return {"status": "verified", "order": describe_order(order)}


def cancel_order(conn, call: dict, args: dict, turn: int) -> dict:
    order_id = clean_order_id(args.get("order_id"))
    if not order_id or order_id not in call["verified_orders"]:
        return {"status": "not_verified",
                "next": "Get the order ID and phone digits and call get_order_details first."}

    order = db.get_order(conn, order_id)
    if not order or order["status"] != "Processing":
        return _refuse_cancel(order)

    # First request: remember the question and make Aria ask it. Nothing is cancelled yet.
    asked_at = call["pending_cancel_turn"] if call["pending_cancel_order"] == order_id else None
    if asked_at is None or turn - asked_at > CONFIRM_WITHIN_TURNS:
        conn.execute("UPDATE calls SET pending_cancel_order = %s, pending_cancel_turn = %s WHERE id = %s",
                     (order_id, turn, call["id"]))
        asked_at = turn
    if turn <= asked_at:
        return {"status": "confirmation_required", "order_id": order_id, "item": order["item"],
                "next": f"Nothing is cancelled yet. Ask the customer one question: do they want you to cancel "
                        f"{order_id}, the {order['item']}? Then wait. Call cancel_order again only after a clear yes."}

    # The status check is inside the UPDATE, so an order that ships right now is still refused.
    done = conn.execute("""UPDATE orders SET status = 'Cancelled', notes = 'Cancelled by customer on a call.'
                           WHERE order_id = %s AND status = 'Processing' RETURNING *""", (order_id,)).fetchone()
    conn.execute("UPDATE calls SET pending_cancel_order = NULL, pending_cancel_turn = NULL WHERE id = %s",
                 (call["id"],))
    if not done:
        return _refuse_cancel(db.get_order(conn, order_id))
    return {"status": "cancelled", "order_id": order_id, "item": order["item"], "payment": order["payment"]}


def _refuse_cancel(order: dict | None) -> dict:
    status = order["status"] if order else "unknown"
    return {"status": "refused", "order_status": status,
            "can_refuse_at_door": status in ("Shipped", "Out for Delivery"),
            "next": "Explain that only orders in Processing can be cancelled."}


HANDOFF_REASONS = {
    "DAMAGED_ITEM": "Item arrived damaged or defective",
    "ASKED_FOR_HUMAN": "Customer asked for a person",
    "NOT_COVERED": "Question not covered by our policies",
    "COULD_NOT_VERIFY": "Caller could not be verified",
}


def transfer_to_human(conn, call: dict, args: dict, turn: int) -> dict:
    # Customer and order come from the verified record, never from what the model says.
    order = db.get_order(conn, call["verified_orders"][-1]) if call["verified_orders"] else None
    reason = args.get("reason") if args.get("reason") in HANDOFF_REASONS else "NOT_COVERED"
    handoff = {
        "customer": order["customer"] if order else "Not verified",
        "order_id": order["order_id"] if order else None,
        "item": order["item"] if order else None,
        "reason": reason,
        "reason_text": HANDOFF_REASONS[reason],
        "summary": str(args.get("summary") or "No summary given.")[:500],
    }
    say_first = ""
    if reason == "DAMAGED_ITEM" and order:
        if describe_order(order)["damage_window_open"]:
            handoff["policy_note"] = "Within the 48-hour window. Photos are needed for a replacement."
            say_first = "Tell the customer to keep photos of the damage ready. "
        else:
            handoff["policy_note"] = "Reported after the 48-hour window. No replacement was promised."
            say_first = "Tell the customer damage must be reported within 48 hours, so you cannot promise a replacement. "
    conn.execute("UPDATE calls SET handoff = %s WHERE id = %s", (Jsonb(handoff), call["id"]))
    return {"status": "connecting",
            "next": say_first + "Tell the customer you are connecting them to a person now, then say goodbye."}


TOOLS = {"get_order_details": get_order_details,
         "cancel_order": cancel_order,
         "transfer_to_human": transfer_to_human}


def run_tool(conn, call: dict, name: str, args: dict, turn: int, at_ms: int) -> dict:
    """Run one tool and log it, so the call record shows exactly what happened."""
    args = dict(args)
    language = args.pop("reply_language", None) or "the customer's language"
    result = TOOLS[name](conn, call, args, turn)
    db.log_tool(conn, call["id"], name, args, result, at_ms)
    # Results are in English, which pulls the model into English. So it names its reply language with every
    # request, and the result repeats that back.
    return result | {"language": f"Say your whole reply in {language}."}
