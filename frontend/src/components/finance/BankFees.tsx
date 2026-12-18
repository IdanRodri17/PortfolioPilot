"use client";

/**
 * V48: "עמלות בנק" on /finance. The household enters what it pays its bank
 * each month (from the statement); the card holds that against the fee
 * reform: a debit card at most 7 ₪ from 1.10.2026, and one account fee of at
 * most 10 ₪ for up to 100 actions from 1.7.2027. Information only.
 * Self-contained so it doesn't grow finance/page.tsx.
 */

import { useEffect, useState } from "react";
import { getBankFees, putBankFees, type BankFeesView } from "@/lib/bankFeesApi";

const SECTION = "rounded-[4px] border border-line bg-card p-5";
const H2 = "mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-faint";
const INPUT = "w-full rounded-[3px] border border-line bg-inset px-2 py-1 text-sm text-ink";
const BTN_PRIMARY =
  "rounded-[3px] bg-forest px-3 py-1.5 text-sm text-white transition-opacity hover:opacity-90 disabled:opacity-50";

const str = (n: number | null | undefined) => (n == null ? "" : String(n));
const num = (v: string) => (v.trim() === "" ? null : Number(v));

export default function BankFees({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<BankFeesView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [bank, setBank] = useState("");
  const [acct, setAcct] = useState("");
  const [debit, setDebit] = useState("");
  const [actions, setActions] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const fill = (x: BankFeesView) => {
    setData(x);
    setBank(x.bank_name ?? "");
    setAcct(str(x.account_fee_ils));
    setDebit(str(x.debit_fee_ils));
    setActions(str(x.monthly_actions));
  };

  useEffect(() => {
    let cancelled = false;
    getBankFees()
      .then((x) => {
        if (!cancelled) {
          fill(x);
          setErr(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setErr(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      fill(
        await putBankFees({
          bank_name: bank.trim() || null,
          account_fee_ils: num(acct),
          debit_fee_ils: num(debit),
          monthly_actions: num(actions) == null ? null : Math.round(num(actions) as number),
        }),
      );
      setMsg("נשמר");
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  if (err) {
    return (
      <section className={SECTION}>
        <h2 className={H2}>עמלות בנק</h2>
        <p className="text-sm text-muted">לא הצלחתי לטעון את בדיקת העמלות: {err}</p>
      </section>
    );
  }
  if (!data) return null;
  const entered = data.account_fee_ils != null || data.debit_fee_ils != null;

  return (
    <section className={SECTION}>
      <h2 className={H2}>עמלות בנק</h2>
      {!entered ? (
        <p className="text-sm text-muted">
          רפורמת העמלות: מ-1.10.2026 כרטיס דביט עולה לכל היותר 7 ₪ בחודש, ומ-1.7.2027 עמלת העו״ש היא עמלה אחת של
          עד 10 ₪ בחודש ל-100 פעולות. מלאו מה אתם משלמים היום (מדף החשבון), ונראה אם יש מה לבדוק.
        </p>
      ) : data.no_fees ? (
        <p className="text-sm text-forest">אתם לא משלמים עמלת עו״ש או דביט, אז הרפורמה לא משנה לכם כלום.</p>
      ) : data.findings.length === 0 ? (
        <p className="text-sm text-forest">
          העמלות שמילאתם לא גבוהות מהמחיר המרבי שהרפורמה קובעת ({data.account_cap_ils} ₪ לעו״ש,{" "}
          {data.debit_cap_ils} ₪ לדביט).
        </p>
      ) : (
        <ul className="space-y-2">
          {data.findings.map((f) => (
            <li key={f.code} className="rounded-[3px] border border-line bg-inset p-3 text-sm text-label">
              {f.body_he}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <label className="text-xs text-label">
          בנק
          <input className={INPUT} value={bank} maxLength={60} onChange={(e) => setBank(e.target.value)} />
        </label>
        <label className="text-xs text-label">
          עמלת עו״ש בחודש (₪)
          <input className={INPUT} type="number" min={0} step={0.1} value={acct} onChange={(e) => setAcct(e.target.value)} />
        </label>
        <label className="text-xs text-label">
          עמלת כרטיס דביט בחודש (₪)
          <input className={INPUT} type="number" min={0} step={0.1} value={debit} onChange={(e) => setDebit(e.target.value)} />
        </label>
        <label className="text-xs text-label">
          פעולות בחודש, בערך
          <input className={INPUT} type="number" min={0} value={actions} onChange={(e) => setActions(e.target.value)} />
        </label>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <button className={BTN_PRIMARY} disabled={busy} onClick={save}>
          שמור
        </button>
        {msg && <span className="text-xs text-label">{msg}</span>}
      </div>
      <p className="mt-3 text-xs text-faint">
        המחירים ברפורמה הם מחיר מרבי, ובנק יכול לגבות פחות. עמלות כרטיס אשראי וריבית על מינוס לא משתנות.{" "}
        <a href={data.sources.boi} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">
          מקור: בנק ישראל
        </a>
      </p>
    </section>
  );
}
