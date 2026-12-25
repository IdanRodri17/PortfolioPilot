"use client";

/** V55: two checks that are needed once in a while, folded, with their state in the title line. */

import InsuranceCheckCard from "@/components/InsuranceCheckCard";
import type { ForgottenScan } from "@/lib/forgottenApi";
import type { InsuranceCheck } from "@/lib/insuranceCheckApi";
import { count, cx, DOT, fullDate, joinNames } from "./format";
import { Icon } from "./icons";
import type { Load } from "./useLoad";
import { YearlyCheck } from "./YearlyCheck";
import s from "./home.module.css";

function Fold({
  title,
  line,
  load,
  children,
  ref,
}: {
  title: string;
  line: React.ReactNode;
  load: Load<unknown>;
  children: React.ReactNode;
  ref?: React.Ref<HTMLDetailsElement>;
}) {
  return (
    <details ref={ref} className={cx(s.card, s.fold)}>
      <summary>
        <h2>{title}</h2>
        <span className={s.foldLine}>
          {load.data ? line : load.failed ? "לא הצלחתי לטעון." : <span className={cx(s.wait, s.waitLine)} />}
        </span>
        <Icon name="down" />
      </summary>
      <div className={s.foldBody}>
        {load.data
          ? children
          : load.failed && (
              <button type="button" className={cx(s.btn, s.btnSoft)} onClick={load.reload}>
                לנסות שוב
              </button>
            )}
      </div>
    </details>
  );
}

function yearlyLine(scan: ForgottenScan): React.ReactNode {
  const due = scan.checks.filter((c) => c.due).map((c) => c.display_name);
  if (due.length > 0) return <span className={s.warn}>הגיע הזמן לבדוק: {joinNames(due)}</span>;
  const last = scan.checks.flatMap((c) => c.last_checked_on ?? []).sort().at(-1);
  return last ? `הכול נבדק, לאחרונה ב־${fullDate(last)}` : "פעם בשנה, לכל בן משפחה";
}

export function YearlyFold({ load, onSaved }: { load: Load<ForgottenScan>; onSaved: (msg: string) => void }) {
  return (
    <Fold title="בדיקה שנתית בהר הכסף" line={load.data && yearlyLine(load.data)} load={load}>
      {load.data && <YearlyCheck data={load.data} onSaved={onSaved} />}
    </Fold>
  );
}

function insuranceLine(x: InsuranceCheck): React.ReactNode {
  const missing = x.members.filter((m) => x.needs_plan.includes(m.id)).map((m) => m.display_name);
  const n = x.overlaps.length;
  const found =
    x.totals.live_policies === 0
      ? "עוד אין כאן ביטוחים"
      : n === 0
        ? "לא מצאתי חפיפה"
        : count(n, "חפיפה אפשרית אחת", "חפיפות אפשריות", true);
  return (
    <>
      {found}
      {missing.length > 0 && (
        <>
          {DOT}
          <span className={s.warn}>חסרים קופה ושב״ן של {joinNames(missing)}</span>
        </>
      )}
    </>
  );
}

export function InsuranceFold({
  load,
  ref,
}: {
  load: Load<InsuranceCheck>;
  ref: React.Ref<HTMLDetailsElement>;
}) {
  return (
    <Fold ref={ref} title="כפל ביטוחים" line={load.data && insuranceLine(load.data)} load={load}>
      {load.data && <InsuranceCheckCard data={load.data} onSaved={load.reload} />}
    </Fold>
  );
}
