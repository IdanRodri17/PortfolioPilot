"""V35: clearer pulse/brief messages — shekels first in Hebrew, the dollar's
part of the move, funds treated as funds, and the subject carries the number."""

import pytest

from app.delivery.digest_renderers import (
    digest_subject,
    render_digest_email,
    render_digest_telegram,
    to_plain_text,
)
from app.delivery.renderers import (
    render_change_digest_email,
    render_change_digest_telegram,
)
from app.graph.digest.logic import build_brief_facts, build_pulse_facts
from app.tools.stock_data import FUND_SECTOR, is_tase_fund_number


def _m(price, change=0.0):
    return {"price": price, "change_24h_percent": change}


def _index_brief(**kw):
    args = dict(
        holdings={"CSPX": 10.0},
        market={"CSPX": _m(700.0)},
        week_changes={"CSPX": 1.0},
        benchmarks=[{"name": "S&P 500", "symbol": "SPY", "change_pct": 1.0}],
        week_snapshot=None,
        sectors={"CSPX": FUND_SECTOR},
        watchlist_changes={},
        events=[],
        concentration_pct=None,
        fx_usd_ils=3.5,
        fx_change_pct=-2.0,
        as_of="2026-12-13",
    )
    args.update(kw)
    return build_brief_facts(**args)


def test_shekel_move_compounds_with_the_dollar():
    f = _index_brief()
    c = f["change"]
    assert c["market_move_pct"] == pytest.approx(1.0, abs=0.01)
    # 1.01 * 0.98 - 1 = -1.02%: the index rose, but in shekels the week was down
    assert c["ils_move_pct"] == pytest.approx(-1.02, abs=0.01)
    assert f["total_ils"] == 24500.0
    assert c["ils_move"] == pytest.approx(24500 - 24500 / (1 - 0.0102), abs=1)
    assert f["fx"] == {"usd_ils": 3.5, "change_pct": -2.0}


def test_no_shekel_move_without_the_dollars_change():
    f = _index_brief(fx_change_pct=None)
    assert f["change"]["ils_move_pct"] is None and f["fx"]["change_pct"] is None
    f = _index_brief(fx_usd_ils=None)
    assert f["change"]["ils_move_pct"] is None and f["fx"] is None


def test_a_single_index_fund_gets_no_noise():
    f = _index_brief()
    assert f["all_funds"] is True
    assert f["concentration"] == []  # 100% in an S&P 500 fund isn't a red flag
    assert f["sectors"] == []  # "Funds 100%" says nothing
    assert f["best"] is None and f["worst"] is None  # would repeat the total


def test_a_single_stock_still_gets_flagged():
    f = _index_brief(
        holdings={"NVDA": 10.0},
        market={"NVDA": _m(150.0)},
        week_changes={"NVDA": 1.0},
        sectors={"NVDA": "Technology"},
    )
    assert f["concentration"][0]["symbol"] == "NVDA"


def test_hebrew_brief_leads_with_shekels_and_explains_the_dollar():
    f = _index_brief()
    text = to_plain_text(render_digest_telegram(f, {"headline": "שבוע ירוק"}, "http://x", "he"))
    assert "שווי התיק: ₪24,500 · $7,000" in text
    assert "▼ -1.02%" in text  # the shekel move leads
    assert "בדולרים +1.00%, הדולר ירד 2.00% מול השקל." in text
    assert "S&P 500 +1.00%" in text
    assert "הכי טוב" not in text and "⚠️" not in text
    email = render_digest_email(f, {"headline": "שבוע ירוק"}, "http://x", "he")
    assert 'dir="rtl"' in email and "₪24,500" in email and "שבוע ירוק" in email


def test_english_keeps_dollars_first():
    f = _index_brief()
    text = to_plain_text(render_digest_telegram(f, {}, "http://x", "en"))
    assert "Portfolio value: $7,000 · ₪24,500" in text
    assert "In shekels -1.02%" in text and "the dollar fell 2.00% against the shekel" in text


def test_sections_have_headings_in_telegram():
    f = _index_brief(events=[{"symbol": "CSPX", "type": "ex_dividend", "date": "2026-12-16"}])
    f["finance_lines"] = ["חסכונות ארוכי טווח של משק הבית: ₪100,000."]
    text = to_plain_text(render_digest_telegram(f, {}, "http://x", "he"))
    assert "💼 הכסף של הבית\nחסכונות" in text
    assert "📅 בשבוע הקרוב\n• CSPX יום אקס דיבידנד 16.12" in text
    assert text.index("הכסף של הבית") < text.index("לא ייעוץ השקעות")


def test_subject_carries_the_move_and_the_value():
    f = _index_brief()
    assert digest_subject("brief", "he", f) == "התדריך השבועי של התיק · ▼ -1.02% · ₪24,500"
    assert digest_subject("brief", "he") == "התדריך השבועי של התיק"
    quiet = build_pulse_facts(
        holdings={"CSPX": 10.0},
        market={"CSPX": _m(700.0, 0.1)},
        benchmarks=[],
        prev_snapshot=None,
        events=[],
        fx_usd_ils=None,
        as_of="2026-12-11",
    )
    assert digest_subject("pulse", "en", quiet) == "Your daily pulse · $7,000"


def test_israeli_fund_numbers_are_funds():
    assert is_tase_fund_number("5124573.TA")
    assert not is_tase_fund_number("TEVA.TA") and not is_tase_fund_number("5124573")


def test_change_digest_reads_dates_and_shekels():
    digest = {
        "total_usd": 12414.32,
        "total_ils": 44690.0,
        "value_delta_pct": 11.24,
        "value_delta_usd": 1254.25,
        "prev_date": "2026-06-26",
        "movers": [{"symbol": "TEVA.TA", "change_24h_percent": 0.4}],
        "notable": True,
    }
    tg = render_change_digest_telegram(digest, "http://x", lang="he")
    assert "התיק מאז 26.06.2026" in tg and "בערך ₪44,690 בשקלים." in tg
    email = render_change_digest_email(digest, "http://x", lang="he")
    assert "since" not in email and "26.06.2026" in email and 'width="60%"' in email
