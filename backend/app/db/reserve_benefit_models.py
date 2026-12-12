"""
V47: reserve-duty benefits outside the IDF grants (arnona, mortgage,
discounted housing).

NEW table only, so `Base.metadata.create_all` builds it on boot and no light
migration is needed. The reserve days themselves stay in
`reserve_service_years` (V40); this keeps the two facts those benefits hang on
and where the arnona request stands.
"""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.sql import func

from app.db.base import Base


class ReserveBenefitProfile(Base):
    __tablename__ = "reserve_benefit_profiles"

    member_id = Column(
        Integer, ForeignKey("household_members.id", ondelete="CASCADE"), primary_key=True
    )
    owns_home = Column(Boolean, nullable=True)  # already owns an apartment
    arnona_holder = Column(Boolean, nullable=True)  # registered as tenant/owner for arnona
    # not_started | requested | approved | declined
    arnona_status = Column(String, nullable=False, default="not_started")
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
