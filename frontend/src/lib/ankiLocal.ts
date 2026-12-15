import type { AgendaCard, AnkiQueue, V4Card } from "./types";

const SAFE_ACTIONS = new Set([
  "version",
  "deckNames",
  "createDeck",
  "modelNames",
  "modelFieldNames",
  "addNotes",
  "findCards",
  "cardsInfo",
  "notesInfo",
  "updateNoteFields",
  "addTags",
  "answerCards",
  "sync",
]);

async function ankiCall<T>(
  url: string,
  action: string,
  params: Record<string, unknown> = {},
  timeoutMs = 10000
): Promise<T> {
  if (!SAFE_ACTIONS.has(action)) throw new Error(`Ação bloqueada: ${action}`);
  const target = url.replace(/\/+$/, "");
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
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
    window.clearTimeout(timer);
  }
}

async function resolveBasicModel(url: string): Promise<{ modelName: string; front: string; back: string }> {
  const models = await ankiCall<string[]>(url, "modelNames");
  const modelName =
    models.find((m) => /^b[aá]sico$/i.test(m)) ||
    models.find((m) => /^basic$/i.test(m)) ||
    models.find((m) => /b[aá]sico|basic/i.test(m)) ||
    models[0];
  if (!modelName) throw new Error("Nenhum tipo de nota encontrado no Anki.");
  let fields: string[] = [];
  try {
    fields = await ankiCall<string[]>(url, "modelFieldNames", { modelName });
  } catch {
    // fallback abaixo
  }
  if (fields.length >= 2) return { modelName, front: fields[0], back: fields[1] };
  const pt = /b[aá]sico/i.test(modelName);
  return { modelName, front: pt ? "Frente" : "Front", back: pt ? "Verso" : "Back" };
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
  await ankiCall(url, "createDeck", { deck: deckName });
  const meta = await resolveBasicModel(url);
  const notes = cards.map((c) => ({
    deckName,
    modelName: meta.modelName,
    fields: { [meta.front]: c.frente, [meta.back]: c.verso },
    options: { allowDuplicate: false, duplicateScope: "deck" },
    tags: c.tags || [],
  }));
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

type AnkiCardInfo = {
  cardId: number;
  note: number;
  deckName?: string;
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

const CARDS_INFO_BATCH_SIZE = 200;
const PER_AREA_DEFAULT_LIMIT = 150;
const PER_AREA_DUE_FETCH_CAP = 250;
const GLOBAL_DEFAULT_LIMIT = 1500;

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
  // 0: relearning/learning, 1: due reviews, 2: new/other
  if (ci.type === 3 || ci.type === 1 || ci.queue === 1 || ci.queue === 3) return 0;
  if (ci.type === 2 || ci.queue === 2) return 1;
  return 2;
}

async function fetchCardsInfoBatched(url: string, ids: number[]): Promise<AnkiCardInfo[]> {
  const all: AnkiCardInfo[] = [];
  for (let i = 0; i < ids.length; i += CARDS_INFO_BATCH_SIZE) {
    const chunk = ids.slice(i, i + CARDS_INFO_BATCH_SIZE);
    const infos = (await ankiCall<AnkiCardInfo[]>(url, "cardsInfo", { cards: chunk })) || [];
    all.push(...infos);
  }
  return all;
}

function toAgendaCard(ci: AnkiCardInfo): AgendaCard {
  const ordered = Object.values(ci.fields || {}).sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
  return {
    card_id: ci.cardId,
    note_id: ci.note,
    deck: ci.deckName || "",
    frente: ordered[0]?.value || "",
    verso: ordered[1]?.value || "",
    ...(typeof ci.type === "number" ? { type: ci.type } : {}),
    ...(typeof ci.queue === "number" ? { queue: ci.queue } : {}),
    ...(typeof ci.due === "number" ? { due: ci.due } : {}),
    ...(typeof ci.interval === "number" ? { interval: ci.interval, ivl: ci.interval } : {}),
    ...(typeof ci.factor === "number" ? { factor: ci.factor } : {}),
    ...(typeof ci.reps === "number" ? { reps: ci.reps } : {}),
    ...(typeof ci.lapses === "number" ? { lapses: ci.lapses } : {}),
    ...(typeof ci.left === "number" ? { left: ci.left } : {}),
    ...(Array.isArray(ci.nextReviews) ? { next_reviews: ci.nextReviews } : {}),
  };
}

export async function pullDueTodayFromAnki(
  url: string,
  deckName = "ALL",
  limit = GLOBAL_DEFAULT_LIMIT
): Promise<{ agenda_data: string; agenda_idx: number; cards: AgendaCard[] }> {
  const today = new Date().toISOString().slice(0, 10);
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
    return { agenda_data: today, agenda_idx: 0, cards: infos.slice(0, globalLimit).map(toAgendaCard) };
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

  // Round-robin entre áreas para garantir todas representadas dentro do teto global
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

  return { agenda_data: today, agenda_idx: 0, cards: selected.map(toAgendaCard) };
}

export async function syncQueueWithAnki(url: string, queue: AnkiQueue, defaultDeck: string) {
  const logs: string[] = [];
  let errors = 0;
  const applied_answers: Array<{ card_id: number; ease: number }> = [];
  const applied_note_ids: number[] = [];
  const applied_new_fingerprints: string[] = [];

  const ver = await ankiCall<number>(url, "version");
  logs.push(`Conectado ao AnkiConnect v${ver}.`);

  const respostas = (queue.respostas_pendentes || []).filter((r) => r && r.card_id);
  if (respostas.length) {
    try {
      const ansResult = await ankiCall<boolean[] | boolean | null>(url, "answerCards", {
        answers: respostas.map((r) => ({ cardId: Number(r.card_id), ease: Number(r.ease || 3) })),
      });
      if (Array.isArray(ansResult)) {
        respostas.forEach((r, idx) => {
          if (ansResult[idx] === true) {
            applied_answers.push({ card_id: Number(r.card_id), ease: Number(r.ease || 3) });
          } else {
            errors++;
          }
        });
      } else if (ansResult === true) {
        for (const r of respostas) applied_answers.push({ card_id: Number(r.card_id), ease: Number(r.ease || 3) });
      } else {
        errors += respostas.length;
      }
      logs.push(`Respostas confirmadas: ${applied_answers.length}/${respostas.length}.`);
    } catch (e) {
      errors += respostas.length;
      logs.push(`Falha ao aplicar respostas (mantidas na fila): ${(e as Error).message}`);
    }
  }

  const edicoes = (queue.edicoes_pendentes || []).filter((e) => e && e.note_id);
  if (edicoes.length) {
    type NoteInfo = { noteId: number; fields?: Record<string, { order?: number }> };
    const infos = (await ankiCall<NoteInfo[]>(url, "notesInfo", { notes: edicoes.map((e) => Number(e.note_id)) })) || [];
    const byId = new Map(infos.map((n) => [Number(n.noteId), n]));
    for (const ed of edicoes) {
      const nid = Number(ed.note_id);
      const info = byId.get(nid);
      const ordered = info?.fields
        ? Object.entries(info.fields)
            .sort((a, b) => (a[1].order ?? 0) - (b[1].order ?? 0))
            .map(([k]) => k)
        : [];
      if (ordered.length < 2) {
        errors++;
        logs.push(`Nota #${nid} não encontrada ou sem 2 campos (mantida na fila).`);
        continue;
      }
      try {
        await ankiCall(url, "updateNoteFields", {
          note: { id: nid, fields: { [ordered[0]]: ed.frente || "", [ordered[1]]: ed.verso || "" } },
        });
        applied_note_ids.push(nid);
      } catch (e) {
        errors++;
        logs.push(`Nota #${nid} falhou ao atualizar (mantida na fila): ${(e as Error).message}`);
      }
    }
    if (applied_note_ids.length) {
      try {
        await ankiCall(url, "addTags", { notes: applied_note_ids, tags: "Reciclado_V4" });
      } catch {
        // tag opcional
      }
    }
    logs.push(`Edições confirmadas: ${applied_note_ids.length}/${edicoes.length}.`);
  }

  const novos = (queue.novos_pendentes || []).filter((c) => c && c.frente);
  if (novos.length) {
    try {
      const meta = await resolveBasicModel(url);
      const decks = Array.from(new Set(novos.map((c) => c.deck || defaultDeck)));
      for (const d of decks) await ankiCall(url, "createDeck", { deck: d });
      const notes = novos.map((c) => ({
        deckName: c.deck || defaultDeck,
        modelName: meta.modelName,
        fields: { [meta.front]: c.frente, [meta.back]: c.verso || "" },
        options: { allowDuplicate: false, duplicateScope: "deck" },
        tags: c.tags || [],
      }));
      const ids = (await ankiCall<Array<number | null>>(url, "addNotes", { notes })) || [];
      let addedCount = 0;
      ids.forEach((id, i) => {
        const fp = novos[i]?.fingerprint;
        if (typeof id === "number" && id > 0) {
          addedCount++;
          if (fp) applied_new_fingerprints.push(fp);
        } else {
          errors++;
        }
      });
      logs.push(`Novos cards confirmados: ${addedCount}/${novos.length} (não confirmados permanecem na fila).`);
    } catch (e) {
      errors += novos.length;
      logs.push(`Falha ao adicionar novos cards (mantidos na fila): ${(e as Error).message}`);
    }
  }

  try {
    await ankiCall(url, "sync");
    logs.push("AnkiWeb sincronizado.");
  } catch (e) {
    logs.push(`Aviso: sync AnkiWeb não concluído (${(e as Error).message}).`);
  }

  return { ackPayload: { applied_answers, applied_note_ids, applied_new_fingerprints }, logs, errors };
}
