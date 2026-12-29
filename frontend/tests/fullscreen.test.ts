import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  applyFocusModeToDocument,
  canUseFullscreenApi,
  detectPlatform,
  exitBrowserFullscreen,
  FOCUS_MODE_STORAGE_KEY,
  isBrowserFullscreen,
  isDisplayModeStandalone,
  loadSavedFocusMode,
  persistFocusMode,
  requestBrowserFullscreen,
  type FullscreenDocLike,
  type StorageLike,
} from "../src/lib/fullscreen.ts";

class MemoryStorage implements StorageLike {
  private map = new Map<string, string>();
  getItem(key: string): string | null {
    return this.map.has(key) ? this.map.get(key)! : null;
  }
  setItem(key: string, value: string): void {
    this.map.set(key, value);
  }
}

describe("fullscreen — detecção de plataforma e modo app", () => {
  it("detectPlatform identifica iOS (incluindo iPadOS), Android e Desktop", () => {
    assert.equal(detectPlatform("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)", 5), "ios");
    assert.equal(detectPlatform("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 5), "ios");
    assert.equal(detectPlatform("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 0), "desktop");
    assert.equal(detectPlatform("Mozilla/5.0 (Linux; Android 14; Pixel 8)", 5), "android");
    assert.equal(detectPlatform("Mozilla/5.0 (X11; Linux x86_64)", 0), "desktop");
  });

  it("isDisplayModeStandalone reconhece standalone, fullscreen e navigator.standalone", () => {
    assert.equal(
      isDisplayModeStandalone({
        navigator: { standalone: true },
      }),
      true
    );
    assert.equal(
      isDisplayModeStandalone({
        matchMedia: (q) => ({ matches: q === "(display-mode: fullscreen)" }),
      }),
      true
    );
    assert.equal(
      isDisplayModeStandalone({
        matchMedia: (q) => ({ matches: q === "(display-mode: standalone)" }),
      }),
      true
    );
    assert.equal(
      isDisplayModeStandalone({
        matchMedia: () => ({ matches: false }),
        navigator: { standalone: false },
      }),
      false
    );
  });
});

describe("fullscreen — Fullscreen API e fallback", () => {
  it("canUseFullscreenApi respeita disponibilidade e flag fullscreenEnabled", () => {
    assert.equal(canUseFullscreenApi(null), false);
    assert.equal(canUseFullscreenApi({ documentElement: {}, fullscreenEnabled: false }), false);
    assert.equal(
      canUseFullscreenApi({
        documentElement: { requestFullscreen: async () => {} },
        fullscreenEnabled: true,
      }),
      true
    );
    assert.equal(
      canUseFullscreenApi({
        documentElement: { webkitRequestFullscreen: () => {} },
        webkitFullscreenEnabled: true,
      }),
      true
    );
  });

  it("requestBrowserFullscreen usa navigationUI: hide e faz fallback sem opções", async () => {
    const calls: unknown[] = [];
    const doc: FullscreenDocLike = {
      documentElement: {
        requestFullscreen: async (opts) => {
          calls.push(opts ?? "no-opts");
          if (opts) throw new Error("options unsupported");
        },
      },
    };
    const ok = await requestBrowserFullscreen(doc);
    assert.equal(ok, true);
    assert.deepEqual(calls, [{ navigationUI: "hide" }, "no-opts"]);
  });

  it("exitBrowserFullscreen só chama exit quando há elemento em fullscreen", async () => {
    let exited = 0;
    const inactiveDoc: FullscreenDocLike = {
      fullscreenElement: null,
      exitFullscreen: async () => {
        exited += 1;
      },
    };
    assert.equal(isBrowserFullscreen(inactiveDoc), false);
    assert.equal(await exitBrowserFullscreen(inactiveDoc), false);
    assert.equal(exited, 0);

    const activeDoc: FullscreenDocLike = {
      fullscreenElement: {},
      exitFullscreen: async () => {
        exited += 1;
      },
    };
    assert.equal(isBrowserFullscreen(activeDoc), true);
    assert.equal(await exitBrowserFullscreen(activeDoc), true);
    assert.equal(exited, 1);
  });
});

describe("fullscreen — persistência e classe do modo foco", () => {
  it("persiste e carrega estado de foco em estudos_focus_mode", () => {
    const storage = new MemoryStorage();
    assert.equal(FOCUS_MODE_STORAGE_KEY, "estudos_focus_mode");
    assert.equal(loadSavedFocusMode(storage), false);

    persistFocusMode(true, storage);
    assert.equal(loadSavedFocusMode(storage), true);

    persistFocusMode(false, storage);
    assert.equal(loadSavedFocusMode(storage), false);
  });

  it("applyFocusModeToDocument alterna classe app-focus-mode no root", () => {
    const toggled: Array<{ token: string; force?: boolean }> = [];
    const mockRoot = {
      classList: {
        toggle(token: string, force?: boolean) {
          toggled.push({ token, force });
          return Boolean(force);
        },
      },
    };

    applyFocusModeToDocument(true, mockRoot);
    applyFocusModeToDocument(false, mockRoot);
    assert.deepEqual(toggled, [
      { token: "app-focus-mode", force: true },
      { token: "app-focus-mode", force: false },
    ]);
  });
});
