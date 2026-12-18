"""
V46: money sitting idle in the current account vs a money-market fund.

    GET /api/finance/cash   what the household entered, the buffer it keeps,
                            the money above it, and a rough yearly figure in a
                            money-market fund after tax
    PUT /api/finance/cash   balance, monthly outgoings, buffer months, the
                            account's own interest

Its own router so it doesn't grow app/api/finance.py. The owner and any
linked member share one household row. Information only.
"""

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, today_local
from app.db.base import get_db
from app.db.cash_models import CashCheck
from app.finance import idle_cash

router = APIRouter(prefix="/api/finance/cash", tags=["finance"])

FIELDS = ("balance_ils", "monthly_spend_ils", "buffer_months", "account_rate_pct", "as_of")


class CashIn(BaseModel):
    balance_ils: Optional[float] = Field(default=None, ge=0, le=100_000_000)
    monthly_spend_ils: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    buffer_months: Optional[float] = Field(default=None, ge=0, le=24)
    account_rate_pct: Optional[float] = Field(default=None, ge=0, le=20)


def load(db: Session, owner: str) -> dict | None:
    row = db.get(CashCheck, owner)
    return {f: getattr(row, f) for f in FIELDS} if row else None


@router.get("")
def get_cash(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    return idle_cash.check(load(db, owner), today_local())


@router.put("")
def put_cash(body: CashIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    row = db.get(CashCheck, owner)
    if row is None:
        row = CashCheck(owner_user_id=owner)
        db.add(row)
    data = body.model_dump()
    if data["balance_ils"] != row.balance_ils or row.as_of is None:
        row.as_of = today_local()
    for k, v in data.items():
        setattr(row, k, v)
    db.commit()
    return idle_cash.check(load(db, owner), today_local())
