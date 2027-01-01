# Muse pilot release notes (release/muse-pilot)

Handover package for the Phase 6 pilot build. Branch map and per-phase
evidence live in [Plan.md](Plan.md); operator setup lives in
[README.md](../README.md). No secrets appear in this document.

## What shipped

| Branch | Phase | Shipped |
|---|---|---|
| `chore/muse-foundation` | 0 | Monorepo scaffold, settings, session auth, workspaces, Compose, Alembic 0001–0002, web shell |
| `feat/muse-inbox` | 1 | Articles + versions, idempotent ticket import, inbox (Alembic 0003) |
| `feat/muse-retrieval` | 2 | Paragraph indexing (headings merge into next paragraph), lexical/vector/hybrid retrieval, evidence runs (0004) |
| `feat/muse-drafts` | 3 | Redaction, budget reservation, structured fixture/OpenAI adapters, citation validation, escalation (0005) |
| `feat/muse-review` | 4 | Decisions with If-Match, stale checks, manual copy, Zendesk read-only sync (0006) |
| `feat/muse-evals` | 5 | 30-case benchmark, baseline/candidate comparison, human review, usage reporting (0007) |
| `release/muse-pilot` | 6 | MUS-01..07 acceptance suite, browser journeys, this handover |

Muse still has **no customer-send path** in any environment. Copy is a
manual, revalidated operator action.

## Acceptance results (MUS-01..07)

Implemented as `services/api/tests/test_release.py` (7 tests, all passing):

- **MUS-01** Supported question drafts only from current, accessible passages.
- **MUS-02** Missing policy and blocked actions escalate with no customer action;
  expired sources never appear in evidence.
- **MUS-03** Ticket instructions cannot change permissions/tools; identifiers are
  redacted before generation and drafts cite only retrieved passages.
- **MUS-04** Import replay creates no duplicates; a newer ticket revision makes
  older drafts stale.
- **MUS-05** Publishing a newer policy blocks copying the old draft; regeneration
  produces a separate draft revision citing the new version.
- **MUS-06** Provider timeout and invalid model output become reviewable
  escalations; the ticket remains available to a person.
- **MUS-07** Other groups/workspaces cannot access restricted tickets, articles,
  drafts or retrieval runs (404 indistinguishable from missing).

Full suite: **50 backend tests passed**; Ruff, format check and mypy clean;
Alembic upgrade/downgrade smoke clean through `0007`.

## Measured quality (fixture corpus — not customer results)

Final lexical baseline, seeded demo corpus: **24/30 correct** — answerable
10/12 (83% correct-source retrieval), missing-policy 6/6, sensitive 4/4,
conflicting/stale 1/4, access-boundary 3/4, **0 access leaks**; 4 missed
escalations and 2 wrong retrievals recorded as inspectable failures.
Reproduce with: seed → sign in as agent → Evaluations → Run benchmark (lexical).
A hybrid candidate run + Compare view lists regressions/improvements by case.

## Environment inventory (recorded separately, never blended)

| Mode | Status |
|---|---|
| Fixture | **Verified.** All acceptance tests, benchmark, browser journeys (host servers), Compose image builds and a healthy Compose boot with seed + login + cross-workspace 404 (Phase 0). |
| Sandbox (paid) | **Configured, blocked on account credits.** Local `.env` now carries the sandbox profile (`gpt-4o-mini`, `text-embedding-3-small` at 1536 dims, price table `services/api/model_prices.json`, $2/day budget cap). Models-list returns HTTP 200, but a real embeddings call returned `429 insufficient_quota` (`credit_balance_exhausted` — the account has no credits), so paid generation/embeddings remain unproven until credits are added. The identical code paths passed end-to-end in fixture mode on Docker (below). |
| Live (Zendesk) | **Unverified.** Read-only incremental sync is implemented and fixture-tested (replay-safe, redacting, checkpointed). No live Zendesk account was connected; subdomain/token/binding checks exist in code only. |
| Compose-booted Playwright | **Verified.** Docker Desktop restarted; full stack built and booted (Postgres migrations `0002→0007`, seed, healthy api/worker/scheduler/web), both browser journeys passed against the Compose deployment. Three container-only bugs were found and fixed in this pass: fixture path depth (package-relative now), Next rewrite build-arg (`API_ORIGIN=http://api:8000` baked for Docker), and seeder group backfill flushed per RLS context. |
| Staging hardening (`feat/staging-neon`) | **Verified locally; hosted Neon pending.** Fresh-volume Docker rehearsal to migration `0008`: operator smoke (login → article → publish/index → ticket import → hybrid retrieval → draft → approve → copy) passes with fixture-labelled generation, and both Playwright journeys pass against staging accounts (`owner@staging.local`). Four container-only bugs found and fixed: refresh-after-commit under RLS (8 sites now re-bind workspace context), worker handler registration (dual-module `__main__` sync, fail-fast when empty), worker/scheduler RLS claim visibility (migration `0008` adds the `app.system` dispatch flag), and scheduler visibility reusing the same flag. Frontend↔API parity completed (workspace switcher, sign-out, Zendesk status/sync panel, article retire, real system-status panel); no mock data is rendered. **Neon blocker:** staging branch `br-floral-sun-brie2k88` created via the Neon CLI and its DSNs are in `.env`, but this network's router DNS returns NXDOMAIN for all Neon compute hosts (`*.aws.neon.tech`, production endpoint included) while `neon.tech` resolves — set a public resolver on the adapter or use a hotspot, then migrate. See `docs/Staging.md`. |

## Demo script (10 minutes, fixture data)

1. `uv run python -m app.cli seed-demo` (from `services/api`), then start API,
   worker and web (see README). Sign in as `agent@northwind.demo`.
2. **Covered question:** Inbox → "Order placed after lunch" ticket → Retrieve
   evidence (lexical) → Generate draft. Expect an awaiting-review draft citing
   `shipping-window-v1-p1`. Approve → Copy approved draft → paste manually.
   (Note: "How long is dispatch?" may cite the express-shipping passage; the
   after-lunch ticket is the clean shipping example.)
3. **Blocked action:** Inbox → "Refund exception request" (`demo-t013`) →
   Generate draft. Expect an escalation (`blocked_action`), no reply text.
4. **Stale block:** Knowledge → retire "Shipping windows" → return to the
   approved draft from step 2 → Copy now fails as stale; regenerate produces a
   separate draft (escalated, no current shipping policy) — never the old text.
5. **Isolation:** sign in as `owner@contoso.demo` — empty inbox, no articles.
6. **Quality:** Evaluations → Run benchmark (lexical) → show 24/30 baseline,
   then run hybrid candidate and Compare.

## Failure recovery and rollback (rehearsed on disposable state)

- Worker leases reclaim crashed jobs; attempts back off and stop at
  `MAX_JOB_ATTEMPTS`. Provider failures escalate drafts instead of losing tickets.
- Migration rollback rehearsed: `alembic downgrade base` then `upgrade head`
  on a disposable SQLite database (part of `check-backend`), plus a full
  Compose boot at `0002` during Phase 0. Rollback = redeploy the previous
  branch image and downgrade to its revision; migrations are additive with
  nullable/defaulted columns to keep the previous release readable.
- Compose data survives `docker compose down` (named volumes). The dev SQLite
  file is disposable fixture data: delete and re-seed freely.

## Known limitations (do not oversell)

- Lexical retrieval is a pilot TF-IDF baseline with crude stemming; short
  one-term questions and same-topic conflicts are weak spots (see benchmark).
  Citation checks verify wording overlap, **not** semantic correctness.
- Conflict detection is a same-stem heuristic (≥75% of top score), not a
  legal/policy reasoning engine.
- Jobs run on a durable outbox worker implementing lease/at-least-once
  semantics; Celery+Redis broker integration is deferred (same job IDs).
- Workspace deletion/export after retention is **not implemented** — required
  before any production pilot with real customer data. Data-retention periods
  are not yet configured.
- Paid OpenAI generation/embeddings and live Zendesk sync are code-complete
  but unverified against real vendor accounts (see inventory above).
- Tests run on SQLite; Postgres RLS/pgvector/FTS paths are verified in the
  Compose rehearsal (migrations `0001→0008`, worker claim/index/draft flows),
  but not yet against the hosted Neon database (pending a resolvable DSN).

## Operator next steps (deliberate, one at a time)

1. Keep fixture mode for demos. Paid sandbox is configured locally (see
   `docs/Staging.md`) but the OpenAI account needs credits
   (`credit_balance_exhausted`) and the Neon DSN hostname must be re-copied
   from the console (it does not resolve). After both, run
   `scripts/staging-smoke.py` in sandbox mode plus a benchmark comparison
   before enabling paid drafts for agents. Never commit keys.
2. Zendesk: create an isolated read-only token owner, set
   `ZENDESK_SUBDOMAIN` + `ZENDESK_OAUTH_TOKEN`, owner triggers sync from
   `POST /api/v1/connections/zendesk/sync`; watch `paused_auth` status.
3. Before real customer data: implement retention/export/deletion, run the
   Compose-booted Playwright gate, and repeat MUS-01..07 in sandbox mode.
