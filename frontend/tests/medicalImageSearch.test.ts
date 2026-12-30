import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  FOCUS_CHIPS,
  filterSuggestedQueries,
  formatCleanSource,
  formatProviderBadge,
  isFocusChipActive,
  toggleFocusChip,
} from "../src/lib/medicalImageSearch.ts";

describe("medicalImageSearch helpers", () => {
  it("alterna chips de foco de tipo adicionando e removendo o token sem duplicar", () => {
    const diagram = FOCUS_CHIPS.find((c) => c.id === "diagram")!;
    const q1 = toggleFocusChip("Puestow procedure", diagram, "en");
    assert.equal(q1, "Puestow procedure diagram");
    assert.equal(isFocusChipActive(q1, diagram, "en"), true);

    const q2 = toggleFocusChip(q1, diagram, "en");
    assert.equal(q2, "Puestow procedure");
    assert.equal(isFocusChipActive(q2, diagram, "en"), false);
  });

  it("substitui ou remove operadores site: corretamente", () => {
    const rad = FOCUS_CHIPS.find((c) => c.id === "radiopaedia")!;
    const ecg = FOCUS_CHIPS.find((c) => c.id === "litfl")!;

    const q1 = toggleFocusChip("pneumothorax", rad, "en");
    assert.equal(q1, "pneumothorax site:radiopaedia.org");
    assert.equal(isFocusChipActive(q1, rad, "en"), true);

    const q2 = toggleFocusChip(q1, ecg, "en");
    assert.equal(q2, "pneumothorax site:litfl.com");
    assert.equal(isFocusChipActive(q2, rad, "en"), false);
    assert.equal(isFocusChipActive(q2, ecg, "en"), true);

    const q3 = toggleFocusChip(q2, ecg, "en");
    assert.equal(q3, "pneumothorax");
  });

  it("remove sugestão duplicada da busca atual e descarta frases longas truncadas", () => {
    const list = [
      "Puestow procedure surgery",
      "longitudinal pancreatojejunostomy diagram",
      "LONGITUDINAL pancreatojejunostomy diagram",
      "Na pancreatite crônica com dor refratária e ducto de Wirsung dila esquema medicina",
      "Roux-en-Y surgery",
    ];
    assert.deepEqual(filterSuggestedQueries(list, "puestow procedure surgery"), [
      "longitudinal pancreatojejunostomy diagram",
      "Roux-en-Y surgery",
    ]);
  });

  it("limpa prefixos de provedor e formata badge amigável sem jargão interno", () => {
    assert.equal(formatCleanSource("Google · en.wikipedia.org"), "en.wikipedia.org");
    assert.equal(formatCleanSource("Brave · radiopaedia.org"), "radiopaedia.org");
    assert.equal(formatCleanSource("Open-i / NIH (PubMed)"), "Open-i / NIH");
    assert.equal(formatCleanSource("Wikimedia Commons"), "Wikimedia");
    assert.equal(formatProviderBadge("Google Imagens (Serper)", "auto"), "Google Imagens");
    assert.equal(formatProviderBadge("Google Imagens (SerpApi)", "auto"), "Google Imagens");
    assert.equal(formatProviderBadge("Open-i / NIH + Wikimedia", "auto"), "NIH / Wikimedia");
  });
});
