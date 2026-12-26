import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, post, type Detail, type Queue, type Row, type Status, type TmsView } from "./api";
import { ACTION, ago, clock, dayName, eventText, LANGUAGE, REASON, rupees, STATUS, TMS_EVENT, when } from "./words";
import { ErrorNote, Knocks, Note, Skeleton, StatusPill } from "./ui";

/** Calls back when any chat changes. Uses the live stream, and polls every 5 seconds if it drops. */
export function useLive(onChange: (ids: string[]) => void) {
  const fn = useRef(onChange);
  fn.current = onChange;
  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | undefined;
    const s = new EventSource("/api/ops/stream");
    s.onopen = () => { clearInterval(timer); timer = undefined; fn.current([]); };
    s.onmessage = (e) => fn.current(JSON.parse(e.data));
    s.onerror = () => { timer ??= setInterval(() => fn.current([]), 5000); };
    return () => { s.close(); clearInterval(timer); };
  }, []);
}

const TABS: [string, string][] = [["", "All"], ["needs_human", "Needs you"], ["waiting", "Waiting"], ["with_desk", "With desk"], ["resolved", "Resolved"]];
const EMPTY = { status: "", reason: "", brand: "", language: "", city: "", awb: "", tests: false };

export default function Console({ selected, select, chatOnly = false }: { selected: string | null; select: (id: string | null) => void; chatOnly?: boolean }) {
  const [filter, setFilter] = useState(EMPTY);
  const [queue, setQueue] = useState<Queue | null>(null);
  const [error, setError] = useState("");
  const [limit, setLimit] = useState(40);
  const [lists, setLists] = useState<{ brands: string[]; cities: string[] }>({ brands: [], cities: [] });
  const [detail, setDetail] = useState<Detail | null>(null);
  const [detailError, setDetailError] = useState("");
  const latest = useRef(0);

  const load = useCallback(async () => {
    const mine = ++latest.current;
    const q = new URLSearchParams({ limit: String(limit) });
    for (const [k, v] of Object.entries(filter)) if (v) q.set(k, String(v));
    try {
      const r = await api<Queue>(`/api/ops/queue?${q}`);
      if (mine === latest.current) { setQueue(r); setError(""); }
    } catch (e) { if (mine === latest.current) setError((e as ApiError).message); }
  }, [filter, limit]);
  useEffect(() => { const t = setTimeout(load, filter.awb ? 250 : 0); return () => clearTimeout(t); }, [load, filter.awb]);
  useEffect(() => { api<typeof lists>("/api/ops/filters").then(setLists).catch(() => {}); }, []);

  const current = useRef(selected);
  current.current = selected;
  const open = useCallback(async (id: string) => {
    try { const d = await api<Detail>(`/api/ops/conversations/${id}`); if (current.current === id) { setDetail(d); setDetailError(""); } }
    catch (e) { if (current.current === id) setDetailError((e as ApiError).message); }
  }, []);
  useEffect(() => { setDetail(null); setDetailError(""); if (selected) open(selected); }, [selected, open]);
  useLive((ids) => { load(); if (selected && (!ids.length || ids.includes(selected))) open(selected); });

  async function pick(r: Row) {
    if (r.conversation_id) return select(r.conversation_id);
    try { select((await post<{ conversation_id: string }>(`/api/ops/shipments/${r.shipment_id}/start`)).conversation_id); load(); } catch (e) { setError((e as ApiError).message); }
  }
  const set = (patch: Partial<typeof EMPTY>) => { setLimit(40); setFilter({ ...filter, ...patch }); };
  const extra = (["reason", "brand", "language", "city"] as const).filter((k) => filter[k]).length + (filter.tests ? 1 : 0) + (["not_contacted", "opted_out", "closed", "writing"].includes(filter.status) ? 1 : 0);

  return (
    <div className={`grid h-full min-h-0 ${chatOnly ? "xl:grid-cols-[minmax(0,1fr)_360px]" : "lg:grid-cols-[340px_minmax(0,1fr)] xl:grid-cols-[340px_minmax(0,1fr)_360px]"}`}>
      {!chatOnly && <section aria-label="Queue" className={`min-h-0 flex-col border-line lg:flex lg:border-r ${selected ? "hidden" : "flex"}`}>
        <div className="space-y-3 border-b border-line px-4 pt-4">
          <div className="flex items-baseline justify-between"><h1 className="text-[22px] leading-tight font-semibold">Failed deliveries</h1><span className="text-muted tabular-nums">{queue ? queue.total.toLocaleString("en-IN") : ""}</span></div>
          <input className="field" type="search" placeholder="Search by AWB" aria-label="Search by AWB" value={filter.awb} onChange={(e) => set({ awb: e.target.value })} />
          <details className="group">
            <summary className="text-muted hover:text-ink">Filters{extra ? ` (${extra} on)` : ""}</summary>
            <div className="mt-2 grid grid-cols-2 gap-2">
              <Pick label="Reason" value={filter.reason} set={(reason) => set({ reason })} options={Object.entries(REASON)} />
              <Pick label="Status" value={filter.status} set={(status) => set({ status })} options={Object.entries(STATUS).map(([k, v]) => [k, v.label])} />
              <Pick label="Brand" value={filter.brand} set={(brand) => set({ brand })} options={lists.brands.map((b) => [b, b])} />
              <Pick label="City" value={filter.city} set={(city) => set({ city })} options={lists.cities.map((b) => [b, b])} />
              <Pick label="Language" value={filter.language} set={(language) => set({ language })} options={Object.entries(LANGUAGE)} />
              <label className="flex h-8 items-center gap-2 self-end"><input type="checkbox" checked={filter.tests} onChange={(e) => set({ tests: e.target.checked })} />Test-hook chats</label>
              {extra > 0 && <button className="btn col-span-2" onClick={() => { setLimit(40); setFilter(EMPTY); }}>Clear filters</button>}
            </div>
          </details>
          <div className="-mx-1.5 flex overflow-x-auto text-[13px]" role="group" aria-label="Show">
            {TABS.map(([k, label]) => (
              <button key={k} aria-pressed={filter.status === k} onClick={() => set({ status: k })} className={`shrink-0 border-b-2 px-1.5 pb-2 ${filter.status === k ? "border-ink font-medium" : "border-transparent text-muted hover:text-ink"}`}>
                {label}{k && queue?.counts[k] ? <span className="ml-1 tabular-nums">{queue.counts[k]}</span> : null}
              </button>
            ))}
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {error && <div className="p-3"><ErrorNote text={error} retry={load} /></div>}
          {!queue && !error && <Skeleton />}
          {queue && !queue.rows.length && !error && (
            <div className="p-6 text-muted"><p className="font-medium text-ink">{filter === EMPTY ? "No chats yet" : "No failed deliveries match"}</p><p className="mt-1">{filter === EMPTY ? "Start one from the Demo tab, or choose the status Not contacted to pick a parcel from the TMS." : "Try another tab or clear the filters."}</p></div>
          )}
          <ul>
            {queue?.rows.map((r) => (
              <li key={r.conversation_id ?? r.shipment_id} className="border-b border-rule">
                <button onClick={() => pick(r)} aria-current={selected !== null && selected === r.conversation_id} className={`block w-full px-4 py-3 text-left -outline-offset-2 ${selected && selected === r.conversation_id ? "bg-active" : "hover:bg-raised"}`}>
                  <span className="flex items-baseline justify-between gap-2"><span className="truncate font-semibold">{r.customer || r.awb}</span><span className="shrink-0 text-xs text-muted tabular-nums">{ago(r.updated_at)}</span></span>
                  <span className="mt-0.5 flex items-center gap-2 text-[13px] text-muted"><Knocks attempts={r.attempts} booked={r.booked} /><span className="truncate">{REASON[r.reason] ?? r.reason}, {r.city}</span></span>
                  <span className="mt-1 block truncate text-[13px]">{r.last ? `${{ bot: "Bot: ", ops: "Desk: ", customer: "" }[r.last.sender] ?? ""}${r.last.text}` : `${r.brand}, ${r.item}. Select to start the chat`}</span>
                  <span className="mt-1.5 flex min-w-0 items-center gap-2"><StatusPill status={r.status} />{r.why && <span className="truncate text-xs text-warn">{r.why}</span>}{r.simulated && <span className="pill bg-active">Simulated</span>}</span>
                </button>
              </li>
            ))}
          </ul>
          {queue && queue.rows.length < queue.total && limit < 100 && <div className="p-3"><button className="btn w-full" onClick={() => setLimit(100)}>Show more</button></div>}
          {queue && limit >= 100 && queue.total > 100 && <p className="p-4 text-muted">Showing the first 100. Use the filters to narrow the list.</p>}
        </div>
      </section>}

      {!selected && <section className="hidden place-content-center p-8 text-center lg:grid xl:col-span-2"><p className="font-medium">Choose a failed delivery</p><p className="mt-1 text-muted">Its chat, order and full timeline open here.</p></section>}
      {selected && !detail && <section className="xl:col-span-2">{detailError ? <div className="p-4"><ErrorNote text={detailError} retry={() => open(selected)} /></div> : <Skeleton />}</section>}
      {selected && detail && <Open key={detail.id} d={detail} update={(d) => { setDetail(d); load(); }} back={() => select(null)} />}
    </div>
  );
}

const Pick = ({ label, value, set, options }: { label: string; value: string; set: (v: string) => void; options: string[][] }) => (
  <label className="block text-xs text-muted">{label}<select className="field mt-1 text-sm text-ink" value={value} onChange={(e) => set(e.target.value)}><option value="">All</option>{options.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
);

function Open({ d, update, back }: { d: Detail; update: (d: Detail) => void; back: () => void }) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [side, setSide] = useState(false);
  const [draft, setDraft] = useState("");
  const [warn, setWarn] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const url = `/api/ops/conversations/${d.id}`;
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [d.messages.length]);

  async function run(name: string, path: string, body: unknown = {}) {
    setBusy(name); setError("");
    try { update(await post<Detail>(`${url}/${path}`, body)); return true; }
    catch (e) {
      const x = e as ApiError, found = x.detail as { kind?: string; word?: string } | undefined;
      if (found?.kind === "promise") setWarn(found.word ?? ""); else setError(x.message);
      return false;
    } finally { setBusy(""); }
  }
  async function write(confirm: boolean) { if (draft.trim() && await run("send", "messages", { text: draft, confirm })) { setDraft(""); setWarn(""); } }

  return (
    <>
      <section aria-label="Chat" className={`min-h-0 flex-col ${side ? "hidden xl:flex" : "flex"}`}>
        <header className="flex min-h-14 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-4 py-2">
          <button className="btn lg:hidden" onClick={back}>Back</button>
          <div className="mr-auto min-w-0"><h2 className="truncate text-base font-semibold">{d.shipment.customer || "Customer"}</h2><p className="truncate text-xs text-muted">{LANGUAGE[d.language]}, {REASON[d.shipment.reason] ?? d.shipment.reason}{d.is_test ? ", test-hook chat" : ""}</p></div>
          <button className="btn xl:hidden" onClick={() => setSide(true)}>Order and timeline</button>
          {d.paused ? <button className="btn" disabled={!!busy} onClick={async () => { if (await run("back", "handback")) { setDraft(""); setWarn(""); } }}>Hand back to bot</button> : !d.opted_out && <button className="btn btn-main" disabled={!!busy} onClick={() => run("take", "takeover")}>Take over</button>}
        </header>
        <div className="space-y-2 px-4 pt-3 empty:hidden">
          {d.opted_out && <Note tone="bg-bad-pale text-bad">This customer opted out. Nothing can be sent to them.</Note>}
          {d.paused && !d.opted_out && <Note tone="bg-accent-pale text-accent"><strong className="font-semibold">Bot paused.</strong> {d.paused_by} is handling this chat.</Note>}
          {d.why && !d.opted_out && <Note tone="bg-warn-pale text-warn"><strong className="font-semibold">Needs you:</strong> {d.why}</Note>}
          {error && <ErrorNote text={error} />}
        </div>
        <ol className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-4" aria-label="Messages">
          {d.messages.map((m) => (
            <li key={m.id} className={`flex flex-col ${m.sender === "customer" ? "items-start" : "items-end"}`}>
              <p className={`max-w-[78%] rounded-lg px-3 py-2 break-words whitespace-pre-wrap ${m.sender === "customer" ? "bg-raised" : m.sender === "ops" ? "bg-accent text-white" : "border border-line"}`}>{m.text}</p>
              <span className="mt-1 text-xs text-muted">{{ customer: "Customer", bot: "Bot", ops: "Desk" }[m.sender]}, {clock(m.at)}</span>
            </li>
          ))}
          <div ref={end} />
        </ol>
        {d.proposal && <div className="mx-4 mb-3 rounded-md bg-raised px-3 py-2"><span className="text-xs text-muted">Waiting for the customer to say yes to</span><p>{d.proposal}</p></div>}
        <form className="border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); write(false); }}>
          {warn && (
            <div role="alert" className="mb-2 flex flex-wrap items-center gap-2 rounded-md bg-warn-pale px-3 py-2 text-warn">
              <span className="mr-auto">“{warn}” can sound like a promise. Brands do not allow offers, refunds or guarantees.</span>
              <button type="button" className="btn text-ink" onClick={() => setWarn("")}>Edit</button><button type="button" className="btn text-ink" disabled={!!busy} onClick={() => write(true)}>Send anyway</button>
            </div>
          )}
          <div className="flex items-end gap-2">
            <textarea aria-label="Message to the customer" className="min-h-10 flex-1 resize-none rounded-md border border-control px-3 py-2 disabled:bg-raised" rows={2} maxLength={2000} disabled={!d.paused || d.opted_out} value={draft}
              placeholder={d.opted_out ? "The customer opted out" : d.paused ? "Write to the customer" : "Take over to write to the customer"} onChange={(e) => { setDraft(e.target.value); setWarn(""); }}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); write(false); } }} />
            <button className="btn btn-main h-10" disabled={!d.paused || d.opted_out || !draft.trim() || !!busy}>Send</button>
          </div>
        </form>
      </section>

      <aside aria-label="Order and timeline" className={`min-h-0 overflow-y-auto border-line xl:block xl:border-l ${side ? "block" : "hidden"}`}>
        <div className="p-4 xl:hidden"><button className="btn" onClick={() => setSide(false)}>Back to chat</button></div>
        <Order d={d} />
        <DeskActions d={d} busy={!!busy} run={(body) => run("act", "actions", body)} />
        <Timeline d={d} />
      </aside>
    </>
  );
}

const Fact = ({ label, children }: { label: string; children: ReactNode }) => <div className="grid grid-cols-[96px_1fr] gap-2 py-1"><dt className="text-muted">{label}</dt><dd className="min-w-0 break-words">{children}</dd></div>;

function Order({ d: { shipment: s } }: { d: Detail }) {
  return (
    <section className="border-b border-line px-4 py-4">
      <h3 className="mb-2 text-base font-semibold">{s.item || "Parcel"} from {s.brand}{s.simulated && <span className="pill ml-2 bg-active">Simulated</span>}</h3>
      <dl>
        <Fact label="AWB"><span className="font-mono text-[13px]">{s.awb}</span></Fact>
        <Fact label="Phone"><span className="tabular-nums">{s.phone}</span></Fact>
        <Fact label="Address">{[s.line1, s.landmark, `${s.city} ${s.pincode}`].filter(Boolean).join(", ")}</Fact>
        <Fact label="Payment">{s.payment_mode === "COD" ? `Cash on delivery, ${rupees(s.amount)}` : `Online, link sent by Dellivery, ${rupees(s.amount)}`}</Fact>
        <Fact label="Failed">{s.attempted_at ? when(s.attempted_at) : "Unknown"}, attempt {s.attempts}</Fact>
        <Fact label="Courier note">{s.remark || "None"}</Fact>
      </dl>
    </section>
  );
}

function DeskActions({ d, busy, run }: { d: Detail; busy: boolean; run: (body: unknown) => Promise<boolean> }) {
  const live = new Set(d.writes.filter((w) => ["pending", "sending", "unknown", "confirmed"].includes(w.status)).map((w) => w.action));
  const [mode, setMode] = useState("");
  const [f, setF] = useState({ date: d.days[0] ?? "", slot: "evening", line1: "", landmark: "", pincode: "", city: "" });
  if (!d.paused || d.opted_out) return null;
  const moving = live.has("reattempt") || live.has("rto");
  const options = [["reattempt", "Book a re-attempt", !moving], ["address", "Change the address", !live.has("address") && !live.has("rto")], ["prepaid", "Switch to online payment", !live.has("prepaid") && !live.has("rto")], ["rto", "Return to brand", !moving]].filter((o) => o[2]) as [string, string, boolean][];
  const input = (k: keyof typeof f, label: string) => <label className="block text-xs text-muted">{label}<input className="field mt-1 text-sm text-ink" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></label>;
  return (
    <section className="border-b border-line px-4 py-4">
      <h3 className="mb-2 text-base font-semibold">Record for the customer</h3>
      {!options.length && <p className="text-muted">Everything for this parcel is already recorded. A second booking would penalise the courier.</p>}
      <div className="flex flex-wrap gap-2">{options.map(([k, label]) => <button key={k} className={`btn ${mode === k ? "bg-active" : ""}`} aria-expanded={mode === k} onClick={() => setMode(mode === k ? "" : k)}>{label}</button>)}</div>
      {mode && options.some(([k]) => k === mode) && (
        <form className="mt-3 space-y-3 rounded-md bg-raised p-3" onSubmit={async (e) => { e.preventDefault(); if (await run({ action: mode, ...(mode === "reattempt" ? { date: f.date, slot: f.slot } : mode === "address" ? { line1: f.line1, landmark: f.landmark, pincode: f.pincode, city: f.city } : {}) })) setMode(""); }}>
          {mode === "reattempt" && <div className="grid grid-cols-2 gap-2">
            <label className="text-xs text-muted">Day<select className="field mt-1 text-sm text-ink" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })}>{d.days.map((x) => <option key={x} value={x}>{dayName(x)}</option>)}</select></label>
            <label className="text-xs text-muted">Time<select className="field mt-1 text-sm text-ink" value={f.slot} onChange={(e) => setF({ ...f, slot: e.target.value })}>{["morning", "afternoon", "evening"].map((x) => <option key={x}>{x}</option>)}</select></label></div>}
          {mode === "address" && <>{input("line1", "House number and street")}{input("landmark", "Landmark")}<div className="grid grid-cols-2 gap-2">{input("pincode", "Pincode")}{input("city", "City (optional)")}</div></>}
          {mode === "prepaid" && <p>Dellivery sends the payment link to the customer.</p>}
          {mode === "rto" && <p>The parcel goes back to {d.shipment.brand}. This cannot be undone here.</p>}
          <div className="flex items-center gap-3"><button className="btn btn-main" disabled={busy}>{busy ? "Saving" : "Save to TMS"}</button><span className="text-xs text-muted">Then tell the customer in the chat.</span></div>
        </form>
      )}
    </section>
  );
}

function Timeline({ d }: { d: Detail }) {
  const [tms, setTms] = useState<TmsView | null>(null);
  const [error, setError] = useState("");
  const confirmed = d.writes.filter((w) => w.status === "confirmed").length;
  const load = useCallback(() => { setError(""); api<TmsView>(`/api/ops/conversations/${d.id}/tms`).then(setTms).catch((e: ApiError) => setError(e.message)); }, [d.id]);
  useEffect(load, [load, confirmed]);
  const items = useMemo(() => {
    const ours = d.events.map((e) => ({ key: `e${e.id}`, at: e.at, tms: false, ...eventText(e) }));
    const theirs = (tms?.timeline ?? []).map((t, i) => ({ key: `t${i}`, at: t.at, tms: true, tone: undefined, text: `${TMS_EVENT[t.event] ?? t.event}${t.detail && t.event !== "DELIVERY_FAILED" ? `: ${t.detail}` : ""}` }));
    return [...ours, ...theirs].sort((a, b) => new Date(a.at).getTime() - new Date(b.at).getTime());
  }, [d.events, tms]);
  const tone = { good: "text-good", bad: "text-bad", warn: "text-warn" };
  const pending = d.writes.filter((w) => ["pending", "sending", "unknown"].includes(w.status));
  return (
    <section className="px-4 py-4">
      <h3 className="mb-1 text-base font-semibold">Timeline</h3>
      <p className="mb-3 text-muted">{error ? <>The TMS record could not be read. <button className="underline" onClick={load}>Try again</button></> : tms ? <>TMS says: {tms.next_attempt ? `next attempt ${dayName(tms.next_attempt.date)}, ${tms.next_attempt.slot}` : tms.status === "RTO_CONFIRMED" ? "returning to brand" : "no next attempt yet"}</> : "Reading the TMS record"}</p>
      {pending.map((w) => <div key={w.action} className="mb-3"><Note tone="bg-warn-pale text-warn">{ACTION[w.action]} is not confirmed by the TMS yet. It retries on its own with the same key.</Note></div>)}
      <ol className="space-y-2.5">
        {items.map((x) => (
          <li key={x.key} className="grid grid-cols-[104px_1fr] gap-2"><time className="pt-px text-xs whitespace-nowrap text-muted tabular-nums" dateTime={x.at}>{when(x.at)}</time><span className={x.tone ? tone[x.tone] : ""}>{x.tms && <span className="pill mr-1.5 bg-active">TMS</span>}<span className="break-words">{x.text}</span></span></li>
        ))}
      </ol>
    </section>
  );
}
export type { Status };
