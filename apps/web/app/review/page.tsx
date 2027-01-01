'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useState } from 'react';

import {
  ApiRequestError,
  apiFetch,
  buildQuery,
  type DraftSummary,
} from '@/lib/api';

interface ReviewItem extends DraftSummary {
  effective_status: string;
  ticket_subject: string;
  ticket_external_id: string;
}

const STATUSES = ['awaiting_review', 'generating', 'escalated', 'approved', 'rejected', 'stale'];

function pillClass(status: string): string {
  if (status === 'awaiting_review') return 'pill pill-warn';
  if (status === 'approved') return 'pill pill-ok';
  if (status === 'escalated' || status === 'stale' || status === 'rejected') return 'pill pill-bad';
  return 'pill pill-neutral';
}

function ReviewQueue() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [status, setStatus] = useState(searchParams.get('status') ?? 'awaiting_review');
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    apiFetch<{ items: ReviewItem[] }>(`/api/v1/review${buildQuery({ status })}`)
      .then((data) => {
        if (cancelled) return;
        setItems(data.items);
        setError('');
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setItems(null);
        setError(
          err instanceof ApiRequestError && err.status === 401
            ? 'You need to sign in to see the review queue.'
            : 'Could not load the review queue.',
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [status]);

  return (
    <>
      <h1>Review queue</h1>
      <p className="muted">Drafts needing a human decision. Open a ticket to edit, approve, reject or escalate — then copy manually.</p>

      <div className="card field" style={{ maxWidth: 320 }}>
        <label htmlFor="status">Status</label>
        <select
          id="status"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            router.replace(`/review?status=${e.target.value}`, { scroll: false });
          }}
        >
          {STATUSES.map((s) => (
            <option key={s} value={s}>{s.replaceAll('_', ' ')}</option>
          ))}
        </select>
      </div>

      {error ? <div className="alert" role="alert">{error}</div> : null}
      {loading ? <p className="card muted">Loading drafts…</p> : null}
      {!loading && !error && items !== null && items.length === 0 ? (
        <div className="card">
          <h2>Nothing here</h2>
          <p className="muted">No drafts with this status right now. Generate a draft from a ticket in the inbox.</p>
        </div>
      ) : null}
      {items?.map((draft) => (
        <article className="card" key={draft.id} aria-label={draft.ticket_subject}>
          <p style={{ marginBottom: '0.25rem' }}>
            <Link href={`/tickets/${draft.ticket_id}`}><strong>{draft.ticket_subject}</strong></Link>{' '}
            <span className={pillClass(draft.effective_status)}>{draft.effective_status.replaceAll('_', ' ')}</span>{' '}
            {draft.fixture_label ? <span className="pill pill-warn">Fixture</span> : null}
          </p>
          <p className="muted small" style={{ marginBottom: '0.25rem' }}>
            Ticket <code>{draft.ticket_external_id}</code> · revision {draft.revision}
            {draft.reason_code ? ` · ${draft.reason_code}: ${draft.reason}` : ''}
          </p>
          <p style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}>{draft.text ?? draft.reply ?? 'No draft text (escalated).'}</p>
        </article>
      ))}
    </>
  );
}

export default function ReviewPage() {
  return (
    <Suspense fallback={<p className="muted">Loading review queue…</p>}>
      <ReviewQueue />
    </Suspense>
  );
}
