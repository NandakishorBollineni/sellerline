"""Environment-driven settings. Every value has a local-dev default."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    # --- model ---
    llm_provider: str = "stub"          # stub | groq | gemini | openai | anthropic
    llm_model: str = ""
    groq_api_key: str = ""
    groq_fallback_model: str = ""
    gemini_api_key: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    llm_timeout_seconds: float = 12.0

    # --- twilio ---
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    public_host: str = ""               # e.g. sellerline.onrender.com
    transfer_number: str = ""           # human handoff target, E.164
    validate_signature: bool = True

    # --- call behaviour ---
    silence_nudge_seconds: float = 9.0
    max_nudges: int = 2
    voice: str = "en-US-Chirp3-HD-Aoede"
    tts_provider: str = "Google"

    # --- storage ---
    data_dir: str = "data"


def get_settings() -> Settings:
    provider = os.environ.get("LLM_PROVIDER", "stub").strip().lower()
    default_model = {
        "groq": "openai/gpt-oss-120b",
        "gemini": "gemini-2.5-flash",
        "openai": "gpt-4.1-mini",
        "anthropic": "claude-sonnet-4-5",
    }.get(provider, "stub")
    return Settings(
        llm_provider=provider,
        llm_model=os.environ.get("LLM_MODEL", default_model),
        groq_api_key=os.environ.get("GROQ_API_KEY", ""),
        groq_fallback_model=os.environ.get("GROQ_FALLBACK_MODEL", "llama-3.3-70b-versatile"),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        openai_api_key=os.environ.get("OPENAI_API_KEY", ""),
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
        llm_timeout_seconds=_f("LLM_TIMEOUT_SECONDS", 12.0),
        twilio_account_sid=os.environ.get("TWILIO_ACCOUNT_SID", ""),
        twilio_auth_token=os.environ.get("TWILIO_AUTH_TOKEN", ""),
        twilio_from_number=os.environ.get("TWILIO_FROM_NUMBER", ""),
        public_host=os.environ.get("PUBLIC_HOST", ""),
        transfer_number=os.environ.get("TRANSFER_NUMBER", ""),
        validate_signature=os.environ.get("VALIDATE_SIGNATURE", "1") not in ("0", "false", "False"),
        silence_nudge_seconds=_f("SILENCE_NUDGE_SECONDS", 9.0),
        max_nudges=int(_f("MAX_NUDGES", 2)),
        voice=os.environ.get("TTS_VOICE", "en-US-Chirp3-HD-Aoede"),
        tts_provider=os.environ.get("TTS_PROVIDER", "Google"),
        data_dir=os.environ.get("DATA_DIR", "data"),
    )
