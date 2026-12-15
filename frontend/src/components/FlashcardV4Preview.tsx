import { useEffect, useRef } from "react";
import { AlertCircle, Eye } from "lucide-react";
import type { V4Card } from "../lib/types";

function sanitizeCardHtml(raw: string): string {
  return String(raw || "")
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/<link\b[^>]*>/gi, "")
    .replace(/<meta\b[^>]*>/gi, "")
    .replace(/\son[a-z]+\s*=\s*"[^"]*"/gi, "")
    .replace(/\son[a-z]+\s*=\s*'[^']*'/gi, "");
}

function plainLen(raw: string): number {
  return String(raw || "").replace(/<[^>]+>/g, "").trim().length;
}

/**
 * Isola o CSS dos flashcards usando Shadow DOM (quando disponível) + containment,
 * impedindo que qualquer regra <style> de cards antigos vaze para a interface.
 */
function IsolatedCardHtml({ html, dark }: { html: string; dark: boolean }) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const shadowRef = useRef<ShadowRoot | null>(null);
  const safeHtml = sanitizeCardHtml(html);

  useEffect(() => {
    const el = hostRef.current;
    if (!el || typeof el.attachShadow !== "function") return;
    if (!shadowRef.current) {
      shadowRef.current = el.shadowRoot || el.attachShadow({ mode: "open" });
    }
    const textColor = dark ? "#e2e8f0" : "#1e293b";
    const linkColor = dark ? "#38bdf8" : "#0284c7";
    shadowRef.current.innerHTML = `
      <style>
        :host {
          display: block;
          contain: layout style;
          color: ${textColor};
          font-family: "Inter", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
          line-height: 1.6;
          word-break: break-word;
        }
        * { box-sizing: border-box; max-width: 100%; }
        img { max-width: 100%; height: auto; border-radius: 0.625rem; display: inline-block; }
        a { color: ${linkColor}; }
        table { max-width: 100%; overflow-x: auto; }
      </style>
      <div>${safeHtml}</div>
    `;
  }, [safeHtml, dark]);

  if (typeof Element !== "undefined" && !Element.prototype.attachShadow) {
    return (
      <div
        className="anki-html-render"
        dangerouslySetInnerHTML={{ __html: safeHtml.replace(/<style[\s\S]*?<\/style>/gi, "") }}
      />
    );
  }

  return <div ref={hostRef} className="anki-html-render" />;
}

interface PreviewProps {
  card: Pick<V4Card, "frente" | "verso"> & Partial<V4Card>;
  dark?: boolean;
  showBack?: boolean;
}

export function FlashcardV4Preview({ card, dark = false, showBack = true }: PreviewProps) {
  const tags = card.tags || [];
  const violations = card.violations || [];
  return (
    <div
      className={`overflow-x-auto rounded-2xl border p-5 sm:p-7 transition-colors ${
        dark
          ? "border-slate-800 bg-[#0f172a] text-slate-100 shadow-lg shadow-slate-950/30"
          : "border-slate-200/80 bg-white text-slate-800 shadow-sm"
      }`}
    >
      <IsolatedCardHtml html={card.frente} dark={dark} />
      {showBack ? (
        <>
          <hr className={`my-5 border-t border-dashed ${dark ? "border-slate-800" : "border-slate-200"}`} />
          <IsolatedCardHtml html={card.verso} dark={dark} />
        </>
      ) : (
        <div className={`mt-5 flex items-center justify-center gap-1.5 text-xs ${dark ? "text-slate-500" : "text-slate-400"}`}>
          <Eye className="h-3.5 w-3.5" />
          <span>Toque em "Mostrar resposta"</span>
        </div>
      )}
      {tags.length > 0 && (
        <div className="mt-4 flex flex-wrap justify-center gap-1.5">
          {tags.slice(0, 8).map((t) => (
            <span
              key={t}
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                dark ? "bg-slate-800/80 text-slate-300" : "bg-slate-100 text-slate-600"
              }`}
            >
              {t}
            </span>
          ))}
        </div>
      )}
      {violations.length > 0 && (
        <div className="mt-3 flex items-center justify-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-medium text-red-700">
          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
          <span>Bloqueio V4: {violations.join(", ")}</span>
        </div>
      )}
    </div>
  );
}

interface CompareProps {
  original: Pick<V4Card, "frente" | "verso">;
  updated: V4Card;
  dark?: boolean;
}

export function FlashcardV4Compare({ original, updated, dark = false }: CompareProps) {
  return (
    <div>
      <div className={`mb-2 text-xs ${dark ? "text-slate-400" : "text-slate-500"}`}>
        Frente: <strong>{plainLen(original.frente)}</strong> → <strong>{plainLen(updated.frente)}</strong> chars · Verso:{" "}
        <strong>{plainLen(original.verso)}</strong> → <strong>{plainLen(updated.verso)}</strong> chars
      </div>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div>
          <div className={`mb-1 text-[11px] font-semibold uppercase tracking-wider ${dark ? "text-slate-400" : "text-slate-500"}`}>
            Antes
          </div>
          <FlashcardV4Preview card={original} dark={dark} showBack />
        </div>
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-sky-600">Depois (V4)</div>
          <FlashcardV4Preview card={updated} dark={dark} showBack />
        </div>
      </div>
    </div>
  );
}
