"""V47: reserve-duty benefits outside the IDF grants."""

import asyncio
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.api import finance as finance_api
from app.api import reserve_benefits as rb_api
from app.db import finance_models as fm
from app.db.cash_models import CashCheck
from app.db.child_models import ChildSaving
from app.db.deposit_models import PensionDeposit
from app.db.forgotten_models import ForgottenMoneyCheck
from app.db.fund_snapshot_models import FundSnapshot
from app.db.job_refund_models import JobRefundYear
from app.db.models import DeliveryPreference, User
from app.db.reserve_benefit_models import ReserveBenefitProfile
from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.finance import reminders as job
from app.finance import reserve_benefits as rb

from tests.test_v32_household_finance import db as _base_db  # noqa: F401
from tests.test_v33_finance_in_brief import _NoClose

TZ = ZoneInfo("Asia/Jerusalem")
TODAY = date(2026, 12, 12)


@pytest.fixture
def db(_base_db):  # noqa: F811
    bind = _base_db.get_bind()
    for t in (ChildSaving.__table__, ReserveServiceYear.__table__, ForgottenMoneyCheck.__table__,
              TaxProfile.__table__, TaxCreditYear.__table__, PensionDeposit.__table__,
              FundSnapshot.__table__, JobRefundYear.__table__, CashCheck.__table__,
              ReserveBenefitProfile.__table__):
        t.create(bind, checkfirst=True)
    return _base_db


def _ry(year, days, **kw):
    return {"year": year, "days_total": days, **kw}


def _codes(bs):
    return {b["code"]: b["eligible"] for b in bs}


def test_no_reserve_days_means_nothing():
    assert rb.evaluate({}, None, None, TODAY) == []


def test_arnona_5_percent_and_commanders_25():
    years = {2026: _ry(2026, 20, active_certificate=True)}
    (b,) = [x for x in rb.evaluate(years, None, {"arnona_holder": True}, TODAY) if x["code"] == "arnona"]
    assert b["eligible"] is True and "5%" in b["body_he"] and "לא אוטומטי" in b["how_he"]
    years = {2026: _ry(2026, 20, active_certificate=True, command_role="mp")}
    (b,) = [x for x in rb.evaluate(years, None, None, TODAY) if x["code"] == "arnona"]
    assert b["eligible"] is None and "25%" in b["body_he"] and "100" in b["body_he"]
    years = {2026: _ry(2026, 20, active_certificate=False)}
    assert "arnona" not in _codes(rb.evaluate(years, None, None, TODAY))


def test_loan_top_up_counts_six_years_and_combat_threshold():
    years = {2020: _ry(2020, 30), 2024: _ry(2024, 25), 2026: _ry(2026, 30)}
    assert _codes(rb.evaluate(years, None, {"owns_home": False}, TODAY))["loan"] is False  # 55 < 80 (2020 out)
    years[2025] = _ry(2025, 10, combat=True)
    assert _codes(rb.evaluate(years, None, {"owns_home": False}, TODAY))["loan"] is True  # 95 days, fighter 60
    assert _codes(rb.evaluate(years, None, None, TODAY))["loan"] is None  # don't know about a home
    assert "loan" not in _codes(rb.evaluate(years, None, {"owns_home": True}, TODAY))


def test_housing_priority_order8_days_2023_to_2026():
    years = {2023: _ry(2023, 40, days_order8=40), 2024: _ry(2024, 30, days_order8=25)}
    (b,) = [x for x in rb.evaluate(years, None, {"owns_home": False}, TODAY) if x["code"] == "housing"]
    assert b["eligible"] is True and "65 ימי צו 8" in b["body_he"]
    years = {2024: _ry(2024, 50, days_order8=50)}
    assert _codes(rb.evaluate(years, None, {"owns_home": False}, TODAY))["housing"] is False


def test_spouse_days_only_as_worth_checking():
    years = {2026: _ry(2026, 45)}
    prof = {"children": [{"name": "נועה", "birth_date": "2022-03-01"}]}
    (b,) = [x for x in rb.evaluate(years, prof, None, TODAY) if x["code"] == "spouse_days"]
    assert b["eligible"] is None and "לא מצאתי אישור" in b["note_he"]
    assert "spouse_days" not in _codes(rb.evaluate(years, None, None, TODAY))


def test_arnona_reminder_until_a_request_is_marked():
    years = {2026: _ry(2026, 20, active_certificate=True)}
    bs = rb.evaluate(years, None, {"arnona_holder": True}, TODAY)
    (r,) = rb.reminders({"id": 3}, bs, {"arnona_status": "not_started"}, TODAY)
    assert r["key"] == "reserve_arnona:2026:3" and r["kind"] == "reserve"
    assert rb.reminders({"id": 3}, bs, {"arnona_status": "requested"}, TODAY) == []
    unknown = rb.evaluate({2026: _ry(2026, 20)}, None, None, TODAY)
    assert rb.reminders({"id": 3}, unknown, None, TODAY) == []  # no certificate known: no nudge


def test_api_and_job(db, monkeypatch):
    for mod in (finance_api, rb_api):
        monkeypatch.setattr(mod, "today_local", lambda: TODAY)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    db.add(DeliveryPreference(user_id="idan", deliver_telegram=True, send_time_local=time(8, 0)))
    db.get(User, "idan").telegram_chat_id = "42"
    db.get(User, "idan").language = "he"
    db.commit()
    finance_api.get_household(db=db, user_id="idan")
    me = db.query(fm.HouseholdMember).first()
    db.add(ReserveServiceYear(member_id=me.id, year=2026, days_total=35, active_certificate=True))
    db.commit()
    rb_api.put_reserve_benefits(me.id, rb_api.ReserveBenefitIn(owns_home=False, arnona_holder=True), db=db, user_id="idan")
    view = rb_api.get_reserve_benefits(db=db, user_id="idan")
    x = view["members"][0]
    assert x["has_reserve_days"] and _codes(x["benefits"])["arnona"] is True
    sent = []
    monkeypatch.setattr(job, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(job, "send_telegram_message", lambda chat, text: sent.append(text))
    out = asyncio.run(job.run_for_household("idan", datetime(2026, 12, 13, 10, 0, tzinfo=TZ)))
    assert f"reserve_arnona:2026:{me.id}" in out["keys"]
    assert any("ארנונה" in t for t in sent)
