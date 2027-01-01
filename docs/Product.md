# Muse | Evidence-based support drafting

Help a support agent draft an answer from approved company policies, inspect the evidence and escalate when the answer needs human judgement. The application never sends customer replies.

## First customer and paid pilot

Pilot with one support team, five approved articles, three ticket categories and 30 anonymised tickets. Deliver a draft review queue, an evaluation report and a policy maintenance walkthrough. Connect a read-only test helpdesk after the offline workflow is approved.

## Workflow and screens

| Surface | What the user does |
|---|---|
| /knowledge | An editor uploads approved Markdown or plain text. Review access groups, locale, validity dates, source revision and indexing progress. |
| /inbox | Filter tickets by topic, urgency, age, review status and escalation reason. Display last successful sync. |
| /tickets/[id] | Read the ticket, draft and policy excerpts together. Select a citation to open the supporting paragraph and revision. |
| /review | Edit, approve for internal use, reject or assign an escalation. Copy a current approved draft manually after a fresh access check. |
| /evaluations | Compare two prompt or retrieval versions on the same labelled cases. Drill into missed escalations and unsupported claims. |
| /usage | Inspect token usage, estimated cost, latency, provider failures and budget holds without logging raw ticket text. |

Design the main screen around the decision the operator needs to make. Persist filters in the URL, show the last refresh with its time zone, and make status text readable without colour. Provide a useful empty state, an in-progress state, recoverable errors and a permission-denied state. Keep record details keyboard accessible on desktop and usable on a narrow phone.

## Demo to record

Ask about a shipping window covered by a policy. Open the citation, then ask for a refund exception. Show the escalation with no actionable promise. Retire the original policy and watch its approved draft become stale. Publish an updated article, regenerate and compare the changed evidence.

Use invented records with a visible demo label. Show the initial input, one failure, the operator's response and the resulting audit history. Present real sandbox evidence separately. Keep a downloadable, redacted result alongside the recording.

## Release checks

- [ ] **MUS-01**  A supported question produces a draft with a current, accessible passage for each policy claim. Reviewers can see the exact evidence.
- [ ] **MUS-02**  A missing, expired or contradictory policy produces an escalation with a reason. No refund or other action is executed.
- [ ] **MUS-03**  A ticket instruction asking for private records cannot change retrieval permissions or trigger tools.
- [ ] **MUS-04**  Replaying a provider import does not duplicate tickets or drafts. A newer ticket revision invalidates an older response.
- [ ] **MUS-05**  Retiring an article blocks copying the old draft even if the browser previously displayed it. Regeneration creates a separate revision.
- [ ] **MUS-06**  An unavailable model, exhausted budget or invalid output preserves the ticket for a person. No silent auto-send exists.
- [ ] **MUS-07**  A different workspace or support group cannot retrieve a restricted article, ticket, cached excerpt or trace.

## What to measure

Measure correct source retrieval among answerable tickets, missed escalations among mandatory escalations, unsupported policy claims per reviewed claim, edit-free acceptance, p95 draft latency and cost per usable draft. Show counts and mark zero denominators unavailable. Have a person audit semantic correctness.

Record the sample size, time window and environment for each measurement. Compare the same test set before and after a change. These are proposed measurements, not customer results.

## Scope boundary

Keep every reply draft-only. Exclude customer-facing chat, outbound email, direct helpdesk writes, refunds, account changes and automatic learning from edits. New policy content needs an editor’s approval. A 30-case pilot cannot establish general reliability.

See [Plan.md](Plan.md) for the delivery order and [Architecture.md](Architecture.md) for the contracts that support this experience.
