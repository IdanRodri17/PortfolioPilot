"""
V47: reserve-duty benefits outside the IDF grants. Pure Python.

The IDF grants live in app.finance.reserve_centre (V40). This adds what
reservists can ask for elsewhere, each with how to ask and its source.
Checked 12/12/2026:

  arnona      Kol Zchut: an active reservist certificate may give up to 5% off
              arnona; an active commander certificate up to 25% on 100 m²
              (since January 2022). Both are discretionary: the municipality
              may refuse or set its own rules. Not automatic: apply to the
              municipality's arnona department with the lease or purchase
              contract and the IDF certificate. Some grant it retroactively.
  loan        Bizportal, 26/11/2026: the Ministry of Construction and Housing
              eligibility loan (for those without a home) can grow by up to
              10%, at a reduced rate, with a six-year active reservist
              certificate and 80 service days in six consecutive years (60 for
              fighters). Some banks list another threshold (10 days in each of
              the last six years), so check with the bank. Applied for at a
              mortgage bank.
  housing     Same article: at least 60 days on order 8 between 7/10/2023 and
              30/4/2026 give priority in the "דירה בהנחה" lotteries (up to 50%
              of the apartments).
  spouse      Makor Rishon: for 2025 service, a spouse with children under 14
              got 2-8 paid absence days (30-60 / 61-90 / 91-120 / 120+ days),
              used by 31/12/2025. I found no confirmation for 2026, so the
              card only says to ask HR.

Every line is "probably" or "worth checking", never a promise.
"""

from __future__ import annotations

from datetime import date

from app.finance.credit_points import _children

SOURCES = {
    "arnona": "https://www.kolzchut.org.il/he/%D7%94%D7%A0%D7%97%D7%94_%D7%91%D7%90%D7%A8%D7%A0%D7%95%D7%A0%D7%94_%D7%9C%D7%97%D7%99%D7%99%D7%9C%D7%99_%D7%9E%D7%99%D7%9C%D7%95%D7%90%D7%99%D7%9D",
    "arnona_cmd": "https://www.kolzchut.org.il/he/%D7%94%D7%A0%D7%97%D7%94_%D7%91%D7%90%D7%A8%D7%A0%D7%95%D7%A0%D7%94_%D7%9C%D7%9E%D7%A4%D7%A7%D7%93%D7%99%D7%9D_%D7%91%D7%9E%D7%99%D7%9C%D7%95%D7%90%D7%99%D7%9D",
    "housing": "https://www.bizportal.co.il/mortgage_arena/news/article/20050282",
    "spouse": "https://www.makorrishon.co.il/news/defence/article/217855",
}
CHECKED_ON = date(2026, 12, 12)

LOAN_DAYS, LOAN_DAYS_COMBAT, LOAN_YEARS = 80, 60, 6
HOUSING_ORDER8_DAYS = 60
HOUSING_FROM, HOUSING_TO = date(2023, 10, 7), date(2026, 4, 30)
SPOUSE_MIN_DAYS = 30
ARNONA_STATUSES = ("not_started", "requested", "approved", "declined")


def _b(code, title_he, eligible, body_he, how_he, source, note_he=None, **more) -> dict:
    return {
        "code": code, "title_he": title_he, "eligible": eligible,
        "body_he": body_he, "how_he": how_he, "note_he": note_he, "source_url": SOURCES[source], **more,
    }


def evaluate(reserve_years: dict[int, dict], profile: dict | None, extra: dict | None, today: date) -> list[dict]:
    """reserve_years: {service year: ReserveServiceYear dict}; profile: TaxProfile
    dict (children); extra: ReserveBenefitProfile dict."""
    if not reserve_years:
        return []
    extra = extra or {}
    y = today.year
    recent = [reserve_years[k] for k in sorted(reserve_years, reverse=True) if k >= y - 1]
    out: list[dict] = []

    # ── arnona ──
    certified = any(r.get("active_certificate") for r in recent)
    unknown_cert = not certified and any(r.get("active_certificate") is None for r in recent)
    commander = any((r.get("command_role") or "none") != "none" for r in recent)
    holder = extra.get("arnona_holder")
    if holder is False:
        elig = False
    elif certified and holder is True:
        elig = True
    else:
        elig = None  # certificate or arnona registration not filled in
    if certified or unknown_cert:
        if commander:
            body = ("למפקדים במילואים עם תעודת מפקד פעיל: הנחה של עד 25% בארנונה על 100 מ\"ר. "
                    "בלי תעודת מפקד, משרת מילואים פעיל יכול לקבל עד 5%.")
            src = "arnona_cmd"
        else:
            body = "עם תעודת משרת מילואים פעיל: הנחה של עד 5% בארנונה."
            src = "arnona"
        out.append(_b(
            "arnona", "הנחה בארנונה", elig, body,
            "לא אוטומטי. מגישים בקשה למחלקת הארנונה בעירייה, עם חוזה השכירות או הקנייה ותעודת המילואים.",
            src,
            certified=certified,
            note_he="ההנחה לפי שיקול דעת העירייה, ויש עיריות שנותנות אותה גם למפרע."
            + (" צריך להיות רשום/ה כמחזיק/ה בנכס." if holder is None else ""),
        ))

    # ── eligibility loan top-up ──
    window = [r for k, r in reserve_years.items() if y - LOAN_YEARS < k <= y]
    days6 = sum(r.get("days_total") or 0 for r in window)
    combat = any(r.get("combat") for r in window)
    need = LOAN_DAYS_COMBAT if combat else LOAN_DAYS
    owns = extra.get("owns_home")
    if owns is not True and days6 > 0:
        out.append(_b(
            "loan", "הגדלת הלוואת הזכאות למשכנתא", (days6 >= need) if owns is False else None,
            f"למי שאין לו דירה: עד 10% יותר בהלוואת הזכאות של משרד הבינוי והשיכון, בריבית מוזלת. "
            f"צריך {need} ימי שירות ב-6 שנים רצופות{' (ללוחמים)' if combat else ''}; "
            f"לפי מה שמילאת יש {days6} ימים ב-{y - LOAN_YEARS + 1}-{y}.",
            "מבקשים בבנק למשכנתאות, עם אישור זכאות ותעודת משרת מילואים פעיל ל-6 שנים ממוקד המילואים.",
            "housing",
            note_he="יש בנקים שמפרסמים תנאי אחר (10 ימים בכל אחת מ-6 השנים האחרונות), אז כדאי לבדוק בבנק."
            + (" לא מילאת אם יש לך דירה." if owns is None else ""),
        ))

    # ── discounted housing priority ──
    o8 = [r.get("days_order8") for k, r in reserve_years.items() if HOUSING_FROM.year <= k <= HOUSING_TO.year]
    if any(d for d in o8) and owns is not True:
        total8 = sum(d or 0 for d in o8)
        out.append(_b(
            "housing", "עדיפות בהגרלות דירה בהנחה", (total8 >= HOUSING_ORDER8_DAYS) if owns is False else None,
            f"מי ששירת לפחות {HOUSING_ORDER8_DAYS} ימים בצו 8 בין 7.10.2023 ל-30.4.2026 מקבל עדיפות בהגרלות "
            f"דירה בהנחה (עד מחצית מהדירות). לפי מה שמילאת: {total8} ימי צו 8 ב-2023 עד 2026.",
            "העדיפות נבדקת בהרשמה להגרלה מול נתוני צה\"ל.",
            "housing",
            note_he="הימים כאן הם לפי שנה קלנדרית, ובמבחן נספרים רק ימים מ-7.10.2023 ועד 30.4.2026."
            + (" דירה בהנחה מיועדת לחסרי דירה, ולא מילאת אם יש לך דירה." if owns is None else ""),
        ))

    # ── spouse absence days ──
    cur = reserve_years.get(y) or {}
    kids = [k for k in _children(profile or {}) if 0 <= y - k["birth_date"].year <= 14]
    if (cur.get("days_total") or 0) >= SPOUSE_MIN_DAYS and kids:
        out.append(_b(
            "spouse_days", "ימי היעדרות בתשלום לבן/בת הזוג", None,
            "על שירות ב-2025, בן/בת זוג עם ילד עד גיל 14 קיבל/ה 2 עד 8 ימי היעדרות בתשלום מהעבודה, לפי מספר ימי המילואים, "
            "וצריך היה לנצל אותם עד סוף השנה.",
            "לבדוק במשאבי אנוש של בן/בת הזוג, עם פירוט ימי המילואים מאתר המילואים.",
            "spouse",
            note_he=f"לא מצאתי אישור שההטבה ממשיכה גם על ימי {y}, אז זה רק לבדיקה. אם כן, ימים כאלה בדרך כלל לא עוברים לשנה הבאה.",
        ))
    return out


def reminders(member: dict, benefits: list[dict], extra: dict | None, today: date) -> list[dict]:
    out = []
    status = (extra or {}).get("arnona_status", "not_started")
    for b in benefits:
        if b["code"] == "arnona" and b.get("certified") and b["eligible"] is not False and status == "not_started":
            out.append({
                "key": f"reserve_arnona:{today.year}:{member['id']}", "member_id": member["id"], "kind": "reserve",
                "title_he": "מילואים: הנחה בארנונה",
                "body_he": f"{b['body_he']} {b['how_he']} ההנחה לפי שיקול דעת העירייה.",
                "title_en": "Reserve duty: arnona discount",
                "body_en": "An active reservist certificate may give up to 5% off arnona (commanders up to 25% on 100 m²). "
                           "Apply to the municipality's arnona department; it's at the municipality's discretion.",
                "source_url": b["source_url"],
            })
    return out
