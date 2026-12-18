"use client";

/**
 * V42: "מה מחכה לכם" + the money calendar on /finance.
 *
 * Every reminder the app has (tax, savings, insurance, goals, reserve duty,
 * child savings, forgotten money and the fixed dates of the money year) in
 * one list, nearest deadline first. Each one can be put off for a week or a
 * month (then it's sent again) or closed for good, and brought back. Under it,
 * the dates of the coming year that apply to this household.
 */

import { useCallback, useEffect, useState } from "react";
import {
  dismissNudge,
  getNudges,
  restoreNudge,
  setWeeklyCap,
  snoozeNudge,
} from "@/lib/nudgesApi";
import type { CalendarEvent, Nudge, NudgesView } from "@/lib/nudgesApi";

const SECTION = "rounded-3xl bg-card shadow-card ring-1 ring-line/60 p-5";
const H2 = "mb-3 font-serif text-base font-semibold text-ink";
const BTN =
  "rounded-xl border border-line bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest disabled:opacity-50";
const LINK_BTN = "text-xs text-label underline-offset-2 hover:text-ink hover:underline disabled:opacity-50";

const MONTHS = [
  "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
  "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
];

/** "2026-12-31" -> "31/12/2026", without a timezone shift. */
const dmy = (s: string) => {
  const [y, m, d] = s.slice(0, 10).split("-");
  return `${d}/${m}/${y}`;
};

function whenLabel(n: Nudge): string | null {
  if (!n.due_date || n.days_left == null) return null;
  if (n.days_left < 0) return `עבר המועד (${dmy(n.due_date)})`;
  if (n.days_left === 0) return "היום";
  if (n.days_left === 1) return "מחר";
  return `עד ${dmy(n.due_date)} (עוד ${n.days_left} ימים)`;
}

export default function MoneyNudges({
  reloadKey,
  memberName,
  onSendNow,
}: {
  reloadKey: unknown;
  memberName: Map<number, string>;
  onSendNow: () => void;
}) {
  const [data, setData] = useState<NudgesView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await getNudges());
      setErr(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    getNudges()
      .then((x) => {
        if (!cancelled) setData(x);
      })
      .catch((e) => {
        if (!cancelled) setErr(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  async function act(key: string, fn: () => Promise<unknown>) {
    setBusy(key);
    try {
      await fn();
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  if (!data) return err ? <p className="text-sm text-terracotta">{err}</p> : null;

  return (
    <section className={SECTION}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className={H2 + " mb-0"}>מה מחכה לכם</h2>
        <div className="flex items-center gap-2 text-xs text-muted">
          <label className="flex items-center gap-1">
            עד
            <select
              className="rounded-xl border border-line bg-inset px-1 py-0.5 text-xs text-ink"
              value={data.weekly_cap}
              onChange={(e) => act("cap", () => setWeeklyCap(Number(e.target.value)))}
            >
              {[2, 3, 5, 8, 12].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
            תזכורות בשבוע בהודעות
          </label>
          <button className={BTN} onClick={onSendNow}>
            שלח עכשיו
          </button>
        </div>
      </div>
      {err && <p className="mb-3 rounded-xl bg-wash-neg px-3 py-2 text-sm text-terracotta">{err}</p>}

      {data.open.length === 0 ? (
        <p className="text-sm text-muted">אין כרגע משהו שמחכה לכם.</p>
      ) : (
        <ul className="space-y-3">
          {data.open.map((n) => (
            <NudgeRow
              key={n.key}
              n={n}
              who={n.member_id != null ? memberName.get(n.member_id) : undefined}
              busy={busy === n.key}
              onSnooze={(days) => act(n.key, () => snoozeNudge(n.key, days))}
              onDismiss={() => act(n.key, () => dismissNudge(n.key))}
            />
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-faint">
        מועד שנשאר לו שבוע או פחות נשלח תמיד, גם מעבר למכסה. &quot;תזכירו לי&quot; מסתיר את התזכורת עד
        אז ושולח אותה שוב.
      </p>

      {data.hidden.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-sm text-label">הוסתרו ({data.hidden.length})</summary>
          <ul className="mt-2 space-y-2 text-sm">
            {data.hidden.map((n) => (
              <li key={n.key} className="flex flex-wrap items-center gap-2">
                <span className="text-muted">{n.title_he}</span>
                <span className="text-xs text-faint">
                  {n.hidden?.reason === "snoozed" ? `תחזור ב-${dmy(n.hidden.until)}` : "סגרתם"}
                </span>
                <button
                  className={LINK_BTN}
                  disabled={busy === n.key}
                  onClick={() => act(n.key, () => restoreNudge(n.key))}
                >
                  להחזיר
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}

      <MoneyCalendar events={data.calendar} checkedOn={data.checked_on} />
    </section>
  );
}

function NudgeRow({
  n,
  who,
  busy,
  onSnooze,
  onDismiss,
}: {
  n: Nudge;
  who?: string;
  busy: boolean;
  onSnooze: (days: number) => void;
  onDismiss: () => void;
}) {
  const when = whenLabel(n);
  const urgent = n.days_left != null && n.days_left >= 0 && n.days_left <= 7;
  return (
    <li className="flex gap-3">
      <span
        className={`flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-[13px] ${
          urgent ? "bg-wash-neg text-terracotta" : "bg-violet-wash text-violet-ink"
        }`}
        aria-hidden
      >
        <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
          <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
          <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
        </svg>
      </span>
      <div className="min-w-0 flex-1">
      <div className="text-[15px] font-semibold">
        {n.title_he}
        {who && <span className="mr-2 text-xs text-faint">({who})</span>}
      </div>
      <div className="mt-0.5 whitespace-pre-line text-sm text-muted">{n.body_he}</div>
      <div className="mt-1 flex flex-wrap items-center gap-3 text-xs">
        {when && <span className={urgent ? "text-terracotta" : "text-label"}>{when}</span>}
        {n.source_url && (
          <a href={n.source_url} target="_blank" rel="noreferrer" className="text-label underline">
            מקור
          </a>
        )}
        <button className={LINK_BTN} disabled={busy} onClick={() => onSnooze(7)}>
          תזכירו לי בעוד שבוע
        </button>
        <button className={LINK_BTN} disabled={busy} onClick={() => onSnooze(30)}>
          בעוד חודש
        </button>
        <button className={LINK_BTN} disabled={busy} onClick={onDismiss}>
          טיפלנו / לא רלוונטי
        </button>
      </div>
      </div>
    </li>
  );
}

function MoneyCalendar({ events, checkedOn }: { events: CalendarEvent[]; checkedOn: string }) {
  if (events.length === 0) return null;
  const groups: { label: string; rows: CalendarEvent[] }[] = [];
  for (const e of events) {
    const [y, m] = e.date.split("-");
    const label = `${MONTHS[Number(m) - 1]} ${y}`;
    const last = groups[groups.length - 1];
    if (last && last.label === label) last.rows.push(e);
    else groups.push({ label, rows: [e] });
  }
  return (
    <details className="mt-5 border-t border-line pt-4">
      <summary className="cursor-pointer text-sm font-medium text-ink">לוח מועדי הכסף לשנה הקרובה</summary>
      <div className="mt-3 space-y-3">
        {groups.map((g) => (
          <div key={g.label}>
            <div className="text-xs font-semibold text-faint">{g.label}</div>
            <ul className="mt-1 space-y-1 text-sm">
              {g.rows.map((e) => (
                <li key={`${e.code}-${e.date}`} className="flex flex-wrap gap-x-2">
                  <span className="tabular-nums text-label">{dmy(e.date).slice(0, 5)}</span>
                  <span>{e.title_he}</span>
                  <a href={e.source_url} target="_blank" rel="noreferrer" className="text-xs text-label underline">
                    מקור
                  </a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <p className="mt-3 text-xs text-faint">המועדים נבדקו מול המקורות ב-{dmy(checkedOn)}.</p>
    </details>
  );
}
