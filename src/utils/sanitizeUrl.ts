/**
 * Sanitizes an external URL so only valid http: or https: URLs are allowed in href attributes.
 * Rejects javascript:, data:, vbscript:, file:, protocol-relative, and malformed URLs.
 */
export function sanitizeHttpUrl(url?: string | null): string | undefined {
  if (!url) return undefined;
  const trimmed = url.trim();
  if (!trimmed) return undefined;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href;
    }
    return undefined;
  } catch {
    return undefined;
  }
}

/**
 * Returns true if the supplied value parses as an http: or https: URL.
 */
export function isSafeHttpUrl(url?: string | null): boolean {
  return sanitizeHttpUrl(url) !== undefined;
}
