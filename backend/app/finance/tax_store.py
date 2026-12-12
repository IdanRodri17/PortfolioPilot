"""
DB glue for the credit points engine, December checklist and reserve centre
(V40). Loads plain dicts for a household and runs the pure modules; shared by
the API and the reminder job.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.finance import credit_points, reserve_centre, tax_rules

PROFILE_FIELDS = (
    "sex", "self_employed", "degree_completion_year", "degree_study_years", "degree_deferred",
    "discharge_date", "service_months", "children",
)
CREDIT_YEAR_FIELDS = (
    "year", "donations_ils", "taxable_income_ils", "business_income_ils", "pension_self_deposits_ils",
    "hishtalmut_self_deposits_ils", "gemel_invest_deposits_ils", "claims",
)
RESERVE_FIELDS = (
    "year", "days_total", "days_order8", "days_jul_aug", "combat", "unit_tier", "command_role",
    "active_certificate", "student", "tuition_ils", "spouse_not_working",
)


def _dump(row, fields) -> dict:
    return {f: getattr(row, f) for f in fields}


def load_inputs(db: Session, member_ids: list[int]) -> dict[int, dict]:
    out: dict[int, dict] = {mid: {"profile": None, "credit_years": {}, "reserve_years": {}} for mid in member_ids}
    if not member_ids:
        return out
    for p in db.query(TaxProfile).filter(TaxProfile.member_id.in_(member_ids)).all():
        out[p.member_id]["profile"] = _dump(p, PROFILE_FIELDS)
    for c in db.query(TaxCreditYear).filter(TaxCreditYear.member_id.in_(member_ids)).all():
        out[c.member_id]["credit_years"][c.year] = _dump(c, CREDIT_YEAR_FIELDS)
    for r in db.query(ReserveServiceYear).filter(ReserveServiceYear.member_id.in_(member_ids)).all():
        out[r.member_id]["reserve_years"][r.year] = _dump(r, RESERVE_FIELDS)
    return out


def household_tax(db: Session, h: dict, today: date) -> dict:
    """h = app.api.finance.load_household(...)."""
    members = h["members"]
    inputs = load_inputs(db, [m["id"] for m in members])
    out = []
    for m in members:
        inp = inputs[m["id"]]
        tys = {t["year"]: t for t in h["tax_years"] if t["member_id"] == m["id"]}
        credits = credit_points.member_credits(
            m, inp["profile"], inp["credit_years"], inp["reserve_years"], tys, today
        )
        december = credit_points.december_checklist(
            today, inp["profile"], inp["credit_years"].get(today.year)
        )
        reserve = [
            reserve_centre.evaluate(y, ry, inp["profile"], today)
            for y, ry in sorted(inp["reserve_years"].items(), reverse=True)
        ]
        out.append({
            "member_id": m["id"],
            "display_name": m["display_name"],
            "profile": inp["profile"],
            "credit_years": sorted(inp["credit_years"].values(), key=lambda c: c["year"]),
            "reserve_years": sorted(inp["reserve_years"].values(), key=lambda r: -r["year"]),
            "credits": credits,
            "december": december,
            "reserve": reserve,
        })
    return {
        "today": today,
        "members": out,
        "household_refund_missing_ils": sum(x["credits"]["refund_missing_ils"] for x in out),
        "rules": {
            "checked_on": tax_rules.RULES_CHECKED,
            "point_value_ils": tax_rules.POINT_VALUE_ILS,
            "sources": tax_rules.SOURCES,
            "reserve_rules_years": sorted(tax_rules.RESERVE_GRANTS),
        },
        "disclaimer_he": (
            "הכול כאן הערכה לפי מה שמילאת והכללים שבדקנו ב-"
            f"{tax_rules.RULES_CHECKED:%d/%m/%Y}, לא ייעוץ מס. נקודות זיכוי עוזרות רק אם שולם מספיק מס באותה שנה. "
            "את הזכאות הסופית קובעים רשות המסים וצה\"ל, ואת הבקשות מגישים בעצמכם."
        ),
    }


def tax_reminders(db: Session, h: dict, today: date) -> list[dict]:
    data = household_tax(db, h, today)
    out: list[dict] = []
    for x in data["members"]:
        m = {"id": x["member_id"], "display_name": x["display_name"]}
        has_current = bool(
            (x["profile"] or {}).get("self_employed")
            or any(c["year"] == today.year for c in x["credit_years"])
        )
        out += credit_points.credit_reminders(m, x["credits"], x["december"], has_current, today)
        out += reserve_centre.reserve_reminders(m, x["reserve"], today)
    return out
