import { useEffect, useState } from "react";
import { checkAnkiLocal } from "../lib/ankiLocal";
import { api, loadSessionCreds, saveSessionCreds } from "../lib/api";
import type { AppConfig, SessionCreds, SystemStatus } from "../lib/types";

const ACCENTS: Array<[string, string]> = [
  ["Azul clínico", "#0284c7"],
  ["Verde petróleo", "#0f766e"],
  ["Grafite", "#334155"],
  ["Índigo", "#4338ca"],
  ["Âmbar", "#b45309"],
];

interface Props {
  config: AppConfig;
  onConfigSaved: (cfg: AppConfig) => void;
  onCredsChanged: () => void;
}

export function SistemaPage({ config, onConfigSaved, onCredsChanged }: Props) {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [ankiState, setAnkiState] = useState<{ online: boolean; label: string }>({ online: false, label: "Verificando..." });
  const [creds, setCreds] = useState<SessionCreds>(() => loadSessionCreds());
  const [tema, setTema] = useState<"light" | "dark">(config.tema);
  const [accent, setAccent] = useState(config.cor_destaque || "#0284c7");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const loadAll = async () => {
    try {
      const s = await api.getSystemStatus();
      setStatus(s);
    } catch (e) {
      setErr((e as Error).message);
    }
    setAnkiState(await checkAnkiLocal(loadSessionCreds().ankiUrl));
  };

  useEffect(() => {
    loadAll();
  }, []);

  return (
    <div>
      <h2 style={{ margin: "0 0 12px" }}>Sistema e Saúde</h2>
      {err && <div className="banner-err">{err}</div>}
      {msg && <div className="banner-ok">{msg}</div>}

      <div className="card">
        <strong>Roteador IA (circuit breaker por modelo)</strong>
        {status && (
          <div className="table-scroll" style={{ marginTop: 10 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Modelo</th>
                  <th>Estado</th>
                  <th>Cooldown</th>
                  <th>OK</th>
                  <th>Erros</th>
                  <th>TTFT médio</th>
                  <th>Motivo</th>
                </tr>
              </thead>
              <tbody>
                {status.ai.models.map((m) => (
                  <tr key={m.model}>
                    <td><code>{m.model}</code></td>
                    <td>
                      <span className="pill">
                        <span className={`dot ${m.state === "healthy" ? "ok" : m.state === "open" ? "warn" : "err"}`} />
                        {m.state}
                      </span>
                    </td>
                    <td>{m.cooldown_remaining_s}s</td>
                    <td>{m.ok}</td>
                    <td>{m.err}</td>
                    <td>{m.avg_ttft_s !== null ? `${m.avg_ttft_s}s` : "-"}</td>
                    <td className="muted">{m.reason ? m.reason.slice(0, 70) : "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="row" style={{ marginTop: 12 }}>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={async () => {
              setErr(""); setMsg(""); setBusy(true);
              try {
                const r = await api.testGemini();
                setMsg(`Gemini OK: ${r.model} (chave #${r.key_index}) em ${r.total_s}s.`);
                await loadAll();
              } catch (e) {
                setErr((e as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            Testar Gemini agora
          </button>
          <button
            type="button"
            className="btn"
            onClick={async () => {
              await api.resetCircuits();
              setMsg("Circuit breakers zerados.");
              await loadAll();
            }}
          >
            Resetar circuitos
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={async () => {
              setErr(""); setMsg(""); setBusy(true);
              try {
                const r = await api.testNotion();
                r.ok ? setMsg(r.message) : setErr(r.message);
              } catch (e) {
                setErr((e as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            Testar Notion agora
          </button>
        </div>
      </div>

      <div className="card">
        <strong>Armazenamento e AnkiConnect</strong>
        <div className="muted" style={{ marginTop: 6 }}>
          {status
            ? `Storage: ${status.storage.mode}${status.storage.repo ? ` (${status.storage.repo} · branch ${status.storage.branch})` : " (.local_data)"} · Chaves Gemini ativas: ${status.ai.keys.length}`
            : "Carregando..."}
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <span className="pill">
            <span className={`dot ${ankiState.online ? "ok" : "err"}`} />
            {ankiState.label}
          </span>
          <span className="muted">
            No Anki Desktop, adicione <code>{window.location.origin}</code> em <code>webCorsOriginList</code> do AnkiConnect.
          </span>
        </div>
      </div>

      <div className="card">
        <strong>Aparência</strong>
        <div className="row" style={{ marginTop: 10 }}>
          <select className="select select-compact" value={tema} onChange={(e) => setTema(e.target.value as "light" | "dark")}>
            <option value="light">Claro</option>
            <option value="dark">Escuro</option>
          </select>
          <select className="select select-compact" value={accent} onChange={(e) => setAccent(e.target.value)}>
            {ACCENTS.map(([lbl, hex]) => <option key={hex} value={hex}>{lbl}</option>)}
          </select>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={async () => {
              try {
                const saved = await api.updateConfig({ tema, cor_destaque: accent });
                onConfigSaved(saved);
                setMsg("Aparência salva.");
              } catch (e) {
                setErr((e as Error).message);
              }
            }}
          >
            Salvar
          </button>
        </div>
      </div>

      <div className="card">
        <strong>Credenciais temporárias (somente nesta aba)</strong>
        <p className="muted" style={{ margin: "4px 0 10px" }}>Ficam apenas em sessionStorage e nunca são gravadas no GitHub.</p>
        <div className="field">
          <label className="label">Chave(s) Gemini extras (separadas por vírgula)</label>
          <input className="input" type="password" value={creds.geminiKeys} onChange={(e) => setCreds({ ...creds, geminiKeys: e.target.value })} />
        </div>
        <div className="field">
          <label className="label">NOTION_TOKEN</label>
          <input className="input" type="password" value={creds.notionToken} onChange={(e) => setCreds({ ...creds, notionToken: e.target.value })} />
        </div>
        <div className="field">
          <label className="label">NOTION_PARENT_PAGE_ID</label>
          <input className="input" value={creds.notionParent} onChange={(e) => setCreds({ ...creds, notionParent: e.target.value })} />
        </div>
        <div className="field">
          <label className="label">URL do AnkiConnect</label>
          <input className="input" value={creds.ankiUrl} onChange={(e) => setCreds({ ...creds, ankiUrl: e.target.value })} />
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => {
            saveSessionCreds(creds);
            onCredsChanged();
            loadAll();
            setMsg("Credenciais aplicadas nesta sessão.");
          }}
        >
          Aplicar nesta sessão
        </button>
      </div>
    </div>
  );
}
