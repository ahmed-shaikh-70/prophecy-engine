import type { ProphecyReport } from '../types/prophecy';

const UNICODE_WORD_RE = /[\p{L}\p{N}]+/gu;
const COMBINING_MARKS_RE = /\p{M}+/gu;

function extractNormalizedTokens(text: string): string[] {
  const cleaned = (text || '')
    .normalize('NFKC')
    .replace(COMBINING_MARKS_RE, '')
    .toLowerCase();
  return cleaned.match(UNICODE_WORD_RE) ?? [];
}

export function normalizeSlug(text: string): string {
  return extractNormalizedTokens(text).join('-');
}

export function tokenizeNormalized(text: string): Set<string> {
  return new Set(extractNormalizedTokens(text));
}

export function jaccardSimilarity(a: Set<string>, b: Set<string>): number {
  if (a.size === 0 || b.size === 0) return 0;
  let intersection = 0;
  for (const token of a) {
    if (b.has(token)) {
      intersection += 1;
    }
  }
  const union = a.size + b.size - intersection;
  return union === 0 ? 0 : intersection / union;
}

/**
 * Matches a claim against curated dossiers using exact normalized slug equality first,
 * falling back only to high-threshold token Jaccard similarity (>= threshold, default 0.75).
 */
export function matchCuratedDossier(
  claim: string,
  dossiers: ProphecyReport[],
  threshold = 0.75
): ProphecyReport | undefined {
  const claimSlug = normalizeSlug(claim);
  if (!claimSlug) return undefined;

  const exactMatch = dossiers.find(
    (d) => normalizeSlug(d.id) === claimSlug || normalizeSlug(d.query) === claimSlug
  );
  if (exactMatch) return exactMatch;

  const claimTokens = tokenizeNormalized(claim);
  if (claimTokens.size === 0) return undefined;

  let bestDossier: ProphecyReport | undefined;
  let bestScore = 0;

  for (const d of dossiers) {
    const queryScore = jaccardSimilarity(claimTokens, tokenizeNormalized(d.query));
    const idScore = jaccardSimilarity(
      claimTokens,
      tokenizeNormalized(d.id.replace(/-/g, ' '))
    );
    const score = Math.max(queryScore, idScore);
    if (score > bestScore) {
      bestScore = score;
      bestDossier = d;
    }
  }

  return bestScore >= threshold ? bestDossier : undefined;
}
