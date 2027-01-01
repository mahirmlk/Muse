'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useEffect, useState } from 'react';

import { ApiRequestError, apiFetch, type TicketSummary } from '@/lib/api';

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

      <section className="card" aria-labelledby="draft-heading">
        <h2 id="draft-heading">Draft</h2>
        <div className="notice">Draft generation arrives in Phase 3. This ticket is preserved for manual handling meanwhile — nothing is sent automatically.</div>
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
