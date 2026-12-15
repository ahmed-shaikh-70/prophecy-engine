import React, { useEffect, useId, useRef } from 'react';
import { X, Plus, Trash2, MessageSquare, ArrowRight } from 'lucide-react';
import { ChatSession } from '../types/prophecy';

interface ChatHistoryDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  sessions: ChatSession[];
  activeSessionId: string;
  onSelectSession: (sessionId: string) => void;
  onNewSession: () => void;
  onDeleteSession: (sessionId: string) => void;
  onClearAll: () => void;
}

export const ChatHistoryDrawer: React.FC<ChatHistoryDrawerProps> = ({
  isOpen,
  onClose,
  sessions,
  activeSessionId,
  onSelectSession,
  onNewSession,
  onDeleteSession,
  onClearAll,
}) => {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const headingId = useId();
  const startedInsideRef = useRef(false);
  const dismissedThisTurnRef = useRef(false);
  const isOpenRef = useRef(isOpen);
  isOpenRef.current = isOpen;

  const requestClose = () => {
    if (dismissedThisTurnRef.current) return;
    dismissedThisTurnRef.current = true;
    queueMicrotask(() => {
      dismissedThisTurnRef.current = false;
    });
    onClose();
  };

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (isOpen && !dialog.open) {
      dialog.showModal();
      closeButtonRef.current?.focus();
    } else if (!isOpen && dialog.open) {
      dialog.close();
    }
  }, [isOpen]);

  const handlePointerStart = (
    e: React.PointerEvent<HTMLDialogElement> | React.MouseEvent<HTMLDialogElement>
  ) => {
    startedInsideRef.current = e.target !== dialogRef.current;
  };

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={headingId}
      className="chat-drawer-dialog"
      {...({ closedby: 'any' } as Record<string, string>)}
      onCancel={(e) => {
        e.preventDefault();
        requestClose();
      }}
      onClose={() => {
        if (isOpenRef.current) {
          requestClose();
        }
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !e.defaultPrevented) {
          e.preventDefault();
          e.stopPropagation();
          requestClose();
        }
      }}
      onPointerDown={handlePointerStart}
      onMouseDown={handlePointerStart}
      onClick={(e) => {
        if (startedInsideRef.current) {
          startedInsideRef.current = false;
          return;
        }
        // Light-dismiss when clicking the ::backdrop area (hits the <dialog> itself outside .chat-drawer-sheet)
        if (e.target === dialogRef.current) {
          requestClose();
        }
      }}
    >
      <div className="chat-drawer-sheet bg-stone-950 border-l border-stone-800 shadow-2xl flex flex-col text-stone-100">
        {/* Drawer Header */}
        <div className="p-4 border-b border-stone-800 bg-stone-900 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <MessageSquare className="w-4 h-4 text-amber-400" />
            <h2 id={headingId} className="font-serif font-bold text-lg text-stone-100">
              Researcher Chat Sessions
            </h2>
          </div>
          <button
            ref={closeButtonRef}
            type="button"
            autoFocus
            onClick={requestClose}
            aria-label="Close chat history drawer"
            className="p-1.5 rounded-lg text-stone-400 hover:text-stone-100 hover:bg-stone-800 transition-colors cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Actions Bar */}
        <div className="px-4 py-3 border-b border-stone-800/80 bg-stone-900/50 flex items-center justify-between gap-2">
          <span className="text-[11px] font-mono uppercase tracking-wider text-stone-400">
            Saved Threads ({sessions.length})
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onNewSession}
              className="px-2.5 py-1 rounded-lg bg-amber-600 hover:bg-amber-500 text-stone-100 text-xs font-mono font-semibold flex items-center gap-1 transition-colors cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>New Thread</span>
            </button>
            <button
              type="button"
              onClick={onClearAll}
              className="px-2.5 py-1 rounded-lg border border-stone-700 hover:border-rose-700/70 text-stone-400 hover:text-rose-300 text-xs font-mono transition-colors cursor-pointer"
            >
              Reset All
            </button>
          </div>
        </div>

        {/* Sessions List */}
        <div className="flex-1 overflow-y-auto p-4 space-y-2.5">
          {sessions.map((sess) => {
            const isActive = sess.id === activeSessionId;
            const lastMsg =
              sess.messages.length > 0
                ? (sess.messages[sess.messages.length - 1]?.content ?? '')
                : 'No messages yet. Click to start asking follow-ups.';
            const snippet = lastMsg.slice(0, 110) + (lastMsg.length > 110 ? '...' : '');

            return (
              <div
                key={sess.id}
                className={`rounded-xl border p-3.5 transition-all space-y-2 ${
                  isActive
                    ? 'bg-amber-950/30 border-amber-600/80 shadow-md'
                    : 'bg-stone-900/70 border-stone-800 hover:border-stone-700'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelectSession(sess.id)}
                    className="text-left flex-1 min-w-0 cursor-pointer group"
                  >
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-serif font-bold text-sm text-stone-100 group-hover:text-amber-300 transition-colors truncate">
                        {sess.title}
                      </span>
                      {isActive && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-600 text-stone-100 text-[9px] font-mono uppercase font-bold">
                          Active
                        </span>
                      )}
                    </div>
                    <span className="text-[10px] font-mono text-stone-400 block mt-0.5 truncate">
                      {sess.category} · {sess.topic}
                    </span>
                  </button>

                  {sessions.length > 1 && (
                    <button
                      type="button"
                      onClick={() => onDeleteSession(sess.id)}
                      aria-label={`Delete thread ${sess.title}`}
                      className="p-1 rounded text-stone-500 hover:text-rose-400 hover:bg-stone-800 transition-colors cursor-pointer shrink-0"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>

                <p className="text-xs text-stone-400 leading-relaxed line-clamp-2">{snippet}</p>

                <div className="flex items-center justify-between pt-2 border-t border-stone-800/80 text-[10px] font-mono text-stone-500">
                  <span>
                    {new Date(sess.updatedAt).toLocaleTimeString([], {
                      hour: '2-digit',
                      minute: '2-digit',
                    })}{' '}
                    · {sess.messages.length} msgs
                  </span>
                  <button
                    type="button"
                    onClick={() => onSelectSession(sess.id)}
                    className="inline-flex items-center gap-1 text-amber-400 hover:text-amber-300 font-semibold cursor-pointer"
                  >
                    <span>Open Thread</span>
                    <ArrowRight className="w-3 h-3" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        {/* Footer */}
        <div className="p-3.5 border-t border-stone-800 bg-stone-900/60 flex items-center justify-between text-[11px] font-mono text-stone-500">
          <span>Persisted in browser storage</span>
          <span className="text-emerald-400">History Synced</span>
        </div>
      </div>
    </dialog>
  );
};
