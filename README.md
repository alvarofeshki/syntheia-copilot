# Syntheia Copilot

FastAPI + Celery implementation of an AI copilot with RAG, citations, guardrails, safe actions, and full observability.

## Features
- HTTP API routes: `GET /health`, `GET /metrics`, `POST /ask`, `GET /runs/{id}`, `POST /actions/{id}`, `GET /dlq`, `GET /dlq/{id}`, `POST /dlq/{id}/replay`, `POST /webhooks/copilot` (HMAC), and `POST /slack/events` (signature verified + Slack reply).
- RAG stack: Postgres + pgvector for cosine search with TF-IDF fallback and extractive responses when `OPENAI_API_KEY` is missing. Prompts enforce `[#{n} -> file::chunk]` citations.
- Guardrails: API-key RBAC, webhook/Slack signatures, PII masking (middleware + logging filters), confidence gating (`No tengo contexto suficiente...`), action whitelist, ENV-driven refund limit, idempotent actions, and full audit logging.
- Workers: Celery + Redis queues (`default`, `dead`) with exponential retries, Redis SETNX idempotency, DLQ persisted in Redis with list/inspect/replay endpoints, and Prometheus task metrics.
- Observability: OTEL middleware, Prometheus metrics (HTTP, Celery, DLQ gauge), Loki logs, Grafana dashboards (including DLQ size panel), and sample monitoring configs under `monitoring/`.

## Quickstart
1. Copy `.env.example` → `.env` and fill in `OPENAI_API_KEY`, `SLACK_*`, database, and action secrets.
2. Build and start the stack:
   ```bash
   docker compose up -d --build
   ```
3. Run migrations and seed the knowledge base (supports `.md` + `.pdf`, deduped by hash):
   ```powershell
   python scripts/migrate.py
   python scripts/seed_docs.py --data-dir data
   # to force a clean rebuild:
   python scripts/seed_docs.py --data-dir data --rebuild
   ```
   Example structure:
   ```
   data/
     refunds.md
     playbooks/onboarding.md
     policies/security.pdf
   ```
4. Smoke test:
   ```powershell
   curl http://localhost:8000/health
   curl -H "X-API-Key: dev-key" -H "Content-Type: application/json" `
     -d '{"user_id":"u1","channel":"cli","question":"How do refunds work?"}' `
     http://localhost:8000/ask
   ```
5. Optional local dev:
   ```powershell
   uvicorn apps.api.main:app --reload
   celery -A apps.worker.celery_app.celery_app worker -Q default --loglevel=info
   ```

## Make Targets
- `make up` / `make down` / `make logs`
- `make migrate` / `make seed`
- `make test`
- `make fmt`

## Next Steps
1. Connect a real Slack workspace by setting `SLACK_BOT_TOKEN`/`SLACK_SIGNING_SECRET`, install the slash app, and verify `/slack/events` receives `app_mention` events.
2. Add your proprietary docs (`.md`/`.pdf`) into `data/` and re-run `make seed` (or `python scripts/seed_docs.py --data-dir data --rebuild`).
3. Build Grafana dashboards on top of the included Prometheus metrics (DLQ size, HTTP latencies, worker retries) and wire alerts.
4. Extend `packages/shared` & `apps/api/actions.py` with additional safe actions once approvals and refund policies are defined.

## Acceptance Checklist
- `curl :8000/health` → `{ "ok": true }` once containers are up.
- `POST :8000/ask` (no `OPENAI_API_KEY`) returns an answer with ≥1 citation (TF-IDF fallback).
- `GET :8000/runs/{id}` lists steps, citations, and proposed actions.
- `POST :8000/actions/{id}` without `X-API-Key` → 401; with `dev-key` → queued/duplicate.
- `/metrics` returns Prometheus text; `/slack/events` verifies signatures and posts replies; `/dlq` surfaces messages and replay removes them.

## Scripts
- `scripts/migrate.py` – executes SQL files in `migrations/` (includes pgvector + checksum fields).
- `scripts/seed_docs.py` – loads `.md`/`.pdf`, chunks (800/80), dedupes by checksum, optional `--rebuild`, and stores embeddings (OpenAI optional).

## Monitoring Assets
Grafana datasources/dashboards live under `monitoring/grafana/`, Prometheus config under `monitoring/prometheus/`, Loki + OTEL collector configs under `monitoring/loki` and `monitoring/otel`.
