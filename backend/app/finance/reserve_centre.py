"""
Reserve duty centre (V40). Pure Python.

The member enters a service year's reserve days and a few details (unit tier,
command role, order 8 days, children, spouse not working). This module says
which IDF grants that probably opens, how much, and how each one is paid:
automatically to the bank account in IDF systems, by an online form, or
unknown (the source page doesn't say). Combat days also feed the credit
points engine for the next tax year.

Rules come from app/finance/tax_rules.py (service year 2026 only, checked on
RULES_CHECKED). Final eligibility is the IDF's and the reserve fund's: every
line here is "probably", and each links its source.
"""

from __future__ import annotations

from datetime import date

from app.finance import logic, tax_rules as R
from app.finance.credit_points import _children, point_value

HOW_HE = {
    "auto": "אוטומטי לחשבון הבנק שרשום במערכות צה\"ל",
    "form": "צריך להגיש טופס מקוון באתר המילואים",
    "unknown": "המקור לא אומר אם זה אוטומטי או בבקשה",
    "not_open": "עוד לא נפתח, מחכים לנוהל",
}

ROLE_LABELS_HE = {
    "magad": "מג\"ד", "samgad": "סמג\"ד", "mp": "מ\"פ", "samap": "סמ\"פ", "mm": "מ\"מ",
}


def _grant(code, title_he, eligible, amount, how, condition_he, *, note_he=None, source="reserve_guide") -> dict:
    return {
        "code": code,
        "title_he": title_he,
        "eligible": eligible,  # True | False | None (missing detail)
        "amount_ils": None if amount is None else round(amount),
        "how": how,
        "how_he": HOW_HE[how],
        "condition_he": condition_he,
        "note_he": note_he,
        "source": source,
    }


def _kids_under(children: list[dict], age: int, year: int) -> list[dict]:
    """Children who are under `age` for at least part of `year` (inclusive
    reading: a child turning `age` during the year still counts)."""
    return [k for k in children if 0 <= year - k["birth_date"].year <= age]


def evaluate(year: int, ry: dict, profile: dict | None, today: date) -> dict:
    days = ry.get("days_total") or 0
    order8 = ry.get("days_order8") or 0
    tier = ry.get("unit_tier")
    role = ry.get("command_role") or "none"
    combat = bool(ry.get("combat"))
    children = _children(profile or {})

    tax = None
    if combat and days:
        pts = logic.reserve_credit_points(year, days)
        val, exact = point_value(year + 1)
        tax = {
            "tax_year": year + 1,
            "points": pts,
            "value_ils": round(pts * val),
            "exact": exact,
            "computed": year >= 2025,
        }

    rules = R.RESERVE_GRANTS.get(year)
    if rules is None:
        return {
            "year": year, "days": days, "rules_known": False, "grants": [], "next_thresholds": [],
            "tax_points": tax, "tier_label_he": R.TIER_LABELS_HE.get(tier),
        }

    g = rules
    grants: list[dict] = []
    need_tier = "חסר דרג פעילות של היחידה"

    grants.append(_grant(
        "household_base", "מענק כלכלת הבית", ry.get("active_certificate"),
        g["household_base"], "auto",
        "למי שמוגדר משרת מילואים פעיל (יש תעודת משרת מילואים פעיל).",
        note_he="מגיע עד ספטמבר למי שהוכר עד מאי, ועד דצמבר למי שנכנס לדוח של נובמבר. כדאי לבדוק שהכסף נכנס.",
        source="household_grant",
    ))

    if days >= g["household_extra_days"]:
        if tier is None:
            grants.append(_grant("household_extra", "תוספת למענק כלכלת הבית", None, None, "unknown",
                                 f"{g['household_extra_days']}+ ימים ביחידה בדרג א'+, א' או ב'.", note_he=need_tier,
                                 source="household_grant"))
        else:
            amt = g["household_extra"].get(tier)
            grants.append(_grant("household_extra", "תוספת למענק כלכלת הבית", amt is not None, amt, "unknown",
                                 f"{g['household_extra_days']}+ ימים ביחידה בדרג א'+, א' או ב'. חד פעמי ל-{year}.",
                                 source="household_grant"))

    if days >= g["personal_days"]:
        extra_days = days - g["personal_days"]
        rate = g["personal_per_day"].get(tier) if tier else None
        grants.append(_grant(
            "personal", "מענק הוצאות אישיות", True if tier else None,
            None if rate is None else extra_days * rate, "unknown",
            f"{g['personal_days']}+ ימים בכל סוג צו, לפי יום מהיום ה-{g['personal_days'] + 1}.",
            note_he=None if tier else need_tier,
        ))
        kids14 = _kids_under(children, g["family_child_under"], year)
        if kids14:
            frate = g["family_per_day"].get(tier) if tier else None
            grants.append(_grant(
                "family", "מענק משפחה מוגדל", True if tier else None,
                None if frate is None else extra_days * frate, "unknown",
                f"{g['personal_days']}+ ימים וילד עד גיל {g['family_child_under']}, לפי יום מהיום ה-{g['personal_days'] + 1}.",
                note_he=None if tier else need_tier,
            ))

    if role != "none" and role in g["commander"]:
        need = g["commander_days_student"] if ry.get("student") else g["commander_days"]
        grants.append(_grant(
            "commander", f"מענק שנתי למפקדים ({ROLE_LABELS_HE[role]})", days >= need,
            g["commander"][role], "auto",
            f"{need}+ ימים בתפקיד פיקודי שמונה רשמית.",
        ))

    if ry.get("student") and days >= g["tuition_days"]:
        pct = g["tuition_pct"].get(tier) if tier else None
        tuition = ry.get("tuition_ils")
        grants.append(_grant(
            "tuition", "סיוע בשכר לימוד (תשפ\"ו)", True if tier else None,
            None if (pct is None or not tuition) else pct * tuition, "unknown",
            f"{g['tuition_days']}+ ימים בין 23.10.2025 ל-30.9.2026 ולימודים בשנת תשפ\"ו."
            + (f" בדרג שלך {int(pct * 100)}% משכר הלימוד." if pct is not None else ""),
            note_he="הימים כאן הם לפי שנה קלנדרית, והתקופה של המענק אחרת: לבדוק." + ("" if tier else f" {need_tier}."),
        ))

    if days >= g["therapy_days"]:
        grants.append(_grant(
            "therapy", "החזר על טיפול רגשי", (tier in g["therapy_tiers"]) if tier else None, None, "not_open",
            f"{g['therapy_days']}+ ימים מ-1.1.{year} בדרג א'+, א' או ב'. 80% מהעלות, עד 240 ₪ לפגישה, גם לבן/בת הזוג ולילדים.",
        ))

    kids16 = _kids_under(children, g["camp_child_under"], year)
    if kids16 and days >= g["camp_days"]:
        amt = None
        if tier in g["camp_cap"]:
            amt = min(g["camp_first"] + g["camp_more"] * (len(kids16) - 1), g["camp_cap"][tier])
        grants.append(_grant(
            "camps", "מימון קייטנות", (tier in g["camp_tiers"]) if tier else None, amt, "form",
            f"{g['camp_days']}+ ימים השנה, מתוכם 3 ימים בזמן הקייטנה, וילד עד גיל {g['camp_child_under']}. עד {g['camp_first']} ₪ לילד הראשון ו-{g['camp_more']} ₪ לכל ילד נוסף.",
            note_he="מגישים עם קבלות על הקייטנה.",
        ))
    if kids16 and (ry.get("days_jul_aug") or 0) >= g["summer_grant_days"]:
        grants.append(_grant(
            "summer_grant", "מענק קייטנות וצהרונים", True, g["summer_grant"], "auto",
            f"{g['summer_grant_days']}+ ימים ביולי-אוגוסט וילד עד גיל {g['camp_child_under']}. מועבר ב-1 בדצמבר.",
        ))

    kids14 = _kids_under(children, 14, year)
    if ry.get("spouse_not_working") and order8 >= g["spouse_days_order8"]:
        amt = g["spouse_grant"] * (2 if (combat and order8 >= g["spouse_second_days_order8"]) else 1)
        grants.append(_grant(
            "spouse", "מענק לבן/בת זוג שלא עובד/ת", True if kids14 else False, amt, "form",
            f"{g['spouse_days_order8']}+ ימים בצו 8, בן/בת הזוג לא עבד/ה 21 יום בזמן השירות, וילד משותף עד גיל 14. עוד {g['spouse_grant']:,} ₪ ב-{g['spouse_second_days_order8']}+ ימים במערך הלוחם.",
            note_he=f"המקור לא מגדיר את המענק הזה ל-{year}: לבדוק שהוא עדיין בתוקף לפני שמגישים.",
        ))

    thresholds = []
    if year == today.year:
        marks = [
            (20, "קייטנות", bool(kids16)),
            (30, f"נקודות זיכוי ב-{year + 1}", combat),
            (40, "מענק הוצאות אישיות" + (" ומענק משפחה" if _kids_under(children, 14, year) else ""), True),
            (45, "תוספת למענק כלכלת הבית", tier in ("a_plus", "a", "b") or tier is None),
            (50, "סיוע בשכר לימוד וטיפול רגשי", True),
        ]
        for t, label, relevant in marks:
            if relevant and days < t <= days + 10:
                thresholds.append({"days": t, "missing": t - days, "label_he": label})

    return {
        "year": year,
        "days": days,
        "rules_known": True,
        "grants": grants,
        "next_thresholds": thresholds,
        "tax_points": tax,
        "tier_label_he": R.TIER_LABELS_HE.get(tier),
        "total_known_ils": sum(gr["amount_ils"] or 0 for gr in grants if gr["eligible"]),
        "forms_needed": [gr["title_he"] for gr in grants if gr["eligible"] and gr["how"] == "form"],
    }


def reserve_reminders(member: dict, results: list[dict], today: date) -> list[dict]:
    out = []
    for res in results:
        if res["year"] < today.year - 1:
            continue
        for gr in res["grants"]:
            if gr["eligible"] and gr["how"] == "form":
                out.append(logic._rem(
                    f"reserve_form:{res['year']}:{gr['code']}:{member['id']}", member["id"],
                    f"מילואים: {gr['title_he']}",
                    f"לפי ימי המילואים ש{member['display_name']} מילא/ה ל-{res['year']}, כנראה מגיע {gr['title_he']}"
                    + (f" (עד כ-{gr['amount_ils']:,} ₪)" if gr["amount_ils"] else "")
                    + ". זה לא מגיע לבד: צריך להגיש טופס מקוון באתר המילואים. הזכאות הסופית נקבעת שם.",
                    f"Reserve duty: {gr['code']} grant",
                    "Based on the reserve days entered, a grant that needs an online form is probably owed. Details in the app.",
                    "tax",
                ))
    return out
