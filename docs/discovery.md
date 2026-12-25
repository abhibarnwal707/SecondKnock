# Discovery note: NDR rescue pilot at Dellivery

## The problem
Dellivery ships for 2,000 D2C brands. About 18% of cash-on-delivery (COD) orders fail on the first attempt. Forty people phone those customers from a spreadsheet and reach about 35%, usually after the parcel is already marked for return. Each return costs the brand ₹150 to ₹200, and brands are leaving over it.

**Why it matters most:** most failures can be fixed with one short answer (a day, a landmark, "I'll pay online"), but nobody asks in time or in the customer's language.

## Users
| User | Needs |
|---|---|
| Customers | A short chat in their own language, and to be left alone when they say so |
| NDR desk (Fatima, 40 people) | To see every chat, know which ones need them, and step in |
| Ops head (Ritu) | Rescues, time to resolve and cost per rescue |
| TMS team (Karan) | No overload and no duplicate writes |
| Couriers | One correct instruction per parcel. A double booking gets them penalised |
| Brands | No promises made in their name |

## Today, and with the pilot
**Today:** delivery fails, courier picks a reason, the event waits in a spreadsheet, the desk phones, most calls are missed, the parcel returns.

**Pilot:** the agent reads the failure from the TMS, opens a chat that fits the reason, agrees one outcome, reads it back, and writes it to the TMS once. The desk watches and takes over when needed.

## Success metrics
| Metric | Today | 4-week target | How we measure it |
|---|---|---|---|
| RTO rate, pilot brands | 31% | below 24% | TMS final status, against similar shipments not in the pilot |
| Re-attempt success | not known | above 70% | Delivered / re-attempts we booked |
| Median time to resolve | not known | under 2 hours | First message to TMS confirmation, and from the failed attempt |
| Contacted within 30 minutes | not known | every NDR customer | First message time minus attempt time |
| Cost per rescue | not known | ₹10 or less | (Messages + LLM) / rescued shipments |
| Double bookings, wrong writes | has happened | zero | Audit of the timeline against the TMS |

"Rescued" in our console means *booked in the TMS, not yet delivered*. The sandbox does not report delivery, so the first two rows can only be measured in a live pilot.

## Scope
**In:** chat for all five failure reasons in English, Hinglish, Hindi and Tamil; new slot, corrected address with pincode check, switch to prepaid, confirmed return; one reminder; STOP; TMS write-back with a timeline; ops console with takeover; test hooks and an eval.

**Out:** sending on real WhatsApp, voice calls, courier app changes, taking payments (the TMS sends the link), and the brand's order system.

**Later:** the desk's work starts after a failure. Two more moments could prevent one: checking with the customer before a booked re-attempt, and before the *first* delivery of higher-value COD parcels. The second needs a feed of planned parcels, which the TMS docs do not offer. **Request to Karan: can we get one?**

## Risks
| Risk | What we do |
|---|---|
| The TMS saves a write but we lose the reply, so a retry books twice | One stored idempotency key per action, reused on every retry, plus a database rule allowing one live booking per parcel |
| Personal data reaches an AI provider | Address messages never leave our system. Other text is masked first. The app also works with no AI at all |
| The agent promises something | Customers only ever see fixed, reviewed templates |
| A customer is messaged after STOP | One send function checks the opt-out list immediately before every message |
| The agent misunderstands | It reads back day, slot or address and waits for a yes. Two unclear replies go to a person |
| TMS limit of 30 calls a minute | Shared limiter with live conversations first and syncing second |
| Web chat reply rates may not match WhatsApp's | Treat pilot reply rate as unproven until a real channel test |

## Open questions
1. Can the TMS list parcels planned for tomorrow? *(Karan)*
2. How should a booked re-attempt be moved safely? Until we know, changes go to the desk. *(Karan)*
3. If a delivery fails at 10 pm, message at once or wait until morning? Waiting misses the 30-minute target. *(Ritu)*
4. Is the 31% RTO rate for all orders or only COD? *(Ritu)*
5. Does "one reminder" also cover a check before a booked re-attempt? *(Ritu)*
