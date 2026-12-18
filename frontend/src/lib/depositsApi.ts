/**
 * V43: missing or short pension deposits — types and fetch wrapper for
 * /api/finance/deposits. Its own module so this feature doesn't grow
 * financeApi.ts, which other in-flight branches also edit.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export interface DepositMonth {
  month: string; // "2026-09-01"
  total_ils: number;
  employee_ils: number;
  employer_ils: number;
  salary_ils: number | null;
}

export interface DepositAccount {
  account_id: number;
  member_id: number;
  kind: string;
  provider: string;
  employer: string | null;
  checked_through: string;
  employee_rate_pct: number | null;
  months: DepositMonth[];
}

export interface DepositFinding {
  key: string;
  member_id: number;
  code: "missing" | "employer_missing" | "low" | "stopped" | "rate";
  account_id: number;
  months: string[];
  title_he: string;
  body_he: string;
  source_url: string;
}

export interface DepositsView {
  accounts: DepositAccount[];
  findings: DepositFinding[];
  checked_on: string;
}

export async function getDeposits(): Promise<DepositsView> {
  const res = await fetch(`${API_BASE}/api/finance/deposits`, { headers: { ...(await authHeaders()) } });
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
