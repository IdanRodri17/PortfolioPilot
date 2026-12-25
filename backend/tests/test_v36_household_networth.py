"""V36: all of the household's money — portfolio + savings, liquid vs locked."""

import asyncio
from datetime import date, datetime, timezone

import pytest

from app.api import finance as finance_api
from app.db import finance_models as fm
from app.db.models import Portfolio, PortfolioSnapshot
from app.finance import brief as fbrief
from app.finance import networth, networth_store

from tests.test_v32_household_finance import db  # noqa: F401
from tests.test_v33_finance_in_brief import _NoClose

TODAY = date(2026, 12, 12)


def _acc(kind, bal, **kw):
    return {"member_id": 1, "kind": kind, "balance_ils": bal, **kw}


def test_parts_liquid_and_locked():
    accounts = [
        _acc("pension", 300_000),
        _acc("hishtalmut", 80_000, opened_date=date(2019, 1, 1)),  # past six years
        _acc("hishtalmut", 20_000, opened_date=date(2023, 6, 1)),  # not yet
        _acc("gemel_invest", 10_000),
        _acc("gemel", 5_000),
    ]
    p = [{"owner": "עידן", "holdings": {"SPY": 10}, "total_usd": 10_000, "as_of": TODAY}]
    nw = networth.compute_networth(accounts, p, 3.5, TODAY)
    assert nw["portfolio_ils"] == 35_000
    assert nw["parts"]["hishtalmut_liquid"] == 80_000
    assert nw["parts"]["hishtalmut_locked"] == 20_000
    assert nw["liquid_ils"] == 35_000 + 80_000 + 10_000
    assert nw["total_ils"] == 35_000 + 300_000 + 80_000 + 20_000 + 10_000 + 5_000
    assert nw["savings_ils"] == nw["total_ils"] - 35_000


def test_estimate_wins_over_imported_balance():
    a = _acc("pension", 100_000, estimate={"estimated_balance_ils": 103_000, "estimate_as_of": date(2026, 10, 1)})
    nw = networth.compute_networth([a], [], None, TODAY)
    assert nw["total_ils"] == 103_000 and nw["savings_as_of"] == date(2026, 10, 1)


def test_joint_portfolio_counts_once():
    same = {"VOO": 12.0, "1159250.TA": 300.0}
    p = [
        {"owner": "עידן", "holdings": same, "total_usd": 20_000},
        {"owner": "רביד", "holdings": dict(same), "total_usd": 20_000},
    ]
    nw = networth.compute_networth([], p, 3.0, TODAY)
    assert nw["portfolio_ils"] == 60_000
    assert nw["portfolios"][0]["owners"] == ["עידן", "רביד"]


def test_no_fx_leaves_portfolio_out_and_says_so():
    p = [{"owner": "x", "holdings": {"SPY": 1}, "total_usd": 500}]
    nw = networth.compute_networth([_acc("pension", 1000)], p, None, TODAY)
    assert nw["portfolio_ils"] == 0 and nw["portfolio_missing_fx"]
    assert any("שער הדולר" in x for x in networth.networth_lines(nw, None, "he"))


def test_lines_hebrew_and_change():
    nw = networth.compute_networth(
        [_acc("pension", 100_000)], [{"owner": "x", "holdings": {"S": 1}, "total_usd": 10_000}], 3.5, TODAY
    )
    ch = networth.change_since(nw, {"as_of": date(2026, 11, 12), "total_ils": 130_000})
    lines = networth.networth_lines(nw, ch, "he")
    assert lines[0] == "כל הכסף של הבית: ₪135,000 (תיק ₪35,000 · חסכונות ₪100,000)."
    assert lines[1] == "מזה זמין היום: ₪35,000."
    assert lines[2] == "מאז 12.11: +₪5,000."


def test_no_savings_means_no_lines():
    nw = networth.compute_networth([], [{"owner": "x", "holdings": {"S": 1}, "total_usd": 1}], 3.5, TODAY)
    assert networth.networth_lines(nw, None, "he") == []


def _household(db):  # noqa: F811
    me = fm.HouseholdMember(owner_user_id="idan", display_name="עידן", relation="self", linked_user_id="idan")
    db.add(me)
    db.flush()
    db.add(fm.SavingsAccount(member_id=me.id, kind="pension", provider="מגדל", account_ref="***1",
                             balance_ils=200_000.0, balance_date=date(2026, 11, 30)))
    db.add(Portfolio(user_id="idan", assets={"SPY": 10.0}, cost_basis={}))
    db.add(PortfolioSnapshot(user_id="idan", taken_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
                             holdings={"SPY": 10.0}, prices={"SPY": 600.0}, total_usd=6000.0, source="digest"))
    db.commit()


def test_store_records_one_point_per_day_and_finds_month_old(db):  # noqa: F811
    _household(db)
    h = finance_api.load_household(db, "idan")
    out = networth_store.household_networth(db, "idan", h, 3.5, TODAY)
    assert out["networth"]["total_ils"] == 200_000 + 21_000
    networth_store.household_networth(db, "idan", h, 3.5, TODAY)
    assert db.query(fm.NetWorthPoint).count() == 1
    db.add(fm.NetWorthPoint(owner_user_id="idan", as_of=date(2026, 11, 11), total_ils=210_000,
                            liquid_ils=0, portfolio_ils=0, savings_ils=210_000, parts={}))
    db.commit()
    out = networth_store.household_networth(db, "idan", h, 3.5, TODAY)
    assert out["change"]["change_ils"] == 11_000


def test_no_point_recorded_without_fx(db):  # noqa: F811
    _household(db)
    h = finance_api.load_household(db, "idan")
    networth_store.household_networth(db, "idan", h, None, TODAY)
    assert db.query(fm.NetWorthPoint).count() == 0


def _full_point_a_month_ago(db):  # noqa: F811
    """What _household is worth at 3.5 per dollar, so nothing has changed since."""
    db.add(fm.NetWorthPoint(owner_user_id="idan", as_of=date(2026, 11, 11), total_ils=221_000,
                            liquid_ils=21_000, portfolio_ils=21_000, savings_ils=200_000, parts={}))
    db.commit()


def test_no_change_reported_without_fx(db):  # noqa: F811
    _household(db)
    _full_point_a_month_ago(db)
    h = finance_api.load_household(db, "idan")
    with_rate = networth_store.household_networth(db, "idan", h, 3.5, TODAY, record=False)
    assert with_rate["change"]["change_ils"] == 0  # the earlier point is found
    out = networth_store.household_networth(db, "idan", h, None, TODAY)
    assert out["networth"]["portfolio_missing_fx"] and out["change"] is None
    he = networth.networth_lines(out["networth"], out["change"], "he")
    en = networth.networth_lines(out["networth"], out["change"], "en")
    assert not any("מאז" in x for x in he) and not any("Since" in x for x in en)
    assert "התיק לא נכלל כי שער הדולר לא היה זמין." in he
    assert "The portfolio is left out: no live dollar rate." in en


def test_brief_and_endpoint_report_no_change_without_fx(db, monkeypatch):  # noqa: F811
    _household(db)
    _full_point_a_month_ago(db)
    monkeypatch.setattr(fbrief, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: None)
    lines = fbrief.finance_lines_for_user("idan", "he", portfolio_usd=6000.0, usd_ils=None)
    assert "התיק לא נכלל כי שער הדולר לא היה זמין." in lines
    assert not any("מאז" in x for x in lines)
    out = finance_api.get_networth(db=db, user_id="idan")
    assert out["networth"]["portfolio_missing_fx"] and out["change"] is None


def test_brief_uses_live_portfolio_value(db, monkeypatch):  # noqa: F811
    _household(db)
    monkeypatch.setattr(fbrief, "SessionLocal", lambda: _NoClose(db))
    lines = fbrief.finance_lines_for_user("idan", "he", portfolio_usd=7000.0, usd_ils=3.5)
    assert lines[0].startswith("כל הכסף של הבית: ₪224,500 (תיק ₪24,500")
    assert any("חסכונות ארוכי טווח" in x for x in lines)


def test_networth_endpoint(db, monkeypatch):  # noqa: F811
    _household(db)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    out = finance_api.get_networth(db=db, user_id="idan")
    assert out["networth"]["portfolio_ils"] == 21_000
    assert out["networth"]["portfolios"][0]["live"] is False
    assert len(out["history"]) == 1
