/**
 * V45: refunds after a job change or with two employers — types and fetch
 * wrappers for /api/finance/job-refunds. Its own module so this feature
 * doesn't grow financeApi.ts.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export type RefundState = "not_started" | "filed" | "received" | "not_needed";
export type DocKey = "f106" | "bank" | "pension_life" | "bl_benefits" | "idf_reserve";

export interface RefundDoc {
  key: DocKey;
  label_he: string;
  done: boolean;
}

export interface TaxRefundItem {
  reasons_he: string[];
  status: RefundState;
  closes_on: string;
  docs: RefundDoc[];
  source_url: string;
}

export interface BlRefundItem {
  verdict: "likely" | "unlikely" | "check";
  body_he: string;
  how_he: string;
  status: RefundState;
  closes_on: string;
  limits: [number, number] | null;
  main_monthly_ils: number | null;
  total_monthly_ils: number | null;
  source_url: string;
}

export interface RefundYear {
  year: number;
  tax: TaxRefundItem | null;
  bl: BlRefundItem | null;
}

export interface MemberRefunds {
  member_id: number;
  display_name: string;
  years: RefundYear[];
  current: { verdict: "likely" | "check"; body_he: string; how_he: string; source_url: string } | null;
}

export interface JobRefundsView {
  members: MemberRefunds[];
  limits: Record<string, [number, number]>;
  checked_on: string;
}

export interface JobRefundIn {
  main_monthly_ils: number | null;
  total_monthly_ils: number | null;
  bl_status: RefundState;
  docs: DocKey[];
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/job-refunds${path}`, {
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

export const getJobRefunds = () => call<JobRefundsView>("");
export const putJobRefund = (memberId: number, year: number, body: JobRefundIn) =>
  call<JobRefundIn>(`/${memberId}/${year}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
