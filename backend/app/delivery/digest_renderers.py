"""Render the daily pulse and weekly brief (V31) for Telegram and email.

Pure functions of (facts, narrative). Every number comes from `facts`
(computed in Python); `narrative` adds only words, already checked by the
graph's number guardrail. A missing narrative (LLM down, or everything it wrote
failed the check) still renders a complete message, just without the "why".

Telegram uses parse_mode=HTML (like renderers.py). Hebrew lines open with a
Hebrew word so Telegram lays the paragraph out right-to-left.

V35: both channels are built from one view (_view): a title, the value, the
change, a few short context lines and then named sections. Telegram prints it
as text with bold section names; the email draws a value card and a card per
section. In Hebrew the shekel figure leads, because that's the money the
household actually counts, and the message says how much of the move came
from the dollar.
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
    _EMERALD_BG,
    _ROSE,
    _ROSE_BG,
    _SLATE_BG,
    _SLATE_INK,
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
        "monthly_title": "🗓️ <b>Monthly summary</b> · {date}",
        "monthly_tag": "monthly summary",
        "this_month": "This month",
        "this_month_est": "This month (estimated from prices)",
        "events_month": "📅 The month ahead",
        "finance": "💼 Household finance",
        "nudges": "⏰ Money deadlines",
        "tax": "🧾 Tax on gains (estimate)",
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
        "in_usd": "In dollars {pct}",
        "fx_up": "the dollar rose {pct} against the shekel",
        "fx_down": "the dollar fell {pct} against the shekel",
        "fx_flat": "the dollar barely moved against the shekel",
        "in_ils": "In shekels {pct} ({amount})",
        "sec_moved": "What moved",
        "sec_mix": "Mix",
        "sec_ahead": "Coming up",
        "sec_notes": "Worth knowing",
        "funds_only": "All in funds, so no single-stock risk to flag.",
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
        "monthly_title": "🗓️ הסיכום החודשי · <b>{date}</b>",
        "monthly_tag": "סיכום חודשי",
        "this_month": "החודש",
        "this_month_est": "החודש (הערכה לפי המחירים)",
        "events_month": "📅 בחודש הקרוב",
        "finance": "💼 הכסף של הבית",
        "nudges": "⏰ מועדי כסף קרובים",
        "tax": "🧾 מס על רווחים (הערכה)",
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
        "in_usd": "בדולרים {pct}",
        "fx_up": "הדולר עלה {pct} מול השקל",
        "fx_down": "הדולר ירד {pct} מול השקל",
        "fx_flat": "הדולר כמעט לא זז מול השקל",
        "in_ils": "בשקלים {pct} ({amount})",
        "sec_moved": "מה זז",
        "sec_mix": "הרכב התיק",
        "sec_ahead": "מה בהמשך",
        "sec_notes": "כדאי לדעת",
        "funds_only": "הכל בקרנות, אז אין סיכון של מניה בודדת.",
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


_MONTHS = {
    "he": ("ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט",
           "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"),
    "en": ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"),
}


def _month_covered(iso: str | None, lang: str) -> str:
    """The month a summary sent on 2026-12-01 covers: "נובמבר 2026". Sent on any
    other day (a manual run), the current month so far."""
    if not iso or len(iso) < 10:
        return iso or ""
    y, m, d = int(iso[:4]), int(iso[5:7]), int(iso[8:10])
    if d <= 3:
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return f"{_MONTHS[_l(lang)][m - 1]} {y}"


def _ils(v) -> str:
    return f"₪{float(v):,.0f}"


def _arrow(v) -> str:
    return "▲" if (v or 0) >= 0 else "▼"


def _signed_usd(v) -> str:
    return ("+" if v >= 0 else "−") + _usd(abs(v))


# ─── money ─────────────────────────────────────────────────────────────


def _signed_ils(v) -> str:
    return ("+" if v >= 0 else "−") + _ils(abs(v))


def _shekels_first(facts, lang) -> bool:
    """Hebrew readers count in shekels; show ₪ first whenever we have the rate."""
    return _l(lang) == "he" and bool(facts.get("total_ils"))


def _usd0(v) -> str:
    return f"${float(v):,.0f}"


def _hero(facts, lang) -> tuple[str, str | None]:
    """(main figure, secondary figure) for the portfolio value. Whole units:
    cents on a portfolio total are noise."""
    usd, ils = _usd0(facts["total_usd"]), facts.get("total_ils")
    if _shekels_first(facts, lang):
        return _ils(ils), usd
    return usd, (_ils(ils) if ils else None)


# ─── shared lines ──────────────────────────────────────────────────────


def _change_label(facts, lang) -> str:
    c = facts.get("change") or {}
    if facts["kind"] == "brief":
        return _t(lang, "this_week" if c.get("basis") == "snapshot" else "this_week_est")
    if facts["kind"] == "monthly":
        return _t(lang, "this_month" if c.get("basis") == "snapshot" else "this_month_est")
    if c.get("since"):
        return _t(lang, "since", date=_dm(c["since"]))
    return _t(lang, "last_24h")


def _change(facts, lang) -> dict | None:
    """{label, pct, amount, up}: the move in the lead currency."""
    c = facts.get("change") or {}
    if c.get("market_move_pct") is None:
        return None
    if _shekels_first(facts, lang) and c.get("ils_move_pct") is not None:
        pct, amount = c["ils_move_pct"], _signed_ils(c["ils_move"])
    else:
        pct, amount = c["market_move_pct"], _signed_usd(c["market_move_usd"])
    return {"label": _change_label(facts, lang), "pct": _pct(pct), "amount": amount, "up": pct >= 0}


def _change_line(facts, lang) -> str | None:
    ch = _change(facts, lang)
    if not ch:
        return None
    arrow = "▲" if ch["up"] else "▼"
    return f"{_e(ch['label'])}: {arrow} {_e(ch['pct'])} ({_e(ch['amount'])})"


def _fx_line(facts, lang) -> str | None:
    """How much of the move was the dollar. Only when it changes the picture."""
    c = facts.get("change") or {}
    fx = (facts.get("fx") or {}).get("change_pct")
    if fx is None or c.get("ils_move_pct") is None:
        return None
    if abs(fx) < 0.1:
        dollar = _t(lang, "fx_flat")
    else:
        dollar = _t(lang, "fx_up" if fx > 0 else "fx_down", pct=f"{abs(fx):.2f}%")
    if _shekels_first(facts, lang):
        other = _t(lang, "in_usd", pct=_pct(c["market_move_pct"]))
    else:
        other = _t(lang, "in_ils", pct=_pct(c["ils_move_pct"]), amount=_signed_ils(c["ils_move"]))
    return _e(f"{other}, {dollar}.")


def _flows_line(facts, lang) -> str | None:
    flows = (facts.get("change") or {}).get("flows_usd")
    if flows is None or abs(flows) < 1:
        return None
    key = "flows_in" if flows > 0 else "flows_out"
    return _e(_t(lang, key, amount=_usd(abs(flows))))


def _bench_line(facts, lang) -> str | None:
    b = facts.get("benchmarks") or []
    if not b:
        return None
    parts = " · ".join(f"{_e(x['name'])} {_e(_pct(x['change_pct']))}" for x in b)
    return f"{_t(lang, 'vs_market')}: {parts}"


def _event_lines(facts, lang) -> list[str]:
    return [
        f"• {_e(x['symbol'])} {_t(lang, x['type'])} {_dm(x['date'])}"
        for x in (facts.get("events") or [])[:5]
    ]


def _notes(narrative) -> dict[str, str]:
    return {n["symbol"]: n["note"] for n in (narrative or {}).get("mover_notes") or []}


def _mover_line(row: dict, note: str | None) -> str:
    line = (
        f"• <b>{_e(row['symbol'])}</b> {_arrow(row['change_pct'])} "
        f"{_e(_pct(row['change_pct']))}"
    )
    return f"{line} · {_e(note)}" if note else line


# ─── the view both channels render ─────────────────────────────────────


def _view(facts: dict, narrative: dict | None, lang: str) -> dict:
    """Everything a pulse or brief says, in reading order. Lines are
    Telegram-HTML (escaped text, <b>/<i> only)."""
    n = narrative or {}
    kind = facts["kind"]
    title_key = f"{kind}_title"
    main, secondary = _hero(facts, lang)
    view = {
        "title": _t(
            lang,
            title_key,
            date=_month_covered(facts["as_of"], lang) if kind == "monthly" else _dm(facts["as_of"]),
        ),
        "tag": _t(lang, f"{kind}_tag"),
        "quiet": bool(kind == "pulse" and facts.get("quiet")),
        "headline": _e(n["headline"]) if n.get("headline") else None,
        "value_label": _t(lang, "value"),
        "main": main,
        "secondary": secondary,
        "change": _change(facts, lang),
        "context": [],
        "sections": [],
        "footer": _t(lang, "not_advice") if kind != "pulse" else None,
    }
    if view["quiet"]:
        view["headline"] = _e(_t(lang, "quiet"))
        return view

    view["context"] = [
        x
        for x in (_fx_line(facts, lang), _flows_line(facts, lang), _bench_line(facts, lang))
        if x
    ]
    sections = view["sections"]
    notes = _notes(n)

    if kind == "pulse":
        moved = [_mover_line(m, notes.get(m["symbol"])) for m in facts.get("movers") or []]
        if moved:
            sections.append({"heading": _t(lang, "sec_moved"), "lines": moved})
    else:
        moved: list[str] = []
        if n.get("week_summary"):
            moved.append(_e(n["week_summary"]))
        best, worst = facts.get("best"), facts.get("worst")
        if best and worst:
            moved.append(
                _t(
                    lang,
                    "best_worst",
                    best=f"{_e(best['symbol'])} {_e(_pct(best['change_pct']))}",
                    worst=f"{_e(worst['symbol'])} {_e(_pct(worst['change_pct']))}",
                )
            )
        rows = {r["symbol"]: r for r in facts.get("holdings") or []}
        moved += [_mover_line(rows[s], note) for s, note in notes.items() if s in rows]
        if moved:
            sections.append({"heading": _t(lang, "sec_moved"), "lines": moved})

        mix: list[str] = []
        if facts.get("sectors"):
            parts = " · ".join(f"{_e(s['sector'])} {s['pct']}%" for s in facts["sectors"][:4])
            mix.append(f"{_t(lang, 'sectors')}: {parts}")
        mix += [
            _e(_t(lang, "concentration", symbol=c["symbol"], pct=c["pct"], limit=c["limit_pct"]))
            for c in facts.get("concentration") or []
        ]
        if facts.get("watchlist"):
            parts = " · ".join(
                f"{_e(w['symbol'])} {_e(_pct(w['change_pct']))}" for w in facts["watchlist"]
            )
            mix.append(f"{_t(lang, 'watchlist')}: {parts}")
        if mix:
            sections.append({"heading": _t(lang, "sec_mix"), "lines": mix})

        if facts.get("finance_lines"):
            # V33: household savings/insurance lines, computed from imported files.
            sections.append(
                {"heading": _t(lang, "finance"), "lines": [_e(x) for x in facts["finance_lines"]]}
            )
        if facts.get("tax_lines"):
            # V38: capital-gains tax if everything were sold (monthly summary).
            sections.append(
                {"heading": _t(lang, "tax"), "lines": [_e(x) for x in facts["tax_lines"]]}
            )

    if facts.get("nudge_lines"):
        # V42: deadlines from the money calendar and the household's reminders.
        sections.append({"heading": _t(lang, "nudges"), "lines": [_e(x) for x in facts["nudge_lines"]]})

    ahead = _event_lines(facts, lang)
    if n.get("watch_next"):
        ahead.append(f"👀 {_e(n['watch_next'])}")
    if ahead:
        heading = _t(lang, {"pulse": "events_soon", "brief": "events_week"}.get(kind, "events_month"))
        sections.append({"heading": heading, "lines": ahead})

    extra: list[str] = []
    if n.get("personal_note"):
        extra.append(f"💭 {_e(n['personal_note'])}")
    if facts.get("unpriced"):
        extra.append(f"<i>{_e(_t(lang, 'unpriced', symbols=', '.join(facts['unpriced'])))}</i>")
    if extra:
        sections.append({"heading": None, "lines": extra})
    return view


# ─── Telegram ──────────────────────────────────────────────────────────


def _value_line(view) -> str:
    line = f"{_e(view['value_label'])}: <b>{_e(view['main'])}</b>"
    if view["secondary"]:
        line += f" · {_e(view['secondary'])}"
    return line


def _telegram_lines(view: dict) -> list[str]:
    lines = [view["title"]]
    if view["quiet"]:
        lines.append(view["headline"])
        ch = view["change"]
        value = _value_line(view)
        if ch:
            value += f" · {_e(ch['label'])} {'▲' if ch['up'] else '▼'} {_e(ch['pct'])}"
        lines.append(value)
        return lines
    if view["headline"]:
        lines.append(f"<i>{view['headline']}</i>")
    lines += ["", _value_line(view)]
    ch = view["change"]
    if ch:
        lines.append(
            f"{_e(ch['label'])}: {'▲' if ch['up'] else '▼'} <b>{_e(ch['pct'])}</b> ({_e(ch['amount'])})"
        )
    lines += view["context"]
    for sec in view["sections"]:
        lines.append("")
        if sec["heading"]:
            lines.append(f"<b>{_e(sec['heading'])}</b>")
        lines += sec["lines"]
    if view["footer"]:
        lines += ["", f"<i>{_e(view['footer'])}</i>"]
    return lines


def render_digest_telegram(
    facts: dict, narrative: dict | None, base_url: str, lang: str = "en"
) -> str:
    lines = _telegram_lines(_view(facts, narrative, lang))
    lines += ["", f'<a href="{_e(base_url)}/">{_t(lang, "open")}</a>']
    return "\n".join(lines)


_TAG_RE = re.compile(r"<[^>]+>")


def to_plain_text(telegram_html: str) -> str:
    """The Telegram message without tags, for the CLI and the settings preview."""
    return html.unescape(_TAG_RE.sub("", telegram_html))


# ─── Email ─────────────────────────────────────────────────────────────


def _email_section(sec: dict) -> str:
    heading = (
        f'<p style="margin:0 0 10px;font-size:11px;font-weight:700;letter-spacing:.08em;'
        f'text-transform:uppercase;color:{_FAINT};">{_e(sec["heading"])}</p>'
        if sec["heading"]
        else ""
    )
    rows = "".join(
        f'<p dir="auto" style="margin:0 0 6px;font-size:14px;line-height:1.55;color:{_INK};">{ln.removeprefix("• ")}</p>'
        for ln in sec["lines"]
    )
    return (
        f'<tr><td style="padding:6px 28px 10px;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border:1px solid {_BORDER};border-radius:12px;"><tr><td style="padding:14px 16px;">'
        f"{heading}{rows}</td></tr></table></td></tr>"
    )


def _preheader(view: dict) -> str:
    ch = view["change"]
    if view["quiet"] or not ch:
        return f"{view['main']}"
    return f"{view['main']} · {ch['label']} {ch['pct']} ({ch['amount']})"


def render_digest_email(
    facts: dict, narrative: dict | None, base_url: str, lang: str = "en"
) -> str:
    """The same content as Telegram, laid out as a value card plus one card per
    section, in the house email style (RTL for Hebrew)."""
    view = _view(facts, narrative, lang)
    end = "left" if _l(lang) == "he" else "right"
    ch = view["change"]
    if ch:
        ink, bg = (_EMERALD, _EMERALD_BG) if ch["up"] else (_ROSE, _ROSE_BG)
        change_html = (
            f'<p style="margin:10px 0 0;">'
            f'<span style="display:inline-block;padding:4px 10px;border-radius:999px;background:{bg};'
            f'font-size:14px;font-weight:700;color:{ink};">{"▲" if ch["up"] else "▼"} {_e(ch["pct"])}</span>'
            f'<span style="font-size:14px;color:{_MUTED};padding:0 8px;">{_e(ch["amount"])} · {_e(ch["label"])}</span></p>'
        )
    else:
        change_html = ""
    secondary = (
        f'<span style="font-size:15px;font-weight:500;color:{_FAINT};padding:0 8px;">{_e(view["secondary"])}</span>'
        if view["secondary"]
        else ""
    )
    headline = (
        f'<p dir="auto" style="margin:0 0 14px;font-size:16px;line-height:1.5;color:{_SLATE_INK};">{view["headline"]}</p>'
        if view["headline"]
        else ""
    )
    context = "".join(
        f'<p dir="auto" style="margin:6px 0 0;font-size:13px;line-height:1.5;color:{_MUTED};">{x}</p>'
        for x in view["context"]
    )
    sections = "".join(_email_section(s) for s in view["sections"])
    footer = f' · {_e(view["footer"])}' if view["footer"] else ""
    return f"""<!DOCTYPE html>
<html {_html_attrs(lang)}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>PortfolioPilot — {_e(view["tag"])}</title>
</head>
<body style="margin:0;padding:0;background:{_PAGE_BG};">
<span style="display:none;max-height:0;overflow:hidden;opacity:0;color:{_PAGE_BG};">{_e(_preheader(view))}</span>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_PAGE_BG};padding:28px 12px;">
  <tr><td align="center">
    <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px;max-width:100%;background:{_CARD_BG};border:1px solid {_BORDER};border-radius:16px;overflow:hidden;font-family:{_FONT};">
      <tr><td style="padding:22px 28px;border-bottom:1px solid {_BORDER};">
        <span style="font-size:17px;font-weight:700;color:{_INK};">Portfolio<span style="color:{_EMERALD};">Pilot</span></span>
        <span style="float:{end};font-size:12px;color:{_FAINT};">{_e(view["tag"])} · {_e(_dm(facts["as_of"]))}</span>
      </td></tr>
      <tr><td style="padding:24px 28px 14px;">
        {headline}
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_SLATE_BG};border-radius:14px;"><tr><td style="padding:18px 20px;">
          <p style="margin:0;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:{_FAINT};">{_e(view["value_label"])}</p>
          <p style="margin:6px 0 0;font-size:32px;font-weight:700;letter-spacing:-.02em;color:{_INK};">{_e(view["main"])}{secondary}</p>
          {change_html}
          {context}
        </td></tr></table>
      </td></tr>
      {sections}
      <tr><td style="padding:10px 28px 26px;">
        <a href="{_e(base_url)}/" style="display:inline-block;padding:11px 20px;background:{_EMERALD};border-radius:10px;font-size:14px;font-weight:600;color:#ffffff;text-decoration:none;">{_t(lang, "open")}</a>
      </td></tr>
      <tr><td style="padding:16px 28px;border-top:1px solid {_BORDER};background:#fafbfc;">
        <p style="margin:0;font-size:11px;color:{_FAINT};"><a href="{_e(base_url)}/settings" style="color:{_MUTED};">{_t(lang, "manage")}</a>{footer}</p>
      </td></tr>
    </table>
  </td></tr>
</table>
</body>
</html>"""


DIGEST_SUBJECTS = {
    "en": {
        "pulse": "Your daily pulse",
        "brief": "Your weekly portfolio brief",
        "monthly": "Your monthly money summary",
    },
    "he": {
        "pulse": "הדופק היומי של התיק",
        "brief": "התדריך השבועי של התיק",
        "monthly": "הסיכום החודשי של הכסף",
    },
}


def digest_subject(kind: str, lang: str | None, facts: dict | None = None) -> str:
    """The email subject. With facts, it carries the number people open the
    mail for: "התדריך השבועי של התיק · ▲ +0.80% · ₪123,456"."""
    base = DIGEST_SUBJECTS[_l(lang)][kind]
    if not facts or not facts.get("total_usd"):
        return base
    view = _view(facts, None, _l(lang))
    ch = view["change"]
    move = f" · {'▲' if ch['up'] else '▼'} {ch['pct']}" if ch and not view["quiet"] else ""
    return f"{base}{move} · {view['main']}"
