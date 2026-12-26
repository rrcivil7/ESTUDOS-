import { sanitizeCardHtml } from "./ankiReview.ts";

interface RgbColor {
  r: number;
  g: number;
  b: number;
  a: number;
}

type ColorTone = "neutral" | "blue" | "red" | "amber" | "green" | "purple";

const NAMED_COLORS: Record<string, [number, number, number]> = {
  white: [255, 255, 255],
  black: [0, 0, 0],
  aliceblue: [240, 248, 255],
  antiquewhite: [250, 235, 215],
  azure: [240, 255, 255],
  beige: [245, 245, 220],
  cornsilk: [255, 248, 220],
  floralwhite: [255, 250, 240],
  gainsboro: [220, 220, 220],
  ghostwhite: [248, 248, 255],
  honeydew: [240, 255, 240],
  ivory: [255, 255, 240],
  lavender: [230, 230, 250],
  lavenderblush: [255, 240, 245],
  lemonchiffon: [255, 250, 205],
  lightgray: [211, 211, 211],
  lightgrey: [211, 211, 211],
  lightyellow: [255, 255, 224],
  linen: [250, 240, 230],
  mintcream: [245, 255, 250],
  mistyrose: [255, 228, 225],
  oldlace: [253, 245, 230],
  seashell: [255, 245, 238],
  silver: [192, 192, 192],
  snow: [255, 250, 250],
  whitesmoke: [245, 245, 245],
};

function parseCssColor(raw: string): RgbColor | null {
  const s = raw.trim().toLowerCase();
  if (!s || s === "transparent" || s === "inherit" || s === "initial" || s === "unset" || s === "currentcolor" || s === "none") {
    return null;
  }

  if (NAMED_COLORS[s]) {
    const [r, g, b] = NAMED_COLORS[s];
    return { r, g, b, a: 1 };
  }

  const hexMatch = s.match(/^#([0-9a-f]{3,8})$/i);
  if (hexMatch) {
    const h = hexMatch[1];
    if (h.length === 3 || h.length === 4) {
      const r = parseInt(h[0] + h[0], 16);
      const g = parseInt(h[1] + h[1], 16);
      const b = parseInt(h[2] + h[2], 16);
      const a = h.length === 4 ? parseInt(h[3] + h[3], 16) / 255 : 1;
      return { r, g, b, a };
    }
    if (h.length === 6 || h.length === 8) {
      const r = parseInt(h.slice(0, 2), 16);
      const g = parseInt(h.slice(2, 4), 16);
      const b = parseInt(h.slice(4, 6), 16);
      const a = h.length === 8 ? parseInt(h.slice(6, 8), 16) / 255 : 1;
      return { r, g, b, a };
    }
    return null;
  }

  const rgbMatch = s.match(/^rgba?\(\s*([^)]+)\s*\)$/i);
  if (rgbMatch) {
    const inner = rgbMatch[1].replace(/\//g, " ").replace(/,/g, " ").trim();
    const parts = inner.split(/\s+/).filter(Boolean);
    if (parts.length < 3) return null;
    const parseChannel = (p: string): number => {
      if (p.endsWith("%")) return Math.round((parseFloat(p) / 100) * 255);
      return Math.round(parseFloat(p));
    };
    const r = parseChannel(parts[0]);
    const g = parseChannel(parts[1]);
    const b = parseChannel(parts[2]);
    let a = 1;
    if (parts[3] !== undefined) {
      a = parts[3].endsWith("%") ? parseFloat(parts[3]) / 100 : parseFloat(parts[3]);
    }
    if ([r, g, b, a].some((n) => !Number.isFinite(n))) return null;
    return {
      r: Math.max(0, Math.min(255, r)),
      g: Math.max(0, Math.min(255, g)),
      b: Math.max(0, Math.min(255, b)),
      a: Math.max(0, Math.min(1, a)),
    };
  }

  return null;
}

function relativeLuminance({ r, g, b }: Pick<RgbColor, "r" | "g" | "b">): number {
  const toLinear = (c: number) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b);
}

function classifyTone({ r, g, b }: Pick<RgbColor, "r" | "g" | "b">): ColorTone {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  if (max - min <= 9) return "neutral";

  if (r > g + 9 && r >= b + 9 && g - b <= 10) return "red";
  if (r >= b + 12 && g >= b + 10 && r - g <= 115) return "amber";
  if (g >= r + 10 && g >= b + 4) return "green";
  if (b >= g + 10 && r >= g && r - g >= 2 && b - r <= 35) return "purple";
  if (b >= r + 10 && b >= g) return "blue";
  if (r > b + 15 && r > g + 15) return "red";
  return "neutral";
}

function mapLightBackgroundToDark(c: RgbColor): string | null {
  if (c.a <= 0.05) return null;
  const lum = relativeLuminance(c);
  if (lum <= 0.35) return null;

  const tone = classifyTone(c);
  if (tone === "blue") return "#13263E";
  if (tone === "red") return "#2D161C";
  if (tone === "amber") return "#2B2111";
  if (tone === "green") return "#122921";
  if (tone === "purple") return "#221A35";

  // Neutro: diferencia branco puro (#fff) dos quadros elevados (#f8fafc, #f1f5f9, etc.)
  if (c.r >= 252 && c.g >= 252 && c.b >= 252) return "#161B22";
  return "#1F2630";
}

function mapDarkTextToLight(c: RgbColor): string | null {
  if (c.a <= 0.05) return null;
  const lum = relativeLuminance(c);
  if (lum >= 0.38) return null;

  const tone = classifyTone(c);
  if (tone === "blue") return "#7DD3FC";
  if (tone === "red") return "#FCA5A5";
  if (tone === "amber") return "#FCD34D";
  if (tone === "green") return "#6EE7B7";
  if (tone === "purple") return "#C4B5FD";

  // Neutro escuro: preto/slate-900 (#000/#111/#222/#1e293b) -> #F0F6FC, cinza escuro (#333/#444/#475569) -> #D1D9E0
  return lum < 0.025 ? "#F0F6FC" : "#D1D9E0";
}

function mapLightBorderToDark(c: RgbColor): string | null {
  if (c.a <= 0.05) return null;
  const lum = relativeLuminance(c);
  if (lum <= 0.42) return null;

  const tone = classifyTone(c);
  if (tone === "blue") return "rgba(56, 189, 248, 0.35)";
  if (tone === "red") return "rgba(248, 113, 113, 0.35)";
  if (tone === "amber") return "rgba(251, 191, 36, 0.35)";
  if (tone === "green") return "rgba(52, 211, 153, 0.35)";
  if (tone === "purple") return "rgba(167, 139, 250, 0.35)";
  return "rgba(240, 246, 252, 0.14)";
}

const COLOR_TOKEN_RE = /(rgba?\([^)]*\)|#[0-9a-fA-F]{3,8}\b|\b(?:white|black|aliceblue|antiquewhite|azure|beige|cornsilk|floralwhite|gainsboro|ghostwhite|honeydew|ivory|lavender|lavenderblush|lemonchiffon|lightgray|lightgrey|lightyellow|linen|mintcream|mistyrose|oldlace|seashell|silver|snow|whitesmoke)\b)/gi;

function normalizeDeclarationBlock(cssText: string): string {
  const declarations = cssText.split(";");
  const out = declarations.map((decl) => {
    const colonIdx = decl.indexOf(":");
    if (colonIdx === -1) return decl;

    const rawProp = decl.slice(0, colonIdx);
    const prop = rawProp.trim().toLowerCase();
    const rawVal = decl.slice(colonIdx + 1);
    const importantMatch = rawVal.match(/\s*!important\s*$/i);
    const importantSuffix = importantMatch ? " !important" : "";
    const valClean = importantMatch ? rawVal.slice(0, importantMatch.index).trim() : rawVal.trim();

    if (!valClean) return decl;

    if (prop === "background-color" || prop === "background") {
      if (prop === "background" && /url\(/i.test(valClean)) {
        return decl;
      }
      const direct = parseCssColor(valClean);
      if (direct) {
        const mapped = mapLightBackgroundToDark(direct);
        if (mapped) return `${rawProp}: ${mapped}${importantSuffix}`;
        return decl;
      }
      const replaced = valClean.replace(COLOR_TOKEN_RE, (token) => {
        const parsed = parseCssColor(token);
        if (!parsed) return token;
        return mapLightBackgroundToDark(parsed) || token;
      });
      return replaced !== valClean ? `${rawProp}: ${replaced}${importantSuffix}` : decl;
    }

    if (prop === "color") {
      const parsed = parseCssColor(valClean);
      if (parsed) {
        const mapped = mapDarkTextToLight(parsed);
        if (mapped) return `${rawProp}: ${mapped}${importantSuffix}`;
      }
      return decl;
    }

    if (prop === "border" || prop.startsWith("border-") || prop === "outline" || prop === "outline-color") {
      const replaced = valClean.replace(COLOR_TOKEN_RE, (token) => {
        const parsed = parseCssColor(token);
        if (!parsed) return token;
        return mapLightBorderToDark(parsed) || token;
      });
      return replaced !== valClean ? `${rawProp}: ${replaced}${importantSuffix}` : decl;
    }

    return decl;
  });

  return out.join(";");
}

/**
 * Normaliza cores inline e blocos <style> hardcoded de cards HTML para o modo escuro,
 * preservando diferenciação semântica (bloco azul, bloco vermelho, quadros elevados),
 * marcadores `▸` e estrutura HTML original.
 */
export function normalizeInlineColorsForDarkMode(html: string): string {
  const input = String(html || "");
  if (!input) return input;

  let result = input.replace(
    /(<style\b[^>]*>)([\s\S]*?)(<\/style>)/gi,
    (_m, openTag: string, cssBody: string, closeTag: string) => {
      const normalizedCss = cssBody.replace(/\{([^{}]*)\}/g, (_rm, body: string) => `{${normalizeDeclarationBlock(body)}}`);
      return `${openTag}${normalizedCss}${closeTag}`;
    }
  );

  result = result.replace(/\sstyle\s*=\s*(["'])([\s\S]*?)\1/gi, (_m, quote: string, styleBody: string) => {
    const normalized = normalizeDeclarationBlock(styleBody);
    return ` style=${quote}${normalized}${quote}`;
  });

  result = result.replace(/\sbgcolor\s*=\s*(["'])([^"']*)\1/gi, (m, quote: string, colorVal: string) => {
    const parsed = parseCssColor(colorVal);
    const mapped = parsed ? mapLightBackgroundToDark(parsed) : null;
    return mapped ? ` bgcolor=${quote}${mapped}${quote}` : m;
  });

  result = result.replace(/(<font\b[^>]*?\scolor\s*=\s*)(["'])([^"']*)\2/gi, (m, prefix: string, quote: string, colorVal: string) => {
    const parsed = parseCssColor(colorVal);
    const mapped = parsed ? mapDarkTextToLight(parsed) : null;
    return mapped ? `${prefix}${quote}${mapped}${quote}` : m;
  });

  return result;
}

/**
 * Sanitiza contra XSS e aplica normalização de cores apenas quando `dark === true`,
 * mantendo o modo claro original 100% intacto.
 */
export function normalizeCardHtmlForTheme(html: unknown, dark: boolean): string {
  const safeHtml = sanitizeCardHtml(html);
  if (!dark) return safeHtml;
  return normalizeInlineColorsForDarkMode(safeHtml);
}
