import type {
  AgendaCard,
  AnkiCatchUpConfig,
  AnkiCatchUpDeckDistribution,
  AnkiCatchUpNewPolicy,
  AnkiCatchUpPacing,
  AnkiCatchUpStrategy,
  AnkiCatchUpTargetMode,
  AnkiRoutineConfig,
  AreaTypeLimits,
} from "./types";

export const CATCH_UP_DAY_PRESETS = [3, 5, 7, 10, 14, 21, 30] as const;
export const CATCH_UP_CAP_PRESETS = [40, 60, 80, 100, 150, 200] as const;
export const CATCH_UP_MINUTE_PRESETS = [15, 30, 45, 60, 90] as const;
export const CATCH_UP_SECONDS_PRESETS = [15, 20, 30, 45] as const;

const VALID_TARGET_MODES = new Set<AnkiCatchUpTargetMode>(["by_days", "by_daily_cap", "by_minutes"]);
const VALID_STRATEGIES = new Set<AnkiCatchUpStrategy>([
  "smart_triage",
  "retrievability_first",
  "recent_first",
  "short_ivl_first",
  "mature_first",
  "high_risk_first",
  "oldest_first",
]);
const VALID_PACINGS = new Set<AnkiCatchUpPacing>(["steady", "ramp_up", "front_loaded"]);
const VALID_NEW_POLICIES = new Set<AnkiCatchUpNewPolicy>(["pause", "reduced", "keep"]);
const VALID_DISTRIBUTIONS = new Set<AnkiCatchUpDeckDistribution>(["proportional", "balanced"]);

const MAX_SIMULATION_DAYS = 90;

export interface CatchUpStrategyMeta {
  id: AnkiCatchUpStrategy;
  label: string;
  shortLabel: string;
  description: string;
  recommended?: boolean;
}

export const CATCH_UP_STRATEGIES: readonly CatchUpStrategyMeta[] = [
  {
    id: "smart_triage",
    label: "Triagem Inteligente",
    shortLabel: "Triagem IA/SRS",
    description:
      "Protege os cards em dia/recentes (≤2d), prioriza os de maior chance de acerto e drena 25% do atraso profundo por dia sem colapsar sua retenção.",
    recommended: true,
  },
  {
    id: "retrievability_first",
    label: "Maior chance de acerto",
    shortLabel: "Recuperáveis",
    description:
      "Ordena pelo menor atraso proporcional (atraso ÷ intervalo). Maximiza acertos hoje e joga cards recuperáveis meses à frente.",
  },
  {
    id: "recent_first",
    label: "Mais recentes primeiro",
    shortLabel: "Recentes",
    description:
      "Protocolo clássico de Catch-Up do Anki: resolve primeiro o que venceu recentemente para impedir novo acúmulo.",
  },
  {
    id: "short_ivl_first",
    label: "Intervalos curtos primeiro",
    shortLabel: "Ivl curto",
    description:
      "Ataca cards jovens/frágeis (intervalos curtos) que perdem memória mais rápido a cada dia de atraso.",
  },
  {
    id: "mature_first",
    label: "Maduros primeiro (alívio rápido)",
    shortLabel: "Maduros",
    description:
      "Limpa rapidamente cards consolidados de intervalo longo, reduzindo o volume visual da fila logo no início.",
  },
  {
    id: "high_risk_first",
    label: "Críticos / mais erros primeiro",
    shortLabel: "Críticos",
    description:
      "Prioriza cards atrasados com maior histórico de lapsos e menor facilidade (ideal em reta final pré-prova).",
  },
  {
    id: "oldest_first",
    label: "Mais atrasados primeiro",
    shortLabel: "Mais antigos",
    description:
      "Limpeza cronológica tradicional, atacando os cards mais antigos da fila primeiro.",
  },
];

export const CATCH_UP_LOG_KEY = "estudos_v2_anki_catchup_log_v1";

export interface CatchUpStorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface CatchUpDayLogEntry {
  date: string;
  plannedReviews: number;
  doneReviews: number;
  reviewAnswers: number;
  reviewLapses: number;
  pendingAtEnd: number;
}

export type CatchUpAdaptationStatus =
  | "on_track"
  | "ahead"
  | "slightly_behind"
  | "auto_rebalanced"
  | "expired_rebalanced"
  | "high_lapse_warning";

export type CatchUpAdaptationAction =
  | "apply_extended_date"
  | "allow_intensive"
  | "switch_to_smart"
  | "pause_new_cards"
  | "use_real_pace";

export interface CatchUpAdaptationInfo {
  status: CatchUpAdaptationStatus;
  baselineDailyTarget: number;
  strictDailyNeeded: number;
  adaptedDailyTarget: number;
  autoExtendedDays: number;
  missedDaysCount: number;
  realActiveAvgPace: number | null;
  observedLapseRatePct: number | null;
  observedReviewAnswers: number;
  highLapseAlert: boolean;
  headline: string;
  detail: string;
  recommendedAction?: CatchUpAdaptationAction;
}

export interface CatchUpFutureEntryLike {
  answeredStudyDay: string;
  dueDate: string;
}

export interface CatchUpFilterOptions {
  lapsedKeys?: ReadonlySet<string> | string[];
  learningDoneKeys?: ReadonlySet<string> | string[];
  futureScheduled?: Record<string, CatchUpFutureEntryLike>;
  studyDayKey?: string;
  serverDoneByDeck?: Record<string, { new?: number; review?: number; learning?: number; total?: number }>;
  /** Se true, usa target_days diretamente (útil no preview ao editar no modal antes de salvar). */
  ignoreSavedEndDate?: boolean;
  /** Histórico diário opcional do modo Colocar em Dia (se omitido no navegador, lê automaticamente do localStorage). */
  catchUpLog?: CatchUpDayLogEntry[];
}

export interface OverdueBuckets {
  dueToday: number; // 0 dias
  mild: number; // 1-3 dias
  moderate: number; // 4-14 dias
  high: number; // 15-30 dias
  critical: number; // > 30 dias
}

export interface BacklogDeckStats {
  deck: string;
  pendingReviews: number;
  overdueReviews: number;
  dueTodayReviews: number;
  pendingLearning: number;
  pendingNew: number;
  doneReviewToday: number;
  doneNewToday: number;
  doneLearningToday: number;
  startOfDayReviews: number;
  avgOverdueDays: number;
  maxOverdueDays: number;
  avgRetrievabilityPct: number;
  estimatedMinutes: number;
}

export interface BacklogDiagnostics {
  totalPendingReviews: number;
  overdueReviews: number;
  dueTodayReviews: number;
  pendingLearning: number;
  pendingNew: number;
  doneReviewToday: number;
  doneNewToday: number;
  doneLearningToday: number;
  startOfDayReviews: number;
  buckets: OverdueBuckets;
  avgOverdueDays: number;
  maxOverdueDays: number;
  avgRetrievabilityPct: number;
  projectedLapseRatePct: number;
  estimatedTotalMinutes: number;
  severityLevel: "calm" | "moderate" | "heavy" | "critical";
  referenceMaxDue: number | null;
  decks: BacklogDeckStats[];
}

export interface CatchUpDayScheduleItem {
  dayIndex: number; // 1-based
  dateKey: string;
  weekday: number; // 0=Dom .. 6=Sáb
  isWeekend: boolean;
  plannedBacklogReviews: number;
  projectedReboundReviews: number;
  plannedLearningCards: number;
  plannedNewCards: number;
  totalPlannedReviews: number;
  totalPlannedCards: number;
  remainingBacklogAfter: number;
  estimatedMinutes: number;
}

export interface CatchUpDeckAllocation {
  deck: string;
  included: boolean;
  priority: boolean;
  pendingReviews: number;
  doneReviewToday: number;
  pendingLearning: number;
  pendingNew: number;
  todayReviewLimit: number;
  todayNewLimit: number;
  todayRemainingReviews: number;
  estimatedMinutesToday: number;
}

export interface CatchUpPlan {
  config: AnkiCatchUpConfig;
  studyDayKey: string;
  diagnostics: BacklogDiagnostics;
  effectiveTargetDays: number;
  currentDayNumber: number;
  totalPlanDays: number;
  estimatedDaysToClear: number;
  projectedClearDate: string;
  cappedAtMaxDays: boolean;
  todayReviewTargetTotal: number;
  todayReviewRemainingTotal: number;
  todayLearningTotal: number;
  todayNewTotal: number;
  todayTotalCards: number;
  todayEstimatedMinutes: number;
  totalProjectedRebound: number;
  todayLimitsByDeck: Record<string, AreaTypeLimits>;
  deckAllocations: CatchUpDeckAllocation[];
  schedule: CatchUpDayScheduleItem[];
  activeDecks: string[];
  allDecks: string[];
  isBacklogCleared: boolean;
  adaptation: CatchUpAdaptationInfo;
}

// --- Utilitários internos sem dependência circular ---

function clampInt(val: unknown, fallback: number, min: number, max: number): number {
  const n = Number(val);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(min, Math.min(max, Math.round(n)));
}

function isIsoDateKey(value: unknown): value is string {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value.trim());
}

function addDaysIso(dayKey: string, days: number): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dayKey || "").trim());
  if (!m) return dayKey;
  const baseUtc = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const next = new Date(baseUtc + Math.round(days) * 86_400_000);
  const y = next.getUTCFullYear();
  const mo = String(next.getUTCMonth() + 1).padStart(2, "0");
  const d = String(next.getUTCDate()).padStart(2, "0");
  return `${y}-${mo}-${d}`;
}

function diffDaysIso(startDayKey: string, endDayKey: string): number {
  const m1 = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(startDayKey || "").trim());
  const m2 = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(endDayKey || "").trim());
  if (!m1 || !m2) return 0;
  const t1 = Date.UTC(Number(m1[1]), Number(m1[2]) - 1, Number(m1[3]));
  const t2 = Date.UTC(Number(m2[1]), Number(m2[2]) - 1, Number(m2[3]));
  return Math.round((t2 - t1) / 86_400_000);
}

function getIsoWeekday(dayKey: string): number {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dayKey || "").trim());
  if (!m) return 1;
  return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).getUTCDay();
}

function getFallbackStudyDayKey(): string {
  const now = new Date();
  const shifted = new Date(now.getTime());
  shifted.setHours(shifted.getHours() - 4);
  const y = shifted.getFullYear();
  const m = String(shifted.getMonth() + 1).padStart(2, "0");
  const d = String(shifted.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function normalizeDeck(deck?: string | null): string {
  const clean = String(deck || "").trim();
  return clean || "Sem baralho";
}

function isSuspended(card?: Partial<AgendaCard> | null): boolean {
  if (!card) return false;
  if (typeof card.suspended === "boolean") return card.suspended;
  return card.queue === -1;
}

function isLearning(card?: Partial<AgendaCard> | null): boolean {
  return card?.type === 1 || card?.type === 3;
}

function isNew(card?: Partial<AgendaCard> | null): boolean {
  return card?.type === 0;
}

function getCardKey(card: Pick<AgendaCard, "card_id" | "note_id" | "deck" | "frente">, index = 0): string {
  if (card && typeof card.card_id === "number" && card.card_id > 0) {
    return `cid:${card.card_id}`;
  }
  if (card && typeof card.note_id === "number" && card.note_id > 0) {
    return `nid:${card.note_id}:${index}`;
  }
  const snippet = String(card?.frente || "")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 40);
  return `idx:${index}:${normalizeDeck(card?.deck)}:${snippet}`;
}

function isDeferred(
  key: string,
  studyDayKey: string,
  futureScheduled?: Record<string, CatchUpFutureEntryLike> | null
): boolean {
  if (!futureScheduled || !studyDayKey) return false;
  const entry = futureScheduled[key];
  if (!entry) return false;
  return entry.answeredStudyDay !== studyDayKey && entry.dueDate > studyDayKey;
}

function toStringSet(val?: ReadonlySet<string> | string[]): Set<string> {
  if (!val) return new Set();
  return val instanceof Set ? new Set(val) : new Set(val);
}

function cleanStringArray(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const item of raw) {
    const s = String(item || "").trim();
    if (s && !seen.has(s)) {
      seen.add(s);
      out.push(s);
    }
  }
  return out;
}

// --- Configuração padrão e sanitização ---

export function createDefaultCatchUpConfig(studyDayKey?: string): AnkiCatchUpConfig {
  return {
    enabled: false,
    target_mode: "by_days",
    target_days: 7,
    daily_review_cap: 100,
    daily_minutes_budget: 35,
    seconds_per_card: 20,
    strategy: "smart_triage",
    pacing: "steady",
    new_cards_policy: "pause",
    deck_distribution: "proportional",
    included_decks: [],
    priority_decks: [],
    include_rebound: true,
    lighter_weekends: false,
    ...(studyDayKey && isIsoDateKey(studyDayKey) ? { started_day: studyDayKey } : {}),
  };
}

export function sanitizeCatchUpConfig(raw: unknown): AnkiCatchUpConfig {
  const def = createDefaultCatchUpConfig();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return def;
  const obj = raw as Record<string, unknown>;

  const rawTargetMode = String(obj.target_mode || def.target_mode) as AnkiCatchUpTargetMode;
  const target_mode: AnkiCatchUpTargetMode = VALID_TARGET_MODES.has(rawTargetMode)
    ? rawTargetMode
    : def.target_mode;

  const rawStrategy = String(obj.strategy || def.strategy) as AnkiCatchUpStrategy;
  const strategy: AnkiCatchUpStrategy = VALID_STRATEGIES.has(rawStrategy) ? rawStrategy : def.strategy;

  const rawPacing = String(obj.pacing || def.pacing) as AnkiCatchUpPacing;
  const pacing: AnkiCatchUpPacing = VALID_PACINGS.has(rawPacing) ? rawPacing : def.pacing;

  const rawNewPolicy = String(obj.new_cards_policy || def.new_cards_policy) as AnkiCatchUpNewPolicy;
  const new_cards_policy: AnkiCatchUpNewPolicy = VALID_NEW_POLICIES.has(rawNewPolicy)
    ? rawNewPolicy
    : def.new_cards_policy;

  const rawDist = String(obj.deck_distribution || def.deck_distribution) as AnkiCatchUpDeckDistribution;
  const deck_distribution: AnkiCatchUpDeckDistribution = VALID_DISTRIBUTIONS.has(rawDist)
    ? rawDist
    : def.deck_distribution;

  const started_day = isIsoDateKey(obj.started_day) ? obj.started_day.trim() : undefined;
  const target_end_date = isIsoDateKey(obj.target_end_date) ? obj.target_end_date.trim() : undefined;
  const baseline_daily_target =
    obj.baseline_daily_target !== undefined && obj.baseline_daily_target !== null && obj.baseline_daily_target !== ""
      ? clampInt(obj.baseline_daily_target, 60, 1, 2000)
      : undefined;
  const allow_intensive_cram =
    obj.allow_intensive_cram !== undefined ? Boolean(obj.allow_intensive_cram) : undefined;

  return {
    enabled: Boolean(obj.enabled),
    target_mode,
    target_days: clampInt(obj.target_days, def.target_days, 1, 60),
    daily_review_cap: clampInt(obj.daily_review_cap, def.daily_review_cap, 10, 2000),
    daily_minutes_budget: clampInt(obj.daily_minutes_budget, def.daily_minutes_budget, 5, 360),
    seconds_per_card: clampInt(obj.seconds_per_card, def.seconds_per_card, 5, 120),
    strategy,
    pacing,
    new_cards_policy,
    deck_distribution,
    included_decks: cleanStringArray(obj.included_decks),
    priority_decks: cleanStringArray(obj.priority_decks),
    include_rebound: obj.include_rebound === undefined ? true : Boolean(obj.include_rebound),
    lighter_weekends: Boolean(obj.lighter_weekends),
    ...(started_day ? { started_day } : {}),
    ...(target_end_date ? { target_end_date } : {}),
    ...(baseline_daily_target !== undefined ? { baseline_daily_target } : {}),
    ...(allow_intensive_cram !== undefined ? { allow_intensive_cram } : {}),
  };
}

function getDefaultCatchUpStorage(): CatchUpStorageLike | null {
  try {
    if (typeof globalThis !== "undefined" && "localStorage" in globalThis && globalThis.localStorage) {
      return globalThis.localStorage;
    }
  } catch {
    // storage indisponível
  }
  return null;
}

export function loadCatchUpLog(
  storage: CatchUpStorageLike | null = getDefaultCatchUpStorage()
): CatchUpDayLogEntry[] {
  if (!storage) return [];
  try {
    const raw = storage.getItem(CATCH_UP_LOG_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out: CatchUpDayLogEntry[] = [];
    for (const item of parsed) {
      if (!item || typeof item !== "object") continue;
      const e = item as Record<string, unknown>;
      if (!isIsoDateKey(e.date)) continue;
      out.push({
        date: e.date.trim(),
        plannedReviews: clampInt(e.plannedReviews, 0, 0, 10000),
        doneReviews: clampInt(e.doneReviews, 0, 0, 10000),
        reviewAnswers: clampInt(e.reviewAnswers, 0, 0, 10000),
        reviewLapses: clampInt(e.reviewLapses, 0, 0, 10000),
        pendingAtEnd: clampInt(e.pendingAtEnd, 0, 0, 50000),
      });
    }
    out.sort((a, b) => a.date.localeCompare(b.date));
    return out.slice(-30);
  } catch {
    return [];
  }
}

export function saveCatchUpLog(
  entries: CatchUpDayLogEntry[],
  storage: CatchUpStorageLike | null = getDefaultCatchUpStorage()
): CatchUpDayLogEntry[] {
  const byDate = new Map<string, CatchUpDayLogEntry>();
  for (const e of entries) {
    if (!e || !isIsoDateKey(e.date)) continue;
    byDate.set(e.date, {
      date: e.date,
      plannedReviews: clampInt(e.plannedReviews, 0, 0, 10000),
      doneReviews: clampInt(e.doneReviews, 0, 0, 10000),
      reviewAnswers: clampInt(e.reviewAnswers, 0, 0, 10000),
      reviewLapses: clampInt(e.reviewLapses, 0, 0, 10000),
      pendingAtEnd: clampInt(e.pendingAtEnd, 0, 0, 50000),
    });
  }
  const sorted = Array.from(byDate.values())
    .sort((a, b) => a.date.localeCompare(b.date))
    .slice(-30);
  if (storage) {
    try {
      if (sorted.length === 0) storage.removeItem(CATCH_UP_LOG_KEY);
      else storage.setItem(CATCH_UP_LOG_KEY, JSON.stringify(sorted));
    } catch {
      // ignora quota
    }
  }
  return sorted;
}

export function syncCatchUpDailySnapshot(
  studyDayKey: string,
  plannedReviews: number,
  doneReviews: number,
  pendingReviews: number,
  storage: CatchUpStorageLike | null = getDefaultCatchUpStorage()
): CatchUpDayLogEntry[] {
  if (!isIsoDateKey(studyDayKey)) return loadCatchUpLog(storage);
  const cur = loadCatchUpLog(storage);
  const existing = cur.find((e) => e.date === studyDayKey);
  const nextEntry: CatchUpDayLogEntry = {
    date: studyDayKey,
    plannedReviews: Math.max(0, Math.round(plannedReviews)),
    doneReviews: Math.max(existing?.doneReviews ?? 0, Math.round(doneReviews)),
    reviewAnswers: existing?.reviewAnswers ?? 0,
    reviewLapses: existing?.reviewLapses ?? 0,
    pendingAtEnd: Math.max(0, Math.round(pendingReviews)),
  };
  if (
    existing &&
    existing.plannedReviews === nextEntry.plannedReviews &&
    existing.doneReviews === nextEntry.doneReviews &&
    existing.pendingAtEnd === nextEntry.pendingAtEnd
  ) {
    return cur;
  }
  return saveCatchUpLog([...cur.filter((e) => e.date !== studyDayKey), nextEntry], storage);
}

export function recordCatchUpReviewOutcome(
  studyDayKey: string,
  isLapse: boolean,
  storage: CatchUpStorageLike | null = getDefaultCatchUpStorage()
): CatchUpDayLogEntry[] {
  if (!isIsoDateKey(studyDayKey)) return loadCatchUpLog(storage);
  const cur = loadCatchUpLog(storage);
  const existing = cur.find((e) => e.date === studyDayKey) || {
    date: studyDayKey,
    plannedReviews: 0,
    doneReviews: 0,
    reviewAnswers: 0,
    reviewLapses: 0,
    pendingAtEnd: 0,
  };
  const nextEntry: CatchUpDayLogEntry = {
    ...existing,
    reviewAnswers: existing.reviewAnswers + 1,
    reviewLapses: existing.reviewLapses + (isLapse ? 1 : 0),
    doneReviews: existing.doneReviews + (isLapse ? 0 : 1),
  };
  return saveCatchUpLog([...cur.filter((e) => e.date !== studyDayKey), nextEntry], storage);
}

export function undoCatchUpReviewOutcome(
  studyDayKey: string,
  wasLapse: boolean,
  storage: CatchUpStorageLike | null = getDefaultCatchUpStorage()
): CatchUpDayLogEntry[] {
  if (!isIsoDateKey(studyDayKey)) return loadCatchUpLog(storage);
  const cur = loadCatchUpLog(storage);
  const existing = cur.find((e) => e.date === studyDayKey);
  if (!existing) return cur;
  const nextEntry: CatchUpDayLogEntry = {
    ...existing,
    reviewAnswers: Math.max(0, existing.reviewAnswers - 1),
    reviewLapses: Math.max(0, existing.reviewLapses - (wasLapse ? 1 : 0)),
    doneReviews: Math.max(0, existing.doneReviews - (wasLapse ? 0 : 1)),
  };
  return saveCatchUpLog([...cur.filter((e) => e.date !== studyDayKey), nextEntry], storage);
}

export function clearCatchUpLog(storage: CatchUpStorageLike | null = getDefaultCatchUpStorage()): void {
  if (!storage) return;
  try {
    storage.removeItem(CATCH_UP_LOG_KEY);
  } catch {
    // ignora
  }
}

export function getCatchUpStrategyMeta(strategy: AnkiCatchUpStrategy): CatchUpStrategyMeta {
  return CATCH_UP_STRATEGIES.find((s) => s.id === strategy) || CATCH_UP_STRATEGIES[0];
}

// --- Telemetria de cards e métricas SM-2 de atraso ---

export function computeReferenceMaxDue(cards: AgendaCard[]): number | null {
  let maxDue: number | null = null;
  for (const card of cards) {
    if (!card || typeof card !== "object" || isSuspended(card)) continue;
    if (isNew(card) || isLearning(card)) continue;
    if (card.queue !== undefined && card.queue !== 2) continue;
    if (typeof card.due === "number" && Number.isFinite(card.due) && card.due >= 0) {
      if (maxDue === null || card.due > maxDue) {
        maxDue = card.due;
      }
    }
  }
  return maxDue;
}

export function getEffectiveOverdueDays(
  card: Partial<AgendaCard> | null | undefined,
  referenceMaxDue: number | null = null,
  studyDayKey?: string
): number {
  if (!card || isNew(card) || isLearning(card)) return 0;
  if (typeof card.overdue_days === "number" && Number.isFinite(card.overdue_days)) {
    return Math.max(0, Math.round(card.overdue_days));
  }
  if (studyDayKey && isIsoDateKey(card.due_date) && isIsoDateKey(studyDayKey)) {
    return Math.max(0, diffDaysIso(card.due_date, studyDayKey));
  }
  if (
    referenceMaxDue !== null &&
    typeof card.due === "number" &&
    Number.isFinite(card.due) &&
    card.due >= 0 &&
    (card.queue === undefined || card.queue === 2)
  ) {
    return Math.max(0, Math.round(referenceMaxDue - card.due));
  }
  return 0;
}

export function getEffectiveIntervalDays(card: Partial<AgendaCard> | null | undefined): number {
  const raw = Number(card?.ivl ?? card?.interval ?? 1);
  if (!Number.isFinite(raw) || raw <= 0) return 1;
  return Math.max(1, Math.round(raw));
}

export function getEffectiveEaseFactor(card: Partial<AgendaCard> | null | undefined): number {
  const raw = Number(card?.factor ?? card?.ease ?? 2500);
  if (!Number.isFinite(raw) || raw <= 0) return 2.5;
  const scaled = raw > 10 ? raw / 1000 : raw;
  return Math.max(1.3, Math.min(5.0, scaled));
}

export function estimateRelativeOverdueness(
  card: Partial<AgendaCard> | null | undefined,
  overdueDays: number
): number {
  const ivl = getEffectiveIntervalDays(card);
  return Math.max(0, overdueDays) / ivl;
}

/**
 * Estima a probabilidade de recordação (retrievability, 0.12..0.96) usando a curva de esquecimento
 * proporcional ao intervalo (overdue/ivl) ajustada por facilidade (ease) e histórico de lapsos.
 */
export function estimateCardRetrievability(
  card: Partial<AgendaCard> | null | undefined,
  overdueDays: number
): number {
  const relOverdue = estimateRelativeOverdueness(card, overdueDays);
  const ease = getEffectiveEaseFactor(card);
  const lapses = Math.max(0, Number(card?.lapses ?? 0) || 0);
  const easePenalty = Math.max(0.78, Math.min(1.45, 2.5 / ease));
  const lapsePenalty = 1 + Math.min(0.35, lapses * 0.04);
  const exponent = (1 + relOverdue) * easePenalty * lapsePenalty;
  const r = Math.pow(0.9, exponent);
  return Math.max(0.12, Math.min(0.96, r));
}

// --- Ordenação estratégica da fila de resgate ---

export interface CatchUpSortableItem<TCard extends AgendaCard = AgendaCard> {
  card: TCard;
  origIdx: number;
  deck: string;
  reviewKey: string;
}

function getDueTieBreaker(card: AgendaCard): number {
  return typeof card.due === "number" && Number.isFinite(card.due) ? card.due : Number.MAX_SAFE_INTEGER;
}

export function sortCatchUpReviewItems<T extends CatchUpSortableItem>(
  items: T[],
  strategy: AnkiCatchUpStrategy,
  referenceMaxDue: number | null,
  studyDayKey?: string
): T[] {
  if (items.length <= 1) return [...items];

  const decorated = items.map((item) => {
    const overdue = getEffectiveOverdueDays(item.card, referenceMaxDue, studyDayKey);
    const ivl = getEffectiveIntervalDays(item.card);
    const ease = getEffectiveEaseFactor(item.card);
    const lapses = Math.max(0, Number(item.card.lapses ?? 0) || 0);
    const relOverdue = overdue / ivl;
    const retrievability = estimateCardRetrievability(item.card, overdue);
    const nextDayRetrievability = estimateCardRetrievability(item.card, overdue + 1);
    const decayPerDay = Math.max(0, retrievability - nextDayRetrievability);
    const due = getDueTieBreaker(item.card);
    const riskScore = lapses * 2.0 + Math.max(0, 2.5 - ease) * 4.0 + Math.min(3.5, relOverdue);
    return { item, overdue, ivl, ease, lapses, relOverdue, retrievability, decayPerDay, due, riskScore };
  });

  if (strategy === "smart_triage") {
    // 1) Protege primeiro cards em dia/recentes (<= 2 dias), priorizando os que perdem mais memória por dia de atraso (intervalo curto/frágil antes de maduros de 180d!)
    const freshShield = decorated
      .filter((d) => d.overdue <= 2)
      .sort(
        (a, b) =>
          a.overdue - b.overdue ||
          b.decayPerDay - a.decayPerDay ||
          b.retrievability - a.retrievability ||
          a.item.origIdx - b.item.origIdx
      );

    // 2) Divide o restante do atraso em recuperáveis (R >= 0.58) e backlog profundo (R < 0.58)
    // Entre recuperáveis, equilibra alta chance de acerto com urgência real de esquecimento
    const backlog = decorated.filter((d) => d.overdue > 2);
    const rescuable = backlog
      .filter((d) => d.retrievability >= 0.58)
      .sort((a, b) => {
        const scoreA = a.retrievability * (1 + a.decayPerDay * 8);
        const scoreB = b.retrievability * (1 + b.decayPerDay * 8);
        if (Math.abs(scoreA - scoreB) > 1e-6) return scoreB - scoreA;
        return a.relOverdue - b.relOverdue || a.overdue - b.overdue || a.item.origIdx - b.item.origIdx;
      });
    const deep = backlog
      .filter((d) => d.retrievability < 0.58)
      .sort(
        (a, b) =>
          a.relOverdue - b.relOverdue ||
          b.overdue - a.overdue ||
          a.item.origIdx - b.item.origIdx
      );

    // Intercala 3 recuperáveis : 1 do backlog profundo (25% drenagem controlada)
    const mergedBacklog: T[] = [];
    let rIdx = 0;
    let dIdx = 0;
    while (rIdx < rescuable.length || dIdx < deep.length) {
      for (let k = 0; k < 3 && rIdx < rescuable.length; k++) {
        mergedBacklog.push(rescuable[rIdx++].item);
      }
      if (dIdx < deep.length) {
        mergedBacklog.push(deep[dIdx++].item);
      }
    }
    return [...freshShield.map((d) => d.item), ...mergedBacklog];
  }

  decorated.sort((a, b) => {
    switch (strategy) {
      case "retrievability_first":
        if (Math.abs(a.retrievability - b.retrievability) > 1e-6) return b.retrievability - a.retrievability;
        if (Math.abs(a.relOverdue - b.relOverdue) > 1e-6) return a.relOverdue - b.relOverdue;
        return a.overdue - b.overdue || a.item.origIdx - b.item.origIdx;

      case "recent_first":
        if (a.overdue !== b.overdue) return a.overdue - b.overdue;
        if (a.due !== b.due) return b.due - a.due;
        return a.item.origIdx - b.item.origIdx;

      case "short_ivl_first":
        if (a.ivl !== b.ivl) return a.ivl - b.ivl;
        if (a.overdue !== b.overdue) return a.overdue - b.overdue;
        return a.item.origIdx - b.item.origIdx;

      case "mature_first":
        if (a.ivl !== b.ivl) return b.ivl - a.ivl;
        if (a.overdue !== b.overdue) return a.overdue - b.overdue;
        return a.item.origIdx - b.item.origIdx;

      case "high_risk_first":
        if (Math.abs(a.riskScore - b.riskScore) > 1e-6) return b.riskScore - a.riskScore;
        if (a.lapses !== b.lapses) return b.lapses - a.lapses;
        return b.overdue - a.overdue || a.item.origIdx - b.item.origIdx;

      case "oldest_first":
      default:
        if (a.overdue !== b.overdue) return b.overdue - a.overdue;
        if (a.due !== b.due) return a.due - b.due;
        return a.item.origIdx - b.item.origIdx;
    }
  });

  return decorated.map((d) => d.item);
}

// --- Diagnóstico de backlog e simulação multi-dia ---

interface CollectedCardEntry {
  card: AgendaCard;
  origIdx: number;
  deck: string;
  reviewKey: string;
  overdueDays: number;
  ivl: number;
  ease: number;
  lapses: number;
  retrievability: number;
}

interface DeckCollection {
  deck: string;
  pendingReviews: CollectedCardEntry[];
  pendingLearningCount: number;
  pendingNewCount: number;
  doneReviewToday: number;
  doneNewToday: number;
  doneLearningToday: number;
}

function collectAgendaByDeck(
  cards: AgendaCard[],
  doneKeysByDeck: Record<string, string[]>,
  options?: CatchUpFilterOptions
): {
  studyDayKey: string;
  referenceMaxDue: number | null;
  byDeck: Map<string, DeckCollection>;
} {
  const studyDayKey = options?.studyDayKey || getFallbackStudyDayKey();
  const lapsedSet = toStringSet(options?.lapsedKeys);
  const learningDoneSet = toStringSet(options?.learningDoneKeys);
  const futureScheduled = options?.futureScheduled;
  const referenceMaxDue = computeReferenceMaxDue(cards);

  const doneSetsByDeck = new Map<string, Set<string>>();
  for (const [d, keys] of Object.entries(doneKeysByDeck || {})) {
    doneSetsByDeck.set(normalizeDeck(d), new Set(keys || []));
  }

  const normalizedServerDone = new Map<string, { new: number; review: number; learning: number; total: number }>();
  for (const [rawDeck, counts] of Object.entries(options?.serverDoneByDeck || {})) {
    if (!counts || typeof counts !== "object") continue;
    const normDeck = normalizeDeck(rawDeck);
    const acc = normalizedServerDone.get(normDeck) || { new: 0, review: 0, learning: 0, total: 0 };
    acc.new += Math.max(0, Number(counts.new || 0));
    acc.review += Math.max(0, Number(counts.review || 0));
    acc.learning += Math.max(0, Number(counts.learning || 0));
    acc.total += Math.max(0, Number(counts.total || 0));
    normalizedServerDone.set(normDeck, acc);
  }

  const rawGrouped = new Map<string, Array<{ card: AgendaCard; origIdx: number; key: string }>>();
  cards.forEach((card, origIdx) => {
    if (!card || typeof card !== "object" || isSuspended(card)) return;
    const key = getCardKey(card, origIdx);
    const deck = normalizeDeck(card.deck);
    const isDoneLocal = doneSetsByDeck.get(deck)?.has(key) ?? false;
    if (futureScheduled && isDeferred(key, studyDayKey, futureScheduled) && !isDoneLocal) return;
    let list = rawGrouped.get(deck);
    if (!list) {
      list = [];
      rawGrouped.set(deck, list);
    }
    list.push({ card, origIdx, key });
  });

  const byDeck = new Map<string, DeckCollection>();
  for (const [deck, list] of rawGrouped.entries()) {
    const doneSet = doneSetsByDeck.get(deck) || new Set<string>();
    const doneInAgendaItems = list.filter((it) => doneSet.has(it.key));
    const doneInAgendaKeySet = new Set(doneInAgendaItems.map((it) => it.key));

    let doneLearningToday = 0;
    let doneNewToday = 0;
    let doneReviewInAgenda = 0;
    for (const item of doneInAgendaItems) {
      if (isLearning(item.card) || learningDoneSet.has(item.key)) {
        doneLearningToday += 1;
      } else if (isNew(item.card)) {
        doneNewToday += 1;
      } else {
        doneReviewInAgenda += 1;
      }
    }

    let localOutsideLearning = 0;
    let localOutsideNonLearning = 0;
    for (const key of doneSet) {
      if (doneInAgendaKeySet.has(key)) continue;
      if (learningDoneSet.has(key)) localOutsideLearning += 1;
      else localOutsideNonLearning += 1;
    }

    const srvDone = normalizedServerDone.get(deck);
    let doneReviewToday = doneReviewInAgenda + localOutsideNonLearning;
    if (srvDone) {
      doneNewToday += srvDone.new;
      doneLearningToday += Math.max(srvDone.learning, localOutsideLearning);
      doneReviewToday = doneReviewInAgenda + Math.max(srvDone.review, Math.max(0, localOutsideNonLearning - srvDone.new));
    } else {
      doneLearningToday += localOutsideLearning;
    }

    const pendingReviews: CollectedCardEntry[] = [];
    let pendingLearningCount = 0;
    let pendingNewCount = 0;

    for (const item of list) {
      if (doneSet.has(item.key)) continue;
      if (isLearning(item.card) || lapsedSet.has(item.key)) {
        pendingLearningCount += 1;
      } else if (isNew(item.card)) {
        pendingNewCount += 1;
      } else {
        const overdueDays = getEffectiveOverdueDays(item.card, referenceMaxDue, studyDayKey);
        pendingReviews.push({
          card: item.card,
          origIdx: item.origIdx,
          deck,
          reviewKey: item.key,
          overdueDays,
          ivl: getEffectiveIntervalDays(item.card),
          ease: getEffectiveEaseFactor(item.card),
          lapses: Math.max(0, Number(item.card.lapses ?? 0) || 0),
          retrievability: estimateCardRetrievability(item.card, overdueDays),
        });
      }
    }

    byDeck.set(deck, {
      deck,
      pendingReviews,
      pendingLearningCount,
      pendingNewCount,
      doneReviewToday,
      doneNewToday,
      doneLearningToday,
    });
  }

  return { studyDayKey, referenceMaxDue, byDeck };
}

export function analyzeAnkiBacklog(
  cards: AgendaCard[],
  doneKeysByDeck: Record<string, string[]> = {},
  secondsPerCard = 20,
  options?: CatchUpFilterOptions
): BacklogDiagnostics {
  const { referenceMaxDue, byDeck } = collectAgendaByDeck(cards, doneKeysByDeck, options);
  const sec = clampInt(secondsPerCard, 20, 5, 120);

  const buckets: OverdueBuckets = { dueToday: 0, mild: 0, moderate: 0, high: 0, critical: 0 };
  let totalPendingReviews = 0;
  let overdueReviews = 0;
  let dueTodayReviews = 0;
  let pendingLearning = 0;
  let pendingNew = 0;
  let doneReviewToday = 0;
  let doneNewToday = 0;
  let doneLearningToday = 0;
  let overdueSum = 0;
  let maxOverdueDays = 0;
  let retrievabilitySum = 0;

  const decks: BacklogDeckStats[] = [];

  for (const col of byDeck.values()) {
    let dOverdueCount = 0;
    let dDueTodayCount = 0;
    let dOverdueSum = 0;
    let dMaxOverdue = 0;
    let dRetSum = 0;

    for (const r of col.pendingReviews) {
      totalPendingReviews += 1;
      dRetSum += r.retrievability;
      retrievabilitySum += r.retrievability;
      if (r.overdueDays <= 0) {
        dueTodayReviews += 1;
        dDueTodayCount += 1;
        buckets.dueToday += 1;
      } else {
        overdueReviews += 1;
        dOverdueCount += 1;
        overdueSum += r.overdueDays;
        dOverdueSum += r.overdueDays;
        if (r.overdueDays > maxOverdueDays) maxOverdueDays = r.overdueDays;
        if (r.overdueDays > dMaxOverdue) dMaxOverdue = r.overdueDays;
        if (r.overdueDays <= 3) buckets.mild += 1;
        else if (r.overdueDays <= 14) buckets.moderate += 1;
        else if (r.overdueDays <= 30) buckets.high += 1;
        else buckets.critical += 1;
      }
    }

    pendingLearning += col.pendingLearningCount;
    pendingNew += col.pendingNewCount;
    doneReviewToday += col.doneReviewToday;
    doneNewToday += col.doneNewToday;
    doneLearningToday += col.doneLearningToday;

    const pRev = col.pendingReviews.length;
    decks.push({
      deck: col.deck,
      pendingReviews: pRev,
      overdueReviews: dOverdueCount,
      dueTodayReviews: dDueTodayCount,
      pendingLearning: col.pendingLearningCount,
      pendingNew: col.pendingNewCount,
      doneReviewToday: col.doneReviewToday,
      doneNewToday: col.doneNewToday,
      doneLearningToday: col.doneLearningToday,
      startOfDayReviews: pRev + col.doneReviewToday,
      avgOverdueDays: dOverdueCount > 0 ? Math.round((dOverdueSum / dOverdueCount) * 10) / 10 : 0,
      maxOverdueDays: dMaxOverdue,
      avgRetrievabilityPct: pRev > 0 ? Math.round((dRetSum / pRev) * 100) : 100,
      estimatedMinutes: Math.ceil(((pRev + col.pendingLearningCount) * sec) / 60),
    });
  }

  decks.sort((a, b) => b.pendingReviews - a.pendingReviews || a.deck.localeCompare(b.deck, "pt-BR"));

  const avgOverdueDays = overdueReviews > 0 ? Math.round((overdueSum / overdueReviews) * 10) / 10 : 0;
  const avgRetrievabilityPct = totalPendingReviews > 0 ? Math.round((retrievabilitySum / totalPendingReviews) * 100) : 100;
  const projectedLapseRatePct = Math.max(0, 100 - avgRetrievabilityPct);
  const estimatedTotalMinutes = Math.ceil(((totalPendingReviews + pendingLearning) * sec) / 60);

  let severityLevel: BacklogDiagnostics["severityLevel"] = "calm";
  if (totalPendingReviews >= 300 || overdueReviews >= 200 || buckets.critical >= 40) {
    severityLevel = "critical";
  } else if (totalPendingReviews >= 140 || overdueReviews >= 80 || buckets.high + buckets.critical >= 25) {
    severityLevel = "heavy";
  } else if (totalPendingReviews >= 50 || overdueReviews >= 20) {
    severityLevel = "moderate";
  }

  return {
    totalPendingReviews,
    overdueReviews,
    dueTodayReviews,
    pendingLearning,
    pendingNew,
    doneReviewToday,
    doneNewToday,
    doneLearningToday,
    startOfDayReviews: totalPendingReviews + doneReviewToday,
    buckets,
    avgOverdueDays,
    maxOverdueDays,
    avgRetrievabilityPct,
    projectedLapseRatePct,
    estimatedTotalMinutes,
    severityLevel,
    referenceMaxDue,
    decks,
  };
}

// --- Simulador Multi-Dia com Efeito Rebote e Curvas de Ritmo ---

interface SimCard {
  overdueDays: number;
  ivl: number;
  ease: number;
  lapses: number;
}

function pacingMultiplier(dayIndex: number, horizon: number, pacing: AnkiCatchUpPacing): number {
  if (horizon <= 2 || pacing === "steady") return 1.0;
  const t = (dayIndex - 1) / Math.max(1, horizon - 1); // 0..1
  if (pacing === "ramp_up") {
    return 0.75 + 0.4 * t; // 0.75 -> 1.15
  }
  // front_loaded
  return 1.25 - 0.5 * t; // 1.25 -> 0.75
}

function weekendMultiplier(dateKey: string, lighterWeekends: boolean, allDaysAreWeekend: boolean): number {
  if (!lighterWeekends || allDaysAreWeekend) return 1.0;
  const wd = getIsoWeekday(dateKey);
  return wd === 0 || wd === 6 ? 0.6 : 1.0;
}

interface SimulationRunResult {
  clearedAll: boolean;
  daysUsed: number;
  cappedAtMaxDays: boolean;
  totalRebound: number;
  days: Array<{
    dayIndex: number;
    dateKey: string;
    weekday: number;
    isWeekend: boolean;
    backlogCleared: number;
    reboundReviewed: number;
    totalReviews: number;
    remainingBacklog: number;
  }>;
}

function simulateCatchUpSchedule(
  orderedPool: SimCard[],
  baseDailyBudget: number,
  studyDayKey: string,
  maxDays: number,
  options: {
    pacing: AnkiCatchUpPacing;
    pacingHorizon: number;
    planDayOffset?: number;
    lighterWeekends: boolean;
    includeRebound: boolean;
    /** Em modo cap fixo, evita deadlock limitando rebote a 65% do teto diário */
    clampReboundShare: boolean;
    /** Calibração empírica (Bayesiana) baseada na taxa real de erros do usuário durante o resgate */
    lapseCalibration?: { observedRate: number; weight: number } | null;
  }
): SimulationRunResult {
  const totalInitial = orderedPool.length;
  if (totalInitial === 0) {
    return {
      clearedAll: true,
      daysUsed: 0,
      cappedAtMaxDays: false,
      totalRebound: 0,
      days: [],
    };
  }

  let allDaysWeekend = true;
  for (let d = 1; d <= Math.min(maxDays, 7); d++) {
    const wd = getIsoWeekday(addDaysIso(studyDayKey, d - 1));
    if (wd !== 0 && wd !== 6) {
      allDaysWeekend = false;
      break;
    }
  }

  const dayOffset = Math.max(0, options.planDayOffset ?? 0);
  const lapseCal = options.lapseCalibration;
  const reboundDue = new Map<number, number>();
  let cursor = 0;
  let totalRebound = 0;
  const days: SimulationRunResult["days"] = [];

  for (let d = 1; d <= maxDays; d++) {
    const dateKey = addDaysIso(studyDayKey, d - 1);
    const wd = getIsoWeekday(dateKey);
    const isWeekend = wd === 0 || wd === 6;

    const absolutePlanDay = Math.min(dayOffset + d, Math.max(1, options.pacingHorizon));
    const mult =
      pacingMultiplier(absolutePlanDay, options.pacingHorizon, options.pacing) *
      weekendMultiplier(dateKey, options.lighterWeekends, allDaysWeekend);
    const dayCapacity = Math.max(1, Math.round(baseDailyBudget * mult));

    const queuedReboundRaw = options.includeRebound ? reboundDue.get(d) || 0 : 0;
    const queuedRebound = Math.round(queuedReboundRaw);

    let reboundReviewed = 0;
    let carryRebound = 0;
    if (options.includeRebound && queuedRebound > 0) {
      const maxReboundToday = options.clampReboundShare
        ? Math.max(1, Math.floor(dayCapacity * 0.65))
        : dayCapacity;
      reboundReviewed = Math.min(queuedRebound, maxReboundToday);
      carryRebound = Math.max(0, queuedRebound - reboundReviewed);
      if (carryRebound > 0) {
        reboundDue.set(d + 1, (reboundDue.get(d + 1) || 0) + carryRebound);
      }
    }

    const slotsForBacklog = Math.max(0, dayCapacity - reboundReviewed);
    const remainingInitial = totalInitial - cursor;
    const backlogCleared = Math.min(remainingInitial, slotsForBacklog);

    if (options.includeRebound && backlogCleared > 0) {
      let expectedLapses = 0;
      for (let i = 0; i < backlogCleared; i++) {
        const card = orderedPool[cursor + i];
        const effOverdue = card.overdueDays + (d - 1);
        const rTheory = estimateCardRetrievability(
          { ivl: card.ivl, factor: card.ease * 1000, lapses: card.lapses },
          effOverdue
        );
        const pTheory = 1 - rTheory;
        const pLapse =
          lapseCal && lapseCal.weight > 0
            ? Math.max(0.04, Math.min(0.88, pTheory * (1 - lapseCal.weight) + lapseCal.observedRate * lapseCal.weight))
            : pTheory;
        const rEff = 1 - pLapse;
        expectedLapses += pLapse;

        // Retorno de intervalo curto que ainda cai dentro da janela do plano
        const nextGoodIvl = Math.max(
          2,
          Math.round((card.ivl + effOverdue / 2) * card.ease)
        );
        if (d + nextGoodIvl <= options.pacingHorizon) {
          reboundDue.set(d + nextGoodIvl, (reboundDue.get(d + nextGoodIvl) || 0) + rEff);
        }
      }
      if (expectedLapses > 0.01) {
        reboundDue.set(d + 1, (reboundDue.get(d + 1) || 0) + expectedLapses);
      }
    }

    // Uma fração pequena (15%) de cards de rebote revisados pode voltar 1 dia depois
    if (options.includeRebound && reboundReviewed > 0 && d + 1 <= options.pacingHorizon) {
      reboundDue.set(d + 1, (reboundDue.get(d + 1) || 0) + reboundReviewed * 0.15);
    }

    cursor += backlogCleared;
    totalRebound += reboundReviewed;
    const remainingBacklog = totalInitial - cursor;
    const totalReviews = backlogCleared + reboundReviewed;

    days.push({
      dayIndex: d,
      dateKey,
      weekday: wd,
      isWeekend,
      backlogCleared,
      reboundReviewed,
      totalReviews,
      remainingBacklog,
    });

    if (remainingBacklog <= 0) {
      return {
        clearedAll: true,
        daysUsed: d,
        cappedAtMaxDays: false,
        totalRebound,
        days,
      };
    }
  }

  return {
    clearedAll: false,
    daysUsed: maxDays,
    cappedAtMaxDays: true,
    totalRebound,
    days,
  };
}

function apportionReviewsAcrossDecks(
  totalTarget: number,
  decks: Array<{ deck: string; capacity: number; weight: number }>
): Record<string, number> {
  const result: Record<string, number> = {};
  for (const d of decks) result[d.deck] = 0;
  if (totalTarget <= 0 || decks.length === 0) return result;

  const totalCapacity = decks.reduce((acc, d) => acc + Math.max(0, d.capacity), 0);
  if (totalCapacity <= 0) return result;

  let remaining = Math.min(Math.round(totalTarget), totalCapacity);
  const capped = new Set<string>();

  // Distribuição iterativa (método dos maiores restos respeitando teto de capacidade de cada baralho)
  for (let pass = 0; pass < decks.length + 2 && remaining > 0; pass++) {
    const eligible = decks.filter((d) => !capped.has(d.deck) && d.capacity - result[d.deck] > 0);
    if (eligible.length === 0) break;

    const totalWeight = eligible.reduce((acc, d) => acc + Math.max(0.01, d.weight), 0);
    const shares = eligible.map((d) => {
      const exact = (remaining * Math.max(0.01, d.weight)) / totalWeight;
      const avail = d.capacity - result[d.deck];
      const floorVal = Math.min(avail, Math.floor(exact));
      return { deck: d.deck, avail, exact, floorVal, rem: exact - Math.floor(exact) };
    });

    let allocatedInPass = 0;
    for (const s of shares) {
      result[s.deck] += s.floorVal;
      allocatedInPass += s.floorVal;
      if (result[s.deck] >= s.avail + (result[s.deck] - s.floorVal)) {
        capped.add(s.deck);
      }
    }
    remaining -= allocatedInPass;

    // Distribui o resto 1 a 1 pelos maiores resíduos decimais
    if (remaining > 0) {
      const byRemainder = [...shares]
        .filter((s) => result[s.deck] < decks.find((d) => d.deck === s.deck)!.capacity)
        .sort((a, b) => b.rem - a.rem || a.deck.localeCompare(b.deck, "pt-BR"));
      if (byRemainder.length === 0) break;
      let distributedAny = false;
      for (const s of byRemainder) {
        if (remaining <= 0) break;
        const deckCap = decks.find((d) => d.deck === s.deck)!.capacity;
        if (result[s.deck] < deckCap) {
          result[s.deck] += 1;
          remaining -= 1;
          distributedAny = true;
          if (result[s.deck] >= deckCap) capped.add(s.deck);
        }
      }
      if (!distributedAny) break;
    }
  }

  return result;
}

function getNormalNewLimit(deck: string, routine: AnkiRoutineConfig): number {
  const norm = normalizeDeck(deck);
  if (Object.prototype.hasOwnProperty.call(routine.by_deck, norm)) {
    return routine.by_deck[norm].new_limit;
  }
  return routine.global_default.new_limit;
}

function computeCatchUpNewLimit(normalNewLimit: number, policy: AnkiCatchUpNewPolicy): number {
  if (policy === "pause") return 0;
  if (policy === "keep") return normalNewLimit;
  if (normalNewLimit <= 0) return 0;
  return Math.max(1, Math.round(normalNewLimit * 0.25));
}

export function buildCatchUpPlan(
  cards: AgendaCard[],
  routine: AnkiRoutineConfig,
  doneKeysByDeck: Record<string, string[]> = {},
  _extraAllowanceByDeck: Record<string, number> = {},
  options?: CatchUpFilterOptions
): CatchUpPlan {
  const config = sanitizeCatchUpConfig(routine.catch_up);
  const { studyDayKey, referenceMaxDue, byDeck } = collectAgendaByDeck(cards, doneKeysByDeck, options);
  const diagnostics = analyzeAnkiBacklog(cards, doneKeysByDeck, config.seconds_per_card, options);

  const allDecks = Array.from(byDeck.keys()).sort((a, b) => a.localeCompare(b, "pt-BR"));
  const includedSet = new Set(config.included_decks.map((d) => normalizeDeck(d)));
  const prioritySet = new Set(config.priority_decks.map((d) => normalizeDeck(d)));

  // Se included_decks tem seleção válida na agenda atual, restringe; caso contrário inclui todos
  const matchingIncluded = allDecks.filter((d) => includedSet.has(d));
  const activeDecks = matchingIncluded.length > 0 ? matchingIncluded : allDecks;
  const activeDeckSet = new Set(activeDecks);

  // Calcula horizonte efetivo (com adaptação automática dia-a-dia quando salvo com target_end_date)
  const hasActiveSavedDeadline = Boolean(
    config.target_mode === "by_days" &&
      !options?.ignoreSavedEndDate &&
      config.target_end_date &&
      isIsoDateKey(config.target_end_date)
  );
  let effectiveTargetDays = config.target_days;
  let currentDayNumber = 1;
  let totalPlanDays = config.target_days;
  let rawRemainingDays = config.target_days;
  let deadlineExpired = false;

  if (config.target_mode === "by_days" && !options?.ignoreSavedEndDate) {
    if (config.started_day && isIsoDateKey(config.started_day)) {
      currentDayNumber = Math.max(1, diffDaysIso(config.started_day, studyDayKey) + 1);
    }
    if (hasActiveSavedDeadline && config.target_end_date) {
      rawRemainingDays = diffDaysIso(studyDayKey, config.target_end_date) + 1;
      deadlineExpired = rawRemainingDays < 1;
      effectiveTargetDays = Math.max(1, Math.min(60, rawRemainingDays));
      if (config.started_day && isIsoDateKey(config.started_day)) {
        totalPlanDays = Math.max(1, diffDaysIso(config.started_day, config.target_end_date) + 1);
      }
    }
  }

  // Lê histórico real da tentativa de resgate para calibrar taxa de erro e detectar atrasos dentro do plano
  const rawLog = options?.catchUpLog ?? (config.enabled ? loadCatchUpLog() : []);
  const relevantLog = rawLog.filter((entry) => {
    if (!isIsoDateKey(entry.date) || entry.date > studyDayKey) return false;
    if (config.started_day && isIsoDateKey(config.started_day)) {
      return entry.date >= config.started_day;
    }
    return diffDaysIso(entry.date, studyDayKey) <= 7;
  });

  let observedReviewAnswers = 0;
  let observedReviewLapses = 0;
  for (const e of relevantLog) {
    observedReviewAnswers += e.reviewAnswers;
    observedReviewLapses += e.reviewLapses;
  }
  const observedLapseRatePct =
    observedReviewAnswers >= 6 ? Math.round((observedReviewLapses / observedReviewAnswers) * 100) : null;
  const lapseCalibration =
    observedReviewAnswers >= 6
      ? {
          observedRate: observedReviewLapses / observedReviewAnswers,
          weight: Math.min(0.75, observedReviewAnswers / (observedReviewAnswers + 12)),
        }
      : null;

  // Calcula dias atrasados/pulados e ritmo real nos dias anteriores desta tentativa
  const pastLogByDate = new Map<string, CatchUpDayLogEntry>();
  for (const e of relevantLog) {
    if (e.date < studyDayKey) pastLogByDate.set(e.date, e);
  }
  let missedDaysCount = 0;
  const activePastDoneValues: number[] = [];
  if (config.started_day && isIsoDateKey(config.started_day) && config.started_day < studyDayKey) {
    const pastSpan = Math.min(30, diffDaysIso(config.started_day, studyDayKey));
    for (let i = 0; i < pastSpan; i++) {
      const dKey = addDaysIso(config.started_day, i);
      const entry = pastLogByDate.get(dKey);
      if (!entry) {
        missedDaysCount += 1;
      } else {
        if (entry.doneReviews > 0) activePastDoneValues.push(entry.doneReviews);
        if (entry.plannedReviews > 0 && entry.doneReviews < entry.plannedReviews * 0.5) {
          missedDaysCount += 1;
        }
      }
    }
  } else {
    for (const entry of pastLogByDate.values()) {
      if (entry.doneReviews > 0) activePastDoneValues.push(entry.doneReviews);
      if (entry.plannedReviews > 0 && entry.doneReviews < entry.plannedReviews * 0.5) {
        missedDaysCount += 1;
      }
    }
  }
  const realActiveAvgPace =
    activePastDoneValues.length >= 2
      ? Math.round(activePastDoneValues.reduce((a, b) => a + b, 0) / activePastDoneValues.length)
      : null;

  // Coleta pool ativo ordenado pela estratégia escolhida
  const activePendingItems: CollectedCardEntry[] = [];
  let activeDoneReviewsToday = 0;
  let activePendingLearning = 0;

  for (const deck of activeDecks) {
    const col = byDeck.get(deck);
    if (!col) continue;
    activePendingItems.push(...col.pendingReviews);
    activeDoneReviewsToday += col.doneReviewToday;
    activePendingLearning += col.pendingLearningCount;
  }

  const sortedPendingItems = sortCatchUpReviewItems(
    activePendingItems,
    config.strategy,
    referenceMaxDue,
    studyDayKey
  );

  // Constrói o pool de início do dia (para que a meta diária fique estável enquanto o usuário revisa hoje!)
  const avgOverdue = diagnostics.avgOverdueDays;
  const avgIvl =
    sortedPendingItems.length > 0
      ? Math.max(
          1,
          Math.round(sortedPendingItems.reduce((acc, c) => acc + c.ivl, 0) / sortedPendingItems.length)
        )
      : 7;
  const alreadyDoneSimCards: SimCard[] = Array.from({ length: activeDoneReviewsToday }, () => ({
    overdueDays: avgOverdue,
    ivl: avgIvl,
    ease: 2.5,
    lapses: 0,
  }));
  const pendingSimCards: SimCard[] = sortedPendingItems.map((it) => ({
    overdueDays: it.overdueDays,
    ivl: it.ivl,
    ease: it.ease,
    lapses: it.lapses,
  }));
  const startOfDayPool: SimCard[] = [...alreadyDoneSimCards, ...pendingSimCards];

  let simResult: SimulationRunResult;
  let todayReviewTargetTotal = 0;
  let strictDailyNeeded = 0;
  let autoExtendedDays = 0;
  let adaptationStatus: CatchUpAdaptationStatus = "on_track";
  let adaptationHeadline = "Plano no ritmo esperado";
  let adaptationDetail = "";
  let recommendedAction: CatchUpAdaptationAction | undefined;
  let baselineDailyTarget = config.baseline_daily_target ?? 0;

  const solveByDaysStrict = (horizonDays: number, dayOffset: number, pacingHorizon: number): SimulationRunResult => {
    let lo = 0.5;
    let hi = Math.max(startOfDayPool.length * 2.5, 2000);
    let bestRun = simulateCatchUpSchedule(startOfDayPool, hi, studyDayKey, horizonDays, {
      pacing: config.pacing,
      pacingHorizon,
      planDayOffset: dayOffset,
      lighterWeekends: config.lighter_weekends,
      includeRebound: config.include_rebound,
      clampReboundShare: false,
      lapseCalibration,
    });
    for (let iter = 0; iter < 24; iter++) {
      const mid = (lo + hi) / 2;
      const run = simulateCatchUpSchedule(startOfDayPool, mid, studyDayKey, horizonDays, {
        pacing: config.pacing,
        pacingHorizon,
        planDayOffset: dayOffset,
        lighterWeekends: config.lighter_weekends,
        includeRebound: config.include_rebound,
        clampReboundShare: false,
        lapseCalibration,
      });
      if (run.clearedAll) {
        bestRun = run;
        hi = mid;
      } else {
        lo = mid;
      }
    }
    return bestRun;
  };

  if (startOfDayPool.length === 0) {
    simResult = {
      clearedAll: true,
      daysUsed: 0,
      cappedAtMaxDays: false,
      totalRebound: 0,
      days: [],
    };
    todayReviewTargetTotal = 0;
    strictDailyNeeded = 0;
    adaptationHeadline = "Tudo em dia!";
  } else if (config.target_mode === "by_days") {
    const planDayOffset = Math.max(0, currentDayNumber - 1);
    const pacingHorizon = Math.max(effectiveTargetDays, totalPlanDays);
    const strictRun = solveByDaysStrict(effectiveTargetDays, planDayOffset, pacingHorizon);
    strictDailyNeeded = strictRun.days[0]?.totalReviews ?? startOfDayPool.length;

    if (baselineDailyTarget <= 0) {
      baselineDailyTarget = strictDailyNeeded;
    }

    const safeDailyCap = Math.max(20, Math.round(baselineDailyTarget * 1.35));
    const canAutoRebalance = hasActiveSavedDeadline && !config.allow_intensive_cram;

    if (canAutoRebalance && deadlineExpired) {
      // Prazo original já venceu e ainda há acúmulo: evita parede impossível de 100% em 1 dia!
      const baseSustainable = Math.max(
        15,
        config.baseline_daily_target ?? Math.ceil(startOfDayPool.length / Math.max(2, Math.min(7, config.target_days)))
      );
      const sustainableCap =
        realActiveAvgPace !== null && realActiveAvgPace < baseSustainable
          ? Math.max(15, Math.round(baseSustainable * 0.65 + realActiveAvgPace * 0.35))
          : Math.max(15, Math.round(baseSustainable * 1.15));

      const roughH = Math.max(1, Math.min(MAX_SIMULATION_DAYS, Math.ceil(startOfDayPool.length / sustainableCap)));
      simResult = simulateCatchUpSchedule(startOfDayPool, sustainableCap, studyDayKey, MAX_SIMULATION_DAYS, {
        pacing: "steady",
        pacingHorizon: roughH,
        lighterWeekends: config.lighter_weekends,
        includeRebound: config.include_rebound,
        clampReboundShare: true,
        lapseCalibration,
      });
      todayReviewTargetTotal = simResult.days[0]?.totalReviews ?? Math.min(startOfDayPool.length, sustainableCap);
      autoExtendedDays = Math.max(1, simResult.daysUsed);
      adaptationStatus = "expired_rebalanced";
      adaptationHeadline = `Prazo anterior venceu — reagendado para ${todayReviewTargetTotal} rev/dia`;
      adaptationDetail = `Em vez de acumular todos os ${startOfDayPool.length} cards hoje, o plano se ajustou ao seu ritmo sustentável (+${autoExtendedDays}d).`;
      recommendedAction = "apply_extended_date";
    } else if (
      canAutoRebalance &&
      currentDayNumber > 1 &&
      config.baseline_daily_target &&
      strictDailyNeeded > safeDailyCap
    ) {
      // Atraso pesado dentro do próprio plano: limita a sobrecarga a +35% e estende o prazo automaticamente
      const rebalancedCap =
        realActiveAvgPace !== null && realActiveAvgPace < config.baseline_daily_target * 0.8
          ? Math.max(15, Math.round(config.baseline_daily_target * 1.15))
          : safeDailyCap;

      const roughH = Math.max(1, Math.min(MAX_SIMULATION_DAYS, Math.ceil(startOfDayPool.length / rebalancedCap)));
      simResult = simulateCatchUpSchedule(startOfDayPool, rebalancedCap, studyDayKey, MAX_SIMULATION_DAYS, {
        pacing: "steady",
        pacingHorizon: roughH,
        lighterWeekends: config.lighter_weekends,
        includeRebound: config.include_rebound,
        clampReboundShare: true,
        lapseCalibration,
      });
      todayReviewTargetTotal = simResult.days[0]?.totalReviews ?? Math.min(startOfDayPool.length, rebalancedCap);
      autoExtendedDays = Math.max(1, simResult.daysUsed - effectiveTargetDays);
      adaptationStatus = "auto_rebalanced";
      adaptationHeadline = `Atraso no plano reequilibrado (+${autoExtendedDays}d sem sobrecarga)`;
      adaptationDetail = `Para manter o prazo antigo seriam ${strictDailyNeeded} rev hoje. Ajustei para ${todayReviewTargetTotal} rev/dia para você não travar.`;
      recommendedAction = "apply_extended_date";
    } else {
      simResult = strictRun;
      todayReviewTargetTotal = strictDailyNeeded;

      if (hasActiveSavedDeadline && currentDayNumber > 1 && config.baseline_daily_target) {
        if (strictDailyNeeded > Math.round(config.baseline_daily_target * 1.1)) {
          const delta = strictDailyNeeded - config.baseline_daily_target;
          adaptationStatus = "slightly_behind";
          adaptationHeadline = `Leve atraso absorvido (+${delta} rev/dia)`;
          adaptationDetail = `Redistribuí o que ficou pendente nos ${effectiveTargetDays} dias restantes para manter sua data final.`;
        } else if (strictDailyNeeded < Math.round(config.baseline_daily_target * 0.85)) {
          const savedPerDay = config.baseline_daily_target - strictDailyNeeded;
          adaptationStatus = "ahead";
          adaptationHeadline = `Você está adiantado no plano (-${savedPerDay} rev/dia)`;
          adaptationDetail = `Seu progresso aliviou a meta dos próximos dias mantendo o prazo original.`;
        }
      }
    }
  } else {
    const baseCap =
      config.target_mode === "by_minutes"
        ? Math.max(5, Math.floor((config.daily_minutes_budget * 60) / config.seconds_per_card))
        : config.daily_review_cap;
    baselineDailyTarget = baseCap;
    strictDailyNeeded = baseCap;

    // Em modo de teto diário fixo, respeita estritamente o limite escolhido (sem distorcer com ramp/sprint)
    const roughHorizon = Math.max(1, Math.min(MAX_SIMULATION_DAYS, Math.ceil(startOfDayPool.length / Math.max(1, baseCap))));
    simResult = simulateCatchUpSchedule(startOfDayPool, baseCap, studyDayKey, MAX_SIMULATION_DAYS, {
      pacing: "steady",
      pacingHorizon: roughHorizon,
      lighterWeekends: config.lighter_weekends,
      includeRebound: config.include_rebound,
      clampReboundShare: true,
      lapseCalibration,
    });
    todayReviewTargetTotal = simResult.days[0]?.totalReviews ?? Math.min(startOfDayPool.length, baseCap);

    if (
      missedDaysCount >= 2 &&
      realActiveAvgPace !== null &&
      realActiveAvgPace < Math.round(baseCap * 0.7)
    ) {
      const suggestedCap = Math.max(15, Math.round(realActiveAvgPace * 1.1));
      adaptationStatus = "slightly_behind";
      adaptationHeadline = `Ritmo real detectado: ~${realActiveAvgPace} rev/dia`;
      adaptationDetail = `Você ficou abaixo do teto (${baseCap}/dia) em ${missedDaysCount} dia(s). Ajustar para ~${suggestedCap}/dia torna a meta sustentável.`;
      recommendedAction = "use_real_pace";
    }
  }

  // Alerta proativo de efeito bola de neve baseado na taxa REAL de erros durante o resgate
  const highLapseAlert = observedReviewAnswers >= 8 && (observedLapseRatePct ?? 0) >= 35;
  if (highLapseAlert && (adaptationStatus === "on_track" || adaptationStatus === "slightly_behind")) {
    adaptationStatus = "high_lapse_warning";
    if (config.strategy === "oldest_first" || config.strategy === "high_risk_first") {
      adaptationHeadline = `Taxa de erro alta (${observedLapseRatePct}%) — risco de bola de neve`;
      adaptationDetail =
        "Atacar os mais antigos/difíceis gera muitos retornos no dia seguinte. Troque para ordem Inteligente para recuperar ritmo.";
      recommendedAction = "switch_to_smart";
    } else if (config.new_cards_policy !== "pause" && diagnostics.pendingNew > 0) {
      adaptationHeadline = `Taxa de erro alta (${observedLapseRatePct}%) — rebote recalibrado`;
      adaptationDetail =
        "O cronograma já ajustou o rebote real. Pausar cards novos evita somar mais carga enquanto você estabiliza a retenção.";
      recommendedAction = "pause_new_cards";
    } else {
      adaptationHeadline = `Taxa de erro real em ${observedLapseRatePct}% — rebote recalibrado`;
      adaptationDetail =
        "A simulação já passou a usar sua taxa real de erros para prever o rebote dos próximos dias com mais precisão.";
    }
  } else if (
    !recommendedAction &&
    (adaptationStatus === "slightly_behind" || adaptationStatus === "auto_rebalanced") &&
    config.new_cards_policy !== "pause" &&
    diagnostics.pendingNew > 0
  ) {
    recommendedAction = "pause_new_cards";
  }

  // Distribui todayReviewTargetTotal entre os baralhos ativos (com base no startOfDayReviews para estabilidade diária)
  const apportionmentInput = activeDecks.map((deck) => {
    const col = byDeck.get(deck);
    const startRev = col ? col.pendingReviews.length + col.doneReviewToday : 0;
    const priorityMult = prioritySet.has(deck) ? 1.5 : 1.0;
    const baseWeight = config.deck_distribution === "balanced" ? 1.0 : Math.max(1, startRev);
    return {
      deck,
      capacity: startRev,
      weight: startRev > 0 ? baseWeight * priorityMult : 0,
    };
  });

  const apportionedTodayReviews = apportionReviewsAcrossDecks(todayReviewTargetTotal, apportionmentInput);

  // Monta limites efetivos por baralho para hoje
  const todayLimitsByDeck: Record<string, AreaTypeLimits> = {};
  const deckAllocations: CatchUpDeckAllocation[] = [];
  let todayNewTotal = 0;
  let todayReviewRemainingTotal = 0;

  for (const deck of allDecks) {
    const col = byDeck.get(deck)!;
    const included = activeDeckSet.has(deck);
    const priority = prioritySet.has(deck);

    if (!included) {
      todayLimitsByDeck[deck] = { new_limit: 0, review_limit: 0 };
      deckAllocations.push({
        deck,
        included: false,
        priority: false,
        pendingReviews: col.pendingReviews.length,
        doneReviewToday: col.doneReviewToday,
        pendingLearning: col.pendingLearningCount,
        pendingNew: col.pendingNewCount,
        todayReviewLimit: 0,
        todayNewLimit: 0,
        todayRemainingReviews: 0,
        estimatedMinutesToday: Math.ceil((col.pendingLearningCount * config.seconds_per_card) / 60),
      });
      continue;
    }

    const normalNew = getNormalNewLimit(deck, routine);
    const effNewLimit = computeCatchUpNewLimit(normalNew, config.new_cards_policy);
    const effRevLimit = apportionedTodayReviews[deck] ?? 0;

    todayLimitsByDeck[deck] = {
      new_limit: effNewLimit,
      review_limit: effRevLimit,
    };

    const remainingRev = Math.min(col.pendingReviews.length, Math.max(0, effRevLimit - col.doneReviewToday));
    const remainingNew = Math.min(col.pendingNewCount, Math.max(0, effNewLimit - col.doneNewToday));
    todayNewTotal += remainingNew;
    todayReviewRemainingTotal += remainingRev;

    deckAllocations.push({
      deck,
      included: true,
      priority,
      pendingReviews: col.pendingReviews.length,
      doneReviewToday: col.doneReviewToday,
      pendingLearning: col.pendingLearningCount,
      pendingNew: col.pendingNewCount,
      todayReviewLimit: effRevLimit,
      todayNewLimit: effNewLimit,
      todayRemainingReviews: remainingRev,
      estimatedMinutesToday: Math.ceil(
        ((remainingRev + col.pendingLearningCount + remainingNew) * config.seconds_per_card) / 60
      ),
    });
  }

  // Ordena alocações: ativos primeiro por volume pendente, depois excluídos
  deckAllocations.sort((a, b) => {
    if (a.included !== b.included) return a.included ? -1 : 1;
    if (a.priority !== b.priority) return a.priority ? -1 : 1;
    return b.pendingReviews - a.pendingReviews || a.deck.localeCompare(b.deck, "pt-BR");
  });

  // Constrói cronograma dia-a-dia legível
  const dailyNewBudgetAcrossActive = activeDecks.reduce((acc, deck) => {
    return acc + computeCatchUpNewLimit(getNormalNewLimit(deck, routine), config.new_cards_policy);
  }, 0);

  const schedule: CatchUpDayScheduleItem[] = simResult.days.map((d) => {
    const learningDay = d.dayIndex === 1 ? activePendingLearning : 0;
    const newDay = d.dayIndex === 1 ? todayNewTotal : dailyNewBudgetAcrossActive;
    const totalCards = d.totalReviews + learningDay + newDay;
    return {
      dayIndex: d.dayIndex,
      dateKey: d.dateKey,
      weekday: d.weekday,
      isWeekend: d.isWeekend,
      plannedBacklogReviews: d.backlogCleared,
      projectedReboundReviews: d.reboundReviewed,
      plannedLearningCards: learningDay,
      plannedNewCards: newDay,
      totalPlannedReviews: d.totalReviews,
      totalPlannedCards: totalCards,
      remainingBacklogAfter: d.remainingBacklog,
      estimatedMinutes: Math.ceil((totalCards * config.seconds_per_card) / 60),
    };
  });

  const estimatedDaysToClear = simResult.daysUsed;
  const projectedClearDate =
    estimatedDaysToClear > 0 ? addDaysIso(studyDayKey, estimatedDaysToClear - 1) : studyDayKey;
  const todayTotalCards = todayReviewRemainingTotal + activePendingLearning + todayNewTotal;
  const todayEstimatedMinutes = Math.ceil((todayTotalCards * config.seconds_per_card) / 60);

  if (config.target_mode !== "by_days") {
    totalPlanDays = Math.max(1, estimatedDaysToClear);
  } else if (autoExtendedDays > 0 && config.started_day && isIsoDateKey(config.started_day)) {
    totalPlanDays = Math.max(1, diffDaysIso(config.started_day, projectedClearDate) + 1);
  }

  return {
    config,
    studyDayKey,
    diagnostics,
    effectiveTargetDays,
    currentDayNumber: Math.min(currentDayNumber, Math.max(1, totalPlanDays)),
    totalPlanDays: Math.max(1, totalPlanDays),
    estimatedDaysToClear,
    projectedClearDate,
    cappedAtMaxDays: simResult.cappedAtMaxDays,
    todayReviewTargetTotal,
    todayReviewRemainingTotal,
    todayLearningTotal: activePendingLearning,
    todayNewTotal,
    todayTotalCards,
    todayEstimatedMinutes,
    totalProjectedRebound: simResult.totalRebound,
    todayLimitsByDeck,
    deckAllocations,
    schedule,
    activeDecks,
    allDecks,
    isBacklogCleared: activePendingItems.length === 0,
    adaptation: {
      status: adaptationStatus,
      baselineDailyTarget: Math.max(0, baselineDailyTarget),
      strictDailyNeeded,
      adaptedDailyTarget: todayReviewTargetTotal,
      autoExtendedDays,
      missedDaysCount,
      realActiveAvgPace,
      observedLapseRatePct,
      observedReviewAnswers,
      highLapseAlert,
      headline: adaptationHeadline,
      detail: adaptationDetail,
      ...(recommendedAction ? { recommendedAction } : {}),
    },
  };
}

/**
 * Resolve apenas o mapa de limites efetivos para hoje quando catch_up está ativo,
 * usado diretamente por computeAreaSummaries em ankiReview.ts.
 */
export function resolveCatchUpTodayLimits(
  cards: AgendaCard[],
  routine: AnkiRoutineConfig,
  doneKeysByDeck: Record<string, string[]>,
  extraAllowanceByDeck: Record<string, number> = {},
  options?: CatchUpFilterOptions
): Record<string, AreaTypeLimits> | null {
  if (!routine.catch_up?.enabled) return null;
  const plan = buildCatchUpPlan(cards, routine, doneKeysByDeck, extraAllowanceByDeck, options);
  return plan.todayLimitsByDeck;
}

export function prepareCatchUpForSave(
  draft: AnkiCatchUpConfig,
  studyDayKey: string,
  previous?: AnkiCatchUpConfig,
  baselineDailyTarget?: number
): AnkiCatchUpConfig {
  const clean = sanitizeCatchUpConfig(draft);
  if (!clean.enabled) {
    return clean;
  }

  const shouldResetDates =
    !previous?.enabled ||
    previous.target_mode !== clean.target_mode ||
    previous.target_days !== clean.target_days ||
    !clean.started_day ||
    !clean.target_end_date;

  if (shouldResetDates) {
    const start = isIsoDateKey(studyDayKey) ? studyDayKey : getFallbackStudyDayKey();
    const stampedBaseline =
      typeof baselineDailyTarget === "number" && Number.isFinite(baselineDailyTarget) && baselineDailyTarget > 0
        ? clampInt(baselineDailyTarget, 60, 1, 2000)
        : clean.baseline_daily_target;
    return {
      ...clean,
      started_day: start,
      target_end_date: addDaysIso(start, Math.max(0, clean.target_days - 1)),
      ...(stampedBaseline !== undefined ? { baseline_daily_target: stampedBaseline } : {}),
      allow_intensive_cram: false,
    };
  }
  return clean;
}

export interface CatchUpQuickPreset {
  id: "light" | "balanced" | "intensive";
  label: string;
  targetDays: number;
  avgDailyReviews: number;
  avgDailyMinutes: number;
  projectedClearDate: string;
  recommended?: boolean;
}

function choosePresetDaysForVolume(totalStartOfDayReviews: number): [number, number, number] {
  if (totalStartOfDayReviews <= 35) return [3, 2, 1];
  if (totalStartOfDayReviews <= 90) return [7, 4, 2];
  if (totalStartOfDayReviews <= 220) return [12, 7, 3];
  if (totalStartOfDayReviews <= 550) return [14, 7, 4];
  if (totalStartOfDayReviews <= 1100) return [21, 14, 7];
  return [30, 21, 10];
}

/**
 * Gera 3 cenários prontos (Tranquilo, Equilibrado, Intensivo) proporcionais ao acúmulo real,
 * simulando o plano de cada ritmo para exibir cards/dia, minutos/dia e data final exatos.
 */
export function buildCatchUpQuickPresets(
  cards: AgendaCard[],
  routine: AnkiRoutineConfig,
  doneKeysByDeck: Record<string, string[]> = {},
  extraAllowanceByDeck: Record<string, number> = {},
  options?: CatchUpFilterOptions
): CatchUpQuickPreset[] {
  const baseConfig = sanitizeCatchUpConfig(routine.catch_up);
  const basePlan = buildCatchUpPlan(cards, { ...routine, catch_up: baseConfig }, doneKeysByDeck, extraAllowanceByDeck, {
    ...options,
    ignoreSavedEndDate: true,
  });

  const activeStartVolume = basePlan.deckAllocations.reduce(
    (acc, a) => (a.included ? acc + a.pendingReviews + a.doneReviewToday : acc),
    0
  );
  if (activeStartVolume <= 0) return [];

  const [lightDays, balancedDays, intensiveDays] = choosePresetDaysForVolume(activeStartVolume);
  const specs: Array<{ id: CatchUpQuickPreset["id"]; label: string; days: number; recommended?: boolean }> = [
    { id: "light", label: "Tranquilo", days: lightDays },
    { id: "balanced", label: "Equilibrado", days: balancedDays, recommended: true },
    { id: "intensive", label: "Intensivo", days: intensiveDays },
  ];

  return specs.map((spec) => {
    const simConfig: AnkiCatchUpConfig = {
      ...baseConfig,
      target_mode: "by_days",
      target_days: spec.days,
      allow_intensive_cram: false,
    };
    const p = buildCatchUpPlan(cards, { ...routine, catch_up: simConfig }, doneKeysByDeck, extraAllowanceByDeck, {
      ...options,
      ignoreSavedEndDate: true,
    });
    const daysCount = Math.max(1, p.schedule.length);
    const totalReviews = p.schedule.reduce((acc, d) => acc + d.totalPlannedReviews, 0);
    const totalMinutes = p.schedule.reduce((acc, d) => acc + d.estimatedMinutes, 0);
    return {
      id: spec.id,
      label: spec.label,
      targetDays: spec.days,
      avgDailyReviews: Math.max(1, Math.round(totalReviews / daysCount)),
      avgDailyMinutes: Math.max(1, Math.round(totalMinutes / daysCount)),
      projectedClearDate: p.projectedClearDate,
      ...(spec.recommended ? { recommended: true } : {}),
    };
  });
}

export interface CatchUpCalendarCell {
  dateKey: string;
  dayOfMonth: number;
  weekday: number;
  inCurrentMonth: boolean;
  isToday: boolean;
  isPast: boolean;
  isWeekend: boolean;
  scheduleItem: CatchUpDayScheduleItem | null;
  pastLog: CatchUpDayLogEntry | null;
  todayDoneReviews: number;
  todayRemainingCards: number;
  /** Quantidade principal a exibir na célula (restantes hoje; total planejado no futuro; feitos no passado) */
  displayCardCount: number | null;
  /** Nível visual de intensidade da carga (0 = vazio, 1 = leve, 2 = médio, 3 = alto) */
  intensity: 0 | 1 | 2 | 3;
  isClearDay: boolean;
  isAfterClear: boolean;
}

export interface CatchUpCalendarMonthData {
  year: number;
  month: number; // 1..12
  monthKey: string; // YYYY-MM
  cells: CatchUpCalendarCell[];
  plannedDaysInMonth: number;
  totalPlannedCardsInMonth: number;
  completedDaysInMonth: number;
  hasPrevActivityMonth: boolean;
  hasNextPlanMonth: boolean;
}

export function parseYearMonthFromDayKey(dayKey: string): { year: number; month: number } {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dayKey || "").trim());
  if (!m) {
    const fallback = getFallbackStudyDayKey();
    const fm = /^(\d{4})-(\d{2})-(\d{2})$/.exec(fallback);
    if (fm) return { year: Number(fm[1]), month: Number(fm[2]) };
    return { year: 2026, month: 1 };
  }
  return { year: Number(m[1]), month: Number(m[2]) };
}

export function shiftCalendarMonth(year: number, month: number, deltaMonths: number): { year: number; month: number } {
  const zeroBased = year * 12 + (month - 1) + Math.round(deltaMonths);
  const nextYear = Math.floor(zeroBased / 12);
  const nextMonth = ((zeroBased % 12) + 12) % 12 + 1;
  return { year: nextYear, month: nextMonth };
}

function formatUtcDateKey(utcMs: number): string {
  const dt = new Date(utcMs);
  const y = dt.getUTCFullYear();
  const mo = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return `${y}-${mo}-${d}`;
}

/**
 * Monta a grade mensal completa (semanas Dom..Sáb) combinando:
 * - Dias passados com histórico real concluído (catchUpLog)
 * - Dia atual (studyDayKey) com contagem regressiva ao vivo conforme o usuário faz os cards
 * - Dias futuros planejados até zerar o atraso
 */
export function buildCatchUpCalendarMonth(
  plan: CatchUpPlan,
  year: number,
  month: number,
  catchUpLog: readonly CatchUpDayLogEntry[] = []
): CatchUpCalendarMonthData {
  const safeYear = Math.max(2000, Math.min(2100, Math.round(year)));
  const safeMonth = Math.max(1, Math.min(12, Math.round(month)));
  const monthKey = `${safeYear}-${String(safeMonth).padStart(2, "0")}`;

  const scheduleByDate = new Map<string, CatchUpDayScheduleItem>();
  let maxPlannedCards = 0;
  for (const item of plan.schedule) {
    scheduleByDate.set(item.dateKey, item);
    if (item.totalPlannedCards > maxPlannedCards) {
      maxPlannedCards = item.totalPlannedCards;
    }
  }

  const pastLogByDate = new Map<string, CatchUpDayLogEntry>();
  for (const entry of catchUpLog) {
    if (!entry || !isIsoDateKey(entry.date)) continue;
    if (entry.date < plan.studyDayKey && entry.doneReviews > 0) {
      pastLogByDate.set(entry.date, entry);
    }
  }

  const activeDoneToday = plan.deckAllocations.reduce(
    (acc, a) => (a.included ? acc + a.doneReviewToday : acc),
    0
  );

  const firstOfMonthUtc = Date.UTC(safeYear, safeMonth - 1, 1);
  const firstWeekday = new Date(firstOfMonthUtc).getUTCDay(); // 0=Dom .. 6=Sáb
  const daysInMonth = new Date(Date.UTC(safeYear, safeMonth, 0)).getUTCDate();
  const totalSlots = Math.ceil((firstWeekday + daysInMonth) / 7) * 7;
  const gridStartUtc = firstOfMonthUtc - firstWeekday * 86_400_000;

  const clearDateKey = !plan.isBacklogCleared && !plan.cappedAtMaxDays ? plan.projectedClearDate : null;

  const cells: CatchUpCalendarCell[] = [];
  let plannedDaysInMonth = 0;
  let totalPlannedCardsInMonth = 0;
  let completedDaysInMonth = 0;

  for (let i = 0; i < totalSlots; i++) {
    const cellUtc = gridStartUtc + i * 86_400_000;
    const dt = new Date(cellUtc);
    const cellYear = dt.getUTCFullYear();
    const cellMonth = dt.getUTCMonth() + 1;
    const dayOfMonth = dt.getUTCDate();
    const weekday = dt.getUTCDay();
    const dateKey = formatUtcDateKey(cellUtc);
    const inCurrentMonth = cellYear === safeYear && cellMonth === safeMonth;
    const isToday = dateKey === plan.studyDayKey;
    const isPast = dateKey < plan.studyDayKey;
    const isWeekend = weekday === 0 || weekday === 6;

    const scheduleItem = scheduleByDate.get(dateKey) ?? null;
    const pastLog = isPast ? pastLogByDate.get(dateKey) ?? null : null;
    const isClearDay = Boolean(
      scheduleItem && scheduleItem.remainingBacklogAfter === 0 && !plan.isBacklogCleared
    );
    const isAfterClear = Boolean(clearDateKey && dateKey > clearDateKey);

    let displayCardCount: number | null = null;
    let intensity: 0 | 1 | 2 | 3 = 0;

    if (isToday) {
      if (!plan.isBacklogCleared || plan.todayTotalCards > 0 || activeDoneToday > 0) {
        displayCardCount = plan.todayTotalCards;
        if (plan.todayTotalCards > 0 && maxPlannedCards > 0) {
          const ratio = plan.todayTotalCards / maxPlannedCards;
          intensity = ratio > 0.85 ? 3 : ratio > 0.5 ? 2 : 1;
        }
      }
    } else if (scheduleItem) {
      displayCardCount = scheduleItem.totalPlannedCards;
      if (scheduleItem.totalPlannedCards > 0 && maxPlannedCards > 0) {
        const ratio = scheduleItem.totalPlannedCards / maxPlannedCards;
        intensity = ratio > 0.88 ? 3 : ratio > 0.55 ? 2 : 1;
      }
    } else if (pastLog) {
      displayCardCount = pastLog.doneReviews;
    }

    if (inCurrentMonth) {
      if (scheduleItem) {
        plannedDaysInMonth += 1;
        totalPlannedCardsInMonth += isToday ? plan.todayTotalCards : scheduleItem.totalPlannedCards;
      }
      if (pastLog || (isToday && activeDoneToday > 0 && plan.todayTotalCards === 0)) {
        completedDaysInMonth += 1;
      }
    }

    cells.push({
      dateKey,
      dayOfMonth,
      weekday,
      inCurrentMonth,
      isToday,
      isPast,
      isWeekend,
      scheduleItem,
      pastLog,
      todayDoneReviews: isToday ? activeDoneToday : 0,
      todayRemainingCards: isToday ? plan.todayTotalCards : 0,
      displayCardCount,
      intensity,
      isClearDay,
      isAfterClear,
    });
  }

  const firstMonthKey = `${safeYear}-${String(safeMonth).padStart(2, "0")}-01`;
  const lastMonthKey = `${safeYear}-${String(safeMonth).padStart(2, "0")}-${String(daysInMonth).padStart(2, "0")}`;

  const hasNextPlanMonth = plan.schedule.some((d) => d.dateKey > lastMonthKey);
  const hasPrevActivityMonth =
    Array.from(pastLogByDate.keys()).some((d) => d < firstMonthKey) ||
    plan.studyDayKey < firstMonthKey;

  return {
    year: safeYear,
    month: safeMonth,
    monthKey,
    cells,
    plannedDaysInMonth,
    totalPlannedCardsInMonth,
    completedDaysInMonth,
    hasPrevActivityMonth,
    hasNextPlanMonth,
  };
}


