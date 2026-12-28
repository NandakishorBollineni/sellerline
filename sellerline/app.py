"""HTTP + WebSocket surface: the number points here.

  POST /voice          -> TwiML that hands the call to Conversation Relay
  WS   /ws             -> the agent session (Twilio's Conversation Relay socket)
  POST /connect-action -> fires when the relay session ends: transfer or hang up
  GET  /healthz        -> liveness for the host
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlencode

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from . import twilio_sms
from .config import Settings, get_settings
from .session import SellerSession
from .store import LeadStore

WELCOME = "Northgate Motors, this is Maya. Are you calling about selling a car?"


def _twiml_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;"))


def validate_signature(url: str, params: dict, signature: str, auth_token: str) -> bool:
    """Twilio's request signature: HMAC-SHA1 over the URL plus sorted params."""
    if not auth_token:
        return True
    payload = url + "".join(k + str(params[k]) for k in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode("utf-8"), hashlib.sha1).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature or "")


def _base_url(request: Optional[Request], settings: Settings) -> str:
    if settings.public_host:
        host = settings.public_host
        return host if host.startswith("http") else f"https://{host}"
    if request is not None:
        return str(request.base_url).rstrip("/")
    return "http://localhost:8000"


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or get_settings()
    store = LeadStore(settings.data_dir)
    app = FastAPI(title="Sellerline", version="0.1.0")
    app.state.settings = settings
    app.state.store = store

    async def sms_sender(to: str, body: str) -> bool:
        return await twilio_sms.send_sms(settings, to, body)

    @app.get("/healthz", response_class=PlainTextResponse)
    async def healthz() -> str:
        return "ok"

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        number = settings.twilio_from_number or "(number not set on this host)"
        return f"""<!doctype html><html><head><meta charset="utf-8">
<title>Sellerline</title><style>
body{{font:15px/1.55 system-ui,-apple-system,Segoe UI,sans-serif;max-width:44rem;margin:3rem auto;padding:0 1rem;color:#111}}
code{{background:#f3f3f3;padding:.1rem .3rem}}table{{border-collapse:collapse;margin:1rem 0}}
td,th{{border:1px solid #ddd;padding:.35rem .6rem;text-align:left;font-size:14px}}
</style></head><body>
<h1>Sellerline</h1>
<p>An inbound seller-intake line for a used-car buying desk. Call the number, and a
voice agent takes the details the valuation desk needs, books an inspection and hands
off. It never quotes a price: the valuation desk owns that number.</p>
<p><strong>Call:</strong> {_twiml_escape(number)}</p>
<table><tr><th>Built with</th><td>Twilio Conversation Relay (speech to text, text to speech, turn taking, interruptions) + Twilio Messaging</td></tr>
<tr><th>Model</th><td>{_twiml_escape(settings.llm_provider)} / {_twiml_escape(settings.llm_model)}</td></tr>
<tr><th>Source</th><td>see the repository README</td></tr></table>
<p>Nothing here is a real dealership. Northgate Motors is fictional and the catalogue
behind the agent is a stub of twelve models.</p>
</body></html>"""

    @app.post("/voice")
    async def voice(request: Request) -> Response:
        form = dict(await request.form())
        signature = request.headers.get("X-Twilio-Signature", "")
        if settings.validate_signature and not validate_signature(str(request.url), form, signature, settings.twilio_auth_token):
            return Response("<Response><Reject/></Response>", media_type="application/xml", status_code=403)

        base = _base_url(request, settings)
        ws_url = base.replace("https://", "wss://").replace("http://", "ws://") + "/ws"
        twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect action="{_twiml_escape(base)}/connect-action">
    <ConversationRelay url="{_twiml_escape(ws_url)}"
      welcomeGreeting="{_twiml_escape(WELCOME)}"
      welcomeGreetingInterruptible="speech"
      ttsProvider="{_twiml_escape(settings.tts_provider)}"
      voice="{_twiml_escape(settings.voice)}"
      language="en-US"
      transcriptionProvider="Deepgram"
      speechModel="nova-3-general"
      turnDetection="true"
      turnMinSilence="400"
      interruptible="speech"
      interruptSensitivity="medium"
      reportInputDuringAgentSpeech="dtmf"
      echoPromptFiltering="true"
      ignoreBackchannel="true"
      dtmfDetection="true"
      profanityFilter="true">
      <Parameter name="desk" value="northgate"/>
    </ConversationRelay>
  </Connect>
</Response>"""
        return Response(twiml, media_type="application/xml")

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.accept()

        async def send(payload: dict) -> None:
            await websocket.send_text(json.dumps(payload))

        session = SellerSession(send=send, settings=settings, store=store, sms_sender=sms_sender)
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                await session.handle(message)
                if session.closed and message.get("type") == "prompt":
                    # keep the socket open for Twilio's end handshake
                    continue
        except WebSocketDisconnect:
            pass
        finally:
            if not session.closed:
                session.closed = True
                session._write_record("dropped")

    @app.post("/connect-action")
    async def connect_action(request: Request) -> Response:
        form = dict(await request.form())
        signature = request.headers.get("X-Twilio-Signature", "")
        if settings.validate_signature and not validate_signature(str(request.url), form, signature, settings.twilio_auth_token):
            return Response("<Response><Hangup/></Response>", media_type="application/xml", status_code=403)

        handoff_raw = form.get("handoffData") or "{}"
        try:
            handoff = json.loads(handoff_raw)
        except json.JSONDecodeError:
            handoff = {"raw": handoff_raw}

        out_dir = os.path.join(settings.data_dir, "handoffs")
        os.makedirs(out_dir, exist_ok=True)
        call_sid = form.get("CallSid") or "unknown"
        safe = "".join(c for c in call_sid if c.isalnum() or c in "-_") or "unknown"
        with open(os.path.join(out_dir, f"{safe}.json"), "w") as fh:
            json.dump(
                {
                    "call_sid": call_sid,
                    "session_status": form.get("SessionStatus"),
                    "at": datetime.now(timezone.utc).isoformat(),
                    "handoff": handoff,
                },
                fh,
                indent=2,
            )

        if handoff.get("outcome") == "handoff" and settings.transfer_number:
            twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Say voice="Polly.Joanna">One moment, connecting you to the desk.</Say>
  <Dial timeout="30">{_twiml_escape(settings.transfer_number)}</Dial>
</Response>"""
        else:
            twiml = """<?xml version="1.0" encoding="UTF-8"?>
<Response><Say voice="Polly.Joanna">Thanks for calling Northgate Motors. Goodbye.</Say><Hangup/></Response>"""
        return Response(twiml, media_type="application/xml")

    return app


app = create_app()
