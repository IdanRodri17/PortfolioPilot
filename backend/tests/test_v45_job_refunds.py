"""V45: refunds worth checking after a job change or with two employers."""

import asyncio
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.api import finance as finance_api
from app.api import job_refunds as jr_api
from app.db import finance_models as fm
from app.db.child_models import ChildSaving
from app.db.deposit_models import PensionDeposit
from app.db.forgotten_models import ForgottenMoneyCheck
from app.db.fund_snapshot_models import FundSnapshot
from app.db.job_refund_models import JobRefundYear
from app.db.models import DeliveryPreference, User
from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.finance import job_refunds as jr
from app.finance import reminders as job
from app.schemas.finance import TaxYearIn

from tests.test_v32_household_finance import db as _base_db  # noqa: F401
from tests.test_v33_finance_in_brief import _NoClose

TZ = ZoneInfo("Asia/Jerusalem")
TODAY = date(2026, 12, 12)
ME = {"id": 1, "display_name": "עידן"}


@pytest.fixture
def db(_base_db):  # noqa: F811
    bind = _base_db.get_bind()
    for t in (ChildSaving.__table__, ReserveServiceYear.__table__, ForgottenMoneyCheck.__table__,
              TaxProfile.__table__, TaxCreditYear.__table__, PensionDeposit.__table__,
              FundSnapshot.__table__, JobRefundYear.__table__):
        t.create(bind, checkfirst=True)
    return _base_db


def _ty(year, **kw):
    return {"member_id": 1, "year": year, "refund_status": "not_started", **kw}


# ─── pure ──────────────────────────────────────────────────────────────────


def test_no_reasons_means_nothing_to_show():
    v = jr.member_view(ME, {2025: _ty(2025, employers_count=1, changed_job=False)}, {}, TODAY)
    assert v["years"] == [] and v["current"] is None


def test_job_change_gives_a_tax_item_with_the_form_135_documents():
    tys = {2024: _ty(2024, changed_job=True, months_without_work=2, forms_106_received=True)}
    v = jr.member_view(ME, tys, {2024: {"docs": ["bank"]}}, TODAY)
    (row,) = v["years"]
    assert row["year"] == 2024 and row["bl"] is None
    tax = row["tax"]
    assert "החלפת עבודה באמצע השנה" in tax["reasons_he"]
    assert tax["closes_on"] == date(2030, 12, 31)
    docs = {d["key"]: d["done"] for d in tax["docs"]}
    # 106 marked received on the tax year counts as in hand; unemployment certificate asked for
    assert docs == {"f106": True, "bl_benefits": False, "pension_life": False, "bank": True}


def test_reserve_points_add_the_idf_confirmation():
    # combat days served in 2025 give credit points for 2026, claimed back in 2027
    tys = {2026: _ty(2026), 2025: _ty(2025, reserve_combat_days=40)}
    (row,) = [r for r in jr.member_view(ME, tys, {}, date(2027, 6, 1))["years"] if r["year"] == 2026]
    assert "idf_reserve" in {d["key"] for d in row["tax"]["docs"]}


def test_two_employers_years_get_a_national_insurance_item_seven_years_back():
    tys = {2019: _ty(2019, employers_count=2), 2025: _ty(2025, employers_count=2, coordination_done=True)}
    v = jr.member_view(ME, tys, {}, TODAY)
    by = {r["year"]: r for r in v["years"]}
    # 2019 is past the 6-year tax window but still inside the 7-year National Insurance one
    assert by[2019]["tax"] is None and by[2019]["bl"]["closes_on"] == date(2026, 12, 31)
    # 2025 had coordination, so no tax reason, but National Insurance is separate
    assert by[2025]["tax"] is None and by[2025]["bl"]["verdict"] == "check"
    assert by[2025]["bl"]["limits"] is None  # only 2026's lines are stored


def test_2026_amounts_decide_the_verdict():
    assert jr.bl_verdict(2026, {"main_monthly_ils": 6000, "total_monthly_ils": 14000})[0] == "likely"
    assert jr.bl_verdict(2026, {"main_monthly_ils": 30000, "total_monthly_ils": 60000})[0] == "likely"
    assert jr.bl_verdict(2026, {"main_monthly_ils": 12000, "total_monthly_ils": 20000})[0] == "unlikely"
    assert jr.bl_verdict(2026, {})[0] == "check"
    assert "7,703 ₪" in jr.bl_verdict(2026, {"main_monthly_ils": 6000, "total_monthly_ils": 9000})[1]


def test_amounts_alone_imply_two_employers():
    assert jr.has_two_employers(None, {"main_monthly_ils": 8000, "total_monthly_ils": 14000})
    assert not jr.has_two_employers(None, {"main_monthly_ils": 8000, "total_monthly_ils": 8000})


def test_current_year_coordination_note():
    cur = jr.current_year_item(2026, _ty(2026, employers_count=2), {"main_monthly_ils": 5000, "total_monthly_ils": 12000})
    assert cur["verdict"] == "likely" and "תיאום מס ברשות המסים לא מחליף" in cur["body_he"]
    assert "המעסיק העיקרי" in cur["how_he"]
    assert jr.current_year_item(2026, _ty(2026, employers_count=2), {"main_monthly_ils": 12000, "total_monthly_ils": 20000}) is None


def test_reminders_national_insurance_refund_deadline_and_coordination():
    tys = {2019: _ty(2019, employers_count=2), 2023: _ty(2023, employers_count=3), 2026: _ty(2026, employers_count=2)}
    jrs = {2023: {"bl_status": "received"}, 2026: {"main_monthly_ils": 5000, "total_monthly_ils": 11000}}
    rems = jr.reminders(jr.member_view(ME, tys, jrs, TODAY), TODAY)
    keys = [r["key"] for r in rems]
    assert keys == ["bl_refund:2026:1:2019", "bl_deadline:2019:1", "bl_coord:2026:1"]
    assert all(r["kind"] == "tax" and r["source_url"] for r in rems)
    assert "31/12/2026" in rems[1]["body_he"]


def test_last_year_waits_for_the_spring():
    v = jr.member_view(ME, {2025: _ty(2025, employers_count=2)}, {}, date(2026, 2, 1))
    assert jr.reminders(v, date(2026, 2, 1)) == []
    v = jr.member_view(ME, {2025: _ty(2025, employers_count=2)}, {}, date(2026, 4, 1))
    assert [r["key"] for r in jr.reminders(v, date(2026, 4, 1))] == ["bl_refund:2026:1:2025"]


# ─── API + job ─────────────────────────────────────────────────────────────


def _setup(db):
    db.add(DeliveryPreference(user_id="idan", deliver_telegram=True, send_time_local=time(8, 0)))
    db.get(User, "idan").telegram_chat_id = "42"
    db.commit()
    finance_api.get_household(db=db, user_id="idan")
    return db.query(fm.HouseholdMember).first()


def test_api_round_trip(db, monkeypatch):
    for mod in (finance_api, jr_api):
        monkeypatch.setattr(mod, "today_local", lambda: TODAY)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    me = _setup(db)
    finance_api.put_tax_year(me.id, 2024, TaxYearIn(employers_count=2), db=db, user_id="idan")
    out = jr_api.put_job_refund(
        me.id, 2024, jr_api.JobRefundIn(main_monthly_ils=6000, total_monthly_ils=13000, bl_status="filed",
                                        docs=["bank", "f106", "bank"]),
        db=db, user_id="idan",
    )
    assert out["docs"] == ["bank", "f106"] and out["bl_status"] == "filed"
    view = jr_api.get_job_refunds(db=db, user_id="idan")
    (row,) = view["members"][0]["years"]
    assert row["year"] == 2024 and row["bl"]["status"] == "filed" and row["bl"]["main_monthly_ils"] == 6000
    assert {d["key"] for d in row["tax"]["docs"] if d["done"]} == {"bank", "f106"}
    with pytest.raises(Exception):
        jr_api.put_job_refund(me.id, 2018, jr_api.JobRefundIn(), db=db, user_id="idan")
    with pytest.raises(ValidationError):
        jr_api.JobRefundIn(docs=["passport"])


def test_job_sends_the_national_insurance_reminders(db, monkeypatch):
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    me = _setup(db)
    db.get(User, "idan").language = "he"
    db.commit()
    finance_api.put_tax_year(me.id, 2019, TaxYearIn(employers_count=2), db=db, user_id="idan")
    sent = []
    monkeypatch.setattr(job, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(job, "send_telegram_message", lambda chat, text: sent.append(text))
    out = asyncio.run(job.run_for_household("idan", datetime(2026, 12, 13, 10, 0, tzinfo=TZ)))
    assert f"bl_deadline:2019:{me.id}" in out["keys"]
    assert any("ביטוח לאומי" in t for t in sent)
