"use client";

/**
 * V55 (was MoneyNudges, V42): "מה מחכה לכם". Every reminder the app has, nearest
 * deadline first; a row opens for the details and for putting it off, the tick
 * closes it. Under the list, the money dates of the coming year.
 */

import { useState } from "react";
import type { CalendarEvent, Nudge } from "@/lib/nudgesApi";
import { addMonths, cx, dayMonth, DOT, extra, fullDate, inDays, MONTHS, MONTHS_SHORT } from "./format";
import { Icon } from "./icons";
import type { NudgesState } from "./useNudges";
import s from "./home.module.css";

const FIRST = 6;
const CAPS = [2, 3, 5, 8, 12];

export function Ahead({ state, memberName }: { state: NudgesState; memberName: Map<number, string> }) {
  const [openKey, setOpenKey] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const { rows, ready, failed, error } = state;
  const more = extra(rows.length, FIRST);
  const shown = all ? rows : rows.slice(0, rows.length - more);
  const next = rows.find((r) => !r.done)?.n.key;

  return (
    <section className={cx(s.card, s.ahead)} aria-busy={!ready && !failed}>
      <div className={s.cardTop}>
        <Icon name="calendar" />
        <h2>מה מחכה לכם</h2>
      </div>
      {error && <p className={s.warn}>{error}</p>}
      {failed ? (
        <div className={s.retry}>
          <p>לא הצלחתי לטעון את התזכורות.</p>
          <button type="button" className={cx(s.btn, s.btnSoft)} onClick={state.reload}>
            לנסות שוב
          </button>
        </div>
      ) : !ready ? (
        <div className={s.waitRows}>
          <span className={s.wait} />
          <span className={s.wait} />
          <span className={s.wait} />
        </div>
      ) : (
        <>
          {rows.length === 0 && <p className={s.soft}>אין כרגע משהו שמחכה לכם.</p>}
          <ul className={s.rows}>
            {shown.map(({ n, done }) => (
              <Row
                key={n.key}
                n={n}
                done={done}
                next={n.key === next}
                who={n.member_id != null ? memberName.get(n.member_id) : undefined}
                open={openKey === n.key}
                busy={state.busy === n.key}
                onOpen={() => setOpenKey(openKey === n.key ? null : n.key)}
                onTick={() => state.tick(n)}
                onSnooze={(days) => {
                  setOpenKey(null);
                  state.snooze(n, days);
                }}
              />
            ))}
          </ul>
          {more > 0 && (
            <button type="button" className={s.textBtn} aria-expanded={all} onClick={() => setAll(!all)}>
              {all ? "להציג פחות" : `עוד ${more}`}
            </button>
          )}
          <Year events={state.calendar} today={state.today} />
          <Drawer state={state} />
        </>
      )}
    </section>
  );
}

function Row({
  n,
  done,
  next,
  who,
  open,
  busy,
  onOpen,
  onTick,
  onSnooze,
}: {
  n: Nudge;
  done: boolean;
  next: boolean;
  who?: string;
  open: boolean;
  busy: boolean;
  onOpen: () => void;
  onTick: () => void;
  onSnooze: (days: number) => void;
}) {
  const days = n.due_date ? n.days_left : null;
  const urgent = days != null && days <= 7;
  return (
    <li className={cx(s.row, next && s.rowNext, done && s.rowDone)}>
      <button type="button" className={s.rowOpen} aria-expanded={open} onClick={onOpen}>
        <span className={cx(s.rowWhen, s.fig)}>{n.due_date ? dayMonth(n.due_date) : <Icon name="bell" />}</span>
        <span>
          <span className={s.rowTitle}>{n.title_he}</span>
          <span className={s.rowSub}>
            {who}
            {who && days != null && DOT}
            {days != null && <span className={cx(urgent && !done && s.warn)}>{inDays(days)}</span>}
          </span>
        </span>
      </button>
      <button
        type="button"
        className={s.tick}
        aria-pressed={done}
        aria-label={`${done ? "להחזיר" : "טיפלנו או לא רלוונטי"}: ${n.title_he}`}
        title={done ? "להחזיר" : "טיפלנו / לא רלוונטי"}
        onClick={onTick}
      >
        <i>
          <Icon name="tick" />
        </i>
      </button>
      {open && (
        <div className={s.rowMore}>
          <p>{n.body_he}</p>
          <p className={s.rowDo}>
            <button type="button" disabled={busy || done} onClick={() => onSnooze(7)}>
              תזכירו לי בעוד שבוע
            </button>
            <button type="button" disabled={busy || done} onClick={() => onSnooze(30)}>
              בעוד חודש
            </button>
            {n.source_url && (
              <a href={n.source_url} target="_blank" rel="noreferrer">
                מקור
              </a>
            )}
          </p>
        </div>
      )}
    </li>
  );
}

// ─── the coming year ────────────────────────────────────────────────────────

function EventLine({ e }: { e: CalendarEvent }) {
  return (
    <li>
      <span className={s.fig}>{dayMonth(e.date)}</span> {e.title_he}{" "}
      <a href={e.source_url} target="_blank" rel="noreferrer">
        מקור
      </a>
    </li>
  );
}

function Year({ events, today }: { events: CalendarEvent[]; today: string | null }) {
  const [picked, setPicked] = useState<number | null>(null);
  if (!today || events.length === 0) return null;
  const months = Array.from({ length: 12 }, (_, i) => {
    const first = addMonths(today, i);
    const month = Number(first.slice(5, 7));
    // By month alone: the last days of the coming year fall in this month again.
    return { first, month, events: events.filter((e) => Number(e.date.slice(5, 7)) === month) };
  });
  const at = picked === null ? null : months[picked];
  return (
    <div className={s.year}>
      <h3>{at ? `${MONTHS[at.month - 1]} ${at.first.slice(0, 4)}` : "השנה הקרובה"}</h3>
      <div className={s.yearSay} aria-live="polite">
        {!at ? (
          <p>
            {events.length === 1 ? "מועד אחד כבר ידוע" : `${events.length} מועדים כבר ידועים`}. בוחרים חודש ורואים מה יש
            בו.
          </p>
        ) : at.events.length === 0 ? (
          <p>אין מועדים בחודש הזה.</p>
        ) : (
          <ul>
            {at.events.map((e) => (
              <EventLine key={`${e.code}-${e.date}`} e={e} />
            ))}
          </ul>
        )}
      </div>
      <div className={s.months}>
        {months.map((m, i) => (
          <button
            key={m.first}
            type="button"
            aria-pressed={i === picked}
            aria-label={`${MONTHS[m.month - 1]}: ${m.events.length === 0 ? "אין מועדים" : m.events.map((e) => e.title_he).join(", ")}`}
            onClick={() => setPicked(i === picked ? null : i)}
          >
            <span className={s.monthDots}>
              {m.events.length === 0 ? <i className={s.monthNone} /> : m.events.slice(0, 4).map((e) => <i key={e.code} />)}
            </span>
            {MONTHS_SHORT[m.month - 1]}
          </button>
        ))}
      </div>
    </div>
  );
}

// ─── the rest: all the dates, what was hidden, messages ─────────────────────

type Panel = "dates" | "hidden" | "send";

function Drawer({ state }: { state: NudgesState }) {
  const [panel, setPanel] = useState<Panel | null>(null);
  const { calendar, hidden, checkedOn, cap, busy } = state;
  const tab = (p: Panel, label: string) => (
    <button type="button" aria-expanded={panel === p} onClick={() => setPanel(panel === p ? null : p)}>
      {label}
      <Icon name="down" />
    </button>
  );
  const byMonth = new Map<string, CalendarEvent[]>();
  for (const e of calendar) byMonth.set(e.date.slice(0, 7), [...(byMonth.get(e.date.slice(0, 7)) ?? []), e]);

  return (
    <div className={s.drawer}>
      <div className={s.drawerTabs}>
        {calendar.length > 0 && tab("dates", "כל המועדים")}
        {hidden.length > 0 && tab("hidden", `הוסתרו (${hidden.length})`)}
        {tab("send", "הודעות")}
      </div>
      {panel === "dates" && (
        <div className={s.drawerBody}>
          {[...byMonth].map(([month, events]) => (
            <div key={month}>
              <h4>{`${MONTHS[Number(month.slice(5)) - 1]} ${month.slice(0, 4)}`}</h4>
              <ul>
                {events.map((e) => (
                  <EventLine key={`${e.code}-${e.date}`} e={e} />
                ))}
              </ul>
            </div>
          ))}
          {checkedOn && <p className={s.small}>המועדים נבדקו מול המקורות ב־{fullDate(checkedOn)}.</p>}
        </div>
      )}
      {panel === "hidden" && hidden.length > 0 && (
        <ul className={s.drawerBody}>
          {hidden.map((n) => (
            <li key={n.key} className={s.hiddenRow}>
              <span>
                {n.title_he}
                <span className={s.rowSub}>
                  {n.hidden?.reason === "snoozed" ? `תחזור ב־${fullDate(n.hidden.until)}` : "סגרתם"}
                </span>
              </span>
              <button type="button" className={s.textBtn} disabled={busy === n.key} onClick={() => state.restore(n)}>
                להחזיר
              </button>
            </li>
          ))}
        </ul>
      )}
      {panel === "send" && (
        <div className={s.drawerBody}>
          <p className={s.sendRow}>
            <label>
              עד{" "}
              <select value={cap ?? ""} onChange={(e) => state.setCap(Number(e.target.value))}>
                {CAPS.map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>{" "}
              תזכורות בשבוע בהודעות
            </label>
            <button type="button" className={cx(s.btn, s.btnSoft)} onClick={state.sendNow}>
              {busy === "send" ? "שולח…" : "לשלוח עכשיו"}
            </button>
          </p>
          <p className={s.small}>
            מועד שנשאר לו שבוע או פחות נשלח תמיד, גם מעבר למכסה. &quot;תזכירו לי&quot; מסתיר את התזכורת עד אז ושולח אותה
            שוב.
          </p>
        </div>
      )}
    </div>
  );
}
