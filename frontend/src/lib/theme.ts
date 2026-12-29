export const THEME_STORAGE_KEY = "estudos_theme";

export type ThemeMode = "light" | "dark";

export interface ThemeStorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export interface DocumentRootLike {
  classList: {
    toggle(token: string, force?: boolean): boolean | void;
  };
  style: {
    colorScheme: string;
  };
}

function getSafeStorage(): ThemeStorageLike | null {
  try {
    if (typeof globalThis !== "undefined" && "localStorage" in globalThis && globalThis.localStorage) {
      return globalThis.localStorage;
    }
  } catch {
    // storage indisponivel
  }
  return null;
}

function getSystemPrefersDark(): boolean {
  try {
    if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
      return window.matchMedia("(prefers-color-scheme: dark)").matches;
    }
  } catch {
    // matchMedia indisponivel
  }
  return false;
}

export function resolveInitialTheme(
  storage: ThemeStorageLike | null = getSafeStorage(),
  prefersDark?: boolean
): ThemeMode {
  try {
    const saved = storage?.getItem(THEME_STORAGE_KEY);
    if (saved === "dark" || saved === "light") {
      return saved;
    }
  } catch {
    // ignora falha de leitura
  }
  const sysDark = typeof prefersDark === "boolean" ? prefersDark : getSystemPrefersDark();
  return sysDark ? "dark" : "light";
}

export function persistTheme(
  theme: ThemeMode,
  storage: ThemeStorageLike | null = getSafeStorage()
): ThemeMode {
  try {
    storage?.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // ignora falha de quota
  }
  return theme;
}

export function applyThemeToDocument(
  theme: ThemeMode,
  root: DocumentRootLike | null = typeof document !== "undefined" ? document.documentElement : null
): void {
  if (!root) return;
  const isDark = theme === "dark";
  root.classList.toggle("dark", isDark);
  root.style.colorScheme = isDark ? "dark" : "light";
  try {
    if (typeof document !== "undefined" && typeof document.querySelector === "function") {
      const meta = document.querySelector('meta[name="theme-color"]');
      if (meta) {
        meta.setAttribute("content", isDark ? "#0D1117" : "#F3F5F9");
      }
    }
  } catch {
    // ignora ambiente sem DOM completo
  }
}

export function toggleThemeMode(
  current: ThemeMode,
  storage: ThemeStorageLike | null = getSafeStorage(),
  root: DocumentRootLike | null = typeof document !== "undefined" ? document.documentElement : null
): ThemeMode {
  const next: ThemeMode = current === "dark" ? "light" : "dark";
  persistTheme(next, storage);
  applyThemeToDocument(next, root);
  return next;
}
