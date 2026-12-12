"""
Household finance models (V32): pensions, provident/study funds, insurance
policies and per-tax-year facts for a household of a few members.

Why a separate module (not models.py): these are NEW tables, so
`Base.metadata.create_all` creates them on boot and no light migration is
needed. Keeping them apart also keeps the stock-portfolio models file focused.

Household model
---------------
A household is identified by its OWNER (the user who set it up). Members are
rows in `household_members`:
  - the owner's own "self" member (created on first access),
  - profiles the owner adds (e.g. a spouse who doesn't log in herself),
  - a profile can be LINKED to another login via a one-time invite code. A
    linked user sees the whole household and the owner sees hers: joining is
    an explicit, two-way share.
Every finance row hangs off a member_id, so each person's data stays separate
and is filtered per person in the UI, while the household totals add up.

Privacy
-------
  - National ID numbers are never stored (the importers drop them).
  - Account / policy numbers are stored masked (last 4 digits) — enough to tell
    two accounts apart and to upsert on re-import, useless to anyone else.
  - No passwords, no scraping: data comes only from files the user downloads
    from the official sites and uploads, or from manual entry.

JSON columns use JSON().with_variant(JSONB, "postgresql") so the tables also
build on SQLite in the unit tests.
"""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.db.base import Base

_JSON = JSON().with_variant(JSONB, "postgresql")


class HouseholdMember(Base):
    __tablename__ = "household_members"

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_user_id = Column(
        String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    display_name = Column(String, nullable=False)
    relation = Column(String, nullable=False, default="self")  # self|spouse|other
    # A login that joined this profile via an invite code. Null = profile only.
    linked_user_id = Column(
        String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    invite_code = Column(String, nullable=True, index=True)
    invite_expires_at = Column(DateTime(timezone=True), nullable=True)
    # Dedupe for finance reminders: {"<reminder key>": "<iso ts sent>"}.
    reminder_state = Column(_JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SavingsAccount(Base):
    """One pension / provident / study-fund / managers-insurance account."""

    __tablename__ = "savings_accounts"
    __table_args__ = (
        UniqueConstraint("member_id", "provider", "account_ref", name="uq_savings_member_ref"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # pension | hishtalmut | gemel | gemel_invest | managers_insurance | other
    kind = Column(String, nullable=False)
    provider = Column(String, nullable=False)  # managing company, e.g. "מגדל"
    account_ref = Column(String, nullable=False)  # masked, e.g. "***1234"
    plan_name = Column(String, nullable=True)
    track_name = Column(String, nullable=True)  # investment track (מסלול)
    # V34: public fund / track number (מספר קופה) as Gemel-Net, Pension-Net and
    # Bituach-Net publish it. Links the account to the monthly track returns.
    fund_id = Column(String, nullable=True)
    is_active = Column(Boolean, nullable=True)
    balance_ils = Column(Float, nullable=True)
    severance_ils = Column(Float, nullable=True)  # part of balance that is פיצויים
    balance_date = Column(Date, nullable=True)
    monthly_deposit_ils = Column(Float, nullable=True)
    last_deposit_date = Column(Date, nullable=True)
    fee_deposit_pct = Column(Float, nullable=True)  # דמי ניהול מהפקדה
    fee_balance_pct = Column(Float, nullable=True)  # דמי ניהול מצבירה
    opened_date = Column(Date, nullable=True)  # needed for study-fund liquidity
    employer = Column(String, nullable=True)
    source = Column(String, nullable=False, default="manual")
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SavingsBalancePoint(Base):
    """Balance at each import, so the app can show growth between reports."""

    __tablename__ = "savings_balance_points"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(
        Integer, ForeignKey("savings_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    as_of = Column(Date, nullable=False)
    balance_ils = Column(Float, nullable=False)
    recorded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FundMonthlyReturn(Base):
    """V34: one month's official return of one fund / track.

    Pulled from the Capital Market Authority's open data (data.gov.il), keyed by
    the public fund number. Shared across households: it is public data.
    """

    __tablename__ = "fund_monthly_returns"
    __table_args__ = (
        UniqueConstraint("source", "fund_id", "period", name="uq_fund_return_period"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String, nullable=False)  # gemel | pension | insurance
    fund_id = Column(String, nullable=False, index=True)
    period = Column(Date, nullable=False)  # first day of the month
    monthly_yield_pct = Column(Float, nullable=False)  # 1.23 = 1.23%
    fund_name = Column(String, nullable=True)
    fetched_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class InsurancePolicy(Base):
    """One private insurance policy (as listed by הר הביטוח, or manual)."""

    __tablename__ = "insurance_policies"
    __table_args__ = (
        UniqueConstraint("member_id", "provider", "policy_ref", name="uq_policy_member_ref"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    main_branch = Column(String, nullable=True)  # ענף ראשי, e.g. "ביטוח בריאות"
    sub_branch = Column(String, nullable=True)  # ענף משני
    product_type = Column(String, nullable=True)  # סוג מוצר
    provider = Column(String, nullable=False)
    policy_ref = Column(String, nullable=False)  # masked
    plan_class = Column(String, nullable=True)  # פרט / קבוצתי
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    premium_ils = Column(Float, nullable=True)
    premium_period = Column(String, nullable=True)  # monthly | annual | one_time
    source = Column(String, nullable=False, default="manual")
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TaxYear(Base):
    """What the member tells us about one tax year; drives the tax reminders."""

    __tablename__ = "tax_years"
    __table_args__ = (UniqueConstraint("member_id", "year", name="uq_tax_member_year"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    year = Column(Integer, nullable=False)
    employers_count = Column(Integer, nullable=True)
    changed_job = Column(Boolean, nullable=True)
    months_without_work = Column(Integer, nullable=True)
    # Combat reserve days served IN this year (they give credit points next year).
    reserve_combat_days = Column(Integer, nullable=True)
    coordination_done = Column(Boolean, nullable=True)  # תיאום מס
    forms_106_received = Column(Boolean, nullable=True)
    # not_started | filed | received | not_needed
    refund_status = Column(String, nullable=False, default="not_started")
    notes = Column(String, nullable=True)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class NetWorthPoint(Base):
    """V36: one day's "all of the household's money", so the app can show
    the change over a month. One row per household owner per day (upserted)."""

    __tablename__ = "networth_points"
    __table_args__ = (UniqueConstraint("owner_user_id", "as_of", name="uq_networth_owner_day"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_user_id = Column(
        String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    as_of = Column(Date, nullable=False)
    total_ils = Column(Float, nullable=False)
    liquid_ils = Column(Float, nullable=False)
    portfolio_ils = Column(Float, nullable=False)
    savings_ils = Column(Float, nullable=False)
    parts = Column(_JSON, nullable=False, default=dict)
    recorded_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SavingsGoal(Base):
    """V39: a household savings goal ("דירה", "קרן חירום") and its monthly plan.

    `counts` lists which net-worth parts count toward it (see
    app/finance/networth.py PART_ORDER); by default the money available today.
    """

    __tablename__ = "savings_goals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_user_id = Column(
        String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name = Column(String, nullable=False)
    target_ils = Column(Float, nullable=False)
    target_date = Column(Date, nullable=True)
    counts = Column(_JSON, nullable=False, default=list)
    monthly_deposit_ils = Column(Float, nullable=True)  # the plan
    deposit_day = Column(Integer, nullable=True)  # 1-28: day of the month to remind
    expected_return_pct = Column(Float, nullable=False, default=4.0)  # yearly, for projections
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
