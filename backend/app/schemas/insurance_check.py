"""Pydantic boundary for the insurance overlap check (V40)."""

from typing import Literal, Optional

from pydantic import BaseModel, Field

Kupah = Literal["clalit", "maccabi", "meuhedet", "leumit", "unknown"]
ShabanTier = Literal["none", "basic", "top", "unknown"]


class HealthPlanIn(BaseModel):
    kupah: Kupah = "unknown"
    shaban_tier: ShabanTier = "unknown"
    mortgage_life_via_bank: bool = False
    mortgage_life_monthly_ils: Optional[float] = Field(default=None, ge=0, le=20_000)
