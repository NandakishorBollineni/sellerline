"""Print a full call as Conversation Relay frames, so the flow is visible without a phone.

    python scripts/trace_call.py > docs/sample-trace.txt

It drives the real SellerSession with the offline model and a fake socket, and prints
every frame in both directions plus the guardrail decisions. This is the trace a judge
can read to see what the agent does between the caller speaking and the agent talking.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sellerline.config import get_settings  # noqa: E402
from sellerline.session import SellerSession  # noqa: E402
from sellerline.store import LeadStore  # noqa: E402

SCRIPT = [
    "Hi, I'm calling about selling my car.",
    "It's a 2021 Hyundai Creta.",
    "Just tell me the price first, what will you pay?",
    "Fine. Around 45,000 km.",
    "No accidents, tyres are new.",
    "It's registered in my name, the loan is closed.",
    "Parked in Gachibowli.",
    "I want to sell this month.",
    "Mornings are better.",
    "Yes, that's correct.",
    "The first one, tomorrow at ten.",
    "Yes please, text me the details.",
]


async def main() -> None:
    settings = get_settings()
    settings.llm_provider = "stub"
    settings.silence_nudge_seconds = 0
    settings.data_dir = "/tmp/sellerline-trace"
    import shutil
    shutil.rmtree(settings.data_dir, ignore_errors=True)
    out = sys.stdout

    def show(direction: str, payload: dict) -> None:
        if payload.get("type") == "text":
            return  # tokens are grouped into the spoken line below
        print(f"{direction} {json.dumps(payload)}", file=out)

    spoken: list[str] = []

    async def send(payload: dict) -> None:
        if payload.get("type") == "text":
            spoken.append(payload.get("token", ""))
            if payload.get("last"):
                line = "".join(spoken).strip()
                spoken.clear()
                print(f'SERVER -> Twilio   text(last=true)  "{line}"', file=out)
            return
        show("SERVER -> Twilio  ", payload)

    async def sms(to: str, body: str) -> bool:
        print(f"TWILIO MESSAGING -> {to}  {body}", file=out)
        return True

    session = SellerSession(send=send, settings=settings, store=LeadStore(settings.data_dir),
                            sms_sender=sms)
    setup = {
        "type": "setup", "sessionId": "VXtrace0001", "callSid": "CAtrace0001",
        "from": "+919876500000", "to": "+15550001111", "direction": "inbound",
        "callStatus": "RINGING", "customParameters": {"desk": "northgate"},
    }
    print("=== Conversation Relay trace (offline model, fake socket) ===", file=out)
    print("Twilio -> server   " + json.dumps(setup), file=out)
    await session.handle(setup)
    for line in SCRIPT:
        frame = {"type": "prompt", "voicePrompt": line, "last": True, "lang": "en-US"}
        print("Twilio -> server   " + json.dumps(frame), file=out)
        await session.handle(frame)
        if session.violations:
            for v in session.violations:
                print(f"guardrail          {v}", file=out)
            session.violations.clear()
    print("\n=== the guardrail, forced (a model that ignores its instructions) ===", file=out)
    from sellerline import guardrails

    leaky = "Honestly, a Creta like that is worth about 8,50,000 rupees. How's the condition?"
    print(f'model would have said  "{leaky}"', file=out)
    result = guardrails.sanitize(leaky, "How's the condition?")
    print(f'guardrail              violations={result.violations}', file=out)
    print(f'caller actually hears  "{result.text}"', file=out)

    print("\n=== record written to the lead store ===", file=out)
    print(json.dumps({"reference": session.lead_ref, "slots": session.slots,
                      "inspection": session.booked.as_dict() if session.booked else None,
                      "price_requests": session.price_requests}, indent=2), file=out)


if __name__ == "__main__":
    asyncio.run(main())
