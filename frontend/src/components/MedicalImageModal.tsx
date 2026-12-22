import { useEffect, useState } from "react";
import { api, type MedicalImageItem } from "../lib/api";

interface Props {
  open: boolean;
  frente: string;
  verso: string;
  onClose: () => void;
  onApplied: (next: { frente: string; verso: string; image_url: string; placed_by: string }) => Promise<void> | void;
}

const PLACEMENT_OPTIONS = [
  { id: "auto", label: "✨ Automático (IA escolhe o melhor lugar)" },
  { id: "front", label: "Frente (final)" },
  { id: "back_top", label: "Verso (topo)" },
  { id: "back_bottom", label: "Verso (final)" },
] as const;

export function MedicalImageModal({ open, frente, verso, onClose, onApplied }: Props) {
  const [query, setQuery] = useState("");
  const [suggestedQueries, setSuggestedQueries] = useState<string[]>([]);
  const [results, setResults] = useState<MedicalImageItem[]>([]);
  const [selected, setSelected] = useState<MedicalImageItem | null>(null);
  const [placement, setPlacement] = useState<string>("auto");
  const [instruction, setInstruction] = useState("");
  const [searching, setSearching] = useState(false);
  const [applying, setApplying] = useState(false);
  const [err, setErr] = useState("");

  async function runSearch(customQuery?: string) {
    setSearching(true);
    setErr("");
    try {
      const q = customQuery !== undefined ? customQuery : query;
      const res = await api.searchMedicalImages({ frente, verso, query: q.trim(), limit: 8 });
      setResults(res.results || []);
      if (res.queries?.length) setSuggestedQueries(res.queries);
      if (!q.trim() && res.query_used) setQuery(res.query_used);
      if ((res.results || []).length > 0) {
        setSelected(res.results[0]);
      } else {
        setSelected(null);
      }
    } catch (e) {
      setErr((e as Error).message || "Erro ao buscar imagens médicas.");
    } finally {
      setSearching(false);
    }
  }

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setSuggestedQueries([]);
    setResults([]);
    setSelected(null);
    setPlacement("auto");
    setInstruction("");
    setErr("");
    void runSearch("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  async function handleApply() {
    if (!selected) return;
    setApplying(true);
    setErr("");
    try {
      const res = await api.applyMedicalImage({
        frente,
        verso,
        image_url: selected.image_url,
        caption: selected.title || selected.caption || "",
        placement,
        instruction: instruction.trim(),
      });
      await onApplied(res);
      onClose();
    } catch (e) {
      setErr((e as Error).message || "Erro ao inserir imagem no card.");
    } finally {
      setApplying(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Buscar imagem médica"
      className="fixed inset-0 z-[90] flex items-center justify-center bg-black/75 p-3"
      onClick={onClose}
    >
      <div
        className="flex max-h-[90dvh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-[#0F131A] text-slate-100 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
          <div>
            <h3 className="text-sm font-bold text-white">🖼️ Buscar imagem médica real</h3>
            <p className="text-[11px] text-slate-400">Brave Imagens · até 24 resultados por busca (salva no seu Supabase)</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
          >
            Fechar
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          <div className="flex gap-2">
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !searching) void runSearch(query);
              }}
              placeholder="Termo em inglês (ex.: gastric ulcer Johnson classification, ECG anterior STEMI...)"
              className="flex-1 rounded-xl border border-slate-700 bg-slate-900/90 px-3 py-2 text-xs text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
            />
            <button
              type="button"
              disabled={searching}
              onClick={() => void runSearch(query)}
              className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {searching ? "Buscando..." : "Buscar"}
            </button>
          </div>

          {suggestedQueries.length > 1 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-slate-400">Explorar tópicos:</span>
              {suggestedQueries.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => {
                    setQuery(q);
                    void runSearch(q);
                  }}
                  className="rounded-full border border-slate-700 bg-slate-800/70 px-2.5 py-0.5 text-[11px] text-slate-200 hover:border-sky-500 hover:text-sky-300"
                >
                  {q}
                </button>
              ))}
            </div>
          )}

          {err && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-3 py-2 text-xs text-rose-200">
              {err}
            </div>
          )}

          {searching ? (
            <div className="py-10 text-center text-xs text-slate-400">
              Gerando termos clínicos e consultando Wikimedia Commons + Open-i/NIH...
            </div>
          ) : results.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-400">
              Nenhuma imagem encontrada para esse termo. Tente outro termo técnico em inglês.
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
              {results.map((item) => {
                const isSel = selected?.id === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setSelected(item)}
                    className={`group flex flex-col overflow-hidden rounded-xl border text-left transition ${
                      isSel
                        ? "border-sky-400 bg-sky-950/40 ring-2 ring-sky-500/40"
                        : "border-slate-800 bg-slate-900/60 hover:border-slate-600"
                    }`}
                  >
                    <div className="flex h-28 w-full items-center justify-center bg-black/50 p-1">
                      <img
                        src={item.thumb_url}
                        alt={item.title}
                        loading="lazy"
                        className="max-h-full max-w-full rounded object-contain"
                      />
                    </div>
                    <div className="space-y-0.5 p-2">
                      <div className="line-clamp-2 text-[11px] font-medium text-slate-100">{item.title}</div>
                      <div className="text-[10px] text-slate-400">{item.source}</div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {selected && (
            <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-900/70 p-3">
              <div className="text-xs font-semibold text-slate-200">Onde inserir a imagem?</div>
              <div className="flex flex-wrap gap-1.5">
                {PLACEMENT_OPTIONS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setPlacement(opt.id)}
                    className={`rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition ${
                      placement === opt.id
                        ? "border-sky-400 bg-sky-600/25 text-sky-200"
                        : "border-slate-700 bg-slate-800/60 text-slate-300 hover:border-slate-500"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              {placement === "auto" && (
                <input
                  type="text"
                  value={instruction}
                  onChange={(e) => setInstruction(e.target.value)}
                  placeholder="Opcional: ex. 'logo abaixo da classificação de Johnson' ou 'junto da pegadinha de prova'"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3 py-2 text-xs text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
                />
              )}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-slate-800 px-4 py-3">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
          >
            Cancelar
          </button>
          <button
            type="button"
            disabled={!selected || applying}
            onClick={() => void handleApply()}
            className="rounded-xl bg-gradient-to-r from-emerald-600 to-sky-600 px-4 py-2 text-xs font-semibold text-white hover:from-emerald-500 hover:to-sky-500 disabled:opacity-50"
          >
            {applying ? "Salvando e posicionando..." : "Inserir imagem no card"}
          </button>
        </div>
      </div>
    </div>
  );
}
