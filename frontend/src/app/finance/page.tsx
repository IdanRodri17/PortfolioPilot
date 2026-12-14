"use client";

/**
 * /finance — household finance dashboard (V32).
 *
 * Pensions, keren hishtalmut, kupot gemel and insurances for the household
 * (each member's data kept separate), plus tax-year facts that drive the
 * Form 106 / tax-refund / tax-coordination reminders. Data comes in by file
 * upload (pension clearing house Excel/XML, Har HaBituach Excel, or our CSV
 * template): upload → preview (editable) → save. All numbers are computed in
 * the backend in plain Python; this page only renders them.
 *
 * V34: each savings account can be linked to its public fund number; the
 * backend then rolls the last imported balance forward with the official
 * monthly track returns (an estimate, corrected by the next import).
 */

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useUserId } from "@/lib/useUserId";
import { AppNav } from "@/components/AppNav";
import ForgottenMoney from "@/components/finance/ForgottenMoney";
import ChildSavingsCard from "@/components/ChildSavingsCard";
import { TaxBenefits } from "./_tax/TaxBenefits"; // V40
import InsuranceCheckCard from "@/components/InsuranceCheckCard";
import {
  addAccount,
  addGoal,
  addMember,
  commitImport,
  deleteAccount,
  deleteGoal,
  deleteMember,
  deletePolicy,
  downloadTemplate,
  getGoals,
  getHousehold,
  getNetWorth,
  inviteMember,
  joinHousehold,
  leaveHousehold,
  previewImport,
  putTaxYear,
  refreshReturns,
  searchFunds,
  sendRemindersNow,
  setAccountFund,
  updateGoal,
} from "@/lib/financeApi";
import type {
  FinanceMember,
  FundSearchHit,
  Goal,
  GoalInput,
  Household,
  ImportPreview,
  InsurancePolicy,
  NetWorthPart,
  NetWorthResponse,
  RefundStatus,
  SavingsAccount,
  SavingsKind,
  TaxYearFacts,
} from "@/lib/financeApi";

const KIND_LABELS: Record<SavingsKind, string> = {
  pension: "קרן פנסיה",
  hishtalmut: "קרן השתלמות",
  gemel: "קופת גמל",
  gemel_invest: "גמל להשקעה",
  managers_insurance: "ביטוח מנהלים",
  other: "אחר",
};

const REFUND_LABELS: Record<RefundStatus, string> = {
  not_started: "עוד לא הוגש",
  filed: "הוגש, מחכים",
  received: "התקבל",
  not_needed: "לא צריך",
};

const PERIOD_LABELS: Record<string, string> = {
  monthly: "חודשי",
  annual: "שנתי",
  one_time: "חד פעמי",
};

const nis = (n: number | null | undefined) =>
  n == null ? "—" : `₪${Math.round(n).toLocaleString("he-IL")}`;
const pct = (n: number | null | undefined) => (n == null ? "—" : `${n.toFixed(2)}%`);
const d = (s: string | null | undefined) =>
  s ? new Date(s).toLocaleDateString("he-IL") : "—";
const mmyyyy = (s: string | null | undefined) => {
  if (!s) return "—";
  const [y, m] = s.split("-");
  return `${m}/${y}`;
};
const signedNis = (n: number) => `${n >= 0 ? "+" : "-"}${nis(Math.abs(n))}`;
// Kinds that have public monthly returns (Gemel-Net / Pension-Net / Bituach-Net).
const RETURNS_KINDS: SavingsKind[] = ["pension", "hishtalmut", "gemel", "gemel_invest", "managers_insurance"];

const SECTION = "rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60";
const H2 = "mb-3 font-serif text-base font-semibold text-ink";
const BTN =
  "rounded-xl border border-line bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest disabled:opacity-50";
const BTN_PRIMARY =
  "rounded-xl bg-forest min-h-10 px-4 py-2 text-sm font-medium text-on-accent transition-opacity hover:opacity-90 disabled:opacity-50";
const INPUT = "rounded-xl border border-line bg-inset min-h-10 px-3 py-2 text-base sm:text-sm text-ink";

// V50: the household page is split into tabs that the bottom bar links to.
type Tab = "home" | "savings" | "tax" | "data";
const TAB_TITLES: Record<Tab, string> = {
  home: "הכסף של הבית",
  savings: "חסכונות וביטוחים",
  tax: "מס והטבות",
  data: "הוספת נתונים ובני הבית",
};

function greeting(): string {
  const hr = new Date().getHours();
  if (hr < 5) return "לילה טוב";
  if (hr < 12) return "בוקר טוב";
  if (hr < 17) return "צהריים טובים";
  if (hr < 21) return "ערב טוב";
  return "לילה טוב";
}

function joinNames(names: string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return names.slice(0, -1).join(", ") + " ו" + names[names.length - 1];
}

export default function FinancePage() {
  return (
    <Suspense fallback={<main dir="rtl" className="min-h-screen bg-backdrop" />}>
      <FinancePageInner />
    </Suspense>
  );
}

function FinancePageInner() {
  const raw = useSearchParams().get("tab");
  const tab: Tab = raw === "savings" || raw === "tax" || raw === "data" ? raw : "home";
  const { userId } = useUserId();
  const [h, setH] = useState<Household | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [memberFilter, setMemberFilter] = useState<number | "all">("all");

  const reload = useCallback(async () => {
    try {
      setH(await getHousehold());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    if (!userId) return;
    let cancelled = false;
    getHousehold()
      .then((data) => {
        if (!cancelled) setH(data);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [userId]);

  const run = useCallback(
    async (fn: () => Promise<unknown>, ok?: string) => {
      try {
        await fn();
        if (ok) setNotice(ok);
        setError(null);
        await reload();
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    },
    [reload],
  );

  const memberName = useMemo(() => {
    const m = new Map<number, string>();
    h?.members.forEach((x) => m.set(x.id, x.display_name));
    return m;
  }, [h]);

  const shown = <T extends { member_id?: number }>(rows: T[]) =>
    memberFilter === "all" ? rows : rows.filter((r) => r.member_id === memberFilter);

  return (
    <main dir="rtl" className="min-h-screen bg-backdrop text-ink">
      <div className="mx-auto max-w-3xl space-y-4 px-4 pt-6 sm:px-6 sm:pt-8 md:max-w-5xl">
        <AppNav />
        <header>
          {tab === "home" ? (
            <>
              <p className="text-sm text-muted">{greeting()}</p>
              <h1 className="font-serif text-2xl font-semibold">
                {h && h.members.length > 0 ? joinNames(h.members.map((m) => m.display_name)) : TAB_TITLES.home}
              </h1>
            </>
          ) : (
            <h1 className="font-serif text-2xl font-semibold">{TAB_TITLES[tab]}</h1>
          )}
        </header>

        {error && (
          <p className="rounded-2xl bg-wash-neg px-4 py-3 text-sm text-terracotta">{error}</p>
        )}
        {notice && (
          <p className="rounded-2xl bg-wash-pos px-4 py-3 text-sm text-forest-deep">{notice}</p>
        )}

        {!h ? (
          <p className="text-sm text-muted">טוען…</p>
        ) : tab === "home" ? (
          <>
            {/* V41/V50: the money first, then what needs you, then goals. */}
            <NetWorthCard reloadKey={h} />
            <Reminders h={h} memberName={memberName} run={run} />
            <Flags h={h} memberName={memberName} />
            <ForgottenMoney reloadKey={h} memberName={memberName} />
            <InsuranceCheckCard reloadKey={h} />
            <Goals reloadKey={h} run={run} />
          </>
        ) : tab === "savings" ? (
          <>
            <Totals h={h} memberFilter={memberFilter} setMemberFilter={setMemberFilter} />
            <Accounts
              rows={shown(h.accounts)}
              memberName={memberName}
              run={run}
              onDelete={(id) => run(() => deleteAccount(id), "החשבון נמחק")}
            />
            <Policies
              rows={shown(h.policies)}
              memberName={memberName}
              onDelete={(id) => run(() => deletePolicy(id), "הפוליסה נמחקה")}
            />
            <ChildSavingsCard reloadKey={h} run={run} />
          </>
        ) : tab === "tax" ? (
          <>
            <TaxYears h={h} run={run} />
            <TaxBenefits reloadKey={h} />
          </>
        ) : (
          <>
            <ImportPanel members={h.members} run={run} />
            <ManualAccount members={h.members} run={run} />
            <MembersPanel h={h} run={run} />
          </>
        )}
      </div>
    </main>
  );
}

type Run = (fn: () => Promise<unknown>, ok?: string) => Promise<void>;

// ─── all of the household's money (V36) ─────────────────────────────────────

const PART_LABELS: Record<NetWorthPart, string> = {
  portfolio: "תיק ההשקעות",
  pension: "פנסיה",
  hishtalmut_liquid: "השתלמות נזילה",
  hishtalmut_locked: "השתלמות (עוד לא נזילה)",
  gemel: "קופת גמל",
  gemel_invest: "גמל להשקעה",
  managers_insurance: "ביטוח מנהלים",
  other: "אחר",
};
const LIQUID: NetWorthPart[] = ["portfolio", "hishtalmut_liquid", "gemel_invest"];

function NetWorthCard({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<NetWorthResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    getNetWorth()
      .then((x) => {
        if (!cancelled) setData(x);
      })
      .catch((e) => {
        if (!cancelled) setErr(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);
  if (err) return null;
  if (!data) return null;
  const n = data.networth;
  if (!n.total_ils) return null;
  const parts = (Object.entries(n.parts) as [NetWorthPart, number][]).filter(([, v]) => v > 0);
  const liquidParts = parts.filter(([k]) => LIQUID.includes(k));
  const lockedParts = parts.filter(([k]) => !LIQUID.includes(k));
  const stale = n.portfolios.find((p) => p.as_of && !p.live);
  const kindTiles: { label: string; value: number; dot: string }[] = [
    { label: "פנסיה", value: (n.parts.pension ?? 0) + (n.parts.managers_insurance ?? 0), dot: "bg-kind-pension" },
    {
      label: "השתלמות",
      value: (n.parts.hishtalmut_liquid ?? 0) + (n.parts.hishtalmut_locked ?? 0),
      dot: "bg-kind-hishtalmut",
    },
    { label: "השקעות", value: n.parts.portfolio ?? 0, dot: "bg-kind-invest" },
    { label: "גמל", value: (n.parts.gemel ?? 0) + (n.parts.gemel_invest ?? 0), dot: "bg-kind-gemel" },
  ].filter((t) => t.value > 0);
  return (
    <>
      <section className="rounded-3xl bg-hero p-5 text-hero-ink shadow-card sm:p-6">
        <h2 className="text-sm text-hero-soft">כל הכסף של הבית</h2>
        <div className="mt-1 font-serif text-4xl font-bold tabular-nums">{nis(n.total_ils)}</div>
        {data.change && (
          <div className="mt-2 inline-flex rounded-xl bg-white/15 px-2.5 py-0.5 text-sm">
            {signedNis(data.change.change_ils)} מאז {d(data.change.since)}
          </div>
        )}
        <div className="mt-4 flex h-2 overflow-hidden rounded-full bg-white/20" aria-hidden>
          <div className="rounded-full bg-hero-soft" style={{ width: `${(n.liquid_ils / n.total_ils) * 100}%` }} />
        </div>
        <div className="mt-2 flex justify-between text-sm text-hero-soft">
          <span>
            זמין היום <span className="font-semibold text-hero-ink">{nis(n.liquid_ils)}</span>
          </span>
          <span>
            נעול <span className="font-semibold text-hero-ink">{nis(n.locked_ils)}</span>
          </span>
        </div>
      </section>
      {kindTiles.length > 0 && (
        <div className={`grid gap-2.5 ${kindTiles.length >= 4 ? "grid-cols-2 sm:grid-cols-4" : "grid-cols-3"}`}>
          {kindTiles.map((t) => (
            <div key={t.label} className="rounded-2xl bg-card px-3 py-3 shadow-card ring-1 ring-line/60">
              <div className="flex items-center gap-1.5 text-xs text-muted">
                <span className={`h-2 w-2 rounded-full ${t.dot}`} aria-hidden />
                {t.label}
              </div>
              <div className="mt-1.5 font-serif text-lg font-semibold tabular-nums">{nis(t.value)}</div>
            </div>
          ))}
        </div>
      )}
      <details className="rounded-2xl bg-card px-4 py-3 text-sm shadow-card ring-1 ring-line/60">
        <summary className="cursor-pointer select-none text-muted">פירוט: מה זמין ומה נעול</summary>
        <div className="mt-3 grid gap-3 text-muted sm:grid-cols-2">
          <div>
            <div className="mb-1 text-xs text-faint">זמין</div>
            {liquidParts.length === 0 ? "—" : liquidParts.map(([k, v]) => (
              <div key={k}>
                {PART_LABELS[k]}: <span className="text-ink">{nis(v)}</span>
              </div>
            ))}
          </div>
          <div>
            <div className="mb-1 text-xs text-faint">נעול</div>
            {lockedParts.length === 0 ? "—" : lockedParts.map(([k, v]) => (
              <div key={k}>
                {PART_LABELS[k]}: <span className="text-ink">{nis(v)}</span>
              </div>
            ))}
          </div>
        </div>
        <p className="mt-3 text-xs text-faint">
          {n.portfolio_missing_fx && "התיק לא נכלל כי שער הדולר לא זמין כרגע. "}
          {stale && `שווי התיק לפי הדוח האחרון מ-${d(stale.as_of)}. `}
          {n.portfolios.some((p) => p.owners.length > 1) && "תיק משותף נספר פעם אחת. "}
          {!data.change && "השינוי החודשי יופיע אחרי חודש של נתונים."}
        </p>
      </details>
    </>
  );
}

// ─── savings goals (V39) ───────────────────────────────────────────────────

const GOAL_PARTS: NetWorthPart[] = [
  "portfolio",
  "hishtalmut_liquid",
  "gemel_invest",
  "hishtalmut_locked",
  "gemel",
  "pension",
  "managers_insurance",
  "other",
];
const DEFAULT_COUNTS: NetWorthPart[] = ["portfolio", "hishtalmut_liquid", "gemel_invest"];

function Goals({ reloadKey, run }: { reloadKey: unknown; run: Run }) {
  const [goals, setGoals] = useState<Goal[] | null>(null);
  const [editing, setEditing] = useState<Goal | "new" | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let cancelled = false;
    getGoals()
      .then((x) => {
        if (!cancelled) setGoals(x);
      })
      .catch(() => {
        if (!cancelled) setGoals([]);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey, tick]);
  const reload = () => setTick((t) => t + 1);
  if (goals === null) return null;
  return (
    <section className={SECTION}>
      <div className="mb-3 flex items-center justify-between">
        <h2 className={H2 + " mb-0"}>יעדי חיסכון</h2>
        {editing === null && (
          <button className={BTN} onClick={() => setEditing("new")}>
            יעד חדש
          </button>
        )}
      </div>
      {goals.length === 0 && editing === null && (
        <p className="text-sm text-muted">
          עוד אין יעדים. אפשר להגדיר למשל &quot;דירה&quot; או &quot;קרן חירום&quot;, ואני אראה כמה כבר יש, כמה צריך להפקיד בחודש
          ואזכיר אם הפקדה לא הגיעה.
        </p>
      )}
      <div className="space-y-4">
        {goals.map((g) =>
          editing !== "new" && editing?.id === g.id ? (
            <GoalForm
              key={g.id}
              initial={g}
              onCancel={() => setEditing(null)}
              onSave={(body) =>
                run(() => updateGoal(g.id, body), "היעד עודכן").then(() => {
                  setEditing(null);
                  reload();
                })
              }
            />
          ) : (
            <GoalRow
              key={g.id}
              g={g}
              onEdit={() => setEditing(g)}
              onDelete={() =>
                run(() => deleteGoal(g.id), "היעד נמחק").then(reload)
              }
            />
          ),
        )}
        {editing === "new" && (
          <GoalForm
            onCancel={() => setEditing(null)}
            onSave={(body) =>
              run(() => addGoal(body), "היעד נשמר").then(() => {
                setEditing(null);
                reload();
              })
            }
          />
        )}
      </div>
    </section>
  );
}

function GoalRow({ g, onEdit, onDelete }: { g: Goal; onEdit: () => void; onDelete: () => void }) {
  const p = g.progress;
  const width = Math.max(0, Math.min(100, p.pct));
  return (
    <div className="rounded-xl border border-line p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="font-medium text-ink">{g.name}</div>
        <div className="text-sm text-muted">
          {nis(p.current_ils)} מתוך {nis(g.target_ils)}
          {g.target_date && ` · עד ${mmyyyy(g.target_date)}`}
        </div>
      </div>
      <div className="mt-2 flex h-2 overflow-hidden rounded-full bg-inset" aria-hidden>
        <div className={p.reached ? "bg-forest" : "bg-ink/60"} style={{ width: `${width}%` }} />
      </div>
      <div className="mt-2 space-y-1 text-sm text-muted">
        {p.reached ? (
          <p className="text-forest">הגעתם ליעד.</p>
        ) : (
          <>
            <p>
              {p.pct.toFixed(1)}% · חסרים {nis(p.remaining_ils)}
            </p>
            {p.required_monthly_ils != null && (
              <p>
                כדי להגיע בזמן צריך {nis(p.required_monthly_ils)} בחודש
                {g.monthly_deposit_ils ? ` (מתוכנן ${nis(g.monthly_deposit_ils)})` : ""}.
                {p.on_track === true && <span className="text-forest"> בקצב הזה תגיעו.</span>}
                {p.on_track === false && <span className="text-terracotta"> בקצב הזה לא תגיעו בזמן.</span>}
              </p>
            )}
            {!g.target_date && p.eta && <p>בקצב הנוכחי תגיעו בערך ב-{mmyyyy(p.eta)}.</p>}
            {g.deposited_ils != null && g.monthly_deposit_ils ? (
              <p>
                נכנסו לתיק החודש כ-{nis(g.deposited_ils)} מתוך {nis(g.monthly_deposit_ils)}.
              </p>
            ) : null}
          </>
        )}
      </div>
      <div className="mt-2 flex gap-2">
        <button className={BTN} onClick={onEdit}>
          עריכה
        </button>
        <DeleteButton onConfirm={onDelete} />
      </div>
    </div>
  );
}

function GoalForm({
  initial,
  onSave,
  onCancel,
}: {
  initial?: Goal;
  onSave: (g: GoalInput) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [target, setTarget] = useState(initial ? String(initial.target_ils) : "");
  const [date, setDate] = useState(initial?.target_date ?? "");
  const [counts, setCounts] = useState<NetWorthPart[]>(initial?.counts ?? DEFAULT_COUNTS);
  const [deposit, setDeposit] = useState(initial?.monthly_deposit_ils ? String(initial.monthly_deposit_ils) : "");
  const [day, setDay] = useState(initial?.deposit_day ? String(initial.deposit_day) : "");
  const [ret, setRet] = useState(String(initial?.expected_return_pct ?? 4));
  const valid = name.trim() !== "" && Number(target) > 0 && counts.length > 0;
  const toggle = (k: NetWorthPart) =>
    setCounts((c) => (c.includes(k) ? c.filter((x) => x !== k) : [...c, k]));
  return (
    <div className="space-y-3 rounded-xl border border-line bg-inset/40 p-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="שם היעד">
          <input className={INPUT} value={name} onChange={(e) => setName(e.target.value)} placeholder="דירה" />
        </Field>
        <Field label="סכום יעד (₪)">
          <input className={INPUT} type="number" min={1} value={target} onChange={(e) => setTarget(e.target.value)} />
        </Field>
        <Field label="עד תאריך (לא חובה)">
          <input className={INPUT} type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="הפקדה חודשית מתוכננת (₪)">
          <input className={INPUT} type="number" min={0} value={deposit} onChange={(e) => setDeposit(e.target.value)} />
        </Field>
        <Field label="יום ההפקדה בחודש (1–28)">
          <input className={INPUT} type="number" min={1} max={28} value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
        <Field label="תשואה שנתית משוערת (%)">
          <input className={INPUT} type="number" step="0.5" value={ret} onChange={(e) => setRet(e.target.value)} />
        </Field>
      </div>
      <div>
        <div className="mb-1 text-xs text-faint">מה נספר ליעד</div>
        <div className="flex flex-wrap gap-2">
          {GOAL_PARTS.map((k) => (
            <label key={k} className="flex items-center gap-1 text-sm text-muted">
              <input type="checkbox" checked={counts.includes(k)} onChange={() => toggle(k)} />
              {PART_LABELS[k]}
            </label>
          ))}
        </div>
      </div>
      <p className="text-xs text-faint">
        אם תגדירו יום הפקדה, אזכיר כמה ימים אחריו אם לא ראיתי שהכסף נכנס לתיק. ההפקדה מזוהה לפי הדוחות, אז קנייה מופיעה
        רק אחרי הדוח הבא.
      </p>
      <div className="flex gap-2">
        <button
          className={BTN_PRIMARY}
          disabled={!valid}
          onClick={() =>
            onSave({
              name: name.trim(),
              target_ils: Number(target),
              target_date: date || null,
              counts,
              monthly_deposit_ils: deposit ? Number(deposit) : null,
              deposit_day: day ? Number(day) : null,
              expected_return_pct: ret === "" ? 4 : Number(ret),
            })
          }
        >
          שמירה
        </button>
        <button className={BTN} onClick={onCancel}>
          ביטול
        </button>
      </div>
    </div>
  );
}

// ─── totals ────────────────────────────────────────────────────────────────

function Totals({
  h,
  memberFilter,
  setMemberFilter,
}: {
  h: Household;
  memberFilter: number | "all";
  setMemberFilter: (v: number | "all") => void;
}) {
  const s =
    memberFilter === "all"
      ? h.summary.household
      : h.summary.members.find((m) => m.member_id === memberFilter) ?? h.summary.household;
  const kinds = Object.entries(s.by_kind).filter(([, v]) => (v ?? 0) > 0) as [SavingsKind, number][];
  return (
    <section className={SECTION}>
      <h2 className={H2}>פנסיה, השתלמות וגמל</h2>
      <div className="mb-4 flex flex-wrap gap-2">
        <FilterChip active={memberFilter === "all"} onClick={() => setMemberFilter("all")}>
          כל הבית
        </FilterChip>
        {h.members.map((m) => (
          <FilterChip key={m.id} active={memberFilter === m.id} onClick={() => setMemberFilter(m.id)}>
            {m.display_name}
          </FilterChip>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Stat label="סך החיסכון" value={nis(s.savings_total_ils)} />
        <Stat label="הפקדות בחודש" value={nis(s.monthly_deposits_ils)} />
        <Stat label="פרמיות ביטוח בחודש" value={nis(s.monthly_premiums_ils)} />
        <Stat
          label="שינוי מהייבוא הקודם"
          value={s.growth_known ? nis(s.growth_ils) : "—"}
          tone={s.growth_known ? (s.growth_ils >= 0 ? "pos" : "neg") : undefined}
        />
      </div>
      {s.estimate_known && (
        <p className="mt-4 text-sm text-muted">
          הערכה לפי התשואות הרשמיות עד {mmyyyy(s.estimate_as_of)}:{" "}
          <span className="text-ink">{nis(s.estimated_total_ils)}</span>{" "}
          <span className={s.estimate_change_ils >= 0 ? "text-forest" : "text-terracotta"}>
            ({signedNis(s.estimate_change_ils)} מאז הייבוא)
          </span>
          {s.estimate_rough && <span className="mr-1 text-xs text-faint">בפנסיה ההערכה גסה יותר.</span>}
        </p>
      )}
      {kinds.length > 0 && (
        <div className="mt-4 flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted">
          {kinds.map(([k, v]) => (
            <span key={k}>
              {KIND_LABELS[k] ?? k}: <span className="text-ink">{nis(v)}</span>
            </span>
          ))}
        </div>
      )}
    </section>
  );
}

function FilterChip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      aria-pressed={active}
      className={`min-h-9 rounded-full border px-4 text-sm ${
        active ? "border-forest bg-forest font-semibold text-on-accent" : "border-line bg-card text-ink hover:border-forest"
      }`}
    >
      {children}
    </button>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: "pos" | "neg" }) {
  return (
    <div>
      <div className="text-xs text-faint">{label}</div>
      <div
        className={`mt-1 font-serif text-xl font-semibold tabular-nums ${
          tone === "pos" ? "text-forest" : tone === "neg" ? "text-terracotta" : "text-ink"
        }`}
      >
        {value}
      </div>
    </div>
  );
}

// ─── reminders & flags ─────────────────────────────────────────────────────

function Reminders({
  h,
  memberName,
  run,
}: {
  h: Household;
  memberName: Map<number, string>;
  run: Run;
}) {
  return (
    <section className={SECTION}>
      <div className="mb-3 flex items-center justify-between">
        <h2 className={H2 + " mb-0"}>מה מחכה לכם</h2>
        <button
          className={BTN}
          onClick={() =>
            run(async () => {
              const r = await sendRemindersNow();
              if (r.due === 0) throw new Error("אין כרגע תזכורת חדשה לשלוח (כל מה שפתוח כבר נשלח).");
              const ok = Object.values(r.sent).some((ch) => Object.values(ch).includes("sent"));
              if (!ok)
                throw new Error(
                  "לא נשלח כלום: צריך להפעיל טלגרם או מייל בהגדרות (Settings), ואז לנסות שוב.",
                );
            }, "נשלח בטלגרם או במייל לפי ההגדרות")
          }
        >
          שלח עכשיו
        </button>
      </div>
      {h.reminders.length === 0 ? (
        <p className="text-sm text-muted">אין כרגע משהו שמחכה לכם.</p>
      ) : (
        <ul className="space-y-3">
          {h.reminders.map((r) => (
            <li key={r.key} className="flex gap-3">
              <span
                className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-[13px] bg-wash-neg text-terracotta"
                aria-hidden
              >
                <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
                  <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
                </svg>
              </span>
              <div className="min-w-0 flex-1">
              <div className="text-[15px] font-semibold">
                {r.title_he}
                {r.member_id != null && (
                  <span className="mr-2 text-xs text-faint">({memberName.get(r.member_id)})</span>
                )}
              </div>
              <div className="mt-0.5 whitespace-pre-line text-sm text-muted">{r.body_he}</div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Flags({ h, memberName }: { h: Household; memberName: Map<number, string> }) {
  if (h.flags.length === 0) return null;
  return (
    <section className={SECTION}>
      <h2 className={H2}>שווה לבדוק</h2>
      <ul className="space-y-2 text-sm">
        {h.flags.map((f, i) => (
          <li key={`${f.code}-${f.ref}-${i}`} className="flex gap-2">
            <span
              className={`mt-1.5 h-2 w-2 flex-shrink-0 rounded-full ${f.level === "warn" ? "bg-terracotta" : "bg-ochre"}`}
              aria-hidden
            />
            <span>
              {f.text_he}
              <span className="mr-2 text-xs text-faint">({memberName.get(f.member_id)})</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

// ─── tables ────────────────────────────────────────────────────────────────

function Accounts({
  rows,
  memberName,
  run,
  onDelete,
}: {
  rows: SavingsAccount[];
  memberName: Map<number, string>;
  run: Run;
  onDelete: (id: number) => void;
}) {
  const [busy, setBusy] = useState(false);
  const linked = rows.some((a) => a.fund_id);
  async function refresh() {
    setBusy(true);
    await run(async () => {
      const r = await refreshReturns();
      const missing = r.errors.map((e) => e.fund_id).join(", ");
      if (missing) throw new Error(`לא מצאתי תשואות למספרי קופה: ${missing}. כדאי לבדוק את המספר.`);
    }, "התשואות עודכנו");
    setBusy(false);
  }
  return (
    <section className={SECTION}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className={H2 + " mb-0"}>חסכונות ({rows.length})</h2>
        {linked && (
          <button className={BTN} disabled={busy} onClick={refresh}>
            {busy ? "מעדכן…" : "עדכן תשואות"}
          </button>
        )}
      </div>
      {rows.length === 0 ? (
        <p className="text-sm text-muted">עוד אין נתונים. אפשר לייבא קובץ מהמסלקה הפנסיונית למטה.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-xs text-faint">
              <tr className="border-b border-line">
                <Th>של מי</Th>
                <Th>סוג</Th>
                <Th>חברה</Th>
                <Th>מסלול</Th>
                <Th>מס&apos; קופה</Th>
                <Th>יתרה</Th>
                <Th>נכון ל</Th>
                <Th>הערכה היום</Th>
                <Th>הפקדה חודשית</Th>
                <Th>ד&quot;נ מהפקדה</Th>
                <Th>ד&quot;נ מצבירה</Th>
                <Th>פתוח מ</Th>
                <Th />
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.id} className="border-b border-line/60">
                  <Td>{memberName.get(a.member_id ?? -1)}</Td>
                  <Td>
                    {KIND_LABELS[a.kind] ?? a.kind}
                    {a.is_active === false && <span className="mr-1 text-xs text-ochre">(לא פעיל)</span>}
                  </Td>
                  <Td>
                    {a.provider}
                    {a.account_ref && <span className="mr-1 text-xs text-faint">{a.account_ref}</span>}
                  </Td>
                  <Td>{a.track_name ?? a.plan_name ?? "—"}</Td>
                  <Td>
                    <FundCell account={a} run={run} />
                  </Td>
                  <Td>{nis(a.balance_ils)}</Td>
                  <Td>{d(a.balance_date)}</Td>
                  <Td>
                    {a.estimate ? (
                      <span title={`תשואת המסלול: ${a.estimate.track_return_pct}% ב-${a.estimate.months} חודשים`}>
                        {nis(a.estimate.estimated_balance_ils)}
                        <span className="mr-1 text-xs text-faint">
                          עד {mmyyyy(a.estimate.estimate_as_of)}
                          {a.estimate.rough && " (גס)"}
                        </span>
                      </span>
                    ) : (
                      "—"
                    )}
                  </Td>
                  <Td>{nis(a.monthly_deposit_ils)}</Td>
                  <Td>{pct(a.fee_deposit_pct)}</Td>
                  <Td>{pct(a.fee_balance_pct)}</Td>
                  <Td>{d(a.opened_date)}</Td>
                  <Td>
                    <DeleteButton onConfirm={() => a.id != null && onDelete(a.id)} />
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-3 text-xs text-faint">
        &quot;הערכה היום&quot; = היתרה מהייבוא האחרון, מגולגלת עם התשואה החודשית הרשמית של המסלול (רשות שוק
        ההון), פחות דמי ניהול, פלוס הפקדות. התשואות מתפרסמות בערך חודש באיחור, וכל ייבוא חדש מחליף את ההערכה
        ביתרה האמיתית.
      </p>
    </section>
  );
}

function FundCell({ account, run }: { account: SavingsAccount; run: Run }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(account.fund_id ?? "");
  const [q, setQ] = useState(account.track_name ?? "");
  const [hits, setHits] = useState<FundSearchHit[] | null>(null);
  const [searchErr, setSearchErr] = useState<string | null>(null);
  if (!RETURNS_KINDS.includes(account.kind) || account.id == null) return <>—</>;
  const id = account.id;

  async function search() {
    setSearchErr(null);
    setHits(null);
    try {
      setHits(await searchFunds(account.kind, q));
    } catch (e) {
      setSearchErr(e instanceof Error ? e.message : String(e));
    }
  }
  async function save(fund: string | null) {
    await run(async () => {
      await setAccountFund(id, fund);
      if (fund) await refreshReturns();
    }, fund ? "מספר הקופה נשמר והתשואות עודכנו" : "מספר הקופה הוסר");
    setOpen(false);
  }

  if (!open) {
    return (
      <button className="text-label underline-offset-2 hover:underline" onClick={() => setOpen(true)}>
        {account.fund_id ?? "הוספה"}
      </button>
    );
  }
  return (
    <div className="min-w-56 space-y-2 py-1">
      <div className="flex gap-1">
        <input
          className={INPUT + " w-24"}
          inputMode="numeric"
          value={value}
          placeholder="מספר"
          onChange={(e) => setValue(e.target.value.replace(/\D/g, ""))}
        />
        <button className={BTN_PRIMARY} disabled={!/^\d{3,8}$/.test(value)} onClick={() => save(value)}>
          שמור
        </button>
        {account.fund_id && (
          <button className={BTN} onClick={() => save(null)}>
            הסר
          </button>
        )}
        <button className={BTN} onClick={() => setOpen(false)}>
          ביטול
        </button>
      </div>
      <div className="flex gap-1">
        <input
          className={INPUT + " flex-1"}
          value={q}
          placeholder="חיפוש לפי שם המסלול"
          onChange={(e) => setQ(e.target.value)}
        />
        <button className={BTN} disabled={q.trim().length < 2} onClick={search}>
          חפש
        </button>
      </div>
      {searchErr && <p className="text-xs text-terracotta">{searchErr}</p>}
      {hits && hits.length === 0 && <p className="text-xs text-muted">לא נמצא. אפשר לנסות מילה אחרת.</p>}
      {hits && hits.length > 0 && (
        <ul className="max-h-40 overflow-y-auto text-xs">
          {hits.map((x) => (
            <li key={x.fund_id}>
              <button className="w-full py-0.5 text-right hover:text-forest" onClick={() => setValue(x.fund_id)}>
                {x.fund_id} · {x.fund_name ?? "—"}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Policies({
  rows,
  memberName,
  onDelete,
}: {
  rows: InsurancePolicy[];
  memberName: Map<number, string>;
  onDelete: (id: number) => void;
}) {
  return (
    <section className={SECTION}>
      <h2 className={H2}>ביטוחים ({rows.length})</h2>
      {rows.length === 0 ? (
        <p className="text-sm text-muted">עוד אין נתונים. אפשר לייבא את קובץ האקסל מהר הביטוח למטה.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-xs text-faint">
              <tr className="border-b border-line">
                <Th>של מי</Th>
                <Th>ענף</Th>
                <Th>סוג</Th>
                <Th>חברה</Th>
                <Th>פרמיה</Th>
                <Th>תקופה</Th>
                <Th>עד</Th>
                <Th />
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id} className="border-b border-line/60">
                  <Td>{memberName.get(p.member_id ?? -1)}</Td>
                  <Td>{[p.main_branch, p.sub_branch].filter(Boolean).join(" / ") || "—"}</Td>
                  <Td>{p.product_type ?? "—"}</Td>
                  <Td>
                    {p.provider}
                    {p.policy_ref && <span className="mr-1 text-xs text-faint">{p.policy_ref}</span>}
                  </Td>
                  <Td>{nis(p.premium_ils)}</Td>
                  <Td>{p.premium_period ? PERIOD_LABELS[p.premium_period] : "—"}</Td>
                  <Td>{d(p.end_date)}</Td>
                  <Td>
                    <DeleteButton onConfirm={() => p.id != null && onDelete(p.id)} />
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const Th = ({ children }: { children?: React.ReactNode }) => (
  <th className="px-2 py-2 text-right font-medium">{children}</th>
);
const Td = ({ children }: { children?: React.ReactNode }) => (
  <td className="whitespace-nowrap px-2 py-2">{children}</td>
);

function DeleteButton({ onConfirm }: { onConfirm: () => void }) {
  return (
    <button
      className="text-xs text-faint hover:text-terracotta"
      onClick={() => {
        if (window.confirm("למחוק את השורה?")) onConfirm();
      }}
    >
      מחק
    </button>
  );
}

// ─── import ────────────────────────────────────────────────────────────────

function ImportPanel({ members, run }: { members: FinanceMember[]; run: Run }) {
  const [picked, setMemberId] = useState<number | null>(null);
  const memberId = picked ?? members[0]?.id ?? null;
  const [hint, setHint] = useState<"" | "savings" | "insurance">("");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [include, setInclude] = useState<boolean[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [counts, setCounts] = useState<string | null>(null);

  async function onFile(f: File | undefined) {
    if (!f || memberId == null) return;
    setBusy(true);
    setErr(null);
    setPreview(null);
    try {
      const p = await previewImport(memberId, f, hint || undefined);
      setPreview(p);
      setInclude(p.rows.map(() => true));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!preview || memberId == null) return;
    const rows = preview.rows.filter((_, i) => include[i]);
    setBusy(true);
    await run(async () => {
      const r = await commitImport(memberId, preview.kind, rows);
      setNotice(r);
      setPreview(null);
    });
    setBusy(false);
  }
  function setNotice(r: { created: number; updated: number }) {
    setCounts(`נשמר: ${r.created} חדשים, ${r.updated} עודכנו`);
  }

  return (
    <section className={SECTION}>
      <h2 className={H2}>ייבוא קובץ</h2>
      <p className="mb-3 text-sm text-muted">
        מהמסלקה הפנסיונית: את קובץ ה-Excel או את קובץ ה-XML מתוך ה-ZIP. מהר הביטוח: הקובץ של
        &quot;ייצוא לאקסל&quot;. מספר ת&quot;ז לא נשמר, ומספרי פוליסה נשמרים רק עם 4 ספרות אחרונות.
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <label className="text-sm">
          של מי:{" "}
          <select
            className={INPUT}
            value={memberId ?? ""}
            onChange={(e) => setMemberId(Number(e.target.value))}
          >
            {members.map((m) => (
              <option key={m.id} value={m.id}>
                {m.display_name}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          סוג:{" "}
          <select
            className={INPUT}
            value={hint}
            onChange={(e) => setHint(e.target.value as typeof hint)}
          >
            <option value="">זיהוי אוטומטי</option>
            <option value="savings">חסכונות (מסלקה)</option>
            <option value="insurance">ביטוחים (הר הביטוח)</option>
          </select>
        </label>
        <input
          type="file"
          accept=".xlsx,.xls,.csv,.xml,.html,.htm"
          disabled={busy || memberId == null}
          onChange={(e) => {
            void onFile(e.target.files?.[0]);
            e.target.value = "";
          }}
          className="text-sm"
        />
        <button className={BTN} onClick={() => run(() => downloadTemplate("savings"))}>
          תבנית חסכונות
        </button>
        <button className={BTN} onClick={() => run(() => downloadTemplate("insurance"))}>
          תבנית ביטוחים
        </button>
      </div>
      {err && <p className="mt-3 text-sm text-terracotta">{err}</p>}
      {counts && !preview && <p className="mt-3 text-sm text-forest">{counts}</p>}

      {preview && (
        <div className="mt-4 space-y-3">
          <p className="text-sm">
            נמצאו {preview.rows.length} שורות של {preview.kind === "savings" ? "חסכונות" : "ביטוחים"}.
            סמנו מה לשמור:
          </p>
          {preview.warnings.length > 0 && (
            <ul className="list-disc pr-5 text-sm text-ochre">
              {preview.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}
          <ul className="max-h-80 space-y-1 overflow-y-auto text-sm">
            {preview.rows.map((r, i) => (
              <li key={i} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={include[i] ?? false}
                  onChange={(e) =>
                    setInclude((prev) => prev.map((v, j) => (j === i ? e.target.checked : v)))
                  }
                />
                <PreviewRow row={r} kind={preview.kind} />
              </li>
            ))}
          </ul>
          <div className="flex gap-2">
            <button className={BTN_PRIMARY} disabled={busy} onClick={() => void save()}>
              שמור
            </button>
            <button className={BTN} onClick={() => setPreview(null)}>
              ביטול
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function PreviewRow({ row, kind }: { row: SavingsAccount | InsurancePolicy; kind: string }) {
  if (kind === "savings") {
    const a = row as SavingsAccount;
    return (
      <span>
        {KIND_LABELS[a.kind] ?? a.kind} · {a.provider} {a.account_ref ?? ""} · {nis(a.balance_ils)}
        {a.fee_balance_pct != null && ` · ד"נ ${pct(a.fee_balance_pct)}`}
      </span>
    );
  }
  const p = row as InsurancePolicy;
  return (
    <span>
      {[p.main_branch, p.product_type].filter(Boolean).join(" / ")} · {p.provider} ·{" "}
      {nis(p.premium_ils)} {p.premium_period ? PERIOD_LABELS[p.premium_period] : ""}
    </span>
  );
}

// ─── manual account ────────────────────────────────────────────────────────

function ManualAccount({ members, run }: { members: FinanceMember[]; run: Run }) {
  const [open, setOpen] = useState(false);
  const [memberId, setMemberId] = useState<number | null>(members[0]?.id ?? null);
  const [a, setA] = useState<SavingsAccount>({ kind: "hishtalmut", provider: "" });
  const num = (v: string) => (v === "" ? null : Number(v));

  if (!open)
    return (
      <button className={BTN} onClick={() => setOpen(true)}>
        + הוספת חשבון ידנית
      </button>
    );
  return (
    <section className={SECTION}>
      <h2 className={H2}>הוספת חשבון ידנית</h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Field label="של מי">
          <select
            className={INPUT}
            value={memberId ?? ""}
            onChange={(e) => setMemberId(Number(e.target.value))}
          >
            {members.map((m) => (
              <option key={m.id} value={m.id}>
                {m.display_name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="סוג">
          <select
            className={INPUT}
            value={a.kind}
            onChange={(e) => setA({ ...a, kind: e.target.value as SavingsKind })}
          >
            {Object.entries(KIND_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </Field>
        <Field label="חברה">
          <input className={INPUT} value={a.provider} onChange={(e) => setA({ ...a, provider: e.target.value })} />
        </Field>
        <Field label="יתרה (₪)">
          <input className={INPUT} type="number" onChange={(e) => setA({ ...a, balance_ils: num(e.target.value) })} />
        </Field>
        <Field label="נכון לתאריך">
          <input className={INPUT} type="date" onChange={(e) => setA({ ...a, balance_date: e.target.value || null })} />
        </Field>
        <Field label="הפקדה חודשית (₪)">
          <input
            className={INPUT}
            type="number"
            onChange={(e) => setA({ ...a, monthly_deposit_ils: num(e.target.value) })}
          />
        </Field>
        <Field label="דמי ניהול מהפקדה (%)">
          <input
            className={INPUT}
            type="number"
            step="0.01"
            onChange={(e) => setA({ ...a, fee_deposit_pct: num(e.target.value) })}
          />
        </Field>
        <Field label="דמי ניהול מצבירה (%)">
          <input
            className={INPUT}
            type="number"
            step="0.01"
            onChange={(e) => setA({ ...a, fee_balance_pct: num(e.target.value) })}
          />
        </Field>
        <Field label="תאריך פתיחה">
          <input className={INPUT} type="date" onChange={(e) => setA({ ...a, opened_date: e.target.value || null })} />
        </Field>
      </div>
      <div className="mt-4 flex gap-2">
        <button
          className={BTN_PRIMARY}
          disabled={!a.provider || memberId == null}
          onClick={() =>
            run(async () => {
              await addAccount(memberId as number, a);
              setOpen(false);
              setA({ kind: "hishtalmut", provider: "" });
            }, "החשבון נוסף")
          }
        >
          הוסף
        </button>
        <button className={BTN} onClick={() => setOpen(false)}>
          ביטול
        </button>
      </div>
    </section>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="text-xs text-faint">{label}</span>
      {children}
    </label>
  );
}

// ─── tax years ─────────────────────────────────────────────────────────────

function TaxYears({ h, run }: { h: Household; run: Run }) {
  const thisYear = Number(h.today.slice(0, 4));
  const [year, setYear] = useState(thisYear - 1);
  return (
    <section className={SECTION}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className={H2 + " mb-0"}>מס: מה קרה בשנה</h2>
        <select className={INPUT} value={year} onChange={(e) => setYear(Number(e.target.value))}>
          {[0, 1, 2, 3, 4, 5, 6].map((k) => (
            <option key={k} value={thisYear - k}>
              {thisYear - k}
            </option>
          ))}
        </select>
      </div>
      <p className="mb-4 text-sm text-muted">
        מה שתמלאו כאן קובע אילו תזכורות יגיעו: תיאום מס כשיש יותר ממעסיק אחד, וחישוב החזר מס כשיש
        סיבה טובה (החלפת עבודה, חודשים בלי עבודה, מילואים).
      </p>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {h.members.map((m) => (
          <TaxYearForm
            key={`${m.id}-${year}`}
            member={m}
            year={year}
            initial={h.tax_years.find((t) => t.member_id === m.id && t.year === year)}
            run={run}
          />
        ))}
      </div>
    </section>
  );
}

function TaxYearForm({
  member,
  year,
  initial,
  run,
}: {
  member: FinanceMember;
  year: number;
  initial?: TaxYearFacts;
  run: Run;
}) {
  const [f, setF] = useState<TaxYearFacts>(initial ?? { refund_status: "not_started" });
  const num = (v: string) => (v === "" ? null : Number(v));
  const tri = (v: boolean | null | undefined) => (v == null ? "" : v ? "yes" : "no");
  const fromTri = (v: string) => (v === "" ? null : v === "yes");

  return (
    <div className="rounded-xl border border-line p-4">
      <div className="mb-3 text-sm font-medium">{member.display_name}</div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="כמה מעסיקים במקביל">
          <input
            className={INPUT}
            type="number"
            min={0}
            value={f.employers_count ?? ""}
            onChange={(e) => setF({ ...f, employers_count: num(e.target.value) })}
          />
        </Field>
        <Field label="תיאום מס בוצע">
          <select
            className={INPUT}
            value={tri(f.coordination_done)}
            onChange={(e) => setF({ ...f, coordination_done: fromTri(e.target.value) })}
          >
            <option value="">לא ידוע</option>
            <option value="yes">כן</option>
            <option value="no">לא</option>
          </select>
        </Field>
        <Field label="החלפתי עבודה">
          <select
            className={INPUT}
            value={tri(f.changed_job)}
            onChange={(e) => setF({ ...f, changed_job: fromTri(e.target.value) })}
          >
            <option value="">לא ידוע</option>
            <option value="yes">כן</option>
            <option value="no">לא</option>
          </select>
        </Field>
        <Field label="חודשים בלי עבודה">
          <input
            className={INPUT}
            type="number"
            min={0}
            max={12}
            value={f.months_without_work ?? ""}
            onChange={(e) => setF({ ...f, months_without_work: num(e.target.value) })}
          />
        </Field>
        <Field label="ימי מילואים קרביים">
          <input
            className={INPUT}
            type="number"
            min={0}
            value={f.reserve_combat_days ?? ""}
            onChange={(e) => setF({ ...f, reserve_combat_days: num(e.target.value) })}
          />
        </Field>
        <Field label="טופס 106 התקבל">
          <select
            className={INPUT}
            value={tri(f.forms_106_received)}
            onChange={(e) => setF({ ...f, forms_106_received: fromTri(e.target.value) })}
          >
            <option value="">לא ידוע</option>
            <option value="yes">כן</option>
            <option value="no">לא</option>
          </select>
        </Field>
        <Field label="החזר מס">
          <select
            className={INPUT}
            value={f.refund_status}
            onChange={(e) => setF({ ...f, refund_status: e.target.value as RefundStatus })}
          >
            {Object.entries(REFUND_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <button
        className={BTN_PRIMARY + " mt-3"}
        onClick={() => run(() => putTaxYear(member.id, year, f), `נשמר ל-${year}`)}
      >
        שמור
      </button>
    </div>
  );
}

// ─── members ───────────────────────────────────────────────────────────────

function MembersPanel({ h, run }: { h: Household; run: Run }) {
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [invite, setInvite] = useState<{ member: string; code: string } | null>(null);

  return (
    <section className={SECTION}>
      <h2 className={H2}>מי בבית</h2>
      <ul className="mb-4 space-y-2 text-sm">
        {h.members.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center gap-3">
            <span>
              {m.display_name}
              {m.is_me && <span className="mr-1 text-xs text-faint">(את/ה)</span>}
            </span>
            <span className="text-xs text-faint">
              {m.linked ? "מחובר/ת עם חשבון משלו/ה" : m.relation === "self" ? "" : "בלי חשבון"}
            </span>
            {h.is_owner && m.relation !== "self" && !m.linked && (
              <button
                className="text-xs text-forest hover:underline"
                onClick={() =>
                  run(async () => {
                    const r = await inviteMember(m.id);
                    setInvite({ member: m.display_name, code: r.code });
                  })
                }
              >
                קוד הזמנה
              </button>
            )}
            {h.is_owner && m.relation !== "self" && (
              <button
                className="text-xs text-faint hover:text-terracotta"
                onClick={() => {
                  if (window.confirm(`למחוק את ${m.display_name} וכל הנתונים שלו/ה?`))
                    void run(() => deleteMember(m.id), "נמחק");
                }}
              >
                מחק
              </button>
            )}
          </li>
        ))}
      </ul>
      {invite && (
        <p className="mb-4 rounded-xl bg-inset px-3 py-2 text-sm">
          הקוד ל{invite.member}: <span className="font-mono font-semibold">{invite.code}</span>. הוא
          בתוקף 48 שעות. מתחברים עם המשתמש שלהם, נכנסים לעמוד הזה ומדביקים אותו ב&quot;הצטרפות לבית&quot;.
        </p>
      )}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
        {h.is_owner && (
          <div className="flex items-end gap-2">
            <Field label="הוספת בן/בת זוג או בן משפחה">
              <input className={INPUT} value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <button
              className={BTN}
              disabled={!name.trim()}
              onClick={() =>
                run(async () => {
                  await addMember(name.trim());
                  setName("");
                }, "נוסף")
              }
            >
              הוסף
            </button>
          </div>
        )}
        {h.is_owner ? (
          <div className="flex items-end gap-2">
            <Field label="הצטרפות לבית קיים (קוד)">
              <input className={INPUT} value={code} onChange={(e) => setCode(e.target.value)} />
            </Field>
            <button
              className={BTN}
              disabled={code.trim().length < 4}
              onClick={() =>
                run(async () => {
                  await joinHousehold(code.trim());
                  setCode("");
                }, "הצטרפת לבית")
              }
            >
              הצטרף
            </button>
          </div>
        ) : (
          <button
            className={BTN}
            onClick={() => {
              if (window.confirm("לצאת מהבית המשותף? הנתונים נשארים אצל מי שפתח אותו."))
                void run(() => leaveHousehold(), "יצאת מהבית");
            }}
          >
            יציאה מהבית המשותף
          </button>
        )}
      </div>
    </section>
  );
}
