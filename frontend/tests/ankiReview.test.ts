import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  addExtraAllowance,
  AREA_LIMITS_KEY,
  buildReviewQueue,
  clampAreaLimit,
  computeAnkiIntervals,
  computeAreaSummaries,
  createDefaultRoutineConfig,
  DEFAULT_AREA_LIMIT,
  enqueueOfflineAnswer,
  formatNextReviewLabel,
  getCardReviewKey,
  loadAreaLimits,
  loadCachedAgenda,
  loadExtraAllowance,
  loadOfflineOutbox,
  loadRoutineConfig,
  loadTodayProgress,
  recordTodayAnswer,
  removeOfflineAnswerByCardId,
  removeOfflineAnswers,
  removeTodayAnswer,
  ROUTINE_CONFIG_KEY,
  saveAreaLimits,
  saveCachedAgenda,
  sanitizeCardHtml,
  TODAY_PROGRESS_KEY,
  type StorageLike,
} from "../src/lib/ankiReview.ts";
import type { AgendaCard, AnkiRoutineConfig } from "../src/lib/types.ts";

class MemoryStorage implements StorageLike {
  private map = new Map<string, string>();
  getItem(key: string): string | null {
    return this.map.has(key) ? this.map.get(key)! : null;
  }
  setItem(key: string, value: string): void {
    this.map.set(key, value);
  }
  removeItem(key: string): void {
    this.map.delete(key);
  }
}

function makeSampleCards(): AgendaCard[] {
  return [
    { card_id: 1, deck: "Clínica Médica (MEDCURSO)", frente: "CM 1", verso: "R1", type: 2 },
    { card_id: 2, deck: "Clínica Médica (MEDCURSO)", frente: "CM 2", verso: "R2", type: 0 },
    { card_id: 3, deck: "Clínica Médica (MEDCURSO)", frente: "CM 3", verso: "R3", type: 2 },
    { card_id: 4, deck: "Cirurgia (MEDCURSO)", frente: "CIR 1", verso: "R4", type: 0 },
    { card_id: 5, deck: "Cirurgia (MEDCURSO)", frente: "CIR 2", verso: "R5", type: 2 },
    { card_id: 6, deck: "", frente: "Sem deck", verso: "R6" },
  ];
}

describe("ankiReview — áreas, limites diários e fila", () => {
  it("agrupa por área, contabiliza tipos e respeita limite configurado", () => {
    const cards = makeSampleCards();
    const limits = { "Clínica Médica (MEDCURSO)": 2, "Cirurgia (MEDCURSO)": 1 };
    const summaries = computeAreaSummaries(cards, limits, {}, {});

    assert.equal(summaries.length, 3);
    const cm = summaries.find((s) => s.deck === "Clínica Médica (MEDCURSO)")!;
    assert.equal(cm.totalAgenda, 3);
    assert.equal(cm.reviewCount, 2);
    assert.equal(cm.newCount, 1);
    assert.equal(cm.dailyLimit, 2);
    assert.equal(cm.pendingTotal, 3);
    assert.equal(cm.pendingInGoal, 2);
    assert.equal(cm.goalReached, false);

    const sem = summaries.find((s) => s.deck === "Sem baralho")!;
    assert.equal(sem.dailyLimit, DEFAULT_AREA_LIMIT);
    assert.equal(sem.pendingInGoal, 1);
  });

  it("buildReviewQueue aplica rigorosamente o limite por área e permite 'Estudar mais'", () => {
    const cards = makeSampleCards();
    const limits = { "Clínica Médica (MEDCURSO)": 2, "Cirurgia (MEDCURSO)": 1, "Sem baralho": 0 };

    const qAll = buildReviewQueue(cards, limits, {}, "ALL", {});
    assert.deepEqual(
      qAll.map((i) => i.card.card_id),
      [1, 2, 4]
    );

    const qCm = buildReviewQueue(cards, limits, {}, "Clínica Médica (MEDCURSO)", {});
    assert.deepEqual(
      qCm.map((i) => i.card.card_id),
      [1, 2]
    );

    // Simula responder os 2 primeiros cards de Clínica Médica
    const storage = new MemoryStorage();
    recordTodayAnswer("2026-12-15", "Clínica Médica (MEDCURSO)", getCardReviewKey(cards[0], 0), storage);
    const prog = recordTodayAnswer("2026-12-15", "Clínica Médica (MEDCURSO)", getCardReviewKey(cards[1], 1), storage);

    const qAfterGoal = buildReviewQueue(cards, limits, prog.doneKeysByDeck, "Clínica Médica (MEDCURSO)", {});
    assert.equal(qAfterGoal.length, 0);

    // Usuário clica "+ Estudar mais cards desta área"
    const extra = addExtraAllowance("2026-12-15", "Clínica Médica (MEDCURSO)", 10, storage);
    const qExtra = buildReviewQueue(cards, limits, prog.doneKeysByDeck, "Clínica Médica (MEDCURSO)", extra);
    assert.deepEqual(
      qExtra.map((i) => i.card.card_id),
      [3]
    );
  });

  it("reseta progresso e bônus quando muda o dia e resiste a JSON corrompido", () => {
    const storage = new MemoryStorage();
    storage.setItem(AREA_LIMITS_KEY, "{corrupt json");
    storage.setItem(TODAY_PROGRESS_KEY, "not-json");

    assert.deepEqual(loadAreaLimits(storage), {});
    assert.deepEqual(loadTodayProgress("2026-12-15", storage).doneKeysByDeck, {});

    saveAreaLimits({ "GO (MEDCURSO)": 999, "TESTE": -5 }, storage);
    assert.deepEqual(loadAreaLimits(storage), { "GO (MEDCURSO)": 500, "TESTE": 0 });
    assert.equal(clampAreaLimit("abc", 30), 30);

    recordTodayAnswer("2026-12-15", "GO (MEDCURSO)", "cid:10", storage);
    addExtraAllowance("2026-12-15", "GO (MEDCURSO)", 15, storage);
    assert.equal(loadTodayProgress("2026-12-15", storage).doneKeysByDeck["GO (MEDCURSO)"].length, 1);
    assert.equal(loadTodayProgress("2026-12-16", storage).doneKeysByDeck["GO (MEDCURSO)"], undefined);
    assert.deepEqual(loadExtraAllowance("2026-12-16", storage), {});
  });

  it("gerencia outbox offline sem duplicar card_id e persiste agenda em cache", () => {
    const storage = new MemoryStorage();
    enqueueOfflineAnswer({ card_id: 77, ease: 2, deck: "Pediatria", frente: "Pergunta" }, storage);
    const second = enqueueOfflineAnswer({ card_id: 77, ease: 3, deck: "Pediatria", frente: "Pergunta" }, storage);
    assert.equal(second.length, 1);
    assert.equal(second[0].ease, 3);

    enqueueOfflineAnswer({ card_id: 88, ease: 4, deck: "GO", frente: "Outra" }, storage);
    const all = loadOfflineOutbox(storage);
    assert.equal(all.length, 2);

    const remaining = removeOfflineAnswers([all[0].id], storage);
    assert.equal(remaining.length, 1);
    assert.equal(remaining[0].card_id, 88);

    saveCachedAgenda({ agenda_data: "2026-12-15", agenda_idx: 0, cards: makeSampleCards() }, storage);
    const cached = loadCachedAgenda(storage);
    assert.equal(cached?.cards.length, 6);
  });

  it("sanitiza HTML malicioso/quebrado de cards e limpa marcadores de intervalo Anki", () => {
    const dirty = '<div onclick="alert(1)"><b>Texto</b><script>evil()</script><iframe src="x"></iframe><a href="javascript:xss()">link</a></div>';
    const clean = sanitizeCardHtml(dirty);
    assert.ok(!clean.includes("<script"));
    assert.ok(!clean.includes("<iframe"));
    assert.ok(!clean.includes("onclick="));
    assert.ok(!clean.includes("javascript:"));
    assert.ok(clean.includes("<b>Texto</b>"));

    assert.equal(formatNextReviewLabel("<\u206810\u2069min(s)"), "<10min");
    assert.equal(formatNextReviewLabel("\u20688,5\u2069mês(es)"), "8,5meses");
  });

  it("separa limites de Novos vs Revisões por área e migra formato antigo automaticamente", () => {
    const storage = new MemoryStorage();
    saveAreaLimits({ "Clínica Médica (MEDCURSO)": 20, "Cirurgia (MEDCURSO)": 0 }, storage);

    const migrated = loadRoutineConfig(storage);
    assert.equal(migrated.by_deck["Clínica Médica (MEDCURSO)"].new_limit, 6);
    assert.equal(migrated.by_deck["Clínica Médica (MEDCURSO)"].review_limit, 14);
    assert.deepEqual(migrated.by_deck["Cirurgia (MEDCURSO)"], { new_limit: 0, review_limit: 0 });
    assert.ok(storage.getItem(ROUTINE_CONFIG_KEY));

    const cards: AgendaCard[] = [
      { card_id: 1, deck: "Pediatria", frente: "N1", verso: "V1", type: 0 },
      { card_id: 2, deck: "Pediatria", frente: "N2", verso: "V2", type: 0 },
      { card_id: 3, deck: "Pediatria", frente: "R1", verso: "V3", type: 2 },
      { card_id: 4, deck: "Pediatria", frente: "R2", verso: "V4", type: 2 },
      { card_id: 5, deck: "Pediatria", frente: "R3", verso: "V5", type: 2 },
    ];
    const routine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      by_deck: { Pediatria: { new_limit: 1, review_limit: 2 } },
    };
    const [ped] = computeAreaSummaries(cards, routine, {}, {});
    assert.equal(ped.newLimit, 1);
    assert.equal(ped.reviewLimit, 2);
    assert.equal(ped.pendingNewInGoal, 1);
    assert.equal(ped.pendingReviewInGoal, 2);
    assert.equal(ped.pendingInGoal, 3);
  });

  it("ordena a fila nos 3 modos (reviews_first, new_first, interleaved) e respeita due_first", () => {
    const cards: AgendaCard[] = [
      { card_id: 10, deck: "GO", frente: "N1", verso: "V", type: 0 },
      { card_id: 11, deck: "GO", frente: "R2", verso: "V", type: 2, due: 20 },
      { card_id: 12, deck: "GO", frente: "R1", verso: "V", type: 2, due: 5 },
      { card_id: 13, deck: "GO", frente: "N2", verso: "V", type: 0 },
      { card_id: 14, deck: "GO", frente: "L1", verso: "V", type: 1, due: 100 },
    ];
    const base: AnkiRoutineConfig = {
      global_default: { new_limit: 10, review_limit: null },
      by_deck: {},
      order_mode: "reviews_first",
      review_order: "due_first",
    };

    const qRev = buildReviewQueue(cards, base, {}, "GO");
    assert.deepEqual(
      qRev.map((x) => x.card.card_id),
      [14, 12, 11, 10, 13]
    );

    const qNew = buildReviewQueue(cards, { ...base, order_mode: "new_first" }, {}, "GO");
    assert.deepEqual(
      qNew.map((x) => x.card.card_id),
      [10, 13, 14, 12, 11]
    );

    const qInter = buildReviewQueue(cards, { ...base, order_mode: "interleaved" }, {}, "GO");
    const idsInter = qInter.map((x) => x.card.card_id);
    assert.equal(idsInter.length, 5);
    // Novos (10, 13) e revisões (14, 12, 11) intercalados sem perder nem duplicar
    assert.deepEqual([...idsInter].sort(), [10, 11, 12, 13, 14]);
    assert.ok(idsInter.indexOf(10) < idsInter.indexOf(11));
  });

  it("desfaz resposta revertendo progresso diário, contadores por tipo e outbox offline sem duplicação", () => {
    const storage = new MemoryStorage();
    const cards: AgendaCard[] = [
      { card_id: 50, deck: "Preventiva", frente: "N1", verso: "V1", type: 0 },
      { card_id: 51, deck: "Preventiva", frente: "R1", verso: "V2", type: 2 },
    ];
    const routine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      order_mode: "new_first",
    };

    const rk = getCardReviewKey(cards[0], 0);
    const prog1 = recordTodayAnswer("2026-12-15", "Preventiva", rk, storage);
    enqueueOfflineAnswer({ card_id: 50, ease: 3, deck: "Preventiva", frente: "N1" }, storage);

    let [sum] = computeAreaSummaries(cards, routine, prog1.doneKeysByDeck, {});
    assert.equal(sum.doneNewToday, 1);
    assert.equal(sum.doneReviewToday, 0);
    assert.equal(loadOfflineOutbox(storage).length, 1);

    // Desfaz a resposta do card 50
    const progAfterUndo = removeTodayAnswer("2026-12-15", "Preventiva", rk, storage);
    const { removed, remaining } = removeOfflineAnswerByCardId(50, storage);
    assert.equal(removed?.card_id, 50);
    assert.equal(remaining.length, 0);

    [sum] = computeAreaSummaries(cards, routine, progAfterUndo.doneKeysByDeck, {});
    assert.equal(sum.doneNewToday, 0);
    assert.equal(sum.doneToday, 0);

    const queueAfterUndo = buildReviewQueue(cards, routine, progAfterUndo.doneKeysByDeck, "Preventiva");
    assert.deepEqual(
      queueAfterUndo.map((x) => x.card.card_id),
      [50, 51]
    );
  });

  it("computeAnkiIntervals prioriza next_reviews e faz fallback SM-2 fiel para novos e em revisão", () => {
    // Prioridade 1: next_reviews fornecido
    const withReal = computeAnkiIntervals({
      type: 2,
      next_reviews: ["<\u206810\u2069min(s)", "2 dia(s)", "1,4 mês(es)", "1,2 ano"],
    });
    assert.deepEqual(withReal, ["<10min", "2 d", "1,4 meses", "1,2 ano"]);

    // Prioridade 2: card novo
    assert.deepEqual(computeAnkiIntervals({ type: 0 }), ["< 1 min", "6 min", "1 d", "4 d"]);

    // Prioridade 2: card em revisão (interval=10, ease=2.5)
    // Errei < 10 min | Difícil max(11, 12)=12 d | Bom max(11, 25)=25 d | Fácil max(26, 33)=33 d (1,1 mês)
    assert.deepEqual(computeAnkiIntervals({ type: 2, interval: 10, ease: 2.5 }), [
      "< 10 min",
      "12 d",
      "25 d",
      "1,1 mês",
    ]);

    // Fator em permilagem (2500 -> 2.5) com intervalo longo (anos)
    assert.deepEqual(computeAnkiIntervals({ type: 2, ivl: 200, factor: 2500 }), [
      "< 10 min",
      "8 meses",
      "1,4 ano",
      "1,8 ano",
    ]);
  });
});
