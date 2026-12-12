"""
V44: management fees beside returns, against similar funds.

    GET  /api/finance/fees           per linked account: own fees vs the group's
                                     median, return after fees, rank
    POST /api/finance/fees/refresh   fetch the newest month now (public data)

Its own router so it doesn't grow app/api/finance.py. Access rules are the
finance page's: the owner and any linked member see the whole household.
"""

import asyncio

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, load_household
from app.db.base import get_db
from app.finance import fund_fees, fund_returns

router = APIRouter(prefix="/api/finance/fees", tags=["finance"])


def _view(db: Session, owner: str) -> dict:
    h = load_household(db, owner)
    return {
        "accounts": fund_fees.compare_accounts(db, h["accounts"]),
        "disclaimer_he": fund_fees.DISCLAIMER_HE,
    }


@router.get("")
def get_fees(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    return _view(db, _ctx(db, user_id))


@router.post("/refresh")
async def refresh_fees(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    keys = {fund_returns.account_key(a) for a in h["accounts"]} - {None}
    report = await asyncio.to_thread(fund_fees.sync_keys, db, keys) if keys else {"skipped": "no linked funds"}
    return {"report": report, **_view(db, owner)}
