"""Web Push subscriptions API (V51).

  GET    /api/push/public-key     the VAPID public key the browser subscribes with
  GET    /api/push/subscriptions  how many devices this user has turned on
  POST   /api/push/subscriptions  save this browser's subscription (the opt-in)
  DELETE /api/push/subscriptions  remove it (the opt-out)
  POST   /api/push/test           send a test notification to this user's devices

The server later POSTs to the subscription's endpoint, so only the real push
services are accepted (Google, Mozilla, Apple, Microsoft). Anything else would
let a user point the server at an arbitrary URL.
"""

import asyncio
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.core.config import get_settings
from app.db.base import get_db
from app.db.models import User
from app.db.push_models import PushSubscription
from app.tools.push_sender import push_configured, send_push_to_user

router = APIRouter(prefix="/api/push", tags=["push"])

_PUSH_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "web.push.apple.com",
)
_PUSH_HOST_SUFFIXES = (".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")
_MAX_PER_USER = 10


def allowed_endpoint(endpoint: str) -> bool:
    u = urlparse(endpoint)
    if u.scheme != "https" or not u.hostname or u.port not in (None, 443):
        return False
    host = u.hostname.lower()
    return host in _PUSH_HOSTS or host.endswith(_PUSH_HOST_SUFFIXES)


class SubKeys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class SubIn(BaseModel):
    endpoint: str = Field(min_length=20, max_length=1000)
    keys: SubKeys
    user_agent: str | None = Field(default=None, max_length=300)


class SubOut(BaseModel):
    endpoint: str = Field(min_length=20, max_length=1000)


@router.get("/public-key")
def public_key() -> dict:
    s = get_settings()
    return {"enabled": push_configured(), "public_key": s.vapid_public_key if push_configured() else None}


@router.get("/subscriptions")
def count_subscriptions(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    n = db.query(PushSubscription).filter(PushSubscription.user_id == user_id).count()
    return {"devices": n, "enabled": push_configured()}


@router.post("/subscriptions")
def subscribe(body: SubIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    if not push_configured():
        raise HTTPException(status_code=503, detail="Push is not set up on the server.")
    if not allowed_endpoint(body.endpoint):
        raise HTTPException(status_code=400, detail="Unknown push service.")
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=404, detail="User not found.")
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == body.endpoint).one_or_none()
    if row is None:
        if db.query(PushSubscription).filter(PushSubscription.user_id == user_id).count() >= _MAX_PER_USER:
            raise HTTPException(status_code=400, detail="Too many devices.")
        row = PushSubscription(endpoint=body.endpoint)
        db.add(row)
    # The same browser signing in as someone else moves the subscription to them.
    row.user_id = user_id
    row.p256dh = body.keys.p256dh
    row.auth = body.keys.auth
    row.user_agent = body.user_agent
    db.commit()
    return {"ok": True}


@router.delete("/subscriptions")
def unsubscribe(body: SubOut, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    n = (
        db.query(PushSubscription)
        .filter(PushSubscription.endpoint == body.endpoint, PushSubscription.user_id == user_id)
        .delete()
    )
    db.commit()
    return {"removed": n}


@router.post("/test")
async def send_test(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    user = db.get(User, user_id)
    he = (user.language if user else "en") == "he"
    result = await asyncio.to_thread(
        send_push_to_user,
        user_id,
        "PortfolioPilot",
        "ההתראות עובדות. מכאן יגיעו תזכורות והתראות." if he else "Notifications work. Reminders and alerts will show up here.",
        "/finance",
        "test",
    )
    if result is None:
        raise HTTPException(status_code=404, detail="No device is turned on for notifications.")
    return {"result": result}
