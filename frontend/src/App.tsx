import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  KeyRound,
  Layers,
  LogOut,
  Maximize2,
  Minimize2,
  Moon,
  Settings,
  Smartphone,
  Sun,
  Terminal,
} from "lucide-react";
import { AccountVaultModal } from "./components/AccountVaultModal";
import { AuthScreen } from "./components/AuthScreen";
import { ConsoleDevDrawer } from "./components/ConsoleDevDrawer";
import { FullscreenGuideModal, type BeforeInstallPromptEvent } from "./components/FullscreenGuideModal";
import { TokenUsageBadge } from "./components/TokenUsageBadge";
import { checkAnkiLocal } from "./lib/ankiLocal";
import { OFFLINE_CARD_SAVES_KEY, OFFLINE_OUTBOX_KEY } from "./lib/ankiReview";
import { api, ApiError, clearLocalConsoleCreds, loadSessionCreds, saveSessionCreds, type UserVault } from "./lib/api";
import {
  applyFocusModeToDocument,
  canUseFullscreenApi,
  detectPlatform,
  exitBrowserFullscreen,
  isBrowserFullscreen,
  isDisplayModeStandalone,
  loadSavedFocusMode,
  persistFocusMode,
  requestBrowserFullscreen,
} from "./lib/fullscreen";
import {
  clearLegacyPasswordStorage,
  clearStoredSession,
  configureSupabaseAuth,
  getStoredSession,
  getValidAccessToken,
  handleAuthCallbackFromUrl,
  signOutSupabase,
  startSessionKeepAlive,
} from "./lib/supabaseAuth";
import { applyThemeToDocument, resolveInitialTheme, toggleThemeMode, type ThemeMode } from "./lib/theme";
import { getTokenUsageTotals, subscribeTokenUsage } from "./lib/tokenUsageStore";
import type { AppConfig } from "./lib/types";
import { AnkiPage } from "./pages/AnkiPage";
import { HomePage } from "./pages/HomePage";
import { NotionPage } from "./pages/NotionPage";

type Tab = "home" | "notion" | "anki";
const FULLSCREEN_GUIDE_DISMISSED_KEY = "estudos_fs_guide_dismissed";

const DEFAULT_CFG: AppConfig = {
  tema: "light",
  cor_destaque: "#0284c7",
};

export function App() {
  const [booting, setBooting] = useState(true);
  const [bootError, setBootError] = useState("");
  const [locked, setLocked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [supabaseReady, setSupabaseReady] = useState(false);
  const [recoveryMode, setRecoveryMode] = useState(false);
  const [authError, setAuthError] = useState("");
  const [vault, setVault] = useState<UserVault | null>(null);
  const [vaultOpen, setVaultOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("home");
  const [visitedTabs, setVisitedTabs] = useState<Record<Tab, boolean>>({ home: true, notion: false, anki: false });
  const [notionSub, setNotionSub] = useState<"live" | "optimize" | "material">("live");
  const [consoleOpen, setConsoleOpen] = useState(false);
  const [gearOpen, setGearOpen] = useState(false);
  const [config, setConfig] = useState<AppConfig>(() => ({ ...DEFAULT_CFG, tema: resolveInitialTheme() }));
  const [pendingCount, setPendingCount] = useState(0);
  const [ankiStatus, setAnkiStatus] = useState({ online: false, label: "Anki offline" });
  const [prefill, setPrefill] = useState({ text: "", tag: "" });
  const [focusMode, setFocusMode] = useState<boolean>(() => loadSavedFocusMode());
  const [isBrowserFs, setIsBrowserFs] = useState<boolean>(() => isBrowserFullscreen());
  const [ankiSessionActive, setAnkiSessionActive] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);
  const [deferredInstallPrompt, setDeferredInstallPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [isStandalone, setIsStandalone] = useState<boolean>(() => isDisplayModeStandalone());
  const [tokenTotals, setTokenTotals] = useState(() => getTokenUsageTotals());
  const gearRef = useRef<HTMLDivElement | null>(null);
  const platform = detectPlatform();
  const prevBrowserFsRef = useRef<boolean>(isBrowserFullscreen());

  useEffect(() => {
    setVisitedTabs((prev) => (prev[tab] ? prev : { ...prev, [tab]: true }));
  }, [tab]);

  const dark = config.tema === "dark";

  useEffect(() => {
    applyThemeToDocument(dark ? "dark" : "light");
  }, [dark]);

  useEffect(() => {
    applyFocusModeToDocument(focusMode);
    persistFocusMode(focusMode);
  }, [focusMode]);

  useEffect(() => {
    return subscribeTokenUsage(() => {
      setTokenTotals({ ...getTokenUsageTotals() });
    });
  }, []);

  useEffect(() => {
    const syncFsState = () => {
      const nowFs = isBrowserFullscreen();
      setIsBrowserFs(nowFs);
      // Se o usuário saiu da tela cheia nativa (Esc / gesto do Android), sai também do modo foco.
      if (prevBrowserFsRef.current && !nowFs) {
        setFocusMode(false);
      }
      prevBrowserFsRef.current = nowFs;
    };

    const onBeforeInstall = (e: Event) => {
      e.preventDefault();
      setDeferredInstallPrompt(e as BeforeInstallPromptEvent);
    };

    const onAppInstalled = () => {
      setDeferredInstallPrompt(null);
      setIsStandalone(true);
      setGuideOpen(false);
    };

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && focusMode && !gearOpen && !vaultOpen && !consoleOpen && !guideOpen && !isBrowserFullscreen()) {
        // Permite sair do modo foco com Esc apenas quando nenhum modal/input está focado
        const active = document.activeElement;
        const isTyping =
          active instanceof HTMLElement &&
          (active.tagName === "INPUT" ||
            active.tagName === "TEXTAREA" ||
            active.tagName === "SELECT" ||
            active.isContentEditable);
        if (!isTyping) {
          setFocusMode(false);
        }
      }
    };

    document.addEventListener("fullscreenchange", syncFsState);
    document.addEventListener("webkitfullscreenchange", syncFsState);
    window.addEventListener("beforeinstallprompt", onBeforeInstall);
    window.addEventListener("appinstalled", onAppInstalled);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("fullscreenchange", syncFsState);
      document.removeEventListener("webkitfullscreenchange", syncFsState);
      window.removeEventListener("beforeinstallprompt", onBeforeInstall);
      window.removeEventListener("appinstalled", onAppInstalled);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [focusMode, gearOpen, vaultOpen, consoleOpen, guideOpen]);

  const toggleFullscreen = useCallback(async () => {
    setGearOpen(false);
    const currentlyActive = focusMode || isBrowserFullscreen();
    if (currentlyActive) {
      if (isBrowserFullscreen()) {
        await exitBrowserFullscreen();
      }
      setFocusMode(false);
      return;
    }

    const supported = canUseFullscreenApi();
    let enteredNative = false;
    if (supported) {
      enteredNative = await requestBrowserFullscreen();
      setIsBrowserFs(enteredNative || isBrowserFullscreen());
      prevBrowserFsRef.current = enteredNative || isBrowserFullscreen();
    }
    setFocusMode(true);

    // No iPhone Safari (sem API de fullscreen nativa), mostra o guia rápido uma vez se não estiver instalado.
    if (!enteredNative && !supported && !isStandalone && platform === "ios") {
      try {
        if (localStorage.getItem(FULLSCREEN_GUIDE_DISMISSED_KEY) !== "1") {
          setGuideOpen(true);
        }
      } catch {
        setGuideOpen(true);
      }
    }
  }, [focusMode, isStandalone, platform]);

  const handleTriggerInstall = useCallback(async () => {
    if (!deferredInstallPrompt) return;
    try {
      await deferredInstallPrompt.prompt();
      const choice = await deferredInstallPrompt.userChoice;
      if (choice.outcome === "accepted") {
        setIsStandalone(true);
        setGuideOpen(false);
      }
      setDeferredInstallPrompt(null);
    } catch {
      // ignora erro de prompt
    }
  }, [deferredInstallPrompt]);

  const handleDismissGuideForever = useCallback(() => {
    try {
      localStorage.setItem(FULLSCREEN_GUIDE_DISMISSED_KEY, "1");
    } catch {
      // ignora erro de storage
    }
    setGuideOpen(false);
  }, []);

  const refreshMeta = useCallback(async () => {
    try {
      const st = await api.getSystemStatus();
      setPendingCount(st.queue_counts.respostas + st.queue_counts.edicoes + st.queue_counts.novos);
    } catch {
      // ignora em boot bloqueado
    }
    setAnkiStatus(await checkAnkiLocal(loadSessionCreds().ankiUrl));
  }, []);

  const boot = useCallback(async () => {
    setBooting(true);
    setBootError("");
    setAuthError("");
    clearLegacyPasswordStorage();
    try {
      const h = await api.health();
      const supaUrl = h.supabase_url || "";
      const supaAnon = h.supabase_anon_key || "";
      const supaReady = Boolean(supaUrl && supaAnon);
      configureSupabaseAuth(supaUrl, supaAnon);
      setSupabaseReady(supaReady);
      setAuthRequired(h.auth_required);

      if (supaReady) {
        const cb = await handleAuthCallbackFromUrl();
        if (cb.error) {
          setAuthError(cb.error);
          setLocked(true);
          setBooting(false);
          return;
        }
        if (cb.isRecovery) {
          setRecoveryMode(true);
          setLocked(true);
          setBooting(false);
          return;
        }
      }

      if (h.auth_required) {
        let authenticated = false;
        if (supaReady) {
          const bearer = await getValidAccessToken();
          if (bearer) {
            authenticated = true;
          }
        }
        if (!authenticated) {
          setVault(null);
          setLocked(true);
          setBooting(false);
          return;
        }
      }

      try {
        const me = await api.getAuthMe();
        setVault(me);
      } catch (err) {
        if (h.auth_required) {
          const status = err instanceof ApiError ? err.status : 0;
          if (status === 401) {
            if (supaReady && getStoredSession()?.refresh_token) {
              const refreshed = await getValidAccessToken({ forceRefresh: true });
              if (refreshed) {
                try {
                  const meRetry = await api.getAuthMe();
                  setVault(meRetry);
                } catch (retryErr) {
                  const retryStatus = retryErr instanceof ApiError ? retryErr.status : 0;
                  if (retryStatus === 401) {
                    clearStoredSession();
                    setVault(null);
                    setAuthError((retryErr as Error).message);
                    setLocked(true);
                    setBooting(false);
                    return;
                  }
                  setBootError((retryErr as Error).message || "Não foi possível reconectar ao servidor.");
                  setBooting(false);
                  return;
                }
              } else {
                clearStoredSession();
                setVault(null);
                setAuthError((err as Error).message);
                setLocked(true);
                setBooting(false);
                return;
              }
            } else {
              clearStoredSession();
              setVault(null);
              setAuthError((err as Error).message);
              setLocked(true);
              setBooting(false);
              return;
            }
          } else {
            // Erro transitório (cold start, 502/503/504, sem rede): preserva a sessão salva.
            setBootError((err as Error).message || "Servidor temporariamente indisponível. Sua conta continua conectada.");
            setBooting(false);
            return;
          }
        }
      }

      setLocked(false);
      try {
        const cfg = await api.getConfig();
        const resolvedTheme = resolveInitialTheme();
        setConfig({
          ...DEFAULT_CFG,
          ...cfg,
          tema: resolvedTheme,
        });
      } catch {
        setConfig((c) => ({ ...DEFAULT_CFG, ...c, tema: resolveInitialTheme() }));
      }
      await refreshMeta();
    } catch (e) {
      setBootError((e as Error).message || "Sem conexão com o servidor. Sua conta continua conectada.");
    } finally {
      setBooting(false);
    }
  }, [refreshMeta]);

  useEffect(() => {
    void boot();
  }, [boot]);

  useEffect(() => {
    if (booting || locked || recoveryMode || !supabaseReady) return;
    return startSessionKeepAlive(() => {
      setVault(null);
      setLocked(true);
    });
  }, [booting, locked, recoveryMode, supabaseReady]);

  useEffect(() => {
    if (!gearOpen) return;
    const onDown = (e: MouseEvent) => {
      if (gearRef.current && !gearRef.current.contains(e.target as Node)) setGearOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setGearOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [gearOpen]);

  const toggleTheme = async () => {
    const currentTheme: ThemeMode = dark ? "dark" : "light";
    const nextTheme = toggleThemeMode(currentTheme);
    setConfig((c) => ({ ...c, tema: nextTheme }));
    try {
      await api.updateConfig({ tema: nextTheme });
    } catch {
      // ignora erro de rede ao salvar tema
    }
  };

  const handleLogout = async () => {
    setGearOpen(false);
    setVaultOpen(false);
    setConsoleOpen(false);
    await signOutSupabase();
    clearLocalConsoleCreds();
    try {
      // Preserva filas offline pendentes para evitar perda de respostas/edições ao sair sem rede.
      const preserveKeys = new Set([OFFLINE_OUTBOX_KEY, OFFLINE_CARD_SAVES_KEY]);
      for (let i = localStorage.length - 1; i >= 0; i--) {
        const k = localStorage.key(i);
        if (k && !preserveKeys.has(k) && (k.startsWith("estudos_v2_") || k.startsWith("estudos_"))) {
          localStorage.removeItem(k);
        }
      }
    } catch {
      // ignora erro de storage
    }
    saveSessionCreds({
      appPassword: "",
      geminiKeys: "",
      notionToken: "",
      notionParent: "",
      ankiUrl: "http://127.0.0.1:8765",
    });
    setVault(null);
    setRecoveryMode(false);
    setBootError("");
    setTab("home");
    setVisitedTabs({ home: true, notion: false, anki: false });
    setLocked(true);
  };

  if (booting) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-[#F3F5F9] text-sm text-slate-600 dark:bg-[#0D1117] dark:text-[#9BA3B0]">
        Carregando estação de estudos...
      </div>
    );
  }

  if (bootError && !recoveryMode && (!locked || Boolean(getStoredSession()))) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-[#F3F5F9] px-4 dark:bg-[#0D1117]">
        <div className="w-full max-w-md rounded-3xl border border-slate-200 bg-white p-6 text-slate-900 shadow-lg dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]">
          <div className="mb-3 flex items-center gap-2.5 text-sm font-bold">
            <AlertTriangle className="h-5 w-5 text-amber-500" />
            <span>Reconectando ao servidor</span>
          </div>
          <p className="text-xs leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
            {bootError} Sua sessão permanece salva neste dispositivo.
          </p>
          <button
            type="button"
            onClick={() => void boot()}
            className="mt-4 w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white transition hover:bg-sky-700"
          >
            Tentar novamente
          </button>
        </div>
      </div>
    );
  }

  if (locked || recoveryMode) {
    return (
      <AuthScreen
        supabaseReady={supabaseReady}
        recoveryMode={recoveryMode}
        initialError={authError || bootError}
        onAuthenticated={() => void boot()}
        onRecoveryComplete={() => {
          setRecoveryMode(false);
          void boot();
        }}
      />
    );
  }

  const isFullWidth = tab === "notion" && notionSub === "live";
  const creds = loadSessionCreds();
  const isAdmin = !vault || vault.plan === "admin" || vault.is_legacy_admin;
  const needsOwnGeminiKey = Boolean(
    vault && !vault.is_legacy_admin && !vault.can_use_server_keys && vault.gemini_keys_count === 0
  );
  const planBadge = isAdmin
    ? "Admin"
    : vault?.plan === "pro" && vault.plan_active
    ? "Pro"
    : "Grátis · BYOK";
  const effectiveNotionParent =
    vault && !vault.is_legacy_admin && vault.user_id !== "local-dev"
      ? vault.notion_db_id
      : creds.notionParent;

  const isFullscreenActive = focusMode || isBrowserFs;
  const showFloatingExit = isFullscreenActive && !(tab === "anki" && ankiSessionActive);
  const formattedMobileTokens =
    tokenTotals.total_tokens >= 1000
      ? `${(tokenTotals.total_tokens / 1000).toFixed(1)}k`
      : String(tokenTotals.total_tokens);

  return (
    <div className="flex min-h-[100dvh] w-full max-w-full flex-col overflow-x-clip bg-[#F3F5F9] text-[#0F172A] dark:bg-[#0D1117] dark:text-[#F0F6FC]">
      {!isFullscreenActive && (
        <header className="sticky top-0 z-30 border-b border-slate-200/90 bg-white/90 pt-[env(safe-area-inset-top)] backdrop-blur-md dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]/92">
          <div className="mx-auto flex w-full min-w-0 max-w-[1600px] items-center justify-between gap-1 py-1.5 pl-[max(0.5rem,env(safe-area-inset-left))] pr-[max(0.5rem,env(safe-area-inset-right))] sm:gap-3 sm:px-6 sm:py-2">
            <div className="flex shrink-0 items-center gap-2">
              <img src="/logo-mark.svg" alt="ESTUDOS" className="h-8 w-8 shrink-0 sm:h-9 sm:w-9" />
              <span className="hidden text-xs font-bold tracking-tight text-slate-900 sm:inline dark:text-[#F0F6FC]">
                ESTUDOS
              </span>
            </div>

            <nav className="flex min-w-0 shrink items-center gap-0.5 whitespace-nowrap rounded-xl border border-slate-200 bg-slate-100/80 p-0.5 sm:gap-1 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
              <button
                type="button"
                onClick={() => setTab("home")}
                className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold transition sm:gap-1.5 sm:px-3.5 sm:py-1.5 sm:text-xs ${
                  tab === "home"
                    ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:shadow-xs"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                Início
              </button>
              <button
                type="button"
                onClick={() => setTab("notion")}
                className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold transition sm:gap-1.5 sm:px-3.5 sm:py-1.5 sm:text-xs ${
                  tab === "notion"
                    ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:shadow-xs"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <BookOpen className="hidden h-3.5 w-3.5 text-sky-500 sm:inline" />
                Notion
              </button>
              <button
                type="button"
                onClick={() => setTab("anki")}
                className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold transition sm:gap-1.5 sm:px-3.5 sm:py-1.5 sm:text-xs ${
                  tab === "anki"
                    ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:shadow-xs"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <Layers className="hidden h-3.5 w-3.5 text-sky-500 sm:inline" />
                Anki
              </button>
            </nav>

            <div className="flex shrink-0 items-center gap-1 sm:gap-1.5">
              <button
                type="button"
                aria-label="Ativar tela cheia"
                title="Tela cheia / Modo foco"
                onClick={() => void toggleFullscreen()}
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900 sm:h-8 sm:w-8 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              >
                <Maximize2 className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
              </button>

              <button
                type="button"
                aria-label={dark ? "Ativar modo claro" : "Ativar modo escuro"}
                title={dark ? "Modo claro" : "Modo escuro"}
                onClick={toggleTheme}
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900 sm:h-8 sm:w-8 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              >
                {dark ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4" />}
              </button>

              <div className="hidden sm:block">
                <TokenUsageBadge />
              </div>

              <div className="relative shrink-0" ref={gearRef}>
                <button
                  type="button"
                  aria-label="Menu do sistema"
                  onClick={() => setGearOpen((v) => !v)}
                  className="relative inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900 sm:h-8 sm:w-8 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                >
                  <Settings className="h-4 w-4" />
                  <span
                    className={`absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full ring-2 ring-white dark:ring-[#0D1117] ${
                      needsOwnGeminiKey
                        ? "bg-amber-500"
                        : ankiStatus.online
                        ? "bg-emerald-500"
                        : pendingCount > 0
                        ? "bg-amber-500"
                        : "bg-slate-400"
                    }`}
                  />
                </button>

                {gearOpen && (
                  <div className="absolute right-0 mt-2 w-64 rounded-xl border border-slate-200 bg-white p-2 text-slate-800 shadow-xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]">
                    {vault && (
                      <>
                        <div className="px-2.5 py-1.5">
                          <div className="truncate text-xs font-semibold">{vault.email || "Conta conectada"}</div>
                          <div className="mt-1 inline-flex items-center rounded-full bg-sky-500/10 px-2 py-0.5 text-[10px] font-semibold text-sky-700 dark:bg-sky-500/20 dark:text-sky-300">
                            {planBadge}
                          </div>
                        </div>
                        <div className="my-1.5 h-px bg-slate-100 dark:bg-[rgba(240,246,252,0.12)]" />
                      </>
                    )}

                    <div className="space-y-1 px-2.5 py-1.5 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="text-slate-500 dark:text-[#9BA3B0]">Anki Desktop</span>
                        <span className="inline-flex items-center gap-1.5 font-medium">
                          <span className={`h-2 w-2 rounded-full ${ankiStatus.online ? "bg-emerald-500" : "bg-red-500"}`} />
                          {ankiStatus.label}
                        </span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-slate-500 dark:text-[#9BA3B0]">Fila pendente</span>
                        <span className="font-semibold tabular-nums">{pendingCount}</span>
                      </div>
                      <div className="flex items-center justify-between sm:hidden">
                        <span className="text-slate-500 dark:text-[#9BA3B0]">Tokens sessão</span>
                        <span className="font-semibold tabular-nums">
                          {formattedMobileTokens}
                          {tokenTotals.cost_usd > 0 ? ` · $${tokenTotals.cost_usd.toFixed(3)}` : " · Grátis"}
                        </span>
                      </div>
                    </div>

                    <div className="my-1.5 h-px bg-slate-100 dark:bg-[rgba(240,246,252,0.12)]" />

                    <button
                      type="button"
                      onClick={() => void toggleFullscreen()}
                      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                    >
                      <Maximize2 className="h-3.5 w-3.5 text-sky-500" />
                      <span>Modo tela cheia</span>
                    </button>

                    {!isStandalone && (
                      <button
                        type="button"
                        onClick={() => {
                          setGearOpen(false);
                          if (deferredInstallPrompt) {
                            void handleTriggerInstall();
                          } else {
                            setGuideOpen(true);
                          }
                        }}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                      >
                        <Smartphone className="h-3.5 w-3.5 text-sky-500" />
                        <span>{deferredInstallPrompt ? "Instalar app (sem barra)" : "Tela cheia no celular"}</span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => {
                        setGearOpen(false);
                        setVaultOpen(true);
                      }}
                      className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                    >
                      <span className="inline-flex items-center gap-2">
                        <KeyRound className="h-3.5 w-3.5 text-sky-500" />
                        <span>Chaves de API & Plano</span>
                      </span>
                      {needsOwnGeminiKey && <span className="h-2 w-2 rounded-full bg-amber-500" />}
                    </button>

                    {isAdmin && (
                      <button
                        type="button"
                        onClick={() => {
                          setGearOpen(false);
                          setConsoleOpen(true);
                        }}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                      >
                        <Terminal className="h-3.5 w-3.5 text-sky-500" />
                        <span>Console Dev</span>
                      </button>
                    )}

                    {authRequired && (
                      <>
                        <div className="my-1.5 h-px bg-slate-100 dark:bg-[rgba(240,246,252,0.12)]" />
                        <button
                          type="button"
                          onClick={() => void handleLogout()}
                          className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-red-600 transition hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/40"
                        >
                          <LogOut className="h-3.5 w-3.5" />
                          <span>Sair</span>
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        </header>
      )}

      {showFloatingExit && (
        <button
          type="button"
          onClick={() => void toggleFullscreen()}
          aria-label="Sair da tela cheia"
          title="Sair da tela cheia (Esc)"
          className="fixed right-[max(0.625rem,env(safe-area-inset-right))] top-[max(0.625rem,env(safe-area-inset-top))] z-40 inline-flex h-8 items-center gap-1 rounded-full border border-slate-300/80 bg-white/85 px-2.5 text-[11px] font-semibold text-slate-700 shadow-md backdrop-blur-md transition hover:bg-white hover:text-slate-950 active:scale-[0.95] dark:border-white/15 dark:bg-[#161B22]/80 dark:text-[#E6EDF3] dark:hover:bg-[#1F2630]"
        >
          <Minimize2 className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">Sair</span>
        </button>
      )}

      {!isFullscreenActive && needsOwnGeminiKey && (
        <div className="border-b border-amber-200/80 bg-amber-50/90 px-3 py-2 text-xs text-amber-900 sm:px-6 dark:border-amber-500/30 dark:bg-amber-950/40 dark:text-amber-200">
          <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
              <span>
                Sua conta está no plano <strong>Grátis (BYOK)</strong> e ainda não tem chaves do Gemini cadastradas para estudos.
              </span>
            </div>
            <button
              type="button"
              onClick={() => setVaultOpen(true)}
              className="rounded-lg bg-amber-600 px-3 py-1 text-[11px] font-semibold text-white transition hover:bg-amber-700"
            >
              Cadastrar chaves
            </button>
          </div>
        </div>
      )}

      <main
        className={`mx-auto w-full flex-1 ${
          isFullscreenActive
            ? `pb-[max(0.25rem,env(safe-area-inset-bottom))] pl-[max(0.5rem,env(safe-area-inset-left))] pr-[max(0.5rem,env(safe-area-inset-right))] pt-[max(0.5rem,env(safe-area-inset-top))] sm:px-4 sm:py-2 ${
                isFullWidth ? "max-w-none" : "max-w-5xl"
              }`
            : `pb-[max(0.75rem,env(safe-area-inset-bottom))] pl-[max(0.75rem,env(safe-area-inset-left))] pr-[max(0.75rem,env(safe-area-inset-right))] pt-3 sm:px-6 sm:py-5 ${
                isFullWidth ? "max-w-[1600px]" : "max-w-5xl"
              }`
        }`}
      >
        {visitedTabs.home && (
          <div className={tab === "home" ? "" : "hidden"}>
            <HomePage
              onOpenAnki={() => setTab("anki")}
              onOpenNotion={() => setTab("notion")}
            />
          </div>
        )}
        {visitedTabs.notion && (
          <div className={tab === "notion" ? "" : "hidden"}>
            <NotionPage
              dark={dark}
              focusMode={isFullscreenActive}
              onToggleFullscreen={() => void toggleFullscreen()}
              defaultParent={effectiveNotionParent}
              onSubChange={setNotionSub}
              onSendToAnki={(text, tag) => {
                setPrefill({ text, tag });
                setTab("anki");
              }}
            />
          </div>
        )}
        {visitedTabs.anki && (
          <div className={tab === "anki" ? "" : "hidden"}>
            <AnkiPage
              isActive={tab === "anki"}
              dark={dark}
              focusMode={isFullscreenActive}
              onToggleFullscreen={() => void toggleFullscreen()}
              onActiveSessionChange={setAnkiSessionActive}
              ankiUrl={creds.ankiUrl}
              prefillText={prefill.text}
              prefillTag={prefill.tag}
              syncedAreaLimits={config.preferencias?.anki_area_limits}
              syncedRoutineConfig={config.preferencias?.anki_routine}
              syncedDeckOrder={config.preferencias?.anki_deck_order}
              onSaveAreaLimits={async (limits) => {
                setConfig((c) => ({
                  ...c,
                  preferencias: { ...(c.preferencias || {}), anki_area_limits: limits },
                }));
                try {
                  await api.updateConfig({ preferencias: { anki_area_limits: limits } });
                } catch {
                  // mantém salvo em localStorage mesmo offline
                }
              }}
              onSaveRoutineConfig={async (routine) => {
                setConfig((c) => ({
                  ...c,
                  preferencias: { ...(c.preferencias || {}), anki_routine: routine },
                }));
                try {
                  await api.updateConfig({ preferencias: { anki_routine: routine } });
                } catch {
                  // mantém salvo em localStorage mesmo offline
                }
              }}
              onSaveDeckOrder={async (order) => {
                setConfig((c) => ({
                  ...c,
                  preferencias: { ...(c.preferencias || {}), anki_deck_order: order },
                }));
                try {
                  await api.updateConfig({ preferencias: { anki_deck_order: order } });
                } catch {
                  // mantém salvo em localStorage mesmo offline
                }
              }}
              onClearPrefill={() => setPrefill({ text: "", tag: "" })}
              onQueueChange={refreshMeta}
            />
          </div>
        )}
      </main>

      <FullscreenGuideModal
        open={guideOpen}
        platform={platform}
        isStandalone={isStandalone}
        canPromptInstall={Boolean(deferredInstallPrompt)}
        onTriggerInstall={() => void handleTriggerInstall()}
        onClose={() => setGuideOpen(false)}
        onDontShowAgain={handleDismissGuideForever}
      />

      <AccountVaultModal
        open={vaultOpen}
        vault={vault}
        onClose={() => setVaultOpen(false)}
        onVaultUpdated={(next) => {
          setVault(next);
          void refreshMeta();
        }}
      />

      {isAdmin && (
        <ConsoleDevDrawer open={consoleOpen} onClose={() => setConsoleOpen(false)} onCredsChanged={refreshMeta} />
      )}
    </div>
  );
}
