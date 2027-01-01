'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { apiJson } from '@/lib/api';

export default function LogoutButton() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  async function onLogout() {
    setBusy(true);
    try {
      await apiJson('/api/v1/auth/logout', 'POST');
    } catch {
      // Session may already be gone; returning to the sign-in page is correct either way.
    }
    router.push('/login');
    router.refresh();
  }

  return (
    <button type="button" className="secondary" disabled={busy} onClick={() => void onLogout()}>
      {busy ? 'Signing out…' : 'Sign out'}
    </button>
  );
}
