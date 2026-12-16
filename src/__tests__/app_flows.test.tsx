import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App';
import type { ChatSession, FastSearchResponse, ProphecyReport } from '../types/prophecy';

function makeMinimalReport(id: string, query: string): ProphecyReport {
  const emptyPillar = (pillar: 'academic' | 'historical' | 'scriptural' | 'esoteric') => ({
    stanceSummary: `${pillar} summary`,
    confidenceScore: 75,
    evidenceStatus: 'Verified',
    keyFindings: [`Key finding for ${query}`],
    sources: [
      {
        id: `src-${id}-${pillar}`,
        pillar,
        tier: 1 as const,
        tierLabel: 'Tier 1: Peer-Reviewed',
        title: `${query} ${pillar} witness`,
        authorOrSource: 'Archive Scholar',
        yearOrEra: '2020',
        work: 'Epigraphic Corpus',
        primaryExcerpt: `Excerpt for ${query}`,
        surroundingContext: 'Surrounding context',
        stance: 'Supports' as const,
        onlineSourceUrl: `https://example.org/${id}/${pillar}`,
      },
    ],
  });

  return {
    id,
    query,
    category: 'Occult History',
    entityType: 'Manuscript / Artifact',
    quickKnowledgeSummary: `Summary for ${query}`,
    timestamp: '2026-12-16T00:00:00Z',
    verdict: {
      epistemologicalStance: 'Syncretic Origin',
      confidenceScore: 76,
      confidenceLabel: 'High',
      executiveSummary: `Executive summary for ${query}`,
      falsifiabilityStatus: 'Historically Testable',
      strictHierarchyAudit: 'Primary manuscripts govern.',
      syncretismRootSummary: 'Cross-cultural origin.',
    },
    pillars: {
      academic: emptyPillar('academic'),
      historical: emptyPillar('historical'),
      scriptural: emptyPillar('scriptural'),
      esoteric: emptyPillar('esoteric'),
    },
    timeline: [],
    physicalManuscriptLocations: [],
    etymologyAndLinguisticRoots: [
      {
        rootTerm: 'hermes',
        language: 'Greek',
        literalMeaning: 'Herald / boundary stone',
        historicalDrift: 'Hellenistic syncretism',
      },
    ],
    criticalCounterarguments: ['Debated provenance.'],
    openScholarlyQuestions: ['Earliest stratum date?'],
  };
}

function makeUiStreamResponse(
  text: string,
  sources: { sourceId: string; url: string; title?: string }[] = []
): Response {
  const chunks = [
    { type: 'start', messageId: `msg-${Math.random().toString(36).slice(2, 8)}` },
    { type: 'text-start', id: 'txt-1' },
    { type: 'text-delta', id: 'txt-1', delta: text },
    { type: 'text-end', id: 'txt-1' },
    ...sources.map((s) => ({ type: 'source-url', ...s })),
    { type: 'finish', finishReason: 'stop' },
  ];
  const sseBody =
    chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join('') + 'data: [DONE]\n\n';
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(sseBody));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: {
      'Content-Type': 'text/event-stream; charset=utf-8',
      'x-vercel-ai-ui-message-stream': 'v1',
    },
  });
}

function makeAuthSessionResponse(
  authenticated = false,
  authRequired = false
): Response {
  return new Response(
    JSON.stringify({ authenticated, authRequired, misconfigured: false }),
    { status: 200, headers: { 'Content-Type': 'application/json' } }
  );
}

describe('App integration flows', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    localStorage.clear();
  });

  it('streams AI SDK UI Message Stream v1 chat, aborts in-flight fetch on thread switch, and sends selected session bound context', async () => {
    const user = userEvent.setup();
    const alphaReport = makeMinimalReport('report-alpha', 'Alpha Codex Investigation');
    localStorage.setItem('prophecy_engine_history_v1', JSON.stringify([alphaReport]));

    const sessions: ChatSession[] = [
      {
        id: 'sess-alpha',
        reportId: 'report-alpha',
        title: 'Alpha Codex Thread',
        topic: 'Alpha Codex Investigation',
        category: 'Occult History',
        contextSummary: 'Alpha executive summary',
        verifiedCitations: [
          {
            id: 'cit-alpha',
            title: 'Alpha Primary Witness',
            url: 'https://example.org/alpha-witness',
          },
        ],
        createdAt: '2026-12-16T00:00:00Z',
        updatedAt: '2026-12-16T00:00:00Z',
        messages: [],
      },
      {
        id: 'sess-beta',
        reportId: 'report-beta',
        title: 'Beta Tablet Thread',
        topic: 'Beta Tablet Investigation',
        category: 'Ancient Archaeology',
        contextSummary: 'Beta bound executive summary',
        verifiedCitations: [
          {
            id: 'cit-beta',
            title: 'Beta Cuneiform Witness',
            url: 'https://example.org/beta-witness',
            sourcePlatform: 'OpenAlex',
          },
        ],
        createdAt: '2026-12-16T00:01:00Z',
        updatedAt: '2026-12-16T00:01:00Z',
        messages: [],
      },
    ];
    localStorage.setItem('prophecy_engine_chat_sessions_v1', JSON.stringify(sessions));

    let firstSignal: AbortSignal | undefined;
    const sentPayloads: Record<string, unknown>[] = [];
    let chatCallCount = 0;

    globalThis.fetch = vi.fn<typeof fetch>((input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/auth/session')) {
        return Promise.resolve(makeAuthSessionResponse());
      }
      if (url.includes('/api/v1/chat')) {
        chatCallCount += 1;
        if (init?.body) {
          sentPayloads.push(JSON.parse(String(init.body)));
        }
        if (chatCallCount === 1) {
          firstSignal = init?.signal ?? undefined;
          return new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener('abort', () => {
              reject(new DOMException('The operation was aborted.', 'AbortError'));
            });
          });
        }
        return Promise.resolve(
          makeUiStreamResponse('Grounded response for Beta Tablet Investigation.', [
            {
              sourceId: 'src-beta',
              url: 'https://example.org/beta-witness',
              title: 'Beta Cuneiform Witness',
            },
          ])
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    const { container } = render(<App />);

    const chatInput = await screen.findByLabelText('Follow-up question');
    await user.type(chatInput, 'First alpha question');
    await user.click(screen.getByRole('button', { name: /Ask Follow-Up/i }));

    await waitFor(() => {
      expect(chatCallCount).toBe(1);
    });
    expect(firstSignal?.aborted).toBe(false);

    const drawerTrigger = screen.getAllByRole('button', { name: /Chat Sessions/i })[0];
    await user.click(drawerTrigger);

    const drawer = container.querySelector('dialog.chat-drawer-dialog') as HTMLDialogElement;
    expect(drawer).toHaveAttribute('open');
    await user.click(within(drawer).getByRole('button', { name: /Beta Tablet Investigation/i }));

    await waitFor(() => {
      expect(firstSignal?.aborted).toBe(true);
    });
    expect(screen.getByText(/Continue exploring/i)).toHaveTextContent('Beta Tablet Investigation');

    const betaInput = await screen.findByLabelText('Follow-up question');
    await user.type(betaInput, 'Where is the Beta tablet archived?');
    await user.click(screen.getByRole('button', { name: /Ask Follow-Up/i }));

    await waitFor(() => {
      expect(
        screen.getAllByText('Grounded response for Beta Tablet Investigation.').length
      ).toBeGreaterThan(0);
    });

    expect(sentPayloads).toHaveLength(2);
    expect(sentPayloads[1].reportId).toBe('report-beta');
    expect(sentPayloads[1].topicOrClaim).toBe('Beta Tablet Investigation');
    expect(sentPayloads[1].activeTopic).toBe('Beta Tablet Investigation');
    expect(sentPayloads[1].contextSummary).toBe('Beta bound executive summary');
    expect(sentPayloads[1].verifiedCitations).toEqual([
      {
        id: 'cit-beta',
        title: 'Beta Cuneiform Witness',
        url: 'https://example.org/beta-witness',
        sourcePlatform: 'OpenAlex',
      },
    ]);
    expect(screen.getByRole('link', { name: /Beta Cuneiform Witness/i })).toHaveAttribute(
      'href',
      'https://example.org/beta-witness'
    );
  });

  it('preserves Search Briefing activeTopic/activeReportId when switching to Linguistic Roots and reuses lifted cache', async () => {
    const user = userEvent.setup();
    const alphaReport = makeMinimalReport('report-ling', 'Hermes Trismegistus origins');
    localStorage.setItem('prophecy_engine_history_v1', JSON.stringify([alphaReport]));

    const linguisticPayloads: Record<string, unknown>[] = [];
    const briefingPayload: FastSearchResponse = {
      reportId: 'briefing-ugarit-123',
      query: 'Ugaritic Baal Cycle tablets',
      category: 'Ancient Archaeology',
      timestamp: '2026-12-17T00:00:00Z',
      retrievalStatus: 'Verified',
      summary: 'Briefing on Ras Shamra clay tablets.',
      keyTakeaways: ['Discovered at Ras Shamra in 1929'],
      googleResults: [],
      recommendedSources: [],
      relatedTopics: [],
    };

    globalThis.fetch = vi.fn<typeof fetch>((input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/auth/session')) {
        return Promise.resolve(makeAuthSessionResponse());
      }
      if (url.includes('/api/v1/search/briefing')) {
        return Promise.resolve(
          new Response(JSON.stringify({ searchResult: briefingPayload }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      if (url.includes('/api/v1/linguistic-roots')) {
        if (init?.body) {
          linguisticPayloads.push(JSON.parse(String(init.body)));
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              query: 'Ugaritic Baal Cycle tablets',
              source: 'gemini-grounded',
              evidenceSources: [
                {
                  title: 'Ugaritic Lexicon',
                  url: 'https://openalex.org/W555',
                  source: 'OpenAlex',
                  snippet: 'Semitic root b-ʿ-l epigraphy.',
                },
              ],
              roots: [
                {
                  term: 'Baal (b-ʿ-l)',
                  stratum: 'Ancient',
                  period: '1400-1200 BCE',
                  rootEtymology: 'Northwest Semitic',
                  originalMeaning: 'Lord, master, storm deity',
                  modernDriftMeaning: 'Demonized grimoire entity',
                  driftDelta: 'Polemical Demonization',
                  scholarQuery: 'Ugaritic Baal Semitic root',
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(<App />);

    // Run Fast Search Briefing first
    const combobox = await screen.findByRole('combobox', {
      name: /Search claims, myths, figures, or manuscripts/i,
    });
    await user.clear(combobox);
    await user.type(combobox, 'Ugaritic Baal Cycle tablets');
    await user.click(screen.getByRole('button', { name: /^Search$/i }));

    await waitFor(() => {
      expect(screen.getByText('Briefing on Ras Shamra clay tablets.')).toBeInTheDocument();
    });

    // Switch from Search Briefing tab -> Linguistic Roots & Drift
    await user.click(screen.getByRole('tab', { name: /Linguistic Roots & Drift/i }));

    await waitFor(() => {
      expect(screen.getByText('Baal (b-ʿ-l)')).toBeInTheDocument();
    });
    expect(linguisticPayloads).toHaveLength(1);
    expect(linguisticPayloads[0].query).toBe('Ugaritic Baal Cycle tablets');

    // Switch back to Search Briefing and again to Linguistic Roots -> reuses lifted cache (no refetch)
    await user.click(screen.getByRole('tab', { name: /Google Search & Sources/i }));
    await user.click(screen.getByRole('tab', { name: /Linguistic Roots & Drift/i }));

    await waitFor(() => {
      expect(screen.getByText('Baal (b-ʿ-l)')).toBeInTheDocument();
    });
    expect(linguisticPayloads).toHaveLength(1);
  });

  it('allows dragging preference weight sliders in App without broken state', async () => {
    const alphaReport = makeMinimalReport('report-sliders', 'Slider Resilience Check');
    localStorage.setItem('prophecy_engine_history_v1', JSON.stringify([alphaReport]));

    globalThis.fetch = vi.fn<typeof fetch>((input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/auth/session')) {
        return Promise.resolve(makeAuthSessionResponse());
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(<App />);

    const occultSlider = (await screen.findByLabelText('Occult History')) as HTMLInputElement;
    fireEvent.change(occultSlider, { target: { value: '88' } });
    expect(occultSlider.value).toBe('88');
    expect(screen.getAllByText('Slider Resilience Check').length).toBeGreaterThan(0);
  });

  it('opens AuthLoginModal on 401 and signs in via /api/v1/auth/login', async () => {
    const user = userEvent.setup();
    const alphaReport = makeMinimalReport('report-auth', 'Protected Claim Check');
    localStorage.setItem('prophecy_engine_history_v1', JSON.stringify([alphaReport]));

    globalThis.fetch = vi.fn<typeof fetch>((input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/auth/session')) {
        return Promise.resolve(makeAuthSessionResponse(false, true));
      }
      if (url.includes('/api/v1/search/briefing')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ detail: 'Invalid or missing API authentication token.' }),
            { status: 401, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      if (url.includes('/api/v1/auth/login')) {
        return Promise.resolve(
          new Response(JSON.stringify({ authenticated: true, authRequired: true }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(<App />);

    const combobox = await screen.findByRole('combobox', {
      name: /Search claims, myths, figures, or manuscripts/i,
    });
    await user.clear(combobox);
    await user.type(combobox, 'Emerald Tablet');
    await user.click(screen.getByRole('button', { name: /^Search$/i }));

    // 401 triggers AuthLoginModal automatically
    const tokenInput = await screen.findByLabelText(/API Access Token/i);
    const modalDialog = tokenInput.closest('dialog') as HTMLDialogElement;
    await user.type(tokenInput, 'my-server-token');
    await user.click(within(modalDialog).getByRole('button', { name: /^Sign In$/i }));

    await waitFor(() => {
      expect(modalDialog).not.toHaveAttribute('open');
    });
  });

  it('displays explicit fallback warning banner when /api/v1/evaluate falls back to a curated dossier', async () => {
    const user = userEvent.setup();

    globalThis.fetch = vi.fn<typeof fetch>((input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/auth/session')) {
        return Promise.resolve(makeAuthSessionResponse());
      }
      return Promise.reject(new Error('503 Service Unavailable'));
    });

    render(<App />);

    const combobox = await screen.findByRole('combobox', {
      name: /Search claims, myths, figures, or manuscripts/i,
    });
    await user.clear(combobox);
    await user.type(combobox, 'hermes-trismegistus-emerald-tablet');
    await user.click(screen.getByRole('button', { name: /Cross-Verify/i }));

    const fallbackBanner = await screen.findByRole('status');
    expect(fallbackBanner).toHaveTextContent('Curated Archive Fallback Active');
    expect(fallbackBanner).toHaveTextContent('503 Service Unavailable');

    await user.click(screen.getByRole('button', { name: /Dismiss fallback notice/i }));
    expect(screen.queryByText('Curated Archive Fallback Active')).toBeNull();
  });
});
