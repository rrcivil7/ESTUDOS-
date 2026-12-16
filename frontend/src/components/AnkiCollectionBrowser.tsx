import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckSquare,
  Download,
  Edit3,
  FolderInput,
  Loader2,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Search,
  Square,
  Tag,
  X,
} from "lucide-react";
import { normalizeDeckPath, normalizeTagList, pullCollectionFromAnki, sendCollectionInChunks } from "../lib/ankiLocal";
import {
  formatAnkiHistoryBadge,
  formatCollectionStatusBadge,
  getCardCharCounts,
  stripCardHtml,
} from "../lib/ankiReview";
import { api } from "../lib/api";
import type { AgendaCard, AnkiCollectionItem, CollectionSortBy, V4Card } from "../lib/types";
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

interface Props {
  dark: boolean;
  ankiUrl: string;
  onCardsUpdated: (updatedCards: AgendaCard[]) => void;
  onQueueChange: () => void;
}

export function AnkiCollectionBrowser({ dark, ankiUrl, onCardsUpdated, onQueueChange }: Props) {
  const [loading, setLoading] = useState(false);
  const [pullingAnki, setPullingAnki] = useState(false);
  const [pullProgress, setPullProgress] = useState("");
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");

  const [query, setQuery] = useState("");
  const [deckFilter, setDeckFilter] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "suspended">("all");
  const [sortBy, setSortBy] = useState<CollectionSortBy>("default");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  const [totalCollection, setTotalCollection] = useState(0);
  const [activeCount, setActiveCount] = useState(0);
  const [suspendedCount, setSuspendedCount] = useState(0);
  const [filteredTotal, setFilteredTotal] = useState(0);
  const [availableDecks, setAvailableDecks] = useState<string[]>([]);
  const [availableTags, setAvailableTags] = useState<string[]>([]);
  const [items, setItems] = useState<AnkiCollectionItem[]>([]);

  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [bulkDeck, setBulkDeck] = useState("");
  const [bulkTagsInput, setBulkTagsInput] = useState("");
  const [pendingConfirm, setPendingConfirm] = useState<PendingBulkConfirm | null>(null);
  const [bulkSaving, setBulkSaving] = useState(false);
  const [bulkError, setBulkError] = useState("");

  const [savingRowKey, setSavingRowKey] = useState<string | null>(null);

  // Modal de edição individual
  const [editingItem, setEditingItem] = useState<AnkiCollectionItem | null>(null);
  const [editDeck, setEditDeck] = useState("");
  const [editTagsInput, setEditTagsInput] = useState("");
  const [editFront, setEditFront] = useState("");
  const [editBack, setEditBack] = useState("");
  const [editSuspended, setEditSuspended] = useState(false);
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState("");
  const [showEditPreview, setShowEditPreview] = useState(false);

  const loadCollection = useCallback(
    async (opts?: { refresh?: boolean }) => {
      setLoading(true);
      setError("");
      try {
        const res = await api.getCollection({
          q: query,
          deck: deckFilter,
          tag: tagFilter,
          status: statusFilter,
          sort_by: sortBy,
          sort_dir: sortDir,
          limit: 120,
          offset: 0,
          refresh: opts?.refresh,
        });
        setTotalCollection(res.total_collection);
        setActiveCount(res.active_count);
        setSuspendedCount(res.suspended_count);
        setFilteredTotal(res.filtered_total);
        setAvailableDecks(res.decks);
        setAvailableTags(res.tags);
        setItems(res.items);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setLoading(false);
      }
    },
    [query, deckFilter, tagFilter, statusFilter, sortBy, sortDir]
  );

  useEffect(() => {
    loadCollection();
  }, [loadCollection]);

  const itemByKey = useMemo(() => {
    const map = new Map<string, AnkiCollectionItem>();
    items.forEach((it, idx) => {
      map.set(getCollectionItemKey(it, idx), it);
    });
    return map;
  }, [items]);

  const selectedItems = useMemo(
    () => selectedKeys.map((k) => itemByKey.get(k)).filter((x): x is AnkiCollectionItem => Boolean(x)),
    [selectedKeys, itemByKey]
  );

  const allVisibleSelected = useMemo(() => {
    if (!items.length) return false;
    return items.every((it, idx) => selectedKeys.includes(getCollectionItemKey(it, idx)));
  }, [items, selectedKeys]);

  const toggleSelect = (key: string) => {
    setSelectedKeys((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  const toggleSelectAllVisible = () => {
    if (allVisibleSelected) {
      const visibleSet = new Set(items.map((it, idx) => getCollectionItemKey(it, idx)));
      setSelectedKeys((prev) => prev.filter((k) => !visibleSet.has(k)));
    } else {
      const next = new Set(selectedKeys);
      items.forEach((it, idx) => next.add(getCollectionItemKey(it, idx)));
      setSelectedKeys(Array.from(next));
    }
  };

  const openEditor = (item: AnkiCollectionItem) => {
    setEditingItem(item);
    setEditDeck(item.card.deck || "");
    setEditTagsInput((item.card.tags || []).join(", "));
    setEditFront(item.card.frente || "");
    setEditBack(item.card.verso || "");
    setEditSuspended(item.suspended);
    setEditError("");
    setShowEditPreview(false);
  };

  const parsedEditTags = useMemo(
    () =>
      normalizeTagList(
        editTagsInput
          .split(/[,;\n]+/)
          .map((t) => t.trim())
          .filter(Boolean)
      ),
    [editTagsInput]
  );

  const handleSaveSingleEdit = async () => {
    if (!editingItem || editSaving) return;
    const normDeck = normalizeDeckPath(editDeck);
    if (!normDeck) {
      setEditError("Informe um baralho válido (não pode ficar vazio).");
      return;
    }
    if (!stripCardHtml(editFront) && !/<img\b/i.test(editFront)) {
      setEditError("A frente do card não pode ficar vazia.");
      return;
    }
    setEditSaving(true);
    setEditError("");
    try {
      const res = await api.updateCollectionCard({
        card_id: editingItem.card.card_id,
        note_id: editingItem.card.note_id,
        index: editingItem.index,
        frente: editFront,
        verso: editBack,
        deck: normDeck,
        tags: parsedEditTags,
        suspended: editSuspended,
        enqueue_edit: true,
      });
      if (!res.ok || !res.card) {
        throw new Error("Servidor não confirmou a gravação do card.");
      }
      onCardsUpdated([res.card]);
      onQueueChange();
      setEditingItem(null);
      setOkMsg("Alteração salva com sucesso e adicionada à fila de sincronização.");
      await loadCollection({ refresh: true });
    } catch (e) {
      setEditError((e as Error).message);
    } finally {
      setEditSaving(false);
    }
  };

  const handleQuickSuspendToggle = async (item: AnkiCollectionItem, idx: number) => {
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
        index: item.index,
        suspended: nextSusp,
        enqueue_edit: true,
      });
      if (!res.ok || !res.card) {
        throw new Error("Servidor não confirmou alteração de suspensão.");
      }
      onCardsUpdated([res.card]);
      onQueueChange();
      setOkMsg(nextSusp ? "Card suspenso e removido da fila de revisão." : "Card reativado na fila de revisão.");
      await loadCollection({ refresh: true });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSavingRowKey(null);
    }
  };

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
        index: it.index,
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
      onCardsUpdated(res.updated_cards || []);
      onQueueChange();
      setPendingConfirm(null);
      setSelectedKeys([]);
      if (confirmObj.action === "move_deck") setBulkDeck("");
      if (confirmObj.action === "add_tags" || confirmObj.action === "remove_tags") setBulkTagsInput("");
      setOkMsg(`Lote concluído: ${res.updated_count} card(s) atualizados na nuvem e enfileirados para o Anki.`);
      await loadCollection({ refresh: true });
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
      executeBulkAction(confirmObj);
    }
  };

  const handlePullCollectionFromAnki = async () => {
    if (pullingAnki) return;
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
      setOkMsg(`Coleção sincronizada do Anki Desktop: ${res.count} card(s) indexados.`);
      await loadCollection({ refresh: true });
    } catch (e) {
      setError(`Falha ao puxar do Anki Desktop: ${(e as Error).message}`);
    } finally {
      setPullingAnki(false);
      setPullProgress("");
    }
  };

  const cardSurface =
    "border-slate-200 bg-white text-slate-900 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]";
  const inputSurface =
    "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";
  const subtleBtn =
    "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700";

  return (
    <div className="space-y-4">
      <datalist id="anki-collection-decks-list">
        {availableDecks.map((d) => (
          <option key={d} value={d} />
        ))}
      </datalist>

      {/* Cabeçalho e contadores */}
      <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold">Coleção de Flashcards</h2>
            <p className="text-xs tabular-nums text-slate-500 dark:text-[#9BA3B0]">
              {totalCollection} total · <span className="text-emerald-600 dark:text-emerald-400">{activeCount} ativos</span> ·{" "}
              <span className="text-amber-600 dark:text-amber-400">{suspendedCount} suspensos</span> · {availableDecks.length} baralhos
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={pullingAnki}
              onClick={handlePullCollectionFromAnki}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${subtleBtn}`}
            >
              {pullingAnki ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5 text-sky-500" />}
              <span>{pullingAnki ? pullProgress || "Importando..." : "Puxar do Anki Desktop"}</span>
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => loadCollection({ refresh: true })}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${subtleBtn}`}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              <span>Atualizar</span>
            </button>
          </div>
        </div>

        {/* Filtros */}
        <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-4">
          <div className="relative sm:col-span-2">
            <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400 dark:text-[#7D8590]" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Buscar frente, verso, tag ou baralho..."
              className={`w-full rounded-xl border py-2 pr-3 pl-9 text-xs ${inputSurface}`}
            />
          </div>
          <select
            aria-label="Filtrar por baralho"
            value={deckFilter}
            onChange={(e) => setDeckFilter(e.target.value)}
            className={`rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
          >
            <option value="">Todos os baralhos</option>
            {availableDecks.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
          <select
            aria-label="Filtrar por tag"
            value={tagFilter}
            onChange={(e) => setTagFilter(e.target.value)}
            className={`rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
          >
            <option value="">Todas as tags</option>
            {availableTags.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </div>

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
                onClick={() => setStatusFilter(st)}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                  statusFilter === st
                    ? "border-sky-600 bg-sky-600 text-white"
                    : subtleBtn
                }`}
              >
                {label}
              </button>
            ))}

            <div className="ml-1 flex items-center gap-1">
              <select
                aria-label="Ordenar coleção por"
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as CollectionSortBy)}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-medium ${inputSurface}`}
              >
                <option value="default">Ordem original</option>
                <option value="ivl">Intervalo de revisão (ivl)</option>
                <option value="due">Próxima revisão (due)</option>
                <option value="lapses">Mais erros (lapses)</option>
                <option value="front_len">Caracteres na Frente</option>
                <option value="back_len">Caracteres no Verso</option>
                <option value="total_len">Caracteres Totais</option>
              </select>
              <button
                type="button"
                aria-label={sortDir === "asc" ? "Ordenação crescente" : "Ordenação decrescente"}
                title={sortDir === "asc" ? "Ordem crescente (↑)" : "Ordem decrescente (↓)"}
                onClick={() => setSortDir((d) => (d === "desc" ? "asc" : "desc"))}
                className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-semibold ${subtleBtn}`}
              >
                {sortDir === "asc" ? (
                  <ArrowUp className="h-3.5 w-3.5 text-sky-500" />
                ) : (
                  <ArrowDown className="h-3.5 w-3.5 text-sky-500" />
                )}
                <span>{sortDir === "asc" ? "↑" : "↓"}</span>
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <span className="tabular-nums text-slate-500 dark:text-[#9BA3B0]">
              Exibindo {items.length} de {filteredTotal}
            </span>
            {items.length > 0 && (
              <button
                type="button"
                onClick={toggleSelectAllVisible}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtn}`}
              >
                {allVisibleSelected ? <CheckSquare className="h-3.5 w-3.5 text-sky-500" /> : <Square className="h-3.5 w-3.5" />}
                <span>{allVisibleSelected ? "Desmarcar visíveis" : "Selecionar visíveis"}</span>
              </button>
            )}
          </div>
        </div>
      </div>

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
      {loading && items.length === 0 ? (
        <div className="space-y-2">
          {[1, 2, 3].map((k) => (
            <div key={k} className="h-20 animate-pulse rounded-2xl border border-slate-200 bg-white dark:border-[rgba(240,246,252,0.1)] dark:bg-[#161B22]" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className={`rounded-2xl border p-8 text-center ${cardSurface}`}>
          <p className="text-sm font-semibold">Nenhum card encontrado com os filtros atuais.</p>
          <p className="mt-1 text-xs text-slate-500 dark:text-[#9BA3B0]">
            Use &ldquo;Puxar do Anki Desktop&rdquo; ou importe um .apkg em Sincronizar Anki para carregar toda a coleção.
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((item, idx) => {
            const key = getCollectionItemKey(item, idx);
            const checked = selectedKeys.includes(key);
            const statusBadge = formatCollectionStatusBadge(item.card) || formatAnkiHistoryBadge(item.card);
            const charCounts = getCardCharCounts(item.card);
            const rowSaving = savingRowKey === key;
            const previewFront = stripCardHtml(item.card.frente) || "(Card com imagem)";
            return (
              <div
                key={key}
                className={`flex items-start gap-3 rounded-2xl border p-3.5 transition ${
                  checked
                    ? "border-sky-500 bg-sky-50/40 dark:border-sky-400/60 dark:bg-sky-950/25"
                    : cardSurface
                }`}
              >
                <button
                  type="button"
                  aria-label={`Selecionar card ${previewFront.slice(0, 30)}`}
                  onClick={() => toggleSelect(key)}
                  className="mt-0.5 shrink-0 text-slate-400 hover:text-sky-600 dark:text-[#9BA3B0] dark:hover:text-sky-400"
                >
                  {checked ? <CheckSquare className="h-4 w-4 text-sky-600 dark:text-sky-400" /> : <Square className="h-4 w-4" />}
                </button>

                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {item.card.deck && (
                      <span className="rounded-md bg-indigo-500/15 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 dark:text-indigo-300">
                        {item.card.deck}
                      </span>
                    )}
                    {item.suspended && (
                      <span className="rounded-md bg-amber-500/20 px-2 py-0.5 text-[11px] font-bold text-amber-800 dark:text-amber-300">
                        Suspenso
                      </span>
                    )}
                    {statusBadge && (
                      <span className="rounded-md bg-slate-500/15 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-slate-600 dark:text-[#9BA3B0]">
                        {statusBadge}
                      </span>
                    )}
                    <span className="rounded-md bg-slate-500/10 px-2 py-0.5 text-[10px] font-medium tabular-nums text-slate-500 dark:text-[#8B949E]">
                      F: {charCounts.front} · V: {charCounts.back} · Tot: {charCounts.total}
                    </span>
                    {item.card.card_id && (
                      <span className="text-[10px] tabular-nums text-slate-400 dark:text-[#7D8590]">
                        cid:{item.card.card_id}
                      </span>
                    )}
                  </div>

                  <p className="mt-1 line-clamp-2 text-xs font-semibold text-slate-900 dark:text-[#F0F6FC]">
                    {previewFront}
                  </p>

                  {Array.isArray(item.card.tags) && item.card.tags.length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {item.card.tags.map((t) => (
                        <span
                          key={t}
                          className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-medium text-slate-600 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117] dark:text-[#9BA3B0]"
                        >
                          #{t}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex shrink-0 flex-col gap-1.5 sm:flex-row">
                  <button
                    type="button"
                    disabled={rowSaving}
                    onClick={() => handleQuickSuspendToggle(item, idx)}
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
                    onClick={() => openEditor(item)}
                    className={`inline-flex items-center justify-center gap-1 rounded-xl border px-2.5 py-1.5 text-[11px] font-semibold ${subtleBtn}`}
                  >
                    <Edit3 className="h-3.5 w-3.5 text-sky-500" />
                    <span>Editar</span>
                  </button>
                </div>
              </div>
            );
          })}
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
                onClick={() => executeBulkAction(pendingConfirm)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white hover:bg-sky-700 disabled:opacity-50"
              >
                {bulkSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>{bulkSaving ? "Salvando alterações..." : "Confirmar e salvar"}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal de edição individual */}
      {editingItem && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
          onClick={() => !editSaving && setEditingItem(null)}
        >
          <div
            className="flex max-h-[90dvh] w-full max-w-2xl flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3.5 dark:border-[rgba(240,246,252,0.12)]">
              <div>
                <h3 className="text-sm font-bold">Editar card na coleção</h3>
                <p className="text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                  {formatAnkiHistoryBadge(editingItem.card) || "Metadados SM-2/FSRS preservados automaticamente"}
                </p>
              </div>
              <button
                type="button"
                disabled={editSaving}
                onClick={() => setEditingItem(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-[#1F2630]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto p-5">
              {editError && (
                <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200">
                  {editError}
                </div>
              )}

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold">Baralho</label>
                  <input
                    list="anki-collection-decks-list"
                    value={editDeck}
                    onChange={(e) => setEditDeck(e.target.value)}
                    placeholder="Ex.: Cirurgia::Trauma"
                    className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold">Tags (separadas por vírgula)</label>
                  <input
                    value={editTagsInput}
                    onChange={(e) => setEditTagsInput(e.target.value)}
                    placeholder="Ex.: ATLS, Trauma_Toracico"
                    className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                  />
                  {parsedEditTags.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {parsedEditTags.map((t) => (
                        <span key={t} className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-medium text-sky-700 dark:text-sky-300">
                          {t}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold">Frente</label>
                <textarea
                  rows={3}
                  value={editFront}
                  onChange={(e) => setEditFront(e.target.value)}
                  className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold">Verso</label>
                <textarea
                  rows={5}
                  value={editBack}
                  onChange={(e) => setEditBack(e.target.value)}
                  className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium">
                  <input
                    type="checkbox"
                    checked={editSuspended}
                    onChange={(e) => setEditSuspended(e.target.checked)}
                  />
                  <span>Suspender card (remover da fila de revisão)</span>
                </label>

                <button
                  type="button"
                  onClick={() => setShowEditPreview((v) => !v)}
                  className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtn}`}
                >
                  {showEditPreview ? "Ocultar preview" : "Ver preview"}
                </button>
              </div>

              {showEditPreview && (
                <FlashcardV4Preview
                  card={{
                    ...editingItem.card,
                    frente: editFront,
                    verso: editBack,
                    tags: parsedEditTags,
                    deck: editDeck,
                  } as V4Card}
                  dark={dark}
                  showBack
                />
              )}
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3.5 dark:border-[rgba(240,246,252,0.12)]">
              <button
                type="button"
                disabled={editSaving}
                onClick={() => setEditingItem(null)}
                className={`rounded-xl border px-4 py-2 text-xs font-semibold disabled:opacity-50 ${subtleBtn}`}
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={editSaving}
                onClick={handleSaveSingleEdit}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white hover:bg-sky-700 disabled:opacity-50"
              >
                {editSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>{editSaving ? "Salvando..." : "Salvar alterações"}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
