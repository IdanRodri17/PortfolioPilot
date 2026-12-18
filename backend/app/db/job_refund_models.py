"""
V45: refunds after a job change or with two employers.

NEW table only, so `Base.metadata.create_all` builds it on boot and no light
migration is needed. The income-tax facts of a year (employers, job change,
refund status) stay on `tax_years`; this table keeps what the National
Insurance (ביטוח לאומי) side and the form 135 document list need.

  job_refund_years  per member per year: the monthly salary at the main
                    employer and from all employers together, where the
                    National Insurance refund request stands, and which form
                    135 documents are already in hand.
"""

from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.db.base import Base

_JSON = JSON().with_variant(JSONB, "postgresql")


class JobRefundYear(Base):
    __tablename__ = "job_refund_years"
    __table_args__ = (UniqueConstraint("member_id", "year", name="uq_job_refund_member_year"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    year = Column(Integer, nullable=False)
    # Gross monthly salary, rough: the main employer alone, and all employers together.
    main_monthly_ils = Column(Float, nullable=True)
    total_monthly_ils = Column(Float, nullable=True)
    # not_started | filed | received | not_needed
    bl_status = Column(String, nullable=False, default="not_started")
    # Form 135 documents already collected, by key (see app.finance.job_refunds.DOCS).
    docs = Column(_JSON, nullable=False, default=list)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
