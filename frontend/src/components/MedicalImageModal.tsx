import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import {
  AlertTriangle,
  Archive,
  Camera,
  Check,
  ChevronDown,
  ChevronUp,
  ClipboardPaste,
  ExternalLink,
  Image as ImageIcon,
  ImageOff,
  Link2,
  Loader2,
  Maximize2,
  RotateCcw,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Upload,
  X,
  Zap,
} from "lucide-react";
import { api, type MedicalImageItem, type MedicalImageLibraryItem } from "../lib/api";
import {
  FOCUS_CHIPS,
  PLACEMENT_OPTIONS,
  SOURCE_OPTIONS,
  buildCleanCaption,
  formatCleanSource,
  formatProviderBadge,
  isDerivedFromAutoQuery,
  isFocusChipActive,
  loadMedicalImagePrefs,
  normalizeVisualSuggestions,
  saveMedicalImagePrefs,
  stripFocusTokens,
  toggleFocusChip,
  type FocusChip,
  type ImageSearchLang,
  type ImageSearchSource,
  type VisualSuggestionChip,
} from "../lib/medicalImageSearch";
import { QuickImageCropper } from "./QuickImageCropper";

interface Props {
  open: boolean;
  frente: string;
  verso: string;
  onClose: () => void;
  onApplied: (next: { frente: string; verso: string; image_url: string; placed_by: string }) => Promise<void> | void;
}

type ModalTab = "search" | "paste" | "library";
type SelectedImage = MedicalImageItem & { customCaption: string };

export function MedicalImageModal({ open, frente, verso, onClose, onApplied }: Props) {
  const [activeTab, setActiveTab] = useState<ModalTab>("search");

  // Search state
  const [query, setQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [lastAutoQuery, setLastAutoQuery] = useState("");
  const [suggestions, setSuggestions] = useState<VisualSuggestionChip[]>([]);
  const [results, setResults] = useState<MedicalImageItem[]>([]);
  const [rejectedResults, setRejectedResults] = useState<MedicalImageItem[]>([]);
  const [showRejected, setShowRejected] = useState(false);
  const [aiVerified, setAiVerified] = useState(false);
  const [brokenUrls, setBrokenUrls] = useState<Record<string, boolean>>({});
  const [selectedList, setSelectedList] = useState<SelectedImage[]>([]);
  const [placement, setPlacement] = useState<string>(() => loadMedicalImagePrefs().placement);
  const [instruction, setInstruction] = useState("");
  const [lang, setLang] = useState<ImageSearchLang>(() => loadMedicalImagePrefs().lang);
  const [verifyWithAi, setVerifyWithAi] = useState<boolean>(() => loadMedicalImagePrefs().verifyWithAi);
  const [source, setSource] = useState<ImageSearchSource>("auto");
  const [providerUsed, setProviderUsed] = useState("");
  const [googleConfigured, setGoogleConfigured] = useState<boolean | null>(null);
  const [searching, setSearching] = useState(false);
  const [applying, setApplying] = useState(false);
  const [quickApplyingUrl, setQuickApplyingUrl] = useState("");
  const [applyProgress, setApplyProgress] = useState("");
  const [err, setErr] = useState("");
  const [warnMsg, setWarnMsg] = useState("");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [captionsOpen, setCaptionsOpen] = useState(false);
  const [previewItem, setPreviewItem] = useState<MedicalImageItem | null>(null);

  // Paste / Upload / URL state
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [pendingCaption, setPendingCaption] = useState("");
  const [directUrl, setDirectUrl] = useState("");
  const [directUrlCaption, setDirectUrlCaption] = useState("");
  const [importingUrl, setImportingUrl] = useState(false);
  const galleryInputRef = useRef<HTMLInputElement | null>(null);
  const cameraInputRef = useRef<HTMLInputElement | null>(null);

  // Personal Vault (Meu Acervo) state
  const [libraryItems, setLibraryItems] = useState<MedicalImageLibraryItem[]>([]);
  const [libraryTotal, setLibraryTotal] = useState(0);
  const [libraryQuery, setLibraryQuery] = useState("");
  const [libraryLoading, setLibraryLoading] = useState(false);
  const [libraryLoadedOnce, setLibraryLoadedOnce] = useState(false);

  const reqSeqRef = useRef(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  async function runSearch(
    customQuery?: string,
    opts?: {
      lang?: ImageSearchLang;
      source?: ImageSearchSource;
      verify?: boolean;
      excludeTerms?: string[];
      replaceSuggestions?: boolean;
    }
  ) {
    const seq = ++reqSeqRef.current;
    setSearching(true);
    setErr("");
    setWarnMsg("");
    setShowRejected(false);
    try {
      const nextLang = opts?.lang ?? lang;
      const nextSource = opts?.source ?? source;
      const nextVerify = opts?.verify ?? verifyWithAi;
      const q = customQuery !== undefined ? customQuery : query;
      const trimmed = q.trim();
      const res = await api.searchMedicalImages({
        frente,
        verso,
        query: trimmed,
        limit: 24,
        lang: nextLang,
        source: nextSource,
        verify: nextVerify,
        exclude_terms: opts?.excludeTerms,
      });
      if (seq !== reqSeqRef.current) return;
      setResults(res.results || []);
      setRejectedResults(res.rejected_results || []);
      setAiVerified(Boolean(res.ai_verified));
      setBrokenUrls({});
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

  async function loadLibrary(customQ?: string) {
    setLibraryLoading(true);
    try {
      const q = customQ !== undefined ? customQ : libraryQuery;
      const res = await api.searchMedicalImageLibrary({
        query: q.trim(),
        frente,
        verso,
        limit: 48,
      });
      setLibraryItems(res.items || []);
      setLibraryTotal(res.total || 0);
      setLibraryLoadedOnce(true);
    } catch (e) {
      setErr((e as Error).message || "Erro ao carregar Meu Acervo Visual.");
    } finally {
      setLibraryLoading(false);
    }
  }

  useEffect(() => {
    if (!open) return;
    const prefs = loadMedicalImagePrefs();
    reqSeqRef.current += 1;
    setActiveTab("search");
    setQuery("");
    setAppliedQuery("");
    setLastAutoQuery("");
    setSuggestions([]);
    setResults([]);
    setRejectedResults([]);
    setShowRejected(false);
    setAiVerified(false);
    setBrokenUrls({});
    setSelectedList([]);
    setPlacement(prefs.placement);
    setLang(prefs.lang);
    setVerifyWithAi(prefs.verifyWithAi);
    setInstruction("");
    setSource("auto");
    setProviderUsed("");
    setGoogleConfigured(null);
    setApplyProgress("");
    setQuickApplyingUrl("");
    setErr("");
    setWarnMsg("");
    setFiltersOpen(false);
    setCaptionsOpen(false);
    setPreviewItem(null);
    setPendingFile(null);
    setPendingCaption("");
    setDirectUrl("");
    setDirectUrlCaption("");
    setLibraryQuery("");
    setLibraryLoadedOnce(false);
    void runSearch("", {
      lang: prefs.lang,
      source: "auto",
      verify: prefs.verifyWithAi,
      replaceSuggestions: true,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Carrega Meu Acervo quando o usuário abre a aba pela primeira vez
  useEffect(() => {
    if (!open || activeTab !== "library" || libraryLoadedOnce) return;
    void loadLibrary("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, activeTab, libraryLoadedOnce]);

  // Global Ctrl+V listener dentro do modal — cola print direto de qualquer aba!
  useEffect(() => {
    if (!open) return;
    const onPaste = (e: ClipboardEvent) => {
      const items = Array.from(e.clipboardData?.items || []);
      const imgItem = items.find((it) => it.type.startsWith("image/"));
      const file = imgItem?.getAsFile();
      if (!file) return;
      e.preventDefault();
      setActiveTab("paste");
      setPendingFile(file);
      setErr("");
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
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
    return (
      suggestions.find(
        (s) =>
          stripFocusTokens(s.query).toLowerCase() === base ||
          (s.query_en && stripFocusTokens(s.query_en).toLowerCase() === base) ||
          (s.query_pt && stripFocusTokens(s.query_pt).toLowerCase() === base)
      ) ?? null
    );
  }, [suggestions, appliedQuery, query]);

  const visibleResults = useMemo(
    () => results.filter((it) => !brokenUrls[it.image_url]),
    [results, brokenUrls]
  );

  if (!open) return null;

  const providerBadge = formatProviderBadge(providerUsed, source);
  const externalGoogleUrl = `https://www.google.com/search?udm=2&q=${encodeURIComponent(
    (query || lastAutoQuery || "").trim()
  )}`;

  function handleChangePlacement(nextPlacement: string) {
    setPlacement(nextPlacement);
    saveMedicalImagePrefs({ placement: nextPlacement });
  }

  function handleChangeLang(nextLang: ImageSearchLang) {
    if (nextLang === lang) return;
    setLang(nextLang);
    saveMedicalImagePrefs({ lang: nextLang });
    // Se há sugestão ativa com query_en / query_pt, troca instantaneamente para o idioma escolhido!
    if (activeSuggestion) {
      const targetQ =
        nextLang === "pt-br"
          ? activeSuggestion.query_pt || activeSuggestion.query
          : activeSuggestion.query_en || activeSuggestion.query;
      setQuery(targetQ);
      void runSearch(targetQ, {
        lang: nextLang,
        excludeTerms: activeSuggestion.exclude_terms,
      });
      return;
    }
    const shouldRefreshAuto = isDerivedFromAutoQuery(query, lastAutoQuery, suggestions);
    const qToUse = shouldRefreshAuto ? "" : query;
    if (shouldRefreshAuto) {
      setQuery("");
      setAppliedQuery("");
    }
    void runSearch(qToUse, { lang: nextLang, replaceSuggestions: shouldRefreshAuto });
  }

  function handleToggleVerify() {
    const next = !verifyWithAi;
    setVerifyWithAi(next);
    saveMedicalImagePrefs({ verifyWithAi: next });
    void runSearch(query, { verify: next, excludeTerms: activeSuggestion?.exclude_terms });
  }

  function handleChangeSource(nextSource: ImageSearchSource) {
    if (nextSource === source) return;
    setSource(nextSource);
    void runSearch(query, { source: nextSource, excludeTerms: activeSuggestion?.exclude_terms });
  }

  function handleToggleFocusChip(chip: FocusChip) {
    let targetLang = lang;
    let baseQ = query;
    // Se ativar um site 100% em inglês (Radiopaedia, LITFL, DermNet, NIH),
    // usa automaticamente a query_en da sugestão ativa e muda para EN para nunca mandar PT!
    if (chip.forceEn && !isFocusChipActive(query, chip, lang)) {
      if (lang === "pt-br") {
        targetLang = "en";
        setLang("en");
      }
      if (activeSuggestion?.query_en) {
        const cleanCurrent = stripFocusTokens(query);
        if (
          cleanCurrent.toLowerCase() === stripFocusTokens(activeSuggestion.query_pt || "").toLowerCase() ||
          cleanCurrent.toLowerCase() === stripFocusTokens(activeSuggestion.query).toLowerCase()
        ) {
          baseQ = activeSuggestion.query_en;
        }
      }
    }
    const nextQ = toggleFocusChip(baseQ, chip, targetLang);
    setQuery(nextQ);
    void runSearch(nextQ, {
      lang: targetLang,
      excludeTerms: activeSuggestion?.exclude_terms,
    });
  }

  function handleSelectSuggestionChip(s: VisualSuggestionChip) {
    const qToUse =
      lang === "pt-br"
        ? s.query_pt || s.query
        : s.query_en || s.query;
    setQuery(qToUse);
    void runSearch(qToUse, { excludeTerms: s.exclude_terms });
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
          customCaption: buildCleanCaption(activeSuggestion?.label, item.title),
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

  async function applySingleItemDirectly(item: {
    image_url: string;
    thumb_url?: string;
    page_url?: string;
    title?: string;
    source?: string;
    caption?: string;
  }) {
    setApplying(true);
    setQuickApplyingUrl(item.image_url);
    setErr("");
    setWarnMsg("");
    try {
      const res = await api.applyMedicalImage({
        frente,
        verso,
        image_url: item.image_url,
        thumb_url: item.thumb_url || "",
        page_url: item.page_url || "",
        title: item.title || "",
        source: item.source || "",
        caption: (item.caption ?? "").trim(),
        placement,
        instruction: instruction.trim(),
        save_to_library: true,
      });
      if (res.mirror_warning) {
        setWarnMsg(res.mirror_warning);
      }
      await onApplied(res);
      onClose();
    } catch (e) {
      setErr((e as Error).message || "Erro ao inserir imagem no card.");
    } finally {
      setApplying(false);
      setQuickApplyingUrl("");
    }
  }

  async function handleApply() {
    if (selectedList.length === 0) return;
    setApplying(true);
    setErr("");
    setWarnMsg("");
    try {
      let curFrente = frente;
      let curVerso = verso;
      let lastRes: { frente: string; verso: string; image_url: string; placed_by: string; mirror_warning?: string } | null = null;

      for (let i = 0; i < selectedList.length; i++) {
        const item = selectedList[i];
        setApplyProgress(
          selectedList.length > 1
            ? `Inserindo ${i + 1}/${selectedList.length}...`
            : "Espelhando e inserindo..."
        );
        const res = await api.applyMedicalImage({
          frente: curFrente,
          verso: curVerso,
          image_url: item.image_url,
          thumb_url: item.thumb_url,
          page_url: item.page_url,
          title: item.title,
          source: item.source,
          caption: (item.customCaption || "").trim(),
          placement,
          instruction: instruction.trim(),
          save_to_library: true,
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

  async function handleClipboardButton() {
    setErr("");
    if (typeof navigator === "undefined" || !navigator.clipboard?.read) {
      setErr("Seu navegador não suporta colar por botão. Use Ctrl+V ou envie pela Galeria.");
      return;
    }
    try {
      const items = await navigator.clipboard.read();
      for (const clip of items) {
        const imgType = clip.types.find((t) => t.startsWith("image/"));
        if (imgType) {
          const blob = await clip.getType(imgType);
          const ext = imgType.includes("png") ? "png" : "jpg";
          const file = new File([blob], `clipboard_${Date.now()}.${ext}`, { type: imgType });
          setPendingFile(file);
          return;
        }
      }
      setErr("Nenhuma imagem encontrada na área de transferência. Copie um print ou imagem primeiro.");
    } catch {
      setErr("Permissão de área de transferência negada. Use Ctrl+V ou escolha pela Galeria.");
    }
  }

  function handleFilePicked(e: ChangeEvent<HTMLInputElement>) {
    const file = e.currentTarget.files?.[0];
    if (file && file.type.startsWith("image/")) {
      setPendingFile(file);
      setErr("");
    }
    e.currentTarget.value = "";
  }

  async function handleConfirmCroppedFile(fileToUpload: File) {
    setApplying(true);
    setErr("");
    try {
      const uploaded = await api.uploadMedicalImage(fileToUpload);
      await applySingleItemDirectly({
        image_url: uploaded.image_url,
        thumb_url: uploaded.image_url,
        title: pendingCaption.trim() || activeSuggestion?.label || "Imagem enviada",
        source: "Print / Upload",
        caption: pendingCaption.trim(),
      });
    } catch (e) {
      setErr((e as Error).message || "Falha ao enviar imagem.");
      setApplying(false);
    }
  }

  async function handleImportDirectUrl() {
    const u = directUrl.trim();
    if (!u) return;
    setImportingUrl(true);
    setErr("");
    try {
      const imported = await api.importMedicalImageUrl(u);
      await applySingleItemDirectly({
        image_url: imported.url,
        thumb_url: imported.url,
        title: directUrlCaption.trim() || activeSuggestion?.label || "Imagem por URL",
        source: "URL importada",
        caption: directUrlCaption.trim(),
      });
    } catch (e) {
      setErr((e as Error).message || "Não foi possível importar essa URL.");
    } finally {
      setImportingUrl(false);
    }
  }

  async function handleDeleteLibraryItem(itemId: string) {
    try {
      await api.deleteMedicalImageLibraryItem(itemId);
      setLibraryItems((prev) => prev.filter((x) => x.id !== itemId));
      setLibraryTotal((n) => Math.max(0, n - 1));
    } catch (e) {
      setErr((e as Error).message || "Erro ao remover do acervo.");
    }
  }

  const previewIsSelected = previewItem
    ? selectedList.some((x) => x.image_url === previewItem.image_url)
    : false;

  const placementShort =
    PLACEMENT_OPTIONS.find((p) => p.id === placement)?.shortLabel || "Verso fim";

  function renderResultCard(item: MedicalImageItem, isRejectedView = false) {
    const selIdx = selectedList.findIndex((x) => x.image_url === item.image_url);
    const isSel = selIdx !== -1;
    const cleanSource = formatCleanSource(item.source, item.page_url);
    const isExact = item.ai_verdict === "exact";
    const isRelated = item.ai_verdict === "related";
    const isHighTrust = item.trust_tier === "high";
    const isQuickBusy = quickApplyingUrl === item.image_url;

    return (
      <div
        key={item.id}
        className={`group relative flex flex-col overflow-hidden rounded-xl border transition ${
          isSel
            ? "border-emerald-500 bg-emerald-50/70 ring-2 ring-emerald-500/35 dark:border-emerald-400 dark:bg-emerald-950/25"
            : isExact
            ? "border-emerald-400/70 bg-white hover:border-emerald-500 dark:border-emerald-500/40 dark:bg-[#0D1117]"
            : isRejectedView
            ? "border-rose-200/80 bg-rose-50/30 opacity-85 hover:opacity-100 dark:border-rose-500/25 dark:bg-rose-950/15"
            : "border-slate-200 bg-white hover:border-sky-400/70 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#0D1117] dark:hover:border-sky-500/50"
        }`}
      >
        {/* Botão de ampliar */}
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

        {/* Badge de seleção OU botão 1-clique inserir direto */}
        {isSel ? (
          <span className="pointer-events-none absolute right-1.5 top-1.5 z-10 flex h-6 min-w-6 items-center justify-center rounded-full bg-emerald-500 px-1.5 text-[11px] font-bold text-white shadow-md">
            {selIdx + 1}
          </span>
        ) : (
          selectedList.length === 0 && (
            <button
              type="button"
              disabled={applying}
              onClick={(e) => {
                e.stopPropagation();
                void applySingleItemDirectly({
                  image_url: item.image_url,
                  thumb_url: item.thumb_url,
                  page_url: item.page_url,
                  title: item.title,
                  source: item.source,
                  caption: buildCleanCaption(activeSuggestion?.label, item.title),
                });
              }}
              title={`Inserir em 1 clique (${placementShort})`}
              aria-label={`Inserir ${item.title} em 1 clique`}
              className="absolute right-1.5 top-1.5 z-10 inline-flex h-7 items-center gap-0.5 rounded-lg bg-emerald-600/90 px-2 text-[10px] font-bold text-white shadow-sm backdrop-blur-sm transition hover:bg-emerald-600 active:scale-95 disabled:opacity-50"
            >
              {isQuickBusy ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <>
                  <Zap className="h-3 w-3" />
                  <span className="hidden sm:inline">Inserir</span>
                </>
              )}
            </button>
          )
        )}

        <button
          type="button"
          onClick={() => toggleSelect(item)}
          aria-pressed={isSel}
          className="flex min-w-0 flex-1 flex-col text-left focus:outline-none"
        >
          <div className="relative h-32 w-full shrink-0 overflow-hidden border-b border-slate-100 bg-white sm:h-36 dark:border-slate-200/20 dark:bg-slate-100">
            <img
              src={item.thumb_url || item.image_url}
              alt={item.title}
              loading="lazy"
              onError={(e) => {
                const img = e.currentTarget;
                if (item.image_url && img.src !== item.image_url) {
                  img.src = item.image_url;
                } else {
                  setBrokenUrls((prev) => ({ ...prev, [item.image_url]: true }));
                }
              }}
              className="absolute inset-0 m-auto max-h-[calc(100%-10px)] max-w-[calc(100%-10px)] rounded object-contain"
            />
            {/* Selos de confiabilidade no canto inferior esquerdo da miniatura */}
            {(isExact || isHighTrust || isRelated) && !isRejectedView && (
              <div className="pointer-events-none absolute bottom-1 left-1 flex flex-wrap gap-1">
                {isExact ? (
                  <span className="inline-flex items-center gap-0.5 rounded-md bg-emerald-600/92 px-1.5 py-0.5 text-[9.5px] font-bold text-white shadow-xs">
                    <ShieldCheck className="h-2.5 w-2.5" />
                    Verificada
                  </span>
                ) : isHighTrust ? (
                  <span className="inline-flex items-center gap-0.5 rounded-md bg-sky-600/90 px-1.5 py-0.5 text-[9.5px] font-bold text-white shadow-xs">
                    Fonte médica
                  </span>
                ) : isRelated ? (
                  <span className="inline-flex items-center rounded-md bg-slate-800/75 px-1.5 py-0.5 text-[9.5px] font-semibold text-white">
                    Contexto
                  </span>
                ) : null}
              </div>
            )}
          </div>
          <div className="w-full space-y-0.5 px-2 py-1.5">
            <div className="truncate text-[11px] font-semibold text-slate-800 dark:text-[#F0F6FC]">
              {item.title}
            </div>
            {item.ai_reason ? (
              <div
                className={`truncate text-[10px] ${
                  isRejectedView
                    ? "text-rose-600 dark:text-rose-300"
                    : isExact
                    ? "text-emerald-700 dark:text-emerald-300"
                    : "text-slate-500 dark:text-[#9BA3B0]"
                }`}
                title={item.ai_reason}
              >
                {item.ai_reason}
              </div>
            ) : (
              <div className="truncate text-[10px] text-slate-500 dark:text-[#9BA3B0]">
                {cleanSource}
              </div>
            )}
          </div>
        </button>
      </div>
    );
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Imagem médica"
      className="fixed inset-0 z-[90] flex items-end justify-center bg-black/55 backdrop-blur-[2px] sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        className="flex h-[94dvh] w-full max-w-4xl flex-col overflow-hidden rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:h-[88dvh] sm:rounded-2xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header + Navegação das 3 abas */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-200 px-3 py-2 sm:px-4 dark:border-[rgba(240,246,252,0.10)]">
          <div className="flex min-w-0 items-center gap-1.5">
            <span className="hidden h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-sky-500/12 text-sky-600 sm:flex dark:bg-sky-500/20 dark:text-sky-400">
              <ImageIcon className="h-4 w-4" />
            </span>
            <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100/80 p-0.5 dark:border-white/10 dark:bg-[#0D1117]">
              <button
                type="button"
                onClick={() => setActiveTab("search")}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11.5px] font-semibold transition ${
                  activeTab === "search"
                    ? "bg-white text-sky-700 shadow-xs dark:bg-[#1F2630] dark:text-sky-300"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <Search className="h-3 w-3" />
                <span>Buscar</span>
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("paste")}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11.5px] font-semibold transition ${
                  activeTab === "paste"
                    ? "bg-white text-sky-700 shadow-xs dark:bg-[#1F2630] dark:text-sky-300"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <ClipboardPaste className="h-3 w-3" />
                <span>Colar / Enviar</span>
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("library")}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11.5px] font-semibold transition ${
                  activeTab === "library"
                    ? "bg-white text-sky-700 shadow-xs dark:bg-[#1F2630] dark:text-sky-300"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <Archive className="h-3 w-3" />
                <span>Meu Acervo</span>
                {libraryTotal > 0 && (
                  <span className="rounded-full bg-slate-200/80 px-1.5 text-[9.5px] tabular-nums text-slate-600 dark:bg-white/10 dark:text-[#C9D1D9]">
                    {libraryTotal}
                  </span>
                )}
              </button>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            {activeTab === "search" && (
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
            )}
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

        {/* === ABA 1: BUSCAR (CURADO + VLM) === */}
        {activeTab === "search" && (
          <>
            <div className="shrink-0 space-y-2 border-b border-slate-200 bg-slate-50/70 px-3 py-2.5 sm:px-4 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#0D1117]/60">
              {/* Linha 1: Campo de busca + Botão Buscar + Opções */}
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
                      if (e.key === "Enter" && !searching) {
                        void runSearch(query, { excludeTerms: activeSuggestion?.exclude_terms });
                      }
                    }}
                    placeholder="Ex.: cistojejunostomia pseudocisto, Puestow, STEMI ECG..."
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
                  onClick={() => void runSearch(query, { excludeTerms: activeSuggestion?.exclude_terms })}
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

              {/* Drawer compacto de fonte */}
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

                  <span className="text-[10.5px] text-slate-500 dark:text-[#9BA3B0]">
                    Motor: <strong>{providerBadge}</strong>
                  </span>

                  {googleConfigured === false && (
                    <p className="w-full text-[10.5px] text-amber-700 dark:text-amber-300/90">
                      Google Imagens não configurado (<code className="font-mono">SERPER_API_KEY</code> /{" "}
                      <code className="font-mono">SERPAPI_KEY</code>). Usando{" "}
                      <strong>{providerBadge}</strong>.
                    </p>
                  )}
                </div>
              )}

              {/* Linha 2: Idioma (Auto | EN | PT) + Verificação IA + Filtros de foco */}
              <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
                <div
                  className="inline-flex shrink-0 rounded-lg border border-slate-200 bg-white p-0.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]"
                  title="Auto combina acervo médico em inglês + português com desambiguação"
                >
                  {(
                    [
                      { id: "auto", label: "Auto" },
                      { id: "en", label: "EN" },
                      { id: "pt-br", label: "PT" },
                    ] as const
                  ).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => handleChangeLang(opt.id)}
                      className={`rounded-md px-2 py-0.5 text-[11px] font-semibold transition ${
                        lang === opt.id
                          ? "bg-emerald-600 text-white"
                          : "text-slate-500 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>

                <button
                  type="button"
                  onClick={handleToggleVerify}
                  aria-pressed={verifyWithAi}
                  title="A IA inspeciona os pixels das imagens e descarta falsos positivos (ex.: bariátrica em card de pseudocisto)"
                  className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-semibold transition ${
                    verifyWithAi
                      ? "border-emerald-500/70 bg-emerald-500/15 text-emerald-800 dark:border-emerald-400/60 dark:bg-emerald-500/20 dark:text-emerald-200"
                      : "border-slate-200 bg-white text-slate-500 hover:border-slate-300 dark:border-white/12 dark:bg-[#161B22] dark:text-[#9BA3B0]"
                  }`}
                >
                  <ShieldCheck className="h-3 w-3" />
                  <span>Filtro IA</span>
                </button>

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

              {/* Linha 3: Sugestões de dúvida visual */}
              {suggestions.length > 0 && (
                <div className="space-y-1">
                  <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar">
                    <span
                      className="inline-flex shrink-0 items-center gap-1 text-[10.5px] font-medium text-sky-600 dark:text-sky-400"
                      title="Conceitos visuais identificados no card"
                    >
                      <Sparkles className="h-3 w-3" />
                    </span>
                    {suggestions.map((s) => {
                      const isActive = activeSuggestion?.query === s.query;
                      return (
                        <button
                          key={s.query}
                          type="button"
                          title={s.reason ? `${s.reason} (${s.query_en || s.query})` : s.query}
                          aria-pressed={isActive}
                          onClick={() => handleSelectSuggestionChip(s)}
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
            </div>

            {/* Grade principal de resultados */}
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

              {warnMsg && (
                <div className="mb-3 flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[11.5px] text-amber-800 dark:border-amber-500/30 dark:bg-amber-950/30 dark:text-amber-200">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                  <span>{warnMsg}</span>
                </div>
              )}

              {searching ? (
                <div className="space-y-2.5">
                  <div className="flex items-center gap-2 text-[11.5px] text-slate-500 dark:text-[#9BA3B0]">
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-600" />
                    <span>
                      {verifyWithAi
                        ? "Buscando em fontes médicas e verificando imagens com IA..."
                        : "Buscando imagens médicas..."}
                    </span>
                  </div>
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
                </div>
              ) : visibleResults.length === 0 ? (
                <div className="flex h-full min-h-[200px] flex-col items-center justify-center gap-3 px-4 text-center">
                  <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-slate-100 text-slate-400 dark:bg-[#1F2630] dark:text-[#7D8590]">
                    <ImageOff className="h-5 w-5" />
                  </span>
                  <div className="space-y-1">
                    <p className="text-xs font-semibold text-slate-700 dark:text-[#F0F6FC]">
                      {rejectedResults.length > 0
                        ? `Nenhuma imagem passou no filtro clínico (${rejectedResults.length} descartadas)`
                        : "Nenhuma imagem encontrada"}
                    </p>
                    <p className="max-w-sm text-[11.5px] text-slate-500 dark:text-[#9BA3B0]">
                      Tente buscar em inglês, usar o NIH/Wikimedia, ou cole um print/URL na aba Colar / Enviar.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center justify-center gap-2">
                    {rejectedResults.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setShowRejected((v) => !v)}
                        className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-[11px] font-semibold text-amber-800 hover:bg-amber-100 dark:border-amber-500/35 dark:bg-amber-950/30 dark:text-amber-200"
                      >
                        {showRejected ? "Ocultar descartadas" : `Ver ${rejectedResults.length} descartadas`}
                      </button>
                    )}
                    {lang !== "en" && (
                      <button
                        type="button"
                        onClick={() => handleChangeLang("en")}
                        className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                      >
                        Buscar em EN
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setActiveTab("paste")}
                      className="rounded-lg bg-emerald-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-emerald-700"
                    >
                      Colar print / URL
                    </button>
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
                <div className="space-y-3">
                  {aiVerified && (
                    <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200/80 bg-emerald-50/60 px-2.5 py-1.5 text-[11px] text-emerald-800 dark:border-emerald-500/25 dark:bg-emerald-950/20 dark:text-emerald-200">
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
                        Imagens verificadas visualmente pela IA para este card
                      </span>
                      <span className="hidden shrink-0 text-[10.5px] opacity-80 sm:inline">
                        Toque ⚡ para inserir em 1 clique ({placementShort})
                      </span>
                    </div>
                  )}

                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-2.5 md:grid-cols-4">
                    {visibleResults.map((item) => renderResultCard(item, false))}
                  </div>
                </div>
              )}

              {/* Seção recolhível das imagens descartadas pelo filtro semântico / VLM */}
              {!searching && rejectedResults.length > 0 && (
                <div className="mt-4 border-t border-slate-200 pt-3 dark:border-white/10">
                  <button
                    type="button"
                    onClick={() => setShowRejected((v) => !v)}
                    className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-slate-500 hover:text-slate-800 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                  >
                    {showRejected ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                    <span>
                      {showRejected ? "Ocultar" : "Ver"} {rejectedResults.length} imagem(ns) descartada(s) por divergência
                    </span>
                  </button>
                  {showRejected && (
                    <div className="mt-2.5 grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-2.5 md:grid-cols-4">
                      {rejectedResults.map((item) => renderResultCard(item, true))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </>
        )}

        {/* === ABA 2: COLAR / UPLOAD / URL + RECORTE === */}
        {activeTab === "paste" && (
          <div className="flex-1 space-y-4 overflow-y-auto px-3 py-4 sm:px-5">
            {err && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:border-rose-500/35 dark:bg-rose-950/35 dark:text-rose-200">
                {err}
              </div>
            )}

            {pendingFile ? (
              <QuickImageCropper
                file={pendingFile}
                caption={pendingCaption}
                onCaptionChange={setPendingCaption}
                busy={applying}
                onCancel={() => setPendingFile(null)}
                onConfirm={handleConfirmCroppedFile}
              />
            ) : (
              <div className="space-y-4">
                {/* Zona principal de colar print / upload */}
                <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border-2 border-dashed border-slate-300 bg-slate-50/70 px-4 py-7 text-center dark:border-white/15 dark:bg-[#0D1117]/60">
                  <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-sky-500/12 text-sky-600 dark:bg-sky-500/20 dark:text-sky-400">
                    <ClipboardPaste className="h-6 w-6" />
                  </span>
                  <div className="space-y-1">
                    <p className="text-sm font-bold text-slate-800 dark:text-[#F0F6FC]">
                      Cole um print (Ctrl+V) ou envie da galeria
                    </p>
                    <p className="max-w-md text-xs text-slate-500 dark:text-[#9BA3B0]">
                      Ideal para figuras de aulas, PDFs, UpToDate ou questões. Você poderá recortar bordas/logos antes de inserir no card.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => void handleClipboardButton()}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs hover:bg-sky-700"
                    >
                      <ClipboardPaste className="h-3.5 w-3.5" />
                      Colar da área de transferência
                    </button>
                    <button
                      type="button"
                      onClick={() => galleryInputRef.current?.click()}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:bg-[#161B22] dark:text-[#F0F6FC]"
                    >
                      <Upload className="h-3.5 w-3.5" />
                      Galeria / Arquivo
                    </button>
                    <button
                      type="button"
                      onClick={() => cameraInputRef.current?.click()}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:bg-[#161B22] dark:text-[#F0F6FC]"
                    >
                      <Camera className="h-3.5 w-3.5" />
                      Câmera
                    </button>
                  </div>
                  <input
                    ref={galleryInputRef}
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={handleFilePicked}
                  />
                  <input
                    ref={cameraInputRef}
                    type="file"
                    accept="image/*"
                    capture="environment"
                    className="hidden"
                    onChange={handleFilePicked}
                  />
                </div>

                {/* Colar URL direta */}
                <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-3.5 dark:border-white/12 dark:bg-[#0D1117]/60">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
                    <Link2 className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                    <span>Importar de URL direta (espelha no Supabase automaticamente)</span>
                  </div>
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <input
                      type="url"
                      value={directUrl}
                      onChange={(e) => setDirectUrl(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && directUrl.trim() && !importingUrl) {
                          void handleImportDirectUrl();
                        }
                      }}
                      placeholder="https://... (link direto da imagem)"
                      className="h-9 min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none dark:border-white/14 dark:bg-[#161B22] dark:text-[#F0F6FC]"
                    />
                    <button
                      type="button"
                      disabled={!directUrl.trim() || importingUrl || applying}
                      onClick={() => void handleImportDirectUrl()}
                      className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-xl bg-emerald-600 px-4 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                    >
                      {importingUrl ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <span>Importar e inserir</span>}
                    </button>
                  </div>
                  <input
                    type="text"
                    value={directUrlCaption}
                    onChange={(e) => setDirectUrlCaption(e.target.value)}
                    placeholder="Legenda opcional..."
                    className="h-8 w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-[11.5px] text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none dark:border-white/12 dark:bg-[#161B22] dark:text-[#F0F6FC]"
                  />
                </div>
              </div>
            )}

            {/* Seletor de posição para Colar / URL */}
            <div className="space-y-1.5">
              <span className="text-[11px] font-semibold text-slate-500 dark:text-[#9BA3B0]">
                Onde inserir no card:
              </span>
              <div className="grid grid-cols-4 gap-1.5">
                {PLACEMENT_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => handleChangePlacement(opt.id)}
                    className={`truncate rounded-lg border px-1.5 py-1.5 text-center text-[11px] font-semibold transition ${
                      placement === opt.id
                        ? "border-sky-500 bg-sky-600 text-white"
                        : "border-slate-200 bg-white text-slate-600 hover:border-sky-400 dark:border-white/12 dark:bg-[#161B22] dark:text-[#C9D1D9]"
                    }`}
                  >
                    <span className="sm:hidden">{opt.shortLabel}</span>
                    <span className="hidden sm:inline">{opt.label}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* === ABA 3: MEU ACERVO VISUAL (REUSO EM 1 CLIQUE) === */}
        {activeTab === "library" && (
          <>
            <div className="shrink-0 border-b border-slate-200 bg-slate-50/70 px-3 py-2.5 sm:px-4 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#0D1117]/60">
              <div className="flex items-center gap-1.5">
                <div className="relative flex min-w-0 flex-1 items-center">
                  <Search className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-slate-400" />
                  <input
                    type="text"
                    value={libraryQuery}
                    onChange={(e) => setLibraryQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void loadLibrary(libraryQuery);
                    }}
                    placeholder="Filtrar suas imagens já usadas (ex.: pâncreas, ECG, dermato)..."
                    className="h-9 w-full rounded-xl border border-slate-200 bg-white pl-8.5 pr-8 text-[12.5px] text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none dark:border-white/14 dark:bg-[#161B22] dark:text-[#F0F6FC]"
                  />
                  {libraryQuery && (
                    <button
                      type="button"
                      onClick={() => {
                        setLibraryQuery("");
                        void loadLibrary("");
                      }}
                      className="absolute right-2 text-slate-400 hover:text-slate-700"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
                <button
                  type="button"
                  disabled={libraryLoading}
                  onClick={() => void loadLibrary(libraryQuery)}
                  className="inline-flex h-9 shrink-0 items-center rounded-xl bg-sky-600 px-3 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-60"
                >
                  {libraryLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : "Filtrar"}
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto px-3 py-3 sm:px-4">
              {libraryLoading ? (
                <div className="flex min-h-[180px] items-center justify-center gap-2 text-xs text-slate-500">
                  <Loader2 className="h-4 w-4 animate-spin text-sky-600" />
                  <span>Carregando seu acervo visual...</span>
                </div>
              ) : libraryItems.length === 0 ? (
                <div className="flex min-h-[200px] flex-col items-center justify-center gap-2 text-center">
                  <Archive className="h-8 w-8 text-slate-300 dark:text-[#484F58]" />
                  <p className="text-xs font-semibold text-slate-700 dark:text-[#F0F6FC]">
                    Nenhuma imagem encontrada no seu acervo
                  </p>
                  <p className="max-w-xs text-[11.5px] text-slate-500 dark:text-[#9BA3B0]">
                    Toda imagem que você inserir pela busca ou por print ficará salva aqui para reuso instantâneo.
                  </p>
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-2.5 md:grid-cols-4">
                  {libraryItems.map((lib) => {
                    const isBusy = quickApplyingUrl === lib.image_url;
                    return (
                      <div
                        key={lib.id}
                        className={`group relative flex flex-col overflow-hidden rounded-xl border transition ${
                          lib.context_match
                            ? "border-emerald-400/70 bg-white dark:border-emerald-500/40 dark:bg-[#0D1117]"
                            : "border-slate-200 bg-white hover:border-sky-400/70 dark:border-white/10 dark:bg-[#0D1117]"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            void handleDeleteLibraryItem(lib.id);
                          }}
                          title="Remover do Meu Acervo"
                          aria-label="Remover do Meu Acervo"
                          className="absolute left-1.5 top-1.5 z-10 flex h-6 w-6 items-center justify-center rounded-lg bg-slate-900/65 text-white opacity-75 transition hover:bg-rose-600 sm:opacity-0 sm:group-hover:opacity-100"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          disabled={applying}
                          onClick={() =>
                            void applySingleItemDirectly({
                              image_url: lib.image_url,
                              thumb_url: lib.thumb_url,
                              title: lib.title,
                              source: lib.source,
                              caption: lib.caption || lib.title,
                            })
                          }
                          className="flex min-w-0 flex-1 flex-col text-left"
                        >
                          <div className="relative h-32 w-full shrink-0 overflow-hidden border-b border-slate-100 bg-white sm:h-36 dark:border-slate-200/20 dark:bg-slate-100">
                            <img
                              src={lib.thumb_url || lib.image_url}
                              alt={lib.title}
                              loading="lazy"
                              className="absolute inset-0 m-auto max-h-[calc(100%-10px)] max-w-[calc(100%-10px)] rounded object-contain"
                            />
                            {lib.context_match && (
                              <span className="absolute bottom-1 left-1 rounded-md bg-emerald-600/90 px-1.5 py-0.5 text-[9.5px] font-bold text-white">
                                Combina com o card
                              </span>
                            )}
                            <span className="absolute right-1.5 top-1.5 inline-flex items-center gap-0.5 rounded-lg bg-emerald-600/90 px-2 py-1 text-[10px] font-bold text-white shadow-sm">
                              {isBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <><Zap className="h-3 w-3" /> Usar</>}
                            </span>
                          </div>
                          <div className="w-full space-y-0.5 px-2 py-1.5">
                            <div className="truncate text-[11px] font-semibold text-slate-800 dark:text-[#F0F6FC]">
                              {lib.title}
                            </div>
                            <div className="truncate text-[10px] text-slate-500 dark:text-[#9BA3B0]">
                              {lib.uses > 1 ? `Usada ${lib.uses}×` : lib.card_topic || lib.source}
                            </div>
                          </div>
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </>
        )}

        {/* Barra inferior fixa (mostrada na aba Buscar; na aba Acervo mostra seletor de posição) */}
        {activeTab !== "paste" && (
          <div className="shrink-0 border-t border-slate-200 bg-white px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5 sm:px-4 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
            {activeTab === "search" && selectedList.length > 0 && (
              <div className="mb-2.5 space-y-2 rounded-xl border border-emerald-200/80 bg-emerald-50/50 p-2.5 dark:border-emerald-500/25 dark:bg-emerald-950/20">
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
                      {captionsOpen ? <ChevronDown className="h-3 w-3" /> : <ChevronUp className="h-3 w-3" />}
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
                          placeholder="Legenda opcional da imagem..."
                          className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC]"
                        />
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Seletor de posição sempre acessível de forma compacta */}
            <div className="mb-2 grid grid-cols-4 gap-1" role="group" aria-label="Onde inserir a imagem">
              {PLACEMENT_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => handleChangePlacement(opt.id)}
                  aria-pressed={placement === opt.id}
                  className={`truncate rounded-lg border px-1 py-1 text-center text-[10.5px] font-semibold transition sm:px-2.5 sm:text-[11px] ${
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

            {placement === "auto" && activeTab === "search" && selectedList.length > 0 && (
              <input
                type="text"
                value={instruction}
                onChange={(e) => setInstruction(e.target.value)}
                placeholder="Opcional: ex. logo abaixo da conduta..."
                className="mb-2 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC]"
              />
            )}

            <div className="flex items-center justify-between gap-2">
              <span className="min-w-0 truncate text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                {activeTab === "library"
                  ? "Toque em qualquer imagem para inserir no card"
                  : selectedList.length === 0
                  ? "⚡ 1 clique insere · toque no card para selecionar várias"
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
                {activeTab === "search" && (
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
                )}
              </div>
            </div>
          </div>
        )}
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
                  {previewItem.ai_reason && <span> · {previewItem.ai_reason}</span>}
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
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    toggleSelect(previewItem);
                    setPreviewItem(null);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                    previewIsSelected
                      ? "bg-rose-600 text-white hover:bg-rose-700"
                      : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  }`}
                >
                  {previewIsSelected ? (
                    <>
                      <X className="h-3.5 w-3.5" />
                      Remover
                    </>
                  ) : (
                    <>
                      <Check className="h-3.5 w-3.5" />
                      Selecionar
                    </>
                  )}
                </button>
                <button
                  type="button"
                  disabled={applying}
                  onClick={() => {
                    const target = previewItem;
                    setPreviewItem(null);
                    void applySingleItemDirectly({
                      image_url: target.image_url,
                      thumb_url: target.thumb_url,
                      page_url: target.page_url,
                      title: target.title,
                      source: target.source,
                      caption: buildCleanCaption(activeSuggestion?.label, target.title),
                    });
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  <Zap className="h-3.5 w-3.5" />
                  Inserir agora
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
