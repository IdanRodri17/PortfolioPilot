"""
Credit points engine + December tax checklist (V40). Pure Python.

Takes plain dicts and `today`, returns plain dicts. Deterministic, no DB, no
LLM: every number is computed here from app/finance/tax_rules.py.

What it does, per household member:
  - For each open tax year (the 6 closed years a refund can still be asked for,
    plus the current year), which credit items the member probably has:
    combat reserve days (points the year after service), a first degree,
    the 36 months after army discharge, section 46 donations. Children are
    listed as a "check" only (the rules depend on who gets the child
    allowance and changed in 2024; we don't compute them).
  - Each item has a status the member sets: unknown (default) / applied by the
    employer / claimed in a refund / received / not eligible. Items still
    "unknown" in a closed year are the money that may be missing.
  - A document list per year, to hand to the Tax Authority.
  - The December checklist: how much can still go in with a tax benefit
    before Dec 31 (donations, self-employed pension and study fund,
    investment provident fund room).

Everything is an estimate. Points only help when the member paid at least
that much tax in the year; the official simulator and a refund request are
the user's to run.
"""

from __future__ import annotations

from datetime import date

from app.finance import logic, tax_rules as R

CLAIM_STATUSES = ("unknown", "applied", "claimed", "received", "not_eligible")
ITEM_CODES = ("reserve", "degree", "soldier", "donations", "children")

ITEM_TITLES_HE = {
    "reserve": "מילואים כלוחם",
    "degree": "תואר ראשון",
    "soldier": "חייל/ת משוחרר/ת",
    "donations": "תרומות (סעיף 46)",
    "children": "ילדים",
}

DOCS_HE = {
    "reserve": "אישור צה\"ל על שירות כלוחם ומספר ימי המילואים בשנה הקודמת",
    "degree": "טופס 119 ואישור זכאות לתואר",
    "soldier": "תעודת הערכה או אישור על מהלך השירות הצבאי",
    "donations": "קבלות על תרומות למוסד עם אישור סעיף 46 (או שהתרומה מופיעה באזור האישי)",
    "children": "ספח תעודת זהות עם פרטי הילדים",
}
REFUND_DOCS_HE = [
    "טופס 106 מכל מעסיק באותה שנה",
    "בקשה להחזר מס באתר רשות המסים (טופס 135)",
]
CURRENT_DOC_HE = "טופס 101 מעודכן אצל המעסיק"


def _r(x: float | None, nd: int = 0) -> float | None:
    return None if x is None else round(x, nd)


def open_years(today: date) -> list[dict]:
    y = today.year
    out = [
        {"year": yr, "kind": "refund", "closes_on": date(yr + R.REFUND_YEARS_BACK, 12, 31)}
        for yr in range(y - R.REFUND_YEARS_BACK, y)
    ]
    out.append({"year": y, "kind": "current", "closes_on": None})
    return out


def point_value(year: int) -> tuple[int, bool]:
    v, exact = R.year_value(R.POINT_VALUE_ILS, year)
    return int(v), exact


# ─── items ───────────────────────────────────────────────────────────────────


def _item(code, year, points, value, exact, *, detail_he, needs_check=False, counted=True) -> dict:
    return {
        "code": code,
        "year": year,
        "title_he": ITEM_TITLES_HE[code],
        "points": _r(points, 2),
        "value_ils": _r(value),
        "exact": exact,
        "needs_check": needs_check,
        "counted": counted,  # False = shown for the user to check, not in the totals
        "detail_he": detail_he,
        "doc_he": DOCS_HE[code],
        "source": "reserve_points" if code == "reserve" else code,
    }


def reserve_days_for(service_year: int, reserve_years: dict, tax_years: dict) -> int | None:
    """Combat reserve days in service_year. The reserve centre row wins; the
    older tax-year field (V32) is the fallback."""
    ry = reserve_years.get(service_year)
    if ry is not None:
        return ry.get("days_total") if ry.get("combat") else 0
    return (tax_years.get(service_year) or {}).get("reserve_combat_days")


def reserve_item(tax_year: int, reserve_years: dict, tax_years: dict) -> dict | None:
    service = tax_year - 1
    days = reserve_days_for(service, reserve_years, tax_years)
    if not days:
        return None
    if service <= 2024:
        if days < 20:
            return None
        return _item(
            "reserve", tax_year, None, None, False,
            detail_he=f"{days} ימי מילואים כלוחם ב-{service}. הטבלה שבדקנו מתחילה בשירות של 2025, אז על {service} לא חישבנו נקודות: כדאי לבדוק מול רשות המסים.",
            needs_check=True, counted=False,
        )
    pts = logic.reserve_credit_points(service, days)
    if not pts:
        return None
    val, exact = point_value(tax_year)
    return _item(
        "reserve", tax_year, pts, pts * val, exact,
        detail_he=f"{days} ימי מילואים כלוחם ב-{service} נותנים {pts:g} נקודות בשנת המס {tax_year}.",
    )


def degree_years(profile: dict) -> tuple[list[int], bool]:
    """(tax years with the degree point, needs_check)."""
    c = profile.get("degree_completion_year")
    if not c:
        return [], False
    if c >= R.DEGREE_NEW_RULE_FROM:
        n = profile.get("degree_study_years")
        check = n is None
        n = min(max(n or 1, 1), R.DEGREE_MAX_YEARS)
        return [c + k for k in range(1, n + 1)], check
    if c >= R.DEGREE_OLD_RULE_FROM:
        return [c + (2 if profile.get("degree_deferred") else 1)], False
    return [], False


def degree_item(tax_year: int, profile: dict) -> dict | None:
    years, check = degree_years(profile)
    if tax_year not in years:
        return None
    c = profile["degree_completion_year"]
    val, exact = point_value(tax_year)
    if c >= R.DEGREE_NEW_RULE_FROM:
        detail = f"סיום תואר ב-{c}: נקודה אחת בכל שנה לפי שנות הלימוד, עד 3 שנים ({years[0]}-{years[-1]})."
        if check:
            detail += " לא מילאת כמה שנים למדת, אז חישבנו שנה אחת."
    else:
        detail = f"סיום תואר ב-{c}: נקודה אחת לשנה אחת, בשנה שאחרי הסיום או בזו שאחריה (לבחירתך)."
    return _item("degree", tax_year, 1.0, val, exact, detail_he=detail, needs_check=check)


def _month_index(d: date) -> int:
    return d.year * 12 + (d.month - 1)


def soldier_item(tax_year: int, profile: dict) -> dict | None:
    d = profile.get("discharge_date")
    if not d:
        return None
    start = _month_index(d) + 1  # the month after discharge
    end = start + R.SOLDIER_MONTHS  # exclusive
    lo, hi = max(start, tax_year * 12), min(end, tax_year * 12 + 12)
    months = hi - lo
    if months <= 0:
        return None
    m, sex = profile.get("service_months"), profile.get("sex")
    if m is not None and m < 12:
        return _item(
            "soldier", tax_year, None, None, False,
            detail_he=f"שירות של {m} חודשים: לא בדקנו את הכלל לשירות קצר, כדאי לבדוק מול רשות המסים.",
            needs_check=True, counted=False,
        )
    full = R.SOLDIER_FULL_SERVICE_MONTHS.get(sex or "m")
    per_year = 2.0 if (m is None or m >= full) else 1.0
    pts = per_year * months / 12
    val, exact = point_value(tax_year)
    detail = f"{months} חודשים בשנה הזו מתוך 36 החודשים שאחרי השחרור, {per_year:g} נקודות לשנה."
    check = m is None or sex is None
    if m is None:
        detail += " לא מילאת כמה חודשים שירתת, אז חישבנו שירות מלא."
    elif sex is None and m == 22:
        detail += " שירות של 22 חודשים: אצל נשים זה שירות מלא, אצל גברים לא. מלא/י מין בפרופיל."
    return _item("soldier", tax_year, pts, pts * val, exact, detail_he=detail, needs_check=check)


def donation_credit(year: int, donations: float | None, taxable_income: float | None = None) -> dict:
    minimum, exact = R.year_value(R.DONATION_MIN_ILS, year)
    d = donations or 0.0
    if d < minimum:
        return {"credit_ils": 0.0, "minimum_ils": minimum, "below_minimum": True, "capped": False, "exact": exact}
    base, capped = d, False
    if taxable_income:
        cap = R.DONATION_INCOME_CAP * taxable_income
        if d > cap:
            base, capped = cap, True
    return {
        "credit_ils": round(R.DONATION_RATE * base),
        "minimum_ils": minimum,
        "below_minimum": False,
        "capped": capped,
        "exact": exact,
    }


def donation_item(tax_year: int, cy: dict | None) -> dict | None:
    d = (cy or {}).get("donations_ils")
    if not d:
        return None
    c = donation_credit(tax_year, d, (cy or {}).get("taxable_income_ils"))
    if c["below_minimum"]:
        return _item(
            "donations", tax_year, None, 0, c["exact"],
            detail_he=f"תרמת {d:,.0f} ₪, מתחת לסף של {c['minimum_ils']:,} ₪ לשנה, אז אין זיכוי.",
            counted=False,
        )
    detail = f"35% מ-{d:,.0f} ₪ תרומות."
    if c["capped"]:
        detail += " הסכום עבר 30% מההכנסה החייבת שמילאת, אז חישבנו רק עד התקרה."
    return _item("donations", tax_year, None, c["credit_ils"], c["exact"], detail_he=detail)


def _age_in(year: int, birth: date) -> int:
    return year - birth.year


def children_item(tax_year: int, profile: dict) -> dict | None:
    kids = [k for k in _children(profile) if 0 <= _age_in(tax_year, k["birth_date"]) <= 17]
    if not kids:
        return None
    ages = ", ".join(str(_age_in(tax_year, k["birth_date"])) for k in kids)
    return _item(
        "children", tax_year, None, None, False,
        detail_he=f"ילדים בגילים {ages} בשנה הזו. נקודות לילדים תלויות בגיל, במי שמקבל את קצבת הילדים ובשנה (הכללים השתנו ב-2024), אז לא חישבנו אותן: כדאי לוודא שהן מופיעות בתלוש.",
        needs_check=True, counted=False,
    )


def _children(profile: dict) -> list[dict]:
    out = []
    for k in profile.get("children") or []:
        b = k.get("birth_date")
        if isinstance(b, str):
            try:
                b = date.fromisoformat(b)
            except ValueError:
                continue
        if isinstance(b, date):
            out.append({"name": k.get("name"), "birth_date": b})
    return out


# ─── per member ──────────────────────────────────────────────────────────────


def member_credits(
    member: dict,
    profile: dict | None,
    credit_years: dict[int, dict],
    reserve_years: dict[int, dict],
    tax_years: dict[int, dict],
    today: date,
) -> dict:
    """All open years for one member. credit_years / reserve_years / tax_years
    are keyed by year (reserve_years by SERVICE year)."""
    profile = profile or {}
    years_out = []
    for oy in open_years(today):
        y = oy["year"]
        cy = credit_years.get(y) or {}
        claims = cy.get("claims") or {}
        items = [
            it
            for it in (
                reserve_item(y, reserve_years, tax_years),
                degree_item(y, profile),
                soldier_item(y, profile),
                donation_item(y, cy),
                children_item(y, profile),
            )
            if it is not None
        ]
        for it in items:
            st = claims.get(it["code"], "unknown")
            it["status"] = st if st in CLAIM_STATUSES else "unknown"
            it["missing"] = bool(
                it["counted"] and (it["value_ils"] or 0) > 0 and it["status"] == "unknown"
            )
        counted = [it for it in items if it["counted"]]
        missing = [it for it in items if it["missing"]]
        docs = [DOCS_HE[it["code"]] for it in items if it["missing"] or it["needs_check"]]
        if oy["kind"] == "refund" and missing:
            docs += REFUND_DOCS_HE
        elif oy["kind"] == "current" and missing:
            docs.append(CURRENT_DOC_HE)
        val, val_exact = point_value(y)
        years_out.append(
            {
                "year": y,
                "kind": oy["kind"],
                "closes_on": oy["closes_on"],
                "point_value_ils": val,
                "point_value_exact": val_exact,
                "items": items,
                "points_total": round(sum(it["points"] or 0 for it in counted), 2),
                "value_total_ils": round(sum(it["value_ils"] or 0 for it in counted)),
                "missing_value_ils": round(sum(it["value_ils"] or 0 for it in missing)),
                "docs_he": list(dict.fromkeys(docs)),
            }
        )
    refund_missing = sum(y["missing_value_ils"] for y in years_out if y["kind"] == "refund")
    current = years_out[-1]
    hints = []
    if not profile:
        hints.append("מלא/י פרופיל מס (תואר, שחרור מהצבא, ילדים) כדי שנבדוק נקודות זיכוי.")
    if not reserve_years and not any((t or {}).get("reserve_combat_days") for t in tax_years.values()):
        hints.append("אם עשית מילואים כלוחם, הוסף/י את הימים במרכז המילואים.")
    return {
        "member_id": member["id"],
        "display_name": member["display_name"],
        "years": years_out,
        "refund_missing_ils": refund_missing,
        "current_year_value_ils": current["value_total_ils"],
        "current_year_unconfirmed_ils": current["missing_value_ils"],
        "hints_he": hints,
    }


# ─── December checklist ──────────────────────────────────────────────────────


def december_checklist(today: date, profile: dict | None, cy: dict | None) -> dict:
    """What can still go in with a tax benefit before Dec 31 of this year."""
    y = today.year
    profile, cy = profile or {}, cy or {}
    deadline = date(y, 12, 31)
    c, exact = R.ceilings_for(y)
    items: list[dict] = []

    don = cy.get("donations_ils") or 0.0
    dc = donation_credit(y, don, cy.get("taxable_income_ils"))
    if dc["below_minimum"]:
        need = dc["minimum_ils"] - don
        detail = (
            f"עד עכשיו {don:,.0f} ₪. מתחת ל-{dc['minimum_ils']:,} ₪ בשנה אין זיכוי בכלל, "
            f"אז עוד {need:,.0f} ₪ עד סוף השנה פותחים זיכוי של 35% על כל הסכום."
        )
    else:
        detail = f"עד עכשיו {don:,.0f} ₪, זיכוי של כ-{dc['credit_ils']:,} ₪. כל 100 ₪ נוספים למוסד עם סעיף 46 מחזירים 35 ₪."
        if dc["capped"]:
            detail = f"התרומות עברו 30% מההכנסה החייבת שמילאת, אז תרומה נוספת השנה כבר לא נותנת זיכוי (אפשר להעביר עודף ל-3 השנים הבאות)."
    items.append({
        "code": "donations", "title_he": "תרומות", "room_ils": None,
        "benefit_ils": dc["credit_ils"], "detail_he": detail, "exact": dc["exact"],
        "source": "donations",
    })

    if profile.get("self_employed"):
        income = cy.get("business_income_ils")
        dep = cy.get("pension_self_deposits_ils") or 0.0
        if income:
            base = min(income, c["pension_self_income_cap"])
            cap = min(c["pension_self_pct"] * base, c["pension_self_max"])
            room = max(0.0, cap - dep)
            credit_part = min(c["pension_credit_pct"] * base, c["pension_credit_max"])
            items.append({
                "code": "pension_self", "title_he": "פנסיה לעצמאי (סעיפים 45א ו-47)",
                "room_ils": round(room), "benefit_ils": None,
                "detail_he": (
                    f"תקרת ההטבה לפי הכנסה של {income:,.0f} ₪ היא כ-{cap:,.0f} ₪ בשנה, והפקדת {dep:,.0f} ₪. "
                    f"עד כ-{credit_part:,.0f} ₪ מההפקדות (5.5% מההכנסה) נותנים זיכוי של 35%, והשאר עד התקרה (11%) ניכוי מההכנסה. "
                    "כמה זה חוסך בפועל תלוי במדרגת המס שלך, לבדוק עם רואה החשבון."
                ),
                "exact": exact, "source": "ceilings",
            })
            hdep = cy.get("hishtalmut_self_deposits_ils") or 0.0
            hbase = min(income, c["hishtalmut_income_cap"])
            hcap = min(c["hishtalmut_pct"] * hbase, c["hishtalmut_max"])
            items.append({
                "code": "hishtalmut_self", "title_he": "קרן השתלמות לעצמאי",
                "room_ils": round(max(0.0, hcap - hdep)), "benefit_ils": None,
                "detail_he": (
                    f"ניכוי מההכנסה על הפקדה עד כ-{hcap:,.0f} ₪ (4.5% מההכנסה, עד {c['hishtalmut_max']:,} ₪), והפקדת {hdep:,.0f} ₪. "
                    f"רווחים פטורים ממס על הפקדות עד {c['hishtalmut_gains_exempt_max']:,} ₪ בשנה."
                ),
                "exact": exact, "source": "ceilings",
            })
        else:
            items.append({
                "code": "pension_self", "title_he": "פנסיה וקרן השתלמות לעצמאי",
                "room_ils": None, "benefit_ils": None,
                "detail_he": "מלא/י הערכה של ההכנסה מהעסק השנה כדי לחשב כמה עוד אפשר להפקיד בהטבת מס.",
                "exact": exact, "source": "ceilings",
            })
    else:
        items.append({
            "code": "employee_45a", "title_he": "הפקדה עצמאית לפנסיה (שכיר/ה)",
            "room_ils": None, "benefit_ils": None,
            "detail_he": (
                "ההפקדות דרך המעסיק כבר מקבלות את ההטבה בתלוש. הפקדה עצמאית נוספת נותנת זיכוי של 35% "
                f"(עד {c['employee_45a_monthly']:,} ₪ בחודש) רק כשיש שכר שלא מבוטח בפנסיה דרך המעסיק. "
                "לבדוק מול הקופה או רואה חשבון לפני שמפקידים."
            ),
            "exact": exact, "source": "ceilings",
        })

    gdep = cy.get("gemel_invest_deposits_ils") or 0.0
    items.append({
        "code": "gemel_invest", "title_he": "קופת גמל להשקעה",
        "room_ils": round(max(0.0, c["gemel_invest_max"] - gdep)), "benefit_ils": None,
        "detail_he": (
            f"תקרה של {c['gemel_invest_max']:,} ₪ בשנה לכל תעודת זהות, והפקדת {gdep:,.0f} ₪. "
            "אין הטבת מס על ההפקדה עצמה: היתרון הוא פטור ממס רווחי הון אם מושכים כקצבה מגיל 60. "
            "מקום שלא נוצל השנה לא עובר לשנה הבאה."
        ),
        "exact": exact, "source": "ceilings",
    })
    return {
        "year": y,
        "deadline": deadline,
        "days_left": (deadline - today).days,
        "ceilings_exact": exact,
        "items": items,
        "note_he": "כדאי להפקיד כמה ימי עסקים לפני 31/12, כי הקופה צריכה לקלוט את הכסף בשנת המס. לבדוק את המועד מול הקופה.",
    }


# ─── reminders (merged into the V32 reminder job) ────────────────────────────


def credit_reminders(
    member: dict,
    credits: dict,
    december: dict | None,
    has_current_data: bool,
    today: date,
) -> list[dict]:
    out: list[dict] = []
    y, mid, name = today.year, member["id"], member["display_name"]
    if today.month >= 5 and credits["refund_missing_ils"] >= 500:
        q = (today.month - 1) // 3 + 1
        yrs = [x for x in credits["years"] if x["kind"] == "refund" and x["missing_value_ils"] > 0]
        parts = ", ".join(f"{x['year']}: כ-{x['missing_value_ils']:,} ₪" for x in yrs)
        body = (
            f"לפי מה שמילאת, ייתכן ש{name} לא קיבל/ה נקודות זיכוי בשנים שכבר נסגרו ({parts}). "
            f"סה\"כ כ-{credits['refund_missing_ils']:,} ₪, הערכה בלבד: נקודות עוזרות רק אם שולם מספיק מס באותה שנה. "
            "את בקשת ההחזר מגישים באתר רשות המסים, ורשימת המסמכים לכל שנה מחכה באפליקציה."
        )
        if today.month >= 11 and any(x["year"] == y - 6 for x in yrs):
            body += f" שנת {y - 6} נסגרת ב-31/12/{y}."
        out.append(logic._rem(
            f"credit_points:{y}-Q{q}:{mid}", mid, "נקודות זיכוי שאולי לא נוצלו", body,
            "Credit points you may have missed",
            f"{name} may have unclaimed credit points in closed tax years, about ₪{credits['refund_missing_ils']:,} (estimate). Details and documents are in the app.",
            "tax",
        ))
    if december and today.month == 12 and has_current_data:
        open_items = [i for i in december["items"] if (i.get("room_ils") or 0) > 0 or i["code"] == "donations"]
        if open_items:
            out.append(logic._rem(
                f"dec_checklist:{y}:{mid}", mid, "צ'קליסט מס לסוף השנה",
                f"עד 31/12/{y} נשארו {december['days_left']} ימים. אפשר לבדוק באפליקציה כמה עוד אפשר להפקיד או לתרום השנה בהטבת מס.",
                "Year-end tax checklist",
                f"{december['days_left']} days left until Dec 31 {y}. The app shows what can still go in with a tax benefit this year.",
                "tax",
            ))
    return out
