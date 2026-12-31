import {
  computeReferenceMaxDue,
  resolveCatchUpTodayLimits,
  sanitizeCatchUpConfig,
  sortCatchUpReviewItems,
} from "./ankiCatchUp.ts";
import type {
  AgendaCard,
  AnkiDeckConfig,
  AnkiOrderMode,
  AnkiReviewOrder,
  AnkiRoutineConfig,
  AreaTypeLimits,
  V4Card,
} from "./types";

export const DEFAULT_AREA_LIMIT = 30;
export const LIMIT_PRESETS = [10, 20, 30, 50] as const;

export const DEFAULT_NEW_LIMIT = 15;
export const DEFAULT_REVIEW_LIMIT = 60;
export const NEW_LIMIT_PRESETS = [5, 10, 15, 20, 30, 0] as const;
export const REVIEW_LIMIT_PRESETS = [20, 40, 60, 100] as const;

export const AREA_LIMITS_KEY = "estudos_v2_anki_area_limits";
export const ROUTINE_CONFIG_KEY = "estudos_v2_anki_routine_v1";
export const TODAY_PROGRESS_KEY = "estudos_v2_anki_progress_v1";
export const EXTRA_ALLOWANCE_KEY = "estudos_v2_anki_extra_v1";
export const STUDY_DAY_KEY = "estudos_v2_anki_study_day_v1";
export const FUTURE_SCHEDULED_KEY = "estudos_v2_anki_future_scheduled_v1";
export const LAPSED_CARDS_KEY = "estudos_v2_anki_lapsed_v1";
export const CACHED_AGENDA_KEY = "estudos_v2_anki_cached_agenda_v1";
export const CACHED_ACERVO_EDITS_KEY = "estudos_v2_anki_acervo_edits_v1";
export const OFFLINE_OUTBOX_KEY = "estudos_v2_anki_offline_outbox_v1";
export const OFFLINE_CARD_SAVES_KEY = "estudos_v2_anki_offline_card_saves_v1";

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

function getDefaultStorage(): StorageLike | null {
  try {
    if (typeof globalThis !== "undefined" && "localStorage" in globalThis && globalThis.localStorage) {
      return globalThis.localStorage;
    }
  } catch {
    // storage indisponivel
  }
  return null;
}

export function normalizeDeckName(deck?: string | null): string {
  const clean = String(deck || "").trim();
  return clean || "Sem baralho";
}

export function isNewCard(card: Pick<AgendaCard, "type">): boolean {
  return card?.type === 0;
}

export function isLearningCard(card?: Pick<AgendaCard, "type"> | null): boolean {
  return card?.type === 1 || card?.type === 3;
}

export function isCardSuspended(card?: Partial<AgendaCard | V4Card> | null): boolean {
  if (!card) return false;
  if (typeof card.suspended === "boolean") return card.suspended;
  return card.queue === -1;
}

export function stripCardHtml(raw: unknown): string {
  return String(raw || "")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function sanitizeCardHtml(raw: unknown): string {
  return String(raw || "")
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/<iframe[\s\S]*?<\/iframe>/gi, "")
    .replace(/<(iframe|object|embed|form|link|meta|base)\b[^>]*\/?>/gi, "")
    .replace(/<\/(iframe|object|embed|form)>/gi, "")
    .replace(/<img\b[^>]*>/gi, (tag) => tag.replace(/=""([^"]*)""/g, '="$1"'))
    .replace(/\son[a-z]+\s*=\s*"[^"]*"/gi, "")
    .replace(/\son[a-z]+\s*=\s*'[^']*'/gi, "")
    .replace(/\son[a-z]+\s*=\s*[^\s>]+/gi, "")
    .replace(/(href|src)\s*=\s*(["'])\s*javascript:[^"']*\2/gi, '$1="#"')
    .replace(/<details\b([^>]*)>/gi, (_match, attrs: string) => {
      const closedAttrs = attrs.replace(/\sopen(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?/gi, "");
      return `<details${closedAttrs}>`;
    });
}

export function formatNextReviewLabel(raw?: string): string {
  if (!raw) return "";
  return String(raw)
    .replace(/[\u2066-\u2069\u200e\u200f]/g, "")
    .replace(/min\(s\)/gi, "min")
    .replace(/dia\(s\)/gi, "d")
    .replace(/mês\(es\)/gi, "meses")
    .replace(/\s+/g, " ")
    .trim();
}

function formatPtDecimal(val: number): string {
  const rounded = Math.round(val * 10) / 10;
  if (Number.isInteger(rounded)) return String(rounded);
  return rounded.toFixed(1).replace(".", ",");
}

export function formatIntervalDays(days: number): string {
  const d = Math.max(1, Math.round(days));
  if (d < 30) return `${d} d`;
  if (d < 365) {
    const m = d / 30;
    const rounded = Math.round(m * 10) / 10;
    return `${formatPtDecimal(m)} ${rounded >= 2 ? "meses" : "mês"}`;
  }
  const y = d / 365;
  const rounded = Math.round(y * 10) / 10;
  return `${formatPtDecimal(y)} ${rounded >= 2 ? "anos" : "ano"}`;
}

export interface ResolvedAnkiDeckConfig {
  delays: number[];
  lapse_delays: number[];
  graduating_ivl: number;
  easy_ivl: number;
  hard_factor: number;
  easy_bonus: number;
  interval_modifier: number;
  lapse_mult: number;
  lapse_min_int: number;
  max_interval: number;
  leech_threshold: number;
  easy_days?: number[];
}

export const DEFAULT_ANKI_DECK_CONFIG: ResolvedAnkiDeckConfig = {
  delays: [1, 10],
  lapse_delays: [10],
  graduating_ivl: 1,
  easy_ivl: 4,
  hard_factor: 1.2,
  easy_bonus: 1.3,
  interval_modifier: 1.0,
  lapse_mult: 0.0,
  lapse_min_int: 1,
  max_interval: 36500,
  leech_threshold: 8,
};

function resolveDeckConfig(
  card?: Partial<AgendaCard> | null,
  deckConfig?: AnkiDeckConfig | null
): ResolvedAnkiDeckConfig {
  const fromCard = card?.deck_config || {};
  const merged = { ...DEFAULT_ANKI_DECK_CONFIG, ...fromCard, ...(deckConfig || {}) };
  const delays =
    Array.isArray(merged.delays) && merged.delays.length > 0
      ? merged.delays.map((x) => Number(x)).filter((x) => Number.isFinite(x) && x > 0)
      : DEFAULT_ANKI_DECK_CONFIG.delays;
  const lapseDelays =
    Array.isArray(merged.lapse_delays) && merged.lapse_delays.length > 0
      ? merged.lapse_delays.map((x) => Number(x)).filter((x) => Number.isFinite(x) && x > 0)
      : DEFAULT_ANKI_DECK_CONFIG.lapse_delays;
  const rawEasyDays = merged.easy_days;
  const easyDays =
    Array.isArray(rawEasyDays) && rawEasyDays.length === 7 && rawEasyDays.every((x) => Number.isFinite(Number(x)))
      ? rawEasyDays.map((x) => Math.max(0, Math.min(1, Number(x))))
      : undefined;
  return {
    delays: delays.length ? delays : DEFAULT_ANKI_DECK_CONFIG.delays,
    lapse_delays: lapseDelays.length ? lapseDelays : DEFAULT_ANKI_DECK_CONFIG.lapse_delays,
    graduating_ivl: Math.max(1, Math.round(Number(merged.graduating_ivl) || 1)),
    easy_ivl: Math.max(2, Math.round(Number(merged.easy_ivl) || 4)),
    hard_factor: Math.max(0.5, Number(merged.hard_factor) || 1.2),
    easy_bonus: Math.max(1.0, Number(merged.easy_bonus) || 1.3),
    interval_modifier: Math.max(0.1, Number(merged.interval_modifier) || 1.0),
    lapse_mult: Math.max(0.0, Number(merged.lapse_mult ?? 0.0) || 0.0),
    lapse_min_int: Math.max(1, Math.round(Number(merged.lapse_min_int) || 1)),
    max_interval: Math.max(1, Math.round(Number(merged.max_interval) || 36500)),
    leech_threshold: Math.max(1, Math.round(Number(merged.leech_threshold) || 8)),
    ...(easyDays ? { easy_days: easyDays } : {}),
  };
}

function isRelearningCardState(card?: Partial<AgendaCard> | null): boolean {
  if (!card) return false;
  if (card.type === 3) return true;
  if (card.queue === 3 && card.type !== 1) return true;
  return false;
}

function formatStepMinutes(minutes: number, withLessThan = false): string {
  const m = Math.max(1, minutes);
  if (m >= 1440) {
    return formatIntervalDays(m / 1440);
  }
  if (m >= 60) {
    const h = formatPtDecimal(m / 60);
    return `${withLessThan ? "< " : ""}${h} h`;
  }
  return `${withLessThan ? "< " : ""}${Math.round(m)} min`;
}

export function formatAnkiHistoryBadge(card?: Partial<AgendaCard> | null): string {
  if (!card) return "";
  const t = card.type;
  const rawIvl = Number(card.ivl ?? card.interval ?? 0);
  const ivl = Number.isFinite(rawIvl) && rawIvl > 0 ? Math.round(rawIvl) : 0;
  const rawFactor = Number(card.factor ?? card.ease ?? 0);
  const easePct =
    Number.isFinite(rawFactor) && rawFactor > 0
      ? Math.round(rawFactor > 10 ? rawFactor / 10 : rawFactor * 100)
      : 0;
  const reps = Number(card.reps ?? 0);

  if (t === 0 && ivl === 0 && reps <= 0) return "";
  if (t === 2 || (t === undefined && ivl > 0)) {
    const parts = ["Rev"];
    if (ivl > 0) parts.push(`ivl ${ivl}d`);
    if (easePct > 0) parts.push(`ease ${easePct}%`);
    return parts.join(" · ");
  }
  if (t === 3) {
    const parts = ["Reaprend"];
    if (ivl > 0) parts.push(`ivl ${ivl}d`);
    if (easePct > 0) parts.push(`ease ${easePct}%`);
    return parts.join(" · ");
  }
  if (t === 1) {
    const parts = ["Aprend"];
    if (ivl > 0) parts.push(`ivl ${ivl}d`);
    if (easePct > 0) parts.push(`ease ${easePct}%`);
    return parts.length > 1 ? parts.join(" · ") : "";
  }
  return "";
}

export function getCardCharCounts(card?: Partial<AgendaCard | V4Card> | null): {
  front: number;
  back: number;
  total: number;
} {
  const front = stripCardHtml(card?.frente).length;
  const back = stripCardHtml(card?.verso).length;
  return { front, back, total: front + back };
}

export function formatCollectionStatusBadge(card?: Partial<AgendaCard | V4Card> | null): string {
  if (!card) return "";
  const hasIvl = card.ivl !== undefined || card.interval !== undefined;
  const rawIvl = Number(card.ivl ?? card.interval ?? 0);
  const ivl = Number.isFinite(rawIvl) ? Math.round(rawIvl) : 0;

  const rawFactor = Number(card.factor ?? card.ease ?? 0);
  const easePct =
    Number.isFinite(rawFactor) && rawFactor > 0
      ? Math.round(rawFactor > 10 ? rawFactor / 10 : rawFactor * 100)
      : 0;

  const hasLapses = card.lapses !== undefined && card.lapses !== null;
  const lapses = hasLapses && Number.isFinite(Number(card.lapses)) ? Math.max(0, Math.round(Number(card.lapses))) : 0;

  if (!hasIvl && easePct === 0 && !hasLapses && card.type !== 2 && card.type !== 3) {
    return "";
  }

  const parts: string[] = [];
  if (hasIvl || card.type === 2 || card.type === 3) {
    parts.push(`ivl ${ivl}d`);
  }
  if (easePct > 0) {
    parts.push(`ease ${easePct}%`);
  }
  parts.push(`lapses ${lapses}`);
  return parts.join(" · ");
}

export function computeAnkiIntervals(
  card?: Partial<AgendaCard> | null,
  deckConfig?: AnkiDeckConfig | null
): [string, string, string, string] {
  const cfg = resolveDeckConfig(card, deckConfig);
  const isRelearn = isRelearningCardState(card);
  const isNew =
    !card ||
    (!isRelearn &&
      card.type !== 1 &&
      (card.queue === 0 ||
        (card.queue !== 1 &&
          card.queue !== 2 &&
          card.queue !== 3 &&
          (card.type === 0 || (card.type === undefined && card.interval === undefined && card.ivl === undefined)))));

  let fallback: [string, string, string, string];
  if (isNew) {
    const d0 = cfg.delays[0] ?? 1;
    const d1 = cfg.delays[1];
    const hardMins = d1 !== undefined ? Math.round((d0 + d1) / 2) : Math.round(d0 * 1.5);
    const goodLabel = d1 !== undefined ? formatStepMinutes(d1, false) : formatIntervalDays(cfg.graduating_ivl);
    const easyDays = Math.min(cfg.max_interval, Math.max(cfg.graduating_ivl + 1, cfg.easy_ivl));
    fallback = [
      formatStepMinutes(d0, true),
      formatStepMinutes(hardMins, false),
      goodLabel,
      formatIntervalDays(easyDays),
    ];
  } else if (isRelearn || card?.queue === 1 || card?.queue === 3 || card?.type === 1) {
    const steps = isRelearn ? cfg.lapse_delays : cfg.delays;
    let curIdx = 0;
    if (typeof card?.step === "number" && Number.isFinite(card.step)) {
      curIdx = Math.max(0, Math.min(steps.length - 1, Math.round(card.step)));
    } else {
      const rawLeft = Number(card?.left ?? 0);
      const remToday =
        Number.isFinite(rawLeft) && rawLeft > 0
          ? rawLeft >= 1000
            ? rawLeft % 1000 || Math.floor(rawLeft / 1000)
            : rawLeft
          : steps.length;
      curIdx = Math.max(0, Math.min(steps.length - 1, steps.length - remToday));
    }

    const againLabel = formatStepMinutes(steps[0] ?? (isRelearn ? 10 : 1), true);
    const hardMins =
      curIdx === 0 && steps.length >= 2
        ? Math.round((steps[0] + steps[1]) / 2)
        : steps.length === 1
        ? Math.round(steps[0] * 1.5)
        : steps[curIdx];
    const hardLabel = formatStepMinutes(hardMins, false);

    const rawIvl = Number(card?.ivl ?? card?.interval ?? 0);
    const gradDays = isRelearn
      ? rawIvl > 0
        ? Math.max(cfg.lapse_min_int, Math.round(rawIvl))
        : cfg.lapse_min_int
      : cfg.graduating_ivl;

    const goodLabel =
      curIdx + 1 < steps.length
        ? formatStepMinutes(steps[curIdx + 1], false)
        : formatIntervalDays(gradDays);

    // Regra exata do Anki SM-2 v3: em reaprendizagem, Fácil = intervalo de graduação + 1 dia
    const easyDays = isRelearn
      ? Math.min(cfg.max_interval, gradDays + 1)
      : Math.min(cfg.max_interval, Math.max(gradDays + 1, cfg.easy_ivl));
    fallback = [againLabel, hardLabel, goodLabel, formatIntervalDays(easyDays)];
  } else {
    const rawIvl = Number(card?.ivl ?? card?.interval ?? 1);
    const interval = Math.max(1, Number.isFinite(rawIvl) ? Math.round(rawIvl) : 1);
    const rawEase = Number(card?.factor ?? card?.ease ?? 2500);
    const normalizedEase =
      Number.isFinite(rawEase) && rawEase > 0 ? (rawEase > 10 ? rawEase / 1000 : rawEase) : 2.5;
    const ease = Math.max(1.3, Math.min(5.0, normalizedEase));
    const overdue = Math.max(0, Number(card?.overdue_days ?? 0) || 0);

    const lapseStepLabel = formatStepMinutes(cfg.lapse_delays[0] ?? 10, true);
    const againLabel =
      cfg.lapse_mult > 0
        ? `${formatIntervalDays(Math.max(cfg.lapse_min_int, Math.round(interval * cfg.lapse_mult * cfg.interval_modifier)))} · ${lapseStepLabel}`
        : lapseStepLabel;

    const hardDays = Math.min(
      cfg.max_interval,
      Math.max(interval + 1, Math.round(interval * cfg.hard_factor * cfg.interval_modifier))
    );
    const goodDays = Math.min(
      cfg.max_interval,
      Math.max(hardDays + 1, Math.round((interval + overdue / 2) * ease * cfg.interval_modifier))
    );
    const easyDays = Math.min(
      cfg.max_interval,
      Math.max(goodDays + 1, Math.round((interval + overdue) * ease * cfg.easy_bonus * cfg.interval_modifier))
    );

    fallback = [
      againLabel,
      formatIntervalDays(hardDays),
      formatIntervalDays(goodDays),
      formatIntervalDays(easyDays),
    ];
  }

  const provided = Array.isArray(card?.next_reviews) ? card!.next_reviews : [];
  return [
    formatNextReviewLabel(provided[0]) || fallback[0],
    formatNextReviewLabel(provided[1]) || fallback[1],
    formatNextReviewLabel(provided[2]) || fallback[2],
    formatNextReviewLabel(provided[3]) || fallback[3],
  ];
}

export function getCardReviewKey(card: Pick<AgendaCard, "card_id" | "note_id" | "deck" | "frente">, index = 0): string {
  if (card && typeof card.card_id === "number" && card.card_id > 0) {
    return `cid:${card.card_id}`;
  }
  if (card && typeof card.note_id === "number" && card.note_id > 0) {
    return `nid:${card.note_id}:${index}`;
  }
  const snippet = stripCardHtml(card?.frente).slice(0, 40);
  return `idx:${index}:${normalizeDeckName(card?.deck)}:${snippet}`;
}

export function clampAreaLimit(value: unknown, fallback = DEFAULT_AREA_LIMIT): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.max(0, Math.min(500, Math.round(num)));
}

export function clampNewLimit(value: unknown, fallback = DEFAULT_NEW_LIMIT): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.max(0, Math.min(500, Math.round(num)));
}

export function clampReviewLimit(value: unknown, fallback: number | null = DEFAULT_REVIEW_LIMIT): number | null {
  if (value === null) return null;
  if (value === undefined || value === "") return fallback;
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.max(0, Math.min(5000, Math.round(num)));
}

export function createDefaultRoutineConfig(): AnkiRoutineConfig {
  return {
    global_default: { new_limit: DEFAULT_NEW_LIMIT, review_limit: DEFAULT_REVIEW_LIMIT },
    by_deck: {},
    order_mode: "reviews_first",
    review_order: "due_first",
  };
}

export function sanitizeRoutineConfig(raw: unknown): AnkiRoutineConfig {
  const def = createDefaultRoutineConfig();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return def;
  const obj = raw as Record<string, unknown>;
  const rawGlobal = (obj.global_default && typeof obj.global_default === "object" ? obj.global_default : {}) as Record<string, unknown>;
  const global_default: AreaTypeLimits = {
    new_limit: clampNewLimit(rawGlobal.new_limit, def.global_default.new_limit),
    review_limit: clampReviewLimit(rawGlobal.review_limit, def.global_default.review_limit),
  };

  const by_deck: Record<string, AreaTypeLimits> = {};
  if (obj.by_deck && typeof obj.by_deck === "object" && !Array.isArray(obj.by_deck)) {
    for (const [k, v] of Object.entries(obj.by_deck as Record<string, unknown>)) {
      const name = String(k || "").trim();
      if (!name || !v || typeof v !== "object") continue;
      const pair = v as Record<string, unknown>;
      by_deck[name] = {
        new_limit: clampNewLimit(pair.new_limit, global_default.new_limit),
        review_limit: clampReviewLimit(pair.review_limit, global_default.review_limit),
      };
    }
  }

  const rawOrder = String(obj.order_mode || "reviews_first") as AnkiOrderMode;
  const order_mode: AnkiOrderMode =
    rawOrder === "reviews_first" || rawOrder === "new_first" || rawOrder === "interleaved" ? rawOrder : "reviews_first";

  const rawRevOrder = String(obj.review_order || "due_first") as AnkiReviewOrder;
  const review_order: AnkiReviewOrder = rawRevOrder === "due_first" || rawRevOrder === "random" ? rawRevOrder : "due_first";

  const hasCatchUp = Boolean(obj.catch_up && typeof obj.catch_up === "object" && !Array.isArray(obj.catch_up));
  return {
    global_default,
    by_deck,
    order_mode,
    review_order,
    ...(hasCatchUp ? { catch_up: sanitizeCatchUpConfig(obj.catch_up) } : {}),
  };
}

export function migrateLegacyAreaLimits(legacyLimits: Record<string, number>): AnkiRoutineConfig {
  const def = createDefaultRoutineConfig();
  const by_deck: Record<string, AreaTypeLimits> = {};
  for (const [rawDeck, rawLimit] of Object.entries(legacyLimits || {})) {
    const deck = String(rawDeck || "").trim();
    if (!deck) continue;
    const total = clampAreaLimit(rawLimit, DEFAULT_AREA_LIMIT);
    if (total === 0) {
      by_deck[deck] = { new_limit: 0, review_limit: 0 };
    } else {
      const newLimit = Math.min(DEFAULT_NEW_LIMIT, Math.max(0, Math.round(total * 0.3)));
      const reviewLimit = Math.max(0, total - newLimit);
      by_deck[deck] = { new_limit: newLimit, review_limit: reviewLimit };
    }
  }
  return { ...def, by_deck };
}

export function isRoutineConfig(val: unknown): val is AnkiRoutineConfig {
  return Boolean(val && typeof val === "object" && "global_default" in val && "by_deck" in val);
}

export function getEffectiveLimit(deck: string, limits: Record<string, number>): number {
  const normalized = normalizeDeckName(deck);
  if (Object.prototype.hasOwnProperty.call(limits, normalized)) {
    return clampAreaLimit(limits[normalized], DEFAULT_AREA_LIMIT);
  }
  return DEFAULT_AREA_LIMIT;
}

export function getEffectiveTypeLimits(deck: string, routine: AnkiRoutineConfig): AreaTypeLimits {
  const normalized = normalizeDeckName(deck);
  if (Object.prototype.hasOwnProperty.call(routine.by_deck, normalized)) {
    return routine.by_deck[normalized];
  }
  return routine.global_default;
}

export interface AreaVisualMeta {
  shortName: string;
  accentBar: string;
  badgeBg: string;
  badgeText: string;
  dotColor: string;
}

export function getAreaVisualMeta(deckName: string): AreaVisualMeta {
  const clean = normalizeDeckName(deckName);
  const low = clean.toLowerCase();
  if (low.includes("clínica") || low.includes("clinica")) {
    return {
      shortName: clean,
      accentBar: "bg-sky-500",
      badgeBg: "bg-sky-500/15 border-sky-500/35",
      badgeText: "text-sky-700 dark:text-sky-300",
      dotColor: "bg-sky-500",
    };
  }
  if (low.includes("cirurgia")) {
    return {
      shortName: clean,
      accentBar: "bg-rose-500",
      badgeBg: "bg-rose-500/15 border-rose-500/35",
      badgeText: "text-rose-700 dark:text-rose-300",
      dotColor: "bg-rose-500",
    };
  }
  if (low.startsWith("go") || low.includes("gineco") || low.includes("obstetr")) {
    return {
      shortName: clean,
      accentBar: "bg-violet-500",
      badgeBg: "bg-violet-500/15 border-violet-500/35",
      badgeText: "text-violet-700 dark:text-violet-300",
      dotColor: "bg-violet-500",
    };
  }
  if (low.includes("pediatria")) {
    return {
      shortName: clean,
      accentBar: "bg-emerald-500",
      badgeBg: "bg-emerald-500/15 border-emerald-500/35",
      badgeText: "text-emerald-700 dark:text-emerald-300",
      dotColor: "bg-emerald-500",
    };
  }
  if (low.includes("preventiva") || low.includes("coletiva") || low.includes("sus")) {
    return {
      shortName: clean,
      accentBar: "bg-amber-500",
      badgeBg: "bg-amber-500/15 border-amber-500/35",
      badgeText: "text-amber-800 dark:text-amber-300",
      dotColor: "bg-amber-500",
    };
  }
  return {
    shortName: clean,
    accentBar: "bg-indigo-500",
    badgeBg: "bg-indigo-500/15 border-indigo-500/35",
    badgeText: "text-indigo-700 dark:text-indigo-300",
    dotColor: "bg-indigo-500",
  };
}

export interface TodayProgressState {
  date: string;
  doneKeysByDeck: Record<string, string[]>;
  learningDoneKeys?: string[];
}

export interface FutureScheduledEntry {
  reviewKey: string;
  card_id?: number;
  deck: string;
  answeredStudyDay: string;
  dueDate: string;
  intervalDays: number;
}

export interface LapsedCardsState {
  date: string;
  sessionKeys: string[];
  carryoverKeys: string[];
}

export interface StudyDayRolloverResult {
  studyDayKey: string;
  changed: boolean;
  previousStudyDayKey: string | null;
  progress: TodayProgressState;
  extraAllowance: Record<string, number>;
  lapsedState: LapsedCardsState;
  futureScheduled: Record<string, FutureScheduledEntry>;
}

export interface ReviewFilterOptions {
  lapsedKeys?: ReadonlySet<string> | string[];
  learningDoneKeys?: ReadonlySet<string> | string[];
  futureScheduled?: Record<string, FutureScheduledEntry>;
  studyDayKey?: string;
  serverDoneByDeck?: Record<string, { new?: number; review?: number; learning?: number; total?: number }>;
}

export interface AreaSummary {
  deck: string;
  totalAgenda: number;
  newCount: number;
  reviewCount: number;
  learningCount: number;
  doneToday: number;
  doneNewToday: number;
  doneReviewToday: number;
  doneLearningToday: number;
  dailyLimit: number;
  newLimit: number;
  reviewLimit: number | null;
  extraAllowance: number;
  effectiveLimit: number;
  pendingTotal: number;
  pendingNewTotal: number;
  pendingReviewTotal: number;
  pendingLearningTotal: number;
  pendingInGoal: number;
  pendingNewInGoal: number;
  pendingReviewInGoal: number;
  goalReached: boolean;
  progressPct: number;
}

export interface ReviewQueueItem {
  card: AgendaCard;
  origIdx: number;
  deck: string;
  reviewKey: string;
}

export function getAnkiStudyDayKey(now: Date = new Date(), rolloverHour: number = 4): string {
  const base = now instanceof Date && !Number.isNaN(now.getTime()) ? now : new Date();
  const hours = Number.isFinite(rolloverHour) ? rolloverHour : 4;
  const wholeHours = Math.trunc(hours);
  const remMinutes = Math.round((hours - wholeHours) * 60);
  const shifted = new Date(base.getTime());
  shifted.setHours(shifted.getHours() - wholeHours, shifted.getMinutes() - remMinutes);
  const year = shifted.getFullYear();
  const month = String(shifted.getMonth() + 1).padStart(2, "0");
  const day = String(shifted.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function addDaysToStudyDayKey(dayKey: string, days: number): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dayKey || "").trim());
  if (!m) return dayKey;
  const baseUtc = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const next = new Date(baseUtc + Math.round(days) * 86_400_000);
  const y = next.getUTCFullYear();
  const mo = String(next.getUTCMonth() + 1).padStart(2, "0");
  const d = String(next.getUTCDate()).padStart(2, "0");
  return `${y}-${mo}-${d}`;
}

export function diffDaysBetweenStudyDayKeys(startDayKey: string, endDayKey: string): number {
  const m1 = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(startDayKey || "").trim());
  const m2 = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(endDayKey || "").trim());
  if (!m1 || !m2) return 0;
  const t1 = Date.UTC(Number(m1[1]), Number(m1[2]) - 1, Number(m1[3]));
  const t2 = Date.UTC(Number(m2[1]), Number(m2[2]) - 1, Number(m2[3]));
  return Math.round((t2 - t1) / 86_400_000);
}

export function estimateAnswerIntervalDays(
  card?: Partial<AgendaCard> | null,
  ease: number = 3,
  deckConfig?: AnkiDeckConfig | null
): number {
  if (ease <= 1) return 0;

  const providedRaw = Array.isArray(card?.next_reviews) ? card!.next_reviews[ease - 1] : undefined;
  const provided = formatNextReviewLabel(providedRaw);
  if (provided) {
    if (/(min|\bh\b|\d\s*h\b)/i.test(provided) && !/\bd\b|dia/i.test(provided)) {
      return 0;
    }
    const m = /([\d.,]+)\s*(anos?|a\b|m[eê]s(?:es)?|dias?|d\b)/i.exec(provided);
    if (m) {
      const num = Number(m[1].replace(",", "."));
      if (Number.isFinite(num) && num > 0) {
        const unit = m[2].toLowerCase();
        if (unit === "a" || unit.startsWith("ano")) return Math.max(1, Math.round(num * 365));
        if (unit.startsWith("m")) return Math.max(1, Math.round(num * 30));
        return Math.max(1, Math.round(num));
      }
    }
  }

  const cfg = resolveDeckConfig(card, deckConfig);
  const isRelearn = isRelearningCardState(card);
  const isNew =
    !card ||
    (!isRelearn &&
      card.type !== 1 &&
      (card.queue === 0 ||
        (card.queue !== 1 &&
          card.queue !== 2 &&
          card.queue !== 3 &&
          (card.type === 0 || (card.type === undefined && card.interval === undefined && card.ivl === undefined)))));

  if (isNew) {
    const d0 = cfg.delays[0] ?? 1;
    const d1 = cfg.delays[1];
    if (ease === 2) {
      const hardMins = d1 !== undefined ? Math.round((d0 + d1) / 2) : Math.round(d0 * 1.5);
      return hardMins >= 1440 ? Math.max(1, Math.round(hardMins / 1440)) : 0;
    }
    if (ease === 3) {
      if (d1 !== undefined) {
        return d1 >= 1440 ? Math.max(1, Math.round(d1 / 1440)) : 0;
      }
      return cfg.graduating_ivl;
    }
    return Math.min(cfg.max_interval, Math.max(cfg.graduating_ivl + 1, cfg.easy_ivl));
  }

  if (isRelearn || card?.type === 1 || card?.queue === 1 || card?.queue === 3) {
    const steps = isRelearn ? cfg.lapse_delays : cfg.delays;
    let curIdx = 0;
    if (typeof card?.step === "number" && Number.isFinite(card.step)) {
      curIdx = Math.max(0, Math.min(steps.length - 1, Math.round(card.step)));
    } else {
      const rawLeft = Number(card?.left ?? 0);
      const remToday =
        Number.isFinite(rawLeft) && rawLeft > 0
          ? rawLeft >= 1000
            ? rawLeft % 1000 || Math.floor(rawLeft / 1000)
            : rawLeft
          : steps.length;
      curIdx = Math.max(0, Math.min(steps.length - 1, steps.length - remToday));
    }

    if (ease === 2) {
      const hardMins =
        curIdx === 0 && steps.length >= 2
          ? Math.round((steps[0] + steps[1]) / 2)
          : steps.length === 1
          ? Math.round(steps[0] * 1.5)
          : steps[curIdx];
      return hardMins >= 1440 ? Math.max(1, Math.round(hardMins / 1440)) : 0;
    }

    const rawIvl = Number(card?.ivl ?? card?.interval ?? 0);
    const gradDays = isRelearn
      ? rawIvl > 0
        ? Math.max(cfg.lapse_min_int, Math.round(rawIvl))
        : cfg.lapse_min_int
      : cfg.graduating_ivl;

    if (ease === 3) {
      if (curIdx + 1 < steps.length) {
        const nextMin = steps[curIdx + 1];
        return nextMin >= 1440 ? Math.max(1, Math.round(nextMin / 1440)) : 0;
      }
      return gradDays;
    }
    return isRelearn
      ? Math.min(cfg.max_interval, gradDays + 1)
      : Math.min(cfg.max_interval, Math.max(gradDays + 1, cfg.easy_ivl));
  }

  const rawIvl = Number(card?.ivl ?? card?.interval ?? 1);
  const interval = Math.max(1, Number.isFinite(rawIvl) ? Math.round(rawIvl) : 1);
  const rawEase = Number(card?.factor ?? card?.ease ?? 2500);
  const normalizedEase =
    Number.isFinite(rawEase) && rawEase > 0 ? (rawEase > 10 ? rawEase / 1000 : rawEase) : 2.5;
  const easeFactor = Math.max(1.3, Math.min(5.0, normalizedEase));
  const overdue = Math.max(0, Number(card?.overdue_days ?? 0) || 0);

  const hardDays = Math.min(
    cfg.max_interval,
    Math.max(interval + 1, Math.round(interval * cfg.hard_factor * cfg.interval_modifier))
  );
  if (ease === 2) return hardDays;
  const goodDays = Math.min(
    cfg.max_interval,
    Math.max(hardDays + 1, Math.round((interval + overdue / 2) * easeFactor * cfg.interval_modifier))
  );
  if (ease === 3) return goodDays;
  return Math.min(
    cfg.max_interval,
    Math.max(goodDays + 1, Math.round((interval + overdue) * easeFactor * cfg.easy_bonus * cfg.interval_modifier))
  );
}

export function isCardDeferredForStudyDay(
  reviewKey: string,
  currentStudyDayKey: string,
  futureScheduled?: Record<string, FutureScheduledEntry> | null
): boolean {
  if (!futureScheduled || !currentStudyDayKey) return false;
  const entry = futureScheduled[reviewKey];
  if (!entry) return false;
  return entry.answeredStudyDay !== currentStudyDayKey && entry.dueDate > currentStudyDayKey;
}

export function getTodayKey(explicitDate?: string): string {
  const clean = String(explicitDate || "").trim();
  if (clean) return clean;
  return getAnkiStudyDayKey();
}

function toStringSet(val?: ReadonlySet<string> | string[]): Set<string> {
  if (!val) return new Set();
  return val instanceof Set ? new Set(val) : new Set(val);
}

export function computeAreaSummaries(
  cards: AgendaCard[],
  limitsOrRoutine: Record<string, number> | AnkiRoutineConfig,
  doneKeysByDeck: Record<string, string[]>,
  extraAllowanceByDeck: Record<string, number> = {},
  options?: ReviewFilterOptions
): AreaSummary[] {
  const lapsedSet = toStringSet(options?.lapsedKeys);
  const learningDoneSet = toStringSet(options?.learningDoneKeys);
  const futureScheduled = options?.futureScheduled;
  const studyDayKey = options?.studyDayKey || getAnkiStudyDayKey();

  const doneSetsByDeck = new Map<string, Set<string>>();
  for (const [d, keys] of Object.entries(doneKeysByDeck || {})) {
    doneSetsByDeck.set(d, new Set(keys || []));
  }

  const grouped = new Map<
    string,
    { cards: Array<{ card: AgendaCard; origIdx: number; key: string }>; newCount: number; reviewCount: number; learningCount: number }
  >();

  cards.forEach((card, origIdx) => {
    if (!card || typeof card !== "object" || isCardSuspended(card)) return;
    const key = getCardReviewKey(card, origIdx);
    const deck = normalizeDeckName(card.deck);
    const isDoneTodayLocally = doneSetsByDeck.get(deck)?.has(key) ?? false;
    if (futureScheduled && isCardDeferredForStudyDay(key, studyDayKey, futureScheduled) && !isDoneTodayLocally) return;
    let bucket = grouped.get(deck);
    if (!bucket) {
      bucket = { cards: [], newCount: 0, reviewCount: 0, learningCount: 0 };
      grouped.set(deck, bucket);
    }
    bucket.cards.push({ card, origIdx, key });
    if (isLearningCard(card) || lapsedSet.has(key)) bucket.learningCount += 1;
    else if (isNewCard(card)) bucket.newCount += 1;
    else bucket.reviewCount += 1;
  });

  const normalizedServerDone = new Map<string, { new: number; review: number; learning: number; total: number }>();
  for (const [rawDeck, counts] of Object.entries(options?.serverDoneByDeck || {})) {
    if (!counts || typeof counts !== "object") continue;
    const normDeck = normalizeDeckName(rawDeck);
    const acc = normalizedServerDone.get(normDeck) || { new: 0, review: 0, learning: 0, total: 0 };
    acc.new += Math.max(0, Number(counts.new || 0));
    acc.review += Math.max(0, Number(counts.review || 0));
    acc.learning += Math.max(0, Number(counts.learning || 0));
    acc.total += Math.max(0, Number(counts.total || 0));
    normalizedServerDone.set(normDeck, acc);
  }

  const useRoutine = isRoutineConfig(limitsOrRoutine);
  const catchUpLimitsMap =
    useRoutine && limitsOrRoutine.catch_up?.enabled
      ? resolveCatchUpTodayLimits(cards, limitsOrRoutine, doneKeysByDeck, extraAllowanceByDeck, options)
      : null;
  const summaries: AreaSummary[] = [];

  for (const [deck, bucket] of grouped.entries()) {
    const doneSet = new Set(doneKeysByDeck[deck] || []);
    const doneInAgendaItems = bucket.cards.filter((item) => doneSet.has(item.key));
    const doneInAgenda = doneInAgendaItems.length;
    const srvDone = normalizedServerDone.get(deck);
    const srvDoneTotal = Math.max(0, Number(srvDone?.total || 0));
    const doneToday = Math.max(doneSet.size, doneInAgenda + srvDoneTotal);

    let doneLearningToday = 0;
    let doneNewToday = 0;
    let doneReviewInAgenda = 0;
    for (const item of doneInAgendaItems) {
      if (isLearningCard(item.card) || learningDoneSet.has(item.key)) {
        doneLearningToday += 1;
      } else if (isNewCard(item.card)) {
        doneNewToday += 1;
      } else {
        doneReviewInAgenda += 1;
      }
    }
    const doneInAgendaKeySet = new Set(doneInAgendaItems.map((item) => item.key));
    let localOutsideLearning = 0;
    let localOutsideNonLearning = 0;
    for (const key of doneSet) {
      if (doneInAgendaKeySet.has(key)) continue;
      if (learningDoneSet.has(key)) localOutsideLearning += 1;
      else localOutsideNonLearning += 1;
    }

    let doneReviewToday = doneReviewInAgenda + localOutsideNonLearning;
    if (srvDone) {
      const srvNew = Math.max(0, Number(srvDone.new || 0));
      const srvLearn = Math.max(0, Number(srvDone.learning || 0));
      const srvRev = Math.max(0, Number(srvDone.review || 0));
      doneNewToday += srvNew;
      doneLearningToday += Math.max(srvLearn, localOutsideLearning);
      // Preserva revisões locais já feitas hoje antes de um sync (que saíram da agenda e do srs_state)
      // sem duplicar com o que o servidor ainda contabiliza em srvDone.
      doneReviewToday = doneReviewInAgenda + Math.max(srvRev, Math.max(0, localOutsideNonLearning - srvNew));
    } else {
      doneLearningToday += localOutsideLearning;
    }

    let pendingLearningTotal = 0;
    let pendingNewTotal = 0;
    let pendingReviewTotal = 0;
    for (const item of bucket.cards) {
      if (doneSet.has(item.key)) continue;
      if (isLearningCard(item.card) || lapsedSet.has(item.key)) {
        pendingLearningTotal += 1;
      } else if (isNewCard(item.card)) {
        pendingNewTotal += 1;
      } else {
        pendingReviewTotal += 1;
      }
    }
    const pendingTotal = pendingLearningTotal + pendingNewTotal + pendingReviewTotal;
    const extraAllowance = Math.max(0, Math.round(Number(extraAllowanceByDeck[deck] || 0)));

    if (useRoutine) {
      const typeLim = catchUpLimitsMap?.[deck] ?? getEffectiveTypeLimits(deck, limitsOrRoutine);
      const newLimit = typeLim.new_limit;
      const reviewLimit = typeLim.review_limit;

      const baseNewQuota = Math.max(0, newLimit - doneNewToday);
      const baseRevQuota = reviewLimit === null ? pendingReviewTotal : Math.max(0, reviewLimit - doneReviewToday);

      const extraForRev = Math.min(extraAllowance, Math.max(0, pendingReviewTotal - baseRevQuota));
      const extraForNew = Math.max(0, extraAllowance - extraForRev);

      const pendingReviewInGoal = Math.min(pendingReviewTotal, baseRevQuota + extraForRev);
      const pendingNewInGoal = Math.min(pendingNewTotal, baseNewQuota + extraForNew);
      // Erros / Aprendizagem / Reaprendizagem entram sem teto diario e nao consomem Novos nem Revisoes
      const pendingInGoal = pendingLearningTotal + pendingReviewInGoal + pendingNewInGoal;

      const finiteBase =
        newLimit +
        (reviewLimit === null ? pendingReviewTotal + doneReviewToday : reviewLimit) +
        pendingLearningTotal +
        doneLearningToday;
      const effectiveLimit = finiteBase + extraAllowance;
      const goalReached = pendingTotal > 0 ? pendingInGoal === 0 : doneToday > 0;
      const targetDenom = doneToday + pendingInGoal;
      const progressPct = targetDenom > 0 ? Math.min(100, Math.round((doneToday / targetDenom) * 100)) : doneToday > 0 ? 100 : 0;

      summaries.push({
        deck,
        totalAgenda: bucket.cards.length,
        newCount: bucket.newCount,
        reviewCount: bucket.reviewCount,
        learningCount: bucket.learningCount,
        doneToday,
        doneNewToday,
        doneReviewToday,
        doneLearningToday,
        dailyLimit: finiteBase,
        newLimit,
        reviewLimit,
        extraAllowance,
        effectiveLimit,
        pendingTotal,
        pendingNewTotal,
        pendingReviewTotal,
        pendingLearningTotal,
        pendingInGoal,
        pendingNewInGoal,
        pendingReviewInGoal,
        goalReached,
        progressPct,
      });
    } else {
      const dailyLimit = getEffectiveLimit(deck, limitsOrRoutine);
      const effectiveLimit = dailyLimit + extraAllowance;
      const nonLearningDone = doneNewToday + doneReviewToday;
      const remainingQuota = Math.max(0, effectiveLimit - nonLearningDone);
      const pendingCapped = Math.min(pendingNewTotal + pendingReviewTotal, remainingQuota);
      const pendingInGoal = pendingLearningTotal + pendingCapped;
      const goalReached = pendingTotal > 0 ? pendingInGoal === 0 : doneToday > 0;
      const progressPct = effectiveLimit > 0 ? Math.min(100, Math.round((doneToday / (effectiveLimit + pendingLearningTotal + doneLearningToday)) * 100)) : 0;

      summaries.push({
        deck,
        totalAgenda: bucket.cards.length,
        newCount: bucket.newCount,
        reviewCount: bucket.reviewCount,
        learningCount: bucket.learningCount,
        doneToday,
        doneNewToday,
        doneReviewToday,
        doneLearningToday,
        dailyLimit,
        newLimit: dailyLimit,
        reviewLimit: dailyLimit,
        extraAllowance,
        effectiveLimit,
        pendingTotal,
        pendingNewTotal,
        pendingReviewTotal,
        pendingLearningTotal,
        pendingInGoal,
        pendingNewInGoal: Math.min(pendingNewTotal, pendingCapped),
        pendingReviewInGoal: Math.min(pendingReviewTotal, pendingCapped),
        goalReached,
        progressPct,
      });
    }
  }

  return summaries;
}

function shuffleWithRng<T>(items: T[], randomFn: () => number): T[] {
  const arr = [...items];
  for (let i = arr.length - 1; i > 0; i--) {
    const j = Math.floor(randomFn() * (i + 1));
    [arr[i], arr[j]] = [arr[j], arr[i]];
  }
  return arr;
}

function interleaveItems(reviews: ReviewQueueItem[], news: ReviewQueueItem[]): ReviewQueueItem[] {
  if (!reviews.length) return [...news];
  if (!news.length) return [...reviews];
  const result: ReviewQueueItem[] = [];
  const total = reviews.length + news.length;
  let rIdx = 0;
  let nIdx = 0;
  for (let i = 0; i < total; i++) {
    const expectedNew = Math.floor(((i + 1) * news.length) / total);
    if (nIdx < expectedNew && nIdx < news.length) {
      result.push(news[nIdx++]);
    } else if (rIdx < reviews.length) {
      result.push(reviews[rIdx++]);
    } else if (nIdx < news.length) {
      result.push(news[nIdx++]);
    }
  }
  return result;
}

export function buildReviewQueue(
  cards: AgendaCard[],
  limitsOrRoutine: Record<string, number> | AnkiRoutineConfig,
  doneKeysByDeck: Record<string, string[]>,
  selectedDeck: string,
  extraAllowanceByDeck: Record<string, number> = {},
  options?: { randomFn?: () => number } & ReviewFilterOptions
): ReviewQueueItem[] {
  const targetAll = selectedDeck === "ALL";
  const lapsedSet = toStringSet(options?.lapsedKeys);
  const futureScheduled = options?.futureScheduled;
  const studyDayKey = options?.studyDayKey || getAnkiStudyDayKey();

  if (!isRoutineConfig(limitsOrRoutine)) {
    const queue: ReviewQueueItem[] = [];
    const remainingByDeck = new Map<string, number>();
    const decksPresent = new Set<string>();
    cards.forEach((c, origIdx) => {
      if (!c || typeof c !== "object" || isCardSuspended(c)) return;
      const key = getCardReviewKey(c, origIdx);
      if (futureScheduled && isCardDeferredForStudyDay(key, studyDayKey, futureScheduled)) return;
      decksPresent.add(normalizeDeckName(c.deck));
    });

    const summaries = computeAreaSummaries(cards, limitsOrRoutine, doneKeysByDeck, extraAllowanceByDeck, options);
    const doneNonLearningByDeck = new Map(summaries.map((s) => [s.deck, s.doneNewToday + s.doneReviewToday]));

    for (const deck of decksPresent) {
      if (!targetAll && deck !== selectedDeck) continue;
      const doneNonLearning = doneNonLearningByDeck.get(deck) ?? (doneKeysByDeck[deck] || []).length;
      const effectiveLimit =
        getEffectiveLimit(deck, limitsOrRoutine) + Math.max(0, Math.round(Number(extraAllowanceByDeck[deck] || 0)));
      remainingByDeck.set(deck, Math.max(0, effectiveLimit - doneNonLearning));
    }

    cards.forEach((card, origIdx) => {
      if (!card || typeof card !== "object" || isCardSuspended(card)) return;
      const deck = normalizeDeckName(card.deck);
      if (!targetAll && deck !== selectedDeck) return;
      const reviewKey = getCardReviewKey(card, origIdx);
      if (futureScheduled && isCardDeferredForStudyDay(reviewKey, studyDayKey, futureScheduled)) return;
      const doneSet = new Set(doneKeysByDeck[deck] || []);
      if (doneSet.has(reviewKey)) return;

      if (isLearningCard(card) || lapsedSet.has(reviewKey)) {
        queue.push({ card, origIdx, deck, reviewKey });
        return;
      }

      const quota = remainingByDeck.get(deck) ?? 0;
      if (quota <= 0) return;
      queue.push({ card, origIdx, deck, reviewKey });
      remainingByDeck.set(deck, quota - 1);
    });

    return queue;
  }

  const summaries = computeAreaSummaries(cards, limitsOrRoutine, doneKeysByDeck, extraAllowanceByDeck, options);
  const newQuotaByDeck = new Map<string, number>();
  const revQuotaByDeck = new Map<string, number>();

  for (const s of summaries) {
    if (!targetAll && s.deck !== selectedDeck) continue;
    newQuotaByDeck.set(s.deck, s.pendingNewInGoal);
    revQuotaByDeck.set(s.deck, s.pendingReviewInGoal);
  }

  const catchUpActive = Boolean(limitsOrRoutine.catch_up?.enabled);
  const learningItems: ReviewQueueItem[] = [];
  const reviewItems: ReviewQueueItem[] = [];
  const reviewCandidatesByDeck = new Map<string, ReviewQueueItem[]>();
  const newItems: ReviewQueueItem[] = [];

  cards.forEach((card, origIdx) => {
    if (!card || typeof card !== "object" || isCardSuspended(card)) return;
    const deck = normalizeDeckName(card.deck);
    if (!targetAll && deck !== selectedDeck) return;
    const reviewKey = getCardReviewKey(card, origIdx);
    if (futureScheduled && isCardDeferredForStudyDay(reviewKey, studyDayKey, futureScheduled)) return;
    const doneSet = new Set(doneKeysByDeck[deck] || []);
    if (doneSet.has(reviewKey)) return;

    // Regra estrita: Erros / Aprendizagem / Reaprendizagem entram sem teto e nunca consomem cota
    if (isLearningCard(card) || lapsedSet.has(reviewKey)) {
      learningItems.push({ card, origIdx, deck, reviewKey });
    } else if (isNewCard(card)) {
      const q = newQuotaByDeck.get(deck) ?? 0;
      if (q <= 0) return;
      newItems.push({ card, origIdx, deck, reviewKey });
      newQuotaByDeck.set(deck, q - 1);
    } else if (catchUpActive) {
      let pool = reviewCandidatesByDeck.get(deck);
      if (!pool) {
        pool = [];
        reviewCandidatesByDeck.set(deck, pool);
      }
      pool.push({ card, origIdx, deck, reviewKey });
    } else {
      const q = revQuotaByDeck.get(deck) ?? 0;
      if (q <= 0) return;
      reviewItems.push({ card, origIdx, deck, reviewKey });
      revQuotaByDeck.set(deck, q - 1);
    }
  });

  const sortByDue = (a: ReviewQueueItem, b: ReviewQueueItem) => {
    const aDue = typeof a.card.due === "number" ? a.card.due : Number.MAX_SAFE_INTEGER;
    const bDue = typeof b.card.due === "number" ? b.card.due : Number.MAX_SAFE_INTEGER;
    if (aDue !== bDue) return aDue - bDue;
    return a.origIdx - b.origIdx;
  };

  if (catchUpActive && limitsOrRoutine.catch_up) {
    const refMaxDue = computeReferenceMaxDue(cards);
    const strategy = limitsOrRoutine.catch_up.strategy;
    const selectedReviews: ReviewQueueItem[] = [];
    for (const [deck, pool] of reviewCandidatesByDeck.entries()) {
      const quota = revQuotaByDeck.get(deck) ?? 0;
      if (quota <= 0) continue;
      const prioritized = sortCatchUpReviewItems(pool, strategy, refMaxDue, studyDayKey);
      selectedReviews.push(...prioritized.slice(0, quota));
    }
    const orderedLearning = [...learningItems].sort(sortByDue);
    const orderedReviews = sortCatchUpReviewItems(selectedReviews, strategy, refMaxDue, studyDayKey);
    const orderedNonNew = [...orderedLearning, ...orderedReviews];
    if (limitsOrRoutine.order_mode === "new_first") {
      return [...newItems, ...orderedNonNew];
    }
    if (limitsOrRoutine.order_mode === "interleaved") {
      return interleaveItems(orderedNonNew, newItems);
    }
    return [...orderedNonNew, ...newItems];
  }

  const orderedLearning =
    limitsOrRoutine.review_order === "random"
      ? shuffleWithRng(learningItems, options?.randomFn || Math.random)
      : [...learningItems].sort(sortByDue);

  const orderedReviews =
    limitsOrRoutine.review_order === "random"
      ? shuffleWithRng(reviewItems, options?.randomFn || Math.random)
      : [...reviewItems].sort(sortByDue);

  const orderedNonNew = [...orderedLearning, ...orderedReviews];

  if (limitsOrRoutine.order_mode === "new_first") {
    return [...newItems, ...orderedNonNew];
  }
  if (limitsOrRoutine.order_mode === "interleaved") {
    return interleaveItems(orderedNonNew, newItems);
  }
  return [...orderedNonNew, ...newItems];
}

// --- Persistência local segura ---

export function loadAreaLimits(storage: StorageLike | null = getDefaultStorage()): Record<string, number> {
  if (!storage) return {};
  try {
    const raw = storage.getItem(AREA_LIMITS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const clean: Record<string, number> = {};
    for (const [k, v] of Object.entries(parsed)) {
      const name = String(k || "").trim();
      if (!name) continue;
      clean[name] = clampAreaLimit(v, DEFAULT_AREA_LIMIT);
    }
    return clean;
  } catch {
    return {};
  }
}

export function saveAreaLimits(
  limits: Record<string, number>,
  storage: StorageLike | null = getDefaultStorage()
): Record<string, number> {
  const clean: Record<string, number> = {};
  for (const [k, v] of Object.entries(limits || {})) {
    const name = String(k || "").trim();
    if (!name) continue;
    clean[name] = clampAreaLimit(v, DEFAULT_AREA_LIMIT);
  }
  if (storage) {
    try {
      storage.setItem(AREA_LIMITS_KEY, JSON.stringify(clean));
    } catch {
      // ignora quota
    }
  }
  return clean;
}

export function loadRoutineConfig(
  storage: StorageLike | null = getDefaultStorage(),
  legacyFallback?: Record<string, number>
): AnkiRoutineConfig {
  if (storage) {
    try {
      const raw = storage.getItem(ROUTINE_CONFIG_KEY);
      if (raw) {
        return sanitizeRoutineConfig(JSON.parse(raw));
      }
    } catch {
      // fallback para migracao
    }
  }
  const legacy = legacyFallback && Object.keys(legacyFallback).length > 0 ? legacyFallback : loadAreaLimits(storage);
  if (Object.keys(legacy).length > 0) {
    const migrated = migrateLegacyAreaLimits(legacy);
    saveRoutineConfig(migrated, storage);
    return migrated;
  }
  return createDefaultRoutineConfig();
}

export function saveRoutineConfig(
  config: AnkiRoutineConfig,
  storage: StorageLike | null = getDefaultStorage()
): AnkiRoutineConfig {
  const clean = sanitizeRoutineConfig(config);
  if (storage) {
    try {
      storage.setItem(ROUTINE_CONFIG_KEY, JSON.stringify(clean));
    } catch {
      // ignora quota
    }
  }
  return clean;
}

export function loadTodayProgress(
  dateKey: string,
  storage: StorageLike | null = getDefaultStorage()
): TodayProgressState {
  const targetDate = getTodayKey(dateKey);
  if (!storage) return { date: targetDate, doneKeysByDeck: {}, learningDoneKeys: [] };
  try {
    const raw = storage.getItem(TODAY_PROGRESS_KEY);
    if (!raw) return { date: targetDate, doneKeysByDeck: {}, learningDoneKeys: [] };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || parsed.date !== targetDate) {
      return { date: targetDate, doneKeysByDeck: {}, learningDoneKeys: [] };
    }
    const map: Record<string, string[]> = {};
    if (parsed.doneKeysByDeck && typeof parsed.doneKeysByDeck === "object") {
      for (const [deck, arr] of Object.entries(parsed.doneKeysByDeck)) {
        if (Array.isArray(arr)) {
          map[deck] = Array.from(new Set(arr.map((x) => String(x))));
        }
      }
    }
    const learningDoneKeys: string[] = Array.isArray(parsed.learningDoneKeys)
      ? Array.from(new Set<string>(parsed.learningDoneKeys.map((x: unknown) => String(x))))
      : [];
    return { date: targetDate, doneKeysByDeck: map, learningDoneKeys };
  } catch {
    return { date: targetDate, doneKeysByDeck: {}, learningDoneKeys: [] };
  }
}

export function recordTodayAnswer(
  dateKey: string,
  deck: string,
  reviewKey: string,
  storage: StorageLike | null = getDefaultStorage(),
  options?: { asLearning?: boolean }
): TodayProgressState {
  const cur = loadTodayProgress(dateKey, storage);
  const normDeck = normalizeDeckName(deck);
  const existing = cur.doneKeysByDeck[normDeck] || [];
  if (!existing.includes(reviewKey)) {
    cur.doneKeysByDeck[normDeck] = [...existing, reviewKey];
  }
  const learningSet = new Set(cur.learningDoneKeys || []);
  if (options?.asLearning) {
    learningSet.add(reviewKey);
  }
  cur.learningDoneKeys = Array.from(learningSet);
  if (storage) {
    try {
      storage.setItem(TODAY_PROGRESS_KEY, JSON.stringify(cur));
      storage.setItem(STUDY_DAY_KEY, cur.date);
    } catch {
      // ignora quota
    }
  }
  return cur;
}

export function removeTodayAnswer(
  dateKey: string,
  deck: string,
  reviewKey: string,
  storage: StorageLike | null = getDefaultStorage()
): TodayProgressState {
  const cur = loadTodayProgress(dateKey, storage);
  const normDeck = normalizeDeckName(deck);
  const existing = cur.doneKeysByDeck[normDeck] || [];
  const next = existing.filter((k) => k !== reviewKey);
  if (next.length > 0) {
    cur.doneKeysByDeck[normDeck] = next;
  } else {
    delete cur.doneKeysByDeck[normDeck];
  }
  cur.learningDoneKeys = (cur.learningDoneKeys || []).filter((k) => k !== reviewKey);
  if (storage) {
    try {
      storage.setItem(TODAY_PROGRESS_KEY, JSON.stringify(cur));
    } catch {
      // ignora quota
    }
  }
  return cur;
}

export function loadExtraAllowance(
  dateKey: string,
  storage: StorageLike | null = getDefaultStorage()
): Record<string, number> {
  const targetDate = getTodayKey(dateKey);
  if (!storage) return {};
  try {
    const raw = storage.getItem(EXTRA_ALLOWANCE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || parsed.date !== targetDate || !parsed.byDeck) return {};
    const out: Record<string, number> = {};
    for (const [k, v] of Object.entries(parsed.byDeck)) {
      const n = Number(v);
      if (Number.isFinite(n) && n > 0) out[k] = Math.round(n);
    }
    return out;
  } catch {
    return {};
  }
}

export function addExtraAllowance(
  dateKey: string,
  deck: string,
  amount: number,
  storage: StorageLike | null = getDefaultStorage()
): Record<string, number> {
  const targetDate = getTodayKey(dateKey);
  const byDeck = loadExtraAllowance(targetDate, storage);
  const normDeck = normalizeDeckName(deck);
  byDeck[normDeck] = Math.max(0, (byDeck[normDeck] || 0) + Math.max(1, Math.round(amount)));
  if (storage) {
    try {
      storage.setItem(EXTRA_ALLOWANCE_KEY, JSON.stringify({ date: targetDate, byDeck }));
    } catch {
      // ignora quota
    }
  }
  return byDeck;
}

export function loadFutureScheduled(
  currentStudyDayKey?: string,
  storage: StorageLike | null = getDefaultStorage()
): Record<string, FutureScheduledEntry> {
  if (!storage) return {};
  try {
    const raw = storage.getItem(FUTURE_SCHEDULED_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const out: Record<string, FutureScheduledEntry> = {};
    for (const [key, val] of Object.entries(parsed)) {
      if (!val || typeof val !== "object") continue;
      const e = val as Record<string, unknown>;
      const dueDate = String(e.dueDate || "").trim();
      const answeredStudyDay = String(e.answeredStudyDay || "").trim();
      const intervalDays = Number(e.intervalDays || 0);
      if (!dueDate || !answeredStudyDay || intervalDays <= 1) continue;
      if (currentStudyDayKey && dueDate <= currentStudyDayKey) continue;
      out[key] = {
        reviewKey: String(e.reviewKey || key),
        ...(typeof e.card_id === "number" ? { card_id: e.card_id } : {}),
        deck: normalizeDeckName(String(e.deck || "")),
        answeredStudyDay,
        dueDate,
        intervalDays,
      };
    }
    return out;
  } catch {
    return {};
  }
}

export function saveFutureScheduled(
  map: Record<string, FutureScheduledEntry>,
  storage: StorageLike | null = getDefaultStorage()
): void {
  if (!storage) return;
  try {
    if (Object.keys(map).length === 0) {
      storage.removeItem(FUTURE_SCHEDULED_KEY);
    } else {
      storage.setItem(FUTURE_SCHEDULED_KEY, JSON.stringify(map));
    }
  } catch {
    // ignora quota
  }
}

export function recordFutureScheduled(
  studyDayKey: string,
  reviewKey: string,
  deck: string,
  intervalDays: number,
  cardId?: number,
  storage: StorageLike | null = getDefaultStorage()
): Record<string, FutureScheduledEntry> {
  const targetDay = getTodayKey(studyDayKey);
  const current = loadFutureScheduled(targetDay, storage);
  if (intervalDays > 1) {
    current[reviewKey] = {
      reviewKey,
      ...(typeof cardId === "number" && cardId > 0 ? { card_id: cardId } : {}),
      deck: normalizeDeckName(deck),
      answeredStudyDay: targetDay,
      dueDate: addDaysToStudyDayKey(targetDay, intervalDays),
      intervalDays: Math.round(intervalDays),
    };
  } else {
    delete current[reviewKey];
  }
  saveFutureScheduled(current, storage);
  return current;
}

export function removeFutureScheduled(
  reviewKey: string,
  currentStudyDayKey?: string,
  storage: StorageLike | null = getDefaultStorage()
): Record<string, FutureScheduledEntry> {
  const current = loadFutureScheduled(currentStudyDayKey, storage);
  delete current[reviewKey];
  saveFutureScheduled(current, storage);
  return current;
}

export function restoreFutureScheduledEntry(
  entry: FutureScheduledEntry | null | undefined,
  currentStudyDayKey?: string,
  storage: StorageLike | null = getDefaultStorage()
): Record<string, FutureScheduledEntry> {
  const current = loadFutureScheduled(currentStudyDayKey, storage);
  if (entry && entry.reviewKey && entry.intervalDays > 1) {
    current[entry.reviewKey] = entry;
  }
  saveFutureScheduled(current, storage);
  return current;
}

export function loadLapsedCardsState(
  studyDayKey: string,
  storage: StorageLike | null = getDefaultStorage()
): LapsedCardsState {
  const targetDate = getTodayKey(studyDayKey);
  if (!storage) return { date: targetDate, sessionKeys: [], carryoverKeys: [] };
  try {
    const raw = storage.getItem(LAPSED_CARDS_KEY);
    if (!raw) return { date: targetDate, sessionKeys: [], carryoverKeys: [] };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") {
      return { date: targetDate, sessionKeys: [], carryoverKeys: [] };
    }
    const prevSession: string[] = Array.isArray(parsed.sessionKeys)
      ? Array.from(new Set<string>(parsed.sessionKeys.map((x: unknown) => String(x))))
      : [];
    const prevCarry: string[] = Array.isArray(parsed.carryoverKeys)
      ? Array.from(new Set<string>(parsed.carryoverKeys.map((x: unknown) => String(x))))
      : [];
    if (parsed.date === targetDate) {
      return { date: targetDate, sessionKeys: prevSession, carryoverKeys: prevCarry };
    }
    // Na virada do dia, erros não resolvidos do dia anterior viram carryover sem limite
    const mergedCarry: string[] = Array.from(new Set<string>([...prevCarry, ...prevSession]));
    return { date: targetDate, sessionKeys: [], carryoverKeys: mergedCarry };
  } catch {
    return { date: targetDate, sessionKeys: [], carryoverKeys: [] };
  }
}

export function saveLapsedCardsState(
  state: LapsedCardsState,
  storage: StorageLike | null = getDefaultStorage()
): LapsedCardsState {
  const clean: LapsedCardsState = {
    date: getTodayKey(state.date),
    sessionKeys: Array.from(new Set(state.sessionKeys || [])),
    carryoverKeys: Array.from(new Set(state.carryoverKeys || [])),
  };
  if (storage) {
    try {
      if (clean.sessionKeys.length === 0 && clean.carryoverKeys.length === 0) {
        storage.removeItem(LAPSED_CARDS_KEY);
      } else {
        storage.setItem(LAPSED_CARDS_KEY, JSON.stringify(clean));
      }
    } catch {
      // ignora quota
    }
  }
  return clean;
}

export function addSessionLapsedKey(
  studyDayKey: string,
  reviewKey: string,
  storage: StorageLike | null = getDefaultStorage()
): LapsedCardsState {
  const cur = loadLapsedCardsState(studyDayKey, storage);
  if (cur.carryoverKeys.includes(reviewKey) || cur.sessionKeys.includes(reviewKey)) {
    return saveLapsedCardsState(cur, storage);
  }
  return saveLapsedCardsState(
    {
      ...cur,
      sessionKeys: [...cur.sessionKeys, reviewKey],
    },
    storage
  );
}

export function removeLapsedKey(
  studyDayKey: string,
  reviewKey: string,
  storage: StorageLike | null = getDefaultStorage()
): LapsedCardsState {
  const cur = loadLapsedCardsState(studyDayKey, storage);
  return saveLapsedCardsState(
    {
      ...cur,
      sessionKeys: cur.sessionKeys.filter((k) => k !== reviewKey),
      carryoverKeys: cur.carryoverKeys.filter((k) => k !== reviewKey),
    },
    storage
  );
}

export function clearSessionLapsedKeys(
  studyDayKey: string,
  storage: StorageLike | null = getDefaultStorage()
): LapsedCardsState {
  const cur = loadLapsedCardsState(studyDayKey, storage);
  return saveLapsedCardsState({ ...cur, sessionKeys: [] }, storage);
}

export function syncStudyDayRollover(
  nowOrDayKey: Date | string = new Date(),
  storage: StorageLike | null = getDefaultStorage()
): StudyDayRolloverResult {
  const studyDayKey =
    typeof nowOrDayKey === "string" ? getTodayKey(nowOrDayKey) : getAnkiStudyDayKey(nowOrDayKey);

  let previousStudyDayKey: string | null = null;
  if (storage) {
    try {
      previousStudyDayKey = storage.getItem(STUDY_DAY_KEY);
      if (!previousStudyDayKey) {
        const rawProg = storage.getItem(TODAY_PROGRESS_KEY);
        if (rawProg) {
          const parsed = JSON.parse(rawProg);
          if (parsed && typeof parsed === "object" && typeof parsed.date === "string" && parsed.date.trim()) {
            previousStudyDayKey = parsed.date.trim();
          }
        }
      }
    } catch {
      previousStudyDayKey = null;
    }
  }

  const changed = previousStudyDayKey !== null && previousStudyDayKey !== studyDayKey;
  const progress = loadTodayProgress(studyDayKey, storage);
  const extraAllowance = loadExtraAllowance(studyDayKey, storage);
  const lapsedState = saveLapsedCardsState(loadLapsedCardsState(studyDayKey, storage), storage);
  const futureScheduled = loadFutureScheduled(studyDayKey, storage);
  saveFutureScheduled(futureScheduled, storage);

  if (storage) {
    try {
      storage.setItem(STUDY_DAY_KEY, studyDayKey);
      if (changed) {
        storage.setItem(TODAY_PROGRESS_KEY, JSON.stringify(progress));
        storage.removeItem(EXTRA_ALLOWANCE_KEY);
      }
    } catch {
      // ignora quota
    }
  }

  return {
    studyDayKey,
    changed,
    previousStudyDayKey,
    progress,
    extraAllowance,
    lapsedState,
    futureScheduled,
  };
}

export interface CachedAgendaPayload {
  agenda_data: string;
  agenda_idx: number;
  cards: AgendaCard[];
}

export function loadCachedAgenda(storage: StorageLike | null = getDefaultStorage()): CachedAgendaPayload | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(CACHED_AGENDA_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || !Array.isArray(parsed.cards)) return null;
    return {
      agenda_data: String(parsed.agenda_data || ""),
      agenda_idx: Number(parsed.agenda_idx || 0),
      cards: parsed.cards.filter((c: unknown) => Boolean(c && typeof c === "object")),
    };
  } catch {
    return null;
  }
}

export function saveCachedAgenda(
  payload: CachedAgendaPayload,
  storage: StorageLike | null = getDefaultStorage()
): void {
  if (!storage) return;
  try {
    storage.setItem(CACHED_AGENDA_KEY, JSON.stringify(payload));
  } catch {
    // ignora quota se agenda for grande
  }
}

export interface OfflineAnswerItem {
  id: string;
  card_id: number;
  ease: number;
  deck: string;
  frente: string;
  created_at: number;
}

export function loadOfflineOutbox(storage: StorageLike | null = getDefaultStorage()): OfflineAnswerItem[] {
  if (!storage) return [];
  try {
    const raw = storage.getItem(OFFLINE_OUTBOX_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (x): x is OfflineAnswerItem =>
        Boolean(x && typeof x === "object" && typeof x.id === "string" && typeof x.card_id === "number")
    );
  } catch {
    return [];
  }
}

export function enqueueOfflineAnswer(
  item: Omit<OfflineAnswerItem, "id" | "created_at">,
  storage: StorageLike | null = getDefaultStorage()
): OfflineAnswerItem[] {
  const cur = loadOfflineOutbox(storage);
  // Preserva um lapso anterior (ease === 1) seguido de acerto (ease > 1) no mesmo card offline,
  // evitando apagar o erro ao sincronizar — enquanto colapsa cliques repetidos da mesma categoria.
  const isPass = item.ease > 1;
  const filtered = cur.filter((x) => {
    if (x.card_id !== item.card_id) return true;
    if (isPass && x.ease === 1) return true;
    return false;
  });
  const now = Date.now();
  const next: OfflineAnswerItem[] = [
    ...filtered,
    {
      ...item,
      id: `${item.card_id}:${now}:${Math.random().toString(36).slice(2, 6)}`,
      created_at: now,
    },
  ];
  if (storage) {
    try {
      storage.setItem(OFFLINE_OUTBOX_KEY, JSON.stringify(next));
    } catch {
      // ignora
    }
  }
  return next;
}

export function removeOfflineAnswers(
  ids: string[],
  storage: StorageLike | null = getDefaultStorage()
): OfflineAnswerItem[] {
  const idSet = new Set(ids);
  const next = loadOfflineOutbox(storage).filter((x) => !idSet.has(x.id));
  if (storage) {
    try {
      if (next.length) storage.setItem(OFFLINE_OUTBOX_KEY, JSON.stringify(next));
      else storage.removeItem(OFFLINE_OUTBOX_KEY);
    } catch {
      // ignora
    }
  }
  return next;
}

export interface UndoHistoryEntry {
  card: AgendaCard;
  origIdx: number;
  deck: string;
  reviewKey: string;
  ease: number;
  isNew: boolean;
  wasLapse?: boolean;
  prevLapsedKeys?: string[];
  prevLapsedState?: LapsedCardsState;
  prevFutureEntry?: FutureScheduledEntry | null;
  prevStreak: number;
  enqueuedOnServer: boolean;
  outboxId?: string;
  answeredAt: string;
}

export function removeOfflineAnswerByCardId(
  cardId: number,
  storage: StorageLike | null = getDefaultStorage()
): { removed: OfflineAnswerItem | null; remaining: OfflineAnswerItem[] } {
  const cur = loadOfflineOutbox(storage);
  let target: OfflineAnswerItem | null = null;
  for (let i = cur.length - 1; i >= 0; i--) {
    if (cur[i].card_id === cardId) {
      target = cur[i];
      break;
    }
  }
  if (!target) {
    return { removed: null, remaining: cur };
  }
  const remaining = removeOfflineAnswers([target.id], storage);
  return { removed: target, remaining };
}

export interface SessionTypeCounts {
  newRemaining: number;
  learningRemaining: number;
  reviewRemaining: number;
  totalRemaining: number;
}

export function computeSessionTypeCounts(
  queue: ReviewQueueItem[],
  lapsedKeys: ReadonlySet<string> | string[] = []
): SessionTypeCounts {
  const lapsedSet = lapsedKeys instanceof Set ? lapsedKeys : new Set(lapsedKeys);
  let newRemaining = 0;
  let learningRemaining = 0;
  let reviewRemaining = 0;

  for (const item of queue) {
    if (!item || !item.card) continue;
    if (lapsedSet.has(item.reviewKey) || item.card.type === 1 || item.card.type === 3) {
      learningRemaining += 1;
    } else if (item.card.type === 0) {
      newRemaining += 1;
    } else {
      reviewRemaining += 1;
    }
  }
  return {
    newRemaining,
    learningRemaining,
    reviewRemaining,
    totalRemaining: newRemaining + learningRemaining + reviewRemaining,
  };
}

export function applyCardOptimizationToAgenda(
  cards: AgendaCard[],
  origIdx: number,
  updated: Pick<V4Card, "frente" | "verso"> & Partial<V4Card>
): AgendaCard[] {
  return cards.map((item, idx) => {
    const hasUpdatedId =
      (typeof updated.card_id === "number" && updated.card_id > 0) ||
      (typeof updated.note_id === "number" && updated.note_id > 0);
    const sameByIdx = !hasUpdatedId && idx === origIdx;
    const sameByCardId =
      typeof updated.card_id === "number" &&
      typeof item.card_id === "number" &&
      item.card_id === updated.card_id;
    const sameByNoteId =
      typeof updated.note_id === "number" &&
      typeof item.note_id === "number" &&
      item.note_id === updated.note_id;
    if (!sameByIdx && !sameByCardId && !sameByNoteId) return item;
    return {
      ...item,
      frente: updated.frente,
      verso: updated.verso,
      ...(updated.deck !== undefined && updated.deck !== "" ? { deck: updated.deck } : {}),
      ...(typeof updated.suspended === "boolean" ? { suspended: updated.suspended } : {}),
      ...(Array.isArray(updated.tags) && updated.tags.length ? { tags: updated.tags } : {}),
      ...(updated.origem ? { origem: updated.origem } : {}),
      ...(updated.rodape ? { rodape: updated.rodape } : {}),
      ...(updated.spec ? { spec: updated.spec } : {}),
    };
  });
}

export function applyCollectionUpdatesToAgenda(
  cards: AgendaCard[],
  updatedCards: Array<Partial<AgendaCard | V4Card>>
): AgendaCard[] {
  if (!updatedCards.length) return cards;
  const byCardId = new Map<number, Partial<AgendaCard | V4Card>>();
  const byNoteId = new Map<number, Partial<AgendaCard | V4Card>>();
  for (const u of updatedCards) {
    if (!u || typeof u !== "object") continue;
    if (typeof u.card_id === "number" && u.card_id > 0) {
      byCardId.set(u.card_id, u);
    }
    if (typeof u.note_id === "number" && u.note_id > 0) {
      byNoteId.set(u.note_id, u);
    }
  }

  return cards.map((item) => {
    if (!item || typeof item !== "object") return item;
    const matchByCard = typeof item.card_id === "number" ? byCardId.get(item.card_id) : undefined;
    const matchByNote = typeof item.note_id === "number" ? byNoteId.get(item.note_id) : undefined;
    const u = matchByCard || matchByNote;
    if (!u) return item;

    const noteSrc = matchByNote || matchByCard;
    return {
      ...item,
      ...(noteSrc?.frente !== undefined ? { frente: noteSrc.frente } : {}),
      ...(noteSrc?.verso !== undefined ? { verso: noteSrc.verso } : {}),
      ...(Array.isArray(noteSrc?.tags) ? { tags: [...noteSrc.tags] } : {}),
      ...(matchByCard ? (matchByCard.deck !== undefined ? { deck: matchByCard.deck } : {}) : u.deck !== undefined ? { deck: u.deck } : {}),
      ...(matchByCard
        ? typeof matchByCard.suspended === "boolean"
          ? { suspended: matchByCard.suspended }
          : {}
        : typeof u.suspended === "boolean"
        ? { suspended: u.suspended }
        : {}),
      ...(u.origem ? { origem: u.origem } : {}),
      ...(u.rodape !== undefined ? { rodape: u.rodape } : {}),
      ...(u.spec ? { spec: u.spec } : {}),
    };
  });
}

export function loadCachedAcervoEdits(storage: StorageLike | null = getDefaultStorage()): Record<string, V4Card> {
  if (!storage) return {};
  try {
    const raw = storage.getItem(CACHED_ACERVO_EDITS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    return parsed as Record<string, V4Card>;
  } catch {
    return {};
  }
}

export function saveCachedAcervoEdit(
  index: number,
  card: V4Card,
  storage: StorageLike | null = getDefaultStorage()
): Record<string, V4Card> {
  const cur = loadCachedAcervoEdits(storage);
  const key = card.note_id ? `nid:${card.note_id}` : `idx:${index}`;
  const next = { ...cur, [key]: card };
  if (storage) {
    try {
      storage.setItem(CACHED_ACERVO_EDITS_KEY, JSON.stringify(next));
    } catch {
      // ignora quota
    }
  }
  return next;
}

export interface OfflineCardSaveItem {
  id: string;
  index?: number;
  card_id?: number;
  note_id?: number;
  card: V4Card;
  enqueue_edit: boolean;
  created_at: number;
}

export function loadOfflineCardSaves(storage: StorageLike | null = getDefaultStorage()): OfflineCardSaveItem[] {
  if (!storage) return [];
  try {
    const raw = storage.getItem(OFFLINE_CARD_SAVES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (x): x is OfflineCardSaveItem => Boolean(x && typeof x === "object" && typeof x.id === "string" && x.card)
    );
  } catch {
    return [];
  }
}

export function enqueueOfflineCardSave(
  item: Omit<OfflineCardSaveItem, "id" | "created_at">,
  storage: StorageLike | null = getDefaultStorage()
): OfflineCardSaveItem[] {
  const cur = loadOfflineCardSaves(storage);
  const id = item.card_id ? `cid:${item.card_id}` : item.note_id ? `nid:${item.note_id}` : `idx:${item.index ?? 0}`;
  const next: OfflineCardSaveItem[] = [
    ...cur.filter((x) => x.id !== id),
    { ...item, id, created_at: Date.now() },
  ];
  if (storage) {
    try {
      storage.setItem(OFFLINE_CARD_SAVES_KEY, JSON.stringify(next));
    } catch {
      // ignora
    }
  }
  return next;
}

export function removeOfflineCardSaves(
  ids: string[],
  storage: StorageLike | null = getDefaultStorage()
): OfflineCardSaveItem[] {
  const idSet = new Set(ids);
  const next = loadOfflineCardSaves(storage).filter((x) => !idSet.has(x.id));
  if (storage) {
    try {
      if (next.length) storage.setItem(OFFLINE_CARD_SAVES_KEY, JSON.stringify(next));
      else storage.removeItem(OFFLINE_CARD_SAVES_KEY);
    } catch {
      // ignora
    }
  }
  return next;
}


export function applyLocalSrsTransition(
  card: AgendaCard,
  ease: number,
  deckConfig?: AnkiDeckConfig | null
): AgendaCard {
  const cfg = resolveDeckConfig(card, deckConfig);
  const isRelearn = isRelearningCardState(card);
  const isNew =
    !isRelearn &&
    card.type !== 1 &&
    (card.queue === 0 ||
      (card.queue !== 1 &&
        card.queue !== 2 &&
        card.queue !== 3 &&
        (card.type === 0 || (card.type === undefined && card.interval === undefined && card.ivl === undefined))));
  const isLearn = !isRelearn && !isNew && (card.type === 1 || card.queue === 1 || card.queue === 3);
  const isReview = !isRelearn && !isNew && !isLearn;

  const rawIvl = Number(card.ivl ?? card.interval ?? 0);
  const ivl = Number.isFinite(rawIvl) && rawIvl > 0 ? Math.round(rawIvl) : 0;
  const rawFactor = Number(card.factor ?? card.ease ?? 2500);
  const factor =
    Number.isFinite(rawFactor) && rawFactor > 0
      ? Math.round(rawFactor <= 10 ? rawFactor * 1000 : rawFactor)
      : 2500;
  const reps = Math.max(0, Number(card.reps ?? 0) || 0);
  const lapses = Math.max(0, Number(card.lapses ?? 0) || 0);
  const activeSteps = isRelearn ? cfg.lapse_delays : cfg.delays;
  let step = 0;
  if (typeof card.step === "number" && Number.isFinite(card.step)) {
    step = Math.max(0, Math.min(activeSteps.length - 1, Math.round(card.step)));
  } else if (!isNew && !isReview) {
    const rawLeft = Number(card.left ?? 0);
    const remToday =
      Number.isFinite(rawLeft) && rawLeft > 0
        ? rawLeft >= 1000
          ? rawLeft % 1000 || Math.floor(rawLeft / 1000)
          : rawLeft
        : activeSteps.length;
    step = Math.max(0, Math.min(activeSteps.length - 1, activeSteps.length - remToday));
  }

  const clampedEase = Math.max(1, Math.min(4, Math.round(ease)));
  const estDays = clampedEase <= 1 ? 0 : estimateAnswerIntervalDays(card, clampedEase, deckConfig);

  let newIvl = ivl;
  let newFactor = factor;
  let newLapses = lapses;
  let newQueue = isReview ? 2 : isNew ? 0 : 1;
  let newType = isReview ? 2 : isRelearn ? 3 : isNew ? 0 : 1;
  let newStep = 0;

  if (clampedEase === 1) {
    if (isReview) {
      newIvl =
        ivl > 0
          ? Math.min(cfg.max_interval, Math.max(cfg.lapse_min_int, Math.round(ivl * cfg.lapse_mult * cfg.interval_modifier)))
          : cfg.lapse_min_int;
      newFactor = Math.max(1300, factor - 200);
      newLapses = lapses + 1;
      newQueue = 1;
      newType = 3;
    } else if (isRelearn) {
      newIvl = Math.max(cfg.lapse_min_int, ivl);
      newQueue = 1;
      newType = 3;
    } else {
      newIvl = 0;
      newQueue = 1;
      newType = 1;
    }
    newStep = 0;
  } else if (estDays <= 0) {
    if (isRelearn) {
      newIvl = Math.max(cfg.lapse_min_int, ivl);
      newQueue = 1;
      newType = 3;
      newStep = clampedEase === 3 ? Math.min(cfg.lapse_delays.length - 1, step + 1) : step;
    } else {
      newIvl = 0;
      newQueue = 1;
      newType = 1;
      newStep = clampedEase === 3 ? Math.min(cfg.delays.length - 1, step + 1) : step;
    }
  } else {
    newIvl = Math.min(cfg.max_interval, Math.max(1, estDays));
    const delta = clampedEase === 2 ? -150 : clampedEase === 4 ? 150 : 0;
    newFactor = isReview ? Math.max(1300, Math.min(5000, factor + delta)) : factor;
    newQueue = 2;
    newType = 2;
    newStep = 0;
  }

  const nextLeft =
    newType === 1
      ? Math.max(1, cfg.delays.length - newStep)
      : newType === 3
      ? Math.max(1, cfg.lapse_delays.length - newStep)
      : 0;

  const baseUpdated: AgendaCard = {
    ...card,
    ivl: newIvl,
    interval: newIvl,
    factor: newFactor,
    ease: newFactor,
    reps: reps + 1,
    lapses: newLapses,
    queue: newQueue,
    type: newType,
    step: newStep,
    left: nextLeft,
    overdue_days: 0,
    next_reviews: undefined,
  };
  return {
    ...baseUpdated,
    next_reviews: computeAnkiIntervals(baseUpdated, deckConfig),
  };
}

export const FLEX_BATCH_PREOPT_KEY = "estudos_v2_anki_flex_batch_preopt_v1";

export function loadFlexBatchPreoptEnabled(storage: StorageLike | null = getDefaultStorage()): boolean {
  if (!storage) return false;
  try {
    return storage.getItem(FLEX_BATCH_PREOPT_KEY) === "1";
  } catch {
    return false;
  }
}

export function saveFlexBatchPreoptEnabled(
  enabled: boolean,
  storage: StorageLike | null = getDefaultStorage()
): void {
  if (!storage) return;
  try {
    storage.setItem(FLEX_BATCH_PREOPT_KEY, enabled ? "1" : "0");
  } catch {
    // ignora quota/storage indisponivel
  }
}

export function cardHasImages(card?: Partial<AgendaCard | V4Card> | null): boolean {
  if (!card) return false;
  const f = String(card.frente || "");
  const v = String(card.verso || "");
  return /<img\b/i.test(f) || /<img\b/i.test(v);
}

export function isCardAlreadyV4(card?: Partial<AgendaCard | V4Card> | null): boolean {
  if (!card) return false;
  const v = String(card.verso || "").toLowerCase();
  if (!v) return false;
  return (
    v.includes("border-left:4px solid") ||
    v.includes("border-left: 4px solid") ||
    v.includes("rgba(30,136,229") ||
    v.includes("rgba(251,140,0") ||
    v.includes("rgba(67,160,71") ||
    v.includes("rgba(229,57,53")
  );
}

export interface FlexBatchQueueItemLike {
  reviewKey: string;
  card: AgendaCard;
}

export function selectNextFlexBatchCandidates<T extends FlexBatchQueueItemLike>(
  orderedQueue: T[],
  opts: {
    alreadyDraftedKeys: ReadonlySet<string> | Record<string, unknown>;
    inFlightKeys: ReadonlySet<string>;
    failedKeys: ReadonlySet<string>;
    maxBatchSize?: number;
    lookahead?: number;
  }
): T[] {
  const maxBatch = Math.max(1, Math.min(5, opts.maxBatchSize ?? 5));
  const lookahead = Math.max(maxBatch, opts.lookahead ?? 24);
  const hasDraft = (k: string) =>
    opts.alreadyDraftedKeys instanceof Set
      ? opts.alreadyDraftedKeys.has(k)
      : Object.prototype.hasOwnProperty.call(opts.alreadyDraftedKeys, k);

  const out: T[] = [];
  // Começa do índice 1 (próximos cards) para nunca competir com o card atual [0]
  for (let i = 1; i < orderedQueue.length && i <= lookahead && out.length < maxBatch; i++) {
    const entry = orderedQueue[i];
    if (!entry || !entry.reviewKey) continue;
    if (hasDraft(entry.reviewKey)) continue;
    if (opts.inFlightKeys.has(entry.reviewKey)) continue;
    if (opts.failedKeys.has(entry.reviewKey)) continue;
    if (cardHasImages(entry.card)) continue;
    if (!stripCardHtml(entry.card.frente)) continue;
    if (isCardAlreadyV4(entry.card)) continue;
    out.push(entry);
  }
  return out;
}

export type FlexBatchTrackStatus =
  | "ready"
  | "running"
  | "queued"
  | "already_v4"
  | "has_image"
  | "error";

export interface FlexBatchTrackItem {
  offset: number;
  reviewKey: string;
  preview: string;
  status: FlexBatchTrackStatus;
  errorMessage?: string;
}

export interface FlexBatchQueueSnapshot {
  items: FlexBatchTrackItem[];
  readyAhead: number;
  runningCount: number;
  eligiblePending: number;
  errorCount: number;
  shouldAutoDispatch: boolean;
}

export function buildFlexBatchQueueSnapshot<T extends FlexBatchQueueItemLike>(
  orderedQueue: T[],
  opts: {
    alreadyDraftedKeys: ReadonlySet<string> | Record<string, unknown>;
    inFlightKeys: ReadonlySet<string>;
    errorByKey: Record<string, string>;
    windowSize?: number;
    lookahead?: number;
    minAutoBatchSize?: number;
    targetReadyBuffer?: number;
  }
): FlexBatchQueueSnapshot {
  const windowSize = Math.max(1, opts.windowSize ?? 8);
  const lookahead = Math.max(windowSize, opts.lookahead ?? 24);
  const minAutoBatchSize = Math.max(1, opts.minAutoBatchSize ?? 2);
  const targetReadyBuffer = Math.max(1, opts.targetReadyBuffer ?? 3);

  const hasDraft = (k: string) =>
    opts.alreadyDraftedKeys instanceof Set
      ? opts.alreadyDraftedKeys.has(k)
      : Object.prototype.hasOwnProperty.call(opts.alreadyDraftedKeys, k);

  const items: FlexBatchTrackItem[] = [];
  let readyAhead = 0;
  let runningCount = 0;
  let eligiblePending = 0;
  let errorCount = 0;

  const limit = Math.min(orderedQueue.length - 1, lookahead);
  for (let i = 1; i <= limit; i++) {
    const entry = orderedQueue[i];
    if (!entry || !entry.reviewKey) continue;
    const key = entry.reviewKey;
    const plainFront = stripCardHtml(entry.card.frente).replace(/\s+/g, " ").trim();
    const preview = plainFront.length > 58 ? `${plainFront.slice(0, 57)}…` : plainFront || "(Sem frente)";

    let status: FlexBatchTrackStatus;
    let errorMessage: string | undefined;
    if (hasDraft(key)) {
      status = "ready";
      readyAhead += 1;
    } else if (opts.inFlightKeys.has(key)) {
      status = "running";
      runningCount += 1;
    } else if (opts.errorByKey[key]) {
      status = "error";
      errorMessage = opts.errorByKey[key];
      errorCount += 1;
    } else if (cardHasImages(entry.card)) {
      status = "has_image";
    } else if (!plainFront || isCardAlreadyV4(entry.card)) {
      status = "already_v4";
    } else {
      status = "queued";
      eligiblePending += 1;
    }

    if (items.length < windowSize) {
      items.push({
        offset: i,
        reviewKey: key,
        preview,
        status,
        ...(errorMessage ? { errorMessage } : {}),
      });
    }
  }

  // Dispara automaticamente apenas se: nada rodando, buffer de prontos abaixo do alvo e pelo menos 2 elegíveis para diluir o prompt
  const shouldAutoDispatch =
    runningCount === 0 && readyAhead < targetReadyBuffer && eligiblePending >= minAutoBatchSize;

  return {
    items,
    readyAhead,
    runningCount,
    eligiblePending,
    errorCount,
    shouldAutoDispatch,
  };
}


