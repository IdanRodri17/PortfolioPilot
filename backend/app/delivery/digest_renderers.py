"""Render the daily pulse and weekly brief (V31) for Telegram and email.

Pure functions of (facts, narrative). Every number comes from `facts`
(computed in Python); `narrative` adds only words, already checked by the
graph's number guardrail. A missing narrative (LLM down, or everything it wrote
failed the check) still renders a complete message, just without the "why".

Telegram uses parse_mode=HTML (like renderers.py). Hebrew lines open with a
Hebrew word so Telegram lays the paragraph out right-to-left.
"""

from __future__ import annotations

import html
import re

from app.delivery.renderers import (
    _BORDER,
    _CARD_BG,
    _EMERALD,
    _FAINT,
    _FONT,
    _INK,
    _MUTED,
    _PAGE_BG,
    _ROSE,
    _html_attrs,
    _pct,
    _usd,
)

_S: dict[str, dict[str, str]] = {
    "en": {
        "pulse_title": "☀️ <b>Daily pulse</b> · {date}",
        "brief_title": "📊 <b>Weekly brief</b> · {date}",
        "pulse_tag": "daily pulse",
        "brief_tag": "weekly brief",
        "finance": "💼 Household finance",
        "value": "Portfolio value",
        "since": "Since {date}",
        "last_24h": "Last 24h",
        "this_week": "This week",
        "this_week_est": "This week (estimated from prices)",
        "flows_in": "You added {amount} in holdings (not counted as a gain).",
        "flows_out": "You took out {amount} in holdings (not counted as a loss).",
        "vs_market": "Vs the market",
        "movers": "What moved",
        "best_worst": "Best: {best} · Worst: {worst}",
        "best_only": "Best: {best}",
        "why": "Why it moved",
        "sectors": "Sector mix",
        "concentration": "⚠️ {symbol} is {pct}% of the portfolio (your limit: {limit}%)",
        "watchlist": "Watchlist",
        "events_soon": "📅 Coming up",
        "events_week": "📅 Next week",
        "earnings": "earnings",
        "ex_dividend": "ex-dividend",
        "quiet": "A quiet day in your portfolio, nothing worth a message.",
        "unpriced": "No price for: {symbols}",
        "open": "Open PortfolioPilot →",
        "not_advice": "General information, not investment advice.",
        "manage": "Manage delivery",
    },
    "he": {
        "pulse_title": "☀️ הדופק היומי · <b>{date}</b>",
        "brief_title": "📊 התדריך השבועי · <b>{date}</b>",
        "pulse_tag": "דופק יומי",
        "brief_tag": "תדריך שבועי",
        "finance": "💼 הכסף של הבית",
        "value": "שווי התיק",
        "since": "מאז {date}",
        "last_24h": "ב-24 השעות האחרונות",
        "this_week": "השבוע",
        "this_week_est": "השבוע (הערכה לפי המחירים)",
        "flows_in": "הוספת {amount} להחזקות (לא נספר כרווח).",
        "flows_out": "הוצאת {amount} מההחזקות (לא נספר כהפסד).",
        "vs_market": "מול השוק",
        "movers": "מה זז",
        "best_worst": "הכי טוב: {best} · הכי חלש: {worst}",
        "best_only": "הכי טוב: {best}",
        "why": "למה זה זז",
        "sectors": "פיזור לפי סקטורים",
        "concentration": "⚠️ {symbol} היא {pct}% מהתיק (הסף שלך: {limit}%)",
        "watchlist": "ברשימת המעקב",
        "events_soon": "📅 בקרוב",
        "events_week": "📅 בשבוע הקרוב",
        "earnings": "דוח רבעוני",
        "ex_dividend": "יום אקס דיבידנד",
        "quiet": "יום שקט בתיק, שום דבר שמצדיק הודעה.",
        "unpriced": "אין מחיר עבור: {symbols}",
        "open": "לפתיחת PortfolioPilot ←",
        "not_advice": "מידע כללי, לא ייעוץ השקעות.",
        "manage": "ניהול משלוחים",
    },
}


def _l(lang: str | None) -> str:
    return lang if lang in _S else "en"


def _t(lang, key, **kw) -> str:
    s = _S[_l(lang)][key]
    return s.format(**kw) if kw else s


def _e(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _dm(iso: str | None) -> str:
    """2026-12-11 -> 11.12 (how dates are written in Israel; fine in English too)."""
    if not iso or len(iso) < 10:
        return iso or ""
    return f"{iso[8:10]}.{iso[5:7]}"


def _ils(v) -> str:
    return f"₪{float(v):,.0f}"


def _arrow(v) -> str:
    return "▲" if (v or 0) >= 0 else "▼"


def _signed_usd(v) -> str:
    return ("+" if v >= 0 else "−") + _usd(abs(v))


# ─── shared lines ──────────────────────────────────────────────────────


def _value_line(facts, lang) -> str:
    line = f"{_t(lang, 'value')}: <b>{_e(_usd(facts['total_usd']))}</b>"
    if facts.get("total_ils"):
        line += f" · {_e(_ils(facts['total_ils']))}"
    return line


def _change_line(facts, lang) -> str | None:
    c = facts.get("change") or {}
    if c.get("market_move_pct") is None:
        return None
    if facts["kind"] == "brief":
        label = _t(lang, "this_week" if c["basis"] == "snapshot" else "this_week_est")
    elif c.get("since"):
        label = _t(lang, "since", date=_dm(c["since"]))
    else:
        label = _t(lang, "last_24h")
    return (
        f"{_e(label)}: {_arrow(c['market_move_usd'])} {_e(_pct(c['market_move_pct']))} "
        f"({_e(_signed_usd(c['market_move_usd']))})"
    )


def _flows_line(facts, lang) -> str | None:
    flows = (facts.get("change") or {}).get("flows_usd")
    if flows is None or abs(flows) < 1:
        return None
    key = "flows_in" if flows > 0 else "flows_out"
    return _t(lang, key, amount=_usd(abs(flows)))


def _bench_line(facts, lang) -> str | None:
    b = facts.get("benchmarks") or []
    if not b:
        return None
    parts = " · ".join(f"{_e(x['name'])} {_e(_pct(x['change_pct']))}" for x in b)
    return f"{_t(lang, 'vs_market')}: {parts}"


def _events_line(facts, lang) -> str | None:
    ev = facts.get("events") or []
    if not ev:
        return None
    key = "events_soon" if facts["kind"] == "pulse" else "events_week"
    parts = " · ".join(
        f"{_e(x['symbol'])} {_t(lang, x['type'])} {_dm(x['date'])}" for x in ev[:5]
    )
    return f"{_t(lang, key)}: {parts}"


def _notes(narrative) -> dict[str, str]:
    return {n["symbol"]: n["note"] for n in (narrative or {}).get("mover_notes") or []}


def _mover_line(row: dict, note: str | None) -> str:
    line = (
        f"• <b>{_e(row['symbol'])}</b> {_arrow(row['change_pct'])} "
        f"{_e(_pct(row['change_pct']))}"
    )
    return f"{line} · {_e(note)}" if note else line


# ─── Telegram ──────────────────────────────────────────────────────────


def _telegram_lines(facts: dict, narrative: dict | None, lang: str) -> list[str]:
    n = narrative or {}
    title_key = "pulse_title" if facts["kind"] == "pulse" else "brief_title"
    lines = [_t(lang, title_key, date=_dm(facts["as_of"]))]

    if facts["kind"] == "pulse" and facts.get("quiet"):
        lines.append(_e(_t(lang, "quiet")))
        value = _value_line(facts, lang)
        change = _change_line(facts, lang)
        lines.append(value + (f" · {change}" if change else ""))
        return lines

    if n.get("headline"):
        lines.append(f"<i>{_e(n['headline'])}</i>")
    lines.append(_value_line(facts, lang))
    for extra in (_change_line(facts, lang), _flows_line(facts, lang), _bench_line(facts, lang)):
        if extra:
            lines.append(extra)

    notes = _notes(n)
    if facts["kind"] == "pulse":
        for m in facts.get("movers") or []:
            lines.append(_mover_line(m, notes.get(m["symbol"])))
    else:
        best, worst = facts.get("best"), facts.get("worst")
        if best and worst:
            lines.append(
                _t(
                    lang,
                    "best_worst",
                    best=f"{_e(best['symbol'])} {_e(_pct(best['change_pct']))}",
                    worst=f"{_e(worst['symbol'])} {_e(_pct(worst['change_pct']))}",
                )
            )
        elif best:
            lines.append(
                _t(lang, "best_only", best=f"{_e(best['symbol'])} {_e(_pct(best['change_pct']))}")
            )
        if n.get("week_summary"):
            lines += ["", _e(n["week_summary"])]
        if notes:
            rows = {r["symbol"]: r for r in facts.get("holdings") or []}
            lines += ["", f"<b>{_t(lang, 'why')}</b>"]
            for sym, note in notes.items():
                if sym in rows:
                    lines.append(_mover_line(rows[sym], note))
        if facts.get("sectors"):
            parts = " · ".join(f"{_e(s['sector'])} {s['pct']}%" for s in facts["sectors"][:4])
            lines += ["", f"{_t(lang, 'sectors')}: {parts}"]
        for c in facts.get("concentration") or []:
            lines.append(_e(_t(lang, "concentration", symbol=c["symbol"], pct=c["pct"], limit=c["limit_pct"])))
        if facts.get("watchlist"):
            parts = " · ".join(
                f"{_e(w['symbol'])} {_e(_pct(w['change_pct']))}" for w in facts["watchlist"]
            )
            lines.append(f"{_t(lang, 'watchlist')}: {parts}")

    ev = _events_line(facts, lang)
    if ev:
        lines.append(ev)
    if n.get("watch_next"):
        lines.append(f"👀 {_e(n['watch_next'])}")
    if n.get("personal_note"):
        lines.append(f"💭 {_e(n['personal_note'])}")
    if facts.get("unpriced"):
        lines.append(f"<i>{_e(_t(lang, 'unpriced', symbols=', '.join(facts['unpriced'])))}</i>")
    if facts["kind"] == "brief" and facts.get("finance_lines"):
        # V33: household savings/insurance lines, computed from imported files.
        lines += ["", f"<b>{_t(lang, 'finance')}</b>"]
        lines += [_e(x) for x in facts["finance_lines"]]
    if facts["kind"] == "brief":
        lines += ["", f"<i>{_t(lang, 'not_advice')}</i>"]
    return lines


def render_digest_telegram(
    facts: dict, narrative: dict | None, base_url: str, lang: str = "en"
) -> str:
    lines = _telegram_lines(facts, narrative, lang)
    lines.append(f'<a href="{_e(base_url)}/">{_t(lang, "open")}</a>')
    return "\n".join(lines)


_TAG_RE = re.compile(r"<[^>]+>")


def to_plain_text(telegram_html: str) -> str:
    """The Telegram message without tags, for the CLI and the settings preview."""
    return html.unescape(_TAG_RE.sub("", telegram_html))


# ─── Email ─────────────────────────────────────────────────────────────


def render_digest_email(
    facts: dict, narrative: dict | None, base_url: str, lang: str = "en"
) -> str:
    """The same content as Telegram, in the house email style (RTL for Hebrew)."""
    lines = _telegram_lines(facts, narrative, lang)
    title, body = lines[0], lines[1:]
    tag = _t(lang, "pulse_tag" if facts["kind"] == "pulse" else "brief_tag")
    paras = []
    for ln in body:
        if not ln:
            continue
        colour = _INK
        if "▼" in ln and ln.startswith("•"):
            colour = _ROSE
        paras.append(
            f'<p style="margin:0 0 8px;font-size:14px;line-height:1.55;color:{colour};">{ln}</p>'
        )
    end = "left" if _l(lang) == "he" else "right"
    return f"""<!DOCTYPE html>
<html {_html_attrs(lang)}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>PortfolioPilot — {_e(tag)}</title>
</head>
<body style="margin:0;padding:0;background:{_PAGE_BG};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_PAGE_BG};padding:28px 12px;">
  <tr><td align="center">
    <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px;max-width:100%;background:{_CARD_BG};border:1px solid {_BORDER};border-radius:16px;overflow:hidden;font-family:{_FONT};">
      <tr><td style="padding:24px 28px;border-bottom:1px solid {_BORDER};">
        <span style="font-size:17px;font-weight:700;color:{_INK};">Portfolio<span style="color:{_EMERALD};">Pilot</span></span>
        <span style="float:{end};font-size:12px;color:{_FAINT};">{_e(tag)}</span>
      </td></tr>
      <tr><td style="padding:22px 28px 10px;">
        <p style="margin:0 0 14px;font-size:18px;font-weight:700;color:{_INK};">{title}</p>
        {"".join(paras)}
      </td></tr>
      <tr><td style="padding:8px 28px 26px;">
        <a href="{_e(base_url)}/" style="display:inline-block;padding:11px 20px;background:{_EMERALD};border-radius:10px;font-size:14px;font-weight:600;color:#ffffff;text-decoration:none;">{_t(lang, "open")}</a>
      </td></tr>
      <tr><td style="padding:16px 28px;border-top:1px solid {_BORDER};background:#fafbfc;">
        <p style="margin:0;font-size:11px;color:{_FAINT};"><a href="{_e(base_url)}/settings" style="color:{_MUTED};">{_t(lang, "manage")}</a> · {_t(lang, "not_advice")}</p>
      </td></tr>
    </table>
  </td></tr>
</table>
</body>
</html>"""


DIGEST_SUBJECTS = {
    "en": {"pulse": "Your daily pulse", "brief": "Your weekly portfolio brief"},
    "he": {"pulse": "הדופק היומי של התיק", "brief": "התדריך השבועי של התיק"},
}


def digest_subject(kind: str, lang: str | None) -> str:
    return DIGEST_SUBJECTS[_l(lang)][kind]
