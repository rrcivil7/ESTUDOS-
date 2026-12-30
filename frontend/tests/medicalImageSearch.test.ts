import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  FOCUS_CHIPS,
  buildCleanCaption,
  filterSuggestedQueries,
  formatCleanSource,
  formatProviderBadge,
  isDerivedFromAutoQuery,
  isFocusChipActive,
  normalizeVisualSuggestions,
  stripFocusTokens,
  toggleFocusChip,
} from "../src/lib/medicalImageSearch.ts";

describe("medicalImageSearch helpers", () => {
  it("alterna chips de foco de tipo de forma mutuamente exclusiva sem empilhar esquema + anatomia", () => {
    const diagram = FOCUS_CHIPS.find((c) => c.id === "diagram")!;
    const anatomy = FOCUS_CHIPS.find((c) => c.id === "anatomy")!;
    const q1 = toggleFocusChip("Puestow procedure", diagram, "en");
    assert.equal(q1, "Puestow procedure diagram");
    assert.equal(isFocusChipActive(q1, diagram, "en"), true);

    // Clicar em Anatomia substitui diagram em vez de empilhar "diagram anatomy"
    const qSwitched = toggleFocusChip(q1, anatomy, "en");
    assert.equal(qSwitched, "Puestow procedure anatomy");
    assert.equal(isFocusChipActive(qSwitched, diagram, "en"), false);
    assert.equal(isFocusChipActive(qSwitched, anatomy, "en"), true);

    const q2 = toggleFocusChip(qSwitched, anatomy, "en");
    assert.equal(q2, "Puestow procedure");
    assert.equal(isFocusChipActive(q2, anatomy, "en"), false);
  });

  it("substitui ou remove operadores site: corretamente e marca fontes internacionais como forceEn", () => {
    const rad = FOCUS_CHIPS.find((c) => c.id === "radiopaedia")!;
    const ecg = FOCUS_CHIPS.find((c) => c.id === "litfl")!;
    assert.equal(rad.forceEn, true);
    assert.equal(ecg.forceEn, true);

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

  it("normaliza sugestões bilíngues e gera legendas limpas sem lixo SEO", () => {
    const suggs = normalizeVisualSuggestions(
      [
        {
          label: "Cistojejunostomia em Y de Roux",
          reason: "Mostra derivação do pseudocisto pancreático",
          query: "Roux-en-Y cystojejunostomy pancreatic pseudocyst diagram",
          query_en: "Roux-en-Y cystojejunostomy pancreatic pseudocyst diagram",
          query_pt: "cistojejunostomia pseudocisto pancreático esquema",
          exclude_terms: ["bariatric", "bariátrica"],
          modality: "surgical_diagram",
        },
        {
          label: "Duplicada",
          reason: "Ignorar",
          query: "roux-en-y cystojejunostomy pancreatic pseudocyst diagram",
        },
      ],
      ["cirurgia de Puestow esquema"],
      4
    );
    assert.equal(suggs.length, 2);
    assert.equal(suggs[0].label, "Cistojejunostomia em Y de Roux");
    assert.deepEqual(suggs[0].exclude_terms, ["bariatric", "bariátrica"]);
    assert.equal(suggs[1].label, "cirurgia de Puestow esquema");

    assert.equal(stripFocusTokens("Puestow procedure diagram site:radiopaedia.org"), "Puestow procedure");
    assert.equal(
      isDerivedFromAutoQuery("cistojejunostomia pseudocisto pancreático esquema", "", suggs),
      true
    );
    assert.equal(isDerivedFromAutoQuery("fístula pancreática pós-op", "Puestow procedure", suggs), false);

    assert.equal(
      buildCleanCaption("Cistojejunostomia em Y de Roux", "Epônimos #2: Y-de-Roux | MedicoNerd"),
      "Cistojejunostomia em Y de Roux"
    );
    assert.equal(
      buildCleanCaption(undefined, "Cistojejunostomia | Blog de Cirurgia"),
      "Cistojejunostomia"
    );
  });
});
