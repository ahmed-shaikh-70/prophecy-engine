import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App';
import type { ChatSession, ProphecyReport } from '../types/prophecy';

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

  it('aborts in-flight chat fetch on thread switch and sends selected session bound topic & citations', async () => {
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
    let callCount = 0;

    globalThis.fetch = vi.fn<typeof fetch>((input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/chat')) {
        callCount += 1;
        if (init?.body) {
          sentPayloads.push(JSON.parse(String(init.body)));
        }
        if (callCount === 1) {
          firstSignal = init?.signal ?? undefined;
          // Keep first request pending until aborted on session switch
          return new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener('abort', () => {
              reject(new DOMException('The operation was aborted.', 'AbortError'));
            });
          });
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              answer: 'Grounded response for Beta Tablet Investigation.',
              sources: [],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    const { container } = render(<App />);

    const chatInput = await screen.findByLabelText('Follow-up question');
    await user.type(chatInput, 'First alpha question');
    await user.click(screen.getByRole('button', { name: /Ask Follow-Up/i }));

    await waitFor(() => {
      expect(callCount).toBe(1);
    });
    expect(firstSignal?.aborted).toBe(false);

    // Open Chat History Drawer and switch to Beta thread while Alpha request is in flight
    const drawerTrigger = screen
      .getAllByRole('button', { name: /Chat Sessions/i })[0];
    await user.click(drawerTrigger);

    const drawer = container.querySelector('dialog.chat-drawer-dialog') as HTMLDialogElement;
    expect(drawer).toHaveAttribute('open');
    await user.click(within(drawer).getByRole('button', { name: /Beta Tablet Investigation/i }));

    await waitFor(() => {
      expect(firstSignal?.aborted).toBe(true);
    });
    expect(screen.getByText(/Continue exploring/i)).toHaveTextContent('Beta Tablet Investigation');

    // Send a message on Beta thread and verify payload uses Beta's bound context & citations
    const betaInput = screen.getByLabelText('Follow-up question');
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
    expect(sentPayloads[1].contextSummary).toBe('Beta bound executive summary');
    expect(sentPayloads[1].verifiedCitations).toEqual([
      {
        id: 'cit-beta',
        title: 'Beta Cuneiform Witness',
        url: 'https://example.org/beta-witness',
      },
    ]);
  });

  it('reuses lifted Linguistic Roots cache when switching away and back to Linguistic tab', async () => {
    const user = userEvent.setup();
    const alphaReport = makeMinimalReport('report-ling', 'Hermes Trismegistus origins');
    localStorage.setItem('prophecy_engine_history_v1', JSON.stringify([alphaReport]));

    let linguisticCalls = 0;
    globalThis.fetch = vi.fn<typeof fetch>((input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/linguistic-roots')) {
        linguisticCalls += 1;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              query: 'Hermes Trismegistus origins',
              source: 'gemini-grounded',
              evidenceSources: [
                {
                  title: 'Corpus Hermeticum Philology',
                  url: 'https://openalex.org/W555',
                  source: 'OpenAlex',
                  snippet: 'Greco-Egyptian philosophical treatises.',
                },
              ],
              roots: [
                {
                  term: 'Trismegistos',
                  stratum: 'Ancient',
                  period: '2nd-3rd century CE',
                  rootEtymology: 'Koine Greek calque of Egyptian aa-aa-wr',
                  originalMeaning: 'Thrice-Greatest epithet of Thoth',
                  modernDriftMeaning: 'Renaissance prisca theologia sage',
                  driftDelta: 'Syncretic Mythologization',
                  scholarQuery: 'Trismegistos Thoth epithet',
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

    const lingTab = await screen.findByRole('tab', { name: /Linguistic Roots & Drift/i });
    await user.click(lingTab);

    await waitFor(() => {
      expect(screen.getByText('Trismegistos')).toBeInTheDocument();
    });
    expect(linguisticCalls).toBe(1);

    // Switch back to 4-Pillar tab (unmounts LinguisticRootsPanel), then return to Linguistic tab
    await user.click(screen.getByRole('tab', { name: /4-Pillar Cross-Evaluation/i }));
    await user.click(screen.getByRole('tab', { name: /Linguistic Roots & Drift/i }));

    await waitFor(() => {
      expect(screen.getByText('Trismegistos')).toBeInTheDocument();
    });
    expect(linguisticCalls).toBe(1);
  });

  it('displays explicit fallback warning banner when /api/v1/evaluate falls back to a curated dossier', async () => {
    const user = userEvent.setup();

    globalThis.fetch = vi
      .fn<typeof fetch>()
      .mockRejectedValue(new Error('503 Service Unavailable'));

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
