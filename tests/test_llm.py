"""Provider wiring: the Groq path is OpenAI-shaped, and it falls back on error."""
import asyncio

from sellerline import llm
from sellerline.config import Settings


def _settings(**kw) -> Settings:
    base = dict(llm_provider="groq", llm_model="openai/gpt-oss-120b",
                groq_api_key="test-key", groq_fallback_model="llama-3.3-70b-versatile")
    base.update(kw)
    return Settings(**base)


def test_groq_primary_model_is_used(monkeypatch):
    seen = {}

    async def fake_post(url, *, headers, json_body, timeout):
        seen["url"] = url
        seen["model"] = json_body["model"]
        seen["auth"] = headers["Authorization"]
        return {"choices": [{"message": {"content": '{"say": "hello", "slots": {}, "intent": "answer"}'}}]}

    monkeypatch.setattr(llm, "_post", fake_post)
    reply = asyncio.run(llm.complete("system", [{"role": "user", "content": "hi"}], _settings()))
    assert reply.say == "hello"
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["model"] == "openai/gpt-oss-120b"
    assert seen["auth"] == "Bearer test-key"


def test_groq_falls_back_to_the_second_model(monkeypatch):
    models = []

    async def fake_post(url, *, headers, json_body, timeout):
        models.append(json_body["model"])
        if len(models) == 1:
            raise llm.LLMError("429 rate limited")
        return {"choices": [{"message": {"content": '{"say": "backup", "slots": {}}'}}]}

    monkeypatch.setattr(llm, "_post", fake_post)
    reply = asyncio.run(llm.complete("system", [{"role": "user", "content": "hi"}], _settings()))
    assert reply.say == "backup"
    assert models == ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"]


def test_missing_key_is_a_clear_error():
    try:
        asyncio.run(llm.complete("s", [{"role": "user", "content": "x"}], _settings(groq_api_key="")))
    except llm.LLMError as exc:
        assert "GROQ_API_KEY" in str(exc)
    else:
        raise AssertionError("expected an LLMError")
