"use client";

/**
 * /onboarding — first-run wizard (V27).
 *
 * A brand-new user (no portfolio) is routed here by the dashboard's
 * OnboardingGate. Four in-page steps:
 *   1. Holdings — the shared <HoldingsImporter> (CSV / describe-in-words). Its
 *      own save creates the portfolio, then advances the wizard.
 *   2. Risk    — pick a profile; a second cheap upsert sets it (import defaults
 *      risk to "balanced", so this is what actually captures the choice).
 *   3. Delivery — optional daily digest (email / Telegram), prominent Skip.
 *   4. Finish  — generate the first report (hand off to the dashboard) or just
 *      go to the dashboard.
 *
 * Loop-safety: this page redirects to "/" when a portfolio already exists; the
 * dashboard redirects here only when one doesn't. Mutually exclusive — no loop.
 */

import { useEffect, useRef, useState } from "react";
import {
  getPortfolioOrNull,
  upsertPortfolio,
  getDeliveryPreferences,
  putDeliveryPreferences,
  connectTelegram,
} from "@/lib/api";
import { HoldingsImporter } from "@/components/HoldingsImporter";
import { RiskProfileSelector } from "@/components/RiskProfileSelector";
import { useUserId } from "@/lib/useUserId";
import type {
  DeliveryPreferenceInput,
  DeliveryPreferencesView,
  RiskProfile,
} from "@/lib/types";

type Step = 1 | 2 | 3 | 4;
const STEP_LABELS = ["Holdings", "Risk", "Delivery", "Done"];

function StepProgress({ step }: { step: Step }) {
  return (
    <div className="mb-8">
      <p className="mb-2 text-xs uppercase tracking-[0.12em] text-faint">
        Step {step} of 4 · {STEP_LABELS[step - 1]}
      </p>
      <div className="flex gap-1.5">
        {[1, 2, 3, 4].map((n) => (
          <div
            key={n}
            className={`h-1 flex-1 rounded-full ${n <= step ? "bg-forest" : "bg-inset"}`}
          />
        ))}
      </div>
    </div>
  );
}

export default function OnboardingPage() {
  const { userId } = useUserId();
  const [gate, setGate] = useState<"checking" | "ready" | "redirecting">("checking");
  const [step, setStep] = useState<Step>(1);
  const checked = useRef(false);

  // Mount guard: if a portfolio already exists (returning user, bookmark, or a
  // second tab), bounce to the dashboard. Only a clean null lets onboarding run.
  useEffect(() => {
    if (!userId || checked.current) return;
    checked.current = true;
    let active = true;
    getPortfolioOrNull(userId)
      .then((p) => {
        if (!active) return;
        if (p) {
          setGate("redirecting");
          window.location.replace("/");
        } else {
          setGate("ready");
        }
      })
      // A transient error shouldn't trap a new user — let them proceed; the
      // importer's own save still reads the portfolio safely.
      .catch(() => active && setGate("ready"));
    return () => {
      active = false;
    };
  }, [userId]);

  if (gate !== "ready") {
    return (
      <main className="flex min-h-screen items-center justify-center bg-backdrop">
        <p className="text-sm text-faint">Loading…</p>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-backdrop text-ink">
      <div className="mx-auto max-w-2xl px-4 py-10 sm:px-6">
        <h1 className="font-serif text-3xl font-medium tracking-[-0.02em] sm:text-4xl">
          Welcome to PortfolioPilot
        </h1>
        <p className="mb-8 mt-1 text-sm text-muted">
          Let&apos;s set up your portfolio and run your first report.
        </p>

        <StepProgress step={step} />

        {step === 1 && (
          <section className="space-y-4">
            <div>
              <h2 className="font-serif text-lg font-medium text-ink">
                Add your holdings
              </h2>
              <p className="mt-1 text-sm text-muted">
                Paste a CSV from your broker, or just describe what you own in
                plain words — e.g. “10 Apple, 0.5 BTC, 1000 Teva”.
              </p>
            </div>
            <HoldingsImporter userId={userId} onSaved={() => setStep(2)} />
          </section>
        )}

        {step === 2 && <RiskStep userId={userId} onBack={() => setStep(1)} onDone={() => setStep(3)} />}

        {step === 3 && (
          <DeliveryStep userId={userId} onBack={() => setStep(2)} onDone={() => setStep(4)} />
        )}

        {step === 4 && <FinishStep />}
      </div>
    </main>
  );
}

// ─── Step 2: Risk ────────────────────────────────────────────────────────────

function RiskStep({
  userId,
  onBack,
  onDone,
}: {
  userId: string | null;
  onBack: () => void;
  onDone: () => void;
}) {
  const [risk, setRisk] = useState<RiskProfile>("balanced");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleContinue() {
    if (!userId) return;
    setSaving(true);
    setError(null);
    // Re-read the just-saved portfolio and re-upsert with the chosen risk,
    // preserving holdings. Abort on a read failure so we never wipe them.
    let current;
    try {
      current = await getPortfolioOrNull(userId);
    } catch {
      setError("Couldn't read your portfolio — please try again.");
      setSaving(false);
      return;
    }
    if (!current) {
      setError("Your portfolio wasn't found — go back and add holdings.");
      setSaving(false);
      return;
    }
    try {
      await upsertPortfolio({
        user_id: userId,
        assets: current.assets,
        cost_basis: current.cost_basis ?? {},
        risk_profile: risk,
      });
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save.");
      setSaving(false);
    }
  }

  return (
    <section className="space-y-5">
      <div>
        <h2 className="font-serif text-lg font-medium text-ink">
          Pick your risk profile
        </h2>
        <p className="mt-1 text-sm text-muted">
          This shapes how the analysis weighs concentration and volatility. You
          can change it anytime.
        </p>
      </div>
      <RiskProfileSelector value={risk} onChange={setRisk} />
      <div className="flex items-center gap-4">
        <button
          onClick={handleContinue}
          disabled={saving}
          className="min-h-[40px] rounded-[2px] bg-forest px-4 py-2 font-medium text-paper transition-colors hover:bg-forest-deep disabled:opacity-50"
        >
          {saving ? "Saving…" : "Continue"}
        </button>
        <button
          onClick={onBack}
          className="text-sm text-label transition-colors hover:text-ink"
        >
          ← Back
        </button>
        {error && <span className="text-sm text-terracotta">{error}</span>}
      </div>
    </section>
  );
}

// ─── Step 3: Delivery (optional) ─────────────────────────────────────────────

function DeliveryStep({
  userId,
  onBack,
  onDone,
}: {
  userId: string | null;
  onBack: () => void;
  onDone: () => void;
}) {
  const [view, setView] = useState<DeliveryPreferencesView | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [emailOn, setEmailOn] = useState(false);
  const [telegramOn, setTelegramOn] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!userId) return;
    let active = true;
    getDeliveryPreferences(userId)
      .then((v) => active && setView(v))
      .catch(() => active && setLoadError(true));
    return () => {
      active = false;
    };
  }, [userId]);

  async function handleConnect() {
    if (!userId) return;
    setConnecting(true);
    setConnectError(null);
    try {
      await connectTelegram(userId);
      setView((v) => (v ? { ...v, telegram_connected: true } : v));
      setTelegramOn(true);
    } catch (e) {
      setConnectError(e instanceof Error ? e.message : "Couldn't connect.");
    } finally {
      setConnecting(false);
    }
  }

  async function handleSave() {
    if (!userId) return;
    // Nothing selected → behave like Skip (the backend rejects an enabled record
    // with both channels off, so we simply don't PUT).
    if (!emailOn && !telegramOn) {
      onDone();
      return;
    }
    setSaving(true);
    setError(null);
    const tz =
      (typeof Intl !== "undefined" &&
        Intl.DateTimeFormat().resolvedOptions().timeZone) ||
      "Asia/Jerusalem";
    const payload: DeliveryPreferenceInput = {
      deliver_telegram: telegramOn,
      deliver_email: emailOn,
      cadence: "daily",
      interval_days: null,
      weekday: null,
      send_time_local: "08:00",
      timezone: tz,
      enabled: true,
      digest_mode: "full",
      alerts_enabled: false,
      alert_price_move_pct: null,
      alert_portfolio_move_pct: null,
      alert_concentration_pct: null,
      alert_cooldown_hours: 12,
    };
    try {
      await putDeliveryPreferences(userId, payload);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save.");
      setSaving(false);
    }
  }

  return (
    <section className="space-y-5">
      <div>
        <h2 className="font-serif text-lg font-medium text-ink">
          Get a daily digest (optional)
        </h2>
        <p className="mt-1 text-sm text-muted">
          We can send your report automatically each morning. You can fine-tune
          everything later in Settings.
        </p>
      </div>

      {loadError && (
        <p className="rounded-[3px] bg-ochre/10 px-3 py-2 text-xs text-ochre">
          Couldn&apos;t load delivery options — you can set this up later in
          Settings. Feel free to skip for now.
        </p>
      )}

      <div className="space-y-4 rounded-[4px] border border-line bg-card p-5">
        {/* Email */}
        <div className="flex items-start gap-3">
          <input
            type="checkbox"
            id="ob_email"
            checked={emailOn}
            disabled={!view?.email_set}
            onChange={(e) => setEmailOn(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded accent-[#2f5d45] cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
          />
          <div>
            <label
              htmlFor="ob_email"
              className={`text-sm leading-none ${view?.email_set ? "text-ink" : "text-faint"}`}
            >
              Email me a daily digest at 8:00
            </label>
            {view && !view.email_set && (
              <p className="mt-1 text-xs text-ochre">
                No email on file — you can add one and set this up later in Settings.
              </p>
            )}
          </div>
        </div>

        {/* Telegram */}
        <div className="flex items-start gap-3">
          <input
            type="checkbox"
            id="ob_telegram"
            checked={telegramOn}
            disabled={!view?.telegram_connected}
            onChange={(e) => setTelegramOn(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded accent-[#2f5d45] cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
          />
          <div className="flex-1">
            <label
              htmlFor="ob_telegram"
              className={`text-sm leading-none ${view?.telegram_connected ? "text-ink" : "text-faint"}`}
            >
              Send it to Telegram
            </label>
            {view && !view.telegram_connected && (
              <div className="mt-2 space-y-2">
                <p className="text-xs text-muted">
                  Message your bot first, then connect.
                </p>
                <button
                  onClick={handleConnect}
                  disabled={connecting}
                  className="rounded-[2px] border border-field bg-inset px-3 py-1.5 text-xs text-ink transition-colors hover:border-forest hover:text-forest disabled:opacity-50"
                >
                  {connecting ? "Connecting…" : "Connect Telegram"}
                </button>
                {connectError && (
                  <p className="text-xs text-terracotta">{connectError}</p>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center gap-4">
        <button
          onClick={handleSave}
          disabled={saving}
          className="min-h-[40px] rounded-[2px] bg-forest px-4 py-2 font-medium text-paper transition-colors hover:bg-forest-deep disabled:opacity-50"
        >
          {saving ? "Saving…" : emailOn || telegramOn ? "Save & continue" : "Continue"}
        </button>
        <button
          onClick={onDone}
          className="text-sm text-label transition-colors hover:text-ink"
        >
          Skip for now
        </button>
        <button
          onClick={onBack}
          className="text-sm text-label transition-colors hover:text-ink"
        >
          ← Back
        </button>
        {error && <span className="text-sm text-terracotta">{error}</span>}
      </div>
    </section>
  );
}

// ─── Step 4: Finish ──────────────────────────────────────────────────────────

function FinishStep() {
  function generate() {
    try {
      sessionStorage.setItem("pp_onboard_autostart", "1");
    } catch {
      /* ignore — the dashboard just won't auto-start */
    }
    window.location.assign("/");
  }

  return (
    <section className="space-y-5">
      <div>
        <h2 className="font-serif text-lg font-medium text-ink">You&apos;re all set</h2>
        <p className="mt-1 text-sm text-muted">
          Your portfolio is saved. Generate your first AI report now, or head to
          your dashboard.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-4">
        <button
          onClick={generate}
          className="min-h-[40px] rounded-[2px] bg-forest px-4 py-2 font-medium text-paper transition-colors hover:bg-forest-deep"
        >
          Generate my first report
        </button>
        <button
          onClick={() => window.location.assign("/")}
          className="text-sm text-label transition-colors hover:text-ink"
        >
          Go to dashboard
        </button>
      </div>
    </section>
  );
}
