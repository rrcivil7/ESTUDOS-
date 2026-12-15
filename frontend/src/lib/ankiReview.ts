import type { AgendaCard } from "./types";

export const DEFAULT_AREA_LIMIT = 30;
export const LIMIT_PRESETS = [10, 20, 30, 50] as const;

export const AREA_LIMITS_KEY = "estudos_v2_anki_area_limits";
export const TODAY_PROGRESS_KEY = "estudos_v2_anki_progress_v1";
export const EXTRA_ALLOWANCE_KEY = "estudos_v2_anki_extra_v1";
export const CACHED_AGENDA_KEY = "estudos_v2_anki_cached_agenda_v1";
export const OFFLINE_OUTBOX_KEY = "estudos_v2_anki_offline_outbox_v1";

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

export function getEffectiveLimit(deck: string, limits: Record<string, number>): number {
  const normalized = normalizeDeckName(deck);
  if (Object.prototype.hasOwnProperty.call(limits, normalized)) {
    return clampAreaLimit(limits[normalized], DEFAULT_AREA_LIMIT);
  }
  return DEFAULT_AREA_LIMIT;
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
      badgeBg: "bg-sky-500/12 border-sky-500/25",
      badgeText: "text-sky-600 dark:text-sky-300",
      dotColor: "bg-sky-500",
    };
  }
  if (low.includes("cirurgia")) {
    return {
      shortName: clean,
      accentBar: "bg-rose-500",
      badgeBg: "bg-rose-500/12 border-rose-500/25",
      badgeText: "text-rose-600 dark:text-rose-300",
      dotColor: "bg-rose-500",
    };
  }
  if (low.startsWith("go") || low.includes("gineco") || low.includes("obstetr")) {
    return {
      shortName: clean,
      accentBar: "bg-violet-500",
      badgeBg: "bg-violet-500/12 border-violet-500/25",
      badgeText: "text-violet-600 dark:text-violet-300",
      dotColor: "bg-violet-500",
    };
  }
  if (low.includes("pediatria")) {
    return {
      shortName: clean,
      accentBar: "bg-emerald-500",
      badgeBg: "bg-emerald-500/12 border-emerald-500/25",
      badgeText: "text-emerald-600 dark:text-emerald-300",
      dotColor: "bg-emerald-500",
    };
  }
  if (low.includes("preventiva") || low.includes("coletiva") || low.includes("sus")) {
    return {
      shortName: clean,
      accentBar: "bg-amber-500",
      badgeBg: "bg-amber-500/12 border-amber-500/25",
      badgeText: "text-amber-700 dark:text-amber-300",
      dotColor: "bg-amber-500",
    };
  }
  return {
    shortName: clean,
    accentBar: "bg-slate-500",
    badgeBg: "bg-slate-500/12 border-slate-500/25",
    badgeText: "text-slate-600 dark:text-slate-300",
    dotColor: "bg-slate-500",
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
  dailyLimit: number;
  extraAllowance: number;
  effectiveLimit: number;
  pendingTotal: number;
  pendingInGoal: number;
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
  limits: Record<string, number>,
  doneKeysByDeck: Record<string, string[]>,
  extraAllowanceByDeck: Record<string, number> = {}
): AreaSummary[] {
  const grouped = new Map<
    string,
    { cards: Array<{ card: AgendaCard; origIdx: number; key: string }>; newCount: number; reviewCount: number; learningCount: number }
  >();

  cards.forEach((card, origIdx) => {
    if (!card || typeof card !== "object") return;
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

  const summaries: AreaSummary[] = [];
  for (const [deck, bucket] of grouped.entries()) {
    const doneSet = new Set(doneKeysByDeck[deck] || []);
    const doneInAgenda = bucket.cards.filter((item) => doneSet.has(item.key)).length;
    const doneToday = Math.max(doneSet.size, doneInAgenda);
    const dailyLimit = getEffectiveLimit(deck, limits);
    const extraAllowance = Math.max(0, Math.round(Number(extraAllowanceByDeck[deck] || 0)));
    const effectiveLimit = dailyLimit + extraAllowance;
    const pendingTotal = Math.max(0, bucket.cards.length - doneInAgenda);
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
      dailyLimit,
      extraAllowance,
      effectiveLimit,
      pendingTotal,
      pendingInGoal,
      goalReached,
      progressPct,
    });
  }

  return summaries;
}

export function buildReviewQueue(
  cards: AgendaCard[],
  limits: Record<string, number>,
  doneKeysByDeck: Record<string, string[]>,
  selectedDeck: string,
  extraAllowanceByDeck: Record<string, number> = {}
): ReviewQueueItem[] {
  const queue: ReviewQueueItem[] = [];
  const targetAll = selectedDeck === "ALL";
  const remainingByDeck = new Map<string, number>();

  const decksPresent = new Set<string>();
  cards.forEach((c) => {
    if (c && typeof c === "object") decksPresent.add(normalizeDeckName(c.deck));
  });

  for (const deck of decksPresent) {
    if (!targetAll && deck !== selectedDeck) continue;
    const doneCount = (doneKeysByDeck[deck] || []).length;
    const effectiveLimit = getEffectiveLimit(deck, limits) + Math.max(0, Math.round(Number(extraAllowanceByDeck[deck] || 0)));
    remainingByDeck.set(deck, Math.max(0, effectiveLimit - doneCount));
  }

  cards.forEach((card, origIdx) => {
    if (!card || typeof card !== "object") return;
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
