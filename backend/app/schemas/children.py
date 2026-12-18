"""Child savings ("חיסכון לכל ילד") request body."""

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


class ChildIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    birth_date: date
    gender: Optional[Literal["boy", "girl"]] = None
    held_at: Literal["gemel", "bank"] = "gemel"
    provider: Optional[str] = Field(default=None, max_length=60)
    risk_track: Literal["low", "medium", "high", "unknown"] = "unknown"
    parent_topup: bool = False
    balance_ils: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    balance_date: Optional[date] = None
    expected_return_pct: Optional[float] = Field(default=None, ge=-10, le=20)
    fund_id: Optional[str] = Field(default=None, pattern=r"^\d{3,8}$")
    compare_every_months: Literal[6, 12, 24] = 12

    @model_validator(mode="after")
    def _check(self) -> "ChildIn":
        if self.birth_date < date(1990, 1, 1):
            raise ValueError("birth_date is too early for this program")
        if self.balance_date and self.balance_date < self.birth_date:
            raise ValueError("balance_date is before birth_date")
        if self.balance_ils is not None and self.balance_date is None:
            raise ValueError("balance_date is required with balance_ils")
        if self.held_at == "bank":
            self.fund_id = None  # a bank saving has no fund number and can't move
        return self
