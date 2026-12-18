"""
V43: missing or short pension deposits, from the clearing-house deposit rows.

Pure logic, no DB. Input: one account (dict as load_household gives it) and its
deposit rows (salary_month, value_date, amount_ils, depositor, salary_ils).
Output: findings, each one a reminder for the nudge engine.

The rules, and where they come from (checked 12/12/2026):
- The employer has to pay the deposit within 7 business days of paying the
  salary, and no later than the 15th of the month after the salary month
  (כל זכות, "העברת כספים לקופת גמל או לקרן פנסיה על ידי המעסיק"). The fund
  then needs time to record it, so a salary month is only checked once two
  whole months have passed (`GRACE_MONTHS`). A one-month delay is normal.
- A salaried employee gets a 35% tax credit on what they pay in from their
  salary, up to 7% of the salary and up to 8,148 ₪ a year in 2026 (כל זכות,
  "זיכוי ממס הכנסה בגין הפרשות לביטוח פנסיוני"). So an employee paying 6% may
  be leaving a credit on the table. Whether payroll can raise it is theirs to
  ask; the app only shows it as worth checking.

Everything here is "worth checking", never a verdict: a short month can be
unpaid leave, reserve duty, a raise that came late or a job change.
"""

from __future__ import annotations

from datetime import date
from statistics import median

from app.finance.logic import KIND_LABELS

CHECKED_ON = date(2026, 12, 12)
GRACE_MONTHS = 2
LOW_SHARE = 0.7  # a month below 70% of the usual total is "short"
SALARY_STEADY = 0.85  # ...unless the deposit kept pace with a lower salary
MIN_OTHER_MONTHS = 3
STOPPED_LOOKBACK_MONTHS = 12

EMPLOYEE = "1"
EMPLOYERS = ("2", "3")  # current employer, former employer
TRANSFER = "6"

RATE_TARGET = 0.07
RATE_SLACK = 0.0005  # 6.96% counts as 7%
CREDIT_RATE = 0.35
CREDIT_CAP_YEAR = 8148.0  # 2026
MIN_EXTRA_CREDIT_YEAR = 100.0

CHECKED_KINDS = ("pension", "managers_insurance", "hishtalmut", "gemel")
RATE_KINDS = ("pension", "managers_insurance")

SOURCES = {
    "deadline": "https://www.kolzchut.org.il/he/העברת_כספים_לקופת_גמל_או_לקרן_פנסיה_על_ידי_המעסיק",
    "credit": "https://www.kolzchut.org.il/he/זיכוי_ממס_הכנסה_בגין_הפרשות_לביטוח_פנסיוני",
}

MONTHS_HE = ("ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט",
             "ספטמבר", "אוקטובר", "נובמבר", "דצמבר")
MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August",
             "September", "October", "November", "December")


# ─── months ──────────────────────────────────────────────────────────────────


def _as_date(v) -> date | None:
    if v is None or isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def add_months(m: date, n: int) -> date:
    i = m.year * 12 + (m.month - 1) + n
    return date(i // 12, i % 12 + 1, 1)


def month_he(m: date) -> str:
    return f"{MONTHS_HE[m.month - 1]} {m.year}"


def month_en(m: date) -> str:
    return f"{MONTHS_EN[m.month - 1]} {m.year}"


def salary_month_of(dep: dict) -> date | None:
    """The salary month a row is for. Without one, the month before the value
    date (a salary month's deposit is paid in the next month)."""
    sm = _as_date(dep.get("salary_month"))
    if sm:
        return sm.replace(day=1)
    vd = _as_date(dep.get("value_date"))
    return add_months(vd.replace(day=1), -1) if vd else None


def month_totals(deposits: list[dict]) -> dict[date, dict]:
    """{salary month: {total, employee, employer, salary}}, transfers left out."""
    out: dict[date, dict] = {}
    for d in deposits:
        if str(d.get("depositor") or "") == TRANSFER:
            continue
        m = salary_month_of(d)
        amt = d.get("amount_ils")
        if m is None or amt is None:
            continue
        t = out.setdefault(m, {"total": 0.0, "employee": 0.0, "employer": 0.0, "salary": None})
        t["total"] += amt
        who = str(d.get("depositor") or "")
        if who == EMPLOYEE:
            t["employee"] += amt
        elif who in EMPLOYERS:
            t["employer"] += amt
        if d.get("salary_ils"):
            t["salary"] = max(t["salary"] or 0.0, float(d["salary_ils"]))
    return dict(sorted(out.items()))


def last_checked_month(today: date, file_date: date | None) -> date:
    """The newest salary month that should already show in the file."""
    as_of = min(today, file_date) if file_date else today
    return add_months(as_of.replace(day=1), -GRACE_MONTHS)


# ─── checks ──────────────────────────────────────────────────────────────────


def _label(a: dict, lang: str) -> str:
    kind = KIND_LABELS[lang].get(a.get("kind"), a.get("kind"))
    prov = a.get("provider") or ""
    if lang == "he":
        s = f"{kind} ב{prov}" if prov else kind
        return s + (f" (מעסיק: {a['employer']})" if a.get("employer") else "")
    s = f"{kind} at {prov}" if prov else kind
    return s + (f" (employer: {a['employer']})" if a.get("employer") else "")


def _months_he(ms: list[date]) -> str:
    return ", ".join(month_he(m) for m in ms)


def _months_en(ms: list[date]) -> str:
    return ", ".join(month_en(m) for m in ms)


def _nis(x: float) -> str:
    return f"₪{round(x):,}"


def _finding(a, code, months, title_he, body_he, title_en, body_en, source, **extra) -> dict:
    first = months[0].strftime("%Y-%m") if months else "x"
    return {
        "key": f"dep:{a['id']}:{code}:{first}",
        "member_id": a.get("member_id"),
        "kind": "deposits",
        "code": code,
        "account_id": a["id"],
        "months": [m.isoformat() for m in months],
        "title_he": title_he,
        "body_he": body_he,
        "title_en": title_en,
        "body_en": body_en,
        "source_url": SOURCES[source],
        **extra,
    }


def check_account(a: dict, deposits: list[dict], today: date) -> list[dict]:
    if a.get("kind") not in CHECKED_KINDS or not deposits:
        return []
    totals = month_totals(deposits)
    if not totals:
        return []
    file_date = _as_date(a.get("balance_date")) or max(
        (d for d in (_as_date(x.get("value_date")) for x in deposits) if d), default=None
    )
    cutoff = last_checked_month(today, file_date)
    months = list(totals)
    first, last = months[0], months[-1]
    out: list[dict] = []
    he, en = _label(a, "he"), _label(a, "en")
    has_employer = any(t["employer"] > 0 for t in totals.values())

    # 1. A salary month with nothing, between months that did get deposits.
    gaps = []
    m = first
    while m < last and m <= cutoff:
        if m not in totals:
            gaps.append(m)
        m = add_months(m, 1)
    if gaps:
        out.append(_finding(
            a, "missing", gaps,
            f"לא ראיתי הפקדה ל{_months_he(gaps)}",
            f"ב{he} אין הפקדה למשכורת של {_months_he(gaps)}, אבל יש לפני ואחרי. "
            "המעסיק אמור להעביר את הכסף עד ה-15 בחודש שאחרי. שווה לבדוק בתלוש ולשאול את המעסיק או את הקרן.",
            f"No deposit for {_months_en(gaps)}",
            f"{en} has no deposit for the {_months_en(gaps)} salary, though months before and after have one. "
            "The employer has to pay it by the 15th of the next month. Worth checking the payslip and asking the employer or the fund.",
            "deadline",
        ))

    # 2. The employee's part arrived but the employer's didn't.
    if has_employer:
        no_employer = [m for m, t in totals.items() if m <= cutoff and t["employee"] > 0 and t["employer"] <= 0]
        if no_employer:
            out.append(_finding(
                a, "employer_missing", no_employer,
                f"רק החלק שלך הגיע ב{_months_he(no_employer)}",
                f"ב{he}, למשכורת של {_months_he(no_employer)} הגיע רק הניכוי מהשכר שלך, בלי חלק המעסיק. "
                "שווה לבדוק בתלוש ולשאול את המעסיק.",
                f"Only your part arrived for {_months_en(no_employer)}",
                f"In {en}, the {_months_en(no_employer)} salary shows only your own deduction, not the employer's part. "
                "Worth checking the payslip and asking the employer.",
                "deadline",
            ))

    # 3. A month much smaller than usual, when the salary didn't drop with it.
    low = []
    for m, t in totals.items():
        if m > cutoff:
            continue
        others = [x["total"] for k, x in totals.items() if k != m and k <= cutoff]
        if len(others) < MIN_OTHER_MONTHS:
            continue
        usual = median(others)
        if usual <= 0 or t["total"] >= LOW_SHARE * usual:
            continue
        ratios = [x["total"] / x["salary"] for k, x in totals.items() if k != m and x["salary"]]
        if t["salary"] and ratios and t["total"] / t["salary"] >= SALARY_STEADY * median(ratios):
            continue  # the salary was lower that month and the deposit kept pace
        low.append((m, t["total"], usual))
    for m, got, usual in low:
        out.append(_finding(
            a, "low", [m],
            f"הפקדה נמוכה מהרגיל ב{month_he(m)}",
            f"ב{he} הגיעו {_nis(got)} למשכורת של {month_he(m)}, לעומת כ-{_nis(usual)} בחודש רגיל. "
            "זה יכול להיות חל\"ת, מילואים או שינוי בשכר. אם לא, שווה לבדוק בתלוש.",
            f"Smaller deposit than usual for {month_en(m)}",
            f"{en} got {_nis(got)} for the {month_en(m)} salary, against about {_nis(usual)} in a usual month. "
            "It may be unpaid leave, reserve duty or a pay change. If not, worth checking the payslip.",
            "deadline",
            amount_ils=round(got, 2), usual_ils=round(usual, 2),
        ))

    # 4. Deposits stopped (a job change, or a deposit that stopped arriving).
    if (
        last < cutoff
        and a.get("is_active") is not False
        and len(totals) >= 2
        and last >= add_months(cutoff, -STOPPED_LOOKBACK_MONTHS)
    ):
        out.append(_finding(
            a, "stopped", [add_months(last, 1)],
            f"אין הפקדות מאז {month_he(last)}",
            f"ההפקדה האחרונה ל{he} הייתה למשכורת של {month_he(last)}. "
            "אם עברת עבודה, זה צפוי (וכדאי לוודא שהכסף ממשיך לקרן אחת). אם עדיין עובדים שם, שווה לשאול את המעסיק.",
            f"No deposits since {month_en(last)}",
            f"The last deposit to {en} was for the {month_en(last)} salary. "
            "After a job change that's expected. If you still work there, worth asking the employer.",
            "deadline",
        ))

    # 5. The employee's own share below 7%: a tax credit that may be missed.
    if a.get("kind") in RATE_KINDS:
        rate = employee_rate(totals)
        if rate:
            m, r, salary, employee = rate
            if r < RATE_TARGET - RATE_SLACK:
                cap_month = CREDIT_CAP_YEAR / 12
                extra = min(RATE_TARGET * salary, cap_month) - min(employee, cap_month)
                credit_year = CREDIT_RATE * extra * 12
                if credit_year >= MIN_EXTRA_CREDIT_YEAR:
                    cost_month = RATE_TARGET * salary - employee
                    out.append(_finding(
                        a, "rate", [m],
                        f"ההפרשה שלך לפנסיה היא {r * 100:.1f}% ולא 7%",
                        f"ב{he} מנוכים מהשכר שלך {r * 100:.1f}%. על הפרשה של עד 7% מהשכר מגיע זיכוי מס של 35%. "
                        f"העלאה ל-7% תעלה בערך {_nis(cost_month)} בחודש ויכולה להחזיר בערך {_nis(credit_year)} בשנה במס. "
                        "שווה לשאול את מחלקת השכר אם אפשר להעלות.",
                        f"Your own pension share is {r * 100:.1f}%, not 7%",
                        f"{en} takes {r * 100:.1f}% of your salary. Up to 7% earns a 35% tax credit. "
                        f"Going to 7% costs about {_nis(cost_month)} a month and may return about {_nis(credit_year)} a year in tax. "
                        "Worth asking payroll whether it can be raised.",
                        "credit",
                        rate_pct=round(r * 100, 2), cost_month_ils=round(cost_month), credit_year_ils=round(credit_year),
                    ))
    return out


def employee_rate(totals: dict[date, dict]) -> tuple[date, float, float, float] | None:
    """(month, rate, salary, employee amount) of the newest month with both."""
    for m in sorted(totals, reverse=True):
        t = totals[m]
        if t["salary"] and t["employee"] > 0:
            return m, t["employee"] / t["salary"], t["salary"], t["employee"]
    return None


def account_summary(a: dict, deposits: list[dict], today: date, months: int = 12) -> dict:
    """What the page shows per account: the last `months` salary months."""
    totals = month_totals(deposits)
    file_date = _as_date(a.get("balance_date"))
    cutoff = last_checked_month(today, file_date)
    rate = employee_rate(totals) if a.get("kind") in RATE_KINDS else None
    rows = [
        {
            "month": m.isoformat(),
            "total_ils": round(t["total"], 2),
            "employee_ils": round(t["employee"], 2),
            "employer_ils": round(t["employer"], 2),
            "salary_ils": t["salary"],
        }
        for m, t in list(totals.items())[-months:]
    ]
    return {
        "account_id": a["id"],
        "member_id": a.get("member_id"),
        "kind": a.get("kind"),
        "provider": a.get("provider"),
        "employer": a.get("employer"),
        "checked_through": cutoff.isoformat(),
        "employee_rate_pct": round(rate[1] * 100, 2) if rate else None,
        "months": rows,
    }
