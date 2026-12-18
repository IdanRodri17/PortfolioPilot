"""
V45: refunds after a job change or with two employers.

    GET /api/finance/job-refunds                     per member: past years
        with an income-tax refund worth checking (form 135 documents and when
        the year closes) and/or a National Insurance refund worth checking;
        and this year's National Insurance coordination
    PUT /api/finance/job-refunds/{member_id}/{year}  monthly salary (main
        employer / all employers), National Insurance refund status, form 135
        documents in hand

Its own router so it doesn't grow app/api/finance.py. Access rules are the
finance page's: the owner and any linked member see the whole household.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, _member_or_404, load_household, today_local
from app.db.base import get_db
from app.finance import job_refund_store, job_refunds

router = APIRouter(prefix="/api/finance/job-refunds", tags=["finance"])

DocKey = Literal["f106", "bank", "pension_life", "bl_benefits", "idf_reserve"]


class JobRefundIn(BaseModel):
    main_monthly_ils: Optional[float] = Field(default=None, ge=0, le=1_000_000)
    total_monthly_ils: Optional[float] = Field(default=None, ge=0, le=2_000_000)
    bl_status: Literal["not_started", "filed", "received", "not_needed"] = "not_started"
    docs: list[DocKey] = Field(default_factory=list, max_length=len(job_refunds.DOC_KEYS))


@router.get("")
def get_job_refunds(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    return job_refund_store.household_view(db, load_household(db, owner), today_local())


@router.put("/{member_id}/{year}")
def put_job_refund(
    member_id: int, year: int, body: JobRefundIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    y = today_local().year
    if not y - job_refunds.BL_YEARS_BACK <= year <= y:
        raise HTTPException(status_code=422, detail="Year out of range.")
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    data = body.model_dump()
    data["docs"] = sorted(set(data["docs"]))
    return job_refund_store.save(db, member_id, year, data)
