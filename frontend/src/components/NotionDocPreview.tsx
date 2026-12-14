import { useEffect, useRef, useState } from "react";
import { FileText, Image as ImageIcon, ListTree, Trash2 } from "lucide-react";
import type { NotionBlockSpec, NotionDoc } from "../lib/types";

const CALLOUT_STYLES: Record<string, { box: string; title: string }> = {
  red_background: {
    box: "border-red-200 border-l-4 border-l-red-600 bg-red-50/75 text-red-950",
    title: "text-red-800",
  },
  yellow_background: {
    box: "border-amber-200 border-l-4 border-l-amber-500 bg-amber-50/80 text-amber-950",
    title: "text-amber-900",
  },
  blue_background: {
    box: "border-sky-200 border-l-4 border-l-sky-600 bg-sky-50/75 text-sky-950",
    title: "text-sky-900",
  },
  green_background: {
    box: "border-emerald-200 border-l-4 border-l-emerald-600 bg-emerald-50/75 text-emerald-950",
    title: "text-emerald-900",
  },
  purple_background: {
    box: "border-purple-200 border-l-4 border-l-purple-600 bg-purple-50/75 text-purple-950",
    title: "text-purple-900",
  },
  orange_background: {
    box: "border-orange-200 border-l-4 border-l-orange-500 bg-orange-50/75 text-orange-950",
    title: "text-orange-900",
  },
  gray_background: {
    box: "border-slate-200 border-l-4 border-l-slate-500 bg-slate-50 text-slate-900",
    title: "text-slate-800",
  },
};

const COLUMN_THEMES = [
  {
    card: "border-slate-200 border-t-[3px] border-t-sky-600 bg-sky-50/35",
    header: "text-sky-800 border-b border-sky-200/70",
    bullet: "text-sky-600",
  },
  {
    card: "border-slate-200 border-t-[3px] border-t-indigo-600 bg-indigo-50/35",
    header: "text-indigo-800 border-b border-indigo-200/70",
    bullet: "text-indigo-600",
  },
  {
    card: "border-slate-200 border-t-[3px] border-t-teal-600 bg-teal-50/35",
    header: "text-teal-800 border-b border-teal-200/70",
    bullet: "text-teal-600",
  },
];

function inlineHtml(text: string): string {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/`([^`]+)`/g, '<code class="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-mono text-slate-800">$1</code>')
    .replace(/\*\*(.+?)\*\*/g, '<strong class="font-semibold text-slate-950">$1</strong>')
    .replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, '<em class="italic text-slate-700">$1</em>')
    .replace(/\n/g, "<br/>");
}

function renderCellContent(raw: string) {
  const parts = String(raw || "")
    .split(/\r?\n|\s*•\s*/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (parts.length <= 1) {
    return <span dangerouslySetInnerHTML={{ __html: inlineHtml(parts[0] || "") }} />;
  }
  return (
    <ul className="space-y-1 text-xs leading-relaxed">
      {parts.map((p, idx) => (
        <li key={idx} className="flex items-start gap-1.5">
          <span className="mt-0.5 text-[10px] font-bold text-sky-600">▸</span>
          <span dangerouslySetInnerHTML={{ __html: inlineHtml(p) }} />
        </li>
      ))}
    </ul>
  );
}

function renderItems(itens: NotionBlockSpec["itens"], ordered = false, depth = 0) {
  if (!itens || !itens.length) return null;
  if (ordered) {
    return (
      <ol className="my-1.5 list-decimal space-y-1.5 pl-6 text-sm leading-relaxed text-slate-800">
        {itens.map((it, idx) =>
          typeof it === "string" ? (
            <li key={idx} dangerouslySetInnerHTML={{ __html: inlineHtml(it) }} />
          ) : (
            <li key={idx}>
              <span dangerouslySetInnerHTML={{ __html: inlineHtml(it.texto) }} />
              {it.subitens && it.subitens.length > 0 && renderItems(it.subitens, false, depth + 1)}
            </li>
          )
        )}
      </ol>
    );
  }

  return (
    <ul className={depth === 0 ? "my-1.5 space-y-1.5 pl-2 text-sm leading-relaxed text-slate-800" : "mt-1 space-y-1 pl-4 text-[13.5px] leading-relaxed text-slate-700"}>
      {itens.map((it, idx) => {
        const marker = depth === 0 ? "•" : "◦";
        const markerCls = depth === 0 ? "text-sky-600 font-bold" : "text-slate-400";
        if (typeof it === "string") {
          return (
            <li key={idx} className="flex items-start gap-2">
              <span className={`select-none ${markerCls}`}>{marker}</span>
              <span className="flex-1" dangerouslySetInnerHTML={{ __html: inlineHtml(it) }} />
            </li>
          );
        }
        return (
          <li key={idx} className="flex items-start gap-2">
            <span className={`select-none ${markerCls}`}>{marker}</span>
            <div className="flex-1">
              <span dangerouslySetInnerHTML={{ __html: inlineHtml(it.texto) }} />
              {it.subitens && it.subitens.length > 0 && renderItems(it.subitens, false, depth + 1)}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function renderBlock(blk: NotionBlockSpec, doc: NotionDoc, mediaPreview: Record<string, string>) {
  const bt = String(blk.tipo || "paragraph").toLowerCase();
  const txt = String(blk.texto || "").trim();

  if (bt === "toc" || bt === "table_of_contents") {
    const headings = (doc.blocos || [])
      .filter((b) => ["h1", "heading_1", "h2", "heading_2", "h3", "heading_3"].includes(String(b.tipo).toLowerCase()) && b.texto)
      .map((b) => ({
        lvl: String(b.tipo).includes("1") ? 0 : String(b.tipo).includes("2") ? 1 : 2,
        text: String(b.texto),
      }));
    if (!headings.length) {
      return (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-3 py-2 text-xs text-slate-500">
          <ListTree className="h-3.5 w-3.5 text-sky-600" />
          <span>Sumário automático (será preenchido conforme os títulos surgirem)</span>
        </div>
      );
    }
    return (
      <details open className="mb-6 rounded-xl border border-slate-200/90 bg-slate-50/70 px-4 py-3">
        <summary className="flex cursor-pointer items-center gap-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">
          <ListTree className="h-3.5 w-3.5 text-sky-600" />
          <span>Sumário do resumo</span>
        </summary>
        <ul className="mt-2.5 space-y-1 text-xs">
          {headings.map((h, i) => (
            <li
              key={i}
              style={{ paddingLeft: `${h.lvl * 16}px` }}
              className={
                h.lvl === 0
                  ? "font-semibold text-slate-900"
                  : h.lvl === 1
                    ? "text-sky-800"
                    : "text-slate-600"
              }
            >
              {h.lvl === 0 ? "▪ " : h.lvl === 1 ? "▸ " : "· "}
              {h.text}
            </li>
          ))}
        </ul>
      </details>
    );
  }

  if (bt === "h1" || bt === "heading_1") {
    return (
      <div className="mt-7 mb-2.5 border-b-2 border-slate-200 pb-1.5">
        <h2
          className="border-l-4 border-sky-600 pl-3 text-[19px] font-extrabold tracking-tight text-slate-900"
          dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
        />
      </div>
    );
  }

  if (bt === "h2" || bt === "heading_2") {
    return (
      <h3
        className="mt-5 mb-2 border-b border-slate-100 pb-1 text-[16px] font-bold text-sky-800"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }

  if (bt === "h3" || bt === "heading_3") {
    return (
      <h4 className="mt-3.5 mb-1 flex items-center gap-1.5 pl-1 text-[14.5px] font-bold text-teal-800">
        <span className="text-xs text-teal-600">▸</span>
        <span dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />
      </h4>
    );
  }

  if (bt === "divider") return <hr className="my-5 border-slate-200" />;
  if (bt === "bullet" || bt === "bulleted_list_item") return renderItems(blk.itens || (txt ? [txt] : []), false);
  if (bt === "number" || bt === "numbered_list_item") return renderItems(blk.itens || (txt ? [txt] : []), true);

  if (bt === "quote") {
    return (
      <blockquote
        className="my-2.5 border-l-3 border-slate-300 bg-slate-50/60 py-1.5 pl-3.5 text-sm italic text-slate-700"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }

  if (bt === "table") {
    const rawRows = [...(blk.colunas ? [blk.colunas as string[]] : []), ...(blk.linhas || [])];
    if (!rawRows.length) return null;
    return (
      <div className="my-3.5 overflow-x-auto rounded-xl border border-slate-200 shadow-2xs">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="bg-sky-50 text-sky-950">
              {rawRows[0].map((c, i) => (
                <th
                  key={i}
                  className="border-b-2 border-r border-sky-200/80 px-3.5 py-2.5 font-bold uppercase tracking-wide last:border-r-0"
                  dangerouslySetInnerHTML={{ __html: inlineHtml(String(c)) }}
                />
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 bg-white text-slate-800">
            {rawRows.slice(1).map((r, ri) => (
              <tr key={ri} className={ri % 2 === 1 ? "bg-slate-50/50" : "bg-white"}>
                {r.map((c, ci) => (
                  <td
                    key={ci}
                    className={`border-r border-slate-200 px-3.5 py-2.5 align-top last:border-r-0 ${
                      ci === 0 ? "bg-slate-50/70 font-semibold text-slate-900" : ""
                    }`}
                  >
                    {renderCellContent(String(c))}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (bt === "columns" || bt === "column_list") {
    const cols = (blk.colunas || []) as NotionBlockSpec[];
    if (!cols.length) return null;
    return (
      <div className="my-3.5 grid grid-cols-1 gap-3.5 md:grid-cols-2">
        {cols.map((col, i) => {
          const theme = COLUMN_THEMES[i % COLUMN_THEMES.length];
          return (
            <div key={i} className={`rounded-xl border p-4 shadow-2xs ${theme.card}`}>
              {col.titulo && (
                <div className={`mb-2 pb-1.5 text-xs font-extrabold uppercase tracking-wider ${theme.header}`}>
                  {col.titulo}
                </div>
              )}
              {col.texto && (
                <p className="mb-2 text-sm leading-relaxed text-slate-800" dangerouslySetInnerHTML={{ __html: inlineHtml(col.texto) }} />
              )}
              {renderItems(col.itens, false)}
              {(col.blocos || []).map((child, ci) => (
                <div key={ci}>{renderBlock(child, doc, mediaPreview)}</div>
              ))}
            </div>
          );
        })}
      </div>
    );
  }

  if (bt === "callout" || bt === "revisar") {
    const st = CALLOUT_STYLES[blk.cor || (bt === "revisar" ? "yellow_background" : "gray_background")] || CALLOUT_STYLES.gray_background;
    const title = bt === "revisar" ? "REVISAR" : blk.titulo;
    const icon = blk.icone || (bt === "revisar" ? "⚠️" : "");
    return (
      <div className={`my-3.5 rounded-xl border px-4 py-3 text-sm shadow-2xs ${st.box}`}>
        {title && (
          <div className={`mb-1 flex items-center gap-1.5 text-xs font-extrabold uppercase tracking-wide ${st.title}`}>
            {icon && <span>{icon}</span>}
            <span dangerouslySetInnerHTML={{ __html: inlineHtml(title) }} />
          </div>
        )}
        {txt && (
          <div className="leading-relaxed">
            {!title && icon ? `${icon} ` : ""}
            <span dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />
          </div>
        )}
        {renderItems(blk.itens, false)}
      </div>
    );
  }

  if (bt === "toggle") {
    return (
      <details className="my-2.5 rounded-xl border border-slate-200 bg-slate-50/70 px-4 py-2.5">
        <summary className="cursor-pointer text-sm font-semibold text-slate-800">{txt || "Detalhes"}</summary>
        <div className="mt-2">
          {(blk.filhos || []).map((f, i) => (
            <div key={i}>{renderBlock(f, doc, mediaPreview)}</div>
          ))}
        </div>
      </details>
    );
  }

  if (bt === "image_anchor") {
    const ref = String(blk.ref || "").toUpperCase();
    const src = mediaPreview[ref];
    if (src) {
      return (
        <figure className="my-4 text-center">
          <img src={src} alt={blk.caption || ref} className="mx-auto max-h-80 rounded-xl border border-slate-200 shadow-2xs" />
          {blk.caption && <figcaption className="mt-1.5 text-xs text-slate-500">{blk.caption}</figcaption>}
        </figure>
      );
    }
    return (
      <div className="my-2.5 inline-flex items-center gap-1.5 rounded-lg border border-sky-200 bg-sky-50 px-3 py-1.5 text-xs font-medium text-sky-800">
        <ImageIcon className="h-3.5 w-3.5" />
        <span>Imagem preservada: [{ref}]</span>
      </div>
    );
  }

  if (!txt) return null;
  return <p className="my-1.5 text-sm leading-relaxed text-slate-800" dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />;
}

interface Props {
  doc: NotionDoc | null;
  touchedIndices?: number[];
  mediaPreview?: Record<string, string>;
  onRemoveBlock?: (index: number) => void;
}

export function NotionDocPreview({ doc, touchedIndices = [], mediaPreview = {}, onRemoveBlock }: Props) {
  const firstTouchedRef = useRef<HTMLDivElement | null>(null);
  const [flashActive, setFlashActive] = useState(false);
  const touchedKey = touchedIndices.join(",");

  useEffect(() => {
    if (!touchedIndices.length) {
      setFlashActive(false);
      return;
    }
    setFlashActive(true);
    if (firstTouchedRef.current) {
      firstTouchedRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
    const timer = window.setTimeout(() => setFlashActive(false), 2200);
    return () => window.clearTimeout(timer);
  }, [touchedKey, doc?.blocos.length]);

  if (!doc || !doc.blocos?.length) {
    return (
      <div className="flex min-h-[360px] flex-col items-center justify-center text-center text-slate-400">
        <FileText className="mb-2 h-8 w-8 text-slate-300" />
        <p className="text-sm font-medium text-slate-500">Resumo em tempo real</p>
        <p className="mt-1 max-w-xs text-xs text-slate-400">
          Escreva o tema da aula e envie o primeiro tópico ao lado para montar a estrutura automaticamente.
        </p>
      </div>
    );
  }

  const touchedSet = new Set(touchedIndices);
  const firstTouched = touchedIndices.length ? Math.min(...touchedIndices) : -1;

  return (
    <article className="mx-auto max-w-3xl">
      {doc.titulo && (
        <header className="mb-5 border-b border-slate-200 pb-3">
          <div className="mb-1 text-[11px] font-bold uppercase tracking-widest text-sky-700">Resumo Estruturado</div>
          <h1 className="text-2xl font-extrabold tracking-tight text-slate-950">{doc.titulo}</h1>
        </header>
      )}
      <div>
        {doc.blocos.map((blk, idx) => {
          const isToc = ["toc", "table_of_contents"].includes(String(blk.tipo).toLowerCase());
          const isTouched = flashActive && touchedSet.has(idx);
          return (
            <div
              key={idx}
              ref={idx === firstTouched ? firstTouchedRef : undefined}
              className={`group relative rounded-lg transition-colors duration-500 ${
                isTouched ? "border-l-2 border-sky-500 bg-sky-50/45 pl-2" : ""
              }`}
            >
              {onRemoveBlock && !isToc && (
                <button
                  type="button"
                  title="Remover bloco"
                  onClick={() => onRemoveBlock(idx)}
                  className="absolute top-1 right-1 z-10 rounded-md border border-slate-200 bg-white/95 p-1 text-slate-400 opacity-0 shadow-2xs transition hover:border-red-200 hover:text-red-600 group-hover:opacity-100"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
              {renderBlock(blk, doc, mediaPreview)}
            </div>
          );
        })}
      </div>
    </article>
  );
}
