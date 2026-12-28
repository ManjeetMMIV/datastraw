"""Create the tables and load the demo orders. Safe to run again.

    python scripts/setup_db.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aria import db  # noqa: E402

with db.connect() as conn:
    db.create_tables(conn)
    db.reset_orders(conn)
    print(f"Ready: {len(db.list_orders(conn))} orders loaded.")
