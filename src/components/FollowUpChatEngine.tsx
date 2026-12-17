import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useChat } from '@ai-sdk/react';
import { DefaultChatTransport, type UIMessage } from 'ai';
import {
  MessageSquare,
  Send,
  Sparkles,
  User,
  RefreshCw,
  Trash2,
  Compass,
  Plus,
  PanelRightOpen,
  ExternalLink,
  BookOpen,
  Square,
} from 'lucide-react';
import type {
  ChatSession,
  ClaimCategory,
  FollowUpChatMessage,
  FollowUpSourceLink,
  VerifiedChatCitation,
} from '../types/prophecy';
import { apiFetch, extractApiError } from '../utils/apiClient';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';
import {
  clampText,
  MAX_CATEGORY_LEN,
  MAX_CHAT_QUESTION_LEN,
  MAX_CHAT_TURN_LEN,
  MAX_CONTEXT_SUMMARY_LEN,
  MAX_QUERY_LEN,
  MAX_REPORT_ID_LEN,
} from '../utils/validationLimits';
import { SafeMarkdown } from './SafeMarkdown';

export interface FollowUpChatEngineProps {
  reportId: string;
  activeTopic: string;
  category: ClaimCategory | (string & {});
  mode?: 'search' | 'dossier';
  contextSummary?: string;
  verifiedCitations?: VerifiedChatCitation[];
  activeSession: ChatSession;
  sessionCount: number;
  onAppendMessage: (sessionId: string, msg: FollowUpChatMessage) => void;
  onNewSession: () => void;
  onClearSession: (sessionId: string) => void;
  onOpenDrawer: () => void;
}

function toUiMessages(messages: FollowUpChatMessage[]): UIMessage[] {
  return messages.map((msg) => {
    const parts: UIMessage['parts'] = [{ type: 'text', text: msg.content }];
    if (msg.role === 'assistant' && Array.isArray(msg.sources)) {
      for (const src of msg.sources) {
        const safeUrl = sanitizeHttpUrl(src.url);
        if (safeUrl) {
          parts.push({
            type: 'source-url',
            sourceId: `${msg.id}-${safeUrl}`,
            url: safeUrl,
            title: src.title,
          });
        }
      }
    }
    return {
      id: msg.id,
      role: msg.role,
      parts,
    };
  });
}

function extractMessageText(message: UIMessage): string {
  if (!Array.isArray(message.parts)) return '';
  return message.parts
    .filter(
      (part): part is Extract<UIMessage['parts'][number], { type: 'text' }> =>
        part.type === 'text' && typeof part.text === 'string'
    )
    .map((part) => part.text)
    .join('');
}

function describeCitationNote(citation?: VerifiedChatCitation): string {
  if (!citation) return '';
  if (citation.groundingTier === 'Verified Direct Quote') {
    return citation.pillar
      ? `Verified direct quote (${citation.pillar}).`
      : 'Verified direct quote from retrieved full text.';
  }
  if (citation.groundingTier === 'Grounded Summary (Abstract/Snippet Only)') {
    return citation.pillar
      ? `Grounded summary from retrieved abstract/snippet (${citation.pillar}).`
      : 'Grounded summary from retrieved abstract or snippet.';
  }
  if (citation.pillar) {
    return `Cited from ${citation.pillar} sources.`;
  }
  return '';
}

function extractMessageSources(
  message: UIMessage,
  persistedMessage?: FollowUpChatMessage,
  verifiedCitations?: VerifiedChatCitation[]
): FollowUpSourceLink[] {
  const fromParts: FollowUpSourceLink[] = [];
  const seenUrls = new Set<string>();

  if (Array.isArray(message.parts)) {
    for (const part of message.parts) {
      if (part.type !== 'source-url') continue;
      const safeUrl = sanitizeHttpUrl(part.url);
      if (!safeUrl) continue;
      const normUrl = safeUrl.toLowerCase();
      if (seenUrls.has(normUrl)) continue;
      seenUrls.add(normUrl);

      const matchedCitation = verifiedCitations?.find(
        (c) => sanitizeHttpUrl(c.url)?.toLowerCase() === normUrl
      );
      const sourceName = (
        matchedCitation?.sourcePlatform ||
        matchedCitation?.work ||
        matchedCitation?.authorOrSource ||
        'Retrieved Source'
      ).trim();

      fromParts.push({
        title: (part.title || matchedCitation?.title || sourceName).trim(),
        url: safeUrl,
        sourceName,
        interpretationNote: describeCitationNote(matchedCitation),
      });
    }
  }

  if (fromParts.length > 0) {
    return fromParts;
  }

  if (persistedMessage?.sources && persistedMessage.sources.length > 0) {
    return persistedMessage.sources.filter((src) => Boolean(sanitizeHttpUrl(src.url)));
  }

  return [];
}

function boundUiMessagesForRequest(messages: UIMessage[]): UIMessage[] {
  return messages.slice(-10).map((msg) => ({
    ...msg,
    parts: (msg.parts || [])
      .filter((part) => part.type === 'text')
      .map((part) =>
        part.type === 'text'
          ? {
              ...part,
              text: clampText(part.text, MAX_CHAT_TURN_LEN),
            }
          : part
      ),
  }));
}

function boundVerifiedCitations(
  citations?: VerifiedChatCitation[]
): VerifiedChatCitation[] {
  if (!Array.isArray(citations)) return [];
  return citations.slice(0, 32).map((c) => ({
    ...(c.id ? { id: clampText(c.id, 120) } : {}),
    title: clampText(c.title || '', 500),
    ...(c.authorOrSource ? { authorOrSource: clampText(c.authorOrSource, 500) } : {}),
    ...(c.work ? { work: clampText(c.work, 500) } : {}),
    ...(c.yearOrEra ? { yearOrEra: clampText(c.yearOrEra, 500) } : {}),
    ...(c.pillar ? { pillar: clampText(c.pillar, 120) } : {}),
    ...(c.tierLabel ? { tierLabel: clampText(c.tierLabel, 120) } : {}),
    ...(c.stance ? { stance: clampText(c.stance, 120) } : {}),
    ...(c.groundingTier ? { groundingTier: c.groundingTier } : {}),
    ...(c.contentGranularity ? { contentGranularity: c.contentGranularity } : {}),
    ...(c.excerpt ? { excerpt: clampText(c.excerpt, 2000) } : {}),
    ...(c.url ? { url: clampText(c.url, 2000) } : {}),
    ...(c.sourcePlatform ? { sourcePlatform: clampText(c.sourcePlatform, 500) } : {}),
  }));
}

const FollowUpChatThread: React.FC<FollowUpChatEngineProps> = ({
  reportId,
  activeTopic,
  category,
  mode = 'dossier',
  contextSummary,
  verifiedCitations,
  activeSession,
  sessionCount,
  onAppendMessage,
  onNewSession,
  onClearSession,
  onOpenDrawer,
}) => {
  const [inputQuestion, setInputQuestion] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const syncedAssistantIdsRef = useRef<Set<string>>(
    new Set(activeSession.messages.filter((m) => m.role === 'assistant').map((m) => m.id))
  );

  const initialMessages = useMemo(
    () => toUiMessages(activeSession.messages),
    // Initialize once per mounted session thread (keyed by activeSession.id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [activeSession.id]
  );

  const persistedById = useMemo(() => {
    const map = new Map<string, FollowUpChatMessage>();
    for (const m of activeSession.messages) {
      map.set(m.id, m);
    }
    return map;
  }, [activeSession.messages]);

  const contextPayloadRef = useRef({
    reportId,
    activeTopic,
    category,
    contextSummary,
    verifiedCitations,
  });
  contextPayloadRef.current = {
    reportId,
    activeTopic,
    category,
    contextSummary,
    verifiedCitations,
  };

  const transport = useMemo(
    () =>
      new DefaultChatTransport<UIMessage>({
        api: '/api/v1/chat',
        credentials: 'include',
        fetch: async (input, init) => {
          const response = await apiFetch(input, init);
          if (!response.ok) {
            const msg = await extractApiError(
              response,
              `Chat request failed (${response.status})`
            );
            throw new Error(msg);
          }
          return response;
        },
        prepareSendMessagesRequest: ({ id, messages, trigger, messageId }) => {
          const ctx = contextPayloadRef.current;
          const clampedTopic = clampText(ctx.activeTopic.trim(), MAX_QUERY_LEN);
          return {
            body: {
              id,
              reportId: clampText(ctx.reportId.trim(), MAX_REPORT_ID_LEN),
              activeTopic: clampedTopic,
              topicOrClaim: clampedTopic,
              category: clampText(ctx.category, MAX_CATEGORY_LEN),
              ...(ctx.contextSummary
                ? {
                    contextSummary: clampText(
                      ctx.contextSummary,
                      MAX_CONTEXT_SUMMARY_LEN
                    ),
                  }
                : {}),
              verifiedCitations: boundVerifiedCitations(ctx.verifiedCitations),
              messages: boundUiMessagesForRequest(messages),
              trigger,
              ...(messageId ? { messageId } : {}),
            },
          };
        },
      }),
    []
  );

  const sessionId = activeSession.id;

  const {
    messages: uiMessages,
    setMessages,
    sendMessage,
    status,
    stop,
    error: streamError,
    clearError,
  } = useChat<UIMessage>({
    id: sessionId,
    messages: initialMessages,
    transport,
    onFinish: ({ message, isAbort, isError }) => {
      if (isAbort || isError) return;
      const assistantText = extractMessageText(message).trim();
      if (!assistantText) return;
      const assistantId = message.id || `assistant-${Date.now()}`;
      if (syncedAssistantIdsRef.current.has(assistantId)) return;
      syncedAssistantIdsRef.current.add(assistantId);

      const sources = extractMessageSources(
        message,
        undefined,
        contextPayloadRef.current.verifiedCitations
      );

      onAppendMessage(sessionId, {
        id: assistantId,
        role: 'assistant',
        content: assistantText,
        sources: sources.length > 0 ? sources : undefined,
        timestamp: new Date().toISOString(),
      });
    },
    onError: (err) => {
      setLocalError(
        err.message || 'Unable to generate follow-up response. Please try again.'
      );
    },
  });

  const isLoading = status === 'submitted' || status === 'streaming';
  const displayedError = localError || streamError?.message || null;

  useEffect(() => {
    return () => {
      void stop();
    };
  }, [stop]);

  useEffect(() => {
    if (activeSession.messages.length === 0 && uiMessages.length > 0 && status === 'ready') {
      syncedAssistantIdsRef.current.clear();
      setMessages([]);
    }
  }, [activeSession.messages.length, uiMessages.length, status, setMessages]);

  useEffect(() => {
    if (uiMessages.length > 0 && messagesEndRef.current?.scrollIntoView) {
      messagesEndRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [uiMessages.length, isLoading]);

  const shortTopic = `${activeTopic.slice(0, 45)}${activeTopic.length > 45 ? '...' : ''}`;
  const suggestedPrompts =
    mode === 'search'
      ? [
          `Can you summarize the key evidence behind "${shortTopic}"?`,
          'Which retrieved source provides the strongest primary detail here?',
          'What are the main open questions or caveats in these sources?',
          'Can you explain the technical or historical background more simply?',
        ]
      : [
          `What is the earliest historical evidence for "${shortTopic}"?`,
          'Where do the four lenses agree or disagree on this claim?',
          'Which citations are verified direct quotes versus abstract summaries?',
          'What are the strongest academic counterarguments or open questions?',
        ];

  const handleSendQuestion = async (questionText?: string) => {
    const q = clampText((questionText ?? inputQuestion).trim(), MAX_CHAT_QUESTION_LEN);
    if (q.length < 2 || isLoading) return;

    setLocalError(null);
    clearError();

    if (!questionText) {
      setInputQuestion('');
    }

    const userMsg: FollowUpChatMessage = {
      id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      role: 'user',
      content: q,
      timestamp: new Date().toISOString(),
    };
    onAppendMessage(sessionId, userMsg);

    try {
      await sendMessage({ text: q });
    } catch (err: unknown) {
      const message =
        err instanceof Error
          ? err.message
          : 'Unable to generate follow-up response. Please try again.';
      setLocalError(message);
    }
  };

  const handleClearThread = () => {
    void stop();
    clearError();
    setLocalError(null);
    syncedAssistantIdsRef.current.clear();
    setMessages([]);
    onClearSession(sessionId);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void handleSendQuestion();
    }
  };

  return (
    <section className="rounded-xl border border-amber-700/40 bg-stone-900/90 shadow-2xl overflow-hidden">
      {/* Header Banner */}
      <div className="px-5 py-4 bg-gradient-to-r from-stone-950 via-stone-900 to-amber-950/30 border-b border-stone-800 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="px-2 py-0.5 rounded bg-amber-950/80 border border-amber-700/60 text-[10px] font-mono uppercase tracking-widest text-amber-300 flex items-center gap-1.5">
              <MessageSquare className="w-3 h-3 text-amber-400" />
              Follow-Up Chat
            </span>
            <span className="px-2 py-0.5 rounded bg-stone-950 border border-stone-800 text-[10px] font-mono text-stone-300 max-w-[220px] truncate">
              {activeSession.title}
            </span>
            {verifiedCitations && verifiedCitations.length > 0 && (
              <span className="px-2 py-0.5 rounded bg-emerald-950/70 border border-emerald-700/60 text-[10px] font-mono text-emerald-300">
                {verifiedCitations.length} Grounded Citations Attached
              </span>
            )}
          </div>
          <h3 className="font-serif font-bold text-lg sm:text-xl text-stone-100">
            Ask Follow-Up Questions
          </h3>
          <p className="text-xs text-stone-400 font-sans">
            Continue exploring <span className="text-amber-300 font-medium">&ldquo;{activeTopic}&rdquo;</span> using the retrieved sources.
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap shrink-0">
          <button
            type="button"
            onClick={onNewSession}
            className="px-3 py-1.5 rounded-lg bg-stone-950 hover:bg-stone-800 text-amber-300 border border-amber-700/50 text-xs font-mono flex items-center gap-1.5 transition-colors cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New Thread</span>
          </button>

          <button
            type="button"
            onClick={onOpenDrawer}
            className="px-3 py-1.5 rounded-lg bg-amber-600/20 hover:bg-amber-600/30 text-amber-200 border border-amber-600/50 text-xs font-mono flex items-center gap-1.5 transition-colors cursor-pointer"
          >
            <PanelRightOpen className="w-3.5 h-3.5" />
            <span>History Drawer ({sessionCount})</span>
          </button>

          {uiMessages.length > 0 && (
            <button
              type="button"
              onClick={handleClearThread}
              className="px-3 py-1.5 rounded-lg bg-stone-950 hover:bg-stone-800 text-stone-400 hover:text-stone-200 border border-stone-800 text-xs font-mono flex items-center gap-1.5 transition-colors cursor-pointer"
              title="Clear current thread messages"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Clear Thread</span>
            </button>
          )}
        </div>
      </div>

      {/* Quick Starter Prompts */}
      <div className="px-5 py-3 bg-stone-950/60 border-b border-stone-800/80 flex items-center gap-2 overflow-x-auto">
        <span className="text-[11px] font-mono text-stone-400 uppercase tracking-wider flex items-center gap-1 shrink-0">
          <Compass className="w-3.5 h-3.5 text-amber-400" />
          Follow-Up Prompts:
        </span>
        {suggestedPrompts.map((promptText, idx) => (
          <button
            key={idx}
            type="button"
            disabled={isLoading}
            onClick={() => void handleSendQuestion(promptText)}
            className="px-3 py-1.5 rounded-lg bg-stone-900 hover:bg-stone-800 border border-stone-800 hover:border-amber-600/50 text-xs text-stone-300 hover:text-amber-200 whitespace-nowrap transition-all cursor-pointer disabled:opacity-50"
          >
            {promptText}
          </button>
        ))}
      </div>

      {/* Conversation Thread Area */}
      <div className="p-5 space-y-5 max-h-[540px] overflow-y-auto bg-stone-950/30">
        {uiMessages.length === 0 && !isLoading ? (
          <div className="py-6 text-center space-y-2 text-stone-400">
            <Sparkles className="w-6 h-6 text-amber-400/80 mx-auto" />
            <p className="text-sm font-sans text-stone-300">
              Ask a follow-up question about this investigation below.
            </p>
            <p className="text-xs text-stone-500 max-w-xl mx-auto">
              Responses stream from server-registered citations and active context, and threads are
              saved in the History Drawer.
            </p>
          </div>
        ) : (
          uiMessages.map((msg) => {
            const textContent = extractMessageText(msg);
            const sources = extractMessageSources(
              msg,
              persistedById.get(msg.id),
              verifiedCitations
            );

            return (
              <div
                key={msg.id}
                className={`flex flex-col ${
                  msg.role === 'user' ? 'items-end' : 'items-start'
                }`}
              >
                {msg.role === 'user' ? (
                  <div className="max-w-2xl rounded-xl bg-amber-950/60 border border-amber-700/60 px-4 py-3 text-stone-100 shadow-md">
                    <div className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-wider text-amber-300 mb-1">
                      <User className="w-3 h-3" />
                      <span>Your Follow-Up Question</span>
                    </div>
                    <p className="text-sm font-sans leading-relaxed whitespace-pre-wrap break-words">
                      {textContent}
                    </p>
                  </div>
                ) : (
                  <div className="w-full max-w-4xl rounded-xl bg-stone-900 border border-stone-800 p-5 space-y-3 shadow-xl">
                    <div className="flex items-center justify-between border-b border-stone-800 pb-2">
                      <span className="text-[11px] font-mono uppercase tracking-wider text-amber-400 font-semibold flex items-center gap-1.5">
                        <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                        Prophecy Engine Assistant
                      </span>
                    </div>
                    <SafeMarkdown
                      content={textContent}
                      className="text-sm sm:text-base text-stone-200 font-sans leading-relaxed"
                    />
                    {sources.length > 0 && (
                      <div className="pt-3 border-t border-stone-800/90 space-y-2">
                        <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-emerald-400">
                          <BookOpen className="w-3 h-3" />
                          <span>Cited Sources</span>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {sources.map((src, idx) => {
                            const safeHref = sanitizeHttpUrl(src.url);
                            if (!safeHref) {
                              return (
                                <div
                                  key={`${msg.id}-src-${idx}`}
                                  className="p-2.5 rounded-lg bg-stone-950/80 border border-stone-800 flex flex-col justify-between gap-1"
                                >
                                  <span className="text-xs font-semibold text-stone-100 line-clamp-1">
                                    {src.title}
                                  </span>
                                  <span className="text-[10px] font-mono text-amber-400/90 truncate">
                                    {src.sourceName}
                                  </span>
                                  {src.interpretationNote && (
                                    <span className="text-[11px] text-stone-400 line-clamp-2 leading-snug">
                                      {src.interpretationNote}
                                    </span>
                                  )}
                                </div>
                              );
                            }
                            return (
                              <a
                                key={`${msg.id}-src-${idx}`}
                                href={safeHref}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="p-2.5 rounded-lg bg-stone-950/80 border border-stone-800 hover:border-amber-600/60 transition-colors flex flex-col justify-between gap-1 group"
                              >
                                <div className="flex items-start justify-between gap-2">
                                  <span className="text-xs font-semibold text-stone-100 group-hover:text-amber-300 line-clamp-1">
                                    {src.title}
                                  </span>
                                  <ExternalLink className="w-3 h-3 text-stone-500 group-hover:text-amber-400 shrink-0 mt-0.5" />
                                </div>
                                <span className="text-[10px] font-mono text-amber-400/90 truncate">
                                  {src.sourceName}
                                </span>
                                {src.interpretationNote && (
                                  <span className="text-[11px] text-stone-400 line-clamp-2 leading-snug">
                                    {src.interpretationNote}
                                  </span>
                                )}
                              </a>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}

        {/* Loading State */}
        {isLoading && (
          <div className="w-full max-w-3xl rounded-xl bg-stone-900/90 border border-stone-800 p-4 flex items-center justify-between gap-3 text-xs font-mono text-amber-400">
            <div className="flex items-center gap-3">
              <RefreshCw className="w-4 h-4 animate-spin text-amber-400 shrink-0" />
              <span>
                {status === 'streaming'
                  ? 'Streaming grounded response...'
                  : 'Synthesizing follow-up response from retrieved sources...'}
              </span>
            </div>
            <button
              type="button"
              onClick={() => void stop()}
              className="px-2.5 py-1 rounded bg-stone-950 hover:bg-stone-800 border border-stone-700 text-stone-200 inline-flex items-center gap-1 cursor-pointer shrink-0"
            >
              <Square className="w-3 h-3 text-rose-400" />
              <span>Stop</span>
            </button>
          </div>
        )}

        {/* Error Banner */}
        {displayedError && (
          <div
            role="alert"
            className="p-3 rounded-lg bg-rose-950/50 border border-rose-800 text-xs text-rose-200"
          >
            {displayedError}
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Follow-Up Input Bar */}
      <div className="p-4 bg-stone-950 border-t border-stone-800 flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
        <div className="flex-1 relative flex items-center">
          <input
            type="text"
            value={inputQuestion}
            maxLength={MAX_CHAT_QUESTION_LEN}
            onChange={(e) =>
              setInputQuestion(clampText(e.target.value, MAX_CHAT_QUESTION_LEN))
            }
            onKeyDown={handleKeyDown}
            disabled={isLoading}
            aria-label="Follow-up question"
            placeholder={`Ask a follow-up question about "${activeTopic.slice(0, 40)}${activeTopic.length > 40 ? '...' : ''}"...`}
            className="w-full px-4 py-3 rounded-lg bg-stone-900 border border-stone-700 focus:border-amber-500 focus:outline-none text-sm text-stone-100 placeholder-stone-500 font-sans"
          />
        </div>
        <button
          type="button"
          onClick={() => void handleSendQuestion()}
          disabled={isLoading || inputQuestion.trim().length < 2}
          className="px-5 py-3 rounded-lg bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-500 font-semibold text-xs uppercase tracking-wider flex items-center justify-center gap-2 transition-all cursor-pointer disabled:cursor-not-allowed shrink-0 shadow-md"
        >
          <Send className="w-4 h-4" />
          <span>Ask Follow-Up</span>
        </button>
      </div>
    </section>
  );
};

export const FollowUpChatEngine: React.FC<FollowUpChatEngineProps> = (props) => (
  <FollowUpChatThread key={props.activeSession.id} {...props} />
);
