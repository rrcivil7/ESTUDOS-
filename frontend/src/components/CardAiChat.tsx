import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronUp, Loader2, RotateCcw, Send, Sparkles, X } from "lucide-react";
import {
  api,
  type AiEnvelope,
  type CardChatData,
  type CardChatMessage,
  type StudyMode,
} from "../lib/api";
import type { V4Card } from "../lib/types";

interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  atualizou_card?: boolean;
  resumo_mudanca?: string;
  card_snapshot?: V4Card | null;
  telemetry_line?: string;
  is_initial_note?: boolean;
}

export interface CardAiChatProps {
  cardKey: string;
  cardOriginal: V4Card;
  cardAtual: V4Card;
  trechoSelecionado?: string;
  contextoExtra?: string;
  studyMode: StudyMode;
  initialNote?: string;
  initialNoteSeq?: number;
  defaultOpen?: boolean;
  dark?: boolean;
  disabled?: boolean;
  compact?: boolean;
  onCardDraft: (newCard: V4Card) => void;
}

const QUICK_CHIPS = [
  "Explicar raciocínio",
  "Minha interpretação está certa?",
  "Deixar mais enxuto",
  "Aplicar ajuste no card",
];

function formatTelemetryLine(env: AiEnvelope<CardChatData>): string {
  const parts: string[] = [];
  if (env.model_used) parts.push(env.model_used);
  if (typeof env.elapsed_s === "number" && env.elapsed_s > 0) {
    parts.push(`${env.elapsed_s.toFixed(1)}s`);
  }
  if (typeof env.cost_usd === "number" && env.cost_usd > 0) {
    parts.push(`$${env.cost_usd.toFixed(4)}`);
  }
  return parts.join(" · ");
}

function getErrText(err: unknown): string {
  if (err && typeof err === "object") {
    const anyErr = err as { name?: string; message?: string };
    if (anyErr.name === "AbortError") return "Cancelado.";
    if (anyErr.message) return anyErr.message;
  }
  return "Não foi possível conversar com a IA agora.";
}

export function CardAiChat({
  cardKey,
  cardOriginal,
  cardAtual,
  trechoSelecionado = "",
  contextoExtra = "",
  studyMode,
  initialNote = "",
  initialNoteSeq = 0,
  defaultOpen = false,
  dark: _dark,
  disabled = false,
  compact = false,
  onCardDraft,
}: CardAiChatProps) {
  const [open, setOpen] = useState(defaultOpen);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const lastCardKeyRef = useRef<string>(cardKey);
  const lastNoteSeqRef = useRef<number>(0);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  // Reinicia histórico automaticamente ao trocar de card
  useEffect(() => {
    if (lastCardKeyRef.current !== cardKey) {
      lastCardKeyRef.current = cardKey;
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
      setTurns([]);
      setInput("");
      setError("");
      setLoading(false);
    }
  }, [cardKey]);

  // Cancela requisição em andamento ao desmontar
  useEffect(() => {
    return () => {
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
    };
  }, []);

  // Injeta nota_ia vinda de uma otimização 1-clique como primeira mensagem da IA
  useEffect(() => {
    const note = (initialNote || "").trim();
    if (!note) return;
    if (initialNoteSeq > 0 && lastNoteSeqRef.current === initialNoteSeq) return;
    lastNoteSeqRef.current = initialNoteSeq || 1;
    setTurns((prev) => {
      if (prev.length > 0 && prev[0]?.is_initial_note && prev[0].content === note) {
        return prev;
      }
      const noteTurn: ChatTurn = {
        id: `note-${initialNoteSeq}-${Date.now()}`,
        role: "assistant",
        content: note,
        is_initial_note: true,
      };
      return prev.length === 0 ? [noteTurn] : [noteTurn, ...prev.filter((t) => !t.is_initial_note)];
    });
    setOpen(true);
  }, [initialNote, initialNoteSeq]);

  // Rola suavemente para a última mensagem quando o painel está aberto
  useEffect(() => {
    if (open && turns.length > 0) {
      scrollEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [open, turns.length, loading]);

  async function sendMessage(rawText: string) {
    const msg = rawText.trim();
    if (!msg || loading || disabled) return;

    const historyPayload: CardChatMessage[] = turns
      .slice(-10)
      .map((t) => ({ role: t.role, content: t.content }));

    const userTurn: ChatTurn = {
      id: `u-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      role: "user",
      content: msg,
    };

    setTurns((prev) => [...prev, userTurn]);
    setInput("");
    setError("");
    setOpen(true);
    setLoading(true);

    const ctrl = new AbortController();
    abortRef.current = ctrl;

    try {
      const env = await api.chatCard(
        {
          card_atual: cardAtual,
          card_original: cardOriginal,
          mensagem: msg,
          historico: historyPayload,
          trecho_selecionado: trechoSelecionado.trim(),
          contexto_extra: contextoExtra.trim() || undefined,
          study_mode: studyMode,
        },
        { signal: ctrl.signal }
      );

      const data = env.dados;
      const resposta = (data?.resposta_usuario || "").trim() || "Pronto.";
      const atualizou = Boolean(data?.atualizou_card && data?.card);
      const updatedCard: V4Card | null = atualizou && data?.card
        ? {
            ...data.card,
            card_id: data.card.card_id ?? cardOriginal.card_id,
            note_id: data.card.note_id ?? cardOriginal.note_id,
            deck: data.card.deck || cardOriginal.deck,
            tags: data.card.tags?.length ? data.card.tags : cardAtual.tags || cardOriginal.tags || [],
          }
        : null;

      const aiTurn: ChatTurn = {
        id: `a-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        role: "assistant",
        content: resposta,
        atualizou_card: Boolean(updatedCard),
        resumo_mudanca: updatedCard ? (data?.resumo_mudanca || "Card atualizado").trim() : "",
        card_snapshot: updatedCard,
        telemetry_line: formatTelemetryLine(env),
      };

      setTurns((prev) => [...prev, aiTurn]);
      if (updatedCard) {
        onCardDraft(updatedCard);
      }
    } catch (err) {
      const msgErr = getErrText(err);
      if (msgErr !== "Cancelado.") {
        setError(msgErr);
      } else {
        setError("Solicitação cancelada.");
      }
    } finally {
      if (abortRef.current === ctrl) {
        abortRef.current = null;
      }
      setLoading(false);
    }
  }

  function handleCancel() {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setLoading(false);
  }

  const msgCount = turns.length;

  return (
    <div className="mt-3 rounded-xl border border-slate-200 bg-white dark:border-[#30363D] dark:bg-[#161B22]">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs font-semibold text-slate-700 transition hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-[#0D1117]/60 rounded-xl"
      >
        <span className="flex items-center gap-2 truncate">
          <span>💬 Conversar com a IA sobre este card</span>
          {msgCount > 0 && (
            <span className="rounded-full bg-indigo-100 px-1.5 py-0.5 text-[10px] font-bold text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
              {msgCount}
            </span>
          )}
        </span>
        {open ? (
          <ChevronUp className="h-3.5 w-3.5 shrink-0 text-slate-400" />
        ) : (
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
        )}
      </button>

      {open && (
        <div className="space-y-2.5 border-t border-slate-200 px-3 pb-3 pt-2.5 dark:border-[#30363D]">
          {trechoSelecionado.trim() && (
            <div className="truncate rounded-lg border border-amber-300/70 bg-amber-50 px-2.5 py-1 text-[11px] text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/40 dark:text-amber-200">
              Contexto selecionado: <strong>&ldquo;{trechoSelecionado.trim()}&rdquo;</strong>
            </div>
          )}

          {turns.length > 0 ? (
            <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
              {turns.map((turn) => {
                const isUser = turn.role === "user";
                return (
                  <div
                    key={turn.id}
                    className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
                  >
                    <div
                      className={`max-w-[92%] rounded-xl px-3 py-2 text-xs leading-relaxed whitespace-pre-wrap break-words ${
                        isUser
                          ? "bg-indigo-600 text-white"
                          : "border border-slate-200 bg-slate-50 text-slate-800 dark:border-[#30363D] dark:bg-[#0D1117] dark:text-slate-100"
                      }`}
                    >
                      {turn.is_initial_note && (
                        <div className="mb-1 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-indigo-600 dark:text-indigo-300">
                          <Sparkles className="h-3 w-3" />
                          Nota da melhoria
                        </div>
                      )}
                      <div>{turn.content}</div>

                      {turn.atualizou_card && turn.card_snapshot && (
                        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-300/70 bg-emerald-50 px-2 py-1 text-[11px] text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-950/40 dark:text-emerald-200">
                          <span className="font-medium">
                            ✅ {turn.resumo_mudanca || "Rascunho atualizado"}
                          </span>
                          <button
                            type="button"
                            onClick={() => onCardDraft(turn.card_snapshot!)}
                            className="inline-flex items-center gap-1 rounded-md border border-emerald-400/70 bg-white px-2 py-0.5 text-[10px] font-semibold text-emerald-800 transition hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-[#161B22] dark:text-emerald-200 dark:hover:bg-emerald-900/40"
                          >
                            <RotateCcw className="h-2.5 w-2.5" />
                            Restaurar esta versão
                          </button>
                        </div>
                      )}
                    </div>
                    {turn.telemetry_line && (
                      <span className="mt-0.5 px-1 text-[10px] text-slate-400 dark:text-slate-500">
                        {turn.telemetry_line}
                      </span>
                    )}
                  </div>
                );
              })}
              {loading && (
                <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600 dark:border-[#30363D] dark:bg-[#0D1117] dark:text-slate-300">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-500" />
                  <span>Pensando...</span>
                  <button
                    type="button"
                    onClick={handleCancel}
                    className="ml-auto inline-flex items-center gap-1 rounded-md border border-slate-300 px-2 py-0.5 text-[10px] font-semibold text-slate-600 hover:bg-slate-200/70 dark:border-[#30363D] dark:text-slate-300 dark:hover:bg-[#161B22]"
                  >
                    <X className="h-2.5 w-2.5" />
                    Cancelar
                  </button>
                </div>
              )}
              <div ref={scrollEndRef} />
            </div>
          ) : (
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Tire dúvidas clínicas, valide sua interpretação ou peça ajustes iterativos sem alterar o card até aprovar.
            </p>
          )}

          {error && (
            <div className="rounded-lg border border-rose-300/70 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/40 dark:text-rose-200">
              {error}
            </div>
          )}

          <div className="flex flex-wrap gap-1.5">
            {QUICK_CHIPS.map((chip) => (
              <button
                key={chip}
                type="button"
                disabled={loading || disabled}
                onClick={() => sendMessage(chip)}
                className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-700 transition hover:border-indigo-400 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-50 dark:border-[#30363D] dark:bg-[#0D1117] dark:text-slate-300 dark:hover:border-indigo-500/60 dark:hover:bg-indigo-950/40 dark:hover:text-indigo-200"
              >
                {chip}
              </button>
            ))}
          </div>

          <div className="flex items-end gap-2">
            <textarea
              rows={compact ? 1 : 2}
              value={input}
              disabled={loading || disabled}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  e.stopPropagation();
                  void sendMessage(input);
                }
              }}
              placeholder="Pergunte algo sobre este card ou peça um ajuste... (Enter envia, Shift+Enter quebra linha)"
              className="flex-1 resize-none rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none disabled:opacity-50 dark:border-[#30363D] dark:bg-[#0D1117] dark:text-slate-100 dark:placeholder:text-slate-500"
            />
            <button
              type="button"
              disabled={loading || disabled || !input.trim()}
              onClick={() => void sendMessage(input)}
              className="inline-flex h-9 items-center justify-center gap-1 rounded-lg bg-indigo-600 px-3 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-50"
              aria-label="Enviar mensagem para a IA"
            >
              {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">Enviar</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
