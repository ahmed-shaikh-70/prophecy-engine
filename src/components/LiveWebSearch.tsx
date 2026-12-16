import React, { useEffect, useRef, useState } from 'react';
import { Search, ExternalLink, Loader2 } from 'lucide-react';
import { apiFetch, extractApiError } from '../utils/apiClient';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';
import { clampText, MAX_LEXEME_LEN, MAX_QUERY_LEN } from '../utils/validationLimits';

interface LiveResult {
  title: string;
  snippet: string;
  url: string;
  source: string;
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof Error && err.name === 'AbortError') ||
    (typeof err === 'object' &&
      err !== null &&
      'name' in err &&
      (err as { name?: unknown }).name === 'AbortError')
  );
}

export const LiveWebSearch: React.FC = () => {
  const [query, setQuery] = useState('');
  const [engine, setEngine] = useState<'google' | 'google_scholar'>('google');
  const [results, setResults] = useState<LiveResult[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [location, setLocation] = useState('');
  const [locOptions, setLocOptions] = useState<string[]>([]);
  const [usedQueries, setUsedQueries] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  const locDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const locAbortRef = useRef<AbortController | null>(null);
  const searchAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      if (locDebounceRef.current) clearTimeout(locDebounceRef.current);
      locAbortRef.current?.abort();
      searchAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (engine === 'google_scholar') {
      if (locDebounceRef.current) clearTimeout(locDebounceRef.current);
      locAbortRef.current?.abort();
      locAbortRef.current = null;
      setLocOptions([]);
    }
  }, [engine]);

  const onLocationChange = (rawVal: string) => {
    const v = clampText(rawVal, MAX_LEXEME_LEN);
    setLocation(v);
    if (locDebounceRef.current) clearTimeout(locDebounceRef.current);
    locAbortRef.current?.abort();

    const trimmed = clampText(v.trim(), MAX_LEXEME_LEN);
    if (engine === 'google_scholar' || trimmed.length < 2) {
      setLocOptions([]);
      return;
    }

    locDebounceRef.current = setTimeout(async () => {
      const controller = new AbortController();
      locAbortRef.current = controller;
      try {
        const res = await apiFetch(`/api/v1/locations?q=${encodeURIComponent(trimmed)}`, {
          signal: controller.signal,
        });
        if (res.ok) {
          const data = (await res.json()) as { name: string }[];
          if (!controller.signal.aborted) {
            setLocOptions(data.map((l) => l.name));
          }
        }
      } catch {
        /* ignore aborted / lookup errors */
      } finally {
        if (locAbortRef.current === controller) {
          locAbortRef.current = null;
        }
      }
    }, 300);
  };

  const runSearch = async () => {
    const q = clampText(query.trim(), MAX_QUERY_LEN);
    if (!q) return;

    const loc = clampText(location.trim(), MAX_LEXEME_LEN);
    searchAbortRef.current?.abort();
    const controller = new AbortController();
    searchAbortRef.current = controller;

    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch(
        `/api/v1/search/web?q=${encodeURIComponent(q)}&engine=${engine}&location=${encodeURIComponent(loc)}`,
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;

      if (!res.ok) {
        const message = await extractApiError(res, `Search failed (${res.status})`);
        throw new Error(message);
      }
      const data = (await res.json()) as { results: LiveResult[]; queries?: string[] };
      if (controller.signal.aborted) return;

      setResults(data.results);
      setUsedQueries(data.queries || []);
    } catch (e: unknown) {
      if (controller.signal.aborted || isAbortError(e)) {
        return;
      }
      setResults(null);
      setError(e instanceof Error ? e.message : 'Search failed');
    } finally {
      if (searchAbortRef.current === controller) {
        searchAbortRef.current = null;
      }
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    }
  };

  return (
    <section className="space-y-3 p-4 rounded-xl bg-stone-900 border border-stone-800">
      <div className="flex items-center gap-2">
        <Search className="w-4 h-4 text-sky-400" />
        <input
          value={query}
          maxLength={MAX_QUERY_LEN}
          onChange={(e) => setQuery(clampText(e.target.value, MAX_QUERY_LEN))}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              void runSearch();
            }
          }}
          placeholder="Live web search via SerpApi (press Enter)..."
          aria-label="Live web search query"
          className="flex-1 bg-transparent text-stone-100 placeholder-stone-500 focus:outline-none"
        />
        <select
          value={engine}
          onChange={(e) => setEngine(e.target.value as 'google' | 'google_scholar')}
          aria-label="Search engine"
          className="bg-stone-950 text-stone-300 text-xs border border-stone-700 rounded px-2 py-1"
        >
          <option value="google">Google</option>
          <option value="google_scholar">Google Scholar</option>
        </select>
      </div>

      <div>
        <input
          list="live-locations"
          value={location}
          maxLength={MAX_LEXEME_LEN}
          onChange={(e) => onLocationChange(e.target.value)}
          placeholder="Location / region (optional, Google only)"
          aria-label="Search location or region"
          className="w-full bg-stone-950 text-stone-300 text-xs border border-stone-700 rounded px-2 py-1 focus:outline-none"
        />
        <datalist id="live-locations">
          {locOptions.map((o) => (
            <option key={o} value={o} />
          ))}
        </datalist>
      </div>

      {loading && (
        <div className="flex items-center gap-2 text-xs text-stone-400">
          <Loader2 className="w-4 h-4 animate-spin" /> Searching the web...
        </div>
      )}
      {error && (
        <div role="alert" className="text-xs text-rose-400">
          {error}
        </div>
      )}

      {usedQueries.length > 0 && !loading && (
        <div className="text-[11px] text-stone-500 font-mono">
          Searched: {usedQueries.join(' | ')}
        </div>
      )}
      {results && results.length === 0 && (
        <div className="text-xs text-stone-400">No results found.</div>
      )}
      {results?.map((r, i) => {
        const safeUrl = sanitizeHttpUrl(r.url);
        const cardInner = (
          <>
            <div className="flex items-center justify-between text-[11px] font-mono text-sky-400">
              <span className="truncate">{r.source || (safeUrl ?? 'External source')}</span>
              {safeUrl ? (
                <ExternalLink className="w-3.5 h-3.5 shrink-0" />
              ) : (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-stone-900 border border-stone-800 text-stone-500">
                  Unsafe link stripped
                </span>
              )}
            </div>
            <h4 className="font-bold text-sm text-stone-100">{r.title}</h4>
            <p className="text-xs text-stone-400">{r.snippet}</p>
            {safeUrl && <p className="text-[11px] text-stone-500 truncate">{safeUrl}</p>}
          </>
        );

        return safeUrl ? (
          <a
            key={i}
            href={safeUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="block p-3 rounded-lg bg-stone-950/80 border border-stone-800 hover:border-sky-500/50 space-y-1"
          >
            {cardInner}
          </a>
        ) : (
          <div
            key={i}
            className="block p-3 rounded-lg bg-stone-950/80 border border-stone-800 space-y-1"
          >
            {cardInner}
          </div>
        );
      })}
    </section>
  );
};
