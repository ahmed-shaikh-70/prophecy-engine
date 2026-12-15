from google.genai import types

from .config import get_fast_model, get_genai_client, with_retry
from .schemas import (
    CrossLinguisticExpansion,
    GeneralSearchSummary,
    IntentRouterResponse,
    SourceLink,
    SubQueries,
)


def route_intent(prompt: str) -> IntentRouterResponse:
    """
    NLU Zero-Shot Intent Router & Domain-Specific Query Expansion (Cross-Linguistic Vocabulary Mapping).
    1. Routes user prompt into GENERAL_SEARCH or PROPHECY_EVALUATION.
    2. If PROPHECY_EVALUATION, generates 4 specialized cross-linguistic search vectors
       (Academic, Scriptural, Manuscript, Esoteric/Folklore).
    """
    system_instruction = """
    You are an NLU Zero-Shot Intent Router and Cross-Linguistic Domain-Mapping Prompter for the Prophecy Engine.
    Analyze the user prompt and route it to one of two execution paths:
    1. GENERAL_SEARCH: For simple, factual, or non-evaluative queries (e.g., "What is the capital of France?", "Explain how transformer models work", "Who is baal jin").
    2. PROPHECY_EVALUATION: For claims, myths, esoteric topics, scriptural questions, or historical controversies that require multi-pillar verification (e.g., "Did Jinn originate in ancient Mesopotamian demonology?").

    CRITICAL DOMAIN-SPECIFIC QUERY EXPANSION (WHEN PROPHECY_EVALUATION):
    Standard keyword searches fail in academic databases (e.g., searching "Jinn fire origin" returns nothing unless mapped to "combustion plasma physics" or "pre-Islamic Arabian animism anthropology").
    Therefore, you MUST populate BOTH `sub_queries` and `domain_vocabulary_mapping` across these 4 specialized vectors:
    - Academic (`academic_literature` & `academic_terminology`): Translate colloquial/mythic terms into peer-reviewed archaeological, anthropological, philological, geological, or physics terminology.
    - Scriptural (`scriptural_texts` & `scriptural_roots_and_concordance`): Generate exact linguistic root words (Arabic triliteral roots like j-n-n / b-'-l, Hebrew Strong's Concordance numbers like H1168 / H8163, Greek lemmas, and exact canonical chapter:verse citations like Surah 15:27 or 1 Kings 18).
    - Manuscript (`historical_manuscripts` & `manuscript_codices_and_artifacts`): Generate names of specific ancient artifacts, cuneiform tablets, codices, and museum accession numbers/shelfmarks (e.g., Enuma Elish, Utukku Lemnutu, Dead Sea Scrolls 4Q510, British Museum BM 38283, Sloane MS 3847).
    - Esoteric/Folklore (`esoteric_origins` & `esoteric_folklore_motifs`): Generate folkloric motif classifications including Stith Thompson Motif Index codes (e.g., A1010 "Deluge", F400 "Spirits and Demons", D2177 "Binding spirits") and classical grimoire lineages.

    Return strict JSON matching the schema provided.
    """

    client = get_genai_client()
    if client is not None:
        try:
            response = with_retry(
                lambda: client.models.generate_content(
                    model=get_fast_model(),
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=IntentRouterResponse,
                        temperature=0.1,
                    ),
                )
            )
            if response.text:
                return IntentRouterResponse.model_validate_json(response.text)
        except Exception as exc:
            print(f"Router fallback triggered: {exc}")

    # Deterministic fallback with cross-linguistic expansion if API key is missing or failed
    is_evaluative = any(
        w in prompt.lower()
        for w in [
            "did ",
            "origin",
            "betray",
            "verify",
            "true",
            "myth",
            "ancient",
            "manuscript",
            "cuneiform",
            "flood",
            "deluge",
            "jinn",
            "baal",
            "hermes",
            "dee",
            "enochian",
        ]
    )
    if is_evaluative:
        return IntentRouterResponse(
            execution_path="PROPHECY_EVALUATION",
            sub_queries=SubQueries(
                academic_literature=f"{prompt} Near Eastern cognitive anthropology archaeological epigraphy",
                historical_manuscripts=f"{prompt} cuneiform tablet Enuma Elish British Museum BM 38283 Sloane MS",
                scriptural_texts=f"{prompt} Arabic triliteral root Hebrew Strong's Concordance canonical exegesis",
                esoteric_origins=f"{prompt} Stith Thompson Motif Index F400 A1010 Testament of Solomon grimoire",
            ),
            domain_vocabulary_mapping=CrossLinguisticExpansion(
                academic_terminology=[
                    "pre-Islamic Arabian animism anthropology",
                    "Ancient Near Eastern comparative epigraphy",
                    "combustion plasma physics / smokeless fire thermodynamics",
                ],
                scriptural_roots_and_concordance=[
                    "Arabic triliteral root j-n-n (ج-ن-ن - to conceal/veil)",
                    "Northwest Semitic root b-ʿ-l (Strong's H1168 Ba'al)",
                    "Qur'an Surah 15:27, Surah 34:12-14, Surah 55:15",
                ],
                manuscript_codices_and_artifacts=[
                    "Utukku Lemnutu Cuneiform Tablets (British Museum BM 38283)",
                    "Ugaritic Baal Cycle Tablets (Ras Shamra KTU 1.1-1.6)",
                    "Dead Sea Scrolls 4Q510-4Q511 (Songs of the Sage)",
                ],
                esoteric_folklore_motifs=[
                    "Stith Thompson Motif Index F400 (Spirits and Demons)",
                    "Stith Thompson Motif Index D2177 (Magical confinement of spirits)",
                    "Stith Thompson Motif Index A1010 (Deluge / World Cataclysm)",
                ],
            ),
        )

    return IntentRouterResponse(
        execution_path="GENERAL_SEARCH",
        general_query=prompt,
    )


def generate_general_search_summary(query: str) -> GeneralSearchSummary:
    """
    Generates a concise summary for GENERAL_SEARCH queries without inventing URLs.
    """
    prompt = f"""
    You are the Gemini Knowledge Briefing assistant for Prophecy Engine.
    The user searched for: "{query}"

    Provide a clear, objective summary ("summary") explaining what the subject is, how it developed historically, and its scholarly/archival context.
    Return an empty list [] for "sources" — do NOT invent or fabricate external URLs.
    """
    client = get_genai_client()
    if client is not None:
        try:
            response = with_retry(
                lambda: client.models.generate_content(
                    model=get_fast_model(),
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=GeneralSearchSummary,
                        temperature=0.25,
                    ),
                )
            )
            if response.text:
                parsed = GeneralSearchSummary.model_validate_json(response.text)
                return GeneralSearchSummary(summary=parsed.summary, sources=[])
        except Exception as exc:
            print(f"General search summary fallback triggered: {exc}")

    return GeneralSearchSummary(
        summary=f"Summary overview for '{query}': no live web sources were supplied to ground external links.",
        sources=[],
    )
