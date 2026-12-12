"""Child savings ("חיסכון לכל ילד"): forecast to 18 and 21, choices, alerts. Pure.

The rules (Bituach Leumi, checked 12.12.2026):
  - The state deposits 58 ₪ a month for every child who gets child allowance,
    until the child turns 18. Parents can add another 58 ₪ a month out of the
    child allowance ("תוספת הורים"), which doubles the deposit.
  - Children born from 1.1.2017: 291 ₪ grant at 3 and 291 ₪ at bar/bat mitzvah
    (13 for boys, 12 for girls), and 582 ₪ at 21 if nothing was withdrawn.
  - Children born up to 31.12.2016: 582 ₪ at 18, and another 582 ₪ at 21 if
    nothing was withdrawn.
  - Withdrawal from 18 (with a parent's approval), from 21 any time without it.
    Capital gains tax is taken from what's withdrawn; money kept in a provident
    fund until retirement can be taken as a tax-free annuity.
  - Bituach Leumi pays the management fees until 21; after that they come out
    of the savings.
  - A provident fund (קופת גמל) can switch track or fund any time. A bank
    saving can't move to another bank; its track changes only on 5-year exit
    points (if that track was chosen). You can stop it and open a provident
    fund for the future deposits at any time.

Sources: https://www.btl.gov.il/benefits/children/HisahoLayeled/Pages/sum.aspx,
.../MeshihaHisahon.aspx, .../mavar.aspx

Everything here is an estimate: the yearly return per track is an assumption
(nominal, before inflation, before capital gains tax), and the amounts are the
2026 amounts kept flat. Update RULES once a year.
"""

from __future__ import annotations

from datetime import date

RULES = {
    "as_of": "2026-12-12",
    "state_monthly_ils": 58.0,
    "parent_topup_ils": 58.0,
    "grant_age3_ils": 291.0,  # born from 2017
    "grant_mitzvah_ils": 291.0,  # born from 2017; boys 13, girls 12
    "grant_18_ils": 582.0,  # born up to 2016 only
    "grant_21_ils": 582.0,  # only if nothing was withdrawn before 21
    "new_rules_born_from": "2017-01-01",
    "program_start": "2017-01-01",
    "sources": [
        "https://www.btl.gov.il/benefits/children/HisahoLayeled/Pages/sum.aspx",
        "https://www.btl.gov.il/benefits/children/HisahoLayeled/Pages/MeshihaHisahon.aspx",
        "https://www.btl.gov.il/benefits/children/HisahoLayeled/Pages/mavar.aspx",
    ],
}

# Assumed nominal yearly return by where the money is and its risk level.
# Rough, long-run, before inflation and tax. Shown to the user as assumptions.
ASSUMED_RETURN_PCT = {
    "bank": 2.0,
    "low": 3.0,
    "medium": 4.5,
    "high": 6.0,
    "unknown": 4.5,
}

TRACK_LABELS_HE = {
    "bank": "בנק",
    "low": "סיכון נמוך",
    "medium": "סיכון בינוני",
    "high": "סיכון גבוה",
    "unknown": "לא ידוע",
}

_NEW_RULES_FROM = date(2017, 1, 1)
_PROGRAM_START = date(2017, 1, 1)


# ─── dates ───────────────────────────────────────────────────────────────────


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + years, day=28)


def _month_index(d: date) -> int:
    return d.year * 12 + (d.month - 1)


def months_between(a: date, b: date) -> int:
    """Whole calendar months from a's month to b's month (can be negative)."""
    return _month_index(b) - _month_index(a)


def age_years(birth: date, today: date) -> int:
    years = today.year - birth.year
    if (today.month, today.day) < (birth.month, birth.day):
        years -= 1
    return years


def track_key(child: dict) -> str:
    if child.get("held_at") == "bank":
        return "bank"
    t = child.get("risk_track") or "unknown"
    return t if t in ASSUMED_RETURN_PCT else "unknown"


def yearly_return_pct(child: dict) -> float:
    if child.get("expected_return_pct") is not None:
        return float(child["expected_return_pct"])
    return ASSUMED_RETURN_PCT[track_key(child)]


def _monthly_rate(yearly_pct: float) -> float:
    return (1 + yearly_pct / 100) ** (1 / 12) - 1


def mitzvah_age(child: dict) -> int:
    """12 for girls, 13 for boys; 13 when not given (a few months' difference)."""
    return 12 if child.get("gender") == "girl" else 13


def grants(child: dict) -> list[dict]:
    """The one-time grants this child gets, with dates."""
    birth = child["birth_date"]
    if birth >= _NEW_RULES_FROM:
        out = [
            {"key": "age3", "date": add_years(birth, 3), "ils": RULES["grant_age3_ils"],
             "label_he": "מענק גיל 3"},
            {"key": "mitzvah", "date": add_years(birth, mitzvah_age(child)),
             "ils": RULES["grant_mitzvah_ils"], "label_he": "מענק בר/בת מצווה"},
        ]
    else:
        out = [{"key": "age18", "date": add_years(birth, 18), "ils": RULES["grant_18_ils"],
                "label_he": "מענק גיל 18"}]
    out.append({"key": "age21", "date": add_years(birth, 21), "ils": RULES["grant_21_ils"],
                "label_he": "מענק גיל 21 (רק אם לא משכו קודם)"})
    return out


# ─── projection ──────────────────────────────────────────────────────────────


def project(
    start_value: float,
    start: date,
    end: date,
    birth: date,
    monthly_deposit: float,
    yearly_pct: float,
    grant_list: list[dict],
) -> float:
    """Value at `end`, from `start_value` at `start`. Month by month: growth,
    then the deposit (only while the child is under 18), then any grant whose
    date falls in that month. Grants on or before `start` are assumed to be in
    `start_value` already."""
    r = _monthly_rate(yearly_pct)
    eighteen = add_years(birth, 18)
    value = start_value
    for i in range(1, max(months_between(start, end), 0) + 1):
        idx = _month_index(start) + i
        value *= 1 + r
        if _month_index(birth) <= idx < _month_index(eighteen):
            value += monthly_deposit
        for g in grant_list:
            if _month_index(g["date"]) == idx and g["date"] > start:
                value += g["ils"]
    return value


def _month_before(d: date) -> date:
    return date(d.year - 1, 12, 1) if d.month == 1 else date(d.year, d.month - 1, 1)


def deposit_start(child: dict) -> date:
    """First deposit month: the birth month, or Jan 2017 for older children.
    (Older children also got a lump sum back to 2015; ignored in this rough
    estimate.)"""
    return max(date(child["birth_date"].year, child["birth_date"].month, 1), _PROGRAM_START)


def estimate_balance_today(child: dict, today: date) -> float:
    """When no balance is known: deposits since the first deposit month, with
    the current top-up choice assumed all along, grown at the track's assumed
    return, plus grants already paid. Rough."""
    deposit = RULES["state_monthly_ils"] + (RULES["parent_topup_ils"] if child.get("parent_topup") else 0)
    value_start = _month_before(deposit_start(child))
    return project(0.0, value_start, today, child["birth_date"], deposit, yearly_return_pct(child), grants(child))


def forecast(child: dict, today: date) -> dict:
    """Balance at 18 and at 21, with and without the parent top-up.

    `with_topup` / `without_topup` assume that choice from today on (the past
    is whatever the balance already holds). `at_21` assumes nothing was
    withdrawn, so it includes the 582 ₪ bonus.
    """
    birth = child["birth_date"]
    eighteen, twenty_one = add_years(birth, 18), add_years(birth, 21)
    yearly = yearly_return_pct(child)
    if child.get("balance_ils") is not None:
        start_value = float(child["balance_ils"])
        start = child.get("balance_date") or today
        estimated = False
    else:
        start_value = estimate_balance_today(child, today)
        start = today
        estimated = True
    # A future birth date (a baby on the way) starts from zero at birth.
    if birth > start:
        start_value, start = 0.0, _month_before(date(birth.year, birth.month, 1))
    glist = grants(child)

    def at(end: date, topup: bool) -> float | None:
        if end <= today:
            return None
        dep = RULES["state_monthly_ils"] + (RULES["parent_topup_ils"] if topup else 0)
        return round(project(start_value, start, end, birth, dep, yearly, glist), 0)

    first_left = max(_month_index(today) + 1, _month_index(birth))
    deposit_months_left = max(_month_index(eighteen) - first_left, 0)
    out = {
        "yearly_return_pct": yearly,
        "balance_now_ils": None if estimated else round(start_value, 0),
        "balance_estimated": estimated,
        "estimated_balance_now_ils": round(start_value, 0) if estimated else None,
        "deposit_months_left": deposit_months_left,
        "at_18": {"with_topup": at(eighteen, True), "without_topup": at(eighteen, False)},
        "at_21": {"with_topup": at(twenty_one, True), "without_topup": at(twenty_one, False)},
    }
    w, wo = out["at_18"]["with_topup"], out["at_18"]["without_topup"]
    out["topup_gain_at_18_ils"] = round(w - wo, 0) if w is not None and wo is not None else None
    a, b = out["at_21"]["with_topup"], out["at_18"]["with_topup"]
    if not child.get("parent_topup"):
        a, b = out["at_21"]["without_topup"], out["at_18"]["without_topup"]
    out["wait_gain_ils"] = round(a - b, 0) if a is not None and b is not None else None
    return out


# ─── alerts ──────────────────────────────────────────────────────────────────


def _alert(key: str, level: str, title: str, body: str) -> dict:
    return {"key": key, "level": level, "title_he": title, "body_he": body}


def alerts(child: dict, fc: dict, today: date) -> list[dict]:
    birth = child["birth_date"]
    age = age_years(birth, today) if birth <= today else -1
    eighteen, twenty_one = add_years(birth, 18), add_years(birth, 21)
    name = child.get("name") or "הילד"
    years_to_18 = months_between(today, eighteen) / 12
    out: list[dict] = []

    if not child.get("parent_topup") and today < eighteen:
        gain = fc.get("topup_gain_at_18_ils")
        extra = f" לפי ההערכה זה בערך ₪{gain:,.0f} יותר בגיל 18." if gain else ""
        out.append(_alert(
            "topup_off", "warn",
            f"תוספת ההורים של ₪{RULES['parent_topup_ils']:.0f} לא מופעלת אצל {name}",
            f"אפשר להוסיף ₪{RULES['parent_topup_ils']:.0f} בחודש מקצבת הילדים, וזה מכפיל את ההפקדה.{extra}"
            " מפעילים באתר ביטוח לאומי.",
        ))

    track = track_key(child)
    if today < eighteen:
        if track in ("low", "bank") and years_to_18 >= 10:
            where = "בבנק" if track == "bank" else "במסלול סיכון נמוך"
            out.append(_alert(
                "track_low_for_age", "warn",
                f"החיסכון של {name} {where}, ויש עוד {years_to_18:.0f} שנים עד 18",
                "בטווח כזה מסלול מנייתי יותר צפוי להניב יותר לאורך זמן, עם תנודות בדרך. כדאי לבדוק מסלול סיכון"
                " בינוני או גבוה.",
            ))
        elif track == "high" and years_to_18 <= 3:
            out.append(_alert(
                "track_high_near_18", "info",
                f"{name} במסלול סיכון גבוה, ועוד פחות משלוש שנים ל-18",
                "אם מתכננים למשוך בגיל 18 או 21, ירידה בשוק קרוב למשיכה פוגעת יותר. אפשר לשקול לעבור למסלול"
                " רגוע יותר בקופת הגמל. אם משאירים לטווח ארוך, זה בסדר.",
            ))
        if track == "bank":
            out.append(_alert(
                "bank_locked", "info",
                f"החיסכון של {name} בבנק",
                "אי אפשר להעביר חיסכון כזה לבנק אחר, ואת המסלול אפשר לשנות רק בתחנות יציאה כל 5 שנים (אם בחרתם"
                " מסלול כזה). אפשר בכל שלב להפסיק אותו ולפתוח קופת גמל להפקדות הבאות.",
            ))
        if track == "unknown" and child.get("held_at") == "gemel":
            out.append(_alert(
                "track_unknown", "info",
                f"לא ידוע באיזה מסלול החיסכון של {name}",
                "המסלול מופיע בדוח השנתי מהקופה או באתר שלה. בלי זה התחזית מניחה סיכון בינוני.",
            ))

    if (today < eighteen and months_between(today, eighteen) <= 12) or eighteen <= today < twenty_one:
        gain = fc.get("wait_gain_ils")
        extra = f" לפי ההערכה ההמתנה שווה בערך ₪{gain:,.0f}, כולל המענק." if gain else ""
        out.append(_alert(
            "choice_at_18", "info",
            f"{name} מגיע/ה ל-18 ב-{eighteen:%m.%Y}" if today < eighteen else f"{name} כבר בן/בת 18",
            f"מגיל 18 אפשר למשוך באישור הורה. מי שלא מושך כלום עד 21 מקבל עוד ₪{RULES['grant_21_ils']:.0f}"
            f" מביטוח לאומי.{extra}",
        ))

    if child.get("balance_ils") is None and age >= 1:
        out.append(_alert(
            "balance_missing", "info",
            f"אין יתרה של {name}",
            "התחזית מחושבת מההפקדות בלבד. היתרה המדויקת מופיעה בדוח השנתי מהקופה או הבנק, או באתר שלהם.",
        ))
    elif child.get("balance_date") and months_between(child["balance_date"], today) > 14:
        out.append(_alert(
            "balance_stale", "info",
            f"היתרה של {name} מ-{child['balance_date']:%m.%Y}",
            "כדאי לעדכן לפי הדוח השנתי האחרון כדי שהתחזית תהיה מדויקת יותר.",
        ))

    if today >= twenty_one:
        out.append(_alert(
            "after_21", "info",
            f"{name} מעל 21",
            "מעכשיו דמי הניהול יורדים מהחיסכון. אפשר למשוך בכל עת. בקופת גמל אפשר גם להשאיר עד הפרישה ולקבל"
            " כקצבה בלי מס רווחי הון.",
        ))
    return out


def choices_at_18(child: dict, fc: dict) -> list[dict]:
    """The options at 18 per the official rules, with the forecast numbers."""
    topup = bool(child.get("parent_topup"))
    key = "with_topup" if topup else "without_topup"
    at18, at21 = fc["at_18"][key], fc["at_21"][key]
    return [
        {"key": "withdraw_18", "title_he": "למשוך בגיל 18",
         "body_he": "הילד מושך באישור הורה, דרך הקופה או הבנק. מנוכה מס רווחי הון מהרווח. לא מקבלים את מענק"
                    " גיל 21.",
         "estimate_ils": at18},
        {"key": "wait_21", "title_he": "להשאיר עד 21",
         "body_he": f"אם לא מושכים כלום עד 21, ביטוח לאומי מפקיד עוד ₪{RULES['grant_21_ils']:.0f} וממשיך לשלם את"
                    " דמי הניהול עד 21. מגיל 21 אפשר למשוך בלי אישור הורים.",
         "estimate_ils": at21},
        {"key": "keep_longer", "title_he": "להשאיר גם אחרי 21",
         "body_he": "דמי הניהול יורדים מהחיסכון. בקופת גמל אפשר להשאיר עד הפרישה ולקבל כקצבה בלי מס רווחי הון.",
         "estimate_ils": None},
    ]


def milestones(child: dict, today: date) -> list[dict]:
    out = [
        {"date": g["date"], "label_he": g["label_he"], "ils": g["ils"], "past": g["date"] <= today}
        for g in grants(child)
    ]
    out.append({"date": add_years(child["birth_date"], 18), "label_he": "סוף ההפקדות, אפשר למשוך",
                "ils": None, "past": add_years(child["birth_date"], 18) <= today})
    return sorted(out, key=lambda m: m["date"])


def child_view(child: dict, today: date) -> dict:
    """Everything the UI needs for one child."""
    birth = child["birth_date"]
    fc = forecast(child, today)
    return {
        **child,
        "track_key": track_key(child),
        "track_label_he": TRACK_LABELS_HE[track_key(child)],
        "age_years": age_years(birth, today) if birth <= today else None,
        "age_18_date": add_years(birth, 18),
        "age_21_date": add_years(birth, 21),
        "forecast": fc,
        "choices_at_18": choices_at_18(child, fc) if today < add_years(birth, 21) else [],
        "alerts": alerts(child, fc, today),
        "milestones": milestones(child, today),
    }


def rules_view() -> dict:
    return {**RULES, "assumed_return_pct": ASSUMED_RETURN_PCT, "track_labels_he": TRACK_LABELS_HE}
