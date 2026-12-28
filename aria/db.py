"""All SQL lives here, except the cancel rule, which sits with the other rules in tools.py."""
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json, Jsonb

from . import config
from .brand import SEED_ORDERS


def connect() -> psycopg.Connection:
    """One short connection per request. It commits on success and rolls back on error."""
    # prepare_threshold=None because Neon's pooled address does not keep prepared statements.
    return psycopg.connect(config.DATABASE_URL, row_factory=dict_row,
                           connect_timeout=8, prepare_threshold=None)


def create_tables(conn) -> None:
    conn.execute((Path(__file__).parent.parent / "schema.sql").read_text(encoding="utf-8"))


# --- orders ---------------------------------------------------------------

def list_orders(conn) -> list[dict]:
    return conn.execute("SELECT * FROM orders ORDER BY order_id").fetchall()


def get_order(conn, order_id: str) -> dict | None:
    return conn.execute("SELECT * FROM orders WHERE order_id = %s", (order_id,)).fetchone()


def reset_orders(conn) -> None:
    conn.execute("DELETE FROM orders")
    # executemany sends all rows together instead of one network trip per row.
    conn.cursor().executemany(
        """INSERT INTO orders VALUES (%(order_id)s, %(customer)s, %(phone_last4)s, %(item)s,
           %(value_inr)s, %(payment)s, %(status)s, %(notes)s, %(delivered_days_ago)s)""", SEED_ORDERS)


# --- calls ----------------------------------------------------------------

def spent_usd(conn) -> float:
    """Total spend so far. A call that never reported usage is charged by the minute."""
    row = conn.execute(
        """SELECT COALESCE(SUM(CASE WHEN cost_usd > 0 THEN cost_usd ELSE
               LEAST(EXTRACT(EPOCH FROM COALESCE(ended_at, now()) - started_at), %s) / 60 * %s
           END), 0) AS total FROM calls""",
        (config.MAX_CALL_SECONDS, config.FALLBACK_USD_PER_MINUTE)).fetchone()
    return float(row["total"])


def create_call(conn, token: str, settings: dict) -> dict:
    return conn.execute("INSERT INTO calls (token, settings) VALUES (%s, %s) RETURNING *",
                        (token, Jsonb(settings))).fetchone()


def get_call(conn, call_id: int, lock: bool = False) -> dict | None:
    return conn.execute("SELECT * FROM calls WHERE id = %s" + (" FOR UPDATE" if lock else ""),
                        (call_id,)).fetchone()


def list_calls(conn) -> list[dict]:
    return conn.execute(
        """SELECT id, started_at, ended_at, end_reason, record, score, cost_usd FROM calls
           ORDER BY id DESC LIMIT 100""").fetchall()


def close_call(conn, call_id: int, reason: str, settings: dict) -> None:
    conn.execute("UPDATE calls SET ended_at = now(), end_reason = %s, settings = %s WHERE id = %s",
                 (reason, Jsonb(settings), call_id))


def save_record(conn, call_id: int, record: dict, score: dict | None) -> None:
    conn.execute("UPDATE calls SET record = %s, score = %s WHERE id = %s",
                 (Json(record), Json(score) if score else None, call_id))


def add_cost(conn, call_id: int, usd: float) -> None:
    conn.execute("UPDATE calls SET cost_usd = cost_usd + %s WHERE id = %s", (usd, call_id))


def raise_cost_to(conn, call_id: int, usd: float) -> None:
    """The browser reports running totals, so cost may only go up."""
    conn.execute("UPDATE calls SET cost_usd = GREATEST(cost_usd, %s) WHERE id = %s", (usd, call_id))


# --- transcript and tool log ------------------------------------------------

def save_turns(conn, call_id: int, turns: list[dict]) -> None:
    if not turns:
        return
    conn.cursor().executemany(
        """INSERT INTO turns (call_id, seq, role, text, at_ms, response_ms, interrupted)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (call_id, seq) DO UPDATE SET text = EXCLUDED.text,
               response_ms = EXCLUDED.response_ms, interrupted = EXCLUDED.interrupted""",
        [(call_id, turn["seq"], turn["role"], turn["text"], turn["at_ms"],
          turn.get("response_ms"), turn.get("interrupted", False)) for turn in turns])


def get_turns(conn, call_id: int) -> list[dict]:
    return conn.execute(
        """SELECT seq, role, text, at_ms, response_ms, interrupted FROM turns
           WHERE call_id = %s ORDER BY at_ms, seq""", (call_id,)).fetchall()


def log_tool(conn, call_id: int, name: str, args: dict, result: dict, at_ms: int) -> None:
    conn.execute("INSERT INTO tool_events (call_id, name, args, result, at_ms) VALUES (%s, %s, %s, %s, %s)",
                 (call_id, name, Jsonb(args), Jsonb(result), at_ms))


def get_tool_events(conn, call_id: int) -> list[dict]:
    return conn.execute("SELECT name, args, result, at_ms FROM tool_events WHERE call_id = %s ORDER BY id",
                        (call_id,)).fetchall()
