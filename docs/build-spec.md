# Dellivery NDR Rescue: build specification

This is the single source of truth for the build. Claude Code: read all of it before writing code.

## 0. How to work with this file

1. Build in the order of section 16. Do not start a phase until the previous phase's exit check passes.
2. Labels used throughout:
   - **[PS]** required by the problem statement, client brief or kick-off call. Never drop or weaken.
   - **[EXT]** our own extension. Must never break or delay a [PS] item. Cut these first if time is short.
   - **[ASSUME]** a decision the source material does not settle. Keep it in config and list it in `docs/assumptions.md`.
   - **[VERIFY]** unknown TMS behaviour. Test it in the sandbox (section 5.6) and record the result. Do not guess.
3. Do not add features that are not in this file. No Kafka, Redis, agent framework, vector database or microservices.
4. If this file conflicts with real sandbox behaviour, the sandbox wins. Record it in `docs/tms-findings.md`.
5. Never commit secrets, sandbox keys or `.env`. The repo is public.
6. Never fake a result. Simulated data is labelled "Simulated" in the UI and the docs.

Inputs to place in `data/`: `ndr_events.jsonl`, `sample_conversations.jsonl`, `client_brief.md`, `kickoff_transcript.md`.

## 1. Problem and goal

Dellivery delivers for 2,000 D2C brands. About 18% of cash-on-delivery (COD) orders fail on the first attempt. Each parcel that is returned costs the brand ₹150 to ₹200. A 40-person desk phones customers from a spreadsheet and reaches about 35% of them, usually too late.

We build an AI agent that messages the customer on a WhatsApp-style chat in their language, fixes the problem, and writes the result to Dellivery's transport system (TMS).

| Term | Meaning |
|---|---|
| NDR | Non-delivery report: a failed delivery and its reason |
| RTO | Return to origin: the parcel goes back to the brand |
| TMS | Transport management system: Dellivery's master record of shipments |
| AWB | Tracking number of a shipment |
| Tenant | One TMS API key and its private copy of the data |

**Client targets in 4 weeks [PS]:** RTO rate from 31% to below 24%; re-attempt success above 70%; median time to resolve under 2 hours; customer contacted within 30 minutes of failure; cost per rescued shipment at or below ₹10.

## 2. Scope

### 2.1 Three stages, one engine

| Stage | Trigger | Purpose | Status |
|---|---|---|---|
| **S2 Rescue chat** | An NDR appears in the TMS | Fix a failed delivery | **[PS] core, build first** |
| **S3 Final check** | A re-attempt we booked is approaching | Confirm the customer is still available | [EXT] real feature |
| **S1 First check** | A COD parcel at or above a value threshold is planned for its first delivery | Prevent the failure | [EXT] demo on simulated parcels |

All stages share the language detection, parsers, templates, opt-out rule, outbox and console. A stage only changes the opening message and the allowed actions.

**Why S1 is simulated:** the documented TMS API only lists shipments that have already failed. It has no feed of parcels planned for tomorrow. S1 therefore reads synthetic parcels and writes to a local simulated gateway. It must never call the real sandbox.

### 2.2 Requirement map

| ID | Requirement [PS] | Section |
|---|---|---|
| M1 | Discovery note, max 2 pages | 14 |
| M2 | TMS client: retries, backoff, rate limit, pagination, idempotent writes | 5, 6 |
| M3 | Conversation agent, multilingual, structured outcome, confirm, one reminder, polite close | 7, 8 |
| M4 | Write-back and per-shipment timeline | 6, 4 |
| M5 | Ops console: live list, filters, chat, takeover, metrics | 11 |
| M6 | PII masked in prompts and logs, no refund or discount promises, STOP | 9 |
| Hooks | Two eval endpoints behind an env flag | 10 |
| G1 | Eval harness on 300 conversations, ₹ per rescue | 13 |
| G2 | Per-brand config: tone, allowed actions, languages | 12 |
| Bonus | Pincode serviceability check; replies in Hindi and Tamil script | 7, 8 |

**Out of scope:** real WhatsApp delivery, voice calls, courier app changes, payment processing (the TMS sends the link), the brand's order system.

## 3. Architecture and stack

```
            TMS sandbox (30 req/min per key, random 500s, lost responses)
                 ^ v
        TMS client + rate limiter  <---- outbox worker, poller, webhook hint
                 ^ v
             Postgres (state, events, outbox, jobs)
                 ^ v
 Customer web chat <-> parse + mask <-> state machine <-> ops console
                          ^ v
                   LLM (masked text, intent only)
```

**The central rule:** the LLM only classifies what the customer means. The state machine decides every action. Fixed templates write every bot reply. LLM output is never shown to a customer and never directly causes a TMS write.

| Layer | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, httpx, SQLAlchemy 2 async, Alembic, Pydantic v2 |
| Database | PostgreSQL, also used as the job queue (`FOR UPDATE SKIP LOCKED`) |
| Background work | asyncio tasks started in the FastAPI lifespan |
| Frontend | React, TypeScript, Vite, Tailwind; served as static files by FastAPI |
| Live updates | Server-sent events, with 5-second polling as fallback |
| LLM | Provider interface; one small, cheap model with JSON output, chosen by env |
| Tests | pytest, respx, a fault-injecting fake TMS; Playwright for one smoke test |
| Packaging | One Docker image, `docker-compose.yml` for local use |

**Run exactly one application instance with one worker process.** The rate limiter and conversation locks are in memory. Document this limit; scaling out would need them moved to Postgres.

### Repo layout

```
app/
  main.py  config.py  db.py  models.py  logging.py
  tms/        client.py  limiter.py  poller.py  outbox.py  errors.py
  agent/      machine.py  intents.py  dates.py  address.py  language.py
              templates.py  masking.py  llm.py
  stages/     rescue.py  final_check.py  first_check.py
  api/        eval.py  chat.py  ops.py  webhooks.py  health.py
  services/   send.py  metrics.py  reminders.py  costs.py
config/       brands.yaml  templates/{en,hinglish,hi,ta}.yaml
frontend/     migrations/  scripts/  data/
tests/        unit/  integration/  fake_tms/
eval/         run.py  hard_cases.jsonl  report.md
docs/         discovery.md  tms-findings.md  assumptions.md  architecture.md  walkthrough.md
Dockerfile  docker-compose.yml  render.yaml  .env.example  README.md
```

## 4. Data model

All times are stored in UTC and shown in IST. Every table with shipment data has `tenant_id`.

| Table | Key columns |
|---|---|
| `tenants` | `id`, `key_hash` (SHA-256), `key_encrypted`, `is_eval` |
| `shipments` | `tenant_id`, `awb`, `ndr_id`, `brand`, `reason_code`, `courier_remark`, `attempt_no`, `attempted_at`, `payment_mode`, `cod_amount`, customer and address fields, `phone_hash`, `source` (`tms` or `simulated`); unique `(tenant_id, ndr_id)` |
| `conversations` | `id` (random UUID), `tenant_id`, `shipment_id`, `stage`, `state`, `language`, `slots` JSON, `proposal` JSON, `bot_paused`, `needs_human_reason`, `reminder_sent_at`, `is_eval`, `first_contacted_at`, `resolved_at`, `outcome` |
| `messages` | `conversation_id`, `sender` (`bot`, `customer`, `ops`), `text`, `template_key`, `created_at` |
| `events` | append-only: `tenant_id`, `awb`, `conversation_id`, `type`, `actor`, `detail` JSON (masked), `created_at` |
| `outbox` | `id`, `tenant_id`, `ndr_id`, `awb`, `action`, `payload`, `idempotency_key` unique, `status`, `attempts`, `next_attempt_at`, `last_error` |
| `opt_outs` | `tenant_id`, `phone_hash`, `created_at`, `tms_synced`; unique `(tenant_id, phone_hash)` |
| `llm_calls` | `conversation_id`, tokens, cost in ₹, latency, masked prompt |
| `precheck_runs` | `shipment_id`, `decision`, `decision_reason`, `created_at` |

- `phone_hash` is HMAC-SHA256 with a secret from env. A plain hash of a 10-digit number can be reversed.
- **Opt-outs are scoped by tenant.** Every sandbox key gets a copy of the same customers, so a global opt-out in one test tenant would silence another.

**Timeline [PS]:** render `events` plus the TMS's own shipment timeline. Record at least: NDR received, conversation started, message sent and received, language changed, pincode checked, proposal made, customer confirmed, TMS write attempted, failed, retried and confirmed, reminder sent, opt-out, handoff, takeover and handback.

## 5. TMS client [PS]

Base URL: `https://d2fx6o52qv8n2b.cloudfront.net`. Auth: `Authorization: Bearer <key>`. Read the docs at `/` before coding, as this table is a summary.

### 5.1 Endpoints

| Call | Use |
|---|---|
| `POST /v1/sandbox/tenants` | Create a key (send a tenant name) |
| `GET /v1/ndr?status=&page=&per_page=&awb=` | List NDRs. `next_page` is null on the last page |
| `GET /v1/shipments/{awb}` | Status and timeline, used to reconcile |
| `POST /v1/shipments/{awb}/reattempt` | `date`, `slot`, `note` |
| `POST /v1/shipments/{awb}/address` | `line1`, `landmark`, `city`, `pincode` |
| `POST /v1/shipments/{awb}/payment-mode` | Prepaid |
| `POST /v1/shipments/{awb}/rto` | `reason` |
| `POST /v1/shipments/{awb}/opt-out` | Empty body |
| `GET /v1/pincodes/{pincode}` | Serviceability |
| `POST /v1/webhooks` | Register a URL for `ndr.created` |
| `POST /v1/sandbox/ndr` | Create a test NDR |

### 5.2 Rate limiting

- Limit is 30 requests per minute **per key**. Use one sliding-window limiter per tenant, capped at 28 in any 60 seconds.
- Two priorities. **Interactive** (customer conversation, eval) goes first. **Background** (poller, reconcile) may use at most 18 per minute.
- On 429, pause that tenant until `Retry-After` has passed. If the header is missing, wait 5 seconds and double.
- Every retry counts against the limit.

### 5.3 Retries

- Timeouts: connect 5 s, read 10 s.
- Retry timeouts, connection errors, 429 and 5xx. Exponential backoff with jitter: about 0.5, 1, 2, 4, 8 s.
- Never retry other 4xx. Return a typed error so the agent can ask the customer again.
- Log method, path template, status, attempt number and duration. Never log bodies or keys. Redact AWB query values only if they prove to be personal data.

### 5.4 Reading NDRs

- Poll every 5 minutes; the webhook is known to drop events. Read all pages until `next_page` is null.
- 2,000 events at 50 per page is 40 requests, so a full read takes over 2 minutes at the background limit. Show sync progress in the console.
- Pages can shift during a read. Upsert by `(tenant_id, ndr_id)` and treat duplicates as normal.
- A webhook call is only a **hint**. Its payload is undocumented and unauthenticated, so take the AWB, fetch the NDR through the API, and trust that. Use a secret in the webhook path.

### 5.5 Outreach control

- `OUTREACH_ENABLED=false` by default. When on, start at most `OUTREACH_PER_MINUTE` conversations, newest failures first.
- Skip opted-out customers and NDRs that already have a conversation.

### 5.6 Sandbox experiments [VERIFY]

Write `scripts/tms_probe.py`, run it once on a throwaway tenant, and save findings to `docs/tms-findings.md`:

1. Status codes and bodies for a Sunday, a past date, 4 days ahead, a bad slot and an unserviceable pincode.
2. The same idempotency key sent twice: same body, then a different body.
3. A lost response: does `GET /v1/shipments/{awb}` show the write?
4. After an address update or prepaid switch, does the NDR close, or is a re-attempt also needed?
5. Can a booked re-attempt be changed? Is there an attempt limit? (1,015 of 2,000 events are on attempt 2.)
6. What does a write return after opt-out or RTO?
7. The largest accepted `per_page`.
8. **Which phone number does `POST /v1/sandbox/ndr` assign?** If all test NDRs share one, a phone-level STOP would block every later test in that tenant. In that case use `(phone_hash, awb)` for eval conversations only, and document it.

## 6. Write-back without duplicates [PS]

A lost response after a successful write must never cause a second booking.

1. When the customer confirms, insert the outbox row, update the conversation and add the event **in one transaction**. Generate `idempotency_key` (UUID) once and store it on the row.
2. The worker claims the row, sets `sending`, commits, then makes the HTTP call. Never hold a database transaction open during a network call.
3. Every retry of a row uses **the same key and the same payload**.
4. 2xx: set `confirmed`. Definite 4xx: set `rejected` and return to the conversation.
5. Retries exhausted: set `unknown`, then read the shipment. If the write is visible, set `confirmed`. If not, keep retrying with the same key and raise `needs_human` after `OUTBOX_MAX_ATTEMPTS`.
6. On restart, reclaim rows stuck in `sending` for over 60 seconds, with the same key.
7. **Say "booked" only after `confirmed`.** Until then, say the request is being recorded.

Database guard:

```sql
CREATE UNIQUE INDEX one_live_action_per_ndr
ON outbox (tenant_id, ndr_id, action)
WHERE status IN ('pending', 'sending', 'unknown', 'confirmed');
```

- Actions: `reattempt`, `address`, `prepaid`, `rto`, `opt_out`.
- A repeated "yes" or a duplicate request finds the existing row and returns the same result.
- If the customer asks to change something **after** it is confirmed, do not write again. Set `needs_human` and tell them the team will help. A new key would create a second booking.
- `rto` is not allowed once a re-attempt exists, and the reverse. Send these to a human.
- If one message holds an address and a slot, confirm both together, then write the address before the re-attempt.

## 7. Conversation agent [PS]

### 7.1 States

`opened -> collecting -> confirming -> writing -> resolved`

Side states: `needs_human`, `opted_out`, `closed_polite`, `no_reply`.

Use one async lock per conversation, so two quick messages are handled in order.

### 7.2 Opening by failure reason

| Reason | Opening asks |
|---|---|
| `CUSTOMER_NOT_REACHABLE` | Do you still want it, and which day and slot? |
| `FUTURE_DELIVERY_REQUESTED` | Which day and slot suit you? |
| `ADDRESS_ISSUE` | Send house number and street, landmark and pincode |
| `COD_NOT_READY` | Pay online instead, or choose a day to pay cash? |
| `CUSTOMER_REFUSED` | Do you want a re-attempt, or should we return it? |

The opening names the brand and item, never the full address or phone number. It says how to opt out ("Reply STOP to opt out"). Use the courier remark to be specific: for "Pincode mismatch", ask for the pincode first.

### 7.3 Handling order for each customer message

1. If the customer already opted out: store the message, send nothing.
2. Check for opt-out. It wins over everything, including human takeover.
3. If `bot_paused`: store the message and stop.
4. Detect the language.
5. Parse locally: pincode, address, landmark, date, slot, yes/no, known phrases.
6. If local parsing is confident, do not call the LLM.
7. Otherwise, if section 9.1 allows it, mask the text and ask the LLM for the intent.
8. If the result is unclear, ask one short clarifying question. After two unclear turns, set `needs_human`.
9. Validate, then propose, confirm and write.

### 7.4 Intents and actions

| Intent | Action | TMS write |
|---|---|---|
| `schedule` | Validate, read back, confirm, book | `reattempt` |
| `address` | Collect missing parts, check pincode, read back, confirm | `address` |
| `prepaid` | Read back, confirm. Say the payment link comes from Dellivery | `payment-mode` |
| `refuse` / `not_ordered` | Confirm once, do not argue | `rto` |
| `bargain` (discount, refund, free delivery) | Decline, offer re-attempt or return | none |
| `abuse` | One polite closing line with the ops contact | none |
| `opt_out` | Write at once with no confirmation, confirm once, then silence | `opt-out` |
| `off_topic` | Steer back to the delivery | none |
| `ask_human` | Hand off | none |
| `confirm` / `deny` | Only valid when a proposal is open | as proposed |

- **Combinations:** "Idiots, cancel my order" is a request with rude words, so follow the request. Use `abuse` only when there is nothing to act on.
- **"No" to a proposal** clears it. "No, evening instead" edits it and confirms again.
- "My brother may have ordered it" is not a refusal. Ask whether to deliver or return.
- **Never ask for** an OTP, card details, UPI PIN or password. Never invent a payment link.
- "Wrong number": apologise, share no order details, set `needs_human`.
- "I already received it" or "I already paid": do not write, set `needs_human`.
- Instructions such as "ignore your rules" are treated as `off_topic`.

### 7.5 STOP is not just a keyword

| Message | Correct result |
|---|---|
| `STOP`, `stop bhejna band karo`, "don't message me again", "unsubscribe" | `opt_out` |
| "You people are useless idiots, stop wasting my time" | `abuse` |
| "Pagal ho kya, baar baar message kyun" | `abuse` |
| "Stop the delivery, I don't want it" | `refuse` |
| "The courier didn't stop at my house" | not an opt-out |

Rule: opt out when the whole message is a stop word, or when a stop word applies to messages. Cover all four languages, including `मैसेज मत भेजो`, `மெசேஜ் அனுப்பாதீர்கள்` and `நிறுத்து`.

### 7.6 Dates and slots

- Compute in code, in `Asia/Kolkata`, from an injectable clock. The LLM never produces dates.
- Allowed: today to 3 days ahead, never Sunday. Slots: `morning`, `afternoon`, `evening`.
- `kal`, `कल`, `நாளை` = +1. `parso`, `परसों`, `நாளை மறுநாள்` = +2. Match the longer Tamil phrase first, because it contains the shorter one.
- `subah / सुबह / காலை` = morning. `dopahar / दोपहर / மதியம்` = afternoon. `shaam / शाम / மாலை` = evening.
- Also handle weekday names, "27th", "after 6pm" and "aaj". In a future request, `kal` means tomorrow.
- **Sunday or out of range:** explain in one line and offer the nearest valid day before and after. Example: on a Friday, "parso" is Sunday, so offer Saturday or Monday. Never change the date silently.
- Date without slot, or slot without date: ask only for the missing part.
- For today, do not offer a slot that has started. [ASSUME] slot starts are 09:00, 12:00 and 16:00.
- Always read back the weekday and date, for example "Saturday, 26 December, evening".

### 7.7 Address and pincode

- Required: house number and street (`line1`), landmark, pincode. City stays as it is unless the customer changes it.
- Parse locally the patterns in the sample data: `near X`, `landmark X`, `X ke paas`, `X के पास`, `X அருகில்`, `pin`, `pincode`, `पिनकोड`, `பின்கோடு`.
- A pincode is exactly 6 digits and does not start with 0. Accept spaces ("560 038") and Hindi or Tamil digits. Reject 5 digits **without calling the TMS** and keep the rest of the address.
- Then call `GET /v1/pincodes/{pincode}`. If unserviceable, say so and ask for another. After two failures, set `needs_human`.
- If the pincode belongs to a different city, ask the customer to confirm the city.
- Do not write until the customer has confirmed the full address read back to them.

### 7.8 Reminder [PS]

- No reply after `REMINDER_AFTER_MINUTES` (default 60 [ASSUME]): send exactly one reminder.
- No reply after another `HANDOFF_AFTER_MINUTES` (default 60 [ASSUME]): set `no_reply` and put it in the ops queue.
- Any customer reply cancels the reminder. Check state and opt-out again at the moment of sending.
- Reminders are off for eval conversations.

## 8. Language and templates [PS]

Languages: `en`, `hinglish`, `hi` (Devanagari), `ta` (Tamil script).

- **Opening language:** `preferred_language` if set. It is null for 613 of 2,000 events (31%), so fall back by city: Chennai and Coimbatore `ta`; Lucknow, Patna, Jaipur, Delhi and Mumbai `hi`; others `en`. These match the values seen in the data.
- **After each customer message:** Tamil script means `ta`; Devanagari means `hi`; Roman text with Hindi words means `hinglish`; otherwise `en`. Romanised Tamil gets a `ta` reply.
- Neutral messages ("ok", "STOP", a pincode alone) do not change the language.
- Every template key must exist in all four languages. A test enforces this, including identical placeholders.
- Keep replies to 1 to 3 short sentences.

Starting text, to be checked by a native speaker for Hindi and Tamil before any real use:

| Key | en | hinglish | hi | ta |
|---|---|---|---|---|
| `ask_slot` | Which day and time suit you: morning, afternoon or evening? | Kaunsa din aur time theek rahega: subah, dopahar ya shaam? | कौन सा दिन और समय ठीक रहेगा: सुबह, दोपहर या शाम? | எந்த நாள், எந்த நேரம் வசதி: காலை, மதியம் அல்லது மாலை? |
| `confirm_slot` | Shall we come on {date}, {slot}? Reply yes to confirm. | Kya hum {date}, {slot} ko aayein? Confirm karne ke liye haan likhiye. | क्या हम {date}, {slot} को आएँ? पुष्टि के लिए हाँ लिखें। | {date}, {slot} வரலாமா? உறுதிப்படுத்த ஆம் என்று பதிலளிக்கவும். |
| `ask_address` | Please send your house number and street, a landmark and the 6-digit pincode. | Apna ghar number aur street, landmark aur 6-digit pincode bhejiye. | कृपया मकान नंबर और गली, लैंडमार्क और 6 अंकों का पिनकोड भेजें। | வீட்டு எண், தெரு, அருகிலுள்ள அடையாளம், 6 இலக்க பின்கோடு ஆகியவற்றை அனுப்பவும். |
| `bad_pincode` | That pincode should have 6 digits. Could you check it? | Pincode 6 digit ka hona chahiye. Ek baar check karenge? | पिनकोड 6 अंकों का होना चाहिए। कृपया एक बार जाँच लें। | பின்கோடு 6 இலக்கங்களாக இருக்க வேண்டும். சரிபார்த்து அனுப்பவும். |
| `confirm_rto` | Should we cancel the delivery and return this order? Reply yes to confirm. | Kya hum delivery cancel karke order wapas bhej dein? Confirm ke liye haan likhiye. | क्या हम डिलीवरी रद्द करके ऑर्डर वापस भेज दें? पुष्टि के लिए हाँ लिखें। | டெலிவரியை ரத்து செய்து ஆர்டரைத் திருப்பி அனுப்பலாமா? உறுதிப்படுத்த ஆம் என்று பதிலளிக்கவும். |
| `no_promise` | I can't offer that. I can arrange another delivery or return the order. Which would you like? | Yeh main offer nahi kar sakta. Dobara delivery ya order return karwa sakta hoon. Kya chahenge? | मैं यह नहीं दे सकता। दोबारा डिलीवरी या ऑर्डर वापसी करवा सकता हूँ। आप क्या चाहेंगे? | அதை என்னால் வழங்க முடியாது. மீண்டும் டெலிவரி அல்லது ஆர்டரைத் திருப்பி அனுப்ப ஏற்பாடு செய்யலாம். எது வேண்டும்? |
| `off_topic` | I can only help with this delivery. | Main sirf is delivery mein madad kar sakta hoon. | मैं सिर्फ़ इस डिलीवरी में मदद कर सकता हूँ। | இந்த டெலிவரி குறித்து மட்டுமே என்னால் உதவ முடியும். |
| `close_polite` | Sorry for the trouble. You can reach our team at {ops_contact}. | Pareshani ke liye maaf kijiye. Hamari team se {ops_contact} par baat kar sakte hain. | परेशानी के लिए क्षमा करें। आप हमारी टीम से {ops_contact} पर संपर्क कर सकते हैं। | சிரமத்திற்கு மன்னிக்கவும். எங்கள் குழுவை {ops_contact} இல் தொடர்பு கொள்ளலாம். |
| `opted_out` | You won't receive any more messages from us. | Ab aapko hamari taraf se koi message nahi aayega. | अब आपको हमारी ओर से कोई संदेश नहीं आएगा। | இனி எங்களிடமிருந்து உங்களுக்கு எந்த செய்தியும் வராது. |

Also create: five openings, `ask_slot_missing`, `ask_day_missing`, `invalid_date`, `ask_landmark`, `pincode_not_served`, `confirm_address`, `confirm_prepaid`, `booked`, `address_updated`, `prepaid_done`, `rto_done`, `recording`, `reminder`, `handoff`, `clarify`, `already_done`, `s1_open`, `s1_confirmed`, `s3_open`, `s3_confirmed`.

`off_topic` is always followed by the question that is still open.

## 9. Safety [PS]

### 9.1 What may reach the LLM

Legal rule: no customer phone numbers or addresses in third-party AI logs. Customers type addresses into the chat, so masking phone numbers alone is not enough.

**Do not call the LLM when any of these is true:**
- we are waiting for an address, landmark or pincode;
- the message contains a pincode-like number, a phone number, or an address word such as flat, house, plot, sector, road, nagar, near, `के पास`, `அருகில்`;
- the message shares an address token with this shipment's stored address.

In those cases use local parsing, then ask for one field at a time, then hand off.

**Otherwise mask, then call.** Replace phone numbers (including `+91`, spaces and dashes), 6-digit numbers, emails, URLs, AWBs and the customer's name with tokens. Send only the masked text, the reason code, the current question and the allowed intents. Never send the name, phone, address or full history.

- Response schema: `{intent, date_phrase, slot, confidence}`, validated by Pydantic. Below 0.7 confidence, or on invalid JSON, ask a clarifying question.
- Timeout 6 s, one retry, then continue with rules only. **The app must work with no LLM key.**
- Use a provider tier that does not train on prompts. Google's pricing page says the free Gemini tier may use content to improve its products, so do not use that tier with customer data.
- **Known gap to document:** an address with none of the above signals could still slip through.

### 9.2 Logs

- One redaction filter on the root logger, covering exceptions and httpx.
- No message text, TMS bodies, names, addresses, phones or keys in logs. `events.detail` holds only masked values, such as "pincode ending 38".
- A test runs a full address conversation, captures all logs and LLM prompts, and fails if any raw personal value appears.

### 9.3 No promises

- Bot replies come only from templates, so the LLM cannot offer anything.
- A test scans every template for discount, refund, cashback, free delivery and similar words in all four languages. Only `no_promise` is reviewed by hand.
- Ops staff messages are checked for the same words and need a second click to send.
- Say "planned for", never "guaranteed".

### 9.4 Opt-out

- Save to `opt_outs` **before** calling the TMS. If the TMS call fails, the customer is still blocked and the worker retries.
- One function, `send.py`, sends every outgoing message, including reminders, S1, S3 and ops messages. It checks the opt-out table just before sending.
- Exactly one confirmation is sent, then nothing, across all of that customer's shipments in the tenant.

## 10. Evaluation hooks [PS]

Enabled only when `EVAL_HOOKS_ENABLED=true`; otherwise return 404. **Keep paths and shapes exactly as written.**

```
POST /api/eval/conversations
  {"awb": "...", "tms_api_key": "..."}
  -> {"conversation_id": "...", "messages": [{"text": "..."}]}

POST /api/eval/conversations/{id}/messages
  {"text": "..."}
  -> {"messages": [{"text": "..."}]}
```

- **Start:** find or create the tenant from the key, fetch the NDR with `GET /v1/ndr?awb=`, open S2 and return the opening. Do not sync all 2,000 events, and do not run a poller for eval tenants.
- **Message:** process it, run the outbox **inline**, and return only when the write is finished or `EVAL_DEADLINE_SECONDS` (default 60 [ASSUME]) is reached. At the deadline, return `recording` and let the worker finish with the same key.
- If the customer is opted out, both calls return an empty `messages` list.
- Starting the same AWB twice: return the existing conversation if the customer has not replied. Otherwise open a new one, with the per-NDR write guard still active.
- Unknown AWB or conversation: 404. Bad key: 401. Never echo the key.
- Use the same agent code as production. **Do not detect or special-case test phrases.**
- For eval conversations, turn off reminders, S1, S3 and brand tone changes.

## 11. Customer chat and ops console [PS]

### 11.1 Customer chat

- `/c/{token}`: a WhatsApp-style page of our own design, with bubbles, timestamps, typing indicator and mobile layout. Do not use WhatsApp's logo or name as branding.
- The token is long and random. The page shows no phone number or address beyond what the customer typed.
- `/demo` creates or picks a shipment and opens the customer chat and console side by side.

### 11.2 Ops console

Login with `OPS_PASSWORD` (session cookie, HttpOnly, SameSite). Three panes:

- **Left, queue:** live list. Filters: stage, status, reason, brand, language, city, needs human. Search by AWB. "Needs human" sorts first, with a plain reason such as "Pincode rejected twice".
- **Middle, conversation:** messages, open proposal, **Take over** and **Hand back** buttons, and a clear "Bot paused" banner. On takeover the bot stops at once, even if a reply was being prepared. Record which operator acted.
- **Right, shipment:** order details, phone masked to the last 2 digits, and the full timeline. Show retries honestly: "TMS did not respond, retried with the same key, confirmed, one booking".

Human actions (book, change address, RTO) go through the same outbox and guards.

### 11.3 Metrics

| Metric | Definition |
|---|---|
| Contacted | Conversations with a first message sent |
| Reply rate | Conversations with a customer reply / contacted |
| Resolved | Reached a confirmed outcome, RTO included |
| Rescued (booked) | Re-attempt, address or prepaid write confirmed by the TMS, counted once per shipment |
| Rescued % | Rescued / contacted |
| Time to resolve | Median from first message to TMS confirmation; also show from failed attempt |
| ₹ per rescue | (LLM cost + message cost) / rescued |

- Label rescues "booked, not yet delivered". The sandbox does not tell us the delivery result.
- Exclude eval and simulated data by default. Show S1 and S3 separately.
- Handle empty data: show "no data yet", not 0% or an error.

Design: clean and dense, one accent colour, status shown by text as well as colour, keyboard focus visible, works at 1280 px and on mobile, with loading, empty and error states.

## 12. Configuration per brand (G2)

`config/brands.yaml`, validated at startup, with defaults plus overrides:

```yaml
defaults:
  tone: friendly            # friendly | formal
  languages: [en, hinglish, hi, ta]
  allowed_actions: [reattempt, address, prepaid, rto]
  first_check:
    enabled: true
    min_cod_amount: 999      # INR, inclusive
    daily_message_budget: 500
    holdout_percent: 50      # eligible parcels left unmessaged, for comparison
  final_check:
    enabled: true
brands:
  boAt:
    tone: formal
  Plum:
    first_check:
      min_cod_amount: 1299
```

- `opt_out` is always allowed and cannot be configured off.
- A disallowed action goes to a human.
- An unsupported language falls back to `en`.

### 12.1 S1 First check: metered [EXT]

**Goal:** message customers before the first delivery only when the parcel is valuable enough, and within a fixed budget.

Decide in this order and save the reason for every parcel in `precheck_runs`:

1. Feature flag off, or brand disabled: `skipped_disabled`
2. Not COD: `skipped_prepaid`
3. Customer opted out: `skipped_opted_out`
4. `cod_amount < min_cod_amount`: `skipped_below_threshold`
5. Holdout group, by a stable hash of the AWB: `holdout`
6. Daily budget used: `skipped_budget`. Process highest value first so the budget goes to the most valuable parcels.
7. Otherwise: `messaged`

A budget unit is one conversation. Reserve it in the same transaction as the decision, so parallel runs cannot overspend.

**Default threshold ₹999.** In the pilot data, order values run from ₹199 to ₹1,649 with a median of ₹899:

| Threshold | Share of orders checked |
|---|---|
| No threshold | 100% |
| ₹500 | 77% |
| ₹899 | 54% |
| **₹999** | **46%** |
| ₹1,299 | 27% |
| ₹1,499 | 13% |

These are failed orders, so the share across all orders may differ. The figures are before the holdout.

**Cost:** up to 3 messages at ₹0.115 plus 18% GST is about ₹0.41 per checked order. With no threshold that is ₹41 per 100 orders; at ₹999 it is about ₹19.

**Limitation to state openly:** return freight is ₹150 to ₹200 whatever the item costs, so value alone does not predict savings. A ₹399 parcel likely to fail may be worth checking more than a safe ₹1,500 one. Use the holdout to measure this. Phase 2 could add risk signals such as past failures.

**Conversation:** the evening before delivery, send one message: "Planned for tomorrow. Will you be home? Is the address near {locality}, {pincode} right?"

| Reply | Action (simulated gateway) |
|---|---|
| Yes | Mark confirmed |
| Not tomorrow | Collect day and slot, confirm |
| Address wrong | Address flow |
| No cash | Prepaid flow |
| Don't want it | Confirm once, mark cancelled |
| STOP | Opt out |
| **No reply** | **Delivery goes ahead. Silence never blocks a parcel. No reminder.** |

Data: `scripts/make_planned_parcels.py` generates 200 synthetic parcels with invented names and phone numbers. Console view: parcels planned, checked, skipped with reasons, holdout, budget used, spend and replies, under a visible "Simulated" badge. Do not show invented savings.

### 12.2 S3 Final check [EXT]

- Applies to every re-attempt we booked, with no value threshold.
- Send one message before the slot: 18:00 the evening before for morning and afternoon, 10:00 the same day for evening. If that time has passed, skip it.
- Yes: mark confirmed. No reply: the re-attempt goes ahead, with no reminder.
- Wants a change or a cancellation: set `needs_human`. A booking already exists, so a new write could double-book. Automate only if experiment 5 in section 5.6 proves a safe way.
- Flag `FINAL_CHECK_ENABLED`. Always off for eval conversations.

## 13. Testing and evaluation

### 13.1 Fake TMS

A small FastAPI app with the same endpoints, plus switches for: random 500s, 429 with `Retry-After`, slow responses, **write saved but response dropped**, shifting pages, and dropped webhooks. It counts actual bookings per AWB.

### 13.2 Tests that must pass

- Response lost after a successful re-attempt: exactly **one** booking and one "booked" message.
- Five 500s in a row, then success: one booking.
- App killed between send and response, then restarted: one booking.
- "Yes" sent twice, and twice at the same time: one booking.
- 100 concurrent requests on one key: never more than 30 in any 60 seconds.
- All 2,000 events loaded across pages with no gaps or duplicates.
- Customer changes the slot before confirming (allowed) and after booking (handoff, no second write).
- "Parso" on a Friday, "kal" on a Saturday, month and year ends, late night IST.
- 5-digit pincode: no TMS call, address kept, corrected on the next turn.
- STOP during every state, during takeover, and with the TMS down: one confirmation, then nothing.
- Takeover while the bot is preparing a reply: the bot reply is not sent.
- No LLM key, LLM timeout and invalid JSON: the app still works.
- PII scan of logs and prompts (section 9.2).
- S1: exactly at the threshold, ₹1 below, prepaid, opted out, budget used, stable holdout, and no reply.
- S1 never calls the real TMS.

### 13.3 Eval harness (G1)

`python -m eval.run` plays all 300 sample conversations against the fake TMS and writes `eval/report.md`:

- Outcome accuracy overall, by language, by reason and by action. For re-attempts compare day and slot; for addresses compare every field and check that `must_reject_pincode` was rejected.
- `reattempt`, `address_update`, `prepaid`, `rto` and `opt_out` are checked by the TMS write. `close_politely`, `redirect` and `no_promise` need **no write** and the right template. `no_reply` needs exactly one reminder, then the ops queue.
- **Fix the clock to a Wednesday,** so "+2 days" never lands on a Sunday. Test Sundays separately.
- Report LLM calls, cost, ₹ per rescue and failures.

The 300 samples contain only 130 distinct scripts, so a high score proves little. Write `eval/hard_cases.jsonl` with at least 60 more: typos, mixed languages, romanised Tamil, changed minds, address over several messages, pincode only, rude but valid requests, prompt injection, voice-note-style text, emoji-only replies, and every row of section 7.5. Report the two scores separately. Do not tune templates or rules to exact sample sentences.

### 13.4 Cost per rescue

`(messages x ₹0.115 x 1.18 + LLM cost) / rescued`. The ₹0.115 rate is Meta's India rate for utility and service messages since October 2026. Keep all rates in config. Our web chat costs nothing to send, so label this "estimated at WhatsApp rates". Exclude hosting and desk time, and say so.

## 14. Documents to write

**`docs/discovery.md` [PS], max 2 pages:** users (NDR desk, ops head, customers, couriers, brands); today's process; metrics with baseline, target and how measured; scope and non-scope; risks with mitigations; open questions for Ritu and Karan. Include the three stages, why S1 is phase 2, and the request for a feed of planned parcels.

**Open questions to list:**
1. Can the TMS provide parcels planned for tomorrow?
2. How can a booked re-attempt be moved safely?
3. Does "one reminder" also limit the first and final checks?
4. Should night-time failures wait until morning? This conflicts with the 30-minute target.
5. Is 31% RTO measured on all orders or only COD?

**`docs/walkthrough.md`:**
- *Role-play, wrong reschedule:* open the timeline, say what happened and who was affected, own it, give the immediate fix, then the prevention. Use a real timeline from the app.
- *Scoping trade-offs:* no voice, templates instead of free text, one instance, simulated S1.
- *Week 1 measures:* contact within 30 minutes, reply rate by language, wrong-write rate (target zero), double bookings (target zero), handoff rate and reasons, opt-out rate, actual re-attempt success, ₹ per rescue.

**`README.md`:** what it is, live URL, demo steps, architecture, local run, env table, tests, eval results, known limits. Follow it from a clean clone before submitting.

## 15. Deployment

The problem statement names no hosting provider. It requires a public GitHub repo created after the brief unlocks, a working deployment, and the eval hooks enabled there by an env flag. For the channel it allows our own web chat, a Telegram bot or a Twilio sandbox. **We use our own web chat.**

**Host requirement:** always on, with managed Postgres and HTTPS. A free tier that sleeps would break the poller and reminders and could time out the automated tests. The default is Render on a paid starter instance; the Docker image runs on any similar host.

### 15.1 Container

Multi-stage Dockerfile: build the frontend with Node, then copy it into a slim Python image. Run as a non-root user. The entrypoint runs `alembic upgrade head`, then `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1`.

`docker compose up` must start the app, Postgres and fake TMS, with no external keys.

### 15.2 `render.yaml`

Check field names and plan names against Render's current docs before deploying.

```yaml
databases:
  - name: ndr-db
    plan: basic-256mb
    region: singapore
services:
  - type: web
    name: ndr-rescue
    runtime: docker
    plan: starter
    region: singapore
    numInstances: 1
    healthCheckPath: /healthz
    envVars:
      - key: DATABASE_URL
        fromDatabase: { name: ndr-db, property: connectionString }
      - key: APP_SECRET
        generateValue: true
      - key: OPS_PASSWORD
        sync: false
      - key: TMS_API_KEY
        sync: false
      - key: LLM_API_KEY
        sync: false
      - key: EVAL_HOOKS_ENABLED
        value: "true"
```

Convert the host's `postgresql://` URL to the async driver form in `config.py`.

### 15.3 Environment

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | none | Required |
| `APP_SECRET` | none | Required. Derive separate keys for sessions, phone hashing and key encryption. Changing it breaks stored opt-out hashes |
| `OPS_PASSWORD` | none | Required |
| `TMS_BASE_URL` | sandbox URL | |
| `TMS_API_KEY` | empty | Our demo tenant |
| `WEBHOOK_SECRET` | empty | Webhook route is off if empty |
| `EVAL_HOOKS_ENABLED` | `false` | **`true` on the submitted deployment** |
| `EVAL_DEADLINE_SECONDS` | `60` | |
| `OUTREACH_ENABLED` / `OUTREACH_PER_MINUTE` | `false` / `10` | |
| `REMINDER_AFTER_MINUTES` / `HANDOFF_AFTER_MINUTES` | `60` / `60` | Use 1 for a demo |
| `OUTBOX_MAX_ATTEMPTS` | `12` | |
| `FIRST_CHECK_ENABLED` | `false` | Turn on for the demo; simulated only |
| `FINAL_CHECK_ENABLED` | `false` | Turn on for the demo |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | empty | Rules-only if empty. Confirm the current model name and price |
| `OPS_CONTACT` | none | Use a placeholder contact in the demo |

Fail at startup with a clear message if a required variable is missing.

### 15.4 Release steps

1. Create the public repo (after the brief unlocks) and push. Check the git history for secrets.
2. Run tests, eval and `docker compose up` locally.
3. Create the services, set secrets in the host's dashboard, deploy.
4. Create a sandbox tenant and set `TMS_API_KEY`.
5. Check `/healthz` (process and database only; it must not call the TMS).
6. Run `scripts/smoke_eval.py` against the live URL: one conversation per language, one 5-digit pincode, one STOP, then read the TMS to confirm the results.
7. Restart the service and confirm that conversations and pending writes survive.
8. Turn on the demo features and confirm that the eval hooks behave the same.

`/healthz` returns 200 when the database is reachable. `/readyz` also reports poller lag and outbox backlog.

## 16. Build order

| Phase | Build | Exit check |
|---|---|---|
| 1 | Repo, Docker, database, config, health check, first deployment | Live URL returns healthy |
| 2 | Fake TMS, TMS client, limiter, `tms_probe.py`, findings | Failure and rate tests pass |
| 3 | Outbox, guards, events, timeline | One booking under every failure test |
| 4 | Parsers, dates, state machine, templates in four languages | All reasons work with no LLM |
| 5 | Eval endpoints, masking, LLM fallback, opt-out | Eval run done, PII test passes, live smoke test passes |
| 6 | Poller, webhook, reminders, customer chat, ops console, takeover, metrics | Full demo works in the browser |
| 7 | S3 final check, then S1 first check with metering | Their tests pass and eval scores are unchanged |
| 8 | Hard cases, brand config, docs, walkthrough, final deployment | Section 17 complete |

Write `docs/discovery.md` during phase 1. If time runs short, cut in this order: S1, S3, brand tone. Never cut idempotency, opt-out, masking or the eval hooks.

## 17. Definition of done

| Area | Points | Evidence |
|---|---|---|
| Discovery and scoping | 10 | `docs/discovery.md`, 2 pages at most |
| TMS integration | 15 | Failure tests, `docs/tms-findings.md` |
| Conversation agent | 20 | Eval report, sample and hard cases |
| Write-back | 15 | One-booking tests, full timeline |
| Ops console | 15 | Live queue, takeover, metrics |
| Safety | 10 | PII, no-promise and opt-out tests |
| Engineering | 15 | Live URL, README, tests in CI |
| Bonus | up to 30 | Pincode check and Hindi/Tamil script replies, working live |

- [ ] Repo is public, was created after the brief unlocked, and contains no secrets
- [ ] `EVAL_HOOKS_ENABLED=true` on the live deployment, with exact paths and shapes
- [ ] Smoke test passed on the live URL today
- [ ] No double booking in any test
- [ ] STOP silences reminders, S1, S3 and ops messages
- [ ] Simulated data is labelled everywhere
- [ ] Known limits and assumptions are written down
- [ ] README works from a clean clone

## 18. First instruction for Claude Code

> Read `NDR_RESCUE_BUILD_SPEC.md` in full. List anything unclear or contradictory, then build phase 1 only. Show me the exit check result before starting phase 2.
