"""V43: missing or short pension deposits from the clearing-house deposit rows."""

import asyncio
import base64
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.api import deposits as deposits_api
from app.api import finance as finance_api
from app.db import finance_models as fm
from app.db.child_models import ChildSaving
from app.db.deposit_models import PensionDeposit
from app.db.forgotten_models import ForgottenMoneyCheck
from app.db.models import DeliveryPreference, User
from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.finance import missing_deposits as md
from app.finance import reminders as job
from app.finance.parsers import parse_month, parse_upload
from app.schemas.finance import ImportCommitRequest, ImportPreviewRequest

from tests.test_v32_household_finance import db as _base_db  # noqa: F401
from tests.test_v33_finance_in_brief import _NoClose

TZ = ZoneInfo("Asia/Jerusalem")
TODAY = date(2026, 12, 12)


@pytest.fixture
def db(_base_db):  # noqa: F811
    bind = _base_db.get_bind()
    for t in (ChildSaving.__table__, ReserveServiceYear.__table__, ForgottenMoneyCheck.__table__,
              TaxProfile.__table__, TaxCreditYear.__table__, PensionDeposit.__table__):
        t.create(bind, checkfirst=True)
    return _base_db


def _row(month, value_day, amount, depositor, component="", salary="15000.00"):
    """One <PerutHafkadotMetchilatShana> as the unified structure writes it."""
    return (
        "<PerutHafkadotMetchilatShana>"
        f"<CHODESH-SACHAR>{month}</CHODESH-SACHAR>"
        f"<TAARICH-ERECH-HAFKADA>{value_day}</TAARICH-ERECH-HAFKADA>"
        f"<SUG-HAFRASHA>{component}</SUG-HAFRASHA><SUG-MAFKID>{depositor}</SUG-MAFKID>"
        f"<SCHUM-HAFKADA-SHESHULAM>{amount}</SCHUM-HAFKADA-SHESHULAM>"
        f"<SACHAR-BERAMAT-HAFKADA>{salary}</SACHAR-BERAMAT-HAFKADA>"
        "</PerutHafkadotMetchilatShana>"
    )


def _month(y, m, employee="900.00", employer="975.00", severance="1249.50", salary="15000.00"):
    vd = f"{y + (m == 12)}{(m % 12) + 1:02d}10"
    ym = f"{y}{m:02d}"
    return (_row(ym, vd, employee, "1", "2", salary) + _row(ym, vd, employer, "2", "3", salary)
            + _row(ym, vd, severance, "2", "1", salary))


def _xml(deposit_rows: str, wrap: bool = False) -> bytes:
    if wrap:  # some files put the rows inside one container element
        deposit_rows = f"<PerutHafkadotMetchilatShana>{deposit_rows.replace('PerutHafkadotMetchilatShana', 'Hafkada')}</PerutHafkadotMetchilatShana>"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Mimshak xmlns="http://www.swiftness.co.il/mivneachid/holdings">
  <YeshutYatzran>
    <SHEM-YATZRAN>מגדל</SHEM-YATZRAN>
    <Mutzarim><Mutzar>
      <SHEM-TOCHNIT>מגדל מקפת אישית - קרן פנסיה</SHEM-TOCHNIT>
      <HeshbonotOPolisot><HeshbonOPolisa>
        <MISPAR-POLISA-O-HESHBON>9988776655</MISPAR-POLISA-O-HESHBON>
        <TOTAL-CHISACHON-MTZBR>100000</TOTAL-CHISACHON-MTZBR>
        <TAARICH-NECHONUT>20261130</TAARICH-NECHONUT>
        <SHEM-MAASIK>אקמה בע"מ</SHEM-MAASIK>
        <PirteiTaktziv>{deposit_rows}</PirteiTaktziv>
      </HeshbonOPolisa></HeshbonotOPolisot>
    </Mutzar></Mutzarim>
  </YeshutYatzran>
</Mimshak>""".encode()


TRANSFER = _row("", "20260301", "50000.00", "6", "", "")  # money moved in from another fund
FULL_YEAR = "".join(_month(2026, m) for m in range(1, 11)) + TRANSFER


# ─── parser ──────────────────────────────────────────────────────────────────


def test_parse_month_shapes():
    assert parse_month("202609") == date(2026, 9, 1)
    assert parse_month("09/2026") == date(2026, 9, 1)
    assert parse_month("2026-09") == date(2026, 9, 1)
    assert parse_month("20260915") == date(2026, 9, 1)
    assert parse_month("209913") is None and parse_month("") is None


@pytest.mark.parametrize("wrap", [False, True])
def test_xml_deposit_rows_are_read(wrap):
    out = parse_upload("mislaka.xml", _xml(FULL_YEAR, wrap=wrap))
    a = out["rows"][0]
    deps = a["deposits"]
    assert len(deps) == 31  # 10 months x 3 rows + the transfer
    assert {d["depositor"] for d in deps} == {"1", "2", "6"}
    assert deps[0]["salary_month"] == date(2026, 1, 1) and deps[0]["value_date"] == date(2026, 2, 10)
    assert deps[0]["salary_ils"] == 15000
    # monthly deposit = the whole latest month, not the first row's part
    assert a["monthly_deposit_ils"] == pytest.approx(900 + 975 + 1249.5)
    assert a["last_deposit_date"] == date(2026, 11, 10)


def test_xml_without_deposit_rows_is_unchanged():
    out = parse_upload("mislaka.xml", _xml(""))
    assert "deposits" not in out["rows"][0] or not out["rows"][0]["deposits"]


# ─── detector ────────────────────────────────────────────────────────────────


def _acc(**kw):
    return {"id": 7, "member_id": 1, "kind": "pension", "provider": "מגדל", "employer": "אקמה",
            "is_active": True, "balance_date": date(2026, 11, 30), **kw}


def _deps(xml_rows: str):
    return parse_upload("m.xml", _xml(xml_rows))["rows"][0]["deposits"]


def test_full_year_with_nothing_wrong_is_quiet():
    # 6% of 15,000 = 900 a month, already above the 2026 credit cap (8,148 / 12 = 679),
    # so raising to 7% gains no credit and nothing is flagged.
    assert md.check_account(_acc(), _deps(FULL_YEAR), TODAY) == []


def test_transfers_are_left_out_of_month_totals():
    t = md.month_totals(_deps(FULL_YEAR))
    assert t[date(2026, 2, 1)]["total"] == pytest.approx(3124.5)  # the 50,000 transfer isn't a deposit


def test_employee_share_under_7_percent_is_worth_checking():
    rows = "".join(_month(2026, m, employee="480.00", employer="520.00", severance="666.40", salary="8000.00")
                   for m in range(1, 11))
    out = md.check_account(_acc(), _deps(rows), TODAY)
    assert [f["code"] for f in out] == ["rate"]
    f = out[0]
    assert f["rate_pct"] == 6.0 and f["cost_month_ils"] == 80
    assert f["credit_year_ils"] == round(0.35 * 80 * 12)  # 336
    assert "6.0%" in f["title_he"] and "שווה לשאול" in f["body_he"]
    assert f["source_url"] == md.SOURCES["credit"]
    # a study fund has no such credit
    assert md.check_account(_acc(kind="hishtalmut"), _deps(rows), TODAY) == []


def test_a_missing_month_between_deposits_is_flagged():
    rows = "".join(_month(2026, m) for m in range(1, 11) if m not in (4, 5))
    out = md.check_account(_acc(), _deps(rows), TODAY)
    miss = [f for f in out if f["code"] == "missing"]
    assert len(miss) == 1
    assert miss[0]["months"] == ["2026-04-01", "2026-05-01"]
    assert "אפריל 2026, מאי 2026" in miss[0]["title_he"]
    assert miss[0]["key"] == "dep:7:missing:2026-04"
    assert "אקמה" in miss[0]["body_he"] and "עד ה-15" in miss[0]["body_he"]


def test_recent_months_wait_two_months_before_being_checked():
    # Deposits through August, today 12/12 with a file from 30/11: September and
    # October are checked, November isn't yet.
    assert md.last_checked_month(TODAY, date(2026, 11, 30)) == date(2026, 9, 1)
    rows = "".join(_month(2026, m) for m in range(1, 9))
    out = md.check_account(_acc(), _deps(rows), TODAY)
    stopped = [f for f in out if f["code"] == "stopped"]
    assert len(stopped) == 1 and stopped[0]["months"] == ["2026-09-01"]
    # deposits through September: nothing to say yet about October
    rows = "".join(_month(2026, m) for m in range(1, 10))
    assert md.check_account(_acc(), _deps(rows), TODAY) == []
    # an account the file marks inactive doesn't get "stopped"
    rows = "".join(_month(2026, m) for m in range(1, 9))
    assert not [f for f in md.check_account(_acc(is_active=False), _deps(rows), TODAY) if f["code"] == "stopped"]


def test_only_the_employee_part_arrived():
    rows = "".join(_month(2026, m) for m in range(1, 11) if m != 6)
    rows += _row("202606", "20260710", "900.00", "1", "2")
    out = md.check_account(_acc(), _deps(rows), TODAY)
    f = [x for x in out if x["code"] == "employer_missing"]
    assert len(f) == 1 and f[0]["months"] == ["2026-06-01"]
    assert "רק החלק שלך" in f[0]["title_he"]
    # the same month is also far below usual
    assert [x["months"] for x in out if x["code"] == "low"] == [["2026-06-01"]]


def test_short_month_flagged_unless_the_salary_dropped_with_it():
    rows = "".join(_month(2026, m) for m in range(1, 11) if m != 7)
    short = rows + _month(2026, 7, employee="450.00", employer="487.50", severance="624.75")
    out = md.check_account(_acc(), _deps(short), TODAY)
    low = [f for f in out if f["code"] == "low"]
    assert len(low) == 1 and low[0]["amount_ils"] == pytest.approx(1562.25)
    assert "חל\"ת, מילואים" in low[0]["body_he"]
    # half the salary that month (unpaid leave), deposit kept pace: not flagged
    half = rows + _month(2026, 7, employee="450.00", employer="487.50", severance="624.75", salary="7500.00")
    assert md.check_account(_acc(), _deps(half), TODAY) == []


def test_too_little_history_is_not_judged():
    rows = _month(2026, 8) + _month(2026, 9, employee="100.00", employer="100.00", severance="100.00", salary="")
    assert md.check_account(_acc(), _deps(rows), TODAY) == []


# ─── store, import, API, reminders ───────────────────────────────────────────


def _setup(db):
    db.add(DeliveryPreference(user_id="idan", deliver_telegram=True, send_time_local=time(8, 0)))
    db.get(User, "idan").telegram_chat_id = "42"
    db.commit()
    finance_api.get_household(db=db, user_id="idan")
    return db.query(fm.HouseholdMember).first()


def _import(db, member_id, xml: bytes):
    prev = finance_api.import_preview(
        ImportPreviewRequest(member_id=member_id, filename="m.xml", content_b64=base64.b64encode(xml).decode()),
        db=db, user_id="idan",
    )
    finance_api.import_commit(
        ImportCommitRequest(member_id=member_id, kind="savings", accounts=prev["rows"]), db=db, user_id="idan"
    )


def test_import_stores_rows_and_a_later_file_keeps_older_months(db, monkeypatch):
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)
    monkeypatch.setattr(deposits_api, "today_local", lambda: TODAY)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    me = _setup(db)
    _import(db, me.id, _xml("".join(_month(2025, m) for m in range(1, 13))))
    _import(db, me.id, _xml(FULL_YEAR))
    _import(db, me.id, _xml(FULL_YEAR))  # importing the same file twice doesn't double it
    assert db.query(PensionDeposit).count() == 36 + 31  # 2025 + 2026 incl. the transfer
    view = deposits_api.get_deposits(db=db, user_id="idan")
    acc = view["accounts"][0]
    assert acc["employee_rate_pct"] == 6.0
    assert [m["month"] for m in acc["months"]][-1] == "2026-10-01" and len(acc["months"]) == 12
    assert acc["months"][-1]["employer_ils"] == pytest.approx(975 + 1249.5)
    assert view["findings"] == []


def test_job_sends_a_missing_deposit_reminder(db, monkeypatch):
    monkeypatch.setattr(finance_api, "today_local", lambda: TODAY)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    me = _setup(db)
    db.get(User, "idan").language = "he"
    db.commit()
    _import(db, me.id, _xml("".join(_month(2026, m) for m in range(1, 11) if m != 5)))
    sent = []
    monkeypatch.setattr(job, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(job, "send_telegram_message", lambda chat, text: sent.append(text))
    out = asyncio.run(job.run_for_household("idan", datetime(2026, 12, 13, 10, 0, tzinfo=TZ)))
    assert "dep:{}:missing:2026-05".format(db.query(fm.SavingsAccount).first().id) in out["keys"]
    assert any("מאי 2026" in t for t in sent)
