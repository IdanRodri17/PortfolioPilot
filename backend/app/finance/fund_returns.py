"""
Official monthly fund returns and a between-imports balance estimate (V34).

The problem
-----------
The clearing-house file says what each pension / study fund held on one date.
Between imports the app knew nothing, so "is the study fund going up?" had no
answer until the next file.

The source
----------
The Capital Market Authority (רשות שוק ההון) publishes the monthly return of
every fund and investment track: Gemel-Net (provident and study funds),
Pension-Net (pension funds) and Bituach-Net (managers' insurance). The same
data is open on data.gov.il as CKAN datastore resources, one row per fund per
month: FUND_ID, FUND_NAME, REPORT_PERIOD (YYYYMM), MONTHLY_YIELD (percent).

  - Each dataset is split into 1999-2022, 2023 and "2024 to today" resources;
    the built-in ids are the current ones. If they move, the catalogue is
    searched for a datastore resource with those three fields, preferring the
    current one (or set the ids in .env).
  - Figures arrive roughly a month late, so the estimate trails by a month.

The estimate
------------
Starting from the last imported balance, for each later month that has a
published return:

    balance = balance * (1 + r - balance_fee/12) + deposit * (1 - deposit_fee)

r is the track's published monthly return. Gemel-Net and Pension-Net publish
returns before management fees, so the account's own fees are taken off here.
The estimate stops at the first month with no published return, and resets to
the real figure on every new import. It is labelled as an estimate in the UI
and the brief. For pension funds and managers' insurance it is rougher: the
insurance cost inside the product is not modelled.

Everything is plain Python and deterministic (project rule: numbers never come
from the LLM). Only public data is fetched; no personal data is sent anywhere —
the only thing in a request is the public fund number.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.finance_models import FundMonthlyReturn

logger = logging.getLogger(__name__)

CKAN_URL = "https://data.gov.il/api/3/action"
TIMEOUT = httpx.Timeout(20.0)

# Which public dataset covers which account kind.
KIND_SOURCE = {
    "hishtalmut": "gemel",
    "gemel": "gemel",
    "gemel_invest": "gemel",
    "pension": "pension",
    "managers_insurance": "insurance",
}
ROUGH_SOURCES = {"pension", "insurance"}

DEFAULT_RESOURCE_IDS = {
    # The "2024 to today" resource of each dataset (checked with `discover`
    # on Dec 12 2026). Each dataset also has 1999-2022 and 2023 resources,
    # which the estimate doesn't need: balances come from recent imports.
    "gemel": "a30dcbea-a1d2-482c-ae29-8f781f5025fb",  # גמל-נט 2024-היום
    "pension": "6d47d6b5-cb08-488b-b333-f1e717b1e1bd",  # פנסיה-נט 2024-היום
    "insurance": "c6c62cc7-fe02-4b18-8f3e-813abfbb4647",  # ביטוח-נט 2024-היום
}
DISCOVERY_TERMS = {
    "gemel": ("גמל נט", "gemelnet", "gemel net"),
    "pension": ("פנסיה נט", "pensyanet", "pensia net", "פנסיה"),
    "insurance": ("ביטוח נט", "bituachnet", "bituach net", "ביטוח"),
}
REQUIRED_FIELDS = {"FUND_ID", "REPORT_PERIOD", "MONTHLY_YIELD"}
MAX_ABS_MONTHLY_PCT = 50.0  # anything bigger is a data error, not a month
REFRESH_AFTER = timedelta(hours=20)

_resource_cache: dict[str, str] = {}


class FundReturnsError(RuntimeError):
    pass


# ─── parsing (pure) ──────────────────────────────────────────────────────────


def month_start(d: date) -> date:
    return d.replace(day=1)


def next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def month_end(d: date) -> date:
    return next_month(d) - timedelta(days=1)


def parse_report_period(raw: Any) -> date | None:
    """202410, "202410", "2024-10" or "2024-10-31" -> date(2024, 10, 1)."""
    if raw is None:
        return None
    s = str(raw).strip()
    digits = s.replace("-", "").replace("/", "")[:6]
    if len(digits) != 6 or not digits.isdigit():
        return None
    y, m = int(digits[:4]), int(digits[4:])
    if not (1990 <= y <= 2100 and 1 <= m <= 12):
        return None
    return date(y, m, 1)


def _num(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        return float(str(raw).replace(",", "").replace("%", "").strip())
    except ValueError:
        return None


def normalize_fund_id(raw: Any) -> str | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s or None


def parse_records(records: Iterable[dict]) -> list[dict]:
    """CKAN rows -> [{fund_id, period, monthly_yield_pct, fund_name}], clean."""
    out: dict[tuple[str, date], dict] = {}
    for r in records:
        fid = normalize_fund_id(r.get("FUND_ID"))
        period = parse_report_period(r.get("REPORT_PERIOD"))
        y = _num(r.get("MONTHLY_YIELD"))
        if not fid or period is None or y is None or abs(y) > MAX_ABS_MONTHLY_PCT:
            continue
        out[(fid, period)] = {
            "fund_id": fid,
            "period": period,
            "monthly_yield_pct": y,
            "fund_name": (str(r.get("FUND_NAME") or "").strip() or None),
        }
    return sorted(out.values(), key=lambda x: (x["fund_id"], x["period"]))


# ─── the estimate (pure) ─────────────────────────────────────────────────────


def estimate_balance(account: dict, returns: dict[date, float], today: date) -> dict | None:
    """Roll the last imported balance forward with the published returns.

    `returns` maps the first day of a month to that month's return in percent.
    Returns None when there's nothing to add (no base balance, or no published
    month after the balance date).
    """
    base = account.get("balance_ils")
    base_date = account.get("balance_date")
    if base is None or base_date is None or not returns:
        return None
    fee_bal = (account.get("fee_balance_pct") or 0.0) / 100.0
    fee_dep = (account.get("fee_deposit_pct") or 0.0) / 100.0
    deposit = account.get("monthly_deposit_ils") or 0.0
    if account.get("is_active") is False:
        deposit = 0.0
    # The balance is "as of" its date; the first month to add is the next one.
    m = next_month(base_date)
    last_full = month_start(today) - timedelta(days=1)  # end of last month
    bal = float(base)
    growth_factor = 1.0
    deposits = 0.0
    months = 0
    last_used: date | None = None
    while m <= last_full:
        r = returns.get(m)
        if r is None:
            break  # stop at the first gap; never skip a month
        bal = bal * (1 + r / 100.0 - fee_bal / 12.0) + deposit * (1 - fee_dep)
        growth_factor *= 1 + r / 100.0
        deposits += deposit * (1 - fee_dep)
        months += 1
        last_used = m
        m = next_month(m)
    if months == 0:
        return None
    source = KIND_SOURCE.get(account.get("kind"), "gemel")
    return {
        "estimated_balance_ils": round(bal, 2),
        "estimate_as_of": month_end(last_used),
        "months": months,
        "base_balance_ils": round(float(base), 2),
        "base_date": base_date,
        "track_return_pct": round((growth_factor - 1) * 100, 2),
        "deposits_ils": round(deposits, 2),
        "change_ils": round(bal - float(base), 2),
        "rough": source in ROUGH_SOURCES,
    }


# ─── data.gov.il client ──────────────────────────────────────────────────────


def _get(client: httpx.Client, action: str, params: dict) -> dict:
    resp = client.get(f"{CKAN_URL}/{action}", params=params)
    resp.raise_for_status()
    body = resp.json()
    if not body.get("success"):
        raise FundReturnsError(f"{action} failed: {body.get('error')}")
    return body["result"]


def _configured_id(source: str) -> str | None:
    s = get_settings()
    return {
        "gemel": s.gemelnet_resource_id,
        "pension": s.pensionnet_resource_id,
        "insurance": s.bituachnet_resource_id,
    }[source] or DEFAULT_RESOURCE_IDS[source]


def discover_resources(client: httpx.Client, source: str) -> list[dict]:
    """Datastore resources in the catalogue that look like `source`'s returns.

    A candidate must have FUND_ID, REPORT_PERIOD and MONTHLY_YIELD. Candidates
    whose dataset title mentions the source come first.
    """
    seen: set[str] = set()
    found: list[dict] = []
    terms = DISCOVERY_TERMS[source]
    for q in terms:
        try:
            res = _get(client, "package_search", {"q": q, "rows": 20})
        except Exception as exc:  # noqa: BLE001
            logger.warning("fund returns: catalogue search %r failed — %s", q, exc)
            continue
        for pkg in res.get("results", []):
            title = f"{pkg.get('title') or ''} {pkg.get('name') or ''}"
            for r in pkg.get("resources", []):
                rid = r.get("id")
                if not rid or rid in seen or not r.get("datastore_active", True):
                    continue
                seen.add(rid)
                try:
                    meta = _get(client, "datastore_search", {"resource_id": rid, "limit": 0})
                except Exception:  # noqa: BLE001 — not a datastore resource
                    continue
                fields = {f.get("id") for f in meta.get("fields", [])}
                if not REQUIRED_FIELDS <= fields:
                    continue
                found.append(
                    {
                        "resource_id": rid,
                        "dataset": pkg.get("title") or pkg.get("name"),
                        "resource": r.get("name"),
                        "title_match": any(t.lower() in title.lower() for t in terms),
                    }
                )
    found.sort(key=_candidate_rank)
    return found


def _candidate_rank(c: dict) -> tuple:
    """Title match first, then the open-ended "to today" resource, then the
    newest year in its name."""
    name = f"{c.get('resource') or ''}"
    years = [int(y) for y in re.findall(r"(?:19|20)\d\d", name)]
    current = any(w in name for w in ("היום", "today", "current"))
    return (not c["title_match"], not current, -(max(years) if years else 0))


def resource_id_for(client: httpx.Client, source: str) -> str | None:
    rid = _configured_id(source) or _resource_cache.get(source)
    if rid:
        return rid
    candidates = [c for c in discover_resources(client, source) if c["title_match"]]
    # Never borrow another source's dataset by accident.
    others = {_configured_id(s) for s in DEFAULT_RESOURCE_IDS if s != source}
    candidates = [c for c in candidates if c["resource_id"] not in others]
    if not candidates:
        logger.warning("fund returns: no %s resource found on data.gov.il", source)
        return None
    _resource_cache[source] = candidates[0]["resource_id"]
    logger.warning(
        "fund returns: using %s resource %s (%s)", source, candidates[0]["resource_id"], candidates[0]["dataset"]
    )
    return _resource_cache[source]


def _filter_value(fund_id: str) -> Any:
    return int(fund_id) if fund_id.isdigit() else fund_id


def fetch_fund(client: httpx.Client, source: str, fund_id: str) -> list[dict]:
    rid = resource_id_for(client, source)
    if not rid:
        raise FundReturnsError(f"no data.gov.il resource for {source}")
    res = _get(
        client,
        "datastore_search",
        {
            "resource_id": rid,
            "filters": json.dumps({"FUND_ID": _filter_value(fund_id)}),
            "sort": "REPORT_PERIOD desc",
            "limit": 400,
        },
    )
    return parse_records(res.get("records", []))


def search_funds(client: httpx.Client, source: str, q: str, limit: int = 15) -> list[dict]:
    """Full-text search by fund / track name; one row per fund, newest month."""
    rid = resource_id_for(client, source)
    if not rid:
        raise FundReturnsError(f"no data.gov.il resource for {source}")
    res = _get(
        client,
        "datastore_search",
        {"resource_id": rid, "q": q, "sort": "REPORT_PERIOD desc", "limit": 300},
    )
    best: dict[str, dict] = {}
    for row in parse_records(res.get("records", [])):
        cur = best.get(row["fund_id"])
        if cur is None or row["period"] > cur["period"]:
            best[row["fund_id"]] = row
    rows = sorted(best.values(), key=lambda r: r["fund_name"] or "")[:limit]
    return [
        {"fund_id": r["fund_id"], "fund_name": r["fund_name"], "latest_period": r["period"]} for r in rows
    ]


def make_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, headers={"User-Agent": "PortfolioPilot/1.0"})


# ─── storage ─────────────────────────────────────────────────────────────────


def store_returns(db: Session, source: str, rows: list[dict]) -> int:
    """Upsert rows; returns how many were new or changed."""
    if not rows:
        return 0
    fid = rows[0]["fund_id"]
    existing = {
        r.period: r
        for r in db.query(FundMonthlyReturn).filter(
            FundMonthlyReturn.source == source, FundMonthlyReturn.fund_id == fid
        )
    }
    changed = 0
    now = datetime.now(timezone.utc)
    for row in rows:
        cur = existing.get(row["period"])
        if cur is None:
            db.add(FundMonthlyReturn(source=source, fetched_at=now, **row))
            changed += 1
        else:
            if cur.monthly_yield_pct != row["monthly_yield_pct"]:
                cur.monthly_yield_pct = row["monthly_yield_pct"]
                changed += 1
            cur.fund_name = row["fund_name"] or cur.fund_name
            cur.fetched_at = now
    return changed


def returns_for(db: Session, keys: Iterable[tuple[str, str]]) -> dict[tuple[str, str], dict[date, float]]:
    keys = set(keys)
    out: dict[tuple[str, str], dict[date, float]] = {k: {} for k in keys}
    if not keys:
        return out
    fids = {k[1] for k in keys}
    for r in db.query(FundMonthlyReturn).filter(FundMonthlyReturn.fund_id.in_(fids)):
        k = (r.source, r.fund_id)
        if k in out:
            out[k][r.period] = r.monthly_yield_pct
    return out


def account_key(account: dict) -> tuple[str, str] | None:
    fid = normalize_fund_id(account.get("fund_id"))
    source = KIND_SOURCE.get(account.get("kind"))
    if not fid or not source:
        return None
    return source, fid


def attach_estimates(db: Session, accounts: list[dict], today: date) -> None:
    """Add account["estimate"] (or None) in place, from stored returns only."""
    keys = {k for a in accounts if (k := account_key(a))}
    by_key = returns_for(db, keys)
    for a in accounts:
        k = account_key(a)
        a["estimate"] = estimate_balance(a, by_key.get(k, {}), today) if k else None


def _fresh(db: Session, source: str, fid: str) -> bool:
    row = (
        db.query(FundMonthlyReturn)
        .filter(FundMonthlyReturn.source == source, FundMonthlyReturn.fund_id == fid)
        .order_by(FundMonthlyReturn.fetched_at.desc())
        .first()
    )
    if row is None or row.fetched_at is None:
        return False
    fetched = row.fetched_at if row.fetched_at.tzinfo else row.fetched_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - fetched < REFRESH_AFTER


def sync_returns(
    db: Session,
    accounts: list[dict],
    client: httpx.Client | None = None,
    force: bool = False,
) -> dict:
    """Fetch returns for every fund the accounts point to. Commits."""
    keys = sorted({k for a in accounts if (k := account_key(a))})
    report = {"funds": len(keys), "fetched": 0, "new_rows": 0, "errors": []}
    if not keys or not get_settings().fund_returns_enabled:
        return report
    own = client is None
    client = client or make_client()
    try:
        for source, fid in keys:
            if not force and _fresh(db, source, fid):
                continue
            try:
                rows = fetch_fund(client, source, fid)
            except Exception as exc:  # noqa: BLE001 — one fund can't sink the rest
                logger.warning("fund returns: %s/%s failed — %s", source, fid, exc)
                report["errors"].append({"source": source, "fund_id": fid, "error": str(exc)[:200]})
                continue
            report["fetched"] += 1
            if not rows:
                report["errors"].append({"source": source, "fund_id": fid, "error": "not found"})
                continue
            report["new_rows"] += store_returns(db, source, rows)
        db.commit()
    finally:
        if own:
            client.close()
    return report


def sync_all_due() -> dict:
    """Scheduler entry: refresh every fund any household points to."""
    from app.db.base import SessionLocal
    from app.db.finance_models import SavingsAccount

    db = SessionLocal()
    try:
        accounts = [
            {"kind": a.kind, "fund_id": a.fund_id}
            for a in db.query(SavingsAccount).filter(SavingsAccount.fund_id.isnot(None))
        ]
        return sync_returns(db, accounts)
    finally:
        db.close()


async def evaluate_fund_returns_due() -> None:
    import asyncio

    if not get_settings().fund_returns_enabled:
        return
    try:
        report = await asyncio.to_thread(sync_all_due)
        if report["fetched"]:
            logger.warning("fund returns: %s", report)
    except Exception:  # noqa: BLE001
        logger.exception("fund returns sync failed")


# ─── CLI: check the data source from the user's own machine ──────────────────


def _cli(argv: list[str]) -> int:
    """python -m app.finance.fund_returns discover|fund <source> <id>|search <source> <text>"""
    if not argv or argv[0] not in {"discover", "fund", "search"}:
        print(_cli.__doc__)
        return 2
    with make_client() as client:
        if argv[0] == "discover":
            for source in DEFAULT_RESOURCE_IDS:
                print(f"== {source} (in use: {_configured_id(source) or 'auto'})")
                for c in discover_resources(client, source):
                    mark = "*" if c["title_match"] else " "
                    print(f" {mark} {c['resource_id']}  {c['dataset']} / {c['resource']}")
            return 0
        if argv[0] == "fund" and len(argv) == 3:
            rows = fetch_fund(client, argv[1], argv[2])
            for r in rows[-13:]:
                print(f"{r['period']:%Y-%m}  {r['monthly_yield_pct']:+.2f}%  {r['fund_name'] or ''}")
            print(f"{len(rows)} months")
            return 0
        if argv[0] == "search" and len(argv) >= 3:
            for r in search_funds(client, argv[1], " ".join(argv[2:])):
                print(f"{r['fund_id']:>8}  {r['latest_period']:%Y-%m}  {r['fund_name']}")
            return 0
    print(_cli.__doc__)
    return 2


if __name__ == "__main__":
    import sys

    raise SystemExit(_cli(sys.argv[1:]))
