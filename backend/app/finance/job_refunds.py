"""
V45: refunds worth checking after a job change or with two employers.

Pure functions, no DB. Two separate refunds, because Income Tax and National
Insurance (ביטוח לאומי) do not talk to each other here:

Income tax (form 135). The reasons a year may have overpaid tax already live
in app.finance.logic.refund_reasons (two employers without coordination, a job
change, months without work, reserve credit points). This module adds what to
do about them: which years are still open (6 years back), when each closes,
and the documents the online refund request asks for.

National Insurance. With two employers or more, each one deducts as if it
were the only one, so National Insurance and health insurance can be
over-deducted when the main employer's salary is low or the total passes the
maximum income. The refund is NOT automatic and goes 7 years back. Checked on
Kol Zchut on 12/12/2026: for 2026 the main-employer line is 7,703 ₪ a month and
the maximum is 51,910 ₪ a month; requests for 2019 can be filed only until the
end of 2026. Only the 2026 figures are stored; for other years the card says
the lines change every year instead of guessing them.

Everything here is "worth checking", never a promise of money.
"""

from __future__ import annotations

from datetime import date

from app.finance import logic

TAX_YEARS_BACK = 6
BL_YEARS_BACK = 7
CLOSED = {"filed", "received", "not_needed"}
STATUSES = ("not_started", "filed", "received", "not_needed")

# year -> (main employer below this, or all employers above this), monthly ₪
BL_LIMITS: dict[int, tuple[int, int]] = {2026: (7703, 51910)}

SOURCES = {
    "bl": "https://www.kolzchut.org.il/he/%D7%94%D7%97%D7%96%D7%A8_%D7%93%D7%9E%D7%99_%D7%91%D7%99%D7%98%D7%95%D7%97_%D7%9C%D7%90%D7%95%D7%9E%D7%99_%D7%9C%D7%A9%D7%9B%D7%99%D7%A8%D7%99%D7%9D",
    "tax135": "https://www.gov.il/he/service/itc135",
}

DOC_KEYS = ("f106", "bank", "pension_life", "bl_benefits", "idf_reserve")


def nis(n: float) -> str:
    return f"{round(n):,} ₪"


def has_two_employers(ty: dict | None, jr: dict | None) -> bool:
    if ((ty or {}).get("employers_count") or 0) >= 2:
        return True
    main, total = (jr or {}).get("main_monthly_ils"), (jr or {}).get("total_monthly_ils")
    return bool(main and total and total > main * 1.02)


def tax_docs(year: int, ty: dict | None, prev_ty: dict | None, jr: dict | None) -> list[dict]:
    """The form 135 document list for this year, with what's already in hand."""
    ty, done = ty or {}, set((jr or {}).get("docs") or [])
    n = ty.get("employers_count") or 0
    out = [
        {
            "key": "f106",
            "label_he": f"טופס 106 מכל מעסיק ({n})" if n >= 2 else "טופס 106 מכל מעסיק שעבדת אצלו בשנה",
            "done": "f106" in done or bool(ty.get("forms_106_received")),
        },
    ]
    if (ty.get("months_without_work") or 0) > 0:
        out.append({"key": "bl_benefits", "label_he": "אישור שנתי מביטוח לאומי על דמי האבטלה ששולמו, אם קיבלת", "done": False})
    if logic.reserve_credit_points(year - 1, (prev_ty or {}).get("reserve_combat_days")):
        out.append({"key": "idf_reserve", "label_he": "אישור צה\"ל על ימי המילואים", "done": False})
    out += [
        {"key": "pension_life", "label_he": "אישורים על תשלומים לקופות גמל ולביטוח חיים, אם שילמת באופן פרטי", "done": False},
        {"key": "bank", "label_he": "צילום צ'ק או אישור על ניהול חשבון בנק", "done": False},
    ]
    for d in out[1:]:
        d["done"] = d["key"] in done
    return out


def tax_item(year: int, ty: dict | None, prev_ty: dict | None, jr: dict | None) -> dict | None:
    he, _ = logic.refund_reasons(year, ty, prev_ty)
    if not he:
        return None
    return {
        "reasons_he": he,
        "status": (ty or {}).get("refund_status", "not_started"),
        "closes_on": date(year + TAX_YEARS_BACK, 12, 31),
        "docs": tax_docs(year, ty, prev_ty, jr),
        "source_url": SOURCES["tax135"],
    }


def bl_verdict(year: int, jr: dict | None) -> tuple[str, str]:
    """('likely' | 'unlikely' | 'check', Hebrew line)."""
    limits = BL_LIMITS.get(year)
    main, total = (jr or {}).get("main_monthly_ils"), (jr or {}).get("total_monthly_ils")
    if limits:
        low, cap = limits
        if main is not None and main < low:
            return "likely", (
                f"השכר אצל המעסיק העיקרי ({nis(main)} בחודש) נמוך מ-{nis(low)}, "
                "אז ייתכן שנוכו דמי ביטוח לאומי וביטוח בריאות ביותר מדי."
            )
        if total is not None and total > cap:
            return "likely", (
                f"סך השכר מכל המעסיקים ({nis(total)} בחודש) גבוה מהתקרה ({nis(cap)}), "
                "אז ייתכן שנוכו דמי ביטוח גם על הכנסה מעל התקרה."
            )
        if main is not None and total is not None:
            return "unlikely", f"לפי הסכומים שמילאת, ב-{year} כנראה אין החזר מביטוח לאומי."
        return "check", (
            f"ב-{year} היו שני מעסיקים או יותר. אם השכר אצל המעסיק העיקרי נמוך מ-{nis(low)} בחודש, "
            f"או שסך השכר גבוה מ-{nis(cap)} בחודש, ייתכן שנוכו דמי ביטוח לאומי ביותר מדי. "
            "אפשר למלא את שני הסכומים כדי לדעת."
        )
    return "check", (
        f"ב-{year} היו שני מעסיקים או יותר. אם השכר אצל המעסיק העיקרי היה נמוך, או שסך השכר עבר את התקרה, "
        "ייתכן שנוכו דמי ביטוח לאומי ביותר מדי. הגבולות מתעדכנים כל שנה, ולכן כדאי לבדוק מול ביטוח לאומי."
    )


def bl_item(year: int, ty: dict | None, jr: dict | None) -> dict | None:
    if not has_two_employers(ty, jr):
        return None
    verdict, line = bl_verdict(year, jr)
    return {
        "verdict": verdict,
        "body_he": line,
        "how_he": (
            "ההחזר לא אוטומטי. מגישים בקשה מקוונת לשנים קודמות באתר ביטוח לאומי, והחישוב נעשה לפי הדיווח "
            "של המעסיקים. אם המעסיקים לא דיווחו, מצרפים טופס 106 מכל מעסיק."
        ),
        "status": (jr or {}).get("bl_status", "not_started"),
        "closes_on": date(year + BL_YEARS_BACK, 12, 31),
        "limits": list(BL_LIMITS[year]) if year in BL_LIMITS else None,
        "main_monthly_ils": (jr or {}).get("main_monthly_ils"),
        "total_monthly_ils": (jr or {}).get("total_monthly_ils"),
        "source_url": SOURCES["bl"],
    }


def current_year_item(year: int, ty: dict | None, jr: dict | None) -> dict | None:
    """This year: ask for the right deduction now, so there's nothing to claim back later."""
    if not has_two_employers(ty, jr):
        return None
    verdict, line = bl_verdict(year, jr)
    if verdict == "unlikely":
        return None
    main = (jr or {}).get("main_monthly_ils")
    limits = BL_LIMITS.get(year)
    how = (
        "כשהשכר אצל המעסיק העיקרי נמוך, המעסיק (או משלם הפנסיה) מגיש את בקשת התיאום לביטוח לאומי. "
        "כשסך השכר גבוה מהתקרה, ממלאים בקשה לתיאום הכנסות גבוהות ומצרפים טופס 100 מכל מקור הכנסה ואישור בנק."
    )
    if verdict == "likely" and limits and main is not None and main < limits[0]:
        how = "המעסיק העיקרי (או משלם הפנסיה) מגיש את בקשת התיאום לביטוח לאומי, אז כדאי לבקש ממנו."
    elif verdict == "likely":
        how = "ממלאים בקשה לתיאום הכנסות גבוהות ומצרפים טופס 100 מכל מקור הכנסה ואישור בנק."
    return {
        "verdict": verdict,
        "body_he": line + " תיאום מס ברשות המסים לא מחליף תיאום בביטוח לאומי.",
        "how_he": how,
        "source_url": SOURCES["bl"],
    }


def member_view(member: dict, tys: dict[int, dict], jrs: dict[int, dict], today: date) -> dict:
    y = today.year
    years = []
    for year in range(y - 1, y - BL_YEARS_BACK - 1, -1):
        ty, jr = tys.get(year), jrs.get(year)
        tax = tax_item(year, ty, tys.get(year - 1), jr) if year >= y - TAX_YEARS_BACK else None
        bl = bl_item(year, ty, jr)
        if tax or bl:
            years.append({"year": year, "tax": tax, "bl": bl})
    return {
        "member_id": member["id"],
        "display_name": member["display_name"],
        "years": years,
        "current": current_year_item(y, tys.get(y), jrs.get(y)),
    }


def _rem(key, mid, title_he, body_he, title_en, body_en, url) -> dict:
    return {
        "key": key, "member_id": mid, "kind": "tax",
        "title_he": title_he, "body_he": body_he, "title_en": title_en, "body_en": body_en,
        "source_url": url,
    }


def reminders(view: dict, today: date) -> list[dict]:
    """National Insurance side only; the income-tax refund reminders stay in logic.compute_reminders."""
    y, mid, name = today.year, view["member_id"], view["display_name"]
    out = []
    open_bl = [
        r["year"] for r in view["years"]
        if r["bl"] and r["bl"]["status"] not in CLOSED and r["bl"]["verdict"] != "unlikely"
        # last year's employer reports are filed in the spring
        and not (r["year"] == y - 1 and today.month < 4)
    ]
    if open_bl:
        yrs = sorted(open_bl)
        label = ", ".join(str(x) for x in yrs)
        out.append(_rem(
            f"bl_refund:{y}:{mid}:{'-'.join(str(x) for x in yrs)}", mid,
            "החזר מביטוח לאומי: כדאי לבדוק",
            f"ל{name} היו שני מעסיקים או יותר ב-{label}. במצב כזה ייתכן שנוכו דמי ביטוח לאומי וביטוח בריאות ביותר מדי. "
            "ההחזר לא אוטומטי: מגישים בקשה מקוונת באתר ביטוח לאומי, עד 7 שנים אחורה.",
            "National Insurance refund: worth checking",
            f"{name} had two or more employers in {label}. National Insurance and health insurance may have been over-deducted. "
            "The refund isn't automatic: file the online request on the National Insurance site, up to 7 years back.",
            SOURCES["bl"],
        ))
    old = y - BL_YEARS_BACK
    if today.month >= 11 and old in open_bl:
        out.append(_rem(
            f"bl_deadline:{old}:{mid}", mid,
            f"מועד אחרון להחזר מביטוח לאומי על {old}",
            f"בקשה להחזר דמי ביטוח לאומי על {old} אפשר להגיש רק עד 31/12/{y}. ל{name} היו שני מעסיקים או יותר באותה שנה, אז כדאי לבדוק עכשיו.",
            f"Last chance: National Insurance refund for {old}",
            f"A National Insurance refund request for {old} can be filed only until Dec 31 {y}. {name} had two or more employers that year, so check now.",
            SOURCES["bl"],
        ))
    cur = view["current"]
    if cur and cur["verdict"] == "likely":
        out.append(_rem(
            f"bl_coord:{y}:{mid}", mid,
            "תיאום בביטוח לאומי",
            f"ל{name} יש השנה שני מעסיקים או יותר. {cur['body_he']} {cur['how_he']}",
            "National Insurance coordination",
            f"{name} has two or more employers this year, and the amounts point to over-deduction. "
            "Coordinating with Income Tax doesn't replace coordinating with National Insurance.",
            SOURCES["bl"],
        ))
    return out
