"""
Telegram connect endpoints — bind a chat_id to a user (V7, secured in V29).

POST /api/telegram/link-code/{user_id}   mint a one-time code (10 minutes)
POST /api/telegram/connect/{user_id}     bind the chat that sent "/start CODE"

V7 bound "whoever messaged the bot last". That's fine for one user, and wrong
the moment two people share a bot: if someone else messages it between your
message and your click, THEIR chat receives your portfolio reports.

V29 binds by proof instead: the settings page asks for a short code, the user
sends it to the bot ("/start CODE", or just the code), and connect looks for
that exact code in getUpdates. Only the chat that sent the code can be bound,
the code works once, and it expires after 10 minutes. Still no webhook and no
long-poll loop, so nothing about deployment changes.

Versioning:
    V7: this file (V7b).
    V29: one-time link code; connect no longer falls back to the latest chat.
"""

import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import require_owner
from app.core.config import get_settings
from app.db.base import get_db
from app.db.models import User
from app.tools.telegram_sender import get_updates, TelegramSendError

logger = logging.getLogger(__name__)

router = APIRouter()

LINK_CODE_TTL = timedelta(minutes=10)
# No 0/O or 1/I so the code survives being read off one screen and typed on a phone.
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 8


def _new_code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))


def _message_code(text: str) -> str | None:
    """The code a message carries: "/start CODE", "/start@bot CODE" or "CODE"."""
    parts = (text or "").strip().split()
    if not parts:
        return None
    if parts[0].lower().startswith("/start"):
        return parts[1].upper() if len(parts) > 1 else None
    return parts[0].upper() if len(parts) == 1 else None


def _chat_for_code(updates: list[dict], code: str) -> dict | None:
    """The newest chat whose message carries exactly this code."""
    for update in reversed(updates):
        message = update.get("message") or {}
        chat = message.get("chat")
        if not chat or chat.get("id") is None:
            continue
        if _message_code(message.get("text", "")) == code:
            return chat
    return None


def _get_user(db: Session, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No user found for user_id '{user_id}'.",
        )
    return user


@router.post(
    "/api/telegram/link-code/{user_id}",
    summary="Create a one-time code to send to the bot",
)
def create_link_code(
    user_id: str,
    db: Session = Depends(get_db),
    _owner: str = Depends(require_owner),
) -> dict:
    """Mint (or replace) the user's link code. Valid once, for 10 minutes."""
    user = _get_user(db, user_id)
    code = _new_code()
    expires_at = datetime.now(timezone.utc) + LINK_CODE_TTL
    user.telegram_link_code = code
    user.telegram_link_expires_at = expires_at
    db.commit()

    username = (get_settings().telegram_bot_username or "").lstrip("@")
    return {
        "code": code,
        "expires_at": expires_at.isoformat(),
        "bot_link": f"https://t.me/{username}?start={code}" if username else None,
    }


@router.post(
    "/api/telegram/connect/{user_id}",
    summary="Bind the chat that sent this user's link code to the bot",
)
def connect_telegram(
    user_id: str,
    db: Session = Depends(get_db),
    _owner: str = Depends(require_owner),
) -> dict:
    """Find "/start CODE" in the bot's pending updates and bind that chat.

    Pre-req: POST /api/telegram/link-code first, then send the code to the bot.
    """
    user = _get_user(db, user_id)

    code = user.telegram_link_code
    expires_at = user.telegram_link_expires_at
    if not code or expires_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No link code yet. Get a code first, then send it to the bot.",
        )
    if expires_at.tzinfo is None:  # defensive: naive timestamps from old rows
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This code has expired. Get a new code and send it to the bot.",
        )

    try:
        updates = get_updates()
    except TelegramSendError as exc:
        # Upstream/config failure reaching Telegram — not the client's fault.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not reach Telegram: {exc}",
        )

    chat = _chat_for_code(updates, code)
    if chat is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"The bot hasn't received your code yet. Send /start {code} to "
                "the bot in Telegram, then try connecting again."
            ),
        )

    user.telegram_chat_id = str(chat["id"])
    user.telegram_link_code = None  # one use only
    user.telegram_link_expires_at = None
    db.commit()

    # Friendly label for the UI confirmation; purely cosmetic.
    name = chat.get("username") or chat.get("first_name") or "your chat"
    logger.info("connect_telegram: bound chat %s to %s", chat["id"], user_id)
    return {
        "user_id": user_id,
        "telegram_chat_id": user.telegram_chat_id,
        "chat_name": name,
    }
