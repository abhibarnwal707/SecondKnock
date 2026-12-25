# Walkthrough notes

## Role-play: "You rescheduled a customer wrongly"
Open the parcel in the console first and speak from its timeline.

1. **Say what happened.** "Parcel X was booked for Saturday evening. The customer wanted Friday. They got no delivery on Friday, and one courier made a wasted trip."
2. **Own it.** "That is our system's mistake, not your team's or the customer's."
3. **Show the evidence.** The timeline has the customer's message, what we read back, their yes, and the TMS confirmation. It shows whether we misread the message or they agreed to the wrong day.
4. **Fix it now.** "Your desk calls the customer today and Karan moves the booking. The bot won't write a second one, because that would double-book the courier."
5. **Prevent it.** "I'll add this wording to our tests today, check every booking with similar wording this week, and send you the count by tomorrow."

**Do not** blame the LLM, promise compensation, or say it cannot happen again.

## Scoping trade-offs
| Choice | Why | Cost |
|---|---|---|
| Fixed templates, not free AI text | A brand was once billed for a discount someone promised | Replies sound less personal |
| Rules first, LLM second | Private, fast, almost free, and works if the AI is down | More work to cover new wording |
| Changes after booking go to the desk | The TMS accepts a second booking | More work for the desk |
| Our own web chat | Real WhatsApp needs approval we could not get in 5 days | Reply rates are unproven |
| One instance | Simple and correct for a pilot | Must change before a full rollout |
| No voice calls | Costs money, and chat had to be right first | Customers who ignore chat still need the desk |

## What I would measure in week 1
| Measure | Target | Act if |
|---|---|---|
| Wrong or double bookings | 0 | Any: pause automatic outreach and review |
| Messages after STOP | 0 | Any: stop all sending |
| Contacted within 30 minutes | 90% or more | Below 75% |
| Reply rate by language | Learn the baseline | One language is far behind |
| Handoffs and their reasons | Falling | One reason dominates |
| Re-attempts actually delivered | Above 70% | Below 60%: read those chats |
| Cost per rescue | ₹10 or less | Above ₹10 |

Also read 50 chats by hand each day, some from every language. Compare RTO with similar parcels outside the pilot, not only with last month.
