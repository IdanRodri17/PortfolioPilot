# Two targets from one file:
#   dev  (docker compose): uvicorn --reload, source bind-mounted for hot reload.
#   prod (default, for the server): no reload, non-root user, one process.
# Build prod with: docker build -t portfoliopilot-backend ./backend
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --timeout 120 --retries 10 -r requirements.txt

COPY app ./app

EXPOSE 8000


FROM base AS dev
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]


FROM base AS prod
RUN useradd --create-home --uid 10001 app && chown -R app:app /app
USER app
# Keep ONE worker: the delivery/reminder scheduler runs inside the process
# (main.py lifespan), so a second worker would send every message twice.
# --proxy-headers so a reverse proxy (Caddy / Traefik) passes the real client.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
