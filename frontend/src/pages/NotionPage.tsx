import { useRef, useState } from "react";
import { AvisosBanner } from "../components/AvisosBanner";
import { NotionDocPreview } from "../components/NotionDocPreview";
import { api } from "../lib/api";
import type { ExtraImageUpload, NotionBlockSpec, NotionDoc, NotionMediaItem } from "../lib/types";

type NotionSub = "live" | "optimize" | "material";
const MAX_IMG_BYTES = 5 * 1024 * 1024;

const STRUCTURE_PRESETS: Array<{ id: string; label: string; hint: string }> = [
  { id: "auto", label: "Auto (IA escolhe)", hint: "" },
  {
    id: "tabela",
    label: "Tabela",
    hint: "Organizar este tópico em uma tabela limpa com cabeçalho e critérios objetivos.",
  },
  {
    id: "colunas",
    label: "2 Colunas",
    hint: "Montar comparação lado a lado em 2 colunas (fundindo com o tópico relacionado se fizer sentido).",
  },
  {
    id: "callout",
    label: "Quadro / Alerta",
    hint: "Destacar como callout colorido com ícone, macete e subtópicos de prova.",
  },
  {
    id: "fluxo",
    label: "Fluxograma →",
    hint: "Estruturar como sequência fisiopatológica ou algoritmo de conduta com setas →.",
  },
  {
    id: "fundir",
    label: "Reorganizar seção",
    hint: "Usar replace_range para reorganizar e enriquecer a seção correspondente com estas novas informações.",
  },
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

  // Live (split-pane + rich composer)
  const [temaAula, setTemaAula] = useState("");
  const [topico, setTopico] = useState("");
  const [presetId, setPresetId] = useState("auto");
  const [targetHeadingIdx, setTargetHeadingIdx] = useState<string>("auto");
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
      if (chosen) {
        directives.push(`Posicionar ou reorganizar especificamente dentro da seção [${chosen.idx}] "${chosen.texto}".`);
      }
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
      if (env.telemetria.model) {
        setOkMsg(`Organizado via ${env.telemetria.model} (${env.telemetria.total_s}s).`);
      }
      requestAnimationFrame(() => topicoRef.current?.focus());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="row-between" style={{ marginBottom: 10 }}>
        <h2 style={{ margin: 0 }}>Notion Studio</h2>
        <div className="subtabs" style={{ marginBottom: 0 }}>
          {(
            [
              ["live", "Ao vivo (lado a lado)"],
              ["optimize", "Editar / Otimizar"],
              ["material", "Novo (Tema / PDF)"],
            ] as Array<[NotionSub, string]>
          ).map(([id, label]) => (
            <button key={id} type="button" className={`btn btn-sm ${sub === id ? "active" : ""}`} onClick={() => changeSub(id)}>
              {label}
            </button>
          ))}
        </div>
      </div>

      <AvisosBanner avisos={avisos} onDismiss={() => setAvisos([])} />
      {error && <div className="banner-err">{error}</div>}
      {okMsg && <div className="banner-ok">{okMsg}</div>}

      {sub === "live" && (
        <div className="split-pane">
          <div className="split-left">
            <div className="card">
              <div className="field">
                <label className="label">Tema da aula</label>
                <input className="input" value={temaAula} onChange={(e) => setTemaAula(e.target.value)} placeholder="Ex.: GO 1 - Ciclo Menstrual e Anticoncepção" />
              </div>

              <div className="field">
                <label className="label">Formato sugerido para este bloco</label>
                <div className="row" style={{ gap: 5 }}>
                  {STRUCTURE_PRESETS.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      className={`btn btn-sm ${presetId === p.id ? "active" : ""}`}
                      onClick={() => setPresetId(p.id)}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>

              {liveHeadings.length > 0 && (
                <div className="field">
                  <label className="label">Onde encaixar</label>
                  <select className="select select-compact" style={{ width: "100%" }} value={targetHeadingIdx} onChange={(e) => setTargetHeadingIdx(e.target.value)}>
                    <option value="auto">Automático (IA decide o melhor lugar ou funde seções)</option>
                    {liveHeadings.map((h) => (
                      <option key={h.idx} value={String(h.idx)}>
                        Na seção: {h.texto}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="field">
                <div className="row-between" style={{ marginBottom: 4 }}>
                  <label className="label" style={{ marginBottom: 0 }}>Anotação / tópico (Ctrl + Enter envia)</label>
                  <div className="row" style={{ gap: 4 }}>
                    <button type="button" className="btn btn-sm" title="Negrito" onClick={() => applyEditorSnippet("**", "**", "termo")}><b>B</b></button>
                    <button type="button" className="btn btn-sm" title="Título de seção" onClick={() => applyEditorSnippet("\n## ", "\n", "Seção")}>H2</button>
                    <button type="button" className="btn btn-sm" title="Tópico" onClick={() => applyEditorSnippet("\n- ", "", "item")}>• Lista</button>
                    <button type="button" className="btn btn-sm" title="Seta causal" onClick={() => applyEditorSnippet(" → ")}>→</button>
                    <button type="button" className="btn btn-sm" title="Maior ou igual" onClick={() => applyEditorSnippet(" ≥ ")}>≥</button>
                    <button type="button" className="btn btn-sm" title="Menor ou igual" onClick={() => applyEditorSnippet(" ≤ ")}>≤</button>
                    <button type="button" className="btn btn-sm" title="Destacar contraindicação/pegadinha" onClick={() => applyEditorSnippet("\n[ALERTA]: ", "", "Contraindicação")}>⚠️</button>
                  </div>
                </div>
                <textarea
                  ref={topicoRef}
                  className="textarea"
                  style={{ minHeight: 190 }}
                  value={topico}
                  onChange={(e) => setTopico(e.target.value)}
                  onKeyDown={(e) => {
                    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                      e.preventDefault();
                      handleAddLiveTopic();
                    }
                  }}
                  placeholder="Escreva suas notas livres, tópicos, comparações ou pegadinhas. A IA decide onde posicionar e como estruturar."
                />
              </div>

              <div className="field">
                <input
                  className="input"
                  value={extraInstr}
                  onChange={(e) => setExtraInstr(e.target.value)}
                  placeholder="Instrução livre opcional (ex.: juntar com o método anterior numa tabela)"
                />
              </div>

              <button type="button" className="btn btn-primary btn-block" disabled={busy || !topico.trim()} onClick={handleAddLiveTopic}>
                {busy ? "Organizando no resumo..." : "Adicionar e organizar tópico"}
              </button>
              <div className="row" style={{ marginTop: 8 }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  style={{ flex: 1 }}
                  disabled={!undoStack.length}
                  onClick={() => {
                    const prev = undoStack[undoStack.length - 1];
                    setUndoStack((s) => s.slice(0, -1));
                    setLiveDoc(prev);
                    setLiveTouched([]);
                  }}
                >
                  Desfazer ({undoStack.length})
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  style={{ flex: 1 }}
                  onClick={() => {
                    setLiveDoc(null);
                    setUndoStack([]);
                    setLiveTouched([]);
                    setAvisos([]);
                    setTargetHeadingIdx("auto");
                  }}
                >
                  Novo resumo
                </button>
              </div>
            </div>

            {liveDoc && (
              <div className="card">
                <div className="field">
                  <label className="label">Página-mãe no Notion (ID ou URL)</label>
                  <input className="input" value={parentId} onChange={(e) => setParentId(e.target.value)} placeholder="Deixe vazio para usar o padrão do servidor" />
                </div>
                <button type="button" className="btn btn-primary btn-block" disabled={busy} onClick={() => publishNew(liveDoc)}>
                  Publicar nova página no Notion
                </button>
                <div className="row" style={{ marginTop: 8 }}>
                  <button type="button" className="btn btn-sm" style={{ flex: 1 }} onClick={() => saveDraft(liveDoc)}>Salvar rascunho</button>
                  <button type="button" className="btn btn-sm" style={{ flex: 1 }} onClick={() => onSendToAnki(docToMarkdown(liveDoc), liveDoc.titulo || temaAula)}>
                    Gerar Cards V4
                  </button>
                </div>
                <details style={{ marginTop: 10 }}>
                  <summary className="muted" style={{ cursor: "pointer" }}>Anexar imagem (até 5 MiB)</summary>
                  <input className="input" style={{ marginTop: 6 }} value={imgCaption} onChange={(e) => setImgCaption(e.target.value)} placeholder="Legenda (opcional)" />
                  <input className="input" style={{ marginTop: 6 }} type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => attachImage(e.target.files?.[0] || null, setLiveDoc)} />
                </details>
              </div>
            )}

            <details className="card">
              <summary className="muted" style={{ cursor: "pointer" }}>Carregar rascunho salvo na nuvem</summary>
              <button
                type="button"
                className="btn btn-sm"
                style={{ marginTop: 8 }}
                onClick={async () => {
                  try {
                    const r = await api.notionDrafts();
                    setDrafts(r.drafts);
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
              >
                Atualizar lista
              </button>
              {drafts.map((d, i) => (
                <div key={i} className="row-between" style={{ marginTop: 6, fontSize: 13 }}>
                  <span>{d.titulo} <span className="muted">({d.atualizado_em})</span></span>
                  <button type="button" className="btn btn-sm" onClick={() => { setLiveDoc(d.doc); setTemaAula(d.titulo); setLiveTouched([]); }}>Abrir</button>
                </div>
              ))}
            </details>
          </div>

          <div className="split-right">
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
        <div>
          <div className="card">
            <div className="row field">
              <input className="input" style={{ flex: 1 }} value={searchQ} onChange={(e) => setSearchQ(e.target.value)} placeholder="Buscar página no Notion..." />
              <button
                type="button"
                className="btn"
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
              >
                Buscar
              </button>
            </div>
            {pages.length > 0 && (
              <select className="select field" value={pageInput} onChange={(e) => setPageInput(e.target.value)}>
                {pages.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title} ({p.last_edited_time.slice(0, 10)})
                  </option>
                ))}
              </select>
            )}
            <div className="row">
              <input className="input" style={{ flex: 1 }} value={pageInput} onChange={(e) => setPageInput(e.target.value)} placeholder="Ou cole URL / ID da página" />
              <button
                type="button"
                className="btn btn-primary"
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
                      setAvisos([`Blocos não suportados detectados (${data.unsupported_blocks.map((b) => b.type).join(", ")}). A substituição direta ficará bloqueada; publique como cópia nova.`]);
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
              >
                Carregar página
              </button>
            </div>
          </div>

          {origPage && (
            <div className="card">
              <details className="field">
                <summary className="muted" style={{ cursor: "pointer" }}>
                  Original: {origPage.title} ({origPage.markdown.length} chars · {origPage.media.length} img)
                </summary>
                <div className="code-box" style={{ marginTop: 8 }}>{origPage.markdown.slice(0, 6000)}</div>
              </details>
              <div className="field">
                <input className="input" value={optInstr} onChange={(e) => setOptInstr(e.target.value)} placeholder="O que melhorar? (opcional)" />
              </div>
              <div className="row">
                <button
                  type="button"
                  className="btn btn-primary"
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
                >
                  {busy ? "Auditando e otimizando..." : "Otimizar no molde didático"}
                </button>
                <button type="button" className="btn" onClick={() => onSendToAnki(origPage.markdown, origPage.title)}>
                  Gerar Cards V4 do original
                </button>
              </div>
            </div>
          )}

          {optDoc && origPage && (
            <div>
              <div className="grid-4 field">
                <div className="metric"><div className="metric-label">Correções (antes:)</div><div className="metric-value">{optAudit.correcoes || 0}</div></div>
                <div className="metric"><div className="metric-label">Pontos (conferir:)</div><div className="metric-value">{optAudit.conferir || 0}</div></div>
                <div className="metric"><div className="metric-label">Blocos REVISAR</div><div className="metric-value">{optAudit.revisar || 0}</div></div>
                <div className="metric"><div className="metric-label">Imagens protegidas</div><div className="metric-value">{origPage.media.length}</div></div>
              </div>
              <div className="card">
                <NotionDocPreview
                  doc={optDoc}
                  mediaPreview={mediaPreviewMap}
                  onRemoveBlock={(idx) => setOptDoc((prev) => (prev ? { ...prev, blocos: prev.blocos.filter((_, i) => i !== idx) } : prev))}
                />
              </div>
              <div className="card">
                {origPage.can_replace_original && (
                  <label className="row field" style={{ cursor: "pointer", fontSize: 13 }}>
                    <input type="checkbox" checked={confirmReplace} onChange={(e) => setConfirmReplace(e.target.checked)} />
                    Confirmo substituir o conteúdo original (snapshot salvo automaticamente antes de apagar).
                  </label>
                )}
                <div className="row">
                  <button
                    type="button"
                    className="btn btn-primary"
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
                  >
                    Atualizar página original
                  </button>
                  <button type="button" className="btn" disabled={busy} onClick={() => publishNew(optDoc)}>Publicar como nova cópia</button>
                  <button type="button" className="btn" onClick={() => onSendToAnki(docToMarkdown(optDoc), optDoc.titulo)}>Gerar Cards V4</button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {sub === "material" && (
        <div>
          <div className="card">
            <div className="field">
              <label className="label">Tema do resumo</label>
              <input className="input" value={matTema} onChange={(e) => setMatTema(e.target.value)} placeholder="Ex.: Hemorragia Subaracnoidea Aneurismática" />
            </div>
            <div className="field">
              <label className="label">PDF / slides (opcional)</label>
              <input
                className="input"
                type="file"
                accept="application/pdf"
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
              <div className="field" style={{ maxHeight: 160, overflowY: "auto" }}>
                {matChunks.map((c) => (
                  <label key={c.index} className="row" style={{ marginBottom: 4, fontSize: 13, cursor: "pointer" }}>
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
              <div className="field">
                <textarea className="textarea" value={matText} onChange={(e) => setMatText(e.target.value)} placeholder="Ou cole um trecho de texto (opcional)" />
              </div>
            )}
            <div className="field">
              <input className="input" value={matInstr} onChange={(e) => setMatInstr(e.target.value)} placeholder="Foco específico (opcional)" />
            </div>
            <button
              type="button"
              className="btn btn-primary btn-block"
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
            >
              {busy ? "Gerando resumo..." : "Gerar resumo completo"}
            </button>
          </div>

          {matDoc && (
            <div>
              <div className="card">
                <NotionDocPreview
                  doc={matDoc}
                  mediaPreview={mediaPreviewMap}
                  onRemoveBlock={(idx) => setMatDoc((prev) => (prev ? { ...prev, blocos: prev.blocos.filter((_, i) => i !== idx) } : prev))}
                />
              </div>
              <div className="card">
                <div className="field">
                  <input className="input" value={parentId} onChange={(e) => setParentId(e.target.value)} placeholder="Página-mãe no Notion (ID ou URL)" />
                </div>
                <div className="row">
                  <button type="button" className="btn btn-primary" disabled={busy} onClick={() => publishNew(matDoc)}>Publicar nova página</button>
                  <button type="button" className="btn" onClick={() => saveDraft(matDoc)}>Salvar rascunho</button>
                  <button type="button" className="btn" onClick={() => onSendToAnki(docToMarkdown(matDoc), matDoc.titulo)}>Gerar Cards V4</button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
