"""V30: private-by-default reports and a secret-guarded cron trigger."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.api.deliveries as deliveries
from app.api.reports import ShareRequest, get_report, share_report


class FakeDB:
    def __init__(self, rows):
        self.rows = rows
        self.commits = 0

    def get(self, model, key):
        return self.rows.get(key)

    def commit(self):
        self.commits += 1


def _report(user_id="owner", shared=False):
    from datetime import datetime, timezone

    return SimpleNamespace(
        id="r1",
        user_id=user_id,
        shared=shared,
        generated_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
        confidence_flag="high",
        raw_result={"summary_narrative": "x"},
    )


# ─── GET /api/reports/{id} ───────────────────────────────────────────


def test_owner_can_read_private_report():
    out = get_report("r1", db=FakeDB({"r1": _report()}), current_user="owner")
    assert out["report_id"] == "r1" and out["shared"] is False


@pytest.mark.parametrize("caller", [None, "stranger"])
def test_private_report_is_404_for_others(caller):
    with pytest.raises(HTTPException) as e:
        get_report("r1", db=FakeDB({"r1": _report()}), current_user=caller)
    assert e.value.status_code == 404


def test_shared_report_is_readable_without_login():
    out = get_report("r1", db=FakeDB({"r1": _report(shared=True)}), current_user=None)
    assert out["shared"] is True


def test_old_demo_user_reports_are_private_like_any_other():
    db = FakeDB({"r1": _report(user_id="idan_demo")})
    with pytest.raises(HTTPException) as e:
        get_report("r1", db=db, current_user=None)
    assert e.value.status_code == 404


def test_unknown_report_is_404():
    with pytest.raises(HTTPException) as e:
        get_report("nope", db=FakeDB({}), current_user="owner")
    assert e.value.status_code == 404


# ─── POST /api/reports/{id}/share ────────────────────────────────────


def test_owner_can_share_and_unshare():
    r = _report()
    db = FakeDB({"r1": r})
    assert share_report("r1", ShareRequest(), db=db, current_user="owner")["shared"]
    assert r.shared is True
    share_report("r1", ShareRequest(shared=False), db=db, current_user="owner")
    assert r.shared is False


def test_stranger_cannot_share():
    r = _report()
    with pytest.raises(HTTPException) as e:
        share_report("r1", ShareRequest(), db=FakeDB({"r1": r}), current_user="x")
    assert e.value.status_code == 404
    assert r.shared is False


# ─── /api/run-due-deliveries ─────────────────────────────────────────


def _settings(secret):
    return SimpleNamespace(cron_secret=secret)


def test_cron_trigger_off_without_a_configured_secret(monkeypatch):
    monkeypatch.setattr(deliveries, "get_settings", lambda: _settings(None))
    with pytest.raises(HTTPException) as e:
        deliveries.require_cron_secret("anything")
    assert e.value.status_code == 503


@pytest.mark.parametrize("sent", [None, "", "wrong"])
def test_cron_trigger_rejects_a_missing_or_wrong_secret(monkeypatch, sent):
    monkeypatch.setattr(deliveries, "get_settings", lambda: _settings("s3cret"))
    with pytest.raises(HTTPException) as e:
        deliveries.require_cron_secret(sent)
    assert e.value.status_code == 401


def test_cron_trigger_runs_with_the_right_secret(monkeypatch):
    monkeypatch.setattr(deliveries, "get_settings", lambda: _settings("s3cret"))
    deliveries.require_cron_secret("s3cret")  # no raise

    async def fake_dispatch():
        return {"due": 0}

    monkeypatch.setattr(deliveries, "dispatch_due", fake_dispatch)
    assert asyncio.run(deliveries.run_due_deliveries(None)) == {"due": 0}
