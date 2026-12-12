"use client";

/**
 * V45: "החזרים אחרי החלפת עבודה או שני מעסיקים" on /finance. Per member, the
 * past years where a refund is worth checking:
 *   - income tax (form 135, 6 years back): why, when the year closes, and the
 *     documents the online request asks for, ticked as they come in;
 *   - National Insurance (7 years back, not automatic): with two employers or
 *     more, whether the amounts point to over-deduction, and its status.
 * Plus this year's National Insurance coordination. The year facts
 * (employers, job change) come from "מס: מה קרה בשנה". Information only, never
 * a promise of money. Self-contained so it doesn't grow finance/page.tsx.
 */

import { useCallback, useEffect, useState } from "react";
import {
  getJobRefunds,
  putJobRefund,
  type DocKey,
  type JobRefundsView,
  type MemberRefunds,
  type RefundState,
  type RefundYear,
} from "@/lib/jobRefundsApi";

const SECTION = "rounded-[4px] border border-line bg-card p-5";
const H2 = "mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-faint";
const INPUT = "w-full rounded-[3px] border border-line bg-inset px-2 py-1 text-sm text-ink";
const BTN_PRIMARY =
  "rounded-[3px] bg-forest px-3 py-1.5 text-sm text-white transition-opacity hover:opacity-90 disabled:opacity-50";
const LINK = "text-xs text-label underline underline-offset-2 hover:text-ink";

const STATUS_HE: Record<RefundState, string> = {
  not_started: "עוד לא טופל",
  filed: "הוגשה בקשה",
  received: "ההחזר התקבל",
  not_needed: "לא צריך",
};
const CLOSED: RefundState[] = ["filed", "received", "not_needed"];

const nis = (n: number) => `${Math.round(n).toLocaleString("he-IL")} ₪`;
const dmy = (s: string) => `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}`;

function YearCard({ memberId, row, onSaved }: { memberId: number; row: RefundYear; onSaved: () => void }) {
  const { year, tax, bl } = row;
  const [docs, setDocs] = useState<DocKey[]>((tax?.docs ?? []).filter((d) => d.done).map((d) => d.key));
  const [main, setMain] = useState(bl?.main_monthly_ils != null ? String(bl.main_monthly_ils) : "");
  const [total, setTotal] = useState(bl?.total_monthly_ils != null ? String(bl.total_monthly_ils) : "");
  const [status, setStatus] = useState<RefundState>(bl?.status ?? "not_started");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const num = (v: string) => (v.trim() === "" ? null : Number(v));
  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await putJobRefund(memberId, year, {
        main_monthly_ils: num(main),
        total_monthly_ils: num(total),
        bl_status: status,
        docs,
      });
      setMsg("נשמר");
      onSaved();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const toggle = (k: DocKey) => setDocs((d) => (d.includes(k) ? d.filter((x) => x !== k) : [...d, k]));
  const taxDone = tax && CLOSED.includes(tax.status);
  const blDone = bl && CLOSED.includes(bl.status);

  return (
    <div className="rounded-[3px] border border-line bg-inset p-3">
      <p className="text-sm font-medium text-ink">{year}</p>

      {tax && (
        <div className={"mt-2" + (taxDone ? " opacity-60" : "")}>
          <p className="text-sm text-ink">מס הכנסה: כדאי לבדוק החזר</p>
          <p className="mt-1 text-sm text-label">{tax.reasons_he.join(" · ")}</p>
          <p className="mt-1 text-xs text-faint">
            {STATUS_HE[tax.status]} (מעדכנים ב״מס: מה קרה בשנה״) · אפשר להגיש עד {dmy(tax.closes_on)}
          </p>
          <p className="mt-2 text-xs text-label">מה צריך לבקשה המקוונת (טופס 135):</p>
          <ul className="mt-1 space-y-1">
            {tax.docs.map((d) => (
              <li key={d.key}>
                <label className="flex items-center gap-2 text-sm text-ink">
                  <input type="checkbox" checked={docs.includes(d.key)} onChange={() => toggle(d.key)} />
                  {d.label_he}
                </label>
              </li>
            ))}
          </ul>
          <a href={tax.source_url} target="_blank" rel="noopener noreferrer" className={LINK + " mt-1 inline-block"}>
            הבקשה באתר רשות המסים
          </a>
        </div>
      )}

      {bl && (
        <div className={"mt-3 border-t border-line pt-3" + (blDone ? " opacity-60" : "")}>
          <p className="text-sm text-ink">
            ביטוח לאומי:{" "}
            {bl.verdict === "likely" ? "כנראה נוכה יותר מדי" : bl.verdict === "unlikely" ? "כנראה אין החזר" : "כדאי לבדוק"}
          </p>
          <p className="mt-1 text-sm text-label">{bl.body_he}</p>
          {bl.verdict !== "unlikely" && <p className="mt-1 text-sm text-label">{bl.how_he}</p>}
          <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
            <label className="text-xs text-label">
              שכר חודשי ברוטו אצל המעסיק העיקרי
              <input className={INPUT} type="number" min={0} value={main} onChange={(e) => setMain(e.target.value)} />
            </label>
            <label className="text-xs text-label">
              שכר חודשי ברוטו מכל המעסיקים יחד
              <input className={INPUT} type="number" min={0} value={total} onChange={(e) => setTotal(e.target.value)} />
            </label>
            <label className="text-xs text-label">
              ההחזר מביטוח לאומי
              <select className={INPUT} value={status} onChange={(e) => setStatus(e.target.value as RefundState)}>
                {Object.entries(STATUS_HE).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="mt-1 text-xs text-faint">
            אפשר להגיש עד {dmy(bl.closes_on)}
            {bl.limits ? ` · גבולות ${year}: ${nis(bl.limits[0])} ו-${nis(bl.limits[1])} בחודש` : ""}
          </p>
          <a href={bl.source_url} target="_blank" rel="noopener noreferrer" className={LINK + " mt-1 inline-block"}>
            מקור: כל זכות
          </a>
        </div>
      )}

      <div className="mt-3 flex items-center gap-3">
        <button className={BTN_PRIMARY} disabled={busy} onClick={save}>
          שמור
        </button>
        {msg && <span className="text-xs text-label">{msg}</span>}
      </div>
    </div>
  );
}

function MemberBlock({ m, onSaved }: { m: MemberRefunds; onSaved: () => void }) {
  if (m.years.length === 0 && !m.current) return null;
  return (
    <div className="mt-4">
      <p className="text-sm font-medium text-ink">{m.display_name}</p>
      {m.current && (
        <div className="mt-2 rounded-[3px] border border-line p-3">
          <p className="text-sm text-ink">השנה: תיאום בביטוח לאומי</p>
          <p className="mt-1 text-sm text-label">{m.current.body_he}</p>
          <p className="mt-1 text-sm text-label">{m.current.how_he}</p>
          <a href={m.current.source_url} target="_blank" rel="noopener noreferrer" className={LINK + " mt-1 inline-block"}>
            מקור: כל זכות
          </a>
        </div>
      )}
      <div className="mt-2 space-y-3">
        {m.years.map((r) => (
          <YearCard key={`${m.member_id}-${r.year}`} memberId={m.member_id} row={r} onSaved={onSaved} />
        ))}
      </div>
    </div>
  );
}

export default function JobRefunds({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<JobRefundsView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    let cancelled = false;
    getJobRefunds()
      .then((x) => {
        if (!cancelled) {
          setData(x);
          setErr(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setErr(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey, tick]);

  if (err) {
    return (
      <section className={SECTION}>
        <h2 className={H2}>החזרים אחרי החלפת עבודה או שני מעסיקים</h2>
        <p className="text-sm text-muted">לא הצלחתי לטעון את בדיקת ההחזרים: {err}</p>
      </section>
    );
  }
  if (!data) return null;
  const any = data.members.some((m) => m.years.length > 0 || m.current);

  return (
    <section className={SECTION}>
      <h2 className={H2}>החזרים אחרי החלפת עבודה או שני מעסיקים</h2>
      {!any ? (
        <p className="text-sm text-muted">
          לא מצאתי שנה שכדאי לבדוק בה החזר. מספיק למלא ב״מס: מה קרה בשנה״ כמה מעסיקים היו במקביל, אם החלפת עבודה
          ואם היו חודשים בלי עבודה, ואז השנים שכדאי לבדוק יופיעו כאן.
        </p>
      ) : (
        data.members.map((m) => <MemberBlock key={m.member_id} m={m} onSaved={reload} />)
      )}
      <p className="mt-3 text-xs text-faint">
        מידע לבדיקה בלבד, לא הבטחה להחזר. מס הכנסה וביטוח לאומי הם שני החזרים נפרדים: בקשה אחת לא מגישה את השנייה.
      </p>
    </section>
  );
}
