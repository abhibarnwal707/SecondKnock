# Build status

| Phase | State | Exit check |
|---|---|---|
| 1 Foundation | Done locally | `docker compose up --build` serves `/healthz` 200 with migrations applied, as a non-root user, about 62 MB RAM. 5 tests and lint pass. Live and healthy. **Pending:** an uptime monitor to keep it awake |
| 2 TMS client | Done | 8 failure and rate tests pass: 100 concurrent calls never exceed 28 a minute, five 500s, 429, lost response books once, 2,000 events read while pages shift. Sandbox probed, see `tms-findings.md` |
| 3 Write-back | Done | One booking under lost responses, five 500s, six lost responses in a row, a restart between send and response, two "yes" at once, and two chats racing for one parcel |
| 4 Agent | Done | Every failure reason works with no LLM. Templates exist in 4 languages with matching placeholders |
| 5 Eval and safety | Done locally | 300/300 samples and 82/82 hard cases, also with 15% errors and 30% lost responses, with no double booking. See the note below. Personal-data, promise, STOP and takeover tests pass. Smoke test passes 6/6 against the **real sandbox** from a local server. Smoke test passes 6/6 on the live URL, slowest reply 0.8 s. Real Groq calls work from the eval |
| 6 Product | Done locally | Poller, webhook, reminder, customer chat, ops console, results page and demo page. 80 tests pass. The whole demo (sign in, create a failure, book in Hinglish, take over, send, hand back, results) ran in headless Chrome against the container and the fake TMS, at 1280, 1440 and 390 px. The container uses about 74 MB RAM. **Pending:** the same on the live URL; the 2,000-event read and the webhook against the real sandbox |
| 7 Finish | Done locally | 140 new conversations, brand tone, LLM opt-out label, docs. 108 tests pass; 522 of 522 eval conversations, also with TMS faults, 0 double bookings. **Pending:** deploy and repeat the live smoke test |

For expected accuracy on new conversations see [first-runs.md](../eval/first-runs.md).
