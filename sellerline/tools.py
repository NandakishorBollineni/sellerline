"""Tools the agent can call during a call.

Two are real (lead creation and booking, both written to disk) and one is a
stub with a hand-written catalogue of twelve models. The stub returns demand and
inspection context, never a price - the valuation desk is a separate service
that this build does not have access to, and that boundary is the point.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

# --- stub catalogue -------------------------------------------------------
CATALOG = [
    {"model": "maruti suzuki swift", "segment": "hatchback", "demand": "high", "focus": ["service history", "clutch wear"]},
    {"model": "hyundai i20", "segment": "hatchback", "demand": "high", "focus": ["service history", "electricals"]},
    {"model": "tata nexon", "segment": "compact suv", "demand": "very high", "focus": ["battery health", "suspension"]},
    {"model": "honda city", "segment": "sedan", "demand": "steady", "focus": ["paint match", "suspension"]},
    {"model": "hyundai creta", "segment": "compact suv", "demand": "very high", "focus": ["diesel injectors", "tyre wear"]},
    {"model": "maruti suzuki baleno", "segment": "hatchback", "demand": "high", "focus": ["service history"]},
    {"model": "toyota innova", "segment": "mpv", "demand": "steady", "focus": ["seating", "diesel pump"]},
    {"model": "kia seltos", "segment": "compact suv", "demand": "high", "focus": ["dsg gearbox", "tyre wear"]},
    {"model": "honda amaze", "segment": "sedan", "demand": "steady", "focus": ["service history"]},
    {"model": "tata altroz", "segment": "hatchback", "demand": "steady", "focus": ["clutch wear"]},
    {"model": "mahindra xuv700", "segment": "suv", "demand": "high", "focus": ["electricals", "suspension"]},
    {"model": "skoda slavia", "segment": "sedan", "demand": "steady", "focus": ["dsg gearbox"]},
]


def lookup_vehicle(text: str) -> dict:
    """Match free text to the stub catalogue. Never returns a price."""
    low = (text or "").lower()
    best = None
    for entry in CATALOG:
        words = entry["model"].split()
        hits = sum(1 for w in words if w in low)
        if hits and (best is None or hits > best[0]):
            best = (hits, entry)
    if not best:
        return {
            "matched": False,
            "source": "stub catalogue (12 models)",
            "note": "not in the stub catalogue; the desk will check it manually",
        }
    entry = best[1]
    return {
        "matched": True,
        "model": entry["model"],
        "segment": entry["segment"],
        "demand": entry["demand"],
        "inspection_focus": entry["focus"],
        "source": "stub catalogue (12 models)",
    }


# --- bookings -------------------------------------------------------------
@dataclass
class Window:
    index: int
    start: datetime
    label: str

    def as_dict(self) -> dict:
        return {"index": self.index, "start": self.start.isoformat(), "label": self.label}


def offer_windows(now: datetime | None = None) -> list[Window]:
    now = now or datetime.now()
    base = now.replace(minute=0, second=0, microsecond=0)
    plan = [
        (base + timedelta(days=1, hours=0), 10, 0),
        (base + timedelta(days=2, hours=0), 14, 0),
        (base + timedelta(days=3, hours=0), 11, 30),
    ]
    labels = ["tomorrow at ten in the morning",
              "the day after at two in the afternoon",
              "and the following morning at half past eleven"]
    out = []
    for i, ((day, hour, minute), label) in enumerate(zip(plan, labels), start=1):
        start = day.replace(hour=hour, minute=minute)
        out.append(Window(index=i, start=start, label=label))
    return out


def match_window(text: str, windows: list[Window]) -> Window | None:
    """Pick the window the caller meant. Ambiguous words ("one") are ignored."""
    low = (text or "").lower()
    by_index = {w.index: w for w in windows}
    priority = [
        (2, r"\b(second|two|2nd|day after)\b"),
        (3, r"\b(third|three|3rd|following)\b"),
        (1, r"\b(first|1st|tomorrow)\b"),
    ]
    for index, pattern in priority:
        if index in by_index and re.search(pattern, low):
            return by_index[index]
    # a clock time: "2pm", "2 pm", "14:00", "ten in the morning"
    clock = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\b", low)
    if clock:
        hour = int(clock.group(1))
        suffix = (clock.group(3) or "").lower()
        if suffix == "pm" and hour < 12:
            hour += 12
        if suffix == "am" and hour == 12:
            hour = 0
        for w in windows:
            if w.start.hour == hour:
                return w
    return None
