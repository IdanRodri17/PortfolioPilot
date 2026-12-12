"""Nodes of digest_graph (V31): the daily pulse and the weekly brief.

    fetch_market   prices, benchmarks, FX, events (and for the brief: 7-day
                   changes, watchlist, sectors). Network only, no DB.
    compute_deltas build the facts + pick the focus symbols (pure, logic.py).
    personalize    a few remembered insights from the graph's own store.
    fetch_news     one branch per focus symbol (Send fan-out), cached per day.
    write_digest   ONE small-model call with structured output. It writes the
                   words only: headline, a "why" per focus symbol, a personal
                   line. Every number in the message is rendered from facts.
    check_numbers  any number in the model's text must match a computed one;
                   one retry with the problems, then whatever failed is dropped.

Like the report graph, no node touches the app's DB (pattern #7): the
boundary passes snapshots in and saves the new one after sending.
"""

from __future__ import annotations

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Callable, List, Optional

from langchain_core.prompts import ChatPromptTemplate
from langgraph.errors import NodeError
from langgraph.store.base import BaseStore
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.delivery.alerts import _fetch_market
from app.graph.digest import logic
from app.graph.digest.state import DigestState, NewsTask
from app.tools.news_search import fetch_news as _tavily_news
from app.tools.stock_data import (
    StockDataError,
    fetch_period_change,
    fetch_stock_data,
    fx_rate_is_live,
    get_sector,
    is_crypto,
    upcoming_events,
    usd_ils_rate,
)

logger = logging.getLogger(__name__)

# S&P 500 for the US side, TA-125 for the Israeli side (yfinance symbols).
BENCHMARKS = (("SPY", "S&P 500"), ("^TA125.TA", "TA-125"))
FX_SYMBOL = "ILS=X"  # shekels per dollar
MAX_ATTEMPTS = 2  # write_digest runs at most twice (one retry after the check)


def _parallel(fn: Callable, items: list) -> list:
    """Run a blocking per-symbol fetch for many symbols at once."""
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(items))) as pool:
        return list(pool.map(fn, items))


# ─── fetch_market ──────────────────────────────────────────────────────


def _benchmark_24h(item: tuple[str, str]) -> dict:
    symbol, name = item
    try:
        pct = fetch_stock_data(symbol)["change_24h_percent"]
    except StockDataError:
        pct = None
    return {"name": name, "symbol": symbol, "change_pct": pct}


def _benchmark_period(days: int):
    def one(item: tuple[str, str]) -> dict:
        symbol, name = item
        return {"name": name, "symbol": symbol, "change_pct": fetch_period_change(symbol, days)}

    return one


def _fetch_market_sync(state: DigestState) -> dict:
    holdings = state["holdings"]
    kind = state["kind"]
    today = date.fromisoformat(state["as_of"])
    out: dict = {"market": _fetch_market(holdings)}
    out["fx_usd_ils"] = usd_ils_rate() if fx_rate_is_live() else None
    # V35: how the dollar moved against the shekel over the same window, so
    # the message can say what the move was worth in shekels.
    out["fx_change_pct"] = (
        fetch_period_change(FX_SYMBOL, logic.PERIOD_DAYS[kind])
        if out["fx_usd_ils"]
        else None
    )

    stocks = [s for s in holdings if not is_crypto(s)]
    days = logic.EVENT_DAYS[kind]
    out["events"] = [
        e for evs in _parallel(lambda s: upcoming_events(s, today, days), stocks) for e in evs
    ]

    if kind == "pulse":
        out["benchmarks"] = _parallel(_benchmark_24h, list(BENCHMARKS))
        return out

    syms = list(holdings)
    period = logic.PERIOD_DAYS[kind]
    out["benchmarks"] = _parallel(_benchmark_period(period), list(BENCHMARKS))
    out["week_changes"] = dict(
        zip(syms, _parallel(lambda s: fetch_period_change(s, period), syms))
    )
    watch = [s for s in (state.get("watchlist") or []) if s not in holdings][:10]
    out["watchlist_changes"] = dict(
        zip(watch, _parallel(lambda s: fetch_period_change(s, period), watch))
    )
    out["sectors"] = {
        s: ("Crypto" if is_crypto(s) else get_sector(s)) for s in syms
    }
    return out


async def fetch_market(state: DigestState) -> dict:
    """All market inputs in one node. Async so LangGraph's per-node timeout can
    apply (sync nodes can't be cancelled); the blocking calls run in a thread."""
    return await asyncio.to_thread(_fetch_market_sync, state)


def fetch_market_failed(state: DigestState, error: NodeError) -> Command:
    """error_handler for fetch_market: after the retries/timeout, carry on with
    no market data. compute_deltas then sees nothing priced and the boundary
    reports the failure instead of sending a $0 pulse. A handler's plain return
    ends the run, so it routes on explicitly with Command(goto=...)."""
    logger.warning("digest fetch_market failed for %s: %s", state.get("user_id"), error.error)
    return Command(
        update={
            "market": {},
            "benchmarks": [],
            "fx_usd_ils": None,
            "fx_change_pct": None,
            "events": [],
        },
        goto="compute_deltas",
    )


# ─── compute_deltas ────────────────────────────────────────────────────


def compute_deltas(state: DigestState) -> dict:
    common = dict(
        holdings=state["holdings"],
        market=state.get("market") or {},
        benchmarks=state.get("benchmarks") or [],
        events=state.get("events") or [],
        fx_usd_ils=state.get("fx_usd_ils"),
        fx_change_pct=state.get("fx_change_pct"),
        as_of=state["as_of"],
    )
    if state["kind"] == "pulse":
        facts = logic.build_pulse_facts(prev_snapshot=state.get("prev_snapshot"), **common)
    else:
        facts = logic.build_brief_facts(
            week_snapshot=state.get("week_snapshot"),
            week_changes=state.get("week_changes") or {},
            sectors=state.get("sectors") or {},
            watchlist_changes=state.get("watchlist_changes") or {},
            concentration_pct=state.get("concentration_pct"),
            kind=state["kind"],
            **common,
        )
    if not facts["total_usd"]:
        # Nothing priced (market data down): nothing honest to say.
        facts["quiet"] = True
    return {"facts": facts, "focus": logic.pick_focus(facts)}


def route_after_compute(state: DigestState) -> str:
    """A quiet pulse needs no news and no LLM: the renderer's one-liner is the
    whole message, so the run ends here and costs nothing."""
    return "end" if state["facts"].get("quiet") else "personalize"


# ─── personalize ───────────────────────────────────────────────────────


def personalize(state: DigestState, *, store: BaseStore) -> dict:
    """Top remembered insights for this user, from the report graph's store
    ("memories", user_id). Read-only; a store failure just means no personal
    line."""
    if store is None:
        return {"memories": []}
    syms = ", ".join(sorted(state["holdings"])) or "no holdings"
    try:
        items = store.search(
            ("memories", state["user_id"]),
            query=f"Preferences and decisions about these holdings: {syms}",
            limit=3,
        )
    except Exception as exc:  # noqa: BLE001 — never sink a pulse over memory
        logger.warning("digest personalize: store search failed — %s", exc)
        return {"memories": []}
    return {"memories": [dict(i.value) for i in items]}


def route_to_news(state: DigestState):
    """Fan out one fetch_news per focus symbol; with no focus go straight to
    the writer."""
    from langgraph.types import Send

    focus = state.get("focus") or []
    if not focus:
        return "write_digest"
    return [
        Send("fetch_news", {"symbol": s, "kind": state["kind"], "as_of": state["as_of"]})
        for s in focus
    ]


# ─── fetch_news ────────────────────────────────────────────────────────


def _news_sync(task: NewsTask) -> list[dict]:
    days = {"pulse": 2, "brief": 7, "monthly": 14}.get(task["kind"], 7)
    try:
        items = _tavily_news(task["symbol"], max_results=3, days=days)
    except Exception as exc:  # noqa: BLE001 — no news is fine, the line just goes
        logger.warning("digest fetch_news failed for %s — %s", task["symbol"], exc)
        return []
    return [
        {"title": i.get("title", ""), "content": (i.get("content") or "")[:400]}
        for i in items
    ]


async def fetch_news(task: NewsTask) -> dict:
    """News for one focus symbol. Cached by LangGraph per (symbol, kind, day)
    — see the CachePolicy in builder.py — so a second run the same day (or a
    preview followed by the real send) doesn't spend Tavily credits again."""
    return {"news": {task["symbol"]: await asyncio.to_thread(_news_sync, task)}}


def news_cache_key(task: NewsTask) -> str:
    return f"{task.get('symbol')}|{task.get('kind')}|{task.get('as_of')}"


# ─── write_digest ──────────────────────────────────────────────────────


class MoverNote(BaseModel):
    symbol: str = Field(description="One of the focus symbols, exactly as given.")
    note: str = Field(
        description="One short sentence on why it moved, based only on the news "
        "given. No numbers."
    )


class DigestNarrative(BaseModel):
    headline: str = Field(description="One short line that sums up the day or week.")
    mover_notes: List[MoverNote] = Field(default_factory=list)
    personal_note: Optional[str] = Field(
        default=None,
        description="One line tying the facts to a remembered preference, or null "
        "when no memory applies.",
    )
    week_summary: Optional[str] = Field(
        default=None, description="Weekly brief only: 2-3 sentences on the week."
    )
    watch_next: Optional[str] = Field(
        default=None, description="Weekly brief only: one line on what to watch next week."
    )


SYSTEM_PROMPT = (
    "You write the words of a short portfolio update. The numbers are already "
    "computed and are shown to the reader next to your text, so:\n"
    "  - Do not write numbers, percentages, prices or dates. Describe direction "
    "and reasons in words.\n"
    "  - mover_notes: only for the focus symbols, one sentence each, grounded in "
    "the news given. If the news doesn't explain the move, say the news has no "
    "clear reason. Never invent a reason.\n"
    "  - personal_note: only if one of the remembered insights clearly applies "
    "to today's facts; otherwise null. Never invent preferences.\n"
    "  - This is information, not advice: no 'buy', 'sell' or other instructions.\n"
    "{kind_instruction}{language_instruction}"
)

HUMAN_PROMPT = (
    "Kind: {kind}\n\nFacts (JSON):\n{facts}\n\nFocus symbols: {focus}\n\n"
    "News per focus symbol:\n{news}\n\nRemembered insights:\n{memories}\n"
    "{feedback}"
)

_prompt = ChatPromptTemplate.from_messages(
    [("system", SYSTEM_PROMPT), ("human", HUMAN_PROMPT)]
)

_writer = None


def _get_writer():
    """The structured-output chain, built on first use (tests replace it)."""
    global _writer
    if _writer is None:
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(model=get_settings().openai_model_digest, temperature=0.2)
        _writer = _prompt | llm.with_structured_output(DigestNarrative)
    return _writer


def _language_instruction(language: str | None) -> str:
    if (language or "en") != "he":
        return ""
    return (
        "\n\nLanguage: write every field in natural, everyday Hebrew, the way a "
        "friend who follows the market would text it. Short sentences. Keep "
        "tickers and names like S&P 500 or ETF in English; don't translate "
        "finance terms into formal Hebrew."
    )


def _kind_instruction(kind: str) -> str:
    if kind == "pulse":
        return (
            "\n\nThis is the DAILY PULSE: very short. headline at most ~10 words. "
            "Leave week_summary and watch_next null."
        )
    if kind == "monthly":
        return (
            "\n\nThis is the MONTHLY SUMMARY of the past month: headline plus "
            "week_summary (2-3 sentences on how the MONTH went for this portfolio, "
            "best and worst holding, how it compared to the market, and how much "
            "of the move came from the dollar against the shekel if the facts show "
            "it) and watch_next (one line on the month ahead, based on the "
            "upcoming events in the facts if there are any)."
        )
    return (
        "\n\nThis is the WEEKLY BRIEF: headline plus week_summary (2-3 sentences "
        "on how the week went for this portfolio, best and worst holding, how it "
        "compared to the market) and watch_next (one line, based on the upcoming "
        "events in the facts if there are any)."
    )


def _compact_facts(facts: dict) -> str:
    return json.dumps(facts, ensure_ascii=False, default=str)


def write_digest(state: DigestState) -> dict:
    attempts = state.get("attempts", 0) + 1
    problems = state.get("guardrail_problems") or []
    feedback = (
        "\nYour previous answer was rejected:\n- " + "\n- ".join(problems)
        + "\nRewrite it without those numbers."
        if problems
        else ""
    )
    news = state.get("news") or {}
    news_block = "\n".join(
        f"{sym}: " + " | ".join(f"{n['title']}: {n['content']}" for n in items)
        if items
        else f"{sym}: (no news found)"
        for sym, items in news.items()
    ) or "(none)"
    memories = state.get("memories") or []
    try:
        result: DigestNarrative = _get_writer().invoke(
            {
                "kind": state["kind"],
                "facts": _compact_facts(state["facts"]),
                "focus": ", ".join(state.get("focus") or []) or "(none)",
                "news": news_block,
                "memories": "\n".join(f"- {m.get('insight', m)}" for m in memories)
                or "(none)",
                "feedback": feedback,
                "kind_instruction": _kind_instruction(state["kind"]),
                "language_instruction": _language_instruction(state.get("language")),
            }
        )
    except Exception as exc:  # noqa: BLE001 — the numbers still go out without words
        logger.warning("digest write_digest failed — %s", exc)
        return {"narrative_draft": {}, "attempts": MAX_ATTEMPTS, "llm_error": str(exc)}
    return {"narrative_draft": result.model_dump(), "attempts": attempts}


# ─── check_numbers ─────────────────────────────────────────────────────


def check_numbers(state: DigestState) -> dict:
    clean, problems = logic.check_narrative(
        state.get("narrative_draft"), state["facts"], state.get("focus") or []
    )
    if problems:
        logger.info("digest check_numbers: %s", "; ".join(problems))
    return {"narrative": clean, "guardrail_problems": problems}


def route_after_check(state: DigestState) -> str:
    """One retry when the model wrote a number we didn't compute."""
    if state.get("guardrail_problems") and state.get("attempts", 0) < MAX_ATTEMPTS:
        return "write_digest"
    return "end"
