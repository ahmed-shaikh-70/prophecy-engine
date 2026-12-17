import React, { Suspense, useEffect, useId, useRef, useState } from 'react';
import {
  AlertCircle,
  Globe,
  Layers,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  X,
} from 'lucide-react';
import { Navbar } from './components/Navbar';
import { SearchClaimBar } from './components/SearchClaimBar';
import { LandingState } from './components/LandingState';
import { VerdictGauge } from './components/VerdictGauge';
import { FourPillarsView } from './components/FourPillarsView';
import { RecommendedBooksPanel } from './components/RecommendedBooksPanel';
import { InteractiveTimeline } from './components/InteractiveTimeline';
import { EtymologyPanel } from './components/EtymologyPanel';
import { RigorAndCounterarguments } from './components/RigorAndCounterarguments';
import { SourceContextModal } from './components/SourceContextModal';
import { HierarchyGuideModal } from './components/HierarchyGuideModal';
import { AuthLoginModal } from './components/AuthLoginModal';
import { ChatHistoryDrawer } from './components/ChatHistoryDrawer';
import { SearchOptimizationPanel } from './components/SearchOptimizationPanel';
import { ErrorBoundary } from './components/ErrorBoundary';
import type {
  AuthSessionStatus,
  ChatSession,
  ClaimCategory,
  FastSearchResponse,
  FollowUpChatMessage,
  HistoryEntry,
  ProphecyReport,
  SourceCitation,
  VerifiedChatCitation,
} from './types/prophecy';
import type { LandingExampleChip } from './data/searchSuggestions';
import { generateMarkdownReport, downloadFile } from './utils/exportDossier';
import { normalizeSlug } from './utils/slug';
import {
  apiFetch,
  extractApiError,
  getAuthSession,
  logoutSession,
  onAuthRequired,
} from './utils/apiClient';
import { sanitizeHttpUrl } from './utils/sanitizeUrl';
import {
  CHAT_SESSIONS_STORAGE_KEY,
  loadSavedChatSessions,
  loadSavedHistory,
  saveHistoryEntries,
} from './utils/storageValidation';
import {
  clampText,
  MAX_CATEGORY_LEN,
  MAX_CHAT_SESSIONS,
  MAX_QUERY_LEN,
  MAX_SAVED_HISTORY_ITEMS,
  MIN_QUERY_LEN,
} from './utils/validationLimits';

const ManuscriptMapLocator = React.lazy(() =>
  import('./components/ManuscriptMapLocator').then((m) => ({
    default: m.ManuscriptMapLocator,
  }))
);

const FastSearchResultsView = React.lazy(() =>
  import('./components/FastSearchResultsView').then((m) => ({
    default: m.FastSearchResultsView,
  }))
);

const FollowUpChatEngine = React.lazy(() =>
  import('./components/FollowUpChatEngine').then((m) => ({
    default: m.FollowUpChatEngine,
  }))
);

type ActiveView = 'landing' | 'search' | 'verify';

interface FailedCrossVerifyState {
  claim: string;
  category: ClaimCategory;
  message: string;
}

function makeInitialSession(
  topic: string,
  category: ClaimCategory | string,
  reportId: string,
  contextSummary?: string,
  verifiedCitations?: VerifiedChatCitation[]
): ChatSession {
  const now = new Date().toISOString();
  const shortTitle = topic.slice(0, 42) + (topic.length > 42 ? '...' : '');
  return {
    id: `sess-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    reportId,
    title: shortTitle || 'Investigation Thread',
    topic,
    category,
    contextSummary,
    verifiedCitations,
    createdAt: now,
    updatedAt: now,
    messages: [],
  };
}

function extractReportCitations(report: ProphecyReport | null): VerifiedChatCitation[] {
  if (!report?.pillars) return [];
  const pillarKeys = ['academic', 'historical', 'scriptural', 'esoteric'] as const;
  const out: VerifiedChatCitation[] = [];
  for (const pk of pillarKeys) {
    const sources = report.pillars[pk]?.sources || [];
    for (const src of sources) {
      const safeUrl =
        sanitizeHttpUrl(src.urlOrArchiveRef ?? undefined) ??
        sanitizeHttpUrl(src.onlineSourceUrl ?? undefined);
      out.push({
        id: src.id,
        title: src.title,
        authorOrSource: src.authorOrSource,
        work: src.work,
        yearOrEra: src.yearOrEra,
        pillar: src.pillar || pk,
        tierLabel: src.tierLabel,
        stance: src.stance ?? undefined,
        groundingTier: src.groundingTier ?? undefined,
        contentGranularity: src.contentGranularity ?? undefined,
        excerpt: src.primaryExcerpt,
        url: safeUrl,
        sourcePlatform: src.sourcePlatform ?? undefined,
      });
    }
  }
  return out;
}

function extractSearchCitations(searchResult: FastSearchResponse): VerifiedChatCitation[] {
  return (searchResult.sources || []).map((src, idx) => ({
    id: `src-${idx + 1}`,
    title: src.title,
    authorOrSource: src.author ?? undefined,
    yearOrEra: src.year != null ? String(src.year) : undefined,
    sourcePlatform: src.origin || src.sourceType || undefined,
    contentGranularity: src.contentGranularity ?? undefined,
    groundingTier:
      src.groundingTier ??
      (src.contentGranularity === 'full_text'
        ? 'Verified Direct Quote'
        : 'Grounded Summary (Abstract/Snippet Only)'),
    excerpt: src.snippet ?? undefined,
    url: sanitizeHttpUrl(src.url ?? undefined),
    pillar: 'search',
  }));
}

function normalizeSearchResponse(payload: unknown): FastSearchResponse | null {
  if (!payload || typeof payload !== 'object') return null;
  const container = payload as Record<string, unknown>;
  const raw =
    container.searchResult && typeof container.searchResult === 'object'
      ? (container.searchResult as Record<string, unknown>)
      : container;

  if (typeof raw.query !== 'string' || typeof raw.summary !== 'string') {
    return null;
  }

  return {
    reportId: typeof raw.reportId === 'string' ? raw.reportId : undefined,
    query: raw.query,
    category: typeof raw.category === 'string' ? raw.category : 'All Categories',
    timestamp:
      typeof raw.timestamp === 'string' ? raw.timestamp : new Date().toISOString(),
    retrievalStatus:
      typeof raw.retrievalStatus === 'string' ? raw.retrievalStatus : undefined,
    summary: raw.summary,
    keyTakeaways: Array.isArray(raw.keyTakeaways)
      ? raw.keyTakeaways.filter((x): x is string => typeof x === 'string')
      : [],
    sources: Array.isArray(raw.sources)
      ? (raw.sources as FastSearchResponse['sources'])
      : [],
    relatedTopics: Array.isArray(raw.relatedTopics)
      ? raw.relatedTopics.filter((x): x is string => typeof x === 'string')
      : [],
    coverage: Array.isArray(raw.coverage)
      ? (raw.coverage as FastSearchResponse['coverage'])
      : undefined,
    groundingMetadata:
      raw.groundingMetadata && typeof raw.groundingMetadata === 'object'
        ? (raw.groundingMetadata as FastSearchResponse['groundingMetadata'])
        : null,
  };
}

function resolveSearchReportId(searchResult: FastSearchResponse): string {
  return searchResult.reportId || `search-${normalizeSlug(searchResult.query) || 'query'}`;
}

function formatTabTopic(topic: string, maxLen = 28): string {
  const trimmed = topic.trim();
  if (trimmed.length <= maxLen) return trimmed;
  return `${trimmed.slice(0, maxLen - 1)}…`;
}

const LazyPanelFallback: React.FC<{ label: string }> = ({ label }) => (
  <div className="rounded-xl border border-stone-800 bg-stone-900/70 p-6 flex items-center justify-center gap-3 text-xs font-mono text-amber-400">
    <RefreshCw className="w-4 h-4 animate-spin" />
    <span>{label}</span>
  </div>
);

export default function App() {
  const viewTabIdPrefix = useId();
  const viewTabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const evaluateAbortRef = useRef<AbortController | null>(null);
  const searchAbortRef = useRef<AbortController | null>(null);

  // History v2 (migrates & purges legacy curated v1 entries on first load)
  const [historyEntries, setHistoryEntries] = useState<HistoryEntry[]>(() =>
    loadSavedHistory()
  );

  // Search-First default: open directly to 'landing' with no auto-loaded dossier or spinner
  const [activeView, setActiveView] = useState<ActiveView>('landing');
  const [currentReport, setCurrentReport] = useState<ProphecyReport | null>(null);
  const [searchResult, setSearchResult] = useState<FastSearchResponse | null>(null);
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [inputFocusSignal, setInputFocusSignal] = useState<number>(0);

  const [isLoadingSearch, setIsLoadingSearch] = useState<boolean>(false);
  const [isLoadingVerify, setIsLoadingVerify] = useState<boolean>(false);
  const [loadingStage, setLoadingStage] = useState<string>('');
  const [error, setError] = useState<string | null>(null);
  const [failedVerify, setFailedVerify] = useState<FailedCrossVerifyState | null>(null);
  const [selectedCategory, setSelectedCategory] = useState<ClaimCategory>('All Categories');
  const [selectedSourceForContext, setSelectedSourceForContext] =
    useState<SourceCitation | null>(null);
  const [isHierarchyGuideOpen, setIsHierarchyGuideOpen] = useState<boolean>(false);

  // Cookie session authentication status & modal state
  const [authStatus, setAuthStatus] = useState<AuthSessionStatus>({
    authenticated: false,
    authRequired: false,
  });
  const [isAuthModalOpen, setIsAuthModalOpen] = useState<boolean>(false);
  const [authPromptReason, setAuthPromptReason] = useState<string | null>(null);

  // Multi-session chat drawer state — never creates a fake default session on mount
  const [chatSessions, setChatSessions] = useState<ChatSession[]>(() =>
    loadSavedChatSessions()
  );
  const [activeSessionId, setActiveSessionId] = useState<string>(
    () => chatSessions[0]?.id || ''
  );
  const [isChatDrawerOpen, setIsChatDrawerOpen] = useState<boolean>(false);

  // Check cookie session status on mount and subscribe to 401 auth prompts
  useEffect(() => {
    let active = true;
    void getAuthSession().then((status) => {
      if (active) {
        setAuthStatus(status);
      }
    });

    const unsubscribe = onAuthRequired((detail) => {
      if (!active) return;
      setAuthPromptReason(
        detail || 'Authentication is required to run protected verification endpoints.'
      );
      setIsAuthModalOpen(true);
      void getAuthSession().then((status) => {
        if (active) {
          setAuthStatus(status);
        }
      });
    });

    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  // Abort any in-flight evaluation or search request on unmount
  useEffect(() => {
    return () => {
      evaluateAbortRef.current?.abort();
      searchAbortRef.current?.abort();
    };
  }, []);

  // Persist chat sessions whenever modified
  useEffect(() => {
    try {
      if (chatSessions.length === 0) {
        localStorage.removeItem(CHAT_SESSIONS_STORAGE_KEY);
      } else {
        localStorage.setItem(
          CHAT_SESSIONS_STORAGE_KEY,
          JSON.stringify(chatSessions.slice(0, MAX_CHAT_SESSIONS))
        );
      }
    } catch (e) {
      console.error('Failed to persist chat sessions:', e);
    }
  }, [chatSessions]);

  const saveEntryToHistory = (entry: HistoryEntry) => {
    setHistoryEntries((prev) => {
      const normQuery = entry.query.trim().toLowerCase();
      const filtered = prev.filter(
        (item) =>
          !(item.mode === entry.mode && item.query.trim().toLowerCase() === normQuery)
      );
      const updated = [entry, ...filtered].slice(0, MAX_SAVED_HISTORY_ITEMS);
      saveHistoryEntries(updated);
      return updated;
    });
  };

  // Active investigation context (null on 'landing' — never bound to a fake default session)
  const activeContext =
    activeView === 'search' && searchResult
      ? {
          mode: 'search' as const,
          reportId: resolveSearchReportId(searchResult),
          topic: searchResult.query,
          category: (searchResult.category || selectedCategory) as ClaimCategory,
          contextSummary: searchResult.summary,
          verifiedCitations: extractSearchCitations(searchResult),
        }
      : activeView === 'verify' && currentReport
        ? {
            mode: 'dossier' as const,
            reportId: currentReport.id,
            topic: currentReport.query,
            category: currentReport.category,
            contextSummary: currentReport.verdict.executiveSummary,
            verifiedCitations: extractReportCitations(currentReport),
          }
        : null;

  const activeReportId = activeContext?.reportId ?? null;

  const activeSession: ChatSession | null =
    chatSessions.length === 0
      ? null
      : chatSessions.find((s) => s.id === activeSessionId) ??
        (activeReportId
          ? chatSessions.find((s) => s.reportId === activeReportId)
          : undefined) ??
        chatSessions[0] ??
        null;

  const ensureSessionForContext = (ctx: NonNullable<typeof activeContext>) => {
    const normTopic = ctx.topic.trim().toLowerCase();
    const existing = chatSessions.find(
      (s) =>
        s.reportId === ctx.reportId ||
        (!s.reportId && s.topic.trim().toLowerCase() === normTopic)
    );
    if (existing) {
      if (
        !existing.reportId ||
        (!existing.contextSummary && ctx.contextSummary) ||
        (!existing.verifiedCitations && ctx.verifiedCitations.length > 0)
      ) {
        setChatSessions((prev) =>
          prev.map((s) =>
            s.id === existing.id
              ? {
                  ...s,
                  reportId: s.reportId || ctx.reportId,
                  contextSummary: s.contextSummary ?? ctx.contextSummary,
                  verifiedCitations:
                    s.verifiedCitations ??
                    (ctx.verifiedCitations.length > 0
                      ? ctx.verifiedCitations
                      : undefined),
                }
              : s
          )
        );
      }
      setActiveSessionId(existing.id);
      return;
    }

    const created = makeInitialSession(
      ctx.topic,
      ctx.category,
      ctx.reportId,
      ctx.contextSummary,
      ctx.verifiedCitations
    );
    setChatSessions((prev) => [created, ...prev].slice(0, MAX_CHAT_SESSIONS));
    setActiveSessionId(created.id);
  };

  useEffect(() => {
    if (!activeContext) return;
    ensureSessionForContext(activeContext);
    // Switch or create a chat session only when a real active report/briefing ID changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeReportId]);

  const handleAppendChatMessage = (sessionId: string, msg: FollowUpChatMessage) => {
    setChatSessions((prev) =>
      prev.map((s) =>
        s.id === sessionId
          ? {
              ...s,
              updatedAt: new Date().toISOString(),
              messages: [...s.messages, msg],
            }
          : s
      )
    );
  };

  const handleNewChatSession = () => {
    if (!activeContext) {
      setIsChatDrawerOpen(false);
      return;
    }
    const created = makeInitialSession(
      activeContext.topic,
      activeContext.category,
      activeContext.reportId,
      activeContext.contextSummary,
      activeContext.verifiedCitations
    );
    setChatSessions((prev) => [created, ...prev].slice(0, MAX_CHAT_SESSIONS));
    setActiveSessionId(created.id);
    setIsChatDrawerOpen(false);
  };

  const handleClearChatSession = (sessionId: string) => {
    setChatSessions((prev) =>
      prev.map((s) =>
        s.id === sessionId
          ? { ...s, messages: [], updatedAt: new Date().toISOString() }
          : s
      )
    );
  };

  const handleDeleteChatSession = (sessionId: string) => {
    setChatSessions((prev) => {
      const remaining = prev.filter((s) => s.id !== sessionId);
      if (remaining.length === 0) {
        if (activeContext) {
          const fresh = makeInitialSession(
            activeContext.topic,
            activeContext.category,
            activeContext.reportId,
            activeContext.contextSummary,
            activeContext.verifiedCitations
          );
          setActiveSessionId(fresh.id);
          return [fresh];
        }
        setActiveSessionId('');
        setIsChatDrawerOpen(false);
        return [];
      }
      if (activeSessionId === sessionId) {
        setActiveSessionId(remaining[0].id);
      }
      return remaining;
    });
  };

  const handleClearAllChatSessions = () => {
    if (activeContext) {
      const fresh = makeInitialSession(
        activeContext.topic,
        activeContext.category,
        activeContext.reportId,
        activeContext.contextSummary,
        activeContext.verifiedCitations
      );
      setChatSessions([fresh]);
      setActiveSessionId(fresh.id);
    } else {
      setChatSessions([]);
      setActiveSessionId('');
      setIsChatDrawerOpen(false);
    }
  };

  const handleSelectChatSessionFromDrawer = (sessionId: string) => {
    setActiveSessionId(sessionId);
    setIsChatDrawerOpen(false);

    if (activeView === 'landing') {
      const targetSession = chatSessions.find((s) => s.id === sessionId);
      if (targetSession) {
        const matchedEntry = historyEntries.find(
          (entry) =>
            (targetSession.reportId && entry.id === targetSession.reportId) ||
            entry.query.trim().toLowerCase() ===
              targetSession.topic.trim().toLowerCase()
        );
        if (matchedEntry) {
          handleSelectHistoryEntry(matchedEntry);
        }
      }
    }
  };

  const handleLogout = async () => {
    try {
      await logoutSession();
      setAuthStatus((prev) => ({
        authenticated: false,
        authRequired: prev.authRequired,
        misconfigured: prev.misconfigured,
      }));
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Unable to sign out.';
      setError(message);
    }
  };

  const handleSelectExampleChip = (example: LandingExampleChip) => {
    setSearchQuery(clampText(example.query, MAX_QUERY_LEN));
    setInputFocusSignal((n) => n + 1);
  };

  const handleSelectHistoryEntry = (entry: HistoryEntry) => {
    setError(null);
    setFailedVerify(null);
    setSearchQuery(clampText(entry.query, MAX_QUERY_LEN));
    if (entry.mode === 'search') {
      setSearchResult(entry.result);
      setActiveView('search');
    } else {
      setCurrentReport(entry.report);
      setActiveView('verify');
    }
  };

  // 1. "Search" action: Universal open-corpus search & cited briefing
  const handleSearch = async (query: string, category: ClaimCategory) => {
    const clampedQuery = clampText(query.trim(), MAX_QUERY_LEN);
    const clampedCategory = clampText(category, MAX_CATEGORY_LEN) as ClaimCategory;
    if (clampedQuery.length < 2) return;

    searchAbortRef.current?.abort();
    const controller = new AbortController();
    searchAbortRef.current = controller;

    setError(null);
    setFailedVerify(null);
    setSearchQuery(clampedQuery);
    setIsLoadingSearch(true);

    try {
      const response = await apiFetch('/api/v1/search/briefing', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({ query: clampedQuery, category: clampedCategory }),
      });

      if (!response.ok) {
        const msg = await extractApiError(
          response,
          `Search failed with status ${response.status}`
        );
        throw new Error(msg);
      }

      const data: unknown = await response.json();
      const parsed = normalizeSearchResponse(data);
      if (!parsed) {
        throw new Error('Received an invalid briefing response from the search server.');
      }

      if (controller.signal.aborted) return;
      const entryId = resolveSearchReportId(parsed);
      const normalizedWithId: FastSearchResponse = {
        ...parsed,
        reportId: entryId,
      };

      setSearchResult(normalizedWithId);
      saveEntryToHistory({
        mode: 'search',
        id: entryId,
        query: normalizedWithId.query,
        timestamp: normalizedWithId.timestamp,
        result: normalizedWithId,
      });
      setActiveView('search');
    } catch (err: unknown) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      console.error('Search request error:', err);
      const message =
        err instanceof Error
          ? err.message
          : 'Unable to complete the search briefing right now. Please try again.';
      setError(message);
    } finally {
      if (searchAbortRef.current === controller) {
        searchAbortRef.current = null;
      }
      if (!controller.signal.aborted) {
        setIsLoadingSearch(false);
      }
    }
  };

  // 2. "Cross-Verify" action: 4-Lens Audit over SSE stream (no curated fallback on failure)
  const handleCrossVerify = async (claim: string, category: ClaimCategory) => {
    const clampedClaim = clampText(claim.trim(), MAX_QUERY_LEN);
    const clampedCategory = clampText(category, MAX_CATEGORY_LEN) as ClaimCategory;
    if (clampedClaim.length < MIN_QUERY_LEN) return;

    evaluateAbortRef.current?.abort();
    const controller = new AbortController();
    evaluateAbortRef.current = controller;

    setError(null);
    setFailedVerify(null);
    setSearchQuery(clampedClaim);
    setIsLoadingVerify(true);
    setLoadingStage('Connecting to 4-lens Cross-Verify stream...');

    try {
      const response = await apiFetch('/api/v1/evaluate/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({ claim: clampedClaim, category: clampedCategory }),
      });

      if (!response.ok) {
        const msg = await extractApiError(
          response,
          `Cross-Verify failed with status ${response.status}`
        );
        throw new Error(msg);
      }

      const contentType = (response.headers.get('content-type') || '').toLowerCase();
      let resolvedReport: ProphecyReport | null = null;

      if (contentType.includes('text/event-stream') && response.body) {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        const processFrame = (rawFrame: string) => {
          const frame = rawFrame.trim();
          if (!frame) return;
          let eventType = 'message';
          const dataLines: string[] = [];
          for (const line of frame.split('\n')) {
            if (!line || line.startsWith(':')) continue;
            if (line.startsWith('event:')) {
              eventType = line.slice(6).trim();
            } else if (line.startsWith('data:')) {
              dataLines.push(line.slice(5).trimStart());
            }
          }
          if (dataLines.length === 0) return;
          const payload = JSON.parse(dataLines.join('\n')) as {
            stage?: string;
            message?: string;
            report?: ProphecyReport;
            detail?: string;
            error?: string;
          };
          if (eventType === 'stage' && payload.message) {
            setLoadingStage(payload.message);
          } else if (eventType === 'result' && payload.report) {
            resolvedReport = payload.report;
          } else if (eventType === 'error') {
            throw new Error(
              payload.detail ||
                payload.error ||
                payload.message ||
                'Cross-Verify stream failed before completing.'
            );
          }
        };

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer = (buffer + decoder.decode(value, { stream: true })).replace(
            /\r\n/g,
            '\n'
          );
          let sepIdx = buffer.indexOf('\n\n');
          while (sepIdx !== -1) {
            const frame = buffer.slice(0, sepIdx);
            buffer = buffer.slice(sepIdx + 2);
            processFrame(frame);
            sepIdx = buffer.indexOf('\n\n');
          }
        }
        buffer = (buffer + decoder.decode()).replace(/\r\n/g, '\n');
        if (buffer.trim()) {
          for (const trailingFrame of buffer.split('\n\n')) {
            processFrame(trailingFrame);
          }
        }

        if (!resolvedReport) {
          throw new Error('Cross-Verify stream ended before returning a dossier.');
        }
      } else {
        const data = (await response.json()) as { report?: ProphecyReport };
        if (!data.report) {
          throw new Error('Received an invalid report format from the evaluation server.');
        }
        resolvedReport = data.report;
      }

      if (controller.signal.aborted) return;

      setCurrentReport(resolvedReport);
      saveEntryToHistory({
        mode: 'dossier',
        id: resolvedReport.id,
        query: resolvedReport.query,
        timestamp: resolvedReport.timestamp,
        report: resolvedReport,
      });
      setFailedVerify(null);
      setActiveView('verify');
    } catch (err: unknown) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      console.error('Cross-Verify request error:', err);
      const errMessage =
        err instanceof Error && err.message.trim()
          ? err.message
          : 'Cross-Verify could not finish auditing this claim right now.';
      setFailedVerify({
        claim: clampedClaim,
        category: clampedCategory,
        message: errMessage,
      });
    } finally {
      if (evaluateAbortRef.current === controller) {
        evaluateAbortRef.current = null;
      }
      if (!controller.signal.aborted) {
        setIsLoadingVerify(false);
        setLoadingStage('');
      }
    }
  };

  const handleExportMarkdown = () => {
    if (!currentReport) return;
    const md = generateMarkdownReport(currentReport);
    const safeTitle = currentReport.query.slice(0, 30).replace(/[^a-zA-Z0-9]/g, '_');
    downloadFile(md, `prophecy_dossier_${safeTitle}.md`);
  };

  const handlePrint = () => {
    window.print();
  };

  // Tabs exist only for results that have actually been retrieved in this session
  const availableTabs: {
    key: 'search' | 'verify';
    modeLabel: string;
    topic: string;
    icon: typeof Globe;
    activeCls: string;
    iconCls: string;
  }[] = [
    ...(searchResult
      ? [
          {
            key: 'search' as const,
            modeLabel: 'Search',
            topic: searchResult.query,
            icon: Globe,
            activeCls:
              'bg-sky-950/80 text-sky-200 border border-sky-700/80 shadow-sm',
            iconCls: 'text-sky-400',
          },
        ]
      : []),
    ...(currentReport
      ? [
          {
            key: 'verify' as const,
            modeLabel: 'Cross-Verify',
            topic: currentReport.query,
            icon: Layers,
            activeCls:
              'bg-amber-950/80 text-amber-200 border border-amber-700/80 shadow-sm',
            iconCls: 'text-amber-400',
          },
        ]
      : []),
  ];

  const handleViewTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    if (availableTabs.length < 2) return;
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    e.preventDefault();
    const nextIdx =
      e.key === 'ArrowRight'
        ? (idx + 1) % availableTabs.length
        : (idx - 1 + availableTabs.length) % availableTabs.length;
    setActiveView(availableTabs[nextIdx].key);
    viewTabRefs.current[nextIdx]?.focus();
  };

  const activeHistoryKey =
    activeView === 'search' && searchResult
      ? `search:${resolveSearchReportId(searchResult)}`
      : activeView === 'verify' && currentReport
        ? `dossier:${currentReport.id}`
        : null;

  const boundChatReportId = activeSession?.reportId || activeContext?.reportId || '';
  const boundChatTopic = activeSession?.topic || activeContext?.topic || '';
  const boundChatCategory =
    activeSession?.category || activeContext?.category || selectedCategory;
  const boundChatContextSummary =
    activeSession?.contextSummary ??
    (activeSession?.reportId === activeReportId
      ? activeContext?.contextSummary
      : undefined);
  const boundChatVerifiedCitations =
    activeSession?.verifiedCitations ??
    (activeSession?.reportId === activeReportId
      ? activeContext?.verifiedCitations
      : []);

  const chatPanel =
    activeSession && activeContext ? (
      <ErrorBoundary fallbackTitle="Failed to render follow-up chat engine">
        <Suspense
          fallback={<LazyPanelFallback label="Loading follow-up chat engine..." />}
        >
          <FollowUpChatEngine
            reportId={boundChatReportId}
            activeTopic={boundChatTopic}
            category={boundChatCategory}
            mode={activeContext.mode}
            contextSummary={boundChatContextSummary}
            verifiedCitations={boundChatVerifiedCitations}
            activeSession={activeSession}
            sessionCount={chatSessions.length}
            onAppendMessage={handleAppendChatMessage}
            onNewSession={handleNewChatSession}
            onClearSession={handleClearChatSession}
            onOpenDrawer={() => setIsChatDrawerOpen(true)}
          />
        </Suspense>
      </ErrorBoundary>
    ) : null;

  const manuscriptLocations = currentReport?.physicalManuscriptLocations ?? [];

  return (
    <div className="min-h-screen bg-stone-950 text-stone-100 flex flex-col font-sans selection:bg-amber-900/40 selection:text-amber-200">
      {/* Top Navigation */}
      <Navbar
        onOpenHierarchyGuide={() => setIsHierarchyGuideOpen(true)}
        onExportMarkdown={handleExportMarkdown}
        onPrintReport={handlePrint}
        historyEntries={historyEntries}
        onSelectHistoryEntry={handleSelectHistoryEntry}
        activeHistoryKey={activeHistoryKey}
        currentReport={activeView === 'verify' ? currentReport : null}
        chatSessionCount={chatSessions.length}
        isChatDrawerOpen={isChatDrawerOpen}
        onOpenChatDrawer={() => setIsChatDrawerOpen(true)}
        onGoHome={() => {
          setError(null);
          setFailedVerify(null);
          setActiveView('landing');
        }}
        authStatus={authStatus}
        onOpenAuthModal={() => setIsAuthModalOpen(true)}
        onLogout={() => void handleLogout()}
      />

      {/* Main Content Area */}
      <main className="flex-1 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6 w-full">
        {/* Universal Search & Cross-Verify Input Bar */}
        <SearchClaimBar
          value={searchQuery}
          onChange={setSearchQuery}
          focusSignal={inputFocusSignal}
          onSearch={(q, cat) => void handleSearch(q, cat)}
          onCrossVerify={(c, cat) => void handleCrossVerify(c, cat)}
          isLoadingSearch={isLoadingSearch}
          isLoadingVerify={isLoadingVerify}
          selectedCategory={selectedCategory}
          onSelectCategory={(cat) => setSelectedCategory(cat)}
        />

        {/* Workspace View Tabs (only shown for results that exist, with topic labels) */}
        {availableTabs.length > 0 && !isLoadingSearch && !isLoadingVerify && (
          <div className="flex items-center justify-between border-b border-stone-800 pb-2 gap-3">
            <div
              role="tablist"
              aria-label="Investigation Workspace Views"
              className="flex items-center gap-2 overflow-x-auto"
            >
              {availableTabs.map((tab, idx) => {
                const Icon = tab.icon;
                const isSelected = activeView === tab.key;
                return (
                  <button
                    key={tab.key}
                    ref={(el) => {
                      viewTabRefs.current[idx] = el;
                    }}
                    type="button"
                    role="tab"
                    id={`${viewTabIdPrefix}-${tab.key}`}
                    aria-selected={isSelected}
                    tabIndex={isSelected ? 0 : -1}
                    title={`${tab.modeLabel}: ${tab.topic}`}
                    onClick={() => setActiveView(tab.key)}
                    onKeyDown={(e) => handleViewTabKeyDown(e, idx)}
                    className={`prophecy-tab px-3.5 py-2 rounded-lg text-xs flex items-center gap-2 transition-all whitespace-nowrap cursor-pointer focus-visible:outline-2 focus-visible:outline-amber-400 ${
                      isSelected
                        ? tab.activeCls
                        : 'text-stone-400 hover:text-stone-200 hover:bg-stone-900/60 border border-transparent'
                    }`}
                  >
                    <Icon className={`w-3.5 h-3.5 shrink-0 ${tab.iconCls}`} />
                    <span className="font-semibold uppercase tracking-wider">
                      {tab.modeLabel}
                    </span>
                    <span className="text-stone-500" aria-hidden="true">
                      ·
                    </span>
                    <span className="font-normal text-stone-300 max-w-[180px] sm:max-w-[240px] truncate">
                      {formatTabTopic(tab.topic, 34)}
                    </span>
                  </button>
                );
              })}
            </div>

            {activeView !== 'landing' && (
              <button
                type="button"
                onClick={() => setActiveView('landing')}
                className="hidden sm:inline-flex items-center px-2.5 py-1.5 rounded-lg text-[11px] font-mono text-stone-400 hover:text-stone-200 hover:bg-stone-900 border border-stone-800/80 transition-colors shrink-0 cursor-pointer"
              >
                Overview
              </button>
            )}
          </div>
        )}

        {/* Loading Indicator for Search Mode */}
        {isLoadingSearch && (
          <div
            role="status"
            aria-live="polite"
            className="rounded-xl border border-stone-800 bg-stone-900/90 p-8 text-center space-y-4 shadow-xl animate-in fade-in duration-200"
          >
            <RefreshCw className="w-8 h-8 text-sky-400 animate-spin mx-auto" />
            <div className="space-y-1">
              <h4 className="font-serif font-bold text-lg text-stone-200">
                Searching Open Knowledge Archives
              </h4>
              <p className="text-xs font-mono text-sky-400">
                Retrieving relevant sources and synthesizing an inline-cited briefing...
              </p>
            </div>
          </div>
        )}

        {/* Loading Indicator for Cross-Verify Mode */}
        {isLoadingVerify && (
          <div
            role="status"
            aria-live="polite"
            className="rounded-xl border border-stone-800 bg-stone-900/90 p-8 text-center space-y-4 shadow-xl animate-in fade-in duration-300"
          >
            <RefreshCw className="w-8 h-8 text-amber-500 animate-spin mx-auto" />
            <div className="space-y-1">
              <h4 className="font-serif font-bold text-lg text-stone-200">
                Running 4-Lens Cross-Verify
              </h4>
              <p className="text-xs font-mono text-amber-400">
                {loadingStage ||
                  'Auditing Academic, Historical, Scriptural, and Esoteric sources...'}
              </p>
              <p className="text-[11px] text-stone-500 font-sans max-w-lg mx-auto pt-1">
                Checking retrieved full texts, abstracts, and open archives under tiered grounding rules.
              </p>
            </div>
          </div>
        )}

        {/* Failed Cross-Verify Plain-Language Error with Retry + Run Search Instead */}
        {failedVerify && !isLoadingSearch && !isLoadingVerify && (
          <div
            role="alert"
            className="p-5 rounded-xl bg-rose-950/40 border border-rose-800/80 text-rose-100 space-y-4 shadow-lg"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                <AlertCircle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <h3 className="font-serif font-bold text-base text-rose-200">
                    Cross-Verify could not complete for &ldquo;{failedVerify.claim}&rdquo;
                  </h3>
                  <p className="text-xs text-rose-200/90 font-sans leading-relaxed">
                    {failedVerify.message}
                  </p>
                  <p className="text-xs text-stone-400 font-sans">
                    No pre-saved placeholder dossier was substituted. You can retry Cross-Verify or
                    run a standard Search briefing instead.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setFailedVerify(null)}
                aria-label="Dismiss error"
                className="p-1 rounded-lg text-rose-300 hover:text-rose-100 hover:bg-rose-900/40 transition-colors cursor-pointer shrink-0"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2.5 pl-8">
              <button
                type="button"
                onClick={() =>
                  void handleCrossVerify(failedVerify.claim, failedVerify.category)
                }
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-stone-100 text-xs font-semibold uppercase tracking-wider transition-colors cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Retry</span>
              </button>
              <button
                type="button"
                onClick={() =>
                  void handleSearch(failedVerify.claim, failedVerify.category)
                }
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-stone-100 text-xs font-semibold uppercase tracking-wider transition-colors cursor-pointer"
              >
                <Globe className="w-3.5 h-3.5" />
                <span>Run Search instead</span>
              </button>
            </div>
          </div>
        )}

        {/* General Error Display (e.g. Search or Logout errors) */}
        {error && !isLoadingSearch && !isLoadingVerify && (
          <div
            role="alert"
            className="p-4 rounded-xl bg-rose-950/40 border border-rose-800/80 text-rose-200 flex items-start justify-between gap-3"
          >
            <div className="flex items-start gap-3">
              <AlertCircle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
              <div className="space-y-1 text-xs">
                <span className="font-bold text-rose-300 uppercase tracking-wider block font-mono">
                  Request Error
                </span>
                <p>{error}</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setError(null)}
              aria-label="Dismiss alert"
              className="p-1 rounded-lg text-rose-300 hover:text-rose-100 hover:bg-rose-900/40 transition-colors cursor-pointer shrink-0"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        )}

        {/* DEFAULT VIEW: Clean Search-First Landing State */}
        {activeView === 'landing' && !isLoadingSearch && !isLoadingVerify && (
          <LandingState onSelectExample={handleSelectExampleChip} />
        )}

        {/* VIEW 1: Universal Search Briefing */}
        {activeView === 'search' &&
          searchResult &&
          !isLoadingSearch &&
          !isLoadingVerify && (
            <div
              role="tabpanel"
              aria-labelledby={`${viewTabIdPrefix}-search`}
              className="space-y-8 animate-in fade-in duration-200"
            >
              <ErrorBoundary fallbackTitle="Failed to render search briefing">
                <Suspense
                  fallback={<LazyPanelFallback label="Loading search briefing..." />}
                >
                  <FastSearchResultsView
                    searchResult={searchResult}
                    onTriggerCrossVerify={(q) =>
                      void handleCrossVerify(q, selectedCategory)
                    }
                    onSelectRelatedTopic={(topic) =>
                      void handleSearch(topic, selectedCategory)
                    }
                    isLoadingVerify={isLoadingVerify}
                  />
                </Suspense>
              </ErrorBoundary>

              {chatPanel}
            </div>
          )}

        {/* VIEW 2: 4-Lens Cross-Verify Dossier (Evidence First) */}
        {activeView === 'verify' &&
          currentReport &&
          !isLoadingSearch &&
          !isLoadingVerify && (
            <div
              role="tabpanel"
              aria-labelledby={`${viewTabIdPrefix}-verify`}
              className="space-y-8 animate-in fade-in duration-200"
            >
              {/* Query Header Kicker */}
              <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-2 border-b border-stone-800 pb-3">
                <div className="space-y-1">
                  <span className="text-[11px] font-mono text-stone-400 uppercase tracking-widest block">
                    Cross-Verify Dossier · {currentReport.category}
                  </span>
                  <h1 className="font-serif font-bold text-2xl sm:text-3xl text-stone-100 tracking-tight">
                    &ldquo;{currentReport.query}&rdquo;
                  </h1>
                </div>
                <div className="text-xs font-mono text-stone-500">
                  Ref ID: <span className="text-stone-400">{currentReport.id}</span>
                </div>
              </div>

              {/* 1. Verdict Gauge */}
              <VerdictGauge
                verdict={currentReport.verdict}
                entityType={currentReport.entityType ?? undefined}
                quickKnowledgeSummary={currentReport.quickKnowledgeSummary ?? undefined}
              />

              {/* 2. Evidence First: 4-Lens Cross-Verify Breakdown */}
              <FourPillarsView
                pillars={currentReport.pillars}
                onSelectSource={(source) => setSelectedSourceForContext(source)}
              />

              {/* 3. Collapsed Retrieval Details / Coverage Strip */}
              <SearchOptimizationPanel
                query={currentReport.query}
                coverage={currentReport.coverage ?? undefined}
                pillars={currentReport.pillars}
                domainExpansion={currentReport.domainExpansion ?? undefined}
                telemetry={currentReport.searchOptimizationTelemetry ?? undefined}
              />

              {/* 4. Conditional Lazy Manuscript Map (chunk loads only when locations exist) */}
              {manuscriptLocations.length > 0 && (
                <ErrorBoundary fallbackTitle="Failed to render manuscript geo-locator map">
                  <Suspense
                    fallback={<LazyPanelFallback label="Loading manuscript atlas..." />}
                  >
                    <ManuscriptMapLocator locations={manuscriptLocations} />
                  </Suspense>
                </ErrorBoundary>
              )}

              {/* 5. Optional Supporting Panels (each returns null when empty) */}
              <RecommendedBooksPanel books={currentReport.recommendedBooks} />
              <InteractiveTimeline
                timeline={currentReport.timeline ?? []}
                reportId={currentReport.id}
              />
              <EtymologyPanel
                etymology={currentReport.etymologyAndLinguisticRoots ?? []}
              />
              <RigorAndCounterarguments
                criticalCounterarguments={currentReport.criticalCounterarguments ?? []}
                openScholarlyQuestions={currentReport.openScholarlyQuestions ?? []}
              />

              {/* 6. Follow-Up Chat */}
              {chatPanel}
            </div>
          )}
      </main>

      {/* Floating Side Chat Drawer Trigger — hidden until at least one chat session exists */}
      {chatSessions.length > 0 && (
        <button
          type="button"
          onClick={() => setIsChatDrawerOpen(true)}
          aria-haspopup="dialog"
          aria-expanded={isChatDrawerOpen}
          title="Open Researcher Chat History Drawer"
          className="fixed right-0 top-1/2 -translate-y-1/2 z-30 hidden md:flex flex-col items-center gap-1.5 px-2 py-3 rounded-l-xl bg-stone-900/95 hover:bg-amber-950/80 border border-r-0 border-amber-700/50 text-amber-300 shadow-xl transition-all cursor-pointer"
        >
          <MessageSquare className="w-4 h-4 text-amber-400" />
          <span
            className="text-[10px] font-mono uppercase tracking-widest"
            style={{ writingMode: 'vertical-rl' }}
          >
            Chat ({chatSessions.length})
          </span>
        </button>
      )}

      {/* Footer */}
      <footer className="border-t border-stone-800/80 bg-stone-950 py-8 text-xs text-stone-500 font-sans">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <span className="font-display font-semibold text-stone-300">
              PROPHECY ENGINE
            </span>
            <span>· Open-Corpus Search &amp; 4-Lens Cross-Verify</span>
          </div>
          <div className="text-stone-500 text-center sm:text-right">
            <span>
              Tiered source grounding · Explicit uncertainty · Open scholarly archives
            </span>
          </div>
        </div>
      </footer>

      {/* Multi-Session Chat History Drawer (<dialog>) — mounted only when a session exists */}
      {chatSessions.length > 0 && (
        <ChatHistoryDrawer
          isOpen={isChatDrawerOpen}
          onClose={() => setIsChatDrawerOpen(false)}
          sessions={chatSessions}
          activeSessionId={activeSession?.id || ''}
          onSelectSession={handleSelectChatSessionFromDrawer}
          onNewSession={handleNewChatSession}
          onDeleteSession={handleDeleteChatSession}
          onClearAll={handleClearAllChatSessions}
        />
      )}

      {/* Deep Source Context Modal */}
      <SourceContextModal
        source={selectedSourceForContext}
        onClose={() => setSelectedSourceForContext(null)}
      />

      {/* Source Hierarchy & Grounding Rules Guide Modal */}
      <HierarchyGuideModal
        isOpen={isHierarchyGuideOpen}
        onClose={() => setIsHierarchyGuideOpen(false)}
      />

      {/* Cookie Session Auth Modal */}
      <AuthLoginModal
        isOpen={isAuthModalOpen}
        onClose={() => {
          setIsAuthModalOpen(false);
          setAuthPromptReason(null);
        }}
        onAuthenticated={(status) => {
          setAuthStatus(status);
          setAuthPromptReason(null);
        }}
        authStatus={authStatus}
        promptReason={authPromptReason}
      />
    </div>
  );
}
