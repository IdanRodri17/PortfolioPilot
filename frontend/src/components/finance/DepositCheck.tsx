"use client";

/**
 * V43: "הפקדות לפנסיה" on /finance. For each pension / study-fund account
 * imported from the clearing-house XML: the last 12 salary months (your part,
 * the employer's part), your share of the salary, and what's worth checking —
 * a month with no deposit, only your part, a month far below usual, deposits
 * that stopped, or a share under 7% that leaves a tax credit unused.
 * Information only. Self-contained (own fetch + state) so it doesn't grow
 * finance/page.tsx.
 */

import { useEffect, useState } from "react";
import { getDeposits, type DepositAccount, type DepositsView } from "@/lib/depositsApi";

const SECTION = "rounded-[4px] border border-line bg-card p-5";
const H2 = "mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-faint";

const MONTHS = [
  "ינו׳", "פבר׳", "מרץ", "אפר׳", "מאי", "יוני",
  "יולי", "אוג׳", "ספט׳", "אוק׳", "נוב׳", "דצמ׳",
];
const MONTHS_LONG = [
  "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
  "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
];
const KIND_HE: Record<string, string> = {
  pension: "קרן פנסיה",
  managers_insurance: "ביטוח מנהלים",
  hishtalmut: "קרן השתלמות",
  gemel: "קופת גמל",
};

const nis = (n: number) => `₪${Math.round(n).toLocaleString("he-IL")}`;
const monthShort = (s: string) => `${MONTHS[Number(s.slice(5, 7)) - 1]} ${s.slice(2, 4)}`;
const monthLong = (s: string) => `${MONTHS_LONG[Number(s.slice(5, 7)) - 1]} ${s.slice(0, 4)}`;

function AccountTable({ a }: { a: DepositAccount }) {
  return (
    <div className="mt-3">
      <p className="text-sm text-ink">
        {KIND_HE[a.kind] ?? a.kind} ב{a.provider}
        {a.employer ? ` · מעסיק: ${a.employer}` : ""}
        {a.employee_rate_pct != null ? ` · החלק שלך: ${a.employee_rate_pct.toFixed(1)}% מהשכר` : ""}
      </p>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-xs tabular-nums">
          <thead className="text-faint">
            <tr>
              <th className="py-1 text-start font-normal">חודש שכר</th>
              <th className="py-1 text-start font-normal">החלק שלך</th>
              <th className="py-1 text-start font-normal">המעסיק</th>
              <th className="py-1 text-start font-normal">סה״כ</th>
            </tr>
          </thead>
          <tbody>
            {a.months.map((m) => (
              <tr key={m.month} className="border-t border-line">
                <td className="py-1 text-label">{monthShort(m.month)}</td>
                <td className="py-1">{nis(m.employee_ils)}</td>
                <td className="py-1">{m.employer_ils > 0 ? nis(m.employer_ils) : "—"}</td>
                <td className="py-1">{nis(m.total_ils)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-faint">נבדק עד משכורת {monthLong(a.checked_through)}. חודש מאוחר יותר עוד לא אמור להופיע.</p>
    </div>
  );
}

export default function DepositCheck({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<DepositsView | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getDeposits()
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
  }, [reloadKey]);

  if (err) {
    return (
      <section className={SECTION}>
        <h2 className={H2}>הפקדות לפנסיה</h2>
        <p className="text-sm text-muted">לא הצלחתי לטעון את בדיקת ההפקדות: {err}</p>
      </section>
    );
  }
  if (!data) return null;

  return (
    <section className={SECTION}>
      <h2 className={H2}>הפקדות לפנסיה</h2>
      {data.accounts.length === 0 ? (
        <p className="text-sm text-muted">
          כדי לבדוק שהמעסיק מפקיד כל חודש, צריך לייבא את קובץ ה-XML מהמסלקה הפנסיונית (בייבוא קובץ למטה). קובץ
          ה-Excel לא כולל את ההפקדות לפי חודש.
        </p>
      ) : (
        <>
          {data.findings.length === 0 ? (
            <p className="text-sm text-forest">לא מצאתי חודש חסר או חריג בהפקדות.</p>
          ) : (
            <ul className="space-y-3">
              {data.findings.map((f) => (
                <li key={f.key} className="rounded-[3px] border border-line bg-inset p-3">
                  <p className="text-sm font-medium text-ink">{f.title_he}</p>
                  <p className="mt-1 text-sm text-label">{f.body_he}</p>
                  <a
                    href={f.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-1 inline-block text-xs text-label underline underline-offset-2 hover:text-ink"
                  >
                    מקור: כל זכות
                  </a>
                </li>
              ))}
            </ul>
          )}
          <details className="mt-4">
            <summary className="cursor-pointer text-sm text-label">ההפקדות לפי חודש</summary>
            {data.accounts.map((a) => (
              <AccountTable key={a.account_id} a={a} />
            ))}
          </details>
          <p className="mt-3 text-xs text-faint">
            מידע לבדיקה בלבד. חודש חסר או נמוך יכול להיות חל״ת, מילואים, שינוי בשכר או החלפת עבודה. המסלקה מראה
            הפקדות מתחילת השנה, אז כדאי לייבא קובץ חדש כל כמה חודשים.
          </p>
        </>
      )}
    </section>
  );
}
