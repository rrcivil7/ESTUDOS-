import { useEffect, useRef, useState } from "react";
import { FileText, Image as ImageIcon, ListTree, Trash2 } from "lucide-react";
import type { NotionBlockSpec, NotionDoc } from "../lib/types";

// Paleta pastel oficial do Notion (fiel ao quadro "Contraindicações ao trombolítico" do PDF CAR 3)
const CALLOUT_STYLES: Record<string, string> = {
  red_background: "bg-[#FDEBEC] border-[#F6D0D2] text-slate-900",
  yellow_background: "bg-[#FBF3DB] border-[#F2E2B1] text-slate-900",
  blue_background: "bg-[#E7F3F8] border-[#CBE3EE] text-slate-900",
  green_background: "bg-[#EDF3EC] border-[#D3E3D1] text-slate-900",
  purple_background: "bg-[#F4F0F7] border-[#E2D8EA] text-slate-900",
  orange_background: "bg-[#FAEBDD] border-[#F1D5B8] text-slate-900",
  gray_background: "bg-[#F1F1EF] border-[#E3E2DF] text-slate-900",
};

const COLUMN_COLOR_MAP: Record<string, { card: string; header: string }> = {
  green: {
    card: "bg-[#F3F8F2] border-[#D3E3D1]",
    header: "text-[#1E6B3A] border-[#D3E3D1]",
  },
  red: {
    card: "bg-[#FDF3F4] border-[#F4D0D2]",
    header: "text-[#A6262F] border-[#F4D0D2]",
  },
  gray: {
    card: "bg-[#F6F6F5] border-[#E2E2DF]",
    header: "text-slate-700 border-[#E2E2DF]",
  },
  blue: {
    card: "bg-[#F1F7FA] border-[#CCE2EC]",
    header: "text-[#0F5C8C] border-[#CCE2EC]",
  },
  purple: {
    card: "bg-[#F7F4FA] border-[#E1D7EB]",
    header: "text-[#5B3587] border-[#E1D7EB]",
  },
  yellow: {
    card: "bg-[#FCF7E8] border-[#EFE0B4]",
    header: "text-[#8A5A00] border-[#EFE0B4]",
  },
  orange: {
    card: "bg-[#FCF3EA] border-[#F0D6BC]",
    header: "text-[#9A4B0F] border-[#F0D6BC]",
  },
};

const FALLBACK_COL_ORDER = ["blue", "purple", "gray"];

function resolveColumnTheme(cor: string | undefined, idx: number) {
  const key = String(cor || "").toLowerCase().replace(/_background$/, "").trim();
  if (key && COLUMN_COLOR_MAP[key]) return COLUMN_COLOR_MAP[key];
  return COLUMN_COLOR_MAP[FALLBACK_COL_ORDER[idx % FALLBACK_COL_ORDER.length]];
}

function inlineHtml(text: string): string {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/`([^`]+)`/g, '<code class="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-mono text-slate-800">$1</code>')
    .replace(/\*\*(.+?)\*\*/g, '<strong class="font-bold text-slate-950">$1</strong>')
    .replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, '<em class="italic text-slate-700">$1</em>')
    .replace(/\((conferir:[^)]+)\)/gi, '<span class="rounded bg-amber-100/90 px-1 py-0.5 text-[0.86em] font-normal text-amber-950">($1)</span>')
    .replace(/\((antes:[^)]+)\)/gi, '<span class="text-[0.86em] font-normal text-slate-500">($1)</span>')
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
    <ul className="space-y-1 text-[13px] leading-snug">
      {parts.map((p, idx) => (
        <li key={idx} className="flex items-start gap-1.5">
          <span className="mt-0.5 text-[10px] text-slate-500">•</span>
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
      <ol className="my-1.5 list-decimal space-y-1.5 pl-6 text-[14.5px] leading-relaxed text-slate-900">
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
    <ul
      className={
        depth === 0
          ? "my-1.5 space-y-1.5 pl-2 text-[14.5px] leading-relaxed text-slate-900"
          : "mt-1.5 space-y-1 pl-5 text-[14px] leading-relaxed text-slate-800"
      }
    >
      {itens.map((it, idx) => {
        const marker = depth === 0 ? "•" : "◦";
        const markerCls = depth === 0 ? "font-bold text-slate-900" : "text-slate-600";
        if (typeof it === "string") {
          return (
            <li key={idx} className="flex items-start gap-2.5">
              <span className={`select-none ${markerCls}`}>{marker}</span>
              <span className="flex-1" dangerouslySetInnerHTML={{ __html: inlineHtml(it) }} />
            </li>
          );
        }
        return (
          <li key={idx} className="flex items-start gap-2.5">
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
        <div className="mb-5 flex items-center gap-2 rounded-lg border border-dashed border-slate-200 bg-[#F7F7F5] px-3.5 py-2 text-xs text-slate-500">
          <ListTree className="h-3.5 w-3.5 text-slate-400" />
          <span>Sumário automático (preenchido conforme os títulos surgirem)</span>
        </div>
      );
    }
    return (
      <details open className="mb-6 rounded-lg bg-[#F7F7F5] px-4 py-3">
        <summary className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-slate-500">
          <ListTree className="h-3.5 w-3.5" />
          <span>Sumário</span>
        </summary>
        <ul className="mt-2 space-y-1 text-[13px]">
          {headings.map((h, i) => (
            <li
              key={i}
              style={{ paddingLeft: `${h.lvl * 18}px` }}
              className={
                h.lvl === 0
                  ? "font-semibold text-slate-900"
                  : h.lvl === 1
                    ? "text-slate-700"
                    : "text-slate-500"
              }
            >
              <span className="underline decoration-slate-300 underline-offset-2">{h.text}</span>
            </li>
          ))}
        </ul>
      </details>
    );
  }

  if (bt === "h1" || bt === "heading_1") {
    return (
      <h2
        className="mt-8 mb-2.5 border-b border-slate-300 pb-1.5 text-[21px] font-extrabold tracking-tight text-slate-950"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }

  if (bt === "h2" || bt === "heading_2") {
    return (
      <h3
        className="mt-5 mb-2 text-[17px] font-bold text-[#0F5C8C]"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }

  if (bt === "h3" || bt === "heading_3") {
    return (
      <h4
        className="mt-3.5 mb-1 text-[14.5px] font-bold text-slate-800"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }

  if (bt === "divider") return <hr className="my-5 border-slate-200" />;
  if (bt === "bullet" || bt === "bulleted_list_item") return renderItems(blk.itens || (txt ? [txt] : []), false);
  if (bt === "number" || bt === "numbered_list_item") return renderItems(blk.itens || (txt ? [txt] : []), true);

  if (bt === "quote") {
    return (
      <blockquote
        className="my-2.5 border-l-[3px] border-slate-900 pl-3.5 text-[14.5px] text-slate-800"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }

  if (bt === "table") {
    const rawRows = [...(blk.colunas ? [blk.colunas as string[]] : []), ...(blk.linhas || [])];
    if (!rawRows.length) return null;
    return (
      <div className="my-3.5 overflow-x-auto rounded-lg border border-slate-200">
        <table className="w-full border-collapse text-left text-[13px]">
          <thead>
            <tr className="bg-[#F1F1EF] text-slate-900">
              {rawRows[0].map((c, i) => (
                <th
                  key={i}
                  className="border-b border-r border-slate-200 px-3 py-2 font-bold last:border-r-0"
                  dangerouslySetInnerHTML={{ __html: inlineHtml(String(c)) }}
                />
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 bg-white text-slate-800">
            {rawRows.slice(1).map((r, ri) => (
              <tr key={ri}>
                {r.map((c, ci) => (
                  <td
                    key={ci}
                    className={`border-r border-slate-200 px-3 py-2 align-top last:border-r-0 ${
                      ci === 0 ? "bg-[#FAFAF9] font-semibold text-slate-950" : ""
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
      <div className="my-3.5 grid grid-cols-1 gap-3 md:grid-cols-2">
        {cols.map((col, i) => {
          const theme = resolveColumnTheme(col.cor, i);
          return (
            <div key={i} className={`rounded-lg border p-3.5 ${theme.card}`}>
              {col.titulo && (
                <div className={`mb-2 border-b pb-1 text-[13.5px] font-bold ${theme.header}`}>
                  {col.titulo}
                </div>
              )}
              {col.texto && (
                <p className="mb-1.5 text-[14px] leading-relaxed text-slate-800" dangerouslySetInnerHTML={{ __html: inlineHtml(col.texto) }} />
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
    const cls =
      CALLOUT_STYLES[blk.cor || (bt === "revisar" ? "yellow_background" : "gray_background")] ||
      CALLOUT_STYLES.gray_background;
    const title = bt === "revisar" ? "REVISAR" : blk.titulo;
    const icon = blk.icone || (bt === "revisar" ? "⚠️" : "📌");
    return (
      <div className={`my-3.5 flex items-start gap-3 rounded-lg border px-4 py-3.5 text-[14.5px] ${cls}`}>
        {icon && <span className="mt-0.5 shrink-0 text-lg leading-none select-none">{icon}</span>}
        <div className="min-w-0 flex-1">
          {title && (
            <div className="mb-1 font-bold text-slate-950" dangerouslySetInnerHTML={{ __html: inlineHtml(title) }} />
          )}
          {txt && <div className="leading-relaxed text-slate-900" dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />}
          {renderItems(blk.itens, false)}
        </div>
      </div>
    );
  }

  if (bt === "toggle") {
    return (
      <details className="my-2 rounded-lg bg-[#F7F7F5] px-4 py-2.5">
        <summary className="cursor-pointer text-[14.5px] font-semibold text-slate-900">{txt || "Detalhes"}</summary>
        <div className="mt-2 pl-2">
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
          <img src={src} alt={blk.caption || ref} className="mx-auto max-h-80 rounded-lg border border-slate-200" />
          {blk.caption && <figcaption className="mt-1.5 text-xs text-slate-500">{blk.caption}</figcaption>}
        </figure>
      );
    }
    return (
      <div className="my-2.5 inline-flex items-center gap-1.5 rounded-lg bg-[#E7F3F8] px-3 py-1.5 text-xs font-medium text-[#0F5C8C]">
        <ImageIcon className="h-3.5 w-3.5" />
        <span>Imagem preservada: [{ref}]</span>
      </div>
    );
  }

  if (!txt) return null;
  return <p className="my-1.5 text-[14.5px] leading-relaxed text-slate-900" dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />;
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
    const timer = window.setTimeout(() => setFlashActive(false), 2000);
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
    <article className="mx-auto max-w-[780px] text-slate-900">
      {doc.titulo && (
        <h1 className="mb-5 text-[28px] leading-tight font-extrabold tracking-tight text-slate-950">{doc.titulo}</h1>
      )}
      <div>
        {doc.blocos.map((blk, idx) => {
          const isToc = ["toc", "table_of_contents"].includes(String(blk.tipo).toLowerCase());
          const isTouched = flashActive && touchedSet.has(idx);
          return (
            <div
              key={idx}
              ref={idx === firstTouched ? firstTouchedRef : undefined}
              className={`group relative rounded-md transition-colors duration-500 ${
                isTouched ? "bg-sky-50/70" : ""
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
