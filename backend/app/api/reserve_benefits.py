"""
V47: reserve-duty benefits outside the IDF grants.

    GET /api/finance/reserve-benefits              per member: arnona,
        eligibility-loan top-up, discounted-housing priority, spouse days
    PUT /api/finance/reserve-benefits/{member_id}  owns a home, registered for
        arnona, arnona request status

The reserve days come from the V40 reserve centre. Own router so it doesn't
grow app/api/finance.py.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, _member_or_404, load_household, today_local
from app.db.base import get_db
from app.db.reserve_benefit_models import ReserveBenefitProfile
from app.finance import reserve_benefits as rb
from app.finance import tax_store

router = APIRouter(prefix="/api/finance/reserve-benefits", tags=["finance"])

FIELDS = ("owns_home", "arnona_holder", "arnona_status")


class ReserveBenefitIn(BaseModel):
    owns_home: Optional[bool] = None
    arnona_holder: Optional[bool] = None
    arnona_status: Literal["not_started", "requested", "approved", "declined"] = "not_started"


def household_view(db: Session, h: dict, today) -> dict:
    members = h["members"]
    ids = [m["id"] for m in members]
    inputs = tax_store.load_inputs(db, ids)
    extras = {
        r.member_id: {f: getattr(r, f) for f in FIELDS}
        for r in db.query(ReserveBenefitProfile).filter(ReserveBenefitProfile.member_id.in_(ids)).all()
    } if ids else {}
    out = []
    for m in members:
        inp = inputs[m["id"]]
        extra = extras.get(m["id"])
        out.append({
            "member_id": m["id"],
            "display_name": m["display_name"],
            "has_reserve_days": bool(inp["reserve_years"]),
            "extra": extra or {"owns_home": None, "arnona_holder": None, "arnona_status": "not_started"},
            "benefits": rb.evaluate(inp["reserve_years"], inp["profile"], extra, today),
        })
    return {"members": out, "checked_on": rb.CHECKED_ON}


def reserve_benefit_reminders(db: Session, h: dict, today) -> list[dict]:
    out = []
    for x in household_view(db, h, today)["members"]:
        out += rb.reminders({"id": x["member_id"]}, x["benefits"], x["extra"], today)
    return out


@router.get("")
def get_reserve_benefits(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    return household_view(db, load_household(db, owner), today_local())


@router.put("/{member_id}")
def put_reserve_benefits(
    member_id: int, body: ReserveBenefitIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row = db.get(ReserveBenefitProfile, member_id)
    if row is None:
        row = ReserveBenefitProfile(member_id=member_id)
        db.add(row)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    db.commit()
    return {f: getattr(row, f) for f in FIELDS}
