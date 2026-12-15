import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const rootDir = resolve(import.meta.dirname, "..");
const previewSrc = readFileSync(resolve(rootDir, "src/components/FlashcardV4Preview.tsx"), "utf8");
const ankiPageSrc = readFileSync(resolve(rootDir, "src/pages/AnkiPage.tsx"), "utf8");
const apiSrc = readFileSync(resolve(rootDir, "src/lib/api.ts"), "utf8");

test("FlashcardV4Preview aplica Shadow DOM 16px/1.35, scroll em tabelas e abas Depois (V4) | Antes sem espremer", () => {
  assert.match(previewSrc, /attachShadow\(\{\s*mode:\s*"open"\s*\}\)/);
  assert.match(previewSrc, /font-size:\s*16px\s*!important/);
  assert.match(previewSrc, /line-height:\s*1\.35\s*!important/);
  assert.match(previewSrc, /overflow-x:\s*auto/);
  assert.match(previewSrc, /w-full max-w-md mx-auto/);
  assert.match(previewSrc, /Depois \(V4\)/);
  assert.match(previewSrc, /Antes/);
  assert.doesNotMatch(previewSrc, /lg:grid-cols-2/);
});

test("AnkiPage expoe botao 1-clique '✨ Melhorar o card' e campo opcional instrucao_extra em Revisar e Reciclar", () => {
  const improveBtnMatches = ankiPageSrc.match(/✨ Melhorar o card/g) ?? [];
  assert.equal(improveBtnMatches.length, 2);

  const placeholderMatches =
    ankiPageSrc.match(/Opcional: quer algo a mais ou a menos\? Ex\.: incluir tabela dos 3 trimestres, focar na pegadinha, deixar mais curto\.\.\./g) ?? [];
  assert.equal(placeholderMatches.length, 2);

  const extraMatches = ankiPageSrc.match(/instrucao_extra:/g) ?? [];
  assert.equal(extraMatches.length, 2);
  assert.match(apiSrc, /instrucao_extra\?:\s*string/);
});

test("AnkiPage e FlashcardV4Preview suportam selecao no Shadow DOM, botao de trecho cirurgico e salvamento na nuvem", () => {
  assert.match(previewSrc, /extractSelectionTextFromHost/);
  assert.match(previewSrc, /onTextSelect/);
  assert.match(previewSrc, /formatAnkiHistoryBadge/);
  assert.match(ankiPageSrc, /✂️ Alterar trecho específico/);
  assert.match(ankiPageSrc, /Trecho alvo:/);
  assert.match(ankiPageSrc, /Aplicar \/ Salvar alteração/);
  assert.match(ankiPageSrc, /Card salvo na nuvem/);
  assert.match(apiSrc, /saveAgendaCard:/);
});
