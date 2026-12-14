import { useCallback, useEffect, useState } from "react";
import { checkAnkiLocal } from "./lib/ankiLocal";
import { api, loadSessionCreds, saveSessionCreds } from "./lib/api";
import type { AppConfig } from "./lib/types";
import { AnkiPage } from "./pages/AnkiPage";
import { NotionPage } from "./pages/NotionPage";
import { SistemaPage } from "./pages/SistemaPage";

type Tab = "anki" | "notion" | "sistema";

const DEFAULT_CFG: AppConfig = {
  tema: "light",
  cor_destaque: "#0284c7",
  modo_ia: "turbo",
  modelo_ia: "",
};

export function App() {
  const [booting, setBooting] = useState(true);
  const [locked, setLocked] = useState(false);
  const [pwd, setPwd] = useState("");
  const [pwdErr, setPwdErr] = useState("");
  const [tab, setTab] = useState<Tab>("notion");
  const [notionSub, setNotionSub] = useState<"live" | "optimize" | "material">("live");
  const [config, setConfig] = useState<AppConfig>(DEFAULT_CFG);
  const [models, setModels] = useState<string[]>(["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]);
  const [pendingCount, setPendingCount] = useState(0);
  const [ankiStatus, setAnkiStatus] = useState({ online: false, label: "Anki..." });
  const [prefill, setPrefill] = useState({ text: "", tag: "" });

  const refreshMeta = useCallback(async () => {
    try {
      const st = await api.getSystemStatus();
      setModels(st.available_models);
      setPendingCount(st.queue_counts.respostas + st.queue_counts.edicoes + st.queue_counts.novos);
    } catch {
      // ignora em boot bloqueado
    }
    const local = await checkAnkiLocal(loadSessionCreds().ankiUrl);
    setAnkiStatus(local);
  }, []);

  const boot = useCallback(async () => {
    setBooting(true);
    try {
      const h = await api.health();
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

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", config.tema === "dark" ? "dark" : "light");
    document.documentElement.style.setProperty("--accent", config.cor_destaque || "#0284c7");
  }, [config.tema, config.cor_destaque]);

  if (booting) {
    return <div className="main-wrap muted" style={{ paddingTop: 60, textAlign: "center" }}>Carregando...</div>;
  }

  if (locked) {
    return (
      <div className="main-wrap" style={{ maxWidth: 380, paddingTop: 90 }}>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Acesso restrito</h2>
          {pwdErr && <div className="banner-err">{pwdErr}</div>}
          <input
            className="input field"
            type="password"
            value={pwd}
            placeholder="Senha"
            onChange={(e) => setPwd(e.target.value)}
            onKeyDown={async (e) => {
              if (e.key === "Enter") {
                try {
                  await api.checkAuth(pwd);
                  saveSessionCreds({ ...loadSessionCreds(), appPassword: pwd });
                  setPwdErr("");
                  boot();
                } catch (err) {
                  setPwdErr((err as Error).message);
                }
              }
            }}
          />
          <button
            type="button"
            className="btn btn-primary btn-block"
            onClick={async () => {
              try {
                await api.checkAuth(pwd);
                saveSessionCreds({ ...loadSessionCreds(), appPassword: pwd });
                setPwdErr("");
                boot();
              } catch (err) {
                setPwdErr((err as Error).message);
              }
            }}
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
    <div className="app-shell">
      <header className="topbar">
        <nav className="topbar-nav">
          <strong style={{ marginRight: 8 }}>Estudos</strong>
          <button type="button" className={`btn btn-sm btn-ghost ${tab === "notion" ? "active" : ""}`} onClick={() => setTab("notion")}>
            Notion Studio
          </button>
          <button type="button" className={`btn btn-sm btn-ghost ${tab === "anki" ? "active" : ""}`} onClick={() => setTab("anki")}>
            Central Anki
          </button>
          <button type="button" className={`btn btn-sm btn-ghost ${tab === "sistema" ? "active" : ""}`} onClick={() => setTab("sistema")}>
            Sistema
          </button>
        </nav>

        <div className="topbar-meta">
          <select
            className="select select-compact"
            value={config.modo_ia || "turbo"}
            onChange={(e) => setConfig((c) => ({ ...c, modo_ia: e.target.value }))}
            title="Perfil de velocidade IA"
          >
            <option value="turbo">Turbo</option>
            <option value="profundo">Profundo</option>
            <option value="instantaneo">Instantâneo</option>
          </select>
          <select
            className="select select-compact"
            value={config.modelo_ia || ""}
            onChange={(e) => setConfig((c) => ({ ...c, modelo_ia: e.target.value }))}
            title="Modelo preferencial"
          >
            <option value="">Auto (cadeia)</option>
            {models.map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>
          <span className="pill" title="Itens na Fila Mobile → Anki">Fila: <strong>{pendingCount}</strong></span>
          <span className="pill">
            <span className={`dot ${ankiStatus.online ? "ok" : "err"}`} />
            {ankiStatus.label}
          </span>
        </div>
      </header>

      <main className={`main-wrap ${isFullWidth ? "full-width" : ""}`}>
        {tab === "anki" && (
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
        {tab === "notion" && (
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
        )}
        {tab === "sistema" && (
          <SistemaPage config={config} onConfigSaved={setConfig} onCredsChanged={refreshMeta} />
        )}
      </main>
    </div>
  );
}
