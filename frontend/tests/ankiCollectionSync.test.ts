import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it } from "node:test";

import {
  computeTagDiff,
  normalizeDeckPath,
  normalizeTagList,
  resolveNoteFieldMapping,
  syncQueueWithAnki,
  type AnkiCallFn,
  type AnkiCardInfo,
  type AnkiNoteInfo,
} from "../src/lib/ankiLocal.ts";
import {
  applyCollectionUpdatesToAgenda,
  buildReviewQueue,
  computeAreaSummaries,
  createDefaultRoutineConfig,
  isCardSuspended,
} from "../src/lib/ankiReview.ts";
import type { AgendaCard, AnkiQueue } from "../src/lib/types.ts";

describe("ankiLocal — resolução de campos, diff de tags e sync com read-back", () => {
  it("resolveNoteFieldMapping mapeia Front/Back, Frente/Verso, Cloze e modelos customizados MedCurso", () => {
    const en = resolveNoteFieldMapping({
      Front: { order: 0, value: "Q" },
      Back: { order: 1, value: "A" },
    });
    assert.deepEqual(
      { frontField: en.frontField, backField: en.backField },
      { frontField: "Front", backField: "Back" }
    );

    const pt = resolveNoteFieldMapping({
      Frente: { order: 0, value: "Q" },
      Verso: { order: 1, value: "A" },
    });
    assert.deepEqual(
      { frontField: pt.frontField, backField: pt.backField },
      { frontField: "Frente", backField: "Verso" }
    );

    // Modelo MedCurso onde order=0 é ID e order=1/2 são Frente/Verso (ou Pergunta/Comentário)
    const medcurso = resolveNoteFieldMapping({
      ID_Questao: { order: 0, value: "123" },
      Pergunta: { order: 1, value: "Caso clínico" },
      Resposta: { order: 2, value: "Conduta" },
      Referencia: { order: 3, value: "Diretriz" },
    });
    assert.deepEqual(
      { frontField: medcurso.frontField, backField: medcurso.backField },
      { frontField: "Pergunta", backField: "Resposta" }
    );

    const cloze = resolveNoteFieldMapping({
      Texto: { order: 0, value: "{{c1::Amoxicilina}}" },
      Extra: { order: 1, value: "Dose" },
    });
    assert.deepEqual(
      { frontField: cloze.frontField, backField: cloze.backField },
      { frontField: "Texto", backField: "Extra" }
    );

    const custom = resolveNoteFieldMapping({
      Enunciado_Med: { order: 0, value: "E" },
      Gabarito_Detalhado: { order: 1, value: "G" },
    });
    assert.deepEqual(
      { frontField: custom.frontField, backField: custom.backField },
      { frontField: "Enunciado_Med", backField: "Gabarito_Detalhado" }
    );
  });

  it("computeTagDiff e normalizeDeckPath normalizam espaços, removem duplicatas e calculam toAdd/toRemove exatos", () => {
    assert.equal(normalizeDeckPath(" Cirurgia :: Trauma :: Tórax "), "Cirurgia::Trauma::Tórax");
    assert.deepEqual(
      normalizeTagList(["Cardio Geral", "cardio_geral", "  SUS  SP  ", "ATLS"]),
      ["Cardio_Geral", "SUS_SP", "ATLS"]
    );

    const diff = computeTagDiff(
      ["Antiga_1", "Cardio_Geral", "Obsoleta"],
      ["Cardio Geral", "Nova Tag", "ATLS", "atls"]
    );
    assert.deepEqual(diff.toRemove, ["Antiga_1", "Obsoleta"]);
    assert.deepEqual(diff.toAdd, ["Nova_Tag", "ATLS"]);
    assert.deepEqual(diff.desiredNormalized, ["Cardio_Geral", "Nova_Tag", "ATLS"]);
  });

  it("syncQueueWithAnki resolve IDs faltantes, aplica mudanças no AnkiConnect, faz read-back e preserva falhas na fila", async () => {
    // Simulador stateful de AnkiConnect em memória
    const notesDb = new Map<number, AnkiNoteInfo>([
      [
        101,
        {
          noteId: 101,
          tags: ["Velha", "Manter"],
          cards: [1001],
          fields: {
            ID: { order: 0, value: "med-101" },
            Front: { order: 1, value: "Frente antiga 101" },
            Back: { order: 2, value: "Verso antigo 101" },
          },
        },
      ],
      [
        102,
        {
          noteId: 102,
          tags: ["Ped"],
          cards: [1002],
          fields: {
            Frente: { order: 0, value: "Frente 102" },
            Verso: { order: 1, value: "Verso 102" },
          },
        },
      ],
      [
        104,
        {
          noteId: 104,
          tags: ["GO"],
          cards: [1004],
          fields: {
            Frente: { order: 0, value: "Frente 104" },
            Verso: { order: 1, value: "Verso 104" },
          },
        },
      ],
    ]);

    const cardsDb = new Map<number, AnkiCardInfo>([
      [1001, { cardId: 1001, note: 101, deckName: "Clínica", queue: 2 }],
      [1002, { cardId: 1002, note: 102, deckName: "Pediatria", queue: 2 }],
      [1004, { cardId: 1004, note: 104, deckName: "GO", queue: 2 }],
    ]);

    const calls: Array<{ action: string; params: Record<string, unknown> }> = [];

    const mockCall: AnkiCallFn = async <T>(_url: string, action: string, params: Record<string, unknown> = {}) => {
      calls.push({ action, params });
      if (action === "version") return 6 as unknown as T;
      if (action === "sync") return null as unknown as T;
      if (action === "findCards") {
        const q = String(params.query || "");
        const m = q.match(/nid:(\d+)/);
        if (m) {
          const nid = Number(m[1]);
          const found = Array.from(cardsDb.values())
            .filter((c) => c.note === nid)
            .map((c) => c.cardId);
          return found as unknown as T;
        }
        return [] as unknown as T;
      }
      if (action === "cardsInfo") {
        const ids = (params.cards as number[]) || [];
        return ids.map((id) => cardsDb.get(id)).filter(Boolean) as unknown as T;
      }
      if (action === "notesInfo") {
        const ids = (params.notes as number[]) || [];
        return ids.map((id) => notesDb.get(id)).filter(Boolean) as unknown as T;
      }
      if (action === "updateNoteFields") {
        const note = params.note as { id: number; fields: Record<string, string> };
        // Simula falha silenciosa do Anki Desktop para nota 104 (read-back não muda)
        if (note.id === 104) {
          return null as unknown as T;
        }
        const n = notesDb.get(note.id);
        if (n && n.fields) {
          for (const [k, v] of Object.entries(note.fields)) {
            if (n.fields[k]) n.fields[k].value = v;
          }
        }
        return null as unknown as T;
      }
      if (action === "createDeck") {
        return 999 as unknown as T;
      }
      if (action === "changeDeck") {
        const ids = (params.cards as number[]) || [];
        const deck = String(params.deck || "");
        for (const id of ids) {
          const c = cardsDb.get(id);
          if (c) c.deckName = deck;
        }
        return null as unknown as T;
      }
      if (action === "removeTags") {
        const ids = (params.notes as number[]) || [];
        const rem = new Set(String(params.tags || "").split(/\s+/).filter(Boolean));
        for (const id of ids) {
          const n = notesDb.get(id);
          if (n) n.tags = (n.tags || []).filter((t) => !rem.has(t));
        }
        return null as unknown as T;
      }
      if (action === "addTags") {
        const ids = (params.notes as number[]) || [];
        const add = String(params.tags || "").split(/\s+/).filter(Boolean);
        for (const id of ids) {
          const n = notesDb.get(id);
          if (n) n.tags = Array.from(new Set([...(n.tags || []), ...add]));
        }
        return null as unknown as T;
      }
      if (action === "suspend") {
        const ids = (params.cards as number[]) || [];
        for (const id of ids) {
          const c = cardsDb.get(id);
          if (c) c.queue = -1;
        }
        return true as unknown as T;
      }
      if (action === "unsuspend") {
        const ids = (params.cards as number[]) || [];
        for (const id of ids) {
          const c = cardsDb.get(id);
          if (c) c.queue = 2;
        }
        return true as unknown as T;
      }
      throw new Error(`Unexpected action ${action}`);
    };

    const queue: AnkiQueue = {
      schema_version: 2,
      respostas_pendentes: [],
      novos_pendentes: [],
      edicoes_pendentes: [
        // 1) Sem card_id: deve resolver via findCards("nid:101"), usar campos Front/Back (não ID), mover deck, diff tags e suspender
        {
          note_id: 101,
          frente: "Frente 101 atualizada",
          verso: "Verso 101 atualizado",
          new_deck: " Cirurgia :: Trauma ",
          tags: ["Manter", "Nova Tag"],
          suspended: true,
        },
        // 2) Sem note_id: deve resolver via cardsInfo([1002]) -> note 102 e atualizar deck
        {
          card_id: 1002,
          new_deck: "Pediatria::Neo",
        },
        // 3) Nota inexistente (9999): NÃO deve quebrar o lote, deve permanecer na fila com motivo explícito
        {
          note_id: 9999,
          frente: "Fantasma",
        },
        // 4) Nota 104 onde updateNoteFields falha silenciosamente no read-back: deve permanecer na fila
        {
          note_id: 104,
          card_id: 1004,
          frente: "Frente 104 alterada",
        },
      ],
    };

    const res = await syncQueueWithAnki("http://127.0.0.1:8765", queue, "Residência Médica", { call: mockCall });

    // 2 confirmados (101 e 102) e 2 falhas (9999 e 104) mantidas na fila
    assert.equal(res.confirmedCount, 2);
    assert.equal(res.failedCount, 2);
    assert.equal(res.errors, 2);
    assert.equal(res.summaryLine, "Aplicados e confirmados: 2 | Falhas mantidas na fila: 2");
    assert.deepEqual(res.ackPayload.applied_note_ids, [101]);
    assert.deepEqual(res.ackPayload.applied_edit_card_ids, [1002]);
    assert.equal(res.failures.length, 2);
    assert.match(res.failures[0].reason, /não existe mais/i);
    assert.match(res.failures[1].reason, /não persistiu/i);

    // Verifica que nota 101 gravou em Front e Back (e não em ID!)
    const n101 = notesDb.get(101)!;
    assert.equal(n101.fields!.ID.value, "med-101");
    assert.equal(n101.fields!.Front.value, "Frente 101 atualizada");
    assert.equal(n101.fields!.Back.value, "Verso 101 atualizado");
    assert.deepEqual(n101.tags, ["Manter", "Nova_Tag"]);

    const c1001 = cardsDb.get(1001)!;
    assert.equal(c1001.deckName, "Cirurgia::Trauma");
    assert.equal(c1001.queue, -1);

    const c1002 = cardsDb.get(1002)!;
    assert.equal(c1002.deckName, "Pediatria::Neo");

    // Verifica createDeck antes de changeDeck
    const createIdx = calls.findIndex((c) => c.action === "createDeck" && c.params.deck === "Cirurgia::Trauma");
    const changeIdx = calls.findIndex((c) => c.action === "changeDeck" && c.params.deck === "Cirurgia::Trauma");
    assert.ok(createIdx >= 0 && changeIdx > createIdx);
  });
});

describe("ankiReview + UI — consistência imediata na fila e confirmação em lote", () => {
  it("suspender e mover baralho atualizam imediatamente contadores das áreas e fila de revisão preservando histórico", () => {
    const initial: AgendaCard[] = [
      { card_id: 1, note_id: 11, deck: "Clínica", frente: "C1", verso: "V1", type: 2, queue: 2, ivl: 30, factor: 2500 },
      { card_id: 2, note_id: 12, deck: "Clínica", frente: "C2", verso: "V2", type: 2, queue: 2, ivl: 15, factor: 2500 },
      { card_id: 3, note_id: 13, deck: "Cirurgia", frente: "S1", verso: "V3", type: 0, queue: 0 },
    ];
    const routine = createDefaultRoutineConfig();

    // Move card 1 para Cirurgia e suspende card 2
    const updated = applyCollectionUpdatesToAgenda(initial, [
      { card_id: 1, note_id: 11, deck: "Cirurgia", tags: ["Trauma"] },
      { card_id: 2, note_id: 12, suspended: true },
    ]);

    assert.equal(updated[0].deck, "Cirurgia");
    assert.equal(updated[0].ivl, 30);
    assert.equal(updated[0].factor, 2500);
    assert.equal(isCardSuspended(updated[1]), true);

    const summaries = computeAreaSummaries(updated, routine, {});
    assert.equal(summaries.length, 1);
    assert.equal(summaries[0].deck, "Cirurgia");
    assert.equal(summaries[0].totalAgenda, 2);

    const queue = buildReviewQueue(updated, routine, {}, "ALL");
    assert.deepEqual(
      queue.map((q) => q.card.card_id),
      [1, 3]
    );
  });

  it("AnkiCollectionBrowser exige confirmação explícita em ações em lote (> 1 card) e exibe estado de salvamento", () => {
    const rootDir = resolve(import.meta.dirname, "..");
    const browserSrc = readFileSync(resolve(rootDir, "src/components/AnkiCollectionBrowser.tsx"), "utf8");
    const ankiPageSrc = readFileSync(resolve(rootDir, "src/pages/AnkiPage.tsx"), "utf8");

    assert.match(browserSrc, /Confirmar ação em lote/);
    assert.match(browserSrc, /selectedItems\.length > 1/);
    assert.match(browserSrc, /Salvando alterações\.\.\./);
    assert.match(browserSrc, /buildBulkConfirmSummary/);
    assert.match(ankiPageSrc, /AnkiCollectionBrowser/);
    assert.match(ankiPageSrc, /syncReport\.summaryLine/);
  });
});
