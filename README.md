# Muse — evidence-based support drafting

Help a support agent draft an answer from approved company policies, inspect
the evidence, and escalate when the answer needs human judgement. **Muse
never sends customer replies.** A person edits or approves a draft and copies
it manually after a fresh access check.

Specifications live in [docs/Product.md](docs/Product.md),
[docs/Plan.md](docs/Plan.md), [ARCHITECTURE.md](ARCHITECTURE.md),
[docs/Integrations.md](docs/Integrations.md), and
[docs/Deployment.md](docs/Deployment.md). This README is the operator
quickstart; the plan records per-phase evidence.

## Branch map (one branch per phase, stacked in order)

| Branch | Phase | Outcome |
|---|---|---|
| `main` | — | Product specification |
| `chore/muse-foundation` | 0 | Scaffold, auth, workspaces, Compose, migrations, web shell |
| `feat/muse-inbox` | 1 | Articles + ticket import/versioning + inbox |
| `feat/muse-retrieval` | 2 | Indexing, lexical + pgvector retrieval, evidence runs |
| `feat/muse-drafts` | 3 | Redaction, budget, structured drafts, validation/escalation |
| `feat/muse-review` | 4 | Decisions, stale checks, manual copy, Zendesk read-only sync |
| `feat/muse-evals` | 5 | 30-case benchmark, comparison runs, usage |
| `release/muse-pilot` | 6 | Acceptance rehearsal and handover package |

Each phase starts from the previous branch. Keep branches after merge.

## Quickstart (Docker Compose)

Prereqs: Docker with Compose, `uv`, `pnpm`, Node 24, Python 3.13.

```bash
cp .env.example .env
# Set three DISTINCT secrets in .env (generate each separately):
python -c "import secrets; print(secrets.token_urlsafe(32))"   # SESSION_SECRET
python -c "import secrets; print(secrets.token_urlsafe(24))"   # POSTGRES_PASSWORD
python -c "import secrets; print(secrets.token_urlsafe(24))"   # DB_RUNTIME_PASSWORD

docker compose config --quiet
docker compose build
docker compose up -d --wait db redis
docker compose run --rm migrate
docker compose up -d --wait api worker scheduler web
docker compose exec api python -m app.cli seed-demo
curl -fsS http://localhost:8000/health/ready
```

Open <http://localhost:3000> in your browser and sign in as
`owner@northwind.demo`. The seeder also prints a one-time, 15-minute sign-in
link (local console only). Demo password is printed by the seeder; it is for
local fixture accounts only. Stop with `docker compose down` (volumes stay).

Local-only URLs: web `http://localhost:3000`, API `http://localhost:8000`,
health `http://localhost:8000/health/live` and `/health/ready`. Postgres and
Redis are not published to the host in Compose.

## Quickstart (no Docker, local dev)

```bash
# API (SQLite file muse_dev.db, fixture mode, no vendor keys needed)
cd services/api
uv sync --extra dev
uv run python -m app.cli seed-demo
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# Web (new terminal; proxies /api/v1 to the API)
cd apps/web
pnpm install
pnpm dev
```

Notes:

- In `.env.example`, `DATABASE_URL`/`MIGRATION_DATABASE_URL` are empty. The
  shipped local `.env` used by this repo's dev setup points them at SQLite
  for host runs; Compose overrides both with Postgres DSNs per service
  (runtime role for app/worker/scheduler, owner only for `migrate`).
- Worker: `uv run python -m app.jobs.worker` (durable outbox with leases;
  see deviation note below). Scheduler: `uv run python -m app.jobs.scheduler`.

## Checks

```bash
./scripts/check-backend   # uv frozen lock, Ruff, format, mypy, pytest, migration smoke
./scripts/check-web       # pnpm frozen install, lint, tsc, unit tests, production build
./scripts/test-e2e        # boots Compose stack, seeds, runs Playwright journeys
```

Windows mirrors: `scripts/check-backend.ps1`, `scripts/check-web.ps1`.
The e2e gate needs Playwright browsers once:
`cd apps/web && pnpm exec playwright install chromium`.

## Environment (`.env`)

Copy `.env.example` to `.env` (gitignored, never commit). Values are read by
server processes unless marked web-only; **never** put provider credentials
in a `NEXT_PUBLIC_*` variable. Hosted deploys inject full TLS DSNs instead of
the split Postgres variables and must set `APP_ENV=staging|production` with an
HTTPS `APP_ORIGIN`; production refuses fixture mode.

### Always required locally

| Key | Value guidance |
|---|---|
| `SESSION_SECRET` | Random, ≥32 chars, distinct per environment |
| `POSTGRES_PASSWORD` | Random (URL-safe chars), distinct from session secret |
| `DB_RUNTIME_PASSWORD` | Random, distinct from both; used by non-owner `muse_app` role |
| `APP_ENV` | `local` (dev) / hosted: `staging` or `production` |
| `APP_ORIGIN` | `http://localhost:3000` locally; HTTPS origin when hosted |
| `DATABASE_URL`, `MIGRATION_DATABASE_URL` | Leave empty in hosted templates and inject real DSNs per service; local host dev may use `sqlite:///./muse_dev.db` (Compose overrides) |

Split Postgres keys (`POSTGRES_DB=muse`, `POSTGRES_USER=muse_owner`,
`DB_RUNTIME_USER=muse_app`, `DB_HOST=db`, `DB_PORT=5432`) assemble local
Compose DSNs with URL-encoding. Remaining core keys: `APP_SLUG=muse`,
`LOG_LEVEL=INFO`, `SESSION_TTL_MINUTES=480`, `REDIS_URL=redis://redis:6379/0`,
`INTEGRATION_MODE=fixture`, `CONNECTED_WORKSPACE_ID=` (required in
sandbox/live), `ALLOW_EXTERNAL_WRITES=false`, `HTTP_TIMEOUT_SECONDS=15`,
`MAX_JOB_ATTEMPTS=4`, `OTEL_EXPORTER_OTLP_ENDPOINT=` (optional telemetry).

### Retrieval / knowledge

`RETRIEVAL_MODE=lexical` (`lexical|hybrid|vector`), `RETRIEVAL_TOP_K=5`,
`KNOWLEDGE_MAX_MB=5`. Vector mode additionally needs the pgvector image
extension migration plus the embedding keys below.

### Zendesk (read-only; only for sandbox/live)

`ZENDESK_SUBDOMAIN=` (your helpdesk subdomain, host is restricted to it),
`ZENDESK_OAUTH_TOKEN=` (owner-approved server token with minimum read
scopes), `ZENDESK_SYNC_MINUTES=15`. Missing/empty in sandbox/live fails the
connection check. No write scopes are used.

### Paid AI (only when explicitly enabling)

`AI_DRAFTS_ENABLED=false`, `OPENAI_API_KEY=`, `OPENAI_MODEL=`,
`EMBEDDING_MODEL=`, `EMBEDDING_DIMENSIONS=` (empty until the embedding model
is pinned; must match the pgvector column), `MODEL_PRICE_TABLE_PATH=`,
`DAILY_MODEL_BUDGET_USD=0` (zero disables paid calls even with a key
present), `MAX_OUTPUT_TOKENS=600`, `PROMPT_VERSION=pilot-v1`.

A machine-level `OPENAI_API_KEY` environment variable is honoured when the
file value is empty (environment wins). Keep real keys out of git history;
prefer the deployment secret store over copying keys into `.env`.

## Implementation notes / deliberate deviations

- **Jobs:** Architecture names Celery + Redis. Phase 0 implements the same
  durable contract directly — one-transaction outbox, bounded leases,
  at-least-once claiming, attempt records, backoff — in
  `app/jobs/worker.py`, so the pilot runs identically with or without a
  broker. Redis still ships in Compose for short-lived references. A Celery
  publisher for the same job IDs can be added without domain changes.
- **Hosts:** web container runs `next start` (no standalone output) so the
  same build verifies on Windows and Linux Docker.
- **Isolation:** membership + composite workspace keys in every handler/job;
  Postgres row policies from migration `0001` on tenant tables. Tests prove
  workspace B records look missing from workspace A.
