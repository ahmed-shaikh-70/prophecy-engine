import React from 'react';
import { ShieldCheck, AlertCircle, Compass, Scale, GitMerge, FileCheck, Sparkles, BookOpen } from 'lucide-react';
import { EpistemologicalStance, OccultEntityType } from '../types/prophecy';

interface VerdictGaugeProps {
  entityType?: OccultEntityType;
  quickKnowledgeSummary?: string;
  verdict: {
    epistemologicalStance: EpistemologicalStance;
    confidenceScore: number;
    confidenceLabel: 'Very High' | 'High' | 'Moderate' | 'Inconclusive' | 'Metaphysical Boundary';
    executiveSummary: string;
    falsifiabilityStatus: 'Empirically Falsifiable' | 'Historically Testable' | 'Unverifiable Metaphysical' | 'Partially Testable Archeological';
    strictHierarchyAudit: string;
    syncretismRootSummary: string;
  };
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
          label: 'Allegorical / Symbolic Archetype',
        };
      case 'Scripturally Supported':
        return {
          bg: 'bg-amber-950/40 border-amber-600/60',
          badge: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
          gaugeBar: 'bg-amber-500',
          textColor: 'text-amber-400',
          label: 'Scripturally Codified & Supported',
        };
      case 'Syncretic Origin':
        return {
          bg: 'bg-teal-950/40 border-teal-600/60',
          badge: 'bg-teal-500/20 text-teal-300 border-teal-500/40',
          gaugeBar: 'bg-teal-500',
          textColor: 'text-teal-400',
          label: 'Syncretic Evolutionary Origin',
        };
      case 'Archaeological Ambiguity':
        return {
          bg: 'bg-stone-900 border-stone-600/60',
          badge: 'bg-stone-500/20 text-stone-300 border-stone-500/40',
          gaugeBar: 'bg-stone-400',
          textColor: 'text-stone-300',
          label: 'Archaeological Ambiguity',
        };
      case 'Unverifiable Metaphysical Claim':
      default:
        return {
          bg: 'bg-purple-950/40 border-purple-600/60',
          badge: 'bg-purple-500/20 text-purple-300 border-purple-500/40',
          gaugeBar: 'bg-purple-500',
          textColor: 'text-purple-400',
          label: 'Unverifiable Metaphysical Claim (Non-Falsifiable)',
        };
    }
  };

  const theme = getStanceTheme(verdict.epistemologicalStance);

  return (
    <div className={`rounded-xl border p-6 ${theme.bg} shadow-xl backdrop-blur-sm space-y-6 transition-all duration-300`}>
      {/* Top Header: Epistemic Stance & Confidence Gauge */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-center border-b border-stone-800/80 pb-6">
        {/* Left: Stance Title & Falsifiability Badge */}
        <div className="lg:col-span-2 space-y-2">
          <div className="flex items-center gap-3 flex-wrap">
            {entityType && (
              <span className="text-xs font-mono px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40 uppercase tracking-wider font-semibold flex items-center gap-1">
                <Sparkles className="w-3 h-3 text-amber-400" />
                {entityType}
              </span>
            )}
            <span className="text-xs font-mono uppercase tracking-widest text-stone-400 flex items-center gap-1.5">
              <Scale className="w-3.5 h-3.5 text-amber-400" />
              Epistemological Verdict
            </span>
            <span className="text-xs font-mono px-2 py-0.5 rounded bg-stone-900/90 text-stone-300 border border-stone-700/80">
              {verdict.falsifiabilityStatus}
            </span>
          </div>

          <h2 className={`font-display text-2xl lg:text-3xl font-extrabold tracking-tight ${theme.textColor}`}>
            {theme.label}
          </h2>

          <p className="text-xs text-stone-400 font-sans">
            Cross-evaluated across primary manuscripts, theological exegesis, peer-reviewed sciences, and esoteric transmission.
          </p>
        </div>

        {/* Right: The Verdict Gauge Meter */}
        <div className="p-4 rounded-lg bg-stone-950/70 border border-stone-800 space-y-2.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-mono text-stone-400 uppercase tracking-wider text-[11px]">
              Epistemic Confidence Gauge
            </span>
            <span className="font-mono font-bold text-stone-200">
              {verdict.confidenceScore}% · {verdict.confidenceLabel}
            </span>
          </div>

          {/* Visual Gauge Bar */}
          <div className="w-full bg-stone-800/90 rounded-full h-3 overflow-hidden p-0.5 border border-stone-700">
            <div
              className={`h-full rounded-full transition-all duration-700 ${theme.gaugeBar}`}
              style={{ width: `${Math.max(5, verdict.confidenceScore)}%` }}
            />
          </div>

          <div className="flex justify-between text-[10px] font-mono text-stone-500">
            <span>Low Certainty</span>
            <span>Historical Evidence</span>
            <span>Empirical Consensus</span>
          </div>
        </div>
      </div>

      {/* Google-Style Instant Knowledge Briefing */}
      {quickKnowledgeSummary && (
        <div className="p-4 rounded-lg bg-stone-950/90 border border-amber-500/40 space-y-1.5 shadow-md">
          <div className="flex items-center gap-2 text-amber-400 text-xs font-mono uppercase tracking-wider font-semibold">
            <BookOpen className="w-3.5 h-3.5" />
            Knowledge Briefing (Overview & Provenance)
          </div>
          <p className="text-sm text-stone-200 leading-relaxed font-sans">
            {quickKnowledgeSummary}
          </p>
        </div>
      )}

      {/* Executive Summary in Scholarly Typography */}
      <div className="space-y-2">
        <h3 className="text-xs font-mono uppercase tracking-wider text-amber-400/90 flex items-center gap-2">
          <FileCheck className="w-3.5 h-3.5" />
          Executive Synthesis
        </h3>
        <p className="font-scholarly text-lg text-stone-200 leading-relaxed italic bg-stone-950/40 p-4 rounded-lg border border-stone-800/50">
          "{verdict.executiveSummary}"
        </p>
      </div>

      {/* Syncretism Evolution Vector */}
      {verdict.syncretismRootSummary && (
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

      {/* Strict Hierarchy Audit Guardrail */}
      <div className="flex items-start gap-3 p-3.5 rounded-lg bg-stone-900/80 border border-stone-800 text-xs text-stone-300">
        <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
        <div className="space-y-0.5">
          <span className="font-semibold text-stone-200 uppercase tracking-wider text-[11px] block font-mono">
            Source Hierarchy Guardrail Audit
          </span>
          <p className="text-stone-400 text-xs leading-relaxed">
            {verdict.strictHierarchyAudit}
          </p>
        </div>
      </div>
    </div>
  );
};
