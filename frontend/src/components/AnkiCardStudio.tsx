import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
} from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  Clipboard,
  Cloud,
  Code2,
  Copy,
  Download,
  Edit3,
  Eye,
  FileText,
  Folder,
  Image as ImageIcon,
  ImagePlus,
  Layers,
  Loader2,
  MoreHorizontal,
  Paperclip,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  Stethoscope,
  Tag,
  Trash2,
  Wand2,
  X,
} from "lucide-react";
import {
  appendGeneratedCardsToDrafts,
  cardHasContent,
  DEFAULT_STUDIO_DECK,
  loadStudioState,
  markDraftsSaved,
  mergeUniqueDecks,
  normalizeDraftCard,
  parseTagsInput,
  resolveGenerateActionLabel,
  saveStudioState,
  summarizeDrafts,
  type StudioDraftCard,
  type StudioMode,
} from "../lib/ankiCreateStudio";
import { checkAnkiLocal, getAnkiDecks, normalizeDeckPath, normalizeTagList, sendCardsToAnki } from "../lib/ankiLocal";
import { getAnkiStudyDayKey } from "../lib/ankiReview";
import { api, extractAiMeta, formatAiMeta, type AiMeta, type StudyMode } from "../lib/api";
import type { PerguntaPendente, V4Card } from "../lib/types";
import { AiTelemetryDetails } from "./AiTelemetryDetails";
import { CardMediaField } from "./CardMediaField";
import { FlashcardV4Preview } from "./FlashcardV4Preview";
import { BatchMedicalImageModal } from "./BatchMedicalImageModal";
import { MedicalImageModal } from "./MedicalImageModal";
import { PerguntasCard } from "./PerguntasCard";
import { VisualCardField } from "./VisualCardField";

interface AnkiCardStudioProps {
  dark: boolean;
  cardDark: boolean;
  ankiUrl: string;
  studyMode: StudyMode;
  knownDecks: string[];
  prefillText: string;
  prefillTag: string;
  onClearPrefill: () => void;
  onQueueChange: () => void;
  onGoToSync?: () => void;
}

interface PdfChunkItem {
  index: number;
  title: string;
  text: string;
  chars: number;
}

const AI_QUICK_REFINEMENTS = [
  "Deixar mais curto e direto",
  "Deixar mais didático",
  "Adicionar macete ou mnemônico",
  "Destacar pegadinha de prova",
];

const QTY_PRESETS = [1, 3, 6, 10];
const GABARITO_OPTIONS = ["", "A", "B", "C", "D", "E"];

function formatAnkiConnectError(err: unknown, prefix: string): string {
  const msg = (err as Error)?.message || String(err || "");
  if (
    (err instanceof DOMException && err.name === "AbortError") ||
    /failed to fetch|networkerror|load failed|fetch|econnrefused|err_connection_refused|aborted/i.test(msg)
  ) {
    return "AnkiConnect não encontrado neste dispositivo. Salve na Fila da Nuvem e sincronize depois pelo PC.";
  }
  return `${prefix}: ${msg}`;
}

export function AnkiCardStudio({
  dark,
  cardDark,
  ankiUrl,
  studyMode,
  knownDecks,
  prefillText,
  prefillTag,
  onClearPrefill,
  onQueueChange,
  onGoToSync,
}: AnkiCardStudioProps) {
  const initialPersisted = useMemo(() => loadStudioState(knownDecks[0] || DEFAULT_STUDIO_DECK), []);

  // Modo principal: "ai" (unificado: texto, tema, print de questão, PDF/slides) ou "manual"
  const [mode, setMode] = useState<StudioMode>("ai");

  // Destino sempre claro no topo
  const [deckDest, setDeckDest] = useState<string>(initialPersisted.deck);
  const [tagsList, setTagsList] = useState<string[]>(initialPersisted.tags);
  const [tagDraft, setTagDraft] = useState("");
  const [collectionDecks, setCollectionDecks] = useState<string[]>([]);
  const [collectionTags, setCollectionTags] = useState<string[]>([]);
  const [localDecks, setLocalDecks] = useState<string[]>([]);
  const [ankiOnline, setAnkiOnline] = useState(false);
  const [checkingAnki, setCheckingAnki] = useState(false);

  // Compositor IA unificado
  const [promptText, setPromptText] = useState("");
  const [extraFocus, setExtraFocus] = useState("");
  const [showFocusField, setShowFocusField] = useState(false);
  const [qtd, setQtd] = useState(3);
  const [fromNotionBanner, setFromNotionBanner] = useState(false);

  // Anexo de imagem (questão / print)
  const [qFile, setQFile] = useState<File | null>(null);
  const [qPreviewUrl, setQPreviewUrl] = useState("");
  const [qZoomOpen, setQZoomOpen] = useState(false);
  const [qGab, setQGab] = useState("");
  const [qInfo, setQInfo] = useState<{ gab: string; raciocinio: string } | null>(null);
  const [qPerguntas, setQPerguntas] = useState<PerguntaPendente[]>([]);

  // Anexo de documento (PDF / DOCX / PPTX / MD / TXT / HTML)
  const [docFilename, setDocFilename] = useState("");
  const [docTotalChars, setDocTotalChars] = useState(0);
  const [pdfChunks, setPdfChunks] = useState<PdfChunkItem[]>([]);
  const [pdfSelected, setPdfSelected] = useState<number[]>([]);
  const [parsingDoc, setParsingDoc] = useState(false);
  const [dragOver, setDragOver] = useState(false);

  // Compositor Manual
  const [manualFront, setManualFront] = useState("");
  const [manualBack, setManualBack] = useState("");
  const [manualSyncVer, setManualSyncVer] = useState(1);
  const [manualHtmlMode, setManualHtmlMode] = useState(false);
  const [manualPreviewOpen, setManualPreviewOpen] = useState(false);
  const [manualPolishing, setManualPolishing] = useState(false);
  const [manualSaving, setManualSaving] = useState(false);
  const [manualMedImgOpen, setManualMedImgOpen] = useState(false);

  // Bancada de produção (persistida em localStorage)
  const [drafts, setDrafts] = useState<StudioDraftCard[]>(initialPersisted.drafts);
  const [workbenchFilter, setWorkbenchFilter] = useState<"all" | "pending">("all");
  const [editingDraftId, setEditingDraftId] = useState<string | null>(null);
  const [editHtmlMode, setEditHtmlMode] = useState(false);
  const [editSyncVer, setEditSyncVer] = useState(1);
  const [aiPanelDraftId, setAiPanelDraftId] = useState<string | null>(null);
  const [draftMenuId, setDraftMenuId] = useState<string | null>(null);
  const [aiInstrById, setAiInstrById] = useState<Record<string, string>>({});
  const [snippetById, setSnippetById] = useState<Record<string, string>>({});
  const [busyCardId, setBusyCardId] = useState<string | null>(null);
  const [medImgDraftId, setMedImgDraftId] = useState<string | null>(null);
  const [batchImgOpen, setBatchImgOpen] = useState(false);
  const [confirmClearAll, setConfirmClearAll] = useState(false);

  useEffect(() => {
    if (!draftMenuId) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target?.closest("[data-draft-menu]")) {
        setDraftMenuId(null);
      }
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [draftMenuId]);

  // Envio & Exportação
  const [dispatching, setDispatching] = useState(false);
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [exportText, setExportText] = useState("");
  const [exportNote, setExportNote] = useState("");
  const [copiedExport, setCopiedExport] = useState(false);

  // Feedback e execução de IA
  const [generating, setGenerating] = useState(false);
  const [elapsedS, setElapsedS] = useState(0);
  const [aiMeta, setAiMeta] = useState<AiMeta | null>(null);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");
  const [showSyncLink, setShowSyncLink] = useState(false);

  const imageInputRef = useRef<HTMLInputElement | null>(null);
  const docInputRef = useRef<HTMLInputElement | null>(null);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);
  const workbenchRef = useRef<HTMLDivElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const cancelledRef = useRef(false);

  // Persiste baralho, tags e rascunhos da bancada automaticamente
  useEffect(() => {
    saveStudioState({
      version: 1,
      deck: deckDest,
      tags: tagsList,
      drafts,
    });
  }, [deckDest, tagsList, drafts]);

  // Limpa ObjectURL ao trocar imagem
  useEffect(() => {
    return () => {
      if (qPreviewUrl) URL.revokeObjectURL(qPreviewUrl);
    };
  }, [qPreviewUrl]);

  // Timer de progresso durante geração IA
  useEffect(() => {
    if (!generating) {
      setElapsedS(0);
      return;
    }
    const started = Date.now();
    const id = window.setInterval(() => {
      setElapsedS(Math.max(1, Math.round((Date.now() - started) / 1000)));
    }, 500);
    return () => window.clearInterval(id);
  }, [generating]);

  // Fecha menu de exportação ao clicar fora
  useEffect(() => {
    if (!exportMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target as Node)) {
        setExportMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [exportMenuOpen]);

  // Carrega baralhos/tags da coleção + checa Anki Desktop local ao montar
  const refreshAnkiStatus = useCallback(async () => {
    setCheckingAnki(true);
    try {
      const st = await checkAnkiLocal(ankiUrl);
      setAnkiOnline(st.online);
      if (st.online) {
        const decks = await getAnkiDecks(ankiUrl).catch(() => []);
        if (decks.length) setLocalDecks(decks);
      }
    } finally {
      setCheckingAnki(false);
    }
  }, [ankiUrl]);

  useEffect(() => {
    void refreshAnkiStatus();
    api
      .getCollection({ limit: 1 })
      .then((res) => {
        if (Array.isArray(res.decks)) setCollectionDecks(res.decks);
        if (Array.isArray(res.tags)) setCollectionTags(res.tags);
      })
      .catch(() => {
        // segue normalmente mesmo sem coleção carregada
      });
  }, [refreshAnkiStatus]);

  // Recebe conteúdo vindo da aba Notion
  useEffect(() => {
    if (!prefillText) return;
    setMode("ai");
    setPromptText(prefillText);
    setQFile(null);
    setQPreviewUrl("");
    setPdfChunks([]);
    setPdfSelected([]);
    setDocFilename("");
    if (prefillTag) {
      setTagsList((prev) => normalizeTagList([...prev, ...parseTagsInput(prefillTag)]));
    }
    setQtd(6);
    setFromNotionBanner(true);
    setError("");
    onClearPrefill();
  }, [prefillText, prefillTag, onClearPrefill]);

  const availableDecks = useMemo(
    () => mergeUniqueDecks(knownDecks, collectionDecks, localDecks, [deckDest]),
    [knownDecks, collectionDecks, localDecks, deckDest]
  );

  const summary = useMemo(() => summarizeDrafts(drafts), [drafts]);

  const visibleDrafts = useMemo(
    () => (workbenchFilter === "pending" ? drafts.filter((d) => d.status === "pending") : drafts),
    [drafts, workbenchFilter]
  );

  // Volta para filtro "all" automaticamente se não houver mais pendentes
  useEffect(() => {
    if (workbenchFilter === "pending" && summary.pending === 0 && summary.saved > 0) {
      setWorkbenchFilter("all");
    }
  }, [workbenchFilter, summary.pending, summary.saved]);

  const clearFeedback = () => {
    setError("");
    setOkMsg("");
    setShowSyncLink(false);
  };

  const commitTagDraft = (rawValue = tagDraft) => {
    const parsed = parseTagsInput(rawValue);
    if (!parsed.length) return;
    setTagsList((prev) => normalizeTagList([...prev, ...parsed]));
    setTagDraft("");
  };

  const removeTagChip = (tag: string) => {
    setTagsList((prev) => prev.filter((t) => t !== tag));
  };

  const attachImageFile = useCallback((file: File) => {
    if (!file.type.startsWith("image/")) {
      setError("Selecione um arquivo de imagem válido (PNG, JPG ou WebP).");
      return;
    }
    setError("");
    setQFile(file);
    setQPreviewUrl(URL.createObjectURL(file));
    setQPerguntas([]);
    setQInfo(null);
    // Limpa documento se havia um anexado para manter origem única e clara
    setPdfChunks([]);
    setPdfSelected([]);
    setDocFilename("");
    setDocTotalChars(0);
    setQtd((prev) => (prev > 8 ? 3 : prev));
  }, []);

  const attachDocumentFile = useCallback(async (file: File) => {
    setError("");
    setParsingDoc(true);
    try {
      const res = await api.pdfChunks(file);
      setQFile(null);
      setQPreviewUrl("");
      setQPerguntas([]);
      setQInfo(null);
      setDocFilename(res.filename || file.name);
      setDocTotalChars(res.total_chars || 0);
      setPdfChunks(res.chunks || []);
      setPdfSelected(res.chunks?.length ? [res.chunks[0].index] : []);
      if (!res.chunks?.length) {
        setError("Não foi possível extrair seções legíveis deste arquivo.");
      }
    } catch (e) {
      setError((e as Error).message || "Falha ao ler arquivo.");
    } finally {
      setParsingDoc(false);
    }
  }, []);

  const handleComposerPaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const items = Array.from(e.clipboardData?.items || [])
      .filter((it) => it.type.startsWith("image/"))
      .map((it) => it.getAsFile())
      .filter((f): f is File => Boolean(f));
    const files = items.length
      ? items
      : Array.from(e.clipboardData?.files || []).filter((f) => f.type.startsWith("image/"));
    if (files.length > 0) {
      e.preventDefault();
      attachImageFile(files[0]);
    }
  };

  const handleComposerDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer?.files?.[0];
    if (!file) return;
    if (file.type.startsWith("image/")) {
      attachImageFile(file);
    } else if (/\.(pdf|docx|pptx|html?|md|txt)$/i.test(file.name)) {
      void attachDocumentFile(file);
    } else {
      setError("Formato não suportado. Use imagem (PNG/JPG/WebP) ou PDF, DOCX, PPTX, HTML, MD, TXT.");
    }
  };

  const handleImageFileInput = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) attachImageFile(file);
    e.target.value = "";
  };

  const handleDocFileInput = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) void attachDocumentFile(file);
    e.target.value = "";
  };

  const cancelAi = () => {
    cancelledRef.current = true;
    abortRef.current?.abort();
  };

  const createAbortSignal = () => {
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    cancelledRef.current = false;
    return ctrl.signal;
  };

  const defaultTagString = useMemo(() => tagsList.join(" "), [tagsList]);

  const actionMeta = useMemo(
    () =>
      resolveGenerateActionLabel({
        hasImage: Boolean(qFile),
        selectedDocChunks: pdfSelected.length,
        textInput: promptText,
        qtd,
        busy: generating,
        elapsedS,
      }),
    [qFile, pdfSelected.length, promptText, qtd, generating, elapsedS]
  );

  const scrollToWorkbench = () => {
    requestAnimationFrame(() => {
      workbenchRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  };

  const runAiGenerate = async (respostas?: Record<string, string>, forcar = false) => {
    if (generating || parsingDoc) return;
    if (!actionMeta.canGenerate) return;
    clearFeedback();
    setExportText("");
    setExportNote("");
    setGenerating(true);

    const signal = createAbortSignal();
    const effDeck = normalizeDeckPath(deckDest) || DEFAULT_STUDIO_DECK;

    try {
      if (qFile) {
        const fd = new FormData();
        fd.append("image", qFile);
        fd.append("gabarito_informado", qGab.trim());
        fd.append("foco_usuario", promptText.trim());
        fd.append("qtd", String(Math.max(1, Math.min(8, qtd))));
        fd.append("default_tag", defaultTagString);
        fd.append("study_mode", studyMode);
        fd.append("respostas_json", JSON.stringify(respostas || {}));
        fd.append("forcar_continuar", String(forcar));

        const env = await api.generateQuestion(fd, { signal });
        const meta = extractAiMeta(env);
        if (meta) setAiMeta(meta);
        setQPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setQInfo({
          gab: env.dados.gabarito_identificado,
          raciocinio: env.dados.raciocinio_curto,
        });
        const newCards = env.dados.cards || [];
        if (newCards.length > 0) {
          setDrafts((prev) => appendGeneratedCardsToDrafts(prev, newCards, effDeck, tagsList));
          setWorkbenchFilter("all");
          const metaStr = formatAiMeta(meta);
          setOkMsg(
            `${newCards.length} card(s) adicionado(s) à bancada${metaStr ? ` · ${metaStr}` : ""}. Revise e clique em salvar.`
          );
          scrollToWorkbench();
        } else if (!env.aguardando_respostas) {
          setError(env.avisos?.[0] || "A IA não retornou cards para esta imagem.");
        }
      } else {
        const isDoc = pdfChunks.length > 0 && pdfSelected.length > 0;
        const sourceText = isDoc
          ? pdfChunks
              .filter((c) => pdfSelected.includes(c.index))
              .map((c) => c.text)
              .join("\n\n")
          : promptText.trim();
        const focoUsuario = isDoc ? promptText.trim() : extraFocus.trim();

        const env = await api.generateCards(
          {
            source_text: sourceText,
            qtd: Math.max(1, Math.min(20, qtd)),
            foco_usuario: focoUsuario,
            default_tag: defaultTagString,
            study_mode: studyMode,
          },
          { signal }
        );
        const meta = extractAiMeta(env);
        if (meta) setAiMeta(meta);
        setQPerguntas([]);
        setQInfo(null);
        const newCards = env.dados.cards || [];
        if (newCards.length > 0) {
          setDrafts((prev) => appendGeneratedCardsToDrafts(prev, newCards, effDeck, tagsList));
          setWorkbenchFilter("all");
          const metaStr = formatAiMeta(meta);
          setOkMsg(
            `${newCards.length} card(s) adicionado(s) à bancada${metaStr ? ` · ${metaStr}` : ""}. Revise e clique em salvar.`
          );
          scrollToWorkbench();
        } else {
          setError(env.avisos?.[0] || "Nenhum card retornado. Tente detalhar um pouco mais o conteúdo.");
        }
      }
    } catch (e) {
      if (cancelledRef.current || (e instanceof DOMException && e.name === "AbortError")) {
        setError("Geração cancelada.");
      } else {
        setError((e as Error).message || "Erro ao gerar cards.");
      }
    } finally {
      abortRef.current = null;
      setGenerating(false);
    }
  };

  // === MODO MANUAL ===
  const manualHasContent = cardHasContent({ frente: manualFront, verso: manualBack });

  const buildManualV4Card = (): V4Card => {
    const effDeck = normalizeDeckPath(deckDest) || DEFAULT_STUDIO_DECK;
    return {
      frente: manualFront.trim(),
      verso: manualBack.trim(),
      tags: [...tagsList],
      deck: effDeck,
      origem: "Manual",
      export_line: `${manualFront.trim()} | ${manualBack.trim()}`,
    };
  };

  const resetManualForm = () => {
    setManualFront("");
    setManualBack("");
    setManualSyncVer((v) => v + 1);
  };

  const handleManualAddToWorkbench = () => {
    if (!manualHasContent) {
      setError("Preencha pelo menos a Frente do card.");
      return;
    }
    clearFeedback();
    const effDeck = normalizeDeckPath(deckDest) || DEFAULT_STUDIO_DECK;
    const item = normalizeDraftCard(buildManualV4Card(), effDeck, tagsList);
    setDrafts((prev) => [item, ...prev.map((d) => ({ ...d, isRecent: false }))]);
    resetManualForm();
    setOkMsg("Card adicionado à bancada abaixo.");
    scrollToWorkbench();
  };

  const handleManualSaveDirect = async () => {
    if (!manualHasContent || manualSaving) {
      if (!manualHasContent) setError("Preencha pelo menos a Frente do card.");
      return;
    }
    clearFeedback();
    setManualSaving(true);
    const effDeck = normalizeDeckPath(deckDest) || DEFAULT_STUDIO_DECK;
    const card = buildManualV4Card();
    try {
      if (ankiOnline) {
        try {
          const res = await sendCardsToAnki(ankiUrl, [card], effDeck);
          if (res.added > 0) {
            setOkMsg(
              `Card enviado direto para "${effDeck}"${res.synced ? " · AnkiWeb sincronizado." : "."}`
            );
            resetManualForm();
            return;
          }
          if (res.skipped > 0) {
            setError("Este card já existe nesse baralho do Anki (duplicado ignorado).");
            return;
          }
        } catch {
          setAnkiOnline(false);
          // Fallback transparente para Fila da Nuvem se o Anki Desktop desconectou
        }
      }
      const res = await api.enqueueNew([card], effDeck);
      onQueueChange();
      setOkMsg(`Card salvo na Fila da Nuvem ("${effDeck}" · ${res.total_novos} na fila).`);
      setShowSyncLink(true);
      resetManualForm();
    } catch (e) {
      setError((e as Error).message || "Não foi possível salvar o card.");
    } finally {
      setManualSaving(false);
    }
  };

  const handleManualPolishWithAi = async () => {
    if (!manualHasContent || manualPolishing) return;
    clearFeedback();
    setManualPolishing(true);
    try {
      const card = buildManualV4Card();
      const env = await api.optimizeCard({
        card,
        frente: card.frente,
        verso: card.verso,
        objetivo: "equilibrar",
        forcar_continuar: true,
        study_mode: studyMode,
      });
      const meta = extractAiMeta(env);
      if (meta) setAiMeta(meta);
      if (env.dados?.card) {
        setManualFront(env.dados.card.frente || manualFront);
        setManualBack(env.dados.card.verso || manualBack);
        if (env.dados.card.tags?.length) {
          setTagsList((prev) => normalizeTagList([...prev, ...(env.dados.card?.tags || [])]));
        }
        setManualSyncVer((v) => v + 1);
        setManualPreviewOpen(true);
        const metaStr = formatAiMeta(meta);
        setOkMsg(`Rascunho lapidado no padrão V4${metaStr ? ` · ${metaStr}` : ""}.`);
      } else {
        setError(env.avisos?.[0] || "A IA não retornou uma versão lapidada.");
      }
    } catch (e) {
      setError((e as Error).message || "Falha ao lapidar card.");
    } finally {
      setManualPolishing(false);
    }
  };

  // === AÇÕES NA BANCADA ===
  const updateDraft = (id: string, updater: (d: StudioDraftCard) => StudioDraftCard) => {
    setDrafts((prev) => prev.map((d) => (d.id === id ? updater(d) : d)));
  };

  const removeDraft = (id: string) => {
    setDrafts((prev) => prev.filter((d) => d.id !== id));
    if (editingDraftId === id) setEditingDraftId(null);
    if (aiPanelDraftId === id) setAiPanelDraftId(null);
  };

  const duplicateDraft = (item: StudioDraftCard) => {
    const copy = normalizeDraftCard(
      { ...item.card, tags: [...(item.card.tags || [])] },
      item.deck,
      []
    );
    setDrafts((prev) => {
      const idx = prev.findIndex((d) => d.id === item.id);
      if (idx < 0) return [copy, ...prev];
      const next = [...prev];
      next.splice(idx + 1, 0, copy);
      return next;
    });
  };

  const handleRefineDraft = async (item: StudioDraftCard, overrideInstr?: string) => {
    const instr = (overrideInstr ?? aiInstrById[item.id] ?? "").trim();
    const snippet = (snippetById[item.id] || "").trim();
    if (!instr && !snippet) return;
    clearFeedback();
    setBusyCardId(item.id);
    try {
      const env = await api.editCardSpec({
        card: item.card,
        frente: item.card.frente,
        verso: item.card.verso,
        trecho_selecionado: snippet,
        instruction: instr || "Aprimorar cirurgicamente este trecho",
        study_mode: studyMode,
      });
      const meta = extractAiMeta(env);
      if (meta) setAiMeta(meta);
      if (env.dados?.card) {
        updateDraft(item.id, (d) => ({
          ...d,
          status: "pending",
          selected: true,
          card: {
            ...env.dados.card,
            deck: d.deck,
            tags: env.dados.card.tags?.length ? normalizeTagList(env.dados.card.tags) : d.card.tags,
          },
        }));
        setAiInstrById((prev) => ({ ...prev, [item.id]: "" }));
        setSnippetById((prev) => ({ ...prev, [item.id]: "" }));
        const metaStr = formatAiMeta(meta);
        setOkMsg(`Card ajustado${metaStr ? ` · ${metaStr}` : ""}.`);
      }
    } catch (e) {
      setError((e as Error).message || "Falha ao ajustar card.");
    } finally {
      setBusyCardId(null);
    }
  };

  const dispatchDraftItems = async (items: StudioDraftCard[], target: "queue" | "anki") => {
    if (!items.length || dispatching) return;
    clearFeedback();
    setDispatching(true);
    const effFallbackDeck = normalizeDeckPath(deckDest) || DEFAULT_STUDIO_DECK;
    const payloadCards: V4Card[] = items.map((d) => ({
      ...d.card,
      deck: normalizeDeckPath(d.deck) || effFallbackDeck,
      tags: normalizeTagList(d.card.tags || []),
    }));
    const targetIds = items.map((d) => d.id);

    try {
      if (target === "anki") {
        const res = await sendCardsToAnki(ankiUrl, payloadCards, effFallbackDeck);
        setAnkiOnline(true);
        setDrafts((prev) => markDraftsSaved(prev, targetIds, "sent_anki"));
        const skippedMsg = res.skipped > 0 ? ` (${res.skipped} duplicado(s) ignorado(s))` : "";
        setOkMsg(
          `Enviado ao Anki Desktop: ${res.added} card(s) adicionado(s)${skippedMsg}${
            res.synced ? " · AnkiWeb sincronizado." : "."
          }`
        );
      } else {
        const res = await api.enqueueNew(payloadCards, effFallbackDeck);
        setDrafts((prev) => markDraftsSaved(prev, targetIds, "queued"));
        onQueueChange();
        setShowSyncLink(true);
        setOkMsg(
          `${res.added} card(s) salvo(s) na Fila da Nuvem (${res.total_novos} aguardando sincronização no Anki).`
        );
      }
    } catch (e) {
      if (target === "anki") {
        setAnkiOnline(false);
        setError(formatAnkiConnectError(e, "Não foi possível enviar ao Anki Desktop"));
      } else {
        setError((e as Error).message || "Erro ao salvar na Fila da Nuvem.");
      }
    } finally {
      setDispatching(false);
    }
  };

  const handleSaveSingleDraft = async (item: StudioDraftCard) => {
    await dispatchDraftItems([item], ankiOnline ? "anki" : "queue");
  };

  const selectedPendingItems = useMemo(
    () => drafts.filter((d) => d.status === "pending" && d.selected),
    [drafts]
  );

  const handleExportStrict = async (download: boolean) => {
    const source = selectedPendingItems.length > 0 ? selectedPendingItems : drafts;
    if (!source.length) return;
    setExportMenuOpen(false);
    clearFeedback();
    setDispatching(true);
    try {
      const res = await api.exportStrict(
        source.map((d) => d.card),
        false
      );
      setExportText(res.text);
      setExportNote(res.avisos.join(" "));
      if (res.exported === 0) {
        setError("Nenhum card válido para exportar em texto puro.");
        return;
      }
      if (download) {
        const blob = new Blob([res.text], { type: "text/plain;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `flashcards_v4_${getAnkiStudyDayKey()}.txt`;
        a.click();
        setOkMsg(`${res.exported} card(s) baixado(s) em .txt para o AnkiDroid.`);
      } else {
        setOkMsg(`${res.exported} card(s) pronto(s) no bloco de exportação abaixo.`);
      }
    } catch (e) {
      setError((e as Error).message || "Falha ao exportar cards.");
    } finally {
      setDispatching(false);
    }
  };

  const toggleSelectAllPending = () => {
    const allSelected = summary.pending > 0 && summary.selectedPending === summary.pending;
    setDrafts((prev) =>
      prev.map((d) => (d.status === "pending" ? { ...d, selected: !allSelected } : d))
    );
  };

  const clearSavedDrafts = () => {
    setDrafts((prev) => prev.filter((d) => d.status === "pending"));
  };

  const handleClearAllDrafts = () => {
    if (!confirmClearAll && summary.pending > 0) {
      setConfirmClearAll(true);
      window.setTimeout(() => setConfirmClearAll(false), 3500);
      return;
    }
    setDrafts([]);
    setEditingDraftId(null);
    setAiPanelDraftId(null);
    setQInfo(null);
    setExportText("");
    setExportNote("");
    setConfirmClearAll(false);
  };

  const activeMedImgDraft = useMemo(
    () => drafts.find((d) => d.id === medImgDraftId) || null,
    [drafts, medImgDraftId]
  );

  const surfaceCls =
    "rounded-2xl border border-slate-200/95 bg-white shadow-[0_4px_16px_-10px_rgba(15,23,42,0.14)] dark:border-white/[0.12] dark:bg-[#161B22] dark:shadow-[0_10px_24px_-12px_rgba(0,0,0,0.55)]";
  const inputCls =
    "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-white/[0.14] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";
  const subtleBtnCls =
    "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 active:scale-[0.98] dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#E6EDF3] dark:hover:bg-[#29323E]";

  const destinationSummaryLabel =
    summary.selectedDecks.length === 0
      ? normalizeDeckPath(deckDest) || DEFAULT_STUDIO_DECK
      : summary.selectedDecks.length === 1
      ? summary.selectedDecks[0]
      : `${summary.selectedDecks.length} baralhos`;

  return (
    <div className="mx-auto w-full max-w-3xl space-y-4 pb-10">
      {/* === 1. CABEÇALHO + DESTINO CLARO === */}
      <section className={`${surfaceCls} p-4 sm:p-5`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-base font-extrabold tracking-tight text-slate-950 sm:text-lg dark:text-[#F0F6FC]">
              Estúdio de Criação
            </h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-[#9BA3B0]">
              Crie cards individuais ou em lote — revise tudo antes de salvar no seu baralho.
            </p>
          </div>

          {/* Alternância simples: Com IA vs Manual (sem subabas confusas!) */}
          <div className="flex items-center gap-0.5 rounded-xl border border-slate-200/95 bg-slate-100/80 p-0.5 dark:border-white/[0.12] dark:bg-[#0D1117]">
            <button
              type="button"
              onClick={() => setMode("ai")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                mode === "ai"
                  ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  : "text-slate-600 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5 text-sky-500" />
              <span>Com IA</span>
            </button>
            <button
              type="button"
              onClick={() => setMode("manual")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                mode === "manual"
                  ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  : "text-slate-600 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              <Edit3 className="h-3.5 w-3.5 text-indigo-500" />
              <span>Manual</span>
            </button>
          </div>
        </div>

        {/* Destino: Baralho + Tags + Status do Anki */}
        <div className="mt-4 grid grid-cols-1 gap-3 border-t border-slate-100 pt-3.5 sm:grid-cols-12 dark:border-white/[0.08]">
          <div className="sm:col-span-6">
            <label
              htmlFor="studio-deck-input"
              className="mb-1 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-[#9BA3B0]"
            >
              <Folder className="h-3 w-3 text-sky-500" />
              <span>Baralho de destino</span>
            </label>
            <input
              id="studio-deck-input"
              list="studio-decks-datalist"
              value={deckDest}
              onChange={(e) => setDeckDest(e.target.value)}
              placeholder="Ex.: Residência Médica::Clínica Médica"
              className={`w-full rounded-xl border px-3 py-2 text-xs font-medium ${inputCls}`}
            />
            <datalist id="studio-decks-datalist">
              {availableDecks.map((d) => (
                <option key={d} value={d} />
              ))}
            </datalist>
          </div>

          <div className="sm:col-span-6">
            <div className="mb-1 flex items-center justify-between gap-2">
              <label
                htmlFor="studio-tag-input"
                className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-[#9BA3B0]"
              >
                <Tag className="h-3 w-3 text-indigo-500" />
                <span>Tags (opcional)</span>
              </label>
              <button
                type="button"
                onClick={() => void refreshAnkiStatus()}
                title={
                  ankiOnline
                    ? "Anki Desktop conectado via AnkiConnect — envio direto disponível"
                    : "Anki Desktop offline — cards serão salvos na Fila da Nuvem até o próximo Sync"
                }
                className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10.5px] font-semibold transition ${
                  ankiOnline
                    ? "bg-emerald-500/12 text-emerald-700 hover:bg-emerald-500/20 dark:text-emerald-300"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200/80 dark:bg-white/[0.07] dark:text-[#9BA3B0] dark:hover:bg-white/[0.12]"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    checkingAnki ? "animate-pulse bg-amber-400" : ankiOnline ? "bg-emerald-500" : "bg-sky-500"
                  }`}
                />
                <span>{ankiOnline ? "Anki Desktop online" : "Destino: Fila na nuvem"}</span>
              </button>
            </div>

            <div
              className={`flex min-h-[34px] flex-wrap items-center gap-1 rounded-xl border px-2 py-1 focus-within:border-sky-600 dark:focus-within:border-sky-400 ${inputCls}`}
            >
              {tagsList.map((tag) => (
                <span
                  key={tag}
                  className="inline-flex items-center gap-1 rounded-md bg-sky-500/12 px-2 py-0.5 text-[11px] font-semibold text-sky-800 dark:bg-sky-500/20 dark:text-sky-200"
                >
                  <span>#{tag}</span>
                  <button
                    type="button"
                    aria-label={`Remover tag ${tag}`}
                    onClick={() => removeTagChip(tag)}
                    className="opacity-70 hover:opacity-100"
                  >
                    <X className="h-2.5 w-2.5" />
                  </button>
                </span>
              ))}
              <input
                id="studio-tag-input"
                list="studio-tags-datalist"
                value={tagDraft}
                onChange={(e) => setTagDraft(e.target.value)}
                onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {
                  if (e.key === "Enter" || e.key === ",") {
                    e.preventDefault();
                    commitTagDraft();
                  } else if (e.key === "Backspace" && !tagDraft && tagsList.length > 0) {
                    setTagsList((prev) => prev.slice(0, -1));
                  }
                }}
                onBlur={() => {
                  if (tagDraft.trim()) commitTagDraft();
                }}
                placeholder={tagsList.length ? "Adicionar tag..." : "Ex.: cardio, insuficiencia_cardiaca"}
                className="min-w-[110px] flex-1 bg-transparent px-1 py-0.5 text-xs focus:outline-none"
              />
              <datalist id="studio-tags-datalist">
                {collectionTags.slice(0, 120).map((t) => (
                  <option key={t} value={t} />
                ))}
              </datalist>
            </div>
          </div>
        </div>
      </section>

      {/* === FEEDBACK DE ERRO / SUCESSO === */}
      {error && (
        <div
          role="alert"
          className="flex items-start justify-between gap-2 rounded-2xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200"
        >
          <span className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-500" />
            <span>{error}</span>
          </span>
          <button type="button" onClick={() => setError("")} className="shrink-0 opacity-70 hover:opacity-100">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {okMsg && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-950/45 dark:text-emerald-200">
          <span className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
            <span>{okMsg}</span>
          </span>
          <div className="flex items-center gap-2">
            {showSyncLink && onGoToSync && (
              <button
                type="button"
                onClick={onGoToSync}
                className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-700"
              >
                Abrir Sincronizar
              </button>
            )}
            <button type="button" onClick={() => setOkMsg("")} className="shrink-0 opacity-70 hover:opacity-100">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* === 2A. MODO COM IA (COMPOSITOR UNIFICADO) === */}
      {mode === "ai" && (
        <section
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={handleComposerDrop}
          className={`${surfaceCls} overflow-hidden transition ${
            dragOver ? "ring-2 ring-sky-500/70 border-sky-500" : ""
          }`}
        >
          {fromNotionBanner && (
            <div className="flex items-center justify-between gap-2 border-b border-sky-200/80 bg-sky-50/80 px-4 py-2 text-xs text-sky-900 dark:border-sky-500/30 dark:bg-sky-950/40 dark:text-sky-200">
              <span>Conteúdo trazido da aba Notion — ajuste a quantidade se quiser e clique em gerar.</span>
              <button
                type="button"
                onClick={() => setFromNotionBanner(false)}
                className="shrink-0 opacity-70 hover:opacity-100"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <div className="p-4 sm:p-5">
            {/* Anexo de imagem ativo (Questão / Print) */}
            {qFile && (
              <div className="mb-3 rounded-xl border border-sky-200/90 bg-sky-50/50 p-3 dark:border-sky-500/30 dark:bg-sky-950/25">
                <div className="flex flex-wrap items-start gap-3">
                  {qPreviewUrl && (
                    <button
                      type="button"
                      onClick={() => setQZoomOpen(true)}
                      title="Ampliar imagem"
                      className="group relative h-20 w-20 shrink-0 overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-white/[0.14]"
                    >
                      <img src={qPreviewUrl} alt="Questão anexada" className="h-full w-full object-cover" />
                      <span className="absolute inset-0 flex items-center justify-center bg-slate-950/0 text-[10px] font-bold text-white opacity-0 transition group-hover:bg-slate-950/45 group-hover:opacity-100">
                        Ver
                      </span>
                    </button>
                  )}

                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-xs font-bold text-slate-900 dark:text-[#F0F6FC]">
                          Foto / Print de questão anexado
                        </div>
                        <div className="truncate text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                          {qFile.name || "print_colado.png"}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          setQFile(null);
                          setQPreviewUrl("");
                          setQGab("");
                          setQPerguntas([]);
                          setQInfo(null);
                        }}
                        className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold text-slate-500 hover:bg-white/80 hover:text-red-600 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-red-400"
                      >
                        <X className="h-3.5 w-3.5" />
                        <span>Remover</span>
                      </button>
                    </div>

                    {/* Gabarito rápido em 1 clique */}
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[11px] font-semibold text-slate-600 dark:text-[#9BA3B0]">Gabarito:</span>
                      {GABARITO_OPTIONS.map((opt) => {
                        const active = qGab.toUpperCase() === opt;
                        return (
                          <button
                            key={opt || "auto"}
                            type="button"
                            onClick={() => setQGab(opt)}
                            className={`rounded-lg border px-2 py-0.5 text-[11px] font-bold transition ${
                              active
                                ? "border-sky-600 bg-sky-600 text-white"
                                : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-white/[0.12] dark:bg-[#161B22] dark:text-[#E6EDF3]"
                            }`}
                          >
                            {opt || "Auto"}
                          </button>
                        );
                      })}
                      <input
                        value={GABARITO_OPTIONS.includes(qGab.toUpperCase()) ? "" : qGab}
                        onChange={(e) => setQGab(e.target.value)}
                        placeholder="Outro..."
                        className={`h-6 w-24 rounded-lg border px-2 text-[11px] ${inputCls}`}
                      />
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* Anexo de documento ativo (PDF / Slides / DOCX) */}
            {(parsingDoc || pdfChunks.length > 0) && (
              <div className="mb-3 rounded-xl border border-indigo-200/90 bg-indigo-50/40 p-3 dark:border-indigo-500/30 dark:bg-indigo-950/20">
                {parsingDoc ? (
                  <div className="flex items-center gap-2 py-2 text-xs font-medium text-indigo-800 dark:text-indigo-200">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <span>Lendo documento e separando seções...</span>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <FileText className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" />
                        <div className="min-w-0">
                          <div className="truncate text-xs font-bold text-slate-900 dark:text-[#F0F6FC]">
                            {docFilename}
                          </div>
                          <div className="text-[11px] text-slate-500 tabular-nums dark:text-[#9BA3B0]">
                            {pdfSelected.length} de {pdfChunks.length} seção(ões) selecionada(s) ·{" "}
                            {Math.round(docTotalChars / 100) / 10}k chars
                          </div>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            setPdfSelected(
                              pdfSelected.length === pdfChunks.length ? [] : pdfChunks.map((c) => c.index)
                            )
                          }
                          className={`rounded-lg border px-2 py-1 text-[11px] font-semibold ${subtleBtnCls}`}
                        >
                          {pdfSelected.length === pdfChunks.length ? "Desmarcar" : "Todas"}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setPdfChunks([]);
                            setPdfSelected([]);
                            setDocFilename("");
                            setDocTotalChars(0);
                          }}
                          className="rounded-lg px-2 py-1 text-[11px] font-semibold text-slate-500 hover:text-red-600 dark:text-[#9BA3B0] dark:hover:text-red-400"
                        >
                          Remover
                        </button>
                      </div>
                    </div>

                    <div className="max-h-36 space-y-1 overflow-y-auto pr-1">
                      {pdfChunks.map((c) => {
                        const checked = pdfSelected.includes(c.index);
                        return (
                          <button
                            key={c.index}
                            type="button"
                            onClick={() =>
                              setPdfSelected((prev) =>
                                checked ? prev.filter((x) => x !== c.index) : [...prev, c.index]
                              )
                            }
                            className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left text-xs transition ${
                              checked
                                ? "border-indigo-500 bg-white font-semibold text-slate-900 shadow-2xs dark:border-indigo-400 dark:bg-[#161B22] dark:text-[#F0F6FC]"
                                : "border-transparent bg-white/60 text-slate-600 hover:bg-white dark:bg-[#0D1117]/50 dark:text-[#9BA3B0] dark:hover:bg-[#161B22]"
                            }`}
                          >
                            <span className="flex min-w-0 items-center gap-2">
                              <span
                                className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] ${
                                  checked
                                    ? "border-indigo-600 bg-indigo-600 text-white"
                                    : "border-slate-300 dark:border-white/20"
                                }`}
                              >
                                {checked && <Check className="h-2.5 w-2.5" />}
                              </span>
                              <span className="truncate">
                                {c.index + 1}. {c.title}
                              </span>
                            </span>
                            <span className="shrink-0 text-[10.5px] tabular-nums text-slate-400">
                              {(c.chars / 1000).toFixed(1)}k
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Campo principal unificado: Tema, Resumo ou Orientação sobre anexo */}
            <textarea
              rows={qFile || pdfChunks.length > 0 ? 2 : 4}
              value={promptText}
              onChange={(e) => setPromptText(e.target.value)}
              onPaste={handleComposerPaste}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && actionMeta.canGenerate) {
                  e.preventDefault();
                  void runAiGenerate();
                }
              }}
              placeholder={
                qFile
                  ? "Opcional: qual ponto da questão você quer focar? (ex.: conduta inicial, pegadinha da alternativa B...)"
                  : pdfChunks.length > 0
                  ? "Opcional: orientação específica sobre as seções selecionadas (ex.: focar em critérios diagnósticos e doses)..."
                  : "Digite um tema (ex.: Manejo da pré-eclâmpsia), cole seu resumo/anotação ou pressione Ctrl+V para colar a foto de uma questão..."
              }
              className={`w-full resize-y rounded-xl border px-3.5 py-3 text-sm leading-relaxed ${inputCls}`}
            />

            {/* Foco extra opcional (somente quando digitando texto/tema sem anexo) */}
            {!qFile && pdfChunks.length === 0 && showFocusField && (
              <div className="mt-2 flex items-center gap-2">
                <input
                  value={extraFocus}
                  onChange={(e) => setExtraFocus(e.target.value)}
                  placeholder="Foco opcional (ex.: conduta na emergência, valores de corte, pegadinhas de banca...)"
                  className={`flex-1 rounded-xl border px-3 py-1.5 text-xs ${inputCls}`}
                />
                <button
                  type="button"
                  onClick={() => {
                    setExtraFocus("");
                    setShowFocusField(false);
                  }}
                  className="rounded-lg p-1.5 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                  aria-label="Ocultar foco opcional"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {/* Barra de controles: Anexos + Quantidade + Botão Gerar */}
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={generating || parsingDoc}
                  onClick={() => imageInputRef.current?.click()}
                  title="Anexar foto ou print de questão (também aceita Ctrl+V no texto)"
                  className={`inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
                    qFile
                      ? "border-sky-500 bg-sky-50 text-sky-800 dark:border-sky-400/60 dark:bg-sky-950/50 dark:text-sky-200"
                      : subtleBtnCls
                  }`}
                >
                  <ImageIcon className="h-3.5 w-3.5 text-sky-500" />
                  <span>Foto de questão</span>
                </button>
                <input
                  ref={imageInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="hidden"
                  onChange={handleImageFileInput}
                />

                <button
                  type="button"
                  disabled={generating || parsingDoc}
                  onClick={() => docInputRef.current?.click()}
                  title="Enviar PDF, DOCX, PPTX, HTML, MD ou TXT"
                  className={`inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
                    pdfChunks.length > 0
                      ? "border-indigo-500 bg-indigo-50 text-indigo-800 dark:border-indigo-400/60 dark:bg-indigo-950/50 dark:text-indigo-200"
                      : subtleBtnCls
                  }`}
                >
                  <Paperclip className="h-3.5 w-3.5 text-indigo-500" />
                  <span>PDF / Slides</span>
                </button>
                <input
                  ref={docInputRef}
                  type="file"
                  accept=".pdf,.docx,.pptx,.html,.htm,.md,.txt"
                  className="hidden"
                  onChange={handleDocFileInput}
                />

                {!qFile && pdfChunks.length === 0 && !showFocusField && (
                  <button
                    type="button"
                    onClick={() => setShowFocusField(true)}
                    className="inline-flex items-center gap-1 rounded-xl px-2 py-1.5 text-[11.5px] font-medium text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                  >
                    <Plus className="h-3 w-3" />
                    <span>Foco</span>
                  </button>
                )}
              </div>

              {/* Seletor de Quantidade (1 = individual, 3/6/10 = lote) */}
              <div className="flex items-center gap-1.5">
                <span className="text-[11px] font-semibold text-slate-500 dark:text-[#9BA3B0]">Qtd:</span>
                <div className="flex items-center gap-0.5 rounded-xl border border-slate-200 bg-slate-50 p-0.5 dark:border-white/[0.12] dark:bg-[#0D1117]">
                  {(qFile ? [1, 3, 5, 8] : QTY_PRESETS).map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      disabled={generating}
                      onClick={() => setQtd(preset)}
                      className={`rounded-lg px-2 py-1 text-[11px] font-bold tabular-nums transition ${
                        qtd === preset
                          ? "bg-slate-950 text-white shadow-2xs dark:bg-sky-500 dark:text-slate-950"
                          : "text-slate-600 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                      }`}
                    >
                      {preset === 1 ? "1 card" : preset}
                    </button>
                  ))}
                  <input
                    type="number"
                    aria-label="Quantidade personalizada de cards"
                    min={1}
                    max={qFile ? 8 : 20}
                    value={qtd}
                    disabled={generating}
                    onChange={(e) => {
                      const n = parseInt(e.target.value, 10);
                      if (Number.isFinite(n)) setQtd(Math.max(1, Math.min(qFile ? 8 : 20, n)));
                    }}
                    className="w-11 rounded-lg bg-transparent px-1.5 py-1 text-center text-[11px] font-bold tabular-nums text-slate-800 focus:bg-white focus:outline-none dark:text-[#F0F6FC] dark:focus:bg-[#161B22]"
                  />
                </div>
              </div>
            </div>

            {/* Botão Principal de Geração + Cancelar */}
            <div className="mt-3.5 flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={!actionMeta.canGenerate || parsingDoc}
                onClick={() => void runAiGenerate()}
                className="flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-bold text-white shadow-xs transition hover:bg-slate-800 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-45 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
              >
                {generating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4" />
                )}
                <span>{actionMeta.label}</span>
              </button>

              {generating && (
                <button
                  type="button"
                  onClick={cancelAi}
                  className={`min-h-[44px] rounded-xl border px-3.5 text-xs font-semibold ${subtleBtnCls}`}
                >
                  Cancelar
                </button>
              )}
            </div>

            {/* Rodapé discreto com atalho e telemetria */}
            <div className="mt-2 flex flex-wrap items-start justify-between gap-2 text-[11px] text-slate-400 dark:text-[#7D8590]">
              <span>Aceita Ctrl+V de imagem, arrastar arquivo e Ctrl+Enter para gerar</span>
              {aiMeta && <AiTelemetryDetails meta={aiMeta} minimal />}
            </div>
          </div>
        </section>
      )}

      {/* === 2B. MODO MANUAL (CRIAÇÃO DIRETA DE 1 CARD) === */}
      {mode === "manual" && (
        <section className={`${surfaceCls} p-4 sm:p-5`}>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs font-bold text-slate-800 dark:text-[#E6EDF3]">
              Novo card individual
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setManualPreviewOpen((v) => !v)}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                  manualPreviewOpen
                    ? "border-sky-500 bg-sky-50 text-sky-800 dark:border-sky-400/60 dark:bg-sky-950/50 dark:text-sky-200"
                    : subtleBtnCls
                }`}
              >
                <Eye className="h-3 w-3" />
                <span>Prévia</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setManualHtmlMode((v) => !v);
                  setManualSyncVer((v) => v + 1);
                }}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                  manualHtmlMode
                    ? "border-indigo-500 bg-indigo-50 text-indigo-800 dark:border-indigo-400/60 dark:bg-indigo-950/50 dark:text-indigo-200"
                    : subtleBtnCls
                }`}
              >
                <Code2 className="h-3 w-3" />
                <span>HTML</span>
              </button>
            </div>
          </div>

          <div className="space-y-3.5">
            {manualHtmlMode ? (
              <>
                <CardMediaField
                  label="Frente (HTML)"
                  rows={3}
                  value={manualFront}
                  onChange={setManualFront}
                  className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputCls}`}
                />
                <CardMediaField
                  label="Verso (HTML)"
                  rows={4}
                  value={manualBack}
                  onChange={setManualBack}
                  className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputCls}`}
                />
              </>
            ) : (
              <>
                <VisualCardField
                  label="Frente (Pergunta)"
                  value={manualFront}
                  syncVersion={manualSyncVer}
                  dark={dark}
                  placeholder="Digite a pergunta ou o caso clínico curto..."
                  onChange={setManualFront}
                  onOpenMedicalImage={() => setManualMedImgOpen(true)}
                />
                <VisualCardField
                  label="Verso (Resposta)"
                  value={manualBack}
                  syncVersion={manualSyncVer}
                  dark={dark}
                  minHeightClass="min-h-[112px]"
                  placeholder="Digite a resposta direta, conduta ou explicação..."
                  onChange={setManualBack}
                  onOpenMedicalImage={() => setManualMedImgOpen(true)}
                />
              </>
            )}

            {manualPreviewOpen && manualHasContent && (
              <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-white/[0.08] dark:bg-[#0D1117]/60">
                <div className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-[#9BA3B0]">
                  Pré-visualização do card
                </div>
                <FlashcardV4Preview card={buildManualV4Card()} dark={cardDark} showBack />
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                disabled={!manualHasContent || manualSaving || manualPolishing}
                onClick={() => void handleManualSaveDirect()}
                className="inline-flex min-h-[42px] flex-1 items-center justify-center gap-2 rounded-xl bg-slate-950 px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:bg-slate-800 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-45 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
              >
                {manualSaving ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : ankiOnline ? (
                  <Send className="h-3.5 w-3.5" />
                ) : (
                  <Cloud className="h-3.5 w-3.5" />
                )}
                <span>
                  {manualSaving
                    ? "Salvando..."
                    : ankiOnline
                    ? "Salvar direto no Anki"
                    : "Salvar direto na Fila"}
                </span>
              </button>

              <button
                type="button"
                disabled={!manualHasContent || manualSaving || manualPolishing}
                onClick={handleManualAddToWorkbench}
                className={`inline-flex min-h-[42px] items-center justify-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-semibold transition disabled:opacity-45 ${subtleBtnCls}`}
              >
                <Layers className="h-3.5 w-3.5 text-sky-500" />
                <span>Colocar na bancada</span>
              </button>

              <button
                type="button"
                disabled={!manualHasContent || manualSaving || manualPolishing}
                onClick={() => void handleManualPolishWithAi()}
                title="Formatar e enriquecer seu rascunho no padrão Flashcard V4"
                className="inline-flex min-h-[42px] items-center justify-center gap-1.5 rounded-xl border border-indigo-300 bg-indigo-50/70 px-3.5 py-2 text-xs font-semibold text-indigo-800 transition hover:bg-indigo-100/80 disabled:opacity-45 dark:border-indigo-500/40 dark:bg-indigo-950/40 dark:text-indigo-200 dark:hover:bg-indigo-950/70"
              >
                {manualPolishing ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Wand2 className="h-3.5 w-3.5" />
                )}
                <span>{manualPolishing ? "Lapidando..." : "Lapidar com IA"}</span>
              </button>
            </div>
          </div>
        </section>
      )}

      {/* === PERGUNTAS DE CONFIRMAÇÃO (QUESTÃO AMBÍGUA) === */}
      <PerguntasCard
        perguntas={qPerguntas}
        loading={generating}
        onSubmit={(r) => void runAiGenerate(r, false)}
        onSkip={() => void runAiGenerate({}, true)}
      />

      {/* === INSIGHT DA QUESTÃO ANALISADA === */}
      {qInfo && (qInfo.gab || qInfo.raciocinio) && (
        <div className="flex items-start justify-between gap-3 rounded-2xl border border-amber-200/90 bg-amber-50/85 p-3.5 text-xs text-amber-950 dark:border-amber-500/35 dark:bg-amber-950/35 dark:text-amber-100">
          <div className="min-w-0">
            <div className="font-bold">Gabarito considerado: {qInfo.gab || "Não especificado"}</div>
            {qInfo.raciocinio && <p className="mt-1 leading-relaxed opacity-90">{qInfo.raciocinio}</p>}
          </div>
          <button
            type="button"
            onClick={() => setQInfo(null)}
            className="shrink-0 opacity-60 hover:opacity-100"
            aria-label="Fechar resumo da questão"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* === 3. BANCADA DE PRODUÇÃO (REVISÃO & ENVIO) === */}
      {drafts.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-200/90 px-4 py-5 text-center text-xs text-slate-500 dark:border-white/[0.1] dark:text-[#8B949E]">
          Os cards gerados ou adicionados aparecem aqui na sua <strong>bancada</strong> para você revisar, editar e salvar com segurança.
        </div>
      ) : (
        <div ref={workbenchRef} className="space-y-3">
          {/* Cabeçalho da Bancada */}
          <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-extrabold tracking-tight text-slate-950 dark:text-[#F0F6FC]">
                Bancada
              </h3>
              <span className="rounded-full bg-sky-500/12 px-2.5 py-0.5 text-[11px] font-bold tabular-nums text-sky-700 dark:bg-sky-500/20 dark:text-sky-300">
                {summary.pending} pronto(s)
              </span>
              {summary.saved > 0 && (
                <span className="rounded-full bg-emerald-500/12 px-2.5 py-0.5 text-[11px] font-bold tabular-nums text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300">
                  {summary.saved} salvo(s)
                </span>
              )}
              {summary.pending > 0 && summary.saved > 0 && (
                <div className="flex items-center gap-0.5 rounded-lg border border-slate-200 bg-white p-0.5 text-[11px] dark:border-white/[0.12] dark:bg-[#161B22]">
                  <button
                    type="button"
                    onClick={() => setWorkbenchFilter("pending")}
                    className={`rounded-md px-2 py-0.5 font-semibold transition ${
                      workbenchFilter === "pending"
                        ? "bg-slate-900 text-white dark:bg-sky-500 dark:text-slate-950"
                        : "text-slate-600 dark:text-[#9BA3B0]"
                    }`}
                  >
                    Pendentes
                  </button>
                  <button
                    type="button"
                    onClick={() => setWorkbenchFilter("all")}
                    className={`rounded-md px-2 py-0.5 font-semibold transition ${
                      workbenchFilter === "all"
                        ? "bg-slate-900 text-white dark:bg-sky-500 dark:text-slate-950"
                        : "text-slate-600 dark:text-[#9BA3B0]"
                    }`}
                  >
                    Todos
                  </button>
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              {(() => {
                const pendingWithoutImg = drafts.filter(
                  (d) => d.status === "pending" && !/<img\b/i.test(`${d.card.frente} ${d.card.verso}`)
                ).length;
                if (pendingWithoutImg === 0) return null;
                return (
                  <button
                    type="button"
                    onClick={() => setBatchImgOpen(true)}
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/45 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-bold text-emerald-700 transition hover:bg-emerald-500/20 dark:border-emerald-400/40 dark:bg-emerald-500/15 dark:text-emerald-300"
                    title="Triagem + pré-busca verificada por IA para ilustrar vários cards em sequência"
                  >
                    <span>🖼️ Ilustrar lote ({pendingWithoutImg})</span>
                  </button>
                );
              })()}
              {summary.pending > 1 && (
                <button
                  type="button"
                  onClick={toggleSelectAllPending}
                  className="font-semibold text-sky-700 hover:underline dark:text-sky-400"
                >
                  {summary.selectedPending === summary.pending ? "Desmarcar todos" : "Selecionar todos"}
                </button>
              )}
              {summary.saved > 0 && (
                <button
                  type="button"
                  onClick={clearSavedDrafts}
                  className="font-medium text-slate-500 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                >
                  Limpar salvos
                </button>
              )}
              <button
                type="button"
                onClick={handleClearAllDrafts}
                className={`font-semibold transition ${
                  confirmClearAll
                    ? "rounded-lg bg-red-600 px-2 py-0.5 text-white"
                    : "text-slate-500 hover:text-red-600 dark:text-[#9BA3B0] dark:hover:text-red-400"
                }`}
              >
                {confirmClearAll ? "Confirmar limpar?" : "Limpar bancada"}
              </button>
            </div>
          </div>

          {/* Lista de cards da bancada */}
          <div className="space-y-3">
            {visibleDrafts.map((item, idx) => {
              const isSaved = item.status !== "pending";
              const isEditing = editingDraftId === item.id;
              const isAiOpen = aiPanelDraftId === item.id;
              const isCardBusy = busyCardId === item.id;
              const snippet = (snippetById[item.id] || "").trim();
              const hasViolations = Boolean(item.card.violations && item.card.violations.length > 0);

              return (
                <article
                  key={item.id}
                  className={`${surfaceCls} overflow-hidden transition ${
                    isSaved
                      ? "border-emerald-200/90 bg-emerald-50/20 dark:border-emerald-500/25 dark:bg-emerald-950/10"
                      : item.selected
                      ? "border-slate-200/95 dark:border-white/[0.14]"
                      : "opacity-75"
                  }`}
                >
                  {/* Cabeçalho limpo de cada card */}
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3.5 py-2.5 dark:border-white/[0.08]">
                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                      {isSaved ? (
                        <span
                          title={
                            item.status === "sent_anki"
                              ? "Já enviado ao Anki Desktop"
                              : "Já salvo na Fila da Nuvem"
                          }
                          className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-bold text-emerald-700 dark:text-emerald-300"
                        >
                          <CheckCircle2 className="h-3 w-3" />
                          <span>{item.status === "sent_anki" ? "Enviado ao Anki" : "Salvo na fila"}</span>
                        </span>
                      ) : (
                        <label className="inline-flex cursor-pointer items-center gap-2">
                          <input
                            type="checkbox"
                            checked={item.selected}
                            onChange={(e) =>
                              updateDraft(item.id, (d) => ({ ...d, selected: e.target.checked }))
                            }
                            className="h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                          />
                          <span className="text-xs font-extrabold tabular-nums text-slate-800 dark:text-[#F0F6FC]">
                            Card {idx + 1}
                          </span>
                        </label>
                      )}

                      {!isSaved && item.isRecent && (
                        <span className="rounded-md bg-sky-500/12 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-sky-700 dark:text-sky-300">
                          Novo
                        </span>
                      )}

                      {hasViolations && (
                        <span
                          title={item.card.violations?.join(" · ")}
                          className="inline-flex items-center gap-1 rounded-md bg-amber-500/15 px-1.5 py-0.5 text-[10.5px] font-bold text-amber-800 dark:text-amber-300"
                        >
                          <AlertTriangle className="h-3 w-3" />
                          <span>Revisar aviso</span>
                        </span>
                      )}

                      <span className="max-w-[200px] truncate rounded-md bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-600 dark:bg-white/[0.06] dark:text-[#9BA3B0]">
                        {item.deck}
                      </span>
                    </div>

                    {/* Ações minimalistas por card */}
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={isCardBusy}
                        onClick={() => setAiPanelDraftId(isAiOpen ? null : item.id)}
                        className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1 text-[11px] font-semibold transition ${
                          isAiOpen || snippet
                            ? "border-indigo-500/60 bg-indigo-500/10 text-indigo-700 dark:border-indigo-400/50 dark:bg-indigo-500/15 dark:text-indigo-200"
                            : subtleBtnCls
                        }`}
                      >
                        <Sparkles className="h-3 w-3 text-indigo-500 dark:text-indigo-400" />
                        <span>IA</span>
                      </button>

                      <button
                        type="button"
                        disabled={isCardBusy}
                        onClick={() => {
                          if (isEditing) {
                            setEditingDraftId(null);
                          } else {
                            setEditingDraftId(item.id);
                            setEditHtmlMode(false);
                            setEditSyncVer((v) => v + 1);
                          }
                        }}
                        className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1 text-[11px] font-semibold transition ${
                          isEditing
                            ? "border-sky-500/60 bg-sky-500/10 text-sky-700 dark:border-sky-400/50 dark:bg-sky-500/15 dark:text-sky-200"
                            : subtleBtnCls
                        }`}
                      >
                        <Edit3 className="h-3 w-3 text-sky-500" />
                        <span>{isEditing ? "Fechar" : "Editar"}</span>
                      </button>

                      {!isSaved && (
                        <button
                          type="button"
                          disabled={dispatching || isCardBusy}
                          onClick={() => void handleSaveSingleDraft(item)}
                          title={ankiOnline ? "Enviar este card ao Anki" : "Salvar este card na Fila da Nuvem"}
                          className="inline-flex items-center gap-1 rounded-xl bg-sky-600 px-2.5 py-1 text-[11px] font-bold text-white transition hover:bg-sky-700 disabled:opacity-50"
                        >
                          <Check className="h-3 w-3" />
                          <span>Salvar</span>
                        </button>
                      )}

                      <div className="relative" data-draft-menu>
                        <button
                          type="button"
                          disabled={isCardBusy}
                          onClick={() => setDraftMenuId(draftMenuId === item.id ? null : item.id)}
                          aria-label="Mais ações do rascunho"
                          className={`inline-flex h-[26px] w-[26px] items-center justify-center rounded-xl border transition disabled:opacity-50 ${subtleBtnCls}`}
                        >
                          <MoreHorizontal className="h-3.5 w-3.5" />
                        </button>
                        {draftMenuId === item.id && (
                          <div className="absolute right-0 top-8 z-30 w-44 rounded-2xl border border-slate-200/95 bg-white p-1.5 shadow-xl dark:border-white/[0.14] dark:bg-[#161B22]">
                            <button
                              type="button"
                              onClick={() => {
                                setDraftMenuId(null);
                                setMedImgDraftId(item.id);
                              }}
                              className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left text-xs font-medium text-slate-700 transition hover:bg-slate-100 dark:text-[#E6EDF3] dark:hover:bg-[#1F2630]"
                            >
                              <ImagePlus className="h-3.5 w-3.5 text-emerald-500" />
                              <span>Imagem médica</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setDraftMenuId(null);
                                duplicateDraft(item);
                              }}
                              className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left text-xs font-medium text-slate-700 transition hover:bg-slate-100 dark:text-[#E6EDF3] dark:hover:bg-[#1F2630]"
                            >
                              <Copy className="h-3.5 w-3.5 text-slate-400" />
                              <span>Duplicar</span>
                            </button>
                            <div className="my-1 border-t border-slate-100 dark:border-white/[0.08]" />
                            <button
                              type="button"
                              onClick={() => {
                                setDraftMenuId(null);
                                removeDraft(item.id);
                              }}
                              className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left text-xs font-medium text-rose-600 transition hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-950/40"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              <span>Remover</span>
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Avisos explícitos (se houver violações V4) */}
                  {hasViolations && (
                    <div className="border-b border-amber-200/80 bg-amber-50/80 px-3.5 py-2 text-[11px] text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/35 dark:text-amber-200">
                      <strong>Atenção:</strong> {item.card.violations?.join(" · ")}
                    </div>
                  )}

                  {/* Corpo do card: Preview ou Editor inline */}
                  <div className="p-3.5 sm:p-4">
                    {isEditing ? (
                      <div className="space-y-3">
                        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                          <div>
                            <label className="mb-1 block text-[11px] font-semibold text-slate-600 dark:text-[#9BA3B0]">
                              Baralho deste card
                            </label>
                            <input
                              list="studio-decks-datalist"
                              value={item.deck}
                              onChange={(e) =>
                                updateDraft(item.id, (d) => ({
                                  ...d,
                                  deck: e.target.value,
                                  card: { ...d.card, deck: e.target.value },
                                }))
                              }
                              className={`w-full rounded-xl border px-3 py-1.5 text-xs ${inputCls}`}
                            />
                          </div>
                          <div>
                            <label className="mb-1 block text-[11px] font-semibold text-slate-600 dark:text-[#9BA3B0]">
                              Tags (separadas por vírgula)
                            </label>
                            <input
                              value={(item.card.tags || []).join(", ")}
                              onChange={(e) =>
                                updateDraft(item.id, (d) => ({
                                  ...d,
                                  card: { ...d.card, tags: parseTagsInput(e.target.value) },
                                }))
                              }
                              className={`w-full rounded-xl border px-3 py-1.5 text-xs ${inputCls}`}
                            />
                          </div>
                        </div>

                        <div className="flex items-center justify-end">
                          <button
                            type="button"
                            onClick={() => {
                              setEditHtmlMode((v) => !v);
                              setEditSyncVer((v) => v + 1);
                            }}
                            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-semibold ${subtleBtnCls}`}
                          >
                            <Code2 className="h-3 w-3" />
                            <span>{editHtmlMode ? "Voltar ao editor visual" : "Editar HTML"}</span>
                          </button>
                        </div>

                        {editHtmlMode ? (
                          <div className="space-y-3">
                            <CardMediaField
                              label="Frente (HTML)"
                              rows={3}
                              value={item.card.frente}
                              onChange={(frente) =>
                                updateDraft(item.id, (d) => ({
                                  ...d,
                                  status: "pending",
                                  selected: true,
                                  card: { ...d.card, frente, export_line: `${frente} | ${d.card.verso}` },
                                }))
                              }
                              className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputCls}`}
                            />
                            <CardMediaField
                              label="Verso (HTML)"
                              rows={4}
                              value={item.card.verso}
                              onChange={(verso) =>
                                updateDraft(item.id, (d) => ({
                                  ...d,
                                  status: "pending",
                                  selected: true,
                                  card: { ...d.card, verso, export_line: `${d.card.frente} | ${verso}` },
                                }))
                              }
                              className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputCls}`}
                            />
                          </div>
                        ) : (
                          <div className="space-y-3">
                            <VisualCardField
                              label="Frente"
                              value={item.card.frente}
                              syncVersion={editSyncVer}
                              dark={dark}
                              onChange={(frente) =>
                                updateDraft(item.id, (d) => ({
                                  ...d,
                                  status: "pending",
                                  selected: true,
                                  card: { ...d.card, frente, export_line: `${frente} | ${d.card.verso}` },
                                }))
                              }
                              onOpenMedicalImage={() => setMedImgDraftId(item.id)}
                            />
                            <VisualCardField
                              label="Verso"
                              value={item.card.verso}
                              syncVersion={editSyncVer}
                              dark={dark}
                              minHeightClass="min-h-[112px]"
                              onChange={(verso) =>
                                updateDraft(item.id, (d) => ({
                                  ...d,
                                  status: "pending",
                                  selected: true,
                                  card: { ...d.card, verso, export_line: `${d.card.frente} | ${verso}` },
                                }))
                              }
                              onOpenMedicalImage={() => setMedImgDraftId(item.id)}
                            />
                          </div>
                        )}

                        <div className="flex justify-end">
                          <button
                            type="button"
                            onClick={() => setEditingDraftId(null)}
                            className="rounded-xl bg-slate-950 px-4 py-1.5 text-xs font-bold text-white hover:bg-slate-800 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
                          >
                            Concluir edição
                          </button>
                        </div>
                      </div>
                    ) : (
                      <FlashcardV4Preview
                        card={item.card}
                        dark={cardDark}
                        showBack
                        onTextSelect={(txt) => {
                          if (!txt.trim()) return;
                          setSnippetById((prev) => ({ ...prev, [item.id]: txt.trim() }));
                          setAiPanelDraftId(item.id);
                        }}
                      />
                    )}

                    {/* Gaveta minimalista sob demanda de Ajuste com IA */}
                    {(isAiOpen || snippet) && !isEditing && (
                      <div className="mt-3 space-y-2 rounded-2xl border border-slate-200/90 bg-slate-50/60 p-3 dark:border-white/[0.1] dark:bg-[#0D1117]/75">
                        {snippet && (
                          <div className="flex items-center justify-between gap-2 rounded-xl border border-amber-300/80 bg-amber-50 px-2.5 py-1 text-[11px] text-amber-950 dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-200">
                            <span className="truncate">
                              Alvo: <strong>&ldquo;{snippet}&rdquo;</strong>
                            </span>
                            <button
                              type="button"
                              onClick={() => setSnippetById((prev) => ({ ...prev, [item.id]: "" }))}
                              className="shrink-0 opacity-70 hover:opacity-100"
                            >
                              <X className="h-3 w-3" />
                            </button>
                          </div>
                        )}

                        <div className="flex gap-1.5 overflow-x-auto pb-0.5">
                          {AI_QUICK_REFINEMENTS.map((preset) => (
                            <button
                              key={preset}
                              type="button"
                              disabled={isCardBusy}
                              onClick={() => void handleRefineDraft(item, preset)}
                              className="shrink-0 whitespace-nowrap rounded-full border border-slate-200/90 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 transition hover:border-indigo-400 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-50 dark:border-white/[0.1] dark:bg-[#161B22] dark:text-slate-300 dark:hover:border-indigo-500/60 dark:hover:bg-indigo-950/40 dark:hover:text-indigo-200"
                            >
                              {preset}
                            </button>
                          ))}
                        </div>

                        <div className="flex items-center gap-1.5">
                          <input
                            value={aiInstrById[item.id] || ""}
                            disabled={isCardBusy}
                            onChange={(e) =>
                              setAiInstrById((prev) => ({ ...prev, [item.id]: e.target.value }))
                            }
                            onKeyDown={(e) => {
                              if (e.key === "Enter" && !e.shiftKey && !isCardBusy) {
                                e.preventDefault();
                                void handleRefineDraft(item);
                              }
                            }}
                            placeholder={
                              snippet
                                ? "O que mudar neste trecho?"
                                : "Descreva o ajuste desejado neste card..."
                            }
                            className={`h-[36px] flex-1 rounded-xl border px-3 py-1.5 text-xs ${inputCls}`}
                          />
                          <button
                            type="button"
                            disabled={isCardBusy || (!(aiInstrById[item.id] || "").trim() && !snippet)}
                            onClick={() => void handleRefineDraft(item)}
                            className="inline-flex h-[36px] shrink-0 items-center gap-1.5 rounded-xl bg-slate-900 px-3 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-40 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
                          >
                            {isCardBusy ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Send className="h-3.5 w-3.5" />
                            )}
                            <span>{isCardBusy ? "Ajustando..." : snippet ? "Alterar" : "Aplicar"}</span>
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>

          {/* === 4. BARRA FIXA DE ENVIO (CLARA E CONFIÁVEL) === */}
          <div className="sticky bottom-2 z-20 rounded-2xl border border-slate-200/95 bg-white/95 p-3.5 shadow-lg backdrop-blur-md dark:border-white/[0.14] dark:bg-[#161B22]/95">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5 text-xs font-bold text-slate-900 dark:text-[#F0F6FC]">
                  <span className="tabular-nums">
                    {summary.selectedPending > 0
                      ? `${summary.selectedPending} selecionado(s)`
                      : "Todos os cards já foram salvos"}
                  </span>
                  {summary.selectedPending > 0 && (
                    <>
                      <span className="text-slate-400">→</span>
                      <span className="truncate text-sky-700 dark:text-sky-400">{destinationSummaryLabel}</span>
                    </>
                  )}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                  {summary.selectedWithWarnings > 0 ? (
                    <span className="font-medium text-amber-700 dark:text-amber-300">
                      {summary.selectedWithWarnings} card(s) com aviso — confira antes de salvar.
                    </span>
                  ) : ankiOnline ? (
                    "Anki Desktop conectado — pronto para envio direto com sync automático."
                  ) : (
                    "Anki Desktop offline — cards ficam seguros na Fila da Nuvem para o próximo Sync."
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {ankiOnline ? (
                  <>
                    <button
                      type="button"
                      disabled={dispatching || selectedPendingItems.length === 0}
                      onClick={() => void dispatchDraftItems(selectedPendingItems, "anki")}
                      className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:bg-emerald-700 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45"
                    >
                      {dispatching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                      <span>Enviar {selectedPendingItems.length || ""} ao Anki</span>
                    </button>
                    <button
                      type="button"
                      disabled={dispatching || selectedPendingItems.length === 0}
                      onClick={() => void dispatchDraftItems(selectedPendingItems, "queue")}
                      className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition disabled:opacity-45 ${subtleBtnCls}`}
                    >
                      <Cloud className="h-3.5 w-3.5 text-sky-500" />
                      <span>Fila da Nuvem</span>
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      disabled={dispatching || selectedPendingItems.length === 0}
                      onClick={() => void dispatchDraftItems(selectedPendingItems, "queue")}
                      className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl bg-slate-950 px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:bg-slate-800 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-45 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
                    >
                      {dispatching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Cloud className="h-3.5 w-3.5" />}
                      <span>Salvar {selectedPendingItems.length || ""} na Fila</span>
                    </button>
                    <button
                      type="button"
                      disabled={dispatching || selectedPendingItems.length === 0}
                      onClick={() => void dispatchDraftItems(selectedPendingItems, "anki")}
                      title="Tentar enviar direto via AnkiConnect (requer Anki Desktop aberto no PC)"
                      className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition disabled:opacity-45 ${subtleBtnCls}`}
                    >
                      <Send className="h-3.5 w-3.5 text-emerald-500" />
                      <span className="hidden sm:inline">Anki Desktop</span>
                    </button>
                  </>
                )}

                {/* Menu discreto de Exportação (.txt / bloco |) */}
                <div className="relative" ref={exportMenuRef}>
                  <button
                    type="button"
                    disabled={dispatching || drafts.length === 0}
                    onClick={() => setExportMenuOpen((v) => !v)}
                    className={`inline-flex min-h-[38px] items-center gap-1 rounded-xl border px-2.5 py-2 text-xs font-semibold transition disabled:opacity-45 ${subtleBtnCls}`}
                    title="Exportar para AnkiDroid (.txt)"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <ChevronDown className="h-3 w-3 opacity-70" />
                  </button>
                  {exportMenuOpen && (
                    <div className="absolute right-0 bottom-11 z-30 w-52 rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl dark:border-white/[0.14] dark:bg-[#161B22]">
                      <button
                        type="button"
                        onClick={() => void handleExportStrict(true)}
                        className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-700 hover:bg-slate-50 dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                      >
                        <Download className="h-3.5 w-3.5 text-sky-500" />
                        <span>Baixar .txt (AnkiDroid)</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleExportStrict(false)}
                        className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-700 hover:bg-slate-50 dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                      >
                        <Clipboard className="h-3.5 w-3.5 text-indigo-500" />
                        <span>Ver / copiar bloco |</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setExportMenuOpen(false);
                          void refreshAnkiStatus();
                        }}
                        className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-700 hover:bg-slate-50 dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                      >
                        <RefreshCw className="h-3.5 w-3.5 text-emerald-500" />
                        <span>Reverificar Anki Desktop</span>
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </div>

            {exportNote && (
              <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">{exportNote}</p>
            )}

            {exportText && (
              <div className="mt-3 border-t border-slate-100 pt-3 dark:border-white/[0.08]">
                <div className="mb-1.5 flex items-center justify-between text-xs text-slate-500 dark:text-[#9BA3B0]">
                  <span>1 card por linha · separador ` | `</span>
                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => {
                        void navigator.clipboard.writeText(exportText);
                        setCopiedExport(true);
                        window.setTimeout(() => setCopiedExport(false), 1800);
                      }}
                      className="inline-flex items-center gap-1 font-semibold text-sky-600 dark:text-sky-400"
                    >
                      {copiedExport ? <Check className="h-3 w-3" /> : <Clipboard className="h-3 w-3" />}
                      <span>{copiedExport ? "Copiado!" : "Copiar tudo"}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setExportText("");
                        setExportNote("");
                      }}
                      className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                    >
                      Fechar
                    </button>
                  </div>
                </div>
                <pre className={`max-h-48 overflow-auto rounded-xl border p-3 font-mono text-xs ${inputCls}`}>
                  {exportText}
                </pre>
              </div>
            )}
          </div>
        </div>
      )}

      {/* === MODAL ZOOM DA FOTO DA QUESTÃO === */}
      {qZoomOpen && qPreviewUrl && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs"
          onClick={() => setQZoomOpen(false)}
        >
          <div className="relative max-h-[90dvh] max-w-4xl" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              onClick={() => setQZoomOpen(false)}
              className="absolute -top-3 -right-3 rounded-full bg-slate-900 p-2 text-white shadow-lg hover:bg-slate-800"
              aria-label="Fechar prévia ampliada"
            >
              <X className="h-4 w-4" />
            </button>
            <img
              src={qPreviewUrl}
              alt="Questão ampliada"
              className="max-h-[86dvh] max-w-full rounded-2xl border border-white/15 object-contain shadow-2xl"
            />
          </div>
        </div>
      )}

      {/* === MODAL IMAGEM MÉDICA (MODO MANUAL) === */}
      <MedicalImageModal
        open={manualMedImgOpen}
        frente={manualFront}
        verso={manualBack}
        onClose={() => setManualMedImgOpen(false)}
        onApplied={(res) => {
          setManualFront(res.frente);
          setManualBack(res.verso);
          setManualSyncVer((v) => v + 1);
          setOkMsg("Imagem médica adicionada ao rascunho.");
        }}
      />

      {/* === MODAL IMAGEM MÉDICA (CARD DA BANCADA) === */}
      {activeMedImgDraft && (
        <MedicalImageModal
          open={Boolean(activeMedImgDraft)}
          frente={activeMedImgDraft.card.frente}
          verso={activeMedImgDraft.card.verso}
          onClose={() => setMedImgDraftId(null)}
          onApplied={(res) => {
            updateDraft(activeMedImgDraft.id, (d) => ({
              ...d,
              status: "pending",
              selected: true,
              card: {
                ...d.card,
                frente: res.frente,
                verso: res.verso,
                export_line: `${res.frente} | ${res.verso}`,
              },
            }));
            setEditSyncVer((v) => v + 1);
            setOkMsg("Imagem médica adicionada ao card.");
          }}
        />
      )}

      {/* === MODAL ILUSTRAR LOTE (PRODUÇÃO EM ESCALA) === */}
      <BatchMedicalImageModal
        open={batchImgOpen}
        cards={drafts
          .filter((d) => d.status === "pending")
          .map((d) => ({
            id: d.id,
            frente: d.card.frente,
            verso: d.card.verso,
            tags: d.card.tags || [],
          }))}
        onClose={() => setBatchImgOpen(false)}
        onApplyCardImage={(cardId, res) => {
          updateDraft(cardId, (d) => ({
            ...d,
            status: "pending",
            selected: true,
            card: {
              ...d.card,
              frente: res.frente,
              verso: res.verso,
              export_line: `${res.frente} | ${res.verso}`,
            },
          }));
          setEditSyncVer((v) => v + 1);
          setOkMsg("Imagem aplicada ao card do lote.");
        }}
        onOpenFullModalForCard={(cardId) => setMedImgDraftId(cardId)}
      />
    </div>
  );
}
