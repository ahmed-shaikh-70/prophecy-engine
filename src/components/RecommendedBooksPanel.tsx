import React from 'react';
import { ExternalLink, Library, GraduationCap, Quote, BookOpen } from 'lucide-react';
import { RecommendedBook } from '../types/prophecy';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

interface RecommendedBooksPanelProps {
  books?: RecommendedBook[];
}

interface BookReferenceCardProps {
  book: RecommendedBook;
  badgeLabel: string;
  accentTone: 'amber' | 'sky' | 'emerald';
}

const TONE_STYLES = {
  amber: {
    borderHover: 'hover:border-amber-500/40',
    authorText: 'text-amber-300',
    badge: 'bg-amber-950/50 text-amber-300 border-amber-800/50',
    linkText: 'text-amber-400 hover:text-amber-300',
  },
  sky: {
    borderHover: 'hover:border-sky-500/40',
    authorText: 'text-sky-300',
    badge: 'bg-sky-950/50 text-sky-300 border-sky-800/50',
    linkText: 'text-sky-400 hover:text-sky-300',
  },
  emerald: {
    borderHover: 'hover:border-emerald-500/40',
    authorText: 'text-emerald-300',
    badge: 'bg-emerald-950/50 text-emerald-300 border-emerald-800/50',
    linkText: 'text-emerald-400 hover:text-emerald-300',
  },
} as const;

const BookReferenceCard: React.FC<BookReferenceCardProps> = ({
  book,
  badgeLabel,
  accentTone,
}) => {
  const styles = TONE_STYLES[accentTone];
  const safeArchiveUrl = sanitizeHttpUrl(book.archiveOrSearchUrl);

  return (
    <div
      className={`p-4 rounded-lg bg-stone-950/80 border border-stone-800 ${styles.borderHover} transition-all space-y-2`}
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <h5 className="font-serif font-bold text-base text-stone-100 leading-snug">
            {book.title}
          </h5>
          <p className={`text-xs ${styles.authorText} font-sans mt-0.5`}>
            {book.author} ·{' '}
            <span className="text-stone-400 font-mono text-[11px]">{book.centuryOrYear}</span>
          </p>
        </div>
        <span
          className={`text-[10px] font-mono px-2 py-0.5 rounded border shrink-0 ${styles.badge}`}
        >
          {badgeLabel}
        </span>
      </div>

      <p className="text-xs text-stone-300 leading-relaxed font-sans">
        {book.relevanceExplanation}
      </p>

      <div className="pt-2 flex items-center justify-between border-t border-stone-800/60 text-[11px]">
        <span className="text-stone-500 italic truncate max-w-[240px]">
          Work: {book.keyWork}
        </span>
        {safeArchiveUrl && (
          <a
            href={safeArchiveUrl}
            target="_blank"
            rel="noopener noreferrer"
            className={`inline-flex items-center gap-1 ${styles.linkText} transition-colors font-mono`}
          >
            <span>Find Text</span>
            <ExternalLink className="w-3 h-3" />
          </a>
        )}
      </div>
    </div>
  );
};

export const RecommendedBooksPanel: React.FC<RecommendedBooksPanelProps> = ({ books }) => {
  if (!books || books.length === 0) return null;

  const earlyScholars: RecommendedBook[] = [];
  const modernScholars: RecommendedBook[] = [];
  const otherScholars: RecommendedBook[] = [];

  for (const b of books) {
    const era = String(b.era ?? '').toLowerCase();
    if (
      era.includes('classical') ||
      era.includes('early') ||
      era.includes('ancient') ||
      era.includes('medieval')
    ) {
      earlyScholars.push(b);
    } else if (
      era.includes('modern') ||
      era.includes('academic') ||
      era.includes('contemporary')
    ) {
      modernScholars.push(b);
    } else {
      otherScholars.push(b);
    }
  }

  return (
    <div className="rounded-xl border border-stone-800 bg-stone-900/70 p-6 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-stone-800 pb-4">
        <div>
          <h3 className="font-display font-bold text-xl text-stone-100 flex items-center gap-2">
            <Library className="w-5 h-5 text-amber-400" />
            Recommended Scholarly References &amp; Book Corpus
          </h3>
          <p className="text-xs text-stone-400 font-sans mt-0.5">
            Essential primary and peer-reviewed treatises from early classical theologians and contemporary academic historians.
          </p>
        </div>
        <span className="text-xs font-mono text-amber-400/90 bg-amber-950/40 px-2.5 py-1 rounded border border-amber-800/50">
          {books.length} Curated References
        </span>
      </div>

      {(earlyScholars.length > 0 || modernScholars.length > 0) && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Early Classical Scholars */}
          {earlyScholars.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold border-b border-stone-800/80 pb-2">
                <Quote className="w-4 h-4 text-amber-500" />
                Early Classical Scholars &amp; Commentators
              </div>

              <div className="space-y-3">
                {earlyScholars.map((book, idx) => (
                  <BookReferenceCard
                    key={`early-${book.title}-${idx}`}
                    book={book}
                    badgeLabel="Classical"
                    accentTone="amber"
                  />
                ))}
              </div>
            </div>
          )}

          {/* Modern Academic Scholars */}
          {modernScholars.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-sky-400 font-semibold border-b border-stone-800/80 pb-2">
                <GraduationCap className="w-4 h-4 text-sky-400" />
                Modern Academic &amp; Peer-Reviewed Scholars
              </div>

              <div className="space-y-3">
                {modernScholars.map((book, idx) => (
                  <BookReferenceCard
                    key={`modern-${book.title}-${idx}`}
                    book={book}
                    badgeLabel="Modern Peer-Reviewed"
                    accentTone="sky"
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Additional Scholarly References (non-standard or cross-disciplinary era labels) */}
      {otherScholars.length > 0 && (
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-emerald-400 font-semibold border-b border-stone-800/80 pb-2">
            <BookOpen className="w-4 h-4 text-emerald-400" />
            Additional Scholarly References
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            {otherScholars.map((book, idx) => (
              <BookReferenceCard
                key={`other-${book.title}-${idx}`}
                book={book}
                badgeLabel={book.era || 'Scholarly Reference'}
                accentTone="emerald"
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
