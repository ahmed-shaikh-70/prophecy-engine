import React from 'react';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { isSafeHttpUrl, sanitizeHttpUrl } from '../utils/sanitizeUrl';
import { SafeMarkdown } from '../components/SafeMarkdown';
import { normalizeSlug, tokenizeNormalized } from '../utils/slug';
import { generateMarkdownReport } from '../utils/exportDossier';
import {
  CHAT_SESSIONS_STORAGE_KEY,
  CURATED_LEGACY_IDS,
  LEGACY_LOCAL_STORAGE_KEY,
  LOCAL_STORAGE_KEY,
  isValidHistoryEntry,
  loadSavedChatSessions,
  loadSavedHistory,
  resetWorkspaceStorage,
} from '../utils/storageValidation';
import type { FastSearchResponse, HistoryEntry, ProphecyReport } from '../types/prophecy';

function makeValidReport(
  id: string,
  overrides: Partial<ProphecyReport> = {}
): ProphecyReport {
  return {
    id,
    query: 'Dead Sea Scrolls radiocarbon dating',
    category: 'Archaeology',
    timestamp: '2026-12-17T00:00:00Z',
    verdict: {
      epistemologicalStance: 'Historically Supported',
      confidenceScore: 80,
      confidenceLabel: 'High',
      executiveSummary: 'Radiocarbon and paleographic dates cluster in the late Second Temple era.',
      falsifiabilityStatus: 'Historically Testable',
    },
    pillars: {
      academic: {
        stanceSummary: 'AMS dating studies confirm 3rd c. BCE to 1st c. CE dates.',
        confidenceScore: 84,
        evidenceStatus: 'Verified Direct Quote',
        keyFindings: ['AMS parchment dates cluster around 200 BCE–70 CE.'],
        sources: [
          {
            id: 'src-acad-1',
            pillar: 'academic',
            tier: 1,
            tierLabel: 'Primary / Peer-reviewed',
            title: 'AMS Radiocarbon Dating of Qumran Parchments',
            authorOrSource: 'Bonani et al.',
            yearOrEra: '1992',
            work: 'Radiocarbon',
            primaryExcerpt: 'AMS radiocarbon dates agree with paleographic estimates.',
            surroundingContext: 'Measured across fourteen scroll samples.',
            stance: 'Supports',
            groundingTier: 'Verified Direct Quote',
            contentGranularity: 'full_text',
            quoteVerified: true,
            onlineSourceUrl: 'https://openalex.org/W12345',
          },
        ],
        unverifiedLeads: [
          {
            id: 'lead-acad-1',
            pillar: 'academic',
            tier: 2,
            tierLabel: 'Classical / Secondary',
            title: 'Unretrieved Archival Note',
            authorOrSource: 'Unknown',
            yearOrEra: '1955',
            work: 'Notes',
            primaryExcerpt: 'Model memory pointer not retrieved.',
            surroundingContext: '',
            stance: null,
            groundingTier: 'Unverified Lead',
            quoteVerified: false,
            onlineSourceUrl: null,
          },
        ],
      },
      historical: {
        stanceSummary: 'Abstract summaries align on Qumran cave provenance.',
        confidenceScore: 68,
        evidenceStatus: 'Grounded Summary (Abstract/Snippet Only)',
        keyFindings: ['Excavations documented eleven Qumran caves.'],
        sources: [
          {
            id: 'src-hist-1',
            pillar: 'historical',
            tier: 2,
            tierLabel: 'Classical / Secondary',
            title: 'Qumran Excavations Overview',
            authorOrSource: 'J. Magness',
            yearOrEra: '2002',
            work: 'Archaeology of Qumran',
            primaryExcerpt: 'Excavations link the settlement pottery to adjacent manuscript caves.',
            surroundingContext: 'Retrieved from bibliographic abstract.',
            stance: 'Provides Context',
            groundingTier: 'Grounded Summary (Abstract/Snippet Only)',
            contentGranularity: 'abstract',
            quoteVerified: false,
            onlineSourceUrl: 'https://doi.org/10.1000/qumran',
          },
        ],
      },
      scriptural: {
        stanceSummary: 'No scriptural sources retrieved.',
        confidenceScore: null,
        evidenceStatus: 'Insufficient Evidence',
        keyFindings: [],
        sources: [],
      },
      esoteric: {
        stanceSummary: 'Not applicable to AMS dating query.',
        confidenceScore: null,
        evidenceStatus: 'Not Applicable',
        keyFindings: [],
        sources: [],
      },
    },
    ...overrides,
  };
}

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

  it('does NOT italicize linguistic proto-forms (*baʿl, *ʾil, *k-t-b)', () => {
    const md = 'Proto-Semitic *baʿl and *ʾil derive from root *k-t-b in comparative philology.';
    const { container } = render(React.createElement(SafeMarkdown, { content: md }));

    expect(container.querySelector('em')).toBeNull();
    expect(container.textContent).toContain('*baʿl');
    expect(container.textContent).toContain('*ʾil');
    expect(container.textContent).toContain('*k-t-b');
  });

  it('handles malicious backtracking link payloads in linear time (< 50ms)', () => {
    const evilShort = '[a]((((((((((((((((((((';
    const evilLong = `[a](${'('.repeat(10000)}`;

    const start = performance.now();
    const { container: c1 } = render(React.createElement(SafeMarkdown, { content: evilShort }));
    const { container: c2 } = render(React.createElement(SafeMarkdown, { content: evilLong }));
    const elapsed = performance.now() - start;

    expect(elapsed).toBeLessThan(50);
    expect(c1.querySelector('a')).toBeNull();
    expect(c2.querySelector('a')).toBeNull();
    expect(c1.textContent).toContain(evilShort);
  });

  it('renders inline [n] citation chips bound to source anchors and leaves out-of-range markers as plain text', async () => {
    const user = userEvent.setup();
    const onCitationClick = vi.fn();

    render(
      React.createElement(SafeMarkdown, {
        content: 'CRISPR-Cas9 edits DNA sequences [1] and relies on guide RNA [2], unlike [9].',
        citationCount: 2,
        citationHrefPrefix: '#source-',
        onCitationClick,
      })
    );

    const chip1 = screen.getByRole('link', { name: 'Jump to source 1' });
    const chip2 = screen.getByRole('link', { name: 'Jump to source 2' });
    expect(chip1).toHaveAttribute('href', '#source-1');
    expect(chip2).toHaveAttribute('href', '#source-2');
    expect(screen.queryByRole('link', { name: 'Jump to source 9' })).toBeNull();
    expect(screen.getByText(/unlike \[9\]\./)).toBeInTheDocument();

    await user.click(chip2);
    expect(onCitationClick).toHaveBeenCalledWith(2);
  });

  it('ignores non-fragment citationHrefPrefix (e.g. javascript:) and falls back to button chips', async () => {
    const user = userEvent.setup();
    const onCitationClick = vi.fn();

    const { container } = render(
      React.createElement(SafeMarkdown, {
        content: 'Grounded statement [1].',
        citationCount: 1,
        citationHrefPrefix: 'javascript:alert(',
        onCitationClick,
      })
    );

    expect(container.querySelector('a')).toBeNull();
    const btn = screen.getByRole('button', { name: 'Jump to source 1' });
    await user.click(btn);
    expect(onCitationClick).toHaveBeenCalledWith(1);
  });
});

describe('slug & Unicode normalization', () => {
  it('normalizes ASCII slugs and preserves non-ASCII Unicode scripts without collapsing to empty', () => {
    expect(normalizeSlug('John Dee & Edward Kelley!')).toBe('john-dee-edward-kelley');
    expect(normalizeSlug('الجن')).toBe('الجن');
    expect(normalizeSlug('בַּעַל')).toBe('בעל');
    expect(normalizeSlug('Διόνυσος')).toBe('διόνυσος');

    expect(tokenizeNormalized('الجن وسليمان').has('الجن')).toBe(true);
    expect(tokenizeNormalized('בַּעַל זְבוּב').has('בעל')).toBe(true);
    expect(tokenizeNormalized('Διόνυσος').has('διόνυσος')).toBe(true);
  });
});

describe('storageValidation v2 migration & curated purge', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    localStorage.clear();
  });

  it('migrates legacy v1 history to v2, purges all curated v1 dossiers, and removes the v1 key', () => {
    expect(LOCAL_STORAGE_KEY).toBe('prophecy_engine_history_v2');
    expect(LEGACY_LOCAL_STORAGE_KEY).toBe('prophecy_engine_history_v1');

    const curatedById = makeValidReport('baal-jinn-prophet-sulaiman');
    const curatedByFlag = {
      ...makeValidReport('custom-curated-flagged'),
      searchOptimizationTelemetry: {
        isCuratedArchive: true,
        hybridCandidatesFetched: 0,
        bm25SparseWeight: 0.45,
        denseVectorWeight: 0.55,
        crossEncoderModel: null,
        noiseDiscardPercentage: null,
        survivingPrecisionChunks: 0,
        contextWindowRadiusParagraphs: 2,
      },
    };
    const validUserReport = makeValidReport('eval-user-real-123');

    localStorage.setItem(
      LEGACY_LOCAL_STORAGE_KEY,
      JSON.stringify([
        curatedById,
        curatedByFlag,
        { broken: true },
        validUserReport,
      ])
    );

    const loaded = loadSavedHistory();
    expect(loaded).toHaveLength(1);
    expect(loaded[0].mode).toBe('dossier');
    expect(loaded[0].id).toBe('eval-user-real-123');
    // v1 key must be removed after migration
    expect(localStorage.getItem(LEGACY_LOCAL_STORAGE_KEY)).toBeNull();
    // v2 key now holds only the migrated non-curated entry
    const persistedV2 = JSON.parse(localStorage.getItem(LOCAL_STORAGE_KEY) || '[]');
    expect(persistedV2).toHaveLength(1);
    expect(persistedV2[0].id).toBe('eval-user-real-123');
  });

  it('persists both search briefings and dossiers with null confidenceScore and rejects curated entries in v2', () => {
    const nullScoreReport = makeValidReport('eval-null-score', {
      verdict: {
        epistemologicalStance: 'Insufficient Evidence',
        confidenceScore: null,
        confidenceLabel: 'Insufficient Evidence',
        executiveSummary: 'No relevant records retrieved.',
        falsifiabilityStatus: 'Historically Testable',
      },
    });
    const searchBriefing: FastSearchResponse = {
      reportId: 'briefing-crispr-1',
      query: 'CRISPR gene editing',
      category: 'Science & Technology',
      timestamp: '2026-12-17T00:00:00Z',
      retrievalStatus: 'Verified',
      summary: 'CRISPR-Cas9 is a genome editing system [1].',
      keyTakeaways: ['Derived from bacterial immune defense [1].'],
      sources: [
        {
          title: 'CRISPR',
          url: 'https://en.wikipedia.org/wiki/CRISPR',
          sourceType: 'Wikipedia',
          origin: 'Wikipedia',
          contentGranularity: 'full_text',
          snippet: 'Clustered regularly interspaced short palindromic repeats.',
        },
      ],
      relatedTopics: ['Cas9'],
      coverage: [{ source: 'Wikipedia', status: 'ok', count: 1 }],
    };

    const entries: HistoryEntry[] = [
      {
        mode: 'search',
        id: 'briefing-crispr-1',
        query: searchBriefing.query,
        timestamp: searchBriefing.timestamp,
        result: searchBriefing,
      },
      {
        mode: 'dossier',
        id: nullScoreReport.id,
        query: nullScoreReport.query,
        timestamp: nullScoreReport.timestamp,
        report: nullScoreReport,
      },
    ];
    for (const e of entries) {
      expect(isValidHistoryEntry(e)).toBe(true);
    }

    // Curated entry injected directly into v2 must still be rejected
    const curatedEntry = {
      mode: 'dossier',
      id: 'hermes-trismegistus-emerald-tablet',
      query: 'Emerald Tablet',
      timestamp: '2026-12-17T00:00:00Z',
      report: makeValidReport('hermes-trismegistus-emerald-tablet'),
    };
    expect(isValidHistoryEntry(curatedEntry)).toBe(false);
    expect(CURATED_LEGACY_IDS.has('hermes-trismegistus-emerald-tablet')).toBe(true);

    localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify([...entries, curatedEntry]));
    const loaded = loadSavedHistory();
    expect(loaded).toHaveLength(2);
    expect(loaded.map((e) => e.mode)).toEqual(['search', 'dossier']);
  });

  it('recovers cleanly from malformed JSON, purges empty curated chat sessions, and resets workspace keys', () => {
    localStorage.setItem(LOCAL_STORAGE_KEY, '{bad');
    localStorage.setItem(CHAT_SESSIONS_STORAGE_KEY, '{not-json');
    expect(loadSavedHistory()).toEqual([]);
    expect(loadSavedChatSessions()).toEqual([]);
    expect(localStorage.getItem(LOCAL_STORAGE_KEY)).toBeNull();
    expect(localStorage.getItem(CHAT_SESSIONS_STORAGE_KEY)).toBeNull();

    const emptyCuratedSession = {
      id: 'sess-legacy-curated',
      reportId: 'baal-jinn-prophet-sulaiman',
      title: 'Legacy Baal',
      topic: 'Baal',
      category: 'Occult History',
      createdAt: '2026-12-17T00:00:00Z',
      updatedAt: '2026-12-17T00:00:00Z',
      messages: [],
    };
    const validSession = {
      id: 'sess-valid',
      reportId: 'eval-real-1',
      title: 'Valid Thread',
      topic: 'Dead Sea Scrolls',
      category: 'Archaeology',
      createdAt: '2026-12-17T00:00:00Z',
      updatedAt: '2026-12-17T00:00:00Z',
      messages: [
        {
          id: 'm1',
          role: 'user',
          content: 'Summarize Qumran Cave 4 dating',
          timestamp: '2026-12-17T00:00:00Z',
        },
      ],
    };

    localStorage.setItem(
      CHAT_SESSIONS_STORAGE_KEY,
      JSON.stringify([emptyCuratedSession, { id: 'bad', messages: 'nope' }, validSession])
    );
    const sessions = loadSavedChatSessions();
    expect(sessions).toHaveLength(1);
    expect(sessions[0].id).toBe('sess-valid');

    resetWorkspaceStorage();
    expect(localStorage.getItem(LOCAL_STORAGE_KEY)).toBeNull();
    expect(localStorage.getItem(LEGACY_LOCAL_STORAGE_KEY)).toBeNull();
    expect(localStorage.getItem(CHAT_SESSIONS_STORAGE_KEY)).toBeNull();
  });
});

describe('exportDossier', () => {
  it('prints grounding labels, uses blockquote quotes strictly on Verified Direct Quote, quarantines unverified leads, and handles null scores', () => {
    const report = makeValidReport('eval-export-1', {
      verdict: {
        epistemologicalStance: 'Historically Supported',
        confidenceScore: null,
        confidenceLabel: 'Insufficient Evidence',
        executiveSummary: 'Summary without quotation marks.',
        falsifiabilityStatus: 'Historically Testable',
      },
    });
    const md = generateMarkdownReport(report);

    expect(md).toContain('Unscored (Insufficient Evidence)');
    expect(md).toContain('**Grounding Status:** Verified Direct Quote');
    expect(md).toContain('> "AMS radiocarbon dates agree with paleographic estimates."');
    expect(md).toContain('**Grounding Status:** Grounded Summary (Abstract/Snippet Only)');
    expect(md).toContain(
      '*Summary from retrieved abstract/snippet:* Excavations link the settlement pottery to adjacent manuscript caves.'
    );
    expect(md).not.toContain(
      '> "Excavations link the settlement pottery to adjacent manuscript caves."'
    );
    expect(md).toContain('**Leads to check manually (not retrieved):**');
    expect(md).toContain('Unretrieved Archival Note');
    expect(md).not.toContain('null%');
  });
});
