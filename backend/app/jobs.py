"""
Scheduled jobs and one-off tasks, runnable outside the web server (V54).

The web process runs these jobs itself on an in-process APScheduler tick
(see main.lifespan). On Kubernetes you may prefer to switch that off
(SCHEDULER_ENABLED=false) and run each job as its own CronJob, and to run the
schema setup once as a Job before the Deployment rolls out
(MIGRATE_ON_STARTUP=false). This module is the entry point for both:

    python -m app.jobs list
    python -m app.jobs migrate              # tables, column patches, LangGraph store + checkpointer
    python -m app.jobs deliveries           # one job
    python -m app.jobs all                  # every job once, in order

Every job is idempotent (deduped by last_sent_at / per-key state), so a run
that overlaps the in-process tick, or a retried CronJob, never double-sends.
The process exits non-zero when any job fails, so a CronJob reports the
failure instead of hiding it.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta

logger = logging.getLogger("app.jobs")


@dataclass(frozen=True)
class ScheduledJob:
    """One recurring job.

    name: the CLI name (python -m app.jobs <name>) and a good CronJob name.
    scheduler_id: the APScheduler job id the web process has always used.
    every: how often the in-process scheduler runs it. None = the
        DUE_CHECK_INTERVAL_MINUTES setting.
    first_run_delay: how long after boot the first in-process run waits.
    """

    name: str
    scheduler_id: str
    load: Callable[[], Callable[[], Awaitable[object]]]
    every: timedelta | None
    first_run_delay: timedelta
    summary: str


# The functions are imported lazily (load) so `python -m app.jobs list` and the
# web app's import of this module stay cheap and free of circular imports.
def _dispatch_due():
    from app.delivery.dispatcher import dispatch_due

    return dispatch_due


def _alerts():
    from app.delivery.alerts import evaluate_alerts_due

    return evaluate_alerts_due


def _finance_reminders():
    from app.finance.reminders import evaluate_finance_reminders_due

    return evaluate_finance_reminders_due


def _fund_returns():
    from app.finance.fund_returns import evaluate_fund_returns_due

    return evaluate_fund_returns_due


def _child_fund_compare():
    from app.finance.child_fund_compare import evaluate_child_fund_compare_due

    return evaluate_child_fund_compare_due


def _fund_fees():
    from app.finance.fund_fees import evaluate_fund_fees_due

    return evaluate_fund_fees_due


JOBS: tuple[ScheduledJob, ...] = (
    ScheduledJob(
        "deliveries",
        "due_deliveries",
        _dispatch_due,
        None,
        timedelta(0),
        "Scheduled reports and digests whose time has come (Telegram/email/push).",
    ),
    ScheduledJob(
        "alerts",
        "threshold_alerts",
        _alerts,
        None,
        timedelta(0),
        "Price / portfolio-move / concentration alerts (no LLM).",
    ),
    ScheduledJob(
        "finance-reminders",
        "finance_reminders",
        _finance_reminders,
        None,
        timedelta(0),
        "Household money reminders (tax refund, 106, study-fund liquidity, policy end).",
    ),
    ScheduledJob(
        "fund-returns",
        "fund_returns",
        _fund_returns,
        timedelta(hours=6),
        timedelta(minutes=2),
        "Official monthly returns of every linked fund (data.gov.il).",
    ),
    ScheduledJob(
        "child-fund-compare",
        "child_fund_compare",
        _child_fund_compare,
        timedelta(hours=6),
        timedelta(minutes=4),
        "Returns of every child-savings fund, for the peer comparison.",
    ),
    ScheduledJob(
        "fund-fees",
        "fund_fees",
        _fund_fees,
        timedelta(hours=6),
        timedelta(minutes=6),
        "Fees and trailing returns of each linked fund and its group.",
    ),
)

JOBS_BY_NAME = {job.name: job for job in JOBS}


def migrate_database() -> None:
    """Create tables and apply the additive column patches. Idempotent.

    The LangGraph store and checkpointer create their own tables when opened
    (their setup() calls), which run_migrations() below also does.
    """
    import app.db.registry  # noqa: F401  (registers every model)
    from app.db.base import Base, engine
    from app.db.light_migrations import run_light_migrations

    Base.metadata.create_all(bind=engine)
    run_light_migrations(engine)


async def _open_persistence() -> None:
    from app.graph.builder import set_checkpointer
    from app.graph.persistence.checkpointer import open_checkpointer
    from app.graph.persistence.store import open_store

    open_store()  # also runs the store's setup()
    set_checkpointer(await open_checkpointer())  # also runs the saver's setup()


async def _close_persistence() -> None:
    from app.graph.persistence.checkpointer import close_checkpointer
    from app.graph.persistence.store import close_store
    from app.observability.tracing import flush_tracing

    for step in (flush_tracing, close_checkpointer, close_store):
        try:
            result = step()
            if asyncio.iscoroutine(result):
                await result
        except Exception:  # noqa: BLE001 - shutdown must not mask the job's result
            logger.exception("Shutdown step %s failed", step.__name__)


async def run(command: str) -> int:
    """Run one command; return the process exit code."""
    if command == "migrate":
        migrate_database()
        await _open_persistence()
        await _close_persistence()
        logger.warning("migrate: done")
        return 0

    names = [job.name for job in JOBS] if command == "all" else [command]
    failed: list[str] = []
    await _open_persistence()
    try:
        for name in names:
            job = JOBS_BY_NAME[name]
            try:
                result = await job.load()()
                logger.warning("%s: done %s", name, result if result is not None else "")
            except Exception:  # noqa: BLE001 - report and keep going with the rest
                logger.exception("%s: failed", name)
                failed.append(name)
    finally:
        await _close_persistence()
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.jobs",
        description="Run PortfolioPilot's schema setup or scheduled jobs once.",
    )
    choices = ["list", "migrate", "all", *JOBS_BY_NAME]
    parser.add_argument("command", choices=choices)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.command == "list":
        for job in JOBS:
            every = "DUE_CHECK_INTERVAL_MINUTES" if job.every is None else str(job.every)
            print(f"{job.name:<20} every {every:<28} {job.summary}")
        return 0

    # Settings are validated here, so a missing env var fails the Job at once.
    from app.core.config import get_settings

    get_settings()
    return asyncio.run(run(args.command))


if __name__ == "__main__":
    sys.exit(main())
