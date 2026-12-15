import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Clipboard,
  CloudOff,
  Download,
  Image as ImageIcon,
  Layers,
  Moon,
  MoreHorizontal,
  Plus,
  RefreshCw,
  Search,
  Send,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Trash2,
  Trophy,
  Wand2,
  X,
} from "lucide-react";
import { FlashcardV4Compare, FlashcardV4Preview, type ReviewFeedbackFlash } from "../components/FlashcardV4Preview";
import { PerguntasCard } from "../components/PerguntasCard";
import { getAnkiDecks, pullDueTodayFromAnki, sendCardsToAnki, syncQueueWithAnki } from "../lib/ankiLocal";
import {
  addExtraAllowance,
  buildReviewQueue,
  clampAreaLimit,
  computeAreaSummaries,
  enqueueOfflineAnswer,
  formatNextReviewLabel,
  getAreaVisualMeta,
  getCardReviewKey,
  getEffectiveLimit,
  getTodayKey,
  LIMIT_PRESETS,
  loadAreaLimits,
  loadCachedAgenda,
  loadExtraAllowance,
  loadOfflineOutbox,
  loadTodayProgress,
  normalizeDeckName,
  recordTodayAnswer,
  removeOfflineAnswers,
  saveAreaLimits,
  saveCachedAgenda,
  stripCardHtml,
  type OfflineAnswerItem,
} from "../lib/ankiReview";
import { api, isTransientNetworkError } from "../lib/api";
import type { AgendaCard, AnkiQueue, PerguntaPendente, V4Card } from "../lib/types";

type SubTab = "revisar" | "criar" | "reciclar" | "sync";
type CreateMode = "foto" | "texto" | "tema" | "pdf";
type ReviewView = "decks" | "session";

interface Props {
  dark: boolean;
  ankiUrl: string;
  prefillText: string;
  prefillTag: string;
  syncedAreaLimits?: Record<string, number>;
  onSaveAreaLimits?: (limits: Record<string, number>) => Promise<void> | void;
  onClearPrefill: () => void;
  onQueueChange: () => void;
}

const EASE_META: Array<{ ease: number; label: string; tone: ReviewFeedbackFlash["tone"] }> = [
  { ease: 1, label: "Errei", tone: "red" },
  { ease: 2, label: "Difícil", tone: "amber" },
  { ease: 3, label: "Bom", tone: "sky" },
  { ease: 4, label: "Fácil", tone: "emerald" },
];

export function AnkiPage({
  dark,
  ankiUrl,
  prefillText,
  prefillTag,
  syncedAreaLimits,
  onSaveAreaLimits,
  onClearPrefill,
  onQueueChange,
}: Props) {
  const [sub, setSub] = useState<SubTab>("revisar");
  const [moreOpen, setMoreOpen] = useState(false);
  const [cardDark, setCardDark] = useState(dark);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const actionLockRef = useRef(false);
  const answerLockRef = useRef(false);
  const moreMenuRef = useRef<HTMLDivElement | null>(null);

  // Revisar — estado da agenda, áreas, limites e sessão mobile
  const [agendaLoaded, setAgendaLoaded] = useState(false);
  const [agendaLoading, setAgendaLoading] = useState(false);
  const [agendaSlow, setAgendaSlow] = useState(false);
  const [agendaOffline, setAgendaOffline] = useState(false);
  const [agendaData, setAgendaData] = useState("");
  const [agendaCards, setAgendaCards] = useState<AgendaCard[]>([]);

  const [reviewView, setReviewView] = useState<ReviewView>("decks");
  const [selectedArea, setSelectedArea] = useState<string>("ALL");
  const [areaLimits, setAreaLimits] = useState<Record<string, number>>(() => loadAreaLimits());
  const [limitsModalOpen, setLimitsModalOpen] = useState(false);
  const [focusedLimitArea, setFocusedLimitArea] = useState<string | null>(null);
  const [draftLimits, setDraftLimits] = useState<Record<string, number>>({});

  const dateKey = useMemo(() => getTodayKey(agendaData), [agendaData]);
  const [todayProgress, setTodayProgress] = useState(() => loadTodayProgress(getTodayKey("")));
  const [extraAllowance, setExtraAllowance] = useState<Record<string, number>>(() => loadExtraAllowance(getTodayKey("")));
  const [skippedKeys, setSkippedKeys] = useState<string[]>([]);
  const [offlineOutbox, setOfflineOutbox] = useState<OfflineAnswerItem[]>(() => loadOfflineOutbox());
  const [flushingOutbox, setFlushingOutbox] = useState(false);

  const [revealed, setRevealed] = useState(false);
  const [feedbackFlash, setFeedbackFlash] = useState<ReviewFeedbackFlash | null>(null);
  const [revOptOpen, setRevOptOpen] = useState(false);
  const [revOptInstr, setRevOptInstr] = useState("");
  const [revOptDraft, setRevOptDraft] = useState<V4Card | null>(null);
  const [revPerguntas, setRevPerguntas] = useState<PerguntaPendente[]>([]);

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
  const [recObj, setRecObj] = useState("equilibrar");
  const [recInstr, setRecInstr] = useState("");
  const [recCand, setRecCand] = useState<V4Card | null>(null);
  const [recRefino, setRecRefino] = useState("");
  const [recPerguntas, setRecPerguntas] = useState<PerguntaPendente[]>([]);
  const [dups, setDups] = useState<Array<{ index_a: number; index_b: number; similarity: number; preview_a: string; preview_b: string }>>([]);

  // Sync
  const [queue, setQueue] = useState<AnkiQueue | null>(null);
  const [syncDeck, setSyncDeck] = useState("Residência Médica");
  const [localDecks, setLocalDecks] = useState<string[]>([]);
  const [pullDeck, setPullDeck] = useState("ALL");
  const [syncLogs, setSyncLogs] = useState<string[]>([]);

  useEffect(() => {
    setCardDark(dark);
  }, [dark]);

  // Mescla limites vindos do servidor sem sobrescrever edições locais se servidor vier vazio
  useEffect(() => {
    if (!syncedAreaLimits || typeof syncedAreaLimits !== "object") return;
    const entries = Object.entries(syncedAreaLimits);
    if (!entries.length) return;
    setAreaLimits((prev) => {
      if (Object.keys(prev).length > 0) return prev;
      return saveAreaLimits(syncedAreaLimits);
    });
  }, [syncedAreaLimits]);

  // Atualiza progresso do dia quando dateKey muda
  useEffect(() => {
    setTodayProgress(loadTodayProgress(dateKey));
    setExtraAllowance(loadExtraAllowance(dateKey));
  }, [dateKey]);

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
    if (!pending.length) {
      setOfflineOutbox([]);
      return;
    }
    setFlushingOutbox(true);
    const sentIds: string[] = [];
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
      if (sentIds.length) {
        const remaining = removeOfflineAnswers(sentIds);
        setOfflineOutbox(remaining);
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
      const nextCards = Array.isArray(res.cards) ? res.cards.filter((c) => c && typeof c === "object") : [];
      const nextDate = res.agenda_data || "";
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
      setBusy(false);
    }
  }

  // Sumário por área e fila de revisão respeitando metas configuradas
  const areaSummaries = useMemo(
    () => computeAreaSummaries(agendaCards, areaLimits, todayProgress.doneKeysByDeck, extraAllowance),
    [agendaCards, areaLimits, todayProgress.doneKeysByDeck, extraAllowance]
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

  const rawReviewQueue = useMemo(
    () => buildReviewQueue(agendaCards, areaLimits, todayProgress.doneKeysByDeck, selectedArea, extraAllowance),
    [agendaCards, areaLimits, todayProgress.doneKeysByDeck, selectedArea, extraAllowance]
  );

  const orderedReviewQueue = useMemo(() => {
    if (!skippedKeys.length) return rawReviewQueue;
    const skipOrder = new Map(skippedKeys.map((k, idx) => [k, idx]));
    return [...rawReviewQueue].sort((a, b) => {
      const sa = skipOrder.get(a.reviewKey);
      const sb = skipOrder.get(b.reviewKey);
      if (sa === undefined && sb === undefined) return 0;
      if (sa === undefined) return -1;
      if (sb === undefined) return 1;
      return sa - sb;
    });
  }, [rawReviewQueue, skippedKeys]);

  const curEntry = orderedReviewQueue.length > 0 ? orderedReviewQueue[0] : null;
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

  const openAreaReview = (deck: string) => {
    clearFeedback();
    setSelectedArea(deck);
    setSkippedKeys([]);
    setRevealed(false);
    setRevOptOpen(false);
    setRevOptDraft(null);
    setRevPerguntas([]);
    setFeedbackFlash(null);
    setReviewView("session");
  };

  const openLimitsModal = (focusDeck: string | null = null) => {
    const initial: Record<string, number> = { ...areaLimits };
    for (const s of areaSummaries) {
      if (initial[s.deck] === undefined) {
        initial[s.deck] = getEffectiveLimit(s.deck, areaLimits);
      }
    }
    setDraftLimits(initial);
    setFocusedLimitArea(focusDeck);
    setLimitsModalOpen(true);
  };

  const handleSaveLimitsModal = () => {
    const saved = saveAreaLimits(draftLimits);
    setAreaLimits(saved);
    setLimitsModalOpen(false);
    setFocusedLimitArea(null);
    setOkMsg("Metas diárias por área salvas.");
    onSaveAreaLimits?.(saved);
  };

  const handleStudyMoreInArea = () => {
    if (selectedArea === "ALL") {
      let nextExtra = extraAllowance;
      for (const s of areaSummaries) {
        if (s.pendingTotal > s.pendingInGoal) {
          nextExtra = addExtraAllowance(dateKey, s.deck, 10);
        }
      }
      setExtraAllowance({ ...nextExtra });
    } else {
      const nextExtra = addExtraAllowance(dateKey, selectedArea, 15);
      setExtraAllowance({ ...nextExtra });
    }
    setRevealed(false);
    setSkippedKeys([]);
  };

  const answerCurrent = useCallback(
    async (ease: number) => {
      if (!curEntry || answerLockRef.current || actionLockRef.current) return;
      answerLockRef.current = true;
      setBusy(true);
      try {
        clearFeedback();
        const { card, deck, reviewKey } = curEntry;
        const meta = EASE_META.find((m) => m.ease === ease) || EASE_META[2];
        setFeedbackFlash({ id: Date.now(), label: meta.label, tone: meta.tone });

        // Registra progresso diário localmente imediatamente para nunca travar nem duplicar
        const updatedProgress = recordTodayAnswer(dateKey, deck, reviewKey);
        setTodayProgress({ ...updatedProgress });
        setSkippedKeys((prev) => prev.filter((k) => k !== reviewKey));
        setRevealed(false);
        setRevOptOpen(false);
        setRevOptDraft(null);
        setRevPerguntas([]);

        if (card.card_id) {
          const payload = {
            card_id: card.card_id,
            ease,
            deck: deck || "",
            frente: stripCardHtml(card.frente).slice(0, 120),
          };
          try {
            await api.enqueueAnswer(payload);
            onQueueChange();
            if (loadOfflineOutbox().length > 0) {
              flushOfflineOutbox();
            }
          } catch (e) {
            if (isTransientNetworkError(e)) {
              const nextOutbox = enqueueOfflineAnswer(payload);
              setOfflineOutbox(nextOutbox);
              setAgendaOffline(true);
            } else {
              // Mesmo em erro de autenticação/4xx, guarda na outbox para não perder a resposta
              const nextOutbox = enqueueOfflineAnswer(payload);
              setOfflineOutbox(nextOutbox);
              setError(`Resposta salva localmente: ${(e as Error).message}`);
            }
          }
        }
      } finally {
        answerLockRef.current = false;
        setBusy(false);
      }
    },
    [curEntry, dateKey, flushOfflineOutbox, onQueueChange]
  );

  const skipCurrentCard = useCallback(() => {
    if (!curEntry || busy) return;
    const rk = curEntry.reviewKey;
    setSkippedKeys((prev) => [...prev.filter((k) => k !== rk), rk]);
    setRevealed(false);
    setRevOptOpen(false);
    setRevOptDraft(null);
    setRevPerguntas([]);
  }, [curEntry, busy]);

  // Atalhos de teclado seguros durante a sessão de revisão
  useEffect(() => {
    if (sub !== "revisar" || reviewView !== "session" || limitsModalOpen || !curEntry) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable)) {
        return;
      }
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
  }, [sub, reviewView, limitsModalOpen, curEntry, revealed, answerCurrent]);

  async function runRevOptimize(respostas?: Record<string, string>, forcar = false) {
    if (!curEntry) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.optimizeCard({
          card: { ...curEntry.card, tags: [] },
          objetivo: "equilibrar",
          instrucao_pontual: revOptInstr,
          respostas_usuario: respostas,
          forcar_continuar: forcar,
        });
        setRevPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setRevOptDraft(env.dados.card);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function approveRevOptimize() {
    if (!curEntry || !revOptDraft) return;
    await runGuarded(async () => {
      clearFeedback();
      const next = [...agendaCards];
      next[curEntry.origIdx] = { ...curEntry.card, frente: revOptDraft.frente, verso: revOptDraft.verso };
      setAgendaCards(next);
      saveCachedAgenda({ agenda_data: agendaData, agenda_idx: 0, cards: next });
      if (curEntry.card.note_id) {
        try {
          await api.enqueueEdit({ note_id: curEntry.card.note_id, frente: revOptDraft.frente, verso: revOptDraft.verso });
          onQueueChange();
          setOkMsg("Edição adicionada à Fila Mobile.");
        } catch (e) {
          setError((e as Error).message);
          return;
        }
      }
      setRevOptDraft(null);
      setRevOptInstr("");
      setRevOptOpen(false);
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
        fd.append("respostas_json", JSON.stringify(respostas || {}));
        fd.append("forcar_continuar", String(forcar));
        const env = await api.generateQuestion(fd);
        setQPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setQInfo({ gab: env.dados.gabarito_identificado, raciocinio: env.dados.raciocinio_curto });
        setGenCards(env.dados.cards || []);
        if (env.telemetria.model) setOkMsg(`${env.dados.cards.length} card(s) gerados (${env.telemetria.total_s}s).`);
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
        });
        setQPerguntas([]);
        setQInfo(null);
        setGenCards(env.dados.cards || []);
        setOkMsg(`${env.dados.cards.length} card(s) gerados (${env.telemetria.total_s}s).`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function handleEditGenerated(idx: number) {
    const instr = (editInputs[idx] || "").trim();
    if (!instr || !genCards[idx]) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.editCardSpec({ card: genCards[idx], instruction: instr });
        setGenCards((prev) => prev.map((c, i) => (i === idx ? env.dados.card : c)));
        setEditInputs((prev) => ({ ...prev, [idx]: "" }));
        setOkMsg(`Card ${idx + 1} atualizado.`);
      } catch (e) {
        setError((e as Error).message);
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
          a.download = `flashcards_v4_${new Date().toISOString().slice(0, 10)}.txt`;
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
        setError(`Anki offline ou erro: ${(e as Error).message}`);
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
        setRecItems(res.items);
        setRecSelIdx(res.items.length ? res.items[0].index : null);
        setRecCand(null);
        setRecPerguntas([]);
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
          objetivo: recObj,
          instrucao_pontual: recInstr,
          respostas_usuario: respostas,
          forcar_continuar: forcar,
        });
        setRecPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setRecCand(env.dados.card);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function approveRec() {
    if (!selectedRec || !recCand) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const r = await api.acervoReplace(selectedRec.index, recCand, true);
        setRecCand(null);
        setRecItems((prev) => prev.map((it) => (it.index === selectedRec.index ? { ...it, card: recCand } : it)));
        if (r.enqueued_edit) onQueueChange();
        setOkMsg(`Card #${selectedRec.index} salvo${r.enqueued_edit ? " e enfileirado para o Anki Desktop." : "."}`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function handleOneClickSync() {
    if (!queue) return;
    await runGuarded(async () => {
      clearFeedback();
      setSyncLogs(["Iniciando sincronização com AnkiConnect local..."]);
      try {
        if (loadOfflineOutbox().length > 0) {
          await flushOfflineOutbox();
        }
        const freshQueue = await api.getQueue(true);
        const res = await syncQueueWithAnki(ankiUrl, freshQueue, syncDeck);
        const nextLogs = [...res.logs];
        const { applied_answers, applied_note_ids, applied_new_fingerprints } = res.ackPayload;
        if (applied_answers.length || applied_note_ids.length || applied_new_fingerprints.length) {
          const ack = await api.ackQueue(res.ackPayload);
          setQueue(ack.queue);
          onQueueChange();
          nextLogs.push(
            `Fila confirmada no servidor: removidos ${ack.removed.respostas} resp., ${ack.removed.edicoes} ed., ${ack.removed.novos} novos.`
          );
        }
        if (res.errors > 0) {
          nextLogs.push(`ATENÇÃO: ${res.errors} item(ns) não confirmados permaneceram na fila.`);
          setError(`${res.errors} item(ns) não confirmados pelo Anki permaneceram na fila.`);
        } else {
          setOkMsg("Sincronização concluída sem erros.");
        }
        setSyncLogs(nextLogs);
      } catch (e) {
        setError(`Falha ao sincronizar: ${(e as Error).message}`);
      }
    });
  }

  async function handleOneClickPullAgenda() {
    await runGuarded(async () => {
      clearFeedback();
      try {
        const ag = await pullDueTodayFromAnki(ankiUrl, pullDeck, 300);
        const saved = await api.saveAgenda(ag);
        setAgendaCards(ag.cards);
        setAgendaData(saved.agenda_data);
        setAgendaLoaded(true);
        setAgendaOffline(false);
        saveCachedAgenda({ agenda_data: saved.agenda_data, agenda_idx: 0, cards: ag.cards });
        setSkippedKeys([]);
        setRevealed(false);
        setOkMsg(`Agenda enviada para a nuvem: ${saved.count} card(s) devido(s).`);
      } catch (e) {
        setError(`Erro ao puxar agenda: ${(e as Error).message}`);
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
    Object.keys(draftLimits).forEach((k) => set.add(k));
    return Array.from(set);
  }, [areaSummaries, draftLimits]);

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
                      {totalPendingAgendaAll} disponíveis
                      {agendaData ? ` · ${agendaData}` : ""}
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
                  className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition ${subtleBtn}`}
                >
                  <SlidersHorizontal className="h-3.5 w-3.5 text-sky-500" />
                  <span>Limites por Área</span>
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
                  className="flex min-h-[50px] w-full items-center justify-between rounded-2xl bg-sky-600 px-4 py-3 text-sm font-bold text-white shadow-sm transition active:scale-[0.99] hover:bg-sky-700 disabled:cursor-not-allowed disabled:opacity-50"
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
              <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-sky-500/12 text-sky-500">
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
                  className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700"
                >
                  Ir para Sincronizar
                </button>
                <button
                  type="button"
                  onClick={() => loadAgendaFromServer(true)}
                  className={`rounded-xl border px-4 py-2 text-xs font-medium ${subtleBtn}`}
                >
                  Recarregar agenda
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-2.5">
              {areaSummaries.map((area) => {
                const visual = getAreaVisualMeta(area.deck);
                const hasBreakdown = area.newCount > 0 || area.reviewCount > 0;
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
                    className="group relative flex cursor-pointer items-stretch overflow-hidden rounded-2xl border border-slate-200/90 bg-white shadow-2xs transition active:scale-[0.995] hover:border-sky-300 hover:shadow-sm dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:hover:border-sky-500/50"
                  >
                    <div className={`w-1.5 shrink-0 ${visual.accentBar}`} />

                    <div className="flex flex-1 flex-col gap-2.5 p-4">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className={`h-2 w-2 shrink-0 rounded-full ${visual.dotColor}`} />
                            <h3 className="truncate text-sm font-bold tracking-tight text-slate-950 dark:text-[#F0F6FC]">
                              {area.deck}
                            </h3>
                          </div>
                          <p className="mt-0.5 text-[11px] tabular-nums text-slate-500 dark:text-[#9BA3B0]">
                            {hasBreakdown
                              ? `${area.reviewCount + area.learningCount} rev · ${area.newCount} novos · ${area.totalAgenda} no baralho`
                              : `${area.totalAgenda} card(s) carregados`}
                          </p>
                        </div>

                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            aria-label={`Configurar limite de ${area.deck}`}
                            title={`Configurar limite diário (${area.dailyLimit})`}
                            onClick={(e) => {
                              e.stopPropagation();
                              openLimitsModal(area.deck);
                            }}
                            className="inline-flex h-8 w-8 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#9BA3B0] dark:hover:bg-slate-700 dark:hover:text-[#F0F6FC]"
                          >
                            <SlidersHorizontal className="h-3.5 w-3.5" />
                          </button>
                          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl text-slate-400 group-hover:text-sky-600 dark:text-[#9BA3B0] dark:group-hover:text-sky-400">
                            <ArrowRight className="h-4 w-4" />
                          </span>
                        </div>
                      </div>

                      {/* Badges de alto contraste + barra de progresso */}
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold tabular-nums ${
                              area.pendingTotal > 0
                                ? visual.badgeBg + " " + visual.badgeText
                                : "border-slate-200 bg-slate-100 text-slate-500 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#9BA3B0]"
                            }`}
                          >
                            {area.pendingTotal} pendentes
                          </span>

                          <span
                            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold tabular-nums ${
                              area.goalReached
                                ? "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300"
                                : "border-slate-200 bg-slate-100 text-slate-800 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                            }`}
                          >
                            Meta: {area.doneToday} / {area.effectiveLimit}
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
        <div className="mx-auto flex w-full max-w-md flex-1 flex-col">
          {/* Topo ultrafino durante revisão */}
          <div className="mb-3 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => {
                  setReviewView("decks");
                  setRevealed(false);
                  setRevOptOpen(false);
                  setRevOptDraft(null);
                }}
                className={`inline-flex items-center gap-1 rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition ${subtleBtn}`}
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                <span>Áreas</span>
              </button>

              <div className="min-w-0 flex-1 text-center">
                <span className="inline-block max-w-full truncate rounded-full bg-white px-2.5 py-0.5 text-xs font-semibold text-slate-700 shadow-2xs ring-1 ring-slate-200/80 dark:bg-[#161B22] dark:text-[#F0F6FC] dark:ring-[rgba(240,246,252,0.12)]">
                  {selectedArea === "ALL" ? curEntry?.deck || "Todas as Áreas" : selectedArea}
                </span>
              </div>

              <div className="flex items-center gap-1.5">
                <span className="text-xs font-bold tabular-nums text-slate-700 dark:text-[#F0F6FC]">
                  {currentCardDisplay} / {Math.max(1, sessionTotalTarget)}
                </span>
                <button
                  type="button"
                  aria-label="Alternar cor do card"
                  title={cardDark ? "Card claro" : "Card escuro"}
                  onClick={() => setCardDark((v) => !v)}
                  className={`inline-flex h-7 w-7 items-center justify-center rounded-lg border transition ${subtleBtn}`}
                >
                  {cardDark ? <Sun className="h-3.5 w-3.5 text-amber-400" /> : <Moon className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>

            <div className="h-1 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-white/[0.08]">
              <div
                className="h-full rounded-full bg-sky-500 transition-all duration-300"
                style={{ width: `${progressPct}%` }}
              />
            </div>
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
                      className="flex min-h-[48px] w-full items-center justify-center gap-2 rounded-2xl bg-sky-600 px-4 py-3 text-sm font-semibold text-white shadow-sm transition active:scale-[0.99] hover:bg-sky-700"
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
                    className={`flex min-h-[46px] w-full items-center justify-center gap-2 rounded-2xl border px-4 py-2.5 text-xs font-semibold transition ${subtleBtn}`}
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
                />

                {/* Painel recolhido opcional de otimização V4 */}
                {revealed && (
                  <div className="mt-3">
                    {!revOptOpen ? (
                      <div className="flex justify-center">
                        <button
                          type="button"
                          onClick={() => setRevOptOpen(true)}
                          className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-medium text-slate-500 transition hover:border-sky-200 hover:text-sky-700 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:border-sky-500/40 dark:hover:text-sky-300"
                        >
                          <Wand2 className="h-3 w-3" />
                          <span>Otimizar este card para V4</span>
                        </button>
                      </div>
                    ) : (
                      <div className={`rounded-2xl border p-4 ${cardSurface}`}>
                        <div className="mb-2.5 flex items-center justify-between">
                          <span className="text-xs font-semibold">Otimizar este card para V4</span>
                          <button
                            type="button"
                            onClick={() => setRevOptOpen(false)}
                            className="text-xs text-slate-500 hover:text-slate-800 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                          >
                            Recolher
                          </button>
                        </div>
                        <div className="flex gap-2">
                          <input
                            className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                            value={revOptInstr}
                            onChange={(e) => setRevOptInstr(e.target.value)}
                            placeholder="O que melhorar? (opcional)"
                          />
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => runRevOptimize()}
                            className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                          >
                            {busy ? "Gerando..." : "Gerar V4"}
                          </button>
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
                          <div className="mt-3 space-y-2.5">
                            <FlashcardV4Compare original={curEntry.card} updated={revOptDraft} dark={cardDark} />
                            <div className="flex gap-2">
                              <button
                                type="button"
                                disabled={busy}
                                onClick={approveRevOptimize}
                                className="rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                              >
                                Aprovar e enfileirar edição
                              </button>
                              <button
                                type="button"
                                onClick={() => setRevOptDraft(null)}
                                className={`rounded-lg border px-3 py-2 text-xs font-medium ${subtleBtn}`}
                              >
                                Descartar
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Barra fixa inferior ao alcance do polegar */}
              <div className="sticky bottom-0 z-20 -mx-3 mt-auto border-t border-slate-200/90 bg-[#F3F5F9]/95 px-3 pt-2.5 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur-md sm:mx-0 sm:rounded-2xl sm:border sm:px-3 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]/92">
                {!revealed ? (
                  <div className="grid grid-cols-4 gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setRevealed(true)}
                      className="col-span-3 min-h-[52px] rounded-2xl bg-sky-600 py-3 text-sm font-bold text-white shadow-sm transition active:scale-[0.97] hover:bg-sky-700 disabled:opacity-50"
                    >
                      Mostrar resposta
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={skipCurrentCard}
                      className={`min-h-[52px] rounded-2xl border py-3 text-xs font-semibold transition active:scale-[0.97] ${subtleBtn}`}
                    >
                      Pular
                    </button>
                  </div>
                ) : (
                  <div className="grid grid-cols-4 gap-2">
                    {EASE_META.map((item, idx) => {
                      const intervalLabel = formatNextReviewLabel(curEntry.card.next_reviews?.[idx]);
                      const btnTone =
                        item.ease === 1
                          ? "border-red-200 bg-red-50 text-red-700 hover:bg-red-100 dark:border-red-500/40 dark:bg-red-950/55 dark:text-red-200 dark:hover:bg-red-950/80"
                          : item.ease === 2
                          ? "border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100 dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-200 dark:hover:bg-amber-950/75"
                          : item.ease === 3
                          ? "border-sky-500 bg-sky-600 text-white hover:bg-sky-700 dark:border-sky-400/60 dark:bg-sky-600 dark:text-white dark:hover:bg-sky-500"
                          : "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-emerald-950/50 dark:text-emerald-200 dark:hover:bg-emerald-950/75";

                      return (
                        <button
                          key={item.ease}
                          type="button"
                          disabled={busy}
                          onClick={() => answerCurrent(item.ease)}
                          className={`flex min-h-[54px] flex-col items-center justify-center rounded-2xl border px-1.5 py-2 transition active:scale-[0.95] disabled:opacity-50 ${btnTone}`}
                        >
                          <span className="text-xs font-bold leading-tight">{item.label}</span>
                          {intervalLabel && (
                            <span className="mt-0.5 text-[10px] font-medium leading-none opacity-85 tabular-nums">
                              {intervalLabel}
                            </span>
                          )}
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

      {/* === MODAL / GAVETA "LIMITES POR ÁREA" === */}
      {limitsModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-0 backdrop-blur-[2px] sm:items-center sm:p-4"
          onClick={() => setLimitsModalOpen(false)}
        >
          <div
            className="flex max-h-[85dvh] w-full max-w-lg flex-col rounded-t-3xl border border-slate-200 bg-white text-slate-900 shadow-2xl sm:rounded-3xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4 dark:border-[rgba(240,246,252,0.12)]">
              <div>
                <h3 className="text-base font-bold">Limites por Área</h3>
                <p className="text-xs text-slate-500 dark:text-[#9BA3B0]">
                  Quantidade máxima de cards por dia em cada baralho (0 = pausado)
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

            <div className="flex-1 space-y-3 overflow-y-auto p-5">
              {modalAreaNames.length === 0 ? (
                <p className="text-center text-xs text-slate-500 dark:text-[#9BA3B0]">
                  Nenhuma área carregada ainda. Sincronize a agenda primeiro.
                </p>
              ) : (
                modalAreaNames.map((deckName) => {
                  const val = getEffectiveLimit(deckName, draftLimits);
                  const visual = getAreaVisualMeta(deckName);
                  const isFocused = focusedLimitArea === deckName;
                  return (
                    <div
                      key={deckName}
                      className={`rounded-2xl border p-3.5 transition ${
                        isFocused
                          ? "border-sky-500 bg-sky-50/40 ring-1 ring-sky-500/40 dark:bg-sky-950/20"
                          : "border-slate-200 bg-slate-50/70 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/70"
                      }`}
                    >
                      <div className="mb-2.5 flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${visual.dotColor}`} />
                          <span className="truncate text-xs font-bold">{deckName}</span>
                        </div>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() =>
                              setDraftLimits((prev) => ({
                                ...prev,
                                [deckName]: clampAreaLimit(val - 5),
                              }))
                            }
                            className={`h-7 w-7 rounded-lg border text-xs font-bold ${subtleBtn}`}
                          >
                            -
                          </button>
                          <input
                            type="number"
                            min={0}
                            max={500}
                            value={val}
                            onChange={(e) =>
                              setDraftLimits((prev) => ({
                                ...prev,
                                [deckName]: clampAreaLimit(e.target.value, 0),
                              }))
                            }
                            className={`h-7 w-16 rounded-lg border px-2 text-center text-xs font-bold tabular-nums ${inputSurface}`}
                          />
                          <button
                            type="button"
                            onClick={() =>
                              setDraftLimits((prev) => ({
                                ...prev,
                                [deckName]: clampAreaLimit(val + 5),
                              }))
                            }
                            className={`h-7 w-7 rounded-lg border text-xs font-bold ${subtleBtn}`}
                          >
                            +
                          </button>
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-1.5">
                        {LIMIT_PRESETS.map((preset) => (
                          <button
                            key={preset}
                            type="button"
                            onClick={() => setDraftLimits((prev) => ({ ...prev, [deckName]: preset }))}
                            className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold tabular-nums transition ${
                              val === preset
                                ? "border-sky-500 bg-sky-600 text-white"
                                : subtleBtn
                            }`}
                          >
                            {preset}
                          </button>
                        ))}
                        <button
                          type="button"
                          onClick={() => setDraftLimits((prev) => ({ ...prev, [deckName]: 0 }))}
                          className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold tabular-nums transition ${
                            val === 0 ? "border-amber-500 bg-amber-600 text-white" : subtleBtn
                          }`}
                        >
                          Pausar (0)
                        </button>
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
                className={`rounded-xl border px-4 py-2 text-xs font-semibold ${subtleBtn}`}
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleSaveLimitsModal}
                className="rounded-xl bg-sky-600 px-5 py-2 text-xs font-bold text-white hover:bg-sky-700"
              >
                Salvar limites
              </button>
            </div>
          </div>
        </div>
      )}

      {sub === "criar" && (
        <div className="space-y-4">
          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="mb-3 flex flex-wrap gap-1.5">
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

            <div className="mb-3 grid grid-cols-1 gap-3 sm:grid-cols-4">
              <div className="sm:col-span-3">
                <label className="mb-1 block text-xs font-semibold text-slate-700 dark:text-[#9BA3B0]">Tag padrão</label>
                <input
                  className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`}
                  value={tagPadrao}
                  onChange={(e) => setTagPadrao(e.target.value)}
                  placeholder="Ex.: Cardiologia::SCA"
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
                  <input className={`rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={qGab} onChange={(e) => setQGab(e.target.value)} placeholder="Gabarito (ex.: C)" />
                  <input className={`rounded-lg border px-3 py-2 text-xs sm:col-span-2 ${inputSurface}`} value={qFoco} onChange={(e) => setQFoco(e.target.value)} placeholder="Ponto que achou mais interessante (opcional)" />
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
                <input className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Orientação opcional" />
                <button type="button" disabled={busy || !srcText.trim()} onClick={() => runTextGenerate(srcText)} className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4"}
                </button>
              </div>
            )}

            {createMode === "tema" && (
              <div className="space-y-2.5">
                <input className={`w-full rounded-xl border px-3.5 py-2.5 text-sm ${inputSurface}`} value={temaText} onChange={(e) => setTemaText(e.target.value)} placeholder="Ex.: Diagnóstico e conduta no IAM de VD" />
                <input className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Foco opcional (ex.: nível SUS-SP / ENARE)" />
                <button type="button" disabled={busy || !temaText.trim()} onClick={() => runTextGenerate(`Tema: ${temaText}`)} className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4 do tema"}
                </button>
              </div>
            )}

            {createMode === "pdf" && (
              <div className="space-y-2.5">
                <input
                  type="file"
                  accept="application/pdf"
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
                  <div className="mt-3 flex gap-2">
                    <input
                      className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                      value={editInputs[i] || ""}
                      onChange={(e) => setEditInputs((prev) => ({ ...prev, [i]: e.target.value }))}
                      placeholder="Pedir alteração pontual (ex.: tirar item 2, trocar para tabela...)"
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
                <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                  <div className="mb-3 flex flex-wrap gap-2">
                    <select className={`rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`} value={recObj} onChange={(e) => setRecObj(e.target.value)}>
                      <option value="equilibrar" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Equilibrar</option>
                      <option value="compactar" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Compactar</option>
                      <option value="detalhar" className="bg-white text-slate-900 dark:bg-[#161B22] dark:text-[#F0F6FC]">Detalhar</option>
                    </select>
                    <input className={`min-w-[200px] flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`} value={recInstr} onChange={(e) => setRecInstr(e.target.value)} placeholder="Instrução pontual (opcional)" />
                    <button type="button" disabled={busy} onClick={() => runRecOptimize()} className="rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                      {busy ? "Gerando..." : "Gerar versão V4"}
                    </button>
                  </div>

                  <PerguntasCard perguntas={recPerguntas} loading={busy} onSubmit={(r) => runRecOptimize(r, false)} onSkip={() => runRecOptimize({}, true)} />

                  {recCand ? (
                    <div className="space-y-3">
                      <FlashcardV4Compare original={selectedRec.card} updated={recCand} dark={cardDark} />
                      <div className="flex gap-2">
                        <input className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`} value={recRefino} onChange={(e) => setRecRefino(e.target.value)} placeholder="Refino fino..." />
                        <button
                          type="button"
                          disabled={busy || !recRefino.trim()}
                          onClick={() =>
                            runGuarded(async () => {
                              try {
                                const env = await api.editCardSpec({ card: recCand, instruction: recRefino });
                                setRecCand(env.dados.card);
                                setRecRefino("");
                              } catch (e) {
                                setError((e as Error).message);
                              }
                            })
                          }
                          className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${subtleBtn}`}
                        >
                          Refinar
                        </button>
                      </div>
                      <div className="flex gap-2">
                        <button type="button" disabled={busy} onClick={approveRec} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">Aprovar e salvar no acervo</button>
                        <button type="button" onClick={() => setRecCand(null)} className={`rounded-xl border px-3.5 py-2 text-xs font-medium ${subtleBtn}`}>Descartar</button>
                      </div>
                    </div>
                  ) : (
                    <FlashcardV4Preview card={selectedRec.card} dark={cardDark} showBack />
                  )}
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
            <div className="text-sm font-bold">1. Sincronizar Fila Mobile → Anki Desktop (1 clique)</div>
            <p className="mt-1 mb-3 text-xs text-slate-600 dark:text-[#9BA3B0]">
              Aplica respostas, atualiza notas preservando SM-2/FSRS e remove do servidor apenas os itens confirmados pelo Anki.
            </p>
            <div className="flex flex-wrap gap-2">
              <input className={`min-w-[200px] flex-1 rounded-xl border px-3 py-2 text-xs ${inputSurface}`} value={syncDeck} onChange={(e) => setSyncDeck(e.target.value)} />
              <button
                type="button"
                disabled={busy || !queue || queue.respostas_pendentes.length + queue.edicoes_pendentes.length + queue.novos_pendentes.length === 0}
                onClick={handleOneClickSync}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-40"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {busy ? "Sincronizando..." : "Sincronizar fila agora"}
              </button>
            </div>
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
        </div>
      )}
    </div>
  );
}
