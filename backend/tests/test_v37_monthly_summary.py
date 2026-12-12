"""V37: the monthly summary — a 30-day brief on the 1st of the month."""

import asyncio
from datetime import datetime, timezone

from app.delivery import digest_dispatcher as dd
from app.delivery.digest_dispatcher import digest_kind_for
from app.delivery.digest_renderers import digest_subject, render_digest_telegram, to_plain_text
from app.delivery.dispatcher import _is_due
from app.graph.digest import builder, logic, nodes
from app.graph.digest.builder import build_digest_graph
from app.schemas.delivery import DeliveryPreferenceRequest

from tests.test_v31_digest import FakeWriter, _m, _pref, fakes  # noqa: F401


def test_first_of_month_is_monthly_whatever_the_weekday():
    assert digest_kind_for(0, 6, 1) == "monthly"  # a Monday the 1st
    assert digest_kind_for(6, 6, 1) == "monthly"  # replaces the Sunday brief
    assert digest_kind_for(6, 6, 2) == "brief"
    assert digest_kind_for(0, 6, 2) is None


def test_is_due_monthly_modes():
    first_9 = datetime(2027, 1, 1, 7, 0, tzinfo=timezone.utc)  # Friday 09:00 Jerusalem
    second_9 = datetime(2027, 1, 2, 7, 0, tzinfo=timezone.utc)
    mon_first = datetime(2027, 2, 1, 7, 0, tzinfo=timezone.utc)  # a Monday
    assert _is_due(_pref(digest_mode="monthly"), first_9) is True
    assert _is_due(_pref(digest_mode="monthly"), second_9) is False
    assert _is_due(_pref(digest_mode="monthly", last_sent_at=first_9), first_9) is False
    # pulse_brief normally skips Mondays, but not the 1st
    assert _is_due(_pref(), mon_first) is True


def test_schema_accepts_monthly():
    body = DeliveryPreferenceRequest(
        deliver_email=True, cadence="daily", send_time_local="08:00",
        timezone="Asia/Jerusalem", digest_mode="monthly",
    )
    assert body.digest_mode == "monthly"


def test_monthly_facts_and_rendering():
    facts = logic.build_brief_facts(
        holdings={"VOO": 10.0, "QQQ": 5.0},
        market={"VOO": _m(500.0, 0.2), "QQQ": _m(450.0, -0.1)},
        week_changes={"VOO": 3.0, "QQQ": -1.5},
        benchmarks=[{"name": "S&P 500", "symbol": "SPY", "change_pct": 2.0}],
        week_snapshot=None,
        sectors={"VOO": "Funds", "QQQ": "Funds"},
        watchlist_changes={},
        events=[],
        concentration_pct=None,
        fx_usd_ils=3.6,
        fx_change_pct=-2.0,
        as_of="2026-12-01",
        kind="monthly",
    )
    assert facts["kind"] == "monthly" and facts["period_days"] == 30
    facts["finance_lines"] = ["כל הכסף של הבית: ₪500,000."]
    text = to_plain_text(render_digest_telegram(facts, {}, "http://x", "he"))
    assert "הסיכום החודשי · נובמבר 2026" in text
    assert "החודש (הערכה לפי המחירים)" in text
    assert "כל הכסף של הבית" in text and "לא ייעוץ השקעות" in text
    assert digest_subject("monthly", "he", facts).startswith("הסיכום החודשי של הכסף · ")


def test_monthly_graph_uses_30_day_windows(monkeypatch, fakes):  # noqa: F811
    seen = {}

    def fake_change(symbol, days):
        seen.setdefault(days, []).append(symbol)
        return 1.0

    monkeypatch.setattr(nodes, "fetch_period_change", fake_change)
    monkeypatch.setattr(nodes, "_fetch_market", lambda h: {s: _m(100.0, 0.0) for s in h})
    monkeypatch.setattr(nodes, "usd_ils_rate", lambda: 3.6)
    monkeypatch.setattr(nodes, "fx_rate_is_live", lambda: True)
    monkeypatch.setattr(nodes, "upcoming_events", lambda s, today, days: [])
    monkeypatch.setattr(nodes, "get_sector", lambda s: "Funds")
    writer = FakeWriter([{"headline": "חודש טוב"}])
    monkeypatch.setattr(nodes, "_get_writer", lambda: writer)
    state = {"user_id": "u1", "kind": "monthly", "language": "he",
             "holdings": {"VOO": 1.0}, "as_of": "2026-12-01"}
    out = asyncio.run(build_digest_graph(store=None).ainvoke(state))
    assert set(seen) == {30}  # holdings, benchmarks and the dollar, all 30 days
    assert out["facts"]["kind"] == "monthly"


def test_run_digest_monthly_gets_finance_lines(monkeypatch, fakes):  # noqa: F811
    monkeypatch.setattr(nodes, "_fetch_market_sync", lambda s: {
        "market": {"VOO": _m(500.0, 0.0)}, "fx_usd_ils": 3.6, "fx_change_pct": 0.5,
        "events": [], "benchmarks": [], "week_changes": {"VOO": 2.0},
        "watchlist_changes": {}, "sectors": {"VOO": "Funds"},
    })
    monkeypatch.setattr(nodes, "_get_writer", lambda: FakeWriter([{"headline": "x"}]))
    monkeypatch.setattr(builder, "digest_graph", build_digest_graph(store=None))
    loads = []

    def fake_ctx(uid, kind, now):
        loads.append(kind)
        return {"language": "he", "holdings": {"VOO": 10.0}, "watchlist": [],
                "prev_snapshot": None, "week_snapshot": None, "concentration_pct": None,
                "as_of": "2026-12-01", "deliver_telegram": False, "chat_id": None,
                "deliver_email": False, "email": None}

    monkeypatch.setattr(dd, "_load_context", fake_ctx)
    calls = []
    monkeypatch.setattr(dd, "finance_lines_for_user",
                        lambda uid, lang, portfolio_usd=None, usd_ils=None, include_goals=False: calls.append((portfolio_usd, usd_ils, include_goals)) or ["שורה"])
    out = asyncio.run(dd.run_digest("u1", "monthly", send=False))
    assert loads == ["monthly"] and calls == [(5000.0, 3.6, True)]
    assert "שורה" in out["text"]
