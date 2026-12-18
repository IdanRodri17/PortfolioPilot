"""
V44: one month's published figures of one fund / track, as Gemel-Net,
Pension-Net and Bituach-Net put them on data.gov.il: its group (classification,
specialization, sub-specialization), its average management fees and its
trailing 3- and 5-year yearly returns. Kept for the user's own funds and for
every fund in the same group that month, so fees and returns can be set beside
the group's median.

Its own module and table so it doesn't touch finance_models.py;
`Base.metadata.create_all` creates it on boot (main.py imports this module).
"""

from sqlalchemy import Column, Date, DateTime, Float, Integer, String, UniqueConstraint

from app.db.base import Base


class FundSnapshot(Base):
    __tablename__ = "fund_snapshots"
    __table_args__ = (UniqueConstraint("source", "fund_id", "period", name="uq_fund_snapshot"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(16), nullable=False)  # gemel | pension | insurance
    fund_id = Column(String(16), nullable=False, index=True)
    period = Column(Date, nullable=False)  # 1st of the report month
    fund_name = Column(String, nullable=True)
    managing_company = Column(String, nullable=True)
    classification = Column(String, nullable=True)  # FUND_CLASSIFICATION
    specialization = Column(String, nullable=True)  # SPECIALIZATION
    sub_specialization = Column(String, nullable=True)  # SUB_SPECIALIZATION
    fee_balance_pct = Column(Float, nullable=True)  # AVG_ANNUAL_MANAGEMENT_FEE
    fee_deposit_pct = Column(Float, nullable=True)  # AVG_DEPOSIT_FEE
    yearly_3y_pct = Column(Float, nullable=True)  # AVG_ANNUAL_YIELD_TRAILING_3YRS
    yearly_5y_pct = Column(Float, nullable=True)  # AVG_ANNUAL_YIELD_TRAILING_5YRS
    total_assets = Column(Float, nullable=True)  # TOTAL_ASSETS, as published
    fetched_at = Column(DateTime(timezone=True), nullable=False)
