'use client';

import { useCallback, useEffect, useState } from 'react';

import {
  ApiRequestError,
  apiFetch,
  apiJson,
  csrfToken,
  type ArticleSummary,
} from '@/lib/api';

interface ArticleList {
  items: ArticleSummary[];
  next_cursor: string | null;
}

function friendlyError(err: unknown, fallback: string): string {
  if (err instanceof ApiRequestError && err.status === 401) return 'You need to sign in to use Knowledge.';
  if (err instanceof ApiRequestError && err.status === 403) return 'Your role cannot do that here. Editors and operators manage articles.';
  return err instanceof ApiRequestError ? err.message : fallback;
}

export default function KnowledgePage() {
  const [articles, setArticles] = useState<ArticleSummary[] | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({
    source_id: '',
    title: '',
    groups: 'support',
    valid_from: '',
    valid_to: '',
    body: '',
  });

  const load = useCallback(async () => {
    try {
      const data = await apiFetch<ArticleList>('/api/v1/articles');
      setArticles(data.items);
      setError('');
    } catch (err) {
      setArticles(null);
      setError(friendlyError(err, 'Could not load articles.'));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function onCreate(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice('');
    try {
      await apiJson('/api/v1/articles', 'POST', {
        source_id: form.source_id,
        title: form.title,
        locale: 'en',
        body: form.body,
        group_ids: form.groups.split(',').map((g) => g.trim()).filter(Boolean),
        valid_from: form.valid_from ? new Date(`${form.valid_from}T00:00:00Z`).toISOString() : undefined,
        valid_to: form.valid_to ? new Date(`${form.valid_to}T00:00:00Z`).toISOString() : undefined,
      });
      setNotice('Draft saved. Publish it below when the text is approved.');
      setForm({ source_id: '', title: '', groups: 'support', valid_from: '', valid_to: '', body: '' });
      await load();
    } catch (err) {
      setError(friendlyError(err, 'Could not save the article.'));
    } finally {
      setBusy(false);
    }
  }

  async function onRetire(article: ArticleSummary) {
    setBusy(true);
    setNotice('');
    try {
      await apiFetch(`/api/v1/articles/${article.id}/retire`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken(), 'If-Match': String(article.revision) },
      });
      setNotice(`Retired ${article.source_id}. Its text no longer supports new drafts.`);
      await load();
    } catch (err) {
      setError(friendlyError(err, 'Could not retire the article. Reload and retry.'));
    } finally {
      setBusy(false);
    }
  }

  async function onPublish(article: ArticleSummary, versionId: string) {
    setBusy(true);
    setNotice('');
    try {
      await apiFetch(`/api/v1/articles/${article.id}/publish`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken(), 'If-Match': String(article.revision) },
        body: JSON.stringify({ version_id: versionId }),
      });
      setNotice(`Published ${article.source_id}.`);
      await load();
    } catch (err) {
      setError(friendlyError(err, 'Could not publish. The article may have changed — reload and retry.'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Knowledge</h1>
      <p className="muted">Approved policies only. Drafts must be published by an editor before they can support answers.</p>
      {error ? <div className="alert" role="alert">{error}</div> : null}
      {notice ? <div className="notice" role="status">{notice}</div> : null}

      <section className="card" aria-labelledby="create-heading">
        <h2 id="create-heading">New draft version</h2>
        <form onSubmit={onCreate}>
          <div className="grid">
            <div className="field">
              <label htmlFor="source_id">Source ID</label>
              <input id="source_id" required value={form.source_id} onChange={(e) => setForm({ ...form, source_id: e.target.value })} placeholder="shipping-window" />
            </div>
            <div className="field">
              <label htmlFor="title">Title</label>
              <input id="title" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="groups">Access groups (comma-separated)</label>
              <input id="groups" value={form.groups} onChange={(e) => setForm({ ...form, groups: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="valid_from">Valid from</label>
              <input id="valid_from" type="date" value={form.valid_from} onChange={(e) => setForm({ ...form, valid_from: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="valid_to">Valid to</label>
              <input id="valid_to" type="date" value={form.valid_to} onChange={(e) => setForm({ ...form, valid_to: e.target.value })} />
            </div>
          </div>
          <div className="field">
            <label htmlFor="body">Policy text (Markdown or plain text)</label>
            <textarea id="body" required rows={6} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
          </div>
          <button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save draft'}</button>
        </form>
      </section>

      {articles === null && !error ? <p className="card muted">Loading articles…</p> : null}
      {articles !== null && articles.length === 0 ? (
        <div className="card"><h2>No articles yet</h2><p className="muted">Save your first draft above.</p></div>
      ) : null}
      {articles?.map((article) => (
        <article className="card" key={article.id} aria-label={article.title || article.source_id}>
          <h2>{article.title || article.source_id}</h2>
          <p className="muted small">
            <code>{article.source_id}</code> ·{' '}
            <span className={article.status === 'published' ? 'pill pill-ok' : 'pill pill-warn'}>{article.status}</span>{' '}
            groups: {article.group_ids.join(', ') || 'all workspace members'}{' '}
            {article.status !== 'retired' ? (
              <button type="button" className="secondary" disabled={busy} onClick={() => void onRetire(article)}>
                Retire
              </button>
            ) : null}
          </p>
          <ul>
            {article.versions.map((version) => (
              <li key={version.id}>
                v{version.version_no} — {version.status} · indexing: {version.index_status} ({version.chunk_count} paragraphs)
                {version.valid_to ? ` — valid to ${new Date(version.valid_to).toLocaleDateString()}` : ''}
                {version.status === 'draft' ? (
                  <> {' '}<button type="button" className="secondary" disabled={busy} onClick={() => void onPublish(article, version.id)}>Publish v{version.version_no}</button></>
                ) : null}
                {version.body ? <p className="small" style={{ whiteSpace: 'pre-wrap' }}>{version.body.slice(0, 400)}</p> : null}
              </li>
            ))}
          </ul>
        </article>
      ))}
    </>
  );
}
