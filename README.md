# SecondKnock

An agent that chats with customers after a failed delivery, fixes the problem in their language, and writes one result to Dellivery's TMS.

**Status:** in progress. See [docs/BUILD_STATUS.md](docs/BUILD_STATUS.md).

## Run locally
```
docker compose up --build
```
Open http://localhost:8000 and sign in with any name and the password `localdesk`. The **Demo** page creates a failed delivery and shows the customer's chat beside the ops view. This setup uses a fake TMS that fails at random and loses some responses, so no external keys are needed.

| Page | For |
|---|---|
| `/` | Queue, chat, takeover, order and timeline |
| `/metrics` | Contacted, resolved, rescued %, time to resolve, cost |
| `/demo` | Play the customer |
| `/c/{token}` | The customer's own chat page |

Settings are listed in [.env.example](.env.example). TMS behaviour we measured is in [docs/tms-findings.md](docs/tms-findings.md).

## Tests
```
docker compose up -d db
uv sync
uv run pytest
```

## Eval
```
uv run python -m eval.run            # add --faults for TMS errors and lost responses
```
The 300 sample conversations are not in this repo. Without them, only the 82 hard cases run.
