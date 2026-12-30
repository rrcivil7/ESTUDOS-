import { useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ClipboardPaste,
  Image as ImageIcon,
  ImageOff,
  Loader2,
  Maximize2,
  Search,
  ShieldCheck,
  SkipForward,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import { api, type MedicalImageBatchTriageItem, type MedicalImageItem } from "../lib/api";
import { stripCardHtml } from "../lib/ankiReview";
import {
  PLACEMENT_OPTIONS,
  buildCleanCaption,
  formatCleanSource,
  loadMedicalImagePrefs,
  saveMedicalImagePrefs,
} from "../lib/medicalImageSearch";

export interface BatchCardInput {
  id: string;
  frente: string;
  verso: string;
  tags?: string[];
}

interface Props {
  open: boolean;
  cards: BatchCardInput[];
  onClose: () => void;
  onApplyCardImage: (
    cardId: string,
    next: { frente: string; verso: string; image_url: string; placed_by: string }
  ) => void;
  onOpenFullModalForCard?: (cardId: string) => void;
}

interface CardSearchCacheEntry {
  status: "loading" | "done" | "error";
  queryUsed: string;
  results: MedicalImageItem[];
  rejectedCount: number;
  aiVerified: boolean;
  error?: string;
}

export function BatchMedicalImageModal({
  open,
  cards,
  onClose,
  onApplyCardImage,
  onOpenFullModalForCard,
}: Props) {
  const [triaging, setTriaging] = useState(false);
  const [triageItems, setTriageItems] = useState<MedicalImageBatchTriageItem[]>([]);
  const [onlyRecommended, setOnlyRecommended] = useState(true);
  const [curIndex, setCurIndex] = useState(0);
  const [placement, setPlacement] = useState<string>(() => loadMedicalImagePrefs().placement);
  const [customQuery, setCustomQuery] = useState("");
  const [applyingUrl, setApplyingUrl] = useState("");
  const [appliedIds, setAppliedIds] = useState<Record<string, boolean>>({});
  const [skippedIds, setSkippedIds] = useState<Record<string, boolean>>({});
  const [err, setErr] = useState("");
  const [previewItem, setPreviewItem] = useState<MedicalImageItem | null>(null);
  const [cacheTick, setCacheTick] = useState(0);

  const cacheRef = useRef<Record<string, CardSearchCacheEntry>>({});
  const cardsById = useMemo(() => {
    const map: Record<string, BatchCardInput> = {};
    for (const c of cards) map[c.id] = c;
    return map;
  }, [cards]);

  const queue = useMemo(() => {
    const list = triageItems.filter((t) => !t.has_image && Boolean(cardsById[t.id]));
    if (!onlyRecommended) return list;
    const rec = list.filter((t) => t.needs_image !== "low");
    return rec.length > 0 ? rec : list;
  }, [triageItems, onlyRecommended, cardsById]);

  const currentTriage = queue[curIndex] || null;
  const currentCard = currentTriage ? cardsById[currentTriage.id] : null;

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const currentCache = useMemo(
    () => (currentTriage ? cacheRef.current[currentTriage.id] : undefined),
    [currentTriage, cacheTick]
  );

  async function fetchCandidatesFor(triage: MedicalImageBatchTriageItem, overrideQuery?: string) {
    const card = cardsById[triage.id];
    if (!card) return;
    const q = (overrideQuery !== undefined ? overrideQuery : triage.query_en || triage.query_pt || "").trim();
    cacheRef.current[triage.id] = {
      status: "loading",
      queryUsed: q,
      results: [],
      rejectedCount: 0,
      aiVerified: false,
    };
    setCacheTick((t) => t + 1);
    try {
      const res = await api.searchMedicalImages({
        frente: card.frente,
        verso: card.verso,
        query: q,
        limit: 12,
        lang: "auto",
        source: "auto",
        verify: true,
        exclude_terms: triage.exclude_terms,
      });
      cacheRef.current[triage.id] = {
        status: "done",
        queryUsed: res.query_used || q,
        results: res.results || [],
        rejectedCount: (res.rejected_results || []).length,
        aiVerified: Boolean(res.ai_verified),
      };
    } catch (e) {
      cacheRef.current[triage.id] = {
        status: "error",
        queryUsed: q,
        results: [],
        rejectedCount: 0,
        aiVerified: false,
        error: (e as Error).message || "Falha ao buscar imagens.",
      };
    } finally {
      setCacheTick((t) => t + 1);
    }
  }

  // Inicia triagem quando o modal abre
  useEffect(() => {
    if (!open) return;
    const prefs = loadMedicalImagePrefs();
    setPlacement(prefs.placement);
    setOnlyRecommended(true);
    setCurIndex(0);
    setAppliedIds({});
    setSkippedIds({});
    setErr("");
    setPreviewItem(null);
    cacheRef.current = {};
    setCacheTick(0);

    const eligible = cards.filter((c) => !/<img\b/i.test(`${c.frente} ${c.verso}`)).slice(0, 25);
    if (eligible.length === 0) {
      setTriageItems([]);
      setTriaging(false);
      return;
    }

    let cancelled = false;
    setTriaging(true);
    void api
      .triageBatchMedicalImages(eligible.map((c) => ({ id: c.id, frente: c.frente, verso: c.verso })))
      .then((res) => {
        if (cancelled) return;
        setTriageItems(res.items || []);
      })
      .catch((e) => {
        if (cancelled) return;
        setErr((e as Error).message || "Erro na triagem em lote.");
        setTriageItems(
          eligible.map((c) => ({
            id: c.id,
            has_image: false,
            needs_image: "medium",
            reason: "Triagem automática indisponível",
            label: stripCardHtml(c.frente).slice(0, 36),
            query_en: "",
            query_pt: "",
            exclude_terms: [],
            modality: "anatomy",
          }))
        );
      })
      .finally(() => {
        if (!cancelled) setTriaging(false);
      });

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Sincroniza query no input ao mudar de card + pré-busca atual e próximos 2 em background!
  useEffect(() => {
    if (!open || triaging || queue.length === 0) return;
    if (curIndex >= queue.length) {
      setCurIndex(Math.max(0, queue.length - 1));
      return;
    }
    const cur = queue[curIndex];
    if (cur) {
      const existing = cacheRef.current[cur.id];
      setCustomQuery(existing?.queryUsed || cur.query_en || cur.query_pt || "");
    }

    // Prefetch janela: atual + próximos 2 cards
    const windowItems = queue.slice(curIndex, curIndex + 3);
    for (const item of windowItems) {
      if (!cacheRef.current[item.id]) {
        void fetchCandidatesFor(item);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, triaging, curIndex, queue.length, onlyRecommended]);

  // Permite Ctrl+V direto na fila de lote (cola print -> sobe -> aplica -> avança!)
  useEffect(() => {
    if (!open || !currentCard || !currentTriage) return;
    const onPaste = async (e: ClipboardEvent) => {
      const items = Array.from(e.clipboardData?.items || []);
      const imgItem = items.find((it) => it.type.startsWith("image/"));
      const file = imgItem?.getAsFile();
      if (!file) return;
      e.preventDefault();
      setApplyingUrl("__paste__");
      setErr("");
      try {
        const up = await api.uploadMedicalImage(file);
        const applied = await api.applyMedicalImage({
          frente: currentCard.frente,
          verso: currentCard.verso,
          image_url: up.image_url,
          thumb_url: up.image_url,
          title: currentTriage.label || "Print colado",
          source: "Print / Upload",
          caption: currentTriage.label || "",
          placement,
          tags: currentCard.tags || [],
          save_to_library: true,
        });
        onApplyCardImage(currentCard.id, applied);
        setAppliedIds((prev) => ({ ...prev, [currentCard.id]: true }));
        advanceToNext(currentCard.id);
      } catch (pasteErr) {
        setErr((pasteErr as Error).message || "Falha ao colar imagem.");
      } finally {
        setApplyingUrl("");
      }
    };
    const handler = (ev: ClipboardEvent) => {
      void onPaste(ev);
    };
    window.addEventListener("paste", handler);
    return () => window.removeEventListener("paste", handler);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, currentCard, currentTriage, placement, curIndex, queue]);

  if (!open) return null;

  const illustratedCount = Object.keys(appliedIds).length;
  const recommendedCount = triageItems.filter((t) => !t.has_image && t.needs_image !== "low").length;
  const allEligibleCount = triageItems.filter((t) => !t.has_image).length;

  function advanceToNext(justHandledId?: string) {
    const nextIdx = queue.findIndex(
      (q, i) => i > curIndex && q.id !== justHandledId && !appliedIds[q.id] && !skippedIds[q.id]
    );
    if (nextIdx !== -1) {
      setCurIndex(nextIdx);
      return;
    }
    if (curIndex + 1 < queue.length) {
      setCurIndex(curIndex + 1);
    }
  }

  async function handleQuickApprove(item: MedicalImageItem) {
    if (!currentCard || !currentTriage || applyingUrl) return;
    setApplyingUrl(item.image_url);
    setErr("");
    try {
      const applied = await api.applyMedicalImage({
        frente: currentCard.frente,
        verso: currentCard.verso,
        image_url: item.image_url,
        thumb_url: item.thumb_url,
        page_url: item.page_url,
        title: item.title,
        source: item.source,
        caption: buildCleanCaption(currentTriage.label, item.title),
        placement,
        tags: currentCard.tags || [],
        save_to_library: true,
      });
      onApplyCardImage(currentCard.id, applied);
      setAppliedIds((prev) => ({ ...prev, [currentCard.id]: true }));
      advanceToNext(currentCard.id);
    } catch (e) {
      setErr((e as Error).message || "Erro ao aplicar imagem neste card.");
    } finally {
      setApplyingUrl("");
    }
  }

  function handleSkip() {
    if (!currentCard) return;
    setSkippedIds((prev) => ({ ...prev, [currentCard.id]: true }));
    advanceToNext(currentCard.id);
  }

  const allDone =
    !triaging &&
    queue.length > 0 &&
    queue.every((q) => appliedIds[q.id] || skippedIds[q.id]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Ilustrar lote de cards"
      className="fixed inset-0 z-[92] flex items-end justify-center bg-black/60 backdrop-blur-[2px] sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        className="flex h-[94dvh] w-full max-w-4xl flex-col overflow-hidden rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:h-[88dvh] sm:rounded-2xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-200 px-3.5 py-2.5 sm:px-4 dark:border-white/10">
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-600 dark:bg-emerald-500/20 dark:text-emerald-300">
              <Sparkles className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <h3 className="truncate text-sm font-bold leading-tight">Ilustrar Lote em Escala</h3>
              {!triaging && queue.length > 0 && (
                <p className="truncate text-[10.5px] text-slate-500 dark:text-[#9BA3B0]">
                  Card {curIndex + 1} de {queue.length} ·{" "}
                  <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                    {illustratedCount} ilustrado(s)
                  </span>
                </p>
              )}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {!triaging && allEligibleCount > recommendedCount && recommendedCount > 0 && (
              <div className="hidden rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-[10.5px] sm:inline-flex dark:border-white/12 dark:bg-[#0D1117]">
                <button
                  type="button"
                  onClick={() => {
                    setOnlyRecommended(true);
                    setCurIndex(0);
                  }}
                  className={`rounded-md px-2 py-0.5 font-semibold ${
                    onlyRecommended
                      ? "bg-white text-sky-700 shadow-xs dark:bg-[#1F2630] dark:text-sky-300"
                      : "text-slate-500 dark:text-[#9BA3B0]"
                  }`}
                >
                  Recomendados ({recommendedCount})
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setOnlyRecommended(false);
                    setCurIndex(0);
                  }}
                  className={`rounded-md px-2 py-0.5 font-semibold ${
                    !onlyRecommended
                      ? "bg-white text-sky-700 shadow-xs dark:bg-[#1F2630] dark:text-sky-300"
                      : "text-slate-500 dark:text-[#9BA3B0]"
                  }`}
                >
                  Todos ({allEligibleCount})
                </button>
              </div>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Fechar"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Conteúdo */}
        <div className="flex-1 overflow-y-auto px-3.5 py-3 sm:px-5">
          {triaging ? (
            <div className="flex h-full min-h-[260px] flex-col items-center justify-center gap-3 text-center">
              <Loader2 className="h-7 w-7 animate-spin text-sky-600" />
              <div className="space-y-1">
                <p className="text-sm font-bold">Analisando os cards da bancada...</p>
                <p className="max-w-sm text-xs text-slate-500 dark:text-[#9BA3B0]">
                  A IA está identificando quais cards ganham com imagem e preparando buscas médicas desambiguadas.
                </p>
              </div>
            </div>
          ) : queue.length === 0 ? (
            <div className="flex h-full min-h-[260px] flex-col items-center justify-center gap-3 text-center">
              <CheckCircle2 className="h-10 w-10 text-emerald-500" />
              <p className="text-sm font-bold">Todos os cards pendentes já possuem imagem!</p>
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700"
              >
                Voltar à bancada
              </button>
            </div>
          ) : allDone ? (
            <div className="flex h-full min-h-[260px] flex-col items-center justify-center gap-3 text-center">
              <CheckCircle2 className="h-11 w-11 text-emerald-500" />
              <div className="space-y-1">
                <p className="text-base font-extrabold">Lote concluído!</p>
                <p className="text-xs text-slate-500 dark:text-[#9BA3B0]">
                  <strong>{illustratedCount}</strong> card(s) ilustrado(s) de {queue.length} na fila.
                </p>
              </div>
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl bg-emerald-600 px-5 py-2.5 text-xs font-bold text-white hover:bg-emerald-700"
              >
                Voltar para a bancada
              </button>
            </div>
          ) : (
            currentCard &&
            currentTriage && (
              <div className="space-y-3">
                {/* Resumo do Card Atual */}
                <div className="rounded-2xl border border-slate-200 bg-slate-50/80 p-3 dark:border-white/12 dark:bg-[#0D1117]/75">
                  <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          currentTriage.needs_image === "high"
                            ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                            : currentTriage.needs_image === "medium"
                            ? "bg-sky-500/15 text-sky-700 dark:text-sky-300"
                            : "bg-slate-200 text-slate-600 dark:bg-white/10 dark:text-[#9BA3B0]"
                        }`}
                      >
                        {currentTriage.needs_image === "high"
                          ? "Alto ganho visual"
                          : currentTriage.needs_image === "medium"
                          ? "Ganho visual médio"
                          : "Opcional"}
                      </span>
                      {appliedIds[currentCard.id] && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-2 py-0.5 text-[10px] font-bold text-white">
                          <CheckCircle2 className="h-3 w-3" />
                          Já ilustrado
                        </span>
                      )}
                      {currentTriage.label && (
                        <span className="text-[11px] font-semibold text-sky-700 dark:text-sky-300">
                          {currentTriage.label}
                        </span>
                      )}
                    </div>
                    {onOpenFullModalForCard && (
                      <button
                        type="button"
                        onClick={() => {
                          const cid = currentCard.id;
                          onClose();
                          onOpenFullModalForCard(cid);
                        }}
                        className="text-[11px] font-semibold text-sky-600 hover:underline dark:text-sky-400"
                      >
                        Abrir busca completa / recorte
                      </button>
                    )}
                  </div>
                  <p className="line-clamp-2 text-xs font-bold text-slate-900 dark:text-[#F0F6FC]">
                    {stripCardHtml(currentCard.frente)}
                  </p>
                  <p className="mt-1 line-clamp-2 text-[11.5px] text-slate-600 dark:text-[#9BA3B0]">
                    {stripCardHtml(currentCard.verso)}
                  </p>
                  {currentTriage.reason && (
                    <p className="mt-1.5 text-[10.5px] text-slate-500 dark:text-[#7D8590]">
                      💡 {currentTriage.reason}
                    </p>
                  )}
                </div>

                {/* Refinar busca do card atual */}
                <div className="flex items-center gap-1.5">
                  <div className="relative flex min-w-0 flex-1 items-center">
                    <Search className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-slate-400" />
                    <input
                      type="text"
                      value={customQuery}
                      onChange={(e) => setCustomQuery(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && currentTriage) {
                          void fetchCandidatesFor(currentTriage, customQuery);
                        }
                      }}
                      placeholder="Ajustar busca para este card..."
                      className="h-9 w-full rounded-xl border border-slate-200 bg-white pl-8.5 pr-3 text-xs text-slate-900 focus:border-sky-500 focus:outline-none dark:border-white/14 dark:bg-[#0D1117] dark:text-[#F0F6FC]"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={currentCache?.status === "loading"}
                    onClick={() => void fetchCandidatesFor(currentTriage, customQuery)}
                    className="inline-flex h-9 shrink-0 items-center rounded-xl bg-sky-600 px-3 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-60"
                  >
                    Refinar
                  </button>
                </div>

                {err && (
                  <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-500/35 dark:bg-rose-950/35 dark:text-rose-200">
                    {err}
                  </div>
                )}

                {/* Grade de candidatos pré-carregados */}
                {!currentCache || currentCache.status === "loading" ? (
                  <div className="space-y-2">
                    <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-[#9BA3B0]">
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-600" />
                      <span>Buscando e validando candidatos com IA (próximos cards já em pré-carga)...</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4">
                      {Array.from({ length: 4 }).map((_, i) => (
                        <div
                          key={i}
                          className="h-40 animate-pulse rounded-xl border border-slate-200 bg-slate-100 dark:border-white/10 dark:bg-[#0D1117]"
                        />
                      ))}
                    </div>
                  </div>
                ) : currentCache.results.length === 0 ? (
                  <div className="flex min-h-[160px] flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-slate-200 p-4 text-center dark:border-white/12">
                    <ImageOff className="h-6 w-6 text-slate-400" />
                    <p className="text-xs font-semibold">
                      Nenhum candidato passou no filtro clínico
                      {currentCache.rejectedCount > 0 ? ` (${currentCache.rejectedCount} descartados)` : ""}.
                    </p>
                    <p className="text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                      Refina o termo acima, cole um print com Ctrl+V ou pule este card.
                    </p>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                      <span className="inline-flex items-center gap-1">
                        {currentCache.aiVerified ? (
                          <>
                            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                            <span>Verificadas pela IA · toque em qualquer imagem para inserir e avançar</span>
                          </>
                        ) : (
                          <>
                            <ImageIcon className="h-3.5 w-3.5 text-sky-600" />
                            <span>Toque em qualquer imagem para inserir e avançar</span>
                          </>
                        )}
                      </span>
                      <span className="hidden items-center gap-1 sm:inline-flex">
                        <ClipboardPaste className="h-3 w-3" />
                        Ctrl+V cola print direto
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4">
                      {currentCache.results.slice(0, 8).map((item) => {
                        const isBusy = applyingUrl === item.image_url;
                        const isExact = item.ai_verdict === "exact";
                        return (
                          <div
                            key={item.id}
                            className={`group relative flex flex-col overflow-hidden rounded-xl border transition ${
                              isExact
                                ? "border-emerald-400/75 bg-white hover:border-emerald-500 dark:border-emerald-500/45 dark:bg-[#0D1117]"
                                : "border-slate-200 bg-white hover:border-sky-400 dark:border-white/10 dark:bg-[#0D1117]"
                            }`}
                          >
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setPreviewItem(item);
                              }}
                              aria-label="Ampliar"
                              className="absolute left-1.5 top-1.5 z-10 flex h-7 w-7 items-center justify-center rounded-lg bg-slate-900/65 text-white opacity-80 hover:bg-slate-900 sm:opacity-0 sm:group-hover:opacity-100"
                            >
                              <Maximize2 className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              disabled={Boolean(applyingUrl)}
                              onClick={() => void handleQuickApprove(item)}
                              className="flex min-w-0 flex-1 flex-col text-left disabled:opacity-60"
                            >
                              <div className="relative h-32 w-full shrink-0 overflow-hidden border-b border-slate-100 bg-white sm:h-36 dark:border-slate-200/20 dark:bg-slate-100">
                                <img
                                  src={item.thumb_url || item.image_url}
                                  alt={item.title}
                                  loading="lazy"
                                  className="absolute inset-0 m-auto max-h-[calc(100%-10px)] max-w-[calc(100%-10px)] rounded object-contain"
                                />
                                {isExact && (
                                  <span className="absolute bottom-1 left-1 inline-flex items-center gap-0.5 rounded-md bg-emerald-600/92 px-1.5 py-0.5 text-[9.5px] font-bold text-white">
                                    <ShieldCheck className="h-2.5 w-2.5" />
                                    Verificada
                                  </span>
                                )}
                                <span className="absolute right-1.5 top-1.5 inline-flex items-center gap-0.5 rounded-lg bg-emerald-600/90 px-2 py-1 text-[10px] font-bold text-white shadow-sm">
                                  {isBusy ? (
                                    <Loader2 className="h-3 w-3 animate-spin" />
                                  ) : (
                                    <>
                                      <Zap className="h-3 w-3" />
                                      Usar
                                    </>
                                  )}
                                </span>
                              </div>
                              <div className="w-full space-y-0.5 px-2 py-1.5">
                                <div className="truncate text-[11px] font-semibold text-slate-800 dark:text-[#F0F6FC]">
                                  {item.title}
                                </div>
                                <div className="truncate text-[10px] text-slate-500 dark:text-[#9BA3B0]">
                                  {item.ai_reason || formatCleanSource(item.source, item.page_url)}
                                </div>
                              </div>
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            )
          )}
        </div>

        {/* Rodapé de navegação + posição */}
        {!triaging && queue.length > 0 && !allDone && (
          <div className="shrink-0 space-y-2 border-t border-slate-200 bg-white px-3.5 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5 sm:px-5 dark:border-white/12 dark:bg-[#161B22]">
            <div className="grid grid-cols-4 gap-1">
              {PLACEMENT_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => {
                    setPlacement(opt.id);
                    saveMedicalImagePrefs({ placement: opt.id });
                  }}
                  className={`truncate rounded-lg border px-1 py-1 text-center text-[10.5px] font-semibold transition ${
                    placement === opt.id
                      ? "border-sky-500 bg-sky-600 text-white"
                      : "border-slate-200 bg-white text-slate-600 dark:border-white/12 dark:bg-[#161B22] dark:text-[#C9D1D9]"
                  }`}
                >
                  <span className="sm:hidden">{opt.shortLabel}</span>
                  <span className="hidden sm:inline">{opt.label}</span>
                </button>
              ))}
            </div>

            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={curIndex === 0}
                  onClick={() => setCurIndex((i) => Math.max(0, i - 1))}
                  className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-40 dark:border-white/14 dark:text-[#C9D1D9]"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Anterior
                </button>
                <button
                  type="button"
                  disabled={curIndex >= queue.length - 1}
                  onClick={() => setCurIndex((i) => Math.min(queue.length - 1, i + 1))}
                  className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-40 dark:border-white/14 dark:text-[#C9D1D9]"
                >
                  Próximo
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleSkip}
                  className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-slate-100 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-200 dark:border-white/14 dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                >
                  <SkipForward className="h-3.5 w-3.5" />
                  Pular
                </button>
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 dark:bg-sky-500 dark:text-slate-950"
                >
                  Concluir
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Preview ampliado no modo lote */}
      {previewItem && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/80 p-3 backdrop-blur-sm"
          onClick={(e) => {
            e.stopPropagation();
            setPreviewItem(null);
          }}
        >
          <div
            className="flex max-h-[88dvh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white text-slate-900 shadow-2xl dark:bg-[#161B22] dark:text-[#F0F6FC]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-3.5 py-2.5 dark:border-white/12">
              <div className="min-w-0">
                <div className="truncate text-xs font-bold">{previewItem.title}</div>
                {previewItem.ai_reason && (
                  <div className="truncate text-[10.5px] text-emerald-600 dark:text-emerald-400">
                    {previewItem.ai_reason}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => setPreviewItem(null)}
                className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex flex-1 items-center justify-center overflow-auto bg-white p-3 dark:bg-slate-100">
              <img
                src={previewItem.image_url || previewItem.thumb_url}
                alt={previewItem.title}
                className="max-h-[60dvh] max-w-full rounded object-contain"
              />
            </div>
            <div className="flex justify-end gap-2 border-t border-slate-200 px-3.5 py-2.5 dark:border-white/12">
              <button
                type="button"
                onClick={() => setPreviewItem(null)}
                className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs font-semibold"
              >
                Fechar
              </button>
              <button
                type="button"
                disabled={Boolean(applyingUrl)}
                onClick={() => {
                  const target = previewItem;
                  setPreviewItem(null);
                  void handleQuickApprove(target);
                }}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-700"
              >
                <Zap className="h-3.5 w-3.5" />
                Inserir e avançar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
