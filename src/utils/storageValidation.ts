import type {
  ChatSession,
  CoverageEntry,
  FastSearchResponse,
  FollowUpChatMessage,
  HistoryEntry,
  PillarEvaluation,
  ProphecyReport,
  SearchSource,
  SourceCitation,
} from '../types/prophecy';
import { MAX_CHAT_SESSIONS, MAX_SAVED_HISTORY_ITEMS } from './validationLimits';

export const LOCAL_STORAGE_KEY = 'prophecy_engine_history_v2';
export const LEGACY_LOCAL_STORAGE_KEY = 'prophecy_engine_history_v1';
export const CHAT_SESSIONS_STORAGE_KEY = 'prophecy_engine_chat_sessions_v1';

/**
 * Legacy curated dossier IDs purged during v1 -> v2 migration (and rejected if
 * encountered in storage) so pre-loaded sample dossiers never reappear.
 */
export const CURATED_LEGACY_IDS = new Set([
  'baal-jinn-prophet-sulaiman',
  'jinn-mesopotamian-roots',
  'hermes-trismegistus-emerald-tablet',
  'john-dee-enochian-scrying',
]);

const VALID_PILLARS = new Set(['academic', 'historical', 'scriptural', 'esoteric']);
const VALID_STANCES = new Set(['Supports', 'Refutes', 'Provides Context', 'Debunked']);
const VALID_ROLES = new Set(['user', 'assistant']);
const VALID_GROUNDING_TIERS = new Set([
  'Verified Direct Quote',
  'Grounded Summary (Abstract/Snippet Only)',
  'Unverified Lead',
]);
const VALID_GRANULARITIES = new Set(['full_text', 'abstract', 'snippet', 'metadata']);
const VALID_COVERAGE_STATUSES = new Set(['ok', 'empty', 'timeout', 'error']);

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function isString(value: unknown): value is string {
  return typeof value === 'string';
}

function isOptionalString(value: unknown): boolean {
  return value === undefined || value === null || typeof value === 'string';
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isFiniteNum(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isNullableFiniteNum(value: unknown): boolean {
  return value === null || isFiniteNum(value);
}

function isOptionalNullableFiniteNum(value: unknown): boolean {
  return value === undefined || value === null || isFiniteNum(value);
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(isString);
}

/**
 * Identifies legacy curated archive entries by `isCuratedArchive` flag or known curated IDs.
 */
export function isCuratedLegacyReport(value: unknown): boolean {
  if (!isPlainObject(value)) return false;
  if (typeof value.id === 'string' && CURATED_LEGACY_IDS.has(value.id)) {
    return true;
  }
  if (value.isCuratedArchive === true) {
    return true;
  }
  if (
    isPlainObject(value.searchOptimizationTelemetry) &&
    value.searchOptimizationTelemetry.isCuratedArchive === true
  ) {
    return true;
  }
  return false;
}

export function isValidCoverageEntry(value: unknown): value is CoverageEntry {
  if (!isPlainObject(value)) return false;
  return (
    isNonEmptyString(value.source) &&
    isString(value.status) &&
    VALID_COVERAGE_STATUSES.has(value.status) &&
    isFiniteNum(value.count) &&
    value.count >= 0
  );
}

export function isValidSearchSource(value: unknown): value is SearchSource {
  if (!isPlainObject(value)) return false;
  if (!isNonEmptyString(value.title) || !isOptionalString(value.url)) {
    return false;
  }
  if (
    !isOptionalString(value.author) ||
    !isOptionalString(value.sourceType) ||
    !isOptionalString(value.origin) ||
    !isOptionalString(value.snippet)
  ) {
    return false;
  }
  if (
    value.year !== undefined &&
    value.year !== null &&
    !isString(value.year) &&
    !isFiniteNum(value.year)
  ) {
    return false;
  }
  if (
    value.contentGranularity !== undefined &&
    value.contentGranularity !== null &&
    (!isString(value.contentGranularity) ||
      !VALID_GRANULARITIES.has(value.contentGranularity))
  ) {
    return false;
  }
  if (
    value.groundingTier !== undefined &&
    value.groundingTier !== null &&
    (!isString(value.groundingTier) ||
      !VALID_GROUNDING_TIERS.has(value.groundingTier))
  ) {
    return false;
  }
  return true;
}

export function isValidFastSearchResponse(value: unknown): value is FastSearchResponse {
  if (!isPlainObject(value)) return false;
  if (
    !isNonEmptyString(value.query) ||
    !isString(value.category) ||
    !isString(value.timestamp) ||
    !isString(value.summary)
  ) {
    return false;
  }
  if (!isOptionalString(value.reportId) || !isOptionalString(value.retrievalStatus)) {
    return false;
  }
  if (
    value.keyTakeaways !== undefined &&
    !isStringArray(value.keyTakeaways)
  ) {
    return false;
  }
  if (
    !Array.isArray(value.sources) ||
    !value.sources.every(isValidSearchSource)
  ) {
    return false;
  }
  if (
    value.relatedTopics !== undefined &&
    !isStringArray(value.relatedTopics)
  ) {
    return false;
  }
  if (
    value.coverage !== undefined &&
    value.coverage !== null &&
    (!Array.isArray(value.coverage) || !value.coverage.every(isValidCoverageEntry))
  ) {
    return false;
  }
  if (
    value.groundingMetadata !== undefined &&
    value.groundingMetadata !== null &&
    !isPlainObject(value.groundingMetadata)
  ) {
    return false;
  }
  return true;
}

export function isValidSourceCitation(value: unknown): value is SourceCitation {
  if (!isPlainObject(value)) return false;
  if (
    !isNonEmptyString(value.id) ||
    !isString(value.pillar) ||
    !VALID_PILLARS.has(value.pillar) ||
    !isFiniteNum(value.tier) ||
    value.tier < 1 ||
    value.tier > 4 ||
    !isOptionalString(value.tierLabel) ||
    !isNonEmptyString(value.title) ||
    !isOptionalString(value.authorOrSource) ||
    !isOptionalString(value.yearOrEra) ||
    !isOptionalString(value.work) ||
    !isOptionalString(value.primaryExcerpt) ||
    !isOptionalString(value.surroundingContext)
  ) {
    return false;
  }

  // Stance may be omitted/null/empty on quarantined Unverified Leads
  if (
    value.stance !== undefined &&
    value.stance !== null &&
    value.stance !== '' &&
    (!isString(value.stance) || !VALID_STANCES.has(value.stance))
  ) {
    return false;
  }

  if (
    value.groundingTier !== undefined &&
    value.groundingTier !== null &&
    (!isString(value.groundingTier) || !VALID_GROUNDING_TIERS.has(value.groundingTier))
  ) {
    return false;
  }

  if (
    value.contentGranularity !== undefined &&
    value.contentGranularity !== null &&
    (!isString(value.contentGranularity) ||
      !VALID_GRANULARITIES.has(value.contentGranularity))
  ) {
    return false;
  }

  if (!isOptionalString(value.verificationStatus)) {
    return false;
  }

  if (
    value.precedingTwoParagraphs !== undefined &&
    value.precedingTwoParagraphs !== null &&
    !isStringArray(value.precedingTwoParagraphs)
  ) {
    return false;
  }
  if (
    value.followingTwoParagraphs !== undefined &&
    value.followingTwoParagraphs !== null &&
    !isStringArray(value.followingTwoParagraphs)
  ) {
    return false;
  }
  for (const scoreKey of ['bm25Score', 'denseVectorScore', 'crossEncoderScore'] as const) {
    if (!isOptionalNullableFiniteNum(value[scoreKey])) {
      return false;
    }
  }
  return true;
}

export function isValidPillarEvaluation(value: unknown): value is PillarEvaluation {
  if (!isPlainObject(value)) return false;
  if (
    !isString(value.stanceSummary) ||
    !isNullableFiniteNum(value.confidenceScore) ||
    !isString(value.evidenceStatus) ||
    !isStringArray(value.keyFindings) ||
    !Array.isArray(value.sources) ||
    !value.sources.every(isValidSourceCitation)
  ) {
    return false;
  }
  if (
    value.unverifiedLeads !== undefined &&
    value.unverifiedLeads !== null &&
    (!Array.isArray(value.unverifiedLeads) ||
      !value.unverifiedLeads.every(isValidSourceCitation))
  ) {
    return false;
  }
  return true;
}

export function isValidProphecyReport(value: unknown): value is ProphecyReport {
  if (!isPlainObject(value)) return false;
  if (
    !isNonEmptyString(value.id) ||
    !isNonEmptyString(value.query) ||
    !isString(value.category) ||
    !isString(value.timestamp)
  ) {
    return false;
  }

  if (!isPlainObject(value.verdict)) return false;
  const v = value.verdict;
  if (
    !isString(v.epistemologicalStance) ||
    !isNullableFiniteNum(v.confidenceScore) ||
    !isString(v.confidenceLabel) ||
    !isString(v.executiveSummary) ||
    !isString(v.falsifiabilityStatus) ||
    !isOptionalString(v.strictHierarchyAudit) ||
    !isOptionalString(v.syncretismRootSummary)
  ) {
    return false;
  }

  if (!isPlainObject(value.pillars)) return false;
  const pillars = value.pillars;
  for (const key of ['academic', 'historical', 'scriptural', 'esoteric'] as const) {
    if (!isValidPillarEvaluation(pillars[key])) {
      return false;
    }
  }

  if (
    value.timeline !== undefined &&
    value.timeline !== null &&
    (!Array.isArray(value.timeline) ||
      !value.timeline.every(
        (node) =>
          isPlainObject(node) &&
          isString(node.yearOrEra) &&
          isFiniteNum(node.eraOrder) &&
          isString(node.title) &&
          isString(node.civilizationOrTradition) &&
          isString(node.description) &&
          isString(node.keyArtifactOrManuscript) &&
          isString(node.evolutionVector)
      ))
  ) {
    return false;
  }

  if (
    value.physicalManuscriptLocations !== undefined &&
    value.physicalManuscriptLocations !== null &&
    (!Array.isArray(value.physicalManuscriptLocations) ||
      !value.physicalManuscriptLocations.every(
        (loc) =>
          isPlainObject(loc) &&
          isNonEmptyString(loc.id) &&
          isString(loc.manuscriptName) &&
          isOptionalString(loc.shelfmark) &&
          isString(loc.institutionName) &&
          isString(loc.city) &&
          isString(loc.country) &&
          isOptionalNullableFiniteNum(loc.latitude) &&
          isOptionalNullableFiniteNum(loc.longitude) &&
          isOptionalString(loc.accessStatus) &&
          isOptionalString(loc.googleMapsUrl) &&
          isOptionalString(loc.historicalSignificance) &&
          isString(loc.associatedPillar) &&
          VALID_PILLARS.has(loc.associatedPillar)
      ))
  ) {
    return false;
  }

  if (
    value.recommendedBooks !== undefined &&
    value.recommendedBooks !== null &&
    (!Array.isArray(value.recommendedBooks) ||
      !value.recommendedBooks.every(
        (b) =>
          isPlainObject(b) &&
          isString(b.title) &&
          isString(b.author) &&
          isString(b.era) &&
          isString(b.centuryOrYear) &&
          isString(b.keyWork) &&
          isString(b.relevanceExplanation)
      ))
  ) {
    return false;
  }

  if (
    value.etymologyAndLinguisticRoots !== undefined &&
    value.etymologyAndLinguisticRoots !== null &&
    (!Array.isArray(value.etymologyAndLinguisticRoots) ||
      !value.etymologyAndLinguisticRoots.every(
        (item) =>
          isPlainObject(item) &&
          isString(item.rootTerm) &&
          isString(item.language) &&
          isString(item.literalMeaning) &&
          isString(item.historicalDrift)
      ))
  ) {
    return false;
  }

  if (
    value.criticalCounterarguments !== undefined &&
    value.criticalCounterarguments !== null &&
    !isStringArray(value.criticalCounterarguments)
  ) {
    return false;
  }

  if (
    value.openScholarlyQuestions !== undefined &&
    value.openScholarlyQuestions !== null &&
    !isStringArray(value.openScholarlyQuestions)
  ) {
    return false;
  }

  if (
    value.coverage !== undefined &&
    value.coverage !== null &&
    (!Array.isArray(value.coverage) || !value.coverage.every(isValidCoverageEntry))
  ) {
    return false;
  }

  return true;
}

export function isValidHistoryEntry(value: unknown): value is HistoryEntry {
  if (!isPlainObject(value)) return false;
  if (
    !isNonEmptyString(value.id) ||
    !isNonEmptyString(value.query) ||
    !isString(value.timestamp)
  ) {
    return false;
  }
  if (value.mode === 'dossier') {
    return !isCuratedLegacyReport(value.report) && isValidProphecyReport(value.report);
  }
  if (value.mode === 'search') {
    return isValidFastSearchResponse(value.result);
  }
  return false;
}

export function isValidFollowUpChatMessage(value: unknown): value is FollowUpChatMessage {
  if (!isPlainObject(value)) return false;
  if (
    !isNonEmptyString(value.id) ||
    !isString(value.role) ||
    !VALID_ROLES.has(value.role) ||
    !isString(value.content) ||
    !isString(value.timestamp)
  ) {
    return false;
  }
  if (
    value.sources !== undefined &&
    (!Array.isArray(value.sources) ||
      !value.sources.every(
        (src) =>
          isPlainObject(src) &&
          isString(src.title) &&
          isString(src.url) &&
          isString(src.sourceName) &&
          isString(src.interpretationNote)
      ))
  ) {
    return false;
  }
  return true;
}

export function isValidChatSession(value: unknown): value is ChatSession {
  if (!isPlainObject(value)) return false;
  if (
    !isNonEmptyString(value.id) ||
    !isString(value.title) ||
    !isNonEmptyString(value.topic) ||
    !isString(value.category) ||
    !isString(value.createdAt) ||
    !isString(value.updatedAt) ||
    !Array.isArray(value.messages) ||
    !value.messages.every(isValidFollowUpChatMessage)
  ) {
    return false;
  }
  if (value.reportId !== undefined && !isString(value.reportId)) {
    return false;
  }
  if (value.contextSummary !== undefined && !isString(value.contextSummary)) {
    return false;
  }
  if (
    value.verifiedCitations !== undefined &&
    (!Array.isArray(value.verifiedCitations) ||
      !value.verifiedCitations.every((c) => isPlainObject(c) && isString(c.title)))
  ) {
    return false;
  }
  return true;
}

function writeCleanedList<T>(key: string, items: T[]): void {
  try {
    if (items.length === 0) {
      localStorage.removeItem(key);
    } else {
      localStorage.setItem(key, JSON.stringify(items));
    }
  } catch {
    // Ignore storage write restrictions
  }
}

function stripCuratedTelemetryFlag(report: ProphecyReport): ProphecyReport {
  if (!report.searchOptimizationTelemetry) return report;
  const telemetry = { ...report.searchOptimizationTelemetry } as Record<string, unknown>;
  if ('isCuratedArchive' in telemetry) {
    delete telemetry.isCuratedArchive;
    return {
      ...report,
      searchOptimizationTelemetry:
        telemetry as unknown as ProphecyReport['searchOptimizationTelemetry'],
    };
  }
  return report;
}

function migrateLegacyV1History(): HistoryEntry[] {
  let rawV1: string | null = null;
  try {
    rawV1 = localStorage.getItem(LEGACY_LOCAL_STORAGE_KEY);
  } catch {
    return [];
  }
  if (!rawV1) return [];

  const migrated: HistoryEntry[] = [];
  try {
    const parsed: unknown = JSON.parse(rawV1);
    if (Array.isArray(parsed)) {
      for (const item of parsed) {
        if (isCuratedLegacyReport(item)) {
          continue;
        }
        if (isValidProphecyReport(item)) {
          const cleaned = stripCuratedTelemetryFlag(item);
          migrated.push({
            mode: 'dossier',
            id: cleaned.id,
            query: cleaned.query,
            timestamp: cleaned.timestamp,
            report: cleaned,
          });
        }
      }
    }
  } catch {
    // Corrupt v1 storage is discarded on migration
  }

  try {
    localStorage.removeItem(LEGACY_LOCAL_STORAGE_KEY);
  } catch {
    // Ignore storage removal errors
  }

  return migrated;
}

/**
 * Loads saved Search briefings and Cross-Verify dossiers from `prophecy_engine_history_v2`.
 * Automatically migrates non-curated reports from legacy `prophecy_engine_history_v1`,
 * purging curated archive dossiers and removing the v1 key.
 */
export function loadSavedHistory(): HistoryEntry[] {
  const migratedFromV1 = migrateLegacyV1History();

  let existingV2: HistoryEntry[] = [];
  let v2NeedsRewrite = migratedFromV1.length > 0;

  try {
    const rawV2 = localStorage.getItem(LOCAL_STORAGE_KEY);
    if (rawV2) {
      const parsed: unknown = JSON.parse(rawV2);
      if (Array.isArray(parsed)) {
        existingV2 = parsed.filter(isValidHistoryEntry);
        if (existingV2.length !== parsed.length || parsed.length > MAX_SAVED_HISTORY_ITEMS) {
          v2NeedsRewrite = true;
        }
      } else {
        v2NeedsRewrite = true;
      }
    }
  } catch {
    v2NeedsRewrite = true;
  }

  const seenKeys = new Set<string>();
  const combined: HistoryEntry[] = [];
  for (const entry of [...existingV2, ...migratedFromV1]) {
    const dedupeKey = `${entry.mode}:${entry.id}:${entry.query.trim().toLowerCase()}`;
    if (seenKeys.has(dedupeKey)) continue;
    seenKeys.add(dedupeKey);
    combined.push(entry);
    if (combined.length >= MAX_SAVED_HISTORY_ITEMS) break;
  }

  if (v2NeedsRewrite) {
    writeCleanedList(LOCAL_STORAGE_KEY, combined);
  }

  return combined;
}

export function saveHistoryEntries(entries: HistoryEntry[]): void {
  writeCleanedList(LOCAL_STORAGE_KEY, entries.slice(0, MAX_SAVED_HISTORY_ITEMS));
}

export function loadSavedChatSessions(): ChatSession[] {
  try {
    const raw = localStorage.getItem(CHAT_SESSIONS_STORAGE_KEY);
    if (!raw) return [];

    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      localStorage.removeItem(CHAT_SESSIONS_STORAGE_KEY);
      return [];
    }

    const valid = parsed
      .filter(isValidChatSession)
      // Drop auto-generated empty threads left behind from legacy curated default dossiers
      .filter(
        (sess) =>
          !(
            sess.messages.length === 0 &&
            sess.reportId &&
            (CURATED_LEGACY_IDS.has(sess.reportId) || sess.reportId === 'default-session')
          )
      )
      .slice(0, MAX_CHAT_SESSIONS);

    if (valid.length !== parsed.length || parsed.length > MAX_CHAT_SESSIONS) {
      writeCleanedList(CHAT_SESSIONS_STORAGE_KEY, valid);
    }
    return valid;
  } catch {
    try {
      localStorage.removeItem(CHAT_SESSIONS_STORAGE_KEY);
    } catch {
      // Ignore storage removal errors
    }
    return [];
  }
}

export function resetWorkspaceStorage(): void {
  try {
    localStorage.removeItem(LOCAL_STORAGE_KEY);
    localStorage.removeItem(LEGACY_LOCAL_STORAGE_KEY);
    localStorage.removeItem(CHAT_SESSIONS_STORAGE_KEY);
  } catch {
    // Ignore storage errors in restricted environments
  }
}
