import { useCallback, useEffect, useState } from "react";
import { BookOpen, GraduationCap, Layers, LogOut, Terminal } from "lucide-react";
import { ConsoleDevDrawer } from "./components/ConsoleDevDrawer";
import { checkAnkiLocal } from "./lib/ankiLocal";
import { api, loadSessionCreds, saveSessionCreds } from "./lib/api";
import type { AppConfig } from "./lib/types";
import { AnkiPage } from "./pages/AnkiPage";
import { NotionPage } from "./pages/NotionPage";

type Tab = "notion" | "anki";

const DEFAULT_CFG: AppConfig = {
  tema: "light",
  cor_destaque: "#0284c7",
  modo_ia: "turbo",
  modelo_ia: "",
};

export function App() {
  const [booting, setBooting] = useState(true);
  const [locked, setLocked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [pwd, setPwd] = useState("");
  const [pwdErr, setPwdErr] = useState("");
  const [tab, setTab] = useState<Tab>("notion");
  const [notionSub, setNotionSub] = useState<"live" | "optimize" | "material">("live");
  const [consoleOpen, setConsoleOpen] = useState(false);
  const [config, setConfig] = useState<AppConfig>(DEFAULT_CFG);
  const [models, setModels] = useState<string[]>(["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]);
  const [pendingCount, setPendingCount] = useState(0);
  const [ankiStatus, setAnkiStatus] = useState({ online: false, label: "Anki offline" });
  const [prefill, setPrefill] = useState({ text: "", tag: "" });

  const refreshMeta = useCallback(async () => {
    try {
      const st = await api.getSystemStatus();
      setModels(st.available_models);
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
      setConfig({ ...DEFAULT_CFG, ...cfg });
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

  if (booting) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">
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
      <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
        <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-4 flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-50 text-sky-700">
              <GraduationCap className="h-5 w-5" />
            </div>
            <div>
              <div className="text-base font-bold text-slate-900">Estudos</div>
              <div className="text-xs text-slate-500">Acesso restrito</div>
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
            className="mb-3 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 focus:border-sky-600 focus:outline-none"
          />
          <button
            type="button"
            onClick={handleUnlock}
            className="w-full rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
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
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-xs">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-6">
          <div className="flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-sky-200 bg-sky-50 text-sky-700">
                <GraduationCap className="h-4 w-4" />
              </div>
              <div className="leading-tight">
                <span className="text-sm font-bold tracking-tight text-slate-900">ESTUDOS</span>
                <span className="ml-2 hidden text-xs text-slate-500 sm:inline">Estação Residência</span>
              </div>
            </div>

            <nav className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 p-1">
              <button
                type="button"
                onClick={() => setTab("notion")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  tab === "notion"
                    ? "bg-white text-slate-900 shadow-2xs ring-1 ring-slate-200"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <BookOpen className="h-3.5 w-3.5 text-sky-600" />
                Notion Studio
              </button>
              <button
                type="button"
                onClick={() => setTab("anki")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  tab === "anki"
                    ? "bg-white text-slate-900 shadow-2xs ring-1 ring-slate-200"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Layers className="h-3.5 w-3.5 text-sky-600" />
                Central Anki
              </button>
            </nav>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={config.modo_ia || "turbo"}
              onChange={(e) => setConfig((c) => ({ ...c, modo_ia: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-sky-600 focus:outline-none"
              title="Perfil de velocidade IA"
            >
              <option value="turbo">Turbo</option>
              <option value="profundo">Profundo</option>
              <option value="instantaneo">Instantâneo</option>
            </select>

            <select
              value={config.modelo_ia || ""}
              onChange={(e) => setConfig((c) => ({ ...c, modelo_ia: e.target.value }))}
              className="hidden rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-sky-600 focus:outline-none md:block"
              title="Modelo preferencial"
            >
              <option value="">Auto (cadeia)</option>
              {models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>

            <span className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-600">
              Fila: <strong className="text-slate-900">{pendingCount}</strong>
            </span>

            <span className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-600">
              <span className={`h-2 w-2 rounded-full ${ankiStatus.online ? "bg-emerald-500" : "bg-red-500"}`} />
              <span className="hidden sm:inline">{ankiStatus.label}</span>
            </span>

            <button
              type="button"
              onClick={() => setConsoleOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Terminal className="h-3.5 w-3.5 text-slate-500" />
              <span>Console Dev</span>
            </button>

            {authRequired && (
              <button
                type="button"
                onClick={() => {
                  saveSessionCreds({ ...loadSessionCreds(), appPassword: "" });
                  setLocked(true);
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-red-50/70 px-2.5 py-1.5 text-xs font-medium text-red-700 hover:bg-red-100"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span>Sair</span>
              </button>
            )}
          </div>
        </div>
      </header>

      <main className={`mx-auto w-full flex-1 px-4 py-5 sm:px-6 ${isFullWidth ? "max-w-[1600px]" : "max-w-5xl"}`}>
        {tab === "notion" ? (
          <NotionPage
            aiMode={config.modo_ia || "turbo"}
            modelOverride={config.modelo_ia || null}
            defaultParent={creds.notionParent}
            onSubChange={setNotionSub}
            onSendToAnki={(text, tag) => {
              setPrefill({ text, tag });
              setTab("anki");
            }}
          />
        ) : (
          <AnkiPage
            dark={config.tema === "dark"}
            ankiUrl={creds.ankiUrl}
            aiMode={config.modo_ia || "turbo"}
            modelOverride={config.modelo_ia || null}
            prefillText={prefill.text}
            prefillTag={prefill.tag}
            onClearPrefill={() => setPrefill({ text: "", tag: "" })}
            onQueueChange={refreshMeta}
          />
        )}
      </main>

      <ConsoleDevDrawer open={consoleOpen} onClose={() => setConsoleOpen(false)} onCredsChanged={refreshMeta} />
    </div>
  );
}
