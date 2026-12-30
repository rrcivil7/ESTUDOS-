import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const rootDir = resolve(import.meta.dirname, "..");
const previewSrc = readFileSync(resolve(rootDir, "src/components/FlashcardV4Preview.tsx"), "utf8");
const studioPanelSrc = readFileSync(resolve(rootDir, "src/components/CardAiStudioPanel.tsx"), "utf8");
const cardAiChatSrc = readFileSync(resolve(rootDir, "src/components/CardAiChat.tsx"), "utf8");
const ankiPageSrc = readFileSync(resolve(rootDir, "src/pages/AnkiPage.tsx"), "utf8");
const collectionModalSrc = readFileSync(resolve(rootDir, "src/components/CollectionCardEditorModal.tsx"), "utf8");
const apiSrc = readFileSync(resolve(rootDir, "src/lib/api.ts"), "utf8");

test("FlashcardV4Preview aplica Shadow DOM, scroll em tabelas e abas Depois (V4) | Antes sem espremer", () => {
  assert.match(previewSrc, /attachShadow\(\{\s*mode:\s*"open"\s*\}\)/);
  assert.match(previewSrc, /overflow-x:\s*auto/);
  assert.match(previewSrc, /Depois \(V4\)/);
  assert.match(previewSrc, /Antes/);
  assert.doesNotMatch(previewSrc, /lg:grid-cols-2/);
  assert.match(previewSrc, /extractSelectionTextFromHost/);
  assert.match(previewSrc, /onTextSelect/);
  assert.match(previewSrc, /formatAnkiHistoryBadge/);
});

test("CardAiStudioPanel unifica barra minimalista, abas Ajustar/Conversar, composer único e telemetria discreta", () => {
  assert.match(studioPanelSrc, /IA \/ Melhorar/);
  assert.match(studioPanelSrc, /Melhorar V4/);
  assert.match(studioPanelSrc, /Entender do 0/);
  assert.match(studioPanelSrc, /Salvar no card/);
  assert.match(studioPanelSrc, /e\.preventDefault\(\)/);
  assert.match(studioPanelSrc, /AiTelemetryDetails\s+meta=\{aiMeta\}\s+minimal/);
  assert.match(studioPanelSrc, /CardAiChat[\s\S]*embedded/);
});

test("AnkiPage e CollectionCardEditorModal usam CardAiStudioPanel em todas as abas e limpam nota/telemetria entre cards", () => {
  const studioMounts = ankiPageSrc.match(/<CardAiStudioPanel\b/g) ?? [];
  assert.equal(studioMounts.length, 2, "Revisar e Reciclar devem usar CardAiStudioPanel");

  assert.match(collectionModalSrc, /<CardAiStudioPanel\b/);
  assert.match(ankiPageSrc, /resetReviewCardUiState/);
  assert.match(ankiPageSrc, /resetRecycleCardUiState/);
  assert.match(ankiPageSrc, /setRevAiNote\(""\)/);
  assert.match(ankiPageSrc, /setAiMeta\(null\)/);
  assert.match(ankiPageSrc, /Card salvo na nuvem/);
  assert.match(apiSrc, /instrucao_extra\?:\s*string/);
  assert.match(apiSrc, /saveAgendaCard:/);
});

test("CardAiChat reseta estado ao trocar de card e só exibe 'Aplicar ajuste no card' após conversa ativa", () => {
  assert.match(cardAiChatSrc, /lastNoteSeqRef\.current\s*=\s*0/);
  assert.match(cardAiChatSrc, /hasConversation\s*\?\s*\[\.\.\.BASE_CHIPS,\s*FOLLOWUP_APPLY_CHIP\]\s*:\s*BASE_CHIPS/);
  assert.match(cardAiChatSrc, /Revisar e salvar/);
});
