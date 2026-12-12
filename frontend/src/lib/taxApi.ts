/**
 * V40: credit points engine, December tax checklist and reserve duty centre.
 * Types + fetch wrappers for /api/finance/tax/*. Own module so it doesn't
 * collide with other branches editing financeApi.ts.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export type ClaimStatus = "unknown" | "applied" | "claimed" | "received" | "not_eligible";
export type ItemCode = "reserve" | "degree" | "soldier" | "donations" | "children";
export type Tier = "a_plus" | "a" | "b" | "c" | "d" | "e";
export type Role = "none" | "mm" | "samap" | "mp" | "samgad" | "magad";

export interface Child {
  name?: string | null;
  birth_date: string;
}

export interface TaxProfile {
  sex?: "m" | "f" | null;
  self_employed?: boolean | null;
  degree_completion_year?: number | null;
  degree_study_years?: number | null;
  degree_deferred?: boolean | null;
  discharge_date?: string | null;
  service_months?: number | null;
  children: Child[];
}

export interface CreditYearInput {
  year?: number;
  donations_ils?: number | null;
  taxable_income_ils?: number | null;
  business_income_ils?: number | null;
  pension_self_deposits_ils?: number | null;
  hishtalmut_self_deposits_ils?: number | null;
  gemel_invest_deposits_ils?: number | null;
  claims: Partial<Record<ItemCode, ClaimStatus>>;
}

export interface ReserveYearInput {
  year?: number;
  days_total: number;
  days_order8?: number | null;
  days_jul_aug?: number | null;
  combat?: boolean | null;
  unit_tier?: Tier | null;
  command_role: Role;
  active_certificate?: boolean | null;
  student?: boolean | null;
  tuition_ils?: number | null;
  spouse_not_working?: boolean | null;
}

export interface CreditItem {
  code: ItemCode;
  year: number;
  title_he: string;
  points: number | null;
  value_ils: number | null;
  exact: boolean;
  needs_check: boolean;
  counted: boolean;
  detail_he: string;
  doc_he: string;
  source: string;
  status: ClaimStatus;
  missing: boolean;
}

export interface CreditYear {
  year: number;
  kind: "refund" | "current";
  closes_on: string | null;
  point_value_ils: number;
  point_value_exact: boolean;
  items: CreditItem[];
  points_total: number;
  value_total_ils: number;
  missing_value_ils: number;
  docs_he: string[];
}

export interface MemberCredits {
  member_id: number;
  display_name: string;
  years: CreditYear[];
  refund_missing_ils: number;
  current_year_value_ils: number;
  current_year_unconfirmed_ils: number;
  hints_he: string[];
}

export interface DecemberItem {
  code: string;
  title_he: string;
  room_ils: number | null;
  benefit_ils: number | null;
  detail_he: string;
  exact: boolean;
  source: string;
}

export interface December {
  year: number;
  deadline: string;
  days_left: number;
  ceilings_exact: boolean;
  items: DecemberItem[];
  note_he: string;
}

export interface Grant {
  code: string;
  title_he: string;
  eligible: boolean | null;
  amount_ils: number | null;
  how: "auto" | "form" | "unknown" | "not_open";
  how_he: string;
  condition_he: string;
  note_he: string | null;
  source: string;
}

export interface ReserveResult {
  year: number;
  days: number;
  rules_known: boolean;
  grants: Grant[];
  next_thresholds: { days: number; missing: number; label_he: string }[];
  tax_points: { tax_year: number; points: number; value_ils: number; exact: boolean; computed: boolean } | null;
  tier_label_he: string | null;
  total_known_ils?: number;
  forms_needed?: string[];
}

export interface MemberTax {
  member_id: number;
  display_name: string;
  profile: TaxProfile | null;
  credit_years: CreditYearInput[];
  reserve_years: ReserveYearInput[];
  credits: MemberCredits;
  december: December;
  reserve: ReserveResult[];
}

export interface TaxResponse {
  today: string;
  members: MemberTax[];
  household_refund_missing_ils: number;
  rules: {
    checked_on: string;
    point_value_ils: Record<string, number>;
    sources: Record<string, { title_he: string; url: string }>;
    reserve_rules_years: number[];
  };
  disclaimer_he: string;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/tax${path}`, {
    ...init,
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(await authHeaders()),
      ...(init.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep the status text */
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export const getTax = () => call<TaxResponse>("");

export const putTaxProfile = (memberId: number, p: TaxProfile) =>
  call<TaxProfile>(`/members/${memberId}/profile`, { method: "PUT", body: JSON.stringify(p) });

export const putCreditYear = (memberId: number, year: number, c: CreditYearInput) => {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { year: _y, ...body } = c;
  return call<CreditYearInput>(`/members/${memberId}/years/${year}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
};

export const putReserveYear = (memberId: number, year: number, r: ReserveYearInput) => {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { year: _y, ...body } = r;
  return call<ReserveYearInput>(`/members/${memberId}/reserve/${year}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
};

export const deleteReserveYear = (memberId: number, year: number) =>
  call<void>(`/members/${memberId}/reserve/${year}`, { method: "DELETE" });
