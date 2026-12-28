import { useMemo, useState } from "react";
import {
  CalendarClock,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  Flame,
  Layers,
  SlidersHorizontal,
  Sparkles,
  Star,
} from "lucide-react";
import {
  buildCatchUpPlan,
  CATCH_UP_CAP_PRESETS,
  CATCH_UP_DAY_PRESETS,
  CATCH_UP_SECONDS_PRESETS,
  createDefaultCatchUpConfig,
  getCatchUpStrategyMeta,
  sanitizeCatchUpConfig,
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

/** Apenas as 4 ordens realmente distintas e úteis na prática (sem opções redundantes). */
const PRIMARY_STRATEGIES: ReadonlyArray<{
  id: AnkiCatchUpStrategy;
  label: string;
  hint: string;
  recommended?: boolean;
}> = [
  {
    id: "smart_triage",
    label: "Inteligente",
    hint: "Mantém os recentes (≤2d) em dia, prioriza os de maior chance de acerto e limpa os antigos aos poucos sem cascata de erros.",
    recommended: true,
  },
  {
    id: "recent_first",
    label: "Mais recentes",
    hint: "Método clássico do Anki: resolve primeiro o que venceu há menos tempo e vai limpando o passado de trás para frente.",
  },
  {
    id: "oldest_first",
    label: "Mais atrasados",
    hint: "Ordem cronológica tradicional, atacando os cards mais antigos da fila primeiro.",
  },
  {
    id: "high_risk_first",
    label: "Mais difíceis",
    hint: "Prioriza os atrasados com mais lapsos e menor facilidade (ideal em reta final pré-prova).",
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
  const [showAllDays, setShowAllDays] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  const catchUp = useMemo<AnkiCatchUpConfig>(
    () => sanitizeCatchUpConfig(draftRoutine.catch_up ?? createDefaultCatchUpConfig(filterOptions.studyDayKey)),
    [draftRoutine.catch_up, filterOptions.studyDayKey]
  );

  // Mantém a UI em 2 modos claros (Prazo em dias | Limite fixo/dia); se houver plano antigo salvo em by_minutes, mapeia visualmente para Limite fixo
  const activeGoalTab: "by_days" | "by_daily_cap" =
    catchUp.target_mode === "by_days" ? "by_days" : "by_daily_cap";

  const patchCatchUp = (patch: Partial<AnkiCatchUpConfig>) => {
    onChangeCatchUp(sanitizeCatchUpConfig({ ...catchUp, ...patch }));
  };

  // Preserva a data final ativa no Dia 2+ se o usuário não alterou prazo/modo (preview 100% fiel ao banner da Home!)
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

  const { diagnostics } = plan;
  const activeStrategyInfo =
    PRIMARY_STRATEGIES.find((s) => s.id === catchUp.strategy) ?? {
      id: catchUp.strategy,
      label: getCatchUpStrategyMeta(catchUp.strategy).label,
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

  const visibleSchedule = showAllDays ? plan.schedule : plan.schedule.slice(0, 7);
  const startOfDayTotal = Math.max(1, diagnostics.startOfDayReviews);
  const totalBucketCards =
    diagnostics.buckets.dueToday +
    diagnostics.buckets.mild +
    diagnostics.buckets.moderate +
    diagnostics.buckets.high +
    diagnostics.buckets.critical;

  const activeAdvancedCount =
    (catchUp.lighter_weekends ? 1 : 0) +
    (!catchUp.include_rebound ? 1 : 0) +
    (catchUp.deck_distribution !== "proportional" ? 1 : 0) +
    (catchUp.included_decks.length > 0 ? 1 : 0) +
    (catchUp.priority_decks.length > 0 ? 1 : 0) +
    (catchUp.seconds_per_card !== 20 ? 1 : 0);

  return (
    <div className="space-y-3.5">
      {/* 1. Ativação + Raio-X compacto em 1 único bloco */}
      <div
        className={`rounded-2xl border p-3.5 transition ${
          catchUp.enabled
            ? "border-amber-400/80 bg-gradient-to-br from-amber-50/90 via-orange-50/35 to-white dark:border-amber-500/45 dark:from-amber-950/35 dark:via-[#161B22] dark:to-[#161B22]"
            : "border-slate-200 bg-slate-50/70 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/70"
        }`}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <Flame
                className={`h-4 w-4 shrink-0 ${
                  catchUp.enabled ? "text-amber-600 dark:text-amber-400" : "text-slate-400 dark:text-[#8B949E]"
                }`}
              />
              <span className="text-xs font-extrabold text-slate-900 dark:text-[#F0F6FC]">
                Modo Colocar Atrasados em Dia
              </span>
              <span
                className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${
                  catchUp.enabled
                    ? "border-amber-500/40 bg-amber-500/15 text-amber-800 dark:text-amber-300"
                    : "border-slate-300/70 bg-slate-200/60 text-slate-600 dark:border-white/15 dark:bg-white/[0.06] dark:text-[#9BA3B0]"
                }`}
              >
                {catchUp.enabled ? "Ativo" : "Desativado"}
              </span>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
              Cria uma agenda temporária para zerar o acúmulo. Sua{" "}
              <strong className="text-slate-800 dark:text-[#E6EDF3]">Rotina Normal</strong> fica salva e volta intacta
              quando você desativar.
            </p>
          </div>

          <button
            type="button"
            role="switch"
            aria-checked={catchUp.enabled}
            aria-label="Ativar modo Colocar Atrasados em Dia"
            onClick={() => patchCatchUp({ enabled: !catchUp.enabled })}
            className={`relative mt-0.5 inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors focus:outline-none ${
              catchUp.enabled ? "bg-amber-500 dark:bg-amber-400" : "bg-slate-300 dark:bg-white/20"
            }`}
          >
            <span
              className={`inline-block h-4.5 w-4.5 transform rounded-full bg-white shadow transition-transform ${
                catchUp.enabled ? "translate-x-[22px] dark:bg-slate-950" : "translate-x-[3px]"
              }`}
            />
          </button>
        </div>

        {/* Faixa compacta de Raio-X */}
        <div className="mt-3 border-t border-slate-200/70 pt-2.5 dark:border-white/[0.08]">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] tabular-nums">
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-slate-600 dark:text-[#9BA3B0]">
              <span>
                <strong className="font-extrabold text-slate-950 dark:text-[#F0F6FC]">
                  {diagnostics.totalPendingReviews}
                </strong>{" "}
                rev. pendentes
                {diagnostics.overdueReviews > 0 && (
                  <span className="text-amber-700 dark:text-amber-300"> ({diagnostics.overdueReviews} atras.)</span>
                )}
              </span>
              {diagnostics.pendingLearning > 0 && (
                <>
                  <span className="text-slate-300 dark:text-white/15">·</span>
                  <span>
                    <strong className="font-bold text-rose-600 dark:text-rose-400">
                      {diagnostics.pendingLearning}
                    </strong>{" "}
                    erros
                  </span>
                </>
              )}
              <span className="text-slate-300 dark:text-white/15">·</span>
              <span>
                acerto est.{" "}
                <strong className="font-bold text-slate-900 dark:text-[#E6EDF3]">
                  {diagnostics.avgRetrievabilityPct}%
                </strong>
              </span>
            </div>
            <span className="text-[10.5px] font-semibold text-slate-500 dark:text-[#8B949E]">
              Total ~{formatDurationPt(diagnostics.estimatedTotalMinutes)}
            </span>
          </div>

          {totalBucketCards > 0 && (
            <div className="mt-2 space-y-1">
              <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-slate-200/70 dark:bg-white/[0.07]">
                {diagnostics.buckets.dueToday > 0 && (
                  <div
                    title={`Hoje: ${diagnostics.buckets.dueToday}`}
                    className="bg-emerald-500"
                    style={{ width: `${(diagnostics.buckets.dueToday / totalBucketCards) * 100}%` }}
                  />
                )}
                {diagnostics.buckets.mild > 0 && (
                  <div
                    title={`1–3d: ${diagnostics.buckets.mild}`}
                    className="bg-sky-500"
                    style={{ width: `${(diagnostics.buckets.mild / totalBucketCards) * 100}%` }}
                  />
                )}
                {diagnostics.buckets.moderate > 0 && (
                  <div
                    title={`4–14d: ${diagnostics.buckets.moderate}`}
                    className="bg-amber-500"
                    style={{ width: `${(diagnostics.buckets.moderate / totalBucketCards) * 100}%` }}
                  />
                )}
                {diagnostics.buckets.high > 0 && (
                  <div
                    title={`15–30d: ${diagnostics.buckets.high}`}
                    className="bg-orange-500"
                    style={{ width: `${(diagnostics.buckets.high / totalBucketCards) * 100}%` }}
                  />
                )}
                {diagnostics.buckets.critical > 0 && (
                  <div
                    title={`>30d: ${diagnostics.buckets.critical}`}
                    className="bg-rose-600"
                    style={{ width: `${(diagnostics.buckets.critical / totalBucketCards) * 100}%` }}
                  />
                )}
              </div>
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[10px] tabular-nums text-slate-500 dark:text-[#8B949E]">
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  Hoje {diagnostics.buckets.dueToday}
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-sky-500" />
                  1–3d {diagnostics.buckets.mild}
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                  4–14d {diagnostics.buckets.moderate}
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-orange-500" />
                  15–30d {diagnostics.buckets.high}
                </span>
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-rose-600" />
                  &gt;30d {diagnostics.buckets.critical}
                </span>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 2. Escolha 1: Meta (Prazo em dias OU Limite fixo por dia) */}
      <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/70">
        <div className="mb-2 flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
          <CalendarClock className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
          <span>1. Como você quer se organizar?</span>
        </div>

        <div className="grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={() => patchCatchUp({ target_mode: "by_days" })}
            className={`rounded-xl border px-3 py-2 text-[11.5px] font-semibold transition active:scale-[0.98] ${
              activeGoalTab === "by_days"
                ? "border-indigo-500 bg-indigo-600 text-white shadow-xs"
                : subtleBtnClass
            }`}
          >
            Zerar em X dias
          </button>
          <button
            type="button"
            onClick={() => patchCatchUp({ target_mode: "by_daily_cap" })}
            className={`rounded-xl border px-3 py-2 text-[11.5px] font-semibold transition active:scale-[0.98] ${
              activeGoalTab === "by_daily_cap"
                ? "border-indigo-500 bg-indigo-600 text-white shadow-xs"
                : subtleBtnClass
            }`}
          >
            Limite fixo por dia
          </button>
        </div>

        <div className="mt-3 space-y-2">
          {activeGoalTab === "by_days" ? (
            <>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-slate-700 dark:text-[#C9D1D9]">
                  Prazo para colocar em dia:
                </span>
                <div className="flex items-center gap-1.5">
                  <input
                    type="number"
                    min={1}
                    max={60}
                    value={catchUp.target_days}
                    onChange={(e) => patchCatchUp({ target_days: clampInputInt(e.target.value, 7, 1, 60) })}
                    className={`h-7 w-16 rounded-lg border px-2 text-center text-xs font-bold tabular-nums ${inputSurfaceClass}`}
                  />
                  <span className="text-[11px] text-slate-500 dark:text-[#8B949E]">dias</span>
                </div>
              </div>
              <div className="flex flex-wrap gap-1">
                {CATCH_UP_DAY_PRESETS.map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => patchCatchUp({ target_days: d })}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold tabular-nums transition ${
                      catchUp.target_days === d
                        ? "border-indigo-600 bg-indigo-600 text-white"
                        : subtleBtnClass
                    }`}
                  >
                    {d}d
                  </button>
                ))}
              </div>
            </>
          ) : (
            <>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-slate-700 dark:text-[#C9D1D9]">
                  Máximo de revisões por dia:
                </span>
                <div className="flex items-center gap-1.5">
                  <input
                    type="number"
                    min={10}
                    max={2000}
                    value={catchUp.daily_review_cap}
                    onChange={(e) =>
                      patchCatchUp({
                        target_mode: "by_daily_cap",
                        daily_review_cap: clampInputInt(e.target.value, 100, 10, 2000),
                      })
                    }
                    className={`h-7 w-20 rounded-lg border px-2 text-center text-xs font-bold tabular-nums ${inputSurfaceClass}`}
                  />
                  <span className="text-[11px] text-slate-500 dark:text-[#8B949E]">rev/dia</span>
                </div>
              </div>
              <div className="flex flex-wrap gap-1">
                {CATCH_UP_CAP_PRESETS.map((cap) => (
                  <button
                    key={cap}
                    type="button"
                    onClick={() => patchCatchUp({ target_mode: "by_daily_cap", daily_review_cap: cap })}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold tabular-nums transition ${
                      catchUp.daily_review_cap === cap
                        ? "border-indigo-600 bg-indigo-600 text-white"
                        : subtleBtnClass
                    }`}
                  >
                    {cap}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      </div>

      {/* 3. Escolha 2 e 3: Ordem de ataque (4 claras) + Cards Novos */}
      <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-3.5 space-y-3 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/70">
        <div>
          <div className="mb-2 flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
            <Sparkles className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
            <span>2. Qual ordem de revisão seguir?</span>
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            {PRIMARY_STRATEGIES.map((st) => {
              const active = catchUp.strategy === st.id;
              return (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => patchCatchUp({ strategy: st.id })}
                  className={`flex items-center justify-between gap-1 rounded-xl border px-2.5 py-2 text-left text-[11px] font-semibold transition active:scale-[0.98] ${
                    active
                      ? "border-amber-500 bg-amber-500 text-slate-950 shadow-xs dark:border-amber-400 dark:bg-amber-400"
                      : subtleBtnClass
                  }`}
                >
                  <span className="truncate">{st.label}</span>
                  {st.recommended && (
                    <span
                      className={`shrink-0 rounded px-1 py-px text-[9px] font-extrabold uppercase ${
                        active
                          ? "bg-slate-950/15 text-slate-950"
                          : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                      }`}
                    >
                      Rec.
                    </span>
                  )}
                </button>
              );
            })}
          </div>
          <p className="mt-2 text-[11px] leading-relaxed text-slate-600 dark:text-[#9BA3B0]">
            {activeStrategyInfo.hint}
          </p>
        </div>

        <div className="border-t border-slate-200/70 pt-2.5 dark:border-[rgba(240,246,252,0.08)]">
          <div className="mb-1.5 text-xs font-bold text-slate-800 dark:text-[#F0F6FC]">
            3. Cards novos durante o resgate
          </div>
          <div className="grid grid-cols-3 gap-1.5">
            {(
              [
                ["pause", "Pausar (0/dia)"],
                ["reduced", "Reduzir (25%)"],
                ["keep", "Manter rotina"],
              ] as Array<[AnkiCatchUpNewPolicy, string]>
            ).map(([pol, label]) => (
              <button
                key={pol}
                type="button"
                onClick={() => patchCatchUp({ new_cards_policy: pol })}
                className={`rounded-xl border px-2 py-1.5 text-[11px] font-semibold transition ${
                  catchUp.new_cards_policy === pol
                    ? "border-emerald-600 bg-emerald-600 text-white"
                    : subtleBtnClass
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* 4. Preview da Agenda Personalizada */}
      <div className="rounded-2xl border border-indigo-200/90 bg-indigo-50/45 p-3.5 dark:border-indigo-500/30 dark:bg-indigo-950/20">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs font-extrabold text-indigo-950 dark:text-indigo-200">
            Sua Agenda de Resgate
          </div>

          {plan.isBacklogCleared ? (
            <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
              Tudo em dia!
            </span>
          ) : (
            <span className="rounded-full bg-indigo-600 px-2.5 py-0.5 text-[11px] font-bold tabular-nums text-white">
              {plan.cappedAtMaxDays
                ? `>${plan.estimatedDaysToClear} dias`
                : `Em dia em ${plan.estimatedDaysToClear}d (${formatShortDateBr(plan.projectedClearDate)})`}
            </span>
          )}
        </div>

        {/* Adaptação automática a atrasos / erros / ritmo dentro do próprio plano */}
        {!plan.isBacklogCleared && plan.adaptation.status !== "on_track" && plan.adaptation.detail && (
          <div
            className={`mt-2.5 rounded-xl border px-3 py-2 text-[11px] leading-relaxed ${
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
                      className="rounded-lg bg-amber-600 px-2.5 py-1 text-[10.5px] font-bold text-white transition hover:bg-amber-700"
                    >
                      Confirmar novo prazo ({formatShortDateBr(plan.projectedClearDate)})
                    </button>
                    {plan.adaptation.status === "auto_rebalanced" && (
                      <button
                        type="button"
                        onClick={() => patchCatchUp({ allow_intensive_cram: true })}
                        className="rounded-lg border border-amber-500/50 bg-white/80 px-2.5 py-1 text-[10.5px] font-semibold text-amber-900 transition hover:bg-white dark:border-amber-400/35 dark:bg-[#161B22] dark:text-amber-200"
                      >
                        Forçar prazo antigo ({plan.adaptation.strictDailyNeeded}/dia)
                      </button>
                    )}
                  </>
                )}

                {plan.adaptation.recommendedAction === "switch_to_smart" && (
                  <button
                    type="button"
                    onClick={() => patchCatchUp({ strategy: "smart_triage" })}
                    className="rounded-lg bg-rose-600 px-2.5 py-1 text-[10.5px] font-bold text-white transition hover:bg-rose-700"
                  >
                    Trocar para ordem Inteligente
                  </button>
                )}

                {plan.adaptation.recommendedAction === "pause_new_cards" && (
                  <button
                    type="button"
                    onClick={() => patchCatchUp({ new_cards_policy: "pause" })}
                    className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[10.5px] font-bold text-white transition hover:bg-emerald-700"
                  >
                    Pausar cards novos (0/dia)
                  </button>
                )}

                {plan.adaptation.recommendedAction === "use_real_pace" &&
                  plan.adaptation.realActiveAvgPace !== null && (
                    <button
                      type="button"
                      onClick={() =>
                        patchCatchUp({
                          target_mode: "by_daily_cap",
                          daily_review_cap: Math.max(15, Math.round(plan.adaptation.realActiveAvgPace! * 1.1)),
                        })
                      }
                      className="rounded-lg bg-indigo-600 px-2.5 py-1 text-[10.5px] font-bold text-white transition hover:bg-indigo-700"
                    >
                      Ajustar teto para {Math.max(15, Math.round(plan.adaptation.realActiveAvgPace * 1.1))}/dia
                    </button>
                  )}
              </div>
            )}
          </div>
        )}

        {/* Resumo de Hoje */}
        <div className="mt-2.5 grid grid-cols-3 gap-2 rounded-xl border border-indigo-200/70 bg-white p-2.5 text-center tabular-nums dark:border-white/[0.08] dark:bg-[#161B22]">
          <div>
            <div className="text-[10px] font-semibold text-slate-500 dark:text-[#8B949E]">Meta hoje</div>
            <div className="text-sm font-extrabold text-indigo-700 dark:text-indigo-300">
              {plan.todayReviewTargetTotal} rev
            </div>
            <div className="text-[9.5px] text-slate-500 dark:text-[#8B949E]">
              {plan.todayLearningTotal > 0 ? `+${plan.todayLearningTotal} erros` : "sem erros"}
              {plan.todayNewTotal > 0 ? ` · +${plan.todayNewTotal} nov` : ""}
            </div>
          </div>
          <div>
            <div className="text-[10px] font-semibold text-slate-500 dark:text-[#8B949E]">Tempo hoje</div>
            <div className="text-sm font-extrabold text-slate-900 dark:text-[#F0F6FC]">
              ~{formatDurationPt(plan.todayEstimatedMinutes)}
            </div>
            <div className="text-[9.5px] text-slate-500 dark:text-[#8B949E]">
              {plan.todayTotalCards} cards rest.
            </div>
          </div>
          <div>
            <div className="text-[10px] font-semibold text-slate-500 dark:text-[#8B949E]">Rebote est.</div>
            <div className="text-sm font-extrabold text-amber-700 dark:text-amber-300">
              +{plan.totalProjectedRebound}
            </div>
            <div className="text-[9.5px] text-slate-500 dark:text-[#8B949E]">
              {catchUp.include_rebound ? "incluso no plano" : "não incluso"}
            </div>
          </div>
        </div>

        {/* Divisão compacta por baralho hoje */}
        {plan.deckAllocations.length > 0 && (
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {plan.deckAllocations
              .filter((a) => a.included && a.todayReviewLimit > 0)
              .map((alloc) => {
                const visual = getAreaVisualMeta(alloc.deck);
                return (
                  <span
                    key={alloc.deck}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200/80 bg-white px-2 py-1 text-[10.5px] font-semibold tabular-nums text-slate-700 dark:border-white/[0.08] dark:bg-[#161B22] dark:text-[#C9D1D9]"
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${visual.dotColor}`} />
                    <span className="max-w-[140px] truncate">{alloc.deck}</span>
                    <strong className="font-extrabold text-emerald-700 dark:text-emerald-300">
                      {alloc.todayReviewLimit}
                    </strong>
                  </span>
                );
              })}
          </div>
        )}

        {/* Cronograma dia a dia */}
        {plan.schedule.length > 0 ? (
          <div className="mt-3 space-y-1.5">
            {visibleSchedule.map((day) => {
              const remPct = Math.max(0, Math.min(100, Math.round((day.remainingBacklogAfter / startOfDayTotal) * 100)));
              const dayLabel =
                day.dayIndex === 1
                  ? `Hoje · ${formatShortDateBr(day.dateKey)}`
                  : day.dayIndex === 2
                    ? `Amanhã · ${formatShortDateBr(day.dateKey)}`
                    : `Dia ${day.dayIndex} · ${formatShortDateBr(day.dateKey)}`;
              return (
                <div
                  key={day.dayIndex}
                  className="rounded-xl border border-slate-200/80 bg-white px-2.5 py-1.5 dark:border-white/[0.08] dark:bg-[#161B22]"
                >
                  <div className="flex items-center justify-between gap-2 text-[11px] tabular-nums">
                    <div className="flex items-center gap-1.5 font-bold text-slate-800 dark:text-[#E6EDF3]">
                      <span>{dayLabel}</span>
                      <span className="text-[10px] font-medium text-slate-400 dark:text-[#7D8590]">
                        ({WEEKDAY_SHORT[day.weekday]})
                      </span>
                      {day.isWeekend && catchUp.lighter_weekends && (
                        <span className="rounded bg-sky-500/15 px-1 py-px text-[9px] font-bold text-sky-700 dark:text-sky-300">
                          Leve
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-slate-900 dark:text-[#F0F6FC]">
                        {day.totalPlannedReviews} rev
                        {day.projectedReboundReviews > 0 && (
                          <span className="ml-1 text-[10px] font-normal text-amber-700 dark:text-amber-300">
                            ({day.plannedBacklogReviews}+{day.projectedReboundReviews})
                          </span>
                        )}
                      </span>
                      <span className="text-[10px] text-slate-500 dark:text-[#8B949E]">
                        ~{formatDurationPt(day.estimatedMinutes)}
                      </span>
                    </div>
                  </div>
                  <div className="mt-1 flex items-center gap-2">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100 dark:bg-white/[0.07]">
                      <div
                        className={`h-full rounded-full transition-all ${
                          day.remainingBacklogAfter === 0 ? "bg-emerald-500" : "bg-indigo-500 dark:bg-sky-400"
                        }`}
                        style={{ width: `${Math.max(day.remainingBacklogAfter === 0 ? 100 : 4, 100 - remPct)}%` }}
                      />
                    </div>
                    <span
                      className={`w-16 text-right text-[10px] font-semibold tabular-nums ${
                        day.remainingBacklogAfter === 0
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-slate-500 dark:text-[#8B949E]"
                      }`}
                    >
                      {day.remainingBacklogAfter === 0 ? "Em dia!" : `rest. ${day.remainingBacklogAfter}`}
                    </span>
                  </div>
                </div>
              );
            })}

            {plan.schedule.length > 7 && (
              <button
                type="button"
                onClick={() => setShowAllDays((v) => !v)}
                className="flex w-full items-center justify-center gap-1 rounded-xl border border-indigo-200/80 bg-white/80 py-1.5 text-[11px] font-semibold text-indigo-700 transition hover:bg-white dark:border-indigo-500/25 dark:bg-[#161B22] dark:text-indigo-300"
              >
                {showAllDays ? (
                  <>
                    <ChevronUp className="h-3.5 w-3.5" />
                    <span>Recolher cronograma</span>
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
        ) : (
          <p className="mt-2.5 text-center text-[11px] text-slate-600 dark:text-[#9BA3B0]">
            Nenhuma revisão acumulada nos baralhos ativos. Você pode deixar o modo configurado para quando precisar.
          </p>
        )}
      </div>

      {/* 5. Ajustes finos (opcional — recolhido por padrão para não poluir) */}
      <div className="rounded-2xl border border-slate-200 bg-slate-50/50 dark:border-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/50">
        <button
          type="button"
          onClick={() => setAdvancedOpen((v) => !v)}
          className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-xs font-bold text-slate-700 transition hover:text-slate-950 dark:text-[#C9D1D9] dark:hover:text-[#F0F6FC]"
        >
          <span className="inline-flex items-center gap-1.5">
            <SlidersHorizontal className="h-3.5 w-3.5 text-slate-400" />
            <span>Ajustes finos (baralhos, fim de semana, rebote)</span>
            {activeAdvancedCount > 0 && (
              <span className="rounded-full bg-indigo-500/15 px-1.5 py-px text-[10px] font-bold text-indigo-700 dark:text-indigo-300">
                {activeAdvancedCount}
              </span>
            )}
          </span>
          {advancedOpen ? <ChevronUp className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
        </button>

        {advancedOpen && (
          <div className="space-y-3 border-t border-slate-200/70 p-3.5 dark:border-white/[0.08]">
            {/* Toggles práticos */}
            <div className="space-y-2.5">
              <label className="flex cursor-pointer items-center justify-between gap-3">
                <span className="min-w-0">
                  <span className="block text-[11.5px] font-semibold text-slate-800 dark:text-[#E6EDF3]">
                    Fins de semana mais leves (60% sáb/dom)
                  </span>
                  <span className="block text-[10.5px] text-slate-500 dark:text-[#8B949E]">
                    Diminui a meta aos sábados e domingos compensando nos dias úteis.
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
                    Prever efeito rebote (erros + retornos curtos)
                  </span>
                  <span className="block text-[10.5px] text-slate-500 dark:text-[#8B949E]">
                    Mantém a meta realista somando os cards que tendem a voltar no dia seguinte.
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

            {/* Calibração de tempo/card */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-2.5 dark:border-white/[0.08]">
              <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-600 dark:text-[#9BA3B0]">
                <Clock className="h-3 w-3" />
                Tempo médio por card:
              </span>
              <div className="flex flex-wrap gap-1">
                {CATCH_UP_SECONDS_PRESETS.map((sec) => (
                  <button
                    key={sec}
                    type="button"
                    onClick={() => patchCatchUp({ seconds_per_card: sec })}
                    className={`rounded-lg border px-2 py-0.5 text-[11px] font-semibold tabular-nums transition ${
                      catchUp.seconds_per_card === sec
                        ? "border-sky-600 bg-sky-600 text-white"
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
              <div className="border-t border-slate-200/70 pt-2.5 dark:border-white/[0.08]">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1 text-[11px] font-bold text-slate-700 dark:text-[#C9D1D9]">
                    <Layers className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                    Baralhos no resgate
                  </span>
                  <div className="flex gap-1">
                    {(
                      [
                        ["proportional", "Proporcional"],
                        ["balanced", "Equilibrada"],
                      ] as Array<[AnkiCatchUpDeckDistribution, string]>
                    ).map(([dist, label]) => (
                      <button
                        key={dist}
                        type="button"
                        onClick={() => patchCatchUp({ deck_distribution: dist })}
                        className={`rounded-lg border px-2 py-0.5 text-[10.5px] font-semibold transition ${
                          catchUp.deck_distribution === dist
                            ? "border-indigo-600 bg-indigo-600 text-white"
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
                        className={`flex items-center justify-between gap-2 rounded-xl border px-2.5 py-1.5 transition ${
                          alloc.included
                            ? "border-slate-200/90 bg-white dark:border-white/[0.08] dark:bg-[#161B22]"
                            : "border-dashed border-slate-200/80 bg-slate-100/60 opacity-60 dark:border-white/[0.06] dark:bg-[#161B22]/40"
                        }`}
                      >
                        <div className="flex min-w-0 flex-1 items-center gap-2">
                          <button
                            type="button"
                            onClick={() => toggleDeckIncluded(alloc.deck)}
                            title={alloc.included ? "Pausar baralho durante o resgate" : "Incluir baralho no resgate"}
                            className={`inline-flex h-4.5 w-4.5 shrink-0 items-center justify-center rounded border transition ${
                              alloc.included
                                ? "border-indigo-600 bg-indigo-600 text-white"
                                : "border-slate-300 bg-white text-transparent dark:border-white/20 dark:bg-[#0D1117]"
                            }`}
                          >
                            <Check className="h-3 w-3" />
                          </button>
                          <span className={`h-2 w-2 shrink-0 rounded-full ${visual.dotColor}`} />
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-[11px] font-bold text-slate-900 dark:text-[#F0F6FC]">
                              {alloc.deck}
                            </div>
                            <div className="text-[10px] tabular-nums text-slate-500 dark:text-[#8B949E]">
                              {alloc.pendingReviews} pendentes
                            </div>
                          </div>
                        </div>

                        <div className="flex shrink-0 items-center gap-1.5">
                          {alloc.included && (
                            <button
                              type="button"
                              onClick={() => toggleDeckPriority(alloc.deck)}
                              title={alloc.priority ? "Remover prioridade (1.5×)" : "Priorizar baralho (1.5×)"}
                              className={`inline-flex items-center gap-0.5 rounded-lg border px-1.5 py-0.5 text-[10px] font-bold transition ${
                                alloc.priority
                                  ? "border-amber-400 bg-amber-500/15 text-amber-800 dark:text-amber-300"
                                  : "border-slate-200 text-slate-400 hover:text-slate-700 dark:border-white/[0.1] dark:text-[#7D8590] dark:hover:text-amber-300"
                              }`}
                            >
                              <Star className={`h-2.5 w-2.5 ${alloc.priority ? "fill-current" : ""}`} />
                              <span>1.5×</span>
                            </button>
                          )}
                          <span
                            className={`min-w-[60px] rounded-lg px-2 py-0.5 text-right text-[10.5px] font-extrabold tabular-nums ${
                              alloc.included
                                ? "bg-emerald-500/12 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300"
                                : "bg-slate-200/80 text-slate-500 dark:bg-white/[0.06] dark:text-[#8B949E]"
                            }`}
                          >
                            {alloc.included ? `${alloc.todayReviewLimit} hoje` : "pausado"}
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
                      className="text-[11px] font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
                    >
                      Incluir todos os baralhos
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
