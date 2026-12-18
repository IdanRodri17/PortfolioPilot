"use client";

// V51: Settings card that turns on notifications on this device.
import { useEffect, useState } from "react";

import {
  currentSubscription,
  getPushKey,
  pushSupport,
  sendTestPush,
  turnOffPush,
  turnOnPush,
  type PushSupport,
} from "@/lib/pushApi";

type State =
  | { kind: "loading" }
  | { kind: "server-off" }
  | { kind: "support"; support: Exclude<PushSupport, "ok"> }
  | { kind: "ready"; on: boolean; key: string; blocked: boolean };

export function PushSettingsCard() {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const support = pushSupport();
      if (support !== "ok") {
        if (!cancelled) setState({ kind: "support", support });
        return;
      }
      try {
        const k = await getPushKey();
        if (!k.enabled || !k.public_key) {
          if (!cancelled) setState({ kind: "server-off" });
          return;
        }
        const sub = await currentSubscription();
        if (!cancelled)
          setState({
            kind: "ready",
            on: !!sub && Notification.permission === "granted",
            key: k.public_key,
            blocked: Notification.permission === "denied",
          });
      } catch {
        if (!cancelled) setState({ kind: "server-off" });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function toggle() {
    if (state.kind !== "ready") return;
    setBusy(true);
    setNote(null);
    try {
      if (state.on) {
        await turnOffPush();
        setState({ ...state, on: false });
      } else {
        await turnOnPush(state.key);
        setState({ ...state, on: true });
        setNote("ההתראות פועלות במכשיר הזה.");
      }
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      if (msg === "denied") {
        setState({ ...state, blocked: true });
      } else if (msg !== "dismissed") {
        setNote(`לא הצלחתי להפעיל: ${msg}`);
      }
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    setBusy(true);
    setNote(null);
    try {
      await sendTestPush();
      setNote("שלחתי התראת בדיקה. היא אמורה להופיע תוך כמה שניות.");
    } catch (e) {
      setNote(`הבדיקה לא נשלחה: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="font-serif text-base font-semibold text-ink">התראות בטלפון</h2>
          <p className="mt-0.5 text-xs text-muted">
            תזכורות, התראות ותדריכים יגיעו גם כהתראה קצרה במכשיר הזה. כל מכשיר מופעל בנפרד.
          </p>
        </div>
        {state.kind === "ready" && !state.blocked && (
          <button
            onClick={toggle}
            disabled={busy}
            className={[
              "relative inline-flex h-6 w-11 shrink-0 rounded-full border-2 border-transparent",
              "transition-colors duration-200 focus:outline-none disabled:opacity-60",
              state.on ? "bg-forest" : "bg-inset",
            ].join(" ")}
            role="switch"
            aria-checked={state.on}
            aria-label="התראות במכשיר הזה"
          >
            <span
              className={[
                "pointer-events-none inline-block h-5 w-5 rounded-full bg-paper shadow",
                "transition duration-200",
                state.on ? "translate-x-5 rtl:-translate-x-5" : "translate-x-0",
              ].join(" ")}
            />
          </button>
        )}
      </div>

      {state.kind === "support" && state.support === "ios-needs-install" && (
        <p className="mt-3 rounded-2xl bg-inset px-4 py-3 text-sm text-muted">
          באייפון התראות עובדות רק מהאפליקציה שעל מסך הבית (iOS 16.4 ומעלה). בספארי: כפתור השיתוף, ואז
          &quot;הוספה למסך הבית&quot;. פתחו את האפליקציה משם וחזרו לכאן.
        </p>
      )}
      {state.kind === "support" && state.support === "unsupported" && (
        <p className="mt-3 text-sm text-muted">הדפדפן הזה לא תומך בהתראות.</p>
      )}
      {state.kind === "server-off" && (
        <p className="mt-3 text-sm text-muted">ההתראות עוד לא הוגדרו בשרת (חסרים מפתחות VAPID).</p>
      )}
      {state.kind === "ready" && state.blocked && (
        <p className="mt-3 text-sm text-muted">
          ההתראות חסומות לאתר הזה בהגדרות הדפדפן או הטלפון. אפשר לאשר אותן שם ולחזור לכאן.
        </p>
      )}
      {state.kind === "ready" && state.on && (
        <button
          onClick={test}
          disabled={busy}
          className="mt-3 min-h-10 rounded-2xl border border-line px-4 py-2 text-sm font-medium text-ink hover:border-forest disabled:opacity-60"
        >
          שליחת התראת בדיקה
        </button>
      )}
      {note && <p className="mt-3 text-sm text-forest-deep">{note}</p>}
    </section>
  );
}
