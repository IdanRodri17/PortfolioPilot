"""
FastAPI application entry point.

Run with: uvicorn app.main:app --reload  (from backend/)

The create_app() factory pattern enables per-test app instances. V5 adds a
lifespan context manager: database/store provisioning that needs paired
startup AND shutdown hooks now lives there rather than as an imperative
call at construction time.
"""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Importing config first ensures load_dotenv() runs and Settings is
# validated before anything else (e.g., the graph) tries to touch env vars.
from app.core.config import get_settings
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.delivery.dispatcher import dispatch_due
from app.delivery.alerts import evaluate_alerts_due
from app.db.base import Base, engine
from app.db.light_migrations import run_light_migrations

# Side-effect imports: register every ORM model on Base.metadata so
# create_all() actually creates the tables. Without them, Base.metadata is
# empty at startup and the tables never get made.
import app.db.models
import app.db.finance_models  # V32: household finance tables
import app.db.forgotten_models  # V40: yearly unclaimed-money checks
import app.db.child_models  # child savings table
import app.db.tax_models  # V40: credit points, December checklist, reserve centre
import app.db.insurance_check_models  # V40: health-fund facts for the overlap check
import app.db.push_models  # V51: Web Push subscriptions
import app.db.deposit_models  # V43: monthly pension deposit rows
import app.db.fund_snapshot_models  # V44: fund fees + trailing returns
import app.db.job_refund_models  # V45: refunds after a job change / two employers
import app.db.cash_models  # V46: idle money in the current account
import app.db.reserve_benefit_models  # V47: arnona / mortgage / housing for reservists
import app.db.bank_fee_models  # V48: bank fee reform check
import logging  # noqa: F401

logger = logging.getLogger(__name__)

from app.graph.persistence.store import open_store, close_store
from app.graph.persistence.checkpointer import open_checkpointer, close_checkpointer
from app.api.generate import router as generate_router
from app.api.portfolio import router as portfolio_router
from app.api.import_portfolio import router as import_router
from app.api.reports import router as reports_router
from app.api.memories import router as memories_router
from app.api.finance import router as finance_router  # V32
from app.api.forgotten import router as forgotten_router  # V40
from app.api.children import router as children_router  # child savings
from app.api.tax_credits import router as tax_credits_router  # V40
from app.api.insurance_check import router as insurance_check_router  # V40
from app.api.nudges import router as nudges_router  # V42
from app.api.deposits import router as deposits_router  # V43
from app.api.fund_fees import router as fund_fees_router  # V44
from app.api.job_refunds import router as job_refunds_router  # V45
from app.api.cash import router as cash_router  # V46
from app.api.reserve_benefits import router as reserve_benefits_router  # V47
from app.api.bank_fees import router as bank_fees_router  # V48
from app.finance.reminders import evaluate_finance_reminders_due  # V32
from app.finance.fund_returns import evaluate_fund_returns_due  # V34
from app.finance.child_fund_compare import evaluate_child_fund_compare_due  # V41
from app.finance.fund_fees import evaluate_fund_fees_due  # V44
from app.graph.builder import set_checkpointer
from app.observability.tracing import flush_tracing
from app.api.delivery import router as delivery_router
from app.api.telegram import router as telegram_router
from app.api.deliveries import router as deliveries_router
from app.api.auth import router as auth_router
from app.api.digests import router as digests_router
from app.api.push import router as push_router  # V51

# Browser origins permitted to call the API. The Next.js dev server runs on
# :3000 — a different origin from the backend's :8000 — so its EventSource
# and fetch calls are cross-origin and the browser blocks them without these
# headers. curl sends no Origin, which is why SSE smoke tests pass without it.
_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=engine)
    # Additive ADD COLUMN IF NOT EXISTS for columns create_all can't add to
    # tables that already exist (e.g. V18's alert fields). Idempotent.
    run_light_migrations(engine)
    open_store()
    checkpointer = await open_checkpointer()
    set_checkpointer(checkpointer)

    # In-process delivery scheduler. The tick is intentionally dumb: every N
    # minutes it calls dispatch_due(), which runs the real per-user due check
    # and the last_sent_at dedupe — so an over-frequent tick can never
    # double-send, and swapping this for an external cron that POSTs
    # /api/run-due-deliveries needs zero logic changes.
    #
    # Started here (not at import) because AsyncIOScheduler binds to the running
    # event loop — the same reason the async checkpointer is opened in the
    # lifespan rather than at module load.
    scheduler = AsyncIOScheduler()
    interval = get_settings().due_check_interval_minutes
    scheduler.add_job(
        dispatch_due,
        "interval",
        minutes=interval,
        id="due_deliveries",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(
            timezone.utc
        ),  # fire once on boot, then every interval
    )
    # Threshold alerts (V18) ride the same tick but are a separate job: a cheap,
    # deterministic, no-LLM market-data check that pushes condition-based alerts
    # (price/portfolio move, concentration). Its own per-rule cooldown dedupe
    # lives in DeliveryPreference.alert_state, so a frequent tick never spams.
    scheduler.add_job(
        evaluate_alerts_due,
        "interval",
        minutes=interval,
        id="threshold_alerts",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc),
    )
    # V32: household finance reminders (tax refund/106/coordination, study-fund
    # liquidity, policy end). Deduped per reminder key; sends 09:00-21:00 IL.
    scheduler.add_job(
        evaluate_finance_reminders_due,
        "interval",
        minutes=interval,
        id="finance_reminders",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc),
    )
    # V34: official monthly fund returns for every linked fund. Each fund is
    # fetched at most once per 20h, so a 6-hour tick is cheap.
    scheduler.add_job(
        evaluate_fund_returns_due,
        "interval",
        hours=6,
        id="fund_returns",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc) + timedelta(minutes=2),
    )
    # V41: returns of every child-savings fund, for comparing a child's fund
    # with its peers. Refetched only when older than ~25 days.
    scheduler.add_job(
        evaluate_child_fund_compare_due,
        "interval",
        hours=6,
        id="child_fund_compare",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc) + timedelta(minutes=4),
    )
    # V44: fees and trailing returns of each linked fund and its group.
    # Refetched only when older than ~25 days.
    scheduler.add_job(
        evaluate_fund_fees_due,
        "interval",
        hours=6,
        id="fund_fees",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc) + timedelta(minutes=6),
    )
    scheduler.start()
    logger.warning(
        "Delivery scheduler started: dispatch_due + alerts now, then every %d min",
        interval,
    )

    yield

    scheduler.shutdown(wait=False)
    flush_tracing()  # V27: send buffered Langfuse spans before exit
    await close_checkpointer()
    close_store()


def create_app() -> FastAPI:
    """Construct the FastAPI application.

    Settings are validated at construction so missing env vars fail boot
    rather than the first request. Table/store provisioning happens in the
    lifespan context manager above, not here — so constructing the app no
    longer touches the database (cleaner for tests).
    """
    # Fail-fast settings validation. Raises ValidationError on missing vars.
    get_settings()

    app = FastAPI(
        title="PortfolioPilot",
        version="0.40.0",
        description="Household finance assistant: portfolio, pensions, study funds, insurance, tax reminders, digests.",
        lifespan=lifespan,
    )

    # Starlette middleware wraps the whole app regardless of add order, so
    # every route (incl. the SSE stream) gets the CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_ALLOWED_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", summary="Liveness check")
    async def health() -> dict:
        return {"status": "ok"}

    app.include_router(generate_router)
    app.include_router(portfolio_router)
    app.include_router(import_router)
    app.include_router(reports_router)
    app.include_router(memories_router)
    app.include_router(finance_router)  # V32
    app.include_router(forgotten_router)  # V40
    app.include_router(children_router)  # child savings
    app.include_router(tax_credits_router)  # V40
    app.include_router(insurance_check_router)  # V40
    app.include_router(nudges_router)  # V42
    app.include_router(deposits_router)  # V43
    app.include_router(fund_fees_router)  # V44
    app.include_router(job_refunds_router)  # V45
    app.include_router(cash_router)  # V46
    app.include_router(reserve_benefits_router)  # V47
    app.include_router(bank_fees_router)  # V48
    app.include_router(delivery_router)
    app.include_router(telegram_router)
    app.include_router(deliveries_router)
    app.include_router(auth_router)
    app.include_router(digests_router)
    app.include_router(push_router)  # V51

    return app


app = create_app()
