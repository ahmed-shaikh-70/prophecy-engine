import React, { useState } from 'react';
import { ChevronDown, ChevronUp, ExternalLink, Library } from 'lucide-react';
import type { SearchSource } from '../types/prophecy';
import { granularityLabel, sourceTypeBadge } from '../utils/groundingDisplay';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

export interface SourceListProps {
  sources: SearchSource[];
  activeSourceIndex?: number | null;
  idPrefix?: string;
}

const SNIPPET_PREVIEW_CHARS = 240;

function typeBadgeClass(label: string): string {
  switch (label) {
    case 'Primary text':
      return 'text-emerald-300 bg-emerald-950/70 border-emerald-700/60';
    case 'Paper':
      return 'text-sky-300 bg-sky-950/70 border-sky-700/60';
    case 'Wikipedia':
      return 'text-amber-300 bg-amber-950/70 border-amber-700/60';
    case 'Archive':
      return 'text-purple-300 bg-purple-950/70 border-purple-700/60';
    default:
      return 'text-stone-300 bg-stone-900 border-stone-700';
  }
}

export const SourceList: React.FC<SourceListProps> = ({
  sources,
  activeSourceIndex = null,
  idPrefix = 'source-',
}) => {
  const [expandedMap, setExpandedMap] = useState<Record<number, boolean>>({});

  const toggleExpanded = (idx: number) => {
    setExpandedMap((prev) => ({ ...prev, [idx]: !prev[idx] }));
  };

  return (
    <section
      aria-label="Retrieved Sources"
      className="rounded-xl border border-stone-800 bg-stone-900/60 p-5 space-y-4"
    >
      <div className="flex items-center justify-between gap-2 border-b border-stone-800 pb-3">
        <h3 className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold">
          <Library className="w-4 h-4 text-amber-400" />
          <span>Sources ({sources.length})</span>
        </h3>
        <span className="text-[11px] font-mono text-stone-500">
          Retrieved from open scholarly &amp; reference corpora
        </span>
      </div>

      {sources.length === 0 ? (
        <p className="text-xs text-stone-400 font-mono py-2">
          No matching sources were retrieved for this query.
        </p>
      ) : (
        <ol className="space-y-3 list-none p-0 m-0">
          {sources.map((source, idx) => {
            const num = idx + 1;
            const safeUrl = sanitizeHttpUrl(source.url);
            const typeLabel = sourceTypeBadge(source);
            const granLabel = granularityLabel(source.contentGranularity);
            const snippet = (source.snippet || '').trim();
            const isLongSnippet = snippet.length > SNIPPET_PREVIEW_CHARS;
            const isExpanded = Boolean(expandedMap[idx]);
            const displayedSnippet =
              isLongSnippet && !isExpanded
                ? `${snippet.slice(0, SNIPPET_PREVIEW_CHARS).trimEnd()}…`
                : snippet;
            const isActive = activeSourceIndex === num;

            const authorText = source.author?.trim() || '';
            const yearText =
              source.year != null && String(source.year).trim() !== ''
                ? String(source.year).trim()
                : '';
            const originText = source.origin?.trim() || '';
            const showOrigin =
              originText !== '' && originText.toLowerCase() !== typeLabel.toLowerCase();

            return (
              <li
                key={`${source.title}-${idx}`}
                id={`${idPrefix}${num}`}
                tabIndex={-1}
                className={`p-4 rounded-lg border transition-all space-y-2.5 outline-none focus-visible:ring-2 focus-visible:ring-amber-400 ${
                  isActive
                    ? 'bg-amber-950/25 border-amber-500/80 ring-1 ring-amber-500/40'
                    : 'bg-stone-950/80 border-stone-800 hover:border-stone-700'
                }`}
              >
                <div className="flex items-start justify-between gap-3 flex-wrap">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span
                      aria-label={`Source ${num}`}
                      className="inline-flex items-center justify-center px-2 py-0.5 rounded bg-amber-950/70 border border-amber-700/60 text-amber-300 font-mono text-[11px] font-bold"
                    >
                      [{num}]
                    </span>
                    <span
                      className={`px-2 py-0.5 rounded border text-[10px] font-mono ${typeBadgeClass(
                        typeLabel
                      )}`}
                    >
                      {typeLabel}
                    </span>
                    {granLabel && (
                      <span className="px-2 py-0.5 rounded border border-stone-700 bg-stone-900 text-stone-300 text-[10px] font-mono">
                        {granLabel}
                      </span>
                    )}
                    {showOrigin && (
                      <span className="text-[10px] font-mono text-stone-500">{originText}</span>
                    )}
                  </div>

                  {safeUrl ? (
                    <a
                      href={safeUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-[11px] font-mono text-amber-400 hover:text-amber-300 transition-colors shrink-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded"
                    >
                      <span>Open Source</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  ) : (
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-stone-900 border border-stone-800 text-stone-500 shrink-0">
                      Unlinked record
                    </span>
                  )}
                </div>

                <div className="space-y-0.5">
                  <h4 className="font-serif font-bold text-sm sm:text-base text-stone-100 leading-snug">
                    {safeUrl ? (
                      <a
                        href={safeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="hover:text-amber-200 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded"
                      >
                        {source.title}
                      </a>
                    ) : (
                      source.title
                    )}
                  </h4>
                  {(authorText || yearText) && (
                    <p className="text-[11px] font-mono text-stone-400">
                      {[authorText, yearText].filter(Boolean).join(' · ')}
                    </p>
                  )}
                </div>

                {snippet && (
                  <div className="space-y-1.5">
                    <p className="text-xs text-stone-300 font-sans leading-relaxed whitespace-pre-line">
                      {displayedSnippet}
                    </p>
                    {isLongSnippet && (
                      <button
                        type="button"
                        onClick={() => toggleExpanded(idx)}
                        aria-expanded={isExpanded}
                        className="inline-flex items-center gap-1 text-[11px] font-mono text-sky-400 hover:text-sky-300 transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded"
                      >
                        {isExpanded ? (
                          <>
                            <span>Show less</span>
                            <ChevronUp className="w-3.5 h-3.5" />
                          </>
                        ) : (
                          <>
                            <span>Show full excerpt</span>
                            <ChevronDown className="w-3.5 h-3.5" />
                          </>
                        )}
                      </button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
};
