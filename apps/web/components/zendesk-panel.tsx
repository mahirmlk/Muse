'use client';

import { useCallback, useEffect, useState } from 'react';

import { ApiRequestError, apiFetch, apiJson } from '@/lib/api';

interface ZendeskStatus {
  provider: string;
  mode: string;
  connected: boolean;
  missing: string[];
  detail: string;
  status: string;
  last_sync_at: string | null;
  cursor_set: boolean;
  writes_enabled: boolean;
}

interface JobStatus {
  id: string;
  status: string;
  last_error: string;
}

export default function ZendeskPanel({ role }: { role: string | null }) {
  const [status, setStatus] = useState<ZendeskStatus | null>(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [signedOut, setSignedOut] = useState(false);

  const load = useCallback(async () => {
    try {
      setStatus(await apiFetch<ZendeskStatus>('/api/v1/connections/zendesk/status'));
      setSignedOut(false);
    } catch (err) {
      if (err instanceof ApiRequestError && err.status === 401) {
        setSignedOut(true);
      } else {
        setError(err instanceof ApiRequestError ? err.message : 'Could not load connection status.');
      }
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function onSync() {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const started = await apiJson<{ job_id: string }>('/api/v1/connections/zendesk/sync', 'POST');
      setMessage('Sync queued. Waiting for the worker…');
      let terminal = false;
      for (let attempt = 0; attempt < 45 && !terminal; attempt += 1) {
        const job = await apiFetch<JobStatus>(`/api/v1/jobs/${started.job_id}`);
        if (job.status === 'succeeded') {
          setMessage('Sync finished.');
          terminal = true;
        } else if (job.status === 'failed' || job.status === 'cancelled') {
          setMessage(`Sync ended as ${job.status}${job.last_error ? `: ${job.last_error}` : ''}.`);
          terminal = true;
        } else {
          await new Promise((resolve) => setTimeout(resolve, 2000));
        }
      }
      if (!terminal) {
        setMessage('Sync is still queued or running. Is the worker running? Check back shortly.');
      }
      await load();
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : 'Could not start the sync.');
    } finally {
      setBusy(false);
    }
  }

  if (signedOut) return null;

  return (
    <section className="card" aria-labelledby="zendesk-heading">
      <h2 id="zendesk-heading">Zendesk connection</h2>
      {error ? (
        <div className="alert" role="alert">
          {error}
        </div>
      ) : null}
      {!status && !error ? <p className="muted">Loading connection status…</p> : null}
      {status ? (
        <>
          <p>
            <span className={status.connected ? 'pill pill-ok' : 'pill pill-warn'}>
              {status.connected ? 'connected' : 'not connected'}
            </span>{' '}
            <span className="muted">
              mode {status.mode} · status {status.status} · writes{' '}
              {status.writes_enabled ? 'enabled' : 'disabled (read-only)'}
            </span>
          </p>
          <p className="muted small">{status.detail}</p>
          {status.missing.length > 0 ? (
            <p className="small">Missing configuration: {status.missing.join(', ')}</p>
          ) : null}
          <p className="muted small">
            Last successful sync:{' '}
            {status.last_sync_at ? new Date(status.last_sync_at).toLocaleString() : 'never'} · cursor
            saved: {status.cursor_set ? 'yes' : 'no'}
          </p>
          {role === 'owner' ? (
            <button type="button" disabled={busy} onClick={() => void onSync()}>
              {busy ? 'Syncing…' : 'Sync now'}
            </button>
          ) : (
            <p className="muted small">Only workspace owners can sync.</p>
          )}
          {message ? (
            <p className="notice" role="status">
              {message}
            </p>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
