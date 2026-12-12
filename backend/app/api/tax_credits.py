"""
Credit points engine, December tax checklist and reserve duty centre (V40).

    GET /api/finance/tax                               everything for the /finance tax section
    PUT /api/finance/tax/members/{id}/profile          degree, discharge, children, self-employed
    PUT /api/finance/tax/members/{id}/years/{year}     donations, deposits, claim statuses
    PUT /api/finance/tax/members/{id}/reserve/{year}   reserve days + grant details
    DELETE /api/finance/tax/members/{id}/reserve/{year}

Same household rules as /api/finance: the caller's household only, anything
else is a 404. Saving combat reserve days also updates the V32 tax-year field
so the existing refund reminder sees the same days.
"""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, _member_or_404, load_household, today_local
from app.db.base import get_db
from app.db.finance_models import TaxYear
from app.db.tax_models import ReserveServiceYear, TaxCreditYear, TaxProfile
from app.finance import tax_store
from app.schemas.tax_credits import ReserveYearIn, TaxCreditYearIn, TaxProfileIn

router = APIRouter(prefix="/api/finance/tax", tags=["finance-tax"])


def _year_ok(year: int, back: int = 7) -> None:
    y = today_local().year
    if not y - back <= year <= y + 1:
        raise HTTPException(status_code=422, detail="Year out of range.")


@router.get("")
def get_tax(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    return tax_store.household_tax(db, h, today_local())


@router.put("/members/{member_id}/profile")
def put_profile(
    member_id: int, body: TaxProfileIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row = db.get(TaxProfile, member_id)
    if row is None:
        row = TaxProfile(member_id=member_id, children=[])
        db.add(row)
    data = body.model_dump()
    data["children"] = [
        {"name": c["name"], "birth_date": c["birth_date"].isoformat()} for c in data["children"]
    ]
    for k, v in data.items():
        setattr(row, k, v)
    db.commit()
    return tax_store._dump(row, tax_store.PROFILE_FIELDS)


@router.put("/members/{member_id}/years/{year}")
def put_credit_year(
    member_id: int, year: int, body: TaxCreditYearIn,
    db: Session = Depends(get_db), user_id: str = Depends(require_user),
) -> dict:
    _year_ok(year)
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row = db.query(TaxCreditYear).filter(TaxCreditYear.member_id == member_id, TaxCreditYear.year == year).first()
    if row is None:
        row = TaxCreditYear(member_id=member_id, year=year, claims={})
        db.add(row)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    db.commit()
    return tax_store._dump(row, tax_store.CREDIT_YEAR_FIELDS)


@router.put("/members/{member_id}/reserve/{year}")
def put_reserve_year(
    member_id: int, year: int, body: ReserveYearIn,
    db: Session = Depends(get_db), user_id: str = Depends(require_user),
) -> dict:
    _year_ok(year, back=8)
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row = (
        db.query(ReserveServiceYear)
        .filter(ReserveServiceYear.member_id == member_id, ReserveServiceYear.year == year)
        .first()
    )
    if row is None:
        row = ReserveServiceYear(member_id=member_id, year=year)
        db.add(row)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    # Keep the V32 tax-year field (refund reminders) in step with the centre.
    ty = db.query(TaxYear).filter(TaxYear.member_id == member_id, TaxYear.year == year).first()
    combat_days = body.days_total if body.combat else 0
    if ty is None and combat_days:
        ty = TaxYear(member_id=member_id, year=year, refund_status="not_started")
        db.add(ty)
    if ty is not None:
        ty.reserve_combat_days = combat_days or None
    db.commit()
    return tax_store._dump(row, tax_store.RESERVE_FIELDS)


@router.delete("/members/{member_id}/reserve/{year}", status_code=204)
def delete_reserve_year(
    member_id: int, year: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> Response:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row = (
        db.query(ReserveServiceYear)
        .filter(ReserveServiceYear.member_id == member_id, ReserveServiceYear.year == year)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Not found.")
    db.delete(row)
    db.commit()
    return Response(status_code=204)
