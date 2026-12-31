import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Compass,
  Edit3,
  ExternalLink,
  Globe,
  ImagePlus,
  Layers,
  Loader2,
  MessageCircle,
  MoreHorizontal,
  PauseCircle,
  Scissors,
  Send,
  ShieldCheck,
  Sparkles,
  Wand2,
  X,
} from "lucide-react";
import {
  api,
  extractAiMeta,
  type AiMeta,
  type GuidelineAuditData,
  type StudyMode,
} from "../lib/api";
import type { PerguntaPendente, V4Card } from "../lib/types";
import { AiTelemetryDetails } from "./AiTelemetryDetails";
import { CardAiChat } from "./CardAiChat";
import { FlashcardV4Compare, FlashcardV4Preview } from "./FlashcardV4Preview";
import { PerguntasCard } from "./PerguntasCard";

export interface CardAiStudioPanelProps {
  cardKey: string;
  cardOriginal: V4Card;
  draft: V4Card | null;
  studyMode: StudyMode;
  dark: boolean;

  /** Quando true (Revisar/Reciclar), começa recolhido numa barra minimalista de 1 linha */
  collapsible?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;

  /** Ações rápidas da barra minimalista e do menu ⋯ */
  onEditManual?: () => void;
  onSuspend?: () => void;
  onMedicalImage?: () => void;
  onFragment?: () => void;

  /** Ações de IA */
  onImprove: () => void;
  onImproveInBackground?: () => void;
  onContextualize?: () => void;
  onSubmitInstruction: (instruction: string) => void;
  onApplyDraft: () => void;
  onEditDraftInVisual?: () => void;
  onDiscardDraft: () => void;
  onChatDraft: (newCard: V4Card) => void;

  /** Estado controlado */
  busy: boolean;
  contextualizing?: boolean;
  saving?: boolean;
  aiRunning?: boolean;
  onCancelAi?: () => void;
  aiMeta?: AiMeta | null;
  aiNote?: string;
  aiNoteSeq?: number;
  error?: string;

  /** Perguntas pendentes (quando a IA pede esclarecimento) */
  perguntas?: PerguntaPendente[];
  onSubmitPerguntas?: (respostas: Record<string, string>) => void;
  onSkipPerguntas?: () => void;

  /** Campo único de instrução + trecho alvo */
  instruction: string;
  onInstructionChange: (value: string) => void;
  snippet: string;
  onSnippetChange: (value: string) => void;
  snippetMode: boolean;
  onSnippetModeChange: (value: boolean) => void;

  /** Exibe preview do card base dentro do painel quando não há rascunho (ex.: modal da Coleção) */
  showBasePreviewWhenNoDraft?: boolean;
  className?: string;
}

export function CardAiStudioPanel({
  cardKey,
  cardOriginal,
  draft,
  studyMode,
  dark,
  collapsible = true,
  open: controlledOpen,
  onOpenChange,
  onEditManual,
  onSuspend,
  onMedicalImage,
  onFragment,
  onImprove,
  onImproveInBackground,
  onContextualize,
  onSubmitInstruction,
  onApplyDraft,
  onEditDraftInVisual,
  onDiscardDraft,
  onChatDraft,
  busy,
  contextualizing = false,
  saving = false,
  aiRunning = false,
  onCancelAi,
  aiMeta = null,
  aiNote = "",
  aiNoteSeq = 0,
  error = "",
  perguntas = [],
  onSubmitPerguntas,
  onSkipPerguntas,
  instruction,
  onInstructionChange,
  snippet,
  onSnippetChange,
  snippetMode,
  onSnippetModeChange,
  showBasePreviewWhenNoDraft = false,
  className = "",
}: CardAiStudioPanelProps) {
  const [internalOpen, setInternalOpen] = useState(!collapsible);
  const [activeTab, setActiveTab] = useState<"adjust" | "chat">("adjust");
  const [menuOpen, setMenuOpen] = useState(false);
  const [chatMsgCount, setChatMsgCount] = useState(0);
  const [dismissedNoteSeq, setDismissedNoteSeq] = useState(0);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditResult, setAuditResult] = useState<GuidelineAuditData | null>(null);
  const [auditMeta, setAuditMeta] = useState<AiMeta | null>(null);
  const [auditError, setAuditError] = useState("");

  const menuRef = useRef<HTMLDivElement | null>(null);
  const compareRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const auditAbortRef = useRef<AbortController | null>(null);

  const isOpen = collapsible ? (controlledOpen ?? internalOpen) : true;
  const setOpen = (next: boolean) => {
    if (controlledOpen === undefined) setInternalOpen(next);
    onOpenChange?.(next);
  };

  // Reseta estado visual interno ao trocar de card
  useEffect(() => {
    if (auditAbortRef.current) {
      auditAbortRef.current.abort();
      auditAbortRef.current = null;
    }
    setActiveTab("adjust");
    setMenuOpen(false);
    setChatMsgCount(0);
    setDismissedNoteSeq(0);
    setAuditLoading(false);
    setAuditResult(null);
    setAuditMeta(null);
    setAuditError("");
  }, [cardKey]);

  useEffect(() => {
    return () => {
      if (auditAbortRef.current) {
        auditAbortRef.current.abort();
        auditAbortRef.current = null;
      }
    };
  }, []);

  // Abre automaticamente quando surge rascunho ou pergunta pendente
  useEffect(() => {
    if (collapsible && (draft || perguntas.length > 0)) {
      setOpen(true);
    }
  }, [collapsible, draft, perguntas.length]);

  // Fecha menu ⋯ ao clicar fora
  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    return () => document.removeEventListener("mousedown", onPointerDown);
  }, [menuOpen]);

  const activeCard = draft ?? cardOriginal;
  const hasContextDrawer = /Entender do zero/i.test(activeCard.verso || "");
  const cleanSnippet = snippet.trim();
  const cleanNote = (aiNote || "").trim();
  const showNote = Boolean(cleanNote) && dismissedNoteSeq !== aiNoteSeq;
  const hasOverflowItems = Boolean(onMedicalImage || onFragment || onSuspend);

  const isImproving = busy && !contextualizing;
  const canSubmitComposer = Boolean(instruction.trim() || cleanSnippet) && !busy && !contextualizing;

  async function handleAuditGuidelines() {
    if (auditLoading || busy || contextualizing) return;
    if (auditAbortRef.current) auditAbortRef.current.abort();
    const ctrl = new AbortController();
    auditAbortRef.current = ctrl;
    setAuditLoading(true);
    setAuditError("");
    try {
      const env = await api.auditCardGuidelines(
        {
          card: activeCard,
          frente: activeCard.frente,
          verso: activeCard.verso,
          deck: activeCard.deck,
          tags: activeCard.tags,
          foco_usuario: instruction.trim() || cleanSnippet || "",
        },
        { signal: ctrl.signal }
      );
      setAuditResult(env.dados);
      setAuditMeta(extractAiMeta(env));
    } catch (err) {
      const msg =
        err && typeof err === "object" && "name" in err && (err as { name?: string }).name === "AbortError"
          ? ""
          : err instanceof Error
          ? err.message
          : "Não foi possível conferir diretrizes agora.";
      if (msg) setAuditError(msg);
    } finally {
      if (auditAbortRef.current === ctrl) auditAbortRef.current = null;
      setAuditLoading(false);
    }
  }

  const composerPlaceholder = cleanSnippet
    ? "O que mudar neste trecho?"
    : draft
    ? "Pedir ajuste neste rascunho..."
    : "Descreva um ajuste específico no card...";

  const composerBtnLabel = cleanSnippet
    ? "Alterar"
    : draft
    ? "Refinar"
    : "Aplicar";

  const handleComposerSubmit = () => {
    if (!canSubmitComposer) return;
    onSubmitInstruction(instruction.trim());
  };

  const focusDraftReview = () => {
    setActiveTab("adjust");
    setOpen(true);
    requestAnimationFrame(() => {
      compareRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  };

  const subtleBtn =
    "border-slate-200/90 bg-white text-slate-700 hover:bg-slate-50 dark:border-white/[0.11] dark:bg-[#161B22] dark:text-[#D1D9E0] dark:hover:bg-[#1F2630]";
  const actionTile =
    "flex items-center justify-center gap-1.5 rounded-xl border border-slate-200/90 bg-slate-50/70 px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100 active:scale-[0.98] disabled:opacity-50 dark:border-white/[0.09] dark:bg-[#0D1117]/75 dark:text-[#E6EDF3] dark:hover:bg-[#1F2630]";
  const inputSurface =
    "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-white/[0.12] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";

  const quickActionsCount =
    1 + (onContextualize ? 1 : 0) + (onMedicalImage ? 1 : 0) + (onFragment ? 1 : 0);

  return (
    <div className={className}>
      {/* Atalho contextual quando o usuário seleciona texto no card com o painel recolhido */}
      {collapsible && !isOpen && cleanSnippet && (
        <div className="mb-2 flex items-center justify-between gap-2 rounded-xl border border-amber-300/75 bg-amber-50/90 px-3 py-1.5 text-[11px] text-amber-950 dark:border-amber-500/35 dark:bg-amber-950/45 dark:text-amber-200">
          <span className="truncate">
            Trecho: <strong>&ldquo;{cleanSnippet}&rdquo;</strong>
          </span>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                setActiveTab("adjust");
                setOpen(true);
                requestAnimationFrame(() => inputRef.current?.focus());
              }}
              className="rounded-lg bg-amber-600 px-2 py-0.5 text-[10.5px] font-semibold text-white transition hover:bg-amber-700"
            >
              Ajustar
            </button>
            <button
              type="button"
              onClick={() => onSnippetChange("")}
              aria-label="Limpar trecho selecionado"
              className="rounded p-0.5 opacity-70 hover:opacity-100"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        </div>
      )}

      {/* Barra minimalista de 1 linha abaixo do flashcard */}
      {collapsible && (
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            disabled={busy && !isOpen}
            onClick={() => setOpen(!isOpen)}
            aria-expanded={isOpen}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition active:scale-[0.98] disabled:opacity-50 ${
              isOpen
                ? "border-indigo-500/50 bg-indigo-500/10 text-indigo-700 dark:border-indigo-400/45 dark:bg-indigo-500/15 dark:text-indigo-200"
                : subtleBtn
            }`}
          >
            {busy || contextualizing ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-500" />
            ) : (
              <Sparkles className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
            )}
            <span>{isOpen ? "Fechar IA" : "IA / Melhorar"}</span>
            {!isOpen && (draft || chatMsgCount > 0) && (
              <span className="h-1.5 w-1.5 rounded-full bg-indigo-500 dark:bg-sky-400" />
            )}
          </button>

          <div className="flex items-center gap-1.5">
            {onEditManual && (
              <button
                type="button"
                disabled={busy}
                onClick={onEditManual}
                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition active:scale-[0.98] disabled:opacity-50 ${subtleBtn}`}
              >
                <Edit3 className="h-3.5 w-3.5 text-sky-500" />
                <span>Editar</span>
              </button>
            )}

            {hasOverflowItems && (
              <div className="relative" ref={menuRef}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setMenuOpen((v) => !v)}
                  aria-label="Mais ações do card"
                  aria-expanded={menuOpen}
                  className={`inline-flex h-[32px] w-[32px] items-center justify-center rounded-xl border transition active:scale-[0.96] disabled:opacity-50 ${subtleBtn}`}
                >
                  <MoreHorizontal className="h-4 w-4" />
                </button>

                {menuOpen && (
                  <div className="absolute right-0 bottom-10 z-30 w-48 rounded-2xl border border-slate-200/95 bg-white p-1.5 shadow-xl dark:border-white/[0.14] dark:bg-[#161B22]">
                    {onMedicalImage && (
                      <button
                        type="button"
                        onClick={() => {
                          setMenuOpen(false);
                          onMedicalImage();
                        }}
                        className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs font-medium text-slate-700 transition hover:bg-slate-100 dark:text-[#E6EDF3] dark:hover:bg-[#1F2630]"
                      >
                        <ImagePlus className="h-3.5 w-3.5 text-emerald-500" />
                        <span>Imagem médica</span>
                      </button>
                    )}
                    {onFragment && (
                      <button
                        type="button"
                        onClick={() => {
                          setMenuOpen(false);
                          onFragment();
                        }}
                        className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs font-medium text-slate-700 transition hover:bg-slate-100 dark:text-[#E6EDF3] dark:hover:bg-[#1F2630]"
                      >
                        <Layers className="h-3.5 w-3.5 text-violet-500" />
                        <span>Fragmentar card</span>
                      </button>
                    )}
                    {onSuspend && (
                      <>
                        {(onMedicalImage || onFragment) && (
                          <div className="my-1 border-t border-slate-100 dark:border-white/[0.08]" />
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setMenuOpen(false);
                            onSuspend();
                          }}
                          className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs font-medium text-amber-700 transition hover:bg-amber-50 dark:text-amber-300 dark:hover:bg-amber-950/40"
                        >
                          <PauseCircle className="h-3.5 w-3.5" />
                          <span>Suspender card</span>
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Painel unificado e plano (sem bordas aninhadas) */}
      {isOpen && (
        <div
          className={`${
            collapsible ? "mt-2.5" : ""
          } rounded-2xl border border-slate-200/90 bg-white text-slate-900 dark:border-white/[0.1] dark:bg-[#161B22] dark:text-[#F0F6FC]`}
        >
          {/* Cabeçalho minimalista com 2 abas: Ajustar | Conversar */}
          <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-3 py-2 dark:border-white/[0.08]">
            <div className="inline-flex rounded-xl bg-slate-100 p-0.5 dark:bg-[#0D1117]">
              <button
                type="button"
                onClick={() => setActiveTab("adjust")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[11.5px] font-semibold transition ${
                  activeTab === "adjust"
                    ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <Wand2 className="h-3 w-3 text-indigo-500 dark:text-indigo-400" />
                <span>Ajustar</span>
                {draft && (
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" title="Rascunho pronto" />
                )}
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("chat")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[11.5px] font-semibold transition ${
                  activeTab === "chat"
                    ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <MessageCircle className="h-3 w-3 text-sky-500 dark:text-sky-400" />
                <span>Conversar</span>
                {chatMsgCount > 0 && (
                  <span className="rounded-full bg-indigo-500/15 px-1.5 text-[10px] font-bold text-indigo-700 dark:text-indigo-300">
                    {chatMsgCount}
                  </span>
                )}
              </button>
            </div>

            {collapsible && (
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Recolher painel de IA"
                className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/[0.06] dark:hover:text-slate-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="p-3 sm:p-3.5">
            {/* === ABA AJUSTAR === */}
            <div className={activeTab === "adjust" ? "space-y-3" : "hidden"}>
              {/* Grade simétrica de ações rápidas */}
              <div
                className={`grid gap-1.5 ${
                  quickActionsCount <= 2
                    ? "grid-cols-2"
                    : quickActionsCount === 3
                    ? "grid-cols-2 sm:grid-cols-3"
                    : "grid-cols-2 sm:grid-cols-4"
                }`}
              >
                <button
                  type="button"
                  disabled={busy || contextualizing}
                  onClick={onImprove}
                  className="flex items-center justify-center gap-1.5 rounded-xl bg-gradient-to-r from-indigo-600 to-sky-600 px-3 py-2 text-xs font-semibold text-white transition hover:from-indigo-700 hover:to-sky-700 active:scale-[0.98] disabled:opacity-50"
                >
                  {isImproving ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  <span className="truncate">{isImproving ? "Melhorando..." : "Melhorar V4"}</span>
                </button>

                {onContextualize && (
                  <button
                    type="button"
                    disabled={busy || contextualizing}
                    onClick={onContextualize}
                    title={
                      hasContextDrawer
                        ? "Refazer trilha e gaveta Entender do zero (abre preview antes de salvar)"
                        : "Adicionar trilha na frente e gaveta explicativa no verso"
                    }
                    className={actionTile}
                  >
                    {contextualizing ? (
                      <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-500" />
                    ) : (
                      <Compass className="h-3.5 w-3.5 shrink-0 text-indigo-500 dark:text-indigo-400" />
                    )}
                    <span className="truncate">
                      {contextualizing ? "Gerando..." : "Entender do 0"}
                    </span>
                    {hasContextDrawer && !contextualizing && (
                      <Check
                        className="h-3 w-3 shrink-0 text-emerald-500"
                        aria-label="Já possui contexto"
                      />
                    )}
                  </button>
                )}

                {onMedicalImage && (
                  <button
                    type="button"
                    disabled={busy || contextualizing}
                    onClick={onMedicalImage}
                    className={actionTile}
                  >
                    <ImagePlus className="h-3.5 w-3.5 shrink-0 text-emerald-500" />
                    <span className="truncate">Imagem</span>
                  </button>
                )}

                {onFragment && (
                  <button
                    type="button"
                    disabled={busy || contextualizing}
                    onClick={onFragment}
                    className={actionTile}
                  >
                    <Layers className="h-3.5 w-3.5 shrink-0 text-violet-500" />
                    <span className="truncate">Fragmentar</span>
                  </button>
                )}
              </div>

              {/* Ações secundárias: Melhorar em 2º plano (segue a fila sem travar) + Conferir diretriz (Web) */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  {onImproveInBackground && (
                    <button
                      type="button"
                      disabled={busy || contextualizing}
                      onClick={onImproveInBackground}
                      title="Melhora este card em 2º plano (com a instrução digitada, se houver), pula para o próximo agora e devolve o card pronto logo no próximo da fila (+1)"
                      className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-300/80 bg-indigo-50/80 px-2.5 py-1.5 text-[11.5px] font-semibold text-indigo-800 transition hover:bg-indigo-100/85 active:scale-[0.98] disabled:opacity-50 dark:border-indigo-500/40 dark:bg-indigo-950/40 dark:text-indigo-200 dark:hover:bg-indigo-900/50"
                    >
                      <Sparkles className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
                      <span>Melhorar em 2º plano</span>
                      <ArrowRight className="h-3 w-3 opacity-80" />
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={auditLoading || busy || contextualizing}
                    onClick={() => void handleAuditGuidelines()}
                    title="Conferir doses, critérios e condutas contra diretrizes médicas atualizadas na web"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-sky-300/75 bg-sky-50/75 px-2.5 py-1.5 text-[11.5px] font-semibold text-sky-800 transition hover:bg-sky-100/80 active:scale-[0.98] disabled:opacity-50 dark:border-sky-500/35 dark:bg-sky-950/35 dark:text-sky-200 dark:hover:bg-sky-900/45"
                  >
                    {auditLoading ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-600 dark:text-sky-400" />
                    ) : (
                      <Globe className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                    )}
                    <span>{auditLoading ? "Conferindo diretrizes..." : "Conferir diretriz (Web)"}</span>
                  </button>
                </div>
                {auditResult && (
                  <button
                    type="button"
                    onClick={() => {
                      setAuditResult(null);
                      setAuditMeta(null);
                    }}
                    className="text-[11px] font-medium text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                  >
                    Ocultar parecer
                  </button>
                )}
              </div>

              {auditError && (
                <div className="rounded-xl border border-rose-300/70 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-500/35 dark:bg-rose-950/40 dark:text-rose-200">
                  {auditError}
                </div>
              )}

              {auditResult && (
                <div
                  className={`space-y-2 rounded-xl border px-3 py-2.5 text-xs ${
                    auditResult.status === "erro_encontrado"
                      ? "border-rose-300/80 bg-rose-50/80 text-rose-950 dark:border-rose-500/40 dark:bg-rose-950/35 dark:text-rose-100"
                      : auditResult.status === "atualizado"
                      ? "border-emerald-300/80 bg-emerald-50/80 text-emerald-950 dark:border-emerald-500/40 dark:bg-emerald-950/35 dark:text-emerald-100"
                      : "border-amber-300/80 bg-amber-50/80 text-amber-950 dark:border-amber-500/40 dark:bg-amber-950/35 dark:text-amber-100"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-bold">
                      {auditResult.status === "atualizado" ? (
                        <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                      ) : (
                        <AlertTriangle
                          className={`h-4 w-4 ${
                            auditResult.status === "erro_encontrado"
                              ? "text-rose-600 dark:text-rose-400"
                              : "text-amber-600 dark:text-amber-400"
                          }`}
                        />
                      )}
                      <span>
                        {auditResult.status === "atualizado"
                          ? "Diretriz atualizada"
                          : auditResult.status === "erro_encontrado"
                          ? "Divergência clínica encontrada"
                          : "Ponto de atenção na diretriz"}
                      </span>
                    </span>
                    <span className="rounded-full bg-white/70 px-2 py-0.5 text-[10px] font-semibold opacity-85 dark:bg-black/25">
                      {auditResult.usou_busca_web ? "Google Search Web" : "Revisão do modelo"}
                    </span>
                  </div>

                  <p className="leading-relaxed">{auditResult.resumo}</p>

                  {auditResult.achados.length > 0 && (
                    <ul className="space-y-1.5 border-t border-current/10 pt-2 text-[11.5px]">
                      {auditResult.achados.map((a, idx) => (
                        <li key={idx} className="rounded-lg bg-white/65 px-2.5 py-1.5 dark:bg-black/25">
                          {a.trecho && (
                            <div className="text-[10.5px] opacity-75">
                              Trecho: <strong>{a.trecho}</strong>
                            </div>
                          )}
                          <div>
                            <strong>Problema:</strong> {a.problema}
                          </div>
                          {a.correcao && (
                            <div>
                              <strong>Correto:</strong> {a.correcao}
                            </div>
                          )}
                          {a.diretriz && (
                            <div className="text-[10.5px] opacity-75">Fonte/Diretriz: {a.diretriz}</div>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}

                  {auditResult.fontes.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1 border-t border-current/10 pt-1.5">
                      <span className="text-[10px] font-semibold opacity-80">Fontes web:</span>
                      {auditResult.fontes.slice(0, 5).map((src, idx) => (
                        <a
                          key={`${src.uri}-${idx}`}
                          href={src.uri}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex max-w-[220px] items-center gap-1 truncate rounded-full border border-sky-400/50 bg-white/85 px-2 py-0.5 text-[10px] font-medium text-sky-800 hover:bg-sky-50 dark:border-sky-400/35 dark:bg-slate-900/75 dark:text-sky-200"
                          title={src.title || src.uri}
                        >
                          <span className="truncate">{src.title || src.domain || "Link"}</span>
                          <ExternalLink className="h-2.5 w-2.5 shrink-0 opacity-75" />
                        </a>
                      ))}
                    </div>
                  )}

                  {auditResult.card_sugerido && (
                    <div className="pt-1">
                      <button
                        type="button"
                        onClick={() => {
                          if (!auditResult.card_sugerido) return;
                          onChatDraft({
                            ...auditResult.card_sugerido,
                            card_id: auditResult.card_sugerido.card_id ?? cardOriginal.card_id,
                            note_id: auditResult.card_sugerido.note_id ?? cardOriginal.note_id,
                            deck: auditResult.card_sugerido.deck || cardOriginal.deck,
                          });
                          focusDraftReview();
                        }}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-[11px] font-semibold text-white transition hover:bg-indigo-700"
                      >
                        <Check className="h-3.5 w-3.5" />
                        <span>Carregar correção como rascunho</span>
                      </button>
                    </div>
                  )}

                  {auditMeta && <AiTelemetryDetails meta={auditMeta} minimal />}
                </div>
              )}

              {/* Composer único (instrução + trecho específico integrado) */}
              <div className="space-y-1.5">
                {cleanSnippet && (
                  <div className="flex items-center justify-between gap-2 rounded-xl border border-amber-300/70 bg-amber-50/90 px-2.5 py-1 text-[11px] text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/40 dark:text-amber-200">
                    <span className="truncate font-medium">
                      Alvo: <strong>&ldquo;{cleanSnippet}&rdquo;</strong>
                    </span>
                    <button
                      type="button"
                      onClick={() => onSnippetChange("")}
                      aria-label="Limpar trecho alvo"
                      className="shrink-0 rounded p-0.5 opacity-75 hover:opacity-100"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                )}

                {snippetMode && (
                  <input
                    className={`w-full rounded-xl border px-3 py-1.5 text-xs ${inputSurface}`}
                    value={snippet}
                    onChange={(e) => onSnippetChange(e.target.value)}
                    placeholder="Cole ou selecione no card o trecho exato a alterar..."
                  />
                )}

                <div className="flex items-end gap-1.5">
                  <button
                    type="button"
                    disabled={busy || contextualizing}
                    onClick={() => onSnippetModeChange(!snippetMode)}
                    title="Alterar trecho específico"
                    aria-label="Alterar trecho específico"
                    aria-pressed={snippetMode || Boolean(cleanSnippet)}
                    className={`inline-flex h-[38px] shrink-0 items-center justify-center gap-1 rounded-xl border px-2.5 text-xs font-semibold transition disabled:opacity-50 ${
                      snippetMode || cleanSnippet
                        ? "border-amber-500/60 bg-amber-50 text-amber-800 dark:border-amber-400/45 dark:bg-amber-950/45 dark:text-amber-200"
                        : subtleBtn
                    }`}
                  >
                    <Scissors className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">Trecho</span>
                  </button>

                  <textarea
                    ref={inputRef}
                    rows={1}
                    value={instruction}
                    disabled={busy || contextualizing}
                    onChange={(e) => onInstructionChange(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        e.stopPropagation();
                        handleComposerSubmit();
                      }
                    }}
                    placeholder={composerPlaceholder}
                    className={`min-h-[38px] flex-1 resize-none rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                  />

                  <button
                    type="button"
                    disabled={!canSubmitComposer}
                    onClick={handleComposerSubmit}
                    className="inline-flex h-[38px] shrink-0 items-center justify-center gap-1 rounded-xl bg-slate-900 px-3 text-xs font-semibold text-white transition hover:bg-slate-800 active:scale-[0.98] disabled:opacity-40 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
                  >
                    {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                    <span>{composerBtnLabel}</span>
                  </button>
                </div>
              </div>

              {error && (
                <div className="rounded-xl border border-rose-300/70 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-500/35 dark:bg-rose-950/40 dark:text-rose-200">
                  {error}
                </div>
              )}

              {/* Perguntas de esclarecimento quando necessário */}
              {perguntas.length > 0 && onSubmitPerguntas && onSkipPerguntas && (
                <PerguntasCard
                  perguntas={perguntas}
                  loading={busy}
                  onSubmit={onSubmitPerguntas}
                  onSkip={onSkipPerguntas}
                />
              )}

              {/* Nota compacta da melhoria (no lugar certo, sem abrir o chat) */}
              {showNote && (
                <div className="flex items-start justify-between gap-2 rounded-xl bg-indigo-50/75 px-3 py-2 text-[11.5px] leading-relaxed text-indigo-950 dark:bg-indigo-950/35 dark:text-indigo-100">
                  <div className="min-w-0">
                    <div className="mb-0.5 flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-300">
                      <Sparkles className="h-3 w-3" />
                      <span>O que mudou</span>
                    </div>
                    <p className="whitespace-pre-wrap break-words">{cleanNote}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setDismissedNoteSeq(aiNoteSeq || -1)}
                    aria-label="Ocultar nota da melhoria"
                    className="shrink-0 rounded-md p-0.5 opacity-60 hover:opacity-100"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}

              {/* Comparativo Antes × Depois + aprovação */}
              {draft ? (
                <div ref={compareRef} className="space-y-3 border-t border-slate-100 pt-3 dark:border-white/[0.08]">
                  <FlashcardV4Compare
                    original={cardOriginal}
                    updated={draft}
                    dark={dark}
                    onTextSelect={(txt) => onSnippetChange(txt)}
                  />

                  <div className="flex flex-wrap items-center justify-center gap-2">
                    <button
                      type="button"
                      disabled={busy || saving}
                      onClick={onApplyDraft}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-indigo-600 to-sky-600 px-4 py-2 text-xs font-bold text-white shadow-2xs transition hover:from-indigo-700 hover:to-sky-700 active:scale-[0.98] disabled:opacity-50"
                    >
                      {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                      <span>{saving ? "Salvando..." : "Salvar no card"}</span>
                    </button>

                    {onEditDraftInVisual && (
                      <button
                        type="button"
                        disabled={busy || saving}
                        onClick={onEditDraftInVisual}
                        className={`rounded-xl border px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${subtleBtn}`}
                      >
                        Editar no Visual
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={busy || saving}
                      onClick={onDiscardDraft}
                      className={`rounded-xl border px-3 py-2 text-xs font-medium transition disabled:opacity-50 ${subtleBtn}`}
                    >
                      Descartar
                    </button>
                  </div>
                </div>
              ) : showBasePreviewWhenNoDraft ? (
                <div className="space-y-1.5 border-t border-slate-100 pt-3 dark:border-white/[0.08]">
                  <FlashcardV4Preview
                    card={cardOriginal}
                    dark={dark}
                    showBack
                    onTextSelect={(txt) => onSnippetChange(txt)}
                  />
                  <p className="text-center text-[10.5px] text-slate-400 dark:text-[#7D8590]">
                    Selecione qualquer texto do card para editar um trecho específico.
                  </p>
                </div>
              ) : null}

              {/* Rodapé ultra discreto de status/telemetria */}
              {(aiRunning || aiMeta) && (
                <div className="flex items-center justify-end gap-2 pt-0.5">
                  {aiRunning ? (
                    <div className="inline-flex items-center gap-2 text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                      <Loader2 className="h-3 w-3 animate-spin text-indigo-500" />
                      <span>Processando com IA...</span>
                      {onCancelAi && (
                        <button
                          type="button"
                          onClick={onCancelAi}
                          className="underline decoration-dotted underline-offset-2 hover:text-slate-800 dark:hover:text-white"
                        >
                          Cancelar
                        </button>
                      )}
                    </div>
                  ) : (
                    <AiTelemetryDetails meta={aiMeta} minimal />
                  )}
                </div>
              )}
            </div>

            {/* === ABA CONVERSAR (mantida montada para preservar histórico) === */}
            <div className={activeTab === "chat" ? "space-y-2.5" : "hidden"}>
              {draft && (
                <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-300/70 bg-emerald-50/85 px-3 py-1.5 text-[11px] text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-950/40 dark:text-emerald-200">
                  <span className="font-medium">Há um rascunho pronto para aprovação</span>
                  <button
                    type="button"
                    onClick={focusDraftReview}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[10.5px] font-bold text-white transition hover:bg-emerald-700"
                  >
                    <span>Ver e salvar</span>
                    <ArrowRight className="h-3 w-3" />
                  </button>
                </div>
              )}

              <CardAiChat
                cardKey={cardKey}
                cardOriginal={cardOriginal}
                cardAtual={activeCard}
                trechoSelecionado={cleanSnippet}
                studyMode={studyMode}
                embedded
                dark={dark}
                disabled={busy || contextualizing}
                onCardDraft={onChatDraft}
                onReviewDraft={focusDraftReview}
                onTurnsCountChange={setChatMsgCount}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
