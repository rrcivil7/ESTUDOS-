import { normalizeDeckPath, normalizeTagList } from "./ankiLocal.ts";
import { stripCardHtml } from "./ankiReview.ts";
import type { V4Card } from "./types.ts";

export type StudioMode = "ai" | "manual";

export type DraftSaveStatus = "pending" | "queued" | "sent_anki";

export interface StudioDraftCard {
  id: string;
  card: V4Card;
  deck: string;
  selected: boolean;
  status: DraftSaveStatus;
  savedAt?: number;
  createdAt: number;
  isRecent?: boolean;
}

export interface StudioPersistedState {
  version: 1;
  deck: string;
  tags: string[];
  drafts: StudioDraftCard[];
}

export const STUDIO_STORAGE_KEY = "estudos_v2_anki_create_studio_v1";
export const DEFAULT_STUDIO_DECK = "Residência Médica";
export const MAX_PERSISTED_DRAFTS = 60;

export function createDraftId(): string {
  const rand = Math.random().toString(36).slice(2, 8);
  return `draft_${Date.now().toString(36)}_${rand}`;
}

export function cardHasContent(card: Pick<V4Card, "frente" | "verso">): boolean {
  const hasFront = Boolean(stripCardHtml(card.frente) || /<img\b/i.test(card.frente || ""));
  return hasFront;
}

export function normalizeDraftCard(
  card: V4Card,
  defaultDeck: string,
  defaultTags: string[] = []
): StudioDraftCard {
  const deck = normalizeDeckPath(card.deck || defaultDeck) || DEFAULT_STUDIO_DECK;
  const mergedTags = normalizeTagList([...(card.tags || []), ...defaultTags]);
  return {
    id: createDraftId(),
    card: {
      ...card,
      frente: String(card.frente || ""),
      verso: String(card.verso || ""),
      tags: mergedTags,
      deck,
      export_line: card.export_line || `${card.frente || ""} | ${card.verso || ""}`,
    },
    deck,
    selected: true,
    status: "pending",
    createdAt: Date.now(),
    isRecent: true,
  };
}

export function appendGeneratedCardsToDrafts(
  existing: StudioDraftCard[],
  incoming: V4Card[],
  defaultDeck: string,
  defaultTags: string[] = []
): StudioDraftCard[] {
  const demoted = existing.map((d) => (d.isRecent ? { ...d, isRecent: false } : d));
  const added = incoming
    .filter((c) => c && cardHasContent(c))
    .map((c) => normalizeDraftCard(c, defaultDeck, defaultTags));
  return [...added, ...demoted].slice(0, MAX_PERSISTED_DRAFTS);
}

export function markDraftsSaved(
  drafts: StudioDraftCard[],
  savedIds: string[],
  status: Exclude<DraftSaveStatus, "pending">
): StudioDraftCard[] {
  const idSet = new Set(savedIds);
  const now = Date.now();
  return drafts.map((d) =>
    idSet.has(d.id)
      ? {
          ...d,
          status,
          selected: false,
          savedAt: now,
          isRecent: false,
        }
      : d
  );
}

export function summarizeDrafts(drafts: StudioDraftCard[]): {
  total: number;
  pending: number;
  saved: number;
  selectedPending: number;
  selectedWithWarnings: number;
  selectedDecks: string[];
} {
  let pending = 0;
  let saved = 0;
  let selectedPending = 0;
  let selectedWithWarnings = 0;
  const decks = new Set<string>();

  for (const d of drafts) {
    if (d.status === "pending") {
      pending += 1;
      if (d.selected) {
        selectedPending += 1;
        decks.add(normalizeDeckPath(d.deck) || DEFAULT_STUDIO_DECK);
        if (d.card.violations && d.card.violations.length > 0) {
          selectedWithWarnings += 1;
        }
      }
    } else {
      saved += 1;
    }
  }

  return {
    total: drafts.length,
    pending,
    saved,
    selectedPending,
    selectedWithWarnings,
    selectedDecks: Array.from(decks),
  };
}

export function resolveGenerateActionLabel(params: {
  hasImage: boolean;
  selectedDocChunks: number;
  textInput: string;
  qtd: number;
  busy: boolean;
  elapsedS: number;
}): { label: string; canGenerate: boolean; sourceKind: "image" | "document" | "text" | "empty" } {
  const safeQtd = Math.max(1, Math.min(20, Math.round(params.qtd || 1)));
  const cardWord = safeQtd === 1 ? "card" : "cards";

  if (params.hasImage) {
    const imgQtd = Math.max(1, Math.min(8, safeQtd));
    const imgWord = imgQtd === 1 ? "card" : "cards";
    return {
      sourceKind: "image",
      canGenerate: !params.busy,
      label: params.busy
        ? `Analisando questão... ${params.elapsedS}s`
        : `Analisar questão e gerar ${imgQtd} ${imgWord}`,
    };
  }

  if (params.selectedDocChunks > 0) {
    const secWord = params.selectedDocChunks === 1 ? "seção" : "seções";
    return {
      sourceKind: "document",
      canGenerate: !params.busy,
      label: params.busy
        ? `Gerando ${safeQtd} ${cardWord}... ${params.elapsedS}s`
        : `Gerar ${safeQtd} ${cardWord} (${params.selectedDocChunks} ${secWord})`,
    };
  }

  if (params.textInput.trim().length > 0) {
    return {
      sourceKind: "text",
      canGenerate: !params.busy,
      label: params.busy
        ? `Gerando ${safeQtd} ${cardWord}... ${params.elapsedS}s`
        : `Gerar ${safeQtd} ${cardWord}`,
    };
  }

  return {
    sourceKind: "empty",
    canGenerate: false,
    label: `Gerar ${safeQtd} ${cardWord}`,
  };
}

export function loadStudioState(fallbackDeck = DEFAULT_STUDIO_DECK): StudioPersistedState {
  const fallback: StudioPersistedState = {
    version: 1,
    deck: normalizeDeckPath(fallbackDeck) || DEFAULT_STUDIO_DECK,
    tags: [],
    drafts: [],
  };
  try {
    const raw = localStorage.getItem(STUDIO_STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<StudioPersistedState>;
    const deck = normalizeDeckPath(String(parsed.deck || "")) || fallback.deck;
    const tags = normalizeTagList(Array.isArray(parsed.tags) ? parsed.tags : []);
    const drafts: StudioDraftCard[] = Array.isArray(parsed.drafts)
      ? parsed.drafts
          .filter(
            (d): d is StudioDraftCard =>
              Boolean(d && typeof d === "object" && d.card && typeof d.card.frente === "string")
          )
          .slice(0, MAX_PERSISTED_DRAFTS)
          .map((d) => ({
            id: typeof d.id === "string" && d.id ? d.id : createDraftId(),
            card: {
              ...d.card,
              frente: String(d.card.frente || ""),
              verso: String(d.card.verso || ""),
              tags: normalizeTagList(d.card.tags || []),
            },
            deck: normalizeDeckPath(d.deck || d.card.deck || deck) || deck,
            selected: d.status === "pending" ? Boolean(d.selected) : false,
            status: d.status === "queued" || d.status === "sent_anki" ? d.status : "pending",
            savedAt: typeof d.savedAt === "number" ? d.savedAt : undefined,
            createdAt: typeof d.createdAt === "number" ? d.createdAt : Date.now(),
            isRecent: false,
          }))
      : [];
    return { version: 1, deck, tags, drafts };
  } catch {
    return fallback;
  }
}

export function saveStudioState(state: StudioPersistedState): void {
  try {
    const compact: StudioPersistedState = {
      version: 1,
      deck: normalizeDeckPath(state.deck) || DEFAULT_STUDIO_DECK,
      tags: normalizeTagList(state.tags),
      drafts: state.drafts.slice(0, MAX_PERSISTED_DRAFTS).map((d) => ({
        ...d,
        isRecent: false,
      })),
    };
    localStorage.setItem(STUDIO_STORAGE_KEY, JSON.stringify(compact));
  } catch {
    // ignora quota excedida ou storage indisponivel
  }
}

export function mergeUniqueDecks(...lists: Array<string[] | undefined>): string[] {
  const seen = new Map<string, string>();
  for (const list of lists) {
    if (!Array.isArray(list)) continue;
    for (const raw of list) {
      const clean = normalizeDeckPath(raw);
      if (!clean) continue;
      const key = clean.toLowerCase();
      if (!seen.has(key)) seen.set(key, clean);
    }
  }
  return Array.from(seen.values()).sort((a, b) => a.localeCompare(b, "pt-BR", { sensitivity: "base" }));
}

export function parseTagsInput(raw: string): string[] {
  return normalizeTagList(
    String(raw || "")
      .split(/[,;\n\s]+/)
      .map((t) => t.trim())
      .filter(Boolean)
  );
}
