"""V48: the bank fee reform, against what the household pays."""

import asyncio
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.api import bank_fees as bf_api
from app.api import finance as finance_api
from app.db.bank_fee_models import BankFeeCheck
from app.db.cash_models import CashCheck
from app.db.child_models import ChildSaving
from app.db.deposit_models import PensionDeposit
from app.db.forgotten_models import ForgottenMoneyCheck
from app.db.fund_snapshot_models import FundSnapshot
from app.db.job_refund_models import JobRefundYear
from app.db.models import DeliveryPreference, User
from app.db.reserve_benefit_models import ReserveBenefitProfile
from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.finance import bank_fees as bf
from app.finance import reminders as job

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
              ReserveBenefitProfile.__table__, BankFeeCheck.__table__):
        t.create(bind, checkfirst=True)
    return _base_db


def test_caps_by_actions():
    assert bf.account_cap(None) == 10 and bf.account_cap(2) == 5 and bf.account_cap(3) == 10
    assert bf.account_cap(100) == 10 and bf.account_cap(130) == 40


def test_no_fees_is_quiet():
    v = bf.check({"bank_name": "ONE ZERO", "account_fee_ils": 0, "debit_fee_ils": 0}, TODAY)
    assert v["no_fees"] and v["findings"] == [] and bf.reminders(v, 1, TODAY) == []


def test_before_july_2027_an_expanded_track_will_drop():
    v = bf.check({"account_fee_ils": 25, "monthly_actions": 40, "debit_fee_ils": 9}, TODAY)
    codes = {f["code"]: f["yearly_ils"] for f in v["findings"]}
    assert codes == {"debit_over_cap": 24, "account_will_drop": 180}
    keys = [r["key"] for r in bf.reminders(v, 1, TODAY)]
    assert keys == ["bankfee:debit_over_cap:2026H2", "bankfee:account_will_drop:2026H2"]


def test_debit_cap_only_from_october_2026():
    v = bf.check({"debit_fee_ils": 9}, date(2026, 9, 1))
    assert v["findings"] == []


def test_after_july_2027_above_the_cap_and_the_first_statement_note():
    d = date(2027, 7, 15)
    v = bf.check({"account_fee_ils": 12, "monthly_actions": 50}, d)
    assert [f["code"] for f in v["findings"]] == ["account_over_cap"] and v["reform_live"]
    keys = [r["key"] for r in bf.reminders(v, 1, d)]
    assert keys == ["bankfee:account_over_cap:2027H2", "bankfee:reform_live:2027"]
    ok = bf.check({"account_fee_ils": 10, "monthly_actions": 50}, d)
    assert ok["findings"] == []


def test_small_gap_before_the_reform_isnt_worth_a_word():
    assert bf.check({"account_fee_ils": 10.5}, TODAY)["findings"] == []


def test_api_and_job(db, monkeypatch):
    for mod in (finance_api, bf_api):
        monkeypatch.setattr(mod, "today_local", lambda: TODAY)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    db.add(DeliveryPreference(user_id="idan", deliver_telegram=True, send_time_local=time(8, 0)))
    db.get(User, "idan").telegram_chat_id = "42"
    db.get(User, "idan").language = "he"
    db.commit()
    finance_api.get_household(db=db, user_id="idan")
    out = bf_api.put_bank_fees(bf_api.BankFeesIn(bank_name="בנק", account_fee_ils=25, monthly_actions=40),
                               db=db, user_id="idan")
    assert out["findings"][0]["code"] == "account_will_drop"
    assert bf_api.get_bank_fees(db=db, user_id="idan")["account_fee_ils"] == 25
    sent = []
    monkeypatch.setattr(job, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(job, "send_telegram_message", lambda chat, text: sent.append(text))
    res = asyncio.run(job.run_for_household("idan", datetime(2026, 12, 13, 10, 0, tzinfo=TZ)))
    assert "bankfee:account_will_drop:2026H2" in res["keys"]
    assert any("1.7.2027" in t for t in sent)
