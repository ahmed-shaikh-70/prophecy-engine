import React, { useEffect, useId, useRef, useState } from 'react';
import { SlidersHorizontal, RefreshCw, Copy, Check, ExternalLink } from 'lucide-react';
import {
  DomainWeights,
  FourPillars,
  ProvenanceType,
  VerifyMythLiveResult,
} from '../types/prophecy';
import { apiFetch, extractApiError } from '../utils/apiClient';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';
import { clampText, MAX_QUERY_LEN } from '../utils/validationLimits';

interface PreferenceWeightSlidersProps {
  reportId?: string;
  activeQuery: string;
  pillars: FourPillars;
  weights?: DomainWeights;
  onChangeWeights?: (next: DomainWeights) => void;
}

const DEFAULT_WEIGHTS: DomainWeights = {
  occult_history: 80,
  scriptural_concept: 75,
  ancient_archaeology: 90,
  scientific_myth: 85,
};

const PROVENANCE_FACTOR: Record<ProvenanceType, number> = {
  primary_source: 1.0,
  scholarly: 1.0,
  secondary_source: 0.95,
  generational_unsourced: 0.95,
  unknown: 0.9,
};

const PROVENANCE_OPTIONS: { value: ProvenanceType; label: string }[] = [
  { value: 'primary_source', label: 'Primary Source (×1.00)' },
  { value: 'scholarly', label: 'Peer-Reviewed Scholarly (×1.00)' },
  { value: 'secondary_source', label: 'Secondary Source (×0.95)' },
  { value: 'generational_unsourced', label: 'Generational / Unsourced (×0.95)' },
  { value: 'unknown', label: 'Unknown Provenance (×0.90)' },
];

const SLIDER_CONFIG: {
  key: keyof DomainWeights;
  label: string;
  pillarKey: keyof FourPillars;
  accentText: string;
}[] = [
  {
    key: 'occult_history',
    label: 'Occult History',
    pillarKey: 'esoteric',
    accentText: 'text-purple-300',
  },
  {
    key: 'scriptural_concept',
    label: 'Scriptural Concept',
    pillarKey: 'scriptural',
    accentText: 'text-amber-300',
  },
  {
    key: 'ancient_archaeology',
    label: 'Ancient Archaeology',
    pillarKey: 'historical',
    accentText: 'text-sky-300',
  },
  {
    key: 'scientific_myth',
    label: 'Scientific Myth',
    pillarKey: 'academic',
    accentText: 'text-emerald-300',
  },
];

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof Error && err.name === 'AbortError') ||
    (typeof err === 'object' &&
      err !== null &&
      'name' in err &&
      (err as { name?: unknown }).name === 'AbortError')
  );
}

function getStanceBadgeClass(stance?: string): string {
  switch ((stance || '').toUpperCase()) {
    case 'SUPPORTS':
      return 'bg-emerald-950/70 text-emerald-300 border-emerald-700/60';
    case 'REFUTES':
      return 'bg-rose-950/70 text-rose-300 border-rose-700/60';
    case 'NUANCED':
      return 'bg-amber-950/70 text-amber-300 border-amber-700/60';
    default:
      return 'bg-stone-900 text-stone-400 border-stone-700';
  }
}

function computeCompositeScore(
  scores: Record<keyof DomainWeights, number | null | undefined>,
  weights: DomainWeights,
  provenanceFactor: number
): number | null {
  const validKeys = (Object.keys(scores) as (keyof DomainWeights)[]).filter((k) => {
    const val = scores[k];
    return typeof val === 'number' && Number.isFinite(val);
  });
  if (validKeys.length === 0) return null;

  const rawWeights = validKeys.map((k) => Math.max(0, weights[k]));
  const totalWeight = rawWeights.reduce((sum, w) => sum + w, 0);

  if (totalWeight <= 0) {
    const equalMean =
      validKeys.reduce((sum, k) => sum + (scores[k] as number), 0) / validKeys.length;
    return Math.round(equalMean * provenanceFactor);
  }

  const weightedSum = validKeys.reduce(
    (sum, k, idx) => sum + (scores[k] as number) * rawWeights[idx],
    0
  );
  return Math.round((weightedSum / totalWeight) * provenanceFactor);
}

export const PreferenceWeightSliders: React.FC<PreferenceWeightSlidersProps> = ({
  reportId,
  activeQuery,
  pillars,
  weights: controlledWeights,
  onChangeWeights,
}) => {
  const baseId = useId();
  const provenanceSelectId = `${baseId}-provenance`;
  const [internalWeights, setInternalWeights] = useState<DomainWeights>(DEFAULT_WEIGHTS);
  const [provenanceType, setProvenanceType] = useState<ProvenanceType>('scholarly');
  const [liveResult, setLiveResult] = useState<VerifyMythLiveResult | null>(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [copiedJson, setCopiedJson] = useState(false);

  const syncAbortRef = useRef<AbortController | null>(null);
  const weights = controlledWeights ?? internalWeights;

  const updateWeights = (next: DomainWeights) => {
    if (controlledWeights === undefined) {
      setInternalWeights(next);
    }
    onChangeWeights?.(next);
  };

  // Abort any in-flight live sync and reset stale results when query or dossier changes
  useEffect(() => {
    syncAbortRef.current?.abort();
    syncAbortRef.current = null;
    setLiveResult(null);
    setSyncError(null);
    setIsSyncing(false);
    if (controlledWeights === undefined) {
      setInternalWeights(DEFAULT_WEIGHTS);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeQuery, reportId]);

  useEffect(() => {
    return () => {
      syncAbortRef.current?.abort();
      syncAbortRef.current = null;
    };
  }, []);

  const baseScores: Record<keyof DomainWeights, number> = {
    occult_history: pillars.esoteric.confidenceScore,
    scriptural_concept: pillars.scriptural.confidenceScore,
    ancient_archaeology: pillars.historical.confidenceScore,
    scientific_myth: pillars.academic.confidenceScore,
  };

  const currentProvenanceFactor = PROVENANCE_FACTOR[provenanceType];

  const compositeScore: number | null = liveResult
    ? computeCompositeScore(
        liveResult.evaluation.domain_scores,
        weights,
        currentProvenanceFactor
      )
    : computeCompositeScore(baseScores, weights, currentProvenanceFactor);

  const getDomainDisplayScore = (key: keyof DomainWeights): number | null => {
    if (liveResult?.evaluation?.domain_scores) {
      const liveVal = liveResult.evaluation.domain_scores[key];
      return liveVal != null ? Math.round(liveVal) : null;
    }
    return Math.round(baseScores[key]);
  };

  const getCompositeBadge = (score: number | null) => {
    if (score === null) {
      return {
        label: 'Insufficient Primary Evidence',
        cls: 'bg-stone-800/80 text-stone-300 border-stone-600',
      };
    }
    if (score >= 70) {
      return {
        label: 'High Cross-Domain Match',
        cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-700/60',
      };
    }
    if (score >= 45) {
      return {
        label: 'Synthetic / Mixed Folklore',
        cls: 'bg-amber-500/15 text-amber-300 border-amber-700/60',
      };
    }
    return {
      label: 'Low Empirical Support',
      cls: 'bg-rose-500/15 text-rose-300 border-rose-700/60',
    };
  };

  const buildPayload = () => ({
    myth_prompt: clampText(activeQuery.trim(), MAX_QUERY_LEN),
    provenance_type: provenanceType,
    matching_preferences: {
      occult_history: Number((weights.occult_history / 100).toFixed(2)),
      scriptural_concept: Number((weights.scriptural_concept / 100).toFixed(2)),
      ancient_archaeology: Number((weights.ancient_archaeology / 100).toFixed(2)),
      scientific_myth: Number((weights.scientific_myth / 100).toFixed(2)),
    },
  });

  const handleSliderInput = (key: keyof DomainWeights, val: number) => {
    updateWeights({ ...weights, [key]: val });
  };

  const applyPreset = (preset: 'balanced' | 'empirical' | 'esoteric') => {
    if (preset === 'balanced') {
      updateWeights({
        occult_history: 75,
        scriptural_concept: 75,
        ancient_archaeology: 75,
        scientific_myth: 75,
      });
    } else if (preset === 'empirical') {
      updateWeights({
        occult_history: 15,
        scriptural_concept: 35,
        ancient_archaeology: 100,
        scientific_myth: 95,
      });
    } else {
      updateWeights({
        occult_history: 100,
        scriptural_concept: 90,
        ancient_archaeology: 30,
        scientific_myth: 45,
      });
    }
  };

  const handleSyncLiveScores = async () => {
    const clampedQuery = clampText(activeQuery.trim(), MAX_QUERY_LEN);
    if (isSyncing || clampedQuery.length < 3) return;

    syncAbortRef.current?.abort();
    const controller = new AbortController();
    syncAbortRef.current = controller;

    setIsSyncing(true);
    setSyncError(null);
    try {
      const res = await apiFetch('/api/v1/verify-myth', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify(buildPayload()),
      });
      if (controller.signal.aborted) return;

      if (!res.ok) {
        const msg = await extractApiError(res, `Verify myth failed (${res.status})`);
        throw new Error(msg);
      }
      const data = (await res.json()) as VerifyMythLiveResult;
      if (controller.signal.aborted) return;
      setLiveResult(data);
    } catch (err: unknown) {
      if (controller.signal.aborted || isAbortError(err)) {
        return;
      }
      const message =
        err instanceof Error ? err.message : 'Unable to sync live domain scores.';
      setSyncError(message);
    } finally {
      if (syncAbortRef.current === controller) {
        syncAbortRef.current = null;
      }
      if (!controller.signal.aborted) {
        setIsSyncing(false);
      }
    }
  };

  const handleCopyPayload = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(buildPayload(), null, 2));
      setCopiedJson(true);
      setTimeout(() => setCopiedJson(false), 1800);
    } catch {
      /* clipboard blocked */
    }
  };

  const badge = getCompositeBadge(compositeScore);

  return (
    <section className="rounded-xl border border-stone-800 bg-stone-900/75 p-5 space-y-4 shadow-xl">
      {/* Header & Composite Preference Score */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 border-b border-stone-800 pb-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="px-2 py-0.5 rounded bg-amber-950/70 border border-amber-700/60 text-[10px] font-mono uppercase tracking-widest text-amber-300 flex items-center gap-1.5">
              <SlidersHorizontal className="w-3 h-3 text-amber-400" />
              Matching Preference Weights
            </span>
            {liveResult && (
              <span className="px-2 py-0.5 rounded bg-emerald-950/70 border border-emerald-700/60 text-[10px] font-mono uppercase text-emerald-300">
                NLI Synced ({liveResult.engine}) · Provenance ×{currentProvenanceFactor}
              </span>
            )}
          </div>
          <h3 className="font-serif font-bold text-lg text-stone-100">
            Domain Weighting &amp; Live NLI Epistemic Matrix
          </h3>
          <p className="text-xs text-stone-400 font-sans">
            Adjust domain weighting sliders or sync live NLI stance classification via{' '}
            <code className="text-amber-300 font-mono text-[11px]">POST /api/v1/verify-myth</code>.
          </p>
        </div>

        <div className="flex items-center gap-4 shrink-0">
          <div className="text-right">
            <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block">
              Preference Match Score
            </span>
            <div className="flex items-baseline justify-end gap-2 mt-0.5">
              <span className="font-display font-extrabold text-3xl text-stone-100">
                {compositeScore !== null ? `${compositeScore}%` : 'N/A'}
              </span>
              <span className={`px-2 py-0.5 rounded border text-[10px] font-mono uppercase ${badge.cls}`}>
                {badge.label}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Presets, Provenance Selector & Action Controls */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-mono uppercase tracking-wider text-stone-500 mr-1">
            Presets:
          </span>
          <button
            type="button"
            onClick={() => applyPreset('balanced')}
            className="px-2.5 py-1 rounded-md border border-stone-700 bg-stone-950 hover:bg-stone-800 text-[11px] font-mono text-stone-200 transition-colors cursor-pointer"
          >
            Balanced (1:1:1:1)
          </button>
          <button
            type="button"
            onClick={() => applyPreset('empirical')}
            className="px-2.5 py-1 rounded-md border border-stone-800 bg-stone-950 hover:border-emerald-700/60 text-[11px] font-mono text-stone-300 transition-colors cursor-pointer"
          >
            Strict Empirical
          </button>
          <button
            type="button"
            onClick={() => applyPreset('esoteric')}
            className="px-2.5 py-1 rounded-md border border-stone-800 bg-stone-950 hover:border-purple-700/60 text-[11px] font-mono text-stone-300 transition-colors cursor-pointer"
          >
            Folklore &amp; Esoteric
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <div className="flex items-center gap-2">
            <label
              htmlFor={provenanceSelectId}
              className="text-[11px] font-mono uppercase tracking-wider text-stone-400"
            >
              Provenance Type
            </label>
            <select
              id={provenanceSelectId}
              value={provenanceType}
              onChange={(e) => setProvenanceType(e.target.value as ProvenanceType)}
              className="px-2.5 py-1.5 rounded-lg border border-stone-700 bg-stone-950 text-xs font-mono text-stone-200 focus:border-amber-500 focus:outline-none cursor-pointer"
            >
              {PROVENANCE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            onClick={() => void handleCopyPayload()}
            className="px-3 py-1.5 rounded-lg border border-stone-700 bg-stone-950 hover:bg-stone-800 text-xs font-mono text-stone-300 flex items-center gap-1.5 transition-colors cursor-pointer"
          >
            {copiedJson ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
            <span>{copiedJson ? 'Copied JSON' : 'Copy Payload'}</span>
          </button>

          <button
            type="button"
            onClick={() => void handleSyncLiveScores()}
            disabled={isSyncing}
            className="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-400 text-xs font-mono font-semibold flex items-center gap-1.5 transition-colors cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isSyncing ? 'animate-spin' : ''}`} />
            <span>{isSyncing ? 'Syncing...' : 'Sync Live Scores'}</span>
          </button>
        </div>
      </div>

      {/* 4 Native Range Sliders */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
        {SLIDER_CONFIG.map((cfg) => {
          const val = weights[cfg.key];
          const domainScore = getDomainDisplayScore(cfg.key);
          const inputId = `${baseId}-${cfg.key}`;
          return (
            <div
              key={cfg.key}
              className="p-3 rounded-lg bg-stone-950/80 border border-stone-800 space-y-1.5"
            >
              <div className="flex items-center justify-between text-xs">
                <label htmlFor={inputId} className={`font-medium ${cfg.accentText}`}>
                  {cfg.label}
                </label>
                <span className="font-mono text-stone-200 font-semibold">{val}%</span>
              </div>
              <input
                id={inputId}
                type="range"
                min={0}
                max={100}
                step={1}
                value={val}
                aria-valuetext={`${val}% weight`}
                onChange={(e) => handleSliderInput(cfg.key, Number(e.target.value))}
                style={
                  {
                    '--control-value': val,
                    '--attr-min': 0,
                    '--attr-max': 100,
                  } as React.CSSProperties
                }
                className="prophecy-slider"
              />
              <div className="flex items-center justify-between text-[10px] font-mono text-stone-500">
                <span>{liveResult ? 'NLI Domain Score' : 'Dossier Evidence Score'}</span>
                <span className="text-stone-300 font-semibold">
                  {domainScore !== null ? `${domainScore}%` : 'N/A'}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {syncError && (
        <div
          role="alert"
          className="p-3 rounded-lg bg-rose-950/50 border border-rose-800 text-xs text-rose-200"
        >
          {syncError}
        </div>
      )}

      {/* Live Retrieved NLI Evidence Summary when Synced */}
      {liveResult && (
        <div className="p-4 rounded-lg bg-stone-950/80 border border-emerald-800/50 space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2 text-[11px] font-mono">
            <span className="uppercase tracking-wider text-emerald-400 font-semibold">
              Live NLI Stance Verification Across 4 Domains
            </span>
            {liveResult.evaluation.status && (
              <span className="text-stone-400">Status: {liveResult.evaluation.status}</span>
            )}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
            {SLIDER_CONFIG.map((cfg) => {
              const ev = liveResult.evidence?.[cfg.key];
              if (!ev) return null;
              return (
                <div
                  key={cfg.key}
                  className="p-2.5 rounded-lg bg-stone-900/80 border border-stone-800 space-y-2 text-xs"
                >
                  <div className="flex items-center justify-between text-[10px] font-mono">
                    <span className={cfg.accentText}>{cfg.label}</span>
                    <span className="text-stone-400">{ev.sources_found} found</span>
                  </div>
                  {ev.top_sources.length === 0 ? (
                    <div className="p-2 rounded bg-stone-950 border border-stone-800/80 text-[11px] font-mono text-stone-500">
                      {ev.status || 'Insufficient Primary Evidence'}
                    </div>
                  ) : (
                    ev.top_sources.slice(0, 2).map((src, i) => {
                      const safeUrl = sanitizeHttpUrl(src.url);
                      return (
                        <div
                          key={i}
                          className="p-2 rounded bg-stone-950 border border-stone-800/80 space-y-1"
                        >
                          <div className="flex items-center justify-between gap-1 flex-wrap text-[9px] font-mono">
                            <span
                              className={`px-1.5 py-0.5 rounded border uppercase ${getStanceBadgeClass(
                                src.stance
                              )}`}
                            >
                              {src.stance || 'UNVERIFIED'}
                              {src.stance_confidence != null &&
                                ` ${(src.stance_confidence * 100).toFixed(0)}%`}
                            </span>
                            <span className="text-stone-500">{src.origin}</span>
                          </div>
                          {safeUrl ? (
                            <a
                              href={safeUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-[11px] font-medium text-stone-200 hover:text-amber-300 line-clamp-2 flex items-start justify-between gap-1"
                            >
                              <span>{src.title}</span>
                              <ExternalLink className="w-3 h-3 text-stone-500 shrink-0 mt-0.5" />
                            </a>
                          ) : (
                            <div className="text-[11px] font-medium text-stone-200 line-clamp-2">
                              {src.title}
                            </div>
                          )}
                          {src.quote_verified && src.evidence_quote ? (
                            <p className="text-[10px] italic text-stone-400 border-l border-amber-600/60 pl-1.5 line-clamp-2">
                              "{src.evidence_quote}"
                            </p>
                          ) : (
                            <p className="text-[10px] font-mono text-stone-500">
                              No verified verbatim quote
                            </p>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
};
