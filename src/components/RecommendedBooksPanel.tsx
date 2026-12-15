import React from 'react';
import { BookMarked, ExternalLink, Library, GraduationCap, Calendar, Quote } from 'lucide-react';
import { RecommendedBook } from '../types/prophecy';

interface RecommendedBooksPanelProps {
  books?: RecommendedBook[];
}

export const RecommendedBooksPanel: React.FC<RecommendedBooksPanelProps> = ({ books }) => {
  if (!books || books.length === 0) return null;

  const earlyScholars = books.filter((b) => b.era === 'Early Classical Scholar');
  const modernScholars = books.filter((b) => b.era === 'Modern Academic Scholar');

  return (
    <div className="rounded-xl border border-stone-800 bg-stone-900/70 p-6 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-stone-800 pb-4">
        <div>
          <h3 className="font-display font-bold text-xl text-stone-100 flex items-center gap-2">
            <Library className="w-5 h-5 text-amber-400" />
            Recommended Scholarly References & Book Corpus
          </h3>
          <p className="text-xs text-stone-400 font-sans mt-0.5">
            Essential primary and peer-reviewed treatises from early classical theologians and contemporary academic historians.
          </p>
        </div>
        <span className="text-xs font-mono text-amber-400/90 bg-amber-950/40 px-2.5 py-1 rounded border border-amber-800/50">
          {books.length} Curated References
        </span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Early Classical Scholars */}
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold border-b border-stone-800/80 pb-2">
            <Quote className="w-4 h-4 text-amber-500" />
            Early Classical Scholars & Commentators
          </div>

          <div className="space-y-3">
            {earlyScholars.map((book, idx) => (
              <div
                key={idx}
                className="p-4 rounded-lg bg-stone-950/80 border border-stone-800 hover:border-amber-500/40 transition-all space-y-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h5 className="font-serif font-bold text-base text-stone-100 leading-snug">
                      {book.title}
                    </h5>
                    <p className="text-xs text-amber-300 font-sans mt-0.5">
                      {book.author} · <span className="text-stone-400 font-mono text-[11px]">{book.centuryOrYear}</span>
                    </p>
                  </div>
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-amber-950/50 text-amber-300 border border-amber-800/50 shrink-0">
                    Classical
                  </span>
                </div>

                <p className="text-xs text-stone-300 leading-relaxed font-sans">
                  {book.relevanceExplanation}
                </p>

                <div className="pt-2 flex items-center justify-between border-t border-stone-800/60 text-[11px]">
                  <span className="text-stone-500 italic truncate max-w-[240px]">
                    Work: {book.keyWork}
                  </span>
                  {book.archiveOrSearchUrl && (
                    <a
                      href={book.archiveOrSearchUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-amber-400 hover:text-amber-300 transition-colors font-mono"
                    >
                      <span>Find Text</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Modern Academic Scholars */}
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-sky-400 font-semibold border-b border-stone-800/80 pb-2">
            <GraduationCap className="w-4 h-4 text-sky-400" />
            Modern Academic & Peer-Reviewed Scholars
          </div>

          <div className="space-y-3">
            {modernScholars.map((book, idx) => (
              <div
                key={idx}
                className="p-4 rounded-lg bg-stone-950/80 border border-stone-800 hover:border-sky-500/40 transition-all space-y-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h5 className="font-serif font-bold text-base text-stone-100 leading-snug">
                      {book.title}
                    </h5>
                    <p className="text-xs text-sky-300 font-sans mt-0.5">
                      {book.author} · <span className="text-stone-400 font-mono text-[11px]">{book.centuryOrYear}</span>
                    </p>
                  </div>
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-sky-950/50 text-sky-300 border border-sky-800/50 shrink-0">
                    Modern Peer-Reviewed
                  </span>
                </div>

                <p className="text-xs text-stone-300 leading-relaxed font-sans">
                  {book.relevanceExplanation}
                </p>

                <div className="pt-2 flex items-center justify-between border-t border-stone-800/60 text-[11px]">
                  <span className="text-stone-500 italic truncate max-w-[240px]">
                    Work: {book.keyWork}
                  </span>
                  {book.archiveOrSearchUrl && (
                    <a
                      href={book.archiveOrSearchUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-sky-400 hover:text-sky-300 transition-colors font-mono"
                    >
                      <span>Find Text</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
