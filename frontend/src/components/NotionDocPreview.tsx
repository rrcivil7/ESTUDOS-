import { useEffect, useRef, useState } from "react";
import { ArrowRight, ChevronRight, FileText, Image as ImageIcon, ListTree, Trash2 } from "lucide-react";
import type { NotionBlockSpec, NotionDoc } from "../lib/types";

const CALLOUT_LIGHT: Record<string, string> = {
  red_background: "bg-[#FEF2F2] border border-[#FECACA] border-l-4 border-l-[#DC2626] text-slate-900",
  yellow_background: "bg-[#FFFBEB] border border-[#FDE68A] border-l-4 border-l-[#D97706] text-slate-900",
  blue_background: "bg-[#EFF6FF] border border-[#BFDBFE] border-l-4 border-l-[#0284C7] text-slate-900",
  green_background: "bg-[#ECFDF5] border border-[#A7F3D0] border-l-4 border-l-[#059669] text-slate-900",
  purple_background: "bg-[#F5F3FF] border border-[#DDD6FE] border-l-4 border-l-[#7C3AED] text-slate-900",
  orange_background: "bg-[#FFF7ED] border border-[#FED7AA] border-l-4 border-l-[#EA580C] text-slate-900",
  gray_background: "bg-[#F8FAFC] border border-[#E2E8F0] border-l-4 border-l-[#64748B] text-slate-900",
};

const CALLOUT_DARK: Record<string, string> = {
  red_background: "bg-red-950/35 border border-red-900/50 border-l-4 border-l-red-500 text-slate-100",
  yellow_background: "bg-amber-950/35 border border-amber-900/50 border-l-4 border-l-amber-400 text-slate-100",
  blue_background: "bg-sky-950/40 border border-sky-900/60 border-l-4 border-l-sky-400 text-slate-100",
  green_background: "bg-emerald-950/35 border border-emerald-900/50 border-l-4 border-l-emerald-400 text-slate-100",
  purple_background: "bg-violet-950/35 border border-violet-900/50 border-l-4 border-l-violet-400 text-slate-100",
  orange_background: "bg-orange-950/35 border border-orange-900/50 border-l-4 border-l-orange-400 text-slate-100",
  gray_background: "bg-slate-900/80 border border-slate-800 border-l-4 border-l-slate-500 text-slate-100",
};

const COLUMN_LIGHT: Record<string, { card: string; header: string }> = {
  green: { card: "bg-[#F3F8F2] border-[#D3E3D1]", header: "text-[#1E6B3A] border-[#D3E3D1]" },
  red: { card: "bg-[#FDF3F4] border-[#F4D0D2]", header: "text-[#A6262F] border-[#F4D0D2]" },
  gray: { card: "bg-[#F6F6F5] border-[#E2E2DF]", header: "text-slate-700 border-[#E2E2DF]" },
  blue: { card: "bg-[#F1F7FA] border-[#CCE2EC]", header: "text-[#0F5C8C] border-[#CCE2EC]" },
  purple: { card: "bg-[#F7F4FA] border-[#E1D7EB]", header: "text-[#5B3587] border-[#E1D7EB]" },
  yellow: { card: "bg-[#FCF7E8] border-[#EFE0B4]", header: "text-[#8A5A00] border-[#EFE0B4]" },
  orange: { card: "bg-[#FCF3EA] border-[#F0D6BC]", header: "text-[#9A4B0F] border-[#F0D6BC]" },
};

const COLUMN_DARK: Record<string, { card: string; header: string }> = {
  green: { card: "bg-emerald-950/30 border-emerald-900/50", header: "text-emerald-300 border-emerald-900/60" },
  red: { card: "bg-red-950/30 border-red-900/50", header: "text-red-300 border-red-900/60" },
  gray: { card: "bg-slate-900/70 border-slate-800", header: "text-slate-300 border-slate-800" },
  blue: { card: "bg-sky-950/35 border-sky-900/50", header: "text-sky-300 border-sky-900/60" },
  purple: { card: "bg-violet-950/35 border-violet-900/50", header: "text-violet-300 border-violet-900/60" },
  yellow: { card: "bg-amber-950/30 border-amber-900/50", header: "text-amber-300 border-amber-900/60" },
  orange: { card: "bg-orange-950/30 border-orange-900/50", header: "text-orange-300 border-orange-900/60" },
};

const FALLBACK_COL_ORDER = ["blue", "purple", "gray"];

function resolveColumnTheme(cor: string | undefined, idx: number, dark: boolean) {
  const key = String(cor || "").toLowerCase().replace(/_background$/, "").trim();
  const map = dark ? COLUMN_DARK : COLUMN_LIGHT;
  if (key && map[key]) return map[key];
  return map[FALLBACK_COL_ORDER[idx % FALLBACK_COL_ORDER.length]];
}

function inlineHtml(text: string, dark: boolean): string {
  const codeCls = dark
    ? "rounded-md bg-slate-800 px-1.5 py-0.5 text-[0.86em] font-mono text-sky-300 border border-slate-700/70"
    : "rounded-md bg-slate-100 px-1.5 py-0.5 text-[0.86em] font-mono text-sky-900 border border-slate-200/80";
  const boldCls = dark ? "font-bold text-white" : "font-bold text-slate-950";
  const emCls = dark ? "italic text-slate-300" : "italic text-slate-700";
  const confCls = dark
    ? "rounded bg-amber-900/60 px-1 py-0.5 text-[0.85em] font-normal text-amber-200"
    : "rounded bg-amber-100/90 px-1 py-0.5 text-[0.85em] font-normal text-amber-950";
  const antesCls = dark ? "text-[0.85em] font-normal text-slate-400" : "text-[0.85em] font-normal text-slate-500";

  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/`([^`]+)`/g, `<code class="${codeCls}">$1</code>`)
    .replace(/\*\*(.+?)\*\*/g, `<strong class="${boldCls}">$1</strong>`)
    .replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, `<em class="${emCls}">$1</em>`)
    .replace(/\((conferir:[^)]+)\)/gi, `<span class="${confCls}">($1)</span>`)
    .replace(/\((antes:[^)]+)\)/gi, `<span class="${antesCls}">($1)</span>`)
    .replace(/\n/g, "<br/>");
}

function renderCellContent(raw: string, dark: boolean) {
  const parts = String(raw || "")
    .split(/\r?\n|\s*•\s*/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (parts.length <= 1) {
    return <span dangerouslySetInnerHTML={{ __html: inlineHtml(parts[0] || "", dark) }} />;
  }
  return (
    <ul className="space-y-1 text-[13.5px] leading-snug">
      {parts.map((p, idx) => (
        <li key={idx} className="flex items-start gap-1.5">
          <span className={`mt-0.5 text-[10px] ${dark ? "text-slate-400" : "text-slate-500"}`}>•</span>
          <span dangerouslySetInnerHTML={{ __html: inlineHtml(p, dark) }} />
        </li>
      ))}
    </ul>
  );
}

function renderItems(itens: NotionBlockSpec["itens"], ordered = false, depth = 0, dark = false) {
  if (!itens || !itens.length) return null;
  if (ordered) {
    return (
      <ol className={`my-2 list-decimal space-y-1.5 pl-6 text-[15px] leading-[1.68] ${dark ? "text-slate-200" : "text-slate-800"}`}>
        {itens.map((it, idx) =>
          typeof it === "string" ? (
            <li key={idx} dangerouslySetInnerHTML={{ __html: inlineHtml(it, dark) }} />
          ) : (
            <li key={idx}>
              <span dangerouslySetInnerHTML={{ __html: inlineHtml(it.texto, dark) }} />
              {it.subitens && it.subitens.length > 0 && renderItems(it.subitens, false, depth + 1, dark)}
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
          ? `my-2 space-y-1.5 pl-1.5 text-[15px] leading-[1.68] ${dark ? "text-slate-200" : "text-slate-800"}`
          : `mt-1.5 space-y-1 pl-4 text-[14px] leading-relaxed ${dark ? "text-slate-300" : "text-slate-700"}`
      }
    >
      {itens.map((it, idx) => {
        const marker = depth === 0 ? "•" : "◦";
        const markerCls = depth === 0
          ? dark
            ? "font-bold text-sky-400"
            : "font-bold text-slate-900"
          : dark
          ? "text-slate-500"
          : "text-slate-500";
        if (typeof it === "string") {
          return (
            <li key={idx} className="flex items-start gap-2.5">
              <span className={`select-none ${markerCls}`}>{marker}</span>
              <span className="flex-1" dangerouslySetInnerHTML={{ __html: inlineHtml(it, dark) }} />
            </li>
          );
        }
        return (
          <li key={idx} className="flex items-start gap-2.5">
            <span className={`select-none ${markerCls}`}>{marker}</span>
            <div className="flex-1">
              <span dangerouslySetInnerHTML={{ __html: inlineHtml(it.texto, dark) }} />
              {it.subitens && it.subitens.length > 0 && renderItems(it.subitens, false, depth + 1, dark)}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function renderBlock(blk: NotionBlockSpec, doc: NotionDoc, mediaPreview: Record<string, string>, dark: boolean) {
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
        <div
          className={`mb-6 flex items-center gap-2 rounded-xl border border-dashed px-3.5 py-2.5 text-xs ${
            dark ? "border-slate-800 bg-slate-900/60 text-slate-400" : "border-slate-200 bg-[#F7F7F5] text-slate-500"
          }`}
        >
          <ListTree className="h-3.5 w-3.5 opacity-70" />
          <span>Sumário automático (preenchido conforme os títulos surgirem)</span>
        </div>
      );
    }
    return (
      <details
        open
        className={`mb-6 rounded-xl border px-4 py-3 ${
          dark ? "border-slate-800 bg-slate-900/60" : "border-slate-200/80 bg-[#F8FAFC]"
        }`}
      >
        <summary className={`flex cursor-pointer items-center gap-2 text-xs font-semibold uppercase tracking-wider ${dark ? "text-slate-400" : "text-slate-500"}`}>
          <ListTree className="h-3.5 w-3.5" />
          <span>Sumário</span>
        </summary>
        <ul className="mt-2.5 space-y-1 text-[13px]">
          {headings.map((h, i) => (
            <li
              key={i}
              style={{ paddingLeft: `${h.lvl * 16}px` }}
              className={
                h.lvl === 0
                  ? dark
                    ? "font-semibold text-slate-100"
                    : "font-semibold text-slate-900"
                  : h.lvl === 1
                  ? dark
                    ? "text-slate-300"
                    : "text-slate-700"
                  : dark
                  ? "text-slate-400"
                  : "text-slate-500"
              }
            >
              <span className={`underline underline-offset-2 ${dark ? "decoration-slate-700" : "decoration-slate-300"}`}>
                {h.text}
              </span>
            </li>
          ))}
        </ul>
      </details>
    );
  }

  if (bt === "h1" || bt === "heading_1") {
    return (
      <h2
        className={`mt-9 mb-3 border-b pb-2 text-[22px] font-extrabold tracking-tight ${
          dark ? "border-slate-800 text-white" : "border-slate-200 text-slate-950"
        }`}
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt, dark) }}
      />
    );
  }
  if (bt === "h2" || bt === "heading_2") {
    return (
      <h3
        className={`mt-6 mb-2 text-[17.5px] font-bold tracking-tight ${dark ? "text-sky-400" : "text-[#0F5C8C]"}`}
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt, dark) }}
      />
    );
  }
  if (bt === "h3" || bt === "heading_3") {
    return (
      <h4
        className={`mt-4 mb-1.5 text-[15px] font-bold ${dark ? "text-slate-200" : "text-slate-800"}`}
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt, dark) }}
      />
    );
  }
  if (bt === "divider") return <hr className={`my-6 ${dark ? "border-slate-800" : "border-slate-200"}`} />;
  if (bt === "bullet" || bt === "bulleted_list_item") return renderItems(blk.itens || (txt ? [txt] : []), false, 0, dark);
  if (bt === "number" || bt === "numbered_list_item") return renderItems(blk.itens || (txt ? [txt] : []), true, 0, dark);
  if (bt === "quote") {
    return (
      <blockquote
        className={`my-3 border-l-[3px] pl-4 text-[15px] leading-[1.68] ${
          dark ? "border-sky-500 text-slate-300" : "border-slate-900 text-slate-700"
        }`}
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt, dark) }}
      />
    );
  }
  if (bt === "table") {
    const rawRows = [...(blk.colunas ? [blk.colunas as string[]] : []), ...(blk.linhas || [])];
    if (!rawRows.length) return null;
    return (
      <div className={`my-4 overflow-x-auto rounded-xl border ${dark ? "border-slate-800" : "border-slate-200/90"}`}>
        <table className="w-full border-collapse text-left text-[13.5px]">
          <thead>
            <tr className={dark ? "bg-slate-900/90 text-slate-200" : "bg-slate-50/90 text-slate-700"}>
              {rawRows[0].map((c, i) => (
                <th
                  key={i}
                  className={`border-b border-r px-3.5 py-2.5 text-xs font-semibold uppercase tracking-wide last:border-r-0 ${
                    dark ? "border-slate-800" : "border-slate-200"
                  }`}
                  dangerouslySetInnerHTML={{ __html: inlineHtml(String(c), dark) }}
                />
              ))}
            </tr>
          </thead>
          <tbody className={`divide-y ${dark ? "divide-slate-800 bg-slate-950/60 text-slate-200" : "divide-slate-200 bg-white text-slate-800"}`}>
            {rawRows.slice(1).map((r, ri) => (
              <tr key={ri} className={dark ? "hover:bg-slate-900/40" : "hover:bg-slate-50/60"}>
                {r.map((c, ci) => (
                  <td
                    key={ci}
                    className={`border-r px-3.5 py-2.5 align-top last:border-r-0 ${dark ? "border-slate-800" : "border-slate-200"} ${
                      ci === 0
                        ? dark
                          ? "bg-slate-900/40 font-semibold text-white"
                          : "bg-slate-50/50 font-semibold text-slate-950"
                        : ""
                    }`}
                  >
                    {renderCellContent(String(c), dark)}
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
      <div className="my-4 grid grid-cols-1 gap-3.5 md:grid-cols-2">
        {cols.map((col, i) => {
          const theme = resolveColumnTheme(col.cor, i, dark);
          return (
            <div key={i} className={`rounded-xl border p-4 ${theme.card}`}>
              {col.titulo && (
                <div className={`mb-2.5 border-b pb-1.5 text-[13.5px] font-bold ${theme.header}`}>{col.titulo}</div>
              )}
              {col.texto && (
                <p
                  className={`mb-1.5 text-[14.5px] leading-relaxed ${dark ? "text-slate-200" : "text-slate-800"}`}
                  dangerouslySetInnerHTML={{ __html: inlineHtml(col.texto, dark) }}
                />
              )}
              {renderItems(col.itens, false, 0, dark)}
              {(col.blocos || []).map((child, ci) => (
                <div key={ci}>{renderBlock(child, doc, mediaPreview, dark)}</div>
              ))}
            </div>
          );
        })}
      </div>
    );
  }
  if (bt === "fluxograma" || bt === "flow") {
    const etapas =
      Array.isArray(blk.etapas) && blk.etapas.length
        ? blk.etapas.map((e) => String(e).trim()).filter(Boolean)
        : txt
        ? txt.split(/\s*(?:→|->)\s*/).filter(Boolean)
        : [];
    if (!etapas.length) return null;
    return (
      <div
        className={`my-4 rounded-xl border border-l-4 px-4 py-3.5 ${
          dark
            ? "border-orange-900/50 border-l-orange-400 bg-orange-950/25 text-slate-100"
            : "border-orange-200/80 border-l-orange-500 bg-orange-50/70 text-slate-900"
        }`}
      >
        {blk.titulo && (
          <div className={`mb-2 text-xs font-bold uppercase tracking-wider ${dark ? "text-orange-300" : "text-orange-800"}`}>
            🧭 {blk.titulo}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-1.5">
          {etapas.map((et, idx) => (
            <div key={idx} className="flex items-center gap-1.5">
              <span
                className={`rounded-lg border px-2.5 py-1 text-[13px] font-semibold ${
                  dark
                    ? "border-orange-800/70 bg-slate-900/80 text-orange-100"
                    : "border-orange-200 bg-white text-slate-900 shadow-2xs"
                }`}
                dangerouslySetInnerHTML={{ __html: inlineHtml(et, dark) }}
              />
              {idx < etapas.length - 1 && (
                <ArrowRight className={`h-3.5 w-3.5 shrink-0 ${dark ? "text-orange-400" : "text-orange-600"}`} />
              )}
            </div>
          ))}
        </div>
      </div>
    );
  }
  if (bt === "callout" || bt === "revisar") {
    const palette = dark ? CALLOUT_DARK : CALLOUT_LIGHT;
    const cls =
      palette[blk.cor || (bt === "revisar" ? "yellow_background" : "gray_background")] ||
      palette.gray_background;
    const title = bt === "revisar" ? "REVISAR" : blk.titulo;
    const icon = blk.icone || (bt === "revisar" ? "⚠️" : "📌");
    return (
      <div className={`my-4 flex items-start gap-3 rounded-xl px-4 py-3.5 text-[14.5px] ${cls}`}>
        {icon && <span className="mt-0.5 shrink-0 text-lg leading-none select-none">{icon}</span>}
        <div className="min-w-0 flex-1">
          {title && (
            <div
              className={`mb-1 font-bold ${dark ? "text-white" : "text-slate-950"}`}
              dangerouslySetInnerHTML={{ __html: inlineHtml(title, dark) }}
            />
          )}
          {txt && (
            <div
              className={`leading-relaxed ${dark ? "text-slate-200" : "text-slate-800"}`}
              dangerouslySetInnerHTML={{ __html: inlineHtml(txt, dark) }}
            />
          )}
          {renderItems(blk.itens, false, 0, dark)}
          {(blk.filhos || []).map((f, fi) => (
            <div key={fi}>{renderBlock(f, doc, mediaPreview, dark)}</div>
          ))}
        </div>
      </div>
    );
  }
  if (bt === "toggle") {
    return (
      <details
        className={`my-3 rounded-xl border px-4 py-3 ${
          dark ? "border-slate-800 bg-slate-900/50 text-slate-200" : "border-slate-200/80 bg-[#F8FAFC] text-slate-900"
        }`}
      >
        <summary className="flex cursor-pointer items-center gap-1.5 text-[14.5px] font-semibold">
          <ChevronRight className={`h-4 w-4 shrink-0 ${dark ? "text-sky-400" : "text-slate-500"}`} />
          <span dangerouslySetInnerHTML={{ __html: inlineHtml(txt || "Detalhes", dark) }} />
        </summary>
        <div className={`mt-2.5 border-l pl-3.5 ${dark ? "border-slate-800" : "border-slate-200"}`}>
          {renderItems(blk.itens, false, 0, dark)}
          {(blk.filhos || []).map((f, i) => (
            <div key={i}>{renderBlock(f, doc, mediaPreview, dark)}</div>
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
          <img
            src={src}
            alt={blk.caption || ref}
            className={`mx-auto max-h-80 rounded-xl border ${dark ? "border-slate-800" : "border-slate-200"}`}
          />
          {blk.caption && <figcaption className={`mt-1.5 text-xs ${dark ? "text-slate-400" : "text-slate-500"}`}>{blk.caption}</figcaption>}
        </figure>
      );
    }
    return (
      <div
        className={`my-3 inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
          dark ? "bg-sky-950/60 text-sky-300" : "bg-[#E7F3F8] text-[#0F5C8C]"
        }`}
      >
        <ImageIcon className="h-3.5 w-3.5" />
        <span>Imagem preservada: [{ref}]</span>
      </div>
    );
  }
  if (!txt) return null;
  return (
    <p
      className={`my-2 text-[15px] leading-[1.7] ${dark ? "text-slate-200" : "text-slate-800"}`}
      dangerouslySetInnerHTML={{ __html: inlineHtml(txt, dark) }}
    />
  );
}

interface Props {
  doc: NotionDoc | null;
  dark?: boolean;
  touchedIndices?: number[];
  mediaPreview?: Record<string, string>;
  onRemoveBlock?: (index: number) => void;
}

export function NotionDocPreview({ doc, dark = false, touchedIndices = [], mediaPreview = {}, onRemoveBlock }: Props) {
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
        <FileText className={`mb-2 h-8 w-8 ${dark ? "text-slate-700" : "text-slate-300"}`} />
        <p className={`text-sm font-medium ${dark ? "text-slate-300" : "text-slate-500"}`}>Resumo em tempo real</p>
        <p className="mt-1 max-w-xs text-xs text-slate-400">
          Escreva no editor ao lado (ou digite <code>/</code> para inserir tabela, 2 colunas, alerta ou fluxograma) e aperte Ctrl + Enter.
        </p>
      </div>
    );
  }

  const touchedSet = new Set(touchedIndices);
  const firstTouched = touchedIndices.length ? Math.min(...touchedIndices) : -1;

  return (
    <article className={`mx-auto max-w-3xl ${dark ? "text-slate-100" : "text-slate-900"}`}>
      {doc.titulo && (
        <h1 className={`mb-5 text-[28px] leading-tight font-extrabold tracking-tight ${dark ? "text-white" : "text-slate-950"}`}>
          {doc.titulo}
        </h1>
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
                isTouched ? (dark ? "bg-sky-950/50" : "bg-sky-50/70") : ""
              }`}
            >
              {onRemoveBlock && !isToc && (
                <button
                  type="button"
                  title="Remover bloco"
                  onClick={() => onRemoveBlock(idx)}
                  className={`absolute top-1 right-1 z-10 rounded-md border p-1 opacity-0 shadow-2xs transition hover:border-red-300 hover:text-red-500 group-hover:opacity-100 ${
                    dark ? "border-slate-700 bg-slate-900/95 text-slate-400" : "border-slate-200 bg-white/95 text-slate-400"
                  }`}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
              {renderBlock(blk, doc, mediaPreview, dark)}
            </div>
          );
        })}
      </div>
    </article>
  );
}
