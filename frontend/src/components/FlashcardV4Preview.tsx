import { type MouseEvent, type PointerEvent, useEffect, useRef, useState } from "react";
import { AlertCircle, Eye, X } from "lucide-react";
import { formatAnkiHistoryBadge, stripCardHtml } from "../lib/ankiReview";
import { normalizeCardHtmlForTheme, normalizeInlineColorsForDarkMode } from "../lib/cardTheme";
import type { AgendaCard, V4Card } from "../lib/types";
import { ErrorBoundary } from "./ErrorBoundary";

export { normalizeCardHtmlForTheme, normalizeInlineColorsForDarkMode };

function plainLen(raw: string): number {
  return String(raw || "").replace(/<[^>]+>/g, "").trim().length;
}

export function extractSelectionTextFromHost(hostEl: HTMLDivElement | null): string {
  try {
    const sr = hostEl?.shadowRoot as (ShadowRoot & { getSelection?: () => Selection | null }) | null;
    const shadowSel = sr?.getSelection?.()?.toString().trim();
    if (shadowSel) return shadowSel;

    const winSel = window.getSelection?.() as
      | (Selection & {
          getComposedRanges?: (opts: { shadowRoots: ShadowRoot[] }) => Array<{
            startContainer?: Node;
            endContainer?: Node;
            startOffset?: number;
            endOffset?: number;
          }>;
        })
      | null;

    if (winSel) {
      const direct = winSel.toString().trim();
      if (direct) {
        const anchor = winSel.anchorNode;
        if (!hostEl || !anchor || hostEl.contains(anchor) || (sr && sr.contains(anchor))) {
          return direct;
        }
      }
      if (sr && typeof winSel.getComposedRanges === "function") {
        const ranges = winSel.getComposedRanges({ shadowRoots: [sr] });
        if (ranges.length > 0) {
          const r = ranges[0];
          if (r?.startContainer && r?.endContainer && sr.contains(r.startContainer) && sr.contains(r.endContainer)) {
            const domRange = document.createRange();
            domRange.setStart(r.startContainer, r.startOffset ?? 0);
            domRange.setEnd(r.endContainer, r.endOffset ?? 0);
            const composedText = domRange.toString().trim();
            if (composedText) return composedText;
          }
        }
      }
    }
  } catch {
    // ignora navegadores sem getSelection no ShadowRoot
  }
  return "";
}

function hasActiveTextSelection(hostEl: HTMLDivElement | null): boolean {
  if (extractSelectionTextFromHost(hostEl)) return true;
  if (hostEl) {
    const nestedHosts = Array.from(hostEl.querySelectorAll(".anki-html-render")) as HTMLDivElement[];
    for (const h of nestedHosts) {
      if (extractSelectionTextFromHost(h)) return true;
    }
  }
  return false;
}

/**
 * Isola o CSS dos flashcards usando Shadow DOM (quando disponível) + containment,
 * impedindo que qualquer regra <style> de cards antigos vaze para a interface.
 */
function IsolatedCardHtml({
  html,
  dark,
  reviewMode = false,
  onTextSelect,
  onImageClick,
}: {
  html: string;
  dark: boolean;
  reviewMode?: boolean;
  onTextSelect?: (text: string) => void;
  onImageClick?: (src: string) => void;
}) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const shadowRef = useRef<ShadowRoot | null>(null);
  const themedHtml = normalizeCardHtmlForTheme(html, dark);

  useEffect(() => {
    const el = hostRef.current;
    if (!el || typeof el.attachShadow !== "function") return;
    try {
      if (!shadowRef.current) {
        shadowRef.current = el.shadowRoot || el.attachShadow({ mode: "open" });
      }
      const textColor = dark ? "#F0F6FC" : "#0F172A";
      const mutedColor = dark ? "#9BA3B0" : "#475569";
      const linkColor = dark ? "#38BDF8" : "#0284C7";
      const borderColor = dark ? "rgba(240, 246, 252, 0.14)" : "rgba(15, 23, 42, 0.14)";
      const codeBg = dark ? "#1F2630" : "#F1F5F9";
      const codeText = dark ? "#7DD3FC" : "#0F172A";
      const markBg = dark ? "rgba(251, 191, 36, 0.25)" : "#FEF08A";
      const markText = dark ? "#FDE68A" : "#0F172A";
      shadowRef.current.innerHTML = `
        <style>
          :host {
            display: block;
            contain: layout style;
            color: ${textColor};
            font-family: 'Lexend', system-ui, sans-serif;
            font-size: ${reviewMode ? "16.5px" : "15px"};
            line-height: 1.65;
            word-break: break-word;
            -webkit-font-smoothing: antialiased;
            -webkit-user-select: text;
            user-select: text;
          }
          * { box-sizing: border-box; max-width: 100%; }
          h1, h2, h3, h4, .card-title, .title, .header {
            font-family: 'Plus Jakarta Sans', system-ui, sans-serif;
            color: ${textColor};
          }
          code, pre, kbd {
            font-family: 'JetBrains Mono', ui-monospace, monospace;
            background: ${codeBg};
            color: ${codeText};
            border-radius: 0.35rem;
            padding: 0.1em 0.35em;
          }
          mark {
            background: ${markBg};
            color: ${markText};
            border-radius: 0.25rem;
            padding: 0.05em 0.25em;
          }
          img { max-width: 100%; height: auto; border-radius: 0.75rem; display: inline-block; margin: 4px auto; }
          .card-media { width: 100%; text-align: center; }
          .card-media img { max-width: 100%; max-height: 280px; object-fit: contain; border: 1px solid ${borderColor}; cursor: zoom-in; }
          .card-img-fallback {
            display: inline-flex;
            flex-direction: column;
            align-items: center;
            gap: 4px;
            max-width: 100%;
            margin: 6px auto;
            padding: 10px 14px;
            border-radius: 0.75rem;
            border: 1px dashed ${borderColor};
            background: ${dark ? "rgba(240, 246, 252, 0.04)" : "rgba(15, 23, 42, 0.035)"};
            color: ${mutedColor};
            font-size: 12px;
            line-height: 1.4;
            text-align: center;
          }
          .card-img-fallback strong { color: ${textColor}; font-weight: 600; }
          .card-img-fallback code { font-size: 11px; word-break: break-all; }
          a { color: ${linkColor}; text-decoration: underline; }
          b, strong { font-weight: 700; }
          table { width: 100%; max-width: 100%; border-collapse: collapse; border-color: ${borderColor}; }
          th, td { border-color: ${borderColor}; overflow-wrap: anywhere; word-break: break-word; font-size: 12px; padding: 4px 5px; }
          .v4-table-wrap,
          div[style*="overflow-x:auto" i],
          div[style*="overflow-x: auto" i] {
            width: 100%;
            overflow-x: auto;
            -webkit-overflow-scrolling: touch;
          }
          .v4-table-wrap { margin-bottom: 10px; }
          div[style*="border-left:4px solid #1e88e5" i] > div:first-child,
          div[style*="border-left: 4px solid #1e88e5" i] > div:first-child {
            font-size: 20px !important;
            font-weight: 700 !important;
            line-height: 1.3 !important;
          }
          hr { border-color: ${borderColor}; }
          details { border-radius: 0.65rem; }
          details summary { cursor: pointer; list-style: revert; user-select: none; }
          details summary:hover { opacity: 0.9; }
          .muted { color: ${mutedColor}; }
          .v4-root { width: 100%; max-width: 100%; overflow-x: hidden; }
          .v4-root > div { margin-left: 0 !important; margin-right: 0 !important; }
          @media (max-width: 480px) {
            table { width: 100% !important; table-layout: fixed; }
            th, td { font-size: 10.5px; padding: 4px 3px; line-height: 1.28; }
            .v4-table-wrap { margin-left: 0; margin-right: 0; }
          }
        </style>
        <div class="v4-root">${themedHtml.replace(/<img\b(?![^>]*\breferrerpolicy\s*=)([^>]*)>/gi, '<img referrerpolicy="no-referrer"$1>')}</div>
      `;
      const imageHandlers: Array<{ image: HTMLImageElement; type: string; handler: (event: Event) => void }> = [];
      const mountImgFallback = (image: HTMLImageElement, rawSrc: string, isLocalAnki: boolean) => {
        if (image.dataset.fallbackMounted === "1") return;
        image.dataset.fallbackMounted = "1";
        const box = document.createElement("div");
        box.className = "card-img-fallback";
        const title = document.createElement("strong");
        title.textContent = isLocalAnki
          ? "🖼️ Imagem local do Anki ainda não sincronizada"
          : "🖼️ Não foi possível carregar esta imagem";
        box.appendChild(title);
        const detail = document.createElement("span");
        if (isLocalAnki) {
          detail.textContent = "Use Sincronizar (Anki Desktop) ou Restaurar imagens na aba Sincronizar.";
          box.appendChild(detail);
          const code = document.createElement("code");
          code.textContent = rawSrc.slice(0, 120);
          box.appendChild(code);
        } else if (/^https?:\/\//i.test(rawSrc)) {
          const link = document.createElement("a");
          link.href = rawSrc;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = "Abrir imagem em nova aba";
          link.addEventListener("click", (ev) => ev.stopPropagation());
          box.appendChild(link);
        }
        image.style.display = "none";
        image.insertAdjacentElement("afterend", box);
      };

      for (const image of Array.from(shadowRef.current.querySelectorAll("img"))) {
        const rawSrc = (image.getAttribute("src") || "").trim();
        const isLocalAnki = Boolean(rawSrc) && !/^(https?:\/\/|data:|blob:|\/)/i.test(rawSrc);
        if (isLocalAnki) {
          image.removeAttribute("src");
          mountImgFallback(image, rawSrc, true);
          continue;
        }
        if (/^https?:\/\//i.test(rawSrc)) {
          image.referrerPolicy = "no-referrer";
        }
        const clickHandler = (event: Event) => {
          event.stopPropagation();
          if (!image.src) return;
          onImageClick?.(image.src);
        };
        const errorHandler = () => {
          mountImgFallback(image, rawSrc, false);
        };
        image.addEventListener("click", clickHandler);
        image.addEventListener("error", errorHandler);
        imageHandlers.push({ image, type: "click", handler: clickHandler });
        imageHandlers.push({ image, type: "error", handler: errorHandler });
      }
      const tables = Array.from(shadowRef.current.querySelectorAll("table"));
      for (const tbl of tables) {
        const parent = tbl.parentElement;
        if (!parent || parent.closest("table")) continue;
        if (parent.classList.contains("v4-table-wrap") || parent.style.overflowX === "auto") continue;
        const wrap = document.createElement("div");
        wrap.className = "v4-table-wrap";
        parent.insertBefore(wrap, tbl);
        wrap.appendChild(tbl);
      }
      return () => {
        imageHandlers.forEach(({ image, type, handler }) => image.removeEventListener(type, handler));
      };
    } catch {
      // Fallback caso Shadow DOM falhe em HTML muito atípico
    }
  }, [themedHtml, dark, reviewMode, onImageClick]);

  const emitSelection = (delayMs = 0) => {
    if (!onTextSelect) return;
    const check = () => {
      const txt = extractSelectionTextFromHost(hostRef.current);
      if (txt && txt.length >= 2) {
        onTextSelect(txt.slice(0, 500));
      }
    };
    if (delayMs > 0) {
      window.setTimeout(check, delayMs);
    } else {
      check();
    }
  };

  if (typeof Element !== "undefined" && !Element.prototype.attachShadow) {
    return (
      <div
        ref={hostRef}
        onMouseUp={() => emitSelection(0)}
        onTouchEnd={() => emitSelection(40)}
        onKeyUp={() => emitSelection(0)}
        onClick={(event) => {
          event.stopPropagation();
          const image = (event.target as HTMLElement | null)?.closest("img");
          if (image instanceof HTMLImageElement) onImageClick?.(image.currentSrc || image.src);
        }}
        className="anki-html-render select-text"
        dangerouslySetInnerHTML={{ __html: themedHtml.replace(/<style[\s\S]*?<\/style>/gi, "") }}
      />
    );
  }

  return (
    <div
      ref={hostRef}
      onMouseUp={() => emitSelection(0)}
      onTouchEnd={() => emitSelection(40)}
      onKeyUp={() => emitSelection(0)}
      className="anki-html-render select-text"
    />
  );
}

export interface ReviewFeedbackFlash {
  id: number;
  label: string;
  tone: "red" | "amber" | "sky" | "emerald";
}

interface PreviewProps {
  card: Pick<V4Card, "frente" | "verso"> & Partial<V4Card> & Partial<AgendaCard>;
  dark?: boolean;
  showBack?: boolean;
  variant?: "default" | "review";
  onFlipRequest?: () => void;
  feedbackFlash?: ReviewFeedbackFlash | null;
  onTextSelect?: (text: string) => void;
}

const FLASH_STYLES: Record<ReviewFeedbackFlash["tone"], string> = {
  red: "border-rose-500/50 bg-rose-500/20 text-rose-700 dark:text-rose-200 shadow-sm",
  amber: "border-amber-500/50 bg-amber-500/20 text-amber-800 dark:text-amber-200 shadow-sm",
  sky: "border-indigo-500/50 bg-indigo-500/20 text-indigo-700 dark:text-indigo-200 shadow-sm",
  emerald: "border-emerald-500/50 bg-emerald-500/20 text-emerald-700 dark:text-emerald-200 shadow-sm",
};

export function FlashcardV4Preview({
  card,
  dark = false,
  showBack = true,
  variant = "default",
  onFlipRequest,
  feedbackFlash = null,
  onTextSelect,
}: PreviewProps) {
  const tags = Array.isArray(card?.tags) ? card.tags : [];
  const violations = Array.isArray(card?.violations) ? card.violations : [];
  const historyBadge = formatAnkiHistoryBadge(card);
  const isReview = variant === "review";
  const canTapToFlip = isReview && !showBack && typeof onFlipRequest === "function";
  const [zoomedImage, setZoomedImage] = useState("");

  const pointerStartRef = useRef<{ x: number; y: number } | null>(null);
  const cardHostRef = useRef<HTMLDivElement | null>(null);
  const handleImageClick = (src: string) => setZoomedImage(src);

  const handlePointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (!canTapToFlip) return;
    pointerStartRef.current = { x: e.clientX, y: e.clientY };
  };

  const handleCardClick = (e: MouseEvent<HTMLDivElement>) => {
    if (!canTapToFlip) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, a, input, select, textarea, details, summary, [data-no-flip]")) {
      return;
    }
    if (pointerStartRef.current) {
      const dx = Math.abs(e.clientX - pointerStartRef.current.x);
      const dy = Math.abs(e.clientY - pointerStartRef.current.y);
      pointerStartRef.current = null;
      if (dx > 8 || dy > 8) return;
    }
    if (hasActiveTextSelection(cardHostRef.current)) return;
    onFlipRequest?.();
  };

  const surfaceClasses = isReview
    ? dark
      ? "border-[rgba(240,246,252,0.14)] bg-[#161B22] text-[#F0F6FC] shadow-[0_22px_48px_-14px_rgba(0,0,0,0.72),0_1px_0_rgba(255,255,255,0.05)_inset]"
      : "border-slate-200/90 [background:#FFFFFF] [color:#0F172A] shadow-[0_16px_36px_-14px_rgba(15,23,42,0.14),0_2px_8px_-2px_rgba(15,23,42,0.06)]"
    : dark
    ? "border-[rgba(240,246,252,0.12)] bg-[#161B22] text-[#F0F6FC] shadow-lg shadow-black/30"
    : "border-slate-200/80 [background:#FFFFFF] [color:#1E293B] shadow-sm";

  const fallbackSnippet = stripCardHtml(card?.frente).slice(0, 120);

  return (
    <ErrorBoundary compact fallbackText={fallbackSnippet}>
      <div
        ref={cardHostRef}
        onPointerDown={handlePointerDown}
        onClick={handleCardClick}
        className={`relative transition-all duration-200 ${
          isReview
            ? `mx-auto flex w-full max-w-2xl flex-col justify-start rounded-3xl border px-[14px] py-[12px] sm:p-6 ${
                showBack ? "animate-card-glow border-indigo-400/40 dark:border-indigo-400/30" : ""
              } ${canTapToFlip ? "cursor-pointer active:scale-[0.99]" : ""}`
            : "rounded-2xl border p-3.5 sm:p-5"
        } ${surfaceClasses}`}
      >
        {feedbackFlash && (
          <div
            key={feedbackFlash.id}
            className={`animate-feedback-pop pointer-events-none absolute top-4 right-4 z-10 rounded-full border px-3 py-1 text-[11px] font-bold tracking-wide backdrop-blur-xs ${
              FLASH_STYLES[feedbackFlash.tone]
            }`}
          >
            {feedbackFlash.label}
          </div>
        )}

        <div className={isReview ? "flex flex-1 flex-col justify-start" : ""}>
          <div className={isReview && !showBack ? "py-1" : ""}>
            <IsolatedCardHtml
              html={card?.frente || ""}
              dark={dark}
              reviewMode={isReview}
              onTextSelect={onTextSelect}
              onImageClick={handleImageClick}
            />
          </div>

          {showBack && (
            <div className={isReview ? "animate-card-reveal mt-5" : ""}>
              {isReview ? (
                <hr className="divider-shimmer my-5" />
              ) : (
                <hr
                  className={`my-5 border-t border-dashed ${
                    dark ? "border-[rgba(240,246,252,0.16)]" : "border-slate-200"
                  }`}
                />
              )}
              <IsolatedCardHtml
                html={card?.verso || ""}
                dark={dark}
                reviewMode={isReview}
                onTextSelect={onTextSelect}
                onImageClick={handleImageClick}
              />
            </div>
          )}
        </div>

        {showBack && (historyBadge || tags.length > 0 || violations.length > 0) && (
          <div className="mt-5 space-y-2.5">
            {historyBadge && (
              <div className="flex justify-center" data-no-flip>
                <span
                  className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[10px] font-medium tabular-nums ${
                    dark
                      ? "border-[rgba(240,246,252,0.1)] bg-white/[0.04] text-[#9BA3B0]"
                      : "border-slate-200/80 bg-slate-50 text-slate-500"
                  }`}
                  title="Histórico e calendário SM-2 preservados do AnkiDroid"
                >
                  {historyBadge}
                </span>
              </div>
            )}

            {tags.length > 0 && (
              <div className="flex flex-wrap justify-center gap-1.5" data-no-flip>
                {tags.slice(0, 8).map((t) => (
                  <span
                    key={String(t)}
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                      dark ? "bg-white/[0.07] text-[#D1D9E0]" : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {String(t)}
                  </span>
                ))}
              </div>
            )}

            {violations.length > 0 && (
              <div
                className={`flex items-center justify-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium ${
                  dark
                    ? "border-red-500/35 bg-red-950/50 text-red-200"
                    : "border-red-200 bg-red-50 text-red-700"
                }`}
              >
                <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                <span>Bloqueio V4: {violations.join(", ")}</span>
              </div>
            )}
          </div>
        )}
        {zoomedImage && (
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Imagem ampliada"
            className="fixed inset-0 z-[100] flex items-center justify-center bg-black/90 p-3"
            onClick={() => setZoomedImage("")}
          >
            <button
              type="button"
              aria-label="Fechar imagem ampliada"
              className="absolute top-4 right-4 rounded-full bg-white/15 p-2 text-white"
              onClick={() => setZoomedImage("")}
            >
              <X className="h-5 w-5" />
            </button>
            <img
              src={zoomedImage}
              alt="Imagem ampliada do flashcard"
              referrerPolicy="no-referrer"
              className="max-h-[92dvh] max-w-[96vw] rounded-lg object-contain"
              onClick={(event) => event.stopPropagation()}
            />
          </div>
        )}
      </div>
    </ErrorBoundary>
  );
}

interface CompareProps {
  original: Pick<V4Card, "frente" | "verso"> & Partial<V4Card> & Partial<AgendaCard>;
  updated: V4Card;
  dark?: boolean;
  onTextSelect?: (text: string) => void;
}

export function FlashcardV4Compare({ original, updated, dark = false, onTextSelect }: CompareProps) {
  const [activeTab, setActiveTab] = useState<"depois" | "antes">("depois");
  return (
    <div className="w-full max-w-2xl mx-auto">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-0.5 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#0E1117]">
          <button
            type="button"
            onClick={() => setActiveTab("depois")}
            className={`rounded-lg px-3 py-1 text-xs font-semibold transition ${
              activeTab === "depois"
                ? "bg-white text-sky-700 shadow-2xs dark:bg-[#161B22] dark:text-sky-400"
                : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
            }`}
          >
            Depois (V4)
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("antes")}
            className={`rounded-lg px-3 py-1 text-xs font-semibold transition ${
              activeTab === "antes"
                ? "bg-white text-slate-900 shadow-2xs dark:bg-[#161B22] dark:text-[#F0F6FC]"
                : "text-slate-600 hover:text-slate-900 dark:text-[#9BA3B0] dark:hover:text-[#F0F6FC]"
            }`}
          >
            Antes
          </button>
        </div>
        <div className="text-[11px] tabular-nums text-slate-500 dark:text-[#9BA3B0]">
          Frente: <strong>{plainLen(original.frente)}</strong> → <strong>{plainLen(updated.frente)}</strong> · Verso:{" "}
          <strong>{plainLen(original.verso)}</strong> → <strong>{plainLen(updated.verso)}</strong>
        </div>
      </div>

      {activeTab === "depois" ? (
        <FlashcardV4Preview card={updated} dark={dark} showBack onTextSelect={onTextSelect} />
      ) : (
        <FlashcardV4Preview card={original} dark={dark} showBack onTextSelect={onTextSelect} />
      )}
    </div>
  );
}
