"""The intake script: what the desk needs before it can price a car.

One slot at a time, in this order. The order matters: a valuation desk cannot
quote without the mileage and the title status, so those are asked before the
softer stuff (timeline, callback window).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Slot:
    key: str
    label: str            # for the summary record
    question: str         # canonical fallback wording
    validator: str = "text"   # text | mileage | year | yesno


SLOTS: tuple[Slot, ...] = (
    Slot("item", "what they are selling",
         "What are you looking to sell today?", "text"),
    Slot("vehicle", "year, make and model",
         "What's the year, make and model?", "text"),
    Slot("mileage", "mileage",
         "Roughly how many miles are on it?", "mileage"),
    Slot("condition", "condition",
         "How's the condition - any accidents, warning lights, or body damage?", "text"),
    Slot("ownership", "title and loan status",
         "Is the title in your name, and is there still a loan on it?", "text"),
    Slot("location", "where the car is",
         "Where is the car parked right now?", "text"),
    Slot("timeline", "how soon they want to sell",
         "How soon are you hoping to sell?", "text"),
    Slot("callback_window", "best callback window",
         "And when's a good window for the valuation desk to call you back?", "text"),
)

SLOT_BY_KEY = {s.key: s for s in SLOTS}
SLOT_ORDER = [s.key for s in SLOTS]

NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}


def detect_unit(value: str) -> str:
    """'45,000 km' -> 'km'. Defaults to miles."""
    low = (value or "").lower()
    if re.search(r"\b(kms?|kilometres?|kilometers?)\b", low):
        return "km"
    return "miles"


def parse_mileage(value: str) -> Optional[int]:
    """'88,000' / '88k' / '45,000 km' / 'eighty eight thousand' -> the number said.

    The number is kept as the caller stated it; the unit travels separately so the
    desk is not told "45,000 miles" when the caller said kilometres.
    """
    if not value:
        return None
    low = value.lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k\b|thousand\b)?", low)
    if m:
        num = float(m.group(1))
        if m.group(2):
            num *= 1000
        return int(round(num))
    words = re.findall(r"[a-z]+", low)
    total = 0
    current = 0
    found = False
    for w in words:
        if w in NUMBER_WORDS:
            current += NUMBER_WORDS[w]
            found = True
        elif w == "hundred":
            current = (current or 1) * 100
            found = True
        elif w in ("thousand", "k"):
            total += (current or 1) * 1000
            current = 0
            found = True
    total += current
    return total if found and total else None


def parse_year(value: str) -> Optional[int]:
    if not value:
        return None
    m = re.search(r"\b(19[5-9]\d|20[0-2]\d)\b", value)
    return int(m.group(1)) if m else None


FILLER = re.compile(
    r"^(?:it'?s (?:a|an|the)\s+|it is (?:a|an|the)\s+|so it'?s (?:a|an)??\s*"
    r"|uh+[, ]+|um+[, ]+|well[, ]+|okay[, ]+|so[, ]+"
    r"|it'?s parked (?:at|in)\s+|parked (?:at|in)\s+|it'?s in\s+"
    r"|i'?d like to sell\s+|i want to sell\s+|i'?m selling\s+"
    r"|around\s+|about\s+|roughly\s+|maybe\s+)",
    re.I,
)


def clean_text(value: str) -> str:
    """Trim the sentence furniture a caller wraps a value in."""
    text = (value or "").strip()
    for _ in range(3):
        new = FILLER.sub("", text).strip()
        if new == text or not new:
            break
        text = new
    text = text.strip().strip(",;").strip()
    if text.endswith("."):
        text = text[:-1].strip()
    return text[:1].upper() + text[1:] if text else text


def validate(slot: Slot, value: str) -> tuple[bool, object]:
    """Return (accepted, normalised_value)."""
    if value is None:
        return False, None
    text = str(value).strip()
    if not text:
        return False, None
    if slot.validator == "mileage":
        miles = parse_mileage(text)
        if miles is None or miles < 100 or miles > 500_000:
            return False, None
        return True, miles
    if slot.validator == "year":
        year = parse_year(text)
        return (year is not None), year
    if slot.validator == "yesno":
        low = text.lower()
        if re.search(r"\b(no|not|nope|none|never)\b", low):
            return True, False
        if re.search(r"\b(yes|yeah|yep|sure|correct|it is)\b", low):
            return True, True
        return False, None
    if re.fullmatch(r"(yes|no|yeah|nope|ok|okay|sure|correct|right|that'?s right"
                    r"|that'?s correct|thanks|thank you)[.! ]*", text, re.I):
        return False, None  # a bare yes is an answer to a question, not a slot value
    text = clean_text(text)
    if not text:
        return False, None
    if len(text) > 200:
        text = text[:200]
    return True, text
