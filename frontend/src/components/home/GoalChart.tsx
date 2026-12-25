"use client";

/**
 * V55: the way to a goal. Solid is what was, dots are the same projection the
 * server uses, drawn for the deposit on the slider. Starts at zero, so the
 * height shows how much of the goal is there.
 */

import { useState } from "react";
import type { Goal, NetWorthResponse } from "@/lib/financeApi";
import { addMonths, cx, monthName, monthOf, nis } from "./format";
import { pastOf, pathTo } from "./goalMath";
import s from "./home.module.css";

const UNREACHED = 60; // months to draw when the goal is never reached
const W = 1000;
const H = 300;

export function GoalChart({
  goal,
  deposit,
  money,
  today,
}: {
  goal: Goal;
  deposit: number;
  money: NetWorthResponse | null;
  today: string;
}) {
  const [at, setAt] = useState<number | null>(null);
  const target = goal.target_ils;
  const current = goal.progress.current_ils;
  const yearly = goal.expected_return_pct ?? 0;
  const due = goal.progress.months_left;

  const next = pathTo(target, current, deposit, yearly);
  const saved = pathTo(target, current, goal.monthly_deposit_ils ?? 0, yearly);
  const past = pastOf(goal, money, today);

  // Wide enough for the saved plan too, so moving the slider moves the line.
  const from = past.length > 0 ? past[0][0] : 0;
  const to = Math.max(6, due ?? 0, next.months ?? UNREACHED, saved.months ?? 0);
  const last = Math.min(next.values.length - 1, to);
  const top = Math.max(target, ...past.map(([, v]) => v)) * 1.05;
  const x = (month: number) => ((month - from) / (to - from)) * W;
  const y = (value: number) => H - (Math.min(value, top) / top) * H;
  const line = (points: [number, number][]) =>
    points.map(([m, v], i) => `${i ? "L" : "M"}${x(m).toFixed(1)} ${y(v).toFixed(1)}`).join("");

  const every = Math.ceil(last / 120) || 1;
  const future = next.values
    .slice(0, last + 1)
    .map((v, m): [number, number] => [m, v])
    .filter(([m]) => m % every === 0 || m === last);
  const pastLine = past.length > 0 ? line(past) : "";

  // Where the finger (or the arrow keys) is; by default, the day it is reached.
  const first = Math.ceil(from);
  const month = at === null ? last : Math.max(first, Math.min(last, at));
  const value =
    month < 0
      ? past.reduce((a, b) => (Math.abs(b[0] - month) < Math.abs(a[0] - month) ? b : a))[1]
      : Math.min(next.values[month], at === null && next.months !== null ? target : Infinity);
  const when = month === 0 ? "היום" : `ב${monthName(addMonths(today, month))}`;
  const left = x(month) / 10;
  const drop = (y(value) / H) * 100;

  const todayAt = x(0) / 10;
  const endAt = x(last) / 10;
  const dueAt = due != null && due > 0 ? x(due) / 10 : null;

  return (
    <>
      <div
        className={s.plot}
        dir="ltr"
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          setAt(Math.round(from + ((e.clientX - box.left) / box.width) * (to - from)));
        }}
        onPointerLeave={() => setAt(null)}
      >
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
          <path className={s.plotTarget} d={`M0 ${y(target).toFixed(1)}H${W}`} />
          {dueAt !== null && <path className={s.plotTarget} d={`M${x(due ?? 0).toFixed(1)} ${y(target).toFixed(1)}V${H}`} />}
          <path className={s.plotSoon} d={`${line(future)}L${x(last).toFixed(1)} ${H}L${x(0).toFixed(1)} ${H}Z`} />
          {pastLine && <path className={s.plotWas} d={`${pastLine}L${x(0).toFixed(1)} ${H}L0 ${H}Z`} />}
          {pastLine && <path className={s.plotPast} d={pastLine} />}
          <path className={s.plotNext} d={line(future)} />
        </svg>
        <span className={s.knob} style={{ left: `${left}%`, top: `${drop}%` }} />
        <span className={s.tip} dir="rtl" style={{ left: `clamp(84px, ${left}%, 100% - 84px)`, top: `${drop}%` }}>
          <b className={s.fig}>{nis(value)}</b> {when}
        </span>
        <input
          type="range"
          className={s.scrub}
          min={first}
          max={last}
          step={1}
          value={month}
          onChange={(e) => setAt(Number(e.target.value))}
          onBlur={() => setAt(null)}
          aria-label="הסכום לפי חודש"
          aria-valuetext={`${nis(value)} ${when}`}
        />
      </div>
      <div className={s.axis} dir="ltr" aria-hidden="true">
        {todayAt > 26 && <span style={{ left: 0 }}>{monthOf(addMonths(today, first))}</span>}
        <span className={cx(todayAt > 6 && s.axisMid)} style={{ left: `${todayAt}%` }}>
          היום
        </span>
        {endAt - todayAt > 20 && (
          <span className={endAt > 92 ? s.axisEnd : s.axisMid} style={endAt > 92 ? undefined : { left: `${endAt}%` }}>
            {next.months === null ? monthOf(addMonths(today, last)) : monthName(addMonths(today, last))}
          </span>
        )}
      </div>
    </>
  );
}
