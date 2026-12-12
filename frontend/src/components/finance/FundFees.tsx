"use client";

/**
 * V44: "דמי ניהול ותשואה מול קופות דומות" on /finance. For each account with a
 * fund number: your fees beside the median of funds in the same track, the
 * 5-year (or 3-year) yearly return before and after fees, and where the fund
 * ranks. Official data from Gemel-Net / Pension-Net / Bituach-Net. It never
 * names another fund: information only, not investment advice.
 * Self-contained (own fetch + state) so it doesn't grow finance/page.tsx.
 */

import { useEffect, useState } from "react";
import { getFundFees, refreshFundFees, type FundFeeCompare, type FundFeesView } from "@/lib/fundFeesApi";

const SECTION = "rounded-[4px] border border-line bg-card p-5";
const H2 = "mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-faint";
const BTN =
  "rounded-[3px] border border-line bg-inset px-3 py-1.5 text-sm text-ink transition-colors hover:border-forest disabled:opacity-50";

const KIND_HE: Record<string, string> = {
  pension: "קרן פנסיה",
  managers_insurance: "ביטוח מנהלים",
  hishtalmut: "קרן השתלמות",
  gemel: "קופת גמל",
  gemel_invest: "קופת גמל להשקעה",
};

const pct = (n: number | null | undefined) => (n == null ? "—" : `${n.toFixed(2)}%`);
const ym = (s: string | null) => (s ? `${s.slice(5, 7)}/${s.slice(0, 4)}` : "");

function Row({ c }: { c: FundFeeCompare }) {
  const title = `${KIND_HE[c.kind] ?? c.kind} ב${c.provider}`;
  if (c.status === "no_data") {
    return (
      <li className="rounded-[3px] border border-line bg-inset p-3 text-sm text-label">
        {title} (קופה {c.fund_id}): עוד אין נתונים. אפשר ללחוץ על &quot;רענון נתונים&quot;.
      </li>
    );
  }
  return (
    <li className="rounded-[3px] border border-line bg-inset p-3">
      <p className="text-sm font-medium text-ink">
        {title}
        {c.fund_name ? <span className="font-normal text-label"> · {c.fund_name}</span> : null}
      </p>
      <p className="text-xs text-faint">
        {c.group_he ?? "מסלול"} · {c.group_size} קופות · נתוני {ym(c.period)}
      </p>
      {c.status === "few_peers" ? (
        <p className="mt-2 text-sm text-label">אין מספיק קופות באותו מסלול כדי להשוות.</p>
      ) : (
        <div className="mt-2 grid grid-cols-1 gap-1 text-sm text-ink sm:grid-cols-2">
          <p>
            דמי ניהול מהצבירה: <b>{pct(c.own_fee_balance_pct)}</b>
            <span className="text-label"> (חציון {pct(c.median_fee_balance_pct)})</span>
          </p>
          <p>
            דמי ניהול מההפקדה: <b>{pct(c.own_fee_deposit_pct)}</b>
            <span className="text-label"> (חציון {pct(c.median_fee_deposit_pct)})</span>
          </p>
          {c.window_years != null && (
            <>
              <p>
                תשואה שנתית ב-{c.window_years} שנים: <b>{pct(c.own_yearly_pct)}</b>
                <span className="text-label"> (חציון {pct(c.median_yearly_pct)})</span>
              </p>
              <p>
                אחרי דמי ניהול: <b>{pct(c.own_after_fees_pct)}</b>
                <span className="text-label"> (חציון {pct(c.median_after_fees_pct)})</span>
                {c.rank != null && c.ranked != null ? (
                  <span className="text-label">
                    {" "}
                    · מקום {c.rank} מתוך {c.ranked}
                  </span>
                ) : null}
              </p>
            </>
          )}
        </div>
      )}
      {c.fee_source === "fund_average" && c.status !== "few_peers" && (
        <p className="mt-1 text-xs text-faint">
          דמי הניהול שלך לא הופיעו בקובץ, אז מוצג הממוצע של הקופה. מה שאתם משלמים בפועל יכול להיות שונה.
        </p>
      )}
      {c.flags.includes("fee_high") && (
        <p className="mt-2 text-sm text-ink">
          דמי הניהול גבוהים מהחציון
          {c.fee_gap_cost_ils ? `, ההפרש עולה בערך ₪${c.fee_gap_cost_ils.toLocaleString("he-IL")} בשנה` : ""}. אפשר
          לבקש מהקופה להוריד אותם.
        </p>
      )}
      {c.flags.includes("trails") && (
        <p className="mt-2 text-sm text-ink">התשואה אחרי דמי ניהול נמוכה מרוב הקופות באותו מסלול. שווה לבדוק.</p>
      )}
    </li>
  );
}

export default function FundFees({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<FundFeesView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getFundFees()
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

  async function refresh() {
    setBusy(true);
    setNote(null);
    try {
      const x = await refreshFundFees();
      setData(x);
      const r = x.report;
      if (r?.errors?.length) setNote("חלק מהקופות לא נמצאו במאגר הרשמי. כדאי לבדוק את מספר הקופה.");
      else if (r?.skipped === "fresh") setNote("הנתונים כבר עדכניים (מתעדכנים פעם בחודש).");
      else if (r?.skipped === "disabled") setNote("משיכת הנתונים הרשמיים כבויה בהגדרות השרת.");
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (err) {
    return (
      <section className={SECTION}>
        <h2 className={H2}>דמי ניהול ותשואה מול קופות דומות</h2>
        <p className="text-sm text-muted">לא הצלחתי לטעון את ההשוואה: {err}</p>
      </section>
    );
  }
  if (!data) return null;

  return (
    <section className={SECTION}>
      <h2 className={H2}>דמי ניהול ותשואה מול קופות דומות</h2>
      {data.accounts.length === 0 ? (
        <p className="text-sm text-muted">
          כדי להשוות, צריך מספר קופה בחשבון (מספר המסלול כפי שמופיע בגמל-נט או בפנסיה-נט). אפשר להוסיף אותו בטבלת
          החשבונות, בעמודה &quot;מס&apos; קופה&quot;.
        </p>
      ) : (
        <>
          <ul className="space-y-3">
            {data.accounts.map((c) => (
              <Row key={c.account_id} c={c} />
            ))}
          </ul>
          <div className="mt-3 flex items-center gap-3">
            <button className={BTN} disabled={busy} onClick={refresh}>
              {busy ? "מעדכן…" : "רענון נתונים"}
            </button>
            {note && <span className="text-sm text-label">{note}</span>}
          </div>
        </>
      )}
      <p className="mt-3 text-xs text-faint">
        מקור: גמל-נט, פנסיה-נט וביטוח-נט של רשות שוק ההון (data.gov.il). התשואות המפורסמות הן לפני דמי ניהול, אז
        &quot;אחרי דמי ניהול&quot; הוא הערכה. {data.disclaimer_he}
      </p>
    </section>
  );
}
