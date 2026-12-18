"""
V48: the bank fee reform, against what the household pays.

    GET /api/finance/bank-fees   what was entered, the caps, what's worth checking
    PUT /api/finance/bank-fees   bank name, monthly account fee, debit card fee,
                                 rough actions a month

Own router so it doesn't grow app/api/finance.py. One row per household.
"""

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, today_local
from app.db.bank_fee_models import BankFeeCheck
from app.db.base import get_db
from app.finance import bank_fees

router = APIRouter(prefix="/api/finance/bank-fees", tags=["finance"])

FIELDS = ("bank_name", "account_fee_ils", "debit_fee_ils", "monthly_actions")


class BankFeesIn(BaseModel):
    bank_name: Optional[str] = Field(default=None, max_length=60)
    account_fee_ils: Optional[float] = Field(default=None, ge=0, le=1000)
    debit_fee_ils: Optional[float] = Field(default=None, ge=0, le=200)
    monthly_actions: Optional[int] = Field(default=None, ge=0, le=5000)


def load(db: Session, owner: str) -> dict | None:
    row = db.get(BankFeeCheck, owner)
    return {f: getattr(row, f) for f in FIELDS} if row else None


@router.get("")
def get_bank_fees(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    return bank_fees.check(load(db, owner), today_local())


@router.put("")
def put_bank_fees(body: BankFeesIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    row = db.get(BankFeeCheck, owner)
    if row is None:
        row = BankFeeCheck(owner_user_id=owner)
        db.add(row)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    db.commit()
    return bank_fees.check(load(db, owner), today_local())
