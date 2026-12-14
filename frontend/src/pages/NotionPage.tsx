import { useRef, useState } from "react";
import {
  ArrowRight,
  Bold,
  CheckCircle2,
  FilePlus2,
  FolderOpen,
  Heading2,
  ImagePlus,
  Layers,
  List,
  RotateCcw,
  Save,
  Search,
  Sparkles,
  UploadCloud,
  Wand2,
  X,
} from "lucide-react";
import { AvisosBanner } from "../components/AvisosBanner";
import { NotionDocPreview } from "../components/NotionDocPreview";
import { api } from "../lib/api";
import type { ExtraImageUpload, NotionBlockSpec, NotionDoc, NotionMediaItem } from "../lib/types";

type NotionSub = "live" | "optimize" | "material";
const MAX_IMG_BYTES = 5 * 1024 * 1024;

const STRUCTURE_PRESETS: Array<{ id: string; label: string; hint: string }> = [
  { id: "auto", label: "Auto (IA decide)", hint: "" },
  { id: "tabela", label: "Tabela", hint: "Organizar este tópico em uma tabela limpa com cabeçalho e critérios objetivos." },
  { id: "colunas", label: "2 Colunas", hint: "Montar comparação lado a lado em 2 colunas (fundindo com o tópico relacionado se fizer sentido)." },
  { id: "callout", label: "Callout / Alerta", hint: "Destacar como callout colorido com ícone, macete e subtópicos de prova." },
  { id: "fluxo", label: "Fluxograma →", hint: "Estruturar como sequência fisiopatológica ou algoritmo de conduta com setas →." },
  { id: "fundir", label: "Reorganizar seção", hint: "Usar replace_range para reorganizar e enriquecer a seção correspondente." },
];

interface Props {
  aiMode: string;
  modelOverride: string | null;
  defaultParent: string;
  onSubChange: (sub: NotionSub) => void;
  onSendToAnki: (text: string, tag: string) => void;
}

function docToMarkdown(doc: NotionDoc): string {
  const lines: string[] = [];
  if (doc.titulo) lines.push(`# ${doc.titulo}`);
  const walk = (blocos: NotionBlockSpec[]) => {
    for (const b of blocos) {
      const bt = String(b.tipo || "").toLowerCase();
      const txt = String(b.texto || "").trim();
      if (bt === "h1" && txt) lines.push(`## ${txt}`);
      else if (bt === "h2" && txt) lines.push(`### ${txt}`);
      else if (bt === "h3" && txt) lines.push(`#### ${txt}`);
      else if (bt === "bullet" || bt === "number") {
        for (const it of b.itens || (txt ? [txt] : [])) {
          if (typeof it === "string") lines.push(`- ${it}`);
          else {
            lines.push(`- ${it.texto}`);
            (it.subitens || []).forEach((s) => lines.push(`  - ${s}`));
          }
        }
      } else if (bt === "table") {
        const rows = [...(b.colunas ? [b.colunas as string[]] : []), ...(b.linhas || [])];
        rows.forEach((r) => lines.push(`| ${r.join(" | ")} |`));
      } else if (bt === "columns") {
        ((b.colunas || []) as NotionBlockSpec[]).forEach((c) => {
          if (c.titulo) lines.push(`#### ${c.titulo}`);
          if (c.texto) lines.push(c.texto);
          (c.itens || []).forEach((it) => lines.push(`- ${typeof it === "string" ? it : it.texto}`));
          if (c.blocos) walk(c.blocos);
        });
      } else if ((bt === "callout" || bt === "revisar") && (b.titulo || txt)) {
        lines.push(`> **${bt === "revisar" ? "REVISAR" : b.titulo || ""}** ${txt}`.trim());
      } else if (bt === "toggle" && txt) {
        lines.push(`**${txt}**`);
        if (b.filhos) walk(b.filhos);
      } else if (txt && bt !== "toc" && bt !== "image_anchor") {
        lines.push(txt);
      }
    }
  };
  walk(doc.blocos || []);
  return lines.join("\n").trim();
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || "").split(",")[1] || "");
    reader.onerror = () => reject(new Error("Falha ao ler arquivo."));
    reader.readAsDataURL(file);
  });
}

export function NotionPage({ aiMode, modelOverride, defaultParent, onSubChange, onSendToAnki }: Props) {
  const [sub, setSub] = useState<NotionSub>("live");
  const [avisos, setAvisos] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [parentId, setParentId] = useState(defaultParent);
  const [extraImages, setExtraImages] = useState<Record<string, ExtraImageUpload>>({});
  const [imgCaption, setImgCaption] = useState("");

  // Live
  const [temaAula, setTemaAula] = useState("");
  const [topico, setTopico] = useState("");
  const [presetId, setPresetId] = useState("auto");
  const [targetHeadingIdx, setTargetHeadingIdx] = useState("auto");
  const [extraInstr, setExtraInstr] = useState("");
  const [liveDoc, setLiveDoc] = useState<NotionDoc | null>(null);
  const [liveTouched, setLiveTouched] = useState<number[]>([]);
  const [undoStack, setUndoStack] = useState<NotionDoc[]>([]);
  const [drafts, setDrafts] = useState<Array<{ titulo: string; atualizado_em: string; doc: NotionDoc }>>([]);
  const topicoRef = useRef<HTMLTextAreaElement | null>(null);

  // Optimize
  const [searchQ, setSearchQ] = useState("");
  const [pages, setPages] = useState<Array<{ id: string; title: string; last_edited_time: string }>>([]);
  const [pageInput, setPageInput] = useState("");
  const [origPage, setOrigPage] = useState<{
    page_id: string;
    title: string;
    markdown: string;
    media: NotionMediaItem[];
    unsupported_blocks: Array<{ id: string; type: string }>;
    can_replace_original: boolean;
  } | null>(null);
  const [optInstr, setOptInstr] = useState("");
  const [optDoc, setOptDoc] = useState<NotionDoc | null>(null);
  const [optAudit, setOptAudit] = useState<Record<string, number>>({});
  const [confirmReplace, setConfirmReplace] = useState(false);

  // Material
  const [matTema, setMatTema] = useState("");
  const [matText, setMatText] = useState("");
  const [matInstr, setMatInstr] = useState("");
  const [matChunks, setMatChunks] = useState<Array<{ index: number; title: string; text: string; chars: number }>>([]);
  const [matSelected, setMatSelected] = useState<number[]>([]);
  const [matDoc, setMatDoc] = useState<NotionDoc | null>(null);
  const [polishing, setPolishing] = useState(false);
  const [polishNotes, setPolishNotes] = useState<string[]>([]);
  const [optUndo, setOptUndo] = useState<NotionDoc | null>(null);
  const [matUndo, setMatUndo] = useState<NotionDoc | null>(null);

  const changeSub = (next: NotionSub) => {
    setSub(next);
    onSubChange(next);
  };

  const clearFeedback = () => {
    setError("");
    setOkMsg("");
  };

  const mediaPreviewMap: Record<string, string> = {};
  for (const [k, v] of Object.entries(extraImages)) mediaPreviewMap[k] = v.preview_url;

  function applyEditorSnippet(prefix: string, suffix = "", fallbackText = "") {
    const el = topicoRef.current;
    if (!el) {
      setTopico((prev) => `${prev}${prefix}${fallbackText}${suffix}`);
      return;
    }
    const start = el.selectionStart ?? topico.length;
    const end = el.selectionEnd ?? topico.length;
    const selected = topico.slice(start, end) || fallbackText;
    const next = topico.slice(0, start) + prefix + selected + suffix + topico.slice(end);
    setTopico(next);
    requestAnimationFrame(() => {
      el.focus();
      const cursor = start + prefix.length + selected.length + suffix.length;
      el.setSelectionRange(cursor, cursor);
    });
  }

  async function attachImage(file: File | null, targetSetter: (fn: (prev: NotionDoc | null) => NotionDoc | null) => void) {
    if (!file) return;
    clearFeedback();
    if (file.size > MAX_IMG_BYTES) {
      setError("Imagem excede 5 MiB (limite do plano gratuito do Notion).");
      return;
    }
    const b64 = await fileToBase64(file);
    const ref = `IMG_NEW_${Object.keys(extraImages).length + 1}`;
    const preview_url = URL.createObjectURL(file);
    setExtraImages((prev) => ({
      ...prev,
      [ref]: { filename: file.name, data_b64: b64, content_type: file.type || "image/png", caption: imgCaption.trim(), preview_url },
    }));
    targetSetter((prev) => {
      if (!prev) return prev;
      return { ...prev, blocos: [...prev.blocos, { tipo: "image_anchor", ref, caption: imgCaption.trim() }] };
    });
    setImgCaption("");
    setOkMsg(`Imagem [${ref}] inserida no final do rascunho.`);
  }

  async function handlePolishDoc(source: NotionSub) {
    const target = source === "live" ? liveDoc : source === "optimize" ? optDoc : matDoc;
    if (!target || busy || polishing) return;
    clearFeedback();
    setPolishing(true);
    try {
      const foco = source === "live" ? extraInstr : source === "optimize" ? optInstr : matInstr;
      const env = await api.notionPolish({
        doc: target,
        foco_estetico: foco,
        media_items: source === "optimize" ? origPage?.media || [] : [],
        mode: aiMode,
        model_override: modelOverride,
      });
      if (source === "live") {
        setUndoStack((prev) => [...prev.slice(-14), structuredClone(target)]);
        setLiveDoc(env.dados.doc);
        setLiveTouched([]);
      } else if (source === "optimize") {
        setOptUndo(structuredClone(target));
        setOptDoc(env.dados.doc);
        setOptAudit(env.dados.audit || {});
      } else {
        setMatUndo(structuredClone(target));
        setMatDoc(env.dados.doc);
      }
      setAvisos(env.avisos);
      setPolishNotes(env.dados.melhorias_aplicadas || []);
      const st = env.dados.stats;
      setOkMsg(
        `Conferência estética concluída via ${env.telemetria.model} (${env.telemetria.total_s}s) · ${st.blocos_antes} → ${st.blocos_depois} blocos.`
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPolishing(false);
    }
  }

  async function publishNew(doc: NotionDoc) {
    clearFeedback();
    setBusy(true);
    try {
      const created = await api.notionPublishNew(parentId, doc, extraImages);
      setOkMsg(`Página criada no Notion: ${created.url || created.id}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveDraft(doc: NotionDoc) {
    clearFeedback();
    try {
      await api.notionSaveDraft(doc);
      setOkMsg("Rascunho salvo na nuvem.");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const liveHeadings = (liveDoc?.blocos || [])
    .map((b, idx) => ({ idx, tipo: String(b.tipo || "").toLowerCase(), texto: String(b.texto || "").trim() }))
    .filter((h) => ["h1", "heading_1", "h2", "heading_2", "h3", "heading_3"].includes(h.tipo) && h.texto);

  async function handleAddLiveTopic() {
    if (!topico.trim() || busy) return;
    clearFeedback();
    setBusy(true);
    const preset = STRUCTURE_PRESETS.find((p) => p.id === presetId);
    const directives: string[] = [];
    if (preset?.hint) directives.push(preset.hint);
    if (targetHeadingIdx !== "auto") {
      const chosen = liveHeadings.find((h) => String(h.idx) === targetHeadingIdx);
      if (chosen) directives.push(`Posicionar ou reorganizar dentro da seção [${chosen.idx}] "${chosen.texto}".`);
    }
    if (extraInstr.trim()) directives.push(extraInstr.trim());

    try {
      const env = await api.notionLiveStep({
        current_doc: liveDoc,
        tema_aula: temaAula,
        novo_topico: topico,
        instrucao_extra: directives.join(" "),
        mode: aiMode,
        model_override: modelOverride,
      });
      if (liveDoc) setUndoStack((prev) => [...prev.slice(-14), structuredClone(liveDoc)]);
      setLiveDoc(env.dados.doc);
      setLiveTouched(env.dados.touched_indices || []);
      setAvisos(env.avisos);
      setTopico("");
      setExtraInstr("");
      setPresetId("auto");
      setTargetHeadingIdx("auto");
      if (env.telemetria.model) setOkMsg(`Organizado via ${env.telemetria.model} (${env.telemetria.total_s}s).`);
      requestAnimationFrame(() => topicoRef.current?.focus());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">Notion Studio</h1>
          <p className="text-xs text-slate-500">Montagem progressiva lado a lado, auditoria de páginas e resumos de material</p>
        </div>
        <div className="flex flex-wrap gap-1.5 rounded-xl border border-slate-200 bg-white p-1 shadow-2xs">
          {(
            [
              ["live", "Ao vivo (lado a lado)"],
              ["optimize", "Editar / Otimizar"],
              ["material", "Novo (Tema / PDF)"],
            ] as Array<[NotionSub, string]>
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => changeSub(id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                sub === id ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <AvisosBanner avisos={avisos} onDismiss={() => setAvisos([])} />
      {error && <div className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">{error}</div>}
      {okMsg && (
        <div className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{okMsg}</span>
        </div>
      )}

      {polishNotes.length > 0 && (
        <div className="mb-4 rounded-xl border border-indigo-200 bg-indigo-50/75 px-4 py-3 text-xs text-indigo-950">
          <div className="flex items-center justify-between gap-2 font-semibold text-indigo-900">
            <span className="inline-flex items-center gap-1.5">
              <Wand2 className="h-3.5 w-3.5 text-indigo-600" />
              Ajustes aplicados pela 2ª camada ({polishNotes.length})
            </span>
            <button type="button" onClick={() => setPolishNotes([])} className="rounded p-0.5 hover:bg-indigo-100">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-indigo-900">
            {polishNotes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </div>
      )}

      {sub === "live" && (
        <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12">
          <div className="space-y-3 lg:sticky lg:top-16 lg:col-span-5">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
              <div className="mb-3">
                <label className="mb-1 block text-xs font-semibold text-slate-700">Tema da aula</label>
                <input
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none"
                  value={temaAula}
                  onChange={(e) => setTemaAula(e.target.value)}
                  placeholder="Ex.: GO 1 - Ciclo Menstrual e Anticoncepção"
                />
              </div>

              <div className="mb-3">
                <label className="mb-1.5 block text-xs font-semibold text-slate-700">Estrutura sugerida</label>
                <div className="flex flex-wrap gap-1.5">
                  {STRUCTURE_PRESETS.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => setPresetId(p.id)}
                      className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                        presetId === p.id
                          ? "border-sky-600 bg-sky-50 text-sky-800"
                          : "border-slate-200 bg-slate-50 text-slate-600 hover:border-slate-300"
                      }`}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>

              {liveHeadings.length > 0 && (
                <div className="mb-3">
                  <label className="mb-1 block text-xs font-semibold text-slate-700">Onde encaixar</label>
                  <select
                    className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-800 focus:border-sky-600 focus:outline-none"
                    value={targetHeadingIdx}
                    onChange={(e) => setTargetHeadingIdx(e.target.value)}
                  >
                    <option value="auto">Automático (IA decide o melhor lugar ou funde seções)</option>
                    {liveHeadings.map((h) => (
                      <option key={h.idx} value={String(h.idx)}>
                        Na seção: {h.texto}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="mb-2.5">
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1">
                  <label className="text-xs font-semibold text-slate-700">Anotação (Ctrl + Enter envia)</label>
                  <div className="flex items-center gap-1">
                    <button type="button" title="Negrito" onClick={() => applyEditorSnippet("**", "**", "termo")} className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-bold text-slate-700 hover:bg-slate-100"><Bold className="h-3 w-3" /></button>
                    <button type="button" title="Seção H2" onClick={() => applyEditorSnippet("\n## ", "\n", "Seção")} className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"><Heading2 className="h-3 w-3" /></button>
                    <button type="button" title="Lista" onClick={() => applyEditorSnippet("\n- ", "", "item")} className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-100"><List className="h-3 w-3" /></button>
                    <button type="button" title="Seta" onClick={() => applyEditorSnippet(" → ")} className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-100">→</button>
                    <button type="button" title="Maior/igual" onClick={() => applyEditorSnippet(" ≥ ")} className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-100">≥</button>
                    <button type="button" title="Menor/igual" onClick={() => applyEditorSnippet(" ≤ ")} className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-100">≤</button>
                    <button type="button" title="Alerta" onClick={() => applyEditorSnippet("\n[ALERTA]: ", "", "Contraindicação")} className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs text-amber-800 hover:bg-amber-100">⚠️</button>
                  </div>
                </div>
                <textarea
                  ref={topicoRef}
                  rows={7}
                  value={topico}
                  onChange={(e) => setTopico(e.target.value)}
                  onKeyDown={(e) => {
                    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                      e.preventDefault();
                      handleAddLiveTopic();
                    }
                  }}
                  placeholder="Digite suas notas livres, tópicos, comparações ou pegadinhas. A IA decide onde posicionar e como estruturar."
                  className="w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm leading-relaxed text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none"
                />
              </div>

              <input
                className="mb-3 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none"
                value={extraInstr}
                onChange={(e) => setExtraInstr(e.target.value)}
                placeholder="Instrução livre opcional (ex.: comparar com o método anterior em 2 colunas)"
              />

              <button
                type="button"
                disabled={busy || !topico.trim()}
                onClick={handleAddLiveTopic}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
              >
                <Sparkles className="h-4 w-4 text-sky-400" />
                {busy ? "Organizando no resumo..." : "Adicionar e organizar tópico"}
              </button>

              <div className="mt-2 grid grid-cols-2 gap-2">
                <button
                  type="button"
                  disabled={!undoStack.length}
                  onClick={() => {
                    const prev = undoStack[undoStack.length - 1];
                    setUndoStack((s) => s.slice(0, -1));
                    setLiveDoc(prev);
                    setLiveTouched([]);
                  }}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-slate-200 bg-slate-50 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-40"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Desfazer ({undoStack.length})
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setLiveDoc(null);
                    setUndoStack([]);
                    setLiveTouched([]);
                    setAvisos([]);
                    setTargetHeadingIdx("auto");
                  }}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-slate-200 bg-slate-50 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
                >
                  <FilePlus2 className="h-3.5 w-3.5" />
                  Novo resumo
                </button>
              </div>
            </div>

            {liveDoc && (
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <label className="mb-1 block text-xs font-semibold text-slate-700">Página-mãe no Notion (ID ou URL)</label>
                <input
                  className="mb-2.5 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900"
                  value={parentId}
                  onChange={(e) => setParentId(e.target.value)}
                  placeholder="Deixe vazio para usar o padrão"
                />
                <button
                  type="button"
                  disabled={busy || polishing}
                  onClick={() => handlePolishDoc("live")}
                  className="mb-2 flex w-full items-center justify-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 py-2 text-xs font-semibold text-indigo-900 hover:bg-indigo-100 disabled:opacity-50"
                >
                  <Wand2 className="h-3.5 w-3.5 text-indigo-600" />
                  {polishing ? "Conferindo e polindo (2ª camada)..." : "Conferir e polir estética (Padrão CAR 3)"}
                </button>
                <button
                  type="button"
                  disabled={busy || polishing}
                  onClick={() => publishNew(liveDoc)}
                  className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-sky-600 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                >
                  <UploadCloud className="h-4 w-4" />
                  Publicar nova página no Notion
                </button>
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => saveDraft(liveDoc)}
                    className="inline-flex items-center justify-center gap-1 rounded-lg border border-slate-200 bg-white py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <Save className="h-3.5 w-3.5" />
                    Salvar rascunho
                  </button>
                  <button
                    type="button"
                    onClick={() => onSendToAnki(docToMarkdown(liveDoc), liveDoc.titulo || temaAula)}
                    className="inline-flex items-center justify-center gap-1 rounded-lg border border-slate-200 bg-white py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <Layers className="h-3.5 w-3.5 text-sky-600" />
                    Gerar Cards V4
                  </button>
                </div>
                <details className="mt-3 border-t border-slate-100 pt-2.5">
                  <summary className="flex cursor-pointer items-center gap-1.5 text-xs font-medium text-slate-600">
                    <ImagePlus className="h-3.5 w-3.5 text-sky-600" />
                    Anexar imagem (até 5 MiB)
                  </summary>
                  <input
                    className="mt-2 w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                    value={imgCaption}
                    onChange={(e) => setImgCaption(e.target.value)}
                    placeholder="Legenda opcional"
                  />
                  <input
                    className="mt-1.5 w-full text-xs text-slate-600"
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => attachImage(e.target.files?.[0] || null, setLiveDoc)}
                  />
                </details>
              </div>
            )}

            <details className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
              <summary className="flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-slate-700">
                <FolderOpen className="h-3.5 w-3.5 text-slate-500" />
                Rascunhos salvos na nuvem
              </summary>
              <button
                type="button"
                onClick={async () => {
                  try {
                    setDrafts((await api.notionDrafts()).drafts);
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
                className="mt-2 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
              >
                Atualizar lista
              </button>
              <div className="mt-2 space-y-1.5">
                {drafts.map((d, i) => (
                  <div key={i} className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-2.5 py-1.5 text-xs">
                    <div>
                      <div className="font-semibold text-slate-800">{d.titulo}</div>
                      <div className="text-[11px] text-slate-400">{d.atualizado_em}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setLiveDoc(d.doc);
                        setTemaAula(d.titulo);
                        setLiveTouched([]);
                      }}
                      className="inline-flex items-center gap-1 font-semibold text-sky-700 hover:text-sky-800"
                    >
                      Abrir <ArrowRight className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            </details>
          </div>

          <div className="min-h-[calc(100vh-140px)] rounded-xl border border-slate-200 bg-white p-6 shadow-2xs lg:col-span-7">
            <NotionDocPreview
              doc={liveDoc}
              touchedIndices={liveTouched}
              mediaPreview={mediaPreviewMap}
              onRemoveBlock={(idx) =>
                setLiveDoc((prev) => (prev ? { ...prev, blocos: prev.blocos.filter((_, i) => i !== idx) } : prev))
              }
            />
          </div>
        </div>
      )}

      {sub === "optimize" && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="mb-3 flex gap-2">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400" />
                <input
                  className="w-full rounded-xl border border-slate-200 py-2 pr-3 pl-9 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none"
                  value={searchQ}
                  onChange={(e) => setSearchQ(e.target.value)}
                  placeholder="Buscar página no Notion..."
                />
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  clearFeedback();
                  setBusy(true);
                  try {
                    const r = await api.notionSearch(searchQ);
                    setPages(r.pages);
                    if (r.pages.length) setPageInput(r.pages[0].id);
                  } catch (e) {
                    setError((e as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
                className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
              >
                Buscar
              </button>
            </div>

            {pages.length > 0 && (
              <select
                className="mb-3 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800"
                value={pageInput}
                onChange={(e) => setPageInput(e.target.value)}
              >
                {pages.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title} ({p.last_edited_time.slice(0, 10)})
                  </option>
                ))}
              </select>
            )}

            <div className="flex flex-wrap gap-2">
              <input
                className="min-w-[240px] flex-1 rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900"
                value={pageInput}
                onChange={(e) => setPageInput(e.target.value)}
                placeholder="Ou cole URL / ID da página"
              />
              <button
                type="button"
                disabled={busy || !pageInput.trim()}
                onClick={async () => {
                  clearFeedback();
                  setBusy(true);
                  try {
                    const data = await api.notionReadPage(pageInput);
                    setOrigPage(data);
                    setOptDoc(null);
                    setConfirmReplace(false);
                    if (!data.can_replace_original) {
                      setAvisos([`Blocos não suportados detectados (${data.unsupported_blocks.map((b) => b.type).join(", ")}). Publique como cópia nova.`]);
                    } else {
                      setAvisos([]);
                    }
                    setOkMsg(`Carregada: ${data.title} · ${data.media.length} imagem(ns) protegida(s).`);
                  } catch (e) {
                    setError((e as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
                className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
              >
                Carregar página
              </button>
            </div>
          </div>

          {origPage && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
              <details className="mb-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-600">
                  Original: {origPage.title} ({origPage.markdown.length} chars · {origPage.media.length} img)
                </summary>
                <pre className="mt-2 max-h-60 overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                  {origPage.markdown.slice(0, 6000)}
                </pre>
              </details>
              <input
                className="mb-3 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900"
                value={optInstr}
                onChange={(e) => setOptInstr(e.target.value)}
                placeholder="O que melhorar? (opcional)"
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    clearFeedback();
                    setBusy(true);
                    try {
                      const env = await api.notionOptimize({
                        source_markdown: origPage.markdown,
                        titulo_atual: origPage.title,
                        instrucao_usuario: optInstr,
                        media_items: origPage.media,
                        unsupported_blocks: origPage.unsupported_blocks,
                        mode: aiMode,
                        model_override: modelOverride,
                      });
                      setAvisos(env.avisos);
                      setOptDoc(env.dados.doc);
                      setOptAudit(env.dados.audit || {});
                      setOkMsg(`Otimizado via ${env.telemetria.model} (${env.telemetria.total_s}s).`);
                    } catch (e) {
                      setError((e as Error).message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  {busy ? "Auditando..." : "Otimizar no molde didático"}
                </button>
                <button
                  type="button"
                  onClick={() => onSendToAnki(origPage.markdown, origPage.title)}
                  className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Gerar Cards V4 do original
                </button>
              </div>
            </div>
          )}

          {optDoc && origPage && (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
                  <div className="text-xs text-slate-500">Correções (antes:)</div>
                  <div className="mt-1 text-xl font-bold text-slate-900">{optAudit.correcoes || 0}</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
                  <div className="text-xs text-slate-500">Pontos (conferir:)</div>
                  <div className="mt-1 text-xl font-bold text-slate-900">{optAudit.conferir || 0}</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
                  <div className="text-xs text-slate-500">Blocos REVISAR</div>
                  <div className="mt-1 text-xl font-bold text-slate-900">{optAudit.revisar || 0}</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
                  <div className="text-xs text-slate-500">Imagens protegidas</div>
                  <div className="mt-1 text-xl font-bold text-sky-700">{origPage.media.length}</div>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-2xs">
                <NotionDocPreview
                  doc={optDoc}
                  mediaPreview={mediaPreviewMap}
                  onRemoveBlock={(idx) => setOptDoc((prev) => (prev ? { ...prev, blocos: prev.blocos.filter((_, i) => i !== idx) } : prev))}
                />
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                {origPage.can_replace_original && (
                  <label className="mb-3 flex cursor-pointer items-center gap-2 text-xs text-slate-700">
                    <input type="checkbox" checked={confirmReplace} onChange={(e) => setConfirmReplace(e.target.checked)} />
                    Confirmo substituir o conteúdo original (snapshot salvo automaticamente antes de apagar).
                  </label>
                )}
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={busy || !origPage.can_replace_original || !confirmReplace}
                    onClick={async () => {
                      clearFeedback();
                      setBusy(true);
                      try {
                        const r = await api.notionReplace({
                          page_id: origPage.page_id,
                          doc: optDoc,
                          media_items: origPage.media,
                          unsupported_blocks: origPage.unsupported_blocks,
                          extra_images: extraImages,
                        });
                        setOkMsg(`Atualizada: ${r.appended} blocos · ${r.preserved_images} imagem(ns) preservada(s).`);
                      } catch (e) {
                        setError((e as Error).message);
                      } finally {
                        setBusy(false);
                      }
                    }}
                    className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-40"
                  >
                    Atualizar página original
                  </button>
                  <button
                    type="button"
                    disabled={busy || polishing}
                    onClick={() => handlePolishDoc("optimize")}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2 text-xs font-semibold text-indigo-900 hover:bg-indigo-100 disabled:opacity-50"
                  >
                    <Wand2 className="h-3.5 w-3.5 text-indigo-600" />
                    {polishing ? "Polindo..." : "Polir estética (2ª camada)"}
                  </button>
                  {optUndo && (
                    <button
                      type="button"
                      onClick={() => {
                        setOptDoc(optUndo);
                        setOptUndo(null);
                      }}
                      className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700"
                    >
                      Desfazer polimento
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busy || polishing}
                    onClick={() => publishNew(optDoc)}
                    className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Publicar como nova cópia
                  </button>
                  <button
                    type="button"
                    onClick={() => onSendToAnki(docToMarkdown(optDoc), optDoc.titulo)}
                    className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Gerar Cards V4
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {sub === "material" && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="mb-3">
              <label className="mb-1 block text-xs font-semibold text-slate-700">Tema do resumo</label>
              <input
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm text-slate-900"
                value={matTema}
                onChange={(e) => setMatTema(e.target.value)}
                placeholder="Ex.: Hemorragia Subaracnoidea Aneurismática"
              />
            </div>
            <div className="mb-3">
              <label className="mb-1 block text-xs font-semibold text-slate-700">PDF / slides (opcional)</label>
              <input
                type="file"
                accept="application/pdf"
                className="w-full text-xs text-slate-600"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  setBusy(true);
                  try {
                    const r = await api.pdfChunks(f, 10000);
                    setMatChunks(r.chunks);
                    setMatSelected(r.chunks.slice(0, 2).map((c) => c.index));
                  } catch (err) {
                    setError((err as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              />
            </div>
            {matChunks.length > 0 ? (
              <div className="mb-3 max-h-40 space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                {matChunks.map((c) => (
                  <label key={c.index} className="flex cursor-pointer items-center gap-2 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={matSelected.includes(c.index)}
                      onChange={(e) => setMatSelected((prev) => (e.target.checked ? [...prev, c.index] : prev.filter((x) => x !== c.index)))}
                    />
                    {c.index + 1}. {c.title} ({c.chars} chars)
                  </label>
                ))}
              </div>
            ) : (
              <textarea
                rows={4}
                className="mb-3 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900"
                value={matText}
                onChange={(e) => setMatText(e.target.value)}
                placeholder="Ou cole um trecho de texto (opcional)"
              />
            )}
            <input
              className="mb-3 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-900"
              value={matInstr}
              onChange={(e) => setMatInstr(e.target.value)}
              placeholder="Foco específico (opcional)"
            />
            <button
              type="button"
              disabled={busy || !matTema.trim()}
              onClick={async () => {
                clearFeedback();
                setBusy(true);
                try {
                  const trecho = matChunks.length
                    ? matChunks.filter((c) => matSelected.includes(c.index)).map((c) => c.text).join("\n\n")
                    : matText;
                  const env = await api.notionFromMaterial({
                    tema: matTema,
                    material_trecho: trecho,
                    instrucao_usuario: matInstr,
                    mode: aiMode,
                    model_override: modelOverride,
                  });
                  setAvisos(env.avisos);
                  setMatDoc(env.dados.doc);
                  setOkMsg(`Resumo gerado via ${env.telemetria.model} (${env.telemetria.total_s}s).`);
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
              className="w-full rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {busy ? "Gerando resumo..." : "Gerar resumo completo"}
            </button>
          </div>

          {matDoc && (
            <div className="space-y-3">
              <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-2xs">
                <NotionDocPreview
                  doc={matDoc}
                  mediaPreview={mediaPreviewMap}
                  onRemoveBlock={(idx) => setMatDoc((prev) => (prev ? { ...prev, blocos: prev.blocos.filter((_, i) => i !== idx) } : prev))}
                />
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <input
                  className="mb-2.5 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
                  value={parentId}
                  onChange={(e) => setParentId(e.target.value)}
                  placeholder="Página-mãe no Notion (ID ou URL)"
                />
                <div className="flex flex-wrap gap-2">
                  <button type="button" disabled={busy} onClick={() => publishNew(matDoc)} className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white">
                    Publicar nova página
                  </button>
                  <button
                    type="button"
                    disabled={busy || polishing}
                    onClick={() => handlePolishDoc("material")}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2 text-xs font-semibold text-indigo-900 hover:bg-indigo-100 disabled:opacity-50"
                  >
                    <Wand2 className="h-3.5 w-3.5 text-indigo-600" />
                    {polishing ? "Polindo..." : "Polir estética (2ª camada)"}
                  </button>
                  {matUndo && (
                    <button
                      type="button"
                      onClick={() => {
                        setMatDoc(matUndo);
                        setMatUndo(null);
                      }}
                      className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700"
                    >
                      Desfazer polimento
                    </button>
                  )}
                  <button type="button" onClick={() => saveDraft(matDoc)} className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-medium text-slate-700">
                    Salvar rascunho
                  </button>
                  <button type="button" onClick={() => onSendToAnki(docToMarkdown(matDoc), matDoc.titulo)} className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-medium text-slate-700">
                    Gerar Cards V4
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
