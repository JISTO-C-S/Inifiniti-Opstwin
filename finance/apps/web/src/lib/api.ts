export interface AuthUser {
  id: string;
  email: string;
  fullName: string;
  role: string;
  tenantId: string;
  tenantName: string;
  defaultCurrency: string;
}

let workspace: string | undefined;
export function setWorkspace(id: string) {
  workspace = id;
}

export async function apiFetch<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body) headers.set('Content-Type', 'application/json');
  if (options.method && options.method !== 'GET') headers.set('X-OpsTwin-Request', '1');
  if (workspace) headers.set('X-Workspace-ID', workspace);

  const response = await fetch('/api/operations' + path, { ...options, headers, cache: 'no-store' });
  if (response.status === 401) window.top?.location.replace('/');
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const message = Array.isArray(error.message) ? error.message.join(', ') : error.message || error.detail;
    throw new Error(message || 'Request failed (' + response.status + ')');
  }
  if (response.status === 204) return undefined as T;
  if (response.headers.get('content-type')?.includes('text/csv')) return (await response.text()) as T;
  return response.json();
}
