# Deploying to Render (free tier)

The service needs a host that can hold a WebSocket. Vercel cannot; Render, Fly, Railway and
any Docker host can. This is the Render path, free plan, no card.

## Steps

1. Sign in at dashboard.render.com with GitHub.
2. **New + -> Web Service -> Build and deploy from a Git repository**, and pick
   `NandakishorBollineni/sellerline` (public).
3. Settings:

   | Field | Value |
   | --- | --- |
   | Name | `sellerline` |
   | Region | Singapore (closest to India) |
   | Branch | `main` |
   | Language | Python 3 |
   | Build command | `pip install -r requirements.txt` |
   | Start command | `uvicorn sellerline.app:app --host 0.0.0.0 --port $PORT --proxy-headers` |
   | Instance type | Free |

4. Environment variables (Environment tab):

   | Key | Value |
   | --- | --- |
   | `LLM_PROVIDER` | `stub` first, then `groq` once the key is in |
   | `LLM_MODEL` | `openai/gpt-oss-120b` |
   | `GROQ_FALLBACK_MODEL` | `llama-3.3-70b-versatile` |
   | `GROQ_API_KEY` | from the vault, never in the repo |
   | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | from the Twilio console |
   | `TRANSFER_NUMBER` | the desk number, E.164 |
   | `VALIDATE_SIGNATURE` | `1` |
   | `PUBLIC_HOST` | leave empty: the app derives `wss://<host>/ws` from the request |

5. Deploy. The URL is `https://sellerline.onrender.com` (or `-xxxx` if the name is taken).
6. In the Twilio console, set the number's **A call comes in** webhook to
   `https://<host>/voice`, method POST.

## The cold start problem, and the fix

Render's free plan spins a service down after about fifteen minutes idle, and the next
request takes 30-60 seconds to wake it. Twilio's webhook times out well before that, so a
caller dialling a sleeping service hears an error.

Two fixes, in order of preference:

- **Keep-alive ping.** `.github/workflows/keepalive.yml` in this repo does it: a scheduled
  GitHub Action that curls `https://<host>/healthz` every ten minutes. It is free on a
  public repository, needs no card and no third-party account, and it is versioned with the
  code. Set the repository variable `SELLERLINE_URL` if the host is not
  `https://sellerline.onrender.com`. UptimeRobot and cron-job.org also work but each needs
  an account, so they are the fallback rather than the first choice.
- **Paid instance** ($7/month at the time of writing). Costs money, so it is the user's
  call, not the agent's.

For the demo video, open the app once (`/healthz`) a minute before recording, and keep the
recording inside the warm window.

## Storage

The free plan has an ephemeral filesystem: `data/leads.jsonl` and the transcripts reset on
each deploy or restart. That is fine for a hackathon demo, and the README says so. A real
deployment would use a database.

## Smoke test after deploy

```bash
curl -s https://<host>/healthz                     # ok
curl -s -X POST https://<host>/voice -d 'To=+1...&From=+91...&CallSid=CA1'   # TwiML with wss://<host>/ws
python -m sellerline.simulate                      # local text-mode call, no Twilio needed
```

With `LLM_PROVIDER=stub` the deployed service answers with the rule-based model. That
proves the hosting, the TwiML and the socket; it does not prove a phone call.
