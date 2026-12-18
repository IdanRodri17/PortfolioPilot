"""V54: production settings guard, failed-login limiter, create_user helpers."""

from types import SimpleNamespace

import bcrypt
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api import auth as auth_api
from app.core.config import Settings
from app.core.login_limiter import LoginLimiter, login_limiter
from app.schemas.auth import AuthVerifyRequest
from app.tools import create_user

GOOD_SECRET = "x" * 40
BASE = dict(
    openai_api_key="sk",
    tavily_api_key="tv",
    database_url="postgresql+psycopg://portfoliopilot:Strong-1@postgres:5432/portfoliopilot",
    auth_secret=GOOD_SECRET,
    public_app_base_url="https://pp.example.com",
)


# ─── production settings guard ───────────────────────────────────────


def test_development_allows_dev_defaults():
    s = Settings(_env_file=None, **{**BASE, "auth_secret": None, "app_env": "development"})
    assert not s.is_production


def test_production_accepts_safe_settings():
    s = Settings(_env_file=None, **{**BASE, "app_env": "production", "cors_origins": "https://pp.example.com"})
    assert s.is_production
    assert s.cors_origin_list == ["https://pp.example.com"]


@pytest.mark.parametrize(
    "override",
    [
        {"auth_secret": None},
        {"auth_secret": "short"},
        {"database_url": "postgresql+psycopg://portfoliopilot:portfoliopilot@postgres:5432/portfoliopilot"},
        {"cors_origins": "*"},
        {"public_app_base_url": "http://pp.example.com"},
    ],
)
def test_production_refuses_unsafe_settings(override):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**BASE, "app_env": "production", **override})


def test_cors_origin_list_splits_and_trims():
    s = Settings(_env_file=None, **{**BASE, "cors_origins": " http://a:3000 , ,http://b "})
    assert s.cors_origin_list == ["http://a:3000", "http://b"]


# ─── limiter ──────────────────────────────────────────────────────────


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_limiter_blocks_an_email_after_five_failures_then_forgives():
    clock = Clock()
    lim = LoginLimiter(window_seconds=900, max_per_email=5, max_per_ip=20, clock=clock)
    for _ in range(5):
        assert lim.retry_after("A@x.com", "1.1.1.1") == 0
        lim.record_failure("A@x.com", "1.1.1.1")
    assert lim.retry_after("a@x.com", None) > 0  # case-insensitive
    clock.t += 901
    assert lim.retry_after("a@x.com", "1.1.1.1") == 0


def test_limiter_blocks_one_ip_spraying_many_emails():
    lim = LoginLimiter(max_per_email=5, max_per_ip=3, clock=Clock())
    for i in range(3):
        lim.record_failure(f"u{i}@x.com", "9.9.9.9")
    assert lim.retry_after("new@x.com", "9.9.9.9") > 0
    assert lim.retry_after("new@x.com", "8.8.8.8") == 0


def test_success_clears_the_email_failures():
    lim = LoginLimiter(max_per_email=2, clock=Clock())
    lim.record_failure("a@x.com", None)
    lim.record_success("a@x.com")
    lim.record_failure("a@x.com", None)
    assert lim.retry_after("a@x.com", None) == 0


# ─── /api/auth/verify with the limiter ────────────────────────────────


class FakeQuery:
    def __init__(self, user):
        self.user = user

    def filter(self, *_):
        return self

    def first(self):
        return self.user


class FakeDB:
    def __init__(self, user):
        self.user = user

    def query(self, _model):
        return FakeQuery(self.user)


@pytest.fixture(autouse=True)
def _fresh_limiter():
    login_limiter.reset()
    yield
    login_limiter.reset()


def _user(password: str):
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()
    return SimpleNamespace(id="idan", name="Idan", email="idan@example.com", hashed_password=hashed)


def test_verify_returns_429_after_repeated_failures_even_with_the_right_password():
    db = FakeDB(_user("right-password-123"))
    for _ in range(5):
        with pytest.raises(HTTPException) as e:
            auth_api.verify_credentials(AuthVerifyRequest(email="idan@example.com", password="wrong"), db, "1.2.3.4")
        assert e.value.status_code == 401
    with pytest.raises(HTTPException) as e:
        auth_api.verify_credentials(
            AuthVerifyRequest(email="Idan@Example.com", password="right-password-123"), db, "1.2.3.4"
        )
    assert e.value.status_code == 429
    assert int(e.value.headers["Retry-After"]) > 0


def test_verify_succeeds_and_unknown_email_counts_as_failure():
    db = FakeDB(_user("right-password-123"))
    out = auth_api.verify_credentials(AuthVerifyRequest(email=" idan@example.com ", password="right-password-123"), db, None)
    assert out.user_id == "idan"
    with pytest.raises(HTTPException) as e:
        auth_api.verify_credentials(AuthVerifyRequest(email="nobody@x.com", password="x"), FakeDB(None), None)
    assert e.value.status_code == 401


# ─── create_user helpers ─────────────────────────────────────────────


def test_password_rules():
    with pytest.raises(create_user.UserInputError):
        create_user.check_password("short")
    with pytest.raises(create_user.UserInputError):
        create_user.check_password("א" * 40)  # 80 bytes > bcrypt's 72
    h = create_user.hash_password("a-long-enough-pass")
    assert bcrypt.checkpw(b"a-long-enough-pass", h.encode())


def test_email_and_id_rules():
    assert create_user.normalize_email("  Ravid@Example.COM ") == "ravid@example.com"
    with pytest.raises(create_user.UserInputError):
        create_user.normalize_email("not-an-email")
    assert create_user.check_user_id("ravid") == "ravid"
    with pytest.raises(create_user.UserInputError):
        create_user.check_user_id("Bad Id")


# ─── Kubernetes readiness (V54) ──────────────────────────────────────


def test_jobs_cover_every_scheduler_job_once():
    from app.jobs import JOBS, JOBS_BY_NAME

    names = [j.name for j in JOBS]
    ids = [j.scheduler_id for j in JOBS]
    assert len(set(names)) == len(names) == len(JOBS_BY_NAME)
    assert len(set(ids)) == len(ids)
    # The six jobs the web process has always run, under their old ids.
    assert set(ids) == {
        "due_deliveries",
        "threshold_alerts",
        "finance_reminders",
        "fund_returns",
        "child_fund_compare",
        "fund_fees",
    }
    for job in JOBS:
        fn = job.load()
        assert callable(fn)
        import inspect

        assert inspect.iscoroutinefunction(fn), job.name


def test_jobs_cli_list_needs_no_database(capsys):
    from app.jobs import main

    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "deliveries" in out and "fund-fees" in out


def test_jobs_cli_rejects_unknown_command():
    from app.jobs import main

    with pytest.raises(SystemExit) as exc:
        main(["no-such-job"])
    assert exc.value.code == 2


def _fake_persistence(monkeypatch, calls):
    import app.jobs as jobs

    async def fake_open():
        calls.append("open")

    async def fake_close():
        calls.append("close")

    monkeypatch.setattr(jobs, "_open_persistence", fake_open)
    monkeypatch.setattr(jobs, "_close_persistence", fake_close)


def test_jobs_run_one_job_and_close(monkeypatch):
    import asyncio
    import app.jobs as jobs

    calls: list[str] = []
    _fake_persistence(monkeypatch, calls)

    async def fake_job():
        calls.append("job")
        return {"sent": 0}

    monkeypatch.setitem(
        jobs.JOBS_BY_NAME,
        "deliveries",
        jobs.ScheduledJob("deliveries", "due_deliveries", lambda: fake_job, None, jobs.timedelta(0), ""),
    )
    assert asyncio.run(jobs.run("deliveries")) == 0
    assert calls == ["open", "job", "close"]


def test_jobs_failure_exits_non_zero_and_still_closes(monkeypatch):
    import asyncio
    import app.jobs as jobs

    calls: list[str] = []
    _fake_persistence(monkeypatch, calls)

    async def boom():
        raise RuntimeError("provider down")

    async def ok():
        calls.append("ok")

    fake = {
        name: jobs.ScheduledJob(name, name, (lambda f=f: f), None, jobs.timedelta(0), "")
        for name, f in (("a", boom), ("b", ok))
    }
    monkeypatch.setattr(jobs, "JOBS", tuple(fake.values()))
    monkeypatch.setattr(jobs, "JOBS_BY_NAME", fake)
    # "all" keeps going after a failure, then reports it in the exit code.
    assert asyncio.run(jobs.run("all")) == 1
    assert calls == ["open", "ok", "close"]


def test_settings_k8s_flags_default_on(monkeypatch):
    s = Settings(_env_file=None, **BASE)
    assert s.scheduler_enabled is True
    assert s.migrate_on_startup is True
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("MIGRATE_ON_STARTUP", "false")
    s = Settings(_env_file=None, **BASE)
    assert s.scheduler_enabled is False
    assert s.migrate_on_startup is False


def test_ready_endpoint_reports_database(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main

    class OkConn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *_a, **_k):
            return None

    class OkEngine:
        def connect(self):
            return OkConn()

    class DownEngine:
        def connect(self):
            raise OSError("connection refused")

    app = main.create_app()  # no lifespan: TestClient without `with`
    client = TestClient(app)
    assert client.get("/api/health").json() == {"status": "ok"}

    monkeypatch.setattr(main, "engine", OkEngine())
    r = client.get("/api/ready")
    assert r.status_code == 200 and r.json() == {"status": "ok"}

    monkeypatch.setattr(main, "engine", DownEngine())
    r = client.get("/api/ready")
    assert r.status_code == 503
