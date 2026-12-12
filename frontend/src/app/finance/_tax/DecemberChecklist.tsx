"use client";

import { useState } from "react";
import { putCreditYear } from "@/lib/taxApi";
import type { CreditYearInput, MemberTax, TaxResponse } from "@/lib/taxApi";
import { Approx, BTN_PRIMARY, dmy, Field, INPUT, nis, num, type Run, SourceLink } from "./ui";

/** What can still go in with a tax benefit before Dec 31. */
export function DecemberChecklist({ m, data, run }: { m: MemberTax; data: TaxResponse; run: Run }) {
  const d = m.december;
  const initial = m.credit_years.find((x) => x.year === d.year) ?? { claims: {} };
  const [f, setF] = useState<CreditYearInput>(initial);
  const self = !!m.profile?.self_employed;
  const set = (k: keyof CreditYearInput) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setF({ ...f, [k]: num(e.target.value) });

  return (
    <div className="space-y-3">
      <p className="text-sm">
        עד {dmy(d.deadline)} נשארו <b>{d.days_left}</b> ימים.
        {!d.ceilings_exact && <Approx />}
      </p>
      <ul className="space-y-2">
        {d.items.map((it) => (
          <li key={it.code} className="rounded-[3px] border border-line p-3">
            <div className="flex flex-wrap items-center gap-x-3 text-sm">
              <b>{it.title_he}</b>
              {it.room_ils != null && <span>אפשר עוד {nis(it.room_ils)}</span>}
              {it.benefit_ils != null && it.benefit_ils > 0 && <span>זיכוי עד עכשיו {nis(it.benefit_ils)}</span>}
            </div>
            <p className="mt-1 text-sm text-muted">{it.detail_he}</p>
            <SourceLink data={data} k={it.source} />
          </li>
        ))}
      </ul>
      <p className="text-xs text-faint">{d.note_he}</p>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Field label={`תרומות ב-${d.year} עד עכשיו (₪)`}>
          <input className={INPUT} type="number" min={0} value={f.donations_ils ?? ""} onChange={set("donations_ils")} />
        </Field>
        <Field label="הכנסה חייבת משוערת השנה (₪, לתקרת 30%)">
          <input className={INPUT} type="number" min={0} value={f.taxable_income_ils ?? ""} onChange={set("taxable_income_ils")} />
        </Field>
        <Field label="הופקד לגמל להשקעה השנה (₪)">
          <input className={INPUT} type="number" min={0} value={f.gemel_invest_deposits_ils ?? ""} onChange={set("gemel_invest_deposits_ils")} />
        </Field>
        {self && (
          <>
            <Field label="הכנסה מהעסק השנה (₪, הערכה)">
              <input className={INPUT} type="number" min={0} value={f.business_income_ils ?? ""} onChange={set("business_income_ils")} />
            </Field>
            <Field label="הופקד לפנסיה כעצמאי/ת השנה (₪)">
              <input className={INPUT} type="number" min={0} value={f.pension_self_deposits_ils ?? ""} onChange={set("pension_self_deposits_ils")} />
            </Field>
            <Field label="הופקד להשתלמות כעצמאי/ת השנה (₪)">
              <input className={INPUT} type="number" min={0} value={f.hishtalmut_self_deposits_ils ?? ""} onChange={set("hishtalmut_self_deposits_ils")} />
            </Field>
          </>
        )}
      </div>
      <button className={BTN_PRIMARY} onClick={() => run(() => putCreditYear(m.member_id, d.year, f), "נשמר")}>
        שמור
      </button>
    </div>
  );
}
