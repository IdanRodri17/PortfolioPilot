"""Child savings ("חיסכון לכל ילד"): grants, forecast, alerts, API."""

from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import children as children_api
from app.db import finance_models as fm
from app.db.base import Base
from app.db.child_models import ChildSaving
from app.db.models import User
from app.finance import child_savings as cs
from app.schemas.children import ChildIn

TODAY = date(2026, 12, 12)


def _child(**kw):
    base = {"name": "יעל", "birth_date": date(2026, 12, 1), "gender": None, "held_at": "gemel",
            "provider": None, "risk_track": "medium", "parent_topup": True, "balance_ils": None,
            "balance_date": None, "expected_return_pct": None}
    base.update(kw)
    return base


# ─── rules ───────────────────────────────────────────────────────────────────


def test_grants_new_rules_from_2017():
    g = {x["key"]: x for x in cs.grants(_child(birth_date=date(2020, 3, 5), gender="girl"))}
    assert set(g) == {"age3", "mitzvah", "age21"}
    assert g["age3"]["date"] == date(2023, 3, 5) and g["age3"]["ils"] == 291
    assert g["mitzvah"]["date"] == date(2032, 3, 5)  # girls at 12
    assert g["age21"]["ils"] == 582
    boy = {x["key"]: x for x in cs.grants(_child(birth_date=date(2020, 3, 5), gender="boy"))}
    assert boy["mitzvah"]["date"] == date(2033, 3, 5)  # boys at 13


def test_grants_old_rules_before_2017():
    g = {x["key"]: x for x in cs.grants(_child(birth_date=date(2016, 12, 31)))}
    assert set(g) == {"age18", "age21"} and g["age18"]["ils"] == 582


def test_leap_day_birthday():
    assert cs.add_years(date(2024, 2, 29), 18) == date(2042, 2, 28)


# ─── forecast ────────────────────────────────────────────────────────────────


def test_newborn_zero_return_counts_216_deposits_and_grants():
    v = cs.child_view(_child(expected_return_pct=0.0), TODAY)
    f = v["forecast"]
    # 216 months x 116 ₪ + 291 at 3 + 291 at bar/bat mitzvah
    assert f["at_18"]["with_topup"] == 216 * 116 + 582
    # "without" = from today on; this month's deposit already went in with the top-up.
    assert f["at_18"]["without_topup"] == 116 + 215 * 58 + 582
    assert f["topup_gain_at_18_ils"] == 215 * 58
    assert f["at_21"]["with_topup"] == f["at_18"]["with_topup"] + 582  # bonus for waiting
    assert f["wait_gain_ils"] == 582
    assert f["balance_estimated"] is True


def test_growth_raises_the_forecast():
    flat = cs.forecast(_child(expected_return_pct=0.0), TODAY)["at_18"]["with_topup"]
    grown = cs.forecast(_child(risk_track="high"), TODAY)["at_18"]["with_topup"]
    assert grown > flat * 1.5


def test_known_balance_is_the_starting_point():
    c = _child(birth_date=date(2018, 1, 1), balance_ils=10_000.0, balance_date=date(2026, 12, 1),
               expected_return_pct=0.0)
    f = cs.forecast(c, TODAY)
    months = (12 * 2035 + 11) - (12 * 2026 + 11)  # Jan 2027 .. Dec 2035
    # 291 at bar/bat mitzvah (2031) is still ahead; the age-3 grant is in the balance.
    assert f["at_18"]["with_topup"] == 10_000 + months * 116 + 291
    assert f["balance_now_ils"] == 10_000 and f["balance_estimated"] is False


def test_baby_on_the_way_forecasts_from_birth():
    f = cs.forecast(_child(birth_date=date(2027, 5, 1), expected_return_pct=0.0), TODAY)
    assert f["at_18"]["with_topup"] == 216 * 116 + 582
    assert f["deposit_months_left"] == 216


def test_after_21_no_forecast_or_choices():
    v = cs.child_view(_child(birth_date=date(2004, 1, 1), balance_ils=20_000.0,
                             balance_date=date(2026, 1, 1)), TODAY)
    assert v["forecast"]["at_18"]["with_topup"] is None and v["forecast"]["at_21"]["with_topup"] is None
    assert v["choices_at_18"] == []
    assert any(a["key"] == "after_21" for a in v["alerts"])


# ─── alerts ──────────────────────────────────────────────────────────────────


def _keys(child):
    return {a["key"] for a in cs.child_view(child, TODAY)["alerts"]}


def test_topup_off_alert_mentions_the_gain():
    v = cs.child_view(_child(parent_topup=False), TODAY)
    a = next(a for a in v["alerts"] if a["key"] == "topup_off")
    assert "58" in a["title_he"] and "יותר בגיל 18" in a["body_he"]
    assert "topup_off" not in _keys(_child(parent_topup=True))


def test_track_fit_alerts():
    assert "track_low_for_age" in _keys(_child(risk_track="low"))
    assert "track_low_for_age" in _keys(_child(held_at="bank"))
    assert "bank_locked" in _keys(_child(held_at="bank"))
    assert "track_low_for_age" not in _keys(_child(risk_track="high"))
    near = _child(birth_date=date(2010, 6, 1), risk_track="high", balance_ils=30_000.0,
                  balance_date=date(2026, 10, 1))
    assert "track_high_near_18" in _keys(near)
    assert "track_unknown" in _keys(_child(risk_track="unknown"))


def test_choice_at_18_window_and_options():
    soon = _child(birth_date=date(2009, 3, 1), balance_ils=25_000.0, balance_date=date(2026, 11, 1))
    v = cs.child_view(soon, TODAY)
    assert "choice_at_18" in {a["key"] for a in v["alerts"]}
    keys = [c["key"] for c in v["choices_at_18"]]
    assert keys == ["withdraw_18", "wait_21", "keep_longer"]
    w18, w21 = v["choices_at_18"][0]["estimate_ils"], v["choices_at_18"][1]["estimate_ils"]
    assert w21 > w18 + 500
    assert "choice_at_18" not in _keys(_child())


def test_balance_missing_and_stale():
    assert "balance_missing" in _keys(_child(birth_date=date(2022, 1, 1)))
    assert "balance_missing" not in _keys(_child())  # a newborn has nothing to report yet
    old = _child(birth_date=date(2022, 1, 1), balance_ils=5_000.0, balance_date=date(2025, 6, 30))
    assert "balance_stale" in _keys(old)


def test_schema_rules():
    with pytest.raises(ValueError):
        ChildIn(name="x", birth_date=date(2020, 1, 1), balance_ils=100.0)  # no date
    with pytest.raises(ValueError):
        ChildIn(name="x", birth_date=date(2020, 1, 1), balance_ils=1.0, balance_date=date(2019, 1, 1))
    with pytest.raises(ValueError):
        ChildIn(name="x", birth_date=date(2020, 1, 1), risk_track="crypto")
    assert ChildIn(name="x", birth_date=date(2020, 1, 1)).held_at == "gemel"


# ─── API ─────────────────────────────────────────────────────────────────────


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(
        engine, tables=[User.__table__, fm.HouseholdMember.__table__, ChildSaving.__table__, fm.FundMonthlyReturn.__table__]
    )
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    s.add_all([User(id=u, name=u, risk_profile="balanced", watchlist=[]) for u in ("idan", "ravid", "stranger")])
    # Ravid's login is linked into Idan's household.
    s.add(fm.HouseholdMember(owner_user_id="idan", display_name="רביד", relation="spouse", linked_user_id="ravid"))
    s.commit()
    yield s
    s.close()


def test_empty_household_returns_rules(db, monkeypatch):
    monkeypatch.setattr(children_api, "today_local", lambda: TODAY)
    out = children_api.list_children(db=db, user_id="idan")
    assert out["children"] == []
    assert out["rules"]["state_monthly_ils"] == 58 and out["rules"]["parent_topup_ils"] == 58
    assert out["rules"]["sources"]


def test_crud_shared_with_spouse_and_hidden_from_others(db, monkeypatch):
    monkeypatch.setattr(children_api, "today_local", lambda: TODAY)
    body = ChildIn(name="יעל", birth_date=date(2026, 12, 1), risk_track="high")
    cid = children_api.add_child(body, db=db, user_id="ravid")["id"]  # added by the spouse
    [c] = children_api.list_children(db=db, user_id="idan")["children"]
    assert c["id"] == cid and c["track_label_he"] == "סיכון גבוה"
    assert any(a["key"] == "topup_off" for a in c["alerts"])
    assert children_api.list_children(db=db, user_id="stranger")["children"] == []
    with pytest.raises(HTTPException):
        children_api.edit_child(cid, body, db=db, user_id="stranger")
    with pytest.raises(HTTPException):
        children_api.delete_child(cid, db=db, user_id="stranger")
    edited = children_api.edit_child(cid, body.model_copy(update={"parent_topup": True}), db=db, user_id="idan")
    assert edited["parent_topup"] is True
    assert not any(a["key"] == "topup_off" for a in edited["alerts"])
    children_api.delete_child(cid, db=db, user_id="idan")
    assert children_api.list_children(db=db, user_id="idan")["children"] == []


def test_router_is_mounted():
    from app.main import create_app

    paths = set(create_app().openapi()["paths"])
    assert "/api/finance/children" in paths and "/api/finance/children/{child_id}" in paths
