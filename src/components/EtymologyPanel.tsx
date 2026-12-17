import React from 'react';
import { BookA, Languages } from 'lucide-react';
import type { EtymologyItem } from '../types/prophecy';

export interface EtymologyPanelProps {
  etymology?: EtymologyItem[];
}

export const EtymologyPanel: React.FC<EtymologyPanelProps> = ({ etymology }) => {
  if (!etymology || etymology.length === 0) return null;

  return (
    <section
      aria-label="Linguistic Roots and Semantic Drift"
      className="rounded-xl border border-stone-800 bg-stone-900/60 p-6 space-y-5"
    >
      <div className="border-b border-stone-800 pb-3">
        <h3 className="font-display font-bold text-xl text-stone-100 flex items-center gap-2">
          <Languages className="w-5 h-5 text-amber-400" />
          Linguistic Roots &amp; Semantic Drift
        </h3>
        <p className="text-xs text-stone-400 font-sans mt-0.5">
          Etymological breakdown of root terminology and how meanings shifted over time.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {etymology.map((item, idx) => (
          <div
            key={`${item.rootTerm}-${idx}`}
            className="p-4 rounded-lg bg-stone-950/80 border border-stone-800 hover:border-stone-700 transition-all space-y-3 flex flex-col justify-between"
          >
            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs">
                <span className="font-mono text-stone-400 text-[11px] px-2 py-0.5 rounded bg-stone-900 border border-stone-800">
                  {item.language}
                </span>
                <BookA className="w-4 h-4 text-amber-400/80" />
              </div>
              <h4 className="font-serif font-bold text-lg text-amber-200 pt-1">
                {item.rootTerm}
              </h4>
              {item.literalMeaning && (
                <p className="text-xs text-stone-300 font-sans">
                  <strong className="text-stone-400 font-normal">Literal meaning:</strong>{' '}
                  <span className="text-stone-200">{item.literalMeaning}</span>
                </p>
              )}
            </div>

            {item.historicalDrift && (
              <div className="pt-2 border-t border-stone-800/80 space-y-1">
                <span className="text-[10px] font-mono uppercase tracking-wider text-stone-500 block">
                  Historical Semantic Drift
                </span>
                <p className="text-xs text-stone-400 leading-relaxed font-sans">
                  {item.historicalDrift}
                </p>
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
};
