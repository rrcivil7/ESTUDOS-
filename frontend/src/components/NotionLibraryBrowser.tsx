import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  ChevronRight,
  Clock,
  CornerDownRight,
  FileText,
  Folder,
  FolderOpen,
  Home,
  Link2,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  buildNotionTree,
  enrichNotionPages,
  formatNotionEditedTime,
  getNotionBreadcrumb,
  getVisibleNotionNodes,
  normalizeNotionId,
  type EnrichedNotionPage,
  type NotionTreeNode,
  type RecentNotionPage,
} from "../lib/notionLibrary";
import type { NotionPageSummary } from "../lib/types";

interface Props {
  pages: NotionPageSummary[];
  recentPages: RecentNotionPage[];
  formattedIds: Set<string>;
  selectedPageId?: string;
  currentFolderId?: string | null;
  onCurrentFolderChange?: (folderId: string | null) => void;
  loadingList: boolean;
  loadingPageId?: string | null;
  searchQuery: string;
  onSearchQueryChange: (q: string) => void;
  onRemoteSearch: (q: string) => void;
  onOpenPage: (pageOrId: NotionPageSummary | string) => void;
  compact?: boolean;
}

function renderPageIcon(page: EnrichedNotionPage, sizeClass = "h-9 w-9 text-base") {
  const icon = String(page.icon || "").trim();
  const isUrl = /^https?:\/\//i.test(icon);
  return (
    <div
      className={`flex shrink-0 items-center justify-center rounded-xl ${sizeClass} ${page.visual.iconBg} ${page.visual.iconText}`}
    >
      {isUrl ? (
        <img src={icon} alt="" className="h-5 w-5 rounded object-cover" />
      ) : icon ? (
        <span aria-hidden="true" className="leading-none">
          {icon}
        </span>
      ) : page.isFolder ? (
        <Folder className="h-4 w-4" />
      ) : (
        <span aria-hidden="true" className="leading-none">
          {page.visual.fallbackEmoji}
        </span>
      )}
    </div>
  );
}

function renderNestedSubtree(
  children: NotionTreeNode[],
  level: number,
  loadingPageId: string | null,
  normalizedSelectedId: string,
  onOpenPage: (pageOrId: NotionPageSummary | string) => void
) {
  const levelLabel = level === 1 ? "Sub-resumo" : "Detalhe";
  const normLoading = loadingPageId ? normalizeNotionId(loadingPageId) : "";

  return (
    <div
      className={`space-y-1 border-l-2 border-sky-200/90 pl-2.5 dark:border-sky-500/35 ${
        level > 1 ? "mt-1 ml-1.5" : "mt-1.5"
      }`}
    >
      {children.map((child) => {
        const isOpening = normLoading !== "" && normLoading === child.normalizedId;
        const isSelected = normalizedSelectedId !== "" && normalizedSelectedId === child.normalizedId;
        return (
          <div key={child.id}>
            <button
              type="button"
              disabled={Boolean(loadingPageId)}
              onClick={(e) => {
                e.stopPropagation();
                onOpenPage(child);
              }}
              className={`flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-xs transition disabled:opacity-60 ${
                isSelected
                  ? "bg-sky-50 font-semibold text-sky-900 dark:bg-sky-950/50 dark:text-sky-200"
                  : "text-slate-700 hover:bg-slate-100/90 dark:text-[#D0D7DE] dark:hover:bg-[#1F2630]"
              }`}
            >
              <CornerDownRight className="h-3 w-3 shrink-0 text-sky-500" />
              <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[9.5px] font-bold tracking-wide text-slate-600 uppercase dark:bg-[#1F2630] dark:text-[#9BA3B0]">
                {levelLabel}
              </span>
              <span className="min-w-0 flex-1 truncate font-medium">{child.title}</span>
              {isOpening ? (
                <Loader2 className="h-3 w-3 shrink-0 animate-spin text-sky-500" />
              ) : (
                <ArrowRight className="h-3 w-3 shrink-0 text-slate-300 dark:text-[#7D8590]" />
              )}
            </button>
            {child.directChildren.length > 0 &&
              renderNestedSubtree(
                child.directChildren,
                level + 1,
                loadingPageId,
                normalizedSelectedId,
                onOpenPage
              )}
          </div>
        );
      })}
    </div>
  );
}

export function NotionLibraryBrowser({
  pages,
  recentPages,
  formattedIds,
  selectedPageId = "",
  currentFolderId: controlledFolderId,
  onCurrentFolderChange,
  loadingList,
  loadingPageId = null,
  searchQuery,
  onSearchQueryChange,
  onRemoteSearch,
  onOpenPage,
  compact = false,
}: Props) {
  const [internalFolderId, setInternalFolderId] = useState<string | null>(null);
  const [expandedSummaryIds, setExpandedSummaryIds] = useState<Set<string>>(() => new Set());
  const [sortBy, setSortBy] = useState<"recent" | "title">("recent");
  const [linkPopoverOpen, setLinkPopoverOpen] = useState(false);
  const [manualInput, setManualInput] = useState("");
  const linkPopoverRef = useRef<HTMLDivElement | null>(null);
  const manualInputRef = useRef<HTMLInputElement | null>(null);

  const isControlled = controlledFolderId !== undefined;
  const rawFolderId = isControlled ? controlledFolderId : internalFolderId;

  const setFolderId = (nextId: string | null) => {
    const clean = nextId ? normalizeNotionId(nextId) : null;
    if (!isControlled) setInternalFolderId(clean);
    onCurrentFolderChange?.(clean);
  };

  useEffect(() => {
    if (!linkPopoverOpen) return;
    manualInputRef.current?.focus();
    const onDown = (e: MouseEvent) => {
      if (linkPopoverRef.current && !linkPopoverRef.current.contains(e.target as Node)) {
        setLinkPopoverOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setLinkPopoverOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [linkPopoverOpen]);

  const tree = useMemo(
    () => buildNotionTree(pages, formattedIds),
    [pages, formattedIds]
  );

  const enrichedRecents = useMemo(
    () => enrichNotionPages(recentPages, formattedIds),
    [recentPages, formattedIds]
  );

  const effectiveFolderId = useMemo(() => {
    if (!rawFolderId) return null;
    const norm = normalizeNotionId(rawFolderId);
    return tree.byId.has(norm) ? norm : null;
  }, [rawFolderId, tree]);

  const currentFolderNode = effectiveFolderId ? tree.byId.get(effectiveFolderId) || null : null;

  const breadcrumb = useMemo(
    () => getNotionBreadcrumb(tree, effectiveFolderId),
    [tree, effectiveFolderId]
  );

  const visibleNodes = useMemo(
    () =>
      getVisibleNotionNodes(tree, {
        currentFolderId: effectiveFolderId,
        query: searchQuery,
        sortBy,
      }),
    [tree, effectiveFolderId, searchQuery, sortBy]
  );

  const isSearching = Boolean(searchQuery.trim());
  const normalizedSelectedId = normalizeNotionId(selectedPageId);
  const normalizedLoadingId = loadingPageId ? normalizeNotionId(loadingPageId) : "";

  const handleSelectFolder = (folderId: string | null) => {
    if (isSearching) {
      onSearchQueryChange("");
    }
    setFolderId(folderId);
  };

  const toggleExpandSummary = (normId: string) => {
    setExpandedSummaryIds((prev) => {
      const next = new Set(prev);
      if (next.has(normId)) next.delete(normId);
      else next.add(normId);
      return next;
    });
  };

  const handleManualSubmit = () => {
    const clean = manualInput.trim();
    if (!clean) return;
    setLinkPopoverOpen(false);
    setManualInput("");
    onOpenPage(clean);
  };

  const cardSurface =
    "border-slate-200/90 bg-white text-slate-900 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]";
  const inputSurface =
    "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";
  const subtleBtn =
    "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700";

  return (
    <div className={compact ? "space-y-3" : "space-y-4"}>
      {/* Barra de Busca em todos os níveis + Colar link/ID + Pastas Reais do Notion */}
      <div className={`rounded-2xl border shadow-2xs ${compact ? "p-3" : "p-4"} ${cardSurface}`}>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[200px] flex-1">
            <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400 dark:text-[#7D8590]" />
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => onSearchQueryChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  onRemoteSearch(searchQuery);
                }
              }}
              placeholder={
                compact
                  ? "Buscar em todos os níveis..."
                  : "Buscar resumos e pastas em todos os níveis (título, sigla ou caminho)..."
              }
              aria-label="Buscar resumos no Notion"
              className={`w-full rounded-xl border py-2 pr-8 pl-9 text-sm transition ${inputSurface}`}
            />
            {searchQuery && (
              <button
                type="button"
                aria-label="Limpar busca"
                onClick={() => onSearchQueryChange("")}
                className="absolute top-2 right-2 rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:text-[#7D8590] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <button
            type="button"
            disabled={loadingList}
            onClick={() => onRemoteSearch(searchQuery)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white transition active:scale-[0.98] hover:bg-sky-700 disabled:opacity-50"
          >
            {loadingList ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RefreshCw className="h-3.5 w-3.5" />
            )}
            <span>Buscar</span>
          </button>

          {!compact && (
            <div className="relative" ref={linkPopoverRef}>
              <button
                type="button"
                aria-expanded={linkPopoverOpen}
                onClick={() => setLinkPopoverOpen((v) => !v)}
                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium transition active:scale-[0.98] ${subtleBtn}`}
              >
                <Link2 className="h-3.5 w-3.5 text-sky-500" />
                <span>Colar link/ID</span>
              </button>

              {linkPopoverOpen && (
                <div className="absolute right-0 z-30 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-2xl border border-slate-200 bg-white p-3.5 shadow-xl dark:border-[rgba(240,246,252,0.16)] dark:bg-[#161B22]">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-900 dark:text-[#F0F6FC]">
                      Abrir página por link ou ID
                    </span>
                    <button
                      type="button"
                      onClick={() => setLinkPopoverOpen(false)}
                      className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <input
                    ref={manualInputRef}
                    value={manualInput}
                    onChange={(e) => setManualInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        handleManualSubmit();
                      }
                    }}
                    placeholder="https://www.notion.so/... ou UUID"
                    className={`mb-2.5 w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setLinkPopoverOpen(false)}
                      className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium ${subtleBtn}`}
                    >
                      Cancelar
                    </button>
                    <button
                      type="button"
                      disabled={!manualInput.trim()}
                      onClick={handleManualSubmit}
                      className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-40"
                    >
                      Abrir página
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Chips das Pastas Reais do Notion (derivadas da árvore parent_id -> filhos) */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 dark:border-[rgba(240,246,252,0.08)]">
          <div className="flex flex-wrap items-center gap-1.5" role="navigation" aria-label="Pastas do Notion">
            <button
              type="button"
              onClick={() => handleSelectFolder(null)}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold transition active:scale-[0.97] ${
                effectiveFolderId === null && !isSearching
                  ? "border-slate-900 bg-slate-900 text-white dark:border-sky-500 dark:bg-sky-600 dark:text-white"
                  : "border-slate-200 bg-slate-50/80 text-slate-700 hover:bg-slate-100 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]/70 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              }`}
            >
              <Home className="h-3 w-3" />
              <span>Todas as Áreas</span>
              <span
                className={`rounded-full px-1.5 py-0.2 text-[10px] font-bold tabular-nums ${
                  effectiveFolderId === null && !isSearching
                    ? "bg-white/20 text-white"
                    : "bg-slate-200/80 text-slate-600 dark:bg-white/10 dark:text-[#9BA3B0]"
                }`}
              >
                {tree.nodes.length}
              </span>
            </button>

            {tree.folderChips.map((chip) => {
              const active = effectiveFolderId === chip.id && !isSearching;
              const isEmoji = chip.icon && !/^https?:\/\//i.test(chip.icon);
              return (
                <button
                  key={chip.id}
                  type="button"
                  onClick={() => handleSelectFolder(chip.id)}
                  title={chip.pathLabel ? `${chip.pathLabel} › ${chip.title}` : chip.title}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold transition active:scale-[0.97] ${
                    active
                      ? "border-sky-600 bg-sky-600 text-white dark:border-sky-500 dark:bg-sky-600 dark:text-white"
                      : "border-slate-200 bg-slate-50/80 text-slate-700 hover:bg-slate-100 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]/70 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                  }`}
                >
                  {isEmoji ? (
                    <span aria-hidden="true" className="text-[11px] leading-none">
                      {chip.icon}
                    </span>
                  ) : (
                    <Folder className={`h-3 w-3 ${active ? "text-white" : "text-sky-500"}`} />
                  )}
                  <span>{chip.title}</span>
                  <span
                    className={`rounded-full px-1.5 py-0.2 text-[10px] font-bold tabular-nums ${
                      active
                        ? "bg-white/20 text-white"
                        : "bg-slate-200/80 text-slate-600 dark:bg-white/10 dark:text-[#9BA3B0]"
                    }`}
                  >
                    {chip.count}
                  </span>
                </button>
              );
            })}
          </div>

          {!compact && (
            <button
              type="button"
              onClick={() => setSortBy((s) => (s === "recent" ? "title" : "recent"))}
              title={sortBy === "recent" ? "Ordenado por edição mais recente" : "Ordenado de A a Z"}
              className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1 text-[11px] font-medium transition ${subtleBtn}`}
            >
              <Clock className="h-3 w-3 text-slate-400" />
              <span>{sortBy === "recent" ? "Recentes" : "A–Z"}</span>
            </button>
          )}
        </div>

        {/* Barra de Breadcrumb Navegável */}
        {(effectiveFolderId !== null || isSearching) && (
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 dark:border-[rgba(240,246,252,0.08)]">
            <nav aria-label="Breadcrumb" className="flex min-w-0 flex-wrap items-center gap-1 text-xs">
              {isSearching ? (
                <>
                  <button
                    type="button"
                    onClick={() => onSearchQueryChange("")}
                    className="inline-flex items-center gap-1 rounded-lg px-1.5 py-0.5 font-medium text-sky-600 hover:bg-sky-50 dark:text-sky-400 dark:hover:bg-sky-950/40"
                  >
                    <Home className="h-3 w-3" />
                    <span>Voltar às pastas</span>
                  </button>
                  <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
                  <span className="font-semibold text-slate-700 dark:text-[#F0F6FC]">
                    Busca global ({visibleNodes.length} resultado{visibleNodes.length === 1 ? "" : "s"})
                  </span>
                </>
              ) : (
                breadcrumb.map((crumb, idx) => {
                  const isLast = idx === breadcrumb.length - 1;
                  return (
                    <span key={crumb.id ?? "root"} className="inline-flex items-center gap-1">
                      {idx > 0 && <ChevronRight className="h-3.5 w-3.5 text-slate-400 dark:text-[#7D8590]" />}
                      {isLast ? (
                        <span className="inline-flex items-center gap-1 rounded-lg bg-sky-500/10 px-2 py-0.5 font-bold text-sky-700 dark:bg-sky-500/20 dark:text-sky-300">
                          <FolderOpen className="h-3 w-3" />
                          <span>{crumb.title}</span>
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => handleSelectFolder(crumb.id)}
                          className="rounded-lg px-1.5 py-0.5 font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                        >
                          {crumb.title}
                        </button>
                      )}
                    </span>
                  );
                })
              )}
            </nav>

            {currentFolderNode && !isSearching && (
              <button
                type="button"
                disabled={Boolean(loadingPageId)}
                onClick={() => onOpenPage(currentFolderNode)}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition disabled:opacity-50 ${subtleBtn}`}
              >
                <FileText className="h-3 w-3 text-slate-400" />
                <span>Abrir página</span>
              </button>
            )}
          </div>
        )}
      </div>

      {/* Seção Recentes (últimas 3–4 páginas abertas salvas em localStorage) */}
      {!compact && enrichedRecents.length > 0 && !isSearching && effectiveFolderId === null && (
        <section aria-label="Páginas abertas recentemente">
          <div className="mb-2 flex items-center justify-between px-0.5">
            <h2 className="flex items-center gap-1.5 text-xs font-bold tracking-wide text-slate-500 uppercase dark:text-[#9BA3B0]">
              <Clock className="h-3.5 w-3.5 text-sky-500" />
              <span>Recentes</span>
            </h2>
            <span className="text-[11px] text-slate-400 tabular-nums dark:text-[#7D8590]">
              Acesso instantâneo
            </span>
          </div>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {enrichedRecents.map((item) => {
              const isOpening = normalizedLoadingId === item.normalizedId;
              const treeMatch = tree.byId.get(item.normalizedId);
              const contextPath = treeMatch?.pathLabel || item.resolvedParentTitle;
              return (
                <button
                  key={`recent-${item.normalizedId}`}
                  type="button"
                  disabled={Boolean(loadingPageId)}
                  onClick={() => onOpenPage(item)}
                  className="group relative flex items-center gap-2.5 overflow-hidden rounded-2xl border border-slate-200/90 bg-white p-3 text-left shadow-2xs transition active:scale-[0.98] hover:border-sky-300 hover:shadow-sm disabled:opacity-60 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:hover:border-sky-500/50"
                >
                  <div className={`absolute top-0 bottom-0 left-0 w-1 ${item.visual.accentBar}`} />
                  {renderPageIcon(item, "ml-1 h-8 w-8 text-sm")}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span
                        className="truncate text-xs font-bold text-slate-950 dark:text-[#F0F6FC]"
                        style={{ fontFamily: "var(--font-display)" }}
                      >
                        {item.title}
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                      {item.moduleBadge && (
                        <span className="shrink-0 font-semibold text-sky-600 dark:text-sky-400">
                          {item.moduleBadge}
                        </span>
                      )}
                      {contextPath && (
                        <span className="truncate">{contextPath}</span>
                      )}
                    </div>
                  </div>
                  {isOpening ? (
                    <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-sky-500" />
                  ) : (
                    <ArrowRight className="h-3.5 w-3.5 shrink-0 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-sky-500 dark:text-[#7D8590]" />
                  )}
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Estado de Loading Skeleton */}
      {loadingList && pages.length === 0 ? (
        <div
          className={
            compact
              ? "space-y-2"
              : "grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3"
          }
        >
          {[1, 2, 3, 4, 5, 6].map((k) => (
            <div
              key={k}
              className="h-28 animate-pulse rounded-2xl border border-slate-200/80 bg-white dark:border-[rgba(240,246,252,0.1)] dark:bg-[#161B22]"
            />
          ))}
        </div>
      ) : visibleNodes.length === 0 ? (
        <div className={`rounded-2xl border p-7 text-center shadow-2xs ${cardSurface}`}>
          <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-2xl bg-sky-500/12 text-sky-600 dark:bg-sky-500/20 dark:text-sky-400">
            <Search className="h-5 w-5" />
          </div>
          <h3 className="text-sm font-bold text-slate-900 dark:text-[#F0F6FC]">
            {pages.length === 0
              ? "Nenhuma página carregada ainda"
              : isSearching
                ? "Nenhum resultado encontrado nesta busca"
                : "Esta pasta não possui subitens listados"}
          </h3>
          <p className="mx-auto mt-1 max-w-md text-xs text-slate-500 dark:text-[#9BA3B0]">
            {pages.length === 0
              ? "Clique em Buscar para listar suas pastas e resumos do Notion ou use Colar link/ID para abrir uma página específica."
              : isSearching
                ? "Tente outro termo ou limpe a busca para navegar pelas pastas."
                : "Você pode abrir a página desta pasta ou voltar para o nível anterior."}
          </p>
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            {pages.length === 0 ? (
              <button
                type="button"
                onClick={() => onRemoteSearch(searchQuery)}
                className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700"
              >
                Carregar biblioteca do Notion
              </button>
            ) : (
              <>
                {currentFolderNode && !isSearching && (
                  <button
                    type="button"
                    onClick={() => onOpenPage(currentFolderNode)}
                    className={`rounded-xl border px-3.5 py-2 text-xs font-semibold ${subtleBtn}`}
                  >
                    Abrir página "{currentFolderNode.title}"
                  </button>
                )}
                {(isSearching || effectiveFolderId !== null) && (
                  <button
                    type="button"
                    onClick={() => {
                      onSearchQueryChange("");
                      setFolderId(null);
                    }}
                    className="rounded-xl bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-700"
                  >
                    Voltar para Todas as Áreas
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      ) : (
        /* Grade / Lista de Pastas e Resumos (apenas nível direto ou busca global com caminho) */
        <div
          className={
            compact
              ? "space-y-2"
              : "grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3"
          }
        >
          {visibleNodes.map((node) => {
            const isSelected = normalizedSelectedId !== "" && normalizedSelectedId === node.normalizedId;
            const isOpening = normalizedLoadingId !== "" && normalizedLoadingId === node.normalizedId;
            const isExpanded = expandedSummaryIds.has(node.normalizedId);
            const hasSubSummaries = !node.isFolder && node.directChildrenCount > 0;
            const subtitlePath = isSearching
              ? node.pathLabel
              : node.pathLabel || node.resolvedParentTitle;

            return (
              <div
                key={node.id}
                className={`group relative flex flex-col overflow-hidden rounded-2xl border text-left shadow-2xs transition ${
                  isSelected
                    ? "border-sky-500 bg-sky-50/40 ring-1 ring-sky-500/40 dark:border-sky-400 dark:bg-sky-950/25"
                    : "border-slate-200/90 bg-white hover:border-sky-300 hover:shadow-sm dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:hover:border-sky-500/50"
                }`}
              >
                <div className="flex flex-1 items-stretch">
                  <div className={`w-1.5 shrink-0 ${node.isFolder ? "bg-sky-500" : node.visual.accentBar}`} />

                  <div className={`flex min-w-0 flex-1 flex-col justify-between gap-2.5 ${compact ? "p-3" : "p-4"}`}>
                    {/* Área principal clicável: Pasta entra na pasta; Resumo abre a página */}
                    <button
                      type="button"
                      disabled={Boolean(loadingPageId)}
                      onClick={() => {
                        if (node.isFolder) {
                          handleSelectFolder(node.normalizedId);
                        } else {
                          onOpenPage(node);
                        }
                      }}
                      className="flex w-full items-start gap-2.5 text-left disabled:opacity-65"
                    >
                      {renderPageIcon(node, compact ? "h-8 w-8 text-sm" : "h-9 w-9 text-base")}

                      <div className="min-w-0 flex-1">
                        <h3
                          className={`line-clamp-2 leading-snug font-bold tracking-tight text-slate-950 dark:text-[#F0F6FC] ${
                            compact ? "text-xs" : "text-[14.5px]"
                          }`}
                          style={{ fontFamily: "var(--font-display)" }}
                        >
                          {node.title}
                        </h3>

                        {(subtitlePath || node.isDuplicateTitle || node.isFolder) && (
                          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                            {node.isFolder && (
                              <span className="inline-flex items-center gap-1 rounded bg-sky-500/10 px-1.5 py-0.2 text-[10px] font-semibold text-sky-700 dark:bg-sky-500/20 dark:text-sky-300">
                                <Folder className="h-2.5 w-2.5" />
                                Pasta · {node.directChildrenCount}
                              </span>
                            )}
                            {subtitlePath && <span className="truncate">{subtitlePath}</span>}
                            {node.isDuplicateTitle && (
                              <span
                                className="rounded bg-amber-500/12 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-amber-800 dark:bg-amber-500/20 dark:text-amber-300"
                                title={`ID curto para diferenciar duplicatas: ${node.id}`}
                              >
                                #{node.shortId}
                              </span>
                            )}
                          </div>
                        )}
                      </div>

                      <div className="shrink-0 pt-0.5">
                        {isOpening ? (
                          <Loader2 className="h-4 w-4 animate-spin text-sky-500" />
                        ) : node.isFolder ? (
                          <ChevronRight className="h-4 w-4 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-sky-500 dark:text-[#7D8590]" />
                        ) : (
                          <ArrowRight className="h-4 w-4 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-sky-500 dark:text-[#7D8590]" />
                        )}
                      </div>
                    </button>

                    {/* Badges e ações inferiores */}
                    <div className="flex flex-wrap items-center justify-between gap-1.5 pt-0.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {node.isFolder ? (
                          <button
                            type="button"
                            disabled={Boolean(loadingPageId)}
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenPage(node);
                            }}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10.5px] font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 disabled:opacity-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                          >
                            <FileText className="h-2.5 w-2.5" />
                            <span>Abrir página</span>
                          </button>
                        ) : (
                          <>
                            {node.moduleBadge && (
                              <span
                                className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10.5px] font-bold tracking-tight ${node.visual.badgeClass}`}
                              >
                                {node.moduleBadge}
                              </span>
                            )}

                            {hasSubSummaries && (
                              <button
                                type="button"
                                aria-expanded={isExpanded}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggleExpandSummary(node.normalizedId);
                                }}
                                className="inline-flex items-center gap-1 rounded-full border border-sky-300/80 bg-sky-50 px-2 py-0.5 text-[10.5px] font-bold text-sky-700 transition hover:bg-sky-100 dark:border-sky-500/40 dark:bg-sky-500/15 dark:text-sky-300 dark:hover:bg-sky-500/25"
                              >
                                <span>
                                  ↳ {node.directChildrenCount} sub-resumo{node.directChildrenCount === 1 ? "" : "s"}
                                </span>
                                {isExpanded ? (
                                  <ChevronDown className="h-3 w-3" />
                                ) : (
                                  <ChevronRight className="h-3 w-3" />
                                )}
                              </button>
                            )}

                            {node.isFormatted && (
                              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300/80 bg-emerald-50 px-2 py-0.5 text-[10.5px] font-bold text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300">
                                <Sparkles className="h-2.5 w-2.5" />
                                Formatada
                              </span>
                            )}
                          </>
                        )}
                      </div>

                      <span className="text-[11px] font-medium text-slate-400 tabular-nums dark:text-[#7D8590]">
                        {formatNotionEditedTime(node.last_edited_time)}
                      </span>
                    </div>

                    {/* Hierarquia expansível de sub-resumos: Principal -> Sub-resumo -> Detalhe */}
                    {hasSubSummaries && isExpanded && (
                      <div className="mt-1 rounded-xl border border-slate-200/80 bg-slate-50/75 p-2.5 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/75">
                        <div className="mb-1.5 flex items-center justify-between gap-2">
                          <button
                            type="button"
                            disabled={Boolean(loadingPageId)}
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenPage(node);
                            }}
                            className="inline-flex min-w-0 flex-1 items-center gap-1.5 rounded-lg px-1.5 py-1 text-left text-xs font-bold text-slate-900 hover:bg-white dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                          >
                            <span className="shrink-0 rounded bg-sky-600 px-1.5 py-0.5 text-[9.5px] font-bold text-white uppercase">
                              Principal
                            </span>
                            <span className="truncate">{node.title}</span>
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleSelectFolder(node.normalizedId);
                            }}
                            className="shrink-0 rounded-lg px-2 py-1 text-[10.5px] font-semibold text-sky-600 hover:bg-sky-50 dark:text-sky-400 dark:hover:bg-sky-950/40"
                          >
                            Entrar ›
                          </button>
                        </div>

                        {renderNestedSubtree(
                          node.directChildren,
                          1,
                          loadingPageId,
                          normalizedSelectedId,
                          onOpenPage
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
