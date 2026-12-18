"use client";

/**
 * Child savings ("חיסכון לכל ילד") on /finance: one card per child with the
 * forecast at 18 and 21 (with and without the parent top-up), the choices at
 * 18, alerts and grant dates. A linked fund number adds a comparison with the
 * other child-savings funds at the same risk level. Its own component so
 * finance/page.tsx only grows by one line.
 */

import { useEffect, useState } from "react";
import {
  addChild,
  deleteChild,
  getChildren,
  refreshChildFunds,
  searchChildFunds,
  updateChild,
  type Child,
  type ChildFundHit,
  type ChildInput,
  type ChildrenResponse,
  type FundCompare,
  type HeldAt,
  type RiskTrack,
} from "@/lib/childSavingsApi";

type Run = (fn: () => Promise<unknown>, ok?: string) => Promise<void>;

const SECTION = "rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60";
const H2 = "font-serif text-base font-semibold text-ink";
const BTN =
  "rounded-xl border border-line bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest disabled:opacity-50";
const BTN_PRIMARY =
  "rounded-xl bg-forest min-h-10 px-4 py-2 text-sm font-medium text-on-accent transition-opacity hover:opacity-90 disabled:opacity-50";
const INPUT = "rounded-xl border border-line bg-inset min-h-10 px-3 py-2 text-base sm:text-sm text-ink";

const nis = (n: number | null | undefined) =>
  n == null ? "—" : `₪${Math.round(n).toLocaleString("he-IL")}`;
const mmyyyy = (s: string | null | undefined) => {
  if (!s) return "—";
  const [y, m] = s.split("-");
  return `${m}/${y}`;
};

const TRACKS: { value: RiskTrack; label: string }[] = [
  { value: "low", label: "סיכון נמוך" },
  { value: "medium", label: "סיכון בינוני" },
  { value: "high", label: "סיכון גבוה" },
  { value: "unknown", label: "לא יודעים" },
];

export default function ChildSavingsCard({ reloadKey, run }: { reloadKey: unknown; run: Run }) {
  const [data, setData] = useState<ChildrenResponse | null>(null);
  const [editing, setEditing] = useState<Child | "new" | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let cancelled = false;
    getChildren()
      .then((x) => {
        if (!cancelled) setData(x);
      })
      .catch(() => {
        if (!cancelled) setData(null);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey, tick]);
  const reload = () => setTick((t) => t + 1);
  if (data === null) return null;
  const { children, rules } = data;

  // V41: no children yet: one quiet line instead of a whole card.
  if (children.length === 0 && editing === null) {
    return (
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1 text-sm text-muted">
        <span>חיסכון לכל ילד: עוד לא הוספתם ילדים.</span>
        <button className="text-forest underline-offset-2 hover:underline" onClick={() => setEditing("new")}>
          הוספת ילד
        </button>
      </p>
    );
  }

  return (
    <section className={SECTION}>
      <div className="mb-3 flex items-center justify-between">
        <h2 className={H2}>חיסכון לכל ילד</h2>
        {editing === null && (
          <button className={BTN} onClick={() => setEditing("new")}>
            הוספת ילד
          </button>
        )}
      </div>

      <div className="space-y-4">
        {children.map((c) =>
          editing !== "new" && editing?.id === c.id ? (
            <ChildForm
              key={c.id}
              initial={c}
              onCancel={() => setEditing(null)}
              onSave={(body) =>
                run(() => updateChild(c.id, body), "הפרטים עודכנו").then(() => {
                  setEditing(null);
                  reload();
                })
              }
            />
          ) : (
            <ChildRow
              key={c.id}
              c={c}
              onEdit={() => setEditing(c)}
              onDelete={() => run(() => deleteChild(c.id), "הילד הוסר").then(reload)}
              onRefreshFunds={() => run(() => refreshChildFunds(), "נתוני הקופות עודכנו").then(reload)}
            />
          ),
        )}
        {editing === "new" && (
          <ChildForm
            onCancel={() => setEditing(null)}
            onSave={(body) =>
              run(() => addChild(body), "נשמר").then(() => {
                setEditing(null);
                reload();
              })
            }
          />
        )}
      </div>

      <p className="mt-4 text-xs text-faint">
        התחזיות הן הערכה: תשואה שנתית משוערת לפי המסלול (בנק {rules.assumed_return_pct.bank}%, נמוך{" "}
        {rules.assumed_return_pct.low}%, בינוני {rules.assumed_return_pct.medium}%, גבוה{" "}
        {rules.assumed_return_pct.high}%), לפני אינפלציה ולפני מס רווחי הון, וסכומי {rules.as_of.slice(0, 4)} בלי
        שינוי. הכללים לפי{" "}
        <a className="underline" href={rules.sources[0]} target="_blank" rel="noreferrer">
          ביטוח לאומי
        </a>
        .
      </p>
    </section>
  );
}

function ChildRow({
  c,
  onEdit,
  onDelete,
  onRefreshFunds,
}: {
  c: Child;
  onEdit: () => void;
  onDelete: () => void;
  onRefreshFunds: () => void;
}) {
  const f = c.forecast;
  const active = c.parent_topup ? "with_topup" : "without_topup";
  const where = c.held_at === "bank" ? "בבנק" : "בקופת גמל";
  const nextGrant = c.milestones.find((m) => !m.past && m.ils);
  return (
    <div className="rounded-xl border border-line p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="font-medium text-ink">
          {c.name}
          <span className="mr-2 text-sm font-normal text-muted">
            {c.age_years == null ? `לידה צפויה ${mmyyyy(c.birth_date)}` : `בן/בת ${c.age_years}`}
          </span>
        </div>
        <div className="text-sm text-muted">
          {where}
          {c.provider ? ` (${c.provider})` : ""}
          {c.held_at === "gemel" ? ` · ${c.track_label_he}` : ""} · תוספת הורים{" "}
          {c.parent_topup ? <span className="text-forest">מופעלת</span> : <span className="text-terracotta">כבויה</span>}
        </div>
      </div>

      <p className="mt-1 text-sm text-muted">
        {f.balance_now_ils != null
          ? `יתרה ${nis(f.balance_now_ils)} נכון ל-${mmyyyy(c.balance_date)}`
          : `יתרה משוערת היום ${nis(f.estimated_balance_now_ils)} (לפי ההפקדות בלבד)`}
      </p>

      {(f.at_18[active] != null || f.at_21[active] != null) && (
        <div className="mt-2 overflow-x-auto">
          <table className="text-sm">
            <thead>
              <tr className="text-xs text-faint">
                <th className="pl-6 text-right font-normal"></th>
                <th className="pl-6 text-right font-normal">בגיל 18 ({mmyyyy(c.age_18_date)})</th>
                <th className="text-right font-normal">בגיל 21 ({mmyyyy(c.age_21_date)})</th>
              </tr>
            </thead>
            <tbody>
              <tr className={c.parent_topup ? "text-ink" : "text-muted"}>
                <td className="pl-6">עם תוספת הורים</td>
                <td className="pl-6">{nis(f.at_18.with_topup)}</td>
                <td>{nis(f.at_21.with_topup)}</td>
              </tr>
              <tr className={c.parent_topup ? "text-muted" : "text-ink"}>
                <td className="pl-6">בלי תוספת</td>
                <td className="pl-6">{nis(f.at_18.without_topup)}</td>
                <td>{nis(f.at_21.without_topup)}</td>
              </tr>
            </tbody>
          </table>
          <p className="mt-1 text-xs text-faint">
            הערכה בלבד, לפי תשואה של {f.yearly_return_pct}% בשנה. גיל 21 בהנחה שלא משכו כלום, כולל המענק.
          </p>
        </div>
      )}

      {c.alerts.length > 0 && (
        <ul className="mt-2 space-y-1 text-sm">
          {c.alerts.map((a) => (
            <li key={a.key} className={a.level === "warn" ? "text-terracotta" : "text-muted"}>
              <span className="font-medium">{a.title_he}.</span> {a.body_he}
            </li>
          ))}
        </ul>
      )}

      {c.choices_at_18.length > 0 && (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer text-label">מה אפשר לעשות בגיל 18</summary>
          <ul className="mt-1 space-y-1 text-muted">
            {c.choices_at_18.map((ch) => (
              <li key={ch.key}>
                <span className="font-medium text-ink">{ch.title_he}</span>
                {ch.estimate_ils != null ? ` (בערך ${nis(ch.estimate_ils)})` : ""}: {ch.body_he}
              </li>
            ))}
          </ul>
        </details>
      )}

      {c.fund_compare && <FundCompareBlock fc={c.fund_compare} onRefresh={onRefreshFunds} />}

      {nextGrant && (
        <p className="mt-2 text-xs text-faint">
          המענק הבא: {nextGrant.label_he}, {nis(nextGrant.ils)} ב-{mmyyyy(nextGrant.date)}.
        </p>
      )}

      <div className="mt-2 flex gap-2">
        <button className={BTN} onClick={onEdit}>
          עריכה
        </button>
        <button
          className="text-xs text-faint hover:text-terracotta"
          onClick={() => {
            if (window.confirm("להסיר את הילד מהמעקב?")) onDelete();
          }}
        >
          מחק
        </button>
      </div>
    </div>
  );
}

const pct = (n: number | null | undefined) => (n == null ? "—" : `${n.toFixed(1)}%`);
const EVERY_HE: Record<number, string> = { 6: "כל חצי שנה", 12: "פעם בשנה", 24: "כל שנתיים" };

function FundCompareBlock({ fc, onRefresh }: { fc: FundCompare; onRefresh: () => void }) {
  const tone =
    fc.status === "switch" ? "text-terracotta" : fc.status === "ok" ? "text-forest" : "text-muted";
  const w = fc.window_months;
  return (
    <div className="mt-3 rounded-[3px] border border-line bg-inset/40 p-3 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-xs text-faint">
          השוואת תשואות · קופה {fc.fund_id}
          {fc.fund_name ? ` · ${fc.fund_name}` : ""}
        </span>
        <button className="text-xs text-faint underline hover:text-ink" onClick={onRefresh}>
          רענון נתוני הקופות
        </button>
      </div>
      <p className={`mt-1 ${tone}`}>{fc.summary_he}</p>
      {fc.own && w && (
        <p className="mt-1 text-xs text-muted">
          הקופה: 12 חודשים {pct(fc.own.y12_pct)}, 3 שנים {pct(fc.own.y36_pct)} בשנה, 5 שנים{" "}
          {pct(fc.own.y60_pct)} בשנה. נתונים עד {mmyyyy(fc.as_of)}.
        </p>
      )}
      {fc.alternatives.length > 0 && fc.status !== "ok" && (
        <ul className="mt-1 space-y-0.5 text-xs text-muted">
          {fc.alternatives.map((a) => (
            <li key={a.fund_id}>
              {a.fund_name ?? "קופה"} (קופה {a.fund_id}): {pct(a.yearly_pct)} בשנה, {a.gap_pts.toFixed(1)} נקודות יותר
            </li>
          ))}
        </ul>
      )}
      <p className="mt-1 text-xs text-faint">
        בדיקה {EVERY_HE[fc.every_months] ?? `כל ${fc.every_months} חודשים`}, הבאה ב-{mmyyyy(fc.next_check)}.
        התשואות מגמל-נט, לפני דמי ניהול (ביטוח לאומי משלם אותם עד 21). תשואות עבר לא מבטיחות תשואות בעתיד.
        {fc.status === "switch" && " מעבר קופה בלי עלות: פונים לקופה החדשה והיא מטפלת בהעברה."}
      </p>
    </div>
  );
}

function FundPicker({
  fundId,
  setFundId,
  onPick,
}: {
  fundId: string;
  setFundId: (v: string) => void;
  onPick: (hit: ChildFundHit) => void;
}) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<ChildFundHit[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const search = () => {
    setBusy(true);
    setErr(null);
    searchChildFunds(q.trim())
      .then((x) => setHits(x.funds))
      .catch((e: Error) => setErr(e.message))
      .finally(() => setBusy(false));
  };
  return (
    <div className="space-y-2 sm:col-span-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="מספר קופה (לא חובה, מהדוח השנתי)">
          <input
            className={INPUT}
            inputMode="numeric"
            value={fundId}
            onChange={(e) => setFundId(e.target.value.replace(/\D/g, ""))}
          />
        </Field>
        <Field label="או חיפוש לפי שם החברה">
          <div className="flex gap-2">
            <input
              className={`${INPUT} flex-1`}
              value={q}
              placeholder="למשל הפניקס"
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && q.trim().length >= 2) search();
              }}
            />
            <button className={BTN} disabled={busy || q.trim().length < 2} onClick={search}>
              חיפוש
            </button>
          </div>
        </Field>
      </div>
      {err && <p className="text-xs text-terracotta">החיפוש לא הצליח: {err}</p>}
      {hits && hits.length === 0 && <p className="text-xs text-muted">לא נמצאו קופות של חיסכון לכל ילד בשם הזה.</p>}
      {hits && hits.length > 0 && (
        <ul className="max-h-40 space-y-1 overflow-y-auto text-xs">
          {hits.map((h) => (
            <li key={h.fund_id}>
              <button
                className="text-right text-muted hover:text-ink"
                onClick={() => {
                  onPick(h);
                  setHits(null);
                }}
              >
                {h.fund_id} · {h.fund_name} · {h.risk_label_he}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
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

function ChildForm({
  initial,
  onSave,
  onCancel,
}: {
  initial?: Child;
  onSave: (c: ChildInput) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [birth, setBirth] = useState(initial?.birth_date ?? "");
  const [gender, setGender] = useState<"" | "boy" | "girl">(initial?.gender ?? "");
  const [heldAt, setHeldAt] = useState<HeldAt>(initial?.held_at ?? "gemel");
  const [provider, setProvider] = useState(initial?.provider ?? "");
  const [track, setTrack] = useState<RiskTrack>(initial?.risk_track ?? "unknown");
  const [topup, setTopup] = useState(initial?.parent_topup ?? false);
  const [balance, setBalance] = useState(initial?.balance_ils != null ? String(initial.balance_ils) : "");
  const [balanceDate, setBalanceDate] = useState(initial?.balance_date ?? "");
  const [fundId, setFundId] = useState(initial?.fund_id ?? "");
  const [every, setEvery] = useState<6 | 12 | 24>(initial?.compare_every_months ?? 12);
  const valid =
    name.trim() !== "" &&
    birth !== "" &&
    (balance === "" || balanceDate !== "") &&
    (fundId === "" || /^\d{3,8}$/.test(fundId));
  return (
    <div className="space-y-3 rounded-xl border border-line bg-inset/40 p-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="שם או כינוי">
          <input className={INPUT} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="תאריך לידה (אפשר גם צפוי)">
          <input className={INPUT} type="date" value={birth} onChange={(e) => setBirth(e.target.value)} />
        </Field>
        <Field label="בן או בת (לגיל המענק בבר/בת מצווה)">
          <select className={INPUT} value={gender} onChange={(e) => setGender(e.target.value as "" | "boy" | "girl")}>
            <option value="">לא צוין</option>
            <option value="boy">בן</option>
            <option value="girl">בת</option>
          </select>
        </Field>
        <Field label="איפה החיסכון">
          <select className={INPUT} value={heldAt} onChange={(e) => setHeldAt(e.target.value as HeldAt)}>
            <option value="gemel">קופת גמל</option>
            <option value="bank">בנק</option>
          </select>
        </Field>
        <Field label="שם הקופה או הבנק (לא חובה)">
          <input className={INPUT} value={provider} onChange={(e) => setProvider(e.target.value)} />
        </Field>
        {heldAt === "gemel" && (
          <Field label="רמת הסיכון במסלול">
            <select className={INPUT} value={track} onChange={(e) => setTrack(e.target.value as RiskTrack)}>
              {TRACKS.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
          </Field>
        )}
        {heldAt === "gemel" && (
          <FundPicker
            fundId={fundId}
            setFundId={setFundId}
            onPick={(h) => {
              setFundId(h.fund_id);
              if (!provider.trim() && h.fund_name) setProvider(h.fund_name.slice(0, 60));
              if (h.risk === "low" || h.risk === "medium" || h.risk === "high") setTrack(h.risk);
            }}
          />
        )}
        {heldAt === "gemel" && fundId !== "" && (
          <Field label="השוואה לקופות אחרות">
            <select
              className={INPUT}
              value={every}
              onChange={(e) => setEvery(Number(e.target.value) as 6 | 12 | 24)}
            >
              <option value={6}>כל חצי שנה</option>
              <option value={12}>פעם בשנה</option>
              <option value={24}>כל שנתיים</option>
            </select>
          </Field>
        )}
        <Field label="יתרה ידועה (₪, לא חובה)">
          <input className={INPUT} type="number" min={0} value={balance} onChange={(e) => setBalance(e.target.value)} />
        </Field>
        <Field label="נכון לתאריך">
          <input className={INPUT} type="date" value={balanceDate} onChange={(e) => setBalanceDate(e.target.value)} />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm text-muted">
        <input type="checkbox" checked={topup} onChange={(e) => setTopup(e.target.checked)} />
        תוספת הורים מקצבת הילדים מופעלת
      </label>
      <p className="text-xs text-faint">
        את היתרה, המסלול ומספר הקופה אפשר למצוא בדוח השנתי מהקופה או הבנק. מספר הקופה הוא מספר ציבורי של
        המסלול, לא מספר חשבון. לא שומרים מספרי זהות או חשבון.
      </p>
      <div className="flex gap-2">
        <button
          className={BTN_PRIMARY}
          disabled={!valid}
          onClick={() =>
            onSave({
              name: name.trim(),
              birth_date: birth,
              gender: gender || null,
              held_at: heldAt,
              provider: provider.trim() || null,
              risk_track: heldAt === "bank" ? "unknown" : track,
              parent_topup: topup,
              balance_ils: balance === "" ? null : Number(balance),
              balance_date: balance === "" ? null : balanceDate,
              expected_return_pct: initial?.expected_return_pct ?? null,
              fund_id: heldAt === "gemel" && fundId !== "" ? fundId : null,
              compare_every_months: every,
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
