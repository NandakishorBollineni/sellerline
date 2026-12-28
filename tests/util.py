"""Shared helpers: a fake socket that records what the agent said."""
from __future__ import annotations

from sellerline.config import Settings


def make_settings(**overrides) -> Settings:
    base = dict(
        llm_provider="stub",
        data_dir="/tmp/sellerline-test-data",
        silence_nudge_seconds=0,
        validate_signature=False,
        twilio_from_number="+15550001111",
        transfer_number="+15550002222",
    )
    base.update(overrides)
    return Settings(**base)


class Recorder:
    """Stands in for the Conversation Relay socket."""

    def __init__(self) -> None:
        self.payloads: list[dict] = []

    async def __call__(self, payload: dict) -> None:
        self.payloads.append(payload)

    # -- what a human would have heard
    def utterances(self) -> list[str]:
        out: list[str] = []
        current = ""
        for p in self.payloads:
            if p.get("type") == "text":
                current += p.get("token", "")
                if p.get("last"):
                    out.append(current.strip())
                    current = ""
        if current.strip():
            out.append(current.strip())
        return out

    def end_payload(self) -> dict | None:
        for p in reversed(self.payloads):
            if p.get("type") == "end":
                return p
        return None

    def heard(self) -> str:
        return " ".join(self.utterances())
