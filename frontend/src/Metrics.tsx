import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, type Metrics } from "./api";
import { useLive } from "./Console";
import { ACTION, duration, LANGUAGE, rupees } from "./words";
import { ErrorNote, Skeleton } from "./ui";

const pct = (v: number | null) => (v === null ? "No data yet" : `${v}%`);

export default function MetricsPage() {
  const [m, setM] = useState<Metrics | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => { api<Metrics>("/api/ops/metrics").then((x) => { setM(x); setError(""); }).catch((e: ApiError) => setError(e.message)); }, []);
  useEffect(load, [load]);
  useLive(load);
  if (error && !m) return <div className="p-6"><ErrorNote text={error} retry={load} /></div>;
  if (!m) return <Skeleton />;
  const figure = (label: string, value: string, note: string, lead = false) => (
    <div className="border-line px-5 py-4 max-md:border-b md:border-r md:last:border-r-0"><p className="font-medium text-muted">{label}</p><p className={`mt-1 tabular-nums ${value === "No data yet" ? "text-lg text-muted" : lead ? "text-[34px] leading-tight" : "text-[26px] leading-tight"}`}>{value}</p><p className="mt-1 text-[13px] text-muted">{note}</p></div>
  );
  const under = m.cost.per_rescue !== null && m.cost.per_rescue <= 10;
  return (
    <div className="h-full overflow-y-auto"><div className="mx-auto max-w-6xl space-y-6 p-4 md:p-6">
      <header><h1 className="text-[22px] font-semibold">Rescue results</h1><p className="text-muted">Rescued means booked in the TMS, not yet delivered. Test-hook chats are left out.</p></header>
      {error && <ErrorNote text={error} retry={load} />}
      <section className="grid rounded-lg border border-line md:grid-cols-4" aria-label="Main results">
        {figure("Rescued", pct(m.rescued_rate), `${m.rescued} of ${m.parcels} parcels contacted`, true)}
        {figure("Contacted", String(m.contacted), m.reply_rate === null ? "No chats started yet" : `${m.reply_rate}% replied`)}
        {figure("Resolved", String(m.resolved), `${m.returned} of these are returns`)}
        {figure("Median time to resolve", duration(m.median_from_contact), m.median_from_failure === null ? "Target: under 2 hours" : `${duration(m.median_from_failure)} from the failed attempt`)}
      </section>
      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="Cost per rescued parcel" lead={m.cost.per_rescue === null ? "No data yet" : `${rupees(m.cost.per_rescue)}, ${under ? "within" : "over"} the ₹10 target`}>
          <Table head={["Part", "Count", "Cost"]} rows={[["Messages, at WhatsApp rates", m.cost.messages, rupees(m.cost.message_inr)], ["AI calls, at list price", m.cost.llm_calls, rupees(m.cost.llm_inr)]]} />
          <p className="mt-3 text-[13px] text-muted">An estimate. Our web chat is free to send. Hosting and desk time are not included.</p>
        </Panel>
        <Panel title="Recorded in the TMS" lead={m.within_30_rate === null ? undefined : `First message within 30 minutes: ${m.within_30_rate}% of chats, ${m.within_30} of ${m.contacted}`}>
          <Table head={["Result", "Parcels"]} rows={m.outcomes.map((o) => [ACTION[o.action] ?? o.action, o.count])} empty="No results recorded yet" />
        </Panel>
        <Panel title="By language"><Table head={["Language", "Contacted", "Replied", "Rescued"]} rows={m.languages.map((l) => [LANGUAGE[l.language] ?? l.language, l.contacted, l.replied, l.rescued])} empty="No chats yet" /></Panel>
        <Panel title="Waiting for the desk" lead={`${m.needs_human} open, ${m.opted_out} opted out`}><Table head={["Why", "Chats"]} rows={m.handoffs.map((h) => [h.reason, h.count])} empty="Nothing is waiting" /></Panel>
      </div>
    </div></div>
  );
}
const Panel = ({ title, lead, children }: { title: string; lead?: string; children: ReactNode }) => <section className="rounded-lg border border-line p-5"><h2 className="text-base font-semibold">{title}</h2>{lead && <p className="mt-0.5">{lead}</p>}<div className="mt-3">{children}</div></section>;
const Table = ({ head, rows, empty }: { head: string[]; rows: (string | number)[][]; empty?: string }) => rows.length ? (
  <table className="w-full tabular-nums"><thead><tr className="text-xs text-muted">{head.map((h, i) => <th key={h} className={`pb-1.5 font-normal ${i ? "pl-3 text-right" : "text-left"}`}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((r) => <tr key={String(r[0])} className="border-t border-rule">{r.map((c, i) => <td key={i} className={`py-2 ${i ? "pl-3 text-right" : ""}`}>{c}</td>)}</tr>)}</tbody></table>
) : <p className="text-muted">{empty}</p>;
