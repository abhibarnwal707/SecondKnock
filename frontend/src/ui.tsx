import type { ReactNode } from "react";
import type { Status } from "./api";
import { STATUS } from "./words";

/** Two knocks: the first in grey, the second in colour. */
export const Mark = ({ size = 20 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="7" width="5" height="13" rx="1" fill="#a9b4b9" /><rect x="14" y="3" width="5" height="17" rx="1" fill="#1b6c80" /></svg>
);
export const StatusPill = ({ status }: { status: Status }) => <span className={`pill ${STATUS[status].tone}`}>{STATUS[status].label}</span>;

/** One bar per failed attempt, and a coloured one when the next attempt is booked. */
export function Knocks({ attempts, booked }: { attempts: number; booked: boolean }) {
  const label = `${attempts} failed ${attempts === 1 ? "attempt" : "attempts"}${booked ? ", next one booked" : ""}`;
  return (
    <span className="inline-flex items-end gap-0.5" role="img" aria-label={label} title={label}>
      {Array.from({ length: Math.min(attempts, 5) }, (_, i) => <span key={i} className="h-2.5 w-1 rounded-[1px] bg-control" />)}
      {booked && <span className="h-3.5 w-1 rounded-[1px] bg-accent" />}
    </span>
  );
}
export const Note = ({ tone = "bg-raised text-ink", children }: { tone?: string; children: ReactNode }) => <div role="status" className={`rounded-md px-3 py-2 ${tone}`}>{children}</div>;
export const ErrorNote = ({ text, retry }: { text: string; retry?: () => void }) => (
  <div role="alert" className="flex items-center justify-between gap-3 rounded-md bg-bad-pale px-3 py-2 text-bad"><span>{text}</span>{retry && <button className="btn shrink-0" onClick={retry}>Try again</button>}</div>
);
export const Skeleton = ({ rows = 6 }: { rows?: number }) => (
  <div aria-label="Loading" className="space-y-4 p-4">{Array.from({ length: rows }, (_, i) => <div key={i} className="space-y-2"><div className="h-3 w-2/5 rounded bg-active" /><div className="h-3 w-4/5 rounded bg-raised" /></div>)}</div>
);
