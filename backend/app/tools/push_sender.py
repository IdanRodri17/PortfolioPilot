"""Web Push sender (V51).

Sends a short notification (title, one line, a link) to every installed app or
browser a user subscribed from. It sits beside telegram_sender / email_sender
and is called from the same places: threshold alerts, household reminders and
the pulse / weekly brief.

Push is an extra, short nudge: the full message still goes by Telegram or
email. A user with no subscription, or a server with no VAPID keys, gets
nothing and nothing fails.

Make keys once with:

    python -m app.tools.push_sender genkeys

and put the three printed lines in backend/.env.
"""

import base64
import json
import logging
import sys
from datetime import datetime, timezone

from app.core.config import get_settings
from app.db.base import SessionLocal
from app.db.push_models import PushSubscription

logger = logging.getLogger(__name__)

# Push services cap the payload at about 4KB; keep well under it.
_MAX_BODY = 240
_TTL_SECONDS = 24 * 60 * 60


def push_configured() -> bool:
    s = get_settings()
    return bool(s.vapid_public_key and s.vapid_private_key and s.vapid_subject)


def build_payload(title: str, body: str, url: str = "/finance", tag: str | None = None) -> str:
    """The JSON the service worker reads in its push handler."""
    body = " ".join((body or "").split())
    if len(body) > _MAX_BODY:
        body = body[: _MAX_BODY - 1].rstrip() + "…"
    data = {"title": title, "body": body, "url": url if url.startswith("/") else "/finance"}
    if tag:
        data["tag"] = tag
    return json.dumps(data, ensure_ascii=False)


def _is_gone(exc: Exception) -> bool:
    """A 404/410 from the push service means the subscription is dead."""
    resp = getattr(exc, "response", None)
    return getattr(resp, "status_code", None) in (404, 410)


def _webpush(**kwargs):
    # Imported lazily so the app (and the tests) don't need pywebpush loaded
    # until a push is actually sent.
    from pywebpush import webpush

    return webpush(**kwargs)


def send_push_to_user(user_id: str, title: str, body: str, url: str = "/finance", tag: str | None = None) -> str | None:
    """Send one notification to each of the user's subscriptions.

    Returns None when there is nothing to do (push not configured or the user
    has no subscription), "sent" when at least one device got it, otherwise
    "failed: ...". Synchronous; callers run it with asyncio.to_thread.
    """
    if not push_configured():
        return None
    s = get_settings()
    db = SessionLocal()
    try:
        subs = db.query(PushSubscription).filter(PushSubscription.user_id == user_id).all()
        if not subs:
            return None
        payload = build_payload(title, body, url, tag)
        ok, errors, dead = 0, [], []
        for sub in subs:
            try:
                _webpush(
                    subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                    data=payload,
                    vapid_private_key=s.vapid_private_key,
                    vapid_claims={"sub": s.vapid_subject},
                    ttl=_TTL_SECONDS,
                )
                sub.last_sent_at = datetime.now(timezone.utc)
                ok += 1
            except Exception as exc:  # noqa: BLE001 — one device can't sink the rest
                if _is_gone(exc):
                    dead.append(sub)
                else:
                    logger.warning("push: send failed for %s — %s", user_id, exc)
                    errors.append(str(exc)[:200])
        for sub in dead:
            db.delete(sub)
        db.commit()
        if ok:
            return "sent"
        if errors:
            return f"failed: {errors[0]}"
        return None  # every subscription was gone; nothing left to send to
    finally:
        db.close()


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def generate_vapid_keys() -> tuple[str, str]:
    """(public, private) as base64url: the raw P-256 point and the raw key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    private = _b64url(key.private_numbers().private_value.to_bytes(32, "big"))
    public = _b64url(
        key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    return public, private


if __name__ == "__main__":
    if sys.argv[1:] == ["genkeys"]:
        pub, priv = generate_vapid_keys()
        print(f"VAPID_PUBLIC_KEY={pub}")
        print(f"VAPID_PRIVATE_KEY={priv}")
        print("VAPID_SUBJECT=mailto:you@example.com")
    else:
        print("usage: python -m app.tools.push_sender genkeys")
