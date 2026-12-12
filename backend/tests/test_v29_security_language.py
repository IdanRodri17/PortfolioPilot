"""V29: secure Telegram linking, resume ownership, Hebrew prompt/renderers."""

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.api.telegram as tg
from app.api.generate import ResumeRequest, resume_graph
from app.delivery.renderers import (
    render_change_digest_telegram,
    render_email_html,
    render_telegram_brief,
)
from app.graph.nodes.guardrail import _BANNED_PHRASES
from app.graph.nodes.synthesizer import _format_language_instruction


class FakeDB:
    def __init__(self, rows):
        self.rows = rows
        self.commits = 0

    def get(self, model, key):
        return self.rows.get((model.__name__, key))

    def commit(self):
        self.commits += 1


def _user(**kw):
    base = dict(
        id="u1",
        telegram_chat_id=None,
        telegram_link_code=None,
        telegram_link_expires_at=None,
        language="en",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _update(chat_id, text):
    return {"message": {"chat": {"id": chat_id, "first_name": f"c{chat_id}"}, "text": text}}


# ─── link code parsing ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,code",
    [
        ("/start ABCD2345", "ABCD2345"),
        ("/start@pilot_bot abcd2345", "ABCD2345"),
        ("ABCD2345", "ABCD2345"),
        ("  abcd2345 ", "ABCD2345"),
        ("/start", None),
        ("hello there", None),
        ("", None),
    ],
)
def test_message_code(text, code):
    assert tg._message_code(text) == code


def test_chat_for_code_ignores_the_latest_other_chat():
    updates = [_update(111, "/start ABCD2345"), _update(999, "hi bot")]
    chat = tg._chat_for_code(updates, "ABCD2345")
    assert chat["id"] == 111


def test_new_code_shape():
    code = tg._new_code()
    assert len(code) == 8 and set(code) <= set(tg._CODE_ALPHABET)


# ─── connect endpoint ────────────────────────────────────────────────


def test_connect_binds_only_the_chat_that_sent_the_code(monkeypatch):
    user = _user(
        telegram_link_code="ABCD2345",
        telegram_link_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db = FakeDB({("User", "u1"): user})
    monkeypatch.setattr(
        tg, "get_updates", lambda: [_update(111, "/start ABCD2345"), _update(999, "x")]
    )
    out = tg.connect_telegram("u1", db=db, _owner="u1")
    assert out["telegram_chat_id"] == "111"
    assert user.telegram_link_code is None  # one use only
    assert db.commits == 1


def test_connect_without_code_is_409(monkeypatch):
    db = FakeDB({("User", "u1"): _user()})
    monkeypatch.setattr(tg, "get_updates", lambda: [_update(999, "hi")])
    with pytest.raises(HTTPException) as e:
        tg.connect_telegram("u1", db=db, _owner="u1")
    assert e.value.status_code == 409


def test_connect_with_expired_code_is_409(monkeypatch):
    user = _user(
        telegram_link_code="ABCD2345",
        telegram_link_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db = FakeDB({("User", "u1"): user})
    monkeypatch.setattr(tg, "get_updates", lambda: [_update(111, "/start ABCD2345")])
    with pytest.raises(HTTPException) as e:
        tg.connect_telegram("u1", db=db, _owner="u1")
    assert e.value.status_code == 409
    assert user.telegram_chat_id is None


def test_connect_when_code_not_sent_yet_is_409(monkeypatch):
    user = _user(
        telegram_link_code="ABCD2345",
        telegram_link_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db = FakeDB({("User", "u1"): user})
    # Someone else's code, and a stranger messaging the bot last.
    monkeypatch.setattr(
        tg, "get_updates", lambda: [_update(222, "/start ZZZZ9999"), _update(999, "hi")]
    )
    with pytest.raises(HTTPException) as e:
        tg.connect_telegram("u1", db=db, _owner="u1")
    assert e.value.status_code == 409
    assert user.telegram_chat_id is None


def test_link_code_endpoint_stores_code_and_expiry():
    user = _user()
    db = FakeDB({("User", "u1"): user})
    out = tg.create_link_code("u1", db=db, _owner="u1")
    assert out["code"] == user.telegram_link_code
    assert user.telegram_link_expires_at > datetime.now(timezone.utc)


# ─── resume ownership ────────────────────────────────────────────────


def test_resume_rejects_someone_elses_report():
    db = FakeDB({("Report", "r1"): SimpleNamespace(id="r1", user_id="owner")})
    with pytest.raises(HTTPException) as e:
        asyncio.run(
            resume_graph(
                "r1", ResumeRequest(), graph=None, current_user="intruder", db=db
            )
        )
    assert e.value.status_code == 404


def test_resume_rejects_unknown_report():
    with pytest.raises(HTTPException) as e:
        asyncio.run(
            resume_graph(
                "nope", ResumeRequest(), graph=None, current_user="owner", db=FakeDB({})
            )
        )
    assert e.value.status_code == 404


def test_resume_allows_the_owner():
    db = FakeDB({("Report", "r1"): SimpleNamespace(id="r1", user_id="owner")})
    resp = asyncio.run(
        resume_graph("r1", ResumeRequest(), graph=None, current_user="owner", db=db)
    )
    assert resp.media_type == "text/event-stream"


# ─── Hebrew ──────────────────────────────────────────────────────────


def test_language_instruction_only_for_hebrew():
    assert _format_language_instruction(None) == ""
    assert _format_language_instruction("en") == ""
    assert "Hebrew" in _format_language_instruction("he")


def test_hebrew_overpromises_are_banned():
    assert "תשואה מובטחת" in _BANNED_PHRASES
    assert "ללא סיכון" in _BANNED_PHRASES


_REPORT = {
    "portfolio_valuation": {"total_usd": 1234.5, "change_24h_percent": 1.2},
    "market_insights": [{"asset": "AAPL", "sentiment": "Positive", "summary": "ok"}],
    "rebalancing_recommendations": [
        {"asset": "AAPL", "action": "reduce", "target_change_pct": -5, "rationale": "r"}
    ],
    "summary_narrative": "פסקה ראשונה.\n\nפסקה שנייה.",
    "confidence": 0.8,
}


def test_telegram_brief_in_hebrew():
    text = render_telegram_brief(_REPORT, "http://x", lang="he")
    assert text.startswith("סיכום התיק שלך")
    assert "להקטין AAPL" in text
    assert "1 חיובי" in text


def test_telegram_brief_defaults_to_english():
    assert "your portfolio brief" in render_telegram_brief(_REPORT, "http://x")


def test_email_in_hebrew_is_rtl():
    html = render_email_html(_REPORT, "http://x", lang="he")
    assert '<html lang="he" dir="rtl">' in html
    assert "תובנות שוק" in html and "המלצות לאיזון התיק" in html
    assert "למידע בלבד, לא ייעוץ השקעות." in html
    assert ">Market insights<" not in html  # (the HTML comment stays English)


def test_digest_flows_line_in_hebrew():
    digest = {
        "total_usd": 2100.0,
        "value_delta_pct": 0.0,
        "value_delta_usd": 0.0,
        "prev_date": "2026-12-10",
        "flows_usd": 1000.0,
        "notable": False,
    }
    text = render_change_digest_telegram(digest, "http://x", lang="he")
    assert "הוספת $1,000.00 להחזקות (לא נספר כרווח)." in text
    assert "יום שקט" in text
