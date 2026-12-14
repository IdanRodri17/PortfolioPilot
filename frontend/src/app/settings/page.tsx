"use client";

/**
 * /settings — Delivery preference configuration (V7d).
 *
 * Loads the current preference via GET /api/delivery-preferences/idan_demo,
 * lets the user configure channels + cadence + timing, and persists via PUT.
 * Telegram (V29): "Get a code" calls POST /api/telegram/link-code, the user
 * sends "/start CODE" to the bot, then Connect calls POST /api/telegram/connect,
 * which binds only the chat that sent that code. telegram_connected updates in
 * local state without a full reload.
 * Language (V29): the report language select saves at once via
 * PUT /api/users/{id}/language.
 *
 * Design: the Editorial light theme — warm paper surfaces, forest-green for
 * active/success, terracotta for errors, ochre for warnings; hairline borders,
 * via the shared @theme tokens (bg-card, border-line, text-ink, …).
 */

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  getDeliveryPreferences,
  putDeliveryPreferences,
  connectTelegram,
  getTelegramLinkCode,
  setReportLanguage,
  previewAlerts,
  previewPulseBrief,
  authHeaders,
} from "@/lib/api";
import type { TelegramLinkCode } from "@/lib/api";
import type {
  ReportLanguage,
  DeliveryPreference,
  DeliveryPreferencesView,
  DeliveryPreferenceInput,
  AlertPreview,
  PulseBriefKind,
  PulseBriefPreview,
  Cadence,
} from "@/lib/types";

import { useUserId } from "@/lib/useUserId";
import { AppNav } from "@/components/AppNav";
import { PushSettingsCard } from "@/components/PushSettingsCard";
import { WEEKDAYS_HE } from "@/lib/he";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

const TIMEZONES = [
  "Asia/Jerusalem",
  "UTC",
  "Europe/London",
  "Europe/Paris",
  "Europe/Berlin",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "Asia/Dubai",
  "Asia/Kolkata",
  "Asia/Tokyo",
  "Australia/Sydney",
];

const WEEKDAYS = WEEKDAYS_HE;

// ─── helpers ───────────────────────────────────────────────────────────────

function defaultForm(): DeliveryPreferenceInput {
  return {
    deliver_telegram: false,
    deliver_email: false,
    cadence: "daily",
    interval_days: null,
    weekday: null,
    send_time_local: "08:00",
    timezone: "Asia/Jerusalem",
    enabled: true,
    digest_mode: "pulse_brief",
    brief_weekday: 6,
    alerts_enabled: false,
    alert_price_move_pct: null,
    alert_portfolio_move_pct: null,
    alert_concentration_pct: null,
    alert_cooldown_hours: 12,
  };
}

function preferenceToForm(p: DeliveryPreference): DeliveryPreferenceInput {
  return {
    deliver_telegram: p.deliver_telegram,
    deliver_email: p.deliver_email,
    cadence: p.cadence,
    interval_days: p.interval_days,
    weekday: p.weekday,
    // backend stores "HH:MM:SS"; <input type="time"> wants "HH:MM"
    send_time_local: p.send_time_local.slice(0, 5),
    timezone: p.timezone,
    enabled: p.enabled,
    digest_mode: p.digest_mode,
    brief_weekday: p.brief_weekday ?? 6,
    alerts_enabled: p.alerts_enabled,
    alert_price_move_pct: p.alert_price_move_pct,
    alert_portfolio_move_pct: p.alert_portfolio_move_pct,
    alert_concentration_pct: p.alert_concentration_pct,
    alert_cooldown_hours: p.alert_cooldown_hours,
  };
}

// Default thresholds applied when a rule's checkbox is first ticked.
const ALERT_DEFAULTS = {
  alert_price_move_pct: 5,
  alert_portfolio_move_pct: 5,
  alert_concentration_pct: 40,
} as const;

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// ─── component ─────────────────────────────────────────────────────────────

export default function SettingsPage() {
  const { userId } = useUserId();
  const [view, setView] = useState<DeliveryPreferencesView | null>(null);
  const [form, setForm] = useState<DeliveryPreferenceInput>(defaultForm());
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [runningNow, setRunningNow] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [preview, setPreview] = useState<AlertPreview | null>(null);
  const [pulsePreviewing, setPulsePreviewing] = useState<PulseBriefKind | null>(null);
  const [pulsePreview, setPulsePreview] = useState<
    PulseBriefPreview | { error: string } | null
  >(null);
  const [saveMsg, setSaveMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [connectError, setConnectError] = useState<string | null>(null);
  const [linkCode, setLinkCode] = useState<TelegramLinkCode | null>(null);
  const [gettingCode, setGettingCode] = useState(false);
  const [languageMsg, setLanguageMsg] = useState<{ ok: boolean; text: string } | null>(
    null,
  );
  const [runNowMsg, setRunNowMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!userId) return; // wait for the session to resolve
    getDeliveryPreferences(userId)
      .then((v) => {
        setView(v);
        if (v.preference) setForm(preferenceToForm(v.preference));
      })
      .catch((e) => console.error("Failed to load delivery preferences:", e))
      .finally(() => setLoading(false));
  }, [userId]);

  function patch<K extends keyof DeliveryPreferenceInput>(
    key: K,
    value: DeliveryPreferenceInput[K],
  ) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  // Tick/untick an alert rule: ticking restores its default threshold, unticking
  // sets it to null (off). The number input edits the value while ticked.
  function toggleRule(
    key: keyof typeof ALERT_DEFAULTS,
    on: boolean,
  ) {
    patch(key, on ? ALERT_DEFAULTS[key] : null);
    setPreview(null);
  }

  async function handlePreview() {
    setPreviewing(true);
    setPreview(null);
    try {
      setPreview(await previewAlerts(userId!));
    } catch (e) {
      setPreview({ alerts: [], skipped: errMsg(e) });
    } finally {
      setPreviewing(false);
    }
  }

  async function handlePreviewPulseBrief(kind: PulseBriefKind) {
    setPulsePreviewing(kind);
    setPulsePreview(null);
    try {
      setPulsePreview(await previewPulseBrief(userId!, kind));
    } catch (e) {
      setPulsePreview({ error: errMsg(e) });
    } finally {
      setPulsePreviewing(null);
    }
  }

  function handleCadenceChange(newCadence: Cadence) {
    setForm((f) => ({
      ...f,
      cadence: newCadence,
      interval_days: newCadence === "every_n_days" ? (f.interval_days ?? 2) : null,
      weekday: newCadence === "weekly" ? (f.weekday ?? 0) : null,
    }));
  }

  async function handleSave() {
    setSaving(true);
    setSaveMsg(null);
    try {
      const saved = await putDeliveryPreferences(userId!, form);
      setView((v) => (v ? { ...v, preference: saved } : v));
      setSaveMsg({ ok: true, text: "ההגדרות נשמרו" });
      setTimeout(() => setSaveMsg(null), 3000);
    } catch (e) {
      setSaveMsg({ ok: false, text: errMsg(e) });
    } finally {
      setSaving(false);
    }
  }

  async function handleGetCode() {
    setGettingCode(true);
    setConnectError(null);
    try {
      setLinkCode(await getTelegramLinkCode(userId!));
    } catch (e) {
      setConnectError(errMsg(e));
    } finally {
      setGettingCode(false);
    }
  }

  async function handleConnect() {
    setConnecting(true);
    setConnectError(null);
    try {
      await connectTelegram(userId!);
      setLinkCode(null);
      setView((v) => (v ? { ...v, telegram_connected: true } : v));
    } catch (e) {
      setConnectError(errMsg(e));
    } finally {
      setConnecting(false);
    }
  }

  async function handleLanguageChange(language: ReportLanguage) {
    const previous = view?.language ?? "en";
    setView((v) => (v ? { ...v, language } : v));
    setLanguageMsg(null);
    try {
      await setReportLanguage(userId!, language);
      setLanguageMsg({ ok: true, text: "נשמר" });
      setTimeout(() => setLanguageMsg(null), 3000);
    } catch (e) {
      setView((v) => (v ? { ...v, language: previous } : v));
      setLanguageMsg({ ok: false, text: errMsg(e) });
    }
  }

  async function handleRunNow() {
    setRunningNow(true);
    setRunNowMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/deliveries/run-now/${userId}`, {
        method: "POST",
        headers: await authHeaders(),
      });
      const data = await res.json();
      const channels = (data.channels ?? {}) as Record<string, string>;
      const parts = Object.entries(channels).map(([ch, s]) => `${ch}: ${s}`);
      setRunNowMsg(parts.length ? parts.join(" · ") : "לא הופעל אף ערוץ");
    } catch (e) {
      setRunNowMsg("שגיאה: " + errMsg(e));
    } finally {
      setRunningNow(false);
      setTimeout(() => setRunNowMsg(null), 6000);
    }
  }

  // ─── loading ─────────────────────────────────────────────────────────────

  if (loading) {
    return (
      <main className="min-h-screen bg-backdrop flex items-center justify-center">
        <p className="text-faint text-sm animate-pulse">טוען הגדרות…</p>
      </main>
    );
  }

  // ─── render ──────────────────────────────────────────────────────────────

  return (
    <main className="min-h-screen bg-backdrop text-ink">
      <div className="mx-auto max-w-2xl px-4 sm:px-6 py-10 sm:py-12">

        {/* Header */}
        <div className="mb-8">
          <AppNav />
          <h1 className="mt-3 font-serif font-medium tracking-[-0.02em] text-3xl sm:text-4xl">
            הגדרות
          </h1>
          <p className="mt-1 text-sm text-muted">
            מתי ואיך לשלוח לכם עדכונים, ובאיזו שפה.{" "}
            <Link href="/memory" className="text-forest hover:text-forest-deep">
              מה אני זוכר עליכם
            </Link>
          </p>
        </div>

        <div className="space-y-4">

          {/* ── 1. Enabled toggle ─────────────────────────────────────── */}
          <section className="rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60">
            <div className="flex items-center justify-between gap-4">
              <div>
                <p className="text-sm font-medium">
                  {form.enabled ? "שליחה אוטומטית פעילה" : "שליחה אוטומטית מושהית"}
                </p>
                <p className="mt-0.5 text-xs text-muted">
                  {form.enabled
                    ? "העדכונים יישלחו לבד לפי הלוח שקבעתם."
                    : "השליחה האוטומטית מושהית. עדיין אפשר לשלוח ידנית."}
                </p>
              </div>
              <button
                onClick={() => patch("enabled", !form.enabled)}
                className={[
                  "relative inline-flex h-6 w-11 shrink-0 rounded-full border-2 border-transparent",
                  "transition-colors duration-200 focus:outline-none",
                  form.enabled ? "bg-forest" : "bg-inset",
                ].join(" ")}
                role="switch"
                aria-checked={form.enabled}
              >
                <span
                  className={[
                    "pointer-events-none inline-block h-5 w-5 rounded-full bg-paper shadow",
                    "transition duration-200",
                    form.enabled ? "translate-x-5 rtl:-translate-x-5" : "translate-x-0",
                  ].join(" ")}
                />
              </button>
            </div>
          </section>

          {/* ── V51: notifications on this device ─────────────────────── */}
          <PushSettingsCard />

          {/* ── 2. Channels ───────────────────────────────────────────── */}
          <section className="rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60">
            <h2 className="mb-4 font-serif text-base font-semibold text-ink">
              ערוצים
            </h2>
            <div className="space-y-5">

              {/* Email */}
              <div className="flex items-start gap-3">
                <input
                  type="checkbox"
                  id="deliver_email"
                  checked={form.deliver_email}
                  disabled={!view?.email_set}
                  onChange={(e) => patch("deliver_email", e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded
                    disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                />
                <div>
                  <label
                    htmlFor="deliver_email"
                    className={`text-sm leading-none ${view?.email_set ? "text-ink" : "text-faint cursor-not-allowed"}`}
                  >
                    אימייל
                  </label>
                  {!view?.email_set && (
                    <p className="mt-1 text-xs text-ochre">
                      אין כתובת אימייל בחשבון. צריך להוסיף אחת קודם.
                    </p>
                  )}
                </div>
              </div>

              {/* Telegram */}
              <div className="flex items-start gap-3">
                <input
                  type="checkbox"
                  id="deliver_telegram"
                  checked={form.deliver_telegram}
                  disabled={!view?.telegram_connected}
                  onChange={(e) => patch("deliver_telegram", e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded
                    disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                />
                <div className="flex-1">
                  <label
                    htmlFor="deliver_telegram"
                    className={`text-sm leading-none ${view?.telegram_connected ? "text-ink" : "text-faint cursor-not-allowed"}`}
                  >
                    Telegram
                  </label>
                  {view?.telegram_connected ? (
                    <p className="mt-1 text-xs text-forest">הבוט מחובר ✓</p>
                  ) : (
                    <div className="mt-2 space-y-2">
                      {linkCode === null ? (
                        <>
                          <p className="text-xs text-muted">
                            מקבלים קוד חד-פעמי, שולחים אותו לבוט, ואז מחברים.
                          </p>
                          <button
                            onClick={handleGetCode}
                            disabled={gettingCode}
                            className="text-xs px-3 py-1.5 rounded-lg bg-inset
                              border border-field text-ink
                              hover:border-forest hover:text-forest
                              transition-colors disabled:opacity-50"
                          >
                            {gettingCode ? "מביא קוד…" : "קבלת קוד"}
                          </button>
                        </>
                      ) : (
                        <>
                          <p className="text-xs text-muted">
                            שלחו את זה לבוט בטלגרם
                            {linkCode.bot_link ? (
                              <>
                                {" "}(או{" "}
                                <a
                                  href={linkCode.bot_link}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="text-forest underline"
                                >
                                  פתחו את הבוט
                                </a>
                                )
                              </>
                            ) : null}
                            , ואז לחצו “חיבור טלגרם”. הקוד עובד פעם אחת, למשך 10 דקות.
                          </p>
                          <code className="inline-block rounded-lg bg-inset px-2 py-1 text-sm text-ink">
                            /start {linkCode.code}
                          </code>
                          <div className="flex gap-2">
                            <button
                              onClick={handleConnect}
                              disabled={connecting}
                              className="text-xs px-3 py-1.5 rounded-lg bg-inset
                                border border-field text-ink
                                hover:border-forest hover:text-forest
                                transition-colors disabled:opacity-50"
                            >
                              {connecting ? "מחבר…" : "חיבור טלגרם"}
                            </button>
                            <button
                              onClick={handleGetCode}
                              disabled={gettingCode}
                              className="text-xs px-3 py-1.5 text-muted hover:text-ink
                                transition-colors disabled:opacity-50"
                            >
                              קוד חדש
                            </button>
                          </div>
                        </>
                      )}
                      {connectError && (
                        <p className="text-xs text-terracotta">{connectError}</p>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </section>

          {/* ── 2b. Language (V29) ─────────────────────────────────────── */}
          <section className="rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60">
            <h2 className="mb-4 font-serif text-base font-semibold text-ink">
              שפה
            </h2>
            <label htmlFor="report_language" className="block text-xs text-label mb-1.5">
              שפת הדוחות וההודעות
            </label>
            <select
              id="report_language"
              value={view?.language ?? "en"}
              onChange={(e) => handleLanguageChange(e.target.value as ReportLanguage)}
              className="w-full rounded-xl bg-card border border-field
                px-3 py-2 text-sm text-ink
                focus:outline-none focus:border-forest transition-colors"
            >
              <option value="en">אנגלית</option>
              <option value="he">עברית</option>
            </select>
            <p className="mt-1.5 text-xs text-muted">
              חל מהדוח הבא. סימולים ומספרים נשארים כמו שהם.
            </p>
            {languageMsg && (
              <p
                className={`mt-1 text-xs ${languageMsg.ok ? "text-forest" : "text-terracotta"}`}
              >
                {languageMsg.text}
              </p>
            )}
          </section>

          {/* ── 3. Timing (only when schedule is active) ──────────────── */}
          {form.enabled && (
            <section className="rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60">
              <h2 className="mb-4 font-serif text-base font-semibold text-ink">
                תזמון
              </h2>
              <div className="space-y-4">

                {/* Cadence */}
                <div>
                  <label className="block text-xs text-label mb-1.5">
                    תדירות
                  </label>
                  <select
                    value={form.cadence}
                    onChange={(e) => handleCadenceChange(e.target.value as Cadence)}
                    className="w-full rounded-xl bg-card border border-field
                      px-3 py-2 text-sm text-ink
                      focus:outline-none focus:border-forest transition-colors"
                  >
                    <option value="daily">כל יום</option>
                    <option value="every_n_days">כל כמה ימים</option>
                    <option value="weekly">פעם בשבוע</option>
                  </select>
                </div>

                {/* Every N days → interval_days */}
                {form.cadence === "every_n_days" && (
                  <div>
                    <label className="block text-xs text-label mb-1.5">
                      כל כמה ימים לשלוח?
                    </label>
                    <input
                      type="number"
                      min={2}
                      value={form.interval_days ?? 2}
                      onChange={(e) =>
                        patch("interval_days", Math.max(2, parseInt(e.target.value) || 2))
                      }
                      className="w-24 rounded-xl bg-card border border-field
                        px-3 py-2 text-sm text-ink
                        focus:outline-none focus:border-forest transition-colors"
                    />
                  </div>
                )}

                {/* Weekly → weekday */}
                {form.cadence === "weekly" && (
                  <div>
                    <label className="block text-xs text-label mb-1.5">
                      יום בשבוע
                    </label>
                    <select
                      value={form.weekday ?? 0}
                      onChange={(e) => patch("weekday", parseInt(e.target.value))}
                      className="w-full rounded-xl bg-card border border-field
                        px-3 py-2 text-sm text-ink
                        focus:outline-none focus:border-forest transition-colors"
                    >
                      {WEEKDAYS.map((d, i) => (
                        <option key={d} value={i}>
                          {d}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {/* Send time */}
                <div>
                  <label className="block text-xs text-label mb-1.5">
                    שעת שליחה
                  </label>
                  <input
                    type="time"
                    value={form.send_time_local}
                    onChange={(e) => patch("send_time_local", e.target.value)}
                    className="rounded-xl bg-card border border-field
                      px-3 py-2 text-sm text-ink
                      focus:outline-none focus:border-forest transition-colors"
                  />
                </div>

                {/* Timezone */}
                <div>
                  <label className="block text-xs text-label mb-1.5">
                    אזור זמן
                  </label>
                  <select
                    value={form.timezone}
                    onChange={(e) => patch("timezone", e.target.value)}
                    className="w-full rounded-xl bg-card border border-field
                      px-3 py-2 text-sm text-ink
                      focus:outline-none focus:border-forest transition-colors"
                  >
                    {TIMEZONES.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </section>
          )}

          {/* ── 3b. Delivery content (V23) ────────────────────────────── */}
          {form.enabled && (
            <section className="rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60">
              <h2 className="mb-1 font-serif text-base font-semibold text-ink">
                מה לשלוח
              </h2>
              <p className="mb-4 text-xs text-faint">
                מה יהיה בכל הודעה מתוזמנת.
              </p>
              {(form.digest_mode === "full" || form.digest_mode === "changes_only") && (
                <p className="mb-3 rounded-xl bg-wash-neg px-3 py-2 text-xs text-terracotta">
                  אתם על מצב ישן (
                  {form.digest_mode === "full" ? "דוח מלא" : "רק שינויים"}) שכבר לא קיים.
                  בחרו אחד מהמצבים למטה ושמרו.
                </p>
              )}
              <div className="grid gap-2 sm:grid-cols-2">
                {(
                  [
                    {
                      v: "pulse_brief",
                      t: "עדכון יומי קצר + סיכום שבועי",
                      d: "הודעה קצרה בימי מסחר, סיכום מלא יותר פעם בשבוע, וסיכום חודשי ב-1 לחודש.",
                    },
                    {
                      v: "monthly",
                      t: "רק סיכום חודשי",
                      d: "הודעה אחת ב-1 לחודש: איך היה החודש בתיק ובכסף של הבית.",
                    },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.v}
                    onClick={() => {
                      patch("digest_mode", opt.v);
                      setPulsePreview(null);
                    }}
                    className={`rounded-2xl border p-3 text-start transition-colors ${
                      form.digest_mode === opt.v
                        ? "border-forest bg-wash-pos"
                        : "border-line bg-paper hover:bg-inset"
                    }`}
                  >
                    <p className="text-sm font-medium text-ink">{opt.t}</p>
                    <p className="mt-0.5 text-xs text-muted">{opt.d}</p>
                  </button>
                ))}
              </div>

              {form.digest_mode === "pulse_brief" && (
                <div className="mt-4 space-y-3 border-t border-line pt-4">
                  <p className="text-xs text-muted">
                    העדכון היומי יוצא משלישי עד שבת בשעה שבחרתם (אחרי כל יום מסחר בארה״ב;
                    ביום שקט לא נשלח כלום). ביום שתבחרו נשלח במקומו סיכום שבועי, וב-1 לחודש
                    נשלח במקום שניהם סיכום חודשי. במצב הזה התדירות שלמעלה לא משנה.
                  </p>
                  <label className="flex items-center gap-2 text-sm text-ink">
                    הסיכום השבועי ביום
                    <select
                      value={form.brief_weekday ?? 6}
                      onChange={(e) => patch("brief_weekday", parseInt(e.target.value))}
                      className="rounded-lg border border-line bg-paper px-2 py-1 text-sm"
                    >
                      {WEEKDAYS.map((d, i) => (
                        <option key={d} value={i}>
                          {d}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="flex gap-2">
                    {(["pulse", "brief", "monthly"] as const).map((k) => (
                      <button
                        key={k}
                        onClick={() => handlePreviewPulseBrief(k)}
                        disabled={pulsePreviewing !== null}
                        className="rounded-lg border border-line px-3 py-1.5 text-xs text-muted transition-colors hover:border-forest hover:text-forest disabled:opacity-50"
                      >
                        {pulsePreviewing === k
                          ? "מכין…"
                          : k === "pulse"
                            ? "איך ייראה העדכון היומי"
                            : k === "brief"
                              ? "איך ייראה הסיכום השבועי"
                              : "איך ייראה הסיכום החודשי"}
                      </button>
                    ))}
                  </div>
                  {pulsePreview &&
                    ("error" in pulsePreview ? (
                      <p className="text-sm text-terracotta">{pulsePreview.error}</p>
                    ) : (
                      <pre
                        dir="auto"
                        className="whitespace-pre-wrap rounded-2xl bg-inset p-3 font-sans text-sm text-ink"
                      >
                        {pulsePreview.text}
                      </pre>
                    ))}
                </div>
              )}

              {form.digest_mode === "monthly" && (
                <div className="mt-4 space-y-3 border-t border-line pt-4">
                  <p className="text-xs text-muted">
                    הודעה אחת ב-1 לכל חודש בשעה שבחרתם: איך התיק עשה בחודש (גם בשקלים),
                    כמה כסף יש לבית בסך הכל, ומה מתקרב. במצב הזה התדירות שלמעלה לא משנה.
                  </p>
                  <button
                    onClick={() => handlePreviewPulseBrief("monthly")}
                    disabled={pulsePreviewing !== null}
                    className="rounded-lg border border-line px-3 py-1.5 text-xs text-muted transition-colors hover:border-forest hover:text-forest disabled:opacity-50"
                  >
                    {pulsePreviewing === "monthly" ? "מכין…" : "איך ייראה הסיכום החודשי"}
                  </button>
                  {pulsePreview &&
                    ("error" in pulsePreview ? (
                      <p className="text-sm text-terracotta">{pulsePreview.error}</p>
                    ) : (
                      <pre
                        dir="auto"
                        className="whitespace-pre-wrap rounded-2xl bg-inset p-3 font-sans text-sm text-ink"
                      >
                        {pulsePreview.text}
                      </pre>
                    ))}
                </div>
              )}
            </section>
          )}

          {/* ── 4. Threshold alerts (V18) ─────────────────────────────── */}
          <section className="rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60">
            <div className="mb-4 flex items-center justify-between gap-4">
              <div>
                <h2 className="font-serif text-base font-semibold text-ink">
                  התראות
                </h2>
                <p className="mt-1 text-xs text-muted">
                  הודעה כשקורה משהו, גם מחוץ ללוח הקבוע. כל כלל כבוי עד שמדליקים
                  אותו.
                </p>
              </div>
              <button
                onClick={() => patch("alerts_enabled", !form.alerts_enabled)}
                className={[
                  "relative inline-flex h-6 w-11 shrink-0 rounded-full border-2 border-transparent",
                  "transition-colors duration-200 focus:outline-none",
                  form.alerts_enabled ? "bg-forest" : "bg-inset",
                ].join(" ")}
                role="switch"
                aria-checked={form.alerts_enabled}
                aria-label="הפעלת התראות"
              >
                <span
                  className={[
                    "pointer-events-none inline-block h-5 w-5 rounded-full bg-paper shadow",
                    "transition duration-200",
                    form.alerts_enabled ? "translate-x-5 rtl:-translate-x-5" : "translate-x-0",
                  ].join(" ")}
                />
              </button>
            </div>

            {form.alerts_enabled && !form.deliver_telegram && !form.deliver_email && (
              <p className="mb-4 rounded-xl bg-ochre/10 px-3 py-2 text-xs text-ochre">
                צריך להדליק ערוץ למעלה (אימייל או טלגרם). ההתראות נשלחות באותם ערוצים
                כמו העדכונים.
              </p>
            )}

            <div className="space-y-3">
              {/* Price move (per holding) */}
              <div className="flex items-center gap-3">
                <input
                  type="checkbox"
                  id="rule_price"
                  checked={form.alert_price_move_pct != null}
                  onChange={(e) => toggleRule("alert_price_move_pct", e.target.checked)}
                  className="h-4 w-4 rounded cursor-pointer"
                />
                <label htmlFor="rule_price" className="flex-1 text-sm text-ink">
                  נכס כלשהו זז ביותר מ-
                </label>
                <input
                  type="number"
                  min={0.1}
                  step={0.1}
                  value={form.alert_price_move_pct ?? ""}
                  disabled={form.alert_price_move_pct == null}
                  onChange={(e) => {
                    patch("alert_price_move_pct", parseFloat(e.target.value) || 0);
                    setPreview(null);
                  }}
                  className="w-20 rounded-xl bg-card border border-field px-2.5 py-1.5
                    text-sm text-ink text-end focus:outline-none focus:border-forest
                    disabled:opacity-40 disabled:cursor-not-allowed"
                />
                <span className="w-24 text-xs text-faint">% ב-24 שעות</span>
              </div>

              {/* Portfolio total move */}
              <div className="flex items-center gap-3">
                <input
                  type="checkbox"
                  id="rule_portfolio"
                  checked={form.alert_portfolio_move_pct != null}
                  onChange={(e) => toggleRule("alert_portfolio_move_pct", e.target.checked)}
                  className="h-4 w-4 rounded cursor-pointer"
                />
                <label htmlFor="rule_portfolio" className="flex-1 text-sm text-ink">
                  התיק כולו זז ביותר מ-
                </label>
                <input
                  type="number"
                  min={0.1}
                  step={0.1}
                  value={form.alert_portfolio_move_pct ?? ""}
                  disabled={form.alert_portfolio_move_pct == null}
                  onChange={(e) => {
                    patch("alert_portfolio_move_pct", parseFloat(e.target.value) || 0);
                    setPreview(null);
                  }}
                  className="w-20 rounded-xl bg-card border border-field px-2.5 py-1.5
                    text-sm text-ink text-end focus:outline-none focus:border-forest
                    disabled:opacity-40 disabled:cursor-not-allowed"
                />
                <span className="w-24 text-xs text-faint">% ב-24 שעות</span>
              </div>

              {/* Concentration */}
              <div className="flex items-center gap-3">
                <input
                  type="checkbox"
                  id="rule_conc"
                  checked={form.alert_concentration_pct != null}
                  onChange={(e) => toggleRule("alert_concentration_pct", e.target.checked)}
                  className="h-4 w-4 rounded cursor-pointer"
                />
                <label htmlFor="rule_conc" className="flex-1 text-sm text-ink">
                  נכס כלשהו עולה על
                </label>
                <input
                  type="number"
                  min={1}
                  max={100}
                  step={1}
                  value={form.alert_concentration_pct ?? ""}
                  disabled={form.alert_concentration_pct == null}
                  onChange={(e) => {
                    patch(
                      "alert_concentration_pct",
                      Math.min(100, parseFloat(e.target.value) || 0),
                    );
                    setPreview(null);
                  }}
                  className="w-20 rounded-xl bg-card border border-field px-2.5 py-1.5
                    text-sm text-ink text-end focus:outline-none focus:border-forest
                    disabled:opacity-40 disabled:cursor-not-allowed"
                />
                <span className="w-24 text-xs text-faint">% מהתיק</span>
              </div>

              {/* Cooldown */}
              <div className="flex items-center gap-3 border-t border-line pt-3">
                <label htmlFor="cooldown" className="flex-1 text-sm text-muted">
                  לא לחזור על אותה התראה במשך
                </label>
                <input
                  id="cooldown"
                  type="number"
                  min={1}
                  max={168}
                  value={form.alert_cooldown_hours}
                  onChange={(e) =>
                    patch(
                      "alert_cooldown_hours",
                      Math.min(168, Math.max(1, parseInt(e.target.value) || 1)),
                    )
                  }
                  className="w-20 rounded-xl bg-card border border-field px-2.5 py-1.5
                    text-sm text-ink text-end focus:outline-none focus:border-forest"
                />
                <span className="w-24 text-xs text-faint">שעות</span>
              </div>
            </div>

            {/* Preview */}
            <div className="mt-4 border-t border-line pt-4">
              <div className="flex items-center gap-3">
                <button
                  onClick={handlePreview}
                  disabled={previewing}
                  className="text-xs px-3 py-1.5 rounded-lg bg-inset border border-field
                    text-ink hover:border-forest hover:text-forest
                    transition-colors disabled:opacity-50"
                >
                  {previewing ? "בודק…" : "בדיקה עכשיו"}
                </button>
                <span className="text-xs text-muted">
                  בדיקה מול מחירים עדכניים לפי הכללים <em>השמורים</em>. לא נשלח כלום.
                </span>
              </div>

              {preview && (
                <div className="mt-3 text-sm">
                  {preview.skipped ? (
                    <p className="text-muted">
                      {preview.skipped === "no alert rules set"
                        ? "אין כלל דולק. סמנו כלל, שמרו, ובדקו שוב."
                        : preview.skipped}
                    </p>
                  ) : preview.alerts.length === 0 ? (
                    <p className="text-forest">
                      ✓ כרגע לא הייתה יוצאת אף התראה.
                    </p>
                  ) : (
                    <ul className="space-y-1.5">
                      {preview.alerts.map((a, i) => (
                        <li
                          key={i}
                          className="rounded-xl bg-ochre/10 px-3 py-2 text-ochre"
                        >
                          {a}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          </section>

          {/* ── 5. Action row ─────────────────────────────────────────── */}
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <button
              onClick={handleSave}
              disabled={saving}
              className="px-5 py-2 rounded-lg bg-forest hover:bg-forest-deep
                text-on-accent text-sm font-medium transition-colors disabled:opacity-50"
            >
              {saving ? "שומר…" : "שמירת ההגדרות"}
            </button>

            <button
              onClick={handleRunNow}
              disabled={runningNow}
              className="px-4 py-2 rounded-lg bg-inset hover:bg-chip
                border border-field text-muted text-sm
                transition-colors disabled:opacity-50"
            >
              {runningNow ? "שולח…" : "שליחה עכשיו"}
            </button>

            {saveMsg && (
              <span
                className={`text-sm ${saveMsg.ok ? "text-forest" : "text-terracotta"}`}
              >
                {saveMsg.ok ? "✓ " : "✗ "}
                {saveMsg.text}
              </span>
            )}
          </div>

          {/* Run-now result */}
          {runNowMsg && (
            <p className="text-xs text-muted bg-card rounded-xl
              px-4 py-2.5 border border-line">
              {runNowMsg}
            </p>
          )}

        </div>
      </div>
    </main>
  );
}
