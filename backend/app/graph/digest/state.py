"""State for digest_graph — the daily pulse and the weekly brief (V31).

A separate, smaller graph from the report graph (graph/builder.py). It shares
the tools and the memory store, not the state: the report graph's state is
built around a full LLM analysis, this one around computed deltas.

Inputs (set by the boundary in delivery/digest_dispatcher.py, which owns all DB
access): user_id, kind, language, holdings, watchlist, prev_snapshot,
week_snapshot, concentration_pct, as_of.
"""

from typing import Annotated, Any, Dict, List, Literal, TypedDict

DigestKind = Literal["pulse", "brief", "monthly"]


def merge_dicts(left: dict | None, right: dict | None) -> dict:
    """Reducer for the news fan-out: each fetch_news branch returns
    {symbol: [...]}, and the branches' dicts are merged instead of the last one
    overwriting the rest."""
    return {**(left or {}), **(right or {})}


class DigestState(TypedDict, total=False):
    # ─── inputs (plain values from the boundary) ───
    user_id: str
    kind: DigestKind
    language: str  # "he" | "en"
    holdings: Dict[str, float]
    watchlist: List[str]
    prev_snapshot: Dict[str, Any] | None  # pulse baseline (yesterday)
    week_snapshot: Dict[str, Any] | None  # brief baseline (a week ago)
    concentration_pct: float | None  # the user's alert threshold, if set
    as_of: str  # the user's local date, YYYY-MM-DD

    # ─── fetch_market ───
    market: Dict[str, dict]
    benchmarks: List[dict]
    fx_usd_ils: float | None
    fx_change_pct: float | None  # V35: USD/ILS move over the window
    events: List[dict]
    week_changes: Dict[str, float | None]
    watchlist_changes: Dict[str, float | None]
    sectors: Dict[str, str]

    # ─── compute_deltas ───
    facts: Dict[str, Any]
    focus: List[str]

    # ─── fetch_news (fan-out, one branch per focus symbol) ───
    news: Annotated[Dict[str, list], merge_dicts]

    # ─── personalize ───
    memories: List[dict]

    # ─── write_digest / check_numbers ───
    narrative_draft: Dict[str, Any]
    narrative: Dict[str, Any]  # what passed the number check
    guardrail_problems: List[str]
    attempts: int
    llm_error: str | None


class NewsTask(TypedDict):
    """The payload each Send("fetch_news", ...) branch gets."""

    symbol: str
    kind: DigestKind
    as_of: str
