# Assumptions and known limits

## Assumptions to confirm with Dellivery
| Assumption | Where to change it |
|---|---|
| Slots start at 09:00, 12:00 and 16:00 India time | `SLOT_START` in `app/agent/dates.py` |
| One reminder after 60 minutes, then the desk after 60 more | `REMINDER_AFTER_MINUTES`, `HANDOFF_AFTER_MINUTES` |
| A chat message costs ₹0.115 plus 18% tax (WhatsApp's India rate) | `message_rate_inr`, `message_tax_rate` in `app/config.py` |
| ₹90 to the US dollar, used only to show LLM list prices | `usd_inr` in `app/config.py` |
| With no language on file, the city decides the first message | `CITY_LANGUAGE` in `app/agent/language.py` |
| When the requested day is a Sunday, we offer the next valid day and wait for a yes | `schedule` in `app/agent/machine.py` |

## Known limits
- **Accuracy:** about 88% on conversations written after the rules, see [first runs](../eval/first-runs.md). The usual failure is a clarifying question or a handoff, not a wrong write.
- **Hindi and Tamil** wording has not been checked by a native speaker.
- **"Rescued" means booked, not delivered.** The sandbox does not report delivery results.
- **Masking has a gap.** Messages that look like an address never go to the LLM, but an address with no number, place word or known city could be missed.
- **LLM limit:** 100 calls a day per model on the free plan. We stop at 80 and carry on with rules.
- **A booked slot cannot be changed by the bot.** The TMS would accept a second booking, so the desk handles changes.
- **Real WhatsApp, voice calls, and checks before a delivery** are not built.
