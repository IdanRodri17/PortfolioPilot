"use client";

/** V55: "שווה לבדוק". Every finding about fees, idle accounts, cover and old data, the pressing ones first. */

import Link from "next/link";
import { useState } from "react";
import type { Household } from "@/lib/financeApi";
import type { ForgottenScan } from "@/lib/forgottenApi";
import type { InsuranceCheck } from "@/lib/insuranceCheckApi";
import { buildChecks, yearlySaving } from "./checksModel";
import { DotNumber } from "./DotNumber";
import { cx, DOT, extra, nis } from "./format";
import { Icon } from "./icons";
import type { Load } from "./useLoad";
import s from "./home.module.css";

const FIRST = 4;

export function Checks({
  h,
  memberName,
  scan,
  insurance,
  onInsurance,
}: {
  h: Household | null;
  memberName: Map<number, string>;
  scan: Load<ForgottenScan>;
  insurance: Load<InsuranceCheck>;
  onInsurance: () => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const ready = h !== null && (scan.data || scan.failed) && (insurance.data || insurance.failed);
  const missing = [!scan.data && scan.failed && "החסכונות", !insurance.data && insurance.failed && "הביטוחים"].filter(
    (x) => x !== false,
  );
  const checks = ready ? buildChecks(h, memberName, scan.data, insurance.data) : [];
  const more = extra(checks.length, FIRST);
  const shown = all ? checks : checks.slice(0, checks.length - more);
  const saving = yearlySaving(scan.data, insurance.data);
  const nothingYet = h !== null && h.accounts.length === 0 && h.policies.length === 0;

  return (
    <section className={cx(s.card, s.jewel, s.teal, s.checks)} aria-busy={!ready}>
      <div className={s.cardTop}>
        <Icon name="search" />
        <h2>שווה לבדוק</h2>
      </div>
      {!ready ? (
        <div className={s.waitRows}>
          <span className={s.wait} />
          <span className={s.wait} />
        </div>
      ) : (
        <>
          {missing.length > 0 && (
            <div className={s.retry}>
              <p>לא הצלחתי לבדוק את {missing.join(" ואת ")}.</p>
              <button
                type="button"
                className={cx(s.btn, s.btnSoft)}
                onClick={() => {
                  if (scan.failed) scan.reload();
                  if (insurance.failed) insurance.reload();
                }}
              >
                לנסות שוב
              </button>
            </div>
          )}
          {checks.length === 0 && missing.length === 0 && (
            <p>
              {nothingYet
                ? "כשיהיו כאן חסכונות וביטוחים, אבדוק אם יש חשבונות בלי הפקדות, דמי ניהול גבוהים או ביטוחים כפולים."
                : "לא מצאתי חשבונות בלי הפקדות, דמי ניהול גבוהים או ביטוחים כפולים בנתונים שיש כאן."}
            </p>
          )}
          <ul>
            {shown.map((c) => (
              <li key={c.key} className={s.check}>
                <button
                  type="button"
                  aria-expanded={open === c.key}
                  onClick={() => setOpen(open === c.key ? null : c.key)}
                >
                  <span className={s.checkTitle}>
                    <span>
                      {c.warn && <i className={s.checkDot} role="img" aria-label="חשוב" />}
                      {c.title}
                    </span>
                    <Icon name="down" />
                  </span>
                  <span>
                    {c.who}
                    {c.who && c.sum && DOT}
                    {c.sum && <b className={s.fig}>{c.sum}</b>}
                  </span>
                </button>
                {open === c.key && (
                  <div className={s.checkMore}>
                    <p>{c.text}</p>
                    {c.more === "insurance" ? (
                      <button type="button" onClick={onInsurance}>
                        מה לשאול את חברת הביטוח
                      </button>
                    ) : (
                      c.more && <Link href={c.more.href}>{c.more.label}</Link>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
          {more > 0 && (
            <button type="button" className={s.textBtn} aria-expanded={all} onClick={() => setAll(!all)}>
              {all ? "להציג פחות" : `עוד ${more}`}
            </button>
          )}
          {saving >= 1 && (
            <div className={s.saving}>
              <p>אפשר לחסוך בשנה, עד</p>
              <DotNumber text={nis(saving)} />
            </div>
          )}
          {checks.length > 0 && scan.data && (
            <p className={s.small}>
              הערכה לפי קובץ המסלקה האחרון. &quot;בלי הפקדות&quot; = לא נכנס כסף מעל{" "}
              {Math.round(scan.data.assumptions.inactive_after_days / 30)} חודשים. התחזיות מניחות תשואה של{" "}
              {scan.data.assumptions.projection_return_pct}% בשנה. לפני שמאחדים או עוברים קופה, כדאי לבדוק עם החברה. זה
              מידע, לא ייעוץ.
            </p>
          )}
        </>
      )}
    </section>
  );
}
