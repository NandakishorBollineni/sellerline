"""The call itself: state machine, model turns, guardrails, handoff.

Conversation Relay hands us the caller's transcript one turn at a time and
speaks whatever text we send back. Everything that must never go wrong (the
price ban, one question at a time, the order of the intake, the handoff) lives
here in code rather than in the prompt.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from . import guardrails, llm, tools
from .config import Settings, get_settings
from .slots import SLOT_BY_KEY, SLOT_ORDER, clean_text, parse_mileage, parse_year, validate
from .store import LeadStore

Send = Callable[[dict], Awaitable[None]]
SmsSender = Callable[[str, str], Awaitable[bool]]

SYSTEM_TEMPLATE = """You are Maya, the seller intake line for Northgate Motors, a used-car buying desk. A caller is ringing in because they want to sell their car. You take the intake the desk needs and book an inspection. The valuation desk prices the car afterwards. You never do.

Hard rules:
- Two short sentences at most, under 35 words, and at most ONE question.
- Never state, estimate, hint at or repeat a price, a range, a monthly payment, a trade-in value, or what the car is worth. If the caller asks, say the valuation desk does the pricing, then carry on.
- Never promise a sale, a guaranteed offer, or when money will arrive.
- Acknowledge what the caller said in a few words, then ask the next question the desk needs.
- Ask one slot at a time, in the order below. Skip anything the caller has already covered.
- If the caller interrupts or goes off topic, answer briefly, then come back to the intake.
- If the caller asks for a person, set intent to "handoff".
- Never invent vehicle facts. Only use the catalogue note when one is given.
- Speak for the phone: no lists, no markdown, no emoji, no currency amounts.

Return only this JSON object:
{{"say": "what you say next", "slots": {{"slot_key": "value the caller actually gave"}}, "intent": "answer|price_request|handoff|book|end", "handoff_reason": null, "sms_consent": null}}

Slot order and the question each one needs:
{script}

STATE: required_slot={required} filled={filled} stage={stage}
{extra}"""


class SellerSession:
    def __init__(
        self,
        send: Send,
        settings: Optional[Settings] = None,
        store: Optional[LeadStore] = None,
        sms_sender: Optional[SmsSender] = None,
        now: Optional[Callable[[], datetime]] = None,
    ):
        self.send = send
        self.settings = settings or get_settings()
        self.store = store or LeadStore(self.settings.data_dir)
        self.sms_sender = sms_sender
        self._now = now or (lambda: datetime.now())

        self.call_sid = ""
        self.session_id = ""
        self.from_number = ""
        self.to_number = ""
        self.custom: dict = {}

        self.slots: dict = {}
        self.transcript: list[dict] = []
        self.violations: list[str] = []
        self.stage = "collect"          # collect -> confirm -> book -> consent -> closed
        self.lead_ref: Optional[str] = None
        self.windows: list[tools.Window] = []
        self.booked: Optional[tools.Window] = None
        self.sms_consent: Optional[bool] = None
        self.handoff_reason: Optional[str] = None
        self.price_requests = 0
        self.mileage_unit = "miles"
        self.closed = False

        self.reconnect_count = 0
        self.interrupted = False
        self.interrupt_fragment = ""
        self.prompts_seen = 0
        self.nudges_sent = 0
        self._turns_on_slot = 0
        self._last_required: Optional[str] = None
        self._nudge_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ io
    async def handle(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "setup":
            self._on_setup(message)
        elif kind == "prompt":
            if message.get("last"):
                text = (message.get("voicePrompt") or "").strip()
                if text:
                    async with self._lock:
                        await self._turn(text)
        elif kind == "interrupt":
            self._on_interrupt(message)
        elif kind == "dtmf":
            async with self._lock:
                await self._on_dtmf(str(message.get("digit") or ""))
        elif kind == "error":
            self.violations.append("twilio_error:" + str(message.get("description"))[:160])
        # "info" and unknown types are ignored on purpose

    def rebind(self, send: Send) -> None:
        """A dropped socket came back: keep the conversation, swap the pipe."""
        self.send = send
        self.reconnect_count += 1

    def _on_setup(self, message: dict) -> None:
        self.call_sid = message.get("callSid") or ""
        self.session_id = message.get("sessionId") or ""
        self.from_number = message.get("from") or ""
        self.to_number = message.get("to") or ""
        self.custom = message.get("customParameters") or {}

    def _on_interrupt(self, message: dict) -> None:
        self.interrupted = True
        self.interrupt_fragment = (message.get("utteranceUntilInterrupt") or "").strip()
        self.transcript.append(
            {"role": "note", "text": f"caller interrupted after: {self.interrupt_fragment!r}"}
        )

    async def _on_dtmf(self, digit: str) -> None:
        if digit == "0" and not self.closed:
            await self._handoff("pressed_zero")

    # -------------------------------------------------------------- turns
    async def _turn(self, caller_text: str) -> None:
        self._cancel_nudge()
        self.prompts_seen += 1
        self.transcript.append({"role": "caller", "text": caller_text, "at": self._now().isoformat()})
        if self.closed:
            return
        if self.stage == "confirm":
            await self._confirm_turn(caller_text)
        elif self.stage == "book":
            await self._book_turn(caller_text)
        elif self.stage == "consent":
            await self._consent_turn(caller_text)
        else:
            await self._collect_turn(caller_text)

    def _required_slot(self) -> Optional[str]:
        for key in SLOT_ORDER:
            if key not in self.slots:
                return key
        return None

    async def _collect_turn(self, caller_text: str) -> None:
        required = self._required_slot()
        if required != self._last_required:
            self._last_required = required
            self._turns_on_slot = 0
        self._turns_on_slot += 1

        reply = await self._ask_model(required)

        if reply.intent == "handoff":
            await self._handoff(reply.handoff_reason or "caller_requested_human")
            return
        if reply.intent == "price_request":
            self.price_requests += 1

        had_mileage = "mileage" in self.slots
        self._merge_slots(reply.slots)
        if not had_mileage and "mileage" in self.slots:
            from .slots import detect_unit

            self.mileage_unit = detect_unit(caller_text)
        if required and required not in self.slots:
            self._fallback_extract(required, caller_text)
        next_slot = self._required_slot()
        if next_slot is None:
            self.stage = "confirm"
            await self._say(self._summary() + " Did I get that right?")
            return

        question = SLOT_BY_KEY[next_slot].question
        text = reply.say
        if self._turns_on_slot >= 3:
            # The model has had three goes at this slot. Take the wheel.
            text = guardrails.strip_questions(text)
            self.violations.append(f"stall:{next_slot}")
        result = guardrails.sanitize(text, question)
        self.violations.extend(result.violations)
        await self._say(result.text)

    async def _confirm_turn(self, caller_text: str) -> None:
        low = caller_text.lower()
        correction = await self._ask_model(self._required_slot(), stage="confirm")
        self._merge_slots(correction.slots, overwrite=True)
        denied = bool(re.search(r"\b(no|nope|not right|wrong|incorrect)\b", low))
        if denied or correction.intent == "price_request":
            self.stage = "collect"
            self._last_required = None
            nxt = self._required_slot()
            if nxt:
                await self._say("No problem - let me fix that. " + SLOT_BY_KEY[nxt].question)
                return
        if self._required_slot() is not None:
            self.stage = "collect"
            await self._say("Thanks. " + SLOT_BY_KEY[self._required_slot()].question)
            return
        await self._create_lead_and_offer()

    async def _create_lead_and_offer(self) -> None:
        lookup = tools.lookup_vehicle(str(self.slots.get("vehicle", "")))
        self.lead_ref = self.store.save_lead(
            {
                "call_sid": self.call_sid,
                "from": self.from_number,
                "slots": dict(self.slots),
                "catalogue": lookup,
                "stage": "intake_complete",
            }
        )
        self.windows = tools.offer_windows(self._now())
        self.stage = "book"
        offered = ", ".join(w.label for w in self.windows)
        await self._say(
            f"Thanks. Your reference ends in {self._spell_ref()}. "
            f"I can get it inspected {offered}. Which of those works best?"
        )

    async def _book_turn(self, caller_text: str) -> None:
        window = tools.match_window(caller_text, self.windows)
        if window is None:
            offered = ", ".join(w.label for w in self.windows)
            await self._say(f"Sorry, I missed that. {offered}. Which one suits you?")
            return
        self.booked = window
        self.store.save_lead(
            {
                "call_sid": self.call_sid,
                "from": self.from_number,
                "slots": dict(self.slots),
                "reference": self.lead_ref,
                "inspection": window.as_dict(),
                "stage": "booked",
            }
        )
        self.stage = "consent"
        await self._say(
            f"Booked for {window.label}. Can I text you the reference and the address?"
        )

    async def _consent_turn(self, caller_text: str) -> None:
        low = caller_text.lower()
        yes = bool(re.search(r"\b(yes|yeah|yep|sure|ok|okay|please|go ahead|that'?s fine)\b", low))
        no = bool(re.search(r"\b(no|nope|don'?t|not|skip)\b", low))
        self.sms_consent = bool(yes and not no)
        if self.sms_consent and self.sms_sender and self.from_number:
            body = (
                f"Northgate Motors: intake {self.lead_ref}. Inspection "
                f"{self.booked.label if self.booked else ''}. Reply STOP to opt out."
            )
            try:
                await self.sms_sender(self.from_number, body)
            except Exception as exc:  # never fail the call over an SMS
                self.violations.append(f"sms_failed:{type(exc).__name__}")
        closing = (
            "Done - it's on its way. The valuation desk will call you inside the hour. Thanks for calling Northgate."
            if self.sms_consent
            else "Understood, no message. The desk will call you inside the hour. Thanks for calling Northgate."
        )
        await self._say(closing)
        await self._end("complete")

    # ------------------------------------------------------------- model
    async def _ask_model(self, required: Optional[str], stage: Optional[str] = None) -> llm.LLMReply:
        stage = stage or self.stage
        system = self._system(required, stage)
        messages = self._messages()
        try:
            return await llm.complete(system, messages, self.settings)
        except Exception as exc:
            self.violations.append(f"llm_error:{type(exc).__name__}")
            question = SLOT_BY_KEY[required].question if required else ""
            return llm.LLMReply(say="Sorry, I lost you for a second. " + question, intent="answer")

    def _system(self, required: Optional[str], stage: str) -> str:
        script = "\n".join(f"- {k}: {SLOT_BY_KEY[k].question}" for k in SLOT_ORDER)
        filled = ",".join(k for k in SLOT_ORDER if k in self.slots)
        extra: list[str] = []
        lookup = tools.lookup_vehicle(str(self.slots.get("vehicle", "")))
        if lookup.get("matched"):
            extra.append(
                "CATALOGUE (stub, no prices): "
                + json.dumps({k: v for k, v in lookup.items() if k not in ("source",)})
            )
        if self.interrupted and self.interrupt_fragment:
            extra.append(
                f"NOTE: the caller interrupted you mid-sentence after "
                f"{self.interrupt_fragment!r}. Acknowledge briefly and do not repeat yourself."
            )
            self.reconnect_count = 0
        self.interrupted = False
        if self.slots:
            extra.append("KNOWN: " + json.dumps(self.slots))
        if self._turns_on_slot >= 2 and required:
            extra.append(f"NOTE: you have asked about {required} before. Ask it plainly this time.")
        return SYSTEM_TEMPLATE.format(
            script=script,
            required=required or "none",
            filled=filled or "none",
            stage=stage,
            extra="\n".join(extra),
        )

    def _messages(self) -> list[dict]:
        out: list[dict] = []
        for turn in self.transcript[-14:]:
            if turn["role"] == "caller":
                out.append({"role": "user", "content": turn["text"]})
            elif turn["role"] == "agent":
                out.append({"role": "assistant", "content": turn["text"]})
        if not out:
            out = [{"role": "user", "content": "(the caller has just picked up and said nothing yet)"}]
        return out

    # -------------------------------------------------------------- slots
    def _merge_slots(self, incoming: dict, overwrite: bool = False) -> None:
        for key, value in (incoming or {}).items():
            slot = SLOT_BY_KEY.get(key)
            if slot is None or (key in self.slots and not overwrite):
                continue
            ok, normalised = validate(slot, value)
            if ok:
                self.slots[key] = normalised
                if key == "mileage":
                    from .slots import detect_unit

                    self.mileage_unit = detect_unit(str(value))

    def _fallback_extract(self, required: str, caller_text: str) -> None:
        """If the model missed an obvious answer, take it from the caller's own words.

        Deliberately narrow: a number for mileage, a model year for the vehicle, and
        any short answer for what they are selling. Everything else stays the model's
        job, because guessing there is how a phone agent invents facts.
        """
        text = (caller_text or "").strip()
        if not text:
            return
        if required == "mileage":
            miles = parse_mileage(text)
            if miles is not None and 100 <= miles <= 500_000:
                self.slots["mileage"] = miles
                self.violations.append("fallback:mileage")
        elif required == "vehicle":
            year = parse_year(text)
            if year:
                cleaned = clean_text(text)
                if len(cleaned) >= 4:
                    self.slots["vehicle"] = cleaned[:80]
                    self.violations.append("fallback:vehicle")
        elif required == "item":
            cleaned = clean_text(text)
            if 3 <= len(cleaned) <= 80:
                self.slots["item"] = cleaned
                self.violations.append("fallback:item")

    def _summary(self) -> str:
        parts = []
        if self.slots.get("vehicle"):
            parts.append(str(self.slots["vehicle"]))
        if self.slots.get("mileage"):
            parts.append(f"{int(self.slots['mileage']):,} {self.mileage_unit}")
        if self.slots.get("condition"):
            parts.append(f"condition: {self.slots['condition']}")
        if self.slots.get("ownership"):
            parts.append(f"title: {self.slots['ownership']}")
        if self.slots.get("location"):
            parts.append(f"at {self.slots['location']}")
        if self.slots.get("timeline"):
            parts.append(f"timeline: {self.slots['timeline']}")
        body = ", ".join(parts) if parts else "your car"
        return f"So that's a {body}."

    def _spell_ref(self) -> str:
        if not self.lead_ref:
            return ""
        _, _, tail = self.lead_ref.rpartition("-")
        return " ".join(list(tail)) if tail else self.lead_ref

    # ------------------------------------------------------------- output
    async def _say(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        self.transcript.append({"role": "agent", "text": text, "at": self._now().isoformat()})
        chunks = [c for c in guardrails.SENTENCE_SPLIT.split(text) if c.strip()]
        for i, chunk in enumerate(chunks):
            payload = {"type": "text", "token": chunk + " ", "last": i == len(chunks) - 1}
            await self.send(payload)
        self._schedule_nudge()

    def _schedule_nudge(self) -> None:
        if self.settings.silence_nudge_seconds <= 0 or self.nudges_sent >= self.settings.max_nudges:
            return
        self._cancel_nudge()
        seen = self.prompts_seen
        self._nudge_task = asyncio.create_task(self._nudge(seen))

    async def _nudge(self, seen: int) -> None:
        try:
            await asyncio.sleep(self.settings.silence_nudge_seconds)
        except asyncio.CancelledError:
            return
        if self.closed or self.prompts_seen != seen:
            return
        self.nudges_sent += 1
        required = self._required_slot()
        tail = f" {SLOT_BY_KEY[required].question}" if required else ""
        await self._say("Still there? Take your time." + tail)

    def _cancel_nudge(self) -> None:
        if self._nudge_task and not self._nudge_task.done():
            self._nudge_task.cancel()
        self._nudge_task = None

    # ---------------------------------------------------------- endings
    async def _handoff(self, reason: str) -> None:
        self.handoff_reason = reason
        await self._say("Of course - putting you through to the desk now.")
        await self._end("handoff")

    async def _end(self, outcome: str) -> None:
        self.closed = True
        self.stage = "closed"
        self._cancel_nudge()
        handoff = {
            "outcome": outcome,
            "reason": self.handoff_reason,
            "reference": self.lead_ref,
            "slots": self.slots,
            "inspection": self.booked.as_dict() if self.booked else None,
            "violations": self.violations,
            "price_requests": self.price_requests,
        }
        self._write_record(outcome)
        await self.send({"type": "end", "handoffData": json.dumps(handoff)})

    def _write_record(self, outcome: str) -> None:
        record = {
            "call_sid": self.call_sid,
            "session_id": self.session_id,
            "from": self.from_number,
            "to": self.to_number,
            "outcome": outcome,
            "reference": self.lead_ref,
            "slots": self.slots,
            "mileage_unit": self.mileage_unit,
            "inspection": self.booked.as_dict() if self.booked else None,
            "sms_consent": self.sms_consent,
            "violations": self.violations,
            "price_requests": self.price_requests,
            "transcript": self.transcript,
            "ended_at": self._now().isoformat(),
        }
        try:
            self.store.save_transcript(self.call_sid or self.session_id, record)
        except Exception as exc:
            self.violations.append(f"record_failed:{type(exc).__name__}")

    # used by the action webhook
    def summary_record(self) -> dict:
        return {
            "call_sid": self.call_sid,
            "reference": self.lead_ref,
            "slots": self.slots,
            "inspection": self.booked.as_dict() if self.booked else None,
            "outcome": "handoff" if self.handoff_reason else ("complete" if self.closed else "in_progress"),
            "handoff_reason": self.handoff_reason,
        }
