import Link from 'next/link';
import { cookies } from 'next/headers';

import ZendeskPanel from '@/components/zendesk-panel';

import type { SessionPayload } from '@/lib/api';

export const dynamic = 'force-dynamic';

const apiOrigin = process.env.API_ORIGIN ?? 'http://localhost:8000';

async function fetchHealth(): Promise<'ready' | 'not-ready' | 'unreachable'> {
  try {
    const response = await fetch(`${apiOrigin}/health/ready`, { cache: 'no-store' });
    return response.ok ? 'ready' : 'not-ready';
  } catch {
    return 'unreachable';
  }
}

async function fetchMode(): Promise<string | null> {
  try {
    const response = await fetch(`${apiOrigin}/health/live`, { cache: 'no-store' });
    if (!response.ok) return null;
    const body = (await response.json()) as { integration_mode?: unknown };
    return typeof body.integration_mode === 'string' ? body.integration_mode : null;
  } catch {
    return null;
  }
}

interface SystemStatus {
  app_env: string;
  integration_mode: string;
  retrieval_mode: string;
  prompt_version: string;
  ai_drafts_enabled: boolean;
  paid_ai_enabled: boolean;
  daily_model_budget_usd: string;
  missing_connected_config: string[];
  connected: boolean;
  allow_external_writes: boolean;
  fixture_label_required: boolean;
}

async function fetchSystemStatus(sessionCookie: string | undefined): Promise<SystemStatus | null> {
  if (!sessionCookie) return null;
  try {
    const response = await fetch(`${apiOrigin}/api/v1/system/status`, {
      cache: 'no-store',
      headers: { cookie: `muse_session=${sessionCookie}` },
    });
    if (!response.ok) return null;
    return (await response.json()) as SystemStatus;
  } catch {
    return null;
  }
}

async function fetchSession(sessionCookie: string | undefined): Promise<SessionPayload | null> {
  if (!sessionCookie) return null;
  try {
    const response = await fetch(`${apiOrigin}/api/v1/auth/me`, {
      cache: 'no-store',
      headers: { cookie: `muse_session=${sessionCookie}` },
    });
    if (!response.ok) return null;
    return (await response.json()) as SessionPayload;
  } catch {
    return null;
  }
}

export default async function HomePage() {
  const cookieStore = await cookies();
  const sessionCookie = cookieStore.get('muse_session')?.value;
  const [health, session, mode, systemStatus] = await Promise.all([
    fetchHealth(),
    fetchSession(sessionCookie),
    fetchMode(),
    fetchSystemStatus(sessionCookie),
  ]);
  const activeRole =
    session?.workspaces.find((w) => w.id === session.active_workspace_id)?.role ?? null;
  const modeNote =
    mode === 'fixture'
      ? 'Fixture mode uses synthetic records only; no vendor calls are made.'
      : mode === 'sandbox'
        ? 'Sandbox mode: vendor calls stay on test endpoints.'
        : mode === 'live'
          ? 'Live mode: only the approved workspace connection is used.'
          : 'API mode unknown — check that the API is running.';
  const healthPill =
    health === 'ready'
      ? <span className="pill pill-ok">API ready</span>
      : health === 'not-ready'
        ? <span className="pill pill-bad">API not ready</span>
        : <span className="pill pill-warn">API unreachable</span>;

  return (
    <>
      <h1>Support drafts with evidence you can inspect</h1>
      <p>
        Muse helps a support agent draft an answer from approved company policies, check every
        citation, and escalate when judgement is needed. <strong>Muse never sends customer replies</strong> —
        a person copies an approved draft manually.
      </p>

      <div className="card" role="status" aria-label="System status">
        <p>{healthPill} <span className="muted small">{modeNote}</span></p>
        {session ? (
          <>
            <p>Signed in as <strong>{session.user.email}</strong>.</p>
            <p className="muted">
              Workspaces: {session.workspaces.map((w) => `${w.name} (${w.role})`).join(', ') || 'none'}
            </p>
            {systemStatus ? (
              <p className="muted small">
                Environment {systemStatus.app_env} · mode {systemStatus.integration_mode} · retrieval{' '}
                {systemStatus.retrieval_mode} · prompt {systemStatus.prompt_version}
                <br />
                AI drafts {systemStatus.ai_drafts_enabled ? 'enabled' : 'disabled'} · paid calls{' '}
                {systemStatus.paid_ai_enabled ? 'enabled' : 'disabled'} · daily budget $
                {systemStatus.daily_model_budget_usd}/day · external writes{' '}
                {systemStatus.allow_external_writes ? 'allowed' : 'disabled'}
                {systemStatus.missing_connected_config.length > 0 ? (
                  <>
                    <br />
                    Missing configuration: {systemStatus.missing_connected_config.join(', ')}
                  </>
                ) : null}
              </p>
            ) : (
              <p className="muted small">System status unavailable.</p>
            )}
          </>
        ) : (
          <p>
            You are not signed in.{' '}
            <Link href="/login">Sign in</Link> with your workspace account.
          </p>
        )}
      </div>

      {session ? <ZendeskPanel role={activeRole} /> : null}

      <div className="grid">
        <section className="card" aria-labelledby="workflow-heading">
          <h2 id="workflow-heading">Try the workflow</h2>
          <ol>
            <li>Sign in and pick your workspace in the header.</li>
            <li>Sync tickets from Zendesk above, or open one from the <Link href="/inbox">Inbox</Link>.</li>
            <li>Open the ticket, run retrieval, and inspect every citation.</li>
            <li>Draft an answer, review it side by side with the evidence, then approve.</li>
            <li>Copy the approved text yourself — Muse never sends replies.</li>
            {mode === 'fixture' ? (
              <li>Local demo only: <code>uv run python -m app.cli seed-demo</code> seeds two synthetic workspaces.</li>
            ) : null}
          </ol>
          <p className="muted small">Retiring a policy in Knowledge immediately blocks copying drafts that relied on it.</p>
        </section>

        <section className="card" aria-labelledby="start-heading">
          <h2 id="start-heading">Run locally</h2>
          <pre>{`cp .env.example .env   # set three distinct secrets
docker compose up -d --wait db redis
docker compose run --rm migrate
docker compose up -d --wait api worker scheduler web
docker compose exec api python -m app.cli seed-demo`}</pre>
          <p className="muted small">Then open this page in your browser. Without Docker, run the API with <code>uv run uvicorn app.main:app --port 8000</code> and the web app with <code>pnpm dev</code>.</p>
        </section>
      </div>
    </>
  );
}
