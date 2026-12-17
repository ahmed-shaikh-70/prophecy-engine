export type EpistemologicalStance =
  | 'Scientifically Supported'
  | 'Scientifically Proven'
  | 'Historically Supported'
  | 'Historically Debunked'
  | 'Scholarly Consensus'
  | 'Scholarly Debate'
  | 'Scripturally Supported'
  | 'Allegorical / Symbolic'
  | 'Syncretic Origin'
  | 'Archaeological Ambiguity'
  | 'Unverifiable Metaphysical Claim'
  | 'Insufficient Evidence'
  | (string & {});

/** Categories offered by the search bar. */
export type CurrentClaimCategory =
  | 'All Categories'
  | 'Science & Technology'
  | 'History'
  | 'Religion & Scripture'
  | 'Mythology & Folklore'
  | 'Esoteric & Occult'
  | 'Archaeology';

/** Legacy categories that may still appear in old saved reports. */
export type LegacyClaimCategory =
  | 'Occult History'
  | 'Scientific Myth'
  | 'Scriptural Concept'
  | 'Ancient Archaeology'
  | 'Metaphysical Claim'
  | 'Comparative Religion';

export type ClaimCategory = CurrentClaimCategory | LegacyClaimCategory;

/** Widened entity type (optional on reports). Legacy occult values remain valid. */
export type EntityType =
  | 'General Topic'
  | 'Historical Event'
  | 'Historical Figure'
  | 'Scientific Claim'
  | 'Religious Concept'
  | 'Mythological Figure'
  | 'Text / Manuscript'
  | 'Philosophical Concept'
  | 'Mystical Figure'
  | 'Occult Process / Ritual'
  | 'Mystical Concept'
  | 'Manuscript / Artifact'
  | 'Entity / Spirit'
  | (string & {});

/** @deprecated Alias kept so legacy view imports continue to typecheck. */
export type OccultEntityType = EntityType;

export type SourceHierarchyTier = 1 | 2 | 3 | 4;

export type GroundingTier =
  | 'Verified Direct Quote'
  | 'Grounded Summary (Abstract/Snippet Only)'
  | 'Unverified Lead';

export type ContentGranularity = 'full_text' | 'abstract' | 'snippet' | 'metadata';

export type PillarEvidenceStatus =
  | 'Verified Direct Quote'
  | 'Grounded Summary (Abstract/Snippet Only)'
  | 'Insufficient Evidence'
  | 'Not Applicable'
  // Legacy values from older saved reports
  | 'Verified Retrieved'
  | (string & {});

export type RetrievalStatus = 'Verified' | 'Limited Evidence' | 'Insufficient Evidence';

export type SourceStance = 'Supports' | 'Refutes' | 'Provides Context' | 'Debunked';

export interface PhysicalManuscriptLocation {
  id: string;
  manuscriptName: string;
  shelfmark?: string | null;
  institutionName: string;
  city: string;
  country: string;
  latitude?: number | null;
  longitude?: number | null;
  accessStatus?: string | null;
  digitalScanUrl?: string | null;
  googleMapsUrl?: string | null;
  historicalSignificance?: string | null;
  associatedPillar: 'academic' | 'historical' | 'scriptural' | 'esoteric';
}

export interface SourceCitation {
  id: string;
  pillar: 'academic' | 'historical' | 'scriptural' | 'esoteric';
  tier: SourceHierarchyTier;
  tierLabel: string;
  title: string;
  authorOrSource: string;
  yearOrEra: string;
  work: string;
  manuscriptOrCatalogId?: string | null;
  primaryExcerpt: string;
  surroundingContext: string;
  extendedContextWindow?: string | null;
  precedingTwoParagraphs?: string[] | null;
  followingTwoParagraphs?: string[] | null;
  bm25Score?: number | null;
  denseVectorScore?: number | null;
  crossEncoderScore?: number | null;
  translationNotes?: string | null;
  /** Optional/nullable for quarantined Unverified Leads. */
  stance?: SourceStance | null;
  groundingTier?: GroundingTier | null;
  contentGranularity?: ContentGranularity | null;
  /** Legacy status accepted so older saved reports still render. */
  verificationStatus?:
    | 'Verified Retrieved'
    | 'Unverified (Model Memory)'
    | 'Unverified Lead'
    | 'Curated Archive'
    | GroundingTier
    | null;
  quoteVerified?: boolean | null;
  verified?: boolean | null;
  sourceBadge?: string | null;
  urlOrArchiveRef?: string | null;
  onlineSourceUrl?: string | null;
  sourcePlatform?: string | null;
  methodologyOrProvenance?: string | null;
  physicalLocationId?: string | null;
}

export interface DomainQueryExpansion {
  academicVector: string;
  scripturalVector: string;
  manuscriptVector: string;
  esotericVector: string;
  academicTerms: string[];
  scripturalRootsAndStrongNumbers: string[];
  manuscriptArtifactsAndShelfmarks: string[];
  esotericMotifIndexCodes: string[];
}

export interface SearchOptimizationTelemetry {
  hybridCandidatesFetched: number;
  bm25SparseWeight: number;
  denseVectorWeight: number;
  crossEncoderModel: string | null;
  noiseDiscardPercentage: number | null;
  survivingPrecisionChunks: number;
  contextWindowRadiusParagraphs: number;
}

export interface TimelineNode {
  yearOrEra: string;
  eraOrder: number;
  title: string;
  civilizationOrTradition: string;
  description: string;
  keyArtifactOrManuscript: string;
  evolutionVector: string;
}

export interface PillarEvaluation {
  stanceSummary: string;
  /** null when evidence is insufficient or pillar is not applicable. */
  confidenceScore: number | null;
  evidenceStatus: PillarEvidenceStatus;
  keyFindings: string[];
  sources: SourceCitation[];
  unverifiedLeads?: SourceCitation[];
}

export interface FourPillars {
  academic: PillarEvaluation;
  historical: PillarEvaluation;
  scriptural: PillarEvaluation;
  esoteric: PillarEvaluation;
}

export interface RecommendedBook {
  title: string;
  author: string;
  era: 'Early Classical Scholar' | 'Modern Academic Scholar' | (string & {});
  centuryOrYear: string;
  keyWork: string;
  relevanceExplanation: string;
  archiveOrSearchUrl?: string | null;
  citationStyle?: string | null;
}

export interface EtymologyItem {
  rootTerm: string;
  language: string;
  literalMeaning: string;
  historicalDrift: string;
}

export interface ProphecyVerdict {
  epistemologicalStance: EpistemologicalStance;
  /** null when no pillar has enough evidence to compute a score. */
  confidenceScore: number | null;
  confidenceLabel:
    | 'Very High'
    | 'High'
    | 'Moderate'
    | 'Low'
    | 'Inconclusive'
    | 'Insufficient Evidence'
    | 'Metaphysical Boundary'
    | (string & {});
  executiveSummary: string;
  falsifiabilityStatus:
    | 'Empirically Falsifiable'
    | 'Historically Testable'
    | 'Unverifiable Metaphysical'
    | 'Partially Testable Archeological'
    | 'Textual / Interpretive'
    | (string & {});
  strictHierarchyAudit?: string | null;
  syncretismRootSummary?: string | null;
}

export type GroundingMode = 'none' | 'open_corpus' | 'google_search' | 'hybrid' | (string & {});

export interface CoverageEntry {
  source: string;
  status: 'ok' | 'empty' | 'timeout' | 'error';
  count: number;
}

export interface GroundedSourceLink {
  title: string;
  url: string;
}

export interface GroundingMetadata {
  mode?: GroundingMode | null;
  searchSuggestionsHtml?: string | null;
  fallbackReason?: string | null;
  groundedSummary?: string | null;
  groundedSources?: GroundedSourceLink[];
  webSearchQueries?: string[];
}

export interface ProphecyReport {
  id: string;
  query: string;
  category: ClaimCategory | (string & {});
  entityType?: EntityType | null;
  quickKnowledgeSummary?: string | null;
  timestamp: string;
  domainExpansion?: DomainQueryExpansion | null;
  searchOptimizationTelemetry?: SearchOptimizationTelemetry | null;
  coverage?: CoverageEntry[] | null;
  groundingMetadata?: GroundingMetadata | null;
  verdict: ProphecyVerdict;
  pillars: FourPillars;
  timeline?: TimelineNode[];
  physicalManuscriptLocations?: PhysicalManuscriptLocation[];
  recommendedBooks?: RecommendedBook[];
  etymologyAndLinguisticRoots?: EtymologyItem[];
  criticalCounterarguments?: string[];
  openScholarlyQuestions?: string[];
}

/** Autocomplete / example suggestion (neutral, no location previews). */
export interface SearchSuggestion {
  title: string;
  subtitle: string;
  query: string;
  category: CurrentClaimCategory;
  group: 'general' | 'historical' | 'esoteric';
}

export interface SearchSource {
  title: string;
  url?: string | null;
  author?: string | null;
  year?: string | number | null;
  sourceType?: string | null;
  origin?: string | null;
  contentGranularity?: ContentGranularity | null;
  snippet?: string | null;
  groundingTier?: GroundingTier | null;
}

/** Universal Search briefing (`/api/v1/search/briefing` -> `searchResult`). */
export interface FastSearchResponse {
  reportId?: string;
  query: string;
  category: string;
  timestamp: string;
  retrievalStatus?: RetrievalStatus | (string & {});
  /** Markdown with inline [n] citation chips. */
  summary: string;
  keyTakeaways: string[];
  sources: SearchSource[];
  relatedTopics: string[];
  coverage?: CoverageEntry[];
  groundingMetadata?: GroundingMetadata | null;
}

export type UniversalSearchResponse = FastSearchResponse;

export type HistoryMode = 'search' | 'dossier';

/** A persisted history item: either a Search briefing or a Cross-Verify dossier. */
export type HistoryEntry =
  | {
      mode: 'dossier';
      id: string;
      query: string;
      timestamp: string;
      report: ProphecyReport;
    }
  | {
      mode: 'search';
      id: string;
      query: string;
      timestamp: string;
      result: FastSearchResponse;
    };

export interface FollowUpSourceLink {
  title: string;
  url: string;
  sourceName: string;
  interpretationNote: string;
}

export interface VerifiedChatCitation {
  id?: string;
  title: string;
  authorOrSource?: string;
  work?: string;
  yearOrEra?: string;
  pillar?: string;
  tierLabel?: string;
  stance?: string;
  groundingTier?: GroundingTier | null;
  contentGranularity?: ContentGranularity | null;
  excerpt?: string;
  url?: string;
  sourcePlatform?: string;
}

export interface FollowUpChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  sources?: FollowUpSourceLink[];
  timestamp: string;
}

export interface ChatSession {
  id: string;
  reportId?: string;
  title: string;
  topic: string;
  category: ClaimCategory | (string & {});
  contextSummary?: string;
  verifiedCitations?: VerifiedChatCitation[];
  createdAt: string;
  updatedAt: string;
  messages: FollowUpChatMessage[];
}

export interface AuthSessionStatus {
  authenticated: boolean;
  authRequired: boolean;
  misconfigured?: boolean;
}
