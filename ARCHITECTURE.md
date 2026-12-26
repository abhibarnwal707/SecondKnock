# Architecture

```mermaid
flowchart LR
  TMS[(TMS sandbox)] -- poll every 5 min --> P[Poller]
  TMS -. webhook, a hint only .-> P
  P --> DB[(Postgres)]
  C[Customer web chat] <--> S[Conversation service]
  E[Test hooks] <--> S
  S <--> M[State machine]
  M --> R[Rules: language, dates, address, intent]
  M -. masked text, only if rules are unsure .-> L[LLM]
  S --> DB
  DB --> O[Outbox worker] -- one idempotency key per action --> TMS
  D[Ops console] <--> DB
```

**The central rule:** the LLM only labels what a customer means. The state machine decides every action, and every bot reply is a reviewed template. LLM text never reaches a customer or the TMS.

## One message, start to finish
1. Save the message. If the customer opted out, stop there.
2. Check for STOP. It works even while a person has taken over.
3. Read the message with rules. If they are unsure and it cannot contain an address, mask it and ask the LLM for a label.
4. Validate (dates, slot, pincode), read the plan back, and wait for a yes.
5. In one transaction, save the decision, the event and an outbox row holding a new idempotency key.
6. Send the write. Say "booked" only after the TMS confirms it.

## Why a booking cannot happen twice
| Failure | Protection |
|---|---|
| The TMS saves the write but we lose the reply | The retry reuses the stored key and payload, and we read the shipment to check |
| The app restarts in the middle of a write | The row is picked up again with the same key |
| "Yes" arrives twice, or in two chats | One lock per chat, plus a database rule: one live booking per parcel |
| A return is requested after a booking | A second database rule allows a booking or a return, not both. The desk takes over |

## Code map
| Part | Where | What it does |
|---|---|---|
| TMS client | `app/tms/client.py`, `limiter.py` | Retries with backoff, 429 handling, 28 calls a minute per key |
| Intake | `app/tms/poller.py`, `app/api/webhooks.py` | Reads every page of failures; a webhook is only a hint |
| Agent | `app/agent/` | Language, intent, dates, address and pincode, state machine, masking, templates |
| Write-back | `app/tms/outbox.py` | One stored key per action; reads the shipment back when a reply is lost |
| Reminders | `app/services/reminders.py` | One reminder, then the desk |
| Console and chat | `app/api/ops.py`, `chat.py`, `frontend/src/` | Queue, filters, takeover, timeline, metrics, customer chat |
| Test hooks | `app/api/eval.py` | The two `/api/eval` endpoints, behind `EVAL_HOOKS_ENABLED` |
| Brand settings | `config/brands.yaml` | Tone, languages and allowed actions |

## Data model
```mermaid
erDiagram
  tenants ||--o{ shipments : "one per TMS key"
  shipments ||--o{ conversations : has
  conversations ||--o{ messages : has
  conversations ||--o{ outbox : queues
  shipments ||--o{ events : "timeline, by AWB"
  tenants ||--o{ opt_outs : has
  conversations ||--o{ llm_calls : logs
  shipments {
    string ndr_id "unique per tenant"
    string awb
    string reason_code
    string phone_hash "never the number"
  }
  conversations {
    string state
    string language
    json proposal "awaiting a yes"
    bool bot_paused
  }
  outbox {
    string action
    string idempotency_key "unique, never changes"
    string status "pending, sending, unknown, confirmed, rejected"
  }
```
Postgres holds everything, including the job queue. TMS keys are stored encrypted.

## Safety
- Phone numbers, addresses, pincodes and emails are masked before any LLM call and in every log line.
- Bot replies are fixed templates, so it cannot offer a refund or discount. A desk message that sounds like a promise needs a second confirmation.
- STOP is checked before anything else and blocks all later messages.
- The console can require a password. The public demo runs with `OPEN_DESK=true`, which skips it; it holds sandbox data only.

## Deployment
One Docker image (API plus built web app) on Render, with Postgres on Supabase. Migrations run at start. CI runs lint, tests and the image build.

## Trade-offs
| Choice | Why | Cost |
|---|---|---|
| Fixed templates, not free AI text | A brand was once billed for a discount someone promised | Replies sound less personal |
| Rules first, LLM second | Private, fast, almost free, and works if the AI is down | More work to cover new wording |
| Postgres as the job queue | The decision and the write are saved in one transaction; no extra service | Polling the table; one instance |
| Changes after booking go to the desk | The TMS accepts a second booking | More work for the desk |
| Automatic outreach for new failures only | A backlog blast would bury the desk | Old failures need a click |
| Our own web chat | The brief asks for a WhatsApp-style web chat | Reply rates on a real channel are unproven |
| Open console on the demo | Reviewers can try it without a password | Anyone with the link can use it; sandbox data only |
| No voice calls | Costs money, and chat had to be right first | Silent customers still need the desk |

## Limits
- **One instance, one process.** The rate limiter and chat locks are in memory. Running more needs them moved to Postgres.
- **Free hosting.** The app sleeps after 15 idle minutes unless something visits it. Polling and reminders pause while it sleeps; saved work resumes when it wakes.
- **30 TMS calls a minute per key.** Reading all 2,000 events takes 40 calls. Live chats go first.
