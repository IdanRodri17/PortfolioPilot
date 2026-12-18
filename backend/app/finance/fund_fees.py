"""
Management fees beside returns, against similar funds (V44).

The question
------------
"Is my study fund / pension fund expensive, and does it trail similar funds
once fees are taken off?" The fund comparison so far looked at returns only,
and the returns Gemel-Net and Pension-Net publish are before management fees.

The source
----------
The same official datasets the app already reads (fund_returns.py): Gemel-Net,
Pension-Net and Bituach-Net on data.gov.il, one row per fund per month. Besides
the monthly return each row has the fund's group (FUND_CLASSIFICATION,
SPECIALIZATION, SUB_SPECIALIZATION), its average management fees
(AVG_ANNUAL_MANAGEMENT_FEE from the balance, AVG_DEPOSIT_FEE from deposits)
and its trailing yearly returns (AVG_ANNUAL_YIELD_TRAILING_3YRS / _5YRS).
mygemel.net was looked at and not used: no API, gross returns only.

The comparison
--------------
For each of the household's accounts with a fund number: the fund's newest
month, and every fund in the same group that month. Then:

  - the account's own fees (from the clearing-house file; the fund's average
    when the file has none) beside the group's median fees;
  - the 5-year yearly return (3-year when there's less history) minus fees,
    for the fund and for each peer (peers with their average fee), and where
    the fund ranks;
  - what the fee gap costs a year in ₪, from the balance and the deposits.

It flags a fee clearly above the median (fees can be negotiated with the fund)
and a return after fees that trails the median by a point a year and sits in
the bottom third. It never names another fund: information only, not
investment advice, and past returns don't promise future ones.

Plain Python and deterministic. Only public data is fetched; the only thing in
a request is the public fund number or the group's names.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Iterable

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.fund_snapshot_models import FundSnapshot
from app.finance import fund_returns
from app.finance.logic import KIND_LABELS

logger = logging.getLogger(__name__)

MIN_PEERS = 4
FEE_GAP_BALANCE = 0.15  # points of the balance a year
FEE_GAP_DEPOSIT = 0.5  # points of each deposit
MIN_COST_ILS = 100.0  # a gap smaller than this a year isn't worth a message
TRAIL_PTS = 1.0  # points a year below the median, after fees
REFRESH_AFTER = timedelta(days=25)  # published monthly
GROUP_FIELDS = ("FUND_CLASSIFICATION", "SPECIALIZATION", "SUB_SPECIALIZATION")
DISCLAIMER_HE = "מידע בלבד, לא ייעוץ השקעות. תשואת עבר אינה מבטיחה תשואה בעתיד."


# ─── parsing (pure) ──────────────────────────────────────────────────────────


def _text(raw: Any) -> str | None:
    s = str(raw or "").strip()
    return s or None


def parse_snapshot(r: dict, source: str) -> dict | None:
    fid = fund_returns.normalize_fund_id(r.get("FUND_ID"))
    period = fund_returns.parse_report_period(r.get("REPORT_PERIOD"))
    if not fid or period is None:
        return None
    num = fund_returns._num
    return {
        "source": source,
        "fund_id": fid,
        "period": period,
        "fund_name": _text(r.get("FUND_NAME")),
        "managing_company": _text(r.get("MANAGING_CORPORATION") or r.get("PARENT_COMPANY_NAME")),
        "classification": _text(r.get("FUND_CLASSIFICATION")),
        "specialization": _text(r.get("SPECIALIZATION")),
        "sub_specialization": _text(r.get("SUB_SPECIALIZATION")),
        "fee_balance_pct": num(r.get("AVG_ANNUAL_MANAGEMENT_FEE")),
        "fee_deposit_pct": num(r.get("AVG_DEPOSIT_FEE")),
        "yearly_3y_pct": num(r.get("AVG_ANNUAL_YIELD_TRAILING_3YRS")),
        "yearly_5y_pct": num(r.get("AVG_ANNUAL_YIELD_TRAILING_5YRS")),
        "total_assets": num(r.get("TOTAL_ASSETS")),
    }


def group_of(s: dict) -> tuple:
    return (s.get("classification"), s.get("specialization"), s.get("sub_specialization"))


# ─── the comparison (pure) ───────────────────────────────────────────────────


def _r2(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


def compare(account: dict, own: dict | None, peers: Iterable[dict]) -> dict:
    """Where one account's fund stands in its group, fees and returns."""
    base = {
        "account_id": account["id"],
        "member_id": account.get("member_id"),
        "kind": account.get("kind"),
        "provider": account.get("provider"),
        "fund_id": fund_returns.normalize_fund_id(account.get("fund_id")),
        "status": "no_data",
        "fund_name": None,
        "period": None,
        "group_he": None,
        "group_size": 0,
        "own_fee_balance_pct": None,
        "own_fee_deposit_pct": None,
        "fee_source": None,
        "median_fee_balance_pct": None,
        "median_fee_deposit_pct": None,
        "window_years": None,
        "own_yearly_pct": None,
        "own_after_fees_pct": None,
        "median_yearly_pct": None,
        "median_after_fees_pct": None,
        "rank": None,
        "fee_gap_cost_ils": None,
        "flags": [],
    }
    if own is None:
        return base
    group = group_of(own)
    peers = [p for p in peers if p["fund_id"] != own["fund_id"] and p["period"] == own["period"] and group_of(p) == group]
    base.update(
        fund_name=own.get("fund_name"),
        period=own["period"].isoformat(),
        group_he=" · ".join(x for x in group if x) or None,
        group_size=len(peers) + 1,
    )
    mine_bal, mine_dep = account.get("fee_balance_pct"), account.get("fee_deposit_pct")
    base["fee_source"] = "yours" if mine_bal is not None else "fund_average"
    own_bal = mine_bal if mine_bal is not None else own.get("fee_balance_pct")
    own_dep = mine_dep if mine_dep is not None else own.get("fee_deposit_pct")
    base["own_fee_balance_pct"], base["own_fee_deposit_pct"] = _r2(own_bal), _r2(own_dep)

    if len(peers) < MIN_PEERS - 1:
        base["status"] = "few_peers"
        return base

    bal_fees = [p["fee_balance_pct"] for p in peers + [own] if p.get("fee_balance_pct") is not None]
    dep_fees = [p["fee_deposit_pct"] for p in peers + [own] if p.get("fee_deposit_pct") is not None]
    med_bal = median(bal_fees) if bal_fees else None
    med_dep = median(dep_fees) if dep_fees else None
    base["median_fee_balance_pct"], base["median_fee_deposit_pct"] = _r2(med_bal), _r2(med_dep)

    key = "yearly_5y_pct" if own.get("yearly_5y_pct") is not None else "yearly_3y_pct"
    if own.get(key) is not None:
        base["window_years"] = 5 if key == "yearly_5y_pct" else 3
        nets = [p[key] - (p.get("fee_balance_pct") or 0.0) for p in peers if p.get(key) is not None]
        grosses = [p[key] for p in peers if p.get(key) is not None]
        own_net = own[key] - (own_bal or 0.0)
        base["own_yearly_pct"], base["own_after_fees_pct"] = _r2(own[key]), _r2(own_net)
        if len(nets) >= MIN_PEERS - 1:
            all_nets = sorted(nets + [own_net], reverse=True)
            base["median_yearly_pct"] = _r2(median(grosses + [own[key]]))
            base["median_after_fees_pct"] = _r2(median(all_nets))
            base["rank"] = all_nets.index(own_net) + 1
            base["ranked"] = len(all_nets)
            bottom_third = base["rank"] > 2 * len(all_nets) / 3
            if median(all_nets) - own_net >= TRAIL_PTS and bottom_third:
                base["flags"].append("trails")

    gap_bal = (own_bal - med_bal) if own_bal is not None and med_bal is not None else None
    gap_dep = (own_dep - med_dep) if own_dep is not None and med_dep is not None else None
    balance = account.get("balance_ils") or 0.0
    deposits_year = (account.get("monthly_deposit_ils") or 0.0) * 12
    cost = max(gap_bal or 0.0, 0.0) * balance / 100 + max(gap_dep or 0.0, 0.0) * deposits_year / 100
    base["fee_gap_cost_ils"] = round(cost) if (balance or deposits_year) else None
    if ((gap_bal or 0) >= FEE_GAP_BALANCE or (gap_dep or 0) >= FEE_GAP_DEPOSIT) and (
        base["fee_gap_cost_ils"] is None or base["fee_gap_cost_ils"] >= MIN_COST_ILS
    ):
        base["flags"].append("fee_high")
    base["status"] = "attention" if base["flags"] else "ok"
    return base


def _label_he(c: dict) -> str:
    kind = KIND_LABELS["he"].get(c.get("kind"), c.get("kind") or "")
    return f"{kind} ב{c['provider']}" if c.get("provider") else kind


def _label_en(c: dict) -> str:
    kind = KIND_LABELS["en"].get(c.get("kind"), c.get("kind") or "")
    return f"{kind} at {c['provider']}" if c.get("provider") else kind


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.2f}%"


def _half(today: date) -> str:
    return f"{today.year}H{1 if today.month <= 6 else 2}"


def fee_reminders(c: dict, today: date) -> list[dict]:
    """At most one message per flag per half-year."""
    out = []
    he, en = _label_he(c), _label_en(c)
    if "fee_high" in c["flags"]:
        cost = c.get("fee_gap_cost_ils")
        cost_he = f" ההפרש עולה בערך ₪{cost:,} בשנה." if cost else ""
        cost_en = f" The gap costs about ₪{cost:,} a year." if cost else ""
        out.append({
            "key": f"fees:{c['account_id']}:fee_high:{_half(today)}",
            "member_id": c.get("member_id"),
            "kind": "savings",
            "title_he": f"דמי הניהול ב{he} גבוהים מהחציון",
            "body_he": (
                f"אצלך {_pct(c['own_fee_balance_pct'])} מהצבירה ו-{_pct(c['own_fee_deposit_pct'])} מההפקדה, "
                f"והחציון בקופות דומות הוא {_pct(c['median_fee_balance_pct'])} ו-{_pct(c['median_fee_deposit_pct'])}."
                f"{cost_he} אפשר לבקש מהקופה להוריד דמי ניהול."
            ),
            "title_en": f"Fees in {en} are above the median",
            "body_en": (
                f"You pay {_pct(c['own_fee_balance_pct'])} of the balance and {_pct(c['own_fee_deposit_pct'])} of deposits; "
                f"the median of similar funds is {_pct(c['median_fee_balance_pct'])} and {_pct(c['median_fee_deposit_pct'])}."
                f"{cost_en} You can ask the fund to lower them."
            ),
        })
    if "trails" in c["flags"]:
        y = c["window_years"]
        out.append({
            "key": f"fees:{c['account_id']}:trails:{_half(today)}",
            "member_id": c.get("member_id"),
            "kind": "savings",
            "title_he": f"{he}: תשואה אחרי דמי ניהול נמוכה מקופות דומות",
            "body_he": (
                f"ב-{y} השנים האחרונות: {_pct(c['own_after_fees_pct'])} בשנה אחרי דמי ניהול, "
                f"לעומת חציון של {_pct(c['median_after_fees_pct'])} ב-{c['ranked']} קופות באותו מסלול "
                f"(מקום {c['rank']}). שווה לבדוק. {DISCLAIMER_HE}"
            ),
            "title_en": f"{en}: return after fees trails similar funds",
            "body_en": (
                f"Over {y} years: {_pct(c['own_after_fees_pct'])} a year after fees, against a median of "
                f"{_pct(c['median_after_fees_pct'])} across {c['ranked']} funds in the same track "
                f"(rank {c['rank']}). Worth a look. Information only; past returns don't promise future ones."
            ),
        })
    return out


# ─── network (public data only) ──────────────────────────────────────────────


def fetch_latest(client: httpx.Client, source: str, fund_id: str) -> tuple[dict | None, Any]:
    """(snapshot, the REPORT_PERIOD exactly as the dataset stores it)."""
    rid = fund_returns.resource_id_for(client, source)
    if not rid:
        raise fund_returns.FundReturnsError(f"no data.gov.il resource for {source}")
    res = fund_returns._get(
        client,
        "datastore_search",
        {
            "resource_id": rid,
            "filters": json.dumps({"FUND_ID": fund_returns._filter_value(fund_id)}),
            "sort": "REPORT_PERIOD desc",
            "limit": 1,
        },
    )
    recs = res.get("records", [])
    if not recs:
        return None, None
    return parse_snapshot(recs[0], source), recs[0].get("REPORT_PERIOD")


def fetch_group(client: httpx.Client, source: str, own: dict, raw_period: Any = None) -> list[dict]:
    """Every fund in `own`'s group, in the same month."""
    rid = fund_returns.resource_id_for(client, source)
    filters: dict[str, Any] = {"REPORT_PERIOD": raw_period if raw_period is not None else int(own["period"].strftime("%Y%m"))}
    for field, key in zip(GROUP_FIELDS, ("classification", "specialization", "sub_specialization")):
        if own.get(key):
            filters[field] = own[key]
    res = fund_returns._get(client, "datastore_search", {"resource_id": rid, "filters": json.dumps(filters), "limit": 1000})
    return [s for s in (parse_snapshot(r, source) for r in res.get("records", [])) if s]


# ─── storage ─────────────────────────────────────────────────────────────────


def store(db: Session, rows: list[dict]) -> int:
    now = datetime.now(timezone.utc)
    n = 0
    for s in rows:
        cur = (
            db.query(FundSnapshot)
            .filter(FundSnapshot.source == s["source"], FundSnapshot.fund_id == s["fund_id"], FundSnapshot.period == s["period"])
            .first()
        )
        if cur is None:
            db.add(FundSnapshot(fetched_at=now, **s))
            n += 1
        else:
            for k, v in s.items():
                setattr(cur, k, v)
            cur.fetched_at = now
    db.flush()
    return n


def _dict(r: FundSnapshot) -> dict:
    return {
        "source": r.source, "fund_id": r.fund_id, "period": r.period, "fund_name": r.fund_name,
        "managing_company": r.managing_company, "classification": r.classification,
        "specialization": r.specialization, "sub_specialization": r.sub_specialization,
        "fee_balance_pct": r.fee_balance_pct, "fee_deposit_pct": r.fee_deposit_pct,
        "yearly_3y_pct": r.yearly_3y_pct, "yearly_5y_pct": r.yearly_5y_pct, "total_assets": r.total_assets,
    }


def latest_own(db: Session, source: str, fund_id: str) -> FundSnapshot | None:
    return (
        db.query(FundSnapshot)
        .filter(FundSnapshot.source == source, FundSnapshot.fund_id == fund_id)
        .order_by(FundSnapshot.period.desc())
        .first()
    )


def compare_accounts(db: Session, accounts: list[dict]) -> list[dict]:
    """A comparison for every account that has a fund number."""
    out = []
    for a in accounts:
        key = fund_returns.account_key(a)
        if not key:
            continue
        own = latest_own(db, *key)
        if own is None:
            out.append(compare(a, None, []))
            continue
        peers = db.query(FundSnapshot).filter(FundSnapshot.source == own.source, FundSnapshot.period == own.period).all()
        out.append(compare(a, _dict(own), [_dict(p) for p in peers]))
    return out


def _fresh(own: FundSnapshot | None, now: datetime) -> bool:
    if own is None or own.fetched_at is None:
        return False
    fetched = own.fetched_at if own.fetched_at.tzinfo else own.fetched_at.replace(tzinfo=timezone.utc)
    return now - fetched < REFRESH_AFTER


def sync_keys(
    db: Session, keys: Iterable[tuple[str, str]], client: httpx.Client | None = None, force: bool = False
) -> dict:
    """Fetch the newest month of each (source, fund_id) and of its group. Commits."""
    report: dict = {"skipped": None, "funds": 0, "peers": 0, "errors": []}
    if not get_settings().fund_returns_enabled:
        report["skipped"] = "disabled"
        return report
    now = datetime.now(timezone.utc)
    todo = sorted({k for k in keys if force or not _fresh(latest_own(db, *k), now)})
    if not todo:
        report["skipped"] = "fresh"
        return report
    own_client = client is None
    client = client or fund_returns.make_client()
    try:
        for source, fid in todo:
            try:
                own, raw_period = fetch_latest(client, source, fid)
                if own is None:
                    report["errors"].append(f"{source}/{fid}: not found")
                    continue
                group = fetch_group(client, source, own, raw_period)
                store(db, [own] + [g for g in group if g["fund_id"] != fid])
                db.commit()
                report["funds"] += 1
                report["peers"] += len(group)
            except Exception as exc:  # noqa: BLE001 — one bad fund doesn't stop the rest
                db.rollback()
                logger.warning("fund fees: %s/%s failed — %s", source, fid, exc)
                report["errors"].append(f"{source}/{fid}: {str(exc)[:120]}")
    finally:
        if own_client:
            client.close()
    return report


def sync_due() -> dict:
    """Scheduler entry: every linked fund in every household, about monthly."""
    from app.db.base import SessionLocal
    from app.db.finance_models import SavingsAccount

    db = SessionLocal()
    try:
        rows = db.query(SavingsAccount.kind, SavingsAccount.fund_id).filter(SavingsAccount.fund_id.isnot(None)).all()
        keys = {fund_returns.account_key({"kind": k, "fund_id": f}) for k, f in rows} - {None}
        if not keys:
            return {"skipped": "no linked funds"}
        return sync_keys(db, keys)
    finally:
        db.close()


async def evaluate_fund_fees_due() -> None:
    import asyncio

    if not get_settings().fund_returns_enabled:
        return
    try:
        report = await asyncio.to_thread(sync_due)
        if report.get("funds") or report.get("errors"):
            logger.warning("fund fees: %s", report)
    except Exception:  # noqa: BLE001
        logger.exception("fund fees job failed")


# ─── CLI: check the data source from the user's own machine ──────────────────


def _cli(argv: list[str]) -> int:
    """python -m app.finance.fund_fees check <gemel|pension|insurance> <fund number>"""
    if len(argv) != 3 or argv[0] != "check" or argv[1] not in fund_returns.DEFAULT_RESOURCE_IDS:
        print(_cli.__doc__)
        return 2
    source, fid = argv[1], argv[2]
    with fund_returns.make_client() as client:
        own, raw_period = fetch_latest(client, source, fid)
        if own is None:
            print(f"fund {fid} not found in {source}")
            return 1
        print(f"{own['fund_id']}  {own['period']:%Y-%m}  {own['fund_name']}")
        print(f"  group: {' / '.join(str(x) for x in group_of(own))}")
        print(f"  fees: {own['fee_balance_pct']}% balance, {own['fee_deposit_pct']}% deposits")
        print(f"  yearly: 3y {own['yearly_3y_pct']}%, 5y {own['yearly_5y_pct']}%")
        group = fetch_group(client, source, own, raw_period)
        c = compare({"id": 0, "kind": None, "fund_id": fid}, own, group)
        print(f"  group size {c['group_size']}, median fees {c['median_fee_balance_pct']}% / "
              f"{c['median_fee_deposit_pct']}%, median after fees {c['median_after_fees_pct']}%, rank {c['rank']}")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_cli(sys.argv[1:]))
