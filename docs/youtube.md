# YouTube upload

**Title (under 100 characters):**

Sellerline - a Twilio voice agent that takes a seller intake without quoting a price

**Description:**

A used-car buying desk gets the same call every day: someone wants to sell their car and
wants a number, today. Sellerline answers it. The agent asks the valuation desk's questions
one at a time, handles interruptions, keeps the caller's units, reads the intake back, books
an inspection, texts the reference, and hands the caller to a human when they ask.

It never quotes a price. That is enforced in code, not in the prompt: every reply is checked
for money-shaped phrases before any of it becomes speech.

Built for the Twilio Voice AI Hackathon (Track 1: The Voice AI Agent) with Twilio
Conversation Relay - Deepgram speech to text, Google Chirp3 HD speech out, Twilio turn
detection and interruption handling - plus Twilio Messaging for the confirmation text and a
`<Dial>` handoff to the desk.

The dealer is fictional, the catalogue is a twelve-model stub, and the valuation desk is a
promise rather than an integration. The README says all of this.

Code: https://github.com/NandakishorBollineni/sellerline

**Tags:** twilio, conversation relay, voice ai, ai agent, python, fastapi, speech to text,
text to speech, telephony

**Visibility:** Public. **Category:** Science & Technology. **Audience:** not made for kids.
**Chapters:** 0:00 live call · 0:20 the price trap · 1:10 confirm and book · 1:35 the text ·
1:45 handoff to the desk · 2:12 architecture · 2:30 tests

**Recording checklist**

- [ ] Service awake (`/healthz`) a minute before recording
- [ ] Phone mirroring on, notifications off, do-not-disturb on
- [ ] Desk phone or second softphone ready to ring for the transfer shot
- [ ] Terminal font large enough to read at 720p
- [ ] One take, under three minutes, live call in the first 10 seconds
