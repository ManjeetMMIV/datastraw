"""Every setting that is not brand data: models, limits and prices."""
import os

from dotenv import load_dotenv

load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

REALTIME_MODEL = os.getenv("REALTIME_MODEL", "gpt-realtime-2.1-mini")
TRANSCRIBE_MODEL = os.getenv("TRANSCRIBE_MODEL", "gpt-transcribe")
RECORD_MODEL = os.getenv("RECORD_MODEL", "gpt-6-luna")

BUDGET_USD = float(os.getenv("BUDGET_USD", "0.50"))
MAX_CALL_SECONDS = int(os.getenv("MAX_CALL_SECONDS", "240"))

# Turn detection. The browser adds VAD_SILENCE_MS to the response time it shows.
VAD_THRESHOLD = 0.6
VAD_SILENCE_MS = 500

# USD per 1M tokens, from developers.openai.com/api/docs/pricing (Dec 2026).
REALTIME_PRICES = {
    "gpt-realtime-2.1-mini": {"text_in": 0.60, "text_cached": 0.06, "text_out": 2.40,
                              "audio_in": 10.0, "audio_cached": 0.30, "audio_out": 20.0},
    "gpt-realtime-2.1": {"text_in": 4.0, "text_cached": 0.40, "text_out": 24.0,
                         "audio_in": 32.0, "audio_cached": 0.40, "audio_out": 64.0},
}
RECORD_PRICES = {"in": 0.10, "out": 0.50}
TRANSCRIBE_USD_PER_MINUTE = 0.0045
# Charged when a call never reported its usage (for example, the tab crashed).
FALLBACK_USD_PER_MINUTE = 0.03


def realtime_cost(usage: dict) -> float:
    """Turn the token counts reported by the browser into dollars."""
    prices = REALTIME_PRICES.get(REALTIME_MODEL, REALTIME_PRICES["gpt-realtime-2.1"])
    tokens = sum(max(0, int(usage.get(kind) or 0)) * price for kind, price in prices.items())
    seconds = max(0.0, float(usage.get("transcribe_seconds") or 0))
    return tokens / 1_000_000 + seconds / 60 * TRANSCRIBE_USD_PER_MINUTE
