import React, { useState, useRef, useEffect } from 'react';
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
} from 'lucide-react';
import {
  ChatSession,
  ClaimCategory,
  FollowUpChatMessage,
  FollowUpSourceLink,
  VerifiedChatCitation,
} from '../types/prophecy';
import { apiFetch, extractApiError } from '../utils/apiClient';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';
import { SafeMarkdown } from './SafeMarkdown';

interface FollowUpChatEngineProps {
  reportId: string;
  activeTopic: string;
  category: ClaimCategory;
  contextSummary?: string;
  verifiedCitations?: VerifiedChatCitation[];
  activeSession: ChatSession;
  sessionCount: number;
  onAppendMessage: (sessionId: string, msg: FollowUpChatMessage) => void;
  onNewSession: () => void;
  onClearSession: (sessionId: string) => void;
  onOpenDrawer: () => void;
}

export const FollowUpChatEngine: React.FC<FollowUpChatEngineProps> = ({
  reportId,
  activeTopic,
  category,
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
  const [isLoading, setIsLoading] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  const messages = activeSession.messages;

  // Abort any in-flight /api/v1/chat request when switching sessions or unmounting
  useEffect(() => {
    setIsLoading(false);
    setChatError(null);
    return () => {
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
    };
  }, [activeSession.id]);

  useEffect(() => {
    if (messages.length > 0 && messagesEndRef.current?.scrollIntoView) {
      messagesEndRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [messages.length, isLoading]);

  const suggestedPrompts = [
    `What exactly is the historical origin of "${activeTopic.slice(0, 45)}${activeTopic.length > 45 ? '...' : ''}"?`,
    'How do classical scriptural commentaries interpret this compared to modern historians?',
    'Where are the primary manuscripts or physical artifacts located today?',
    'What are the strongest academic counterarguments or esoteric interpretations?',
  ];

  const handleSendQuestion = async (questionText?: string) => {
    const q = (questionText ?? inputQuestion).trim();
    if (!q || isLoading) return;

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    const targetSessionId = activeSession.id;
    const userMsg: FollowUpChatMessage = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: q,
      timestamp: new Date().toISOString(),
    };

    const updatedHistory = [...messages, userMsg];
    onAppendMessage(targetSessionId, userMsg);

    if (!questionText) {
      setInputQuestion('');
    }
    setIsLoading(true);
    setChatError(null);

    try {
      const response = await apiFetch('/api/v1/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({
          reportId,
          topicOrClaim: activeTopic,
          category,
          question: q,
          contextSummary,
          verifiedCitations: verifiedCitations ?? [],
          history: updatedHistory.slice(-10).map((m) => ({
            role: m.role,
            content: m.content,
          })),
        }),
      });

      if (controller.signal.aborted) return;

      if (!response.ok) {
        const msg = await extractApiError(
          response,
          `Chat request failed (${response.status})`
        );
        throw new Error(msg);
      }

      const data: unknown = await response.json();
      if (controller.signal.aborted) return;

      const payload =
        typeof data === 'string'
          ? { answer: data, sources: [] as unknown[] }
          : (data as { answer?: string; reply?: string; sources?: unknown[] } | null) ?? {};

      const answerText =
        typeof data === 'string'
          ? data
          : String(payload.answer || payload.reply || '');
      const rawSources = Array.isArray(payload.sources) ? payload.sources : [];
      const safeSources: FollowUpSourceLink[] = rawSources
        .map((raw) => {
          const s = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
          const safeUrl = sanitizeHttpUrl(
            typeof s.url === 'string' ? s.url : undefined
          );
          return {
            title: String(s.title || '').trim(),
            url: safeUrl || '',
            sourceName: String(
              s.sourceName || s.source_name || 'Verified Source'
            ).trim(),
            interpretationNote: String(
              s.interpretationNote || s.interpretation_note || ''
            ).trim(),
          };
        })
        .filter((s: FollowUpSourceLink) => Boolean(s.title) && Boolean(s.url));

      const assistantMsg: FollowUpChatMessage = {
        id: `assistant-${Date.now()}`,
        role: 'assistant',
        content: answerText,
        sources: safeSources.length > 0 ? safeSources : undefined,
        timestamp: new Date().toISOString(),
      };

      onAppendMessage(targetSessionId, assistantMsg);
    } catch (err: unknown) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError') ||
        (typeof err === 'object' &&
          err !== null &&
          'name' in err &&
          (err as { name?: unknown }).name === 'AbortError')
      ) {
        return;
      }
      console.error('Follow-up chat error:', err);
      const message =
        err instanceof Error
          ? err.message
          : 'Unable to generate follow-up response. Please try again.';
      setChatError(message);
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      if (!controller.signal.aborted) {
        setIsLoading(false);
      }
    }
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
              Interactive Follow-Up Chat Engine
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
            Ask Personalized Follow-Up Questions
          </h3>
          <p className="text-xs text-stone-400 font-sans">
            Continue exploring <span className="text-amber-300 font-medium">"{activeTopic}"</span> across saved threads.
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

          {messages.length > 0 && (
            <button
              type="button"
              onClick={() => onClearSession(activeSession.id)}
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
          Deep-Dive Prompts:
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
        {messages.length === 0 && !isLoading ? (
          <div className="py-6 text-center space-y-2 text-stone-400">
            <Sparkles className="w-6 h-6 text-amber-400/80 mx-auto" />
            <p className="text-sm font-sans text-stone-300">
              Ask any specific or personalized question about this inquiry below.
            </p>
            <p className="text-xs text-stone-500 max-w-xl mx-auto">
              Every turn uses your active investigation context and conversation history, and all threads persist across sessions in the History Drawer.
            </p>
          </div>
        ) : (
          messages.map((msg) => (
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
                    {msg.content}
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
                    content={msg.content}
                    className="text-sm sm:text-base text-stone-200 font-sans leading-relaxed"
                  />
                  {msg.sources && msg.sources.length > 0 && (
                    <div className="pt-3 border-t border-stone-800/90 space-y-2">
                      <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-emerald-400">
                        <BookOpen className="w-3 h-3" />
                        <span>Verified Sources</span>
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        {msg.sources.map((src, idx) => {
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
          ))
        )}

        {/* Loading State */}
        {isLoading && (
          <div className="w-full max-w-3xl rounded-xl bg-stone-900/90 border border-stone-800 p-4 flex items-center gap-3 text-xs font-mono text-amber-400">
            <RefreshCw className="w-4 h-4 animate-spin text-amber-400 shrink-0" />
            <span>Synthesizing conversational response from investigation context...</span>
          </div>
        )}

        {/* Error Banner */}
        {chatError && (
          <div
            role="alert"
            className="p-3 rounded-lg bg-rose-950/50 border border-rose-800 text-xs text-rose-200"
          >
            {chatError}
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
            onChange={(e) => setInputQuestion(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isLoading}
            aria-label="Follow-up question"
            placeholder={`Ask a specific follow-up question about "${activeTopic.slice(0, 40)}${activeTopic.length > 40 ? '...' : ''}"...`}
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
