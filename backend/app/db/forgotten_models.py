"""
V40: the yearly check of the official unclaimed-money searches.

One row per household member per year: when they checked, which sites
(gov = Ministry of Finance pension savings search, boi = Bank of Israel
"הר הכסף 2"), and what they found, in their own words.

Its own module and its own table so it doesn't touch finance_models.py, which
other in-flight branches also edit. `Base.metadata.create_all` creates it on
boot (main.py imports this module), so no light migration is needed.
"""

from sqlalchemy import JSON, Column, Date, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.db.base import Base

_JSON = JSON().with_variant(JSONB, "postgresql")


class ForgottenMoneyCheck(Base):
    __tablename__ = "forgotten_money_checks"
    __table_args__ = (UniqueConstraint("member_id", "year", name="uq_forgotten_check_member_year"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    year = Column(Integer, nullable=False)
    checked_on = Column(Date, nullable=False)
    sources = Column(_JSON, nullable=False, default=list)  # ["gov", "boi"]
    found_amount_ils = Column(Float, nullable=True)
    note = Column(String, nullable=True)  # what they found, their words
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
