import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { isSafeHttpUrl, sanitizeHttpUrl } from '../utils/sanitizeUrl';
import { SafeMarkdown } from '../components/SafeMarkdown';
import { matchCuratedDossier, normalizeSlug } from '../utils/matchCuratedDossier';
import { CURATED_DOSSIERS } from '../data/curatedDossiers';

describe('sanitizeHttpUrl & isSafeHttpUrl', () => {
  it('accepts valid http and https URLs and trims surrounding whitespace', () => {
    expect(sanitizeHttpUrl('https://example.org/manuscript?id=42')).toBe(
      'https://example.org/manuscript?id=42'
    );
    expect(sanitizeHttpUrl('  http://archive.org/details/book  ')).toBe(
      'http://archive.org/details/book'
    );
    expect(isSafeHttpUrl('https://britishmuseum.org/collection')).toBe(true);
  });

  it('rejects javascript:, data:, vbscript:, file:, protocol-relative, and empty URLs', () => {
    expect(sanitizeHttpUrl('javascript:alert(1)')).toBeUndefined();
    expect(sanitizeHttpUrl('JAVASCRIPT:alert(document.cookie)')).toBeUndefined();
    expect(sanitizeHttpUrl('data:text/html,<script>alert(1)</script>')).toBeUndefined();
    expect(sanitizeHttpUrl('vbscript:msgbox(1)')).toBeUndefined();
    expect(sanitizeHttpUrl('file:///etc/passwd')).toBeUndefined();
    expect(sanitizeHttpUrl('//evil.example.com/payload')).toBeUndefined();
    expect(sanitizeHttpUrl('')).toBeUndefined();
    expect(sanitizeHttpUrl('   ')).toBeUndefined();
    expect(sanitizeHttpUrl(null)).toBeUndefined();
    expect(sanitizeHttpUrl(undefined)).toBeUndefined();
    expect(isSafeHttpUrl('javascript:void(0)')).toBe(false);
    expect(isSafeHttpUrl('data:image/svg+xml,<svg/>')).toBe(false);
  });
});

describe('SafeMarkdown', () => {
  it('renders headings, bold, italic, inline code, lists, blockquotes, and safe links', () => {
    const md = [
      '# Primary Heading',
      '## Secondary Heading',
      '### Tertiary Heading',
      '',
      'A paragraph with **bold claim**, *italic note*, and `KTU 1.3`.',
      '',
      '> Cited tablet excerpt.',
      '',
      '- First bullet',
      '* Second bullet',
      '',
      '1. Ordered one',
      '2. Ordered two',
      '',
      'Read [British Museum](https://www.britishmuseum.org/collection).',
    ].join('\n');

    const { container } = render(React.createElement(SafeMarkdown, { content: md }));

    expect(screen.getByRole('heading', { level: 1, name: 'Primary Heading' })).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { level: 2, name: 'Secondary Heading' })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { level: 3, name: 'Tertiary Heading' })
    ).toBeInTheDocument();

    expect(screen.getByText('bold claim').tagName).toBe('STRONG');
    expect(screen.getByText('italic note').tagName).toBe('EM');
    expect(screen.getByText('KTU 1.3').tagName).toBe('CODE');
    expect(container.querySelector('blockquote')).toHaveTextContent('Cited tablet excerpt.');
    expect(container.querySelectorAll('ul > li')).toHaveLength(2);
    expect(container.querySelectorAll('ol > li')).toHaveLength(2);

    const safeLink = screen.getByRole('link', { name: 'British Museum' });
    expect(safeLink).toHaveAttribute('href', 'https://www.britishmuseum.org/collection');
    expect(safeLink).toHaveAttribute('target', '_blank');
    expect(safeLink).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('strips unsafe javascript: and data: link targets while preserving readable label text', () => {
    const md = [
      'Click [Malicious Script](javascript:alert(1)) or [Data Payload](data:text/html,xss).',
      '',
      'Raw HTML <script>window.pwn=1</script> stays inert text.',
    ].join('\n');

    const { container } = render(React.createElement(SafeMarkdown, { content: md }));

    expect(screen.queryByRole('link')).toBeNull();
    expect(container.querySelector('a')).toBeNull();
    expect(container.querySelector('script')).toBeNull();
    expect(screen.getByText('Malicious Script')).toBeInTheDocument();
    expect(screen.getByText('Data Payload')).toBeInTheDocument();
  });
});

describe('matchCuratedDossier', () => {
  it('matches by exact slug or exact query string', () => {
    expect(normalizeSlug('John Dee & Edward Kelley!')).toBe('john-dee-edward-kelley');

    const byId = matchCuratedDossier('hermes-trismegistus-emerald-tablet', CURATED_DOSSIERS);
    expect(byId?.id).toBe('hermes-trismegistus-emerald-tablet');

    const byQuery = matchCuratedDossier(CURATED_DOSSIERS[0].query, CURATED_DOSSIERS);
    expect(byQuery?.id).toBe(CURATED_DOSSIERS[0].id);
  });

  it('matches high-overlap claims via Jaccard similarity and rejects unrelated claims', () => {
    const nearMatch = matchCuratedDossier(
      'John Dee Edward Kelley Enochian angelic language obsidian scrying mirrors Elizabethan occultism',
      CURATED_DOSSIERS
    );
    expect(nearMatch?.id).toBe('john-dee-enochian-scrying');

    const unrelated = matchCuratedDossier(
      'Quantum entanglement in photosynthetic complexes',
      CURATED_DOSSIERS
    );
    expect(unrelated).toBeUndefined();
    expect(matchCuratedDossier('   ', CURATED_DOSSIERS)).toBeUndefined();
  });
});
