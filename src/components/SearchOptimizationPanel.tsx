import React from 'react';
import {
  Cpu,
  Filter,
  GitMerge,
  Maximize2,
  BookOpen,
  Scroll,
  Sparkles,
  Microscope,
  Archive,
} from 'lucide-react';
import { DomainQueryExpansion, SearchOptimizationTelemetry } from '../types/prophecy';

interface SearchOptimizationPanelProps {
  query?: string;
  domainExpansion?: DomainQueryExpansion;
  telemetry?: SearchOptimizationTelemetry;
}

export const SearchOptimizationPanel: React.FC<SearchOptimizationPanelProps> = ({
  domainExpansion,
  telemetry,
}) => {
  const stats: SearchOptimizationTelemetry = telemetry || {
    isCuratedArchive: false,
    hybridCandidatesFetched: 0,
    bm25SparseWeight: 0.45,
    denseVectorWeight: 0.55,
    crossEncoderModel: null,
    noiseDiscardPercentage: null,
    survivingPrecisionChunks: 0,
    contextWindowRadiusParagraphs: 0,
  };

  return (
    <section className="rounded-xl border border-stone-800 bg-stone-900/75 p-5 sm:p-6 space-y-5 shadow-xl">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 border-b border-stone-800 pb-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="px-2 py-0.5 rounded bg-emerald-950/70 border border-emerald-700/50 text-[10px] font-mono uppercase tracking-widest text-emerald-300 flex items-center gap-1.5">
              <Cpu className="w-3 h-3 text-emerald-400" />
              4-Stage Retrieval &amp; Precision Architecture
            </span>
            <span className="text-[11px] font-mono text-stone-400">
              {stats.isCuratedArchive
                ? 'Curated Static Corpus · Pre-Verified Citations'
                : `Cross-Linguistic Expansion · Hybrid BM25+Vector · Reranker · ±${stats.contextWindowRadiusParagraphs} Para Window`}
            </span>
          </div>
          <h3 className="font-serif font-bold text-lg text-stone-100">
            Search Engine Precision &amp; Anti-Noise Telemetry
          </h3>
        </div>

        {/* Honest Pipeline Telemetry Badges */}
        {stats.isCuratedArchive ? (
          <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
            <span className="px-2.5 py-1 rounded-lg bg-amber-950/50 border border-amber-700/60 text-amber-200 flex items-center gap-1.5">
              <Archive className="w-3.5 h-3.5 text-amber-400" />
              Curated Archival Dossier (Pre-Verified Corpus)
            </span>
            <span className="px-2.5 py-1 rounded-lg bg-stone-950 border border-stone-800 text-stone-300">
              Surviving Curated Sources: {stats.survivingPrecisionChunks}
            </span>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
            <span className="px-2.5 py-1 rounded-lg bg-stone-950 border border-stone-800 text-sky-300 flex items-center gap-1.5">
              <GitMerge className="w-3.5 h-3.5 text-sky-400" />
              Candidates Fetched: {stats.hybridCandidatesFetched} · BM25 (
              {Math.round(stats.bm25SparseWeight * 100)}%) + Dense (
              {Math.round(stats.denseVectorWeight * 100)}%)
            </span>
            <span className="px-2.5 py-1 rounded-lg bg-stone-950 border border-emerald-800/60 text-emerald-300 flex items-center gap-1.5">
              <Filter className="w-3.5 h-3.5 text-emerald-400" />
              Reranker: {stats.crossEncoderModel ?? 'None (Unscored)'} · Noise Discarded:{' '}
              {stats.noiseDiscardPercentage != null ? `${stats.noiseDiscardPercentage}%` : 'N/A'}
            </span>
            <span className="px-2.5 py-1 rounded-lg bg-stone-950 border border-amber-800/60 text-amber-300 flex items-center gap-1.5">
              <Maximize2 className="w-3.5 h-3.5 text-amber-400" />
              Context Window: ±{stats.contextWindowRadiusParagraphs} Paragraphs
            </span>
          </div>
        )}
      </div>

      {/* Domain-Specific Query Expansion (Strictly Recorded Telemetry Only) */}
      {!domainExpansion ? (
        <div className="rounded-lg border border-stone-800 bg-stone-950/70 p-4 text-xs font-mono text-stone-400">
          No cross-linguistic query expansion telemetry was recorded for this dossier.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3.5">
          {/* Academic Vector */}
          <div className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-2">
            <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-sky-400 font-semibold">
              <Microscope className="w-3.5 h-3.5" />
              1. Academic Vocabulary
            </div>
            <p className="text-[11px] font-mono text-stone-400 line-clamp-2">
              {domainExpansion.academicVector}
            </p>
            <div className="flex flex-wrap gap-1 pt-1">
              {(domainExpansion.academicTerms ?? []).map((term, i) => (
                <span
                  key={i}
                  className="text-[10px] font-mono px-2 py-0.5 rounded bg-sky-950/40 border border-sky-800/40 text-sky-200"
                >
                  {term}
                </span>
              ))}
            </div>
          </div>

          {/* Scriptural Roots & Strong's Concordance */}
          <div className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-2">
            <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-emerald-400 font-semibold">
              <BookOpen className="w-3.5 h-3.5" />
              2. Scriptural Roots &amp; Strong&apos;s
            </div>
            <p className="text-[11px] font-mono text-stone-400 line-clamp-2">
              {domainExpansion.scripturalVector}
            </p>
            <div className="flex flex-wrap gap-1 pt-1">
              {(domainExpansion.scripturalRootsAndStrongNumbers ?? []).map((term, i) => (
                <span
                  key={i}
                  className="text-[10px] font-mono px-2 py-0.5 rounded bg-emerald-950/40 border border-emerald-800/40 text-emerald-200"
                >
                  {term}
                </span>
              ))}
            </div>
          </div>

          {/* Manuscript Codices & Shelfmarks */}
          <div className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-2">
            <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-amber-400 font-semibold">
              <Scroll className="w-3.5 h-3.5" />
              3. Manuscript Shelfmarks
            </div>
            <p className="text-[11px] font-mono text-stone-400 line-clamp-2">
              {domainExpansion.manuscriptVector}
            </p>
            <div className="flex flex-wrap gap-1 pt-1">
              {(domainExpansion.manuscriptArtifactsAndShelfmarks ?? []).map((term, i) => (
                <span
                  key={i}
                  className="text-[10px] font-mono px-2 py-0.5 rounded bg-amber-950/40 border border-amber-800/40 text-amber-200"
                >
                  {term}
                </span>
              ))}
            </div>
          </div>

          {/* Esoteric / Folklore Motif Index */}
          <div className="p-3.5 rounded-lg bg-stone-950/80 border border-stone-800 space-y-2">
            <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-purple-400 font-semibold">
              <Sparkles className="w-3.5 h-3.5" />
              4. Folklore Motif Index
            </div>
            <p className="text-[11px] font-mono text-stone-400 line-clamp-2">
              {domainExpansion.esotericVector}
            </p>
            <div className="flex flex-wrap gap-1 pt-1">
              {(domainExpansion.esotericMotifIndexCodes ?? []).map((term, i) => (
                <span
                  key={i}
                  className="text-[10px] font-mono px-2 py-0.5 rounded bg-purple-950/40 border border-purple-800/40 text-purple-200"
                >
                  {term}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  );
};
