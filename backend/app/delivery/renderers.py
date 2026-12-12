"""
Pure renderers: one validated FinalReport, rendered down to each channel (V7).

Run-once, render-down (V7 design decision #3): the graph produces ONE
FinalReport; these functions render that single result two ways — a full HTML
email and a short Telegram brief — so the two channels can never contradict
each other. No LLM calls, no I/O: pure field-selection + formatting over the
report dict. That purity is why they live in app/delivery/ rather than in a
node or a tool — they are trivially unit-testable with a literal report.

Input shape: the FinalReport as a dict (schemas/report.py -> model_dump), which
is exactly what report_complete carries and what Report.raw_result stores.
Accepting the dict (not the Pydantic class) keeps these decoupled from the model
and testable without constructing one.

Telegram format note: the brief is built for parse_mode="HTML" (set by the
sender in the next step), NOT MarkdownV2. MarkdownV2 requires escaping a long
list of characters ( . - ! ( ) etc.) that appear constantly in numbers and
tickers; one missed escape is a 400 from the Bot API. Telegram's HTML subset
(<b>, <i>, <a>, <code>) only needs &, <, > escaped — far safer for dynamic
financial text. html.escape handles exactly those three.

Language (V29): every renderer takes lang="en" | "he". Hebrew swaps the
fixed labels through _STRINGS and flips the email to dir="rtl". The report's
own prose (narrative, rationales) is already in the user's language because
the synthesizer wrote it that way; tickers and numbers are never translated.
Alerts are still English-only.

Versioning:
    V7: this file (V7b).
    V29: Hebrew labels + RTL email (lang parameter on the report/digest renderers).
"""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Optional

# Palette — light, refined fintech. Echoes the app's accent semantics
# (emerald = positive/increase, rose = negative/reduce, slate = neutral) but on
# a LIGHT canvas: dark-background emails render unpredictably across clients
# (forced inversions, blown-out contrast), so light is the robust, professional
# default and the brand shows through the accents, not the background.
_PAGE_BG = "#eef0f3"
_CARD_BG = "#ffffff"
_BORDER = "#e6e8eb"
_INK = "#0f172a"  # slate-900, primary text
_MUTED = "#64748b"  # slate-500, secondary text
_FAINT = "#94a3b8"  # slate-400, tertiary
_EMERALD = "#059669"
_EMERALD_BG = "#ecfdf5"
_ROSE = "#e11d48"
_ROSE_BG = "#fff1f2"
_SLATE_BG = "#f1f5f9"
_SLATE_INK = "#475569"

_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
_MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"


# ─── labels (V29) ─────────────────────────────────────────────────────

_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "brief_title": "<b>PortfolioPilot</b> — your portfolio brief",
        "h24": "(24h)",
        "top_move": "Top move",
        "top_move_none": "Top move: <b>none</b> — composition is within your risk profile.",
        "sentiment": "Sentiment",
        "sentiment_counts": "{pos} positive · {neu} neutral · {neg} negative",
        "view_full": "View the full report →",
        "reduce": "Reduce",
        "increase": "Increase",
        "hold": "Hold",
        "digest_title": "<b>PortfolioPilot</b> — what changed",
        "digest_tag": "what changed",
        "portfolio_since": "Portfolio since {date}",
        "portfolio": "Portfolio",
        "portfolio_value": "Portfolio value",
        "flows_in": "You added {amount} in holdings (not counted as a gain).",
        "flows_out": "You took out {amount} in holdings (not counted as a loss).",
        "movers": "Movers (24h)",
        "movers_heading": "Biggest movers (24h)",
        "top_holding": "Top holding",
        "was": "was {pct}%",
        "quiet": "A quiet day — nothing major moved.",
        "open_full": "Open the full report →",
        "since_last": "last report",
        "since": "since",
        "digest_footer": "A quick deltas-only update.",
        "in_shekels": "About {amount} in shekels.",
        "manage_delivery": "Manage delivery",
        "not_advice_short": "not financial advice",
        "market_insights": "Market insights",
        "recommendations": "Rebalancing recommendations",
        "summary": "Summary",
        "last_24h": "in the last 24h",
        "confidence": "Confidence",
        "conf_high": "High",
        "conf_moderate": "Moderate",
        "conf_low": "Low",
        "no_insights": "No market insights available.",
        "no_changes": "No changes needed — your composition is within your risk profile.",
        "preheader": "{total} {arrow} {change} today · {n} recommendation(s) · confidence {conf}",
        "auto_footer": "This report was delivered automatically by PortfolioPilot.",
        "manage_prefs": "Manage delivery preferences",
        "not_advice": "Informational only — not financial advice.",
    },
    "he": {
        # Telegram picks a paragraph's direction from its first letter, so the
        # Hebrew lines open with Hebrew, not with "PortfolioPilot".
        "brief_title": "סיכום התיק שלך · <b>PortfolioPilot</b>",
        "h24": "(24 שעות)",
        "top_move": "המהלך המרכזי",
        "top_move_none": "המהלך המרכזי: <b>אין</b>, הרכב התיק בתוך פרופיל הסיכון שלך.",
        "sentiment": "סנטימנט",
        "sentiment_counts": "{pos} חיובי · {neu} ניטרלי · {neg} שלילי",
        "view_full": "לדוח המלא ←",
        "reduce": "להקטין",
        "increase": "להגדיל",
        "hold": "להחזיק",
        "digest_title": "מה השתנה בתיק · <b>PortfolioPilot</b>",
        "digest_tag": "מה השתנה",
        "portfolio_since": "התיק מאז {date}",
        "portfolio": "התיק",
        "portfolio_value": "שווי התיק",
        "flows_in": "הוספת {amount} להחזקות (לא נספר כרווח).",
        "flows_out": "הוצאת {amount} מההחזקות (לא נספר כהפסד).",
        "movers": "תנועות בולטות (24 שעות)",
        "movers_heading": "התנועות הגדולות (24 שעות)",
        "top_holding": "ההחזקה הגדולה",
        "was": "היה {pct}%",
        "quiet": "יום שקט, שום דבר משמעותי לא זז.",
        "open_full": "לדוח המלא ←",
        "since_last": "הדוח הקודם",
        "since": "מאז",
        "digest_footer": "עדכון קצר של השינויים בלבד.",
        "in_shekels": "בערך {amount} בשקלים.",
        "manage_delivery": "ניהול משלוחים",
        "not_advice_short": "לא ייעוץ השקעות",
        "market_insights": "תובנות שוק",
        "recommendations": "המלצות לאיזון התיק",
        "summary": "סיכום",
        "last_24h": "ב-24 השעות האחרונות",
        "confidence": "רמת ביטחון",
        "conf_high": "גבוהה",
        "conf_moderate": "בינונית",
        "conf_low": "נמוכה",
        "no_insights": "אין תובנות שוק זמינות.",
        "no_changes": "אין צורך בשינויים, ההרכב בתוך פרופיל הסיכון שלך.",
        "preheader": "{total} {arrow} {change} היום · {n} המלצות · רמת ביטחון {conf}",
        "auto_footer": "הדוח נשלח אוטומטית מ-PortfolioPilot.",
        "manage_prefs": "ניהול הגדרות משלוח",
        "not_advice": "למידע בלבד, לא ייעוץ השקעות.",
    },
}


def _lang(lang: str | None) -> str:
    return lang if lang in _STRINGS else "en"


def _t(lang: str | None, key: str, **kwargs) -> str:
    text = _STRINGS[_lang(lang)][key]
    return text.format(**kwargs) if kwargs else text


def _html_attrs(lang: str | None) -> str:
    """<html> attributes: lang, plus dir="rtl" for Hebrew."""
    return 'lang="he" dir="rtl"' if _lang(lang) == "he" else 'lang="en"'


def _end(lang: str | None) -> str:
    """The 'far' side for align= (right in English, left in Hebrew)."""
    return "left" if _lang(lang) == "he" else "right"


# ─── small formatters ─────────────────────────────────────────────────


def _esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _usd(v) -> str:
    try:
        return f"${float(v):,.2f}"
    except (TypeError, ValueError):
        return "$—"


def _pct(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    return f"{'+' if v > 0 else ''}{v:.2f}%"


def _date(iso: str | None) -> str:
    """2026-06-26 -> 26.06.2026 (V35: how dates are read in Israel, and
    clearer than ISO in English too)."""
    if not iso or len(iso) < 10:
        return iso or ""
    return f"{iso[8:10]}.{iso[5:7]}.{iso[0:4]}"


def _ils_text(v) -> str:
    try:
        return f"₪{float(v):,.0f}"
    except (TypeError, ValueError):
        return ""


def _sentiment_counts(insights: list[dict], lang: str = "en") -> str:
    pos = sum(1 for i in insights if i.get("sentiment") == "Positive")
    neu = sum(1 for i in insights if i.get("sentiment") == "Neutral")
    neg = sum(1 for i in insights if i.get("sentiment") == "Negative")
    return _t(lang, "sentiment_counts", pos=pos, neu=neu, neg=neg)


def _top_recommendation(recs: list[dict]) -> Optional[dict]:
    """The single most impactful move: largest |target_change_pct|. None if the
    list is empty (composition already within profile)."""
    if not recs:
        return None
    return max(recs, key=lambda r: abs(r.get("target_change_pct", 0) or 0))


# ─── Telegram brief (parse_mode="HTML") ───────────────────────────────


def render_telegram_brief(report: dict, base_url: str, lang: str = "en") -> str:
    """Short glance for Telegram: value + 24h move, the single top move, the
    sentiment lean, and a link back. Short by construction — orders of magnitude
    under the Bot API's 4096-char limit. Returns text for parse_mode='HTML'."""
    val = report.get("portfolio_valuation", {}) or {}
    total = val.get("total_usd")
    change = val.get("change_24h_percent", 0) or 0
    arrow = "▲" if change >= 0 else "▼"

    lines = [
        _t(lang, "brief_title"),
        "",
        f"<b>{_esc(_usd(total))}</b>  {arrow} {_esc(_pct(change))} "
        f"<i>{_t(lang, 'h24')}</i>",
    ]

    top = _top_recommendation(report.get("rebalancing_recommendations", []) or [])
    if top is None:
        lines.append(_t(lang, "top_move_none"))
    else:
        action_key = str(top.get("action", "")).lower()
        action = (
            _t(lang, action_key)
            if action_key in ("reduce", "increase", "hold")
            else action_key.capitalize()
        )
        asset = _esc(top.get("asset", ""))
        chg = _esc(_pct(top.get("target_change_pct", 0)))
        lines.append(f"{_t(lang, 'top_move')}: <b>{_esc(action)} {asset}</b> ({chg})")

    counts = _sentiment_counts(report.get("market_insights", []) or [], lang)
    lines.append(f"{_t(lang, 'sentiment')}: {_esc(counts)}")
    lines.append("")
    lines.append(f'<a href="{_esc(base_url)}/history">{_t(lang, "view_full")}</a>')
    return "\n".join(lines)


# ─── Threshold alerts (V18) ───────────────────────────────────────────


def render_alert_telegram(messages: list[str], base_url: str) -> str:
    """A short alert brief for Telegram (parse_mode='HTML'). One or more
    triggered conditions as bullet lines, plus a link back. Pure formatting."""
    title = (
        "<b>PortfolioPilot</b> — alert"
        if len(messages) == 1
        else f"<b>PortfolioPilot</b> — {len(messages)} alerts"
    )
    lines = [title, ""]
    lines += [f"• {_esc(m)}" for m in messages]
    lines += ["", f'<a href="{_esc(base_url)}/history">Open PortfolioPilot →</a>']
    return "\n".join(lines)


def render_alert_email(messages: list[str], base_url: str) -> str:
    """A compact HTML alert email — same light palette/shell language as the full
    report email, trimmed to a heading + one card per triggered condition."""
    heading = (
        "Portfolio alert"
        if len(messages) == 1
        else f"{len(messages)} portfolio alerts"
    )
    cards = "".join(
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border:1px solid {_BORDER};border-radius:10px;margin:0 0 10px;">'
        f'<tr><td style="padding:14px 16px;font-size:14px;line-height:1.55;color:{_INK};">'
        f"{_esc(m)}</td></tr></table>"
        for m in messages
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>PortfolioPilot alert</title>
</head>
<body style="margin:0;padding:0;background:{_PAGE_BG};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_PAGE_BG};padding:28px 12px;">
  <tr><td align="center">
    <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px;max-width:100%;background:{_CARD_BG};border:1px solid {_BORDER};border-radius:16px;overflow:hidden;font-family:{_FONT};">
      <tr><td style="padding:24px 28px;border-bottom:1px solid {_BORDER};">
        <span style="font-size:17px;font-weight:700;letter-spacing:-.01em;color:{_INK};">Portfolio<span style="color:{_EMERALD};">Pilot</span></span>
      </td></tr>
      <tr><td style="padding:24px 28px 8px;">
        {_section_heading(heading)}
        {cards}
      </td></tr>
      <tr><td style="padding:8px 28px 28px;">
        <table role="presentation" cellpadding="0" cellspacing="0"><tr>
          <td style="background:{_EMERALD};border-radius:10px;">
            <a href="{_esc(base_url)}/history" style="display:inline-block;padding:12px 22px;font-family:{_FONT};font-size:14px;font-weight:600;color:#ffffff;text-decoration:none;">Open PortfolioPilot →</a>
          </td>
        </tr></table>
      </td></tr>
      <tr><td style="padding:18px 28px;border-top:1px solid {_BORDER};background:#fafbfc;">
        <p style="margin:0;font-size:12px;line-height:1.5;color:{_FAINT};">
          You're getting this because you enabled threshold alerts.
          <a href="{_esc(base_url)}/settings" style="color:{_MUTED};">Manage alerts</a>.
        </p>
        <p style="margin:8px 0 0;font-size:11px;color:{_FAINT};">Informational only — not financial advice.</p>
      </td></tr>
    </table>
  </td></tr>
</table>
</body>
</html>"""


# ─── What-changed digest (V23) ────────────────────────────────────────


def _flows_line(digest: dict, lang: str = "en") -> str | None:
    """V28: one line on money added or taken out, kept apart from performance.

    Under a dollar is rounding noise from price refreshes, so it's not shown.
    """
    flows = digest.get("flows_usd")
    if flows is None or abs(flows) < 1:
        return None
    if flows > 0:
        return _t(lang, "flows_in", amount=_usd(flows))
    return _t(lang, "flows_out", amount=_usd(-flows))


def render_change_digest_telegram(
    digest: dict, base_url: str, lang: str = "en"
) -> str:
    """Compact 'what changed since your last report' brief for Telegram (HTML)."""
    lines = [_t(lang, "digest_title"), ""]
    if digest.get("value_delta_pct") is not None:
        up = (digest.get("value_delta_usd") or 0) >= 0
        label = (
            _t(lang, "portfolio_since", date=_date(digest["prev_date"]))
            if digest.get("prev_date")
            else _t(lang, "portfolio")
        )
        lines.append(
            f"{_esc(label)}: {'▲' if up else '▼'} "
            f"{_esc(_pct(digest['value_delta_pct']))} "
            f"({_esc(_usd(digest['value_delta_usd']))}) → "
            f"<b>{_esc(_usd(digest['total_usd']))}</b>"
        )
    else:
        lines.append(
            f"{_t(lang, 'portfolio_value')}: <b>{_esc(_usd(digest['total_usd']))}</b>"
        )
    if digest.get("total_ils"):
        lines.append(f"<i>{_t(lang, 'in_shekels', amount=_esc(_ils_text(digest['total_ils'])))}</i>")
    flows_line = _flows_line(digest, lang)
    if flows_line:
        lines.append(f"<i>{_esc(flows_line)}</i>")

    movers = digest.get("movers") or []
    if movers:
        text = ", ".join(
            f"{_esc(m['symbol'])} {_esc(_pct(m['change_24h_percent']))}"
            for m in movers[:3]
        )
        lines.append(f"{_t(lang, 'movers')}: {text}")

    tn = digest.get("top_now")
    if tn:
        tp = digest.get("top_prev")
        if tp and tp.get("symbol") == tn["symbol"]:
            lines.append(
                f"{_t(lang, 'top_holding')}: {_esc(tn['symbol'])} {tn['pct']}% "
                f"<i>({_t(lang, 'was', pct=tp['pct'])})</i>"
            )
        else:
            lines.append(f"{_t(lang, 'top_holding')}: {_esc(tn['symbol'])} {tn['pct']}%")

    if not digest.get("notable"):
        lines += ["", f"<i>{_t(lang, 'quiet')}</i>"]
    lines += ["", f'<a href="{_esc(base_url)}/">{_t(lang, "open_full")}</a>']
    return "\n".join(lines)


def render_change_digest_email(digest: dict, base_url: str, lang: str = "en") -> str:
    """Compact 'what changed' HTML email — same light shell as the report email."""
    up = (digest.get("value_delta_usd") or 0) >= 0
    if digest.get("value_delta_pct") is not None:
        delta_color = _EMERALD if up else _ROSE
        delta_html = (
            f'<p style="margin:6px 0 0;font-size:15px;font-weight:600;color:{delta_color};">'
            f'{"▲" if up else "▼"} {_esc(_pct(digest["value_delta_pct"]))} '
            f'<span style="color:{_FAINT};font-weight:400;">'
            f'({_esc(_usd(digest["value_delta_usd"]))} {_t(lang, "since")} '
            f'{_esc(_date(digest.get("prev_date")) or _t(lang, "since_last"))})</span></p>'
        )
    else:
        delta_html = ""
    if digest.get("total_ils"):
        delta_html += (
            f'<p style="margin:4px 0 0;font-size:13px;color:{_MUTED};">'
            f'{_t(lang, "in_shekels", amount=_esc(_ils_text(digest["total_ils"])))}</p>'
        )
    flows_line = _flows_line(digest, lang)
    if flows_line:
        delta_html += (
            f'<p style="margin:4px 0 0;font-size:13px;color:{_FAINT};">'
            f"{_esc(flows_line)}</p>"
        )

    mover_rows = "".join(
        f'<tr><td width="60%" style="padding:6px 0;font-family:{_MONO};font-size:13px;color:{_INK};">{_esc(m["symbol"])}</td>'
        f'<td align="{_end(lang)}" style="padding:6px 0;font-family:{_MONO};font-size:13px;'
        f'color:{_EMERALD if m["change_24h_percent"] >= 0 else _ROSE};">'
        f'{_esc(_pct(m["change_24h_percent"]))}</td></tr>'
        for m in (digest.get("movers") or [])[:5]
    )
    movers_html = (
        f'{_section_heading(_t(lang, "movers_heading"))}'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{mover_rows}</table>'
        if mover_rows
        else ""
    )

    tn = digest.get("top_now")
    top_html = ""
    if tn:
        tp = digest.get("top_prev")
        was = (
            f" ({_t(lang, 'was', pct=tp['pct'])})"
            if tp and tp.get("symbol") == tn["symbol"]
            else ""
        )
        top_html = (
            f'<p style="margin:14px 0 0;font-size:13px;color:{_MUTED};">'
            f'{_t(lang, "top_holding")}: <span style="font-family:{_MONO};color:{_INK};">{_esc(tn["symbol"])}</span> '
            f'{tn["pct"]}%{_esc(was)}.</p>'
        )

    quiet_html = (
        f'<p style="margin:14px 0 0;font-size:13px;color:{_FAINT};font-style:italic;">'
        f'{_t(lang, "quiet")}</p>'
        if not digest.get("notable")
        else ""
    )

    return f"""<!DOCTYPE html>
<html {_html_attrs(lang)}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>PortfolioPilot — {_t(lang, "digest_tag")}</title>
</head>
<body style="margin:0;padding:0;background:{_PAGE_BG};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_PAGE_BG};padding:28px 12px;">
  <tr><td align="center">
    <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px;max-width:100%;background:{_CARD_BG};border:1px solid {_BORDER};border-radius:16px;overflow:hidden;font-family:{_FONT};">
      <tr><td style="padding:24px 28px;border-bottom:1px solid {_BORDER};">
        <span style="font-size:17px;font-weight:700;letter-spacing:-.01em;color:{_INK};">Portfolio<span style="color:{_EMERALD};">Pilot</span></span>
        <span style="float:{_end(lang)};font-size:12px;color:{_FAINT};">{_t(lang, "digest_tag")}</span>
      </td></tr>
      <tr><td style="padding:24px 28px 8px;">
        <p style="margin:0;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:{_FAINT};">{_t(lang, "portfolio_value")}</p>
        <p style="margin:8px 0 0;font-size:30px;font-weight:700;letter-spacing:-.02em;color:{_INK};">{_esc(_usd(digest["total_usd"]))}</p>
        {delta_html}
        {top_html}
        {quiet_html}
      </td></tr>
      <tr><td style="padding:12px 28px 8px;">{movers_html}</td></tr>
      <tr><td style="padding:8px 28px 28px;">
        <table role="presentation" cellpadding="0" cellspacing="0"><tr>
          <td style="background:{_EMERALD};border-radius:10px;">
            <a href="{_esc(base_url)}/" style="display:inline-block;padding:12px 22px;font-family:{_FONT};font-size:14px;font-weight:600;color:#ffffff;text-decoration:none;">{_t(lang, "open_full")}</a>
          </td>
        </tr></table>
      </td></tr>
      <tr><td style="padding:18px 28px;border-top:1px solid {_BORDER};background:#fafbfc;">
        <p style="margin:0;font-size:11px;color:{_FAINT};">{_t(lang, "digest_footer")} <a href="{_esc(base_url)}/settings" style="color:{_MUTED};">{_t(lang, "manage_delivery")}</a> · {_t(lang, "not_advice_short")}.</p>
      </td></tr>
    </table>
  </td></tr>
</table>
</body>
</html>"""


# ─── Email HTML (full report) ─────────────────────────────────────────


def _insight_card(i: dict) -> str:
    sent = i.get("sentiment", "Neutral")
    if sent == "Positive":
        bg, ink = _EMERALD_BG, _EMERALD
    elif sent == "Negative":
        bg, ink = _ROSE_BG, _ROSE
    else:
        bg, ink = _SLATE_BG, _SLATE_INK
    return f"""
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid {_BORDER};border-radius:10px;margin:0 0 10px;">
        <tr><td style="padding:14px 16px;">
          <span style="font-family:{_MONO};font-size:12px;font-weight:600;color:{_INK};background:{_SLATE_BG};border-radius:5px;padding:3px 7px;">{_esc(i.get("asset",""))}</span>
          <span style="font-size:11px;font-weight:600;color:{ink};background:{bg};border-radius:999px;padding:3px 10px;margin-left:8px;">{_esc(sent)}</span>
          <p dir="auto" style="margin:10px 0 0;font-size:13px;line-height:1.55;color:{_MUTED};">{_esc(i.get("summary",""))}</p>
        </td></tr>
      </table>"""


def _recommendation_row(r: dict, lang: str = "en") -> str:
    action = str(r.get("action", "hold")).lower()
    if action == "reduce":
        ink, label, arrow = _ROSE, _t(lang, "reduce"), "↓"
    elif action == "increase":
        ink, label, arrow = _EMERALD, _t(lang, "increase"), "↑"
    else:
        ink, label, arrow = _SLATE_INK, _t(lang, "hold"), "←" if _lang(lang) == "he" else "→"
    return f"""
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid {_BORDER};border-radius:10px;margin:0 0 10px;">
        <tr>
          <td width="34" valign="top" style="padding:14px 16px;font-family:{_MONO};font-size:16px;font-weight:700;color:{ink};">{arrow}</td>
          <td style="padding:14px 16px 14px 0;">
            <p style="margin:0;font-size:13px;color:{_INK};">
              <span style="font-weight:700;color:{ink};">{label}</span>
              <span style="font-family:{_MONO};color:{_INK};">{_esc(r.get("asset",""))}</span>
              <span style="color:{_FAINT};">({_esc(_pct(r.get("target_change_pct",0)))})</span>
            </p>
            <p dir="auto" style="margin:6px 0 0;font-size:13px;line-height:1.55;color:{_MUTED};">{_esc(r.get("rationale",""))}</p>
          </td>
        </tr>
      </table>"""


def _section_heading(text: str) -> str:
    return (
        f'<p style="margin:0 0 12px;font-size:11px;font-weight:700;letter-spacing:.08em;'
        f'text-transform:uppercase;color:{_FAINT};">{_esc(text)}</p>'
    )


def render_email_html(
    report: dict,
    base_url: str,
    generated_at: Optional[datetime] = None,
    lang: str = "en",
) -> str:
    """Render the full FinalReport as a self-contained HTML email document.

    Structure mirrors the app's FinalReportView (valuation hero, market
    insights, recommendations, narrative) so the email and the web report read
    as the same artifact. Inline styles + a centered table shell for
    cross-client robustness; a hidden preheader sets the inbox preview line.
    """
    when = generated_at or datetime.now(timezone.utc)
    date_str = when.strftime("%d/%m/%Y" if _lang(lang) == "he" else "%B %d, %Y")

    val = report.get("portfolio_valuation", {}) or {}
    total = val.get("total_usd")
    change = val.get("change_24h_percent", 0) or 0
    up = change >= 0
    chg_color = _EMERALD if up else _ROSE
    arrow = "▲" if up else "▼"

    confidence = report.get("confidence", 0) or 0
    conf_label = _t(
        lang,
        "conf_high"
        if confidence >= 0.7
        else "conf_moderate"
        if confidence >= 0.5
        else "conf_low",
    )
    conf_pct = round(confidence * 100)

    insights = sorted(
        report.get("market_insights", []) or [], key=lambda i: i.get("asset", "")
    )
    insights_html = "".join(_insight_card(i) for i in insights) or (
        f'<p style="margin:0;font-size:13px;color:{_MUTED};">{_t(lang, "no_insights")}</p>'
    )

    recs = report.get("rebalancing_recommendations", []) or []
    if recs:
        recs_html = "".join(_recommendation_row(r, lang) for r in recs)
    else:
        recs_html = (
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="background:{_EMERALD_BG};border-radius:10px;"><tr><td style="padding:14px 16px;'
            f'font-size:13px;color:{_EMERALD};">{_t(lang, "no_changes")}</td></tr></table>'
        )

    paragraphs = [
        p.strip()
        for p in (report.get("summary_narrative", "") or "").split("\n\n")
        if p.strip()
    ]
    narrative_html = "".join(
        f'<p dir="auto" style="margin:0 0 12px;font-size:14px;line-height:1.65;color:{_SLATE_INK};">{_esc(p)}</p>'
        for p in paragraphs
    )

    preheader = _t(
        lang,
        "preheader",
        total=_usd(total),
        arrow=arrow,
        change=_pct(change),
        n=len(recs),
        conf=conf_label.lower(),
    )

    return f"""<!DOCTYPE html>
<html {_html_attrs(lang)}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<title>PortfolioPilot report</title>
</head>
<body style="margin:0;padding:0;background:{_PAGE_BG};">
<span style="display:none;max-height:0;overflow:hidden;opacity:0;color:{_PAGE_BG};">{_esc(preheader)}</span>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_PAGE_BG};padding:28px 12px;">
  <tr><td align="center">
    <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:600px;max-width:100%;background:{_CARD_BG};border:1px solid {_BORDER};border-radius:16px;overflow:hidden;font-family:{_FONT};">

      <!-- Header -->
      <tr><td style="padding:24px 28px;border-bottom:1px solid {_BORDER};">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
          <td style="font-size:17px;font-weight:700;letter-spacing:-.01em;color:{_INK};">
            Portfolio<span style="color:{_EMERALD};">Pilot</span>
          </td>
          <td align="{_end(lang)}" style="font-size:12px;color:{_FAINT};">{_esc(date_str)}</td>
        </tr></table>
      </td></tr>

      <!-- Valuation hero -->
      <tr><td style="padding:28px;">
        <p style="margin:0;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:{_FAINT};">{_t(lang, "portfolio_value")}</p>
        <p style="margin:8px 0 0;font-size:38px;font-weight:700;letter-spacing:-.02em;color:{_INK};">{_esc(_usd(total))}</p>
        <p style="margin:6px 0 0;font-size:14px;font-weight:600;color:{chg_color};">{arrow} {_esc(_pct(change))} <span style="color:{_FAINT};font-weight:400;">{_t(lang, "last_24h")}</span></p>
        <table role="presentation" cellpadding="0" cellspacing="0" style="margin-top:18px;"><tr>
          <td style="font-size:12px;color:{_MUTED};padding:0 10px;">{_t(lang, "confidence")} · {_esc(conf_label)}</td>
          <td width="120"><table role="presentation" width="120" cellpadding="0" cellspacing="0"><tr>
            <td style="height:6px;background:{_SLATE_BG};border-radius:999px;">
              <table role="presentation" width="{max(0, min(100, conf_pct))}%" cellpadding="0" cellspacing="0"><tr>
                <td style="height:6px;background:{_EMERALD};border-radius:999px;font-size:0;line-height:0;">&nbsp;</td>
              </tr></table>
            </td>
          </tr></table></td>
          <td style="font-family:{_MONO};font-size:12px;color:{_MUTED};padding:0 10px;">{conf_pct}%</td>
        </tr></table>
      </td></tr>

      <!-- Market insights -->
      <tr><td style="padding:4px 28px 8px;">
        {_section_heading(_t(lang, "market_insights"))}
        {insights_html}
      </td></tr>

      <!-- Recommendations -->
      <tr><td style="padding:12px 28px 8px;">
        {_section_heading(_t(lang, "recommendations"))}
        {recs_html}
      </td></tr>

      <!-- Narrative -->
      <tr><td style="padding:16px 28px 8px;">
        {_section_heading(_t(lang, "summary"))}
        {narrative_html}
      </td></tr>

      <!-- CTA -->
      <tr><td style="padding:14px 28px 28px;">
        <table role="presentation" cellpadding="0" cellspacing="0"><tr>
          <td style="background:{_EMERALD};border-radius:10px;">
            <a href="{_esc(base_url)}/history" style="display:inline-block;padding:12px 22px;font-family:{_FONT};font-size:14px;font-weight:600;color:#ffffff;text-decoration:none;">{_t(lang, "view_full")}</a>
          </td>
        </tr></table>
      </td></tr>

      <!-- Footer -->
      <tr><td style="padding:18px 28px;border-top:1px solid {_BORDER};background:#fafbfc;">
        <p style="margin:0;font-size:12px;line-height:1.5;color:{_FAINT};">
          {_t(lang, "auto_footer")}
          <a href="{_esc(base_url)}/settings" style="color:{_MUTED};">{_t(lang, "manage_prefs")}</a>.
        </p>
        <p style="margin:8px 0 0;font-size:11px;color:{_FAINT};">{_t(lang, "not_advice")}</p>
      </td></tr>

    </table>
  </td></tr>
</table>
</body>
</html>"""
