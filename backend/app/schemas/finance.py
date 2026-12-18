"""Pydantic boundary for household finance (V32)."""

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.deposits import DepositIn  # V43

SavingsKind = Literal["pension", "hishtalmut", "gemel", "gemel_invest", "managers_insurance", "other"]
PremiumPeriod = Literal["monthly", "annual", "one_time"]
RefundStatus = Literal["not_started", "filed", "received", "not_needed"]


class MemberIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)
    relation: Literal["spouse", "other"] = "spouse"


class MemberPatch(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)


class JoinRequest(BaseModel):
    code: str = Field(min_length=4, max_length=20)


class AccountIn(BaseModel):
    kind: SavingsKind
    provider: str = Field(min_length=1, max_length=120)
    account_ref: Optional[str] = Field(default=None, max_length=40)
    plan_name: Optional[str] = None
    track_name: Optional[str] = None
    fund_id: Optional[str] = Field(default=None, pattern=r"^\d{3,8}$")
    is_active: Optional[bool] = None
    balance_ils: Optional[float] = None
    severance_ils: Optional[float] = None
    balance_date: Optional[date] = None
    monthly_deposit_ils: Optional[float] = Field(default=None, ge=0)
    last_deposit_date: Optional[date] = None
    fee_deposit_pct: Optional[float] = Field(default=None, ge=0, le=10)
    fee_balance_pct: Optional[float] = Field(default=None, ge=0, le=5)
    opened_date: Optional[date] = None
    employer: Optional[str] = None
    source: Optional[str] = None
    # V43: monthly deposit rows from the clearing-house XML (import only).
    deposits: Optional[list[DepositIn]] = Field(default=None, max_length=600)


class PolicyIn(BaseModel):
    main_branch: Optional[str] = None
    sub_branch: Optional[str] = None
    product_type: Optional[str] = None
    provider: str = Field(min_length=1, max_length=120)
    policy_ref: Optional[str] = Field(default=None, max_length=40)
    plan_class: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    premium_ils: Optional[float] = Field(default=None, ge=0)
    premium_period: Optional[PremiumPeriod] = None
    source: Optional[str] = None


class ImportPreviewRequest(BaseModel):
    member_id: int
    filename: str = Field(max_length=200)
    content_b64: str
    kind_hint: Optional[Literal["savings", "insurance"]] = None


class ImportCommitRequest(BaseModel):
    member_id: int
    kind: Literal["savings", "insurance"]
    accounts: list[AccountIn] = []
    policies: list[PolicyIn] = []


class TaxYearIn(BaseModel):
    employers_count: Optional[int] = Field(default=None, ge=0, le=10)
    changed_job: Optional[bool] = None
    months_without_work: Optional[int] = Field(default=None, ge=0, le=12)
    reserve_combat_days: Optional[int] = Field(default=None, ge=0, le=366)
    coordination_done: Optional[bool] = None
    forms_106_received: Optional[bool] = None
    refund_status: RefundStatus = "not_started"
    notes: Optional[str] = Field(default=None, max_length=500)


class FundIdIn(BaseModel):
    """V34: link an account to its public fund number (or clear it)."""

    fund_id: Optional[str] = Field(default=None, pattern=r"^\d{3,8}$")


GoalPart = Literal[
    "portfolio", "pension", "hishtalmut_liquid", "hishtalmut_locked", "gemel",
    "gemel_invest", "managers_insurance", "other",
]


class GoalIn(BaseModel):
    """V39: a savings goal. `counts` = which parts of the household's money count."""

    name: str = Field(min_length=1, max_length=60)
    target_ils: float = Field(gt=0)
    target_date: Optional[date] = None
    counts: list[GoalPart] = Field(
        default_factory=lambda: ["portfolio", "hishtalmut_liquid", "gemel_invest"], min_length=1
    )
    monthly_deposit_ils: Optional[float] = Field(default=None, ge=0)
    deposit_day: Optional[int] = Field(default=None, ge=1, le=28)
    expected_return_pct: float = Field(default=4.0, ge=-20, le=30)
