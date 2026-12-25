export class ApiError extends Error {
  constructor(public status: number, message: string, public detail?: unknown) { super(message); }
}

export async function api<T>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, { method, headers: body === undefined ? {} : { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "No connection to the server. Check your network and try again.");
  }
  const data = await r.json().catch(() => null);
  if (!r.ok) {
    const d = data?.detail;
    throw new ApiError(r.status, typeof d === "string" ? d : r.status >= 500 ? "The server had a problem. Please try again." : "That did not work. Check the details and try again.", d);
  }
  return data as T;
}
export const post = <T,>(path: string, body: unknown = {}) => api<T>(path, body);

export type Status = "needs_human" | "with_desk" | "waiting" | "writing" | "resolved" | "closed" | "opted_out" | "not_contacted";
export interface Row {
  shipment_id: number; conversation_id: string | null; awb: string; brand: string; item: string; customer: string; city: string; reason: string; language: string | null;
  status: Status; why: string | null; attempts: number; booked: boolean; simulated: boolean; updated_at: string; last: { sender: string; text: string } | null;
}
export interface Queue { total: number; counts: Record<string, number>; rows: Row[] }
export interface Msg { id: number; sender: "bot" | "customer" | "ops"; text: string; at: string }
export interface Ev { id: number; type: string; actor: string; detail: Record<string, unknown>; at: string }
export interface Detail {
  id: string; token: string; status: Status; state: string; language: string; paused: boolean; paused_by: string | null; why: string | null; proposal: string | null; is_test: boolean; opted_out: boolean;
  days: string[]; messages: Msg[]; events: Ev[]; writes: { action: string; status: string; attempts: number; payload: Record<string, string>; error: string | null }[];
  shipment: { id: number; awb: string; ndr_id: string; brand: string; item: string; customer: string; phone: string; line1: string; landmark: string; city: string; pincode: string; reason: string; remark: string; attempts: number; attempted_at: string | null; payment_mode: string; amount: number; simulated: boolean };
}
export interface TmsView { status: string; payment_mode: string; next_attempt: { date: string; slot: string } | null; opted_out: boolean; timeline: { at: string; event: string; detail: string }[] }
export interface Metrics {
  contacted: number; parcels: number; replied: number; resolved: number; rescued: number; returned: number; opted_out: number; needs_human: number; reply_rate: number | null; rescued_rate: number | null; within_30: number; within_30_rate: number | null;
  median_from_contact: number | null; median_from_failure: number | null; cost: { messages: number; message_inr: number; llm_calls: number; llm_inr: number; per_rescue: number | null };
  languages: { language: string; contacted: number; replied: number; rescued: number }[]; handoffs: { reason: string; count: number }[]; outcomes: { action: string; count: number }[];
}
export interface Sync { state: string; read?: number; total?: number; finished_at?: string; not_contacted?: number; outreach?: boolean; error?: string }
