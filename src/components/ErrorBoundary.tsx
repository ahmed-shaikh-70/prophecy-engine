import React from 'react';
import { AlertTriangle, RefreshCw, RotateCcw, Trash2 } from 'lucide-react';
import { resetWorkspaceStorage } from '../utils/storageValidation';

interface ErrorBoundaryProps {
  children: React.ReactNode;
  fallbackTitle?: string;
  onReset?: () => void;
}

interface ErrorBoundaryState {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends React.Component<
  ErrorBoundaryProps,
  ErrorBoundaryState
> {
  constructor(props: ErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    console.error('ErrorBoundary caught a rendering error:', error, info);
  }

  private handleTryAgain = (): void => {
    this.setState({ hasError: false, error: null });
    this.props.onReset?.();
  };

  private handleReloadApp = (): void => {
    window.location.reload();
  };

  private handleResetWorkspaceAndReload = (): void => {
    resetWorkspaceStorage();
    this.setState({ hasError: false, error: null });
    this.props.onReset?.();
    window.location.reload();
  };

  render(): React.ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div
        role="alert"
        className="rounded-xl border border-rose-800/80 bg-stone-900/95 p-6 text-stone-100 shadow-2xl space-y-4 max-w-2xl mx-auto my-6"
      >
        <div className="flex items-start gap-3">
          <AlertTriangle className="w-6 h-6 text-rose-400 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <span className="text-[10px] font-mono uppercase tracking-widest text-rose-400 block">
              Interface Recovery Mode
            </span>
            <h2 className="font-serif font-bold text-xl text-stone-100">
              {this.props.fallbackTitle || 'Something went wrong while rendering this view'}
            </h2>
            <p className="text-xs text-stone-400 font-sans">
              An unexpected error interrupted rendering. You can try mounting this view again or reload the application.
            </p>
          </div>
        </div>

        {this.state.error?.message && (
          <div className="p-3 rounded-lg bg-stone-950 border border-stone-800 text-xs font-mono text-rose-200 break-words">
            {this.state.error.message}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <button
            type="button"
            onClick={this.handleTryAgain}
            className="px-4 py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-stone-100 text-xs font-mono font-semibold inline-flex items-center gap-1.5 transition-colors cursor-pointer"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Try Again</span>
          </button>
          <button
            type="button"
            onClick={this.handleReloadApp}
            className="px-4 py-2 rounded-lg bg-stone-950 hover:bg-stone-800 border border-stone-700 text-stone-200 text-xs font-mono inline-flex items-center gap-1.5 transition-colors cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Reload App</span>
          </button>
          <button
            type="button"
            onClick={this.handleResetWorkspaceAndReload}
            className="px-4 py-2 rounded-lg bg-rose-950/70 hover:bg-rose-900/70 border border-rose-700/70 text-rose-100 text-xs font-mono font-semibold inline-flex items-center gap-1.5 transition-colors cursor-pointer"
          >
            <Trash2 className="w-3.5 h-3.5 text-rose-300" />
            <span>Reset Workspace Data &amp; Reload</span>
          </button>
        </div>
      </div>
    );
  }
}

export default ErrorBoundary;
