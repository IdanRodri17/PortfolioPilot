"""V44: management fees beside returns, against similar funds."""

import asyncio
import json
from datetime import date
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.api import finance as finance_api
from app.api import fund_fees as fees_api
from app.db import finance_models as fm
from app.db.child_models import ChildSaving
from app.db.deposit_models import PensionDeposit
from app.db.forgotten_models import ForgottenMoneyCheck
from app.db.fund_snapshot_models import FundSnapshot
from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.finance import fund_fees as ff
from app.finance import fund_returns
from app.finance.reminders import collect_reminders

from tests.test_v32_household_finance import db as _base_db  # noqa: F401

PERIOD = date(2026, 10, 1)
GROUP = ("קרנות השתלמות", "כללי", "")


@pytest.fixture
def db(_base_db):  # noqa: F811
    bind = _base_db.get_bind()
    for t in (ChildSaving.__table__, ReserveServiceYear.__table__, ForgottenMoneyCheck.__table__,
              TaxProfile.__table__, TaxCreditYear.__table__, PensionDeposit.__table__, FundSnapshot.__table__):
        t.create(bind, checkfirst=True)
    return _base_db


def raw(fid, fee=0.6, dep=0.0, y3=6.0, y5=7.0, period="202610", group=GROUP, name=None):
    return {
        "FUND_ID": fid, "FUND_NAME": name or f"קרן {fid}", "REPORT_PERIOD": period,
        "FUND_CLASSIFICATION": group[0], "SPECIALIZATION": group[1], "SUB_SPECIALIZATION": group[2],
        "AVG_ANNUAL_MANAGEMENT_FEE": fee, "AVG_DEPOSIT_FEE": dep,
        "AVG_ANNUAL_YIELD_TRAILING_3YRS": y3, "AVG_ANNUAL_YIELD_TRAILING_5YRS": y5,
        "MANAGING_CORPORATION": "חברה", "TOTAL_ASSETS": 1000.0, "MONTHLY_YIELD": 0.5,
    }


def snap(fid, **kw):
    return ff.parse_snapshot(raw(fid, **kw), "gemel")


PEERS = [snap(str(1000 + i), fee=0.5 + i * 0.05, y5=6.5 + i * 0.3) for i in range(7)]  # fees .5-.8, 5y 6.5-8.3


def acc(**kw):
    return {"id": 3, "member_id": 1, "kind": "hishtalmut", "provider": "מגדל", "fund_id": "777",
            "balance_ils": 200_000.0, "monthly_deposit_ils": 2_000.0, "fee_balance_pct": None,
            "fee_deposit_pct": None, **kw}


# ─── parsing + comparison ────────────────────────────────────────────────────


def test_parse_snapshot_reads_the_published_fields():
    s = snap("777", fee=0.71, dep=1.2)
    assert s["period"] == PERIOD and s["fund_id"] == "777"
    assert s["fee_balance_pct"] == 0.71 and s["fee_deposit_pct"] == 1.2
    assert s["yearly_5y_pct"] == 7.0 and s["specialization"] == "כללי" and s["sub_specialization"] is None
    assert ff.parse_snapshot({"FUND_ID": "", "REPORT_PERIOD": "202610"}, "gemel") is None


def test_a_typical_fund_is_ok():
    c = ff.compare(acc(), snap("777", fee=0.65, y5=7.4), PEERS)
    assert c["status"] == "ok" and c["flags"] == []
    assert c["group_size"] == 8 and c["window_years"] == 5
    assert c["fee_source"] == "fund_average" and c["own_fee_balance_pct"] == 0.65
    assert c["median_fee_balance_pct"] == pytest.approx(0.65)
    assert c["own_after_fees_pct"] == pytest.approx(6.75)


def test_own_fee_from_the_file_beats_the_fund_average_and_is_flagged_when_high():
    c = ff.compare(acc(fee_balance_pct=1.05, fee_deposit_pct=0.0), snap("777", fee=0.6, y5=7.4), PEERS)
    assert c["fee_source"] == "yours" and c["own_fee_balance_pct"] == 1.05
    assert "fee_high" in c["flags"]
    # the group median (own fund included) is 0.625: (1.05 - 0.625) of 200,000 = 850 a year
    assert c["median_fee_balance_pct"] == pytest.approx(0.62, abs=0.01)
    assert c["fee_gap_cost_ils"] == 850
    r = ff.fee_reminders(c, date(2026, 12, 12))
    assert r[0]["key"] == "fees:3:fee_high:2026H2"
    assert "1.05%" in r[0]["body_he"] and "₪850" in r[0]["body_he"] and "לבקש מהקופה" in r[0]["body_he"]


def test_a_small_gap_on_a_small_balance_says_nothing():
    c = ff.compare(acc(balance_ils=20_000.0, monthly_deposit_ils=0.0, fee_balance_pct=0.9),
                   snap("777", y5=7.4), PEERS)
    assert c["fee_gap_cost_ils"] == 55 and "fee_high" not in c["flags"]


def test_trailing_after_fees_is_flagged_without_naming_another_fund():
    c = ff.compare(acc(), snap("777", fee=0.8, y5=5.5), PEERS)
    assert "trails" in c["flags"] and c["rank"] == 8
    r = [x for x in ff.fee_reminders(c, date(2026, 12, 12)) if ":trails:" in x["key"]][0]
    assert "4.70%" in r["body_he"] and "מקום 8" in r["body_he"] and "לא ייעוץ השקעות" in r["body_he"]
    assert not any(p["fund_name"] in r["body_he"] for p in PEERS)


def test_peers_from_another_group_or_month_are_left_out():
    others = [snap(str(2000 + i), group=("קרנות השתלמות", "מניות", "")) for i in range(5)]
    old = [snap(str(3000 + i), period="202609") for i in range(5)]
    c = ff.compare(acc(), snap("777"), others + old)
    assert c["status"] == "few_peers" and c["group_size"] == 1


def test_three_year_window_when_five_is_missing():
    c = ff.compare(acc(), snap("777", y5=None, y3=6.0), PEERS)
    assert c["window_years"] == 3


def test_no_fund_number_or_no_data():
    assert ff.compare(acc(), None, PEERS)["status"] == "no_data"


# ─── sync with a fake data.gov.il, API, reminders ────────────────────────────


def fake_ckan(records, calls):
    def handler(request: httpx.Request) -> httpx.Response:
        q = parse_qs(urlparse(str(request.url)).query)
        filters = json.loads(q.get("filters", ["{}"])[0])
        calls.append(filters)
        rows = [r for r in records if all(str(r.get(k)) == str(v) for k, v in filters.items())]
        rows.sort(key=lambda r: r["REPORT_PERIOD"], reverse=True)
        limit = int(q.get("limit", ["100"])[0])
        return httpx.Response(200, json={"success": True, "result": {"records": rows[:limit]}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def _records():
    peers = [raw(str(1000 + i), fee=0.5 + i * 0.05, y5=6.5 + i * 0.3) for i in range(7)]
    other = [raw("5000", group=("קרנות השתלמות", "מניות", ""))]
    older = [raw("777", period="202609")]
    return peers + other + older + [raw("777", fee=0.6, y5=5.5)]


def test_sync_stores_the_fund_and_its_group_then_waits_a_month(db):
    calls = []
    client = fake_ckan(_records(), calls)
    rep = ff.sync_keys(db, {("gemel", "777")}, client=client)
    assert rep["funds"] == 1 and rep["errors"] == []
    assert calls[1]["REPORT_PERIOD"] == "202610" and calls[1]["SPECIALIZATION"] == "כללי"
    assert "SUB_SPECIALIZATION" not in calls[1]
    assert db.query(FundSnapshot).count() == 8  # own + 7 peers, not the other group or the older month
    assert ff.sync_keys(db, {("gemel", "777")}, client=client)["skipped"] == "fresh"


def test_api_and_reminders_use_the_stored_figures(db, monkeypatch):
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    monkeypatch.setattr(fund_returns, "resource_id_for", lambda client, source: "rid")
    finance_api.get_household(db=db, user_id="idan")
    me = db.query(fm.HouseholdMember).first()
    db.add(fm.SavingsAccount(member_id=me.id, kind="hishtalmut", provider="מגדל", account_ref="***1",
                             fund_id="777", balance_ils=200_000.0, fee_balance_pct=1.0))
    db.commit()
    ff.sync_keys(db, {("gemel", "777")}, client=fake_ckan(_records(), []))
    view = fees_api.get_fees(db=db, user_id="idan")
    c = view["accounts"][0]
    assert c["fund_name"] == "קרן 777" and set(c["flags"]) == {"fee_high", "trails"}
    assert view["disclaimer_he"].startswith("מידע בלבד")
    h = finance_api.load_household(db, "idan")
    keys = {r["key"] for r in collect_reminders(db, "idan", h, date(2026, 12, 12))}
    assert any(k.startswith("fees:") and k.endswith(":fee_high:2026H2") for k in keys)

    # refresh: fresh data isn't fetched again
    monkeypatch.setattr(fund_returns, "make_client", lambda: fake_ckan(_records(), []))
    out = asyncio.run(fees_api.refresh_fees(db=db, user_id="idan"))
    assert out["report"]["skipped"] == "fresh" and out["accounts"][0]["fund_id"] == "777"
