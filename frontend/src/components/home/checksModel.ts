/**
 * V55: one list for "שווה לבדוק" out of three sources: the forgotten-money scan,
 * the insurance check, and the general flags. The first two say more, so a flag
 * about the same thing is left out. If one of them didn't load, its flags stay.
 */

import type { FinanceFlag, Household, InsurancePolicy } from "@/lib/financeApi";
import type { ForgottenFinding, ForgottenScan } from "@/lib/forgottenApi";
import type { InsuranceCheck, Overlap } from "@/lib/insuranceCheckApi";
import { nis } from "./format";

export interface Check {
  key: string;
  warn: boolean;
  title: string;
  /** The amount at stake, when there is one. */
  sum: string | null;
  text: string;
  who?: string;
  /** Where to go on from here: the insurance fold, or a page. */
  more?: { label: string; href: string } | "insurance";
}

const FLAG_TITLES: Record<string, string> = {
  high_fee: "דמי ניהול גבוהים",
  inactive_account: "חשבון בלי הפקדות",
  hishtalmut_liquid: "קרן השתלמות נזילה",
  multiple_pension_funds: "כמה קרנות פנסיה",
  stale_data: "נתונים שכדאי לרענן",
  policy_ending: "פוליסה מסתיימת",
  possible_double_cover: "ייתכן כיסוי כפול",
};

// The backend's _norm_branch: the name a double-cover flag uses for the policies.
const branch = (p: InsurancePolicy) =>
  [p.main_branch, p.sub_branch || p.product_type].flatMap((x) => (x ? [x.trim()] : [])).join(" / ");

function covered(f: FinanceFlag, h: Household, findings: ForgottenFinding[], overlaps: Overlap[]): boolean {
  const mine = findings.filter((x) => x.member_id === f.member_id);
  switch (f.code) {
    case "high_fee":
    case "inactive_account":
      return mine.some((x) => x.code === f.code && f.ref !== null && x.account_ids.includes(f.ref));
    case "multiple_pension_funds": {
      const pensions = new Set(h.accounts.filter((a) => a.kind === "pension").map((a) => a.id));
      return mine.some((x) => x.code === "same_kind_accounts" && x.account_ids.some((id) => pensions.has(id)));
    }
    case "possible_double_cover": {
      const ids = new Set(
        h.policies
          .filter((p) => p.member_id === f.member_id && branch(p) !== "" && f.text_he.includes(` ${branch(p)} (`))
          .map((p) => p.id),
      );
      return overlaps.some((o) => o.member_id === f.member_id && o.policies.filter((p) => ids.has(p.id)).length > 1);
    }
    default:
      return false;
  }
}

function findingSum(f: ForgottenFinding): string | null {
  if (f.code === "high_fee") return f.yearly_excess_ils ? `כ־${nis(f.yearly_excess_ils)} בשנה` : null;
  const ils = f.code === "same_kind_accounts" ? f.total_ils : f.balance_ils;
  return ils ? nis(ils) : null;
}

export function buildChecks(
  h: Household,
  memberName: Map<number, string>,
  scan: ForgottenScan | null,
  insurance: InsuranceCheck | null,
): Check[] {
  const findings = scan?.findings ?? [];
  const overlaps = insurance?.overlaps ?? [];
  const who = (id: number) => memberName.get(id);
  const list: Check[] = [
    ...findings.map((f) => ({
      key: `${f.code}-${f.account_ids.join("-")}`,
      warn: f.level === "warn",
      title: f.title_he,
      sum: findingSum(f),
      text: f.body_he,
      who: who(f.member_id),
    })),
    ...overlaps.map((o) => ({
      key: o.key,
      warn: o.severity === "warn",
      title: o.title,
      sum: o.yearly_cost_ils > 0 ? `${nis(o.yearly_cost_ils)} בשנה` : null,
      text: o.body,
      who: o.member_name ?? undefined,
      more: "insurance" as const,
    })),
    ...h.flags
      .filter((f) => !covered(f, h, findings, overlaps))
      .map((f, i) => ({
        key: `${f.code}-${f.member_id}-${f.ref}-${i}`,
        warn: f.level === "warn",
        title: FLAG_TITLES[f.code] ?? "שווה לבדוק",
        sum: null,
        text: f.text_he,
        who: who(f.member_id),
        more: f.code === "stale_data" ? { label: "להעלות קובץ חדש", href: "/finance?tab=data" } : undefined,
      })),
  ];
  return list.sort((a, b) => Number(b.warn) - Number(a.warn));
}

/** What could be saved in a year, by the two checks that put a number on it. */
export const yearlySaving = (scan: ForgottenScan | null, insurance: InsuranceCheck | null) =>
  (scan?.summary.yearly_fee_excess_ils ?? 0) +
  (insurance?.overlaps ?? []).reduce((sum, o) => sum + (o.possible_saving_ils ?? 0), 0);
