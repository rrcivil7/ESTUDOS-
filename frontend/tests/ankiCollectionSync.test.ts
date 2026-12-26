import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it } from "node:test";

import {
  computeTagDiff,
  normalizeDeckPath,
  normalizeTagList,
  pullCollectionFromAnki,
  resolveNoteFieldMapping,
  sendCollectionInChunks,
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
  formatCollectionStatusBadge,
  getCardCharCounts,
  isCardSuspended,
} from "../src/lib/ankiReview.ts";
import { formatHttpErrorDetail } from "../src/lib/api.ts";
import type { AgendaCard, AnkiQueue, V4Card } from "../src/lib/types.ts";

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
    assert.match(browserSrc, /sendCollectionInChunks/);
    assert.match(browserSrc, /Ordenar coleção por/);
    assert.match(browserSrc, /F: \{charCounts\.front\} · V: \{charCounts\.back\} · Tot: \{charCounts\.total\}/);
    assert.match(ankiPageSrc, /AnkiCollectionBrowser/);
    assert.match(ankiPageSrc, /syncReport\.summaryLine/);
  });

  it("pullCollectionFromAnki usa findCards(deck:*) único, deduplica IDs em lotes de 500 e filtra placeholders", async () => {
    const calls: Array<{ action: string; params: Record<string, unknown> }> = [];
    const totalUnique = 505;
    const rawIds = [
      ...Array.from({ length: totalUnique }, (_, i) => i + 1),
      1,
      2,
      505, // duplicatas explícitas
    ];

    const mockCall: AnkiCallFn = async <T>(_url: string, action: string, params: Record<string, unknown> = {}) => {
      calls.push({ action, params });
      if (action === "findCards") {
        assert.equal(params.query, "deck:*");
        return rawIds as unknown as T;
      }
      if (action === "cardsInfo") {
        const ids = (params.cards as number[]) || [];
        return ids.map((id) => ({
          cardId: id,
          note: id + 10000,
          deckName: id % 2 === 0 ? "Clínica::Cardio" : "Cirurgia",
          type: 2,
          queue: 2,
          interval: 15,
          factor: 2500,
          lapses: id === 3 ? 4 : 0,
          fields: {
            Frente: {
              order: 0,
              value:
                id === 1
                  ? "<p>Atualize para a versão mais recente do Anki para ver</p>"
                  : id === 2
                    ? "Please update to the latest Anki version"
                    : `Pergunta #${id}`,
            },
            Verso: { order: 1, value: `Resposta #${id}` },
          },
        })) as unknown as T;
      }
      if (action === "notesInfo") {
        const nids = (params.notes as number[]) || [];
        return nids.map((nid) => ({ noteId: nid, tags: ["Med"] })) as unknown as T;
      }
      throw new Error(`Unexpected action ${action}`);
    };

    const cards = await pullCollectionFromAnki("http://127.0.0.1:8765", 50000, { call: mockCall });
    // Apenas 1 chamada findCards, nenhuma chamada deckNames, 2 lotes de cardsInfo (500 + 5)
    assert.equal(calls.filter((c) => c.action === "findCards").length, 1);
    assert.equal(calls.filter((c) => c.action === "deckNames").length, 0);
    const cardInfoBatches = calls.filter((c) => c.action === "cardsInfo").map((c) => (c.params.cards as number[]).length);
    assert.deepEqual(cardInfoBatches, [500, 5]);
    // 505 únicos menos 2 placeholders = 503 cards reais
    assert.equal(cards.length, 503);
    assert.equal(new Set(cards.map((c) => c.card_id)).size, 503);
  });

  it("sendCollectionInChunks envia em lotes de 500 com replace=true apenas no lote 0 e progresso visível", async () => {
    const cards: V4Card[] = Array.from({ length: 1002 }, (_, i) => ({
      card_id: i + 1,
      note_id: i + 5000,
      frente: `F${i + 1}`,
      verso: `V${i + 1}`,
      tags: [],
    }));
    // Inclui duplicata e placeholder que devem ser descartados antes de dividir lotes
    cards.push({ card_id: 1, note_id: 5000, frente: "Dup", verso: "Dup", tags: [] });
    cards.push({
      card_id: 9999,
      note_id: 9999,
      frente: "Atualize para a versão mais recente do Anki",
      verso: "",
      tags: [],
    });

    const sent: Array<{ chunk_index: number; total_chunks: number; replace: boolean; len: number }> = [];
    const progressLabels: string[] = [];

    const result = await sendCollectionInChunks(
      cards,
      async (payload) => {
        sent.push({
          chunk_index: payload.chunk_index,
          total_chunks: payload.total_chunks,
          replace: payload.replace,
          len: payload.cards.length,
        });
        return { ok: true, count: (payload.chunk_index + 1) * 500 > 1002 ? 1002 : (payload.chunk_index + 1) * 500 };
      },
      {
        onProgress: ({ label }) => progressLabels.push(label),
      }
    );

    assert.equal(result.totalChunks, 3);
    assert.equal(result.count, 1002);
    assert.deepEqual(sent, [
      { chunk_index: 0, total_chunks: 3, replace: true, len: 500 },
      { chunk_index: 1, total_chunks: 3, replace: false, len: 500 },
      { chunk_index: 2, total_chunks: 3, replace: false, len: 2 },
    ]);
    assert.deepEqual(progressLabels, ["Enviando lote 1/3...", "Enviando lote 2/3...", "Enviando lote 3/3..."]);
  });

  it("formatHttpErrorDetail oculta HTML bruto de 502/503/504 e retorna mensagem curta", () => {
    assert.equal(
      formatHttpErrorDetail(502, "<!DOCTYPE html><html><title>502 Bad Gateway</title></html>"),
      "O servidor reiniciou ou atingiu o limite temporário (HTTP 502). Aguarde alguns segundos e tente novamente."
    );
    assert.equal(
      formatHttpErrorDetail(503, "<html><body>Service Unavailable</body></html>"),
      "O servidor reiniciou ou atingiu o limite temporário (HTTP 503). Aguarde alguns segundos e tente novamente."
    );
    assert.equal(
      formatHttpErrorDetail(500, "<!DOCTYPE html><html>Error</html>", "<!DOCTYPE html><html>Error</html>"),
      "O servidor reiniciou ou atingiu o limite temporário (HTTP 500). Aguarde alguns segundos e tente novamente."
    );
    assert.equal(formatHttpErrorDetail(400, '{"detail":"Baralho vazio"}', "Baralho vazio"), "Baralho vazio");
  });

  it("getCardCharCounts ignora tags HTML e formatCollectionStatusBadge inclui ivl, ease e lapses", () => {
    const counts = getCardCharCounts({
      frente: '<div style="color:red"><b>ECG</b> supra</div>',
      verso: "<ul><li>IAMCSST</li></ul>",
    });
    assert.deepEqual(counts, { front: 9, back: 7, total: 16 });
    assert.equal(
      formatCollectionStatusBadge({ type: 2, ivl: 45, factor: 2500, lapses: 3 }),
      "ivl 45d · ease 250% · lapses 3"
    );
  });

  it("syncQueueWithAnki reconcilia respostas multi-dia com vencimento exato (setDueDate + setEaseFactors + ivl), faz pré/pós-sync e detecta Cloze", async () => {
    const calls: Array<{ action: string; params: Record<string, unknown> }> = [];
    const mockCall: AnkiCallFn = async <T>(_url: string, action: string, params: Record<string, unknown> = {}) => {
      calls.push({ action, params });
      if (action === "version") return 6 as unknown as T;
      if (action === "sync") return null as unknown as T;
      if (action === "answerCards") {
        const answers = (params.answers as Array<{ cardId: number; ease: number }>) || [];
        return answers.map(() => true) as unknown as T;
      }
      if (action === "setDueDate") return true as unknown as T;
      if (action === "setEaseFactors") return [true] as unknown as T;
      if (action === "setSpecificValueOfCard") return [true] as unknown as T;
      if (action === "modelNames") return ["Básico", "Omissão de Palavras"] as unknown as T;
      if (action === "modelFieldNames") {
        if (params.modelName === "Omissão de Palavras") return ["Texto", "Verso Extra"] as unknown as T;
        return ["Frente", "Verso"] as unknown as T;
      }
      if (action === "createDeck") return 1 as unknown as T;
      if (action === "addNotes") return [55501, 55502] as unknown as T;
      throw new Error(`Unexpected action ${action}`);
    };

    const queue: AnkiQueue = {
      schema_version: 2,
      respostas_pendentes: [
        // Card 2001: respondido hoje (2 cliques de aprendizagem 1m -> 10m -> 1d) -> vai nativo em answerCards
        { card_id: 2001, ease: 3, data: "2026-12-26", step_key: "new:0" },
        { card_id: 2001, ease: 3, data: "2026-12-26", step_key: "learn:1" },
        // Card 2002: respondido em vários dias anteriores (20/12 e 24/12), vence em 2027-01-05 (10 dias a partir de 26/12)
        { card_id: 2002, ease: 1, data: "2026-12-20" },
        { card_id: 2002, ease: 4, data: "2026-12-24" },
      ],
      edicoes_pendentes: [],
      novos_pendentes: [
        { frente: "Pergunta básica", verso: "Resposta", deck: "GO", fingerprint: "fp1" },
        { frente: "Tratamento de escolha: {{c1::Sulfato de Magnésio}}", verso: "Nota extra", deck: "GO", fingerprint: "fp2" },
      ],
      srs_state: {
        "2002": {
          ivl: 12,
          factor: 2450,
          reps: 6,
          lapses: 1,
          queue: 2,
          type: 2,
          due_date: "2027-01-05",
          last_date: "2026-12-24",
          last_ease: 4,
        },
      },
    };

    const res = await syncQueueWithAnki("http://127.0.0.1:8765", queue, "GO", {
      call: mockCall,
      todayStudyDay: "2026-12-26",
    });

    assert.equal(res.errors, 0);
    // Pré-sync e pós-sync executados
    assert.equal(calls.filter((c) => c.action === "sync").length, 2);
    // Todas as 4 respostas originais confirmadas no ackPayload
    assert.equal(res.ackPayload.applied_answers.length, 4);
    // Card 2001 recebeu 2 answerCards nativos (1m->10m->1d)
    const answerCalls = calls.filter((c) => c.action === "answerCards");
    assert.equal(answerCalls.length, 2);
    assert.deepEqual(answerCalls[0].params.answers, [
      { cardId: 2001, ease: 3 },
      { cardId: 2001, ease: 3 },
    ]);
    // Card 2002 recebeu 1 answerCards representativo + setDueDate("10") + setEaseFactors([2450]) + ivl=12
    assert.deepEqual(answerCalls[1].params.answers, [{ cardId: 2002, ease: 4 }]);
    const dueCall = calls.find((c) => c.action === "setDueDate");
    assert.deepEqual(dueCall?.params, { cards: [2002], days: "10" });
    const easeCall = calls.find((c) => c.action === "setEaseFactors");
    assert.deepEqual(easeCall?.params, { cards: [2002], easeFactors: [2450] });
    const ivlCall = calls.find((c) => c.action === "setSpecificValueOfCard");
    assert.deepEqual(ivlCall?.params, { card: 2002, keys: ["ivl"], newValues: [12], warning_check: true });

    // Cloze auto-detectado no segundo card novo
    const addCall = calls.find((c) => c.action === "addNotes");
    const addedNotes = (addCall?.params.notes as Array<{ modelName: string; fields: Record<string, string> }>) || [];
    assert.equal(addedNotes[0].modelName, "Básico");
    assert.equal(addedNotes[1].modelName, "Omissão de Palavras");
    assert.equal(addedNotes[1].fields.Texto, "Tratamento de escolha: {{c1::Sulfato de Magnésio}}");
  });

  it("syncQueueWithAnki resolve conflitos Site x AnkiDroid pela ação mais recente (sem duplicar revisões nem sobrescrever edições mais novas)", async () => {
    const calls: Array<{ action: string; params: Record<string, unknown> }> = [];
    const tsDec22 = Date.parse("2026-12-22T12:00:00Z");
    const tsDec23 = Date.parse("2026-12-23T15:00:00Z");
    const tsDec24 = Date.parse("2026-12-24T15:00:00Z");
    const tsDec25Morning = Date.parse("2026-12-25T10:00:00Z");
    const tsDec25Evening = Date.parse("2026-12-25T18:00:00Z");

    const mockCall: AnkiCallFn = async <T>(_url: string, action: string, params: Record<string, unknown> = {}) => {
      calls.push({ action, params });
      if (action === "version") return 6 as unknown as T;
      if (action === "sync") return null as unknown as T;
      if (action === "getReviewsOfCards") {
        return {
          // 3001: AnkiDroid revisou DEPOIS do site (24/12 > 22/12) -> AnkiDroid vence
          "3001": [{ id: tsDec24, ease: 3, ivl: 8, factor: 2500 }],
          // 3002: AnkiDroid revisou no MESMO dia mais cedo (25/12 10h < 25/12 18h) -> Site vence e reconcilia SEM answerCards duplicado
          "3002": [{ id: tsDec25Morning, ease: 3, ivl: 4, factor: 2500 }],
          // 3003: entrada legada sem ts (21/12) vs AnkiDroid em 23/12 -> AnkiDroid vence
          "3003": [{ id: tsDec23, ease: 2, ivl: 2, factor: 2350 }],
          // 3004: AnkiDroid revisou em 23/12 e Site revisou novamente em 25/12 -> Site aplica 1 resposta + reconcilia vencimento exato
          "3004": [{ id: tsDec23, ease: 3, ivl: 5, factor: 2500 }],
        } as unknown as T;
      }
      if (action === "answerCards") {
        const answers = (params.answers as Array<{ cardId: number }>) || [];
        return answers.map(() => true) as unknown as T;
      }
      if (action === "setDueDate") return true as unknown as T;
      if (action === "setEaseFactors") return [true] as unknown as T;
      if (action === "setSpecificValueOfCard") return [true] as unknown as T;
      if (action === "notesInfo") {
        return [
          {
            noteId: 9001,
            mod: Math.floor(tsDec24 / 1000), // editado no AnkiDroid em 24/12 (> 22/12 do site)
            tags: ["AnkiDroidTag"],
            fields: {
              Frente: { value: "Versão mais recente do AnkiDroid", order: 0 },
              Verso: { value: "Verso AnkiDroid", order: 1 },
            },
          },
        ] as unknown as T;
      }
      throw new Error(`Unexpected action ${action}`);
    };

    const queue: AnkiQueue = {
      schema_version: 2,
      respostas_pendentes: [
        { card_id: 3001, ease: 1, data: "2026-12-22", ts: tsDec22 },
        { card_id: 3002, ease: 4, data: "2026-12-25", ts: tsDec25Evening },
        { card_id: 3003, ease: 3, data: "2026-12-21" },
        { card_id: 3004, ease: 3, data: "2026-12-25", ts: tsDec25Evening },
      ],
      edicoes_pendentes: [
        {
          note_id: 9001,
          frente: "Versão antiga do site",
          verso: "Verso antigo do site",
          tags: ["SiteTag"],
          ts: tsDec22,
        },
      ],
      novos_pendentes: [],
      srs_state: {
        "3001": { ivl: 1, factor: 2300, reps: 4, lapses: 1, queue: 2, type: 2, due_date: "2026-12-23", last_date: "2026-12-22", last_ease: 1 },
        "3002": { ivl: 10, factor: 2650, reps: 5, lapses: 0, queue: 2, type: 2, due_date: "2027-01-04", last_date: "2026-12-25", last_ease: 4 },
        "3003": { ivl: 6, factor: 2500, reps: 3, lapses: 0, queue: 2, type: 2, due_date: "2026-12-27", last_date: "2026-12-21", last_ease: 3 },
        "3004": { ivl: 13, factor: 2500, reps: 6, lapses: 0, queue: 2, type: 2, due_date: "2027-01-07", last_date: "2026-12-25", last_ease: 3 },
      },
    };

    const res = await syncQueueWithAnki("http://127.0.0.1:8765", queue, "GO", {
      call: mockCall,
      todayStudyDay: "2026-12-26",
      conflictStrategy: "last_write_wins",
    });

    assert.equal(res.errors, 0);
    // 4 conflitos diretos resolvidos: 3001 (AnkiDroid venceu), 3002 (mesmo dia: Site venceu sem duplicar), 3003 (legado), 9001 (edição AnkiDroid venceu)
    assert.equal(res.conflictsResolved, 4);
    // Apenas o 3004 (revisão em dia diferente) chamou answerCards; 3001, 3002 e 3003 NÃO duplicaram revisão
    const answerCalls = calls.filter((c) => c.action === "answerCards");
    assert.equal(answerCalls.length, 1);
    assert.deepEqual(answerCalls[0].params.answers, [{ cardId: 3004, ease: 3 }]);
    // Nenhuma edição antiga sobrescreveu a nota 9001 mais recente do AnkiDroid
    assert.equal(calls.filter((c) => c.action === "updateNoteFields").length, 0);
    assert.equal(calls.filter((c) => c.action === "addTags").length, 0);
    // 3002 e 3004 tiveram vencimento/ease/ivl reconciliados com exatidão
    const dueCalls = calls.filter((c) => c.action === "setDueDate");
    assert.equal(dueCalls.length, 2);
    assert.deepEqual(dueCalls[0].params, { cards: [3002], days: "9" });
    assert.deepEqual(dueCalls[1].params, { cards: [3004], days: "12" });
    // Todas as entradas foram limpas da fila via ackPayload
    assert.equal(res.ackPayload.applied_answers.length, 4);
    assert.deepEqual(res.ackPayload.applied_note_ids, [9001]);
  });
});
