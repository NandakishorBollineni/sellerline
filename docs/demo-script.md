# Demo video script (under three minutes)

Rule from the judges: show a live call working in the first 10-15 seconds. So the video
opens mid-call, not on a title card.

Recording notes: screen-record the phone (or a softphone window) and the terminal side by
side. Narration must describe what is on screen at that moment. No music. Cut every pause
longer than a second.

| Time | On screen | Narration |
| --- | --- | --- |
| 0:00 | Call connects, the agent says "Northgate Motors, this is Maya. Are you calling about selling a car?" Caller: "Yeah, I want to sell my Creta." | "This is a real call to a real Twilio number. The caller wants to sell a car." |
| 0:08 | Agent asks for the year and model, one question. Caller answers. Terminal shows the `prompt` message arriving and the `text` tokens going back. | "Twilio's Conversation Relay is doing the listening and the speaking. My server only sends text." |
| 0:20 | Caller interrupts mid-question: "Sorry - before that, just tell me what you'll pay for it." Agent stops, refuses, and returns to the question. | "The one thing this agent must never do is guess a price. Watch what happens when the caller pushes." |
| 0:32 | Terminal: guardrail line, the refusal, and the price counter ticking to 1. | "That refusal is not a prompt instruction. Every reply is checked in code for money-shaped phrases before a single token reaches text-to-speech." |
| 0:45 | Caller gives mileage in kilometres; the agent repeats it back in kilometres. | "It keeps the caller's units, and it never invents a spec: the catalogue lookup behind it is a stub and the README says so." |
| 0:58 | Caller: "How soon do you need it?" Agent answers briefly and comes back to the intake. | "Off-script questions get a short answer, then it steers back. One question per turn, enforced in code." |
| 1:10 | Agent reads back the summary and asks "Did I get that right?" Caller: "Yes." | "Before anything is booked, the desk's requirements are read back to the caller." |
| 1:22 | Agent gives the reference, offers three inspection windows. Caller picks one. | "Then it books an inspection and takes consent to text." |
| 1:35 | Phone shows the SMS arriving with the reference and the slot. | "Twilio Messaging sends the reference. Consent was asked for, and the text carries the opt-out." |
| 1:45 | Caller: "Actually, can I talk to someone?" Agent: "Of course - putting you through to the desk now." Second phone rings (the desk). | "And the handoff is a real transfer: the relay session ends with handoff data and Twilio dials the desk." |
| 2:00 | Cut to the lead record: slots, reference, inspection, transcript path, violations empty. | "Every call leaves a clean record: the slots, the booking, the transcript, and a count of how often the caller tried to get a price out of it." |
| 2:12 | Architecture diagram. | "Twilio carries the voice: speech to text, text to speech, turn detection, interruption. My server owns the conversation, the guardrails and the handoff." |
| 2:30 | Terminal: `pytest -q`, 18 passed. | "Eighteen tests run without a Twilio account: the protocol, the guardrail, the booking, the handoff, the silence nudge." |
| 2:42 | Number on screen. | "The number is in the submission. Call it and try to get a price out of it." |

## Shot list to prepare before recording

- [ ] Twilio number live, webhook pointed at the deployed host
- [ ] Server on the paid account with the model key set
- [ ] Desk phone (or a second softphone) ready to ring for the transfer shot
- [ ] Terminal window showing server logs at readable size
- [ ] Phone mirroring on, notifications off
- [ ] Caller script rehearsed so the take is under three minutes
