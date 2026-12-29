import { useEffect } from "react";
import { Download, Maximize2, MoreVertical, Share, Smartphone, X } from "lucide-react";
import type { PlatformKind } from "../lib/fullscreen";

export interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
}

interface FullscreenGuideModalProps {
  open: boolean;
  platform: PlatformKind;
  isStandalone: boolean;
  canPromptInstall: boolean;
  onTriggerInstall: () => void;
  onClose: () => void;
  onDontShowAgain?: () => void;
}

export function FullscreenGuideModal({
  open,
  platform,
  isStandalone,
  canPromptInstall,
  onTriggerInstall,
  onClose,
  onDontShowAgain,
}: FullscreenGuideModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/55 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-labelledby="fullscreen-guide-title"
    >
      <div
        className="w-full max-w-md rounded-t-3xl border border-slate-200 bg-white p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] text-slate-900 shadow-2xl sm:rounded-2xl sm:pb-5 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-sky-500/12 text-sky-600 dark:bg-sky-500/20 dark:text-sky-400">
              <Maximize2 className="h-4.5 w-4.5" />
            </span>
            <div>
              <h2 id="fullscreen-guide-title" className="text-sm font-bold leading-tight">
                Usar em Tela Cheia de verdade
              </h2>
              <p className="mt-0.5 text-[11.5px] text-slate-500 dark:text-[#9BA3B0]">
                Remova a barra de pesquisa e notificações no celular
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Fechar"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {isStandalone ? (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200">
            O app já está instalado em modo aplicativo. Use o botão de <strong>Tela Cheia</strong> para ocultar também a barra superior do site.
          </div>
        ) : (
          <div className="space-y-3 text-xs">
            {canPromptInstall && (
              <button
                type="button"
                onClick={onTriggerInstall}
                className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-sky-700 active:scale-[0.98]"
              >
                <Download className="h-4 w-4" />
                <span>Instalar app em Tela Cheia</span>
              </button>
            )}

            {platform === "ios" ? (
              <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#0D1117]">
                <div className="flex items-center gap-1.5 font-semibold text-slate-900 dark:text-[#F0F6FC]">
                  <Smartphone className="h-3.5 w-3.5 text-sky-500" />
                  <span>No iPhone / iPad (Safari)</span>
                </div>
                <ol className="space-y-1.5 pl-4 text-[12px] leading-relaxed text-slate-600 list-decimal dark:text-[#C9D1D9]">
                  <li>
                    Toque no ícone <strong>Compartilhar</strong>{" "}
                    <Share className="inline h-3.5 w-3.5 align-[-2px] text-sky-500" /> na barra do Safari.
                  </li>
                  <li>
                    Escolha <strong>Adicionar à Tela de Início</strong>.
                  </li>
                  <li>
                    Abra pelo novo ícone <strong>ESTUDOS</strong> — a barra de endereço some completamente.
                  </li>
                </ol>
                <p className="pt-1 text-[11px] text-slate-500 dark:text-[#8B949E]">
                  No iPhone, o Safari não permite ocultar a barra do navegador por dentro de uma aba comum; só abrindo pelo ícone na Tela de Início.
                </p>
              </div>
            ) : platform === "android" ? (
              <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#0D1117]">
                <div className="flex items-center gap-1.5 font-semibold text-slate-900 dark:text-[#F0F6FC]">
                  <Smartphone className="h-3.5 w-3.5 text-sky-500" />
                  <span>No Android (Chrome / Edge)</span>
                </div>
                <ol className="space-y-1.5 pl-4 text-[12px] leading-relaxed text-slate-600 list-decimal dark:text-[#C9D1D9]">
                  <li>
                    Toque no menu{" "}
                    <MoreVertical className="inline h-3.5 w-3.5 align-[-2px] text-sky-500" /> do navegador.
                  </li>
                  <li>
                    Toque em <strong>Instalar aplicativo</strong> (ou <strong>Adicionar à tela inicial</strong>).
                  </li>
                  <li>
                    Ao abrir o app <strong>ESTUDOS</strong>, ele inicia sem barra de pesquisa e sem barra de notificações.
                  </li>
                </ol>
                <p className="pt-1 text-[11px] text-slate-500 dark:text-[#8B949E]">
                  Você também pode tocar no botão de expandir para entrar em tela cheia imediatamente no navegador.
                </p>
              </div>
            ) : (
              <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#0D1117]">
                <p className="leading-relaxed text-slate-600 dark:text-[#C9D1D9]">
                  Use o botão de <strong>Tela Cheia</strong> (ou <kbd className="rounded border border-slate-300 bg-white px-1.5 py-0.5 font-mono text-[10px] dark:border-slate-600 dark:bg-[#161B22]">F11</kbd>) para ocultar a barra do navegador e o topo do site.
                </p>
                <p className="text-[11px] text-slate-500 dark:text-[#8B949E]">
                  No celular, adicione este site à Tela Inicial para abrir sempre em modo aplicativo sem barra de pesquisa nem notificações.
                </p>
              </div>
            )}
          </div>
        )}

        <div className="mt-4 flex items-center justify-between gap-2">
          {onDontShowAgain && !isStandalone ? (
            <button
              type="button"
              onClick={onDontShowAgain}
              className="text-[11.5px] font-medium text-slate-500 transition hover:text-slate-800 dark:text-[#8B949E] dark:hover:text-[#F0F6FC]"
            >
              Não mostrar de novo
            </button>
          ) : (
            <span />
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
          >
            Entendi
          </button>
        </div>
      </div>
    </div>
  );
}
