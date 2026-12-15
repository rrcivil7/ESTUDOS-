import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  addExtraAllowance,
  AREA_LIMITS_KEY,
  buildReviewQueue,
  clampAreaLimit,
  computeAreaSummaries,
  DEFAULT_AREA_LIMIT,
  enqueueOfflineAnswer,
  formatNextReviewLabel,
  getCardReviewKey,
  loadAreaLimits,
  loadCachedAgenda,
  loadExtraAllowance,
  loadOfflineOutbox,
  loadTodayProgress,
  recordTodayAnswer,
  removeOfflineAnswers,
  saveAreaLimits,
  saveCachedAgenda,
  sanitizeCardHtml,
  TODAY_PROGRESS_KEY,
  type StorageLike,
} from "../src/lib/ankiReview.ts";
import type { AgendaCard } from "../src/lib/types.ts";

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
});
