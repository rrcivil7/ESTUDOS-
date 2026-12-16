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
    .replace(/\son[a-z]+\s*=\s*"[^"]*"/gi, "")
    .replace(/\son[a-z]+\s*=\s*'[^']*'/gi, "")
    .replace(/\son[a-z]+\s*=\s*[^\s>]+/gi, "")
    .replace(/(href|src)\s*=\s*(["'])\s*javascript:[^"']*\2/gi, '$1="#"');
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

export const DEFAULT_ANKI_DECK_CONFIG: Required<AnkiDeckConfig> = {
  delays: [1, 10],
  lapse_delays: [10],
  graduating_ivl: 1,
  easy_ivl: 4,
  hard_factor: 1.2,
  easy_bonus: 1.3,
  interval_modifier: 1.0,
  lapse_mult: 0.0,
  lapse_min_int: 1,
};

function resolveDeckConfig(
  card?: Partial<AgendaCard> | null,
  deckConfig?: AnkiDeckConfig | null
): Required<AnkiDeckConfig> {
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
  };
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
  const isNew =
    !card ||
    card.type === 0 ||
    (card.type === undefined && card.interval === undefined && card.ivl === undefined);

  let fallback: [string, string, string, string];
  if (isNew) {
    const d0 = cfg.delays[0] ?? 1;
    const d1 = cfg.delays[1];
    const hardMins = d1 !== undefined ? Math.round((d0 + d1) / 2) : Math.round(d0 * 1.5);
    const easyDays = Math.max(cfg.graduating_ivl + 1, cfg.easy_ivl);
    fallback = [
      formatStepMinutes(d0, true),
      formatStepMinutes(hardMins, false),
      formatIntervalDays(cfg.graduating_ivl),
      formatIntervalDays(easyDays),
    ];
  } else if (card?.type === 1 || card?.type === 3) {
    const isRelearn = card.type === 3;
    const steps = isRelearn ? cfg.lapse_delays : cfg.delays;
    const rawLeft = Number(card.left ?? 0);
    const remToday =
      Number.isFinite(rawLeft) && rawLeft > 0
        ? rawLeft >= 1000
          ? rawLeft % 1000 || Math.floor(rawLeft / 1000)
          : rawLeft
        : steps.length;
    const curIdx = Math.max(0, Math.min(steps.length - 1, steps.length - remToday));

    const againLabel = formatStepMinutes(steps[0] ?? (isRelearn ? 10 : 1), true);
    const hardMins =
      curIdx === 0 && steps.length >= 2
        ? Math.round((steps[0] + steps[1]) / 2)
        : steps.length === 1
        ? Math.round(steps[0] * 1.5)
        : steps[curIdx];
    const hardLabel = formatStepMinutes(hardMins, false);

    const rawIvl = Number(card.ivl ?? card.interval ?? 0);
    const gradDays = isRelearn
      ? rawIvl > 0
        ? Math.max(cfg.lapse_min_int, Math.round(rawIvl))
        : Math.max(cfg.lapse_min_int, cfg.graduating_ivl)
      : cfg.graduating_ivl;

    const goodLabel =
      curIdx + 1 < steps.length
        ? formatStepMinutes(steps[curIdx + 1], false)
        : formatIntervalDays(gradDays);

    const easyDays = isRelearn ? Math.max(gradDays + 1, cfg.easy_ivl) : Math.max(gradDays + 1, cfg.easy_ivl);
    fallback = [againLabel, hardLabel, goodLabel, formatIntervalDays(easyDays)];
  } else {
    const rawIvl = Number(card?.ivl ?? card?.interval ?? 1);
    const interval = Math.max(1, Number.isFinite(rawIvl) ? Math.round(rawIvl) : 1);
    const rawEase = Number(card?.factor ?? card?.ease ?? 2500);
    const normalizedEase =
      Number.isFinite(rawEase) && rawEase > 0 ? (rawEase > 10 ? rawEase / 1000 : rawEase) : 2.5;
    const ease = Math.max(1.3, Math.min(4.0, normalizedEase));

    const lapseStepLabel = formatStepMinutes(cfg.lapse_delays[0] ?? 10, true);
    const againLabel =
      cfg.lapse_mult > 0
        ? `${formatIntervalDays(Math.max(cfg.lapse_min_int, Math.round(interval * cfg.lapse_mult * cfg.interval_modifier)))} · ${lapseStepLabel}`
        : lapseStepLabel;

    const hardDays = Math.max(interval + 1, Math.round(interval * cfg.hard_factor * cfg.interval_modifier));
    const goodDays = Math.max(hardDays + 1, Math.round(interval * ease * cfg.interval_modifier));
    const easyDays = Math.max(goodDays + 1, Math.round(interval * ease * cfg.easy_bonus * cfg.interval_modifier));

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

  return { global_default, by_deck, order_mode, review_order };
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
  dailyLimit: number;
  newLimit: number;
  reviewLimit: number | null;
  extraAllowance: number;
  effectiveLimit: number;
  pendingTotal: number;
  pendingNewTotal: number;
  pendingReviewTotal: number;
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

export function getTodayKey(agendaDate?: string): string {
  const clean = String(agendaDate || "").trim();
  if (clean) return clean;
  return new Date().toISOString().slice(0, 10);
}

export function computeAreaSummaries(
  cards: AgendaCard[],
  limitsOrRoutine: Record<string, number> | AnkiRoutineConfig,
  doneKeysByDeck: Record<string, string[]>,
  extraAllowanceByDeck: Record<string, number> = {}
): AreaSummary[] {
  const grouped = new Map<
    string,
    { cards: Array<{ card: AgendaCard; origIdx: number; key: string }>; newCount: number; reviewCount: number; learningCount: number }
  >();

  cards.forEach((card, origIdx) => {
    if (!card || typeof card !== "object" || isCardSuspended(card)) return;
    const deck = normalizeDeckName(card.deck);
    let bucket = grouped.get(deck);
    if (!bucket) {
      bucket = { cards: [], newCount: 0, reviewCount: 0, learningCount: 0 };
      grouped.set(deck, bucket);
    }
    const key = getCardReviewKey(card, origIdx);
    bucket.cards.push({ card, origIdx, key });
    if (card.type === 0) bucket.newCount += 1;
    else if (card.type === 1 || card.type === 3) bucket.learningCount += 1;
    else if (card.type === 2) bucket.reviewCount += 1;
  });

  const useRoutine = isRoutineConfig(limitsOrRoutine);
  const summaries: AreaSummary[] = [];

  for (const [deck, bucket] of grouped.entries()) {
    const doneSet = new Set(doneKeysByDeck[deck] || []);
    const doneInAgendaItems = bucket.cards.filter((item) => doneSet.has(item.key));
    const doneInAgenda = doneInAgendaItems.length;
    const doneToday = Math.max(doneSet.size, doneInAgenda);
    const doneNewToday = doneInAgendaItems.filter((item) => isNewCard(item.card)).length;
    const doneReviewToday = Math.max(0, doneToday - doneNewToday);

    const pendingNewTotal = bucket.cards.filter((item) => !doneSet.has(item.key) && isNewCard(item.card)).length;
    const pendingReviewTotal = bucket.cards.filter((item) => !doneSet.has(item.key) && !isNewCard(item.card)).length;
    const pendingTotal = Math.max(0, bucket.cards.length - doneInAgenda);
    const extraAllowance = Math.max(0, Math.round(Number(extraAllowanceByDeck[deck] || 0)));

    if (useRoutine) {
      const typeLim = getEffectiveTypeLimits(deck, limitsOrRoutine);
      const newLimit = typeLim.new_limit;
      const reviewLimit = typeLim.review_limit;

      const baseNewQuota = Math.max(0, newLimit - doneNewToday);
      const baseRevQuota = reviewLimit === null ? pendingReviewTotal : Math.max(0, reviewLimit - doneReviewToday);

      const extraForRev = Math.min(extraAllowance, Math.max(0, pendingReviewTotal - baseRevQuota));
      const extraForNew = Math.max(0, extraAllowance - extraForRev);

      const pendingReviewInGoal = Math.min(pendingReviewTotal, baseRevQuota + extraForRev);
      const pendingNewInGoal = Math.min(pendingNewTotal, baseNewQuota + extraForNew);
      const pendingInGoal = pendingReviewInGoal + pendingNewInGoal;

      const finiteBase = newLimit + (reviewLimit === null ? pendingReviewTotal + doneReviewToday : reviewLimit);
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
        dailyLimit: finiteBase,
        newLimit,
        reviewLimit,
        extraAllowance,
        effectiveLimit,
        pendingTotal,
        pendingNewTotal,
        pendingReviewTotal,
        pendingInGoal,
        pendingNewInGoal,
        pendingReviewInGoal,
        goalReached,
        progressPct,
      });
    } else {
      const dailyLimit = getEffectiveLimit(deck, limitsOrRoutine);
      const effectiveLimit = dailyLimit + extraAllowance;
      const remainingQuota = Math.max(0, effectiveLimit - doneToday);
      const pendingInGoal = Math.min(pendingTotal, remainingQuota);
      const goalReached = pendingTotal > 0 ? remainingQuota === 0 : doneToday > 0;
      const progressPct = effectiveLimit > 0 ? Math.min(100, Math.round((doneToday / effectiveLimit) * 100)) : 0;

      summaries.push({
        deck,
        totalAgenda: bucket.cards.length,
        newCount: bucket.newCount,
        reviewCount: bucket.reviewCount,
        learningCount: bucket.learningCount,
        doneToday,
        doneNewToday,
        doneReviewToday,
        dailyLimit,
        newLimit: dailyLimit,
        reviewLimit: dailyLimit,
        extraAllowance,
        effectiveLimit,
        pendingTotal,
        pendingNewTotal,
        pendingReviewTotal,
        pendingInGoal,
        pendingNewInGoal: Math.min(pendingNewTotal, pendingInGoal),
        pendingReviewInGoal: Math.min(pendingReviewTotal, pendingInGoal),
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
  options?: { randomFn?: () => number }
): ReviewQueueItem[] {
  const targetAll = selectedDeck === "ALL";

  if (!isRoutineConfig(limitsOrRoutine)) {
    const queue: ReviewQueueItem[] = [];
    const remainingByDeck = new Map<string, number>();
    const decksPresent = new Set<string>();
    cards.forEach((c) => {
      if (c && typeof c === "object" && !isCardSuspended(c)) decksPresent.add(normalizeDeckName(c.deck));
    });

    for (const deck of decksPresent) {
      if (!targetAll && deck !== selectedDeck) continue;
      const doneCount = (doneKeysByDeck[deck] || []).length;
      const effectiveLimit =
        getEffectiveLimit(deck, limitsOrRoutine) + Math.max(0, Math.round(Number(extraAllowanceByDeck[deck] || 0)));
      remainingByDeck.set(deck, Math.max(0, effectiveLimit - doneCount));
    }

    cards.forEach((card, origIdx) => {
      if (!card || typeof card !== "object" || isCardSuspended(card)) return;
      const deck = normalizeDeckName(card.deck);
      if (!targetAll && deck !== selectedDeck) return;
      const quota = remainingByDeck.get(deck) ?? 0;
      if (quota <= 0) return;
      const reviewKey = getCardReviewKey(card, origIdx);
      const doneSet = new Set(doneKeysByDeck[deck] || []);
      if (doneSet.has(reviewKey)) return;
      queue.push({ card, origIdx, deck, reviewKey });
      remainingByDeck.set(deck, quota - 1);
    });

    return queue;
  }

  const summaries = computeAreaSummaries(cards, limitsOrRoutine, doneKeysByDeck, extraAllowanceByDeck);
  const newQuotaByDeck = new Map<string, number>();
  const revQuotaByDeck = new Map<string, number>();

  for (const s of summaries) {
    if (!targetAll && s.deck !== selectedDeck) continue;
    newQuotaByDeck.set(s.deck, s.pendingNewInGoal);
    revQuotaByDeck.set(s.deck, s.pendingReviewInGoal);
  }

  const reviewItems: ReviewQueueItem[] = [];
  const newItems: ReviewQueueItem[] = [];

  cards.forEach((card, origIdx) => {
    if (!card || typeof card !== "object" || isCardSuspended(card)) return;
    const deck = normalizeDeckName(card.deck);
    if (!targetAll && deck !== selectedDeck) return;
    const reviewKey = getCardReviewKey(card, origIdx);
    const doneSet = new Set(doneKeysByDeck[deck] || []);
    if (doneSet.has(reviewKey)) return;

    if (isNewCard(card)) {
      const q = newQuotaByDeck.get(deck) ?? 0;
      if (q <= 0) return;
      newItems.push({ card, origIdx, deck, reviewKey });
      newQuotaByDeck.set(deck, q - 1);
    } else {
      const q = revQuotaByDeck.get(deck) ?? 0;
      if (q <= 0) return;
      reviewItems.push({ card, origIdx, deck, reviewKey });
      revQuotaByDeck.set(deck, q - 1);
    }
  });

  const orderedReviews =
    limitsOrRoutine.review_order === "random"
      ? shuffleWithRng(reviewItems, options?.randomFn || Math.random)
      : [...reviewItems].sort((a, b) => {
          const aLearn = a.card.type === 1 || a.card.type === 3 ? 0 : 1;
          const bLearn = b.card.type === 1 || b.card.type === 3 ? 0 : 1;
          if (aLearn !== bLearn) return aLearn - bLearn;
          const aDue = typeof a.card.due === "number" ? a.card.due : Number.MAX_SAFE_INTEGER;
          const bDue = typeof b.card.due === "number" ? b.card.due : Number.MAX_SAFE_INTEGER;
          if (aDue !== bDue) return aDue - bDue;
          return a.origIdx - b.origIdx;
        });

  if (limitsOrRoutine.order_mode === "new_first") {
    return [...newItems, ...orderedReviews];
  }
  if (limitsOrRoutine.order_mode === "interleaved") {
    return interleaveItems(orderedReviews, newItems);
  }
  return [...orderedReviews, ...newItems];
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
  if (!storage) return { date: targetDate, doneKeysByDeck: {} };
  try {
    const raw = storage.getItem(TODAY_PROGRESS_KEY);
    if (!raw) return { date: targetDate, doneKeysByDeck: {} };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || parsed.date !== targetDate) {
      return { date: targetDate, doneKeysByDeck: {} };
    }
    const map: Record<string, string[]> = {};
    if (parsed.doneKeysByDeck && typeof parsed.doneKeysByDeck === "object") {
      for (const [deck, arr] of Object.entries(parsed.doneKeysByDeck)) {
        if (Array.isArray(arr)) {
          map[deck] = Array.from(new Set(arr.map((x) => String(x))));
        }
      }
    }
    return { date: targetDate, doneKeysByDeck: map };
  } catch {
    return { date: targetDate, doneKeysByDeck: {} };
  }
}

export function recordTodayAnswer(
  dateKey: string,
  deck: string,
  reviewKey: string,
  storage: StorageLike | null = getDefaultStorage()
): TodayProgressState {
  const cur = loadTodayProgress(dateKey, storage);
  const normDeck = normalizeDeckName(deck);
  const existing = cur.doneKeysByDeck[normDeck] || [];
  if (!existing.includes(reviewKey)) {
    cur.doneKeysByDeck[normDeck] = [...existing, reviewKey];
  }
  if (storage) {
    try {
      storage.setItem(TODAY_PROGRESS_KEY, JSON.stringify(cur));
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
  // Evita duplicar exatamente o mesmo card_id se ainda estiver pendente na fila offline
  const filtered = cur.filter((x) => x.card_id !== item.card_id);
  const next: OfflineAnswerItem[] = [
    ...filtered,
    {
      ...item,
      id: `${item.card_id}:${Date.now()}`,
      created_at: Date.now(),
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
  const target = cur.find((x) => x.card_id === cardId) || null;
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
    const sameByIdx = idx === origIdx;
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
