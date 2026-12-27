import { useEffect, useState } from "react";
import {
  ANKI_AI_MODEL_EVENT,
  getAnkiAiModel,
  setAnkiAiModel,
  type AnkiAiModelChoice,
} from "../lib/api";

interface AnkiAiModelToggleProps {
  disabled?: boolean;
  variant?: "inline" | "menu";
}

const OPTIONS: Array<{ id: AnkiAiModelChoice; label: string; title: string }> = [
  { id: "glm", label: "GLM 5.4", title: "Usar z-ai/glm-5.4 nos cards Anki" },
  { id: "gpt-terra", label: "GPT Terra", title: "Usar openai/gpt-6.1-terra nos cards Anki" },
];

export function AnkiAiModelToggle({ disabled = false, variant = "inline" }: AnkiAiModelToggleProps) {
  const [model, setModel] = useState<AnkiAiModelChoice>(() => getAnkiAiModel());

  useEffect(() => {
    const sync = () => setModel(getAnkiAiModel());
    window.addEventListener(ANKI_AI_MODEL_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(ANKI_AI_MODEL_EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  if (variant === "menu") {
    return (
      <div className="px-2.5 py-1.5">
        <div className="mb-1.5 flex items-center justify-between text-[11px] font-medium text-slate-500 dark:text-[#9BA3B0]">
          <span>IA dos Cards (teste)</span>
        </div>
        <div className="grid grid-cols-2 gap-1 rounded-lg border border-slate-200 bg-slate-100/80 p-0.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]">
          {OPTIONS.map((opt) => {
            const active = model === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                disabled={disabled}
                title={opt.title}
                onClick={() => setAnkiAiModel(opt.id)}
                className={`rounded-md px-2 py-1 text-[11px] font-semibold transition disabled:opacity-50 ${
                  active
                    ? "bg-white text-indigo-700 shadow-2xs dark:bg-[#1F2630] dark:text-sky-300"
                    : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div className="inline-flex items-center gap-1.5">
      <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">IA:</span>
      <div
        role="group"
        aria-label="Modelo de IA dos cards Anki"
        className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-100/85 p-0.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0D1117]"
      >
        {OPTIONS.map((opt) => {
          const active = model === opt.id;
          return (
            <button
              key={opt.id}
              type="button"
              disabled={disabled}
              title={opt.title}
              aria-pressed={active}
              onClick={() => setAnkiAiModel(opt.id)}
              className={`rounded-md px-2 py-0.5 text-[11px] font-semibold transition disabled:opacity-50 ${
                active
                  ? "bg-white text-indigo-700 shadow-2xs dark:bg-[#1F2630] dark:text-sky-300"
                  : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}
