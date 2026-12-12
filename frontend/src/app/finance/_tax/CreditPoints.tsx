"use client";

import { useState } from "react";
import { putCreditYear } from "@/lib/taxApi";
import type { ClaimStatus, CreditYear, CreditYearInput, MemberTax, TaxResponse } from "@/lib/taxApi";
import { Approx, BTN, dmy, INPUT, nis, num, type Run, SourceLink } from "./ui";

const STATUS_LABELS: Record<ClaimStatus, string> = {
  unknown: "לא בדקתי",
  applied: "המעסיק החיל בתלוש",
  claimed: "הגשתי בקשת החזר",
  received: "קיבלתי",
  not_eligible: "לא מגיע לי",
};

/** Per open tax year: which credit items the member probably has, and what may be missing. */
export function CreditPoints({ m, data, run }: { m: MemberTax; data: TaxResponse; run: Run }) {
  const c = m.credits;
  const inputFor = (year: number): CreditYearInput =>
    m.credit_years.find((x) => x.year === year) ?? { claims: {} };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1 text-sm">
        <span>
          אולי חסר בשנים שנסגרו:{" "}
          <b className={c.refund_missing_ils > 0 ? "text-terracotta" : ""}>{nis(c.refund_missing_ils)}</b>
        </span>
        <span>
          השנה ({c.years[c.years.length - 1]?.year}): {nis(c.current_year_value_ils)}
          {c.current_year_unconfirmed_ils > 0 && (
            <span className="text-muted"> (מתוכם {nis(c.current_year_unconfirmed_ils)} עוד לא בדקת שבתלוש)</span>
          )}
        </span>
      </div>
      {c.hints_he.map((t) => (
        <p key={t} className="text-sm text-muted">
          {t}
        </p>
      ))}
      <div className="space-y-2">
        {[...c.years].reverse().map((y) => (
          <YearCard key={y.year} y={y} m={m} data={data} input={inputFor(y.year)} run={run} />
        ))}
      </div>
    </div>
  );
}

function YearCard({
  y,
  m,
  data,
  input,
  run,
}: {
  y: CreditYear;
  m: MemberTax;
  data: TaxResponse;
  input: CreditYearInput;
  run: Run;
}) {
  const [donations, setDonations] = useState<number | null>(input.donations_ils ?? null);
  const save = (patch: Partial<CreditYearInput>, ok: string) =>
    run(() => putCreditYear(m.member_id, y.year, { ...input, ...patch, claims: { ...input.claims, ...patch.claims } }), ok);

  return (
    <details className="rounded-[3px] border border-line" open={y.missing_value_ils > 0}>
      <summary className="flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 text-sm">
        <b>{y.year}</b>
        <span className="text-muted">
          {y.kind === "current" ? "שנה נוכחית, דרך טופס 101" : `אפשר לבקש החזר עד ${dmy(y.closes_on)}`}
        </span>
        <span>
          {y.points_total > 0 && `${y.points_total} נקודות · `}
          {nis(y.value_total_ils)}
        </span>
        {y.missing_value_ils > 0 && (
          <span className="text-terracotta">אולי חסר {nis(y.missing_value_ils)}</span>
        )}
      </summary>
      <div className="space-y-3 border-t border-line px-4 py-3">
        <div className="text-xs text-faint">
          נקודה שווה {nis(y.point_value_ils)} בשנה
          {!y.point_value_exact && <Approx />}
        </div>
        {y.items.length === 0 && (
          <p className="text-sm text-muted">לפי מה שמילאת אין כאן נקודות נוספות לשנה הזו.</p>
        )}
        {y.items.map((it) => (
          <div key={it.code} className="flex flex-col gap-1 border-b border-line pb-2 last:border-0">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
              <b>{it.title_he}</b>
              {it.points != null && <span>{it.points} נקודות</span>}
              {it.value_ils != null && <span>{nis(it.value_ils)}</span>}
              {!it.exact && it.value_ils != null && <Approx />}
              {it.needs_check && <span className="text-xs text-terracotta">לבדוק</span>}
              {it.counted && (
                <select
                  className={INPUT + " mr-auto"}
                  value={it.status}
                  onChange={(e) =>
                    save({ claims: { [it.code]: e.target.value as ClaimStatus } }, `עודכן ל-${y.year}`)
                  }
                >
                  {Object.entries(STATUS_LABELS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              )}
            </div>
            <p className="text-sm text-muted">{it.detail_he}</p>
            <SourceLink data={data} k={it.source} />
          </div>
        ))}
        <div className="flex flex-wrap items-end gap-2">
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-xs text-faint">תרומות בשנה הזו (₪)</span>
            <input
              className={INPUT}
              type="number"
              min={0}
              value={donations ?? ""}
              onChange={(e) => setDonations(num(e.target.value))}
            />
          </label>
          <button className={BTN} onClick={() => save({ donations_ils: donations }, `התרומות ל-${y.year} נשמרו`)}>
            שמור
          </button>
        </div>
        {y.docs_he.length > 0 && (
          <div>
            <div className="text-xs text-faint">מסמכים</div>
            <ul className="mt-1 list-disc pr-5 text-sm">
              {y.docs_he.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </details>
  );
}
