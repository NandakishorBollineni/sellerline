"""Text-mode call: type what the caller says, see exactly what the agent would speak.

    python -m sellerline.simulate

It drives the same SellerSession the phone does, over a fake socket, so the
guardrails and the stage machine are the real ones. Useful for testing a prompt
change without spending a call.
"""
from __future__ import annotations

import asyncio
import json
import sys

from .config import get_settings
from .session import SellerSession
from .store import LeadStore


async def main() -> None:
    settings = get_settings()
    settings.silence_nudge_seconds = 0
    spoken: list[str] = []

    async def send(payload: dict) -> None:
        if payload.get("type") == "text":
            spoken.append(payload.get("token", ""))
            if payload.get("last"):
                print("agent :", "".join(spoken).strip())
                spoken.clear()
        elif payload.get("type") == "end":
            print("\n[session ended]")
            print(json.dumps(json.loads(payload["handoffData"]), indent=2))

    async def sms(to: str, body: str) -> bool:
        print(f"[sms -> {to}] {body}")
        return True

    session = SellerSession(send=send, settings=settings, store=LeadStore(settings.data_dir),
                            sms_sender=sms)
    await session.handle({"type": "setup", "callSid": "CAsim", "sessionId": "VXsim",
                          "from": "+910000000000", "to": "+10000000000"})
    print("Type what the caller says. Blank line or Ctrl-D ends the call.\n")
    loop = asyncio.get_running_loop()
    while not session.closed:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line or not line.strip():
            break
        await session.handle({"type": "prompt", "voicePrompt": line.strip(), "last": True})
    if not session.closed:
        session.closed = True
        session._write_record("abandoned")


if __name__ == "__main__":
    asyncio.run(main())
