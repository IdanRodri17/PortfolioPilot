/** Shared look for the V40 tax section (same tokens as /finance). */

import type { TaxResponse } from "@/lib/taxApi";

export const SECTION = "rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60";
export const H2 = "mb-3 font-serif text-base font-semibold text-ink";
export const BTN =
  "rounded-xl border border-line bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest disabled:opacity-50";
export const BTN_PRIMARY =
  "rounded-xl bg-forest min-h-10 px-4 py-2 text-sm font-medium text-on-accent transition-opacity hover:opacity-90 disabled:opacity-50";
export const INPUT = "rounded-xl border border-line bg-inset min-h-10 px-3 py-2 text-base sm:text-sm text-ink";

export type Run = (fn: () => Promise<unknown>, ok?: string) => Promise<void>;

export const nis = (n: number | null | undefined) =>
  n == null ? "—" : `${Math.round(n).toLocaleString("he-IL")} ₪`;

export const dmy = (s: string | null | undefined) =>
  s ? new Date(s).toLocaleDateString("he-IL") : "—";

export const num = (v: string) => (v === "" ? null : Number(v));
export const tri = (v: boolean | null | undefined) => (v == null ? "" : v ? "yes" : "no");
export const fromTri = (v: string) => (v === "" ? null : v === "yes");

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="text-xs text-faint">{label}</span>
      {children}
    </label>
  );
}

export function YesNo({
  value,
  onChange,
}: {
  value: boolean | null | undefined;
  onChange: (v: boolean | null) => void;
}) {
  return (
    <select className={INPUT} value={tri(value)} onChange={(e) => onChange(fromTri(e.target.value))}>
      <option value="">לא ידוע</option>
      <option value="yes">כן</option>
      <option value="no">לא</option>
    </select>
  );
}

export function Approx() {
  return (
    <span className="mr-1 rounded-lg bg-wash-neg px-1 text-[10px] text-terracotta" title="ערך משוער: הכלל לשנה הזו לא בטבלה">
      משוער
    </span>
  );
}

export function SourceLink({ data, k }: { data: TaxResponse; k: string }) {
  const s = data.rules.sources[k];
  if (!s) return null;
  return (
    <a href={s.url} target="_blank" rel="noreferrer" className="text-xs text-label underline hover:text-ink">
      {s.title_he}
    </a>
  );
}
