import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it } from "node:test";

import {
  buildSpecialtyChips,
  detectNotionSpecialty,
  enrichNotionPages,
  extractModuleBadge,
  filterAndSortNotionPages,
  formatNotionEditedTime,
  loadFormattedNotionIds,
  loadRecentNotionPages,
  markNotionPageFormatted,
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

function makeSamplePages(): NotionPageSummary[] {
  return [
    {
      id: "11111111-1111-1111-1111-111111111111",
      title: "MEDCURSO",
      url: "https://notion.so/1111",
      last_edited_time: "2026-12-15T10:00:00.000Z",
      icon: "📁",
      parent_type: "workspace",
    },
    {
      id: "22222222-2222-2222-2222-222222222222",
      title: "PEDIATRIA",
      url: "https://notion.so/2222",
      last_edited_time: "2026-12-15T09:00:00.000Z",
      parent_id: "11111111-1111-1111-1111-111111111111",
      parent_type: "page_id",
      parent_title: "MEDCURSO",
    },
    {
      id: "33333333-3333-3333-3333-333333333333",
      title: "MEDGRUPO",
      url: "https://notion.so/3333",
      last_edited_time: "2026-12-14T08:00:00.000Z",
      parent_type: "workspace",
    },
    {
      id: "aaaa1111-1111-1111-1111-111111111111",
      title: "CAR 3 - Síndromes Coronarianas (Formatada)",
      url: "https://notion.so/aaaa1111",
      last_edited_time: "2026-12-15T18:30:00.000Z",
      icon: "🫀",
      parent_id: "11111111-1111-1111-1111-111111111111",
      parent_type: "page_id",
      parent_title: "MEDCURSO",
    },
    {
      id: "bbbb2222-2222-2222-2222-222222222222",
      title: "GAS 2 - Doença Inflamatória Intestinal",
      url: "https://notion.so/bbbb2222",
      last_edited_time: "2026-12-14T15:00:00.000Z",
      parent_id: "11111111-1111-1111-1111-111111111111",
      parent_type: "page_id",
      parent_title: "MEDCURSO",
    },
    {
      id: "cccc3333-3333-3333-3333-333333333333",
      title: "Icterícia Neonatal e Aleitamento",
      url: "https://notion.so/cccc3333",
      last_edited_time: "2026-12-15T12:00:00.000Z",
      parent_id: "22222222-2222-2222-2222-222222222222",
      parent_type: "page_id",
      parent_title: "",
    },
    {
      id: "dddd4444-4444-4444-4444-444444444444",
      title: "REU 1 - Artrite Reumatoide",
      url: "https://notion.so/dddd4444",
      last_edited_time: "2026-12-10T10:00:00.000Z",
    },
    {
      id: "eeee5555-5555-5555-5555-555555555555",
      title: "END 2 - Tireoidopatias",
      url: "https://notion.so/eeee5555",
      last_edited_time: "2026-12-11T10:00:00.000Z",
    },
    {
      id: "ffff6666-6666-6666-6666-666666666666",
      title: "ORT 1 - Fraturas da Infância",
      url: "https://notion.so/ffff6666",
      last_edited_time: "2026-12-09T10:00:00.000Z",
    },
    {
      id: "77771111-1111-1111-1111-111111111111",
      title: "DER 1 - Dermatoses Bolhosas",
      url: "https://notion.so/77771111",
      last_edited_time: "2026-12-08T10:00:00.000Z",
    },
    {
      id: "88881111-1111-1111-1111-111111111111",
      title: "Checklist Geral da Prova",
      url: "https://notion.so/88881111",
      last_edited_time: "2026-12-07T10:00:00.000Z",
    },
  ];
}

describe("notionLibrary — categorização por especialidade, pastas vs resumos e recentes", () => {
  it("detecta especialidade pelo prefixo/título ou página-pai e extrai siglas", () => {
    assert.equal(detectNotionSpecialty("CAR 3 - SCA"), "Cardiologia");
    assert.equal(detectNotionSpecialty("GAS 2 - DRGE"), "Gastro");
    assert.equal(detectNotionSpecialty("REU 1 - Lúpus"), "Reumato");
    assert.equal(detectNotionSpecialty("END 3 - Diabetes Mellitus"), "Endócrino");
    assert.equal(detectNotionSpecialty("Bronquiolite Viral Aguda", "PEDIATRIA"), "Pediatria");
    assert.equal(detectNotionSpecialty("ORT 2 - Luxação de Quadril"), "Ortopedia");
    assert.equal(detectNotionSpecialty("DER 1 - Psoríase"), "Dermatologia");
    assert.equal(detectNotionSpecialty("Anotações Diversas"), "Outros");

    assert.equal(extractModuleBadge("CAR 3 - Síndromes Coronarianas"), "CAR 3");
    assert.equal(extractModuleBadge("gas-2: Hepatites"), "GAS 2");
    assert.equal(extractModuleBadge("Checklist Geral"), null);
  });

  it("oculta pastas-mãe em 'Somente Resumos' e exibe ao ativar 'Mostrar Pastas'", () => {
    const enriched = enrichNotionPages(makeSamplePages());

    const onlySummaries = filterAndSortNotionPages(enriched, { showFolders: false });
    const titlesOnly = onlySummaries.map((p) => p.title);
    assert.ok(!titlesOnly.includes("MEDCURSO"));
    assert.ok(!titlesOnly.includes("MEDGRUPO"));
    assert.ok(!titlesOnly.includes("PEDIATRIA"));
    assert.equal(onlySummaries.length, 8);

    // O resumo filho de PEDIATRIA resolveu parent_title mesmo sem vir preenchido e herdou Pediatria
    const pedSummary = onlySummaries.find((p) => p.title.includes("Icterícia Neonatal"))!;
    assert.equal(pedSummary.resolvedParentTitle, "PEDIATRIA");
    assert.equal(pedSummary.specialty, "Pediatria");

    const withFolders = filterAndSortNotionPages(enriched, { showFolders: true });
    assert.equal(withFolders.length, 11);
    assert.ok(withFolders.some((p) => p.title === "MEDGRUPO" && p.isFolder));

    const chipsSummaries = buildSpecialtyChips(enriched, false);
    assert.equal(chipsSummaries[0].id, "Todas");
    assert.equal(chipsSummaries[0].count, 8);
    assert.equal(chipsSummaries.find((c) => c.id === "Cardiologia")?.count, 1);
    assert.equal(chipsSummaries.find((c) => c.id === "Outros")?.count, 1);
  });

  it("filtra por busca, especialidade, diferencia duplicatas e ordena por recente ou A-Z", () => {
    const pages = [
      ...makeSamplePages(),
      {
        id: "99990000-0000-0000-0000-000000000001",
        title: "Checklist Geral da Prova",
        url: "https://notion.so/9999",
        last_edited_time: "2026-12-15T19:00:00.000Z",
        parent_title: "MEDGRUPO",
      },
    ];
    const enriched = enrichNotionPages(pages);

    // Duplicatas identificadas com shortId distinto
    const dups = enriched.filter((p) => p.title === "Checklist Geral da Prova");
    assert.equal(dups.length, 2);
    assert.ok(dups.every((d) => d.isDuplicateTitle));
    assert.notEqual(dups[0].shortId, dups[1].shortId);

    // Ordenação por edição mais recente primeiro
    const byRecent = filterAndSortNotionPages(enriched, { showFolders: false, sortBy: "recent" });
    assert.equal(byRecent[0].title, "Checklist Geral da Prova");
    assert.equal(byRecent[0].resolvedParentTitle, "MEDGRUPO");
    assert.equal(byRecent[1].title, "CAR 3 - Síndromes Coronarianas (Formatada)");
    assert.equal(byRecent[1].isFormatted, true);

    // Busca em tempo real por sigla sem acento
    const gasSearch = filterAndSortNotionPages(enriched, {
      query: "gas 2 inflamatoria",
      showFolders: false,
    });
    assert.equal(gasSearch.length, 1);
    assert.equal(gasSearch[0].moduleBadge, "GAS 2");

    // Ordenação alfabética A-Z
    const byTitle = filterAndSortNotionPages(enriched, { showFolders: false, sortBy: "title" });
    assert.equal(byTitle[0].title, "CAR 3 - Síndromes Coronarianas (Formatada)");
  });

  it("persiste até 4 páginas recentes sem duplicar e rastreia páginas formatadas em localStorage", () => {
    const storage = new MemoryLibraryStorage();
    const samples = makeSamplePages().slice(3, 8); // 5 resumos

    for (const p of samples) {
      recordRecentNotionPage(p, storage, 4, "2026-12-15T20:00:00.000Z");
    }
    let recents = loadRecentNotionPages(storage);
    assert.equal(recents.length, 4);
    assert.equal(recents[0].id, samples[4].id);

    // Reabrir um item já presente move para o topo sem duplicar
    recordRecentNotionPage(samples[2], storage, 4, "2026-12-15T21:00:00.000Z");
    recents = loadRecentNotionPages(storage);
    assert.equal(recents.length, 4);
    assert.equal(recents[0].id, samples[2].id);
    assert.ok(storage.getItem(RECENT_NOTION_PAGES_KEY));

    markNotionPageFormatted("aaaa1111-1111-1111-1111-111111111111", storage);
    const fmt = loadFormattedNotionIds(storage);
    assert.ok(fmt.has("aaaa1111111111111111111111111111"));

    const now = new Date(2026, 11, 15, 22, 0, 0);
    const todayIso = new Date(2026, 11, 15, 14, 35, 0).toISOString();
    assert.equal(formatNotionEditedTime(todayIso, now), "Hoje · 14:35");
  });

  it("garante tela principal sem <select>/UUID exposto e transição limpa para leitura/edição", () => {
    const rootDir = resolve(import.meta.dirname, "..");
    const browserSrc = readFileSync(resolve(rootDir, "src/components/NotionLibraryBrowser.tsx"), "utf8");
    const notionPageSrc = readFileSync(resolve(rootDir, "src/pages/NotionPage.tsx"), "utf8");

    assert.doesNotMatch(browserSrc, /<select\b/);
    assert.match(browserSrc, /Colar link\/ID/);
    assert.match(browserSrc, /Somente Resumos/);
    assert.match(browserSrc, /Mostrar Pastas/);
    assert.match(browserSrc, /grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3/);
    assert.match(browserSrc, /Recentes/);

    assert.match(notionPageSrc, /<span>Biblioteca<\/span>/);
    assert.match(notionPageSrc, /Trocar resumo/);
    assert.match(notionPageSrc, /max-w-3xl/);
    // Aba optimize usa NotionLibraryBrowser e não tem mais "Carregar página" ou <select> para páginas
    assert.doesNotMatch(notionPageSrc, /Carregar página/);
    assert.doesNotMatch(notionPageSrc, /Ou cole URL \/ ID da página/);
  });
});
