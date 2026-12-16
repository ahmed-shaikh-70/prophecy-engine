import type { AuthSessionStatus } from '../types/prophecy';

export type AuthRequiredListener = (detail?: string) => void;

const authRequiredListeners = new Set<AuthRequiredListener>();

export function onAuthRequired(listener: AuthRequiredListener): () => void {
  authRequiredListeners.add(listener);
  return () => {
    authRequiredListeners.delete(listener);
  };
}

export function notifyAuthRequired(detail?: string): void {
  for (const listener of authRequiredListeners) {
    try {
      listener(detail);
    } catch {
      // Ignore subscriber errors so auth signaling never breaks callers
    }
  }
}

function resolveRequestUrl(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input;
  if (input instanceof URL) return input.toString();
  return input.url;
}

function isAuthLifecycleUrl(url: string): boolean {
  return (
    url.includes('/api/v1/auth/login') ||
    url.includes('/api/v1/auth/session') ||
    url.includes('/api/v1/auth/logout')
  );
}

/**
 * Shared API fetch wrapper sending HttpOnly session cookies (`credentials: 'include'`)
 * and notifying subscribers whenever a protected endpoint responds with HTTP 401.
 */
export async function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const response = await fetch(input, {
    ...init,
    credentials: 'include',
  });

  if (response.status === 401 && !isAuthLifecycleUrl(resolveRequestUrl(input))) {
    notifyAuthRequired('Session authentication is required to access this endpoint.');
  }

  return response;
}

function pickErrorString(value: unknown): string | undefined {
  if (typeof value === 'string' && value.trim()) {
    return value.trim();
  }
  if (Array.isArray(value) && value.length > 0) {
    const messages = value
      .map((item) => {
        if (typeof item === 'string') return item.trim();
        if (item && typeof item === 'object' && 'msg' in item) {
          return String((item as { msg: unknown }).msg).trim();
        }
        return '';
      })
      .filter(Boolean);
    if (messages.length > 0) {
      return messages.join('; ');
    }
  }
  return undefined;
}

export async function extractApiError(response: Response, fallback: string): Promise<string> {
  try {
    const source = typeof response.clone === 'function' ? response.clone() : response;
    const body = (await source.json()) as {
      error?: unknown;
      detail?: unknown;
      message?: unknown;
    } | null;

    if (body && typeof body === 'object') {
      return (
        pickErrorString(body.error) ||
        pickErrorString(body.detail) ||
        pickErrorString(body.message) ||
        fallback
      );
    }
  } catch {
    // Ignore JSON parse failures on non-JSON error responses
  }
  return fallback;
}

export async function getAuthSession(): Promise<AuthSessionStatus> {
  try {
    const response = await apiFetch('/api/v1/auth/session', { method: 'GET' });
    if (response.status === 503) {
      return { authenticated: false, authRequired: true, misconfigured: true };
    }
    if (!response.ok) {
      return { authenticated: false, authRequired: false };
    }
    const data = (await response.json()) as Partial<AuthSessionStatus> | null;
    return {
      authenticated: Boolean(data?.authenticated),
      authRequired: Boolean(data?.authRequired),
      misconfigured: Boolean(data?.misconfigured),
    };
  } catch {
    return { authenticated: false, authRequired: false };
  }
}

export async function loginWithToken(token: string): Promise<AuthSessionStatus> {
  const response = await apiFetch('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token }),
  });

  if (!response.ok) {
    const fallback =
      response.status === 503
        ? 'Server authentication is required but API_AUTH_TOKEN is not configured.'
        : response.status === 401
          ? 'Invalid API authentication token.'
          : `Authentication failed (${response.status})`;
    const msg = await extractApiError(response, fallback);
    throw new Error(msg);
  }

  const data = (await response.json()) as Partial<AuthSessionStatus> | null;
  return {
    authenticated: Boolean(data?.authenticated ?? true),
    authRequired: Boolean(data?.authRequired ?? true),
    misconfigured: Boolean(data?.misconfigured),
  };
}

export async function logoutSession(): Promise<void> {
  const response = await apiFetch('/api/v1/auth/logout', { method: 'POST' });
  if (!response.ok) {
    const msg = await extractApiError(response, `Sign out failed (${response.status})`);
    throw new Error(msg);
  }
}
