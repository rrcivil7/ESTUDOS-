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
    <div className={`anki-card-box ${dark ? "dark" : ""}`}>
      <div dangerouslySetInnerHTML={{ __html: sanitizeCardHtml(card.frente) }} />
      {showBack ? (
        <>
          <hr className="anki-hr" />
          <div dangerouslySetInnerHTML={{ __html: sanitizeCardHtml(card.verso) }} />
        </>
      ) : (
        <div className="muted" style={{ textAlign: "center", marginTop: 14 }}>
          Toque em "Mostrar resposta"
        </div>
      )}
      {tags.length > 0 && (
        <div className="row" style={{ justifyContent: "center", marginTop: 10 }}>
          {tags.slice(0, 8).map((t) => (
            <span key={t} className="pill" style={{ fontSize: 11, color: "inherit", background: "rgba(148,163,184,0.16)" }}>
              {t}
            </span>
          ))}
        </div>
      )}
      {violations.length > 0 && (
        <div className="banner-err" style={{ marginTop: 10, marginBottom: 0, fontSize: 12 }}>
          Bloqueio V4: {violations.join(", ")}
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
      <div className="muted" style={{ marginBottom: 8 }}>
        Frente: {plainLen(original.frente)} → {plainLen(updated.frente)} chars · Verso: {plainLen(original.verso)} →{" "}
        {plainLen(updated.verso)} chars
      </div>
      <div className="grid-2">
        <div>
          <div className="label">Antes</div>
          <FlashcardV4Preview card={original} dark={dark} showBack />
        </div>
        <div>
          <div className="label" style={{ color: "var(--accent)" }}>
            Depois (V4)
          </div>
          <FlashcardV4Preview card={updated} dark={dark} showBack />
        </div>
      </div>
    </div>
  );
}
