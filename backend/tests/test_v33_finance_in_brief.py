"""V33: household finance lines in the weekly brief.

The lines come from the user's imported savings/insurance data (plain Python,
never the LLM). A user with no household gets no section, and a failure while
loading it never stops the brief.
"""

from datetime import date

from app.db import finance_models as fm
from app.delivery.digest_renderers import (
    render_digest_email,
    render_digest_telegram,
    to_plain_text,
)
from app.finance import brief as fbrief
from app.graph.digest.logic import build_brief_facts

# Reuse the SQLite fixture (and its JSONB shim) from the V32 tests.
from tests.test_v32_household_finance import db  # noqa: F401


def _brief_facts():
    m = {"price": 100.0, "change_24h_percent": 0.0}
    return build_brief_facts(
        holdings={"SPY": 10.0},
        market={"SPY": m},
        week_changes={"SPY": 1.0},
        benchmarks=[],
        week_snapshot=None,
        sectors={"SPY": "Technology"},
        watchlist_changes={},
        events=[],
        concentration_pct=None,
        fx_usd_ils=3.6,
        as_of="2026-12-13",
    )


def test_brief_renders_finance_section_when_present():
    facts = _brief_facts()
    facts["finance_lines"] = ["חסכונות ארוכי טווח של משק הבית: ₪100,000.", "ביטוחים: ₪50 בחודש."]
    text = to_plain_text(render_digest_telegram(facts, {}, "http://x", "he"))
    assert "💼 הכסף של הבית" in text and "₪100,000" in text
    # the section sits above the not-advice footer
    assert text.index("הכסף של הבית") < text.index("לא ייעוץ השקעות")
    assert "₪50 בחודש" in render_digest_email(facts, {}, "http://x", "he")


def test_brief_without_finance_lines_has_no_section():
    text = to_plain_text(render_digest_telegram(_brief_facts(), {}, "http://x", "he"))
    assert "הכסף של הבית" not in text


def test_finance_lines_for_user_reads_household(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(fbrief, "SessionLocal", lambda: _NoClose(db))
    # No household yet: nothing, and no rows are created.
    assert fbrief.finance_lines_for_user("idan", "he") == []
    assert db.query(fm.HouseholdMember).count() == 0

    me = fm.HouseholdMember(owner_user_id="idan", display_name="עידן", relation="self", linked_user_id="idan")
    db.add(me)
    db.flush()
    acc = fm.SavingsAccount(
        member_id=me.id, kind="hishtalmut", provider="חברה", account_ref="***1234",
        balance_ils=100000.0, balance_date=date(2026, 11, 30),
    )
    db.add(acc)
    db.flush()
    db.add(fm.SavingsBalancePoint(account_id=acc.id, as_of=date(2026, 8, 31), balance_ils=95000.0))
    db.add(fm.SavingsBalancePoint(account_id=acc.id, as_of=date(2026, 11, 30), balance_ils=100000.0))
    db.commit()

    lines = fbrief.finance_lines_for_user("idan", "he")
    assert any("₪100,000" in x for x in lines)
    assert any("מאז הייבוא הקודם: +₪5,000" in x for x in lines)


def test_finance_lines_never_break_the_brief(monkeypatch):
    monkeypatch.setattr(fbrief, "SessionLocal", lambda: _Broken())
    assert fbrief.finance_lines_for_user("idan", "he") == []


class _NoClose:
    def __init__(self, s):
        self._s = s

    def __getattr__(self, name):
        return getattr(self._s, name)

    def close(self):
        pass


class _Broken:
    def query(self, *a, **k):
        raise RuntimeError("db down")

    def close(self):
        pass
