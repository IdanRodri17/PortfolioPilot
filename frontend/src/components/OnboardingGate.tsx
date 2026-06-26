"use client";

/**
 * OnboardingGate (V27) — wraps the dashboard body and routes a brand-new user
 * (no portfolio) into /onboarding. The ONLY no-portfolio detection site.
 *
 * Detection uses getPortfolioOrNull (the 404-safe reader): null = a real 404
 * (no portfolio) → redirect; a thrown error (401/500/network) → render the
 * dashboard as-is so a transient blip never traps a user in onboarding. Uses
 * window.location.replace so the empty dashboard isn't left in history. A ref
 * guards the check so it fires once. The /onboarding page mirrors this with the
 * inverse predicate (redirect to "/" when a portfolio exists), so a user is in
 * exactly one state and no redirect loop is possible.
 */

import { createContext, useEffect, useRef, useState } from "react";
import { getPortfolioOrNull } from "@/lib/api";
import type { PortfolioResponse } from "@/lib/types";

// The portfolio the gate already fetched, shared so PortfolioOverview can seed
// from it instead of issuing a second identical GET on the dashboard's hot path.
// null when unavailable (throw path) — consumers then fetch as usual.
export const GatePortfolioContext = createContext<PortfolioResponse | null>(null);

export function OnboardingGate({
  userId,
  children,
}: {
  userId: string | null;
  children: React.ReactNode;
}) {
  const [gate, setGate] = useState<"checking" | "pass" | "redirecting">("checking");
  const [portfolio, setPortfolio] = useState<PortfolioResponse | null>(null);
  const checked = useRef(false);

  useEffect(() => {
    if (!userId || checked.current) return;
    checked.current = true;
    let active = true;
    getPortfolioOrNull(userId)
      .then((p) => {
        if (!active) return;
        if (p === null) {
          setGate("redirecting");
          window.location.replace("/onboarding");
        } else {
          setPortfolio(p);
          setGate("pass");
        }
      })
      // A non-404 failure must NOT redirect — render the dashboard, which shows
      // its own error state (with a "Set up your portfolio →" link as a backup).
      .catch(() => active && setGate("pass"));
    return () => {
      active = false;
    };
  }, [userId]);

  if (gate !== "pass") {
    return (
      <main className="flex min-h-screen items-center justify-center bg-backdrop">
        <p className="text-sm text-faint">Loading…</p>
      </main>
    );
  }
  return (
    <GatePortfolioContext.Provider value={portfolio}>
      {children}
    </GatePortfolioContext.Provider>
  );
}
