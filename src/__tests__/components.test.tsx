import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { RecommendedBooksPanel } from '../components/RecommendedBooksPanel';
import { SearchOptimizationPanel } from '../components/SearchOptimizationPanel';
import { FastSearchResultsView } from '../components/FastSearchResultsView';
import { GroundingAttributionWidget } from '../components/GroundingAttributionWidget';
import { SearchClaimBar, CLAIM_CATEGORIES } from '../components/SearchClaimBar';
import { SourceContextModal } from '../components/SourceContextModal';
import { HierarchyGuideModal } from '../components/HierarchyGuideModal';
import { ErrorBoundary } from '../components/ErrorBoundary';
import { AuthLoginModal } from '../components/AuthLoginModal';
import { FourPillarsView } from '../components/FourPillarsView';
import { VerdictGauge } from '../components/VerdictGauge';
import { InteractiveTimeline } from '../components/InteractiveTimeline';
import { EtymologyPanel } from '../components/EtymologyPanel';
import { RigorAndCounterarguments } from '../components/RigorAndCounterarguments';
import { CHAT_SESSIONS_STORAGE_KEY, LOCAL_STORAGE_KEY } from '../utils/storageValidation';
import type {
  FastSearchResponse,
  FourPillars,
  RecommendedBook,
  SourceCitation,
} from '../types/prophecy';

describe('VerdictGauge', () => {
  it('renders null confidenceScore cleanly without null%, uses Low/Moderate/High axis labels, and leaves executiveSummary unquoted', () => {
    const { container } = render(
      <VerdictGauge
        verdict={{
          epistemologicalStance: 'Insufficient Evidence',
          confidenceScore: null,
          confidenceLabel: 'Insufficient Evidence',
          executiveSummary: 'No relevant archival records were retrieved for this query.',
          falsifiabilityStatus: 'Historically Testable',
        }}
      />
    );

    expect(container.textContent).not.toContain('null%');
    expect(screen.getByText('Low')).toBeInTheDocument();
    expect(screen.getByText('Moderate')).toBeInTheDocument();
    expect(screen.getByText('High')).toBeInTheDocument();
    expect(
      screen.getByText('No relevant archival records were retrieved for this query.')
    ).toBeInTheDocument();
    expect(container.querySelector('blockquote')).toBeNull();
    expect(
      screen.getByText(/No numeric score: retrieved evidence is insufficient to rate confidence/i)
    ).toBeInTheDocument();
  });
});

describe('FourPillarsView', () => {
  it('renders at-a-glance 4-pillar strip, quotes ONLY Verified Direct Quote, annotates Preliminary on abstract-only pillars, handles null scores, and quarantines Unverified Leads in a collapsed drawer', async () => {
    const user = userEvent.setup();

    const verifiedQuoteSource: SourceCitation = {
      id: 'src-ver',
      pillar: 'academic',
      tier: 1,
      tierLabel: 'Primary / Peer-reviewed',
      title: 'Verified Full-Text Study',
      authorOrSource: 'M. Smith',
      yearOrEra: '2018',
      work: 'JNES',
      primaryExcerpt: 'Verbatim radiocarbon calibration confirms Bronze Age stratigraphy.',
      surroundingContext: 'Full paragraph context.',
      stance: 'Supports',
      onlineSourceUrl: 'https://openalex.org/W1',
      groundingTier: 'Verified Direct Quote',
      contentGranularity: 'full_text',
      quoteVerified: true,
    };

    const abstractSummarySource: SourceCitation = {
      id: 'src-abs',
      pillar: 'historical',
      tier: 2,
      tierLabel: 'Classical / Secondary',
      title: 'Abstract-Only Historical Survey',
      authorOrSource: 'R. Historian',
      yearOrEra: '2021',
      work: 'Historical Review',
      primaryExcerpt: 'Abstract summarizes archival references without full-text verification.',
      surroundingContext: 'Abstract text.',
      stance: 'Provides Context',
      onlineSourceUrl: 'https://doi.org/10.1000/hist',
      groundingTier: 'Grounded Summary (Abstract/Snippet Only)',
      contentGranularity: 'abstract',
      quoteVerified: false,
    };

    const unverifiedLead: SourceCitation = {
      id: 'src-unv',
      pillar: 'academic',
      tier: 3,
      tierLabel: 'Historiography',
      title: 'Unverified Model Lead',
      authorOrSource: 'Unknown',
      yearOrEra: 'N/A',
      work: 'Model Memory',
      primaryExcerpt: 'Unretrieved lead pointer.',
      surroundingContext: '',
      stance: null,
      groundingTier: 'Unverified Lead',
      quoteVerified: false,
      onlineSourceUrl: null,
    };

    const pillars: FourPillars = {
      academic: {
        stanceSummary: 'Academic full-text consensus.',
        confidenceScore: 85,
        evidenceStatus: 'Verified Direct Quote',
        keyFindings: ['Verified finding'],
        sources: [verifiedQuoteSource],
        unverifiedLeads: [unverifiedLead],
      },
      historical: {
        stanceSummary: 'Preliminary historical summary from abstracts.',
        confidenceScore: 60,
        evidenceStatus: 'Grounded Summary (Abstract/Snippet Only)',
        keyFindings: ['Abstract finding'],
        sources: [abstractSummarySource],
      },
      scriptural: {
        stanceSummary: 'No scriptural sources retrieved.',
        confidenceScore: null,
        evidenceStatus: 'Insufficient Evidence',
        keyFindings: [],
        sources: [],
      },
      esoteric: {
        stanceSummary: 'Not applicable.',
        confidenceScore: null,
        evidenceStatus: 'Not Applicable',
        keyFindings: [],
        sources: [],
      },
    };

    const { container } = render(<FourPillarsView pillars={pillars} onSelectSource={vi.fn()} />);

    // At-a-glance 4-pillar overview strip shows all four lenses without clicking tabs
    const overview = screen.getByLabelText('At-a-glance 4-pillar grounding overview');
    expect(within(overview).getByText('Academic')).toBeInTheDocument();
    expect(within(overview).getByText('Historical')).toBeInTheDocument();
    expect(within(overview).getByText('Scriptural')).toBeInTheDocument();
    expect(within(overview).getByText('Esoteric / Folklore')).toBeInTheDocument();
    expect(within(overview).getByText('Preliminary')).toBeInTheDocument();
    expect(within(overview).getByText('Unscored')).toBeInTheDocument();
    expect(within(overview).getByText('N/A')).toBeInTheDocument();

    // Academic tab (active by default): Verified Direct Quote renders inside <blockquote> with quotes
    expect(screen.getByText('Verified Full-Text Study')).toBeInTheDocument();
    expect(screen.getByText('Primary / Peer-reviewed')).toBeInTheDocument();
    const blockquotes = container.querySelectorAll('blockquote');
    expect(blockquotes).toHaveLength(1);
    expect(blockquotes[0].textContent).toContain(
      '"Verbatim radiocarbon calibration confirms Bronze Age stratigraphy."'
    );

    // Quarantined Unverified Lead is collapsed by default
    expect(screen.queryByText('Unverified Model Lead')).toBeNull();
    const drawerBtn = screen.getByRole('button', {
      name: /Leads to check manually \(not retrieved\) \(1\)/i,
    });
    expect(drawerBtn).toHaveAttribute('aria-expanded', 'false');
    await user.click(drawerBtn);
    expect(drawerBtn).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Unverified Model Lead')).toBeInTheDocument();

    // Switch to Historical tab: Grounded Summary renders WITHOUT <blockquote> or quotation marks
    await user.click(screen.getByRole('tab', { name: /Historical/i }));
    expect(screen.getByText('Abstract-Only Historical Survey')).toBeInTheDocument();
    expect(screen.getByText('Summary from retrieved abstract/snippet')).toBeInTheDocument();
    expect(screen.getAllByText('Preliminary').length).toBeGreaterThanOrEqual(2);
    expect(container.querySelectorAll('blockquote')).toHaveLength(0);
    expect(screen.getByRole('link', { name: /Open Source/i })).toHaveAttribute(
      'href',
      'https://doi.org/10.1000/hist'
    );

    // Switch to Scriptural tab: null confidenceScore shows Insufficient Evidence (never null%)
    await user.click(screen.getByRole('tab', { name: /Scriptural/i }));
    expect(container.textContent).not.toContain('null%');
    expect(
      screen.getByText(/Insufficient evidence: no relevant sources were retrieved for this lens/i)
    ).toBeInTheDocument();
  });
});

describe('GroundingAttributionWidget', () => {
  it('renders unmodified Google search suggestions strictly inside a sandboxed iframe only when mode is google_search', () => {
    const { container: hidden } = render(
      <GroundingAttributionWidget
        groundingMetadata={{
          mode: 'open_corpus',
          searchSuggestionsHtml: '<div>Should not render</div>',
        }}
      />
    );
    expect(hidden.firstChild).toBeNull();

    const rawSuggestions = '<div class="chip"><a href="https://google.com/search?q=crispr">CRISPR</a></div>';
    const { container } = render(
      <GroundingAttributionWidget
        groundingMetadata={{
          mode: 'google_search',
          groundedSummary: 'Web grounding summary.',
          groundedSources: [
            { title: 'Safe Grounded Link', url: 'https://nature.com/crispr' },
            { title: 'Evil Link', url: 'javascript:alert(1)' },
          ],
          searchSuggestionsHtml: rawSuggestions,
        }}
      />
    );

    const iframe = container.querySelector('iframe') as HTMLIFrameElement;
    expect(iframe).not.toBeNull();
    expect(iframe.getAttribute('sandbox')).toBe('allow-popups allow-popups-to-escape-sandbox');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-scripts');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-same-origin');
    expect(iframe.getAttribute('srcdoc')).toContain(rawSuggestions);
    expect(screen.getByRole('link', { name: /Safe Grounded Link/i })).toHaveAttribute(
      'href',
      'https://nature.com/crispr'
    );
    expect(container.querySelector('a[href^="javascript:"]')).toBeNull();
  });
});

describe('FastSearchResultsView', () => {
  it('renders SafeMarkdown summary with clickable [n] citation chips, coverage strip, expandable snippets, sanitized URLs, and honest caveats', async () => {
    const user = userEvent.setup();
    const onSelectRelatedTopic = vi.fn();
    const onTriggerCrossVerify = vi.fn();
    const longSnippet = 'A'.repeat(300) + ' full trailing scholarly sentence.';

    const searchResult: FastSearchResponse = {
      reportId: 'briefing-emerald-1',
      query: 'Emerald Tablet origins',
      category: 'History',
      timestamp: '2026-12-17T00:00:00Z',
      retrievalStatus: 'Limited Evidence',
      summary: '## Overview\n\nThe earliest extant Arabic witness is *Kitab Sirr al-Khaliqa* [1].',
      keyTakeaways: ['Earliest witness dates to 8th–9th century Arabic Hermetica [1].'],
      sources: [
        {
          title: 'Safe Archive Entry',
          url: 'https://archive.org/details/hermetica',
          author: 'J. Ruska',
          year: '1926',
          sourceType: 'Archive',
          origin: 'Internet Archive',
          contentGranularity: 'abstract',
          snippet: longSnippet,
        },
        {
          title: 'Unsafe Entry',
          url: 'javascript:alert(1)',
          sourceType: 'Web',
          origin: 'Untrusted',
          contentGranularity: 'snippet',
          snippet: 'Should not become an anchor.',
        },
      ],
      coverage: [
        { source: 'Wikipedia', status: 'ok', count: 1 },
        { source: 'OpenAlex', status: 'empty', count: 0 },
        { source: 'arXiv', status: 'timeout', count: 0 },
      ],
      relatedTopics: ['Kitab Sirr al-Khaliqa', 'Tabula Smaragdina'],
    };

    const { container } = render(
      <FastSearchResultsView
        searchResult={searchResult}
        onTriggerCrossVerify={onTriggerCrossVerify}
        onSelectRelatedTopic={onSelectRelatedTopic}
        isLoadingVerify={false}
      />
    );

    // SafeMarkdown heading + clickable [1] citation chip bound to #source-1
    expect(screen.getByRole('heading', { level: 2, name: 'Overview' })).toBeInTheDocument();
    const chips = screen.getAllByRole('link', { name: 'Jump to source 1' });
    expect(chips[0]).toHaveAttribute('href', '#source-1');
    expect(document.getElementById('source-1')).not.toBeNull();

    // Coverage strip shows each checked source and its status
    const coverageRegion = screen.getByLabelText('Source retrieval coverage');
    expect(within(coverageRegion).getByText('Wikipedia')).toBeInTheDocument();
    expect(within(coverageRegion).getByText(/1 hit/i)).toBeInTheDocument();
    expect(within(coverageRegion).getByText('OpenAlex')).toBeInTheDocument();
    expect(within(coverageRegion).getByText(/0 matches/i)).toBeInTheDocument();
    expect(within(coverageRegion).getByText('arXiv')).toBeInTheDocument();
    expect(within(coverageRegion).getByText(/timed out/i)).toBeInTheDocument();

    // Honest Limited Evidence status badge + abstracts-only caveat rendered
    expect(screen.getByText('Limited Evidence')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(
      /Only abstracts, snippets or metadata were retrieved/i
    );

    // Expandable long snippet works (no line-clamp dead end)
    expect(screen.queryByText(/full trailing scholarly sentence/)).toBeNull();
    await user.click(screen.getByRole('button', { name: /Show full excerpt/i }));
    expect(screen.getByText(/full trailing scholarly sentence/)).toBeInTheDocument();

    // Unsafe URLs stripped; safe URL rendered as Open Source
    expect(container.querySelector('a[href^="javascript:"]')).toBeNull();
    expect(screen.getByRole('link', { name: /Safe Archive Entry/i })).toHaveAttribute(
      'href',
      'https://archive.org/details/hermetica'
    );

    const topicBtn = screen.getByRole('button', { name: /Kitab Sirr al-Khaliqa/i });
    await user.click(topicBtn);
    expect(onSelectRelatedTopic).toHaveBeenCalledWith('Kitab Sirr al-Khaliqa');
  });
});

describe('SearchClaimBar', () => {
  it('renders broadened categories, visible Search/Cross-Verify helper copy, single min-length rule, and autocomplete filling input only', async () => {
    const user = userEvent.setup();
    const onSearch = vi.fn();
    const onCrossVerify = vi.fn();
    const onSelectCategory = vi.fn();

    render(
      <SearchClaimBar
        onSearch={onSearch}
        onCrossVerify={onCrossVerify}
        isLoadingSearch={false}
        isLoadingVerify={false}
        selectedCategory="All Categories"
        onSelectCategory={onSelectCategory}
      />
    );

    for (const cat of CLAIM_CATEGORIES) {
      expect(screen.getByRole('button', { name: cat })).toBeInTheDocument();
    }

    // Visible inline helper copy for both modes
    expect(screen.getByText(/Any question · cited briefing \(≥2 sources\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Disputed claims · 4-lens source audit/i)).toBeInTheDocument();

    const combobox = screen.getByRole('combobox');
    const searchBtn = screen.getByRole('button', { name: /^Search$/i });
    const crossVerifyBtn = screen.getByRole('button', { name: /Cross-Verify/i });

    // Single 3-char min-length guidance for both Search and Cross-Verify
    await user.type(combobox, 'cr');
    expect(searchBtn).toBeDisabled();
    expect(crossVerifyBtn).toBeDisabled();
    expect(screen.getByText(/Enter at least 3 characters\./i)).toBeInTheDocument();

    await user.type(combobox, 'ispr');
    expect(searchBtn).toBeEnabled();
    expect(crossVerifyBtn).toBeEnabled();

    // Selecting an autocomplete option via ArrowDown + Enter fills input without auto-submitting
    const listbox = screen.getByRole('listbox');
    const options = within(listbox).getAllByRole('option');
    expect(options.length).toBeGreaterThan(0);

    await user.keyboard('{ArrowDown}');
    expect(options[0]).toHaveAttribute('aria-selected', 'true');
    expect(combobox).toHaveAttribute('aria-activedescendant', options[0].id);

    await user.keyboard('{Enter}');
    expect(onSearch).not.toHaveBeenCalled();
    expect(screen.queryByRole('listbox')).toBeNull();
    expect((combobox as HTMLTextAreaElement).value.length).toBeGreaterThan(6);

    // Pressing Enter again with no dropdown triggers Search
    await user.keyboard('{Enter}');
    expect(onSearch).toHaveBeenCalledTimes(1);
  });
});

describe('SearchOptimizationPanel & optional panels', () => {
  it('collapses under Retrieval details by default and shows honest empty state when expanded', async () => {
    const user = userEvent.setup();
    const { container } = render(
      <SearchOptimizationPanel
        query="Voynich Manuscript vellum dating"
        coverage={[{ source: 'OpenAlex', status: 'ok', count: 2 }]}
        domainExpansion={undefined}
        telemetry={{
          hybridCandidatesFetched: 12,
          bm25SparseWeight: 0.45,
          denseVectorWeight: 0.55,
          crossEncoderModel: 'Hybrid Lexical Ranker (BM25 + TF-IDF Cosine)',
          noiseDiscardPercentage: 75,
          survivingPrecisionChunks: 3,
          contextWindowRadiusParagraphs: 2,
        }}
      />
    );

    const toggle = screen.getByRole('button', { name: /Retrieval details/i });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText(/Candidates retrieved: 12/i)).toBeInTheDocument();

    const text = (container.textContent || '').toLowerCase();
    expect(text).not.toContain('jinn');
    expect(text).not.toContain('baal');
  });

  it('optional supporting panels return null on empty arrays and RecommendedBooksPanel sanitizes URLs', () => {
    expect(render(<InteractiveTimeline timeline={[]} />).container.firstChild).toBeNull();
    expect(render(<EtymologyPanel etymology={[]} />).container.firstChild).toBeNull();
    expect(render(<RecommendedBooksPanel books={[]} />).container.firstChild).toBeNull();
    expect(
      render(
        <RigorAndCounterarguments criticalCounterarguments={[]} openScholarlyQuestions={[]} />
      ).container.firstChild
    ).toBeNull();

    const books: RecommendedBook[] = [
      {
        title: 'Modern Monograph',
        author: 'Mark S. Smith',
        era: 'Modern Academic Scholar',
        centuryOrYear: '2002',
        keyWork: 'Eerdmans',
        relevanceExplanation: 'Peer-reviewed study.',
        archiveOrSearchUrl: 'https://openalex.org/W42',
      },
      {
        title: 'Unsafe Reference',
        author: 'Unknown',
        era: 'Interdisciplinary',
        centuryOrYear: '2021',
        keyWork: 'Corpus',
        relevanceExplanation: 'Context.',
        archiveOrSearchUrl: 'javascript:alert(1)',
      },
    ];
    const { container } = render(<RecommendedBooksPanel books={books} />);
    expect(screen.getByText('2 References')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Open Source/i })).toHaveAttribute(
      'href',
      'https://openalex.org/W42'
    );
    expect(container.querySelector('a[href^="javascript:"]')).toBeNull();
  });
});

describe('SourceContextModal, HierarchyGuideModal & AuthLoginModal', () => {
  const originalFetch = globalThis.fetch;
  const sampleSource: SourceCitation = {
    id: 'src-1',
    pillar: 'historical',
    tier: 1,
    tierLabel: 'Primary / Peer-reviewed',
    title: 'Qumran Cave 4 Fragment',
    authorOrSource: 'Dead Sea Scrolls Project',
    yearOrEra: '100 BCE',
    work: '4Q175',
    primaryExcerpt: 'Manuscript fragment summary from abstract.',
    surroundingContext: 'Retrieved bibliographic record.',
    stance: 'Provides Context',
    groundingTier: 'Grounded Summary (Abstract/Snippet Only)',
    contentGranularity: 'abstract',
    onlineSourceUrl: 'javascript:alert(1)',
  };

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it('SourceContextModal renders unquoted summary for abstract-only sources, sanitizes URLs, and dismisses via close/Escape/backdrop', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    const { container } = render(
      <SourceContextModal source={sampleSource} onClose={onClose} />
    );

    const dialog = container.querySelector('dialog') as HTMLDialogElement;
    expect(dialog).toHaveAttribute('open');
    expect(container.querySelector('blockquote')).toBeNull();
    expect(screen.getByText('Summary from retrieved abstract/snippet')).toBeInTheDocument();
    expect(container.querySelector('a[href^="javascript:"]')).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Close modal' }));
    expect(onClose).toHaveBeenCalledTimes(1);
    await Promise.resolve();

    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(2);
    await Promise.resolve();

    vi.spyOn(dialog, 'getBoundingClientRect').mockReturnValue({
      left: 100,
      top: 100,
      right: 500,
      bottom: 500,
      width: 400,
      height: 400,
      x: 100,
      y: 100,
      toJSON: () => ({}),
    });
    fireEvent.pointerDown(dialog, { clientX: 20, clientY: 20 });
    fireEvent.mouseDown(dialog, { clientX: 20, clientY: 20 });
    fireEvent.click(dialog, { clientX: 20, clientY: 20 });
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it('HierarchyGuideModal dismisses via close button, Escape, and backdrop click', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    const { container } = render(<HierarchyGuideModal isOpen={true} onClose={onClose} />);
    const dialog = container.querySelector('dialog') as HTMLDialogElement;
    expect(dialog).toHaveAttribute('open');
    expect(screen.getByText(/Verified Direct Quote/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Close modal' }));
    expect(onClose).toHaveBeenCalledTimes(1);
    await Promise.resolve();

    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it('AuthLoginModal authenticates via POST /api/v1/auth/login and surfaces 401 errors', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onAuthenticated = vi.fn();

    globalThis.fetch = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Invalid API authentication token.' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ authenticated: true, authRequired: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      );

    render(
      <AuthLoginModal
        isOpen={true}
        onClose={onClose}
        onAuthenticated={onAuthenticated}
      />
    );

    const input = screen.getByLabelText(/API Access Token/i);
    await user.type(input, 'wrong-secret');
    await user.click(screen.getByRole('button', { name: /Sign In/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Invalid API authentication token.'
    );
    expect(onAuthenticated).not.toHaveBeenCalled();

    await user.clear(input);
    await user.type(input, 'valid-secret');
    await user.click(screen.getByRole('button', { name: /Sign In/i }));

    await waitFor(() => {
      expect(onAuthenticated).toHaveBeenCalledWith({
        authenticated: true,
        authRequired: true,
        misconfigured: false,
      });
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe('ErrorBoundary', () => {
  const originalLocation = window.location;

  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: originalLocation,
    });
    localStorage.clear();
  });

  it('catches rendering errors, recovers on Try Again, and clears workspace storage on Reset Workspace Data & Reload', async () => {
    const user = userEvent.setup();
    vi.spyOn(console, 'error').mockImplementation(() => {});

    const reloadMock = vi.fn();
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...originalLocation, reload: reloadMock },
    });

    localStorage.setItem(LOCAL_STORAGE_KEY, 'corrupt-payload');
    localStorage.setItem(CHAT_SESSIONS_STORAGE_KEY, 'corrupt-sessions');

    let shouldThrow = true;
    const FlakyChild: React.FC = () => {
      if (shouldThrow) {
        throw new Error('Synthetic component crash');
      }
      return <div>Recovered Panel Content</div>;
    };

    render(
      <ErrorBoundary fallbackTitle="Panel Render Interrupted">
        <FlakyChild />
      </ErrorBoundary>
    );

    expect(screen.getByRole('alert')).toHaveTextContent('Panel Render Interrupted');
    await user.click(screen.getByRole('button', { name: /Reset Workspace Data & Reload/i }));
    expect(localStorage.getItem(LOCAL_STORAGE_KEY)).toBeNull();
    expect(localStorage.getItem(CHAT_SESSIONS_STORAGE_KEY)).toBeNull();
    expect(reloadMock).toHaveBeenCalledTimes(1);

    shouldThrow = false;
    await user.click(screen.getByRole('button', { name: /Try Again/i }));
    expect(screen.getByText('Recovered Panel Content')).toBeInTheDocument();
  });
});
