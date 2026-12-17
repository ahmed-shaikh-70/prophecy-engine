import logging
import re
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union

from ..schemas import RagDocument, SubQueries
from .arxiv import search_arxiv_async
from .base import AdapterOutcome, gather_with_soft_deadline
from .crossref import search_crossref_async
from .europe_pmc import search_europe_pmc_async
from .google_books import is_google_books_enabled, search_google_books_async
from .internet_archive import search_internet_archive_async
from .openalex import search_openalex_async
from .relevance import deduplicate_documents, distill_query
from .semantic_scholar import is_semantic_scholar_enabled, search_semantic_scholar_async
from .wikimedia import search_wikipedia_async, search_wikisource_async

logger = logging.getLogger(__name__)

RetrievalMode = Literal["search", "cross_verify", "pillars", "rescue"]

DEFAULT_SEARCH_DEADLINE_S = 6.0
DEFAULT_CROSS_VERIFY_DEADLINE_S = 12.0

AdapterCallable = Callable[..., Awaitable[AdapterOutcome]]

ADAPTER_DISPLAY_NAMES: Dict[str, str] = {
    "wikipedia": "Wikipedia",
    "wikisource": "Wikisource",
    "openalex": "OpenAlex",
    "crossref": "Crossref",
    "arxiv": "arXiv",
    "europe_pmc": "Europe PMC",
    "internet_archive": "Internet Archive",
    "semantic_scholar": "Semantic Scholar",
    "google_books": "Google Books",
}

ADAPTER_FUNCTIONS: Dict[str, AdapterCallable] = {
    "wikipedia": search_wikipedia_async,
    "wikisource": search_wikisource_async,
    "openalex": search_openalex_async,
    "crossref": search_crossref_async,
    "arxiv": search_arxiv_async,
    "europe_pmc": search_europe_pmc_async,
    "internet_archive": search_internet_archive_async,
    "semantic_scholar": search_semantic_scholar_async,
    "google_books": search_google_books_async,
}

# Declarative per-pillar routing table
PILLAR_ADAPTERS: Dict[str, Tuple[str, ...]] = {
    "academic": ("openalex", "arxiv", "europe_pmc"),
    "historical": ("wikipedia", "crossref", "internet_archive", "wikisource"),
    "scriptural": ("wikisource", "wikipedia", "crossref"),
    "esoteric": ("wikipedia", "wikisource", "internet_archive", "openalex"),
}

PILLAR_META: Dict[str, Tuple[str, int]] = {
    "academic": ("Academic Literature", 0),
    "historical": ("Historical Manuscripts", 1),
    "scriptural": ("Scriptural/Classical Texts", 2),
    "esoteric": ("Esoteric/Folklore Origins", 3),
}

# Declarative query classifiers for search mode
_STEM_QUERY_RE = re.compile(
    r"\b("
    r"physics|quantum|relativity|gravity|black\s+hole|cosmology|astronomy|astrophysics|"
    r"algorithm|machine\s+learning|deep\s+learning|neural|transformer|llm|cryptography|"
    r"mathematics|theorem|calculus|topology|probability|statistics|comput(?:ing|ation)|"
    r"chemistry|chemical|molecule|molecular|polymer|catalyst|thermodynamics|"
    r"semiconductor|superconduct\w*|fusion|fission|laser|photon|electron|particle|"
    r"robotics|aerodynamics|materials?\s+science|climate|geology|tectonic|"
    r"crispr|genome|genomic|genetic|dna|rna|mrna|protein|biotech|biology|evolution"
    r")\b",
    flags=re.IGNORECASE,
)

_BIOMED_QUERY_RE = re.compile(
    r"\b("
    r"crispr|cas9|gene|genes|genetic|genome|genomic|dna|rna|mrna|protein|enzyme|"
    r"cell|cellular|cancer|tumor|oncology|disease|disorder|syndrome|pathology|"
    r"medicine|medical|clinical|trial|drug|pharmacology|therapy|therapeutic|treatment|"
    r"vaccine|vaccination|virus|viral|bacteria|bacterial|pathogen|microbiome|"
    r"immune|immunology|antibody|neuron|neuroscience|brain|cardiology|epidemiology|"
    r"metabolism|insulin|antibiotic|physiology|anatomy|biomedical|biomarker"
    r")\b",
    flags=re.IGNORECASE,
)

_HUMANITIES_HISTORY_RELIGION_RE = re.compile(
    r"\b("
    r"history|historical|ancient|antiquity|medieval|renaissance|empire|dynasty|pharaoh|"
    r"archaeolog\w*|manuscript|scroll|scrolls|codex|codices|tablet|inscription|papyrus|"
    r"bible|biblical|quran|qur['’ʾ]?an|koran|torah|talmud|vedas|upanishad|sutra|gospel|"
    r"scripture|scriptural|testament|prophet|prophecy|theology|religion|religious|"
    r"islam\w*|christian\w*|jewish|judaism|hindu\w*|buddhis\w*|zoroastrian\w*|pagan|"
    r"jinn|djinn|angel|demon|deity|god|goddess|myth|mythology|folklore|legend|"
    r"hermes|trismegistus|emerald\s+tablet|alchem\w*|esoteric|occult|hermetic\w*|"
    r"gnostic\w*|kabbalah|grimoire|ritual|temple|mystic\w*|tarot|astrolog\w*|"
    r"sumerian|babylon\w*|mesopotam\w*|ugarit\w*|egypt\w*|greek|roman|canaan\w*|"
    r"qumran|nag\s+hammadi|apocrypha|dead\s+sea"
    r")\b",
    flags=re.IGNORECASE,
)


def is_adapter_available(adapter_key: str) -> bool:
    """Return True if an adapter is active (free adapters always True; optional ones need key)."""
    if adapter_key == "semantic_scholar":
        return is_semantic_scholar_enabled()
    if adapter_key == "google_books":
        return is_google_books_enabled()
    return adapter_key in ADAPTER_FUNCTIONS


def select_search_adapters(query: str) -> List[str]:
    """
    Declaratively select adapters for `search` mode:
    - Always: wikipedia, openalex
    - + arxiv for STEM-looking queries
    - + europe_pmc for bio/med queries
    - + wikisource, internet_archive, crossref for history/religion/mythology terms
    - Optional semantic_scholar / google_books only when their API keys are set
    """
    selected: List[str] = ["wikipedia", "openalex"]
    text = query or ""

    is_stem = bool(_STEM_QUERY_RE.search(text))
    is_biomed = bool(_BIOMED_QUERY_RE.search(text))
    is_humanities = bool(_HUMANITIES_HISTORY_RELIGION_RE.search(text))

    if is_stem:
        selected.append("arxiv")
    if is_biomed:
        selected.append("europe_pmc")
    if is_humanities:
        for key in ("wikisource", "internet_archive", "crossref"):
            if key not in selected:
                selected.append(key)

    if is_semantic_scholar_enabled() and (is_stem or is_biomed or not is_humanities):
        selected.append("semantic_scholar")
    if is_google_books_enabled() and is_humanities:
        selected.append("google_books")

    return selected


def _resolve_pillar_queries(
    query: str,
    pillar_queries: Optional[Union[SubQueries, Dict[str, str]]],
) -> Dict[str, str]:
    """Normalize SubQueries or dict into canonical 4-pillar query strings."""
    base = distill_query(query) or (query or "").strip()

    if isinstance(pillar_queries, SubQueries):
        return {
            "academic": (pillar_queries.academic_literature or base).strip(),
            "historical": (pillar_queries.historical_manuscripts or base).strip(),
            "scriptural": (pillar_queries.scriptural_texts or base).strip(),
            "esoteric": (pillar_queries.esoteric_origins or base).strip(),
        }

    if isinstance(pillar_queries, dict):
        return {
            "academic": str(
                pillar_queries.get("academic")
                or pillar_queries.get("academic_literature")
                or base
            ).strip(),
            "historical": str(
                pillar_queries.get("historical")
                or pillar_queries.get("historical_manuscripts")
                or base
            ).strip(),
            "scriptural": str(
                pillar_queries.get("scriptural")
                or pillar_queries.get("scriptural_texts")
                or base
            ).strip(),
            "esoteric": str(
                pillar_queries.get("esoteric")
                or pillar_queries.get("esoteric_origins")
                or base
            ).strip(),
        }

    # Neutral fallback expansion if pillar_queries omitted
    return {
        "academic": f"{base} study research".strip(),
        "historical": f"{base} history historical evidence".strip(),
        "scriptural": f"{base} scripture text tradition".strip(),
        "esoteric": f"{base} mythology folklore esoteric tradition".strip(),
    }


def _clone_doc_for_pillar(doc: RagDocument, pillar_display: str, sq_idx: int) -> RagDocument:
    meta = dict(doc.metadata or {})
    meta["pillar"] = pillar_display
    meta["sub_query_index"] = sq_idx
    return RagDocument(
        source=doc.source,
        content=doc.content,
        paragraphs=list(doc.paragraphs or []),
        metadata=meta,
    )


def _aggregate_coverage(
    outcomes_by_adapter: List[Tuple[str, AdapterOutcome]],
) -> List[Dict[str, Any]]:
    """
    Produce one deduplicated coverage entry `{source, status, count}` per unique adapter.
    Status precedence: ok > empty > timeout > error.
    """
    status_rank = {"ok": 3, "empty": 2, "timeout": 1, "error": 0}
    by_source: Dict[str, Dict[str, Any]] = {}
    unique_urls: Dict[str, set[str]] = {}
    order: List[str] = []

    for adapter_key, outcome in outcomes_by_adapter:
        source_name = outcome.source or ADAPTER_DISPLAY_NAMES.get(adapter_key, adapter_key)
        if source_name not in by_source:
            order.append(source_name)
            by_source[source_name] = {
                "source": source_name,
                "status": outcome.status,
                "count": 0,
            }
            unique_urls[source_name] = set()

        for doc in outcome.documents:
            key = (
                (doc.metadata or {}).get("url")
                or (doc.metadata or {}).get("title")
                or f"doc-{len(unique_urls[source_name])}"
            )
            unique_urls[source_name].add(str(key).strip().lower())

        entry = by_source[source_name]
        entry["count"] = len(unique_urls[source_name])
        if entry["count"] > 0:
            entry["status"] = "ok"
        elif status_rank.get(outcome.status, 0) > status_rank.get(entry["status"], 0):
            entry["status"] = outcome.status

    return [by_source[name] for name in order]


async def retrieve(
    mode: RetrievalMode = "search",
    query: str = "",
    pillar_queries: Optional[Union[SubQueries, Dict[str, str]]] = None,
    deadline_s: Optional[float] = None,
    *,
    adapters: Optional[Sequence[str]] = None,
) -> Tuple[List[RagDocument], List[Dict[str, Any]]]:
    """
    Declarative async-only retrieval entrypoint over `evidence_broker`.

    Args:
        mode: `"search"` (default, ~6s soft deadline), `"cross_verify"` / `"pillars"` (~12s soft deadline),
              or `"rescue"` (broadened adapter pass for relevance rescue, ~5s soft deadline).
        query: User's search query or claim.
        pillar_queries: Optional `SubQueries` or `dict` for `"cross_verify"` mode.
        deadline_s: Optional soft wall-clock deadline in seconds; returns partial completed results.
        adapters: Optional explicit override of adapter slugs for `"search"` / `"rescue"` mode.

    Returns:
        `(documents, coverage)` where `coverage` is a list of `{source, status, count}`.
    """
    norm_mode = (mode or "search").strip().lower()
    if norm_mode == "pillars":
        norm_mode = "cross_verify"

    if deadline_s is None:
        effective_deadline = (
            DEFAULT_CROSS_VERIFY_DEADLINE_S
            if norm_mode == "cross_verify"
            else DEFAULT_SEARCH_DEADLINE_S
        )
    else:
        effective_deadline = max(0.5, float(deadline_s))

    # Each individual adapter HTTP timeout is slightly tighter than overall soft deadline
    per_adapter_timeout = min(5.5, max(2.0, effective_deadline - 0.5))

    # Plan items: (adapter_key, search_query_str, [(pillar_display, sq_idx_or_None), ...])
    planned_calls: List[Tuple[str, str, List[Tuple[str, Optional[int]]]]] = []

    if norm_mode == "cross_verify":
        p_queries = _resolve_pillar_queries(query, pillar_queries)
        core_distilled = distill_query(query) or (query or "").strip()

        # Deduplicate identical (adapter_key, query) calls across pillars to stay fast and polite.
        # For Wikipedia and Wikisource, searching the clean core query yields far higher recall
        # than appending generic lens words ("scripture text tradition").
        call_index: Dict[Tuple[str, str], int] = {}

        for pillar_key, adapter_keys in PILLAR_ADAPTERS.items():
            pillar_display, sq_idx = PILLAR_META[pillar_key]
            active_keys = list(adapter_keys)
            if pillar_key == "academic" and is_semantic_scholar_enabled():
                active_keys.append("semantic_scholar")
            if pillar_key in ("historical", "scriptural") and is_google_books_enabled():
                active_keys.append("google_books")

            p_query = p_queries.get(pillar_key) or core_distilled
            for adapter_key in active_keys:
                if not is_adapter_available(adapter_key):
                    continue
                if adapter_key in ("wikipedia", "wikisource"):
                    adapter_query = core_distilled
                elif adapter_key == "arxiv":
                    # One request per user query; clean distilled core avoids filler noise
                    adapter_query = core_distilled
                else:
                    adapter_query = p_query

                if not adapter_query:
                    continue

                dedup_key = (adapter_key, adapter_query.lower())
                if dedup_key in call_index:
                    planned_calls[call_index[dedup_key]][2].append((pillar_display, sq_idx))
                else:
                    call_index[dedup_key] = len(planned_calls)
                    planned_calls.append((adapter_key, adapter_query, [(pillar_display, sq_idx)]))

    elif norm_mode == "rescue":
        search_q = (query or "").strip()
        selected = (
            list(adapters)
            if adapters is not None
            else ["wikipedia", "openalex", "crossref", "wikisource", "internet_archive"]
        )
        for adapter_key in selected:
            if is_adapter_available(adapter_key) and search_q:
                planned_calls.append((adapter_key, search_q, [("General", None)]))

    else:
        # Universal Search mode
        search_q = distill_query(query) or (query or "").strip()
        selected = list(adapters) if adapters is not None else select_search_adapters(query)
        for adapter_key in selected:
            if is_adapter_available(adapter_key) and search_q:
                planned_calls.append((adapter_key, search_q, [("General", None)]))

    if not planned_calls:
        return [], []

    coros: List[Awaitable[AdapterOutcome]] = []
    for adapter_key, adapter_query, targets in planned_calls:
        fn = ADAPTER_FUNCTIONS[adapter_key]
        primary_pillar = targets[0][0]
        coros.append(fn(adapter_query, primary_pillar, timeout=per_adapter_timeout))

    raw_results = await gather_with_soft_deadline(
        coros,
        deadline_s=effective_deadline,
        max_concurrency=8,
    )

    all_docs: List[RagDocument] = []
    outcomes_by_adapter: List[Tuple[str, AdapterOutcome]] = []

    for (adapter_key, _, targets), (completed, value) in zip(planned_calls, raw_results):
        display_name = ADAPTER_DISPLAY_NAMES.get(adapter_key, adapter_key)
        if not completed:
            outcome = AdapterOutcome(
                source=display_name,
                adapter=adapter_key,
                status="timeout",
                documents=[],
                error="Soft deadline exceeded",
            )
        elif isinstance(value, BaseException):
            outcome = AdapterOutcome(
                source=display_name,
                adapter=adapter_key,
                status="timeout" if isinstance(value, TimeoutError) else "error",
                documents=[],
                error=str(value),
            )
        elif isinstance(value, AdapterOutcome):
            outcome = value
        else:
            outcome = AdapterOutcome(
                source=display_name,
                adapter=adapter_key,
                status="error",
                documents=[],
                error="Unexpected adapter return type",
            )

        outcomes_by_adapter.append((adapter_key, outcome))

        for doc in outcome.documents:
            for pillar_display, sq_idx in targets:
                if sq_idx is None:
                    if isinstance(doc.metadata, dict):
                        doc.metadata.setdefault("pillar", pillar_display)
                    all_docs.append(doc)
                else:
                    all_docs.append(_clone_doc_for_pillar(doc, pillar_display, sq_idx))

    deduped_docs = deduplicate_documents(
        all_docs,
        per_pillar=(norm_mode == "cross_verify"),
    )
    coverage = _aggregate_coverage(outcomes_by_adapter)
    return deduped_docs, coverage
