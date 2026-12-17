import React from 'react';
import { BookOpen, ExternalLink, GraduationCap, Library, Quote } from 'lucide-react';
import type { RecommendedBook } from '../types/prophecy';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

export interface RecommendedBooksPanelProps {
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
            {book.author}
            {book.centuryOrYear ? (
              <>
                {' '}
                · <span className="text-stone-400 font-mono text-[11px]">{book.centuryOrYear}</span>
              </>
            ) : null}
          </p>
        </div>
        <span
          className={`text-[10px] font-mono px-2 py-0.5 rounded border shrink-0 ${styles.badge}`}
        >
          {badgeLabel}
        </span>
      </div>

      {book.relevanceExplanation && (
        <p className="text-xs text-stone-300 leading-relaxed font-sans">
          {book.relevanceExplanation}
        </p>
      )}

      {(book.keyWork || safeArchiveUrl) && (
        <div className="pt-2 flex items-center justify-between gap-2 border-t border-stone-800/60 text-[11px]">
          <span className="text-stone-500 italic truncate max-w-[240px]">
            {book.keyWork ? `Work: ${book.keyWork}` : ''}
          </span>
          {safeArchiveUrl && (
            <a
              href={safeArchiveUrl}
              target="_blank"
              rel="noopener noreferrer"
              className={`inline-flex items-center gap-1 ${styles.linkText} transition-colors font-mono focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 rounded`}
            >
              <span>Open Source</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          )}
        </div>
      )}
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
    <section
      aria-label="Scholarly References and Works"
      className="rounded-xl border border-stone-800 bg-stone-900/70 p-6 space-y-6"
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-stone-800 pb-4">
        <div>
          <h3 className="font-display font-bold text-xl text-stone-100 flex items-center gap-2">
            <Library className="w-5 h-5 text-amber-400" />
            Sources &amp; Further Reading
          </h3>
          <p className="text-xs text-stone-400 font-sans mt-0.5">
            Retrieved reference works and scholarly literature linked to this report.
          </p>
        </div>
        <span className="text-xs font-mono text-amber-400/90 bg-amber-950/40 px-2.5 py-1 rounded border border-amber-800/50">
          {books.length} {books.length === 1 ? 'Reference' : 'References'}
        </span>
      </div>

      {(earlyScholars.length > 0 || modernScholars.length > 0) && (
        <div
          className={`grid grid-cols-1 ${
            earlyScholars.length > 0 && modernScholars.length > 0 ? 'lg:grid-cols-2' : ''
          } gap-6`}
        >
          {/* Early Classical Scholars */}
          {earlyScholars.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-amber-400 font-semibold border-b border-stone-800/80 pb-2">
                <Quote className="w-4 h-4 text-amber-500" />
                Classical &amp; Historical Works
              </div>

              <div className="space-y-3">
                {earlyScholars.map((book, idx) => (
                  <BookReferenceCard
                    key={`early-${book.title}-${idx}`}
                    book={book}
                    badgeLabel="Classical / Secondary"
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
                Modern Academic &amp; Peer-Reviewed Works
              </div>

              <div className="space-y-3">
                {modernScholars.map((book, idx) => (
                  <BookReferenceCard
                    key={`modern-${book.title}-${idx}`}
                    book={book}
                    badgeLabel="Primary / Peer-reviewed"
                    accentTone="sky"
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Additional Scholarly References */}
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
                badgeLabel={book.era || 'Reference'}
                accentTone="emerald"
              />
            ))}
          </div>
        </div>
      )}
    </section>
  );
};
