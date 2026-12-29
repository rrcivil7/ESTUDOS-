import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  analyzeAnkiBacklog,
  buildCatchUpCalendarMonth,
  buildCatchUpPlan,
  buildCatchUpQuickPresets,
  createDefaultCatchUpConfig,
  estimateCardRetrievability,
  loadCatchUpLog,
  parseYearMonthFromDayKey,
  prepareCatchUpForSave,
  recordCatchUpReviewOutcome,
  sanitizeCatchUpConfig,
  shiftCalendarMonth,
  sortCatchUpReviewItems,
  syncCatchUpDailySnapshot,
  undoCatchUpReviewOutcome,
} from "../src/lib/ankiCatchUp.ts";
import {
  buildReviewQueue,
  computeAreaSummaries,
  createDefaultRoutineConfig,
  getCardReviewKey,
  loadRoutineConfig,
  saveRoutineConfig,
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

function makeBacklogCards(): AgendaCard[] {
  const cards: AgendaCard[] = [];
  // 20 revisões Clínica Médica com variados níveis de atraso/intervalo
  for (let i = 0; i < 20; i++) {
    cards.push({
      card_id: 100 + i,
      deck: "Clínica Médica",
      frente: `CM Rev ${i}`,
      verso: `V ${i}`,
      type: 2,
      queue: 2,
      due: 500 - i * 2,
      overdue_days: i * 2, // 0, 2, 4, ..., 38
      ivl: i % 3 === 0 ? 30 : i % 3 === 1 ? 7 : 3,
      factor: i % 4 === 0 ? 1900 : 2500,
      lapses: i % 5 === 0 ? 4 : 0,
    });
  }
  // 10 revisões Cirurgia
  for (let i = 0; i < 10; i++) {
    cards.push({
      card_id: 200 + i,
      deck: "Cirurgia",
      frente: `CIR Rev ${i}`,
      verso: `V ${i}`,
      type: 2,
      queue: 2,
      due: 500 - (i + 1) * 3,
      overdue_days: (i + 1) * 3, // 3..30
      ivl: 10,
      factor: 2500,
      lapses: 1,
    });
  }
  // 5 novos Clínica + 5 novos Cirurgia
  for (let i = 0; i < 5; i++) {
    cards.push({
      card_id: 300 + i,
      deck: "Clínica Médica",
      frente: `CM Novo ${i}`,
      verso: `VN ${i}`,
      type: 0,
      queue: 0,
    });
    cards.push({
      card_id: 350 + i,
      deck: "Cirurgia",
      frente: `CIR Novo ${i}`,
      verso: `VN ${i}`,
      type: 0,
      queue: 0,
    });
  }
  // 2 cards em reaprendizagem/erros (devem entrar sem corte!)
  cards.push(
    {
      card_id: 400,
      deck: "Clínica Médica",
      frente: "Erro 1",
      verso: "VE 1",
      type: 3,
      queue: 1,
    },
    {
      card_id: 401,
      deck: "Cirurgia",
      frente: "Erro 2",
      verso: "VE 2",
      type: 1,
      queue: 1,
    }
  );
  // 1 card suspenso (deve ser ignorado)
  cards.push({
    card_id: 999,
    deck: "Clínica Médica",
    frente: "Suspenso",
    verso: "VS",
    type: 2,
    queue: -1,
    suspended: true,
    overdue_days: 90,
  });
  return cards;
}

describe("ankiCatchUp — diagnóstico, estratégias e simulação multi-dia", () => {
  it("diagnostica corretamente faixas de atraso, retrievability e fallback por due", () => {
    const cards = makeBacklogCards();
    const diag = analyzeAnkiBacklog(cards, {}, 20, { studyDayKey: "2026-12-28" });

    assert.equal(diag.totalPendingReviews, 30);
    assert.equal(diag.pendingLearning, 2);
    assert.equal(diag.pendingNew, 10);
    assert.equal(diag.dueTodayReviews, 1); // i=0 de CM
    assert.equal(diag.overdueReviews, 29);
    assert.equal(
      diag.buckets.dueToday +
        diag.buckets.mild +
        diag.buckets.moderate +
        diag.buckets.high +
        diag.buckets.critical,
      30
    );
    assert.equal(diag.maxOverdueDays, 38);
    assert.ok(diag.avgRetrievabilityPct > 30 && diag.avgRetrievabilityPct < 95);
    assert.equal(diag.decks.length, 2);

    // Fallback por `due` quando `overdue_days` não foi preenchido
    const noOverdueFieldCards: AgendaCard[] = [
      { card_id: 1, deck: "GO", frente: "A", verso: "B", type: 2, queue: 2, due: 100, ivl: 10 },
      { card_id: 2, deck: "GO", frente: "C", verso: "D", type: 2, queue: 2, due: 85, ivl: 10 },
    ];
    const diagFallback = analyzeAnkiBacklog(noOverdueFieldCards, {}, 20, { studyDayKey: "2026-12-28" });
    assert.equal(diagFallback.dueTodayReviews, 1);
    assert.equal(diagFallback.overdueReviews, 1);
    assert.equal(diagFallback.maxOverdueDays, 15);
    assert.equal(diagFallback.buckets.high, 1);

    // Curva de retrievability: card maduro levemente atrasado > card jovem muito atrasado
    const rMature = estimateCardRetrievability({ ivl: 30, factor: 2500, lapses: 0 }, 5);
    const rYoung = estimateCardRetrievability({ ivl: 3, factor: 2000, lapses: 4 }, 15);
    assert.ok(rMature > rYoung + 0.3);
  });

  it("ordena cards corretamente nas 7 estratégias de ataque", () => {
    const sample = [
      // Em dia (0d)
      { card: { card_id: 1, deck: "CM", frente: "F1", verso: "V", type: 2, ivl: 10, overdue_days: 0, factor: 2500, lapses: 0 }, origIdx: 0, deck: "CM", reviewKey: "cid:1" },
      // Maduro levemente atrasado (5d sobre ivl 60d -> R altíssimo)
      { card: { card_id: 2, deck: "CM", frente: "F2", verso: "V", type: 2, ivl: 60, overdue_days: 5, factor: 2600, lapses: 0 }, origIdx: 1, deck: "CM", reviewKey: "cid:2" },
      // Jovem moderadamente atrasado (8d sobre ivl 2d -> atraso relativo 4.0)
      { card: { card_id: 3, deck: "CM", frente: "F3", verso: "V", type: 2, ivl: 2, overdue_days: 8, factor: 2100, lapses: 2 }, origIdx: 2, deck: "CM", reviewKey: "cid:3" },
      // Muito atrasado e crítico (40d sobre ivl 5d, muitos lapsos)
      { card: { card_id: 4, deck: "CM", frente: "F4", verso: "V", type: 2, ivl: 5, overdue_days: 40, factor: 1500, lapses: 7 }, origIdx: 3, deck: "CM", reviewKey: "cid:4" },
      // Recente (2d)
      { card: { card_id: 5, deck: "CM", frente: "F5", verso: "V", type: 2, ivl: 15, overdue_days: 2, factor: 2500, lapses: 0 }, origIdx: 4, deck: "CM", reviewKey: "cid:5" },
    ];

    const smart = sortCatchUpReviewItems(sample, "smart_triage", null, "2026-12-28").map((x) => x.card.card_id);
    // Shield (<=2d): id 1 (0d) e id 5 (2d) vêm primeiro!
    assert.deepEqual(smart.slice(0, 2), [1, 5]);
    // Depois vem id 2 (maduro recuperável) antes dos profundos
    assert.equal(smart[2], 2);

    const ret = sortCatchUpReviewItems(sample, "retrievability_first", null, "2026-12-28").map((x) => x.card.card_id);
    assert.equal(ret[ret.length - 1], 4); // o mais crítico/esquecido vai pro fim

    const recent = sortCatchUpReviewItems(sample, "recent_first", null, "2026-12-28").map((x) => x.card.card_id);
    assert.deepEqual(recent, [1, 5, 2, 3, 4]);

    const shortIvl = sortCatchUpReviewItems(sample, "short_ivl_first", null, "2026-12-28").map((x) => x.card.card_id);
    assert.equal(shortIvl[0], 3); // ivl=2
    assert.equal(shortIvl[shortIvl.length - 1], 2); // ivl=60

    const mature = sortCatchUpReviewItems(sample, "mature_first", null, "2026-12-28").map((x) => x.card.card_id);
    assert.equal(mature[0], 2); // ivl=60

    const risk = sortCatchUpReviewItems(sample, "high_risk_first", null, "2026-12-28").map((x) => x.card.card_id);
    assert.equal(risk[0], 4); // 7 lapses + ease 1500

    const oldest = sortCatchUpReviewItems(sample, "oldest_first", null, "2026-12-28").map((x) => x.card.card_id);
    assert.deepEqual(oldest, [4, 3, 2, 5, 1]);
  });

  it("simula prazo em dias com e sem rebote, curvas de ritmo e fins de semana mais leves", () => {
    const cards = makeBacklogCards();
    const baseRoutine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      catch_up: {
        ...createDefaultCatchUpConfig("2026-12-28"),
        enabled: true,
        target_mode: "by_days",
        target_days: 5,
        include_rebound: false,
      },
    };

    const planNoRebound = buildCatchUpPlan(cards, baseRoutine, {}, {}, { studyDayKey: "2026-12-28" });
    assert.equal(planNoRebound.estimatedDaysToClear, 5);
    assert.equal(planNoRebound.schedule.at(-1)?.remainingBacklogAfter, 0);
    assert.equal(planNoRebound.todayReviewTargetTotal, 6); // 30 / 5 = 6 exatos

    const planWithRebound = buildCatchUpPlan(
      cards,
      { ...baseRoutine, catch_up: { ...baseRoutine.catch_up!, include_rebound: true } },
      {},
      {},
      { studyDayKey: "2026-12-28" }
    );
    assert.ok(planWithRebound.estimatedDaysToClear <= 5);
    assert.equal(planWithRebound.schedule.at(-1)?.remainingBacklogAfter, 0);
    assert.ok(planWithRebound.totalProjectedRebound > 0);
    assert.ok(planWithRebound.todayReviewTargetTotal > planNoRebound.todayReviewTargetTotal);

    // Curvas de ritmo: ramp_up começa mais leve que o final; front_loaded começa mais pesado
    const planRamp = buildCatchUpPlan(
      cards,
      { ...baseRoutine, catch_up: { ...baseRoutine.catch_up!, pacing: "ramp_up", include_rebound: false } },
      {},
      {},
      { studyDayKey: "2026-12-28" }
    );
    assert.ok(planRamp.schedule[0].totalPlannedReviews < planRamp.schedule.at(-1)!.totalPlannedReviews);

    const planFront = buildCatchUpPlan(
      cards,
      { ...baseRoutine, catch_up: { ...baseRoutine.catch_up!, pacing: "front_loaded", include_rebound: false } },
      {},
      {},
      { studyDayKey: "2026-12-28" }
    );
    assert.ok(planFront.schedule[0].totalPlannedReviews > planFront.schedule.at(-1)!.totalPlannedReviews);

    // Fins de semana mais leves: 2027-01-01 (Sex), 2027-01-02 (Sáb), 2027-01-03 (Dom), 2027-01-04 (Seg)
    const planWeekend = buildCatchUpPlan(
      cards,
      {
        ...baseRoutine,
        catch_up: {
          ...baseRoutine.catch_up!,
          target_days: 4,
          lighter_weekends: true,
          include_rebound: false,
        },
      },
      {},
      {},
      { studyDayKey: "2027-01-01" }
    );
    const friday = planWeekend.schedule[0]; // Sex
    const saturday = planWeekend.schedule[1]; // Sáb
    assert.equal(friday.isWeekend, false);
    assert.equal(saturday.isWeekend, true);
    assert.ok(saturday.totalPlannedReviews < friday.totalPlannedReviews);
  });

  it("respeita modo por meta diária, por tempo em minutos, divisão por baralho e prioridade 1.5x", () => {
    const cards = makeBacklogCards(); // 20 CM + 10 CIR = 30 rev

    // Modo por tempo: 5 min a 30s/card = 10 rev/dia
    const routineMin: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      catch_up: {
        ...createDefaultCatchUpConfig("2026-12-28"),
        enabled: true,
        target_mode: "by_minutes",
        daily_minutes_budget: 5,
        seconds_per_card: 30,
        include_rebound: false,
      },
    };
    const planMin = buildCatchUpPlan(cards, routineMin, {}, {}, { studyDayKey: "2026-12-28" });
    assert.equal(planMin.todayReviewTargetTotal, 10);
    assert.equal(planMin.estimatedDaysToClear, 3); // 30 / 10 = 3 dias

    // Proporcional: CM tem 20 (2/3) e CIR tem 10 (1/3) -> 7 e 3 (ou 6 e 4)
    assert.equal(planMin.todayLimitsByDeck["Clínica Médica"].review_limit, 7);
    assert.equal(planMin.todayLimitsByDeck["Cirurgia"].review_limit, 3);

    // Equilibrado: 5 e 5
    const planBalanced = buildCatchUpPlan(
      cards,
      { ...routineMin, catch_up: { ...routineMin.catch_up!, deck_distribution: "balanced" } },
      {},
      {},
      { studyDayKey: "2026-12-28" }
    );
    assert.equal(planBalanced.todayLimitsByDeck["Clínica Médica"].review_limit, 5);
    assert.equal(planBalanced.todayLimitsByDeck["Cirurgia"].review_limit, 5);

    // Prioridade 1.5x em Cirurgia sobre equilibrado -> Cirurgia recebe mais que CM (6 vs 4)
    const planPriority = buildCatchUpPlan(
      cards,
      {
        ...routineMin,
        catch_up: { ...routineMin.catch_up!, deck_distribution: "balanced", priority_decks: ["Cirurgia"] },
      },
      {},
      {},
      { studyDayKey: "2026-12-28" }
    );
    assert.equal(planPriority.todayLimitsByDeck["Cirurgia"].review_limit, 6);
    assert.equal(planPriority.todayLimitsByDeck["Clínica Médica"].review_limit, 4);

    // Exclusão de baralho: apenas Cirurgia incluída -> Clínica Médica fica 0/0
    const planOnlyCir = buildCatchUpPlan(
      cards,
      {
        ...routineMin,
        catch_up: { ...routineMin.catch_up!, included_decks: ["Cirurgia"] },
      },
      {},
      {},
      { studyDayKey: "2026-12-28" }
    );
    assert.deepEqual(planOnlyCir.todayLimitsByDeck["Clínica Médica"], { new_limit: 0, review_limit: 0 });
    assert.equal(planOnlyCir.todayLimitsByDeck["Cirurgia"].review_limit, 10);
  });

  it("integra com computeAreaSummaries e buildReviewQueue preservando rotina normal, estabilidade no dia e priorização antes do corte", () => {
    const cards = makeBacklogCards();
    const normalRoutine: AnkiRoutineConfig = {
      global_default: { new_limit: 12, review_limit: 50 },
      by_deck: {
        "Clínica Médica": { new_limit: 8, review_limit: 40 },
        Cirurgia: { new_limit: 4, review_limit: 30 },
      },
      order_mode: "reviews_first",
      review_order: "due_first",
    };

    const catchUpRoutine: AnkiRoutineConfig = {
      ...normalRoutine,
      catch_up: prepareCatchUpForSave(
        {
          ...createDefaultCatchUpConfig("2026-12-28"),
          enabled: true,
          target_mode: "by_days",
          target_days: 5,
          strategy: "oldest_first",
          new_cards_policy: "pause",
          include_rebound: false,
        },
        "2026-12-28"
      ),
    };

    // 1) Com Catch-Up ativo: novos pausados (0), revisões = 6 no total (4 CM + 2 CIR), 2 erros entram sem corte!
    const summariesActive = computeAreaSummaries(cards, catchUpRoutine, {}, {}, { studyDayKey: "2026-12-28" });
    const cmActive = summariesActive.find((s) => s.deck === "Clínica Médica")!;
    const cirActive = summariesActive.find((s) => s.deck === "Cirurgia")!;
    assert.equal(cmActive.newLimit, 0);
    assert.equal(cirActive.newLimit, 0);
    assert.equal(cmActive.reviewLimit, 4);
    assert.equal(cirActive.reviewLimit, 2);
    assert.equal(cmActive.pendingLearningTotal, 1);
    assert.equal(cmActive.pendingInGoal, 5); // 1 erro + 4 revisões

    // 2) buildReviewQueue deve priorizar ANTES de cortar (oldest_first => pega os de maior overdue_days!)
    const queueCm = buildReviewQueue(cards, catchUpRoutine, {}, "Clínica Médica", {}, { studyDayKey: "2026-12-28" });
    assert.equal(queueCm.length, 5); // 1 erro + 4 revisões mais atrasadas
    assert.equal(queueCm[0].card.card_id, 400); // erro sempre primeiro
    assert.deepEqual(
      queueCm.slice(1).map((q) => q.card.overdue_days),
      [38, 36, 34, 32]
    );

    // 3) Estabilidade da meta durante o dia: responder 2 revisões reduz pendentes de 4->2 sem mudar reviewLimit (4)!
    const doneKeys = {
      "Clínica Médica": [
        getCardReviewKey(queueCm[1].card, queueCm[1].origIdx),
        getCardReviewKey(queueCm[2].card, queueCm[2].origIdx),
      ],
    };
    const summariesMidDay = computeAreaSummaries(cards, catchUpRoutine, doneKeys, {}, { studyDayKey: "2026-12-28" });
    const cmMid = summariesMidDay.find((s) => s.deck === "Clínica Médica")!;
    assert.equal(cmMid.reviewLimit, 4);
    assert.equal(cmMid.doneReviewToday, 2);
    assert.equal(cmMid.pendingReviewInGoal, 2);

    // 4) Adaptação no dia seguinte (2026-12-29): target_end_date era 2027-01-01 -> restam 4 dias!
    const planNextDay = buildCatchUpPlan(cards, catchUpRoutine, {}, {}, { studyDayKey: "2026-12-29" });
    assert.equal(planNextDay.currentDayNumber, 2);
    assert.equal(planNextDay.effectiveTargetDays, 4);

    // 5) Desativar Catch-Up restaura 100% a rotina normal intacta
    const disabledRoutine: AnkiRoutineConfig = {
      ...catchUpRoutine,
      catch_up: { ...catchUpRoutine.catch_up!, enabled: false },
    };
    const summariesNormal = computeAreaSummaries(cards, disabledRoutine, {}, {}, { studyDayKey: "2026-12-28" });
    const cmNorm = summariesNormal.find((s) => s.deck === "Clínica Médica")!;
    const cirNorm = summariesNormal.find((s) => s.deck === "Cirurgia")!;
    assert.equal(cmNorm.newLimit, 8);
    assert.equal(cmNorm.reviewLimit, 40);
    assert.equal(cirNorm.newLimit, 4);
    assert.equal(cirNorm.reviewLimit, 30);

    // 6) Persistência segura em localStorage (round-trip)
    const storage = new MemoryStorage();
    saveRoutineConfig(catchUpRoutine, storage);
    const loaded = loadRoutineConfig(storage);
    assert.equal(loaded.catch_up?.enabled, true);
    assert.equal(loaded.catch_up?.strategy, "oldest_first");
    assert.equal(loaded.catch_up?.target_days, 5);
    assert.equal(loaded.catch_up?.target_end_date, "2027-01-01");
    assert.deepEqual(loaded.by_deck["Clínica Médica"], { new_limit: 8, review_limit: 40 });

    // 7) Sanitização resistente a valores corrompidos/extremos
    const clean = sanitizeCatchUpConfig({
      enabled: true,
      target_mode: "invalid_mode",
      target_days: 999,
      daily_review_cap: -5,
      seconds_per_card: 0,
      strategy: "unknown",
    });
    assert.equal(clean.target_mode, "by_days");
    assert.equal(clean.target_days, 60);
    assert.equal(clean.daily_review_cap, 10);
    assert.equal(clean.seconds_per_card, 5);
    assert.equal(clean.strategy, "smart_triage");
  });

  it("respeita estritamente o teto diário fixo e não reseta curva de ritmo no Dia 2+", () => {
    const cards = makeBacklogCards();
    // Em by_daily_cap, mesmo com pacing='front_loaded' salvo, nunca ultrapassa daily_review_cap
    const fixedRoutine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      catch_up: {
        ...createDefaultCatchUpConfig("2026-12-28"),
        enabled: true,
        target_mode: "by_daily_cap",
        daily_review_cap: 10,
        pacing: "front_loaded",
        include_rebound: false,
      },
    };
    const fixedPlan = buildCatchUpPlan(cards, fixedRoutine, {}, {}, { studyDayKey: "2026-12-28" });
    assert.equal(fixedPlan.todayReviewTargetTotal, 10);
    for (const day of fixedPlan.schedule) {
      assert.ok(day.totalPlannedReviews <= 10);
    }

    // Em by_days com ramp_up, no Dia 3 de 5 o multiplicador já avançou e mantém progressão real
    const savedRamp: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      catch_up: prepareCatchUpForSave(
        {
          ...createDefaultCatchUpConfig("2026-12-28"),
          enabled: true,
          target_mode: "by_days",
          target_days: 5,
          pacing: "ramp_up",
          include_rebound: false,
        },
        "2026-12-28"
      ),
    };
    const day1 = buildCatchUpPlan(cards, savedRamp, {}, {}, { studyDayKey: "2026-12-28" });
    const day3 = buildCatchUpPlan(cards, savedRamp, {}, {}, { studyDayKey: "2026-12-30" });
    assert.equal(day3.currentDayNumber, 3);
    assert.equal(day3.effectiveTargetDays, 3);
    assert.ok(day3.todayReviewTargetTotal > day1.todayReviewTargetTotal);
  });

  it("adapta automaticamente atrasos dentro da própria tentativa (sobrecarga, prazo vencido, taxa real de erro e urgência de esquecimento)", () => {
    // Cria backlog de 120 cards para simular um plano real de 6 dias (~20 rev/dia sem rebote)
    const bigCards: AgendaCard[] = Array.from({ length: 120 }, (_, i) => ({
      card_id: 1000 + i,
      deck: "Clínica Médica",
      frente: `Q ${i}`,
      verso: `A ${i}`,
      type: 2,
      queue: 2,
      due: 600 - (i % 20),
      overdue_days: i % 20,
      ivl: 10,
      factor: 2500,
      lapses: 0,
    }));

    const basePlanCfg = prepareCatchUpForSave(
      {
        ...createDefaultCatchUpConfig("2026-12-28"),
        enabled: true,
        target_mode: "by_days",
        target_days: 6,
        include_rebound: false,
      },
      "2026-12-28",
      undefined,
      20
    );
    assert.equal(basePlanCfg.baseline_daily_target, 20);
    assert.equal(basePlanCfg.target_end_date, "2027-01-02");

    const routine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      catch_up: basePlanCfg,
    };

    // 1) Atraso pesado dentro do plano: usuário pulou os 4 primeiros dias e chega no Dia 5 (2027-01-01) com 120 cards!
    // Sem proteção seriam 60/dia (3x a base!). Com proteção deve reequilibrar para ~27/dia (+35% máx) e estender o prazo!
    const rebalanced = buildCatchUpPlan(bigCards, routine, {}, {}, {
      studyDayKey: "2027-01-01",
      catchUpLog: [],
    });
    assert.equal(rebalanced.adaptation.status, "auto_rebalanced");
    assert.equal(rebalanced.adaptation.strictDailyNeeded, 60);
    assert.ok(rebalanced.todayReviewTargetTotal <= 27);
    assert.ok(rebalanced.adaptation.autoExtendedDays >= 2);
    assert.equal(rebalanced.adaptation.recommendedAction, "apply_extended_date");
    assert.equal(rebalanced.adaptation.missedDaysCount, 4);

    // Se usuário optar explicitamente por modo intensivo, volta a permitir os 60/dia
    const intensive = buildCatchUpPlan(
      bigCards,
      { ...routine, catch_up: { ...basePlanCfg, allow_intensive_cram: true } },
      {},
      {},
      { studyDayKey: "2027-01-01", catchUpLog: [] }
    );
    assert.equal(intensive.todayReviewTargetTotal, 60);

    // 2) Prazo vencido (2027-01-05, 3 dias APÓS target_end_date 2027-01-02):
    // Nunca pode exigir os 120 cards em 1 único dia! Deve reagendar no ritmo sustentável!
    const expired = buildCatchUpPlan(bigCards, routine, {}, {}, {
      studyDayKey: "2027-01-05",
      catchUpLog: [],
    });
    assert.equal(expired.adaptation.status, "expired_rebalanced");
    assert.ok(expired.todayReviewTargetTotal <= 25);
    assert.ok(expired.estimatedDaysToClear >= 5);

    // 3) Calibração empírica por taxa real de erros + alerta anti-bola-de-neve
    const storage = new MemoryStorage();
    for (let i = 0; i < 10; i++) {
      recordCatchUpReviewOutcome("2026-12-28", i < 5, storage); // 50% de erro!
    }
    recordCatchUpReviewOutcome("2026-12-28", true, storage);
    undoCatchUpReviewOutcome("2026-12-28", true, storage);
    syncCatchUpDailySnapshot("2026-12-28", 20, 5, 115, storage);
    const log = loadCatchUpLog(storage);
    assert.equal(log[0].reviewAnswers, 10);
    assert.equal(log[0].reviewLapses, 5);

    const routineOldestWithRebound: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      catch_up: {
        ...basePlanCfg,
        strategy: "oldest_first",
        include_rebound: true,
      },
    };
    const planNoErrors = buildCatchUpPlan(bigCards, routineOldestWithRebound, {}, {}, {
      studyDayKey: "2026-12-28",
      catchUpLog: [],
    });
    const planHighErrors = buildCatchUpPlan(bigCards, routineOldestWithRebound, {}, {}, {
      studyDayKey: "2026-12-28",
      catchUpLog: log,
    });
    assert.equal(planHighErrors.adaptation.status, "high_lapse_warning");
    assert.equal(planHighErrors.adaptation.observedLapseRatePct, 50);
    assert.equal(planHighErrors.adaptation.recommendedAction, "switch_to_smart");
    // Rebote projetado deve subir com a taxa real de 50% de erros
    assert.ok(planHighErrors.totalProjectedRebound > planNoErrors.totalProjectedRebound);

    // 4) smart_triage prioriza card recente frágil (ivl=2d) antes de maduro (ivl=180d) com mesmo overdue=1d
    const shieldItems = [
      { card: { card_id: 1, deck: "CM", frente: "Maduro", verso: "V", type: 2, ivl: 180, overdue_days: 1, factor: 2500 }, origIdx: 0, deck: "CM", reviewKey: "cid:1" },
      { card: { card_id: 2, deck: "CM", frente: "Frágil", verso: "V", type: 2, ivl: 2, overdue_days: 1, factor: 2500 }, origIdx: 1, deck: "CM", reviewKey: "cid:2" },
    ];
    const sortedShield = sortCatchUpReviewItems(shieldItems, "smart_triage", null, "2026-12-28");
    assert.equal(sortedShield[0].card.card_id, 2);
  });

  it("gera 3 cenários prontos (Tranquilo, Equilibrado, Intensivo) proporcionais ao backlog real", () => {
    const routine = createDefaultRoutineConfig();
    // Sem pendências retorna lista vazia
    assert.deepEqual(buildCatchUpQuickPresets([], routine, {}, {}, { studyDayKey: "2026-12-28" }), []);

    // Backlog médio (~300 cards) => 14d / 7d / 4d com carga diária crescente do Tranquilo ao Intensivo
    const medCards: AgendaCard[] = Array.from({ length: 300 }, (_, i) => ({
      card_id: 2000 + i,
      deck: i % 2 === 0 ? "Clínica Médica" : "Cirurgia",
      frente: `Q ${i}`,
      verso: `A ${i}`,
      type: 2,
      queue: 2,
      due: 500 - (i % 15),
      overdue_days: i % 15,
      ivl: 12,
      factor: 2500,
      lapses: 0,
    }));

    const presets = buildCatchUpQuickPresets(medCards, routine, {}, {}, { studyDayKey: "2026-12-28" });
    assert.equal(presets.length, 3);
    assert.deepEqual(
      presets.map((p) => p.id),
      ["light", "balanced", "intensive"]
    );
    assert.equal(presets[1].recommended, true);
    assert.ok(presets[0].targetDays > presets[1].targetDays);
    assert.ok(presets[1].targetDays > presets[2].targetDays);
    assert.ok(presets[0].avgDailyReviews < presets[1].avgDailyReviews);
    assert.ok(presets[1].avgDailyReviews < presets[2].avgDailyReviews);
  });

  it("monta calendário mensal atravessando virada de mês/ano e atualiza ao vivo conforme cards são feitos", () => {
    const cards: AgendaCard[] = Array.from({ length: 70 }, (_, i) => ({
      card_id: 3000 + i,
      deck: "Clínica Médica",
      frente: `Q ${i}`,
      verso: `A ${i}`,
      type: 2,
      queue: 2,
      due: 500 - (i % 10),
      overdue_days: i % 10,
      ivl: 14,
      factor: 2500,
      lapses: 0,
    }));

    const routine: AnkiRoutineConfig = {
      ...createDefaultRoutineConfig(),
      catch_up: {
        ...createDefaultCatchUpConfig("2026-12-29"),
        enabled: true,
        target_mode: "by_days",
        target_days: 7,
        include_rebound: false,
      },
    };

    // Dia 1: 2026-12-29 -> plano vai até 2027-01-04 (cruza Dez/2026 -> Jan/2027!)
    // Simula 4 cards já feitos hoje + histórico de ontem (2026-12-28)
    const doneKeys = { "Clínica Médica": ["cid:3000", "cid:3001", "cid:3002", "cid:3003"] };
    const plan = buildCatchUpPlan(cards, routine, doneKeys, {}, { studyDayKey: "2026-12-29" });
    const pastLog = [
      {
        date: "2026-12-28",
        plannedReviews: 12,
        doneReviews: 12,
        reviewAnswers: 12,
        reviewLapses: 1,
        pendingAtEnd: 70,
      },
    ];

    const startYm = parseYearMonthFromDayKey("2026-12-29");
    assert.deepEqual(startYm, { year: 2026, month: 12 });
    const nextYm = shiftCalendarMonth(startYm.year, startYm.month, 1);
    assert.deepEqual(nextYm, { year: 2027, month: 1 });

    // Dezembro 2026: tem hoje (29), 30, 31 planejados, ontem (28) no histórico, e continua em Jan/2027
    const dec = buildCatchUpCalendarMonth(plan, 2026, 12, pastLog);
    assert.equal(dec.cells.length % 7, 0);
    assert.equal(dec.plannedDaysInMonth, 3); // 29, 30, 31
    assert.equal(dec.hasNextPlanMonth, true);

    const dec28 = dec.cells.find((c) => c.dateKey === "2026-12-28");
    assert.ok(dec28?.pastLog);
    assert.equal(dec28?.displayCardCount, 12);

    const dec29 = dec.cells.find((c) => c.dateKey === "2026-12-29");
    assert.equal(dec29?.isToday, true);
    assert.equal(dec29?.todayDoneReviews, 4);
    assert.equal(dec29?.todayRemainingCards, plan.todayTotalCards);
    assert.equal(dec29?.todayRemainingCards, 6); // 10 meta - 4 feitos hoje = 6 restantes ao vivo

    // Janeiro 2027: 4 dias planejados (01..04), dia 04 marcado como isClearDay e dia 05 como isAfterClear
    const jan = buildCatchUpCalendarMonth(plan, 2027, 1, pastLog);
    assert.equal(jan.plannedDaysInMonth, 4);
    assert.equal(jan.hasPrevActivityMonth, true);
    assert.equal(jan.hasNextPlanMonth, false);

    const jan04 = jan.cells.find((c) => c.dateKey === "2027-01-04");
    assert.equal(jan04?.isClearDay, true);
    assert.equal(jan04?.scheduleItem?.remainingBacklogAfter, 0);

    const jan05 = jan.cells.find((c) => c.dateKey === "2027-01-05");
    assert.equal(jan05?.isAfterClear, true);
    assert.equal(jan05?.scheduleItem, null);
  });
});


