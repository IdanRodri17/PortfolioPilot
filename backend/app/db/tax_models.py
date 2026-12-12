"""
Tax credit points, December checklist and reserve duty centre models (V40).

NEW tables only, so `Base.metadata.create_all` builds them on boot and no
light migration is needed. Kept apart from finance_models.py so this feature
doesn't collide with other in-flight household branches.

  tax_profiles          one row per household member: the facts that give
                        credit points over several years (degree, discharge
                        from the army, children's birth dates, self-employed).
  tax_credit_years      per member per tax year: donations, voluntary deposits
                        (for the December checklist) and what happened with
                        each credit item (applied by the employer, claimed in a
                        refund, ...).
  reserve_service_years per member per service year: reserve days and the
                        details the IDF grants depend on (unit tier, command
                        role, order 8 days, spouse not working ...).

Privacy: no national ID numbers, no IDF personal numbers. Children are stored
as a first name (optional) and a birth date, nothing else.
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


class TaxProfile(Base):
    __tablename__ = "tax_profiles"

    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), primary_key=True
    )
    sex = Column(String, nullable=True)  # m | f — only for the discharged-soldier thresholds
    self_employed = Column(Boolean, nullable=True)
    # First academic degree (תואר ראשון) at a recognised Israeli institution.
    degree_completion_year = Column(Integer, nullable=True)
    degree_study_years = Column(Integer, nullable=True)
    # Completed 2014-2022: the single point can be taken in Y+1 or Y+2.
    degree_deferred = Column(Boolean, nullable=True)
    # Regular army / national service.
    discharge_date = Column(Date, nullable=True)
    service_months = Column(Integer, nullable=True)
    # [{"name": "נועה", "birth_date": "2024-05-01"}]
    children = Column(_JSON, nullable=False, default=list)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TaxCreditYear(Base):
    __tablename__ = "tax_credit_years"
    __table_args__ = (UniqueConstraint("member_id", "year", name="uq_tax_credit_member_year"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    year = Column(Integer, nullable=False)
    donations_ils = Column(Float, nullable=True)  # to section 46 institutions
    taxable_income_ils = Column(Float, nullable=True)  # rough, for the 30% cap
    business_income_ils = Column(Float, nullable=True)  # self-employed: yearly estimate
    pension_self_deposits_ils = Column(Float, nullable=True)  # self-employed 45א + 47
    hishtalmut_self_deposits_ils = Column(Float, nullable=True)  # self-employed study fund
    gemel_invest_deposits_ils = Column(Float, nullable=True)  # קופת גמל להשקעה
    # {"<item code>": "unknown|applied|claimed|received|not_eligible"}
    claims = Column(_JSON, nullable=False, default=dict)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ReserveServiceYear(Base):
    __tablename__ = "reserve_service_years"
    __table_args__ = (UniqueConstraint("member_id", "year", name="uq_reserve_member_year"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    year = Column(Integer, nullable=False)  # service year
    days_total = Column(Integer, nullable=False, default=0)  # any order type
    days_order8 = Column(Integer, nullable=True)  # צו 8 days
    days_jul_aug = Column(Integer, nullable=True)  # for the summer camp grants
    combat = Column(Boolean, nullable=True)  # served as a fighter (IDF confirms)
    unit_tier = Column(String, nullable=True)  # a_plus | a | b | c | d | e (דרג פעילות)
    command_role = Column(String, nullable=True)  # none | mm | samap | mp | samgad | magad
    active_certificate = Column(Boolean, nullable=True)  # תעודת משרת מילואים פעיל
    student = Column(Boolean, nullable=True)
    tuition_ils = Column(Float, nullable=True)
    spouse_not_working = Column(Boolean, nullable=True)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
