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

export function csrfToken(): string {
  if (typeof document === 'undefined') return '';
  const match = document.cookie.match(/(?:^|;\s*)muse_csrf=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : '';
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

export interface SessionPayload {
  user: { id: string; email: string; display_name: string };
  active_workspace_id: string | null;
  workspaces: { id: string; slug: string; name: string; role: string }[];
  csrf_token?: string;
}
