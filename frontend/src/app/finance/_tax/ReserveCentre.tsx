"use client";

import { useState } from "react";
import { deleteReserveYear, putReserveYear } from "@/lib/taxApi";
import type { Grant, MemberTax, ReserveResult, ReserveYearInput, Role, TaxResponse, Tier } from "@/lib/taxApi";
import { Approx, BTN, BTN_PRIMARY, Field, INPUT, nis, num, type Run, SourceLink, YesNo } from "./ui";

const TIERS: [Tier, string][] = [
  ["a_plus", "א'+"],
  ["a", "א'"],
  ["b", "ב'"],
  ["c", "ג'"],
  ["d", "ד'"],
  ["e", "ה'"],
];
const ROLES: [Role, string][] = [
  ["none", "בלי תפקיד פיקודי"],
  ["mm", "מ\"מ"],
  ["samap", "סמ\"פ"],
  ["mp", "מ\"פ"],
  ["samgad", "סמג\"ד"],
  ["magad", "מג\"ד"],
];
const HOW_TONE: Record<Grant["how"], string> = {
  auto: "text-forest",
  form: "text-terracotta",
  unknown: "text-muted",
  not_open: "text-muted",
};

/** Reserve days per year -> which grants are probably owed, and how each is paid. */
export function ReserveCentre({ m, data, run }: { m: MemberTax; data: TaxResponse; run: Run }) {
  const thisYear = Number(data.today.slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const saved = m.reserve_years.find((r) => r.year === year);

  return (
    <div className="space-y-4">
      {m.reserve.length === 0 && (
        <p className="text-sm text-muted">עוד לא הוזנו ימי מילואים. אפשר להתחיל מהשנה הנוכחית.</p>
      )}
      {m.reserve.map((r) => (
        <ReserveYearResult key={r.year} r={r} data={data} />
      ))}

      <div className="rounded-[3px] border border-line p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
          <b>ימי מילואים של {m.display_name} בשנת</b>
          <select className={INPUT} value={year} onChange={(e) => setYear(Number(e.target.value))}>
            {[0, 1, 2, 3].map((k) => (
              <option key={k} value={thisYear - k}>
                {thisYear - k}
              </option>
            ))}
          </select>
        </div>
        <ReserveForm key={`${m.member_id}-${year}`} m={m} year={year} initial={saved} run={run} />
      </div>
    </div>
  );
}

function ReserveYearResult({ r, data }: { r: ReserveResult; data: TaxResponse }) {
  return (
    <div className="rounded-[3px] border border-line p-4">
      <div className="mb-2 flex flex-wrap items-baseline gap-x-4 text-sm">
        <b>{r.year}</b>
        <span>{r.days} ימים</span>
        {r.tier_label_he && <span className="text-muted">דרג {r.tier_label_he}</span>}
        {r.rules_known && (r.total_known_ils ?? 0) > 0 && (
          <span>כנראה מגיע: {nis(r.total_known_ils)} (בלי מה שתלוי בפרטים חסרים)</span>
        )}
      </div>
      {r.tax_points && (
        <p className="mb-2 text-sm">
          {r.tax_points.computed ? (
            <>
              נקודות זיכוי בשנת {r.tax_points.tax_year}: <b>{r.tax_points.points}</b> ({nis(r.tax_points.value_ils)})
              {!r.tax_points.exact && <Approx />}. מגיעות רק על שירות כלוחם, עם אישור צה&quot;ל לטופס 101.
            </>
          ) : (
            <>על שירות לפני 2025 לא חישבנו נקודות זיכוי. כדאי לבדוק מול רשות המסים.</>
          )}
        </p>
      )}
      {r.next_thresholds.map((t) => (
        <p key={t.days} className="text-sm text-forest">
          עוד {t.missing} ימים ({t.days}) פותחים: {t.label_he}
        </p>
      ))}
      {!r.rules_known ? (
        <p className="text-sm text-muted">
          כללי המענקים לשנה הזו לא באפליקציה (יש רק ל-{data.rules.reserve_rules_years.join(", ")}).
        </p>
      ) : (
        <ul className="mt-2 space-y-2">
          {r.grants.map((g) => (
            <li key={g.code} className="border-b border-line pb-2 text-sm last:border-0">
              <div className="flex flex-wrap items-center gap-x-3">
                <b>{g.title_he}</b>
                <span>
                  {g.eligible === true ? "כנראה מגיע" : g.eligible === false ? "לא עומד בתנאים" : "חסר פרט כדי לדעת"}
                </span>
                {g.amount_ils != null && <span>{nis(g.amount_ils)}</span>}
                <span className={HOW_TONE[g.how]}>{g.how_he}</span>
              </div>
              <p className="text-muted">{g.condition_he}</p>
              {g.note_he && <p className="text-muted">{g.note_he}</p>}
              <SourceLink data={data} k={g.source} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ReserveForm({
  m,
  year,
  initial,
  run,
}: {
  m: MemberTax;
  year: number;
  initial?: ReserveYearInput;
  run: Run;
}) {
  const [f, setF] = useState<ReserveYearInput>(initial ?? { days_total: 0, command_role: "none" });
  const n = (k: keyof ReserveYearInput) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setF({ ...f, [k]: num(e.target.value) });

  return (
    <>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="סה&quot;כ ימים (כל סוגי הצו)">
          <input
            className={INPUT}
            type="number"
            min={0}
            value={f.days_total}
            onChange={(e) => setF({ ...f, days_total: Number(e.target.value || 0) })}
          />
        </Field>
        <Field label="מתוכם בצו 8">
          <input className={INPUT} type="number" min={0} value={f.days_order8 ?? ""} onChange={n("days_order8")} />
        </Field>
        <Field label="מתוכם ביולי-אוגוסט">
          <input className={INPUT} type="number" min={0} value={f.days_jul_aug ?? ""} onChange={n("days_jul_aug")} />
        </Field>
        <Field label="שירות כלוחם">
          <YesNo value={f.combat} onChange={(v) => setF({ ...f, combat: v })} />
        </Field>
        <Field label="דרג פעילות היחידה">
          <select
            className={INPUT}
            value={f.unit_tier ?? ""}
            onChange={(e) => setF({ ...f, unit_tier: (e.target.value || null) as Tier | null })}
          >
            <option value="">לא ידוע</option>
            {TIERS.map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </Field>
        <Field label="תפקיד פיקודי">
          <select
            className={INPUT}
            value={f.command_role}
            onChange={(e) => setF({ ...f, command_role: e.target.value as Role })}
          >
            {ROLES.map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </Field>
        <Field label="תעודת משרת מילואים פעיל">
          <YesNo value={f.active_certificate} onChange={(v) => setF({ ...f, active_certificate: v })} />
        </Field>
        <Field label="סטודנט/ית">
          <YesNo value={f.student} onChange={(v) => setF({ ...f, student: v })} />
        </Field>
        {f.student && (
          <Field label="שכר לימוד שנתי (₪)">
            <input className={INPUT} type="number" min={0} value={f.tuition_ils ?? ""} onChange={n("tuition_ils")} />
          </Field>
        )}
        <Field label="בן/בת הזוג לא עבד/ה בזמן השירות">
          <YesNo value={f.spouse_not_working} onChange={(v) => setF({ ...f, spouse_not_working: v })} />
        </Field>
      </div>
      <p className="mt-2 text-xs text-faint">הילדים נלקחים מפרופיל המס. ימי לוחם נכנסים גם לחישוב נקודות הזיכוי של השנה הבאה.</p>
      <div className="mt-3 flex gap-2">
        <button
          className={BTN_PRIMARY}
          onClick={() => run(() => putReserveYear(m.member_id, year, f), `ימי המילואים ל-${year} נשמרו`)}
        >
          שמור
        </button>
        {initial && (
          <button className={BTN} onClick={() => run(() => deleteReserveYear(m.member_id, year), "נמחק")}>
            מחיקת השנה
          </button>
        )}
      </div>
    </>
  );
}
