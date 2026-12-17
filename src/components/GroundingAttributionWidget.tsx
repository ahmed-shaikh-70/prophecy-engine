import React from 'react';
import { ExternalLink, Globe, ShieldAlert } from 'lucide-react';
import type { GroundingMetadata } from '../types/prophecy';
import { shouldRenderGoogleGrounding } from '../utils/groundingDisplay';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';
import { SafeMarkdown } from './SafeMarkdown';

export interface GroundingAttributionWidgetProps {
  groundingMetadata?: GroundingMetadata | null;
}

/**
 * Displays optional Google Search grounding attribution and unmodified search suggestions.
 *
 * Security & ToS invariants:
 * - Renders ONLY when `groundingMetadata.mode === 'google_search'`.
 * - Search suggestions HTML is rendered strictly inside a sandboxed iframe
 *   (`sandbox="allow-popups allow-popups-to-escape-sandbox"`, NO `allow-scripts`,
 *   NO `allow-same-origin`) via `srcDoc` — never `dangerouslySetInnerHTML`.
 * - Grounded links are display-only and sanitized through `sanitizeHttpUrl`.
 */
export const GroundingAttributionWidget: React.FC<GroundingAttributionWidgetProps> = ({
  groundingMetadata,
}) => {
  if (!shouldRenderGoogleGrounding(groundingMetadata) || !groundingMetadata) {
    return null;
  }

  const rawSuggestionsHtml = groundingMetadata.searchSuggestionsHtml?.trim() || '';
  const safeSources = (groundingMetadata.groundedSources ?? [])
    .map((src) => ({
      title: src.title,
      href: sanitizeHttpUrl(src.url),
    }))
    .filter((s): s is { title: string; href: string } => Boolean(s.href));

  const hasGroundedSummary = Boolean(groundingMetadata.groundedSummary?.trim());
  const hasSuggestions = Boolean(rawSuggestionsHtml);

  if (!hasSuggestions && !hasGroundedSummary && safeSources.length === 0) {
    return null;
  }

  // Wrap minimally with <base target="_blank"> so links open as popups in the sandbox
  // while keeping Google's search suggestion HTML unmodified inside <body>.
  const suggestionsSrcDoc = hasSuggestions
    ? `<!doctype html><html><head><meta charset="utf-8" /><base target="_blank" /></head><body style="margin:0;padding:4px;background:transparent;">${rawSuggestionsHtml}</body></html>`
    : undefined;

  return (
    <section
      aria-label="Google Search Grounding Attribution"
      className="rounded-xl border border-sky-800/60 bg-stone-900/75 p-5 space-y-4 shadow-lg"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-800 pb-3">
        <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-sky-300 font-semibold">
          <Globe className="w-4 h-4 text-sky-400" />
          <span>Google Search Grounding</span>
        </div>
        <span className="inline-flex items-center gap-1.5 text-[10px] font-mono text-stone-400 bg-stone-950/80 px-2 py-0.5 rounded border border-stone-800">
          <ShieldAlert className="w-3 h-3 text-sky-400" />
          <span>Ephemeral web grounding · display-only</span>
        </span>
      </div>

      {hasGroundedSummary && groundingMetadata.groundedSummary && (
        <div className="text-sm text-stone-200 leading-relaxed">
          <SafeMarkdown content={groundingMetadata.groundedSummary} />
        </div>
      )}

      {safeSources.length > 0 && (
        <div className="space-y-2">
          <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block">
            Grounded Web Links ({safeSources.length})
          </span>
          <ul className="flex flex-wrap gap-2">
            {safeSources.map((src, idx) => (
              <li key={`${src.href}-${idx}`}>
                <a
                  href={src.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-stone-950/80 hover:bg-sky-950/40 border border-stone-800 hover:border-sky-700/60 text-xs text-sky-300 hover:text-sky-200 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
                >
                  <span className="truncate max-w-[260px]">{src.title || src.href}</span>
                  <ExternalLink className="w-3 h-3 shrink-0" />
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}

      {suggestionsSrcDoc && (
        <div className="space-y-1.5">
          <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 block">
            Google Search Suggestions
          </span>
          <div className="rounded-lg border border-stone-800 bg-stone-950/60 overflow-hidden">
            <iframe
              title="Google Search Suggestions"
              sandbox="allow-popups allow-popups-to-escape-sandbox"
              srcDoc={suggestionsSrcDoc}
              referrerPolicy="no-referrer"
              className="w-full min-h-[72px] border-0 block bg-transparent"
            />
          </div>
        </div>
      )}
    </section>
  );
};
