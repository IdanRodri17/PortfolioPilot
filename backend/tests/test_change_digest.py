"""Unit tests for the V23 what-changed digest (pure deltas vs the last report)."""

from datetime import datetime, timezone

from app.delivery.change_digest import compute_change_digest


def _md(price, change=0.0):
    return {"price": price, "change_24h_percent": change}


_PREV = {
    "portfolio_valuation": {"total_usd": 1000.0},
    "portfolio_composition": [{"asset": "AAPL", "pct": 100}],
}
_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_value_delta_and_notable():
    d = compute_change_digest(
        holdings={"AAPL": 10},
        prev_report=_PREV,
        prev_generated_at=_AT,
        market={"AAPL": _md(110, 5.0)},
    )
    assert d["total_usd"] == 1100.0
    assert d["value_delta_usd"] == 100.0
    assert d["value_delta_pct"] == 10.0
    assert d["movers"][0]["symbol"] == "AAPL"
    assert d["top_now"] == {"symbol": "AAPL", "pct": 100.0}
    assert d["notable"] is True
    assert d["prev_date"] == "2026-01-01"


def test_quiet_day_not_notable():
    d = compute_change_digest(
        holdings={"AAPL": 10},
        prev_report=_PREV,
        prev_generated_at=_AT,
        market={"AAPL": _md(100.1, 0.1)},
    )
    assert d["notable"] is False  # ~0.01% value move, 0.1% holding move


def test_movers_sorted_by_abs_move():
    prev = {"portfolio_valuation": {"total_usd": 300.0}, "portfolio_composition": []}
    d = compute_change_digest(
        holdings={"A": 1, "B": 1, "C": 1},
        prev_report=prev,
        prev_generated_at=None,
        market={"A": _md(100, 1.0), "B": _md(100, -8.0), "C": _md(100, 3.0)},
    )
    assert [m["symbol"] for m in d["movers"]] == ["B", "C", "A"]
    assert d["prev_date"] is None


# ─── V28: snapshot baseline + market move vs flows ──────────────────────────


def _snap(holdings, prices, at=_AT):
    total = sum(holdings[s] * prices[s] for s in prices)
    return {"taken_at": at, "holdings": holdings, "prices": prices, "total_usd": total}


def test_new_purchase_is_a_flow_not_a_gain():
    # Yesterday: 10 AAPL @ 100. Today AAPL is flat, and the user bought 5 MSFT.
    d = compute_change_digest(
        holdings={"AAPL": 10, "MSFT": 5},
        prev_report=_PREV,
        prev_generated_at=None,
        market={"AAPL": _md(100), "MSFT": _md(200)},
        prev_snapshot=_snap({"AAPL": 10}, {"AAPL": 100}),
    )
    assert d["total_usd"] == 2000.0
    assert d["value_delta_usd"] == 0.0  # no market move
    assert d["value_delta_pct"] == 0.0
    assert d["net_change_usd"] == 1000.0
    assert d["flows_usd"] == 1000.0
    assert d["notable"] is False


def test_market_move_measured_on_previous_quantities():
    # 10 AAPL 100 -> 110 (+100 performance), and the user sold 2 at the new price.
    d = compute_change_digest(
        holdings={"AAPL": 8},
        prev_report=None,
        prev_generated_at=None,
        market={"AAPL": _md(110, 10.0)},
        prev_snapshot=_snap({"AAPL": 10}, {"AAPL": 100}),
    )
    assert d["value_delta_usd"] == 100.0
    assert d["value_delta_pct"] == 10.0
    assert d["net_change_usd"] == -120.0  # 880 - 1000
    assert d["flows_usd"] == -220.0  # sold 2 x 110
    assert d["prev_date"] == "2026-01-01"


def test_snapshot_baseline_wins_over_older_report():
    # The last full report was a week ago at $1000; yesterday's digest snapshot
    # was at $1090. Today's change must be vs yesterday, not vs last week.
    d = compute_change_digest(
        holdings={"AAPL": 10},
        prev_report=_PREV,
        prev_generated_at=_AT,
        market={"AAPL": _md(110, 0.9)},
        prev_snapshot=_snap({"AAPL": 10}, {"AAPL": 109}),
    )
    assert d["value_delta_usd"] == 10.0
    assert round(d["value_delta_pct"], 2) == 0.92


def test_unpriced_holding_blocks_the_flow_split():
    d = compute_change_digest(
        holdings={"AAPL": 10, "TEVA.TA": 50},
        prev_report=None,
        prev_generated_at=None,
        market={"AAPL": _md(105)},
        prev_snapshot=_snap({"AAPL": 10, "TEVA.TA": 50}, {"AAPL": 100, "TEVA.TA": 20}),
    )
    assert d["unpriced"] == ["TEVA.TA"]
    assert d["value_delta_usd"] == 50.0  # AAPL's move is still measurable
    assert d["flows_usd"] is None  # but TEVA's missing price isn't a withdrawal


def test_top_prev_from_snapshot():
    d = compute_change_digest(
        holdings={"AAPL": 10, "MSFT": 10},
        prev_report=None,
        prev_generated_at=None,
        market={"AAPL": _md(100), "MSFT": _md(300)},
        prev_snapshot=_snap({"AAPL": 10, "MSFT": 1}, {"AAPL": 100, "MSFT": 300}),
    )
    assert d["top_prev"] == {"symbol": "AAPL", "pct": 76.9}
    assert d["top_now"] == {"symbol": "MSFT", "pct": 75.0}
    assert d["notable"] is True  # the top holding changed
