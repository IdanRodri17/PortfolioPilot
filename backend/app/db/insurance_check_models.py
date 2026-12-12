"""
V40: per-member health-fund facts for the insurance overlap check.

Kept in its own module (not finance_models.py) so this feature's single new
table doesn't collide with other in-flight branches that add finance tables.
It's a NEW table, so `Base.metadata.create_all` creates it on boot and no
light migration is needed. app/main.py imports this module for that.

What the user enters (nothing here comes from a file):
  - kupah: which health fund (קופת חולים) the member belongs to,
  - shaban_tier: their supplementary plan (שב"ן) level, or none / unknown,
  - mortgage life cover bought through the bank, in case הר הביטוח doesn't
    show it as a separate policy.
"""

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.sql import func

from app.db.base import Base


class HouseholdHealthPlan(Base):
    __tablename__ = "household_health_plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer,
        ForeignKey("household_members.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    # clalit | maccabi | meuhedet | leumit | unknown
    kupah = Column(String, nullable=False, default="unknown")
    # none | basic | top | unknown   (see app/finance/insurance_check.py SHABAN_TIERS)
    shaban_tier = Column(String, nullable=False, default="unknown")
    mortgage_life_via_bank = Column(Boolean, nullable=False, default=False)
    mortgage_life_monthly_ils = Column(Float, nullable=True)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
