"""Child savings ("חיסכון לכל ילד") table.

Its own module so it doesn't collide with other branches that edit
finance_models.py. A NEW table: Base.metadata.create_all creates it on boot,
no migration needed.

One row per child, hanging off the household owner (the same owner the
finance API resolves for a linked spouse), so both parents see the same
children. Only what the forecast needs is stored: a first name or nickname,
birth date, where the money is, the track's risk level, whether the parent
top-up is on, and the last known balance. No ID numbers, no account numbers.
"""

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.sql import func

from app.db.base import Base


class ChildSaving(Base):
    __tablename__ = "child_savings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_user_id = Column(
        String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name = Column(String, nullable=False)
    birth_date = Column(Date, nullable=False)
    gender = Column(String, nullable=True)  # "boy" | "girl" | None (bar/bat mitzvah age 13/12)
    held_at = Column(String, nullable=False, default="gemel")  # "gemel" | "bank"
    provider = Column(String, nullable=True)  # free text, e.g. the fund's or bank's name
    risk_track = Column(String, nullable=False, default="unknown")  # low | medium | high | unknown
    parent_topup = Column(Boolean, nullable=False, default=False)
    balance_ils = Column(Float, nullable=True)
    balance_date = Column(Date, nullable=True)
    expected_return_pct = Column(Float, nullable=True)  # override of the track's assumption
    # V41: the public fund number (Gemel-Net), to compare its returns with the
    # other child-savings funds at the same risk level. Added to existing DBs by
    # light_migrations.py.
    fund_id = Column(String, nullable=True)
    compare_every_months = Column(Integer, nullable=False, default=12, server_default="12")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
