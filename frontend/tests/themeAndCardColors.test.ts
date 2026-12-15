import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { normalizeCardHtmlForTheme, normalizeInlineColorsForDarkMode } from "../src/lib/cardTheme.ts";
import {
  applyThemeToDocument,
  persistTheme,
  resolveInitialTheme,
  THEME_STORAGE_KEY,
  toggleThemeMode,
  type DocumentRootLike,
  type ThemeStorageLike,
} from "../src/lib/theme.ts";

class MemoryThemeStorage implements ThemeStorageLike {
  private map = new Map<string, string>();
  getItem(key: string): string | null {
    return this.map.has(key) ? this.map.get(key)! : null;
  }
  setItem(key: string, value: string): void {
    this.map.set(key, value);
  }
}

function makeMockRoot(): DocumentRootLike & { isDark: boolean } {
  const classes = new Set<string>();
  const root = {
    isDark: false,
    classList: {
      toggle(token: string, force?: boolean) {
        if (force === undefined) {
          if (classes.has(token)) classes.delete(token);
          else classes.add(token);
        } else if (force) {
          classes.add(token);
        } else {
          classes.delete(token);
        }
        root.isDark = classes.has("dark");
        return classes.has(token);
      },
    },
    style: { colorScheme: "" },
  };
  return root;
}

describe("theme — persistência em estudos_theme e anti-FOUC", () => {
  it("resolveInitialTheme prioriza estudos_theme salvo e faz fallback para prefers-color-scheme", () => {
    const storage = new MemoryThemeStorage();
    assert.equal(THEME_STORAGE_KEY, "estudos_theme");

    // Sem chave salva: usa prefers-color-scheme
    assert.equal(resolveInitialTheme(storage, true), "dark");
    assert.equal(resolveInitialTheme(storage, false), "light");

    // Valor inválido cai no fallback do sistema
    storage.setItem(THEME_STORAGE_KEY, "sepia");
    assert.equal(resolveInitialTheme(storage, true), "dark");

    // Valor explícito salvo vence o sistema
    persistTheme("light", storage);
    assert.equal(resolveInitialTheme(storage, true), "light");

    persistTheme("dark", storage);
    assert.equal(resolveInitialTheme(storage, false), "dark");
  });

  it("toggleThemeMode alterna entre light e dark, persiste em estudos_theme e sincroniza <html>", () => {
    const storage = new MemoryThemeStorage();
    const root = makeMockRoot();

    const first = toggleThemeMode("light", storage, root);
    assert.equal(first, "dark");
    assert.equal(storage.getItem(THEME_STORAGE_KEY), "dark");
    assert.equal(root.isDark, true);
    assert.equal(root.style.colorScheme, "dark");

    const second = toggleThemeMode(first, storage, root);
    assert.equal(second, "light");
    assert.equal(storage.getItem(THEME_STORAGE_KEY), "light");
    assert.equal(root.isDark, false);
    assert.equal(root.style.colorScheme, "light");

    applyThemeToDocument("dark", root);
    assert.equal(root.isDark, true);
    assert.equal(root.style.colorScheme, "dark");
  });
});

describe("cardTheme — normalização de cores inline no modo escuro", () => {
  it("converte fundos claros hardcoded preservando diferenciação azul, vermelho e quadros neutros", () => {
    const sample = [
      '<div style="background: #fff; color: #000; border: 1px solid #e2e8f0">',
      '  <div style="background-color: #e8f4fd; color: #1e293b">▸ Bloco azul</div>',
      '  <div style="background-color: #fef2f2; color: #333">▸ Bloco vermelho</div>',
      '  <div style="background-color: #f8fafc; color: #222">Quadro inferior 1</div>',
      '  <div style="background: rgb(255, 255, 255); color: rgb(0, 0, 0)">Quadro 2</div>',
      '  <div style="background-color: #f1f5f9; color: #111">Quadro 3</div>',
      "</div>",
    ].join("\n");

    const darkHtml = normalizeInlineColorsForDarkMode(sample);

    // Fundos claros originais foram convertidos
    assert.ok(!/#fff\b/i.test(darkHtml));
    assert.ok(!/#e8f4fd/i.test(darkHtml));
    assert.ok(!/#fef2f2/i.test(darkHtml));
    assert.ok(!/#f8fafc/i.test(darkHtml));
    assert.ok(!/#f1f5f9/i.test(darkHtml));
    assert.ok(!/rgb\(255,\s*255,\s*255\)/i.test(darkHtml));

    // Textos escuros originais foram convertidos para #F0F6FC / #D1D9E0
    assert.ok(!/#000\b/i.test(darkHtml));
    assert.ok(!/#111\b/i.test(darkHtml));
    assert.ok(!/#222\b/i.test(darkHtml));
    assert.ok(!/#333\b/i.test(darkHtml));
    assert.ok(!/#1e293b/i.test(darkHtml));
    assert.ok(!/rgb\(0,\s*0,\s*0\)/i.test(darkHtml));
    assert.ok(darkHtml.includes("#F0F6FC"));
    assert.ok(darkHtml.includes("#D1D9E0"));

    // Diferenciação semântica preservada: azul (#13263E), vermelho (#2D161C), quadro elevado (#1F2630), base (#161B22)
    assert.ok(darkHtml.includes("#13263E"));
    assert.ok(darkHtml.includes("#2D161C"));
    assert.ok(darkHtml.includes("#1F2630"));
    assert.ok(darkHtml.includes("#161B22"));

    // Marcadores ▸ preservados
    assert.ok(darkHtml.includes("▸ Bloco azul"));
    assert.ok(darkHtml.includes("▸ Bloco vermelho"));
  });

  it("mantém o modo claro original 100% intacto e preserva sanitização contra XSS", () => {
    const rawCard =
      '<div onclick="alert(1)" style="background-color: #ffffff; color: #1e293b">' +
      '<div style="background: #e8f4fd">▸ Conduta</div>' +
      '<script>evil()</script><a href="javascript:xss()">link</a>' +
      "</div>";

    const lightResult = normalizeCardHtmlForTheme(rawCard, false);
    assert.ok(lightResult.includes("background-color: #ffffff"));
    assert.ok(lightResult.includes("color: #1e293b"));
    assert.ok(lightResult.includes("background: #e8f4fd"));
    assert.ok(lightResult.includes("▸ Conduta"));
    assert.ok(!lightResult.includes("<script"));
    assert.ok(!lightResult.includes("onclick="));
    assert.ok(!lightResult.includes("javascript:"));

    const darkResult = normalizeCardHtmlForTheme(rawCard, true);
    assert.ok(!darkResult.includes("#ffffff"));
    assert.ok(!darkResult.includes("#e8f4fd"));
    assert.ok(darkResult.includes("▸ Conduta"));
    assert.ok(!darkResult.includes("<script"));
    assert.ok(!darkResult.includes("onclick="));
    assert.ok(!darkResult.includes("javascript:"));
  });
});
