"use client";

/**
 * V55 (goals: V39): one savings goal at a time. How far it is, when it is
 * reached, and a slider for "what if we put in more", which changes nothing
 * until it is saved.
 */

import { useState } from "react";
import { addGoal, deleteGoal, updateGoal } from "@/lib/financeApi";
import type { Goal, GoalInput, NetWorthResponse } from "@/lib/financeApi";
import { addMonths, cx, DOT, explain, monthName, monthOf, nis } from "./format";
import { GoalChart } from "./GoalChart";
import { GoalForm } from "./GoalForm";
import { inMonths, onTime, pathTo, sliderScale } from "./goalMath";
import { Icon } from "./icons";
import type { Say } from "./Toast";
import type { Load } from "./useLoad";
import s from "./home.module.css";

const toInput = (g: Goal): GoalInput => ({
  name: g.name,
  target_ils: g.target_ils,
  target_date: g.target_date ?? null,
  counts: g.counts,
  monthly_deposit_ils: g.monthly_deposit_ils ?? null,
  deposit_day: g.deposit_day ?? null,
  expected_return_pct: g.expected_return_pct ?? 4,
});

export function GoalCard({
  load,
  money,
  today,
  say,
  onSaved,
}: {
  load: Load<Goal[]>;
  money: NetWorthResponse | null;
  today: string | null;
  say: Say;
  onSaved: () => void;
}) {
  const [picked, setPicked] = useState<number | null>(null);
  const [form, setForm] = useState<"new" | "edit" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const goals = load.data;
  const goal = goals?.find((g) => g.id === picked) ?? goals?.[0];

  async function run(fn: () => Promise<unknown>, done: string) {
    setBusy(true);
    try {
      await fn();
      setError(null);
      setForm(null);
      say(done);
      onSaved();
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={cx(s.card, s.jewel, s.plum, s.goal)} aria-busy={!goals && !load.failed}>
      <div className={s.cardTop}>
        <Icon name="invest" />
        <h2>{goal && form !== "new" ? goal.name : "יעדי חיסכון"}</h2>
        {goal && form === null && (
          <p className={s.cardEnd}>
            <span className={s.fig}>{nis(goal.progress.current_ils)}</span> מתוך{" "}
            <span className={s.fig}>{nis(goal.target_ils)}</span>
          </p>
        )}
      </div>
      {error && <p className={s.warn}>{error}</p>}
      {form !== null ? (
        <div className={s.sheet}>
          <GoalForm
            key={form === "edit" ? goal?.id : "new"}
            initial={form === "edit" ? goal : undefined}
            busy={busy}
            onCancel={() => {
              setForm(null);
              setError(null);
            }}
            onSave={(body) =>
              form === "edit" && goal
                ? run(() => updateGoal(goal.id, body), "היעד עודכן")
                : run(async () => setPicked((await addGoal(body)).id), "היעד נשמר")
            }
          />
        </div>
      ) : load.failed && !goals ? (
        <div className={s.retry}>
          <p>לא הצלחתי לטעון את היעדים.</p>
          <button type="button" className={cx(s.btn, s.btnSoft)} onClick={load.reload}>
            לנסות שוב
          </button>
        </div>
      ) : !goals || !today ? (
        <span className={cx(s.wait, s.waitPlot)} />
      ) : !goal ? (
        <div className={s.goalEmpty}>
          <p>
            עוד אין יעדים. אפשר להגדיר למשל &quot;דירה&quot; או &quot;קרן חירום&quot;, ואני אראה כמה כבר יש, כמה צריך
            להפקיד בחודש ואזכיר אם הפקדה לא הגיעה.
          </p>
          <button type="button" className={cx(s.btn, s.btnLight)} onClick={() => setForm("new")}>
            יעד חדש
          </button>
        </div>
      ) : (
        <>
          {goals.length > 1 && (
            <div className={cx(s.seg, s.goalTabs)} role="group" aria-label="איזה יעד">
              {goals.map((g) => (
                <button key={g.id} type="button" aria-pressed={g.id === goal.id} onClick={() => setPicked(g.id)}>
                  {g.name}
                </button>
              ))}
            </div>
          )}
          <GoalBody
            key={goal.id}
            goal={goal}
            money={money}
            today={today}
            busy={busy}
            onDeposit={(monthly) =>
              run(() => updateGoal(goal.id, { ...toInput(goal), monthly_deposit_ils: monthly }), "ההפקדה המתוכננת עודכנה")
            }
          />
          <div className={s.goalDo}>
            <button type="button" onClick={() => setForm("edit")}>
              עריכה
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                if (window.confirm(`למחוק את היעד "${goal.name}"?`)) run(() => deleteGoal(goal.id), "היעד נמחק");
              }}
            >
              מחיקה
            </button>
            <button type="button" onClick={() => setForm("new")}>
              יעד חדש
            </button>
          </div>
        </>
      )}
    </section>
  );
}

function GoalBody({
  goal,
  money,
  today,
  busy,
  onDeposit,
}: {
  goal: Goal;
  money: NetWorthResponse | null;
  today: string;
  busy: boolean;
  onDeposit: (monthly: number) => void;
}) {
  const p = goal.progress;
  const saved = goal.monthly_deposit_ils ?? 0;
  const [trying, setTrying] = useState<number | null>(null);
  if (p.reached) {
    return (
      <div className={s.goalDone}>
        <span>
          <Icon name="tick" />
        </span>
        <p>הגעתם ליעד.</p>
      </div>
    );
  }
  const deposit = trying ?? saved;
  const yearly = goal.expected_return_pct ?? 0;
  const { months } = pathTo(goal.target_ils, p.current_ils, deposit, yearly);
  const inTime = onTime(goal, deposit);
  const noRate = money?.networth.portfolio_missing_fx && goal.counts.includes("portfolio");
  const scale = sliderScale(saved, p.required_monthly_ils);
  return (
    <>
      <GoalChart goal={goal} deposit={deposit} money={money} today={today} />
      <p className={s.goalFacts}>
        <span>
          <b className={s.fig}>{p.pct.toFixed(1)}%</b>
          {DOT}חסרים <b className={s.fig}>{nis(p.remaining_ils)}</b>
          {goal.target_date && `${DOT}עד ${monthOf(goal.target_date)}`}
        </span>
        {p.required_monthly_ils != null && (
          <span>
            כדי להגיע בזמן צריך <b className={s.fig}>{nis(p.required_monthly_ils)}</b> בחודש.
          </span>
        )}
      </p>
      {noRate && <p className={s.warn}>הסכום כאן בלי תיק ההשקעות, כי אין כרגע שער דולר.</p>}
      <div className={s.whatIf}>
        <label>
          <span className={s.whatIfTop}>
            <span>
              {trying === null || trying === saved ? "הפקדה חודשית" : "ואם נפקיד בחודש"}{" "}
              <b className={s.fig}>{nis(deposit)}</b>
            </span>
            <b>{months === null ? "ככה לא מגיעים" : `${monthName(addMonths(today, months))}, ${inMonths(months)}`}</b>
          </span>
          <input
            type="range"
            className={s.slider}
            min={0}
            max={scale.max}
            step={scale.step}
            value={deposit}
            onChange={(e) => setTrying(Number(e.target.value))}
            aria-valuetext={nis(deposit)}
          />
        </label>
        <div className={s.whatIfEnd}>
          <p>
            {inTime !== null && `${inTime ? "בקצב הזה תגיעו בזמן" : "בקצב הזה לא תגיעו בזמן"}, `}
            לפי תשואה משוערת של {yearly}% בשנה.
          </p>
          {trying !== null && trying !== saved && (
            <button type="button" className={cx(s.btn, s.btnLight)} disabled={busy} onClick={() => onDeposit(trying)}>
              לשמור את ההפקדה
            </button>
          )}
        </div>
      </div>
      {goal.deposited_ils != null && goal.monthly_deposit_ils ? (
        <p className={s.small}>
          נכנסו לתיק החודש כ־{nis(goal.deposited_ils)} מתוך {nis(goal.monthly_deposit_ils)}.
        </p>
      ) : null}
    </>
  );
}
