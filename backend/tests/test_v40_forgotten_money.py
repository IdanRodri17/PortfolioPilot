"""V40: forgotten money — inactive accounts, merges, high fees, yearly הר הכסף check."""

import asyncio
from datetime import date, datetime

import pytest
from fastapi import HTTPException

from app.api import finance as finance_api
from app.api import forgotten as forgotten_api
from app.db import finance_models as fm
from app.db.forgotten_models import ForgottenMoneyCheck
from app.finance import brief as fbrief
from app.finance import forgotten
from app.finance import reminders as freminders

from tests.test_v32_household_finance import db as _base_db  # noqa: F401
from tests.test_v33_finance_in_brief import _NoClose

TODAY = date(2026, 12, 12)
MEMBERS = [{"id": 1, "display_name": "עידן"}, {"id": 2, "display_name": "רביד"}]


@pytest.fixture
def db(_base_db):  # noqa: F811
    ForgottenMoneyCheck.__table__.create(_base_db.get_bind(), checkfirst=True)
    return _base_db


def acc(id, kind, provider, balance, last=None, fd=None, fb=None, dep=None, member=1, active=None):
    return {
        "id": id, "member_id": member, "kind": kind, "provider": provider, "account_ref": f"***{id:04d}",
        "balance_ils": balance, "last_deposit_date": last, "fee_deposit_pct": fd, "fee_balance_pct": fb,
        "monthly_deposit_ils": dep, "is_active": active,
    }


# ─── pure logic ──────────────────────────────────────────────────────────────


def test_inactive_detection_uses_last_deposit_then_status():
    assert forgotten.is_inactive(acc(1, "gemel", "x", 1, last=date(2026, 1, 1)), TODAY) is True
    assert forgotten.is_inactive(acc(1, "gemel", "x", 1, last=date(2026, 11, 1)), TODAY) is False
    assert forgotten.is_inactive(acc(1, "gemel", "x", 1, active=False), TODAY) is True
    assert forgotten.is_inactive(acc(1, "gemel", "x", 1), TODAY) is None


def test_small_inactive_gemel_with_high_fee():
    a = acc(3, "gemel", "הפניקס", 8_000, last=date(2022, 1, 1), fb=1.05)
    res = forgotten.scan(MEMBERS, [a], [], TODAY)
    codes = [f["code"] for f in res["findings"]]
    assert codes.count("inactive_account") == 1 and codes.count("high_fee") == 1
    inactive = next(f for f in res["findings"] if f["code"] == "inactive_account")
    assert inactive["level"] == "warn" and inactive["small_balance"]
    assert inactive["months_without_deposit"] == 59
    assert inactive["yearly_fee_ils"] == pytest.approx(84.0)
    assert "0.3%" in inactive["body_he"] and "בחינם" in inactive["body_he"]
    assert res["summary"]["inactive_count"] == 1 and res["summary"]["inactive_balance_ils"] == 8_000


def test_gemel_invest_silence_is_not_inactive_and_zero_balance_ignored():
    res = forgotten.scan(
        MEMBERS,
        [acc(1, "gemel_invest", "x", 50_000, last=date(2020, 1, 1)), acc(2, "pension", "y", 0, last=date(2020, 1, 1))],
        [], TODAY,
    )
    assert res["findings"] == []


def test_two_pension_funds_merge_into_the_active_one():
    active = acc(1, "pension", "מגדל", 120_000, last=date(2026, 11, 1), fd=1.5, fb=0.22, dep=2_500)
    old = acc(2, "pension", "הראל", 30_000, last=date(2023, 5, 1), fd=2.0, fb=0.25)
    res = forgotten.scan(MEMBERS, [active, old], [], TODAY)
    merge = next(f for f in res["findings"] if f["code"] == "same_kind_accounts")
    assert merge["target_account_id"] == 1 and set(merge["account_ids"]) == {1, 2}
    assert "לתוך קרן פנסיה במגדל (***0001)" in merge["body_he"]
    assert "שעדיין מקבלת הפקדות" in merge["body_he"]
    assert "הכיסוי הביטוחי" in merge["body_he"]
    assert res["summary"]["merge_groups"] == 1


def test_same_kind_for_different_members_is_not_a_merge():
    res = forgotten.scan(
        MEMBERS,
        [acc(1, "hishtalmut", "a", 10_000, last=date(2026, 11, 1)), acc(2, "hishtalmut", "b", 10_000, last=date(2026, 11, 1), member=2)],
        [], TODAY,
    )
    assert not [f for f in res["findings"] if f["code"] == "same_kind_accounts"]


def test_managers_insurance_warns_about_guaranteed_factor():
    res = forgotten.scan(MEMBERS, [acc(1, "managers_insurance", "כלל", 90_000, active=False)], [], TODAY)
    assert "מקדם קצבה מובטח" in res["findings"][0]["body_he"]


def test_fee_excess_estimate_is_positive_and_labelled():
    a = acc(1, "hishtalmut", "x", 100_000, last=date(2026, 11, 1), fb=1.2, dep=1_000)
    ex = forgotten.fee_excess(a)
    assert ex["target_balance_pct"] == 0.8
    assert ex["yearly_excess_ils"] == pytest.approx(400.0)
    assert ex["excess_over_years_ils"] > 4_000  # compounding makes it more than 10 x 400
    f = forgotten.scan(MEMBERS, [a], [], TODAY)["findings"][0]
    assert f["code"] == "high_fee" and "לא הצעה מחייבת" in f["body_he"]
    assert "דמי הניהול הם 1.2% מצבירה. אם תורידו ל-0.8% מצבירה" in f["body_he"]
    assert forgotten.fee_excess(acc(2, "pension", "y", 100_000, fd=1.0, fb=0.2)) is None


def test_yearly_check_status_and_reminder():
    checks = [{"member_id": 1, "year": 2026, "checked_on": date(2026, 2, 1), "sources": ["gov", "boi"],
               "found_amount_ils": None, "note": None}]
    st = {s["member_id"]: s for s in forgotten.check_status(MEMBERS, checks, TODAY)}
    assert st[1]["due"] is False and st[2]["due"] is True
    rems = forgotten.check_reminders(MEMBERS, checks, TODAY)
    assert [r["key"] for r in rems] == ["har_hakesef:2026:2"]
    assert "בחינם" in rems[0]["body_he"] and "לא לשלם" in rems[0]["body_he"]
    # A year later the first member is due again.
    later = forgotten.check_reminders(MEMBERS, checks, date(2027, 2, 2))
    assert {r["key"] for r in later} == {"har_hakesef:2027:1", "har_hakesef:2027:2"}


def test_brief_lines_hebrew_and_check_nudge_only_first_week():
    a = acc(3, "gemel", "הפניקס", 8_000, last=date(2022, 1, 1), fb=1.05)
    res = forgotten.scan(MEMBERS, [a], [], TODAY)
    lines = forgotten.brief_lines(res, "he", date(2026, 12, 6))
    assert lines[0].startswith("כסף שאולי נשכח: חשבון אחד בלי הפקדות (₪8,000)")
    assert "הערכה" in lines[0]
    assert "הר הכסף" in lines[1]
    assert len(forgotten.brief_lines(res, "he", date(2026, 12, 13))) == 1
    empty = forgotten.scan(MEMBERS, [], [{"member_id": m["id"], "year": 2026, "checked_on": TODAY} for m in MEMBERS], TODAY)
    assert forgotten.brief_lines(empty, "he", TODAY) == []


# ─── API, reminders job and brief, on SQLite ─────────────────────────────────


def _household(db):
    me = fm.HouseholdMember(owner_user_id="idan", display_name="עידן", relation="self", linked_user_id="idan",
                            reminder_state={})
    db.add(me)
    db.flush()
    db.add(fm.SavingsAccount(member_id=me.id, kind="gemel", provider="הפניקס", account_ref="***4242",
                             balance_ils=8_000.0, fee_balance_pct=1.05, last_deposit_date=date(2022, 1, 1),
                             balance_date=date(2026, 11, 30)))
    db.commit()
    return me


def test_api_scan_and_checks(db, monkeypatch):
    me = _household(db)
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)
    monkeypatch.setattr(forgotten_api, "today_local", lambda: TODAY)
    out = forgotten_api.get_scan(db=db, user_id="idan")
    assert out["summary"]["inactive_count"] == 1 and out["summary"]["checks_due"] == 1
    assert out["links"]["gov"].startswith("https://www.gov.il/")

    body = forgotten_api.CheckIn(checked_on=date(2026, 12, 10), found_amount_ils=1200, note=" קופה ישנה במגדל ")
    forgotten_api.put_check(me.id, 2026, body, db=db, user_id="idan")
    forgotten_api.put_check(me.id, 2026, body, db=db, user_id="idan")  # upsert, not a second row
    assert db.query(ForgottenMoneyCheck).count() == 1
    out = forgotten_api.get_scan(db=db, user_id="idan")
    assert out["summary"]["checks_due"] == 0
    assert out["checks"][0]["history"][0]["note"] == "קופה ישנה במגדל"

    with pytest.raises(HTTPException) as e:
        forgotten_api.put_check(me.id, 2026, forgotten_api.CheckIn(checked_on=date(2025, 1, 1)), db=db, user_id="idan")
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:  # a stranger can't touch this household
        forgotten_api.put_check(me.id, 2026, body, db=db, user_id="stranger")
    assert e.value.status_code == 404

    forgotten_api.delete_check(me.id, 2026, db=db, user_id="idan")
    assert db.query(ForgottenMoneyCheck).count() == 0


def test_reminder_job_includes_yearly_check(db, monkeypatch):
    _household(db)
    monkeypatch.setattr(freminders, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    out = asyncio.run(freminders.run_for_household("idan", datetime(2026, 12, 12, 10, 0)))
    assert "har_hakesef:2026:" + str(db.query(fm.HouseholdMember).first().id) in out.get("keys", [])


def test_brief_includes_forgotten_line(db, monkeypatch):
    _household(db)
    monkeypatch.setattr(fbrief, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)
    lines = fbrief.finance_lines_for_user("idan", "he")
    assert any(line.startswith("כסף שאולי נשכח:") for line in lines)


def test_missing_table_never_breaks_reminders_or_brief(_base_db, monkeypatch):  # noqa: F811
    """Without the V40 table (old DB) the rest of the reminders and brief still work."""
    _household(_base_db)
    monkeypatch.setattr(fbrief, "SessionLocal", lambda: _NoClose(_base_db))
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)
    lines = fbrief.finance_lines_for_user("idan", "he")
    assert lines and not any(line.startswith("כסף שאולי נשכח:") for line in lines)
