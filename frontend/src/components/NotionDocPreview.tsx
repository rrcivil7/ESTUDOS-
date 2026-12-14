import { useEffect, useRef } from "react";
import { FileText, Image as ImageIcon, ListTree, Trash2 } from "lucide-react";
import type { NotionBlockSpec, NotionDoc } from "../lib/types";

const CALLOUT_STYLES: Record<string, string> = {
  red_background: "border-red-300 bg-red-50/85 text-red-950",
  yellow_background: "border-amber-200 bg-amber-50/90 text-amber-950",
  blue_background: "border-sky-200 bg-sky-50/85 text-sky-950",
  green_background: "border-emerald-200 bg-emerald-50/85 text-emerald-950",
  purple_background: "border-purple-200 bg-purple-50/85 text-purple-950",
  orange_background: "border-orange-200 bg-orange-50/85 text-orange-950",
  gray_background: "border-slate-200 bg-slate-50 text-slate-900",
};

function inlineHtml(text: string): string {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/`([^`]+)`/g, '<code class="rounded bg-slate-100 px-1 py-0.5 text-xs font-mono text-slate-800">$1</code>')
    .replace(/\*\*(.+?)\*\*/g, '<strong class="font-semibold text-slate-950">$1</strong>')
    .replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, "<em>$1</em>")
    .replace(/\n/g, "<br/>");
}

function renderItems(itens: NotionBlockSpec["itens"], ordered = false) {
  if (!itens || !itens.length) return null;
  const Tag = ordered ? "ol" : "ul";
  const cls = ordered ? "my-1.5 list-decimal space-y-1 pl-5 text-sm text-slate-700" : "my-1.5 list-disc space-y-1 pl-5 text-sm text-slate-700";
  return (
    <Tag className={cls}>
      {itens.map((it, idx) =>
        typeof it === "string" ? (
          <li key={idx} className="leading-relaxed" dangerouslySetInnerHTML={{ __html: inlineHtml(it) }} />
        ) : (
          <li key={idx} className="leading-relaxed">
            <span dangerouslySetInnerHTML={{ __html: inlineHtml(it.texto) }} />
            {it.subitens && it.subitens.length > 0 && renderItems(it.subitens, false)}
          </li>
        )
      )}
    </Tag>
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
        <div className="flex items-center gap-1.5 rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-3 py-2 text-xs text-slate-500">
          <ListTree className="h-3.5 w-3.5 text-slate-400" />
          <span>Sumário automático (preenchido conforme os títulos surgirem)</span>
        </div>
      );
    }
    return (
      <details open className="mb-3 rounded-xl border border-slate-200 bg-slate-50/80 px-3.5 py-2.5">
        <summary className="flex cursor-pointer items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-600">
          <ListTree className="h-3.5 w-3.5 text-sky-600" />
          <span>Sumário automático</span>
        </summary>
        <ul className="mt-2 space-y-1 pl-4 text-xs text-slate-700">
          {headings.map((h, i) => (
            <li key={i} style={{ marginLeft: h.lvl * 14 }} className="list-disc">
              {h.text}
            </li>
          ))}
        </ul>
      </details>
    );
  }
  if (bt === "h1" || bt === "heading_1") {
    return (
      <h2
        className="mt-5 mb-2 border-b border-slate-200 pb-1 text-lg font-bold tracking-tight text-slate-900"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "h2" || bt === "heading_2") {
    return (
      <h3
        className="mt-4 mb-1.5 text-base font-bold text-slate-900"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "h3" || bt === "heading_3") {
    return (
      <h4
        className="mt-3 mb-1 text-sm font-semibold text-slate-800"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "divider") return <hr className="my-3 border-slate-200" />;
  if (bt === "bullet" || bt === "bulleted_list_item") return renderItems(blk.itens || (txt ? [txt] : []), false);
  if (bt === "number" || bt === "numbered_list_item") return renderItems(blk.itens || (txt ? [txt] : []), true);
  if (bt === "quote") {
    return (
      <blockquote
        className="my-2 border-l-3 border-slate-300 pl-3 text-sm italic text-slate-600"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "table") {
    const rawRows = [...(blk.colunas ? [blk.colunas as string[]] : []), ...(blk.linhas || [])];
    if (!rawRows.length) return null;
    return (
      <div className="my-2.5 overflow-x-auto rounded-xl border border-slate-200">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="bg-slate-50 text-slate-700">
            <tr>
              {rawRows[0].map((c, i) => (
                <th
                  key={i}
                  className="border-b border-r border-slate-200 px-3 py-2 font-semibold last:border-r-0"
                  dangerouslySetInnerHTML={{ __html: inlineHtml(String(c)) }}
                />
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 bg-white text-slate-700">
            {rawRows.slice(1).map((r, ri) => (
              <tr key={ri} className="hover:bg-slate-50/70">
                {r.map((c, ci) => (
                  <td
                    key={ci}
                    className="border-r border-slate-200 px-3 py-2 align-top last:border-r-0"
                    dangerouslySetInnerHTML={{ __html: inlineHtml(String(c)) }}
                  />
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
      <div className="my-2.5 grid grid-cols-1 gap-3 md:grid-cols-2">
        {cols.map((col, i) => (
          <div key={i} className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5">
            {col.titulo && (
              <div className="mb-1.5 text-xs font-bold uppercase tracking-wider text-sky-800">{col.titulo}</div>
            )}
            {col.texto && (
              <p className="mb-1.5 text-sm text-slate-700" dangerouslySetInnerHTML={{ __html: inlineHtml(col.texto) }} />
            )}
            {renderItems(col.itens, false)}
            {(col.blocos || []).map((child, ci) => (
              <div key={ci}>{renderBlock(child, doc, mediaPreview)}</div>
            ))}
          </div>
        ))}
      </div>
    );
  }
  if (bt === "callout" || bt === "revisar") {
    const cls = CALLOUT_STYLES[blk.cor || (bt === "revisar" ? "yellow_background" : "gray_background")] || CALLOUT_STYLES.gray_background;
    const title = bt === "revisar" ? "REVISAR" : blk.titulo;
    const icon = blk.icone || (bt === "revisar" ? "⚠️" : "");
    return (
      <div className={`my-2.5 rounded-xl border px-4 py-3 text-sm ${cls}`}>
        {title && (
          <div className="mb-1 font-bold">
            {icon} <span dangerouslySetInnerHTML={{ __html: inlineHtml(title) }} />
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
      <details className="my-2 rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5">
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
        <figure className="my-3 text-center">
          <img src={src} alt={blk.caption || ref} className="mx-auto max-h-80 rounded-xl border border-slate-200" />
          {blk.caption && <figcaption className="mt-1 text-xs text-slate-500">{blk.caption}</figcaption>}
        </figure>
      );
    }
    return (
      <div className="my-2 inline-flex items-center gap-1.5 rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-1 text-xs font-medium text-sky-800">
        <ImageIcon className="h-3.5 w-3.5" />
        <span>Imagem preservada: [{ref}]</span>
      </div>
    );
  }
  if (!txt) return null;
  return <p className="my-1.5 text-sm leading-relaxed text-slate-700" dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />;
}

interface Props {
  doc: NotionDoc | null;
  touchedIndices?: number[];
  mediaPreview?: Record<string, string>;
  onRemoveBlock?: (index: number) => void;
}

export function NotionDocPreview({ doc, touchedIndices = [], mediaPreview = {}, onRemoveBlock }: Props) {
  const firstTouchedRef = useRef<HTMLDivElement | null>(null);
  const touchedKey = touchedIndices.join(",");

  useEffect(() => {
    if (touchedIndices.length > 0 && firstTouchedRef.current) {
      firstTouchedRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [touchedKey, doc?.blocos.length]);

  if (!doc || !doc.blocos?.length) {
    return (
      <div className="flex min-h-[340px] flex-col items-center justify-center text-center text-slate-400">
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
    <div>
      {doc.titulo && <h1 className="mb-4 text-2xl font-bold tracking-tight text-slate-900">{doc.titulo}</h1>}
      <div className="space-y-1">
        {doc.blocos.map((blk, idx) => {
          const isToc = ["toc", "table_of_contents"].includes(String(blk.tipo).toLowerCase());
          const isTouched = touchedSet.has(idx);
          return (
            <div
              key={idx}
              ref={idx === firstTouched ? firstTouchedRef : undefined}
              className={`group relative rounded-lg px-2 py-1 transition-colors ${
                isTouched ? "bg-sky-50/90 ring-1 ring-sky-200" : "hover:bg-slate-50/70"
              }`}
            >
              {onRemoveBlock && !isToc && (
                <button
                  type="button"
                  title="Remover bloco"
                  onClick={() => onRemoveBlock(idx)}
                  className="absolute top-1.5 right-1.5 rounded-md border border-slate-200 bg-white p-1 text-slate-400 opacity-0 shadow-2xs transition hover:border-red-200 hover:text-red-600 group-hover:opacity-100"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
              {renderBlock(blk, doc, mediaPreview)}
            </div>
          );
        })}
      </div>
    </div>
  );
}
