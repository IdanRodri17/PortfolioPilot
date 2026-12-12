"""V38: capital-gains tax if the whole portfolio were sold today."""

from datetime import date

import pytest

from app.delivery.digest_renderers import render_digest_telegram, to_plain_text
from app.finance import gains_tax_live
from app.finance.gains_tax import estimate_gains_tax, tax_lines
from app.graph.digest.logic import build_brief_facts
from app.schemas.portfolio import PortfolioRequest

from tests.test_v31_digest import _m
from tests.test_v32_household_finance import db  # noqa: F401


def _est(**kw):
    base = dict(holdings={}, values_usd={}, cost_basis={}, cost_dates={}, usd_ils=3.5, fx_on={})
    base.update(kw)
    return estimate_gains_tax(**base)


def test_dollar_asset_without_date_uses_dollar_gain_at_todays_rate():
    e = _est(holdings={"VOO": 10}, values_usd={"VOO": 5000}, cost_basis={"VOO": 400})
    r = e["rows"][0]
    assert r["method"] == "usd" and r["gain_usd"] == 1000
    assert r["taxable_ils"] == 3500 and e["tax_ils"] == 875
    assert e["missing_date"] == ["VOO"]


def test_falling_dollar_caps_the_gain_at_the_shekel_gain():
    # Bought at 4.0, now 3.5: +$1000 in dollars but only +₪1,500 in shekels.
    e = _est(holdings={"VOO": 10}, values_usd={"VOO": 5000}, cost_basis={"VOO": 400},
             cost_dates={"VOO": "2022-10-01"}, fx_on={"VOO": 4.0})
    r = e["rows"][0]
    assert r["nominal_gain_ils"] == 17500 - 16000
    assert r["taxable_ils"] == 1500 and r["capped_by_shekel"]


def test_rising_dollar_is_not_taxed():
    # Bought at 3.0, now 3.5: the dollar's rise is inflationary, so ₪3,500 not ₪5,500.
    e = _est(holdings={"VOO": 10}, values_usd={"VOO": 5000}, cost_basis={"VOO": 400},
             cost_dates={"VOO": "2020-01-01"}, fx_on={"VOO": 3.0})
    assert e["rows"][0]["taxable_ils"] == 3500


def test_shekel_asset_is_nominal_and_flagged_as_upper_bound():
    # 100 units bought at ₪50, worth $2,000 = ₪7,000 now.
    e = _est(holdings={"1159250.TA": 100}, values_usd={"1159250.TA": 2000},
             cost_basis={"1159250.TA": 50})
    r = e["rows"][0]
    assert r["method"] == "ils" and r["taxable_ils"] == 2000 and r["upper_bound"]
    assert e["any_upper_bound"]


def test_losses_offset_gains_and_missing_cost_is_listed():
    e = _est(
        holdings={"A": 1, "B": 1, "C": 1},
        values_usd={"A": 2000, "B": 500, "C": 100},
        cost_basis={"A": 1000, "B": 1000},
    )
    assert e["gains_ils"] == 3500 and e["losses_ils"] == -1750
    assert e["tax_ils"] == pytest.approx(1750 * 0.25)
    assert e["missing_cost"] == ["C"]
    assert e["after_tax_ils"] == pytest.approx((2000 + 500) * 3.5 - 437.5)


def test_net_loss_means_no_tax_and_a_carry_forward():
    e = _est(holdings={"A": 1}, values_usd={"A": 800}, cost_basis={"A": 1000})
    assert e["tax_ils"] == 0 and e["carry_loss_ils"] == 700
    assert "אין מס" in tax_lines(e, "he")[0]


def test_lines_hebrew():
    e = _est(holdings={"VOO": 10, "X.TA": 1}, values_usd={"VOO": 5000, "X.TA": 100},
             cost_basis={"VOO": 400, "X.TA": 300})
    lines = tax_lines(e, "he")
    assert lines[0].startswith("אם מוכרים הכל היום: מס של כ-₪")
    assert tax_lines(_est(holdings={"A": 1}, values_usd={"A": 1}), "he") == []


def test_buy_dates_validate():
    ok = PortfolioRequest(user_id="u", assets={"VOO": 1}, cost_dates={"VOO": "2021-03-15"},
                          risk_profile="balanced")
    assert ok.cost_dates["VOO"] == date(2021, 3, 15)
    with pytest.raises(ValueError):
        PortfolioRequest(user_id="u", assets={"VOO": 1}, cost_dates={"VOO": "2999-01-01"},
                         risk_profile="balanced")


def test_live_boundary_skips_shekel_rates_and_needs_a_rate(monkeypatch):
    asked = []
    monkeypatch.setattr(gains_tax_live, "price_on", lambda s, d: asked.append((s, d)) or 3.7)
    out = gains_tax_live.gains_tax_for(
        {"VOO": 1.0, "X.TA": 1.0},
        {"VOO": 300, "X.TA": 10},
        {"VOO": "2021-01-04", "X.TA": "2021-01-04"},
        market={"VOO": _m(500.0), "X.TA": _m(5.0)},
        usd_ils=3.5,
    )
    assert asked == [("ILS=X", date(2021, 1, 4))]
    assert {r["symbol"] for r in out["rows"]} == {"VOO", "X.TA"}
    monkeypatch.setattr(gains_tax_live, "fx_rate_is_live", lambda: False)
    monkeypatch.setattr(gains_tax_live, "usd_ils_rate", lambda: 3.7)
    assert gains_tax_live.gains_tax_for({"VOO": 1.0}, {}, {}, market={"VOO": _m(1.0)}) is None


def test_monthly_renders_tax_section():
    facts = build_brief_facts(
        holdings={"VOO": 1.0}, market={"VOO": _m(500.0)}, week_changes={"VOO": 1.0},
        benchmarks=[], week_snapshot=None, sectors={"VOO": "Funds"}, watchlist_changes={},
        events=[], concentration_pct=None, fx_usd_ils=3.5, as_of="2026-12-01", kind="monthly",
    )
    facts["tax_lines"] = ["אם מוכרים הכל היום: מס של כ-₪100."]
    text = to_plain_text(render_digest_telegram(facts, {}, "http://x", "he"))
    assert "🧾 מס על רווחים (הערכה)" in text and "₪100" in text


def test_buy_dates_are_saved_and_kept_when_a_client_omits_them(db):  # noqa: F811
    from app.api.portfolio import upsert_portfolio

    out = upsert_portfolio(
        PortfolioRequest(user_id="idan", assets={"VOO": 2.0, "QQQ": 1.0},
                         cost_basis={"VOO": 400}, cost_dates={"VOO": "2021-03-15", "OLD": "2020-01-01"},
                         risk_profile="balanced"),
        db=db, current_user="idan",
    )
    assert out.cost_dates == {"VOO": "2021-03-15"}  # only held symbols
    # The import page doesn't send cost_dates: they stay.
    out = upsert_portfolio(
        PortfolioRequest(user_id="idan", assets={"VOO": 3.0}, cost_basis={"VOO": 410},
                         risk_profile="balanced"),
        db=db, current_user="idan",
    )
    assert out.cost_dates == {"VOO": "2021-03-15"}
