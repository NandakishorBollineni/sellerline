"""Model adapter: one JSON turn in, one JSON turn out.

Every provider is asked for the same object:

    {"say": "...", "slots": {...}, "intent": "...", "handoff_reason": null,
     "sms_consent": null}

Keeping the contract in JSON rather than in native function calling buys two
things this build needs: the guardrail sees the whole sentence before any of it
is spoken, and the same agent code runs on any provider (including the offline
stub used by the tests).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

import httpx

from .config import Settings


class LLMError(RuntimeError):
    pass


@dataclass
class LLMReply:
    say: str = ""
    slots: dict = field(default_factory=dict)
    intent: str = "answer"
    handoff_reason: Optional[str] = None
    sms_consent: Optional[bool] = None
    raw: str = ""


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    if start == -1:
        raise LLMError(f"no JSON object in model output: {text[:200]!r}")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise LLMError(f"unbalanced JSON in model output: {text[:200]!r}")


def _to_reply(payload: dict, raw: str) -> LLMReply:
    say = str(payload.get("say") or "").strip()
    slots = payload.get("slots") or {}
    if not isinstance(slots, dict):
        slots = {}
    intent = str(payload.get("intent") or "answer").strip().lower()
    consent = payload.get("sms_consent")
    return LLMReply(
        say=say,
        slots={str(k): v for k, v in slots.items()},
        intent=intent,
        handoff_reason=(str(payload["handoff_reason"]) if payload.get("handoff_reason") else None),
        sms_consent=(bool(consent) if isinstance(consent, bool) else None),
        raw=raw,
    )


async def complete(system: str, messages: list[dict], settings: Settings) -> LLMReply:
    provider = settings.llm_provider
    if provider == "stub":
        from . import stub_llm  # imported here: stub_llm imports LLMReply from this module

        return stub_llm.respond(system, messages)
    if provider == "groq":
        try:
            raw = await _groq(system, messages, settings)
        except LLMError:
            if not settings.groq_fallback_model:
                raise
            raw = await _groq(system, messages, settings, model=settings.groq_fallback_model)
    elif provider == "gemini":
        raw = await _gemini(system, messages, settings)
    elif provider == "openai":
        raw = await _openai(system, messages, settings)
    elif provider == "anthropic":
        raw = await _anthropic(system, messages, settings)
    else:
        raise LLMError(f"unknown LLM_PROVIDER {provider!r}")
    return _to_reply(_extract_json(raw), raw)


async def _post(url: str, *, headers: dict, json_body: dict, timeout: float) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers=headers, json=json_body)
    if resp.status_code >= 400:
        raise LLMError(f"{resp.status_code} from model API: {resp.text[:300]}")
    return resp.json()


async def _groq(system: str, messages: list[dict], s: Settings, model: str = "") -> str:
    """Groq speaks the OpenAI chat-completions shape; only the host and the key differ."""
    if not s.groq_api_key:
        raise LLMError("GROQ_API_KEY is not set")
    body = {
        "model": model or s.llm_model,
        "temperature": 0.4,
        "max_tokens": 400,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}] + messages,
    }
    data = await _post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {s.groq_api_key}"},
        json_body=body,
        timeout=s.llm_timeout_seconds,
    )
    return data["choices"][0]["message"]["content"]


async def _gemini(system: str, messages: list[dict], s: Settings) -> str:
    if not s.gemini_api_key:
        raise LLMError("GEMINI_API_KEY is not set")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{s.llm_model}:generateContent"
    )
    contents = [
        {"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]}
        for m in messages
    ]
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": contents,
        "generationConfig": {
            "temperature": 0.4,
            "maxOutputTokens": 400,
            "responseMimeType": "application/json",
        },
    }
    data = await _post(
        url,
        headers={"x-goog-api-key": s.gemini_api_key, "content-type": "application/json"},
        json_body=body,
        timeout=s.llm_timeout_seconds,
    )
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as exc:
        raise LLMError(f"unexpected Gemini response: {json.dumps(data)[:300]}") from exc


async def _openai(system: str, messages: list[dict], s: Settings) -> str:
    if not s.openai_api_key:
        raise LLMError("OPENAI_API_KEY is not set")
    body = {
        "model": s.llm_model,
        "temperature": 0.4,
        "max_tokens": 400,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}] + messages,
    }
    data = await _post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {s.openai_api_key}"},
        json_body=body,
        timeout=s.llm_timeout_seconds,
    )
    return data["choices"][0]["message"]["content"]


async def _anthropic(system: str, messages: list[dict], s: Settings) -> str:
    if not s.anthropic_api_key:
        raise LLMError("ANTHROPIC_API_KEY is not set")
    body = {
        "model": s.llm_model,
        "max_tokens": 400,
        "temperature": 0.4,
        "system": system,
        "messages": messages,
    }
    data = await _post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": s.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json_body=body,
        timeout=s.llm_timeout_seconds,
    )
    return data["content"][0]["text"]
