import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, ApiError, post, type Sync } from "./api";
import Chat from "./Chat";
import Console from "./Console";
import Demo from "./Demo";
import "./index.css";
import MetricsPage from "./Metrics";
import { ErrorNote, Mark } from "./ui";
import { ago } from "./words";

function Login({ done }: { done: (name: string) => void }) {
  const [name, setName] = useState(""), [password, setPassword] = useState(""), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  return (
    <main className="grid h-full place-items-center p-4">
      <form className="w-full max-w-sm space-y-4 rounded-2xl border border-line bg-sheet p-6" onSubmit={async (e) => {
        e.preventDefault(); setBusy(true); setError("");
        try { done((await post<{ name: string }>("/api/ops/login", { name, password })).name); } catch (x) { setError((x as ApiError).message); }
        setBusy(false);
      }}>
        <div className="flex items-center gap-2"><Mark size={24} /><h1 className="text-[22px] font-semibold">SecondKnock desk</h1></div>
        <p className="text-muted">Sign in to see failed deliveries and take over chats. Your name is shown on what you do.</p>
        <label className="block font-medium">Your name<input className="field mt-1 h-10 font-normal" required maxLength={40} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="block font-medium">Desk password<input className="field mt-1 h-10 font-normal" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        {error && <ErrorNote text={error} />}
        <button className="btn btn-main h-10 w-full" disabled={busy}>{busy ? "Signing in" : "Sign in"}</button>
      </form>
    </main>
  );
}

function SyncState() {
  const [s, setS] = useState<Sync | null>(null);
  const load = useCallback(() => { api<Sync>("/api/ops/sync").then(setS).catch(() => {}); }, []);
  useEffect(() => { load(); const t = setInterval(load, s?.state === "running" ? 4000 : 30000); return () => clearInterval(t); }, [load, s?.state]);
  if (!s) return null;
  const text = s.state === "no_key" ? "No TMS key set" : s.state === "running" ? `Reading TMS: ${s.read ?? 0}${s.total ? ` of ${s.total}` : ""}` : s.state === "failed" ? "TMS read failed, will retry" : s.finished_at ? `TMS read ${ago(s.finished_at) === "now" ? "just now" : `${ago(s.finished_at)} ago`}` : "TMS not read yet";
  return <span className="hidden text-[13px] text-muted tabular-nums md:inline">{text}{s.not_contacted ? `, ${s.not_contacted.toLocaleString("en-IN")} not contacted` : ""}</span>;
}

const PAGES = [["/", "Queue"], ["/metrics", "Results"], ["/demo", "Demo"]];

function Desk() {
  const [name, setName] = useState<string | null | undefined>(undefined);
  const [open, setOpen] = useState(false);
  const [path, setPath] = useState(location.pathname);
  const [selected, setSelected] = useState<string | null>(new URLSearchParams(location.search).get("chat"));
  useEffect(() => { api<{ name: string; open: boolean }>("/api/ops/me").then((r) => { setName(r.name); setOpen(r.open); }).catch(() => setName(null)); }, []);
  useEffect(() => { const f = () => { setPath(location.pathname); setSelected(new URLSearchParams(location.search).get("chat")); }; addEventListener("popstate", f); return () => removeEventListener("popstate", f); }, []);
  const go = (to: string) => { history.pushState(null, "", to); setPath(to.split("?")[0]); };
  const select = (id: string | null) => { setSelected(id); go(id ? `/?chat=${id}` : "/"); };
  if (name === undefined) return null;
  if (name === null) return <Login done={setName} />;
  return (
    <div className="flex h-full flex-col">
      <header className="flex h-12 shrink-0 items-center gap-4 px-4">
        <span className="flex items-center gap-2 font-semibold"><Mark /><span className="max-sm:sr-only">SecondKnock</span></span>
        <nav className="flex h-full gap-3" aria-label="Main">{PAGES.map(([to, label]) => <a key={to} href={to} aria-current={path === to ? "page" : undefined} onClick={(e) => { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); if (to === "/") setSelected(null); go(to); } }} className={`flex items-center border-b-2 px-1 ${path === to ? "border-accent font-medium" : "border-transparent text-muted hover:text-ink"}`}>{label}</a>)}</nav>
        <span className="ml-auto"><SyncState /></span>
        <span className="hidden text-[13px] sm:inline">{name}</span>
        {!open && <button className="text-[13px] text-muted underline hover:text-ink" onClick={async () => { await post("/api/ops/logout").catch(() => {}); setName(null); }}>Sign out</button>}
      </header>
      <main className="min-h-0 flex-1 overflow-hidden border-line bg-sheet max-md:border-t md:mx-2 md:mb-2 md:rounded-2xl md:border">
        {path === "/metrics" ? <MetricsPage /> : path === "/demo" ? <Demo /> : <Console selected={selected} select={select} />}
      </main>
    </div>
  );
}

const token = location.pathname.match(/^\/c\/([\w-]+)$/)?.[1];
createRoot(document.getElementById("root")!).render(token ? <Chat token={token} /> : <Desk />);
