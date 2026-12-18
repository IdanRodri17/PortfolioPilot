"""
V48: bank fee reform check.

NEW table only, so `Base.metadata.create_all` builds it on boot and no light
migration is needed. One row per household (owner): what the household pays
its bank each month, read off the statement. No account numbers.
"""

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.sql import func

from app.db.base import Base


class BankFeeCheck(Base):
    __tablename__ = "bank_fee_checks"

    owner_user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    bank_name = Column(String, nullable=True)
    account_fee_ils = Column(Float, nullable=True)  # monthly track / per-action fees on the current account
    debit_fee_ils = Column(Float, nullable=True)  # monthly debit card (דביט) fee
    monthly_actions = Column(Integer, nullable=True)  # rough number of account actions a month
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
