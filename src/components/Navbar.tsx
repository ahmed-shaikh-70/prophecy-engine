import React from 'react';
import { Download, FileText, HelpCircle, History, MessageSquare, Scale } from 'lucide-react';
import { ProphecyReport } from '../types/prophecy';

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
}) => {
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
            className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-stone-900 hover:bg-stone-800 text-stone-300 hover:text-stone-100 border border-stone-800 text-xs font-medium transition-colors cursor-pointer"
          >
            <HelpCircle className="w-3.5 h-3.5 text-amber-400" />
            <span>Source Hierarchy &amp; Rules</span>
          </button>

          {/* History Dropdown if available */}
          {historyReports.length > 0 && (
            <div className="relative group">
              <button
                type="button"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-stone-900 hover:bg-stone-800 text-stone-300 hover:text-stone-100 border border-stone-800 text-xs font-medium transition-colors cursor-pointer"
                title="Search History"
              >
                <History className="w-3.5 h-3.5 text-stone-400" />
                <span className="hidden md:inline">History ({historyReports.length})</span>
              </button>

              <div className="absolute right-0 mt-2 w-72 bg-stone-900 border border-stone-700 rounded-lg shadow-2xl p-2 hidden group-hover:block z-50">
                <span className="text-[10px] font-mono uppercase tracking-wider text-stone-400 px-2 py-1 block">
                  Recent Evaluations
                </span>
                <div className="max-h-60 overflow-y-auto space-y-1">
                  {historyReports.map((h) => (
                    <button
                      type="button"
                      key={h.id}
                      onClick={() => onSelectHistoricalReport(h)}
                      className={`w-full text-left p-2 rounded text-xs transition-colors truncate block cursor-pointer ${
                        currentReport?.id === h.id
                          ? 'bg-amber-600/20 text-amber-300 font-medium'
                          : 'text-stone-300 hover:bg-stone-800'
                      }`}
                    >
                      {h.query}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* Export Dossier */}
          {currentReport && (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={onExportMarkdown}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-stone-100 text-xs font-semibold uppercase tracking-wider transition-colors shadow-sm cursor-pointer"
                title="Export Dossier as Markdown"
              >
                <Download className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Export Dossier</span>
              </button>

              <button
                type="button"
                onClick={onPrintReport}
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
