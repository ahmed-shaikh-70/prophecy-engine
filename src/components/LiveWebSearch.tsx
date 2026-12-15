import React, { useEffect, useRef, useState } from 'react';
import { Search, ExternalLink, Loader2 } from 'lucide-react';

interface LiveResult {
  title: string;
  snippet: string;
  url: string;
  source: string;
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

  useEffect(() => {
    return () => {
      if (locDebounceRef.current) clearTimeout(locDebounceRef.current);
      locAbortRef.current?.abort();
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

  const onLocationChange = (v: string) => {
    setLocation(v);
    if (locDebounceRef.current) clearTimeout(locDebounceRef.current);
    locAbortRef.current?.abort();

    const trimmed = v.trim();
    if (engine === 'google_scholar' || trimmed.length < 2) {
      setLocOptions([]);
      return;
    }

    locDebounceRef.current = setTimeout(async () => {
      const controller = new AbortController();
      locAbortRef.current = controller;
      try {
        const res = await fetch(`/api/v1/locations?q=${encodeURIComponent(trimmed)}`, {
          signal: controller.signal,
        });
        if (res.ok) {
          const data = await res.json();
          if (!controller.signal.aborted) {
            setLocOptions(data.map((l: { name: string }) => l.name));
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
    const q = query.trim();
    if (!q || loading) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(
        `/api/v1/search/web?q=${encodeURIComponent(q)}&engine=${engine}&location=${encodeURIComponent(location)}`
      );
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Search failed (${res.status})`);
      }
      const data = await res.json();
      setResults(data.results);
      setUsedQueries(data.queries || []);
    } catch (e) {
      setResults(null);
      setError(e instanceof Error ? e.message : 'Search failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="space-y-3 p-4 rounded-xl bg-stone-900 border border-stone-800">
      <div className="flex items-center gap-2">
        <Search className="w-4 h-4 text-sky-400" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && runSearch()}
          placeholder="Live web search via SerpApi (press Enter)..."
          className="flex-1 bg-transparent text-stone-100 placeholder-stone-500 focus:outline-none"
        />
        <select
          value={engine}
          onChange={(e) => setEngine(e.target.value as 'google' | 'google_scholar')}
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
          onChange={(e) => onLocationChange(e.target.value)}
          placeholder="Location / region (optional, Google only)"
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
      {error && <div className="text-xs text-rose-400">{error}</div>}

      {usedQueries.length > 0 && !loading && (
        <div className="text-[11px] text-stone-500 font-mono">
          Searched: {usedQueries.join(' | ')}
        </div>
      )}
      {results && results.length === 0 && (
        <div className="text-xs text-stone-400">No results found.</div>
      )}
      {results?.map((r, i) => (
        <a
          key={i}
          href={r.url}
          target="_blank"
          rel="noopener noreferrer"
          className="block p-3 rounded-lg bg-stone-950/80 border border-stone-800 hover:border-sky-500/50 space-y-1"
        >
          <div className="flex items-center justify-between text-[11px] font-mono text-sky-400">
            <span className="truncate">{r.source || r.url}</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </div>
          <h4 className="font-bold text-sm text-stone-100">{r.title}</h4>
          <p className="text-xs text-stone-400">{r.snippet}</p>
          <p className="text-[11px] text-stone-500 truncate">{r.url}</p>
        </a>
      ))}
    </section>
  );
};
