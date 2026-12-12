"""
V43: missing or short pension deposits.

    GET /api/finance/deposits   per account: the last 12 salary months
                                (employee / employer / total), the employee's
                                share of salary, and what's worth checking

The rows come from the clearing-house XML import (the deposit list since the
start of the year). Its own router so it doesn't grow app/api/finance.py.
Access rules are the finance page's: the owner and any linked member see the
whole household.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, load_household, today_local
from app.db.base import get_db
from app.finance import deposit_store

router = APIRouter(prefix="/api/finance/deposits", tags=["finance"])


@router.get("")
def get_deposits(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    return deposit_store.household_check(db, h, today_local())
