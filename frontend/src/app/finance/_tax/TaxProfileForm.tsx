"use client";

import { useState } from "react";
import { putTaxProfile } from "@/lib/taxApi";
import type { MemberTax, TaxProfile } from "@/lib/taxApi";
import { BTN, BTN_PRIMARY, Field, INPUT, num, type Run, YesNo } from "./ui";

/** The facts that give credit points over several years. */
export function TaxProfileForm({ m, run }: { m: MemberTax; run: Run }) {
  const [p, setP] = useState<TaxProfile>(m.profile ?? { children: [] });
  const setChild = (i: number, patch: Partial<TaxProfile["children"][number]>) =>
    setP({ ...p, children: p.children.map((c, k) => (k === i ? { ...c, ...patch } : c)) });

  return (
    <div className="rounded-[3px] border border-line p-4">
      <div className="mb-3 text-sm font-medium">פרופיל מס של {m.display_name}</div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="שנת סיום תואר ראשון">
          <input
            className={INPUT}
            type="number"
            value={p.degree_completion_year ?? ""}
            onChange={(e) => setP({ ...p, degree_completion_year: num(e.target.value) })}
          />
        </Field>
        <Field label="כמה שנים למדת">
          <input
            className={INPUT}
            type="number"
            min={1}
            max={10}
            value={p.degree_study_years ?? ""}
            onChange={(e) => setP({ ...p, degree_study_years: num(e.target.value) })}
          />
        </Field>
        <Field label="נקודת תואר נדחתה בשנה (סיום 2014-2022)">
          <YesNo value={p.degree_deferred} onChange={(v) => setP({ ...p, degree_deferred: v })} />
        </Field>
        <Field label="עצמאי/ת">
          <YesNo value={p.self_employed} onChange={(v) => setP({ ...p, self_employed: v })} />
        </Field>
        <Field label="תאריך שחרור מהצבא / שירות לאומי">
          <input
            className={INPUT}
            type="date"
            value={p.discharge_date ?? ""}
            onChange={(e) => setP({ ...p, discharge_date: e.target.value || null })}
          />
        </Field>
        <Field label="חודשי שירות">
          <input
            className={INPUT}
            type="number"
            min={0}
            value={p.service_months ?? ""}
            onChange={(e) => setP({ ...p, service_months: num(e.target.value) })}
          />
        </Field>
        <Field label="מין (לסף השירות המלא בלבד)">
          <select
            className={INPUT}
            value={p.sex ?? ""}
            onChange={(e) => setP({ ...p, sex: (e.target.value || null) as TaxProfile["sex"] })}
          >
            <option value="">לא צוין</option>
            <option value="m">גבר</option>
            <option value="f">אישה</option>
          </select>
        </Field>
      </div>

      <div className="mt-4">
        <div className="mb-2 text-xs text-faint">ילדים (שם לא חובה, תאריך לידה בלבד)</div>
        <div className="space-y-2">
          {p.children.map((c, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <input
                className={INPUT}
                placeholder="שם"
                value={c.name ?? ""}
                onChange={(e) => setChild(i, { name: e.target.value || null })}
              />
              <input
                className={INPUT}
                type="date"
                value={c.birth_date}
                onChange={(e) => setChild(i, { birth_date: e.target.value })}
              />
              <button
                className={BTN}
                onClick={() => setP({ ...p, children: p.children.filter((_, k) => k !== i) })}
              >
                הסרה
              </button>
            </div>
          ))}
          <button
            className={BTN}
            onClick={() => setP({ ...p, children: [...p.children, { name: null, birth_date: "" }] })}
          >
            + ילד/ה
          </button>
        </div>
      </div>

      <button
        className={BTN_PRIMARY + " mt-4"}
        onClick={() =>
          run(
            () => putTaxProfile(m.member_id, { ...p, children: p.children.filter((c) => c.birth_date) }),
            "פרופיל המס נשמר",
          )
        }
      >
        שמור פרופיל
      </button>
    </div>
  );
}
