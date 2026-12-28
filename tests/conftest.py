"""Gives each test run its own private Postgres schema, so tests never touch real orders or calls."""
import os

import pytest

from aria import config, db

SCHEMA = f"test_{os.getpid()}"


@pytest.fixture(scope="session", autouse=True)
def private_schema():
    if not config.DATABASE_URL:
        yield
        return
    real_connect = db.connect

    def connect_to_schema():
        conn = real_connect()
        # LOCAL lasts for one transaction, so Neon's shared connections are not affected.
        conn.execute(f"SET LOCAL search_path TO {SCHEMA}")
        return conn

    with real_connect() as conn:
        conn.execute(f"CREATE SCHEMA {SCHEMA}")
    db.connect = connect_to_schema
    with db.connect() as conn:
        db.create_tables(conn)
        db.reset_orders(conn)
    yield
    db.connect = real_connect
    with real_connect() as conn:
        conn.execute(f"DROP SCHEMA {SCHEMA} CASCADE")
