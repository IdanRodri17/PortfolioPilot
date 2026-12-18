"""V46: money sitting idle in the current account vs a money-market fund."""

import asyncio
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.api import cash as cash_api
from app.api import finance as finance_api
from app.db.cash_models import CashCheck
from app.db.child_models import ChildSaving
from app.db.deposit_models import PensionDeposit
from app.db.forgotten_models import ForgottenMoneyCheck
from app.db.fund_snapshot_models import FundSnapshot
from app.db.job_refund_models import JobRefundYear
from app.db.models import DeliveryPreference, User
from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.finance import idle_cash as ic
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
              FundSnapshot.__table__, JobRefundYear.__table__, CashCheck.__table__):
        t.create(bind, checkfirst=True)
    return _base_db


def test_nothing_entered_means_no_verdict():
    v = ic.check(None, TODAY)
    assert v["idle_ils"] is None and not v["worth_checking"]
    assert ic.reminders(v, 1, TODAY) == []


def test_money_above_the_buffer_and_the_yearly_figure():
    v = ic.check({"balance_ils": 100_000, "monthly_spend_ils": 15_000, "as_of": TODAY}, TODAY)
    assert v["buffer_ils"] == 45_000 and v["idle_ils"] == 55_000
    # 55,000 × (3.25% − 0.16%) × 75% ≈ 1,275
    assert v["mmf_yearly_ils"] == 1275 and v["account_yearly_ils"] == 0 and v["gain_yearly_ils"] == 1275
    assert v["worth_checking"]


def test_account_interest_narrows_the_gap():
    v = ic.check({"balance_ils": 100_000, "monthly_spend_ils": 15_000, "account_rate_pct": 2.5, "as_of": TODAY}, TODAY)
    # account: 55,000 × 2.5% × 85% ≈ 1,169
    assert v["account_yearly_ils"] == 1169 and v["gain_yearly_ils"] == 106 and not v["worth_checking"]


def test_small_or_no_idle_money_is_quiet():
    assert not ic.check({"balance_ils": 40_000, "monthly_spend_ils": 15_000, "as_of": TODAY}, TODAY)["worth_checking"]
    v = ic.check({"balance_ils": 20_000, "monthly_spend_ils": 15_000, "buffer_months": 6, "as_of": TODAY}, TODAY)
    assert v["idle_ils"] == 0


def test_reminders_idle_and_stale():
    v = ic.check({"balance_ils": 100_000, "monthly_spend_ils": 15_000, "as_of": TODAY}, TODAY)
    (r,) = ic.reminders(v, 7, TODAY)
    assert r["key"] == "cash:idle:2026H2" and r["kind"] == "savings" and "לא ייעוץ השקעות" in r["body_he"]
    old = ic.check({"balance_ils": 100_000, "monthly_spend_ils": 15_000, "as_of": date(2026, 9, 1)}, TODAY)
    assert old["stale"]
    assert [x["key"] for x in ic.reminders(old, 7, TODAY)] == ["cash:update:2026-Q4"]


def _setup(db):
    db.add(DeliveryPreference(user_id="idan", deliver_telegram=True, send_time_local=time(8, 0)))
    db.get(User, "idan").telegram_chat_id = "42"
    db.get(User, "idan").language = "he"
    db.commit()
    finance_api.get_household(db=db, user_id="idan")


def test_api_and_job(db, monkeypatch):
    for mod in (finance_api, cash_api):
        monkeypatch.setattr(mod, "today_local", lambda: TODAY)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    _setup(db)
    out = cash_api.put_cash(cash_api.CashIn(balance_ils=100_000, monthly_spend_ils=15_000), db=db, user_id="idan")
    assert out["as_of"] == TODAY and out["worth_checking"]
    assert cash_api.get_cash(db=db, user_id="idan")["idle_ils"] == 55_000
    sent = []
    monkeypatch.setattr(job, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(job, "send_telegram_message", lambda chat, text: sent.append(text))
    res = asyncio.run(job.run_for_household("idan", datetime(2026, 12, 13, 10, 0, tzinfo=TZ)))
    assert "cash:idle:2026H2" in res["keys"]
    assert any("קרן כספית" in t for t in sent)
