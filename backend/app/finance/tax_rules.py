"""
Tax and reserve-duty rule tables (V40), one place to update every year.

Every figure here was read on RULES_CHECKED from the source named next to it.
Years that are not in a table fall back to the latest known year and are
labelled approximate in the UI. Nothing here is tax advice: the engine shows
estimates and the user confirms with the Tax Authority / IDF.
"""

from __future__ import annotations

from datetime import date

RULES_CHECKED = date(2026, 12, 12)

SOURCES: dict[str, dict] = {
    "point_value": {
        "title_he": "כל זכות: נקודת זיכוי",
        "url": "https://www.kolzchut.org.il/he/נקודת_זיכוי",
    },
    "reserve_points": {
        "title_he": "כל זכות: נקודות זיכוי ללוחמי מילואים",
        "url": "https://www.kolzchut.org.il/he/נקודות_זיכוי_ממס_הכנסה_ללוחמי_מילואים",
    },
    "degree": {
        "title_he": "כל זכות: נקודות זיכוי בגין תואר ראשון",
        "url": "https://www.kolzchut.org.il/he/נקודות_זיכוי_ממס_הכנסה_בגין_תואר_ראשון",
    },
    "soldier": {
        "title_he": "רשות המסים: עלון לחייל המשוחרר 2026",
        "url": "https://www.gov.il/BlobFolder/guide/guide-to-discharged-soldier/he/Guides_misim-alon-2026-toda-lahyal.pdf",
    },
    "donations": {
        "title_he": "כל זכות: זיכוי ממס בשל תרומה (סעיף 46)",
        "url": "https://www.kolzchut.org.il/he/זיכוי_ממס_הכנסה_בשל_תרומה_(סעיף_46)",
    },
    "children": {
        "title_he": "כל זכות: נקודות זיכוי להורה לילד עד גיל 5",
        "url": "https://www.kolzchut.org.il/he/נקודות_זיכוי_ממס_הכנסה_להורה_לילד_עד_גיל_5",
    },
    "ceilings": {
        "title_he": "סופרמרקר: תקרות הפקדה 2026",
        "url": "https://www.supermarker.themarker.com/Gemel/MaximumDepositsAndAmounts.aspx",
    },
    "reserve_guide": {
        "title_he": "כל זכות: מדריך למשרתי מילואים ובני משפחותיהם",
        "url": "https://www.kolzchut.org.il/he/מדריך_למשרתי_מילואים_ובני_משפחותיהם_במלחמת_חרבות_ברזל_והמלחמה_מול_איראן_(מלחמת_התקומה)",
    },
    "household_grant": {
        "title_he": "כל זכות: מענק כלכלת הבית למשרתי מילואים פעילים",
        "url": "https://www.kolzchut.org.il/he/מענק_כלכלת_הבית_למשרתי_מילואים_פעילים",
    },
}

# ─── credit points ───────────────────────────────────────────────────────────

# Annual value of one credit point (kolzchut, "נקודת זיכוי").
POINT_VALUE_ILS = {2020: 2628, 2021: 2616, 2022: 2676, 2023: 2820, 2024: 2904, 2025: 2904, 2026: 2904}

# Section 46 donations: 35% credit once the year's total passes the minimum,
# up to 30% of taxable income (the absolute cap of ~10M ₪ is ignored).
DONATION_RATE = 0.35
DONATION_INCOME_CAP = 0.30
DONATION_MIN_ILS = {2020: 190, 2021: 190, 2022: 190, 2023: 200, 2024: 207, 2025: 207, 2026: 207}

# First degree. Completed 2014-2022: 1 point for one year. 2023+: 1 point a
# year for as many years as the studies took, at most 3.
DEGREE_NEW_RULE_FROM = 2023
DEGREE_OLD_RULE_FROM = 2014
DEGREE_MAX_YEARS = 3

# Discharged soldiers: extra points for the 36 months after discharge.
SOLDIER_MONTHS = 36
SOLDIER_FULL_SERVICE_MONTHS = {"m": 23, "f": 22}  # at least this -> 2 points, else 1

REFUND_YEARS_BACK = 6

# ─── December checklist (per tax year) ───────────────────────────────────────

DECEMBER_CEILINGS = {
    2026: {
        # Self-employed pension: benefit on deposits up to 16.5% of income up
        # to 232,800 ₪ (38,412 ₪): 5.5% gives a 35% credit (45א), 11% a
        # deduction (47).
        "pension_self_income_cap": 232_800,
        "pension_self_pct": 0.165,
        "pension_self_max": 38_412,
        "pension_credit_pct": 0.055,
        "pension_credit_max": 12_804,
        "pension_deduction_pct": 0.11,
        "pension_deduction_max": 25_608,
        # Self-employed study fund: deductible up to 4.5% of income up to 293,397.
        "hishtalmut_income_cap": 293_397,
        "hishtalmut_pct": 0.045,
        "hishtalmut_max": 13_203,
        "hishtalmut_gains_exempt_max": 20_566,
        # Investment provident fund: per ID number, all funds together.
        "gemel_invest_max": 83_641,
        # Employees: 45א credit on own deposits up to 679 ₪ a month.
        "employee_45a_monthly": 679,
    }
}

# ─── reserve duty grants (service year 2026) ─────────────────────────────────

TIERS = ("a_plus", "a", "b", "c", "d", "e")
TIER_LABELS_HE = {"a_plus": "א'+", "a": "א'", "b": "ב'", "c": "ג'", "d": "ד'", "e": "ה'"}

RESERVE_GRANTS = {
    2026: {
        "household_base": 1250,
        "household_extra_days": 45,
        "household_extra": {"a_plus": 1250, "a": 1065, "b": 815},
        "personal_days": 40,  # paid per day from day 41
        "personal_per_day": {"a_plus": 46, "a": 39, "b": 31, "c": 31, "d": 18, "e": 11},
        "family_per_day": {"a_plus": 83, "a": 71, "b": 60, "c": 60, "d": 33, "e": 21},
        "family_child_under": 14,
        "commander_days": 54,
        "commander_days_student": 40,
        "commander": {"magad": 20_000, "samgad": 10_000, "mp": 10_000, "samap": 5_000, "mm": 5_000},
        "tuition_days": 50,  # between 23.10.2025 and 30.9.2026
        "tuition_pct": {"a_plus": 1.0, "a": 0.85, "b": 0.65, "c": 0.30, "d": 0.30, "e": 0.22},
        "therapy_days": 50,
        "therapy_tiers": ("a_plus", "a", "b"),
        "camp_days": 20,
        "camp_tiers": ("a_plus", "a", "b"),
        "camp_child_under": 16,
        "camp_first": 500,
        "camp_more": 250,
        "camp_cap": {"a_plus": 2000, "a": 2000, "b": 1300},
        "summer_grant": 1500,
        "summer_grant_days": 5,
        "spouse_days_order8": 45,
        "spouse_grant": 4500,
        "spouse_second_days_order8": 120,
    }
}


def year_value(table: dict[int, float], year: int) -> tuple[float, bool]:
    """(value, exact?) for `year`; unknown years reuse the nearest known year."""
    if year in table:
        return table[year], True
    known = sorted(table)
    nearest = known[-1] if year > known[-1] else known[0]
    return table[nearest], False


def ceilings_for(year: int) -> tuple[dict, bool]:
    if year in DECEMBER_CEILINGS:
        return DECEMBER_CEILINGS[year], True
    return DECEMBER_CEILINGS[max(DECEMBER_CEILINGS)], False
