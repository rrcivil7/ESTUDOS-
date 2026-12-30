import { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Image as ImageIcon,
  ImageOff,
  Loader2,
  Maximize2,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import { api, type MedicalImageItem } from "../lib/api";
import {
  FOCUS_CHIPS,
  PLACEMENT_OPTIONS,
  SOURCE_OPTIONS,
  formatCleanSource,
  formatProviderBadge,
  isDerivedFromAutoQuery,
  isFocusChipActive,
  normalizeVisualSuggestions,
  stripFocusTokens,
  toggleFocusChip,
  type FocusChip,
  type ImageSearchLang,
  type ImageSearchSource,
  type VisualSuggestionChip,
} from "../lib/medicalImageSearch";

interface Props {
  open: boolean;
  frente: string;
  verso: string;
  onClose: () => void;
  onApplied: (next: { frente: string; verso: string; image_url: string; placed_by: string }) => Promise<void> | void;
}

type SelectedImage = MedicalImageItem & { customCaption: string };

export function MedicalImageModal({ open, frente, verso, onClose, onApplied }: Props) {
  const [query, setQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [lastAutoQuery, setLastAutoQuery] = useState("");
  const [suggestions, setSuggestions] = useState<VisualSuggestionChip[]>([]);
  const [results, setResults] = useState<MedicalImageItem[]>([]);
  const [selectedList, setSelectedList] = useState<SelectedImage[]>([]);
  const [placement, setPlacement] = useState<string>("back_bottom");
  const [instruction, setInstruction] = useState("");
  const [lang, setLang] = useState<ImageSearchLang>("pt-br");
  const [source, setSource] = useState<ImageSearchSource>("auto");
  const [providerUsed, setProviderUsed] = useState("");
  const [googleConfigured, setGoogleConfigured] = useState<boolean | null>(null);
  const [searching, setSearching] = useState(false);
  const [applying, setApplying] = useState(false);
  const [applyProgress, setApplyProgress] = useState("");
  const [err, setErr] = useState("");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [captionsOpen, setCaptionsOpen] = useState(false);
  const [previewItem, setPreviewItem] = useState<MedicalImageItem | null>(null);

  const reqSeqRef = useRef(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  async function runSearch(
    customQuery?: string,
    opts?: { lang?: ImageSearchLang; source?: ImageSearchSource; replaceSuggestions?: boolean }
  ) {
    const seq = ++reqSeqRef.current;
    setSearching(true);
    setErr("");
    try {
      const nextLang = opts?.lang ?? lang;
      const nextSource = opts?.source ?? source;
      const q = customQuery !== undefined ? customQuery : query;
      const trimmed = q.trim();
      const res = await api.searchMedicalImages({
        frente,
        verso,
        query: trimmed,
        limit: 24,
        lang: nextLang,
        source: nextSource,
      });
      if (seq !== reqSeqRef.current) return;
      setResults(res.results || []);
      setProviderUsed(res.provider_used || "");
      if (typeof res.google_configured === "boolean") {
        setGoogleConfigured(res.google_configured);
      }
      const effectiveQ = (trimmed || res.query_used || "").trim();
      setAppliedQuery(effectiveQ);
      if (!trimmed && res.query_used) {
        setQuery(res.query_used);
        setLastAutoQuery(res.query_used);
      }
      const nextSuggs = normalizeVisualSuggestions(res.suggestions, res.queries, 4);
      if (nextSuggs.length > 0) {
        setSuggestions((prev) =>
          opts?.replaceSuggestions || prev.length === 0 || !trimmed ? nextSuggs : prev
        );
      }
    } catch (e) {
      if (seq !== reqSeqRef.current) return;
      setErr((e as Error).message || "Erro ao buscar imagens médicas.");
    } finally {
      if (seq === reqSeqRef.current) setSearching(false);
    }
  }

  useEffect(() => {
    if (!open) return;
    reqSeqRef.current += 1;
    setQuery("");
    setAppliedQuery("");
    setLastAutoQuery("");
    setSuggestions([]);
    setResults([]);
    setSelectedList([]);
    setPlacement("back_bottom");
    setInstruction("");
    setLang("pt-br");
    setSource("auto");
    setProviderUsed("");
    setGoogleConfigured(null);
    setApplyProgress("");
    setErr("");
    setFiltersOpen(false);
    setCaptionsOpen(false);
    setPreviewItem(null);
    void runSearch("", { lang: "pt-br", source: "auto", replaceSuggestions: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (previewItem) {
        setPreviewItem(null);
      } else {
        onClose();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, previewItem, onClose]);

  const activeSuggestion = useMemo(() => {
    const base = stripFocusTokens(appliedQuery || query).toLowerCase();
    if (!base) return null;
    return suggestions.find((s) => stripFocusTokens(s.query).toLowerCase() === base) ?? null;
  }, [suggestions, appliedQuery, query]);

  if (!open) return null;

  const providerBadge = formatProviderBadge(providerUsed, source);
  const externalGoogleUrl = `https://www.google.com/search?udm=2&q=${encodeURIComponent(
    (query || lastAutoQuery || "").trim()
  )}`;

  function handleChangeLang(nextLang: ImageSearchLang) {
    if (nextLang === lang) return;
    setLang(nextLang);
    const shouldRefreshAuto = isDerivedFromAutoQuery(query, lastAutoQuery, suggestions);
    const qToUse = shouldRefreshAuto ? "" : query;
    if (shouldRefreshAuto) {
      setQuery("");
      setAppliedQuery("");
    }
    void runSearch(qToUse, { lang: nextLang, replaceSuggestions: shouldRefreshAuto });
  }

  function handleChangeSource(nextSource: ImageSearchSource) {
    if (nextSource === source) return;
    setSource(nextSource);
    void runSearch(query, { source: nextSource });
  }

  function handleToggleFocusChip(chip: FocusChip) {
    const nextQ = toggleFocusChip(query, chip, lang);
    setQuery(nextQ);
    void runSearch(nextQ);
  }

  function handleClearQuery() {
    setQuery("");
    inputRef.current?.focus();
  }

  function toggleSelect(item: MedicalImageItem) {
    setSelectedList((prev) => {
      const exists = prev.some((x) => x.image_url === item.image_url);
      if (exists) {
        return prev.filter((x) => x.image_url !== item.image_url);
      }
      return [
        ...prev,
        {
          ...item,
          customCaption: (item.title || item.caption || "").slice(0, 140),
        },
      ];
    });
  }

  function updateCaption(imageUrl: string, nextCaption: string) {
    setSelectedList((prev) =>
      prev.map((x) => (x.image_url === imageUrl ? { ...x, customCaption: nextCaption } : x))
    );
  }

  function removeSelected(imageUrl: string) {
    setSelectedList((prev) => prev.filter((x) => x.image_url !== imageUrl));
  }

  async function handleApply() {
    if (selectedList.length === 0) return;
    setApplying(true);
    setErr("");
    try {
      let curFrente = frente;
      let curVerso = verso;
      let lastRes: { frente: string; verso: string; image_url: string; placed_by: string } | null = null;

      for (let i = 0; i < selectedList.length; i++) {
        const item = selectedList[i];
        setApplyProgress(
          selectedList.length > 1
            ? `Inserindo ${i + 1}/${selectedList.length}...`
            : "Inserindo..."
        );
        const res = await api.applyMedicalImage({
          frente: curFrente,
          verso: curVerso,
          image_url: item.image_url,
          caption: (item.customCaption || item.title || item.caption || "").trim(),
          placement,
          instruction: instruction.trim(),
        });
        curFrente = res.frente;
        curVerso = res.verso;
        lastRes = res;
      }

      if (lastRes) {
        await onApplied(lastRes);
        onClose();
      }
    } catch (e) {
      setErr((e as Error).message || "Erro ao inserir imagem no card.");
    } finally {
      setApplying(false);
      setApplyProgress("");
    }
  }

  const previewIsSelected = previewItem
    ? selectedList.some((x) => x.image_url === previewItem.image_url)
    : false;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Buscar imagem médica"
      className="fixed inset-0 z-[90] flex items-end justify-center bg-black/55 backdrop-blur-[2px] sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        className="flex h-[94dvh] w-full max-w-4xl flex-col overflow-hidden rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:h-[88dvh] sm:rounded-2xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header compacto */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-200 px-3.5 py-2.5 sm:px-4 dark:border-[rgba(240,246,252,0.10)]">
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-sky-500/12 text-sky-600 dark:bg-sky-500/20 dark:text-sky-400">
              <ImageIcon className="h-4 w-4" />
            </span>
            <h3 className="truncate text-sm font-bold leading-none">Buscar imagem</h3>
            <span className="hidden shrink-0 items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-600 sm:inline-flex dark:bg-[#1F2630] dark:text-[#9BA3B0]">
              {providerBadge}
              {!searching && results.length > 0 && (
                <span className="text-slate-400 dark:text-[#7D8590]">· {results.length}</span>
              )}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            <a
              href={externalGoogleUrl}
              target="_blank"
              rel="noopener noreferrer"
              title="Abrir busca no Google Imagens"
              aria-label="Abrir busca no Google Imagens"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-sky-600 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-sky-400"
            >
              <ExternalLink className="h-4 w-4" />
            </a>
            <button
              type="button"
              onClick={onClose}
              aria-label="Fechar"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Barra fixa de busca + filtros em linha única */}
        <div className="shrink-0 space-y-2 border-b border-slate-200 bg-slate-50/70 px-3 py-2.5 sm:px-4 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#0D1117]/60">
          {/* Linha 1: Campo de busca + Botão Buscar + Toggle Filtros */}
          <div className="flex items-center gap-1.5">
            <div className="relative flex min-w-0 flex-1 items-center">
              <Search className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-slate-400 dark:text-[#7D8590]" />
              <input
                ref={inputRef}
                type="text"
                value={query}
                enterKeyHint="search"
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !searching) void runSearch(query);
                }}
                placeholder={
                  lang === "en"
                    ? "Ex.: Puestow procedure, STEMI ECG..."
                    : "Ex.: Cirurgia de Puestow, ECG supra ST..."
                }
                className="h-9 w-full rounded-xl border border-slate-200 bg-white pl-8.5 pr-8 text-[12.5px] text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/20 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590]"
              />
              {query && (
                <button
                  type="button"
                  onClick={handleClearQuery}
                  aria-label="Limpar busca"
                  className="absolute right-2 flex h-5 w-5 items-center justify-center rounded-full text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                >
                  <X className="h-3 w-3" />
                </button>
              )}
            </div>

            <button
              type="button"
              disabled={searching}
              onClick={() => void runSearch(query)}
              className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-xl bg-sky-600 px-3 text-xs font-semibold text-white transition hover:bg-sky-700 active:scale-[0.98] disabled:opacity-60"
            >
              {searching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <span>Buscar</span>}
            </button>

            <button
              type="button"
              onClick={() => setFiltersOpen((v) => !v)}
              aria-expanded={filtersOpen}
              aria-label="Opções de fonte"
              title="Fonte de busca e opções"
              className={`relative inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border transition ${
                filtersOpen || source !== "auto"
                  ? "border-sky-500/50 bg-sky-500/12 text-sky-700 dark:bg-sky-500/20 dark:text-sky-300"
                  : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:bg-[#1F2630]"
              }`}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              {source !== "auto" && (
                <span className="absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full bg-sky-500" />
              )}
            </button>
          </div>

          {/* Drawer compacto de fonte (oculto por padrão para economizar espaço) */}
          {filtersOpen && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
              <div className="flex items-center gap-1 overflow-x-auto no-scrollbar">
                <span className="mr-1 shrink-0 text-[10.5px] font-medium text-slate-500 dark:text-[#7D8590]">
                  Fonte:
                </span>
                {SOURCE_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => handleChangeSource(opt.id)}
                    className={`shrink-0 whitespace-nowrap rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                      source === opt.id
                        ? "bg-sky-600 text-white"
                        : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-[#1F2630] dark:text-[#9BA3B0] dark:hover:bg-[#2A3340]"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              <a
                href={externalGoogleUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex shrink-0 items-center gap-1 text-[11px] font-medium text-sky-600 hover:underline dark:text-sky-400"
              >
                <span>Google Imagens</span>
                <ExternalLink className="h-3 w-3" />
              </a>

              {googleConfigured === false && (
                <p className="w-full text-[10.5px] text-amber-700 dark:text-amber-300/90">
                  Google Imagens não configurado (<code className="font-mono">SERPER_API_KEY</code> /{" "}
                  <code className="font-mono">SERPAPI_KEY</code>). Usando{" "}
                  <strong>{providerBadge}</strong>.
                </p>
              )}
            </div>
          )}

          {/* Linha 2: Idioma + Filtros de foco médico (rolagem horizontal, SEM quebrar linhas) */}
          <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
            <div className="inline-flex shrink-0 rounded-lg border border-slate-200 bg-white p-0.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
              <button
                type="button"
                onClick={() => handleChangeLang("en")}
                title="Buscar em inglês (acervo médico maior)"
                className={`rounded-md px-2 py-0.5 text-[11px] font-semibold transition ${
                  lang === "en"
                    ? "bg-emerald-600 text-white"
                    : "text-slate-500 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                EN
              </button>
              <button
                type="button"
                onClick={() => handleChangeLang("pt-br")}
                title="Buscar em português"
                className={`rounded-md px-2 py-0.5 text-[11px] font-semibold transition ${
                  lang === "pt-br"
                    ? "bg-emerald-600 text-white"
                    : "text-slate-500 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                PT
              </button>
            </div>

            <span className="h-4 w-px shrink-0 bg-slate-200 dark:bg-white/10" aria-hidden="true" />

            {FOCUS_CHIPS.map((chip) => {
              const active = isFocusChipActive(query, chip, lang);
              return (
                <button
                  key={chip.id}
                  type="button"
                  onClick={() => handleToggleFocusChip(chip)}
                  aria-pressed={active}
                  className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                    active
                      ? "border-sky-500 bg-sky-500/15 text-sky-700 dark:border-sky-400 dark:bg-sky-500/20 dark:text-sky-300"
                      : "border-slate-200 bg-white text-slate-600 hover:border-sky-400/60 hover:text-sky-700 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:border-sky-500/50 dark:hover:text-sky-300"
                  }`}
                >
                  {active && <Check className="h-3 w-3" />}
                  {chip.label}
                </button>
              );
            })}
          </div>

          {/* Linha 3: Sugestões de dúvida visual (rótulos curtos + motivo em 1 linha) */}
          {suggestions.length > 0 && (
            <div className="space-y-1">
              <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
                <span
                  className="inline-flex shrink-0 items-center gap-1 text-[10.5px] font-medium text-sky-600 dark:text-sky-400"
                  title="Possíveis dúvidas visuais identificadas neste card"
                >
                  <Sparkles className="h-3 w-3" />
                </span>
                {suggestions.map((s) => {
                  const isActive = activeSuggestion?.query === s.query;
                  return (
                    <button
                      key={s.query}
                      type="button"
                      title={s.reason ? `${s.reason} (${s.query})` : s.query}
                      aria-pressed={isActive}
                      onClick={() => {
                        setQuery(s.query);
                        void runSearch(s.query);
                      }}
                      className={`max-w-[230px] shrink-0 truncate whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition ${
                        isActive
                          ? "border-sky-500/70 bg-sky-500/15 text-sky-800 dark:border-sky-400/70 dark:bg-sky-500/20 dark:text-sky-200"
                          : "border-transparent bg-slate-200/75 text-slate-700 hover:bg-sky-100 hover:text-sky-800 dark:bg-[#1F2630] dark:text-[#C9D1D9] dark:hover:bg-sky-500/20 dark:hover:text-sky-300"
                      }`}
                    >
                      {s.label}
                    </button>
                  );
                })}
              </div>
              {activeSuggestion?.reason && (
                <p className="truncate pl-0.5 text-[10.5px] text-slate-500 dark:text-[#9BA3B0]">
                  {activeSuggestion.reason}
                </p>
              )}
            </div>
          )}

          {/* Aviso ultra-discreto se estiver usando fallback por falta de chave do Google */}
          {googleConfigured === false && source === "auto" && !filtersOpen && (
            <div className="flex items-center justify-between gap-2 text-[10.5px] text-amber-700 dark:text-amber-300/90">
              <span className="truncate">
                Usando acervo gratuito ({providerBadge}). Google Imagens não configurado.
              </span>
              <button
                type="button"
                onClick={() => setFiltersOpen(true)}
                className="shrink-0 font-semibold underline hover:no-underline"
              >
                Detalhes
              </button>
            </div>
          )}
        </div>

        {/* Grade principal de imagens (área máxima da tela!) */}
        <div className="flex-1 overflow-y-auto px-3 py-3 sm:px-4">
          {err && (
            <div className="mb-3 flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-500/35 dark:bg-rose-950/35 dark:text-rose-200">
              <span className="min-w-0 truncate">{err}</span>
              <button
                type="button"
                onClick={() => void runSearch(query)}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-rose-700"
              >
                <RotateCcw className="h-3 w-3" />
                Tentar de novo
              </button>
            </div>
          )}

          {searching ? (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-2.5 md:grid-cols-4" aria-label="Carregando imagens">
              {Array.from({ length: 8 }).map((_, i) => (
                <div
                  key={i}
                  className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50 dark:border-[rgba(240,246,252,0.08)] dark:bg-[#0D1117]"
                >
                  <div className="h-32 w-full animate-pulse bg-slate-200/80 sm:h-36 dark:bg-[#1F2630]" />
                  <div className="space-y-1.5 p-2">
                    <div className="h-2.5 w-4/5 animate-pulse rounded bg-slate-200 dark:bg-[#1F2630]" />
                    <div className="h-2 w-1/2 animate-pulse rounded bg-slate-200/70 dark:bg-[#1F2630]/70" />
                  </div>
                </div>
              ))}
            </div>
          ) : results.length === 0 ? (
            <div className="flex h-full min-h-[200px] flex-col items-center justify-center gap-3 px-4 text-center">
              <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-slate-100 text-slate-400 dark:bg-[#1F2630] dark:text-[#7D8590]">
                <ImageOff className="h-5 w-5" />
              </span>
              <div className="space-y-1">
                <p className="text-xs font-semibold text-slate-700 dark:text-[#F0F6FC]">
                  Nenhuma imagem encontrada
                </p>
                <p className="max-w-xs text-[11.5px] text-slate-500 dark:text-[#9BA3B0]">
                  Tente um termo mais curto, remova algum filtro ou busque no acervo em inglês.
                </p>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-2">
                {lang !== "en" && (
                  <button
                    type="button"
                    onClick={() => handleChangeLang("en")}
                    className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  >
                    Tentar em EN
                  </button>
                )}
                {source !== "medical" && (
                  <button
                    type="button"
                    onClick={() => handleChangeSource("medical")}
                    className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  >
                    Buscar no NIH / Wikimedia
                  </button>
                )}
                <a
                  href={externalGoogleUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-sky-700"
                >
                  Google Imagens
                  <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-2.5 md:grid-cols-4">
              {results.map((item) => {
                const selIdx = selectedList.findIndex((x) => x.image_url === item.image_url);
                const isSel = selIdx !== -1;
                const cleanSource = formatCleanSource(item.source, item.page_url);
                return (
                  <div
                    key={item.id}
                    className={`group relative flex flex-col overflow-hidden rounded-xl border transition ${
                      isSel
                        ? "border-emerald-500 bg-emerald-50/70 ring-2 ring-emerald-500/35 dark:border-emerald-400 dark:bg-emerald-950/25"
                        : "border-slate-200 bg-white hover:border-sky-400/70 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#0D1117] dark:hover:border-sky-500/50"
                    }`}
                  >
                    {/* Botão de ampliar (preview sem selecionar) */}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setPreviewItem(item);
                      }}
                      aria-label={`Ampliar ${item.title}`}
                      title="Ampliar imagem"
                      className="absolute left-1.5 top-1.5 z-10 flex h-7 w-7 items-center justify-center rounded-lg bg-slate-900/65 text-white opacity-85 backdrop-blur-sm transition hover:bg-slate-900 sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100"
                    >
                      <Maximize2 className="h-3.5 w-3.5" />
                    </button>

                    {/* Badge de seleção */}
                    {isSel && (
                      <span className="pointer-events-none absolute right-1.5 top-1.5 z-10 flex h-6 min-w-6 items-center justify-center rounded-full bg-emerald-500 px-1.5 text-[11px] font-bold text-white shadow-md">
                        {selIdx + 1}
                      </span>
                    )}

                    <button
                      type="button"
                      onClick={() => toggleSelect(item)}
                      aria-pressed={isSel}
                      className="flex min-w-0 flex-1 flex-col text-left focus:outline-none"
                    >
                      {/* Altura fixa + overflow-hidden impede que imagens verticais estiquem o card */}
                      <div className="relative h-32 w-full shrink-0 overflow-hidden border-b border-slate-100 bg-white sm:h-36 dark:border-slate-200/20 dark:bg-slate-100">
                        <img
                          src={item.thumb_url}
                          alt={item.title}
                          loading="lazy"
                          className="absolute inset-0 m-auto max-h-[calc(100%-10px)] max-w-[calc(100%-10px)] rounded object-contain"
                        />
                      </div>
                      <div className="w-full space-y-0.5 px-2 py-1.5">
                        <div className="truncate text-[11px] font-semibold text-slate-800 dark:text-[#F0F6FC]">
                          {item.title}
                        </div>
                        <div className="truncate text-[10px] text-slate-500 dark:text-[#9BA3B0]">
                          {cleanSource}
                        </div>
                      </div>
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Barra inferior fixa (seleção + destino + confirmar) */}
        <div className="shrink-0 border-t border-slate-200 bg-white px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5 sm:px-4 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
          {selectedList.length > 0 && (
            <div className="mb-2.5 space-y-2 rounded-xl border border-emerald-200/80 bg-emerald-50/50 p-2.5 dark:border-emerald-500/25 dark:bg-emerald-950/20">
              {/* Fila compacta de miniaturas selecionadas */}
              <div className="flex items-center gap-2">
                <div className="flex min-w-0 flex-1 items-center gap-1.5 overflow-x-auto no-scrollbar">
                  {selectedList.map((item, idx) => (
                    <div
                      key={item.image_url}
                      className="relative h-11 w-11 shrink-0 overflow-hidden rounded-lg border border-emerald-400/70 bg-white"
                      title={item.customCaption || item.title}
                    >
                      <img
                        src={item.thumb_url}
                        alt={item.customCaption || item.title}
                        className="h-full w-full object-contain p-0.5"
                      />
                      <span className="absolute left-0.5 top-0.5 flex h-3.5 min-w-3.5 items-center justify-center rounded-full bg-emerald-600 px-0.5 text-[8.5px] font-bold text-white shadow-sm">
                        {idx + 1}
                      </span>
                      <button
                        type="button"
                        onClick={() => removeSelected(item.image_url)}
                        aria-label={`Remover imagem ${idx + 1}`}
                        className="absolute right-0 top-0 flex h-4 w-4 items-center justify-center rounded-bl-md bg-slate-900/75 text-white hover:bg-rose-600"
                      >
                        <X className="h-2.5 w-2.5" />
                      </button>
                    </div>
                  ))}
                </div>

                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setCaptionsOpen((v) => !v)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[10.5px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#C9D1D9]"
                  >
                    <span>Legendas</span>
                    {captionsOpen ? (
                      <ChevronDown className="h-3 w-3" />
                    ) : (
                      <ChevronUp className="h-3 w-3" />
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedList([]);
                      setCaptionsOpen(false);
                    }}
                    className="px-1 text-[10.5px] font-medium text-slate-500 hover:text-rose-600 dark:text-[#9BA3B0] dark:hover:text-rose-400"
                  >
                    Limpar
                  </button>
                </div>
              </div>

              {/* Editor de legendas (expansível sob demanda) */}
              {captionsOpen && (
                <div className="max-h-28 space-y-1.5 overflow-y-auto pr-0.5">
                  {selectedList.map((item, idx) => (
                    <div key={item.image_url} className="flex items-center gap-1.5">
                      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-emerald-600/15 text-[10px] font-bold text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                        {idx + 1}
                      </span>
                      <input
                        type="text"
                        value={item.customCaption}
                        onChange={(e) => updateCaption(item.image_url, e.target.value)}
                        placeholder="Legenda da imagem..."
                        className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC]"
                      />
                    </div>
                  ))}
                </div>
              )}

              {/* Onde inserir — grade 4 colunas sem cortes no mobile */}
              <div className="grid grid-cols-4 gap-1" role="group" aria-label="Onde inserir a imagem">
                {PLACEMENT_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setPlacement(opt.id)}
                    aria-pressed={placement === opt.id}
                    className={`truncate rounded-lg border px-1 py-1.5 text-center text-[10.5px] font-semibold transition sm:px-2.5 sm:text-[11px] ${
                      placement === opt.id
                        ? "border-sky-500 bg-sky-600 text-white"
                        : "border-slate-200 bg-white text-slate-600 hover:border-sky-400 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#C9D1D9]"
                    }`}
                  >
                    <span className="sm:hidden">{opt.shortLabel}</span>
                    <span className="hidden sm:inline">{opt.label}</span>
                  </button>
                ))}
              </div>

              {placement === "auto" && (
                <input
                  type="text"
                  value={instruction}
                  onChange={(e) => setInstruction(e.target.value)}
                  placeholder="Opcional: ex. logo abaixo da conduta..."
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC]"
                />
              )}
            </div>
          )}

          <div className="flex items-center justify-between gap-2">
            <span className="min-w-0 truncate text-[11px] text-slate-500 dark:text-[#9BA3B0]">
              {selectedList.length === 0
                ? "Toque para selecionar"
                : `${selectedList.length} ${selectedList.length === 1 ? "selecionada" : "selecionadas"}`}
            </span>
            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 dark:border-[rgba(240,246,252,0.14)] dark:text-[#C9D1D9] dark:hover:bg-[#1F2630]"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={selectedList.length === 0 || applying}
                onClick={() => void handleApply()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-emerald-700 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45"
              >
                {applying && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>
                  {applying
                    ? applyProgress || "Inserindo..."
                    : selectedList.length > 1
                    ? `Inserir ${selectedList.length}`
                    : "Inserir imagem"}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Lightbox de pré-visualização */}
      {previewItem && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Pré-visualização da imagem"
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/80 p-3 backdrop-blur-sm sm:p-6"
          onClick={(e) => {
            e.stopPropagation();
            setPreviewItem(null);
          }}
        >
          <div
            className="flex max-h-[90dvh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-white/15 bg-white text-slate-900 shadow-2xl dark:bg-[#161B22] dark:text-[#F0F6FC]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-3.5 py-2.5 dark:border-[rgba(240,246,252,0.12)]">
              <div className="min-w-0">
                <div className="truncate text-xs font-bold">{previewItem.title}</div>
                <div className="truncate text-[10.5px] text-slate-500 dark:text-[#9BA3B0]">
                  {formatCleanSource(previewItem.source, previewItem.page_url)}
                  {previewItem.width > 0 && previewItem.height > 0 && (
                    <span> · {previewItem.width}×{previewItem.height}px</span>
                  )}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPreviewItem(null)}
                aria-label="Fechar pré-visualização"
                className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex min-h-[220px] flex-1 items-center justify-center overflow-auto bg-white p-3 dark:bg-slate-100">
              <img
                src={previewItem.image_url || previewItem.thumb_url}
                alt={previewItem.title}
                onError={(e) => {
                  const img = e.currentTarget;
                  if (previewItem.thumb_url && img.src !== previewItem.thumb_url) {
                    img.src = previewItem.thumb_url;
                  }
                }}
                className="max-h-[62dvh] max-w-full rounded object-contain"
              />
            </div>

            <div className="flex items-center justify-between gap-2 border-t border-slate-200 px-3.5 py-2.5 dark:border-[rgba(240,246,252,0.12)]">
              {previewItem.page_url ? (
                <a
                  href={previewItem.page_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-[11.5px] font-medium text-sky-600 hover:underline dark:text-sky-400"
                >
                  Abrir fonte
                  <ExternalLink className="h-3 w-3" />
                </a>
              ) : (
                <span />
              )}
              <button
                type="button"
                onClick={() => {
                  toggleSelect(previewItem);
                  setPreviewItem(null);
                }}
                className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold text-white transition ${
                  previewIsSelected
                    ? "bg-rose-600 hover:bg-rose-700"
                    : "bg-emerald-600 hover:bg-emerald-700"
                }`}
              >
                {previewIsSelected ? (
                  <>
                    <X className="h-3.5 w-3.5" />
                    Remover seleção
                  </>
                ) : (
                  <>
                    <Check className="h-3.5 w-3.5" />
                    Selecionar imagem
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
