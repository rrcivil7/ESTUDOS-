import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Edit3,
  Layers,
  Loader2,
  PauseCircle,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import {
  api,
  formatAiMeta,
  type AiMeta,
  type SplitApplyResult,
  type SplitGeneratedCard,
  type SplitGenerateError,
  type SplitOriginalAction,
  type SplitPlanFragment,
  type StudyMode,
} from "../lib/api";
import type { AgendaCard, V4Card } from "../lib/types";
import { CardAiChat } from "./CardAiChat";
import { FlashcardV4Preview } from "./FlashcardV4Preview";

interface Props {
  open: boolean;
  card: V4Card | AgendaCard | null;
  originalIndex?: number;
  availableDecks: string[];
  studyMode: StudyMode;
  dark?: boolean;
  onClose: () => void;
  onApplied: (
    res: SplitApplyResult,
    ctx: { acao_original: SplitOriginalAction; firstCard: SplitGeneratedCard | null }
  ) => Promise<void> | void;
}

type ModalStep = "planning" | "plan" | "generating" | "review" | "saving";

interface EditablePlanFrag extends SplitPlanFragment {
  selected: boolean;
}

interface EditableGenCard extends SplitGeneratedCard {
  selected: boolean;
  deck: string;
  tagsText: string;
  editingHtml: boolean;
}

function toV4Card(c: V4Card | AgendaCard): V4Card {
  return { ...c, tags: Array.isArray(c.tags) ? c.tags : [] };
}

function parseTagsCsv(raw: string): string[] {
  return Array.from(
    new Set(
      raw
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean)
    )
  ).slice(0, 8);
}

export function SplitCardModal({
  open,
  card,
  originalIndex,
  availableDecks,
  studyMode,
  dark = false,
  onClose,
  onApplied,
}: Props) {
  const [step, setStep] = useState<ModalStep>("planning");
  const [err, setErr] = useState("");
  const [avisos, setAvisos] = useState<string[]>([]);
  const [motivo, setMotivo] = useState("");
  const [valeFragmentar, setValeFragmentar] = useState(true);
  const [temImagens, setTemImagens] = useState(false);
  const [origemDeck, setOrigemDeck] = useState("");
  const [origemTags, setOrigemTags] = useState<string[]>([]);
  const [planExtra, setPlanExtra] = useState("");
  const [planFrags, setPlanFrags] = useState<EditablePlanFrag[]>([]);
  const [genCards, setGenCards] = useState<EditableGenCard[]>([]);
  const [genErrors, setGenErrors] = useState<SplitGenerateError[]>([]);
  const [lastSubmittedPlan, setLastSubmittedPlan] = useState<SplitPlanFragment[]>([]);
  const [acaoOriginal, setAcaoOriginal] = useState<SplitOriginalAction>("suspend");
  const [meta, setMeta] = useState<AiMeta | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [regenId, setRegenId] = useState<string | null>(null);
  const [regenCountMap, setRegenCountMap] = useState<Record<string, number>>({});
  const [bulkDeck, setBulkDeck] = useState("");

  const abortRef = useRef<AbortController | null>(null);
  const openedKeyRef = useRef<string>("");

  const deckOptions = useMemo(() => {
    const set = new Set<string>();
    const add = (d?: string) => {
      const clean = String(d || "").trim();
      if (clean) set.add(clean);
    };
    add(card?.deck);
    add(origemDeck);
    for (const d of availableDecks) add(d);
    for (const f of planFrags) add(f.deck);
    for (const c of genCards) add(c.deck);
    return Array.from(set).sort((a, b) => a.localeCompare(b, "pt-BR"));
  }, [availableDecks, card?.deck, genCards, origemDeck, planFrags]);

  const stopTimer = step !== "planning" && step !== "generating" && regenId === null;
  useEffect(() => {
    if (!open || stopTimer) return;
    setElapsedSec(0);
    const id = window.setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, [open, stopTimer]);

  const cancelInFlight = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);

  const runPlan = useCallback(
    async (overrideExtra?: string) => {
      if (!card) return;
      cancelInFlight();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setStep("planning");
      setErr("");
      setAvisos([]);
      setMeta(null);
      try {
        const res = await api.splitCardPlan(
          {
            card: toV4Card(card),
            frente: card.frente,
            verso: card.verso,
            deck: card.deck || "",
            tags: card.tags || [],
            instrucao_extra: (overrideExtra ?? planExtra).trim(),
            max_fragmentos: 4,
            study_mode: studyMode,
          },
          { signal: ctrl.signal }
        );
        if (ctrl.signal.aborted) return;
        const d = res.dados;
        const defDeck = d.origem_deck || card.deck || availableDecks[0] || "Residência Médica";
        const defTags = d.origem_tags?.length ? d.origem_tags : card.tags || [];
        setOrigemDeck(defDeck);
        setOrigemTags(defTags);
        setBulkDeck(defDeck);
        setTemImagens(Boolean(d.tem_imagens));
        setMotivo(d.motivo || "");
        setValeFragmentar(Boolean(d.vale_fragmentar));
        setAvisos(res.avisos || []);
        setMeta(
          res.provider && res.model_used
            ? {
                provider: res.provider,
                model_used: res.model_used,
                elapsed_s: res.elapsed_s ?? 0,
                fallback_used: Boolean(res.fallback_used),
                prompt_tokens: res.prompt_tokens,
                completion_tokens: res.completion_tokens,
                cached_tokens: res.cached_tokens,
                cost_usd: res.cost_usd,
              }
            : null
        );
        setPlanFrags(
          (d.fragmentos || []).map((f) => ({
            ...f,
            deck: f.deck || defDeck,
            tags: f.tags?.length ? f.tags : [...defTags],
            selected: true,
          }))
        );
        setStep("plan");
      } catch (e) {
        if ((e as Error)?.name === "AbortError") return;
        setErr((e as Error)?.message || "Falha ao planejar fragmentação.");
        setStep("plan");
      } finally {
        if (abortRef.current === ctrl) abortRef.current = null;
      }
    },
    [availableDecks, cancelInFlight, card, planExtra, studyMode]
  );

  useEffect(() => {
    if (!open) {
      cancelInFlight();
      openedKeyRef.current = "";
      return;
    }
    if (!card) return;
    const key = `${card.card_id ?? ""}|${card.note_id ?? ""}|${originalIndex ?? ""}|${card.frente.slice(0, 60)}`;
    if (openedKeyRef.current === key) return;
    openedKeyRef.current = key;
    setPlanExtra("");
    setGenCards([]);
    setGenErrors([]);
    setLastSubmittedPlan([]);
    setRegenCountMap({});
    setAcaoOriginal("suspend");
    void runPlan("");
  }, [open, card, originalIndex, runPlan, cancelInFlight]);

  useEffect(() => () => cancelInFlight(), [cancelInFlight]);

  function addManualFragment() {
    const nextNum = planFrags.length + 1;
    const defDeck = origemDeck || card?.deck || availableDecks[0] || "Residência Médica";
    setValeFragmentar(true);
    setPlanFrags((prev) => [
      ...prev,
      {
        id: `frag_manual_${Date.now()}_${nextNum}`,
        titulo: `Fragmento ${nextNum}`,
        tipo: "CONDUTA",
        foco: "",
        manter_conteudo: "",
        frente_sugerida: "",
        deck: defDeck,
        tags: [...origemTags],
        incluir_imagens: false,
        selected: true,
      },
    ]);
  }

  function applyBulkDeckToPlan() {
    const target = bulkDeck.trim();
    if (!target) return;
    setPlanFrags((prev) => prev.map((f) => ({ ...f, deck: target })));
  }

  function applyBulkDeckToReview() {
    const target = bulkDeck.trim();
    if (!target) return;
    setGenCards((prev) => prev.map((c) => ({ ...c, deck: target })));
  }

  async function runGenerate(subset?: SplitPlanFragment[], appendMode = false) {
    if (!card) return;
    const chosen = (
      subset ||
      planFrags
        .filter((f) => f.selected)
        .map(({ selected: _sel, ...rest }) => rest)
    ).filter((f) => f.titulo.trim() || f.foco.trim() || f.frente_sugerida.trim());

    if (!chosen.length) {
      setErr("Selecione pelo menos 1 fragmento com título ou foco preenchido.");
      return;
    }

    cancelInFlight();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    if (!appendMode) {
      setStep("generating");
      setLastSubmittedPlan(chosen);
      setGenErrors([]);
    }
    setErr("");
    setAvisos([]);

    try {
      const res = await api.splitCardGenerate(
        {
          card: toV4Card(card),
          frente: card.frente,
          verso: card.verso,
          deck: card.deck || origemDeck,
          tags: card.tags || origemTags,
          fragmentos: chosen,
          study_mode: studyMode,
        },
        { signal: ctrl.signal }
      );
      if (ctrl.signal.aborted) return;
      const d = res.dados;
      const mapped: EditableGenCard[] = (d.cards || []).map((c) => ({
        ...c,
        selected: true,
        deck: c.deck || origemDeck || card.deck || "Residência Médica",
        tagsText: (c.tags?.length ? c.tags : origemTags).join(", "),
        editingHtml: false,
      }));
      if (appendMode) {
        setGenCards((prev) => {
          const replacedIds = new Set(mapped.map((m) => m.fragment_id).filter(Boolean));
          return [...prev.filter((p) => !p.fragment_id || !replacedIds.has(p.fragment_id)), ...mapped];
        });
      } else {
        setGenCards(mapped);
      }
      setGenErrors(d.erros || []);
      setAvisos(res.avisos || []);
      setMeta(
        res.provider && res.model_used
          ? {
              provider: res.provider,
              model_used: res.model_used,
              elapsed_s: res.elapsed_s ?? 0,
              fallback_used: Boolean(res.fallback_used),
              prompt_tokens: res.prompt_tokens,
              completion_tokens: res.completion_tokens,
              cached_tokens: res.cached_tokens,
              cost_usd: res.cost_usd,
            }
          : null
      );
      setStep("review");
    } catch (e) {
      if ((e as Error)?.name === "AbortError") return;
      setErr((e as Error)?.message || "Falha ao gerar fragmentos.");
      setStep(appendMode ? "review" : "plan");
    } finally {
      if (abortRef.current === ctrl) abortRef.current = null;
      setRegenId(null);
    }
  }

  async function retryFailedFragments() {
    if (!genErrors.length) return;
    const failedIds = new Set(genErrors.map((e) => e.id));
    const subset = lastSubmittedPlan.filter((f) => failedIds.has(f.id));
    if (!subset.length) return;
    setRegenId("__retry_failed__");
    await runGenerate(subset, true);
  }

  async function regenerateOne(target: EditableGenCard) {
    const planItem = lastSubmittedPlan.find((f) => f.id === target.fragment_id) || {
      id: target.fragment_id || `frag_regen_${Date.now()}`,
      titulo: target.titulo || "Fragmento",
      tipo: target.tipo || "CONCEITO",
      foco: target.frente,
      manter_conteudo: "",
      frente_sugerida: "",
      deck: target.deck,
      tags: parseTagsCsv(target.tagsText),
      incluir_imagens: Boolean(target.incluir_imagens),
    };
    setRegenId(planItem.id);
    setRegenCountMap((prev) => ({ ...prev, [planItem.id]: (prev[planItem.id] ?? 0) + 1 }));
    await runGenerate([planItem], true);
  }

  async function handleSave() {
    if (!card) return;
    const selected = genCards.filter((c) => c.selected && c.frente.trim() && c.verso.trim());
    if (!selected.length) {
      setErr("Selecione pelo menos 1 card válido (com frente e verso preenchidos) para salvar.");
      return;
    }
    setStep("saving");
    setErr("");
    try {
      const payloadFrags = selected.map((c) => ({
        frente: c.frente,
        verso: c.verso,
        deck: c.deck.trim() || origemDeck || card.deck || "Residência Médica",
        tags: parseTagsCsv(c.tagsText),
        origem: c.origem || "Flashcard V4 Split",
        rodape: c.rodape || "",
      }));
      const res = await api.splitCardApply({
        card: toV4Card(card),
        fragmentos: payloadFrags,
        acao_original: acaoOriginal,
        default_deck: origemDeck || card.deck || "Residência Médica",
        index: originalIndex,
      });
      await onApplied(res, { acao_original: acaoOriginal, firstCard: selected[0] ?? null });
      onClose();
    } catch (e) {
      setErr((e as Error)?.message || "Erro ao salvar fragmentos.");
      setStep("review");
    }
  }

  if (!open || !card) return null;

  const selectedPlanCount = planFrags.filter((f) => f.selected).length;
  const selectedGenCount = genCards.filter((c) => c.selected).length;
  const metaLine = formatAiMeta(meta);
  const costLabel =
    meta?.cost_usd && meta.cost_usd > 0
      ? ` · US$ ${meta.cost_usd.toFixed(4)}`
      : "";

  const surface = dark ? "bg-[#0D1117] text-[#F0F6FC] border-[#30363D]" : "bg-white text-slate-900 border-slate-200";
  const subSurface = dark ? "bg-[#161B22] border-[#30363D]" : "bg-slate-50 border-slate-200";
  const inputCls = dark
    ? "bg-[#0D1117] border-[#30363D] text-[#F0F6FC] placeholder:text-[#6E7681]"
    : "bg-white border-slate-300 text-slate-900 placeholder:text-slate-400";
  const mutedTxt = dark ? "text-[#9BA3B0]" : "text-slate-500";
  const subtleBtnCls = dark
    ? "border-[#30363D] bg-[#161B22] text-[#E6EDF3] hover:bg-[#21262D]"
    : "border-slate-300 bg-white text-slate-700 hover:bg-slate-100";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-2 sm:p-4 backdrop-blur-xs"
      onClick={(e) => {
        if (e.target === e.currentTarget && step !== "saving") {
          cancelInFlight();
          onClose();
        }
      }}
    >
      <div className={`flex max-h-[92vh] w-full max-w-4xl flex-col rounded-2xl border shadow-2xl ${surface}`}>
        {/* Cabeçalho */}
        <div className={`flex items-center justify-between gap-3 border-b px-4 py-3 ${dark ? "border-[#30363D]" : "border-slate-200"}`}>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-violet-500 shrink-0" />
              <h2 className="truncate text-sm sm:text-base font-bold">Fragmentar card em unidades atômicas</h2>
            </div>
            <p className={`mt-0.5 text-[11px] ${mutedTxt}`}>
              {step === "planning" && `1/3 · Analisando o card para sugerir cortes (${elapsedSec}s)...`}
              {step === "plan" && "1/3 · Revise e ajuste os fragmentos antes de gerar"}
              {step === "generating" && `2/3 · Gerando ${selectedPlanCount} card(s) em paralelo (${elapsedSec}s)...`}
              {step === "review" && "3/3 · Revise os cards prontos, escolha os baralhos e salve"}
              {step === "saving" && "Salvando alterações na agenda, acervo e fila do Anki..."}
            </p>
          </div>
          <button
            type="button"
            disabled={step === "saving"}
            onClick={() => {
              cancelInFlight();
              onClose();
            }}
            className={`rounded-lg border p-1.5 transition disabled:opacity-40 ${subtleBtnCls}`}
            aria-label="Fechar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Corpo */}
        <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3">
          {err && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-200">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{err}</span>
            </div>
          )}

          {avisos.length > 0 && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200 space-y-1">
              {avisos.map((a, i) => (
                <div key={i}>{a}</div>
              ))}
            </div>
          )}

          {metaLine && (step === "plan" || step === "review") && (
            <div className={`text-[11px] ${mutedTxt}`}>
              IA: {metaLine}
              {meta?.prompt_tokens || meta?.completion_tokens
                ? ` · ${meta?.prompt_tokens ?? 0}→${meta?.completion_tokens ?? 0} tok`
                : ""}
              {costLabel}
            </div>
          )}

          {/* LOADING: Planning / Generating */}
          {(step === "planning" || step === "generating" || step === "saving") && (
            <div className={`flex flex-col items-center justify-center rounded-2xl border py-12 px-4 text-center ${subSurface}`}>
              <Loader2 className="h-7 w-7 animate-spin text-violet-500 mb-3" />
              <div className="text-sm font-semibold">
                {step === "planning" && "Identificando alvos de memória distintos..."}
                {step === "generating" && `Gerando ${selectedPlanCount} card(s) V4 ao mesmo tempo...`}
                {step === "saving" && "Aplicando alterações..."}
              </div>
              <p className={`mt-1 text-xs max-w-md ${mutedTxt}`}>
                {step === "planning" && `Chamada leve e econômica para propor o corte ideal (${elapsedSec}s).`}
                {step === "generating" &&
                  `Todos os fragmentos rodam em paralelo — geralmente leva entre 10 e 25s (${elapsedSec}s).`}
              </p>
              {step !== "saving" && (
                <button
                  type="button"
                  onClick={() => {
                    cancelInFlight();
                    setStep(step === "generating" ? "plan" : "plan");
                  }}
                  className={`mt-4 rounded-xl border px-3 py-1.5 text-xs font-medium ${subtleBtnCls}`}
                >
                  Cancelar
                </button>
              )}
            </div>
          )}

          {/* ETAPA 1: Plano */}
          {step === "plan" && (
            <>
              {motivo && (
                <div
                  className={`rounded-xl border px-3 py-2.5 text-xs ${
                    valeFragmentar
                      ? "border-violet-500/35 bg-violet-500/10 text-violet-900 dark:text-violet-100"
                      : "border-emerald-500/35 bg-emerald-500/10 text-emerald-900 dark:text-emerald-100"
                  }`}
                >
                  <strong className="mr-1">{valeFragmentar ? "Sugestão da IA:" : "Card já parece atômico:"}</strong>
                  {motivo}
                </div>
              )}

              {/* Replanejar com instrução */}
              <div className={`rounded-xl border p-2.5 space-y-2 ${subSurface}`}>
                <div className="flex flex-col sm:flex-row gap-2">
                  <input
                    className={`flex-1 rounded-lg border px-2.5 py-1.5 text-xs ${inputCls}`}
                    value={planExtra}
                    onChange={(e) => setPlanExtra(e.target.value)}
                    placeholder="Opcional: ex. dividir em 3 cards (drenagem, VATS e tto na gestante)"
                  />
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => void runPlan()}
                      className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold ${subtleBtnCls}`}
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      Reanalisar
                    </button>
                    {!valeFragmentar && (
                      <button
                        type="button"
                        onClick={() =>
                          void runPlan(
                            planExtra.trim() ||
                              "Divida em pelo menos 2 cards atômicos distintos e complementares."
                          )
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-700"
                      >
                        <Sparkles className="h-3.5 w-3.5" />
                        Forçar divisão
                      </button>
                    )}
                  </div>
                </div>

                {planFrags.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <span className={`text-[11px] font-medium ${mutedTxt}`}>Baralho padrão para todos:</span>
                    <input
                      list="split-deck-options"
                      className={`flex-1 min-w-[180px] rounded-lg border px-2.5 py-1 text-xs ${inputCls}`}
                      value={bulkDeck}
                      onChange={(e) => setBulkDeck(e.target.value)}
                      placeholder="Ex.: Cirurgia::Pneumotorax"
                    />
                    <button
                      type="button"
                      onClick={applyBulkDeckToPlan}
                      className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtnCls}`}
                    >
                      Aplicar em todos
                    </button>
                  </div>
                )}
              </div>

              {/* Lista de fragmentos */}
              <div className="space-y-2.5">
                {planFrags.map((frag, idx) => (
                  <div
                    key={frag.id}
                    className={`rounded-xl border p-3 space-y-2 transition ${
                      frag.selected
                        ? dark
                          ? "border-violet-500/50 bg-[#161B22]"
                          : "border-violet-300 bg-violet-50/30"
                        : `${subSurface} opacity-65`
                    }`}
                  >
                    <div className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        className="h-4 w-4 accent-violet-600 shrink-0"
                        checked={frag.selected}
                        onChange={(e) =>
                          setPlanFrags((prev) =>
                            prev.map((p) => (p.id === frag.id ? { ...p, selected: e.target.checked } : p))
                          )
                        }
                      />
                      <span className={`text-[11px] font-bold shrink-0 ${mutedTxt}`}>#{idx + 1}</span>
                      <input
                        className={`flex-1 min-w-0 rounded-lg border px-2 py-1 text-xs font-semibold ${inputCls}`}
                        value={frag.titulo}
                        onChange={(e) =>
                          setPlanFrags((prev) =>
                            prev.map((p) => (p.id === frag.id ? { ...p, titulo: e.target.value } : p))
                          )
                        }
                        placeholder="Título do fragmento"
                      />
                      <span className="hidden sm:inline-block rounded-md bg-violet-500/15 px-2 py-0.5 text-[10px] font-bold text-violet-600 dark:text-violet-300">
                        {frag.tipo}
                      </span>
                      <button
                        type="button"
                        onClick={() => setPlanFrags((prev) => prev.filter((p) => p.id !== frag.id))}
                        className="rounded-lg p-1 text-rose-500 hover:bg-rose-500/10"
                        aria-label="Remover fragmento"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <label className="space-y-0.5">
                        <span className={`text-[10px] font-semibold uppercase ${mutedTxt}`}>Foco (alvo único)</span>
                        <input
                          className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${inputCls}`}
                          value={frag.foco}
                          onChange={(e) =>
                            setPlanFrags((prev) =>
                              prev.map((p) => (p.id === frag.id ? { ...p, foco: e.target.value } : p))
                            )
                          }
                          placeholder="O que este card deve testar?"
                        />
                      </label>
                      <label className="space-y-0.5">
                        <span className={`text-[10px] font-semibold uppercase ${mutedTxt}`}>Baralho destino</span>
                        <input
                          list="split-deck-options"
                          className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${inputCls}`}
                          value={frag.deck}
                          onChange={(e) =>
                            setPlanFrags((prev) =>
                              prev.map((p) => (p.id === frag.id ? { ...p, deck: e.target.value } : p))
                            )
                          }
                          placeholder="Ex.: Cirurgia::Pneumotorax"
                        />
                      </label>
                    </div>

                    <label className="block space-y-0.5">
                      <span className={`text-[10px] font-semibold uppercase ${mutedTxt}`}>Pergunta sugerida</span>
                      <input
                        className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${inputCls}`}
                        value={frag.frente_sugerida}
                        onChange={(e) =>
                          setPlanFrags((prev) =>
                            prev.map((p) => (p.id === frag.id ? { ...p, frente_sugerida: e.target.value } : p))
                          )
                        }
                        placeholder="Frente direta do card"
                      />
                    </label>

                    <details className="text-xs">
                      <summary className={`cursor-pointer select-none font-medium ${mutedTxt}`}>
                        Conteúdo obrigatório a preservar &amp; opções
                      </summary>
                      <div className="mt-2 space-y-2">
                        <textarea
                          rows={2}
                          className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${inputCls}`}
                          value={frag.manter_conteudo}
                          onChange={(e) =>
                            setPlanFrags((prev) =>
                              prev.map((p) => (p.id === frag.id ? { ...p, manter_conteudo: e.target.value } : p))
                            )
                          }
                          placeholder="Números, cortes, prazos e exceções que não podem sumir"
                        />
                        {temImagens && (
                          <label className="inline-flex items-center gap-2 text-xs cursor-pointer">
                            <input
                              type="checkbox"
                              className="accent-violet-600"
                              checked={frag.incluir_imagens}
                              onChange={(e) =>
                                setPlanFrags((prev) =>
                                  prev.map((p) =>
                                    p.id === frag.id ? { ...p, incluir_imagens: e.target.checked } : p
                                  )
                                )
                              }
                            />
                            <span>Incluir imagens do card original neste fragmento</span>
                          </label>
                        )}
                      </div>
                    </details>
                  </div>
                ))}

                <button
                  type="button"
                  onClick={addManualFragment}
                  className={`inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-dashed px-3 py-2 text-xs font-semibold transition ${subtleBtnCls}`}
                >
                  <Plus className="h-3.5 w-3.5" />
                  Adicionar fragmento manual
                </button>
              </div>
            </>
          )}

          {/* ETAPA 3: Revisão dos cards gerados */}
          {step === "review" && (
            <>
              {genErrors.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200">
                  <div>
                    <strong>{genErrors.length} fragmento(s) falharam:</strong>{" "}
                    {genErrors.map((e) => e.titulo).join(", ")}
                  </div>
                  <button
                    type="button"
                    disabled={regenId !== null}
                    onClick={() => void retryFailedFragments()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                  >
                    {regenId === "__retry_failed__" ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <RefreshCw className="h-3 w-3" />
                    )}
                    Tentar novamente
                  </button>
                </div>
              )}

              {/* Ação no card original */}
              <div className={`rounded-xl border p-3 space-y-2 ${subSurface}`}>
                <div className="text-[11px] font-bold uppercase tracking-wide">O que fazer com o card original?</div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <button
                    type="button"
                    onClick={() => setAcaoOriginal("suspend")}
                    className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
                      acaoOriginal === "suspend"
                        ? "border-violet-500 bg-violet-500/15"
                        : subtleBtnCls
                    }`}
                  >
                    <div className="flex items-center gap-1.5 font-bold">
                      <PauseCircle className="h-3.5 w-3.5 text-violet-500" />
                      Suspender original
                    </div>
                    <div className={`mt-0.5 text-[10px] ${mutedTxt}`}>
                      Padrão seguro: tira da fila e cria todos como novos.
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setAcaoOriginal("replace")}
                    className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
                      acaoOriginal === "replace"
                        ? "border-sky-500 bg-sky-500/15"
                        : subtleBtnCls
                    }`}
                  >
                    <div className="flex items-center gap-1.5 font-bold">
                      <RefreshCw className="h-3.5 w-3.5 text-sky-500" />
                      Substituir pelo 1º
                    </div>
                    <div className={`mt-0.5 text-[10px] ${mutedTxt}`}>
                      Mantém o histórico SRS do original no 1º fragmento.
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setAcaoOriginal("keep")}
                    className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
                      acaoOriginal === "keep"
                        ? "border-emerald-500 bg-emerald-500/15"
                        : subtleBtnCls
                    }`}
                  >
                    <div className="flex items-center gap-1.5 font-bold">
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                      Manter original
                    </div>
                    <div className={`mt-0.5 text-[10px] ${mutedTxt}`}>
                      Não altera o original; só adiciona os fragmentos.
                    </div>
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <span className={`text-[11px] font-medium ${mutedTxt}`}>Aplicar baralho a todos:</span>
                  <input
                    list="split-deck-options"
                    className={`flex-1 min-w-[180px] rounded-lg border px-2.5 py-1 text-xs ${inputCls}`}
                    value={bulkDeck}
                    onChange={(e) => setBulkDeck(e.target.value)}
                    placeholder="Ex.: Cirurgia::Pneumotorax"
                  />
                  <button
                    type="button"
                    onClick={applyBulkDeckToReview}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtnCls}`}
                  >
                    Aplicar
                  </button>
                </div>
              </div>

              {/* Cards gerados */}
              <div className="space-y-3">
                {genCards.map((gc, idx) => {
                  const key = gc.fragment_id || `gen_${idx}`;
                  const isFirstReplace = acaoOriginal === "replace" && idx === 0 && gc.selected;
                  return (
                    <div
                      key={key}
                      className={`rounded-2xl border p-3 space-y-2.5 transition ${
                        gc.selected
                          ? dark
                            ? "border-violet-500/45 bg-[#161B22]"
                            : "border-violet-300 bg-white"
                          : `${subSurface} opacity-60`
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <label className="inline-flex items-center gap-2 text-xs font-bold cursor-pointer">
                          <input
                            type="checkbox"
                            className="h-4 w-4 accent-violet-600"
                            checked={gc.selected}
                            onChange={(e) =>
                              setGenCards((prev) =>
                                prev.map((c, i) => (i === idx ? { ...c, selected: e.target.checked } : c))
                              )
                            }
                          />
                          <span>
                            #{idx + 1} · {gc.titulo || "Fragmento"}
                          </span>
                          {isFirstReplace && (
                            <span className="rounded-md bg-sky-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-sky-600 dark:text-sky-300">
                              Substitui original
                            </span>
                          )}
                        </label>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() =>
                              setGenCards((prev) =>
                                prev.map((c, i) => (i === idx ? { ...c, editingHtml: !c.editingHtml } : c))
                              )
                            }
                            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium ${subtleBtnCls}`}
                          >
                            <Edit3 className="h-3 w-3" />
                            {gc.editingHtml ? "Ver preview" : "Editar HTML"}
                          </button>
                          <button
                            type="button"
                            disabled={regenId !== null}
                            onClick={() => void regenerateOne(gc)}
                            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium disabled:opacity-50 ${subtleBtnCls}`}
                          >
                            {regenId === gc.fragment_id ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <RefreshCw className="h-3 w-3" />
                            )}
                            Regerar
                          </button>
                        </div>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        <label className="space-y-0.5">
                          <span className={`text-[10px] font-semibold uppercase ${mutedTxt}`}>Baralho</span>
                          <input
                            list="split-deck-options"
                            className={`w-full rounded-lg border px-2.5 py-1 text-xs ${inputCls}`}
                            value={gc.deck}
                            onChange={(e) =>
                              setGenCards((prev) =>
                                prev.map((c, i) => (i === idx ? { ...c, deck: e.target.value } : c))
                              )
                            }
                          />
                        </label>
                        <label className="space-y-0.5">
                          <span className={`text-[10px] font-semibold uppercase ${mutedTxt}`}>
                            Tags (separadas por vírgula)
                          </span>
                          <input
                            className={`w-full rounded-lg border px-2.5 py-1 text-xs ${inputCls}`}
                            value={gc.tagsText}
                            onChange={(e) =>
                              setGenCards((prev) =>
                                prev.map((c, i) => (i === idx ? { ...c, tagsText: e.target.value } : c))
                              )
                            }
                          />
                        </label>
                      </div>

                      {gc.editingHtml ? (
                        <div className="space-y-2">
                          <textarea
                            rows={3}
                            className={`w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px] ${inputCls}`}
                            value={gc.frente}
                            onChange={(e) =>
                              setGenCards((prev) =>
                                prev.map((c, i) => (i === idx ? { ...c, frente: e.target.value } : c))
                              )
                            }
                          />
                          <textarea
                            rows={6}
                            className={`w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px] ${inputCls}`}
                            value={gc.verso}
                            onChange={(e) =>
                              setGenCards((prev) =>
                                prev.map((c, i) => (i === idx ? { ...c, verso: e.target.value } : c))
                              )
                            }
                          />
                        </div>
                      ) : (
                        <FlashcardV4Preview
                          card={{ ...gc, tags: parseTagsCsv(gc.tagsText) }}
                          dark={dark}
                          showBack={true}
                        />
                      )}

                      <CardAiChat
                        cardKey={`${openedKeyRef.current}::${gc.fragment_id || idx}::r${regenCountMap[gc.fragment_id || ""] ?? 0}`}
                        cardOriginal={toV4Card(card)}
                        cardAtual={{
                          frente: gc.frente,
                          verso: gc.verso,
                          tags: parseTagsCsv(gc.tagsText),
                          deck: gc.deck,
                          origem: gc.origem || "Flashcard V4 Split",
                          rodape: gc.rodape || "",
                        }}
                        contextoExtra={(() => {
                          const planItem = lastSubmittedPlan.find((f) => f.id === gc.fragment_id);
                          const titulo = planItem?.titulo || gc.titulo || `Fragmento ${idx + 1}`;
                          const foco = planItem?.foco ? ` — foco: ${planItem.foco}` : "";
                          return `Este card é o fragmento #${idx + 1} (${titulo}${foco}) extraído do card original; mantenha-o atômico e só traga conteúdo do original se o aluno pedir.`;
                        })()}
                        studyMode={studyMode}
                        defaultOpen={false}
                        dark={dark}
                        disabled={regenId === gc.fragment_id}
                        compact
                        onCardDraft={(newCard) => {
                          setGenCards((prev) =>
                            prev.map((c, i) => {
                              if (i !== idx) return c;
                              const nextTags = newCard.tags?.length ? newCard.tags : undefined;
                              return {
                                ...c,
                                frente: newCard.frente,
                                verso: newCard.verso,
                                rodape: newCard.rodape !== undefined ? newCard.rodape : c.rodape,
                                ...(nextTags
                                  ? { tags: nextTags, tagsText: nextTags.join(", ") }
                                  : {}),
                                deck: c.deck,
                                selected: c.selected,
                                fragment_id: c.fragment_id,
                                titulo: c.titulo,
                                tipo: c.tipo,
                                incluir_imagens: c.incluir_imagens,
                                editingHtml: c.editingHtml,
                              };
                            })
                          );
                        }}
                      />
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>

        {/* Rodapé de ações */}
        <div
          className={`flex flex-wrap items-center justify-between gap-2 border-t px-4 py-3 ${
            dark ? "border-[#30363D]" : "border-slate-200"
          }`}
        >
          <div className="flex gap-2">
            {step === "review" && (
              <button
                type="button"
                disabled={regenId !== null}
                onClick={() => setStep("plan")}
                className={`rounded-xl border px-3 py-2 text-xs font-semibold disabled:opacity-50 ${subtleBtnCls}`}
              >
                ← Voltar ao plano
              </button>
            )}
            <button
              type="button"
              disabled={step === "saving"}
              onClick={() => {
                cancelInFlight();
                onClose();
              }}
              className={`rounded-xl border px-3 py-2 text-xs font-semibold disabled:opacity-50 ${subtleBtnCls}`}
            >
              Fechar
            </button>
          </div>

          {step === "plan" && (
            <button
              type="button"
              disabled={selectedPlanCount === 0}
              onClick={() => void runGenerate()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:from-violet-700 hover:to-indigo-700 disabled:opacity-45"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Gerar {selectedPlanCount} card(s) em paralelo
            </button>
          )}

          {step === "review" && (
            <button
              type="button"
              disabled={selectedGenCount === 0 || regenId !== null}
              onClick={() => void handleSave()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 px-4 py-2 text-xs font-semibold text-white hover:from-emerald-700 hover:to-teal-700 disabled:opacity-45"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              Salvar {selectedGenCount} fragmento(s)
            </button>
          )}
        </div>

        <datalist id="split-deck-options">
          {deckOptions.map((d) => (
            <option key={d} value={d} />
          ))}
        </datalist>
      </div>
    </div>
  );
}
