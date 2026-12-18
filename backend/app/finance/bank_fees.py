"""
V48: the bank fee reform, against what the household pays. Pure functions.

Bank of Israel press release 21/06/2026 and the SuperMarker guide (circular
ח-06-2851), checked 12/12/2026:
  - From 1/10/2026 a debit card (דביט) costs at most 7 ₪ a month.
  - From 1/7/2027 the fee tracks end. One monthly "ניהול חשבון תשלום" fee:
    at most 10 ₪ for up to 100 actions, at most 5 ₪ for 0-2 actions, and at
    most 1 ₪ for each action above 100. Branch and digital count the same.
    Everyone moves automatically; banks may move earlier and may charge less.
  - Credit card fees and overdraft interest don't change.

Only "worth checking": the household reads its fees off the statement or the
yearly bank summary (תעודת זהות בנקאית), and the bank's own price list rules.
"""

from __future__ import annotations

from datetime import date

DEBIT_CAP = 7.0
DEBIT_FROM = date(2026, 10, 1)
REFORM_FROM = date(2027, 7, 1)
CAP_FEW, CAP_BASE, PER_EXTRA, FEW_ACTIONS, BASE_ACTIONS = 5.0, 10.0, 1.0, 2, 100
MIN_YEARLY_GAP = 24  # ₪ a year before it's worth a word

SOURCES = {
    "boi": "https://www.boi.org.il/publications/pressreleases/21-06-2026/",
    "guide": "https://www.supermarker.themarker.com/Account/BankFeesReform2027.aspx",
}


def account_cap(actions: int | None) -> float:
    """The most the new single fee may be, for this many actions a month."""
    if actions is None:
        return CAP_BASE
    if actions <= FEW_ACTIONS:
        return CAP_FEW
    if actions <= BASE_ACTIONS:
        return CAP_BASE
    return CAP_BASE + PER_EXTRA * (actions - BASE_ACTIONS)


def _nis(n: float) -> str:
    return f"{n:,.2f}".rstrip("0").rstrip(".") + " ₪"


def check(c: dict | None, today: date) -> dict:
    c = c or {}
    acct, debit, actions = c.get("account_fee_ils"), c.get("debit_fee_ils"), c.get("monthly_actions")
    findings = []
    if debit is not None and debit > DEBIT_CAP and today >= DEBIT_FROM:
        findings.append({
            "code": "debit_over_cap",
            "yearly_ils": round((debit - DEBIT_CAP) * 12),
            "body_he": f"כרטיס הדביט עולה {_nis(debit)} בחודש, ומ-1.10.2026 המחיר המרבי הוא {_nis(DEBIT_CAP)}. כדאי לבדוק בדף החשבון ולפנות לבנק.",
        })
    cap = account_cap(actions)
    if acct is not None and acct > cap:
        gap = round((acct - cap) * 12)
        if today >= REFORM_FROM:
            findings.append({
                "code": "account_over_cap",
                "yearly_ils": gap,
                "body_he": f"עמלת העו\"ש היא {_nis(acct)} בחודש, ומ-1.7.2027 המחיר המרבי"
                f"{'' if actions is None else f' ל-{actions} פעולות'} הוא {_nis(cap)}. כדאי לבדוק בדף החשבון ולפנות לבנק.",
            })
        elif gap >= MIN_YEARLY_GAP:
            findings.append({
                "code": "account_will_drop",
                "yearly_ils": gap,
                "body_he": f"עמלת העו\"ש היא {_nis(acct)} בחודש. מ-1.7.2027 היא תהיה לכל היותר {_nis(cap)}"
                f"{'' if actions is None else f' ל-{actions} פעולות'}, כלומר עד כ-{gap:,} ₪ פחות בשנה. "
                "עד אז כדאי לבדוק עם הבנק אם יש מסלול זול יותר שמתאים למספר הפעולות שלכם.",
            })
    return {
        "bank_name": c.get("bank_name"),
        "account_fee_ils": acct,
        "debit_fee_ils": debit,
        "monthly_actions": actions,
        "account_cap_ils": cap,
        "debit_cap_ils": DEBIT_CAP,
        "reform_from": REFORM_FROM,
        "reform_live": today >= REFORM_FROM,
        "findings": findings,
        "no_fees": acct == 0 and (debit or 0) == 0,
        "sources": SOURCES,
    }


def reminders(view: dict, member_id: int | None, today: date) -> list[dict]:
    half = 1 if today.month <= 6 else 2
    out = []
    for f in view["findings"]:
        if f["yearly_ils"] < MIN_YEARLY_GAP:
            continue
        out.append({
            "key": f"bankfee:{f['code']}:{today.year}H{half}",
            "member_id": member_id,
            "kind": "savings",
            "title_he": "עמלות בנק",
            "body_he": f["body_he"],
            "title_en": "Bank fees",
            "body_en": "The bank fee reform caps a debit card at 7 ILS a month (from Oct 2026) and the account fee at "
                       "10 ILS for up to 100 actions (from Jul 2027). What you pay is above that: worth checking with the bank.",
            "source_url": SOURCES["guide"],
        })
    if (view["account_fee_ils"] or 0) > 0 and today.year == REFORM_FROM.year and today.month in (7, 8):
        out.append({
            "key": "bankfee:reform_live:2027",
            "member_id": member_id,
            "kind": "savings",
            "title_he": "רפורמת העמלות נכנסה לתוקף",
            "body_he": "מ-1.7.2027 עמלת העו\"ש היא עמלה אחת: עד 10 ₪ בחודש ל-100 פעולות, ועד 5 ₪ למי שעושה עד 2 פעולות. "
                       "כדאי לבדוק בדף החשבון הראשון אחרי יולי שהעמלה ירדה.",
            "title_en": "The bank fee reform is live",
            "body_en": "From Jul 1 2027 the account fee is one fee: at most 10 ILS a month for 100 actions. Check the first statement after July.",
            "source_url": SOURCES["boi"],
        })
    return out
