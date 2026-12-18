/**
 * V48: the bank fee reform — types and fetch wrappers for
 * /api/finance/bank-fees.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export interface BankFeeFinding {
  code: "debit_over_cap" | "account_over_cap" | "account_will_drop";
  yearly_ils: number;
  body_he: string;
}

export interface BankFeesView {
  bank_name: string | null;
  account_fee_ils: number | null;
  debit_fee_ils: number | null;
  monthly_actions: number | null;
  account_cap_ils: number;
  debit_cap_ils: number;
  reform_from: string;
  reform_live: boolean;
  findings: BankFeeFinding[];
  no_fees: boolean;
  sources: { boi: string; guide: string };
}

export interface BankFeesIn {
  bank_name: string | null;
  account_fee_ils: number | null;
  debit_fee_ils: number | null;
  monthly_actions: number | null;
}

async function call<T>(init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/bank-fees`, {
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

export const getBankFees = () => call<BankFeesView>();
export const putBankFees = (body: BankFeesIn) =>
  call<BankFeesView>({ method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
