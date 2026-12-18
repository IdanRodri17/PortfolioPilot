"""
Credential verification endpoint (V8).

POST /api/auth/verify   check an email + password against the users table

This is the backend half of V8a auth. NextAuth.js (frontend) runs a Credentials
provider whose authorize() POSTs {email, password} here; on success we return
the user identity, which NextAuth puts into the session JWT. bcrypt verification
stays server-side in Python — the Next process never sees the hash.

Sync `def` like api/portfolio.py and api/delivery.py: a pure DB handler with no
graph await, so FastAPI runs it in the threadpool and the event loop stays free.

Security shape:
    - One opaque 401 ("Invalid email or password") for every failure mode —
      unknown email, no password set, wrong password — so the response can't be
      used to enumerate which emails have accounts.
    - bcrypt.checkpw is constant-time for the compare itself; we accept that a
      missing-user path returns slightly faster (no hash to check). For a
      single-user demo that timing channel is not worth a dummy-hash compare,
      but that's the standard hardening if it ever matters (noted for V9).

Versioning:
    V8: this file (V8a). The hashed_password column on User is seeded out of
        band (psql) for idan_demo; a future signup endpoint would write it.
    V54: failed-login limiter (429 + Retry-After, see core/login_limiter.py),
         and the email match ignores case (phones capitalise the first letter).
         Users are created with `python -m app.tools.create_user`.
"""

import logging

import bcrypt
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.login_limiter import login_limiter
from app.db.base import get_db
from app.db.models import User
from app.schemas.auth import AuthVerifyRequest, AuthVerifyResponse

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/api/auth/verify",
    response_model=AuthVerifyResponse,
    summary="Verify a user's email + password (called by NextAuth)",
)
def verify_credentials(
    payload: AuthVerifyRequest,
    db: Session = Depends(get_db),
    x_client_ip: str | None = Header(default=None, max_length=64),
) -> AuthVerifyResponse:
    """Verify credentials and return the user identity, or 401.

    Looks the user up by email (not by id — the login form has the email), then
    bcrypt-checks the supplied password against the stored hash. Every failure
    path collapses to the same 401 so we never reveal whether an email exists.
    """
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password",
    )

    email = payload.email.strip()
    wait = login_limiter.retry_after(email, x_client_ip)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(wait)},
        )

    user = db.query(User).filter(func.lower(User.email) == email.lower()).first()
    if user is None or not user.hashed_password:
        login_limiter.record_failure(email, x_client_ip)
        raise invalid

    try:
        ok = bcrypt.checkpw(
            payload.password.encode("utf-8"),
            user.hashed_password.encode("utf-8"),
        )
    except ValueError:
        # A malformed/garbage hash in the column (e.g. a non-bcrypt string)
        # makes checkpw raise rather than return False. Treat as a failed
        # login, but log it — it signals a bad seed, not a bad password.
        logger.warning("verify_credentials: malformed hash for user %s", user.id)
        login_limiter.record_failure(email, x_client_ip)
        raise invalid

    if not ok:
        login_limiter.record_failure(email, x_client_ip)
        raise invalid

    login_limiter.record_success(email)

    # name is nullable on the User model; fall back to the id for the session
    # display name so NextAuth always gets a non-null string.
    return AuthVerifyResponse(
        user_id=user.id,
        name=user.name or user.id,
        email=user.email or email,
    )
