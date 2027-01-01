'use client';

import { useEffect, useState } from 'react';

import { ApiRequestError, apiFetch } from '@/lib/api';

interface Usage {
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  failed_or_blocked: number;
  failure_rate: number | null;
  drafts: number;
  approved_drafts: number;
  p95_latency_ms: number | null;
  cost_per_usable_draft: number | null;
  by_model: {
    provider: string;
    model_id: string;
    requests: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number;
  }[];
  daily_budget_usd: string;
}

function showRate(value: number | null): string {
  return value === null ? 'Unavailable (no denominator)' : `${(value * 100).toFixed(1)}%`;
}

export default function UsagePage() {
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    apiFetch<Usage>('/api/v1/usage')
      .then((data) => setUsage(data))
      .catch((err: unknown) => {
        setError(
          err instanceof ApiRequestError && err.status === 401
            ? 'You need to sign in to see usage.'
            : 'Could not load usage.',
        );
      })
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <p className="card muted">Loading usage…</p>;

  return (
    <>
      <h1>Usage</h1>
      <p className="muted">Token usage, estimated cost, latency and provider failures. Raw ticket text is never logged here.</p>
      {error ? <div className="alert" role="alert">{error}</div> : null}
      {usage && usage.requests === 0 ? (
        <div className="card">
          <h2>No usage recorded yet</h2>
          <p className="muted">Generate a draft or run a benchmark and usage will appear here. Rates with no denominator show as unavailable.</p>
        </div>
      ) : null}
      {usage ? (
        <>
          <div className="grid">
            <section className="card"><h2>Requests</h2><p><strong>{usage.requests}</strong> recorded ({usage.failed_or_blocked} failed/blocked)</p><p className="muted small">Failure rate: {showRate(usage.failure_rate)}</p></section>
            <section className="card"><h2>Estimated cost</h2><p><strong>${usage.cost_usd.toFixed(4)}</strong> so far</p><p className="muted small">Daily budget cap: ${usage.daily_budget_usd} (zero disables paid calls)</p></section>
            <section className="card"><h2>Tokens</h2><p>{usage.input_tokens.toLocaleString()} in · {usage.output_tokens.toLocaleString()} out</p></section>
            <section className="card"><h2>Latency</h2><p>p95 draft latency: <strong>{usage.p95_latency_ms === null ? 'Unavailable' : `${usage.p95_latency_ms} ms`}</strong></p></section>
            <section className="card"><h2>Usable drafts</h2><p>{usage.approved_drafts} approved of {usage.drafts} drafts</p><p className="muted small">Cost per usable draft: {usage.cost_per_usable_draft === null ? 'Unavailable (none approved yet)' : `$${usage.cost_per_usable_draft.toFixed(4)}`}</p></section>
          </div>
          <section className="card" aria-labelledby="by-model-heading">
            <h2 id="by-model-heading">By provider and model</h2>
            {usage.by_model.length === 0 ? (
              <p className="muted">No model usage yet.</p>
            ) : (
              <div style={{ overflowX: 'auto' }}>
                <table>
                  <thead><tr><th>Provider</th><th>Model</th><th>Requests</th><th>Tokens in</th><th>Tokens out</th><th>Cost</th></tr></thead>
                  <tbody>
                    {usage.by_model.map((row) => (
                      <tr key={`${row.provider}:${row.model_id}`}>
                        <td>{row.provider}</td><td>{row.model_id}</td><td>{row.requests}</td>
                        <td>{row.input_tokens.toLocaleString()}</td><td>{row.output_tokens.toLocaleString()}</td>
                        <td>${row.cost_usd.toFixed(4)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </>
  );
}
