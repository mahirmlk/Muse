'use client';

import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useRef, useState } from 'react';

import { ApiRequestError, apiFetch, apiJson } from '@/lib/api';

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const magicAttempted = useRef(false);

  useEffect(() => {
    const token = searchParams.get('token');
    if (!token || magicAttempted.current) return;
    magicAttempted.current = true;
    setBusy(true);
    apiFetch('/api/v1/auth/magic', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    })
      .then(() => router.replace('/'))
      .catch((err: unknown) => {
        setError(err instanceof ApiRequestError ? err.message : 'This sign-in link is invalid or expired.');
        setBusy(false);
      });
  }, [router, searchParams]);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      await apiJson('/api/v1/auth/login', 'POST', { email, password });
      router.push('/');
      router.refresh();
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : 'Sign-in failed. Please retry.');
      setBusy(false);
    }
  }

  return (
    <div className="card" style={{ maxWidth: 440 }}>
      <h1>Sign in</h1>
      <p className="muted">Use a seeded demo account, for example <code>owner@northwind.demo</code>. Signup is disabled on this deployment.</p>
      {error ? (
        <div className="alert" role="alert">{error}</div>
      ) : null}
      <form onSubmit={onSubmit}>
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" name="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" name="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        <button type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<p className="muted">Loading sign-in…</p>}>
      <LoginForm />
    </Suspense>
  );
}
