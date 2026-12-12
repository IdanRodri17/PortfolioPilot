"""Pure logic for the daily pulse and weekly brief (V31).

Everything here is deterministic Python with no I/O, so it's unit-tested
directly and the numbers the user sees never come from the LLM:

  - build_pulse_facts / build_brief_facts: every figure the message shows.
  - pick_focus: which holdings are worth a "why did it move" line (and a news
    search). Only these cost a Tavily credit.
  - check_narrative: the guardrail for the LLM's wording. Any number in its text
    has to match a number we computed; anything else is dropped.

The graph nodes (digest/nodes.py) only gather inputs and call these.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import NamedTuple

from app.delivery.change_digest import compute_change_digest
from app.tools.stock_data import FUND_SECTOR

# ─── thresholds ────────────────────────────────────────────────────────

# A holding needs at least this |24h move| to earn a line (and a news search).
PULSE_MOVER_PCT = 2.0
# Under this whole-portfolio move, with no movers and no events, the day is quiet.
PULSE_QUIET_PCT = 0.5
PULSE_MAX_FOCUS = 3

# Weekly: holdings that moved at least this much over the week get a "why".
BRIEF_MOVER_PCT = 1.5
BRIEF_MAX_FOCUS = 3

# Weight above which the brief flags a holding. The user's own alert threshold
# (DeliveryPreference.alert_concentration_pct) wins when it's set.
DEFAULT_CONCENTRATION_PCT = 35.0

PULSE_EVENT_DAYS = 2
BRIEF_EVENT_DAYS = 7
MONTHLY_EVENT_DAYS = 31

# V37: the window each kind covers, in calendar days.
PERIOD_DAYS = {"pulse": 1, "brief": 7, "monthly": 30}
EVENT_DAYS = {"pulse": PULSE_EVENT_DAYS, "brief": BRIEF_EVENT_DAYS, "monthly": MONTHLY_EVENT_DAYS}


# ─── helpers ───────────────────────────────────────────────────────────


def _values(holdings: dict[str, float], market: dict[str, dict]) -> dict[str, float]:
    return {
        s: float(holdings[s]) * float(market[s]["price"])
        for s in holdings
        if s in market and market[s].get("price")
    }


def _move_from_changes(
    values: dict[str, float], changes: dict[str, float | None]
) -> tuple[float | None, float | None]:
    """Market move implied by per-holding % changes, at today's quantities.

    value_then = value_now / (1 + c/100), so move = value_now - value_then.
    Used when there's no snapshot to diff against (first run, or no week-old
    snapshot): it can't see buys/sells, so callers label it as an estimate.
    """
    now = then = 0.0
    for s, v in values.items():
        c = changes.get(s)
        if c is None or c <= -100:
            continue
        now += v
        then += v / (1 + c / 100)
    if then <= 0:
        return None, None
    move = now - then
    return round(move, 2), round(move / then * 100, 2)


def _change_block(
    holdings, market, values, snapshot: dict | None, fallback_changes: dict
) -> dict:
    """{since, basis, market_move_usd, market_move_pct, flows_usd}.

    basis "snapshot": diffed against the stored snapshot, buys/sells split out
    into flows_usd (V28 logic, reused). basis "estimate": derived from price
    changes alone, flows unknown.
    """
    if snapshot and snapshot.get("prices"):
        d = compute_change_digest(
            holdings=holdings,
            prev_report=None,
            prev_generated_at=None,
            market=market,
            prev_snapshot=snapshot,
        )
        if d["value_delta_pct"] is not None:
            return {
                "since": d["prev_date"],
                "basis": "snapshot",
                "market_move_usd": d["value_delta_usd"],
                "market_move_pct": d["value_delta_pct"],
                "flows_usd": d["flows_usd"],
            }
    move, pct = _move_from_changes(values, fallback_changes)
    return {
        "since": None,
        "basis": "estimate",
        "market_move_usd": move,
        "market_move_pct": pct,
        "flows_usd": None,
    }


def _weights(values: dict[str, float]) -> dict[str, float]:
    total = sum(values.values())
    if total <= 0:
        return {}
    return {s: round(v / total * 100, 1) for s, v in values.items()}


def _top_holding(weights: dict[str, float]) -> dict | None:
    if not weights:
        return None
    s = max(weights, key=weights.get)
    return {"symbol": s, "pct": weights[s]}


def _ils(total_usd: float, fx_usd_ils: float | None) -> float | None:
    return round(total_usd * fx_usd_ils, 0) if fx_usd_ils else None


def _add_shekel_move(
    change: dict, total_ils: float | None, fx_change_pct: float | None
) -> dict:
    """V35: the same market move, in shekels.

    Everything is valued in dollars, so in shekels the move compounds with
    the dollar's own move: (1 + usd%) * (1 + fx%) - 1. For an Israeli holding
    the S&P 500 this is often the bigger part of the story ("the index rose
    1%, but the dollar fell 2%, so in shekels you're down"). Only set when the
    live rate and the dollar's change are both known.
    """
    change["ils_move_pct"] = None
    change["ils_move"] = None
    usd_pct = change.get("market_move_pct")
    if usd_pct is None or fx_change_pct is None or not total_ils:
        return change
    ils_pct = ((1 + usd_pct / 100) * (1 + fx_change_pct / 100) - 1) * 100
    if ils_pct <= -100:
        return change
    then = total_ils / (1 + ils_pct / 100)
    change["ils_move_pct"] = round(ils_pct, 2)
    change["ils_move"] = round(total_ils - then, 0)
    return change


def _fx_block(fx_usd_ils: float | None, fx_change_pct: float | None) -> dict | None:
    if not fx_usd_ils:
        return None
    return {"usd_ils": round(fx_usd_ils, 3), "change_pct": fx_change_pct}


# ─── daily pulse ───────────────────────────────────────────────────────


def build_pulse_facts(
    *,
    holdings: dict[str, float],
    market: dict[str, dict],
    benchmarks: list[dict],
    prev_snapshot: dict | None,
    events: list[dict],
    fx_usd_ils: float | None,
    as_of: str,
    fx_change_pct: float | None = None,
) -> dict:
    """Every number the daily pulse shows. JSON-ready.

    benchmarks: [{name, symbol, change_pct}] (24h). events: [{symbol, type, date}].
    fx_usd_ils: None when the live rate isn't available (no shekel figure then).
    """
    values = _values(holdings, market)
    total = round(sum(values.values()), 2)
    weights = _weights(values)
    changes_24h = {
        s: market[s].get("change_24h_percent") for s in values if s in market
    }
    change = _change_block(holdings, market, values, prev_snapshot, changes_24h)
    total_ils = _ils(total, fx_usd_ils)
    _add_shekel_move(change, total_ils, fx_change_pct)

    movers = sorted(
        (
            {
                "symbol": s,
                "change_pct": round(float(changes_24h[s]), 2),
                "value_usd": round(values[s], 2),
                "weight_pct": weights.get(s),
            }
            for s in values
            if changes_24h.get(s) is not None
            and abs(changes_24h[s]) >= PULSE_MOVER_PCT
        ),
        key=lambda m: abs(m["change_pct"]),
        reverse=True,
    )[:PULSE_MAX_FOCUS]

    move_pct = change["market_move_pct"]
    quiet = (
        (move_pct is None or abs(move_pct) < PULSE_QUIET_PCT)
        and not movers
        and not events
    )
    return {
        "kind": "pulse",
        "as_of": as_of,
        "total_usd": total,
        "total_ils": total_ils,
        "fx": _fx_block(fx_usd_ils, fx_change_pct),
        "change": change,
        "benchmarks": [b for b in benchmarks if b.get("change_pct") is not None],
        "movers": movers,
        "events": events,
        "top_holding": _top_holding(weights),
        "holdings_count": len(holdings),
        "unpriced": sorted(s for s in holdings if s not in values),
        "quiet": quiet,
    }


# ─── weekly brief ──────────────────────────────────────────────────────


def build_brief_facts(
    *,
    holdings: dict[str, float],
    market: dict[str, dict],
    week_changes: dict[str, float | None],
    benchmarks: list[dict],
    week_snapshot: dict | None,
    sectors: dict[str, str],
    watchlist_changes: dict[str, float | None],
    events: list[dict],
    concentration_pct: float | None,
    fx_usd_ils: float | None,
    as_of: str,
    fx_change_pct: float | None = None,
    kind: str = "brief",
) -> dict:
    """Every number the weekly brief (or, V37, the monthly summary) shows.
    JSON-ready. For "monthly" every window below is 30 days instead of 7.

    week_changes / watchlist_changes: {symbol: % over 7 days or None}.
    benchmarks: [{name, symbol, change_pct}] over the same 7 days.
    sectors: {symbol: sector name}.
    """
    values = _values(holdings, market)
    total = round(sum(values.values()), 2)
    weights = _weights(values)
    change = _change_block(holdings, market, values, week_snapshot, week_changes)
    total_ils = _ils(total, fx_usd_ils)
    _add_shekel_move(change, total_ils, fx_change_pct)

    rows = sorted(
        (
            {
                "symbol": s,
                "change_pct": round(float(week_changes[s]), 2),
                "value_usd": round(values[s], 2),
                "weight_pct": weights.get(s),
            }
            for s in values
            if week_changes.get(s) is not None
        ),
        key=lambda r: r["change_pct"],
        reverse=True,
    )
    # With one holding "best" and "worst" just repeat the portfolio's move.
    best = rows[0] if len(rows) > 1 else None
    worst = rows[-1] if len(rows) > 1 else None

    # V35: funds (ETFs, mutual funds) are baskets: no sector of their own and
    # no single-name concentration risk.
    funds = {s for s in values if sectors.get(s) == FUND_SECTOR}
    all_funds = bool(values) and funds == set(values)

    by_sector: dict[str, float] = defaultdict(float)
    for s, v in values.items():
        by_sector[sectors.get(s) or "Uncategorized"] += v
    sector_rows = sorted(
        (
            {"sector": name, "pct": round(v / total * 100, 1)}
            for name, v in by_sector.items()
        ),
        key=lambda r: r["pct"],
        reverse=True,
    ) if total > 0 and not all_funds else []

    limit = concentration_pct or DEFAULT_CONCENTRATION_PCT
    concentration = [
        {"symbol": s, "pct": w, "limit_pct": limit}
        for s, w in sorted(weights.items(), key=lambda kv: kv[1], reverse=True)
        if w >= limit and s not in funds
    ]

    watch = sorted(
        (
            {"symbol": s, "change_pct": round(float(c), 2)}
            for s, c in watchlist_changes.items()
            if c is not None and s not in holdings
        ),
        key=lambda w: abs(w["change_pct"]),
        reverse=True,
    )[:5]

    return {
        "kind": kind,
        "as_of": as_of,
        "period_days": PERIOD_DAYS.get(kind, 7),
        "total_usd": total,
        "total_ils": total_ils,
        "fx": _fx_block(fx_usd_ils, fx_change_pct),
        "change": change,
        "benchmarks": [b for b in benchmarks if b.get("change_pct") is not None],
        "holdings": rows,
        "best": best,
        "worst": worst,
        "sectors": sector_rows[:5],
        "concentration": concentration,
        "watchlist": watch,
        "events": events,
        "top_holding": _top_holding(weights),
        "holdings_count": len(holdings),
        "all_funds": all_funds,
        "unpriced": sorted(s for s in holdings if s not in values),
        "quiet": False,
    }


# ─── focus ─────────────────────────────────────────────────────────────


def pick_focus(facts: dict) -> list[str]:
    """Symbols worth a news search and a one-line "why". Empty on a quiet day."""
    if facts.get("quiet"):
        return []
    if facts["kind"] == "pulse":
        return [m["symbol"] for m in facts["movers"]]
    rows = [r for r in facts.get("holdings", []) if abs(r["change_pct"]) >= BRIEF_MOVER_PCT]
    rows.sort(key=lambda r: abs(r["change_pct"]), reverse=True)
    return [r["symbol"] for r in rows[:BRIEF_MAX_FOCUS]]


# ─── number guardrail ──────────────────────────────────────────────────

# Numbers that legitimately appear in names: "S&P 500", "Nasdaq 100", "TA-125".
_NAME_NUMBERS = (500.0, 100.0, 125.0, 35.0)
_NUM_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


class Allowed(NamedTuple):
    """Numbers the LLM may repeat. `figures` are the computed values; `context`
    are date parts, list sizes and numbers inside index names. A percent or a
    money amount must match a figure: "12%" can't ride on the month being 12."""

    figures: list[float]
    context: list[float]


def allowed_numbers(facts: dict) -> Allowed:
    figures: set[float] = set()
    context: set[float] = set(_NAME_NUMBERS)

    def walk(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            figures.add(float(v))
            figures.add(abs(float(v)))
        elif isinstance(v, str):
            m = _DATE_RE.match(v)
            if m:
                y, mo, d = (int(x) for x in m.groups())
                context.update({float(y), float(mo), float(d), float(f"{d}.{mo}")})
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            context.add(float(len(v)))
            for x in v:
                walk(x)

    walk(facts)
    return Allowed(sorted(figures), sorted(context))


def _parse(token: str) -> float:
    return float(token.replace(",", ""))


def _matches(t: float, token: str, allowed: list[float]) -> bool:
    is_int = "." not in token
    for a in allowed:
        if abs(t - a) <= max(0.06, abs(a) * 0.006):
            return True
        if is_int and round(a) == t:
            return True
    return False


def _is_amount(text: str, start: int, end: int) -> bool:
    """A percent or a money amount: "4%", "4 %", "$1,200", "1,200₪", "1,200 ש"ח"."""
    before = text[max(0, start - 2):start]
    after = text[end:end + 5]
    return (
        "$" in before
        or "₪" in before
        or after.lstrip().startswith(("%", "₪", "$", "ש\"ח", "ש״ח", "דולר", "שקל"))
    )


def unknown_numbers(text: str, allowed: Allowed) -> list[str]:
    """Number tokens in `text` that don't match any computed figure."""
    text = text or ""
    out = []
    for m in _NUM_RE.finditer(text):
        tok = m.group()
        pool = allowed.figures if _is_amount(text, m.start(), m.end()) else allowed.figures + allowed.context
        if not _matches(_parse(tok), tok, pool):
            out.append(tok)
    return out


_TEXT_FIELDS = ("headline", "personal_note", "week_summary", "watch_next")


def check_narrative(
    narrative: dict | None, facts: dict, focus: list[str]
) -> tuple[dict, list[str]]:
    """Validate the LLM's wording against the computed facts.

    Returns (clean, problems). `clean` keeps only the parts that passed: a text
    field with an unknown number is dropped, a mover note about a symbol that
    isn't in focus (or has a bad number) is dropped. `problems` feeds the one
    retry the graph allows, so the model sees what it got wrong.
    """
    if not narrative:
        return {}, []
    allowed = allowed_numbers(facts)
    problems: list[str] = []
    clean: dict = {}
    for field in _TEXT_FIELDS:
        text = narrative.get(field)
        if not text:
            continue
        bad = unknown_numbers(text, allowed)
        if bad:
            problems.append(f"{field}: numbers not in the facts: {', '.join(bad)}")
        else:
            clean[field] = text.strip()
    notes = []
    focus_set = set(focus)
    for n in narrative.get("mover_notes") or []:
        sym, note = n.get("symbol"), (n.get("note") or "").strip()
        if not note:
            continue
        if sym not in focus_set:
            problems.append(f"mover_notes: {sym} is not one of {sorted(focus_set)}")
            continue
        bad = unknown_numbers(note, allowed)
        if bad:
            problems.append(f"mover_notes[{sym}]: numbers not in the facts: {', '.join(bad)}")
            continue
        notes.append({"symbol": sym, "note": note})
    if notes:
        clean["mover_notes"] = notes
    return clean, problems
