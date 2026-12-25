import type { Ev, Status } from "./api";

export const REASON: Record<string, string> = {
  CUSTOMER_NOT_REACHABLE: "Could not reach customer", FUTURE_DELIVERY_REQUESTED: "Asked to come later", ADDRESS_ISSUE: "Address problem", COD_NOT_READY: "Cash not ready", CUSTOMER_REFUSED: "Refused at door",
};
export const LANGUAGE: Record<string, string> = { en: "English", hinglish: "Hinglish", hi: "Hindi", ta: "Tamil" };
export const STATUS: Record<Status, { label: string; tone: string }> = {
  needs_human: { label: "Needs you", tone: "bg-warn-pale text-warn" },
  with_desk: { label: "With the desk", tone: "bg-accent-pale text-accent" },
  waiting: { label: "Waiting on customer", tone: "bg-[#dbe2e5] text-ink" },
  writing: { label: "Saving to TMS", tone: "bg-[#dbe2e5] text-ink" },
  resolved: { label: "Resolved", tone: "bg-good-pale text-good" },
  closed: { label: "Closed politely", tone: "bg-[#dbe2e5] text-ink" },
  opted_out: { label: "Opted out", tone: "bg-bad-pale text-bad" },
  not_contacted: { label: "Not contacted", tone: "bg-[#dbe2e5] text-ink" },
};
export const ACTION: Record<string, string> = { reattempt: "Re-attempt", address: "Address change", prepaid: "Online payment", rto: "Return", opt_out: "Opt-out" };
const action = (e: Ev) => ACTION[String(e.detail.action)] ?? String(e.detail.action);
const day = (v: unknown) => new Date(`${v}T12:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
const TEMPLATE_NAMES: Record<string, string> = { reminder: "Reminder", opted_out: "Opt-out confirmation", booked: "Booking confirmation", close_polite: "Polite close", handoff: "Handoff notice" };

export function eventText(e: Ev): { text: string; tone?: "good" | "bad" | "warn" } {
  const d = e.detail;
  switch (e.type) {
    case "ndr_received": return { text: `Failed delivery received from the TMS: ${(REASON[String(d.reason)] ?? String(d.reason)).toLowerCase()}, attempt ${d.attempt}` };
    case "conversation_started": return { text: `Chat started in ${LANGUAGE[String(d.language)]}` };
    case "message_sent": return { text: e.actor === "bot" ? `${TEMPLATE_NAMES[String(d.template)] ?? "Bot message"} sent` : `${e.actor} wrote to the customer` };
    case "message_received": return { text: "Customer replied" };
    case "language_changed": return { text: `Language changed to ${LANGUAGE[String(d.to)]}` };
    case "pincode_checked": return { text: `Pincode ${d.pincode} checked: ${d.result}`, tone: d.result === "not served" ? "warn" : undefined };
    case "pincode_rejected": return { text: "Pincode refused: not 6 digits", tone: "warn" };
    case "proposal_made": return { text: `Asked to confirm: ${(d.actions as string[]).map((a) => ACTION[a].toLowerCase()).join(" and ")}${d.date ? `, ${day(d.date)} ${d.slot}` : ""}` };
    case "customer_confirmed": return { text: "Customer said yes" };
    case "intent_labelled": return { text: `AI read the message as: ${d.intent}` };
    case "write_queued": return { text: `${action(e)} queued for the TMS${["customer", "system"].includes(e.actor) ? "" : ` by ${e.actor}`}` };
    case "tms_write_attempted": return { text: `${action(e)} sent to the TMS` };
    case "tms_write_retried": return { text: `TMS did not answer properly (${(d.reasons as string[]).join(", ")}). Sent again ${d.times === 1 ? "once" : `${d.times} times`} with the same key`, tone: "warn" };
    case "tms_write_confirmed": return { text: `${action(e)} confirmed by the TMS${d.via === "read-back" ? " after reading the shipment back" : ""}. Recorded once`, tone: "good" };
    case "tms_write_failed": return { text: `${action(e)} not confirmed yet (${d.reason}). Trying again with the same key`, tone: "warn" };
    case "tms_write_rejected": return { text: `TMS refused: ${d.code}`, tone: "bad" };
    case "reminder_sent": return { text: "The one reminder was used" };
    case "opted_out": return { text: "Customer opted out. No more messages", tone: "bad" };
    case "handoff": return { text: `Passed to the desk: ${d.reason}`, tone: "warn" };
    case "takeover": return { text: `${e.actor} took over` };
    case "handback": return { text: `${e.actor} handed back to the bot` };
    case "bot_reply_dropped": return { text: "Bot reply cancelled because the desk took over" };
    default: return { text: e.type.replaceAll("_", " ") };
  }
}
export const TMS_EVENT: Record<string, string> = { DELIVERY_FAILED: "Delivery failed", REATTEMPT_SCHEDULED: "Re-attempt scheduled", ADDRESS_UPDATED: "Address updated", PAYMENT_LINK_SENT: "Payment link sent", RTO_CONFIRMED: "Return confirmed", CUSTOMER_OPTED_OUT: "Customer opted out" };

const IST = "Asia/Kolkata";
export const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: IST });
export const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: IST });
export function ago(iso: string) {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return m < 1 ? "now" : m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h` : `${Math.floor(m / 1440)} d`;
}
export const dayName = (d: string) => day(d);
export function duration(seconds: number | null): string {
  if (seconds === null) return "No data yet";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const m = Math.round(seconds / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}
export const rupees = (n: number) => `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
