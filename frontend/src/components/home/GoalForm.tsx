"use client";

/** V39, moved here in V55: the form for a new goal or for changing one. */

import { useState } from "react";
import type { Goal, GoalInput, NetWorthPart } from "@/lib/financeApi";
import { LIQUID, PART_LABELS } from "./tankModel";

const BTN =
  "rounded-xl border border-line bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest disabled:opacity-50";
const BTN_PRIMARY =
  "rounded-xl bg-forest min-h-10 px-4 py-2 text-sm font-medium text-on-accent transition-opacity hover:opacity-90 disabled:opacity-50";
const INPUT = "w-full rounded-xl border border-line bg-inset min-h-10 px-3 py-2 text-base sm:text-sm text-ink";

const PARTS: NetWorthPart[] = [
  "portfolio",
  "hishtalmut_liquid",
  "gemel_invest",
  "hishtalmut_locked",
  "gemel",
  "pension",
  "managers_insurance",
  "other",
];

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs text-faint">{label}</span>
      {children}
    </label>
  );
}

export function GoalForm({
  initial,
  busy,
  onSave,
  onCancel,
}: {
  initial?: Goal;
  busy: boolean;
  onSave: (g: GoalInput) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [target, setTarget] = useState(initial ? String(initial.target_ils) : "");
  const [date, setDate] = useState(initial?.target_date ?? "");
  const [counts, setCounts] = useState<NetWorthPart[]>(initial?.counts ?? LIQUID);
  const [deposit, setDeposit] = useState(initial?.monthly_deposit_ils ? String(initial.monthly_deposit_ils) : "");
  const [day, setDay] = useState(initial?.deposit_day ? String(initial.deposit_day) : "");
  const [ret, setRet] = useState(String(initial?.expected_return_pct ?? 4));
  const valid = name.trim() !== "" && Number(target) > 0 && counts.length > 0;
  const toggle = (k: NetWorthPart) =>
    setCounts((c) => (c.includes(k) ? c.filter((x) => x !== k) : [...c, k]));

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!valid) return;
    onSave({
      name: name.trim(),
      target_ils: Number(target),
      target_date: date || null,
      counts,
      monthly_deposit_ils: deposit ? Number(deposit) : null,
      deposit_day: day ? Number(day) : null,
      expected_return_pct: ret === "" ? 4 : Number(ret),
    });
  }

  return (
    <form className="space-y-3" onSubmit={submit}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="שם היעד">
          <input
            className={INPUT}
            value={name}
            maxLength={60}
            onChange={(e) => setName(e.target.value)}
            placeholder="דירה"
          />
        </Field>
        <Field label="סכום יעד (₪)">
          <input
            className={INPUT}
            type="number"
            min={1}
            step="any"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
          />
        </Field>
        <Field label="עד תאריך (לא חובה)">
          <input className={INPUT} type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="הפקדה חודשית מתוכננת (₪)">
          <input
            className={INPUT}
            type="number"
            min={0}
            step="any"
            value={deposit}
            onChange={(e) => setDeposit(e.target.value)}
          />
        </Field>
        <Field label="יום ההפקדה בחודש (1–28)">
          <input
            className={INPUT}
            type="number"
            min={1}
            max={28}
            value={day}
            onChange={(e) => setDay(e.target.value)}
          />
        </Field>
        <Field label="תשואה שנתית משוערת (%)">
          <input
            className={INPUT}
            type="number"
            min={-20}
            max={30}
            step="any"
            value={ret}
            onChange={(e) => setRet(e.target.value)}
          />
        </Field>
      </div>
      <fieldset>
        <legend className="mb-1 text-xs text-faint">מה נספר ליעד</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {PARTS.map((k) => (
            <label key={k} className="flex min-h-8 items-center gap-1.5 text-sm text-muted">
              <input type="checkbox" checked={counts.includes(k)} onChange={() => toggle(k)} />
              {PART_LABELS[k]}
            </label>
          ))}
        </div>
      </fieldset>
      <p className="text-xs text-faint">
        אם תגדירו יום הפקדה, אזכיר כמה ימים אחריו אם לא ראיתי שהכסף נכנס לתיק. ההפקדה מזוהה לפי הדוחות, אז קנייה מופיעה
        רק אחרי הדוח הבא.
      </p>
      <div className="flex gap-2">
        <button type="submit" className={BTN_PRIMARY} disabled={!valid || busy}>
          {busy ? "שומר…" : "שמירה"}
        </button>
        <button type="button" className={BTN} onClick={onCancel}>
          ביטול
        </button>
      </div>
    </form>
  );
}
