/**
 * Display helpers shared by the search + cross-verify views.
 *
 * Two independent axes are shown to the user and must never be conflated:
 *  - Source authority  (what KIND of source: Primary / Peer-reviewed ... Tradition / Folklore)
 *  - Grounding status  (what the CODE verified: Verified Direct Quote, Grounded Summary, Unverified Lead)
 */

import type {
  ContentGranularity,
  CoverageEntry,
  GroundingMetadata,
  GroundingTier,
  PillarEvaluation,
  SearchSource,
} from '../types/prophecy';

export type GroundingTierLabel = GroundingTier;

/** Structural subset of SourceCitation used to derive grounding status. */
export interface GroundingFieldsLike {
  groundingTier?: string | null;
  contentGranularity?: string | null;
  verificationStatus?: string | null;
  quoteVerified?: boolean | null;
  sourceBadge?: string | null;
}

export type SearchSourceLike = Partial<SearchSource> & {
  title?: string;
  url?: string | null;
  author?: string | null;
  year?: string | number | null;
  sourceType?: string | null;
  origin?: string | null;
  contentGranularity?: ContentGranularity | string | null;
  snippet?: string | null;
};

export interface CoverageEntryLike {
  source: string;
  status: CoverageEntry['status'] | string;
  count?: number | null;
}

export type GroundingMetadataLike = GroundingMetadata;

export const GROUNDING_VERIFIED: GroundingTierLabel = 'Verified Direct Quote';
export const GROUNDING_SUMMARY: GroundingTierLabel = 'Grounded Summary (Abstract/Snippet Only)';
export const GROUNDING_LEAD: GroundingTierLabel = 'Unverified Lead';

export function resolveGroundingTier(source: GroundingFieldsLike): GroundingTierLabel {
  const t = source.groundingTier;
  if (t === GROUNDING_VERIFIED || t === GROUNDING_SUMMARY || t === GROUNDING_LEAD) return t;
  const vs = source.verificationStatus;
  if (
    vs === GROUNDING_LEAD ||
    vs === 'Unverified (Model Memory)' ||
    source.sourceBadge === GROUNDING_LEAD
  ) {
    return GROUNDING_LEAD;
  }
  if (vs === GROUNDING_SUMMARY) return GROUNDING_SUMMARY;
  if (
    vs === GROUNDING_VERIFIED ||
    source.quoteVerified === true ||
    (vs === 'Verified Retrieved' && source.quoteVerified !== false)
  ) {
    return GROUNDING_VERIFIED;
  }
  return GROUNDING_SUMMARY;
}

export interface GroundingBadgeStyle {
  label: string;
  cls: string;
}

export function groundingBadge(tier: GroundingTierLabel): GroundingBadgeStyle {
  switch (tier) {
    case GROUNDING_VERIFIED:
      return {
        label: 'Verified Direct Quote',
        cls: 'text-emerald-300 bg-emerald-950/70 border-emerald-700/60',
      };
    case GROUNDING_SUMMARY:
      return {
        label: 'Grounded Summary (Abstract/Snippet Only)',
        cls: 'text-sky-300 bg-sky-950/70 border-sky-700/60',
      };
    default:
      return {
        label: 'Unverified Lead',
        cls: 'text-stone-400 bg-stone-900 border-stone-700',
      };
  }
}

/** Short pill text for the at-a-glance pillar strip. */
export function pillarStatusPill(status: string | null | undefined): GroundingBadgeStyle {
  switch (status) {
    case GROUNDING_VERIFIED:
    case 'Verified Retrieved':
    case 'Verified':
      return {
        label: 'Verified quotes',
        cls: 'text-emerald-300 bg-emerald-950/70 border-emerald-700/60',
      };
    case GROUNDING_SUMMARY:
      return {
        label: 'Abstract/snippet summary',
        cls: 'text-sky-300 bg-sky-950/70 border-sky-700/60',
      };
    case 'Not Applicable':
      return {
        label: 'Not applicable',
        cls: 'text-stone-400 bg-stone-900 border-stone-700',
      };
    case 'Insufficient Evidence':
      return {
        label: 'Insufficient evidence',
        cls: 'text-amber-300 bg-amber-950/60 border-amber-700/50',
      };
    default:
      return {
        label: status || 'No status',
        cls: 'text-stone-400 bg-stone-900 border-stone-700',
      };
  }
}

/** Returns true when a pillar's retrieved sources are abstract/snippet-only (no verified direct quotes). */
export function isPreliminaryPillar(pillar: Pick<PillarEvaluation, 'evidenceStatus' | 'sources'>): boolean {
  if (pillar.evidenceStatus === GROUNDING_SUMMARY) return true;
  const grounded = (pillar.sources || []).filter((s) => resolveGroundingTier(s) !== GROUNDING_LEAD);
  if (grounded.length === 0) return false;
  return grounded.every((s) => resolveGroundingTier(s) === GROUNDING_SUMMARY);
}

/** Source-authority tiers (renamed from "Tier 1-4"). */
export const AUTHORITY_LABELS: Record<number, string> = {
  1: 'Primary / Peer-reviewed',
  2: 'Classical / Secondary',
  3: 'Historiography',
  4: 'Tradition / Folklore',
};

export function authorityLabel(tier: number | null | undefined): string {
  return (tier != null && AUTHORITY_LABELS[tier]) || 'Unclassified';
}

export function authorityBadgeClass(tier: number | null | undefined): string {
  switch (tier) {
    case 1:
      return 'text-emerald-300 bg-emerald-950/80 border-emerald-700/60';
    case 2:
      return 'text-sky-300 bg-sky-950/80 border-sky-700/60';
    case 3:
      return 'text-amber-300 bg-amber-950/80 border-amber-700/60';
    case 4:
      return 'text-rose-300 bg-rose-950/80 border-rose-700/60';
    default:
      return 'text-stone-300 bg-stone-900 border-stone-700';
  }
}

export function granularityLabel(g: string | null | undefined): string | null {
  switch (g) {
    case 'full_text':
      return 'Full text';
    case 'abstract':
      return 'Abstract only';
    case 'snippet':
      return 'Snippet only';
    case 'metadata':
      return 'Metadata only';
    default:
      return null;
  }
}

export function isAbstractOnly(g: string | null | undefined): boolean {
  return g === 'abstract' || g === 'snippet' || g === 'metadata';
}

const SOURCE_TYPE_LABELS: Array<[RegExp, string]> = [
  [/wikisource|primary|manuscript|scripture/i, 'Primary text'],
  [/internet.?archive|archive\.org|\barchive\b/i, 'Archive'],
  [/wiki/i, 'Wikipedia'],
  [/paper|article|journal|scholar|preprint|arxiv|openalex|crossref|pmc|pubmed|academic/i, 'Paper'],
];

/** Normalise backend sourceType/origin into one of Wikipedia/Paper/Primary text/Archive/Web. */
export function sourceTypeBadge(src: { sourceType?: string | null; origin?: string | null }): string {
  const hay = `${src.sourceType || ''} ${src.origin || ''}`;
  if (/wikisource/i.test(hay)) return 'Primary text';
  if (/internet.?archive|archive\.org/i.test(hay)) return 'Archive';
  if (/wikipedia/i.test(hay)) return 'Wikipedia';
  for (const [re, label] of SOURCE_TYPE_LABELS) {
    if (re.test(hay)) return label;
  }
  return 'Web';
}

export function coverageStatusLabel(entry: CoverageEntryLike): { text: string; tone: 'ok' | 'empty' | 'bad' } {
  const n = entry.count ?? 0;
  switch (entry.status) {
    case 'ok':
      return { text: `${n} ${n === 1 ? 'hit' : 'hits'}`, tone: 'ok' };
    case 'empty':
      return { text: '0 matches', tone: 'empty' };
    case 'timeout':
      return { text: 'timed out', tone: 'bad' };
    default:
      return { text: 'unavailable', tone: 'bad' };
  }
}

/** Honest caveat about how thin the retrieved evidence is, or null when fine. */
export function coverageCaveat(
  sources: SearchSourceLike[],
  retrievalStatus?: string | null
): string | null {
  if (
    retrievalStatus === 'Insufficient Evidence' ||
    retrievalStatus === 'Insufficient Primary Evidence' ||
    sources.length === 0
  ) {
    return 'Insufficient evidence: too few relevant sources were retrieved to support a reliable answer. Treat the summary as unverified.';
  }
  if (sources.length < 2) {
    return 'Limited evidence: fewer than 2 sources were retrieved, so this briefing is not independently corroborated.';
  }
  if (sources.every((s) => isAbstractOnly(s.contentGranularity))) {
    return 'Only abstracts, snippets or metadata were retrieved (no full text). Claims are summaries of those records, not verified quotations.';
  }
  if (retrievalStatus === 'Limited Evidence') {
    return 'Limited evidence: coverage is partial. Check the sources directly before relying on this.';
  }
  return null;
}

/** Extract [n] citation numbers from a string. */
export function citationNumbers(text: string): number[] {
  const out: number[] = [];
  const re = /\[(\d{1,3})\]/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) out.push(Number(m[1]));
  return out;
}

/**
 * Only render Google grounding attribution when the backend explicitly says
 * groundingMetadata.mode === 'google_search'.
 */
export function shouldRenderGoogleGrounding(meta?: GroundingMetadataLike | null): boolean {
  return Boolean(meta && meta.mode === 'google_search');
}

export function formatConfidence(score: number | null | undefined): string | null {
  if (score == null || Number.isNaN(score)) return null;
  return `${Math.round(score)}%`;
}

export function confidenceBand(score: number | null | undefined): 'Low' | 'Moderate' | 'High' | null {
  if (score == null || Number.isNaN(score)) return null;
  if (score < 40) return 'Low';
  if (score < 70) return 'Moderate';
  return 'High';
}
