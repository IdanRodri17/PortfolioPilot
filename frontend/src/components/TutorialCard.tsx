"use client";

/**
 * TutorialCard (V27) — a one-time, dismissible greeting on the dashboard for
 * first-timers, gated by a localStorage flag so it never reappears once closed.
 */

import { useEffect, useState } from "react";

const FLAG = "pp_tutorial_dismissed";

export function TutorialCard() {
  const [show, setShow] = useState(false);

  // Read localStorage after mount (not during render — it's unavailable in SSR,
  // and showing only post-mount avoids a hydration mismatch). The update is
  // deferred to a frame so it isn't a synchronous setState in the effect body.
  useEffect(() => {
    let dismissed = true;
    try {
      dismissed = localStorage.getItem(FLAG) === "1";
    } catch {
      dismissed = true; // localStorage unavailable — just don't show the card
    }
    if (dismissed) return;
    const id = requestAnimationFrame(() => setShow(true));
    return () => cancelAnimationFrame(id);
  }, []);

  if (!show) return null;

  function dismiss() {
    try {
      localStorage.setItem(FLAG, "1");
    } catch {
      /* ignore */
    }
    setShow(false);
  }

  return (
    <section className="rounded-[4px] border border-line bg-wash-pos p-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="font-serif text-base font-medium text-ink">
            Welcome to your dashboard
          </h2>
          <p className="mt-1 text-sm text-muted">
            Hit <span className="text-ink">Generate report</span> anytime for a fresh
            analysis, edit your{" "}
            <span className="text-ink">holdings</span> on the portfolio page, and set up
            a daily digest in <span className="text-ink">Settings</span>.
          </p>
        </div>
        <button
          onClick={dismiss}
          aria-label="Dismiss"
          className="shrink-0 rounded-[2px] px-2 py-1 text-faint transition-colors hover:text-ink"
        >
          ✕
        </button>
      </div>
    </section>
  );
}
