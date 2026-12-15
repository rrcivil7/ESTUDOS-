import { useEffect, useState } from "react";
import { Activity, CheckCircle2, KeyRound, RefreshCw, Terminal, Trash2, X, Zap } from "lucide-react";
import { checkAnkiLocal } from "../lib/ankiLocal";
import { api, clearLocalConsoleCreds, loadSessionCreds, saveSessionCreds } from "../lib/api";
import type { SessionCreds, SystemStatus } from "../lib/types";

interface Props {
  open: boolean;
  onClose: () => void;
  onCredsChanged: () => void;
}

export function ConsoleDevDrawer({ open, onClose, onCredsChanged }: Props) {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [ankiState, setAnkiState] = useState({ online: false, label: "Verificando..." });
  const [creds, setCreds] = useState<SessionCreds>(() => loadSessionCreds());
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const loadAll = async () => {
    try {
      setStatus(await api.getSystemStatus());
    } catch (e) {
      setErr((e as Error).message);
    }
    setAnkiState(await checkAnkiLocal(loadSessionCreds().ankiUrl));
  };

  useEffect(() => {
    if (open) {
      setCreds(loadSessionCreds());
      loadAll();
    }
  }, [open]);

  if (!open) return null;

  const activeKeysCount = status?.ai.keys.filter((k) => k.state === "active").length ?? 0;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/45 backdrop-blur-[1px]">
      <div className="flex h-[100dvh] w-full max-w-2xl flex-col border-l border-slate-200 bg-slate-50 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 bg-white px-5 py-3.5">
          <div className="flex items-center gap-2 font-semibold text-slate-900">
            <Terminal className="h-4 w-4 text-sky-700" />
            <span>Console Dev & Telemetria</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-200 p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {err && <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-800">{err}</div>}
          {msg && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              <span>{msg}</span>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                <Activity className="h-4 w-4 text-sky-600" />
                <span>Cascata Gemini (automática)</span>
              </div>
              <span className="text-xs text-slate-500">
                Chaves ativas: <strong>{activeKeysCount}/{status?.ai.keys.length ?? 0}</strong>
              </span>
            </div>

            {status && (
              <>
                <div className="mb-3 flex flex-wrap gap-1.5">
                  {status.ai.keys.map((k) => (
                    <span
                      key={k.key_index}
                      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                        k.state === "active"
                          ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                          : k.state === "cooldown"
                          ? "border-amber-200 bg-amber-50 text-amber-800"
                          : "border-red-200 bg-red-50 text-red-700"
                      }`}
                    >
                      Chave #{k.key_index} · {k.state}
                      {k.cooldown_remaining_s > 0 ? ` (${k.cooldown_remaining_s}s)` : ""}
                    </span>
                  ))}
                </div>

                <div className="overflow-x-auto rounded-lg border border-slate-200">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead className="bg-slate-50 text-slate-600">
                      <tr>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold">Modelo</th>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold">Estado</th>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold">OK / Err</th>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold">TTFT</th>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold">Thinking</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200">
                      {status.ai.models.map((m) => (
                        <tr key={m.model}>
                          <td className="px-2.5 py-2 font-mono text-[11px] text-slate-800">{m.model}</td>
                          <td className="px-2.5 py-2">
                            <span
                              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                                m.state === "healthy"
                                  ? "bg-emerald-50 text-emerald-700"
                                  : "bg-amber-50 text-amber-800"
                              }`}
                            >
                              {m.state}
                              {m.cooldown_remaining_s > 0 ? ` (${m.cooldown_remaining_s}s)` : ""}
                            </span>
                          </td>
                          <td className="px-2.5 py-2 text-slate-600">
                            {m.ok} / {m.err}
                          </td>
                          <td className="px-2.5 py-2 text-slate-600">{m.avg_ttft_s !== null ? `${m.avg_ttft_s}s` : "-"}</td>
                          <td className="px-2.5 py-2 text-slate-500">{m.thinking_supported ? "sim" : "off (400)"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}

            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setErr("");
                  setMsg("");
                  setBusy(true);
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
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Zap className="h-3.5 w-3.5" />
                Testar Gemini
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setErr("");
                  setMsg("");
                  setBusy(true);
                  try {
                    const r = await api.testNotion();
                    r.ok ? setMsg(r.message) : setErr(r.message);
                  } catch (e) {
                    setErr((e as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Testar Notion
              </button>
              <button
                type="button"
                onClick={async () => {
                  await api.resetCircuits();
                  setMsg("Circuit breakers e cooldowns zerados.");
                  await loadAll();
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <RefreshCw className="h-3 w-3" />
                Resetar circuitos
              </button>
            </div>
          </div>

          {status?.ai.recent_events && status.ai.recent_events.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
              <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
                Telemetria & Failovers Recentes
              </div>
              <div className="max-h-44 space-y-1.5 overflow-y-auto font-mono text-[11px]">
                {status.ai.recent_events.slice(0, 15).map((ev, idx) => (
                  <div
                    key={idx}
                    className={`rounded-md px-2.5 py-1.5 ${
                      ev.event === "ok" ? "bg-slate-50 text-slate-700" : "bg-amber-50/70 text-amber-900"
                    }`}
                  >
                    <span className="font-semibold">{ev.event.toUpperCase()}</span> · {ev.model} (key #{ev.key_index}) ·{" "}
                    {ev.elapsed_s}s {ev.kind ? `[${ev.kind}]` : ""} {ev.detail ? `— ${ev.detail}` : ""}
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Persistência & AnkiConnect</div>
            <div className="mt-2 space-y-1 text-xs text-slate-700">
              <div>
                Storage:{" "}
                <strong>
                  {status?.storage.mode}
                  {status?.storage.repo ? ` (${status.storage.repo} · ${status.storage.branch})` : ""}
                </strong>
              </div>
              <div>
                Anki Desktop:{" "}
                <strong className={ankiState.online ? "text-emerald-700" : "text-red-600"}>{ankiState.label}</strong>{" "}
                · CORS origin: <code className="rounded bg-slate-100 px-1 py-0.5">{window.location.origin}</code>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="mb-1 flex items-center gap-2 text-sm font-semibold text-slate-900">
              <KeyRound className="h-4 w-4 text-sky-600" />
              <span>Configurações locais (localStorage)</span>
            </div>
            <p className="mb-3 text-xs text-slate-500">
              Persistidas apenas no seu navegador (`localStorage`), nunca enviadas ao GitHub.
            </p>

            <div className="space-y-2.5">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Chaves Gemini extras (separadas por vírgula)</label>
                <input
                  type="password"
                  className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900"
                  value={creds.geminiKeys}
                  onChange={(e) => setCreds({ ...creds, geminiKeys: e.target.value })}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">NOTION_TOKEN (override opcional)</label>
                <input
                  type="password"
                  className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900"
                  value={creds.notionToken}
                  onChange={(e) => setCreds({ ...creds, notionToken: e.target.value })}
                />
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">NOTION_PARENT_PAGE_ID</label>
                  <input
                    className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900"
                    value={creds.notionParent}
                    onChange={(e) => setCreds({ ...creds, notionParent: e.target.value })}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">URL AnkiConnect</label>
                  <input
                    className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900"
                    value={creds.ankiUrl}
                    onChange={(e) => setCreds({ ...creds, ankiUrl: e.target.value })}
                  />
                </div>
              </div>
            </div>

            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => {
                  saveSessionCreds(creds);
                  onCredsChanged();
                  loadAll();
                  setMsg("Configurações salvas em localStorage.");
                }}
                className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800"
              >
                Salvar localmente
              </button>
              <button
                type="button"
                onClick={() => {
                  clearLocalConsoleCreds();
                  const cleared = {
                    ...creds,
                    geminiKeys: "",
                    notionToken: "",
                    notionParent: "",
                    ankiUrl: "http://127.0.0.1:8765",
                  };
                  setCreds(cleared);
                  onCredsChanged();
                  loadAll();
                  setMsg("Configurações locais limpas.");
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Limpar
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
