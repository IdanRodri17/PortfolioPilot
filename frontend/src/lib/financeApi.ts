/**
 * Household finance (V32): types + fetch wrappers for /api/finance/*.
 *
 * Kept in its own module (not api.ts / types.ts) so this feature doesn't
 * collide with other in-flight branches that edit those files.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export type SavingsKind =
  | "pension"
  | "hishtalmut"
  | "gemel"
  | "gemel_invest"
  | "managers_insurance"
  | "other";

export type RefundStatus = "not_started" | "filed" | "received" | "not_needed";

export interface FinanceMember {
  id: number;
  display_name: string;
  relation: "self" | "spouse" | "other";
  linked: boolean;
  is_me: boolean;
  has_pending_invite: boolean;
}

export interface SavingsAccount {
  id?: number;
  member_id?: number;
  kind: SavingsKind;
  provider: string;
  account_ref?: string | null;
  plan_name?: string | null;
  track_name?: string | null;
  fund_id?: string | null;
  is_active?: boolean | null;
  balance_ils?: number | null;
  severance_ils?: number | null;
  balance_date?: string | null;
  monthly_deposit_ils?: number | null;
  last_deposit_date?: string | null;
  fee_deposit_pct?: number | null;
  fee_balance_pct?: number | null;
  opened_date?: string | null;
  employer?: string | null;
  source?: string | null;
  prev_balance_ils?: number | null;
  prev_balance_date?: string | null;
  estimate?: FundEstimate | null;
}

/** V34: last imported balance rolled forward with official monthly returns. */
export interface FundEstimate {
  estimated_balance_ils: number;
  estimate_as_of: string;
  months: number;
  base_balance_ils: number;
  base_date: string;
  track_return_pct: number;
  deposits_ils: number;
  change_ils: number;
  rough: boolean;
}

export interface FundSearchHit {
  fund_id: string;
  fund_name: string | null;
  latest_period: string;
}

export interface ReturnsRefresh {
  funds: number;
  fetched: number;
  new_rows: number;
  errors: { source: string; fund_id: string; error: string }[];
}

export interface InsurancePolicy {
  id?: number;
  member_id?: number;
  main_branch?: string | null;
  sub_branch?: string | null;
  product_type?: string | null;
  provider: string;
  policy_ref?: string | null;
  plan_class?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  premium_ils?: number | null;
  premium_period?: "monthly" | "annual" | "one_time" | null;
  source?: string | null;
}

export interface TaxYearFacts {
  member_id?: number;
  year?: number;
  employers_count?: number | null;
  changed_job?: boolean | null;
  months_without_work?: number | null;
  reserve_combat_days?: number | null;
  coordination_done?: boolean | null;
  forms_106_received?: boolean | null;
  refund_status: RefundStatus;
  notes?: string | null;
}

export interface MemberSummary {
  member_id: number;
  display_name: string;
  savings_total_ils: number;
  by_kind: Partial<Record<SavingsKind, number>>;
  monthly_deposits_ils: number;
  monthly_premiums_ils: number;
  accounts: number;
  policies: number;
  growth_ils: number;
  growth_known: boolean;
  estimated_total_ils: number;
  estimate_change_ils: number;
  estimate_known: boolean;
  estimate_as_of: string | null;
  estimate_rough: boolean;
}

export interface FinanceFlag {
  member_id: number;
  level: "info" | "warn";
  code: string;
  text_he: string;
  text_en: string;
  ref: number | null;
}

export interface FinanceReminder {
  key: string;
  member_id: number | null;
  kind: "tax" | "savings" | "insurance";
  title_he: string;
  body_he: string;
  title_en: string;
  body_en: string;
}

export interface Household {
  is_owner: boolean;
  members: FinanceMember[];
  accounts: SavingsAccount[];
  policies: InsurancePolicy[];
  tax_years: TaxYearFacts[];
  summary: {
    members: MemberSummary[];
    household: Omit<MemberSummary, "member_id" | "display_name" | "accounts" | "policies">;
  };
  flags: FinanceFlag[];
  reminders: FinanceReminder[];
  today: string;
}

export interface ImportPreview {
  kind: "savings" | "insurance";
  rows: (SavingsAccount | InsurancePolicy)[];
  warnings: string[];
  source: string;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance${path}`, {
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

export const getHousehold = () => call<Household>("/household");

/** V36: all of the household's money (portfolio + savings), in shekels. */
export type NetWorthPart =
  | "portfolio"
  | "pension"
  | "hishtalmut_liquid"
  | "hishtalmut_locked"
  | "gemel"
  | "gemel_invest"
  | "managers_insurance"
  | "other";

export interface NetWorth {
  as_of: string;
  total_ils: number;
  liquid_ils: number;
  locked_ils: number;
  portfolio_ils: number;
  savings_ils: number;
  parts: Record<NetWorthPart, number>;
  usd_ils: number | null;
  portfolio_missing_fx: boolean;
  portfolio_as_of: string | null;
  savings_as_of: string | null;
  portfolios: { owners: string[]; total_usd: number; as_of: string | null; live: boolean }[];
}

export interface NetWorthResponse {
  networth: NetWorth;
  change: { since: string; change_ils: number; change_pct: number } | null;
  history: { as_of: string; total_ils: number; liquid_ils: number }[];
}

export const getNetWorth = () => call<NetWorthResponse>("/networth");

/** V39: savings goals with progress, the monthly deposit needed and deposits seen. */
export type GoalPart = NetWorthPart;

export interface GoalInput {
  name: string;
  target_ils: number;
  target_date?: string | null;
  counts: GoalPart[];
  monthly_deposit_ils?: number | null;
  deposit_day?: number | null;
  expected_return_pct?: number;
}

export interface GoalProgress {
  current_ils: number;
  pct: number;
  remaining_ils: number;
  reached: boolean;
  months_left: number | null;
  required_monthly_ils: number | null;
  projected_ils: number | null;
  on_track: boolean | null;
  eta: string | null;
}

export interface Goal extends GoalInput {
  id: number;
  progress: GoalProgress;
  deposited_ils: number | null;
}

export const getGoals = () => call<Goal[]>("/goals");

export const addGoal = (g: GoalInput) =>
  call<{ id: number }>("/goals", { method: "POST", body: JSON.stringify(g) });

export const updateGoal = (id: number, g: GoalInput) =>
  call<{ id: number }>(`/goals/${id}`, { method: "PUT", body: JSON.stringify(g) });

export const deleteGoal = (id: number) => call<void>(`/goals/${id}`, { method: "DELETE" });

export const addMember = (display_name: string) =>
  call<FinanceMember>("/members", {
    method: "POST",
    body: JSON.stringify({ display_name, relation: "spouse" }),
  });

export const deleteMember = (id: number) =>
  call<void>(`/members/${id}`, { method: "DELETE" });

export const inviteMember = (id: number) =>
  call<{ code: string; expires_at: string }>(`/members/${id}/invite`, {
    method: "POST",
  });

export const joinHousehold = (code: string) =>
  call<{ joined: boolean }>("/join", {
    method: "POST",
    body: JSON.stringify({ code }),
  });

export const leaveHousehold = () => call<{ left: boolean }>("/leave", { method: "POST" });

export async function previewImport(
  memberId: number,
  file: File,
  kindHint?: "savings" | "insurance",
): Promise<ImportPreview> {
  const buf = new Uint8Array(await file.arrayBuffer());
  let bin = "";
  for (let i = 0; i < buf.length; i += 0x8000) {
    bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  }
  return call<ImportPreview>("/import/preview", {
    method: "POST",
    body: JSON.stringify({
      member_id: memberId,
      filename: file.name,
      content_b64: btoa(bin),
      kind_hint: kindHint ?? null,
    }),
  });
}

export const commitImport = (
  memberId: number,
  kind: "savings" | "insurance",
  rows: (SavingsAccount | InsurancePolicy)[],
) =>
  call<{ created: number; updated: number }>("/import/commit", {
    method: "POST",
    body: JSON.stringify({
      member_id: memberId,
      kind,
      accounts: kind === "savings" ? rows : [],
      policies: kind === "insurance" ? rows : [],
    }),
  });

export const addAccount = (memberId: number, a: SavingsAccount) =>
  call<SavingsAccount>(`/accounts?member_id=${memberId}`, {
    method: "POST",
    body: JSON.stringify(a),
  });

export const deleteAccount = (id: number) =>
  call<void>(`/accounts/${id}`, { method: "DELETE" });

export const deletePolicy = (id: number) =>
  call<void>(`/policies/${id}`, { method: "DELETE" });

export const putTaxYear = (memberId: number, year: number, facts: TaxYearFacts) =>
  call<TaxYearFacts>(`/members/${memberId}/tax/${year}`, {
    method: "PUT",
    body: JSON.stringify(facts),
  });

export const sendRemindersNow = () =>
  call<{ due: number; sent: Record<string, Record<string, string>> }>(
    "/reminders/send-now",
    { method: "POST" },
  );

export const setAccountFund = (id: number, fund_id: string | null) =>
  call<SavingsAccount>(`/accounts/${id}/fund`, {
    method: "PUT",
    body: JSON.stringify({ fund_id }),
  });

export const refreshReturns = () => call<ReturnsRefresh>("/returns/refresh", { method: "POST" });

export const searchFunds = (kind: SavingsKind, q: string) =>
  call<FundSearchHit[]>(
    `/funds/search?kind=${encodeURIComponent(kind)}&q=${encodeURIComponent(q)}`,
  );

export async function downloadTemplate(kind: "savings" | "insurance"): Promise<void> {
  const res = await fetch(`${API_BASE}/api/finance/template/${kind}`, {
    headers: await authHeaders(),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = `portfoliopilot-${kind}-template.csv`;
  a.click();
  URL.revokeObjectURL(url);
}
