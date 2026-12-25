/** V55: small text, number and date helpers of the home screen. Pure. */

import type { CalendarEvent, Nudge } from "@/lib/nudgesApi";

export const cx = (...names: (string | false | null | undefined)[]) => names.filter(Boolean).join(" ");

/** Between two facts on one line. The marks keep it in place next to a number. */
export const DOT = "\u200f · \u200f";

// ─── numbers ────────────────────────────────────────────────────────────────

export const nis = (n: number) => `₪${Math.round(n).toLocaleString("en-US")}`;

/** Keeps "+₪100" or "$5.20" in reading order inside a Hebrew line. */
export const ltr = (text: string) => `\u2066${text}\u2069`;

export const signedNis = (n: number) => ltr(`${n < 0 ? "-" : "+"}${nis(Math.abs(n))}`);

/** A share as text. Never says 0% or 100% when that isn't exactly so. */
export function shareText(share: number): string {
  if (share <= 0) return "0%";
  if (share >= 1) return "100%";
  const pct = Math.round(share * 100);
  if (pct === 0) return "פחות מ־1%";
  return `${Math.min(99, pct)}%`;
}

const MASCULINE = ["", "", "שני", "שלושה", "ארבעה", "חמישה", "שישה", "שבעה", "שמונה", "תשעה", "עשרה"];
const FEMININE = ["", "", "שתי", "שלוש", "ארבע", "חמש", "שש", "שבע", "שמונה", "תשע", "עשר"];

/** "דבר אחד", "שני דברים", "11 דברים"; feminine: "חפיפה אחת", "שתי חפיפות". */
export function count(n: number, one: string, many: string, feminine = false): string {
  if (n === 1) return one;
  return `${(feminine ? FEMININE : MASCULINE)[n] || n} ${many}`;
}

/** How many items wait behind "עוד N". A single one is simply shown with the rest. */
export const extra = (total: number, first: number) => (total - first > 1 ? total - first : 0);

// ─── dates (always "YYYY-MM-DD" strings, so no timezone shift) ──────────────

export const MONTHS = [
  "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
  "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
];
export const MONTHS_SHORT = ["ינו", "פבר", "מרץ", "אפר", "מאי", "יוני", "יולי", "אוג", "ספט", "אוק", "נוב", "דצמ"];

const parts = (iso: string) => iso.slice(0, 10).split("-").map(Number) as [number, number, number];

/** 31.12 */
export const dayMonth = (iso: string) => {
  const [, m, d] = parts(iso);
  return `${d}.${m}`;
};
/** 31.12.2026 */
export const fullDate = (iso: string) => `${dayMonth(iso)}.${parts(iso)[0]}`;
/** 2/2028 */
export const monthOf = (iso: string) => {
  const [y, m] = parts(iso);
  return `${m}/${y}`;
};
/** פברואר 2028 */
export const monthName = (iso: string) => {
  const [y, m] = parts(iso);
  return `${MONTHS[m - 1]} ${y}`;
};

/** Same day some years later; Feb 29 becomes Feb 28, like the backend's _add_years. */
export function addYears(iso: string, years: number): string {
  const [y, m, d] = parts(iso);
  const leap = (n: number) => (n % 4 === 0 && n % 100 !== 0) || n % 400 === 0;
  const day = m === 2 && d === 29 && !leap(y + years) ? 28 : d;
  return `${y + years}-${String(m).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

/** The month `n` months after the given date, as "YYYY-MM-01". */
export function addMonths(iso: string, n: number): string {
  const [y, m] = parts(iso);
  const i = y * 12 + (m - 1) + n;
  return `${Math.floor(i / 12)}-${String((((i % 12) + 12) % 12) + 1).padStart(2, "0")}-01`;
}

/** Days from `from` to `to`. */
export function daysBetween(from: string, to: string): number {
  const at = (iso: string) => {
    const [y, m, d] = parts(iso);
    return Date.UTC(y, m - 1, d);
  };
  return Math.round((at(to) - at(from)) / 86_400_000);
}

/** היום, מחר, בעוד יומיים, בעוד 6 ימים */
export function inDays(days: number): string {
  if (days < 0) return "המועד עבר";
  if (days === 0) return "היום";
  if (days === 1) return "מחר";
  if (days === 2) return "בעוד יומיים";
  return `בעוד ${days} ימים`;
}

export function greeting(hour: number): string {
  if (hour < 5) return "לילה טוב";
  if (hour < 12) return "בוקר טוב";
  if (hour < 17) return "צהריים טובים";
  if (hour < 21) return "ערב טוב";
  return "לילה טוב";
}

export function joinNames(names: string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} ו${names[names.length - 1]}`;
}

// ─── titles ─────────────────────────────────────────────────────────────────

/**
 * "סוף שנת המס: מה נסגר ב-31/12" -> "סוף שנת המס". A single word before the
 * colon ("מילואים: …") says too little, so such a title stays whole.
 */
export function shortTitle(title: string): string {
  const head = title.split(":")[0].trim();
  return (head.includes(" ") ? head : title).replace(/\s*\([^)]*\)\s*$/, "").trim();
}

/** The two lines at the top: what's waiting, and the first thing on the list. */
export function headline(open: Nudge[], calendar: CalendarEvent[]): { say: string; voice: string | null } {
  if (open.length === 0) {
    const next = calendar[0];
    return {
      say: "אין כרגע משהו שמחכה לכם.",
      voice: next ? `הבא בתור: ${shortTitle(next.title_he)}, ${dayMonth(next.date)}.` : null,
    };
  }
  const dated = open.filter((n) => n.due_date && n.days_left != null && n.days_left >= 0);
  const first = dated.sort((a, b) => (a.days_left ?? 0) - (b.days_left ?? 0))[0] ?? open[0];
  const say = `${count(open.length, "דבר אחד", "דברים")} ${open.length === 1 ? "מחכה" : "מחכים"} לכם.`;
  const title = shortTitle(first.title_he);
  if (!first.due_date || first.days_left == null) return { say, voice: `${title}.` };
  if (first.days_left < 0) return { say, voice: `${title}. המועד היה ${dayMonth(first.due_date)}.` };
  // "סוף …" and "מועד אחרון …" are the day itself, not something to do until it.
  const until = /^סוף |מועד אחרון/.test(title) ? "ב־" : "עד ";
  return { say, voice: `${title}, ${until}${dayMonth(first.due_date)}.` };
}

/** A server message in Hebrew is shown as is; anything else gets plain words. */
export function explain(e: unknown, fallback = "זה לא הצליח. כדאי לנסות שוב."): string {
  const msg = e instanceof Error ? e.message : String(e);
  return /[\u0590-\u05ff]/.test(msg) ? msg : fallback;
}
