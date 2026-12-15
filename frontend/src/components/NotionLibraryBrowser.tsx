import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Clock,
  Folder,
  FolderOpen,
  Link2,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  buildSpecialtyChips,
  enrichNotionPages,
  filterAndSortNotionPages,
  formatNotionEditedTime,
  normalizeNotionId,
  type EnrichedNotionPage,
  type NotionSpecialtyId,
  type RecentNotionPage,
} from "../lib/notionLibrary";
import type { NotionPageSummary } from "../lib/types";

interface Props {
  pages: NotionPageSummary[];
  recentPages: RecentNotionPage[];
  formattedIds: Set<string>;
  selectedPageId?: string;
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

export function NotionLibraryBrowser({
  pages,
  recentPages,
  formattedIds,
  selectedPageId = "",
  loadingList,
  loadingPageId = null,
  searchQuery,
  onSearchQueryChange,
  onRemoteSearch,
  onOpenPage,
  compact = false,
}: Props) {
  const [selectedSpecialty, setSelectedSpecialty] = useState<"Todas" | NotionSpecialtyId>("Todas");
  const [showFolders, setShowFolders] = useState(false);
  const [sortBy, setSortBy] = useState<"recent" | "title">("recent");
  const [linkPopoverOpen, setLinkPopoverOpen] = useState(false);
  const [manualInput, setManualInput] = useState("");
  const linkPopoverRef = useRef<HTMLDivElement | null>(null);
  const manualInputRef = useRef<HTMLInputElement | null>(null);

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

  const enrichedPages = useMemo(
    () => enrichNotionPages(pages, formattedIds),
    [pages, formattedIds]
  );

  const enrichedRecents = useMemo(
    () => enrichNotionPages(recentPages, formattedIds),
    [recentPages, formattedIds]
  );

  const chips = useMemo(
    () => buildSpecialtyChips(enrichedPages, showFolders),
    [enrichedPages, showFolders]
  );

  const activeChipExists = chips.some((c) => c.id === selectedSpecialty);
  const effectiveSpecialty = activeChipExists ? selectedSpecialty : "Todas";

  const filteredPages = useMemo(
    () =>
      filterAndSortNotionPages(enrichedPages, {
        query: searchQuery,
        specialty: effectiveSpecialty,
        showFolders,
        sortBy,
      }),
    [enrichedPages, searchQuery, effectiveSpecialty, showFolders, sortBy]
  );

  const folderCount = useMemo(
    () => enrichedPages.filter((p) => p.isFolder).length,
    [enrichedPages]
  );

  const normalizedSelectedId = normalizeNotionId(selectedPageId);
  const normalizedLoadingId = loadingPageId ? normalizeNotionId(loadingPageId) : "";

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
      {/* Barra de Busca Inteligente + Colar link/ID em popover recolhido */}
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
                  ? "Filtrar ou Enter para buscar..."
                  : "Filtrar por título, sigla (CAR 3, GAS 2) ou especialidade..."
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

        {/* Chips de Especialidade + Toggle Somente Resumos vs Mostrar Pastas */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 dark:border-[rgba(240,246,252,0.08)]">
          <div className="flex flex-wrap items-center gap-1.5">
            {chips.map((chip) => {
              const active = effectiveSpecialty === chip.id;
              return (
                <button
                  key={chip.id}
                  type="button"
                  onClick={() => setSelectedSpecialty(chip.id)}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold transition active:scale-[0.97] ${
                    active
                      ? chip.chipActive
                      : "border-slate-200 bg-slate-50/80 text-slate-700 hover:bg-slate-100 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]/70 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                  }`}
                >
                  <span
                    className={`h-2 w-2 rounded-full ${active ? "bg-white/90" : chip.dotColor}`}
                  />
                  <span>{chip.label}</span>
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

          <div className="flex items-center gap-1.5">
            <div
              className="inline-flex rounded-xl border border-slate-200 bg-slate-50 p-0.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]"
              role="group"
              aria-label="Filtro de pastas"
            >
              <button
                type="button"
                onClick={() => setShowFolders(false)}
                className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                  !showFolders
                    ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                    : "text-slate-500 hover:text-slate-800 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                Somente Resumos
              </button>
              <button
                type="button"
                onClick={() => setShowFolders(true)}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                  showFolders
                    ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                    : "text-slate-500 hover:text-slate-800 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <FolderOpen className="h-3 w-3" />
                <span>Mostrar Pastas</span>
                {folderCount > 0 && (
                  <span className="tabular-nums opacity-70">({folderCount})</span>
                )}
              </button>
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
        </div>
      </div>

      {/* Seção Recentes (últimas 3–4 páginas abertas salvas em localStorage) */}
      {!compact && enrichedRecents.length > 0 && !searchQuery.trim() && effectiveSpecialty === "Todas" && (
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
                      {item.moduleBadge ? (
                        <span className="font-semibold text-sky-600 dark:text-sky-400">
                          {item.moduleBadge}
                        </span>
                      ) : (
                        <span>{item.visual.label}</span>
                      )}
                      {item.resolvedParentTitle && (
                        <>
                          <span>·</span>
                          <span className="truncate">{item.resolvedParentTitle}</span>
                        </>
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
      ) : filteredPages.length === 0 ? (
        <div className={`rounded-2xl border p-7 text-center shadow-2xs ${cardSurface}`}>
          <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-2xl bg-sky-500/12 text-sky-600 dark:bg-sky-500/20 dark:text-sky-400">
            <Search className="h-5 w-5" />
          </div>
          <h3 className="text-sm font-bold text-slate-900 dark:text-[#F0F6FC]">
            {pages.length === 0
              ? "Nenhuma página carregada ainda"
              : "Nenhum resumo encontrado com esses filtros"}
          </h3>
          <p className="mx-auto mt-1 max-w-md text-xs text-slate-500 dark:text-[#9BA3B0]">
            {pages.length === 0
              ? "Clique em Buscar para listar seus resumos do Notion ou use Colar link/ID para abrir uma página específica."
              : "Tente limpar a busca, trocar a especialidade ou ativar Mostrar Pastas."}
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
                {!showFolders && folderCount > 0 && (
                  <button
                    type="button"
                    onClick={() => setShowFolders(true)}
                    className={`rounded-xl border px-3.5 py-2 text-xs font-semibold ${subtleBtn}`}
                  >
                    Mostrar Pastas ({folderCount})
                  </button>
                )}
                {(searchQuery || effectiveSpecialty !== "Todas") && (
                  <button
                    type="button"
                    onClick={() => {
                      onSearchQueryChange("");
                      setSelectedSpecialty("Todas");
                    }}
                    className="rounded-xl bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-700"
                  >
                    Limpar filtros
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      ) : (
        /* Grade / Lista de Cards Clicáveis */
        <div
          className={
            compact
              ? "space-y-2"
              : "grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3"
          }
        >
          {filteredPages.map((page) => {
            const isSelected = normalizedSelectedId !== "" && normalizedSelectedId === page.normalizedId;
            const isOpening = normalizedLoadingId !== "" && normalizedLoadingId === page.normalizedId;
            return (
              <button
                key={page.id}
                type="button"
                disabled={Boolean(loadingPageId)}
                onClick={() => onOpenPage(page)}
                className={`group relative flex w-full items-stretch overflow-hidden rounded-2xl border text-left shadow-2xs transition active:scale-[0.985] disabled:opacity-65 ${
                  isSelected
                    ? "border-sky-500 bg-sky-50/40 ring-1 ring-sky-500/40 dark:border-sky-400 dark:bg-sky-950/25"
                    : "border-slate-200/90 bg-white hover:border-sky-300 hover:shadow-sm dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:hover:border-sky-500/50"
                }`}
              >
                <div className={`w-1.5 shrink-0 ${page.visual.accentBar}`} />

                <div className={`flex min-w-0 flex-1 flex-col justify-between gap-2.5 ${compact ? "p-3" : "p-4"}`}>
                  <div className="flex items-start gap-2.5">
                    {renderPageIcon(page, compact ? "h-8 w-8 text-sm" : "h-9 w-9 text-base")}

                    <div className="min-w-0 flex-1">
                      <h3
                        className={`line-clamp-2 leading-snug font-bold tracking-tight text-slate-950 dark:text-[#F0F6FC] ${
                          compact ? "text-xs" : "text-[14.5px]"
                        }`}
                        style={{ fontFamily: "var(--font-display)" }}
                      >
                        {page.title}
                      </h3>

                      {/* Contexto da página-pai e ID curto quando houver títulos repetidos */}
                      {(page.resolvedParentTitle || page.isDuplicateTitle || page.isFolder) && (
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                          {page.isFolder && (
                            <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-1.5 py-0.2 text-[10px] font-semibold text-slate-600 dark:bg-[#1F2630] dark:text-[#9BA3B0]">
                              <Folder className="h-2.5 w-2.5" />
                              Pasta
                            </span>
                          )}
                          {page.resolvedParentTitle && (
                            <span className="truncate">{page.resolvedParentTitle}</span>
                          )}
                          {page.isDuplicateTitle && (
                            <span
                              className="rounded bg-amber-500/12 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-amber-800 dark:bg-amber-500/20 dark:text-amber-300"
                              title={`ID curto para diferenciar duplicatas: ${page.id}`}
                            >
                              #{page.shortId}
                            </span>
                          )}
                        </div>
                      )}
                    </div>

                    <div className="shrink-0 pt-0.5">
                      {isOpening ? (
                        <Loader2 className="h-4 w-4 animate-spin text-sky-500" />
                      ) : (
                        <ArrowRight className="h-4 w-4 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-sky-500 dark:text-[#7D8590]" />
                      )}
                    </div>
                  </div>

                  {/* Badges inferiores: Especialidade / Sigla, Formatada e Data/Hora tabular-nums */}
                  <div className="flex flex-wrap items-center justify-between gap-1.5 pt-0.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {page.moduleBadge ? (
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10.5px] font-bold tracking-tight ${page.visual.badgeClass}`}
                        >
                          {page.moduleBadge}
                        </span>
                      ) : (
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${page.visual.badgeClass}`}
                        >
                          <span className={`h-1.5 w-1.5 rounded-full ${page.visual.dotColor}`} />
                          {page.visual.label}
                        </span>
                      )}

                      {page.isFormatted && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300/80 bg-emerald-50 px-2 py-0.5 text-[10.5px] font-bold text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300">
                          <Sparkles className="h-2.5 w-2.5" />
                          Formatada
                        </span>
                      )}
                    </div>

                    <span className="text-[11px] font-medium text-slate-400 tabular-nums dark:text-[#7D8590]">
                      {formatNotionEditedTime(page.last_edited_time)}
                    </span>
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
