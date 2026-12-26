import type { RestoreApkgMediaResult } from "../lib/api";
import { MedicalImageModal } from "../components/MedicalImageModal";
import { SplitCardModal } from "../components/SplitCardModal";
import type { SplitApplyResult, SplitGeneratedCard, SplitOriginalAction } from "../lib/api";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Clipboard,
  CloudOff,
  Download,
  Edit3,
  Image as ImageIcon,
  Layers,
  Loader2,
  Moon,
  MoreHorizontal,
  PauseCircle,
  Plus,
  RefreshCw,
  Search,
  Send,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Trash2,
  Trophy,
  Undo2,
  X,
  ArrowUp,
  ArrowDown,
} from "lucide-react";
import { AnkiCollectionBrowser } from "../components/AnkiCollectionBrowser";
import { CardAiChat } from "../components/CardAiChat";
import { CardMediaField } from "../components/CardMediaField";
import { FlashcardV4Compare, FlashcardV4Preview, type ReviewFeedbackFlash } from "../components/FlashcardV4Preview";
import { PerguntasCard } from "../components/PerguntasCard";
import {
  getAnkiDecks,
  normalizeDeckPath,
  normalizeTagList,
  pullCollectionFromAnki,
  pullDueTodayFromAnki,
  sendCardsToAnki,
  sendCollectionInChunks,
  syncQueueWithAnki,
  type SyncFailureDetail,
} from "../lib/ankiLocal";
import { ankiCall as ankiLocalCall } from "../lib/ankiLocal";
import {
  addExtraAllowance,
  addSessionLapsedKey,
  applyCardOptimizationToAgenda,
  applyCollectionUpdatesToAgenda,
  buildReviewQueue,
  clampNewLimit,
  clampReviewLimit,
  clearSessionLapsedKeys,
  computeAnkiIntervals,
  computeAreaSummaries,
  computeSessionTypeCounts,
  createDefaultRoutineConfig,
  enqueueOfflineAnswer,
  enqueueOfflineCardSave,
  applyLocalSrsTransition,
  estimateAnswerIntervalDays,
  getAnkiStudyDayKey,
  getAreaVisualMeta,
  getCardReviewKey,
  getEffectiveTypeLimits,
  isLearningCard,
  isNewCard,
  loadCachedAcervoEdits,
  loadCachedAgenda,
  loadOfflineCardSaves,
  loadOfflineOutbox,
  loadRoutineConfig,
  NEW_LIMIT_PRESETS,
  recordFutureScheduled,
  recordTodayAnswer,
  removeFutureScheduled,
  removeLapsedKey,
  removeOfflineAnswerByCardId,
  removeOfflineAnswers,
  removeOfflineCardSaves,
  removeTodayAnswer,
  restoreFutureScheduledEntry,
  REVIEW_LIMIT_PRESETS,
  sanitizeRoutineConfig,
  saveCachedAcervoEdit,
  saveCachedAgenda,
  saveLapsedCardsState,
  saveRoutineConfig,
  stripCardHtml,
  syncStudyDayRollover,
  type FutureScheduledEntry,
  type LapsedCardsState,
  type OfflineAnswerItem,
  type UndoHistoryEntry,
} from "../lib/ankiReview";
import { api, extractAiMeta, formatAiMeta, isTransientNetworkError, type AiMeta, type StudyMode } from "../lib/api";
import type {
  AgendaCard,
  AnkiOrderMode,
  AnkiQueue,
  AnkiReviewOrder,
  AnkiRoutineConfig,
  PerguntaPendente,
  SyncConflictStrategy,
  V4Card,
} from "../lib/types";

type SubTab = "revisar" | "criar" | "colecao" | "reciclar" | "sync";
type CreateMode = "foto" | "texto" | "tema" | "pdf";
type ReviewView = "decks" | "session";

const DECK_ORDER_KEY = "estudos_v2_anki_deck_order";
const STUDY_MODE_KEY = "estudos_v2_anki_study_mode";
const SYNC_CONFLICT_STRATEGY_KEY = "estudos_v2_anki_conflict_strategy";

const CONTEXTUALIZAR_INSTRUCTION =
  "Contextualize este card no padrão Flashcard V4 para quem está revisando o tema do zero: " +
  "mantenha a resposta direta clara no topo e acrescente a lógica clínica ou mecanismo de forma visual e escaneável (sem textão e sem redundância).";

interface Props {
  dark: boolean;
  ankiUrl: string;
  prefillText: string;
  prefillTag: string;
  syncedAreaLimits?: Record<string, number>;
  syncedRoutineConfig?: AnkiRoutineConfig;
  syncedDeckOrder?: string[];
  onSaveDeckOrder?: (order: string[]) => Promise<void> | void;
  onSaveAreaLimits?: (limits: Record<string, number>) => Promise<void> | void;
  onSaveRoutineConfig?: (routine: AnkiRoutineConfig) => Promise<void> | void;
  onClearPrefill: () => void;
  onQueueChange: () => void;
}

const EASE_META: Array<{ ease: number; label: string; tone: ReviewFeedbackFlash["tone"] }> = [
  { ease: 1, label: "Errei", tone: "red" },
  { ease: 2, label: "Difícil", tone: "amber" },
  { ease: 3, label: "Bom", tone: "sky" },
  { ease: 4, label: "Fácil", tone: "emerald" },
];

function createSeededRng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}


function StudyModeSelector({
  value,
  onChange,
  disabled = false,
}: {
  value: StudyMode;
  onChange: (mode: StudyMode) => void;
  disabled?: boolean;
}) {
  return null;
}


function AiStatusLine({ meta, running, onCancel }: { meta: AiMeta | null; running: boolean; onCancel: () => void }) {
  if (!meta && !running) return null;
  return (
    <div className="mt-1.5 flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
      {meta && <span title={meta.fallback_used ? "Fallback automático para OpenRouter" : undefined}>IA: {formatAiMeta(meta)}</span>}
      {running && (
        <button type="button" onClick={onCancel} className="underline decoration-dotted underline-offset-2 hover:text-slate-700 dark:hover:text-slate-200">
          Cancelar
        </button>
      )}
    </div>
  );
}

export function AnkiPage({
  dark,
  ankiUrl,
  prefillText,
  prefillTag,
  syncedAreaLimits,
  syncedRoutineConfig,
  syncedDeckOrder,
  onSaveRoutineConfig,
  onSaveDeckOrder,
  onClearPrefill,
  onQueueChange,
}: Props) {
  const [sub, setSub] = useState<SubTab>("revisar");
  const [moreOpen, setMoreOpen] = useState(false);
  const [cardDark, setCardDark] = useState(dark);
  const [studyMode, setStudyMode] = useState<StudyMode>(() => {
    try {
      return localStorage.getItem(STUDY_MODE_KEY) === "estrategica" ? "estrategica" : "rapida";
    } catch {
      return "rapida";
    }
  });
  const [deckOrder, setDeckOrder] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem(DECK_ORDER_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === "string" && x.trim().length > 0) : [];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    if (!Array.isArray(syncedDeckOrder) || syncedDeckOrder.length === 0) return;
    const clean = syncedDeckOrder.filter((x): x is string => typeof x === "string" && x.trim().length > 0);
    if (clean.length === 0) return;
    setDeckOrder((prev) => {
      if (prev.length === clean.length && prev.every((v, i) => v === clean[i])) return prev;
      try {
        localStorage.setItem(DECK_ORDER_KEY, JSON.stringify(clean));
      } catch {
        // ignora
      }
      return clean;
    });
  }, [syncedDeckOrder]);

  const updateStudyMode = useCallback((mode: StudyMode) => {
    setStudyMode(mode);
    try {
      localStorage.setItem(STUDY_MODE_KEY, mode);
    } catch {
      // ignora localStorage indisponivel
    }
  }, []);
  const [contextualizing, setContextualizing] = useState(false);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");
  const [splitTarget, setSplitTarget] = useState<{ mode: "review" | "recycle"; card: V4Card; origIdx: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [aiRunning, setAiRunning] = useState(false);
  const [aiMeta, setAiMeta] = useState<AiMeta | null>(null);
  const aiAbortRef = useRef<AbortController | null>(null);
  const aiCancelledRef = useRef(false);
  const actionLockRef = useRef(false);
  const answerLockRef = useRef(false);
  const undoLockRef = useRef(false);
  const moreMenuRef = useRef<HTMLDivElement | null>(null);

  // Revisar — estado da agenda, áreas, rotina completa e sessão mobile
  const [agendaLoaded, setAgendaLoaded] = useState(false);
  const [agendaLoading, setAgendaLoading] = useState(false);
  const [agendaSlow, setAgendaSlow] = useState(false);
  const [agendaOffline, setAgendaOffline] = useState(false);
  const [agendaData, setAgendaData] = useState("");
  const [agendaCards, setAgendaCards] = useState<AgendaCard[]>([]);
  const [serverDoneByDeck, setServerDoneByDeck] = useState<Record<string, { new?: number; review?: number; learning?: number; total?: number }>>({});

  const [reviewView, setReviewView] = useState<ReviewView>("decks");
  const [selectedArea, setSelectedArea] = useState<string>("ALL");
  const [routineConfig, setRoutineConfig] = useState<AnkiRoutineConfig>(() => loadRoutineConfig(undefined, syncedAreaLimits));
  const [limitsModalOpen, setLimitsModalOpen] = useState(false);
  const [focusedLimitArea, setFocusedLimitArea] = useState<string | null>(null);
  const [draftRoutine, setDraftRoutine] = useState<AnkiRoutineConfig>(() => createDefaultRoutineConfig());

  const [initialRollover] = useState(() => syncStudyDayRollover());
  const [studyDayKey, setStudyDayKey] = useState<string>(initialRollover.studyDayKey);
  const studyDayKeyRef = useRef<string>(initialRollover.studyDayKey);
  const [todayProgress, setTodayProgress] = useState(() => initialRollover.progress);
  const [extraAllowance, setExtraAllowance] = useState<Record<string, number>>(() => initialRollover.extraAllowance);
  const [lapsedState, setLapsedState] = useState<LapsedCardsState>(() => initialRollover.lapsedState);
  const [futureScheduled, setFutureScheduled] = useState<Record<string, FutureScheduledEntry>>(
    () => initialRollover.futureScheduled
  );
  const [skippedKeys, setSkippedKeys] = useState<string[]>([]);
  const [pinnedUndoKey, setPinnedUndoKey] = useState<string | null>(null);
  const [sessionRandomSeed, setSessionRandomSeed] = useState<number>(() => Date.now());
  const [offlineOutbox, setOfflineOutbox] = useState<OfflineAnswerItem[]>(() => loadOfflineOutbox());
  const [flushingOutbox, setFlushingOutbox] = useState(false);

  const [revealed, setRevealed] = useState(false);
  const [feedbackFlash, setFeedbackFlash] = useState<ReviewFeedbackFlash | null>(null);
  const [undoStack, setUndoStack] = useState<UndoHistoryEntry[]>([]);
  const [streak, setStreak] = useState(0);
  const [progressPulseKey, setProgressPulseKey] = useState(0);
  const [undoToast, setUndoToast] = useState("");
  const undoToastTimerRef = useRef<number | null>(null);

  const [revOptInstr, setRevOptInstr] = useState("");
  const [revOptDraft, setRevOptDraft] = useState<V4Card | null>(null);
  const [revAiNote, setRevAiNote] = useState("");
  const [revAiNoteSeq, setRevAiNoteSeq] = useState(0);
  const [revPerguntas, setRevPerguntas] = useState<PerguntaPendente[]>([]);
  const [revSnippetMode, setRevSnippetMode] = useState(false);
  const [revSnippet, setRevSnippet] = useState("");
  const [revDraftRefineInstr, setRevDraftRefineInstr] = useState("");
  const [revDraftSnippetMode, setRevDraftSnippetMode] = useState(false);
  const [revDraftSnippet, setRevDraftSnippet] = useState("");
  const [revEditOpen, setRevEditOpen] = useState(false);
  const [revEditDeck, setRevEditDeck] = useState("");
  const [revEditTags, setRevEditTags] = useState("");
  const [revEditFront, setRevEditFront] = useState("");
  const [revEditBack, setRevEditBack] = useState("");
  const [revEditSaving, setRevEditSaving] = useState(false);
  const [revEditError, setRevEditError] = useState("");

  // Criar V4
  const [createMode, setCreateMode] = useState<CreateMode>("foto");
  const [tagPadrao, setTagPadrao] = useState("");
  const [qtd, setQtd] = useState(3);
  const [qFile, setQFile] = useState<File | null>(null);
  const [qPreviewUrl, setQPreviewUrl] = useState("");
  const [qGab, setQGab] = useState("");
  const [qFoco, setQFoco] = useState("");
  const [qInfo, setQInfo] = useState<{ gab: string; raciocinio: string } | null>(null);
  const [qPerguntas, setQPerguntas] = useState<PerguntaPendente[]>([]);
  const [srcText, setSrcText] = useState("");
  const [temaText, setTemaText] = useState("");
  const [focoText, setFocoText] = useState("");
  const [pdfChunks, setPdfChunks] = useState<Array<{ index: number; title: string; text: string; chars: number }>>([]);
  const [pdfSelected, setPdfSelected] = useState<number[]>([]);
  const [genCards, setGenCards] = useState<V4Card[]>([]);
  const [editInputs, setEditInputs] = useState<Record<number, string>>({});
  const [deckDest, setDeckDest] = useState("Residência Médica");
  const [exportText, setExportText] = useState("");
  const [exportNote, setExportNote] = useState("");

  // Reciclar
  const [acervoSummary, setAcervoSummary] = useState<{ total: number; issue_counts: Record<string, number> } | null>(null);
  const [recQuery, setRecQuery] = useState("");
  const [recFiltro, setRecFiltro] = useState("todos");
  const [recItems, setRecItems] = useState<Array<{ index: number; total_len: number; has_image: boolean; preview: string; card: V4Card }>>([]);
  const [recSelIdx, setRecSelIdx] = useState<number | null>(null);
  const [recInstr, setRecInstr] = useState("");
  const [recCand, setRecCand] = useState<V4Card | null>(null);
  const [recAiNote, setRecAiNote] = useState("");
  const [recAiNoteSeq, setRecAiNoteSeq] = useState(0);
  const [recRefino, setRecRefino] = useState("");
  const [recPerguntas, setRecPerguntas] = useState<PerguntaPendente[]>([]);
  const [recSnippetMode, setRecSnippetMode] = useState(false);
  const [recSnippet, setRecSnippet] = useState("");
  const [recDraftSnippetMode, setRecDraftSnippetMode] = useState(false);
  const [recDraftSnippet, setRecDraftSnippet] = useState("");
  const [dups, setDups] = useState<Array<{ index_a: number; index_b: number; similarity: number; preview_a: string; preview_b: string }>>([]);

  // Sync
  const [queue, setQueue] = useState<AnkiQueue | null>(null);
  const [syncDeck, setSyncDeck] = useState("Residência Médica");
  const [conflictStrategy, setConflictStrategy] = useState<SyncConflictStrategy>(() => {
    try {
      const raw = localStorage.getItem(SYNC_CONFLICT_STRATEGY_KEY);
      if (raw === "last_write_wins" || raw === "site_wins" || raw === "anki_wins") return raw;
    } catch {
      // ignore storage errors
    }
    return "last_write_wins";
  });
  const [localDecks, setLocalDecks] = useState<string[]>([]);
  const [pullDeck, setPullDeck] = useState("ALL");
  const [syncLogs, setSyncLogs] = useState<string[]>([]);
  const [syncReport, setSyncReport] = useState<{
    summaryLine: string;
    confirmedCount: number;
    failedCount: number;
    failures: SyncFailureDetail[];
  } | null>(null);

  useEffect(() => {
    setCardDark(dark);
  }, [dark]);

  // Mescla rotina vinda do servidor caso não haja configuração local personalizada
  useEffect(() => {
    if (syncedRoutineConfig && typeof syncedRoutineConfig === "object") {
      setRoutineConfig((prev) => {
        if (Object.keys(prev.by_deck).length > 0) return prev;
        return saveRoutineConfig(sanitizeRoutineConfig(syncedRoutineConfig));
      });
      return;
    }
    if (syncedAreaLimits && typeof syncedAreaLimits === "object" && Object.keys(syncedAreaLimits).length > 0) {
      setRoutineConfig((prev) => {
        if (Object.keys(prev.by_deck).length > 0) return prev;
        return loadRoutineConfig(undefined, syncedAreaLimits);
      });
    }
  }, [syncedRoutineConfig, syncedAreaLimits]);

  useEffect(() => {
    studyDayKeyRef.current = studyDayKey;
  }, [studyDayKey]);

  const checkStudyDayRollover = useCallback(() => {
    const currentKey = getAnkiStudyDayKey();
    if (currentKey === studyDayKeyRef.current) return;
    const next = syncStudyDayRollover();
    studyDayKeyRef.current = next.studyDayKey;
    setStudyDayKey(next.studyDayKey);
    setTodayProgress(next.progress);
    setExtraAllowance(next.extraAllowance);
    setLapsedState(next.lapsedState);
    setFutureScheduled(next.futureScheduled);
    setSkippedKeys([]);
    setPinnedUndoKey(null);
    setRevealed(false);
    setUndoStack([]);
    setStreak(0);
  }, []);

  // Detecta virada do dia de estudo às 04:00 (load, retorno de segundo plano e timer leve de 60s)
  useEffect(() => {
    checkStudyDayRollover();
    const onVisibility = () => {
      if (document.visibilityState === "visible") checkStudyDayRollover();
    };
    window.addEventListener("focus", checkStudyDayRollover);
    document.addEventListener("visibilitychange", onVisibility);
    const timer = window.setInterval(checkStudyDayRollover, 60_000);
    return () => {
      window.removeEventListener("focus", checkStudyDayRollover);
      document.removeEventListener("visibilitychange", onVisibility);
      window.clearInterval(timer);
    };
  }, [checkStudyDayRollover]);

  useEffect(() => {
    if (!moreOpen) return;
    const onDown = (e: MouseEvent) => {
      if (moreMenuRef.current && !moreMenuRef.current.contains(e.target as Node)) setMoreOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [moreOpen]);

  useEffect(() => {
    if (prefillText) {
      setSrcText(prefillText);
      if (prefillTag) setTagPadrao(prefillTag);
      setCreateMode("texto");
      setQtd(6);
      setSub("criar");
      onClearPrefill();
    }
  }, [prefillText, prefillTag, onClearPrefill]);

  const flushOfflineOutbox = useCallback(async () => {
    const pending = loadOfflineOutbox();
    const pendingSaves = loadOfflineCardSaves();
    if (!pending.length && !pendingSaves.length) {
      setOfflineOutbox([]);
      return;
    }
    setFlushingOutbox(true);
    const sentIds: string[] = [];
    const sentSaveIds: string[] = [];
    try {
      for (const item of pending) {
        try {
          await api.enqueueAnswer({
            card_id: item.card_id,
            ease: item.ease,
            deck: item.deck,
            frente: item.frente,
          });
          sentIds.push(item.id);
        } catch (err) {
          if (isTransientNetworkError(err)) break;
        }
      }
      for (const sItem of pendingSaves) {
        try {
          await api.saveAgendaCard({
            index: sItem.index,
            card_id: sItem.card_id,
            note_id: sItem.note_id,
            card: sItem.card,
            enqueue_edit: sItem.enqueue_edit,
          });
          sentSaveIds.push(sItem.id);
        } catch (err) {
          if (isTransientNetworkError(err)) break;
        }
      }
      if (sentIds.length) {
        const remaining = removeOfflineAnswers(sentIds);
        setOfflineOutbox(remaining);
        onQueueChange();
      }
      if (sentSaveIds.length) {
        removeOfflineCardSaves(sentSaveIds);
        onQueueChange();
      }
    } finally {
      setFlushingOutbox(false);
    }
  }, [onQueueChange]);

  const loadAgendaFromServer = useCallback(async (forceRefresh = false) => {
    const cached = loadCachedAgenda();
    if (cached && !agendaLoaded) {
      setAgendaData(cached.agenda_data || "");
      setAgendaCards(cached.cards || []);
    }

    setAgendaLoading(true);
    setAgendaSlow(false);
    const slowTimer = window.setTimeout(() => setAgendaSlow(true), 1600);
    try {
      const res = await api.getAgenda(forceRefresh);
      let nextCards = Array.isArray(res.cards) ? res.cards.filter((c) => c && typeof c === "object") : [];
      const pendingSaves = loadOfflineCardSaves();
      for (const sItem of pendingSaves) {
        nextCards = applyCardOptimizationToAgenda(nextCards, sItem.index ?? -1, {
          ...sItem.card,
          card_id: sItem.card_id ?? sItem.card.card_id,
          note_id: sItem.note_id ?? sItem.card.note_id,
        });
      }
      const nextDate = res.agenda_data || "";
      const srvDone = (res as { today_done_by_deck?: Record<string, { new?: number; review?: number; learning?: number; total?: number }> }).today_done_by_deck;
      if (srvDone && typeof srvDone === "object") setServerDoneByDeck(srvDone);
      setAgendaData(nextDate);
      setAgendaCards(nextCards);
      setAgendaOffline(false);
      setAgendaLoaded(true);
      saveCachedAgenda({ agenda_data: nextDate, agenda_idx: res.agenda_idx || 0, cards: nextCards });
      setError("");
    } catch (e) {
      if (cached && cached.cards.length > 0) {
        setAgendaOffline(true);
        setAgendaLoaded(true);
      } else {
        setError((e as Error).message);
      }
    } finally {
      window.clearTimeout(slowTimer);
      setAgendaLoading(false);
      setAgendaSlow(false);
    }
  }, [agendaLoaded]);

  useEffect(() => {
    if (sub === "revisar" && !agendaLoaded) {
      loadAgendaFromServer(false);
      flushOfflineOutbox();
    }
    if (sub === "sync") {
      flushOfflineOutbox();
      api.getQueue(true).then(setQueue).catch((e) => setError((e as Error).message));
      getAnkiDecks(ankiUrl).then(setLocalDecks).catch(() => setLocalDecks([]));
    }
  }, [sub, agendaLoaded, ankiUrl, loadAgendaFromServer, flushOfflineOutbox]);

  // Tenta reenviar respostas offline automaticamente quando a conexão voltar
  useEffect(() => {
    const onOnline = () => {
      flushOfflineOutbox();
    };
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [flushOfflineOutbox]);

  const clearFeedback = () => {
    setError("");
    setOkMsg("");
  };

  async function runGuarded<T>(fn: () => Promise<T>): Promise<T | undefined> {
    if (actionLockRef.current) return undefined;
    actionLockRef.current = true;
    setBusy(true);
    try {
      return await fn();
    } finally {
      actionLockRef.current = false;
      aiAbortRef.current = null;
      setAiRunning(false);
      setBusy(false);
    }
  }

  function aiOpts(): { signal: AbortSignal } {
    const c = new AbortController();
    aiAbortRef.current = c;
    aiCancelledRef.current = false;
    setAiRunning(true);
    return { signal: c.signal };
  }

  function cancelAi() {
    aiCancelledRef.current = true;
    aiAbortRef.current?.abort();
  }

  /** Registra provedor/modelo/tempo da resposta e devolve o rótulo para o toast. */
  function aiLabel(env: Parameters<typeof extractAiMeta>[0]): string {
    const m = extractAiMeta(env);
    if (m) setAiMeta(m);
    const l = formatAiMeta(m);
    return l ? ` · ${l}` : "";
  }

  function aiErrMsg(e: unknown): string {
    return aiCancelledRef.current ? "Operação de IA cancelada." : (e as Error).message;
  }

  const allLapsedKeys = useMemo(
    () => Array.from(new Set([...lapsedState.carryoverKeys, ...lapsedState.sessionKeys])),
    [lapsedState.carryoverKeys, lapsedState.sessionKeys]
  );

  // Sumário por área e fila de revisão respeitando metas por tipo e ordenação configuradas
  const areaSummaries = useMemo(() => {
    const raw = computeAreaSummaries(agendaCards, routineConfig, todayProgress.doneKeysByDeck, extraAllowance, {
      lapsedKeys: lapsedState.carryoverKeys,
      learningDoneKeys: todayProgress.learningDoneKeys,
      futureScheduled,
      studyDayKey,
      serverDoneByDeck,
    });
    const orderIdx = new Map<string, number>();
    deckOrder.forEach((name, idx) => {
      if (!orderIdx.has(name)) orderIdx.set(name, idx);
    });
    return [...raw].sort((a, b) => {
      const ia = orderIdx.has(a.deck) ? orderIdx.get(a.deck)! : Number.MAX_SAFE_INTEGER;
      const ib = orderIdx.has(b.deck) ? orderIdx.get(b.deck)! : Number.MAX_SAFE_INTEGER;
      if (ia !== ib) return ia - ib;
      return a.deck.localeCompare(b.deck, "pt-BR", { sensitivity: "base" });
    });
  }, [
    agendaCards,
    routineConfig,
    todayProgress.doneKeysByDeck,
    todayProgress.learningDoneKeys,
    extraAllowance,
    lapsedState.carryoverKeys,
    futureScheduled,
    serverDoneByDeck,
    studyDayKey,
    deckOrder,
  ]);

  const moveDeckOrder = useCallback(
    (deckName: string, delta: -1 | 1) => {
      const currentVisible = areaSummaries.map((a) => a.deck);
      const idx = currentVisible.indexOf(deckName);
      const targetIdx = idx + delta;
      if (idx < 0 || targetIdx < 0 || targetIdx >= currentVisible.length) return;
      const reorderedVisible = [...currentVisible];
      const [moved] = reorderedVisible.splice(idx, 1);
      reorderedVisible.splice(targetIdx, 0, moved);
      const hiddenSaved = deckOrder.filter((d) => !reorderedVisible.includes(d));
      const nextOrder = [...reorderedVisible, ...hiddenSaved];
      setDeckOrder(nextOrder);
      try {
        localStorage.setItem(DECK_ORDER_KEY, JSON.stringify(nextOrder));
      } catch {
        // ignora
      }
      if (onSaveDeckOrder) {
        void onSaveDeckOrder(nextOrder);
      }
    },
    [areaSummaries, deckOrder, onSaveDeckOrder]
  );

  const totalPendingInGoals = useMemo(
    () => areaSummaries.reduce((acc, s) => acc + s.pendingInGoal, 0),
    [areaSummaries]
  );
  const totalDoneToday = useMemo(
    () => areaSummaries.reduce((acc, s) => acc + s.doneToday, 0),
    [areaSummaries]
  );
  const totalPendingAgendaAll = useMemo(
    () => areaSummaries.reduce((acc, s) => acc + s.pendingTotal, 0),
    [areaSummaries]
  );

  const rawReviewQueue = useMemo(() => {
    const rng = createSeededRng(sessionRandomSeed);
    return buildReviewQueue(agendaCards, routineConfig, todayProgress.doneKeysByDeck, selectedArea, extraAllowance, {
      randomFn: rng,
      lapsedKeys: lapsedState.carryoverKeys,
      learningDoneKeys: todayProgress.learningDoneKeys,
      futureScheduled,
      studyDayKey,
      serverDoneByDeck,
    });
  }, [
    agendaCards,
    serverDoneByDeck,
    routineConfig,
    todayProgress.doneKeysByDeck,
    todayProgress.learningDoneKeys,
    selectedArea,
    extraAllowance,
    sessionRandomSeed,
    lapsedState.carryoverKeys,
    futureScheduled,
    studyDayKey,
  ]);

  const orderedReviewQueue = useMemo(() => {
    let list = rawReviewQueue;
    if (skippedKeys.length) {
      const skipOrder = new Map(skippedKeys.map((k, idx) => [k, idx]));
      list = [...list].sort((a, b) => {
        const sa = skipOrder.get(a.reviewKey);
        const sb = skipOrder.get(b.reviewKey);
        if (sa === undefined && sb === undefined) return 0;
        if (sa === undefined) return -1;
        if (sb === undefined) return 1;
        return sa - sb;
      });
    }
    if (pinnedUndoKey) {
      const pinIdx = list.findIndex((item) => item.reviewKey === pinnedUndoKey);
      if (pinIdx > 0) {
        const copy = [...list];
        const [pinned] = copy.splice(pinIdx, 1);
        copy.unshift(pinned);
        return copy;
      }
    }
    return list;
  }, [rawReviewQueue, skippedKeys, pinnedUndoKey]);

  const curEntry = orderedReviewQueue.length > 0 ? orderedReviewQueue[0] : null;
  const buttonIntervals = useMemo(
    () => computeAnkiIntervals(curEntry?.card, curEntry?.card?.deck_config),
    [curEntry?.card]
  );
  const sessionTypeCounts = useMemo(
    () => computeSessionTypeCounts(orderedReviewQueue, allLapsedKeys),
    [orderedReviewQueue, allLapsedKeys]
  );
  const selectedAreaSummary = useMemo(
    () => (selectedArea === "ALL" ? null : areaSummaries.find((s) => s.deck === selectedArea) || null),
    [selectedArea, areaSummaries]
  );

  const sessionDoneCount = selectedArea === "ALL" ? totalDoneToday : selectedAreaSummary?.doneToday ?? 0;
  const sessionTotalTarget = sessionDoneCount + orderedReviewQueue.length;
  const currentCardDisplay = curEntry ? Math.min(sessionDoneCount + 1, Math.max(1, sessionTotalTarget)) : sessionDoneCount;
  const progressPct = sessionTotalTarget > 0 ? Math.min(100, Math.round((sessionDoneCount / sessionTotalTarget) * 100)) : 100;

  const remainingUnansweredInSelection =
    selectedArea === "ALL" ? totalPendingAgendaAll : selectedAreaSummary?.pendingTotal ?? 0;

  const showUndoToastMessage = useCallback((msg: string) => {
    if (undoToastTimerRef.current) {
      window.clearTimeout(undoToastTimerRef.current);
    }
    setUndoToast(msg);
    undoToastTimerRef.current = window.setTimeout(() => {
      setUndoToast("");
      undoToastTimerRef.current = null;
    }, 2200);
  }, []);

  const openAreaReview = (deck: string) => {
    checkStudyDayRollover();
    clearFeedback();
    setSelectedArea(deck);
    setSkippedKeys([]);
    setPinnedUndoKey(null);
    setUndoStack([]);
    setStreak(0);
    setSessionRandomSeed(Date.now());
    setRevealed(false);
    setRevOptInstr("");
    setRevOptDraft(null);
    setRevPerguntas([]);
    setRevSnippet("");
    setRevSnippetMode(false);
    setRevDraftRefineInstr("");
    setRevDraftSnippet("");
    setRevDraftSnippetMode(false);
    setFeedbackFlash(null);
    setReviewView("session");
  };

  const openLimitsModal = (focusDeck: string | null = null) => {
    const clonedByDeck: Record<string, { new_limit: number; review_limit: number | null }> = {
      ...routineConfig.by_deck,
    };
    for (const s of areaSummaries) {
      if (!clonedByDeck[s.deck]) {
        const eff = getEffectiveTypeLimits(s.deck, routineConfig);
        clonedByDeck[s.deck] = { new_limit: eff.new_limit, review_limit: eff.review_limit };
      }
    }
    setDraftRoutine({
      global_default: { ...routineConfig.global_default },
      by_deck: clonedByDeck,
      order_mode: routineConfig.order_mode,
      review_order: routineConfig.review_order,
    });
    setFocusedLimitArea(focusDeck);
    setLimitsModalOpen(true);
  };

  const handleSaveLimitsModal = () => {
    const saved = saveRoutineConfig(draftRoutine);
    setRoutineConfig(saved);
    setLimitsModalOpen(false);
    setFocusedLimitArea(null);
    setOkMsg("Rotina e limites por área salvos.");
    onSaveRoutineConfig?.(saved);
  };

  const handleStudyMoreInArea = () => {
    const activeDayKey = getAnkiStudyDayKey();
    if (selectedArea === "ALL") {
      let nextExtra = extraAllowance;
      for (const s of areaSummaries) {
        if (s.pendingTotal > s.pendingInGoal) {
          nextExtra = addExtraAllowance(activeDayKey, s.deck, 10);
        }
      }
      setExtraAllowance({ ...nextExtra });
    } else {
      const nextExtra = addExtraAllowance(activeDayKey, selectedArea, 15);
      setExtraAllowance({ ...nextExtra });
    }
    setRevealed(false);
    setSkippedKeys([]);
  };

  const answerCurrent = useCallback(
    async (ease: number) => {
      if (!curEntry || answerLockRef.current || actionLockRef.current || undoLockRef.current) return;
      answerLockRef.current = true;
      setBusy(true);
      try {
        clearFeedback();
        const activeDayKey = getAnkiStudyDayKey();
        if (activeDayKey !== studyDayKeyRef.current) {
          const rolled = syncStudyDayRollover(activeDayKey);
          studyDayKeyRef.current = rolled.studyDayKey;
          setStudyDayKey(rolled.studyDayKey);
          setTodayProgress(rolled.progress);
          setExtraAllowance(rolled.extraAllowance);
          setLapsedState(rolled.lapsedState);
          setFutureScheduled(rolled.futureScheduled);
        }

        const { card, deck, reviewKey, origIdx } = curEntry;
        const meta = EASE_META.find((m) => m.ease === ease) || EASE_META[2];
        const prevStreak = streak;
        const isGoodOrEasy = ease === 3 || ease === 4;
        const isLapse = ease === 1;
        const prevLapsedState: LapsedCardsState = {
          date: lapsedState.date,
          sessionKeys: [...lapsedState.sessionKeys],
          carryoverKeys: [...lapsedState.carryoverKeys],
        };
        const prevFutureEntry = futureScheduled[reviewKey] || null;
        const nextStreak = isGoodOrEasy ? prevStreak + 1 : 0;
        setStreak(nextStreak);
        if (isGoodOrEasy) {
          setProgressPulseKey((k) => k + 1);
        }
        const flashLabel =
          isGoodOrEasy && nextStreak >= 2
            ? `🔥 ${nextStreak}x · +1`
            : isGoodOrEasy
            ? `+1 · ${meta.label}`
            : meta.label;
        setFeedbackFlash({ id: Date.now(), label: flashLabel, tone: meta.tone });

        const intervalDays = isLapse ? 0 : estimateAnswerIntervalDays(card, ease, card.deck_config);
        const staysTodayInSteps = !isLapse && intervalDays <= 0;

        const optimisticCard = applyLocalSrsTransition(card, ease, card.deck_config);
        setAgendaCards((prev) =>
          prev.map((c, idx) => {
            const sameId = Boolean(card.card_id && c.card_id === card.card_id);
            const sameIdx = !card.card_id && idx === origIdx;
            return sameId || sameIdx ? optimisticCard : c;
          })
        );

        if (isLapse) {
          // Errei: move para Reaprendizagem/Erros (vermelho) sem encerrar o card hoje e sem consumir cota
          const nextLapsed = addSessionLapsedKey(activeDayKey, reviewKey);
          setLapsedState(nextLapsed);
          setSkippedKeys((prev) => [...prev.filter((k) => k !== reviewKey), reviewKey]);
        } else if (staysTodayInSteps) {
          // Etapas em minutos (6min/10min/15min): mantem o card na fila de hoje sem encerrar nem agendar futuro
          setSkippedKeys((prev) => [...prev.filter((k) => k !== reviewKey), reviewKey]);
        } else {
          // Graduou (>= 1 dia): conclui o card na agenda do dia, atualiza agendamento futuro e limpa erros
          const wasCarryoverOrLearning =
            isLearningCard(card) || lapsedState.carryoverKeys.includes(reviewKey);
          const updatedProgress = recordTodayAnswer(activeDayKey, deck, reviewKey, undefined, {
            asLearning: wasCarryoverOrLearning,
          });
          setTodayProgress({ ...updatedProgress });
          const nextLapsed = removeLapsedKey(activeDayKey, reviewKey);
          setLapsedState(nextLapsed);
          const nextFuture = recordFutureScheduled(activeDayKey, reviewKey, deck, intervalDays, card.card_id);
          setFutureScheduled(nextFuture);
          setSkippedKeys((prev) => prev.filter((k) => k !== reviewKey));
        }

        setPinnedUndoKey(null);
        setRevealed(false);
        setRevOptInstr("");
        setRevOptDraft(null);
        setRevPerguntas([]);
        setRevSnippet("");
        setRevSnippetMode(false);
        setRevDraftRefineInstr("");
        setRevDraftSnippet("");
        setRevDraftSnippetMode(false);

        let enqueuedOnServer = false;
        let outboxId: string | undefined;

        if (card.card_id) {
          const payload = {
            card_id: card.card_id,
            ease,
            deck: deck || "",
            frente: stripCardHtml(card.frente).slice(0, 120),
          };
          try {
            const answerRes = await api.enqueueAnswer(payload);
            if (answerRes?.srs) {
              const s = answerRes.srs;
              setAgendaCards((prev) =>
                prev.map((c, idx) => {
                  const sameId = Boolean(card.card_id && c.card_id === card.card_id);
                  const sameIdx = !card.card_id && idx === origIdx;
                  if (!sameId && !sameIdx) return c;
                  const merged: AgendaCard = {
                    ...c,
                    ivl: s.ivl ?? c.ivl,
                    interval: s.ivl ?? c.interval,
                    factor: s.factor ?? c.factor,
                    ease: s.factor ?? c.ease,
                    reps: s.reps ?? c.reps,
                    lapses: s.lapses ?? c.lapses,
                    queue: s.queue ?? c.queue,
                    type: s.type ?? c.type,
                    step: s.step ?? c.step,
                    due_date: s.due_date ?? c.due_date,
                    next_reviews:
                      Array.isArray(s.next_reviews) && s.next_reviews.length === 4
                        ? s.next_reviews
                        : undefined,
                  };
                  return {
                    ...merged,
                    next_reviews:
                      merged.next_reviews || computeAnkiIntervals(merged, merged.deck_config),
                  };
                })
              );
            }
            enqueuedOnServer = true;
            onQueueChange();
            if (loadOfflineOutbox().length > 0 || loadOfflineCardSaves().length > 0) {
              flushOfflineOutbox();
            }
          } catch (e) {
            if (isTransientNetworkError(e)) {
              const nextOutbox = enqueueOfflineAnswer(payload);
              setOfflineOutbox(nextOutbox);
              outboxId = nextOutbox[nextOutbox.length - 1]?.id;
              setAgendaOffline(true);
            } else {
              // Mesmo em erro de autenticação/4xx, guarda na outbox para não perder a resposta
              const nextOutbox = enqueueOfflineAnswer(payload);
              setOfflineOutbox(nextOutbox);
              outboxId = nextOutbox[nextOutbox.length - 1]?.id;
              setError(`Resposta salva localmente: ${(e as Error).message}`);
            }
          }
        }

        setUndoStack((prev) => [
          ...prev,
          {
            card,
            origIdx,
            deck,
            reviewKey,
            ease,
            isNew: isNewCard(card),
            wasLapse: isLapse,
            prevLapsedKeys: prevLapsedState.sessionKeys,
            prevLapsedState,
            prevFutureEntry,
            prevStreak,
            enqueuedOnServer,
            outboxId,
            answeredAt: activeDayKey,
          },
        ]);
      } finally {
        answerLockRef.current = false;
        setBusy(false);
      }
    },
    [curEntry, flushOfflineOutbox, futureScheduled, lapsedState, onQueueChange, streak]
  );

  const undoLastAnswer = useCallback(async () => {
    if (undoStack.length === 0 || undoLockRef.current || answerLockRef.current || actionLockRef.current) return;
    undoLockRef.current = true;
    setBusy(true);
    try {
      clearFeedback();
      const last = undoStack[undoStack.length - 1];
      setUndoStack((prev) => prev.slice(0, -1));

      if (!last.wasLapse) {
        const updated = removeTodayAnswer(last.answeredAt, last.deck, last.reviewKey);
        setTodayProgress({ ...updated });
        if (last.prevFutureEntry) {
          setFutureScheduled(restoreFutureScheduledEntry(last.prevFutureEntry, studyDayKeyRef.current));
        } else {
          setFutureScheduled(removeFutureScheduled(last.reviewKey, studyDayKeyRef.current));
        }
      }
      if (last.prevLapsedState) {
        setLapsedState(saveLapsedCardsState(last.prevLapsedState));
      }
      setStreak(last.prevStreak);
      setSkippedKeys((prev) => prev.filter((k) => k !== last.reviewKey));
      setAgendaCards((prev) =>
        prev.map((c, idx) => {
          const sameId = Boolean(last.card.card_id && c.card_id === last.card.card_id);
          const sameIdx = !last.card.card_id && idx === last.origIdx;
          return sameId || sameIdx ? last.card : c;
        })
      );
      setPinnedUndoKey(last.reviewKey);
      setRevealed(false);
      setRevOptInstr("");
      setRevOptDraft(null);
      setRevPerguntas([]);
      setRevSnippet("");
      setRevSnippetMode(false);
      setRevDraftRefineInstr("");
      setRevDraftSnippet("");
      setRevDraftSnippetMode(false);
      setFeedbackFlash(null);

      // Reverte na outbox offline ou no backend
      if (last.card.card_id) {
        const outboxRemoval = removeOfflineAnswerByCardId(last.card.card_id);
        if (outboxRemoval.removed) {
          setOfflineOutbox(outboxRemoval.remaining);
        } else if (last.enqueuedOnServer) {
          try {
            await api.undoAnswer({
              card_id: last.card.card_id,
              ease: last.ease,
            });
            onQueueChange();
          } catch (e) {
            setError(`Não foi possível desfazer na nuvem: ${(e as Error).message}`);
          }
        }
      }

      showUndoToastMessage("Resposta desfeita");
    } finally {
      undoLockRef.current = false;
      setBusy(false);
    }
  }, [undoStack, onQueueChange, showUndoToastMessage]);

  const skipCurrentCard = useCallback(() => {
    if (!curEntry || busy) return;
    const rk = curEntry.reviewKey;
    setPinnedUndoKey(null);
    setSkippedKeys((prev) => [...prev.filter((k) => k !== rk), rk]);
    setRevealed(false);
    setRevOptInstr("");
    setRevOptDraft(null);
    setRevPerguntas([]);
    setRevSnippet("");
    setRevSnippetMode(false);
    setRevDraftRefineInstr("");
    setRevDraftSnippet("");
    setRevDraftSnippetMode(false);
  }, [curEntry, busy]);

  // Atalhos de teclado seguros durante a sessão de revisão (inclui Ctrl+Z / Cmd+Z)
  useEffect(() => {
    if (sub !== "revisar" || reviewView !== "session" || limitsModalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable)) {
        return;
      }

      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "z") {
        if (undoStack.length > 0) {
          e.preventDefault();
          undoLastAnswer();
        }
        return;
      }

      if (!curEntry) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (!revealed && (e.code === "Space" || e.key === "Enter")) {
        e.preventDefault();
        setRevealed(true);
        return;
      }
      if (revealed) {
        if (e.key === "1") {
          e.preventDefault();
          answerCurrent(1);
        } else if (e.key === "2") {
          e.preventDefault();
          answerCurrent(2);
        } else if (e.key === "3" || e.code === "Space") {
          e.preventDefault();
          answerCurrent(3);
        } else if (e.key === "4") {
          e.preventDefault();
          answerCurrent(4);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [sub, reviewView, limitsModalOpen, curEntry, revealed, answerCurrent, undoLastAnswer, undoStack.length]);

  const [medImgOpen, setMedImgOpen] = useState(false);
  const [mediaFile, setMediaFile] = useState<File | null>(null);
  const [mediaPreview, setMediaPreview] = useState<RestoreApkgMediaResult | null>(null);
  const [mediaBusy, setMediaBusy] = useState(false);
  const [mediaProgress, setMediaProgress] = useState("");

  async function runRevOptimize(respostas?: Record<string, string>, forcar = false) {
    if (!curEntry) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.optimizeCard({
          card: { ...curEntry.card, tags: curEntry.card.tags || [] },
          frente: curEntry.card.frente,
          verso: curEntry.card.verso,
          objetivo: "equilibrar",
          trecho_selecionado: revSnippet.trim(),
          instrucao_extra: revOptInstr,
          study_mode: studyMode,
          respostas_usuario: respostas,
          forcar_continuar: forcar,
        }, aiOpts());
        setRevPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setRevOptDraft(env.dados.card);
        if (env.dados.nota_ia?.trim()) {
          setRevAiNote(env.dados.nota_ia.trim());
          setRevAiNoteSeq((s) => s + 1);
        }
        setRevDraftSnippet("");
        setRevDraftSnippetMode(false);
        const lbl = aiLabel(env);
        if (env.dados.card) setOkMsg(`Card melhorado${lbl}`);
      } catch (e) {
        setError(aiErrMsg(e));
      }
    });
  }

  async function handleContextualizeCurrentCard() {
    if (!curEntry) return;
    const targetEntry = curEntry;
    setContextualizing(true);
    try {
      await runGuarded(async () => {
        clearFeedback();
        try {
          const env = await api.optimizeCard(
            {
              card: { ...targetEntry.card, tags: targetEntry.card.tags || [] },
              frente: targetEntry.card.frente,
              verso: targetEntry.card.verso,
              objetivo: "equilibrar",
              instrucao_extra: CONTEXTUALIZAR_INSTRUCTION,
              forcar_continuar: true,
              study_mode: "estrategica",
            },
            aiOpts()
          );
          const updatedV4 = env.dados?.card;
          if (!updatedV4) {
            setError(env.avisos?.[0] || "Não foi possível contextualizar este card.");
            return;
          }
          const mergedCard: V4Card = {
            ...updatedV4,
            card_id: targetEntry.card.card_id,
            note_id: targetEntry.card.note_id,
            deck: targetEntry.card.deck,
            tags: updatedV4.tags?.length ? updatedV4.tags : targetEntry.card.tags || [],
          };

          let savedCard: V4Card | AgendaCard = mergedCard;
          let savedOffline = false;
          let enqueuedEdit = false;
          try {
            const res = await api.saveAgendaCard({
              index: targetEntry.origIdx,
              card_id: targetEntry.card.card_id,
              note_id: targetEntry.card.note_id,
              card: mergedCard,
              enqueue_edit: true,
            });
            savedCard = res.card || mergedCard;
            enqueuedEdit = Boolean(res.enqueued_edit);
          } catch (saveErr) {
            if (isTransientNetworkError(saveErr)) {
              enqueueOfflineCardSave({
                index: targetEntry.origIdx,
                card_id: targetEntry.card.card_id,
                note_id: targetEntry.card.note_id,
                card: mergedCard,
                enqueue_edit: true,
              });
              savedOffline = true;
              setAgendaOffline(true);
            } else {
              setError((saveErr as Error).message);
              return;
            }
          }

          setAgendaCards((prev) => {
            const next = applyCardOptimizationToAgenda(prev, targetEntry.origIdx, savedCard);
            saveCachedAgenda({ agenda_data: agendaData, agenda_idx: 0, cards: next });
            return next;
          });
          setUndoStack((prev) =>
            prev.map((u) =>
              u.origIdx === targetEntry.origIdx ||
              (targetEntry.card.card_id && u.card.card_id === targetEntry.card.card_id)
                ? {
                    ...u,
                    card: {
                      ...u.card,
                      frente: savedCard.frente,
                      verso: savedCard.verso,
                      spec: savedCard.spec,
                      rodape: savedCard.rodape,
                      origem: savedCard.origem,
                    },
                  }
                : u
            )
          );
          if (enqueuedEdit) onQueueChange();
          setRevOptDraft(null);
          setRevPerguntas([]);
          const lbl = aiLabel(env);
          setOkMsg(
            savedOffline
              ? `Card contextualizado no cache local${lbl}`
              : `Card contextualizado no padrão V4${lbl}`
          );
        } catch (e) {
          setError(aiErrMsg(e));
        }
      });
    } finally {
      setContextualizing(false);
    }
  }

  async function runRevDraftRefine() {
    if (!revOptDraft) return;
    const instr = revDraftRefineInstr.trim();
    const snippet = revDraftSnippet.trim();
    if (!instr && !snippet) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.editCardSpec({
          card: revOptDraft,
          frente: revOptDraft.frente,
          verso: revOptDraft.verso,
          trecho_selecionado: snippet,
          instruction: instr || "Aprimorar cirurgicamente este trecho",
          study_mode: studyMode,
        }, aiOpts());
        const updatedCard = env.dados.card;
        if (!updatedCard) {
          throw new Error("O servidor não retornou o card atualizado.");
        }
        setRevOptDraft(updatedCard);
        setRevDraftRefineInstr("");
        setRevDraftSnippet("");
        setRevDraftSnippetMode(false);
        setOkMsg(`Trecho ajustado${aiLabel(env)}`);
      } catch (e) {
        setError(aiErrMsg(e));
      }
    });
  }

  const handleCollectionCardsUpdated = useCallback(
    (updatedCards: AgendaCard[]) => {
      if (!updatedCards.length) return;
      setAgendaCards((prev) => {
        const next = applyCollectionUpdatesToAgenda(prev, updatedCards);
        saveCachedAgenda({ agenda_data: agendaData, agenda_idx: 0, cards: next });
        return next;
      });
      setUndoStack((prev) =>
        prev.map((u) => {
          const match = updatedCards.find(
            (uc) =>
              (uc.card_id && u.card.card_id === uc.card_id) ||
              (uc.note_id && u.card.note_id === uc.note_id)
          );
          if (!match) return u;
          return {
            ...u,
            deck: match.deck || u.deck,
            card: {
              ...u.card,
              ...match,
            },
          };
        })
      );
    },
    [agendaData]
  );

  function openRevCardEditor() {
    if (!curEntry) return;
    setRevEditDeck(curEntry.card.deck || "");
    setRevEditTags((curEntry.card.tags || []).join(", "));
    setRevEditFront(curEntry.card.frente || "");
    setRevEditBack(curEntry.card.verso || "");
    setRevEditError("");
    setRevEditOpen(true);
  }

  async function saveRevCardEditor() {
    if (!curEntry || revEditSaving) return;
    const normDeck = normalizeDeckPath(revEditDeck);
    if (!normDeck) {
      setRevEditError("Baralho não pode ficar vazio.");
      return;
    }
    if (!stripCardHtml(revEditFront) && !/<img\b/i.test(revEditFront)) {
      setRevEditError("Frente do card não pode ficar vazia.");
      return;
    }
    const cleanTags = normalizeTagList(
      revEditTags
        .split(/[,;\n]+/)
        .map((t) => t.trim())
        .filter(Boolean)
    );
    setRevEditSaving(true);
    setRevEditError("");
    clearFeedback();
    try {
      const res = await api.updateCollectionCard({
        card_id: curEntry.card.card_id,
        note_id: curEntry.card.note_id,
        index: curEntry.origIdx,
        frente: revEditFront,
        verso: revEditBack,
        deck: normDeck,
        tags: cleanTags,
        enqueue_edit: true,
      });
      if (!res.ok || !res.card) {
        throw new Error("Servidor não confirmou a edição do card.");
      }
      handleCollectionCardsUpdated([res.card]);
      onQueueChange();
      setRevEditOpen(false);
      if (selectedArea !== "ALL" && normDeck !== selectedArea) {
        setRevealed(false);
      }
      setOkMsg(`Card atualizado (${normDeck}) e enfileirado para o Anki Desktop.`);
    } catch (e) {
      setRevEditError((e as Error).message);
    } finally {
      setRevEditSaving(false);
    }
  }

  async function suspendCurrentReviewCard() {
    if (!curEntry) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const res = await api.updateCollectionCard({
          card_id: curEntry.card.card_id,
          note_id: curEntry.card.note_id,
          index: curEntry.origIdx,
          suspended: true,
          enqueue_edit: true,
        });
        if (!res.ok || !res.card) {
          throw new Error("Servidor não confirmou a suspensão do card.");
        }
        handleCollectionCardsUpdated([res.card]);
        onQueueChange();
        setRevealed(false);
        setRevOptDraft(null);
        setOkMsg("Card suspenso e removido imediatamente da fila de revisão.");
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function approveRevOptimize() {
    if (!curEntry || !revOptDraft) return;
    await runGuarded(async () => {
      clearFeedback();
      const prevAgenda = agendaCards;
      const mergedCard: V4Card = {
        ...revOptDraft,
        card_id: curEntry.card.card_id,
        note_id: curEntry.card.note_id,
        deck: curEntry.card.deck,
        tags: revOptDraft.tags?.length ? revOptDraft.tags : curEntry.card.tags || [],
      };

      try {
        const res = await api.saveAgendaCard({
          index: curEntry.origIdx,
          card_id: curEntry.card.card_id,
          note_id: curEntry.card.note_id,
          card: mergedCard,
          enqueue_edit: true,
        });
        const confirmedCard = res.card || mergedCard;
        const next = applyCardOptimizationToAgenda(prevAgenda, curEntry.origIdx, confirmedCard);
        setAgendaCards(next);
        setUndoStack((prev) =>
          prev.map((u) =>
            u.origIdx === curEntry.origIdx ||
            (curEntry.card.card_id && u.card.card_id === curEntry.card.card_id)
              ? {
                  ...u,
                  card: {
                    ...u.card,
                    frente: confirmedCard.frente,
                    verso: confirmedCard.verso,
                    spec: confirmedCard.spec,
                    rodape: confirmedCard.rodape,
                    origem: confirmedCard.origem,
                  },
                }
              : u
          )
        );
        saveCachedAgenda({ agenda_data: agendaData, agenda_idx: 0, cards: next });
        if (res.enqueued_edit) onQueueChange();
        setOkMsg(
          res.enqueued_edit
            ? "Card salvo na nuvem · Edição na fila do AnkiDroid."
            : "Card salvo na nuvem."
        );
      } catch (e) {
        if (isTransientNetworkError(e)) {
          const next = applyCardOptimizationToAgenda(prevAgenda, curEntry.origIdx, mergedCard);
          setAgendaCards(next);
          saveCachedAgenda({ agenda_data: agendaData, agenda_idx: 0, cards: next });
          enqueueOfflineCardSave({
            index: curEntry.origIdx,
            card_id: curEntry.card.card_id,
            note_id: curEntry.card.note_id,
            card: mergedCard,
            enqueue_edit: true,
          });
          setAgendaOffline(true);
          setOkMsg("Card salvo no cache local (será enviado à nuvem assim que voltar a conexão).");
        } else {
          setError((e as Error).message);
          return;
        }
      }

      setRevOptDraft(null);
      setRevOptInstr("");
      setRevSnippet("");
      setRevSnippetMode(false);
      setRevDraftRefineInstr("");
      setRevDraftSnippet("");
      setRevDraftSnippetMode(false);
    });
  }

  async function runQuestionImage(respostas?: Record<string, string>, forcar = false) {
    if (!qFile) return;
    await runGuarded(async () => {
      clearFeedback();
      setExportText("");
      setExportNote("");
      try {
        const fd = new FormData();
        fd.append("image", qFile);
        fd.append("gabarito_informado", qGab);
        fd.append("foco_usuario", qFoco);
        fd.append("qtd", String(qtd));
        fd.append("default_tag", tagPadrao);
        fd.append("study_mode", studyMode);
        fd.append("respostas_json", JSON.stringify(respostas || {}));
        fd.append("forcar_continuar", String(forcar));
        const env = await api.generateQuestion(fd);
        setQPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setQInfo({ gab: env.dados.gabarito_identificado, raciocinio: env.dados.raciocinio_curto });
        setGenCards(env.dados.cards || []);
        if (env.telemetria.model) setOkMsg(`${env.dados.cards.length} card(s) gerados${aiLabel(env)}`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function runTextGenerate(content: string) {
    if (!content.trim()) return;
    await runGuarded(async () => {
      clearFeedback();
      setExportText("");
      setExportNote("");
      try {
        const env = await api.generateCards({
          source_text: content,
          qtd,
          foco_usuario: focoText,
          default_tag: tagPadrao,
          study_mode: studyMode,
        }, aiOpts());
        setQPerguntas([]);
        setQInfo(null);
        setGenCards(env.dados.cards || []);
        setOkMsg(`${env.dados.cards.length} card(s) gerados${aiLabel(env)}`);
      } catch (e) {
        setError(aiErrMsg(e));
      }
    });
  }

  async function handleEditGenerated(idx: number) {
    const instr = (editInputs[idx] || "").trim();
    if (!instr || !genCards[idx]) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.editCardSpec({ card: genCards[idx], instruction: instr, study_mode: studyMode }, aiOpts());
        setGenCards((prev) => prev.map((c, i) => (i === idx ? env.dados.card : c)));
        setEditInputs((prev) => ({ ...prev, [idx]: "" }));
        setOkMsg(`Card ${idx + 1} atualizado${aiLabel(env)}`);
      } catch (e) {
        setError(aiErrMsg(e));
      }
    });
  }

  async function handleExportStrict(download: boolean) {
    await runGuarded(async () => {
      clearFeedback();
      try {
        const res = await api.exportStrict(genCards, false);
        setExportText(res.text);
        setExportNote(res.avisos.join(" "));
        if (res.exported === 0) {
          setError("Nenhum card válido para exportar.");
          return;
        }
        if (download) {
          const blob = new Blob([res.text], { type: "text/plain;charset=utf-8" });
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = `flashcards_v4_${getAnkiStudyDayKey()}.txt`;
          a.click();
        }
        setOkMsg(`${res.exported} card(s) pronto(s) para o AnkiDroid.`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function handleSendDirect() {
    const valid = genCards.filter((c) => !(c.violations && c.violations.length));
    if (!valid.length) {
      setError("Nenhum card válido para enviar ao Anki.");
      return;
    }
    await runGuarded(async () => {
      clearFeedback();
      try {
        const r = await sendCardsToAnki(ankiUrl, valid, deckDest);
        setOkMsg(`Enviado: ${r.added} adicionado(s), ${r.skipped} duplicado(s) ignorado(s)${r.synced ? " · AnkiWeb sincronizado." : "."}`);
      } catch (e) {
        setError(formatAnkiConnectError(e, "Anki offline ou erro"));
      }
    });
  }

  async function loadAcervo(q = recQuery, f = recFiltro, refresh = false) {
    await runGuarded(async () => {
      clearFeedback();
      try {
        if (refresh || !acervoSummary) {
          const sum = await api.acervoSummary(refresh);
          setAcervoSummary({ total: sum.stats.total, issue_counts: sum.issue_counts });
        }
        const res = await api.acervoSearch(q, f, 50);
        const cachedEdits = loadCachedAcervoEdits();
        const mergedItems = res.items.map((it) => {
          const key = it.card.note_id ? `nid:${it.card.note_id}` : `idx:${it.index}`;
          const cachedCard = cachedEdits[key];
          if (cachedCard && cachedCard.frente && it.card.frente === cachedCard.frente && it.card.verso === cachedCard.verso) {
            return { ...it, card: { ...it.card, ...cachedCard } };
          }
          return it;
        });
        setRecItems(mergedItems);
        setRecSelIdx(mergedItems.length ? mergedItems[0].index : null);
        setRecCand(null);
        setRecPerguntas([]);
        setRecSnippet("");
        setRecSnippetMode(false);
        setRecDraftSnippet("");
        setRecDraftSnippetMode(false);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  const selectedRec = recItems.find((it) => it.index === recSelIdx) || null;

  async function runRecOptimize(respostas?: Record<string, string>, forcar = false) {
    if (!selectedRec) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.optimizeCard({
          card: selectedRec.card,
          frente: selectedRec.card.frente,
          verso: selectedRec.card.verso,
          objetivo: "equilibrar",
          trecho_selecionado: recSnippet.trim(),
          instrucao_extra: recInstr,
          study_mode: studyMode,
          respostas_usuario: respostas,
          forcar_continuar: forcar,
        }, aiOpts());
        setRecPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setRecCand(env.dados.card);
        if (env.dados.nota_ia?.trim()) {
          setRecAiNote(env.dados.nota_ia.trim());
          setRecAiNoteSeq((s) => s + 1);
        }
        setRecDraftSnippet("");
        setRecDraftSnippetMode(false);
        if (env.dados.card) setOkMsg(`Card melhorado${aiLabel(env)}`);
      } catch (e) {
        setError(aiErrMsg(e));
      }
    });
  }

  async function approveRec() {
    if (!selectedRec || !recCand) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const updatedRecCard: V4Card = {
          ...selectedRec.card,
          ...recCand,
          note_id: recCand.note_id ?? selectedRec.card.note_id,
          tags: recCand.tags?.length ? recCand.tags : selectedRec.card.tags || [],
        };
        setRecItems((prev) => prev.map((it) => (it.index === selectedRec.index ? { ...it, card: updatedRecCard } : it)));
        saveCachedAcervoEdit(selectedRec.index, updatedRecCard);
        if (updatedRecCard.note_id) {
          const updatedAgenda = applyCardOptimizationToAgenda(agendaCards, -1, updatedRecCard);
          setAgendaCards(updatedAgenda);
          saveCachedAgenda({ agenda_data: agendaData, agenda_idx: 0, cards: updatedAgenda });
        }

        const r = await api.acervoReplace(selectedRec.index, updatedRecCard, true);
        setRecCand(null);
        setRecInstr("");
        setRecSnippet("");
        setRecSnippetMode(false);
        setRecDraftSnippet("");
        setRecDraftSnippetMode(false);
        if (r.enqueued_edit) onQueueChange();
        setOkMsg(
          r.enqueued_edit
            ? `Card salvo na nuvem (#${selectedRec.index}) · Edição na fila do AnkiDroid.`
            : `Card salvo na nuvem (#${selectedRec.index}).`
        );
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  function formatAnkiConnectError(err: unknown, prefix: string): string {
    const msg = (err as Error)?.message || String(err || "");
    if (
      (err instanceof DOMException && err.name === "AbortError") ||
      /failed to fetch|networkerror|load failed|fetch|econnrefused|err_connection_refused|aborted/i.test(msg)
    ) {
      return "AnkiConnect não encontrado neste dispositivo. Esta sincronização deve ser feita pelo PC com o Anki Desktop aberto.";
    }
    return `${prefix}: ${msg}`;
  }

  async function handleOneClickSync() {
    if (!queue) return;
    await runGuarded(async () => {
      clearFeedback();
      setSyncReport(null);
      setSyncLogs(["Iniciando sincronização com AnkiConnect local..."]);
      try {
        if (loadOfflineOutbox().length > 0 || loadOfflineCardSaves().length > 0) {
          await flushOfflineOutbox();
        }
        const freshQueue = await api.getQueue(true);
        const res = await syncQueueWithAnki(ankiUrl, freshQueue, syncDeck, { conflictStrategy });
        const nextLogs = [...res.logs];
        const { applied_answers, applied_note_ids, applied_edit_card_ids, applied_new_fingerprints } = res.ackPayload;
        if (
          applied_answers.length ||
          applied_note_ids.length ||
          applied_edit_card_ids.length ||
          applied_new_fingerprints.length
        ) {
          const ack = await api.ackQueue(res.ackPayload);
          setQueue(ack.queue);
          onQueueChange();
          nextLogs.push(
            `Fila confirmada no servidor: removidos ${ack.removed.respostas} resp., ${ack.removed.edicoes} ed., ${ack.removed.novos} novos.`
          );
        }
        setSyncReport({
          summaryLine: res.summaryLine,
          confirmedCount: res.confirmedCount,
          failedCount: res.failedCount,
          failures: res.failures,
        });
        if (res.errors > 0) {
          nextLogs.push(`ATENÇÃO: ${res.errors} item(ns) não confirmados permaneceram na fila.`);
          setError(`${res.summaryLine} — Verifique os motivos abaixo.`);
        } else {
          setOkMsg(`Sincronização concluída: ${res.summaryLine}`);
        }
        setSyncLogs(nextLogs);
      } catch (e) {
        setError(formatAnkiConnectError(e, "Falha ao sincronizar"));
      }
    });
  }

  async function handleOneClickPullAgenda() {
    await runGuarded(async () => {
      clearFeedback();
      try {
        const ag = await pullDueTodayFromAnki(ankiUrl, pullDeck, 1500);
        const saved = await api.saveAgenda(ag);
        setAgendaCards(ag.cards);
        setAgendaData(saved.agenda_data);
        setAgendaLoaded(true);
        setAgendaOffline(false);
        saveCachedAgenda({ agenda_data: saved.agenda_data, agenda_idx: 0, cards: ag.cards });
        setSkippedKeys([]);
        setLapsedState(clearSessionLapsedKeys(studyDayKeyRef.current));
        setRevealed(false);
        setOkMsg(`Agenda enviada para a nuvem: ${saved.count} card(s) devido(s).`);
      } catch (e) {
        setError(formatAnkiConnectError(e, "Erro ao puxar agenda"));
      }
    });
  }

  async function handleFullOneClickSync() {
    await runGuarded(async () => {
      clearFeedback();
      setSyncReport(null);
      const nextLogs: string[] = ["1/3 · Iniciando sincronização completa (Fila + Agenda + Acervo)..."];
      setSyncLogs([...nextLogs]);
      try {
        if (loadOfflineOutbox().length > 0 || loadOfflineCardSaves().length > 0) {
          await flushOfflineOutbox();
        }
        const freshQueue = await api.getQueue(true);
        const hasPending =
          (freshQueue.respostas_pendentes?.length || 0) +
            (freshQueue.edicoes_pendentes?.length || 0) +
            (freshQueue.novos_pendentes?.length || 0) >
          0;
        let syncErrors = 0;
        if (hasPending) {
          const res = await syncQueueWithAnki(ankiUrl, freshQueue, syncDeck, { conflictStrategy });
          nextLogs.push(...res.logs);
          syncErrors = res.errors;
          const { applied_answers, applied_note_ids, applied_edit_card_ids, applied_new_fingerprints } = res.ackPayload;
          if (
            applied_answers.length ||
            applied_note_ids.length ||
            applied_edit_card_ids.length ||
            applied_new_fingerprints.length
          ) {
            const ack = await api.ackQueue(res.ackPayload);
            setQueue(ack.queue);
            onQueueChange();
            nextLogs.push(
              `Fila confirmada: removidos ${ack.removed.respostas} resp., ${ack.removed.edicoes} ed., ${ack.removed.novos} novos.`
            );
          }
          setSyncReport({
            summaryLine: res.summaryLine,
            confirmedCount: res.confirmedCount,
            failedCount: res.failedCount,
            failures: res.failures,
          });
        } else {
          nextLogs.push("Fila pendente vazia — pulando envio de fila.");
        }

        nextLogs.push("2/3 · Puxando agenda atualizada + configurações dos baralhos do Anki Desktop...");
        setSyncLogs([...nextLogs]);
        const ag = await pullDueTodayFromAnki(ankiUrl, pullDeck, 1500);
        const saved = await api.saveAgenda(ag);
        setAgendaCards(ag.cards);
        setAgendaData(saved.agenda_data);
        setAgendaLoaded(true);
        setAgendaOffline(false);
        saveCachedAgenda({ agenda_data: saved.agenda_data, agenda_idx: 0, cards: ag.cards });
        setSkippedKeys([]);
        setLapsedState(clearSessionLapsedKeys(studyDayKeyRef.current));
        setRevealed(false);
        nextLogs.push(`Agenda atualizada: ${saved.count} card(s) (${saved.agenda_data}).`);

        nextLogs.push("3/3 · Atualizando coleção completa na nuvem (para virada automática de dias)...");
        setSyncLogs([...nextLogs]);
        const allCards = await pullCollectionFromAnki(ankiUrl, 50000);
        if (allCards.length > 0) {
          const colRes = await sendCollectionInChunks(allCards, (chunk) => api.syncCollectionSnapshot(chunk), {
            onProgress: ({ label }) => {
              setSyncLogs([...nextLogs, label]);
            },
          });
          setAcervoSummary(null);
          nextLogs.push(`Coleção completa sincronizada: ${colRes.count} cards (${colRes.totalChunks} lote(s)).`);
        } else {
          nextLogs.push("Aviso: nenhum card retornado pelo Anki Desktop na leitura da coleção.");
        }

        setSyncLogs([...nextLogs]);
        if (syncErrors > 0) {
          setError(`Sincronização concluída com ${syncErrors} pendência(s) mantida(s) na fila — veja detalhes abaixo.`);
        } else {
          setOkMsg(
            `Sincronização completa concluída! Agenda (${saved.count} cards) e coleção (${allCards.length} cards) prontas para estudo autônomo.`
          );
        }
      } catch (e) {
        setSyncLogs([...nextLogs, `Erro: ${(e as Error).message}`]);
        setError(formatAnkiConnectError(e, "Falha na sincronização completa"));
      }
    });
  }

  const cardSurface =
    "border-slate-200 bg-white text-slate-900 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]";
  const inputSurface =
    "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";
  const subtleBtn =
    "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700";

  const inActiveReviewSession = sub === "revisar" && reviewView === "session";

  const modalAreaNames = useMemo(() => {
    const set = new Set<string>();
    areaSummaries.forEach((s) => set.add(s.deck));
    Object.keys(draftRoutine.by_deck).forEach((k) => set.add(k));
    return Array.from(set);
  }, [areaSummaries, draftRoutine.by_deck]);

  return (
    <div className="flex min-h-[calc(100dvh-4.5rem)] flex-col">
      {/* Navegação superior — ocultada durante a sessão ativa para tela de revisão ultrafina */}
      {!inActiveReviewSession && (
        <div className="mb-4 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1 rounded-xl border border-slate-200 bg-white p-1 shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
            <button
              type="button"
              onClick={() => {
                setSub("revisar");
                setReviewView("decks");
              }}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                sub === "revisar"
                  ? "bg-slate-900 text-white dark:bg-sky-600 dark:text-white"
                  : "text-slate-600 hover:bg-slate-100 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Revisar
            </button>
            <button
              type="button"
              onClick={() => setSub("criar")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                sub === "criar"
                  ? "bg-slate-900 text-white dark:bg-sky-600 dark:text-white"
                  : "text-slate-600 hover:bg-slate-100 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Criar V4
            </button>
            <button
              type="button"
              onClick={() => setSub("colecao")}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                sub === "colecao"
                  ? "bg-slate-900 text-white dark:bg-sky-600 dark:text-white"
                  : "text-slate-600 hover:bg-slate-100 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Coleção
            </button>

            <div className="relative" ref={moreMenuRef}>
              <button
                type="button"
                onClick={() => setMoreOpen((v) => !v)}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                  sub === "reciclar" || sub === "sync"
                    ? "bg-slate-900 text-white dark:bg-sky-600 dark:text-white"
                    : "text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                }`}
                title="Mais ferramentas"
              >
                <MoreHorizontal className="h-3.5 w-3.5" />
                {sub === "reciclar" ? <span>Reciclar</span> : sub === "sync" ? <span>Sincronizar</span> : null}
              </button>

              {moreOpen && (
                <div className="absolute left-0 z-30 mt-1.5 w-44 rounded-xl border border-slate-200 bg-white p-1.5 text-slate-800 shadow-xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]">
                  <button
                    type="button"
                    onClick={() => {
                      setSub("reciclar");
                      setMoreOpen(false);
                    }}
                    className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-xs font-medium ${
                      sub === "reciclar"
                        ? "bg-sky-50 text-sky-800 dark:bg-[#1F2630] dark:text-sky-400"
                        : "hover:bg-slate-50 dark:hover:bg-[#1F2630]"
                    }`}
                  >
                    <span>Reciclar acervo</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSub("sync");
                      setMoreOpen(false);
                    }}
                    className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-xs font-medium ${
                      sub === "sync"
                        ? "bg-sky-50 text-sky-800 dark:bg-[#1F2630] dark:text-sky-400"
                        : "hover:bg-slate-50 dark:hover:bg-[#1F2630]"
                    }`}
                  >
                    <span>Sincronizar Anki</span>
                  </button>
                </div>
              )}
            </div>
          </div>

          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-600 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#9BA3B0]">
            <input type="checkbox" checked={cardDark} onChange={(e) => setCardDark(e.target.checked)} />
            <span className="hidden sm:inline">Card escuro</span>
            <span className="sm:hidden">Escuro</span>
          </label>
        </div>
      )}

      {offlineOutbox.length > 0 && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/45 dark:text-amber-200">
          <span className="inline-flex items-center gap-1.5 font-medium tabular-nums">
            <CloudOff className="h-3.5 w-3.5 shrink-0" />
            {offlineOutbox.length} resposta(s) salva(s) offline aguardando envio
          </span>
          <button
            type="button"
            disabled={flushingOutbox}
            onClick={() => flushOfflineOutbox()}
            className="rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
          >
            {flushingOutbox ? "Enviando..." : "Reenviar agora"}
          </button>
        </div>
      )}

      {error && (
        <div className="mb-3 flex items-center justify-between gap-2 rounded-2xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200">
          <span>{error}</span>
          <button type="button" onClick={() => setError("")} className="shrink-0 opacity-70 hover:opacity-100">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {okMsg && (
        <div className="mb-3 flex items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-950/45 dark:text-emerald-200">
          <span className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
            <span>{okMsg}</span>
          </span>
          <button type="button" onClick={() => setOkMsg("")} className="shrink-0 opacity-70 hover:opacity-100">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* === ABA REVISAR: TELA INICIAL DE ÁREAS (ESTILO APP NATIVO) === */}
      {sub === "revisar" && reviewView === "decks" && (
        <div className="mx-auto w-full max-w-2xl space-y-4 pb-6">
          {/* Cabeçalho de metas do dia + CTA principal */}
          <div className="rounded-3xl border border-slate-200/90 bg-white p-5 shadow-[0_10px_28px_-14px_rgba(15,23,42,0.12)] transition dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:shadow-[0_14px_34px_-12px_rgba(0,0,0,0.6)]">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-lg font-bold tracking-tight text-slate-950 dark:text-[#F0F6FC]">Flashcards do Dia</h2>
                  {agendaOffline && (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-700 dark:text-amber-300">
                      <CloudOff className="h-3 w-3" />
                      Cache local
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-xs tabular-nums text-slate-500 dark:text-[#9BA3B0]">
                  {agendaCards.length > 0 ? (
                    <>
                      <strong className="text-slate-800 dark:text-[#F0F6FC]">{totalDoneToday}</strong> feitos hoje ·{" "}
                      <strong className="text-sky-600 dark:text-sky-400">{totalPendingInGoals}</strong> na meta ·{" "}
                      {totalPendingAgendaAll} disponíveis · {studyDayKey}
                    </>
                  ) : (
                    "Sincronize seus baralhos do Anki Desktop para estudar no celular"
                  )}
                </p>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={agendaLoading}
                  onClick={() => loadAgendaFromServer(true)}
                  title="Atualizar agenda da nuvem"
                  className={`inline-flex h-9 w-9 items-center justify-center rounded-xl border transition ${subtleBtn}`}
                >
                  <RefreshCw className={`h-4 w-4 ${agendaLoading ? "animate-spin" : ""}`} />
                </button>
                <button
                  type="button"
                  onClick={() => openLimitsModal(null)}
                  className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition active:scale-[0.98] ${subtleBtn}`}
                >
                  <SlidersHorizontal className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
                  <span>Rotina e Limites</span>
                </button>
              </div>
            </div>

            {agendaSlow && (
              <div className="mt-3 rounded-xl bg-slate-100 px-3 py-2 text-xs text-slate-600 dark:bg-[#1F2630] dark:text-[#9BA3B0]">
                Acordando servidor (cold start do Render)... os baralhos já aparecem.
              </div>
            )}

            {agendaCards.length > 0 && (
              <div className="mt-4">
                <button
                  type="button"
                  disabled={totalPendingAgendaAll === 0 && totalPendingInGoals === 0}
                  onClick={() => openAreaReview("ALL")}
                  className="flex min-h-[50px] w-full items-center justify-between rounded-2xl bg-gradient-to-r from-indigo-600 to-sky-600 px-4 py-3 text-sm font-bold text-white shadow-md shadow-indigo-500/20 transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <span className="flex items-center gap-2">
                    <Layers className="h-4 w-4" />
                    <span>Estudar Todas as Áreas</span>
                  </span>
                  <span className="rounded-full bg-white/20 px-2.5 py-0.5 text-xs font-bold tabular-nums">
                    {totalPendingInGoals > 0 ? `${totalPendingInGoals} na meta` : totalPendingAgendaAll > 0 ? "Metas concluídas" : "0 pendentes"}
                  </span>
                </button>
              </div>
            )}
          </div>

          {/* Lista de Áreas / Baralhos */}
          {agendaLoading && agendaCards.length === 0 ? (
            <div className="space-y-3">
              {[1, 2, 3].map((k) => (
                <div
                  key={k}
                  className="h-24 animate-pulse rounded-2xl border border-slate-200 bg-white dark:border-[rgba(240,246,252,0.1)] dark:bg-[#161B22]"
                />
              ))}
            </div>
          ) : agendaCards.length === 0 ? (
            <div className={`rounded-3xl border p-7 text-center ${cardSurface}`}>
              <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-500/15 text-indigo-500">
                <Layers className="h-6 w-6" />
              </div>
              <h3 className="text-base font-bold">Nenhum card na agenda de hoje</h3>
              <p className="mx-auto mt-1.5 max-w-sm text-xs leading-relaxed text-slate-500 dark:text-[#9BA3B0]">
                Abra <strong>••• → Sincronizar Anki</strong> no computador com o Anki Desktop aberto para puxar seus cards devidos em 1 clique.
              </p>
              <div className="mt-4 flex flex-wrap justify-center gap-2">
                <button
                  type="button"
                  onClick={() => setSub("sync")}
                  className="rounded-xl bg-gradient-to-r from-indigo-600 to-sky-600 px-4 py-2 text-xs font-semibold text-white transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700"
                >
                  Ir para Sincronizar
                </button>
                <button
                  type="button"
                  onClick={() => loadAgendaFromServer(true)}
                  className={`rounded-xl border px-4 py-2 text-xs font-medium transition active:scale-[0.98] ${subtleBtn}`}
                >
                  Recarregar agenda
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-2.5">
              {areaSummaries.map((area, areaIdx) => {
                const visual = getAreaVisualMeta(area.deck);
                const hasBreakdown = area.newCount > 0 || area.reviewCount > 0 || area.learningCount > 0;
                const revLimitLabel = area.reviewLimit === null ? "∞" : area.reviewLimit;
                return (
                  <div
                    key={area.deck}
                    role="button"
                    tabIndex={0}
                    onClick={() => openAreaReview(area.deck)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        openAreaReview(area.deck);
                      }
                    }}
                    className="group relative flex cursor-pointer items-stretch overflow-hidden rounded-2xl border border-slate-200/90 bg-white shadow-2xs transition active:scale-[0.99] hover:border-indigo-300 hover:shadow-sm dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:hover:border-indigo-500/50"
                  >
                    <div className={`w-2 shrink-0 ${visual.accentBar}`} />

                    <div className="flex flex-1 flex-col gap-2.5 p-4">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${visual.dotColor}`} />
                            <h3 className="truncate text-sm font-bold tracking-tight text-slate-950 dark:text-[#F0F6FC]">
                              {area.deck}
                            </h3>
                          </div>
                          <p className="mt-0.5 text-[11px] tabular-nums text-slate-500 dark:text-[#9BA3B0]">
                            {hasBreakdown
                              ? `${area.reviewCount} rev${area.learningCount > 0 ? ` · ${area.learningCount} erros` : ""} · ${area.newCount} novos · ${area.totalAgenda} disponíveis`
                              : `${area.totalAgenda} card(s) carregados`}
                          </p>
                        </div>

                        <div className="flex shrink-0 items-center gap-1.5">
                          <div className="flex items-center gap-0.5">
                            <button
                              type="button"
                              disabled={areaIdx === 0}
                              aria-label={`Mover ${area.deck} para cima`}
                              title="Subir baralho"
                              onClick={(e) => {
                                e.stopPropagation();
                                moveDeckOrder(area.deck, -1);
                              }}
                              className="inline-flex h-8 w-7 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-500 transition active:scale-[0.95] hover:bg-slate-100 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-35 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#9BA3B0] dark:hover:bg-slate-700 dark:hover:text-[#F0F6FC]"
                            >
                              <ArrowUp className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              disabled={areaIdx === areaSummaries.length - 1}
                              aria-label={`Mover ${area.deck} para baixo`}
                              title="Descer baralho"
                              onClick={(e) => {
                                e.stopPropagation();
                                moveDeckOrder(area.deck, 1);
                              }}
                              className="inline-flex h-8 w-7 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-500 transition active:scale-[0.95] hover:bg-slate-100 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-35 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#9BA3B0] dark:hover:bg-slate-700 dark:hover:text-[#F0F6FC]"
                            >
                              <ArrowDown className="h-3.5 w-3.5" />
                            </button>
                          </div>
                          <button
                            type="button"
                            aria-label={`Configurar limite de ${area.deck}`}
                            title={`Configurar rotina (${area.newLimit} novos / ${revLimitLabel} rev)`}
                            onClick={(e) => {
                              e.stopPropagation();
                              openLimitsModal(area.deck);
                            }}
                            className="inline-flex h-8 w-8 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-slate-500 transition active:scale-[0.95] hover:bg-slate-100 hover:text-slate-800 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#9BA3B0] dark:hover:bg-slate-700 dark:hover:text-[#F0F6FC]"
                          >
                            <SlidersHorizontal className="h-3.5 w-3.5" />
                          </button>
                          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl text-slate-400 group-hover:text-indigo-600 dark:text-[#9BA3B0] dark:group-hover:text-indigo-400">
                            <ArrowRight className="h-4 w-4" />
                          </span>
                        </div>
                      </div>

                      {/* Badges separados de alto contraste: Novos (azul) + Erros (vermelho, sem limite) + Revisões (esmeralda) */}
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="inline-flex items-center rounded-full border border-blue-300 bg-blue-50 px-2.5 py-0.5 text-[11px] font-bold tabular-nums text-blue-700 dark:border-blue-500/45 dark:bg-blue-500/20 dark:text-blue-300">
                            Novos: {area.doneNewToday} / {area.newLimit}
                          </span>

                          {(area.learningCount > 0 || area.doneLearningToday > 0) && (
                            <span
                              title="Erros e reaprendizagem entram sem teto diário e não consomem cota"
                              className="inline-flex items-center rounded-full border border-rose-300 bg-rose-50 px-2.5 py-0.5 text-[11px] font-bold tabular-nums text-rose-700 dark:border-rose-500/45 dark:bg-rose-500/20 dark:text-rose-300"
                            >
                              Erros: {area.pendingLearningTotal} / ∞
                            </span>
                          )}

                          <span className="inline-flex items-center rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-bold tabular-nums text-emerald-700 dark:border-emerald-500/45 dark:bg-emerald-500/20 dark:text-emerald-300">
                            Rev: {area.doneReviewToday} / {revLimitLabel}
                          </span>

                          <span
                            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold tabular-nums ${
                              area.pendingTotal > 0
                                ? visual.badgeBg + " " + visual.badgeText
                                : "border-slate-200 bg-slate-100 text-slate-500 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#9BA3B0]"
                            }`}
                          >
                            {area.pendingTotal} pendentes
                          </span>
                        </div>

                        <span className="text-[11px] font-semibold tabular-nums text-slate-500 dark:text-[#9BA3B0]">
                          {area.progressPct}%
                        </span>
                      </div>

                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-white/[0.08]">
                        <div
                          className={`h-full rounded-full transition-all duration-300 ${
                            area.goalReached ? "bg-emerald-500" : visual.accentBar
                          }`}
                          style={{ width: `${area.progressPct}%` }}
                        />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* === ABA REVISAR: SESSÃO ATIVA VERTICAL MOBILE-FIRST === */}
      {sub === "revisar" && reviewView === "session" && (
        <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col">
          {/* Topo ultrafino durante revisão */}
          <div className="mb-3 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    setReviewView("decks");
                    setRevealed(false);
                    setRevOptInstr("");
                    setRevOptDraft(null);
                  }}
                  className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition active:scale-[0.98] ${subtleBtn}`}
                >
                  <ArrowLeft className="h-3.5 w-3.5" />
                  <span>Áreas</span>
                </button>

                <button
                  type="button"
                  disabled={undoStack.length === 0 || busy}
                  onClick={undoLastAnswer}
                  title="Desfazer última resposta (Ctrl+Z / Cmd+Z)"
                  aria-label="Desfazer última resposta"
                  className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-40 ${subtleBtn}`}
                >
                  <Undo2 className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
                  <span className="hidden sm:inline">Desfazer</span>
                </button>
              </div>

              <div className="min-w-0 flex-1 text-center">
                <span className="inline-block max-w-full truncate rounded-full bg-white px-2.5 py-0.5 text-xs font-semibold text-slate-700 shadow-2xs ring-1 ring-slate-200/80 dark:bg-[#161B22] dark:text-[#F0F6FC] dark:ring-[rgba(240,246,252,0.12)]">
                  {selectedArea === "ALL" ? curEntry?.deck || "Todas as Áreas" : selectedArea}
                </span>
              </div>

              <div className="flex items-center gap-1.5">
                {streak >= 2 && (
                  <span className="inline-flex items-center rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-bold tabular-nums text-amber-700 dark:bg-amber-500/20 dark:text-amber-300">
                    🔥 {streak}
                  </span>
                )}
                <div
                  className="inline-flex items-center gap-1 rounded-full border border-slate-200/90 bg-white px-2 py-0.5 text-[11px] font-bold tabular-nums shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]"
                  title="Restantes nesta área: Novos (azul) · Erros/Reaprendizagem (vermelho) · Revisões (verde)"
                  aria-label={`Restantes: ${sessionTypeCounts.newRemaining} novos, ${sessionTypeCounts.learningRemaining} erros, ${sessionTypeCounts.reviewRemaining} revisões`}
                >
                  <span
                    className={`text-blue-600 dark:text-blue-400 ${
                      curEntry &&
                      !allLapsedKeys.includes(curEntry.reviewKey) &&
                      curEntry.card.type === 0
                        ? "underline decoration-2 underline-offset-2"
                        : ""
                    }`}
                  >
                    {sessionTypeCounts.newRemaining}
                  </span>
                  <span className="text-slate-300 dark:text-slate-600">·</span>
                  <span
                    className={`text-rose-600 dark:text-rose-400 ${
                      curEntry &&
                      (allLapsedKeys.includes(curEntry.reviewKey) ||
                        curEntry.card.type === 1 ||
                        curEntry.card.type === 3)
                        ? "underline decoration-2 underline-offset-2"
                        : ""
                    }`}
                  >
                    {sessionTypeCounts.learningRemaining}
                  </span>
                  <span className="text-slate-300 dark:text-slate-600">·</span>
                  <span
                    className={`text-emerald-600 dark:text-emerald-400 ${
                      curEntry &&
                      !allLapsedKeys.includes(curEntry.reviewKey) &&
                      curEntry.card.type !== 0 &&
                      curEntry.card.type !== 1 &&
                      curEntry.card.type !== 3
                        ? "underline decoration-2 underline-offset-2"
                        : ""
                    }`}
                  >
                    {sessionTypeCounts.reviewRemaining}
                  </span>
                </div>
                <span className="text-xs font-bold tabular-nums text-slate-700 dark:text-[#F0F6FC]">
                  {currentCardDisplay} / {Math.max(1, sessionTotalTarget)}
                </span>
                <button
                  type="button"
                  aria-label="Alternar cor do card"
                  title={cardDark ? "Card claro" : "Card escuro"}
                  onClick={() => setCardDark((v) => !v)}
                  className={`hidden h-7 w-7 items-center justify-center rounded-lg border transition active:scale-[0.95] sm:inline-flex ${subtleBtn}`}
                >
                  {cardDark ? <Sun className="h-3.5 w-3.5 text-amber-400" /> : <Moon className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>

            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-white/[0.08]">
              <div
                key={progressPulseKey}
                className={`h-full rounded-full bg-gradient-to-r from-indigo-500 to-sky-500 transition-all duration-300 ${
                  progressPulseKey > 0 ? "animate-progress-pulse" : ""
                }`}
                style={{ width: `${progressPct}%` }}
              />
            </div>

            {undoToast && (
              <div className="flex justify-center">
                <span className="animate-bar-slide-up inline-flex items-center gap-1.5 rounded-full border border-indigo-300 bg-indigo-50 px-3 py-1 text-[11px] font-semibold text-indigo-700 shadow-xs dark:border-indigo-500/40 dark:bg-indigo-950/60 dark:text-indigo-200">
                  <Undo2 className="h-3 w-3" />
                  {undoToast}
                </span>
              </div>
            )}
          </div>

          {!curEntry ? (
            /* Tela de Meta Atingida / Fim da Fila */
            <div className="my-auto py-4">
              <div className="rounded-3xl border border-slate-200 bg-white p-7 text-center text-slate-900 shadow-md dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC] dark:shadow-xl">
                <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-emerald-500/15 text-emerald-500">
                  <Trophy className="h-7 w-7" />
                </div>
                <h2 className="text-lg font-bold">
                  {selectedAreaSummary?.effectiveLimit === 0
                    ? "Baralho pausado hoje"
                    : remainingUnansweredInSelection > 0
                    ? "Meta diária concluída!"
                    : "Tudo revisado por hoje!"}
                </h2>
                <p className="mt-1.5 text-xs leading-relaxed tabular-nums text-slate-500 dark:text-[#9BA3B0]">
                  {selectedArea === "ALL" ? (
                    <>
                      Você revisou <strong className="text-slate-900 dark:text-[#F0F6FC]">{totalDoneToday}</strong> card(s) hoje.{" "}
                      {remainingUnansweredInSelection > 0
                        ? `Ainda há ${remainingUnansweredInSelection} card(s) disponíveis além da meta.`
                        : "Todos os cards da agenda de hoje foram concluídos."}
                    </>
                  ) : (
                    <>
                      <strong className="text-slate-900 dark:text-[#F0F6FC]">{selectedArea}</strong>:{" "}
                      {selectedAreaSummary?.doneToday ?? 0} / {selectedAreaSummary?.effectiveLimit ?? 0} na meta.{" "}
                      {remainingUnansweredInSelection > 0
                        ? `Restam ${remainingUnansweredInSelection} card(s) disponíveis neste baralho.`
                        : "Nenhum card restante nesta área."}
                    </>
                  )}
                </p>

                <div className="mt-5 space-y-2.5">
                  {remainingUnansweredInSelection > 0 && (
                    <button
                      type="button"
                      onClick={handleStudyMoreInArea}
                      className="flex min-h-[48px] w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-indigo-600 to-sky-600 px-4 py-3 text-sm font-semibold text-white shadow-sm transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700"
                    >
                      <Plus className="h-4 w-4" />
                      <span>
                        {selectedArea === "ALL"
                          ? "Estudar mais cards das áreas"
                          : "+ Estudar mais cards desta área"}
                      </span>
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={() => setReviewView("decks")}
                    className={`flex min-h-[46px] w-full items-center justify-center gap-2 rounded-2xl border px-4 py-2.5 text-xs font-semibold transition active:scale-[0.98] ${subtleBtn}`}
                  >
                    <ArrowLeft className="h-3.5 w-3.5" />
                    <span>Voltar para as áreas</span>
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <>
              {/* Card vertical centralizado mobile-first */}
              <div className="flex-1 pb-4">
                <FlashcardV4Preview
                  card={curEntry.card}
                  dark={cardDark}
                  showBack={revealed}
                  variant="review"
                  feedbackFlash={feedbackFlash}
                  onFlipRequest={() => setRevealed(true)}
                  onTextSelect={(txt) => setRevSnippet(txt)}
                />

                {revealed && (
                  <div className="mt-2 flex flex-wrap items-center justify-end gap-1.5">
                    <button
                      type="button"
                      disabled={busy || contextualizing}
                      onClick={() => handleContextualizeCurrentCard()}
                      title="Reestruturar este card com trilha, lógica, mapa completo e gaveta Entender do zero"
                      className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1 text-[11px] font-semibold transition disabled:opacity-50 ${subtleBtn}`}
                    >
                      {contextualizing ? (
                        <Loader2 className="h-3 w-3 animate-spin text-indigo-500" />
                      ) : (
                        <span>🧭</span>
                      )}
                      <span>{contextualizing ? "Contextualizando..." : "Contextualizar"}</span>
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={openRevCardEditor}
                      className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1 text-[11px] font-semibold transition disabled:opacity-50 ${subtleBtn}`}
                    >
                      <Edit3 className="h-3 w-3 text-sky-500" />
                      <span>Editar / Baralho / Tags</span>
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={suspendCurrentReviewCard}
                      className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1 text-[11px] font-semibold transition disabled:opacity-50 ${subtleBtn}`}
                    >
                      <PauseCircle className="h-3 w-3 text-amber-500" />
                      <span>Suspender</span>
                    </button>
                  </div>
                )}

                {revEditOpen && (
                  <div
                    className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
                    onClick={() => !revEditSaving && setRevEditOpen(false)}
                  >
                    <div
                      className="flex max-h-[88dvh] w-full max-w-lg flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3.5 dark:border-[rgba(240,246,252,0.12)]">
                        <h3 className="text-sm font-bold">Editar card da revisão</h3>
                        <button
                          type="button"
                          disabled={revEditSaving}
                          onClick={() => setRevEditOpen(false)}
                          className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-[#1F2630]"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </div>
                      <div className="flex-1 space-y-3 overflow-y-auto p-5">
                        {revEditError && (
                          <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200">
                            {revEditError}
                          </div>
                        )}
                        <div>
                          <label className="mb-1 block text-xs font-semibold">Baralho</label>
                          <input
                            value={revEditDeck}
                            onChange={(e) => setRevEditDeck(e.target.value)}
                            placeholder="Baralho"
                            className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                          />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-semibold">Tags (separadas por vírgula)</label>
                          <input
                            value={revEditTags}
                            onChange={(e) => setRevEditTags(e.target.value)}
                            placeholder="Tags (opcional)"
                            className={`w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                          />
                        </div>
                        <CardMediaField
                          label="Frente"
                          rows={3}
                          value={revEditFront}
                          onChange={setRevEditFront}
                          className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                        />
                        <CardMediaField
                          label="Verso"
                          rows={4}
                          value={revEditBack}
                          onChange={setRevEditBack}
                          className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                        />
                      </div>
                      <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3.5 dark:border-[rgba(240,246,252,0.12)]">
                        <button
                          type="button"
                          disabled={revEditSaving}
                          onClick={() => setRevEditOpen(false)}
                          className={`rounded-xl border px-4 py-2 text-xs font-semibold disabled:opacity-50 ${subtleBtn}`}
                        >
                          Cancelar
                        </button>
                        <button
                          type="button"
                          disabled={revEditSaving}
                          onClick={saveRevCardEditor}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white hover:bg-sky-700 disabled:opacity-50"
                        >
                          {revEditSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          <span>{revEditSaving ? "Salvando..." : "Salvar"}</span>
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {/* Melhoria 1-clique para V4 + Edição Cirúrgica por Trecho */}
                {revealed && (
                  <div className={`mt-3 rounded-2xl border p-3.5 sm:p-4 ${cardSurface}`}>
                    <div className="space-y-2">
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => runRevOptimize()}
                          className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-sky-600 px-4 py-2.5 text-xs font-semibold text-white transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700 disabled:opacity-50"
                        >
                          {busy && !contextualizing ? "Melhorando card..." : "✨ Melhorar o card"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setRevSnippetMode((v) => !v)}
                          className={`rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                            revSnippetMode || revSnippet.trim()
                              ? "border-amber-500/60 bg-amber-50 text-amber-800 dark:border-amber-400/40 dark:bg-amber-950/50 dark:text-amber-200"
                              : subtleBtn
                          }`}
                        >
                          ✂️ Alterar trecho específico
                        </button>
                        <button
                          type="button"
                          disabled={busy || !curEntry}
                          onClick={() => {
                            if (!curEntry) return;
                            const base = revOptDraft ? { ...curEntry.card, frente: revOptDraft.frente, verso: revOptDraft.verso, tags: revOptDraft.tags?.length ? revOptDraft.tags : curEntry.card.tags || [] } : curEntry.card;
                            setSplitTarget({ mode: "review", card: { ...base, tags: base.tags ?? [] }, origIdx: curEntry.origIdx });
                          }}
                          className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${
                            "border-violet-500/45 bg-violet-500/10 text-violet-700 hover:bg-violet-500/20 dark:border-violet-400/40 dark:text-violet-200"
                          }`}
                        >
                          <Layers className="h-3.5 w-3.5" />
                          Fragmentar card
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => setMedImgOpen(true)}
                          className={`rounded-xl border px-3 py-2 text-xs font-semibold transition ${subtleBtn}`}
                        >
                          🖼️ Imagem médica
                        </button>
                      </div>
                      {curEntry && (
                        <MedicalImageModal
                          open={medImgOpen}
                          frente={curEntry.card.frente}
                          verso={curEntry.card.verso}
                          onClose={() => setMedImgOpen(false)}
                          onApplied={async (res) => {
                            const updatedCard: V4Card = {
                              ...curEntry.card,
                              frente: res.frente,
                              verso: res.verso,
                              tags: curEntry.card.tags ?? [],
                            };
                            let savedCard = updatedCard;
                            try {
                              const saved = await api.saveAgendaCard({
                                index: curEntry.origIdx,
                                card_id: curEntry.card.card_id,
                                note_id: curEntry.card.note_id,
                                card: updatedCard,
                                enqueue_edit: true,
                              });
                              if (saved.card) savedCard = { ...updatedCard, ...saved.card };
                            } catch (saveErr) {
                              if (isTransientNetworkError(saveErr)) {
                                enqueueOfflineCardSave({
                                  index: curEntry.origIdx,
                                  card_id: curEntry.card.card_id,
                                  note_id: curEntry.card.note_id,
                                  card: updatedCard,
                                  enqueue_edit: true,
                                });
                                setAgendaOffline(true);
                              } else {
                                setError((saveErr as Error).message);
                                return;
                              }
                            }
                            setAgendaCards((prev) => {
                              const next = applyCardOptimizationToAgenda(prev, curEntry.origIdx, savedCard);
                              saveCachedAgenda({ agenda_data: agendaData, agenda_idx: 0, cards: next });
                              return next;
                            });
                          }}
                        />
                      )}
                      <AiStatusLine meta={aiMeta} running={aiRunning} onCancel={cancelAi} />

                      {revSnippet.trim() && (
                        <div className="flex items-center justify-between gap-2 rounded-lg border border-amber-300/70 bg-amber-50/90 px-2.5 py-1.5 text-[11px] text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/40 dark:text-amber-200">
                          <span className="truncate font-medium">
                            Trecho alvo: <strong>&ldquo;{revSnippet.trim()}&rdquo;</strong>
                          </span>
                          <button
                            type="button"
                            onClick={() => setRevSnippet("")}
                            className="shrink-0 rounded p-0.5 opacity-75 hover:opacity-100"
                            aria-label="Limpar trecho alvo"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </div>
                      )}

                      {revSnippetMode && (
                        <input
                          className={`w-full rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                          value={revSnippet}
                          onChange={(e) => setRevSnippet(e.target.value)}
                          placeholder="Cole ou selecione no card o trecho exato a alterar..."
                        />
                      )}

                      <textarea rows={1}
                        className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`}
                        value={revOptInstr}
                        onChange={(e) => setRevOptInstr(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && !e.shiftKey && !busy) runRevOptimize();
                        }}
                        placeholder="Instrução adicional (opcional)"
                      />
                    </div>
                    <div className="mt-3">
                      <PerguntasCard
                        perguntas={revPerguntas}
                        loading={busy}
                        onSubmit={(r) => runRevOptimize(r, false)}
                        onSkip={() => runRevOptimize({}, true)}
                      />
                    </div>
                    {revOptDraft && (
                      <div className="mt-3 space-y-3">
                        <FlashcardV4Compare
                          original={curEntry.card}
                          updated={revOptDraft}
                          dark={cardDark}
                          onTextSelect={(txt) => setRevDraftSnippet(txt)}
                        />

                        <div className="space-y-2 rounded-xl border border-slate-200/80 bg-slate-50/70 p-2.5 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/60">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => setRevDraftSnippetMode((v) => !v)}
                              className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                                revDraftSnippetMode || revDraftSnippet.trim()
                                  ? "border-amber-500/60 bg-amber-50 text-amber-800 dark:border-amber-400/40 dark:bg-amber-950/50 dark:text-amber-200"
                                  : subtleBtn
                              }`}
                            >
                              ✂️ Alterar trecho específico
                            </button>
                            <span className="text-[10px] text-slate-500 dark:text-[#9BA3B0]">
                              Selecione texto no preview ou digite o ajuste
                            </span>
                          </div>

                          {revDraftSnippet.trim() && (
                            <div className="flex items-center justify-between gap-2 rounded-lg border border-amber-300/70 bg-amber-50/90 px-2.5 py-1 text-[11px] text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/40 dark:text-amber-200">
                              <span className="truncate font-medium">
                                Trecho alvo: <strong>&ldquo;{revDraftSnippet.trim()}&rdquo;</strong>
                              </span>
                              <button
                                type="button"
                                onClick={() => setRevDraftSnippet("")}
                                className="shrink-0 rounded p-0.5 opacity-75 hover:opacity-100"
                                aria-label="Limpar trecho alvo do preview"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </div>
                          )}

                          {revDraftSnippetMode && (
                            <textarea rows={1}
                              className={`w-full rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                              value={revDraftSnippet}
                              onChange={(e) => setRevDraftSnippet(e.target.value)}
                              placeholder="Cole ou selecione em 'Depois (V4)' o trecho a refinar..."
                            />
                          )}

                          <div className="flex gap-2">
                            <textarea rows={1}
                              className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                              value={revDraftRefineInstr}
                              onChange={(e) => setRevDraftRefineInstr(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter" && !e.shiftKey && !busy) runRevDraftRefine();
                              }}
                              placeholder="Refinar trecho ou card..."
                            />
                            <button
                              type="button"
                              disabled={busy || (!revDraftRefineInstr.trim() && !revDraftSnippet.trim())}
                              onClick={runRevDraftRefine}
                              className={`rounded-lg border px-3 py-1.5 text-xs font-semibold disabled:opacity-50 ${subtleBtn}`}
                            >
                              Refinar
                            </button>
                          </div>
                        </div>

                        <div className="flex flex-wrap justify-center gap-2">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={approveRevOptimize}
                            className="rounded-lg bg-gradient-to-r from-indigo-600 to-sky-600 px-3.5 py-2 text-xs font-semibold text-white transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700 disabled:opacity-50"
                          >
                            Aplicar / Salvar alteração
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setRevOptDraft(null);
                              setRevDraftRefineInstr("");
                              setRevDraftSnippet("");
                              setRevDraftSnippetMode(false);
                            }}
                            className={`rounded-lg border px-3 py-2 text-xs font-medium ${subtleBtn}`}
                          >
                            Descartar
                          </button>
                        </div>
                      </div>
                    )}
                    <CardAiChat
                      cardKey={`rev-${curEntry.card.card_id ?? curEntry.card.note_id ?? curEntry.origIdx}`}
                      cardOriginal={{ ...curEntry.card, tags: curEntry.card.tags || [] }}
                      cardAtual={revOptDraft ?? { ...curEntry.card, tags: curEntry.card.tags || [] }}
                      trechoSelecionado={revDraftSnippet.trim() || revSnippet.trim()}
                      studyMode={studyMode}
                      initialNote={revAiNote}
                      initialNoteSeq={revAiNoteSeq}
                      onCardDraft={(newCard) =>
                        setRevOptDraft({
                          ...newCard,
                          card_id: curEntry.card.card_id,
                          note_id: curEntry.card.note_id,
                          deck: curEntry.card.deck,
                          tags: newCard.tags?.length ? newCard.tags : curEntry.card.tags || [],
                        })
                      }
                    />
                  </div>
                )}
              </div>

              {/* Barra fixa inferior ao alcance do polegar */}
              <div className="sticky bottom-0 z-20 -mx-3 mt-auto border-t border-slate-200/90 bg-[#F3F5F9]/95 px-[10px] py-[8px] pb-[max(8px,env(safe-area-inset-bottom))] backdrop-blur-md sm:mx-0 sm:rounded-2xl sm:border sm:px-3 sm:py-2.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]/92">
                {!revealed ? (
                  <div className="grid grid-cols-4 gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setRevealed(true)}
                      className="col-span-3 min-h-[40px] rounded-2xl bg-gradient-to-r from-indigo-600 to-sky-600 px-[10px] py-[8px] text-[13px] font-bold text-white shadow-md shadow-indigo-500/20 transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700 disabled:opacity-50 sm:min-h-[52px] sm:py-3 sm:text-sm"
                    >
                      Mostrar resposta
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={skipCurrentCard}
                      className={`min-h-[40px] rounded-2xl border px-[10px] py-[8px] text-[13px] font-semibold transition active:scale-[0.98] sm:min-h-[52px] sm:py-3 sm:text-xs ${subtleBtn}`}
                    >
                      Pular
                    </button>
                  </div>
                ) : (
                  <div className="animate-bar-slide-up grid grid-cols-4 gap-2">
                    {EASE_META.map((item, idx) => {
                      const intervalLabel = buttonIntervals[idx];
                      const btnTone =
                        item.ease === 1
                          ? "border-rose-300 bg-rose-50 text-rose-800 hover:bg-rose-100 dark:border-rose-500/45 dark:bg-rose-950/65 dark:text-rose-200 dark:hover:bg-rose-950/90"
                          : item.ease === 2
                          ? "border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100 dark:border-amber-500/45 dark:bg-amber-950/60 dark:text-amber-200 dark:hover:bg-amber-950/85"
                          : item.ease === 3
                          ? "border-indigo-500 bg-gradient-to-b from-indigo-600 to-sky-600 text-white shadow-sm shadow-indigo-500/20 hover:from-indigo-700 hover:to-sky-700 dark:border-indigo-400/70"
                          : "border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/45 dark:bg-emerald-950/60 dark:text-emerald-200 dark:hover:bg-emerald-950/85";

                      return (
                        <button
                          key={item.ease}
                          type="button"
                          disabled={busy}
                          onClick={() => answerCurrent(item.ease)}
                          className={`flex min-h-[40px] flex-col items-center justify-center rounded-2xl border px-[10px] py-[8px] text-[13px] transition active:scale-[0.97] disabled:opacity-50 sm:min-h-[54px] sm:px-1.5 sm:py-2 ${btnTone}`}
                        >
                          <span className="text-[11px] font-bold leading-tight tabular-nums opacity-90">
                            {intervalLabel}
                          </span>
                          <span className="mt-0.5 text-[13px] font-bold leading-tight sm:text-xs">{item.label}</span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {/* === MODAL / GAVETA "ROTINA E LIMITES POR ÁREA" === */}
      {limitsModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
          onClick={() => setLimitsModalOpen(false)}
        >
          <div
            className="flex max-h-[88dvh] w-full max-w-xl flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4 dark:border-[rgba(240,246,252,0.12)]">
              <div>
                <h3 className="text-base font-bold">Rotina de Flashcards</h3>
                <p className="text-xs text-slate-500 dark:text-[#9BA3B0]">
                  Limites separados por tipo de card e ordem de exibição na sessão
                </p>
              </div>
              <button
                type="button"
                onClick={() => setLimitsModalOpen(false)}
                className="rounded-xl p-1.5 text-slate-500 hover:bg-slate-100 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-5">
              {/* Ordem de exibição dos cards */}
              <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/70">
                <div className="mb-2 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
                  Ordem de exibição dos cards
                </div>
                <div className="grid grid-cols-3 gap-1.5">
                  {(
                    [
                      ["reviews_first", "Revisões primeiro"],
                      ["new_first", "Novos primeiro"],
                      ["interleaved", "Intercalados"],
                    ] as Array<[AnkiOrderMode, string]>
                  ).map(([mode, label]) => (
                    <button
                      key={mode}
                      type="button"
                      onClick={() => setDraftRoutine((prev) => ({ ...prev, order_mode: mode }))}
                      className={`rounded-xl border px-2.5 py-2 text-[11px] font-semibold transition active:scale-[0.98] ${
                        draftRoutine.order_mode === mode
                          ? "border-indigo-500 bg-indigo-600 text-white shadow-xs"
                          : subtleBtn
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-2.5 dark:border-[rgba(240,246,252,0.08)]">
                  <span className="text-[11px] font-medium text-slate-600 dark:text-[#9BA3B0]">
                    Ordem das revisões:
                  </span>
                  <div className="flex gap-1.5">
                    {(
                      [
                        ["due_first", "Mais atrasadas primeiro"],
                        ["random", "Aleatória"],
                      ] as Array<[AnkiReviewOrder, string]>
                    ).map(([revOrder, label]) => (
                      <button
                        key={revOrder}
                        type="button"
                        onClick={() => setDraftRoutine((prev) => ({ ...prev, review_order: revOrder }))}
                        className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition active:scale-[0.98] ${
                          draftRoutine.review_order === revOrder
                            ? "border-emerald-500 bg-emerald-600 text-white"
                            : subtleBtn
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              {/* Padrão Global + Aplicar padrão em todas */}
              <div className="rounded-2xl border border-indigo-200/80 bg-indigo-50/40 p-3.5 dark:border-indigo-500/30 dark:bg-indigo-950/20">
                <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-indigo-950 dark:text-indigo-200">Padrão Global</div>
                    <div className="text-[11px] text-slate-600 dark:text-[#9BA3B0]">
                      Usado em áreas sem limite personalizado
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setDraftRoutine((prev) => {
                        const nextByDeck: Record<string, { new_limit: number; review_limit: number | null }> = {};
                        for (const deckName of modalAreaNames) {
                          nextByDeck[deckName] = { ...prev.global_default };
                        }
                        return { ...prev, by_deck: nextByDeck };
                      });
                    }}
                    className="rounded-xl border border-indigo-300 bg-white px-3 py-1.5 text-[11px] font-bold text-indigo-700 transition active:scale-[0.98] hover:bg-indigo-50 dark:border-indigo-500/40 dark:bg-[#161B22] dark:text-indigo-300 dark:hover:bg-indigo-950/50"
                  >
                    Aplicar padrão em todas
                  </button>
                </div>

                {/* Global Novos */}
                <div className="mb-2.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-bold text-blue-700 dark:text-blue-300">Novos por dia</span>
                    <input
                      type="number"
                      min={0}
                      max={500}
                      value={draftRoutine.global_default.new_limit}
                      onChange={(e) =>
                        setDraftRoutine((prev) => ({
                          ...prev,
                          global_default: {
                            ...prev.global_default,
                            new_limit: clampNewLimit(e.target.value, 0),
                          },
                        }))
                      }
                      className={`h-7 w-16 rounded-lg border px-2 text-center text-xs font-bold tabular-nums ${inputSurface}`}
                    />
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {NEW_LIMIT_PRESETS.map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        onClick={() =>
                          setDraftRoutine((prev) => ({
                            ...prev,
                            global_default: { ...prev.global_default, new_limit: preset },
                          }))
                        }
                        className={`rounded-lg border px-2 py-1 text-[11px] font-semibold tabular-nums transition ${
                          draftRoutine.global_default.new_limit === preset
                            ? "border-blue-600 bg-blue-600 text-white"
                            : subtleBtn
                        }`}
                      >
                        {preset === 0 ? "0 (Pausar)" : preset}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Global Revisões */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300">Revisões por dia</span>
                    <input
                      type="number"
                      min={0}
                      max={5000}
                      placeholder="∞"
                      value={draftRoutine.global_default.review_limit === null ? "" : draftRoutine.global_default.review_limit}
                      onChange={(e) => {
                        const raw = e.target.value.trim();
                        setDraftRoutine((prev) => ({
                          ...prev,
                          global_default: {
                            ...prev.global_default,
                            review_limit: raw === "" ? null : clampReviewLimit(raw, 0),
                          },
                        }));
                      }}
                      className={`h-7 w-16 rounded-lg border px-2 text-center text-xs font-bold tabular-nums ${inputSurface}`}
                    />
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {REVIEW_LIMIT_PRESETS.map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        onClick={() =>
                          setDraftRoutine((prev) => ({
                            ...prev,
                            global_default: { ...prev.global_default, review_limit: preset },
                          }))
                        }
                        className={`rounded-lg border px-2 py-1 text-[11px] font-semibold tabular-nums transition ${
                          draftRoutine.global_default.review_limit === preset
                            ? "border-emerald-600 bg-emerald-600 text-white"
                            : subtleBtn
                        }`}
                      >
                        {preset}
                      </button>
                    ))}
                    <button
                      type="button"
                      onClick={() =>
                        setDraftRoutine((prev) => ({
                          ...prev,
                          global_default: { ...prev.global_default, review_limit: null },
                        }))
                      }
                      className={`rounded-lg border px-2 py-1 text-[11px] font-semibold transition ${
                        draftRoutine.global_default.review_limit === null
                          ? "border-emerald-600 bg-emerald-600 text-white"
                          : subtleBtn
                      }`}
                    >
                      Ilimitado
                    </button>
                  </div>
                </div>
              </div>

              {/* Limites individuais por área */}
              {modalAreaNames.length === 0 ? (
                <p className="text-center text-xs text-slate-500 dark:text-[#9BA3B0]">
                  Nenhuma área carregada ainda. Sincronize a agenda primeiro.
                </p>
              ) : (
                modalAreaNames.map((deckName) => {
                  const typeLimits = getEffectiveTypeLimits(deckName, draftRoutine);
                  const visual = getAreaVisualMeta(deckName);
                  const isFocused = focusedLimitArea === deckName;
                  const updateDeck = (patch: Partial<{ new_limit: number; review_limit: number | null }>) => {
                    setDraftRoutine((prev) => {
                      const cur = getEffectiveTypeLimits(deckName, prev);
                      return {
                        ...prev,
                        by_deck: {
                          ...prev.by_deck,
                          [deckName]: { ...cur, ...patch },
                        },
                      };
                    });
                  };

                  return (
                    <div
                      key={deckName}
                      className={`rounded-2xl border p-3.5 transition ${
                        isFocused
                          ? "border-indigo-500 bg-indigo-50/40 ring-1 ring-indigo-500/40 dark:bg-indigo-950/20"
                          : "border-slate-200 bg-slate-50/70 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/70"
                      }`}
                    >
                      <div className="mb-3 flex items-center gap-2">
                        <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${visual.dotColor}`} />
                        <span className="truncate text-xs font-bold">{deckName}</span>
                      </div>

                      {/* Novos/dia da área */}
                      <div className="mb-3 space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-bold text-blue-700 dark:text-blue-300">Novos/dia</span>
                          <input
                            type="number"
                            min={0}
                            max={500}
                            value={typeLimits.new_limit}
                            onChange={(e) => updateDeck({ new_limit: clampNewLimit(e.target.value, 0) })}
                            className={`h-7 w-16 rounded-lg border px-2 text-center text-xs font-bold tabular-nums ${inputSurface}`}
                          />
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {NEW_LIMIT_PRESETS.map((preset) => (
                            <button
                              key={preset}
                              type="button"
                              onClick={() => updateDeck({ new_limit: preset })}
                              className={`rounded-lg border px-2 py-0.5 text-[11px] font-semibold tabular-nums transition ${
                                typeLimits.new_limit === preset
                                  ? "border-blue-600 bg-blue-600 text-white"
                                  : subtleBtn
                              }`}
                            >
                              {preset === 0 ? "0 (Pausar)" : preset}
                            </button>
                          ))}
                        </div>
                      </div>

                      {/* Revisões/dia da área */}
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300">Revisões/dia</span>
                          <input
                            type="number"
                            min={0}
                            max={5000}
                            placeholder="∞"
                            value={typeLimits.review_limit === null ? "" : typeLimits.review_limit}
                            onChange={(e) => {
                              const raw = e.target.value.trim();
                              updateDeck({ review_limit: raw === "" ? null : clampReviewLimit(raw, 0) });
                            }}
                            className={`h-7 w-16 rounded-lg border px-2 text-center text-xs font-bold tabular-nums ${inputSurface}`}
                          />
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {REVIEW_LIMIT_PRESETS.map((preset) => (
                            <button
                              key={preset}
                              type="button"
                              onClick={() => updateDeck({ review_limit: preset })}
                              className={`rounded-lg border px-2 py-0.5 text-[11px] font-semibold tabular-nums transition ${
                                typeLimits.review_limit === preset
                                  ? "border-emerald-600 bg-emerald-600 text-white"
                                  : subtleBtn
                              }`}
                            >
                              {preset}
                            </button>
                          ))}
                          <button
                            type="button"
                            onClick={() => updateDeck({ review_limit: null })}
                            className={`rounded-lg border px-2 py-0.5 text-[11px] font-semibold transition ${
                              typeLimits.review_limit === null
                                ? "border-emerald-600 bg-emerald-600 text-white"
                                : subtleBtn
                            }`}
                          >
                            Ilimitado
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-slate-100 px-5 py-3.5 dark:border-[rgba(240,246,252,0.12)]">
              <button
                type="button"
                onClick={() => setLimitsModalOpen(false)}
                className={`rounded-xl border px-4 py-2 text-xs font-semibold transition active:scale-[0.98] ${subtleBtn}`}
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleSaveLimitsModal}
                className="rounded-xl bg-gradient-to-r from-indigo-600 to-sky-600 px-5 py-2 text-xs font-bold text-white shadow-sm transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700"
              >
                Salvar rotina
              </button>
            </div>
          </div>
        </div>
      )}

      {sub === "criar" && (
        <div className="space-y-4">
          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    ["foto", "Foto de questão"],
                    ["texto", "Texto / Resumo"],
                    ["tema", "Tema solto"],
                    ["pdf", "PDF / Slides"],
                  ] as Array<[CreateMode, string]>
                ).map(([m, lbl]) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => {
                      setCreateMode(m);
                      setQtd(m === "foto" ? 3 : 6);
                    }}
                    className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                      createMode === m
                        ? "border-sky-600 bg-sky-50 text-sky-800 dark:border-sky-500 dark:bg-sky-950/60 dark:text-sky-200"
                        : subtleBtn
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              <StudyModeSelector value={studyMode} onChange={updateStudyMode} disabled={busy} />
            </div>

            <div className="mb-3 grid grid-cols-1 gap-3 sm:grid-cols-4">
              <div className="sm:col-span-3">
                <label className="mb-1 block text-xs font-semibold text-slate-700 dark:text-[#9BA3B0]">Tag padrão</label>
                <input
                  className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`}
                  value={tagPadrao}
                  onChange={(e) => setTagPadrao(e.target.value)}
                  placeholder="Baralho"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700 dark:text-[#9BA3B0]">Qtd.</label>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={qtd}
                  onChange={(e) => setQtd(Number(e.target.value) || 3)}
                  className={`w-full rounded-lg border px-3 py-2 text-xs tabular-nums ${inputSurface}`}
                />
              </div>
            </div>

            {createMode === "foto" && (
              <div className="space-y-3">
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="w-full text-xs text-slate-600 file:mr-2.5 file:rounded-lg file:border-0 file:bg-slate-100 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-slate-700 dark:text-[#9BA3B0] dark:file:bg-[#1F2630] dark:file:text-[#F0F6FC]"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    setQFile(f);
                    setQPreviewUrl(f ? URL.createObjectURL(f) : "");
                    setQPerguntas([]);
                  }}
                />
                {qPreviewUrl && (
                  <img
                    src={qPreviewUrl}
                    alt="Questão"
                    className="max-h-72 rounded-xl border border-slate-200 dark:border-[rgba(240,246,252,0.14)]"
                  />
                )}
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <input className={`rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={qGab} onChange={(e) => setQGab(e.target.value)} placeholder="Gabarito" />
                  <textarea rows={1} className={`rounded-lg border px-3 py-2 text-xs sm:col-span-2 ${inputSurface}`} value={qFoco} onChange={(e) => setQFoco(e.target.value)} placeholder="Ponto que achou mais interessante (opcional)" />
                </div>
                <button
                  type="button"
                  disabled={busy || !qFile}
                  onClick={() => runQuestionImage()}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                >
                  <Sparkles className="h-4 w-4" />
                  {busy ? "Analisando questão..." : "Analisar questão e gerar cards V4"}
                </button>
              </div>
            )}

            {createMode === "texto" && (
              <div className="space-y-2.5">
                <textarea
                  rows={6}
                  className={`w-full rounded-xl border px-3.5 py-2.5 text-sm ${inputSurface}`}
                  value={srcText}
                  onChange={(e) => setSrcText(e.target.value)}
                  placeholder="Cole o resumo ou trecho..."
                />
                <textarea rows={1} className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Orientação opcional" />
                <button type="button" disabled={busy || !srcText.trim()} onClick={() => runTextGenerate(srcText)} className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4"}
                </button>
              </div>
            )}

            {createMode === "tema" && (
              <div className="space-y-2.5">
                <input className={`w-full rounded-xl border px-3.5 py-2.5 text-sm ${inputSurface}`} value={temaText} onChange={(e) => setTemaText(e.target.value)} placeholder="Tema" />
                <textarea rows={1} className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Foco (opcional)" />
                <button type="button" disabled={busy || !temaText.trim()} onClick={() => runTextGenerate(`Tema: ${temaText}`)} className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4 do tema"}
                </button>
              </div>
            )}

            {createMode === "pdf" && (
              <div className="space-y-2.5">
                <label className="block text-xs font-semibold text-slate-700 dark:text-[#9BA3B0]">Arquivo fonte (PDF, DOCX, HTML, PPTX, MD, TXT — opcional)</label>
                <input
                  type="file"
                  accept=".pdf,.docx,.pptx,.html,.htm,.md,.txt"
                  className="w-full text-xs text-slate-600 file:mr-2.5 file:rounded-lg file:border-0 file:bg-slate-100 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-slate-700 dark:text-[#9BA3B0] dark:file:bg-[#1F2630] dark:file:text-[#F0F6FC]"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    await runGuarded(async () => {
                      try {
                        const r = await api.pdfChunks(f);
                        setPdfChunks(r.chunks);
                        setPdfSelected(r.chunks.length ? [0] : []);
                      } catch (err) {
                        setError((err as Error).message);
                      }
                    });
                  }}
                />
                {pdfChunks.length > 0 && (
                  <div className={`max-h-40 space-y-1 overflow-y-auto rounded-lg border p-2.5 ${inputSurface}`}>
                    {pdfChunks.map((c) => (
                      <label key={c.index} className="flex cursor-pointer items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={pdfSelected.includes(c.index)}
                          onChange={(e) => setPdfSelected((prev) => (e.target.checked ? [...prev, c.index] : prev.filter((x) => x !== c.index)))}
                        />
                        {c.index + 1}. {c.title} ({c.chars} chars)
                      </label>
                    ))}
                  </div>
                )}
                <button
                  type="button"
                  disabled={busy || !pdfSelected.length}
                  onClick={() => runTextGenerate(pdfChunks.filter((c) => pdfSelected.includes(c.index)).map((c) => c.text).join("\n\n"))}
                  className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                >
                  {busy ? "Gerando cards V4..." : "Gerar cards das seções selecionadas"}
                </button>
              </div>
            )}
            <AiStatusLine meta={aiMeta} running={aiRunning} onCancel={cancelAi} />
          </div>

          <PerguntasCard perguntas={qPerguntas} loading={busy} onSubmit={(r) => runQuestionImage(r, false)} onSkip={() => runQuestionImage({}, true)} />

          {qInfo && (qInfo.gab || qInfo.raciocinio) && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/90 p-4 text-xs text-amber-950 dark:border-amber-500/35 dark:bg-amber-950/45 dark:text-amber-100">
              <div className="font-bold">Gabarito considerado: {qInfo.gab || "-"}</div>
              {qInfo.raciocinio && <p className="mt-1 leading-relaxed">{qInfo.raciocinio}</p>}
            </div>
          )}

          {genCards.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-bold tabular-nums">Cards gerados ({genCards.length})</span>
                <button
                  type="button"
                  onClick={() => { setGenCards([]); setQInfo(null); setExportText(""); setExportNote(""); }}
                  className="text-xs font-medium text-slate-500 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                >
                  Limpar lista
                </button>
              </div>

              {genCards.map((c, i) => (
                <div key={i} className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                  <div className="mb-2 flex items-center justify-between text-xs text-slate-500 dark:text-[#9BA3B0]">
                    <span className="font-semibold uppercase tracking-wider text-sky-600 dark:text-sky-400">
                      Card {i + 1} · {c.origem || "V4"}
                    </span>
                    <button type="button" onClick={() => setGenCards((prev) => prev.filter((_, idx) => idx !== i))} className="hover:text-red-500">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <FlashcardV4Preview card={c} dark={cardDark} showBack />
                  <details className="mt-3 rounded-xl border p-3">
                    <summary className="cursor-pointer text-xs font-semibold">Editar conteúdo e imagens</summary>
                    <div className="mt-3 space-y-3">
                      <CardMediaField
                        label="Frente"
                        rows={3}
                        value={c.frente}
                        onChange={(frente) => setGenCards((prev) => prev.map((card, idx) => idx === i ? { ...card, frente, export_line: `${frente} | ${card.verso}` } : card))}
                        className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                      />
                      <CardMediaField
                        label="Verso"
                        rows={4}
                        value={c.verso}
                        onChange={(verso) => setGenCards((prev) => prev.map((card, idx) => idx === i ? { ...card, verso, export_line: `${card.frente} | ${verso}` } : card))}
                        className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                      />
                    </div>
                  </details>
                  <div className="mt-3 flex gap-2">
                    <textarea rows={1}
                      className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                      value={editInputs[i] || ""}
                      onChange={(e) => setEditInputs((prev) => ({ ...prev, [i]: e.target.value }))}
                      placeholder="Pedir ajuste..."
                    />
                    <button type="button" disabled={busy} onClick={() => handleEditGenerated(i)} className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${subtleBtn}`}>
                      Ajustar
                    </button>
                  </div>
                </div>
              ))}

              <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                <label className="mb-1 block text-xs font-semibold text-slate-700 dark:text-[#9BA3B0]">Baralho de destino</label>
                <input className={`mb-3 w-full rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`} value={deckDest} onChange={(e) => setDeckDest(e.target.value)} />
                <div className="flex flex-wrap gap-2">
                  <button type="button" disabled={busy} onClick={handleSendDirect} className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                    <Send className="h-3.5 w-3.5" />
                    Enviar ao Anki Desktop
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      runGuarded(async () => {
                        clearFeedback();
                        try {
                          const r = await api.enqueueNew(genCards, deckDest);
                          onQueueChange();
                          setOkMsg(`${r.added} card(s) salvo(s) na Fila Mobile.`);
                        } catch (e) {
                          setError((e as Error).message);
                        }
                      })
                    }
                    className={`rounded-xl border px-3.5 py-2 text-xs font-medium disabled:opacity-50 ${subtleBtn}`}
                  >
                    Salvar na Fila Mobile
                  </button>
                  <button type="button" disabled={busy} onClick={() => handleExportStrict(true)} className={`inline-flex items-center gap-1 rounded-xl border px-3.5 py-2 text-xs font-medium disabled:opacity-50 ${subtleBtn}`}>
                    <Download className="h-3.5 w-3.5" />
                    Baixar .txt AnkiDroid
                  </button>
                  <button type="button" disabled={busy} onClick={() => handleExportStrict(false)} className={`rounded-xl border px-3.5 py-2 text-xs font-medium disabled:opacity-50 ${subtleBtn}`}>
                    Ver bloco |
                  </button>
                </div>

                {exportNote && <p className="mt-2 text-xs text-amber-600 dark:text-amber-300">{exportNote}</p>}

                {exportText && (
                  <div className="mt-3">
                    <div className="mb-1 flex items-center justify-between text-xs text-slate-500 dark:text-[#9BA3B0]">
                      <span>1 card por linha · separador exclusivo ` | `</span>
                      <button type="button" onClick={() => navigator.clipboard.writeText(exportText)} className="inline-flex items-center gap-1 font-semibold text-sky-600 dark:text-sky-400">
                        <Clipboard className="h-3 w-3" /> Copiar tudo
                      </button>
                    </div>
                    <pre className={`max-h-56 overflow-auto rounded-lg border p-3 font-mono text-xs ${inputSurface}`}>{exportText}</pre>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {sub === "colecao" && (
        <AnkiCollectionBrowser
          dark={cardDark}
          ankiUrl={ankiUrl}
          onCardsUpdated={handleCollectionCardsUpdated}
          onQueueChange={onQueueChange}
        />
      )}

      {sub === "reciclar" && (
        <div className="space-y-4">
          {!acervoSummary ? (
            <div className={`rounded-2xl border p-6 shadow-2xs ${cardSurface}`}>
              <p className="mb-3 text-xs text-slate-600 dark:text-[#9BA3B0]">
                O acervo completo só é carregado sob demanda para manter a navegação instantânea.
              </p>
              <button type="button" disabled={busy} onClick={() => loadAcervo("", "todos", true)} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                {busy ? "Carregando acervo..." : "Carregar acervo da nuvem"}
              </button>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className={`rounded-xl border p-3.5 ${cardSurface}`}>
                  <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Total</div>
                  <div className="mt-1 text-xl font-bold tabular-nums">{acervoSummary.total}</div>
                </div>
                <div className={`rounded-xl border p-3.5 ${cardSurface}`}>
                  <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Longos (&gt; 580)</div>
                  <div className="mt-1 text-xl font-bold tabular-nums">{acervoSummary.issue_counts.LONG_TOTAL || 0}</div>
                </div>
                <div className={`rounded-xl border p-3.5 ${cardSurface}`}>
                  <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">HTML quebrado</div>
                  <div className="mt-1 text-xl font-bold tabular-nums">{acervoSummary.issue_counts.UNBALANCED_HTML || 0}</div>
                </div>
                <div className={`rounded-xl border p-3.5 ${cardSurface}`}>
                  <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Sem tags</div>
                  <div className="mt-1 text-xl font-bold tabular-nums">{acervoSummary.issue_counts.NO_TAGS || 0}</div>
                </div>
              </div>

              <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                <div className="mb-3 flex flex-wrap gap-2">
                  <div className="relative min-w-[200px] flex-1">
                    <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400 dark:text-[#7D8590]" />
                    <input className={`w-full rounded-xl border py-2 pr-3 pl-9 text-xs ${inputSurface}`} value={recQuery} onChange={(e) => setRecQuery(e.target.value)} placeholder="Busca rápida FTS5..." />
                  </div>
                  <select className={`rounded-xl border px-3 py-2 text-xs ${inputSurface}`} value={recFiltro} onChange={(e) => setRecFiltro(e.target.value)}>
                    <option value="todos" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Todos</option>
                    <option value="longos" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Longos (&gt; 500 chars)</option>
                    <option value="curtos" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Curtos (&lt; 120 chars)</option>
                    <option value="html_quebrado" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">HTML quebrado</option>
                    <option value="com_imagem" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Com imagem</option>
                    <option value="sem_tags" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Sem tags</option>
                  </select>
                  <button type="button" disabled={busy} onClick={() => loadAcervo(recQuery, recFiltro, false)} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">Filtrar</button>
                </div>

                {recItems.length > 0 && (
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    {recItems.slice(0, 12).map((it) => {
                      const active = it.index === recSelIdx;
                      return (
                        <button
                          key={it.index}
                          type="button"
                          onClick={() => {
                            setRecSelIdx(it.index);
                            setRecCand(null);
                            setRecPerguntas([]);
                            setRecSnippet("");
                            setRecSnippetMode(false);
                            setRecDraftSnippet("");
                            setRecDraftSnippetMode(false);
                          }}
                          className={`rounded-xl border p-3.5 text-left transition ${
                            active
                              ? "border-sky-600 bg-sky-50/40 ring-1 ring-sky-200 dark:border-sky-500 dark:bg-sky-950/30 dark:ring-sky-700"
                              : cardSurface
                          }`}
                        >
                          <div className="mb-1.5 flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded-md bg-sky-500/15 px-2 py-0.5 text-[11px] font-bold tabular-nums text-sky-600 dark:text-sky-400">
                                #{it.index}
                              </span>
                              <span className="rounded-md bg-slate-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider tabular-nums text-slate-600 dark:text-[#9BA3B0]">
                                {it.total_len} chars
                              </span>
                              {it.has_image && <ImageIcon className="h-3.5 w-3.5 text-amber-500" />}
                            </div>
                            <span className="inline-flex items-center gap-0.5 text-xs font-semibold text-sky-600 dark:text-sky-400">
                              Abrir <ArrowRight className="h-3 w-3" />
                            </span>
                          </div>
                          <div className="line-clamp-2 text-xs font-medium">{it.preview || "(Frente apenas com imagem)"}</div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              <details className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                <summary className="cursor-pointer text-xs font-semibold">Detectar possíveis duplicados (trigramas)</summary>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    runGuarded(async () => {
                      try {
                        setDups((await api.acervoDuplicates()).pairs);
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    })
                  }
                  className={`mt-2 rounded-lg border px-3 py-1.5 text-xs font-medium disabled:opacity-50 ${subtleBtn}`}
                >
                  Buscar duplicados (≥ 85%)
                </button>
                <div className="mt-2 space-y-1">
                  {dups.map((p, i) => (
                    <div key={i} className="text-xs text-slate-600 dark:text-[#9BA3B0]">
                      <strong className="tabular-nums text-slate-900 dark:text-[#F0F6FC]">{Math.round(p.similarity * 100)}%</strong> · #{p.index_a}: {p.preview_a} || #{p.index_b}: {p.preview_b}
                    </div>
                  ))}
                </div>
              </details>

              {selectedRec && (
                <div className={`rounded-2xl border p-3.5 sm:p-4 shadow-2xs ${cardSurface}`}>
                  <div className="mb-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] font-semibold text-slate-500 dark:text-[#9BA3B0]">Modo de geração</span>
                      <StudyModeSelector value={studyMode} onChange={updateStudyMode} disabled={busy} />
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => runRecOptimize()}
                        className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-sky-600 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-sky-700 disabled:opacity-50"
                      >
                        {busy ? "Melhorando card..." : "✨ Melhorar o card"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setRecSnippetMode((v) => !v)}
                        className={`rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                          recSnippetMode || recSnippet.trim()
                            ? "border-amber-500/60 bg-amber-50 text-amber-800 dark:border-amber-400/40 dark:bg-amber-950/50 dark:text-amber-200"
                            : subtleBtn
                        }`}
                      >
                        ✂️ Alterar trecho específico
                      </button>
                      <button
                        type="button"
                        disabled={busy || !selectedRec}
                        onClick={() => {
                          if (!selectedRec) return;
                          const base = recCand ? { ...selectedRec.card, frente: recCand.frente, verso: recCand.verso, tags: recCand.tags?.length ? recCand.tags : selectedRec.card.tags || [] } : selectedRec.card;
                          setSplitTarget({ mode: "recycle", card: base, origIdx: selectedRec.index });
                        }}
                        className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${
                          "border-violet-500/45 bg-violet-500/10 text-violet-700 hover:bg-violet-500/20 dark:border-violet-400/40 dark:text-violet-200"
                        }`}
                      >
                        <Layers className="h-3.5 w-3.5" />
                        Fragmentar card
                      </button>
                    </div>
                    <AiStatusLine meta={aiMeta} running={aiRunning} onCancel={cancelAi} />

                    {recSnippet.trim() && (
                      <div className="flex items-center justify-between gap-2 rounded-lg border border-amber-300/70 bg-amber-50/90 px-2.5 py-1.5 text-[11px] text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/40 dark:text-amber-200">
                        <span className="truncate font-medium">
                          Trecho alvo: <strong>&ldquo;{recSnippet.trim()}&rdquo;</strong>
                        </span>
                        <button
                          type="button"
                          onClick={() => setRecSnippet("")}
                          className="shrink-0 rounded p-0.5 opacity-75 hover:opacity-100"
                          aria-label="Limpar trecho alvo"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    )}

                    {recSnippetMode && (
                      <input
                        className={`w-full rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                        value={recSnippet}
                        onChange={(e) => setRecSnippet(e.target.value)}
                        placeholder="Cole ou selecione no card o trecho exato a alterar..."
                      />
                    )}

                    <textarea rows={1}
                      className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`}
                      value={recInstr}
                      onChange={(e) => setRecInstr(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey && !busy) runRecOptimize();
                      }}
                      placeholder="Instrução adicional (opcional)"
                    />
                  </div>

                  <PerguntasCard perguntas={recPerguntas} loading={busy} onSubmit={(r) => runRecOptimize(r, false)} onSkip={() => runRecOptimize({}, true)} />

                  {recCand ? (
                    <div className="space-y-3">
                      <FlashcardV4Compare
                        original={selectedRec.card}
                        updated={recCand}
                        dark={cardDark}
                        onTextSelect={(txt) => setRecDraftSnippet(txt)}
                      />

                      <div className="space-y-2 rounded-xl border border-slate-200/80 bg-slate-50/70 p-2.5 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/60">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => setRecDraftSnippetMode((v) => !v)}
                            className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                              recDraftSnippetMode || recDraftSnippet.trim()
                                ? "border-amber-500/60 bg-amber-50 text-amber-800 dark:border-amber-400/40 dark:bg-amber-950/50 dark:text-amber-200"
                                : subtleBtn
                            }`}
                          >
                            ✂️ Alterar trecho específico
                          </button>
                          <span className="text-[10px] text-slate-500 dark:text-[#9BA3B0]">
                            Selecione texto no preview ou digite o ajuste
                          </span>
                        </div>

                        {recDraftSnippet.trim() && (
                          <div className="flex items-center justify-between gap-2 rounded-lg border border-amber-300/70 bg-amber-50/90 px-2.5 py-1 text-[11px] text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/40 dark:text-amber-200">
                            <span className="truncate font-medium">
                              Trecho alvo: <strong>&ldquo;{recDraftSnippet.trim()}&rdquo;</strong>
                            </span>
                            <button
                              type="button"
                              onClick={() => setRecDraftSnippet("")}
                              className="shrink-0 rounded p-0.5 opacity-75 hover:opacity-100"
                              aria-label="Limpar trecho alvo do preview"
                            >
                              <X className="h-3 w-3" />
                            </button>
                          </div>
                        )}

                        {recDraftSnippetMode && (
                          <textarea rows={1}
                            className={`w-full rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                            value={recDraftSnippet}
                            onChange={(e) => setRecDraftSnippet(e.target.value)}
                            placeholder="Cole ou selecione em 'Depois (V4)' o trecho a refinar..."
                          />
                        )}

                        <div className="flex gap-2">
                          <input
                            className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                            value={recRefino}
                            onChange={(e) => setRecRefino(e.target.value)}
                            placeholder="Refino fino..."
                          />
                          <button
                            type="button"
                            disabled={busy || (!recRefino.trim() && !recDraftSnippet.trim())}
                            onClick={() =>
                              runGuarded(async () => {
                                try {
                                  const env = await api.editCardSpec({
                                    card: recCand,
                                    frente: recCand.frente,
                                    verso: recCand.verso,
                                    trecho_selecionado: recDraftSnippet.trim(),
                                    instruction: recRefino.trim() || "Aprimorar cirurgicamente este trecho",
                                    study_mode: studyMode,
                                  }, aiOpts());
                                  setRecCand(env.dados.card);
                                  setRecRefino("");
                                  setRecDraftSnippet("");
                                  setRecDraftSnippetMode(false);
                                } catch (e) {
                                  setError((e as Error).message);
                                }
                              })
                            }
                            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold disabled:opacity-50 ${subtleBtn}`}
                          >
                            Refinar
                          </button>
                        </div>
                      </div>

                      <div className="flex flex-wrap justify-center gap-2">
                        <button type="button" disabled={busy} onClick={approveRec} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                          Aplicar / Salvar alteração
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setRecCand(null);
                            setRecDraftSnippet("");
                            setRecDraftSnippetMode(false);
                          }}
                          className={`rounded-xl border px-3.5 py-2 text-xs font-medium ${subtleBtn}`}
                        >
                          Descartar
                        </button>
                      </div>
                    </div>
                  ) : (
                    <FlashcardV4Preview
                      card={selectedRec.card}
                      dark={cardDark}
                      showBack
                      onTextSelect={(txt) => setRecSnippet(txt)}
                    />
                  )}
                  <CardAiChat
                    cardKey={`rec-${selectedRec.index}-${selectedRec.card.note_id ?? selectedRec.card.card_id ?? ""}`}
                    cardOriginal={selectedRec.card}
                    cardAtual={recCand ?? selectedRec.card}
                    trechoSelecionado={recDraftSnippet.trim() || recSnippet.trim()}
                    studyMode={studyMode}
                    initialNote={recAiNote}
                    initialNoteSeq={recAiNoteSeq}
                    onCardDraft={(newCard) =>
                      setRecCand({
                        ...newCard,
                        card_id: selectedRec.card.card_id,
                        note_id: selectedRec.card.note_id,
                        deck: selectedRec.card.deck,
                        tags: newCard.tags?.length ? newCard.tags : selectedRec.card.tags || [],
                      })
                    }
                  />
                </div>
              )}
            </>
          )}
        </div>
      )}

      {sub === "sync" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className={`rounded-xl border p-4 ${cardSurface}`}>
              <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Respostas pendentes</div>
              <div className="mt-1 text-2xl font-bold tabular-nums">{queue?.respostas_pendentes.length ?? "-"}</div>
            </div>
            <div className={`rounded-xl border p-4 ${cardSurface}`}>
              <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Edições pendentes</div>
              <div className="mt-1 text-2xl font-bold tabular-nums">{queue?.edicoes_pendentes.length ?? "-"}</div>
            </div>
            <div className={`rounded-xl border p-4 ${cardSurface}`}>
              <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Novos pendentes</div>
              <div className="mt-1 text-2xl font-bold tabular-nums">{queue?.novos_pendentes.length ?? "-"}</div>
            </div>
          </div>

          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="text-sm font-bold">1. Sincronização Completa ↔ Anki Desktop (1 clique)</div>
            <p className="mt-1 mb-3 text-xs text-slate-600 dark:text-[#9BA3B0]">
              Faz pré-sync no AnkiWeb, resolve automaticamente conflitos entre Site e AnkiDroid comparando o horário real da última ação (sem duplicar revisões), aplica vencimentos exatos e atualiza agenda + coleção completa.
            </p>
            <div className="mb-3 flex flex-wrap items-center gap-2 rounded-xl border border-slate-200/80 bg-slate-50/70 px-3 py-2 text-xs dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0E1117]/60">
              <span className="font-semibold text-slate-700 dark:text-[#C9D1D9]">Conflito Site × AnkiDroid:</span>
              <select
                aria-label="Política de resolução de conflitos"
                className={`min-w-[240px] flex-1 rounded-lg border px-2.5 py-1.5 text-xs ${inputSurface}`}
                value={conflictStrategy}
                onChange={(e) => {
                  const val = e.target.value as SyncConflictStrategy;
                  setConflictStrategy(val);
                  try {
                    localStorage.setItem(SYNC_CONFLICT_STRATEGY_KEY, val);
                  } catch {
                    // ignore
                  }
                }}
              >
                <option value="last_write_wins" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">
                  Ação mais recente vence (Recomendado — sem duplicar)
                </option>
                <option value="site_wins" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">
                  Sempre priorizar alterações do Site
                </option>
                <option value="anki_wins" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">
                  Sempre priorizar revisões/edições do AnkiDroid/PC
                </option>
              </select>
            </div>
            <div className="flex flex-wrap gap-2">
              <input className={`min-w-[200px] flex-1 rounded-xl border px-3 py-2 text-xs ${inputSurface}`} value={syncDeck} onChange={(e) => setSyncDeck(e.target.value)} />
              <button
                type="button"
                disabled={busy}
                onClick={handleFullOneClickSync}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {busy ? "Sincronizando..." : "Sync completo (Fila + Agenda + Coleção)"}
              </button>
              <button
                type="button"
                disabled={busy || !queue || queue.respostas_pendentes.length + queue.edicoes_pendentes.length + queue.novos_pendentes.length === 0}
                onClick={handleOneClickSync}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-40"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {busy ? "Sincronizando..." : "Só enviar fila"}
              </button>
            </div>
            {syncReport && (
              <div
                className={`mt-3 rounded-xl border p-3 text-xs ${
                  syncReport.failedCount > 0
                    ? "border-amber-300 bg-amber-50/90 text-amber-950 dark:border-amber-500/40 dark:bg-amber-950/40 dark:text-amber-100"
                    : "border-emerald-300 bg-emerald-50/90 text-emerald-950 dark:border-emerald-500/40 dark:bg-emerald-950/40 dark:text-emerald-100"
                }`}
              >
                <div className="flex items-center gap-2 font-bold">
                  {syncReport.failedCount > 0 ? (
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                  ) : (
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                  )}
                  <span>{syncReport.summaryLine}</span>
                </div>
                {syncReport.failures.length > 0 && (
                  <ul className="mt-2 space-y-1 pl-6 text-[11px] list-disc">
                    {syncReport.failures.map((f, i) => (
                      <li key={i}>
                        <strong>{f.label}:</strong> {f.reason}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {syncLogs.length > 0 && <pre className={`mt-3 rounded-lg border p-3 font-mono text-xs ${inputSurface}`}>{syncLogs.join("\n")}</pre>}
          </div>

          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="mb-3 text-sm font-bold">2. Puxar agenda de hoje (Anki Desktop → Nuvem em 1 clique)</div>
            <div className="flex flex-wrap gap-2">
              <select className={`min-w-[200px] flex-1 rounded-xl border px-3 py-2 text-xs ${inputSurface}`} value={pullDeck} onChange={(e) => setPullDeck(e.target.value)}>
                <option value="ALL" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Todos os baralhos</option>
                {localDecks.map((d) => (
                  <option key={d} value={d} className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">
                    {d}
                  </option>
                ))}
              </select>
              <button type="button" disabled={busy} onClick={handleOneClickPullAgenda} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                {busy ? "Puxando..." : "Puxar is:due para o celular"}
              </button>
            </div>
          </div>

          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="mb-2 text-sm font-bold">3. Atualizar acervo pesquisável (.apkg ou .json)</div>
            <input
              type="file"
              accept=".apkg,.json"
              className="w-full text-xs text-slate-600 file:mr-2.5 file:rounded-lg file:border-0 file:bg-slate-100 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-slate-700 dark:text-[#9BA3B0] dark:file:bg-[#1F2630] dark:file:text-[#F0F6FC]"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                await runGuarded(async () => {
                  clearFeedback();
                  try {
                    const r = await api.acervoImport(f);
                    setAcervoSummary(null);
                    setOkMsg(`Acervo importado com ${r.count} cards.`);
                  } catch (err) {
                    setError((err as Error).message);
                  }
                });
              }}
            />
          </div>

          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="mb-1 text-sm font-bold">4. Restaurar imagens antigas (1 clique via Anki Desktop)</div>
            <p className="mb-3 text-xs text-slate-600 dark:text-[#9BA3B0]">
              Busca automaticamente no seu Anki Desktop apenas as imagens quebradas dos seus cards, sobe para a nuvem e corrige os links. 
              <strong>Nenhum texto, tag ou revisão SM-2 é alterado.</strong>
            </p>
            <button
              type="button"
              disabled={mediaBusy || busy}
              onClick={async () => {
                setMediaBusy(true);
                setMediaProgress("Verificando imagens quebradas...");
                clearFeedback();
                try {
                  const info = await api.listMissingMedia();
                  if (!info.missing_files.length) {
                    setOkMsg("Nenhuma imagem quebrada encontrada nos seus cards.");
                    return;
                  }
                  const total = info.missing_files.length;
                  const batch: Array<{ filename: string; base64: string }> = [];
                  let uploadedTotal = 0;
                  let cardsAg = 0;
                  let cardsAc = 0;

                  for (let i = 0; i < total; i++) {
                    const filename = info.missing_files[i];
                    setMediaProgress(`Puxando do Anki Desktop (${i + 1}/${total})...`);
                    try {
                      const b64 = await ankiLocalCall<string | false>(ankiUrl, "retrieveMediaFile", { filename }, 15000);
                      if (typeof b64 === "string" && b64.length > 0) {
                        batch.push({ filename, base64: b64 });
                      }
                    } catch {
                      // arquivo ausente no Anki local, segue para o proximo
                    }
                    if (batch.length >= 6 || i === total - 1) {
                      if (batch.length > 0) {
                        setMediaProgress(`Salvando imagens na nuvem (${i + 1}/${total})...`);
                        const res = await api.restoreMediaBatch(batch.splice(0, batch.length));
                        uploadedTotal += res.uploaded;
                        cardsAg = Math.max(cardsAg, res.cards_agenda);
                        cardsAc = Math.max(cardsAc, res.cards_acervo);
                      }
                    }
                  }

                  if (uploadedTotal === 0) {
                    setError("Não foi possível puxar as imagens. Abra o Anki Desktop no computador com o AnkiConnect ativo e tente novamente.");
                  } else {
                    setOkMsg(`Pronto! ${uploadedTotal} imagem(ns) restaurada(s) em 1 clique. Recarregue a página para visualizar.`);
                  }
                } catch (err) {
                  setError((err as Error).message || "Falha ao restaurar imagens via Anki Desktop.");
                } finally {
                  setMediaBusy(false);
                  setMediaProgress("");
                }
              }}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {mediaBusy ? (mediaProgress || "Restaurando...") : "Restaurar imagens quebradas agora"}
            </button>

            <details className="mt-3 rounded-xl border border-slate-200/80 px-3 py-2 text-xs dark:border-slate-800">
              <summary className="cursor-pointer font-medium text-slate-600 dark:text-[#9BA3B0]">
                Alternativa manual (sem Anki Desktop): enviar .apkg ou .zip
              </summary>
              <div className="mt-2.5 space-y-2">
                <input
                  type="file"
                  accept=".apkg,.zip"
                  disabled={mediaBusy}
                  className="w-full text-xs text-slate-600 file:mr-2.5 file:rounded-lg file:border-0 file:bg-slate-100 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-slate-700 dark:text-[#9BA3B0] dark:file:bg-[#1F2630] dark:file:text-[#F0F6FC]"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    setMediaFile(f);
                    setMediaPreview(null);
                    setMediaBusy(true);
                    clearFeedback();
                    try {
                      const res = await api.restoreApkgMedia(f, true);
                      setMediaPreview(res);
                    } catch (err) {
                      setError((err as Error).message);
                    } finally {
                      setMediaBusy(false);
                    }
                  }}
                />
                {mediaPreview && (
                  <div className="space-y-2 rounded-lg border border-slate-300/70 bg-slate-50/80 p-2.5 dark:border-slate-700 dark:bg-slate-900/60">
                    {mediaPreview.message ? (
                      <div className="text-amber-700 dark:text-amber-300">{mediaPreview.message}</div>
                    ) : (
                      <>
                        <div className="font-semibold">
                          Prévia: {mediaPreview.matched_files} imagem(ns) encontrada(s) neste arquivo
                        </div>
                        {mediaPreview.matched_files > 0 && mediaFile && (
                          <button
                            type="button"
                            disabled={mediaBusy}
                            onClick={async () => {
                              setMediaBusy(true);
                              clearFeedback();
                              try {
                                const applied = await api.restoreApkgMedia(mediaFile, false);
                                setMediaPreview(null);
                                setMediaFile(null);
                                setOkMsg(`Restauradas ${applied.uploaded} imagem(ns). Recarregue a página para ver.`);
                              } catch (err) {
                                setError((err as Error).message);
                              } finally {
                                setMediaBusy(false);
                              }
                            }}
                            className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                          >
                            Confirmar e restaurar {mediaPreview.matched_files} imagem(ns)
                          </button>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>
            </details>
          </div>
        </div>
      )}

      <SplitCardModal
        open={Boolean(splitTarget)}
        card={splitTarget?.card ?? null}
        originalIndex={splitTarget?.origIdx}
        availableDecks={Array.from(new Set([...(localDecks), ...agendaCards.map((c) => c.deck || "").filter(Boolean)]))}
        studyMode={studyMode}
        dark={dark}
        onClose={() => setSplitTarget(null)}
        onApplied={(res: SplitApplyResult, ctx: { acao_original: SplitOriginalAction; firstCard: SplitGeneratedCard | null }) => {
          if (!splitTarget) return;
          const avisoExtra = res.avisos?.length ? ` · ${res.avisos.join(" ")}` : "";
          if (splitTarget.mode === "review") {
            if (ctx.acao_original === "suspend") {
              handleCollectionCardsUpdated([{ ...splitTarget.card, suspended: true }]);
              setRevealed(false);
              setRevOptDraft(null);
              setOkMsg(`Card original suspenso · ${res.added_new} novo(s) card(s) na fila do Anki.${avisoExtra}`);
            } else if (ctx.acao_original === "replace" && ctx.firstCard) {
              const updatedCard: AgendaCard = {
                ...splitTarget.card,
                frente: ctx.firstCard.frente,
                verso: ctx.firstCard.verso,
                tags: ctx.firstCard.tags?.length ? ctx.firstCard.tags : splitTarget.card.tags || [],
                deck: ctx.firstCard.deck || splitTarget.card.deck,
                origem: ctx.firstCard.origem || splitTarget.card.origem,
              };
              handleCollectionCardsUpdated([updatedCard]);
              setRevealed(false);
              setRevOptDraft(null);
              setOkMsg(`Original substituído pelo 1º fragmento · ${res.added_new} novo(s) card(s) na fila do Anki.${avisoExtra}`);
            } else {
              setOkMsg(`Original mantido · ${res.added_new} novo(s) card(s) na fila do Anki.${avisoExtra}`);
            }
          } else {
            if (ctx.acao_original === "suspend") {
              setRecItems((prev) =>
                prev.map((it) =>
                  it.index === splitTarget.origIdx
                    ? { ...it, card: { ...it.card, suspended: true } }
                    : it
                )
              );
              if (splitTarget.card.card_id || splitTarget.card.note_id) {
                handleCollectionCardsUpdated([{ ...splitTarget.card, suspended: true }]);
              }
              setOkMsg(`Card original suspenso · ${res.added_new} novo(s) card(s) na fila do Anki.${avisoExtra}`);
            } else if (ctx.acao_original === "replace" && ctx.firstCard) {
              const updatedCard: V4Card = {
                ...splitTarget.card,
                frente: ctx.firstCard.frente,
                verso: ctx.firstCard.verso,
                tags: ctx.firstCard.tags?.length ? ctx.firstCard.tags : splitTarget.card.tags || [],
                deck: ctx.firstCard.deck || splitTarget.card.deck,
                origem: ctx.firstCard.origem || splitTarget.card.origem,
              };
              setRecItems((prev) =>
                prev.map((it) => (it.index === splitTarget.origIdx ? { ...it, card: updatedCard } : it))
              );
              saveCachedAcervoEdit(splitTarget.origIdx, updatedCard);
              setRecCand(null);
              setOkMsg(`Original substituído pelo 1º fragmento · ${res.added_new} novo(s) card(s) na fila do Anki.${avisoExtra}`);
            } else {
              setOkMsg(`Original mantido · ${res.added_new} novo(s) card(s) na fila do Anki.${avisoExtra}`);
            }
          }
          onQueueChange();
        }}
      />

    </div>
  );
}
