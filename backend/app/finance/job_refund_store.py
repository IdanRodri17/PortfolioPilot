"""DB glue for V45 (refunds after a job change or with two employers):
loads plain dicts for a household and runs app.finance.job_refunds. Shared by
the API and the reminder job."""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.db.job_refund_models import JobRefundYear
from app.finance import job_refunds

FIELDS = ("year", "main_monthly_ils", "total_monthly_ils", "bl_status", "docs")


def _dump(r: JobRefundYear) -> dict:
    return {f: getattr(r, f) for f in FIELDS}


def load(db: Session, member_ids: list[int]) -> dict[int, dict[int, dict]]:
    out: dict[int, dict[int, dict]] = {mid: {} for mid in member_ids}
    if member_ids:
        for r in db.query(JobRefundYear).filter(JobRefundYear.member_id.in_(member_ids)).all():
            out[r.member_id][r.year] = _dump(r)
    return out


def household_view(db: Session, h: dict, today: date) -> dict:
    """h = app.api.finance.load_household(...)."""
    members = h["members"]
    jrs = load(db, [m["id"] for m in members])
    views = []
    for m in members:
        tys = {t["year"]: t for t in h["tax_years"] if t["member_id"] == m["id"]}
        views.append(job_refunds.member_view(m, tys, jrs[m["id"]], today))
    return {
        "members": views,
        "limits": {str(y): list(v) for y, v in job_refunds.BL_LIMITS.items()},
        "sources": job_refunds.SOURCES,
        "checked_on": today,
    }


def job_refund_reminders(db: Session, h: dict, today: date) -> list[dict]:
    out = []
    for v in household_view(db, h, today)["members"]:
        out += job_refunds.reminders(v, today)
    return out


def save(db: Session, member_id: int, year: int, data: dict) -> dict:
    row = db.query(JobRefundYear).filter(JobRefundYear.member_id == member_id, JobRefundYear.year == year).first()
    if row is None:
        row = JobRefundYear(member_id=member_id, year=year)
        db.add(row)
    for k, v in data.items():
        setattr(row, k, v)
    db.commit()
    return _dump(row)
