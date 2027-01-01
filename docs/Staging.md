# Staging runbook (Neon + sandbox AI)

Profile prepared on branch `feat/staging-neon`. Local `.env` already carries
the sandbox values below (secrets live only in that gitignored file).
Hosted cutover is blocked on two operator actions — do those first.

## Blockers (operator action required)

1. **Router DNS blocks Neon compute hosts.** `.env` now carries the
   `staging` branch DSNs — branch `br-floral-sun-brie2k88` (compute
   `ep-broad-mud-bri2ovzh`) on project `Muse` (`shy-bread-41922336`),
   created via the authenticated Neon CLI; pooled → `DATABASE_URL`,
   direct → `MIGRATION_DATABASE_URL`. Both staging hosts **and** the
   production branch's endpoint return NXDOMAIN from this machine's
   resolver (router `192.168.29.1`), while `neon.tech` apex/console
   resolve and the hosts file has no Neon entries: the network's DNS
   filters `ep-*.aws.neon.tech` compute hosts. The DSNs themselves are
   correct (the original production DSN was too). Fix on this machine:
   set a public resolver on the network adapter (Windows Settings →
   Network → adapter → DNS → Manual, e.g. `1.1.1.1` or `8.8.8.8`), run
   `ipconfig /flushdns`, and confirm
   `Resolve-DnsName ep-broad-mud-bri2ovzh.c-6.ap-southeast-1.aws.neon.tech`
   returns a record — or use a phone hotspot/VPN. Do not work around
   this in code.
2. **OpenAI account has no credits.** A real embeddings call returned
   `429 insufficient_quota` / `credit_balance_exhausted` ("You have no
   credits remaining"). The key itself is valid (models-list HTTP 200,
   `gpt-4o-mini` and `text-embedding-3-small` present). Add credits in
   OpenAI billing, then re-run the smoke below in sandbox mode.

Until (1) is fixed, plain `docker compose up` will point the API at the
unresolvable Neon host and `/health/ready` will fail. The rehearsal stack
used the local Compose Postgres instead (see evidence below).

## Environment keys (staging profile)

| Key | Staging value | Notes |
|---|---|---|
| `APP_ENV` | `local` locally; `staging` when hosted | `staging` requires https `APP_ORIGIN`, `SESSION_SECRET` ≥32 chars, and `CONNECTED_WORKSPACE_ID` |
| `APP_ORIGIN` | `http://localhost:3000` local | Hosted: `https://<staging-domain>` |
| `SESSION_SECRET` | set (local file) | ≥32 chars, distinct per deploy; never the dev secret |
| `DATABASE_URL` | Neon **pooled** DSN (`-pooler` host) | Runtime role. Bare `postgresql://` is normalized to psycopg3; pooled hosts auto-use NullPool + no prepared statements |
| `MIGRATION_DATABASE_URL` | Neon **direct** DSN (no `-pooler`) | Owner role for Alembic DDL only. Blank = local Compose owner |
| `POSTGRES_*` / `DB_RUNTIME_*` | local Compose only | Ignored when the DSNs above are set |
| `REDIS_URL` | `redis://redis:6379/0` local | Hosted: managed `rediss://` URL |
| `INTEGRATION_MODE` | `sandbox` | `fixture` for demos/rehearsal; never falls back after a provider error |
| `CONNECTED_WORKSPACE_ID` | staging workspace UUID | Printed by `create-user`; required for sandbox/live checks |
| `OPENAI_API_KEY` | set in local `.env` (from machine env) | Rotate if ever pasted anywhere; never commit |
| `OPENAI_MODEL` | `gpt-4o-mini` | Verified present on the account's models list |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | Verified present |
| `EMBEDDING_DIMENSIONS` | `1536` | **Set before first migration** — migration `0004` sizes the pgvector column from it. Changing later needs an alter-column migration |
| `MODEL_PRICE_TABLE_PATH` | `model_prices.json` | Shipped at `services/api/model_prices.json`, copied into images at `/app/model_prices.json`. Verify rates against current provider pricing before trusting cost figures |
| `DAILY_MODEL_BUDGET_USD` | `2` | Hard daily cap; paid calls stop at budget |
| `AI_DRAFTS_ENABLED` | `true` | Paid path also needs mode ≠ fixture, model, key, budget > 0 |
| `RETRIEVAL_MODE` | `hybrid` | Default for new retrieval runs |
| `ZENDESK_SUBDOMAIN` / `ZENDESK_OAUTH_TOKEN` | *unset* | No credentials provided yet; status panel reports them missing. Sync stays read-only regardless |
| `ALLOW_EXTERNAL_WRITES` | `false` | Keep false; Muse never sends replies |

Hosted template: [`.env.staging.example`](../.env.staging.example).

## Cutover sequence (once the Neon DSN resolves)

```powershell
# 1. Put pooled + direct Neon DSNs in .env (DATABASE_URL / MIGRATION_DATABASE_URL),
#    confirm EMBEDDING_DIMENSIONS=1536, INTEGRATION_MODE=sandbox.
# 2. Migrate Neon (direct/owner DSN):
docker compose run --rm migrate
#    (host alternative, never on the pooled endpoint:
#     cd services/api && uv run alembic upgrade head)
# 3. Create the staging workspace + owner/operator (prints workspace_id):
docker compose exec -T api python -m app.cli create-user owner@staging.local '<strong-password>' staging-main owner
docker compose exec -T api python -m app.cli create-user operator@staging.local '<strong-password>' staging-main operator support
# 4. Set CONNECTED_WORKSPACE_ID=<printed id> in .env, then boot:
docker compose up -d --wait api worker scheduler web
# 5. Prove the paid path (metered: 1 embeddings batch + 1 generation):
$env:MUSE_SMOKE_EMAIL='owner@staging.local'; $env:MUSE_SMOKE_PASSWORD='<owner password>'
cd services/api && uv run python ../../scripts/staging-smoke.py
# 6. Browser journeys against the staging workspace:
$env:E2E_OWNER_EMAIL='owner@staging.local'; $env:E2E_OWNER_PASSWORD='<owner password>'
$env:E2E_OPERATOR_EMAIL='operator@staging.local'; $env:E2E_OPERATOR_PASSWORD='<operator password>'
cd ../apps/web && pnpm exec playwright test --config=playwright.config.ts
```

Notes:

- First owner creation is an operator CLI action (`create-user` works in
  every mode); HTTP signup stays disabled.
- On Neon the runtime role typically owns the tables, so RLS policies do
  not restrict the owner app role (no `FORCE ROW LEVEL SECURITY`). Tenant
  isolation is enforced by workspace checks in queries; keep that in mind
  before adding any raw-SQL path.
- Compose interpolation quirk: an empty shell `DATABASE_URL=` does **not**
  override a Neon value in `.env` (it falls through). For a local-Postgres
  rehearsal while `.env` holds Neon, pass the assembled local DSN
  explicitly in the shell (as done in this rehearsal).

## Evidence recorded for this profile

- **Fixture rehearsal (Docker + Postgres, migrations `0001→0008`): PASS.**
  `scripts/staging-smoke.py`: login → create/publish article → index
  `ready` (2 chunks) → import ticket → hybrid retrieval (2 evidence
  passages) → fixture draft (`awaiting_review`, labelled) → approve →
  copy. Playwright: 2 journeys pass with `owner@staging.local` /
  `operator@staging.local`.
- **Sandbox paid attempt: BLOCKED on credits.** Worker claimed the index
  job and reached `POST /v1/embeddings`, which returned
  `429 insufficient_quota` (`credit_balance_exhausted`). No fixture
  fallback occurred (by design); job backed off for retry.
- **Bugs found by rehearsal and fixed:** refresh-after-commit found no
  row under RLS (8 sites re-bind context now); standalone worker had no
  handlers (`__main__` vs `app.jobs.worker` dual module — synced, plus
  fail-fast exit); worker/scheduler could not see cross-workspace
  `job_outbox`/`connections` rows under RLS (migration `0008`,
  `app.system` flag set only by `app/jobs` code).
- **Gates:** `scripts/check-backend.ps1` ok (Ruff, format, mypy, 53
  tests, Alembic `0001↔0008` cycle); `scripts/check-web.ps1` ok
  (ESLint, tsc, unit, build).

## Hosted staging checklist (still to do with a domain)

- [ ] Fix Neon DSN (blocker 1) and run migrations `0001→0008` on Neon.
- [ ] Add OpenAI credits (blocker 2); re-run sandbox smoke + benchmark.
- [ ] Provision Zendesk read-only token; set subdomain/token; owner sync.
- [ ] Put the app behind HTTPS; set `APP_ENV=staging`,
      `APP_ORIGIN=https://<domain>`, hosted `REDIS_URL`, per-service secrets.
- [ ] Decide retention/export/deletion (pre-production blocker, see
      [Release.md](Release.md)) before any real customer data.
