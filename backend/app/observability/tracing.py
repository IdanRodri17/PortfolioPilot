"""
Tracing + per-report token/cost accounting (V27).

Two independent pieces, both attached as LangChain callbacks through the
RunnableConfig every graph run already receives:

    UsageTracker
        A tiny in-process callback that sums input/output tokens per model for
        ONE graph run and turns them into an estimated USD cost. Always on, no
        external service. The total is logged per report, so even without a
        tracing backend you can see what a report costs.

    Langfuse CallbackHandler
        Optional. Enabled only when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY
        are set. Every graph run becomes one Langfuse trace with a span per
        node and per LLM call. user_id / session_id / tags ride in the config
        metadata under the `langfuse_*` keys, which the handler reads off the
        root run.

LangSmith works with zero code: set LANGSMITH_TRACING=true and
LANGSMITH_API_KEY and LangChain picks it up from the environment. The same
tags + metadata below show up there too, so both backends can be compared.

Usage:
    config, usage = build_run_config(
        thread_id=report_id, user_id=user_id, run_kind="manual"
    )
    await graph.ainvoke(initial_state, config=config)
    usage.log_summary(report_id)
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# USD per 1M tokens (input, output). Longest prefix wins, so dated model names
# like "gpt-4o-mini-2024-07-18" resolve to "gpt-4o-mini", not "gpt-4o".
# An estimate for visibility only: update when OpenAI changes its prices.
MODEL_PRICES_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}


def _price_for(model: str) -> tuple[float, float] | None:
    for prefix in sorted(MODEL_PRICES_PER_1M, key=len, reverse=True):
        if model.startswith(prefix):
            return MODEL_PRICES_PER_1M[prefix]
    return None


@dataclass
class ModelUsage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class UsageTracker(BaseCallbackHandler):
    """Collects token usage per model for a single graph run.

    The fan-out runs sentiment agents concurrently, so on_llm_end can fire from
    several branches at once; a lock keeps the counters consistent.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.by_model: dict[str, ModelUsage] = {}

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generations in response.generations:
            for gen in generations:
                message = getattr(gen, "message", None)
                usage = getattr(message, "usage_metadata", None) or {}
                if not usage:
                    continue
                meta = getattr(message, "response_metadata", None) or {}
                model = (
                    meta.get("model_name")
                    or (response.llm_output or {}).get("model_name")
                    or "unknown"
                )
                with self._lock:
                    entry = self.by_model.setdefault(model, ModelUsage())
                    entry.calls += 1
                    entry.input_tokens += int(usage.get("input_tokens", 0))
                    entry.output_tokens += int(usage.get("output_tokens", 0))

    @property
    def total_tokens(self) -> int:
        return sum(u.input_tokens + u.output_tokens for u in self.by_model.values())

    @property
    def estimated_cost_usd(self) -> float:
        total = 0.0
        for model, u in self.by_model.items():
            price = _price_for(model)
            if price is None:
                continue
            total += u.input_tokens / 1e6 * price[0] + u.output_tokens / 1e6 * price[1]
        return round(total, 6)

    def summary(self) -> dict:
        return {
            "llm_calls": sum(u.calls for u in self.by_model.values()),
            "total_tokens": self.total_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "by_model": {
                m: {
                    "calls": u.calls,
                    "input_tokens": u.input_tokens,
                    "output_tokens": u.output_tokens,
                }
                for m, u in self.by_model.items()
            },
        }

    def log_summary(self, report_id: str) -> dict:
        s = self.summary()
        logger.warning(
            "report %s usage: %d LLM calls, %d tokens, ~$%.4f",
            report_id,
            s["llm_calls"],
            s["total_tokens"],
            s["estimated_cost_usd"],
        )
        return s


def langfuse_enabled() -> bool:
    settings = get_settings()
    return bool(settings.langfuse_public_key and settings.langfuse_secret_key)


def _langfuse_handler():
    """A fresh Langfuse handler per run, or None when Langfuse isn't configured.

    Imported lazily so the app still boots when the package is absent.
    """
    if not langfuse_enabled():
        return None
    try:
        from langfuse.langchain import CallbackHandler
    except ImportError:
        logger.warning("Langfuse keys are set but the langfuse package is missing.")
        return None
    return CallbackHandler()


def build_run_config(
    *,
    thread_id: str,
    user_id: str | None,
    run_kind: str,
    usage: UsageTracker | None = None,
) -> tuple[dict, UsageTracker]:
    """RunnableConfig for one graph run: checkpointer thread + tracing.

    run_kind tags where the run came from ("manual", "scheduled", "resume"),
    so traces can be filtered by it. session_id = thread_id = report_id, which
    groups a run and its later memory-review resume into one Langfuse session.
    """
    usage = usage or UsageTracker()
    callbacks: list = [usage]
    handler = _langfuse_handler()
    if handler is not None:
        callbacks.append(handler)

    metadata: dict[str, Any] = {
        "run_kind": run_kind,
        "langfuse_session_id": thread_id,
        "langfuse_tags": [run_kind],
    }
    if user_id:
        metadata["langfuse_user_id"] = user_id

    config = {
        "configurable": {"thread_id": thread_id},
        "callbacks": callbacks,
        "run_name": "portfolio_report",
        "tags": [run_kind],
        "metadata": metadata,
    }
    return config, usage


def flush_tracing() -> None:
    """Send buffered spans before shutdown. No-op when Langfuse is off."""
    if not langfuse_enabled():
        return
    try:
        from langfuse import get_client

        get_client().flush()
    except Exception:  # noqa: BLE001 — never fail shutdown over tracing
        logger.exception("Langfuse flush failed")
