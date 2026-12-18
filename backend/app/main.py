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
from fastapi.responses import JSONResponse
from sqlalchemy import text

# Importing config first ensures load_dotenv() runs and Settings is
# validated before anything else (e.g., the graph) tries to touch env vars.
from app.core.config import get_settings
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.db.base import engine
from app.jobs import JOBS, migrate_database  # V54: shared with the CronJobs

# Side-effect imports: register every ORM model on Base.metadata so
# create_all() actually creates the tables. Without them, Base.metadata is
# empty at startup and the tables never get made.
import app.db.registry  # noqa: F401  (every model; V54 moved the list there)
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
from app.graph.builder import set_checkpointer
from app.observability.tracing import flush_tracing
from app.api.delivery import router as delivery_router
from app.api.telegram import router as telegram_router
from app.api.deliveries import router as deliveries_router
from app.api.auth import router as auth_router
from app.api.digests import router as digests_router
from app.api.push import router as push_router  # V51

# Browser origins permitted to call the API come from CORS_ORIGINS (V54). The
# Next.js dev server runs on :3000 — a different origin from the backend's
# :8000 — so its EventSource and fetch calls are cross-origin and the browser
# blocks them without these headers. In production the Ingress serves the app
# and the API (under /backend) from one origin, so CORS isn't involved there.


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.migrate_on_startup:
        # V54: the same steps `python -m app.jobs migrate` runs. Turn this off
        # (MIGRATE_ON_STARTUP=false) when a Kubernetes Job runs them first.
        migrate_database()
    open_store()
    checkpointer = await open_checkpointer()
    set_checkpointer(checkpointer)

    # In-process scheduler. Each tick is intentionally dumb: it calls a job that
    # runs the real per-user due check and its own dedupe (last_sent_at or
    # per-key state), so an over-frequent tick can never double-send, and
    # running the same job from a Kubernetes CronJob (`python -m app.jobs
    # <name>`, V54) needs zero logic changes. The list lives in app/jobs.py.
    #
    # Started here (not at import) because AsyncIOScheduler binds to the running
    # event loop, the same reason the async checkpointer is opened here.
    scheduler: AsyncIOScheduler | None = None
    if settings.scheduler_enabled:
        scheduler = AsyncIOScheduler()
        interval = timedelta(minutes=settings.due_check_interval_minutes)
        now = datetime.now(timezone.utc)
        for job in JOBS:
            scheduler.add_job(
                job.load(),
                "interval",
                seconds=int((job.every or interval).total_seconds()),
                id=job.scheduler_id,
                max_instances=1,
                coalesce=True,
                next_run_time=now + job.first_run_delay,  # once on boot, then every interval
            )
        scheduler.start()
        logger.warning(
            "Scheduler started with %d jobs; the due checks run every %d min",
            len(JOBS),
            settings.due_check_interval_minutes,
        )
    else:
        logger.warning("SCHEDULER_ENABLED=false: run the jobs with `python -m app.jobs`")

    yield

    if scheduler is not None:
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
    settings = get_settings()
    # V54: no public API explorer on the server.
    docs_off = settings.is_production

    app = FastAPI(
        title="PortfolioPilot",
        version="0.40.0",
        description="Household finance assistant: portfolio, pensions, study funds, insurance, tax reminders, digests.",
        lifespan=lifespan,
        docs_url=None if docs_off else "/docs",
        redoc_url=None if docs_off else "/redoc",
        openapi_url=None if docs_off else "/openapi.json",
    )

    # Starlette middleware wraps the whole app regardless of add order, so
    # every route (incl. the SSE stream) gets the CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", summary="Liveness check")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/api/ready", summary="Readiness check: the database answers")
    def ready() -> JSONResponse:
        # V54: for a Kubernetes readinessProbe. /api/health says the process is
        # up (liveness); this says it can serve, so traffic waits while Postgres
        # is down instead of failing. Sync def: FastAPI runs it in a thread.
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 - any DB error means not ready
            logger.warning("Readiness check: database not reachable", exc_info=True)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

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
