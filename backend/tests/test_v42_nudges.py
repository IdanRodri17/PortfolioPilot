"""V42: proactive nudge engine + money calendar."""

import asyncio
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException

from app.api import finance as finance_api
from app.api import nudges as nudges_api
from app.db import finance_models as fm
from app.db.child_models import ChildSaving
from app.db.models import DeliveryPreference, User
from app.db.forgotten_models import ForgottenMoneyCheck
from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.delivery.digest_renderers import render_digest_telegram, to_plain_text
from app.finance import money_calendar as cal
from app.finance import nudges
from app.finance import reminders as job
from app.finance.render import render_reminders_email, render_reminders_telegram

from tests.test_v32_household_finance import db as _base_db  # noqa: F401
from tests.test_v33_finance_in_brief import _NoClose, _brief_facts

TZ = ZoneInfo("Asia/Jerusalem")


@pytest.fixture
def db(_base_db):  # noqa: F811
    bind = _base_db.get_bind()
    for t in (ChildSaving.__table__, ReserveServiceYear.__table__, ForgottenMoneyCheck.__table__,
              TaxProfile.__table__, TaxCreditYear.__table__):
        t.create(bind, checkfirst=True)
    return _base_db


def rem(key, kind="tax", member=None, **extra):
    return {"key": key, "member_id": member, "kind": kind, "title_he": f"כותרת {key}", "body_he": "גוף",
            "title_en": f"Title {key}", "body_en": "body", **extra}


# ─── calendar ────────────────────────────────────────────────────────────────


def test_calendar_only_shows_what_applies():
    bare = {e["code"] for e in cal.events_between(date(2027, 1, 1), date(2027, 12, 31), {})}
    assert {"form101", "bank_statement", "tax_year_end"} <= bare
    assert not bare & {"child_savings_report", "pension_annual_report", "reserve_household_sep"}
    full = cal.events_between(date(2027, 1, 1), date(2027, 12, 31),
                              {"has_pension": True, "has_child_savings": True, "reserve_years": {2027}})
    codes = [e["code"] for e in full]
    assert {"child_savings_report", "pension_annual_report", "pension_quarterly_q4",
            "reserve_household_sep", "reserve_household_dec"} <= set(codes)
    assert [e["date"] for e in full] == sorted(e["date"] for e in full)
    assert all(e["source_url"].startswith("https://") for e in full)


def test_feb_dates_follow_leap_years():
    feb = {e["code"]: e["date"] for e in cal.events_between(date(2028, 2, 1), date(2028, 3, 1), {"has_pension": True})}
    assert feb["bank_statement"] == date(2028, 2, 29) and feb["pension_quarterly_q4"] == date(2028, 2, 29)


def test_year_end_text_names_the_closing_years():
    e = next(e for e in cal.events_between(date(2026, 12, 1), date(2026, 12, 31)) if e["code"] == "tax_year_end")
    assert "על 2020" in e["body_he"] and "על 2019" in e["body_he"] and "של 2021" in e["body_he"]


def test_calendar_reminder_windows():
    # 30 days ahead of Dec 31 the year-end reminder starts; it carries a due date.
    r = {x["key"]: x for x in cal.calendar_reminders(date(2026, 12, 1))}
    assert r["cal:tax_year_end:2026-12-31"]["due_date"] == date(2026, 12, 31)
    assert "cal:tax_year_end:2026-12-31" not in {x["key"] for x in cal.calendar_reminders(date(2026, 11, 30))}
    # "it should have arrived" events start on their date, with no due date.
    feb = {x["key"]: x for x in cal.calendar_reminders(date(2027, 3, 2))}
    assert feb["cal:bank_statement:2027-02-28"]["due_date"] is None
    assert not cal.calendar_reminders(date(2027, 3, 25))  # bank window over, pension report not yet
    # calendar-only events never become reminders
    assert not [x for x in cal.calendar_reminders(date(2027, 1, 31)) if "form101" in x["key"]]


# ─── engine ──────────────────────────────────────────────────────────────────


def test_due_dates_inferred_from_keys():
    t = date(2026, 12, 12)
    assert nudges.enrich(rem("refund_deadline:2020:1"), t)["due_date"] == date(2026, 12, 31)
    assert nudges.enrich(rem("dec_checklist:2026:1"), t)["days_left"] == 19
    assert nudges.enrich(rem("policy_end:5:2026-12-15", "insurance"), t)["priority"] == 1
    assert nudges.enrich(rem("form101:2027:1"), t)["due_date"] is None
    assert nudges.enrich(rem("refund_deadline:bad:1"), t)["due_date"] is None


def test_snooze_dismiss_restore():
    t = date(2026, 12, 12)
    st = nudges.snooze(nudges.empty_state(), "a", t + timedelta(days=7))
    st = nudges.dismiss(st, "b", datetime(2026, 12, 12, 10, 0))
    shown, hidden = nudges.split_visible([rem("a"), rem("b"), rem("c")], st, t)
    assert [r["key"] for r in shown] == ["c"]
    assert {r["key"]: r["hidden"]["reason"] for r in hidden} == {"a": "snoozed", "b": "dismissed"}
    # the snooze ends by itself
    shown, _ = nudges.split_visible([rem("a")], st, t + timedelta(days=7))
    assert [r["key"] for r in shown] == ["a"]
    st = nudges.restore(st, "b")
    assert "b" not in st["dismissed"]


def test_weekly_cap_holds_back_but_urgent_always_goes():
    now = datetime(2026, 12, 12, 10, 0, tzinfo=TZ)
    st = nudges.empty_state()
    st["weekly_cap"] = 2
    st["sent_log"] = [(now - timedelta(days=1)).isoformat()]  # one already this week
    many = [rem(f"x{i}", "savings") for i in range(4)] + [rem("dec_checklist:2026:1")]  # due in 19 days
    many.append(rem("policy_end:9:2026-12-15", "insurance"))  # due in 3 days -> urgent
    send, held = nudges.pick_to_send(many, {}, st, now)
    keys = [r["key"] for r in send]
    assert keys[0] == "policy_end:9:2026-12-15"
    assert len(send) == 1 and len(held) == 5  # cap 2 - 1 sent this week - 1 urgent = no room
    # a send log older than a week doesn't count
    st["sent_log"] = [(now - timedelta(days=8)).isoformat()]
    send, held = nudges.pick_to_send(many, {}, st, now)
    assert len(send) == 2


def test_last_call_goes_once_before_the_deadline():
    now = datetime(2026, 12, 29, 10, 0, tzinfo=TZ)
    r = rem("refund_deadline:2020:1", member=1)
    sent = {1: {"refund_deadline:2020:1": "2026-11-01T10:00:00+02:00"}}
    send, _ = nudges.pick_to_send([r], sent, nudges.empty_state(), now)
    assert [x["key"] for x in send] == ["refund_deadline:2020:1:last"]
    assert send[0]["title_he"].startswith("תזכורת אחרונה:")
    sent[1]["refund_deadline:2020:1:last"] = now.isoformat()
    assert nudges.pick_to_send([r], sent, nudges.empty_state(), now)[0] == []
    # dismissed: no last call
    st = nudges.dismiss(nudges.empty_state(), "refund_deadline:2020:1", now)
    del sent[1]["refund_deadline:2020:1:last"]
    assert nudges.pick_to_send([r], sent, st, now)[0] == []


def test_state_is_robust_and_pruned():
    st = nudges.normalize_state({"snoozed": "junk", "sent_log": [1, "x"], "weekly_cap": 999})
    assert st == {"snoozed": {}, "dismissed": {}, "sent_log": ["x"], "weekly_cap": nudges.DEFAULT_WEEKLY_CAP}
    now = datetime(2026, 12, 12, 10, 0, tzinfo=TZ)
    assert nudges.sent_in_last_week(st, now) == 0  # "x" is not a date: ignored
    st = nudges.record_sent({"sent_log": [(now - timedelta(days=30)).isoformat()]}, 2, now)
    assert len(st["sent_log"]) == 2
    st = nudges.dismiss(nudges.snooze(st, "old", date(2026, 12, 1)), "gone", now)
    st = nudges.prune(st, live_keys=set(), today=date(2026, 12, 12))
    assert st["snoozed"] == {} and st["dismissed"] == {}


def test_digest_lines_by_kind():
    t = date(2026, 12, 29)
    items, _ = nudges.split_visible(
        [rem("refund_deadline:2020:1"), rem("dec_checklist:2026:1"), rem("form101:2027:1")],
        nudges.empty_state(), t,
    )
    pulse = nudges.digest_lines(items, "pulse", "he")
    assert sorted(pulse) == ["כותרת dec_checklist:2026:1: עוד 2 ימים (31/12)", "כותרת refund_deadline:2020:1: עוד 2 ימים (31/12)"]
    brief = nudges.digest_lines(items, "brief", "he")
    assert brief[-1] == "עוד תזכורת אחת פתוחה בדף הכספים."
    assert nudges.digest_lines(items, "brief", "en")[-1] == "1 more open reminder on the finance page."
    assert nudges.digest_lines([], "brief", "he") == []
    today = nudges.split_visible([rem("policy_end:1:2026-12-29")], nudges.empty_state(), t)[0]
    assert nudges.digest_lines(today, "pulse", "he") == ["כותרת policy_end:1:2026-12-29: היום"]


def test_brief_renders_deadline_section():
    facts = _brief_facts()
    facts["nudge_lines"] = ["סוף שנת המס: עוד 5 ימים (31/12)"]
    text = to_plain_text(render_digest_telegram(facts, None, "http://x", lang="he"))
    assert "מועדי כסף קרובים" in text and "עוד 5 ימים" in text


def test_reminder_message_shows_due_date_and_source():
    r = nudges.enrich(rem("cal:tax_year_end:2026-12-31", due_date=date(2026, 12, 31), source_url="https://example.org/a?b=1&c=2"), date(2026, 12, 12))
    tg = render_reminders_telegram([r], "http://x", "he")
    assert "עד 31/12/2026" in tg and 'href="https://example.org/a?b=1&amp;c=2"' in tg and "מקור" in tg
    assert "עד 31/12/2026" in render_reminders_email([r], "http://x", "he")
    plain = render_reminders_telegram([rem("x")], "http://x", "he")
    assert "מקור" not in plain


# ─── job + API against SQLite ───────────────────────────────────────────────


def _setup(db):
    db.add(DeliveryPreference(user_id="idan", deliver_telegram=True, send_time_local=time(8, 0)))
    db.get(User, "idan").telegram_chat_id = "42"
    db.commit()
    finance_api.get_household(db=db, user_id="idan")  # creates the self member
    return db.query(fm.HouseholdMember).first()


def test_job_sends_calendar_reminder_and_respects_dismiss(db, monkeypatch):
    me = _setup(db)
    db.add(ReserveServiceYear(member_id=me.id, year=2026, days_total=50))
    db.commit()
    sent = []
    monkeypatch.setattr(job, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(job, "send_telegram_message", lambda chat, text: sent.append(text))
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    now = datetime(2026, 12, 20, 10, 0, tzinfo=TZ)
    out = asyncio.run(job.run_for_household("idan", now))
    assert "cal:tax_year_end:2026-12-31" in out["keys"]
    assert "cal:reserve_household_dec:2026-12-31" not in out["keys"]  # "should have arrived": only from Dec 31
    assert "By 31/12/2026" in sent[0]
    db.refresh(me)
    assert len(me.reminder_state["_engine"]["sent_log"]) == out["due"]

    # dismiss the tax-year-end nudge: it disappears from the page and won't last-call
    monkeypatch.setattr(nudges_api, "today_local", lambda: date(2026, 12, 20))
    monkeypatch.setattr(finance_api, "today_local", lambda: date(2026, 12, 20))
    nudges_api.dismiss(nudges_api.KeyIn(key="cal:tax_year_end:2026-12-31"), db=db, user_id="idan")
    page = nudges_api.get_nudges(db=db, user_id="idan")
    assert "cal:tax_year_end:2026-12-31" not in [r["key"] for r in page["open"]]
    assert page["hidden"][0]["hidden"]["reason"] == "dismissed"
    sent.clear()
    out = asyncio.run(job.run_for_household("idan", datetime(2026, 12, 29, 10, 0, tzinfo=TZ)))
    assert not any(k.startswith("cal:tax_year_end") for k in out.get("keys", []))


def test_snooze_resends_after_the_date(db, monkeypatch):
    _setup(db)
    sent = []
    monkeypatch.setattr(job, "SessionLocal", lambda: _NoClose(db))
    monkeypatch.setattr(job, "send_telegram_message", lambda chat, text: sent.append(text))
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    key = "cal:bank_statement:2027-02-28"
    out = asyncio.run(job.run_for_household("idan", datetime(2027, 3, 1, 10, 0, tzinfo=TZ)))
    assert key in out["keys"]
    monkeypatch.setattr(nudges_api, "today_local", lambda: date(2027, 3, 1))
    monkeypatch.setattr(finance_api, "today_local", lambda: date(2027, 3, 1))
    r = nudges_api.snooze(nudges_api.SnoozeIn(key=key, days=7), db=db, user_id="idan")
    assert r["snoozed_until"] == date(2027, 3, 8)
    out = asyncio.run(job.run_for_household("idan", datetime(2027, 3, 3, 10, 0, tzinfo=TZ)))
    assert key not in out.get("keys", [])
    out = asyncio.run(job.run_for_household("idan", datetime(2027, 3, 8, 10, 0, tzinfo=TZ)))
    assert key in out["keys"]


def test_api_guards(db, monkeypatch):
    _setup(db)
    monkeypatch.setattr(finance_api, "live_usd_ils", lambda: 3.5)
    with pytest.raises(HTTPException) as e:
        nudges_api.dismiss(nudges_api.KeyIn(key="nope"), db=db, user_id="idan")
    assert e.value.status_code == 404
    nudges_api.put_settings(nudges_api.SettingsIn(weekly_cap=9), db=db, user_id="stranger")  # own household only
    assert nudges_api.put_settings(nudges_api.SettingsIn(weekly_cap=3), db=db, user_id="idan") == {"weekly_cap": 3}
    assert nudges_api.get_nudges(db=db, user_id="idan")["weekly_cap"] == 3
    with pytest.raises(ValueError):
        nudges_api.SnoozeIn(key="x", days=0)
