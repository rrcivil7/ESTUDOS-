export type ImageSearchLang = "pt-br" | "en";
export type ImageSearchSource = "auto" | "medical" | "brave";

export interface FocusChip {
  id: string;
  label: string;
  token: string;
  tokenPt: string;
  kind: "type" | "site";
}

export const FOCUS_CHIPS: readonly FocusChip[] = [
  { id: "diagram", label: "Esquema", token: "diagram", tokenPt: "esquema", kind: "type" },
  { id: "anatomy", label: "Anatomia", token: "anatomy", tokenPt: "anatomia", kind: "type" },
  { id: "radiopaedia", label: "Radiopaedia", token: "site:radiopaedia.org", tokenPt: "site:radiopaedia.org", kind: "site" },
  { id: "litfl", label: "ECG", token: "site:litfl.com", tokenPt: "site:litfl.com", kind: "site" },
  { id: "dermnet", label: "DermNet", token: "site:dermnetnz.org", tokenPt: "site:dermnetnz.org", kind: "site" },
  { id: "nih", label: "NIH", token: "site:ncbi.nlm.nih.gov", tokenPt: "site:ncbi.nlm.nih.gov", kind: "site" },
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
  return lang === "en" ? chip.token : chip.tokenPt;
}

export function isFocusChipActive(query: string, chip: FocusChip, lang: ImageSearchLang): boolean {
  const q = (query || "").toLowerCase();
  if (!q.trim()) return false;
  const tok = getChipToken(chip, lang).toLowerCase();
  if (chip.kind === "site") {
    return q.includes(tok);
  }
  const re = new RegExp(`(^|\\s)${escapeRegExp(tok)}(\\s|$)`, "i");
  return re.test(q);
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

  if (isFocusChipActive(raw, chip, lang)) {
    const re = new RegExp(`(^|\\s)${escapeRegExp(tok)}(?=\\s|$)`, "gi");
    return raw.replace(re, " ").replace(/\s+/g, " ").trim();
  }

  return raw ? `${raw} ${tok}` : tok;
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
    if (!query || query.length < 3 || query.length > 72) continue;
    const key = normalizeCmp(query);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push({ label: label.slice(0, 42), reason: reason.slice(0, 120), query });
    if (out.length >= maxItems) return out;
  }

  for (const raw of fallbackQueries || []) {
    const query = String(raw || "").replace(/\s+/g, " ").trim();
    if (!query || query.length < 3 || query.length > 64) continue;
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
  return suggestions.some((s) => curBase === normalizeCmp(stripFocusTokens(s.query)));
}
