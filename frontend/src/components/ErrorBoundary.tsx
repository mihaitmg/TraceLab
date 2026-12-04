/**
 * Last line of defence for rendering. Without it, an exception thrown while drawing any
 * panel unmounts the whole tree and leaves a blank screen; here it becomes a readable
 * diagnostic. "Reset view" runs `onReset` (the shell drops the recorded trace that failed
 * to draw) and renders the children again.
 */
import { AlertTriangle, RotateCcw } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

export interface ErrorBoundaryProps {
  children: ReactNode;
  /** Clears whatever state made the children throw, before they are drawn again. */
  onReset?: () => void;
  /** What "Reset view" keeps and discards, shown under the title. */
  resetHint?: string;
}

interface ErrorBoundaryState {
  error: Error | null;
  componentStack: string | null;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { error: null, componentStack: null };

  static getDerivedStateFromError(error: unknown): Partial<ErrorBoundaryState> {
    return { error: error instanceof Error ? error : new Error(String(error)), componentStack: null };
  }

  override componentDidCatch(_error: unknown, info: ErrorInfo): void {
    this.setState({ componentStack: info.componentStack ?? null });
  }

  private readonly reset = () => {
    this.props.onReset?.();
    this.setState({ error: null, componentStack: null });
  };

  override render(): ReactNode {
    const { error, componentStack } = this.state;
    if (!error) return this.props.children;
    return <CrashScreen error={error} componentStack={componentStack} resetHint={this.props.resetHint} onReset={this.reset} />;
  }
}

interface CrashScreenProps {
  error: Error;
  componentStack: string | null;
  resetHint: string | undefined;
  onReset: () => void;
}

function CrashScreen({ error, componentStack, resetHint, onReset }: CrashScreenProps) {
  return (
    <div className="flex h-full w-full items-center justify-center overflow-auto bg-canvas p-6 text-slate-100">
      <div role="alert" className="flex w-full max-w-2xl flex-col gap-4 rounded-xl border border-rose-500/30 bg-panel p-6 shadow-2xl">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 size-5 shrink-0 text-rose-400" />
          <div className="flex flex-col gap-1">
            <h1 className="text-sm font-semibold text-slate-100">TraceLab could not draw this view</h1>
            <p className="text-xs leading-relaxed text-slate-400">
              A panel threw while rendering.
              {resetHint && <> {resetHint}</>}
            </p>
          </div>
        </div>
        <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-line bg-canvas px-3 py-2 font-mono text-xs text-rose-200">
          {error.name}: {error.message}
        </pre>
        {componentStack && (
          <details className="text-xs">
            <summary className="cursor-pointer select-none text-slate-400 hover:text-slate-200">Component stack</summary>
            <pre className="mt-2 max-h-56 overflow-auto whitespace-pre rounded-lg border border-line bg-canvas px-3 py-2 font-mono text-[11px] text-slate-500">
              {componentStack.trim()}
            </pre>
          </details>
        )}
        <div className="flex justify-end">
          <button
            type="button"
            onClick={onReset}
            className="flex cursor-pointer items-center gap-1.5 rounded-md border border-sky-600/60 bg-sky-950/80 px-3 py-1.5 text-xs font-semibold text-sky-200 transition-colors hover:bg-sky-900"
          >
            <RotateCcw className="size-3.5" />
            Reset view
          </button>
        </div>
      </div>
    </div>
  );
}
