import React from 'react';
import { HelpCircle, AlertOctagon, ShieldAlert, Sparkles, BookOpenCheck } from 'lucide-react';

interface RigorAndCounterargumentsProps {
  criticalCounterarguments: string[];
  openScholarlyQuestions: string[];
}

export const RigorAndCounterarguments: React.FC<RigorAndCounterargumentsProps> = ({
  criticalCounterarguments,
  openScholarlyQuestions,
}) => {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
      {/* Critical Counterarguments */}
      <div className="rounded-xl border border-stone-800 bg-stone-900/60 p-6 space-y-4">
        <div className="flex items-center gap-2 border-b border-stone-800 pb-3">
          <AlertOctagon className="w-5 h-5 text-rose-400" />
          <div>
            <h4 className="font-display font-bold text-lg text-stone-100">
              Critical Counterarguments & Scholarly Caveats
            </h4>
            <p className="text-xs text-stone-400">
              Objections, theological defenses, and competing academic schools of thought
            </p>
          </div>
        </div>

        <ul className="space-y-3 text-xs text-stone-300">
          {criticalCounterarguments.map((item, idx) => (
            <li key={idx} className="p-3.5 rounded-lg bg-stone-950/70 border border-stone-800/80 space-y-1">
              <span className="font-mono font-semibold text-rose-400/90 uppercase text-[10px] block">
                Counter-Hypothesis 0{idx + 1}
              </span>
              <p className="text-stone-300 leading-relaxed font-sans">{item}</p>
            </li>
          ))}
        </ul>
      </div>

      {/* Open Scholarly Questions */}
      <div className="rounded-xl border border-stone-800 bg-stone-900/60 p-6 space-y-4">
        <div className="flex items-center gap-2 border-b border-stone-800 pb-3">
          <HelpCircle className="w-5 h-5 text-sky-400" />
          <div>
            <h4 className="font-display font-bold text-lg text-stone-100">
              Unresolved Scholarly Inquiries
            </h4>
            <p className="text-xs text-stone-400">
              Active debates in comparative philology, archaeology, and paleography
            </p>
          </div>
        </div>

        <ul className="space-y-3 text-xs text-stone-300">
          {openScholarlyQuestions.map((question, idx) => (
            <li key={idx} className="p-3.5 rounded-lg bg-stone-950/70 border border-stone-800/80 space-y-1">
              <span className="font-mono font-semibold text-sky-400/90 uppercase text-[10px] block">
                Research Frontier 0{idx + 1}
              </span>
              <p className="text-stone-300 leading-relaxed font-sans">{question}</p>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
};
