# Devpost submission copy

**Project name:** Sellerline

**Tagline:** The seller intake line that never guesses a price.

**Track:** Track 1 - The Voice AI Agent

## Inspiration

Every used-car buying desk has the same first phone call: someone wants to sell their car
and wants a number, today. The person answering is usually doing three things at once, and
the details they fail to capture - mileage, title status, where the car actually is - are
the details the valuation desk needs before it can make a real offer. So the caller hears
"we'll call you back", and the desk calls back to ask the same questions again.

## What it does

Sellerline is a phone line that takes that call properly. The agent asks one question at a
time, in the order a valuation desk needs them, handles interruptions, keeps the caller's
units (kilometres stay kilometres), reads the intake back for confirmation, books an
inspection, texts the reference and the slot, and hands the caller to a human when they ask.

It never states a price. The valuation desk owns the number, and that is enforced in code:
every reply is checked for money-shaped phrases before any of it becomes speech.

## How we built it

Twilio Conversation Relay carries the voice: Deepgram nova-3 for speech to text, Google
Chirp3 HD for speech out, Twilio's turn detection for knowing when the caller has finished,
and interruption handling for the moment a caller talks over the agent.

The server is FastAPI with a WebSocket endpoint that speaks Conversation Relay's JSON
protocol. Each caller turn produces one JSON object from the model - what to say, which
slots the caller just filled, and whether they asked for a price or a person. Code, not the
model, decides the order of the questions, refuses prices, keeps it to one question per
turn, reads back the summary, creates the lead, offers the inspection windows and performs
the handoff. Twilio Messaging sends the confirmation text, and the `<Connect action>`
webhook `<Dial>`s the desk on a human handoff.

The reply is generated in full and then spoken in sentence chunks. That is a deliberate
trade: a few hundred milliseconds of latency for a guardrail that sees the whole sentence.

## Challenges

- **A price that must never be said.** Prompt instructions leak. The answer was to make the
  price ban a property of the code: pattern checks for currency, "12k", "nine grand",
  "twelve thousand", "950,000 rupees" and offer verbs, with model years and mileage allowed
  through, plus a scripted refusal that redirects to the next question.
- **Silence.** Conversation Relay sends nothing while a caller is quiet, so the agent would
  sit in silence forever. The session runs its own timer and nudges, at most twice.
- **Interruptions.** Being interrupted mid-question and then repeating the whole question is
  what makes voice agents feel dumb. The interrupt message carries the fragment that was
  cut off, and the next turn acknowledges it instead of restarting.

## What's next

A real valuation-desk integration in place of the stub, a second language through
Conversation Relay's `<Language>` element, and an SMS-first version for desks that would
rather text the caller than book a slot.

## Built with

twilio-conversation-relay, twilio-voice, twilio-messaging, python, fastapi, websockets,
groq, deepgram, google-tts

## Reading the flow without a phone

`scripts/trace_call.py` runs a whole call through the real session code and prints every
Conversation Relay frame in both directions, the guardrail decisions, the SMS and the
record written at the end. Its output is committed as `docs/sample-trace.txt`.

## Honest status

The agent, guardrails, booking and handoff are covered by 23 tests that run without a
Twilio account, including a full call driven over a real WebSocket against the real
Conversation Relay protocol. The demo video shows a live call on a paid Twilio account;
Conversation Relay is not available on a free trial, which is why the build waited on the
account upgrade.
