import { useState } from "react";
import { ApiError, post } from "./api";
import Chat from "./Chat";
import Console from "./Console";
import { ErrorNote } from "./ui";
import { LANGUAGE, REASON } from "./words";

export default function Demo() {
  const [reason, setReason] = useState("CUSTOMER_NOT_REACHABLE");
  const [language, setLanguage] = useState("hinglish");
  const [chat, setChat] = useState<{ conversation_id: string; token: string } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function start() {
    setBusy(true); setError("");
    try { const c = await post<{ conversation_id: string; token: string }>("/api/ops/demo", { reason, language }); setChat(c); setSelected(c.conversation_id); } catch (e) { setError((e as ApiError).message); }
    setBusy(false);
  }
  return (
    <div className="grid h-full min-h-0 grid-cols-1 lg:grid-cols-[380px_minmax(0,1fr)]">
      <section className="flex min-h-0 flex-col border-line lg:border-r" aria-label="Customer side">
        <form className="space-y-3 border-b border-line p-4" onSubmit={(e) => { e.preventDefault(); start(); }}>
          <h1 className="text-[22px] leading-tight font-semibold">Play the customer</h1>
          <p className="text-muted">Creates a failed delivery in the TMS sandbox and opens its chat.</p>
          <div className="grid grid-cols-2 gap-2">
            <label className="text-xs text-muted">What went wrong<select className="field mt-1 text-sm text-ink" value={reason} onChange={(e) => setReason(e.target.value)}>{Object.entries(REASON).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            <label className="text-xs text-muted">Opening language<select className="field mt-1 text-sm text-ink" value={language} onChange={(e) => setLanguage(e.target.value)}>{Object.entries(LANGUAGE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          </div>
          <div className="flex items-center gap-3"><button className="btn btn-main" disabled={busy}>{busy ? "Creating" : chat ? "Start another" : "Start a chat"}</button>{chat && <a className="underline" href={`/c/${chat.token}`} target="_blank" rel="noreferrer">Open on its own</a>}</div>
          {error && <ErrorNote text={error} />}
        </form>
        <div className="min-h-[420px] flex-1 lg:min-h-0">{chat ? <Chat key={chat.token} token={chat.token} embedded /> : <p className="p-4 text-muted">The customer's phone appears here.</p>}</div>
      </section>
      <div className="hidden min-h-0 lg:block"><Console chatOnly selected={selected} select={setSelected} /></div>
    </div>
  );
}
