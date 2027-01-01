import type { Metadata } from 'next';
import Link from 'next/link';
import type { ReactNode } from 'react';

import './globals.css';

export const metadata: Metadata = {
  title: 'Muse — evidence-based support drafting',
  description: 'Draft support answers from approved policies, inspect evidence, escalate for human judgement. Muse never sends customer replies.',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="site-header">
          <div className="site-header-inner">
            <div>
              <Link className="brand" href="/">Muse</Link>
              <span className="brand-fixture" title="Synthetic demo data only">Demo data</span>
            </div>
            <nav className="main-nav" aria-label="Primary">
              <Link href="/">Home</Link>
              <span className="is-disabled" title="Arrives in Phase 1">Inbox</span>
              <span className="is-disabled" title="Arrives in Phase 1">Knowledge</span>
              <span className="is-disabled" title="Arrives in Phase 4">Review</span>
              <span className="is-disabled" title="Arrives in Phase 5">Evaluations</span>
              <span className="is-disabled" title="Arrives in Phase 5">Usage</span>
              <Link href="/login">Sign in</Link>
            </nav>
          </div>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
