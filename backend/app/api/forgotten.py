"""
V40: "forgotten money" API — inactive accounts, accounts to merge, high fees,
and the yearly unclaimed-money check (הר הכסף).

Its own router (mounted under /api/finance/forgotten) so it doesn't grow
app/api/finance.py, which other in-flight branches also edit. It reuses that
module's household helpers, so access rules are exactly the finance page's:
the owner and any linked member see the whole household.
"""

from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, _member_or_404, load_household, today_local
from app.db.base import get_db
from app.db.forgotten_models import ForgottenMoneyCheck
from app.finance import forgotten_store

router = APIRouter(prefix="/api/finance/forgotten", tags=["finance"])


class CheckIn(BaseModel):
    checked_on: date
    sources: list[Literal["gov", "boi"]] = Field(default_factory=lambda: ["gov", "boi"], min_length=1)
    found_amount_ils: Optional[float] = Field(default=None, ge=0)
    note: Optional[str] = Field(default=None, max_length=500)


@router.get("")
def get_scan(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    today = today_local()
    return {**forgotten_store.scan_household(db, h, today), "today": today}


@router.put("/checks/{member_id}/{year}")
def put_check(
    member_id: int,
    year: int,
    body: CheckIn,
    db: Session = Depends(get_db),
    user_id: str = Depends(require_user),
) -> dict:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    today = today_local()
    if not (2000 <= year <= today.year) or body.checked_on.year != year or body.checked_on > today:
        raise HTTPException(status_code=422, detail="The check date must be in that year and not in the future.")
    row = (
        db.query(ForgottenMoneyCheck)
        .filter(ForgottenMoneyCheck.member_id == member_id, ForgottenMoneyCheck.year == year)
        .first()
    )
    if row is None:
        row = ForgottenMoneyCheck(member_id=member_id, year=year)
        db.add(row)
    row.checked_on = body.checked_on
    row.sources = sorted(set(body.sources))
    row.found_amount_ils = body.found_amount_ils
    row.note = (body.note or "").strip() or None
    db.commit()
    return {"member_id": member_id, "year": year, "checked_on": row.checked_on, "sources": row.sources}


@router.delete("/checks/{member_id}/{year}", status_code=204)
def delete_check(
    member_id: int, year: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> Response:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row = (
        db.query(ForgottenMoneyCheck)
        .filter(ForgottenMoneyCheck.member_id == member_id, ForgottenMoneyCheck.year == year)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Not found.")
    db.delete(row)
    db.commit()
    return Response(status_code=204)
