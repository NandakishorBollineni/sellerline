"""End-to-end: a real WebSocket client plays Twilio's side of Conversation Relay
against the real FastAPI app, and we assert on what the caller would have heard.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import socket
import threading
import time
from pathlib import Path

import httpx
import uvicorn
import websockets

from sellerline.app import create_app

from .util import make_settings

SCRIPT = [
    "Hi, I'm calling about selling my car.",
    "It's a 2021 Hyundai Creta.",
    "Around 45,000 km.",
    "No accidents, tyres are new.",
    "It's registered in my name, loan is closed.",
    "Parked in Gachibowli.",
    "I want to sell this month.",
    "Mornings are better.",
    "Yes, that's correct.",
    "First one, tomorrow at ten.",
    "Yes please, text me the details.",
]


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Server:
    def __init__(self, data_dir: str):
        self.port = _free_port()
        self.settings = make_settings(data_dir=data_dir, twilio_from_number="+15550001111",
                                      transfer_number="+15550002222", public_host="")
        self.app = create_app(self.settings)
        self.config = uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="error")
        self.server = uvicorn.Server(self.config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            time.sleep(0.05)
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(timeout=5)


def _fresh(name: str) -> str:
    path = Path("/tmp/sellerline-test-data") / name
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return str(path)


async def _drive_call(port: int, script: list[str]) -> tuple[list[str], dict | None]:
    heard: list[str] = []
    ended: dict | None = None
    async with websockets.connect(f"ws://127.0.0.1:{port}/ws") as ws:
        await ws.send(json.dumps({
            "type": "setup", "sessionId": "VXtest", "callSid": "CAtest9999",
            "from": "+919876500000", "to": "+15550001111", "direction": "inbound",
            "callStatus": "RINGING", "customParameters": {"desk": "northgate"},
        }))
        for line in script:
            await ws.send(json.dumps({"type": "prompt", "voicePrompt": line, "last": True, "lang": "en-US"}))
            buf = ""
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=8)
                msg = json.loads(raw)
                if msg.get("type") == "text":
                    buf += msg.get("token", "")
                    if msg.get("last"):
                        heard.append(buf.strip())
                        break
                elif msg.get("type") == "end":
                    ended = msg
                    return heard, ended
        # give the session a moment to end after the last turn
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=3)
            msg = json.loads(raw)
            if msg.get("type") == "end":
                ended = msg
        except asyncio.TimeoutError:
            pass
    return heard, ended


def test_voice_endpoint_returns_conversation_relay_twiml():
    with Server(_fresh("http")) as srv:
        resp = httpx.post(f"http://127.0.0.1:{srv.port}/voice",
                          data={"To": "+15550001111", "From": "+919876500000", "CallSid": "CA1"}, timeout=10)
    body = resp.text
    assert resp.status_code == 200
    assert "<ConversationRelay" in body
    assert 'url="ws://127.0.0.1:' in body or 'url="wss://' in body
    assert 'turnDetection="true"' in body
    assert 'interruptible="speech"' in body
    assert 'action="http' in body


def test_full_call_over_the_socket_completes_and_books():
    data_dir = _fresh("ws-full")
    with Server(data_dir) as srv:
        heard, ended = asyncio.run(_drive_call(srv.port, SCRIPT))

    assert ended is not None, "the agent should end the session itself"
    handoff = json.loads(ended["handoffData"])
    assert handoff["outcome"] == "complete"
    assert handoff["reference"].startswith("SL-")
    assert handoff["inspection"]["index"] == 1
    assert handoff["slots"]["mileage"] == 45000

    text = " ".join(heard).lower()
    assert "valuation desk" in text or "reference" in text
    for banned in ("$", "₹", "rupees", "dollars", "grand"):
        assert banned not in text

    leads = Path(data_dir, "leads.jsonl").read_text().strip().splitlines()
    assert len(leads) >= 1
    record = json.loads(leads[0])
    assert record["slots"]["mileage"] == 45000


def test_connect_action_transfers_on_handoff():
    with Server(_fresh("http2")) as srv:
        payload = json.dumps({"outcome": "handoff", "reason": "caller_requested_human"})
        resp = httpx.post(f"http://127.0.0.1:{srv.port}/connect-action",
                          data={"CallSid": "CA2", "SessionStatus": "ended", "handoffData": payload}, timeout=10)
    assert "<Dial" in resp.text and "+15550002222" in resp.text


def test_connect_action_hangs_up_after_a_normal_call():
    with Server(_fresh("http3")) as srv:
        payload = json.dumps({"outcome": "complete"})
        resp = httpx.post(f"http://127.0.0.1:{srv.port}/connect-action",
                          data={"CallSid": "CA3", "SessionStatus": "ended", "handoffData": payload}, timeout=10)
    assert "<Hangup/>" in resp.text
