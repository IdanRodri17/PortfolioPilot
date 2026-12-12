"""V27: per-report token/cost accounting and the run config builder."""

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from app.observability import tracing
from app.observability.tracing import UsageTracker, _price_for, build_run_config


def _result(model: str, inp: int, out: int) -> LLMResult:
    msg = AIMessage(
        content="x",
        usage_metadata={"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out},
        response_metadata={"model_name": model},
    )
    return LLMResult(generations=[[ChatGeneration(message=msg)]])


def test_price_prefers_longest_prefix():
    assert _price_for("gpt-4o-mini-2024-07-18") == (0.15, 0.60)
    assert _price_for("gpt-4o-2024-08-06") == (2.50, 10.00)
    assert _price_for("some-other-model") is None


def test_usage_tracker_sums_per_model_and_costs():
    t = UsageTracker()
    t.on_llm_end(_result("gpt-4o-mini-2024-07-18", 1_000_000, 0))
    t.on_llm_end(_result("gpt-4o-mini-2024-07-18", 0, 1_000_000))
    t.on_llm_end(_result("gpt-4o-2024-08-06", 1_000_000, 0))

    s = t.summary()
    assert s["llm_calls"] == 3
    assert s["total_tokens"] == 3_000_000
    assert s["by_model"]["gpt-4o-mini-2024-07-18"]["calls"] == 2
    # 0.15 + 0.60 (mini) + 2.50 (4o)
    assert s["estimated_cost_usd"] == 3.25


def test_usage_tracker_ignores_unknown_model_in_cost():
    t = UsageTracker()
    t.on_llm_end(_result("mystery", 500, 500))
    assert t.total_tokens == 1000
    assert t.estimated_cost_usd == 0.0


def test_build_run_config_without_langfuse(monkeypatch):
    monkeypatch.setattr(tracing, "langfuse_enabled", lambda: False)
    config, usage = build_run_config(thread_id="r1", user_id="u1", run_kind="scheduled")

    assert config["configurable"] == {"thread_id": "r1"}
    assert config["callbacks"] == [usage]
    assert config["tags"] == ["scheduled"]
    assert config["metadata"]["langfuse_session_id"] == "r1"
    assert config["metadata"]["langfuse_user_id"] == "u1"


def test_build_run_config_adds_langfuse_handler_when_enabled(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(tracing, "_langfuse_handler", lambda: sentinel)
    config, usage = build_run_config(thread_id="r2", user_id=None, run_kind="resume")

    assert config["callbacks"] == [usage, sentinel]
    assert "langfuse_user_id" not in config["metadata"]


def test_callbacks_reach_llm_calls_inside_parallel_graph_nodes(monkeypatch):
    """The tracker sees LLM calls made inside Send fan-out branches, i.e. the
    config's callbacks propagate the same way they will in the real graph."""
    import operator
    from typing import Annotated, TypedDict

    from langchain_core.language_models.fake_chat_models import (
        FakeMessagesListChatModel,
    )
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Send

    monkeypatch.setattr(tracing, "langfuse_enabled", lambda: False)
    reply = AIMessage(
        content="ok",
        usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
        response_metadata={"model_name": "gpt-4o-mini"},
    )
    llm = FakeMessagesListChatModel(responses=[reply] * 3)

    class S(TypedDict, total=False):
        symbols: list[str]
        symbol: str
        out: Annotated[list[str], operator.add]

    async def agent(state: S):
        msg = await llm.ainvoke(state["symbol"])
        return {"out": [msg.content]}

    b = StateGraph(S)
    b.add_node("agent", agent)
    b.add_conditional_edges(
        START, lambda s: [Send("agent", {"symbol": x}) for x in s["symbols"]], ["agent"]
    )
    b.add_edge("agent", END)
    graph = b.compile()

    import asyncio

    config, usage = build_run_config(thread_id="r3", user_id="u", run_kind="manual")
    result = asyncio.run(graph.ainvoke({"symbols": ["AAPL", "MSFT", "TEVA"]}, config=config))

    assert result["out"] == ["ok", "ok", "ok"]
    assert usage.summary()["llm_calls"] == 3
    assert usage.total_tokens == 360
