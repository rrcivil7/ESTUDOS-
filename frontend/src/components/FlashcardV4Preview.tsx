import { AlertCircle, Eye } from "lucide-react";
import type { V4Card } from "../lib/types";

function sanitizeCardHtml(raw: string): string {
  return String(raw || "")
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/\son[a-z]+\s*=\s*"[^"]*"/gi, "")
    .replace(/\son[a-z]+\s*=\s*'[^']*'/gi, "");
}

function plainLen(raw: string): number {
  return String(raw || "").replace(/<[^>]+>/g, "").trim().length;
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
      className={`anki-html-render overflow-x-auto rounded-xl border p-5 transition ${
        dark
          ? "border-slate-700 bg-[#14181f] text-slate-100"
          : "border-slate-200 bg-white text-slate-800 shadow-2xs"
      }`}
    >
      <div dangerouslySetInnerHTML={{ __html: sanitizeCardHtml(card.frente) }} />
      {showBack ? (
        <>
          <hr className={`my-4 border-t border-dashed ${dark ? "border-slate-700" : "border-slate-200"}`} />
          <div dangerouslySetInnerHTML={{ __html: sanitizeCardHtml(card.verso) }} />
        </>
      ) : (
        <div className="mt-4 flex items-center justify-center gap-1.5 text-xs text-slate-400">
          <Eye className="h-3.5 w-3.5" />
          <span>Toque em "Mostrar resposta"</span>
        </div>
      )}
      {tags.length > 0 && (
        <div className="mt-3 flex flex-wrap justify-center gap-1.5">
          {tags.slice(0, 8).map((t) => (
            <span
              key={t}
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                dark ? "bg-slate-800 text-slate-300" : "bg-slate-100 text-slate-600"
              }`}
            >
              {t}
            </span>
          ))}
        </div>
      )}
      {violations.length > 0 && (
        <div className="mt-3 flex items-center justify-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-medium text-red-700">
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
      <div className="mb-2 text-xs text-slate-500">
        Frente: <strong>{plainLen(original.frente)}</strong> → <strong>{plainLen(updated.frente)}</strong> chars · Verso:{" "}
        <strong>{plainLen(original.verso)}</strong> → <strong>{plainLen(updated.verso)}</strong> chars
      </div>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Antes</div>
          <FlashcardV4Preview card={original} dark={dark} showBack />
        </div>
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-sky-700">Depois (V4)</div>
          <FlashcardV4Preview card={updated} dark={dark} showBack />
        </div>
      </div>
    </div>
  );
}
