"""The call logic, driven with a fake socket and the offline model stub."""
from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

from sellerline.session import SellerSession
from sellerline.store import LeadStore

from .util import Recorder, make_settings

HAPPY_PATH = [
    "Yeah, I want to sell my car.",
    "It's a 2019 Honda City.",
    "About 88,000 miles.",
    "No accidents, one small dent on the rear door.",
    "Title's in my name, there's no loan on it.",
    "It's parked at my place in Kondapur.",
    "I'd like to sell within two weeks.",
    "Evenings after six work for me.",
    "Yes, that's right.",
    "The second one works.",
    "Yes, text me.",
]


def _fresh_data_dir(name: str) -> str:
    path = Path("/tmp/sellerline-test-data") / name
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return str(path)


def _run(script, settings=None, sms=None, setup=True):
    settings = settings or make_settings(data_dir=_fresh_data_dir("call"))
    rec = Recorder()
    sent_sms: list[tuple[str, str]] = []

    async def sms_sender(to, body):
        sent_sms.append((to, body))
        return True

    session = SellerSession(send=rec, settings=settings, store=LeadStore(settings.data_dir),
                            sms_sender=sms or sms_sender)

    async def go():
        if setup:
            await session.handle({"type": "setup", "callSid": "CAtest0001", "sessionId": "VX1",
                                  "from": "+919876543210", "to": "+15550001111", "direction": "inbound"})
        for line in script:
            await session.handle({"type": "prompt", "voicePrompt": line, "last": True, "lang": "en-US"})

    asyncio.run(go())
    return session, rec, sent_sms


def test_full_call_reaches_a_booking_without_ever_saying_a_price():
    session, rec, sms = _run(HAPPY_PATH)

    assert session.stage == "closed"
    assert session.slots["mileage"] == 88000
    assert "honda city" in str(session.slots["vehicle"]).lower()
    assert session.lead_ref and session.lead_ref.startswith("SL-")
    assert session.booked is not None
    assert sms, "the caller consented, so a text should have gone out"

    end = rec.end_payload()
    assert end is not None
    handoff = json.loads(end["handoffData"])
    assert handoff["outcome"] == "complete"
    assert handoff["reference"] == session.lead_ref
    assert handoff["inspection"]["index"] == 2

    heard = rec.heard()
    for word in ("$", "₹", "rupees", "dollars", "worth"):
        assert word not in heard.lower(), f"{word!r} should never be spoken"
    assert heard.count("?") <= 12  # one question per turn, roughly
    assert "valuation desk" in heard.lower()


def test_price_question_is_refused_and_the_intake_continues():
    script = [
        "I want to sell my Swift.",
        "Just tell me the price, what will you pay?",
        "2019 Maruti Swift.",
    ]
    session, rec, _ = _run(script)
    heard = rec.heard().lower()
    assert "don't give numbers" in heard or "valuation desk" in heard
    assert "$" not in heard and "rupees" not in heard
    assert session.price_requests >= 1


def test_asking_for_a_person_hands_off():
    session, rec, _ = _run(["I want to sell my car.", "Can I talk to a real person please?"])
    end = rec.end_payload()
    assert end is not None
    handoff = json.loads(end["handoffData"])
    assert handoff["outcome"] == "handoff"
    assert handoff["reason"] == "caller_requested_human"


def test_pressing_zero_hands_off():
    settings = make_settings(data_dir=_fresh_data_dir("zero"))
    rec = Recorder()
    session = SellerSession(send=rec, settings=settings, store=LeadStore(settings.data_dir))

    async def go():
        await session.handle({"type": "setup", "callSid": "CAdtmf", "sessionId": "VX2",
                              "from": "+9198", "to": "+1555"})
        await session.handle({"type": "prompt", "voicePrompt": "hello?", "last": True})
        await session.handle({"type": "dtmf", "digit": "0"})

    asyncio.run(go())
    assert json.loads(rec.end_payload()["handoffData"])["outcome"] == "handoff"


def test_interrupt_is_recorded_and_acknowledged_next_turn():
    settings = make_settings(data_dir=_fresh_data_dir("interrupt"))
    rec = Recorder()
    session = SellerSession(send=rec, settings=settings, store=LeadStore(settings.data_dir))

    async def go():
        await session.handle({"type": "setup", "callSid": "CAint", "sessionId": "VX3",
                              "from": "+9198", "to": "+1555"})
        await session.handle({"type": "prompt", "voicePrompt": "I want to sell my car", "last": True})
        await session.handle({"type": "interrupt", "utteranceUntilInterrupt": "What's the year",
                              "durationUntilInterruptMs": 420})
        await session.handle({"type": "prompt", "voicePrompt": "It's a 2020 Hyundai Creta", "last": True})

    asyncio.run(go())
    assert any(t["role"] == "note" for t in session.transcript)
    assert "creta" in str(session.slots.get("vehicle", "")).lower()


def test_partial_prompts_are_ignored():
    settings = make_settings(data_dir=_fresh_data_dir("partial"))
    rec = Recorder()
    session = SellerSession(send=rec, settings=settings, store=LeadStore(settings.data_dir))

    async def go():
        await session.handle({"type": "setup", "callSid": "CAp", "sessionId": "VX4", "from": "+91", "to": "+1"})
        await session.handle({"type": "prompt", "voicePrompt": "I want to", "last": False})
        await session.handle({"type": "prompt", "voicePrompt": "I want to sell my car", "last": True})

    asyncio.run(go())
    assert len(session.transcript) == 2  # one caller turn, one agent reply
    assert "sell my car" in session.transcript[0]["text"]


def test_caller_who_says_nothing_gets_one_nudge_then_nothing_more():
    settings = make_settings(data_dir=_fresh_data_dir("silence"), silence_nudge_seconds=0.05, max_nudges=1)
    rec = Recorder()
    session = SellerSession(send=rec, settings=settings, store=LeadStore(settings.data_dir))

    async def go():
        await session.handle({"type": "setup", "callSid": "CAsil", "sessionId": "VX5", "from": "+91", "to": "+1"})
        await session.handle({"type": "prompt", "voicePrompt": "hello", "last": True})
        await asyncio.sleep(0.3)

    asyncio.run(go())
    assert session.nudges_sent == 1
    assert any("Still there" in u for u in rec.utterances())


def test_a_missed_slot_is_taken_from_the_callers_words():
    """The rule-based stub misses "45,000 km" as mileage; the code must not stall."""
    from sellerline.session import SellerSession

    settings = make_settings(data_dir=_fresh_data_dir("fallback"))
    rec = Recorder()
    session = SellerSession(send=rec, settings=settings, store=LeadStore(settings.data_dir))

    async def go():
        await session.handle({"type": "setup", "callSid": "CAfb", "sessionId": "VX6",
                              "from": "+9198", "to": "+1555"})
        await session.handle({"type": "prompt", "voicePrompt": "I want to sell my car", "last": True})
        await session.handle({"type": "prompt", "voicePrompt": "It's a 2019 Honda City", "last": True})
        await session.handle({"type": "prompt", "voicePrompt": "45,000 km on the clock", "last": True})

    asyncio.run(go())
    assert session.slots.get("mileage") == 45000
    assert session.mileage_unit == "km"
