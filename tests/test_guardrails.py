import re

from sellerline import guardrails


def test_blocks_currency_and_word_prices():
    for line in [
        "It's worth about $12,500 today.",
        "We could offer you 12k for it.",
        "Ballpark nine grand.",
        "I'd say twelve thousand five hundred.",
        "The desk would value it around 950,000 rupees.",
        "We can do 8,50,000 for it.",
    ]:
        assert guardrails.contains_price(line), line


def test_allows_years_mileage_and_units():
    for line in [
        "It's a 2019 Honda City.",
        "That's 88,000 miles, right?",
        "So a 2021 Creta with 45,000 km on it.",
        "Two owners, 60 months of service history.",
        "I can't put a number on it.",
    ]:
        assert not guardrails.contains_price(line), line


def test_price_sentence_is_replaced_not_spoken():
    result = guardrails.sanitize("Honestly it's worth about $12,500. How's the condition?")
    assert "12,500" not in result.text
    assert "valuation desk" in result.text
    assert "price" in result.violations


def test_two_questions_are_cut_to_one():
    result = guardrails.sanitize("Got it. What's the mileage? Is there a loan on it?")
    assert result.text.count("?") == 1
    assert "multi_question" in result.violations


def test_missing_question_gets_the_fallback():
    result = guardrails.sanitize("Got it.", "Where is the car parked?")
    assert result.text.endswith("Where is the car parked?")


def test_promises_are_scrubbed():
    result = guardrails.sanitize("We guarantee a sale. How's the condition?")
    assert not re.search(r"guarantee", result.text, re.I)
    assert "promise" in result.violations


def test_strip_questions_keeps_acknowledgement():
    assert guardrails.strip_questions("Got it, 88,000 miles. Any accidents?") == "Got it, 88,000 miles."
