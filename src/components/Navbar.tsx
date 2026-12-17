import React, { useEffect, useId, useRef, useState } from 'react';
import {
  Download,
  FileText,
  Globe,
  HelpCircle,
  History,
  Layers,
  Lock,
  LogOut,
  MessageSquare,
  Scale,
  ShieldCheck,
} from 'lucide-react';
import type { AuthSessionStatus, HistoryEntry, ProphecyReport } from '../types/prophecy';

export interface NavbarProps {
  onOpenHierarchyGuide: () => void;
  onExportMarkdown: () => void;
  onPrintReport: () => void;
  historyEntries: HistoryEntry[];
  onSelectHistoryEntry: (entry: HistoryEntry) => void;
  activeHistoryKey?: string | null;
  currentReport: ProphecyReport | null;
  chatSessionCount: number;
  isChatDrawerOpen: boolean;
  onOpenChatDrawer: () => void;
  onGoHome?: () => void;
  authStatus?: AuthSessionStatus;
  onOpenAuthModal?: () => void;
  onLogout?: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({
  onOpenHierarchyGuide,
  onExportMarkdown,
  onPrintReport,
  historyEntries,
  onSelectHistoryEntry,
  activeHistoryKey,
  currentReport,
  chatSessionCount,
  isChatDrawerOpen,
  onOpenChatDrawer,
  onGoHome,
  authStatus,
  onOpenAuthModal,
  onLogout,
}) => {
  const [isHistoryOpen, setIsHistoryOpen] = useState(false);
  const historyContainerRef = useRef<HTMLDivElement>(null);
  const historyTriggerRef = useRef<HTMLButtonElement>(null);
  const historyItemRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const pendingFocusIdxRef = useRef<number | null>(null);
  const historyMenuId = useId();

  useEffect(() => {
    if (!isHistoryOpen) return;
    const handleOutsideClick = (e: MouseEvent) => {
      if (
        historyContainerRef.current &&
        !historyContainerRef.current.contains(e.target as Node)
      ) {
        setIsHistoryOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, [isHistoryOpen]);

  useEffect(() => {
    if (isHistoryOpen && pendingFocusIdxRef.current !== null) {
      const targetIdx = pendingFocusIdxRef.current;
      pendingFocusIdxRef.current = null;
      historyItemRefs.current[targetIdx]?.focus();
    }
  }, [isHistoryOpen]);

  const focusHistoryItem = (index: number) => {
    if (historyEntries.length === 0) return;
    const bounded = (index + historyEntries.length) % historyEntries.length;
    historyItemRefs.current[bounded]?.focus();
  };

  const handleHistoryTriggerKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (historyEntries.length === 0) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (isHistoryOpen) {
        focusHistoryItem(0);
      } else {
        pendingFocusIdxRef.current = 0;
        setIsHistoryOpen(true);
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const lastIdx = historyEntries.length - 1;
      if (isHistoryOpen) {
        focusHistoryItem(lastIdx);
      } else {
        pendingFocusIdxRef.current = lastIdx;
        setIsHistoryOpen(true);
      }
    } else if (e.key === 'Escape' && isHistoryOpen) {
      e.preventDefault();
      setIsHistoryOpen(false);
    }
  };

  const handleHistoryItemKeyDown = (
    e: React.KeyboardEvent<HTMLButtonElement>,
    idx: number
  ) => {
    switch (e.key) {
      case 'ArrowDown':
        e.preventDefault();
        focusHistoryItem(idx + 1);
        break;
      case 'ArrowUp':
        e.preventDefault();
        focusHistoryItem(idx - 1);
        break;
      case 'Home':
        e.preventDefault();
        focusHistoryItem(0);
        break;
      case 'End':
        e.preventDefault();
        focusHistoryItem(historyEntries.length - 1);
        break;
      case 'Escape':
        e.preventDefault();
        setIsHistoryOpen(false);
        historyTriggerRef.current?.focus();
        break;
      case 'Tab':
        setIsHistoryOpen(false);
        break;
    }
  };

  return (
    <header className="border-b border-stone-800 bg-stone-950/90 backdrop-blur-md sticky top-0 z-40">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-18 flex items-center justify-between gap-2">
        {/* Brand */}
        <div className="flex items-center gap-3 min-w-0">
          {onGoHome ? (
            <button
              type="button"
              onClick={onGoHome}
              aria-label="Prophecy Engine home"
              className="flex items-center gap-3 text-left group cursor-pointer focus-visible:outline-2 focus-visible:outline-amber-400 rounded-lg"
            >
              <div className="w-10 h-10 rounded-lg bg-amber-500/10 border border-amber-500/30 group-hover:border-amber-400/60 flex items-center justify-center text-amber-400 shrink-0 transition-colors">
                <Scale className="w-5 h-5" />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-display font-extrabold text-xl tracking-wider text-stone-100 group-hover:text-amber-200 transition-colors">
                    PROPHECY ENGINE
                  </span>
                </div>
                <p className="text-xs text-stone-400 font-sans tracking-wide truncate">
                  Open-Corpus Search &amp; 4-Lens Cross-Verify
                </p>
              </div>
            </button>
          ) : (
            <>
              <div className="w-10 h-10 rounded-lg bg-amber-500/10 border border-amber-500/30 flex items-center justify-center text-amber-400 shrink-0">
                <Scale className="w-5 h-5" />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-display font-extrabold text-xl tracking-wider text-stone-100">
                    PROPHECY ENGINE
                  </span>
                </div>
                <p className="text-xs text-stone-400 font-sans tracking-wide truncate">
                  Open-Corpus Search &amp; 4-Lens Cross-Verify
                </p>
              </div>
            </>
          )}
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-2 shrink-0">
          {/* Chat Sessions Drawer Trigger — hidden until a real session exists */}
          {chatSessionCount > 0 && (
            <button
              type="button"
              onClick={onOpenChatDrawer}
              aria-haspopup="dialog"
              aria-expanded={isChatDrawerOpen}
              aria-label={`Chat Sessions (${chatSessionCount})`}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-stone-900 hover:bg-stone-800 text-amber-300 hover:text-amber-200 border border-amber-700/50 text-xs font-mono transition-colors cursor-pointer"
            >
              <MessageSquare className="w-3.5 h-3.5 text-amber-400" />
              <span className="hidden sm:inline">Chat Sessions</span>
              <span className="px-1.5 py-0.2 rounded bg-amber-600/25 text-amber-200 text-[10px] font-bold">
                {chatSessionCount}
              </span>
            </button>
          )}

          {/* Source Hierarchy & Grounding Guide */}
          <button
            type="button"
            onClick={onOpenHierarchyGuide}
            aria-label="Source Hierarchy & Rules"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-stone-900 hover:bg-stone-800 text-stone-300 hover:text-stone-100 border border-stone-800 text-xs font-medium transition-colors cursor-pointer"
          >
            <HelpCircle className="w-3.5 h-3.5 text-amber-400" />
            <span className="hidden sm:inline">Source Hierarchy &amp; Rules</span>
          </button>

          {/* Cookie Session Auth Indicator */}
          {authStatus?.authenticated ? (
            <button
              type="button"
              onClick={onLogout}
              aria-label="Sign out"
              title="Authenticated session active — click to sign out"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-950/60 hover:bg-emerald-900/60 text-emerald-300 border border-emerald-700/60 text-xs font-mono transition-colors cursor-pointer"
            >
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
              <span className="hidden sm:inline">Sign Out</span>
              <LogOut className="w-3 h-3 text-emerald-400/80" />
            </button>
          ) : (
            (authStatus?.authRequired || authStatus?.misconfigured) && (
              <button
                type="button"
                onClick={onOpenAuthModal}
                aria-label="Sign in"
                title={
                  authStatus.misconfigured
                    ? 'Server authentication misconfigured (503)'
                    : 'Sign in with API access token'
                }
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-950/70 hover:bg-amber-900/70 text-amber-300 border border-amber-700/60 text-xs font-mono transition-colors cursor-pointer"
              >
                <Lock className="w-3.5 h-3.5 text-amber-400" />
                <span className="hidden sm:inline">
                  {authStatus.misconfigured ? 'Auth Required' : 'Sign In'}
                </span>
              </button>
            )
          )}

          {/* Unified History Dropdown (Search briefings + Cross-Verify dossiers) */}
          {historyEntries.length > 0 && (
            <div className="relative" ref={historyContainerRef}>
              <button
                ref={historyTriggerRef}
                type="button"
                onClick={() => setIsHistoryOpen((prev) => !prev)}
                onKeyDown={handleHistoryTriggerKeyDown}
                aria-haspopup="menu"
                aria-expanded={isHistoryOpen}
                aria-controls={isHistoryOpen ? historyMenuId : undefined}
                aria-label={`Search History (${historyEntries.length})`}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-stone-900 hover:bg-stone-800 text-stone-300 hover:text-stone-100 border border-stone-800 text-xs font-medium transition-colors cursor-pointer"
                title="Recent Searches & Cross-Verifications"
              >
                <History className="w-3.5 h-3.5 text-stone-400" />
                <span className="hidden md:inline">History ({historyEntries.length})</span>
              </button>

              {isHistoryOpen && (
                <div
                  id={historyMenuId}
                  role="menu"
                  aria-label="Recent Searches and Cross-Verifications"
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') {
                      e.preventDefault();
                      setIsHistoryOpen(false);
                      historyTriggerRef.current?.focus();
                    }
                  }}
                  className="absolute right-0 mt-2 w-80 bg-stone-900 border border-stone-700 rounded-lg shadow-2xl p-2 z-50"
                >
                  <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 px-2 py-1 block">
                    Recent Investigations
                  </span>
                  <div className="max-h-64 overflow-y-auto space-y-1">
                    {historyEntries.map((entry, idx) => {
                      const entryKey = `${entry.mode}:${entry.id}`;
                      const isActive = activeHistoryKey === entryKey;
                      return (
                        <button
                          ref={(el) => {
                            historyItemRefs.current[idx] = el;
                          }}
                          type="button"
                          role="menuitem"
                          tabIndex={-1}
                          key={entryKey}
                          onClick={() => {
                            onSelectHistoryEntry(entry);
                            setIsHistoryOpen(false);
                            historyTriggerRef.current?.focus();
                          }}
                          onKeyDown={(e) => handleHistoryItemKeyDown(e, idx)}
                          className={`w-full text-left p-2 rounded text-xs transition-colors flex items-center gap-2 cursor-pointer focus-visible:outline-2 focus-visible:outline-amber-400 ${
                            isActive
                              ? 'bg-amber-600/20 text-amber-200 font-medium'
                              : 'text-stone-300 hover:bg-stone-800 focus:bg-stone-800'
                          }`}
                        >
                          {entry.mode === 'search' ? (
                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-sky-950/80 border border-sky-700/60 text-sky-300 text-[10px] font-mono shrink-0">
                              <Globe className="w-2.5 h-2.5" />
                              Search
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-950/80 border border-amber-700/60 text-amber-300 text-[10px] font-mono shrink-0">
                              <Layers className="w-2.5 h-2.5" />
                              Cross-Verify
                            </span>
                          )}
                          <span className="truncate flex-1">{entry.query}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Export Dossier (shown when a Cross-Verify dossier is loaded) */}
          {currentReport && (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={onExportMarkdown}
                aria-label="Export Dossier as Markdown"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-stone-100 text-xs font-semibold uppercase tracking-wider transition-colors shadow-sm cursor-pointer"
                title="Export Dossier as Markdown"
              >
                <Download className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Export Dossier</span>
              </button>

              <button
                type="button"
                onClick={onPrintReport}
                aria-label="Print or Save PDF"
                className="p-1.5 rounded-lg bg-stone-900 hover:bg-stone-800 text-stone-300 border border-stone-800 text-xs transition-colors cursor-pointer"
                title="Print or Save PDF"
              >
                <FileText className="w-4 h-4" />
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
};
