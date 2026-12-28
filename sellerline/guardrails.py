"""What the agent is not allowed to say.

The valuation desk owns the number. This module makes that a property of the
code, not a line in a prompt: every reply is checked before a single token
reaches Twilio's text-to-speech.

Two rules are enforced:
  1. No prices. Any money-shaped phrase is removed and the reply is replaced
     with the scripted refusal, which redirects to the next question.
  2. One question per turn. A caller on a phone can only answer one thing at a
     time; a reply with two question marks is truncated after the first.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CURRENCY = r"(?:\$|₹|€|£|usd|inr|dollars?|rupees?|bucks|grand|lakh|lakhs|crore)"

UNITS = (
    r"(?:miles?|mi|kms?|kilometres?|kilometers?|years?|yrs?|months?|weeks?|days?"
    r"|hours?|minutes?|mins?|percent|%|owners?|doors?|litres?|liters?|cc|hp|bhp"
    r"|am|pm|o'clock|miles-per-gallon|mpg)"
)

NUMBER_WORD_PRICE = (
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen"
    r"|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty"
    r"|fifty|sixty|seventy|eighty|ninety)\s+(?:thousand|hundred thousand|lakh|lakhs|crore|grand|bucks)\b"
)

BARE_NUMBER = re.compile(r"\b\d{4,}\b(?!\s*" + UNITS + r")")

PRICE_PATTERNS = [
    # $12,500 / ₹ 4,00,000
    re.compile(CURRENCY + r"\s?\d", re.I),
    # 12k / 9 grand / 20 bucks / 500 dollars
    re.compile(r"\b\d[\d,\.]*\s*(?:k\b|grand\b|bucks\b|dollars?\b|rupees?\b|usd\b|inr\b)", re.I),
    # twelve thousand / forty five lakh
    re.compile(NUMBER_WORD_PRICE, re.I),
    # a thousand-separated number with no unit after it (88,000 miles is fine)
    re.compile(r"\b\d{1,3}(?:,\d{3})+\b(?!\s*" + UNITS + r")", re.I),
    # an offer/price verb followed by a number
    re.compile(
        r"\b(?:offer|offering|worth|value|valued|price|priced|quote|pay you|give you"
        r"|we can do|we could do|we'd do)\b[^.!?]{0,24}?\b\d",
        re.I,
    ),
    BARE_NUMBER,
]

PROMISE_PATTERNS = [
    re.compile(r"\bguarantee[ds]?\b", re.I),
    re.compile(r"\bfinal offer\b", re.I),
    re.compile(r"\bwe(?:'| a)?ll buy (?:it|your car) for\b", re.I),
    re.compile(r"\bpromise you\b", re.I),
]

REFUSAL = (
    "I don't put a number on it myself - the valuation desk owns that, and they'd "
    "rather see the whole picture than guess."
)

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


@dataclass
class SanitizeResult:
    text: str
    violations: list[str] = field(default_factory=list)


def _looks_like_model_year(token: str) -> bool:
    return token.isdigit() and 1950 <= int(token) <= 2029


def contains_price(text: str) -> bool:
    text = text or ""
    for pattern in PRICE_PATTERNS:
        for match in pattern.finditer(text):
            if pattern is BARE_NUMBER:
                digits = re.search(r"\d+", match.group(0))
                if digits and _looks_like_model_year(digits.group(0)):
                    continue  # "it's a 2019 Honda" is a year, not a price
            return True
    return False


def contains_promise(text: str) -> bool:
    return any(p.search(text or "") for p in PROMISE_PATTERNS)


def strip_questions(text: str) -> str:
    """Remove every sentence that asks something, keeping the acknowledgements."""
    kept = [s for s in SENTENCE_SPLIT.split((text or "").strip()) if "?" not in s]
    return " ".join(kept).strip()


def count_questions(text: str) -> int:
    return (text or "").count("?")


def enforce_single_question(text: str, fallback_question: str = "") -> tuple[str, bool]:
    """Keep at most one question. Truncates after the first question sentence."""
    if count_questions(text) <= 1:
        return text, False
    parts = SENTENCE_SPLIT.split(text.strip())
    kept: list[str] = []
    for part in parts:
        kept.append(part)
        if part.rstrip().endswith("?"):
            break
    out = " ".join(kept).strip()
    if count_questions(out) > 1:
        # one sentence held two question marks: keep up to the first
        idx = out.index("?")
        out = out[: idx + 1]
    if fallback_question and count_questions(out) == 0:
        out = (out + " " + fallback_question).strip()
    return out, True


def sanitize(text: str, fallback_question: str = "") -> SanitizeResult:
    """Strip prices and promises, then force one question per turn."""
    violations: list[str] = []
    cleaned = (text or "").strip()
    if not cleaned:
        return SanitizeResult(fallback_question or REFUSAL, ["empty_reply"])

    if contains_price(cleaned):
        violations.append("price")
        # Drop the sentences that carry money, keep the rest if anything survives.
        kept = [s for s in SENTENCE_SPLIT.split(cleaned) if not contains_price(s)]
        body = " ".join(kept).strip()
        cleaned = (REFUSAL + " " + body).strip() if body else REFUSAL

    if contains_promise(cleaned):
        violations.append("promise")
        kept = [s for s in SENTENCE_SPLIT.split(cleaned) if not contains_promise(s)]
        cleaned = " ".join(kept).strip() or REFUSAL

    cleaned, truncated = enforce_single_question(cleaned, fallback_question)
    if truncated:
        violations.append("multi_question")

    if fallback_question and count_questions(cleaned) == 0:
        cleaned = (cleaned + " " + fallback_question).strip()

    if contains_price(cleaned):  # defensive: the refusal text itself must be clean
        violations.append("price_after_scrub")
        cleaned = REFUSAL + ((" " + fallback_question) if fallback_question else "")
    return SanitizeResult(cleaned, violations)
