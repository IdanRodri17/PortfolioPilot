"""
"Forgotten money" scan (V40). Pure Python, no DB, no LLM.

Works on the accounts the household already imported from the pension
clearing house (Swiftness) file, and finds money that is quietly shrinking:

  - inactive accounts: no deposits for a while, so fees keep coming off the
    balance with nothing going in (small balances flagged louder);
  - several accounts of the same kind for one person (pension, study fund,
    provident fund, managers' insurance): each one charges its own fees, so a
    merge is worth checking;
  - management fees above a conservative ceiling, with a rough ₪ cost a year
    and over 10 years.

It also tracks a once-a-year check of the official free search sites for
unclaimed money ("הר הכסף" at the Ministry of Finance for pension / provident /
study funds / life insurance, and "הר הכסף 2" at the Bank of Israel for dormant
bank accounts and deposits), and builds the yearly reminder for it.

Every number here is an ESTIMATE from the last imported file, to be checked
with the fund company. Nothing here is advice, and nothing is sent anywhere.

Facts used (checked Dec 2026):
  - Ministry of Finance "קבלת מידע על חסכונות פנסיוניים" (gov.il service
    pension_savings_search): free, ID number + ID issue date, covers provident,
    pension, study funds and life insurance; it shows only that an account MAY
    exist, the company confirms it.
  - Bank of Israel "הר הכסף 2": free, via the national digital ID, lists banks
    holding dormant accounts / deposits in your name; no balances shown.
  - Capital Market Authority: fees on an account whose member the fund lost
    contact with are capped at 0.3% a year of the balance only (Provident
    Funds Management Fees Regulations 2012, reg. 8).
  - Moving savings between funds of the same kind costs nothing; a study fund
    keeps its seniority date when moved.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from app.finance.logic import FEE_THRESHOLDS, INACTIVE_AFTER_DAYS, KIND_LABELS

# Kinds where "no deposits" is a real signal. A gemel_invest gets voluntary
# deposits only, so silence there is normal and not flagged.
INACTIVE_KINDS = ("pension", "gemel", "hishtalmut", "managers_insurance")
MERGE_KINDS = ("pension", "gemel", "hishtalmut", "managers_insurance")
SMALL_BALANCE_ILS = 10_000
LOST_CONTACT_FEE_CAP_PCT = 0.3
PROJECTION_YEARS = 10
PROJECTION_RETURN_PCT = 4.0  # yearly, before fees; an assumption, labelled as such
CHECK_EVERY_DAYS = 365

GOV_SEARCH_URL = "https://www.gov.il/he/service/pension_savings_search"
BOI_SEARCH_URL = "https://boi.org.il/information/bank-paymnts/financial-education/campaigns/account_deposite/"
CHECK_SOURCES = ("gov", "boi")


def _ils(v: float) -> str:
    return f"₪{v:,.0f}"


def _label(a: dict, lang: str) -> str:
    kind = KIND_LABELS[lang].get(a["kind"], a["kind"])
    ref = a.get("account_ref") or ""
    if lang == "he":
        return f"{kind} ב{a['provider']}" + (f" ({ref})" if ref else "")
    return f"{kind} at {a['provider']}" + (f" ({ref})" if ref else "")


def months_between(a: date, b: date) -> int:
    """Whole months from a to b (b later)."""
    m = (b.year - a.year) * 12 + (b.month - a.month)
    if b.day < a.day:
        m -= 1
    return max(m, 0)


def is_inactive(a: dict, today: date) -> bool | None:
    """True / False, or None when the file doesn't say."""
    last = a.get("last_deposit_date")
    if last is not None:
        if (today - last).days > INACTIVE_AFTER_DAYS:
            return True
        return False
    if a.get("is_active") is False:
        return True
    if a.get("is_active") is True:
        return False
    return None


def yearly_fee_ils(a: dict) -> float | None:
    """Rough fees a year: balance fee on the balance + deposit fee on a year of deposits."""
    bal = a.get("balance_ils") or 0.0
    fb, fd = a.get("fee_balance_pct"), a.get("fee_deposit_pct")
    if fb is None and fd is None:
        return None
    dep_year = (a.get("monthly_deposit_ils") or 0.0) * 12
    return round(bal * (fb or 0.0) / 100 + dep_year * (fd or 0.0) / 100, 2)


def project_balance(
    balance: float, monthly_deposit: float, fee_balance_pct: float, fee_deposit_pct: float,
    years: int = PROJECTION_YEARS, return_pct: float = PROJECTION_RETURN_PCT,
) -> float:
    """Balance after `years`, monthly steps, with the given fees. Pure arithmetic."""
    r = return_pct / 100 / 12
    f = fee_balance_pct / 100 / 12
    b = balance
    for _ in range(years * 12):
        b = b * (1 + r) * (1 - f) + monthly_deposit * (1 - fee_deposit_pct / 100)
    return b


def fee_excess(a: dict) -> dict | None:
    """How far the fees are above the ceiling, and what that costs (estimate)."""
    dep_max, bal_max = FEE_THRESHOLDS.get(a["kind"], (None, None))
    fd, fb = a.get("fee_deposit_pct"), a.get("fee_balance_pct")
    over_dep = dep_max is not None and fd is not None and fd > dep_max
    over_bal = bal_max is not None and fb is not None and fb > bal_max
    if not (over_dep or over_bal):
        return None
    bal = a.get("balance_ils") or 0.0
    dep = a.get("monthly_deposit_ils") or 0.0
    target_fb = bal_max if over_bal else (fb or 0.0)
    target_fd = dep_max if over_dep else (fd or 0.0)
    yearly = bal * ((fb or 0.0) - target_fb) / 100 + dep * 12 * ((fd or 0.0) - target_fd) / 100
    now_path = project_balance(bal, dep, fb or 0.0, fd or 0.0)
    lower_path = project_balance(bal, dep, target_fb, target_fd)
    return {
        "fee_deposit_pct": fd,
        "fee_balance_pct": fb,
        "target_deposit_pct": target_fd,
        "target_balance_pct": target_fb,
        "yearly_excess_ils": round(yearly, 2),
        "excess_over_years_ils": round(max(lower_path - now_path, 0.0), 2),
        "years": PROJECTION_YEARS,
    }


def _finding(code, level, member_id, account_ids, title_he, body_he, title_en, body_en, **extra) -> dict:
    return {
        "code": code, "level": level, "member_id": member_id, "account_ids": account_ids,
        "title_he": title_he, "body_he": body_he, "title_en": title_en, "body_en": body_en,
        **extra,
    }


def _inactive_finding(a: dict, today: date) -> dict:
    bal = a.get("balance_ils") or 0.0
    last = a.get("last_deposit_date")
    months = months_between(last, today) if last else None
    yearly = yearly_fee_ils(a)
    small = bal < SMALL_BALANCE_ILS
    fb = a.get("fee_balance_pct")
    since_he = f" מאז {last:%m/%Y} ({months} חודשים)" if last else ""
    since_en = f" since {last:%m/%Y} ({months} months)" if last else ""
    he = [f"ל{_label(a, 'he')} לא נכנסו הפקדות{since_he}. היתרה בקובץ: {_ils(bal)}."]
    en = [f"{_label(a, 'en')} has had no deposits{since_en}. Balance in the file: {_ils(bal)}."]
    if yearly:
        he.append(f"דמי הניהול לוקחים ממנה בערך {_ils(yearly)} בשנה, ואין הפקדות שמכסות את זה.")
        en.append(f"Fees take roughly {_ils(yearly)} a year from it, with no deposits to make up for it.")
    if small:
        he.append("זו יתרה קטנה, ודמי הניהול שוחקים אותה יחסית מהר.")
        en.append("It's a small balance, so fees eat into it relatively fast.")
    if a["kind"] == "managers_insurance":
        he.append(
            "מה לעשות: לפני איחוד של ביטוח מנהלים לבדוק עם החברה אם יש בפוליסה מקדם קצבה מובטח. "
            "פוליסות ישנות עם מקדם כזה שוות לפעמים יותר מדמי הניהול, ואיחוד עלול לאבד אותו."
        )
        en.append(
            "What to do: before merging managers' insurance, ask the company whether the policy has a "
            "guaranteed annuity factor. Old policies with one can be worth more than the fees, and a merge may lose it."
        )
    elif a["kind"] == "pension":
        he.append(
            "מה לעשות: לבדוק איחוד לקרן הפנסיה הפעילה. מבקשים את זה מהקרן המקבלת, וההעברה בחינם. "
            "בקרן לא פעילה גם הכיסוי הביטוחי (נכות ושארים) נגמר אחרי זמן מה."
        )
        en.append(
            "What to do: check a merge into the active pension fund. You ask the receiving fund and the move is free. "
            "An inactive fund's insurance cover (disability, survivors) also runs out after a while."
        )
    elif a["kind"] == "hishtalmut":
        he.append("מה לעשות: אפשר להעביר לקרן ההשתלמות הפעילה בחינם, והוותק נשמר.")
        en.append("What to do: it can move to the active study fund for free, and its seniority date is kept.")
    else:
        he.append("מה לעשות: לבדוק איחוד לקופה הפעילה. ההעברה בין קופות בחינם.")
        en.append("What to do: check a merge into the active fund. Moving between funds is free.")
    if fb is not None and fb > LOST_CONTACT_FEE_CAP_PCT:
        he.append(
            f"אם הקופה איבדה איתך קשר, החוק מגביל את דמי הניהול ל-{LOST_CONTACT_FEE_CAP_PCT}% מהצבירה, "
            f"וכאן רשום {fb}%. שווה לשאול את החברה."
        )
        en.append(
            f"If the fund lost contact with you, the law caps fees at {LOST_CONTACT_FEE_CAP_PCT}% of the balance, "
            f"and the file shows {fb}%. Worth asking the company."
        )
    return _finding(
        "inactive_account",
        "warn" if small or (fb or 0) > LOST_CONTACT_FEE_CAP_PCT else "info",
        a["member_id"], [a.get("id")],
        "חשבון בלי הפקדות", " ".join(he),
        "Account with no deposits", " ".join(en),
        balance_ils=round(bal, 2), months_without_deposit=months, yearly_fee_ils=yearly, small_balance=small,
    )


def _merge_target(lst: list[dict], today: date) -> dict:
    """Prefer an account that still gets deposits, then the lowest balance fee."""
    def key(a):
        active = is_inactive(a, today) is False
        fb = a.get("fee_balance_pct")
        return (0 if active else 1, fb if fb is not None else 99.0, -(a.get("balance_ils") or 0.0))
    return sorted(lst, key=key)[0]


def _merge_finding(member_id: int, kind: str, lst: list[dict], today: date) -> dict:
    target = _merge_target(lst, today)
    others = [a for a in lst if a is not target]
    total = sum(a.get("balance_ils") or 0.0 for a in lst)
    fees = [yearly_fee_ils(a) for a in lst]
    fees_known = sum(f for f in fees if f)
    kind_he = KIND_LABELS["he"].get(kind, kind)
    kind_en = KIND_LABELS["en"].get(kind, kind)
    target_why_he = "שעדיין מקבלת הפקדות" if is_inactive(target, today) is False else "עם דמי הניהול הנמוכים"
    target_why_en = "that still gets deposits" if is_inactive(target, today) is False else "with the lowest fees"
    he = [
        f"יש {len(lst)} חשבונות מסוג {kind_he} עם יתרה, בסך {_ils(total)}. כל אחד גובה דמי ניהול בנפרד"
        + (f" (בערך {_ils(fees_known)} בשנה ביחד)." if fees_known else "."),
        f"אפשר לבדוק איחוד של {', '.join(_label(a, 'he') for a in others)} לתוך {_label(target, 'he')}, {target_why_he}.",
    ]
    en = [
        f"There are {len(lst)} {kind_en} accounts with a balance, {_ils(total)} in all. Each charges its own fees"
        + (f" (roughly {_ils(fees_known)} a year together)." if fees_known else "."),
        f"A merge of {', '.join(_label(a, 'en') for a in others)} into {_label(target, 'en')}, {target_why_en}, is worth checking.",
    ]
    if kind == "pension":
        he.append("לפני איחוד פנסיה לוודא שהכיסוי הביטוחי בקרן המקבלת מתאים לכם.")
        en.append("Before merging pension funds, make sure the receiving fund's insurance cover suits you.")
    if kind == "managers_insurance":
        he.append("בביטוח מנהלים ישן לבדוק קודם אם יש מקדם קצבה מובטח, כי איחוד עלול לאבד אותו.")
        en.append("For old managers' insurance, first check for a guaranteed annuity factor, since a merge may lose it.")
    return _finding(
        "same_kind_accounts", "info", member_id, [a.get("id") for a in lst],
        f"כמה חשבונות {kind_he}", " ".join(he),
        f"Several {kind_en} accounts", " ".join(en),
        kind=kind, total_ils=round(total, 2), target_account_id=target.get("id"),
        yearly_fee_ils=round(fees_known, 2) if fees_known else None,
    )


def _fee_finding(a: dict, ex: dict) -> dict:
    fd, fb = ex["fee_deposit_pct"], ex["fee_balance_pct"]
    now_he, now_en, tgt_he, tgt_en = [], [], [], []
    if fd is not None:
        now_he.append(f"{fd:g}% מהפקדה")
        now_en.append(f"{fd:g}% of deposits")
        if fd > ex["target_deposit_pct"]:
            tgt_he.append(f"{ex['target_deposit_pct']:g}% מהפקדה")
            tgt_en.append(f"{ex['target_deposit_pct']:g}% of deposits")
    if fb is not None:
        now_he.append(f"{fb:g}% מצבירה")
        now_en.append(f"{fb:g}% of balance")
        if fb > ex["target_balance_pct"]:
            tgt_he.append(f"{ex['target_balance_pct']:g}% מצבירה")
            tgt_en.append(f"{ex['target_balance_pct']:g}% of balance")
    he = (
        f"ב{_label(a, 'he')} דמי הניהול הם {' ו-'.join(now_he)}. אם תורידו ל-{' ו-'.join(tgt_he)}, זה בערך "
        f"{_ils(ex['yearly_excess_ils'])} בשנה, וכ-{_ils(ex['excess_over_years_ils'])} יותר בעוד {ex['years']} שנים "
        f"(בהנחת תשואה של {PROJECTION_RETURN_PCT:g}% בשנה). "
        "מה לעשות: להתקשר לחברה ולבקש הורדה, או לעבור לקופה זולה יותר. זה מספר להשוואה, לא הצעה מחייבת."
    )
    en = (
        f"Fees on {_label(a, 'en')} are {' and '.join(now_en)}. Lowering them to {' and '.join(tgt_en)} is roughly "
        f"{_ils(ex['yearly_excess_ils'])} a year, and about {_ils(ex['excess_over_years_ils'])} more in {ex['years']} years "
        f"(assuming {PROJECTION_RETURN_PCT:g}% a year). What to do: call the company and ask for a cut, or move to a "
        "cheaper fund. This is a number to compare, not a binding offer."
    )
    return _finding(
        "high_fee", "warn", a["member_id"], [a.get("id")],
        "דמי ניהול גבוהים", he, "High fees", en,
        **{k: v for k, v in ex.items() if k not in ("fee_deposit_pct", "fee_balance_pct")},
    )


# ─── the yearly unclaimed-money check ────────────────────────────────────────


def last_check(checks: list[dict], member_id: int) -> dict | None:
    mine = [c for c in checks if c["member_id"] == member_id and c.get("checked_on")]
    return max(mine, key=lambda c: c["checked_on"]) if mine else None


def check_status(members: list[dict], checks: list[dict], today: date) -> list[dict]:
    out = []
    for m in members:
        last = last_check(checks, m["id"])
        due = last is None or (today - last["checked_on"]).days >= CHECK_EVERY_DAYS
        out.append({
            "member_id": m["id"],
            "display_name": m["display_name"],
            "last_checked_on": last["checked_on"] if last else None,
            "last_sources": (last or {}).get("sources") or [],
            "due": due,
            "history": sorted(
                [c for c in checks if c["member_id"] == m["id"]], key=lambda c: c["year"], reverse=True
            ),
        })
    return out


def check_reminders(members: list[dict], checks: list[dict], today: date) -> list[dict]:
    """One reminder a year per person who hasn't checked in the last 12 months."""
    out = []
    for s in check_status(members, checks, today):
        if not s["due"]:
            continue
        mid, name = s["member_id"], s["display_name"]
        last_he = f" הבדיקה האחרונה הייתה ב-{s['last_checked_on']:%d/%m/%Y}." if s["last_checked_on"] else ""
        last_en = f" The last check was on {s['last_checked_on']:%d/%m/%Y}." if s["last_checked_on"] else ""
        out.append({
            "key": f"har_hakesef:{today.year}:{mid}",
            "member_id": mid,
            "kind": "savings",
            "title_he": "בדיקה שנתית בהר הכסף",
            "body_he": (
                f"פעם בשנה שווה לבדוק אם יש ל{name} כסף שנשכח.{last_he} "
                "באתר משרד האוצר (חיפוש חסכונות פנסיוניים) בודקים פנסיה, גמל, השתלמות וביטוח חיים, "
                "ובהר הכסף 2 של בנק ישראל בודקים פיקדונות וחשבונות בנק רדומים. "
                "שני החיפושים בחינם ולוקחים כמה דקות. לא לשלם לאף חברה על חיפוש כזה. "
                "אחרי הבדיקה אפשר לרשום בדף הכספים מה נמצא."
            ),
            "title_en": "Yearly unclaimed-money check",
            "body_en": (
                f"Once a year it's worth checking whether {name} has forgotten money.{last_en} "
                "The Ministry of Finance pension savings search covers pension, provident and study funds and life "
                "insurance; the Bank of Israel's Har HaKesef 2 covers dormant bank accounts and deposits. "
                "Both are free and take a few minutes. Never pay a company for this search. "
                "Afterwards, note what you found on the finance page."
            ),
        })
    return out


# ─── the scan ────────────────────────────────────────────────────────────────


def scan(members: list[dict], accounts: list[dict], checks: list[dict], today: date) -> dict:
    findings: list[dict] = []
    by_member_kind: dict[tuple[int, str], list[dict]] = defaultdict(list)
    inactive_balance = 0.0
    inactive_count = 0
    yearly_excess = 0.0
    for a in accounts:
        bal = a.get("balance_ils") or 0.0
        if bal <= 0:
            continue
        if a["kind"] in INACTIVE_KINDS and is_inactive(a, today):
            findings.append(_inactive_finding(a, today))
            inactive_balance += bal
            inactive_count += 1
        if a["kind"] in MERGE_KINDS:
            by_member_kind[(a["member_id"], a["kind"])].append(a)
        ex = fee_excess(a)
        if ex:
            findings.append(_fee_finding(a, ex))
            yearly_excess += ex["yearly_excess_ils"]
    merge_groups = 0
    for (mid, kind), lst in by_member_kind.items():
        if len(lst) > 1:
            findings.append(_merge_finding(mid, kind, lst, today))
            merge_groups += 1
    order = {"warn": 0, "info": 1}
    findings.sort(key=lambda f: (order.get(f["level"], 2), f["member_id"] or 0, f["code"]))
    status = check_status(members, checks, today)
    return {
        "findings": findings,
        "summary": {
            "inactive_count": inactive_count,
            "inactive_balance_ils": round(inactive_balance, 2),
            "merge_groups": merge_groups,
            "high_fee_count": sum(1 for f in findings if f["code"] == "high_fee"),
            "yearly_fee_excess_ils": round(yearly_excess, 2),
            "checks_due": sum(1 for s in status if s["due"]),
        },
        "checks": status,
        "links": {"gov": GOV_SEARCH_URL, "boi": BOI_SEARCH_URL},
        "assumptions": {
            "inactive_after_days": INACTIVE_AFTER_DAYS,
            "small_balance_ils": SMALL_BALANCE_ILS,
            "projection_return_pct": PROJECTION_RETURN_PCT,
            "fee_thresholds": {k: {"deposit_pct": v[0], "balance_pct": v[1]} for k, v in FEE_THRESHOLDS.items()},
        },
    }


def brief_lines(result: dict, lang: str | None, today: date | None = None) -> list[str]:
    """At most two short lines for the weekly brief; [] when there's nothing.

    The "check Har HaKesef" nudge shows only in the first week of the month, so
    an unchecked year doesn't repeat in every Sunday brief.
    """
    s = result["summary"]
    he = lang == "he"
    out: list[str] = []
    parts_he, parts_en = [], []
    if s["inactive_count"]:
        n = s["inactive_count"]
        parts_he.append(
            ("חשבון אחד" if n == 1 else f"{n} חשבונות") + f" בלי הפקדות ({_ils(s['inactive_balance_ils'])})"
        )
        parts_en.append(f"{s['inactive_count']} accounts with no deposits ({_ils(s['inactive_balance_ils'])})")
    if s["merge_groups"]:
        g = s["merge_groups"]
        parts_he.append("סוג קופה אחד שאפשר לאחד" if g == 1 else f"{g} סוגי קופות שאפשר לאחד")
        parts_en.append(f"{s['merge_groups']} kinds of fund that could be merged")
    if s["yearly_fee_excess_ils"]:
        parts_he.append(f"בערך {_ils(s['yearly_fee_excess_ils'])} בשנה בדמי ניהול מעל המקובל")
        parts_en.append(f"roughly {_ils(s['yearly_fee_excess_ils'])} a year in fees above the usual")
    if parts_he:
        out.append(
            ("כסף שאולי נשכח: " + ", ".join(parts_he) + ". הערכה מהקובץ האחרון, הפרטים בדף הכספים.")
            if he else
            ("Money that may be forgotten: " + ", ".join(parts_en) + ". An estimate from the last file; details on the finance page.")
        )
    if s["checks_due"] and (today is None or today.day <= 7):
        out.append(
            "עוד לא בדקתם השנה בהר הכסף אם יש כסף שנשכח. זה בחינם ולוקח כמה דקות."
            if he else
            "You haven't checked this year for unclaimed money (Har HaKesef). It's free and takes a few minutes."
        )
    return out
