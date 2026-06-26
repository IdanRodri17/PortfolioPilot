/**
 * Shared portfolio-editing helpers (V27).
 *
 * `rowsToPayload` and the Row/TickerStatus types were duplicated verbatim in the
 * portfolio editor and the import flow; they now live here so the editor, the
 * HoldingsImporter, and onboarding all validate identically. Pure — no React,
 * no I/O. The backend's PortfolioRequest validators remain the ultimate guard.
 */

export interface Row {
  id: string;
  symbol: string;
  quantity: string; // kept as string so partial input ("", "1.") is valid mid-edit
  buyPrice: string; // optional cost basis (native currency); "" = not tracked (V20)
}

// Per-symbol ticker validation status, keyed by normalized symbol.
export type TickerStatus =
  | { state: "checking" }
  | { state: "valid"; name: string; price: number; currency: string }
  | { state: "invalid" }
  | { state: "error" }; // couldn't verify (network) — non-blocking

// Convert editable rows → the upsert payload, mirroring the backend's
// PortfolioRequest rules: every symbol non-empty + unique, every quantity > 0,
// buy price optional but > 0 if present. Tolerates a comma decimal separator.
export function rowsToPayload(rows: Row[]): {
  assets?: Record<string, number>;
  cost_basis?: Record<string, number>;
  error?: string;
} {
  const assets: Record<string, number> = {};
  const cost_basis: Record<string, number> = {};
  for (const r of rows) {
    const symbol = r.symbol.trim().toUpperCase();
    if (!symbol) return { error: "Every holding needs a symbol." };
    if (symbol in assets) return { error: `Duplicate symbol: ${symbol}.` };
    const qty = Number(r.quantity.trim().replace(",", "."));
    if (!Number.isFinite(qty) || qty <= 0) {
      return { error: `Quantity for ${symbol} must be greater than 0.` };
    }
    assets[symbol] = qty;
    const bpRaw = r.buyPrice.trim().replace(",", ".");
    if (bpRaw) {
      const bp = Number(bpRaw);
      if (!Number.isFinite(bp) || bp <= 0) {
        return { error: `Buy price for ${symbol} must be greater than 0.` };
      }
      cost_basis[symbol] = bp;
    }
  }
  if (Object.keys(assets).length === 0) return { error: "Add at least one holding." };
  return { assets, cost_basis };
}
