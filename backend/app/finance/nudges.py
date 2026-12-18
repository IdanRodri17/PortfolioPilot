"""
Proactive nudge engine (V42). Pure Python.

Every reminder source in the app (tax, savings, insurance, goals, reserve
duty, child savings, forgotten money and the money calendar) produces plain
reminder dicts (see logic._rem). This module decides what the household sees
and what goes out by message:

  - enrich: adds a due date where the reminder has one, how many days are
    left, and a priority (a deadline within a week comes first).
  - snooze / dismiss: the household can hide a reminder until a date, or for
    good (and bring it back). Hidden reminders are neither shown nor sent.
  - weekly cap: at most `weekly_cap` reminders by message in any 7 days, so
    they don't start getting ignored. A deadline within URGENT_DAYS always
    goes out, cap or not.
  - last call: a reminder with a deadline that was already sent once goes out
    one more time LAST_CALL_DAYS before the date.

The engine's own state lives in the first member's reminder_state under
ENGINE_KEY (household-level), next to the existing {reminder key: sent at}
stamps, which this module never renames.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

ENGINE_KEY = "_engine"
DEFAULT_WEEKLY_CAP = 5
URGENT_DAYS = 7
LAST_CALL_DAYS = 3
SNOOZE_MAX_DAYS = 120
_LOG_KEEP_DAYS = 14

_ISO_TAIL = re.compile(r":(\d{4}-\d{2}-\d{2})$")


def empty_state() -> dict:
    return {"snoozed": {}, "dismissed": {}, "sent_log": [], "weekly_cap": DEFAULT_WEEKLY_CAP}


def normalize_state(raw: dict | None) -> dict:
    """A malformed or missing state becomes an empty one, never a crash."""
    st = empty_state()
    if isinstance(raw, dict):
        for k in ("snoozed", "dismissed"):
            if isinstance(raw.get(k), dict):
                st[k] = dict(raw[k])
        if isinstance(raw.get("sent_log"), list):
            st["sent_log"] = [x for x in raw["sent_log"] if isinstance(x, str)]
        cap = raw.get("weekly_cap")
        if isinstance(cap, int) and 1 <= cap <= 50:
            st["weekly_cap"] = cap
    return st


def _parse_date(raw) -> date | None:
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw)[:10])
    except (TypeError, ValueError):
        return None


def infer_due_date(r: dict) -> date | None:
    """The deadline a reminder is about, when its key says so."""
    if r.get("due_date"):
        return _parse_date(r["due_date"])
    key = r.get("key", "")
    head = key.split(":", 1)[0]
    if head in ("hishtalmut_liquid", "policy_end"):
        m = _ISO_TAIL.search(key)
        return _parse_date(m.group(1)) if m else None
    if head == "refund_deadline":  # refund_deadline:<old year>:<member> closes Dec 31 of old+6
        try:
            return date(int(key.split(":")[1]) + 6, 12, 31)
        except (IndexError, ValueError):
            return None
    if head == "dec_checklist":  # dec_checklist:<year>:<member>
        try:
            return date(int(key.split(":")[1]), 12, 31)
        except (IndexError, ValueError):
            return None
    return None


def enrich(r: dict, today: date) -> dict:
    out = dict(r)
    due = infer_due_date(r)
    out["due_date"] = due
    out["days_left"] = (due - today).days if due else None
    out.setdefault("source_url", None)
    if out["days_left"] is not None and 0 <= out["days_left"] <= URGENT_DAYS:
        out["priority"] = 1
    elif r.get("kind") in ("tax", "insurance", "reserve", "deposits"):
        out["priority"] = 2
    else:
        out["priority"] = 3
    return out


def _sort_key(r: dict):
    dl = r.get("days_left")
    return (r["priority"], dl if dl is not None and dl >= 0 else 10_000, r["key"])


def hidden_reason(key: str, st: dict, today: date) -> dict | None:
    if key in st["dismissed"]:
        return {"reason": "dismissed", "since": st["dismissed"][key]}
    until = _parse_date(st["snoozed"].get(key))
    if until and until > today:
        return {"reason": "snoozed", "until": until}
    return None


def split_visible(reminders: list[dict], st: dict, today: date) -> tuple[list[dict], list[dict]]:
    """(open, hidden) — both enriched and sorted; hidden ones carry `hidden`."""
    shown, hidden = [], []
    for r in reminders:
        e = enrich(r, today)
        why = hidden_reason(e["key"], st, today)
        if why:
            e["hidden"] = why
            hidden.append(e)
        else:
            shown.append(e)
    return sorted(shown, key=_sort_key), sorted(hidden, key=_sort_key)


def sent_in_last_week(st: dict, now: datetime) -> int:
    n = 0
    for raw in st["sent_log"]:
        try:
            t = datetime.fromisoformat(raw)
        except ValueError:
            continue
        if t.tzinfo is None and now.tzinfo is not None:
            t = t.replace(tzinfo=now.tzinfo)
        if timedelta(0) <= now - t < timedelta(days=7):
            n += 1
    return n


def _last_call(r: dict) -> dict:
    out = dict(r)
    out["key"] = f"{r['key']}:last"
    out["last_call"] = True
    out["title_he"] = f"תזכורת אחרונה: {r['title_he']}"
    out["title_en"] = f"Last call: {r['title_en']}"
    return out


def pick_to_send(
    reminders: list[dict],
    sent_by_member: dict,
    st: dict,
    now: datetime,
) -> tuple[list[dict], list[dict]]:
    """(send now, held back by the weekly cap).

    sent_by_member: {member_id or None: {reminder key: sent at}} as stored.
    """
    today = now.date()
    visible, _ = split_visible(reminders, st, today)
    candidates = []
    for r in visible:
        sent = sent_by_member.get(r["member_id"]) or {}
        if r["key"] not in sent:
            candidates.append(r)
        elif (
            r["days_left"] is not None
            and 0 <= r["days_left"] <= LAST_CALL_DAYS
            and f"{r['key']}:last" not in sent
        ):
            candidates.append(_last_call(r))
    urgent = [c for c in candidates if c["days_left"] is not None and 0 <= c["days_left"] <= URGENT_DAYS]
    rest = [c for c in candidates if c not in urgent]
    room = max(0, st["weekly_cap"] - sent_in_last_week(st, now) - len(urgent))
    return urgent + rest[:room], rest[room:]


def record_sent(st: dict, count: int, now: datetime) -> dict:
    st = normalize_state(st)
    cutoff = now - timedelta(days=_LOG_KEEP_DAYS)
    kept = []
    for raw in st["sent_log"]:
        try:
            t = datetime.fromisoformat(raw)
        except ValueError:
            continue
        if t.tzinfo is None and now.tzinfo is not None:
            t = t.replace(tzinfo=now.tzinfo)
        if t >= cutoff:
            kept.append(raw)
    st["sent_log"] = kept + [now.isoformat()] * count
    return st


def snooze(st: dict, key: str, until: date) -> dict:
    st = normalize_state(st)
    st["dismissed"].pop(key, None)
    st["snoozed"][key] = until.isoformat()
    return st


def dismiss(st: dict, key: str, now: datetime) -> dict:
    st = normalize_state(st)
    st["snoozed"].pop(key, None)
    st["dismissed"][key] = now.isoformat()
    return st


def restore(st: dict, key: str) -> dict:
    st = normalize_state(st)
    st["snoozed"].pop(key, None)
    st["dismissed"].pop(key, None)
    return st


def prune(st: dict, live_keys: set[str], today: date) -> dict:
    """Forget snoozes that ended and dismissals of reminders that no longer
    exist (their key carries a year or a date, so they won't come back)."""
    st = normalize_state(st)
    st["snoozed"] = {k: v for k, v in st["snoozed"].items() if (_parse_date(v) or today) > today}
    st["dismissed"] = {k: v for k, v in st["dismissed"].items() if k in live_keys}
    return st


# ─── lines for the pulse, brief and monthly summary ─────────────────────────


def _when(days_left: int, due: date, lang: str) -> str:
    if lang == "he":
        if days_left == 0:
            return "היום"
        if days_left == 1:
            return "מחר"
        return f"עוד {days_left} ימים ({due:%d/%m})"
    if days_left == 0:
        return "today"
    if days_left == 1:
        return "tomorrow"
    return f"in {days_left} days ({due:%d/%m})"


def digest_lines(open_items: list[dict], kind: str, lang: str | None) -> list[str]:
    """Plain lines: the pulse names deadlines in the next LAST_CALL_DAYS days,
    the brief what's due within 30 days, the monthly summary within 45."""
    L = "he" if lang == "he" else "en"
    horizon, limit = {"pulse": (LAST_CALL_DAYS, 2), "brief": (30, 4), "monthly": (45, 5)}.get(kind, (30, 4))
    dated = [r for r in open_items if r.get("days_left") is not None and 0 <= r["days_left"] <= horizon]
    lines = [f"{r[f'title_{L}']}: {_when(r['days_left'], r['due_date'], L)}" for r in dated[:limit]]
    if kind != "pulse":
        undated = len(open_items) - len(lines)
        if undated > 0:
            if L == "he":
                lines.append("עוד תזכורת אחת פתוחה בדף הכספים." if undated == 1 else f"עוד {undated} תזכורות פתוחות בדף הכספים.")
            else:
                lines.append(f"{undated} more open reminder{'s' if undated > 1 else ''} on the finance page.")
    return lines
