# Muse | System design

## Runtime boundaries

Use a modular monolith with one PostgreSQL database per deployment. A single codebase serves API requests, dispatches durable jobs and runs Python workers. Start on Docker Compose. Defer service separation until measured load or fault isolation requires it.

| Path | Responsibility |
|---|---|
| `apps/web` | Next.js and TypeScript. Render operator screens and call relative `/api/v1` routes through a same-origin proxy. |
| `services/api` | FastAPI, Pydantic, SQLAlchemy and Alembic. Own authentication, permissions, domain commands and OpenAPI. |
| `services/api/app/muse` | Ticket snapshots, policy publishing, scoped retrieval, draft validation, human review and reproducible evaluations. |
| `services/api/app/adapters` | Provider clients, credential resolution, typed input conversion and retry classification. |
| `services/api/app/jobs` | Celery workers plus a separate scheduler process. Redis carries short-lived work references. |
| `tests/fixtures` and `tests/e2e` | Synthetic datasets, recorded contract examples with secrets removed and Playwright journeys. |
| `infra` | Containers, health checks, proxy, backup and recovery scripts. Keep `compose.yaml` at the repository root. |

## Identity and workspace isolation

Use server-side sessions with opaque, expiring identifiers. Use a vetted password library with Argon2id for local accounts. In hosted environments require HTTPS, secure HttpOnly cookies, CSRF checks on browser mutations, origin checks and login throttling. Disable open signup by default. Session, job and provider identities are separate.

An owner manages members and connections. An operator handles domain work. A viewer can read authorised summaries only. Enforce resource grants in addition to roles. Derive workspace from verified membership or a verified source connection. Composite foreign keys include workspace ID. Use a non-owner database runtime role and [PostgreSQL row policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) with transaction-local workspace context. Apply the same checks to background jobs. Reject missing context. Isolate the cross-workspace job dispatcher to a narrow work-claim function.

## Data model

Shared relations include users, workspaces, memberships, sessions, connections, job_outbox, job_attempts and audit_events. Use UUID primary keys, UTC timestamps and an integer revision for conditional changes. All tenant-owned uniqueness constraints below include workspace ID. Store only secret references on connections.

| Relation | Key fields and invariants |
|---|---|
| tickets, ticket_versions | Unique (connection_id, external_id) and immutable content revisions. Retain requester references separately from redacted text. |
| articles, article_versions | Source ID, group grants, language, validity range, checksum, publication actor and status. Keep published revisions immutable. |
| chunks, embeddings | Version, paragraph anchor, text, search vector, model ID and dimension. Keep incompatible vector spaces separate. |
| retrieval_runs, evidence | Ticket revision, access scope, active index revision, rank, score and exact authorised chunk IDs. Never reuse across workspaces. |
| drafts, decisions | Ticket and policy revision set, prompt version, model, text, claim references, status, edit diff and reviewer. Unique generation request ID. |
| eval_sets, eval_runs, usage | Frozen case IDs, labels, allowed sources, mandatory escalation, run settings, token counts, time and cost basis. |

## Processing order

1. Ingest an authorised ticket revision and redact unnecessary identifiers. Enforce ticket grants first. Determine language and policy group from trusted metadata. Send billing exceptions and account-changing requests to a human before generation.
2. Publish approved articles only after indexing. Filter eligible chunks by tenant, group, language, effective date and revision. Begin with PostgreSQL full-text search. Add pgvector exact search and combine ranked lists with reciprocal rank fusion. Freeze the candidates with stable references.
3. If evidence is absent or conflicting, escalate. Otherwise provide only redacted ticket text and permitted excerpts to a tool-free model. Validate its response against the schema, reject unknown citation IDs and check coverage of policy claims. Citation membership alone does not establish truth.
4. Move received → retrieving → awaiting review or escalated. A reviewer may edit, reject or approve for manual copy. Recheck current ticket, policy revisions and grants at copy time. An invalidation changes status to stale. Keep review history separate from source content.
5. For evaluation, freeze corpus and prompts, run identical cases against candidate and baseline, then require human judgement on disputed claims. Block rollout on any observed access leak or unsafe action. Report regressions even when the overall score improves.

Commit a domain change and its outbox row in one transaction. Claim due rows with a bounded lease, publish only IDs, and treat broker delivery as at least once. The worker rechecks the current revision and a unique effect key before work. Reclaim expired leases. After an uncertain external write, reconcile with provider state or require operator review before retrying. Keep retries separate from the business record.

## HTTP contract

Prefix paths with `/api/v1`. Return JSON unless a file is requested. Page results with opaque cursors. Require `Idempotency-Key` on interactive create commands and `If-Match` on edits and approvals. For provider ingress use the documented source identity. Duplicate keys with changed bodies return 409. Stale edits return 412. For accepted background work return 202 and a job ID. Poll `GET /jobs/{id}` with workspace checks.

| Method and path | Input and observable result |
|---|---|
| POST /tickets/import | Import approved JSONL ticket snapshots. Deduplicate by connection, remote ID and revision. |
| POST /articles | Create a draft article with locale, validity dates, group and text. |
| POST /articles/{id}/publish | Editor publishes a reviewed index revision after ingestion succeeds. |
| POST /tickets/{id}/drafts | Generate for one ticket revision. Return job ID, existing result or escalation reason. |
| GET /drafts/{id} | Return text, authorised source anchors, stale status and decision history. |
| POST /drafts/{id}/decisions | Record edit, reject, approve or escalate with actor and revision. |
| GET /drafts/{id}/copy | Revalidate permission and freshness. Return approved text with no-store caching. Never call a send API. |
| POST /evaluations | Run a frozen dataset against specified model, prompt and index revisions. |
| GET /evaluations/{id} | Return aggregate counts, denominators and redacted failures. |

### Example input

Internal model output for an answerable synthetic case. Validate each cited chunk against the retrieval run.

```json
{"decision":"draft","topic":"shipping","reply":"Standard dispatch takes two business days.","claims":[{"text":"Standard dispatch takes two business days.","chunk_ids":["shipping-v3-p2"]}],"reason":null}
```

For an escalation require a nonempty reason and no customer-facing reply. A human must verify that the quoted policy actually supports the claim.

Errors carry `code`, safe `message`, `request_id` and optional field errors. Use 422 for invalid values and 404 for inaccessible records. Rate-limit public entry points. Never expose upstream response bodies directly.

## Verification

Write migration tests against real PostgreSQL, unit tests for the domain decisions, provider contract tests using saved synthetic responses, and an end-to-end browser test for the demo in [Product.md](Product.md). Stop a worker mid-job and confirm a restart preserves the recorded decision. Require a negative test for a different workspace guessing a valid ID.
