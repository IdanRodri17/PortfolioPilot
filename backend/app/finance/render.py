"""Formatting for household-finance reminders and brief lines (V32). Pure."""

from html import escape



def _lang(lang: str | None) -> str:
    return "he" if lang == "he" else "en"


def _ils(v: float) -> str:
    return f"₪{v:,.0f}"


def _due_and_source(r: dict, L: str, html_link: bool = True) -> str:
    """V42: "by dd/mm/yyyy · source" under a reminder that has them."""
    parts = []
    due = r.get("due_date")
    if due:
        parts.append(f"עד {due:%d/%m/%Y}" if L == "he" else f"By {due:%d/%m/%Y}")
    url = r.get("source_url")
    if url and html_link:
        parts.append(f'<a href="{escape(url)}">{"מקור" if L == "he" else "Source"}</a>')
    return " · ".join(parts)


def render_reminders_telegram(reminders: list[dict], base_url: str, lang: str | None) -> str:
    L = _lang(lang)
    head = "<b>PortfolioPilot</b> — " + ("תזכורות כספים" if L == "he" else "household finance reminders")
    lines = [head, ""]
    for r in reminders:
        lines.append(f"<b>{escape(r[f'title_{L}'])}</b>")
        lines.append(escape(r[f"body_{L}"]))
        extra = _due_and_source(r, L)
        if extra:
            lines.append(extra)
        lines.append("")
    link = "לפתוח את דף הכספים" if L == "he" else "Open household finance"
    lines.append(f'<a href="{escape(base_url)}/finance">{link} →</a>')
    return "\n".join(lines)


def render_reminders_email(reminders: list[dict], base_url: str, lang: str | None) -> str:
    L = _lang(lang)
    direction = "rtl" if L == "he" else "ltr"
    title = "תזכורות כספים" if L == "he" else "Household finance reminders"
    cards = "".join(
        '<div style="border:1px solid #e5e0d6;border-radius:10px;padding:14px 16px;margin:0 0 10px;">'
        f'<div style="font-weight:600;margin-bottom:4px;">{escape(r[f"title_{L}"])}</div>'
        f'<div style="line-height:1.55;">{escape(r[f"body_{L}"])}</div>'
        + (f'<div style="margin-top:6px;font-size:13px;color:#6b665d;">{_due_and_source(r, L)}</div>' if _due_and_source(r, L) else "")
        + "</div>"
        for r in reminders
    )
    link = "לפתוח את דף הכספים" if L == "he" else "Open household finance"
    return (
        f'<!DOCTYPE html><html lang="{L}" dir="{direction}"><head><meta charset="utf-8">'
        f"<title>{title}</title></head>"
        f'<body style="margin:0;padding:24px;background:#f7f4ee;font-family:Arial,sans-serif;color:#1f1d1a;">'
        f'<div style="max-width:600px;margin:0 auto;background:#fff;border:1px solid #e5e0d6;border-radius:16px;padding:24px;">'
        f'<h2 style="margin:0 0 16px;font-size:18px;">PortfolioPilot · {title}</h2>{cards}'
        f'<p><a href="{escape(base_url)}/finance">{link} →</a></p></div></body></html>'
    )


def finance_brief_lines(summary: dict, flags: list[dict], reminders: list[dict], lang: str | None) -> list[str]:
    """A few plain lines for the weekly brief (see app/finance/brief.py)."""
    L = _lang(lang)
    h = summary["household"]
    if not h["savings_total_ils"] and not h["monthly_premiums_ils"]:
        return []
    out = []
    if L == "he":
        out.append(f"חסכונות ארוכי טווח של משק הבית: {_ils(h['savings_total_ils'])}.")
        if h["growth_known"]:
            sign = "+" if h["growth_ils"] >= 0 else "-"
            out.append(f"שינוי מאז הייבוא הקודם: {sign}{_ils(abs(h['growth_ils']))}.")
        if h.get("estimate_known"):
            sign = "+" if h["estimate_change_ils"] >= 0 else "-"
            rough = " (בפנסיה ההערכה גסה יותר)" if h.get("estimate_rough") else ""
            out.append(
                f"הערכה לפי התשואות הרשמיות עד {h['estimate_as_of']:%m/%Y}: "
                f"{_ils(h['estimated_total_ils'])} ({sign}{_ils(abs(h['estimate_change_ils']))} מאז הייבוא){rough}."
            )
        if h["monthly_premiums_ils"]:
            out.append(f"ביטוחים: {_ils(h['monthly_premiums_ils'])} בחודש.")
        warn = [f for f in flags if f["level"] == "warn"]
        if warn:
            out.append(f"{len(warn)} דברים שכדאי לבדוק בדף הכספים.")
        if reminders:
            out.append("תזכורת: " + reminders[0]["title_he"] + ".")
    else:
        out.append(f"Household long-term savings: {_ils(h['savings_total_ils'])}.")
        if h["growth_known"]:
            sign = "+" if h["growth_ils"] >= 0 else "-"
            out.append(f"Change since the previous import: {sign}{_ils(abs(h['growth_ils']))}.")
        if h.get("estimate_known"):
            sign = "+" if h["estimate_change_ils"] >= 0 else "-"
            rough = " (rougher for pension funds)" if h.get("estimate_rough") else ""
            out.append(
                f"Estimate from official track returns through {h['estimate_as_of']:%m/%Y}: "
                f"{_ils(h['estimated_total_ils'])} ({sign}{_ils(abs(h['estimate_change_ils']))} since the import){rough}."
            )
        if h["monthly_premiums_ils"]:
            out.append(f"Insurance: {_ils(h['monthly_premiums_ils'])} a month.")
        warn = [f for f in flags if f["level"] == "warn"]
        if warn:
            out.append(f"{len(warn)} things worth checking on the finance page.")
        if reminders:
            out.append("Reminder: " + reminders[0]["title_en"] + ".")
    return out

