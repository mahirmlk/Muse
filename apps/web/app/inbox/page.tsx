'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useState } from 'react';

import { ApiRequestError, apiFetch, buildQuery, type TicketSummary } from '@/lib/api';

interface TicketList {
  items: TicketSummary[];
  next_cursor: string | null;
  last_sync_at: string | null;
}

const TOPICS = ['', 'shipping', 'returns', 'warranty'];
const URGENCIES = ['', 'low', 'normal', 'high'];
const STATUSES = ['', 'new', 'awaiting_review', 'escalated', 'approved', 'rejected', 'stale'];

function formatWhen(value: string | null): string {
  if (!value) return 'never';
  // Note: dateStyle+timeStyle+timeZoneName together throw in some ICU
  // builds; the label already says times are shown in local time.
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'medium',
  }).format(new Date(value));
}

function urgencyPill(urgency: string): string {
  if (urgency === 'high') return 'pill pill-bad';
  if (urgency === 'low') return 'pill pill-neutral';
  return 'pill pill-warn';
}

function Inbox() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [topic, setTopic] = useState(searchParams.get('topic') ?? '');
  const [urgency, setUrgency] = useState(searchParams.get('urgency') ?? '');
  const [status, setStatus] = useState(searchParams.get('status') ?? '');
  const [q, setQ] = useState(searchParams.get('q') ?? '');
  const [debouncedQ, setDebouncedQ] = useState(searchParams.get('q') ?? '');
  const [data, setData] = useState<TicketList | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  // Debounce free-text search so each keystroke does not fire a request
  // (the server scans subject/body per query at pilot scale).
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQ(q), 300);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const query = buildQuery({ topic, urgency, status, q: debouncedQ });
    apiFetch<TicketList>(`/api/v1/tickets${query}`)
      .then((result) => {
        if (cancelled) return;
        setData(result);
        setError('');
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setData(null);
        setError(
          err instanceof ApiRequestError && err.status === 401
            ? 'You need to sign in to see the inbox.'
            : err instanceof ApiRequestError
              ? err.message
              : 'Could not load tickets.',
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [topic, urgency, status, debouncedQ]);

  function syncUrl(next: Record<string, string>) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(next)) {
      if (value) params.set(key, value);
    }
    const qs = params.toString();
    router.replace(qs ? `/inbox?${qs}` : '/inbox', { scroll: false });
  }

  return (
    <>
      <h1>Inbox</h1>
      <p className="muted">
        Last successful sync: <strong>{formatWhen(data?.last_sync_at ?? null)}</strong> (your local time)
      </p>

      <form
        className="card"
        onSubmit={(event) => {
          event.preventDefault();
          syncUrl({ topic, urgency, status, q });
        }}
        aria-label="Filter tickets"
      >
        <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))' }}>
          <div className="field">
            <label htmlFor="topic">Topic</label>
            <select id="topic" value={topic} onChange={(e) => { setTopic(e.target.value); syncUrl({ topic: e.target.value, urgency, status, q }); }}>
              {TOPICS.map((t) => <option key={t} value={t}>{t || 'All topics'}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="urgency">Urgency</label>
            <select id="urgency" value={urgency} onChange={(e) => { setUrgency(e.target.value); syncUrl({ topic, urgency: e.target.value, status, q }); }}>
              {URGENCIES.map((u) => <option key={u} value={u}>{u || 'All urgencies'}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="status">Review status</label>
            <select id="status" value={status} onChange={(e) => { setStatus(e.target.value); syncUrl({ topic, urgency, status: e.target.value, q }); }}>
              {STATUSES.map((s) => <option key={s} value={s}>{s || 'All statuses'}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="q">Search subject or body</label>
            <input id="q" type="text" placeholder="e.g. dispatch" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
        <button type="submit">Apply search</button>{' '}
        <button
          type="button"
          className="secondary"
          onClick={() => { setTopic(''); setUrgency(''); setStatus(''); setQ(''); syncUrl({}); }}
        >
          Clear filters
        </button>
      </form>

      {error ? <div className="alert" role="alert">{error}</div> : null}
      {loading ? <p className="card muted">Loading tickets…</p> : null}
      {!loading && !error && data && data.items.length === 0 ? (
        <div className="card">
          <h2>No tickets match these filters</h2>
          <p className="muted">Try clearing the filters, signing in with an account that belongs to a support group, or running a Zendesk sync from Home.</p>
        </div>
      ) : null}
      {!loading && data && data.items.length > 0 ? (
        <div className="card" style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr><th>Subject</th><th>Topic</th><th>Urgency</th><th>Status</th><th>Updated</th></tr>
            </thead>
            <tbody>
              {data.items.map((ticket) => (
                <tr key={ticket.id}>
                  <td><Link href={`/tickets/${ticket.id}`}>{ticket.subject || ticket.external_id}</Link></td>
                  <td>{ticket.topic}</td>
                  <td><span className={urgencyPill(ticket.urgency)}>{ticket.urgency}</span></td>
                  <td><span className="pill pill-neutral">{ticket.review_status}</span></td>
                  <td>{formatWhen(ticket.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </>
  );
}

export default function InboxPage() {
  return (
    <Suspense fallback={<p className="muted">Loading inbox…</p>}>
      <Inbox />
    </Suspense>
  );
}
