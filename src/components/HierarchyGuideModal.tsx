import React, { useEffect, useId, useRef } from 'react';
import { X, ShieldAlert, Award, BookOpen } from 'lucide-react';

interface HierarchyGuideModalProps {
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
                  Epistemological Framework &amp; Source Hierarchy
                </h3>
                <p className="text-xs text-stone-400 font-sans">
                  The 4-tier evidentiary rules governing Prophecy Engine evaluations
                </p>
              </div>
            </div>
            <button
              ref={closeButtonRef}
              type="button"
              autoFocus
              onClick={requestClose}
              className="text-stone-400 hover:text-stone-200 p-1.5 rounded-lg hover:bg-stone-800 transition-colors cursor-pointer"
              aria-label="Close modal"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          <div className="space-y-4 text-sm text-stone-300">
            <div className="p-3.5 rounded-lg bg-stone-950/70 border border-stone-800 space-y-1.5">
              <div className="flex items-center gap-2 text-amber-400 font-semibold text-xs tracking-wider uppercase">
                <ShieldAlert className="w-4 h-4 text-amber-400" />
                Core Limitation: The Non-Falsifiability Rule
              </div>
              <p className="text-stone-300 leading-relaxed text-xs">
                Prophecy Engine never outputs dogmatic "True/False" verdicts on metaphysical or non-falsifiable claims (e.g., the ontological existence of the soul, divine decrees, or heaven/hell). Such claims are strictly designated as{' '}
                <span className="text-amber-300 font-medium font-mono">Unverifiable Metaphysical Claim</span>. The engine focuses exclusively on tracing the historical, philological, and cultural transmission of the concept across human civilization.
              </p>
            </div>

            <h4 className="font-serif font-bold text-stone-100 text-base pt-1">
              The Strict 4-Tier Source Hierarchy
            </h4>
            <p className="text-xs text-stone-400 leading-relaxed">
              Evidence is evaluated under an asymmetric weighting protocol where higher tiers unconditionally supersede claims made in lower tiers.
            </p>

            <div className="space-y-2.5">
              <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-emerald-500 border-stone-800">
                <div className="flex items-center justify-between text-xs mb-1">
                  <span className="font-bold text-emerald-400">Tier 1: Primary Evidence &amp; Academic Consensus</span>
                  <span className="font-mono text-emerald-400/80 font-medium">Weight: 100% Primary</span>
                </div>
                <p className="text-xs text-stone-400">
                  Physical archaeological artifacts, deciphered cuneiform clay tablets (British Museum, Louvre), canonical codices (Aleppo Codex, early Qur'an mushafs), radiocarbon dating, and peer-reviewed journals (JSTOR, Nature, Science, Oxford University Press).
                </p>
              </div>

              <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-sky-500 border-stone-800">
                <div className="flex items-center justify-between text-xs mb-1">
                  <span className="font-bold text-sky-400">Tier 2: Classical Academic Commentaries &amp; Historiography</span>
                  <span className="font-mono text-sky-400/80 font-medium">Weight: Contextual Exegesis</span>
                </div>
                <p className="text-xs text-stone-400">
                  Classical historians and polymaths (Ibn Khaldun, Herodotus, Al-Biruni, Flavius Josephus), classical philological dictionaries (Lisan al-Arab, Gesenius Hebrew Lexicon), and peer-reviewed academic university presses.
                </p>
              </div>

              <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-amber-500 border-stone-800">
                <div className="flex items-center justify-between text-xs mb-1">
                  <span className="font-bold text-amber-400">Tier 3: Secondary Compilations &amp; Grimoire Traditions</span>
                  <span className="font-mono text-amber-400/80 font-medium">Weight: Cultural Tracing Only</span>
                </div>
                <p className="text-xs text-stone-400">
                  Medieval occult grimoires (Picatrix, Shams al-Ma'arif, Key of Solomon), apocryphal pseudepigrapha, and Renaissance Hermetica. Useful strictly for documenting the historical evolution of occult ideas, never for proving empirical factual claims.
                </p>
              </div>

              <div className="p-3 rounded-lg bg-stone-950/80 border-l-4 border-rose-500 border-stone-800">
                <div className="flex items-center justify-between text-xs mb-1">
                  <span className="font-bold text-rose-400">Tier 4: Modern Unverified Folklore &amp; Internet Claims</span>
                  <span className="font-mono text-rose-400/80 font-medium">Weight: Disregarded / Debunked</span>
                </div>
                <p className="text-xs text-stone-400">
                  Uncited internet blogs, modern conspiracy literature, commercialized new-age books, and out-of-context quotes. Strictly barred from overriding or mitigating verified primary and academic evidence.
                </p>
              </div>
            </div>

            <div className="p-3.5 rounded-lg bg-stone-950/70 border border-stone-800 space-y-1">
              <div className="flex items-center gap-2 text-stone-300 font-semibold text-xs">
                <BookOpen className="w-4 h-4 text-amber-400" />
                Context Preservation &amp; Anti-Hallucination Mandate
              </div>
              <p className="text-stone-400 text-xs leading-relaxed">
                Every primary source citation in Prophecy Engine requires an inspection of surrounding verses or text, historical setting of the author/scribe, and explicit catalog identification (e.g., British Museum tablet number, museum accession, or academic DOI).
              </p>
            </div>
          </div>

          <div className="mt-6 flex justify-end">
            <button
              type="button"
              onClick={requestClose}
              className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-stone-200 bg-stone-800 hover:bg-stone-700 rounded-lg transition-colors border border-stone-700 cursor-pointer"
            >
              Acknowledge &amp; Close
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
};
