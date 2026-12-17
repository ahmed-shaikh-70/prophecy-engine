import React from 'react';
import { ShieldCheck, Scale, GitMerge, FileCheck, Sparkles, BookOpen } from 'lucide-react';
import type { EntityType, EpistemologicalStance, ProphecyVerdict } from '../types/prophecy';
import { confidenceBand, formatConfidence } from '../utils/groundingDisplay';

export interface VerdictGaugeProps {
  entityType?: EntityType | null;
  quickKnowledgeSummary?: string | null;
  verdict: ProphecyVerdict;
}

export const VerdictGauge: React.FC<VerdictGaugeProps> = ({
  entityType,
  quickKnowledgeSummary,
  verdict,
}) => {
  const getStanceTheme = (stance: EpistemologicalStance) => {
    switch (stance) {
      case 'Scientifically Proven':
        return {
          bg: 'bg-emerald-950/40 border-emerald-600/60',
          badge: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
          gaugeBar: 'bg-emerald-500',
          textColor: 'text-emerald-400',
          label: 'Scientifically Proven',
        };
      case 'Historically Debunked':
        return {
          bg: 'bg-rose-950/40 border-rose-600/60',
          badge: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
          gaugeBar: 'bg-rose-500',
          textColor: 'text-rose-400',
          label: 'Historically Debunked',
        };
      case 'Allegorical / Symbolic':
        return {
          bg: 'bg-sky-950/40 border-sky-600/60',
          badge: 'bg-sky-500/20 text-sky-300 border-sky-500/40',
          gaugeBar: 'bg-sky-500',
          textColor: 'text-sky-400',
          label: 'Allegorical / Symbolic',
        };
      case 'Scripturally Supported':
        return {
          bg: 'bg-amber-950/40 border-amber-600/60',
          badge: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
          gaugeBar: 'bg-amber-500',
          textColor: 'text-amber-400',
          label: 'Scripturally Supported',
        };
      case 'Syncretic Origin':
        return {
          bg: 'bg-teal-950/40 border-teal-600/60',
          badge: 'bg-teal-500/20 text-teal-300 border-teal-500/40',
          gaugeBar: 'bg-teal-500',
          textColor: 'text-teal-400',
          label: 'Syncretic Origin',
        };
      case 'Archaeological Ambiguity':
        return {
          bg: 'bg-stone-900 border-stone-600/60',
          badge: 'bg-stone-500/20 text-stone-300 border-stone-500/40',
          gaugeBar: 'bg-stone-400',
          textColor: 'text-stone-300',
          label: 'Archaeological Ambiguity',
        };
      case 'Insufficient Evidence':
        return {
          bg: 'bg-stone-900/90 border-amber-700/50',
          badge: 'bg-amber-500/15 text-amber-300 border-amber-600/40',
          gaugeBar: 'bg-amber-500',
          textColor: 'text-amber-300',
          label: 'Insufficient Evidence',
        };
      case 'Unverifiable Metaphysical Claim':
        return {
          bg: 'bg-purple-950/40 border-purple-600/60',
          badge: 'bg-purple-500/20 text-purple-300 border-purple-500/40',
          gaugeBar: 'bg-purple-500',
          textColor: 'text-purple-400',
          label: 'Unverifiable Metaphysical Claim',
        };
      default:
        return {
          bg: 'bg-stone-900/90 border-stone-700/70',
          badge: 'bg-stone-500/20 text-stone-300 border-stone-500/40',
          gaugeBar: 'bg-amber-500',
          textColor: 'text-stone-200',
          label: String(stance || 'Assessment'),
        };
    }
  };

  const theme = getStanceTheme(verdict.epistemologicalStance);
  const formattedScore = formatConfidence(verdict.confidenceScore);
  const scoreValue =
    verdict.confidenceScore != null && !Number.isNaN(verdict.confidenceScore)
      ? Math.max(0, Math.min(100, Math.round(verdict.confidenceScore)))
      : null;
  const band = confidenceBand(scoreValue);

  const hasEntityType = Boolean(entityType && entityType.trim());
  const hasQuickSummary = Boolean(quickKnowledgeSummary && quickKnowledgeSummary.trim());
  const hasSyncretism = Boolean(
    verdict.syncretismRootSummary && verdict.syncretismRootSummary.trim()
  );
  const hasHierarchyAudit = Boolean(
    verdict.strictHierarchyAudit && verdict.strictHierarchyAudit.trim()
  );

  return (
    <div
      className={`rounded-xl border p-6 ${theme.bg} shadow-xl backdrop-blur-sm space-y-6 transition-all duration-300`}
    >
      {/* Top Header: Epistemic Stance & Confidence Gauge */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-center border-b border-stone-800/80 pb-6">
        {/* Left: Stance Title & Falsifiability Badge */}
        <div className="lg:col-span-2 space-y-2">
          <div className="flex items-center gap-3 flex-wrap">
            {hasEntityType && (
              <span className="text-xs font-mono px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40 uppercase tracking-wider font-semibold inline-flex items-center gap-1">
                <Sparkles className="w-3 h-3 text-amber-400" />
                {entityType}
              </span>
            )}
            <span className="text-xs font-mono uppercase tracking-widest text-stone-400 flex items-center gap-1.5">
              <Scale className="w-3.5 h-3.5 text-amber-400" />
              Epistemological Verdict
            </span>
            {verdict.falsifiabilityStatus && (
              <span className="text-xs font-mono px-2 py-0.5 rounded bg-stone-900/90 text-stone-300 border border-stone-700/80">
                {verdict.falsifiabilityStatus}
              </span>
            )}
          </div>

          <h2
            className={`font-display text-2xl lg:text-3xl font-extrabold tracking-tight ${theme.textColor}`}
          >
            {theme.label}
          </h2>

          <p className="text-xs text-stone-400 font-sans">
            Cross-evaluated across academic, historical, scriptural, and esoteric lenses.
          </p>
        </div>

        {/* Right: Confidence Gauge */}
        <div className="p-4 rounded-lg bg-stone-950/70 border border-stone-800 space-y-2.5">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="font-mono text-stone-400 uppercase tracking-wider text-[11px]">
              Confidence
            </span>
            {formattedScore !== null ? (
              <span className="font-mono font-bold text-stone-200">
                {formattedScore} · {verdict.confidenceLabel || band}
              </span>
            ) : (
              <span className="font-mono font-semibold text-amber-300">
                {verdict.confidenceLabel || 'Insufficient Evidence'}
              </span>
            )}
          </div>

          {/* Visual Gauge Bar */}
          <div
            role="progressbar"
            aria-label="Epistemic confidence"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={scoreValue ?? undefined}
            aria-valuetext={
              formattedScore !== null
                ? `${formattedScore} (${verdict.confidenceLabel || band || 'Scored'})`
                : `Not scored — ${verdict.confidenceLabel || 'Insufficient Evidence'}`
            }
            className="w-full bg-stone-800/90 rounded-full h-3 overflow-hidden p-0.5 border border-stone-700"
          >
            {scoreValue !== null ? (
              <div
                className={`h-full rounded-full transition-all duration-700 ${theme.gaugeBar}`}
                style={{ width: `${Math.max(4, scoreValue)}%` }}
              />
            ) : (
              <div className="h-full w-full rounded-full bg-stone-800/40" />
            )}
          </div>

          <div className="flex justify-between text-[10px] font-mono text-stone-500">
            <span>Low</span>
            <span>Moderate</span>
            <span>High</span>
          </div>

          {scoreValue === null && (
            <p className="text-[11px] font-mono text-stone-400">
              No numeric score: retrieved evidence is insufficient to rate confidence.
            </p>
          )}
        </div>
      </div>

      {/* Knowledge Briefing */}
      {hasQuickSummary && (
        <div className="p-4 rounded-lg bg-stone-950/90 border border-amber-500/40 space-y-1.5 shadow-md">
          <div className="flex items-center gap-2 text-amber-400 text-xs font-mono uppercase tracking-wider font-semibold">
            <BookOpen className="w-3.5 h-3.5" />
            Knowledge Briefing
          </div>
          <p className="text-sm text-stone-200 leading-relaxed font-sans">
            {quickKnowledgeSummary}
          </p>
        </div>
      )}

      {/* Executive Summary (unquoted prose) */}
      {verdict.executiveSummary && (
        <div className="space-y-2">
          <h3 className="text-xs font-mono uppercase tracking-wider text-amber-400/90 flex items-center gap-2">
            <FileCheck className="w-3.5 h-3.5" />
            Executive Synthesis
          </h3>
          <p className="font-sans text-base sm:text-lg text-stone-200 leading-relaxed bg-stone-950/40 p-4 rounded-lg border border-stone-800/50">
            {verdict.executiveSummary}
          </p>
        </div>
      )}

      {/* Syncretism Evolution Vector (only when present) */}
      {hasSyncretism && (
        <div className="p-3.5 rounded-lg bg-stone-950/60 border border-stone-800 space-y-1.5">
          <div className="flex items-center gap-2 text-stone-400 text-xs font-mono uppercase tracking-wider">
            <GitMerge className="w-3.5 h-3.5 text-teal-400" />
            Historical Syncretism Trail
          </div>
          <p className="font-mono text-xs text-stone-300 leading-relaxed overflow-x-auto whitespace-pre-wrap">
            {verdict.syncretismRootSummary}
          </p>
        </div>
      )}

      {/* Source Authority Guardrail Audit (only when present) */}
      {hasHierarchyAudit && (
        <div className="flex items-start gap-3 p-3.5 rounded-lg bg-stone-900/80 border border-stone-800 text-xs text-stone-300">
          <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
          <div className="space-y-0.5">
            <span className="font-semibold text-stone-200 uppercase tracking-wider text-[11px] block font-mono">
              Source Authority Audit
            </span>
            <p className="text-stone-400 text-xs leading-relaxed">
              {verdict.strictHierarchyAudit}
            </p>
          </div>
        </div>
      )}
    </div>
  );
};
