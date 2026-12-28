import { useEffect, useState } from "react";
import { api, type MedicalImageItem } from "../lib/api";

interface Props {
  open: boolean;
  frente: string;
  verso: string;
  onClose: () => void;
  onApplied: (next: { frente: string; verso: string; image_url: string; placed_by: string }) => Promise<void> | void;
}

type SelectedImage = MedicalImageItem & { customCaption: string };

const PLACEMENT_OPTIONS = [
  { id: "auto", label: "✨ Automático (IA escolhe o melhor lugar)" },
  { id: "front", label: "Frente (final)" },
  { id: "back_top", label: "Verso (topo)" },
  { id: "back_bottom", label: "Verso (final)" },
] as const;

const SOURCE_OPTIONS = [
  { id: "auto", label: "Google Imagens (Auto)" },
  { id: "medical", label: "NIH / Wikimedia" },
  { id: "brave", label: "Brave" },
] as const;

type SourceOption = (typeof SOURCE_OPTIONS)[number]["id"];
type LangOption = "pt-br" | "en";

const FOCUS_CHIPS = [
  { label: "Esquema", token: "diagram", tokenPt: "esquema" },
  { label: "Anatomia", token: "anatomy diagram", tokenPt: "anatomia diagrama" },
  { label: "Radiopaedia", token: "site:radiopaedia.org", tokenPt: "site:radiopaedia.org" },
  { label: "ECG (LITFL)", token: "site:litfl.com", tokenPt: "site:litfl.com" },
  { label: "DermNet", token: "site:dermnetnz.org", tokenPt: "site:dermnetnz.org" },
  { label: "StatPearls/NIH", token: "site:ncbi.nlm.nih.gov", tokenPt: "site:ncbi.nlm.nih.gov" },
] as const;

export function MedicalImageModal({ open, frente, verso, onClose, onApplied }: Props) {
  const [query, setQuery] = useState("");
  const [lastAutoQuery, setLastAutoQuery] = useState("");
  const [suggestedQueries, setSuggestedQueries] = useState<string[]>([]);
  const [results, setResults] = useState<MedicalImageItem[]>([]);
  const [selectedList, setSelectedList] = useState<SelectedImage[]>([]);
  const [placement, setPlacement] = useState<string>("back_bottom");
  const [instruction, setInstruction] = useState("");
  const [lang, setLang] = useState<LangOption>("en");
  const [source, setSource] = useState<SourceOption>("auto");
  const [providerUsed, setProviderUsed] = useState("");
  const [googleConfigured, setGoogleConfigured] = useState<boolean | null>(null);
  const [searching, setSearching] = useState(false);
  const [applying, setApplying] = useState(false);
  const [applyProgress, setApplyProgress] = useState("");
  const [err, setErr] = useState("");

  async function runSearch(
    customQuery?: string,
    opts?: { lang?: LangOption; source?: SourceOption }
  ) {
    setSearching(true);
    setErr("");
    try {
      const nextLang = opts?.lang ?? lang;
      const nextSource = opts?.source ?? source;
      const q = customQuery !== undefined ? customQuery : query;
      const res = await api.searchMedicalImages({
        frente,
        verso,
        query: q.trim(),
        limit: 24,
        lang: nextLang,
        source: nextSource,
      });
      setResults(res.results || []);
      setProviderUsed(res.provider_used || "");
      if (typeof res.google_configured === "boolean") {
        setGoogleConfigured(res.google_configured);
      }
      if (res.queries?.length) setSuggestedQueries(res.queries);
      if (!q.trim() && res.query_used) {
        setQuery(res.query_used);
        setLastAutoQuery(res.query_used);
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
    setLastAutoQuery("");
    setSuggestedQueries([]);
    setResults([]);
    setSelectedList([]);
    setPlacement("back_bottom");
    setInstruction("");
    setLang("en");
    setSource("auto");
    setProviderUsed("");
    setGoogleConfigured(null);
    setApplyProgress("");
    setErr("");
    void runSearch("", { lang: "en", source: "auto" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  function handleChangeLang(nextLang: LangOption) {
    if (nextLang === lang) return;
    setLang(nextLang);
    // Se a query atual era a gerada automaticamente, limpa para gerar no novo idioma
    const isAuto = !query.trim() || query.trim() === lastAutoQuery.trim();
    const qToUse = isAuto ? "" : query;
    if (isAuto) setQuery("");
    void runSearch(qToUse, { lang: nextLang });
  }

  function handleChangeSource(nextSource: SourceOption) {
    if (nextSource === source) return;
    setSource(nextSource);
    void runSearch(query, { source: nextSource });
  }

  function applyFocusChip(chip: (typeof FOCUS_CHIPS)[number]) {
    const token = lang === "en" ? chip.token : chip.tokenPt;
    const base = query.replace(/\bsite:[^\s]+/gi, "").replace(/\s+/g, " ").trim();
    let nextQ = base;
    if (token.startsWith("site:")) {
      nextQ = base ? `${base} ${token}` : token;
    } else if (!base.toLowerCase().includes(token.toLowerCase())) {
      nextQ = base ? `${base} ${token}` : token;
    }
    setQuery(nextQ);
    void runSearch(nextQ);
  }

  const externalGoogleUrl = `https://www.google.com/search?udm=2&q=${encodeURIComponent(
    (query || lastAutoQuery || "").trim()
  )}`;

  function toggleSelect(item: MedicalImageItem) {
    setSelectedList((prev) => {
      const exists = prev.some((x) => x.image_url === item.image_url);
      if (exists) {
        return prev.filter((x) => x.image_url !== item.image_url);
      }
      return [
        ...prev,
        {
          ...item,
          customCaption: (item.title || item.caption || "").slice(0, 140),
        },
      ];
    });
  }

  function updateCaption(imageUrl: string, nextCaption: string) {
    setSelectedList((prev) =>
      prev.map((x) => (x.image_url === imageUrl ? { ...x, customCaption: nextCaption } : x))
    );
  }

  function removeSelected(imageUrl: string) {
    setSelectedList((prev) => prev.filter((x) => x.image_url !== imageUrl));
  }

  async function handleApply() {
    if (selectedList.length === 0) return;
    setApplying(true);
    setErr("");
    try {
      let curFrente = frente;
      let curVerso = verso;
      let lastRes: { frente: string; verso: string; image_url: string; placed_by: string } | null = null;

      for (let i = 0; i < selectedList.length; i++) {
        const item = selectedList[i];
        setApplyProgress(
          selectedList.length > 1
            ? `Salvando imagem ${i + 1} de ${selectedList.length}...`
            : "Salvando e posicionando..."
        );
        const res = await api.applyMedicalImage({
          frente: curFrente,
          verso: curVerso,
          image_url: item.image_url,
          caption: (item.customCaption || item.title || item.caption || "").trim(),
          placement,
          instruction: instruction.trim(),
        });
        curFrente = res.frente;
        curVerso = res.verso;
        lastRes = res;
      }

      if (lastRes) {
        await onApplied(lastRes);
        onClose();
      }
    } catch (e) {
      setErr((e as Error).message || "Erro ao inserir imagem no card.");
    } finally {
      setApplying(false);
      setApplyProgress("");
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
        className="flex max-h-[92dvh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-[#0F131A] text-slate-100 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
          <div>
            <h3 className="text-sm font-bold text-white">🖼️ Buscar imagem médica real</h3>
            <p className="text-[11px] text-slate-400">
              {providerUsed ? `${providerUsed}` : "Google Imagens (Serper / SerpApi) → NIH / Wikimedia"} · até 24 resultados · mantém seleção entre buscas
            </p>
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
          {googleConfigured === false && source === "auto" && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-[11px] text-amber-200">
              Google Imagens (Serper/SerpApi) ainda não está configurado no servidor. Adicione{" "}
              <code className="rounded bg-black/30 px-1">SERPER_API_KEY</code> ou{" "}
              <code className="rounded bg-black/30 px-1">SERPAPI_KEY</code> nas variáveis de ambiente para ativar resultados diretos do Google — usando{" "}
              <strong>{providerUsed || "fontes alternativas"}</strong> por enquanto.
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex rounded-xl border border-slate-700/80 bg-slate-900/70 p-0.5">
              {SOURCE_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => handleChangeSource(opt.id)}
                  className={`rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
                    source === opt.id
                      ? "bg-sky-600/30 text-sky-200"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <div className="flex rounded-xl border border-slate-700/80 bg-slate-900/70 p-0.5">
              <button
                type="button"
                onClick={() => handleChangeLang("en")}
                className={`rounded-lg px-2 py-1 text-[11px] font-medium transition ${
                  lang === "en" ? "bg-emerald-600/30 text-emerald-200" : "text-slate-400 hover:text-slate-200"
                }`}
                title="Termos em inglês (acervo médico muito maior)"
              >
                EN
              </button>
              <button
                type="button"
                onClick={() => handleChangeLang("pt-br")}
                className={`rounded-lg px-2 py-1 text-[11px] font-medium transition ${
                  lang === "pt-br" ? "bg-emerald-600/30 text-emerald-200" : "text-slate-400 hover:text-slate-200"
                }`}
                title="Termos em português"
              >
                PT-BR
              </button>
            </div>
            <a
              href={externalGoogleUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="ml-auto rounded-lg border border-slate-700 bg-slate-900/70 px-2.5 py-1 text-[11px] text-slate-300 hover:border-sky-500 hover:text-sky-200"
            >
              Abrir no Google Imagens ↗
            </a>
          </div>

          <div className="flex gap-2">
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !searching) void runSearch(query);
              }}
              placeholder={
                lang === "en"
                  ? "Ex.: Billroth II reconstruction diagram, STEMI ECG, pleural effusion X-ray..."
                  : "Ex.: Billroth II esquema, Y de Roux cirurgia, ECG supra ST..."
              }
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

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-slate-400">Foco médico:</span>
            {FOCUS_CHIPS.map((chip) => (
              <button
                key={chip.label}
                type="button"
                onClick={() => applyFocusChip(chip)}
                className="rounded-full border border-sky-500/35 bg-sky-950/35 px-2.5 py-0.5 text-[11px] text-sky-200 hover:border-sky-400 hover:bg-sky-900/50"
              >
                {chip.label}
              </button>
            ))}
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
              {source === "medical"
                ? "Buscando esquemas e exames no Open-i/NIH e Wikimedia..."
                : source === "brave"
                ? "Buscando imagens didáticas no Brave Imagens..."
                : "Buscando imagens didáticas no Google Imagens..."}
            </div>
          ) : results.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-400">
              Nenhuma imagem encontrada para esse termo. Tente outro termo, troque para EN/PT-BR ou clique em um foco médico acima.
            </div>
          ) : (
            <div className="grid max-h-[42vh] grid-cols-2 gap-2.5 overflow-y-auto pr-1 sm:grid-cols-4">
              {results.map((item) => {
                const selIdx = selectedList.findIndex((x) => x.image_url === item.image_url);
                const isSel = selIdx !== -1;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => toggleSelect(item)}
                    className={`group relative flex flex-col overflow-hidden rounded-xl border text-left transition ${
                      isSel
                        ? "border-emerald-400 bg-emerald-950/30 ring-2 ring-emerald-500/40"
                        : "border-slate-800 bg-slate-900/60 hover:border-slate-600"
                    }`}
                  >
                    {isSel && (
                      <span className="absolute right-1.5 top-1.5 z-10 flex h-5 min-w-5 items-center justify-center rounded-full bg-emerald-500 px-1.5 text-[10px] font-bold text-slate-950 shadow">
                        {selIdx + 1}
                      </span>
                    )}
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
                      <div className="truncate text-[10px] text-slate-400">{item.source}</div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {selectedList.length > 0 && (
            <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-900/70 p-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-emerald-300">
                  Selecionadas ({selectedList.length}) — ajuste a legenda para a IA saber o que cada foto mostra:
                </span>
                <button
                  type="button"
                  onClick={() => setSelectedList([])}
                  className="text-[11px] text-slate-400 hover:text-rose-300"
                >
                  Limpar seleção
                </button>
              </div>

              <div className="max-h-36 space-y-1.5 overflow-y-auto pr-1">
                {selectedList.map((item, idx) => (
                  <div
                    key={item.image_url}
                    className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950/70 p-1.5"
                  >
                    <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-emerald-500/20 text-[10px] font-bold text-emerald-300">
                      {idx + 1}
                    </span>
                    <img
                      src={item.thumb_url}
                      alt={item.customCaption}
                      className="h-9 w-9 shrink-0 rounded bg-black/40 object-contain"
                    />
                    <input
                      type="text"
                      value={item.customCaption}
                      onChange={(e) => updateCaption(item.image_url, e.target.value)}
                      placeholder="Legenda da imagem (ex.: Reconstrução em Y de Roux)"
                      className="min-w-0 flex-1 rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => removeSelected(item.image_url)}
                      className="rounded px-1.5 py-1 text-xs text-slate-400 hover:bg-slate-800 hover:text-rose-300"
                      title="Remover"
                    >
                      ✕
                    </button>
                  </div>
                ))}
              </div>

              <div className="pt-1 text-xs font-semibold text-slate-200">Onde inserir?</div>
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
                <textarea rows={1}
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
            disabled={selectedList.length === 0 || applying}
            onClick={() => void handleApply()}
            className="rounded-xl bg-gradient-to-r from-emerald-600 to-sky-600 px-4 py-2 text-xs font-semibold text-white hover:from-emerald-500 hover:to-sky-500 disabled:opacity-50"
          >
            {applying
              ? applyProgress || "Salvando..."
              : selectedList.length > 1
              ? `Inserir ${selectedList.length} imagens no card`
              : "Inserir imagem no card"}
          </button>
        </div>
      </div>
    </div>
  );
}
