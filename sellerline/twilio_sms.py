"""One outbound SMS after the call: the reference and the inspection slot.

Uses the Twilio Messages API directly (basic auth) so the build has no SDK
dependency. If the credentials are not set the sender returns False and the call
carries on - a failed text must never break a live call.
"""
from __future__ import annotations

import httpx

from .config import Settings


async def send_sms(settings: Settings, to: str, body: str) -> bool:
    if not (settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from_number):
        return False
    url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json"
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            url,
            auth=(settings.twilio_account_sid, settings.twilio_auth_token),
            data={"To": to, "From": settings.twilio_from_number, "Body": body},
        )
    return resp.status_code < 400
