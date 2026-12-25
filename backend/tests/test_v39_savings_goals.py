"""V39: savings goals — progress, the deposit needed, deposits seen, reminders."""

import asyncio
from datetime import date, datetime, timezone

import pytest

from app.api import finance as finance_api
from app.db import finance_models as fm
from app.db.models import Portfolio, PortfolioSnapshot
from app.finance import brief as fbrief
from app.finance import goals, goals_store
from app.finance import reminders as freminders
from app.schemas.finance import GoalIn

from tests.test_v32_household_finance import db  # noqa: F401
from tests.test_v33_finance_in_brief import _NoClose

TODAY = date(2026, 12, 12)


def test_required_deposit_hits_the_target():
    need = goals.required_deposit(100_000, 300_000, 36, 4.0)
    assert goals.future_value(100_000, need, 36, 4.0) == pytest.approx(300_000, rel=1e-6)
    assert goals.required_deposit(100_000, 50_000, 12, 4.0) == 0
    assert goals.required_deposit(0, 1200, 12, 0.0) == pytest.approx(100)


def test_progress_with_date_on_and_off_track():
    g = {"name": "דירה", "target_ils": 300_000, "target_date": date(2029, 12, 12),
         "counts": ["portfolio", "gemel_invest"], "monthly_deposit_ils": 2_000,
         "expected_return_pct": 4.0}
    parts = {"portfolio": 90_000, "gemel_invest": 10_000, "pension": 999_999}
    p = goals.goal_progress(g, parts, TODAY)
    assert p["current_ils"] == 100_000 and p["pct"] == pytest.approx(33.3)
    assert p["months_left"] == 36 and p["on_track"] is False
    assert p["required_monthly_ils"] > 2_000
    g["monthly_deposit_ils"] = 6_000
    assert goals.goal_progress(g, parts, TODAY)["on_track"] is True


def test_progress_without_date_gives_eta_and_reached():
    g = {"name": "חירום", "target_ils": 50_000, "target_date": None, "counts": ["portfolio"],
         "monthly_deposit_ils": 1_000, "expected_return_pct": 0.0}
    p = goals.goal_progress(g, {"portfolio": 40_000}, TODAY)
    assert p["eta"] == date(2027, 10, 12)
    assert goals.goal_progress(g, {"portfolio": 60_000}, TODAY)["reached"]


def test_deposit_reminder_window_and_dedupe_key():
    g = {"id": 7, "name": "דירה", "monthly_deposit_ils": 3_000, "deposit_day": 10}
    r = goals.deposit_reminder(g, None, date(2026, 12, 12))
    assert r["key"] == "goal_deposit:7:2026-12" and r["member_id"] is None
    assert "עוד לא ראיתי הפקדה" in r["body_he"]
    assert goals.deposit_reminder(g, 3_000, date(2026, 12, 12)) is None  # deposited
    assert goals.deposit_reminder(g, None, date(2026, 12, 9)) is None  # before the day
    assert goals.deposit_reminder(g, None, date(2026, 12, 20)) is None  # window over


def test_goal_lines_hebrew():
    g = {"name": "דירה", "target_ils": 300_000, "target_date": date(2029, 12, 1),
         "monthly_deposit_ils": 2_000, "deposited_ils": 500.0,
         "progress": {"pct": 33.3, "current_ils": 100_000, "reached": False,
                      "required_monthly_ils": 4_900, "on_track": False, "eta": None}}
    line = goals.goal_lines([g], "he")[0]
    assert line.startswith('יעד "דירה": 33.3% (₪100,000 מתוך ₪300,000).')
    assert "כדי להגיע עד 12.2029 צריך ₪4,900 בחודש." in line
    assert "נכנסו לתיק החודש כ-₪500 מתוך ₪2,000" in line


def test_goal_schema_defaults_and_limits():
    g = GoalIn(name="דירה", target_ils=1000)
    assert g.counts == ["portfolio", "hishtalmut_liquid", "gemel_invest"]
    with pytest.raises(ValueError):
        GoalIn(name="x", target_ils=1000, deposit_day=31)


def _household(db):  # noqa: F811
    me = fm.HouseholdMember(owner_user_id="idan", display_name="עידן", relation="self", linked_user_id="idan")
    db.add(me)
    db.flush()
    db.add(fm.SavingsAccount(member_id=me.id, kind="gemel_invest", provider="x", account_ref="***1",
                             balance_ils=20_000.0, balance_date=date(2026, 11, 30)))
    db.add(Portfolio(user_id="idan", assets={"VOO": 12.0}, cost_basis={}))
    # Before the month: 10 units at $500. Now: 12 units at $500 → $1,000 went in.
    db.add(PortfolioSnapshot(user_id="idan", taken_at=datetime(2026, 11, 28, tzinfo=timezone.utc),
                             holdings={"VOO": 10.0}, prices={"VOO": 500.0}, total_usd=5000.0, source="d"))
    db.add(PortfolioSnapshot(user_id="idan", taken_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
                             holdings={"VOO": 12.0}, prices={"VOO": 500.0}, total_usd=6000.0, source="d"))
    db.commit()


def test_month_deposits_from_snapshots(db):  # noqa: F811
    _household(db)
    assert goals_store.month_deposits_usd(db, ["idan"], TODAY) == 1000.0
    assert goals_store.month_deposits_usd(db, ["ravid"], TODAY) is None


def test_goal_api_and_progress(db, monkeypatch):  # noqa: F811
    _household(db)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)
    gid = finance_api.add_goal(
        GoalIn(name="דירה", target_ils=100_000, monthly_deposit_ils=5_000, deposit_day=10),
        db=db, user_id="idan",
    )["id"]
    [g] = finance_api.list_goals(db=db, user_id="idan")
    assert g["id"] == gid
    assert g["progress"]["current_ils"] == 21_000 + 20_000  # portfolio + investment gemel
    assert g["deposited_ils"] == 3_500  # $1,000 at 3.5
    finance_api.edit_goal(gid, GoalIn(name="דירה", target_ils=30_000), db=db, user_id="idan")
    assert finance_api.list_goals(db=db, user_id="idan")[0]["progress"]["reached"]
    with pytest.raises(Exception):
        finance_api.delete_goal(gid, db=db, user_id="ravid")
    finance_api.delete_goal(gid, db=db, user_id="idan")
    assert finance_api.list_goals(db=db, user_id="idan") == []


def test_monthly_goal_lines_say_the_portfolio_is_left_out_without_fx(db, monkeypatch):  # noqa: F811
    _household(db)
    for name, target, counts in (
        ("דירה", 100_000, ["portfolio", "gemel_invest"]),
        ("חירום", 21_000, ["portfolio"]),  # reached, all of it in the portfolio
        ("רכב", 15_000, ["portfolio", "gemel_invest"]),  # reached even without it
        ("ילדים", 100_000, ["gemel_invest"]),  # doesn't count the portfolio
    ):
        db.add(fm.SavingsGoal(owner_user_id="idan", name=name, target_ils=target, counts=counts,
                              target_date=date(2029, 12, 12), monthly_deposit_ils=1_000, expected_return_pct=4.0))
    db.commit()
    monkeypatch.setattr(fbrief, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)

    def goal_lines(lang, rate):
        lines = fbrief.finance_lines_for_user(
            "idan", lang, portfolio_usd=6000.0, usd_ils=rate, include_goals=True
        )
        return [x for x in lines if x.startswith(("יעד", "Goal"))]

    with_rate = goal_lines("he", 3.5)
    assert with_rate[0].startswith('יעד "דירה": 41% (₪41,000 מתוך ₪100,000).')
    assert "הגעתם ליעד." in with_rate[1]
    # No percentage, deposit or date worked out from a sum without the portfolio.
    assert goal_lines("he", None) == [
        'יעד "דירה": ₪20,000 מתוך ₪100,000 בלי התיק, כי שער הדולר לא היה זמין.',
        'יעד "חירום": ₪0 מתוך ₪21,000 בלי התיק, כי שער הדולר לא היה זמין.',
        'יעד "רכב": ₪20,000 מתוך ₪15,000 בלי התיק, כי שער הדולר לא היה זמין. הגעתם ליעד.',
        with_rate[3],
    ]
    assert goal_lines("en", None)[0] == (
        'Goal "דירה": ₪20,000 of ₪100,000 without the portfolio (no live dollar rate).'
    )


def test_reminder_job_includes_goal_deposit(db, monkeypatch):  # noqa: F811
    _household(db)
    db.add(fm.SavingsGoal(owner_user_id="idan", name="דירה", target_ils=500_000, counts=["portfolio"],
                          monthly_deposit_ils=5_000, deposit_day=10, expected_return_pct=4.0))
    db.commit()
    monkeypatch.setattr(freminders, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    out = asyncio.run(freminders.run_for_household("idan", datetime(2026, 12, 12, 10, 0)))
    assert any(k.startswith("goal_deposit:") for k in out.get("keys", []))
