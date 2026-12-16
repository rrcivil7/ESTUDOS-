import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it } from "node:test";

import {
  buildNotionTree,
  detectNotionSpecialty,
  extractModuleBadge,
  formatNotionEditedTime,
  getNotionBreadcrumb,
  getVisibleNotionNodes,
  loadFormattedNotionIds,
  loadRecentNotionPages,
  markNotionPageFormatted,
  normalizeNotionId,
  RECENT_NOTION_PAGES_KEY,
  recordRecentNotionPage,
  type LibraryStorageLike,
} from "../src/lib/notionLibrary.ts";
import type { NotionPageSummary } from "../src/lib/types.ts";

class MemoryLibraryStorage implements LibraryStorageLike {
  private map = new Map<string, string>();
  getItem(key: string): string | null {
    return this.map.has(key) ? this.map.get(key)! : null;
  }
  setItem(key: string, value: string): void {
    this.map.set(key, value);
  }
}

const ID_MEDCURSO = "11111111-1111-1111-1111-111111111111";
const ID_MEDGRUPO = "22222222-2222-2222-2222-222222222222";
const ID_PEDIATRIA = "33333333-3333-3333-3333-333333333333";
const ID_REUMATO = "44444444-4444-4444-4444-444444444444";
const ID_ENDOCRINO = "55555555-5555-5555-5555-555555555555";
const ID_DERMATO = "66666666-6666-6666-6666-666666666666";
const ID_PED5 = "aaaa1111-1111-1111-1111-111111111111";
const ID_PED5_SUB1 = "aaaa2222-2222-2222-2222-222222222222";
const ID_PED5_SUB2 = "aaaa3333-3333-3333-3333-333333333333";
const ID_PED5_DETAIL = "aaaa4444-4444-4444-4444-444444444444";
const ID_ICTERICIA = "bbbb1111-1111-1111-1111-111111111111";
const ID_REU1 = "cccc1111-1111-1111-1111-111111111111";
const ID_END2 = "dddd1111-1111-1111-1111-111111111111";
const ID_DER1 = "eeee1111-1111-1111-1111-111111111111";
const ID_ROOT_NOTE = "ffff1111-1111-1111-1111-111111111111";

function makeHierarchicalSamplePages(): NotionPageSummary[] {
  return [
    {
      id: ID_MEDCURSO,
      title: "MEDCURSO",
      url: "https://notion.so/medcurso",
      last_edited_time: "2026-12-15T10:00:00.000Z",
      icon: "📁",
      parent_id: "",
      parent_type: "workspace",
      parent_title: "",
    },
    {
      id: ID_MEDGRUPO,
      title: "MEDGRUPO",
      url: "https://notion.so/medgrupo",
      last_edited_time: "2026-12-14T08:00:00.000Z",
      parent_id: "",
      parent_type: "workspace",
      parent_title: "",
    },
    {
      id: ID_PEDIATRIA,
      title: "PEDIATRIA",
      url: "https://notion.so/pediatria",
      last_edited_time: "2026-12-15T09:00:00.000Z",
      icon: "🧸",
      parent_id: ID_MEDCURSO,
      parent_type: "page_id",
      parent_title: "MEDCURSO",
    },
    {
      id: ID_REUMATO,
      title: "REUMATOLOGIA",
      url: "https://notion.so/reumato",
      last_edited_time: "2026-12-13T09:00:00.000Z",
      parent_id: ID_MEDCURSO,
      parent_type: "page_id",
      parent_title: "MEDCURSO",
    },
    {
      id: ID_ENDOCRINO,
      title: "ENDOCRINOLOGIA",
      url: "https://notion.so/endocrino",
      last_edited_time: "2026-12-12T09:00:00.000Z",
      parent_id: ID_MEDGRUPO,
      parent_type: "page_id",
      parent_title: "MEDGRUPO",
    },
    {
      id: ID_DERMATO,
      title: "DERMATOLOGIA",
      url: "https://notion.so/dermato",
      last_edited_time: "2026-12-11T09:00:00.000Z",
      parent_id: ID_MEDGRUPO,
      parent_type: "page_id",
      parent_title: "MEDGRUPO",
    },
    // Nível 1 dentro de PEDIATRIA: PED 5 (resumo principal que contém sub-resumos)
    {
      id: ID_PED5,
      title: "PED 5 - Bronquiolite e Sibilância",
      url: "https://notion.so/ped5",
      last_edited_time: "2026-12-15T18:00:00.000Z",
      parent_id: ID_PEDIATRIA,
      parent_type: "page_id",
      parent_title: "PEDIATRIA",
    },
    // Nível 2 dentro de PED 5 (sub-resumos que NÃO devem aparecer soltos em PEDIATRIA)
    {
      id: ID_PED5_SUB1,
      title: "Classificação de Gravidade",
      url: "https://notion.so/ped5-sub1",
      last_edited_time: "2026-12-15T17:00:00.000Z",
      parent_id: ID_PED5,
      parent_type: "page_id",
      parent_title: "PED 5 - Bronquiolite e Sibilância",
    },
    {
      id: ID_PED5_SUB2,
      title: "Conduta na Emergência",
      url: "https://notion.so/ped5-sub2",
      last_edited_time: "2026-12-15T16:30:00.000Z",
      parent_id: ID_PED5,
      parent_type: "page_id",
      parent_title: "PED 5 - Bronquiolite e Sibilância",
    },
    // Nível 3 dentro de Classificação de Gravidade (detalhe)
    {
      id: ID_PED5_DETAIL,
      title: "Escore de Wood-Downes",
      url: "https://notion.so/ped5-detail",
      last_edited_time: "2026-12-15T16:00:00.000Z",
      parent_id: ID_PED5_SUB1,
      parent_type: "page_id",
      parent_title: "Classificação de Gravidade",
    },
    // Nível 1 folha dentro de PEDIATRIA
    {
      id: ID_ICTERICIA,
      title: "Icterícia Neonatal e Aleitamento",
      url: "https://notion.so/ictericia",
      last_edited_time: "2026-12-15T12:00:00.000Z",
      parent_id: ID_PEDIATRIA,
      parent_type: "page_id",
      parent_title: "",
    },
    {
      id: ID_REU1,
      title: "REU 1 - Artrite Reumatoide",
      url: "https://notion.so/reu1",
      last_edited_time: "2026-12-10T10:00:00.000Z",
      parent_id: ID_REUMATO,
      parent_type: "page_id",
      parent_title: "REUMATOLOGIA",
    },
    {
      id: ID_END2,
      title: "END 2 - Tireoidopatias",
      url: "https://notion.so/end2",
      last_edited_time: "2026-12-11T10:00:00.000Z",
      parent_id: ID_ENDOCRINO,
      parent_type: "page_id",
      parent_title: "ENDOCRINOLOGIA",
    },
    {
      id: ID_DER1,
      title: "DER 1 - Dermatoses Bolhosas",
      url: "https://notion.so/der1",
      last_edited_time: "2026-12-08T10:00:00.000Z",
      parent_id: ID_DERMATO,
      parent_type: "page_id",
      parent_title: "DERMATOLOGIA",
    },
    {
      id: ID_ROOT_NOTE,
      title: "Checklist Geral da Prova",
      url: "https://notion.so/checklist",
      last_edited_time: "2026-12-07T10:00:00.000Z",
      parent_id: "",
      parent_type: "workspace",
      parent_title: "",
    },
  ];
}

describe("notionLibrary — árvore por parent_id, filtragem por nível direto e breadcrumb", () => {
  it("constrói a árvore por parent_id e gera chips reais das pastas com filhos", () => {
    const tree = buildNotionTree(makeHierarchicalSamplePages());

    // Raiz contém apenas nós de Nível 0 (MEDCURSO, MEDGRUPO e Checklist na raiz)
    const rootTitles = tree.roots.map((r) => r.title);
    assert.deepEqual(new Set(rootTitles), new Set(["MEDCURSO", "MEDGRUPO", "Checklist Geral da Prova"]));

    // Chips do topo derivados apenas das pastas reais com filhos (sem chips adivinhados por regex)
    const chipTitles = tree.folderChips.map((c) => c.title);
    assert.ok(chipTitles.includes("MEDCURSO"));
    assert.ok(chipTitles.includes("MEDGRUPO"));
    assert.ok(chipTitles.includes("PEDIATRIA"));
    assert.ok(chipTitles.includes("REUMATOLOGIA"));
    assert.ok(chipTitles.includes("ENDOCRINOLOGIA"));
    assert.ok(chipTitles.includes("DERMATOLOGIA"));
    // Resumos com sub-resumos (ex.: PED 5) NÃO viram pasta de área no topo
    assert.ok(!chipTitles.includes("PED 5 - Bronquiolite e Sibilância"));

    const pedNode = tree.byId.get(normalizeNotionId(ID_PEDIATRIA))!;
    assert.equal(pedNode.isFolder, true);
    assert.equal(pedNode.directChildrenCount, 2);
    assert.equal(pedNode.descendantCount, 5);

    const ped5Node = tree.byId.get(normalizeNotionId(ID_PED5))!;
    assert.equal(ped5Node.isFolder, false);
    assert.equal(ped5Node.directChildrenCount, 2);
    assert.equal(ped5Node.pathLabel, "MEDCURSO › PEDIATRIA");
  });

  it("filtra estritamente por nível direto sem misturar sub-resumos ou netos na área", () => {
    const tree = buildNotionTree(makeHierarchicalSamplePages());

    // Dentro de MEDCURSO: apenas as pastas filhas diretas (PEDIATRIA, REUMATOLOGIA)
    const insideMedcurso = getVisibleNotionNodes(tree, { currentFolderId: ID_MEDCURSO });
    assert.deepEqual(
      new Set(insideMedcurso.map((n) => n.title)),
      new Set(["PEDIATRIA", "REUMATOLOGIA"])
    );

    // Dentro de PEDIATRIA: APENAS Nível 1 (PED 5 e Icterícia Neonatal) — nunca Classificação/Conduta/Escore
    const insidePed = getVisibleNotionNodes(tree, { currentFolderId: ID_PEDIATRIA });
    const pedTitles = insidePed.map((n) => n.title);
    assert.deepEqual(
      new Set(pedTitles),
      new Set(["PED 5 - Bronquiolite e Sibilância", "Icterícia Neonatal e Aleitamento"])
    );
    assert.ok(!pedTitles.includes("Classificação de Gravidade"));
    assert.ok(!pedTitles.includes("Conduta na Emergência"));
    assert.ok(!pedTitles.includes("Escore de Wood-Downes"));

    // Ao entrar no resumo PED 5: exibe Nível 2 (Classificação e Conduta), sem misturar Nível 3 solto
    const insidePed5 = getVisibleNotionNodes(tree, { currentFolderId: ID_PED5 });
    assert.deepEqual(
      new Set(insidePed5.map((n) => n.title)),
      new Set(["Classificação de Gravidade", "Conduta na Emergência"])
    );
    const sub1 = insidePed5.find((n) => n.id === ID_PED5_SUB1)!;
    assert.equal(sub1.directChildrenCount, 1);
    assert.equal(sub1.directChildren[0].title, "Escore de Wood-Downes");
  });

  it("gera breadcrumb navegável completo (Todas as Áreas › MEDCURSO › PEDIATRIA) e busca global com caminho completo", () => {
    const tree = buildNotionTree(makeHierarchicalSamplePages());

    const rootCrumb = getNotionBreadcrumb(tree, null);
    assert.deepEqual(rootCrumb, [{ id: null, title: "Todas as Áreas" }]);

    const pedCrumb = getNotionBreadcrumb(tree, ID_PEDIATRIA);
    assert.deepEqual(pedCrumb, [
      { id: null, title: "Todas as Áreas" },
      { id: normalizeNotionId(ID_MEDCURSO), title: "MEDCURSO" },
      { id: normalizeNotionId(ID_PEDIATRIA), title: "PEDIATRIA" },
    ]);

    const ped5Crumb = getNotionBreadcrumb(tree, ID_PED5);
    assert.equal(ped5Crumb.map((c) => c.title).join(" › "), "Todas as Áreas › MEDCURSO › PEDIATRIA › PED 5 - Bronquiolite e Sibilância");

    // Busca global pesquisa em todos os níveis (inclusive Nível 3) e expõe o caminho completo
    const searchRes = getVisibleNotionNodes(tree, { query: "wood-downes" });
    assert.equal(searchRes.length, 1);
    assert.equal(searchRes[0].title, "Escore de Wood-Downes");
    assert.equal(
      searchRes[0].pathLabel,
      "MEDCURSO › PEDIATRIA › PED 5 - Bronquiolite e Sibilância › Classificação de Gravidade"
    );
  });

  it("detecta siglas e mantém persistência de recentes, formatadas e formatação de data", () => {
    assert.equal(detectNotionSpecialty("CAR 3 - SCA"), "Cardiologia");
    assert.equal(extractModuleBadge("CAR 3 - Síndromes Coronarianas"), "CAR 3");
    assert.equal(extractModuleBadge("Checklist Geral"), null);

    const storage = new MemoryLibraryStorage();
    const samples = makeHierarchicalSamplePages().slice(6, 11);
    for (const p of samples) {
      recordRecentNotionPage(p, storage, 4, "2026-12-15T20:00:00.000Z");
    }
    let recents = loadRecentNotionPages(storage);
    assert.equal(recents.length, 4);
    assert.equal(recents[0].id, samples[4].id);

    recordRecentNotionPage(samples[2], storage, 4, "2026-12-15T21:00:00.000Z");
    recents = loadRecentNotionPages(storage);
    assert.equal(recents.length, 4);
    assert.equal(recents[0].id, samples[2].id);
    assert.ok(storage.getItem(RECENT_NOTION_PAGES_KEY));

    markNotionPageFormatted(ID_PED5, storage);
    const fmt = loadFormattedNotionIds(storage);
    assert.ok(fmt.has(normalizeNotionId(ID_PED5)));

    const now = new Date(2026, 11, 15, 22, 0, 0);
    const todayIso = new Date(2026, 11, 15, 14, 35, 0).toISOString();
    assert.equal(formatNotionEditedTime(todayIso, now), "Hoje · 14:35");
  });

  it("garante UI limpa estilo Notion com lista compacta, breadcrumb, pin de início e sem hashes/botões repetidos", () => {
    const rootDir = resolve(import.meta.dirname, "..");
    const browserSrc = readFileSync(resolve(rootDir, "src/components/NotionLibraryBrowser.tsx"), "utf8");
    const notionPageSrc = readFileSync(resolve(rootDir, "src/pages/NotionPage.tsx"), "utf8");
    const apiSrc = readFileSync(resolve(rootDir, "src/lib/api.ts"), "utf8");

    assert.doesNotMatch(browserSrc, /<select\b/);
    assert.doesNotMatch(browserSrc, /buildSpecialtyChips/);
    assert.doesNotMatch(browserSrc, /Somente Resumos/);
    assert.doesNotMatch(browserSrc, /Abrir página/);
    assert.doesNotMatch(browserSrc, /shortId/);
    assert.doesNotMatch(browserSrc, /accentBar/);

    assert.match(browserSrc, /py-2\.5 px-3\.5/);
    assert.match(browserSrc, /divide-y/);
    assert.match(browserSrc, /aria-label="Breadcrumb"/);
    assert.match(browserSrc, /Ler\/Editar este resumo/);
    assert.match(browserSrc, /PINNED_HOME_KEY/);
    assert.match(browserSrc, /api\.notionChildren/);

    assert.match(notionPageSrc, /Tentar novamente/);
    assert.match(notionPageSrc, /Subpáginas vinculadas/);
    assert.match(apiSrc, /\/api\/notion\/children/);
    assert.match(apiSrc, /60000/);
  });
});
