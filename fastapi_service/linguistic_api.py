from typing import List, Optional

from fastapi import APIRouter, Request
from google.genai import types

from .config import get_genai_client, get_model_chain, with_retry
from .rate_limit import limiter
from .schemas import (
    LinguisticRootItem,
    LinguisticRootsLLMOutput,
    LinguisticRootsRequest,
    LinguisticRootsResponse,
)

router = APIRouter()

VALID_STRATA = ("Ancient", "Historic", "Exoteric", "Archaeological")


def _normalize_stratum(raw: str) -> str:
    low = (raw or "").strip().lower()
    for candidate in VALID_STRATA:
        if low == candidate.lower():
            return candidate
    if "archaeo" in low:
        return "Archaeological"
    if "esot" in low or "exot" in low or "occult" in low:
        return "Exoteric"
    if "histor" in low or "mediev" in low:
        return "Historic"
    return "Ancient"


def _build_fallback_roots(query: str, lexeme: Optional[str]) -> List[LinguisticRootItem]:
    subject = lexeme or (query.split()[0] if query.split() else "Proto-Lexeme")
    if lexeme:
        return [
            LinguisticRootItem(
                term=f"{lexeme} (Primary Philological Root)",
                stratum="Ancient",
                period="Earliest Attested Corpus",
                rootEtymology=f"Semitic / Classical Lexical Stratum for '{lexeme}'",
                originalMeaning=f'In its earliest attested horizon within "{query}", "{lexeme}" carried a concrete descriptive or liturgical sense anchored to local geography or ritual practice.',
                modernDriftMeaning=f'Later translations and secondary esoteric compendia generalized "{lexeme}" into a cosmic, mystical, or speculative label detached from original grammar.',
                driftDelta="82% Semantic Drift",
                scholarQuery=f"{lexeme} {query} etymology philology",
            ),
            LinguisticRootItem(
                term=f"{lexeme} (Commentarial Gloss)",
                stratum="Historic",
                period="Classical & Medieval Exegesis",
                rootEtymology="Secondary Scholastic Transmission",
                originalMeaning=f'Classical commentators treated "{lexeme}" inside theological or poetic genre conventions rather than literal material historiography.',
                modernDriftMeaning="Modern compilers strip the commentarial qualifier and cite the gloss as a literal historical witness.",
                driftDelta="74% Literalization",
                scholarQuery=f"{lexeme} classical commentary historiography",
            ),
            LinguisticRootItem(
                term=f"{lexeme} (Esoteric & Ritual Register)",
                stratum="Exoteric",
                period="Late Antique / Early Modern Compendia",
                rootEtymology="Syncretic Grimoire & Folklore Tradition",
                originalMeaning=f'Civic or devotional formulas involving "{lexeme}" functioned as public apotropaic or pedagogical expressions.',
                modernDriftMeaning="Recast by 19th–20th century revivalists as coded secret-society terminology.",
                driftDelta="86% Esoteric Inversion",
                scholarQuery=f"{lexeme} folklore motif index esotericism",
            ),
            LinguisticRootItem(
                term=f"{lexeme} (Epigraphic & Material Horizon)",
                stratum="Archaeological",
                period="Inscriptional & Stratigraphic Baseline",
                rootEtymology="Paleographic / Epigraphic Witness",
                originalMeaning=f'Material inscriptions referencing "{lexeme}" or cognate roots reflect standard regional administrative, dedicatory, or funerary usage.',
                modernDriftMeaning="Ambiguous or fragmentary readings are frequently extrapolated beyond excavated stratigraphic evidence.",
                driftDelta="88% Context Stripping",
                scholarQuery=f"{lexeme} epigraphy inscription archaeology",
            ),
        ]

    return [
        LinguisticRootItem(
            term=f"{subject} (Archaic Root Stratum)",
            stratum="Ancient",
            period="Earliest Attested Lexicon (Antiquity)",
            rootEtymology="Primary Semitic / Indo-European / Classical Root",
            originalMeaning=f'Designated a localized topographic landmark, seasonal rite, or specific lexical category related to "{query}" without supernatural amplification.',
            modernDriftMeaning="Expanded across generations of oral and literary transmission into a pan-regional or mythic absolute.",
            driftDelta="85% Semantic Drift",
            scholarQuery=f"{query} ancient etymology root",
        ),
        LinguisticRootItem(
            term="Scholastic Commentary Gloss",
            stratum="Historic",
            period="Classical & Medieval Transmission",
            rootEtymology="Commentarial & Historiographic Exegesis",
            originalMeaning="A metaphorical, polemical, or homiletic gloss preserved by scribes centuries after the primary period.",
            modernDriftMeaning="Read literally by modern compilers as a verbatim contemporaneous eyewitness chronicle.",
            driftDelta="76% Literalization",
            scholarQuery=f"{query} medieval commentary historiography",
        ),
        LinguisticRootItem(
            term="Civic / Exoteric Tradition",
            stratum="Exoteric",
            period="Late Antique & Early Modern Liturgical/Grimoire Corpus",
            rootEtymology="Inscriptional & Grimoire Formula",
            originalMeaning="Public civic assemblies, apotropaic formulas, or theological parables documented openly in period texts.",
            modernDriftMeaning="Recast in 19th/20th-century occult synthesis as an underground initiatic priesthood guarding secret doctrines.",
            driftDelta="88% Esoteric Inversion",
            scholarQuery=f"{query} esotericism grimoire tradition",
        ),
        LinguisticRootItem(
            term="Stratigraphic Assemblage Horizon",
            stratum="Archaeological",
            period="Excavated Material Baseline",
            rootEtymology="Archaeometric & Epigraphic Typology",
            originalMeaning="Material artifacts, pottery, and inscriptions matching contemporaneous regional settlements and trade networks.",
            modernDriftMeaning="Selectively detached from stratigraphic context to allege an undocumented lost civilization or anomalous origin.",
            driftDelta="90% Context Stripping",
            scholarQuery=f"{query} archaeology epigraphy stratigraphy",
        ),
    ]


@router.post("/api/v1/linguistic-roots", response_model=LinguisticRootsResponse)
@limiter.limit("15/minute")
def analyze_linguistic_roots(request: Request, req: LinguisticRootsRequest):
    """
    Diachronic Philology & Zero-Vagueness Root Recovery across 4 strata:
    Ancient, Historic, Exoteric, and Archaeological.
    """
    query = req.query.strip()
    lexeme = req.lexeme.strip() if req.lexeme and req.lexeme.strip() else None
    category = (req.category or "Occult History").strip()

    client = get_genai_client()
    roots: Optional[List[LinguisticRootItem]] = None
    source = "fallback"

    if client is not None:
        focus_line = (
            f'Focus specifically on the term/lexeme "{lexeme}" within the context of "{query}".'
            if lexeme
            else f'Identify the 4 most foundational root terms and concepts for "{query}"—one for each stratum (Ancient, Historic, Exoteric, Archaeological).'
        )
        prompt = f"""
You are a diachronic philologist and comparative historical linguist for Prophecy Engine.
Investigation topic: "{query}"
Disciplinary domain: "{category}"
{focus_line}

Return 4 scholarly linguistic root entries in `roots`, covering the strata:
- "Ancient" (earliest attested Semitic/Greek/Sumerian/Sanskrit/etc. root meaning at that time)
- "Historic" (classical/medieval commentarial or historiographic meaning)
- "Exoteric" (liturgical, folkloric, or grimoire shift)
- "Archaeological" (material epigraphic/inscriptional usage)

For EVERY item provide:
- `term`: the specific word, triliteral root, Strong's ID, or technical lexeme
- `stratum`: EXACTLY one of "Ancient", "Historic", "Exoteric", "Archaeological"
- `period`: historical date range or epoch
- `rootEtymology`: language family, script, or concordance lineage
- `originalMeaning`: what the term actually meant in its contemporaneous period (zero vagueness)
- `modernDriftMeaning`: how later generations, esotericists, or popular summaries distorted or literalized it
- `driftDelta`: concise percentage/label (e.g., "84% Semantic Drift", "72% Literalization")
- `scholarQuery`: concise search query for Google Scholar verification
"""
        for model_name in get_model_chain(prefer_reasoning=False):
            try:
                response = with_retry(
                    lambda m=model_name: client.models.generate_content(
                        model=m,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=LinguisticRootsLLMOutput,
                            temperature=0.2,
                        ),
                    )
                )
                if response.text:
                    parsed = LinguisticRootsLLMOutput.model_validate_json(response.text)
                    if parsed.roots:
                        roots = [
                            LinguisticRootItem(
                                term=item.term,
                                stratum=_normalize_stratum(item.stratum),
                                period=item.period,
                                rootEtymology=item.rootEtymology,
                                originalMeaning=item.originalMeaning,
                                modernDriftMeaning=item.modernDriftMeaning,
                                driftDelta=item.driftDelta,
                                scholarQuery=item.scholarQuery or f"{item.term} etymology philology",
                            )
                            for item in parsed.roots
                        ]
                        source = "gemini"
                        break
            except Exception as exc:
                print(f"Linguistic roots ({model_name}) failed: {exc}")

    if not roots:
        roots = _build_fallback_roots(query, lexeme)
        source = "fallback"

    if req.stratum and req.stratum.strip().lower() != "all":
        target = _normalize_stratum(req.stratum)
        filtered = [r for r in roots if r.stratum.lower() == target.lower()]
        if filtered:
            roots = filtered

    return LinguisticRootsResponse(
        query=query,
        lexeme=lexeme,
        source=source,
        roots=roots,
    )
