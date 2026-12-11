"""What-changed-since-last-report digest (V23).

The full scheduled report re-runs the whole LangGraph every period — for a daily
sender that's seven near-identical reports a week (noise, not signal). This
computes a lightweight, DETERMINISTIC "what changed" digest instead: current
prices vs the user's last archived report — portfolio value delta, the day's
biggest movers, and any top-holding (concentration) drift. No graph, no LLM, so
it's cheap and fast. Sentiment flips need the LLM, so those stay in the full
report (the digest links to it).

Pure compute: `compute_change_digest` takes already-fetched inputs and returns a
JSON-ready dict; the dispatcher gathers inputs + sends, the renderer formats it.

V28: the baseline is the latest PortfolioSnapshot when there is one (the last
thing the user was sent, digest or report), not the last full report. With the
snapshot's quantities and prices the change splits into:
    market_move_usd = sum(prev_qty * (price_now - price_prev))   -> value_delta_*
    flows_usd       = net change - market_move                   (buys/sells)
so buying a new holding is reported as money added, not as a gain. Without a
snapshot (first digest after upgrading) it falls back to the V23 diff against
the last report, and flows_usd is None because it can't be separated.
"""


def compute_change_digest(
    *,
    holdings: dict[str, float],
    prev_report: dict | None,
    prev_generated_at,
    market: dict[str, dict],
    prev_snapshot: dict | None = None,
) -> dict:
    """Deterministic deltas of the current portfolio vs the last report.

    Returns {prev_date, total_usd, value_delta_usd, value_delta_pct,
    net_change_usd, flows_usd, unpriced, movers, top_now, top_prev, notable}.
    value_delta_* is market performance; net_change_usd is the raw difference
    in total value; flows_usd is the part that came from buying/selling.
    `notable` is False on a quiet day (nothing moved meaningfully) so the
    renderer can say so instead of forcing fake signal.
    """
    values = {
        sym: holdings[sym] * market[sym]["price"]
        for sym in holdings
        if sym in market and market[sym].get("price")
    }
    total_now = sum(values.values())

    unpriced = sorted(sym for sym in holdings if sym not in values)
    value_delta_usd = value_delta_pct = net_change_usd = flows_usd = None

    if prev_snapshot and prev_snapshot.get("prices"):
        prev_qty = prev_snapshot.get("holdings") or {}
        prev_px = prev_snapshot["prices"]
        # Only symbols priced both then and now can be compared like for like.
        common = [s for s in prev_qty if s in prev_px and s in values]
        base = sum(prev_qty[s] * prev_px[s] for s in common)
        market_move = sum(
            prev_qty[s] * (market[s]["price"] - prev_px[s]) for s in common
        )
        if base > 0:
            value_delta_usd = round(market_move, 2)
            value_delta_pct = round(market_move / base * 100, 2)
        prev_total = prev_snapshot.get("total_usd") or 0.0
        net_change_usd = round(total_now - prev_total, 2)
        # A holding we couldn't price now would look like a withdrawal, so the
        # split is only reported when every current holding is priced.
        if not unpriced:
            flows_usd = round(net_change_usd - market_move, 2)
        prev_at = prev_snapshot.get("taken_at")
        prev_values = {s: prev_qty[s] * prev_px[s] for s in prev_qty if s in prev_px}
        prev_sum = sum(prev_values.values())
        top_prev = None
        if prev_sum > 0:
            tp = max(prev_values, key=prev_values.get)
            top_prev = {"symbol": tp, "pct": round(prev_values[tp] / prev_sum * 100, 1)}
    else:
        prev_report = prev_report or {}
        prev_total = (prev_report.get("portfolio_valuation") or {}).get("total_usd")
        if prev_total:  # truthy => non-zero, safe to divide
            value_delta_usd = round(total_now - prev_total, 2)
            value_delta_pct = round((total_now - prev_total) / prev_total * 100, 2)
            net_change_usd = value_delta_usd
        prev_at = prev_generated_at
        prev_comp = prev_report.get("portfolio_composition") or []
        top_prev = None
        if prev_comp:
            tp = max(prev_comp, key=lambda a: a.get("pct", 0) or 0)
            top_prev = {
                "symbol": tp.get("asset"),
                "pct": round(tp.get("pct", 0) or 0, 1),
            }

    # Biggest 24h movers (up or down), largest first.
    movers = sorted(
        (
            {
                "symbol": sym,
                "change_24h_percent": round(
                    market[sym].get("change_24h_percent") or 0.0, 2
                ),
                "value_usd": round(values[sym], 2),
            }
            for sym in values
        ),
        key=lambda m: abs(m["change_24h_percent"]),
        reverse=True,
    )[:4]

    # Top holding now vs in the previous report (concentration drift).
    top_now = None
    if total_now > 0:
        sym = max(values, key=values.get)
        top_now = {"symbol": sym, "pct": round(values[sym] / total_now * 100, 1)}

    notable = bool(
        (value_delta_pct is not None and abs(value_delta_pct) >= 0.5)
        or any(abs(m["change_24h_percent"]) >= 3 for m in movers)
        or (top_now and top_prev and top_now["symbol"] != top_prev["symbol"])
    )

    return {
        "prev_date": prev_at.date().isoformat() if prev_at else None,
        "total_usd": round(total_now, 2),
        "value_delta_usd": value_delta_usd,
        "value_delta_pct": value_delta_pct,
        "net_change_usd": net_change_usd,
        "flows_usd": flows_usd,
        "unpriced": unpriced,
        "movers": movers,
        "top_now": top_now,
        "top_prev": top_prev,
        "notable": notable,
    }
