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

async function ankiCall<T>(url: string, action: string, params: Record<string, unknown> = {}): Promise<T> {
  if (!SAFE_ACTIONS.has(action)) throw new Error(`Ação bloqueada: ${action}`);
  const target = url.replace(/\/+$/, "");
  const res = await fetch(target, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, version: 6, params }),
  });
  const data = (await res.json()) as { result: T; error: string | null };
  if (data.error) throw new Error(data.error);
  return data.result;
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
  fields?: Record<string, { value: string; order?: number }>;
};

const CARDS_INFO_BATCH_SIZE = 200;
const PER_AREA_DEFAULT_LIMIT = 150;
const PER_AREA_FETCH_CAP = 300;
const GLOBAL_DEFAULT_LIMIT = 1500;

function escapeAnkiQueryValue(value: string): string {
  return value.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

function getTopArea(deck: string | undefined): string {
  const raw = (deck || "").trim();
  if (!raw) return "Sem baralho";
  return raw.split("::")[0] || raw;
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
    const query = `deck:"${escapeAnkiQueryValue(deckName)}" is:due`;
    const ids = ((await ankiCall<number[]>(url, "findCards", { query })) || []).slice(0, globalLimit);
    if (!ids.length) return { agenda_data: today, agenda_idx: 0, cards: [] };
    const infos = await fetchCardsInfoBatched(url, ids);
    infos.sort((a, b) => cardPriority(a) - cardPriority(b) || (a.due ?? 0) - (b.due ?? 0));
    return { agenda_data: today, agenda_idx: 0, cards: infos.slice(0, globalLimit).map(toAgendaCard) };
  }

  let topAreas: string[] = [];
  try {
    const allDecks = (await ankiCall<string[]>(url, "deckNames")) || [];
    topAreas = Array.from(new Set(allDecks.map((d) => getTopArea(d)).filter(Boolean)));
  } catch {
    topAreas = [];
  }

  const perAreaBuckets = new Map<string, AnkiCardInfo[]>();

  if (topAreas.length > 0) {
    const perAreaCap = Math.max(PER_AREA_DEFAULT_LIMIT, Math.ceil(globalLimit / topAreas.length));
    const fetchCapPerArea = Math.max(PER_AREA_FETCH_CAP, perAreaCap);
    for (const area of topAreas) {
      const query = `deck:"${escapeAnkiQueryValue(area)}" is:due`;
      const ids = ((await ankiCall<number[]>(url, "findCards", { query })) || []).slice(0, fetchCapPerArea);
      if (!ids.length) continue;
      const infos = await fetchCardsInfoBatched(url, ids);
      infos.sort((a, b) => cardPriority(a) - cardPriority(b) || (a.due ?? 0) - (b.due ?? 0));
      perAreaBuckets.set(area, infos.slice(0, PER_AREA_DEFAULT_LIMIT));
    }
  } else {
    const ids = ((await ankiCall<number[]>(url, "findCards", { query: "is:due" })) || []).slice(0, globalLimit);
    if (!ids.length) return { agenda_data: today, agenda_idx: 0, cards: [] };
    const infos = await fetchCardsInfoBatched(url, ids);
    for (const ci of infos) {
      const area = getTopArea(ci.deckName);
      const list = perAreaBuckets.get(area) || [];
      list.push(ci);
      perAreaBuckets.set(area, list);
    }
    for (const [area, list] of perAreaBuckets.entries()) {
      list.sort((a, b) => cardPriority(a) - cardPriority(b) || (a.due ?? 0) - (b.due ?? 0));
      perAreaBuckets.set(area, list.slice(0, PER_AREA_DEFAULT_LIMIT));
    }
  }

  // Round-robin across areas so every area is represented within the global cap
  const selected: AnkiCardInfo[] = [];
  const queues = Array.from(perAreaBuckets.values()).filter((q) => q.length > 0);
  let idx = 0;
  while (selected.length < globalLimit) {
    let addedInRound = false;
    for (const q of queues) {
      if (idx < q.length && selected.length < globalLimit) {
        selected.push(q[idx]);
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
    await ankiCall(url, "answerCards", {
      answers: respostas.map((r) => ({ cardId: Number(r.card_id), ease: Number(r.ease || 3) })),
    });
    for (const r of respostas) applied_answers.push({ card_id: Number(r.card_id), ease: Number(r.ease || 3) });
    logs.push(`Respostas aplicadas: ${respostas.length}.`);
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
      await ankiCall(url, "updateNoteFields", {
        note: { id: nid, fields: { [ordered[0]]: ed.frente || "", [ordered[1]]: ed.verso || "" } },
      });
      applied_note_ids.push(nid);
    }
    if (applied_note_ids.length) {
      try {
        await ankiCall(url, "addTags", { notes: applied_note_ids, tags: "Reciclado_V4" });
      } catch {
        // tag opcional
      }
    }
    logs.push(`Edições aplicadas: ${applied_note_ids.length}/${edicoes.length}.`);
  }

  const novos = (queue.novos_pendentes || []).filter((c) => c && c.frente);
  if (novos.length) {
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
    ids.forEach((id, i) => {
      const fp = novos[i]?.fingerprint;
      if (fp && id !== undefined) applied_new_fingerprints.push(fp);
    });
    logs.push(`Novos cards processados: ${ids.filter(Boolean).length}/${novos.length} adicionados.`);
  }

  try {
    await ankiCall(url, "sync");
    logs.push("AnkiWeb sincronizado.");
  } catch (e) {
    logs.push(`Aviso: sync AnkiWeb não concluído (${(e as Error).message}).`);
  }

  return { ackPayload: { applied_answers, applied_note_ids, applied_new_fingerprints }, logs, errors };
}
