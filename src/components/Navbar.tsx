import React, { useEffect, useId, useRef, useState } from 'react';
import {
  Download,
  FileText,
  HelpCircle,
  History,
  Lock,
  LogOut,
  MessageSquare,
  Scale,
  ShieldCheck,
} from 'lucide-react';
import { AuthSessionStatus, ProphecyReport } from '../types/prophecy';

interface NavbarProps {
  onOpenHierarchyGuide: () => void;
  onExportMarkdown: () => void;
  onPrintReport: () => void;
  historyReports: ProphecyReport[];
  onSelectHistoricalReport: (report: ProphecyReport) => void;
  currentReport: ProphecyReport | null;
  chatSessionCount: number;
  isChatDrawerOpen: boolean;
  onOpenChatDrawer: () => void;
  authStatus?: AuthSessionStatus;
  onOpenAuthModal?: () => void;
  onLogout?: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({
  onOpenHierarchyGuide,
  onExportMarkdown,
  onPrintReport,
  historyReports,
  onSelectHistoricalReport,
  currentReport,
  chatSessionCount,
  isChatDrawerOpen,
  onOpenChatDrawer,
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
    if (historyReports.length === 0) return;
    const bounded = (index + historyReports.length) % historyReports.length;
    historyItemRefs.current[bounded]?.focus();
  };

  const handleHistoryTriggerKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (historyReports.length === 0) return;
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
      const lastIdx = historyReports.length - 1;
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
        focusHistoryItem(historyReports.length - 1);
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
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-18 flex items-center justify-between">
        {/* Brand */}
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg bg-amber-500/10 border border-amber-500/30 flex items-center justify-center text-amber-400">
            <Scale className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-display font-extrabold text-xl tracking-wider text-stone-100">
                PROPHECY ENGINE
              </span>
              <span className="text-[10px] font-mono text-amber-400 px-1.5 py-0.5 rounded bg-amber-950/60 border border-amber-800/60">
                v2.0 UNIFIED
              </span>
            </div>
            <p className="text-xs text-stone-400 font-sans tracking-wide">
              Scholarly 4-Pillar Cross-Evaluation &amp; Epistemic Synthesis
            </p>
          </div>
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-2">
          {/* Chat Sessions Drawer Trigger */}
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

          {/* Epistemological Rules Button */}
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

          {/* History Dropdown if available */}
          {historyReports.length > 0 && (
            <div className="relative" ref={historyContainerRef}>
              <button
                ref={historyTriggerRef}
                type="button"
                onClick={() => setIsHistoryOpen((prev) => !prev)}
                onKeyDown={handleHistoryTriggerKeyDown}
                aria-haspopup="menu"
                aria-expanded={isHistoryOpen}
                aria-controls={isHistoryOpen ? historyMenuId : undefined}
                aria-label={`Search History (${historyReports.length})`}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-stone-900 hover:bg-stone-800 text-stone-300 hover:text-stone-100 border border-stone-800 text-xs font-medium transition-colors cursor-pointer"
                title="Search History"
              >
                <History className="w-3.5 h-3.5 text-stone-400" />
                <span className="hidden md:inline">History ({historyReports.length})</span>
              </button>

              {isHistoryOpen && (
                <div
                  id={historyMenuId}
                  role="menu"
                  aria-label="Recent Evaluations"
                  onKeyDown={(e) => {
                    if (e.key === 'Escape') {
                      e.preventDefault();
                      setIsHistoryOpen(false);
                      historyTriggerRef.current?.focus();
                    }
                  }}
                  className="absolute right-0 mt-2 w-72 bg-stone-900 border border-stone-700 rounded-lg shadow-2xl p-2 z-50"
                >
                  <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 px-2 py-1 block">
                    Recent Evaluations
                  </span>
                  <div className="max-h-60 overflow-y-auto space-y-1">
                    {historyReports.map((h, idx) => (
                      <button
                        ref={(el) => {
                          historyItemRefs.current[idx] = el;
                        }}
                        type="button"
                        role="menuitem"
                        tabIndex={-1}
                        key={h.id}
                        onClick={() => {
                          onSelectHistoricalReport(h);
                          setIsHistoryOpen(false);
                          historyTriggerRef.current?.focus();
                        }}
                        onKeyDown={(e) => handleHistoryItemKeyDown(e, idx)}
                        className={`w-full text-left p-2 rounded text-xs transition-colors truncate block cursor-pointer focus-visible:outline-2 focus-visible:outline-amber-400 ${
                          currentReport?.id === h.id
                            ? 'bg-amber-600/20 text-amber-300 font-medium'
                            : 'text-stone-300 hover:bg-stone-800 focus:bg-stone-800'
                        }`}
                      >
                        {h.query}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Export Dossier */}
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
