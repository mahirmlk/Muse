import Link from 'next/link';
import { cookies } from 'next/headers';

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

async function fetchSession(): Promise<SessionPayload | null> {
  const cookieStore = await cookies();
  const sessionCookie = cookieStore.get('muse_session')?.value;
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
  const [health, session] = await Promise.all([fetchHealth(), fetchSession()]);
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
        <p>{healthPill} <span className="muted small">Fixture mode uses synthetic records only; no vendor calls are made.</span></p>
        {session ? (
          <>
            <p>Signed in as <strong>{session.user.email}</strong>.</p>
            <p className="muted">
              Workspaces: {session.workspaces.map((w) => `${w.name} (${w.role})`).join(', ') || 'none'}
            </p>
          </>
        ) : (
          <p>
            You are not signed in.{' '}
            <Link href="/login">Sign in</Link> with a seeded demo account, or seed one first
            (below).
          </p>
        )}
      </div>

      <div className="grid">
        <section className="card" aria-labelledby="demo-heading">
          <h2 id="demo-heading">Try the demo</h2>
          <ol>
            <li>Seed two isolated demo workspaces: <code>uv run python -m app.cli seed-demo</code></li>
            <li>Sign in as <code>owner@northwind.demo</code> (password in the seed output).</li>
            <li>Ask about a shipping window, open its citation, then try a refund exception and watch it escalate.</li>
            <li>Retire that policy and confirm the old draft can no longer be copied.</li>
          </ol>
          <p className="muted small">Demo steps build up across Phases 1–4; this shell proves sign-in and workspace isolation first.</p>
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
