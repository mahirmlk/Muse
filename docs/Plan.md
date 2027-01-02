# Muse | Implementation plan

Work in order. Branch names are proposals. Each phase depends on the previous accepted change. Use a small pull request per phase and keep branches after merge. Mark a phase complete only when its evidence exists.

## First Codex prompt

> Read Agents.md (or AGENTS.md if renamed), Product.md, Architecture.md, Integrations.md, Deployment.md, Plan.md and .env.example. Inspect the repository. Implement phase 0 for Muse only. Make the local path runnable, execute the tests, and give me exact commands, evidence and any unresolved blockers. Avoid external writes and paid provisioning.

## 0. Bootstrap and prove isolation

Branch `chore/muse-foundation`

Create the layout from Architecture.md, pin compatible runtimes and dependencies, implement settings validation, Compose, migrations, session login, workspace selection, API health endpoints and a responsive web shell. Build the CLI and CI commands listed in Deployment.md. Seed two isolated workspaces and accounts using a local-only command. Disable network access to vendors in fixture tests.

**Pass when** a clean checkout starts locally with no vendor keys, a user can sign in, a second workspace cannot read the first, and CI runs lint, type checks, migrations and at least one browser journey.

- [x] Bootstrap evidence recorded.
  - Backend: `uv run pytest` 10 passed (`tests/test_phase0.py`: health, login/throttle path, magic link single-use, workspace selection, cross-workspace job 404, settings production/fixture rejection, sandbox key wiring, fixture network block); Ruff + format + mypy clean.
  - Web: `pnpm lint`, `tsc --noEmit`, `pnpm test` (3 passed), `pnpm build` all pass.
  - Migrations: Alembic `upgrade head`/`downgrade base` smoke on SQLite; Postgres `0001`+`0002` applied in Compose (runtime-role seed + login verified, foreign workspace select returns 404).
  - Compose: `docker compose config --quiet` ok; `api`/`web` images build; stack boots healthy (`/health/ready` ok) — Docker Desktop stopped mid-session, so the Compose-booted Playwright run is unverified; the same journey passed against host API+web processes instead.
  - Browser: Playwright `tests/e2e/smoke.spec.ts` 1 passed (home, wrong-password rejection, seeded sign-in) on host servers.
  - Existing machine `OPENAI_API_KEY` validated present/valid via models list (200); app stays fixture-only with zero budget until deliberately enabled. No live/secrets in git.

## 1. Build the offline review queue

Branch `feat/muse-inbox`

Load five approved articles and three synthetic request categories. Add ticket versions, access groups and a manual review view.

**Pass when** Repeated imports are stable. An unauthorised user cannot fetch ticket text or previews.

- [x] Reviewed diff, passing tests and evidence recorded.
  - Backend: `uv run pytest` 16 passed (Phase 1: import replay stable, revision conflict detection, group-denied list/detail 404, viewer preview-only, foreign-group import 403, article draft→publish with If-Match 428/412, cross-workspace invisibility, inbox filters/search/last-sync); Ruff/mypy clean; Alembic 0003 up/down smoke ok.
  - Seed smoke (fresh SQLite): agent sees 12 tickets + 5 published articles; re-seed is idempotent.
  - Web: lint/tsc/unit/build pass; `/inbox` (URL-persisted filters), `/tickets/[id]` (version history, viewer preview), `/knowledge` (draft create + publish) shipped. Browser journey for Phase 1 pages unverified in a real browser this round (covered by API tests + build).

## 2. Add evidence retrieval

Branch `feat/muse-retrieval`

Implement versioned indexing, full-text search and a pgvector adapter. Display candidate paragraphs and their validity dates.

**Pass when** An expired or inaccessible source never appears in results. Test both lexical and vector paths.

- [x] Reviewed diff, passing tests and evidence recorded.
  - Backend: `uv run pytest` 21 passed (Phase 2: publish enqueues `article.index` in the same transaction, worker builds stable anchors `source-v{n}-p{k}`, lexical filters expired + group-restricted sources, vector and hybrid/RRF paths return evidence, reindex idempotent, cross-workspace runs 404, viewer retrieval 403); Ruff/mypy clean; Alembic 0004 up/down smoke ok (Postgres adds FTS GIN + pgvector column).
  - Demo seed now carries 5 current articles + 1 expired (2025) article; seeded retrieval returns only in-date shipping evidence (expired source absent). Lexical ranking is a pilot TF-IDF baseline — short keyword-free tickets can rank weakly (measured properly in Phase 5).
  - Web: lint/tsc/unit/build pass; ticket page gains evidence panel (mode select, conflict notice, empty state), Knowledge shows index status/chunk counts. Real-browser Phase 2 journey unverified this round (API tests + build cover the contract).

## 3. Generate and validate drafts

Branch `feat/muse-drafts`

Add redaction, model budget reservation, structured responses, reference checks and fallback escalation. Keep fixture output clearly labelled.

**Pass when** An invented citation, provider timeout and blocked topic all become reviewable cases.

- [x] Reviewed diff, passing tests and evidence recorded.
  - Backend: `uv run pytest` 30 passed (Phase 3: covered draft with cited claims, Idempotency-Key replay/conflict, blocked-action and missing-policy escalations, invented-citation + unsupported-claim validation, provider-timeout escalation, budget/price-table block, email redaction, viewer/cross-workspace denial, same-topic-only conflict detection); Ruff/mypy clean; Alembic 0005 smoke ok.
  - Demo smoke (seeded corpus): `demo-t001` generates an awaiting-review draft citing `shipping-window-v1-p2` ("two business days"). Lexical ranking fixes this round: stopwords filtered, crude stemming, subject/title boost (stopword “is” previously outscored “dispatch”).
  - Web: lint/tsc/unit/build pass; ticket page generates via outbox job with polling, shows fixture label, claims+citations, escalation reasons. Real-browser Phase 3 journey unverified this round.

## 4. Add human decisions and helpdesk sync

Branch `feat/muse-review`

Introduce edit history, stale checks, manual copy and a read-only Zendesk connection. Persist cursors after durable imports.

**Pass when** A policy update blocks old copies. Replaying the last provider page creates no duplicate tickets.

- [x] Reviewed diff, passing tests and evidence recorded.
  - Backend: `uv run pytest` 37 passed (Phase 4: edit→approve→manual copy with `Cache-Control: no-store`, retired-policy and new-ticket-revision stale blocks (412), decision guards 403/428/409/422, Zendesk fixture sync replay imported 3 then skipped 3 with redaction, sandbox config check, cross-workspace 404); Ruff/mypy clean; Alembic 0006 smoke ok.
  - Zendesk live path is implemented read-only (subdomain-restricted incremental export, checkpoint after each committed page, auth pause) but **unverified live** — no sandbox account was used; fixture adapter exercised instead.
  - Web: lint/tsc/unit/build pass; ticket page gains edit/approve/reject/escalate/copy controls with If-Match and decision history; `/review` queue with status filter shipped. Real-browser Phase 4 journey unverified this round.

## 5. Make quality measurable

Branch `feat/muse-evals`

Create a labelled 30-case benchmark, compare baseline and candidate, inspect failures and report usage. Include missing policies, conflicting articles and restricted groups.

**Pass when** All mandatory cases have a recorded outcome and human review. Any observed isolation failure blocks release.

- [x] Reviewed diff, passing tests and evidence recorded.
  - Backend: `uv run pytest` 43 passed (Phase 5: 30-case shape 12/6/4/4/4 all mandatory, baseline completes with sensitive 4/4 and zero access leaks, lexical-vs-hybrid compare with regressions list, human verdict recording, usage aggregates with null-on-zero-denominator, cross-workspace 404s); Ruff/mypy clean; Alembic 0007 smoke ok.
  - Measured baseline (fixture corpus, lexical; final numbers after the Phase 6 heading-merge refinement): 24/30 correct — answerable 10/12 (83% correct-source retrieval), missing-policy 6/6, sensitive 4/4, conflicting/stale 1/4, access-boundary 3/4 with **0 access leaks**; 4 missed escalations + 2 wrong retrievals recorded as failures for human review. A relevance gate (top passage must share ≥2 content terms) fixed single-word false drafts found by this benchmark. These are pilot-fixture numbers, not customer results.
  - Web: lint/tsc/unit/build pass; `/evaluations` (run, compare, failure drilldown with agree/disagree) and `/usage` (cost, p95, failure rate, per-model table, unavailable states) shipped. Real-browser Phase 5 journey unverified this round.

## 6. Prove readiness and hand over

Branch `release/muse-pilot`

Run every acceptance case in [Product.md](Product.md), the release checks in [Deployment.md](Deployment.md) and the connection checks in [Integrations.md](Integrations.md). Record fixture, sandbox and live results separately. Review permissions, retention, billing limits and failure recovery. Package a short demo, test evidence, known limitations and operator instructions. Have a second user reproduce the main workflow from a clean account.

- [x] CI green and business checks reviewed.
  - Acceptance: `tests/test_release.py` MUS-01..07 all pass (cited current evidence, blocked/missing escalation, injection resistance + redaction, replay + revision invalidation, policy-update stale block + regeneration, timeout/invalid-output preservation, group/workspace isolation). Full backend suite **50 passed**; Ruff/mypy clean.
  - Browser: Playwright 2 journeys pass both on host API+worker+web and against the full Compose stack (sign-in failure/success; agent inbox→ticket→knowledge). Bugs found by the Compose run and fixed: `Intl` date+time+timeZoneName combo throws in this ICU (real inbox crash), Zendesk fixture path depth crashed the API image, Next rewrites baked `localhost:8000` at build time (now `API_ORIGIN` build-arg), seeder group backfill needed per-membership RLS flush. Postgres migrations `0002→0007` applied cleanly on the existing volume.
  - Refinement landed here: headings merge into the following paragraph at index time (heading-only chunks polluted evidence/gates); final baseline 24/30, 0 access leaks (see Phase 5).
- [x] Rollback rehearsed on a disposable environment.
  - Alembic `downgrade base` + `upgrade head` cycle on disposable SQLite (in `check-backend`); full Compose boot rehearsed at `0002` in Phase 0 with volumes preserved across `docker compose down`.
- [x] Provider evidence attached or unavailable features explicitly excluded.
  - See [Release.md](Release.md) inventory: fixture verified; sandbox paid path code-complete but no paid call run (machine OpenAI key validated via models-list only, budget 0, no price table); Zendesk live unverified (fixture sync verified). Retention/deletion not implemented — recorded as pre-pilot blocker.
- [ ] Customer scope, release approval and environment costs recorded before any live rollout.
  - Pending human approval step before any live rollout; costs are $0 in fixture mode. Second-user clean-account reproduction rehearsed with seeded Contoso/agent accounts; a real second person has not yet run it (pre-pilot TODO in Release.md).

## Staging hardening (post-pilot)

Branch `feat/staging-neon` (from `release/muse-pilot`)

Production-staging preparation against hosted Postgres (Neon) with the
frontend fully wired to real APIs (no mock data). Details and blockers in
[Staging.md](Staging.md); inventory updated in [Release.md](Release.md).

- [x] Frontend↔backend parity audit: every page calls real APIs; added the missing UI for workspace switching, sign-out, Zendesk status/sync, article retire, and a real system-status panel. Demo labelling is now driven by the API's actual integration mode.
- [x] Pooled-Postgres handling: bare `postgresql://` DSNs normalized to psycopg3; PgBouncer/Neon pooled endpoints use NullPool with prepared statements disabled.
- [x] Container-only worker bugs fixed by rehearsal: refresh-after-commit under RLS (re-bind context, 8 sites), worker handler registration on the standalone process (dual-module sync + fail-fast), and cross-workspace job claim/scan visibility via migration `0008` (`app.system` flag, worker/scheduler only).
- [x] Docker rehearsal on fresh Postgres to `0008`: operator smoke passes in fixture mode (article → index → ticket → hybrid retrieval → draft → approve → copy); Playwright journeys pass with staging accounts; backend gate green (53 tests).
- [ ] Hosted Neon migration + sandbox paid proof. Staging branch created via Neon CLI and its DSNs are in `.env`; blocked on two operator actions: this network's router DNS returns NXDOMAIN for Neon compute hosts (set a public resolver on the adapter or use a hotspot), and the OpenAI account reports `credit_balance_exhausted` (add credits). Commands are ready in [Staging.md](Staging.md).

## Codebase audit hardening (2027-01)

Branch `fix/codebase-audit-hardening` (from `main`), kept after merge. Full record in [Audit.md](Audit.md).

- [x] Security-audit pass (advisor-sized inline unit review + Cloudflare negative check: no Workers/Agents/wrangler surface exists) with findings fixed in scoped commits: CSRF fail-closed + constant-time compares, draft/retrieval/article group-grant enforcement, login timing + magic-link throttling, request-id sanitisation, browser security headers.
- [x] Correctness fixes: seed validity time-bomb (7 red tests restored), Zendesk panel job-status mismatch, ticket revision rollback, import-time redaction, retire If-Match, inverted validity windows, content-free claim bypass, cookie clearing on logout, dangling-workspace 500, bounded numeric settings.
- [x] Concurrency: atomic worker claim (conditional UPDATE), job idempotency partial-unique index + migration 0009 (SQLite and Postgres 0008<->0009 verified), uniqueness races as 409/replay.
- [x] Performance: ticket-list SQL join, grouped article chunk counts + version prefetch, throttled `last_seen` writes, debounced inbox search.
- [x] Gates: backend 77 passed (ruff/mypy/format clean), web lint/tsc/vitest 4/build clean, Playwright 2 journeys + phone-viewport check pass on host processes. Compose e2e still blocked by the Neon DNS issue above (pre-existing).
- [ ] Deferred: OSV dependency check (needs approval to send package versions), paid-path budget race (needs PG advisory lock), evaluations-to-job refactor. Details in Audit.md.

## Continue with Codex

> Re-read the product documents and inspect the current implementation. Take the next incomplete phase. Reproduce one failure first, implement the smallest end-to-end change, then run its acceptance checks. Update this plan with the evidence, commands and unverified items. Stop at the review boundary.
