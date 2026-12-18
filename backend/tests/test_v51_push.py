"""V51: Web Push — subscriptions API, sender, and the short push texts."""

import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import push as push_api
from app.db.push_models import PushSubscription
from app.delivery.digest_dispatcher import digest_push_text
from app.finance.reminders import push_text
from app.tools import push_sender

from tests.test_v32_household_finance import db as _base_db  # noqa: F401
from tests.test_v33_finance_in_brief import _NoClose

FCM = "https://fcm.googleapis.com/fcm/send/abc123def456ghi789"
KEYS = {"p256dh": "B" + "x" * 86, "auth": "y" * 22}
ON = SimpleNamespace(vapid_public_key="pub", vapid_private_key="priv", vapid_subject="mailto:a@example.com")
OFF = SimpleNamespace(vapid_public_key=None, vapid_private_key=None, vapid_subject=None)


@pytest.fixture
def db(_base_db):  # noqa: F811
    PushSubscription.__table__.create(_base_db.get_bind(), checkfirst=True)
    return _base_db


@pytest.fixture
def push_on(monkeypatch, db):
    monkeypatch.setattr(push_sender, "get_settings", lambda: ON)
    monkeypatch.setattr(push_api, "get_settings", lambda: ON)
    monkeypatch.setattr(push_sender, "SessionLocal", lambda: _NoClose(db))
    return db


# ─── pure helpers ────────────────────────────────────────────────────────────


def test_allowed_endpoint_only_real_push_services():
    assert push_api.allowed_endpoint(FCM)
    assert push_api.allowed_endpoint("https://web.push.apple.com/QGx")
    assert push_api.allowed_endpoint("https://updates.push.services.mozilla.com/wpush/v2/x")
    assert push_api.allowed_endpoint("https://wns2-db5p.notify.windows.com/w/?token=x")
    assert not push_api.allowed_endpoint("http://fcm.googleapis.com/fcm/send/x")
    assert not push_api.allowed_endpoint("https://fcm.googleapis.com:8443/x")
    assert not push_api.allowed_endpoint("https://evil.example.com/push.apple.com")
    assert not push_api.allowed_endpoint("https://169.254.169.254/latest")
    assert not push_api.allowed_endpoint("https://fcm.googleapis.com.evil.com/x")


def test_payload_is_short_and_keeps_links_inside_the_app():
    p = json.loads(push_sender.build_payload("t", "word " * 200, "https://evil.example.com", "x"))
    assert len(p["body"]) <= 240 and p["body"].endswith("…")
    assert p["url"] == "/finance" and p["tag"] == "x"
    assert json.loads(push_sender.build_payload("t", "b", "/invest"))["url"] == "/invest"


def test_push_texts():
    due = [{"title_he": "החזר מס", "title_en": "Tax refund"}, {"title_he": "גמל", "title_en": "Gemel"}]
    assert push_text(due, "he") == ("תזכורת מהבית", "החזר מס (ועוד 1)")
    assert push_text(due[:1], "en") == ("Household reminder", "Tax refund")
    assert digest_push_text("brief", "he", "\n\nשבוע טוב: +1.2%\nעוד") == ("התדריך השבועי", "שבוע טוב: +1.2%")
    assert digest_push_text("pulse", "en", "") == ("Daily pulse", "")


def test_vapid_keys_have_the_browser_format():
    pub, priv = push_sender.generate_vapid_keys()
    assert len(pub) == 87 and pub.startswith("B") and len(priv) == 43


# ─── API ─────────────────────────────────────────────────────────────────────


def test_subscribe_upsert_and_unsubscribe(push_on):
    db = push_on
    body = push_api.SubIn(endpoint=FCM, keys=push_api.SubKeys(**KEYS))
    push_api.subscribe(body, db=db, user_id="idan")
    push_api.subscribe(body, db=db, user_id="idan")  # same browser again: one row
    assert push_api.count_subscriptions(db=db, user_id="idan")["devices"] == 1
    # Someone else can't remove Idan's device.
    assert push_api.unsubscribe(push_api.SubOut(endpoint=FCM), db=db, user_id="ravid")["removed"] == 0
    assert push_api.unsubscribe(push_api.SubOut(endpoint=FCM), db=db, user_id="idan")["removed"] == 1
    assert push_api.count_subscriptions(db=db, user_id="idan")["devices"] == 0


def test_subscribe_rejects_unknown_hosts_and_unconfigured_server(push_on, monkeypatch):
    db = push_on
    bad = push_api.SubIn(endpoint="https://evil.example.com/abcdefghijklmnop", keys=push_api.SubKeys(**KEYS))
    with pytest.raises(HTTPException) as e:
        push_api.subscribe(bad, db=db, user_id="idan")
    assert e.value.status_code == 400
    monkeypatch.setattr(push_api, "push_configured", lambda: False)
    with pytest.raises(HTTPException) as e:
        push_api.subscribe(push_api.SubIn(endpoint=FCM, keys=push_api.SubKeys(**KEYS)), db=db, user_id="idan")
    assert e.value.status_code == 503


# ─── sender ──────────────────────────────────────────────────────────────────


class _Gone(Exception):
    response = SimpleNamespace(status_code=410)


def test_sender_sends_and_drops_dead_devices(push_on, monkeypatch):
    db = push_on
    db.add_all([
        PushSubscription(user_id="idan", endpoint=FCM, **KEYS),
        PushSubscription(user_id="idan", endpoint="https://web.push.apple.com/old", **KEYS),
    ])
    db.commit()
    calls = []

    def fake(**kw):
        calls.append(kw)
        if "apple" in kw["subscription_info"]["endpoint"]:
            raise _Gone()

    monkeypatch.setattr(push_sender, "_webpush", fake)
    assert push_sender.send_push_to_user("idan", "PortfolioPilot", "שלום") == "sent"
    assert len(calls) == 2 and calls[0]["vapid_claims"] == {"sub": "mailto:a@example.com"}
    assert json.loads(calls[0]["data"])["body"] == "שלום"
    assert [s.endpoint for s in db.query(PushSubscription).all()] == [FCM]


def test_sender_is_silent_without_keys_or_devices(push_on, monkeypatch):
    monkeypatch.setattr(push_sender, "_webpush", lambda **kw: pytest.fail("should not send"))
    assert push_sender.send_push_to_user("idan", "t", "b") is None  # no devices
    monkeypatch.setattr(push_sender, "get_settings", lambda: OFF)
    assert push_sender.send_push_to_user("idan", "t", "b") is None  # no keys


def test_sender_reports_a_failure(push_on, monkeypatch):
    db = push_on
    db.add(PushSubscription(user_id="idan", endpoint=FCM, **KEYS))
    db.commit()

    def boom(**kw):
        raise RuntimeError("network down")

    monkeypatch.setattr(push_sender, "_webpush", boom)
    assert push_sender.send_push_to_user("idan", "t", "b").startswith("failed: network down")
