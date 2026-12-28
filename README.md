# Sellerline

An inbound phone line for a used-car buying desk. The caller wants to sell their car;
the agent takes the intake the valuation desk needs, books an inspection and hands the
call on with a clean record. It never quotes a price, because the number is the valuation
desk's to give, not the phone agent's.

Built for the [Twilio Voice AI Hackathon](https://twilio.devpost.com/) with Twilio
**Conversation Relay** (Track 1: the voice AI agent).

> Northgate Motors is fictional. The catalogue behind the agent is a stub of twelve
> models, and there is no real valuation service on the other end.

## Status, honestly

| Piece | State |
| --- | --- |
| Agent, guardrails, state machine, tools, SMS, handoff | Written and unit-tested |
| End-to-end call over the real Conversation Relay WebSocket protocol | Tested against a local WebSocket client that speaks Twilio's messages (23 tests) |
| A live PSTN call | **Not yet run.** Conversation Relay is not available on a Twilio trial account, and this build was written before the account was upgraded |
| Demo video, Devpost submission | Pending the live call |

So: the protocol handling, the price guardrail, the booking flow and the handoff are
verified in code. What is not verified is the part that needs a paid Twilio account: an
actual phone ringing. This README will say so until that call happens.

## What a call sounds like

1. **Twilio greets.** `welcomeGreeting` asks whether they are calling about selling a car,
   so the agent's first turn is already an answer to a question.
2. **Intake, one question at a time.** What are you selling → year/make/model → mileage →
   condition → title and loan → where it is parked → how soon → best callback window.
   The order is fixed in code (`sellerline/slots.py`), the wording is the model's.
3. **Interruptions.** If the caller talks over the agent, Conversation Relay sends an
   `interrupt`; the session records what was cut off and the next turn acknowledges it
   instead of repeating itself.
4. **Silence.** Conversation Relay sends nothing while a caller is quiet, so the session
   runs its own timer and nudges once or twice, then stops.
5. **"What's it worth?"** The refusal is code, not a prompt: every reply is checked before
   a single token reaches Twilio's TTS (see below).
6. **Confirm, book, text.** A deterministic summary is read back, a lead reference is
   created, three inspection windows are offered, the caller picks one, and - if they
   consent - Twilio Messaging sends the reference and the slot.
7. **Handoff.** "Put me through to a person" (or pressing 0) ends the relay session with
   `handoffData`; the `<Connect action>` webhook then `<Dial>`s the desk. The handoff
   carries the reference, the slots and the transcript path.

## The price guardrail

The valuation desk owns the number. That is enforced three ways:

- **The prompt** tells the model it may never state, estimate or repeat a price.
- **The code** (`sellerline/guardrails.py`) checks the finished reply for money-shaped
  phrases - `$12,500`, `12k`, `nine grand`, `twelve thousand`, `950,000 rupees`, an offer
  verb followed by a number - and replaces the offending sentence with a scripted refusal
  before anything is spoken. Model years, mileage and other units are allowed through.
- **The same pass** enforces one question per turn, because a caller can only answer one.

The reply is generated in full and then spoken in sentence chunks. That costs a few
hundred milliseconds of latency and buys a guardrail that sees the whole sentence. For a
number that must never be said out loud, that is the right trade.

## What is Twilio-native, and what is a stub

| Twilio-native | Stubbed |
| --- | --- |
| Conversation Relay: speech to text (Deepgram nova-3), text to speech (Google Chirp3 HD), turn detection, interruption handling, DTMF | The valuation desk (the price-owning service) - the agent says a human will call, nothing more |
| Programmable Voice TwiML: `<Connect>`, `<ConversationRelay>`, `<Dial>` transfer, `<Parameter>` metadata | The vehicle catalogue: twelve hand-written models in `sellerline/tools.py` |
| Twilio Messaging: the post-call SMS with the reference and slot | The desk's CRM: leads land in `data/leads.jsonl` |
| Request signature validation on the voice and action webhooks | The "desk" phone number - set `TRANSFER_NUMBER` to a real one |

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # fill in GROQ_API_KEY and the Twilio values
export $(grep -v '^#' .env | xargs)

# text mode, no Twilio, no key needed (rule-based stub model)
LLM_PROVIDER=stub python -m sellerline.simulate

# the real server
uvicorn sellerline.app:app --port 8000
```

Point a Twilio number's "A call comes in" webhook at `https://<your-host>/voice`, and set
`PUBLIC_HOST` to that host so the TwiML can build the `wss://` URL for the socket. For
local work, `ngrok http 8000` and set `PUBLIC_HOST` to the tunnel host.

### Configuration that matters

| Variable | Why |
| --- | --- |
| `LLM_PROVIDER` | `groq`, `gemini`, `openai`, `anthropic`, or `stub` (offline, rule-based, used by the tests) |
| `PUBLIC_HOST` | Builds the `wss://…/ws` URL Conversation Relay connects to |
| `TRANSFER_NUMBER` | Where "put me through" dials. Empty means a polite hangup |
| `SILENCE_NUDGE_SECONDS`, `MAX_NUDGES` | How long to wait before checking the caller is still there |
| `VALIDATE_SIGNATURE` | `1` verifies `X-Twilio-Signature` on the webhooks. Leave it on in production |

## Tests

```bash
python -m pytest -q      # 23 tests, no network, no Twilio account
```

- `tests/test_guardrails.py` - prices blocked, years and mileage allowed, two questions cut
  to one, promises scrubbed.
- `tests/test_session.py` - full happy path to a booking, price refusal, human handoff,
  DTMF handoff, interruption note, partial prompts ignored, silence nudge.
- `tests/test_ws_call.py` - boots the real FastAPI app, connects a real WebSocket client,
  speaks Conversation Relay's messages at it, and asserts on what the caller would have
  heard, on the TwiML, and on the `<Dial>` transfer. One test drops the socket mid-call
  and reconnects, and checks the session resumes with its slots intact.
- `tests/test_llm.py` - the Groq provider path and its fallback model.

The stub model exists so those tests can run offline. It is a regex rule engine, not the
model behind a real call.

## Read a call without a phone

`scripts/trace_call.py` runs a whole call through the real session code and prints every
Conversation Relay frame in both directions, the guardrail decisions, the SMS and the
record that gets written. The output is committed as `docs/sample-trace.txt`, so the flow
can be read in the repo:

```bash
python scripts/trace_call.py
```

It uses the offline model. It is a protocol trace, not a recording of a phone call, and
the file says so.

## Layout

```
sellerline/
  app.py          HTTP + WebSocket surface, TwiML, action webhook
  session.py      the call: state machine, turns, guardrails, handoff
  guardrails.py   what the agent may not say
  slots.py        the intake script and slot validation
  llm.py          provider adapter (groq / gemini / openai / anthropic / stub)
  tools.py        catalogue lookup, inspection windows, matching
  store.py        leads.jsonl and per-call transcripts
  twilio_sms.py   the post-call text
  simulate.py     text-mode call
docs/
  architecture.md, architecture.svg, deploy.md, demo-script.md,
  devpost-description.md, sample-trace.txt, youtube.md
scripts/
  trace_call.py
```

## Limits

- The catalogue is twelve models, not an inventory feed.
- The valuation desk is a promise ("they'll call you inside the hour"), not an integration.
- There is no auth on the read side of the lead store; it is a file on disk. A real
  deployment would put the records in a database behind a login.
- One language (en-US). Conversation Relay's `<Language>` element would add more.
- Latency is whatever the model takes, plus one buffered reply. On a phone line that is
  fine at Flash-class speeds and noticeable with a slow model.
- On a free host the service sleeps when idle and takes 30-60 seconds to wake, which is
  longer than Twilio waits for a webhook. Keep it warm with a ping to `/healthz` every ten
  minutes (see `docs/deploy.md`), or run a paid instance.
- The lead store is a file on disk. On a free host it resets on every deploy.

## License

MIT. See `LICENSE`.
