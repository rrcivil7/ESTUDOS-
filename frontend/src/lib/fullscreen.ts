export const FOCUS_MODE_STORAGE_KEY = "estudos_focus_mode";

export type PlatformKind = "ios" | "android" | "desktop";

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export interface FullscreenElementLike {
  requestFullscreen?: (options?: { navigationUI?: "hide" | "show" | "auto" }) => Promise<void> | void;
  webkitRequestFullscreen?: () => Promise<void> | void;
  classList?: {
    toggle(token: string, force?: boolean): boolean | void;
  };
}

export interface FullscreenDocLike {
  fullscreenElement?: unknown;
  webkitFullscreenElement?: unknown;
  fullscreenEnabled?: boolean;
  webkitFullscreenEnabled?: boolean;
  documentElement?: FullscreenElementLike | null;
  exitFullscreen?: () => Promise<void> | void;
  webkitExitFullscreen?: () => Promise<void> | void;
}

export interface WindowDisplayLike {
  matchMedia?: (query: string) => { matches: boolean };
  navigator?: {
    userAgent?: string;
    maxTouchPoints?: number;
    standalone?: boolean;
  };
}

function getSafeStorage(): StorageLike | null {
  try {
    if (typeof globalThis !== "undefined" && "localStorage" in globalThis && globalThis.localStorage) {
      return globalThis.localStorage;
    }
  } catch {
    // storage indisponivel
  }
  return null;
}

export function detectPlatform(ua?: string, maxTouchPoints?: number): PlatformKind {
  const nav = typeof navigator !== "undefined" ? navigator : undefined;
  const agent = ua ?? nav?.userAgent ?? "";
  const touchPoints = maxTouchPoints ?? nav?.maxTouchPoints ?? 0;

  if (/iPhone|iPad|iPod/i.test(agent)) return "ios";
  if (/Macintosh/i.test(agent) && touchPoints > 1) return "ios";
  if (/Android/i.test(agent)) return "android";
  return "desktop";
}

export function isDisplayModeStandalone(win?: WindowDisplayLike | null): boolean {
  const target = win ?? (typeof window !== "undefined" ? (window as unknown as WindowDisplayLike) : null);
  if (!target) return false;

  try {
    if (target.navigator?.standalone === true) return true;
    if (typeof target.matchMedia === "function") {
      if (target.matchMedia("(display-mode: fullscreen)").matches) return true;
      if (target.matchMedia("(display-mode: standalone)").matches) return true;
    }
  } catch {
    // ignora falha de matchMedia
  }
  return false;
}

export function getFullscreenElement(
  doc: FullscreenDocLike | null = typeof document !== "undefined" ? (document as unknown as FullscreenDocLike) : null
): unknown {
  if (!doc) return null;
  return doc.fullscreenElement ?? doc.webkitFullscreenElement ?? null;
}

export function isBrowserFullscreen(doc?: FullscreenDocLike | null): boolean {
  return Boolean(getFullscreenElement(doc));
}

export function canUseFullscreenApi(
  doc: FullscreenDocLike | null = typeof document !== "undefined" ? (document as unknown as FullscreenDocLike) : null
): boolean {
  if (!doc) return false;
  const el = doc.documentElement;
  const hasMethod =
    typeof el?.requestFullscreen === "function" || typeof el?.webkitRequestFullscreen === "function";
  if (!hasMethod) return false;
  if (doc.fullscreenEnabled === false && !doc.webkitFullscreenEnabled) return false;
  return true;
}

export async function requestBrowserFullscreen(
  doc: FullscreenDocLike | null = typeof document !== "undefined" ? (document as unknown as FullscreenDocLike) : null
): Promise<boolean> {
  if (!doc || !doc.documentElement) return false;
  const el = doc.documentElement;

  if (typeof el.requestFullscreen === "function") {
    try {
      await el.requestFullscreen({ navigationUI: "hide" });
      return true;
    } catch {
      try {
        await el.requestFullscreen();
        return true;
      } catch {
        return false;
      }
    }
  }

  if (typeof el.webkitRequestFullscreen === "function") {
    try {
      await el.webkitRequestFullscreen();
      return true;
    } catch {
      return false;
    }
  }

  return false;
}

export async function exitBrowserFullscreen(
  doc: FullscreenDocLike | null = typeof document !== "undefined" ? (document as unknown as FullscreenDocLike) : null
): Promise<boolean> {
  if (!doc || !getFullscreenElement(doc)) return false;

  if (typeof doc.exitFullscreen === "function") {
    try {
      await doc.exitFullscreen();
      return true;
    } catch {
      return false;
    }
  }

  if (typeof doc.webkitExitFullscreen === "function") {
    try {
      await doc.webkitExitFullscreen();
      return true;
    } catch {
      return false;
    }
  }

  return false;
}

export function loadSavedFocusMode(storage: StorageLike | null = getSafeStorage()): boolean {
  try {
    return storage?.getItem(FOCUS_MODE_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function persistFocusMode(active: boolean, storage: StorageLike | null = getSafeStorage()): void {
  try {
    storage?.setItem(FOCUS_MODE_STORAGE_KEY, active ? "1" : "0");
  } catch {
    // ignora falha de quota
  }
}

export function applyFocusModeToDocument(
  active: boolean,
  root: FullscreenElementLike | null = typeof document !== "undefined"
    ? (document.documentElement as unknown as FullscreenElementLike)
    : null
): void {
  root?.classList?.toggle("app-focus-mode", active);
}
