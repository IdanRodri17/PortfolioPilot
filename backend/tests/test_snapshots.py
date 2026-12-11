"""V28: snapshot values and the digest's money-in/out line."""

from app.delivery.renderers import (
    _flows_line,
    render_change_digest_email,
    render_change_digest_telegram,
)
from app.delivery.snapshots import snapshot_values


def test_snapshot_values_skips_unpriced():
    v = snapshot_values(
        {"AAPL": 10, "TEVA.TA": 5},
        {"AAPL": {"price": 100.0, "change_24h_percent": 1.0}},
    )
    assert v["prices"] == {"AAPL": 100.0}
    assert v["holdings"] == {"AAPL": 10.0, "TEVA.TA": 5.0}
    assert v["total_usd"] == 1000.0


def _digest(**kw):
    base = {
        "prev_date": "2026-01-01",
        "total_usd": 2000.0,
        "value_delta_usd": 0.0,
        "value_delta_pct": 0.0,
        "movers": [],
        "top_now": None,
        "top_prev": None,
        "notable": False,
    }
    return {**base, **kw}


def test_flows_line():
    assert _flows_line(_digest(flows_usd=None)) is None
    assert _flows_line(_digest(flows_usd=0.4)) is None
    assert "added $1,000.00" in _flows_line(_digest(flows_usd=1000.0))
    assert "took out $220.00" in _flows_line(_digest(flows_usd=-220.0))


def test_renderers_show_flows():
    d = _digest(flows_usd=1000.0)
    assert "not counted as a gain" in render_change_digest_telegram(d, "http://x")
    assert "not counted as a gain" in render_change_digest_email(d, "http://x")
    plain = _digest()
    assert "not counted" not in render_change_digest_telegram(plain, "http://x")
