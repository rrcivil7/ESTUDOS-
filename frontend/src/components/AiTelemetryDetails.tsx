import { useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { formatAiMeta, type AiMeta, type AiStageMeta } from "../lib/api";

function fmtSecs(v?: number): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "0,0s";
  return `${Math.max(0, v).toFixed(1).replace(".", ",")}s`;
}

function fmtUsd(v?: number): string {
  if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) return "";
  return `US$ ${v.toFixed(4).replace(".", ",")}`;
}

function shortModel(model?: string): string {
  return String(model || "").replace(/^[^/]+\//, "");
}

function statusMeta(stage: AiStageMeta): { label: string; cls: string } {
  const detailLow = String(stage.detail || "").toLowerCase();
  if (stage.status === "corrigido") {
    return {
      label: "corrigido",
      cls: "border-emerald-300/70 bg-emerald-50 text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-950/50 dark:text-emerald-300",
    };
  }
  if (stage.status === "erro") {
    return {
      label: detailLow.includes("timeout") ? "timeout" : "erro",
      cls: "border-amber-300/80 bg-amber-50 text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-300",
    };
  }
  if (stage.status === "pulado") {
    return {
      label: "pulado",
      cls: "border-slate-300/80 bg-slate-100 text-slate-500 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-400",
    };
  }
  return {
    label: "ok",
    cls: "border-sky-200/80 bg-sky-50 text-sky-700 dark:border-sky-500/35 dark:bg-sky-950/40 dark:text-sky-300",
  };
}

const USD_TO_BRL = 5.72;

function fmtBrl(usd?: number): string {
  if (typeof usd !== "number" || !Number.isFinite(usd) || usd <= 0) return "";
  return `R$ ${(usd * USD_TO_BRL).toFixed(3).replace(".", ",")}`;
}

function costBadge(
  provider: string,
  costUsd?: number,
  costSource?: string,
  serviceTier?: string
): string {
  const prov = String(provider || "").toLowerCase();
  const src = String(costSource || "").toLowerCase();
  const tier = String(serviceTier || "").toLowerCase();
  if (prov === "local") return "local";
  if (prov === "gemini" || prov === "gemini_free" || src === "free_tier") return "grátis (R$ 0)";
  const formatted = fmtUsd(costUsd);
  const brl = fmtBrl(costUsd);
  const costText = formatted ? (brl ? `${formatted} (~${brl})` : formatted) : "$0";
  if (prov === "gemini_paid") {
    return tier === "flex" || src === "estimated_flex"
      ? `${costText} · Flex 50% OFF`
      : `${costText} · Google Pago`;
  }
  return prov === "openrouter" ? `${costText} · OpenRouter` : costText;
}

function providerTierBadge(meta: Partial<AiMeta>): { label: string; cls: string } | null {
  const prov = String(meta.provider || "").toLowerCase();
  const tier = String(meta.service_tier || "").toLowerCase();
  const src = String(meta.cost_source || "").toLowerCase();
  if (prov === "gemini" || prov === "gemini_free") {
    return {
      label: "Gemini Grátis (R$ 0)",
      cls: "border-emerald-300/70 bg-emerald-50 text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-950/45 dark:text-emerald-300",
    };
  }
  if (prov === "gemini_paid") {
    if (tier === "flex" || src === "estimated_flex") {
      return {
        label: "Gemini Pago Flex (50% OFF)",
        cls: "border-indigo-300/70 bg-indigo-50 text-indigo-700 dark:border-indigo-500/40 dark:bg-indigo-950/45 dark:text-indigo-300",
      };
    }
    return {
      label: "Gemini Pago Standard",
      cls: "border-sky-300/70 bg-sky-50 text-sky-700 dark:border-sky-500/40 dark:bg-sky-950/45 dark:text-sky-300",
    };
  }
  if (prov === "openrouter") {
    return {
      label: "OpenRouter",
      cls: "border-amber-300/70 bg-amber-50 text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/45 dark:text-amber-300",
    };
  }
  return null;
}

export interface AiTelemetryDetailsProps {
  meta: Partial<AiMeta> | null | undefined;
  prefix?: string;
  compact?: boolean;
  minimal?: boolean;
  className?: string;
  trailing?: React.ReactNode;
}

export function AiTelemetryDetails({
  meta,
  prefix = "IA: ",
  compact = false,
  minimal = false,
  className = "",
  trailing,
}: AiTelemetryDetailsProps) {
  const [open, setOpen] = useState(false);
  if (!meta || !meta.provider || !meta.model_used) {
    if (!trailing) return null;
    return <div className={`flex flex-wrap items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400 ${className}`}>{trailing}</div>;
  }

  const summary = formatAiMeta(meta);
  const tierPill = providerTierBadge(meta);
  const etapas = Array.isArray(meta.etapas) ? meta.etapas : [];
  const breakdownRows = Array.isArray(meta.usage_breakdown?.by_model)
    ? meta.usage_breakdown!.by_model
    : [];
  const hasServerClientGap =
    typeof meta.client_elapsed_s === "number" &&
    typeof meta.elapsed_s === "number" &&
    meta.client_elapsed_s - meta.elapsed_s >= 0.4;
  const totalTokens =
    Number(meta.prompt_tokens ?? 0) + Number(meta.completion_tokens ?? 0);
  const cachedTokens = Number(meta.cached_tokens ?? 0);
  const reasoningTokens = Number(meta.reasoning_tokens ?? 0);
  const canExpand =
    etapas.length > 0 || breakdownRows.length > 0 || hasServerClientGap || totalTokens > 0 || Boolean(meta.daily_cap_hit);
  const displayElapsed =
    typeof meta.client_elapsed_s === "number" && Number.isFinite(meta.client_elapsed_s)
      ? meta.client_elapsed_s
      : meta.elapsed_s;
  const minimalCostTag =
    meta.provider === "gemini"
      ? " · R$ 0"
      : meta.cost_usd && meta.cost_usd > 0
      ? ` · $${meta.cost_usd.toFixed(4)}`
      : "";
  const minimalLabel = `${shortModel(meta.model_used) || "IA"}${
    typeof displayElapsed === "number" && displayElapsed > 0 ? ` · ${fmtSecs(displayElapsed)}` : ""
  }${minimalCostTag}`;

  return (
    <div className={`${compact || minimal ? "text-[10.5px]" : "text-[11px]"} text-slate-500 dark:text-slate-400 ${className}`}>
      {minimal ? (
        <div className="flex flex-wrap items-center justify-end gap-1.5">
          {tierPill && (
            <span className={`rounded-full border px-1.5 py-0 text-[9.5px] font-semibold ${tierPill.cls}`}>
              {tierPill.label}
            </span>
          )}
          {canExpand ? (
            <button
              type="button"
              onClick={() => setOpen((v) => !v)}
              aria-expanded={open}
              title={summary}
              className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-mono text-[10px] text-slate-400 transition hover:bg-slate-200/70 hover:text-slate-700 dark:text-[#7D8590] dark:hover:bg-white/[0.06] dark:hover:text-[#D1D9E0]"
            >
              <span>{minimalLabel}</span>
              {open ? <ChevronUp className="h-2.5 w-2.5" /> : <ChevronDown className="h-2.5 w-2.5" />}
            </button>
          ) : (
            <span className="font-mono text-[10px] text-slate-400 dark:text-[#7D8590]" title={summary}>
              {minimalLabel}
            </span>
          )}
          {trailing}
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          {tierPill && (
            <span className={`rounded-full border px-1.5 py-0 text-[9.5px] font-semibold ${tierPill.cls}`}>
              {tierPill.label}
            </span>
          )}
          <span
            className="break-words"
            title={meta.fallback_used ? "Fallback automático ativado" : undefined}
          >
            {prefix}
            {summary}
          </span>
          {canExpand && (
            <button
              type="button"
              onClick={() => setOpen((v) => !v)}
              aria-expanded={open}
              className="inline-flex shrink-0 items-center gap-0.5 rounded px-1 py-0.5 font-medium text-slate-600 transition hover:bg-slate-200/70 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-100"
            >
              <span>{open ? "Ocultar" : "Detalhes"}</span>
              {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            </button>
          )}
          {trailing}
        </div>
      )}

      {open && (
        <div className="mt-1.5 space-y-1.5 rounded-lg border border-slate-200 bg-slate-50/90 p-2 text-left text-[11px] text-slate-700 dark:border-[#30363D] dark:bg-[#0D1117]/90 dark:text-slate-200">
          {meta.daily_cap_hit && (
            <div className="rounded-md border border-amber-300/80 bg-amber-50 px-2 py-1 text-[10.5px] text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/40 dark:text-amber-200">
              Teto diário da chave paga Google atingido — esta chamada usou fallback automático.
            </div>
          )}

          {etapas.length > 0 ? (
            <div className="space-y-1.5">
              {etapas.map((s, idx) => {
                const badge = statusMeta(s);
                const modelName = shortModel(s.model);
                const inTok = Number(s.prompt_tokens ?? 0);
                const outTok = Number(s.completion_tokens ?? 0);
                const thinkTok = Number(s.reasoning_tokens ?? 0);
                const cacheTok = Number(s.cached_tokens ?? 0);
                const hasTok = inTok > 0 || outTok > 0;
                const costStr = costBadge(s.provider, s.cost_usd, s.cost_source, s.service_tier);
                return (
                  <div
                    key={`${s.stage}_${idx}`}
                    className="rounded-md border border-slate-200/80 bg-white/80 px-2 py-1.5 dark:border-[#30363D]/80 dark:bg-[#161B22]/80"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-slate-800 dark:text-slate-100">
                          {idx + 1}. {s.label}
                        </span>
                        {modelName && s.provider !== "local" && modelName !== "determinístico" && (
                          <span className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                            {modelName}
                          </span>
                        )}
                        <span
                          className={`rounded-full border px-1.5 py-0 text-[10px] font-medium ${badge.cls}`}
                        >
                          {badge.label}
                        </span>
                      </div>
                      <span className="shrink-0 font-mono text-[10.5px] font-semibold text-slate-800 dark:text-slate-100">
                        {fmtSecs(s.elapsed_s)}
                      </span>
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[10px] text-slate-500 dark:text-slate-400">
                      <span className="break-words">
                        {s.detail || (s.failovers && s.failovers > 0 ? `${s.failovers} failover(s)` : "")}
                      </span>
                      <span className="shrink-0 font-mono">
                        {hasTok
                          ? `${inTok}in${cacheTok > 0 ? `(${cacheTok}c)` : ""}/${outTok}out${
                              thinkTok > 0 ? `/${thinkTok}th` : ""
                            } · `
                          : ""}
                        {costStr}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : breakdownRows.length > 0 ? (
            <div className="space-y-1">
              {breakdownRows.map((m, idx) => {
                const thinkTok = Number(m.reasoning_tokens ?? 0);
                const cacheTok = Number(m.cached_tokens ?? 0);
                return (
                  <div
                    key={`${m.model}_${idx}`}
                    className="flex flex-wrap items-center justify-between gap-2 text-[10.5px]"
                  >
                    <span className="truncate font-medium">
                      • {shortModel(m.model)} ({m.calls}x)
                    </span>
                    <span className="shrink-0 font-mono text-slate-500 dark:text-slate-400">
                      {typeof m.elapsed_s === "number" && m.elapsed_s > 0 ? `${fmtSecs(m.elapsed_s)} · ` : ""}
                      {m.prompt_tokens}in{cacheTok > 0 ? `(${cacheTok}c)` : ""}/{m.completion_tokens}out
                      {thinkTok > 0 ? `/${thinkTok}th` : ""} ·{" "}
                      {costBadge(m.provider, m.cost_usd, m.cost_source, m.service_tier)}
                    </span>
                  </div>
                );
              })}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 border-t border-slate-200/80 pt-1.5 text-[10px] text-slate-500 dark:border-[#30363D]/80 dark:text-slate-400">
            <span className="font-mono">
              Servidor: {fmtSecs(meta.elapsed_s)}
              {hasServerClientGap && (
                <>
                  {" · "}Rede/espera: {fmtSecs(meta.http_overhead_s ?? Math.max(0, (meta.client_elapsed_s ?? 0) - (meta.elapsed_s ?? 0)))}
                  {" · "}
                  <strong className="text-slate-700 dark:text-slate-200">
                    Total real: {fmtSecs(meta.client_elapsed_s)}
                  </strong>
                </>
              )}
            </span>
            <span className="font-mono">
              {totalTokens > 0 ? `${totalTokens.toLocaleString("pt-BR")} tok` : ""}
              {reasoningTokens > 0 ? ` · ${reasoningTokens} th` : ""}
              {cachedTokens > 0 ? ` · ${cachedTokens} cache` : ""}
              {totalTokens > 0 ? " · " : ""}
              {costBadge(meta.provider || "", meta.cost_usd, meta.cost_source, meta.service_tier)}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
