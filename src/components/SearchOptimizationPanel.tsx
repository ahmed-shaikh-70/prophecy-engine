import React, { useId, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  Database,
  Filter,
  ShieldCheck,
} from 'lucide-react';
import type {
  CoverageEntry,
  DomainQueryExpansion,
  FourPillars,
  SearchOptimizationTelemetry,
} from '../types/prophecy';
import {
  GROUNDING_LEAD,
  GROUNDING_SUMMARY,
  GROUNDING_VERIFIED,
  coverageStatusLabel,
  resolveGroundingTier,
} from '../utils/groundingDisplay';

export interface SearchOptimizationPanelProps {
  query?: string;
  coverage?: CoverageEntry[] | null;
  pillars?: FourPillars;
  domainExpansion?: DomainQueryExpansion | null;
  telemetry?: SearchOptimizationTelemetry | null;
}

function summarizeGrounding(pillars?: FourPillars): {
  verified: number;
  summary: number;
  leads: number;
} | null {
  if (!pillars) return null;
  let verified = 0;
  let summary = 0;
  let leads = 0;
  const list = [pillars.academic, pillars.historical, pillars.scriptural, pillars.esoteric];
  for (const pillar of list) {
    if (!pillar) continue;
    for (const src of pillar.sources || []) {
      const tier = resolveGroundingTier(src);
      if (tier === GROUNDING_VERIFIED) verified += 1;
      else if (tier === GROUNDING_SUMMARY) summary += 1;
      else leads += 1;
    }
    leads += (pillar.unverifiedLeads || []).length;
  }
  return { verified, summary, leads };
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

/**
 * Compact coverage & grounding strip collapsed under "Retrieval details".
 * Exported as both `RetrievalDetailsPanel` and `SearchOptimizationPanel` for compatibility.
 */
export const RetrievalDetailsPanel: React.FC<SearchOptimizationPanelProps> = ({
  coverage,
  pillars,
  domainExpansion,
  telemetry,
}) => {
  const [isExpanded, setIsExpanded] = useState(false);
  const detailsId = useId();

  const coverageList = Array.isArray(coverage) ? coverage : [];
  const groundingCounts = summarizeGrounding(pillars);
  const hasTelemetry = Boolean(telemetry && telemetry.hybridCandidatesFetched > 0);
  const hasExpansion = Boolean(
    domainExpansion &&
      (domainExpansion.academicVector ||
        domainExpansion.manuscriptVector ||
        domainExpansion.scripturalVector ||
        domainExpansion.esotericVector ||
        (domainExpansion.academicTerms?.length ?? 0) > 0 ||
        (domainExpansion.manuscriptArtifactsAndShelfmarks?.length ?? 0) > 0 ||
        (domainExpansion.scripturalRootsAndStrongNumbers?.length ?? 0) > 0 ||
        (domainExpansion.esotericMotifIndexCodes?.length ?? 0) > 0)
  );

  return (
    <section
      aria-label="Retrieval details"
      className="rounded-xl border border-stone-800 bg-stone-900/60 shadow-sm overflow-hidden"
    >
      {/* Always-visible compact strip + disclosure trigger */}
      <div className="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => setIsExpanded((prev) => !prev)}
          aria-expanded={isExpanded}
          aria-controls={detailsId}
          className="inline-flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-stone-300 hover:text-amber-300 font-semibold transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded"
        >
          {isExpanded ? (
            <ChevronDown className="w-4 h-4 text-amber-400" />
          ) : (
            <ChevronRight className="w-4 h-4 text-stone-400" />
          )}
          <Database className="w-3.5 h-3.5 text-stone-400" />
          <span>Retrieval details</span>
        </button>

        {/* Compact grounding + coverage summary pills */}
        <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
          {groundingCounts && (
            <>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded border text-emerald-300 bg-emerald-950/50 border-emerald-800/60">
                <ShieldCheck className="w-3 h-3" />
                {groundingCounts.verified} verified{' '}
                {groundingCounts.verified === 1 ? 'quote' : 'quotes'}
              </span>
              <span className="px-2 py-0.5 rounded border text-sky-300 bg-sky-950/50 border-sky-800/60">
                {groundingCounts.summary} grounded{' '}
                {groundingCounts.summary === 1 ? 'summary' : 'summaries'}
              </span>
              {groundingCounts.leads > 0 && (
                <span className="px-2 py-0.5 rounded border text-stone-400 bg-stone-950 border-stone-800">
                  {groundingCounts.leads} unverified{' '}
                  {groundingCounts.leads === 1 ? 'lead' : 'leads'}
                </span>
              )}
            </>
          )}

          {coverageList.slice(0, 4).map((entry, idx) => {
            const { text, tone } = coverageStatusLabel(entry);
            return (
              <span
                key={`compact-${entry.source}-${idx}`}
                className={`px-2 py-0.5 rounded border ${coverageToneClass(tone)}`}
              >
                {entry.source}: {text}
              </span>
            );
          })}
          {coverageList.length > 4 && !isExpanded && (
            <span className="text-stone-500">+{coverageList.length - 4} more</span>
          )}
        </div>
      </div>

      {/* Expanded Coverage & Methodology Details */}
      {isExpanded && (
        <div
          id={detailsId}
          className="px-4 pb-4 pt-3 border-t border-stone-800/90 space-y-4 bg-stone-950/40"
        >
          {/* Per-Source Coverage Matrix */}
          {coverageList.length > 0 && (
            <div className="space-y-2">
              <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block font-semibold">
                Corpus Adapter Coverage
              </span>
              <div className="flex flex-wrap gap-2">
                {coverageList.map((entry, idx) => {
                  const { text, tone } = coverageStatusLabel(entry);
                  return (
                    <span
                      key={`full-${entry.source}-${idx}`}
                      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded border text-[11px] font-mono ${coverageToneClass(
                        tone
                      )}`}
                    >
                      <span className="font-semibold">{entry.source}</span>
                      <span className="opacity-80">· {text}</span>
                    </span>
                  );
                })}
              </div>
            </div>
          )}

          {/* Honest Retrieval Telemetry */}
          {hasTelemetry && telemetry && (
            <div className="space-y-2">
              <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block font-semibold">
                Retrieval &amp; Ranking Summary
              </span>
              <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
                <span className="px-2.5 py-1 rounded bg-stone-950 border border-stone-800 text-stone-300 inline-flex items-center gap-1.5">
                  <Filter className="w-3 h-3 text-sky-400" />
                  Candidates retrieved: {telemetry.hybridCandidatesFetched}
                </span>
                <span className="px-2.5 py-1 rounded bg-stone-950 border border-stone-800 text-stone-300">
                  Selected chunks: {telemetry.survivingPrecisionChunks}
                </span>
                {telemetry.crossEncoderModel && (
                  <span className="px-2.5 py-1 rounded bg-stone-950 border border-stone-800 text-stone-400">
                    Ranker: {telemetry.crossEncoderModel}
                  </span>
                )}
                {telemetry.noiseDiscardPercentage != null && (
                  <span className="px-2.5 py-1 rounded bg-stone-950 border border-stone-800 text-stone-400">
                    Filtered: {telemetry.noiseDiscardPercentage}%
                  </span>
                )}
              </div>
            </div>
          )}

          {/* Per-Lens Sub-Queries (strictly recorded telemetry only, neutral labels) */}
          {hasExpansion && domainExpansion ? (
            <div className="space-y-2">
              <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block font-semibold">
                Per-Lens Retrieval Queries
              </span>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
                {[
                  {
                    label: 'Academic lens',
                    vector: domainExpansion.academicVector,
                    terms: domainExpansion.academicTerms ?? [],
                    tone: 'text-emerald-400',
                    chip: 'bg-emerald-950/40 border-emerald-800/40 text-emerald-200',
                  },
                  {
                    label: 'Historical lens',
                    vector: domainExpansion.manuscriptVector,
                    terms: domainExpansion.manuscriptArtifactsAndShelfmarks ?? [],
                    tone: 'text-sky-400',
                    chip: 'bg-sky-950/40 border-sky-800/40 text-sky-200',
                  },
                  {
                    label: 'Scriptural lens',
                    vector: domainExpansion.scripturalVector,
                    terms: domainExpansion.scripturalRootsAndStrongNumbers ?? [],
                    tone: 'text-amber-400',
                    chip: 'bg-amber-950/40 border-amber-800/40 text-amber-200',
                  },
                  {
                    label: 'Esoteric lens',
                    vector: domainExpansion.esotericVector,
                    terms: domainExpansion.esotericMotifIndexCodes ?? [],
                    tone: 'text-purple-400',
                    chip: 'bg-purple-950/40 border-purple-800/40 text-purple-200',
                  },
                ]
                  .filter((item) => item.vector || item.terms.length > 0)
                  .map((item) => (
                    <div
                      key={item.label}
                      className="p-3 rounded-lg bg-stone-950/80 border border-stone-800 space-y-1.5"
                    >
                      <span
                        className={`text-[10px] font-mono uppercase tracking-wider font-semibold block ${item.tone}`}
                      >
                        {item.label}
                      </span>
                      {item.vector && (
                        <p className="text-[11px] font-mono text-stone-400 break-words">
                          {item.vector}
                        </p>
                      )}
                      {item.terms.length > 0 && (
                        <div className="flex flex-wrap gap-1 pt-1">
                          {item.terms.map((term, i) => (
                            <span
                              key={i}
                              className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${item.chip}`}
                            >
                              {term}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
              </div>
            </div>
          ) : (
            coverageList.length === 0 &&
            !hasTelemetry && (
              <p className="text-xs font-mono text-stone-400">
                No retrieval telemetry was recorded for this dossier.
              </p>
            )
          )}
        </div>
      )}
    </section>
  );
};

export const SearchOptimizationPanel = RetrievalDetailsPanel;
