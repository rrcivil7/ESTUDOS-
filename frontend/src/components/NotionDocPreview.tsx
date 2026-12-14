import { useEffect, useRef } from "react";
import type { NotionBlockSpec, NotionDoc } from "../lib/types";

const CALLOUT_COLORS: Record<string, { bg: string; border: string }> = {
  red_background: { bg: "rgba(229,57,53,0.10)", border: "#dc2626" },
  yellow_background: { bg: "rgba(217,119,6,0.12)", border: "#d97706" },
  blue_background: { bg: "rgba(2,132,199,0.10)", border: "#0284c7" },
  green_background: { bg: "rgba(22,163,74,0.10)", border: "#16a34a" },
  purple_background: { bg: "rgba(124,58,237,0.10)", border: "#7c3aed" },
  orange_background: { bg: "rgba(234,88,12,0.10)", border: "#ea580c" },
  gray_background: { bg: "rgba(100,116,139,0.10)", border: "#64748b" },
};

function inlineHtml(text: string): string {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, "<em>$1</em>")
    .replace(/\n/g, "<br/>");
}

function renderItems(itens: NotionBlockSpec["itens"], ordered = false) {
  if (!itens || !itens.length) return null;
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag style={{ margin: "4px 0 6px 20px", padding: 0 }}>
      {itens.map((it, idx) =>
        typeof it === "string" ? (
          <li key={idx} dangerouslySetInnerHTML={{ __html: inlineHtml(it) }} />
        ) : (
          <li key={idx}>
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
    if (!headings.length) return <div className="muted">Sumário automático (será preenchido conforme os títulos).</div>;
    return (
      <details open className="card" style={{ background: "var(--surface-alt)", marginBottom: 10 }}>
        <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 13 }}>Sumário automático</summary>
        <ul style={{ margin: "6px 0 0 18px", padding: 0, fontSize: 13 }}>
          {headings.map((h, i) => (
            <li key={i} style={{ marginLeft: h.lvl * 14 }}>
              {h.text}
            </li>
          ))}
        </ul>
      </details>
    );
  }
  if (bt === "h1" || bt === "heading_1") return <h2 style={{ margin: "14px 0 6px" }} dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />;
  if (bt === "h2" || bt === "heading_2") return <h3 style={{ margin: "12px 0 4px" }} dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />;
  if (bt === "h3" || bt === "heading_3") return <h4 style={{ margin: "10px 0 4px" }} dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />;
  if (bt === "divider") return <hr style={{ border: "none", borderTop: "1px solid var(--border)", margin: "12px 0" }} />;
  if (bt === "bullet" || bt === "bulleted_list_item") return renderItems(blk.itens || (txt ? [txt] : []), false);
  if (bt === "number" || bt === "numbered_list_item") return renderItems(blk.itens || (txt ? [txt] : []), true);
  if (bt === "quote") {
    return (
      <blockquote
        style={{ margin: "6px 0", padding: "4px 12px", borderLeft: "3px solid var(--border)", color: "var(--muted)" }}
        dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }}
      />
    );
  }
  if (bt === "table") {
    const rawRows = [...(blk.colunas ? [blk.colunas as string[]] : []), ...(blk.linhas || [])];
    if (!rawRows.length) return null;
    return (
      <div className="table-scroll">
        <table className="notion-table">
          <thead>
            <tr>
              {rawRows[0].map((c, i) => (
                <th key={i} dangerouslySetInnerHTML={{ __html: inlineHtml(String(c)) }} />
              ))}
            </tr>
          </thead>
          <tbody>
            {rawRows.slice(1).map((r, ri) => (
              <tr key={ri}>
                {r.map((c, ci) => (
                  <td key={ci} dangerouslySetInnerHTML={{ __html: inlineHtml(String(c)) }} />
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
      <div className="grid-2" style={{ margin: "8px 0" }}>
        {cols.map((col, i) => (
          <div key={i} className="card" style={{ marginBottom: 0 }}>
            {col.titulo && <strong style={{ display: "block", marginBottom: 4 }}>{col.titulo}</strong>}
            {col.texto && <p style={{ margin: "0 0 6px" }} dangerouslySetInnerHTML={{ __html: inlineHtml(col.texto) }} />}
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
    const style = CALLOUT_COLORS[blk.cor || (bt === "revisar" ? "yellow_background" : "gray_background")] || CALLOUT_COLORS.gray_background;
    const title = bt === "revisar" ? "REVISAR" : blk.titulo;
    const icon = blk.icone || (bt === "revisar" ? "⚠️" : "");
    return (
      <div style={{ background: style.bg, borderLeft: `4px solid ${style.border}`, borderRadius: 8, padding: "10px 14px", margin: "8px 0" }}>
        {title && (
          <div style={{ fontWeight: 700, marginBottom: 4 }}>
            {icon} <span dangerouslySetInnerHTML={{ __html: inlineHtml(title) }} />
          </div>
        )}
        {txt && (
          <div>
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
      <details className="card" style={{ margin: "6px 0" }}>
        <summary style={{ cursor: "pointer", fontWeight: 600 }}>{txt || "Detalhes"}</summary>
        <div style={{ marginTop: 6 }}>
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
        <figure style={{ margin: "10px 0", textAlign: "center" }}>
          <img src={src} alt={blk.caption || ref} style={{ maxWidth: "100%", borderRadius: 8 }} />
          {blk.caption && <figcaption className="muted">{blk.caption}</figcaption>}
        </figure>
      );
    }
    return <div className="pill" style={{ margin: "6px 0" }}>Imagem preservada: [{ref}]</div>;
  }
  if (!txt) return null;
  return <p style={{ margin: "4px 0 6px" }} dangerouslySetInnerHTML={{ __html: inlineHtml(txt) }} />;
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
      <div className="muted" style={{ padding: "32px 12px", textAlign: "center" }}>
        Envie o primeiro tópico ao lado para começar a montar o resumo em tempo real.
      </div>
    );
  }

  const touchedSet = new Set(touchedIndices);
  const firstTouched = touchedIndices.length ? Math.min(...touchedIndices) : -1;

  return (
    <div>
      {doc.titulo && <h1 style={{ fontSize: 24, margin: "0 0 12px" }}>{doc.titulo}</h1>}
      {doc.blocos.map((blk, idx) => {
        const isToc = ["toc", "table_of_contents"].includes(String(blk.tipo).toLowerCase());
        const isTouched = touchedSet.has(idx);
        return (
          <div
            key={idx}
            ref={idx === firstTouched ? firstTouchedRef : undefined}
            className={`notion-block ${isTouched ? "notion-block-touched" : ""}`}
          >
            {onRemoveBlock && !isToc && (
              <button
                type="button"
                className="btn notion-rm-btn"
                title="Remover bloco"
                onClick={() => onRemoveBlock(idx)}
              >
                ×
              </button>
            )}
            {renderBlock(blk, doc, mediaPreview)}
          </div>
        );
      })}
    </div>
  );
}
