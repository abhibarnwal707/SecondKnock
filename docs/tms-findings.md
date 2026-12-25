# What the TMS sandbox really does

Measured on 26 December 2026 (IST) with `scripts/tms_probe.py` on a throwaway tenant. About 45 calls; none failed, so the failure behaviour below the line is tested against our fake TMS instead.

| Question | Result | What we do |
|---|---|---|
| Sunday | `422 SUNDAY` | Refuse it in code first |
| Past date or 4 days ahead | `422 BAD_DATE`, message gives the allowed range | Same |
| Unknown slot | `422 BAD_SLOT` | Same |
| Unserviceable pincode | `GET /v1/pincodes` gives `valid` and `serviceable`; an address write gives `422 NOT_SERVICEABLE` | Check before proposing |
| Same idempotency key, same body | First result returned, one booking | Reuse one stored key |
| Same key, **different body** | `200` with the *first* result. The new body is silently ignored | Never change a row's payload |
| **New key, second booking** | Accepted. `next_attempt` moves and the timeline gains a second booking | Our database allows one live booking per parcel |
| **RTO after a booking, or a booking after an RTO** | Both accepted | A second database rule blocks this |
| After an address update or prepaid switch | Status stays `NDR`, `next_attempt` stays null | Offer a delivery slot next |
| Address without a landmark | Accepted | We still collect it, as the desk asked |
| Re-attempt after opt-out | `409 OPTED_OUT` | Stop, and treat the customer as opted out |
| Opt-out sent twice | Accepted, two timeline entries | Send once |
| Largest page | 50, larger values are cut to 50 | 40 calls to read all 2,000 |
| Unknown AWB | `/v1/shipments` gives 404; `/v1/ndr?awb=` gives an empty list | Both become "not found" |
| Bad key | `401 UNAUTHORIZED` | 401 |

## Test NDRs are not realistic
`POST /v1/sandbox/ndr` always returns the **same phone number**, the same Mumbai address (400013) and the remark "Phone switched off", whatever the reason. So:

- A STOP by phone number would silence every later test. Opt-outs for eval conversations and demo parcels are therefore scoped to phone **and** AWB. Normal parcels use the phone alone.
- The courier remark can contradict the reason. We use a remark only when it fits the reason.
- A corrected address is often in another city. We derive the city from the pincode and include it in the read-back, so the customer confirms everything once.

## Not observed
No 500, 429 or lost response happened during the probe, so the `Retry-After` format on the real service is unconfirmed. Whether an NDR moves to `closed` was not tested.
