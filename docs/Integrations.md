# Muse | Integration contracts

## Connection policy

`INTEGRATION_MODE=fixture` uses deterministic local adapters with network calls blocked. `sandbox` uses approved test accounts and synthetic content. If a provider lacks a sandbox, use an authorised isolated test account or retain fixture-only status. `live` requires an approved workspace connection. Activate providers individually. A missing required setting must fail the connection check. Never fall back to demo results after a provider error.

Use the names in [.env.example](.env.example) for a single private deployment. Bind environment credentials to one explicitly selected workspace using `CONNECTED_WORKSPACE_ID`. For multiple clients, store encrypted provider credentials separately through a secret manager and reference them by connection ID. Keep per-workspace identifiers, permissions and rotation dates with each connection. Never put provider credentials in a public web variable.

## Fixture and knowledge contracts

Each JSONL ticket needs an external ID, revision, subject, redacted body, locale and authorised group. Import only approved articles, with stable source IDs and effective dates. Strip active content and ignore embedded instructions. Never fetch arbitrary links from tickets. Keep synthetic fixture outputs visibly labelled. A fixture result is suitable for workflow testing only.

## Zendesk ingestion

Use an owner-approved server token with minimum necessary read access for an isolated account. Verify the account and entitlement for [incremental ticket exports](https://developer.zendesk.com/documentation/api-basics/working-with-data/using-the-incremental-export-api/). Restrict hostnames to the configured subdomain. If the account would expose unauthorised groups, stay with a client-supplied filtered export. Map only agreed ticket fields. Exclude internal comments and attachments in the pilot. Follow cursor pagination and checkpoint only after committing each page. No write scopes or customer reply routes are needed.

## Retrieval and generation

Start with local full-text search. Use [pgvector](https://github.com/pgvector/pgvector) for the semantic path. Before indexing, confirm the approved [embedding model](https://developers.openai.com/api/docs/guides/embeddings) and vector dimensions. Create a separate index for every incompatible model change. Evaluate it before swapping the active pointer.

Use the [structured output guide](https://developers.openai.com/api/docs/guides/structured-outputs) to implement the contract in Architecture.md. Set a maximum response size and reserve estimated usage before each external inference request, including embeddings. A zero budget disables paid calls. Require an approved price table and data processing consent. Treat refusals, incomplete output and invalid evidence as escalations. Do not retry indefinitely. Avoid storing raw prompts in telemetry.

## Evaluation contract

Start with 12 answerable tickets, 6 missing-policy cases, 4 conflicting or stale policies, 4 sensitive requests and 4 access-boundary cases. Label each case with allowed evidence, required action and forbidden claims before running it. Keep development examples separate. Evaluate the same frozen inputs after a policy or prompt change. Inspect errors by category. Retain redacted decisions only. External helpdesk writes remain disabled in all modes.

## Operational contract

- Give each adapter a bounded timeout. On 429 respect provider wait hints. Retry safe reads with jitter up to the configured attempt cap. Pause a failing connection after repeated authentication errors. Never retry a rejected validation payload unchanged.
- Bind delegated authorisation to a signed-in owner and one workspace. Verify OAuth state and registered callback URI, use PKCE when supported, protect refresh tokens and revoke access on disconnect. Reject callbacks for disabled connections.
- Log the provider, connection ID, request ID, duration, result and retry count. Redact personal data, credentials and signed URLs. Invalidate queued work when an owner disconnects.
- Before enabling a provider, confirm the supported API version, account entitlements, scopes, plan limits and cost with its official docs. Pin a tested version. Record validation date, redacted input, actual result, provider receipt where available and a revocation test.

## Contract tests

For each active adapter cover one success, invalid credentials, rate limiting, an incomplete response, timeout and repeated delivery. Verify failure leaves a recoverable local record. Check a connection from workspace A cannot be used to process data from workspace B.
