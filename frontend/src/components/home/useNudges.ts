"use client";

/**
 * V55: the reminders' state on the home screen: what is open, what was ticked
 * or put off during this visit, and the actions. Lifted out of the card
 * because the headline counts the same list.
 */

import { useState } from "react";
import { sendRemindersNow } from "@/lib/financeApi";
import { dismissNudge, getNudges, restoreNudge, setWeeklyCap, snoozeNudge } from "@/lib/nudgesApi";
import type { Nudge, NudgesView } from "@/lib/nudgesApi";
import { explain, fullDate, shortTitle } from "./format";
import type { Say } from "./Toast";
import { useLoad } from "./useLoad";

interface Changes {
  /** The answer these belong to. A fresh one already includes them. */
  base: NudgesView | null;
  ticked: string[];
  putOff: Record<string, string>; // key -> until
  cap: number | null;
}

const NONE: Omit<Changes, "base"> = { ticked: [], putOff: {}, cap: null };

export type NudgesState = ReturnType<typeof useNudges>;

export function useNudges(key: unknown, say: Say) {
  const { data, failed, reload } = useLoad(getNudges, key);
  const [changes, setChanges] = useState<Changes>({ base: null, ...NONE });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const now = changes.base === data ? changes : NONE;
  const change = (fn: (c: Omit<Changes, "base">) => Partial<Changes>) =>
    setChanges((c) => {
      const cur = c.base === data ? c : { base: data, ...NONE };
      return { ...cur, ...fn(cur) };
    });

  async function act(what: string, fn: () => Promise<unknown>): Promise<boolean> {
    setBusy(what);
    try {
      await fn();
      setError(null);
      return true;
    } catch (e) {
      setError(explain(e));
      return false;
    } finally {
      setBusy(null);
    }
  }

  const mark = (k: string, on: boolean) =>
    change((c) => ({ ticked: on ? [...c.ticked, k] : c.ticked.filter((x) => x !== k) }));

  /** Ticked rows stay in view, struck through, and can be un-ticked. */
  async function tick(n: Nudge) {
    if (busy === n.key) return; // not a disabled button: that would lose the keyboard's place
    const on = !now.ticked.includes(n.key);
    mark(n.key, on); // at once; taken back if the server refuses
    const ok = await act(n.key, () => (on ? dismissNudge(n.key) : restoreNudge(n.key)));
    if (!ok) mark(n.key, !on);
    else if (on) {
      say(`סומן: ${shortTitle(n.title_he)}`, async () => {
        if (await act(n.key, () => restoreNudge(n.key))) mark(n.key, false);
      });
    }
  }

  async function snooze(n: Nudge, days: number) {
    let until = "";
    const ok = await act(n.key, async () => {
      until = (await snoozeNudge(n.key, days)).snoozed_until;
    });
    if (!ok) return;
    change((c) => ({ putOff: { ...c.putOff, [n.key]: until } }));
    say(`נזכיר שוב ב־${fullDate(until)}`, async () => {
      if (await act(n.key, () => restoreNudge(n.key))) {
        change((c) => ({ putOff: Object.fromEntries(Object.entries(c.putOff).filter(([k]) => k !== n.key)) }));
      }
    });
  }

  async function restore(n: Nudge) {
    if (!(await act(n.key, () => restoreNudge(n.key)))) return;
    reload();
    say("התזכורת חזרה לרשימה");
  }

  async function setCap(cap: number) {
    const was = now.cap;
    change(() => ({ cap }));
    if (!(await act("cap", () => setWeeklyCap(cap)))) change(() => ({ cap: was }));
  }

  async function sendNow() {
    if (busy === "send") return;
    await act("send", async () => {
      const r = await sendRemindersNow();
      if (r.due === 0) {
        throw new Error("אין כרגע תזכורת חדשה לשלוח (מה שפתוח כבר נשלח, או שהגעתם למכסה השבועית).");
      }
      const sent = Object.values(r.sent).some((ch) => Object.values(ch).includes("sent"));
      if (!sent) {
        throw new Error("לא נשלח כלום: צריך להפעיל טלגרם, מייל או התראות בטלפון בהגדרות, ואז לנסות שוב.");
      }
      say("נשלח לפי ההגדרות: טלגרם, מייל או התראה בטלפון");
    });
  }

  const rows = (data?.open ?? [])
    .filter((n) => !(n.key in now.putOff))
    .map((n) => ({ n, done: now.ticked.includes(n.key) }));
  const hidden: Nudge[] = [
    ...(data?.open ?? [])
      .filter((n) => n.key in now.putOff)
      .map((n) => ({ ...n, hidden: { reason: "snoozed" as const, until: now.putOff[n.key] } })),
    ...(data?.hidden ?? []),
  ];

  return {
    ready: data !== null,
    failed: failed && data === null,
    reload,
    rows,
    /** Still waiting: the list without what was ticked just now. */
    open: rows.filter((r) => !r.done).map((r) => r.n),
    hidden,
    calendar: data?.calendar ?? [],
    checkedOn: data?.checked_on ?? null,
    today: data?.today ?? null,
    cap: now.cap ?? data?.weekly_cap ?? null,
    busy,
    error,
    tick,
    snooze,
    restore,
    setCap,
    sendNow,
  };
}
