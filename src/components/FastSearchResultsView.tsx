import React from 'react';
import {
  Globe,
  ExternalLink,
  Layers,
  ArrowRight,
  Sparkles,
  CheckCircle2,
  Library,
  Compass,
} from 'lucide-react';
import { FastSearchResponse } from '../types/prophecy';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

interface FastSearchResultsViewProps {
  searchResult: FastSearchResponse;
  onTriggerCrossVerify: (query: string) => void;
  onSelectRelatedTopic?: (topic: string) => void;
  isLoadingVerify: boolean;
}

export const FastSearchResultsView: React.FC<FastSearchResultsViewProps> = ({
  searchResult,
  onTriggerCrossVerify,
  onSelectRelatedTopic,
  isLoadingVerify,
}) => {
  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Search Header Banner */}
      <div className="p-5 rounded-xl bg-stone-900 border border-stone-800 flex flex-col md:flex-row md:items-center justify-between gap-4 shadow-xl">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-mono uppercase tracking-widest text-sky-400 bg-sky-950/60 px-2 py-0.5 rounded border border-sky-800/50 flex items-center gap-1">
              <Globe className="w-3 h-3 text-sky-400" />
              Google &amp; Web Knowledge Search
            </span>
            <span className="text-xs text-stone-500 font-mono">
              {new Date(searchResult.timestamp).toLocaleTimeString()}
            </span>
          </div>
          <h2 className="font-serif font-bold text-2xl sm:text-3xl text-stone-100 tracking-tight">
            "{searchResult.query}"
          </h2>
          <p className="text-xs text-stone-400 font-sans">
            Direct knowledge briefing, Google sources, and recommended reading.
          </p>
        </div>

        {/* Escalation CTA Button to 4-Pillars */}
        <button
          type="button"
          onClick={() => onTriggerCrossVerify(searchResult.query)}
          disabled={isLoadingVerify}
          className="px-5 py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-400 rounded-lg font-semibold text-xs tracking-wider uppercase transition-all flex items-center gap-2 shadow-lg shrink-0 cursor-pointer"
        >
          <Layers className="w-4 h-4 text-amber-200" />
          <span>Cross-Verify with 4 Pillars</span>
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>

      {/* Gemini AI Overview Box */}
      <div className="p-6 rounded-xl bg-stone-900/80 border border-stone-800/90 shadow-xl space-y-4">
        <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold border-b border-stone-800 pb-3">
          <Sparkles className="w-4 h-4 text-amber-400" />
          Google AI / Gemini Knowledge Overview
        </div>

        <p className="text-stone-200 font-sans text-sm sm:text-base leading-relaxed">
          {searchResult.summary}
        </p>

        {/* Key Takeaways */}
        {searchResult.keyTakeaways && searchResult.keyTakeaways.length > 0 && (
          <div className="p-4 rounded-lg bg-stone-950/70 border border-stone-800/80 space-y-2">
            <span className="text-[11px] font-mono uppercase tracking-wider text-stone-400 block font-semibold">
              Key Insights &amp; Takeaways
            </span>
            <ul className="space-y-1.5 text-xs text-stone-300 font-sans">
              {searchResult.keyTakeaways.map((item, idx) => (
                <li key={idx} className="flex items-start gap-2.5">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                  <span className="leading-relaxed">{item}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {/* Insufficient Evidence Alert if Live Adapters Returned 0 Results */}
      {(searchResult.retrievalStatus === 'Insufficient Primary Evidence' ||
        (searchResult.googleResults.length === 0 && searchResult.recommendedSources.length === 0)) && (
        <div className="p-4 rounded-xl bg-amber-950/30 border border-amber-700/60 text-xs text-amber-200 font-mono">
          Insufficient Primary Evidence: live adapters returned 0 verifiable web or scholarly records for this query. No synthetic results were fabricated.
        </div>
      )}

      {/* Grid: Google Web Sources & Recommended Books */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Google / Online Web Sources */}
        <div className="rounded-xl border border-stone-800 bg-stone-900/60 p-5 space-y-4">
          <div className="flex items-center gap-2 border-b border-stone-800 pb-3 text-xs font-mono uppercase tracking-wider text-sky-400 font-semibold">
            <Globe className="w-4 h-4 text-sky-400" />
            Matching Web Sources &amp; Archives ({searchResult.googleResults.length})
          </div>

          <div className="space-y-3">
            {searchResult.googleResults.length === 0 ? (
              <p className="text-xs text-stone-500 font-mono py-2">
                No live web search results retrieved.
              </p>
            ) : (
              searchResult.googleResults.map((result, idx) => {
                const safeUrl = sanitizeHttpUrl(result.url);
                const content = (
                  <>
                    <div className="flex items-center justify-between text-[11px] font-mono text-stone-400">
                      <span className="text-sky-400 truncate max-w-[200px]">{result.sourceName}</span>
                      {safeUrl ? (
                        <ExternalLink className="w-3.5 h-3.5 text-stone-500 group-hover:text-sky-300 transition-colors" />
                      ) : (
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-stone-900 border border-stone-800 text-stone-500">
                          Unlinked Record
                        </span>
                      )}
                    </div>
                    <h4 className="font-serif font-bold text-sm text-stone-100 group-hover:text-sky-200 transition-colors leading-snug">
                      {result.title}
                    </h4>
                    <p className="text-xs text-stone-400 font-sans line-clamp-2 leading-relaxed">
                      {result.snippet}
                    </p>
                  </>
                );

                return safeUrl ? (
                  <a
                    key={idx}
                    href={safeUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 hover:border-sky-500/50 hover:bg-stone-900/80 transition-all block space-y-1.5 group"
                  >
                    {content}
                  </a>
                ) : (
                  <div
                    key={idx}
                    className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-1.5"
                  >
                    {content}
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Recommended Books & Scholarly References */}
        <div className="rounded-xl border border-stone-800 bg-stone-900/60 p-5 space-y-4">
          <div className="flex items-center gap-2 border-b border-stone-800 pb-3 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold">
            <Library className="w-4 h-4 text-amber-400" />
            Recommended Reading &amp; Treatises ({searchResult.recommendedSources.length})
          </div>

          <div className="space-y-3">
            {searchResult.recommendedSources.length === 0 ? (
              <p className="text-xs text-stone-500 font-mono py-2">
                No live scholarly records retrieved.
              </p>
            ) : (
              searchResult.recommendedSources.map((source, idx) => {
                const safeSourceUrl = sanitizeHttpUrl(source.url);
                return (
                  <div
                    key={idx}
                    className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-1.5"
                  >
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="font-mono text-amber-300/90 font-medium">{source.author}</span>
                      <span className="font-mono text-[10px] px-1.5 py-0.2 rounded bg-stone-900 border border-stone-800 text-stone-400">
                        {source.type}
                      </span>
                    </div>
                    <h4 className="font-serif font-bold text-sm text-stone-100 leading-snug">
                      {source.title}
                    </h4>
                    <p className="text-xs text-stone-400 font-sans line-clamp-2">
                      {source.description}
                    </p>
                    {safeSourceUrl ? (
                      <a
                        href={safeSourceUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] font-mono text-amber-400 hover:text-amber-300 transition-colors pt-1"
                      >
                        <span>Inspect Treatise</span>
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    ) : source.url ? (
                      <span className="inline-flex items-center gap-1 text-[11px] font-mono text-stone-500 pt-1">
                        External link unavailable
                      </span>
                    ) : null}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>

      {/* Related Topics */}
      {searchResult.relatedTopics && searchResult.relatedTopics.length > 0 && (
        <div className="rounded-xl border border-stone-800 bg-stone-900/60 p-5 space-y-3">
          <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold">
            <Compass className="w-4 h-4 text-amber-400" />
            Related Topics &amp; Comparative Threads
          </div>
          <div className="flex flex-wrap gap-2">
            {searchResult.relatedTopics.map((topic, idx) => (
              <button
                key={`${topic}-${idx}`}
                type="button"
                onClick={() =>
                  onSelectRelatedTopic ? onSelectRelatedTopic(topic) : onTriggerCrossVerify(topic)
                }
                className="px-3 py-1.5 rounded-lg bg-stone-950/90 hover:bg-amber-950/40 text-stone-200 hover:text-amber-200 border border-stone-800 hover:border-amber-600/60 text-xs font-sans transition-colors cursor-pointer inline-flex items-center gap-1.5"
              >
                <span>{topic}</span>
                <ArrowRight className="w-3 h-3 text-amber-400" />
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Bottom Cross-Verification Escalation Card */}
      <div className="p-6 rounded-xl bg-gradient-to-r from-amber-950/40 via-stone-900 to-stone-950 border border-amber-600/40 shadow-2xl flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="space-y-1">
          <h3 className="font-serif font-bold text-lg text-stone-100 flex items-center gap-2">
            <Layers className="w-5 h-5 text-amber-400" />
            Want Deeper Verification of this Claim?
          </h3>
          <p className="text-xs text-stone-300 font-sans max-w-2xl leading-relaxed">
            Run this inquiry through the 4-Pillar Cross-Evaluation Model to verify primary religious scriptures, deciphered cuneiform manuscripts, peer-reviewed sciences, and map out the exact physical location of the holding library.
          </p>
        </div>

        <button
          type="button"
          onClick={() => onTriggerCrossVerify(searchResult.query)}
          disabled={isLoadingVerify}
          className="px-6 py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 rounded-lg font-bold text-xs uppercase tracking-wider transition-all flex items-center gap-2 shadow-lg shrink-0 cursor-pointer"
        >
          <span>Run 4-Pillar Verification</span>
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
};
