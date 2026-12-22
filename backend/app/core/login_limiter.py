"""
Failed-login limiter for POST /api/auth/verify (V54).

Before the app is on the internet, password guessing must get slow. This keeps
a sliding window of FAILED attempts per key and refuses (429) once a key has too
many, before bcrypt even runs:

    email  5 failures / 15 min   -> one account can't be brute-forced
    ip    20 failures / 15 min   -> one client can't spray many accounts

A success clears that email's failures. State is in memory on purpose: the
backend runs as exactly one process (replicas: 1; the scheduler lives in it,
see the Dockerfile), so there's no shared store to keep in sync, and a restart only
forgives at most 15 minutes of failures.

The client IP comes from the X-Client-IP header that the frontend's NextAuth
authorize() forwards. Keep /api/auth/verify off the public Ingress (see
docs/DEPLOY-K8S.md); while it is reachable from outside, anyone can set that
header, so the per-IP limit can be dodged. The per-email limit still holds.
"""

import threading
import time
from collections import deque
from collections.abc import Callable

WINDOW_SECONDS = 15 * 60
MAX_FAILURES_PER_EMAIL = 5
MAX_FAILURES_PER_IP = 20


class LoginLimiter:
    def __init__(
        self,
        window_seconds: float = WINDOW_SECONDS,
        max_per_email: int = MAX_FAILURES_PER_EMAIL,
        max_per_ip: int = MAX_FAILURES_PER_IP,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window = window_seconds
        self.limits = {"email": max_per_email, "ip": max_per_ip}
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}
        # The verify handler is sync, so FastAPI runs it in a thread pool.
        self._lock = threading.Lock()

    @staticmethod
    def _keys(email: str, ip: str | None) -> list[tuple[str, str]]:
        keys = [("email", "email:" + email.strip().lower())]
        if ip:
            keys.append(("ip", "ip:" + ip.strip()))
        return keys

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._failures.setdefault(key, deque())
        while q and now - q[0] >= self.window:
            q.popleft()
        if not q:
            self._failures.pop(key, None)
            q = deque()
        return q

    def retry_after(self, email: str, ip: str | None) -> int:
        """Seconds until the caller may try again; 0 means allowed now."""
        now = self._clock()
        wait = 0.0
        with self._lock:
            for kind, key in self._keys(email, ip):
                q = self._prune(key, now)
                if len(q) >= self.limits[kind]:
                    wait = max(wait, self.window - (now - q[0]))
        return int(wait) + 1 if wait > 0 else 0

    def record_failure(self, email: str, ip: str | None) -> None:
        now = self._clock()
        with self._lock:
            for _, key in self._keys(email, ip):
                self._prune(key, now)
                self._failures.setdefault(key, deque()).append(now)

    def record_success(self, email: str) -> None:
        with self._lock:
            self._failures.pop("email:" + email.strip().lower(), None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


login_limiter = LoginLimiter()
