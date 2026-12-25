"use client";

/** V55: the top of the home screen: whose it is, what is waiting, and the add line. */

import type { CalendarEvent } from "@/lib/nudgesApi";
import { cx, daysBetween, DOT, greeting, headline, joinNames, shortTitle } from "./format";
import { QuickAdd } from "./QuickAdd";
import type { Say } from "./Toast";
import type { NudgesState } from "./useNudges";
import s from "./home.module.css";

const todayLine = () =>
  new Date().toLocaleDateString("he-IL", { weekday: "long", day: "numeric", month: "long" });
const hello = () => greeting(new Date().getHours());

export function Header({ names, nudges, say }: { names: string[] | null; nudges: NudgesState; say: Say }) {
  const next = nudges.calendar[0];
  const text = nudges.ready ? headline(nudges.open, nudges.calendar) : null;
  return (
    <header className={s.head}>
      <div className={s.headTop}>
        {/* Written once the data is here, so the server's clock never shows. */}
        {names && (
          <p>
            <b>{[hello(), joinNames(names)].filter(Boolean).join(", ")}</b> <span>{todayLine()}</span>
          </p>
        )}
        {next && nudges.today && <NextDate event={next} today={nudges.today} />}
      </div>
      <h1>
        {text ? (
          <>
            <span>{text.say}</span>
            {text.voice && <span className={s.voice}>{text.voice}</span>}
          </>
        ) : nudges.failed ? (
          <span>הכסף של הבית</span>
        ) : (
          <>
            <span className="sr-only">הכסף של הבית</span>
            <span className={cx(s.wait, s.waitTitle)} />
            <span className={cx(s.wait, s.waitTitle)} />
          </>
        )}
      </h1>
      <QuickAdd say={say} />
    </header>
  );
}

function NextDate({ event, today }: { event: CalendarEvent; today: string }) {
  const days = daysBetween(today, event.date);
  return (
    <p className={s.chip}>
      <i className={s.chipDot} aria-hidden="true" />
      <span>
        {days <= 0 ? (
          <b>היום</b>
        ) : days === 1 ? (
          <b>מחר</b>
        ) : (
          <>
            עוד <b className={s.fig}>{days}</b> ימים
          </>
        )}
        {DOT}
        {shortTitle(event.title_he)}
      </span>
    </p>
  );
}
