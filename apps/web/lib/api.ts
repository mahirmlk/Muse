// Same-origin API client. Browser calls /api/v1/*; Next proxies to the API.

export interface ApiErrorBody {
  code?: string;
  message?: string;
  request_id?: string;
  fields?: Record<string, string[] | string>;
}

export class ApiRequestError extends Error {
  status: number;
  code: string;
  requestId: string;
  constructor(status: number, body: ApiErrorBody, fallback: string) {
    super(body.message || fallback);
    this.status = status;
    this.code = body.code ?? 'request_failed';
    this.requestId = body.request_id ?? '';
  }
}

export function errorMessage(body: ApiErrorBody, fallback: string): string {
  if (body.fields) {
    const first = Object.values(body.fields)[0];
    const text = Array.isArray(first) ? first[0] : first;
    if (text) return text;
  }
  return body.message || fallback;
}

export function buildQuery(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `?${query}` : '';
}

// Job statuses come from the worker outbox (pending|claimed|done|failed).
// The Zendesk panel previously polled for 'succeeded', which the API never
// returns, so a finished sync always looked still-queued.
export function isJobDone(status: string): boolean {
  return status === 'done' || status === 'succeeded';
}

export function isJobFailed(status: string): boolean {
  return status === 'failed' || status === 'cancelled';
}

export function csrfToken(): string {
  if (typeof document === 'undefined') return '';
  const match = document.cookie.match(/(?:^|;\s*)muse_csrf=([^;]*)/);
  if (!match) return '';
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1]; // malformed %-escapes: use the raw cookie value
  }
}

async function parseBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return {};
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return {};
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { credentials: 'include', ...init });
  } catch {
    throw new ApiRequestError(0, { code: 'network_error' }, 'Cannot reach the server. Check that the API is running, then retry.');
  }
  const body = await parseBody(response);
  if (!response.ok) {
    const errorBody = (body ?? {}) as ApiErrorBody;
    throw new ApiRequestError(response.status, errorBody, errorMessage(errorBody, 'Request failed.'));
  }
  return body as T;
}

export async function apiJson<T>(path: string, method: string, payload?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (method !== 'GET') {
    const token = csrfToken();
    if (token) headers['X-CSRF-Token'] = token;
  }
  if (payload !== undefined) headers['Content-Type'] = 'application/json';
  return apiFetch<T>(path, {
    method,
    headers,
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
}

export interface TicketSummary {
  id: string;
  external_id: string;
  topic: string;
  urgency: string;
  locale: string;
  review_status: string;
  revision: number;
  subject: string;
  body: string | null;
  preview: string;
  group_ids: string[];
  received_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ArticleVersionSummary {
  id: string;
  version_no: number;
  status: string;
  checksum: string;
  group_ids: string[];
  valid_from: string | null;
  valid_to: string | null;
  body: string | null;
  index_status: string;
  chunk_count: number;
  created_at: string;
}

export interface ArticleSummary {
  id: string;
  source_id: string;
  title: string;
  locale: string;
  status: string;
  current_version_id: string | null;
  revision: number;
  group_ids: string[];
  valid_from: string | null;
  valid_to: string | null;
  checksum: string | null;
  updated_at: string;
  versions: ArticleVersionSummary[];
}

export interface RetrievalRun {
  id: string;
  ticket_id: string;
  ticket_version_id: string;
  mode: string;
  locale: string;
  created_at: string;
  conflicting: boolean;
  evidence: {
    chunk_id: string;
    anchor: string;
    rank: number;
    score: number;
    channel: string;
    source_id: string;
    title: string;
    version_no: number;
    valid_from: string | null;
    valid_to: string | null;
    text: string;
  }[];
}

export interface DraftSummary {
  id: string;
  ticket_id: string;
  ticket_version_id: string;
  retrieval_run_id: string | null;
  status: string;
  decision: string;
  topic: string;
  reply: string | null;
  text: string | null;
  approved_revision: number | null;
  can_copy: boolean;
  decisions: {
    id: string;
    action: string;
    actor_id: string | null;
    revision_before: number;
    revision_after: number;
    reason_code: string;
    note: string;
    created_at: string;
  }[];
  claims: { text: string; chunk_ids: string[] }[];
  reason_code: string;
  reason: string;
  stale: boolean;
  evidence: { anchor: string; text: string; source_id: string }[];
  fixture_label: boolean;
  model: string;
  provider: string;
  cost_usd: number;
  latency_ms: number;
  revision: number;
}

export interface SessionPayload {
  user: { id: string; email: string; display_name: string };
  active_workspace_id: string | null;
  workspaces: { id: string; slug: string; name: string; role: string }[];
  csrf_token?: string;
}
