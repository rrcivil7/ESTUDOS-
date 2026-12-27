import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import {
  AlertTriangle,
  Bold,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Code2,
  Eye,
  Highlighter,
  Image as ImageIcon,
  Italic,
  List,
  Loader2,
  Plus,
  RemoveFormatting,
  Scissors,
  Sparkles,
  Stethoscope,
  Underline,
  X,
} from "lucide-react";
import { normalizeDeckPath, normalizeTagList } from "../lib/ankiLocal";
import { formatAnkiHistoryBadge, sanitizeCardHtml, stripCardHtml } from "../lib/ankiReview";
import { api, extractAiMeta, formatAiMeta, type StudyMode } from "../lib/api";
import type { AgendaCard, AnkiCollectionItem, V4Card } from "../lib/types";
import { AnkiAiModelToggle } from "./AnkiAiModelToggle";
import { CardAiChat } from "./CardAiChat";
import { CardMediaField } from "./CardMediaField";
import { FlashcardV4Compare, FlashcardV4Preview } from "./FlashcardV4Preview";
import { MedicalImageModal } from "./MedicalImageModal";
import { SplitCardModal } from "./SplitCardModal";

type EditorTab = "visual" | "ai" | "html";

interface VisualEditableFieldProps {
  label: string;
  value: string;
  syncVersion: number;
  dark: boolean;
  minHeightClass?: string;
  onChange: (html: string) => void;
  onOpenMedicalImage?: () => void;
}

/**
 * Editor visual direto baseado em contentEditable que preserva 100% dos estilos inline
 * e blocos V4 existentes, sem expor tags HTML cruas durante a edição cotidiana.
 */
function VisualEditableField({
  label,
  value,
  syncVersion,
  dark,
  minHeightClass = "min-h-[96px]",
  onChange,
  onOpenMedicalImage,
}: VisualEditableFieldProps) {
  const editorRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const lastEmittedRef = useRef<string>(value);
  const [uploading, setUploading] = useState(false);
  const [uploadErr, setUploadErr] = useState("");

  useEffect(() => {
    const el = editorRef.current;
    if (!el) return;
    if (el.innerHTML !== value) {
      el.innerHTML = sanitizeCardHtml(value);
      lastEmittedRef.current = el.innerHTML;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncVersion]);

  const emitHtml = useCallback(() => {
    const el = editorRef.current;
    if (!el) return;
    const html = el.innerHTML;
    if (html !== lastEmittedRef.current) {
      lastEmittedRef.current = html;
      onChange(html);
    }
  }, [onChange]);

  const runCmd = (command: string, arg?: string) => {
    editorRef.current?.focus();
    try {
      document.execCommand(command, false, arg);
    } catch {
      // fallback silencioso se navegador bloquear comando
    }
    emitHtml();
  };

  const uploadAndInsertImages = async (files: FileList | File[]) => {
    const imgs = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (!imgs.length) return;
    setUploading(true);
    setUploadErr("");
    try {
      for (const file of imgs) {
        const { url } = await api.uploadLiveDraftImage(file);
        const publicUrl = new URL(url);
        if (publicUrl.protocol !== "https:") {
          throw new Error("URL de imagem inválida retornada pelo servidor.");
        }
        const safeUrl = publicUrl.href.replace(/"/g, "%22");
        const snippet = `<div class="card-media"><img src="${safeUrl}" alt="Imagem do flashcard" loading="lazy" /></div>`;
        editorRef.current?.focus();
        try {
          document.execCommand("insertHTML", false, snippet);
        } catch {
          if (editorRef.current) editorRef.current.innerHTML += snippet;
        }
      }
      emitHtml();
    } catch (err) {
      setUploadErr((err as Error).message || "Falha ao enviar imagem.");
    } finally {
      setUploading(false);
    }
  };

  const btnCls =
    "inline-flex h-7 items-center justify-center gap-1 rounded-md border border-slate-200 bg-white px-2 text-[11px] font-semibold text-slate-700 transition hover:bg-slate-100 active:scale-[0.96] dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#E6EDF3] dark:hover:bg-[#2B3442]";

  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span className="text-xs font-bold text-slate-800 dark:text-[#E6EDF3]">{label}</span>
        <div className="flex flex-wrap items-center gap-1">
          <button type="button" title="Negrito (Ctrl+B)" onMouseDown={(e) => { e.preventDefault(); runCmd("bold"); }} className={btnCls}>
            <Bold className="h-3 w-3" />
          </button>
          <button type="button" title="Itálico (Ctrl+I)" onMouseDown={(e) => { e.preventDefault(); runCmd("italic"); }} className={btnCls}>
            <Italic className="h-3 w-3" />
          </button>
          <button type="button" title="Sublinhado (Ctrl+U)" onMouseDown={(e) => { e.preventDefault(); runCmd("underline"); }} className={btnCls}>
            <Underline className="h-3 w-3" />
          </button>
          <button type="button" title="Lista com marcadores" onMouseDown={(e) => { e.preventDefault(); runCmd("insertUnorderedList"); }} className={btnCls}>
            <List className="h-3 w-3" />
          </button>
          <button
            type="button"
            title="Destacar texto"
            onMouseDown={(e) => {
              e.preventDefault();
              runCmd("hiliteColor", dark ? "#713F12" : "#FEF08A");
            }}
            className={btnCls}
          >
            <Highlighter className="h-3 w-3 text-amber-500" />
          </button>
          <button type="button" title="Remover formatação do trecho" onMouseDown={(e) => { e.preventDefault(); runCmd("removeFormat"); }} className={btnCls}>
            <RemoveFormatting className="h-3 w-3" />
          </button>
          <button
            type="button"
            title="Inserir imagem da galeria ou arquivo"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className={btnCls}
          >
            {uploading ? <Loader2 className="h-3 w-3 animate-spin text-sky-500" /> : <ImageIcon className="h-3 w-3 text-sky-500" />}
            <span className="hidden sm:inline">Imagem</span>
          </button>
          {onOpenMedicalImage && (
            <button type="button" title="Buscar imagem médica" onClick={onOpenMedicalImage} className={btnCls}>
              <Stethoscope className="h-3 w-3 text-emerald-500" />
              <span className="hidden sm:inline">Img Médica</span>
            </button>
          )}
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            onChange={(e) => {
              if (e.currentTarget.files) void uploadAndInsertImages(e.currentTarget.files);
              e.currentTarget.value = "";
            }}
          />
        </div>
      </div>

      <div
        ref={editorRef}
        contentEditable
        spellCheck={false}
        suppressContentEditableWarning
        onInput={emitHtml}
        onBlur={emitHtml}
        onPaste={(e) => {
          const files = Array.from(e.clipboardData?.files || []).filter((f) => f.type.startsWith("image/"));
          if (files.length) {
            e.preventDefault();
            void uploadAndInsertImages(files);
          }
        }}
        className={`${minHeightClass} max-h-[420px] w-full overflow-y-auto rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-[13.5px] leading-relaxed text-slate-900 focus:border-sky-500 focus:ring-2 focus:ring-sky-500/20 focus:outline-none dark:border-white/[0.14] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:focus:border-sky-400 [&_img]:max-h-52 [&_img]:rounded-lg [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-slate-300 [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-slate-300 [&_th]:px-2 [&_th]:py-1 dark:[&_td]:border-white/15 dark:[&_th]:border-white/15`}
      />
      {uploadErr && <p className="text-[11px] text-red-600 dark:text-red-400">{uploadErr}</p>}
    </div>
  );
}

interface CollectionCardEditorModalProps {
  item: AnkiCollectionItem;
  currentPosition: number;
  totalVisible: number;
  hasPrev: boolean;
  hasNext: boolean;
  dark: boolean;
  studyMode: StudyMode;
  availableDecks: string[];
  availableTags: string[];
  onClose: () => void;
  onNavigate: (delta: -1 | 1) => void;
  onSaved: (updatedCard: AgendaCard, origItem: AnkiCollectionItem) => void;
  onSplitCompleted: (info: { origItem: AnkiCollectionItem; suspended?: boolean; replacedCard?: AgendaCard }) => void;
}

export function CollectionCardEditorModal({
  item,
  currentPosition,
  totalVisible,
  hasPrev,
  hasNext,
  dark,
  studyMode,
  availableDecks,
  availableTags,
  onClose,
  onNavigate,
  onSaved,
  onSplitCompleted,
}: CollectionCardEditorModalProps) {
  const [tab, setTab] = useState<EditorTab>("visual");
  const [editDeck, setEditDeck] = useState(item.card.deck || "");
  const [tagsList, setTagsList] = useState<string[]>(() => normalizeTagList(item.card.tags || []));
  const [tagDraft, setTagDraft] = useState("");
  const [editFront, setEditFront] = useState(item.card.frente || "");
  const [editBack, setEditBack] = useState(item.card.verso || "");
  const [editSuspended, setEditSuspended] = useState(item.suspended);
  const [syncVersion, setSyncVersion] = useState(1);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [infoMsg, setInfoMsg] = useState("");
  const [showLivePreview, setShowLivePreview] = useState(false);
  const [metaExpanded, setMetaExpanded] = useState(false);
  const [discardWarnTarget, setDiscardWarnTarget] = useState<"close" | -1 | 1 | null>(null);

  // IA integrada (Otimizar V4 + Trecho cirúrgico + Chat + Split + Imagem Médica)
  const [aiOptimizing, setAiOptimizing] = useState(false);
  const [aiRefining, setAiRefining] = useState(false);
  const [aiInstr, setAiInstr] = useState("");
  const [aiSnippet, setAiSnippet] = useState("");
  const [aiSnippetMode, setAiSnippetMode] = useState(false);
  const [aiRefineInstr, setAiRefineInstr] = useState("");
  const [aiDraft, setAiDraft] = useState<V4Card | null>(null);
  const [aiMetaLine, setAiMetaLine] = useState("");
  const [aiNote, setAiNote] = useState("");
  const [aiNoteSeq, setAiNoteSeq] = useState(0);
  const [aiError, setAiError] = useState("");
  const [splitOpen, setSplitOpen] = useState(false);
  const [medImgOpen, setMedImgOpen] = useState(false);

  const cardIdentityKey = item.card.card_id
    ? `cid:${item.card.card_id}`
    : item.card.note_id
    ? `nid:${item.card.note_id}`
    : `idx:${item.index ?? 0}`;

  const prevCardKeyRef = useRef<string>(cardIdentityKey);

  // Reinicia estado apenas quando navega para OUTRO card (evita apagar infoMsg após salvar o mesmo card)
  useEffect(() => {
    if (prevCardKeyRef.current === cardIdentityKey) return;
    prevCardKeyRef.current = cardIdentityKey;
    setEditDeck(item.card.deck || "");
    setTagsList(normalizeTagList(item.card.tags || []));
    setTagDraft("");
    setEditFront(item.card.frente || "");
    setEditBack(item.card.verso || "");
    setEditSuspended(item.suspended);
    setSyncVersion((v) => v + 1);
    setError("");
    setInfoMsg("");
    setAiDraft(null);
    setAiError("");
    setAiMetaLine("");
    setAiInstr("");
    setAiSnippet("");
    setAiSnippetMode(false);
    setAiRefineInstr("");
    setAiNote("");
    setAiNoteSeq(0);
    setDiscardWarnTarget(null);
  }, [cardIdentityKey, item]);

  const origTagsNorm = useMemo(() => normalizeTagList(item.card.tags || []), [item.card.tags]);
  const hasManualChanges = useMemo(() => {
    if (normalizeDeckPath(editDeck) !== normalizeDeckPath(item.card.deck || "")) return true;
    if (editFront !== (item.card.frente || "")) return true;
    if (editBack !== (item.card.verso || "")) return true;
    if (editSuspended !== item.suspended) return true;
    if (tagsList.length !== origTagsNorm.length) return true;
    return tagsList.some((t, i) => t !== origTagsNorm[i]);
  }, [editDeck, editFront, editBack, editSuspended, tagsList, origTagsNorm, item]);

  const isDirty = hasManualChanges || Boolean(aiDraft);

  const currentWorkingCard: V4Card = useMemo(
    () => ({
      ...item.card,
      frente: editFront,
      verso: editBack,
      deck: editDeck,
      tags: tagsList,
      suspended: editSuspended,
    }),
    [item.card, editFront, editBack, editDeck, tagsList, editSuspended]
  );

  // Card ativo no fluxo de IA: sempre prioriza o rascunho da IA para que chat/refino/imagem evoluam em cima dele
  const activePreviewCard: V4Card = useMemo(
    () =>
      aiDraft
        ? {
            ...currentWorkingCard,
            ...aiDraft,
            deck: editDeck || aiDraft.deck || item.card.deck,
            tags: aiDraft.tags?.length ? normalizeTagList(aiDraft.tags) : tagsList,
          }
        : currentWorkingCard,
    [aiDraft, currentWorkingCard, editDeck, item.card.deck, tagsList]
  );

  const handleSave = useCallback(
    async (overrideCard?: V4Card) => {
      if (saving) return;
      const sourceCard = overrideCard ?? aiDraft ?? null;
      const frontToSave = sourceCard?.frente ?? editFront;
      const backToSave = sourceCard?.verso ?? editBack;
      const normDeck = normalizeDeckPath(editDeck || sourceCard?.deck || "");
      if (!normDeck) {
        setError("Informe um baralho válido (não pode ficar vazio).");
        return;
      }
      if (!stripCardHtml(frontToSave) && !/<img\b/i.test(frontToSave)) {
        setError("A frente do card não pode ficar vazia.");
        return;
      }
      setSaving(true);
      setError("");
      setInfoMsg("");
      try {
        const pendingTag = tagDraft.trim();
        const baseTags =
          sourceCard && Array.isArray(sourceCard.tags) && sourceCard.tags.length > 0
            ? normalizeTagList(sourceCard.tags)
            : tagsList;
        const finalTags = pendingTag
          ? normalizeTagList([...baseTags, ...pendingTag.split(/[,;\n]+/).map((t) => t.trim()).filter(Boolean)])
          : baseTags;
        if (pendingTag) {
          setTagDraft("");
        }
        const res = await api.updateCollectionCard({
          card_id: item.card.card_id,
          note_id: item.card.note_id,
          index: item.card.card_id || item.card.note_id ? undefined : item.index,
          frente: sanitizeCardHtml(frontToSave),
          verso: sanitizeCardHtml(backToSave),
          deck: normDeck,
          tags: finalTags,
          suspended: editSuspended,
          enqueue_edit: true,
        });
        if (!res.ok || !res.card) {
          throw new Error("Servidor não confirmou a gravação do card.");
        }
        // Sincroniza estado local do editor com a versão recém-salva e limpa o rascunho da IA
        setEditFront(res.card.frente || frontToSave);
        setEditBack(res.card.verso || backToSave);
        setEditDeck(res.card.deck || normDeck);
        setTagsList(normalizeTagList(res.card.tags || finalTags));
        setEditSuspended(Boolean(res.card.suspended));
        setSyncVersion((v) => v + 1);
        setAiDraft(null);
        setAiSnippet("");
        setAiSnippetMode(false);
        setAiRefineInstr("");
        onSaved(res.card, item);
        setInfoMsg("Salvo na nuvem e enfileirado para o Anki Desktop!");
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setSaving(false);
      }
    },
    [saving, aiDraft, editDeck, editFront, editBack, editSuspended, tagsList, tagDraft, item, onSaved]
  );

  // Atalhos: Ctrl/Cmd+S salva, Esc fecha (com guarda de alterações)
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void handleSave();
      } else if (e.key === "Escape" && !splitOpen && !medImgOpen) {
        e.preventDefault();
        if (isDirty) setDiscardWarnTarget("close");
        else onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [handleSave, isDirty, onClose, splitOpen, medImgOpen]);

  const requestCloseOrNav = (target: "close" | -1 | 1) => {
    if (saving) return;
    if (isDirty) {
      setDiscardWarnTarget(target);
      return;
    }
    if (target === "close") onClose();
    else onNavigate(target);
  };

  const confirmDiscard = () => {
    const t = discardWarnTarget;
    setDiscardWarnTarget(null);
    if (t === "close") onClose();
    else if (t === -1 || t === 1) onNavigate(t);
  };

  const addDraftTags = (raw: string) => {
    const parts = raw
      .split(/[,;\n]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!parts.length) return;
    setTagsList((prev) => normalizeTagList([...prev, ...parts]));
    setTagDraft("");
  };

  const handleTagKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      addDraftTags(tagDraft);
    } else if (e.key === "Backspace" && !tagDraft && tagsList.length > 0) {
      setTagsList((prev) => prev.slice(0, -1));
    }
  };

  const applyDraftToManualEditor = (nextCard: V4Card, switchToVisual = false) => {
    setEditFront(nextCard.frente || editFront);
    setEditBack(nextCard.verso || editBack);
    if (Array.isArray(nextCard.tags) && nextCard.tags.length > 0) {
      setTagsList(normalizeTagList(nextCard.tags));
    }
    setSyncVersion((v) => v + 1);
    setAiDraft(null);
    setAiSnippet("");
    setAiSnippetMode(false);
    setAiRefineInstr("");
    if (switchToVisual) {
      setTab("visual");
    }
    setInfoMsg("Rascunho aplicado ao editor manual! Ajuste se quiser e clique em Salvar alterações.");
  };

  const handleRunAiOptimize = async () => {
    if (aiOptimizing || aiRefining) return;
    setAiOptimizing(true);
    setAiError("");
    setAiMetaLine("");
    try {
      const base = activePreviewCard;
      const env = await api.optimizeCard({
        card: base,
        frente: base.frente,
        verso: base.verso,
        objetivo: "equilibrar",
        instrucao_extra: aiInstr.trim(),
        trecho_selecionado: aiSnippet.trim() || undefined,
        forcar_continuar: true,
        study_mode: studyMode,
      });
      const updated = env.dados?.card;
      if (!updated) {
        throw new Error(env.avisos?.[0] || "A IA não retornou um card otimizado.");
      }
      setAiDraft({
        ...updated,
        card_id: item.card.card_id,
        note_id: item.card.note_id,
        deck: editDeck || item.card.deck,
        tags: updated.tags?.length ? updated.tags : tagsList,
      });
      const note = (env.dados?.nota_ia || "").trim();
      if (note) {
        setAiNote(note);
        setAiNoteSeq((s) => s + 1);
      }
      const m = extractAiMeta(env);
      if (m) setAiMetaLine(formatAiMeta(m));
    } catch (e) {
      setAiError((e as Error).message);
    } finally {
      setAiOptimizing(false);
    }
  };

  const handleRunAiRefine = async () => {
    if (aiRefining || aiOptimizing) return;
    const instr = aiRefineInstr.trim();
    const snippet = aiSnippet.trim();
    if (!instr && !snippet) return;
    setAiRefining(true);
    setAiError("");
    setAiMetaLine("");
    try {
      const base = activePreviewCard;
      const env = await api.editCardSpec({
        card: base,
        frente: base.frente,
        verso: base.verso,
        trecho_selecionado: snippet,
        instruction: instr || "Aprimorar cirurgicamente este trecho",
        study_mode: studyMode,
      });
      const updated = env.dados?.card;
      if (!updated) {
        throw new Error(env.avisos?.[0] || "A IA não retornou o card refinado.");
      }
      setAiDraft({
        ...updated,
        card_id: item.card.card_id,
        note_id: item.card.note_id,
        deck: editDeck || item.card.deck,
        tags: updated.tags?.length ? updated.tags : tagsList,
      });
      setAiRefineInstr("");
      setAiSnippet("");
      setAiSnippetMode(false);
      const m = extractAiMeta(env);
      if (m) setAiMetaLine(formatAiMeta(m));
    } catch (e) {
      setAiError((e as Error).message);
    } finally {
      setAiRefining(false);
    }
  };

  const aiBusy = aiOptimizing || aiRefining;

  const inputSurface =
    "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";
  const subtleBtn =
    "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700";

  const filteredTagSuggestions = useMemo(() => {
    const q = tagDraft.trim().toLowerCase();
    if (!q) return [];
    const existing = new Set(tagsList.map((t) => t.toLowerCase()));
    return availableTags.filter((t) => !existing.has(t.toLowerCase()) && t.toLowerCase().includes(q)).slice(0, 6);
  }, [tagDraft, availableTags, tagsList]);

  const showFullMetadata = tab !== "ai" || metaExpanded;

  return (
    <>
      <div
        className="fixed inset-0 z-50 flex items-end justify-center bg-black/65 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
        onClick={() => requestCloseOrNav("close")}
      >
        <div
          className="flex max-h-[94dvh] w-full max-w-4xl flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
          onClick={(e) => e.stopPropagation()}
        >
          {/* Cabeçalho com navegação Anterior/Próximo */}
          <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-3 sm:px-5 dark:border-[rgba(240,246,252,0.12)]">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h3 className="truncate text-sm font-extrabold">Editar Flashcard</h3>
                {aiDraft ? (
                  <span className="shrink-0 rounded-full bg-indigo-500/15 px-2 py-0.5 text-[10px] font-bold text-indigo-700 dark:text-indigo-300">
                    Rascunho IA pendente
                  </span>
                ) : (
                  isDirty && (
                    <span className="shrink-0 rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:text-amber-300">
                      Não salvo
                    </span>
                  )
                )}
              </div>
              <p className="truncate text-[11px] tabular-nums text-slate-500 dark:text-[#9BA3B0]">
                {formatAnkiHistoryBadge(item.card) || "Metadados SM-2/FSRS preservados"}
                {item.card.card_id ? ` · cid:${item.card.card_id}` : ""}
              </p>
            </div>

            <div className="flex shrink-0 items-center gap-1">
              {totalVisible > 1 && (
                <div className="mr-1 flex items-center gap-0.5 rounded-xl border border-slate-200 bg-slate-50 p-0.5 dark:border-white/[0.12] dark:bg-[#0D1117]">
                  <button
                    type="button"
                    disabled={!hasPrev || saving}
                    onClick={() => requestCloseOrNav(-1)}
                    title="Card anterior"
                    aria-label="Card anterior"
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-700 transition hover:bg-white disabled:opacity-35 dark:text-[#E6EDF3] dark:hover:bg-[#1F2630]"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <span className="px-1.5 text-[10px] font-bold tabular-nums text-slate-500 dark:text-[#9BA3B0]">
                    {currentPosition + 1}/{totalVisible}
                  </span>
                  <button
                    type="button"
                    disabled={!hasNext || saving}
                    onClick={() => requestCloseOrNav(1)}
                    title="Próximo card"
                    aria-label="Próximo card"
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-700 transition hover:bg-white disabled:opacity-35 dark:text-[#E6EDF3] dark:hover:bg-[#1F2630]"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              )}
              <button
                type="button"
                disabled={saving}
                onClick={() => requestCloseOrNav("close")}
                aria-label="Fechar editor"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-[#1F2630] dark:hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Seletor de modo do Editor: Visual | Assistente IA | HTML */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/70 px-4 py-2 sm:px-5 dark:border-[rgba(240,246,252,0.08)] dark:bg-[#0D1117]/60">
            <div className="inline-flex rounded-xl border border-slate-200 bg-white p-0.5 dark:border-white/[0.12] dark:bg-[#161B22]">
              <button
                type="button"
                onClick={() => {
                  setTab("visual");
                  setSyncVersion((v) => v + 1);
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                  tab === "visual"
                    ? "bg-slate-950 text-white dark:bg-sky-500 dark:text-slate-950"
                    : "text-slate-600 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:text-white"
                }`}
              >
                <Eye className="h-3.5 w-3.5" />
                <span>Visual</span>
              </button>
              <button
                type="button"
                onClick={() => setTab("ai")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                  tab === "ai"
                    ? "bg-indigo-600 text-white"
                    : "text-slate-600 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:text-white"
                }`}
              >
                <Sparkles className="h-3.5 w-3.5" />
                <span>Editar com IA</span>
                {aiDraft && tab !== "ai" && (
                  <span className="h-1.5 w-1.5 rounded-full bg-indigo-400" title="Rascunho da IA pronto" />
                )}
              </button>
              <button
                type="button"
                onClick={() => setTab("html")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                  tab === "html"
                    ? "bg-slate-950 text-white dark:bg-sky-500 dark:text-slate-950"
                    : "text-slate-600 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:text-white"
                }`}
              >
                <Code2 className="h-3.5 w-3.5" />
                <span>HTML</span>
              </button>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setSplitOpen(true)}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtn}`}
              >
                <Scissors className="h-3 w-3 text-violet-500" />
                <span>Fragmentar</span>
              </button>
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#E6EDF3]">
                <input
                  type="checkbox"
                  checked={editSuspended}
                  onChange={(e) => setEditSuspended(e.target.checked)}
                />
                <span>Suspenso</span>
              </label>
            </div>
          </div>

          {/* Aviso de alterações não salvas */}
          {discardWarnTarget !== null && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-950 dark:border-amber-500/35 dark:bg-amber-950/50 dark:text-amber-200">
              <span className="inline-flex items-center gap-1.5 font-semibold">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
                {aiDraft
                  ? "Você tem um rascunho da IA ainda não salvo neste card."
                  : "Você tem alterações não salvas neste card."}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setDiscardWarnTarget(null)}
                  className="rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 dark:border-amber-500/40 dark:bg-[#161B22] dark:text-amber-200"
                >
                  Continuar editando
                </button>
                <button
                  type="button"
                  onClick={confirmDiscard}
                  className="rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-amber-700"
                >
                  Descartar e sair
                </button>
              </div>
            </div>
          )}

          {/* Corpo rolável */}
          <div className="flex-1 space-y-3.5 overflow-y-auto p-4 sm:p-5">
            {error && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200">
                {error}
              </div>
            )}
            {infoMsg && (
              <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-950/45 dark:text-emerald-200">
                <span className="inline-flex items-center gap-1.5">
                  <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                  {infoMsg}
                </span>
                <button type="button" onClick={() => setInfoMsg("")} className="opacity-70 hover:opacity-100">
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {/* Metadados: Compacto na aba IA (expansível em 1 clique), expandido em Visual/HTML */}
            {!showFullMetadata ? (
              <button
                type="button"
                onClick={() => setMetaExpanded(true)}
                className="flex w-full flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50/70 px-3 py-2 text-left text-[11px] transition hover:border-sky-400/50 dark:border-white/[0.1] dark:bg-[#0D1117]/60"
              >
                <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                  <span className="truncate font-bold text-slate-700 dark:text-[#E6EDF3]">
                    {editDeck || "Sem baralho"}
                  </span>
                  {tagsList.slice(0, 5).map((t) => (
                    <span
                      key={t}
                      className="rounded-md bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-800 dark:text-sky-300"
                    >
                      #{t}
                    </span>
                  ))}
                  {tagsList.length > 5 && (
                    <span className="text-[10px] text-slate-400">+{tagsList.length - 5}</span>
                  )}
                </div>
                <span className="inline-flex shrink-0 items-center gap-1 font-semibold text-slate-500 dark:text-[#9BA3B0]">
                  <span>Baralho / Tags</span>
                  <ChevronDown className="h-3.5 w-3.5" />
                </span>
              </button>
            ) : (
              <div className="space-y-2">
                {tab === "ai" && (
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => setMetaExpanded(false)}
                      className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-500 hover:text-slate-700 dark:text-[#9BA3B0] dark:hover:text-white"
                    >
                      <span>Recolher baralho e tags</span>
                      <ChevronUp className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs font-bold">Baralho</label>
                    <input
                      list="anki-collection-decks-list"
                      value={editDeck}
                      onChange={(e) => setEditDeck(e.target.value)}
                      placeholder="Ex.: Clínica Médica (MEDCURSO)"
                      className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                    />
                    {availableDecks.length > 0 && (
                      <div className="mt-1.5 flex gap-1 overflow-x-auto pb-0.5">
                        {availableDecks.slice(0, 7).map((d) => (
                          <button
                            key={d}
                            type="button"
                            onClick={() => setEditDeck(d)}
                            className={`shrink-0 rounded-md border px-2 py-0.5 text-[10px] font-semibold transition ${
                              normalizeDeckPath(editDeck) === d
                                ? "border-sky-600 bg-sky-600 text-white"
                                : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100 dark:border-white/10 dark:bg-[#0D1117] dark:text-[#9BA3B0]"
                            }`}
                          >
                            {d}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  <div>
                    <label className="mb-1 block text-xs font-bold">Tags</label>
                    <div className={`flex flex-wrap items-center gap-1 rounded-xl border px-2 py-1.5 ${inputSurface}`}>
                      {tagsList.map((t) => (
                        <span
                          key={t}
                          className="inline-flex items-center gap-1 rounded-md bg-sky-500/15 px-2 py-0.5 text-[11px] font-semibold text-sky-800 dark:text-sky-300"
                        >
                          #{t}
                          <button
                            type="button"
                            aria-label={`Remover tag ${t}`}
                            onClick={() => setTagsList((prev) => prev.filter((x) => x !== t))}
                            className="rounded hover:bg-sky-500/25"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </span>
                      ))}
                      <input
                        value={tagDraft}
                        onChange={(e) => setTagDraft(e.target.value)}
                        onKeyDown={handleTagKeyDown}
                        onBlur={() => {
                          if (tagDraft.trim()) addDraftTags(tagDraft);
                        }}
                        placeholder={tagsList.length ? "+ tag (Enter)" : "Ex.: NEF.1, ATLS (Enter)"}
                        className="min-w-[110px] flex-1 bg-transparent px-1 py-0.5 text-xs focus:outline-none"
                      />
                      {tagDraft.trim() && (
                        <button
                          type="button"
                          onClick={() => addDraftTags(tagDraft)}
                          className="inline-flex items-center gap-0.5 rounded-md bg-sky-600 px-1.5 py-0.5 text-[10px] font-bold text-white"
                        >
                          <Plus className="h-3 w-3" />
                          Add
                        </button>
                      )}
                    </div>
                    {filteredTagSuggestions.length > 0 && (
                      <div className="mt-1 flex flex-wrap gap-1">
                        {filteredTagSuggestions.map((sug) => (
                          <button
                            key={sug}
                            type="button"
                            onClick={() => addDraftTags(sug)}
                            className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-medium text-slate-600 hover:border-sky-400 hover:text-sky-700 dark:border-white/10 dark:bg-[#0D1117] dark:text-[#9BA3B0]"
                          >
                            + #{sug}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* Aviso caso exista rascunho da IA pendente ao visitar Visual ou HTML */}
            {aiDraft && tab !== "ai" && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-300/70 bg-indigo-50/80 px-3 py-2 text-xs text-indigo-950 dark:border-indigo-500/40 dark:bg-indigo-950/35 dark:text-indigo-200">
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <Sparkles className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
                  Você tem um rascunho da IA pendente na aba <strong>Editar com IA</strong>.
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => applyDraftToManualEditor(aiDraft, false)}
                    className="rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-indigo-700"
                  >
                    Aplicar aqui
                  </button>
                  <button
                    type="button"
                    onClick={() => setTab("ai")}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtn}`}
                  >
                    Voltar para IA
                  </button>
                </div>
              </div>
            )}

            {/* MODO VISUAL */}
            {tab === "visual" && (
              <div className="space-y-3.5">
                <VisualEditableField
                  label="Frente (Pergunta)"
                  value={editFront}
                  syncVersion={syncVersion}
                  dark={dark}
                  minHeightClass="min-h-[82px]"
                  onChange={setEditFront}
                />
                <VisualEditableField
                  label="Verso (Resposta & Lógica)"
                  value={editBack}
                  syncVersion={syncVersion}
                  dark={dark}
                  minHeightClass="min-h-[160px]"
                  onChange={setEditBack}
                  onOpenMedicalImage={() => setMedImgOpen(true)}
                />

                <div className="flex items-center justify-between pt-1">
                  <span className="text-[11px] tabular-nums text-slate-500 dark:text-[#9BA3B0]">
                    Frente: {stripCardHtml(editFront).length} chars · Verso: {stripCardHtml(editBack).length} chars
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowLivePreview((v) => !v)}
                    className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtn}`}
                  >
                    <Eye className="h-3.5 w-3.5 text-sky-500" />
                    <span>{showLivePreview ? "Ocultar preview de revisão" : "Preview como na revisão"}</span>
                  </button>
                </div>

                {showLivePreview && (
                  <FlashcardV4Preview card={currentWorkingCard} dark={dark} showBack />
                )}
              </div>
            )}

            {/* MODO ASSISTENTE IA — mantido montado via CSS para preservar histórico do chat ao alternar abas */}
            <div className={tab === "ai" ? "space-y-3" : "hidden"}>
              {/* Barra de ações 1-clique idêntica ao fluxo da aba de revisão */}
              <div className="space-y-2 rounded-2xl border border-indigo-200/80 bg-indigo-50/40 p-3 dark:border-indigo-500/30 dark:bg-indigo-950/20">
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={aiBusy || saving}
                    onClick={() => void handleRunAiOptimize()}
                    className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-sky-600 px-4 py-2 text-xs font-semibold text-white shadow-2xs transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700 disabled:opacity-50"
                  >
                    {aiOptimizing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                    <span>{aiOptimizing ? "Melhorando card..." : "✨ Melhorar o card (V4)"}</span>
                  </button>
                  <button
                    type="button"
                    disabled={aiBusy}
                    onClick={() => setAiSnippetMode((v) => !v)}
                    className={`rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                      aiSnippetMode || aiSnippet.trim()
                        ? "border-amber-500/60 bg-amber-50 text-amber-800 dark:border-amber-400/40 dark:bg-amber-950/50 dark:text-amber-200"
                        : subtleBtn
                    }`}
                  >
                    ✂️ Alterar trecho específico
                  </button>
                  <button
                    type="button"
                    disabled={aiBusy}
                    onClick={() => setMedImgOpen(true)}
                    className={`rounded-xl border px-3 py-2 text-xs font-semibold transition ${subtleBtn}`}
                  >
                    🖼️ Imagem médica
                  </button>
                </div>

                <div className="flex items-center justify-between gap-2">
                  <AnkiAiModelToggle disabled={aiBusy} />
                </div>

                {aiSnippet.trim() && (
                  <div className="flex items-center justify-between gap-2 rounded-lg border border-amber-300/70 bg-amber-50/90 px-2.5 py-1.5 text-[11px] text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/40 dark:text-amber-200">
                    <span className="truncate font-medium">
                      Trecho alvo: <strong>&ldquo;{aiSnippet.trim()}&rdquo;</strong>
                    </span>
                    <button
                      type="button"
                      onClick={() => setAiSnippet("")}
                      className="shrink-0 rounded p-0.5 opacity-75 hover:opacity-100"
                      aria-label="Limpar trecho alvo"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                )}

                {aiSnippetMode && (
                  <input
                    className={`w-full rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                    value={aiSnippet}
                    onChange={(e) => setAiSnippet(e.target.value)}
                    placeholder="Cole ou selecione no card abaixo o trecho exato a alterar..."
                  />
                )}

                <input
                  value={aiInstr}
                  disabled={aiBusy}
                  onChange={(e) => setAiInstr(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !aiBusy) {
                      e.preventDefault();
                      void handleRunAiOptimize();
                    }
                  }}
                  placeholder="Instrução adicional para Melhorar V4 (opcional — Enter executa)..."
                  className={`w-full rounded-xl border px-3 py-1.5 text-xs ${inputSurface}`}
                />

                {aiError && <p className="text-xs text-red-600 dark:text-red-400">{aiError}</p>}
              </div>

              {/* Preview SEMPRE VISÍVEL do card (Antes × Depois quando há rascunho da IA, ou card atual antes) */}
              {aiDraft ? (
                <div className="space-y-3 rounded-2xl border border-indigo-200/80 bg-slate-50/50 p-3 dark:border-indigo-500/30 dark:bg-[#0D1117]/50">
                  {aiMetaLine && (
                    <div className="text-[11px] font-medium text-indigo-700 dark:text-indigo-300">
                      {aiMetaLine}
                    </div>
                  )}

                  <FlashcardV4Compare
                    original={currentWorkingCard}
                    updated={activePreviewCard}
                    dark={dark}
                    onTextSelect={(txt) => setAiSnippet(txt)}
                  />

                  {/* Refino rápido direto sobre o rascunho */}
                  <div className="flex gap-2">
                    <input
                      className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                      value={aiRefineInstr}
                      disabled={aiBusy}
                      onChange={(e) => setAiRefineInstr(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey && !aiBusy) {
                          e.preventDefault();
                          void handleRunAiRefine();
                        }
                      }}
                      placeholder="Refinar trecho selecionado ou ajustar este rascunho..."
                    />
                    <button
                      type="button"
                      disabled={aiBusy || (!aiRefineInstr.trim() && !aiSnippet.trim())}
                      onClick={() => void handleRunAiRefine()}
                      className={`inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs font-semibold disabled:opacity-50 ${subtleBtn}`}
                    >
                      {aiRefining && <Loader2 className="h-3 w-3 animate-spin" />}
                      <span>{aiRefining ? "Refinando..." : "Refinar"}</span>
                    </button>
                  </div>

                  {/* Ações claras: Salvar direto em 1 clique, levar ao Visual ou descartar */}
                  <div className="flex flex-wrap items-center justify-center gap-2 pt-0.5">
                    <button
                      type="button"
                      disabled={saving || aiBusy}
                      onClick={() => void handleSave(activePreviewCard)}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-600 to-sky-600 px-4 py-2 text-xs font-bold text-white shadow-xs transition active:scale-[0.98] hover:from-emerald-700 hover:to-sky-700 disabled:opacity-50"
                    >
                      {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                      <span>{saving ? "Salvando..." : "Aplicar e salvar alteração"}</span>
                    </button>
                    <button
                      type="button"
                      disabled={saving || aiBusy}
                      onClick={() => applyDraftToManualEditor(activePreviewCard, true)}
                      className={`rounded-xl border px-3 py-2 text-xs font-semibold disabled:opacity-50 ${subtleBtn}`}
                    >
                      Editar no Visual
                    </button>
                    <button
                      type="button"
                      disabled={saving || aiBusy}
                      onClick={() => {
                        setAiDraft(null);
                        setAiRefineInstr("");
                        setAiSnippet("");
                        setAiSnippetMode(false);
                      }}
                      className={`rounded-xl border px-3 py-2 text-xs font-medium disabled:opacity-50 ${subtleBtn}`}
                    >
                      Descartar
                    </button>
                  </div>
                </div>
              ) : (
                <div className="space-y-1.5">
                  <FlashcardV4Preview
                    card={currentWorkingCard}
                    dark={dark}
                    showBack
                    onTextSelect={(txt) => setAiSnippet(txt)}
                  />
                  <p className="text-center text-[10px] text-slate-400 dark:text-[#7D8590]">
                    Dica: selecione qualquer texto no card acima para editar cirurgicamente ou converse com a IA abaixo.
                  </p>
                </div>
              )}

              {/* Chat cirúrgico sempre sincronizado com activePreviewCard (V4 ou atual) e atualizando aiDraft ao vivo */}
              <CardAiChat
                cardKey={cardIdentityKey}
                cardOriginal={currentWorkingCard}
                cardAtual={activePreviewCard}
                trechoSelecionado={aiSnippet.trim()}
                studyMode={studyMode}
                initialNote={aiNote}
                initialNoteSeq={aiNoteSeq}
                defaultOpen
                dark={dark}
                onCardDraft={(nextCard) => {
                  setAiDraft({
                    ...nextCard,
                    card_id: item.card.card_id,
                    note_id: item.card.note_id,
                    deck: editDeck || item.card.deck,
                    tags: nextCard.tags?.length ? nextCard.tags : activePreviewCard.tags || tagsList,
                  });
                }}
              />
            </div>

            {/* MODO HTML CRU */}
            {tab === "html" && (
              <div className="space-y-3">
                <CardMediaField
                  label="Frente (HTML)"
                  value={editFront}
                  onChange={setEditFront}
                  rows={4}
                  className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                />
                <CardMediaField
                  label="Verso (HTML)"
                  value={editBack}
                  onChange={setEditBack}
                  rows={7}
                  className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                />
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => setShowLivePreview((v) => !v)}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${subtleBtn}`}
                  >
                    {showLivePreview ? "Ocultar preview" : "Ver preview"}
                  </button>
                </div>
                {showLivePreview && (
                  <FlashcardV4Preview card={currentWorkingCard} dark={dark} showBack />
                )}
              </div>
            )}
          </div>

          {/* Rodapé fixo */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-3 sm:px-5 dark:border-[rgba(240,246,252,0.12)]">
            <span className="hidden text-[11px] text-slate-400 sm:inline dark:text-[#7D8590]">
              Atalho: Ctrl+S salva · Esc fecha
            </span>
            <div className="ml-auto flex items-center gap-2">
              <button
                type="button"
                disabled={saving}
                onClick={() => requestCloseOrNav("close")}
                className={`rounded-xl border px-4 py-2 text-xs font-semibold disabled:opacity-50 ${subtleBtn}`}
              >
                Fechar
              </button>
              <button
                type="button"
                disabled={saving || aiBusy}
                onClick={() => void handleSave()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:bg-sky-700 disabled:opacity-50"
              >
                {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>
                  {saving ? "Salvando..." : aiDraft ? "Salvar versão da IA" : "Salvar alterações"}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Modal de Imagem Médica */}
      {medImgOpen && (
        <MedicalImageModal
          open={medImgOpen}
          frente={activePreviewCard.frente}
          verso={activePreviewCard.verso}
          onClose={() => setMedImgOpen(false)}
          onApplied={(next) => {
            if (aiDraft || tab === "ai") {
              setAiDraft({
                ...activePreviewCard,
                frente: next.frente,
                verso: next.verso,
              });
            } else {
              setEditFront(next.frente);
              setEditBack(next.verso);
              setSyncVersion((v) => v + 1);
            }
            setMedImgOpen(false);
            setInfoMsg("Imagem médica inserida! Confira e salve as alterações.");
          }}
        />
      )}

      {/* Modal de Fragmentação de Card */}
      {splitOpen && (
        <SplitCardModal
          open={splitOpen}
          card={activePreviewCard}
          originalIndex={item.index ?? undefined}
          availableDecks={availableDecks}
          dark={dark}
          studyMode={studyMode}
          onClose={() => setSplitOpen(false)}
          onApplied={(res, ctx) => {
            setSplitOpen(false);
            if (ctx.acao_original === "suspend") {
              setEditSuspended(true);
              onSplitCompleted({ origItem: item, suspended: true });
            } else if (ctx.acao_original === "replace" && ctx.firstCard) {
              const first = ctx.firstCard;
              setEditFront(first.frente || editFront);
              setEditBack(first.verso || editBack);
              setAiDraft(null);
              setSyncVersion((v) => v + 1);
              onSplitCompleted({
                origItem: item,
                replacedCard: {
                  ...item.card,
                  frente: first.frente,
                  verso: first.verso,
                  deck: first.deck || item.card.deck,
                  tags: first.tags?.length ? first.tags : item.card.tags,
                },
              });
            } else {
              onSplitCompleted({ origItem: item });
            }
            setInfoMsg(`Fragmentação concluída (+${res.added_new} novo(s) na fila do Anki).`);
          }}
        />
      )}
    </>
  );
}
