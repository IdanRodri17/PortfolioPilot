"""Boundary for the daily pulse and weekly brief (V31).

Same shape as dispatcher.py: read everything from the DB into plain values and
close the session, run the graph (digest_graph, no DB inside), then render,
send best-effort per channel, save the new snapshot and stamp last_sent_at.

Schedule (digest_mode == "pulse_brief"):
    pulse  Tuesday-Saturday mornings, after each US/TASE trading day.
    brief  on DeliveryPreference.brief_weekday (default Sunday) instead of a pulse.
    Monday has neither (Sunday had no trading to report on).
    monthly (V37) on the 1st of the month, whatever the weekday, instead of
           that day's pulse or brief.

digest_mode == "monthly" (V37) sends only the monthly summary, on the 1st.
Both go out at send_time_local in the user's timezone, through the same
_is_due / last_sent_at idempotency as the other delivery modes.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.db.base import SessionLocal
from app.db.models import User
from app.delivery.digest_renderers import (
    digest_subject,
    render_digest_email,
    render_digest_telegram,
    to_plain_text,
)
from app.delivery.snapshots import latest_snapshot, save_snapshot, snapshot_before
from app.finance.brief import finance_lines_for_user
from app.finance.gains_tax import tax_lines
from app.finance.gains_tax_live import gains_tax_for
from app.finance.nudge_store import digest_lines_for_user as nudge_lines_for_user
from app.observability.tracing import build_run_config
from app.tools.email_sender import send_email
from app.tools.push_sender import send_push_to_user
from app.tools.telegram_sender import send_telegram_message

logger = logging.getLogger(__name__)

# Python weekday numbers (0=Mon). Pulse after each trading day: Tue..Sat.
PULSE_WEEKDAYS = frozenset({1, 2, 3, 4, 5})
DEFAULT_BRIEF_WEEKDAY = 6  # Sunday
_DEFAULT_TZ = "Asia/Jerusalem"


_PUSH_TITLES = {
    "pulse": ("הדופק היומי", "Daily pulse"),
    "brief": ("התדריך השבועי", "Weekly brief"),
    "monthly": ("הסיכום החודשי", "Monthly summary"),
}


def digest_push_text(kind: str, lang: str | None, text: str) -> tuple[str, str]:
    """V51: title and first line of a pulse / brief / monthly summary for push."""
    he, en = _PUSH_TITLES.get(kind, ("PortfolioPilot", "PortfolioPilot"))
    first = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    return (he if lang == "he" else en), first

def digest_kind_for(
    weekday: int, brief_weekday: int | None, day_of_month: int | None = None
) -> str | None:
    """Which message (if any) a pulse_brief user gets on this local day.

    V37: the 1st of the month gets the monthly summary instead."""
    if day_of_month == 1:
        return "monthly"
    bw = DEFAULT_BRIEF_WEEKDAY if brief_weekday is None else brief_weekday
    if weekday == bw:
        return "brief"
    if weekday in PULSE_WEEKDAYS:
        return "pulse"
    return None


class DigestError(Exception):
    """No portfolio, or nothing could be priced: nothing honest to send."""


def _load_context(user_id: str, kind: str, now: datetime) -> dict:
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        if user is None or user.portfolio is None:
            raise DigestError(f"No portfolio found for user_id '{user_id}'.")
        pref = user.delivery_preference
        tz_name = (pref.timezone if pref else None) or _DEFAULT_TZ
        try:
            tz = ZoneInfo(tz_name)
        except Exception:  # noqa: BLE001
            tz = ZoneInfo(_DEFAULT_TZ)
        ctx = {
            "holdings": {s: float(q) for s, q in dict(user.portfolio.assets).items()},
            "cost_basis": dict(user.portfolio.cost_basis or {}),
            "cost_dates": dict(user.portfolio.cost_dates or {}),
            "watchlist": list(user.watchlist or []),
            "language": user.language or "en",
            "email": user.email,
            "chat_id": user.telegram_chat_id,
            "deliver_email": bool(pref and pref.deliver_email),
            "deliver_telegram": bool(pref and pref.deliver_telegram),
            "concentration_pct": pref.alert_concentration_pct if pref else None,
            "as_of": now.astimezone(tz).date().isoformat(),
            "prev_snapshot": None,
            "week_snapshot": None,
        }
        if kind == "pulse":
            # "Since yesterday": skip anything sent in the last 12h (a manual
            # run this morning shouldn't turn today's pulse into a no-op).
            ctx["prev_snapshot"] = snapshot_before(
                db, user_id, now - timedelta(hours=12)
            ) or latest_snapshot(db, user_id)
        elif kind == "monthly":
            # About a month ago (27-40 days); otherwise estimated from prices.
            ctx["week_snapshot"] = snapshot_before(
                db, user_id, now - timedelta(days=27), not_older_than=now - timedelta(days=40)
            )
        else:
            # About a week ago; older than 10 days isn't "this week" any more,
            # so the brief then estimates the week from prices instead.
            ctx["week_snapshot"] = snapshot_before(
                db, user_id, now - timedelta(days=6), not_older_than=now - timedelta(days=10)
            )
    finally:
        db.close()
    return ctx


def _stamp_last_sent(user_id: str, now: datetime) -> None:
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        if user and user.delivery_preference:
            user.delivery_preference.last_sent_at = now
            db.commit()
    finally:
        db.close()


async def run_digest(
    user_id: str,
    kind: str,
    *,
    send: bool,
    stamp_last_sent: bool = False,
    skip_quiet: bool = False,
    now: datetime | None = None,
) -> dict:
    """Build (and optionally send) one pulse or brief.

    send=False is a dry run: nothing is sent, no snapshot is saved, nothing is
    stamped. It still calls the LLM and Tavily (news is cached per day).
    """
    if kind not in ("pulse", "brief", "monthly"):
        raise ValueError(f"unknown digest kind {kind!r}")
    now = now or datetime.now(timezone.utc)
    ctx = _load_context(user_id, kind, now)

    run_id = str(uuid4())
    config, usage = build_run_config(thread_id=run_id, user_id=user_id, run_kind=kind)
    config["run_name"] = f"digest_{kind}"
    state = {
        "user_id": user_id,
        "kind": kind,
        **{k: ctx[k] for k in (
            "language", "holdings", "watchlist", "prev_snapshot",
            "week_snapshot", "concentration_pct", "as_of",
        )},
    }
    from app.graph.digest import builder as digest_builder  # dynamic: tests swap it

    result = await digest_builder.digest_graph.ainvoke(state, config=config)
    usage_summary = usage.log_summary(f"{kind}:{run_id}")
    facts = result["facts"]
    narrative = result.get("narrative") or {}
    if not facts.get("total_usd"):
        raise DigestError("No holding could be priced, so there's nothing to send.")

    base_url = get_settings().public_app_base_url
    lang = ctx["language"]
    # V42: money deadlines coming up (plain Python, never through the LLM).
    facts["nudge_lines"] = nudge_lines_for_user(user_id, kind, lang)
    if kind in ("brief", "monthly"):
        # V33: household finance lines (plain Python, never through the LLM).
        fx = facts.get("fx") or {}
        facts["finance_lines"] = finance_lines_for_user(
            user_id,
            lang,
            portfolio_usd=facts.get("total_usd"),
            usd_ils=fx.get("usd_ils"),
            include_goals=kind == "monthly",
        )
    if kind == "monthly" and fx.get("usd_ils"):
        # V38: what selling everything would cost in tax (plain Python, no LLM).
        try:
            est = await asyncio.to_thread(
                gains_tax_for,
                ctx["holdings"],
                ctx.get("cost_basis") or {},
                ctx.get("cost_dates") or {},
                result.get("market") or {},
                fx["usd_ils"],
            )
            facts["tax_lines"] = tax_lines(est, lang)
        except Exception as exc:  # noqa: BLE001 — never sink the summary over this
            logger.warning("monthly: tax estimate failed for %s — %s", user_id, exc)
    telegram_html = render_digest_telegram(facts, narrative, base_url, lang=lang)
    out = {
        "kind": kind,
        "facts": facts,
        "narrative": narrative,
        "guardrail_problems": result.get("guardrail_problems") or [],
        "llm_error": result.get("llm_error"),
        "usage": usage_summary,
        "text": to_plain_text(telegram_html),
    }
    if not send:
        return out

    if skip_quiet and kind == "pulse" and facts.get("quiet"):
        # A scheduled pulse on a quiet day sends nothing. Mark the day done so
        # the scheduler doesn't retry it; the snapshot isn't replaced, so the
        # next pulse covers both days. A manual send still sends the one-liner.
        if stamp_last_sent:
            _stamp_last_sent(user_id, now)
        out["channels"] = {}
        out["skipped"] = "quiet"
        return out

    channels: dict = {}
    if ctx["deliver_telegram"] and ctx["chat_id"]:
        try:
            await asyncio.to_thread(send_telegram_message, ctx["chat_id"], telegram_html)
            channels["telegram"] = "sent"
        except Exception as exc:  # noqa: BLE001 — best-effort per channel
            logger.warning("%s: telegram failed for %s — %s", kind, user_id, exc)
            channels["telegram"] = f"failed: {exc}"
    if ctx["deliver_email"] and ctx["email"]:
        try:
            await asyncio.to_thread(
                send_email,
                ctx["email"],
                digest_subject(kind, lang, facts),
                render_digest_email(facts, narrative, base_url, lang=lang),
            )
            channels["email"] = "sent"
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s: email failed for %s — %s", kind, user_id, exc)
            channels["email"] = f"failed: {exc}"
    # V51: a short push that opens the app, when the user turned it on.
    try:
        pushed = await asyncio.to_thread(
            send_push_to_user, user_id, *digest_push_text(kind, lang, out["text"]), "/finance", kind
        )
        if pushed:
            channels["push"] = pushed
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s: push failed for %s — %s", kind, user_id, exc)
        channels["push"] = f"failed: {exc}"
    out["channels"] = channels

    if any(v == "sent" for v in channels.values()):
        # What the user just saw becomes the next pulse's baseline.
        save_snapshot(user_id, ctx["holdings"], result.get("market") or {}, source=kind)
        if stamp_last_sent:
            _stamp_last_sent(user_id, now)
    return out
