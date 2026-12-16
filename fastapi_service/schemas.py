from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlsplit
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_QUERY_LEN = 2000
MAX_REPORT_ID_LEN = 256
MAX_CATEGORY_LEN = 100
MAX_LEXEME_LEN = 200
MAX_CHAT_QUESTION_LEN = 4000
MAX_CHAT_TURN_LEN = 12000
MAX_CONTEXT_SUMMARY_LEN = 8000
MAX_CHAT_HISTORY_ITEMS = 20
MAX_VERIFIED_CITATIONS = 40


def _validate_optional_http_url(value: Optional[str]) -> Optional[str]:
    """Validate that a non-empty URL string is a well-formed http or https URL."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if len(raw) > MAX_QUERY_LEN:
        raise ValueError(f"URL exceeds maximum length of {MAX_QUERY_LEN} characters.")
    if any(ch.isspace() or ord(ch) < 32 for ch in raw):
        raise ValueError("URL must not contain whitespace or control characters.")
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("URL scheme must be http or https.")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("URL must include a valid hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL must not contain embedded userinfo credentials.")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("URL contains an invalid port.") from exc
    return raw


class CrossLinguisticExpansion(BaseModel):
    academic_terminology: List[str] = Field(
        default_factory=list,
        description="Archaeological, anthropological, geological, and scientific terminology (e.g. 'combustion plasma physics', 'pre-Islamic Arabian animism anthropology')",
    )
    scriptural_roots_and_concordance: List[str] = Field(
        default_factory=list,
        description="Exact linguistic root words: Arabic triliteral roots, Hebrew Strong's Concordance numbers, Greek terms, and exact canonical citations",
    )
    manuscript_codices_and_artifacts: List[str] = Field(
        default_factory=list,
        description="Specific ancient artifacts, cuneiform tablets, museum shelfmarks, or codices (e.g. 'Enuma Elish', 'Dead Sea Scrolls', 'British Museum BM 38283')",
    )
    esoteric_folklore_motifs: List[str] = Field(
        default_factory=list,
        description="Folkloric motif classifications such as Stith Thompson Motif Index codes (e.g. 'A1010 Deluge', 'F400 Spirits and Demons')",
    )


class SubQueries(BaseModel):
    academic_literature: str = Field(
        description="Expanded query for Academic Literature using archaeological/anthropological/scientific terminology"
    )
    historical_manuscripts: str = Field(
        description="Expanded query for Historical Manuscripts using specific artifact names, tablets, codices, and museum shelfmarks"
    )
    scriptural_texts: str = Field(
        description="Expanded query for Scriptural/Classical Texts using Arabic triliteral roots, Hebrew Strong's Concordance numbers, Greek terms, and verse citations"
    )
    esoteric_origins: str = Field(
        description="Expanded query for Esoteric/Folklore Origins using Stith Thompson Motif Index codes and grimoire traditions"
    )


class IntentRouterResponse(BaseModel):
    execution_path: str = Field(
        description="Either 'GENERAL_SEARCH' or 'PROPHECY_EVALUATION'"
    )
    sub_queries: Optional[SubQueries] = Field(
        None,
        description="The 4 domain-expanded search vectors if execution_path is PROPHECY_EVALUATION",
    )
    domain_vocabulary_mapping: Optional[CrossLinguisticExpansion] = Field(
        None,
        description="Cross-linguistic vocabulary mapping across Academic, Scriptural, Manuscript, and Esoteric domains",
    )
    general_query: Optional[str] = Field(
        None,
        description="The standardized query if execution_path is GENERAL_SEARCH",
    )


class RagDocument(BaseModel):
    source: str
    content: str
    paragraphs: List[str] = Field(
        default_factory=list,
        description="Ordered paragraphs of the document used for +/- 2 paragraph Context Window Inflation",
    )
    metadata: Dict[str, Any]


class InflatedContextChunk(BaseModel):
    chunk_id: str
    source: str
    pillar: str
    title: str
    url: Optional[str] = None
    bm25_sparse_score: float = Field(description="BM25 sparse keyword/citation match score")
    dense_vector_score: float = Field(description="Dense vector semantic similarity score")
    hybrid_rrf_score: float = Field(
        description="Combined Hybrid Reciprocal Rank Fusion (BM25 + Dense) score"
    )
    cross_encoder_score: float = Field(
        description="Cross-Encoder logical relevance score comparing claim vs paragraph side-by-side"
    )
    preceding_2_paragraphs: List[str] = Field(
        default_factory=list,
        description="2 paragraphs immediately preceding the matched paragraph",
    )
    matched_paragraph: str = Field(description="The core matched paragraph")
    following_2_paragraphs: List[str] = Field(
        default_factory=list,
        description="2 paragraphs immediately following the matched paragraph",
    )
    inflated_window_text: str = Field(
        description="Full hermeneutic 5-paragraph window (preceding 2 + matched + following 2)"
    )


class PipelineOptimizationStats(BaseModel):
    total_paragraphs_fetched: int
    hybrid_candidates_evaluated: int
    noise_discard_percentage: float = Field(
        description="Percentage of irrelevant API noise discarded by Cross-Encoder (target ~85%)"
    )
    discarded_chunk_count: int
    surviving_precision_chunks: int
    reranker_model: str


class RagVerdict(BaseModel):
    stance_verdict: str
    context_used: List[str]
    inflated_chunks: List[InflatedContextChunk] = Field(default_factory=list)
    optimization_stats: Optional[PipelineOptimizationStats] = None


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
        default="General Historical Inquiry",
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
        default="Occult History",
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
        description="Previous chat messages for personalized continuity",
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
        description="Natural, conversational answer to the user's follow-up question based on the conversation history"
    )
    reply: Optional[str] = Field(default=None, description="Alias for answer")
    sources: List[ChatSourceLink] = Field(
        default_factory=list,
        description="Verified source links mapped directly from the active investigation citations",
    )


# ---- Fast Knowledge Briefing Models (/api/v1/search/briefing) ----


class SearchBriefingRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    query: str = Field(default="", max_length=MAX_QUERY_LEN)
    category: str = Field(default="General Inquiry", max_length=MAX_CATEGORY_LEN)


BriefingRequest = SearchBriefingRequest


class BriefingGoogleResult(BaseModel):
    title: str
    url: str
    snippet: str
    sourceName: str
    dateOrYear: Optional[str] = None
    type: Optional[str] = None


class BriefingRecommendedSource(BaseModel):
    title: str
    author: str
    type: Optional[str] = None
    work: str
    description: str
    url: Optional[str] = None


class GroundedBriefingLLMOutput(BaseModel):
    summary: str
    keyTakeaways: List[str]
    relatedTopics: List[str]


# ---- NLI Stance Classification Models (/api/v1/verify-myth) ----


class NLIStanceItem(BaseModel):
    item_index: int
    stance: Literal["SUPPORTS", "REFUTES", "NUANCED", "UNRELATED"]
    stance_confidence: float = Field(ge=0.0, le=1.0)
    evidence_quote: str = Field(
        description="Verbatim substring copied directly from the source text, or empty if UNRELATED"
    )


class NLIStanceBatchResponse(BaseModel):
    classifications: List[NLIStanceItem]


# ---- 4-Pillar Evaluation Models (/api/v1/evaluate) ----


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claim: Optional[str] = Field(default=None, max_length=MAX_QUERY_LEN)
    query: Optional[str] = Field(default=None, max_length=MAX_QUERY_LEN)
    category: str = Field(default="Occult History", max_length=MAX_CATEGORY_LEN)
    run_rag: bool = True


class DomainExpansionModel(BaseModel):
    academicVector: str
    scripturalVector: str
    manuscriptVector: str
    esotericVector: str
    academicTerms: List[str]
    scripturalRootsAndStrongNumbers: List[str]
    manuscriptArtifactsAndShelfmarks: List[str]
    esotericMotifIndexCodes: List[str]


class VerdictModel(BaseModel):
    epistemologicalStance: Literal[
        "Unverifiable Metaphysical Claim",
        "Scientifically Proven",
        "Historically Debunked",
        "Allegorical / Symbolic",
        "Scripturally Supported",
        "Syncretic Origin",
        "Archaeological Ambiguity",
    ]
    confidenceScore: int = Field(ge=0, le=100)
    confidenceLabel: Literal[
        "Very High",
        "High",
        "Moderate",
        "Inconclusive",
        "Metaphysical Boundary",
    ]
    executiveSummary: str
    falsifiabilityStatus: Literal[
        "Empirically Falsifiable",
        "Historically Testable",
        "Unverifiable Metaphysical",
        "Partially Testable Archeological",
    ]
    strictHierarchyAudit: str
    syncretismRootSummary: str


class SourceCitationModel(BaseModel):
    id: str
    pillar: Literal["academic", "historical", "scriptural", "esoteric"]
    tier: int = Field(ge=1, le=4)
    tierLabel: str
    title: str
    authorOrSource: str
    yearOrEra: str
    work: str
    manuscriptOrCatalogId: Optional[str] = None
    primaryExcerpt: str
    surroundingContext: str
    extendedContextWindow: str
    precedingTwoParagraphs: Optional[List[str]] = None
    followingTwoParagraphs: Optional[List[str]] = None
    bm25Score: Optional[float] = None
    denseVectorScore: Optional[float] = None
    crossEncoderScore: Optional[float] = None
    translationNotes: Optional[str] = None
    stance: Literal["Supports", "Refutes", "Provides Context", "Debunked"]
    verificationStatus: Optional[
        Literal[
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
    confidenceScore: int = Field(ge=0, le=100)
    evidenceStatus: str
    keyFindings: List[str]
    sources: List[SourceCitationModel]
    unverifiedLeads: List[SourceCitationModel] = Field(default_factory=list)


class FourPillarsModel(BaseModel):
    academic: PillarEvaluationModel
    historical: PillarEvaluationModel
    scriptural: PillarEvaluationModel
    esoteric: PillarEvaluationModel


class PhysicalManuscriptLocationModel(BaseModel):
    id: str
    manuscriptName: str
    shelfmark: str
    institutionName: str
    city: str
    country: str
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    accessStatus: str
    digitalScanUrl: Optional[str] = None
    googleMapsUrl: str
    historicalSignificance: str
    associatedPillar: Literal["academic", "historical", "scriptural", "esoteric"]


class RecommendedBookModel(BaseModel):
    title: str
    author: str
    era: Literal["Early Classical Scholar", "Modern Academic Scholar"]
    centuryOrYear: str
    keyWork: str
    relevanceExplanation: str
    archiveOrSearchUrl: Optional[str] = None
    citationStyle: Optional[str] = None


class TimelineNodeModel(BaseModel):
    yearOrEra: str
    eraOrder: int
    title: str
    civilizationOrTradition: str
    description: str
    keyArtifactOrManuscript: str
    evolutionVector: str


class EtymologyItemModel(BaseModel):
    rootTerm: str
    language: str
    literalMeaning: str
    historicalDrift: str


class ProphecyReportLLMOutput(BaseModel):
    entityType: Literal[
        "Mystical Figure",
        "Occult Process / Ritual",
        "Mystical Concept",
        "Manuscript / Artifact",
        "Entity / Spirit",
    ]
    quickKnowledgeSummary: str
    domainExpansion: Optional[DomainExpansionModel] = None
    verdict: VerdictModel
    pillars: FourPillarsModel
    physicalManuscriptLocations: List[PhysicalManuscriptLocationModel]
    recommendedBooks: List[RecommendedBookModel]
    timeline: List[TimelineNodeModel]
    etymologyAndLinguisticRoots: List[EtymologyItemModel]
    criticalCounterarguments: List[str]
    openScholarlyQuestions: List[str]


# ---- Linguistic Roots Models (/api/v1/linguistic-roots) ----


class LinguisticRootsRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    query: str = Field(min_length=2, max_length=MAX_QUERY_LEN)
    lexeme: Optional[str] = Field(default=None, max_length=MAX_LEXEME_LEN)
    stratum: Optional[str] = Field(default=None, max_length=50)
    category: Optional[str] = Field(default="Occult History", max_length=MAX_CATEGORY_LEN)

    @field_validator("query")
    @classmethod
    def validate_non_blank_query(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if len(cleaned) < 2:
            raise ValueError("query must contain at least 2 non-whitespace characters.")
        return cleaned


class LinguisticRootItem(BaseModel):
    term: str
    stratum: str
    period: str
    rootEtymology: str
    originalMeaning: str
    modernDriftMeaning: str
    driftDelta: str
    scholarQuery: Optional[str] = None


class LinguisticRootsLLMOutput(BaseModel):
    roots: List[LinguisticRootItem]


class LinguisticEvidenceSource(BaseModel):
    title: str
    url: Optional[str] = None
    source: str
    snippet: str = ""


class LinguisticRootsResponse(BaseModel):
    query: str
    lexeme: Optional[str] = None
    source: str
    roots: List[LinguisticRootItem]
    evidenceSources: List[LinguisticEvidenceSource] = Field(default_factory=list)
