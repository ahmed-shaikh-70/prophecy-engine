# Prophecy Engine: Search and 4-Pillar Cross-Verify Rebuild

* **Author:** musa
* **Date:** 2026-12-17

## Overview

Search and Cross-Verify currently return templates or errors. Live tests showed why:

1. `gemini-2.5-flash` and `gemini-2.5-pro` return HTTP 404 on the configured key. `gemini-3.8-flash` returns intermittent 503 and slow handshakes. There is no failover chain.
2. SerpApi, unauthenticated Semantic Scholar and unauthenticated Google Books all return 429. Only OpenAlex and Crossref answered.
3. When Gemini fails, the code falls back to a canned "Retrieved N records" string, or to a pre-loaded Baal/Jinn dossier (`curatedDossiers.ts`).
4. The 4-pillar schema forces occult fields (`entityType`, 2-4 museum coordinates and shelfmarks, Strong's numbers) onto every query. Those fields are model memory, because no retrieval source returns them.
5. Grounding is all-or-nothing. Any source whose excerpt is not a verbatim substring is demoted to "Unverified Lead" and its real URL is erased. `is_full_text` is dropped before grounding runs.

Target product:

* **Search** answers any question across any subject. It returns a thorough, structured, inline-cited briefing backed by at least 2 relevant sources (papers, Wikipedia, Wikisource, or Google grounding when enabled).
* **Cross-Verify** applies four lenses (Academic, Historical, Scriptural, Esoteric) to the exact question asked. It reports what each discipline says, under a three-level grounding policy.
* The app opens to a clean Search-First landing screen with no pre-loaded dossier.

## Analysis (Goldfish findings, deduplicated)

### Facts verified against the Gemini API docs (design, codebase and implementation reviewers)

* Active models: `gemini-3.8-flash`, `gemini-3.5-flash-lite`. `gemini-4-carbon` and Grounding with Google Search are paid-tier only.
* `gemini-3.1-flash-lite` does not support Google Search grounding.
* Thinking tokens count against `max_output_tokens`. The current caps (256 to 8192) truncate structured JSON. `thinking_level="minimal"` errors on `gemini-3.8-flash`. `temperature`, `top_p` and `top_k` are deprecated on Gemini 3+.
* Google Search grounding terms:
  * Grounded results and search suggestions must not be cached or shared across users.
  * Grounded links must not be scraped.
  * Search suggestions must be displayed unmodified. Their HTML needs a sandboxed iframe because of the app's CSP.
  * Billing is per model-issued search query.
* Existing `.env` files pin `gemini-2.5-*`. Changing the defaults alone will not fix existing installs, so a remap is required.
* On `rate_limit.py`, the `@limiter.limit` decorators are no-ops. The real limits are in `resolve_rate_limit()`.

### Contradictions and resolutions

1. **Grounding terms vs shared caching.**
   * Split retrieval into two planes. Plane A is the open-corpus free adapters, which are cacheable and scrapable, and the only source of Tier 1 and Tier 2 evidence. Plane B is Google grounding, which is ephemeral, never cached, never scraped, never written to the shared citation registry, and shown in its own block with search suggestions.
   * Plane B is off by default (`ENABLE_GOOGLE_SEARCH_GROUNDING=false`). It is auto-disabled on 400/403/quota errors, with a daily query budget.
2. **Verbatim strictness vs abstract-only corpora.**
   * Carry `contentGranularity` (full_text, abstract, snippet, metadata) from adapter to chunk to citation.
   * Full text goes through the strict verbatim check and gets "Verified Direct Quote". Abstract or snippet text keeps its real URL and gets "Grounded Summary (Abstract/Snippet Only)", rendered without quotation marks. A pillar with no relevant retrieval is "Insufficient Evidence" with a null score.
   * Model-memory pointers go to a quarantined "Unverified Leads" list with no URL, quote or stance.
3. **Seven sources vs latency and rate limits.**
   * Route a subset of adapters per mode and pillar instead of calling all seven.
   * Use a soft deadline (Search about 6s, Cross-Verify about 12s) and return partial results.
   * Limit arXiv to concurrency 1 with a 3s minimum gap.
   * Use a real contact `User-Agent` for Wikimedia, OpenAlex and Crossref.
   * Resolve DNS off the event loop.
   * Never retry on 429 or 404. Fail over to an overlapping source.
4. **"At least 2 relevant sources" vs obscure queries.**
   * Apply a relevance gate before counting. If fewer than 2 pass, run one rescue pass with entity keywords only, plus Google grounding if enabled.
   * If it still fails, return an honest "Limited Evidence" or "Insufficient Evidence" status. Never pad with off-topic papers.
5. **"Scholar needs no further checking" vs honesty.**
   * Search returns structured Markdown with inline citation chips [1] [2] bound to retrieved sources, key takeaways, and a coverage strip (what was read: full text, abstract or snippet; which sources responded, timed out or were empty).
   * Gemini synthesis is allowed only over the retrieved evidence packet. The brief promises complete, source-linked answers, not "verified true".
6. **General queries vs occult-only schema and UI.**
   * Make `entityType` general, `physicalManuscriptLocations` optional (only if backed by retrieved metadata), `confidenceScore` nullable, and timeline, etymology and books optional.
   * Remove the occult keyword injection from query expansion. Default the category to "All Categories".

### Retrieval source matrix (async only, over `evidence_broker`)

| Adapter | Granularity | Used in |
| --- | --- | --- |
| Wikipedia (MediaWiki search + plain-text extract) | full_text | Search, Historical, Scriptural, Esoteric |
| Wikisource (same adapter, different host) | full_text | Historical, Scriptural, Esoteric |
| OpenAlex (no `is_oa` filter, reconstruct abstract) | abstract | Search, Academic, Historical, Esoteric |
| Crossref (keep metadata-only items as Tier 2) | abstract or metadata | fallback |
| arXiv (Atom XML, concurrency 1) | abstract | Search (STEM), Academic |
| Europe PMC (search with `resultType=core`, full text by PMCID, max 2 fetches) | abstract / full_text | Search (bio), Academic |
| Internet Archive (metadata only, no `_djvu.txt`) | metadata | Historical, Esoteric |

Semantic Scholar and Google Books become optional, active only when their API key is set. SerpApi is removed.

### Ideal final result

The user types any question. In about 4-8 seconds they get a structured, cited briefing with at least 2 clickable, relevant sources and honest coverage labels. Pressing Cross-Verify streams the four-lens audit. Every source is labelled by what the code verified. Empty lenses say so plainly, and nothing is invented to fill a gap.

## Goals vs. Non-Goals

* **In-Scope Goals:**
  * Active Gemini models with failover, timeouts, jitter, correct usage logging, and an old-model remap.
  * Optional ToS-compliant Google grounding, off by default.
  * The 7 free adapters.
  * Universal Search with a relevance gate and a rescue pass.
  * Three-level grounding with `contentGranularity`.
  * Removal of curated dossiers, `LiveWebSearch`, SerpApi, `verify-myth` and the weight sliders.
  * Search-First landing UI.
  * `localStorage` v2 with a migration that drops curated entries.
  * A live end-to-end verification against the real keys.
* **Out-of-Scope Non-Goals:**
  * PDF or OCR of paywalled works.
  * A vector database.
  * Scraping Google-grounded links.
  * Rewriting auth, rate-limit storage, or the AI SDK chat stream protocol (only the model failover and citation registration change).
  * Re-adding any paid search provider.

## Alternatives Weighed

* All-Interactions-API migration vs the existing `generate_content`. Rejected: the swarm keeps `generate_content` and calls grounding as a separate plain-text tool call. Interactions plus a JSON schema plus tools is preview and risks a 400.
* `gemini-4-carbon` as the default reasoning model. Rejected: paid-tier only, costly.
* Keeping `PreferenceWeightSliders` and `verify-myth`. Rejected: a second, conflicting verification engine with a hardcoded "geology oceanography" expansion.
* Keeping the standalone Linguistic Roots tab. Rejected: it duplicates the inline Etymology panel and returns ungrounded output. The inline panel stays, shown only when non-empty.
* Keeping curated dossiers as a hidden examples drawer. Rejected: replaced by live example query chips.

## Key Decisions & Staging for Next Steps

The frozen contract is in the `/swarm` briefs (see `swarm_contract` section below).

### Open decisions (assumed defaults, change if wrong)

1. Google grounding is off by default and needs a paid-tier key.
2. When fewer than 2 relevant sources are found, the app reports "Limited/Insufficient Evidence" instead of padding.
3. The standalone Linguistic Roots tab, `verify-myth` and the weight sliders are deleted.

## swarm_contract

* Models: lite=`gemini-3.5-flash-lite`, fast=`gemini-3.8-flash`, reasoning=`gemini-3.8-flash` (env `GEMINI_REASONING_MODEL=gemini-4-carbon` is opt-in). Failover chain per role. No `temperature`. `thinking_level="low"`. Per-call timeout. `max_output_tokens` of at least 8192 for briefing, at least 16384 for evaluate.
* Grounding tiers (string literals, used in both backend and TypeScript): `groundingTier` is `"Verified Direct Quote" | "Grounded Summary (Abstract/Snippet Only)" | "Unverified Lead"`. `contentGranularity` is `"full_text" | "abstract" | "snippet" | "metadata"`. Pillar `evidenceStatus` is `"Verified Direct Quote" | "Grounded Summary (Abstract/Snippet Only)" | "Insufficient Evidence" | "Not Applicable"`. `confidenceScore` is `int | null`.
* Search response (`/api/v1/search/briefing`): `reportId`, `query`, `category`, `timestamp`, `retrievalStatus` (`"Verified" | "Limited Evidence" | "Insufficient Evidence"`), `summary` (Markdown with `[n]` chips), `keyTakeaways`, `sources[]` (`title`, `url`, `author`, `year`, `sourceType`, `origin`, `contentGranularity`, `snippet`), `relatedTopics`, `coverage[]` (`source`, `status` as `ok | empty | timeout | error`, `count`), `groundingMetadata` (`mode`, `searchSuggestionsHtml`, `fallbackReason`).
</Content>
