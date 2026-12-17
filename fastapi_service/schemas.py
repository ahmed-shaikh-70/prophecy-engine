from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .grounding import (
    ContentGranularityLiteral,
    GroundingTierLiteral,
    sanitize_http_url,
)

MAX_QUERY_LEN = 2000
MAX_REPORT_ID_LEN = 256
MAX_CATEGORY_LEN = 100
MAX_LEXEME_LEN = 200
MAX_CHAT_QUESTION_LEN = 4000
MAX_CHAT_TURN_LEN = 12000
MAX_CONTEXT_SUMMARY_LEN = 8000
MAX_CHAT_HISTORY_ITEMS = 20
MAX_VERIFIED_CITATIONS = 40

GroundingTier = GroundingTierLiteral
ContentGranularity = ContentGranularityLiteral
PillarName = Literal["academic", "historical", "scriptural", "esoteric"]
PillarEvidenceStatus = Literal[
    "Verified Direct Quote",
    "Grounded Summary (Abstract/Snippet Only)",
    "Insufficient Evidence",
    "Not Applicable",
]
RetrievalStatus = Literal["Verified", "Limited Evidence", "Insufficient Evidence"]
CoverageStatus = Literal["ok", "empty", "timeout", "error"]
GroundingMode = Literal["none", "open_corpus", "google_search", "hybrid"]
SourceStance = Literal["Supports", "Refutes", "Provides Context", "Debunked"]
EntityType = Literal[
    "General Topic",
    "Historical Event",
    "Historical Figure",
    "Scientific Claim",
    "Religious Concept",
    "Mythological Figure",
    "Text / Manuscript",
    "Philosophical Concept",
    "Mystical Figure",
    "Occult Process / Ritual",
    "Mystical Concept",
    "Manuscript / Artifact",
    "Entity / Spirit",
]


def _validate_optional_http_url(value: Optional[str]) -> Optional[str]:
    """Validate that a non-empty URL string is a well-formed http or https URL."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    cleaned = sanitize_http_url(raw, max_length=MAX_QUERY_LEN)
    if cleaned is None:
        raise ValueError("URL must be a valid http or https URL without whitespace, control chars, or credentials.")
    return cleaned


# ---- Query Expansion & Retrieval Models ----


class CrossLinguisticExpansion(BaseModel):
    academic_terminology: List[str] = Field(
        default_factory=list,
        description="Academic and disciplinary terminology relevant to the user's question",
    )
    scriptural_roots_and_concordance: List[str] = Field(
        default_factory=list,
        description="Scriptural, textual, or philological terms relevant to the question",
    )
    manuscript_codices_and_artifacts: List[str] = Field(
        default_factory=list,
        description="Historical documents, manuscripts, records, or archival terms relevant to the question",
    )
    esoteric_folklore_motifs: List[str] = Field(
        default_factory=list,
        description="Mythological, folkloric, or esoteric tradition terms relevant to the question",
    )


class SubQueries(BaseModel):
    academic_literature: str = Field(
        description="Query for Academic Literature lens"
    )
    historical_manuscripts: str = Field(
        description="Query for Historical evidence and archival lens"
    )
    scriptural_texts: str = Field(
        description="Query for Scriptural and classical texts lens"
    )
    esoteric_origins: str = Field(
        description="Query for Esoteric, mythological, and folklore traditions lens"
    )


class IntentRouterResponse(BaseModel):
    execution_path: str = Field(
        description="Either 'GENERAL_SEARCH' or 'PROPHECY_EVALUATION'"
    )
    sub_queries: Optional[SubQueries] = Field(
        default=None,
        description="The 4 per-lens search queries for Cross-Verify evaluation",
    )
    domain_vocabulary_mapping: Optional[CrossLinguisticExpansion] = Field(
        default=None,
        description="Optional disciplinary vocabulary mapping across the four lenses",
    )
    general_query: Optional[str] = Field(
        default=None,
        description="Standardized query for Universal Search",
    )


class RagDocument(BaseModel):
    source: str
    content: str
    paragraphs: List[str] = Field(
        default_factory=list,
        description="Ordered paragraphs of the document used for context window inflation",
    )
    metadata: Dict[str, Any] = Field(default_factory=dict)


class InflatedContextChunk(BaseModel):
    chunk_id: str
    source: str
    pillar: str
    title: str
    url: Optional[str] = None
    is_full_text: bool = False
    contentGranularity: ContentGranularity = "abstract"
    origin: Optional[str] = None
    sourceType: Optional[str] = None
    bm25_sparse_score: float = Field(default=0.0, description="BM25 lexical match score")
    dense_vector_score: float = Field(default=0.0, description="Secondary lexical/semantic similarity score")
    hybrid_rrf_score: float = Field(default=0.0, description="Combined reciprocal rank fusion score")
    cross_encoder_score: float = Field(default=0.0, description="Query-to-passage relevance score")
    preceding_2_paragraphs: List[str] = Field(
        default_factory=list,
        description="Up to 2 paragraphs immediately preceding the matched paragraph",
    )
    matched_paragraph: str = Field(default="", description="The core matched paragraph")
    following_2_paragraphs: List[str] = Field(
        default_factory=list,
        description="Up to 2 paragraphs immediately following the matched paragraph",
    )
    inflated_window_text: str = Field(
        default="",
        description="Context window around the matched paragraph",
    )


class PipelineOptimizationStats(BaseModel):
    total_paragraphs_fetched: int
    hybrid_candidates_evaluated: int
    noise_discard_percentage: float = Field(
        description="Percentage of low-relevance passages filtered out before synthesis"
    )
    discarded_chunk_count: int
    surviving_precision_chunks: int
    reranker_model: str


class RagVerdict(BaseModel):
    stance_verdict: str
    context_used: List[str]
    inflated_chunks: List[InflatedContextChunk] = Field(default_factory=list)
    optimization_stats: Optional[PipelineOptimizationStats] = None


# ---- Shared Coverage & Grounding Metadata Models ----


class CoverageEntry(BaseModel):
    source: str
    status: CoverageStatus
    count: int = Field(default=0, ge=0)


class GroundedSourceLink(BaseModel):
    title: str
    url: str

    @field_validator("url", mode="before")
    @classmethod
    def validate_url(cls, value: str) -> str:
        cleaned = _validate_optional_http_url(value)
        if not cleaned:
            raise ValueError("Grounded source URL must be a valid http/https URL.")
        return cleaned


class GroundingMetadata(BaseModel):
    mode: GroundingMode = "none"
    searchSuggestionsHtml: Optional[str] = None
    fallbackReason: Optional[str] = None
    groundedSummary: Optional[str] = None
    groundedSources: List[GroundedSourceLink] = Field(default_factory=list)
    webSearchQueries: List[str] = Field(default_factory=list)


# ---- Follow-Up Chat Models (/api/v1/chat) ----


class VerifiedChatCitation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: Optional[str] = Field(default=None, max_length=120)
    title: str = Field(default="", max_length=500)
    authorOrSource: Optional[str] = Field(default=None, max_length=500)
    work: Optional[str] = Field(default=None, max_length=500)
    yearOrEra: Optional[str] = Field(default=None, max_length=500)
    pillar: Optional[str] = Field(default=None, max_length=120)
    tierLabel: Optional[str] = Field(default=None, max_length=120)
    stance: Optional[str] = Field(default=None, max_length=120)
    groundingTier: Optional[GroundingTier] = None
    contentGranularity: Optional[ContentGranularity] = None
    excerpt: Optional[str] = Field(default=None, max_length=2000)
    url: Optional[str] = Field(default=None, max_length=2000)
    sourcePlatform: Optional[str] = Field(default=None, max_length=500)


class FollowUpChatPart(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str = Field(default="text", max_length=64)
    text: Optional[str] = Field(default=None, max_length=MAX_CHAT_TURN_LEN)
    sourceId: Optional[str] = Field(default=None, max_length=128)
    url: Optional[str] = Field(default=None, max_length=MAX_QUERY_LEN)
    title: Optional[str] = Field(default=None, max_length=500)


class FollowUpChatTurn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: Optional[str] = Field(default=None, max_length=128)
    role: str = Field(max_length=20, description="'user' or 'assistant'")
    content: Optional[str] = Field(
        default="", max_length=MAX_CHAT_TURN_LEN, description="Message content"
    )
    text: Optional[str] = Field(
        default=None, max_length=MAX_CHAT_TURN_LEN, description="Optional alias for content"
    )
    parts: Optional[List[FollowUpChatPart]] = Field(
        default=None,
        max_length=50,
        description="Optional AI SDK UIMessage parts list",
    )

    @model_validator(mode="after")
    def validate_combined_parts_length(self) -> "FollowUpChatTurn":
        if self.parts:
            total_parts_len = sum(len(p.text or "") for p in self.parts)
            if total_parts_len > MAX_CHAT_TURN_LEN:
                raise ValueError(
                    f"Combined parts text exceeds maximum length of {MAX_CHAT_TURN_LEN} characters."
                )
        return self


class FollowUpChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: Optional[str] = Field(default=None, max_length=MAX_REPORT_ID_LEN)
    reportId: Optional[str] = Field(default=None, max_length=MAX_REPORT_ID_LEN)
    report_id: Optional[str] = Field(default=None, max_length=MAX_REPORT_ID_LEN)
    topic_or_claim: Optional[str] = Field(
        default="General Inquiry",
        max_length=MAX_QUERY_LEN,
        description="The active investigation query or topic",
    )
    topicOrClaim: Optional[str] = Field(
        default=None, max_length=MAX_QUERY_LEN, description="CamelCase alias for topic_or_claim"
    )
    activeTopic: Optional[str] = Field(
        default=None, max_length=MAX_QUERY_LEN, description="Active investigation topic label"
    )
    category: Optional[str] = Field(
        default="All Categories",
        max_length=MAX_CATEGORY_LEN,
        description="Disciplinary domain category",
    )
    question: Optional[str] = Field(
        default="",
        max_length=MAX_CHAT_QUESTION_LEN,
        description="The user's specific follow-up question",
    )
    history: List[FollowUpChatTurn] = Field(
        default_factory=list,
        max_length=MAX_CHAT_HISTORY_ITEMS,
        description="Previous chat messages for continuity",
    )
    messages: Optional[List[FollowUpChatTurn]] = Field(
        default=None,
        max_length=MAX_CHAT_HISTORY_ITEMS,
        description="Optional AI SDK UIMessage list alias for history",
    )
    turns: Optional[List[FollowUpChatTurn]] = Field(
        default=None,
        max_length=MAX_CHAT_HISTORY_ITEMS,
        description="Optional alias for history",
    )
    context_summary: Optional[str] = Field(
        default=None,
        max_length=MAX_CONTEXT_SUMMARY_LEN,
        description="Optional summary or verdict context from the active investigation",
    )
    contextSummary: Optional[str] = Field(
        default=None,
        max_length=MAX_CONTEXT_SUMMARY_LEN,
        description="CamelCase alias for context_summary",
    )
    verifiedCitations: List[VerifiedChatCitation] = Field(
        default_factory=list,
        max_length=MAX_VERIFIED_CITATIONS,
        description="Verified citations from the active dossier or search briefing",
    )
    verified_citations: Optional[List[VerifiedChatCitation]] = Field(
        default=None,
        max_length=MAX_VERIFIED_CITATIONS,
        description="Snake-case alias for verifiedCitations",
    )


class ChatSourceLink(BaseModel):
    title: str
    url: str
    sourceName: str
    interpretationNote: str


class CitedSourceIndex(BaseModel):
    citation_index: int
    interpretation_note: str = ""


class FollowUpChatLLMOutput(BaseModel):
    answer: str
    cited_sources: List[CitedSourceIndex] = Field(default_factory=list)


class FollowUpChatResponse(BaseModel):
    answer: str = Field(
        description="Natural, conversational answer to the user's follow-up question based on the active sources"
    )
    reply: Optional[str] = Field(default=None, description="Alias for answer")
    sources: List[ChatSourceLink] = Field(
        default_factory=list,
        description="Verified source links mapped directly from the active investigation citations",
    )


# ---- Universal Search Briefing Models (/api/v1/search/briefing) ----


class SearchBriefingRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    query: str = Field(default="", max_length=MAX_QUERY_LEN)
    category: str = Field(default="All Categories", max_length=MAX_CATEGORY_LEN)


BriefingRequest = SearchBriefingRequest


class SearchSource(BaseModel):
    title: str
    url: Optional[str] = None
    author: Optional[str] = None
    year: Optional[Union[str, int]] = None
    sourceType: str = "Paper"
    origin: str = ""
    contentGranularity: ContentGranularity = "abstract"
    snippet: str = ""
    groundingTier: Optional[GroundingTier] = None

    @field_validator("url", mode="before")
    @classmethod
    def validate_source_url(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_http_url(value)


class GroundedBriefingLLMOutput(BaseModel):
    summary: str
    keyTakeaways: List[str] = Field(default_factory=list)
    relatedTopics: List[str] = Field(default_factory=list)


class UniversalSearchResponse(BaseModel):
    reportId: str
    query: str
    category: str = "All Categories"
    timestamp: str
    retrievalStatus: RetrievalStatus
    summary: str
    keyTakeaways: List[str] = Field(default_factory=list)
    sources: List[SearchSource] = Field(default_factory=list)
    relatedTopics: List[str] = Field(default_factory=list)
    coverage: List[CoverageEntry] = Field(default_factory=list)
    groundingMetadata: GroundingMetadata = Field(default_factory=GroundingMetadata)


class SearchBriefingEnvelope(BaseModel):
    """Response envelope returned by POST /api/v1/search/briefing."""

    searchResult: UniversalSearchResponse


# ---- 4-Pillar Cross-Verify Evaluation Models (/api/v1/evaluate) ----


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claim: Optional[str] = Field(default=None, max_length=MAX_QUERY_LEN)
    query: Optional[str] = Field(default=None, max_length=MAX_QUERY_LEN)
    category: str = Field(default="All Categories", max_length=MAX_CATEGORY_LEN)
    run_rag: bool = True


class DomainExpansionModel(BaseModel):
    academicVector: str = ""
    scripturalVector: str = ""
    manuscriptVector: str = ""
    esotericVector: str = ""
    academicTerms: List[str] = Field(default_factory=list)
    scripturalRootsAndStrongNumbers: List[str] = Field(default_factory=list)
    manuscriptArtifactsAndShelfmarks: List[str] = Field(default_factory=list)
    esotericMotifIndexCodes: List[str] = Field(default_factory=list)


class VerdictModel(BaseModel):
    epistemologicalStance: Literal[
        "Scientifically Supported",
        "Scientifically Proven",
        "Historically Supported",
        "Historically Debunked",
        "Scholarly Consensus",
        "Scholarly Debate",
        "Scripturally Supported",
        "Allegorical / Symbolic",
        "Syncretic Origin",
        "Archaeological Ambiguity",
        "Unverifiable Metaphysical Claim",
        "Insufficient Evidence",
    ]
    confidenceScore: Optional[int] = Field(default=None, ge=0, le=100)
    confidenceLabel: Literal[
        "Very High",
        "High",
        "Moderate",
        "Low",
        "Inconclusive",
        "Insufficient Evidence",
        "Metaphysical Boundary",
    ]
    executiveSummary: str
    falsifiabilityStatus: Literal[
        "Empirically Falsifiable",
        "Historically Testable",
        "Unverifiable Metaphysical",
        "Partially Testable Archeological",
        "Textual / Interpretive",
    ]
    strictHierarchyAudit: str = ""
    syncretismRootSummary: Optional[str] = None


class SourceCitationModel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    pillar: PillarName
    tier: int = Field(default=2, ge=1, le=4)
    tierLabel: str = ""
    title: str
    authorOrSource: str = ""
    yearOrEra: str = ""
    work: str = ""
    manuscriptOrCatalogId: Optional[str] = None
    primaryExcerpt: str = ""
    surroundingContext: str = ""
    extendedContextWindow: str = ""
    precedingTwoParagraphs: Optional[List[str]] = None
    followingTwoParagraphs: Optional[List[str]] = None
    bm25Score: Optional[float] = None
    denseVectorScore: Optional[float] = None
    crossEncoderScore: Optional[float] = None
    translationNotes: Optional[str] = None
    stance: Optional[SourceStance] = None
    groundingTier: GroundingTier = "Unverified Lead"
    contentGranularity: ContentGranularity = "abstract"
    verificationStatus: Optional[
        Literal[
            "Verified Direct Quote",
            "Grounded Summary (Abstract/Snippet Only)",
            "Verified Retrieved",
            "Unverified (Model Memory)",
            "Unverified Lead",
            "Curated Archive",
        ]
    ] = None
    quoteVerified: bool = False
    urlOrArchiveRef: Optional[str] = Field(
        default=None,
        description="Verified http/https URL if retrieved, otherwise null",
    )
    onlineSourceUrl: Optional[str] = Field(
        default=None,
        description="Verified http/https URL if retrieved, otherwise null",
    )
    sourcePlatform: Optional[str] = None
    methodologyOrProvenance: Optional[str] = None
    physicalLocationId: Optional[str] = None

    @field_validator("urlOrArchiveRef", "onlineSourceUrl", mode="before")
    @classmethod
    def validate_optional_url(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_http_url(value)


class PillarEvaluationModel(BaseModel):
    stanceSummary: str
    confidenceScore: Optional[int] = Field(default=None, ge=0, le=100)
    evidenceStatus: PillarEvidenceStatus = "Insufficient Evidence"
    keyFindings: List[str] = Field(default_factory=list)
    sources: List[SourceCitationModel] = Field(default_factory=list)
    unverifiedLeads: List[SourceCitationModel] = Field(default_factory=list)


class FourPillarsModel(BaseModel):
    academic: PillarEvaluationModel
    historical: PillarEvaluationModel
    scriptural: PillarEvaluationModel
    esoteric: PillarEvaluationModel


class PhysicalManuscriptLocationModel(BaseModel):
    id: str
    manuscriptName: str
    shelfmark: Optional[str] = None
    institutionName: str
    city: str
    country: str
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    accessStatus: Optional[str] = None
    digitalScanUrl: Optional[str] = None
    googleMapsUrl: Optional[str] = None
    historicalSignificance: str = ""
    associatedPillar: PillarName

    @field_validator("digitalScanUrl", "googleMapsUrl", mode="before")
    @classmethod
    def validate_location_urls(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_http_url(value)


class RecommendedBookModel(BaseModel):
    title: str
    author: str
    era: Literal["Early Classical Scholar", "Modern Academic Scholar"]
    centuryOrYear: str
    keyWork: str
    relevanceExplanation: str
    archiveOrSearchUrl: Optional[str] = None
    citationStyle: Optional[str] = None

    @field_validator("archiveOrSearchUrl", mode="before")
    @classmethod
    def validate_book_url(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_http_url(value)


class TimelineNodeModel(BaseModel):
    yearOrEra: str
    eraOrder: int
    title: str
    civilizationOrTradition: str
    description: str
    keyArtifactOrManuscript: str = ""
    evolutionVector: str = ""


class EtymologyItemModel(BaseModel):
    rootTerm: str
    language: str
    literalMeaning: str
    historicalDrift: str


class SearchOptimizationTelemetryModel(BaseModel):
    hybridCandidatesFetched: int = 0
    bm25SparseWeight: float = 0.0
    denseVectorWeight: float = 0.0
    crossEncoderModel: Optional[str] = None
    noiseDiscardPercentage: Optional[float] = None
    survivingPrecisionChunks: int = 0
    contextWindowRadiusParagraphs: int = 2


class ProphecyReportLLMOutput(BaseModel):
    entityType: Optional[EntityType] = None
    quickKnowledgeSummary: str = ""
    domainExpansion: Optional[DomainExpansionModel] = None
    verdict: VerdictModel
    pillars: FourPillarsModel
    physicalManuscriptLocations: List[PhysicalManuscriptLocationModel] = Field(default_factory=list)
    recommendedBooks: List[RecommendedBookModel] = Field(default_factory=list)
    timeline: List[TimelineNodeModel] = Field(default_factory=list)
    etymologyAndLinguisticRoots: List[EtymologyItemModel] = Field(default_factory=list)
    criticalCounterarguments: List[str] = Field(default_factory=list)
    openScholarlyQuestions: List[str] = Field(default_factory=list)


class ProphecyReportResponse(ProphecyReportLLMOutput):
    """Response-model-friendly representation of a completed 4-pillar evaluation report."""

    model_config = ConfigDict(extra="allow")

    id: str
    query: str
    category: str = "All Categories"
    timestamp: str
    coverage: List[CoverageEntry] = Field(default_factory=list)
    groundingMetadata: Optional[GroundingMetadata] = None
    searchOptimizationTelemetry: Optional[SearchOptimizationTelemetryModel] = None
