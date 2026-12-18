"use client";

/**
 * V46: "כסף שיושב בעו״ש" on /finance. The household enters its current
 * account balance, rough monthly outgoings and how many months to keep at
 * hand; the card shows the money above that buffer and a rough yearly figure
 * in a money-market fund after tax, beside what the account itself pays.
 * Information only, never a named fund. Self-contained so it doesn't grow
 * finance/page.tsx.
 */

import { useEffect, useState } from "react";
import { getCash, putCash, type CashView } from "@/lib/cashApi";

const SECTION = "rounded-[4px] border border-line bg-card p-5";
const H2 = "mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-faint";
const INPUT = "w-full rounded-[3px] border border-line bg-inset px-2 py-1 text-sm text-ink";
const BTN_PRIMARY =
  "rounded-[3px] bg-forest px-3 py-1.5 text-sm text-white transition-opacity hover:opacity-90 disabled:opacity-50";

const nis = (n: number) => `${Math.round(n).toLocaleString("he-IL")} ₪`;
const dmy = (s: string) => `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}`;
const str = (n: number | null | undefined) => (n == null ? "" : String(n));
const num = (v: string) => (v.trim() === "" ? null : Number(v));

export default function IdleCash({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<CashView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [bal, setBal] = useState("");
  const [spend, setSpend] = useState("");
  const [months, setMonths] = useState("");
  const [rate, setRate] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const fill = (x: CashView) => {
    setData(x);
    setBal(str(x.balance_ils));
    setSpend(str(x.monthly_spend_ils));
    setMonths(x.as_of ? str(x.buffer_months) : "");
    setRate(x.account_rate_pct ? str(x.account_rate_pct) : "");
  };

  useEffect(() => {
    let cancelled = false;
    getCash()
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
        await putCash({
          balance_ils: num(bal),
          monthly_spend_ils: num(spend),
          buffer_months: num(months),
          account_rate_pct: num(rate),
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
        <h2 className={H2}>כסף שיושב בעו״ש</h2>
        <p className="text-sm text-muted">לא הצלחתי לטעון את בדיקת העו״ש: {err}</p>
      </section>
    );
  }
  if (!data) return null;

  return (
    <section className={SECTION}>
      <h2 className={H2}>כסף שיושב בעו״ש</h2>
      {data.idle_ils == null ? (
        <p className="text-sm text-muted">
          מלאו יתרה בעו״ש והוצאות חודשיות בערך, ותראו כמה כסף יושב מעבר לכרית הביטחון ומה הוא יכול להניב.
        </p>
      ) : data.idle_ils === 0 ? (
        <p className="text-sm text-forest">אין בעו״ש כסף מעבר לכרית של {data.buffer_months} חודשי הוצאות.</p>
      ) : (
        <div className="rounded-[3px] border border-line bg-inset p-3">
          <p className="text-sm text-ink">
            בערך {nis(data.idle_ils)} יושבים בעו״ש מעבר לכרית של {data.buffer_months} חודשי הוצאות (
            {nis(data.buffer_ils ?? 0)}).
          </p>
          <ul className="mt-2 space-y-1 text-sm text-label tabular-nums">
            <li>
              <b>בקרן כספית:</b> בערך {nis(data.mmf_yearly_ils ?? 0)} בשנה אחרי מס, לפי ריבית בנק ישראל{" "}
              {data.boi_rate_pct}% ({data.rate_as_of}) פחות דמי ניהול טיפוסיים של {data.mmf_fee_pct}%.
            </li>
            <li>
              <b>בעו״ש:</b> {data.account_yearly_ils ? `בערך ${nis(data.account_yearly_ils)} בשנה אחרי מס.` : "בלי ריבית."}
            </li>
            <li>
              <b>ההפרש:</b> בערך {nis(data.gain_yearly_ils ?? 0)} בשנה.
            </li>
          </ul>
          <p className="mt-2 text-xs text-faint">
            קרן כספית משקיעה במק״מ, פיקדונות ואג״ח קצרות, והכסף חוזר תוך יום מסחר. המס הוא 25% רק על הרווח הריאלי
            וכשמוכרים, אז ההערכה כאן זהירה. גם פיקדון בבנק הוא אפשרות.
          </p>
        </div>
      )}
      {data.stale && data.as_of && (
        <p className="mt-2 text-xs text-label">היתרה מ-{dmy(data.as_of)}, כדאי לעדכן.</p>
      )}
      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <label className="text-xs text-label">
          יתרה בעו״ש היום
          <input className={INPUT} type="number" min={0} value={bal} onChange={(e) => setBal(e.target.value)} />
        </label>
        <label className="text-xs text-label">
          הוצאות בחודש, בערך
          <input className={INPUT} type="number" min={0} value={spend} onChange={(e) => setSpend(e.target.value)} />
        </label>
        <label className="text-xs text-label">
          כמה חודשים להשאיר ביד
          <input
            className={INPUT}
            type="number"
            min={0}
            max={24}
            placeholder="3"
            value={months}
            onChange={(e) => setMonths(e.target.value)}
          />
        </label>
        <label className="text-xs text-label">
          ריבית שהעו״ש משלם (%)
          <input
            className={INPUT}
            type="number"
            min={0}
            step={0.1}
            placeholder="0"
            value={rate}
            onChange={(e) => setRate(e.target.value)}
          />
        </label>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <button className={BTN_PRIMARY} disabled={busy} onClick={save}>
          שמור
        </button>
        {msg && <span className="text-xs text-label">{msg}</span>}
      </div>
      <p className="mt-3 text-xs text-faint">
        {data.disclaimer_he}{" "}
        <a href={data.source_url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">
          מקור
        </a>
      </p>
    </section>
  );
}
