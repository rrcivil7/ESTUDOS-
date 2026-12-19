import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, GraduationCap, Layers, LogOut, Moon, Settings, Sun, Terminal } from "lucide-react";
import { ConsoleDevDrawer } from "./components/ConsoleDevDrawer";
import { checkAnkiLocal } from "./lib/ankiLocal";
import { api, loadSessionCreds, saveSessionCreds } from "./lib/api";
import { applyThemeToDocument, resolveInitialTheme, toggleThemeMode, type ThemeMode } from "./lib/theme";
import { TokenUsageBadge } from "./components/TokenUsageBadge";
import type { AppConfig } from "./lib/types";
import { AnkiPage } from "./pages/AnkiPage";
import { HomePage } from "./pages/HomePage";
import { NotionPage } from "./pages/NotionPage";

type Tab = "home" | "notion" | "anki";

const DEFAULT_CFG: AppConfig = {
  tema: "light",
  cor_destaque: "#0284c7",
};

export function App() {
  const [booting, setBooting] = useState(true);
  const [locked, setLocked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [pwd, setPwd] = useState("");
  const [pwdErr, setPwdErr] = useState("");
  const [tab, setTab] = useState<Tab>("home");
  const [notionSub, setNotionSub] = useState<"live" | "optimize" | "material">("live");
  const [consoleOpen, setConsoleOpen] = useState(false);
  const [gearOpen, setGearOpen] = useState(false);
  const [config, setConfig] = useState<AppConfig>(() => ({ ...DEFAULT_CFG, tema: resolveInitialTheme() }));
  const [pendingCount, setPendingCount] = useState(0);
  const [ankiStatus, setAnkiStatus] = useState({ online: false, label: "Anki offline" });
  const [prefill, setPrefill] = useState({ text: "", tag: "" });
  const gearRef = useRef<HTMLDivElement | null>(null);

  const dark = config.tema === "dark";

  useEffect(() => {
    applyThemeToDocument(dark ? "dark" : "light");
  }, [dark]);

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
    try {
      const h = await api.health();
      setAuthRequired(h.auth_required);
      if (h.auth_required) {
        const saved = loadSessionCreds().appPassword;
        if (!saved) {
          setLocked(true);
          setBooting(false);
          return;
        }
        try {
          await api.checkAuth(saved);
        } catch {
          setLocked(true);
          setBooting(false);
          return;
        }
      }
      setLocked(false);
      const cfg = await api.getConfig();
      const resolvedTheme = resolveInitialTheme();
      setConfig({
        ...DEFAULT_CFG,
        ...cfg,
        tema: resolvedTheme,
      });
      await refreshMeta();
    } catch (e) {
      setPwdErr((e as Error).message);
    } finally {
      setBooting(false);
    }
  }, [refreshMeta]);

  useEffect(() => {
    boot();
  }, [boot]);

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

  if (booting) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-[#F3F5F9] text-sm text-slate-600 dark:bg-[#0D1117] dark:text-[#9BA3B0]">
        Carregando estação de estudos...
      </div>
    );
  }

  if (locked) {
    const handleUnlock = async () => {
      try {
        await api.checkAuth(pwd);
        saveSessionCreds({ ...loadSessionCreds(), appPassword: pwd });
        setPwdErr("");
        boot();
      } catch (err) {
        setPwdErr((err as Error).message);
      }
    };

    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-[#F3F5F9] px-4 dark:bg-[#0D1117]">
        <div className="w-full max-w-sm rounded-3xl border border-slate-200 bg-white p-6 text-slate-900 shadow-lg dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]">
          <div className="mb-4 flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-500/15 text-sky-600 dark:text-sky-400">
              <GraduationCap className="h-5 w-5" />
            </div>
            <div>
              <div className="font-semibold text-base text-slate-900 dark:text-[#F0F6FC]">Estudos</div>
              <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Acesso restrito</div>
            </div>
          </div>
          {pwdErr && (
            <div className="mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-500/30 dark:bg-red-950/50 dark:text-red-200">
              {pwdErr}
            </div>
          )}
          <input
            type="password"
            value={pwd}
            placeholder="Senha de acesso"
            onChange={(e) => setPwd(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleUnlock()}
            className="mb-3 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400"
          />
          <button
            type="button"
            onClick={handleUnlock}
            className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700"
          >
            Entrar
          </button>
        </div>
      </div>
    );
  }

  const isFullWidth = tab === "notion" && notionSub === "live";
  const creds = loadSessionCreds();

  return (
    <div className="flex min-h-[100dvh] flex-col bg-[#F3F5F9] text-[#0F172A] dark:bg-[#0D1117] dark:text-[#F0F6FC]">
      <header className="sticky top-0 z-30 border-b border-slate-200/90 bg-white/90 backdrop-blur-md dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]/92">
        <div className="mx-auto flex min-w-0 max-w-[1600px] items-center justify-between gap-2 px-3 py-2 sm:gap-3 sm:px-6">
          <div className="flex shrink-0 items-center gap-2">
            <img src="/logo.png" alt="ESTUDOS" className="h-8 w-8 rounded-lg object-cover" />
            <span className="hidden text-xs font-bold tracking-tight text-slate-900 sm:inline dark:text-[#F0F6FC]">
              ESTUDOS
            </span>
          </div>

          <nav className="flex shrink-0 items-center gap-1 whitespace-nowrap rounded-xl border border-slate-200 bg-slate-100/80 p-0.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
            <button
              type="button"
              onClick={() => setTab("home")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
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
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                tab === "notion"
                  ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:shadow-xs"
                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              <BookOpen className="h-3.5 w-3.5 text-sky-500" />
              Notion
            </button>
            <button
              type="button"
              onClick={() => setTab("anki")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                tab === "anki"
                  ? "bg-white text-slate-900 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:shadow-xs"
                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              <Layers className="h-3.5 w-3.5 text-sky-500" />
              Anki
            </button>
          </nav>

          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              aria-label={dark ? "Ativar modo claro" : "Ativar modo escuro"}
              title={dark ? "Modo claro" : "Modo escuro"}
              onClick={toggleTheme}
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
            >
              {dark ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4" />}
            </button>

            <TokenUsageBadge />

            <div className="relative shrink-0" ref={gearRef}>
              <button
                type="button"
                aria-label="Menu do sistema"
                onClick={() => setGearOpen((v) => !v)}
                className="relative inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
              >
                <Settings className="h-4 w-4" />
                <span
                  className={`absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full ring-2 ring-white dark:ring-[#0D1117] ${
                    ankiStatus.online ? "bg-emerald-500" : pendingCount > 0 ? "bg-amber-500" : "bg-slate-400"
                  }`}
                />
              </button>

              {gearOpen && (
                <div className="absolute right-0 mt-2 w-60 rounded-xl border border-slate-200 bg-white p-2 text-slate-800 shadow-xl dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22] dark:text-[#F0F6FC]">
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
                  </div>

                  <div className="my-1.5 h-px bg-slate-100 dark:bg-[rgba(240,246,252,0.12)]" />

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

                  {authRequired && (
                    <>
                      <div className="my-1.5 h-px bg-slate-100 dark:bg-[rgba(240,246,252,0.12)]" />
                      <button
                        type="button"
                        onClick={() => {
                          setGearOpen(false);
                          saveSessionCreds({ ...loadSessionCreds(), appPassword: "" });
                          setLocked(true);
                        }}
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

      <main className={`mx-auto w-full flex-1 px-3 py-4 sm:px-6 sm:py-5 ${isFullWidth ? "max-w-[1600px]" : "max-w-5xl"}`}>
        {tab === "home" ? (
          <HomePage
            onOpenAnki={() => setTab("anki")}
            onOpenNotion={() => setTab("notion")}
          />
        ) : tab === "notion" ? (
          <NotionPage
            dark={dark}
            defaultParent={creds.notionParent}
            onSubChange={setNotionSub}
            onSendToAnki={(text, tag) => {
              setPrefill({ text, tag });
              setTab("anki");
            }}
          />
        ) : (
          <AnkiPage
            dark={dark}
            ankiUrl={creds.ankiUrl}
            prefillText={prefill.text}
            prefillTag={prefill.tag}
            syncedAreaLimits={config.preferencias?.anki_area_limits}
            syncedRoutineConfig={config.preferencias?.anki_routine}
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
            onClearPrefill={() => setPrefill({ text: "", tag: "" })}
            onQueueChange={refreshMeta}
          />
        )}
      </main>

      <ConsoleDevDrawer open={consoleOpen} onClose={() => setConsoleOpen(false)} onCredsChanged={refreshMeta} />
    </div>
  );
}
