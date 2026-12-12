"""
V43: the monthly deposit rows of each pension / study-fund account, as the
clearing-house (מסלקה) product file lists them since the start of the year.

Kept so the app can see a missing or short employer deposit for a salary
month, and the employee's contribution rate. Its own module and table so it
doesn't touch finance_models.py; `Base.metadata.create_all` creates it on boot
(main.py imports this module), so no light migration is needed.
"""

from sqlalchemy import Column, Date, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.sql import func

from app.db.base import Base


class PensionDeposit(Base):
    __tablename__ = "pension_deposits"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(
        Integer, ForeignKey("savings_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    salary_month = Column(Date, nullable=True)  # 1st of the month the salary is for
    value_date = Column(Date, nullable=True)  # when the money reached the fund
    amount_ils = Column(Float, nullable=False)
    depositor = Column(String(4), nullable=True)  # SUG-MAFKID: 1 employee, 2 employer, 6 transfer
    component = Column(String(4), nullable=True)  # SUG-HAFRASHA, kept as the file has it
    salary_ils = Column(Float, nullable=True)
    recorded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
