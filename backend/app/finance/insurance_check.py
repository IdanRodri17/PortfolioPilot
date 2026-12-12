"""
V40: duplicate insurance check ("כפל ביטוחים").

Pure functions over plain dicts (the same dicts `load_household` returns), so
the rules are easy to test and reuse in the brief later.

What it finds, per household member:
  1. surgery_vs_shaban    a private surgery policy "from the first shekel" (or of
                          unknown model) while the member has a שב"ן plan.
  2. duplicate_indemnity  2+ live policies of the same INDEMNITY kind (surgery in
                          Israel, surgery abroad, transplants, drugs). Indemnity
                          pays back actual costs, so one expense is reimbursed
                          once: the second premium buys little or nothing.
  3. duplicate_compensation 2+ policies of the same COMPENSATION kind (critical
                          illness, personal accidents, life). These each pay
                          their fixed sum, so it's not waste by definition, only
                          worth checking that the total is what's needed.
  4. mortgage_life        life cover for the mortgage next to another life policy.
  5. pension_cover        a pension fund (which includes survivors' and disability
                          cover paid from the deposits) next to private life or
                          disability policies.

This is information and questions, never advice to cancel: only the policy text
decides what overlaps, and cancelling can make it hard to get the same terms
back. Every rule points to the official source it rests on (SOURCES), checked
on CHECKED_ON. Rules change: re-check the sources once a year.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from app.finance.logic import monthly_premium

CHECKED_ON = date(2026, 12, 12)

# ─── household health-fund facts (entered by the user) ───────────────────────

KUPOT: dict[str, dict] = {
    "clalit": {"label": "כללית", "tiers": {"basic": "כללית מושלם", "top": "מושלם פלטינום"}},
    "maccabi": {"label": "מכבי", "tiers": {"basic": "מכבי זהב", "top": "מכבי שלי"}},
    "meuhedet": {"label": "מאוחדת", "tiers": {"basic": "מאוחדת עדיף", "top": "מאוחדת שיא"}},
    "leumit": {"label": "לאומית", "tiers": {"basic": "לאומית כסף", "top": "לאומית זהב"}},
    "unknown": {"label": "לא ידוע", "tiers": {}},
}
SHABAN_TIERS: dict[str, str] = {
    "none": "אין שב\"ן",
    "basic": "שב\"ן רובד ראשון",
    "top": "שב\"ן רובד עליון",
    "unknown": "לא ידוע",
}
HAS_SHABAN = ("basic", "top")

# ─── official sources (each rule cites one or more) ──────────────────────────

SOURCES: dict[str, dict] = {
    "kz_cancel": {
        "title": "כל זכות: ביטול פוליסת ביטוח בריאות על ידי המבוטח",
        "url": "https://www.kolzchut.org.il/he/%D7%91%D7%99%D7%98%D7%95%D7%9C_%D7%A4%D7%95%D7%9C%D7%99%D7%A1%D7%AA_%D7%91%D7%99%D7%98%D7%95%D7%97_%D7%91%D7%A8%D7%99%D7%90%D7%95%D7%AA_%D7%A2%D7%9C_%D7%99%D7%93%D7%99_%D7%94%D7%9E%D7%91%D7%95%D7%98%D7%97",
    },
    "cma_2023_1_2": {
        "title": "רשות שוק ההון, חוזר ביטוח בריאות 2023-1-2 (7.2.2023)",
        "url": "https://www.gov.il/BlobFolder/dynamiccollectorresultitem/notice-2022-7-2-2/he/Health-Insurance-Circular-pdf-07-02-2023.pdf",
    },
    "cma_codex": {
        "title": "רשות שוק ההון, החוזר המאוחד שער 6 חלק 3 (ביטוח בריאות)",
        "url": "https://www.gov.il/BlobFolder/guide/information-entities-codex/he/Gate6_Part3_InsuranceContract.pdf",
    },
    "kz_mortgage": {
        "title": "כל זכות: ביטוח משכנתא",
        "url": "https://www.kolzchut.org.il/he/%D7%91%D7%99%D7%98%D7%95%D7%97_%D7%9E%D7%A9%D7%9B%D7%A0%D7%AA%D7%90",
    },
    "kz_pension_cover": {
        "title": "כל זכות: כיסוי ביטוחי במסגרת הביטוח הפנסיוני",
        "url": "https://www.kolzchut.org.il/he/%D7%9B%D7%99%D7%A1%D7%95%D7%99_%D7%91%D7%99%D7%98%D7%95%D7%97%D7%99_%D7%91%D7%9E%D7%A1%D7%92%D7%A8%D7%AA_%D7%94%D7%91%D7%99%D7%98%D7%95%D7%97_%D7%94%D7%A4%D7%A0%D7%A1%D7%99%D7%95%D7%A0%D7%99",
    },
    "bizportal_double": {
        "title": "ביזפורטל: כפל ביטוחים, שיפוי מול פיצוי (כתבה, לא מקור רשמי)",
        "url": "https://www.bizportal.co.il/guides/news/article/20038738",
    },
}

# What the user should know before changing anything. Static, each with a source.
CANCEL_RULES: list[dict] = [
    {
        "text": "אפשר לבטל ביטוח בריאות פרטי בכל עת, בהודעה לחברת הביטוח או לסוכן: במייל, באזור האישי באתר או בטלפון.",
        "source": "kz_cancel",
    },
    {
        "text": "הפוליסה מתבטלת תוך 3 ימים מההודעה, וחברת הביטוח צריכה לשלוח אישור מיד על קבלת ההודעה.",
        "source": "kz_cancel",
    },
    {
        "text": "פוליסת ניתוחים אפשר לבטל לבד, בלי לבטל את שאר הפוליסות.",
        "source": "cma_2023_1_2",
    },
    {
        "text": "אפשר לבקש מחברת הביטוח לעבור לפוליסה המעודכנת שלה (למשל משלים שב\"ן) עם רציפות ביטוחית. החברה רשאית לבדוק מצב רפואי רק לכיסויים שלא היו לכם קודם.",
        "source": "cma_2023_1_2",
    },
    {
        "text": "בביטוח שיניים, ביטול בשלוש השנים הראשונות יכול לחייב החזר לחברה אם קיבלתם יותר ממה ששילמתם.",
        "source": "cma_codex",
    },
    {
        "text": "לבטל רק אחרי שהפוליסה שנשארת או החדשה כבר בתוקף. קנייה מחדש יכולה להוסיף החרגות על מצב רפואי קיים.",
        "source": "bizportal_double",
    },
    {
        "text": "פוליסה קבוצתית דרך העבודה נגמרת כשעוזבים את מקום העבודה, אז כדאי לבדוק מה נשאר אחריה.",
        "source": "bizportal_double",
    },
    {
        "text": "ביטוח חיים למשכנתא: אפשר לעבור חברה בכל שלב בלי עמלה, והבנק בודק פוליסה פרטית תוך 14 יום.",
        "source": "kz_mortgage",
    },
]

DISCLAIMER = (
    "זה מידע ושאלות לבדיקה, לא ייעוץ ביטוחי ולא המלצה לבטל. רק נוסח הפוליסה קובע מה חופף, "
    "ולכן כדאי לשאול את חברת הביטוח או את הסוכן לפני כל שינוי."
)

# ─── classification ──────────────────────────────────────────────────────────

CATEGORY_LABELS: dict[str, str] = {
    "surgery_il": "ניתוחים בארץ",
    "surgery_abroad": "ניתוחים בחו\"ל",
    "transplants": "השתלות",
    "drugs": "תרופות",
    "critical_illness": "מחלות קשות",
    "personal_accidents": "תאונות אישיות",
    "life": "ביטוח חיים",
    "mortgage_life": "ביטוח חיים למשכנתא",
    "disability": "אובדן כושר עבודה",
    "long_term_care": "סיעודי",
    "dental": "שיניים",
    "health_other": "בריאות (אחר)",
    "other": "אחר",
}
INDEMNITY = ("surgery_il", "surgery_abroad", "transplants", "drugs")
COMPENSATION = ("critical_illness", "personal_accidents", "life")

_QUOTES = re.compile(r"[\"'׳״`]")


def _text(p: dict) -> str:
    raw = " ".join(str(p.get(k) or "") for k in ("main_branch", "sub_branch", "product_type"))
    return re.sub(r"\s+", " ", _QUOTES.sub("", raw)).strip().lower()


def classify(p: dict) -> str:
    """The cover type of one policy, from its branch / product text."""
    t = _text(p)
    if "משכנתא" in t or "mortgage" in t:
        return "mortgage_life"
    if "אובדן כושר" in t or "אכע" in t or "disability" in t:
        return "disability"
    if "סיעוד" in t:
        return "long_term_care"
    if "מחלות קשות" in t or "מחלה קשה" in t or "סרטן" in t or "critical" in t:
        return "critical_illness"
    if "תאונות אישיות" in t or "תאונה אישית" in t:
        return "personal_accidents"
    if "השתל" in t:
        return "transplants"
    if "תרופ" in t:
        return "drugs"
    if "ניתוח" in t or "surgery" in t:
        if re.search(r"(^|\s|ב)חול(\s|$)", t) or "abroad" in t:
            return "surgery_abroad"
        return "surgery_il"
    if "שיניים" in t or "dental" in t:
        return "dental"
    if "ריסק" in t or "חיים" in t or "מוות" in t or "life" in t:
        return "life"
    if "בריאות" in t or "health" in t:
        return "health_other"
    return "other"


def surgery_model(p: dict) -> str:
    """first_shekel | supplementary | unknown, from the policy text."""
    t = _text(p)
    if "משלים" in t or "שבן" in t:
        return "supplementary"
    if "שקל ראשון" in t or "מהשקל" in t or "שקל הראשון" in t or "first shekel" in t:
        return "first_shekel"
    return "unknown"


def is_group(p: dict) -> bool:
    return "קבוצ" in str(p.get("plan_class") or "") or "group" in str(p.get("plan_class") or "").lower()


def is_live(p: dict, today: date) -> bool:
    end = p.get("end_date")
    return end is None or end >= today


def yearly_premium(p: dict) -> float:
    return round(monthly_premium(p) * 12, 2)


# ─── the check ───────────────────────────────────────────────────────────────


def _brief(p: dict) -> dict:
    return {
        "id": p.get("id"),
        "provider": p.get("provider"),
        "policy_ref": p.get("policy_ref"),
        "category": p["_category"],
        "category_label": CATEGORY_LABELS[p["_category"]],
        "group": is_group(p),
        "yearly_ils": p["_yearly"],
    }


def _overlap(kind, severity, member, title, body, policies, questions, sources, saving=None, extra_cost=0.0):
    cost = round(sum(p["_yearly"] for p in policies) + extra_cost, 2)
    return {
        "key": f"{kind}:{member['id']}:" + ",".join(str(p.get("id")) for p in policies),
        "kind": kind,
        "severity": severity,
        "member_id": member["id"],
        "member_name": member.get("display_name"),
        "title": title,
        "body": body,
        "policies": [_brief(p) for p in policies],
        "yearly_cost_ils": cost,
        "possible_saving_ils": saving,
        "questions": questions,
        "sources": [{"key": k, **SOURCES[k]} for k in sources],
    }


def _nis(x: float) -> str:
    return f"₪{round(x):,}"


def _providers(ps: list[dict]) -> str:
    return ", ".join(sorted({str(p.get("provider") or "לא ידוע") for p in ps}))


def check_household(
    members: list[dict],
    policies: list[dict],
    accounts: list[dict],
    plans: dict[int, dict],
    today: date,
) -> dict:
    """Overlaps for a household. `plans` maps member_id -> health-plan dict."""
    live: list[dict] = []
    for p in policies:
        if not is_live(p, today):
            continue
        q = dict(p)
        q["_category"] = classify(p)
        q["_yearly"] = yearly_premium(p)
        live.append(q)

    by_member: dict[int, list[dict]] = defaultdict(list)
    for p in live:
        by_member[p.get("member_id")].append(p)
    pension_members = {
        a.get("member_id")
        for a in accounts
        if a.get("kind") == "pension" and a.get("is_active") is not False
    }

    overlaps: list[dict] = []
    needs_plan: list[int] = []
    manual_mortgage_total = 0.0

    for m in members:
        mid = m["id"]
        mine = by_member.get(mid, [])
        plan = plans.get(mid) or {}
        tier = plan.get("shaban_tier") or "unknown"
        cats: dict[str, list[dict]] = defaultdict(list)
        for p in mine:
            cats[p["_category"]].append(p)

        # 1. private surgery vs שב"ן
        surgery = cats.get("surgery_il", [])
        if surgery and tier == "unknown":
            needs_plan.append(mid)
        if surgery and tier in HAS_SHABAN:
            first = [p for p in surgery if surgery_model(p) == "first_shekel"]
            unknown = [p for p in surgery if surgery_model(p) == "unknown"]
            questions = [
                "האם פוליסת הניתוחים שלי היא \"משלים שב\"ן\" או \"מהשקל הראשון\"?",
                "כמה תעלה אותה פוליסה במודל משלים שב\"ן, עם השתתפות עצמית של 5,000 ₪ ובלי? הסוכן חייב להציג את שתי האפשרויות.",
                "אם אעבור למשלים שב\"ן, האם נשמרת רציפות ביטוחית ואילו כיסויים ייבדקו מחדש?",
                "מה קורה אם בעתיד אעזוב את השב\"ן? (עם הרחבה מתאימה יש 60 יום לבקש לעבור לשקל ראשון.)",
            ]
            srcs = ["cma_2023_1_2", "cma_codex"]
            if first:
                overlaps.append(
                    _overlap(
                        "surgery_vs_shaban", "warn", m,
                        f"ניתוחים מהשקל הראשון לצד שב\"ן ({_providers(first)})",
                        "יש לך שב\"ן, וגם פוליסת ניתוחים פרטית שמשלמת מהשקל הראשון. השב\"ן כבר נותן ניתוחים בארץ "
                        "עם בחירת מנתח (עם השתתפות עצמית), אז חלק מהכיסוי הפרטי כנראה חופף. פוליסה במודל משלים שב\"ן "
                        f"זולה יותר בדרך כלל. הפוליסה הזאת עולה {_nis(sum(p['_yearly'] for p in first))} בשנה.",
                        first, questions, srcs,
                    )
                )
            if unknown:
                overlaps.append(
                    _overlap(
                        "surgery_vs_shaban", "info", m,
                        f"לבדוק את מודל פוליסת הניתוחים ({_providers(unknown)})",
                        "יש לך שב\"ן, ובקובץ לא כתוב אם פוליסת הניתוחים היא משלים שב\"ן או מהשקל הראשון. "
                        "אם היא מהשקל הראשון, חלק ממנה כנראה חופף לשב\"ן.",
                        unknown, questions, srcs,
                    )
                )

        # 2. same indemnity cover twice
        for cat in INDEMNITY:
            lst = cats.get(cat, [])
            if len(lst) < 2:
                continue
            total = sum(p["_yearly"] for p in lst)
            saving = round(total - max(p["_yearly"] for p in lst), 2)
            questions = [
                "האם שתי הפוליסות מכסות את אותו הדבר, או שכל אחת מכסה משהו אחר (תקרה, רשימת מנתחים, תרופות)?",
                "איזו מהן עדיפה לי, ומה אאבד אם תישאר רק אחת?",
                "האם יש החרגות על מצב רפואי קיים באחת מהן, שלא יהיו בשנייה?",
            ]
            if any(is_group(p) for p in lst):
                questions.append("אחת הפוליסות קבוצתית דרך העבודה. מה יישאר לי אם אעזוב את מקום העבודה?")
            overlaps.append(
                _overlap(
                    "duplicate_indemnity", "warn", m,
                    f"{len(lst)} פוליסות {CATEGORY_LABELS[cat]} ({_providers(lst)})",
                    f"זה כיסוי של החזר הוצאות (שיפוי), אז על אותה הוצאה מקבלים החזר פעם אחת בלבד, מחברה אחת. "
                    f"יחד הן עולות {_nis(total)} בשנה. אם תישאר רק היקרה מביניהן, זה בערך {_nis(saving)} פחות בשנה.",
                    lst, questions, ["bizportal_double", "cma_2023_1_2"], saving=saving,
                )
            )

        # 3. same compensation cover twice (each pays; info only)
        for cat in COMPENSATION:
            lst = cats.get(cat, [])
            if len(lst) < 2:
                continue
            total = sum(p["_yearly"] for p in lst)
            overlaps.append(
                _overlap(
                    "duplicate_compensation", "info", m,
                    f"{len(lst)} פוליסות {CATEGORY_LABELS[cat]} ({_providers(lst)})",
                    f"בכיסוי כזה כל פוליסה משלמת את הסכום שלה, אז זה לא בהכרח בזבוז. שווה לבדוק שהסכום הכולל "
                    f"הוא מה שצריך. יחד הן עולות {_nis(total)} בשנה.",
                    lst,
                    [
                        "מה סכום הביטוח בכל פוליסה, וכמה יחד?",
                        "האם הסכום הכולל מתאים למה שאני צריך היום?",
                        "אם אחת קבוצתית דרך העבודה: מה יישאר לי אם אעזוב?",
                    ],
                    ["bizportal_double"],
                )
            )

        # 4. mortgage life cover next to another life policy
        mortgage = cats.get("mortgage_life", [])
        manual = bool(plan.get("mortgage_life_via_bank"))
        manual_yearly = round((plan.get("mortgage_life_monthly_ils") or 0) * 12, 2) if manual and not mortgage else 0.0
        manual_mortgage_total += manual_yearly
        if (mortgage or manual) and cats.get("life"):
            life = cats["life"]
            involved = mortgage + life
            overlaps.append(
                _overlap(
                    "mortgage_life", "info", m,
                    "ביטוח חיים למשכנתא לצד ביטוח חיים אחר",
                    "יש ביטוח חיים למשכנתא וגם פוליסת חיים נוספת. שתיהן משלמות במקרה מוות, אז שווה לבדוק אם "
                    "הסכום הכולל מתאים, ואם אפשר להסתדר עם פוליסה אחת. "
                    f"יחד הן עולות {_nis(sum(p['_yearly'] for p in involved) + manual_yearly)} בשנה.",
                    involved,
                    [
                        "האם הבנק יקבל את פוליסת החיים הקיימת שלי (בשעבוד לבנק) במקום פוליסה נפרדת למשכנתא?",
                        "מה סכום הביטוח שהבנק דורש היום, לפי יתרת ההלוואה?",
                        "כמה תעלה פוליסת חיים למשכנתא בחברה אחרת? אפשר לעבור בכל שלב בלי עמלה.",
                    ],
                    ["kz_mortgage"],
                    extra_cost=manual_yearly,
                )
            )

        # 5. pension fund cover next to private life / disability
        private = cats.get("life", []) + cats.get("disability", [])
        if mid in pension_members and private:
            overlaps.append(
                _overlap(
                    "pension_cover", "info", m,
                    "כיסוי בקרן הפנסיה לצד ביטוח חיים או אובדן כושר פרטי",
                    "קרן פנסיה כוללת ביטוח שאירים ונכות שמשולם מתוך ההפקדות. יש לך גם ביטוח פרטי מאותו סוג, "
                    f"שעולה {_nis(sum(p['_yearly'] for p in private))} בשנה. שווה לבדוק כמה כל אחד משלם ואם הם משתלבים.",
                    private,
                    [
                        "כמה תשלם לי קרן הפנסיה במקרה נכות, וכמה לשאירים במקרה מוות?",
                        "האם פוליסת אובדן כושר העבודה הפרטית מקזזת את מה שהפנסיה משלמת?",
                        "האם הסכום הכולל, פנסיה ופוליסה פרטית, מתאים למשפחה היום?",
                    ],
                    ["kz_pension_cover"],
                )
            )

    order = {"warn": 0, "info": 1}
    overlaps.sort(key=lambda o: (order[o["severity"]], -o["yearly_cost_ils"]))

    seen: set = set()
    in_warn = 0.0
    for o in overlaps:
        if o["severity"] != "warn":
            continue
        for p in o["policies"]:
            if p["id"] not in seen:
                seen.add(p["id"])
                in_warn += p["yearly_ils"]

    return {
        "overlaps": overlaps,
        "needs_plan": needs_plan,
        "totals": {
            "yearly_premiums_ils": round(sum(p["_yearly"] for p in live) + manual_mortgage_total, 2),
            "yearly_in_overlaps_ils": round(in_warn, 2),
            "live_policies": len(live),
        },
        "cancel_rules": [{**r, **{"source_title": SOURCES[r["source"]]["title"], "source_url": SOURCES[r["source"]]["url"]}} for r in CANCEL_RULES],
        "disclaimer": DISCLAIMER,
        "checked_on": CHECKED_ON,
    }


def plan_options() -> dict:
    """Choices for the health-fund form."""
    return {
        "kupot": [{"value": k, "label": v["label"], "tiers": v["tiers"]} for k, v in KUPOT.items()],
        "tiers": [{"value": k, "label": v} for k, v in SHABAN_TIERS.items()],
    }
