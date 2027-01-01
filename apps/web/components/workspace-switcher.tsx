'use client';

import { useEffect, useState } from 'react';

import { apiFetch, apiJson, type SessionPayload } from '@/lib/api';

interface WorkspaceList {
  items: SessionPayload['workspaces'];
  active_workspace_id: string | null;
}

export default function WorkspaceSwitcher() {
  const [data, setData] = useState<WorkspaceList | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    apiFetch<WorkspaceList>('/api/v1/workspaces')
      .then((result) => {
        if (!cancelled) setData(result);
      })
      .catch(() => {
        if (!cancelled) setData(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!data || data.items.length === 0) return null;

  return (
    <label className="small muted">
      Workspace{' '}
      <select
        aria-label="Active workspace"
        value={data.active_workspace_id ?? ''}
        onChange={(event) => {
          setError('');
          void apiJson(`/api/v1/workspaces/${event.target.value}/select`, 'POST')
            .then(() => window.location.reload())
            .catch((err: unknown) => {
              setError(err instanceof Error ? err.message : 'Could not switch workspace.');
            });
        }}
      >
        {data.items.map((workspace) => (
          <option key={workspace.id} value={workspace.id}>
            {workspace.name} ({workspace.role})
          </option>
        ))}
      </select>
      {error ? (
        <span role="alert">
          {' '}
          {error}
        </span>
      ) : null}
    </label>
  );
}
