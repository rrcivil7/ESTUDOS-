import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronRight,
  FileText,
  Folder,
  Link2,
  Loader2,
  Pin,
  PinOff,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { normalizeNotionId } from "../lib/notionLibrary";

export const PINNED_HOME_KEY = "estudos_v2_notion_pinned_home";

export interface BreadcrumbNode {
  id: string;
  title: string;
}

export interface NotionChildItem {
  id: string;
  title: string;
  icon?: string | null;
}

export interface NotionTreeState {
  id: string;
  title: string;
  icon?: string | null;
  has_content: boolean;
  children: NotionChildItem[];
}

export function readPinnedHome(
  storage: Pick<Storage, "getItem"> | null | undefined = globalThis.localStorage,
): BreadcrumbNode | null {
  try {
    const raw = storage?.getItem(PINNED_HOME_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed.id === "string" && parsed.id.trim()) {
      return { id: parsed.id.trim(), title: String(parsed.title || "Início").trim() || "Início" };
    }
  } catch {
    // ignora storage indisponivel
  }
  return null;
}

export function savePinnedHome(
  node: BreadcrumbNode,
  storage: Pick<Storage, "setItem"> | null | undefined = globalThis.localStorage,
): void {
  try {
    storage?.setItem(PINNED_HOME_KEY, JSON.stringify({ id: node.id, title: node.title }));
  } catch {
    // ignora
  }
}

export function clearPinnedHome(
  storage: Pick<Storage, "removeItem"> | null | undefined = globalThis.localStorage,
): void {
  try {
    storage?.removeItem(PINNED_HOME_KEY);
  } catch {
    // ignora
  }
}

export function updateBreadcrumbTrail(trail: BreadcrumbNode[], next: BreadcrumbNode): BreadcrumbNode[] {
  if (!next.id) {
    return [{ id: "", title: "Início" }];
  }
  const normNext = normalizeNotionId(next.id);
  const existingIdx = trail.findIndex((item) => item.id && normalizeNotionId(item.id) === normNext);
  if (existingIdx >= 0) {
    return trail.slice(0, existingIdx + 1);
  }
  const base = trail.length > 0 ? trail : [{ id: "", title: "Início" }];
  return [...base, next];
}

function PageIcon({ icon, isRoot }: { icon?: string | null; isRoot?: boolean }) {
  const clean = String(icon || "").trim();
  if (clean && /^https?:\/\//i.test(clean)) {
    return <img src={clean} alt="" className="h-4 w-4 shrink-0 rounded-xs object-cover" />;
  }
  if (clean) {
    return (
      <span aria-hidden="true" className="inline-flex h-4 w-4 shrink-0 items-center justify-center text-sm leading-none">
        {clean}
      </span>
    );
  }
  if (isRoot) {
    return <Folder className="h-4 w-4 shrink-0 text-slate-400 dark:text-[#7D8590]" />;
  }
  return <FileText className="h-4 w-4 shrink-0 text-slate-400 dark:text-[#7D8590]" />;
}

interface Props {
  selectedPageId?: string;
  loadingPageId?: string | null;
  busy?: boolean;
  compact?: boolean;
  onOpenPage: (pageId: string) => void | Promise<void>;
  onError: (message: string) => void;
}

export function NotionLibraryBrowser({
  selectedPageId = "",
  loadingPageId = null,
  busy = false,
  compact = false,
  onOpenPage,
  onError,
}: Props) {
  const [loading, setLoading] = useState(false);
  const [tree, setTree] = useState<NotionTreeState | null>(null);
  const [trail, setTrail] = useState<BreadcrumbNode[]>([{ id: "", title: "Início" }]);
  const [pinned, setPinned] = useState<BreadcrumbNode | null>(() => readPinnedHome());

  const [searchQ, setSearchQ] = useState("");
  const [searchResults, setSearchResults] = useState<NotionChildItem[] | null>(null);
  const [showUrlInput, setShowUrlInput] = useState(false);
  const [manualInput, setManualInput] = useState("");

  const mountedRef = useRef(true);

  const [loadError, setLoadError] = useState("");
  const loadFolder = useCallback(
    async (
      pageId?: string,
      opts?: { refresh?: boolean; workspace?: boolean; resetTrailTo?: BreadcrumbNode[] },
    ) => {
      setLoading(true);
      setLoadError("");
      try {
        const res = await api.notionChildren(pageId, {
          refresh: opts?.refresh,
          workspace: opts?.workspace,
        });
        if (!mountedRef.current) return;
        setTree(res);
        setSearchResults(null);
        if (opts?.resetTrailTo) {
          setTrail(opts.resetTrailTo);
        } else if (!res.id) {
          setTrail([{ id: "", title: "Início" }]);
        } else {
          setTrail((prev) => updateBreadcrumbTrail(prev, { id: res.id, title: res.title }));
        }
      } catch (e) {
        if (mountedRef.current) {
          const msg = (e as Error).message;
          setLoadError(msg);
          onError(msg);
        }
      } finally {
        if (mountedRef.current) setLoading(false);
      }
    },
    [onError],
  );

  useEffect(() => {
    mountedRef.current = true;
    const savedPin = readPinnedHome();
    if (savedPin) {
      void loadFolder(savedPin.id, {
        resetTrailTo: [
          { id: "", title: "Início" },
          { id: savedPin.id, title: savedPin.title },
        ],
      });
    } else {
      void loadFolder(undefined);
    }
    return () => {
      mountedRef.current = false;
    };
  }, [loadFolder]);

  const handleItemTap = async (item: NotionChildItem) => {
    if (loading || busy || loadingPageId) return;
    setLoading(true);
    try {
      const next = await api.notionChildren(item.id);
      if (!mountedRef.current) return;
      if (next.children.length > 0) {
        setTree(next);
        setSearchResults(null);
        setTrail((prev) => updateBreadcrumbTrail(prev, { id: next.id, title: next.title }));
      } else {
        await onOpenPage(item.id);
      }
    } catch (e) {
      if (mountedRef.current) onError((e as Error).message);
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  };

  const handleSearch = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const q = searchQ.trim();
    if (!q) {
      setSearchResults(null);
      return;
    }
    setLoading(true);
    try {
      const r = await api.notionSearch(q, 50);
      if (!mountedRef.current) return;
      setSearchResults(
        r.pages.map((p) => ({
          id: p.id,
          title: p.title,
          icon: p.icon ?? null,
        })),
      );
    } catch (err) {
      if (mountedRef.current) onError((err as Error).message);
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  };

  const togglePinCurrent = () => {
    if (!tree?.id) return;
    if (pinned && normalizeNotionId(pinned.id) === normalizeNotionId(tree.id)) {
      clearPinnedHome();
      setPinned(null);
    } else {
      const nextPin = { id: tree.id, title: tree.title };
      savePinnedHome(nextPin);
      setPinned(nextPin);
    }
  };

  const isPinnedHere = Boolean(
    tree?.id && pinned && normalizeNotionId(pinned.id) === normalizeNotionId(tree.id),
  );
  const itemsToRender = searchResults ?? tree?.children ?? [];
  const normSelected = selectedPageId ? normalizeNotionId(selectedPageId) : "";
  const normLoadingPage = loadingPageId ? normalizeNotionId(loadingPageId) : "";

  return (
    <div className="rounded-xl border border-slate-200/90 bg-white text-slate-900 shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]">
      {/* Barra superior: busca textual + URL/ID + atualizar */}
      <div className={`flex flex-wrap items-center gap-2 border-b border-slate-100 dark:border-[rgba(240,246,252,0.08)] ${compact ? "px-3 py-2" : "px-3.5 py-2.5"}`}>
        <form onSubmit={(e) => void handleSearch(e)} className="relative min-w-[160px] flex-1">
          <Search className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-slate-400 dark:text-[#7D8590]" />
          <input
            className="w-full rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 pr-7 pl-8 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:bg-white focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400"
            value={searchQ}
            onChange={(e) => {
              const val = e.target.value;
              setSearchQ(val);
              if (!val.trim()) setSearchResults(null);
            }}
            placeholder="Buscar no Notion..."
          />
          {searchQ && (
            <button
              type="button"
              onClick={() => {
                setSearchQ("");
                setSearchResults(null);
              }}
              aria-label="Limpar busca"
              className="absolute top-2 right-2 rounded p-0.5 text-slate-400 hover:text-slate-700 dark:text-[#7D8590] dark:hover:text-[#F0F6FC]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </form>

        {!compact && (
          <button
            type="button"
            onClick={() => setShowUrlInput((v) => !v)}
            title="Abrir por URL ou ID"
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
              showUrlInput
                ? "border-slate-900 bg-slate-900 text-white dark:border-sky-500 dark:bg-sky-600"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#D0D7DE] dark:hover:bg-slate-700"
            }`}
          >
            <Link2 className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">URL / ID</span>
          </button>
        )}

        <button
          type="button"
          disabled={loading}
          onClick={() => {
            if (searchResults !== null && searchQ.trim()) {
              void handleSearch();
            } else {
              void loadFolder(tree?.id || undefined, { refresh: true, workspace: !tree?.id });
            }
          }}
          title="Atualizar lista"
          className="inline-flex items-center justify-center rounded-lg border border-slate-200 bg-white p-1.5 text-slate-600 hover:bg-slate-50 disabled:opacity-40 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#D0D7DE] dark:hover:bg-slate-700"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
        </button>
      </div>

      {showUrlInput && !compact && (
        <div className="flex flex-wrap gap-2 border-b border-slate-100 bg-slate-50/60 px-3.5 py-2.5 dark:border-[rgba(240,246,252,0.08)] dark:bg-[#0D1117]/60">
          <input
            className="min-w-[200px] flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC]"
            value={manualInput}
            onChange={(e) => setManualInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && manualInput.trim()) {
                const target = manualInput.trim();
                setManualInput("");
                setShowUrlInput(false);
                void onOpenPage(target);
              }
            }}
            placeholder="Cole URL ou ID da página do Notion"
          />
          <button
            type="button"
            disabled={busy || !manualInput.trim()}
            onClick={() => {
              const target = manualInput.trim();
              setManualInput("");
              setShowUrlInput(false);
              void onOpenPage(target);
            }}
            className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-40 dark:bg-sky-600 dark:hover:bg-sky-500"
          >
            Abrir
          </button>
        </div>
      )}

      {/* Breadcrumb + Pin + Ler/Editar este resumo */}
      {searchResults === null ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3.5 py-2 dark:border-[rgba(240,246,252,0.08)]">
          <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs">
            {trail.map((crumb, idx) => {
              const isLast = idx === trail.length - 1;
              return (
                <span key={`${crumb.id || "root"}-${idx}`} className="inline-flex items-center gap-1">
                  {idx > 0 && <ChevronRight className="h-3.5 w-3.5 text-slate-300 dark:text-[#7D8590]" />}
                  <button
                    type="button"
                    disabled={loading || isLast}
                    onClick={() => {
                      if (!crumb.id) {
                        void loadFolder(undefined, { workspace: true, resetTrailTo: [{ id: "", title: "Início" }] });
                      } else {
                        void loadFolder(crumb.id, { resetTrailTo: trail.slice(0, idx + 1) });
                      }
                    }}
                    className={`rounded px-1.5 py-0.5 transition ${
                      isLast
                        ? "font-semibold text-slate-900 dark:text-[#F0F6FC]"
                        : "text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                    }`}
                  >
                    {crumb.title}
                  </button>
                </span>
              );
            })}
          </nav>

          <div className="flex items-center gap-1.5">
            {tree?.id && tree.has_content && (
              <button
                type="button"
                disabled={busy || loading}
                onClick={() => void onOpenPage(tree.id)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-40 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#D0D7DE] dark:hover:bg-slate-700"
              >
                <FileText className="h-3.5 w-3.5 text-slate-500 dark:text-[#9BA3B0]" />
                <span>Ler/Editar este resumo</span>
              </button>
            )}
            {tree?.id && (
              <button
                type="button"
                onClick={togglePinCurrent}
                title={isPinnedHere ? "Remover página inicial fixada" : "Fixar como página inicial"}
                className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs font-medium transition ${
                  isPinnedHere
                    ? "border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-300"
                    : "border-slate-200 bg-white text-slate-500 hover:bg-slate-50 hover:text-slate-800 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                {isPinnedHere ? <PinOff className="h-3.5 w-3.5" /> : <Pin className="h-3.5 w-3.5" />}
                <span className="hidden sm:inline">{isPinnedHere ? "Fixada" : "Fixar início"}</span>
              </button>
            )}
          </div>
        </div>
      ) : (
        <div className="flex items-center justify-between border-b border-slate-100 px-3.5 py-2 text-xs text-slate-500 dark:border-[rgba(240,246,252,0.08)] dark:text-[#9BA3B0]">
          <span>
            Resultados para <strong className="text-slate-800 dark:text-[#F0F6FC]">“{searchQ.trim()}”</strong> ({itemsToRender.length})
          </span>
          <button
            type="button"
            onClick={() => {
              setSearchQ("");
              setSearchResults(null);
            }}
            className="font-medium text-sky-700 hover:text-sky-800 dark:text-sky-400"
          >
            Voltar à pasta
          </button>
        </div>
      )}

      {/* Lista vertical limpa e compacta estilo Notion */}
      {loading && itemsToRender.length === 0 ? (
        <div className="px-4 py-6 text-center text-xs text-slate-400 dark:text-[#7D8590]">
          Carregando páginas do Notion...
        </div>
      ) : itemsToRender.length === 0 ? (
        loadError ? (
          <div className="flex flex-col items-center gap-2 px-4 py-6 text-center text-xs text-rose-700 dark:text-rose-300">
            <p className="font-medium">Não foi possível carregar as páginas do Notion.</p>
            <button
              type="button"
              onClick={() => void loadFolder(tree?.id || undefined, { refresh: true })}
              className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-50 dark:border-rose-500/40 dark:bg-rose-950/60 dark:text-rose-200 dark:hover:bg-rose-900/60"
            >
              Tentar novamente
            </button>
          </div>
        ) : (
          <div className="px-4 py-6 text-center text-xs text-slate-400 dark:text-[#7D8590]">
            {searchResults !== null ? "Nenhuma página encontrada." : "Nenhuma subpágina nesta pasta."}
          </div>
        )
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-[rgba(240,246,252,0.08)]">
          {itemsToRender.map((item) => {
            const normItem = normalizeNotionId(item.id);
            const isSelected = Boolean(normSelected && normItem === normSelected);
            const isOpening = Boolean(normLoadingPage && normItem === normLoadingPage);
            return (
              <li key={item.id}>
                <button
                  type="button"
                  disabled={loading || busy || Boolean(loadingPageId)}
                  onClick={() => void handleItemTap(item)}
                  className={`flex w-full items-center justify-between gap-3 py-2.5 px-3.5 text-left transition active:bg-slate-100 disabled:opacity-50 dark:active:bg-[#1F2630] ${
                    isSelected
                      ? "bg-sky-50/70 text-sky-900 dark:bg-sky-950/40 dark:text-sky-200"
                      : "hover:bg-slate-50 dark:hover:bg-[#1F2630]/60"
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2.5">
                    <PageIcon icon={item.icon} isRoot={!tree?.id} />
                    <span className="truncate font-['Plus_Jakarta_Sans','Lexend',inherit] text-sm font-medium">
                      {item.title}
                    </span>
                  </span>
                  {isOpening ? (
                    <Loader2 className="h-4 w-4 shrink-0 animate-spin text-sky-500" />
                  ) : (
                    <ChevronRight className="h-4 w-4 shrink-0 text-slate-300 dark:text-[#7D8590]" />
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
