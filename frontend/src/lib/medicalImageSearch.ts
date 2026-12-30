export type ImageSearchLang = "auto" | "pt-br" | "en";
export type ImageSearchSource = "auto" | "medical" | "brave";

export interface FocusChip {
  id: string;
  label: string;
  token: string;
  tokenPt: string;
  kind: "type" | "site";
  forceEn?: boolean;
}

export const FOCUS_CHIPS: readonly FocusChip[] = [
  { id: "diagram", label: "Esquema", token: "diagram", tokenPt: "esquema", kind: "type" },
  { id: "anatomy", label: "Anatomia", token: "anatomy", tokenPt: "anatomia", kind: "type" },
  { id: "clinical", label: "Exame / Foto", token: "clinical", tokenPt: "exame", kind: "type" },
  { id: "radiopaedia", label: "Radiopaedia", token: "site:radiopaedia.org", tokenPt: "site:radiopaedia.org", kind: "site", forceEn: true },
  { id: "litfl", label: "ECG", token: "site:litfl.com", tokenPt: "site:litfl.com", kind: "site", forceEn: true },
  { id: "dermnet", label: "DermNet", token: "site:dermnetnz.org", tokenPt: "site:dermnetnz.org", kind: "site", forceEn: true },
  { id: "nih", label: "NIH", token: "site:ncbi.nlm.nih.gov", tokenPt: "site:ncbi.nlm.nih.gov", kind: "site", forceEn: true },
] as const;

export const SOURCE_OPTIONS: readonly { id: ImageSearchSource; label: string; shortLabel: string }[] = [
  { id: "auto", label: "Google Imagens", shortLabel: "Google" },
  { id: "medical", label: "NIH / Wikimedia", shortLabel: "NIH" },
  { id: "brave", label: "Brave Imagens", shortLabel: "Brave" },
] as const;

export const PLACEMENT_OPTIONS = [
  { id: "auto", label: "IA escolhe", shortLabel: "IA escolhe" },
  { id: "front", label: "Frente", shortLabel: "Frente" },
  { id: "back_top", label: "Verso (topo)", shortLabel: "Verso topo" },
  { id: "back_bottom", label: "Verso (final)", shortLabel: "Verso fim" },
] as const;

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function normalizeCmp(s: string): string {
  return s
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

export function getChipToken(chip: FocusChip, lang: ImageSearchLang): string {
  return lang === "pt-br" ? chip.tokenPt : chip.token;
}

export function isFocusChipActive(query: string, chip: FocusChip, lang: ImageSearchLang): boolean {
  const q = (query || "").toLowerCase();
  if (!q.trim()) return false;
  if (chip.kind === "site") {
    return q.includes(chip.token.toLowerCase());
  }
  const tokens = Array.from(new Set([getChipToken(chip, lang), chip.token, chip.tokenPt]));
  return tokens.some((tok) => new RegExp(`(^|\\s)${escapeRegExp(tok.toLowerCase())}(\\s|$)`, "i").test(q));
}

export function toggleFocusChip(query: string, chip: FocusChip, lang: ImageSearchLang): string {
  const tok = getChipToken(chip, lang);
  const raw = (query || "").replace(/\s+/g, " ").trim();

  if (chip.kind === "site") {
    const withoutSites = raw.replace(/\bsite:[^\s]+/gi, "").replace(/\s+/g, " ").trim();
    if (isFocusChipActive(raw, chip, lang)) {
      return withoutSites;
    }
    return withoutSites ? `${withoutSites} ${tok}` : tok;
  }

  // Chips de tipo ("Esquema", "Anatomia", "Exame / Foto") são mutuamente exclusivos
  // para nunca empilhar "esquema anatomia" e degradar a busca.
  const wasActive = isFocusChipActive(raw, chip, lang);
  let cleaned = raw;
  for (const other of FOCUS_CHIPS) {
    if (other.kind !== "type") continue;
    for (const t of [other.token, other.tokenPt]) {
      cleaned = cleaned.replace(new RegExp(`(^|\\s)${escapeRegExp(t)}(?=\\s|$)`, "gi"), " ");
    }
  }
  cleaned = cleaned.replace(/\s+/g, " ").trim();
  if (wasActive) {
    return cleaned;
  }
  return cleaned ? `${cleaned} ${tok}` : tok;
}

export function countActiveFocusChips(query: string, lang: ImageSearchLang): number {
  return FOCUS_CHIPS.reduce((acc, chip) => acc + (isFocusChipActive(query, chip, lang) ? 1 : 0), 0);
}

export function filterSuggestedQueries(suggestions: string[], activeQuery: string, maxItems = 5): string[] {
  const activeNorm = normalizeCmp(activeQuery || "");
  const seen = new Set<string>();
  const out: string[] = [];

  for (const raw of suggestions || []) {
    const cleaned = String(raw || "").replace(/\s+/g, " ").trim();
    if (!cleaned || cleaned.length < 3 || cleaned.length > 56) continue;
    const norm = normalizeCmp(cleaned);
    if (!norm || norm === activeNorm || seen.has(norm)) continue;
    seen.add(norm);
    out.push(cleaned);
    if (out.length >= maxItems) break;
  }

  return out;
}

export function formatCleanSource(source: string, pageUrl?: string): string {
  const s = String(source || "").trim();
  const stripped = s.replace(/^(Google|Brave)\s*[·•-]\s*/i, "").trim();
  if (stripped && !/^Google Imagens/i.test(stripped) && !/^Brave Imagens/i.test(stripped)) {
    return stripped
      .replace(/^Open-i\s*\/\s*NIH\s*\(PubMed\)$/i, "Open-i / NIH")
      .replace(/^Wikimedia Commons$/i, "Wikimedia");
  }
  if (pageUrl) {
    try {
      return new URL(pageUrl).hostname.replace(/^www\./i, "");
    } catch {
      // ignore invalid URL
    }
  }
  return stripped || "Imagem médica";
}

export function formatProviderBadge(providerUsed: string, source: ImageSearchSource): string {
  const p = String(providerUsed || "").toLowerCase();
  if (p.includes("google")) return "Google Imagens";
  if (p.includes("brave")) return "Brave Imagens";
  if (p.includes("open-i") || p.includes("wikimedia") || p.includes("nih")) return "NIH / Wikimedia";
  if (source === "medical") return "NIH / Wikimedia";
  if (source === "brave") return "Brave Imagens";
  return "Google Imagens";
}

export interface VisualSuggestionChip {
  label: string;
  reason: string;
  query: string;
  query_en?: string;
  query_pt?: string;
  exclude_terms?: string[];
  modality?: string;
}

export function normalizeVisualSuggestions(
  suggestions: readonly Partial<VisualSuggestionChip>[] | undefined,
  fallbackQueries: readonly string[] | undefined,
  maxItems = 4
): VisualSuggestionChip[] {
  const seen = new Set<string>();
  const out: VisualSuggestionChip[] = [];

  for (const s of suggestions || []) {
    const query = String(s?.query || "").replace(/\s+/g, " ").trim();
    const label = String(s?.label || query).replace(/\s+/g, " ").trim();
    const reason = String(s?.reason || "").replace(/\s+/g, " ").trim();
    if (!query || query.length < 3 || query.length > 96) continue;
    const key = normalizeCmp(query);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push({
      label: label.slice(0, 42),
      reason: reason.slice(0, 120),
      query,
      query_en: s?.query_en ? String(s.query_en).trim() : undefined,
      query_pt: s?.query_pt ? String(s.query_pt).trim() : undefined,
      exclude_terms: Array.isArray(s?.exclude_terms) ? s.exclude_terms.map(String) : undefined,
      modality: s?.modality ? String(s.modality).trim() : undefined,
    });
    if (out.length >= maxItems) return out;
  }

  for (const raw of fallbackQueries || []) {
    const query = String(raw || "").replace(/\s+/g, " ").trim();
    if (!query || query.length < 3 || query.length > 84) continue;
    const key = normalizeCmp(query);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push({ label: query.slice(0, 42), reason: "", query });
    if (out.length >= maxItems) break;
  }

  return out;
}

export function stripFocusTokens(query: string): string {
  let out = String(query || "").replace(/\bsite:[^\s]+/gi, " ");
  for (const chip of FOCUS_CHIPS) {
    if (chip.kind !== "type") continue;
    for (const tok of [chip.token, chip.tokenPt]) {
      const re = new RegExp(`(^|\\s)${escapeRegExp(tok)}(?=\\s|$)`, "gi");
      out = out.replace(re, " ");
    }
  }
  return out.replace(/\s+/g, " ").trim();
}

export function isDerivedFromAutoQuery(
  currentQuery: string,
  lastAutoQuery: string,
  suggestions: readonly VisualSuggestionChip[]
): boolean {
  const curBase = normalizeCmp(stripFocusTokens(currentQuery));
  if (!curBase) return true;
  if (lastAutoQuery && curBase === normalizeCmp(stripFocusTokens(lastAutoQuery))) {
    return true;
  }
  return suggestions.some(
    (s) =>
      curBase === normalizeCmp(stripFocusTokens(s.query)) ||
      (s.query_en && curBase === normalizeCmp(stripFocusTokens(s.query_en))) ||
      (s.query_pt && curBase === normalizeCmp(stripFocusTokens(s.query_pt)))
  );
}

/**
 * Gera uma legenda didática limpa em vez de copiar títulos SEO poluídos de páginas web.
 */
export function buildCleanCaption(activeLabel: string | undefined, itemTitle: string): string {
  const cleanLabel = String(activeLabel || "").replace(/\s+/g, " ").trim();
  if (cleanLabel && cleanLabel.length >= 3) {
    return cleanLabel.slice(0, 120);
  }
  const t = String(itemTitle || "")
    .replace(/\s*[|–—-]\s*[^|–—-]{2,40}$/, "")
    .replace(/\s+/g, " ")
    .trim();
  return t.slice(0, 100);
}

export interface MedicalImagePrefs {
  lang: ImageSearchLang;
  placement: string;
  verifyWithAi: boolean;
}

const PREFS_KEY = "medrigo_med_img_prefs_v2";

export function loadMedicalImagePrefs(): MedicalImagePrefs {
  const defaults: MedicalImagePrefs = {
    lang: "auto",
    placement: "back_bottom",
    verifyWithAi: true,
  };
  if (typeof window === "undefined") return defaults;
  try {
    const raw = window.localStorage.getItem(PREFS_KEY);
    if (!raw) return defaults;
    const parsed = JSON.parse(raw) as Partial<MedicalImagePrefs>;
    const lang: ImageSearchLang =
      parsed.lang === "en" || parsed.lang === "pt-br" || parsed.lang === "auto"
        ? parsed.lang
        : "auto";
    const placement =
      parsed.placement && ["auto", "front", "back_top", "back_bottom"].includes(parsed.placement)
        ? parsed.placement
        : "back_bottom";
    const verifyWithAi = typeof parsed.verifyWithAi === "boolean" ? parsed.verifyWithAi : true;
    return { lang, placement, verifyWithAi };
  } catch {
    return defaults;
  }
}

export function saveMedicalImagePrefs(prefs: Partial<MedicalImagePrefs>): void {
  if (typeof window === "undefined") return;
  try {
    const cur = loadMedicalImagePrefs();
    window.localStorage.setItem(PREFS_KEY, JSON.stringify({ ...cur, ...prefs }));
  } catch {
    // ignore storage quota errors
  }
}
