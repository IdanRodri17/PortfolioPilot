"""V34: official monthly fund returns and the between-imports estimate.

data.gov.il is never called: the CKAN API is faked with httpx.MockTransport.
"""

import json
from datetime import date

import httpx
import pytest
from fastapi import HTTPException

from app.db import finance_models as fm
from app.finance import fund_returns as fr
from app.finance import logic
from app.finance.parsers import parse_upload
from app.finance.render import finance_brief_lines

# Reuse the SQLite fixture (and its JSONB shim) from the V32 tests.
from tests.test_v32_household_finance import db, make_xlsx  # noqa: F401


# ─── pure parts ──────────────────────────────────────────────────────────────


def test_report_period_formats():
    assert fr.parse_report_period(202410) == date(2024, 10, 1)
    assert fr.parse_report_period("202410") == date(2024, 10, 1)
    assert fr.parse_report_period("2024-10-31") == date(2024, 10, 1)
    assert fr.parse_report_period("2024") is None
    assert fr.parse_report_period("202413") is None
    assert fr.parse_report_period(None) is None


def test_parse_records_cleans_and_dedupes():
    rows = fr.parse_records(
        [
            {"FUND_ID": 1360, "REPORT_PERIOD": 202410, "MONTHLY_YIELD": "1.5", "FUND_NAME": " מסלול מניות "},
            {"FUND_ID": "1360", "REPORT_PERIOD": "202410", "MONTHLY_YIELD": 1.6},  # same month, later wins
            {"FUND_ID": 1360, "REPORT_PERIOD": 202409, "MONTHLY_YIELD": None},  # no yield
            {"FUND_ID": 1360, "REPORT_PERIOD": 202408, "MONTHLY_YIELD": 900},  # data error
            {"FUND_ID": 1360.0, "REPORT_PERIOD": 202407, "MONTHLY_YIELD": -0.4},
        ]
    )
    assert [(r["period"], r["monthly_yield_pct"]) for r in rows] == [
        (date(2024, 7, 1), -0.4),
        (date(2024, 10, 1), 1.6),
    ]
    assert all(r["fund_id"] == "1360" for r in rows)


ACC = {
    "kind": "hishtalmut",
    "balance_ils": 100000.0,
    "balance_date": date(2026, 8, 31),
    "monthly_deposit_ils": 1000.0,
    "fee_deposit_pct": 0.0,
    "fee_balance_pct": 0.6,
    "is_active": True,
}


def test_estimate_compounds_with_fees_and_deposits():
    returns = {date(2026, 9, 1): 1.0, date(2026, 10, 1): -0.5}
    est = fr.estimate_balance(ACC, returns, today=date(2026, 12, 12))
    b = 100000 * (1 + 0.01 - 0.006 / 12) + 1000
    b = b * (1 - 0.005 - 0.006 / 12) + 1000
    assert est["estimated_balance_ils"] == round(b, 2)
    assert est["months"] == 2 and est["estimate_as_of"] == date(2026, 10, 31)
    assert est["track_return_pct"] == round((1.01 * 0.995 - 1) * 100, 2)
    assert est["deposits_ils"] == 2000 and est["rough"] is False
    assert est["change_ils"] == round(b - 100000, 2)


def test_estimate_stops_at_gap_and_ignores_current_month():
    returns = {date(2026, 9, 1): 1.0, date(2026, 11, 1): 2.0, date(2026, 12, 1): 3.0}
    est = fr.estimate_balance(ACC, returns, today=date(2026, 12, 12))
    assert est["months"] == 1 and est["estimate_as_of"] == date(2026, 9, 30)


def test_estimate_none_without_newer_month_or_base():
    assert fr.estimate_balance(ACC, {date(2026, 8, 1): 1.0}, date(2026, 12, 12)) is None
    assert fr.estimate_balance({**ACC, "balance_date": None}, {date(2026, 9, 1): 1.0}, date(2026, 12, 12)) is None


def test_inactive_account_gets_no_deposits_and_pension_is_rough():
    est = fr.estimate_balance(
        {**ACC, "kind": "pension", "is_active": False, "fee_balance_pct": 0.0},
        {date(2026, 9, 1): 1.0},
        date(2026, 12, 12),
    )
    assert est["estimated_balance_ils"] == 101000.0 and est["deposits_ils"] == 0
    assert est["rough"] is True


def test_summary_and_brief_show_estimate():
    members = [{"id": 1, "display_name": "עידן"}]
    accounts = [
        {**ACC, "id": 1, "member_id": 1, "monthly_deposit_ils": 0.0,
         "estimate": fr.estimate_balance({**ACC, "monthly_deposit_ils": 0, "fee_balance_pct": 0},
                                         {date(2026, 9, 1): 2.0}, date(2026, 12, 12))},
        {"id": 2, "member_id": 1, "kind": "pension", "balance_ils": 50000.0, "estimate": None},
    ]
    s = logic.summarize(members, accounts, [])
    h = s["household"]
    assert h["savings_total_ils"] == 150000.0
    assert h["estimated_total_ils"] == 152000.0 and h["estimate_change_ils"] == 2000.0
    assert h["estimate_known"] and h["estimate_as_of"] == date(2026, 9, 30)
    he = finance_brief_lines(s, [], [], "he")
    assert any("עד 09/2026: ₪152,000 (+₪2,000 מאז הייבוא)" in x for x in he)
    en = finance_brief_lines(s, [], [], "en")
    assert any("through 09/2026" in x for x in en)


# ─── importers pick up the fund number ───────────────────────────────────────


def test_excel_import_reads_fund_number():
    rows = [
        ["שם החברה המנהלת", "סוג מוצר", "מספר חשבון", "מסלול השקעה", "קוד מסלול השקעה", "סה\"כ חיסכון", "תאריך נכונות"],
        ["אלטשולר שחם", "קרן השתלמות", "777000", "מניות", "1360", "45000", "30/11/2026"],
        ["הפניקס", "קופת גמל", "4242", "כללי", "לא ידוע", "8000", "30/11/2026"],
    ]
    out = parse_upload("mislaka.xlsx", make_xlsx(rows))
    assert out["rows"][0]["fund_id"] == "1360" and out["rows"][0]["track_name"] == "מניות"
    assert out["rows"][1]["fund_id"] is None


def test_xml_import_reads_fund_number():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<Mimshak><YeshutYatzran><SHEM-YATZRAN>מגדל</SHEM-YATZRAN><Mutzarim><Mutzar>
<SHEM-TOCHNIT>מגדל השתלמות</SHEM-TOCHNIT>
<HeshbonotOPolisot><HeshbonOPolisa>
  <MISPAR-POLISA-O-HESHBON>9988776655</MISPAR-POLISA-O-HESHBON>
  <KOD-MEZAHE-YATZRAN>520004896</KOD-MEZAHE-YATZRAN>
  <KOD-MASLUL-HASHKAA>7944</KOD-MASLUL-HASHKAA>
  <TOTAL-CHISACHON-MTZBR>10000</TOTAL-CHISACHON-MTZBR>
</HeshbonOPolisa></HeshbonotOPolisot></Mutzar></Mutzarim></YeshutYatzran></Mimshak>""".encode()
    out = parse_upload("m.xml", xml)
    assert out["rows"][0]["fund_id"] == "7944"


# ─── data.gov.il client (faked) ──────────────────────────────────────────────


def _fake_ckan(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        action = request.url.path.rsplit("/", 1)[-1]
        p = request.url.params
        if action == "package_search":
            q = p["q"]
            if "פנסיה" in q:
                return httpx.Response(200, json={"success": True, "result": {"results": [
                    {"title": "פנסיה נט - תשואות", "name": "pensyanet", "resources": [
                        {"id": "res-pension", "name": "monthly", "datastore_active": True},
                        {"id": "res-nofields", "name": "meta", "datastore_active": True},
                    ]},
                ]}})
            return httpx.Response(200, json={"success": True, "result": {"results": []}})
        if action == "datastore_search":
            rid = p["resource_id"]
            if p.get("limit") == "0":
                fields = [{"id": f} for f in ("FUND_ID", "REPORT_PERIOD", "MONTHLY_YIELD", "FUND_NAME")]
                if rid == "res-nofields":
                    fields = [{"id": "X"}]
                return httpx.Response(200, json={"success": True, "result": {"fields": fields}})
            if "filters" in p:
                fid = json.loads(p["filters"])["FUND_ID"]
                if fid == 404:
                    return httpx.Response(200, json={"success": True, "result": {"records": []}})
                return httpx.Response(200, json={"success": True, "result": {"records": [
                    {"FUND_ID": fid, "REPORT_PERIOD": 202609, "MONTHLY_YIELD": 1.0, "FUND_NAME": "מסלול"},
                    {"FUND_ID": fid, "REPORT_PERIOD": 202610, "MONTHLY_YIELD": 2.0, "FUND_NAME": "מסלול"},
                ]}})
            if "q" in p:
                return httpx.Response(200, json={"success": True, "result": {"records": [
                    {"FUND_ID": 1360, "REPORT_PERIOD": 202609, "MONTHLY_YIELD": 1.0, "FUND_NAME": "ילין מניות"},
                    {"FUND_ID": 1360, "REPORT_PERIOD": 202610, "MONTHLY_YIELD": 1.0, "FUND_NAME": "ילין מניות"},
                    {"FUND_ID": 2000, "REPORT_PERIOD": 202610, "MONTHLY_YIELD": 1.0, "FUND_NAME": "ילין כללי"},
                ]}})
        return httpx.Response(404, json={"success": False})

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def _clear_cache():
    fr._resource_cache.clear()
    yield
    fr._resource_cache.clear()


def test_discovery_picks_resource_with_the_right_fields(monkeypatch):
    monkeypatch.setitem(fr.DEFAULT_RESOURCE_IDS, "pension", None)
    monkeypatch.setitem(fr.DEFAULT_RESOURCE_IDS, "insurance", None)
    calls = []
    client = _fake_ckan(calls)
    found = fr.discover_resources(client, "pension")
    assert [c["resource_id"] for c in found] == ["res-pension"]
    assert fr.resource_id_for(client, "pension") == "res-pension"
    n = len(calls)
    assert fr.resource_id_for(client, "pension") == "res-pension" and len(calls) == n  # cached
    assert fr.resource_id_for(client, "insurance") is None


def test_discovery_prefers_the_current_resource():
    # Real catalogue order (seen on Dec 12 2026): oldest resource listed first.
    cands = [
        {"resource_id": "old", "resource": "נתוני הפנסיה נט לשנת 1999-2022", "title_match": True},
        {"resource_id": "y23", "resource": "נתוני הפנסיה נט לשנת 2023", "title_match": True},
        {"resource_id": "now", "resource": "נתוני הפנסיה נט לשנים 2024-היום", "title_match": True},
        {"resource_id": "gemel", "resource": "נתוני הגמל נט לשנים 2024-היום", "title_match": False},
    ]
    assert [c["resource_id"] for c in sorted(cands, key=fr._candidate_rank)] == ["now", "y23", "old", "gemel"]


def test_built_in_ids_are_the_current_resources():
    assert fr.DEFAULT_RESOURCE_IDS == {
        "gemel": "a30dcbea-a1d2-482c-ae29-8f781f5025fb",
        "pension": "6d47d6b5-cb08-488b-b333-f1e717b1e1bd",
        "insurance": "c6c62cc7-fe02-4b18-8f3e-813abfbb4647",
    }


def test_fetch_uses_numeric_filter_and_gemel_default_resource():
    calls = []
    rows = fr.fetch_fund(_fake_ckan(calls), "gemel", "1360")
    assert [r["monthly_yield_pct"] for r in rows] == [1.0, 2.0]
    req = calls[-1]
    assert req.url.params["resource_id"] == fr.DEFAULT_RESOURCE_IDS["gemel"]
    assert json.loads(req.url.params["filters"]) == {"FUND_ID": 1360}


def test_search_returns_one_row_per_fund():
    out = fr.search_funds(_fake_ckan([]), "gemel", "ילין")
    assert out == [
        {"fund_id": "2000", "fund_name": "ילין כללי", "latest_period": date(2026, 10, 1)},
        {"fund_id": "1360", "fund_name": "ילין מניות", "latest_period": date(2026, 10, 1)},
    ]


def test_sync_stores_once_and_household_gets_estimate(db, monkeypatch):  # noqa: F811
    from app.api import finance as api
    from app.schemas.finance import FundIdIn

    monkeypatch.setattr(api, "today_local", lambda: date(2026, 12, 12))
    me = fm.HouseholdMember(owner_user_id="idan", display_name="עידן", relation="self", linked_user_id="idan")
    db.add(me)
    db.flush()
    acc = fm.SavingsAccount(
        member_id=me.id, kind="hishtalmut", provider="חברה", account_ref="***1234",
        balance_ils=100000.0, balance_date=date(2026, 8, 31),
    )
    lost = fm.SavingsAccount(member_id=me.id, kind="gemel", provider="אחרת", account_ref="***9", fund_id="404")
    db.add_all([acc, lost])
    db.commit()

    api.set_account_fund(acc.id, FundIdIn(fund_id="1360"), db=db, user_id="idan")
    with pytest.raises(HTTPException):  # not in this household
        api.set_account_fund(acc.id, FundIdIn(fund_id="1111"), db=db, user_id="stranger")

    h = api.load_household(db, "idan")
    report = fr.sync_returns(db, h["accounts"], client=_fake_ckan([]))
    assert report["funds"] == 2 and report["new_rows"] == 2
    assert report["errors"] == [{"source": "gemel", "fund_id": "404", "error": "not found"}]
    # A second sync within 20h skips the fresh fund; forced, it changes nothing.
    calls = []
    again = fr.sync_returns(db, h["accounts"], client=_fake_ckan(calls))
    assert again["new_rows"] == 0 and all("1360" not in str(c.url) for c in calls)
    assert fr.sync_returns(db, h["accounts"], client=_fake_ckan([]), force=True)["new_rows"] == 0

    out = api.get_household(db=db, user_id="idan")
    a = next(x for x in out["accounts"] if x["id"] == acc.id)
    assert a["fund_id"] == "1360"
    assert a["estimate"]["months"] == 2
    assert a["estimate"]["estimated_balance_ils"] == round(100000 * 1.01 * 1.02, 2)
    assert out["summary"]["household"]["estimate_known"] is True


def test_sync_is_a_no_op_when_turned_off(db, monkeypatch):  # noqa: F811
    class _S:
        fund_returns_enabled = False

    monkeypatch.setattr(fr, "get_settings", lambda: _S())
    calls = []
    r = fr.sync_returns(db, [{"kind": "gemel", "fund_id": "1360"}], client=_fake_ckan(calls))
    assert r["fetched"] == 0 and calls == []
