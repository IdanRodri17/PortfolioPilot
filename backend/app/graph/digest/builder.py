"""digest_graph — the daily pulse and weekly brief (V31).

    START → fetch_market → compute_deltas ─┬─(quiet)──────────────────────────→ END
                                           └→ personalize ─┬→ fetch_news × N ─┐
                                                           └──────────────────┴→ write_digest
                                                                                    ↓
                                                     END ←(ok / out of retries)─ check_numbers
                                                     write_digest ←(bad number, 1 retry)┘

Separate from the report graph (graph/builder.py) on purpose: the daily pulse
must be cheap (one small-model call, a few news searches, nothing at all on a
quiet day) and the full report already exists for the deep dive.

LangGraph features this graph uses (the learning side of V31):
  - Send() fan-out for news, only for the focus symbols, merged by a reducer.
  - Per-node timeout + RetryPolicy + error_handler on fetch_market (timeouts
    need async nodes: sync Python can't be cancelled).
  - CachePolicy on fetch_news: one Tavily search per symbol per day.
  - Store injection into personalize (the report graph's memory, read-only).
  - A guardrail cycle (check_numbers → write_digest), capped at one retry.
"""

from langgraph.cache.memory import InMemoryCache
from langgraph.graph import END, START, StateGraph
from langgraph.store.base import BaseStore
from langgraph.types import CachePolicy, RetryPolicy

from app.graph.digest import nodes
from app.graph.digest.state import DigestState

FETCH_TIMEOUT_SECONDS = 90
NEWS_TIMEOUT_SECONDS = 30
NEWS_CACHE_TTL_SECONDS = 24 * 3600


def build_digest_graph(store: BaseStore | None = None, cache=None):
    builder = StateGraph(DigestState)

    builder.add_node(
        "fetch_market",
        nodes.fetch_market,
        timeout=FETCH_TIMEOUT_SECONDS,
        retry_policy=RetryPolicy(max_attempts=2, initial_interval=2.0),
        error_handler=nodes.fetch_market_failed,
    )
    builder.add_node("compute_deltas", nodes.compute_deltas)
    builder.add_node("personalize", nodes.personalize)
    builder.add_node(
        "fetch_news",
        nodes.fetch_news,
        timeout=NEWS_TIMEOUT_SECONDS,
        cache_policy=CachePolicy(key_func=nodes.news_cache_key, ttl=NEWS_CACHE_TTL_SECONDS),
    )
    builder.add_node("write_digest", nodes.write_digest)
    builder.add_node("check_numbers", nodes.check_numbers)

    builder.add_edge(START, "fetch_market")
    builder.add_edge("fetch_market", "compute_deltas")
    builder.add_conditional_edges(
        "compute_deltas", nodes.route_after_compute, {"personalize": "personalize", "end": END}
    )
    builder.add_conditional_edges(
        "personalize", nodes.route_to_news, ["fetch_news", "write_digest"]
    )
    builder.add_edge("fetch_news", "write_digest")
    builder.add_edge("write_digest", "check_numbers")
    builder.add_conditional_edges(
        "check_numbers",
        nodes.route_after_check,
        {"write_digest": "write_digest", "end": END},
    )
    return builder.compile(store=store, cache=cache or InMemoryCache())


def _default_graph():
    from app.graph.persistence.store import store as memory_store

    return build_digest_graph(store=memory_store)


# Module-level singleton, like graph/builder.py. No checkpointer: the digest
# has no human-in-the-loop pause, so there's nothing to resume.
digest_graph = _default_graph()
