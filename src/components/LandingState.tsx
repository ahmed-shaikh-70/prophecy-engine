import React from 'react';
import {
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  Compass,
  Globe,
  Layers,
  ShieldCheck,
} from 'lucide-react';
import {
  LANDING_CROSS_VERIFY_EXAMPLES,
  LANDING_GENERAL_EXAMPLES,
  type LandingExampleChip,
} from '../data/searchSuggestions';

export interface LandingStateProps {
  onSelectExample: (example: LandingExampleChip) => void;
}

export const LandingState: React.FC<LandingStateProps> = ({ onSelectExample }) => {
  return (
    <section
      aria-labelledby="landing-overview-heading"
      className="space-y-8 animate-in fade-in duration-200"
    >
      {/* Hero Intro */}
      <div className="rounded-2xl border border-stone-800/90 bg-gradient-to-b from-stone-900/90 to-stone-950/90 p-6 sm:p-8 space-y-6 shadow-xl">
        <div className="space-y-2 max-w-3xl">
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-stone-950 border border-stone-800 text-[11px] font-mono uppercase tracking-wider text-stone-300">
            <Compass className="w-3.5 h-3.5 text-amber-400" />
            <span>Open-Corpus Evidence &amp; Multi-Lens Audit</span>
          </div>
          <h1
            id="landing-overview-heading"
            className="font-serif font-bold text-2xl sm:text-3xl text-stone-100 tracking-tight"
          >
            Ask any question, or cross-verify a disputed claim
          </h1>
          <p className="text-sm text-stone-400 font-sans leading-relaxed">
            Every answer is built from live open-corpus retrieval and explicitly labeled by what was
            verified: full-text direct quotes, abstract or snippet summaries, or honest insufficient-evidence notices.
          </p>
        </div>

        {/* Two-Mode Explainer */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {/* Mode 1: Search */}
          <article className="rounded-xl border border-sky-800/50 bg-sky-950/20 p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-lg bg-sky-500/15 border border-sky-500/30 flex items-center justify-center text-sky-400 shrink-0">
                  <Globe className="w-4 h-4" />
                </div>
                <div>
                  <h2 className="font-serif font-bold text-base text-stone-100">
                    Search
                  </h2>
                  <p className="text-[11px] font-mono text-sky-300/90">
                    Any question · Grounded briefing
                  </p>
                </div>
              </div>
              <span className="px-2 py-0.5 rounded bg-sky-950/80 border border-sky-700/50 text-[10px] font-mono text-sky-300 uppercase">
                &ge;2 Sources
              </span>
            </div>
            <p className="text-xs text-stone-300 font-sans leading-relaxed">
              Ask about science, history, literature, or current knowledge. Returns a structured,
              inline-cited briefing backed by at least two relevant sources (papers, Wikipedia,
              Wikisource, and archives) with transparent coverage reporting.
            </p>
            <ul className="space-y-1 text-[11px] text-stone-400 font-sans">
              <li className="flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                <span>Inline [1] [2] citations linked to retrieved sources</span>
              </li>
              <li className="flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                <span>Honest caveat when fewer than 2 relevant sources are found</span>
              </li>
            </ul>
          </article>

          {/* Mode 2: Cross-Verify */}
          <article className="rounded-xl border border-amber-800/50 bg-amber-950/20 p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-lg bg-amber-500/15 border border-amber-500/30 flex items-center justify-center text-amber-400 shrink-0">
                  <Layers className="w-4 h-4" />
                </div>
                <div>
                  <h2 className="font-serif font-bold text-base text-stone-100">
                    Cross-Verify
                  </h2>
                  <p className="text-[11px] font-mono text-amber-300/90">
                    Controversial, niche, or unsettled claims
                  </p>
                </div>
              </div>
              <span className="px-2 py-0.5 rounded bg-amber-950/80 border border-amber-700/50 text-[10px] font-mono text-amber-300 uppercase">
                4 Lenses
              </span>
            </div>
            <p className="text-xs text-stone-300 font-sans leading-relaxed">
              Audits your exact claim across four independent disciplinary lenses:{' '}
              <strong className="text-stone-200 font-medium">Academic</strong>,{' '}
              <strong className="text-stone-200 font-medium">Historical</strong>,{' '}
              <strong className="text-stone-200 font-medium">Scriptural</strong>, and{' '}
              <strong className="text-stone-200 font-medium">Esoteric</strong>. Empty or
              irrelevant lenses say so plainly instead of filling gaps.
            </p>
            <ul className="space-y-1 text-[11px] text-stone-400 font-sans">
              <li className="flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                <span>Separates Verified Direct Quotes from Abstract/Snippet Summaries</span>
              </li>
              <li className="flex items-center gap-1.5">
                <BookOpen className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                <span>Quarantines unretrieved leads and reports Insufficient Evidence honestly</span>
              </li>
            </ul>
          </article>
        </div>
      </div>

      {/* Clickable Live Example Chips (fill input only; user picks Search or Cross-Verify) */}
      <div className="rounded-2xl border border-stone-800/80 bg-stone-900/50 p-5 sm:p-6 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 border-b border-stone-800/80 pb-3">
          <h2 className="font-serif font-bold text-base text-stone-200">
            Try a live example
          </h2>
          <p className="text-xs text-stone-400 font-sans">
            Selecting a chip fills the search bar—then choose <span className="text-sky-300 font-medium">Search</span> or{' '}
            <span className="text-amber-300 font-medium">Cross-Verify</span>.
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* General Search Examples */}
          <div className="space-y-2.5">
            <h3 className="text-[11px] font-mono uppercase tracking-wider text-sky-400 flex items-center gap-1.5">
              <Globe className="w-3.5 h-3.5" />
              <span>General Search Examples</span>
            </h3>
            <div className="flex flex-wrap gap-2">
              {LANDING_GENERAL_EXAMPLES.map((chip) => (
                <button
                  key={chip.query}
                  type="button"
                  onClick={() => onSelectExample(chip)}
                  title={chip.query}
                  className="group inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-stone-950/90 hover:bg-sky-950/50 border border-stone-800 hover:border-sky-700/70 text-xs text-stone-200 hover:text-sky-200 transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-sky-400"
                >
                  <span>{chip.label}</span>
                  <ArrowUpRight className="w-3.5 h-3.5 text-stone-500 group-hover:text-sky-400 shrink-0" />
                </button>
              ))}
            </div>
          </div>

          {/* Cross-Verify Examples */}
          <div className="space-y-2.5">
            <h3 className="text-[11px] font-mono uppercase tracking-wider text-amber-400 flex items-center gap-1.5">
              <Layers className="w-3.5 h-3.5" />
              <span>Cross-Verify Examples</span>
            </h3>
            <div className="flex flex-wrap gap-2">
              {LANDING_CROSS_VERIFY_EXAMPLES.map((chip) => (
                <button
                  key={chip.query}
                  type="button"
                  onClick={() => onSelectExample(chip)}
                  title={chip.query}
                  className="group inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-stone-950/90 hover:bg-amber-950/50 border border-stone-800 hover:border-amber-700/70 text-xs text-stone-200 hover:text-amber-200 transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-amber-400"
                >
                  <span>{chip.label}</span>
                  <ArrowUpRight className="w-3.5 h-3.5 text-stone-500 group-hover:text-amber-400 shrink-0" />
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
