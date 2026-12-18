"""V41: funds (ETFs, mutual funds, TASE fund numbers) are baskets of many
companies. A household that holds only an S&P 500 fund must not be told it is
concentrated in one asset, one sector, or that it should diversify."""

import pytest

from app.delivery.alerts import _evaluate_rules
from app.graph.nodes import macro_context_agent as macro_module
from app.graph.nodes import risk_agent as risk_module
from app.graph.nodes.risk_agent import _check_violations, risk_agent
from app.graph.nodes.synthesizer import _build_sector_concentration, _format_macro_block
from app.graph.risk_profiles import RISK_PROFILES
from app.tools.stock_data import FUND_SECTOR

SECTORS = {"VOO": FUND_SECTOR, "VTI": FUND_SECTOR, "AAPL": "Technology", "JPM": "Financial Services"}


@pytest.fixture(autouse=True)
def _offline_sectors(monkeypatch):
    look = lambda s: SECTORS.get(s, "Uncategorized")  # noqa: E731
    monkeypatch.setattr(risk_module, "get_sector", look)
    monkeypatch.setattr(macro_module, "get_sector", look)


def _md(price, change=0.0):
    return {"price": price, "change_24h_percent": change}


def _state(portfolio, prices, profile="balanced"):
    return {
        "portfolio": portfolio,
        "market_data": {s: _md(p) for s, p in prices.items()},
        "risk_profile": profile,
    }


def test_single_sp500_fund_has_no_violations():
    out = risk_agent(_state({"VOO": 30}, {"VOO": 640}))["risk_analysis"]
    assert out["composition_pct"] == {"VOO": 100.0}
    assert out["violations"] == []


def test_fund_exempt_but_stock_still_capped():
    profile = RISK_PROFILES["balanced"]
    v = _check_violations(
        {"VOO": 10.0, "AAPL": 90.0}, 2, profile, "balanced", funds={"VOO"}
    )
    assert any("AAPL" in x for x in v)
    assert not any("VOO" in x for x in v)


def test_stock_only_portfolio_unchanged():
    profile = RISK_PROFILES["balanced"]
    v = _check_violations({"AAPL": 100.0}, 1, profile, "balanced")
    assert any("AAPL is 100.0%" in x for x in v)
    assert any("holds 1 asset" in x for x in v)


def test_all_funds_have_no_sector_section():
    macro = macro_module.macro_context_agent(_state({"VOO": 30, "VTI": 5}, {"VOO": 640, "VTI": 300}))[
        "macro_analysis"
    ]
    assert macro["sector_breakdown"] == {}
    assert macro["concentration"] == "low"
    assert "fund" in macro["note"].lower()
    assert _build_sector_concentration(macro) is None
    assert "fund" in _format_macro_block(macro).lower()


def test_mixed_portfolio_dominant_sector_is_never_funds():
    macro = macro_module.macro_context_agent(
        _state({"VOO": 10, "AAPL": 2, "JPM": 1}, {"VOO": 600, "AAPL": 200, "JPM": 200})
    )["macro_analysis"]
    assert FUND_SECTOR in macro["sector_breakdown"]
    assert macro["dominant_sector"] == "Technology"
    assert macro["concentration"] == "low"


def test_concentration_alert_skips_funds():
    market = {"VOO": _md(640), "AAPL": _md(200)}
    alerts = _evaluate_rules(
        holdings={"VOO": 30, "AAPL": 1},
        market=market,
        price_move_pct=None,
        portfolio_move_pct=None,
        concentration_pct=50,
        funds={"VOO"},
    )
    assert alerts == []
    alerts = _evaluate_rules(
        holdings={"VOO": 30, "AAPL": 1},
        market=market,
        price_move_pct=None,
        portfolio_move_pct=None,
        concentration_pct=50,
    )
    assert [a["key"] for a in alerts] == ["conc:VOO"]
