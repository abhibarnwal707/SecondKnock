# SecondKnock

An agent that chats with customers after a failed delivery, fixes the problem in their language, and writes one result to Dellivery's transport system (TMS).

**Live:** https://secondknock-25hk.onrender.com. No sign-in needed: it opens on the desk, and **Demo** lets you play the customer. All data is from the TMS sandbox. It runs on free hosting, so the first visit after a quiet spell can take a minute.

- Chats in English, Hinglish, Hindi and Tamil, in the customer's own script
- Books a new slot, corrects an address with a pincode check, switches to online payment, or confirms a return
- Never books twice, even when the TMS loses its reply to a write that worked
- Respects STOP, never offers discounts or refunds, and keeps phone numbers and addresses away from the AI provider
- Gives the desk a live queue, takeover, a timeline for every parcel, and cost per rescue

## Results
| Check | Result |
|---|---|
| Conversations written after the rules, scored once | **35 of 40 (88%)** with the LLM, 32 of 40 without |
| The 300 supplied samples, after tuning | 300 of 300 |
| Our 222 harder cases, after tuning | 222 of 222 |
| The same 522 with TMS errors and lost replies | 522 of 522, **0 double bookings** |
| Estimated cost per rescue at WhatsApp rates | ₹0.67 in the eval |

The first row is the fairest guide to real use. See [first-runs.md](eval/first-runs.md) and the [full report](eval/report.md).

## Run it locally
You need Docker.
```
docker compose up --build
```
Open http://localhost:8000. No sign-in is needed. The **Demo** page creates a failed delivery and shows the customer's chat beside the ops view. This uses a fake TMS that fails at random and loses some replies, so you need no keys.

| Page | For |
|---|---|
| `/` | Queue, chat, takeover, order and timeline |
| `/metrics` | Contacted, resolved, rescued %, time to resolve, cost |
| `/demo` | Play the customer |
| `/c/{token}` | The customer's own chat page |

## Test hooks
On when `EVAL_HOOKS_ENABLED=true`, otherwise 404.
```
POST /api/eval/conversations                 {"awb", "tms_api_key"}  -> {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages   {"text"}                -> {"messages": [{"text"}]}
```
The second call returns once the TMS write is finished. If that takes over 25 seconds, it says the request is being recorded and finishes in the background.

## Tests and eval
You need [uv](https://docs.astral.sh/uv/) and Docker.
```
docker compose up -d db
uv sync
uv run pytest
uv run python -m eval.run --faults
uv run python -m scripts.smoke_eval https://secondknock-25hk.onrender.com   # checks a live deployment
```
The 300 supplied samples are not in this repo. To include them, put `sample_conversations.jsonl` in `data/`.

## Deploy
1. Create a free Supabase project and copy its **Session pooler** URL.
2. In Render, choose **New > Blueprint** and pick this repo. It reads [render.yaml](render.yaml) and asks for the secrets.

| Variable | Notes |
|---|---|
| `DATABASE_URL` | Required. Use a password with only letters and numbers |
| `APP_SECRET` | Required. Render generates it. Changing it breaks stored opt-outs |
| `OPS_PASSWORD` | Required. Console sign-in |
| `OPEN_DESK` | `true` skips the sign-in, so anyone with the link can use the console. Set for this demo in `render.yaml`. Keep `false` with real customers |
| `TMS_API_KEY` | From `POST /v1/sandbox/tenants` |
| `GROQ_API_KEY` | Optional. Without it the app uses rules only |
| `OUTREACH_ENABLED` | `false` by default. `true` messages customers automatically |

All settings are in [.env.example](.env.example). Tone, languages and allowed actions for each brand are in [config/brands.yaml](config/brands.yaml).

## Documents
[Discovery note](docs/discovery.md) · [Architecture](architecture.md) · [What the TMS really does](docs/tms-findings.md) · [Assumptions and limits](docs/assumptions.md)
