'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useEffect, useState } from 'react';

import {
  ApiRequestError,
  apiFetch,
  apiJson,
  csrfToken,
  type DraftSummary,
  type RetrievalRun,
  type TicketSummary,
} from '@/lib/api';

interface TicketDetail extends TicketSummary {
  versions: {
    id: string;
    revision: number;
    subject: string;
    checksum: string;
    received_at: string | null;
    imported_at: string;
    is_current: boolean;
  }[];
}

export default function TicketPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [ticket, setTicket] = useState<TicketDetail | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [mode, setMode] = useState('hybrid');
  const [run, setRun] = useState<RetrievalRun | null>(null);
  const [retrievalError, setRetrievalError] = useState('');
  const [retrieving, setRetrieving] = useState(false);
  const [draft, setDraft] = useState<DraftSummary | null>(null);
  const [draftError, setDraftError] = useState('');
  const [draftBusy, setDraftBusy] = useState(false);
  const [editText, setEditText] = useState('');
  const [escalateReason, setEscalateReason] = useState('needs_human_judgement');
  const [copiedText, setCopiedText] = useState('');

  useEffect(() => {
    if (draft) setEditText(draft.text ?? '');
  }, [draft]);

  async function postDecision(action: string, extra: Record<string, string> = {}) {
    if (!draft) return;
    setDraftBusy(true);
    setDraftError('');
    try {
      const updated = await apiFetch<DraftSummary>(`/api/v1/drafts/${draft.id}/decisions`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': csrfToken(),
          'If-Match': String(draft.revision),
        },
        body: JSON.stringify({ action, ...extra }),
      });
      setDraft(updated);
    } catch (err) {
      const code = err instanceof ApiRequestError ? err.code : '';
      setDraftError(
        code === 'stale_draft'
          ? 'This draft is stale (ticket or policy changed). Generate a new draft instead.'
          : code === 'stale_revision'
            ? 'The draft changed since you loaded it. Reload before acting.'
            : err instanceof ApiRequestError
              ? err.message
              : 'Decision failed. Please retry.',
      );
    } finally {
      setDraftBusy(false);
    }
  }

  async function onCopy() {
    if (!draft) return;
    setDraftBusy(true);
    setDraftError('');
    try {
      const result = await apiFetch<{ text: string }>(`/api/v1/drafts/${draft.id}/copy`);
      setCopiedText(result.text);
    } catch (err) {
      const code = err instanceof ApiRequestError ? err.code : '';
      setDraftError(
        code === 'stale_draft'
          ? 'This draft is stale and cannot be copied. Generate a new draft.'
          : code === 'not_approved'
            ? 'Only the currently approved revision can be copied.'
            : 'Copy failed. Please retry.',
      );
    } finally {
      setDraftBusy(false);
    }
  }

  async function onGenerate() {
    setDraftBusy(true);
    setDraftError('');
    try {
      const started = await apiFetch<{ draft_id: string }>(`/api/v1/tickets/${id}/drafts`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': csrfToken(),
          'Idempotency-Key': crypto.randomUUID(),
        },
        body: JSON.stringify({ mode }),
      });
      let current: DraftSummary | null = null;
      for (let attempt = 0; attempt < 20; attempt += 1) {
        current = await apiFetch<DraftSummary>(`/api/v1/drafts/${started.draft_id}`);
        if (current.status !== 'generating') break;
        await new Promise((resolve) => setTimeout(resolve, 1500));
      }
      setDraft(current);
      if (current?.status === 'generating') {
        setDraftError('Draft is still generating. Use “Check again” below in a moment.');
      }
    } catch (err) {
      setDraftError(
        err instanceof ApiRequestError && err.status === 403
          ? 'Your role cannot generate drafts. Sign in as an operator or owner.'
          : 'Draft generation could not start. Please retry.',
      );
    } finally {
      setDraftBusy(false);
    }
  }

  async function onRetrieve() {
    setRetrieving(true);
    setRetrievalError('');
    try {
      const result = await apiJson<RetrievalRun>(`/api/v1/tickets/${id}/retrieval`, 'POST', { mode });
      setRun(result);
    } catch (err) {
      setRun(null);
      setRetrievalError(
        err instanceof ApiRequestError && err.status === 403
          ? 'Your role cannot run retrieval. Sign in as an operator or owner.'
          : 'Retrieval failed. Please retry.',
      );
    } finally {
      setRetrieving(false);
    }
  }

  useEffect(() => {
    let cancelled = false;
    apiFetch<TicketDetail>(`/api/v1/tickets/${id}`)
      .then((result) => {
        if (!cancelled) setTicket(result);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(
          err instanceof ApiRequestError && err.status === 404
            ? 'This ticket was not found, or your support group cannot access it.'
            : err instanceof ApiRequestError && err.status === 401
              ? 'You need to sign in to view this ticket.'
              : 'Could not load this ticket.',
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  if (loading) return <p className="card muted">Loading ticket…</p>;
  if (error) {
    return (
      <>
        <div className="alert" role="alert">{error}</div>
        <p><Link href="/inbox">Back to inbox</Link></p>
      </>
    );
  }
  if (!ticket) return <p className="card muted">Ticket unavailable.</p>;

  return (
    <>
      <p><Link href="/inbox">Back to inbox</Link></p>
      <h1>{ticket.subject || ticket.external_id}</h1>
      <p className="muted">
        Topic: {ticket.topic} · Urgency: {ticket.urgency} · Revision: {ticket.revision} · Status:{' '}
        <span className="pill pill-neutral">{ticket.review_status}</span>
      </p>

      <section className="card" aria-labelledby="body-heading">
        <h2 id="body-heading">Ticket text</h2>
        {ticket.body ? (
          <p style={{ whiteSpace: 'pre-wrap' }}>{ticket.body}</p>
        ) : (
          <>
            <p style={{ whiteSpace: 'pre-wrap' }}>{ticket.preview}…</p>
            <p className="muted small">Full text is hidden for viewer accounts. Operators in the ticket&apos;s support group can read it.</p>
          </>
        )}
      </section>

      <section className="card" aria-labelledby="evidence-heading">
        <h2 id="evidence-heading">Policy evidence</h2>
        <p className="muted small">
          Candidates come only from currently published, in-date policies your groups can access.
          Expired or restricted sources never appear.
        </p>
        <div className="field" style={{ maxWidth: 260 }}>
          <label htmlFor="mode">Search mode</label>
          <select id="mode" value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="lexical">Lexical (words)</option>
            <option value="hybrid">Hybrid (words + meaning)</option>
            <option value="vector">Meaning only</option>
          </select>
        </div>
        <button type="button" onClick={() => void onRetrieve()} disabled={retrieving}>
          {retrieving ? 'Searching…' : 'Retrieve evidence'}
        </button>
        {retrievalError ? <div className="alert" role="alert" style={{ marginTop: '1rem' }}>{retrievalError}</div> : null}
        {run && run.evidence.length === 0 ? (
          <p className="notice" style={{ marginTop: '1rem' }}>
            No eligible policy evidence found. This ticket should escalate rather than guess.
          </p>
        ) : null}
        {run && run.conflicting ? (
          <p className="notice" style={{ marginTop: '1rem' }}>
            Possible conflicting policies among the top candidates — verify carefully or escalate.
          </p>
        ) : null}
        {run?.evidence.map((item) => (
          <article key={item.chunk_id} style={{ borderTop: '1px solid var(--line)', paddingTop: '0.8rem', marginTop: '0.8rem' }}>
            <p style={{ marginBottom: '0.25rem' }}>
              <strong>#{item.rank} {item.anchor}</strong>{' '}
              <span className="pill pill-neutral">{item.channel}</span>{' '}
              <span className="muted small">score {item.score.toFixed(2)}</span>
            </p>
            <p className="muted small" style={{ marginBottom: '0.25rem' }}>
              {item.title} · v{item.version_no}
              {item.valid_from ? ` · from ${new Date(item.valid_from).toLocaleDateString()}` : ''}
              {item.valid_to ? ` · to ${new Date(item.valid_to).toLocaleDateString()}` : ''}
            </p>
            <p style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}>{item.text}</p>
          </article>
        ))}
      </section>

      <section className="card" aria-labelledby="draft-heading">
        <h2 id="draft-heading">Draft</h2>
        <p className="muted small">
          Drafts are proposals for a human. Citation checks verify wording overlap — they do not
          prove a claim true. Nothing is sent to the customer.
        </p>
        <button type="button" onClick={() => void onGenerate()} disabled={draftBusy}>
          {draftBusy ? 'Generating…' : draft ? 'Generate a new draft' : 'Generate draft'}
        </button>
        {draftError ? <div className="alert" role="alert" style={{ marginTop: '1rem' }}>{draftError}</div> : null}
        {draft?.status === 'generating' ? <p className="muted" style={{ marginTop: '1rem' }}>Still generating…</p> : null}
        {draft && draft.status === 'escalated' ? (
          <div className="alert" role="alert" style={{ marginTop: '1rem' }}>
            Escalated ({draft.reason_code}): {draft.reason} This ticket needs a person — no draft was promised to the customer.
          </div>
        ) : null}
        {draft && draft.reply ? (
          <>
            <p style={{ marginTop: '1rem' }}>
              <span className="pill pill-ok">{draft.status}</span>{' '}
              {draft.fixture_label ? <span className="pill pill-warn">Fixture output — workflow test only</span> : null}{' '}
              <span className="muted small">model {draft.model} · ${(draft.cost_usd).toFixed(4)} · {draft.latency_ms} ms</span>
            </p>
            <p style={{ whiteSpace: 'pre-wrap' }}>{draft.reply}</p>
            <h3>Claims and citations</h3>
            <ul>
              {draft.claims.map((claim, index) => (
                <li key={index}>
                  {claim.text}
                  <ul>
                    {claim.chunk_ids.map((anchor) => {
                      const source = draft.evidence.find((e) => e.anchor === anchor);
                      return (
                        <li key={anchor}>
                          <code>{anchor}</code>
                          {source ? <span className="muted small"> — {source.text}</span> : null}
                        </li>
                      );
                    })}
                  </ul>
                </li>
              ))}
            </ul>
            {draft.stale ? (
              <div className="alert" role="alert">
                Stale: the ticket or a cited policy changed since this draft was generated. It cannot be approved or copied.
              </div>
            ) : null}
            <h3>Review</h3>
            <div className="field">
              <label htmlFor="edit-text">Draft text (edit before approving)</label>
              <textarea
                id="edit-text"
                rows={4}
                value={editText}
                onChange={(e) => setEditText(e.target.value)}
                disabled={draftBusy || draft.status === 'rejected' || draft.status === 'escalated'}
              />
            </div>
            <p style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
              <button type="button" className="secondary" disabled={draftBusy} onClick={() => void postDecision('edit', { text: editText })}>
                Save edit
              </button>
              <button type="button" disabled={draftBusy} onClick={() => void postDecision('approve')}>
                Approve for copy
              </button>
              <button type="button" className="secondary" disabled={draftBusy} onClick={() => void postDecision('reject')}>
                Reject
              </button>
              <button type="button" disabled={draftBusy} onClick={() => void onCopy()}>
                Copy approved draft
              </button>
            </p>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem', alignItems: 'end' }}>
              <div className="field" style={{ marginBottom: 0, minWidth: 220 }}>
                <label htmlFor="escalate-reason">Escalate reason</label>
                <select id="escalate-reason" value={escalateReason} onChange={(e) => setEscalateReason(e.target.value)}>
                  <option value="needs_human_judgement">Needs human judgement</option>
                  <option value="customer_requested">Customer requested a person</option>
                  <option value="ambiguous_policy">Ambiguous policy</option>
                  <option value="other">Other</option>
                </select>
              </div>
              <button type="button" className="secondary" disabled={draftBusy} onClick={() => void postDecision('escalate', { reason_code: escalateReason })}>
                Escalate to a person
              </button>
            </div>
            {copiedText ? (
              <div style={{ marginTop: '1rem' }}>
                <div className="notice" role="status">
                  Approved text below — paste it manually into your helpdesk. Muse never sends customer replies.
                </div>
                <textarea aria-label="Approved draft text to copy" readOnly rows={4} value={copiedText} style={{ width: '100%' }} />
              </div>
            ) : null}
            {draft.decisions.length > 0 ? (
              <>
                <h3>Decision history</h3>
                <ul>
                  {draft.decisions.map((decision) => (
                    <li key={decision.id}>
                      <strong>{decision.action}</strong> — revision {decision.revision_before} → {decision.revision_after}
                      {decision.reason_code ? ` (${decision.reason_code})` : ''} ·{' '}
                      {new Date(decision.created_at).toLocaleString()}
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
          </>
        ) : null}
      </section>

      <section className="card" aria-labelledby="versions-heading">
        <h2 id="versions-heading">Versions</h2>
        <ul>
          {ticket.versions.map((version) => (
            <li key={version.id}>
              Revision {version.revision}
              {version.is_current ? ' (current)' : ''} — received{' '}
              {version.received_at ? new Date(version.received_at).toLocaleString() : 'unknown'}
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
