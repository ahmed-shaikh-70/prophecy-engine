import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App';
import { LOCAL_STORAGE_KEY } from '../utils/storageValidation';
import type {
  ChatSession,
  FastSearchResponse,
  HistoryEntry,
  ProphecyReport,
} from '../types/prophecy';

function makeMinimalReport(id: string, query: string): ProphecyReport {
  const buildPillar = (pillar: 'academic' | 'historical' | 'scriptural' | 'esoteric') => ({
    stanceSummary: `${pillar} summary`,
    confidenceScore: pillar === 'esoteric' ? null : 75,
    evidenceStatus:
      pillar === 'esoteric'
        ? ('Insufficient Evidence' as const)
        : ('Verified Direct Quote' as const),
    keyFindings: pillar === 'esoteric' ? [] : [`Key finding for ${query}`],
    sources:
      pillar === 'esoteric'
        ? []
        : [
            {
              id: `src-${id}-${pillar}`,
              pillar,
              tier: 1 as const,
              tierLabel: 'Primary / Peer-reviewed',
              title: `${query} ${pillar} witness`,
              authorOrSource: 'Archive Scholar',
              yearOrEra: '2020',
              work: 'Epigraphic Corpus',
              primaryExcerpt: `Excerpt for ${query}`,
              surroundingContext: 'Surrounding context',
              stance: 'Supports' as const,
              groundingTier: 'Verified Direct Quote' as const,
              contentGranularity: 'full_text' as const,
              quoteVerified: true,
              onlineSourceUrl: `https://example.org/${id}/${pillar}`,
            },
          ],
  });

  return {
    id,
    query,
    category: 'History',
    entityType: 'Historical Event',
    quickKnowledgeSummary: `Summary for ${query}`,
    timestamp: '2026-12-17T00:00:00Z',
    verdict: {
      epistemologicalStance: 'Historically Supported',
      confidenceScore: 76,
      confidenceLabel: 'High',
      executiveSummary: `Executive summary for ${query}`,
      falsifiabilityStatus: 'Historically Testable',
    },
    pillars: {
      academic: buildPillar('academic'),
      historical: buildPillar('historical'),
      scriptural: buildPillar('scriptural'),
      esoteric: buildPillar('esoteric'),
    },
    coverage: [
      { source: 'Wikipedia', status: 'ok', count: 2 },
      { source: 'OpenAlex', status: 'ok', count: 1 },
    ],
    timeline: [],
    physicalManuscriptLocations: [],
    recommendedBooks: [],
    etymologyAndLinguisticRoots: [],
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

describe('App Search-First integration flows', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    localStorage.clear();
  });

  it('opens to a clean Search-First landing screen with no curated dossier, no spinner, no chat drawer, and example chips that only fill input', async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn<typeof fetch>((input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/auth/session')) {
        return Promise.resolve(makeAuthSessionResponse());
      }
      return Promise.reject(new Error(`Unexpected fetch on landing: ${url}`));
    });
    globalThis.fetch = fetchMock;

    render(<App />);

    // Landing explainer visible, no spinner, no curated dossier loaded, no chat button
    expect(
      screen.getByRole('heading', { name: /Ask any question, or cross-verify a disputed claim/i })
    ).toBeInTheDocument();
    expect(screen.getByText('General Search Examples')).toBeInTheDocument();
    expect(screen.getByText('Cross-Verify Examples')).toBeInTheDocument();
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.queryByText(/Epistemological Verdict/i)).toBeNull();
    expect(screen.queryByRole('button', { name: /Chat Sessions/i })).toBeNull();
    expect(screen.queryByText(/Baal & Jinn/i)).toBeNull();

    // Clicking an example chip only fills the search bar (does not auto-submit)
    const exampleChip = screen.getByRole('button', { name: /CRISPR gene editing/i });
    await user.click(exampleChip);

    const combobox = screen.getByRole('combobox') as HTMLTextAreaElement;
    expect(combobox.value.toLowerCase()).toContain('crispr');
    // Still on landing; only /api/v1/auth/session was called
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('streams AI SDK UI Message Stream v1 chat, aborts in-flight fetch on thread switch, and sends selected session bound context', async () => {
    const user = userEvent.setup();
    const alphaReport = makeMinimalReport('report-alpha', 'Alpha Codex Investigation');
    const historyV2: HistoryEntry[] = [
      {
        mode: 'dossier',
        id: alphaReport.id,
        query: alphaReport.query,
        timestamp: alphaReport.timestamp,
        report: alphaReport,
      },
    ];
    localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify(historyV2));

    const sessions: ChatSession[] = [
      {
        id: 'sess-alpha',
        reportId: 'report-alpha',
        title: 'Alpha Codex Thread',
        topic: 'Alpha Codex Investigation',
        category: 'History',
        contextSummary: 'Alpha executive summary',
        verifiedCitations: [
          {
            id: 'cit-alpha',
            title: 'Alpha Primary Witness',
            url: 'https://example.org/alpha-witness',
          },
        ],
        createdAt: '2026-12-17T00:00:00Z',
        updatedAt: '2026-12-17T00:00:00Z',
        messages: [],
      },
      {
        id: 'sess-beta',
        reportId: 'report-beta',
        title: 'Beta Tablet Thread',
        topic: 'Beta Tablet Investigation',
        category: 'Archaeology',
        contextSummary: 'Beta bound executive summary',
        verifiedCitations: [
          {
            id: 'cit-beta',
            title: 'Beta Epigraphic Witness',
            url: 'https://example.org/beta-witness',
            sourcePlatform: 'OpenAlex',
          },
        ],
        createdAt: '2026-12-17T00:01:00Z',
        updatedAt: '2026-12-17T00:01:00Z',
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
              title: 'Beta Epigraphic Witness',
            },
          ])
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    const { container } = render(<App />);

    // Open saved dossier from History dropdown in Navbar so activeView becomes 'verify'
    await user.click(screen.getByRole('button', { name: /Search History/i }));
    await user.click(screen.getByRole('menuitem', { name: /Alpha Codex Investigation/i }));

    const chatInput = await screen.findByLabelText('Follow-up question');
    await user.type(chatInput, 'First alpha question');
    await user.click(screen.getByRole('button', { name: /Ask Follow-Up/i }));

    await waitFor(() => {
      expect(chatCallCount).toBe(1);
    });
    expect(firstSignal?.aborted).toBe(false);

    const drawerTrigger = screen.getAllByRole('button', { name: /Chat/i })[0];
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
        title: 'Beta Epigraphic Witness',
        url: 'https://example.org/beta-witness',
        sourcePlatform: 'OpenAlex',
      },
    ]);
    expect(screen.getByRole('link', { name: /Beta Epigraphic Witness/i })).toHaveAttribute(
      'href',
      'https://example.org/beta-witness'
    );
  });

  it('shows a plain-language Cross-Verify failure alert with Retry and Run Search instead (never curated fallback)', async () => {
    const user = userEvent.setup();
    const searchBriefing: FastSearchResponse = {
      reportId: 'briefing-emerald-99',
      query: 'Did Hermes Trismegistus write the Emerald Tablet',
      category: 'All Categories',
      timestamp: '2026-12-17T00:00:00Z',
      retrievalStatus: 'Verified',
      summary: 'Scholars trace the earliest extant Emerald Tablet text to Arabic Hermetica [1].',
      keyTakeaways: ['Earliest witness appears in Kitab Sirr al-Khaliqa [1].'],
      sources: [
        {
          title: 'Emerald Tablet',
          url: 'https://en.wikipedia.org/wiki/Emerald_Tablet',
          sourceType: 'Wikipedia',
          origin: 'Wikipedia',
          contentGranularity: 'full_text',
          snippet: 'The Emerald Tablet is a compact cryptic Hermetic text.',
        },
        {
          title: 'Arabic Hermetica Survey',
          url: 'https://openalex.org/W555',
          sourceType: 'Paper',
          origin: 'OpenAlex',
          contentGranularity: 'abstract',
          snippet: 'Medieval Arabic provenance analysis.',
        },
      ],
      coverage: [
        { source: 'Wikipedia', status: 'ok', count: 1 },
        { source: 'OpenAlex', status: 'ok', count: 1 },
      ],
      relatedTopics: ['Hermetica'],
    };

    globalThis.fetch = vi.fn<typeof fetch>((input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/auth/session')) {
        return Promise.resolve(makeAuthSessionResponse());
      }
      if (url.includes('/api/v1/evaluate/stream')) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: 'Model service temporarily unavailable.' }), {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      if (url.includes('/api/v1/search/briefing')) {
        return Promise.resolve(
          new Response(JSON.stringify({ searchResult: searchBriefing }), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(<App />);

    const combobox = screen.getByRole('combobox');
    await user.type(combobox, 'Did Hermes Trismegistus write the Emerald Tablet');
    await user.click(screen.getByRole('button', { name: /^Cross-Verify$/i }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Cross-Verify could not complete');
    expect(alert).toHaveTextContent('Model service temporarily unavailable.');
    expect(alert).toHaveTextContent('No pre-saved placeholder dossier was substituted');
    expect(screen.queryByText(/Curated Archive Fallback/i)).toBeNull();
    expect(within(alert).getByRole('button', { name: /^Retry$/i })).toBeInTheDocument();

    // Clicking 'Run Search instead' transitions cleanly to the grounded search briefing
    await user.click(within(alert).getByRole('button', { name: /Run Search instead/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Scholars trace the earliest extant Emerald Tablet text/i)
      ).toBeInTheDocument();
    });
    // Saved into history v2
    const savedV2 = JSON.parse(localStorage.getItem(LOCAL_STORAGE_KEY) || '[]');
    expect(savedV2).toHaveLength(1);
    expect(savedV2[0].mode).toBe('search');
  });

  it('opens AuthLoginModal on 401 and signs in via /api/v1/auth/login', async () => {
    const user = userEvent.setup();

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

    const combobox = screen.getByRole('combobox');
    await user.type(combobox, 'Emerald Tablet');
    await user.click(screen.getByRole('button', { name: /^Search$/i }));

    const tokenInput = await screen.findByLabelText(/API Access Token/i);
    const modalDialog = tokenInput.closest('dialog') as HTMLDialogElement;
    await user.type(tokenInput, 'my-server-token');
    await user.click(within(modalDialog).getByRole('button', { name: /^Sign In$/i }));

    await waitFor(() => {
      expect(modalDialog).not.toHaveAttribute('open');
    });
  });
});
