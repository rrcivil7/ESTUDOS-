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
  const [testingOr, setTestingOr] = useState(false);
  const [orResult, setOrResult] = useState<{ ok: boolean; text: string } | null>(null);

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
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/45 backdrop-blur-[1px] dark:bg-black/65">
      <div className="flex h-[100dvh] w-full max-w-2xl flex-col border-l border-slate-200 bg-[#F3F5F9] text-slate-900 shadow-2xl dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117] dark:text-[#F0F6FC]">
        <div className="flex items-center justify-between border-b border-slate-200 bg-white px-5 py-3.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
          <div className="flex items-center gap-2 font-semibold text-slate-900 dark:text-[#F0F6FC]">
            <Terminal className="h-4 w-4 text-sky-600 dark:text-sky-400" />
            <span>Console Dev & Telemetria</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-200 p-1.5 text-slate-500 hover:bg-slate-100 dark:border-[rgba(240,246,252,0.12)] dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {err && (
            <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200">
              {err}
            </div>
          )}
          {msg && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-950/45 dark:text-emerald-200">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
              <span>{msg}</span>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-[#F0F6FC]">
                <Activity className="h-4 w-4 text-sky-600 dark:text-sky-400" />
                <span>Cascata Gemini (automática)</span>
              </div>
              <span className="text-xs text-slate-500 tabular-nums dark:text-[#9BA3B0]">
                Chaves ativas:{" "}
                <strong className="text-slate-900 dark:text-[#F0F6FC]">
                  {activeKeysCount}/{status?.ai.keys.length ?? 0}
                </strong>
              </span>
            </div>

            {status && (
              <>
                <div className="mb-3 flex flex-wrap gap-1.5">
                  {status.ai.keys.map((k) => (
                    <span
                      key={k.key_index}
                      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium tabular-nums ${
                        k.state === "active"
                          ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/35 dark:bg-emerald-950/50 dark:text-emerald-300"
                          : k.state === "cooldown"
                          ? "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/35 dark:bg-amber-950/50 dark:text-amber-300"
                          : "border-red-200 bg-red-50 text-red-700 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-300"
                      }`}
                    >
                      Chave #{k.key_index} · {k.state}
                      {k.cooldown_remaining_s > 0 ? ` (${k.cooldown_remaining_s}s)` : ""}
                    </span>
                  ))}
                </div>

                <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-[rgba(240,246,252,0.12)]">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead className="bg-slate-50 text-slate-600 dark:bg-[#1F2630] dark:text-[#9BA3B0]">
                      <tr>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold dark:border-[rgba(240,246,252,0.12)]">
                          Modelo
                        </th>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold dark:border-[rgba(240,246,252,0.12)]">
                          Estado
                        </th>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold dark:border-[rgba(240,246,252,0.12)]">
                          OK / Err
                        </th>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold dark:border-[rgba(240,246,252,0.12)]">
                          TTFT
                        </th>
                        <th className="border-b border-slate-200 px-2.5 py-2 font-semibold dark:border-[rgba(240,246,252,0.12)]">
                          Thinking
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 dark:divide-[rgba(240,246,252,0.1)]">
                      {status.ai.models.map((m) => (
                        <tr key={m.model} className="dark:hover:bg-[#1F2630]/60">
                          <td className="px-2.5 py-2 font-mono text-[11px] text-slate-800 dark:text-[#F0F6FC]">{m.model}</td>
                          <td className="px-2.5 py-2">
                            <span
                              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium tabular-nums ${
                                m.state === "healthy"
                                  ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                                  : "bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                              }`}
                            >
                              {m.state}
                              {m.cooldown_remaining_s > 0 ? ` (${m.cooldown_remaining_s}s)` : ""}
                            </span>
                          </td>
                          <td className="px-2.5 py-2 text-slate-600 tabular-nums dark:text-[#9BA3B0]">
                            {m.ok} / {m.err}
                          </td>
                          <td className="px-2.5 py-2 text-slate-600 tabular-nums dark:text-[#9BA3B0]">
                            {m.avg_ttft_s !== null ? `${m.avg_ttft_s}s` : "-"}
                          </td>
                          <td className="px-2.5 py-2 text-slate-500 dark:text-[#7D8590]">
                            {m.thinking_supported ? "sim" : "off (400)"}
                          </td>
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
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-700"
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
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700"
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
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700"
              >
                <RefreshCw className="h-3 w-3" />
                Resetar circuitos
              </button>
            </div>
          </div>

          {(() => {
            const statusAny = status as (SystemStatus & {
              openrouter?: {
                configured?: boolean;
                enabled?: boolean;
                model?: string;
                fallback_model?: string;
                ok?: number;
                err?: number;
                last_used_at?: string | null;
              };
              ai?: SystemStatus["ai"] & {
                openrouter?: {
                  configured?: boolean;
                  enabled?: boolean;
                  model?: string;
                  fallback_model?: string;
                  ok?: number;
                  err?: number;
                  last_used_at?: string | null;
                };
              };
            }) | null;
            const orStatus = statusAny?.openrouter ?? statusAny?.ai?.openrouter;
            const orActive = Boolean(orStatus?.configured || orStatus?.enabled);
            const orEvents = (status?.ai.recent_events || []).filter(
              (e) => e.model?.includes("openrouter") || e.model?.includes("claude"),
            );
            const orOk = orStatus?.ok ?? orEvents.filter((e) => e.event === "ok").length;
            const orErr = orStatus?.err ?? orEvents.filter((e) => e.event !== "ok").length;
            return (
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-[#9BA3B0]">
                      OpenRouter (Fallback)
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        orActive
                          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                      }`}
                    >
                      {orActive ? "ativo" : "desativado"}
                    </span>
                  </div>
                  <button
                    type="button"
                    disabled={testingOr || !orActive}
                    onClick={async () => {
                      setTestingOr(true);
                      setOrResult(null);
                      try {
                        const res = await api.testOpenRouter();
                        setOrResult({ ok: true, text: `${res.model} · ${res.elapsed_s}s` });
                      } catch (e) {
                        setOrResult({ ok: false, text: (e as Error).message });
                      } finally {
                        setTestingOr(false);
                      }
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-[#28313D]"
                  >
                    <Zap className="h-3.5 w-3.5 text-amber-500" />
                    {testingOr ? "Testando..." : "Testar OpenRouter"}
                  </button>
                </div>
                <div className="mt-2 grid grid-cols-1 gap-1 text-xs text-slate-600 sm:grid-cols-3 dark:text-[#9BA3B0]">
                  <div className="truncate">
                    model: <strong className="text-slate-900 dark:text-[#F0F6FC]">{orStatus?.model || "—"}</strong>
                  </div>
                  <div className="truncate">
                    fallback_model: <strong className="text-slate-900 dark:text-[#F0F6FC]">{orStatus?.fallback_model || "—"}</strong>
                  </div>
                  <div className="tabular-nums">
                    ok / err:{" "}
                    <strong className="text-slate-900 dark:text-[#F0F6FC]">
                      {orOk} / {orErr}
                    </strong>
                  </div>
                </div>
                {orResult && (
                  <div
                    className={`mt-2 rounded-lg px-2.5 py-1.5 text-xs ${
                      orResult.ok
                        ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200"
                        : "bg-rose-50 text-rose-800 dark:bg-rose-950/50 dark:text-rose-200"
                    }`}
                  >
                    {orResult.ok ? `OK · ${orResult.text}` : `Erro · ${orResult.text}`}
                  </div>
                )}
              </div>
            );
          })()}

          {status?.ai.recent_events && status.ai.recent_events.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
              <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-[#9BA3B0]">
                Telemetria & Failovers Recentes
              </div>
              <div className="max-h-44 space-y-1.5 overflow-y-auto font-mono text-[11px]">
                {status.ai.recent_events.slice(0, 15).map((ev, idx) => (
                  <div
                    key={idx}
                    className={`rounded-md px-2.5 py-1.5 ${
                      ev.event === "ok"
                        ? "bg-slate-50 text-slate-700 dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                        : "bg-amber-50/70 text-amber-900 dark:bg-amber-950/50 dark:text-amber-200"
                    }`}
                  >
                    <span className="font-semibold">{ev.event.toUpperCase()}</span> · {ev.model} (key #{ev.key_index}) ·{" "}
                    {ev.elapsed_s}s {ev.kind ? `[${ev.kind}]` : ""} {ev.detail ? `— ${ev.detail}` : ""}
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-[#9BA3B0]">
              Persistência & AnkiConnect
            </div>
            <div className="mt-2 space-y-1 text-xs text-slate-700 dark:text-[#9BA3B0]">
              <div>
                Storage:{" "}
                <strong className="text-slate-900 dark:text-[#F0F6FC]">
                  {status?.storage.mode}
                  {status?.storage.repo ? ` (${status.storage.repo} · ${status.storage.branch})` : ""}
                </strong>
              </div>
              <div>
                Anki Desktop:{" "}
                <strong className={ankiState.online ? "text-emerald-700 dark:text-emerald-400" : "text-red-600 dark:text-red-400"}>
                  {ankiState.label}
                </strong>{" "}
                · CORS origin:{" "}
                <code className="rounded bg-slate-100 px-1 py-0.5 text-slate-800 dark:bg-[#1F2630] dark:text-sky-300">
                  {window.location.origin}
                </code>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
            <div className="mb-1 flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-[#F0F6FC]">
              <KeyRound className="h-4 w-4 text-sky-600 dark:text-sky-400" />
              <span>Configurações locais (localStorage)</span>
            </div>
            <p className="mb-3 text-xs text-slate-500 dark:text-[#9BA3B0]">
              Persistidas apenas no seu navegador (`localStorage`), nunca enviadas ao GitHub.
            </p>

            <div className="space-y-2.5">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-[#9BA3B0]">
                  Chaves Gemini extras (separadas por vírgula)
                </label>
                <input
                  type="password"
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400"
                  value={creds.geminiKeys}
                  onChange={(e) => setCreds({ ...creds, geminiKeys: e.target.value })}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-[#9BA3B0]">
                  NOTION_TOKEN (override opcional)
                </label>
                <input
                  type="password"
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400"
                  value={creds.notionToken}
                  onChange={(e) => setCreds({ ...creds, notionToken: e.target.value })}
                />
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-[#9BA3B0]">
                    NOTION_PARENT_PAGE_ID
                  </label>
                  <input
                    className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400"
                    value={creds.notionParent}
                    onChange={(e) => setCreds({ ...creds, notionParent: e.target.value })}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700 dark:text-[#9BA3B0]">
                    URL AnkiConnect
                  </label>
                  <input
                    className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400"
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
                className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 dark:bg-sky-600 dark:hover:bg-sky-700"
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
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#9BA3B0] dark:hover:bg-slate-700 dark:hover:text-[#F0F6FC]"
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
