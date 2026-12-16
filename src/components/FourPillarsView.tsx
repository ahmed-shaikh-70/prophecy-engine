import React, { useId, useRef, useState } from 'react';
import {
  GraduationCap,
  Scroll,
  BookOpen,
  Sparkles,
  Layers,
  ChevronRight,
  ExternalLink,
  CheckCircle2,
  AlertTriangle,
  Info,
} from 'lucide-react';
import { FourPillars, SourceCitation } from '../types/prophecy';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

interface FourPillarsViewProps {
  pillars: FourPillars;
  onSelectSource: (source: SourceCitation) => void;
}

type PillarTabKey = 'all' | 'academic' | 'historical' | 'scriptural' | 'esoteric';

export const FourPillarsView: React.FC<FourPillarsViewProps> = ({
  pillars,
  onSelectSource,
}) => {
  const [activeTab, setActiveTab] = useState<PillarTabKey>('academic');
  const tabIdPrefix = useId();
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  const pillarConfig = [
    {
      key: 'academic' as const,
      label: 'Academic & Peer-Reviewed Science',
      shortLabel: 'Academic Science',
      icon: GraduationCap,
      description: 'Peer-reviewed studies, archaeology, genetics, geology, neuroscience, and anthropology.',
      accent: 'border-emerald-500/50 text-emerald-400 bg-emerald-500/10',
      data: pillars.academic,
    },
    {
      key: 'historical' as const,
      label: 'Historical & Ancient Manuscripts',
      shortLabel: 'Ancient Manuscripts',
      icon: Scroll,
      description: 'Cuneiform clay tablets, classical historians (Ibn Khaldun, Herodotus), and medieval chronicles.',
      accent: 'border-sky-500/50 text-sky-400 bg-sky-500/10',
      data: pillars.historical,
    },
    {
      key: 'scriptural' as const,
      label: 'Scriptural & Theological Exegesis',
      shortLabel: 'Scriptural Exegesis',
      icon: BookOpen,
      description: 'Primary canonical texts (Qur’an, Hadith, Hebrew Bible, Torah, Vedic) & classical commentaries.',
      accent: 'border-amber-500/50 text-amber-400 bg-amber-500/10',
      data: pillars.scriptural,
    },
    {
      key: 'esoteric' as const,
      label: 'Esoteric & Occult Traditions',
      shortLabel: 'Esoteric / Folklore',
      icon: Sparkles,
      description: 'Historical grimoires, Hermeticism, folklore, pre-monotheistic roots, and symbolic archetypes.',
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

  const getStanceColor = (stance: string) => {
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
  };

  const getTierBadge = (tier: number) => {
    switch (tier) {
      case 1:
        return 'text-emerald-300 bg-emerald-950/80 border-emerald-700/60';
      case 2:
        return 'text-sky-300 bg-sky-950/80 border-sky-700/60';
      case 3:
        return 'text-amber-300 bg-amber-950/80 border-amber-700/60';
      default:
        return 'text-rose-300 bg-rose-950/80 border-rose-700/60';
    }
  };

  const getVerificationBadge = (
    source: SourceCitation
  ) => {
    if (source.verificationStatus === 'Verified Retrieved' || source.quoteVerified === true) {
      return {
        label: 'Verified Retrieved',
        cls: 'text-emerald-300 bg-emerald-950/70 border-emerald-700/60',
        Icon: CheckCircle2,
      };
    }
    if (source.verificationStatus === 'Curated Archive') {
      return {
        label: 'Curated Archive',
        cls: 'text-sky-300 bg-sky-950/70 border-sky-700/60',
        Icon: Info,
      };
    }
    if (
      source.verificationStatus === 'Unverified (Model Memory)' ||
      source.verificationStatus === 'Unverified Lead' ||
      source.sourceBadge === 'Unverified Lead'
    ) {
      return {
        label:
          source.sourceBadge ||
          (source.verificationStatus === 'Unverified Lead'
            ? 'Unverified Lead'
            : 'Unverified (Model Memory)'),
        cls: 'text-amber-300 bg-amber-950/70 border-amber-700/60',
        Icon: AlertTriangle,
      };
    }
    return null;
  };

  const panelId = `${tabIdPrefix}-panel`;
  const activeTabId = `${tabIdPrefix}-tab-${activeTab}`;

  return (
    <div className="space-y-6">
      {/* Top Header & Tab Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-stone-800 pb-4">
        <div>
          <h3 className="font-display font-bold text-xl text-stone-100 flex items-center gap-2">
            <Layers className="w-5 h-5 text-amber-400" />
            4-Pillar Cross-Evaluation Model
          </h3>
          <p className="text-xs text-stone-400 font-sans mt-0.5">
            Compare evidence across empirical science, ancient manuscripts, scripture, and esoteric roots.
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
            className={`prophecy-tab px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap cursor-pointer ${
              activeTab === 'all'
                ? 'bg-amber-600/90 text-stone-100 shadow-sm'
                : 'text-stone-400 hover:text-stone-200 hover:bg-stone-800/60'
            }`}
          >
            All 4 Pillars (Side-by-Side)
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
                className={`prophecy-tab px-3 py-1.5 text-xs font-medium rounded-md transition-colors flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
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
            const unverifiedLeads = Array.isArray(data.unverifiedLeads)
              ? data.unverifiedLeads
              : [];
            const verifiedCount = data.sources.filter(
              (s) => s.verificationStatus === 'Verified Retrieved' || s.quoteVerified === true
            ).length;

            return (
              <div
                key={pillar.key}
                className="rounded-xl border border-stone-800 bg-stone-900/70 p-5 space-y-4 hover:border-stone-700/80 transition-all duration-200 flex flex-col justify-between"
              >
                {/* Pillar Header */}
                <div className="space-y-2 border-b border-stone-800/80 pb-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <div className={`p-1.5 rounded-lg border ${pillar.accent}`}>
                        <Icon className="w-4 h-4" />
                      </div>
                      <h4 className="font-serif font-bold text-base text-stone-100">
                        {pillar.label}
                      </h4>
                    </div>
                    <span className="font-mono text-xs text-stone-400">
                      Score: <strong className="text-stone-200">{data.confidenceScore}%</strong>
                    </span>
                  </div>
                  <p className="text-xs text-stone-400 leading-relaxed">
                    {pillar.description}
                  </p>
                </div>

                {/* Stance Summary */}
                <div className="p-3 rounded-lg bg-stone-950/80 border border-stone-800/90 space-y-1">
                  <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
                    Pillar Stance Assessment
                  </span>
                  <p className="text-xs text-stone-300 leading-relaxed font-scholarly text-sm">
                    {data.stanceSummary}
                  </p>
                </div>

                {/* Key Findings List */}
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

                {/* Primary Source Cards */}
                <div className="space-y-3 pt-2">
                  <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block">
                    {verifiedCount > 0
                      ? `Citations & Excerpts (${data.sources.length} · ${verifiedCount} Verified Retrieved)`
                      : `Citations & Excerpts (${data.sources.length})`}
                  </span>
                  {data.sources.length === 0 ? (
                    <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800/80 text-xs font-mono text-stone-400">
                      No verbatim-verified citations retrieved in this pillar.
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      {data.sources.map((source) => {
                        const safeOnlineSourceUrl = sanitizeHttpUrl(source.onlineSourceUrl);
                        const verificationBadge = getVerificationBadge(source);

                        return (
                          <div
                            key={source.id}
                            className="p-3.5 rounded-lg bg-stone-950/60 border border-stone-800 hover:border-stone-700 transition-all space-y-2 text-xs"
                          >
                            <div className="flex items-center justify-between gap-2 flex-wrap">
                              <div className="flex items-center gap-1.5 flex-wrap">
                                <span
                                  className={`px-2 py-0.5 rounded border text-[10px] font-mono ${getTierBadge(
                                    source.tier
                                  )}`}
                                >
                                  {source.tierLabel}
                                </span>
                                {verificationBadge && (
                                  <span
                                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10px] font-mono ${verificationBadge.cls}`}
                                  >
                                    <verificationBadge.Icon className="w-3 h-3" />
                                    <span>{verificationBadge.label}</span>
                                  </span>
                                )}
                              </div>
                              <span
                                className={`px-2 py-0.5 rounded border text-[10px] font-mono ${getStanceColor(
                                  source.stance
                                )}`}
                              >
                                {source.stance}
                              </span>
                            </div>

                            <div>
                              <h5 className="font-serif font-bold text-sm text-stone-100 leading-snug">
                                {source.title}
                              </h5>
                              <p className="text-[11px] text-stone-400 mt-0.5">
                                {source.authorOrSource} ({source.yearOrEra}) ·{' '}
                                <span className="italic">{source.work}</span>
                              </p>
                            </div>

                            {/* Quoted Excerpt */}
                            <blockquote className="border-l-2 border-amber-600/70 pl-2.5 py-0.5 font-scholarly text-stone-300 italic text-[13px] leading-relaxed line-clamp-3">
                              "{source.primaryExcerpt}"
                            </blockquote>

                            {/* Extended Context Indicator & Actions */}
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

                              <div className="flex items-center gap-2 ml-auto">
                                {safeOnlineSourceUrl && (
                                  <a
                                    href={safeOnlineSourceUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-1 text-[10px] font-mono text-sky-300 hover:text-sky-200 transition-colors"
                                    title="Open digital text on Google / Archive"
                                  >
                                    <span>Source Scan</span>
                                    <ExternalLink className="w-3 h-3" />
                                  </a>
                                )}
                                <button
                                  type="button"
                                  onClick={() => onSelectSource(source)}
                                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-400 hover:text-amber-300 transition-colors cursor-pointer"
                                >
                                  <span>Deep Context Window</span>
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

                {/* Secondary Section: Unverified Leads Outside Retrieved Corpus */}
                {unverifiedLeads.length > 0 && (
                  <div className="space-y-2.5 pt-3 border-t border-amber-800/40">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="inline-flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-amber-300 font-semibold">
                        <AlertTriangle className="w-3.5 h-3.5 text-amber-400" />
                        <span>
                          Unverified Leads / Outside Retrieved Corpus ({unverifiedLeads.length})
                        </span>
                      </span>
                      <span className="text-[10px] font-mono text-stone-400">
                        Not verbatim-verified against retrieved text
                      </span>
                    </div>
                    <div className="space-y-2">
                      {unverifiedLeads.map((lead) => {
                        const safeLeadUrl = sanitizeHttpUrl(lead.onlineSourceUrl);
                        return (
                          <div
                            key={lead.id}
                            className="p-3 rounded-lg bg-amber-950/15 border border-amber-800/40 space-y-2 text-xs"
                          >
                            <div className="flex items-center justify-between gap-2 flex-wrap">
                              <div className="flex items-center gap-1.5 flex-wrap">
                                <span
                                  className={`px-2 py-0.5 rounded border text-[10px] font-mono ${getTierBadge(
                                    lead.tier
                                  )}`}
                                >
                                  {lead.tierLabel}
                                </span>
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[10px] font-mono text-amber-300 bg-amber-950/60 border-amber-700/50">
                                  <AlertTriangle className="w-3 h-3" />
                                  <span>{lead.sourceBadge || 'Unverified Lead'}</span>
                                </span>
                              </div>
                              <span
                                className={`px-2 py-0.5 rounded border text-[10px] font-mono ${getStanceColor(
                                  lead.stance
                                )}`}
                              >
                                {lead.stance}
                              </span>
                            </div>

                            <div>
                              <h5 className="font-serif font-bold text-sm text-stone-200 leading-snug">
                                {lead.title}
                              </h5>
                              <p className="text-[11px] text-stone-400 mt-0.5">
                                {lead.authorOrSource} ({lead.yearOrEra}) ·{' '}
                                <span className="italic">{lead.work}</span>
                              </p>
                            </div>

                            <blockquote className="border-l-2 border-stone-700 pl-2.5 py-0.5 font-scholarly text-stone-400 italic text-[13px] leading-relaxed line-clamp-3">
                              "{lead.primaryExcerpt}"
                            </blockquote>

                            <div className="pt-1 flex items-center justify-between flex-wrap gap-2 text-[11px]">
                              {lead.sourcePlatform && (
                                <span className="text-[10px] font-mono text-stone-400 bg-stone-900 px-1.5 py-0.2 rounded border border-stone-800">
                                  {lead.sourcePlatform}
                                </span>
                              )}
                              <div className="flex items-center gap-2 ml-auto">
                                {safeLeadUrl && (
                                  <a
                                    href={safeLeadUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-1 text-[10px] font-mono text-stone-300 hover:text-amber-300 transition-colors"
                                  >
                                    <span>External Lead</span>
                                    <ExternalLink className="w-3 h-3" />
                                  </a>
                                )}
                                <button
                                  type="button"
                                  onClick={() => onSelectSource(lead)}
                                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-300/90 hover:text-amber-200 transition-colors cursor-pointer"
                                >
                                  <span>Inspect Lead</span>
                                  <ChevronRight className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
      </div>
    </div>
  );
};
