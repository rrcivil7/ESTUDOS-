import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowRight, ChevronRight, FileText, Image as ImageIcon, ListTree, Trash2 } from "lucide-react";
import type { NotionBlockSpec, NotionDoc } from "../lib/types";

const CALLOUT_CLASSES: Record<string, string> = {
  red_background:
    "bg-[#FEF2F2] border border-[#FECACA] border-l-4 border-l-[#DC2626] text-slate-900 dark:bg-rose-950/55 dark:border-rose-400/40 dark:border-l-rose-400 dark:text-rose-100",
  yellow_background:
    "bg-[#FFFBEB] border border-[#FDE68A] border-l-4 border-l-[#D97706] text-slate-900 dark:bg-amber-950/50 dark:border-amber-400/40 dark:border-l-amber-400 dark:text-amber-100",
  blue_background:
    "bg-[#EFF6FF] border border-[#BFDBFE] border-l-4 border-l-[#0284C7] text-slate-900 dark:bg-blue-950/55 dark:border-blue-400/40 dark:border-l-blue-400 dark:text-blue-100",
  green_background:
    "bg-[#ECFDF5] border border-[#A7F3D0] border-l-4 border-l-[#059669] text-slate-900 dark:bg-emerald-950/50 dark:border-emerald-400/40 dark:border-l-emerald-400 dark:text-emerald-100",
  purple_background:
    "bg-[#F5F3FF] border border-[#DDD6FE] border-l-4 border-l-[#7C3AED] text-slate-900 dark:bg-violet-950/45 dark:border-violet-400/40 dark:border-l-violet-400 dark:text-violet-100",
  orange_background:
    "bg-[#FFF7ED] border border-[#FED7AA] border-l-4 border-l-[#EA580C] text-slate-900 dark:bg-orange-950/45 dark:border-orange-400/40 dark:border-l-orange-400 dark:text-orange-100",
  gray_background:
    "bg-[#F8FAFC] border border-[#E2E8F0] border-l-4 border-l-[#64748B] text-slate-900 dark:bg-[#1F2630] dark:border-slate-500/40 dark:border-l-slate-400 dark:text-[#F0F6FC]",
};

const COLUMN_THEMES: Record<string, { card: string; header: string }> = {
  green: {
    card: "bg-[#F3F8F2] border-[#D3E3D1] dark:bg-emerald-950/40 dark:border-emerald-500/30",
    header: "text-[#1E6B3A] border-[#D3E3D1] dark:text-emerald-200 dark:border-emerald-500/35",
  },
  red: {
    card: "bg-[#FDF3F4] border-[#F4D0D2] dark:bg-rose-950/45 dark:border-rose-500/30",
    header: "text-[#A6262F] border-[#F4D0D2] dark:text-rose-200 dark:border-rose-500/35",
  },
  gray: {
    card: "bg-[#F6F6F5] border-[#E2E2DF] dark:bg-[#1F2630] dark:border-[rgba(240,246,252,0.12)]",
    header: "text-slate-700 border-[#E2E2DF] dark:text-[#F0F6FC] dark:border-[rgba(240,246,252,0.12)]",
  },
  blue: {
    card: "bg-[#F1F7FA] border-[#CCE2EC] dark:bg-blue-950/45 dark:border-blue-500/30",
    header: "text-[#0F5C8C] border-[#CCE2EC] dark:text-blue-200 dark:border-blue-500/35",
  },
  purple: {
    card: "bg-[#F7F4FA] border-[#E1D7EB] dark:bg-violet-950/45 dark:border-violet-500/30",
    header: "text-[#5B3587] border-[#E1D7EB] dark:text-violet-200 dark:border-violet-500/35",
  },
  yellow: {
    card: "bg-[#FCF7E8] border-[#EFE0B4] dark:bg-amber-950/40 dark:border-amber-500/30",
    header: "text-[#8A5A00] border-[#EFE0B4] dark:text-amber-200 dark:border-amber-500/35",
  },
  orange: {
    card: "bg-[#FCF3EA] border-[#F0D6BC] dark:bg-orange-950/40 dark:border-orange-500/30",
    header: "text-[#9A4B0F] border-[#F0D6BC] dark:text-orange-200 dark:border-orange-500/35",
  },
};

const FALLBACK_COL_ORDER = ["blue", "purple", "gray"];

function resolveColumnTheme(cor: string | undefined, idx: number) {
  const key = String(cor || "").toLowerCase().replace(/_background$/, "").trim();
  if (key && COLUMN_THEMES[key]) return COLUMN_THEMES[key];
  return COLUMN_THEMES[FALLBACK_COL_ORDER[idx % FALLBACK_COL_ORDER.length]];
}

const SUP_MAP: Record<string, string> = {
  "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴",
  "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹",
  "+": "⁺", "-": "⁻", m: "ᵐ",
};
const SUB_MAP: Record<string, string> = {
  "0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄",
  "5": "₅", "6": "₆", "7": "₇", "8": "₈", "9": "₉",
  "+": "₊", "-": "₋",
};

function convertLatexInner(raw: string): string {
  let s = raw;
  for (let i = 0; i < 3; i += 1) {
    const next = s
      .replace(/\\d?frac\{([^{}]+)\}\{([^{}]+)\}/g, "$1/$2")
      .replace(/\\(?:text|mathrm|mathbf|textbf|textit|operatorname|mathit)\{([^{}]*)\}/g, "$1");
    if (next === s) break;
    s = next;
  }
  s = s
    .replace(/\\left\s*([(\[{|])/g, "$1")
    .replace(/\\right\s*([)\]}|])/g, "$1")
    .replace(/\\rightarrow|\\to\b|\\Rightarrow/g, " → ")
    .replace(/\\leftarrow|\\Leftarrow/g, " ← ")
    .replace(/\\leftrightarrow|\\Leftrightarrow/g, " ↔ ")
    .replace(/\\uparrow/g, "↑")
    .replace(/\\downarrow/g, "↓")
    .replace(/\\updownarrow/g, "↕")
    .replace(/\\geq|\\ge\b/g, " ≥ ")
    .replace(/\\leq|\\le\b/g, " ≤ ")
    .replace(/\\neq|\\ne\b/g, " ≠ ")
    .replace(/\\approx\b/g, " ≈ ")
    .replace(/\\sim\b/g, "~")
    .replace(/\\pm\b/g, " ± ")
    .replace(/\\times\b/g, " × ")
    .replace(/\\cdot\b/g, "·")
    .replace(/\\infty\b/g, "∞")
    .replace(/\\degree\b|\^\{\\circ\}|\^\\circ/g, "°")
    .replace(/\\alpha\b/g, "α")
    .replace(/\\beta\b/g, "β")
    .replace(/\\gamma\b/g, "γ")
    .replace(/\\delta\b/g, "δ")
    .replace(/\\Delta\b/g, "Δ")
    .replace(/\\mu\b/g, "μ")
    .replace(/\\kappa\b/g, "κ")
    .replace(/\\lambda\b/g, "λ")
    .replace(/\\sigma\b/g, "σ")
    .replace(/\\%/g, "%")
    .replace(/\\[,;:]|\\q?quad\b/g, " ")
    .replace(/~(?!\d)/g, " ");
  s = s.replace(/\^\{([^{}]+)\}|\^([0-9+\-m])/g, (_m, g1, g2) => {
    const val = String(g1 ?? g2 ?? "");
    return [...val].every((c) => c in SUP_MAP) ? [...val].map((c) => SUP_MAP[c]).join("") : val;
  });
  s = s.replace(/_\{([^{}]+)\}|_([0-9+\-])/g, (_m, g1, g2) => {
    const val = String(g1 ?? g2 ?? "");
    return [...val].every((c) => c in SUB_MAP) ? [...val].map((c) => SUB_MAP[c]).join("") : val;
  });
  return s
    .replace(/[{}]/g, "")
    .replace(/\s*([<>])\s*/g, " $1 ")
    .replace(/(?<=\w)\s*\+\s*(?=\w)/g, " + ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function stripInlineLatexPreview(text: string): string {
  let out = String(text || "");
  if (out.includes("\\(") || out.includes("\\[")) {
    out = out.replace(/\\\((.+?)\\\)|\\\[(.+?)\\\]/gs, (_m, g1, g2) => convertLatexInner(g1 || g2 || ""));
  }
  if (!out.includes("$")) return out;
  out = out.replace(/\$\$([^$\n]{1,320}?)\$\$/g, (_m, g1) => convertLatexInner(g1));
  out = out.replace(
    /(?<![A-Za-zÀ-ÖØ-öø-ÿ])\$(?!\s)(?!\d+(?:[.,]\d+)?(?:\s|$|[),.;:!?]))([^$\n]{1,300})(?<!\s)\$/g,
    (_m, g1) => convertLatexInner(g1)
  );
  return out;
}

function wrapBalancedNoteTags(htmlText: string, prefixRe: RegExp, cls: string): string {
  let out = "";
  let pos = 0;
  const n = htmlText.length;
  while (pos < n) {
    prefixRe.lastIndex = pos;
    const m = prefixRe.exec(htmlText);
    if (!m) {
      out += htmlText.slice(pos);
      break;
    }
    const start = m.index;
    let depth = 0;
    let end = -1;
    for (let i = start; i < n; i += 1) {
      if (htmlText[i] === "(") depth += 1;
      else if (htmlText[i] === ")") {
        depth -= 1;
        if (depth === 0) {
          end = i;
          break;
        }
      }
    }
    if (end === -1) {
      out += htmlText.slice(pos);
      break;
    }
    out += htmlText.slice(pos, start);
    out += `<span class="${cls}">${htmlText.slice(start, end + 1)}</span>`;
    pos = end + 1;
  }
  return out;
}

function inlineHtml(text: string): string {
  const codeCls =
    "rounded-md bg-slate-100 px-1.5 py-0.5 text-[0.86em] font-mono text-sky-900 border border-slate-200/80 dark:bg-slate-800 dark:text-sky-300 dark:border-slate-700/80";
  const boldCls = "font-bold text-slate-950 dark:text-[#F0F6FC]";
  const emCls = "italic text-slate-700 dark:text-[#D1D9E0]";
  const confCls =
    "rounded bg-amber-100/90 px-1 py-0.5 text-[0.85em] font-normal text-amber-950 dark:bg-amber-900/60 dark:text-amber-200";
  const antesCls = "text-[0.85em] font-normal text-slate-500 dark:text-[#9BA3B0]";

  let htmlOut = stripInlineLatexPreview(String(text || ""))
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/`([^`]+)`/g, `<code class="${codeCls}">$1</code>`)
    .replace(/\*\*(.+?)\*\*/g, `<strong class="${boldCls}">$1</strong>`)
    .replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, `<em class="${emCls}">$1</em>`);
  htmlOut = wrapBalancedNoteTags(htmlOut, /\(conferir:/gi, confCls);
  htmlOut = wrapBalancedNoteTags(htmlOut, /\(antes:/gi, antesCls);
  return htmlOut.replace(/\n/g, "<br/>");
}

function splitOutsideParens(raw: string, arrowMode: boolean): string[] {
  const out: string[] = [];
  let buf = "";
  let depth = 0;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (ch === "(" || ch === "[") {
      depth += 1;
      buf += ch;
      continue;
    }
    if ((ch === ")" || ch === "]") && depth > 0) {
      depth -= 1;
      buf += ch;
      continue;
    }
    if (depth === 0) {
      if (arrowMode) {
        if (ch === "→" || ch === "↓") {
          const piece = buf.replace(/^[→←↓\s]+|[→←↓\s]+$/g, "").trim();
          if (piece) out.push(piece);
          buf = "";
          continue;
        }
        if (raw.startsWith("->", i)) {
          const piece = buf.replace(/^[→←↓\s]+|[→←↓\s]+$/g, "").trim();
          if (piece) out.push(piece);
          buf = "";
          i += 1;
          continue;
        }
      } else if (ch === "\n" || ch === "•") {
        const piece = buf.trim();
        if (piece) out.push(piece);
        buf = "";
        continue;
      }
    }
    buf += ch;
  }
  const tail = arrowMode ? buf.replace(/^[→←↓\s]+|[→←↓\s]+$/g, "").trim() : buf.trim();
  if (tail) out.push(tail);
  return out;
}

function renderCellContent(raw: string) {
  const parts = splitOutsideParens(String(raw || "").replace(/\r\n/g, "\n"), false);
  if (parts.length <= 1) {
    return <span dangerouslySetInnerHTML={{ __html: inlineHtml(parts[0] || "") }} />;
  }
  return (
    <ul className="space-y-1 text-[13.5px] leading-snug">
      {parts.map((p, idx) => (
        <li key={idx} className="flex items-start gap-1.5">
          <span className="mt-0.5 text-[10px] text-slate-500 dark:text-[#9BA3B0]">•</span>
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
      <ol className="my-2 list-decimal space-y-1.5 pl-6 text-[15px] leading-[1.68] text-slate-800 dark:text-[#F0F6FC]">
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
          ? "my-2 space-y-1.5 pl-1.5 text-[15px] leading-[1.68] text-slate-800 dark:text-[#F0F6FC]"
          : "mt-1.5 space-y-1 pl-4 text-[14px] leading-relaxed text-slate-700 dark:text-[#D1D9E0]"
      }
    >
      {itens.map((it, idx) => {
        const marker = depth === 0 ? "•" : "◦";
        const markerCls =
          depth === 0
            ? "font-bold text-slate-900 dark:text-sky-400"
            : "text-slate-500 dark:text-[#9BA3B0]";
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
        <div className="mb-6 flex items-center gap-2 rounded-xl border border-dashed border-slate-200 bg-[#F7F7F5] px-3.5 py-2.5 text-xs text-slate-500 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630]/70 dark:text-[#9BA3B0]">
          <ListTree className="h-3.5 w-3.5 opacity-70" />
          <span>Sumário automático (preenchido conforme os títulos surgirem)</span>
        </div>
      );
    }
    return (
      <details
        open
        className="mb-6 rounded-xl border border-slate-200/80 bg-[#F8FAFC] px-4 py-3 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630]/70"
      >
        <summary className="flex cursor-pointer items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-[#9BA3B0]">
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
                  ? "font-semibold text-slate-900 dark:text-[#F0F6FC]"
                  : h.lvl === 1
                  ? "text-slate-700 dark:text-[#D1D9E0]"
                  : "text-slate-500 dark:text-[#9BA3B0]"
              }
            >
              <span className="underline decoration-slate-300 underline-offset-2 dark:decoration-slate-600">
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
        className="mt-9 mb-3 border-b border-slate-200 pb-2 text-[22px] font-extrabold tracking-tight text-slate-950 dark:border-[rgba(240,246,252,0.14)] dark:text-[#F0F6FC]"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "h2" || bt === "heading_2") {
    return (
      <h3
        className="mt-6 mb-2 text-[17.5px] font-bold tracking-tight text-[#0F5C8C] dark:text-sky-400"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "h3" || bt === "heading_3") {
    return (
      <h4
        className="mt-4 mb-1.5 text-[15px] font-bold text-slate-800 dark:text-[#F0F6FC]"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "divider") return <hr className="my-6 border-slate-200 dark:border-[rgba(240,246,252,0.12)]" />;
  if (bt === "bullet" || bt === "bulleted_list_item") return renderItems(blk.itens || (txt ? [txt] : []), false, 0);
  if (bt === "number" || bt === "numbered_list_item") return renderItems(blk.itens || (txt ? [txt] : []), true, 0);
  if (bt === "quote") {
    return (
      <blockquote
        className="my-3 border-l-[3px] border-slate-900 pl-4 text-[15px] leading-[1.68] text-slate-700 dark:border-sky-400 dark:text-[#D1D9E0]"
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "table") {
    const rawRows = [...(blk.colunas ? [blk.colunas as string[]] : []), ...(blk.linhas || [])];
    if (!rawRows.length) return null;
    return (
      <div className="my-4 overflow-x-auto rounded-xl border border-slate-200/90 dark:border-[rgba(240,246,252,0.14)]">
        <table className="w-full border-collapse text-left text-[13.5px]">
          <thead>
            <tr className="bg-slate-50/90 text-slate-700 dark:bg-slate-800/80 dark:text-[#F0F6FC]">
              {rawRows[0].map((c, i) => (
                <th
                  key={i}
                  className="border-b border-r border-slate-200 px-3.5 py-2.5 text-xs font-semibold uppercase tracking-wide last:border-r-0 dark:border-[rgba(240,246,252,0.12)]"
                  dangerouslySetInnerHTML={{ __html: inlineHtml(String(c)) }}
                />
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 bg-white text-slate-800 dark:divide-[rgba(240,246,252,0.1)] dark:bg-[#0D1117]/75 dark:text-[#F0F6FC]">
            {rawRows.slice(1).map((r, ri) => (
              <tr key={ri} className="hover:bg-slate-50/60 dark:hover:bg-[#1F2630]/60">
                {r.map((c, ci) => (
                  <td
                    key={ci}
                    className={`border-r border-slate-200 px-3.5 py-2.5 align-top last:border-r-0 dark:border-[rgba(240,246,252,0.1)] ${
                      ci === 0
                        ? "bg-slate-50/50 font-semibold text-slate-950 dark:bg-[#1F2630]/55 dark:text-[#F0F6FC]"
                        : ""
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
      <div className="my-4 grid grid-cols-1 gap-3.5 md:grid-cols-2">
        {cols.map((col, i) => {
          const theme = resolveColumnTheme(col.cor, i);
          return (
            <div key={i} className={`rounded-xl border p-4 ${theme.card}`}>
              {col.titulo && (
                <div className={`mb-2.5 border-b pb-1.5 text-[13.5px] font-bold ${theme.header}`}>{col.titulo}</div>
              )}
              {col.texto && (
                <p
                  className="mb-1.5 text-[14.5px] leading-relaxed text-slate-800 dark:text-[#F0F6FC]"
                  dangerouslySetInnerHTML={{ __html: inlineHtml(col.texto) }}
                />
              )}
              {renderItems(col.itens, false, 0)}
              {(col.blocos || []).map((child, ci) => (
                <div key={ci}>{renderBlock(child, doc, mediaPreview)}</div>
              ))}
            </div>
          );
        })}
      </div>
    );
  }
  if (bt === "fluxograma" || bt === "flow") {
    const rawBlk = blk as unknown as Record<string, unknown>;
    const rawList = Array.isArray(blk.etapas)
      ? blk.etapas
      : Array.isArray(rawBlk.passos)
      ? (rawBlk.passos as unknown[])
      : Array.isArray(blk.itens)
      ? blk.itens
      : null;
    const etapas: string[] = rawList
      ? rawList
          .map((e) => {
            if (typeof e === "string") return e;
            if (e && typeof e === "object") {
              const obj = e as Record<string, unknown>;
              return String(obj.texto ?? obj.titulo ?? obj.label ?? "");
            }
            return String(e ?? "");
          })
          .map((s) => s.replace(/\s*(?:←|<-)\s*/g, " → ").replace(/^[→←↓\s]+|[→←↓\s]+$/g, "").trim())
          .filter(Boolean)
      : txt
      ? splitOutsideParens(txt.replace(/\s*(?:←|<-)\s*/g, " → "), true)
      : [];
    if (!etapas.length) return null;
    const totalChars = etapas.reduce((acc, s) => acc + s.length, 0);
    const useHorizontal = etapas.length <= 3 && totalChars <= 70;
    return (
      <div className="my-4 break-inside-avoid rounded-xl border border-orange-200/80 border-l-4 border-l-orange-500 bg-orange-50/70 px-4 py-3.5 text-slate-900 dark:border-orange-500/35 dark:border-l-orange-400 dark:bg-orange-950/35 dark:text-orange-100">
        {blk.titulo && (
          <div
            className="mb-2.5 text-xs font-bold uppercase tracking-wider text-orange-800 dark:text-orange-300"
            dangerouslySetInnerHTML={{ __html: `🧭 ${inlineHtml(blk.titulo)}` }}
          />
        )}
        <div
          className={
            useHorizontal
              ? "flex flex-col items-stretch gap-1.5 sm:flex-row sm:items-center print:flex-row print:items-center"
              : "flex flex-col items-stretch gap-1.5"
          }
        >
          {etapas.map((et, idx) => (
            <div
              key={idx}
              className={
                useHorizontal
                  ? "flex min-w-0 flex-1 flex-col items-stretch gap-1.5 sm:flex-row sm:items-center print:flex-row print:items-center"
                  : "flex min-w-0 flex-col items-stretch gap-1.5"
              }
            >
              <div className="flex min-w-0 flex-1 items-start gap-2 break-inside-avoid rounded-lg border border-orange-200 bg-white px-3 py-2 text-[13px] font-semibold text-slate-900 shadow-2xs dark:border-orange-400/40 dark:bg-[#1F2630] dark:text-orange-100">
                <span className="mt-0.5 inline-flex h-4.5 min-w-4.5 shrink-0 items-center justify-center rounded-full bg-orange-100 px-1 text-[11px] font-bold text-orange-800 tabular-nums dark:bg-orange-500/25 dark:text-orange-200">
                  {idx + 1}
                </span>
                <span className="min-w-0 flex-1 break-words leading-snug" dangerouslySetInnerHTML={{ __html: inlineHtml(et) }} />
              </div>
              {idx < etapas.length - 1 && (
                useHorizontal ? (
                  <div className="flex shrink-0 items-center justify-center text-orange-600 dark:text-orange-400">
                    <ArrowDown className="h-3.5 w-3.5 sm:hidden print:hidden" aria-label="↓" />
                    <ArrowRight className="hidden h-3.5 w-3.5 sm:block print:block" aria-label="→" />
                  </div>
                ) : (
                  <div className="flex shrink-0 items-center justify-center text-orange-600 dark:text-orange-400">
                    <ArrowDown className="h-3.5 w-3.5" aria-label="↓" />
                  </div>
                )
              )}
            </div>
          ))}
        </div>
      </div>
    );
  }
  if (bt === "callout" || bt === "revisar") {
    const cls =
      CALLOUT_CLASSES[blk.cor || (bt === "revisar" ? "yellow_background" : "gray_background")] ||
      CALLOUT_CLASSES.gray_background;
    const title = bt === "revisar" ? "REVISAR" : blk.titulo;
    const icon = blk.icone || (bt === "revisar" ? "⚠️" : "📌");
    return (
      <div className={`my-4 flex items-start gap-3 rounded-xl px-4 py-3.5 text-[14.5px] ${cls}`}>
        {icon && <span className="mt-0.5 shrink-0 text-lg leading-none select-none">{icon}</span>}
        <div className="min-w-0 flex-1">
          {title && (
            <div
              className="mb-1 font-bold text-slate-950 dark:text-current"
              dangerouslySetInnerHTML={{ __html: inlineHtml(title) }}
            />
          )}
          {txt && (
            <div
              className="leading-relaxed text-slate-800 dark:text-current"
              dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
            />
          )}
          {renderItems(blk.itens, false, 0)}
          {(blk.filhos || []).map((f, fi) => (
            <div key={fi}>{renderBlock(f, doc, mediaPreview)}</div>
          ))}
        </div>
      </div>
    );
  }
  if (bt === "toggle") {
    return (
      <details className="my-3 rounded-xl border border-slate-200/80 bg-[#F8FAFC] px-4 py-3 text-slate-900 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#1F2630]/70 dark:text-[#F0F6FC]">
        <summary className="flex cursor-pointer items-center gap-1.5 text-[14.5px] font-semibold">
          <ChevronRight className="h-4 w-4 shrink-0 text-slate-500 dark:text-sky-400" />
          <span dangerouslySetInnerHTML={{ __html: inlineHtml(txt || "Detalhes") }} />
        </summary>
        <div className="mt-2.5 border-l border-slate-200 pl-3.5 dark:border-[rgba(240,246,252,0.14)]">
          {renderItems(blk.itens, false, 0)}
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
          <img
            src={src}
            alt={blk.caption || ref}
            className="mx-auto max-h-80 rounded-xl border border-slate-200 dark:border-[rgba(240,246,252,0.14)]"
          />
          {blk.caption && <figcaption className="mt-1.5 text-xs text-slate-500 dark:text-[#9BA3B0]">{blk.caption}</figcaption>}
        </figure>
      );
    }
    return (
      <div className="my-3 inline-flex items-center gap-1.5 rounded-lg bg-[#E7F3F8] px-3 py-1.5 text-xs font-medium text-[#0F5C8C] dark:bg-sky-950/60 dark:text-sky-300">
        <ImageIcon className="h-3.5 w-3.5" />
        <span>Imagem preservada: [{ref}]</span>
      </div>
    );
  }
  if (!txt) return null;
  return (
    <p
      className="my-2 text-[15px] leading-[1.7] text-slate-800 dark:text-[#F0F6FC]"
      dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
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
      <div className="flex min-h-[360px] flex-col items-center justify-center text-center text-slate-500 dark:text-[#9BA3B0]">
        <FileText className="mb-2 h-8 w-8 text-slate-300 dark:text-slate-700" />
        <p className="text-sm font-medium text-slate-600 dark:text-[#F0F6FC]">Resumo em tempo real</p>
        <p className="mt-1 max-w-xs text-xs text-slate-500 dark:text-[#9BA3B0]">
          Escreva no editor ao lado (ou digite{" "}
          <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-sky-800 dark:bg-slate-800 dark:text-sky-300">/</code>{" "}
          para inserir tabela, 2 colunas, alerta ou fluxograma) e aperte Ctrl + Enter.
        </p>
      </div>
    );
  }

  const touchedSet = new Set(touchedIndices);
  const firstTouched = touchedIndices.length ? Math.min(...touchedIndices) : -1;

  return (
    <article className="mx-auto max-w-3xl text-slate-900 dark:text-[#F0F6FC]">
      {doc.titulo && (
        <h1 className="mb-5 text-[28px] leading-tight font-extrabold tracking-tight text-slate-950 dark:text-[#F0F6FC]">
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
                isTouched ? "bg-sky-50/70 dark:bg-sky-950/50" : ""
              }`}
            >
              {onRemoveBlock && !isToc && (
                <button
                  type="button"
                  title="Remover bloco"
                  onClick={() => onRemoveBlock(idx)}
                  className="absolute top-1 right-1 z-10 rounded-md border border-slate-200 bg-white/95 p-1 text-slate-400 opacity-0 shadow-2xs transition hover:border-red-300 hover:text-red-500 group-hover:opacity-100 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#161B22]/95 dark:text-[#9BA3B0] dark:hover:border-red-500/50 dark:hover:text-red-400"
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
