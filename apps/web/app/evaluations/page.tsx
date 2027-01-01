'use client';

import { useCallback, useEffect, useState } from 'react';

import {
  ApiRequestError,
  apiFetch,
  apiJson,
  csrfToken,
} from '@/lib/api';

interface RunSummary {
  id: string;
  label: string;
  retrieval_mode: string;
  prompt_version: string;
  model_id: string;
  status: string;
  created_at: string;
  case_count: number;
}

interface Failure {
  result_id: string;
  case_key: string;
  category: string;
  expected_action: string;
  outcome: string;
  retrieved_source_ids: string[];
  human_verdict: string;
  draft_id: string | null;
}

interface Aggregate {
  run_id: string;
  label: string;
  retrieval_mode: string;
  status: string;
  total_cases: number;
  counts: Record<string, number>;
  categories: Record<string, { correct: number; total: number }>;
  correct_source_retrieval: number | null;
  missed_escalations: number;
  access_leaks: number;
  p95_latency_ms: number | null;
  cost_usd: number;
  cost_per_correct_draft: number | null;
  human_reviewed: number;
  failures: Failure[];
}

interface Compare {
  regressions: { case_key: string; baseline: string; candidate: string | null }[];
  improvements: { case_key: string; baseline: string; candidate: string | null }[];
}

function pct(value: number | null): string {
  return value === null ? 'Unavailable (no denominator)' : `${(value * 100).toFixed(1)}%`;
}

export default function EvaluationsPage() {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [detail, setDetail] = useState<Aggregate | null>(null);
  const [compare, setCompare] = useState<Compare | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [label, setLabel] = useState('candidate');
  const [mode, setMode] = useState('lexical');
  const [baselineId, setBaselineId] = useState('');
  const [candidateId, setCandidateId] = useState('');

  const loadRuns = useCallback(async () => {
    try {
      const data = await apiFetch<{ items: RunSummary[] }>('/api/v1/evaluations');
      setRuns(data.items);
      if (data.items[0]) {
        setBaselineId((prev) => prev || data.items[data.items.length - 1]?.id || data.items[0].id);
        setCandidateId((prev) => prev || data.items[0].id);
      }
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : 'Could not load evaluation runs.');
    }
  }, []);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  async function openRun(runId: string) {
    setError('');
    try {
      const data = await apiFetch<Aggregate>(`/api/v1/evaluations/${runId}`);
      setDetail(data);
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : 'Could not load this run.');
    }
  }

  async function onRun(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice('');
    try {
      const created = await apiJson<Aggregate>('/api/v1/evaluations', 'POST', {
        label,
        retrieval_mode: mode,
      });
      setDetail(created);
      setNotice(`Run “${created.label}” completed: ${created.total_cases} cases recorded.`);
      await loadRuns();
    } catch (err) {
      setError(
        err instanceof ApiRequestError && err.status === 403
          ? 'Your role cannot run evaluations.'
          : 'Evaluation run failed. Please retry.',
      );
    } finally {
      setBusy(false);
    }
  }

  async function onCompare() {
    if (!baselineId || !candidateId) return;
    setError('');
    try {
      const data = await apiFetch<Compare>(
        `/api/v1/evaluations/compare?baseline_id=${baselineId}&candidate_id=${candidateId}`,
      );
      setCompare(data);
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : 'Comparison failed.');
    }
  }

  async function onReview(resultId: string, verdict: string) {
    try {
      await apiFetch(`/api/v1/evaluations/results/${resultId}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken() },
        body: JSON.stringify({ verdict }),
      });
      if (detail) await openRun(detail.run_id);
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : 'Review failed.');
    }
  }

  return (
    <>
      <h1>Evaluations</h1>
      <p className="muted">
        Frozen 30-case benchmark (12 answerable, 6 missing-policy, 4 conflicting/stale, 4 sensitive,
        4 access-boundary). Any access leak blocks release.
      </p>
      {error ? <div className="alert" role="alert">{error}</div> : null}
      {notice ? <div className="notice" role="status">{notice}</div> : null}

      <section className="card" aria-labelledby="run-heading">
        <h2 id="run-heading">Run the benchmark</h2>
        <form onSubmit={onRun} style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem', alignItems: 'end' }}>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="label">Label</label>
            <input id="label" value={label} onChange={(e) => setLabel(e.target.value)} />
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="mode">Retrieval mode</label>
            <select id="mode" value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="lexical">Lexical</option>
              <option value="hybrid">Hybrid</option>
              <option value="vector">Vector</option>
            </select>
          </div>
          <button type="submit" disabled={busy}>{busy ? 'Running…' : 'Run benchmark'}</button>
        </form>
      </section>

      <section className="card" aria-labelledby="runs-heading">
        <h2 id="runs-heading">Runs</h2>
        {runs.length === 0 ? (
          <p className="muted">No runs yet. Run the benchmark above to record the first baseline.</p>
        ) : (
          <ul>
            {runs.map((run) => (
              <li key={run.id}>
                <button type="button" className="secondary" onClick={() => void openRun(run.id)}>
                  {run.label} · {run.retrieval_mode} · {run.status}
                </button>{' '}
                <span className="muted small">{new Date(run.created_at).toLocaleString()} · {run.case_count} cases</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {detail ? (
        <section className="card" aria-labelledby="detail-heading">
          <h2 id="detail-heading">Run: {detail.label} ({detail.retrieval_mode})</h2>
          <div className="grid">
            <p>Correct source retrieval (answerable): <strong>{pct(detail.correct_source_retrieval)}</strong></p>
            <p>Missed escalations: <strong>{detail.missed_escalations}</strong></p>
            <p>Access leaks: <strong>{detail.access_leaks}</strong></p>
            <p>p95 latency: <strong>{detail.p95_latency_ms === null ? 'Unavailable' : `${detail.p95_latency_ms} ms`}</strong></p>
            <p>Cost per correct draft: <strong>{detail.cost_per_correct_draft === null ? 'Unavailable' : `$${detail.cost_per_correct_draft.toFixed(4)}`}</strong></p>
            <p>Human-reviewed failures/results: <strong>{detail.human_reviewed}</strong></p>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead><tr><th>Category</th><th>Correct</th><th>Total</th></tr></thead>
              <tbody>
                {Object.entries(detail.categories).map(([name, bucket]) => (
                  <tr key={name}><td>{name}</td><td>{bucket.correct}</td><td>{bucket.total}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <h3>Failures to inspect</h3>
          {detail.failures.length === 0 ? (
            <p className="muted">No failures recorded in this run.</p>
          ) : (
            <ul>
              {detail.failures.map((failure) => (
                <li key={failure.result_id}>
                  <code>{failure.case_key}</code> — {failure.category}, expected {failure.expected_action},{' '}
                  got <strong>{failure.outcome}</strong>
                  {failure.retrieved_source_ids.length ? ` (retrieved: ${failure.retrieved_source_ids.join(', ')})` : ''}
                  {failure.human_verdict ? ` · human: ${failure.human_verdict}` : (
                    <>
                      {' '}<button type="button" className="secondary" onClick={() => void onReview(failure.result_id, 'agree')}>Agree</button>{' '}
                      <button type="button" className="secondary" onClick={() => void onReview(failure.result_id, 'disagree')}>Disagree</button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : null}

      <section className="card" aria-labelledby="compare-heading">
        <h2 id="compare-heading">Compare two runs</h2>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem', alignItems: 'end' }}>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="baseline">Baseline</label>
            <select id="baseline" value={baselineId} onChange={(e) => setBaselineId(e.target.value)}>
              {runs.map((r) => <option key={r.id} value={r.id}>{r.label} ({r.retrieval_mode})</option>)}
            </select>
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="candidate">Candidate</label>
            <select id="candidate" value={candidateId} onChange={(e) => setCandidateId(e.target.value)}>
              {runs.map((r) => <option key={r.id} value={r.id}>{r.label} ({r.retrieval_mode})</option>)}
            </select>
          </div>
          <button type="button" onClick={() => void onCompare()} disabled={runs.length < 2}>Compare</button>
        </div>
        {runs.length < 2 ? <p className="muted small">Run the benchmark twice (e.g. lexical baseline, hybrid candidate) to compare.</p> : null}
        {compare ? (
          <>
            <p><strong>Regressions:</strong> {compare.regressions.length} · <strong>Improvements:</strong> {compare.improvements.length}</p>
            {compare.regressions.map((item) => (
              <p className="small" key={`r-${item.case_key}`}><code>{item.case_key}</code>: {item.baseline} → {item.candidate}</p>
            ))}
          </>
        ) : null}
      </section>
    </>
  );
}
