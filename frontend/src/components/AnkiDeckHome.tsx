import { useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Calendar,
  Check,
  CheckCircle2,
  ChevronRight,
  CloudOff,
  Flame,
  Layers,
  Play,
  RefreshCw,
  SlidersHorizontal,
} from "lucide-react";
import { getAreaVisualMeta, type AreaSummary } from "../lib/ankiReview";

export interface ActiveCatchUpBannerInfo {
  currentDayNumber: number;
  totalPlanDays: number;
  projectedClearDate: string;
  strategyLabel: string;
  todayReviewTargetTotal: number;
  todayEstimatedMinutes: number;
  isBacklogCleared: boolean;
  adaptationHeadline?: string;
  adaptationTone?: "info" | "warn" | "good";
}

interface AnkiDeckHomeProps {
  areaSummaries: AreaSummary[];
  agendaCardsCount: number;
  agendaLoading: boolean;
  agendaOffline: boolean;
  agendaSlow: boolean;
  studyDayKey: string;
  totalDoneToday: number;
  totalPendingInGoals: number;
  totalPendingAgendaAll: number;
  catchUpStatus?: ActiveCatchUpBannerInfo | null;
  onOpenAreaReview: (deck: string) => void;
  onOpenLimitsModal: (focusDeck: string | null, initialTab?: "routine" | "catch_up") => void;
  onDisableCatchUp?: () => void;
  onMoveDeckOrder: (deckName: string, delta: -1 | 1) => void;
  onReloadAgenda: () => void;
  onGoToSync: () => void;
}

function formatStudyDayShort(dayKey: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dayKey || "").trim());
  if (!m) return dayKey;
  return `${m[3]}/${m[2]}`;
}

export function AnkiDeckHome({
  areaSummaries,
  agendaCardsCount,
  agendaLoading,
  agendaOffline,
  agendaSlow,
  studyDayKey,
  totalDoneToday,
  totalPendingInGoals,
  totalPendingAgendaAll,
  catchUpStatus,
  onOpenAreaReview,
  onOpenLimitsModal,
  onDisableCatchUp,
  onMoveDeckOrder,
  onReloadAgenda,
  onGoToSync,
}: AnkiDeckHomeProps) {
  const [reorderMode, setReorderMode] = useState(false);

  const totalGoalTarget = totalDoneToday + totalPendingInGoals;
  const overallProgressPct =
    totalGoalTarget > 0
      ? Math.min(100, Math.round((totalDoneToday / totalGoalTarget) * 100))
      : totalDoneToday > 0
        ? 100
        : 0;
  const allGoalsDone = agendaCardsCount > 0 && totalPendingInGoals === 0;
  const canStudyAll = totalPendingAgendaAll > 0 || totalPendingInGoals > 0;
  const canReorder = areaSummaries.length > 1;

  return (
    <div className="mx-auto w-full max-w-2xl space-y-3 pb-6">
      {/* Resumo Diário Compacto + CTA Principal */}
      <section className="overflow-hidden rounded-2xl border border-slate-200/95 bg-white shadow-[0_4px_16px_-10px_rgba(15,23,42,0.14)] dark:border-white/[0.12] dark:bg-[#161B22] dark:shadow-[0_10px_24px_-12px_rgba(0,0,0,0.6)]">
        <div className="p-3 sm:p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-1.5">
              <h2 className="truncate text-[15px] font-extrabold tracking-tight text-slate-950 sm:text-base dark:text-[#F0F6FC]">
                Flashcards do Dia
              </h2>
              {studyDayKey && (
                <span className="shrink-0 rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold tabular-nums text-slate-600 dark:bg-white/[0.08] dark:text-[#B1BAC4]">
                  {formatStudyDayShort(studyDayKey)}
                </span>
              )}
              {agendaOffline && (
                <span
                  title="Usando cache local (offline)"
                  className="inline-flex shrink-0 items-center gap-1 rounded-md bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-bold text-amber-800 dark:text-amber-300"
                >
                  <CloudOff className="h-2.5 w-2.5" />
                  <span className="hidden sm:inline">Cache local</span>
                </span>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                disabled={agendaLoading}
                onClick={onReloadAgenda}
                aria-label="Atualizar agenda da nuvem"
                title="Atualizar agenda da nuvem"
                className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-700 transition hover:bg-slate-100 hover:text-slate-950 active:scale-[0.95] disabled:opacity-50 dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#C9D1D9] dark:hover:bg-[#29323E] dark:hover:text-white"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${agendaLoading ? "animate-spin" : ""}`} />
              </button>
              <button
                type="button"
                onClick={() => onOpenLimitsModal(null, catchUpStatus ? "catch_up" : "routine")}
                title="Configurar rotina, limites diários e modo Colocar em Dia"
                className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-[11.5px] font-semibold text-slate-800 transition hover:bg-slate-100 hover:text-slate-950 active:scale-[0.97] dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-[#29323E]"
              >
                <SlidersHorizontal className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                <span className="hidden sm:inline">Rotina e Limites</span>
                <span className="sm:hidden">Limites</span>
                {catchUpStatus && (
                  <span
                    aria-label="Modo Colocar em Dia ativo"
                    className="h-2 w-2 rounded-full bg-amber-500 dark:bg-amber-400"
                  />
                )}
              </button>
            </div>
          </div>

          {catchUpStatus && (
            <div className="mt-2 rounded-xl border border-amber-300/80 bg-amber-50/90 px-3 py-2 text-[11px] text-amber-950 dark:border-amber-500/35 dark:bg-amber-500/10 dark:text-amber-200">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                  <Flame className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
                  {catchUpStatus.isBacklogCleared ? (
                    <span className="font-bold">Plano em Dia concluído! Tudo zerado.</span>
                  ) : (
                    <>
                      <span className="font-bold tabular-nums">
                        Plano em Dia · Dia {catchUpStatus.currentDayNumber} de {catchUpStatus.totalPlanDays}
                      </span>
                      <span className="rounded-full bg-amber-500/15 px-2 py-px text-[10px] font-bold tabular-nums text-amber-900 dark:bg-amber-400/20 dark:text-amber-200">
                        Zera em {formatStudyDayShort(catchUpStatus.projectedClearDate)}
                      </span>
                    </>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => onOpenLimitsModal(null, "catch_up")}
                    title="Abrir calendário mensal e plano de Colocar em Dia"
                    className="inline-flex items-center gap-1 rounded-md bg-amber-500/20 px-2 py-0.5 text-[10.5px] font-bold text-amber-900 transition hover:bg-amber-500/30 dark:bg-amber-400/20 dark:text-amber-200 dark:hover:bg-amber-400/30"
                  >
                    <Calendar className="h-3 w-3" />
                    <span>Calendário</span>
                  </button>
                  {onDisableCatchUp && (
                    <button
                      type="button"
                      onClick={onDisableCatchUp}
                      className="rounded-md border border-amber-400/50 px-2 py-0.5 text-[10.5px] font-semibold text-amber-900 transition hover:bg-amber-500/15 dark:border-amber-400/35 dark:text-amber-200"
                    >
                      Sair
                    </button>
                  )}
                </div>
              </div>
              {!catchUpStatus.isBacklogCleared && (
                <div className="mt-1 text-[11px] tabular-nums text-amber-900/90 dark:text-amber-200/85">
                  Meta de hoje:{" "}
                  <strong className="font-bold">{catchUpStatus.todayReviewTargetTotal} revisões</strong>{" "}
                  (~{catchUpStatus.todayEstimatedMinutes} min)
                </div>
              )}
              {catchUpStatus.adaptationHeadline && !catchUpStatus.isBacklogCleared && (
                <div
                  className={`mt-1 border-t border-amber-300/45 pt-1 text-[10.5px] font-medium dark:border-amber-400/20 ${
                    catchUpStatus.adaptationTone === "good"
                      ? "text-emerald-800 dark:text-emerald-300"
                      : catchUpStatus.adaptationTone === "warn"
                        ? "text-rose-800 dark:text-rose-300"
                        : "text-amber-900/90 dark:text-amber-200/90"
                  }`}
                >
                  {catchUpStatus.adaptationHeadline}
                </div>
              )}
            </div>
          )}

          {agendaCardsCount === 0 && (
            <p className="mt-1 text-xs text-slate-600 dark:text-[#9BA3B0]">
              Sincronize seus baralhos do Anki Desktop para estudar no celular.
            </p>
          )}

          {agendaSlow && (
            <div className="mt-2 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px] font-medium text-slate-700 dark:border-white/[0.1] dark:bg-[#1F2630] dark:text-[#B1BAC4]">
              Acordando servidor (cold start do Render)... os baralhos já aparecem.
            </div>
          )}

          {agendaCardsCount > 0 && (
            <>
              {/* Faixa horizontal compacta de métricas */}
              <div className="mt-2 flex items-center justify-between gap-2 text-xs tabular-nums">
                <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5">
                  <span>
                    <strong className="font-extrabold text-sky-700 dark:text-sky-400">
                      {totalPendingInGoals}
                    </strong>{" "}
                    <span className="text-slate-500 dark:text-[#8B949E]">meta</span>
                  </span>
                  <span className="text-slate-300 dark:text-white/15">·</span>
                  <span>
                    <strong
                      className={`font-extrabold ${
                        totalDoneToday > 0
                          ? "text-emerald-700 dark:text-emerald-400"
                          : "text-slate-800 dark:text-[#E6EDF3]"
                      }`}
                    >
                      {totalDoneToday}
                    </strong>{" "}
                    <span className="text-slate-500 dark:text-[#8B949E]">feitos</span>
                  </span>
                  <span className="text-slate-300 dark:text-white/15">·</span>
                  <span>
                    <strong className="font-bold text-slate-700 dark:text-[#C9D1D9]">
                      {totalPendingAgendaAll}
                    </strong>{" "}
                    <span className="text-slate-500 dark:text-[#8B949E]">disp.</span>
                  </span>
                </div>
                <span className="shrink-0 text-[11px] font-bold text-slate-600 dark:text-[#9BA3B0]">
                  {allGoalsDone ? "100%" : `${overallProgressPct}%`}
                </span>
              </div>

              {/* CTA Principal compacto */}
              <button
                type="button"
                disabled={!canStudyAll}
                onClick={() => onOpenAreaReview("ALL")}
                className="mt-2.5 flex h-10 w-full items-center justify-between gap-2 rounded-xl bg-slate-950 px-3.5 text-[13px] font-bold text-white shadow-xs transition hover:bg-slate-800 active:scale-[0.985] disabled:cursor-not-allowed disabled:opacity-45 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <Play className="h-3.5 w-3.5 shrink-0 fill-current" />
                  <span className="truncate">
                    {totalDoneToday > 0 && totalPendingInGoals > 0
                      ? "Continuar revisão"
                      : "Estudar todas as áreas"}
                  </span>
                </span>
                <span className="shrink-0 whitespace-nowrap rounded-md bg-white/15 px-2 py-0.5 text-[11px] font-bold tabular-nums dark:bg-slate-950/15">
                  {totalPendingInGoals > 0
                    ? `${totalPendingInGoals} na meta`
                    : totalPendingAgendaAll > 0
                      ? "Metas concluídas"
                      : "Tudo em dia"}
                </span>
              </button>
            </>
          )}
        </div>

        {/* Barra fina de progresso global ancorada na base do resumo */}
        {agendaCardsCount > 0 && (
          <div className="h-1 w-full bg-slate-100 dark:bg-white/[0.07]">
            <div
              className={`h-full transition-all duration-300 ${
                allGoalsDone ? "bg-emerald-500" : "bg-sky-600 dark:bg-sky-400"
              }`}
              style={{ width: `${overallProgressPct}%` }}
            />
          </div>
        )}
      </section>

      {/* Lista de Baralhos */}
      {agendaLoading && agendaCardsCount === 0 ? (
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white divide-y divide-slate-100 dark:border-white/[0.1] dark:bg-[#161B22] dark:divide-white/[0.06]">
          {[1, 2, 3, 4].map((k) => (
            <div key={k} className="h-[58px] animate-pulse px-4 py-3" />
          ))}
        </div>
      ) : agendaCardsCount === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center dark:border-white/[0.12] dark:bg-[#161B22]">
          <div className="mx-auto mb-2.5 flex h-10 w-10 items-center justify-center rounded-xl bg-sky-500/15 text-sky-600 dark:text-sky-400">
            <Layers className="h-5 w-5" />
          </div>
          <h3 className="text-sm font-bold text-slate-950 dark:text-[#F0F6FC]">Nenhum card na agenda de hoje</h3>
          <p className="mx-auto mt-1 max-w-sm text-xs leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
            Abra <strong>••• → Sincronizar Anki</strong> no computador com o Anki Desktop aberto para puxar seus cards devidos em 1 clique.
          </p>
          <div className="mt-3.5 flex flex-wrap justify-center gap-2">
            <button
              type="button"
              onClick={onGoToSync}
              className="rounded-xl bg-slate-950 px-4 py-2 text-xs font-bold text-white transition hover:bg-slate-800 active:scale-[0.98] dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
            >
              Ir para Sincronizar
            </button>
            <button
              type="button"
              onClick={onReloadAgenda}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 active:scale-[0.98] dark:border-white/[0.14] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-[#29323E]"
            >
              Recarregar agenda
            </button>
          </div>
        </div>
      ) : (
        <section className="space-y-1.5">
          {/* Cabeçalho da lista com modo Reordenar dedicado */}
          <div className="flex items-center justify-between gap-2 px-1">
            <div className="flex items-center gap-1.5">
              <h3 className="text-[11px] font-bold tracking-wider text-slate-500 uppercase dark:text-[#8B949E]">
                Baralhos
              </h3>
              <span className="inline-flex h-4 min-w-[18px] items-center justify-center rounded-full bg-slate-200/85 px-1.5 text-[10px] font-bold tabular-nums text-slate-700 dark:bg-white/[0.1] dark:text-[#C9D1D9]">
                {areaSummaries.length}
              </span>
            </div>

            {canReorder && (
              <button
                type="button"
                onClick={() => setReorderMode((v) => !v)}
                className={`inline-flex h-7 items-center gap-1 rounded-lg px-2 text-[11px] font-semibold transition active:scale-[0.96] ${
                  reorderMode
                    ? "bg-slate-950 text-white dark:bg-sky-500 dark:text-slate-950"
                    : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 hover:text-slate-950 dark:border-white/[0.12] dark:bg-[#161B22] dark:text-[#C9D1D9] dark:hover:bg-[#1F2630]"
                }`}
              >
                {reorderMode ? (
                  <>
                    <Check className="h-3 w-3" />
                    <span>Concluir</span>
                  </>
                ) : (
                  <>
                    <ArrowUpDown className="h-3 w-3" />
                    <span>Reordenar</span>
                  </>
                )}
              </button>
            )}
          </div>

          {reorderMode && (
            <p className="rounded-lg border border-sky-200 bg-sky-50/90 px-2.5 py-1.5 text-[11px] font-medium text-sky-900 dark:border-sky-500/30 dark:bg-sky-500/10 dark:text-sky-200">
              Use as setas para reordenar. Toque em <strong>Concluir</strong> ao terminar.
            </p>
          )}

          {/* Lista compacta agrupada com divisórias sutis */}
          <div
            className={`overflow-hidden rounded-2xl border bg-white divide-y divide-slate-100 shadow-[0_2px_12px_-6px_rgba(15,23,42,0.12)] dark:bg-[#161B22] dark:divide-white/[0.06] ${
              reorderMode ? "border-sky-300 dark:border-sky-500/40" : "border-slate-200/95 dark:border-white/[0.11]"
            }`}
          >
            {areaSummaries.map((area, areaIdx) => {
              const visual = getAreaVisualMeta(area.deck);
              const revLimitLabel = area.reviewLimit === null ? "∞" : area.reviewLimit;
              const showErrors = area.learningCount > 0 || area.doneLearningToday > 0 || area.pendingLearningTotal > 0;
              const primaryDueCount = area.pendingInGoal > 0 ? area.pendingInGoal : area.pendingTotal;

              return (
                <div
                  key={area.deck}
                  role={reorderMode ? undefined : "button"}
                  tabIndex={reorderMode ? undefined : 0}
                  onClick={() => {
                    if (!reorderMode) onOpenAreaReview(area.deck);
                  }}
                  onKeyDown={(e) => {
                    if (reorderMode) return;
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onOpenAreaReview(area.deck);
                    }
                  }}
                  className={`group relative flex items-center gap-2 py-2.5 pr-2 pl-3.5 transition sm:gap-3 sm:py-2.5 sm:pr-3 sm:pl-4 ${
                    reorderMode
                      ? ""
                      : "cursor-pointer hover:bg-slate-50/90 active:bg-slate-100/80 dark:hover:bg-white/[0.035] dark:active:bg-white/[0.06]"
                  }`}
                >
                  {/* Indicador lateral fino da área */}
                  <span
                    aria-hidden="true"
                    className={`absolute inset-y-2 left-0 w-[3px] rounded-r-full ${
                      area.goalReached ? "bg-emerald-500" : visual.accentBar
                    }`}
                  />

                  {/* Nome + métricas compactas em 2 linhas enxutas */}
                  <div className="min-w-0 flex-1">
                    <h4 className="truncate text-[13.5px] font-bold leading-snug tracking-tight text-slate-950 sm:text-[14px] dark:text-[#F0F6FC]">
                      {area.deck}
                    </h4>

                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] leading-tight tabular-nums">
                      <span className="inline-flex items-center gap-1 whitespace-nowrap text-slate-500 dark:text-[#8B949E]">
                        <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-blue-600 dark:bg-blue-400" />
                        <span>Nov</span>
                        <strong className="font-bold text-blue-700 dark:text-blue-300">
                          {area.doneNewToday}/{area.newLimit}
                        </strong>
                      </span>

                      {showErrors && (
                        <span
                          title="Erros e reaprendizagem entram sem teto diário e não consomem cota"
                          className="inline-flex items-center gap-0.5 whitespace-nowrap rounded bg-rose-600/12 px-1.5 py-px text-[10.5px] font-bold text-rose-700 dark:bg-rose-500/20 dark:text-rose-300"
                        >
                          Erros {area.pendingLearningTotal}
                        </span>
                      )}

                      <span className="inline-flex items-center gap-1 whitespace-nowrap text-slate-500 dark:text-[#8B949E]">
                        <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-600 dark:bg-emerald-400" />
                        <span>Rev</span>
                        <strong className="font-bold text-emerald-700 dark:text-emerald-300">
                          {area.doneReviewToday}/{revLimitLabel}
                        </strong>
                      </span>

                      <span
                        className={`whitespace-nowrap text-slate-400 dark:text-[#6E7681] ${
                          showErrors ? "hidden sm:inline" : "inline"
                        }`}
                      >
                        ·{" "}
                        {area.goalReached
                          ? area.pendingTotal > 0
                            ? `+${area.pendingTotal} extras`
                            : "em dia"
                          : `${area.pendingTotal} disp.`}
                      </span>

                      {!area.goalReached && area.progressPct > 0 && (
                        <span className="hidden whitespace-nowrap font-semibold text-slate-500 sm:inline dark:text-[#8B949E]">
                          · {area.progressPct}%
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Controles direitos compactos */}
                  {reorderMode ? (
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        disabled={areaIdx === 0}
                        aria-label={`Mover ${area.deck} para cima`}
                        title="Subir baralho"
                        onClick={(e) => {
                          e.stopPropagation();
                          onMoveDeckOrder(area.deck, -1);
                        }}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-700 transition hover:bg-slate-100 hover:text-slate-950 active:scale-[0.94] disabled:cursor-not-allowed disabled:opacity-30 dark:border-white/[0.14] dark:bg-[#1F2630] dark:text-[#E6EDF3] dark:hover:bg-[#29323E]"
                      >
                        <ArrowUp className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        disabled={areaIdx === areaSummaries.length - 1}
                        aria-label={`Mover ${area.deck} para baixo`}
                        title="Descer baralho"
                        onClick={(e) => {
                          e.stopPropagation();
                          onMoveDeckOrder(area.deck, 1);
                        }}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-700 transition hover:bg-slate-100 hover:text-slate-950 active:scale-[0.94] disabled:cursor-not-allowed disabled:opacity-30 dark:border-white/[0.14] dark:bg-[#1F2630] dark:text-[#E6EDF3] dark:hover:bg-[#29323E]"
                      >
                        <ArrowDown className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : (
                    <div className="flex shrink-0 items-center gap-0.5 sm:gap-1">
                      {area.goalReached ? (
                        <span
                          title={area.pendingTotal > 0 ? `Meta feita · +${area.pendingTotal} extras` : "Tudo revisado por hoje"}
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-600/12 px-2 py-1 text-[11px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300"
                        >
                          <CheckCircle2 className="h-3 w-3" />
                          <span>Feito</span>
                        </span>
                      ) : (
                        <span
                          title={`${primaryDueCount} ${area.pendingInGoal > 0 ? "na meta" : "disponíveis"}`}
                          aria-label={`${primaryDueCount} ${area.pendingInGoal > 0 ? "cards na meta" : "cards disponíveis"}`}
                          className="min-w-[32px] rounded-lg bg-slate-100 px-2 py-1 text-center text-[13px] font-extrabold leading-none tabular-nums text-slate-950 dark:bg-white/[0.09] dark:text-white"
                        >
                          {primaryDueCount}
                        </span>
                      )}

                      <button
                        type="button"
                        aria-label={`Configurar limite de ${area.deck}`}
                        title={`Configurar rotina (${area.newLimit} novos / ${revLimitLabel} rev)`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenLimitsModal(area.deck);
                        }}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-200/70 hover:text-slate-900 active:scale-[0.94] dark:text-[#7D8590] dark:hover:bg-white/[0.08] dark:hover:text-white"
                      >
                        <SlidersHorizontal className="h-3.5 w-3.5" />
                      </button>

                      <ChevronRight className="h-3.5 w-3.5 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-slate-700 dark:text-white/25 dark:group-hover:text-sky-400" />
                    </div>
                  )}

                  {/* Barra ultrafina de progresso na base da linha */}
                  {area.progressPct > 0 && (
                    <div
                      aria-hidden="true"
                      className="pointer-events-none absolute right-0 bottom-0 left-0 h-[2px] bg-slate-100 dark:bg-white/[0.04]"
                    >
                      <div
                        className={`h-full transition-all duration-300 ${
                          area.goalReached ? "bg-emerald-500" : visual.accentBar
                        }`}
                        style={{ width: `${area.progressPct}%` }}
                      />
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
