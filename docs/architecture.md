# Architecture

![Architecture](architecture.svg)

## One call, end to end

1. The caller dials the Twilio number. Twilio fetches `POST /voice`.
2. The reply is TwiML: `<Connect action="/connect-action">` wrapping
   `<ConversationRelay url="wss://…/ws">`. The relay attributes are where the phone
   quality comes from:

   | Attribute | Why it is set that way |
   | --- | --- |
   | `turnDetection="true"`, `turnMinSilence="400"` | End the caller's turn on meaning, not on a silence timer, so the agent does not talk over a pause |
   | `interruptible="speech"` | A caller can always cut in. This is the difference between a phone call and a recording |
   | `interruptSensitivity="medium"` | High sensitivity on a noisy line interrupts on a cough |
   | `echoPromptFiltering="true"` | The agent's own voice leaking into the caller's mic must not interrupt it |
   | `ignoreBackchannel="true"` | "yeah", "mm-hm" while the agent talks are not interruptions |
   | `reportInputDuringAgentSpeech="dtmf"` | Keep hearing key presses while speaking, so 0 always reaches the desk |
   | `dtmfDetection="true"` | Press 0 for the desk |
   | `transcriptionProvider="Deepgram"`, `speechModel="nova-3-general"` | Best telephony transcription |
   | `ttsProvider="Google"`, `voice="en-US-Chirp3-HD-Aoede"` | A warm, natural voice rather than the default |
   | `<Parameter name="desk">` | Per-number metadata arrives in the `setup` message |

3. Twilio opens the WebSocket and sends `setup` with the call SID, the caller's number and
   the custom parameters. The server creates a `SellerSession`.
4. Each caller turn arrives as a `prompt` with `last=true`. The session builds a system
   prompt containing the intake script, the slots already filled, any catalogue note and
   any interruption note, then asks the model for one JSON object.
5. The reply is merged (slot extraction), checked by the guardrails (no prices, one
   question), and sent back as `text` tokens. Twilio speaks them.
6. Interruptions arrive as `interrupt` messages; the session stores what was cut off and
   the next turn acknowledges it. Silence is handled by the server's own timer, because a
   silent caller produces no `prompt` at all.
7. When the intake is complete the code - not the model - reads back a summary, creates the
   lead, offers three inspection windows, takes the choice, and asks for SMS consent.
8. If the caller consents, `POST /Messages.json` sends the reference and the slot.
9. The session ends with `{"type":"end","handoffData":{…}}`. Twilio calls
   `/connect-action`; on a human handoff the response is `<Dial>` to the desk, otherwise a
   short goodbye and `<Hangup/>`.

## Why the model returns JSON instead of native tool calls

- The guardrail needs the whole sentence before any of it becomes audio. Buffering one
  reply makes that possible; streaming tokens as the model emits them does not.
- One contract runs on Groq, Gemini, OpenAI or Anthropic without changing the agent.
- The tests can drive the exact same code path with a rule-based stand-in model.

The cost is latency: one full generation per turn rather than token-by-token speech. On a
phone line with a Flash-class model that is a few hundred milliseconds, which is inside
normal conversational turn-taking.

## What is real and what is a stub

Real: the Conversation Relay session, the TwiML, the state machine, the guardrails, the
lead store, the booking logic, the SMS, the transfer.

Stub: the valuation desk (a human promise, not an integration), the vehicle catalogue
(twelve hand-written models), and the desk's CRM (`data/leads.jsonl`).
