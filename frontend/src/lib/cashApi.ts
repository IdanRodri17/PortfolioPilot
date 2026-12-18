/**
 * V46: money sitting idle in the current account — types and fetch wrappers
 * for /api/finance/cash. Its own module so this feature doesn't grow
 * financeApi.ts.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export interface CashView {
  balance_ils: number | null;
  monthly_spend_ils: number | null;
  buffer_months: number;
  account_rate_pct: number;
  as_of: string | null;
  stale: boolean;
  boi_rate_pct: number;
  rate_as_of: string;
  mmf_fee_pct: number;
  buffer_ils: number | null;
  idle_ils: number | null;
  mmf_yearly_ils: number | null;
  account_yearly_ils: number | null;
  gain_yearly_ils: number | null;
  worth_checking: boolean;
  disclaimer_he: string;
  source_url: string;
}

export interface CashIn {
  balance_ils: number | null;
  monthly_spend_ils: number | null;
  buffer_months: number | null;
  account_rate_pct: number | null;
}

async function call<T>(init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/cash`, {
    ...init,
    headers: { ...(await authHeaders()), ...(init.headers ?? {}) },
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
  return res.json();
}

export const getCash = () => call<CashView>();
export const putCash = (body: CashIn) =>
  call<CashView>({ method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
