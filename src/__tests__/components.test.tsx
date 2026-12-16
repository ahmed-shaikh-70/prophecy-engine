import React, { useState } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { PreferenceWeightSliders } from '../components/PreferenceWeightSliders';
import { RecommendedBooksPanel } from '../components/RecommendedBooksPanel';
import { SearchOptimizationPanel } from '../components/SearchOptimizationPanel';
import { FastSearchResultsView } from '../components/FastSearchResultsView';
import { SearchClaimBar } from '../components/SearchClaimBar';
import { SourceContextModal } from '../components/SourceContextModal';
import { HierarchyGuideModal } from '../components/HierarchyGuideModal';
import { ErrorBoundary } from '../components/ErrorBoundary';
import { AuthLoginModal } from '../components/AuthLoginModal';
import { FourPillarsView } from '../components/FourPillarsView';
import { CHAT_SESSIONS_STORAGE_KEY, LOCAL_STORAGE_KEY } from '../utils/storageValidation';
import type {
  ClaimCategory,
  DomainWeights,
  FastSearchResponse,
  FourPillars,
  RecommendedBook,
  SourceCitation,
  VerifyMythLiveResult,
} from '../types/prophecy';

function makePillars(scores: {
  academic: number;
  historical: number;
  scriptural: number;
  esoteric: number;
}): FourPillars {
  const build = (pillar: 'academic' | 'historical' | 'scriptural' | 'esoteric', score: number) => ({
    stanceSummary: `${pillar} summary`,
    confidenceScore: score,
    evidenceStatus: 'Verified',
    keyFindings: ['Finding'],
    sources: [],
  });
  return {
    academic: build('academic', scores.academic),
    historical: build('historical', scores.historical),
    scriptural: build('scriptural', scores.scriptural),
    esoteric: build('esoteric', scores.esoteric),
  };
}

describe('PreferenceWeightSliders', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it('shows unmutated domain scores pre-sync, updates provenance, and preserves live NLI result when dragging sliders', async () => {
    const user = userEvent.setup();
    const pillars = makePillars({
      esoteric: 40,
      scriptural: 60,
      historical: 80,
      academic: 100,
    });

    const livePayload: VerifyMythLiveResult = {
      engine: 'prophecy-engine-v2.0-nli',
      evaluation: {
        status: 'Verified',
        provenance_factor: 1.0,
        preference_match_score: 70,
        domain_scores: {
          occult_history: 20,
          scriptural_concept: 60,
          ancient_archaeology: 80,
          scientific_myth: 100,
        },
      },
      evidence: {
        occult_history: {
          status: 'Verified',
          sources_found: 1,
          top_sources: [
            {
              title: 'Grimoire Tradition Note',
              url: 'https://example.org/grimoire',
              origin: 'OpenAlex',
              stance: 'NUANCED',
              stance_confidence: 0.78,
              evidence_quote: 'Medieval compendium reference.',
              quote_verified: true,
            },
          ],
        },
        scriptural_concept: { status: 'Verified', sources_found: 0, top_sources: [] },
        ancient_archaeology: { status: 'Verified', sources_found: 0, top_sources: [] },
        scientific_myth: { status: 'Verified', sources_found: 0, top_sources: [] },
      },
    };

    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify(livePayload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    globalThis.fetch = fetchMock;

    const Harness: React.FC = () => {
      const [weights, setWeights] = useState<DomainWeights>({
        occult_history: 20,
        scriptural_concept: 50,
        ancient_archaeology: 80,
        scientific_myth: 90,
      });
      return (
        <PreferenceWeightSliders
          activeQuery="Ugaritic storm deity tablets"
          pillars={pillars}
          weights={weights}
          onChangeWeights={setWeights}
        />
      );
    };

    render(<Harness />);

    const scoreLabels = screen.getAllByText('Dossier Evidence Score');
    expect(scoreLabels).toHaveLength(4);
    expect(scoreLabels[0].parentElement).toHaveTextContent('40%');
    expect(scoreLabels[1].parentElement).toHaveTextContent('60%');
    expect(scoreLabels[2].parentElement).toHaveTextContent('80%');
    expect(scoreLabels[3].parentElement).toHaveTextContent('100%');

    const provenanceSelect = screen.getByLabelText(/Provenance Type/i) as HTMLSelectElement;
    expect(provenanceSelect.value).toBe('scholarly');
    await user.selectOptions(provenanceSelect, 'primary_source');
    expect(provenanceSelect.value).toBe('primary_source');

    await user.click(screen.getByRole('button', { name: /Sync Live Scores/i }));
    await waitFor(() => {
      expect(screen.getByText(/Live NLI Stance Verification Across 4 Domains/i)).toBeInTheDocument();
    });

    const requestBody = JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body));
    expect(requestBody.provenance_type).toBe('primary_source');

    const occultSlider = screen.getByLabelText('Occult History') as HTMLInputElement;
    fireEvent.change(occultSlider, { target: { value: '100' } });

    expect(screen.getByText(/Live NLI Stance Verification Across 4 Domains/i)).toBeInTheDocument();
    expect(screen.getAllByText('NLI Domain Score')).toHaveLength(4);
    expect(screen.getByText('64%')).toBeInTheDocument();
  });

  it('supports uncontrolled internal slider state cleanly without breaking when dragged', () => {
    const pillars = makePillars({ academic: 90, historical: 70, scriptural: 50, esoteric: 30 });
    render(<PreferenceWeightSliders activeQuery="Uncontrolled slider check" pillars={pillars} />);

    const occultSlider = screen.getByLabelText('Occult History') as HTMLInputElement;
    const sciSlider = screen.getByLabelText('Scientific Myth') as HTMLInputElement;
    fireEvent.change(occultSlider, { target: { value: '95' } });
    fireEvent.change(sciSlider, { target: { value: '15' } });

    expect(occultSlider.value).toBe('95');
    expect(sciSlider.value).toBe('15');
  });

  it('surfaces FastAPI 429 error key when detail is absent', async () => {
    const user = userEvent.setup();
    const pillars = makePillars({ academic: 70, historical: 70, scriptural: 70, esoteric: 70 });

    globalThis.fetch = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ error: 'Rate limit exceeded: 10 per 1 minute' }), {
        status: 429,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    render(
      <PreferenceWeightSliders
        activeQuery="Test rate limit claim"
        pillars={pillars}
        weights={{
          occult_history: 50,
          scriptural_concept: 50,
          ancient_archaeology: 50,
          scientific_myth: 50,
        }}
        onChangeWeights={vi.fn()}
      />
    );

    await user.click(screen.getByRole('button', { name: /Sync Live Scores/i }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Rate limit exceeded: 10 per 1 minute');
  });
});

describe('FourPillarsView', () => {
  it('separates verified sources from unverifiedLeads without labeling unverified leads as verified', () => {
    const verifiedSource: SourceCitation = {
      id: 'src-ver',
      pillar: 'academic',
      tier: 1,
      tierLabel: 'Tier 1: Peer-Reviewed',
      title: 'Verified Epigraphic Paper',
      authorOrSource: 'M. Smith',
      yearOrEra: '2018',
      work: 'JNES',
      primaryExcerpt: 'Stratigraphic confirmation.',
      surroundingContext: 'Full paragraph context.',
      stance: 'Supports',
      onlineSourceUrl: 'https://openalex.org/W1',
      verificationStatus: 'Verified Retrieved',
      quoteVerified: true,
    };
    const unverifiedLead: SourceCitation = {
      id: 'src-unv',
      pillar: 'academic',
      tier: 2,
      tierLabel: 'Tier 2: Secondary',
      title: 'Unverified Model Lead',
      authorOrSource: 'Unknown',
      yearOrEra: 'N/A',
      work: 'Model Memory',
      primaryExcerpt: 'Unverified assertion.',
      surroundingContext: 'Context.',
      stance: 'Provides Context',
      verificationStatus: 'Unverified Lead',
      quoteVerified: false,
    };

    const pillars: FourPillars = {
      academic: {
        stanceSummary: 'Academic summary',
        confidenceScore: 85,
        evidenceStatus: 'Verified',
        keyFindings: ['Verified finding'],
        sources: [verifiedSource],
        unverifiedLeads: [unverifiedLead],
      },
      historical: { stanceSummary: 'H', confidenceScore: 50, evidenceStatus: 'N/A', keyFindings: [], sources: [] },
      scriptural: { stanceSummary: 'S', confidenceScore: 50, evidenceStatus: 'N/A', keyFindings: [], sources: [] },
      esoteric: { stanceSummary: 'E', confidenceScore: 50, evidenceStatus: 'N/A', keyFindings: [], sources: [] },
    };

    render(<FourPillarsView pillars={pillars} onSelectSource={vi.fn()} />);

    expect(screen.getByText('Verified Epigraphic Paper')).toBeInTheDocument();
    expect(screen.getByText('Verified Retrieved')).toBeInTheDocument();
    expect(screen.getByText(/Unverified Leads \/ Outside Retrieved Corpus/i)).toBeInTheDocument();
    expect(screen.getByText('Unverified Model Lead')).toBeInTheDocument();
  });
});

describe('RecommendedBooksPanel', () => {
  it('renders books with variant era labels without dropping items and sanitizes URLs', () => {
    const books: RecommendedBook[] = [
      {
        title: 'Classical Commentary Book',
        author: 'Al-Tabari',
        era: 'Early Classical Scholar',
        centuryOrYear: '915 CE',
        keyWork: 'Tarikh al-Tabari',
        relevanceExplanation: 'Classical historiographical compilation.',
        archiveOrSearchUrl: 'https://archive.org/details/tabari',
      },
      {
        title: 'Modern Monograph',
        author: 'Mark S. Smith',
        era: 'Modern Academic Scholar',
        centuryOrYear: '2002',
        keyWork: 'Early History of God',
        relevanceExplanation: 'Modern Ugaritic analysis.',
        archiveOrSearchUrl: 'https://scholar.google.com/scholar?q=ugarit',
      },
      {
        title: 'Medieval Corpus Variant',
        author: 'Ibn Khaldun',
        era: 'Medieval North African Historian',
        centuryOrYear: '1377 CE',
        keyWork: 'Muqaddimah',
        relevanceExplanation: 'Historical sociology perspective.',
      },
      {
        title: 'Interdisciplinary Survey',
        author: 'E. Researcher',
        era: '21st-Century Epigrapher',
        centuryOrYear: '2021',
        keyWork: 'Corpus Inscriptionum',
        relevanceExplanation: 'Cross-regional epigraphic evidence.',
        archiveOrSearchUrl: 'javascript:alert(1)',
      },
    ];

    const { container } = render(<RecommendedBooksPanel books={books} />);
    expect(screen.getByText('4 Curated References')).toBeInTheDocument();
    expect(screen.getByText('Classical Commentary Book')).toBeInTheDocument();
    expect(screen.getByText('Modern Monograph')).toBeInTheDocument();
    expect(screen.getByText('Medieval Corpus Variant')).toBeInTheDocument();
    expect(screen.getByText('Additional Scholarly References')).toBeInTheDocument();
    expect(screen.getByText('Interdisciplinary Survey')).toBeInTheDocument();
    expect(container.querySelector('a[href^="javascript:"]')).toBeNull();
  });
});

describe('SearchOptimizationPanel', () => {
  it('shows honest empty state with zero fabricated Jinn/Baal tags when domainExpansion is missing', () => {
    const { container } = render(
      <SearchOptimizationPanel
        query="Voynich Manuscript vellum dating"
        domainExpansion={undefined}
        telemetry={{
          isCuratedArchive: false,
          hybridCandidatesFetched: 12,
          bm25SparseWeight: 0.45,
          denseVectorWeight: 0.55,
          crossEncoderModel: 'NumPy TF-IDF + BM25 Hybrid',
          noiseDiscardPercentage: 75,
          survivingPrecisionChunks: 3,
          contextWindowRadiusParagraphs: 2,
        }}
      />
    );

    expect(
      screen.getByText('No cross-linguistic query expansion telemetry was recorded for this dossier.')
    ).toBeInTheDocument();
    const text = (container.textContent || '').toLowerCase();
    expect(text).not.toContain('jinn');
    expect(text).not.toContain('baal');
    expect(text).not.toContain('enuma elish');
    expect(text).not.toContain('bm 38283');
  });
});

describe('FastSearchResultsView', () => {
  it('renders clickable relatedTopics and strips unsafe URLs', async () => {
    const user = userEvent.setup();
    const onSelectRelatedTopic = vi.fn();
    const onTriggerCrossVerify = vi.fn();

    const searchResult: FastSearchResponse = {
      query: 'Emerald Tablet origins',
      category: 'Occult History',
      timestamp: '2026-12-16T00:00:00Z',
      retrievalStatus: 'Verified',
      summary: 'Brief summary of Arabic Hermetica.',
      keyTakeaways: ['Earliest extant witness in Kitab Sirr al-Khaliqa'],
      googleResults: [
        {
          title: 'Safe Archive Entry',
          url: 'https://archive.org/details/hermetica',
          snippet: 'Archival digest.',
          sourceName: 'Internet Archive',
        },
        {
          title: 'Unsafe Entry',
          url: 'javascript:alert(1)',
          snippet: 'Should not become an anchor.',
          sourceName: 'Untrusted',
        },
      ],
      recommendedSources: [],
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
  const allSevenCategories: ClaimCategory[] = [
    'All Categories',
    'Occult History',
    'Scriptural Concept',
    'Ancient Archaeology',
    'Scientific Myth',
    'Metaphysical Claim',
    'Comparative Religion',
  ];

  it('enforces >= 3 chars for Cross-Verify, renders all 7 categories, and supports combobox keyboard nav', async () => {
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
        selectedCategory="Occult History"
        onSelectCategory={onSelectCategory}
      />
    );

    for (const cat of allSevenCategories) {
      expect(screen.getByRole('button', { name: cat })).toBeInTheDocument();
    }

    const combobox = screen.getByRole('combobox');
    const searchBtn = screen.getByRole('button', { name: /^Search$/i });
    const crossVerifyBtn = screen.getByRole('button', { name: /Cross-Verify/i });

    await user.type(combobox, 'ba');
    expect(searchBtn).toBeEnabled();
    expect(crossVerifyBtn).toBeDisabled();
    expect(screen.getByText(/Cross-Verify requires at least 3 characters/i)).toBeInTheDocument();

    await user.type(combobox, 'al');
    expect(crossVerifyBtn).toBeEnabled();

    const listbox = screen.getByRole('listbox');
    const options = within(listbox).getAllByRole('option');
    expect(options.length).toBeGreaterThan(0);

    await user.keyboard('{ArrowDown}');
    expect(options[0]).toHaveAttribute('aria-selected', 'true');
    expect(combobox).toHaveAttribute('aria-activedescendant', options[0].id);

    await user.keyboard('{Enter}');
    expect(onSearch).toHaveBeenCalledTimes(1);

    combobox.blur();
    await user.click(combobox);
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('listbox')).toBeNull();
  });
});

describe('SourceContextModal, HierarchyGuideModal & AuthLoginModal', () => {
  const originalFetch = globalThis.fetch;
  const sampleSource: SourceCitation = {
    id: 'src-1',
    pillar: 'historical',
    tier: 1,
    tierLabel: 'Tier 1: Primary Manuscript',
    title: 'Ugaritic Baal Tablet KTU 1.3',
    authorOrSource: 'Ancient Ugaritic Scribe',
    yearOrEra: '1300 BCE',
    work: 'Baal Cycle',
    primaryExcerpt: 'Cloud-rider Baal confronts Yam.',
    surroundingContext: 'Ras Shamra clay tablet stratigraphy.',
    stance: 'Provides Context',
    onlineSourceUrl: 'javascript:alert(1)',
  };

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it('SourceContextModal dismisses via close button, Escape, and backdrop click and sanitizes URLs', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    const { container } = render(
      <SourceContextModal source={sampleSource} onClose={onClose} />
    );

    const dialog = container.querySelector('dialog') as HTMLDialogElement;
    expect(dialog).toHaveAttribute('open');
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
    fireEvent.pointerDown(dialog, { clientX: 10, clientY: 10 });
    fireEvent.mouseDown(dialog, { clientX: 10, clientY: 10 });
    fireEvent.click(dialog, { clientX: 10, clientY: 10 });
    expect(onClose).toHaveBeenCalledTimes(3);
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
    expect(screen.getByText('Synthetic component crash')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Reload App/i })).toBeInTheDocument();

    const resetBtn = screen.getByRole('button', {
      name: /Reset Workspace Data & Reload/i,
    });
    await user.click(resetBtn);
    expect(localStorage.getItem(LOCAL_STORAGE_KEY)).toBeNull();
    expect(localStorage.getItem(CHAT_SESSIONS_STORAGE_KEY)).toBeNull();
    expect(reloadMock).toHaveBeenCalledTimes(1);

    // Try Again recovery
    shouldThrow = false;
    await user.click(screen.getByRole('button', { name: /Try Again/i }));
    expect(screen.getByText('Recovered Panel Content')).toBeInTheDocument();
  });
});
