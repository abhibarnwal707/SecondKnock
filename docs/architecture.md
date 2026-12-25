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

## Limits
- **One instance, one process.** The rate limiter and chat locks are in memory. Running more needs them moved to Postgres.
- **Free hosting.** The app sleeps after 15 idle minutes unless something visits it. Polling and reminders pause while it sleeps; saved work resumes when it wakes.
- **30 TMS calls a minute per key.** Reading all 2,000 events takes 40 calls. Live chats go first.
