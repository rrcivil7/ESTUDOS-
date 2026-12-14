import { useState } from "react";
import { HelpCircle, Send, SkipForward } from "lucide-react";
import type { PerguntaPendente } from "../lib/types";

interface Props {
  perguntas: PerguntaPendente[];
  loading?: boolean;
  onSubmit: (respostas: Record<string, string>) => void;
  onSkip: () => void;
}

export function PerguntasCard({ perguntas, loading, onSubmit, onSkip }: Props) {
  const [values, setValues] = useState<Record<string, string>>({});
  if (!perguntas.length) return null;

  return (
    <div className="mb-4 rounded-xl border-2 border-sky-600/80 bg-white p-4 shadow-sm">
      <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
        <HelpCircle className="h-4 w-4 text-sky-600" />
        <span>Confirmação necessária antes de gerar</span>
      </div>
      <div className="space-y-3">
        {perguntas.map((p) => (
          <div key={p.id}>
            <label className="mb-1.5 block text-xs font-medium text-slate-700">{p.pergunta}</label>
            {p.opcoes && p.opcoes.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                {p.opcoes.map((opt) => {
                  const active = values[p.id] === opt;
                  return (
                    <button
                      key={opt}
                      type="button"
                      onClick={() => setValues((prev) => ({ ...prev, [p.id]: opt }))}
                      className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                        active
                          ? "border-sky-600 bg-sky-50 text-sky-800"
                          : "border-slate-200 bg-slate-50 text-slate-700 hover:border-slate-300"
                      }`}
                    >
                      {opt}
                    </button>
                  );
                })}
              </div>
            ) : (
              <input
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none"
                value={values[p.id] || ""}
                placeholder={p.placeholder || "Digite sua resposta..."}
                onChange={(e) => setValues((prev) => ({ ...prev, [p.id]: e.target.value }))}
              />
            )}
          </div>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          disabled={loading}
          onClick={() => onSubmit(values)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
        >
          <Send className="h-3.5 w-3.5" />
          {loading ? "Processando..." : "Confirmar e continuar"}
        </button>
        <button
          type="button"
          disabled={loading}
          onClick={onSkip}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
        >
          <SkipForward className="h-3.5 w-3.5" />
          Não tenho / seguir assim
        </button>
      </div>
    </div>
  );
}
