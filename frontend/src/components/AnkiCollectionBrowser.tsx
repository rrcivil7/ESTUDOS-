import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  Download,
  Edit3,
  Eye,
  FolderInput,
  Image as ImageIcon,
  Layers,
  Loader2,
  PauseCircle,
  PlayCircle,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Square,
  Tag,
  X,
} from "lucide-react";
import {
  normalizeDeckPath,
  normalizeTagList,
  pullCollectionFromAnki,
  sendCollectionInChunks,
  syncMissingMediaFromAnki,
} from "../lib/ankiLocal";
import {
  formatAnkiHistoryBadge,
  formatCollectionStatusBadge,
  getAreaVisualMeta,
  getCardCharCounts,
  stripCardHtml,
} from "../lib/ankiReview";
import { api, extractAiMeta, formatAiMeta, type StudyMode } from "../lib/api";
import type {
  AgendaCard,
  AnkiCollectionAiSearchResponse,
  AnkiCollectionItem,
  CollectionQuickFilter,
  CollectionSortBy,
  V4Card,
} from "../lib/types";
import { CollectionCardEditorModal } from "./CollectionCardEditorModal";
import { FlashcardV4Preview } from "./FlashcardV4Preview";

export type BulkActionType = "move_deck" | "add_tags" | "remove_tags" | "suspend" | "unsuspend";

export interface PendingBulkConfirm {
  action: BulkActionType;
  count: number;
  summary: string;
  deck?: string;
  tags?: string[];
}

export function buildBulkConfirmSummary(
  action: BulkActionType,
  count: number,
  params?: { deck?: string; tags?: string[] }
): string {
  const plural = count === 1 ? "card" : "cards";
  if (action === "move_deck") {
    return `Mover ${count} ${plural} para ${params?.deck || ""}?`;
  }
  if (action === "add_tags") {
    return `Adicionar tags [${(params?.tags || []).join(", ")}] em ${count} ${plural}?`;
  }
  if (action === "remove_tags") {
    return `Remover tags [${(params?.tags || []).join(", ")}] de ${count} ${plural}?`;
  }
  if (action === "suspend") {
    return `Suspender ${count} ${plural} (sairão da fila de revisão)?`;
  }
  return `Reativar ${count} ${plural} na fila de revisão?`;
}

export function getCollectionItemKey(item: AnkiCollectionItem, fallbackIdx = 0): string {
  if (item.card?.card_id) return `cid:${item.card.card_id}`;
  if (item.card?.note_id) return `nid:${item.card.note_id}`;
  if (typeof item.index === "number") return `idx:${item.index}`;
  return `row:${fallbackIdx}`;
}

const PAGE_SIZE = 40;

const QUICK_FILTER_OPTIONS: Array<{ id: CollectionQuickFilter; label: string }> = [
  { id: "all", label: "Qualquer tipo" },
  { id: "lapses", label: "Com erros" },
  { id: "new", label: "Novos" },
  { id: "review", label: "Revisão" },
  { id: "long", label: "Longos (>500)" },
  { id: "with_image", label: "Com imagem" },
  { id: "no_tags", label: "Sem tags" },
];

const AI_EXAMPLE_QUERIES = [
  "Glomerulonefrites com complemento baixo",
  "Tratamento de sepse e choque séptico",
  "Pré-eclâmpsia, eclâmpsia e sulfato de magnésio",
  "Antibioticoterapia na pneumonia comunitária",
];

interface RowProps {
  item: AnkiCollectionItem;
  idx: number;
  rowKey: string;
  checked: boolean;
  expanded: boolean;
  rowSaving: boolean;
  dark: boolean;
  cardSurface: string;
  subtleBtn: string;
  onToggleSelect: (key: string) => void;
  onToggleExpand: (key: string) => void;
  onQuickSuspend: (item: AnkiCollectionItem, idx: number) => void;
  onOpenEditor: (item: AnkiCollectionItem) => void;
  onTagClick: (tag: string) => void;
}

const CollectionCardRow = memo(function CollectionCardRow({
  item,
  idx,
  rowKey,
  checked,
  expanded,
  rowSaving,
  dark,
  cardSurface,
  subtleBtn,
  onToggleSelect,
  onToggleExpand,
  onQuickSuspend,
  onOpenEditor,
  onTagClick,
}: RowProps) {
  const statusBadge = formatCollectionStatusBadge(item.card) || formatAnkiHistoryBadge(item.card);
  const charCounts = useMemo(
    () =>
      typeof item.front_len === "number" && typeof item.back_len === "number" && typeof item.total_len === "number"
        ? { front: item.front_len, back: item.back_len, total: item.total_len }
        : getCardCharCounts(item.card),
    [item.front_len, item.back_len, item.total_len, item.card]
  );
  const previewFront = item.front_preview || stripCardHtml(item.card.frente) || "(Card com imagem)";
  const previewBack = item.back_preview ?? stripCardHtml(item.card.verso).slice(0, 180);
  const visual = getAreaVisualMeta(item.card.deck || "");

  return (
    <div
      className={`rounded-2xl border transition ${
        checked
          ? "border-sky-500 bg-sky-50/45 dark:border-sky-400/60 dark:bg-sky-950/25"
          : cardSurface
      }`}
    >
      <div className="flex items-start gap-2.5 p-3 sm:gap-3 sm:p-3.5">
        <button
          type="button"
          aria-label={`Selecionar card ${previewFront.slice(0, 30)}`}
          onClick={() => onToggleSelect(rowKey)}
          className="mt-0.5 shrink-0 text-slate-400 hover:text-sky-600 dark:text-[#9BA3B0] dark:hover:text-sky-400"
        >
          {checked ? <CheckSquare className="h-4 w-4 text-sky-600 dark:text-sky-400" /> : <Square className="h-4 w-4" />}
        </button>

        <div
          className="min-w-0 flex-1 cursor-pointer"
          onClick={() => onToggleExpand(rowKey)}
        >
          <div className="flex flex-wrap items-center gap-1.5">
            {item.card.deck && (
              <span className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[10.5px] font-bold ${visual.badgeBg} ${visual.badgeText}`}>
                <span className={`h-1.5 w-1.5 rounded-full ${visual.dotColor}`} />
                <span className="max-w-[200px] truncate">{item.card.deck}</span>
              </span>
            )}
            {item.suspended && (
              <span className="rounded-md bg-amber-500/20 px-2 py-0.5 text-[10.5px] font-bold text-amber-800 dark:text-amber-300">
                Suspenso
              </span>
            )}
            {typeof item.ai_score === "number" && (
              <span className="inline-flex items-center gap-1 rounded-md bg-indigo-600/15 px-2 py-0.5 text-[10.5px] font-bold tabular-nums text-indigo-700 dark:bg-indigo-500/25 dark:text-indigo-300">
                <Sparkles className="h-2.5 w-2.5" />
                {item.ai_score}%{item.ai_topic ? ` · ${item.ai_topic}` : ""}
              </span>
            )}
            {statusBadge && (
              <span className="rounded-md bg-slate-500/12 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-slate-600 dark:text-[#9BA3B0]">
                {statusBadge}
              </span>
            )}
            <span className="rounded-md bg-slate-500/8 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-slate-500 dark:text-[#8B949E]">
              F: {charCounts.front} · V: {charCounts.back} · Tot: {charCounts.total}
            </span>
            {item.has_image && (
              <span title="Contém imagem" className="inline-flex items-center text-sky-600 dark:text-sky-400">
                <ImageIcon className="h-3 w-3" />
              </span>
            )}
          </div>

          <p className="mt-1.5 line-clamp-2 text-[13px] font-semibold leading-snug text-slate-900 dark:text-[#F0F6FC]">
            {previewFront}
          </p>

          {!expanded && previewBack && (
            <p className="mt-0.5 line-clamp-1 text-[11.5px] text-slate-500 dark:text-[#8B949E]">
              {previewBack}
            </p>
          )}

          {item.ai_reason && (
            <p className="mt-1 text-[11px] font-medium text-indigo-700 dark:text-indigo-300">
              ✨ {item.ai_reason}
            </p>
          )}

          {Array.isArray(item.card.tags) && item.card.tags.length > 0 && (
            <div className="mt-1.5 flex flex-wrap gap-1" onClick={(e) => e.stopPropagation()}>
              {item.card.tags.slice(0, 8).map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => onTagClick(t)}
                  title={`Filtrar por #${t}`}
                  className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-medium text-slate-600 transition hover:border-sky-400 hover:bg-sky-50 hover:text-sky-700 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117] dark:text-[#9BA3B0] dark:hover:border-sky-400/50 dark:hover:text-sky-300"
                >
                  #{t}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex shrink-0 flex-col gap-1 sm:flex-row">
          <button
            type="button"
            onClick={() => onToggleExpand(rowKey)}
            title={expanded ? "Recolher preview" : "Ver frente e verso"}
            className={`inline-flex items-center justify-center gap-1 rounded-xl border px-2.5 py-1.5 text-[11px] font-semibold ${subtleBtn}`}
          >
            {expanded ? <ChevronUp className="h-3.5 w-3.5 text-sky-500" /> : <Eye className="h-3.5 w-3.5 text-slate-500 dark:text-[#9BA3B0]" />}
            <span className="hidden sm:inline">{expanded ? "Fechar" : "Ver"}</span>
          </button>
          <button
            type="button"
            disabled={rowSaving}
            onClick={() => onQuickSuspend(item, idx)}
            className={`inline-flex items-center justify-center gap-1 rounded-xl border px-2.5 py-1.5 text-[11px] font-semibold disabled:opacity-50 ${subtleBtn}`}
          >
            {rowSaving ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : item.suspended ? (
              <PlayCircle className="h-3.5 w-3.5 text-emerald-500" />
            ) : (
              <PauseCircle className="h-3.5 w-3.5 text-amber-500" />
            )}
            <span>{item.suspended ? "Reativar" : "Suspender"}</span>
          </button>
          <button
            type="button"
            onClick={() => onOpenEditor(item)}
            className="inline-flex items-center justify-center gap-1 rounded-xl border border-sky-200 bg-sky-50 px-2.5 py-1.5 text-[11px] font-bold text-sky-800 transition hover:bg-sky-100 dark:border-sky-500/35 dark:bg-sky-500/15 dark:text-sky-300 dark:hover:bg-sky-500/25"
          >
            <Edit3 className="h-3.5 w-3.5" />
            <span>Editar</span>
          </button>
        </div>
      </div>

      {/* Preview inline expandido (sem abrir modal!) */}
      {expanded && (
        <div className="border-t border-slate-100 bg-slate-50/70 p-3 sm:p-4 dark:border-white/[0.08] dark:bg-[#0D1117]/60">
          <FlashcardV4Preview card={item.card} dark={dark} showBack />
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-[#8B949E]">
            <span className="tabular-nums">
              {item.card.card_id ? `cid:${item.card.card_id}` : ""}
              {item.card.note_id ? ` · nid:${item.card.note_id}` : ""}
              {item.in_agenda ? " · Na agenda de hoje" : ""}
            </span>
            <button
              type="button"
              onClick={() => onOpenEditor(item)}
              className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-sky-700"
            >
              <Edit3 className="h-3 w-3" />
              <span>Abrir editor completo (Visual + IA)</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
});

interface Props {
  dark: boolean;
  ankiUrl: string;
  isActive?: boolean;
  studyMode?: StudyMode;
  externalRefreshSignal?: number;
  onCardsUpdated: (updatedCards: AgendaCard[]) => void;
  onQueueChange: () => void;
}

export function AnkiCollectionBrowser({
  dark,
  ankiUrl,
  isActive = true,
  studyMode = "rapida",
  externalRefreshSignal = 0,
  onCardsUpdated,
  onQueueChange,
}: Props) {
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [pullingAnki, setPullingAnki] = useState(false);
  const [pullProgress, setPullProgress] = useState("");
  const [pullGuardPending, setPullGuardPending] = useState<{ edicoes: number; respostas: number } | null>(null);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");

  // Filtros e busca
  const [queryInput, setQueryInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [deckFilter, setDeckFilter] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "suspended">("all");
  const [quickFilter, setQuickFilter] = useState<CollectionQuickFilter>("all");
  const [sortBy, setSortBy] = useState<CollectionSortBy>("default");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [showAdvancedFilters, setShowAdvancedFilters] = useState(false);

  // Busca Inteligente com IA
  const [aiSearchMode, setAiSearchMode] = useState(false);
  const [aiSearching, setAiSearching] = useState(false);
  const [aiSearchingMode, setAiSearchingMode] = useState<"fast" | "deep">("fast");
  const [aiResult, setAiResult] = useState<AnkiCollectionAiSearchResponse | null>(null);
  const [aiTopicFilter, setAiTopicFilter] = useState("");
  const aiAbortRef = useRef<AbortController | null>(null);

  // Estado da coleção
  const [totalCollection, setTotalCollection] = useState(0);
  const [activeCount, setActiveCount] = useState(0);
  const [suspendedCount, setSuspendedCount] = useState(0);
  const [filteredTotal, setFilteredTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [availableDecks, setAvailableDecks] = useState<string[]>([]);
  const [deckCounts, setDeckCounts] = useState<Record<string, number>>({});
  const [availableTags, setAvailableTags] = useState<string[]>([]);
  const [tagCounts, setTagCounts] = useState<Record<string, number>>({});
  const [items, setItems] = useState<AnkiCollectionItem[]>([]);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);

  // Seleção em lote e expansão inline
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [expandedKeys, setExpandedKeys] = useState<Set<string>>(() => new Set());
  const [bulkDeck, setBulkDeck] = useState("");
  const [bulkTagsInput, setBulkTagsInput] = useState("");
  const [pendingConfirm, setPendingConfirm] = useState<PendingBulkConfirm | null>(null);
  const [bulkSaving, setBulkSaving] = useState(false);
  const [bulkError, setBulkError] = useState("");
  const [savingRowKey, setSavingRowKey] = useState<string | null>(null);

  // Editor individual (Visual + IA + HTML)
  const [editingKey, setEditingKey] = useState<string | null>(null);

  // Modal rápido "+ Novo Card"
  const [newCardOpen, setNewCardOpen] = useState(false);
  const [newCardDeck, setNewCardDeck] = useState("");
  const [newCardTags, setNewCardTags] = useState("");
  const [newCardFront, setNewCardFront] = useState("");
  const [newCardBack, setNewCardBack] = useState("");
  const [newCardSaving, setNewCardSaving] = useState(false);

  const listAbortRef = useRef<AbortController | null>(null);
  const lastExternalSignalRef = useRef<number>(externalRefreshSignal);

  // Debounce suave (200ms) na busca textual rápida
  useEffect(() => {
    if (aiSearchMode) return;
    const t = window.setTimeout(() => {
      setDebouncedQuery(queryInput);
    }, 200);
    return () => window.clearTimeout(t);
  }, [queryInput, aiSearchMode]);

  const loadCollection = useCallback(
    async (opts?: { refresh?: boolean; appendOffset?: number }) => {
      const appendOffset = opts?.appendOffset ?? 0;
      const isAppend = appendOffset > 0;

      if (!isAppend) {
        listAbortRef.current?.abort();
      }
      const ctrl = new AbortController();
      listAbortRef.current = ctrl;

      if (isAppend) setLoadingMore(true);
      else setLoading(true);
      setError("");

      try {
        const res = await api.getCollection(
          {
            q: debouncedQuery,
            deck: deckFilter,
            tag: tagFilter,
            status: statusFilter,
            quick_filter: quickFilter,
            sort_by: sortBy,
            sort_dir: sortDir,
            limit: PAGE_SIZE,
            offset: appendOffset,
            refresh: opts?.refresh,
          },
          { signal: ctrl.signal }
        );
        if (ctrl.signal.aborted) return;

        setTotalCollection(res.total_collection);
        setActiveCount(res.active_count);
        setSuspendedCount(res.suspended_count);
        setFilteredTotal(res.filtered_total);
        setHasMore(Boolean(res.has_more ?? appendOffset + res.items.length < res.filtered_total));
        setAvailableDecks(res.decks);
        if (res.deck_counts) setDeckCounts(res.deck_counts);
        setAvailableTags(res.tags);
        if (res.tag_counts) setTagCounts(res.tag_counts);
        setHasLoadedOnce(true);

        if (isAppend) {
          setItems((prev) => {
            const seen = new Set(prev.map((it, i) => getCollectionItemKey(it, i)));
            const fresh = res.items.filter((it, i) => !seen.has(getCollectionItemKey(it, appendOffset + i)));
            return [...prev, ...fresh];
          });
        } else {
          setItems(res.items);
        }
      } catch (e) {
        if (e instanceof Error && e.name === "AbortError") return;
        setError((e as Error).message);
      } finally {
        if (!ctrl.signal.aborted) {
          setLoading(false);
          setLoadingMore(false);
        }
      }
    },
    [debouncedQuery, deckFilter, tagFilter, statusFilter, quickFilter, sortBy, sortDir]
  );

  // Carrega coleção quando filtros mudam (e somente fora do modo IA ativo)
  useEffect(() => {
    if (aiResult) return;
    void loadCollection();
  }, [loadCollection, aiResult]);

  // Atualiza silenciosamente quando sincronização externa (Revisar / Sync) alterou cards
  useEffect(() => {
    if (externalRefreshSignal !== lastExternalSignalRef.current && isActive && hasLoadedOnce) {
      lastExternalSignalRef.current = externalRefreshSignal;
      if (!aiResult) {
        void loadCollection({ refresh: false });
      }
    }
  }, [externalRefreshSignal, isActive, hasLoadedOnce, aiResult, loadCollection]);

  // Cancela requisições ao desmontar
  useEffect(() => {
    return () => {
      listAbortRef.current?.abort();
      aiAbortRef.current?.abort();
    };
  }, []);

  // Lista efetiva exibida (normal ou resultados da Busca Inteligente com IA filtrados por subtópico)
  const displayedItems = useMemo(() => {
    if (!aiResult) return items;
    if (!aiTopicFilter) return aiResult.items;
    return aiResult.items.filter((it) => (it.ai_topic || "") === aiTopicFilter);
  }, [aiResult, aiTopicFilter, items]);

  // Estrutura hierárquica de baralhos (topo + sub-baralhos quando o pai está selecionado)
  const { rootDecks, subDecksForActiveRoot } = useMemo(() => {
    const rootTotals = new Map<string, number>();
    for (const d of availableDecks) {
      const root = d.split("::")[0];
      const cnt = deckCounts[d] ?? 0;
      rootTotals.set(root, (rootTotals.get(root) || 0) + cnt);
    }
    const roots = Array.from(rootTotals.entries())
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, "pt-BR"));

    const activeRoot = deckFilter ? deckFilter.split("::")[0] : "";
    const subs = activeRoot
      ? availableDecks
          .filter((d) => d.startsWith(`${activeRoot}::`))
          .map((d) => ({
            full: d,
            short: d.slice(activeRoot.length + 2),
            count: deckCounts[d] ?? 0,
          }))
      : [];

    return { rootDecks: roots, subDecksForActiveRoot: subs };
  }, [availableDecks, deckCounts, deckFilter]);

  const itemByKey = useMemo(() => {
    const map = new Map<string, AnkiCollectionItem>();
    displayedItems.forEach((it, idx) => {
      map.set(getCollectionItemKey(it, idx), it);
    });
    return map;
  }, [displayedItems]);

  const selectedKeySet = useMemo(() => new Set(selectedKeys), [selectedKeys]);

  const selectedItems = useMemo(
    () => selectedKeys.map((k) => itemByKey.get(k)).filter((x): x is AnkiCollectionItem => Boolean(x)),
    [selectedKeys, itemByKey]
  );

  const allVisibleSelected = useMemo(() => {
    if (!displayedItems.length) return false;
    return displayedItems.every((it, idx) => selectedKeySet.has(getCollectionItemKey(it, idx)));
  }, [displayedItems, selectedKeySet]);

  const toggleSelect = useCallback((key: string) => {
    setSelectedKeys((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  }, []);

  const toggleExpand = useCallback((key: string) => {
    setExpandedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }, []);

  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      const visibleSet = new Set(displayedItems.map((it, idx) => getCollectionItemKey(it, idx)));
      setSelectedKeys((prev) => prev.filter((k) => !visibleSet.has(k)));
    } else {
      const next = new Set(selectedKeys);
      displayedItems.forEach((it, idx) => next.add(getCollectionItemKey(it, idx)));
      setSelectedKeys(Array.from(next));
    }
  };

  // Aplica atualização em memória instantaneamente (sem re-download 3.6MB!)
  const patchItemsLocally = useCallback((updatedCards: AgendaCard[]) => {
    if (!updatedCards.length) return;
    const byCid = new Map<number, AgendaCard>();
    const byNid = new Map<number, AgendaCard>();
    for (const u of updatedCards) {
      if (u.card_id) byCid.set(u.card_id, u);
      if (u.note_id) byNid.set(u.note_id, u);
    }

    const patchList = (list: AnkiCollectionItem[]): AnkiCollectionItem[] =>
      list.map((it) => {
        const byC = it.card.card_id ? byCid.get(it.card.card_id) : undefined;
        const byN = it.card.note_id ? byNid.get(it.card.note_id) : undefined;
        const match = byC || byN;
        if (!match) return it;

        const nextCard: V4Card = {
          ...it.card,
          frente: match.frente !== undefined ? match.frente : it.card.frente,
          verso: match.verso !== undefined ? match.verso : it.card.verso,
          tags: Array.isArray(match.tags) ? match.tags : it.card.tags,
          deck: byC && match.deck !== undefined ? match.deck : match.deck ?? it.card.deck,
          suspended: byC && typeof match.suspended === "boolean" ? match.suspended : typeof match.suspended === "boolean" ? match.suspended : it.card.suspended,
        };
        const fPlain = stripCardHtml(nextCard.frente);
        const vPlain = stripCardHtml(nextCard.verso);
        return {
          ...it,
          suspended: Boolean(nextCard.suspended),
          front_len: fPlain.length,
          back_len: vPlain.length,
          total_len: fPlain.length + vPlain.length,
          has_image: /<img\b/i.test(nextCard.frente || "") || /<img\b/i.test(nextCard.verso || ""),
          front_preview: fPlain.slice(0, 220),
          back_preview: vPlain.slice(0, 240),
          card: nextCard,
        };
      });

    setItems((prev) => patchList(prev));
    setAiResult((prev) => (prev ? { ...prev, items: patchList(prev.items) } : prev));

    // Atualiza contadores de decks/tags novos se aparecerem
    const newDecks = updatedCards.map((c) => normalizeDeckPath(c.deck || "")).filter(Boolean);
    if (newDecks.length) {
      setAvailableDecks((prev) => Array.from(new Set([...prev, ...newDecks])).sort());
    }
    const newTags = updatedCards.flatMap((c) => c.tags || []).filter(Boolean);
    if (newTags.length) {
      setAvailableTags((prev) =>
        Array.from(new Set([...prev, ...newTags])).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()))
      );
    }
  }, []);

  // --- Busca Inteligente com IA ---
  const runAiSearch = useCallback(
    async (explicitQuery?: string, mode: "fast" | "deep" = "fast") => {
      const q = (explicitQuery !== undefined ? explicitQuery : queryInput).trim();
      if (q.length < 2) {
        setError("Digite um tema ou tópico clínico (mínimo 2 caracteres) para a IA buscar.");
        return;
      }
      if (explicitQuery !== undefined) setQueryInput(explicitQuery);
      aiAbortRef.current?.abort();
      const ctrl = new AbortController();
      aiAbortRef.current = ctrl;

      setAiSearchMode(true);
      setAiSearchingMode(mode);
      setAiSearching(true);
      setAiTopicFilter("");
      setError("");
      setOkMsg("");

      try {
        const res = await api.aiSearchCollection(
          {
            query: q,
            deck: deckFilter,
            tag: tagFilter,
            status: statusFilter,
            limit: mode === "deep" ? 60 : 45,
            mode,
          },
          { signal: ctrl.signal }
        );
        if (ctrl.signal.aborted) return;
        setAiResult(res);
        setSelectedKeys([]);
      } catch (e) {
        if (e instanceof Error && e.name === "AbortError") return;
        setError(`Falha na busca inteligente: ${(e as Error).message}`);
      } finally {
        if (!ctrl.signal.aborted) {
          setAiSearching(false);
        }
      }
    },
    [queryInput, deckFilter, tagFilter, statusFilter]
  );

  const exitAiSearch = () => {
    aiAbortRef.current?.abort();
    setAiSearching(false);
    setAiSearchMode(false);
    setAiResult(null);
    setAiTopicFilter("");
    setSelectedKeys([]);
  };

  // --- Ações por Card ---
  const openEditorForItem = useCallback((item: AnkiCollectionItem) => {
    const idx = displayedItems.findIndex((x) => getCollectionItemKey(x) === getCollectionItemKey(item));
    setEditingKey(getCollectionItemKey(item, idx >= 0 ? idx : 0));
  }, [displayedItems]);

  const editingPos = useMemo(() => {
    if (!editingKey) return -1;
    return displayedItems.findIndex((it, idx) => getCollectionItemKey(it, idx) === editingKey);
  }, [editingKey, displayedItems]);

  const editingItem = editingPos >= 0 ? displayedItems[editingPos] : null;

  const handleQuickSuspendToggle = useCallback(
    async (item: AnkiCollectionItem, idx: number) => {
      const key = getCollectionItemKey(item, idx);
      if (savingRowKey) return;
      setSavingRowKey(key);
      setError("");
      setOkMsg("");
      try {
        const nextSusp = !item.suspended;
        const res = await api.updateCollectionCard({
          card_id: item.card.card_id,
          note_id: item.card.note_id,
          index: item.card.card_id || item.card.note_id ? undefined : item.index,
          suspended: nextSusp,
          enqueue_edit: true,
        });
        if (!res.ok || !res.card) {
          throw new Error("Servidor não confirmou alteração de suspensão.");
        }
        patchItemsLocally([res.card]);
        setActiveCount((c) => Math.max(0, c + (nextSusp ? -1 : 1)));
        setSuspendedCount((c) => Math.max(0, c + (nextSusp ? 1 : -1)));
        onCardsUpdated([res.card]);
        onQueueChange();
        setOkMsg(nextSusp ? "Card suspenso e removido da fila de revisão." : "Card reativado na fila de revisão.");
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setSavingRowKey(null);
      }
    },
    [savingRowKey, patchItemsLocally, onCardsUpdated, onQueueChange]
  );

  // --- Ações em Lote ---
  const executeBulkAction = async (confirmObj: PendingBulkConfirm) => {
    if (bulkSaving || selectedItems.length === 0) return;
    setBulkSaving(true);
    setBulkError("");
    setError("");
    setOkMsg("");
    try {
      const targets = selectedItems.map((it) => ({
        card_id: it.card.card_id,
        note_id: it.card.note_id,
        index: it.card.card_id || it.card.note_id ? undefined : it.index,
      }));
      const res = await api.collectionBulk({
        targets,
        action: confirmObj.action,
        ...(confirmObj.action === "move_deck" ? { new_deck: confirmObj.deck } : {}),
        ...(confirmObj.action === "add_tags" ? { add_tags: confirmObj.tags } : {}),
        ...(confirmObj.action === "remove_tags" ? { remove_tags: confirmObj.tags } : {}),
        ...(confirmObj.action === "suspend" ? { suspended: true } : {}),
        ...(confirmObj.action === "unsuspend" ? { suspended: false } : {}),
        enqueue_edit: true,
      });
      if (!res.ok) {
        throw new Error("Servidor não confirmou a operação em lote.");
      }
      const updatedCards = res.updated_cards || [];
      patchItemsLocally(updatedCards);
      onCardsUpdated(updatedCards);
      onQueueChange();
      setPendingConfirm(null);
      setSelectedKeys([]);
      if (confirmObj.action === "move_deck") setBulkDeck("");
      if (confirmObj.action === "add_tags" || confirmObj.action === "remove_tags") setBulkTagsInput("");
      setOkMsg(`Lote concluído: ${res.updated_count} card(s) atualizados na nuvem e enfileirados para o Anki.`);
      // Recarrega contadores do índice em memória (<15ms, sem refresh GitHub!)
      if (!aiResult) {
        void loadCollection({ refresh: false });
      }
    } catch (e) {
      const msg = (e as Error).message;
      setBulkError(msg);
      setError(`Falha na ação em lote: ${msg}`);
    } finally {
      setBulkSaving(false);
    }
  };

  const requestBulkAction = (action: BulkActionType) => {
    if (selectedItems.length === 0) return;
    setError("");
    setBulkError("");
    setOkMsg("");

    let deck: string | undefined;
    let tags: string[] | undefined;

    if (action === "move_deck") {
      deck = normalizeDeckPath(bulkDeck);
      if (!deck) {
        setError("Informe o baralho de destino antes de mover.");
        return;
      }
    }
    if (action === "add_tags" || action === "remove_tags") {
      tags = normalizeTagList(
        bulkTagsInput
          .split(/[,;\n]+/)
          .map((t) => t.trim())
          .filter(Boolean)
      );
      if (!tags.length) {
        setError("Informe ao menos uma tag válida.");
        return;
      }
    }

    const summary = buildBulkConfirmSummary(action, selectedItems.length, { deck, tags });
    const confirmObj: PendingBulkConfirm = {
      action,
      count: selectedItems.length,
      summary,
      deck,
      tags,
    };

    if (selectedItems.length > 1) {
      setPendingConfirm(confirmObj);
    } else {
      void executeBulkAction(confirmObj);
    }
  };

  // --- Puxar do Anki Desktop (com trava contra perda de edições pendentes!) ---
  const executePullCollectionFromAnki = async () => {
    if (pullingAnki) return;
    setPullGuardPending(null);
    setPullingAnki(true);
    setPullProgress("Buscando cards no Anki Desktop...");
    setError("");
    setOkMsg("");
    try {
      const cards = await pullCollectionFromAnki(ankiUrl);
      if (!cards.length) {
        setError("Nenhum card encontrado no Anki Desktop.");
        return;
      }
      const res = await sendCollectionInChunks(
        cards,
        (payload) => api.syncCollectionSnapshot(payload),
        {
          onProgress: ({ label }) => setPullProgress(label),
        }
      );
      let mediaSuffix = "";
      try {
        const mediaRes = await syncMissingMediaFromAnki(
          ankiUrl,
          () => api.listMissingMedia(),
          (batch) => api.restoreMediaBatch(batch),
          { onProgress: (label) => setPullProgress(label) }
        );
        if (mediaRes.uploaded > 0) {
          mediaSuffix = ` · ${mediaRes.uploaded} imagem(ns) sincronizada(s).`;
        }
      } catch {
        // segue mesmo se a sincronização de mídia falhar
      }
      setOkMsg(`Coleção sincronizada do Anki Desktop: ${res.count} card(s) indexados.${mediaSuffix}`);
      setAiResult(null);
      await loadCollection({ refresh: true });
    } catch (e) {
      setError(`Falha ao puxar do Anki Desktop: ${(e as Error).message}`);
    } finally {
      setPullingAnki(false);
      setPullProgress("");
    }
  };

  const handleRequestPullCollection = async () => {
    if (pullingAnki) return;
    try {
      const q = await api.getQueue(false);
      const edicoes = q.edicoes_pendentes?.length || 0;
      const respostas = q.respostas_pendentes?.length || 0;
      if (edicoes > 0 || respostas > 0) {
        setPullGuardPending({ edicoes, respostas });
        return;
      }
    } catch {
      // se não conseguir checar fila, segue normalmente
    }
    await executePullCollectionFromAnki();
  };

  // --- Criar Novo Card Rápido ---
  const handleCreateQuickCard = async () => {
    if (newCardSaving) return;
    const normDeck = normalizeDeckPath(newCardDeck || deckFilter || availableDecks[0] || "Residência Médica");
    if (!stripCardHtml(newCardFront) && !/<img\b/i.test(newCardFront)) {
      setError("A frente do novo card não pode ficar vazia.");
      return;
    }
    setNewCardSaving(true);
    setError("");
    try {
      const cleanTags = normalizeTagList(
        newCardTags
          .split(/[,;\n]+/)
          .map((t) => t.trim())
          .filter(Boolean)
      );
      const res = await api.enqueueNew(
        [
          {
            frente: newCardFront.trim(),
            verso: newCardBack.trim(),
            tags: cleanTags,
            deck: normDeck,
            origem: "Criado na Coleção",
          },
        ],
        normDeck
      );
      if (!res.ok) throw new Error("Não foi possível enfileirar o novo card.");
      onQueueChange();
      setNewCardOpen(false);
      setNewCardFront("");
      setNewCardBack("");
      setNewCardTags("");
      setOkMsg(`Novo card criado em "${normDeck}" e adicionado à fila do Anki (${res.total_novos} novo(s) na fila).`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setNewCardSaving(false);
    }
  };

  const handleTagClick = useCallback((tag: string) => {
    setTagFilter((prev) => (prev === tag ? "" : tag));
    if (aiResult) setAiResult(null);
  }, [aiResult]);

  const cardSurface =
    "border-slate-200 bg-white text-slate-900 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]";
  const inputSurface =
    "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";
  const subtleBtn =
    "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700";

  const activeFilterCount =
    (deckFilter ? 1 : 0) +
    (tagFilter ? 1 : 0) +
    (statusFilter !== "all" ? 1 : 0) +
    (quickFilter !== "all" ? 1 : 0) +
    (sortBy !== "default" ? 1 : 0);

  const aiMetaLabel = useMemo(() => {
    if (!aiResult) return "";
    if (aiResult.cached) return "Cache instantâneo";
    return formatAiMeta(extractAiMeta(aiResult));
  }, [aiResult]);

  return (
    <div className="space-y-3 pb-8">
      <datalist id="anki-collection-decks-list">
        {availableDecks.map((d) => (
          <option key={d} value={d} />
        ))}
      </datalist>

      {/* Cabeçalho compacto + Barra de Busca Dual (Instantânea + IA) + Baralhos */}
      <div className={`rounded-2xl border p-3.5 shadow-2xs sm:p-4 ${cardSurface}`}>
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="min-w-0">
            <h2 className="text-[15px] font-extrabold tracking-tight sm:text-base">Central de Cards</h2>
            <p className="text-[11.5px] tabular-nums text-slate-500 dark:text-[#9BA3B0]">
              <strong>{totalCollection}</strong> total ·{" "}
              <span className="font-semibold text-emerald-600 dark:text-emerald-400">{activeCount} ativos</span> ·{" "}
              <span className="font-semibold text-amber-600 dark:text-amber-400">{suspendedCount} suspensos</span> ·{" "}
              {rootDecks.length || availableDecks.length} baralhos
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                setNewCardDeck(deckFilter || availableDecks[0] || "Residência Médica");
                setNewCardOpen(true);
              }}
              className="inline-flex items-center gap-1 rounded-xl bg-slate-950 px-3 py-1.5 text-xs font-bold text-white transition hover:bg-slate-800 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Novo Card</span>
            </button>
            <button
              type="button"
              disabled={pullingAnki}
              onClick={() => void handleRequestPullCollection()}
              title="Puxar coleção completa do Anki Desktop"
              className={`inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${subtleBtn}`}
            >
              {pullingAnki ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5 text-sky-500" />}
              <span className="hidden sm:inline">{pullingAnki ? pullProgress || "Importando..." : "Puxar do Anki"}</span>
              <span className="sm:hidden">{pullingAnki ? "..." : "Anki"}</span>
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => {
                if (aiResult) {
                  void runAiSearch();
                } else {
                  void loadCollection({ refresh: true });
                }
              }}
              aria-label="Atualizar coleção"
              title="Atualizar coleção da nuvem"
              className={`inline-flex h-8 w-8 items-center justify-center rounded-xl border transition disabled:opacity-50 ${subtleBtn}`}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        </div>

        {/* Barra de Busca Dual: Instantânea + Busca Inteligente com IA */}
        <div className="mt-3 flex flex-col gap-2 sm:flex-row">
          <div className="relative flex-1">
            {aiSearchMode ? (
              <Sparkles className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-indigo-500" />
            ) : (
              <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400 dark:text-[#7D8590]" />
            )}
            <input
              type="search"
              value={queryInput}
              onChange={(e) => {
                const v = e.target.value;
                setQueryInput(v);
                if (!v.trim() && aiResult) {
                  setAiResult(null);
                  setAiTopicFilter("");
                }
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (aiSearchMode || e.ctrlKey || e.metaKey)) {
                  e.preventDefault();
                  void runAiSearch();
                }
              }}
              placeholder={
                aiSearchMode
                  ? "Descreva o tema/tópico clínico (ex.: tratamento de nefrolitíase, GNDA com C3 baixo)..."
                  : "Buscar palavra, frente, verso, tag — ou clique em ✨ Buscar com IA..."
              }
              className={`w-full rounded-xl border py-2 pr-8 pl-9 text-xs transition ${
                aiSearchMode
                  ? "border-indigo-400 bg-indigo-50/40 text-slate-900 placeholder:text-indigo-400 focus:border-indigo-600 focus:outline-none dark:border-indigo-500/60 dark:bg-indigo-950/30 dark:text-[#F0F6FC] dark:placeholder:text-indigo-300/60"
                  : inputSurface
              }`}
            />
            {queryInput && (
              <button
                type="button"
                aria-label="Limpar busca"
                onClick={() => {
                  setQueryInput("");
                  setDebouncedQuery("");
                  if (aiResult) exitAiSearch();
                }}
                className="absolute top-2 right-2.5 rounded p-0.5 text-slate-400 hover:text-slate-700 dark:hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {aiSearching ? (
              <button
                type="button"
                onClick={() => {
                  aiAbortRef.current?.abort();
                  setAiSearching(false);
                }}
                className="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-xl bg-rose-600 px-3.5 text-xs font-bold text-white transition hover:bg-rose-700 sm:flex-none"
              >
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>Cancelar IA</span>
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => {
                    if (queryInput.trim().length >= 2) {
                      void runAiSearch(undefined, "fast");
                    } else {
                      setAiSearchMode((v) => !v);
                    }
                  }}
                  title="Busca IA rápida (expansão clínica + até 90 candidatos)"
                  className={`inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-xl px-3.5 text-xs font-bold transition sm:flex-none ${
                    aiSearchMode || queryInput.trim().length >= 2
                      ? "bg-indigo-600 text-white shadow-2xs hover:bg-indigo-700"
                      : "border border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-950/40 dark:text-indigo-300 dark:hover:bg-indigo-950/70"
                  }`}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>Buscar com IA</span>
                </button>
                {(aiSearchMode || queryInput.trim().length >= 2) && (
                  <button
                    type="button"
                    onClick={() => void runAiSearch(undefined, "deep")}
                    title="Varredura Completa: lê 100% das frentes e tags do acervo filtrado com IA de contexto longo (ideal para buscas conceituais)"
                    className="inline-flex h-9 items-center justify-center gap-1.5 rounded-xl border border-violet-300 bg-violet-50 px-3 text-xs font-bold text-violet-800 transition hover:bg-violet-100 dark:border-violet-500/45 dark:bg-violet-950/45 dark:text-violet-200 dark:hover:bg-violet-950/80"
                  >
                    <Layers className="h-3.5 w-3.5" />
                    <span className="hidden md:inline">Varredura 100%</span>
                    <span className="md:hidden">100%</span>
                  </button>
                )}
              </>
            )}
            {aiSearchMode && !aiSearching && (
              <button
                type="button"
                onClick={exitAiSearch}
                title="Voltar à busca rápida"
                className={`inline-flex h-9 items-center justify-center rounded-xl border px-2.5 text-xs font-semibold ${subtleBtn}`}
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>

        {/* Sugestões rápidas quando o modo IA está aberto sem resultado ainda */}
        {aiSearchMode && !aiResult && !aiSearching && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <span className="text-[10.5px] font-semibold text-indigo-600 dark:text-indigo-300">Exemplos IA:</span>
            {AI_EXAMPLE_QUERIES.map((ex) => (
              <button
                key={ex}
                type="button"
                onClick={() => void runAiSearch(ex)}
                className="rounded-full border border-indigo-200 bg-indigo-50/70 px-2.5 py-0.5 text-[10.5px] font-medium text-indigo-800 transition hover:bg-indigo-100 dark:border-indigo-500/35 dark:bg-indigo-950/40 dark:text-indigo-200 dark:hover:bg-indigo-950/80"
              >
                {ex}
              </button>
            ))}
          </div>
        )}

        {/* Faixa Visual de Baralhos (navegação instantânea 1-toque!) */}
        {rootDecks.length > 0 && (
          <div className="mt-3 space-y-1.5">
            <div className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1 sm:flex-wrap">
              <button
                type="button"
                onClick={() => {
                  setDeckFilter("");
                  if (aiResult) setAiResult(null);
                }}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-[11.5px] font-bold transition ${
                  !deckFilter
                    ? "border-slate-950 bg-slate-950 text-white dark:border-sky-400 dark:bg-sky-500 dark:text-slate-950"
                    : subtleBtn
                }`}
              >
                <Layers className="h-3 w-3" />
                <span>Todos</span>
                <span className="rounded-md bg-black/10 px-1.5 py-px text-[10px] tabular-nums dark:bg-white/15">
                  {totalCollection}
                </span>
              </button>

              {rootDecks.map((d) => {
                const isSelected = deckFilter === d.name || deckFilter.startsWith(`${d.name}::`);
                const vis = getAreaVisualMeta(d.name);
                return (
                  <button
                    key={d.name}
                    type="button"
                    onClick={() => {
                      setDeckFilter((prev) => (prev === d.name ? "" : d.name));
                      if (aiResult) setAiResult(null);
                    }}
                    className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-[11.5px] font-semibold transition ${
                      isSelected
                        ? "border-sky-600 bg-sky-600 text-white shadow-2xs"
                        : subtleBtn
                    }`}
                  >
                    <span className={`h-2 w-2 shrink-0 rounded-full ${isSelected ? "bg-white" : vis.dotColor}`} />
                    <span className="max-w-[180px] truncate">{d.name}</span>
                    <span
                      className={`rounded-md px-1.5 py-px text-[10px] font-bold tabular-nums ${
                        isSelected ? "bg-white/20 text-white" : "bg-slate-100 text-slate-600 dark:bg-white/10 dark:text-[#C9D1D9]"
                      }`}
                    >
                      {d.count}
                    </span>
                  </button>
                );
              })}
            </div>

            {/* Sub-baralhos quando o baralho pai tem filhos "::" */}
            {subDecksForActiveRoot.length > 0 && (
              <div className="flex flex-wrap items-center gap-1 rounded-xl border border-slate-100 bg-slate-50/80 p-1.5 dark:border-white/[0.08] dark:bg-[#0D1117]/70">
                <span className="px-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Sub-baralhos:</span>
                {subDecksForActiveRoot.map((sd) => (
                  <button
                    key={sd.full}
                    type="button"
                    onClick={() => {
                      setDeckFilter((prev) => (prev === sd.full ? sd.full.split("::")[0] : sd.full));
                      if (aiResult) setAiResult(null);
                    }}
                    className={`inline-flex items-center gap-1 rounded-lg border px-2 py-0.5 text-[10.5px] font-semibold transition ${
                      deckFilter === sd.full
                        ? "border-sky-600 bg-sky-600 text-white"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-[#161B22] dark:text-[#C9D1D9]"
                    }`}
                  >
                    <span>{sd.short}</span>
                    <span className="tabular-nums opacity-75">({sd.count})</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Linha de Status + Ordenação + Filtros Avançados */}
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ["all", "Todos"],
                ["active", "Ativos"],
                ["suspended", "Suspensos"],
              ] as const
            ).map(([st, label]) => (
              <button
                key={st}
                type="button"
                onClick={() => {
                  setStatusFilter(st);
                  if (aiResult) setAiResult(null);
                }}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                  statusFilter === st ? "border-sky-600 bg-sky-600 text-white" : subtleBtn
                }`}
              >
                {label}
              </button>
            ))}

            <button
              type="button"
              onClick={() => setShowAdvancedFilters((v) => !v)}
              className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                showAdvancedFilters || tagFilter || quickFilter !== "all"
                  ? "border-sky-500/60 bg-sky-50 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300"
                  : subtleBtn
              }`}
            >
              <span>Filtros</span>
              {(tagFilter || quickFilter !== "all") && (
                <span className="h-1.5 w-1.5 rounded-full bg-sky-500" />
              )}
              {showAdvancedFilters ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            </button>

            <div className="flex items-center gap-1">
              <select
                aria-label="Ordenar coleção por"
                value={sortBy}
                onChange={(e) => {
                  setSortBy(e.target.value as CollectionSortBy);
                  if (aiResult) setAiResult(null);
                }}
                className={`rounded-lg border px-2 py-1 text-[11px] font-medium ${inputSurface}`}
              >
                <option value="default">Ordem original</option>
                <option value="ivl">Intervalo (ivl)</option>
                <option value="due">Próxima revisão (due)</option>
                <option value="lapses">Mais erros (lapses)</option>
                <option value="front_len">Chars Frente</option>
                <option value="back_len">Chars Verso</option>
                <option value="total_len">Chars Totais</option>
              </select>
              <button
                type="button"
                aria-label={sortDir === "asc" ? "Ordenação crescente" : "Ordenação decrescente"}
                title={sortDir === "asc" ? "Ordem crescente (↑)" : "Ordem decrescente (↓)"}
                onClick={() => setSortDir((d) => (d === "desc" ? "asc" : "desc"))}
                className={`inline-flex items-center gap-0.5 rounded-lg border px-2 py-1 text-[11px] font-semibold ${subtleBtn}`}
              >
                {sortDir === "asc" ? <ArrowUp className="h-3.5 w-3.5 text-sky-500" /> : <ArrowDown className="h-3.5 w-3.5 text-sky-500" />}
                <span>{sortDir === "asc" ? "↑" : "↓"}</span>
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <span className="tabular-nums text-slate-500 dark:text-[#9BA3B0]">
              {aiResult
                ? `IA: ${displayedItems.length} card(s)`
                : `Exibindo ${displayedItems.length} de ${filteredTotal}`}
            </span>
            {displayedItems.length > 0 && (
              <button
                type="button"
                onClick={toggleSelectAllVisible}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtn}`}
              >
                {allVisibleSelected ? <CheckSquare className="h-3.5 w-3.5 text-sky-500" /> : <Square className="h-3.5 w-3.5" />}
                <span>{allVisibleSelected ? "Desmarcar" : "Selecionar"}</span>
              </button>
            )}
          </div>
        </div>

        {/* Painel expansível de Filtros Rápidos + Tag + Baralho */}
        {showAdvancedFilters && (
          <div className="mt-2.5 space-y-2 border-t border-slate-100 pt-2.5 dark:border-white/[0.08]">
            <div className="flex flex-wrap gap-1.5">
              {QUICK_FILTER_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => {
                    setQuickFilter(opt.id);
                    if (aiResult) setAiResult(null);
                  }}
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition ${
                    quickFilter === opt.id
                      ? "border-sky-600 bg-sky-600 text-white"
                      : subtleBtn
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <select
                aria-label="Filtrar por baralho"
                value={deckFilter}
                onChange={(e) => {
                  setDeckFilter(e.target.value);
                  if (aiResult) setAiResult(null);
                }}
                className={`rounded-xl border px-3 py-1.5 text-xs ${inputSurface}`}
              >
                <option value="">Todos os baralhos ({totalCollection})</option>
                {availableDecks.map((d) => (
                  <option key={d} value={d}>
                    {d} {deckCounts[d] !== undefined ? `(${deckCounts[d]})` : ""}
                  </option>
                ))}
              </select>

              <select
                aria-label="Filtrar por tag"
                value={tagFilter}
                onChange={(e) => {
                  setTagFilter(e.target.value);
                  if (aiResult) setAiResult(null);
                }}
                className={`rounded-xl border px-3 py-1.5 text-xs ${inputSurface}`}
              >
                <option value="">Todas as tags ({availableTags.length})</option>
                {availableTags.map((t) => (
                  <option key={t} value={t}>
                    #{t} {tagCounts[t] !== undefined ? `(${tagCounts[t]})` : ""}
                  </option>
                ))}
              </select>
            </div>

            {activeFilterCount > 0 && (
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => {
                    setDeckFilter("");
                    setTagFilter("");
                    setStatusFilter("all");
                    setQuickFilter("all");
                    setSortBy("default");
                    if (aiResult) exitAiSearch();
                  }}
                  className="text-[11px] font-semibold text-sky-600 underline dark:text-sky-400"
                >
                  Limpar todos os filtros
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Banner de Resultados da Busca Inteligente com IA */}
      {aiResult && (
        <div className="rounded-2xl border border-indigo-300/80 bg-indigo-50/75 p-3.5 shadow-2xs dark:border-indigo-500/40 dark:bg-indigo-950/35">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <span
                  className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[10.5px] font-bold text-white ${
                    aiResult.search_mode === "deep" ? "bg-violet-600" : "bg-indigo-600"
                  }`}
                >
                  {aiResult.search_mode === "deep" ? <Layers className="h-3 w-3" /> : <Sparkles className="h-3 w-3" />}
                  {aiResult.search_mode === "deep"
                    ? `Varredura 100% (${aiResult.scanned_total ?? aiResult.total_candidates} cards)`
                    : "Busca IA"}
                </span>
                <span className="text-xs font-bold text-indigo-950 dark:text-indigo-100">
                  “{aiResult.query}”
                </span>
                {aiMetaLabel && (
                  <span className="text-[10.5px] text-indigo-700/80 dark:text-indigo-300/80">
                    · {aiMetaLabel}
                  </span>
                )}
                {(aiResult.cached_tokens ?? 0) > 0 && !aiResult.cached && (
                  <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
                    cache de prompt
                  </span>
                )}
              </div>
              <p className="mt-1 text-xs leading-relaxed text-indigo-900 dark:text-indigo-200">
                {aiResult.summary}
              </p>
              {aiResult.avisos?.length > 0 && (
                <p className="mt-1 text-[11px] text-amber-800 dark:text-amber-300">
                  ⚠️ {aiResult.avisos.join(" ")}
                </p>
              )}
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-1.5">
              {aiResult.search_mode !== "deep" && !aiSearching && (
                <button
                  type="button"
                  onClick={() => void runAiSearch(aiResult.query, "deep")}
                  title="Re-executar lendo 100% das frentes e tags do acervo filtrado (sem depender de palavras-chave)"
                  className="inline-flex items-center gap-1 rounded-xl border border-violet-300 bg-violet-50 px-2.5 py-1.5 text-[11px] font-bold text-violet-800 hover:bg-violet-100 dark:border-violet-500/45 dark:bg-violet-950/50 dark:text-violet-200"
                >
                  <Layers className="h-3 w-3" />
                  <span>Varrer 100%</span>
                </button>
              )}
              {displayedItems.length > 0 && (
                <button
                  type="button"
                  onClick={toggleSelectAllVisible}
                  className="inline-flex items-center gap-1 rounded-xl bg-indigo-600 px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-indigo-700"
                >
                  <CheckSquare className="h-3 w-3" />
                  <span>{allVisibleSelected ? "Desmarcar IA" : `Selecionar ${displayedItems.length}`}</span>
                </button>
              )}
              <button
                type="button"
                onClick={exitAiSearch}
                className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1.5 text-[11px] font-semibold ${subtleBtn}`}
              >
                <X className="h-3 w-3" />
                <span>Voltar</span>
              </button>
            </div>
          </div>

          {/* Chips de Subtópicos encontrados pela IA */}
          {aiResult.topics.length > 1 && (
            <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => setAiTopicFilter("")}
                className={`rounded-full border px-2.5 py-0.5 text-[11px] font-bold transition ${
                  !aiTopicFilter
                    ? "border-indigo-600 bg-indigo-600 text-white"
                    : "border-indigo-200 bg-white text-indigo-800 dark:border-indigo-500/35 dark:bg-[#161B22] dark:text-indigo-200"
                }`}
              >
                Todos ({aiResult.items.length})
              </button>
              {aiResult.topics.map((topic) => {
                const cnt = aiResult.items.filter((it) => (it.ai_topic || "") === topic).length;
                if (cnt === 0) return null;
                return (
                  <button
                    key={topic}
                    type="button"
                    onClick={() => setAiTopicFilter((prev) => (prev === topic ? "" : topic))}
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition ${
                      aiTopicFilter === topic
                        ? "border-indigo-600 bg-indigo-600 text-white"
                        : "border-indigo-200 bg-white text-indigo-800 hover:bg-indigo-100/70 dark:border-indigo-500/35 dark:bg-[#161B22] dark:text-indigo-200"
                    }`}
                  >
                    {topic} ({cnt})
                  </button>
                );
              })}
            </div>
          )}

          {aiResult.expanded_terms.length > 0 && (
            <div className="mt-2 flex flex-wrap items-center gap-1 text-[10px] text-indigo-700/80 dark:text-indigo-300/80">
              <span className="font-semibold">Termos/siglas explorados:</span>
              {aiResult.expanded_terms.slice(0, 12).map((t) => (
                <span key={t} className="rounded bg-indigo-500/10 px-1.5 py-px">
                  {t}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {error && (
        <div className="flex items-center justify-between gap-2 rounded-2xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200">
          <span>{error}</span>
          <button type="button" onClick={() => setError("")} className="shrink-0 opacity-70 hover:opacity-100">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {okMsg && (
        <div className="flex items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-950/45 dark:text-emerald-200">
          <span>{okMsg}</span>
          <button type="button" onClick={() => setOkMsg("")} className="shrink-0 opacity-70 hover:opacity-100">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Barra de ações em lote */}
      {selectedItems.length > 0 && (
        <div className="sticky top-14 z-20 rounded-2xl border border-sky-300 bg-sky-50/95 p-3.5 shadow-md backdrop-blur-md dark:border-sky-500/45 dark:bg-[#132235]/95">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-bold text-sky-900 dark:text-sky-200">
              {selectedItems.length} card(s) selecionado(s) para ação em lote
            </span>
            <button
              type="button"
              onClick={() => setSelectedKeys([])}
              className="text-xs font-semibold text-sky-700 underline dark:text-sky-300"
            >
              Limpar seleção
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex min-w-[210px] flex-1 items-center gap-1.5">
              <input
                list="anki-collection-decks-list"
                value={bulkDeck}
                onChange={(e) => setBulkDeck(e.target.value)}
                placeholder="Mover para baralho (ex.: Cirurgia::Trauma)"
                className={`w-full rounded-xl border px-3 py-1.5 text-xs ${inputSurface}`}
              />
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => requestBulkAction("move_deck")}
                className="inline-flex shrink-0 items-center gap-1 rounded-xl bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
              >
                <FolderInput className="h-3.5 w-3.5" />
                <span>Mover</span>
              </button>
            </div>

            <div className="flex min-w-[210px] flex-1 items-center gap-1.5">
              <input
                value={bulkTagsInput}
                onChange={(e) => setBulkTagsInput(e.target.value)}
                placeholder="Tags (ex.: ATLS, Choque)"
                className={`w-full rounded-xl border px-3 py-1.5 text-xs ${inputSurface}`}
              />
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => requestBulkAction("add_tags")}
                className={`inline-flex shrink-0 items-center gap-1 rounded-xl border px-2.5 py-1.5 text-xs font-semibold ${subtleBtn}`}
              >
                <Tag className="h-3 w-3 text-emerald-500" />
                <span>+ Tags</span>
              </button>
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => requestBulkAction("remove_tags")}
                className={`inline-flex shrink-0 items-center gap-1 rounded-xl border px-2.5 py-1.5 text-xs font-semibold ${subtleBtn}`}
              >
                <span>- Tags</span>
              </button>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => requestBulkAction("suspend")}
                className="inline-flex items-center gap-1 rounded-xl border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50 dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-200"
              >
                <PauseCircle className="h-3.5 w-3.5" />
                <span>Suspender</span>
              </button>
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => requestBulkAction("unsuspend")}
                className="inline-flex items-center gap-1 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-900 hover:bg-emerald-100 disabled:opacity-50 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-200"
              >
                <PlayCircle className="h-3.5 w-3.5" />
                <span>Reativar</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Lista de cards */}
      {(loading || aiSearching) && displayedItems.length === 0 ? (
        <div className="space-y-2">
          {aiSearching && (
            <div className="flex items-center gap-2.5 rounded-2xl border border-indigo-200 bg-indigo-50/70 px-4 py-3 text-xs font-semibold text-indigo-800 dark:border-indigo-500/35 dark:bg-indigo-950/40 dark:text-indigo-200">
              <Loader2 className="h-4 w-4 animate-spin text-indigo-500" />
              <span>
                {aiSearchingMode === "deep"
                  ? `Varredura Completa: a IA está lendo 100% das frentes e tags dos ${totalCollection || "seus"} cards...`
                  : `A IA está expandindo termos clínicos e analisando até 90 candidatos em ${totalCollection || "seus"} cards...`}
              </span>
            </div>
          )}
          {[1, 2, 3, 4].map((k) => (
            <div key={k} className="h-24 animate-pulse rounded-2xl border border-slate-200 bg-white dark:border-[rgba(240,246,252,0.1)] dark:bg-[#161B22]" />
          ))}
        </div>
      ) : displayedItems.length === 0 ? (
        <div className={`rounded-2xl border p-8 text-center ${cardSurface}`}>
          <p className="text-sm font-semibold">Nenhum card encontrado com os filtros atuais.</p>
          <p className="mt-1 text-xs text-slate-500 dark:text-[#9BA3B0]">
            {queryInput.trim() && !aiResult
              ? "Tente clicar em ✨ Buscar com IA para localizar cards por sinônimos, siglas ou conceito clínico."
              : "Use “Puxar do Anki” ou importe um .apkg em Sincronizar Anki para carregar toda a coleção."}
          </p>
          {queryInput.trim().length >= 2 && !aiResult && (
            <button
              type="button"
              onClick={() => void runAiSearch()}
              className="mt-3 inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-700"
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>Procurar “{queryInput.trim()}” com IA</span>
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-2">
          {displayedItems.map((item, idx) => {
            const rowKey = getCollectionItemKey(item, idx);
            return (
              <CollectionCardRow
                key={rowKey}
                item={item}
                idx={idx}
                rowKey={rowKey}
                checked={selectedKeySet.has(rowKey)}
                expanded={expandedKeys.has(rowKey)}
                rowSaving={savingRowKey === rowKey}
                dark={dark}
                cardSurface={cardSurface}
                subtleBtn={subtleBtn}
                onToggleSelect={toggleSelect}
                onToggleExpand={toggleExpand}
                onQuickSuspend={handleQuickSuspendToggle}
                onOpenEditor={openEditorForItem}
                onTagClick={handleTagClick}
              />
            );
          })}

          {/* Paginação real: Carregar mais */}
          {!aiResult && hasMore && (
            <div className="flex justify-center pt-2">
              <button
                type="button"
                disabled={loadingMore}
                onClick={() => void loadCollection({ appendOffset: items.length })}
                className={`inline-flex items-center gap-2 rounded-xl border px-5 py-2.5 text-xs font-bold transition disabled:opacity-50 ${subtleBtn}`}
              >
                {loadingMore ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-500" />
                    <span>Carregando mais...</span>
                  </>
                ) : (
                  <span>
                    Carregar mais ({Math.min(PAGE_SIZE, filteredTotal - items.length)} de {filteredTotal - items.length} restantes)
                  </span>
                )}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Modal de proteção antes de puxar do Anki Desktop quando há edições/respostas pendentes */}
      {pullGuardPending && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-[2px]"
          onClick={() => setPullGuardPending(null)}
        >
          <div
            className="w-full max-w-md rounded-2xl border border-amber-300 bg-white p-5 text-slate-900 shadow-2xl dark:border-amber-500/40 dark:bg-[#161B22] dark:text-[#F0F6FC]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-600 dark:text-amber-400">
                <AlertTriangle className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-sm font-bold">Atenção: há pendências não sincronizadas</h3>
                <p className="mt-1 text-xs leading-relaxed text-slate-700 dark:text-[#C9D1D9]">
                  Existem <strong>{pullGuardPending.edicoes} edição(ões)</strong> e{" "}
                  <strong>{pullGuardPending.respostas} resposta(s)</strong> pendentes na fila da nuvem.
                  Puxar a coleção do Anki Desktop agora pode sobrescrever na coleção local as edições que ainda não foram enviadas para o Anki Desktop.
                </p>
                <p className="mt-1.5 text-[11px] font-semibold text-sky-700 dark:text-sky-300">
                  Recomendado: use <strong>••• → Sincronizar Anki → Sincronização Completa</strong> para enviar sua fila antes de puxar.
                </p>
              </div>
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPullGuardPending(null)}
                className={`rounded-xl border px-3.5 py-2 text-xs font-semibold ${subtleBtn}`}
              >
                Cancelar (Recomendado)
              </button>
              <button
                type="button"
                onClick={() => void executePullCollectionFromAnki()}
                className="rounded-xl bg-amber-600 px-4 py-2 text-xs font-bold text-white hover:bg-amber-700"
              >
                Puxar mesmo assim
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal de confirmação explícita de ação em lote */}
      {pendingConfirm && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-[2px]"
          onClick={() => !bulkSaving && setPendingConfirm(null)}
        >
          <div
            className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 text-slate-900 shadow-2xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-600 dark:text-amber-400">
                <AlertTriangle className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-sm font-bold">Confirmar ação em lote</h3>
                <p className="mt-1 text-xs leading-relaxed text-slate-700 dark:text-[#C9D1D9]">
                  {pendingConfirm.summary}
                </p>
                <p className="mt-1 text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                  O histórico SM-2/FSRS será preservado e as mudanças serão enfileiradas para o Anki Desktop.
                </p>
              </div>
            </div>

            {bulkError && (
              <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200">
                {bulkError}
              </div>
            )}

            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => setPendingConfirm(null)}
                className={`rounded-xl border px-3.5 py-2 text-xs font-semibold disabled:opacity-50 ${subtleBtn}`}
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={bulkSaving}
                onClick={() => void executeBulkAction(pendingConfirm)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white hover:bg-sky-700 disabled:opacity-50"
              >
                {bulkSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>{bulkSaving ? "Salvando alterações..." : "Confirmar e salvar"}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal rápido "+ Novo Card" */}
      {newCardOpen && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
          onClick={() => !newCardSaving && setNewCardOpen(false)}
        >
          <div
            className="flex max-h-[90dvh] w-full max-w-xl flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3.5 dark:border-white/[0.1]">
              <div>
                <h3 className="text-sm font-bold">Novo Flashcard Rápido</h3>
                <p className="text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                  Vai direto para a fila de novos cards do Anki Desktop.
                </p>
              </div>
              <button
                type="button"
                onClick={() => !newCardSaving && setNewCardOpen(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-[#1F2630]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto p-5">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-bold">Baralho</label>
                  <input
                    list="anki-collection-decks-list"
                    value={newCardDeck}
                    onChange={(e) => setNewCardDeck(e.target.value)}
                    placeholder="Ex.: Clínica Médica (MEDCURSO)"
                    className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-bold">Tags (vírgula)</label>
                  <input
                    value={newCardTags}
                    onChange={(e) => setNewCardTags(e.target.value)}
                    placeholder="Ex.: NEF.1, Revisao"
                    className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-bold">Frente (Pergunta)</label>
                <textarea
                  rows={3}
                  value={newCardFront}
                  onChange={(e) => setNewCardFront(e.target.value)}
                  placeholder="Digite a pergunta objetiva..."
                  className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-bold">Verso (Resposta)</label>
                <textarea
                  rows={5}
                  value={newCardBack}
                  onChange={(e) => setNewCardBack(e.target.value)}
                  placeholder="Digite a resposta e o raciocínio..."
                  className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3.5 dark:border-white/[0.1]">
              <button
                type="button"
                disabled={newCardSaving}
                onClick={() => setNewCardOpen(false)}
                className={`rounded-xl border px-4 py-2 text-xs font-semibold ${subtleBtn}`}
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={newCardSaving}
                onClick={() => void handleCreateQuickCard()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white hover:bg-sky-700 disabled:opacity-50"
              >
                {newCardSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>{newCardSaving ? "Criando..." : "Adicionar à fila"}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal Studio de Edição Individual (Visual + Assistente IA + HTML + Anterior/Próximo) */}
      {editingItem && (
        <CollectionCardEditorModal
          item={editingItem}
          currentPosition={editingPos}
          totalVisible={displayedItems.length}
          hasPrev={editingPos > 0}
          hasNext={editingPos >= 0 && editingPos < displayedItems.length - 1}
          dark={dark}
          studyMode={studyMode}
          availableDecks={availableDecks}
          availableTags={availableTags}
          onClose={() => setEditingKey(null)}
          onNavigate={(delta) => {
            const nextPos = editingPos + delta;
            if (nextPos >= 0 && nextPos < displayedItems.length) {
              setEditingKey(getCollectionItemKey(displayedItems[nextPos], nextPos));
            }
          }}
          onSaved={(updatedCard, origItem) => {
            const wasSusp = origItem.suspended;
            const nowSusp = Boolean(updatedCard.suspended);
            if (wasSusp !== nowSusp) {
              setActiveCount((c) => Math.max(0, c + (nowSusp ? -1 : 1)));
              setSuspendedCount((c) => Math.max(0, c + (nowSusp ? 1 : -1)));
            }
            patchItemsLocally([updatedCard]);
            onCardsUpdated([updatedCard]);
            onQueueChange();
            setOkMsg("Alteração salva com sucesso e adicionada à fila de sincronização.");
          }}
          onSplitCompleted={({ origItem, suspended, replacedCard }) => {
            if (suspended) {
              const patched: AgendaCard = { ...origItem.card, suspended: true };
              patchItemsLocally([patched]);
              onCardsUpdated([patched]);
              if (!origItem.suspended) {
                setActiveCount((c) => Math.max(0, c - 1));
                setSuspendedCount((c) => c + 1);
              }
            } else if (replacedCard) {
              patchItemsLocally([replacedCard]);
              onCardsUpdated([replacedCard]);
            }
            onQueueChange();
          }}
        />
      )}
    </div>
  );
}
