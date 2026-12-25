"""Numbers for the ops head. Test-hook and simulated chats are left out."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings

BASE = """
WITH c AS (
  SELECT c.*, s.attempted_at FROM conversations c JOIN shipments s ON s.id = c.shipment_id
  WHERE NOT c.is_eval AND s.source <> 'simulated' AND c.first_contacted_at IS NOT NULL
), w AS (
  SELECT o.conversation_id, min(o.confirmed_at) AS done_at, bool_or(o.action IN ('reattempt','address','prepaid')) AS rescued, bool_or(o.action = 'rto') AS returned
  FROM outbox o WHERE o.status = 'confirmed' AND o.action <> 'opt_out' GROUP BY 1
)
"""
MAIN = BASE + """
SELECT count(*) AS contacted,
  count(DISTINCT c.shipment_id) AS parcels,
  count(*) FILTER (WHERE c.customer_replied_at IS NOT NULL) AS replied,
  count(DISTINCT c.shipment_id) FILTER (WHERE w.done_at IS NOT NULL) AS resolved,
  count(DISTINCT c.shipment_id) FILTER (WHERE w.rescued AND NOT w.returned) AS rescued,
  count(DISTINCT c.shipment_id) FILTER (WHERE w.returned) AS returned,
  count(*) FILTER (WHERE c.state = 'opted_out') AS opted_out,
  count(*) FILTER (WHERE c.needs_human_reason IS NOT NULL) AS needs_human,
  count(*) FILTER (WHERE c.first_contacted_at <= c.attempted_at + interval '30 minutes') AS within_30,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM w.done_at - c.first_contacted_at)) FILTER (WHERE w.done_at IS NOT NULL) AS median_from_contact,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM w.done_at - c.attempted_at)) FILTER (WHERE w.done_at IS NOT NULL) AS median_from_failure
FROM c LEFT JOIN w ON w.conversation_id = c.id
"""
LANGUAGES = BASE + "SELECT c.language, count(*) AS contacted, count(*) FILTER (WHERE c.customer_replied_at IS NOT NULL) AS replied, count(*) FILTER (WHERE w.rescued AND NOT w.returned) AS rescued FROM c LEFT JOIN w ON w.conversation_id = c.id GROUP BY 1 ORDER BY 2 DESC"
REASONS = BASE + "SELECT c.needs_human_reason AS reason, count(*) AS count FROM c WHERE c.needs_human_reason IS NOT NULL GROUP BY 1 ORDER BY 2 DESC"
OUTCOMES = BASE + "SELECT o.action, count(*) AS count FROM outbox o JOIN c ON c.id = o.conversation_id WHERE o.status = 'confirmed' GROUP BY 1 ORDER BY 2 DESC"
COST = BASE + """SELECT
  (SELECT count(*) FROM messages m JOIN c ON c.id = m.conversation_id WHERE m.sender <> 'customer') AS messages,
  (SELECT coalesce(sum(l.list_cost_inr), 0) FROM llm_calls l JOIN c ON c.id = l.conversation_id) AS llm_inr,
  (SELECT count(*) FROM llm_calls l JOIN c ON c.id = l.conversation_id) AS llm_calls"""


def share(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


async def metrics(db: AsyncSession) -> dict:
    m = dict((await db.execute(text(MAIN))).mappings().one())
    cost = dict((await db.execute(text(COST))).mappings().one())
    s = get_settings()
    message_inr = cost["messages"] * s.message_rate_inr * (1 + s.message_tax_rate)
    total = message_inr + float(cost["llm_inr"])
    return {
        **{k: (float(v) if k.startswith("median") and v is not None else v) for k, v in m.items()},
        "reply_rate": share(m["replied"], m["contacted"]), "rescued_rate": share(m["rescued"], m["parcels"]), "within_30_rate": share(m["within_30"], m["contacted"]),
        "cost": {"messages": cost["messages"], "message_inr": round(message_inr, 2), "llm_calls": cost["llm_calls"], "llm_inr": round(float(cost["llm_inr"]), 4),
                 "per_rescue": round(total / m["rescued"], 2) if m["rescued"] else None},
        "languages": [dict(r) for r in (await db.execute(text(LANGUAGES))).mappings()],
        "handoffs": [dict(r) for r in (await db.execute(text(REASONS))).mappings()],
        "outcomes": [dict(r) for r in (await db.execute(text(OUTCOMES))).mappings()],
    }
