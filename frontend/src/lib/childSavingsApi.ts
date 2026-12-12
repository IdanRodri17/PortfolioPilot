/**
 * Child savings ("חיסכון לכל ילד"): types + fetch wrappers for
 * /api/finance/children. Its own module so it doesn't collide with other
 * branches that edit financeApi.ts.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export type HeldAt = "gemel" | "bank";
export type RiskTrack = "low" | "medium" | "high" | "unknown";

export interface ChildInput {
  name: string;
  birth_date: string;
  gender: "boy" | "girl" | null;
  held_at: HeldAt;
  provider: string | null;
  risk_track: RiskTrack;
  parent_topup: boolean;
  balance_ils: number | null;
  balance_date: string | null;
  expected_return_pct: number | null;
}

export interface ChildAlert {
  key: string;
  level: "warn" | "info";
  title_he: string;
  body_he: string;
}

export interface ChildChoice {
  key: string;
  title_he: string;
  body_he: string;
  estimate_ils: number | null;
}

export interface ChildMilestone {
  date: string;
  label_he: string;
  ils: number | null;
  past: boolean;
}

interface Pair {
  with_topup: number | null;
  without_topup: number | null;
}

export interface Child extends ChildInput {
  id: number;
  track_key: string;
  track_label_he: string;
  age_years: number | null;
  age_18_date: string;
  age_21_date: string;
  forecast: {
    yearly_return_pct: number;
    balance_now_ils: number | null;
    balance_estimated: boolean;
    estimated_balance_now_ils: number | null;
    deposit_months_left: number;
    at_18: Pair;
    at_21: Pair;
    topup_gain_at_18_ils: number | null;
    wait_gain_ils: number | null;
  };
  choices_at_18: ChildChoice[];
  alerts: ChildAlert[];
  milestones: ChildMilestone[];
}

export interface ChildRules {
  as_of: string;
  state_monthly_ils: number;
  parent_topup_ils: number;
  grant_age3_ils: number;
  grant_mitzvah_ils: number;
  grant_18_ils: number;
  grant_21_ils: number;
  sources: string[];
  assumed_return_pct: Record<string, number>;
  track_labels_he: Record<string, string>;
}

export interface ChildrenResponse {
  today: string;
  children: Child[];
  rules: ChildRules;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/children${path}`, {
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

export const getChildren = () => call<ChildrenResponse>("");
export const addChild = (body: ChildInput) =>
  call<Child>("", { method: "POST", body: JSON.stringify(body) });
export const updateChild = (id: number, body: ChildInput) =>
  call<Child>(`/${id}`, { method: "PUT", body: JSON.stringify(body) });
export const deleteChild = (id: number) => call<void>(`/${id}`, { method: "DELETE" });
