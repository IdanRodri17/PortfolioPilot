/**
 * V44: management fees beside returns against similar funds — types and
 * fetch wrappers for /api/finance/fees. Its own module so this feature doesn't
 * grow financeApi.ts, which other in-flight branches also edit.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export interface FundFeeCompare {
  account_id: number;
  member_id: number;
  kind: string;
  provider: string;
  fund_id: string | null;
  status: "no_data" | "few_peers" | "ok" | "attention";
  fund_name: string | null;
  period: string | null;
  group_he: string | null;
  group_size: number;
  own_fee_balance_pct: number | null;
  own_fee_deposit_pct: number | null;
  fee_source: "yours" | "fund_average" | null;
  median_fee_balance_pct: number | null;
  median_fee_deposit_pct: number | null;
  window_years: 3 | 5 | null;
  own_yearly_pct: number | null;
  own_after_fees_pct: number | null;
  median_yearly_pct: number | null;
  median_after_fees_pct: number | null;
  rank: number | null;
  ranked?: number;
  fee_gap_cost_ils: number | null;
  flags: ("fee_high" | "trails")[];
}

export interface FundFeesView {
  accounts: FundFeeCompare[];
  disclaimer_he: string;
  report?: { skipped?: string | null; funds?: number; errors?: string[] };
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/fees${path}`, {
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

export const getFundFees = () => call<FundFeesView>("");
export const refreshFundFees = () => call<FundFeesView>("/refresh", { method: "POST" });
