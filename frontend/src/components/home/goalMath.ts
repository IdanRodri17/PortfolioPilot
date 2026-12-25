/**
 * V55: the goal chart's numbers. Pure, and the same sums as the backend's
 * app/finance/goals.py, so moving the slider agrees with the saved goal.
 */

import type { Goal, NetWorthPart, NetWorthResponse } from "@/lib/financeApi";
import { daysBetween } from "./format";
import { LIQUID } from "./tankModel";

const MAX_MONTHS = 600;
const ON_TRACK = 0.995; // the backend's tolerance
const DAYS_IN_MONTH = 30.44;

const monthlyRate = (yearlyPct: number) => Math.pow(1 + yearlyPct / 100, 1 / 12) - 1;

/** Month-by-month value from today until the target (or MAX_MONTHS). */
export function pathTo(target: number, current: number, deposit: number, yearlyPct: number) {
  const r = monthlyRate(yearlyPct);
  const values = [current];
  while (values[values.length - 1] < target && values.length <= MAX_MONTHS) {
    values.push(values[values.length - 1] * (1 + r) + deposit);
  }
  const reached = values[values.length - 1] >= target;
  return { values, months: reached ? values.length - 1 : null };
}

/** Will this deposit make it by the goal's date? null when it has no date. */
export function onTime(g: Goal, deposit: number): boolean | null {
  const months = g.progress.months_left;
  if (months == null) return null;
  const r = monthlyRate(g.expected_return_pct ?? 0);
  let v = g.progress.current_ils;
  for (let i = 0; i < months; i++) v = v * (1 + r) + deposit;
  return v >= g.target_ils * ON_TRACK;
}

const ALL_PARTS = 8;

/**
 * The goal's past, as [months from today, value]. The API keeps history only
 * for "available" and for the total, so only a goal that counts exactly one of
 * those has a past to draw.
 */
export function pastOf(g: Goal, nw: NetWorthResponse | null, today: string): [number, number][] {
  // Without a dollar rate the portfolio is left out, and today would look like a fall.
  if (!nw || nw.networth.portfolio_missing_fx) return [];
  const counts = new Set<NetWorthPart>(g.counts);
  const isLiquid = counts.size === LIQUID.length && LIQUID.every((p) => counts.has(p));
  const key = isLiquid ? "liquid_ils" : counts.size === ALL_PARTS ? "total_ils" : null;
  if (!key) return [];
  const now = nw.networth[key];
  if (!now || Math.abs(g.progress.current_ils - now) > now * 0.01) return [];
  const rows = nw.history
    .map((p): [number, number] => [-daysBetween(p.as_of, today) / DAYS_IN_MONTH, p[key]])
    .filter(([x]) => x >= -12 && x < 0);
  if (rows.length === 0 || rows[0][0] > -0.5) return [];
  const every = Math.ceil(rows.length / 80);
  return [...rows.filter((_, i) => i % every === 0), [0, g.progress.current_ils]];
}

/** A round top and step for the "what if" slider. */
export function sliderScale(saved: number, required: number | null): { max: number; step: number } {
  const need = Math.max(3000, saved * 2, (required ?? 0) * 1.4);
  const step = need <= 5000 ? 100 : need <= 12_000 ? 250 : need <= 30_000 ? 500 : 1000;
  const grid = step * 10;
  return { max: Math.ceil(need / grid) * grid, step };
}

/** "בעוד 7 חודשים", "בעוד שנה", "בעוד 3.5 שנים" */
export function inMonths(m: number): string {
  if (m <= 0) return "עכשיו";
  if (m === 1) return "בעוד חודש";
  if (m === 2) return "בעוד חודשיים";
  if (m === 12) return "בעוד שנה";
  if (m === 24) return "בעוד שנתיים";
  if (m < 24) return `בעוד ${m} חודשים`;
  const years = m / 12;
  return `בעוד ${Number.isInteger(years) ? years : years.toFixed(1)} שנים`;
}
