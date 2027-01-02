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
  ChevronDown,
  ChevronUp,
  Clock,
  CloudOff,
  Code2,
  Eye,
  Image as ImageIcon,
  Layers,
  Loader2,
  Maximize2,
  Minimize2,
  Moon,
  MoreHorizontal,
  Plus,
  Flame,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Trophy,
  Undo2,
  X,
  Zap,
} from "lucide-react";
import { AnkiCardStudio } from "../components/AnkiCardStudio";
import { AnkiCatchUpPanel } from "../components/AnkiCatchUpPanel";
import { AnkiCollectionBrowser } from "../components/AnkiCollectionBrowser";
import { AnkiDeckHome, type ActiveCatchUpBannerInfo } from "../components/AnkiDeckHome";
import { CardAiStudioPanel } from "../components/CardAiStudioPanel";
import { CardMediaField } from "../components/CardMediaField";
import { FlashcardV4Preview, type ReviewFeedbackFlash } from "../components/FlashcardV4Preview";
import { VisualCardField } from "../components/VisualCardField";
import {
  buildCatchUpPlan,
  createDefaultCatchUpConfig,
  getCatchUpStrategyMeta,
  prepareCatchUpForSave,
  recordCatchUpReviewOutcome,
  sanitizeCatchUpConfig,
  syncCatchUpDailySnapshot,
  undoCatchUpReviewOutcome,
} from "../lib/ankiCatchUp";
import {
  getAnkiDecks,
  normalizeDeckPath,
  normalizeTagList,
  pullCollectionFromAnki,
  pullDueTodayFromAnki,
  sendCollectionInChunks,
  syncMissingMediaFromAnki,
  syncQueueWithAnki,
  type SyncFailureDetail,
} from "../lib/ankiLocal";
import {
  addExtraAllowance,
  addSessionLapsedKey,
  applyCardOptimizationToAgenda,
  applyCollectionUpdatesToAgenda,
  buildFlexBatchQueueSnapshot,
  buildReviewQueue,
  cardHasImages,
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
  isCardAlreadyV4,
  isLearningCard,
  isNewCard,
  loadCachedAcervoEdits,
  loadCachedAgenda,
  loadFlexBatchPreoptEnabled,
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
  sanitizeCardHtml,
  sanitizeRoutineConfig,
  saveCachedAcervoEdit,
  saveCachedAgenda,
  saveFlexBatchPreoptEnabled,
  saveLapsedCardsState,
  saveRoutineConfig,
  selectNextFlexBatchCandidates,
  stripCardHtml,
  syncStudyDayRollover,
  type FutureScheduledEntry,
  type LapsedCardsState,
  type OfflineAnswerItem,
  type UndoHistoryEntry,
} from "../lib/ankiReview";
import {
  loadV4DraftsAsync,
  loadV4DraftsSync,
  saveV4DraftsPersistent,
  type V4DraftMap,
} from "../lib/v4DraftStore";
import { api, extractAiMeta, formatAiMeta, formatProviderLabel, isTransientNetworkError, type AiMeta, type StudyMode } from "../lib/api";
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
type ReviewView = "decks" | "session";

const DECK_ORDER_KEY = "estudos_v2_anki_deck_order";
const STUDY_MODE_KEY = "estudos_v2_anki_study_mode";
const SYNC_CONFLICT_STRATEGY_KEY = "estudos_v2_anki_conflict_strategy";

const CONTEXTUALIZAR_INSTRUCTION =
  "Contextualize este card no padrão Flashcard V4 para quem está revisando o tema do zero: " +
  "preserve a pergunta e a resposta direta no topo, adicione a trilha 📍 na frente (sem spoiler) e acrescente no rodapé do verso a gaveta recolhível <details> '🧭 Entender do zero (contexto & mapa do tema)' situando onde o assunto entra no quadro geral, o porquê fisiopatológico e o diferencial rápido.";

interface Props {
  isActive?: boolean;
  dark: boolean;
  focusMode?: boolean;
  onToggleFullscreen?: () => void;
  onActiveSessionChange?: (active: boolean) => void;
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

export function AnkiPage({
  isActive = true,
  dark,
  focusMode = false,
  onToggleFullscreen,
  onActiveSessionChange,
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
  const [createVisited, setCreateVisited] = useState(false);
  const [collectionVisited, setCollectionVisited] = useState(false);
  const [collectionRefreshSeq, setCollectionRefreshSeq] = useState(0);
  const [moreOpen, setMoreOpen] = useState(false);
  const [cardDark, setCardDark] = useState(dark);
  const [studyMode] = useState<StudyMode>(() => {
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
  const [limitsModalTab, setLimitsModalTab] = useState<"routine" | "catch_up">("routine");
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
  const [bgReturnKeys, setBgReturnKeys] = useState<string[]>([]);
  const [bgImprovingKeys, setBgImprovingKeys] = useState<string[]>([]);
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

  const [revAiPanelOpen, setRevAiPanelOpen] = useState(false);
  const [revOptInstr, setRevOptInstr] = useState("");
  const [revOptDraft, setRevOptDraft] = useState<V4Card | null>(null);
  const [revAiNote, setRevAiNote] = useState("");
  const [revAiNoteSeq, setRevAiNoteSeq] = useState(0);
  const [revPerguntas, setRevPerguntas] = useState<PerguntaPendente[]>([]);
  const [revSnippetMode, setRevSnippetMode] = useState(false);
  const [revSnippet, setRevSnippet] = useState("");
  const [revEditOpen, setRevEditOpen] = useState(false);
  const [revEditMode, setRevEditMode] = useState<"visual" | "html">("visual");
  const [revEditSyncVer, setRevEditSyncVer] = useState(1);
  const [revEditDeck, setRevEditDeck] = useState("");
  const [revEditTags, setRevEditTags] = useState("");
  const [revEditFront, setRevEditFront] = useState("");
  const [revEditBack, setRevEditBack] = useState("");
  const [revEditSaving, setRevEditSaving] = useState(false);
  const [revEditError, setRevEditError] = useState("");

  // Reciclar
  const [acervoSummary, setAcervoSummary] = useState<{ total: number; issue_counts: Record<string, number> } | null>(null);
  const [recQuery, setRecQuery] = useState("");
  const [recFiltro, setRecFiltro] = useState("todos");
  const [recItems, setRecItems] = useState<Array<{ index: number; total_len: number; has_image: boolean; preview: string; card: V4Card }>>([]);
  const [recSelIdx, setRecSelIdx] = useState<number | null>(null);
  const [recAiPanelOpen, setRecAiPanelOpen] = useState(false);
  const [recMedImgOpen, setRecMedImgOpen] = useState(false);
  const [recInstr, setRecInstr] = useState("");
  const [recCand, setRecCand] = useState<V4Card | null>(null);
  const [recAiNote, setRecAiNote] = useState("");
  const [recAiNoteSeq, setRecAiNoteSeq] = useState(0);
  const [recPerguntas, setRecPerguntas] = useState<PerguntaPendente[]>([]);
  const [recSnippetMode, setRecSnippetMode] = useState(false);
  const [recSnippet, setRecSnippet] = useState("");
  const [dups, setDups] = useState<Array<{ index_a: number; index_b: number; similarity: number; preview_a: string; preview_b: string }>>([]);

  const resetReviewCardUiState = useCallback(() => {
    setRevAiPanelOpen(false);
    setRevOptInstr("");
    setRevOptDraft(null);
    setRevAiNote("");
    setRevPerguntas([]);
    setRevSnippet("");
    setRevSnippetMode(false);
    setAiMeta(null);
  }, []);

  const resetRecycleCardUiState = useCallback(() => {
    setRecAiPanelOpen(false);
    setRecInstr("");
    setRecCand(null);
    setRecAiNote("");
    setRecPerguntas([]);
    setRecSnippet("");
    setRecSnippetMode(false);
    setAiMeta(null);
  }, []);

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
        const cleanSynced = sanitizeRoutineConfig(syncedRoutineConfig);
        if (Object.keys(prev.by_deck).length > 0) {
          if (!prev.catch_up && cleanSynced.catch_up) {
            return saveRoutineConfig({ ...prev, catch_up: cleanSynced.catch_up });
          }
          return prev;
        }
        return saveRoutineConfig(cleanSynced);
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
      setCreateVisited(true);
      setSub("criar");
    }
  }, [prefillText]);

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
        list = copy;
      }
    }
    if (bgReturnKeys.length && list.length > 1) {
      const returnOrder = new Map(bgReturnKeys.map((k, idx) => [k, idx]));
      const head = list[0];
      const returning: typeof list = [];
      const rest: typeof list = [];
      for (let i = 1; i < list.length; i++) {
        const item = list[i];
        if (returnOrder.has(item.reviewKey)) returning.push(item);
        else rest.push(item);
      }
      if (returning.length) {
        returning.sort((a, b) => (returnOrder.get(a.reviewKey) ?? 0) - (returnOrder.get(b.reviewKey) ?? 0));
        list = [head, ...returning, ...rest];
      }
    }
    return list;
  }, [rawReviewQueue, skippedKeys, pinnedUndoKey, bgReturnKeys]);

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

  // === Lote sequencial Flex em background (toggle ativável + rastreio visual + fila manual "Marcar p/ lote") ===
  const [flexBatchEnabled, setFlexBatchEnabled] = useState<boolean>(() => loadFlexBatchPreoptEnabled());
  const [batchDraftsByKey, setBatchDraftsByKey] = useState<V4DraftMap>(() => loadV4DraftsSync());
  const draftsHydratedRef = useRef(false);
  useEffect(() => {
    let active = true;
    void loadV4DraftsAsync().then((loaded) => {
      if (!active) return;
      draftsHydratedRef.current = true;
      if (Object.keys(loaded).length > 0) {
        setBatchDraftsByKey((prev) => ({ ...loaded, ...prev }));
      }
    });
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    if (!draftsHydratedRef.current && Object.keys(batchDraftsByKey).length === 0) return;
    saveV4DraftsPersistent(batchDraftsByKey);
  }, [batchDraftsByKey]);
  const [batchRunning, setBatchRunning] = useState(false);
  const [batchAutoPausedOnError, setBatchAutoPausedOnError] = useState(false);
  const [batchInFlightKeys, setBatchInFlightKeys] = useState<string[]>([]);
  const [batchErrorByKey, setBatchErrorByKey] = useState<Record<string, string>>({});
  const [batchPanelOpen, setBatchPanelOpen] = useState(false);
  const [batchLastRunInfo, setBatchLastRunInfo] = useState<{
    readyCount: number;
    requestedCount: number;
    elapsedS?: number;
    model?: string;
    providerLabel?: string;
    costUsd?: number;
    error?: string;
  } | null>(null);
  const [manualBatchQueue, setManualBatchQueue] = useState<Array<{ reviewKey: string; card: V4Card }>>([]);
  const [previousCardByKey, setPreviousCardByKey] = useState<Record<string, AgendaCard>>({});
  const [viewingOriginalKey, setViewingOriginalKey] = useState<string | null>(null);
  const batchInFlightKeysRef = useRef<Set<string>>(new Set());
  const batchFailedKeysRef = useRef<Set<string>>(new Set());
  const batchBusyRef = useRef(false);
  const batchAbortRef = useRef<AbortController | null>(null);

  const toggleFlexBatchPreopt = useCallback(() => {
    setFlexBatchEnabled((prev) => {
      const next = !prev;
      saveFlexBatchPreoptEnabled(next);
      setBatchAutoPausedOnError(false);
      if (!next) {
        if (batchAbortRef.current) {
          batchAbortRef.current.abort();
          batchAbortRef.current = null;
        }
        batchInFlightKeysRef.current.clear();
        setBatchInFlightKeys([]);
        batchBusyRef.current = false;
        setBatchRunning(false);
      }
      return next;
    });
  }, []);

  const runFlexBatchForItems = useCallback(
    async (
      items: Array<{ reviewKey: string; card: V4Card }>,
      opts?: { skipAlreadyV4?: boolean; sourceLabel?: string }
    ) => {
      if (!items.length || batchBusyRef.current) return;
      const toSend = items
        .filter((it) => !cardHasImages(it.card) && !batchInFlightKeysRef.current.has(it.reviewKey))
        .slice(0, 5);
      if (!toSend.length) return;

      batchBusyRef.current = true;
      for (const it of toSend) {
        batchInFlightKeysRef.current.add(it.reviewKey);
        batchFailedKeysRef.current.delete(it.reviewKey);
      }
      setBatchInFlightKeys(Array.from(batchInFlightKeysRef.current));
      setBatchErrorByKey((prev) => {
        const next = { ...prev };
        let changed = false;
        for (const it of toSend) {
          if (next[it.reviewKey]) {
            delete next[it.reviewKey];
            changed = true;
          }
        }
        return changed ? next : prev;
      });
      setBatchRunning(true);

      const ctrl = new AbortController();
      batchAbortRef.current = ctrl;
      try {
        const env = await api.optimizeCardsBatchPreview(
          {
            cards: toSend.map((it) => ({
              ...it.card,
              tags: it.card.tags || [],
              batch_key: it.reviewKey,
            })),
            skip_already_v4: opts?.skipAlreadyV4 ?? true,
            study_mode: studyMode,
          },
          { signal: ctrl.signal }
        );
        const data = env.dados;
        const meta = extractAiMeta(env);
        const draftsMap = data?.drafts || {};
        const notasMap = data?.notas || {};
        const readyKeys = Object.keys(draftsMap);
        if (readyKeys.length > 0) {
          setBatchDraftsByKey((prev) => {
            const next = { ...prev };
            for (const k of readyKeys) {
              next[k] = {
                card: draftsMap[k],
                nota: notasMap[k] || "Pré-otimizado em lote Flex V4.",
                meta,
              };
            }
            return next;
          });
        }
        const skippedSet = new Set(data?.skipped_ids || []);
        const missingErrors: Record<string, string> = {};
        for (const it of toSend) {
          if (!draftsMap[it.reviewKey] && !skippedSet.has(it.reviewKey)) {
            batchFailedKeysRef.current.add(it.reviewKey);
            missingErrors[it.reviewKey] = "Sem retorno da IA neste lote";
          }
        }
        if (Object.keys(missingErrors).length > 0) {
          setBatchErrorByKey((prev) => ({ ...prev, ...missingErrors }));
        }
        setBatchLastRunInfo({
          readyCount: readyKeys.length,
          requestedCount: toSend.length,
          elapsedS: meta?.elapsed_s,
          model: meta?.model_used,
          providerLabel: meta ? formatProviderLabel(meta.provider, meta.service_tier) : undefined,
          costUsd: meta?.cost_usd,
        });
        if (readyKeys.length > 0) {
          setBatchAutoPausedOnError(false);
        }
      } catch (err) {
        const isAbort =
          err && typeof err === "object" && "name" in err && (err as { name?: string }).name === "AbortError";
        if (!isAbort) {
          const errText = err instanceof Error ? err.message : "Falha ao processar lote Flex.";
          const shortErr = errText.length > 110 ? `${errText.slice(0, 109)}…` : errText;
          const nextErrs: Record<string, string> = {};
          for (const it of toSend) {
            batchFailedKeysRef.current.add(it.reviewKey);
            nextErrs[it.reviewKey] = shortErr;
          }
          setBatchErrorByKey((prev) => ({ ...prev, ...nextErrs }));
          setBatchAutoPausedOnError(true);
          setBatchLastRunInfo({
            readyCount: 0,
            requestedCount: toSend.length,
            error: shortErr,
          });
        }
      } finally {
        for (const it of toSend) batchInFlightKeysRef.current.delete(it.reviewKey);
        setBatchInFlightKeys(Array.from(batchInFlightKeysRef.current));
        if (batchAbortRef.current === ctrl) batchAbortRef.current = null;
        batchBusyRef.current = false;
        setBatchRunning(false);
      }
    },
    [studyMode]
  );

  const batchInFlightSet = useMemo(
    () => new Set([...batchInFlightKeys, ...bgImprovingKeys]),
    [batchInFlightKeys, bgImprovingKeys]
  );
  const bgReturnSet = useMemo(() => new Set(bgReturnKeys), [bgReturnKeys]);

  const jumpToQueueCard = useCallback((reviewKey: string) => {
    setPinnedUndoKey(reviewKey);
    setBgReturnKeys((prev) => prev.filter((k) => k !== reviewKey));
    setSkippedKeys((prev) => prev.filter((k) => k !== reviewKey));
    setRevealed(false);
    setRevOptDraft(null);
    setRevAiPanelOpen(false);
    setBatchPanelOpen(false);
  }, []);

  const batchQueueSnapshot = useMemo(
    () =>
      buildFlexBatchQueueSnapshot(orderedReviewQueue, {
        alreadyDraftedKeys: batchDraftsByKey,
        inFlightKeys: batchInFlightSet,
        errorByKey: batchErrorByKey,
        windowSize: 10,
        lookahead: 48,
        minAutoBatchSize: 2,
        targetReadyBuffer: 6,
      }),
    [orderedReviewQueue, batchDraftsByKey, batchInFlightSet, batchErrorByKey]
  );

  // Dispara automaticamente em blocos de até 3 cards (thinking HIGH) até manter 2 sequências prontas à frente (buffer 6)
  // Pausa automaticamente após 1 erro de lote para não empilhar erros em cascata
  useEffect(() => {
    if (!flexBatchEnabled || batchAutoPausedOnError || sub !== "revisar" || reviewView !== "session") return;
    if (batchBusyRef.current || orderedReviewQueue.length <= 1) return;
    if (!batchQueueSnapshot.shouldAutoDispatch) return;
    const candidates = selectNextFlexBatchCandidates(orderedReviewQueue, {
      alreadyDraftedKeys: batchDraftsByKey,
      inFlightKeys: batchInFlightKeysRef.current,
      failedKeys: batchFailedKeysRef.current,
      maxBatchSize: 3,
      lookahead: 48,
    });
    if (candidates.length < 2) return;
    const timer = window.setTimeout(() => {
      void runFlexBatchForItems(
        candidates.map((c) => ({ reviewKey: c.reviewKey, card: { ...c.card, tags: c.card.tags || [] } })),
        { skipAlreadyV4: true, sourceLabel: "Pré-lote Flex" }
      );
    }, 900);
    return () => window.clearTimeout(timer);
  }, [
    flexBatchEnabled,
    batchAutoPausedOnError,
    sub,
    reviewView,
    orderedReviewQueue,
    batchDraftsByKey,
    batchQueueSnapshot.shouldAutoDispatch,
    runFlexBatchForItems,
  ]);

  // Cancela lote em andamento ao desmontar ou sair da revisão
  useEffect(() => {
    return () => {
      if (batchAbortRef.current) {
        batchAbortRef.current.abort();
        batchAbortRef.current = null;
      }
    };
  }, []);

  const curBatchDraft = curEntry ? batchDraftsByKey[curEntry.reviewKey] ?? null : null;
  const curHasImages = curEntry ? cardHasImages(curEntry.card) : false;
  const isCurMarkedForBatch = curEntry
    ? manualBatchQueue.some((m) => m.reviewKey === curEntry.reviewKey)
    : false;
  const readyBatchDraftsCount = batchQueueSnapshot.readyAhead + (curBatchDraft ? 1 : 0);

  const runNextPendingBatchNow = useCallback(() => {
    if (batchBusyRef.current) return;
    setBatchAutoPausedOnError(false);
    const candidates = selectNextFlexBatchCandidates(orderedReviewQueue, {
      alreadyDraftedKeys: batchDraftsByKey,
      inFlightKeys: batchInFlightKeysRef.current,
      failedKeys: batchFailedKeysRef.current,
      maxBatchSize: 3,
      lookahead: 48,
    });
    if (!candidates.length) return;
    void runFlexBatchForItems(
      candidates.map((c) => ({ reviewKey: c.reviewKey, card: { ...c.card, tags: c.card.tags || [] } })),
      { skipAlreadyV4: true, sourceLabel: "Lote Flex manual" }
    );
  }, [orderedReviewQueue, batchDraftsByKey, runFlexBatchForItems]);

  const retryFailedBatchCards = useCallback(() => {
    if (batchBusyRef.current) return;
    setBatchAutoPausedOnError(false);
    const erroredKeys = new Set(Object.keys(batchErrorByKey));
    if (erroredKeys.size === 0) return;
    for (const k of erroredKeys) batchFailedKeysRef.current.delete(k);
    setBatchErrorByKey({});
    const toRetry = orderedReviewQueue
      .slice(1, 25)
      .filter((entry) => erroredKeys.has(entry.reviewKey) && !cardHasImages(entry.card))
      .slice(0, 5);
    if (!toRetry.length) return;
    void runFlexBatchForItems(
      toRetry.map((c) => ({ reviewKey: c.reviewKey, card: { ...c.card, tags: c.card.tags || [] } })),
      { skipAlreadyV4: true, sourceLabel: "Reenvio lote Flex" }
    );
  }, [batchErrorByKey, orderedReviewQueue, runFlexBatchForItems]);

  const toggleMarkCurrentForBatch = useCallback(() => {
    if (!curEntry || cardHasImages(curEntry.card)) return;
    setManualBatchQueue((prev) => {
      const exists = prev.some((m) => m.reviewKey === curEntry.reviewKey);
      if (exists) {
        return prev.filter((m) => m.reviewKey !== curEntry.reviewKey);
      }
      const next = [...prev, { reviewKey: curEntry.reviewKey, card: { ...curEntry.card, tags: curEntry.card.tags || [] } }];
      if (next.length >= 5 && !batchBusyRef.current) {
        const toFlush = next.slice(0, 5);
        window.setTimeout(() => {
          void runFlexBatchForItems(toFlush, { skipAlreadyV4: false, sourceLabel: "Fila marcada Flex" });
        }, 50);
        return next.slice(5);
      }
      return next;
    });
  }, [curEntry, runFlexBatchForItems]);

  const flushManualBatchQueue = useCallback(() => {
    if (manualBatchQueue.length === 0 || batchBusyRef.current) return;
    const toFlush = manualBatchQueue.slice(0, 5);
    setManualBatchQueue((prev) => prev.slice(toFlush.length));
    void runFlexBatchForItems(toFlush, { skipAlreadyV4: false, sourceLabel: "Fila marcada Flex" });
  }, [manualBatchQueue, runFlexBatchForItems]);

  // === Otimizador em 2º plano para OUTRA área/baralho usando APENAS Gemini Grátis (custo R$ 0) ===
  const [freeBgDeck, setFreeBgDeck] = useState<string>("");
  const [freeBgLimit, setFreeBgLimit] = useState<number>(6); // 0 = todos da meta de hoje; padrão seguro = 6 cards (2 blocos de 3)
  const [freeBgActive, setFreeBgActive] = useState(false);
  const [freeBgRunning, setFreeBgRunning] = useState(false);
  const [freeBgDoneCount, setFreeBgDoneCount] = useState(0);
  const [freeBgError, setFreeBgError] = useState("");
  const [freeBgRetryCount, setFreeBgRetryCount] = useState(0);
  const [freeBgWaitNote, setFreeBgWaitNote] = useState("");
  const freeBgBusyRef = useRef(false);
  const freeBgAbortRef = useRef<AbortController | null>(null);
  const freeBgFailedRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (!freeBgDeck && areaSummaries.length > 0) {
      const first = areaSummaries.find((s) => s.pendingInGoal > 0)?.deck || areaSummaries[0]?.deck || "";
      if (first) setFreeBgDeck(first);
    }
  }, [freeBgDeck, areaSummaries]);

  // Garante estritamente apenas os cards da META DE HOJE (nunca os acumulados fora da meta)
  const freeBgQueue = useMemo(() => {
    if (!freeBgDeck) return [];
    const summary = areaSummaries.find((s) => s.deck === freeBgDeck);
    const todayQueue = buildReviewQueue(
      agendaCards,
      routineConfig,
      todayProgress.doneKeysByDeck,
      freeBgDeck,
      extraAllowance,
      {
        studyDayKey,
        futureScheduled,
      }
    );
    const goalCap = summary ? Math.max(0, summary.pendingInGoal) : todayQueue.length;
    return todayQueue.slice(0, goalCap);
  }, [agendaCards, areaSummaries, routineConfig, todayProgress.doneKeysByDeck, freeBgDeck, extraAllowance, studyDayKey, futureScheduled]);

  const freeBgStats = useMemo(() => {
    let eligible = 0;
    let ready = 0;
    for (const item of freeBgQueue) {
      if (batchDraftsByKey[item.reviewKey]) {
        ready += 1;
      } else if (
        !freeBgFailedRef.current.has(item.reviewKey) &&
        !cardHasImages(item.card) &&
        stripCardHtml(item.card.frente) &&
        !isCardAlreadyV4(item.card)
      ) {
        eligible += 1;
      }
    }
    return { eligible, ready, total: freeBgQueue.length };
  }, [freeBgQueue, batchDraftsByKey]);

  const freeBgEffectiveGoal = freeBgLimit > 0 ? freeBgLimit : freeBgStats.eligible + freeBgDoneCount;

  const stopFreeBgWorker = useCallback(() => {
    setFreeBgActive(false);
    setFreeBgRetryCount(0);
    setFreeBgWaitNote("");
    if (freeBgAbortRef.current) {
      freeBgAbortRef.current.abort();
      freeBgAbortRef.current = null;
    }
    freeBgBusyRef.current = false;
    setFreeBgRunning(false);
  }, []);

  useEffect(() => {
    if (!freeBgActive || !freeBgDeck) return;
    if (freeBgBusyRef.current) return;

    const remainingQuota = freeBgLimit > 0 ? Math.max(0, freeBgLimit - freeBgDoneCount) : 3;
    if (remainingQuota <= 0) {
      setFreeBgActive(false);
      setFreeBgWaitNote("");
      return;
    }

    const candidates = selectNextFlexBatchCandidates(
      [{ reviewKey: "__dummy__", card: { frente: "", verso: "", tags: [] } as V4Card }, ...freeBgQueue],
      {
        alreadyDraftedKeys: batchDraftsByKey,
        inFlightKeys: batchInFlightKeysRef.current,
        failedKeys: freeBgFailedRef.current,
        maxBatchSize: Math.min(3, remainingQuota),
        lookahead: freeBgQueue.length + 1,
      }
    );

    if (candidates.length === 0) {
      setFreeBgActive(false);
      setFreeBgWaitNote("");
      return;
    }

    const delayMs = freeBgRetryCount > 0 ? 20_000 : freeBgDoneCount > 0 ? 2_500 : 600;
    const timer = window.setTimeout(() => {
      if (freeBgBusyRef.current) return;
      freeBgBusyRef.current = true;
      setFreeBgRunning(true);
      setFreeBgWaitNote("");
      setFreeBgError("");
      const ctrl = new AbortController();
      freeBgAbortRef.current = ctrl;

      void api
        .optimizeCardsBatchPreview(
          {
            cards: candidates.map((c) => ({
              ...c.card,
              tags: c.card.tags || [],
              batch_key: c.reviewKey,
            })),
            skip_already_v4: true,
            study_mode: studyMode,
            free_only: true,
          },
          { signal: ctrl.signal }
        )
        .then((env) => {
          const draftsMap = env.dados?.drafts || {};
          const notasMap = env.dados?.notas || {};
          const meta = extractAiMeta(env);
          const readyKeys = Object.keys(draftsMap);
          if (readyKeys.length > 0) {
            setBatchDraftsByKey((prev) => {
              const next = { ...prev };
              for (const k of readyKeys) {
                next[k] = {
                  card: draftsMap[k],
                  nota: notasMap[k] || `Pré-otimizado grátis (${freeBgDeck})`,
                  meta,
                  source: "background",
                };
              }
              return next;
            });
            setFreeBgDoneCount((n) => n + readyKeys.length);
            setFreeBgRetryCount(0);
          }
          const skippedSet = new Set(env.dados?.skipped_ids || []);
          for (const it of candidates) {
            if (!draftsMap[it.reviewKey] && !skippedSet.has(it.reviewKey)) {
              freeBgFailedRef.current.add(it.reviewKey);
            }
          }
        })
        .catch((err) => {
          const isAbort =
            err && typeof err === "object" && "name" in err && (err as { name?: string }).name === "AbortError";
          if (!isAbort) {
            const msg = err instanceof Error ? err.message : "Pool grátis indisponível no momento.";
            const isTransient = /503|504|high demand|deadline|timeout|timed out|indispon|temporar/i.test(msg);
            if (isTransient && freeBgRetryCount < 2) {
              const nextTry = freeBgRetryCount + 1;
              setFreeBgRetryCount(nextTry);
              setFreeBgWaitNote(`Pico temporário no Google — tentando de novo em 20s (${nextTry}/2)…`);
            } else {
              setFreeBgError(msg.length > 100 ? `${msg.slice(0, 99)}…` : msg);
              setFreeBgRetryCount(0);
              setFreeBgWaitNote("");
              setFreeBgActive(false);
            }
          }
        })
        .finally(() => {
          if (freeBgAbortRef.current === ctrl) freeBgAbortRef.current = null;
          freeBgBusyRef.current = false;
          setFreeBgRunning(false);
        });
    }, delayMs);

    return () => window.clearTimeout(timer);
  }, [freeBgActive, freeBgDeck, freeBgLimit, freeBgDoneCount, freeBgRetryCount, freeBgQueue, batchDraftsByKey, studyMode, freeBgRunning]);

  const consumeCurBatchDraft = useCallback(
    (openPanel: boolean) => {
      if (!curEntry || !curBatchDraft) return;
      setRevOptDraft(curBatchDraft.card);
      setRevAiNote(curBatchDraft.nota || "Rascunho V4 gerado em lote Flex.");
      setRevAiNoteSeq((s) => s + 1);
      if (curBatchDraft.meta) setAiMeta(curBatchDraft.meta);
      if (openPanel) {
        setRevealed(true);
        setRevAiPanelOpen(true);
      }
      setBatchDraftsByKey((prev) => {
        const next = { ...prev };
        delete next[curEntry.reviewKey];
        return next;
      });
      setBgReturnKeys((prev) => prev.filter((k) => k !== curEntry.reviewKey));
    },
    [curEntry, curBatchDraft]
  );

  const discardCurBatchDraft = useCallback(() => {
    if (!curEntry) return;
    setBatchDraftsByKey((prev) => {
      const next = { ...prev };
      delete next[curEntry.reviewKey];
      return next;
    });
    setBgReturnKeys((prev) => prev.filter((k) => k !== curEntry.reviewKey));
  }, [curEntry]);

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
    resetReviewCardUiState();
    setFeedbackFlash(null);
    setReviewView("session");
  };

  const activeCatchUpPlan = useMemo(() => {
    if (!routineConfig.catch_up?.enabled) return null;
    return buildCatchUpPlan(agendaCards, routineConfig, todayProgress.doneKeysByDeck, extraAllowance, {
      lapsedKeys: lapsedState.carryoverKeys,
      learningDoneKeys: todayProgress.learningDoneKeys,
      futureScheduled,
      studyDayKey,
      serverDoneByDeck,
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
  ]);

  useEffect(() => {
    if (!activeCatchUpPlan || !agendaLoaded) return;
    syncCatchUpDailySnapshot(
      studyDayKey,
      activeCatchUpPlan.todayReviewTargetTotal,
      activeCatchUpPlan.diagnostics.doneReviewToday,
      activeCatchUpPlan.diagnostics.totalPendingReviews
    );
  }, [activeCatchUpPlan, agendaLoaded, studyDayKey]);

  const activeCatchUpBanner = useMemo<ActiveCatchUpBannerInfo | null>(() => {
    if (!activeCatchUpPlan) return null;
    const ad = activeCatchUpPlan.adaptation;
    const showAdaptation = ad.status !== "on_track" && Boolean(ad.headline);
    const adaptationTone: ActiveCatchUpBannerInfo["adaptationTone"] =
      ad.status === "ahead" ? "good" : ad.status === "high_lapse_warning" ? "warn" : "info";
    return {
      currentDayNumber: activeCatchUpPlan.currentDayNumber,
      totalPlanDays: activeCatchUpPlan.totalPlanDays,
      projectedClearDate: activeCatchUpPlan.projectedClearDate,
      strategyLabel: getCatchUpStrategyMeta(activeCatchUpPlan.config.strategy).shortLabel,
      todayReviewTargetTotal: activeCatchUpPlan.todayReviewTargetTotal,
      todayEstimatedMinutes: activeCatchUpPlan.todayEstimatedMinutes,
      isBacklogCleared: activeCatchUpPlan.isBacklogCleared,
      ...(showAdaptation ? { adaptationHeadline: ad.headline, adaptationTone } : {}),
    };
  }, [activeCatchUpPlan]);

  const openLimitsModal = (focusDeck: string | null = null, initialTab?: "routine" | "catch_up") => {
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
      ...(routineConfig.catch_up ? { catch_up: sanitizeCatchUpConfig(routineConfig.catch_up) } : {}),
    });
    setFocusedLimitArea(focusDeck);
    setLimitsModalTab(initialTab ?? "routine");
    setLimitsModalOpen(true);
  };

  const commitLimitsModal = (forceEnableCatchUp = false) => {
    const nextDraft: AnkiRoutineConfig = { ...draftRoutine };
    const candidateCatchUp = forceEnableCatchUp
      ? { ...(nextDraft.catch_up ?? createDefaultCatchUpConfig(studyDayKey)), enabled: true }
      : nextDraft.catch_up;
    if (candidateCatchUp) {
      let computedBaseline: number | undefined;
      if (candidateCatchUp.enabled) {
        const preview = buildCatchUpPlan(
          agendaCards,
          { ...nextDraft, catch_up: candidateCatchUp },
          todayProgress.doneKeysByDeck,
          extraAllowance,
          {
            lapsedKeys: lapsedState.carryoverKeys,
            learningDoneKeys: todayProgress.learningDoneKeys,
            futureScheduled,
            studyDayKey,
            serverDoneByDeck,
            ignoreSavedEndDate: true,
          }
        );
        computedBaseline = preview.todayReviewTargetTotal > 0 ? preview.todayReviewTargetTotal : undefined;
      }
      nextDraft.catch_up = prepareCatchUpForSave(
        candidateCatchUp,
        studyDayKey,
        routineConfig.catch_up,
        computedBaseline
      );
    }
    const saved = saveRoutineConfig(nextDraft);
    setRoutineConfig(saved);
    setLimitsModalOpen(false);
    setFocusedLimitArea(null);
    setOkMsg(
      saved.catch_up?.enabled
        ? "Modo Colocar em Dia ativo e agenda personalizada salva."
        : "Rotina e limites por área salvos."
    );
    onSaveRoutineConfig?.(saved);
  };

  const handleSaveLimitsModal = () => {
    commitLimitsModal(false);
  };

  const handleDisableCatchUp = () => {
    if (!routineConfig.catch_up?.enabled) return;
    const nextRoutine: AnkiRoutineConfig = {
      ...routineConfig,
      catch_up: { ...sanitizeCatchUpConfig(routineConfig.catch_up), enabled: false },
    };
    const saved = saveRoutineConfig(nextRoutine);
    setRoutineConfig(saved);
    setOkMsg("Modo Colocar em Dia desativado. Sua rotina normal foi restaurada.");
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

        if (routineConfig.catch_up?.enabled && !isNewCard(card) && !isLearningCard(card)) {
          recordCatchUpReviewOutcome(activeDayKey, isLapse);
        }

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
        resetReviewCardUiState();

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
    [curEntry, flushOfflineOutbox, futureScheduled, lapsedState, onQueueChange, resetReviewCardUiState, routineConfig.catch_up?.enabled, streak]
  );

  const undoLastAnswer = useCallback(async () => {
    if (undoStack.length === 0 || undoLockRef.current || answerLockRef.current || actionLockRef.current) return;
    undoLockRef.current = true;
    setBusy(true);
    try {
      clearFeedback();
      const last = undoStack[undoStack.length - 1];
      setUndoStack((prev) => prev.slice(0, -1));

      if (routineConfig.catch_up?.enabled && !last.isNew && !isLearningCard(last.card)) {
        undoCatchUpReviewOutcome(last.answeredAt, Boolean(last.wasLapse));
      }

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
      resetReviewCardUiState();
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
  }, [undoStack, onQueueChange, resetReviewCardUiState, routineConfig.catch_up?.enabled, showUndoToastMessage]);

  const skipCurrentCard = useCallback(() => {
    if (!curEntry || busy) return;
    const rk = curEntry.reviewKey;
    setPinnedUndoKey(null);
    setSkippedKeys((prev) => [...prev.filter((k) => k !== rk), rk]);
    setRevealed(false);
    resetReviewCardUiState();
  }, [curEntry, busy, resetReviewCardUiState]);

  useEffect(() => {
    if (sub === "criar") setCreateVisited(true);
    if (sub === "colecao") setCollectionVisited(true);
  }, [sub]);

  const [medImgOpen, setMedImgOpen] = useState(false);

  // Atalhos de teclado seguros durante a sessão de revisão (inclui Ctrl+Z / Cmd+Z)
  useEffect(() => {
    if (!isActive || sub !== "revisar" || reviewView !== "session" || limitsModalOpen || revEditOpen || medImgOpen || Boolean(splitTarget)) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable ||
          Boolean(target.closest('[contenteditable="true"]')))
      ) {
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
  }, [
    isActive,
    sub,
    reviewView,
    limitsModalOpen,
    revEditOpen,
    medImgOpen,
    splitTarget,
    curEntry,
    revealed,
    answerCurrent,
    undoLastAnswer,
    undoStack.length,
  ]);

  const [mediaFile, setMediaFile] = useState<File | null>(null);
  const [mediaPreview, setMediaPreview] = useState<RestoreApkgMediaResult | null>(null);
  const [mediaBusy, setMediaBusy] = useState(false);
  const [mediaProgress, setMediaProgress] = useState("");

  async function runRevOptimize(
    respostas?: Record<string, string>,
    forcar = false,
    extraOverride?: string
  ) {
    if (!curEntry) return;
    const instrText = extraOverride !== undefined ? extraOverride : revOptInstr;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const baseCard = { ...curEntry.card, tags: curEntry.card.tags || [] };
        const env = await api.optimizeCard(
          {
            card: baseCard,
            frente: baseCard.frente,
            verso: baseCard.verso,
            objetivo: "equilibrar",
            trecho_selecionado: revSnippet.trim(),
            instrucao_extra: instrText,
            study_mode: studyMode,
            respostas_usuario: respostas,
            forcar_continuar: forcar,
            prefer_openrouter: true,
          },
          aiOpts()
        );
        setRevPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setRevOptDraft(env.dados.card);
        if (env.dados.nota_ia?.trim()) {
          setRevAiNote(env.dados.nota_ia.trim());
          setRevAiNoteSeq((s) => s + 1);
        }
        setRevOptInstr("");
        setRevSnippet("");
        setRevSnippetMode(false);
        const lbl = aiLabel(env);
        if (env.dados.card) setOkMsg(`Rascunho pronto para revisão${lbl}`);
      } catch (e) {
        setError(aiErrMsg(e));
      }
    });
  }

  function runRevOptimizeInBackground() {
    if (!curEntry) return;
    const targetEntry = curEntry;
    const targetKey = targetEntry.reviewKey;
    const instrText = revOptInstr.trim();
    const snippetText = revSnippet.trim();
    const baseCard = { ...targetEntry.card, tags: targetEntry.card.tags || [] };

    // Avança imediatamente na fila sem bloquear o estudo
    setBgImprovingKeys((prev) => (prev.includes(targetKey) ? prev : [...prev, targetKey]));
    setBgReturnKeys((prev) => prev.filter((k) => k !== targetKey));
    setBatchErrorByKey((prev) => {
      if (!prev[targetKey]) return prev;
      const next = { ...prev };
      delete next[targetKey];
      return next;
    });
    setSkippedKeys((prev) => [...prev.filter((k) => k !== targetKey), targetKey]);
    if (pinnedUndoKey === targetKey) setPinnedUndoKey(null);
    setRevealed(false);
    setRevAiPanelOpen(false);
    setRevOptDraft(null);
    setRevOptInstr("");
    setRevSnippet("");
    setRevSnippetMode(false);
    setRevAiNote("");
    setOkMsg("Melhorando card em 2º plano — siga a fila; ele volta já no próximo (+1) quando terminar.");

    void api
      .optimizeCard({
        card: baseCard,
        frente: baseCard.frente,
        verso: baseCard.verso,
        objetivo: "equilibrar",
        trecho_selecionado: snippetText,
        instrucao_extra: instrText,
        study_mode: studyMode,
        forcar_continuar: true,
      })
      .then((env) => {
        const improved = env.dados?.card;
        if (!improved) {
          throw new Error(env.avisos?.[0] || "IA não retornou rascunho V4.");
        }
        const meta = extractAiMeta(env);
        setBatchDraftsByKey((prev) => ({
          ...prev,
          [targetKey]: {
            card: {
              ...improved,
              card_id: targetEntry.card.card_id,
              note_id: targetEntry.card.note_id,
              deck: targetEntry.card.deck,
              tags: improved.tags?.length ? improved.tags : targetEntry.card.tags || [],
            },
            nota: env.dados?.nota_ia?.trim() || "Melhorado em 2º plano.",
            meta,
            source: "background",
          },
        }));
        setSkippedKeys((prev) => prev.filter((k) => k !== targetKey));
        setBgReturnKeys((prev) => (prev.includes(targetKey) ? prev : [...prev, targetKey]));
        const lbl = aiLabel(env);
        setOkMsg(`Card pronto em 2º plano — volta no próximo da fila (+1)${lbl}`);
      })
      .catch((e) => {
        setBatchErrorByKey((prev) => ({ ...prev, [targetKey]: aiErrMsg(e) }));
        setError(`2º plano falhou: ${aiErrMsg(e)}`);
      })
      .finally(() => {
        setBgImprovingKeys((prev) => prev.filter((k) => k !== targetKey));
      });
  }

  async function handleContextualizeCurrentCard() {
    if (!curEntry) return;
    const targetEntry = curEntry;
    const baseCard: V4Card = revOptDraft
      ? {
          ...revOptDraft,
          card_id: targetEntry.card.card_id,
          note_id: targetEntry.card.note_id,
          deck: targetEntry.card.deck,
          tags: revOptDraft.tags?.length ? revOptDraft.tags : targetEntry.card.tags || [],
        }
      : {
          ...targetEntry.card,
          deck: targetEntry.card.deck,
          tags: targetEntry.card.tags || [],
        };
    const extraInstr = revOptInstr.trim();
    const combinedInstr = extraInstr
      ? `${CONTEXTUALIZAR_INSTRUCTION}\n\nInstrução adicional do aluno: ${extraInstr}`
      : CONTEXTUALIZAR_INSTRUCTION;

    setContextualizing(true);
    try {
      await runGuarded(async () => {
        clearFeedback();
        try {
          const env = await api.optimizeCard(
            {
              card: baseCard,
              frente: baseCard.frente,
              verso: baseCard.verso,
              objetivo: "contextualizar",
              instrucao_extra: combinedInstr,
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
          setRevOptDraft({
            ...updatedV4,
            card_id: targetEntry.card.card_id,
            note_id: targetEntry.card.note_id,
            deck: targetEntry.card.deck,
            tags: updatedV4.tags?.length ? updatedV4.tags : targetEntry.card.tags || [],
          });
          setRevPerguntas([]);
          setRevOptInstr("");
          setRevSnippet("");
          setRevSnippetMode(false);
          if (env.dados?.nota_ia?.trim()) {
            setRevAiNote(env.dados.nota_ia.trim());
            setRevAiNoteSeq((s) => s + 1);
          }
          setOkMsg(`Contexto “Entender do zero” pronto — revise e salve${aiLabel(env)}`);
        } catch (e) {
          setError(aiErrMsg(e));
        }
      });
    } finally {
      setContextualizing(false);
    }
  }

  async function runRevInstruction(rawInstr: string) {
    if (!curEntry) return;
    const instr = rawInstr.trim();
    const snippet = revSnippet.trim();
    if (!instr && !snippet) return;

    // Se já há um rascunho aberto (ou trecho alvo sem rascunho), aplica ajuste cirúrgico direto
    if (revOptDraft) {
      await runGuarded(async () => {
        clearFeedback();
        try {
          const env = await api.editCardSpec(
            {
              card: revOptDraft,
              frente: revOptDraft.frente,
              verso: revOptDraft.verso,
              trecho_selecionado: snippet,
              instruction: instr || "Aprimorar cirurgicamente este trecho",
              study_mode: studyMode,
            },
            aiOpts()
          );
          const updatedCard = env.dados.card;
          if (!updatedCard) {
            throw new Error("O servidor não retornou o card atualizado.");
          }
          setRevOptDraft(updatedCard);
          setRevOptInstr("");
          setRevSnippet("");
          setRevSnippetMode(false);
          if (env.dados.nota_ia?.trim()) {
            setRevAiNote(env.dados.nota_ia.trim());
            setRevAiNoteSeq((s) => s + 1);
          }
          setOkMsg(`Rascunho refinado${aiLabel(env)}`);
        } catch (e) {
          setError(aiErrMsg(e));
        }
      });
      return;
    }

    await runRevOptimize(undefined, false, instr);
  }

  const handleCollectionCardsUpdated = useCallback(
    (updatedCards: AgendaCard[]) => {
      if (!updatedCards.length) return;
      setAgendaCards((prev) => {
        if (!prev.length) return prev;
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
    setRevEditMode("visual");
    setRevEditSyncVer((v) => v + 1);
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
      const hasStableId = Boolean(curEntry.card.card_id || curEntry.card.note_id);
      const res = await api.updateCollectionCard({
        card_id: curEntry.card.card_id,
        note_id: curEntry.card.note_id,
        ...(hasStableId ? {} : { index: curEntry.origIdx }),
        frente: sanitizeCardHtml(revEditFront),
        verso: sanitizeCardHtml(revEditBack),
        deck: normDeck,
        tags: cleanTags,
        enqueue_edit: true,
      });
      if (!res.ok || !res.card) {
        throw new Error("Servidor não confirmou a edição do card.");
      }
      handleCollectionCardsUpdated([res.card]);
      setCollectionRefreshSeq((s) => s + 1);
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
        const hasStableId = Boolean(curEntry.card.card_id || curEntry.card.note_id);
        const res = await api.updateCollectionCard({
          card_id: curEntry.card.card_id,
          note_id: curEntry.card.note_id,
          ...(hasStableId ? {} : { index: curEntry.origIdx }),
          suspended: true,
          enqueue_edit: true,
        });
        if (!res.ok || !res.card) {
          throw new Error("Servidor não confirmou a suspensão do card.");
        }
        handleCollectionCardsUpdated([res.card]);
        setCollectionRefreshSeq((s) => s + 1);
        onQueueChange();
        setRevealed(false);
        resetReviewCardUiState();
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

      const originalSnapshot = curEntry.card;
      const originalKey = curEntry.reviewKey;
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
        setPreviousCardByKey((prev) => (prev[originalKey] ? prev : { ...prev, [originalKey]: originalSnapshot }));
        setViewingOriginalKey(null);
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
          setPreviousCardByKey((prev) => (prev[originalKey] ? prev : { ...prev, [originalKey]: originalSnapshot }));
          setViewingOriginalKey(null);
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
      setRevAiNote("");
      setRevAiPanelOpen(false);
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
        resetRecycleCardUiState();
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  const selectedRec = recItems.find((it) => it.index === recSelIdx) || null;

  async function runRecOptimize(
    respostas?: Record<string, string>,
    forcar = false,
    extraOverride?: string
  ) {
    if (!selectedRec) return;
    const instrText = extraOverride !== undefined ? extraOverride : recInstr;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.optimizeCard(
          {
            card: selectedRec.card,
            frente: selectedRec.card.frente,
            verso: selectedRec.card.verso,
            objetivo: "equilibrar",
            trecho_selecionado: recSnippet.trim(),
            instrucao_extra: instrText,
            study_mode: studyMode,
            respostas_usuario: respostas,
            forcar_continuar: forcar,
          },
          aiOpts()
        );
        setRecPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setRecCand(env.dados.card);
        if (env.dados.nota_ia?.trim()) {
          setRecAiNote(env.dados.nota_ia.trim());
          setRecAiNoteSeq((s) => s + 1);
        }
        setRecInstr("");
        setRecSnippet("");
        setRecSnippetMode(false);
        if (env.dados.card) setOkMsg(`Rascunho pronto para revisão${aiLabel(env)}`);
      } catch (e) {
        setError(aiErrMsg(e));
      }
    });
  }

  async function handleContextualizeRecCard() {
    if (!selectedRec) return;
    const baseCard = recCand ?? selectedRec.card;
    const extraInstr = recInstr.trim();
    const combinedInstr = extraInstr
      ? `${CONTEXTUALIZAR_INSTRUCTION}\n\nInstrução adicional do aluno: ${extraInstr}`
      : CONTEXTUALIZAR_INSTRUCTION;

    setContextualizing(true);
    try {
      await runGuarded(async () => {
        clearFeedback();
        try {
          const env = await api.optimizeCard(
            {
              card: baseCard,
              frente: baseCard.frente,
              verso: baseCard.verso,
              objetivo: "contextualizar",
              instrucao_extra: combinedInstr,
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
          setRecCand({
            ...updatedV4,
            card_id: selectedRec.card.card_id,
            note_id: selectedRec.card.note_id,
            deck: selectedRec.card.deck,
            tags: updatedV4.tags?.length ? updatedV4.tags : selectedRec.card.tags || [],
          });
          setRecPerguntas([]);
          setRecInstr("");
          setRecSnippet("");
          setRecSnippetMode(false);
          if (env.dados?.nota_ia?.trim()) {
            setRecAiNote(env.dados.nota_ia.trim());
            setRecAiNoteSeq((s) => s + 1);
          }
          setOkMsg(`Contexto “Entender do zero” pronto — revise e salve${aiLabel(env)}`);
        } catch (e) {
          setError(aiErrMsg(e));
        }
      });
    } finally {
      setContextualizing(false);
    }
  }

  async function runRecInstruction(rawInstr: string) {
    if (!selectedRec) return;
    const instr = rawInstr.trim();
    const snippet = recSnippet.trim();
    if (!instr && !snippet) return;

    if (recCand) {
      await runGuarded(async () => {
        clearFeedback();
        try {
          const env = await api.editCardSpec(
            {
              card: recCand,
              frente: recCand.frente,
              verso: recCand.verso,
              trecho_selecionado: snippet,
              instruction: instr || "Aprimorar cirurgicamente este trecho",
              study_mode: studyMode,
            },
            aiOpts()
          );
          const updatedCard = env.dados.card;
          if (!updatedCard) {
            throw new Error("O servidor não retornou o card atualizado.");
          }
          setRecCand(updatedCard);
          setRecInstr("");
          setRecSnippet("");
          setRecSnippetMode(false);
          if (env.dados.nota_ia?.trim()) {
            setRecAiNote(env.dados.nota_ia.trim());
            setRecAiNoteSeq((s) => s + 1);
          }
          setOkMsg(`Rascunho refinado${aiLabel(env)}`);
        } catch (e) {
          setError(aiErrMsg(e));
        }
      });
      return;
    }

    await runRecOptimize(undefined, false, instr);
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
        resetRecycleCardUiState();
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
      const nextLogs: string[] = ["1/4 · Iniciando sincronização completa (Fila + Agenda + Acervo + Imagens)..."];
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

        nextLogs.push("2/4 · Puxando agenda atualizada + configurações dos baralhos do Anki Desktop...");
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

        nextLogs.push("3/4 · Atualizando coleção completa na nuvem (para virada automática de dias)...");
        setSyncLogs([...nextLogs]);
        const allCards = await pullCollectionFromAnki(ankiUrl, 50000);
        if (allCards.length > 0) {
          const colRes = await sendCollectionInChunks(allCards, (chunk) => api.syncCollectionSnapshot(chunk), {
            onProgress: ({ label }) => {
              setSyncLogs([...nextLogs, label]);
            },
          });
          setAcervoSummary(null);
          setCollectionRefreshSeq((s) => s + 1);
          nextLogs.push(`Coleção completa sincronizada: ${colRes.count} cards (${colRes.totalChunks} lote(s)).`);
        } else {
          nextLogs.push("Aviso: nenhum card retornado pelo Anki Desktop na leitura da coleção.");
        }

        nextLogs.push("4/4 · Sincronizando imagens locais dos cards para a nuvem...");
        setSyncLogs([...nextLogs]);
        let mediaSummary = "";
        try {
          const mediaRes = await syncMissingMediaFromAnki(
            ankiUrl,
            () => api.listMissingMedia(),
            (batch) => api.restoreMediaBatch(batch),
            {
              onProgress: (label) => setSyncLogs([...nextLogs, label]),
            }
          );
          if (mediaRes.uploaded > 0 || mediaRes.repairedFromCache > 0) {
            const parts: string[] = [];
            if (mediaRes.uploaded > 0) parts.push(`${mediaRes.uploaded} enviada(s) à nuvem`);
            if (mediaRes.repairedFromCache > 0) parts.push(`${mediaRes.repairedFromCache} restaurada(s) do cache`);
            mediaSummary = ` Imagens: ${parts.join(", ")}.`;
            nextLogs.push(`Imagens sincronizadas: ${parts.join(", ")}.`);
            setCollectionRefreshSeq((s) => s + 1);
          } else if (mediaRes.totalMissing > 0 && mediaRes.failed > 0) {
            nextLogs.push(`Aviso: ${mediaRes.failed} imagem(ns) não encontradas no Anki Desktop.`);
          } else {
            nextLogs.push("Imagens dos cards já estão sincronizadas na nuvem.");
          }
        } catch (mediaErr) {
          nextLogs.push(`Aviso: sincronização de imagens falhou (${(mediaErr as Error).message}).`);
        }

        // Recarrega a agenda efetiva do servidor para garantir que as URLs de nuvem das imagens já apareçam na revisão
        try {
          const refreshedAgenda = await api.getAgenda(true);
          setAgendaCards(refreshedAgenda.cards);
          setAgendaData(refreshedAgenda.agenda_data);
          saveCachedAgenda({
            agenda_data: refreshedAgenda.agenda_data,
            agenda_idx: refreshedAgenda.agenda_idx ?? 0,
            cards: refreshedAgenda.cards,
          });
        } catch {
          // mantém agenda já carregada se o refresh imediato falhar
        }

        setSyncLogs([...nextLogs]);
        if (syncErrors > 0) {
          setError(`Sincronização concluída com ${syncErrors} pendência(s) mantida(s) na fila — veja detalhes abaixo.`);
        } else {
          setOkMsg(
            `Sincronização completa concluída! Agenda (${saved.count} cards) e coleção (${allCards.length} cards) prontas para estudo autônomo.${mediaSummary}`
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

  useEffect(() => {
    onActiveSessionChange?.(inActiveReviewSession);
  }, [inActiveReviewSession, onActiveSessionChange]);

  const modalAreaNames = useMemo(() => {
    const set = new Set<string>();
    areaSummaries.forEach((s) => set.add(s.deck));
    Object.keys(draftRoutine.by_deck).forEach((k) => set.add(k));
    return Array.from(set);
  }, [areaSummaries, draftRoutine.by_deck]);

  return (
    <div className={`flex flex-col ${focusMode ? "min-h-[calc(100dvh-0.75rem)]" : "min-h-[calc(100dvh-4.5rem)]"}`}>
      {/* Navegação superior — ocultada durante a sessão ativa para tela de revisão ultrafina */}
      {!inActiveReviewSession && (
        <div className="mx-auto mb-3 flex w-full max-w-2xl items-center justify-between gap-2">
          <div className="flex items-center gap-0.5 rounded-2xl border border-slate-200/95 bg-white p-1 shadow-2xs dark:border-white/[0.12] dark:bg-[#161B22]">
            <button
              type="button"
              onClick={() => {
                setSub("revisar");
                setReviewView("decks");
              }}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition sm:px-3.5 ${
                sub === "revisar"
                  ? "bg-slate-950 text-white shadow-2xs dark:bg-sky-500 dark:text-slate-950"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Revisar
            </button>
            <button
              type="button"
              onClick={() => setSub("criar")}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition sm:px-3.5 ${
                sub === "criar"
                  ? "bg-slate-950 text-white shadow-2xs dark:bg-sky-500 dark:text-slate-950"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Criar
            </button>
            <button
              type="button"
              onClick={() => setSub("colecao")}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition sm:px-3.5 ${
                sub === "colecao"
                  ? "bg-slate-950 text-white shadow-2xs dark:bg-sky-500 dark:text-slate-950"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Coleção
            </button>

            <div className="relative" ref={moreMenuRef}>
              <button
                type="button"
                onClick={() => setMoreOpen((v) => !v)}
                className={`inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-xs font-semibold transition ${
                  sub === "reciclar" || sub === "sync"
                    ? "bg-slate-950 text-white shadow-2xs dark:bg-sky-500 dark:text-slate-950"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                }`}
                title="Mais ferramentas"
                aria-label="Mais ferramentas"
              >
                <MoreHorizontal className="h-3.5 w-3.5" />
                {sub === "reciclar" ? <span>Reciclar</span> : sub === "sync" ? <span>Sincronizar</span> : null}
              </button>

              {moreOpen && (
                <div className="absolute right-0 z-30 mt-1.5 w-44 rounded-xl border border-slate-200 bg-white p-1.5 text-slate-800 shadow-xl sm:left-0 sm:right-auto dark:border-white/[0.14] dark:bg-[#161B22] dark:text-[#F0F6FC]">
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

          <button
            type="button"
            aria-pressed={cardDark}
            onClick={() => setCardDark((v) => !v)}
            title={cardDark ? "Desativar card escuro" : "Ativar card escuro"}
            className={`inline-flex h-9 shrink-0 items-center gap-1.5 rounded-xl border px-2.5 text-xs font-semibold transition active:scale-[0.97] ${
              cardDark
                ? "border-slate-900 bg-slate-900 text-white dark:border-sky-400/50 dark:bg-sky-500/20 dark:text-sky-300"
                : "border-slate-200/95 bg-white text-slate-700 hover:bg-slate-50 dark:border-white/[0.12] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:bg-[#1F2630]"
            }`}
          >
            {cardDark ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
            <span className="hidden sm:inline">Card escuro</span>
          </button>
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
        <>
          <AnkiDeckHome
            areaSummaries={areaSummaries}
            agendaCardsCount={agendaCards.length}
            agendaLoading={agendaLoading}
            agendaOffline={agendaOffline}
            agendaSlow={agendaSlow}
            studyDayKey={studyDayKey}
            totalDoneToday={totalDoneToday}
            totalPendingInGoals={totalPendingInGoals}
            totalPendingAgendaAll={totalPendingAgendaAll}
            catchUpStatus={activeCatchUpBanner}
            onOpenAreaReview={openAreaReview}
            onOpenLimitsModal={openLimitsModal}
            onDisableCatchUp={handleDisableCatchUp}
            onMoveDeckOrder={moveDeckOrder}
            onReloadAgenda={() => loadAgendaFromServer(true)}
            onGoToSync={() => setSub("sync")}
          />

          {areaSummaries.length > 0 && (
            <div className="mx-auto mt-4 w-full max-w-2xl rounded-2xl border border-emerald-200/80 bg-emerald-50/50 px-4 py-3 text-xs dark:border-emerald-500/25 dark:bg-emerald-950/20">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 font-bold text-emerald-900 dark:text-emerald-200">
                    <Sparkles className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                    <span>Gemini Grátis em 2º plano (outra área)</span>
                  </div>
                  <p className="mt-0.5 text-[11px] text-emerald-800/80 dark:text-emerald-300/75">
                    Converte apenas cards da <b>meta de hoje</b> de outra área para V4 em blocos de 3 usando apenas a API grátis (custo R$ 0,00).
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={freeBgDeck}
                    disabled={freeBgActive}
                    onChange={(e) => {
                      setFreeBgDeck(e.target.value);
                      setFreeBgError("");
                      setFreeBgWaitNote("");
                      setFreeBgRetryCount(0);
                    }}
                    className="rounded-xl border border-emerald-300/80 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 outline-none disabled:opacity-60 dark:border-emerald-500/35 dark:bg-[#0E1117] dark:text-[#E6EDF3]"
                  >
                    {areaSummaries.map((s) => (
                      <option key={s.deck} value={s.deck}>
                        {s.deck} ({s.pendingInGoal} hoje)
                      </option>
                    ))}
                  </select>
                  <select
                    value={freeBgLimit}
                    disabled={freeBgActive}
                    onChange={(e) => setFreeBgLimit(Number(e.target.value))}
                    title="Quantos cards da meta de hoje otimizar nesta rodada"
                    className="rounded-xl border border-emerald-300/80 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 outline-none disabled:opacity-60 dark:border-emerald-500/35 dark:bg-[#0E1117] dark:text-[#E6EDF3]"
                  >
                    <option value={3}>3 cards</option>
                    <option value={6}>6 cards</option>
                    <option value={9}>9 cards</option>
                    <option value={15}>15 cards</option>
                    <option value={0}>Todos de hoje ({freeBgStats.eligible})</option>
                  </select>
                  {freeBgActive ? (
                    <button
                      type="button"
                      onClick={stopFreeBgWorker}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-rose-700"
                    >
                      {freeBgRunning && <Loader2 className="h-3 w-3 animate-spin" />}
                      <span>Parar</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={!freeBgDeck || freeBgStats.eligible === 0}
                      onClick={() => {
                        setFreeBgError("");
                        setFreeBgWaitNote("");
                        setFreeBgRetryCount(0);
                        setFreeBgDoneCount(0);
                        setFreeBgActive(true);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                    >
                      <Zap className="h-3 w-3" />
                      <span>Iniciar Grátis</span>
                    </button>
                  )}
                </div>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[10.5px] text-emerald-900/80 dark:text-emerald-300/80">
                <span className="rounded-md bg-white/80 px-2 py-0.5 font-semibold dark:bg-white/[0.06]">
                  {freeBgStats.ready} / {freeBgStats.total} de hoje pronto(s)
                </span>
                <span>·</span>
                <span>{freeBgStats.eligible} elegível(is) restante(s)</span>
                {(freeBgActive || freeBgDoneCount > 0) && (
                  <>
                    <span>·</span>
                    <span>
                      rodada: {freeBgDoneCount}/{freeBgEffectiveGoal}
                    </span>
                  </>
                )}
                {freeBgRunning && (
                  <span className="inline-flex items-center gap-1 font-semibold text-indigo-700 dark:text-indigo-300">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    otimizando no Gemini grátis…
                  </span>
                )}
                {!freeBgRunning && freeBgWaitNote && (
                  <span className="inline-flex items-center gap-1 font-semibold text-amber-700 dark:text-amber-300">
                    <Clock className="h-3 w-3" />
                    {freeBgWaitNote}
                  </span>
                )}
                {freeBgError && (
                  <span className="font-semibold text-rose-700 dark:text-rose-300">
                    · Pausado: {freeBgError}
                  </span>
                )}
              </div>
            </div>
          )}
        </>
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
                    resetReviewCardUiState();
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
                {onToggleFullscreen && (
                  <button
                    type="button"
                    aria-label={focusMode ? "Sair da tela cheia" : "Ativar tela cheia"}
                    title={focusMode ? "Sair da tela cheia (Esc)" : "Tela cheia"}
                    onClick={onToggleFullscreen}
                    className={`inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border transition active:scale-[0.95] ${
                      focusMode
                        ? "border-sky-400/60 bg-sky-500/15 text-sky-700 hover:bg-sky-500/25 dark:border-sky-400/50 dark:bg-sky-500/20 dark:text-sky-300"
                        : subtleBtn
                    }`}
                  >
                    {focusMode ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
                  </button>
                )}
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

            {/* Controle e rastreio visual claro do Lote Sequencial Flex */}
            {curEntry && (
              <div className="space-y-1.5 text-[11px]">
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={flexBatchEnabled}
                      onClick={toggleFlexBatchPreopt}
                      title="Pré-otimiza em background grupos de 2 a 5 próximos cards só-texto (não V4) em 1 chamada econômica. Cards com imagem são pulados automaticamente."
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-semibold transition active:scale-[0.98] ${
                        flexBatchEnabled
                          ? "border-emerald-400/70 bg-emerald-50 text-emerald-800 dark:border-emerald-500/45 dark:bg-emerald-950/45 dark:text-emerald-200"
                          : "border-slate-200/90 bg-white/80 text-slate-500 hover:text-slate-800 dark:border-white/[0.1] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                      }`}
                    >
                      <Zap
                        className={`h-3 w-3 ${
                          flexBatchEnabled ? "text-emerald-600 dark:text-emerald-400" : "opacity-65"
                        }`}
                      />
                      <span>Lote Flex</span>
                      <span
                        className={`inline-block h-2 w-2 rounded-full ${
                          flexBatchEnabled ? "bg-emerald-500" : "bg-slate-300 dark:bg-slate-600"
                        }`}
                      />
                    </button>

                    {freeBgActive && freeBgDeck && (
                      <button
                        type="button"
                        onClick={stopFreeBgWorker}
                        title={`Otimizando ${freeBgDeck} em 2º plano usando apenas Gemini Grátis. Clique para parar.`}
                        className="inline-flex items-center gap-1 rounded-full border border-emerald-300/80 bg-emerald-50/80 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 hover:bg-rose-50 hover:text-rose-700 dark:border-emerald-500/35 dark:bg-emerald-950/35 dark:text-emerald-200"
                      >
                        {freeBgRunning && <Loader2 className="h-2.5 w-2.5 animate-spin" />}
                        <span>2º plano grátis ({freeBgDeck}): {freeBgStats.ready}</span>
                        <X className="h-2.5 w-2.5 opacity-70" />
                      </button>
                    )}

                    {(flexBatchEnabled ||
                      batchRunning ||
                      readyBatchDraftsCount > 0 ||
                      batchQueueSnapshot.errorCount > 0 ||
                      batchLastRunInfo) && (
                      <button
                        type="button"
                        onClick={() => setBatchPanelOpen((v) => !v)}
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold transition ${
                          batchRunning
                            ? "border-indigo-300 bg-indigo-50 text-indigo-700 dark:border-indigo-500/45 dark:bg-indigo-950/45 dark:text-indigo-200"
                            : batchQueueSnapshot.errorCount > 0 && readyBatchDraftsCount === 0
                            ? "border-rose-300 bg-rose-50 text-rose-700 dark:border-rose-500/45 dark:bg-rose-950/45 dark:text-rose-200"
                            : readyBatchDraftsCount > 0
                            ? "border-emerald-300/80 bg-emerald-50/80 text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-950/40 dark:text-emerald-300"
                            : "border-slate-200 bg-white/80 text-slate-600 dark:border-white/[0.1] dark:bg-[#161B22] dark:text-[#9BA3B0]"
                        }`}
                      >
                        {batchRunning ? (
                          <>
                            <Loader2 className="h-3 w-3 animate-spin" />
                            <span>
                              Fazendo {batchQueueSnapshot.runningCount || batchInFlightKeys.length} card(s)
                            </span>
                          </>
                        ) : batchQueueSnapshot.errorCount > 0 && readyBatchDraftsCount === 0 ? (
                          <>
                            <AlertTriangle className="h-3 w-3" />
                            <span>{batchQueueSnapshot.errorCount} erro(s)</span>
                          </>
                        ) : readyBatchDraftsCount > 0 ? (
                          <>
                            <CheckCircle2 className="h-3 w-3" />
                            <span>
                              {readyBatchDraftsCount} pronto(s)
                              {batchQueueSnapshot.errorCount > 0 ? ` · ${batchQueueSnapshot.errorCount} erro` : ""}
                            </span>
                          </>
                        ) : batchQueueSnapshot.eligiblePending > 0 ? (
                          <>
                            <Clock className="h-3 w-3 opacity-75" />
                            <span>{batchQueueSnapshot.eligiblePending} pendente(s)</span>
                          </>
                        ) : (
                          <>
                            <CheckCircle2 className="h-3 w-3 opacity-75" />
                            <span>Próximos já V4</span>
                          </>
                        )}
                        {batchPanelOpen ? (
                          <ChevronUp className="h-3 w-3 opacity-70" />
                        ) : (
                          <ChevronDown className="h-3 w-3 opacity-70" />
                        )}
                      </button>
                    )}
                  </div>

                  <div className="flex items-center gap-1.5">
                    {!curHasImages && (
                      <button
                        type="button"
                        onClick={toggleMarkCurrentForBatch}
                        title="Adiciona este card só-texto à fila manual (processa até 5 juntos em 1 lote Flex)"
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold transition ${
                          isCurMarkedForBatch
                            ? "border-amber-400/75 bg-amber-50 text-amber-800 dark:border-amber-500/45 dark:bg-amber-950/45 dark:text-amber-200"
                            : "border-slate-200/90 bg-white/80 text-slate-600 hover:bg-slate-50 dark:border-white/[0.1] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                        }`}
                      >
                        <Layers className="h-2.5 w-2.5" />
                        <span>{isCurMarkedForBatch ? "Na fila ✓" : "Marcar p/ lote"}</span>
                      </button>
                    )}
                    {manualBatchQueue.length > 0 && (
                      <button
                        type="button"
                        disabled={batchRunning}
                        onClick={flushManualBatchQueue}
                        className="inline-flex items-center gap-1 rounded-full bg-indigo-600 px-2.5 py-0.5 text-[10.5px] font-semibold text-white transition hover:bg-indigo-700 disabled:opacity-50"
                      >
                        <Zap className="h-2.5 w-2.5" />
                        <span>Processar ({manualBatchQueue.length})</span>
                      </button>
                    )}
                  </div>
                </div>

                {/* Linha visual intuitiva: mostra exatamente quando os cards prontos / 2º plano vão aparecer */}
                {(flexBatchEnabled || bgImprovingKeys.length > 0 || readyBatchDraftsCount > 0 || bgReturnKeys.length > 0) &&
                  batchQueueSnapshot.items.length > 0 && (() => {
                    const nextReady = batchQueueSnapshot.items.find((it) => it.status === "ready");
                    const headline = nextReady
                      ? nextReady.offset === 1
                        ? bgReturnSet.has(nextReady.reviewKey)
                          ? "↩ Card do 2º plano pronto — é o próximo (+1)"
                          : "Próximo card (+1) já pronto em V4"
                        : `Pronto em V4 daqui a ${nextReady.offset} cards`
                      : bgImprovingKeys.length > 0
                      ? `${bgImprovingKeys.length} card(s) melhorando em 2º plano…`
                      : batchRunning
                      ? `Otimizando próximos cards em lote Flex…`
                      : "Fila dos próximos cards";
                    return (
                      <div className="flex flex-wrap items-center justify-between gap-1.5 rounded-xl border border-slate-200/80 bg-white/80 px-2.5 py-1.5 text-[10.5px] dark:border-white/[0.08] dark:bg-[#161B22]/85">
                        <button
                          type="button"
                          onClick={() => setBatchPanelOpen((v) => !v)}
                          className="inline-flex items-center gap-1.5 font-semibold text-slate-700 hover:text-indigo-600 dark:text-[#E6EDF3] dark:hover:text-sky-300"
                        >
                          <span
                            className={`inline-block h-2 w-2 rounded-full ${
                              nextReady
                                ? bgReturnSet.has(nextReady.reviewKey)
                                  ? "bg-violet-500"
                                  : "bg-emerald-500"
                                : bgImprovingKeys.length > 0 || batchRunning
                                ? "animate-pulse bg-indigo-500"
                                : "bg-slate-300 dark:bg-slate-600"
                            }`}
                          />
                          <span>{headline}</span>
                        </button>
                        <div className="flex flex-wrap items-center gap-1">
                          {batchQueueSnapshot.items.slice(0, 6).map((item) => {
                            const isBgReturn = bgReturnSet.has(item.reviewKey);
                            const label = item.offset === 1 ? "Próx" : `+${item.offset}`;
                            const pillCls =
                              item.status === "ready"
                                ? isBgReturn
                                  ? "border-violet-300 bg-violet-50 text-violet-800 hover:bg-violet-100 dark:border-violet-500/45 dark:bg-violet-950/45 dark:text-violet-200"
                                  : "border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/45 dark:bg-emerald-950/45 dark:text-emerald-200"
                                : item.status === "running"
                                ? "border-indigo-300 bg-indigo-50 text-indigo-700 dark:border-indigo-500/45 dark:bg-indigo-950/45 dark:text-indigo-200"
                                : item.status === "error"
                                ? "border-rose-300 bg-rose-50 text-rose-700 dark:border-rose-500/45 dark:bg-rose-950/45 dark:text-rose-200"
                                : "border-slate-200 bg-slate-50 text-slate-500 dark:border-white/[0.08] dark:bg-white/[0.04] dark:text-[#9BA3B0]";
                            return (
                              <button
                                key={item.reviewKey}
                                type="button"
                                onClick={() =>
                                  item.status === "ready"
                                    ? jumpToQueueCard(item.reviewKey)
                                    : setBatchPanelOpen((v) => !v)
                                }
                                title={
                                  item.status === "ready"
                                    ? `${item.offset === 1 ? "Próximo card" : `Daqui a ${item.offset} cards`} — Pronto V4 (clique para abrir agora): ${item.preview}`
                                    : `${item.offset === 1 ? "Próximo card" : `Daqui a ${item.offset} cards`}: ${item.preview}`
                                }
                                className={`inline-flex items-center gap-1 rounded-full border px-1.5 py-0.5 font-mono text-[9.5px] font-bold transition ${pillCls}`}
                              >
                                {item.status === "running" && <Loader2 className="h-2.5 w-2.5 animate-spin" />}
                                {item.status === "ready" && (
                                  <span
                                    className={`inline-block h-1.5 w-1.5 rounded-full ${
                                      isBgReturn ? "bg-violet-500" : "bg-emerald-500"
                                    }`}
                                  />
                                )}
                                <span>{label}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })()}

                {/* Painel expansível com sequência clara dos próximos cards */}
                {batchPanelOpen && (
                  <div className="rounded-xl border border-slate-200/90 bg-white/95 p-2.5 shadow-xs dark:border-white/[0.1] dark:bg-[#161B22]">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5 text-[10.5px] font-semibold text-slate-700 dark:text-[#F0F6FC]">
                        <span>Ordem exata da fila</span>
                        <span className="rounded-full bg-emerald-500/12 px-1.5 py-0.5 text-[10px] text-emerald-700 dark:text-emerald-300">
                          {batchQueueSnapshot.readyAhead} prontos
                        </span>
                        {batchQueueSnapshot.runningCount > 0 && (
                          <span className="rounded-full bg-indigo-500/12 px-1.5 py-0.5 text-[10px] text-indigo-700 dark:text-indigo-300">
                            {batchQueueSnapshot.runningCount} fazendo
                          </span>
                        )}
                        {batchQueueSnapshot.eligiblePending > 0 && (
                          <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600 dark:bg-white/[0.07] dark:text-[#9BA3B0]">
                            {batchQueueSnapshot.eligiblePending} aguardando
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5">
                        {batchQueueSnapshot.errorCount > 0 && (
                          <button
                            type="button"
                            disabled={batchRunning}
                            onClick={retryFailedBatchCards}
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-300 bg-rose-50 px-2 py-0.5 text-[10px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50 dark:border-rose-500/40 dark:bg-rose-950/40 dark:text-rose-200"
                          >
                            <RefreshCw className="h-2.5 w-2.5" />
                            <span>Tentar erros</span>
                          </button>
                        )}
                        {batchQueueSnapshot.eligiblePending > 0 && (
                          <button
                            type="button"
                            disabled={batchRunning}
                            onClick={runNextPendingBatchNow}
                            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                          >
                            <Zap className="h-2.5 w-2.5" />
                            <span>
                              Otimizar {Math.min(3, batchQueueSnapshot.eligiblePending)} agora
                            </span>
                          </button>
                        )}
                      </div>
                    </div>

                    {batchQueueSnapshot.items.length === 0 ? (
                      <div className="py-1 text-[10.5px] text-slate-500 dark:text-[#9BA3B0]">
                        Não há mais cards seguintes nesta fila de revisão.
                      </div>
                    ) : (
                      <div className="space-y-1">
                        {batchQueueSnapshot.items.map((item) => {
                          const isBgReturn = bgReturnSet.has(item.reviewKey);
                          const posLabel = item.offset === 1 ? "Próximo" : `Em ${item.offset}`;
                          return (
                          <div
                            key={item.reviewKey}
                            className="flex items-center justify-between gap-2 rounded-lg bg-slate-50/90 px-2 py-1 text-[10.5px] dark:bg-white/[0.03]"
                          >
                            <div className="flex min-w-0 items-center gap-1.5">
                              <span
                                className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[9.5px] font-bold ${
                                  item.offset === 1
                                    ? "bg-indigo-600 text-white"
                                    : "bg-slate-200/80 text-slate-600 dark:bg-white/[0.08] dark:text-[#9BA3B0]"
                                }`}
                              >
                                {posLabel}
                              </span>
                              {isBgReturn && (
                                <span className="shrink-0 rounded bg-violet-500/15 px-1 py-0.5 text-[9px] font-bold text-violet-700 dark:text-violet-300">
                                  ↩ 2º plano
                                </span>
                              )}
                              <span className="truncate text-slate-700 dark:text-[#E6EDF3]" title={item.preview}>
                                {item.preview}
                              </span>
                            </div>
                            <div className="flex shrink-0 items-center gap-1">
                            {item.status === "ready" && (
                              <button
                                type="button"
                                onClick={() => jumpToQueueCard(item.reviewKey)}
                                className="rounded-full border border-emerald-300 bg-white px-1.5 py-0.5 text-[9.5px] font-bold text-emerald-700 transition hover:bg-emerald-50 dark:border-emerald-500/40 dark:bg-[#0D1117] dark:text-emerald-300"
                              >
                                Abrir agora
                              </button>
                            )}
                            <span
                              className={`inline-flex shrink-0 items-center gap-1 rounded-full px-1.5 py-0.5 text-[9.5px] font-semibold ${
                                item.status === "ready"
                                  ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                                  : item.status === "running"
                                  ? "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300"
                                  : item.status === "error"
                                  ? "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                                  : item.status === "queued"
                                  ? "bg-amber-500/12 text-amber-700 dark:text-amber-300"
                                  : "bg-slate-200/70 text-slate-500 dark:bg-white/[0.06] dark:text-[#9BA3B0]"
                              }`}
                              title={item.errorMessage || undefined}
                            >
                              {item.status === "ready" && (
                                <>
                                  <CheckCircle2 className="h-2.5 w-2.5" />
                                  <span>Pronto V4</span>
                                </>
                              )}
                              {item.status === "running" && (
                                <>
                                  <Loader2 className="h-2.5 w-2.5 animate-spin" />
                                  <span>Otimizando</span>
                                </>
                              )}
                              {item.status === "queued" && (
                                <>
                                  <Clock className="h-2.5 w-2.5" />
                                  <span>Na fila</span>
                                </>
                              )}
                              {item.status === "already_v4" && <span>Já V4</span>}
                              {item.status === "has_image" && (
                                <>
                                  <ImageIcon className="h-2.5 w-2.5" />
                                  <span>Imagem</span>
                                </>
                              )}
                              {item.status === "error" && (
                                <>
                                  <AlertTriangle className="h-2.5 w-2.5" />
                                  <span>Erro</span>
                                </>
                              )}
                            </span>
                            </div>
                          </div>
                          );
                        })}
                      </div>
                    )}

                    {batchLastRunInfo && (
                      <div
                        className={`mt-2 border-t pt-1.5 text-[10px] ${
                          batchLastRunInfo.error
                            ? "border-rose-200/80 text-rose-600 dark:border-rose-500/25 dark:text-rose-300"
                            : "border-slate-200/80 text-slate-500 dark:border-white/[0.08] dark:text-[#9BA3B0]"
                        }`}
                      >
                        {batchLastRunInfo.error ? (
                          <span>Última tentativa falhou: {batchLastRunInfo.error}</span>
                        ) : (
                          <span>
                            Último lote: <strong>{batchLastRunInfo.readyCount}/{batchLastRunInfo.requestedCount}</strong>{" "}
                            pronto(s)
                            {batchLastRunInfo.providerLabel ? ` · ${batchLastRunInfo.providerLabel}` : ""}
                            {batchLastRunInfo.model ? ` (${batchLastRunInfo.model})` : ""}
                            {typeof batchLastRunInfo.elapsedS === "number" ? ` · ${batchLastRunInfo.elapsedS.toFixed(1)}s` : ""}
                            {typeof batchLastRunInfo.costUsd === "number"
                              ? batchLastRunInfo.costUsd > 0
                                ? ` · US$ ${batchLastRunInfo.costUsd.toFixed(4)}`
                                : " · R$ 0,00"
                              : ""}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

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
              {/* Banner instantâneo quando o card atual já foi pré-otimizado em background pelo Lote Flex */}
              {curBatchDraft && !revOptDraft && (
                <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-300/80 bg-emerald-50/90 px-3.5 py-2 text-xs text-emerald-950 shadow-2xs dark:border-emerald-500/40 dark:bg-emerald-950/45 dark:text-emerald-100">
                  <span className="inline-flex items-center gap-1.5 font-semibold">
                    <Sparkles className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                    <span>
                      {curBatchDraft.source === "background"
                        ? "Rascunho V4 pronto (2º plano)"
                        : "Rascunho V4 pronto (lote Flex)"}
                    </span>
                  </span>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => consumeCurBatchDraft(true)}
                      className="inline-flex items-center gap-1 rounded-xl bg-emerald-600 px-3 py-1 text-[11px] font-bold text-white transition hover:bg-emerald-700"
                    >
                      <span>Ver / Aplicar</span>
                    </button>
                    <button
                      type="button"
                      onClick={discardCurBatchDraft}
                      className="rounded-xl border border-emerald-400/60 bg-white/80 px-2.5 py-1 text-[11px] font-semibold text-emerald-800 transition hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-[#161B22] dark:text-emerald-200 dark:hover:bg-emerald-900/40"
                    >
                      Descartar
                    </button>
                  </div>
                </div>
              )}

              {/* Card vertical centralizado mobile-first */}
              <div className="flex-1 pb-24 sm:pb-8">
                {(() => {
                  const prevOriginal = previousCardByKey[curEntry.reviewKey];
                  const isViewingOriginal = Boolean(prevOriginal && viewingOriginalKey === curEntry.reviewKey);
                  const displayCard = isViewingOriginal && prevOriginal ? prevOriginal : curEntry.card;
                  return (
                    <>
                      {prevOriginal && !revOptDraft && (
                        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 px-0.5 text-[11px]">
                          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-0.5 dark:border-white/[0.12] dark:bg-[#0E1117]">
                            <button
                              type="button"
                              onClick={() => setViewingOriginalKey(null)}
                              className={`rounded-lg px-2.5 py-0.5 font-semibold transition ${
                                !isViewingOriginal
                                  ? "bg-white text-sky-700 shadow-2xs dark:bg-[#161B22] dark:text-sky-400"
                                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                              }`}
                            >
                              Depois (V4)
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRevealed(true);
                                setViewingOriginalKey(curEntry.reviewKey);
                              }}
                              className={`rounded-lg px-2.5 py-0.5 font-semibold transition ${
                                isViewingOriginal
                                  ? "bg-white text-slate-900 shadow-2xs dark:bg-[#161B22] dark:text-[#F0F6FC]"
                                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                              }`}
                            >
                              Antes
                            </button>
                          </div>
                          <button
                            type="button"
                            onClick={async () => {
                              const orig = prevOriginal;
                              const origKey = curEntry.reviewKey;
                              const restored: V4Card = {
                                frente: orig.frente,
                                verso: orig.verso,
                                tags: orig.tags || [],
                                rodape: orig.rodape || "",
                                card_id: orig.card_id,
                                note_id: orig.note_id,
                                deck: orig.deck,
                                origem: orig.origem || "Revertido",
                              };
                              try {
                                const res = await api.saveAgendaCard({
                                  index: curEntry.origIdx,
                                  card_id: orig.card_id,
                                  note_id: orig.note_id,
                                  card: restored,
                                  enqueue_edit: true,
                                });
                                const confirmed = res.card || restored;
                                const next = applyCardOptimizationToAgenda(agendaCards, curEntry.origIdx, confirmed);
                                setAgendaCards(next);
                                saveCachedAgenda({ agenda_data: agendaData, agenda_idx: 0, cards: next });
                                if (res.enqueued_edit) onQueueChange();
                                setPreviousCardByKey((prev) => {
                                  const cp = { ...prev };
                                  delete cp[origKey];
                                  return cp;
                                });
                                setViewingOriginalKey(null);
                                setOkMsg("Card revertido para a versão anterior.");
                              } catch (err) {
                                setError((err as Error).message);
                              }
                            }}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[10.5px] font-semibold text-slate-600 transition hover:bg-slate-50 dark:border-white/[0.12] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                          >
                            <Undo2 className="h-3 w-3" />
                            <span>Reverter p/ original</span>
                          </button>
                        </div>
                      )}
                      <FlashcardV4Preview
                        card={displayCard}
                        dark={cardDark}
                        showBack={revealed}
                        variant="review"
                        feedbackFlash={feedbackFlash}
                        onFlipRequest={() => setRevealed(true)}
                        onTextSelect={(txt) => setRevSnippet(txt)}
                      />
                    </>
                  );
                })()}

                {revEditOpen && (
                  <div
                    className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
                    onClick={() => !revEditSaving && setRevEditOpen(false)}
                  >
                    <div
                      className="flex max-h-[90dvh] w-full max-w-2xl flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-5 py-3.5 dark:border-[rgba(240,246,252,0.12)]">
                        <div className="flex min-w-0 items-center gap-2.5">
                          <h3 className="truncate text-sm font-bold">Editar card da revisão</h3>
                          <div className="inline-flex shrink-0 rounded-xl border border-slate-200 bg-slate-50 p-0.5 dark:border-white/[0.12] dark:bg-[#0D1117]">
                            <button
                              type="button"
                              onClick={() => {
                                setRevEditMode("visual");
                                setRevEditSyncVer((v) => v + 1);
                              }}
                              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                                revEditMode === "visual"
                                  ? "bg-slate-950 text-white dark:bg-sky-500 dark:text-slate-950"
                                  : "text-slate-600 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:text-white"
                              }`}
                            >
                              <Eye className="h-3 w-3" />
                              <span>Visual</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => setRevEditMode("html")}
                              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-bold transition ${
                                revEditMode === "html"
                                  ? "bg-slate-950 text-white dark:bg-sky-500 dark:text-slate-950"
                                  : "text-slate-600 hover:text-slate-950 dark:text-[#9BA3B0] dark:hover:text-white"
                              }`}
                            >
                              <Code2 className="h-3 w-3" />
                              <span>HTML</span>
                            </button>
                          </div>
                        </div>
                        <button
                          type="button"
                          disabled={revEditSaving}
                          onClick={() => setRevEditOpen(false)}
                          aria-label="Fechar editor"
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
                        <div className="grid gap-3 sm:grid-cols-2">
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
                        </div>
                        {revEditMode === "visual" ? (
                          <div className="space-y-3.5">
                            <VisualCardField
                              label="Frente (Pergunta)"
                              value={revEditFront}
                              syncVersion={revEditSyncVer}
                              dark={dark}
                              minHeightClass="min-h-[82px]"
                              onChange={setRevEditFront}
                            />
                            <VisualCardField
                              label="Verso (Resposta & Lógica)"
                              value={revEditBack}
                              syncVersion={revEditSyncVer}
                              dark={dark}
                              minHeightClass="min-h-[140px]"
                              onChange={setRevEditBack}
                            />
                          </div>
                        ) : (
                          <div className="space-y-3">
                            <CardMediaField
                              label="Frente (HTML)"
                              rows={3}
                              value={revEditFront}
                              onChange={setRevEditFront}
                              className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                            />
                            <CardMediaField
                              label="Verso (HTML)"
                              rows={5}
                              value={revEditBack}
                              onChange={setRevEditBack}
                              className={`w-full rounded-xl border px-3 py-2 font-mono text-xs ${inputSurface}`}
                            />
                          </div>
                        )}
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

                {/* Barra minimalista + gaveta sob demanda de IA / Ações do card */}
                {revealed && (
                  <>
                    <CardAiStudioPanel
                      className="mt-2.5"
                      cardKey={`rev-${curEntry.card.card_id ?? curEntry.card.note_id ?? curEntry.origIdx}`}
                      cardOriginal={{ ...curEntry.card, tags: curEntry.card.tags || [] }}
                      draft={revOptDraft}
                      studyMode={studyMode}
                      dark={cardDark}
                      collapsible
                      open={revAiPanelOpen}
                      onOpenChange={setRevAiPanelOpen}
                      onEditManual={openRevCardEditor}
                      onSuspend={suspendCurrentReviewCard}
                      onMedicalImage={() => setMedImgOpen(true)}
                      onFragment={() => {
                        const base = revOptDraft
                          ? {
                              ...curEntry.card,
                              frente: revOptDraft.frente,
                              verso: revOptDraft.verso,
                              tags: revOptDraft.tags?.length ? revOptDraft.tags : curEntry.card.tags || [],
                            }
                          : curEntry.card;
                        setSplitTarget({ mode: "review", card: { ...base, tags: base.tags ?? [] }, origIdx: curEntry.origIdx });
                      }}
                      onImprove={() => void runRevOptimize()}
                      onImproveInBackground={runRevOptimizeInBackground}
                      onContextualize={() => void handleContextualizeCurrentCard()}
                      onSubmitInstruction={(instr) => void runRevInstruction(instr)}
                      onApplyDraft={() => void approveRevOptimize()}
                      onDiscardDraft={() => {
                        setRevOptDraft(null);
                        setRevOptInstr("");
                        setRevSnippet("");
                        setRevSnippetMode(false);
                        setRevAiNote("");
                      }}
                      onChatDraft={(newCard) =>
                        setRevOptDraft({
                          ...newCard,
                          card_id: curEntry.card.card_id,
                          note_id: curEntry.card.note_id,
                          deck: curEntry.card.deck,
                          tags: newCard.tags?.length ? newCard.tags : curEntry.card.tags || [],
                        })
                      }
                      busy={busy}
                      contextualizing={contextualizing}
                      aiRunning={aiRunning}
                      onCancelAi={cancelAi}
                      aiMeta={aiMeta}
                      aiNote={revAiNote}
                      aiNoteSeq={revAiNoteSeq}
                      perguntas={revPerguntas}
                      onSubmitPerguntas={(r) => void runRevOptimize(r, false)}
                      onSkipPerguntas={() => void runRevOptimize({}, true)}
                      instruction={revOptInstr}
                      onInstructionChange={setRevOptInstr}
                      snippet={revSnippet}
                      onSnippetChange={setRevSnippet}
                      snippetMode={revSnippetMode}
                      onSnippetModeChange={setRevSnippetMode}
                    />

                    <MedicalImageModal
                      open={medImgOpen}
                      frente={(revOptDraft ?? curEntry.card).frente}
                      verso={(revOptDraft ?? curEntry.card).verso}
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
                          if (saved.enqueued_edit) onQueueChange();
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
                  </>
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
            className={`flex max-h-[88dvh] w-full flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl transition-[max-width] sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC] ${
              limitsModalTab === "catch_up" ? "max-w-2xl" : "max-w-xl"
            }`}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="border-b border-slate-100 px-5 pt-4 pb-3 dark:border-[rgba(240,246,252,0.12)]">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h3 className="text-base font-bold">Rotina de Flashcards</h3>
                  <p className="text-xs text-slate-500 dark:text-[#9BA3B0]">
                    {limitsModalTab === "catch_up"
                      ? "Escolha um ritmo e veja dia a dia como zerar seus cards acumulados"
                      : "Limites separados por tipo de card e ordem de exibição na sessão"}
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

              <div className="mt-3 grid grid-cols-2 gap-1.5 rounded-xl bg-slate-100 p-1 dark:bg-[#0D1117]">
                <button
                  type="button"
                  onClick={() => setLimitsModalTab("routine")}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                    limitsModalTab === "routine"
                      ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                      : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                  }`}
                >
                  <SlidersHorizontal className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                  <span>Rotina Normal</span>
                </button>
                <button
                  type="button"
                  onClick={() => setLimitsModalTab("catch_up")}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                    limitsModalTab === "catch_up"
                      ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                      : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                  }`}
                >
                  <Flame className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
                  <span>Colocar em Dia</span>
                  {draftRoutine.catch_up?.enabled && (
                    <span className="rounded-full bg-amber-500/20 px-1.5 py-px text-[9.5px] font-extrabold text-amber-800 dark:text-amber-300">
                      Ativo
                    </span>
                  )}
                </button>
              </div>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto p-5">
              {limitsModalTab === "catch_up" ? (
                <AnkiCatchUpPanel
                  draftRoutine={draftRoutine}
                  savedCatchUp={routineConfig.catch_up}
                  onChangeCatchUp={(nextCatchUp) =>
                    setDraftRoutine((prev) => ({ ...prev, catch_up: nextCatchUp }))
                  }
                  agendaCards={agendaCards}
                  doneKeysByDeck={todayProgress.doneKeysByDeck}
                  extraAllowance={extraAllowance}
                  filterOptions={{
                    lapsedKeys: lapsedState.carryoverKeys,
                    learningDoneKeys: todayProgress.learningDoneKeys,
                    futureScheduled,
                    studyDayKey,
                    serverDoneByDeck,
                  }}
                  subtleBtnClass={subtleBtn}
                  inputSurfaceClass={inputSurface}
                />
              ) : (
                <>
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
                </>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-5 py-3.5 dark:border-[rgba(240,246,252,0.12)]">
              <div>
                {limitsModalTab === "catch_up" && routineConfig.catch_up?.enabled && (
                  <button
                    type="button"
                    onClick={() => {
                      handleDisableCatchUp();
                      setLimitsModalOpen(false);
                      setFocusedLimitArea(null);
                    }}
                    className="rounded-xl border border-rose-200 bg-rose-50/70 px-3.5 py-2 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 active:scale-[0.98] dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-300 dark:hover:bg-rose-500/20"
                  >
                    Desativar plano
                  </button>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setLimitsModalOpen(false)}
                  className={`rounded-xl border px-4 py-2 text-xs font-semibold transition active:scale-[0.98] ${subtleBtn}`}
                >
                  Cancelar
                </button>
                {limitsModalTab === "catch_up" ? (
                  routineConfig.catch_up?.enabled ? (
                    <button
                      type="button"
                      onClick={() => commitLimitsModal(true)}
                      className="rounded-xl bg-gradient-to-r from-indigo-600 to-sky-600 px-5 py-2 text-xs font-bold text-white shadow-sm transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700"
                    >
                      Salvar alterações
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => commitLimitsModal(true)}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-amber-500 to-orange-500 px-5 py-2 text-xs font-bold text-slate-950 shadow-sm transition active:scale-[0.98] hover:from-amber-400 hover:to-orange-400"
                    >
                      <Flame className="h-3.5 w-3.5" />
                      <span>Ativar este plano</span>
                    </button>
                  )
                ) : (
                  <button
                    type="button"
                    onClick={handleSaveLimitsModal}
                    className="rounded-xl bg-gradient-to-r from-indigo-600 to-sky-600 px-5 py-2 text-xs font-bold text-white shadow-sm transition active:scale-[0.98] hover:from-indigo-700 hover:to-sky-700"
                  >
                    Salvar rotina
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {createVisited && (
        <div className={sub === "criar" ? "" : "hidden"}>
          <AnkiCardStudio
            dark={dark}
            cardDark={cardDark}
            ankiUrl={ankiUrl}
            studyMode={studyMode}
            knownDecks={areaSummaries.map((s) => s.deck)}
            prefillText={prefillText}
            prefillTag={prefillTag}
            onClearPrefill={onClearPrefill}
            onQueueChange={onQueueChange}
            onGoToSync={() => setSub("sync")}
          />
        </div>
      )}

      {collectionVisited && (
        <div className={sub === "colecao" ? "" : "hidden"}>
          <AnkiCollectionBrowser
            dark={cardDark}
            ankiUrl={ankiUrl}
            isActive={isActive && sub === "colecao"}
            studyMode={studyMode}
            externalRefreshSignal={collectionRefreshSeq}
            onCardsUpdated={handleCollectionCardsUpdated}
            onQueueChange={onQueueChange}
          />
        </div>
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
                            resetRecycleCardUiState();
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
                <div className="mx-auto max-w-2xl space-y-2.5">
                  {!recCand && (
                    <FlashcardV4Preview
                      card={selectedRec.card}
                      dark={cardDark}
                      showBack
                      onTextSelect={(txt) => setRecSnippet(txt)}
                    />
                  )}

                  <CardAiStudioPanel
                    cardKey={`rec-${selectedRec.index}-${selectedRec.card.note_id ?? selectedRec.card.card_id ?? ""}`}
                    cardOriginal={selectedRec.card}
                    draft={recCand}
                    studyMode={studyMode}
                    dark={cardDark}
                    collapsible
                    open={recAiPanelOpen}
                    onOpenChange={setRecAiPanelOpen}
                    onMedicalImage={() => setRecMedImgOpen(true)}
                    onFragment={() => {
                      const base = recCand
                        ? {
                            ...selectedRec.card,
                            frente: recCand.frente,
                            verso: recCand.verso,
                            tags: recCand.tags?.length ? recCand.tags : selectedRec.card.tags || [],
                          }
                        : selectedRec.card;
                      setSplitTarget({ mode: "recycle", card: base, origIdx: selectedRec.index });
                    }}
                    onImprove={() => void runRecOptimize()}
                    onContextualize={() => void handleContextualizeRecCard()}
                    onSubmitInstruction={(instr) => void runRecInstruction(instr)}
                    onApplyDraft={() => void approveRec()}
                    onDiscardDraft={() => {
                      setRecCand(null);
                      setRecInstr("");
                      setRecSnippet("");
                      setRecSnippetMode(false);
                      setRecAiNote("");
                    }}
                    onChatDraft={(newCard) =>
                      setRecCand({
                        ...newCard,
                        card_id: selectedRec.card.card_id,
                        note_id: selectedRec.card.note_id,
                        deck: selectedRec.card.deck,
                        tags: newCard.tags?.length ? newCard.tags : selectedRec.card.tags || [],
                      })
                    }
                    busy={busy}
                    contextualizing={contextualizing}
                    aiRunning={aiRunning}
                    onCancelAi={cancelAi}
                    aiMeta={aiMeta}
                    aiNote={recAiNote}
                    aiNoteSeq={recAiNoteSeq}
                    perguntas={recPerguntas}
                    onSubmitPerguntas={(r) => void runRecOptimize(r, false)}
                    onSkipPerguntas={() => void runRecOptimize({}, true)}
                    instruction={recInstr}
                    onInstructionChange={setRecInstr}
                    snippet={recSnippet}
                    onSnippetChange={setRecSnippet}
                    snippetMode={recSnippetMode}
                    onSnippetModeChange={setRecSnippetMode}
                  />

                  <MedicalImageModal
                    open={recMedImgOpen}
                    frente={(recCand ?? selectedRec.card).frente}
                    verso={(recCand ?? selectedRec.card).verso}
                    onClose={() => setRecMedImgOpen(false)}
                    onApplied={async (res) => {
                      const updatedCard: V4Card = {
                        ...(recCand ?? selectedRec.card),
                        frente: res.frente,
                        verso: res.verso,
                        note_id: selectedRec.card.note_id,
                        tags: (recCand ?? selectedRec.card).tags ?? [],
                      };
                      setRecCand(updatedCard);
                      setRecAiPanelOpen(true);
                      setOkMsg("Imagem médica inserida no rascunho — revise e salve.");
                    }}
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
                  const res = await syncMissingMediaFromAnki(
                    ankiUrl,
                    () => api.listMissingMedia(),
                    (batch) => api.restoreMediaBatch(batch),
                    {
                      onProgress: (label) => setMediaProgress(label),
                    }
                  );

                  if (res.uploaded > 0 || res.repairedFromCache > 0) {
                    try {
                      const refreshedAgenda = await api.getAgenda(true);
                      setAgendaCards(refreshedAgenda.cards);
                      setAgendaData(refreshedAgenda.agenda_data);
                      saveCachedAgenda({
                        agenda_data: refreshedAgenda.agenda_data,
                        agenda_idx: refreshedAgenda.agenda_idx ?? 0,
                        cards: refreshedAgenda.cards,
                      });
                    } catch {
                      // ignora falha de refresh imediato
                    }
                    setCollectionRefreshSeq((s) => s + 1);
                    const totalFixed = res.uploaded + res.repairedFromCache;
                    setOkMsg(`Pronto! ${totalFixed} imagem(ns) restaurada(s) e atualizada(s) nos cards.`);
                  } else if (res.totalMissing === 0) {
                    setOkMsg("Nenhuma imagem quebrada encontrada nos seus cards.");
                  } else {
                    setError(
                      "Não foi possível puxar as imagens. Abra o Anki Desktop no computador com o AnkiConnect ativo e tente novamente."
                    );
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
                                try {
                                  const refreshedAgenda = await api.getAgenda(true);
                                  setAgendaCards(refreshedAgenda.cards);
                                  setAgendaData(refreshedAgenda.agenda_data);
                                  saveCachedAgenda({
                                    agenda_data: refreshedAgenda.agenda_data,
                                    agenda_idx: refreshedAgenda.agenda_idx ?? 0,
                                    cards: refreshedAgenda.cards,
                                  });
                                } catch {
                                  // ignora falha de refresh imediato
                                }
                                setCollectionRefreshSeq((s) => s + 1);
                                setOkMsg(`Restauradas ${applied.uploaded} imagem(ns) nos cards.`);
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
