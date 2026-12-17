import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Compass,
  Database,
  FileText,
  Layers,
  Search,
} from 'lucide-react';
import type { FastSearchResponse, SearchSource } from '../types/prophecy';
import {
  coverageCaveat,
  coverageStatusLabel,
  isAbstractOnly,
} from '../utils/groundingDisplay';
import { GroundingAttributionWidget } from './GroundingAttributionWidget';
import { SafeMarkdown } from './SafeMarkdown';
import { SourceList } from './SourceList';

export interface FastSearchResultsViewProps {
  searchResult: FastSearchResponse;
  onTriggerCrossVerify: (query: string) => void;
  onSelectRelatedTopic?: (topic: string) => void;
  isLoadingVerify: boolean;
}

interface LegacySearchShape {
  googleResults?: Array<{
    title: string;
    url: string;
    snippet?: string;
    sourceName?: string;
    dateOrYear?: string;
    type?: string;
  }>;
  recommendedSources?: Array<{
    title: string;
    author?: string;
    type?: string;
    description?: string;
    url?: string;
  }>;
}

/**
 * Resolves unified `sources[]` with safe fallback for legacy cached history entries.
 */
function resolveUnifiedSources(searchResult: FastSearchResponse): SearchSource[] {
  if (Array.isArray(searchResult.sources) && searchResult.sources.length > 0) {
    return searchResult.sources;
  }
  const legacy = searchResult as unknown as LegacySearchShape;
  const fallback: SearchSource[] = [];
  if (Array.isArray(legacy.googleResults)) {
    for (const item of legacy.googleResults) {
      fallback.push({
        title: item.title,
        url: item.url,
        year: item.dateOrYear,
        sourceType: item.type || item.sourceName,
        origin: item.sourceName,
        snippet: item.snippet,
      });
    }
  }
  if (Array.isArray(legacy.recommendedSources)) {
    for (const rec of legacy.recommendedSources) {
      fallback.push({
        title: rec.title,
        url: rec.url || '',
        author: rec.author,
        sourceType: rec.type,
        snippet: rec.description,
      });
    }
  }
  return fallback;
}

function retrievalStatusStyle(status?: string): { label: string; cls: string } {
  if (status === 'Insufficient Evidence' || status === 'Insufficient Primary Evidence') {
    return {
      label: 'Insufficient Evidence',
      cls: 'text-rose-300 bg-rose-950/60 border-rose-700/60',
    };
  }
  if (status === 'Limited Evidence') {
    return {
      label: 'Limited Evidence',
      cls: 'text-amber-300 bg-amber-950/60 border-amber-700/60',
    };
  }
  if (status === 'Verified') {
    return {
      label: 'Grounded Briefing',
      cls: 'text-emerald-300 bg-emerald-950/60 border-emerald-700/60',
    };
  }
  return {
    label: status || 'Search Briefing',
    cls: 'text-sky-300 bg-sky-950/60 border-sky-700/60',
  };
}

function coverageToneClass(tone: 'ok' | 'empty' | 'bad'): string {
  switch (tone) {
    case 'ok':
      return 'text-emerald-300 bg-emerald-950/50 border-emerald-800/60';
    case 'empty':
      return 'text-stone-400 bg-stone-950/80 border-stone-800';
    default:
      return 'text-amber-300 bg-amber-950/50 border-amber-800/60';
  }
}

export const FastSearchResultsView: React.FC<FastSearchResultsViewProps> = ({
  searchResult,
  onTriggerCrossVerify,
  onSelectRelatedTopic,
  isLoadingVerify,
}) => {
  const [activeSourceIndex, setActiveSourceIndex] = useState<number | null>(null);
  const highlightTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (highlightTimerRef.current !== null) {
        window.clearTimeout(highlightTimerRef.current);
      }
    };
  }, []);

  const sources = resolveUnifiedSources(searchResult);
  const coverage = Array.isArray(searchResult.coverage) ? searchResult.coverage : [];
  const caveat = coverageCaveat(sources, searchResult.retrievalStatus);
  const statusBadge = retrievalStatusStyle(searchResult.retrievalStatus);
  const isInsufficient =
    searchResult.retrievalStatus === 'Insufficient Evidence' ||
    searchResult.retrievalStatus === 'Insufficient Primary Evidence' ||
    sources.length === 0;
  const isLimited = searchResult.retrievalStatus === 'Limited Evidence';
  const abstractsOnly =
    sources.length > 0 && sources.every((s) => isAbstractOnly(s.contentGranularity));

  const handleCitationClick = (citationNumber: number) => {
    setActiveSourceIndex(citationNumber);
    const target = document.getElementById(`source-${citationNumber}`);
    if (target) {
      target.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
      target.focus?.({ preventScroll: true });
    }
    if (highlightTimerRef.current !== null) {
      window.clearTimeout(highlightTimerRef.current);
    }
    highlightTimerRef.current = window.setTimeout(() => {
      setActiveSourceIndex((curr) => (curr === citationNumber ? null : curr));
    }, 3000);
  };

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Search Header Banner */}
      <div className="p-5 rounded-xl bg-stone-900 border border-stone-800 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-xl">
        <div className="space-y-1.5">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-[10px] font-mono uppercase tracking-widest text-sky-300 bg-sky-950/60 px-2 py-0.5 rounded border border-sky-800/50 inline-flex items-center gap-1">
              <Search className="w-3 h-3 text-sky-400" />
              Search Briefing
            </span>
            <span
              className={`text-[10px] font-mono uppercase tracking-wider px-2 py-0.5 rounded border ${statusBadge.cls}`}
            >
              {statusBadge.label}
            </span>
            {abstractsOnly && (
              <span className="text-[10px] font-mono uppercase tracking-wider px-2 py-0.5 rounded border text-sky-300 bg-sky-950/50 border-sky-800/60">
                Abstracts / Snippets Only
              </span>
            )}
            <span className="text-xs text-stone-500 font-mono">
              {new Date(searchResult.timestamp).toLocaleTimeString()}
            </span>
          </div>
          <h2 className="font-serif font-bold text-2xl sm:text-3xl text-stone-100 tracking-tight">
            {searchResult.query}
          </h2>
          <p className="text-xs text-stone-400 font-sans">
            Source-linked briefing built from open scholarly and reference corpora.
          </p>
        </div>

        {/* Escalation CTA Button to 4-Pillars */}
        <button
          type="button"
          onClick={() => onTriggerCrossVerify(searchResult.query)}
          disabled={isLoadingVerify}
          className="px-5 py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-400 rounded-lg font-semibold text-xs tracking-wider uppercase transition-all flex items-center gap-2 shadow-lg shrink-0 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
        >
          <Layers className="w-4 h-4 text-amber-200" />
          <span>Cross-Verify this claim</span>
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>

      {/* Coverage Strip & Honest Caveats */}
      {(coverage.length > 0 || caveat) && (
        <section
          aria-label="Source retrieval coverage"
          className="rounded-xl border border-stone-800 bg-stone-900/70 p-4 space-y-3"
        >
          {coverage.length > 0 && (
            <div className="flex items-center gap-2 flex-wrap">
              <span className="inline-flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-stone-400 font-semibold mr-1">
                <Database className="w-3.5 h-3.5 text-stone-400" />
                <span>Sources checked:</span>
              </span>
              {coverage.map((entry, idx) => {
                const { text, tone } = coverageStatusLabel(entry);
                return (
                  <span
                    key={`${entry.source}-${idx}`}
                    className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded border text-[11px] font-mono ${coverageToneClass(
                      tone
                    )}`}
                  >
                    <span className="font-semibold">{entry.source}</span>
                    <span className="opacity-80">· {text}</span>
                  </span>
                );
              })}
            </div>
          )}

          {caveat && (
            <div
              role="status"
              className={`p-3 rounded-lg border text-xs flex items-start gap-2.5 leading-relaxed ${
                isInsufficient
                  ? 'bg-rose-950/30 border-rose-700/60 text-rose-200'
                  : isLimited || sources.length < 2
                    ? 'bg-amber-950/30 border-amber-700/60 text-amber-200'
                    : 'bg-sky-950/25 border-sky-800/60 text-sky-200'
              }`}
            >
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{caveat}</span>
            </div>
          )}
        </section>
      )}

      {/* Structured Markdown Briefing Summary */}
      <article className="p-6 rounded-xl bg-stone-900/80 border border-stone-800/90 shadow-xl space-y-5">
        <div className="flex items-center justify-between gap-2 border-b border-stone-800 pb-3 flex-wrap">
          <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold">
            <FileText className="w-4 h-4 text-amber-400" />
            <span>Synthesized Briefing</span>
          </div>
          {sources.length > 0 && (
            <span className="text-[11px] font-mono text-stone-500">
              Click inline [n] chips to jump to the matching source below
            </span>
          )}
        </div>

        <SafeMarkdown
          content={searchResult.summary}
          className="text-stone-200 font-sans text-sm sm:text-base leading-relaxed"
          onCitationClick={sources.length > 0 ? handleCitationClick : undefined}
          citationCount={sources.length}
          citationHrefPrefix={sources.length > 0 ? '#source-' : undefined}
        />

        {/* Key Takeaways */}
        {searchResult.keyTakeaways && searchResult.keyTakeaways.length > 0 && (
          <div className="p-4 rounded-lg bg-stone-950/70 border border-stone-800/80 space-y-2.5">
            <span className="text-[11px] font-mono uppercase tracking-wider text-stone-400 block font-semibold">
              Key Takeaways
            </span>
            <ul className="space-y-2 text-xs sm:text-sm text-stone-300 font-sans">
              {searchResult.keyTakeaways.map((item, idx) => (
                <li key={idx} className="flex items-start gap-2.5">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                  <div className="flex-1 min-w-0">
                    <SafeMarkdown
                      content={item}
                      className="leading-relaxed"
                      onCitationClick={sources.length > 0 ? handleCitationClick : undefined}
                      citationCount={sources.length}
                      citationHrefPrefix={sources.length > 0 ? '#source-' : undefined}
                    />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </article>

      {/* Single Unified Sources List */}
      <SourceList
        sources={sources}
        activeSourceIndex={activeSourceIndex}
        idPrefix="source-"
      />

      {/* Optional Google Search Grounding Block (only when mode === 'google_search') */}
      <GroundingAttributionWidget groundingMetadata={searchResult.groundingMetadata} />

      {/* Related Topics */}
      {searchResult.relatedTopics && searchResult.relatedTopics.length > 0 && (
        <section
          aria-label="Related Topics"
          className="rounded-xl border border-stone-800 bg-stone-900/60 p-5 space-y-3"
        >
          <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold">
            <Compass className="w-4 h-4 text-amber-400" />
            <span>Related Topics</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {searchResult.relatedTopics.map((topic, idx) => (
              <button
                key={`${topic}-${idx}`}
                type="button"
                onClick={() =>
                  onSelectRelatedTopic ? onSelectRelatedTopic(topic) : onTriggerCrossVerify(topic)
                }
                className="px-3 py-1.5 rounded-lg bg-stone-950/90 hover:bg-amber-950/40 text-stone-200 hover:text-amber-200 border border-stone-800 hover:border-amber-600/60 text-xs font-sans transition-colors cursor-pointer inline-flex items-center gap-1.5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
              >
                <span>{topic}</span>
                <ArrowRight className="w-3 h-3 text-amber-400" />
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Bottom Cross-Verification Escalation Card (neutral copy) */}
      <div className="p-6 rounded-xl bg-gradient-to-r from-amber-950/40 via-stone-900 to-stone-950 border border-amber-600/40 shadow-2xl flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="space-y-1">
          <h3 className="font-serif font-bold text-lg text-stone-100 flex items-center gap-2">
            <Layers className="w-5 h-5 text-amber-400" />
            Cross-Verify this claim across four disciplinary lenses
          </h3>
          <p className="text-xs text-stone-300 font-sans max-w-2xl leading-relaxed">
            Audit how academic research, historical records, scriptural texts, and esoteric or
            folklore traditions evaluate this question, with explicit grounding labels showing what
            was verified verbatim versus summarized from abstracts.
          </p>
        </div>

        <button
          type="button"
          onClick={() => onTriggerCrossVerify(searchResult.query)}
          disabled={isLoadingVerify}
          className="px-6 py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-400 rounded-lg font-bold text-xs uppercase tracking-wider transition-all flex items-center gap-2 shadow-lg shrink-0 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
        >
          <span>Cross-Verify this claim</span>
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
};
