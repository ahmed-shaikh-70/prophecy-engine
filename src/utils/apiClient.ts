/**
 * Shared API fetch wrapper injecting X-API-Key when VITE_API_AUTH_TOKEN is configured,
 * and structured error extractor surfacing FastAPI detail/error/message fields.
 */
export function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const token = (
    (import.meta as unknown as { env?: Record<string, string | undefined> }).env
      ?.VITE_API_AUTH_TOKEN || ''
  ).trim();

  if (!token) {
    return fetch(input, init);
  }

  const headers = new Headers(
    init?.headers ?? (input instanceof Request ? input.headers : undefined)
  );
  if (!headers.has('X-API-Key')) {
    headers.set('X-API-Key', token);
  }

  return fetch(input, { ...init, headers });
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
    const body = (await response.json()) as {
      detail?: unknown;
      error?: unknown;
      message?: unknown;
    } | null;

    if (body && typeof body === 'object') {
      return (
        pickErrorString(body.detail) ||
        pickErrorString(body.error) ||
        pickErrorString(body.message) ||
        fallback
      );
    }
  } catch {
    // Ignore JSON parse failures on non-JSON error responses
  }
  return fallback;
}
