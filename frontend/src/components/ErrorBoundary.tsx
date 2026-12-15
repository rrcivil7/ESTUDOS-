import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";
import { resolveInitialTheme } from "../lib/theme";

interface Props {
  children: ReactNode;
  compact?: boolean;
  fallbackText?: string;
  onReset?: () => void;
}

interface State {
  hasError: boolean;
  errorMsg: string;
}

function isDarkPreferred(): boolean {
  try {
    if (typeof document !== "undefined" && document.documentElement.classList.contains("dark")) {
      return true;
    }
    return resolveInitialTheme() === "dark";
  } catch {
    return false;
  }
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, errorMsg: "" };

  static getDerivedStateFromError(error: Error): State {
    return {
      hasError: true,
      errorMsg: error?.message || "Erro inesperado de renderização.",
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("ErrorBoundary capturou erro:", error, info.componentStack);
  }

  private handleReset = () => {
    this.setState({ hasError: false, errorMsg: "" });
    this.props.onReset?.();
  };

  render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    const dark = isDarkPreferred();

    if (this.props.compact) {
      return (
        <div
          className={`rounded-2xl border p-5 text-center ${
            dark
              ? "border-red-900/50 bg-[#161B22] text-[#F0F6FC]"
              : "border-red-200 bg-red-50/70 text-slate-800 dark:border-red-900/50 dark:bg-[#161B22] dark:text-[#F0F6FC]"
          }`}
        >
          <div className="mx-auto mb-2 flex h-9 w-9 items-center justify-center rounded-full bg-red-500/15 text-red-500">
            <AlertTriangle className="h-4 w-4" />
          </div>
          <p className="text-sm font-semibold">Não foi possível renderizar este card</p>
          <p className={`mt-1 text-xs ${dark ? "text-[#9BA3B0]" : "text-slate-600 dark:text-[#9BA3B0]"}`}>
            {this.props.fallbackText || "O conteúdo HTML deste card está malformado."}
          </p>
          <button
            type="button"
            onClick={this.handleReset}
            className="mt-3 inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-700"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Tentar novamente
          </button>
        </div>
      );
    }

    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-[#F3F5F9] px-4 text-[#0F172A] dark:bg-[#0D1117] dark:text-[#F0F6FC]">
        <div className="w-full max-w-md rounded-3xl border border-slate-200 bg-white p-6 text-center shadow-xl dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-red-500/15 text-red-500">
            <AlertTriangle className="h-6 w-6" />
          </div>
          <h1 className="text-base font-bold">Algo saiu do esperado</h1>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
            Protegemos seus dados locais para evitar perda de progresso. Recarregue o aplicativo para continuar.
          </p>
          {this.state.errorMsg && (
            <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-left font-mono text-[11px] break-words text-slate-600 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117] dark:text-[#9BA3B0]">
              {this.state.errorMsg.slice(0, 180)}
            </div>
          )}
          <div className="mt-5 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-sky-700"
            >
              <RotateCcw className="h-4 w-4" />
              Recarregar
            </button>
            <button
              type="button"
              onClick={this.handleReset}
              className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-100 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700"
            >
              Tentar recuperar
            </button>
          </div>
        </div>
      </div>
    );
  }
}
