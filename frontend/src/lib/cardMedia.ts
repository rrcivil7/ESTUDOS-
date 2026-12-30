export interface CardImageInfo {
  src: string;
  alt: string;
  imgIndex: number;
  isRenderableUrl: boolean;
}

const IMG_TAG_RE = /<img\b(?:"[^"]*"|'[^']*'|[^'">])*>/gi;

function decodeHtmlEntities(input: string): string {
  return String(input || "")
    .replace(/&amp;/gi, "&")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&#(\d+);/g, (_m, dec: string) => {
      const code = Number(dec);
      return Number.isFinite(code) && code > 0 ? String.fromCodePoint(code) : _m;
    })
    .replace(/&#x([0-9a-f]+);/gi, (_m, hex: string) => {
      const code = parseInt(hex, 16);
      return Number.isFinite(code) && code > 0 ? String.fromCodePoint(code) : _m;
    });
}

function extractAttrFromTag(tag: string, attrName: string): string {
  const re = new RegExp(
    `\\b${attrName}\\s*=\\s*(?:""([^"]*)""|"([^"]*)"|'([^']*)'|([^\\s>]+))`,
    "i"
  );
  const match = tag.match(re);
  if (!match) return "";
  const raw = match[1] ?? match[2] ?? match[3] ?? match[4] ?? "";
  return decodeHtmlEntities(raw).trim();
}

export function isRenderableImageSrc(src: string): boolean {
  const clean = String(src || "").trim();
  return /^(https?:\/\/|data:image\/|blob:|\/)/i.test(clean);
}

/**
 * Extrai todas as tags <img> do HTML do card mantendo o índice real de cada imagem,
 * funcionando com DOMParser no navegador e com fallback regex puro em ambientes SSR/Node.
 */
export function findCardImages(html: string): CardImageInfo[] {
  const raw = String(html || "");
  if (!raw.trim()) return [];

  if (typeof DOMParser !== "undefined") {
    const parsed = new DOMParser().parseFromString(raw, "text/html");
    return Array.from(parsed.querySelectorAll("img"))
      .map((img, imgIndex) => {
        const src = (img.getAttribute("src") || "").trim();
        const alt = (img.getAttribute("alt") || "").trim() || "Imagem do flashcard";
        return {
          src,
          alt,
          imgIndex,
          isRenderableUrl: isRenderableImageSrc(src),
        };
      })
      .filter((image) => image.src.length > 0);
  }

  const results: CardImageInfo[] = [];
  const matches = raw.match(IMG_TAG_RE) ?? [];
  matches.forEach((tag, imgIndex) => {
    const src = extractAttrFromTag(tag, "src");
    if (!src) return;
    const alt = extractAttrFromTag(tag, "alt") || "Imagem do flashcard";
    results.push({
      src,
      alt,
      imgIndex,
      isRenderableUrl: isRenderableImageSrc(src),
    });
  });
  return results;
}

function stripEmptyCardMediaWrapper(html: string, removedStart: number, removedEnd: number): string {
  const before = html.slice(0, removedStart);
  const after = html.slice(removedEnd);

  const openWrapperMatch = before.match(
    /<div\b[^>]*class\s*=\s*(?:"[^"]*\bcard-media\b[^"]*"|'[^']*\bcard-media\b[^']*')[^>]*>\s*$/i
  );
  const closeWrapperMatch = after.match(/^\s*<\/div>/i);
  if (openWrapperMatch && closeWrapperMatch) {
    const cleanBefore = before.slice(0, before.length - openWrapperMatch[0].length);
    const cleanAfter = after.slice(closeWrapperMatch[0].length);
    return `${cleanBefore}${cleanAfter}`;
  }

  return `${before}${after}`;
}

/**
 * Remove uma imagem do HTML do card de forma tolerante a entidades HTML (&amp;),
 * maiúsculas (<IMG>), aspas duplicadas de CSV, atributos com '>' e wrappers .card-media.
 */
export function removeCardImage(
  html: string,
  target: string | { src: string; imgIndex?: number }
): string {
  const raw = String(html || "");
  if (!raw) return raw;

  const targetSrc = (typeof target === "string" ? target : target.src).trim();
  const targetIndex = typeof target === "string" ? undefined : target.imgIndex;

  const matches: Array<{ index: number; end: number; src: string }> = [];
  IMG_TAG_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = IMG_TAG_RE.exec(raw)) !== null) {
    matches.push({
      index: m.index,
      end: m.index + m[0].length,
      src: extractAttrFromTag(m[0], "src"),
    });
  }

  let chosen: { index: number; end: number; src: string } | undefined;
  if (typeof targetIndex === "number" && targetIndex >= 0 && targetIndex < matches.length) {
    const byIdx = matches[targetIndex];
    if (!targetSrc || byIdx.src === targetSrc || decodeHtmlEntities(byIdx.src) === decodeHtmlEntities(targetSrc)) {
      chosen = byIdx;
    }
  }
  if (!chosen && targetSrc) {
    chosen = matches.find(
      (item) => item.src === targetSrc || decodeHtmlEntities(item.src) === decodeHtmlEntities(targetSrc)
    );
  }
  if (!chosen && typeof targetIndex === "number" && targetIndex >= 0 && targetIndex < matches.length) {
    chosen = matches[targetIndex];
  }

  if (chosen) {
    return stripEmptyCardMediaWrapper(raw, chosen.index, chosen.end);
  }

  if (typeof DOMParser !== "undefined") {
    const parsed = new DOMParser().parseFromString(raw, "text/html");
    const imgs = Array.from(parsed.querySelectorAll("img"));
    let imgEl: HTMLImageElement | undefined;
    if (typeof targetIndex === "number" && imgs[targetIndex]) {
      imgEl = imgs[targetIndex];
    } else if (targetSrc) {
      imgEl = imgs.find((el) => (el.getAttribute("src") || "").trim() === targetSrc);
    }
    if (imgEl) {
      const parent = imgEl.parentElement;
      imgEl.remove();
      if (parent && parent.classList.contains("card-media") && parent.innerHTML.trim() === "") {
        parent.remove();
      }
      return parsed.body.innerHTML;
    }
  }

  return raw;
}
