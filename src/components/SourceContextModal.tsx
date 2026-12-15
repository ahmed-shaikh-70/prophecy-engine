import React from 'react';
import { X, ExternalLink, ShieldCheck, Bookmark, FileText, Compass } from 'lucide-react';
import { SourceCitation } from '../types/prophecy';

interface SourceContextModalProps {
  source: SourceCitation | null;
  onClose: () => void;
}

export const SourceContextModal: React.FC<SourceContextModalProps> = ({ source, onClose }) => {
  if (!source) return null;

  const getTierColor = (tier: number) => {
    switch (tier) {
      case 1:
        return 'text-emerald-400 bg-emerald-950/60 border-emerald-700/50';
      case 2:
        return 'text-sky-400 bg-sky-950/60 border-sky-700/50';
      case 3:
        return 'text-amber-400 bg-amber-950/60 border-amber-700/50';
      default:
        return 'text-rose-400 bg-rose-950/60 border-rose-700/50';
    }
  };

  const getStanceBadge = (stance: string) => {
    switch (stance) {
      case 'Supports':
        return 'bg-emerald-500/10 text-emerald-300 border-emerald-600/30';
      case 'Refutes':
        return 'bg-rose-500/10 text-rose-300 border-rose-600/30';
      case 'Debunked':
        return 'bg-red-500/10 text-red-300 border-red-600/30';
      default:
        return 'bg-stone-500/10 text-stone-300 border-stone-600/30';
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/85 backdrop-blur-sm animate-in fade-in duration-200">
      <div 
        className="bg-stone-900 border border-stone-700/90 rounded-xl max-w-3xl w-full p-6 text-stone-200 shadow-2xl overflow-y-auto max-h-[92vh] space-y-5"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between border-b border-stone-800 pb-4">
          <div className="space-y-1 pr-4">
            <div className="flex items-center gap-2 flex-wrap">
              <span className={`text-[11px] font-mono px-2 py-0.5 rounded border uppercase tracking-wider ${getTierColor(source.tier)}`}>
                {source.tierLabel}
              </span>
              <span className={`text-[11px] font-mono px-2 py-0.5 rounded border uppercase tracking-wider ${getStanceBadge(source.stance)}`}>
                Stance: {source.stance}
              </span>
              <span className="text-xs font-mono text-stone-400">
                Era: {source.yearOrEra}
              </span>
            </div>
            <h3 className="font-serif font-bold text-xl text-stone-100 pt-1 leading-snug">
              {source.title}
            </h3>
            <p className="text-xs text-stone-400 font-sans">
              Author / Scribe: <span className="text-stone-300 font-medium">{source.authorOrSource}</span> · Work: <span className="italic text-stone-300">{source.work}</span>
            </p>
          </div>
          <button
            onClick={onClose}
            className="text-stone-400 hover:text-stone-200 p-1.5 rounded-lg hover:bg-stone-800 transition-colors"
            aria-label="Close modal"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Hybrid Search (BM25 + Dense) & Reranker Telemetry Bar */}
        <div className="p-3 rounded-lg bg-stone-950/90 border border-stone-800 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono">
          <div
            className={`flex items-center gap-2 ${
              source.crossEncoderScore != null ? 'text-emerald-400' : 'text-stone-400'
            }`}
          >
            <ShieldCheck className="w-4 h-4" />
            <span>
              {source.crossEncoderScore != null
                ? 'Reranker Scored (Retrieved Chunk Telemetry)'
                : 'Live Reranker Telemetry: Not Scored'}
            </span>
          </div>
          <div className="flex items-center gap-3 text-stone-400">
            <span>
              BM25 Sparse:{' '}
              <strong className="text-amber-300">
                {source.bm25Score != null ? source.bm25Score.toFixed(2) : 'N/A'}
              </strong>
            </span>
            <span>·</span>
            <span>
              Dense Vector:{' '}
              <strong className="text-sky-300">
                {source.denseVectorScore != null ? source.denseVectorScore.toFixed(2) : 'N/A'}
              </strong>
            </span>
            <span>·</span>
            <span>
              Reranker:{' '}
              <strong className="text-emerald-300">
                {source.crossEncoderScore != null ? source.crossEncoderScore.toFixed(2) : 'N/A'}
              </strong>
            </span>
          </div>
        </div>

        {/* Context Window Inflation: Real Retrieved Preceding/Following Paragraphs */}
        <div className="space-y-3 p-4 rounded-xl bg-stone-950/70 border border-stone-800">
          <div className="flex items-center justify-between border-b border-stone-800 pb-2">
            <span className="text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold flex items-center gap-1.5">
              <Compass className="w-3.5 h-3.5" />
              Retrieved Hermeneutic Window (±2 Paragraphs)
            </span>
            <span className="text-[10px] font-mono text-stone-500">
              {source.precedingTwoParagraphs?.length || source.followingTwoParagraphs?.length
                ? 'Full-Text Adjacent Context'
                : 'Excerpt Only'}
            </span>
          </div>

          {/* Preceding Paragraphs */}
          <div className="space-y-2 pl-3 border-l-2 border-stone-700 text-xs text-stone-400 font-sans leading-relaxed">
            <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
              [Preceding Paragraphs · Context Before]
            </span>
            {source.precedingTwoParagraphs && source.precedingTwoParagraphs.length > 0 ? (
              source.precedingTwoParagraphs.map((para, i) => (
                <p key={i} className="text-stone-300/90">
                  {para}
                </p>
              ))
            ) : (
              <p className="text-stone-500 italic">No adjacent full-text paragraphs retrieved.</p>
            )}
          </div>

          {/* Primary Matched Excerpt */}
          <div className="space-y-1.5 my-2">
            <div className="flex items-center gap-2 text-amber-400 text-[11px] font-mono uppercase tracking-wider font-semibold">
              <FileText className="w-3.5 h-3.5" />
              [Matched Target Passage · Primary Excerpt]
            </div>
            <blockquote className="p-4 rounded-lg bg-amber-950/25 border-l-4 border-amber-500 text-stone-100 font-scholarly text-base sm:text-lg italic leading-relaxed shadow-inner">
              "{source.primaryExcerpt}"
            </blockquote>
          </div>

          {/* Following Paragraphs */}
          <div className="space-y-2 pl-3 border-l-2 border-stone-700 text-xs text-stone-400 font-sans leading-relaxed">
            <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
              [Following Paragraphs · Context After]
            </span>
            {source.followingTwoParagraphs && source.followingTwoParagraphs.length > 0 ? (
              source.followingTwoParagraphs.map((para, i) => (
                <p key={i} className="text-stone-300/90">
                  {para}
                </p>
              ))
            ) : (
              <p className="text-stone-500 italic">No adjacent full-text paragraphs retrieved.</p>
            )}
          </div>

          {/* Surrounding Context & Extended Notes */}
          {(source.surroundingContext || source.extendedContextWindow) && (
            <div className="pt-3 border-t border-stone-800/80 space-y-2 text-xs text-stone-300">
              <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
                Scholarly Context Notes
              </span>
              {source.surroundingContext && (
                <p className="text-stone-300 leading-relaxed">{source.surroundingContext}</p>
              )}
              {source.extendedContextWindow &&
                source.extendedContextWindow !== source.surroundingContext && (
                  <p className="text-stone-400 leading-relaxed">{source.extendedContextWindow}</p>
                )}
            </div>
          )}
        </div>

        {/* Manuscript Catalog & Translation Notes */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 text-xs">
          {source.manuscriptOrCatalogId && (
            <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800 space-y-1">
              <span className="text-stone-400 font-mono uppercase tracking-wider text-[10px] block">
                Physical Shelfmark / Catalog ID
              </span>
              <p className="text-amber-200 font-mono font-medium">
                {source.manuscriptOrCatalogId}
              </p>
            </div>
          )}

          {source.sourcePlatform && (
            <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800 space-y-1">
              <span className="text-stone-400 font-mono uppercase tracking-wider text-[10px] block">
                Online Archive / Google Source Platform
              </span>
              <p className="text-sky-300 font-medium">
                {source.sourcePlatform}
              </p>
            </div>
          )}

          {source.translationNotes && (
            <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800 space-y-1">
              <span className="text-stone-400 font-mono uppercase tracking-wider text-[10px] block">
                Philology & Translation Notes
              </span>
              <p className="text-stone-300">
                {source.translationNotes}
              </p>
            </div>
          )}

          {source.methodologyOrProvenance && (
            <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800 space-y-1">
              <span className="text-stone-400 font-mono uppercase tracking-wider text-[10px] block">
                Methodology / Archaeological Provenance
              </span>
              <p className="text-stone-300">
                {source.methodologyOrProvenance}
              </p>
            </div>
          )}
        </div>

        {/* Footer with Google / Online Archive link & actions */}
        <div className="flex items-center justify-between pt-3 border-t border-stone-800 text-xs flex-wrap gap-2">
          <div className="flex items-center gap-3">
            {source.onlineSourceUrl && (
              <a
                href={source.onlineSourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 rounded border border-amber-600/40 font-mono transition-colors"
              >
                <span>Read Original Text on {source.sourcePlatform || 'Google / Web Archive'}</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            )}

            {source.urlOrArchiveRef && !source.onlineSourceUrl && (
              <a
                href={source.urlOrArchiveRef}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 text-amber-400 hover:text-amber-300 font-mono transition-colors"
              >
                <span>Archive DOI Reference</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            )}
          </div>

          <button
            onClick={onClose}
            className="px-4 py-2 bg-stone-800 hover:bg-stone-700 text-stone-200 rounded-lg transition-colors font-semibold ml-auto"
          >
            Close Inspector
          </button>
        </div>
      </div>
    </div>
  );
};
