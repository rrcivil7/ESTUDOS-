import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, GraduationCap, Layers, LogOut, Moon, Settings, Sun, Terminal } from "lucide-react";
import { ConsoleDevDrawer } from "./components/ConsoleDevDrawer";
import { checkAnkiLocal } from "./lib/ankiLocal";
import { api, loadSessionCreds, saveSessionCreds } from "./lib/api";
import type { AppConfig } from "./lib/types";
import { AnkiPage } from "./pages/AnkiPage";
import { NotionPage } from "./pages/NotionPage";

type Tab = "notion" | "anki";

const LOCAL_THEME_KEY = "estudos_v2_theme";

const DEFAULT_CFG: AppConfig = {
  tema: "light",
  cor_destaque: "#0284c7",
};

function readInitialTheme(): "light" | "dark" {
  try {
    const saved = localStorage.getItem(LOCAL_THEME_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // ignora
  }
  return "light";
}

export function App() {
  const [booting, setBooting] = useState(true);
  const [locked, setLocked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [pwd, setPwd] = useState("");
  const [pwdErr, setPwdErr] = useState("");
  const [tab, setTab] = useState<Tab>("notion");
  const [notionSub, setNotionSub] = useState<"live" | "optimize" | "material">("live");
  const [consoleOpen, setConsoleOpen] = useState(false);
  const [gearOpen, setGearOpen] = useState(false);
  const [config, setConfig] = useState<AppConfig>({ ...DEFAULT_CFG, tema: readInitialTheme() });
  const [pendingCount, setPendingCount] = useState(0);
  const [ankiStatus, setAnkiStatus] = useState({ online: false, label: "Anki offline" });
  const [prefill, setPrefill] = useState({ text: "", tag: "" });
  const gearRef = useRef<HTMLDivElement | null>(null);

  const dark = config.tema === "dark";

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
      let localTheme: "light" | "dark" | null = null;
      try {
        const t = localStorage.getItem(LOCAL_THEME_KEY);
        if (t === "dark" || t === "light") localTheme = t;
      } catch {
        // ignora
      }
      setConfig({
        ...DEFAULT_CFG,
        ...cfg,
        tema: localTheme || cfg.tema || "light",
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
    const nextTheme: "light" | "dark" = dark ? "light" : "dark";
    setConfig((c) => ({ ...c, tema: nextTheme }));
    try {
      localStorage.setItem(LOCAL_THEME_KEY, nextTheme);
    } catch {
      // ignora
    }
    try {
      await api.updateConfig({ tema: nextTheme });
    } catch {
      // ignora erro de rede ao salvar tema
    }
  };

  if (booting) {
    return (
      <div
        className={`flex min-h-[100dvh] items-center justify-center text-sm ${
          dark ? "bg-[#0F1115] text-slate-400" : "bg-[#F3F5F9] text-slate-500"
        }`}
      >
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
      <div className={`flex min-h-[100dvh] items-center justify-center px-4 ${dark ? "bg-[#0F1115]" : "bg-[#F3F5F9]"}`}>
        <div
          className={`w-full max-w-sm rounded-3xl border p-6 shadow-lg ${
            dark ? "border-white/10 bg-[#171A21] text-slate-100" : "border-slate-200 bg-white text-slate-900"
          }`}
        >
          <div className="mb-4 flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-500/15 text-sky-500">
              <GraduationCap className="h-5 w-5" />
            </div>
            <div>
              <div className="text-base font-bold">Estudos</div>
              <div className={`text-xs ${dark ? "text-slate-400" : "text-slate-500"}`}>Acesso restrito</div>
            </div>
          </div>
          {pwdErr && (
            <div className="mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{pwdErr}</div>
          )}
          <input
            type="password"
            value={pwd}
            placeholder="Senha de acesso"
            onChange={(e) => setPwd(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleUnlock()}
            className={`mb-3 w-full rounded-xl border px-3.5 py-2.5 text-sm focus:border-sky-600 focus:outline-none ${
              dark ? "border-slate-700 bg-[#0F1115] text-slate-100" : "border-slate-200 bg-white text-slate-900"
            }`}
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
    <div className={`flex min-h-[100dvh] flex-col ${dark ? "bg-[#0F1115] text-slate-100" : "bg-[#F3F5F9] text-slate-900"}`}>
      <header
        className={`sticky top-0 z-30 border-b backdrop-blur-md ${
          dark ? "border-white/[0.08] bg-[#0F1115]/90" : "border-slate-200/90 bg-white/90"
        }`}
      >
        <div className="mx-auto flex max-w-[1600px] items-center justify-between gap-3 px-3 py-2 sm:px-6">
          <div className="flex items-center gap-2">
            <div
              className={`flex h-7 w-7 items-center justify-center rounded-lg border ${
                dark ? "border-sky-900 bg-sky-950 text-sky-400" : "border-sky-200 bg-sky-50 text-sky-700"
              }`}
            >
              <GraduationCap className="h-4 w-4" />
            </div>
            <span className="hidden text-xs font-bold tracking-tight sm:inline">ESTUDOS</span>
          </div>

          <nav
            className={`flex items-center gap-1 rounded-xl border p-0.5 ${
              dark ? "border-white/[0.08] bg-[#171A21]" : "border-slate-200 bg-slate-100/80"
            }`}
          >
            <button
              type="button"
              onClick={() => setTab("notion")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                tab === "notion"
                  ? dark
                    ? "bg-slate-800 text-white shadow-xs"
                    : "bg-white text-slate-900 shadow-2xs"
                  : dark
                  ? "text-slate-400 hover:text-slate-200"
                  : "text-slate-600 hover:text-slate-900"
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
                  ? dark
                    ? "bg-slate-800 text-white shadow-xs"
                    : "bg-white text-slate-900 shadow-2xs"
                  : dark
                  ? "text-slate-400 hover:text-slate-200"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Layers className="h-3.5 w-3.5 text-sky-500" />
              Anki
            </button>
          </nav>

          <div className="relative" ref={gearRef}>
            <button
              type="button"
              aria-label="Menu do sistema"
              onClick={() => setGearOpen((v) => !v)}
              className={`relative inline-flex h-8 w-8 items-center justify-center rounded-lg border transition ${
                dark
                  ? "border-white/[0.08] bg-[#171A21] text-slate-300 hover:bg-slate-800"
                  : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              <Settings className="h-4 w-4" />
              <span
                className={`absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full ring-2 ${
                  dark ? "ring-[#0F1115]" : "ring-white"
                } ${ankiStatus.online ? "bg-emerald-500" : pendingCount > 0 ? "bg-amber-500" : "bg-slate-400"}`}
              />
            </button>

            {gearOpen && (
              <div
                className={`absolute right-0 mt-2 w-60 rounded-xl border p-2 shadow-xl ${
                  dark ? "border-white/10 bg-[#171A21] text-slate-100" : "border-slate-200 bg-white text-slate-800"
                }`}
              >
                <div className="space-y-1 px-2.5 py-1.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className={dark ? "text-slate-400" : "text-slate-500"}>Anki Desktop</span>
                    <span className="inline-flex items-center gap-1.5 font-medium">
                      <span className={`h-2 w-2 rounded-full ${ankiStatus.online ? "bg-emerald-500" : "bg-red-500"}`} />
                      {ankiStatus.label}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className={dark ? "text-slate-400" : "text-slate-500"}>Fila pendente</span>
                    <span className="font-semibold">{pendingCount}</span>
                  </div>
                </div>

                <div className={`my-1.5 h-px ${dark ? "bg-white/10" : "bg-slate-100"}`} />

                <button
                  type="button"
                  onClick={() => {
                    toggleTheme();
                    setGearOpen(false);
                  }}
                  className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                    dark ? "hover:bg-white/5" : "hover:bg-slate-50"
                  }`}
                >
                  {dark ? <Sun className="h-3.5 w-3.5 text-amber-400" /> : <Moon className="h-3.5 w-3.5 text-slate-500" />}
                  <span>{dark ? "Modo claro" : "Modo escuro"}</span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setGearOpen(false);
                    setConsoleOpen(true);
                  }}
                  className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                    dark ? "hover:bg-white/5" : "hover:bg-slate-50"
                  }`}
                >
                  <Terminal className="h-3.5 w-3.5 text-sky-500" />
                  <span>Console Dev</span>
                </button>

                {authRequired && (
                  <>
                    <div className={`my-1.5 h-px ${dark ? "bg-white/10" : "bg-slate-100"}`} />
                    <button
                      type="button"
                      onClick={() => {
                        setGearOpen(false);
                        saveSessionCreds({ ...loadSessionCreds(), appPassword: "" });
                        setLocked(true);
                      }}
                      className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-red-500 transition ${
                        dark ? "hover:bg-red-950/40" : "hover:bg-red-50"
                      }`}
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
      </header>

      <main className={`mx-auto w-full flex-1 px-3 py-4 sm:px-6 sm:py-5 ${isFullWidth ? "max-w-[1600px]" : "max-w-5xl"}`}>
        {tab === "notion" ? (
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
            onClearPrefill={() => setPrefill({ text: "", tag: "" })}
            onQueueChange={refreshMeta}
          />
        )}
      </main>

      <ConsoleDevDrawer open={consoleOpen} onClose={() => setConsoleOpen(false)} onCredsChanged={refreshMeta} />
    </div>
  );
}
