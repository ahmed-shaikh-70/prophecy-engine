const UNICODE_WORD_RE = /[\p{L}\p{N}]+/gu;
const COMBINING_MARKS_RE = /\p{M}+/gu;

function extractNormalizedTokens(text: string): string[] {
  const cleaned = (text || '')
    .normalize('NFKC')
    .replace(COMBINING_MARKS_RE, '')
    .toLowerCase();
  return cleaned.match(UNICODE_WORD_RE) ?? [];
}

/**
 * Produces a stable, Unicode-aware URL/ID slug from arbitrary text.
 */
export function normalizeSlug(text: string): string {
  return extractNormalizedTokens(text).join('-');
}

/**
 * Returns the set of normalized Unicode word/number tokens in `text`.
 */
export function tokenizeNormalized(text: string): Set<string> {
  return new Set(extractNormalizedTokens(text));
}
