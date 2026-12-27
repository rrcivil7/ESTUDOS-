import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  appendGeneratedCardsToDrafts,
  cardHasContent,
  markDraftsSaved,
  mergeUniqueDecks,
  normalizeDraftCard,
  parseTagsInput,
  resolveGenerateActionLabel,
  summarizeDrafts,
} from "../src/lib/ankiCreateStudio.ts";
import type { V4Card } from "../src/lib/types.ts";

const rootDir = resolve(import.meta.dirname, "..");

test("appendGeneratedCardsToDrafts acumula novos cards na bancada sem sobrescrever pendentes", () => {
  const first: V4Card = {
    frente: "<b>Qual a conduta na eclâmpsia?</b>",
    verso: "Sulfato de magnésio IV (ataque + manutenção).",
    tags: ["GO"],
  };
  const second: V4Card = {
    frente: "<b>Qual a dose de ataque do MgSO4 (Pritchard)?</b>",
    verso: "4g IV lento + 10g IM.",
    tags: [],
  };

  const batch1 = appendGeneratedCardsToDrafts([], [first], "Residência::GO", ["obstetricia"]);
  assert.equal(batch1.length, 1);
  assert.equal(batch1[0].isRecent, true);
  assert.equal(batch1[0].deck, "Residência::GO");
  assert.deepEqual(batch1[0].card.tags, ["GO", "obstetricia"]);

  const batch2 = appendGeneratedCardsToDrafts(batch1, [second], "Residência::GO", ["obstetricia"]);
  assert.equal(batch2.length, 2);
  assert.equal(batch2[0].isRecent, true);
  assert.equal(batch2[1].isRecent, false);
  assert.equal(batch2[0].card.frente, second.frente);
  assert.equal(batch2[1].card.frente, first.frente);
});

test("markDraftsSaved marca como salvo e desmarca seleção para evitar envio duplicado", () => {
  const c1 = normalizeDraftCard({ frente: "Pergunta 1", verso: "Resposta 1", tags: [] }, "Clínica");
  const c2 = normalizeDraftCard(
    { frente: "Pergunta 2", verso: "Resposta 2", tags: [], violations: ["Verso muito longo"] },
    "Cirurgia"
  );

  const summaryBefore = summarizeDrafts([c1, c2]);
  assert.equal(summaryBefore.pending, 2);
  assert.equal(summaryBefore.selectedPending, 2);
  assert.equal(summaryBefore.selectedWithWarnings, 1);
  assert.deepEqual(summaryBefore.selectedDecks.sort(), ["Cirurgia", "Clínica"]);

  const afterSave = markDraftsSaved([c1, c2], [c1.id], "queued");
  const summaryAfter = summarizeDrafts(afterSave);
  assert.equal(summaryAfter.pending, 1);
  assert.equal(summaryAfter.saved, 1);
  assert.equal(summaryAfter.selectedPending, 1);
  assert.equal(afterSave[0].status, "queued");
  assert.equal(afterSave[0].selected, false);
});

test("resolveGenerateActionLabel adapta rótulo e estado para imagem, documento, texto e vazio", () => {
  const empty = resolveGenerateActionLabel({
    hasImage: false,
    selectedDocChunks: 0,
    textInput: "   ",
    qtd: 1,
    busy: false,
    elapsedS: 0,
  });
  assert.equal(empty.canGenerate, false);
  assert.equal(empty.label, "Gerar 1 card");

  const singleText = resolveGenerateActionLabel({
    hasImage: false,
    selectedDocChunks: 0,
    textInput: "Pré-eclâmpsia",
    qtd: 1,
    busy: false,
    elapsedS: 0,
  });
  assert.equal(singleText.canGenerate, true);
  assert.equal(singleText.sourceKind, "text");
  assert.equal(singleText.label, "Gerar 1 card");

  const img = resolveGenerateActionLabel({
    hasImage: true,
    selectedDocChunks: 0,
    textInput: "",
    qtd: 12,
    busy: false,
    elapsedS: 0,
  });
  assert.equal(img.canGenerate, true);
  assert.equal(img.sourceKind, "image");
  assert.equal(img.label, "Analisar questão e gerar 8 cards");

  const doc = resolveGenerateActionLabel({
    hasImage: false,
    selectedDocChunks: 2,
    textInput: "",
    qtd: 6,
    busy: false,
    elapsedS: 0,
  });
  assert.equal(doc.canGenerate, true);
  assert.equal(doc.sourceKind, "document");
  assert.equal(doc.label, "Gerar 6 cards (2 seções)");

  const running = resolveGenerateActionLabel({
    hasImage: false,
    selectedDocChunks: 0,
    textInput: "Sepse",
    qtd: 3,
    busy: true,
    elapsedS: 5,
  });
  assert.equal(running.canGenerate, false);
  assert.equal(running.label, "Gerando 3 cards... 5s");
});

test("mergeUniqueDecks, parseTagsInput e cardHasContent normalizam entradas corretamente", () => {
  assert.deepEqual(
    mergeUniqueDecks(["Clínica :: Cardio", "Pediatria"], ["clínica::cardio", "GO"]),
    ["Clínica::Cardio", "GO", "Pediatria"]
  );
  assert.deepEqual(parseTagsInput("cardio, icc; emergencias\ncardio"), ["cardio", "icc", "emergencias"]);
  assert.equal(cardHasContent({ frente: "   ", verso: "ok" }), false);
  assert.equal(cardHasContent({ frente: '<img src="https://x.com/a.png" />', verso: "" }), true);
});

test("AnkiPage usa AnkiCardStudio sem as 4 subabas antigas confusas", () => {
  const ankiPageSrc = readFileSync(resolve(rootDir, "src/pages/AnkiPage.tsx"), "utf8");
  const studioSrc = readFileSync(resolve(rootDir, "src/components/AnkiCardStudio.tsx"), "utf8");

  assert.match(ankiPageSrc, /<AnkiCardStudio/);
  assert.doesNotMatch(ankiPageSrc, /type CreateMode\s*=/);
  assert.doesNotMatch(ankiPageSrc, /Tema solto/);
  assert.match(studioSrc, /Com IA/);
  assert.match(studioSrc, /Manual/);
  assert.match(studioSrc, /Baralho de destino/);
  assert.match(studioSrc, /Bancada/);
});
