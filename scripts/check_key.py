"""Step 0: is the key usable, and does the mini voice model sound good enough?

Runs one short reply each in English, Hindi and Hinglish at the same time and
saves them as WAV files in scratch/. Costs about 2-3 cents.

    python scripts/check_key.py
"""
import asyncio
import base64
import json
import os
import sys
import wave
from pathlib import Path

import websockets
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
KEY = os.getenv("OPENAI_API_KEY", "").strip()
MODEL = os.getenv("REALTIME_MODEL", "gpt-realtime-2.1-mini")
OUT = ROOT / "scratch"

LINES = {
    "english": "Hi, this is Aria from Aura Skincare. Your Vitamin C Serum is out for delivery and should reach you by 6 PM today.",
    "hindi": "नमस्ते, मैं ऑरा स्किनकेयर से आरिया बोल रही हूँ। आपका ऑर्डर आज शाम छह बजे तक पहुँच जाएगा।",
    "hinglish": "Hi, main Aura Skincare se Aria bol rahi hoon. Aapka order aaj shaam 6 baje tak deliver ho jayega, don't worry!",
}


async def speak(name: str, text: str, voice: str = "marin", path: Path | None = None) -> str:
    url = f"wss://api.openai.com/v1/realtime?model={MODEL}"
    audio = bytearray()
    async with websockets.connect(
        url, additional_headers={"Authorization": f"Bearer {KEY}"}, max_size=None
    ) as ws:
        await ws.send(json.dumps({
            "type": "session.update",
            "session": {
                "type": "realtime",
                "output_modalities": ["audio"],
                "instructions": "You are Aria, a warm Indian customer support agent. "
                                "Say exactly the line you are given, naturally, and nothing else.",
                "audio": {"output": {"voice": voice, "format": {"type": "audio/pcm", "rate": 24000}}},
            },
        }))
        await ws.send(json.dumps({
            "type": "conversation.item.create",
            "item": {"type": "message", "role": "user",
                     "content": [{"type": "input_text", "text": f"Say this line: {text}"}]},
        }))
        await ws.send(json.dumps({"type": "response.create"}))
        async for raw in ws:
            event = json.loads(raw)
            if event["type"] == "response.output_audio.delta":
                audio += base64.b64decode(event["delta"])
            elif event["type"] == "error":
                return f"{name}: ERROR {event['error'].get('code')} {event['error'].get('message')}"
            elif event["type"] == "response.done":
                if event["response"]["status"] != "completed":
                    return f"{name}: FAILED {json.dumps(event['response'].get('status_details'))}"
                usage = event["response"]["usage"]
                break
    path = path or OUT / f"check_{name}.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(bytes(audio))
    return f"{name}: ok, {len(audio) / 48000:.1f}s audio, {usage['output_tokens']} output tokens -> {path}"


async def main() -> int:
    if not KEY:
        print("OPENAI_API_KEY is empty. Put it in .env first.")
        return 1
    OUT.mkdir(exist_ok=True)
    results = await asyncio.gather(*(speak(n, t) for n, t in LINES.items()), return_exceptions=True)
    for result in results:
        print(result if isinstance(result, str) else f"ERROR {type(result).__name__}: {result}")
    return 0 if all(isinstance(r, str) and ": ok" in r for r in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
