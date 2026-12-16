export type EpistemologicalStance =
  | 'Unverifiable Metaphysical Claim'
  | 'Scientifically Proven'
  | 'Historically Debunked'
  | 'Allegorical / Symbolic'
  | 'Scripturally Supported'
  | 'Syncretic Origin'
  | 'Archaeological Ambiguity';

export type ClaimCategory =
  | 'All Categories'
  | 'Occult History'
  | 'Scientific Myth'
  | 'Scriptural Concept'
  | 'Ancient Archaeology'
  | 'Metaphysical Claim'
  | 'Comparative Religion';

export type OccultEntityType =
  | 'Mystical Figure'
  | 'Occult Process / Ritual'
  | 'Mystical Concept'
  | 'Manuscript / Artifact'
  | 'Entity / Spirit';

export type SourceHierarchyTier = 1 | 2 | 3 | 4;

export interface PhysicalManuscriptLocation {
  id: string;
  manuscriptName: string;
  shelfmark: string;
  institutionName: string;
  city: string;
  country: string;
  latitude: number;
  longitude: number;
  accessStatus: string;
  digitalScanUrl?: string;
  googleMapsUrl: string;
  historicalSignificance: string;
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
  manuscriptOrCatalogId?: string;
  primaryExcerpt: string;
  surroundingContext: string;
  extendedContextWindow?: string;
  precedingTwoParagraphs?: string[];
  followingTwoParagraphs?: string[];
  bm25Score?: number | null;
  denseVectorScore?: number | null;
  crossEncoderScore?: number | null;
  translationNotes?: string;
  stance: 'Supports' | 'Refutes' | 'Provides Context' | 'Debunked';
  verificationStatus?:
    | 'Verified Retrieved'
    | 'Unverified (Model Memory)'
    | 'Unverified Lead'
    | 'Curated Archive';
  quoteVerified?: boolean;
  verified?: boolean;
  sourceBadge?: string;
  urlOrArchiveRef?: string;
  onlineSourceUrl?: string;
  sourcePlatform?: string;
  methodologyOrProvenance?: string;
  physicalLocationId?: string;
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
  isCuratedArchive?: boolean;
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
  confidenceScore: number;
  evidenceStatus: string;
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
  archiveOrSearchUrl?: string;
  citationStyle?: string;
}

export interface ProphecyReport {
  id: string;
  query: string;
  category: ClaimCategory;
  entityType?: OccultEntityType;
  quickKnowledgeSummary?: string;
  timestamp: string;
  domainExpansion?: DomainQueryExpansion;
  searchOptimizationTelemetry?: SearchOptimizationTelemetry;
  verdict: {
    epistemologicalStance: EpistemologicalStance;
    confidenceScore: number;
    confidenceLabel: 'Very High' | 'High' | 'Moderate' | 'Inconclusive' | 'Metaphysical Boundary';
    executiveSummary: string;
    falsifiabilityStatus: 'Empirically Falsifiable' | 'Historically Testable' | 'Unverifiable Metaphysical' | 'Partially Testable Archeological';
    strictHierarchyAudit: string;
    syncretismRootSummary: string;
  };
  pillars: FourPillars;
  timeline: TimelineNode[];
  physicalManuscriptLocations: PhysicalManuscriptLocation[];
  recommendedBooks?: RecommendedBook[];
  etymologyAndLinguisticRoots: {
    rootTerm: string;
    language: string;
    literalMeaning: string;
    historicalDrift: string;
  }[];
  criticalCounterarguments: string[];
  openScholarlyQuestions: string[];
}

export interface SearchSuggestion {
  title: string;
  entityType: OccultEntityType;
  category: ClaimCategory;
  subtitle: string;
  query: string;
  physicalLocationPreview?: string;
}

export interface GoogleSearchResult {
  title: string;
  url: string;
  snippet: string;
  sourceName: string;
  dateOrYear?: string;
  type?: string;
}

export interface FastSearchResponse {
  reportId?: string;
  query: string;
  category: string;
  timestamp: string;
  retrievalStatus?: string;
  summary: string;
  keyTakeaways: string[];
  googleResults: GoogleSearchResult[];
  recommendedSources: {
    title: string;
    author: string;
    type: string;
    work: string;
    description: string;
    url?: string;
  }[];
  relatedTopics: string[];
  routerData?: IntentRouterResult;
}

export interface IntentRouterResult {
  executionPath: 'GENERAL_SEARCH' | 'PROPHECY_EVALUATION';
  subQueries?: {
    academicLiterature: string;
    historicalManuscripts: string;
    scripturalTexts: string;
    esotericOrigins: string;
  };
  generalQuery?: string;
}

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

export interface DomainWeights {
  occult_history: number;
  scriptural_concept: number;
  ancient_archaeology: number;
  scientific_myth: number;
}

export interface VerifyMythLiveResult {
  engine: string;
  evaluation: {
    status?: string;
    provenance_factor?: number;
    preference_match_score: number | null;
    domain_scores: Record<keyof DomainWeights, number | null>;
  };
  evidence: Record<
    keyof DomainWeights,
    {
      status?: string;
      sources_found: number;
      stance_breakdown?: Record<string, number>;
      top_sources: {
        title: string;
        url: string;
        origin: string;
        stance?: string;
        stance_confidence?: number | null;
        evidence_quote?: string;
        quote_verified?: boolean;
        relevance?: number | null;
      }[];
    }
  >;
}

export type ProvenanceType =
  | 'primary_source'
  | 'scholarly'
  | 'secondary_source'
  | 'generational_unsourced'
  | 'unknown';

export interface LinguisticEvidenceSource {
  title: string;
  url?: string | null;
  source: string;
  snippet?: string;
}

export type LinguisticStratum = 'Ancient' | 'Historic' | 'Exoteric' | 'Archaeological';

export interface LinguisticRootItem {
  term: string;
  stratum: LinguisticStratum | string;
  period: string;
  rootEtymology: string;
  originalMeaning: string;
  modernDriftMeaning: string;
  driftDelta: string;
  scholarQuery?: string;
}

export interface ChatSession {
  id: string;
  reportId?: string;
  title: string;
  topic: string;
  category: ClaimCategory;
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
