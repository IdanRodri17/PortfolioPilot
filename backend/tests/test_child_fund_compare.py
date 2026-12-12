"""Child savings: linking a fund number and comparing it with its peers."""

from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import children as children_api
from app.db import finance_models as fm
from app.db.base import Base
from app.db.child_models import ChildSaving
from app.db.models import User
from app.finance import child_fund_compare as cfc
from app.finance import reminders
from app.schemas.children import ChildIn

TODAY = date(2026, 12, 12)
END = date(2026, 10, 1)  # newest published month
MED = "{} חסכון לכל ילד מסלול חוסכים המעדיפים סיכון בינוני"


def months(n: int, end: date = END) -> list[date]:
    return [cfc._prev_month(end, i) for i in range(n)]


def flat(pct_year: float, n: int = 60, end: date = END) -> dict[date, float]:
    m = ((1 + pct_year / 100) ** (1 / 12) - 1) * 100
    return {p: m for p in months(n, end)}


def group(own_pct: float, peers: list[float], n: int = 60):
    returns = {"100": flat(own_pct, n)}
    names = {"100": MED.format("קופה א")}
    for i, p in enumerate(peers):
        fid = str(200 + i)
        returns[fid] = flat(p, n)
        names[fid] = MED.format(f"קופה {i}")
    return returns, names


# ─── names ───────────────────────────────────────────────────────────────────


def test_child_fund_names_and_risk():
    assert cfc.is_child_fund("הפניקס חיסכון לכל ילד מסלול חוסכים המעדיפים סיכון מועט")
    assert cfc.is_child_fund("מיטב חסכון לכל הילד")
    assert not cfc.is_child_fund("מיטב השתלמות כללי")
    assert cfc.risk_of("... סיכון מועט") == "low"
    assert cfc.risk_of("... סיכון בינוני") == "medium"
    assert cfc.risk_of("... סיכון מוגבר") == "high"
    assert cfc.risk_of("... סיכון גבוה") == "high"
    assert cfc.risk_of("... מסלול הלכה") == "halacha"
    assert cfc.risk_of("... מסלול שריעה") == "sharia"


# ─── compare (pure) ──────────────────────────────────────────────────────────


def test_window_return_compounds_and_needs_every_month():
    r = flat(6.0, 36)
    assert cfc.yearly(cfc.window_return(r, END, 36), 36) == pytest.approx(6.0, abs=1e-9)
    del r[months(36)[10]]
    assert cfc.window_return(r, END, 36) is None


def test_clear_laggard_gets_a_switch_recommendation():
    returns, names = group(4.0, [5.5, 6.0, 6.2, 5.8, 6.5])
    c = cfc.compare("100", returns, names)
    assert c["status"] == "switch" and c["risk"] == "medium" and c["window_months"] == 36
    assert c["rank"] == 6 and c["group_size"] == 6
    assert c["alternatives"][0]["fund_id"] == "204"  # 6.5%
    assert c["alternatives"][0]["gap_pts"] == pytest.approx(2.5, abs=0.01)
    assert "כדאי לשקול לעבור" in cfc.summary_he("יעל", c)


def test_small_gap_is_not_a_switch():
    returns, names = group(5.6, [5.9, 6.0, 6.1, 5.5, 6.2])
    c = cfc.compare("100", returns, names)
    assert c["status"] == "ok"
    returns, names = group(5.4, [5.9, 6.0, 5.85, 5.2, 6.1])
    assert cfc.compare("100", returns, names)["status"] == "consider"
    assert "אין סיבה לעבור" in cfc.summary_he("יעל", cfc.compare("100", *group(6.3, [5.0, 5.5, 6.0])))


def test_only_same_risk_peers_count():
    returns, names = group(4.0, [6.0, 6.0])
    returns["900"] = flat(12.0)
    names["900"] = "קופה ז חסכון לכל ילד מסלול חוסכים המעדיפים סיכון מוגבר"
    returns["901"] = flat(12.0)
    names["901"] = "קופה ח השתלמות מסלול בינוני"  # not a child fund
    c = cfc.compare("100", returns, names)
    assert c["group_size"] == 3
    assert {a["fund_id"] for a in c["alternatives"]} == {"200", "201"}


def test_short_history_uses_12_months_or_waits():
    returns, names = group(4.0, [6.0, 6.5, 6.2, 6.4], n=20)
    c = cfc.compare("100", returns, names)
    assert c["window_months"] == 12 and c["status"] == "switch"
    returns, names = group(4.0, [6.0, 6.5], n=8)
    assert cfc.compare("100", returns, names)["status"] == "short_history"


def test_missing_and_odd_funds():
    assert cfc.compare("100", {}, {})["status"] == "no_data"
    assert cfc.compare("100", {"100": flat(5)}, {"100": "מיטב השתלמות"})["status"] == "not_child_fund"
    assert cfc.compare("100", *group(4.0, [6.0]))["status"] == "few_peers"


def test_reminder_once_per_period_and_only_on_switch():
    c = cfc.compare("100", *group(4.0, [5.5, 6.0, 6.2, 5.8, 6.5]))
    r = cfc.compare_reminder({"id": 7, "name": "יעל", "compare_every_months": 12}, c, TODAY)
    assert r["key"] == "child_fund:7:12m2026" and r["member_id"] is None
    assert "תשואות עבר לא מבטיחות" in r["body_he"]
    r6 = cfc.compare_reminder({"id": 7, "name": "יעל", "compare_every_months": 6}, c, TODAY)
    assert r6["key"] == "child_fund:7:6m4053"  # Jul-Dec 2026
    ok = cfc.compare("100", *group(6.3, [5.0, 5.5, 6.0]))
    assert cfc.compare_reminder({"id": 7, "name": "יעל"}, ok, TODAY) is None


def test_next_check():
    assert cfc.next_check(TODAY, 12) == date(2027, 1, 1)
    assert cfc.next_check(TODAY, 6) == date(2027, 1, 1)
    assert cfc.next_check(date(2026, 3, 4), 6) == date(2026, 7, 1)
    assert cfc.next_check(TODAY, 24) == date(2028, 1, 1)


# ─── DB + API ────────────────────────────────────────────────────────────────


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(
        engine,
        tables=[User.__table__, fm.HouseholdMember.__table__, ChildSaving.__table__, fm.FundMonthlyReturn.__table__],
    )
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    s.add_all([User(id=u, name=u, risk_profile="balanced", watchlist=[]) for u in ("idan", "ravid")])
    s.add(fm.HouseholdMember(owner_user_id="idan", display_name="רביד", relation="spouse", linked_user_id="ravid"))
    s.commit()
    yield s
    s.close()


def _store(db, returns, names, fetched=None):
    fetched = fetched or datetime.now(timezone.utc)
    for fid, r in returns.items():
        for p, y in r.items():
            db.add(fm.FundMonthlyReturn(source="gemel", fund_id=fid, period=p, monthly_yield_pct=y,
                                        fund_name=names.get(fid), fetched_at=fetched))
    db.commit()


def test_schema_fund_id():
    assert ChildIn(name="x", birth_date=date(2020, 1, 1), fund_id="11312").fund_id == "11312"
    with pytest.raises(ValueError):
        ChildIn(name="x", birth_date=date(2020, 1, 1), fund_id="12a")
    with pytest.raises(ValueError):
        ChildIn(name="x", birth_date=date(2020, 1, 1), compare_every_months=5)
    assert ChildIn(name="x", birth_date=date(2020, 1, 1), held_at="bank", fund_id="11312").fund_id is None


def test_api_shows_the_comparison(db, monkeypatch):
    monkeypatch.setattr(children_api, "today_local", lambda: TODAY)
    _store(db, *group(4.0, [5.5, 6.0, 6.2, 5.8, 6.5]))
    child = children_api.add_child(
        ChildIn(name="יעל", birth_date=date(2020, 1, 1), fund_id="100"), db=db, user_id="ravid"
    )
    fc = child["fund_compare"]
    assert fc["status"] == "switch" and fc["next_check"] == date(2027, 1, 1)
    assert fc["summary_he"].startswith("ב-3 שנים")
    [c] = children_api.list_children(db=db, user_id="idan")["children"]
    assert c["fund_id"] == "100" and c["fund_compare"]["rank"] == 6
    other = children_api.add_child(ChildIn(name="נועם", birth_date=date(2022, 1, 1)), db=db, user_id="idan")
    assert other["fund_compare"] is None


def test_household_reminder(db):
    _store(db, *group(4.0, [5.5, 6.0, 6.2, 5.8, 6.5]))
    db.add(ChildSaving(owner_user_id="idan", name="יעל", birth_date=date(2020, 1, 1), fund_id="100",
                       compare_every_months=12))
    db.add(ChildSaving(owner_user_id="idan", name="גדול", birth_date=date(2004, 1, 1), fund_id="100",
                       compare_every_months=12))  # past 21: no nudge
    db.commit()
    rs = reminders._child_fund_reminders(db, "idan", TODAY)
    assert [r["title_he"] for r in rs] == ["החיסכון לכל ילד של יעל: יש קופות שהניבו יותר"]


def test_peers_fresh_ignores_a_fund_refreshed_alone(db):
    old = datetime.now(timezone.utc) - timedelta(days=40)
    returns, names = group(4.0, [5.5, 6.0, 6.2])
    _store(db, returns, names, fetched=old)
    assert cfc.peers_fresh(db) is False
    for r in db.query(fm.FundMonthlyReturn).filter(fm.FundMonthlyReturn.fund_id == "100"):
        r.fetched_at = datetime.now(timezone.utc)
    db.commit()
    assert cfc.peers_fresh(db) is False
    for r in db.query(fm.FundMonthlyReturn):
        r.fetched_at = datetime.now(timezone.utc)
    db.commit()
    assert cfc.peers_fresh(db) is True


def test_sync_pages_and_filters_child_funds(db, monkeypatch):
    monkeypatch.setattr(cfc.fund_returns, "resource_id_for", lambda client, source: "rid")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        calls.append(params)
        if params.get("filters"):  # the linked fund the name search missed
            recs = [{"FUND_ID": 555, "FUND_NAME": "קופה ט חסכון לכל ילד סיכון בינוני",
                     "REPORT_PERIOD": 202610, "MONTHLY_YIELD": 0.4}]
        elif params["offset"] == "0":
            recs = [{"FUND_ID": 100 + i, "FUND_NAME": MED.format("x"), "REPORT_PERIOD": 202610,
                     "MONTHLY_YIELD": 0.5} for i in range(2)] + [
                {"FUND_ID": 9, "FUND_NAME": "מגדל השתלמות ילדים", "REPORT_PERIOD": 202610, "MONTHLY_YIELD": 1}
            ]
        else:
            recs = [{"FUND_ID": 300, "FUND_NAME": MED.format("y"), "REPORT_PERIOD": 202609, "MONTHLY_YIELD": 0.1}]
        return httpx.Response(200, json={"success": True, "result": {"records": recs}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    rows = cfc.fetch_child_funds(client, page=3)
    assert {r["fund_id"] for r in rows} == {"100", "101", "300"}
    assert [c["offset"] for c in calls] == ["0", "3"]
    calls.clear()
    monkeypatch.setattr(cfc, "fetch_child_funds", lambda c: rows)
    report = cfc.sync_child_peers(db, ["555"], client=client, force=True)
    assert report["funds"] == 4 and report["new_rows"] == 4
    assert cfc.compare_for(db, ["555"])["555"]["fund_name"].startswith("קופה ט")
