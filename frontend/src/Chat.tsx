import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, post } from "./api";
import { clock } from "./words";
import { ErrorNote, Mark, Skeleton } from "./ui";

interface Page { brand: string; language: string; with_person: boolean; opted_out: boolean; messages: { id: number; mine: boolean; text: string; at: string }[] }

export default function Chat({ token, embedded = false }: { token: string; embedded?: boolean }) {
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const url = `/api/chat/${encodeURIComponent(token)}`;

  const load = useCallback(() => api<Page>(url).then((p) => { setPage(p); setError(""); }).catch((e: ApiError) => setError(e.message)), [url]);
  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 3000);
    return () => clearInterval(t);
  }, [load]);
  const count = page?.messages.length ?? 0;
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [count, pending]);

  async function submit() {
    const value = text.trim();
    if (!value || pending) return;
    setText(""); setPending(value); setError("");
    try { setPage(await post<Page>(`${url}/messages`, { text: value })); } catch (e) { setError((e as ApiError).message); setText(value); }
    setPending(null);
    input.current?.focus();
  }

  if (!page) return <main className="mx-auto h-full max-w-xl bg-sheet">{error ? <div className="p-4"><ErrorNote text={error} retry={load} /></div> : <Skeleton rows={4} />}</main>;
  // The server may already hold the message we are sending, so show it only once.
  const showPending = pending && !page.messages.slice(-3).some((m) => m.mine && m.text === pending);
  return (
    <main className={`mx-auto flex h-full flex-col bg-sheet ${embedded ? "" : "max-w-xl sm:border-x sm:border-line"}`} lang={page.language === "hinglish" ? "hi-Latn" : page.language}>
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line px-4">
        <Mark size={24} />
        <div><h1 className="text-base leading-tight font-semibold">{page.brand} delivery</h1><p className="text-xs text-muted">{page.with_person ? "You are talking to a person" : "Automated assistant"}</p></div>
      </header>
      <ol className="flex-1 space-y-2 overflow-y-auto bg-raised px-3 py-4" aria-live="polite" aria-label="Messages">
        {page.messages.map((m) => (
          <li key={m.id} className={`flex ${m.mine ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[82%] rounded-xl px-3 py-2 text-[15px] leading-snug break-words whitespace-pre-wrap ${m.mine ? "rounded-br-sm bg-accent text-white" : "rounded-bl-sm border border-line bg-sheet"}`}>
              {m.text}<time className={`mt-1 block text-right text-[11px] ${m.mine ? "text-white/85" : "text-muted"}`} dateTime={m.at}>{clock(m.at)}</time>
            </div>
          </li>
        ))}
        {showPending && <li className="flex justify-end"><div className="max-w-[82%] rounded-xl rounded-br-sm bg-accent px-3 py-2 text-[15px] leading-snug break-words whitespace-pre-wrap text-white">{pending}</div></li>}
        {pending && !page.with_person && !page.opted_out && (
          <li><div className="typing inline-flex gap-1 rounded-xl rounded-bl-sm border border-line bg-sheet px-3 py-3" aria-label="Typing">{[0, 1, 2].map((i) => <span key={i} className="size-1.5 rounded-full bg-muted" />)}</div></li>
        )}
        <div ref={end} />
      </ol>
      {error && <div className="px-3 pt-2"><ErrorNote text={error} /></div>}
      <form className="flex shrink-0 items-end gap-2 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <label className="sr-only" htmlFor={`m-${token}`}>Your message</label>
        <textarea id={`m-${token}`} ref={input} rows={1} maxLength={2000} value={text} placeholder="Type a message" onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); } }}
          className="max-h-32 min-h-11 flex-1 resize-none rounded-md border border-control px-3 py-2.5 text-base" />
        <button className="btn btn-main h-11 px-4" disabled={!text.trim() || !!pending}>Send</button>
      </form>
    </main>
  );
}
