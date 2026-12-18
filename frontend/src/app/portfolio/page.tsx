"use client";

/**
 * /portfolio — the portfolio editor page.
 *
 * In the App Router, this file's location (app/portfolio/page.tsx) defines
 * the route. It loads the current portfolio via getPortfolio, lets the user
 * edit the asset map and risk profile, and persists via upsertPortfolio
 * (the V2 POST endpoint).
 *
 * Editable model: an array of {id, symbol, quantity} rows rather than the
 * raw {symbol: quantity} map. Editing a symbol in a map means mutating a
 * key, and add/remove invites key collisions mid-edit; an array with stable
 * ids sidesteps both. We convert rows -> map (validating along the way) only
 * at save time, mirroring the backend's PortfolioRequest rules: every symbol
 * non-empty and unique, every quantity > 0.
 *
 * V10b: each symbol is validated inline against GET /api/ticker/validate on a
 * short debounce, surfacing the company name + live price, blocking save on a
 * typo, and degrading gracefully (allow save) if validation itself fails.
 */

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { getPortfolio, getTaxEstimate, upsertPortfolio, validateTicker } from "@/lib/api";
import { formatMoney } from "@/lib/money";
import type { RiskProfile, TaxEstimate } from "@/lib/types";

import { useUserId } from "@/lib/useUserId";
import { AppNav } from "@/components/AppNav";
import { WatchlistCard } from "@/components/WatchlistCard";
import { RISK_LABEL } from "@/lib/he";
const RISK_PROFILES: RiskProfile[] = ["conservative", "balanced", "aggressive"];

interface Row {
  id: string;
  symbol: string;
  quantity: string; // kept as string so partial input (empty, "1.") is valid mid-edit
  buyPrice: string; // optional cost basis (native currency); "" = not tracked (V20)
  buyDate: string; // optional "YYYY-MM-DD" (V38), for the gains-tax estimate
}

type LoadState = "loading" | "ready" | "error";
type SaveState =
  | { status: "idle" | "saving" | "saved" }
  | { status: "error"; message: string };

// Per-symbol ticker validation status, keyed by normalized symbol.
type TickerStatus =
  | { state: "checking" }
  | { state: "valid"; name: string; price: number; currency: string }
  | { state: "invalid" }
  | { state: "error" }; // couldn't verify (network) — non-blocking

function rowsToPayload(rows: Row[]): {
  assets?: Record<string, number>;
  cost_basis?: Record<string, number>;
  cost_dates?: Record<string, string>;
  error?: string;
} {
  const assets: Record<string, number> = {};
  const cost_basis: Record<string, number> = {};
  const cost_dates: Record<string, string> = {};
  const today = new Date().toISOString().slice(0, 10);
  for (const r of rows) {
    const symbol = r.symbol.trim().toUpperCase();
    if (!symbol) return { error: "לכל נכס צריך סימול." };
    if (symbol in assets) return { error: `הסימול ${symbol} מופיע פעמיים.` };
    // Tolerate a comma decimal separator (common on Israeli/EU keyboards).
    const qty = Number(r.quantity.trim().replace(",", "."));
    if (!Number.isFinite(qty) || qty <= 0) {
      return { error: `הכמות של ${symbol} צריכה להיות גדולה מ-0.` };
    }
    assets[symbol] = qty;
    // Buy price is optional; when present it must be a positive number (V20).
    const bpRaw = r.buyPrice.trim().replace(",", ".");
    if (bpRaw) {
      const bp = Number(bpRaw);
      if (!Number.isFinite(bp) || bp <= 0) {
        return { error: `מחיר הקנייה של ${symbol} צריך להיות גדול מ-0.` };
      }
      cost_basis[symbol] = bp;
    }
    if (r.buyDate) {
      if (r.buyDate > today) return { error: `תאריך הקנייה של ${symbol} בעתיד.` };
      cost_dates[symbol] = r.buyDate;
    }
  }
  if (Object.keys(assets).length === 0) return { error: "צריך להוסיף לפחות נכס אחד." };
  return { assets, cost_basis, cost_dates };
}

function TickerStatusLine({ status }: { status?: TickerStatus }) {
  if (!status) return null;
  if (status.state === "checking")
    return <p className="mt-1 ps-1 text-xs text-faint">בודק…</p>;
  if (status.state === "valid")
    return (
      <p className="mt-1 ps-1 text-xs text-forest">
        {status.name} · {formatMoney(status.price, status.currency)}
      </p>
    );
  if (status.state === "invalid")
    return (
      <p className="mt-1 ps-1 text-xs text-terracotta">לא מצאתי את הסימול הזה.</p>
    );
  // network error — couldn't verify; explicitly non-blocking
  return (
    <p className="mt-1 ps-1 text-xs text-ochre">
      לא הצלחתי לבדוק כרגע. אפשר לשמור בכל זאת.
    </p>
  );
}

export default function PortfolioEditorPage() {
  const { userId } = useUserId();
  const [load, setLoad] = useState<LoadState>("loading");
  const [rows, setRows] = useState<Row[]>([]);
  const [riskProfile, setRiskProfile] = useState<RiskProfile>("balanced");
  const [save, setSave] = useState<SaveState>({ status: "idle" });
  const [validations, setValidations] = useState<Record<string, TickerStatus>>(
    {},
  );
  // Lets the debounce read the latest validations without re-arming the timer.
  // Synced in an effect (not during render) per React 19's refs rule.
  const validationsRef = useRef(validations);
  useEffect(() => {
    validationsRef.current = validations;
  }, [validations]);

  useEffect(() => {
    if (!userId) return;
    let active = true;
    getPortfolio(userId)
      .then((data) => {
        if (!active) return;
        const loaded: Row[] = Object.entries(data.assets).map(([symbol, qty]) => ({
          id: crypto.randomUUID(),
          symbol,
          quantity: String(qty),
          buyPrice:
            data.cost_basis && data.cost_basis[symbol] != null
              ? String(data.cost_basis[symbol])
              : "",
          buyDate: data.cost_dates?.[symbol] ?? "",
        }));
        // V22: the trending card's "+ Add" lands here as ?add=SYMBOL — prepend an
        // empty row for it (unless already held) so the user just fills quantity.
        const addSymbol = new URLSearchParams(window.location.search)
          .get("add")
          ?.trim()
          .toUpperCase();
        if (addSymbol && !loaded.some((r) => r.symbol.toUpperCase() === addSymbol)) {
          loaded.unshift({
            id: crypto.randomUUID(),
            symbol: addSymbol,
            quantity: "",
            buyPrice: "",
            buyDate: "",
          });
        }
        setRows(loaded);
        setRiskProfile(data.risk_profile);
        setLoad("ready");
      })
      .catch(() => active && setLoad("error"));
    return () => {
      active = false;
    };
  }, [userId]);

  // Distinct, normalized symbols currently in the editor. symbolsKey changes
  // only when the SET of symbols changes — not on a quantity keystroke — so
  // validation re-arms exactly when it should.
  const symbols = rows.map((r) => r.symbol.trim().toUpperCase()).filter(Boolean);
  const symbolsKey = [...new Set(symbols)].sort().join(",");

  // Debounced inline validation: 400ms after edits settle, validate any symbol
  // not yet looked up. One request per settled symbol, never per keystroke.
  useEffect(() => {
    const handle = setTimeout(() => {
      const known = validationsRef.current;
      const pending = [...new Set(symbols)].filter((s) => !(s in known));
      if (pending.length === 0) return;
      setValidations((v) => {
        const next = { ...v };
        for (const s of pending) next[s] = { state: "checking" };
        return next;
      });
      for (const sym of pending) {
        validateTicker(sym)
          .then((r) =>
            setValidations((v) => ({
              ...v,
              [sym]: r.found
                ? {
                    state: "valid",
                    name: r.name!,
                    price: r.price!,
                    currency: r.currency ?? "USD",
                  }
                : { state: "invalid" },
            })),
          )
          .catch(() =>
            // Fetch failure (not "not found") — degrade gracefully, allow save.
            setValidations((v) => ({ ...v, [sym]: { state: "error" } })),
          );
      }
    }, 400);
    return () => clearTimeout(handle);
    // symbols is read via closure; symbolsKey is the content-stable trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbolsKey]);

  // Any edit invalidates the previous save/error message.
  function touched() {
    setSave((s) => (s.status === "idle" ? s : { status: "idle" }));
  }

  function updateRow(
    id: string,
    field: "symbol" | "quantity" | "buyPrice" | "buyDate",
    value: string,
  ) {
    setRows((prev) =>
      prev.map((r) => (r.id === id ? { ...r, [field]: value } : r)),
    );
    touched();
  }

  function addRow() {
    setRows((prev) => [
      ...prev,
      { id: crypto.randomUUID(), symbol: "", quantity: "", buyPrice: "", buyDate: "" },
    ]);
    touched();
  }

  function removeRow(id: string) {
    setRows((prev) => prev.filter((r) => r.id !== id));
    touched();
  }

  async function handleSave() {
    const { assets, cost_basis, cost_dates, error } = rowsToPayload(rows);
    if (error) {
      setSave({ status: "error", message: error });
      return;
    }
    setSave({ status: "saving" });
    try {
      await upsertPortfolio({
        user_id: userId!,
        assets: assets!,
        cost_basis,
        cost_dates,
        risk_profile: riskProfile,
      });
      setSave({ status: "saved" });
    } catch (e) {
      setSave({ status: "error", message: String(e) });
    }
  }

  // Block save while any present symbol is a known typo. Network "error"
  // states are intentionally NOT blocking — we degrade rather than trap.
  const hasInvalidTicker = rows.some((r) => {
    const s = r.symbol.trim().toUpperCase();
    return s !== "" && validations[s]?.state === "invalid";
  });

  return (
    <main className="min-h-screen bg-backdrop text-ink">
      <div className="mx-auto max-w-2xl px-4 py-10 sm:px-6">
        <AppNav />

        <h1 className="mt-3 font-serif text-3xl font-medium tracking-[-0.02em] sm:text-4xl">
          עריכת התיק
        </h1>
        <p className="mt-1 text-sm text-muted">
          מעדכנים את הנכסים ואת רמת הסיכון, ושומרים.
        </p>

        {load === "loading" && (
          <p className="mt-8 text-sm text-faint">טוען את התיק…</p>
        )}
        {load === "error" && (
          <p className="mt-8 text-sm text-terracotta">לא הצלחתי לטעון את התיק.</p>
        )}

        {load === "ready" && (
          <div className="mt-8 space-y-8">
            {/* Risk profile */}
            <section>
              <h2 className="mb-3 font-serif text-lg font-medium text-ink">
                רמת סיכון
              </h2>
              <div className="inline-flex flex-wrap rounded-2xl border border-line p-1">
                {RISK_PROFILES.map((p) => (
                  <button
                    key={p}
                    onClick={() => {
                      setRiskProfile(p);
                      touched();
                    }}
                    className={`min-h-[40px] rounded-lg px-3 py-1.5 text-sm transition-colors ${
                      riskProfile === p
                        ? "bg-forest text-on-accent"
                        : "text-muted hover:text-ink"
                    }`}
                  >
                    {RISK_LABEL[p]}
                  </button>
                ))}
              </div>
            </section>

            {/* Assets */}
            <section>
              <h2 className="mb-1 font-serif text-lg font-medium text-ink">
                נכסים
              </h2>
              <p className="mb-3 text-xs text-faint">
                אפשר כמות לא שלמה. מחיר קנייה לא חובה: כותבים אותו במטבע שמופיע ליד
                הסימול, כדי לראות רווח או הפסד. גם תאריך קנייה לא חובה, אבל הוא מדייק
                את הערכת המס למטה.
              </p>
              <div className="space-y-3">
                {rows.map((row) => {
                  const sym = row.symbol.trim().toUpperCase();
                  const status = sym ? validations[sym] : undefined;
                  const invalid = status?.state === "invalid";
                  return (
                    <div key={row.id}>
                      <div className="flex items-start gap-2">
                        <div className="flex flex-1 flex-wrap gap-2 sm:flex-nowrap">
                          <input
                            value={row.symbol}
                            onChange={(e) =>
                              updateRow(row.id, "symbol", e.target.value.toUpperCase())
                            }
                            placeholder="AAPL"
                            className={`min-h-[40px] w-full rounded-xl border bg-card px-3 py-2 font-mono text-sm text-ink placeholder:text-faint focus:outline-none sm:w-28 ${
                              invalid
                                ? "border-neg-line focus:border-terracotta"
                                : "border-field focus:border-forest"
                            }`}
                          />
                          <input
                            value={row.quantity}
                            onChange={(e) => updateRow(row.id, "quantity", e.target.value)}
                            type="text"
                            inputMode="decimal"
                            placeholder="כמות (0.5)"
                            className="min-h-[40px] min-w-0 flex-1 rounded-xl border border-field bg-card px-3 py-2 font-mono text-sm text-ink placeholder:text-faint focus:border-forest focus:outline-none"
                          />
                          <input
                            value={row.buyPrice}
                            onChange={(e) => updateRow(row.id, "buyPrice", e.target.value)}
                            type="text"
                            inputMode="decimal"
                            placeholder={
                              status?.state === "valid"
                                ? `מחיר קנייה (${status.currency === "ILS" ? "₪" : "$"})`
                                : "מחיר קנייה (לא חובה)"
                            }
                            className="min-h-[40px] min-w-0 flex-1 rounded-xl border border-field bg-card px-3 py-2 font-mono text-sm text-ink placeholder:text-faint focus:border-forest focus:outline-none"
                          />
                          <input
                            value={row.buyDate}
                            onChange={(e) => updateRow(row.id, "buyDate", e.target.value)}
                            type="date"
                            aria-label={`תאריך קנייה של ${row.symbol || "הנכס"}`}
                            title="תאריך קנייה (לא חובה)"
                            className="min-h-[40px] w-full rounded-xl border border-field bg-card px-2 py-2 font-mono text-sm text-ink focus:border-forest focus:outline-none sm:w-36"
                          />
                        </div>
                        <button
                          onClick={() => removeRow(row.id)}
                          aria-label={`הסרת ${row.symbol || "הנכס"}`}
                          className="min-h-[40px] shrink-0 rounded-lg px-2 py-2 text-faint transition-colors hover:text-terracotta"
                        >
                          ✕
                        </button>
                      </div>
                      <TickerStatusLine status={status} />
                    </div>
                  );
                })}
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-4">
                <button
                  onClick={addRow}
                  className="text-sm text-forest transition-colors hover:text-forest-deep"
                >
                  + הוספת נכס
                </button>
                <Link
                  href="/portfolio/import"
                  className="rounded-lg border border-field bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest hover:text-forest"
                >
                  ייבוא מקובץ
                </Link>
              </div>
            </section>

            {/* Save */}
            <section className="flex flex-col gap-3 sm:flex-row sm:items-center sm:gap-4">
              <button
                onClick={handleSave}
                disabled={save.status === "saving" || hasInvalidTicker}
                className="min-h-[40px] rounded-lg bg-forest px-4 py-2 font-medium text-on-accent transition-colors hover:bg-forest-deep disabled:opacity-50"
              >
                {save.status === "saving" ? "שומר…" : "שמירת התיק"}
              </button>
              {save.status === "saved" && (
                <span className="text-sm text-forest">נשמר.</span>
              )}
              {save.status === "error" && (
                <span className="text-sm text-terracotta">{save.message}</span>
              )}
              {hasInvalidTicker && save.status !== "error" && (
                <span className="text-sm text-terracotta">
                  צריך לתקן את הסימולים השגויים לפני השמירה.
                </span>
              )}
            </section>

            <TaxEstimateCard userId={userId} />

            {/* Watchlist: tickers you follow but don't own (V25; moved here in V41) */}
            <WatchlistCard userId={userId} canEdit />
          </div>
        )}
      </div>
    </main>
  );
}

// ─── V38: tax if everything were sold today ─────────────────────────────────

const nis = (n: number) => `₪${Math.round(n).toLocaleString("en-US")}`;
const signedNis = (n: number) => `${n >= 0 ? "+" : "-"}${nis(Math.abs(n))}`;

function TaxEstimateCard({ userId }: { userId: string | null }) {
  const [est, setEst] = useState<TaxEstimate | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function run() {
    if (!userId) return;
    setBusy(true);
    setErr(null);
    try {
      setEst(await getTaxEstimate(userId));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60">
      <h2 className="mb-1 font-serif text-lg font-medium text-ink">כמה מס אם מוכרים היום</h2>
      <p className="mb-3 text-xs text-faint">
        מס רווחי הון (25%) על התיק השמור לפי מחירים עדכניים, עם קיזוז רווחים והפסדים.
        אם שיניתם משהו, שמרו קודם. זו הערכה לתכנון, לא ייעוץ מס.
      </p>
      <button
        onClick={run}
        disabled={busy || !userId}
        className="rounded-lg border border-field bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest hover:text-forest disabled:opacity-50"
      >
        {busy ? "מחשב…" : est ? "לחשב שוב" : "לחשב את המס"}
      </button>
      {err && <p className="mt-3 text-sm text-terracotta">{err}</p>}
      {est && (
        <div className="mt-4 space-y-3 text-sm">
          {est.rows.length === 0 ? (
            <p className="text-muted">צריך מחירי קנייה למעלה כדי לחשב.</p>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Figure label="שווי" value={nis(est.value_ils)} />
                <Figure label="רווח חייב במס" value={signedNis(est.net_gain_ils)} />
                <Figure label="מס" value={nis(est.tax_ils)} />
                <Figure label="נשאר אחרי מס" value={nis(est.after_tax_ils)} />
              </div>
              {est.carry_loss_ils > 0 && (
                <p className="text-muted">
                  הפסד נטו של {nis(est.carry_loss_ils)}: אין מס, ואפשר לקזז אותו מרווחים
                  אחרים השנה.
                </p>
              )}
              <table className="w-full text-start text-xs">
                <thead className="text-faint">
                  <tr>
                    <th className="py-1 font-normal">נכס</th>
                    <th className="py-1 font-normal">שווי</th>
                    <th className="py-1 font-normal">רווח חייב במס</th>
                    <th className="py-1 font-normal">איך חושב</th>
                  </tr>
                </thead>
                <tbody>
                  {est.rows.map((r) => (
                    <tr key={r.symbol} className="border-t border-line">
                      <td className="py-1 font-mono">{r.symbol}</td>
                      <td className="py-1">{nis(r.value_ils)}</td>
                      <td className={`py-1 ${r.taxable_ils >= 0 ? "text-forest" : "text-terracotta"}`}>
                        {signedNis(r.taxable_ils)}
                      </td>
                      <td className="py-1 text-muted">
                        {r.method === "ils"
                          ? "רווח בשקלים, לפני הצמדה למדד"
                          : r.capped_by_shekel
                            ? "רווח בדולרים, עד גובה הרווח בשקלים"
                            : "רווח בדולרים לפי השער של היום"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <ul className="list-disc space-y-1 ps-5 text-xs text-faint">
                {est.missing_cost.length > 0 && (
                  <li>בלי מחיר קנייה, ולכן לא נכללו: {est.missing_cost.join(", ")}.</li>
                )}
                {est.missing_date.length > 0 && (
                  <li>
                    אין תאריך קנייה ל-{est.missing_date.join(", ")}: אם הדולר היה גבוה יותר
                    כשקניתם, המס בפועל נמוך מזה.
                  </li>
                )}
                {est.any_upper_bound && (
                  <li>
                    בנכסים שקליים חישבתי רווח נומינלי. החוק ממסה רק את הרווח מעל המדד, ולכן
                    המס בפועל נמוך יותר.
                  </li>
                )}
                <li>מס יסף על הכנסות גבוהות לא נכלל. הבנק מנכה את המס הזה כשמוכרים.</li>
              </ul>
            </>
          )}
        </div>
      )}
    </section>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-faint">{label}</div>
      <div className="mt-0.5 font-serif text-lg text-ink">{value}</div>
    </div>
  );
}
