"""
V46: money sitting idle in the current account.

NEW table only, so `Base.metadata.create_all` builds it on boot and no light
migration is needed. One row per household (owner): what the household tells
the app about its current account. No bank connection, no account numbers.
"""

from sqlalchemy import Column, Date, DateTime, Float, ForeignKey, String
from sqlalchemy.sql import func

from app.db.base import Base


class CashCheck(Base):
    __tablename__ = "cash_checks"

    owner_user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    balance_ils = Column(Float, nullable=True)  # current account(s), today
    monthly_spend_ils = Column(Float, nullable=True)  # rough monthly outgoings
    buffer_months = Column(Float, nullable=True)  # how many months to keep at hand (default 3)
    account_rate_pct = Column(Float, nullable=True)  # interest the account pays a year, usually 0
    as_of = Column(Date, nullable=True)  # when the balance was entered
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
