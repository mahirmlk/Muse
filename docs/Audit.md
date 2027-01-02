# Muse | Codebase audit, January 2027

Scope: full source audit (bugs, errors, code quality, security) on branch
`fix/codebase-audit-hardening` from `main` @ `ff5b270`. Method: the
security-audit skill's advisor sized the repo at 8 units / 76 files
(9-agent unit review); the review was run inline against every source
file instead of launching the full multi-agent programme, then each
confirmed finding was fixed in a scoped commit with tests. This is a
scoped audit record, not a six-phase reproduction audit.

Verification at handoff (all on this branch):

- Backend: `ruff check` + `ruff format --check` clean, `mypy app` clean,
  `pytest` **77 passed** (53 before + 24 new), Alembic SQLite
  upgrade/downgrade/upgrade smoke clean.
- Web: `eslint .` clean, `tsc --noEmit` clean, `vitest` 4 passed,
  `next build` clean, security headers verified live over HTTP.
- Browser: Playwright 2 journeys passed against host API+web processes
  (ports 8017/3017, because Docker's backend held 3000/8000 on this
  machine); phone viewport (390x844) inbox pass with 0px horizontal
  overflow. Compose `test-e2e` remains blocked by the known Neon-DNS
  issue in the local `.env` (see Plan.md staging entry), not by code.
- Postgres: migration 0009 downgrade 0009->0008 and upgrade 0008->0009
  both exit 0 on the existing local volume via a constructed local DSN.

## Cloudflare lens

There is **no Cloudflare surface in this codebase**: no Wrangler config,
no Workers, no `agents` package, no Durable Objects, no `@callable` RPC,
no `routeAgentRequest`, no inbound webhooks. The Agents SDK attack
surface (unauthenticated callable methods, DO state sync, cross-domain
WebSocket auth) is therefore absent and nothing was added for it. The
transferable checks were applied instead: same-origin proxying with no
permissive CORS middleware (cross-origin browser calls fail closed),
provider credentials server-side only (no `NEXT_PUBLIC_*` secrets),
outbound-only provider calls (Zendesk polling, OpenAI inference), and
Origin/CSRF validation on cookie-authenticated mutations (hardened
below).

## Fixed

Security:

- CSRF failed open without an Origin header; cookie-authenticated
  mutations now always require the double-submit token, compared in
  constant time.
- Draft reads/decisions and retrieval-run reads checked workspace
  membership but not ticket support-group grants; all now enforce the
  same ticket visibility as ticket reads.
- Article create/publish/retire ignored group grants for non-owners,
  and article serialization exposed every version (including other
  groups' bodies) when the current version was accessible. Lifecycle
  routes mirror the ticket-import grant rule; serialization only
  includes versions the caller may access.
- Login timing revealed whether an email was registered (no Argon2
  verify for unknown accounts); magic-link guessing was unthrottled;
  the throttle map grew unbounded; `x-request-id` was reflected
  unsanitised into response headers.

Bugs and correctness:

- Demo corpus validity windows were hardcoded to 2026/2027 and expired
  wholesale on 2027-01-01, reddening 7 tests; windows are now relative
  to seed time.
- Zendesk panel polled job status `succeeded`; the worker writes
  `done`, so finished syncs looked eternally queued.
- Importing an older ticket revision rolled `current_version` backwards
  and reset review status.
- Ticket identifiers were only redacted on the Zendesk path; import now
  redacts centrally at rest (checksums cover redacted payloads).
- Retiring an article accepted a missing `If-Match`; now required (428),
  matching publish.
- Inverted article validity windows accepted (could never retrieve);
  oversized Zendesk bodies wedged sync validation forever; claims with
  no content tokens skipped support validation; fixture output-token
  estimate always ~1 for drafts (operator precedence).
- Logout left dead cookies in the browser; selecting a dangling
  membership's workspace dereferenced None (500).
- Worker job claiming was select-then-update (two workers could claim
  one job); now a single conditional UPDATE gated on rowcount.
- Job idempotency keys had no database constraint; a partial unique
  index (migration 0009) plus savepoint-safe `enqueue()` make the
  database the arbiter without breaking caller transactions.
- Uniqueness races (workspace slug, ticket import, article create,
  draft generation key) surfaced as 500s; now 409/idempotent replay
  with rollback.
- Numeric settings (session TTL, timeouts, attempts, top-k, sizes,
  budget) accepted zero/negative/unbounded values; now range-checked.
- `current_session` committed a `last_seen_at` write on every request;
  now throttled to once per minute per session.
- Article sanitiser missed unquoted event-handler attributes.
- Staging smoke sent/expected API fields that do not exist
  (`retrieval_run_id` on draft create, `total_cost_usd`/`calls`).

Quality / performance:

- Ticket list resolved current versions twice per row in Python; now
  one SQL join. Article chunk counts were one COUNT per version; now
  one grouped query, with list versions prefetched in a single query.
- Inbox search fired a request per keystroke; now debounced 300ms.
- `csrfToken()` threw on malformed percent-escapes in the cookie.
- Web sent no browser hardening headers; now sends `nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, minimal
  `Permissions-Policy`, and CSP `frame-ancestors 'none'; base-uri
  'self'; form-action 'self'` (no `script-src` until Next nonce
  plumbing exists).
- Dead scheduler assignment removed.

## Deferred (recorded, not fixed here)

- **Dependency advisory check not run.** The skill's OSV step sends
  public package names/versions out of the machine and needs explicit
  approval first; it was not sent. Lockfiles are frozen in both gates
  (`uv sync --frozen`, `pnpm install --frozen-lockfile`). Run
  `uv run pip-audit` / OSV when approved.
- **Paid-path budget reservation race.** Sequential logic is correct
  (prior spend + estimate vs budget), but two concurrent generations
  can both pass the check. Needs a Postgres advisory lock per
  workspace plus a Postgres integration test. Paid calls are off by
  default (zero budget), so exposure requires deliberately enabling
  them.
- **Evaluations run synchronously in the request** (30 cases, several
  commits each). Correct but slow; moving to the outbox job pattern is
  a refactor with its own tests, deferred from this audit.
- **Worker lease has no renewal** (120s). A very long indexing job can
  be reclaimed mid-run; handlers are idempotent, so impact is wasted
  work, not corruption.
- **Retrieval loads all eligible chunks into memory** per query and
  the usage endpoint aggregates in Python. Fine at pilot scale;
  revisit before corpus growth.
- **`FixtureLLM.last_prompt`** retains the last prompt in process
  memory as test instrumentation for redaction assertions (fixture
  mode only). Remove or gate behind `APP_ENV=test` if fixture mode
  ever runs anywhere shared.
- **Regex body sanitiser is defence-in-depth, not a boundary.** The
  web app renders article/ticket text as React text (no
  `dangerouslySetInnerHTML` anywhere — verified by search); do not
  rely on `sanitize_body` if HTML rendering is ever introduced.
- **Migration style fragility (existing):** migrations create tables
  from current model metadata, so model changes retroactively enter
  earlier migrations on fresh databases. Migration 0009 is
  existence-guarded to cope; new schema changes should follow suit or
  move to explicit DDL.
- **Compose e2e on this machine** remains blocked by Neon DSNs in the
  local `.env` plus router DNS NXDOMAIN (pre-existing, see Plan.md).
  Host-process journeys passed instead; Postgres 0009 was verified
  against the local volume with a constructed DSN.
- Ungrouped records (empty `group_ids`) are visible to all workspace
  members by design (`WorkspaceCtx.can_access_groups`). Import paths
  that allow empty groups therefore create workspace-wide records;
  tightening that is a product decision, not made here.
