import React, { useEffect, useId, useRef, useState } from 'react';
import {
  Languages,
  Search,
  ExternalLink,
  Copy,
  Check,
  RefreshCw,
  AlertTriangle,
  CheckCircle2,
  BookOpen,
} from 'lucide-react';
import {
  ClaimCategory,
  LinguisticEvidenceSource,
  LinguisticRootItem,
  ProphecyReport,
} from '../types/prophecy';
import { apiFetch, extractApiError } from '../utils/apiClient';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';
import {
  clampText,
  MAX_CATEGORY_LEN,
  MAX_LEXEME_LEN,
  MAX_QUERY_LEN,
} from '../utils/validationLimits';

export interface LinguisticCacheEntry {
  source: string;
  roots: LinguisticRootItem[];
  evidenceSources?: LinguisticEvidenceSource[];
}

interface LinguisticRootsPanelProps {
  activeTopic: string;
  category: ClaimCategory;
  fallbackEtymology?: ProphecyReport['etymologyAndLinguisticRoots'];
  cacheMap?: Map<string, LinguisticCacheEntry>;
}

const MODULE_LINGUISTIC_CACHE = new Map<string, LinguisticCacheEntry>();

const STRATA_FILTERS = ['all', 'Ancient', 'Historic', 'Exoteric', 'Archaeological'] as const;

const STRATUM_BADGE: Record<string, string> = {
  Ancient: 'bg-amber-950/60 text-amber-300 border-amber-700/60',
  Historic: 'bg-sky-950/60 text-sky-300 border-sky-700/60',
  Exoteric: 'bg-purple-950/60 text-purple-300 border-purple-700/60',
  Archaeological: 'bg-emerald-950/60 text-emerald-300 border-emerald-700/60',
};

function sanitizeEvidenceSources(raw: unknown): LinguisticEvidenceSource[] {
  if (!Array.isArray(raw)) return [];
  const out: LinguisticEvidenceSource[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const obj = item as Record<string, unknown>;
    const title = String(obj.title || '').trim();
    const source = String(obj.source || '').trim();
    if (!title) continue;
    out.push({
      title,
      url: sanitizeHttpUrl(typeof obj.url === 'string' ? obj.url : undefined) ?? null,
      source: source || 'Scholarly Corpus',
      snippet: typeof obj.snippet === 'string' ? obj.snippet.trim() : undefined,
    });
  }
  return out;
}

export const LinguisticRootsPanel: React.FC<LinguisticRootsPanelProps> = ({
  activeTopic,
  category,
  fallbackEtymology,
  cacheMap,
}) => {
  const tabIdPrefix = useId();
  const activeCache = cacheMap ?? MODULE_LINGUISTIC_CACHE;
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  const [roots, setRoots] = useState<LinguisticRootItem[]>([]);
  const [evidenceSources, setEvidenceSources] = useState<LinguisticEvidenceSource[]>([]);
  const [dataSource, setDataSource] = useState<string>('loading');
  const [activeFilter, setActiveFilter] = useState<string>('all');
  const [customLexeme, setCustomLexeme] = useState<string>('');
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isAnalyzingLexeme, setIsAnalyzingLexeme] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedJson, setCopiedJson] = useState<boolean>(false);
  const lexemeAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      lexemeAbortRef.current?.abort();
      lexemeAbortRef.current = null;
    };
  }, []);

  const seedFromEtymology = (): LinguisticRootItem[] => {
    if (!fallbackEtymology || fallbackEtymology.length === 0) return [];
    const strataCycle = ['Ancient', 'Historic', 'Exoteric', 'Archaeological'];
    return fallbackEtymology.map((e, i) => ({
      term: e.rootTerm,
      stratum: strataCycle[i % strataCycle.length],
      period: e.language,
      rootEtymology: `${e.language} Root Lexicon`,
      originalMeaning: e.literalMeaning,
      modernDriftMeaning: e.historicalDrift,
      driftDelta: 'Diachronic Drift',
      scholarQuery: `${e.rootTerm} ${e.language} etymology`,
    }));
  };

  useEffect(() => {
    lexemeAbortRef.current?.abort();
    lexemeAbortRef.current = null;
    setIsAnalyzingLexeme(false);

    const clampedTopic = clampText(activeTopic.trim(), MAX_QUERY_LEN);
    const clampedCategory = clampText(category, MAX_CATEGORY_LEN);
    const topicKey = `${clampedTopic.toLowerCase()}::${clampedCategory}`;
    const cached = activeCache.get(topicKey);
    if (cached) {
      setRoots(cached.roots);
      setDataSource(cached.source);
      setEvidenceSources(cached.evidenceSources ?? []);
      setIsLoading(false);
      setError(null);
      return;
    }

    const seeded = seedFromEtymology();
    if (seeded.length > 0) {
      setRoots(seeded);
      setDataSource('dossier-seed');
    } else {
      setRoots([]);
      setDataSource('loading');
    }
    setEvidenceSources([]);

    if (clampedTopic.length < 2) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);
    setError(null);

    apiFetch('/api/v1/linguistic-roots', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: clampedTopic, category: clampedCategory }),
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) {
          const msg = await extractApiError(res, `Failed (${res.status})`);
          throw new Error(msg);
        }
        return res.json();
      })
      .then((data: {
        source?: string;
        roots?: LinguisticRootItem[];
        evidenceSources?: unknown;
      }) => {
        if (controller.signal.aborted) return;
        const safeEvidence = sanitizeEvidenceSources(data.evidenceSources);
        setEvidenceSources(safeEvidence);
        if (Array.isArray(data.roots) && data.roots.length > 0) {
          const srcName = data.source || 'gemini';
          activeCache.set(topicKey, {
            source: srcName,
            roots: data.roots,
            evidenceSources: safeEvidence,
          });
          setRoots(data.roots);
          setDataSource(srcName);
        }
      })
      .catch((err: unknown) => {
        if (
          controller.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError') ||
          (typeof err === 'object' &&
            err !== null &&
            'name' in err &&
            (err as { name?: unknown }).name === 'AbortError')
        ) {
          return;
        }
        const message =
          err instanceof Error
            ? err.message
            : 'Unable to load linguistic root analysis.';
        setError(message);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoading(false);
        }
      });

    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTopic, category, activeCache]);

  const handleAnalyzeLexeme = async (e: React.FormEvent) => {
    e.preventDefault();
    const lex = clampText(customLexeme.trim(), MAX_LEXEME_LEN);
    const clampedTopic = clampText(activeTopic.trim(), MAX_QUERY_LEN);
    const clampedCategory = clampText(category, MAX_CATEGORY_LEN);
    if (lex.length < 2 || clampedTopic.length < 2) return;

    lexemeAbortRef.current?.abort();
    const controller = new AbortController();
    lexemeAbortRef.current = controller;

    setIsAnalyzingLexeme(true);
    setError(null);

    try {
      const res = await apiFetch('/api/v1/linguistic-roots', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({
          query: clampedTopic,
          lexeme: lex,
          category: clampedCategory,
        }),
      });
      if (controller.signal.aborted) return;

      if (!res.ok) {
        const msg = await extractApiError(res, `Failed (${res.status})`);
        throw new Error(msg);
      }
      const data = (await res.json()) as {
        source?: string;
        roots?: LinguisticRootItem[];
        evidenceSources?: unknown;
      };
      if (controller.signal.aborted) return;

      if (Array.isArray(data.roots)) {
        const safeEvidence = sanitizeEvidenceSources(data.evidenceSources);
        setRoots(data.roots);
        setEvidenceSources(safeEvidence);
        setDataSource(data.source || 'gemini');
        setActiveFilter('all');
      }
    } catch (err: unknown) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError') ||
        (typeof err === 'object' &&
          err !== null &&
          'name' in err &&
          (err as { name?: unknown }).name === 'AbortError')
      ) {
        return;
      }
      const message =
        err instanceof Error
          ? err.message
          : 'Failed to extract custom lexeme root.';
      setError(message);
    } finally {
      if (lexemeAbortRef.current === controller) {
        lexemeAbortRef.current = null;
      }
      if (!controller.signal.aborted) {
        setIsAnalyzingLexeme(false);
      }
    }
  };

  const handleCopyRootJson = async () => {
    try {
      await navigator.clipboard.writeText(
        JSON.stringify(
          {
            endpoint: '/api/v1/linguistic-roots',
            query: activeTopic,
            roots,
            evidenceSources,
          },
          null,
          2
        )
      );
      setCopiedJson(true);
      setTimeout(() => setCopiedJson(false), 1800);
    } catch {
      /* ignore clipboard error */
    }
  };

  const handleFilterKeyDown = (e: React.KeyboardEvent, idx: number) => {
    let nextIdx: number | null = null;
    if (e.key === 'ArrowRight') {
      nextIdx = (idx + 1) % STRATA_FILTERS.length;
    } else if (e.key === 'ArrowLeft') {
      nextIdx = (idx - 1 + STRATA_FILTERS.length) % STRATA_FILTERS.length;
    } else if (e.key === 'Home') {
      nextIdx = 0;
    } else if (e.key === 'End') {
      nextIdx = STRATA_FILTERS.length - 1;
    }
    if (nextIdx === null) return;
    e.preventDefault();
    setActiveFilter(STRATA_FILTERS[nextIdx]);
    tabRefs.current[nextIdx]?.focus();
  };

  const visibleRoots =
    activeFilter === 'all'
      ? roots
      : roots.filter((r) => r.stratum.toLowerCase() === activeFilter.toLowerCase());

  return (
    <section className="space-y-6 animate-in fade-in duration-200">
      {/* Header Banner */}
      <div className="rounded-xl border border-stone-800 bg-stone-900/80 p-5 sm:p-6 space-y-5 shadow-xl">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-1.5 max-w-3xl">
            <div className="inline-flex items-center gap-2 px-2.5 py-0.5 rounded bg-amber-950/60 border border-amber-700/50 text-[10px] font-mono uppercase tracking-widest text-amber-300">
              <Languages className="w-3.5 h-3.5 text-amber-400" />
              <span>Diachronic Philology · Zero-Vagueness Root Recovery</span>
            </div>
            <h2 className="font-serif font-bold text-2xl sm:text-3xl text-stone-100">
              Linguistic Roots &amp; Semantic Drift
            </h2>
            <p className="text-xs sm:text-sm text-stone-400 leading-relaxed">
              Recovers what key terms across <strong className="text-stone-200">Ancient</strong>,{' '}
              <strong className="text-stone-200">Historic</strong>,{' '}
              <strong className="text-stone-200">Exoteric</strong>, and{' '}
              <strong className="text-stone-200">Archaeological</strong> strata meant in their original contemporaneous period for{' '}
              <span className="text-amber-300 font-medium">"{activeTopic}"</span>.
            </p>
          </div>

          <div className="p-3.5 rounded-xl bg-stone-950 border border-stone-800 shrink-0 lg:w-72 space-y-2">
            <div className="flex items-center justify-between text-[11px] font-mono text-stone-400">
              <span>LEXICON ENGINE</span>
              <span className="text-emerald-400">
                ● {isLoading ? 'ANALYZING' : dataSource.toUpperCase()}
              </span>
            </div>
            <div className="text-xs font-mono text-stone-200 truncate">
              POST /api/v1/linguistic-roots
            </div>
            <div className="flex items-center justify-between text-[11px] font-mono text-stone-400 pt-1">
              <span>
                Terms: <strong className="text-stone-100">{visibleRoots.length}</strong>
              </span>
              <button
                type="button"
                onClick={() => void handleCopyRootJson()}
                className="inline-flex items-center gap-1 text-amber-400 hover:text-amber-300 underline cursor-pointer"
              >
                {copiedJson ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                <span>{copiedJson ? 'Copied' : 'Copy Root JSON'}</span>
              </button>
            </div>
          </div>
        </div>

        {/* Stratum Filter Tablist + Custom Lexeme Lookup */}
        <div className="pt-4 border-t border-stone-800 flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div
            role="tablist"
            aria-label="Context Stratum Filter"
            className="flex items-center gap-1.5 overflow-x-auto pb-1"
          >
            {STRATA_FILTERS.map((stratum, idx) => {
              const selected = activeFilter === stratum;
              return (
                <button
                  key={stratum}
                  ref={(el) => {
                    tabRefs.current[idx] = el;
                  }}
                  type="button"
                  role="tab"
                  id={`${tabIdPrefix}-${stratum}`}
                  aria-selected={selected}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => setActiveFilter(stratum)}
                  onKeyDown={(e) => handleFilterKeyDown(e, idx)}
                  className={`prophecy-tab px-3 py-1.5 rounded-lg text-xs font-mono whitespace-nowrap transition-colors cursor-pointer ${
                    selected
                      ? 'bg-amber-950/70 text-amber-300 border border-amber-700/60'
                      : 'bg-stone-950 text-stone-400 hover:text-stone-200 border border-stone-800'
                  }`}
                >
                  {stratum === 'all' ? `All Strata (${roots.length})` : stratum}
                </button>
              );
            })}
          </div>

          <form onSubmit={(e) => void handleAnalyzeLexeme(e)} className="flex items-center gap-2">
            <div className="relative flex-1 sm:w-64">
              <Search className="w-3.5 h-3.5 text-stone-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={customLexeme}
                maxLength={MAX_LEXEME_LEN}
                onChange={(e) => setCustomLexeme(clampText(e.target.value, MAX_LEXEME_LEN))}
                aria-label="Inspect specific ancient term or root"
                placeholder="Inspect specific ancient term or root..."
                className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-stone-950 border border-stone-700 focus:border-amber-500 focus:outline-none text-xs text-stone-100 placeholder-stone-500"
              />
            </div>
            <button
              type="submit"
              disabled={isAnalyzingLexeme || customLexeme.trim().length < 2}
              className="px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-500 text-xs font-mono font-semibold shrink-0 transition-colors cursor-pointer"
            >
              {isAnalyzingLexeme ? 'Extracting...' : 'Extract Root'}
            </button>
          </form>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="p-3.5 rounded-xl bg-rose-950/40 border border-rose-800 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {/* Grounded Philological Evidence Sources */}
      {evidenceSources.length > 0 && (
        <div className="rounded-xl border border-stone-800 bg-stone-900/60 p-4 space-y-3">
          <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-wider text-emerald-400 font-semibold">
            <BookOpen className="w-3.5 h-3.5" />
            <span>Retrieved Philological Corpus Sources ({evidenceSources.length})</span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {evidenceSources.map((src, idx) => {
              const safeUrl = sanitizeHttpUrl(src.url);
              return (
                <div
                  key={`${src.title}-${idx}`}
                  className="p-3 rounded-lg bg-stone-950/80 border border-stone-800 space-y-1"
                >
                  <div className="flex items-start justify-between gap-2">
                    {safeUrl ? (
                      <a
                        href={safeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-xs font-semibold text-amber-300 hover:text-amber-200 inline-flex items-center gap-1 transition-colors"
                      >
                        <span>{src.title}</span>
                        <ExternalLink className="w-3 h-3 shrink-0" />
                      </a>
                    ) : (
                      <span className="text-xs font-semibold text-stone-200">{src.title}</span>
                    )}
                    <span className="text-[10px] font-mono text-stone-400 shrink-0">
                      {src.source}
                    </span>
                  </div>
                  {src.snippet && (
                    <p className="text-[11px] text-stone-400 line-clamp-2 leading-relaxed">
                      {src.snippet}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {(isLoading || isAnalyzingLexeme) && visibleRoots.length === 0 ? (
        <div className="rounded-xl border border-stone-800 bg-stone-900/70 p-8 flex items-center justify-center gap-3 text-xs font-mono text-amber-400">
          <RefreshCw className="w-4 h-4 animate-spin" />
          <span>Recovering diachronic philological strata...</span>
        </div>
      ) : (
        <div
          role="tabpanel"
          aria-labelledby={`${tabIdPrefix}-${activeFilter}`}
          className="grid grid-cols-1 md:grid-cols-2 gap-4"
        >
          {visibleRoots.map((lex, idx) => {
            const badgeCls = STRATUM_BADGE[lex.stratum] || STRATUM_BADGE.Ancient;
            const safeScholarUrl = sanitizeHttpUrl(
              `https://scholar.google.com/scholar?q=${encodeURIComponent(
                lex.scholarQuery || `${lex.term} etymology philology`
              )}`
            );

            return (
              <article
                key={`${lex.term}-${idx}`}
                className="rounded-xl border border-stone-800 bg-stone-900/75 p-5 flex flex-col justify-between space-y-4 shadow-lg"
              >
                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span
                      className={`px-2 py-0.5 rounded border text-[10px] font-mono uppercase tracking-wider ${badgeCls}`}
                    >
                      {lex.stratum} Stratum
                    </span>
                    <span className="text-[11px] font-mono text-rose-400 font-semibold">
                      {lex.driftDelta}
                    </span>
                  </div>

                  <div>
                    <h3 className="font-serif font-bold text-xl text-stone-100 leading-snug">
                      {lex.term}
                    </h3>
                    <p className="text-xs font-mono text-stone-400 mt-0.5">
                      {lex.period} · {lex.rootEtymology}
                    </p>
                  </div>

                  <div className="p-3.5 rounded-lg bg-emerald-950/20 border border-emerald-800/40 space-y-1">
                    <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-emerald-400 font-semibold">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>Actual Contemporaneous Meaning (At That Time)</span>
                    </div>
                    <p className="text-xs sm:text-sm text-stone-200 leading-relaxed">
                      {lex.originalMeaning}
                    </p>
                  </div>

                  <div className="p-3.5 rounded-lg bg-amber-950/20 border border-amber-800/40 space-y-1">
                    <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-amber-400 font-semibold">
                      <AlertTriangle className="w-3.5 h-3.5" />
                      <span>Later Generational Drift &amp; Vagueness</span>
                    </div>
                    <p className="text-xs sm:text-sm text-stone-300 leading-relaxed">
                      {lex.modernDriftMeaning}
                    </p>
                  </div>
                </div>

                <div className="pt-3 border-t border-stone-800 flex items-center justify-between text-[11px] font-mono text-stone-500">
                  <span>Diachronic Philology Record</span>
                  {safeScholarUrl ? (
                    <a
                      href={safeScholarUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-amber-400 hover:text-amber-300 transition-colors"
                    >
                      <span>Lexical Corpus</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  ) : (
                    <span className="text-stone-400">Lexical Corpus</span>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
};
