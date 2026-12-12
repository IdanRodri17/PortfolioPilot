"""
Money calendar (V42). Pure Python.

The fixed dates in an Israeli household's money year, checked against the
official pages on 12/12/2026 (see SOURCES). Each event can also become a
reminder: from `lead_days` before its date until `grace_days` after it.

Some dates are shown in the calendar only (remind=False) because another rule
already sends that reminder with the household's own numbers (form 101 in
logic.compute_reminders, the December checklist in credit_points).

An event can depend on what the household has: pension accounts, child
savings, reserve service in the year. `ctx` carries those flags, so a family
without children never hears about the child savings report.
"""

from __future__ import annotations

from datetime import date, timedelta

CHECKED_ON = date(2026, 12, 12)

SOURCES = {
    "year_end": "https://www.kolzchut.org.il/he/מדריך_מיצוי_זכויות_לקראת_סוף_השנה_האזרחית",
    "bank_statement": "https://boi.org.il/information/bank-paymnts/financial-education/campaigns/account_deposite/",
    "child_savings": "https://www.btl.gov.il/benefits/children/HisahoLayeled/Pages/sum.aspx",
    "pension_reports": "https://www.kolzchut.org.il/he/דו\"חות_רבעוניים_ושנתיים_של_קרן_הפנסיה",
    "reserve_household": "https://www.kolzchut.org.il/he/מענק_כלכלת_הבית_למשרתי_מילואים_פעילים",
}


def _last_day_of_feb(y: int) -> date:
    return date(y, 3, 1) - timedelta(days=1)


def _events_for_year(y: int, ctx: dict) -> list[dict]:
    """Every event dated in calendar year `y` that applies to this household."""
    out: list[dict] = []

    def add(code, when, title_he, body_he, title_en, body_en, source, *, remind=True, lead=0, grace=14, kind="calendar"):
        out.append({
            "code": code, "date": when, "title_he": title_he, "body_he": body_he,
            "title_en": title_en, "body_en": body_en, "source_url": SOURCES[source],
            "remind": remind, "lead_days": lead, "grace_days": grace, "kind": kind,
        })

    add(
        "form101", date(y, 1, 31),
        "טופס 101 לשנה החדשה",
        "בתחילת השנה ממלאים טופס 101 אצל כל מעסיק. מי ששירת במילואים מצרף את אישור צה\"ל לנקודות הזיכוי.",
        "Form 101 for the new year",
        "Fill in form 101 with every employer at the start of the year; reservists attach the IDF confirmation for credit points.",
        "year_end", remind=False, kind="tax",
    )
    add(
        "bank_statement", _last_day_of_feb(y),
        "תעודת הזהות הבנקאית השנתית",
        "הבנקים שולחים ב-28/2 סיכום שנתי של החשבון: עמלות, ריביות, הכנסות והוצאות. שווה לעבור על העמלות שנגבו ולבדוק אם המסלול עדיין מתאים.",
        "Annual bank account statement",
        "Banks send a yearly account summary on Feb 28: fees, interest, income and spending. Worth checking the fees you paid.",
        "bank_statement", grace=21, kind="bank",
    )
    if ctx.get("has_child_savings"):
        add(
            "child_savings_report", date(y, 3, 1),
            "דוח שנתי של חיסכון לכל ילד",
            "עד 1/3 הקופה או הבנק שולחים דוח על החיסכון של כל ילד. כדאי לבדוק את היתרה ואת המסלול, ולעדכן באפליקציה.",
            "Child savings yearly report",
            "By March 1 the fund or bank sends each child's savings report. Check the balance and the track, and update the app.",
            "child_savings", grace=21, kind="savings",
        )
    if ctx.get("has_pension"):
        add(
            "pension_annual_report", date(y, 3, 31),
            "הדוח השנתי של הפנסיה",
            f"עד 31/3 הקופות שולחות דוח שנתי על {y - 1}. כדאי לבדוק שכל הפקדות המעסיק מופיעות בו: "
            "סכום שהמעסיק העביר ולא מופיע בדוח נחשב כאילו לא הועבר (בלי חיסכון, בלי זיכוי מס ובלי כיסוי). "
            "אחרי זה כדאי להעלות דוח מסלקה חדש.",
            "Pension annual report",
            f"By March 31 funds send the {y - 1} annual report. Check every employer deposit is in it: a deposit missing from the report counts as never made.",
            "pension_reports", grace=30, kind="savings",
        )
        for when, q in ((_last_day_of_feb(y), 4), (date(y, 5, 31), 1), (date(y, 8, 31), 2), (date(y, 11, 30), 3)):
            qy = y - 1 if q == 4 else y
            add(
                f"pension_quarterly_q{q}", when,
                f"דוח רבעוני של הפנסיה (רבעון {q}/{qy})",
                "הדוח הרבעוני מגיע עד חודשיים מסוף הרבעון. מספיק לוודא שההפקדות נכנסו.",
                f"Pension quarterly report (Q{q} {qy})",
                "The quarterly report arrives within two months of the quarter's end. Check the deposits went in.",
                "pension_reports", remind=False, kind="savings",
            )
    if y in (ctx.get("reserve_years") or set()):
        add(
            "reserve_household_sep", date(y, 9, 30),
            "מענק כלכלת הבית (מילואים)",
            "מי שצה\"ל הכיר בו כמשרת מילואים פעיל עד מאי אמור לקבל את מענק כלכלת הבית עד סוף ספטמבר, ישר לחשבון שרשום בצה\"ל. "
            "אם לא הגיע, כדאי לבדוק שהפרטים בצה\"ל מעודכנים.",
            "Reservist household grant",
            "Reservists recognised as active by May should get the household grant by the end of September, straight to the bank account the IDF has.",
            "reserve_household", grace=14, kind="reserve",
        )
        add(
            "reserve_household_dec", date(y, 12, 31),
            "מענק כלכלת הבית (מילואים), סבב שני",
            "מי שנכנס לדוח הזכאות של נובמבר אמור לקבל את המענק עד סוף דצמבר. אם לא הגיע בספטמבר ולא בדצמבר, כדאי לפנות לצה\"ל.",
            "Reservist household grant, second round",
            "Reservists in the November eligibility report should get the grant by the end of December.",
            "reserve_household", grace=14, kind="reserve",
        )
    add(
        "tax_year_end", date(y, 12, 31),
        "סוף שנת המס: מה נסגר ב-31/12",
        f"ב-31/12/{y} נסגרים: בקשת החזר מס על {y - 6}, החזר דמי ביטוח לאומי על {y - 7} ותיקון הדוח של {y - 5}. "
        "גם הפקדות לפנסיה ולהשתלמות של עצמאים ותרומות נספרות בהטבת מס רק אם נכנסו עד סוף השנה.",
        "Tax year end: what closes on Dec 31",
        f"On Dec 31 {y}: the {y - 6} tax refund window, the {y - 7} Bituach Leumi refund window and amendments to the {y - 5} return close. "
        "Self-employed pension and study fund deposits and donations only count for this year if made by Dec 31.",
        "year_end", lead=30, grace=0, kind="tax",
    )
    return out


def events_between(start: date, end: date, ctx: dict | None = None) -> list[dict]:
    """Events dated start..end (inclusive), sorted by date."""
    ctx = ctx or {}
    out = [
        e
        for y in range(start.year, end.year + 1)
        for e in _events_for_year(y, ctx)
        if start <= e["date"] <= end
    ]
    return sorted(out, key=lambda e: (e["date"], e["code"]))


def calendar_reminders(today: date, ctx: dict | None = None) -> list[dict]:
    """The events whose reminder window contains today, as reminder dicts
    (same shape as app.finance.logic._rem, plus due_date and source_url)."""
    out = []
    for e in events_between(today - timedelta(days=60), today + timedelta(days=60), ctx):
        if not e["remind"]:
            continue
        if e["date"] - timedelta(days=e["lead_days"]) <= today <= e["date"] + timedelta(days=e["grace_days"]):
            out.append({
                "key": f"cal:{e['code']}:{e['date'].isoformat()}",
                "member_id": None,
                "kind": e["kind"],
                "title_he": e["title_he"], "body_he": e["body_he"],
                "title_en": e["title_en"], "body_en": e["body_en"],
                # An event with lead time is a deadline; one without is "it should have arrived".
                "due_date": e["date"] if e["lead_days"] else None,
                "source_url": e["source_url"],
            })
    return out
