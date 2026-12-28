"""Record one short clip per voice with the same model the calls use. Costs about 1 cent, once.

    python scripts/make_previews.py
"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from aria.prompt import VOICES  # noqa: E402
from check_key import speak  # noqa: E402

LINE = "Hi, I'm Aria from Aura Skincare. Aapki kya madad kar sakti hoon?"


async def main():
    print("\n".join(await asyncio.gather(
        *(speak(voice, LINE, voice, ROOT / "public" / "previews" / f"{voice}.wav") for voice in VOICES))))

asyncio.run(main())
