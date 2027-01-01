# Muse | Deployment and recovery

These are target commands for the implementation in [Plan.md](Plan.md). This package contains specifications and configuration templates only. Phase 0 must implement and test the commands before anyone uses them for delivery.

## Local setup

Install Git, Docker with Compose, uv, pnpm and a Node runtime compatible with the selected Next.js release. Use Python for the API and workers. Pin versions in the repository. Run from the project root. The copy command is for a new checkout. Keep any existing private settings.

```bash
test -f .env || cp .env.example .env
```

Set `SESSION_SECRET`, `POSTGRES_PASSWORD` and `DB_RUNTIME_PASSWORD` to three distinct random secrets in the private file. Generate each separately with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Exclude `.env` and local artifacts from Git and container contexts. Never echo effective configuration into CI logs.

Compose must create a non-owner app role with limited grants during database bootstrap. Assemble local DB connections from the split variables, URL-encoding values. Use owner credentials only for migrations and provisioning. Inject secrets by service allowlist. The web container proxies `/api` to `api:8000`. Publish only loopback web port 3000 and API port 8000 locally.

```bash
docker compose config --quiet
docker compose build
docker compose up -d --wait db redis
docker compose run --rm migrate
docker compose up -d --wait api worker scheduler web
docker compose exec api python -m app.cli seed-demo
curl -fsS http://localhost:8000/health/ready
docker compose ps
```

Run the seeder only in local fixture mode. It must be repeatable and issue an expiring login link on the local console. Open http://localhost:3000 and follow the demo in Product.md. Run `docker compose down` to stop while preserving named volumes. Never remove volumes as routine troubleshooting.

## CI and release checks

Phase 0 must supply root scripts under `scripts/`. Each must exit nonzero on failure. CI uses isolated test databases and fixture adapters.

```bash
./scripts/check-backend
./scripts/check-web
./scripts/test-e2e
```

The backend check runs uv with a frozen lock, Ruff, type checking, pytest and migration tests. The web check runs a frozen pnpm install, lint, TypeScript checks, unit tests and a production build. The browser check boots the stack and uses Playwright against seeded data. Also scan the diff for secrets and review dependency changes.

## Product-specific release rehearsal

Use a PostgreSQL image with pgvector available. Apply the extension migration using a provisioning role before enabling vector retrieval. Verify the configured dimensions with a non-sensitive test vector. Load all 30 fixture cases offline. Verify one covered question, one blocked action, a stale draft and an access denial. Keep the model budget at zero until approved. Monitor queue age, escalation rate, rejected citations, cost and provider failures. To roll back, disable new generations, retain the manual inbox and restore the previous compatible prompt and index pointers. Invalidate affected drafts and require review again.

## Hosted deployment

1. Use a client-owned Linux host or container service, private PostgreSQL and Redis, a TLS reverse proxy and a secret store. Separate staging from production. Review expected hosting, API, storage and transfer charges. Obtain approval before any paid provisioning. AWS use requires a separate warning naming resources, credit risk and explicit confirmation.
2. Build immutable web and Python images from the reviewed commit. Record digests. Set `APP_ENV` to `staging` or `production`, use a public HTTPS `APP_ORIGIN`, provide private TLS connection URLs and distinct session secrets. Supply `MIGRATION_DATABASE_URL` only to the migration job and `DATABASE_URL` to application services. Keep fixture data off production. Reject a production start in fixture mode.
3. Back up database and persistent artifacts, verify a restore on an isolated target and note the current image and schema revisions. Run the migration once, deploy API and web, then workers and one scheduler. Keep vendor writes off until the relevant smoke tests and approval pass.
4. Route HTTPS through the proxy. `/health/live` tests process liveness. `/health/ready` tests database, compatible schema and queue dependencies without leaking secrets. Check login, access denial, one domain transaction and job completion. Enable approved connections one at a time.
5. Monitor request failures, oldest queued job, retry exhaustion, worker heartbeat and vendor spend. Alert the named operator on an isolation failure, lost work or repeated connection errors. Define backup intervals, retention and maximum tolerated downtime with the owner. Test restore before launch.

## Rollback and handover

Disable affected actions, pause dispatch, retain the outbox and record affected IDs. Revert to the last compatible image. If the schema is incompatible, keep writes paused and use a reviewed forward repair or restore into a separate database. Reconcile intervening changes and provider receipts before resuming. Never blindly replay uncertain writes. Confirm recovery with the same smoke case and a second-workspace denial.

Give the owner repository access, image digests, environment inventory without secrets, dashboard links, backup procedure, known limitations and a support end date. Remove temporary accounts and rotate shared credentials. See [Compose configuration](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/) and [secret handling](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html).
