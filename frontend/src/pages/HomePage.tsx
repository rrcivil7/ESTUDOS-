import { useEffect, useState } from "react";
import { ArrowRight, BookOpen, Layers, Loader2 } from "lucide-react";
import { api } from "../lib/api";

interface HomePageProps {
  onOpenAnki: () => void;
  onOpenNotion: () => void;
}

interface CardsOverview {
  loading: boolean;
  totalAvailable: number;
  doneToday: number;
  areasCount: number;
  dateLabel: string;
}

export function HomePage({ onOpenAnki, onOpenNotion }: HomePageProps) {
  const [cardsInfo, setCardsInfo] = useState<CardsOverview>({
    loading: true,
    totalAvailable: 0,
    doneToday: 0,
    areasCount: 0,
    dateLabel: "",
  });

  useEffect(() => {
    let active = true;
    api
      .getAgenda(false)
      .then((res) => {
        if (!active) return;
        const cards = Array.isArray(res.cards) ? res.cards.filter((c) => c && typeof c === "object") : [];
        const decks = new Set(cards.map((c) => String(c.deck || "").trim() || "Sem baralho"));
        const srvDone = (
          res as {
            today_done_by_deck?: Record<string, { new?: number; review?: number; learning?: number; total?: number }>;
          }
        ).today_done_by_deck;

        let doneToday = 0;
        if (srvDone && typeof srvDone === "object") {
          for (const bucket of Object.values(srvDone)) {
            doneToday += Math.max(0, Number(bucket?.total || 0));
          }
        }

        setCardsInfo({
          loading: false,
          totalAvailable: cards.length,
          doneToday,
          areasCount: decks.size,
          dateLabel: String(res.agenda_data || ""),
        });
      })
      .catch(() => {
        if (!active) return;
        setCardsInfo((prev) => ({ ...prev, loading: false }));
      });
    return () => {
      active = false;
    };
  }, []);

  const todayFormatted = new Intl.DateTimeFormat("pt-BR", {
    weekday: "long",
    day: "numeric",
    month: "long",
  }).format(new Date());

  return (
    <div className="mx-auto max-w-3xl space-y-6 py-4 sm:py-8">
      <div className="space-y-1">
        <p className="text-xs font-medium capitalize text-slate-500 dark:text-[#9BA3B0]">
          {todayFormatted}
        </p>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-[#F0F6FC]">
          Painel de Estudos
        </h1>
        <p className="text-sm text-slate-500 dark:text-[#9BA3B0]">
          Escolha por onde começar hoje.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {/* Bloco Flashcards */}
        <div className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs transition hover:border-slate-300 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#161B22] dark:hover:border-[rgba(240,246,252,0.18)]">
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="inline-flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-[#F0F6FC]">
                <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-blue-500/10 text-blue-600 dark:bg-blue-500/15 dark:text-blue-400">
                  <Layers className="h-4 w-4" />
                </span>
                Flashcards
              </div>
              {cardsInfo.dateLabel && (
                <span className="text-[11px] font-medium tabular-nums text-slate-400 dark:text-[#8B949E]">
                  {cardsInfo.dateLabel}
                </span>
              )}
            </div>

            {cardsInfo.loading ? (
              <div className="flex items-center gap-2 py-3 text-xs text-slate-500 dark:text-[#9BA3B0]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Carregando agenda do dia...
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-[#0D1117]">
                  <p className="text-[11px] font-medium text-slate-500 dark:text-[#9BA3B0]">
                    Feitos hoje
                  </p>
                  <p className="mt-0.5 text-xl font-bold tabular-nums text-slate-900 dark:text-[#F0F6FC]">
                    {cardsInfo.doneToday}
                  </p>
                </div>
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-[#0D1117]">
                  <p className="text-[11px] font-medium text-slate-500 dark:text-[#9BA3B0]">
                    Na fila ({cardsInfo.areasCount} áreas)
                  </p>
                  <p className="mt-0.5 text-xl font-bold tabular-nums text-blue-600 dark:text-blue-400">
                    {cardsInfo.totalAvailable}
                  </p>
                </div>
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={onOpenAnki}
            className="mt-5 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-blue-700"
          >
            Revisar flashcards
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>

        {/* Bloco Resumos */}
        <div className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs transition hover:border-slate-300 dark:border-[rgba(240,246,252,0.10)] dark:bg-[#161B22] dark:hover:border-[rgba(240,246,252,0.18)]">
          <div className="space-y-4">
            <div className="inline-flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-[#F0F6FC]">
              <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-500/10 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-400">
                <BookOpen className="h-4 w-4" />
              </span>
              Resumos
            </div>

            <p className="text-xs leading-relaxed text-slate-500 dark:text-[#9BA3B0]">
              Crie um novo resumo estruturado ou acesse seus resumos salvos no Notion Studio.
            </p>
          </div>

          <button
            type="button"
            onClick={onOpenNotion}
            className="mt-5 inline-flex w-full items-center justify-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-800 transition hover:bg-slate-100 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-[#27303D]"
          >
            Abrir resumos
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
