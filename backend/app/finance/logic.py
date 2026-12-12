"""
Household finance logic (V32): summary, flags and reminders. Pure Python.

Everything here takes plain dicts and a `today` date and returns plain dicts,
so it is deterministic and unit-testable without a DB. Numbers are computed
here, never by an LLM (project rule).

Tax facts used (checked Dec 2026, kolzchut.org.il + gov.il):
  - A refund (בקשה להחזר מס / form 135) can be requested up to 6 years after
    the end of the tax year: year Y-6 closes on Dec 31 of year Y.
  - Employers' form 106 usually arrives around April.
  - Two employers without tax coordination (תיאום מס) means the second salary
    is taxed at the top rate.
  - Combat reservists: 30+ days served in 2025 / 2026 give credit points in tax
    year 2026 / 2027 (table below); from service year 2027, 20+ days.
These are reminders, not tax advice; every message points to the official
service.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

# ─── defaults (deliberately conservative; easy to tune) ──────────────────────

FEE_THRESHOLDS = {
    # kind: (max deposit fee %, max balance fee %) before we flag it as high.
    "pension": (2.0, 0.3),
    "managers_insurance": (3.0, 1.0),
    "hishtalmut": (None, 0.8),
    "gemel": (2.0, 0.8),
    "gemel_invest": (None, 0.8),
}
INACTIVE_AFTER_DAYS = 180
STALE_DATA_DAYS = 120
POLICY_END_WARN_DAYS = 45
REMINDER_LEAD_DAYS = 30
HISHTALMUT_LIQUID_YEARS = 6

# Annual value of one credit point (נקודת זיכוי). 2026 per kolzchut; later
# years reuse the latest known value and are labelled approximate.
CREDIT_POINT_VALUE_ILS = {2026: 2904}

KIND_LABELS = {
    "he": {
        "pension": "קרן פנסיה",
        "hishtalmut": "קרן השתלמות",
        "gemel": "קופת גמל",
        "gemel_invest": "גמל להשקעה",
        "managers_insurance": "ביטוח מנהלים",
        "other": "אחר",
    },
    "en": {
        "pension": "Pension fund",
        "hishtalmut": "Study fund",
        "gemel": "Provident fund",
        "gemel_invest": "Investment provident fund",
        "managers_insurance": "Managers' insurance",
        "other": "Other",
    },
}


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + years, day=28)


def monthly_premium(policy: dict) -> float:
    p = policy.get("premium_ils") or 0.0
    period = policy.get("premium_period")
    if period == "annual":
        return p / 12
    if period == "one_time":
        return 0.0
    return p


def reserve_credit_points(service_year: int, days: int | None) -> float:
    """Credit points earned for the tax year AFTER service_year."""
    if not days:
        return 0.0
    if service_year in (2025, 2026):
        if days < 30:
            return 0.0
        if days < 40:
            return 0.5
        if days < 50:
            return 0.75
        return min(4.0, 1.0 + 0.25 * ((days - 50) // 5))
    if service_year >= 2027:
        if days < 20:
            return 0.0
        return min(4.0, 0.75 + 0.25 * ((days - 20) // 5))
    return 0.0


def credit_point_value(tax_year: int) -> tuple[int, bool]:
    """(annual ₪ value, exact?) of one credit point in tax_year."""
    if tax_year in CREDIT_POINT_VALUE_ILS:
        return CREDIT_POINT_VALUE_ILS[tax_year], True
    latest = max(CREDIT_POINT_VALUE_ILS)
    return CREDIT_POINT_VALUE_ILS[latest], False


# ─── summary ─────────────────────────────────────────────────────────────────


def summarize(members: list[dict], accounts: list[dict], policies: list[dict]) -> dict:
    per_member: dict[int, dict] = {}
    for m in members:
        per_member[m["id"]] = {
            "member_id": m["id"],
            "display_name": m["display_name"],
            "savings_total_ils": 0.0,
            "by_kind": defaultdict(float),
            "monthly_deposits_ils": 0.0,
            "monthly_premiums_ils": 0.0,
            "accounts": 0,
            "policies": 0,
            "growth_ils": 0.0,
            "growth_known": False,
            # V34: last balance rolled forward with official monthly returns.
            "estimated_total_ils": 0.0,
            "estimate_change_ils": 0.0,
            "estimate_known": False,
            "estimate_as_of": None,
            "estimate_rough": False,
        }
    for a in accounts:
        s = per_member.get(a["member_id"])
        if s is None:
            continue
        bal = a.get("balance_ils") or 0.0
        s["savings_total_ils"] += bal
        s["by_kind"][a["kind"]] += bal
        s["monthly_deposits_ils"] += a.get("monthly_deposit_ils") or 0.0
        s["accounts"] += 1
        if a.get("prev_balance_ils") is not None and a.get("balance_ils") is not None:
            s["growth_ils"] += a["balance_ils"] - a["prev_balance_ils"]
            s["growth_known"] = True
        est = a.get("estimate")
        if est:
            s["estimated_total_ils"] += est["estimated_balance_ils"]
            s["estimate_change_ils"] += est["change_ils"]
            s["estimate_known"] = True
            s["estimate_rough"] = s["estimate_rough"] or est["rough"]
            # The total is only "up to date" as far as its LEAST recent account.
            if s["estimate_as_of"] is None or est["estimate_as_of"] < s["estimate_as_of"]:
                s["estimate_as_of"] = est["estimate_as_of"]
        else:
            s["estimated_total_ils"] += bal
    for p in policies:
        s = per_member.get(p["member_id"])
        if s is None:
            continue
        s["monthly_premiums_ils"] += monthly_premium(p)
        s["policies"] += 1
    out = []
    for s in per_member.values():
        s["by_kind"] = {k: round(v, 2) for k, v in s["by_kind"].items()}
        for k in (
            "savings_total_ils", "monthly_deposits_ils", "monthly_premiums_ils", "growth_ils",
            "estimated_total_ils", "estimate_change_ils",
        ):
            s[k] = round(s[k], 2)
        out.append(s)
    by_kind: dict[str, float] = defaultdict(float)
    for s in out:
        for k, v in s["by_kind"].items():
            by_kind[k] += v
    return {
        "members": out,
        "household": {
            "savings_total_ils": round(sum(s["savings_total_ils"] for s in out), 2),
            "by_kind": {k: round(v, 2) for k, v in by_kind.items()},
            "monthly_deposits_ils": round(sum(s["monthly_deposits_ils"] for s in out), 2),
            "monthly_premiums_ils": round(sum(s["monthly_premiums_ils"] for s in out), 2),
            "growth_ils": round(sum(s["growth_ils"] for s in out), 2),
            "growth_known": any(s["growth_known"] for s in out),
            "estimated_total_ils": round(sum(s["estimated_total_ils"] for s in out), 2),
            "estimate_change_ils": round(sum(s["estimate_change_ils"] for s in out), 2),
            "estimate_known": any(s["estimate_known"] for s in out),
            "estimate_as_of": min(
                (s["estimate_as_of"] for s in out if s["estimate_as_of"]), default=None
            ),
            "estimate_rough": any(s["estimate_rough"] for s in out),
        },
    }


# ─── flags (things worth a look, shown on the dashboard) ─────────────────────


def _flag(member_id, level, code, he, en, ref=None) -> dict:
    return {"member_id": member_id, "level": level, "code": code, "text_he": he, "text_en": en, "ref": ref}


def _norm_branch(p: dict) -> str:
    return " / ".join(
        x.strip() for x in (p.get("main_branch"), p.get("sub_branch") or p.get("product_type")) if x
    )


def compute_flags(accounts: list[dict], policies: list[dict], today: date) -> list[dict]:
    flags: list[dict] = []
    pensions_by_member: dict[int, list[dict]] = defaultdict(list)
    latest_data: dict[int, date] = {}
    for a in accounts:
        mid, kind = a["member_id"], a["kind"]
        label_he = f"{KIND_LABELS['he'].get(kind, kind)} ב{a['provider']} ({a['account_ref']})"
        label_en = f"{KIND_LABELS['en'].get(kind, kind)} at {a['provider']} ({a['account_ref']})"
        dep_max, bal_max = FEE_THRESHOLDS.get(kind, (None, None))
        fd, fb = a.get("fee_deposit_pct"), a.get("fee_balance_pct")
        if (dep_max is not None and fd is not None and fd > dep_max) or (
            bal_max is not None and fb is not None and fb > bal_max
        ):
            flags.append(
                _flag(
                    mid, "warn", "high_fee",
                    f"דמי הניהול ב{label_he} גבוהים ({fd if fd is not None else '-'}% מהפקדה, {fb if fb is not None else '-'}% מצבירה). כדאי לבקש הורדה מהחברה.",
                    f"Fees on {label_en} look high ({fd if fd is not None else '-'}% of deposits, {fb if fb is not None else '-'}% of balance). Worth asking the company to lower them.",
                    a.get("id"),
                )
            )
        last_dep = a.get("last_deposit_date")
        inactive = a.get("is_active") is False or (
            last_dep is not None and (today - last_dep).days > INACTIVE_AFTER_DAYS
        )
        if inactive and (a.get("balance_ils") or 0) > 0 and kind in ("pension", "gemel", "managers_insurance"):
            flags.append(
                _flag(
                    mid, "info", "inactive_account",
                    f"ל{label_he} אין הפקדות. כדאי לבדוק איחוד לקרן הפעילה, כי דמי הניהול ממשיכים לרדת מהיתרה.",
                    f"{label_en} gets no deposits. Worth checking a merge into the active fund, since fees keep coming off the balance.",
                    a.get("id"),
                )
            )
        if kind == "pension" and (a.get("balance_ils") or 0) > 0:
            pensions_by_member[mid].append(a)
        if kind == "hishtalmut" and a.get("opened_date"):
            liquid = _add_years(a["opened_date"], HISHTALMUT_LIQUID_YEARS)
            if liquid <= today:
                flags.append(
                    _flag(
                        mid, "info", "hishtalmut_liquid",
                        f"{label_he} נזילה מאז {liquid:%d/%m/%Y}. אפשר למשוך בלי מס או להשאיר לחיסכון.",
                        f"{label_en} has been liquid since {liquid:%d/%m/%Y}. It can be withdrawn tax-free or left to grow.",
                        a.get("id"),
                    )
                )
        d = a.get("balance_date")
        if d and (a["member_id"] not in latest_data or d > latest_data[a["member_id"]]):
            latest_data[a["member_id"]] = d
    for mid, lst in pensions_by_member.items():
        if len(lst) > 1:
            flags.append(
                _flag(
                    mid, "info", "multiple_pension_funds",
                    f"יש {len(lst)} קרנות פנסיה עם יתרה. כל קרן גובה דמי ניהול וכיסוי ביטוחי נפרד, אז כדאי לבדוק איחוד.",
                    f"There are {len(lst)} pension funds with a balance. Each charges fees and its own insurance cover, so a merge is worth checking.",
                )
            )
    for mid, d in latest_data.items():
        if (today - d).days > STALE_DATA_DAYS:
            flags.append(
                _flag(
                    mid, "info", "stale_data",
                    f"נתוני החיסכון נכונים ל-{d:%d/%m/%Y}. כדאי להוריד דוח מסלקה עדכני.",
                    f"Savings data is as of {d:%d/%m/%Y}. A fresh clearing house report would help.",
                )
            )
    groups: dict[tuple[int, str], list[dict]] = defaultdict(list)
    for p in policies:
        key = _norm_branch(p)
        if key:
            groups[(p["member_id"], key)].append(p)
        end = p.get("end_date")
        if end and 0 <= (end - today).days <= POLICY_END_WARN_DAYS:
            flags.append(
                _flag(
                    p["member_id"], "warn", "policy_ending",
                    f"הפוליסה {key or p['policy_ref']} ב{p['provider']} מסתיימת ב-{end:%d/%m/%Y}.",
                    f"The {key or p['policy_ref']} policy at {p['provider']} ends on {end:%d/%m/%Y}.",
                    p.get("id"),
                )
            )
    for (mid, key), lst in groups.items():
        if len(lst) > 1:
            providers = sorted({p["provider"] for p in lst})
            flags.append(
                _flag(
                    mid, "warn", "possible_double_cover",
                    f"יש {len(lst)} פוליסות {key} ({', '.join(providers)}). ייתכן שזה כיסוי כפול שמשלמים עליו פעמיים.",
                    f"There are {len(lst)} {key} policies ({', '.join(providers)}). This may be double cover you pay for twice.",
                )
            )
    return flags


# ─── reminders (sent by the scheduler, deduped by key) ───────────────────────


def _rem(key, member_id, he_title, he_body, en_title, en_body, kind) -> dict:
    return {
        "key": key, "member_id": member_id, "kind": kind,
        "title_he": he_title, "body_he": he_body, "title_en": en_title, "body_en": en_body,
    }


def refund_reasons(year: int, ty: dict | None, prev_ty: dict | None) -> tuple[list[str], list[str]]:
    """Why year `year` may have overpaid tax (he, en). prev_ty = year-1 facts."""
    he, en = [], []
    if ty:
        if (ty.get("employers_count") or 0) >= 2 and not ty.get("coordination_done"):
            he.append("שני מעסיקים או יותר בלי תיאום מס")
            en.append("two or more employers without tax coordination")
        if ty.get("changed_job"):
            he.append("החלפת עבודה באמצע השנה")
            en.append("a job change during the year")
        if (ty.get("months_without_work") or 0) > 0:
            he.append(f"{ty['months_without_work']} חודשים בלי עבודה")
            en.append(f"{ty['months_without_work']} months without work")
    days = (prev_ty or {}).get("reserve_combat_days")
    pts = reserve_credit_points(year - 1, days)
    if pts:
        he.append(f"{pts:g} נקודות זיכוי למילואים (על {days} ימים ב-{year - 1}), אם המעסיק לא החיל אותן")
        en.append(f"{pts:g} reservist credit points (for {days} days in {year - 1}) if the employer didn't apply them")
    return he, en


def compute_reminders(
    members: list[dict],
    accounts: list[dict],
    policies: list[dict],
    tax_years: list[dict],
    today: date,
) -> list[dict]:
    out: list[dict] = []
    ty_by: dict[tuple[int, int], dict] = {(t["member_id"], t["year"]): t for t in tax_years}
    y = today.year

    for m in members:
        mid, name = m["id"], m["display_name"]
        prev = ty_by.get((mid, y - 1))
        prev_status = (prev or {}).get("refund_status", "not_started")
        closed = {"filed", "received", "not_needed"}

        # Jan–Feb: new tax year, form 101 (+ reservist credit points).
        if today.month <= 2:
            body_he = f"שנת מס {y} התחילה. כדאי לוודא ש{name} מילא/ה טופס 101 אצל כל מעסיק."
            body_en = f"Tax year {y} has started. Make sure {name} filled in form 101 with each employer."
            pts = reserve_credit_points(y - 1, (prev or {}).get("reserve_combat_days"))
            if pts:
                val, exact = credit_point_value(y)
                approx = "" if exact else "כ-"
                body_he += f" על {prev['reserve_combat_days']} ימי מילואים קרביים ב-{y - 1} מגיעות {pts:g} נקודות זיכוי ({approx}{round(pts * val):,} ₪ בשנה): לצרף לטופס 101 את אישור צה\"ל."
                body_en += f" {prev['reserve_combat_days']} combat reserve days in {y - 1} earn {pts:g} credit points ({'' if exact else '~'}₪{round(pts * val):,}/yr): attach the IDF confirmation to form 101."
            out.append(_rem(f"form101:{y}:{mid}", mid, "טופס 101 לשנה החדשה", body_he, "Form 101 for the new year", body_en, "tax"))

        # Apr–Jun: collect form 106 for last year.
        if 4 <= today.month <= 6 and not (prev or {}).get("forms_106_received") and prev_status not in closed:
            out.append(
                _rem(
                    f"form106:{y - 1}:{mid}", mid,
                    f"טופס 106 לשנת {y - 1}",
                    f"המעסיקים שולחים בדרך כלל את טופס 106 בסביבות אפריל. כדאי לאסוף טופס 106 לשנת {y - 1} מכל מעסיק ש{name} עבד/ה אצלו, ולסמן באפליקציה כשהם אצלך.",
                    f"Form 106 for {y - 1}",
                    f"Employers usually send form 106 around April. Collect the {y - 1} form 106 from every employer {name} had, and mark it in the app.",
                    "tax",
                )
            )

        # May–Dec: refund check for last year.
        if today.month >= 5 and prev_status not in closed:
            he, en = refund_reasons(y - 1, prev, ty_by.get((mid, y - 2)))
            if prev is None:
                body_he = f"עוד לא מילאת פרטים על שנת המס {y - 1} של {name}. שלוש שאלות באפליקציה יגידו אם כדאי לבקש החזר מס."
                body_en = f"No details yet for {name}'s {y - 1} tax year. Three questions in the app tell you whether a refund request is worth it."
            elif he:
                body_he = f"ייתכן ש{name} שילם/ה מס עודף ב-{y - 1}: " + "; ".join(he) + ". את בקשת ההחזר מגישים באתר רשות המסים (בקשה מקוונת להחזר מס, טופס 135)."
                body_en = f"{name} may have overpaid tax in {y - 1}: " + "; ".join(en) + ". File the refund request on the Tax Authority site (online refund request, form 135)."
            else:
                body_he = body_en = None
            if body_he:
                out.append(_rem(f"refund:{y - 1}:{mid}", mid, f"החזר מס לשנת {y - 1}", body_he, f"Tax refund for {y - 1}", body_en, "tax"))

        # Nov–Dec: the 6-year window closes for year y-6.
        old = y - 6
        if today.month >= 11 and ty_by.get((mid, old), {}).get("refund_status", "not_started") not in closed:
            out.append(
                _rem(
                    f"refund_deadline:{old}:{mid}", mid,
                    f"מועד אחרון להחזר מס על {old}",
                    f"ב-31/12/{y} נסגרת האפשרות לבקש החזר מס על שנת {old}. אם {name} החליף/ה עבודה, היה/תה בלי עבודה חלק מהשנה או עבד/ה אצל שני מעסיקים ב-{old}, כדאי לבדוק עכשיו.",
                    f"Last chance for a {old} tax refund",
                    f"Dec 31 {y} is the last day to claim a refund for {old}. If {name} changed jobs, had months without work, or had two employers in {old}, check now.",
                    "tax",
                )
            )

        # Current year: two employers and no coordination -> monthly nudge.
        cur = ty_by.get((mid, y))
        if cur and (cur.get("employers_count") or 0) >= 2 and not cur.get("coordination_done"):
            out.append(
                _rem(
                    f"coordination:{y}-{today.month:02d}:{mid}", mid,
                    "תיאום מס",
                    f"ל{name} יש {cur['employers_count']} מעסיקים השנה ועוד אין תיאום מס, אז המשכורת השנייה מנוכה במס המקסימלי. אפשר לעשות תיאום מס מקוון באתר רשות המסים ולתת את האישור למעסיקים.",
                    "Tax coordination",
                    f"{name} has {cur['employers_count']} employers this year and no tax coordination yet, so the second salary is taxed at the top rate. Do the online tax coordination on the Tax Authority site and give the approval to the employers.",
                    "tax",
                )
            )

    for a in accounts:
        if a["kind"] == "hishtalmut" and a.get("opened_date"):
            liquid = _add_years(a["opened_date"], HISHTALMUT_LIQUID_YEARS)
            if 0 <= (liquid - today).days <= REMINDER_LEAD_DAYS or (liquid <= today and (today - liquid).days <= 7):
                out.append(
                    _rem(
                        f"hishtalmut_liquid:{a.get('id')}:{liquid.isoformat()}", a["member_id"],
                        "קרן השתלמות נזילה",
                        f"קרן ההשתלמות ב{a['provider']} ({a['account_ref']}) נזילה ב-{liquid:%d/%m/%Y}. אפשר למשוך בלי מס, או להשאיר אותה כחיסכון פטור.",
                        "Study fund becomes liquid",
                        f"The study fund at {a['provider']} ({a['account_ref']}) becomes liquid on {liquid:%d/%m/%Y}. It can be withdrawn tax-free or kept as tax-exempt savings.",
                        "savings",
                    )
                )

    for p in policies:
        end = p.get("end_date")
        if end and 0 <= (end - today).days <= REMINDER_LEAD_DAYS:
            label = _norm_branch(p) or p["policy_ref"]
            out.append(
                _rem(
                    f"policy_end:{p.get('id')}:{end.isoformat()}", p["member_id"],
                    "פוליסה מסתיימת",
                    f"הפוליסה {label} ב{p['provider']} מסתיימת ב-{end:%d/%m/%Y}. כדאי להחליט אם לחדש, להשוות מחיר או לבטל.",
                    "Policy ending",
                    f"The {label} policy at {p['provider']} ends on {end:%d/%m/%Y}. Decide whether to renew, compare prices or cancel.",
                    "insurance",
                )
            )

    # Quarterly: refresh stale data.
    dates = [a["balance_date"] for a in accounts if a.get("balance_date")]
    if dates and (today - max(dates)).days > STALE_DATA_DAYS:
        q = (today.month - 1) // 3 + 1
        mid = members[0]["id"] if members else None
        out.append(
            _rem(
                f"refresh:{y}-Q{q}", mid,
                "לרענן את נתוני הפנסיה",
                f"הנתונים באפליקציה נכונים ל-{max(dates):%d/%m/%Y}. דוח מסלקה חדש עולה 14 ₪ באתר המסלקה הפנסיונית, ואת הייצוא מהר הביטוח מורידים בחינם.",
                "Refresh your pension data",
                f"The app's data is as of {max(dates):%d/%m/%Y}. A new clearing house report costs ₪14 on the pension clearing house site; the Har HaBituach export is free.",
                "savings",
            )
        )
    return out


def due_reminders(reminders: list[dict], state_by_member: dict[int | None, dict]) -> list[dict]:
    """Drop reminders already sent (their key is in that member's reminder_state)."""
    return [r for r in reminders if r["key"] not in (state_by_member.get(r["member_id"]) or {})]
