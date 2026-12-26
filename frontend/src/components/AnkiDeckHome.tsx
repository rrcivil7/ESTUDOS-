import { useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Check,
  CheckCircle2,
  ChevronRight,
  CloudOff,
  Layers,
  Play,
  RefreshCw,
  SlidersHorizontal,
} from "lucide-react";
import { getAreaVisualMeta, type AreaSummary } from "../lib/ankiReview";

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
  onOpenAreaReview: (deck: string) => void;
  onOpenLimitsModal: (focusDeck: string | null) => void;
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
  onOpenAreaReview,
  onOpenLimitsModal,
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
    <div className="mx-auto w-full max-w-2xl space-y-5 pb-8">
      {/* Resumo Diário + CTA Principal */}
      <section className="rounded-3xl border border-slate-200/95 bg-white p-4 shadow-[0_8px_24px_-12px_rgba(15,23,42,0.12)] sm:p-5 dark:border-white/[0.12] dark:bg-[#161B22] dark:shadow-[0_14px_32px_-14px_rgba(0,0,0,0.65)]">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-extrabold tracking-tight text-slate-950 sm:text-xl dark:text-[#F0F6FC]">
                Flashcards do Dia
              </h2>
              {studyDayKey && (
                <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-slate-600 dark:bg-white/[0.08] dark:text-[#B1BAC4]">
                  {formatStudyDayShort(studyDayKey)}
                </span>
              )}
              {agendaOffline && (
                <span className="inline-flex items-center gap-1 rounded-md bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:text-amber-300">
                  <CloudOff className="h-3 w-3" />
                  Cache local
                </span>
              )}
            </div>
            {agendaCardsCount === 0 && (
              <p className="mt-1 text-xs text-slate-600 dark:text-[#9BA3B0]">
                Sincronize seus baralhos do Anki Desktop para estudar no celular.
              </p>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              disabled={agendaLoading}
              onClick={onReloadAgenda}
              aria-label="Atualizar agenda da nuvem"
              title="Atualizar agenda da nuvem"
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-slate-700 transition hover:bg-slate-100 hover:text-slate-950 active:scale-[0.96] disabled:opacity-50 dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#C9D1D9] dark:hover:bg-[#29323E] dark:hover:text-white"
            >
              <RefreshCw className={`h-4 w-4 ${agendaLoading ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={() => onOpenLimitsModal(null)}
              title="Configurar rotina e limites diários"
              className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-800 transition hover:bg-slate-100 hover:text-slate-950 active:scale-[0.97] dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-[#29323E]"
            >
              <SlidersHorizontal className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
              <span className="hidden sm:inline">Rotina e Limites</span>
              <span className="sm:hidden">Limites</span>
            </button>
          </div>
        </div>

        {agendaSlow && (
          <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 dark:border-white/[0.1] dark:bg-[#1F2630] dark:text-[#B1BAC4]">
            Acordando servidor (cold start do Render)... os baralhos já aparecem.
          </div>
        )}

        {agendaCardsCount > 0 && (
          <>
            {/* KPIs limpos e de alto contraste */}
            <div className="mt-4 grid grid-cols-3 gap-2">
              <div className="rounded-2xl border border-slate-200/80 bg-slate-50/90 px-3 py-2.5 dark:border-white/[0.08] dark:bg-[#0D1117]/70">
                <div className="text-[11px] font-semibold text-slate-600 dark:text-[#9BA3B0]">Na meta</div>
                <div className="mt-0.5 text-xl font-extrabold leading-tight tabular-nums text-sky-700 dark:text-sky-400">
                  {totalPendingInGoals}
                </div>
              </div>
              <div className="rounded-2xl border border-slate-200/80 bg-slate-50/90 px-3 py-2.5 dark:border-white/[0.08] dark:bg-[#0D1117]/70">
                <div className="text-[11px] font-semibold text-slate-600 dark:text-[#9BA3B0]">Feitos hoje</div>
                <div
                  className={`mt-0.5 text-xl font-extrabold leading-tight tabular-nums ${
                    totalDoneToday > 0
                      ? "text-emerald-700 dark:text-emerald-400"
                      : "text-slate-900 dark:text-[#F0F6FC]"
                  }`}
                >
                  {totalDoneToday}
                </div>
              </div>
              <div className="rounded-2xl border border-slate-200/80 bg-slate-50/90 px-3 py-2.5 dark:border-white/[0.08] dark:bg-[#0D1117]/70">
                <div className="text-[11px] font-semibold text-slate-600 dark:text-[#9BA3B0]">Disponíveis</div>
                <div className="mt-0.5 text-xl font-extrabold leading-tight tabular-nums text-slate-800 dark:text-[#E6EDF3]">
                  {totalPendingAgendaAll}
                </div>
              </div>
            </div>

            {/* Barra de progresso global da meta diária */}
            <div className="mt-3.5">
              <div className="mb-1.5 flex items-center justify-between text-[11px] font-semibold">
                <span className="text-slate-600 dark:text-[#9BA3B0]">
                  {allGoalsDone ? "Meta diária concluída" : "Progresso da meta diária"}
                </span>
                <span className="tabular-nums text-slate-900 dark:text-[#F0F6FC]">{overallProgressPct}%</span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200/90 dark:bg-white/[0.1]">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    allGoalsDone ? "bg-emerald-500" : "bg-sky-600 dark:bg-sky-400"
                  }`}
                  style={{ width: `${overallProgressPct}%` }}
                />
              </div>
            </div>

            {/* CTA Principal */}
            <div className="mt-4">
              <button
                type="button"
                disabled={!canStudyAll}
                onClick={() => onOpenAreaReview("ALL")}
                className="flex min-h-[48px] w-full items-center justify-between gap-2 rounded-2xl bg-slate-950 px-3.5 py-3 text-[13.5px] font-bold text-white shadow-sm transition hover:bg-slate-800 active:scale-[0.985] disabled:cursor-not-allowed disabled:opacity-45 sm:px-4 sm:text-sm dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <Play className="h-4 w-4 shrink-0 fill-current" />
                  <span className="truncate">
                    {totalDoneToday > 0 && totalPendingInGoals > 0
                      ? "Continuar revisão"
                      : "Estudar todas as áreas"}
                  </span>
                </span>
                <span className="shrink-0 whitespace-nowrap rounded-lg bg-white/15 px-2.5 py-1 text-xs font-bold tabular-nums dark:bg-slate-950/15">
                  {totalPendingInGoals > 0
                    ? `${totalPendingInGoals} na meta`
                    : totalPendingAgendaAll > 0
                      ? "Metas concluídas"
                      : "Tudo em dia"}
                </span>
              </button>
            </div>
          </>
        )}
      </section>

      {/* Lista de Baralhos */}
      {agendaLoading && agendaCardsCount === 0 ? (
        <div className="space-y-3">
          {[1, 2, 3].map((k) => (
            <div
              key={k}
              className="h-24 animate-pulse rounded-2xl border border-slate-200 bg-white dark:border-white/[0.1] dark:bg-[#161B22]"
            />
          ))}
        </div>
      ) : agendaCardsCount === 0 ? (
        <div className="rounded-3xl border border-slate-200 bg-white p-7 text-center dark:border-white/[0.12] dark:bg-[#161B22]">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-sky-500/15 text-sky-600 dark:text-sky-400">
            <Layers className="h-6 w-6" />
          </div>
          <h3 className="text-base font-bold text-slate-950 dark:text-[#F0F6FC]">Nenhum card na agenda de hoje</h3>
          <p className="mx-auto mt-1.5 max-w-sm text-xs leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
            Abra <strong>••• → Sincronizar Anki</strong> no computador com o Anki Desktop aberto para puxar seus cards devidos em 1 clique.
          </p>
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            <button
              type="button"
              onClick={onGoToSync}
              className="rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-slate-800 active:scale-[0.98] dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
            >
              Ir para Sincronizar
            </button>
            <button
              type="button"
              onClick={onReloadAgenda}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 active:scale-[0.98] dark:border-white/[0.14] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-[#29323E]"
            >
              Recarregar agenda
            </button>
          </div>
        </div>
      ) : (
        <section className="space-y-3">
          {/* Cabeçalho da lista com modo Reordenar dedicado */}
          <div className="flex items-center justify-between gap-2 px-1">
            <div className="flex items-center gap-2">
              <h3 className="text-xs font-bold tracking-wider text-slate-600 uppercase dark:text-[#9BA3B0]">
                Baralhos
              </h3>
              <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-slate-200/80 px-1.5 text-[11px] font-bold tabular-nums text-slate-700 dark:bg-white/[0.1] dark:text-[#C9D1D9]">
                {areaSummaries.length}
              </span>
            </div>

            {canReorder && (
              <button
                type="button"
                onClick={() => setReorderMode((v) => !v)}
                className={`inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-xs font-semibold transition active:scale-[0.97] ${
                  reorderMode
                    ? "bg-slate-950 text-white dark:bg-sky-500 dark:text-slate-950"
                    : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 hover:text-slate-950 dark:border-white/[0.12] dark:bg-[#161B22] dark:text-[#C9D1D9] dark:hover:bg-[#1F2630]"
                }`}
              >
                {reorderMode ? (
                  <>
                    <Check className="h-3.5 w-3.5" />
                    <span>Concluir</span>
                  </>
                ) : (
                  <>
                    <ArrowUpDown className="h-3.5 w-3.5" />
                    <span>Reordenar</span>
                  </>
                )}
              </button>
            )}
          </div>

          {reorderMode && (
            <p className="rounded-xl border border-sky-200 bg-sky-50/90 px-3 py-2 text-xs font-medium text-sky-900 dark:border-sky-500/30 dark:bg-sky-500/10 dark:text-sky-200">
              Use as setas para definir a ordem dos seus baralhos. Toque em <strong>Concluir</strong> quando terminar.
            </p>
          )}

          <div className="space-y-2.5">
            {areaSummaries.map((area, areaIdx) => {
              const visual = getAreaVisualMeta(area.deck);
              const revLimitLabel = area.reviewLimit === null ? "∞" : area.reviewLimit;
              const showErrors = area.learningCount > 0 || area.doneLearningToday > 0 || area.pendingLearningTotal > 0;
              const primaryDueCount = area.pendingInGoal > 0 ? area.pendingInGoal : area.pendingTotal;
              const primaryDueLabel = area.pendingInGoal > 0 ? "na meta" : "disp.";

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
                  className={`group relative overflow-hidden rounded-2xl border bg-white transition dark:bg-[#161B22] ${
                    reorderMode
                      ? "border-sky-300/80 shadow-xs dark:border-sky-500/35"
                      : "cursor-pointer border-slate-200/95 shadow-[0_2px_10px_-4px_rgba(15,23,42,0.08)] hover:border-slate-300 hover:shadow-[0_8px_20px_-8px_rgba(15,23,42,0.16)] active:scale-[0.99] dark:border-white/[0.11] dark:hover:border-sky-400/45"
                  }`}
                >
                  {/* Faixa de cor lateral sutil para identificação rápida da área */}
                  <span
                    aria-hidden="true"
                    className={`absolute inset-y-3 left-0 w-1 rounded-r-full ${
                      area.goalReached ? "bg-emerald-500" : visual.accentBar
                    }`}
                  />

                  <div className="py-3.5 pr-3.5 pl-4 sm:py-4 sm:pr-4 sm:pl-5">
                    {/* Linha 1: Nome do baralho + Destaque numérico / Ações */}
                    <div className="flex items-center justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span
                            aria-hidden="true"
                            className={`h-2 w-2 shrink-0 rounded-full ${
                              area.goalReached ? "bg-emerald-500" : visual.dotColor
                            }`}
                          />
                          <h4 className="truncate text-[15px] font-bold tracking-tight text-slate-950 dark:text-[#F0F6FC]">
                            {area.deck}
                          </h4>
                        </div>
                        <p className="mt-0.5 pl-4 text-xs font-medium tabular-nums text-slate-600 dark:text-[#9BA3B0]">
                          {area.goalReached
                            ? area.pendingTotal > 0
                              ? `Meta feita · +${area.pendingTotal} extras`
                              : "Tudo revisado por hoje"
                            : `${area.pendingTotal} ${area.pendingTotal === 1 ? "disponível" : "disponíveis"}`}
                        </p>
                      </div>

                      {reorderMode ? (
                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            disabled={areaIdx === 0}
                            aria-label={`Mover ${area.deck} para cima`}
                            title="Subir baralho"
                            onClick={(e) => {
                              e.stopPropagation();
                              onMoveDeckOrder(area.deck, -1);
                            }}
                            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-slate-700 transition hover:bg-slate-100 hover:text-slate-950 active:scale-[0.95] disabled:cursor-not-allowed disabled:opacity-30 dark:border-white/[0.14] dark:bg-[#1F2630] dark:text-[#E6EDF3] dark:hover:bg-[#29323E]"
                          >
                            <ArrowUp className="h-4 w-4" />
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
                            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-slate-700 transition hover:bg-slate-100 hover:text-slate-950 active:scale-[0.95] disabled:cursor-not-allowed disabled:opacity-30 dark:border-white/[0.14] dark:bg-[#1F2630] dark:text-[#E6EDF3] dark:hover:bg-[#29323E]"
                          >
                            <ArrowDown className="h-4 w-4" />
                          </button>
                        </div>
                      ) : (
                        <div className="flex shrink-0 items-center gap-2">
                          {/* Destaque principal: quantos faltam na meta ou selo concluído */}
                          {area.goalReached ? (
                            <span className="inline-flex items-center gap-1 rounded-xl bg-emerald-600/12 px-2.5 py-1.5 text-xs font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              <span>Feito</span>
                            </span>
                          ) : (
                            <div className="min-w-[44px] text-right">
                              <div className="text-lg font-extrabold leading-none tabular-nums text-slate-950 dark:text-white">
                                {primaryDueCount}
                              </div>
                              <div className="mt-0.5 text-[10px] font-semibold tracking-wide text-slate-500 uppercase dark:text-[#8B949E]">
                                {primaryDueLabel}
                              </div>
                            </div>
                          )}

                          <button
                            type="button"
                            aria-label={`Configurar limite de ${area.deck}`}
                            title={`Configurar rotina (${area.newLimit} novos / ${revLimitLabel} rev)`}
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenLimitsModal(area.deck);
                            }}
                            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200/90 bg-slate-50 text-slate-600 transition hover:border-slate-300 hover:bg-slate-100 hover:text-slate-950 active:scale-[0.95] dark:border-white/[0.12] dark:bg-[#1F2630] dark:text-[#B1BAC4] dark:hover:bg-[#29323E] dark:hover:text-white"
                          >
                            <SlidersHorizontal className="h-3.5 w-3.5" />
                          </button>

                          <ChevronRight className="h-4 w-4 text-slate-400 transition-transform group-hover:translate-x-0.5 group-hover:text-slate-900 dark:text-[#7D8590] dark:group-hover:text-sky-400" />
                        </div>
                      )}
                    </div>

                    {/* Linha 2: Métricas limpas (Novos · Erros · Rev) + Progresso */}
                    <div className="mt-3 flex items-center justify-between gap-2 pl-4">
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs tabular-nums">
                        <span className="inline-flex items-center gap-1.5 font-semibold text-slate-700 dark:text-[#C9D1D9]">
                          <span className="h-1.5 w-1.5 rounded-full bg-blue-600 dark:bg-blue-400" />
                          <span className="text-slate-500 dark:text-[#8B949E]">Novos</span>
                          <strong className="font-bold text-blue-700 dark:text-blue-300">
                            {area.doneNewToday}/{area.newLimit}
                          </strong>
                        </span>

                        {showErrors && (
                          <span
                            title="Erros e reaprendizagem entram sem teto diário e não consomem cota"
                            className="inline-flex items-center gap-1 rounded-md bg-rose-600/12 px-1.5 py-0.5 font-bold text-rose-700 dark:bg-rose-500/20 dark:text-rose-300"
                          >
                            <span>Erros</span>
                            <span>{area.pendingLearningTotal}</span>
                          </span>
                        )}

                        <span className="inline-flex items-center gap-1.5 font-semibold text-slate-700 dark:text-[#C9D1D9]">
                          <span className="h-1.5 w-1.5 rounded-full bg-emerald-600 dark:bg-emerald-400" />
                          <span className="text-slate-500 dark:text-[#8B949E]">Rev</span>
                          <strong className="font-bold text-emerald-700 dark:text-emerald-300">
                            {area.doneReviewToday}/{revLimitLabel}
                          </strong>
                        </span>
                      </div>

                      <span className="shrink-0 text-xs font-bold tabular-nums text-slate-700 dark:text-[#C9D1D9]">
                        {area.progressPct}%
                      </span>
                    </div>

                    {/* Barra de progresso do baralho */}
                    <div className="mt-2 pl-4">
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200/85 dark:bg-white/[0.08]">
                        <div
                          className={`h-full rounded-full transition-all duration-300 ${
                            area.goalReached ? "bg-emerald-500" : visual.accentBar
                          }`}
                          style={{ width: `${area.progressPct}%` }}
                        />
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
