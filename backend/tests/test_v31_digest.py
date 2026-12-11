"""V31: daily pulse + weekly brief (digest_graph). No network, no DB, no LLM."""

import asyncio
from datetime import date, datetime, time, timezone

import pandas as pd
import pytest

from app.delivery.digest_dispatcher import digest_kind_for
from app.delivery.digest_renderers import (
    render_digest_email,
    render_digest_telegram,
    to_plain_text,
)
from app.delivery.dispatcher import _is_due
from app.db.models import DeliveryPreference
from app.graph.digest import nodes
from app.graph.digest.builder import build_digest_graph
from app.graph.digest.logic import (
    allowed_numbers,
    build_brief_facts,
    build_pulse_facts,
    check_narrative,
    pick_focus,
    unknown_numbers,
)
from app.schemas.delivery import DeliveryPreferenceRequest
from app.tools.stock_data import change_from_history, events_from_calendar


def _m(price, chg=0.0):
    return {"price": price, "change_24h_percent": chg}


# ─── facts ─────────────────────────────────────────────────────────────


def test_pulse_buying_a_new_stock_is_not_a_gain():
    prev = {
        "taken_at": datetime(2026, 12, 10, 6, tzinfo=timezone.utc),
        "holdings": {"AAPL": 10.0},
        "prices": {"AAPL": 100.0},
        "total_usd": 1000.0,
    }
    facts = build_pulse_facts(
        holdings={"AAPL": 10.0, "MSFT": 5.0},  # MSFT bought since yesterday
        market={"AAPL": _m(102.0, 2.0), "MSFT": _m(200.0, 0.5)},
        benchmarks=[{"name": "S&P 500", "symbol": "SPY", "change_pct": 0.4}],
        prev_snapshot=prev,
        events=[],
        fx_usd_ils=3.6,
        as_of="2026-12-11",
    )
    c = facts["change"]
    assert c["basis"] == "snapshot" and c["since"] == "2026-12-10"
    assert c["market_move_usd"] == 20.0  # 10 * (102 - 100), not +1020
    assert c["market_move_pct"] == 2.0
    assert c["flows_usd"] == 1000.0
    assert facts["total_usd"] == 2020.0 and facts["total_ils"] == 7272.0
    assert [m["symbol"] for m in facts["movers"]] == ["AAPL"]  # MSFT under 2%
    assert facts["quiet"] is False


def test_pulse_without_snapshot_estimates_from_24h_and_detects_quiet_day():
    facts = build_pulse_facts(
        holdings={"AAPL": 10.0},
        market={"AAPL": _m(100.0, 0.2)},
        benchmarks=[],
        prev_snapshot=None,
        events=[],
        fx_usd_ils=None,
        as_of="2026-12-11",
    )
    assert facts["change"]["basis"] == "estimate"
    assert facts["change"]["market_move_pct"] == pytest.approx(0.2, abs=0.01)
    assert facts["change"]["flows_usd"] is None
    assert facts["total_ils"] is None
    assert facts["quiet"] is True
    assert pick_focus(facts) == []


def test_brief_facts():
    facts = build_brief_facts(
        holdings={"NVDA": 10.0, "TEVA.TA": 100.0, "BTC": 0.01},
        market={"NVDA": _m(150.0), "TEVA.TA": _m(5.0), "BTC": _m(90000.0)},
        week_changes={"NVDA": 6.0, "TEVA.TA": -3.0, "BTC": None},
        benchmarks=[
            {"name": "S&P 500", "symbol": "SPY", "change_pct": 1.1},
            {"name": "TA-125", "symbol": "^TA125.TA", "change_pct": None},
        ],
        week_snapshot=None,
        sectors={"NVDA": "Technology", "TEVA.TA": "Healthcare", "BTC": "Crypto"},
        watchlist_changes={"META": 4.0, "NVDA": 6.0, "AMD": None},
        events=[{"symbol": "NVDA", "type": "earnings", "date": "2026-12-15"}],
        concentration_pct=None,
        fx_usd_ils=None,
        as_of="2026-12-13",
    )
    assert facts["best"]["symbol"] == "NVDA" and facts["worst"]["symbol"] == "TEVA.TA"
    assert facts["change"]["basis"] == "estimate"
    assert facts["sectors"][0] == {"sector": "Technology", "pct": 51.7}
    assert facts["concentration"][0]["symbol"] == "NVDA"  # 51.7% >= default 35%
    assert facts["watchlist"] == [{"symbol": "META", "change_pct": 4.0}]  # not holdings
    assert [b["symbol"] for b in facts["benchmarks"]] == ["SPY"]
    assert pick_focus(facts) == ["NVDA", "TEVA.TA"]


# ─── the number guardrail ─────────────────────────────────────────────


def test_check_narrative_drops_invented_numbers_and_foreign_symbols():
    facts = {"kind": "pulse", "as_of": "2026-12-11", "movers": [{"symbol": "NVDA", "change_pct": 4.1}]}
    narrative = {
        "headline": "NVDA led the day, ahead of the S&P 500",
        "mover_notes": [
            {"symbol": "NVDA", "note": "Up 4.1% on chip demand"},
            {"symbol": "TSLA", "note": "Not in the portfolio"},
        ],
        "personal_note": "Your target is 12%",
    }
    clean, problems = check_narrative(narrative, facts, ["NVDA"])
    assert clean["headline"].startswith("NVDA led")
    assert clean["mover_notes"] == [{"symbol": "NVDA", "note": "Up 4.1% on chip demand"}]
    assert "personal_note" not in clean
    assert len(problems) == 2


def test_number_matching_tolerates_rounding_and_dates():
    allowed = allowed_numbers({"x": 4.14, "total": 12345.67, "as_of": "2026-12-11"})
    assert unknown_numbers("about 4% today, $12,345.67, 11.12", allowed) == []
    assert unknown_numbers("up 7%", allowed) == ["7"]


# ─── the graph, end to end (fakes for market, news and the LLM) ───────


class FakeWriter:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def invoke(self, inputs):
        self.calls.append(inputs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return nodes.DigestNarrative(**reply)


def _market_inputs(chg_nvda=4.0, chg_aapl=0.1):
    return {
        "market": {"NVDA": _m(150.0, chg_nvda), "AAPL": _m(200.0, chg_aapl)},
        "fx_usd_ils": None,
        "events": [],
        "benchmarks": [{"name": "S&P 500", "symbol": "SPY", "change_pct": 0.3}],
    }


@pytest.fixture
def fakes(monkeypatch):
    news_calls = []

    def fake_news(task):
        news_calls.append(task["symbol"])
        return [{"title": f"{task['symbol']} headline", "content": "story"}]

    monkeypatch.setattr(nodes, "_news_sync", fake_news)
    return news_calls


def _run(state):
    graph = build_digest_graph(store=None)
    return asyncio.run(graph.ainvoke(state))


_STATE = {
    "user_id": "u1",
    "kind": "pulse",
    "language": "he",
    "holdings": {"NVDA": 10.0, "AAPL": 5.0},
    "as_of": "2026-12-11",
}


def test_graph_quiet_day_skips_news_and_llm(monkeypatch, fakes):
    monkeypatch.setattr(nodes, "_fetch_market_sync", lambda s: _market_inputs(0.1, 0.1))
    writer = FakeWriter([])
    monkeypatch.setattr(nodes, "_get_writer", lambda: writer)
    out = _run(dict(_STATE))
    assert out["facts"]["quiet"] is True
    assert fakes == [] and writer.calls == []


def test_graph_news_only_for_movers_and_one_retry_on_bad_number(monkeypatch, fakes):
    monkeypatch.setattr(nodes, "_fetch_market_sync", lambda s: _market_inputs())
    writer = FakeWriter(
        [
            {"headline": "NVDA קפצה 9%", "mover_notes": [{"symbol": "NVDA", "note": "ביקוש לשבבים"}]},
            {"headline": "NVDA הובילה היום", "mover_notes": [{"symbol": "NVDA", "note": "ביקוש לשבבים"}]},
        ]
    )
    monkeypatch.setattr(nodes, "_get_writer", lambda: writer)
    out = _run(dict(_STATE))
    assert fakes == ["NVDA"]  # AAPL moved 0.1%, no search
    assert len(writer.calls) == 2  # rejected once for the invented 9%
    assert "9" in writer.calls[1]["feedback"]
    assert out["narrative"]["headline"] == "NVDA הובילה היום"
    assert out["guardrail_problems"] == []


def test_graph_gives_up_after_retry_and_keeps_numbers(monkeypatch, fakes):
    monkeypatch.setattr(nodes, "_fetch_market_sync", lambda s: _market_inputs())
    bad = {"headline": "up 9%", "mover_notes": [{"symbol": "NVDA", "note": "chips"}]}
    writer = FakeWriter([bad, bad])
    monkeypatch.setattr(nodes, "_get_writer", lambda: writer)
    out = _run(dict(_STATE))
    assert len(writer.calls) == 2
    assert "headline" not in out["narrative"]
    assert out["narrative"]["mover_notes"] == [{"symbol": "NVDA", "note": "chips"}]
    text = to_plain_text(render_digest_telegram(out["facts"], out["narrative"], "http://x", "he"))
    assert "NVDA ▲ +4.00% · chips" in text and "9%" not in text


def test_graph_llm_down_still_renders(monkeypatch, fakes):
    monkeypatch.setattr(nodes, "_fetch_market_sync", lambda s: _market_inputs())
    writer = FakeWriter([RuntimeError("connection error")])
    monkeypatch.setattr(nodes, "_get_writer", lambda: writer)
    out = _run(dict(_STATE))
    assert out["narrative"] == {} and out["llm_error"]
    assert "NVDA" in render_digest_telegram(out["facts"], out["narrative"], "http://x", "he")


def test_graph_market_outage_goes_to_error_handler(monkeypatch, fakes):
    def boom(state):
        raise RuntimeError("yahoo down")

    monkeypatch.setattr(nodes, "_fetch_market_sync", boom)
    out = _run(dict(_STATE))
    assert out["facts"]["total_usd"] == 0 and out["facts"]["quiet"] is True


# ─── rendering ─────────────────────────────────────────────────────────


def test_renderers_hebrew_pulse_and_brief():
    pulse = build_pulse_facts(
        holdings={"AAPL": 10.0},
        market={"AAPL": _m(100.0, 0.1)},
        benchmarks=[],
        prev_snapshot=None,
        events=[],
        fx_usd_ils=None,
        as_of="2026-12-11",
    )
    tg = render_digest_telegram(pulse, {}, "http://x", "he")
    assert "הדופק היומי" in tg and "יום שקט" in tg and "11.12" in tg

    brief = build_brief_facts(
        holdings={"NVDA": 10.0, "AAPL": 5.0},
        market={"NVDA": _m(150.0), "AAPL": _m(200.0)},
        week_changes={"NVDA": 6.0, "AAPL": -2.0},
        benchmarks=[{"name": "S&P 500", "symbol": "SPY", "change_pct": 1.0}],
        week_snapshot=None,
        sectors={"NVDA": "Technology", "AAPL": "Technology"},
        watchlist_changes={},
        events=[{"symbol": "AAPL", "type": "earnings", "date": "2026-12-15"}],
        concentration_pct=None,
        fx_usd_ils=3.6,
        as_of="2026-12-13",
    )
    narrative = {"headline": "שבוע טוב", "week_summary": "NVDA סחבה את התיק."}
    text = to_plain_text(render_digest_telegram(brief, narrative, "http://x", "he"))
    assert "התדריך השבועי" in text and "הכי טוב: NVDA +6.00%" in text
    assert "AAPL דוח רבעוני 15.12" in text and "לא ייעוץ השקעות" in text
    email = render_digest_email(brief, narrative, "http://x", "he")
    assert 'dir="rtl"' in email and "שבוע טוב" in email


# ─── schedule ──────────────────────────────────────────────────────────


def test_digest_kind_for():
    assert digest_kind_for(6, 6) == "brief"  # Sunday
    assert digest_kind_for(0, 6) is None  # Monday: nothing traded Sunday
    assert digest_kind_for(1, 6) == "pulse"
    assert digest_kind_for(5, 5) == "brief"  # brief on Saturday replaces the pulse


def _pref(**kw):
    base = dict(
        user_id="u1",
        enabled=True,
        cadence="daily",
        digest_mode="pulse_brief",
        brief_weekday=6,
        send_time_local=time(8, 0),
        timezone="Asia/Jerusalem",
        last_sent_at=None,
    )
    base.update(kw)
    return DeliveryPreference(**base)


def test_is_due_pulse_brief():
    tue_9 = datetime(2026, 12, 15, 7, 0, tzinfo=timezone.utc)  # 09:00 Jerusalem
    mon_9 = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)
    assert _is_due(_pref(), tue_9) is True
    assert _is_due(_pref(), mon_9) is False
    assert _is_due(_pref(last_sent_at=tue_9), tue_9) is False


def test_schema_pulse_brief():
    body = DeliveryPreferenceRequest(
        deliver_email=True,
        cadence="daily",
        send_time_local="08:00",
        timezone="Asia/Jerusalem",
        digest_mode="pulse_brief",
        brief_weekday=5,
    )
    assert body.brief_weekday == 5
    with pytest.raises(ValueError):
        DeliveryPreferenceRequest(
            deliver_email=True, cadence="daily", send_time_local="08:00",
            timezone="Asia/Jerusalem", digest_mode="pulse_brief", brief_weekday=7,
        )


# ─── tools (pure parts) ────────────────────────────────────────────────


def test_change_from_history():
    idx = pd.to_datetime(["2026-12-01", "2026-12-04", "2026-12-08", "2026-12-11"])
    closes = pd.Series([100.0, 110.0, 120.0, 121.0], index=idx)
    assert change_from_history(closes, 7) == 10.0  # vs Dec 4
    assert change_from_history(closes.iloc[-2:], 7) is None


def test_events_from_calendar():
    cal = {
        "Earnings Date": [date(2026, 12, 15), date(2026, 12, 19)],
        "Ex-Dividend Date": date(2027, 1, 20),
    }
    out = events_from_calendar(cal, "AAPL", date(2026, 12, 13), 7)
    assert out == [{"symbol": "AAPL", "type": "earnings", "date": "2026-12-15"}]
    assert events_from_calendar(None, "AAPL", date(2026, 12, 13), 7) == []


def test_percent_cannot_hide_behind_a_date_part():
    allowed = allowed_numbers({"x": 4.14, "as_of": "2026-12-11"})
    assert unknown_numbers("ב-11.12 התיק עלה 4%", allowed) == []
    assert unknown_numbers("יעד של 12%", allowed) == ["12"]
    assert unknown_numbers("רווח של $12", allowed) == ["12"]


# ─── the send boundary ─────────────────────────────────────────────────


@pytest.mark.parametrize("scheduled", [True, False])
def test_quiet_scheduled_pulse_sends_nothing_but_manual_does(monkeypatch, fakes, scheduled):
    from app.delivery import digest_dispatcher as dd
    from app.graph.digest import builder

    monkeypatch.setattr(nodes, "_fetch_market_sync", lambda s: _market_inputs(0.1, 0.1))
    monkeypatch.setattr(builder, "digest_graph", build_digest_graph(store=None))
    monkeypatch.setattr(
        dd,
        "_load_context",
        lambda uid, kind, now: {
            "language": "he", "holdings": {"NVDA": 10.0, "AAPL": 5.0}, "watchlist": [],
            "prev_snapshot": None, "week_snapshot": None, "concentration_pct": None,
            "as_of": "2026-12-11", "deliver_telegram": True, "chat_id": "1",
            "deliver_email": False, "email": None,
        },
    )
    sent, stamped, snaps = [], [], []
    monkeypatch.setattr(dd, "send_telegram_message", lambda chat, html: sent.append(html))
    monkeypatch.setattr(dd, "_stamp_last_sent", lambda uid, now: stamped.append(uid))
    monkeypatch.setattr(dd, "save_snapshot", lambda *a, **k: snaps.append(a))

    out = asyncio.run(
        dd.run_digest("u1", "pulse", send=True, stamp_last_sent=True, skip_quiet=scheduled)
    )
    assert stamped == ["u1"]  # the day is done either way
    if scheduled:
        assert out["skipped"] == "quiet" and sent == [] and snaps == []
    else:
        assert out["channels"] == {"telegram": "sent"} and "יום שקט" in sent[0]
