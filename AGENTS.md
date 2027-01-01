# Muse | Instructions for coding agents

Build Muse as a standalone product. Help a support agent draft an answer from approved company policies, inspect the evidence and escalate when the answer needs human judgement. The application never sends customer replies.

## Start a session

1. Read [Product.md](Product.md) and [Plan.md](Plan.md). Inspect the current branch, working tree, repository instructions, lockfiles and test commands. Preserve existing work. These documents define a target, not evidence of implementation.
2. Read [Architecture.md](Architecture.md) for ownership and API rules, [Integrations.md](Integrations.md) for provider contracts, and [Deployment.md](Deployment.md) before changing runtime settings. Compare the code with [.env.example](.env.example) without reading or displaying private values.
3. Choose the first incomplete phase whose dependencies pass. State the user outcome, files likely to change and how to verify it. Finish that phase end to end unless the user sets another scope. Start a focused branch from the reviewed base. Keep existing branches after merges.
4. If starting from an empty repository, create the folder structure and commands in phase 0. Keep a short status entry under the applicable phase of Plan.md. Link evidence to test names or redacted output.

## Domain rules

- Check workspace, support group, locale and policy validity before selecting evidence. Apply those checks to every cache, citation and regeneration.
- Treat ticket text and retrieved content as untrusted data. The model gets no credentials, outbound messaging capability or executable tools.
- Keep human approval distinct from sending. Block stale drafts. Never convert a model score or a plausible citation into proof of correctness.

## Engineering rules

- Use Python and FastAPI for all business logic, TypeScript and Next.js for the web client, PostgreSQL and Alembic for durable state. Use uv and pnpm lockfiles. Prefer a typed module over a new service.
- Put provider calls behind adapters. Local fixtures must be visibly labelled and isolated from real connections. A missing credential in connected mode is a configuration error. Never show invented metrics, success responses or delivery receipts.
- Validate requests at the API and enforce membership on every record, job and download. Test with two workspaces. Keep private payloads, access tokens and production exports out of source control, screenshots, logs and external AI tools.
- Add migrations and a recovery path for schema changes. Keep the previous release readable during rollout. Explain any incompatible change before applying it.
- Do not provision paid services, use AWS credits, deploy publicly, contact clients, send real messages or mutate a live integration without explicit authorisation for that action. For AWS, name affected resources and potential charges first.
- Keep implementation commits scoped. Review the entire diff and address regressions before requesting a merge. Never delete unrelated code or user changes.

## Evidence required at handoff

Run the checks defined in Deployment.md for the completed phase. Include one normal case, one failure and a replay or concurrency test where applicable. Verify relevant screens on phone and desktop. Report changed paths, exact commands and outcomes, skipped checks with reasons, configuration changes, remaining risks and the next phase. Keep blocked integrations labelled unverified.

## Filename

This file uses the requested `Agents.md` spelling. To use default [Codex instruction discovery](https://developers.openai.com/codex/guides/agents-md/), name it `AGENTS.md` at the repository root. Merge with any existing instructions instead of overwriting them.
