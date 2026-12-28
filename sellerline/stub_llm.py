"""Offline rule-based stand-in for the model.

Used by the test suite and by `LLM_PROVIDER=stub` so the server runs with no API
key at all. It is deliberately simple: regex slot extraction and templated
replies. It is NOT the model behind the demo call - the README says so.
"""
from __future__ import annotations

import re

from . import slots as slotlib
from .llm import LLMReply

STATE_RE = re.compile(r"^STATE: required_slot=(\S+) filled=([^ ]*) stage=(\S+)", re.M)
PRICE_ASK = re.compile(
    r"\b(how much|what'?s it worth|what is it worth|worth|value|valuation|price|quote"
    r"|offer|what will you (?:pay|give)|ballpark|kitna)\b", re.I
)
HUMAN_ASK = re.compile(
    r"\b(talk|speak|connect|transfer)\b[^.!?]{0,20}\b(person|human|someone|manager|representative|desk)\b"
    r"|\b(real person|human being)\b",
    re.I,
)
YES = re.compile(r"\b(yes|yeah|yep|sure|ok|okay|correct|right|that'?s right|sounds good|please)\b", re.I)
NO = re.compile(r"\b(no|nope|not really)\b", re.I)


def _state(system: str) -> tuple[str, list[str], str]:
    m = STATE_RE.search(system)
    if not m:
        return "", [], "collect"
    required = m.group(1)
    filled = [k for k in m.group(2).split(",") if k]
    return required, filled, m.group(3)


def _ack(slot_key: str, text: str) -> str:
    if slot_key == "mileage":
        miles = slotlib.parse_mileage(text)
        if miles:
            return f"Got it, {miles:,} {slotlib.detect_unit(text)}."
    return "Got it."


def respond(system: str, messages: list[dict]) -> LLMReply:
    caller = ""
    for m in reversed(messages):
        if m["role"] == "user":
            caller = m["content"]
            break
    required, filled, stage = _state(system)

    payload_slots: dict = {}
    intent = "answer"
    consent = None

    if required and required in slotlib.SLOT_BY_KEY:
        slot = slotlib.SLOT_BY_KEY[required]
        ok, value = slotlib.validate(slot, caller)
        if ok:
            payload_slots[slot.key] = value

    if required == "sms_consent":
        if YES.search(caller):
            consent = True
        elif NO.search(caller):
            consent = False

    if HUMAN_ASK.search(caller):
        intent = "handoff"
    elif PRICE_ASK.search(caller):
        intent = "price_request"

    next_question = ""
    next_key = required
    if payload_slots and required in slotlib.SLOT_ORDER:
        idx = slotlib.SLOT_ORDER.index(required)
        next_key = slotlib.SLOT_ORDER[idx + 1] if idx + 1 < len(slotlib.SLOT_ORDER) else ""
    if next_key and next_key in slotlib.SLOT_BY_KEY:
        next_question = slotlib.SLOT_BY_KEY[next_key].question
    elif stage == "confirm":
        next_question = "Did I get all that right?"
    elif stage == "book":
        next_question = "Which of those windows works best?"

    if intent == "handoff":
        say = "Of course - I'll put you through to the desk now."
    elif intent == "price_request":
        say = "I don't give numbers on this call; the valuation desk does the pricing. " + next_question
    else:
        say = (_ack(required, caller) + " " + next_question).strip()

    return LLMReply(
        say=say,
        slots=payload_slots,
        intent=intent,
        handoff_reason=("caller_requested_human" if intent == "handoff" else None),
        sms_consent=consent,
        raw="stub",
    )
