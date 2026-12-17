import React, { useEffect, useId, useRef } from 'react';
import { Award, CheckCircle2, FileText, ShieldAlert, AlertTriangle, X } from 'lucide-react';

export interface HierarchyGuideModalProps {
  isOpen: boolean;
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

export const HierarchyGuideModal: React.FC<HierarchyGuideModalProps> = ({ isOpen, onClose }) => {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const headingId = useId();
  const startedInsideRef = useRef(false);
  const dismissedThisTurnRef = useRef(false);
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

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={isOpen ? headingId : undefined}
      className="prophecy-modal-dialog w-full max-w-2xl"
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
      {isOpen && (
        <div className="bg-stone-900 border border-stone-700/80 rounded-xl w-full p-6 text-stone-200 shadow-2xl overflow-y-auto max-h-[90vh]">
          <div className="flex items-center justify-between border-b border-stone-800 pb-4 mb-5">
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 rounded-lg bg-amber-500/10 border border-amber-500/30 flex items-center justify-center text-amber-400">
                <Award className="w-4 h-4" />
              </div>
              <div>
                <h3 id={headingId} className="font-display font-bold text-lg text-stone-100">
                  Source Authority &amp; Grounding Guide
                </h3>
                <p className="text-xs text-stone-400 font-sans">
                  How Prophecy Engine separates source authority from code-verified grounding
                </p>
              </div>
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

          <div className="space-y-5 text-sm text-stone-300">
            {/* Axis 1: Grounding Status */}
            <div className="space-y-2.5">
              <h4 className="font-serif font-bold text-stone-100 text-base">
                1. Grounding Status (What the code verified)
              </h4>
              <p className="text-xs text-stone-400 leading-relaxed">
                Every citation is independently checked against the live text retrieved during the
                run. Quotation marks are only shown when a passage is verified verbatim against full
                text.
              </p>

              <div className="space-y-2">
                <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-emerald-500 border-stone-800">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-emerald-400 mb-1">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>Verified Direct Quote</span>
                  </div>
                  <p className="text-xs text-stone-400">
                    Full text was retrieved and the quoted passage matched verbatim. Rendered as a
                    quoted excerpt with its source URL.
                  </p>
                </div>

                <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-sky-500 border-stone-800">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-sky-400 mb-1">
                    <FileText className="w-3.5 h-3.5" />
                    <span>Grounded Summary (Abstract/Snippet Only)</span>
                  </div>
                  <p className="text-xs text-stone-400">
                    A real record was retrieved via abstract, snippet, or metadata (no full text).
                    Rendered as unquoted prose with its verified URL; pillars with only abstract
                    sources are marked Preliminary.
                  </p>
                </div>

                <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-stone-600 border-stone-800">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-stone-300 mb-1">
                    <AlertTriangle className="w-3.5 h-3.5 text-stone-400" />
                    <span>Unverified Lead</span>
                  </div>
                  <p className="text-xs text-stone-400">
                    Not verified against retrieved corpus text. Quarantined in a collapsed "Leads to
                    check manually (not retrieved)" drawer with no quotation marks, no stance badge,
                    and no confidence score contribution.
                  </p>
                </div>
              </div>
            </div>

            {/* Axis 2: Source Authority */}
            <div className="space-y-2.5">
              <h4 className="font-serif font-bold text-stone-100 text-base">
                2. Source Authority (Kind of source)
              </h4>
              <p className="text-xs text-stone-400 leading-relaxed">
                Independent of grounding status, sources are categorized by evidentiary authority so
                primary evidence and peer-reviewed research are never conflated with later folklore.
              </p>

              <div className="space-y-2">
                <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-emerald-500 border-stone-800">
                  <span className="font-bold text-xs text-emerald-400 block mb-1">
                    Primary / Peer-reviewed
                  </span>
                  <p className="text-xs text-stone-400">
                    Peer-reviewed scientific papers, archaeological datasets, primary archival
                    documents, critical editions, and canonical primary texts.
                  </p>
                </div>

                <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-sky-500 border-stone-800">
                  <span className="font-bold text-xs text-sky-400 block mb-1">
                    Classical / Secondary
                  </span>
                  <p className="text-xs text-stone-400">
                    Classical commentaries, established scholarly reference works, encyclopedic
                    syntheses, and academic monographs.
                  </p>
                </div>

                <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-amber-500 border-stone-800">
                  <span className="font-bold text-xs text-amber-400 block mb-1">
                    Historiography
                  </span>
                  <p className="text-xs text-stone-400">
                    Later historical chronicles, secondary compilations, reception histories, and
                    comparative textual surveys used to trace cultural transmission.
                  </p>
                </div>

                <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-rose-500 border-stone-800">
                  <span className="font-bold text-xs text-rose-400 block mb-1">
                    Tradition / Folklore
                  </span>
                  <p className="text-xs text-stone-400">
                    Oral traditions, esoteric grimoires, popular folklore, and modern non-scholarly
                    claims. Documented for cultural context, never treated as empirical proof.
                  </p>
                </div>
              </div>
            </div>

            {/* Non-falsifiability note */}
            <div className="p-3.5 rounded-lg bg-stone-950/70 border border-stone-800 space-y-1.5">
              <div className="flex items-center gap-2 text-amber-400 font-semibold text-xs tracking-wider uppercase">
                <ShieldAlert className="w-4 h-4 text-amber-400" />
                Non-Falsifiable &amp; Insufficient Evidence Policy
              </div>
              <p className="text-stone-300 leading-relaxed text-xs">
                When a claim is non-falsifiable or when retrieval returns no relevant evidence for a
                lens, Prophecy Engine marks the lens as{' '}
                <span className="text-amber-300 font-mono">Insufficient Evidence</span> or{' '}
                <span className="text-stone-200 font-mono">Not Applicable</span> with no fabricated
                percentage score.
              </p>
            </div>
          </div>

          <div className="mt-6 flex justify-end">
            <button
              type="button"
              onClick={requestClose}
              className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-stone-200 bg-stone-800 hover:bg-stone-700 rounded-lg transition-colors border border-stone-700 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
            >
              Close Guide
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
};
