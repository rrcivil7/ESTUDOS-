import { useEffect, useRef, useState } from "react";
import {
  clearTokenUsageEvents,
  getTokenUsageEvents,
  getTokenUsageTotals,
  subscribeTokenUsage,
  type TokenAlertLevel,
  type TokenUsageEvent,
} from "../lib/tokenUsageStore";

function formatTokens(n: number): string {
  if (n >= 1000) {
    return `${(n / 1000).toFixed(1)}k`;
  }
  return String(n);
}

const USD_TO_BRL = 5.72;

function formatBrl(usd: number): string {
  return `R$ ${(Math.max(0, usd) * USD_TO_BRL).toFixed(2).replace(".", ",")}`;
}

function getSourceLabel(ev: TokenUsageEvent): "Cache" | "Grátis" | "Pago Flex" | "Pago Google" | "OpenRouter" {
  if (ev.cache_hit || ev.provider === "cache") return "Cache";
  if (ev.provider === "gemini_paid") {
    return ev.service_tier === "flex" || ev.cost_source === "estimated_flex" ? "Pago Flex" : "Pago Google";
  }
  if (ev.provider === "openrouter") return "OpenRouter";
  if (ev.cost_usd <= 0) return "Grátis";
  return "OpenRouter";
}

export function TokenUsageBadge() {
  const [events, setEvents] = useState<TokenUsageEvent[]>(() => getTokenUsageEvents());
  const [totals, setTotals] = useState(() => getTokenUsageTotals());
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    return subscribeTokenUsage(() => {
      setEvents([...getTokenUsageEvents()]);
      setTotals({ ...getTokenUsageTotals() });
    });
  }, []);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [open]);

  const totalTokens = totals.total_tokens;
  const totalCost = totals.cost_usd;
  const freePct = totals.total_calls > 0 ? Math.round((totals.free_or_cache_calls / totals.total_calls) * 100) : 100;
  const anyDailyCapHit = events.some((ev) => Boolean(ev.daily_cap_hit));

  let highestAlert: TokenAlertLevel = "normal";
  for (const ev of events) {
    if (ev.alert_level === "alto") {
      highestAlert = "alto";
      break;
    }
    if (ev.alert_level === "atencao") {
      highestAlert = "atencao";
    }
  }

  const heaviestEvent = events.reduce<TokenUsageEvent | null>((best, cur) => {
    if (!best) return cur;
    if (cur.cost_usd > best.cost_usd) return cur;
    if (cur.cost_usd === best.cost_usd && cur.total_tokens > best.total_tokens) return cur;
    return best;
  }, null);

  const pillClasses =
    highestAlert === "alto"
      ? "border-red-500/40 bg-red-500/10 text-red-600 dark:text-red-400"
      : highestAlert === "atencao"
      ? "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300"
      : "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";

  const pillIcon = highestAlert === "alto" ? "🚨" : highestAlert === "atencao" ? "⚠" : "⚡";
  const pillStatus =
    highestAlert === "alto"
      ? "Alto"
      : highestAlert === "atencao"
      ? "Atenção"
      : totalCost > 0
      ? `$${totalCost.toFixed(3)}`
      : "Grátis";

  const recentEvents = events.slice(-8).reverse();

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        title="Monitor de consumo de tokens da sessão"
        className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-medium transition-colors hover:opacity-90 sm:px-2.5 sm:py-1 sm:text-xs ${pillClasses}`}
      >
        <span>{pillIcon} {formatTokens(totalTokens)}</span>
        <span className="hidden sm:inline">· {pillStatus}</span>
      </button>

      {open && (
        <div className="fixed left-3 right-3 top-14 z-50 rounded-xl border border-slate-200 bg-white p-3.5 text-xs shadow-xl sm:absolute sm:left-auto sm:right-0 sm:top-full sm:mt-2 sm:w-80 dark:border-slate-700 dark:bg-slate-900">
          <div className="mb-2.5 flex items-center justify-between">
            <span className="font-semibold text-slate-900 dark:text-slate-100">Consumo da Sessão</span>
            <button
              type="button"
              onClick={() => clearTokenUsageEvents()}
              className="rounded px-2 py-0.5 text-[11px] font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              Zerar
            </button>
          </div>

          <div className="mb-3 grid grid-cols-3 gap-2 rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
            <div>
              <div className="text-[10px] text-slate-500 dark:text-slate-400">Tokens</div>
              <div className="font-semibold text-slate-900 dark:text-slate-100">{formatTokens(totalTokens)}</div>
            </div>
            <div>
              <div className="text-[10px] text-slate-500 dark:text-slate-400">Custo</div>
              <div className="font-semibold text-slate-900 dark:text-slate-100">
                {totalCost > 0 ? `US$ ${totalCost.toFixed(4)}` : "R$ 0,00"}
              </div>
              {totalCost > 0 && (
                <div className="text-[9.5px] text-slate-500 dark:text-slate-400">~{formatBrl(totalCost)}</div>
              )}
            </div>
            <div>
              <div className="text-[10px] text-slate-500 dark:text-slate-400">Grátis/Cache</div>
              <div className="font-semibold text-emerald-600 dark:text-emerald-400">{freePct}%</div>
            </div>
          </div>

          {anyDailyCapHit && (
            <div className="mb-2.5 rounded-lg border border-amber-300/80 bg-amber-50 px-2.5 py-1.5 text-[10.5px] text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/40 dark:text-amber-200">
              Teto diário da chave paga Google atingido — fallback automático ativo para proteger seu saldo.
            </div>
          )}

          {heaviestEvent && (
            <div className="mb-3 rounded-lg border border-slate-200 bg-slate-50/70 p-2 dark:border-slate-700 dark:bg-slate-800/40">
              <div className="text-[10px] font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Maior consumo
              </div>
              <div className="mt-0.5 flex items-center justify-between font-medium text-slate-900 dark:text-slate-100">
                <span className="truncate">{heaviestEvent.action}</span>
                <span>{formatTokens(heaviestEvent.total_tokens)}</span>
              </div>
              {heaviestEvent.alert_reason && (
                <div className="mt-0.5 text-[11px] text-amber-600 dark:text-amber-400">
                  {heaviestEvent.alert_reason}
                </div>
              )}
            </div>
          )}

          <div className="text-[10px] font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Últimas ações
          </div>
          {recentEvents.length === 0 ? (
            <div className="py-3 text-center text-slate-400 dark:text-slate-500">
              Nenhuma chamada de IA registrada ainda.
            </div>
          ) : (
            <ul className="mt-1.5 max-h-48 space-y-1 overflow-y-auto">
              {recentEvents.map((ev) => {
                const src = getSourceLabel(ev);
                const srcColor =
                  src === "Cache"
                    ? "text-sky-600 dark:text-sky-400"
                    : src === "Grátis"
                    ? "text-emerald-600 dark:text-emerald-400"
                    : src === "Pago Flex"
                    ? "text-indigo-600 dark:text-indigo-400"
                    : "text-amber-600 dark:text-amber-400";
                return (
                  <li
                    key={ev.id}
                    className="rounded px-1.5 py-1 hover:bg-slate-50 dark:hover:bg-slate-800/50"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-slate-700 dark:text-slate-300">{ev.action}</span>
                      <span className="flex shrink-0 items-center gap-1.5">
                        {typeof ev.elapsed_s === "number" && ev.elapsed_s > 0 && (
                          <span
                            className="font-mono text-[10px] text-slate-400 dark:text-slate-500"
                            title={
                              typeof ev.client_elapsed_s === "number" && ev.client_elapsed_s > ev.elapsed_s
                                ? `Servidor: ${ev.elapsed_s.toFixed(1)}s · Total real: ${ev.client_elapsed_s.toFixed(1)}s`
                                : `Servidor: ${ev.elapsed_s.toFixed(1)}s`
                            }
                          >
                            {(ev.client_elapsed_s && ev.client_elapsed_s - ev.elapsed_s >= 0.6
                              ? ev.client_elapsed_s
                              : ev.elapsed_s
                            ).toFixed(1)}s
                          </span>
                        )}
                        <span className="text-slate-500 dark:text-slate-400">{formatTokens(ev.total_tokens)}</span>
                        <span className={`font-medium ${srcColor}`}>
                          {ev.cost_usd > 0 ? `$${ev.cost_usd.toFixed(4)}` : src}
                        </span>
                      </span>
                    </div>
                    {ev.usage_breakdown && ev.usage_breakdown.by_model.length > 0 && (
                      <div className="mt-0.5 space-y-0.5 pl-2 text-[10px] text-slate-500 dark:text-slate-400">
                        {ev.usage_breakdown.by_model.map((m, idx) => {
                          const shortMod = m.model.split("/").pop() || m.model;
                          const tag =
                            m.cost_source === "free_tier"
                              ? "grátis"
                              : m.cost_source === "estimated_flex" || m.service_tier === "flex"
                              ? "Flex 50% OFF"
                              : m.cost_source === "estimated_standard"
                              ? "Google Pago"
                              : m.cost_source === "api_exact"
                              ? "OpenRouter"
                              : "estim.";
                          const thinkPart = m.reasoning_tokens > 0 ? `/${m.reasoning_tokens}th` : "";
                          const cachePart = m.cached_tokens > 0 ? `/${m.cached_tokens}c` : "";
                          const timePart =
                            typeof m.elapsed_s === "number" && m.elapsed_s > 0
                              ? `${m.elapsed_s.toFixed(1)}s · `
                              : "";
                          return (
                            <div key={`${ev.id}_${idx}`} className="flex items-center justify-between gap-2">
                              <span className="truncate">
                                • {shortMod} ({m.prompt_tokens}in{cachePart}/{m.completion_tokens}out{thinkPart})
                              </span>
                              <span className="shrink-0">
                                {timePart}
                                {m.cost_usd > 0 ? `$${m.cost_usd.toFixed(4)}` : "$0"} · {tag}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                    {ev.etapas && ev.etapas.some((s) => s.status === "erro") && (
                      <div className="mt-0.5 space-y-0.5 pl-2 text-[10px] text-amber-600 dark:text-amber-400">
                        {ev.etapas
                          .filter((s) => s.status === "erro")
                          .map((s, idx) => (
                            <div key={`${ev.id}_err_${idx}`} className="truncate">
                              • {s.label}: {s.elapsed_s.toFixed(1)}s ({s.detail || "erro"})
                            </div>
                          ))}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
