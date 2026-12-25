"""V39: savings goals — progress, the monthly deposit needed, and reminders. Pure.

Projection: monthly compounding at the goal's expected yearly return, with the
deposit added at the end of each month. Everything is in shekels and starts
from the current value of the parts the goal counts (net worth, V36).
"""

from __future__ import annotations

from datetime import date

MAX_MONTHS = 600


def months_between(today: date, target: date) -> int:
    """Whole months from today until the target date (0 if it has passed)."""
    n = (target.year - today.year) * 12 + (target.month - today.month)
    if target.day < today.day:
        n -= 1
    return max(n, 0)


def _monthly_rate(yearly_pct: float) -> float:
    return (1 + yearly_pct / 100) ** (1 / 12) - 1


def future_value(current: float, deposit: float, months: int, yearly_pct: float) -> float:
    r = _monthly_rate(yearly_pct)
    if abs(r) < 1e-12:
        return current + deposit * months
    g = (1 + r) ** months
    return current * g + deposit * (g - 1) / r


def required_deposit(current: float, target: float, months: int, yearly_pct: float) -> float:
    """Monthly deposit that reaches `target` in `months`, 0 if growth alone will."""
    if months <= 0:
        return max(target - current, 0.0)
    r = _monthly_rate(yearly_pct)
    g = (1 + r) ** months
    gap = target - current * g
    if gap <= 0:
        return 0.0
    if abs(r) < 1e-12:
        return gap / months
    return gap * r / (g - 1)


def months_to_reach(current: float, target: float, deposit: float, yearly_pct: float) -> int | None:
    if current >= target:
        return 0
    r = _monthly_rate(yearly_pct)
    value = current
    for m in range(1, MAX_MONTHS + 1):
        value = value * (1 + r) + deposit
        if value >= target:
            return m
    return None


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    return date(d.year + y, m + 1, min(d.day, 28))


def goal_progress(goal: dict, parts: dict[str, float], today: date) -> dict:
    """Where a goal stands. `parts` = net-worth parts in shekels."""
    counts = goal.get("counts") or []
    current = round(sum(parts.get(k, 0.0) for k in counts), 2)
    target = float(goal["target_ils"])
    yearly = float(goal.get("expected_return_pct") or 0.0)
    planned = goal.get("monthly_deposit_ils") or 0.0
    out = {
        "current_ils": current,
        "pct": round(min(current / target * 100, 100.0), 1) if target else 0.0,
        "remaining_ils": round(max(target - current, 0.0), 2),
        "reached": current >= target,
        "months_left": None,
        "required_monthly_ils": None,
        "projected_ils": None,
        "on_track": None,
        "eta": None,
    }
    if out["reached"]:
        out["on_track"] = True
        return out
    if goal.get("target_date"):
        n = months_between(today, goal["target_date"])
        out["months_left"] = n
        out["required_monthly_ils"] = round(required_deposit(current, target, n, yearly), 2)
        projected = future_value(current, planned, n, yearly)
        out["projected_ils"] = round(projected, 2)
        out["on_track"] = projected >= target * 0.995
    m = months_to_reach(current, target, planned, yearly)
    out["eta"] = _add_months(today, m) if m is not None else None
    return out


def deposit_reminder(goal: dict, deposited_ils: float | None, today: date) -> dict | None:
    """A once-a-month nudge on the goal's deposit day, if this month's planned
    deposit hasn't shown up in the portfolio yet. Same shape as the finance
    reminders (logic._rem), household-level (member_id None)."""
    planned = goal.get("monthly_deposit_ils") or 0.0
    day = goal.get("deposit_day")
    if not planned or not day or today.day < day or today.day > day + 6:
        return None
    if deposited_ils is not None and deposited_ils >= planned * 0.9:
        return None
    name = goal["name"]
    seen_he = (
        f"לפי הדוחות האחרונים נכנסו לתיק החודש כ-₪{deposited_ils:,.0f}."
        if deposited_ils and deposited_ils > 0
        else "עוד לא ראיתי הפקדה חדשה בתיק החודש."
    )
    seen_en = (
        f"The latest reports show about ₪{deposited_ils:,.0f} added to the portfolio this month."
        if deposited_ils and deposited_ils > 0
        else "No new deposit shows in the portfolio this month yet."
    )
    return {
        "key": f"goal_deposit:{goal['id']}:{today:%Y-%m}",
        "member_id": None,
        "title_he": f"הפקדה חודשית ליעד \"{name}\"",
        "body_he": f"תכננתם להפקיד ₪{planned:,.0f} החודש. {seen_he}",
        "title_en": f"Monthly deposit for \"{name}\"",
        "body_en": f"You planned to deposit ₪{planned:,.0f} this month. {seen_en}",
        "kind": "goals",
    }


def goal_lines(goals: list[dict], lang: str | None, portfolio_missing_fx: bool = False) -> list[str]:
    """One line per goal for the monthly summary. `goals` carry "progress".

    `portfolio_missing_fx` (from the net worth): the portfolio was left out for
    lack of a dollar rate. A goal that counts it then says so, and skips the
    percentage, the deposit needed and the date: worked out from a partial sum,
    they would show a setback that didn't happen.
    """
    he = lang == "he"
    out: list[str] = []
    for g in goals:
        p = g["progress"]
        partial = portfolio_missing_fx and "portfolio" in (g.get("counts") or [])
        if partial:
            head = (
                f"יעד \"{g['name']}\": ₪{p['current_ils']:,.0f} מתוך ₪{g['target_ils']:,.0f} בלי התיק, כי שער הדולר לא היה זמין"
                if he else
                f"Goal \"{g['name']}\": ₪{p['current_ils']:,.0f} of ₪{g['target_ils']:,.0f} without the portfolio (no live dollar rate)"
            )
        else:
            head = (
                f"יעד \"{g['name']}\": {p['pct']:g}% (₪{p['current_ils']:,.0f} מתוך ₪{g['target_ils']:,.0f})"
                if he else
                f"Goal \"{g['name']}\": {p['pct']:g}% (₪{p['current_ils']:,.0f} of ₪{g['target_ils']:,.0f})"
            )
        if p["reached"]:
            tail = "הגעתם ליעד." if he else "reached."
        elif partial:
            tail = ""
        elif p["required_monthly_ils"] is not None:
            need = f"₪{p['required_monthly_ils']:,.0f}"
            by = f"{g['target_date']:%m.%Y}"
            if p["on_track"]:
                tail = f"בקצב המתוכנן מגיעים עד {by}." if he else f"on track for {by}."
            else:
                tail = f"כדי להגיע עד {by} צריך {need} בחודש." if he else f"needs {need} a month to make {by}."
        elif p["eta"]:
            tail = f"בקצב המתוכנן מגיעים בערך ב-{p['eta']:%m.%Y}." if he else f"at the planned pace, around {p['eta']:%m.%Y}."
        else:
            tail = ""
        if g.get("deposited_ils") is not None and g.get("monthly_deposit_ils"):
            dep = (
                f" נכנסו לתיק החודש כ-₪{g['deposited_ils']:,.0f} מתוך ₪{g['monthly_deposit_ils']:,.0f} שתכננתם."
                if he else
                f" About ₪{g['deposited_ils']:,.0f} of the planned ₪{g['monthly_deposit_ils']:,.0f} went in this month."
            )
        else:
            dep = ""
        out.append(f"{head}. {tail}{dep}".replace(". .", ".").strip())
    return out
