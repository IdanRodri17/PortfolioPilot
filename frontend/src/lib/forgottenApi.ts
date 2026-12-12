/**
 * V40: "forgotten money" — types + fetch wrappers for /api/finance/forgotten.
 *
 * Its own module so this feature doesn't grow financeApi.ts, which other
 * in-flight branches also edit.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export type CheckSource = "gov" | "boi";

export interface ForgottenFinding {
  code: "inactive_account" | "same_kind_accounts" | "high_fee";
  level: "warn" | "info";
  member_id: number;
  account_ids: number[];
  title_he: string;
  body_he: string;
  balance_ils?: number;
  months_without_deposit?: number | null;
  yearly_fee_ils?: number | null;
  small_balance?: boolean;
  total_ils?: number;
  yearly_excess_ils?: number;
  excess_over_years_ils?: number;
  years?: number;
}

export interface ForgottenCheck {
  member_id: number;
  year: number;
  checked_on: string;
  sources: CheckSource[];
  found_amount_ils: number | null;
  note: string | null;
}

export interface MemberCheckStatus {
  member_id: number;
  display_name: string;
  last_checked_on: string | null;
  last_sources: CheckSource[];
  due: boolean;
  history: ForgottenCheck[];
}

export interface ForgottenScan {
  findings: ForgottenFinding[];
  summary: {
    inactive_count: number;
    inactive_balance_ils: number;
    merge_groups: number;
    high_fee_count: number;
    yearly_fee_excess_ils: number;
    checks_due: number;
  };
  checks: MemberCheckStatus[];
  links: { gov: string; boi: string };
  assumptions: { inactive_after_days: number; small_balance_ils: number; projection_return_pct: number };
  today: string;
}

export interface CheckInput {
  checked_on: string;
  sources: CheckSource[];
  found_amount_ils?: number | null;
  note?: string | null;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/forgotten${path}`, {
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

export const getForgottenScan = () => call<ForgottenScan>("");

export const saveCheck = (memberId: number, year: number, body: CheckInput) =>
  call<{ member_id: number; year: number }>(`/checks/${memberId}/${year}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });

export const deleteCheck = (memberId: number, year: number) =>
  call<void>(`/checks/${memberId}/${year}`, { method: "DELETE" });
