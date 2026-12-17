import React, { useId, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  FileText,
  GraduationCap,
  Layers,
  Scroll,
  Sparkles,
} from 'lucide-react';
import type { FourPillars, PillarEvaluation, SourceCitation } from '../types/prophecy';
import {
  GROUNDING_LEAD,
  GROUNDING_SUMMARY,
  GROUNDING_VERIFIED,
  authorityBadgeClass,
  authorityLabel,
  formatConfidence,
  granularityLabel,
  groundingBadge,
  isPreliminaryPillar,
  pillarStatusPill,
  resolveGroundingTier,
} from '../utils/groundingDisplay';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

export interface FourPillarsViewProps {
  pillars: FourPillars;
  onSelectSource: (source: SourceCitation) => void;
}

type PillarKey = 'academic' | 'historical' | 'scriptural' | 'esoteric';
type PillarTabKey = 'all' | PillarKey;

function getStanceColor(stance: string): string {
  switch (stance) {
    case 'Supports':
      return 'text-emerald-400 bg-emerald-950/60 border-emerald-800';
    case 'Refutes':
      return 'text-rose-400 bg-rose-950/60 border-rose-800';
    case 'Debunked':
      return 'text-red-400 bg-red-950/60 border-red-800';
    default:
      return 'text-sky-400 bg-sky-950/60 border-sky-800';
  }
}

/**
 * Separates grounded citations (Verified Direct Quote + Grounded Summary) from
 * quarantined Unverified Leads, even if a legacy payload placed an unverified lead in `sources[]`.
 */
function partitionPillarSources(data: PillarEvaluation): {
  groundedSources: SourceCitation[];
  quarantinedLeads: SourceCitation[];
  verifiedQuoteCount: number;
  groundedSummaryCount: number;
} {
  const groundedSources: SourceCitation[] = [];
  const quarantinedLeads: SourceCitation[] = [];
  const seenLeadIds = new Set<string>();

  for (const src of data.sources || []) {
    if (resolveGroundingTier(src) === GROUNDING_LEAD) {
      const key = src.id || `${src.title}-${quarantinedLeads.length}`;
      if (!seenLeadIds.has(key)) {
        seenLeadIds.add(key);
        quarantinedLeads.push(src);
      }
    } else {
      groundedSources.push(src);
    }
  }

  for (const lead of data.unverifiedLeads || []) {
    const key = lead.id || `${lead.title}-${quarantinedLeads.length}`;
    if (!seenLeadIds.has(key)) {
      seenLeadIds.add(key);
      quarantinedLeads.push(lead);
    }
  }

  const verifiedQuoteCount = groundedSources.filter(
    (s) => resolveGroundingTier(s) === GROUNDING_VERIFIED
  ).length;
  const groundedSummaryCount = groundedSources.filter(
    (s) => resolveGroundingTier(s) === GROUNDING_SUMMARY
  ).length;

  return {
    groundedSources,
    quarantinedLeads,
    verifiedQuoteCount,
    groundedSummaryCount,
  };
}

export const FourPillarsView: React.FC<FourPillarsViewProps> = ({
  pillars,
  onSelectSource,
}) => {
  const [activeTab, setActiveTab] = useState<PillarTabKey>('academic');
  const [openLeadsMap, setOpenLeadsMap] = useState<Record<PillarKey, boolean>>({
    academic: false,
    historical: false,
    scriptural: false,
    esoteric: false,
  });
  const tabIdPrefix = useId();
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  const pillarConfig: Array<{
    key: PillarKey;
    label: string;
    shortLabel: string;
    icon: React.ComponentType<{ className?: string }>;
    description: string;
    accent: string;
    data: PillarEvaluation;
  }> = [
    {
      key: 'academic',
      label: 'Academic & Peer-Reviewed Research',
      shortLabel: 'Academic',
      icon: GraduationCap,
      description: 'Peer-reviewed studies, scientific consensus, and scholarly literature.',
      accent: 'border-emerald-500/50 text-emerald-400 bg-emerald-500/10',
      data: pillars.academic,
    },
    {
      key: 'historical',
      label: 'Historical & Archival Records',
      shortLabel: 'Historical',
      icon: Scroll,
      description: 'Primary historical records, archival documents, classical historians, and historiography.',
      accent: 'border-sky-500/50 text-sky-400 bg-sky-500/10',
      data: pillars.historical,
    },
    {
      key: 'scriptural',
      label: 'Scriptural & Textual Traditions',
      shortLabel: 'Scriptural',
      icon: BookOpen,
      description: 'Canonical religious texts, textual variants, and classical or modern commentaries.',
      accent: 'border-amber-500/50 text-amber-400 bg-amber-500/10',
      data: pillars.scriptural,
    },
    {
      key: 'esoteric',
      label: 'Esoteric, Myth & Folklore',
      shortLabel: 'Esoteric / Folklore',
      icon: Sparkles,
      description: 'Comparative mythology, folklore, esoteric traditions, and symbolic motifs.',
      accent: 'border-purple-500/50 text-purple-400 bg-purple-500/10',
      data: pillars.esoteric,
    },
  ];

  const tabOrder: PillarTabKey[] = ['all', 'academic', 'historical', 'scriptural', 'esoteric'];

  const handleTabKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>, idx: number) => {
    let nextIdx: number | null = null;
    if (e.key === 'ArrowRight') {
      nextIdx = (idx + 1) % tabOrder.length;
    } else if (e.key === 'ArrowLeft') {
      nextIdx = (idx - 1 + tabOrder.length) % tabOrder.length;
    } else if (e.key === 'Home') {
      nextIdx = 0;
    } else if (e.key === 'End') {
      nextIdx = tabOrder.length - 1;
    }

    if (nextIdx !== null) {
      e.preventDefault();
      setActiveTab(tabOrder[nextIdx]);
      tabRefs.current[nextIdx]?.focus();
    }
  };

  const toggleLeadsDrawer = (key: PillarKey) => {
    setOpenLeadsMap((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const panelId = `${tabIdPrefix}-panel`;
  const activeTabId = `${tabIdPrefix}-tab-${activeTab}`;

  return (
    <div className="space-y-5">
      {/* Top Header & Tab Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-stone-800 pb-4">
        <div>
          <h3 className="font-display font-bold text-xl text-stone-100 flex items-center gap-2">
            <Layers className="w-5 h-5 text-amber-400" />
            4-Pillar Cross-Verification
          </h3>
          <p className="text-xs text-stone-400 font-sans mt-0.5">
            Each source separates authority level from code-verified grounding status.
          </p>
        </div>

        {/* Accessible Tablist View Switcher */}
        <div
          role="tablist"
          aria-label="4-Pillar Evaluation Views"
          className="flex items-center gap-1 p-1 bg-stone-900 border border-stone-800 rounded-lg overflow-x-auto"
        >
          <button
            ref={(el) => {
              tabRefs.current[0] = el;
            }}
            type="button"
            role="tab"
            id={`${tabIdPrefix}-tab-all`}
            aria-selected={activeTab === 'all'}
            aria-controls={panelId}
            tabIndex={activeTab === 'all' ? 0 : -1}
            onClick={() => setActiveTab('all')}
            onKeyDown={(e) => handleTabKeyDown(e, 0)}
            className={`prophecy-tab px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 ${
              activeTab === 'all'
                ? 'bg-amber-600/90 text-stone-100 shadow-sm'
                : 'text-stone-400 hover:text-stone-200 hover:bg-stone-800/60'
            }`}
          >
            All 4 Pillars
          </button>
          {pillarConfig.map((p, pIdx) => {
            const Icon = p.icon;
            const tabIndexPos = pIdx + 1;
            const isSelected = activeTab === p.key;
            return (
              <button
                ref={(el) => {
                  tabRefs.current[tabIndexPos] = el;
                }}
                key={p.key}
                type="button"
                role="tab"
                id={`${tabIdPrefix}-tab-${p.key}`}
                aria-selected={isSelected}
                aria-controls={panelId}
                tabIndex={isSelected ? 0 : -1}
                onClick={() => setActiveTab(p.key)}
                onKeyDown={(e) => handleTabKeyDown(e, tabIndexPos)}
                className={`prophecy-tab px-3 py-1.5 text-xs font-medium rounded-md transition-colors flex items-center gap-1.5 whitespace-nowrap cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 ${
                  isSelected
                    ? 'bg-amber-600/90 text-stone-100 shadow-sm'
                    : 'text-stone-400 hover:text-stone-200 hover:bg-stone-800/60'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {p.shortLabel}
              </button>
            );
          })}
        </div>
      </div>

      {/* At-a-glance 4-pillar grounding strip (visible without clicking tabs) */}
      <div
        aria-label="At-a-glance 4-pillar grounding overview"
        className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5"
      >
        {pillarConfig.map((p) => {
          const Icon = p.icon;
          const pill = pillarStatusPill(p.data.evidenceStatus);
          const scoreText = formatConfidence(p.data.confidenceScore);
          const preliminary = isPreliminaryPillar(p.data);
          const { groundedSources, quarantinedLeads } = partitionPillarSources(p.data);
          const isCurrent = activeTab === p.key;

          return (
            <button
              key={`overview-${p.key}`}
              type="button"
              onClick={() => setActiveTab(p.key)}
              aria-pressed={isCurrent}
              className={`p-3 rounded-lg border text-left transition-all cursor-pointer space-y-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 ${
                isCurrent
                  ? 'bg-stone-900 border-amber-500/70 ring-1 ring-amber-500/30'
                  : 'bg-stone-950/70 border-stone-800 hover:border-stone-700 hover:bg-stone-900/60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-stone-200">
                  <Icon className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <span>{p.shortLabel}</span>
                </span>
                <span className="text-[11px] font-mono font-bold text-stone-300 shrink-0">
                  {scoreText ?? (p.data.evidenceStatus === 'Not Applicable' ? 'N/A' : 'Unscored')}
                </span>
              </div>

              <div className="flex items-center gap-1.5 flex-wrap">
                <span
                  className={`px-2 py-0.5 rounded border text-[10px] font-mono ${pill.cls}`}
                >
                  {pill.label}
                </span>
                {preliminary && (
                  <span className="px-1.5 py-0.5 rounded border text-[10px] font-mono text-sky-300 bg-sky-950/50 border-sky-800/60">
                    Preliminary
                  </span>
                )}
              </div>

              <div className="text-[10px] font-mono text-stone-500">
                {groundedSources.length} grounded{' '}
                {groundedSources.length === 1 ? 'source' : 'sources'}
                {quarantinedLeads.length > 0
                  ? ` · ${quarantinedLeads.length} ${
                      quarantinedLeads.length === 1 ? 'lead' : 'leads'
                    }`
                  : ''}
              </div>
            </button>
          );
        })}
      </div>

      {/* Grid or Single Pillar View Tabpanel */}
      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={activeTabId}
        className={`grid gap-6 ${
          activeTab === 'all' ? 'grid-cols-1 md:grid-cols-2' : 'grid-cols-1'
        }`}
      >
        {pillarConfig
          .filter((p) => activeTab === 'all' || activeTab === p.key)
          .map((pillar) => {
            const Icon = pillar.icon;
            const data = pillar.data;
            const {
              groundedSources,
              quarantinedLeads,
              verifiedQuoteCount,
              groundedSummaryCount,
            } = partitionPillarSources(data);
            const scoreText = formatConfidence(data.confidenceScore);
            const preliminary = isPreliminaryPillar(data);
            const statusPill = pillarStatusPill(data.evidenceStatus);
            const isLeadsOpen = Boolean(openLeadsMap[pillar.key]);
            const leadsDrawerId = `${tabIdPrefix}-leads-${pillar.key}`;

            return (
              <div
                key={pillar.key}
                className="rounded-xl border border-stone-800 bg-stone-900/70 p-5 space-y-4 hover:border-stone-700/80 transition-all duration-200 flex flex-col justify-between"
              >
                <div className="space-y-4">
                  {/* Pillar Header */}
                  <div className="space-y-2 border-b border-stone-800/80 pb-3">
                    <div className="flex items-start justify-between gap-3 flex-wrap">
                      <div className="flex items-center gap-2">
                        <div className={`p-1.5 rounded-lg border ${pillar.accent}`}>
                          <Icon className="w-4 h-4" />
                        </div>
                        <h4 className="font-serif font-bold text-base text-stone-100">
                          {pillar.label}
                        </h4>
                      </div>

                      <div className="flex items-center gap-1.5 flex-wrap">
                        {preliminary && (
                          <span className="px-2 py-0.5 rounded border text-[10px] font-mono uppercase tracking-wider text-sky-300 bg-sky-950/60 border-sky-700/60">
                            Preliminary
                          </span>
                        )}
                        {scoreText !== null ? (
                          <span className="font-mono text-xs text-stone-300 px-2 py-0.5 rounded bg-stone-950 border border-stone-800">
                            Confidence: <strong className="text-stone-100">{scoreText}</strong>
                          </span>
                        ) : (
                          <span
                            className={`px-2 py-0.5 rounded border text-[11px] font-mono font-semibold ${statusPill.cls}`}
                          >
                            {data.evidenceStatus || 'Insufficient Evidence'}
                          </span>
                        )}
                      </div>
                    </div>
                    <p className="text-xs text-stone-400 leading-relaxed">{pillar.description}</p>
                  </div>

                  {/* Stance Summary */}
                  {data.stanceSummary && (
                    <div className="p-3 rounded-lg bg-stone-950/80 border border-stone-800/90 space-y-1">
                      <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
                        Lens Assessment
                      </span>
                      <p className="text-sm text-stone-300 leading-relaxed font-sans">
                        {data.stanceSummary}
                      </p>
                    </div>
                  )}

                  {/* Key Findings List */}
                  {data.keyFindings && data.keyFindings.length > 0 && (
                    <div className="space-y-1.5">
                      <span className="text-[10px] font-mono uppercase tracking-wider text-amber-400/90 block">
                        Key Evidentiary Findings
                      </span>
                      <ul className="space-y-1.5 text-xs text-stone-300">
                        {data.keyFindings.map((finding, idx) => (
                          <li key={idx} className="flex items-start gap-2">
                            <span className="text-amber-500 font-mono text-[11px] shrink-0 mt-0.5">
                              ·
                            </span>
                            <span className="leading-relaxed">{finding}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Grounded Sources (Verified Direct Quotes & Grounded Summaries) */}
                  <div className="space-y-3 pt-1">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block">
                        Sources ({groundedSources.length}
                        {verifiedQuoteCount > 0 ? ` · ${verifiedQuoteCount} verified quotes` : ''}
                        {groundedSummaryCount > 0
                          ? ` · ${groundedSummaryCount} abstract/snippet ${
                              groundedSummaryCount === 1 ? 'summary' : 'summaries'
                            }`
                          : ''}
                        )
                      </span>
                    </div>

                    {groundedSources.length === 0 ? (
                      <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800/80 text-xs font-mono text-stone-400">
                        {data.evidenceStatus === 'Not Applicable'
                          ? 'Not applicable to this lens — no discipline-specific sources required.'
                          : 'Insufficient evidence: no relevant sources were retrieved for this lens.'}
                      </div>
                    ) : (
                      <div className="space-y-2.5">
                        {groundedSources.map((source) => {
                          const tier = resolveGroundingTier(source);
                          const isVerifiedQuote = tier === GROUNDING_VERIFIED;
                          const badge = groundingBadge(tier);
                          const granLabel = granularityLabel(source.contentGranularity);
                          const safeOnlineSourceUrl = sanitizeHttpUrl(source.onlineSourceUrl);
                          const authorityText = authorityLabel(source.tier);

                          return (
                            <div
                              key={source.id}
                              className="p-3.5 rounded-lg bg-stone-950/60 border border-stone-800 hover:border-stone-700 transition-all space-y-2.5 text-xs"
                            >
                              {/* Separate Source authority & Grounding status badges */}
                              <div className="flex items-center justify-between gap-2 flex-wrap">
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span
                                    title="Source authority"
                                    className={`px-2 py-0.5 rounded border text-[10px] font-mono ${authorityBadgeClass(
                                      source.tier
                                    )}`}
                                  >
                                    {authorityText}
                                  </span>
                                  <span
                                    title="Code-verified grounding status"
                                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10px] font-mono ${badge.cls}`}
                                  >
                                    {isVerifiedQuote ? (
                                      <CheckCircle2 className="w-3 h-3 shrink-0" />
                                    ) : (
                                      <FileText className="w-3 h-3 shrink-0" />
                                    )}
                                    <span>{badge.label}</span>
                                  </span>
                                  {granLabel && (
                                    <span className="px-1.5 py-0.5 rounded border border-stone-700 bg-stone-900 text-stone-400 text-[10px] font-mono">
                                      {granLabel}
                                    </span>
                                  )}
                                </div>

                                {source.stance && (
                                  <span
                                    className={`px-2 py-0.5 rounded border text-[10px] font-mono ${getStanceColor(
                                      source.stance
                                    )}`}
                                  >
                                    {source.stance}
                                  </span>
                                )}
                              </div>

                              <div>
                                <h5 className="font-serif font-bold text-sm text-stone-100 leading-snug">
                                  {source.title}
                                </h5>
                                <p className="text-[11px] text-stone-400 mt-0.5">
                                  {source.authorOrSource}
                                  {source.yearOrEra ? ` (${source.yearOrEra})` : ''}
                                  {source.work ? (
                                    <>
                                      {' '}
                                      · <span className="italic">{source.work}</span>
                                    </>
                                  ) : null}
                                </p>
                              </div>

                              {/* STRICT GROUNDING RENDERING:
                                  - Verified Direct Quote -> blockquote with quotes
                                  - Grounded Summary -> unquoted prose labelled summary from retrieved abstract/snippet */}
                              {isVerifiedQuote ? (
                                <blockquote className="border-l-2 border-emerald-600/70 pl-2.5 py-0.5 font-scholarly text-stone-200 italic text-[13px] leading-relaxed">
                                  "{source.primaryExcerpt}"
                                </blockquote>
                              ) : (
                                <div className="p-2.5 rounded bg-stone-900/70 border border-stone-800/80 space-y-1">
                                  <span className="text-[10px] font-mono uppercase tracking-wider text-sky-400/90 block">
                                    Summary from retrieved abstract/snippet
                                  </span>
                                  <p className="text-stone-300 font-sans text-xs leading-relaxed">
                                    {source.primaryExcerpt}
                                  </p>
                                </div>
                              )}

                              {/* Metadata & Actions */}
                              <div className="pt-1 flex items-center justify-between flex-wrap gap-2 text-[11px]">
                                <div className="flex items-center gap-2">
                                  {source.sourcePlatform && (
                                    <span className="text-[10px] font-mono text-sky-400 bg-sky-950/60 px-1.5 py-0.2 rounded border border-sky-800/60">
                                      {source.sourcePlatform}
                                    </span>
                                  )}
                                  {source.manuscriptOrCatalogId && (
                                    <span className="text-[10px] font-mono text-stone-500 truncate max-w-[180px]">
                                      {source.manuscriptOrCatalogId}
                                    </span>
                                  )}
                                </div>

                                <div className="flex items-center gap-3 ml-auto">
                                  {safeOnlineSourceUrl && (
                                    <a
                                      href={safeOnlineSourceUrl}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="inline-flex items-center gap-1 text-[10px] font-mono text-sky-300 hover:text-sky-200 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded"
                                    >
                                      <span>Open Source</span>
                                      <ExternalLink className="w-3 h-3" />
                                    </a>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => onSelectSource(source)}
                                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-400 hover:text-amber-300 transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded"
                                  >
                                    <span>Inspect Source</span>
                                    <ChevronRight className="w-3.5 h-3.5" />
                                  </button>
                                </div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </div>

                {/* Quarantined Unverified Leads Drawer (collapsed by default, muted, no quotes, no stance, no scores) */}
                {quarantinedLeads.length > 0 && (
                  <div className="pt-3 border-t border-stone-800/80">
                    <button
                      type="button"
                      onClick={() => toggleLeadsDrawer(pillar.key)}
                      aria-expanded={isLeadsOpen}
                      aria-controls={leadsDrawerId}
                      className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-lg bg-stone-950/70 hover:bg-stone-950 border border-stone-800 text-xs font-mono text-stone-400 hover:text-stone-300 transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
                    >
                      <span className="inline-flex items-center gap-2">
                        {isLeadsOpen ? (
                          <ChevronDown className="w-3.5 h-3.5 text-stone-400" />
                        ) : (
                          <ChevronRight className="w-3.5 h-3.5 text-stone-500" />
                        )}
                        <AlertTriangle className="w-3.5 h-3.5 text-stone-500" />
                        <span>
                          Leads to check manually (not retrieved) ({quarantinedLeads.length})
                        </span>
                      </span>
                      <span className="text-[10px] text-stone-500">
                        {isLeadsOpen ? 'Hide' : 'Show'}
                      </span>
                    </button>

                    {isLeadsOpen && (
                      <div id={leadsDrawerId} className="mt-2.5 space-y-2">
                        {quarantinedLeads.map((lead, idx) => (
                          <div
                            key={lead.id || `${lead.title}-${idx}`}
                            className="p-3 rounded-lg bg-stone-950/40 border border-stone-800/80 space-y-1.5 text-xs text-stone-400"
                          >
                            <div className="flex items-center justify-between gap-2 flex-wrap">
                              <span className="px-2 py-0.5 rounded border border-stone-700 bg-stone-900 text-stone-400 text-[10px] font-mono">
                                Unverified Lead
                              </span>
                              <span className="px-2 py-0.5 rounded border border-stone-800 bg-stone-900/70 text-stone-500 text-[10px] font-mono">
                                {authorityLabel(lead.tier)}
                              </span>
                            </div>

                            <div>
                              <h5 className="font-serif font-semibold text-sm text-stone-300 leading-snug">
                                {lead.title}
                              </h5>
                              <p className="text-[11px] text-stone-500 mt-0.5">
                                {lead.authorOrSource}
                                {lead.yearOrEra ? ` (${lead.yearOrEra})` : ''}
                                {lead.work ? ` · ${lead.work}` : ''}
                              </p>
                            </div>

                            {lead.primaryExcerpt && (
                              <p className="text-xs text-stone-400 font-sans leading-relaxed">
                                {lead.primaryExcerpt}
                              </p>
                            )}

                            <div className="pt-1 flex items-center justify-end">
                              <button
                                type="button"
                                onClick={() => onSelectSource(lead)}
                                className="inline-flex items-center gap-1 text-[11px] font-mono text-stone-400 hover:text-stone-200 transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded"
                              >
                                <span>Inspect Lead Details</span>
                                <ChevronRight className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
      </div>
    </div>
  );
};
