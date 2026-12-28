-- Run with: python scripts/setup_db.py

CREATE TABLE IF NOT EXISTS orders (
    order_id           text PRIMARY KEY,
    customer           text NOT NULL,
    phone_last4        text NOT NULL,
    item               text NOT NULL,
    value_inr          integer NOT NULL,
    payment            text NOT NULL,
    status             text NOT NULL,
    notes              text NOT NULL,
    delivered_days_ago integer              -- stored as an age, so demo data never goes stale
);

CREATE TABLE IF NOT EXISTS calls (
    id                   serial PRIMARY KEY, -- shown as CALL-0001
    token                text NOT NULL,      -- only the browser that started the call may use it
    started_at           timestamptz NOT NULL DEFAULT now(),
    ended_at             timestamptz,
    end_reason           text,
    settings             jsonb NOT NULL,
    verified_orders      text[] NOT NULL DEFAULT '{}',
    failed_checks        integer NOT NULL DEFAULT 0,
    pending_cancel_order text,               -- set when Aria has asked "shall I cancel it?"
    pending_cancel_turn  integer,            -- customer turn number at that moment
    handoff              jsonb,
    cost_usd             numeric(10, 6) NOT NULL DEFAULT 0,
    record               json,               -- json, not jsonb, because jsonb reorders the fields
    score                json
);

CREATE TABLE IF NOT EXISTS turns (
    call_id     integer NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
    seq         integer NOT NULL,
    role        text NOT NULL,               -- customer or aria
    text        text NOT NULL,
    at_ms       integer NOT NULL,            -- milliseconds since the call started
    response_ms integer,
    interrupted boolean NOT NULL DEFAULT false,
    PRIMARY KEY (call_id, seq)
);

CREATE TABLE IF NOT EXISTS tool_events (
    id      serial PRIMARY KEY,
    call_id integer NOT NULL REFERENCES calls(id) ON DELETE CASCADE,
    name    text NOT NULL,
    args    jsonb NOT NULL,
    result  jsonb NOT NULL,
    at_ms   integer NOT NULL
);
