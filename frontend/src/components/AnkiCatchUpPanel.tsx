import { useMemo, useState } from "react";
import {
  BarChart3,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Clock,
  Flame,
  Layers,
  List,
  Minus,
  Plus,
  SlidersHorizontal,
  Sparkles,
  Star,
} from "lucide-react";
import {
  buildCatchUpCalendarMonth,
  buildCatchUpPlan,
  buildCatchUpQuickPresets,
  CATCH_UP_SECONDS_PRESETS,
  createDefaultCatchUpConfig,
  getCatchUpStrategyMeta,
  loadCatchUpLog,
  parseYearMonthFromDayKey,
  sanitizeCatchUpConfig,
  shiftCalendarMonth,
  type CatchUpCalendarCell,
  type CatchUpFilterOptions,
} from "../lib/ankiCatchUp.ts";
import { getAreaVisualMeta } from "../lib/ankiReview.ts";
import type {
  AgendaCard,
  AnkiCatchUpConfig,
  AnkiCatchUpDeckDistribution,
  AnkiCatchUpNewPolicy,
  AnkiCatchUpStrategy,
  AnkiRoutineConfig,
} from "../lib/types";

interface AnkiCatchUpPanelProps {
  draftRoutine: AnkiRoutineConfig;
  savedCatchUp?: AnkiCatchUpConfig;
  onChangeCatchUp: (next: AnkiCatchUpConfig) => void;
  agendaCards: AgendaCard[];
  doneKeysByDeck: Record<string, string[]>;
  extraAllowance: Record<string, number>;
  filterOptions: CatchUpFilterOptions;
  subtleBtnClass: string;
  inputSurfaceClass: string;
}

const WEEKDAY_SHORT = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"] as const;
const WEEKDAY_FULL = [
  "Domingo",
  "Segunda-feira",
  "Terça-feira",
  "Quarta-feira",
  "Quinta-feira",
  "Sexta-feira",
  "Sábado",
] as const;
const MONTH_NAMES_PT = [
  "Janeiro",
  "Fevereiro",
  "Março",
  "Abril",
  "Maio",
  "Junho",
  "Julho",
  "Agosto",
  "Setembro",
  "Outubro",
  "Novembro",
  "Dezembro",
] as const;

const CAP_QUICK_CHIPS = [50, 80, 100, 150, 200] as const;

const PRIMARY_STRATEGIES: ReadonlyArray<{
  id: AnkiCatchUpStrategy;
  label: string;
  shortLabel: string;
  hint: string;
  recommended?: boolean;
}> = [
  {
    id: "smart_triage",
    label: "Inteligente",
    shortLabel: "Ordem inteligente",
    hint: "Mantém os recentes em dia, prioriza os que você tem mais chance de acertar e limpa os antigos aos poucos.",
    recommended: true,
  },
  {
    id: "recent_first",
    label: "Mais recentes",
    shortLabel: "Mais recentes primeiro",
    hint: "Resolve primeiro o que venceu há menos tempo e vai voltando para trás na fila.",
  },
  {
    id: "oldest_first",
    label: "Mais atrasados",
    shortLabel: "Mais antigos primeiro",
    hint: "Segue a ordem cronológica tradicional, começando pelos cards mais antigos.",
  },
  {
    id: "high_risk_first",
    label: "Mais difíceis",
    shortLabel: "Mais difíceis primeiro",
    hint: "Foca nos atrasados que você mais errou antes (bom para reta final de prova).",
  },
];

function formatShortDateBr(dayKey: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dayKey || "").trim());
  if (!m) return dayKey;
  return `${m[3]}/${m[2]}`;
}

function formatDurationPt(minutes: number): string {
  const mins = Math.max(0, Math.round(minutes));
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem > 0 ? `${h}h ${rem}min` : `${h}h`;
}

function clampInputInt(raw: string, fallback: number, min: number, max: number): number {
  const n = Number(raw);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(min, Math.min(max, Math.round(n)));
}

function formatNewCardsSummary(policy: AnkiCatchUpNewPolicy): string {
  if (policy === "pause") return "Novos pausados";
  if (policy === "reduced") return "Novos reduzidos (25%)";
  return "Novos mantidos";
}

export function AnkiCatchUpPanel({
  draftRoutine,
  savedCatchUp,
  onChangeCatchUp,
  agendaCards,
  doneKeysByDeck,
  extraAllowance,
  filterOptions,
  subtleBtnClass,
  inputSurfaceClass,
}: AnkiCatchUpPanelProps) {
  const [selectedDayIdx, setSelectedDayIdx] = useState(0);
  const [scheduleView, setScheduleView] = useState<"calendar" | "chart" | "list">("calendar");
  const [calendarOffsetMonths, setCalendarOffsetMonths] = useState(0);
  const [selectedCalendarDate, setSelectedCalendarDate] = useState<string | null>(null);
  const [showAllListDays, setShowAllListDays] = useState(false);
  const [customizeOpen, setCustomizeOpen] = useState(false);

  const catchUp = useMemo<AnkiCatchUpConfig>(
    () => sanitizeCatchUpConfig(draftRoutine.catch_up ?? createDefaultCatchUpConfig(filterOptions.studyDayKey)),
    [draftRoutine.catch_up, filterOptions.studyDayKey]
  );

  const activeGoalTab: "by_days" | "by_daily_cap" =
    catchUp.target_mode === "by_days" ? "by_days" : "by_daily_cap";

  const patchCatchUp = (patch: Partial<AnkiCatchUpConfig>) => {
    onChangeCatchUp(sanitizeCatchUpConfig({ ...catchUp, ...patch }));
  };

  const userChangedScheduleHorizon =
    !savedCatchUp?.enabled ||
    savedCatchUp.target_mode !== catchUp.target_mode ||
    savedCatchUp.target_days !== catchUp.target_days;

  const previewRoutine = useMemo<AnkiRoutineConfig>(
    () => ({ ...draftRoutine, catch_up: catchUp }),
    [draftRoutine, catchUp]
  );

  const plan = useMemo(
    () =>
      buildCatchUpPlan(agendaCards, previewRoutine, doneKeysByDeck, extraAllowance, {
        ...filterOptions,
        ignoreSavedEndDate: userChangedScheduleHorizon,
      }),
    [agendaCards, previewRoutine, doneKeysByDeck, extraAllowance, filterOptions, userChangedScheduleHorizon]
  );

  // Recalcula os 3 cenários prontos (Tranquilo / Equilibrado / Intensivo) com base no acúmulo real
  const quickPresets = useMemo(
    () =>
      buildCatchUpQuickPresets(agendaCards, previewRoutine, doneKeysByDeck, extraAllowance, filterOptions),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      agendaCards,
      doneKeysByDeck,
      extraAllowance,
      filterOptions,
      catchUp.strategy,
      catchUp.new_cards_policy,
      catchUp.lighter_weekends,
      catchUp.include_rebound,
      catchUp.seconds_per_card,
      catchUp.deck_distribution,
      catchUp.included_decks.join("|"),
      catchUp.priority_decks.join("|"),
    ]
  );

  const isPlanCurrentlyActive = Boolean(savedCatchUp?.enabled && catchUp.enabled);

  // Volume total de revisões nos baralhos incluídos no plano (início do dia e restantes)
  const activeStartReviews = useMemo(
    () =>
      plan.deckAllocations.reduce(
        (acc, a) => (a.included ? acc + a.pendingReviews + a.doneReviewToday : acc),
        0
      ),
    [plan.deckAllocations]
  );
  const activeDoneReviewsToday = useMemo(
    () => plan.deckAllocations.reduce((acc, a) => (a.included ? acc + a.doneReviewToday : acc), 0),
    [plan.deckAllocations]
  );
  const activePendingReviews = Math.max(0, activeStartReviews - activeDoneReviewsToday);

  const avgDailyReviews = useMemo(() => {
    if (plan.schedule.length === 0) return 0;
    const sum = plan.schedule.reduce((acc, d) => acc + d.totalPlannedReviews, 0);
    return Math.max(1, Math.round(sum / plan.schedule.length));
  }, [plan.schedule]);

  const avgDailyMinutes = useMemo(() => {
    if (plan.schedule.length === 0) return 0;
    const sum = plan.schedule.reduce((acc, d) => acc + d.estimatedMinutes, 0);
    return Math.max(1, Math.round(sum / plan.schedule.length));
  }, [plan.schedule]);

  const lastScheduleDay = plan.schedule.length > 0 ? plan.schedule[plan.schedule.length - 1] : null;
  const safeSelectedIdx =
    plan.schedule.length > 0 ? Math.max(0, Math.min(selectedDayIdx, plan.schedule.length - 1)) : 0;
  const selectedDay = plan.schedule[safeSelectedIdx] ?? null;

  const maxChartReviews = useMemo(
    () => Math.max(1, ...plan.schedule.map((d) => d.totalPlannedReviews)),
    [plan.schedule]
  );

  // Histórico real concluído (atualiza automaticamente conforme o usuário faz os cards a cada dia)
  const catchUpLog = useMemo(
    () => filterOptions.catchUpLog ?? loadCatchUpLog(),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [filterOptions.catchUpLog, plan.studyDayKey, activeDoneReviewsToday]
  );

  const todayYm = useMemo(() => parseYearMonthFromDayKey(plan.studyDayKey), [plan.studyDayKey]);
  const visibleYm = useMemo(
    () => shiftCalendarMonth(todayYm.year, todayYm.month, calendarOffsetMonths),
    [todayYm.year, todayYm.month, calendarOffsetMonths]
  );
  const calendarMonth = useMemo(
    () => buildCatchUpCalendarMonth(plan, visibleYm.year, visibleYm.month, catchUpLog),
    [plan, visibleYm.year, visibleYm.month, catchUpLog]
  );

  const selectedCalendarCell = useMemo<CatchUpCalendarCell | null>(() => {
    if (calendarMonth.cells.length === 0) return null;
    if (selectedCalendarDate) {
      const exact = calendarMonth.cells.find((c) => c.dateKey === selectedCalendarDate);
      if (exact) return exact;
    }
    const todayCell = calendarMonth.cells.find((c) => c.isToday);
    if (todayCell) return todayCell;
    const firstPlannedInMonth = calendarMonth.cells.find((c) => c.inCurrentMonth && c.scheduleItem);
    if (firstPlannedInMonth) return firstPlannedInMonth;
    return calendarMonth.cells.find((c) => c.inCurrentMonth) ?? calendarMonth.cells[0];
  }, [calendarMonth.cells, selectedCalendarDate]);

  const handleSelectCalendarCell = (cell: CatchUpCalendarCell) => {
    setSelectedCalendarDate(cell.dateKey);
    if (!cell.inCurrentMonth) {
      const cellYm = parseYearMonthFromDayKey(cell.dateKey);
      const diff = (cellYm.year - todayYm.year) * 12 + (cellYm.month - todayYm.month);
      setCalendarOffsetMonths(diff);
    }
  };

  const activeTodayDecks = useMemo(
    () => plan.deckAllocations.filter((a) => a.included && a.todayReviewLimit > 0),
    [plan.deckAllocations]
  );

  const activeStrategyInfo =
    PRIMARY_STRATEGIES.find((s) => s.id === catchUp.strategy) ?? {
      id: catchUp.strategy,
      label: getCatchUpStrategyMeta(catchUp.strategy).label,
      shortLabel: getCatchUpStrategyMeta(catchUp.strategy).shortLabel,
      hint: getCatchUpStrategyMeta(catchUp.strategy).description,
    };

  const toggleDeckIncluded = (deckName: string) => {
    const allDecks = plan.allDecks;
    if (allDecks.length === 0) return;
    const currentActive =
      catchUp.included_decks.length > 0 ? new Set(catchUp.included_decks) : new Set(allDecks);
    if (currentActive.has(deckName)) {
      if (currentActive.size <= 1) return;
      currentActive.delete(deckName);
    } else {
      currentActive.add(deckName);
    }
    const nextList = currentActive.size >= allDecks.length ? [] : Array.from(currentActive);
    const nextPriorities = catchUp.priority_decks.filter((d) => currentActive.has(d));
    patchCatchUp({ included_decks: nextList, priority_decks: nextPriorities });
  };

  const toggleDeckPriority = (deckName: string) => {
    const cur = new Set(catchUp.priority_decks);
    if (cur.has(deckName)) cur.delete(deckName);
    else cur.add(deckName);
    patchCatchUp({ priority_decks: Array.from(cur) });
  };

  const customRuleCount =
    (catchUp.strategy !== "smart_triage" ? 1 : 0) +
    (catchUp.new_cards_policy !== "pause" ? 1 : 0) +
    (catchUp.lighter_weekends ? 1 : 0) +
    (!catchUp.include_rebound ? 1 : 0) +
    (catchUp.deck_distribution !== "proportional" ? 1 : 0) +
    (catchUp.included_decks.length > 0 ? 1 : 0) +
    (catchUp.priority_decks.length > 0 ? 1 : 0) +
    (catchUp.seconds_per_card !== 20 ? 1 : 0);

  // Texto de composição da meta de hoje (sem contradições)
  const todayBreakdownText = useMemo(() => {
    const parts: string[] = [];
    if (plan.todayReviewRemainingTotal > 0) {
      parts.push(`${plan.todayReviewRemainingTotal} rev`);
    }
    if (plan.todayLearningTotal > 0) {
      parts.push(`${plan.todayLearningTotal} erros`);
    }
    if (plan.todayNewTotal > 0) {
      parts.push(`${plan.todayNewTotal} novos`);
    }
    if (parts.length === 0) {
      return activeDoneReviewsToday > 0 ? `${activeDoneReviewsToday} feitas hoje` : "meta concluída";
    }
    return parts.join(" + ");
  }, [plan.todayReviewRemainingTotal, plan.todayLearningTotal, plan.todayNewTotal, activeDoneReviewsToday]);

  const visibleListSchedule = showAllListDays ? plan.schedule : plan.schedule.slice(0, 10);

  // Estado vazio: tudo em dia
  if (plan.isBacklogCleared) {
    return (
      <div className="space-y-4">
        <div className="rounded-2xl border border-emerald-300/70 bg-emerald-50/70 p-5 text-center dark:border-emerald-500/30 dark:bg-emerald-950/25">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
            <CheckCircle2 className="h-6 w-6" />
          </div>
          <h4 className="mt-3 text-base font-extrabold text-slate-950 dark:text-[#F0F6FC]">
            Seus flashcards estão em dia!
          </h4>
          <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
            Não há revisões acumuladas nos baralhos ativos. Quando algum atraso aparecer, volte aqui para escolher um
            ritmo e ver o plano dia a dia.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* ============================================================
          1. RESUMO DO PLANO (Hero claro: responde "Como é o meu plano?" em 3 segundos)
      ============================================================ */}
      <section className="overflow-hidden rounded-2xl border border-slate-200/95 bg-gradient-to-b from-slate-50 to-white shadow-2xs dark:border-white/[0.12] dark:from-[#1B2230] dark:to-[#161B22]">
        <div className="p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex items-center gap-1.5 text-[11px] font-bold">
              <Flame
                className={`h-3.5 w-3.5 ${
                  isPlanCurrentlyActive
                    ? "text-amber-500 dark:text-amber-400"
                    : "text-indigo-600 dark:text-sky-400"
                }`}
              />
              {isPlanCurrentlyActive ? (
                <span className="text-amber-700 dark:text-amber-300">
                  Plano ativo · Dia {plan.currentDayNumber} de {plan.totalPlanDays}
                </span>
              ) : (
                <span className="text-slate-600 dark:text-[#9BA3B0]">Prévia do seu plano</span>
              )}
            </div>

            <span className="rounded-full bg-slate-200/75 px-2.5 py-0.5 text-[11px] font-bold tabular-nums text-slate-700 dark:bg-white/[0.08] dark:text-[#C9D1D9]">
              {activePendingReviews} {activePendingReviews === 1 ? "revisão acumulada" : "revisões acumuladas"}
            </span>
          </div>

          {/* Frase principal impossível de confundir */}
          <div className="mt-2.5">
            <h4 className="text-lg font-extrabold tracking-tight text-slate-950 sm:text-xl dark:text-[#F0F6FC]">
              {plan.cappedAtMaxDays ? (
                <>Mais de {plan.estimatedDaysToClear} dias neste ritmo</>
              ) : (
                <>
                  Em dia em {plan.estimatedDaysToClear}{" "}
                  {plan.estimatedDaysToClear === 1 ? "dia" : "dias"}
                </>
              )}
              {!plan.cappedAtMaxDays && lastScheduleDay && (
                <span className="ml-2 text-sm font-semibold text-indigo-600 dark:text-sky-400">
                  · termina {WEEKDAY_SHORT[lastScheduleDay.weekday].toLowerCase()},{" "}
                  {formatShortDateBr(plan.projectedClearDate)}
                </span>
              )}
            </h4>
            <p className="mt-1 text-xs leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
              Fazendo cerca de{" "}
              <strong className="font-bold text-slate-900 dark:text-[#F0F6FC]">
                {avgDailyReviews} revisões por dia
              </strong>{" "}
              (~{formatDurationPt(avgDailyMinutes)}/dia), você zera o acúmulo e volta para sua{" "}
              <strong className="font-semibold text-slate-800 dark:text-[#E6EDF3]">Rotina Normal</strong>{" "}
              no dia seguinte.
            </p>
          </div>

          {/* 3 números-chave sem jargão */}
          <div className="mt-3.5 grid grid-cols-3 divide-x divide-slate-200/80 rounded-xl border border-slate-200/80 bg-white/90 py-2.5 text-center tabular-nums dark:divide-white/[0.08] dark:border-white/[0.08] dark:bg-[#0D1117]/60">
            <div className="px-2">
              <div className="text-[10.5px] font-semibold text-slate-500 dark:text-[#8B949E]">
                Fazer hoje
              </div>
              <div className="mt-0.5 text-base font-extrabold text-slate-950 dark:text-[#F0F6FC]">
                {plan.todayTotalCards}
                <span className="ml-1 text-[11px] font-semibold text-slate-500 dark:text-[#8B949E]">
                  cards
                </span>
              </div>
              <div className="mt-0.5 truncate text-[10px] text-slate-500 dark:text-[#8B949E]">
                {todayBreakdownText}
              </div>
            </div>

            <div className="px-2">
              <div className="text-[10.5px] font-semibold text-slate-500 dark:text-[#8B949E]">
                Tempo hoje
              </div>
              <div className="mt-0.5 text-base font-extrabold text-slate-950 dark:text-[#F0F6FC]">
                ~{formatDurationPt(plan.todayEstimatedMinutes)}
              </div>
              <div className="mt-0.5 truncate text-[10px] text-slate-500 dark:text-[#8B949E]">
                média ~{formatDurationPt(avgDailyMinutes)}/dia
              </div>
            </div>

            <div className="px-2">
              <div className="text-[10.5px] font-semibold text-slate-500 dark:text-[#8B949E]">
                Zera em
              </div>
              <div className="mt-0.5 text-base font-extrabold text-emerald-700 dark:text-emerald-400">
                {plan.cappedAtMaxDays ? `>${plan.estimatedDaysToClear}d` : formatShortDateBr(plan.projectedClearDate)}
              </div>
              <div className="mt-0.5 truncate text-[10px] text-slate-500 dark:text-[#8B949E]">
                {lastScheduleDay && !plan.cappedAtMaxDays
                  ? WEEKDAY_FULL[lastScheduleDay.weekday]
                  : "ajuste o ritmo"}
              </div>
            </div>
          </div>

          {/* Alerta adaptativo (só aparece quando há atraso/adiantamento/erro alto no plano ativo) */}
          {plan.adaptation.status !== "on_track" && plan.adaptation.detail && (
            <div
              className={`mt-3 rounded-xl border px-3 py-2.5 text-[11.5px] leading-relaxed ${
                plan.adaptation.status === "ahead"
                  ? "border-emerald-300/80 bg-emerald-50/90 text-emerald-950 dark:border-emerald-500/35 dark:bg-emerald-950/35 dark:text-emerald-200"
                  : plan.adaptation.status === "high_lapse_warning"
                    ? "border-rose-300/80 bg-rose-50/90 text-rose-950 dark:border-rose-500/35 dark:bg-rose-950/35 dark:text-rose-200"
                    : "border-amber-300/80 bg-amber-50/90 text-amber-950 dark:border-amber-500/35 dark:bg-amber-950/35 dark:text-amber-200"
              }`}
            >
              <div className="font-bold">{plan.adaptation.headline}</div>
              <div className="mt-0.5 opacity-90">{plan.adaptation.detail}</div>

              {(plan.adaptation.recommendedAction ||
                plan.adaptation.status === "auto_rebalanced" ||
                plan.adaptation.status === "expired_rebalanced") && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {(plan.adaptation.status === "auto_rebalanced" ||
                    plan.adaptation.status === "expired_rebalanced") && (
                    <>
                      <button
                        type="button"
                        onClick={() =>
                          patchCatchUp({
                            target_mode: "by_days",
                            target_days: Math.max(1, Math.min(60, plan.estimatedDaysToClear)),
                            started_day: plan.studyDayKey,
                            target_end_date: plan.projectedClearDate,
                            baseline_daily_target: plan.todayReviewTargetTotal,
                            allow_intensive_cram: false,
                          })
                        }
                        className="rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-bold text-white transition hover:bg-amber-700"
                      >
                        Aceitar novo prazo ({formatShortDateBr(plan.projectedClearDate)})
                      </button>
                      {plan.adaptation.status === "auto_rebalanced" && (
                        <button
                          type="button"
                          onClick={() => patchCatchUp({ allow_intensive_cram: true })}
                          className="rounded-lg border border-amber-500/50 bg-white/80 px-2.5 py-1 text-[11px] font-semibold text-amber-900 transition hover:bg-white dark:border-amber-400/35 dark:bg-[#161B22] dark:text-amber-200"
                        >
                          Manter prazo antigo ({plan.adaptation.strictDailyNeeded}/dia)
                        </button>
                      )}
                    </>
                  )}

                  {plan.adaptation.recommendedAction === "switch_to_smart" && (
                    <button
                      type="button"
                      onClick={() => patchCatchUp({ strategy: "smart_triage" })}
                      className="rounded-lg bg-rose-600 px-2.5 py-1 text-[11px] font-bold text-white transition hover:bg-rose-700"
                    >
                      Usar ordem Inteligente
                    </button>
                  )}

                  {plan.adaptation.recommendedAction === "pause_new_cards" && (
                    <button
                      type="button"
                      onClick={() => patchCatchUp({ new_cards_policy: "pause" })}
                      className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white transition hover:bg-emerald-700"
                    >
                      Pausar cards novos
                    </button>
                  )}

                  {plan.adaptation.recommendedAction === "use_real_pace" &&
                    plan.adaptation.realActiveAvgPace !== null && (
                      <button
                        type="button"
                        onClick={() =>
                          patchCatchUp({
                            target_mode: "by_daily_cap",
                            daily_review_cap: Math.max(
                              15,
                              Math.round(plan.adaptation.realActiveAvgPace! * 1.1)
                            ),
                          })
                        }
                        className="rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-bold text-white transition hover:bg-indigo-700"
                      >
                        Ajustar para {Math.max(15, Math.round(plan.adaptation.realActiveAvgPace * 1.1))}/dia
                      </button>
                    )}
                </div>
              )}
            </div>
          )}
        </div>
      </section>

      {/* ============================================================
          2. ESCOLHA O RITMO (3 opções prontas + ajuste fino em 1 linha)
      ============================================================ */}
      <section className="rounded-2xl border border-slate-200/90 bg-white p-4 dark:border-white/[0.1] dark:bg-[#161B22]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h5 className="text-xs font-extrabold text-slate-900 dark:text-[#F0F6FC]">
            Escolha seu ritmo
          </h5>

          <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-[11px] font-semibold dark:bg-[#0D1117]">
            <button
              type="button"
              onClick={() => patchCatchUp({ target_mode: "by_days" })}
              className={`rounded-md px-2.5 py-1 transition ${
                activeGoalTab === "by_days"
                  ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Por prazo
            </button>
            <button
              type="button"
              onClick={() => patchCatchUp({ target_mode: "by_daily_cap" })}
              className={`rounded-md px-2.5 py-1 transition ${
                activeGoalTab === "by_daily_cap"
                  ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              Limite por dia
            </button>
          </div>
        </div>

        {activeGoalTab === "by_days" ? (
          <div className="mt-3 space-y-3">
            {/* 3 cenários prontos proporcionais ao backlog real */}
            {quickPresets.length > 0 && (
              <div className="grid grid-cols-3 gap-2">
                {quickPresets.map((preset) => {
                  const selected = catchUp.target_days === preset.targetDays;
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => {
                        patchCatchUp({ target_mode: "by_days", target_days: preset.targetDays });
                        setSelectedDayIdx(0);
                      }}
                      className={`group relative flex flex-col items-start rounded-xl border p-2.5 text-left transition active:scale-[0.985] ${
                        selected
                          ? "border-indigo-600 bg-indigo-600 text-white shadow-xs dark:border-sky-400 dark:bg-sky-500 dark:text-slate-950"
                          : "border-slate-200 bg-slate-50/70 text-slate-900 hover:border-slate-300 hover:bg-slate-100/80 dark:border-white/[0.1] dark:bg-[#0D1117]/70 dark:text-[#F0F6FC] dark:hover:border-white/20"
                      }`}
                    >
                      <div className="flex w-full items-center justify-between gap-1">
                        <span
                          className={`text-[11px] font-bold ${
                            selected
                              ? "text-white/90 dark:text-slate-950/85"
                              : "text-slate-600 dark:text-[#9BA3B0]"
                          }`}
                        >
                          {preset.label}
                        </span>
                        {preset.recommended && (
                          <span
                            className={`rounded px-1 py-px text-[9px] font-extrabold uppercase ${
                              selected
                                ? "bg-white/20 text-white dark:bg-slate-950/20 dark:text-slate-950"
                                : "bg-indigo-500/12 text-indigo-700 dark:bg-sky-400/15 dark:text-sky-300"
                            }`}
                          >
                            Rec.
                          </span>
                        )}
                      </div>
                      <div className="mt-1 text-base font-extrabold leading-tight tabular-nums">
                        {preset.targetDays} {preset.targetDays === 1 ? "dia" : "dias"}
                      </div>
                      <div
                        className={`mt-0.5 text-[10.5px] font-semibold tabular-nums ${
                          selected
                            ? "text-white/85 dark:text-slate-950/80"
                            : "text-slate-500 dark:text-[#8B949E]"
                        }`}
                      >
                        ~{preset.avgDailyReviews}/dia · {formatDurationPt(preset.avgDailyMinutes)}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}

            {/* Controle deslizante suave + stepper para qualquer prazo */}
            <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3 py-2.5 dark:border-white/[0.08] dark:bg-[#0D1117]/60">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11.5px] font-semibold text-slate-700 dark:text-[#C9D1D9]">
                  Ajustar prazo exato
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    aria-label="Diminuir prazo em 1 dia"
                    onClick={() =>
                      patchCatchUp({
                        target_mode: "by_days",
                        target_days: Math.max(1, catchUp.target_days - 1),
                      })
                    }
                    className={`inline-flex h-7 w-7 items-center justify-center rounded-lg border transition active:scale-95 ${subtleBtnClass}`}
                  >
                    <Minus className="h-3.5 w-3.5" />
                  </button>
                  <input
                    type="number"
                    min={1}
                    max={60}
                    aria-label="Prazo em dias"
                    value={catchUp.target_days}
                    onChange={(e) =>
                      patchCatchUp({
                        target_mode: "by_days",
                        target_days: clampInputInt(e.target.value, 7, 1, 60),
                      })
                    }
                    className={`h-7 w-14 rounded-lg border px-1.5 text-center text-xs font-extrabold tabular-nums ${inputSurfaceClass}`}
                  />
                  <button
                    type="button"
                    aria-label="Aumentar prazo em 1 dia"
                    onClick={() =>
                      patchCatchUp({
                        target_mode: "by_days",
                        target_days: Math.min(60, catchUp.target_days + 1),
                      })
                    }
                    className={`inline-flex h-7 w-7 items-center justify-center rounded-lg border transition active:scale-95 ${subtleBtnClass}`}
                  >
                    <Plus className="h-3.5 w-3.5" />
                  </button>
                  <span className="text-[11px] font-semibold text-slate-500 dark:text-[#8B949E]">
                    {catchUp.target_days === 1 ? "dia" : "dias"}
                  </span>
                </div>
              </div>
              <input
                type="range"
                min={1}
                max={30}
                value={Math.min(30, catchUp.target_days)}
                onChange={(e) =>
                  patchCatchUp({
                    target_mode: "by_days",
                    target_days: clampInputInt(e.target.value, 7, 1, 60),
                  })
                }
                aria-label="Selecionar prazo em dias"
                className="mt-2.5 h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-200 accent-indigo-600 dark:bg-white/15 dark:accent-sky-400"
              />
              <div className="mt-1 flex justify-between text-[10px] font-medium tabular-nums text-slate-400 dark:text-[#7D8590]">
                <span>1 dia (intensivo)</span>
                <span>15 dias</span>
                <span>30 dias (leve)</span>
              </div>
            </div>
          </div>
        ) : (
          <div className="mt-3 space-y-2.5 rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-white/[0.08] dark:bg-[#0D1117]/60">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11.5px] font-semibold text-slate-700 dark:text-[#C9D1D9]">
                Máximo de revisões por dia
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  aria-label="Diminuir limite em 10 revisões"
                  onClick={() =>
                    patchCatchUp({
                      target_mode: "by_daily_cap",
                      daily_review_cap: Math.max(10, catchUp.daily_review_cap - 10),
                    })
                  }
                  className={`inline-flex h-7 w-7 items-center justify-center rounded-lg border transition active:scale-95 ${subtleBtnClass}`}
                >
                  <Minus className="h-3.5 w-3.5" />
                </button>
                <input
                  type="number"
                  min={10}
                  max={2000}
                  aria-label="Máximo de revisões por dia"
                  value={catchUp.daily_review_cap}
                  onChange={(e) =>
                    patchCatchUp({
                      target_mode: "by_daily_cap",
                      daily_review_cap: clampInputInt(e.target.value, 100, 10, 2000),
                    })
                  }
                  className={`h-7 w-16 rounded-lg border px-1.5 text-center text-xs font-extrabold tabular-nums ${inputSurfaceClass}`}
                />
                <button
                  type="button"
                  aria-label="Aumentar limite em 10 revisões"
                  onClick={() =>
                    patchCatchUp({
                      target_mode: "by_daily_cap",
                      daily_review_cap: Math.min(2000, catchUp.daily_review_cap + 10),
                    })
                  }
                  className={`inline-flex h-7 w-7 items-center justify-center rounded-lg border transition active:scale-95 ${subtleBtnClass}`}
                >
                  <Plus className="h-3.5 w-3.5" />
                </button>
                <span className="text-[11px] font-semibold text-slate-500 dark:text-[#8B949E]">/dia</span>
              </div>
            </div>

            <input
              type="range"
              min={20}
              max={300}
              step={5}
              value={Math.min(300, Math.max(20, catchUp.daily_review_cap))}
              onChange={(e) =>
                patchCatchUp({
                  target_mode: "by_daily_cap",
                  daily_review_cap: clampInputInt(e.target.value, 100, 10, 2000),
                })
              }
              aria-label="Selecionar limite diário de revisões"
              className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-200 accent-indigo-600 dark:bg-white/15 dark:accent-sky-400"
            />

            <div className="flex flex-wrap gap-1.5">
              {CAP_QUICK_CHIPS.map((cap) => (
                <button
                  key={cap}
                  type="button"
                  onClick={() => patchCatchUp({ target_mode: "by_daily_cap", daily_review_cap: cap })}
                  className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold tabular-nums transition ${
                    catchUp.daily_review_cap === cap
                      ? "border-indigo-600 bg-indigo-600 text-white dark:border-sky-400 dark:bg-sky-500 dark:text-slate-950"
                      : subtleBtnClass
                  }`}
                >
                  {cap}/dia
                </button>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* ============================================================
          3. VISÃO VISUAL DO PLANO (Calendário Mensal + Gráfico + Lista)
      ============================================================ */}
      {plan.schedule.length > 0 && (
        <section className="rounded-2xl border border-slate-200/90 bg-white p-4 dark:border-white/[0.1] dark:bg-[#161B22]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h5 className="text-xs font-extrabold text-slate-900 dark:text-[#F0F6FC]">
                Como seu atraso zera dia a dia
              </h5>
              <p className="text-[11px] text-slate-500 dark:text-[#8B949E]">
                {scheduleView === "calendar"
                  ? "Atualiza automaticamente todos os dias conforme você faz os cards."
                  : scheduleView === "chart"
                    ? "Toque em qualquer dia para ver quantos cards saem do atraso."
                    : "Resumo completo de revisões e saldo restante por dia."}
              </p>
            </div>

            <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-[11px] font-semibold dark:bg-[#0D1117]">
              <button
                type="button"
                onClick={() => setScheduleView("calendar")}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 transition ${
                  scheduleView === "calendar"
                    ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <Calendar className="h-3 w-3" />
                <span>Calendário</span>
              </button>
              <button
                type="button"
                onClick={() => setScheduleView("chart")}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 transition ${
                  scheduleView === "chart"
                    ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <BarChart3 className="h-3 w-3" />
                <span>Gráfico</span>
              </button>
              <button
                type="button"
                onClick={() => setScheduleView("list")}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 transition ${
                  scheduleView === "list"
                    ? "bg-white text-slate-950 shadow-2xs dark:bg-[#1F2630] dark:text-[#F0F6FC]"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                <List className="h-3 w-3" />
                <span>Lista</span>
              </button>
            </div>
          </div>

          {scheduleView === "calendar" ? (
            <div className="mt-3.5 space-y-3">
              {/* Cabeçalho do mês com navegação e resumo */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    aria-label="Mês anterior"
                    onClick={() => setCalendarOffsetMonths((v) => v - 1)}
                    className={`relative inline-flex h-7 w-7 items-center justify-center rounded-lg border transition active:scale-95 ${subtleBtnClass}`}
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                    {calendarMonth.hasPrevActivityMonth && (
                      <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-emerald-500" />
                    )}
                  </button>
                  <span className="min-w-[126px] text-center text-xs font-extrabold text-slate-900 dark:text-[#F0F6FC]">
                    {MONTH_NAMES_PT[calendarMonth.month - 1]} {calendarMonth.year}
                  </span>
                  <button
                    type="button"
                    aria-label="Próximo mês"
                    onClick={() => setCalendarOffsetMonths((v) => v + 1)}
                    className={`relative inline-flex h-7 w-7 items-center justify-center rounded-lg border transition active:scale-95 ${subtleBtnClass}`}
                  >
                    <ChevronRight className="h-3.5 w-3.5" />
                    {calendarMonth.hasNextPlanMonth && (
                      <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-indigo-500 dark:bg-sky-400" />
                    )}
                  </button>
                </div>

                <div className="flex items-center gap-2 text-[11px] tabular-nums">
                  {calendarOffsetMonths !== 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        setCalendarOffsetMonths(0);
                        setSelectedCalendarDate(plan.studyDayKey);
                      }}
                      className="rounded-md bg-indigo-500/12 px-2 py-0.5 text-[10.5px] font-bold text-indigo-700 transition hover:bg-indigo-500/20 dark:bg-sky-400/15 dark:text-sky-300"
                    >
                      Hoje
                    </button>
                  )}
                  <span className="font-semibold text-slate-500 dark:text-[#8B949E]">
                    {calendarMonth.plannedDaysInMonth > 0
                      ? `${calendarMonth.plannedDaysInMonth} ${
                          calendarMonth.plannedDaysInMonth === 1 ? "dia" : "dias"
                        } · ${calendarMonth.totalPlannedCardsInMonth} cards`
                      : calendarMonth.completedDaysInMonth > 0
                        ? `${calendarMonth.completedDaysInMonth} ${
                            calendarMonth.completedDaysInMonth === 1 ? "dia concluído" : "dias concluídos"
                          }`
                        : "Mês livre"}
                  </span>
                </div>
              </div>

              {/* Dias da semana */}
              <div className="grid grid-cols-7 gap-1 text-center text-[10px] font-bold uppercase tracking-wide text-slate-400 sm:gap-1.5 dark:text-[#7D8590]">
                {WEEKDAY_SHORT.map((wd) => (
                  <div key={wd} className="py-0.5">
                    {wd}
                  </div>
                ))}
              </div>

              {/* Grade mensal interativa */}
              <div className="grid grid-cols-7 gap-1 sm:gap-1.5">
                {calendarMonth.cells.map((cell) => {
                  const isSelected = selectedCalendarCell?.dateKey === cell.dateKey;
                  const isTodayDone =
                    cell.isToday && cell.todayRemainingCards === 0 && cell.todayDoneReviews > 0;
                  const todayTotalForBar = cell.todayDoneReviews + cell.todayRemainingCards;
                  const todayBarPct =
                    cell.isToday && todayTotalForBar > 0
                      ? Math.min(100, Math.round((cell.todayDoneReviews / todayTotalForBar) * 100))
                      : 0;

                  let surfaceClass =
                    "border-slate-100 bg-slate-50/45 text-slate-400 hover:bg-slate-100/70 dark:border-white/[0.05] dark:bg-white/[0.015] dark:text-[#6E7681] dark:hover:bg-white/[0.04]";
                  if (cell.isClearDay || isTodayDone) {
                    surfaceClass =
                      "border-emerald-300/80 bg-emerald-50/90 text-emerald-950 hover:bg-emerald-100/80 dark:border-emerald-400/40 dark:bg-emerald-500/15 dark:text-emerald-200 dark:hover:bg-emerald-500/22";
                  } else if (cell.scheduleItem || (cell.isToday && cell.todayRemainingCards > 0)) {
                    if (cell.intensity === 3) {
                      surfaceClass =
                        "border-indigo-300/90 bg-indigo-100/80 text-indigo-950 hover:bg-indigo-100 dark:border-sky-400/40 dark:bg-sky-500/20 dark:text-sky-100 dark:hover:bg-sky-500/28";
                    } else if (cell.intensity === 2) {
                      surfaceClass =
                        "border-indigo-200/85 bg-indigo-50/80 text-indigo-950 hover:bg-indigo-100/70 dark:border-sky-400/30 dark:bg-sky-500/12 dark:text-sky-100 dark:hover:bg-sky-500/20";
                    } else {
                      surfaceClass =
                        "border-indigo-200/60 bg-indigo-50/45 text-slate-800 hover:bg-indigo-50/90 dark:border-sky-400/20 dark:bg-sky-500/[0.07] dark:text-[#E6EDF3] dark:hover:bg-sky-500/15";
                    }
                  } else if (cell.pastLog) {
                    surfaceClass =
                      "border-emerald-200/75 bg-emerald-50/55 text-emerald-900 hover:bg-emerald-50 dark:border-emerald-500/25 dark:bg-emerald-500/[0.08] dark:text-emerald-200";
                  } else if (cell.inCurrentMonth) {
                    surfaceClass =
                      "border-slate-200/70 bg-white text-slate-600 hover:bg-slate-50 dark:border-white/[0.06] dark:bg-[#0D1117]/40 dark:text-[#8B949E] dark:hover:bg-white/[0.04]";
                  }

                  return (
                    <button
                      key={cell.dateKey}
                      type="button"
                      onClick={() => handleSelectCalendarCell(cell)}
                      className={`relative flex min-h-[54px] flex-col justify-between overflow-hidden rounded-xl border p-1.5 text-left transition active:scale-[0.97] sm:min-h-[60px] sm:p-2 ${surfaceClass} ${
                        !cell.inCurrentMonth ? "opacity-45 hover:opacity-85" : ""
                      } ${
                        isSelected
                          ? "ring-2 ring-indigo-600 ring-offset-1 ring-offset-white dark:ring-sky-400 dark:ring-offset-[#161B22]"
                          : cell.isToday
                            ? "ring-1 ring-amber-500/80 dark:ring-amber-400/70"
                            : ""
                      }`}
                    >
                      <div className="flex w-full items-center justify-between gap-0.5">
                        <span
                          className={`text-[10.5px] font-bold tabular-nums leading-none ${
                            cell.isToday
                              ? "text-indigo-700 dark:text-sky-300"
                              : cell.inCurrentMonth
                                ? ""
                                : "opacity-80"
                          }`}
                        >
                          {cell.dayOfMonth}
                        </span>

                        {cell.isToday ? (
                          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500 dark:bg-amber-400" />
                        ) : cell.isClearDay ? (
                          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500 dark:bg-emerald-400" />
                        ) : cell.pastLog ? (
                          <Check className="h-2.5 w-2.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                        ) : null}
                      </div>

                      <div className="mt-1 leading-none tabular-nums">
                        {isTodayDone ? (
                          <>
                            <div className="text-xs font-extrabold text-emerald-700 dark:text-emerald-300">
                              ✓ {cell.todayDoneReviews}
                            </div>
                            <div className="mt-0.5 text-[8.5px] font-bold text-emerald-700/80 dark:text-emerald-300/80">
                              feito
                            </div>
                          </>
                        ) : cell.isToday && cell.todayRemainingCards > 0 ? (
                          <>
                            <div className="text-xs font-extrabold sm:text-[13px]">
                              {cell.todayRemainingCards}
                            </div>
                            <div className="mt-0.5 text-[8.5px] font-semibold opacity-75">
                              {cell.todayDoneReviews > 0 ? "faltam" : "hoje"}
                            </div>
                          </>
                        ) : cell.scheduleItem ? (
                          <>
                            <div className="text-xs font-extrabold sm:text-[13px]">
                              {cell.scheduleItem.totalPlannedCards}
                            </div>
                            <div className="mt-0.5 text-[8.5px] font-semibold opacity-75">
                              {cell.isClearDay ? "zero!" : "cards"}
                            </div>
                          </>
                        ) : cell.pastLog ? (
                          <>
                            <div className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
                              {cell.pastLog.doneReviews}
                            </div>
                            <div className="mt-0.5 text-[8.5px] font-semibold text-emerald-700/75 dark:text-emerald-300/75">
                              feitos
                            </div>
                          </>
                        ) : null}
                      </div>

                      {/* Barra de progresso ao vivo dentro da célula de hoje */}
                      {cell.isToday && cell.todayDoneReviews > 0 && cell.todayRemainingCards > 0 && (
                        <div className="absolute inset-x-0 bottom-0 h-1 bg-slate-200/70 dark:bg-white/10">
                          <div
                            className="h-full bg-emerald-500 transition-all dark:bg-emerald-400"
                            style={{ width: `${todayBarPct}%` }}
                          />
                        </div>
                      )}
                    </button>
                  );
                })}
              </div>

              {/* Legenda compacta */}
              <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1 text-[10.5px] text-slate-500 dark:text-[#8B949E]">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-amber-500 dark:bg-amber-400" />
                  <span>Hoje (atualiza ao vivo)</span>
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-indigo-500/70 dark:bg-sky-400/70" />
                  <span>Dias do plano</span>
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-emerald-500" />
                  <span>Dia que zera / concluído</span>
                </span>
              </div>

              {/* Inspetor do dia selecionado no calendário */}
              {selectedCalendarCell && (
                <div className="rounded-xl border border-slate-200/90 bg-slate-50/80 p-3 dark:border-white/[0.08] dark:bg-[#0D1117]/75">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-xs font-extrabold text-slate-900 dark:text-[#F0F6FC]">
                      {selectedCalendarCell.isToday
                        ? "Hoje"
                        : selectedCalendarCell.scheduleItem?.dayIndex === 2
                          ? "Amanhã"
                          : selectedCalendarCell.scheduleItem
                            ? `Dia ${selectedCalendarCell.scheduleItem.dayIndex}`
                            : WEEKDAY_SHORT[selectedCalendarCell.weekday]}{" "}
                      · {WEEKDAY_FULL[selectedCalendarCell.weekday]},{" "}
                      {formatShortDateBr(selectedCalendarCell.dateKey)}
                    </div>

                    {selectedCalendarCell.isToday ? (
                      <span className="text-[11px] font-bold tabular-nums text-indigo-700 dark:text-sky-300">
                        {selectedCalendarCell.todayRemainingCards > 0
                          ? `Faltam ${selectedCalendarCell.todayRemainingCards} cards · ~${formatDurationPt(
                              plan.todayEstimatedMinutes
                            )}`
                          : "Meta de hoje concluída!"}
                      </span>
                    ) : selectedCalendarCell.scheduleItem ? (
                      <span className="text-[11px] font-bold tabular-nums text-indigo-700 dark:text-sky-300">
                        {selectedCalendarCell.scheduleItem.totalPlannedCards} cards · ~
                        {formatDurationPt(selectedCalendarCell.scheduleItem.estimatedMinutes)}
                      </span>
                    ) : selectedCalendarCell.pastLog ? (
                      <span className="text-[11px] font-bold tabular-nums text-emerald-700 dark:text-emerald-400">
                        ✓ {selectedCalendarCell.pastLog.doneReviews} feitas
                      </span>
                    ) : null}
                  </div>

                  {selectedCalendarCell.isToday ? (
                    <div className="mt-1.5 space-y-2">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] tabular-nums text-slate-600 dark:text-[#9BA3B0]">
                        {selectedCalendarCell.todayDoneReviews > 0 && (
                          <span>
                            <strong className="font-bold text-emerald-700 dark:text-emerald-400">
                              {selectedCalendarCell.todayDoneReviews}
                            </strong>{" "}
                            feitas hoje
                            <span className="ml-2 text-slate-300 dark:text-white/20">·</span>
                          </span>
                        )}
                        <span>
                          Meta de revisões:{" "}
                          <strong className="font-bold text-slate-900 dark:text-[#E6EDF3]">
                            {plan.todayReviewTargetTotal}
                          </strong>
                        </span>
                        {plan.todayLearningTotal > 0 && (
                          <>
                            <span className="text-slate-300 dark:text-white/20">+</span>
                            <span>
                              <strong className="font-bold text-rose-600 dark:text-rose-400">
                                {plan.todayLearningTotal}
                              </strong>{" "}
                              erros
                            </span>
                          </>
                        )}
                        {plan.todayNewTotal > 0 && (
                          <>
                            <span className="text-slate-300 dark:text-white/20">+</span>
                            <span>
                              <strong className="font-bold text-emerald-700 dark:text-emerald-400">
                                {plan.todayNewTotal}
                              </strong>{" "}
                              novos
                            </span>
                          </>
                        )}
                      </div>

                      {selectedCalendarCell.scheduleItem && (
                        <div className="text-[10.5px] tabular-nums text-slate-500 dark:text-[#8B949E]">
                          {selectedCalendarCell.scheduleItem.remainingBacklogAfter === 0 ? (
                            <span className="inline-flex items-center gap-1 font-bold text-emerald-700 dark:text-emerald-400">
                              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                              Você zera todo o atraso hoje!
                            </span>
                          ) : (
                            <>
                              Ao concluir hoje, restarão{" "}
                              <strong className="font-bold text-slate-800 dark:text-[#E6EDF3]">
                                {selectedCalendarCell.scheduleItem.remainingBacklogAfter}
                              </strong>{" "}
                              de {activeStartReviews} acumulados para os próximos dias.
                            </>
                          )}
                        </div>
                      )}
                    </div>
                  ) : selectedCalendarCell.scheduleItem ? (
                    <div className="mt-1.5 space-y-2">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] tabular-nums text-slate-600 dark:text-[#9BA3B0]">
                        <span>
                          <strong className="font-bold text-slate-900 dark:text-[#E6EDF3]">
                            {selectedCalendarCell.scheduleItem.plannedBacklogReviews}
                          </strong>{" "}
                          do atraso
                        </span>
                        {selectedCalendarCell.scheduleItem.projectedReboundReviews > 0 && (
                          <>
                            <span className="text-slate-300 dark:text-white/20">+</span>
                            <span>
                              <strong className="font-bold text-amber-700 dark:text-amber-300">
                                {selectedCalendarCell.scheduleItem.projectedReboundReviews}
                              </strong>{" "}
                              que voltam de dias anteriores
                            </span>
                          </>
                        )}
                        {selectedCalendarCell.scheduleItem.plannedNewCards > 0 && (
                          <>
                            <span className="text-slate-300 dark:text-white/20">+</span>
                            <span>
                              <strong className="font-bold text-emerald-700 dark:text-emerald-400">
                                {selectedCalendarCell.scheduleItem.plannedNewCards}
                              </strong>{" "}
                              novos
                            </span>
                          </>
                        )}
                      </div>

                      {selectedCalendarCell.scheduleItem.remainingBacklogAfter === 0 ? (
                        <div className="inline-flex items-center gap-1.5 text-[11px] font-bold text-emerald-700 dark:text-emerald-400">
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                          <span>Atraso zerado neste dia! Sua Rotina Normal volta no dia seguinte.</span>
                        </div>
                      ) : (
                        <div className="text-[10.5px] tabular-nums text-slate-500 dark:text-[#8B949E]">
                          Após este dia, restarão{" "}
                          <strong className="font-bold text-slate-800 dark:text-[#E6EDF3]">
                            {selectedCalendarCell.scheduleItem.remainingBacklogAfter}
                          </strong>{" "}
                          de {activeStartReviews} acumulados (
                          {Math.max(
                            1,
                            Math.min(
                              99,
                              Math.round(
                                ((activeStartReviews -
                                  selectedCalendarCell.scheduleItem.remainingBacklogAfter) /
                                  Math.max(1, activeStartReviews)) *
                                  100
                              )
                            )
                          )}
                          % zerado).
                        </div>
                      )}
                    </div>
                  ) : selectedCalendarCell.pastLog ? (
                    <p className="mt-1.5 text-[11px] text-slate-600 dark:text-[#9BA3B0]">
                      Você concluiu{" "}
                      <strong className="font-bold text-emerald-700 dark:text-emerald-400">
                        {selectedCalendarCell.pastLog.doneReviews} revisões
                      </strong>{" "}
                      neste dia
                      {selectedCalendarCell.pastLog.plannedReviews > 0
                        ? ` (meta era ${selectedCalendarCell.pastLog.plannedReviews})`
                        : ""}
                      .
                    </p>
                  ) : selectedCalendarCell.isAfterClear ? (
                    <p className="mt-1.5 inline-flex items-center gap-1.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-400">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                      <span>Tudo em dia! A partir desta data vale sua Rotina Normal.</span>
                    </p>
                  ) : (
                    <p className="mt-1.5 text-[11px] text-slate-500 dark:text-[#8B949E]">
                      Nenhuma revisão do plano agendada para este dia.
                    </p>
                  )}
                </div>
              )}
            </div>
          ) : scheduleView === "chart" ? (
            <div className="mt-3.5 space-y-3">
              {/* Gráfico de barras empilhadas (Fila atrasada + Retornos) */}
              <div className="overflow-x-auto pb-1">
                <div
                  className={`flex items-end gap-1.5 ${
                    plan.schedule.length <= 10 ? "w-full justify-between" : "w-max min-w-full"
                  }`}
                >
                  {plan.schedule.map((day, idx) => {
                    const isSelected = idx === safeSelectedIdx;
                    const isFinalZero = day.remainingBacklogAfter === 0;
                    const totalH = Math.max(
                      12,
                      Math.round((day.totalPlannedReviews / maxChartReviews) * 84)
                    );
                    const backlogShare =
                      day.totalPlannedReviews > 0
                        ? Math.round((day.plannedBacklogReviews / day.totalPlannedReviews) * 100)
                        : 100;
                    const reboundShare = 100 - backlogShare;
                    const shortLabel =
                      day.dayIndex === 1
                        ? "Hoje"
                        : day.dayIndex === 2
                          ? "Amanhã"
                          : WEEKDAY_SHORT[day.weekday];

                    return (
                      <button
                        key={day.dayIndex}
                        type="button"
                        onClick={() => setSelectedDayIdx(idx)}
                        className={`group flex flex-col items-center rounded-xl px-1.5 py-2 transition focus:outline-none ${
                          plan.schedule.length <= 10 ? "min-w-0 flex-1" : "w-13 shrink-0"
                        } ${
                          isSelected
                            ? "bg-indigo-50 ring-1 ring-indigo-400/70 dark:bg-sky-500/12 dark:ring-sky-400/60"
                            : "hover:bg-slate-100/80 dark:hover:bg-white/[0.04]"
                        }`}
                      >
                        <span
                          className={`text-[10.5px] font-extrabold tabular-nums ${
                            isSelected
                              ? "text-indigo-700 dark:text-sky-300"
                              : "text-slate-600 dark:text-[#9BA3B0]"
                          }`}
                        >
                          {day.totalPlannedReviews}
                        </span>

                        <div className="mt-1.5 flex h-[84px] w-full max-w-[34px] items-end justify-center">
                          <div
                            className="flex w-full flex-col-reverse overflow-hidden rounded-t-md rounded-b-sm transition-all"
                            style={{ height: `${totalH}px` }}
                          >
                            <div
                              className={`w-full transition-colors ${
                                isFinalZero
                                  ? isSelected
                                    ? "bg-emerald-600 dark:bg-emerald-400"
                                    : "bg-emerald-500/85 dark:bg-emerald-500/80"
                                  : isSelected
                                    ? "bg-indigo-600 dark:bg-sky-400"
                                    : "bg-indigo-500/75 group-hover:bg-indigo-500 dark:bg-sky-500/65 dark:group-hover:bg-sky-400/85"
                              }`}
                              style={{ height: `${backlogShare}%` }}
                            />
                            {reboundShare > 0 && (
                              <div
                                className={`w-full ${
                                  isSelected
                                    ? "bg-amber-400 dark:bg-amber-300"
                                    : "bg-amber-300/85 dark:bg-amber-400/65"
                                }`}
                                style={{ height: `${reboundShare}%` }}
                              />
                            )}
                          </div>
                        </div>

                        <span
                          className={`mt-1.5 truncate text-[10px] font-bold ${
                            isSelected
                              ? "text-slate-950 dark:text-[#F0F6FC]"
                              : "text-slate-600 dark:text-[#9BA3B0]"
                          }`}
                        >
                          {shortLabel}
                        </span>
                        <span className="text-[9.5px] tabular-nums text-slate-400 dark:text-[#7D8590]">
                          {formatShortDateBr(day.dateKey)}
                        </span>
                        {isFinalZero ? (
                          <span className="mt-0.5 rounded-full bg-emerald-500/15 px-1.5 py-px text-[8.5px] font-extrabold text-emerald-700 dark:text-emerald-300">
                            Zero!
                          </span>
                        ) : day.isWeekend && catchUp.lighter_weekends ? (
                          <span className="mt-0.5 rounded-full bg-sky-500/15 px-1.5 py-px text-[8.5px] font-bold text-sky-700 dark:text-sky-300">
                            Leve
                          </span>
                        ) : (
                          <span className="mt-0.5 h-[14px]" />
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Legenda clara (explica a diferença entre fila atrasada e retornos sem jargão) */}
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[10.5px] text-slate-500 dark:text-[#8B949E]">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-indigo-500 dark:bg-sky-400" />
                  <span>
                    Fila atrasada (<strong className="font-bold text-slate-700 dark:text-[#C9D1D9]">{activeStartReviews}</strong>)
                  </span>
                </span>
                {plan.totalProjectedRebound > 0 && (
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2.5 w-2.5 rounded-xs bg-amber-400 dark:bg-amber-300" />
                    <span>
                      Revisões que voltam no caminho (
                      <strong className="font-bold text-slate-700 dark:text-[#C9D1D9]">
                        +{plan.totalProjectedRebound}
                      </strong>
                      )
                    </span>
                  </span>
                )}
              </div>

              {/* Inspetor do dia selecionado — mostra a conta exata daquele dia */}
              {selectedDay && (
                <div className="rounded-xl border border-slate-200/90 bg-slate-50/80 p-3 dark:border-white/[0.08] dark:bg-[#0D1117]/75">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-xs font-extrabold text-slate-900 dark:text-[#F0F6FC]">
                      {selectedDay.dayIndex === 1
                        ? "Hoje"
                        : selectedDay.dayIndex === 2
                          ? "Amanhã"
                          : `Dia ${selectedDay.dayIndex}`}{" "}
                      · {WEEKDAY_FULL[selectedDay.weekday]}, {formatShortDateBr(selectedDay.dateKey)}
                    </div>
                    <span className="text-[11px] font-bold tabular-nums text-indigo-700 dark:text-sky-300">
                      {selectedDay.totalPlannedCards} cards · ~{formatDurationPt(selectedDay.estimatedMinutes)}
                    </span>
                  </div>

                  {/* Explicação em português claro de o que compõe o dia */}
                  <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] tabular-nums text-slate-600 dark:text-[#9BA3B0]">
                    <span>
                      <strong className="font-bold text-slate-900 dark:text-[#E6EDF3]">
                        {selectedDay.plannedBacklogReviews}
                      </strong>{" "}
                      do atraso
                    </span>
                    {selectedDay.projectedReboundReviews > 0 && (
                      <>
                        <span className="text-slate-300 dark:text-white/20">+</span>
                        <span>
                          <strong className="font-bold text-amber-700 dark:text-amber-300">
                            {selectedDay.projectedReboundReviews}
                          </strong>{" "}
                          que voltam de dias anteriores
                        </span>
                      </>
                    )}
                    {selectedDay.plannedLearningCards > 0 && (
                      <>
                        <span className="text-slate-300 dark:text-white/20">+</span>
                        <span>
                          <strong className="font-bold text-rose-600 dark:text-rose-400">
                            {selectedDay.plannedLearningCards}
                          </strong>{" "}
                          erros pendentes
                        </span>
                      </>
                    )}
                    {selectedDay.plannedNewCards > 0 && (
                      <>
                        <span className="text-slate-300 dark:text-white/20">+</span>
                        <span>
                          <strong className="font-bold text-emerald-700 dark:text-emerald-400">
                            {selectedDay.plannedNewCards}
                          </strong>{" "}
                          novos
                        </span>
                      </>
                    )}
                  </div>

                  {/* Progresso do atraso após este dia */}
                  <div className="mt-2.5">
                    {selectedDay.remainingBacklogAfter === 0 ? (
                      <div className="inline-flex items-center gap-1.5 text-[11.5px] font-bold text-emerald-700 dark:text-emerald-400">
                        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                        <span>Atraso zerado! No dia seguinte sua Rotina Normal volta ao normal.</span>
                      </div>
                    ) : (
                      <>
                        <div className="flex items-center justify-between text-[10.5px] tabular-nums">
                          <span className="text-slate-500 dark:text-[#8B949E]">
                            Após este dia, restarão{" "}
                            <strong className="font-bold text-slate-800 dark:text-[#E6EDF3]">
                              {selectedDay.remainingBacklogAfter}
                            </strong>{" "}
                            de {activeStartReviews} acumulados
                          </span>
                          <span className="font-bold text-indigo-700 dark:text-sky-300">
                            {Math.max(
                              1,
                              Math.min(
                                99,
                                Math.round(
                                  ((activeStartReviews - selectedDay.remainingBacklogAfter) /
                                    Math.max(1, activeStartReviews)) *
                                    100
                                )
                              )
                            )}
                            % zerado
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-white/10">
                          <div
                            className="h-full rounded-full bg-indigo-600 transition-all dark:bg-sky-400"
                            style={{
                              width: `${Math.max(
                                4,
                                Math.min(
                                  100,
                                  Math.round(
                                    ((activeStartReviews - selectedDay.remainingBacklogAfter) /
                                      Math.max(1, activeStartReviews)) *
                                      100
                                  )
                                )
                              )}%`,
                            }}
                          />
                        </div>
                      </>
                    )}
                  </div>
                </div>
              )}
            </div>
          ) : (
            /* Modo Lista limpa */
            <div className="mt-3 space-y-1.5">
              {visibleListSchedule.map((day) => {
                const clearedPct = Math.max(
                  0,
                  Math.min(
                    100,
                    Math.round(
                      ((activeStartReviews - day.remainingBacklogAfter) / Math.max(1, activeStartReviews)) * 100
                    )
                  )
                );
                const label =
                  day.dayIndex === 1
                    ? `Hoje · ${formatShortDateBr(day.dateKey)}`
                    : day.dayIndex === 2
                      ? `Amanhã · ${formatShortDateBr(day.dateKey)}`
                      : `Dia ${day.dayIndex} · ${formatShortDateBr(day.dateKey)}`;
                return (
                  <div
                    key={day.dayIndex}
                    className="flex items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-slate-50/60 px-3 py-2 text-[11.5px] tabular-nums dark:border-white/[0.08] dark:bg-[#0D1117]/60"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 font-bold text-slate-900 dark:text-[#F0F6FC]">
                        <span>{label}</span>
                        <span className="text-[10.5px] font-normal text-slate-400 dark:text-[#7D8590]">
                          ({WEEKDAY_SHORT[day.weekday]})
                        </span>
                      </div>
                      <div className="text-[10.5px] text-slate-500 dark:text-[#8B949E]">
                        {day.plannedBacklogReviews} do atraso
                        {day.projectedReboundReviews > 0 ? ` + ${day.projectedReboundReviews} retornos` : ""}
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-3 text-right">
                      <div>
                        <div className="font-extrabold text-slate-900 dark:text-[#F0F6FC]">
                          {day.totalPlannedCards} cards
                        </div>
                        <div className="text-[10px] text-slate-500 dark:text-[#8B949E]">
                          ~{formatDurationPt(day.estimatedMinutes)}
                        </div>
                      </div>
                      <span
                        className={`min-w-[74px] rounded-lg px-2 py-1 text-center text-[10.5px] font-bold ${
                          day.remainingBacklogAfter === 0
                            ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                            : "bg-slate-200/70 text-slate-600 dark:bg-white/[0.07] dark:text-[#9BA3B0]"
                        }`}
                      >
                        {day.remainingBacklogAfter === 0 ? "Zerado!" : `${clearedPct}% feito`}
                      </span>
                    </div>
                  </div>
                );
              })}

              {plan.schedule.length > 10 && (
                <button
                  type="button"
                  onClick={() => setShowAllListDays((v) => !v)}
                  className={`flex w-full items-center justify-center gap-1 rounded-xl border py-1.5 text-[11px] font-semibold transition ${subtleBtnClass}`}
                >
                  {showAllListDays ? (
                    <>
                      <ChevronUp className="h-3.5 w-3.5" />
                      <span>Mostrar menos</span>
                    </>
                  ) : (
                    <>
                      <ChevronDown className="h-3.5 w-3.5" />
                      <span>Ver todos os {plan.schedule.length} dias</span>
                    </>
                  )}
                </button>
              )}
            </div>
          )}
        </section>
      )}

      {/* ============================================================
          4. O QUE VOCÊ VAI FAZER HOJE POR MATÉRIA
      ============================================================ */}
      {activeTodayDecks.length > 0 && (
        <section className="rounded-2xl border border-slate-200/90 bg-white p-4 dark:border-white/[0.1] dark:bg-[#161B22]">
          <div className="flex items-center justify-between gap-2">
            <h5 className="text-xs font-extrabold text-slate-900 dark:text-[#F0F6FC]">
              Divisão de hoje por matéria
            </h5>
            <span className="text-[11px] font-semibold tabular-nums text-slate-500 dark:text-[#8B949E]">
              {plan.todayReviewTargetTotal} revisões no total
            </span>
          </div>

          <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
            {activeTodayDecks.map((alloc) => {
              const visual = getAreaVisualMeta(alloc.deck);
              const sharePct = Math.max(
                6,
                Math.min(100, Math.round((alloc.todayReviewLimit / Math.max(1, plan.todayReviewTargetTotal)) * 100))
              );
              return (
                <div
                  key={alloc.deck}
                  className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3 py-2 dark:border-white/[0.08] dark:bg-[#0D1117]/60"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className={`h-2 w-2 shrink-0 rounded-full ${visual.dotColor}`} />
                      <span className="truncate text-[11.5px] font-bold text-slate-800 dark:text-[#E6EDF3]">
                        {alloc.deck}
                      </span>
                    </div>
                    <span className="shrink-0 text-xs font-extrabold tabular-nums text-indigo-700 dark:text-sky-300">
                      {alloc.todayReviewLimit}
                    </span>
                  </div>
                  <div className="mt-1.5 flex items-center gap-2">
                    <div className="h-1 flex-1 overflow-hidden rounded-full bg-slate-200/80 dark:bg-white/[0.08]">
                      <div
                        className="h-full rounded-full bg-indigo-500/75 dark:bg-sky-400/80"
                        style={{ width: `${sharePct}%` }}
                      />
                    </div>
                    <span className="shrink-0 text-[10px] tabular-nums text-slate-400 dark:text-[#7D8590]">
                      de {alloc.pendingReviews + alloc.doneReviewToday}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* ============================================================
          5. REGRAS DO PLANO (Resumo em 1 linha + Personalizar recolhido)
      ============================================================ */}
      <section className="rounded-2xl border border-slate-200/90 bg-slate-50/70 dark:border-white/[0.1] dark:bg-[#0D1117]/60">
        <button
          type="button"
          onClick={() => setCustomizeOpen((v) => !v)}
          className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition hover:bg-slate-100/60 dark:hover:bg-white/[0.03]"
        >
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
              <SlidersHorizontal className="h-3.5 w-3.5 shrink-0 text-slate-400" />
              <span>Personalizar regras do plano</span>
              {customRuleCount > 0 && (
                <span className="rounded-full bg-indigo-500/15 px-1.5 py-px text-[10px] font-bold text-indigo-700 dark:bg-sky-400/15 dark:text-sky-300">
                  {customRuleCount}
                </span>
              )}
            </div>
            <div className="mt-0.5 truncate text-[11px] text-slate-500 dark:text-[#8B949E]">
              {activeStrategyInfo.shortLabel} · {formatNewCardsSummary(catchUp.new_cards_policy)} ·{" "}
              {catchUp.included_decks.length > 0
                ? `${plan.activeDecks.length} de ${plan.allDecks.length} matérias`
                : "Todas as matérias"}
              {catchUp.lighter_weekends ? " · Fins de semana leves" : ""}
            </div>
          </div>
          {customizeOpen ? (
            <ChevronUp className="h-4 w-4 shrink-0 text-slate-400" />
          ) : (
            <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
          )}
        </button>

        {customizeOpen && (
          <div className="space-y-4 border-t border-slate-200/80 p-4 dark:border-white/[0.08]">
            {/* Cards novos */}
            <div>
              <div className="mb-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
                Cards novos durante o plano
              </div>
              <div className="grid grid-cols-3 gap-1.5">
                {(
                  [
                    ["pause", "Pausar (Rec.)"],
                    ["reduced", "Reduzir (25%)"],
                    ["keep", "Manter normal"],
                  ] as Array<[AnkiCatchUpNewPolicy, string]>
                ).map(([pol, label]) => (
                  <button
                    key={pol}
                    type="button"
                    onClick={() => patchCatchUp({ new_cards_policy: pol })}
                    className={`rounded-xl border px-2 py-1.5 text-[11px] font-semibold transition ${
                      catchUp.new_cards_policy === pol
                        ? "border-indigo-600 bg-indigo-600 text-white dark:border-sky-400 dark:bg-sky-500 dark:text-slate-950"
                        : subtleBtnClass
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {/* Ordem de revisão */}
            <div className="border-t border-slate-200/70 pt-3.5 dark:border-white/[0.08]">
              <div className="mb-1.5 flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
                <Sparkles className="h-3.5 w-3.5 text-amber-500" />
                <span>Ordem de revisão</span>
              </div>
              <div className="grid grid-cols-2 gap-1.5">
                {PRIMARY_STRATEGIES.map((st) => {
                  const active = catchUp.strategy === st.id;
                  return (
                    <button
                      key={st.id}
                      type="button"
                      onClick={() => patchCatchUp({ strategy: st.id })}
                      className={`flex items-center justify-between gap-1 rounded-xl border px-2.5 py-2 text-left text-[11px] font-semibold transition ${
                        active
                          ? "border-indigo-600 bg-indigo-600 text-white dark:border-sky-400 dark:bg-sky-500 dark:text-slate-950"
                          : subtleBtnClass
                      }`}
                    >
                      <span className="truncate">{st.label}</span>
                      {st.recommended && (
                        <span
                          className={`shrink-0 rounded px-1 py-px text-[9px] font-extrabold uppercase ${
                            active
                              ? "bg-white/20 text-white dark:bg-slate-950/20 dark:text-slate-950"
                              : "bg-indigo-500/12 text-indigo-700 dark:bg-sky-400/15 dark:text-sky-300"
                          }`}
                        >
                          Rec.
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
              <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500 dark:text-[#8B949E]">
                {activeStrategyInfo.hint}
              </p>
            </div>

            {/* Fins de semana & Retornos */}
            <div className="space-y-2.5 border-t border-slate-200/70 pt-3.5 dark:border-white/[0.08]">
              <label className="flex cursor-pointer items-center justify-between gap-3">
                <span className="min-w-0">
                  <span className="block text-[11.5px] font-semibold text-slate-800 dark:text-[#E6EDF3]">
                    Fins de semana mais leves
                  </span>
                  <span className="block text-[10.5px] text-slate-500 dark:text-[#8B949E]">
                    Diminui a meta aos sábados e domingos (60%) e compensa nos dias úteis.
                  </span>
                </span>
                <input
                  type="checkbox"
                  checked={catchUp.lighter_weekends}
                  onChange={(e) => patchCatchUp({ lighter_weekends: e.target.checked })}
                  className="h-4 w-4 shrink-0 rounded border-slate-300 accent-indigo-600"
                />
              </label>

              <label className="flex cursor-pointer items-center justify-between gap-3">
                <span className="min-w-0">
                  <span className="block text-[11.5px] font-semibold text-slate-800 dark:text-[#E6EDF3]">
                    Considerar revisões que voltam no período
                  </span>
                  <span className="block text-[10.5px] text-slate-500 dark:text-[#8B949E]">
                    Mantém a previsão realista incluindo cards revisados que retornam antes do fim do plano.
                  </span>
                </span>
                <input
                  type="checkbox"
                  checked={catchUp.include_rebound}
                  onChange={(e) => patchCatchUp({ include_rebound: e.target.checked })}
                  className="h-4 w-4 shrink-0 rounded border-slate-300 accent-indigo-600"
                />
              </label>
            </div>

            {/* Tempo médio por card */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-3.5 dark:border-white/[0.08]">
              <span className="inline-flex items-center gap-1 text-[11.5px] font-semibold text-slate-700 dark:text-[#C9D1D9]">
                <Clock className="h-3.5 w-3.5 text-slate-400" />
                Tempo médio por card
              </span>
              <div className="flex flex-wrap gap-1">
                {CATCH_UP_SECONDS_PRESETS.map((sec) => (
                  <button
                    key={sec}
                    type="button"
                    onClick={() => patchCatchUp({ seconds_per_card: sec })}
                    className={`rounded-lg border px-2.5 py-0.5 text-[11px] font-semibold tabular-nums transition ${
                      catchUp.seconds_per_card === sec
                        ? "border-indigo-600 bg-indigo-600 text-white dark:border-sky-400 dark:bg-sky-500 dark:text-slate-950"
                        : subtleBtnClass
                    }`}
                  >
                    {sec}s
                  </button>
                ))}
              </div>
            </div>

            {/* Seleção e prioridade de baralhos */}
            {plan.deckAllocations.length > 0 && (
              <div className="border-t border-slate-200/70 pt-3.5 dark:border-white/[0.08]">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
                    <Layers className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                    Matérias incluídas
                  </span>
                  <div className="flex gap-1">
                    {(
                      [
                        ["proportional", "Proporcional"],
                        ["balanced", "Igualar matérias"],
                      ] as Array<[AnkiCatchUpDeckDistribution, string]>
                    ).map(([dist, label]) => (
                      <button
                        key={dist}
                        type="button"
                        onClick={() => patchCatchUp({ deck_distribution: dist })}
                        className={`rounded-lg border px-2 py-0.5 text-[10.5px] font-semibold transition ${
                          catchUp.deck_distribution === dist
                            ? "border-indigo-600 bg-indigo-600 text-white dark:border-sky-400 dark:bg-sky-500 dark:text-slate-950"
                            : subtleBtnClass
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="space-y-1.5">
                  {plan.deckAllocations.map((alloc) => {
                    const visual = getAreaVisualMeta(alloc.deck);
                    return (
                      <div
                        key={alloc.deck}
                        className={`flex items-center justify-between gap-2 rounded-xl border px-2.5 py-2 transition ${
                          alloc.included
                            ? "border-slate-200/90 bg-white dark:border-white/[0.08] dark:bg-[#161B22]"
                            : "border-dashed border-slate-200/80 bg-slate-100/60 opacity-60 dark:border-white/[0.06] dark:bg-[#161B22]/40"
                        }`}
                      >
                        <div className="flex min-w-0 flex-1 items-center gap-2">
                          <button
                            type="button"
                            onClick={() => toggleDeckIncluded(alloc.deck)}
                            title={alloc.included ? "Pausar matéria no plano" : "Incluir matéria no plano"}
                            className={`inline-flex h-4.5 w-4.5 shrink-0 items-center justify-center rounded border transition ${
                              alloc.included
                                ? "border-indigo-600 bg-indigo-600 text-white dark:border-sky-400 dark:bg-sky-500 dark:text-slate-950"
                                : "border-slate-300 bg-white text-transparent dark:border-white/20 dark:bg-[#0D1117]"
                            }`}
                          >
                            <Check className="h-3 w-3" />
                          </button>
                          <span className={`h-2 w-2 shrink-0 rounded-full ${visual.dotColor}`} />
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-[11.5px] font-bold text-slate-900 dark:text-[#F0F6FC]">
                              {alloc.deck}
                            </div>
                            <div className="text-[10px] tabular-nums text-slate-500 dark:text-[#8B949E]">
                              {alloc.pendingReviews} acumulados
                            </div>
                          </div>
                        </div>

                        <div className="flex shrink-0 items-center gap-1.5">
                          {alloc.included && (
                            <button
                              type="button"
                              onClick={() => toggleDeckPriority(alloc.deck)}
                              title={alloc.priority ? "Remover prioridade" : "Dar mais peso a esta matéria"}
                              className={`inline-flex items-center gap-0.5 rounded-lg border px-1.5 py-0.5 text-[10px] font-bold transition ${
                                alloc.priority
                                  ? "border-amber-400 bg-amber-500/15 text-amber-800 dark:text-amber-300"
                                  : "border-slate-200 text-slate-400 hover:text-slate-700 dark:border-white/[0.1] dark:text-[#7D8590] dark:hover:text-amber-300"
                              }`}
                            >
                              <Star className={`h-2.5 w-2.5 ${alloc.priority ? "fill-current" : ""}`} />
                              <span>Priorizar</span>
                            </button>
                          )}
                          <span
                            className={`min-w-[60px] rounded-lg px-2 py-0.5 text-right text-[10.5px] font-extrabold tabular-nums ${
                              alloc.included
                                ? "bg-indigo-500/10 text-indigo-800 dark:bg-sky-400/15 dark:text-sky-300"
                                : "bg-slate-200/80 text-slate-500 dark:bg-white/[0.06] dark:text-[#8B949E]"
                            }`}
                          >
                            {alloc.included ? `${alloc.todayReviewLimit} hoje` : "fora"}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {catchUp.included_decks.length > 0 && (
                  <div className="mt-2 flex justify-end">
                    <button
                      type="button"
                      onClick={() => patchCatchUp({ included_decks: [] })}
                      className="text-[11px] font-semibold text-indigo-600 hover:underline dark:text-sky-400"
                    >
                      Incluir todas as matérias
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
