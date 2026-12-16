import React, { Suspense, useEffect, useId, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Globe,
  Languages,
  Layers,
  MessageSquare,
  RefreshCw,
  X,
} from 'lucide-react';
import { Navbar } from './components/Navbar';
import { SearchClaimBar } from './components/SearchClaimBar';
import { LiveWebSearch } from './components/LiveWebSearch';
import { VerdictGauge } from './components/VerdictGauge';
import { FourPillarsView } from './components/FourPillarsView';
import { PreferenceWeightSliders } from './components/PreferenceWeightSliders';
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
import type { LinguisticCacheEntry } from './components/LinguisticRootsPanel';
import {
  AuthSessionStatus,
  ChatSession,
  ClaimCategory,
  FastSearchResponse,
  FollowUpChatMessage,
  ProphecyReport,
  SourceCitation,
  VerifiedChatCitation,
} from './types/prophecy';
import { generateMarkdownReport, downloadFile } from './utils/exportDossier';
import { matchCuratedDossier, normalizeSlug } from './utils/matchCuratedDossier';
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
  LOCAL_STORAGE_KEY,
  loadSavedChatSessions,
  loadSavedHistory,
} from './utils/storageValidation';
import {
  clampText,
  MAX_CATEGORY_LEN,
  MAX_CHAT_SESSIONS,
  MAX_QUERY_LEN,
  MAX_SAVED_HISTORY_ITEMS,
} from './utils/validationLimits';

const ManuscriptMapLocator = React.lazy(() =>
  import('./components/ManuscriptMapLocator').then((m) => ({
    default: m.ManuscriptMapLocator,
  }))
);

const LinguisticRootsPanel = React.lazy(() =>
  import('./components/LinguisticRootsPanel').then((m) => ({
    default: m.LinguisticRootsPanel,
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

function makeInitialSession(
  topic: string,
  category: ClaimCategory,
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
        sanitizeHttpUrl(src.urlOrArchiveRef) ?? sanitizeHttpUrl(src.onlineSourceUrl);
      out.push({
        id: src.id,
        title: src.title,
        authorOrSource: src.authorOrSource,
        work: src.work,
        yearOrEra: src.yearOrEra,
        pillar: src.pillar || pk,
        tierLabel: src.tierLabel,
        stance: src.stance,
        excerpt: src.primaryExcerpt,
        url: safeUrl,
        sourcePlatform: src.sourcePlatform,
      });
    }
  }
  return out;
}

function extractSearchCitations(searchResult: FastSearchResponse): VerifiedChatCitation[] {
  const webCitations: VerifiedChatCitation[] = (searchResult.googleResults || []).map(
    (r, idx) => ({
      id: `web-${idx}`,
      title: r.title,
      sourcePlatform: r.sourceName,
      yearOrEra: r.dateOrYear,
      excerpt: r.snippet,
      url: sanitizeHttpUrl(r.url),
      pillar: 'web',
    })
  );
  const recCitations: VerifiedChatCitation[] = (searchResult.recommendedSources || []).map(
    (s, idx) => ({
      id: `rec-${idx}`,
      title: s.title,
      authorOrSource: s.author,
      work: s.work,
      sourcePlatform: s.type,
      excerpt: s.description,
      url: sanitizeHttpUrl(s.url),
      pillar: 'academic',
    })
  );
  return [...webCitations, ...recCitations];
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
  const curatedDossiersRef = useRef<ProphecyReport[] | null>(null);
  const linguisticCacheRef = useRef<Map<string, LinguisticCacheEntry>>(new Map());
  const evaluateAbortRef = useRef<AbortController | null>(null);
  const searchAbortRef = useRef<AbortController | null>(null);

  const [historyReports, setHistoryReports] = useState<ProphecyReport[]>(() =>
    loadSavedHistory()
  );
  const [currentReport, setCurrentReport] = useState<ProphecyReport | null>(
    () => loadSavedHistory()[0] ?? null
  );
  const [searchResult, setSearchResult] = useState<FastSearchResponse | null>(null);
  const [activeView, setActiveView] = useState<'verify' | 'search' | 'linguistic'>('verify');
  const [activeSubject, setActiveSubject] = useState<'report' | 'briefing'>('report');
  const [isLoadingSearch, setIsLoadingSearch] = useState<boolean>(false);
  const [isLoadingVerify, setIsLoadingVerify] = useState<boolean>(false);
  const [loadingStage, setLoadingStage] = useState<string>('');
  const [error, setError] = useState<string | null>(null);
  const [fallbackNotice, setFallbackNotice] = useState<string | null>(null);
  const [selectedCategory, setSelectedCategory] = useState<ClaimCategory>('Scriptural Concept');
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

  // Multi-session chat drawer state (validated and persisted in localStorage)
  const [chatSessions, setChatSessions] = useState<ChatSession[]>(() => {
    const saved = loadSavedChatSessions();
    if (saved.length > 0) return saved;
    const savedHistory = loadSavedHistory();
    if (savedHistory[0]) {
      return [
        makeInitialSession(
          savedHistory[0].query,
          savedHistory[0].category,
          savedHistory[0].id,
          savedHistory[0].verdict.executiveSummary,
          extractReportCitations(savedHistory[0])
        ),
      ];
    }
    return [];
  });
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

  // Dynamically load curated dossiers on mount so heavy static data is code-split
  useEffect(() => {
    let cancelled = false;
    import('./data/curatedDossiers')
      .then((mod) => {
        if (cancelled) return;
        const dossiers = mod.CURATED_DOSSIERS;
        curatedDossiersRef.current = dossiers;
        setHistoryReports((prev) => (prev.length > 0 ? prev : dossiers));
        const defaultDossier = dossiers[0];
        if (defaultDossier) {
          setCurrentReport((prev) => prev ?? defaultDossier);
          setChatSessions((prev) => {
            if (prev.length > 0) return prev;
            const initialSess = makeInitialSession(
              defaultDossier.query,
              defaultDossier.category,
              defaultDossier.id,
              defaultDossier.verdict.executiveSummary,
              extractReportCitations(defaultDossier)
            );
            setActiveSessionId(initialSess.id);
            return [initialSess];
          });
        }
      })
      .catch((err: unknown) => {
        console.error('Failed to load curated dossiers bundle:', err);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  // Abort any in-flight evaluation or search request on unmount
  useEffect(() => {
    return () => {
      evaluateAbortRef.current?.abort();
      searchAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (chatSessions.length === 0) return;
    try {
      localStorage.setItem(
        CHAT_SESSIONS_STORAGE_KEY,
        JSON.stringify(chatSessions.slice(0, MAX_CHAT_SESSIONS))
      );
    } catch (e) {
      console.error('Failed to persist chat sessions:', e);
    }
  }, [chatSessions]);

  const saveToHistory = (report: ProphecyReport) => {
    setHistoryReports((prev) => {
      const filtered = prev.filter(
        (r) => r.query.toLowerCase() !== report.query.toLowerCase()
      );
      const updated = [report, ...filtered].slice(0, MAX_SAVED_HISTORY_ITEMS);
      try {
        localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify(updated));
      } catch (e) {
        console.error('Failed to save to localStorage:', e);
      }
      return updated;
    });
  };

  // Keep search briefing context active when switching between Search Briefing and Linguistic Roots
  const usingBriefing =
    activeView === 'search' || (activeView === 'linguistic' && activeSubject === 'briefing');
  const effectiveSubject: 'report' | 'briefing' =
    usingBriefing && searchResult ? 'briefing' : 'report';

  const activeReportId =
    effectiveSubject === 'briefing' && searchResult
      ? searchResult.reportId || `search-${normalizeSlug(searchResult.query)}`
      : currentReport?.id ||
        (searchResult
          ? searchResult.reportId || `search-${normalizeSlug(searchResult.query)}`
          : 'default-session');

  const activeTopic =
    effectiveSubject === 'briefing' && searchResult
      ? searchResult.query
      : currentReport?.query || searchResult?.query || 'General Historical Inquiry';

  const activeCategory: ClaimCategory =
    effectiveSubject === 'report' && currentReport
      ? currentReport.category
      : selectedCategory;

  const activeContextSummary =
    effectiveSubject === 'briefing' && searchResult
      ? searchResult.summary
      : currentReport?.verdict.executiveSummary || searchResult?.summary;

  const activeVerifiedCitations =
    effectiveSubject === 'briefing' && searchResult
      ? extractSearchCitations(searchResult)
      : extractReportCitations(currentReport);

  const activeSession =
    chatSessions.find((s) => s.id === activeSessionId) ||
    chatSessions.find((s) => s.reportId === activeReportId) ||
    chatSessions[0] ||
    makeInitialSession(
      activeTopic,
      activeCategory,
      activeReportId,
      activeContextSummary,
      activeVerifiedCitations
    );

  const ensureSessionForReport = (
    reportId: string,
    topic: string,
    category: ClaimCategory,
    contextSummary?: string,
    verifiedCitations?: VerifiedChatCitation[]
  ) => {
    const normTopic = topic.trim().toLowerCase();
    const existing = chatSessions.find(
      (s) =>
        s.reportId === reportId ||
        (!s.reportId && s.topic.trim().toLowerCase() === normTopic)
    );
    if (existing) {
      if (
        !existing.reportId ||
        (!existing.contextSummary && contextSummary) ||
        (!existing.verifiedCitations &&
          verifiedCitations &&
          verifiedCitations.length > 0)
      ) {
        setChatSessions((prev) =>
          prev.map((s) =>
            s.id === existing.id
              ? {
                  ...s,
                  reportId: s.reportId || reportId,
                  contextSummary: s.contextSummary ?? contextSummary,
                  verifiedCitations:
                    s.verifiedCitations ??
                    (verifiedCitations && verifiedCitations.length > 0
                      ? verifiedCitations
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
      topic,
      category,
      reportId,
      contextSummary,
      verifiedCitations
    );
    setChatSessions((prev) => [created, ...prev].slice(0, MAX_CHAT_SESSIONS));
    setActiveSessionId(created.id);
  };

  useEffect(() => {
    if (!currentReport && !searchResult) return;
    ensureSessionForReport(
      activeReportId,
      activeTopic,
      activeCategory,
      activeContextSummary,
      activeVerifiedCitations
    );
    // Switch or create chat session strictly when activeReportId changes; never wipe on activeTopic changes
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
    const created = makeInitialSession(
      activeTopic,
      activeCategory,
      activeReportId,
      activeContextSummary,
      activeVerifiedCitations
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
        const fresh = makeInitialSession(
          activeTopic,
          activeCategory,
          activeReportId,
          activeContextSummary,
          activeVerifiedCitations
        );
        setActiveSessionId(fresh.id);
        return [fresh];
      }
      if (activeSessionId === sessionId) {
        setActiveSessionId(remaining[0].id);
      }
      return remaining;
    });
  };

  const handleClearAllChatSessions = () => {
    const fresh = makeInitialSession(
      activeTopic,
      activeCategory,
      activeReportId,
      activeContextSummary,
      activeVerifiedCitations
    );
    setChatSessions([fresh]);
    setActiveSessionId(fresh.id);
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

  // 1. "Search" button action: Fast Gemini Knowledge Briefing & recommended sources
  const handleSearch = async (query: string, category: ClaimCategory) => {
    const clampedQuery = clampText(query.trim(), MAX_QUERY_LEN);
    const clampedCategory = clampText(category, MAX_CATEGORY_LEN) as ClaimCategory;
    if (clampedQuery.length < 2) return;

    searchAbortRef.current?.abort();
    const controller = new AbortController();
    searchAbortRef.current = controller;

    setError(null);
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

      const data = (await response.json()) as { searchResult?: FastSearchResponse };
      if (!data.searchResult) {
        throw new Error('Received invalid search result from engine.');
      }

      if (controller.signal.aborted) return;
      setSearchResult(data.searchResult);
      setActiveSubject('briefing');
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
          : 'Failed to complete knowledge briefing search.';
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

  // 2. "Cross-Verify" button action: 4-Pillar Epistemic Evaluation + Real SSE Streaming
  const handleCrossVerify = async (claim: string, category: ClaimCategory) => {
    const clampedClaim = clampText(claim.trim(), MAX_QUERY_LEN);
    const clampedCategory = clampText(category, MAX_CATEGORY_LEN) as ClaimCategory;
    if (clampedClaim.length < 3) return;

    evaluateAbortRef.current?.abort();
    const controller = new AbortController();
    evaluateAbortRef.current = controller;

    setError(null);
    setFallbackNotice(null);
    setIsLoadingVerify(true);
    setLoadingStage('Connecting to 4-pillar epistemic verification stream...');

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
          `Evaluation failed with status ${response.status}`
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
                'Evaluation stream failed.'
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
          throw new Error('Evaluation stream ended before returning a dossier.');
        }
      } else {
        const data = (await response.json()) as { report?: ProphecyReport };
        if (!data.report) {
          throw new Error('Received invalid report format from evaluation server.');
        }
        resolvedReport = data.report;
      }

      if (controller.signal.aborted) return;

      setCurrentReport(resolvedReport);
      saveToHistory(resolvedReport);
      setFallbackNotice(null);
      setActiveSubject('report');
      setActiveView('verify');
    } catch (err: unknown) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      console.error('Cross-verification request error:', err);
      const errMessage =
        err instanceof Error
          ? err.message
          : 'Live evaluation service unreachable.';

      let dossiers = curatedDossiersRef.current;
      if (!dossiers) {
        try {
          const mod = await import('./data/curatedDossiers');
          dossiers = mod.CURATED_DOSSIERS;
          curatedDossiersRef.current = dossiers;
        } catch {
          dossiers = [];
        }
      }

      const matched = matchCuratedDossier(clampedClaim, dossiers, 0.75);
      if (matched) {
        setCurrentReport(matched);
        saveToHistory(matched);
        setFallbackNotice(
          `Live verification unavailable (${errMessage}). Showing cached curated archive dossier for "${matched.query}" instead of fresh retrieval.`
        );
        setActiveSubject('report');
        setActiveView('verify');
      } else {
        setError(
          errMessage ||
            'Failed to synthesize 4-pillar cross-evaluation. Please try a different query.'
        );
      }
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

  const selectWorkspaceTab = (tabKey: 'verify' | 'search' | 'linguistic') => {
    if (tabKey === 'verify') {
      setActiveSubject('report');
    } else if (tabKey === 'search') {
      setActiveSubject('briefing');
    }
    setActiveView(tabKey);
  };

  const availableTabs: {
    key: 'verify' | 'search' | 'linguistic';
    label: string;
    icon: typeof Layers;
    activeCls: string;
    iconCls: string;
  }[] = [
    ...(currentReport
      ? [
          {
            key: 'verify' as const,
            label: '4-Pillar Cross-Evaluation',
            icon: Layers,
            activeCls: 'bg-amber-950/80 text-amber-300 border border-amber-700/80 shadow-sm',
            iconCls: 'text-amber-400',
          },
        ]
      : []),
    ...(searchResult
      ? [
          {
            key: 'search' as const,
            label: 'Google Search & Sources',
            icon: Globe,
            activeCls: 'bg-sky-950/80 text-sky-300 border border-sky-700/80 shadow-sm',
            iconCls: 'text-sky-400',
          },
        ]
      : []),
    ...(currentReport || searchResult
      ? [
          {
            key: 'linguistic' as const,
            label: 'Linguistic Roots & Drift',
            icon: Languages,
            activeCls: 'bg-emerald-950/80 text-emerald-300 border border-emerald-700/80 shadow-sm',
            iconCls: 'text-emerald-400',
          },
        ]
      : []),
  ];

  const handleViewTabKeyDown = (e: React.KeyboardEvent, idx: number) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    e.preventDefault();
    const nextIdx =
      e.key === 'ArrowRight'
        ? (idx + 1) % availableTabs.length
        : (idx - 1 + availableTabs.length) % availableTabs.length;
    selectWorkspaceTab(availableTabs[nextIdx].key);
    viewTabRefs.current[nextIdx]?.focus();
  };

  const boundChatReportId = activeSession.reportId || activeReportId;
  const boundChatTopic = activeSession.topic;
  const boundChatCategory = activeSession.category;
  const boundChatContextSummary =
    activeSession.contextSummary ??
    (activeSession.reportId === activeReportId ? activeContextSummary : undefined);
  const boundChatVerifiedCitations =
    activeSession.verifiedCitations ??
    (activeSession.reportId === activeReportId ? activeVerifiedCitations : []);

  const chatPanel = (
    <ErrorBoundary fallbackTitle="Failed to render follow-up chat engine">
      <Suspense fallback={<LazyPanelFallback label="Loading follow-up chat engine..." />}>
        <FollowUpChatEngine
          reportId={boundChatReportId}
          activeTopic={boundChatTopic}
          category={boundChatCategory}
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
  );

  return (
    <div className="min-h-screen bg-stone-950 text-stone-100 flex flex-col font-sans selection:bg-amber-900/40 selection:text-amber-200">
      {/* Top Academic Navigation */}
      <Navbar
        onOpenHierarchyGuide={() => setIsHierarchyGuideOpen(true)}
        onExportMarkdown={handleExportMarkdown}
        onPrintReport={handlePrint}
        historyReports={historyReports}
        onSelectHistoricalReport={(rep) => {
          setCurrentReport(rep);
          setFallbackNotice(null);
          setActiveSubject('report');
          setActiveView('verify');
        }}
        currentReport={currentReport}
        chatSessionCount={chatSessions.length}
        isChatDrawerOpen={isChatDrawerOpen}
        onOpenChatDrawer={() => setIsChatDrawerOpen(true)}
        authStatus={authStatus}
        onOpenAuthModal={() => setIsAuthModalOpen(true)}
        onLogout={() => void handleLogout()}
      />

      {/* Main Investigative Content Area */}
      <main className="flex-1 max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6 w-full">
        {/* Universal Search & Verification Engine Input Bar */}
        <SearchClaimBar
          onSearch={(q, cat) => void handleSearch(q, cat)}
          onCrossVerify={(c, cat) => void handleCrossVerify(c, cat)}
          isLoadingSearch={isLoadingSearch}
          isLoadingVerify={isLoadingVerify}
          selectedCategory={selectedCategory}
          onSelectCategory={(cat) => setSelectedCategory(cat)}
        />

        {/* Live internet search (SerpApi via FastAPI /api/v1/search/web) */}
        <LiveWebSearch />

        {/* View Switcher Tablist: 4-Pillar Cross-Evaluation | Google Search & Sources | Linguistic Roots & Drift */}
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
                    onClick={() => selectWorkspaceTab(tab.key)}
                    onKeyDown={(e) => handleViewTabKeyDown(e, idx)}
                    className={`prophecy-tab px-4 py-2 rounded-lg text-xs font-semibold uppercase tracking-wider flex items-center gap-2 transition-all whitespace-nowrap cursor-pointer ${
                      isSelected
                        ? tab.activeCls
                        : 'text-stone-400 hover:text-stone-200 hover:bg-stone-900/60'
                    }`}
                  >
                    <Icon className={`w-3.5 h-3.5 ${tab.iconCls}`} />
                    <span>{tab.label}</span>
                  </button>
                );
              })}
            </div>

            {/* Quick Context Pill */}
            <div className="hidden sm:flex items-center gap-2 text-[11px] font-mono text-stone-500 shrink-0">
              {activeView === 'search' ? (
                <span className="text-sky-400/80">Knowledge Briefing Mode</span>
              ) : activeView === 'linguistic' ? (
                <span className="text-emerald-400/80">Diachronic Philology Mode</span>
              ) : (
                <span className="text-amber-400/80">4-Pillar Epistemic Verification Mode</span>
              )}
            </div>
          </div>
        )}

        {/* Loading Indicator for Google Search Mode */}
        {isLoadingSearch && (
          <div className="rounded-xl border border-stone-800 bg-stone-900/90 p-8 text-center space-y-4 shadow-xl animate-in fade-in duration-200">
            <RefreshCw className="w-8 h-8 text-sky-400 animate-spin mx-auto" />
            <div className="space-y-1">
              <h4 className="font-serif font-bold text-lg text-stone-200">
                Searching Knowledge Archives
              </h4>
              <p className="text-xs font-mono text-sky-400">
                Retrieving web sources, scholarly monographs, and Gemini knowledge briefing...
              </p>
            </div>
          </div>
        )}

        {/* Loading Indicator for 4-Pillar Cross-Verification Mode */}
        {isLoadingVerify && (
          <div className="rounded-xl border border-stone-800 bg-stone-900/90 p-8 text-center space-y-4 shadow-xl animate-in fade-in duration-300">
            <RefreshCw className="w-8 h-8 text-amber-500 animate-spin mx-auto" />
            <div className="space-y-1">
              <h4 className="font-serif font-bold text-lg text-stone-200">
                Executing 4-Pillar Cross-Evaluation
              </h4>
              <p className="text-xs font-mono text-amber-400">
                {loadingStage || 'Auditing primary manuscripts, cuneiform, and scripture...'}
              </p>
              <p className="text-[11px] text-stone-500 font-sans max-w-lg mx-auto pt-1">
                Auditing cuneiform tablets, canonical scripture, peer-reviewed science, and esoteric origins under strict source hierarchy.
              </p>
            </div>
          </div>
        )}

        {/* Error Display */}
        {error && !isLoadingSearch && !isLoadingVerify && (
          <div
            role="alert"
            className="p-4 rounded-xl bg-rose-950/40 border border-rose-800/80 text-rose-200 flex items-start gap-3"
          >
            <AlertCircle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
            <div className="space-y-1 text-xs">
              <span className="font-bold text-rose-300 uppercase tracking-wider block font-mono">
                Investigation Alert
              </span>
              <p>{error}</p>
            </div>
          </div>
        )}

        {/* Explicit Curated Archive Fallback Banner */}
        {fallbackNotice && !isLoadingSearch && !isLoadingVerify && (
          <div
            role="status"
            aria-live="polite"
            className="p-4 rounded-xl bg-amber-950/50 border border-amber-700/70 text-amber-100 flex items-start justify-between gap-3 shadow-lg"
          >
            <div className="flex items-start gap-3">
              <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
              <div className="space-y-1 text-xs">
                <span className="font-bold text-amber-300 uppercase tracking-wider block font-mono">
                  Curated Archive Fallback Active
                </span>
                <p className="text-amber-100/90 leading-relaxed">{fallbackNotice}</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setFallbackNotice(null)}
              aria-label="Dismiss fallback notice"
              className="p-1 rounded-lg text-amber-300 hover:text-amber-100 hover:bg-amber-900/50 transition-colors cursor-pointer shrink-0"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        )}

        {/* Brief Initial Dossier Loading Card */}
        {activeView === 'verify' &&
          !currentReport &&
          !isLoadingSearch &&
          !isLoadingVerify &&
          !error && (
            <LazyPanelFallback label="Loading curated archival dossiers..." />
          )}

        {/* VIEW 1: Fast Google Search & Gemini Knowledge Briefing */}
        {activeView === 'search' && searchResult && !isLoadingSearch && !isLoadingVerify && (
          <div
            role="tabpanel"
            aria-labelledby={`${viewTabIdPrefix}-search`}
            className="space-y-8 animate-in fade-in duration-200"
          >
            <ErrorBoundary fallbackTitle="Failed to render knowledge briefing">
              <Suspense fallback={<LazyPanelFallback label="Loading knowledge briefing view..." />}>
                <FastSearchResultsView
                  searchResult={searchResult}
                  onTriggerCrossVerify={(q) => void handleCrossVerify(q, selectedCategory)}
                  onSelectRelatedTopic={(topic) => void handleSearch(topic, selectedCategory)}
                  isLoadingVerify={isLoadingVerify}
                />
              </Suspense>
            </ErrorBoundary>

            {chatPanel}
          </div>
        )}

        {/* VIEW 2: Full 4-Pillar Cross-Evaluation Dossier */}
        {activeView === 'verify' && currentReport && !isLoadingSearch && !isLoadingVerify && (
          <div
            role="tabpanel"
            aria-labelledby={`${viewTabIdPrefix}-verify`}
            className="space-y-8 animate-in fade-in duration-200"
          >
            {/* Query Header Kicker */}
            <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-2 border-b border-stone-800 pb-3">
              <div className="space-y-1">
                <span className="text-[11px] font-mono text-stone-400 uppercase tracking-widest block">
                  Active Investigation Dossier · {currentReport.category}
                </span>
                <h1 className="font-serif font-bold text-2xl sm:text-3xl text-stone-100 tracking-tight">
                  "{currentReport.query}"
                </h1>
              </div>
              <div className="text-xs font-mono text-stone-500">
                Ref ID: <span className="text-stone-400">{currentReport.id}</span>
              </div>
            </div>

            {/* Verdict Gauge */}
            <VerdictGauge
              verdict={currentReport.verdict}
              entityType={currentReport.entityType}
              quickKnowledgeSummary={currentReport.quickKnowledgeSummary}
            />

            {/* 4-Stage Search Optimization Telemetry */}
            <SearchOptimizationPanel
              query={currentReport.query}
              domainExpansion={currentReport.domainExpansion}
              telemetry={currentReport.searchOptimizationTelemetry}
            />

            {/* Domain Weighting Sliders & Live Verify-Myth Sync (isolated weight state) */}
            <PreferenceWeightSliders
              key={currentReport.id}
              reportId={currentReport.id}
              activeQuery={currentReport.query}
              pillars={currentReport.pillars}
            />

            {/* 4-Pillar Comparison View */}
            <FourPillarsView
              pillars={currentReport.pillars}
              onSelectSource={(source) => setSelectedSourceForContext(source)}
            />

            {/* Physical Manuscript Geo-Locator World Map (Code-Split) */}
            <ErrorBoundary fallbackTitle="Failed to render manuscript geo-locator map">
              <Suspense fallback={<LazyPanelFallback label="Loading world manuscript atlas..." />}>
                <ManuscriptMapLocator
                  locations={currentReport.physicalManuscriptLocations || []}
                />
              </Suspense>
            </ErrorBoundary>

            {/* Recommended Scholarly Book References */}
            <RecommendedBooksPanel books={currentReport.recommendedBooks} />

            {/* Interactive Timeline of Historical Evolution */}
            <InteractiveTimeline timeline={currentReport.timeline} reportId={currentReport.id} />

            {/* Linguistic Roots & Semantic Drift Summary */}
            <EtymologyPanel etymology={currentReport.etymologyAndLinguisticRoots} />

            {/* Scholarly Rigor, Critical Counterarguments, & Open Questions */}
            <RigorAndCounterarguments
              criticalCounterarguments={currentReport.criticalCounterarguments}
              openScholarlyQuestions={currentReport.openScholarlyQuestions}
            />

            {/* Personalized Follow-Up Chat Engine */}
            {chatPanel}
          </div>
        )}

        {/* VIEW 3: Linguistic Roots & Semantic Drift Tab */}
        {activeView === 'linguistic' && !isLoadingSearch && !isLoadingVerify && (
          <div
            role="tabpanel"
            aria-labelledby={`${viewTabIdPrefix}-linguistic`}
            className="space-y-8 animate-in fade-in duration-200"
          >
            <ErrorBoundary fallbackTitle="Failed to render diachronic philology panel">
              <Suspense fallback={<LazyPanelFallback label="Loading diachronic philology engine..." />}>
                <LinguisticRootsPanel
                  activeTopic={activeTopic}
                  category={activeCategory}
                  fallbackEtymology={
                    effectiveSubject === 'report'
                      ? currentReport?.etymologyAndLinguisticRoots
                      : undefined
                  }
                  cacheMap={linguisticCacheRef.current}
                />
              </Suspense>
            </ErrorBoundary>

            {chatPanel}
          </div>
        )}
      </main>

      {/* Floating Side Chat Drawer Trigger */}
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

      {/* Footer */}
      <footer className="border-t border-stone-800/80 bg-stone-950 py-8 text-xs text-stone-500 font-sans">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <span className="font-display font-semibold text-stone-300">PROPHECY ENGINE</span>
            <span>· Academic Cross-Evaluation Platform</span>
          </div>
          <div className="text-stone-500 text-center sm:text-right">
            <span>Rigorous source hierarchy · Anti-hallucination context preservation · Non-falsifiability guardrails</span>
          </div>
        </div>
      </footer>

      {/* Multi-Session Chat History Drawer (<dialog>) */}
      <ChatHistoryDrawer
        isOpen={isChatDrawerOpen}
        onClose={() => setIsChatDrawerOpen(false)}
        sessions={chatSessions}
        activeSessionId={activeSession.id}
        onSelectSession={(id) => {
          setActiveSessionId(id);
          setIsChatDrawerOpen(false);
        }}
        onNewSession={handleNewChatSession}
        onDeleteSession={handleDeleteChatSession}
        onClearAll={handleClearAllChatSessions}
      />

      {/* Deep Source Context Modal */}
      <SourceContextModal
        source={selectedSourceForContext}
        onClose={() => setSelectedSourceForContext(null)}
      />

      {/* Source Hierarchy & Rules Guide Modal */}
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
