"""
Household finance API (V32): pensions, funds, insurance, tax-year facts.

All endpoints take the caller from the verified token (require_user) and work
on the caller's HOUSEHOLD: the household they own, or the one they joined with
an invite code. Every row is checked to belong to that household; anything
else is a 404 (never reveal that another household's row exists).

    GET    /api/finance/household                 everything for the dashboard
    POST   /api/finance/members                   add a profile (e.g. spouse)
    PATCH  /api/finance/members/{id}              rename
    DELETE /api/finance/members/{id}              remove a profile + its data
    POST   /api/finance/members/{id}/invite       one-time code to link a login
    POST   /api/finance/join                      link my login to a profile
    POST   /api/finance/leave                     unlink my login
    POST   /api/finance/import/preview            parse an uploaded file (no save)
    POST   /api/finance/import/commit             save the rows the user checked
    POST/PATCH/DELETE /api/finance/accounts[/id]  manual savings accounts
    POST/PATCH/DELETE /api/finance/policies[/id]  manual insurance policies
    PUT    /api/finance/members/{id}/tax/{year}   tax-year facts
    GET    /api/finance/template/{kind}           CSV template (savings|insurance)
    POST   /api/finance/reminders/send-now        send due reminders now
    PUT    /api/finance/accounts/{id}/fund        link an account to its fund number
    POST   /api/finance/returns/refresh           pull official monthly returns now
    GET    /api/finance/funds/search              find a fund number by name
    GET    /api/finance/networth                  portfolio + savings in shekels (V36)
    GET/POST/PUT/DELETE /api/finance/goals[/id]   savings goals + progress (V39)

Uploads arrive as base64 JSON, not multipart, so no python-multipart
dependency. The file is parsed in memory and never written to disk.
"""

import base64
import binascii
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.db.base import get_db
from app.db.finance_models import (
    HouseholdMember,
    InsurancePolicy,
    SavingsAccount,
    SavingsBalancePoint,
    TaxYear,
    SavingsGoal,
)
from app.db.models import User
from app.finance import deposit_store, fund_returns, goals_store, logic, networth_store
from app.finance.parsers import ImportFormatError, mask_ref, parse_upload, template_csv
from app.schemas.finance import (
    AccountIn,
    ImportCommitRequest,
    FundIdIn,
    ImportPreviewRequest,
    JoinRequest,
    MemberIn,
    MemberPatch,
    PolicyIn,
    TaxYearIn,
    GoalIn,
)

router = APIRouter(prefix="/api/finance", tags=["finance"])

_TZ = ZoneInfo("Asia/Jerusalem")
INVITE_TTL = timedelta(hours=48)


def _aware(dt):
    """Stored timestamps are UTC; SQLite (tests) hands them back naive."""
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def today_local():
    return datetime.now(_TZ).date()


# ─── household resolution ────────────────────────────────────────────────────


def household_owner(db: Session, user_id: str) -> str:
    """The owner of the household this user belongs to (themselves by default)."""
    linked = (
        db.query(HouseholdMember)
        .filter(HouseholdMember.linked_user_id == user_id, HouseholdMember.owner_user_id != user_id)
        .first()
    )
    return linked.owner_user_id if linked else user_id


def ensure_self_member(db: Session, owner: str) -> None:
    exists = (
        db.query(HouseholdMember)
        .filter(HouseholdMember.owner_user_id == owner, HouseholdMember.relation == "self")
        .first()
    )
    if exists:
        return
    user = db.get(User, owner)
    db.add(
        HouseholdMember(
            owner_user_id=owner,
            display_name=(user.name if user and user.name else "אני"),
            relation="self",
            linked_user_id=owner,
            reminder_state={},
        )
    )
    db.commit()


def _members(db: Session, owner: str) -> list[HouseholdMember]:
    return (
        db.query(HouseholdMember)
        .filter(HouseholdMember.owner_user_id == owner)
        .order_by(HouseholdMember.id)
        .all()
    )


def _member_or_404(db: Session, owner: str, member_id: int) -> HouseholdMember:
    m = db.get(HouseholdMember, member_id)
    if m is None or m.owner_user_id != owner:
        raise HTTPException(status_code=404, detail="Member not found.")
    return m


def _row_or_404(db: Session, model, row_id: int, owner: str):
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found.")
    _member_or_404(db, owner, row.member_id)
    return row


def _ctx(db: Session, user_id: str) -> str:
    owner = household_owner(db, user_id)
    ensure_self_member(db, owner)
    return owner


# ─── serialization ───────────────────────────────────────────────────────────

_ACCOUNT_FIELDS = (
    "id", "member_id", "kind", "provider", "account_ref", "plan_name", "track_name",
    "fund_id", "is_active", "balance_ils", "severance_ils", "balance_date", "monthly_deposit_ils",
    "last_deposit_date", "fee_deposit_pct", "fee_balance_pct", "opened_date", "employer", "source",
)
_POLICY_FIELDS = (
    "id", "member_id", "main_branch", "sub_branch", "product_type", "provider", "policy_ref",
    "plan_class", "start_date", "end_date", "premium_ils", "premium_period", "source",
)
_TAX_FIELDS = (
    "member_id", "year", "employers_count", "changed_job", "months_without_work",
    "reserve_combat_days", "coordination_done", "forms_106_received", "refund_status", "notes",
)


def _dump(row, fields) -> dict:
    return {f: getattr(row, f) for f in fields}


def _member_dict(m: HouseholdMember, me: str) -> dict:
    return {
        "id": m.id,
        "display_name": m.display_name,
        "relation": m.relation,
        "linked": m.linked_user_id is not None,
        "is_me": m.linked_user_id == me,
        "has_pending_invite": bool(
            m.invite_code and m.invite_expires_at and _aware(m.invite_expires_at) > datetime.now(timezone.utc)
        ),
    }


def load_household(db: Session, owner: str) -> dict:
    """Plain-dict snapshot of a household (shared by the API and the scheduler)."""
    members = _members(db, owner)
    ids = [m.id for m in members]
    accounts = db.query(SavingsAccount).filter(SavingsAccount.member_id.in_(ids)).all() if ids else []
    policies = db.query(InsurancePolicy).filter(InsurancePolicy.member_id.in_(ids)).all() if ids else []
    taxes = db.query(TaxYear).filter(TaxYear.member_id.in_(ids)).all() if ids else []
    acc_dicts = [_dump(a, _ACCOUNT_FIELDS) for a in accounts]
    if accounts:
        points = (
            db.query(SavingsBalancePoint)
            .filter(SavingsBalancePoint.account_id.in_([a.id for a in accounts]))
            .order_by(SavingsBalancePoint.account_id, SavingsBalancePoint.as_of.desc())
            .all()
        )
        by_acc: dict[int, list] = {}
        for p in points:
            by_acc.setdefault(p.account_id, []).append(p)
        for d in acc_dicts:
            pts = by_acc.get(d["id"], [])
            d["prev_balance_ils"] = pts[1].balance_ils if len(pts) > 1 else None
            d["prev_balance_date"] = pts[1].as_of if len(pts) > 1 else None
    # V34: estimate since the last import, from stored official monthly returns.
    fund_returns.attach_estimates(db, acc_dicts, today_local())
    return {
        "members_orm": members,
        "members": [{"id": m.id, "display_name": m.display_name} for m in members],
        "accounts": acc_dicts,
        "policies": [_dump(p, _POLICY_FIELDS) for p in policies],
        "tax_years": [_dump(t, _TAX_FIELDS) for t in taxes],
    }


# ─── dashboard ───────────────────────────────────────────────────────────────


@router.get("/household")
def get_household(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    today = today_local()
    return {
        "is_owner": owner == user_id,
        "members": [_member_dict(m, user_id) for m in h["members_orm"]],
        "accounts": h["accounts"],
        "policies": h["policies"],
        "tax_years": h["tax_years"],
        "summary": logic.summarize(h["members"], h["accounts"], h["policies"]),
        "flags": logic.compute_flags(h["accounts"], h["policies"], today),
        "reminders": logic.compute_reminders(h["members"], h["accounts"], h["policies"], h["tax_years"], today),
        "today": today,
    }


# ─── net worth (V36) ─────────────────────────────────────────────────────────


def live_usd_ils() -> float | None:
    """The live USD/ILS rate, or None when only the hardcoded fallback is left."""
    from app.tools.stock_data import fx_rate_is_live, usd_ils_rate

    try:
        rate = usd_ils_rate()
        return rate if fx_rate_is_live() else None
    except Exception:  # noqa: BLE001
        return None


@router.get("/networth")
def get_networth(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    """All of the household's money: each linked login's portfolio (from its
    latest snapshot) plus the savings accounts, liquid vs locked, and the change
    over about a month. Also stores today's point for that change."""
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    today = today_local()
    out = networth_store.household_networth(db, owner, h, live_usd_ils(), today)
    out["history"] = networth_store.history(db, owner)
    out["goals"] = goals_store.goals_with_progress(db, owner, h, out["networth"], today)
    return out


# ─── savings goals (V39) ─────────────────────────────────────────────────────


def _goal_or_404(db: Session, owner: str, goal_id: int) -> SavingsGoal:
    g = db.get(SavingsGoal, goal_id)
    if g is None or g.owner_user_id != owner:
        raise HTTPException(status_code=404, detail="Goal not found.")
    return g


@router.get("/goals")
def list_goals(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> list[dict]:
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    today = today_local()
    nw = networth_store.household_networth(db, owner, h, live_usd_ils(), today, record=False)
    return goals_store.goals_with_progress(db, owner, h, nw["networth"], today)


@router.post("/goals", status_code=201)
def add_goal(body: GoalIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    g = SavingsGoal(owner_user_id=owner, **body.model_dump())
    db.add(g)
    db.commit()
    return {"id": g.id}


@router.put("/goals/{goal_id}")
def edit_goal(
    goal_id: int, body: GoalIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    g = _goal_or_404(db, owner, goal_id)
    for k, v in body.model_dump().items():
        setattr(g, k, v)
    db.commit()
    return {"id": g.id}


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> Response:
    owner = _ctx(db, user_id)
    db.delete(_goal_or_404(db, owner, goal_id))
    db.commit()
    return Response(status_code=204)


# ─── members & linking ───────────────────────────────────────────────────────


def _require_owner(owner: str, user_id: str) -> None:
    if owner != user_id:
        raise HTTPException(status_code=403, detail="Only the household owner can do this.")


@router.post("/members", status_code=201)
def add_member(body: MemberIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    _require_owner(owner, user_id)
    if len(_members(db, owner)) >= 6:
        raise HTTPException(status_code=409, detail="A household can have up to 6 members.")
    m = HouseholdMember(
        owner_user_id=owner, display_name=body.display_name.strip(), relation=body.relation, reminder_state={}
    )
    db.add(m)
    db.commit()
    return _member_dict(m, user_id)


@router.patch("/members/{member_id}")
def rename_member(
    member_id: int, body: MemberPatch, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    m = _member_or_404(db, owner, member_id)
    if owner != user_id and m.linked_user_id != user_id:
        raise HTTPException(status_code=403, detail="You can rename only yourself.")
    m.display_name = body.display_name.strip()
    db.commit()
    return _member_dict(m, user_id)


@router.delete("/members/{member_id}", status_code=204)
def delete_member(member_id: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> Response:
    owner = _ctx(db, user_id)
    _require_owner(owner, user_id)
    m = _member_or_404(db, owner, member_id)
    if m.relation == "self":
        raise HTTPException(status_code=409, detail="You can't remove yourself.")
    for model in (SavingsAccount, InsurancePolicy, TaxYear):
        db.query(model).filter(model.member_id == m.id).delete(synchronize_session=False)
    db.delete(m)
    db.commit()
    return Response(status_code=204)


@router.post("/members/{member_id}/invite")
def invite_member(member_id: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    _require_owner(owner, user_id)
    m = _member_or_404(db, owner, member_id)
    if m.relation == "self":
        raise HTTPException(status_code=409, detail="This profile is already you.")
    if m.linked_user_id:
        raise HTTPException(status_code=409, detail="This profile is already linked to a login.")
    m.invite_code = secrets.token_hex(4).upper()
    m.invite_expires_at = datetime.now(timezone.utc) + INVITE_TTL
    db.commit()
    return {"code": m.invite_code, "expires_at": m.invite_expires_at}


@router.post("/join")
def join_household(body: JoinRequest, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    code = body.code.strip().upper()
    m = db.query(HouseholdMember).filter(HouseholdMember.invite_code == code).first()
    if m is None or not m.invite_expires_at or _aware(m.invite_expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=404, detail="The code is wrong or expired.")
    if m.owner_user_id == user_id:
        raise HTTPException(status_code=409, detail="That's your own household.")
    if household_owner(db, user_id) != user_id:
        raise HTTPException(status_code=409, detail="You already belong to a household. Leave it first.")
    own_ids = [x.id for x in _members(db, user_id)]
    if own_ids and (
        db.query(SavingsAccount).filter(SavingsAccount.member_id.in_(own_ids)).first()
        or db.query(InsurancePolicy).filter(InsurancePolicy.member_id.in_(own_ids)).first()
    ):
        raise HTTPException(
            status_code=409,
            detail="You already have finance data of your own. Delete it or import it into the shared profile first.",
        )
    for x in _members(db, user_id):  # an empty auto-created self profile
        db.query(TaxYear).filter(TaxYear.member_id == x.id).delete(synchronize_session=False)
        db.delete(x)
    m.linked_user_id = user_id
    m.invite_code = None
    m.invite_expires_at = None
    db.commit()
    return {"joined": True, "member_id": m.id}


@router.post("/leave")
def leave_household(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = household_owner(db, user_id)
    if owner == user_id:
        raise HTTPException(status_code=409, detail="You own this household.")
    m = (
        db.query(HouseholdMember)
        .filter(HouseholdMember.owner_user_id == owner, HouseholdMember.linked_user_id == user_id)
        .first()
    )
    m.linked_user_id = None
    db.commit()
    return {"left": True}


# ─── import ──────────────────────────────────────────────────────────────────


@router.post("/import/preview")
def import_preview(
    body: ImportPreviewRequest, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, body.member_id)
    try:
        data = base64.b64decode(body.content_b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=422, detail="The file content is not valid base64.")
    try:
        parsed = parse_upload(body.filename, data, body.kind_hint)
    except ImportFormatError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not parsed["rows"]:
        raise HTTPException(status_code=422, detail="לא נמצאו שורות נתונים בקובץ.")
    return parsed


def _upsert_account(db: Session, member_id: int, a: AccountIn, source: str) -> tuple[SavingsAccount, bool]:
    ref = mask_ref(a.account_ref, a.provider, a.kind, a.plan_name, a.track_name)
    row = (
        db.query(SavingsAccount)
        .filter(
            SavingsAccount.member_id == member_id,
            SavingsAccount.provider == a.provider,
            SavingsAccount.account_ref == ref,
        )
        .first()
    )
    created = row is None
    if created:
        row = SavingsAccount(member_id=member_id, provider=a.provider, account_ref=ref, kind=a.kind)
        db.add(row)
    for f, v in a.model_dump(exclude={"account_ref", "provider", "source", "deposits"}).items():
        if v is not None or created:
            setattr(row, f, v)
    row.source = a.source or source
    db.flush()
    if a.deposits:  # V43
        deposit_store.replace_deposits(db, row.id, [d.model_dump() for d in a.deposits])
    if a.balance_ils is not None:
        as_of = a.balance_date or today_local()
        exists = (
            db.query(SavingsBalancePoint)
            .filter(SavingsBalancePoint.account_id == row.id, SavingsBalancePoint.as_of == as_of)
            .first()
        )
        if exists:
            exists.balance_ils = a.balance_ils
        else:
            db.add(SavingsBalancePoint(account_id=row.id, as_of=as_of, balance_ils=a.balance_ils))
    return row, created


def _upsert_policy(db: Session, member_id: int, p: PolicyIn, source: str) -> tuple[InsurancePolicy, bool]:
    ref = mask_ref(p.policy_ref, p.provider, p.main_branch, p.product_type)
    row = (
        db.query(InsurancePolicy)
        .filter(
            InsurancePolicy.member_id == member_id,
            InsurancePolicy.provider == p.provider,
            InsurancePolicy.policy_ref == ref,
        )
        .first()
    )
    created = row is None
    if created:
        row = InsurancePolicy(member_id=member_id, provider=p.provider, policy_ref=ref)
        db.add(row)
    for f, v in p.model_dump(exclude={"policy_ref", "provider", "source"}).items():
        if v is not None or created:
            setattr(row, f, v)
    row.source = p.source or source
    return row, created


@router.post("/import/commit")
def import_commit(
    body: ImportCommitRequest, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, body.member_id)
    created = updated = 0
    if body.kind == "savings":
        for a in body.accounts:
            _, c = _upsert_account(db, body.member_id, a, "import")
            created, updated = created + c, updated + (not c)
    else:
        for p in body.policies:
            _, c = _upsert_policy(db, body.member_id, p, "import")
            created, updated = created + c, updated + (not c)
    db.commit()
    return {"created": created, "updated": updated}


# ─── manual rows ─────────────────────────────────────────────────────────────


@router.post("/accounts", status_code=201)
def add_account(
    body: AccountIn, member_id: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row, _ = _upsert_account(db, member_id, body, "manual")
    db.commit()
    return _dump(row, _ACCOUNT_FIELDS)


@router.patch("/accounts/{account_id}")
def edit_account(
    account_id: int, body: AccountIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    row = _row_or_404(db, SavingsAccount, account_id, owner)
    for f, v in body.model_dump(exclude={"account_ref", "source", "deposits"}).items():
        setattr(row, f, v)
    if body.balance_ils is not None:
        as_of = body.balance_date or today_local()
        p = (
            db.query(SavingsBalancePoint)
            .filter(SavingsBalancePoint.account_id == row.id, SavingsBalancePoint.as_of == as_of)
            .first()
        )
        if p:
            p.balance_ils = body.balance_ils
        else:
            db.add(SavingsBalancePoint(account_id=row.id, as_of=as_of, balance_ils=body.balance_ils))
    db.commit()
    return _dump(row, _ACCOUNT_FIELDS)


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account(account_id: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> Response:
    owner = _ctx(db, user_id)
    row = _row_or_404(db, SavingsAccount, account_id, owner)
    db.query(SavingsBalancePoint).filter(SavingsBalancePoint.account_id == row.id).delete(synchronize_session=False)
    db.delete(row)
    db.commit()
    return Response(status_code=204)


@router.post("/policies", status_code=201)
def add_policy(
    body: PolicyIn, member_id: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row, _ = _upsert_policy(db, member_id, body, "manual")
    db.commit()
    return _dump(row, _POLICY_FIELDS)


@router.patch("/policies/{policy_id}")
def edit_policy(
    policy_id: int, body: PolicyIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    row = _row_or_404(db, InsurancePolicy, policy_id, owner)
    for f, v in body.model_dump(exclude={"policy_ref", "source"}).items():
        setattr(row, f, v)
    db.commit()
    return _dump(row, _POLICY_FIELDS)


@router.delete("/policies/{policy_id}", status_code=204)
def delete_policy(policy_id: int, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> Response:
    owner = _ctx(db, user_id)
    row = _row_or_404(db, InsurancePolicy, policy_id, owner)
    db.delete(row)
    db.commit()
    return Response(status_code=204)


# ─── tax years ───────────────────────────────────────────────────────────────


@router.put("/members/{member_id}/tax/{year}")
def put_tax_year(
    member_id: int, year: int, body: TaxYearIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    if not 2015 <= year <= today_local().year + 1:
        raise HTTPException(status_code=422, detail="Year out of range.")
    owner = _ctx(db, user_id)
    _member_or_404(db, owner, member_id)
    row = db.query(TaxYear).filter(TaxYear.member_id == member_id, TaxYear.year == year).first()
    if row is None:
        row = TaxYear(member_id=member_id, year=year)
        db.add(row)
    for f, v in body.model_dump().items():
        setattr(row, f, v)
    db.commit()
    return _dump(row, _TAX_FIELDS)


# ─── templates & reminders ───────────────────────────────────────────────────


@router.get("/template/{kind}")
def get_template(kind: str, user_id: str = Depends(require_user)) -> Response:
    if kind not in ("savings", "insurance"):
        raise HTTPException(status_code=404, detail="Unknown template.")
    return Response(
        content=template_csv(kind).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="portfoliopilot-{kind}-template.csv"'},
    )


@router.post("/reminders/send-now")
async def send_reminders_now(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    from app.finance.reminders import run_for_household

    owner = _ctx(db, user_id)
    return await run_for_household(owner)



# ─── V34: official monthly fund returns ──────────────────────────────────────


@router.put("/accounts/{account_id}/fund")
def set_account_fund(
    account_id: int, body: FundIdIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> dict:
    owner = _ctx(db, user_id)
    row = _row_or_404(db, SavingsAccount, account_id, owner)
    row.fund_id = body.fund_id
    db.commit()
    return _dump(row, _ACCOUNT_FIELDS)


@router.post("/returns/refresh")
def refresh_returns(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    """Pull the published returns for this household's funds (public data only)."""
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    if not fund_returns.get_settings().fund_returns_enabled:
        raise HTTPException(status_code=409, detail="Fund returns are turned off (FUND_RETURNS_ENABLED).")
    return fund_returns.sync_returns(db, h["accounts"], force=True)


@router.get("/funds/search")
def search_funds(
    kind: str, q: str, db: Session = Depends(get_db), user_id: str = Depends(require_user)
) -> list[dict]:
    _ctx(db, user_id)
    source = fund_returns.KIND_SOURCE.get(kind)
    if source is None:
        raise HTTPException(status_code=400, detail="No public returns for this kind of account.")
    q = q.strip()
    if len(q) < 2 or len(q) > 80:
        raise HTTPException(status_code=400, detail="Search text must be 2-80 characters.")
    try:
        with fund_returns.make_client() as client:
            return fund_returns.search_funds(client, source, q)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"data.gov.il search failed: {str(exc)[:120]}") from exc
