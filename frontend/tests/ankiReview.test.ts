import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  addExtraAllowance,
  addSessionLapsedKey,
  applyCardOptimizationToAgenda,
  AREA_LIMITS_KEY,
  buildFlexBatchQueueSnapshot,
  buildReviewQueue,
  cardHasImages,
  clampAreaLimit,
  computeAnkiIntervals,
  computeAreaSummaries,
  computeSessionTypeCounts,
  createDefaultRoutineConfig,
  DEFAULT_AREA_LIMIT,
  enqueueOfflineAnswer,
  enqueueOfflineCardSave,
  estimateAnswerIntervalDays,
  formatAnkiHistoryBadge,
  formatNextReviewLabel,
  getAnkiStudyDayKey,
  getCardReviewKey,
  isCardAlreadyV4,
  loadAreaLimits,
  loadCachedAgenda,
  loadExtraAllowance,
  loadFlexBatchPreoptEnabled,
  loadFutureScheduled,
  loadOfflineCardSaves,
  loadOfflineOutbox,
  loadRoutineConfig,
  loadTodayProgress,
  recordFutureScheduled,
  recordTodayAnswer,
  removeOfflineAnswerByCardId,
  removeOfflineAnswers,
  removeOfflineCardSaves,
  removeTodayAnswer,
  ROUTINE_CONFIG_KEY,
  saveAreaLimits,
  saveCachedAgenda,
  saveFlexBatchPreoptEnabled,
  sanitizeCardHtml,
  selectNextFlexBatchCandidates,
  syncStudyDayRollover,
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

    // Prioridade 2: card novo (etapas padrão [1, 10] -> Bom avança para 10 min, Fácil gradua 4 d)
    assert.deepEqual(computeAnkiIntervals({ type: 0 }), ["< 1 min", "6 min", "10 min", "4 d"]);

    // Prioridade 2: card em revisão (interval=10, ease=2.5)
    // Errei < 10 min | Difícil max(11, 12)=12 d | Bom max(11, 25)=25 d | Fácil max(26, 33)=33 d (1,1 mês)
    assert.deepEqual(computeAnkiIntervals({ type: 2, interval: 10, ease: 2.5 }), [
      "< 10 min",
      "12 d",
      "25 d",
      "1,1 mês",
    ]);

    // Revisão atrasada (overdue_days=80, ivl=1, factor=2500 -> Bom ~102d = 3,4 meses, Fácil ~263d = 8,8 meses)
    assert.deepEqual(computeAnkiIntervals({ type: 2, ivl: 1, factor: 2500, overdue_days: 80 }), [
      "< 10 min",
      "2 d",
      "3,4 meses",
      "8,8 meses",
    ]);

    // Parsing de label PT-BR do Anki com 'a' (anos)
    assert.equal(estimateAnswerIntervalDays({ type: 2, next_reviews: ["<10min", "8,5meses", "1,7a", "2,2a"] }, 3), 621);

    // Fator em permilagem (2500 -> 2.5) com intervalo longo (anos)
    assert.deepEqual(computeAnkiIntervals({ type: 2, ivl: 200, factor: 2500 }), [
      "< 10 min",
      "8 meses",
      "1,4 ano",
      "1,8 ano",
    ]);
  });

  it("computeAnkiIntervals respeita deckConfig real (novos, aprendizagem/left, reaprendizagem type=3/queue=1, revisão ivl=30d/factor=2500 e lapse.mult)", () => {
    // Card novo com passos customizados [5, 15] e graduacao 2d / facil 5d -> Bom vai para 15 min
    assert.deepEqual(
      computeAnkiIntervals(
        { type: 0 },
        { delays: [5, 15], graduating_ivl: 2, easy_ivl: 5 }
      ),
      ["< 5 min", "10 min", "15 min", "5 d"]
    );

    // Card em aprendizagem (type=1) no passo 0 de [1, 10] (left=2002): Bom avanca para 10 min
    assert.deepEqual(
      computeAnkiIntervals(
        { type: 1, left: 2002 },
        { delays: [1, 10], graduating_ivl: 1, easy_ivl: 4 }
      ),
      ["< 1 min", "6 min", "10 min", "4 d"]
    );

    // Card em aprendizagem (type=1) no ultimo passo (left=1001): Bom gradua para 1 d
    assert.deepEqual(
      computeAnkiIntervals(
        { type: 1, left: 1001 },
        { delays: [1, 10], graduating_ivl: 1, easy_ivl: 4 }
      ),
      ["< 1 min", "10 min", "1 d", "4 d"]
    );

    // Card em reaprendizagem nativa do Anki (type=3, queue=1, ivl=1, left=1) -> 10m / 15m / 1d / 2d
    assert.deepEqual(
      computeAnkiIntervals({ type: 3, queue: 1, ivl: 1, left: 1 }),
      ["< 10 min", "15 min", "1 d", "2 d"]
    );

    // Card em reaprendizagem (type=3, ivl=6) com lapse_delays=[15], left=1001 -> Fácil = 6+1 = 7 d
    assert.deepEqual(
      computeAnkiIntervals(
        { type: 3, ivl: 6, left: 1001 },
        { lapse_delays: [15], lapse_min_int: 2, easy_ivl: 4 }
      ),
      ["< 15 min", "23 min", "6 d", "7 d"]
    );

    // Card em revisao antiga (type=2, ivl=30, factor=2500):
    // lapse.mult=0 -> Errei < 10 min | Dificil 36d (1,2 mes) | Bom 75d (2,5 meses) | Facil 98d (3,3 meses)
    assert.deepEqual(
      computeAnkiIntervals({
        type: 2,
        ivl: 30,
        factor: 2500,
        deck_config: { lapse_delays: [10], lapse_mult: 0, hard_factor: 1.2, easy_bonus: 1.3, interval_modifier: 1.0 },
      }),
      ["< 10 min", "1,2 mês", "2,5 meses", "3,3 meses"]
    );

    // lapse.mult=0.2 -> Errei max(2, round(30*0.2))=6 d + passo de reaprendizagem < 10 min
    assert.deepEqual(
      computeAnkiIntervals({
        type: 2,
        ivl: 30,
        factor: 2500,
        deck_config: { lapse_delays: [10], lapse_mult: 0.2, lapse_min_int: 2, hard_factor: 1.2, easy_bonus: 1.3, interval_modifier: 1.0 },
      }),
      ["6 d · < 10 min", "1,2 mês", "2,5 meses", "3,3 meses"]
    );

    assert.equal(formatAnkiHistoryBadge({ type: 2, ivl: 21, factor: 2500 }), "Rev · ivl 21d · ease 250%");
    assert.equal(formatAnkiHistoryBadge({ type: 0, ivl: 0, reps: 0 }), "");
  });

  it("computeSessionTypeCounts separa Novos | Erros | Revisões estritamente pela área selecionada e reage a Errei/Desfazer", () => {
    const cards: AgendaCard[] = [
      { card_id: 1, deck: "GO (MEDCURSO)", frente: "GO N1", verso: "V", type: 0 },
      { card_id: 2, deck: "GO (MEDCURSO)", frente: "GO N2", verso: "V", type: 0 },
      { card_id: 3, deck: "GO (MEDCURSO)", frente: "GO L1", verso: "V", type: 3 },
      { card_id: 4, deck: "GO (MEDCURSO)", frente: "GO R1", verso: "V", type: 2 },
      { card_id: 5, deck: "GO (MEDCURSO)", frente: "GO R2", verso: "V", type: 2 },
      { card_id: 6, deck: "GO (MEDCURSO)", frente: "GO R3", verso: "V", type: 2 },
      // Outra área que nunca deve contaminar a contagem de GO (MEDCURSO)
      { card_id: 99, deck: "Cirurgia (MEDCURSO)", frente: "CIR N1", verso: "V", type: 0 },
      { card_id: 100, deck: "Cirurgia (MEDCURSO)", frente: "CIR R1", verso: "V", type: 2 },
    ];
    const routine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      by_deck: {
        "GO (MEDCURSO)": { new_limit: 1, review_limit: 3 },
        "Cirurgia (MEDCURSO)": { new_limit: 10, review_limit: 10 },
      },
    };

    const goQueue = buildReviewQueue(cards, routine, {}, "GO (MEDCURSO)");
    // GO: new_limit=1 (1 novo), review_limit=3 (3 revisões) + 1 reaprendizagem (sem limite, não consome cota) -> 5 cards
    assert.equal(goQueue.length, 5);
    assert.ok(goQueue.every((item) => item.deck === "GO (MEDCURSO)"));

    const countsBefore = computeSessionTypeCounts(goQueue, []);
    assert.deepEqual(countsBefore, {
      newRemaining: 1,
      learningRemaining: 1,
      reviewRemaining: 3,
      totalRemaining: 5,
    });

    // Simula Errei no card 4 (Revisão -> entra em sessionLapsedKeys e vai para Vermelho)
    const keyR1 = getCardReviewKey(cards[3], 3);
    const countsAfterLapse = computeSessionTypeCounts(goQueue, [keyR1]);
    assert.deepEqual(countsAfterLapse, {
      newRemaining: 1,
      learningRemaining: 2,
      reviewRemaining: 2,
      totalRemaining: 5,
    });

    // Simula Desfazer -> volta exatamente ao estado anterior
    const countsAfterUndo = computeSessionTypeCounts(goQueue, []);
    assert.deepEqual(countsAfterUndo, countsBefore);
  });

  it("applyCardOptimizationToAgenda e outbox offline preservam card otimizado após reload/Desfazer", () => {
    const storage = new MemoryStorage();
    const initial: AgendaCard[] = [
      { card_id: 10, note_id: 100, deck: "GO (MEDCURSO)", frente: "Antiga", verso: "V antiga", type: 2, ivl: 14, factor: 2500 },
    ];
    const updated = applyCardOptimizationToAgenda(initial, 0, {
      card_id: 10,
      note_id: 100,
      frente: "Frente V4 otimizada",
      verso: "Verso V4 otimizado",
      spec: { frente: { tipo: "direta", pergunta: "Frente V4 otimizada" }, modulos: [] },
    });

    assert.equal(updated[0].frente, "Frente V4 otimizada");
    assert.equal(updated[0].ivl, 14);
    assert.equal(updated[0].factor, 2500);
    assert.ok(updated[0].spec);

    saveCachedAgenda({ agenda_data: "2026-12-15", agenda_idx: 0, cards: updated }, storage);
    const reloaded = loadCachedAgenda(storage);
    assert.equal(reloaded?.cards[0].frente, "Frente V4 otimizada");

    enqueueOfflineCardSave(
      {
        index: 0,
        card_id: 10,
        note_id: 100,
        card: { frente: "Frente V4 otimizada", verso: "Verso V4 otimizado", tags: [] },
        enqueue_edit: true,
      },
      storage
    );
    const pendingSaves = loadOfflineCardSaves(storage);
    assert.equal(pendingSaves.length, 1);
    assert.equal(pendingSaves[0].note_id, 100);
    assert.equal(removeOfflineCardSaves([pendingSaves[0].id], storage).length, 0);
  });

  it("getAnkiStudyDayKey mantém dia anterior às 03:59:59 e vira às 04:00:00 (incluindo virada de mês e ano)", () => {
    // Dia comum
    assert.equal(getAnkiStudyDayKey(new Date(2026, 11, 16, 3, 59, 59)), "2026-12-15");
    assert.equal(getAnkiStudyDayKey(new Date(2026, 11, 16, 4, 0, 0)), "2026-12-16");

    // Virada de mês (fevereiro -> março, ano não-bissexto)
    assert.equal(getAnkiStudyDayKey(new Date(2026, 2, 1, 3, 59, 59)), "2026-02-28");
    assert.equal(getAnkiStudyDayKey(new Date(2026, 2, 1, 4, 0, 0)), "2026-03-01");

    // Virada de ano (31/12 -> 01/01)
    assert.equal(getAnkiStudyDayKey(new Date(2027, 0, 1, 3, 59, 59)), "2026-12-31");
    assert.equal(getAnkiStudyDayKey(new Date(2027, 0, 1, 4, 0, 0)), "2027-01-01");
  });

  it("ao virar o studyDayKey às 04:00, reinicia cotas diárias de Novos e Revisões sem perder outbox e preserva agendamento futuro", () => {
    const storage = new MemoryStorage();
    const cards: AgendaCard[] = [
      // Card 1: revisão respondida com Bom -> intervalo > 1d (deve ficar fora no dia seguinte sem descontar cota)
      { card_id: 1, deck: "Clínica Médica", frente: "Rev longa", verso: "V1", type: 2, ivl: 10, factor: 2500 },
      // Card 2: novo respondido com Bom -> graduating_ivl = 1d (vence na virada e volta disponível)
      { card_id: 2, deck: "Clínica Médica", frente: "Novo 1d", verso: "V2", type: 0 },
      // Card 3: revisão que levou Errei e não foi concluída (volta disponível como erro sem limite no dia novo)
      { card_id: 3, deck: "Clínica Médica", frente: "Erro pendente", verso: "V3", type: 2, ivl: 15 },
      // Card 4: revisão ainda não respondida
      { card_id: 4, deck: "Clínica Médica", frente: "Rev 2", verso: "V4", type: 2, ivl: 5 },
    ];
    const routine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      by_deck: { "Clínica Médica": { new_limit: 5, review_limit: 10 } },
    };

    const day1 = new Date(2026, 11, 16, 3, 50, 0); // 2026-12-15
    const r1 = syncStudyDayRollover(day1, storage);
    assert.equal(r1.studyDayKey, "2026-12-15");

    // Responde card 1 (Bom, ~25d > 1d) e card 2 (Bom, 1d <= 1d), erra card 3 e salva fila offline
    const k1 = getCardReviewKey(cards[0], 0);
    const k2 = getCardReviewKey(cards[1], 1);
    const k3 = getCardReviewKey(cards[2], 2);

    recordTodayAnswer(r1.studyDayKey, "Clínica Médica", k1, storage);
    recordFutureScheduled(
      r1.studyDayKey,
      k1,
      "Clínica Médica",
      estimateAnswerIntervalDays(cards[0], 3),
      1,
      storage
    );

    recordTodayAnswer(r1.studyDayKey, "Clínica Médica", k2, storage);
    recordFutureScheduled(
      r1.studyDayKey,
      k2,
      "Clínica Médica",
      estimateAnswerIntervalDays(cards[1], 3),
      2,
      storage
    );

    addSessionLapsedKey(r1.studyDayKey, k3, storage);
    addExtraAllowance(r1.studyDayKey, "Clínica Médica", 15, storage);
    enqueueOfflineAnswer({ card_id: 1, ease: 3, deck: "Clínica Médica", frente: "Rev longa" }, storage);
    enqueueOfflineCardSave(
      { index: 0, card_id: 1, card: { frente: "Rev longa edit", verso: "V1", tags: [] }, enqueue_edit: true },
      storage
    );

    const [sumDay1] = computeAreaSummaries(cards, routine, loadTodayProgress(r1.studyDayKey, storage).doneKeysByDeck, {}, {
      futureScheduled: loadFutureScheduled(r1.studyDayKey, storage),
      studyDayKey: r1.studyDayKey,
    });
    assert.equal(sumDay1.doneNewToday, 1);
    assert.equal(sumDay1.doneReviewToday, 1);
    assert.equal(sumDay1.doneToday, 2);

    // Virada às 04:00:00 para 2026-12-16 sem puxar nova agenda
    const day2 = new Date(2026, 11, 16, 4, 0, 0);
    const r2 = syncStudyDayRollover(day2, storage);
    assert.equal(r2.changed, true);
    assert.equal(r2.studyDayKey, "2026-12-16");
    assert.deepEqual(r2.progress.doneKeysByDeck, {});
    assert.deepEqual(r2.extraAllowance, {});

    // Fila de sincronização pendente permanece intacta
    assert.equal(loadOfflineOutbox(storage).length, 1);
    assert.equal(loadOfflineCardSaves(storage).length, 1);

    // Card 1 (> 1d) continua fora até vencer, mas não desconta cota de hoje;
    // Card 2 (1d) e Card 3 (erro carryover) + Card 4 entram normalmente com cotas zeradas!
    const [sumDay2] = computeAreaSummaries(cards, routine, r2.progress.doneKeysByDeck, r2.extraAllowance, {
      lapsedKeys: r2.lapsedState.carryoverKeys,
      learningDoneKeys: r2.progress.learningDoneKeys,
      futureScheduled: r2.futureScheduled,
      studyDayKey: r2.studyDayKey,
    });
    assert.equal(sumDay2.doneToday, 0);
    assert.equal(sumDay2.doneNewToday, 0);
    assert.equal(sumDay2.doneReviewToday, 0);
    assert.equal(sumDay2.learningCount, 1); // Card 3 virou erro carryover

    const queueDay2 = buildReviewQueue(cards, routine, r2.progress.doneKeysByDeck, "Clínica Médica", r2.extraAllowance, {
      lapsedKeys: r2.lapsedState.carryoverKeys,
      learningDoneKeys: r2.progress.learningDoneKeys,
      futureScheduled: r2.futureScheduled,
      studyDayKey: r2.studyDayKey,
    });
    assert.deepEqual(
      queueDay2.map((q) => q.card.card_id),
      [3, 4, 2]
    );
  });

  it("com 15 erros/reaprendizagem + limite de 5 Novos e 10 Revisões, todos os 15 erros entram sem corte e sobram 5 Novos e 10 Revisões", () => {
    const cards: AgendaCard[] = [
      // 15 cards de erro / aprendizagem / reaprendizagem (mix de type=1, type=3 e card com Errei)
      ...Array.from({ length: 7 }, (_, i) => ({
        card_id: 100 + i,
        deck: "Pediatria",
        frente: `Aprend ${i + 1}`,
        verso: "V",
        type: 1,
        due: i + 1,
      })),
      ...Array.from({ length: 6 }, (_, i) => ({
        card_id: 200 + i,
        deck: "Pediatria",
        frente: `Reaprend ${i + 1}`,
        verso: "V",
        type: 3,
        due: i + 1,
      })),
      // 2 cards type=2 que receberam clique em Errei (lapsedKeys)
      { card_id: 250, deck: "Pediatria", frente: "Lapsed 1", verso: "V", type: 2, due: 1 },
      { card_id: 251, deck: "Pediatria", frente: "Lapsed 2", verso: "V", type: 2, due: 2 },
      // 8 Novos (cota = 5)
      ...Array.from({ length: 8 }, (_, i) => ({
        card_id: 300 + i,
        deck: "Pediatria",
        frente: `Novo ${i + 1}`,
        verso: "V",
        type: 0,
      })),
      // 14 Revisões (cota = 10)
      ...Array.from({ length: 14 }, (_, i) => ({
        card_id: 400 + i,
        deck: "Pediatria",
        frente: `Rev ${i + 1}`,
        verso: "V",
        type: 2,
        due: i + 10,
      })),
    ];

    const lapsedKeys = [
      getCardReviewKey(cards[13], 13),
      getCardReviewKey(cards[14], 14),
    ];

    const routine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      by_deck: {
        Pediatria: { new_limit: 5, review_limit: 10 },
      },
    };

    const queue = buildReviewQueue(cards, routine, {}, "Pediatria", {}, { lapsedKeys });
    assert.equal(queue.length, 30);

    const counts = computeSessionTypeCounts(queue, lapsedKeys);
    assert.deepEqual(counts, {
      learningRemaining: 15,
      newRemaining: 5,
      reviewRemaining: 10,
      totalRemaining: 30,
    });

    // Mesmo respondendo todos os 15 erros/reaprendizagem, as cotas de 5 Novos e 10 Revisões permanecem intactas
    const storage = new MemoryStorage();
    for (const item of queue.slice(0, 15)) {
      recordTodayAnswer("2026-12-16", "Pediatria", item.reviewKey, storage, { asLearning: true });
    }
    const prog = loadTodayProgress("2026-12-16", storage);
    const [sumAfterErrors] = computeAreaSummaries(cards, routine, prog.doneKeysByDeck, {}, {
      learningDoneKeys: prog.learningDoneKeys,
    });
    assert.equal(sumAfterErrors.doneLearningToday, 15);
    assert.equal(sumAfterErrors.doneNewToday, 0);
    assert.equal(sumAfterErrors.doneReviewToday, 0);
    assert.equal(sumAfterErrors.pendingNewInGoal, 5);
    assert.equal(sumAfterErrors.pendingReviewInGoal, 10);

    const queueAfterErrors = buildReviewQueue(cards, routine, prog.doneKeysByDeck, "Pediatria", {}, {
      learningDoneKeys: prog.learningDoneKeys,
    });
    assert.deepEqual(computeSessionTypeCounts(queueAfterErrors, []), {
      learningRemaining: 0,
      newRemaining: 5,
      reviewRemaining: 10,
      totalRemaining: 15,
    });
  });

  it("ao recarregar após sync no PC com serverDoneByDeck parcial, preserva revisões feitas antes do sync sem reabrir a meta diária", () => {
    // 30 revisões disponíveis na agenda fresca pós-sync + 5 novos
    const cards: AgendaCard[] = [
      ...Array.from({ length: 30 }, (_, i) => ({
        card_id: 5000 + i,
        deck: "Cirurgia (MEDCURSO)",
        frente: `Rev pós-sync ${i + 1}`,
        verso: "V",
        type: 2,
        queue: 2,
        due: i + 1,
      })),
      ...Array.from({ length: 5 }, (_, i) => ({
        card_id: 6000 + i,
        deck: "Cirurgia (MEDCURSO)",
        frente: `Novo ${i + 1}`,
        verso: "V",
        type: 0,
        queue: 0,
      })),
    ];

    const routine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      by_deck: {
        "Cirurgia (MEDCURSO)": { new_limit: 5, review_limit: 25 },
      },
    };

    // Antes do sync: 21 revisões feitas hoje (já saíram da agenda nova e do srs_state)
    // Depois do sync: +2 revisões e +9 erros/aprendizagem feitos hoje (também saíram da agenda)
    const doneKeys = [
      ...Array.from({ length: 21 }, (_, i) => `cid:${1000 + i}`),
      "cid:2001",
      "cid:2002",
      ...Array.from({ length: 9 }, (_, i) => `cid:${3000 + i}`),
    ];
    const learningDoneKeys = Array.from({ length: 9 }, (_, i) => `cid:${3000 + i}`);

    const [summary] = computeAreaSummaries(
      cards,
      routine,
      { "Cirurgia (MEDCURSO)": doneKeys },
      {},
      {
        learningDoneKeys,
        serverDoneByDeck: {
          "Cirurgia (MEDCURSO)": { new: 0, review: 2, learning: 9, total: 11 },
        },
        studyDayKey: "2026-12-25",
      }
    );

    assert.equal(summary.doneToday, 32);
    assert.equal(summary.doneLearningToday, 9);
    assert.equal(summary.doneReviewToday, 23);
    assert.equal(summary.pendingReviewInGoal, 2); // 25 - 23 = 2 (e NÃO 23!)

    const q = buildReviewQueue(cards, routine, { "Cirurgia (MEDCURSO)": doneKeys }, "Cirurgia (MEDCURSO)", {}, {
      learningDoneKeys,
      serverDoneByDeck: {
        "Cirurgia (MEDCURSO)": { new: 0, review: 2, learning: 9, total: 11 },
      },
      studyDayKey: "2026-12-25",
    });
    assert.deepEqual(computeSessionTypeCounts(q, []), {
      learningRemaining: 0,
      newRemaining: 5,
      reviewRemaining: 2,
      totalRemaining: 7,
    });
  });

  it("outbox offline preserva lapso (ease=1) seguido de acerto (ease=3) e desfaz em ordem LIFO", () => {
    const storage = new MemoryStorage();
    enqueueOfflineAnswer({ card_id: 901, ease: 1, deck: "Clínica", frente: "Card lapso" }, storage);
    const afterPass = enqueueOfflineAnswer({ card_id: 901, ease: 3, deck: "Clínica", frente: "Card lapso" }, storage);
    assert.equal(afterPass.length, 2);
    assert.deepEqual(
      afterPass.map((x) => x.ease),
      [1, 3]
    );

    // Undo deve remover o mais recente (ease=3) e manter o lapso (ease=1)
    const undone = removeOfflineAnswerByCardId(901, storage);
    assert.equal(undone.removed?.ease, 3);
    assert.equal(undone.remaining.length, 1);
    assert.equal(undone.remaining[0].ease, 1);
  });

  it("lote sequencial Flex começa desligado (toggle ativável), persiste e exclui cards com <img>, já V4 e em voo", () => {
    const storage = new MemoryStorage();
    assert.equal(loadFlexBatchPreoptEnabled(storage), false);
    saveFlexBatchPreoptEnabled(true, storage);
    assert.equal(loadFlexBatchPreoptEnabled(storage), true);

    const queue = [
      { reviewKey: "cid:0", card: { card_id: 0, deck: "Cirurgia", frente: "Atual", verso: "Resp 0" } as AgendaCard },
      { reviewKey: "cid:1", card: { card_id: 1, deck: "Cirurgia", frente: "Texto 1", verso: "Resp 1" } as AgendaCard },
      { reviewKey: "cid:2", card: { card_id: 2, deck: "Cirurgia", frente: '<img src="a.png">Img', verso: "Resp 2" } as AgendaCard },
      {
        reviewKey: "cid:3",
        card: {
          card_id: 3,
          deck: "Cirurgia",
          frente: "Já V4",
          verso: '<div style="background:rgba(30,136,229,0.13);border-left:4px solid #1e88e5;">Ok</div>',
        } as AgendaCard,
      },
      { reviewKey: "cid:4", card: { card_id: 4, deck: "Cirurgia", frente: "Texto 4", verso: "Resp 4" } as AgendaCard },
      { reviewKey: "cid:5", card: { card_id: 5, deck: "Cirurgia", frente: "Texto 5", verso: "Resp 5" } as AgendaCard },
      { reviewKey: "cid:6", card: { card_id: 6, deck: "Cirurgia", frente: "Texto 6", verso: "Resp 6" } as AgendaCard },
    ];

    assert.equal(cardHasImages(queue[2].card), true);
    assert.equal(isCardAlreadyV4(queue[3].card), true);

    const selected = selectNextFlexBatchCandidates(queue, {
      alreadyDraftedKeys: { "cid:5": true },
      inFlightKeys: new Set(["cid:4"]),
      failedKeys: new Set(),
      maxBatchSize: 4,
    });
    // Pula cid:0 (atual), cid:2 (imagem), cid:3 (já V4), cid:4 (em voo), cid:5 (já tem rascunho)
    assert.deepEqual(
      selected.map((x) => x.reviewKey),
      ["cid:1", "cid:6"]
    );

    const snap = buildFlexBatchQueueSnapshot(queue, {
      alreadyDraftedKeys: { "cid:5": true },
      inFlightKeys: new Set(["cid:4"]),
      errorByKey: { "cid:6": "Timeout" },
      minAutoBatchSize: 2,
      targetReadyBuffer: 3,
    });
    assert.deepEqual(
      snap.items.map((it) => [it.offset, it.status]),
      [
        [1, "queued"],
        [2, "has_image"],
        [3, "already_v4"],
        [4, "running"],
        [5, "ready"],
        [6, "error"],
      ]
    );
    assert.equal(snap.readyAhead, 1);
    assert.equal(snap.runningCount, 1);
    assert.equal(snap.eligiblePending, 1);
    assert.equal(snap.errorCount, 1);
    // Não dispara lote automático enquanto há item rodando ou quando resta apenas 1 elegível
    assert.equal(snap.shouldAutoDispatch, false);

    // Sem itens em voo e com 2+ elegíveis e buffer < 3 -> dispara; com 3 prontos -> segura buffer
    const snapReadyToFire = buildFlexBatchQueueSnapshot(queue, {
      alreadyDraftedKeys: {},
      inFlightKeys: new Set(),
      errorByKey: {},
      minAutoBatchSize: 2,
      targetReadyBuffer: 3,
    });
    assert.equal(snapReadyToFire.eligiblePending, 4);
    assert.equal(snapReadyToFire.shouldAutoDispatch, true);

    const snapBufferFull = buildFlexBatchQueueSnapshot(queue, {
      alreadyDraftedKeys: { "cid:1": true, "cid:4": true, "cid:5": true },
      inFlightKeys: new Set(),
      errorByKey: {},
      minAutoBatchSize: 2,
      targetReadyBuffer: 3,
    });
    assert.equal(snapBufferFull.readyAhead, 3);
    assert.equal(snapBufferFull.shouldAutoDispatch, false);
  });
});
