"""
Child savings API ("חיסכון לכל ילד").

    GET    /api/finance/children        children + forecasts + alerts + rules
                                        (+ fund comparison for a linked fund)
    GET    /api/finance/children/funds/search?q=   find a child-savings fund number
    POST   /api/finance/children/funds/refresh     pull the child funds' returns now
    POST   /api/finance/children        add a child
    PUT    /api/finance/children/{id}   edit
    DELETE /api/finance/children/{id}   remove

Works on the caller's household (owner resolved like the finance API, so a
linked spouse sees the same children). Another household's row is a 404.
Kept in its own router so it doesn't collide with other branches editing
app/api/finance.py.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import household_owner, today_local
from app.db.base import get_db
from app.db.child_models import ChildSaving
from app.finance import child_fund_compare, child_savings
from app.schemas.children import ChildIn

router = APIRouter(prefix="/api/finance/children", tags=["finance"])

FIELDS = (
    "id", "name", "birth_date", "gender", "held_at", "provider", "risk_track",
    "parent_topup", "balance_ils", "balance_date", "expected_return_pct",
    "fund_id", "compare_every_months",
)


def _row_dict(c: ChildSaving) -> dict:
    return {f: getattr(c, f) for f in FIELDS}


def _view(db: Session, rows: list[ChildSaving], today) -> list[dict]:
    children = [_row_dict(c) for c in rows]
    linked = [c["fund_id"] for c in children if c["fund_id"] and c["held_at"] != "bank"]
    compared = child_fund_compare.compare_for(db, sorted(set(linked)))
    out = []
    for c in children:
        v = child_savings.child_view(c, today)
        v["fund_compare"] = child_fund_compare.child_compare_view(c, compared.get(c["fund_id"]), today)
        out.append(v)
    return out


def _child_or_404(db: Session, owner: str, child_id: int) -> ChildSaving:
    c = db.get(ChildSaving, child_id)
    if c is None or c.owner_user_id != owner:
        raise HTTPException(status_code=404, detail="Child not found.")
    return c


@router.get("")
def list_children(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = household_owner(db, user_id)
    today = today_local()
    rows = (
        db.query(ChildSaving)
        .filter(ChildSaving.owner_user_id == owner)
        .order_by(ChildSaving.birth_date, ChildSaving.id)
        .all()
    )
    return {
        "today": today,
        "children": _view(db, rows, today),
        "rules": child_savings.rules_view(),
    }


@router.post("", status_code=201)
def add_child(body: ChildIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = household_owner(db, user_id)
    c = ChildSaving(owner_user_id=owner, **body.model_dump())
    db.add(c)
    db.commit()
    db.refresh(c)
    return _view(db, [c], today_local())[0]


@router.put("/{child_id}")
def edit_child(
    child_id: int, body: ChildIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = household_owner(db, user_id)
    c = _child_or_404(db, owner, child_id)
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    db.commit()
    db.refresh(c)
    return _view(db, [c], today_local())[0]


@router.delete("/{child_id}", status_code=204)
def delete_child(child_id: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> Response:
    owner = household_owner(db, user_id)
    db.delete(_child_or_404(db, owner, child_id))
    db.commit()
    return Response(status_code=204)


@router.get("/funds/search")
def search_funds(
    q: str = Query(min_length=2, max_length=60), user_id: str = Depends(require_user)
) -> dict:
    """Child-savings funds whose name matches `q` (a company or track name)."""
    try:
        with child_fund_compare.fund_returns.make_client() as client:
            return {"funds": child_fund_compare.search_child_funds(client, q)}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Fund search failed: {str(exc)[:120]}") from exc


@router.post("/funds/refresh")
def refresh_funds(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    """Pull every child-savings fund's monthly returns now (public data)."""
    owner = household_owner(db, user_id)
    linked = sorted({
        c.fund_id for c in db.query(ChildSaving).filter(
            ChildSaving.owner_user_id == owner, ChildSaving.fund_id.isnot(None)
        )
    })
    report = child_fund_compare.sync_child_peers(db, linked, force=True)
    if report.get("error"):
        raise HTTPException(status_code=502, detail=f"Fund data fetch failed: {report['error']}")
    return report
