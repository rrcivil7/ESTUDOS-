import { useMemo, useState } from "react";
import { BookOpen, Clock, FileText, Search, Trash2 } from "lucide-react";
import type { NotionDoc } from "../lib/types";

export type GrandeArea =
  | "Clínica Médica"
  | "Cirurgia"
  | "Ginecologia e Obstetrícia"
  | "Pediatria"
  | "Preventiva"
  | "Outros";

export const GRANDE_AREAS: GrandeArea[] = [
  "Clínica Médica",
  "Cirurgia",
  "Ginecologia e Obstetrícia",
  "Pediatria",
  "Preventiva",
  "Outros",
];

export interface LiveDraftRecord {
  id: string;
  title: string;
  area: GrandeArea;
  editorMarkdown: string;
  structuredDoc: NotionDoc | null;
  createdAt: string;
  updatedAt: string;
}

interface Props {
  drafts: LiveDraftRecord[];
  activeDraftId: string;
  onSelectDraft: (draft: LiveDraftRecord) => void;
  onDeleteDraft: (id: string) => void;
}

const AREA_CHIPS: Array<{ label: string; value: "Todas" | GrandeArea }> = [
  { label: "Todas", value: "Todas" },
  { label: "Clínica Médica", value: "Clínica Médica" },
  { label: "Cirurgia", value: "Cirurgia" },
  { label: "GO", value: "Ginecologia e Obstetrícia" },
  { label: "Pediatria", value: "Pediatria" },
  { label: "Preventiva", value: "Preventiva" },
  { label: "Outros", value: "Outros" },
];

const AREA_BADGE_CLASSES: Record<GrandeArea, string> = {
  "Clínica Médica": "bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-950/50 dark:text-sky-300 dark:border-sky-800",
  Cirurgia: "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800",
  "Ginecologia e Obstetrícia":
    "bg-fuchsia-50 text-fuchsia-700 border-fuchsia-200 dark:bg-fuchsia-950/50 dark:text-fuchsia-300 dark:border-fuchsia-800",
  Pediatria: "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800",
  Preventiva:
    "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800",
  Outros: "bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
};

function countWords(text: string): number {
  const trimmed = text.trim();
  return trimmed ? trimmed.split(/\s+/).length : 0;
}

function formatDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function LiveDraftsLibrary({ drafts, activeDraftId, onSelectDraft, onDeleteDraft }: Props) {
  const [selectedArea, setSelectedArea] = useState<"Todas" | GrandeArea>("Todas");
  const [query, setQuery] = useState("");

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return drafts
      .filter((d) => (selectedArea === "Todas" ? true : d.area === selectedArea))
      .filter((d) => {
        if (!q) return true;
        return (
          (d.title || "Sem título").toLowerCase().includes(q) ||
          d.editorMarkdown.toLowerCase().includes(q) ||
          d.area.toLowerCase().includes(q)
        );
      })
      .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime());
  }, [drafts, selectedArea, query]);

  const grouped = useMemo(() => {
    const map = new Map<GrandeArea, LiveDraftRecord[]>();
    for (const area of GRANDE_AREAS) {
      map.set(area, []);
    }
    for (const d of filtered) {
      const area = GRANDE_AREAS.includes(d.area) ? d.area : "Outros";
      map.get(area)!.push(d);
    }
    return GRANDE_AREAS.map((area) => ({ area, items: map.get(area) || [] })).filter((g) => g.items.length > 0);
  }, [filtered]);

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 rounded-2xl border border-[#CBD5E1] bg-white p-4 shadow-sm dark:border-[#334155] dark:bg-[#111827]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {AREA_CHIPS.map((chip) => {
              const active = selectedArea === chip.value;
              return (
                <button
                  key={chip.value}
                  type="button"
                  onClick={() => setSelectedArea(chip.value)}
                  className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${
                    active
                      ? "border-blue-600 bg-blue-600 text-white shadow-xs"
                      : "border-[#CBD5E1] bg-slate-50 text-[#334155] hover:bg-slate-100 dark:border-[#334155] dark:bg-[#1F2630] dark:text-[#CBD5E1] dark:hover:bg-slate-800"
                  }`}
                >
                  {chip.label}
                </button>
              );
            })}
          </div>

          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Buscar por título..."
              className="w-full rounded-lg border border-[#CBD5E1] bg-slate-50 py-1.5 pl-8 pr-3 text-xs text-[#0F172A] placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-none dark:border-[#334155] dark:bg-[#0D1117] dark:text-[#F8FAFC] dark:placeholder:text-slate-500"
            />
          </div>
        </div>
      </div>

      {grouped.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-[#CBD5E1] bg-white px-6 py-12 text-center dark:border-[#334155] dark:bg-[#111827]">
          <BookOpen className="mb-2 h-8 w-8 text-slate-400" />
          <p className="text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC]">Nenhum resumo encontrado</p>
          <p className="mt-1 text-xs text-[#475569] dark:text-[#CBD5E1]">
            Comece escrevendo na aba Editor — seus rascunhos são salvos automaticamente aqui.
          </p>
        </div>
      ) : (
        <div className="space-y-5">
          {grouped.map(({ area, items }) => (
            <section key={area} className="space-y-2.5">
              <div className="flex items-center gap-2 px-1">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8]">
                  {area}
                </h3>
                <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[10px] font-bold text-[#334155] dark:bg-slate-800 dark:text-[#CBD5E1]">
                  {items.length}
                </span>
              </div>

              <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
                {items.map((draft) => {
                  const isStructured = Boolean(draft.structuredDoc && (draft.structuredDoc.blocos?.length || 0) > 0);
                  const words = countWords(draft.editorMarkdown);
                  const isActive = draft.id === activeDraftId;
                  return (
                    <div
                      key={draft.id}
                      onClick={() => onSelectDraft(draft)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onSelectDraft(draft);
                        }
                      }}
                      className={`group relative flex cursor-pointer flex-col justify-between rounded-xl border bg-white p-4 shadow-2xs transition hover:border-blue-400 hover:shadow-sm dark:bg-[#111827] ${
                        isActive
                          ? "border-blue-500 ring-1 ring-blue-500/30 dark:border-blue-400"
                          : "border-[#CBD5E1] dark:border-[#334155]"
                      }`}
                    >
                      <div>
                        <div className="mb-2 flex items-start justify-between gap-2">
                          <span
                            className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[10px] font-semibold ${AREA_BADGE_CLASSES[area]}`}
                          >
                            {area}
                          </span>
                          <span
                            className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                              isStructured
                                ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
                                : "bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300"
                            }`}
                          >
                            {isStructured ? "Estruturado" : "Em andamento"}
                          </span>
                        </div>

                        <h4 className="line-clamp-2 text-sm font-bold text-[#0F172A] dark:text-[#F8FAFC]">
                          {draft.title.trim() || "Sem título"}
                        </h4>

                        {draft.editorMarkdown.trim() && (
                          <p className="mt-1.5 line-clamp-2 text-xs text-[#475569] dark:text-[#94A3B8]">
                            {draft.editorMarkdown.replace(/[#*_`>\[\]]/g, "").trim()}
                          </p>
                        )}
                      </div>

                      <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-2.5 text-[11px] text-[#64748B] dark:border-slate-800 dark:text-[#94A3B8]">
                        <div className="flex items-center gap-3">
                          <span className="inline-flex items-center gap-1 tabular-nums">
                            <FileText className="h-3 w-3" />
                            {words} {words === 1 ? "palavra" : "palavras"}
                          </span>
                          <span className="inline-flex items-center gap-1 tabular-nums">
                            <Clock className="h-3 w-3" />
                            {formatDateTime(draft.updatedAt)}
                          </span>
                        </div>

                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            if (window.confirm(`Excluir o resumo "${draft.title.trim() || "Sem título"}"?`)) {
                              onDeleteDraft(draft.id);
                            }
                          }}
                          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-rose-600 opacity-80 transition hover:bg-rose-50 hover:opacity-100 dark:text-rose-400 dark:hover:bg-rose-950/50"
                          title="Excluir rascunho"
                        >
                          <Trash2 className="h-3 w-3" />
                          Excluir
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
