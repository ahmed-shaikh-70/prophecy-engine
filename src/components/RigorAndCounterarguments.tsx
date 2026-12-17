import React from 'react';
import { AlertOctagon, HelpCircle } from 'lucide-react';

export interface RigorAndCounterargumentsProps {
  criticalCounterarguments?: string[];
  openScholarlyQuestions?: string[];
}

export const RigorAndCounterarguments: React.FC<RigorAndCounterargumentsProps> = ({
  criticalCounterarguments,
  openScholarlyQuestions,
}) => {
  const counterargs = (criticalCounterarguments ?? []).filter((c) => Boolean(c && c.trim()));
  const openQuestions = (openScholarlyQuestions ?? []).filter((q) => Boolean(q && q.trim()));

  if (counterargs.length === 0 && openQuestions.length === 0) return null;

  const bothPresent = counterargs.length > 0 && openQuestions.length > 0;

  return (
    <section
      aria-label="Counterarguments and Open Questions"
      className={`grid grid-cols-1 ${bothPresent ? 'md:grid-cols-2' : ''} gap-6`}
    >
      {/* Critical Counterarguments */}
      {counterargs.length > 0 && (
        <div className="rounded-xl border border-stone-800 bg-stone-900/60 p-6 space-y-4">
          <div className="flex items-center gap-2 border-b border-stone-800 pb-3">
            <AlertOctagon className="w-5 h-5 text-rose-400 shrink-0" />
            <div>
              <h4 className="font-display font-bold text-lg text-stone-100">
                Critical Counterarguments &amp; Caveats
              </h4>
              <p className="text-xs text-stone-400">
                Objections, methodological limits, and competing interpretations
              </p>
            </div>
          </div>

          <ul className="space-y-3 text-xs text-stone-300">
            {counterargs.map((item, idx) => (
              <li
                key={idx}
                className="p-3.5 rounded-lg bg-stone-950/70 border border-stone-800/80 space-y-1"
              >
                <span className="font-mono font-semibold text-rose-400/90 uppercase text-[10px] block">
                  Caveat {String(idx + 1).padStart(2, '0')}
                </span>
                <p className="text-stone-300 leading-relaxed font-sans">{item}</p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Open Scholarly Questions */}
      {openQuestions.length > 0 && (
        <div className="rounded-xl border border-stone-800 bg-stone-900/60 p-6 space-y-4">
          <div className="flex items-center gap-2 border-b border-stone-800 pb-3">
            <HelpCircle className="w-5 h-5 text-sky-400 shrink-0" />
            <div>
              <h4 className="font-display font-bold text-lg text-stone-100">
                Open Scholarly Questions
              </h4>
              <p className="text-xs text-stone-400">
                Unresolved debates and gaps where additional evidence is needed
              </p>
            </div>
          </div>

          <ul className="space-y-3 text-xs text-stone-300">
            {openQuestions.map((question, idx) => (
              <li
                key={idx}
                className="p-3.5 rounded-lg bg-stone-950/70 border border-stone-800/80 space-y-1"
              >
                <span className="font-mono font-semibold text-sky-400/90 uppercase text-[10px] block">
                  Open Question {String(idx + 1).padStart(2, '0')}
                </span>
                <p className="text-stone-300 leading-relaxed font-sans">{question}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
};
