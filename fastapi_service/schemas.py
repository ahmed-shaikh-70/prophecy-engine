from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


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


class SourceLink(BaseModel):
    title: str = Field(description="Title of the source document, book, or archive")
    url: str = Field(description="Direct URL link to the source")
    source_name: str = Field(description="Platform, repository, or author name")
    interpretation_note: str = Field(
        description="How the answer is sourced, based, or interpreted from this reference"
    )


class GeneralSearchSummary(BaseModel):
    summary: str = Field(
        description="Gemini-style comprehensive summary explaining what the subject is, how it works/manifested, and where it is historically or geographically situated"
    )
    sources: List[SourceLink] = Field(
        description="Relevant web, archive, or scholarly source links supporting the summary"
    )


class VerifiedChatCitation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: Optional[str] = None
    title: str = ""
    authorOrSource: Optional[str] = None
    work: Optional[str] = None
    yearOrEra: Optional[str] = None
    pillar: Optional[str] = None
    tierLabel: Optional[str] = None
    stance: Optional[str] = None
    excerpt: Optional[str] = None
    url: Optional[str] = None
    sourcePlatform: Optional[str] = None


class FollowUpChatTurn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: str = Field(description="'user' or 'assistant'")
    content: str = Field(default="", description="Message content")
    text: Optional[str] = Field(default=None, description="Optional alias for content")


class FollowUpChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    topic_or_claim: Optional[str] = Field(
        default="General Historical Inquiry",
        description="The active investigation query or topic",
    )
    topicOrClaim: Optional[str] = Field(
        default=None, description="CamelCase alias for topic_or_claim"
    )
    category: Optional[str] = Field(
        default="Occult History", description="Disciplinary domain category"
    )
    question: Optional[str] = Field(
        default="", description="The user's specific follow-up question"
    )
    history: List[FollowUpChatTurn] = Field(
        default_factory=list,
        description="Previous chat messages for personalized continuity",
    )
    messages: Optional[List[FollowUpChatTurn]] = Field(
        default=None, description="Optional alias for history"
    )
    context_summary: Optional[str] = Field(
        None, description="Optional summary or verdict context from the active investigation"
    )
    contextSummary: Optional[str] = Field(
        None, description="CamelCase alias for context_summary"
    )
    verifiedCitations: List[VerifiedChatCitation] = Field(
        default_factory=list,
        description="Verified citations from the active dossier or search briefing",
    )
    verified_citations: Optional[List[VerifiedChatCitation]] = Field(
        default=None,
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


class BriefingRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    query: str = ""
    category: str = "General Inquiry"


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


class FastSearchLLMOutput(BaseModel):
    query: str
    category: str
    summary: str
    keyTakeaways: List[str]
    googleResults: List[BriefingGoogleResult]
    recommendedSources: List[BriefingRecommendedSource]
    relatedTopics: List[str]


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

    claim: Optional[str] = None
    query: Optional[str] = None
    category: str = "Occult History"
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
    epistemologicalStance: str
    confidenceScore: int
    confidenceLabel: str
    executiveSummary: str
    falsifiabilityStatus: str
    strictHierarchyAudit: str
    syncretismRootSummary: str


class SourceCitationModel(BaseModel):
    id: str
    pillar: str
    tier: int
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
    stance: str
    urlOrArchiveRef: Optional[str] = None
    onlineSourceUrl: Optional[str] = None
    sourcePlatform: Optional[str] = None
    methodologyOrProvenance: Optional[str] = None
    physicalLocationId: Optional[str] = None


class PillarEvaluationModel(BaseModel):
    stanceSummary: str
    confidenceScore: int
    evidenceStatus: str
    keyFindings: List[str]
    sources: List[SourceCitationModel]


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
    latitude: float
    longitude: float
    accessStatus: str
    digitalScanUrl: Optional[str] = None
    googleMapsUrl: str
    historicalSignificance: str
    associatedPillar: str


class RecommendedBookModel(BaseModel):
    title: str
    author: str
    era: str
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
    entityType: str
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

    query: str = Field(min_length=2)
    lexeme: Optional[str] = None
    stratum: Optional[str] = None
    category: Optional[str] = "Occult History"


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


class LinguisticRootsResponse(BaseModel):
    query: str
    lexeme: Optional[str] = None
    source: str
    roots: List[LinguisticRootItem]
