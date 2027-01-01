import type { Metadata } from 'next';
import Link from 'next/link';
import { cookies } from 'next/headers';
import type { ReactNode } from 'react';

import LogoutButton from '@/components/logout-button';
import WorkspaceSwitcher from '@/components/workspace-switcher';

import './globals.css';

export const metadata: Metadata = {
  title: 'Muse — evidence-based support drafting',
  description: 'Draft support answers from approved policies, inspect evidence, escalate for human judgement. Muse never sends customer replies.',
};

const apiOrigin = process.env.API_ORIGIN ?? 'http://localhost:8000';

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

export default async function RootLayout({ children }: { children: ReactNode }) {
  const [mode, cookieStore] = await Promise.all([fetchMode(), cookies()]);
  const signedIn = Boolean(cookieStore.get('muse_session')?.value);
  const modePill =
    mode === 'fixture' ? (
      <span className="brand-fixture" title="Synthetic demo data only">Demo data</span>
    ) : mode === 'sandbox' ? (
      <span className="brand-fixture" title="Sandbox provider endpoints">Sandbox</span>
    ) : mode === 'live' ? (
      <span className="brand-fixture" title="Live provider connection">Live</span>
    ) : null;

  return (
    <html lang="en">
      <body>
        <header className="site-header">
          <div className="site-header-inner">
            <div>
              <Link className="brand" href="/">Muse</Link>
              {modePill}
            </div>
            <nav className="main-nav" aria-label="Primary">
              <Link href="/">Home</Link>
              <Link href="/inbox">Inbox</Link>
              <Link href="/knowledge">Knowledge</Link>
              <Link href="/review">Review</Link>
              <Link href="/evaluations">Evaluations</Link>
              <Link href="/usage">Usage</Link>
              {signedIn ? null : <Link href="/login">Sign in</Link>}
            </nav>
            {signedIn ? (
              <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
                <WorkspaceSwitcher />
                <LogoutButton />
              </div>
            ) : null}
          </div>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
