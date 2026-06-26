"use client";

/**
 * RiskProfileSelector (V27) — the three-pill risk chooser, extracted from the
 * portfolio editor so the editor and the onboarding wizard share one control.
 */

import type { RiskProfile } from "@/lib/types";

const RISK_PROFILES: RiskProfile[] = ["conservative", "balanced", "aggressive"];

export function RiskProfileSelector({
  value,
  onChange,
}: {
  value: RiskProfile;
  onChange: (p: RiskProfile) => void;
}) {
  return (
    <div
      role="group"
      aria-label="Risk profile"
      className="inline-flex flex-wrap rounded-[4px] border border-line p-1"
    >
      {RISK_PROFILES.map((p) => (
        <button
          key={p}
          onClick={() => onChange(p)}
          aria-pressed={value === p}
          className={`min-h-[40px] rounded-[2px] px-3 py-1.5 text-sm capitalize transition-colors ${
            value === p ? "bg-forest text-paper" : "text-muted hover:text-ink"
          }`}
        >
          {p}
        </button>
      ))}
    </div>
  );
}
