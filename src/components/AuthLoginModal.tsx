import React, { useEffect, useId, useRef, useState } from 'react';
import { AlertTriangle, KeyRound, Lock, RefreshCw, X } from 'lucide-react';
import type { AuthSessionStatus } from '../types/prophecy';
import { loginWithToken } from '../utils/apiClient';

interface AuthLoginModalProps {
  isOpen: boolean;
  onClose: () => void;
  onAuthenticated: (status: AuthSessionStatus) => void;
  authStatus?: AuthSessionStatus;
  promptReason?: string | null;
}

function isOutsideDialogRect(
  clientX: number,
  clientY: number,
  dialog: HTMLDialogElement
): boolean {
  const rect = dialog.getBoundingClientRect();
  if (rect.width === 0 && rect.height === 0) return true;
  return (
    clientX < rect.left ||
    clientX > rect.right ||
    clientY < rect.top ||
    clientY > rect.bottom
  );
}

export const AuthLoginModal: React.FC<AuthLoginModalProps> = ({
  isOpen,
  onClose,
  onAuthenticated,
  authStatus,
  promptReason,
}) => {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const tokenInputRef = useRef<HTMLInputElement>(null);
  const headingId = useId();
  const inputId = useId();
  const errorId = useId();
  const startedInsideRef = useRef(false);
  const dismissedThisTurnRef = useRef(false);
  const isOpenRef = useRef(isOpen);
  isOpenRef.current = isOpen;

  const [token, setToken] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const requestClose = () => {
    if (dismissedThisTurnRef.current) return;
    dismissedThisTurnRef.current = true;
    queueMicrotask(() => {
      dismissedThisTurnRef.current = false;
    });
    setToken('');
    setError(null);
    onClose();
  };

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (isOpen && !dialog.open) {
      setError(null);
      dialog.showModal();
      tokenInputRef.current?.focus();
    } else if (!isOpen && dialog.open) {
      dialog.close();
    }
  }, [isOpen]);

  const handlePointerStart = (
    e: React.PointerEvent<HTMLDialogElement> | React.MouseEvent<HTMLDialogElement>
  ) => {
    const dialog = dialogRef.current;
    if (!dialog || e.target !== dialog) {
      startedInsideRef.current = true;
      return;
    }
    startedInsideRef.current = !isOutsideDialogRect(e.clientX, e.clientY, dialog);
  };

  const handleDialogClick = (e: React.MouseEvent<HTMLDialogElement>) => {
    if (startedInsideRef.current) {
      startedInsideRef.current = false;
      return;
    }
    const dialog = dialogRef.current;
    if (!dialog || e.target !== dialog) return;

    const supportsClosedBy = 'closedBy' in HTMLDialogElement.prototype;
    const isSynthetic = e.detail === 0;
    if (!supportsClosedBy || isSynthetic || isOutsideDialogRect(e.clientX, e.clientY, dialog)) {
      requestClose();
    }
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const trimmed = token.trim();
    if (!trimmed || isSubmitting) {
      setError('Please enter an API access token.');
      return;
    }

    setIsSubmitting(true);
    setError(null);
    try {
      const nextStatus = await loginWithToken(trimmed);
      setToken('');
      onAuthenticated(nextStatus);
      onClose();
    } catch (err: unknown) {
      const message =
        err instanceof Error ? err.message : 'Unable to verify authentication token.';
      setError(message);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={isOpen ? headingId : undefined}
      className="prophecy-modal-dialog w-full max-w-md"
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
      onClick={handleDialogClick}
    >
      {isOpen && (
        <div className="bg-stone-900 border border-stone-700/90 rounded-xl w-full p-6 text-stone-200 shadow-2xl space-y-5">
          <div className="flex items-start justify-between border-b border-stone-800 pb-4">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-lg bg-amber-500/10 border border-amber-500/30 flex items-center justify-center text-amber-400 shrink-0">
                <Lock className="w-4 h-4" />
              </div>
              <div>
                <h2 id={headingId} className="font-display font-bold text-lg text-stone-100">
                  Authenticate Session
                </h2>
                <p className="text-xs text-stone-400 font-sans">
                  Establish an HttpOnly server session cookie for protected API pipelines
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={requestClose}
              aria-label="Close modal"
              className="text-stone-400 hover:text-stone-200 p-1.5 rounded-lg hover:bg-stone-800 transition-colors cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          {authStatus?.misconfigured && (
            <div
              role="alert"
              className="p-3 rounded-lg bg-rose-950/50 border border-rose-800 text-xs text-rose-200 flex items-start gap-2"
            >
              <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
              <span>
                Server authentication is required, but <code className="font-mono">API_AUTH_TOKEN</code> is not configured on the backend (503).
              </span>
            </div>
          )}

          {promptReason && !error && (
            <div className="p-3 rounded-lg bg-amber-950/40 border border-amber-700/60 text-xs text-amber-200">
              {promptReason}
            </div>
          )}

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor={inputId}
                className="text-xs font-mono uppercase tracking-wider text-stone-300 flex items-center gap-1.5"
              >
                <KeyRound className="w-3.5 h-3.5 text-amber-400" />
                <span>API Access Token</span>
              </label>
              <input
                ref={tokenInputRef}
                id={inputId}
                type="password"
                autoFocus
                autoComplete="current-password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                disabled={isSubmitting}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? errorId : undefined}
                placeholder="Enter server API authentication token..."
                className="w-full px-3.5 py-2.5 rounded-lg bg-stone-950 border border-stone-700 focus:border-amber-500 focus:outline-none text-sm text-stone-100 placeholder-stone-500 font-mono"
              />
            </div>

            {error && (
              <div
                id={errorId}
                role="alert"
                className="p-3 rounded-lg bg-rose-950/50 border border-rose-800 text-xs text-rose-200"
              >
                {error}
              </div>
            )}

            <div className="flex items-center justify-end gap-2.5 pt-2">
              <button
                type="button"
                onClick={requestClose}
                disabled={isSubmitting}
                className="px-4 py-2 rounded-lg bg-stone-800 hover:bg-stone-700 text-stone-200 text-xs font-semibold transition-colors cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={isSubmitting || !token.trim()}
                className="px-4 py-2 rounded-lg bg-amber-600 hover:bg-amber-500 disabled:bg-stone-800 text-stone-100 disabled:text-stone-500 text-xs font-semibold uppercase tracking-wider inline-flex items-center gap-1.5 transition-colors cursor-pointer disabled:cursor-not-allowed"
              >
                {isSubmitting ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>Verifying...</span>
                  </>
                ) : (
                  <span>Sign In</span>
                )}
              </button>
            </div>
          </form>
        </div>
      )}
    </dialog>
  );
};
