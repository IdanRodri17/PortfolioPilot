"""Child savings: compare a child's provident fund to the other "חיסכון לכל ילד"
funds at the same risk level, and say when moving is worth it.

Data: the same official monthly returns the app already pulls for pensions
and study funds (Gemel-Net on data.gov.il, see fund_returns.py). Every
"חיסכון לכל ילד" track is a provident fund there, with the program in its name
("... חסכון לכל ילד ... סיכון בינוני"). The risk level comes from the name:
מועט / נמוך -> low, בינוני -> medium, מוגבר / גבוה -> high; הלכה and שריעה tracks
are compared only with each other.

Comparison: compound the monthly returns over the last 12, 36 and 60 months
that the child's fund has, over the same months for every peer, and rank on
the 3-year yearly average (12 months when there's less history). Returns are
as published (before management fees). Bituach Leumi pays the fees until 21,
so gross returns are the fair comparison until then.

Moving is free and allowed any time for a provident fund (Bituach Leumi:
https://www.btl.gov.il/benefits/children/HisahoLayeled/Pages/mavar.aspx).
A bank saving can't move, so it isn't compared.

Past returns don't promise future ones; the UI and messages say so. Pure
logic first, then the DB / network boundary.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from statistics import median

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.finance_models import FundMonthlyReturn
from app.finance import fund_returns

logger = logging.getLogger(__name__)

SOURCE = "gemel"
NAME_RE = re.compile(r"לכל\s*ה?ילד")
SEARCH_TERM = "ילד"
PEERS_REFRESH_AFTER = timedelta(days=25)  # returns are published monthly
MIN_PEERS = 3

# When to suggest moving: the fund trails the median of its group by at least
# this many points a year (on the ranking window) and sits in the bottom third,
# and the best alternative is at least SWITCH_GAP_TO_BEST ahead.
SWITCH_BELOW_MEDIAN = 0.75
SWITCH_GAP_TO_BEST = 1.0
CONSIDER_BELOW_MEDIAN = 0.4

RISK_LABELS_HE = {"low": "סיכון נמוך", "medium": "סיכון בינוני", "high": "סיכון גבוה",
                  "halacha": "הלכה", "sharia": "שריעה", "other": "מסלול אחר"}


# ─── pure ────────────────────────────────────────────────────────────────────


def is_child_fund(name: str | None) -> bool:
    return bool(name and NAME_RE.search(name))


def risk_of(name: str | None) -> str:
    n = name or ""
    if "הלכה" in n:
        return "halacha"
    if "שריעה" in n or "שריעא" in n:
        return "sharia"
    if "מועט" in n or "נמוך" in n:
        return "low"
    if "בינוני" in n:
        return "medium"
    if "מוגבר" in n or "גבוה" in n:
        return "high"
    return "other"


def _prev_month(d: date, n: int) -> date:
    idx = d.year * 12 + (d.month - 1) - n
    return date(idx // 12, idx % 12 + 1, 1)


def window_return(returns: dict[date, float], end: date, months: int) -> float | None:
    """Compounded % over `months` months ending at `end` (inclusive), or None
    if any month is missing."""
    g = 1.0
    for i in range(months):
        p = _prev_month(end, i)
        if p not in returns:
            return None
        g *= 1 + returns[p] / 100
    return (g - 1) * 100


def yearly(cum_pct: float | None, months: int) -> float | None:
    if cum_pct is None:
        return None
    return ((1 + cum_pct / 100) ** (12 / months) - 1) * 100


def _stats(returns: dict[date, float], end: date) -> dict:
    out = {}
    for m in (12, 36, 60):
        cum = window_return(returns, end, m)
        out[f"m{m}_pct"] = None if cum is None else round(cum, 2)
        out[f"y{m}_pct"] = None if cum is None else round(yearly(cum, m), 2)
    return out


def compare(fund_id: str, returns: dict[str, dict[date, float]], names: dict[str, str]) -> dict:
    """Where `fund_id` stands among the child-savings funds at its risk level.

    `returns` = {fund_id: {period: monthly %}} for the fund and its peers.
    """
    own = returns.get(fund_id) or {}
    name = names.get(fund_id)
    base = {"fund_id": fund_id, "fund_name": name, "status": "no_data", "risk": None,
            "risk_label_he": None, "as_of": None, "own": None, "window_months": None,
            "group_size": 0, "rank": None, "median_pct": None, "best_pct": None,
            "below_median_pts": None, "alternatives": []}
    if not own:
        return base
    if name and not is_child_fund(name):
        base["status"] = "not_child_fund"
        return base
    risk = risk_of(name)
    end = max(own)
    base.update(risk=risk, risk_label_he=RISK_LABELS_HE[risk], as_of=end, own=_stats(own, end))
    window = 36 if base["own"]["y36_pct"] is not None else 12
    key = f"y{window}_pct"
    if base["own"][key] is None:
        base["status"] = "short_history"
        return base

    peers = []
    for fid, r in returns.items():
        if fid == fund_id or not is_child_fund(names.get(fid)) or risk_of(names.get(fid)) != risk:
            continue
        s = _stats(r, end)
        if s[key] is not None:
            peers.append({"fund_id": fid, "fund_name": names.get(fid), **s})
    base["window_months"] = window
    base["group_size"] = len(peers) + 1
    if len(peers) < MIN_PEERS - 1:
        base["status"] = "few_peers"
        return base

    values = sorted([p[key] for p in peers] + [base["own"][key]], reverse=True)
    own_val = base["own"][key]
    med = median(values)
    best = values[0]
    base["rank"] = values.index(own_val) + 1
    base["median_pct"] = round(med, 2)
    base["best_pct"] = round(best, 2)
    base["below_median_pts"] = round(med - own_val, 2)
    better = sorted((p for p in peers if p[key] > own_val), key=lambda p: p[key], reverse=True)
    base["alternatives"] = [
        {"fund_id": p["fund_id"], "fund_name": p["fund_name"], "yearly_pct": p[key],
         "y12_pct": p["y12_pct"], "gap_pts": round(p[key] - own_val, 2)}
        for p in better[:3]
    ]
    bottom_third = base["rank"] > (2 * base["group_size"]) / 3
    if med - own_val >= SWITCH_BELOW_MEDIAN and bottom_third and best - own_val >= SWITCH_GAP_TO_BEST:
        base["status"] = "switch"
    elif med - own_val >= CONSIDER_BELOW_MEDIAN:
        base["status"] = "consider"
    else:
        base["status"] = "ok"
    return base


def summary_he(child_name: str, c: dict) -> str:
    """One or two sentences for the page and the reminder."""
    if c["status"] in ("no_data", "not_child_fund", "short_history", "few_peers"):
        return {
            "no_data": "עוד אין נתוני תשואה לקופה הזאת. אפשר לרענן את הנתונים, או לבדוק שמספר הקופה נכון.",
            "not_child_fund": "מספר הקופה לא נראה כמו מסלול של חיסכון לכל ילד. כדאי לבדוק אותו בדוח השנתי.",
            "short_history": "לקופה עוד אין שנה מלאה של תשואות, אז אין עדיין השוואה.",
            "few_peers": "אין מספיק קופות באותה רמת סיכון כדי להשוות.",
        }[c["status"]]
    w = "3 שנים" if c["window_months"] == 36 else "12 חודשים"
    own = c["own"][f"y{c['window_months']}_pct"]
    head = (
        f"ב-{w} האחרונות הקופה של {child_name} הניבה {own:.1f}% בשנה בממוצע, "
        f"מקום {c['rank']} מתוך {c['group_size']} קופות ב{c['risk_label_he']} (החציון {c['median_pct']:.1f}%)."
    )
    if c["status"] == "switch" and c["alternatives"]:
        a = c["alternatives"][0]
        return head + (
            f" כדאי לשקול לעבור, למשל ל-{a['fund_name']} (קופה {a['fund_id']}, {a['yearly_pct']:.1f}% בשנה)."
            " המעבר בלי עלות, מבקשים אותו מהקופה החדשה."
        )
    if c["status"] == "consider":
        return head + " קצת מתחת לחציון. שווה לעקוב בבדיקה הבאה לפני שמחליטים לעבור."
    return head + " אין סיבה לעבור כרגע."


def period_key(today: date, every_months: int) -> str:
    every = max(int(every_months or 12), 1)
    idx = (today.year * 12 + today.month - 1) // every
    return f"{every}m{idx}"


def next_check(today: date, every_months: int) -> date:
    """First day of the next comparison period."""
    every = max(int(every_months or 12), 1)
    idx = ((today.year * 12 + today.month - 1) // every + 1) * every
    return date(idx // 12, idx % 12 + 1, 1)


def child_compare_view(child: dict, c: dict | None, today: date) -> dict | None:
    """What the card shows for one child; None when no fund is linked."""
    if not child.get("fund_id") or child.get("held_at") == "bank":
        return None
    c = c or compare(child["fund_id"], {}, {})
    every = child.get("compare_every_months") or 12
    return {**c, "summary_he": summary_he(child.get("name") or "הילד", c),
            "every_months": every, "next_check": next_check(today, every)}


def compare_reminder(child: dict, c: dict, today: date) -> dict | None:
    """Once per comparison period (every 12 months by default), only when
    moving looks worth it. Household-level, like the goal reminders."""
    if c.get("status") != "switch":
        return None
    name = child.get("name") or "הילד"
    every = child.get("compare_every_months") or 12
    return {
        "key": f"child_fund:{child['id']}:{period_key(today, every)}",
        "member_id": None,
        "title_he": f"החיסכון לכל ילד של {name}: יש קופות שהניבו יותר",
        "body_he": summary_he(name, c) + " תשואות עבר לא מבטיחות תשואות בעתיד.",
        "title_en": f"{name}'s child savings: other funds did better",
        "body_en": (
            f"{name}'s fund ranks {c['rank']} of {c['group_size']} at its risk level over the last "
            f"{c['window_months']} months. Moving is free; ask the new fund. Past returns don't promise future ones."
        ),
        "kind": "children",
    }


# ─── DB / network ────────────────────────────────────────────────────────────


def stored_child_returns(db: Session) -> tuple[dict[str, dict[date, float]], dict[str, str]]:
    """All stored returns of child-savings funds, plus fund names."""
    returns: dict[str, dict[date, float]] = {}
    names: dict[str, str] = {}
    rows = db.query(FundMonthlyReturn).filter(FundMonthlyReturn.source == SOURCE).all()
    child_ids = {r.fund_id for r in rows if is_child_fund(r.fund_name)}
    for r in rows:
        if r.fund_id not in child_ids:
            continue
        returns.setdefault(r.fund_id, {})[r.period] = r.monthly_yield_pct
        if r.fund_name:
            names[r.fund_id] = r.fund_name
    return returns, names


def compare_for(db: Session, fund_ids: list[str]) -> dict[str, dict]:
    """Comparison for each linked fund, from stored data only (no network)."""
    if not fund_ids:
        return {}
    returns, names = stored_child_returns(db)
    missing = [f for f in fund_ids if f not in returns]
    if missing:
        for r in db.query(FundMonthlyReturn).filter(
            FundMonthlyReturn.source == SOURCE, FundMonthlyReturn.fund_id.in_(missing)
        ):
            returns.setdefault(r.fund_id, {})[r.period] = r.monthly_yield_pct
            if r.fund_name:
                names[r.fund_id] = r.fund_name
    return {f: compare(f, returns, names) for f in fund_ids}


def peers_fresh(db: Session, now: datetime | None = None) -> bool:
    """True when every child fund that still reports was fetched lately.
    (A fund refreshed alone, like the child's own, doesn't make the rest fresh.)"""
    now = now or datetime.now(timezone.utc)
    rows = (
        db.query(FundMonthlyReturn.fund_id, FundMonthlyReturn.fund_name,
                 FundMonthlyReturn.period, FundMonthlyReturn.fetched_at)
        .filter(FundMonthlyReturn.source == SOURCE)
        .all()
    )
    per_fund: dict[str, dict] = {}
    for fid, name, period, fetched in rows:
        if not is_child_fund(name):
            continue
        f = per_fund.setdefault(fid, {"period": period, "fetched": fetched})
        f["period"] = max(f["period"], period)
        if fetched and (f["fetched"] is None or fetched > f["fetched"]):
            f["fetched"] = fetched
    if len(per_fund) < MIN_PEERS:
        return False
    newest = max(f["period"] for f in per_fund.values())
    cutoff = _prev_month(newest, 4)
    for f in per_fund.values():
        if f["period"] < cutoff:  # closed or merged fund, no longer published
            continue
        fetched = f["fetched"]
        if fetched is None:
            return False
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        if now - fetched >= PEERS_REFRESH_AFTER:
            return False
    return True


def fetch_child_funds(client: httpx.Client, max_pages: int = 10, page: int = 5000) -> list[dict]:
    """Every child-savings fund's monthly rows from the current Gemel-Net resource."""
    rid = fund_returns.resource_id_for(client, SOURCE)
    if not rid:
        raise fund_returns.FundReturnsError("no data.gov.il resource for gemel")
    out: list[dict] = []
    for i in range(max_pages):
        res = fund_returns._get(
            client, "datastore_search",
            {"resource_id": rid, "q": SEARCH_TERM, "limit": page, "offset": i * page},
        )
        records = res.get("records", [])
        out += [r for r in fund_returns.parse_records(records) if is_child_fund(r["fund_name"])]
        if len(records) < page:
            break
    return out


def sync_child_peers(
    db: Session, linked: list[str] | None = None, client: httpx.Client | None = None, force: bool = False
) -> dict:
    """Pull the returns of all child-savings funds (public data only), plus any
    linked fund the name search missed. Commits."""
    report = {"skipped": None, "funds": 0, "new_rows": 0, "error": None}
    if not get_settings().fund_returns_enabled:
        report["skipped"] = "disabled"
        return report
    if not force and peers_fresh(db):
        report["skipped"] = "fresh"
        return report
    own = client is None
    client = client or fund_returns.make_client()
    try:
        rows = fetch_child_funds(client)
        by_fund: dict[str, list[dict]] = {}
        for r in rows:
            by_fund.setdefault(r["fund_id"], []).append(r)
        for fid in linked or []:
            if fid not in by_fund:
                extra = fund_returns.fetch_fund(client, SOURCE, fid)
                if extra:
                    by_fund[fid] = extra
    except Exception as exc:  # noqa: BLE001
        logger.warning("child fund compare: fetch failed — %s", exc)
        report["error"] = str(exc)[:200]
        return report
    finally:
        if own:
            client.close()
    for fid_rows in by_fund.values():
        report["new_rows"] += fund_returns.store_returns(db, SOURCE, fid_rows)
    db.commit()
    report["funds"] = len(by_fund)
    return report


def search_child_funds(client: httpx.Client, q: str) -> list[dict]:
    """Find a child-savings fund number by company or track name."""
    hits = fund_returns.search_funds(client, SOURCE, f"{q} {SEARCH_TERM}", limit=40)
    return [
        {**h, "risk": risk_of(h["fund_name"]), "risk_label_he": RISK_LABELS_HE[risk_of(h["fund_name"])]}
        for h in hits if is_child_fund(h["fund_name"])
    ][:15]


def sync_due() -> dict:
    """Scheduler entry: refresh the peers' returns about once a month, only if
    some household linked a child's fund."""
    from app.db.base import SessionLocal
    from app.db.child_models import ChildSaving

    db = SessionLocal()
    try:
        linked = sorted({c.fund_id for c in db.query(ChildSaving).filter(ChildSaving.fund_id.isnot(None))})
        if not linked:
            return {"skipped": "no linked funds"}
        return sync_child_peers(db, linked)
    finally:
        db.close()


async def evaluate_child_fund_compare_due() -> None:
    import asyncio

    if not get_settings().fund_returns_enabled:
        return
    try:
        report = await asyncio.to_thread(sync_due)
        if report.get("funds"):
            logger.warning("child fund compare: %s", report)
    except Exception:  # noqa: BLE001
        logger.exception("child fund compare job failed")


# ─── CLI: check the data from the user's own machine ─────────────────────────


def _cli(argv: list[str]) -> int:
    """python -m app.finance.child_fund_compare funds|compare <fund_id>"""
    if argv[:1] == ["funds"]:
        with fund_returns.make_client() as client:
            rows = fetch_child_funds(client)
        latest: dict[str, dict] = {}
        for r in rows:
            if r["fund_id"] not in latest or r["period"] > latest[r["fund_id"]]["period"]:
                latest[r["fund_id"]] = r
        for r in sorted(latest.values(), key=lambda x: (risk_of(x["fund_name"]), x["fund_name"] or "")):
            print(f"{r['fund_id']:>8}  {risk_of(r['fund_name']):<8} {r['period']:%Y-%m}  {r['fund_name']}")
        print(f"{len(latest)} child-savings funds, {len(rows)} monthly rows")
        return 0
    if argv[:1] == ["compare"] and len(argv) == 2:
        with fund_returns.make_client() as client:
            rows = fetch_child_funds(client)
            if not any(r["fund_id"] == argv[1] for r in rows):
                rows += fund_returns.fetch_fund(client, SOURCE, argv[1])
        returns: dict[str, dict[date, float]] = {}
        names: dict[str, str] = {}
        for r in rows:
            returns.setdefault(r["fund_id"], {})[r["period"]] = r["monthly_yield_pct"]
            if r["fund_name"]:
                names[r["fund_id"]] = r["fund_name"]
        c = compare(argv[1], returns, names)
        print(summary_he("הילד", c))
        for a in c["alternatives"]:
            print(f"  {a['fund_id']:>8}  {a['yearly_pct']:.2f}%  {a['fund_name']}")
        return 0
    print(_cli.__doc__)
    return 2


if __name__ == "__main__":
    import sys

    raise SystemExit(_cli(sys.argv[1:]))
