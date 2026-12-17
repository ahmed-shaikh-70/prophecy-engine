import React, { useEffect, useId, useRef } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Compass,
  ExternalLink,
  FileText,
  ShieldCheck,
  X,
} from 'lucide-react';
import type { SourceCitation } from '../types/prophecy';
import {
  GROUNDING_LEAD,
  GROUNDING_VERIFIED,
  authorityBadgeClass,
  authorityLabel,
  granularityLabel,
  groundingBadge,
  resolveGroundingTier,
} from '../utils/groundingDisplay';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

export interface SourceContextModalProps {
  source: SourceCitation | null;
  onClose: () => void;
}

function isOutsideDialogRect(
  clientX: number,
  clientY: number,
  dialog: HTMLDialogElement
): boolean {
  const rect = dialog.getBoundingClientRect();
  if (rect.width === 0 && rect.height === 0) return true;
  return (
    clientX < rect.left ||
    clientX > rect.right ||
    clientY < rect.top ||
    clientY > rect.bottom
  );
}

function getStanceBadge(stance: string): string {
  switch (stance) {
    case 'Supports':
      return 'bg-emerald-500/10 text-emerald-300 border-emerald-600/30';
    case 'Refutes':
      return 'bg-rose-500/10 text-rose-300 border-rose-600/30';
    case 'Debunked':
      return 'bg-red-500/10 text-red-300 border-red-600/30';
    default:
      return 'bg-stone-500/10 text-stone-300 border-stone-600/30';
  }
}

export const SourceContextModal: React.FC<SourceContextModalProps> = ({ source, onClose }) => {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const headingId = useId();
  const startedInsideRef = useRef(false);
  const dismissedThisTurnRef = useRef(false);
  const isOpen = Boolean(source);
  const isOpenRef = useRef(isOpen);
  isOpenRef.current = isOpen;

  const requestClose = () => {
    if (dismissedThisTurnRef.current) return;
    dismissedThisTurnRef.current = true;
    queueMicrotask(() => {
      dismissedThisTurnRef.current = false;
    });
    onClose();
  };

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (isOpen && !dialog.open) {
      dialog.showModal();
      closeButtonRef.current?.focus();
    } else if (!isOpen && dialog.open) {
      dialog.close();
    }
  }, [isOpen]);

  const handlePointerStart = (
    e: React.PointerEvent<HTMLDialogElement> | React.MouseEvent<HTMLDialogElement>
  ) => {
    const dialog = dialogRef.current;
    if (!dialog || e.target !== dialog) {
      startedInsideRef.current = true;
      return;
    }
    startedInsideRef.current = !isOutsideDialogRect(e.clientX, e.clientY, dialog);
  };

  const handleDialogClick = (e: React.MouseEvent<HTMLDialogElement>) => {
    if (startedInsideRef.current) {
      startedInsideRef.current = false;
      return;
    }
    const dialog = dialogRef.current;
    if (!dialog || e.target !== dialog) return;

    const supportsClosedBy = 'closedBy' in HTMLDialogElement.prototype;
    const isSynthetic = e.detail === 0;
    if (!supportsClosedBy || isSynthetic || isOutsideDialogRect(e.clientX, e.clientY, dialog)) {
      requestClose();
    }
  };

  const tier = source ? resolveGroundingTier(source) : null;
  const isVerifiedQuote = tier === GROUNDING_VERIFIED;
  const isUnverifiedLead = tier === GROUNDING_LEAD;
  const badge = tier ? groundingBadge(tier) : null;
  const granLabel = source ? granularityLabel(source.contentGranularity) : null;

  // Quarantined Unverified Leads never display external links, stance badges, or scores.
  const safeOnlineSourceUrl =
    source && !isUnverifiedLead ? sanitizeHttpUrl(source.onlineSourceUrl) : undefined;
  const safeArchiveRefUrl =
    source && !isUnverifiedLead ? sanitizeHttpUrl(source.urlOrArchiveRef) : undefined;

  const preceding = source?.precedingTwoParagraphs?.filter((p) => p && p.trim()) ?? [];
  const following = source?.followingTwoParagraphs?.filter((p) => p && p.trim()) ?? [];
  const hasAdjacentParagraphs = isVerifiedQuote && (preceding.length > 0 || following.length > 0);

  const hasRetrievalScores =
    Boolean(source) &&
    !isUnverifiedLead &&
    (source?.bm25Score != null ||
      source?.denseVectorScore != null ||
      source?.crossEncoderScore != null);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={source ? headingId : undefined}
      className="prophecy-modal-dialog w-full max-w-3xl"
      {...({ closedby: 'any' } as Record<string, string>)}
      onCancel={(e) => {
        e.preventDefault();
        requestClose();
      }}
      onClose={() => {
        if (isOpenRef.current) {
          requestClose();
        }
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !e.defaultPrevented) {
          e.preventDefault();
          e.stopPropagation();
          requestClose();
        }
      }}
      onPointerDown={handlePointerStart}
      onMouseDown={handlePointerStart}
      onClick={handleDialogClick}
    >
      {source && badge && (
        <div className="bg-stone-900 border border-stone-700/90 rounded-xl w-full p-6 text-stone-200 shadow-2xl overflow-y-auto max-h-[92vh] space-y-5">
          {/* Header */}
          <div className="flex items-start justify-between border-b border-stone-800 pb-4">
            <div className="space-y-1.5 pr-4">
              <div className="flex items-center gap-2 flex-wrap">
                <span
                  title="Source authority"
                  className={`text-[11px] font-mono px-2 py-0.5 rounded border ${authorityBadgeClass(
                    source.tier
                  )}`}
                >
                  {authorityLabel(source.tier)}
                </span>
                <span
                  title="Grounding status"
                  className={`inline-flex items-center gap-1 text-[11px] font-mono px-2 py-0.5 rounded border ${badge.cls}`}
                >
                  {isVerifiedQuote ? (
                    <CheckCircle2 className="w-3 h-3" />
                  ) : isUnverifiedLead ? (
                    <AlertTriangle className="w-3 h-3" />
                  ) : (
                    <FileText className="w-3 h-3" />
                  )}
                  <span>{badge.label}</span>
                </span>
                {granLabel && !isUnverifiedLead && (
                  <span className="text-[11px] font-mono px-2 py-0.5 rounded border border-stone-700 bg-stone-950 text-stone-300">
                    {granLabel}
                  </span>
                )}
                {!isUnverifiedLead && source.stance && (
                  <span
                    className={`text-[11px] font-mono px-2 py-0.5 rounded border ${getStanceBadge(
                      source.stance
                    )}`}
                  >
                    Stance: {source.stance}
                  </span>
                )}
                {source.yearOrEra && (
                  <span className="text-xs font-mono text-stone-400">
                    Era / Year: {source.yearOrEra}
                  </span>
                )}
              </div>
              <h3
                id={headingId}
                className="font-serif font-bold text-xl text-stone-100 pt-1 leading-snug"
              >
                {source.title}
              </h3>
              <p className="text-xs text-stone-400 font-sans">
                Author / Source:{' '}
                <span className="text-stone-300 font-medium">{source.authorOrSource}</span>
                {source.work ? (
                  <>
                    {' '}
                    · Work: <span className="italic text-stone-300">{source.work}</span>
                  </>
                ) : null}
              </p>
            </div>
            <button
              ref={closeButtonRef}
              type="button"
              autoFocus
              onClick={requestClose}
              className="text-stone-400 hover:text-stone-200 p-1.5 rounded-lg hover:bg-stone-800 transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
              aria-label="Close modal"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          {/* Quarantined Notice for Unverified Leads */}
          {isUnverifiedLead && (
            <div className="p-3.5 rounded-lg bg-stone-950/90 border border-stone-700 text-xs text-stone-300 flex items-start gap-2.5">
              <AlertTriangle className="w-4 h-4 text-stone-400 shrink-0 mt-0.5" />
              <span>
                This item is a quarantined lead to check manually. It was not retrieved or verified
                against live corpus text, so quotation marks, stance tags, links, and retrieval
                scores are omitted.
              </span>
            </div>
          )}

          {/* Retrieval Scoring Bar (only when scores exist and not an Unverified Lead) */}
          {hasRetrievalScores && (
            <div className="p-3 rounded-lg bg-stone-950/90 border border-stone-800 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono">
              <div className="flex items-center gap-2 text-emerald-400">
                <ShieldCheck className="w-4 h-4" />
                <span>Retrieval Ranking Telemetry</span>
              </div>
              <div className="flex items-center gap-3 text-stone-400 flex-wrap">
                {source.bm25Score != null && (
                  <span>
                    Lexical (BM25):{' '}
                    <strong className="text-amber-300">{source.bm25Score.toFixed(2)}</strong>
                  </span>
                )}
                {source.denseVectorScore != null && (
                  <span>
                    Similarity:{' '}
                    <strong className="text-sky-300">{source.denseVectorScore.toFixed(2)}</strong>
                  </span>
                )}
                {source.crossEncoderScore != null && (
                  <span>
                    Relevance:{' '}
                    <strong className="text-emerald-300">
                      {source.crossEncoderScore.toFixed(2)}
                    </strong>
                  </span>
                )}
              </div>
            </div>
          )}

          {/* Evidence Passage / Summary Section */}
          <div className="space-y-3 p-4 rounded-xl bg-stone-950/70 border border-stone-800">
            {isVerifiedQuote ? (
              <>
                <div className="flex items-center justify-between border-b border-stone-800 pb-2">
                  <span className="text-xs font-mono uppercase tracking-wider text-emerald-400 font-semibold flex items-center gap-1.5">
                    <Compass className="w-3.5 h-3.5" />
                    Verified Direct Quote
                  </span>
                  <span className="text-[10px] font-mono text-stone-400">
                    {hasAdjacentParagraphs ? 'Full-text passage with context' : 'Full-text excerpt'}
                  </span>
                </div>

                {preceding.length > 0 && (
                  <div className="space-y-2 pl-3 border-l-2 border-stone-700 text-xs text-stone-300 font-sans leading-relaxed">
                    <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
                      Preceding context
                    </span>
                    {preceding.map((para, i) => (
                      <p key={i}>{para}</p>
                    ))}
                  </div>
                )}

                <blockquote className="p-4 rounded-lg bg-emerald-950/20 border-l-4 border-emerald-500 text-stone-100 font-scholarly text-base sm:text-lg italic leading-relaxed shadow-inner">
                  "{source.primaryExcerpt}"
                </blockquote>

                {following.length > 0 && (
                  <div className="space-y-2 pl-3 border-l-2 border-stone-700 text-xs text-stone-300 font-sans leading-relaxed">
                    <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
                      Following context
                    </span>
                    {following.map((para, i) => (
                      <p key={i}>{para}</p>
                    ))}
                  </div>
                )}
              </>
            ) : isUnverifiedLead ? (
              <>
                <span className="text-[11px] font-mono uppercase tracking-wider text-stone-400 block font-semibold">
                  Lead Note (Unverified)
                </span>
                {source.primaryExcerpt && (
                  <p className="text-sm text-stone-300 font-sans leading-relaxed">
                    {source.primaryExcerpt}
                  </p>
                )}
              </>
            ) : (
              <>
                <div className="flex items-center justify-between border-b border-stone-800 pb-2">
                  <span className="text-xs font-mono uppercase tracking-wider text-sky-400 font-semibold flex items-center gap-1.5">
                    <FileText className="w-3.5 h-3.5" />
                    Summary from retrieved abstract/snippet
                  </span>
                  {granLabel && (
                    <span className="text-[10px] font-mono text-stone-400">{granLabel}</span>
                  )}
                </div>
                <p className="text-sm sm:text-base text-stone-200 font-sans leading-relaxed">
                  {source.primaryExcerpt}
                </p>
              </>
            )}

            {/* Surrounding Context & Extended Notes (only when non-empty) */}
            {(source.surroundingContext || source.extendedContextWindow) && (
              <div className="pt-3 border-t border-stone-800/80 space-y-2 text-xs text-stone-300">
                <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
                  Context Notes
                </span>
                {source.surroundingContext && (
                  <p className="text-stone-300 leading-relaxed">{source.surroundingContext}</p>
                )}
                {source.extendedContextWindow &&
                  source.extendedContextWindow !== source.surroundingContext && (
                    <p className="text-stone-400 leading-relaxed">{source.extendedContextWindow}</p>
                  )}
              </div>
            )}
          </div>

          {/* Metadata Cards */}
          {(source.manuscriptOrCatalogId ||
            source.sourcePlatform ||
            source.translationNotes ||
            source.methodologyOrProvenance) && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 text-xs">
              {source.manuscriptOrCatalogId && (
                <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800 space-y-1">
                  <span className="text-stone-400 font-mono uppercase tracking-wider text-[10px] block">
                    Catalog ID / Identifier
                  </span>
                  <p className="text-amber-200 font-mono font-medium">
                    {source.manuscriptOrCatalogId}
                  </p>
                </div>
              )}

              {source.sourcePlatform && (
                <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800 space-y-1">
                  <span className="text-stone-400 font-mono uppercase tracking-wider text-[10px] block">
                    Retrieval Corpus / Platform
                  </span>
                  <p className="text-sky-300 font-medium">{source.sourcePlatform}</p>
                </div>
              )}

              {source.translationNotes && (
                <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800 space-y-1">
                  <span className="text-stone-400 font-mono uppercase tracking-wider text-[10px] block">
                    Translation &amp; Textual Notes
                  </span>
                  <p className="text-stone-300">{source.translationNotes}</p>
                </div>
              )}

              {source.methodologyOrProvenance && (
                <div className="p-3 rounded-lg bg-stone-950/50 border border-stone-800 space-y-1">
                  <span className="text-stone-400 font-mono uppercase tracking-wider text-[10px] block">
                    Methodology / Provenance
                  </span>
                  <p className="text-stone-300">{source.methodologyOrProvenance}</p>
                </div>
              )}
            </div>
          )}

          {/* Footer with Sanitized Source Link & Close Action */}
          <div className="flex items-center justify-between pt-3 border-t border-stone-800 text-xs flex-wrap gap-2">
            <div className="flex items-center gap-3">
              {safeOnlineSourceUrl && (
                <a
                  href={safeOnlineSourceUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 rounded border border-amber-600/40 font-mono transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
                >
                  <span>
                    Open Source{source.sourcePlatform ? ` on ${source.sourcePlatform}` : ''}
                  </span>
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}

              {safeArchiveRefUrl && !safeOnlineSourceUrl && (
                <a
                  href={safeArchiveRefUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 text-amber-400 hover:text-amber-300 font-mono transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded"
                >
                  <span>Open Reference</span>
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}
            </div>

            <button
              type="button"
              onClick={requestClose}
              className="px-4 py-2 bg-stone-800 hover:bg-stone-700 text-stone-200 rounded-lg transition-colors font-semibold ml-auto cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
            >
              Close Inspector
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
};
