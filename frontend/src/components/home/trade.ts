/**
 * V55: "קניתי 3 VOO ב-640" -> a change to the portfolio. Pure, no model call.
 *
 * Only the shape "verb, amount, ticker, price" is understood, and nothing is
 * saved before the person sees what was understood. Free text with company
 * names stays on /portfolio/import, which has its own preview.
 */

import type { PortfolioResponse } from "@/lib/types";

export interface Trade {
  buy: boolean;
  qty: number;
  symbol: string;
  /** Per unit, in the ticker's own currency; null when no price was written. */
  price: number | null;
  /** The currency sign that was typed, if any. */
  typed: "USD" | "ILS" | null;
}

const BUY = /(?:^|\s)(?:קניתי|קנינו|קניתם|רכשתי|רכשנו|הוספתי|הוספנו)(?=\s|$)/;
const SELL = /(?:^|\s)(?:מכרתי|מכרנו|מכרתם)(?=\s|$)/;
const PRICE =
  /(?:^|\s)ב(?:מחיר(?:\s+של)?)?\s*[-־–]?\s*([$₪]?)\s*(\d+(?:[.,]\d+)?)\s*([$₪]|דולר(?:ים)?(?=\s|$)|שקל(?:ים)?(?=\s|$)|ש["״']?ח(?=\s|$))?/g;

// VOO, TEVA.TA, BRK-B, or a Tel Aviv fund by its number (5124573.TA).
const SYMBOL = /\d{4,9}\.TA\b|[A-Za-z][A-Za-z0-9]*(?:[.-][A-Za-z0-9]+)?/gi;

const num = (s: string) => Number(s.replace(",", "."));

/** TASE listings (.TA) are kept in shekels, everything else in dollars. */
export const nativeCurrency = (symbol: string): "USD" | "ILS" => (symbol.endsWith(".TA") ? "ILS" : "USD");

export function parseTrade(text: string): Trade | null {
  const t = text
    .replace(/[\u200e\u200f\u2066-\u2069]/g, "")
    // 1,000 and 12,500.5 are thousands; 0,5 is half.
    .replace(/(^|[^\d.,])([1-9]\d{0,2}(?:,\d{3})+)(?![\d,])/g, (_, before: string, n: string) => before + n.replace(/,/g, ""))
    .trim();
  const sell = SELL.test(t);
  if (sell === BUY.test(t)) return null; // neither, or both

  const prices = [...t.matchAll(PRICE)];
  if (prices.length > 1) return null; // "ב-5.12 ב-640": can't tell which one is the price
  const p = prices[0];
  const rest = p ? t.replace(p[0], " ") : t;

  const symbols = rest.match(SYMBOL) ?? [];
  if (symbols.length !== 1) return null;
  const amounts = rest.replace(symbols[0], " ").match(/\d+(?:[.,]\d+)?/g) ?? [];
  if (amounts.length !== 1) return null;

  const qty = num(amounts[0]);
  const price = p ? num(p[2]) : null;
  if (!(qty > 0) || (price !== null && !(price > 0))) return null;

  const sign = p ? p[1] || p[3] || "" : "";
  return {
    buy: !sell,
    qty,
    symbol: symbols[0].toUpperCase(),
    price,
    typed: !sign ? null : sign === "$" || sign.startsWith("דולר") ? "USD" : "ILS",
  };
}

export interface Position {
  qty: number;
  cost: number | null;
  date: string | null;
}

export const positionOf = (p: PortfolioResponse | null, symbol: string): Position => ({
  qty: p?.assets[symbol] ?? 0,
  cost: p?.cost_basis?.[symbol] ?? null,
  date: p?.cost_dates?.[symbol] ?? null,
});

// No 0.30000000000000004: amounts keep 8 decimals, prices 8 significant digits.
const tidyQty = (n: number) => Number(n.toFixed(8));
const tidyPrice = (n: number) => Number(n.toPrecision(8));

/** The position after the trade, or why it can't be done. */
export function applyTrade(before: Position, t: Trade): { after: Position } | { problem: string } {
  if (!t.buy) {
    if (before.qty === 0) return { problem: `אין ${t.symbol} בתיק.` };
    if (t.qty > before.qty) return { problem: `בתיק יש רק ${before.qty} יחידות של ${t.symbol}.` };
    const left = tidyQty(before.qty - t.qty);
    return { after: left > 0 ? { ...before, qty: left } : { qty: 0, cost: null, date: null } };
  }
  const qty = tidyQty(before.qty + t.qty);
  if (before.qty === 0) {
    return { after: { qty, cost: t.price === null ? null : tidyPrice(t.price), date: null } };
  }
  // Units with no known price stay that way: an average with a gap is a guess.
  if (before.cost === null) return { after: { ...before, qty } };
  if (t.price === null) return { problem: "צריך גם מחיר, כדי לעדכן את מחיר הקנייה הממוצע." };
  return { after: { ...before, qty, cost: tidyPrice((before.qty * before.cost + t.qty * t.price) / qty) } };
}

/** What is known about a ticker. "unknown" = the price source didn't answer. */
export type Look =
  | { state: "asking" | "none" | "unknown" }
  | { state: "found"; name: string | null; price: number | null };

export type Plan =
  | { state: "wait" }
  | { state: "problem"; text: string }
  | { state: "ready"; trade: Trade; before: Position; after: Position; atMarket: boolean };

const problem = (text: string): Plan => ({ state: "problem", text });

/** What saving this sentence would do to the portfolio, before anything is saved. */
export function planTrade(t: Trade, look: Look | undefined, p: PortfolioResponse | null): Plan {
  const before = positionOf(p, t.symbol);
  let trade = t;
  if (t.buy) {
    const currency = nativeCurrency(t.symbol);
    if (t.typed && t.typed !== currency) {
      return problem(
        currency === "USD"
          ? `מחיר הקנייה של ${t.symbol} נשמר בדולרים. כדאי לכתוב אותו ב־$.`
          : `מחיר הקנייה של ${t.symbol} נשמר בשקלים. כדאי לכתוב אותו ב־₪.`,
      );
    }
    if (!look || look.state === "asking") return { state: "wait" };
    if (look.state === "none" && before.qty === 0) return problem(`לא מצאתי את הסימול ${t.symbol}.`);
    if (t.price === null && look.state === "found") trade = { ...t, price: look.price };
  }
  const result = applyTrade(before, trade);
  if ("problem" in result) return problem(result.problem);
  // The portfolio page doesn't save an empty portfolio either.
  if (result.after.qty === 0 && Object.keys(p?.assets ?? {}).length === 1) {
    return problem("זה הנכס היחיד בתיק, ותיק ריק אי אפשר לשמור.");
  }
  return { state: "ready", trade, before, after: result.after, atMarket: t.buy && t.price === null && trade.price !== null };
}

/** The whole portfolio with one symbol changed, ready for POST /api/portfolio. */
export function withPosition(p: PortfolioResponse | null, symbol: string, pos: Position) {
  const assets = { ...(p?.assets ?? {}) };
  const cost_basis = { ...(p?.cost_basis ?? {}) };
  const cost_dates = { ...(p?.cost_dates ?? {}) };
  delete cost_basis[symbol];
  delete cost_dates[symbol];
  if (pos.qty > 0) {
    assets[symbol] = pos.qty;
    if (pos.cost !== null) cost_basis[symbol] = pos.cost;
    if (pos.date !== null) cost_dates[symbol] = pos.date;
  } else {
    delete assets[symbol];
  }
  return { assets, cost_basis, cost_dates, risk_profile: p?.risk_profile ?? ("balanced" as const) };
}
