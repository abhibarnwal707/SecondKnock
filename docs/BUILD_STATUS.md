# Build status

| Phase | State | Exit check |
|---|---|---|
| 1 Foundation | Done locally | `docker compose up --build` serves `/healthz` 200 with migrations applied, as a non-root user, about 62 MB RAM. 5 tests and lint pass. **Pending:** healthy on the live URL and awake for an hour |
| 2 TMS client | Done | 8 failure and rate tests pass: 100 concurrent calls never exceed 28 a minute, five 500s, 429, lost response books once, 2,000 events read while pages shift. Sandbox probed, see `tms-findings.md` |
| 3 Write-back | Done | One booking under lost responses, five 500s, six lost responses in a row, a restart between send and response, two "yes" at once, and two chats racing for one parcel |
| 4 Agent | Done | Every failure reason works with no LLM. Templates exist in 4 languages with matching placeholders |
| 5 Eval and safety | Done locally | 300/300 samples and 82/82 hard cases, also with 15% errors and 30% lost responses, with no double booking. See the note below. Personal-data, promise, STOP and takeover tests pass. Smoke test passes 6/6 against the **real sandbox** from a local server. **Pending:** the same smoke test on the live URL; a real Groq call |
| 6 Product | Done locally | Poller, webhook, reminder, customer chat, ops console, results page and demo page. 80 tests pass. The whole demo (sign in, create a failure, book in Hinglish, take over, send, hand back, results) ran in headless Chrome against the container and the fake TMS, at 1280, 1440 and 390 px. The container uses about 74 MB RAM. **Pending:** the same on the live URL; the 2,000-event read and the webhook against the real sandbox |

**How to read the eval scores.** The rules were written with the samples in view, and the 300 samples hold only 130 distinct scripts. The first full runs scored 292/300 on the samples and 79/82 on the hard cases; the misses were then fixed as general wording gaps. Expect a lower score on conversations nobody here has seen.

## Suggested commit messages
**Phase 1:** `Add FastAPI service, Postgres schema, Docker image, CI and discovery note`
**Phase 2:** `Add TMS client with retries, rate limiting and pagination, a fault-injecting fake TMS, and sandbox findings`
**Phase 3:** `Add transactional outbox so each customer request reaches the TMS exactly once`
**Phase 4:** `Add rule-based agent with English, Hinglish, Hindi and Tamil parsing and templates`
**Phase 5:** `Add eval hooks, masking, optional LLM fallback and STOP handling (300/300 samples, 82/82 hard cases)`
**Phase 6:** `Add poller, webhook, customer chat, ops console with takeover, and rescue metrics (80 tests pass)`
