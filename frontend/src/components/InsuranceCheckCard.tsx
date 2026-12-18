"use client";

/**
 * V40: "כפל ביטוחים" on /finance. Shows overlapping cover found in the
 * imported הר הביטוח policies, its yearly cost, questions to ask the insurer
 * or agent, and the official rules for cancelling. Information only: it never
 * tells the user to cancel. Self-contained (own fetch + state) so it doesn't
 * grow finance/page.tsx.
 */

import { useCallback, useEffect, useState } from "react";
import {
  getInsuranceCheck,
  putHealthPlan,
  type HealthPlan,
  type InsuranceCheck,
  type Kupah,
  type Overlap,
  type ShabanTier,
} from "@/lib/insuranceCheckApi";

const SECTION = "rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60";
const H2 = "mb-3 font-serif text-base font-semibold text-ink";
const BTN =
  "rounded-xl border border-line bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest disabled:opacity-50";
const INPUT = "rounded-xl border border-line bg-inset min-h-10 px-3 py-2 text-base sm:text-sm text-ink";

const nis = (n: number | null | undefined) =>
  n == null ? "—" : `₪${Math.round(n).toLocaleString("he-IL")}`;

export default function InsuranceCheckCard({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<InsuranceCheck | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await getInsuranceCheck());
      setErr(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    getInsuranceCheck()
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

  if (!data) {
    return err ? (
      <section className={SECTION}>
        <h2 className={H2}>כפל ביטוחים</h2>
        <p className="text-sm text-terracotta">{err}</p>
      </section>
    ) : null;
  }

  const warn = data.overlaps.filter((o) => o.severity === "warn");
  const info = data.overlaps.filter((o) => o.severity === "info");
  const needNames = data.members.filter((m) => data.needs_plan.includes(m.id)).map((m) => m.display_name);

  return (
    <section className={SECTION}>
      <h2 className={H2}>כפל ביטוחים</h2>
      {err && <p className="mb-2 text-sm text-terracotta">{err}</p>}

      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        <Stat label="כל הפרמיות בשנה" value={nis(data.totals.yearly_premiums_ils)} />
        <Stat
          label="בפוליסות שכנראה חופפות"
          value={nis(data.totals.yearly_in_overlaps_ils)}
          tone={data.totals.yearly_in_overlaps_ils > 0 ? "neg" : undefined}
        />
        <Stat label="פוליסות בתוקף" value={String(data.totals.live_policies)} />
      </div>

      {data.totals.live_policies === 0 && (
        <p className="mt-3 text-sm text-muted">
          עוד אין ביטוחים. אחרי ייבוא הקובץ מהר הביטוח הבדיקה תרוץ כאן.
        </p>
      )}
      {needNames.length > 0 && (
        <p className="mt-3 rounded-xl bg-inset px-3 py-2 text-sm text-ink">
          כדי לבדוק חפיפה בין ביטוח הניתוחים לשב״ן, צריך לבחור קופה ורמת שב״ן עבור: {needNames.join(", ")}.
        </p>
      )}

      {data.overlaps.length > 0 && (
        <div className="mt-4 space-y-3">
          {[...warn, ...info].map((o) => (
            <OverlapItem key={o.key} o={o} />
          ))}
        </div>
      )}
      {data.totals.live_policies > 0 && data.overlaps.length === 0 && (
        <p className="mt-3 text-sm text-muted">לא מצאתי חפיפה לפי הנתונים שיש כאן.</p>
      )}

      <PlansForm data={data} onSaved={load} onError={setErr} />

      <details className="mt-4 text-sm">
        <summary className="cursor-pointer text-label hover:text-ink">מה חשוב לדעת לפני שמשנים פוליסה</summary>
        <ul className="mt-2 list-disc space-y-1 pr-5 text-muted">
          {data.cancel_rules.map((r) => (
            <li key={r.text}>
              {r.text}{" "}
              <a href={r.source_url} target="_blank" rel="noreferrer" className="text-xs text-faint underline">
                {r.source_title}
              </a>
            </li>
          ))}
        </ul>
      </details>

      <p className="mt-3 text-xs text-faint">
        {data.disclaimer} הכללים נבדקו ב-{new Date(data.checked_on).toLocaleDateString("he-IL")}.
      </p>
    </section>
  );
}

function OverlapItem({ o }: { o: Overlap }) {
  const warn = o.severity === "warn";
  return (
    <div className={`rounded-xl border p-3 ${warn ? "border-terracotta/40 bg-wash-neg" : "border-line bg-inset"}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="text-sm font-medium text-ink">
          {o.member_name && <span className="text-label">{o.member_name}: </span>}
          {o.title}
        </div>
        <div className="text-sm text-ink">
          {nis(o.yearly_cost_ils)} בשנה
          {o.possible_saving_ils != null && o.possible_saving_ils > 0 && (
            <span className="mr-2 text-xs text-muted">(אולי {nis(o.possible_saving_ils)} פחות)</span>
          )}
        </div>
      </div>
      <p className="mt-1 text-sm text-muted">{o.body}</p>
      <div className="mt-1 text-xs text-faint">
        {o.policies
          .map((p) => `${p.category_label} · ${p.provider}${p.policy_ref ? ` ${p.policy_ref}` : ""}${p.group ? " · קבוצתי" : ""} · ${nis(p.yearly_ils)}`)
          .join(" | ")}
      </div>
      <details className="mt-2 text-sm">
        <summary className="cursor-pointer text-label hover:text-ink">מה לשאול את חברת הביטוח או הסוכן</summary>
        <ul className="mt-1 list-disc space-y-1 pr-5 text-muted">
          {o.questions.map((q) => (
            <li key={q}>{q}</li>
          ))}
        </ul>
        <div className="mt-1 text-xs text-faint">
          מקורות:{" "}
          {o.sources.map((s, i) => (
            <span key={s.key}>
              {i > 0 && " · "}
              <a href={s.url} target="_blank" rel="noreferrer" className="underline">
                {s.title}
              </a>
            </span>
          ))}
        </div>
      </details>
    </div>
  );
}

function PlansForm({
  data,
  onSaved,
  onError,
}: {
  data: InsuranceCheck;
  onSaved: () => Promise<void>;
  onError: (e: string | null) => void;
}) {
  const editable = data.members.filter((m) => m.can_edit);
  if (editable.length === 0) return null;
  return (
    <details className="mt-4 text-sm" open={data.needs_plan.length > 0}>
      <summary className="cursor-pointer text-label hover:text-ink">קופת חולים ושב״ן של כל אחד</summary>
      <div className="mt-2 space-y-2">
        {editable.map((m) => (
          <PlanRow key={m.id} name={m.display_name} memberId={m.id} plan={m.plan} data={data} onSaved={onSaved} onError={onError} />
        ))}
      </div>
    </details>
  );
}

function PlanRow({
  name,
  memberId,
  plan,
  data,
  onSaved,
  onError,
}: {
  name: string;
  memberId: number;
  plan: HealthPlan;
  data: InsuranceCheck;
  onSaved: () => Promise<void>;
  onError: (e: string | null) => void;
}) {
  const [p, setP] = useState<HealthPlan>(plan);
  const [busy, setBusy] = useState(false);
  const kupah = data.options.kupot.find((k) => k.value === p.kupah);
  const tierLabel = (t: ShabanTier) => {
    const base = data.options.tiers.find((x) => x.value === t)?.label ?? t;
    const planName = t === "basic" || t === "top" ? kupah?.tiers[t] : undefined;
    return planName ? `${base} (${planName})` : base;
  };

  async function save() {
    setBusy(true);
    try {
      await putHealthPlan(memberId, p);
      onError(null);
      await onSaved();
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line/60 p-2">
      <span className="min-w-16 text-ink">{name}</span>
      <select
        className={INPUT}
        value={p.kupah}
        onChange={(e) => setP({ ...p, kupah: e.target.value as Kupah })}
        aria-label={`קופת חולים של ${name}`}
      >
        {data.options.kupot.map((k) => (
          <option key={k.value} value={k.value}>
            {k.label}
          </option>
        ))}
      </select>
      <select
        className={INPUT}
        value={p.shaban_tier}
        onChange={(e) => setP({ ...p, shaban_tier: e.target.value as ShabanTier })}
        aria-label={`שב״ן של ${name}`}
      >
        {data.options.tiers.map((t) => (
          <option key={t.value} value={t.value}>
            {tierLabel(t.value)}
          </option>
        ))}
      </select>
      <label className="flex items-center gap-1 text-muted">
        <input
          type="checkbox"
          checked={p.mortgage_life_via_bank}
          onChange={(e) => setP({ ...p, mortgage_life_via_bank: e.target.checked })}
        />
        ביטוח חיים למשכנתא דרך הבנק
      </label>
      {p.mortgage_life_via_bank && (
        <input
          className={`${INPUT} w-28`}
          type="number"
          min={0}
          placeholder="₪ בחודש"
          value={p.mortgage_life_monthly_ils ?? ""}
          onChange={(e) =>
            setP({ ...p, mortgage_life_monthly_ils: e.target.value === "" ? null : Number(e.target.value) })
          }
          aria-label="פרמיה חודשית לביטוח חיים למשכנתא"
        />
      )}
      <button className={BTN} disabled={busy} onClick={save}>
        שמירה
      </button>
    </div>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: "pos" | "neg" }) {
  return (
    <div>
      <div className="text-xs text-faint">{label}</div>
      <div
        className={`mt-1 font-serif text-xl ${
          tone === "pos" ? "text-forest" : tone === "neg" ? "text-terracotta" : "text-ink"
        }`}
      >
        {value}
      </div>
    </div>
  );
}
