"""Pydantic boundary for the credit points engine and reserve centre (V40)."""

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

ClaimStatus = Literal["unknown", "applied", "claimed", "received", "not_eligible"]
ItemCode = Literal["reserve", "degree", "soldier", "donations", "children"]
Tier = Literal["a_plus", "a", "b", "c", "d", "e"]
Role = Literal["none", "mm", "samap", "mp", "samgad", "magad"]


class ChildIn(BaseModel):
    name: Optional[str] = Field(default=None, max_length=40)
    birth_date: date

    @field_validator("birth_date")
    @classmethod
    def _sane(cls, v: date) -> date:
        if not date(1990, 1, 1) <= v <= date.today():
            raise ValueError("birth date out of range")
        return v


class TaxProfileIn(BaseModel):
    sex: Optional[Literal["m", "f"]] = None
    self_employed: Optional[bool] = None
    degree_completion_year: Optional[int] = Field(default=None, ge=1990, le=2100)
    degree_study_years: Optional[int] = Field(default=None, ge=1, le=10)
    degree_deferred: Optional[bool] = None
    discharge_date: Optional[date] = None
    service_months: Optional[int] = Field(default=None, ge=0, le=120)
    children: list[ChildIn] = Field(default_factory=list, max_length=15)


class TaxCreditYearIn(BaseModel):
    donations_ils: Optional[float] = Field(default=None, ge=0, le=100_000_000)
    taxable_income_ils: Optional[float] = Field(default=None, ge=0, le=100_000_000)
    business_income_ils: Optional[float] = Field(default=None, ge=0, le=100_000_000)
    pension_self_deposits_ils: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    hishtalmut_self_deposits_ils: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    gemel_invest_deposits_ils: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    claims: dict[ItemCode, ClaimStatus] = Field(default_factory=dict)


class ReserveYearIn(BaseModel):
    days_total: int = Field(default=0, ge=0, le=366)
    days_order8: Optional[int] = Field(default=None, ge=0, le=366)
    days_jul_aug: Optional[int] = Field(default=None, ge=0, le=62)
    combat: Optional[bool] = None
    unit_tier: Optional[Tier] = None
    command_role: Role = "none"
    active_certificate: Optional[bool] = None
    student: Optional[bool] = None
    tuition_ils: Optional[float] = Field(default=None, ge=0, le=1_000_000)
    spouse_not_working: Optional[bool] = None
