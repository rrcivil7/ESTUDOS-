import { diffDaysBetweenStudyDayKeys, getAnkiStudyDayKey } from "./ankiReview.ts";
import type { AgendaCard, AnkiDeckConfig, AnkiQueue, AnkiQueueEditItem, SyncConflictStrategy, V4Card } from "./types.ts";

const SAFE_ACTIONS = new Set([
  "version",
  "deckNames",
  "createDeck",
  "changeDeck",
  "getDeckConfig",
  "modelNames",
  "modelFieldNames",
  "addNotes",
  "findCards",
  "cardsInfo",
  "cardsModTime",
  "notesInfo",
  "getReviewsOfCards",
  "updateNoteFields",
  "addTags",
  "removeTags",
  "suspend",
  "unsuspend",
  "areSuspended",
  "answerCards",
  "setDueDate",
  "setEaseFactors",
  "setSpecificValueOfCard",
  "sync",
  "retrieveMediaFile",
]);

export type AnkiCallFn = <T>(
  url: string,
  action: string,
  params?: Record<string, unknown>,
  timeoutMs?: number
) => Promise<T>;

export async function ankiCall<T>(
  url: string,
  action: string,
  params: Record<string, unknown> = {},
  timeoutMs = 10000
): Promise<T> {
  if (!SAFE_ACTIONS.has(action)) throw new Error(`Ação bloqueada: ${action}`);
  const target = url.replace(/\/+$/, "");
  const controller = new AbortController();
  const timer = globalThis.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(target, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, version: 6, params }),
      signal: controller.signal,
    });
    const data = (await res.json()) as { result: T; error: string | null };
    if (data.error) throw new Error(data.error);
    return data.result;
  } finally {
    globalThis.clearTimeout(timer);
  }
}

export function normalizeDeckPath(deck: string): string {
  return String(deck || "")
    .split("::")
    .map((part) => part.trim())
    .filter(Boolean)
    .join("::");
}

export function normalizeTagName(tag: string): string {
  return String(tag || "")
    .trim()
    .replace(/\s+/g, "_");
}

export function normalizeTagList(tags?: string[] | null): string[] {
  if (!Array.isArray(tags)) return [];
  const out: string[] = [];
  const seenLower = new Set<string>();
  for (const raw of tags) {
    const clean = normalizeTagName(String(raw ?? ""));
    if (!clean) continue;
    const low = clean.toLowerCase();
    if (!seenLower.has(low)) {
      seenLower.add(low);
      out.push(clean);
    }
  }
  return out;
}

export function computeTagDiff(
  currentTags: string[],
  desiredTags: string[]
): { toAdd: string[]; toRemove: string[]; desiredNormalized: string[] } {
  const desiredNormalized = normalizeTagList(desiredTags);
  const desiredLower = new Set(desiredNormalized.map((t) => t.toLowerCase()));
  const currentClean = (currentTags || []).map((t) => String(t ?? "").trim()).filter(Boolean);
  const currentLower = new Set(currentClean.map((t) => t.toLowerCase()));

  const toRemove = currentClean.filter((t) => !desiredLower.has(t.toLowerCase()));
  const toAdd = desiredNormalized.filter((t) => !currentLower.has(t.toLowerCase()));
  return { toAdd, toRemove, desiredNormalized };
}

function foldFieldKey(raw: string): string {
  return String(raw || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim()
    .toLowerCase();
}

export type AnkiNoteFieldMap = Record<string, { value?: string; order?: number }>;

export function resolveNoteFieldMapping(fields?: AnkiNoteFieldMap | null): {
  frontField: string | null;
  backField: string | null;
  orderedNames: string[];
} {
  if (!fields || typeof fields !== "object") {
    return { frontField: null, backField: null, orderedNames: [] };
  }
  const orderedNames = Object.entries(fields)
    .map(([name, meta], idx) => ({ name, order: meta?.order ?? idx }))
    .sort((a, b) => a.order - b.order)
    .map((x) => x.name);

  if (orderedNames.length === 0) {
    return { frontField: null, backField: null, orderedNames: [] };
  }

  const frontExactPriority = ["frente", "front", "pergunta", "question", "texto", "text"];
  const backExactPriority = ["verso", "back", "resposta", "answer", "extra", "comentario"];

  let frontField: string | null = null;
  for (const target of frontExactPriority) {
    const found = orderedNames.find((name) => foldFieldKey(name) === target);
    if (found) {
      frontField = found;
      break;
    }
  }
  if (!frontField) {
    frontField =
      orderedNames.find((name) => /^(frente|front|pergunta|questao|texto|text|enunciado)\b/i.test(foldFieldKey(name))) ||
      orderedNames[0];
  }

  const remaining = orderedNames.filter((name) => name !== frontField);
  let backField: string | null = null;
  for (const target of backExactPriority) {
    const found = remaining.find((name) => foldFieldKey(name) === target);
    if (found) {
      backField = found;
      break;
    }
  }
  if (!backField) {
    backField =
      remaining.find((name) => /^(verso|back|resposta|answer|extra|comentario|explicacao)\b/i.test(foldFieldKey(name))) ||
      remaining[0] ||
      null;
  }

  return { frontField, backField, orderedNames };
}

async function resolveBasicModel(url: string, call: AnkiCallFn = ankiCall): Promise<{ modelName: string; front: string; back: string }> {
  const models = await call<string[]>(url, "modelNames");
  const modelName =
    models.find((m) => /^b[aá]sico$/i.test(m)) ||
    models.find((m) => /^basic$/i.test(m)) ||
    models.find((m) => /b[aá]sico|basic/i.test(m)) ||
    models[0];
  if (!modelName) throw new Error("Nenhum tipo de nota encontrado no Anki.");
  let fields: string[] = [];
  try {
    fields = await call<string[]>(url, "modelFieldNames", { modelName });
  } catch {
    // fallback abaixo
  }
  if (fields.length >= 2) return { modelName, front: fields[0], back: fields[1] };
  const pt = /b[aá]sico/i.test(modelName);
  return { modelName, front: pt ? "Frente" : "Front", back: pt ? "Verso" : "Back" };
}

async function resolveClozeModel(
  url: string,
  call: AnkiCallFn = ankiCall
): Promise<{ modelName: string; front: string; back: string } | null> {
  const models = await call<string[]>(url, "modelNames");
  const modelName =
    models.find((m) => /^omiss[aã]o de palavras$/i.test(m)) ||
    models.find((m) => /^cloze$/i.test(m)) ||
    models.find((m) => /omiss[aã]o|cloze/i.test(m));
  if (!modelName) return null;
  let fields: string[] = [];
  try {
    fields = await call<string[]>(url, "modelFieldNames", { modelName });
  } catch {
    // fallback abaixo
  }
  if (fields.length >= 2) return { modelName, front: fields[0], back: fields[1] };
  const pt = /omiss[aã]o/i.test(modelName);
  return { modelName, front: pt ? "Texto" : "Text", back: pt ? "Verso Extra" : "Back Extra" };
}

function isClozeCardText(frente?: string): boolean {
  return /\{\{c[1-9]\d*::/i.test(String(frente || ""));
}

export function extractDeckConfigFromAnkiConnect(raw: unknown): AnkiDeckConfig | null {
  if (!raw || typeof raw !== "object") return null;
  const entry = raw as Record<string, unknown>;
  const newCfg = (entry.new && typeof entry.new === "object" ? entry.new : {}) as Record<string, unknown>;
  const revCfg = (entry.rev && typeof entry.rev === "object" ? entry.rev : {}) as Record<string, unknown>;
  const lapseCfg = (entry.lapse && typeof entry.lapse === "object" ? entry.lapse : {}) as Record<string, unknown>;

  const rawDelays = Array.isArray(newCfg.delays) ? newCfg.delays : [];
  const delays = rawDelays.map(Number).filter((x) => Number.isFinite(x) && x > 0);

  const rawInts = Array.isArray(newCfg.ints) ? newCfg.ints : [];
  const ints = rawInts.map((x) => Math.round(Number(x))).filter((x) => Number.isFinite(x) && x > 0);
  const graduating_ivl = ints.length >= 1 ? Math.max(1, ints[0]) : 1;
  const easy_ivl = ints.length >= 2 ? Math.max(graduating_ivl + 1, ints[1]) : 4;

  const rawLapseDelays = Array.isArray(lapseCfg.delays) ? lapseCfg.delays : [];
  const lapse_delays = rawLapseDelays.map(Number).filter((x) => Number.isFinite(x) && x > 0);

  const hard_factor = Number.isFinite(Number(revCfg.hardFactor)) ? Math.max(0.5, Number(revCfg.hardFactor)) : 1.2;
  const easy_bonus = Number.isFinite(Number(revCfg.ease4)) ? Math.max(1.0, Number(revCfg.ease4)) : 1.3;
  const interval_modifier = Number.isFinite(Number(revCfg.ivlFct)) ? Math.max(0.1, Number(revCfg.ivlFct)) : 1.0;
  const max_interval = Number.isFinite(Number(revCfg.maxIvl)) ? Math.max(1, Math.round(Number(revCfg.maxIvl))) : 36500;
  const lapse_mult = Number.isFinite(Number(lapseCfg.mult)) ? Math.max(0.0, Number(lapseCfg.mult)) : 0.0;
  const lapse_min_int = Number.isFinite(Number(lapseCfg.minInt)) ? Math.max(1, Math.round(Number(lapseCfg.minInt))) : 1;
  const leech_threshold = Number.isFinite(Number(lapseCfg.leechFails)) ? Math.max(1, Math.round(Number(lapseCfg.leechFails))) : 8;

  const rawEasyDays = entry.easyDaysPercentages;
  const easy_days =
    Array.isArray(rawEasyDays) && rawEasyDays.length === 7 && rawEasyDays.every((x) => Number.isFinite(Number(x)))
      ? rawEasyDays.map((x) => Math.round(Math.max(0, Math.min(1, Number(x))) * 1000) / 1000)
      : undefined;

  return {
    delays: delays.length ? delays : [1, 10],
    lapse_delays: lapse_delays.length ? lapse_delays : [10],
    graduating_ivl,
    easy_ivl,
    hard_factor: Math.round(hard_factor * 10000) / 10000,
    easy_bonus: Math.round(easy_bonus * 10000) / 10000,
    interval_modifier: Math.round(interval_modifier * 10000) / 10000,
    lapse_mult: Math.round(lapse_mult * 10000) / 10000,
    lapse_min_int,
    max_interval,
    leech_threshold,
    ...(easy_days ? { easy_days } : {}),
  };
}

async function fetchDeckConfigsMap(
  url: string,
  deckNames: string[],
  call: AnkiCallFn = ankiCall
): Promise<Map<string, AnkiDeckConfig>> {
  const map = new Map<string, AnkiDeckConfig>();
  const unique = Array.from(new Set(deckNames.map((d) => String(d || "").trim()).filter(Boolean)));
  for (const deck of unique) {
    try {
      const raw = await call<Record<string, unknown>>(url, "getDeckConfig", { deck });
      const parsed = extractDeckConfigFromAnkiConnect(raw);
      if (parsed) map.set(deck, parsed);
    } catch {
      // getDeckConfig opcional se AnkiConnect antigo ou mock não suportar
    }
  }
  return map;
}

export async function checkAnkiLocal(url: string): Promise<{ online: boolean; label: string }> {
  try {
    const v = await ankiCall<number>(url, "version");
    return { online: true, label: `Anki v${v}` };
  } catch {
    return { online: false, label: "Anki offline" };
  }
}

export async function getAnkiDecks(url: string): Promise<string[]> {
  return ankiCall<string[]>(url, "deckNames");
}

export async function sendCardsToAnki(url: string, cards: V4Card[], deckName: string): Promise<{ added: number; skipped: number; synced: boolean }> {
  const fallbackDeck = normalizeDeckPath(deckName) || "Residência Médica";
  const uniqueDecks = Array.from(
    new Set(cards.map((c) => normalizeDeckPath(c.deck || "") || fallbackDeck))
  );
  if (!uniqueDecks.length) uniqueDecks.push(fallbackDeck);
  for (const targetDeck of uniqueDecks) {
    await ankiCall(url, "createDeck", { deck: targetDeck });
  }
  const basicMeta = await resolveBasicModel(url);
  const hasCloze = cards.some((c) => isClozeCardText(c.frente));
  const clozeMeta = hasCloze ? await resolveClozeModel(url) : null;
  const notes = cards.map((c) => {
    const meta = isClozeCardText(c.frente) && clozeMeta ? clozeMeta : basicMeta;
    const noteDeck = normalizeDeckPath(c.deck || "") || fallbackDeck;
    return {
      deckName: noteDeck,
      modelName: meta.modelName,
      fields: { [meta.front]: c.frente, [meta.back]: c.verso },
      options: { allowDuplicate: false, duplicateScope: "deck" },
      tags: normalizeTagList(c.tags),
    };
  });
  const ids = (await ankiCall<Array<number | null>>(url, "addNotes", { notes })) || [];
  const added = ids.filter(Boolean).length;
  let synced = false;
  try {
    await ankiCall(url, "sync");
    synced = true;
  } catch {
    // opcional
  }
  return { added, skipped: notes.length - added, synced };
}

export type AnkiCardInfo = {
  cardId: number;
  note: number;
  deckName?: string;
  modelName?: string;
  type?: number;
  queue?: number;
  due?: number;
  interval?: number;
  factor?: number;
  reps?: number;
  lapses?: number;
  left?: number;
  nextReviews?: string[];
  fields?: Record<string, { value: string; order?: number }>;
};

export type AnkiNoteInfo = {
  noteId: number;
  modelName?: string;
  mod?: number;
  tags?: string[];
  cards?: number[];
  fields?: Record<string, { value: string; order?: number }>;
};

const CARDS_INFO_BATCH_SIZE = 200;
export const COLLECTION_INFO_BATCH_SIZE = 500;
export const COLLECTION_UPLOAD_CHUNK_SIZE = 500;
const PER_AREA_DEFAULT_LIMIT = 150;
const PER_AREA_DUE_FETCH_CAP = 250;
const GLOBAL_DEFAULT_LIMIT = 1500;

const ANKI_PLACEHOLDER_PREFIXES = [
  "atualize para a versão mais recente do anki",
  "atualize para a versao mais recente do anki",
  "please update to the latest anki version",
];

function stripHtmlPlain(raw: unknown): string {
  return String(raw || "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function isPlaceholderAnkiCard(card?: { frente?: unknown; verso?: unknown } | null): boolean {
  if (!card) return false;
  for (const field of [card.frente, card.verso]) {
    const plain = stripHtmlPlain(field).toLowerCase();
    if (!plain) continue;
    if (ANKI_PLACEHOLDER_PREFIXES.some((prefix) => plain.startsWith(prefix))) {
      return true;
    }
  }
  return false;
}

function escapeAnkiQueryValue(value: string): string {
  return value.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

function getAreaDepth(allDecks: string[]): 1 | 2 {
  const nonDefault = allDecks
    .map((d) => d.trim())
    .filter((d) => d && !/^(padr[aã]o|default)$/i.test(d));
  const roots = new Set(nonDefault.map((d) => d.split("::")[0]).filter(Boolean));
  if (roots.size === 1) {
    const level2 = new Set(
      nonDefault
        .map((d) => d.split("::"))
        .filter((parts) => parts.length >= 2)
        .map((parts) => `${parts[0]}::${parts[1]}`)
    );
    if (level2.size >= 2) return 2;
  }
  return 1;
}

function extractAreaName(deck: string | undefined, depth: 1 | 2 = 1): string {
  const raw = (deck || "").trim();
  if (!raw) return "Sem baralho";
  const parts = raw.split("::").filter(Boolean);
  if (!parts.length) return raw;
  return depth === 2 && parts.length >= 2 ? `${parts[0]}::${parts[1]}` : parts[0];
}

function resolveAreasFromDecks(allDecks: string[]): { areas: string[]; depth: 1 | 2 } {
  const cleanDecks = Array.from(new Set(allDecks.map((d) => d.trim()).filter(Boolean)));
  const depth = getAreaDepth(cleanDecks);
  const effective =
    depth === 2
      ? cleanDecks.filter((d) => d.includes("::") || !cleanDecks.some((other) => other.startsWith(`${d}::`)))
      : cleanDecks;
  const areas = Array.from(new Set(effective.map((d) => extractAreaName(d, depth)).filter(Boolean)));
  return { areas, depth };
}

function cardPriority(ci: AnkiCardInfo): number {
  if (ci.type === 3 || ci.type === 1 || ci.queue === 1 || ci.queue === 3) return 0;
  if (ci.type === 2 || ci.queue === 2) return 1;
  return 2;
}

async function fetchCardsInfoBatched(
  url: string,
  ids: number[],
  call: AnkiCallFn = ankiCall,
  batchSize = CARDS_INFO_BATCH_SIZE
): Promise<AnkiCardInfo[]> {
  const all: AnkiCardInfo[] = [];
  const step = Math.max(1, batchSize);
  for (let i = 0; i < ids.length; i += step) {
    const chunk = ids.slice(i, i + step);
    const infos = (await call<AnkiCardInfo[]>(url, "cardsInfo", { cards: chunk })) || [];
    all.push(...infos.filter(Boolean));
  }
  return all;
}

async function fetchNotesInfoBatched(
  url: string,
  noteIds: number[],
  call: AnkiCallFn = ankiCall,
  batchSize = CARDS_INFO_BATCH_SIZE
): Promise<Map<number, AnkiNoteInfo>> {
  const map = new Map<number, AnkiNoteInfo>();
  const unique = Array.from(new Set(noteIds.filter((n) => Number.isFinite(n) && n > 0)));
  const step = Math.max(1, batchSize);
  for (let i = 0; i < unique.length; i += step) {
    const chunk = unique.slice(i, i + step);
    const infos = (await call<AnkiNoteInfo[]>(url, "notesInfo", { notes: chunk })) || [];
    for (const n of infos) {
      if (n && n.noteId) map.set(Number(n.noteId), n);
    }
  }
  return map;
}

function toAgendaCard(
  ci: AnkiCardInfo,
  noteInfo?: AnkiNoteInfo,
  deckConfig?: AnkiDeckConfig
): AgendaCard {
  const fieldSource = ci.fields && Object.keys(ci.fields).length ? ci.fields : noteInfo?.fields;
  const { frontField, backField } = resolveNoteFieldMapping(fieldSource);
  const frente = frontField && fieldSource?.[frontField]?.value ? fieldSource[frontField].value || "" : "";
  const verso = backField && fieldSource?.[backField]?.value ? fieldSource[backField].value || "" : "";
  return {
    card_id: ci.cardId,
    note_id: ci.note,
    deck: ci.deckName || "",
    frente,
    verso,
    ...(Array.isArray(noteInfo?.tags) ? { tags: noteInfo!.tags } : {}),
    ...(ci.queue === -1 ? { suspended: true } : { suspended: false }),
    ...(typeof ci.type === "number" ? { type: ci.type } : {}),
    ...(typeof ci.queue === "number" ? { queue: ci.queue } : {}),
    ...(typeof ci.due === "number" ? { due: ci.due } : {}),
    ...(typeof ci.interval === "number" ? { interval: ci.interval, ivl: ci.interval } : {}),
    ...(typeof ci.factor === "number" ? { factor: ci.factor } : {}),
    ...(typeof ci.reps === "number" ? { reps: ci.reps } : {}),
    ...(typeof ci.lapses === "number" ? { lapses: ci.lapses } : {}),
    ...(typeof ci.left === "number" ? { left: ci.left } : {}),
    ...(Array.isArray(ci.nextReviews) ? { next_reviews: ci.nextReviews } : {}),
    ...(deckConfig ? { deck_config: deckConfig } : {}),
  };
}

function computeAnchorDueFromInfos(infos: AnkiCardInfo[]): number | undefined {
  let maxDue: number | undefined;
  for (const ci of infos) {
    if (ci.queue === 2 && typeof ci.due === "number" && Number.isFinite(ci.due) && ci.due >= 0) {
      if (maxDue === undefined || ci.due > maxDue) {
        maxDue = ci.due;
      }
    }
  }
  return maxDue;
}

export async function pullDueTodayFromAnki(
  url: string,
  deckName = "ALL",
  limit = GLOBAL_DEFAULT_LIMIT
): Promise<{ agenda_data: string; agenda_idx: number; anchor_due?: number; cards: AgendaCard[] }> {
  const today = getAnkiStudyDayKey();
  const globalLimit = Math.max(1, limit || GLOBAL_DEFAULT_LIMIT);

  if (deckName !== "ALL") {
    const escaped = escapeAnkiQueryValue(deckName);
    const dueIds = (await ankiCall<number[]>(url, "findCards", { query: `deck:"${escaped}" is:due` })) || [];
    const remainingForNew = Math.max(0, globalLimit - dueIds.length);
    const newIds =
      remainingForNew > 0
        ? ((await ankiCall<number[]>(url, "findCards", { query: `deck:"${escaped}" is:new` })) || []).slice(0, remainingForNew)
        : [];
    const ids = Array.from(new Set([...dueIds.slice(0, globalLimit), ...newIds])).slice(0, globalLimit);
    if (!ids.length) return { agenda_data: today, agenda_idx: 0, cards: [] };
    const infos = await fetchCardsInfoBatched(url, ids);
    infos.sort((a, b) => cardPriority(a) - cardPriority(b) || (a.due ?? 0) - (b.due ?? 0));
    const sliced = infos.slice(0, globalLimit);
    let notesMap = new Map<number, AnkiNoteInfo>();
    try {
      notesMap = await fetchNotesInfoBatched(url, sliced.map((c) => c.note));
    } catch {
      // tags opcionais se notesInfo falhar
    }
    const deckConfigs = await fetchDeckConfigsMap(
      url,
      sliced.map((c) => c.deckName || "")
    );
    const anchorDue = computeAnchorDueFromInfos(sliced);
    return {
      agenda_data: today,
      agenda_idx: 0,
      ...(anchorDue !== undefined ? { anchor_due: anchorDue } : {}),
      cards: sliced.map((ci) =>
        toAgendaCard(ci, notesMap.get(Number(ci.note)), deckConfigs.get((ci.deckName || "").trim()))
      ),
    };
  }

  let areas: string[] = [];
  let depth: 1 | 2 = 1;
  try {
    const allDecks = (await ankiCall<string[]>(url, "deckNames")) || [];
    const resolved = resolveAreasFromDecks(allDecks);
    areas = resolved.areas;
    depth = resolved.depth;
  } catch {
    areas = [];
  }

  const perAreaBuckets = new Map<string, AnkiCardInfo[]>();

  if (areas.length > 0) {
    const perAreaTarget = Math.min(globalLimit, PER_AREA_DEFAULT_LIMIT);
    const dueFetchCap = Math.max(PER_AREA_DUE_FETCH_CAP, perAreaTarget);

    for (const area of areas) {
      const escaped = escapeAnkiQueryValue(area);
      const dueIds = (await ankiCall<number[]>(url, "findCards", { query: `deck:"${escaped}" is:due` })) || [];
      let selectedInfos: AnkiCardInfo[] = [];

      if (dueIds.length > 0) {
        const dueInfos = await fetchCardsInfoBatched(url, dueIds.slice(0, dueFetchCap));
        dueInfos.sort((a, b) => cardPriority(a) - cardPriority(b) || (a.due ?? 0) - (b.due ?? 0));
        selectedInfos = dueInfos.slice(0, perAreaTarget);
      }

      if (selectedInfos.length < perAreaTarget) {
        const neededNew = perAreaTarget - selectedInfos.length;
        const newIds = (await ankiCall<number[]>(url, "findCards", { query: `deck:"${escaped}" is:new` })) || [];
        if (newIds.length > 0) {
          const seen = new Set(selectedInfos.map((c) => c.cardId));
          const extraIds = newIds.filter((id) => !seen.has(id)).slice(0, neededNew);
          if (extraIds.length > 0) {
            const newInfos = await fetchCardsInfoBatched(url, extraIds);
            newInfos.sort((a, b) => (a.due ?? 0) - (b.due ?? 0));
            selectedInfos.push(...newInfos);
          }
        }
      }

      if (selectedInfos.length > 0) {
        perAreaBuckets.set(area, selectedInfos.slice(0, perAreaTarget));
      }
    }
  } else {
    const dueIds = (await ankiCall<number[]>(url, "findCards", { query: "is:due" })) || [];
    const remainingForNew = Math.max(0, globalLimit - dueIds.length);
    const newIds =
      remainingForNew > 0
        ? ((await ankiCall<number[]>(url, "findCards", { query: "is:new" })) || []).slice(0, remainingForNew)
        : [];
    const ids = Array.from(new Set([...dueIds.slice(0, globalLimit), ...newIds])).slice(0, globalLimit);
    if (!ids.length) return { agenda_data: today, agenda_idx: 0, cards: [] };
    const infos = await fetchCardsInfoBatched(url, ids);
    for (const ci of infos) {
      const area = extractAreaName(ci.deckName, depth);
      const list = perAreaBuckets.get(area) || [];
      list.push(ci);
      perAreaBuckets.set(area, list);
    }
    for (const [area, list] of perAreaBuckets.entries()) {
      list.sort((a, b) => cardPriority(a) - cardPriority(b) || (a.due ?? 0) - (b.due ?? 0));
      perAreaBuckets.set(area, list.slice(0, PER_AREA_DEFAULT_LIMIT));
    }
  }

  const selected: AnkiCardInfo[] = [];
  const seenCardIds = new Set<number>();
  const queues = Array.from(perAreaBuckets.values()).filter((q) => q.length > 0);
  let idx = 0;
  while (selected.length < globalLimit) {
    let addedInRound = false;
    for (const q of queues) {
      if (idx < q.length && selected.length < globalLimit) {
        const card = q[idx];
        if (!seenCardIds.has(card.cardId)) {
          seenCardIds.add(card.cardId);
          selected.push(card);
        }
        addedInRound = true;
      }
    }
    if (!addedInRound) break;
    idx++;
  }

  let notesMap = new Map<number, AnkiNoteInfo>();
  try {
    notesMap = await fetchNotesInfoBatched(url, selected.map((c) => c.note));
  } catch {
    // tags opcionais se notesInfo falhar
  }
  const deckConfigs = await fetchDeckConfigsMap(
    url,
    selected.map((c) => c.deckName || "")
  );
  const anchorDue = computeAnchorDueFromInfos(selected);

  return {
    agenda_data: today,
    agenda_idx: 0,
    ...(anchorDue !== undefined ? { anchor_due: anchorDue } : {}),
    cards: selected.map((ci) =>
      toAgendaCard(ci, notesMap.get(Number(ci.note)), deckConfigs.get((ci.deckName || "").trim()))
    ),
  };
}

export interface CollectionChunkPayload {
  cards: V4Card[];
  chunk_index: number;
  total_chunks: number;
  replace: boolean;
}

export async function pullCollectionFromAnki(
  url: string,
  maxCards = 50000,
  options?: { call?: AnkiCallFn }
): Promise<V4Card[]> {
  const call = options?.call || ankiCall;
  const rawIds = (await call<number[]>(url, "findCards", { query: "deck:*" })) || [];
  const uniqueIds = Array.from(new Set(rawIds.map(Number).filter((id) => Number.isFinite(id) && id > 0)));
  const ids = Number.isFinite(maxCards) && maxCards > 0 ? uniqueIds.slice(0, maxCards) : uniqueIds;
  if (!ids.length) return [];

  const cardInfos = await fetchCardsInfoBatched(url, ids, call, COLLECTION_INFO_BATCH_SIZE);
  const notesMap = await fetchNotesInfoBatched(
    url,
    cardInfos.map((c) => c.note),
    call,
    COLLECTION_INFO_BATCH_SIZE
  );
  const deckConfigs = await fetchDeckConfigsMap(
    url,
    cardInfos.map((c) => c.deckName || ""),
    call
  );

  const seenCardIds = new Set<number>();
  const cards: V4Card[] = [];
  for (const ci of cardInfos) {
    const cid = Number(ci?.cardId || 0);
    if (cid > 0) {
      if (seenCardIds.has(cid)) continue;
      seenCardIds.add(cid);
    }
    const base = toAgendaCard(ci, notesMap.get(Number(ci.note)), deckConfigs.get((ci.deckName || "").trim()));
    if (isPlaceholderAnkiCard(base)) continue;
    cards.push({
      ...base,
      tags: base.tags || [],
      origem: "Anki Desktop",
    });
  }
  return cards;
}

export async function sendCollectionInChunks(
  cards: V4Card[],
  sendChunk: (payload: CollectionChunkPayload) => Promise<{ ok: boolean; count: number }>,
  options?: {
    chunkSize?: number;
    onProgress?: (info: { chunkIndex: number; totalChunks: number; label: string }) => void;
  }
): Promise<{ ok: boolean; count: number; totalChunks: number }> {
  const chunkSize = Math.max(1, options?.chunkSize ?? COLLECTION_UPLOAD_CHUNK_SIZE);
  const seenCardIds = new Set<number>();
  const cleanCards: V4Card[] = [];
  for (const card of cards) {
    if (!card || isPlaceholderAnkiCard(card)) continue;
    const cid = typeof card.card_id === "number" && card.card_id > 0 ? card.card_id : 0;
    if (cid > 0) {
      if (seenCardIds.has(cid)) continue;
      seenCardIds.add(cid);
    }
    cleanCards.push(card);
  }
  if (!cleanCards.length) {
    return { ok: true, count: 0, totalChunks: 0 };
  }
  const totalChunks = Math.ceil(cleanCards.length / chunkSize);
  let finalCount = cleanCards.length;
  for (let chunkIndex = 0; chunkIndex < totalChunks; chunkIndex++) {
    const chunk = cleanCards.slice(chunkIndex * chunkSize, (chunkIndex + 1) * chunkSize);
    options?.onProgress?.({
      chunkIndex,
      totalChunks,
      label: `Enviando lote ${chunkIndex + 1}/${totalChunks}...`,
    });
    const res = await sendChunk({
      cards: chunk,
      chunk_index: chunkIndex,
      total_chunks: totalChunks,
      replace: chunkIndex === 0,
    });
    if (typeof res?.count === "number") {
      finalCount = res.count;
    }
  }
  return { ok: true, count: finalCount, totalChunks };
}

export interface SyncFailureDetail {
  scope: "answer" | "edit" | "new";
  label: string;
  note_id?: number;
  card_id?: number;
  reason: string;
}

export interface SyncQueueResult {
  ackPayload: {
    applied_answers: Array<{ card_id: number; ease: number }>;
    applied_note_ids: number[];
    applied_edit_card_ids: number[];
    applied_new_fingerprints: string[];
  };
  logs: string[];
  errors: number;
  confirmedCount: number;
  failedCount: number;
  conflictsResolved: number;
  summaryLine: string;
  failures: SyncFailureDetail[];
}

type AnkiRevlogEntry = {
  id?: number;
  usn?: number;
  ease?: number;
  ivl?: number;
  lastIvl?: number;
  factor?: number;
  time?: number;
  type?: number;
};

const CONFLICT_SKEW_MS = 2000;

export async function syncQueueWithAnki(
  url: string,
  queue: AnkiQueue,
  defaultDeck: string,
  options?: {
    call?: AnkiCallFn;
    todayStudyDay?: string;
    conflictStrategy?: SyncConflictStrategy;
  }
): Promise<SyncQueueResult> {
  const call = options?.call || ankiCall;
  const todayStudyDay = options?.todayStudyDay || getAnkiStudyDayKey();
  const conflictStrategy: SyncConflictStrategy = options?.conflictStrategy || "last_write_wins";
  const logs: string[] = [];
  const failures: SyncFailureDetail[] = [];
  let errors = 0;
  let conflictsResolved = 0;

  const applied_answers: Array<{ card_id: number; ease: number }> = [];
  const applied_note_ids: number[] = [];
  const applied_edit_card_ids: number[] = [];
  const applied_new_fingerprints: string[] = [];

  const ver = await call<number>(url, "version");
  logs.push(`Conectado ao AnkiConnect v${ver}.`);

  // Pre-sync com AnkiWeb antes de mutar o Anki Desktop para puxar alterações feitas no AnkiDroid
  try {
    await call(url, "sync");
    logs.push("Pré-sync AnkiWeb concluído (estado mais recente carregado).");
  } catch (e) {
    logs.push(`Aviso: pré-sync AnkiWeb ignorado (${(e as Error).message}).`);
  }

  const respostas = (queue.respostas_pendentes || []).filter((r) => r && r.card_id);
  if (respostas.length) {
    const srsMap = queue.srs_state || {};
    const groupedByCard = new Map<number, typeof respostas>();
    for (const r of respostas) {
      const cid = Number(r.card_id);
      const list = groupedByCard.get(cid) || [];
      list.push(r);
      groupedByCard.set(cid, list);
    }

    // Consulta histórico real de revisões (revlog.id em ms) para evitar conflito com AnkiDroid/Desktop
    const latestAnkiReviewTsByCard = new Map<number, number>();
    if (conflictStrategy !== "site_wins" && groupedByCard.size > 0) {
      try {
        const cardIds = Array.from(groupedByCard.keys());
        const revMap = (await call<Record<string, AnkiRevlogEntry[]>>(url, "getReviewsOfCards", { cards: cardIds })) || {};
        for (const cid of cardIds) {
          const list = revMap[String(cid)];
          if (!Array.isArray(list) || !list.length) continue;
          let maxTs = 0;
          for (const rev of list) {
            const ts = Number(rev?.id || 0);
            if (ts > maxTs) maxTs = ts;
          }
          if (maxTs > 0) latestAnkiReviewTsByCard.set(cid, maxTs);
        }
      } catch {
        // Fallback gracioso em builds antigos do AnkiConnect sem getReviewsOfCards
      }
    }

    const nativeBatch: typeof respostas = [];
    const multiDayGroups: Array<{
      cardId: number;
      entries: typeof respostas;
      srs: NonNullable<AnkiQueue["srs_state"]>[string];
      ankiAlreadyReviewed: boolean;
    }> = [];
    let skippedByAnkiConflict = 0;

    for (const [cardId, entries] of groupedByCard.entries()) {
      const srs = srsMap[String(cardId)];
      const ankiLatestTs = latestAnkiReviewTsByCard.get(cardId) || 0;
      const siteTsValues = entries.map((e) => Number(e.ts || 0)).filter((v) => v > 0);
      const siteLatestTs = siteTsValues.length ? Math.max(...siteTsValues) : 0;
      const siteDays = entries.map((e) => String(e.data || "").trim()).filter((d) => /^\d{4}-\d{2}-\d{2}$/.test(d));
      const siteEarliestDay = siteDays.length ? siteDays.reduce((a, b) => (a < b ? a : b)) : todayStudyDay;
      const siteLatestDay = siteDays.length ? siteDays.reduce((a, b) => (a > b ? a : b)) : todayStudyDay;
      const ankiLatestDay = ankiLatestTs > 0 ? getAnkiStudyDayKey(new Date(ankiLatestTs)) : "";

      let ankiWinsConflict = false;
      if (ankiLatestTs > 0 && conflictStrategy !== "site_wins") {
        if (conflictStrategy === "anki_wins") {
          // AnkiDroid/Desktop revisou no mesmo dia ou depois do início das respostas pendentes do site
          ankiWinsConflict = Boolean(ankiLatestDay && ankiLatestDay >= siteEarliestDay);
        } else {
          // last_write_wins: vence quem tiver o horário mais recente
          if (siteLatestTs > 0) {
            ankiWinsConflict = ankiLatestTs > siteLatestTs + CONFLICT_SKEW_MS;
          } else if (ankiLatestDay) {
            // Entradas legadas sem ts em ms: AnkiDroid vence se revisou em dia de estudo posterior
            ankiWinsConflict = ankiLatestDay > siteLatestDay;
          }
        }
      }

      if (ankiWinsConflict) {
        // Preserva o estado mais recente do AnkiDroid/Desktop e limpa a resposta antiga da fila
        for (const e of entries) {
          applied_answers.push({ card_id: cardId, ease: Number(e.ease || 3) });
        }
        skippedByAnkiConflict++;
        conflictsResolved++;
        continue;
      }

      // Detecta se o AnkiDroid também revisou esse card no período (mas o site é mais recente)
      const ankiAlreadyReviewed =
        ankiLatestTs > 0 && Boolean(ankiLatestDay && ankiLatestDay >= siteEarliestDay);

      const hasPastDay = entries.some((e) => Boolean(e.data && e.data < todayStudyDay));
      const isGraduatedReview =
        Boolean(srs) &&
        srs.queue === 2 &&
        typeof srs.ivl === "number" &&
        srs.ivl >= 1 &&
        typeof srs.due_date === "string" &&
        /^\d{4}-\d{2}-\d{2}$/.test(srs.due_date);

      if ((hasPastDay || ankiAlreadyReviewed) && isGraduatedReview) {
        multiDayGroups.push({ cardId, entries, srs, ankiAlreadyReviewed });
      } else {
        nativeBatch.push(...entries);
      }
    }

    if (skippedByAnkiConflict > 0) {
      logs.push(
        `Conflitos de revisão resolvidos (${conflictStrategy === "anki_wins" ? "AnkiDroid priorizado" : "ação mais recente venceu"}): ${skippedByAnkiConflict} card(s) preservados do AnkiDroid sem duplicar revisão.`
      );
    }

    if (nativeBatch.length) {
      try {
        const ansResult = await call<boolean[] | boolean | null>(url, "answerCards", {
          answers: nativeBatch.map((r) => ({ cardId: Number(r.card_id), ease: Number(r.ease || 3) })),
        });
        if (Array.isArray(ansResult)) {
          nativeBatch.forEach((r, idx) => {
            if (ansResult[idx] === true) {
              applied_answers.push({ card_id: Number(r.card_id), ease: Number(r.ease || 3) });
            } else {
              errors++;
              failures.push({
                scope: "answer",
                label: `Card #${r.card_id}`,
                card_id: Number(r.card_id),
                reason: "AnkiConnect não confirmou a resposta do card.",
              });
            }
          });
        } else if (ansResult === true) {
          for (const r of nativeBatch) applied_answers.push({ card_id: Number(r.card_id), ease: Number(r.ease || 3) });
        } else {
          errors += nativeBatch.length;
          for (const r of nativeBatch) {
            failures.push({
              scope: "answer",
              label: `Card #${r.card_id}`,
              card_id: Number(r.card_id),
              reason: "AnkiConnect recusou o lote de respostas.",
            });
          }
        }
      } catch (e) {
        errors += nativeBatch.length;
        const msg = (e as Error).message;
        for (const r of nativeBatch) {
          failures.push({
            scope: "answer",
            label: `Card #${r.card_id}`,
            card_id: Number(r.card_id),
            reason: msg,
          });
        }
        logs.push(`Falha ao aplicar respostas do dia (mantidas na fila): ${msg}`);
      }
    }

    let reconciledCards = 0;
    for (const grp of multiDayGroups) {
      const { cardId, entries, srs, ankiAlreadyReviewed } = grp;
      try {
        if (!ankiAlreadyReviewed) {
          const repEase = Math.max(1, Math.min(4, Number(srs.last_ease || entries[entries.length - 1]?.ease || 3)));
          const ansResult = await call<boolean[] | boolean | null>(url, "answerCards", {
            answers: [{ cardId, ease: repEase }],
          });
          const answeredOk = Array.isArray(ansResult) ? ansResult[0] === true : ansResult === true;
          if (!answeredOk) {
            errors += entries.length;
            failures.push({
              scope: "answer",
              label: `Card #${cardId}`,
              card_id: cardId,
              reason: "AnkiConnect não confirmou a resposta representativa multi-dia.",
            });
            continue;
          }
        }

        // Reconcilia data de vencimento exata (sem deslocar pelos dias offline nem duplicar revisão)
        const daysFromToday = Math.max(0, diffDaysBetweenStudyDayKeys(todayStudyDay, srs.due_date));
        const targetIvl = Math.max(1, Math.round(srs.ivl));
        const targetFactor = Math.max(1300, Math.min(5000, Math.round(srs.factor || 2500)));
        const dueSpec = daysFromToday === targetIvl ? `${daysFromToday}!` : String(daysFromToday);

        try {
          await call(url, "setDueDate", { cards: [cardId], days: dueSpec });
        } catch {
          // fallback para AnkiConnect mais antigo sem setDueDate
        }
        try {
          await call(url, "setEaseFactors", { cards: [cardId], easeFactors: [targetFactor] });
        } catch {
          // fallback opcional
        }
        if (daysFromToday !== targetIvl) {
          try {
            await call(url, "setSpecificValueOfCard", {
              card: cardId,
              keys: ["ivl"],
              newValues: [targetIvl],
              warning_check: true,
            });
          } catch {
            // alguns builds do AnkiConnect restringem escrita direta de ivl
          }
        }

        for (const e of entries) {
          applied_answers.push({ card_id: cardId, ease: Number(e.ease || 3) });
        }
        if (ankiAlreadyReviewed) conflictsResolved++;
        reconciledCards++;
      } catch (e) {
        errors += entries.length;
        const msg = (e as Error).message;
        failures.push({
          scope: "answer",
          label: `Card #${cardId}`,
          card_id: cardId,
          reason: msg,
        });
      }
    }

    logs.push(
      `Respostas confirmadas: ${applied_answers.length}/${respostas.length}` +
        (reconciledCards > 0 ? ` (${reconciledCards} card(s) reconciliados com vencimento exato).` : ".")
    );
  }

  const edicoes = (queue.edicoes_pendentes || []).filter((e): e is AnkiQueueEditItem => Boolean(e && (e.note_id || e.card_id)));
  let confirmedEdits = 0;

  if (edicoes.length) {
    // Conta quantas edições existem por note_id para proteger cards irmãos em notas multi-card
    const noteEditTotals = new Map<number, number>();
    const editOutcomes: Array<{
      ed: AnkiQueueEditItem;
      nid: number;
      cid: number;
      confirmed: boolean;
    }> = [];

    for (const ed of edicoes) {
      let nid = ed.note_id ? Number(ed.note_id) : 0;
      const cid = ed.card_id ? Number(ed.card_id) : 0;
      const labelBase = nid ? `Nota #${nid}` : `Card #${cid}`;

      const recordFailure = (reason: string) => {
        errors++;
        failures.push({
          scope: "edit",
          label: labelBase,
          ...(nid ? { note_id: nid } : {}),
          ...(cid ? { card_id: cid } : {}),
          reason,
        });
        logs.push(`${labelBase} falhou (mantida na fila): ${reason}`);
        if (nid) noteEditTotals.set(nid, (noteEditTotals.get(nid) || 0) + 1);
        editOutcomes.push({ ed, nid, cid, confirmed: false });
      };

      try {
        // 1. Resolução garantida de note_id quando faltar
        if (!nid && cid) {
          const cInfos = (await call<AnkiCardInfo[]>(url, "cardsInfo", { cards: [cid] })) || [];
          const found = cInfos.find((c) => c && Number(c.cardId) === cid) || cInfos[0];
          if (!found || !found.note) {
            recordFailure(`Card #${cid} não encontrado no Anki Desktop.`);
            continue;
          }
          nid = Number(found.note);
        }

        // 2. Consulta notesInfo antes de atualizar
        const noteInfos = (await call<AnkiNoteInfo[]>(url, "notesInfo", { notes: [nid] })) || [];
        const noteInfo = noteInfos.find((n) => n && Number(n.noteId) === nid) || noteInfos[0];
        if (!noteInfo || !noteInfo.noteId || !noteInfo.fields) {
          recordFailure(`Nota #${nid} não existe mais no Anki Desktop.`);
          continue;
        }

        // 3. Resolução garantida de card_id(s) quando necessário ou ausente
        let targetCardIds: number[] = [];
        if (cid) {
          targetCardIds = [cid];
        } else if (ed.new_deck !== undefined || typeof ed.suspended === "boolean") {
          const foundCards = (await call<number[]>(url, "findCards", { query: `nid:${nid}` })) || [];
          if (foundCards.length > 0) {
            targetCardIds = Array.from(new Set(foundCards.map(Number)));
          } else if (Array.isArray(noteInfo.cards) && noteInfo.cards.length > 0) {
            targetCardIds = Array.from(new Set(noteInfo.cards.map(Number)));
          }
        }

        if ((ed.new_deck !== undefined || typeof ed.suspended === "boolean") && targetCardIds.length === 0) {
          recordFailure(`Nenhum card associado à nota #${nid} encontrado no Anki Desktop.`);
          continue;
        }

        // 4. Resolução de conflito de edição de nota (Ação mais recente vence via note.mod)
        const editSiteMs = ed.ts ? Number(ed.ts) : ed.updated_at ? Number(ed.updated_at) * 1000 : 0;
        const noteModMs = typeof noteInfo.mod === "number" && noteInfo.mod > 0 ? Number(noteInfo.mod) * 1000 : 0;
        const ankiNoteWinsEdit =
          conflictStrategy !== "site_wins" &&
          noteModMs > 0 &&
          editSiteMs > 0 &&
          (conflictStrategy === "anki_wins"
            ? noteModMs >= editSiteMs - CONFLICT_SKEW_MS
            : noteModMs > editSiteMs + CONFLICT_SKEW_MS);

        const wantsFieldsUpdate = (ed.frente !== undefined || ed.verso !== undefined) && !ankiNoteWinsEdit;
        const wantsTagsUpdate = Array.isArray(ed.tags) && !ankiNoteWinsEdit;
        if (ankiNoteWinsEdit && (ed.frente !== undefined || ed.verso !== undefined || Array.isArray(ed.tags))) {
          conflictsResolved++;
          logs.push(
            `Conflito de edição resolvido (${labelBase}): versão mais recente do AnkiDroid/PC preservada.`
          );
        }

        // Atualização de campos usando nomes reais do modelo da nota
        let resolvedFrontField: string | null = null;
        let resolvedBackField: string | null = null;
        if (wantsFieldsUpdate) {
          const mapping = resolveNoteFieldMapping(noteInfo.fields);
          resolvedFrontField = mapping.frontField;
          resolvedBackField = mapping.backField;
          if (!resolvedFrontField) {
            recordFailure(`Modelo da nota #${nid} sem campo identificável para Frente.`);
            continue;
          }
          const fieldsPayload: Record<string, string> = {};
          if (ed.frente !== undefined) {
            fieldsPayload[resolvedFrontField] = ed.frente;
          }
          if (ed.verso !== undefined && resolvedBackField) {
            fieldsPayload[resolvedBackField] = ed.verso;
          }
          if (Object.keys(fieldsPayload).length > 0) {
            await call(url, "updateNoteFields", {
              note: { id: nid, fields: fieldsPayload },
            });
          }
        }

        // 5. Mudança de baralho segura (normaliza :: e chama createDeck antes de changeDeck)
        let targetDeck = "";
        if (ed.new_deck !== undefined) {
          targetDeck = normalizeDeckPath(ed.new_deck);
          if (!targetDeck) {
            recordFailure("Baralho de destino vazio após normalização.");
            continue;
          }
          await call(url, "createDeck", { deck: targetDeck });
          await call(url, "changeDeck", { cards: targetCardIds, deck: targetDeck });
        }

        // 6. Tags confiáveis via diff exato (removeTags + addTags)
        let desiredTagsNormalized: string[] | null = null;
        if (wantsTagsUpdate && Array.isArray(ed.tags)) {
          const diff = computeTagDiff(noteInfo.tags || [], ed.tags);
          desiredTagsNormalized = diff.desiredNormalized;
          if (diff.toRemove.length > 0) {
            await call(url, "removeTags", { notes: [nid], tags: diff.toRemove.join(" ") });
          }
          if (diff.toAdd.length > 0) {
            await call(url, "addTags", { notes: [nid], tags: diff.toAdd.join(" ") });
          }
        } else if (!ankiNoteWinsEdit && ed.tipo === "v4_recycle") {
          try {
            await call(url, "addTags", { notes: [nid], tags: "Reciclado_V4" });
          } catch {
            // tag decorativa opcional em reciclagem V4
          }
        }

        // 7. Suspensão / reativação real sobre todos os card_ids resolvidos
        if (typeof ed.suspended === "boolean") {
          await call(url, ed.suspended ? "suspend" : "unsuspend", { cards: targetCardIds });
        }

        // 8. Verificação pós-aplicação (Read-Back)
        if (wantsFieldsUpdate || desiredTagsNormalized !== null) {
          const readNotes = (await call<AnkiNoteInfo[]>(url, "notesInfo", { notes: [nid] })) || [];
          const readNote = readNotes.find((n) => n && Number(n.noteId) === nid) || readNotes[0];
          if (!readNote || !readNote.fields) {
            recordFailure(`Read-back de notesInfo falhou para nota #${nid}.`);
            continue;
          }
          if (ed.frente !== undefined && resolvedFrontField) {
            const actualFront = String(readNote.fields[resolvedFrontField]?.value ?? "").trim();
            if (actualFront !== String(ed.frente).trim()) {
              recordFailure(`Campo '${resolvedFrontField}' não persistiu no Anki Desktop após updateNoteFields.`);
              continue;
            }
          }
          if (ed.verso !== undefined && resolvedBackField) {
            const actualBack = String(readNote.fields[resolvedBackField]?.value ?? "").trim();
            if (actualBack !== String(ed.verso).trim()) {
              recordFailure(`Campo '${resolvedBackField}' não persistiu no Anki Desktop após updateNoteFields.`);
              continue;
            }
          }
          if (desiredTagsNormalized !== null) {
            const remainingDiff = computeTagDiff(readNote.tags || [], desiredTagsNormalized);
            if (remainingDiff.toAdd.length > 0 || remainingDiff.toRemove.length > 0) {
              recordFailure(`Tags divergiram no read-back (faltando: ${remainingDiff.toAdd.join(", ") || "-"}; sobrando: ${remainingDiff.toRemove.join(", ") || "-"}).`);
              continue;
            }
          }
        }

        if (ed.new_deck !== undefined || typeof ed.suspended === "boolean") {
          const readCards = (await call<AnkiCardInfo[]>(url, "cardsInfo", { cards: targetCardIds })) || [];
          if (readCards.length < targetCardIds.length) {
            recordFailure(`Read-back de cardsInfo retornou ${readCards.length}/${targetCardIds.length} card(s).`);
            continue;
          }
          if (ed.new_deck !== undefined) {
            const mismatchDeck = readCards.find((c) => normalizeDeckPath(c.deckName || "") !== targetDeck);
            if (mismatchDeck) {
              recordFailure(`Baralho após changeDeck permaneceu '${mismatchDeck.deckName || ""}' em vez de '${targetDeck}'.`);
              continue;
            }
          }
          if (typeof ed.suspended === "boolean") {
            let suspendedStates: boolean[] = [];
            if (readCards.every((c) => typeof c.queue === "number")) {
              suspendedStates = readCards.map((c) => c.queue === -1);
            } else {
              const areSusp = (await call<boolean[]>(url, "areSuspended", { cards: targetCardIds })) || [];
              suspendedStates = areSusp.map(Boolean);
            }
            if (suspendedStates.length !== targetCardIds.length || suspendedStates.some((s) => s !== ed.suspended)) {
              recordFailure(`Estado de suspensão não foi confirmado pelo Anki Desktop.`);
              continue;
            }
          }
        }

        // Tudo confirmado pelo Read-Back!
        confirmedEdits++;
        if (nid) noteEditTotals.set(nid, (noteEditTotals.get(nid) || 0) + 1);
        editOutcomes.push({ ed, nid, cid, confirmed: true });
      } catch (e) {
        recordFailure((e as Error).message);
      }
    }

    const failedNoteIds = new Set(editOutcomes.filter((o) => !o.confirmed && o.nid).map((o) => o.nid));
    for (const o of editOutcomes) {
      if (!o.confirmed) continue;
      if (o.ed.card_id) {
        applied_edit_card_ids.push(Number(o.ed.card_id));
      }
      if (o.ed.note_id && (!o.ed.card_id || !failedNoteIds.has(Number(o.ed.note_id)))) {
        applied_note_ids.push(Number(o.ed.note_id));
      }
    }
    logs.push(`Edições confirmadas: ${confirmedEdits}/${edicoes.length}.`);
  }

  let addedNewCount = 0;
  const novos = (queue.novos_pendentes || []).filter((c) => c && c.frente);
  if (novos.length) {
    try {
      const basicMeta = await resolveBasicModel(url, call);
      const hasCloze = novos.some((c) => isClozeCardText(c.frente));
      const clozeMeta = hasCloze ? await resolveClozeModel(url, call) : null;
      const decks = Array.from(new Set(novos.map((c) => normalizeDeckPath(c.deck || defaultDeck) || defaultDeck)));
      for (const d of decks) await call(url, "createDeck", { deck: d });
      const notes = novos.map((c) => {
        const meta = isClozeCardText(c.frente) && clozeMeta ? clozeMeta : basicMeta;
        return {
          deckName: normalizeDeckPath(c.deck || defaultDeck) || defaultDeck,
          modelName: meta.modelName,
          fields: { [meta.front]: c.frente, [meta.back]: c.verso || "" },
          options: { allowDuplicate: false, duplicateScope: "deck" },
          tags: normalizeTagList(c.tags),
        };
      });
      const ids = (await call<Array<number | null>>(url, "addNotes", { notes })) || [];
      ids.forEach((id, i) => {
        const fp = novos[i]?.fingerprint;
        if (typeof id === "number" && id > 0) {
          addedNewCount++;
          if (fp) applied_new_fingerprints.push(fp);
        } else {
          errors++;
          failures.push({
            scope: "new",
            label: `Novo card #${i + 1}`,
            reason: "AnkiConnect rejeitou adição (duplicata ou nota inválida).",
          });
        }
      });
      logs.push(`Novos cards confirmados: ${addedNewCount}/${novos.length} (não confirmados permanecem na fila).`);
    } catch (e) {
      errors += novos.length;
      const msg = (e as Error).message;
      novos.forEach((_, i) => {
        failures.push({
          scope: "new",
          label: `Novo card #${i + 1}`,
          reason: msg,
        });
      });
      logs.push(`Falha ao adicionar novos cards (mantidos na fila): ${msg}`);
    }
  }

  try {
    await call(url, "sync");
    logs.push("AnkiWeb sincronizado.");
  } catch (e) {
    logs.push(`Aviso: sync AnkiWeb não concluído (${(e as Error).message}).`);
  }

  const confirmedCount = applied_answers.length + confirmedEdits + addedNewCount;
  const failedCount = errors;
  const conflictSuffix = conflictsResolved > 0 ? ` | Conflitos resolvidos: ${conflictsResolved}` : "";
  const summaryLine = `Aplicados e confirmados: ${confirmedCount} | Falhas mantidas na fila: ${failedCount}${conflictSuffix}`;
  logs.push(summaryLine);

  return {
    ackPayload: {
      applied_answers,
      applied_note_ids,
      applied_edit_card_ids,
      applied_new_fingerprints,
    },
    logs,
    errors,
    confirmedCount,
    failedCount,
    conflictsResolved,
    summaryLine,
    failures,
  };
}

export interface SyncMissingMediaResult {
  totalMissing: number;
  repairedFromCache: number;
  uploaded: number;
  failed: number;
  cardsAgenda: number;
  cardsAcervo: number;
}

export async function syncMissingMediaFromAnki(
  ankiUrl: string,
  listMissing: () => Promise<{
    missing_files: string[];
    count: number;
    cards_agenda: number;
    cards_acervo: number;
    repaired_from_cache?: number;
  }>,
  restoreBatch: (
    files: Array<{ filename: string; base64: string }>
  ) => Promise<{ uploaded: number; cards_agenda: number; cards_acervo: number }>,
  opts?: {
    batchSize?: number;
    onProgress?: (label: string) => void;
    call?: AnkiCallFn;
  }
): Promise<SyncMissingMediaResult> {
  const call = opts?.call ?? ankiCall;
  const batchSize = Math.max(1, Math.min(20, opts?.batchSize ?? 6));
  opts?.onProgress?.("Verificando imagens locais dos cards...");
  const info = await listMissing();
  const missingFiles = Array.isArray(info.missing_files) ? info.missing_files : [];
  const repairedFromCache = Number(info.repaired_from_cache || 0);
  if (!missingFiles.length) {
    return {
      totalMissing: 0,
      repairedFromCache,
      uploaded: 0,
      failed: 0,
      cardsAgenda: 0,
      cardsAcervo: 0,
    };
  }

  const total = missingFiles.length;
  const batch: Array<{ filename: string; base64: string }> = [];
  let uploaded = 0;
  let failed = 0;
  let cardsAgenda = 0;
  let cardsAcervo = 0;

  for (let i = 0; i < total; i++) {
    const filename = missingFiles[i];
    opts?.onProgress?.(`Sincronizando imagens do Anki Desktop (${i + 1}/${total})...`);
    let b64: string | false = false;
    try {
      b64 = await call<string | false>(ankiUrl, "retrieveMediaFile", { filename }, 15000);
      if ((!b64 || typeof b64 !== "string") && filename.includes("%")) {
        try {
          const decoded = decodeURIComponent(filename);
          if (decoded && decoded !== filename) {
            b64 = await call<string | false>(ankiUrl, "retrieveMediaFile", { filename: decoded }, 15000);
          }
        } catch {
          // ignora decode inválido
        }
      }
    } catch {
      b64 = false;
    }

    if (typeof b64 === "string" && b64.length > 0) {
      batch.push({ filename, base64: b64 });
    } else {
      failed += 1;
    }

    if (batch.length >= batchSize || i === total - 1) {
      if (batch.length > 0) {
        opts?.onProgress?.(`Salvando imagens na nuvem (${i + 1}/${total})...`);
        const res = await restoreBatch(batch.splice(0, batch.length));
        uploaded += res.uploaded;
        cardsAgenda += res.cards_agenda;
        cardsAcervo += res.cards_acervo;
      }
    }
  }

  return {
    totalMissing: total,
    repairedFromCache,
    uploaded,
    failed,
    cardsAgenda,
    cardsAcervo,
  };
}

