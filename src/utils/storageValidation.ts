import type {
  ChatSession,
  FollowUpChatMessage,
  PillarEvaluation,
  ProphecyReport,
  SourceCitation,
} from '../types/prophecy';
import { MAX_CHAT_SESSIONS, MAX_SAVED_HISTORY_ITEMS } from './validationLimits';

export const LOCAL_STORAGE_KEY = 'prophecy_engine_history_v1';
export const CHAT_SESSIONS_STORAGE_KEY = 'prophecy_engine_chat_sessions_v1';

const VALID_PILLARS = new Set(['academic', 'historical', 'scriptural', 'esoteric']);
const VALID_STANCES = new Set(['Supports', 'Refutes', 'Provides Context', 'Debunked']);
const VALID_ROLES = new Set(['user', 'assistant']);

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function isString(value: unknown): value is string {
  return typeof value === 'string';
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isFiniteNum(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(isString);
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
    !isString(value.tierLabel) ||
    !isNonEmptyString(value.title) ||
    !isString(value.authorOrSource) ||
    !isString(value.yearOrEra) ||
    !isString(value.work) ||
    !isString(value.primaryExcerpt) ||
    !isString(value.surroundingContext) ||
    !isString(value.stance) ||
    !VALID_STANCES.has(value.stance)
  ) {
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
    const score = value[scoreKey];
    if (score !== undefined && score !== null && !isFiniteNum(score)) {
      return false;
    }
  }
  return true;
}

export function isValidPillarEvaluation(value: unknown): value is PillarEvaluation {
  if (!isPlainObject(value)) return false;
  if (
    !isString(value.stanceSummary) ||
    !isFiniteNum(value.confidenceScore) ||
    !isString(value.evidenceStatus) ||
    !isStringArray(value.keyFindings) ||
    !Array.isArray(value.sources) ||
    !value.sources.every(isValidSourceCitation)
  ) {
    return false;
  }
  if (
    value.unverifiedLeads !== undefined &&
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
    !isFiniteNum(v.confidenceScore) ||
    !isString(v.confidenceLabel) ||
    !isString(v.executiveSummary) ||
    !isString(v.falsifiabilityStatus) ||
    !isString(v.strictHierarchyAudit) ||
    !isString(v.syncretismRootSummary)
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
    !Array.isArray(value.timeline) ||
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
    )
  ) {
    return false;
  }

  if (
    !Array.isArray(value.physicalManuscriptLocations) ||
    !value.physicalManuscriptLocations.every(
      (loc) =>
        isPlainObject(loc) &&
        isNonEmptyString(loc.id) &&
        isString(loc.manuscriptName) &&
        isString(loc.shelfmark) &&
        isString(loc.institutionName) &&
        isString(loc.city) &&
        isString(loc.country) &&
        isFiniteNum(loc.latitude) &&
        isFiniteNum(loc.longitude) &&
        isString(loc.accessStatus) &&
        isString(loc.googleMapsUrl) &&
        isString(loc.historicalSignificance) &&
        isString(loc.associatedPillar) &&
        VALID_PILLARS.has(loc.associatedPillar)
    )
  ) {
    return false;
  }

  if (
    value.recommendedBooks !== undefined &&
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
    !Array.isArray(value.etymologyAndLinguisticRoots) ||
    !value.etymologyAndLinguisticRoots.every(
      (item) =>
        isPlainObject(item) &&
        isString(item.rootTerm) &&
        isString(item.language) &&
        isString(item.literalMeaning) &&
        isString(item.historicalDrift)
    )
  ) {
    return false;
  }

  if (
    !isStringArray(value.criticalCounterarguments) ||
    !isStringArray(value.openScholarlyQuestions)
  ) {
    return false;
  }

  return true;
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

export function loadSavedHistory(): ProphecyReport[] {
  try {
    const raw = localStorage.getItem(LOCAL_STORAGE_KEY);
    if (!raw) return [];

    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      localStorage.removeItem(LOCAL_STORAGE_KEY);
      return [];
    }

    const valid = parsed.filter(isValidProphecyReport).slice(0, MAX_SAVED_HISTORY_ITEMS);
    if (valid.length !== parsed.length || parsed.length > MAX_SAVED_HISTORY_ITEMS) {
      writeCleanedList(LOCAL_STORAGE_KEY, valid);
    }
    return valid;
  } catch {
    try {
      localStorage.removeItem(LOCAL_STORAGE_KEY);
    } catch {
      // Ignore storage removal errors
    }
    return [];
  }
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

    const valid = parsed.filter(isValidChatSession).slice(0, MAX_CHAT_SESSIONS);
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
    localStorage.removeItem(CHAT_SESSIONS_STORAGE_KEY);
  } catch {
    // Ignore storage errors in restricted environments
  }
}
