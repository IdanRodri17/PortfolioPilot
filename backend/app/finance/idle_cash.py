"""
V46: money sitting idle in the current account vs a money-market fund.

Pure functions, no DB. Information only, never investment advice, and never a
named fund.

Figures (checked 12/12/2026):
  - Bank of Israel rate 3.25% (left unchanged at the November 2026 decision).
  - Shekel money-market funds (קרן כספית): yearly fee 0% to 0.25%, median
    0.16% across 45 funds; the yield is close to the Bank of Israel rate minus
    the fee and isn't guaranteed; money comes back within one trading day.
  - Tax: a money-market fund pays 25% on the REAL gain, only when sold; a
    non-indexed shekel bank deposit pays 15% on all the interest.
    (TheMarker SuperMarker guide to money-market funds.)

The estimate takes the 25% on the whole gain (the most it can be), so with any
inflation the real figure is a little better, never worse because of tax.
Override the rate with the BOI_RATE_PCT environment variable after a decision.
"""

from __future__ import annotations

import os
from datetime import date

BOI_RATE_PCT = float(os.getenv("BOI_RATE_PCT", "3.25"))
RATE_AS_OF = "11/2026"
MMF_MEDIAN_FEE_PCT = 0.16
MMF_TAX = 0.25
DEPOSIT_TAX = 0.15
DEFAULT_BUFFER_MONTHS = 3.0
MIN_IDLE_ILS = 10_000
MIN_GAIN_ILS = 200
STALE_DAYS = 45

SOURCES = {
    "mmf": "https://www.supermarker.themarker.com/Investments/MoneyMarketFunds.aspx",
}
DISCLAIMER_HE = "מידע בלבד, לא ייעוץ השקעות. התשואה של קרן כספית לא מובטחת."


def check(c: dict | None, today: date) -> dict:
    """c = the household's CashCheck as a dict (or None)."""
    c = c or {}
    bal, spend = c.get("balance_ils"), c.get("monthly_spend_ils")
    months = c.get("buffer_months") or DEFAULT_BUFFER_MONTHS
    acct = c.get("account_rate_pct") or 0.0
    as_of = c.get("as_of")
    out = {
        "balance_ils": bal,
        "monthly_spend_ils": spend,
        "buffer_months": months,
        "account_rate_pct": acct,
        "as_of": as_of,
        "stale": bool(as_of and (today - as_of).days > STALE_DAYS),
        "boi_rate_pct": BOI_RATE_PCT,
        "rate_as_of": RATE_AS_OF,
        "mmf_fee_pct": MMF_MEDIAN_FEE_PCT,
        "buffer_ils": None,
        "idle_ils": None,
        "mmf_yearly_ils": None,
        "account_yearly_ils": None,
        "gain_yearly_ils": None,
        "worth_checking": False,
        "disclaimer_he": DISCLAIMER_HE,
        "source_url": SOURCES["mmf"],
    }
    if bal is None or spend is None:
        return out
    buffer = spend * months
    idle = max(0.0, bal - buffer)
    mmf = idle * max(0.0, BOI_RATE_PCT - MMF_MEDIAN_FEE_PCT) / 100 * (1 - MMF_TAX)
    account = idle * acct / 100 * (1 - DEPOSIT_TAX)
    gain = mmf - account
    out.update(
        buffer_ils=round(buffer),
        idle_ils=round(idle),
        mmf_yearly_ils=round(mmf),
        account_yearly_ils=round(account),
        gain_yearly_ils=round(gain),
        worth_checking=idle >= MIN_IDLE_ILS and gain >= MIN_GAIN_ILS,
    )
    return out


def _nis(n: float) -> str:
    return f"{round(n):,} ₪"


def reminders(view: dict, member_id: int | None, today: date) -> list[dict]:
    half = 1 if today.month <= 6 else 2
    out = []
    if view["worth_checking"] and not view["stale"]:
        out.append({
            "key": f"cash:idle:{today.year}H{half}",
            "member_id": member_id,
            "kind": "savings",
            "title_he": "כסף שיושב בעו\"ש",
            "body_he": (
                f"בעו\"ש יש בערך {_nis(view['idle_ils'])} מעבר לכרית של {view['buffer_months']:g} חודשי הוצאות. "
                f"בקרן כספית, לפי ריבית בנק ישראל ({view['boi_rate_pct']:g}%) ודמי ניהול טיפוסיים, זה יכול להניב "
                f"בערך {_nis(view['gain_yearly_ils'])} בשנה אחרי מס, והכסף חוזר תוך יום מסחר. {DISCLAIMER_HE}"
            ),
            "title_en": "Money sitting in the current account",
            "body_en": (
                f"About ₪{view['idle_ils']:,} sits above a {view['buffer_months']:g}-month buffer. In a money-market fund, "
                f"at the Bank of Israel rate ({view['boi_rate_pct']:g}%) and a typical fee, that could earn about "
                f"₪{view['gain_yearly_ils']:,} a year after tax, back within a trading day. Information only, not investment advice."
            ),
            "source_url": view["source_url"],
        })
    if view["balance_ils"] is not None and view["stale"]:
        q = (today.month - 1) // 3 + 1
        out.append({
            "key": f"cash:update:{today.year}-Q{q}",
            "member_id": member_id,
            "kind": "savings",
            "title_he": "לעדכן את יתרת העו\"ש",
            "body_he": f"היתרה בעו\"ש באפליקציה היא מ-{view['as_of']:%d/%m/%Y}. עדכון של רגע בדף הכסף שומר את בדיקת הכסף שיושב בעו\"ש נכונה.",
            "title_en": "Update the current account balance",
            "body_en": f"The current account balance in the app is from {view['as_of']:%d/%m/%Y}. A quick update on the finance page keeps the idle cash check right.",
            "source_url": None,
        })
    return out
