/**
 * V40: duplicate insurance check — types + fetch wrappers for
 * /api/finance/insurance-check. Its own module so this feature doesn't touch
 * financeApi.ts, which other in-flight branches edit.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export type Kupah = "clalit" | "maccabi" | "meuhedet" | "leumit" | "unknown";
export type ShabanTier = "none" | "basic" | "top" | "unknown";

export interface HealthPlan {
  kupah: Kupah;
  shaban_tier: ShabanTier;
  mortgage_life_via_bank: boolean;
  mortgage_life_monthly_ils: number | null;
}

export interface OverlapPolicy {
  id: number;
  provider: string;
  policy_ref: string | null;
  category: string;
  category_label: string;
  group: boolean;
  yearly_ils: number;
}

export interface Source {
  key: string;
  title: string;
  url: string;
}

export interface Overlap {
  key: string;
  kind: "surgery_vs_shaban" | "duplicate_indemnity" | "duplicate_compensation" | "mortgage_life" | "pension_cover";
  severity: "warn" | "info";
  member_id: number;
  member_name: string | null;
  title: string;
  body: string;
  policies: OverlapPolicy[];
  yearly_cost_ils: number;
  possible_saving_ils: number | null;
  questions: string[];
  sources: Source[];
}

export interface CancelRule {
  text: string;
  source: string;
  source_title: string;
  source_url: string;
}

export interface InsuranceCheck {
  overlaps: Overlap[];
  needs_plan: number[];
  totals: { yearly_premiums_ils: number; yearly_in_overlaps_ils: number; live_policies: number };
  cancel_rules: CancelRule[];
  disclaimer: string;
  checked_on: string;
  members: { id: number; display_name: string; can_edit: boolean; plan: HealthPlan }[];
  options: {
    kupot: { value: Kupah; label: string; tiers: Partial<Record<"basic" | "top", string>> }[];
    tiers: { value: ShabanTier; label: string }[];
  };
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/insurance-check${path}`, {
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
  return res.json();
}

export const getInsuranceCheck = () => call<InsuranceCheck>("");

export const putHealthPlan = (memberId: number, plan: HealthPlan) =>
  call<HealthPlan & { member_id: number }>(`/members/${memberId}/plan`, {
    method: "PUT",
    body: JSON.stringify(plan),
  });
