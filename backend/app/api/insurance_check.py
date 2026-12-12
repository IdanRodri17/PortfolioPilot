"""
Insurance overlap check API (V40).

    GET /api/finance/insurance-check                       overlaps + health-fund facts
    PUT /api/finance/insurance-check/members/{id}/plan     set a member's kupah / שב"ן

Same household rules as the rest of /api/finance: the caller's household only,
anything else is a 404. The owner can edit every member's plan; a linked
member can edit their own. Lives in its own router (not api/finance.py) so it
doesn't collide with other in-flight branches.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, _member_or_404, load_household, today_local
from app.db.base import get_db
from app.db.insurance_check_models import HouseholdHealthPlan
from app.finance import insurance_check
from app.schemas.insurance_check import HealthPlanIn

router = APIRouter(prefix="/api/finance/insurance-check", tags=["finance"])

_PLAN_FIELDS = ("kupah", "shaban_tier", "mortgage_life_via_bank", "mortgage_life_monthly_ils")


def _plans(db: Session, member_ids: list[int]) -> dict[int, dict]:
    if not member_ids:
        return {}
    rows = db.query(HouseholdHealthPlan).filter(HouseholdHealthPlan.member_id.in_(member_ids)).all()
    return {r.member_id: {f: getattr(r, f) for f in _PLAN_FIELDS} for r in rows}


def _default_plan() -> dict:
    return {"kupah": "unknown", "shaban_tier": "unknown", "mortgage_life_via_bank": False, "mortgage_life_monthly_ils": None}


@router.get("")
def get_insurance_check(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    plans = _plans(db, [m["id"] for m in h["members"]])
    result = insurance_check.check_household(h["members"], h["policies"], h["accounts"], plans, today_local())
    result["members"] = [
        {
            "id": m.id,
            "display_name": m.display_name,
            "can_edit": owner == user_id or m.linked_user_id == user_id,
            "plan": plans.get(m.id) or _default_plan(),
        }
        for m in h["members_orm"]
    ]
    result["options"] = insurance_check.plan_options()
    return result


@router.put("/members/{member_id}/plan")
def put_health_plan(
    member_id: int, body: HealthPlanIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    m = _member_or_404(db, owner, member_id)
    if owner != user_id and m.linked_user_id != user_id:
        raise HTTPException(status_code=403, detail="You can edit only your own plan.")
    row = db.query(HouseholdHealthPlan).filter(HouseholdHealthPlan.member_id == m.id).first()
    if row is None:
        row = HouseholdHealthPlan(member_id=m.id)
        db.add(row)
    data = body.model_dump()
    if not data["mortgage_life_via_bank"]:
        data["mortgage_life_monthly_ils"] = None
    for f in _PLAN_FIELDS:
        setattr(row, f, data[f])
    db.commit()
    return {"member_id": m.id, **{f: getattr(row, f) for f in _PLAN_FIELDS}}
