"""V43: one deposit row as the clearing-house product file gives it."""

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class DepositIn(BaseModel):
    salary_month: Optional[date] = None
    value_date: Optional[date] = None
    amount_ils: float = Field(ge=-1_000_000, le=1_000_000)
    depositor: Optional[str] = Field(default=None, max_length=4)
    component: Optional[str] = Field(default=None, max_length=4)
    salary_ils: Optional[float] = Field(default=None, ge=0, le=10_000_000)
