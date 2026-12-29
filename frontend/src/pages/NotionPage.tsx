import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  FilePlus2,
  FileText,
  FolderOpen,
  ImagePlus,
  Layers,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Sparkles,
  UploadCloud,
  Wand2,
  X,
} from "lucide-react";
import { NotionDocPreview } from "../components/NotionDocPreview";
import { NotionLibraryBrowser } from "../components/NotionLibraryBrowser";
import { NotionLiveEditor } from "../components/NotionLiveEditor";
import {
  GRANDE_AREAS,
  LiveDraftsLibrary,
  type GrandeArea,
  type LiveDraftRecord,
} from "../components/LiveDraftsLibrary";
import {
  getEligibleAutoSections,
  splitLiveMarkdownSections,
} from "../lib/liveSections";
import { api, extractAiMeta, formatAiMeta, formatBatchAiMeta, isTransientNetworkError, type AiMeta } from "../lib/api";
import {
  buildNotionTree,
  detectNotionSpecialty,
  extractModuleBadge,
  getVisibleNotionNodes,
  loadFormattedNotionIds,
  loadRecentNotionPages,
  markNotionPageFormatted,
  normalizeNotionId,
  recordRecentNotionPage,
  SPECIALTY_VISUALS,
  type RecentNotionPage,
} from "../lib/notionLibrary";
import type {
  ExtraImageUpload,
  NotionBlockSpec,
  NotionChildPageRef,
  NotionDoc,
  NotionMediaItem,
  NotionPageSummary,
} from "../lib/types";

type NotionSub = "live" | "optimize" | "material";
const MAX_IMG_BYTES = 5 * 1024 * 1024;
const LIVE_STATE_KEY = "estudos_v2_notion_live_state";
const LIVE_CATALOG_KEY = "estudos_v2_notion_live_catalog_v1";
const LIVE_ACTIVE_ID_KEY = "estudos_v2_notion_live_active_id_v1";
const COMPOSER_DRAFT_KEY = "estudos_v2_notion_composer_draft";
const LIVE_AUTO_KEY = "estudos_v2_notion_live_auto_v1";
const LIVE_SECTION_HASHES_KEY = "estudos_v2_notion_live_section_hashes_v1";

interface DraftSectionState {
  hashes: Record<number, string>;
  lastPolishSig: string;
}

function loadDraftSectionState(draftId: string): DraftSectionState {
  try {
    const raw = localStorage.getItem(LIVE_SECTION_HASHES_KEY);
    if (!raw) return { hashes: {}, lastPolishSig: "" };
    const all = JSON.parse(raw) as Record<string, DraftSectionState>;
    const entry = all?.[draftId];
    return {
      hashes: entry?.hashes && typeof entry.hashes === "object" ? entry.hashes : {},
      lastPolishSig: typeof entry?.lastPolishSig === "string" ? entry.lastPolishSig : "",
    };
  } catch {
    return { hashes: {}, lastPolishSig: "" };
  }
}

function saveDraftSectionState(draftId: string, state: DraftSectionState): void {
  try {
    const raw = localStorage.getItem(LIVE_SECTION_HASHES_KEY);
    const all: Record<string, DraftSectionState> = raw ? JSON.parse(raw) : {};
    all[draftId] = state;
    localStorage.setItem(LIVE_SECTION_HASHES_KEY, JSON.stringify(all));
  } catch {
    // ignore storage quota errors
  }
}

function generateDraftId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `draft_${Date.now()}_${Math.random().toString(36).slice(2, 9)}`;
}

function normalizeGrandeArea(raw?: string): GrandeArea {
  if (raw && (GRANDE_AREAS as string[]).includes(raw)) return raw as GrandeArea;
  return "Clínica Médica";
}

function loadLiveCatalog(): LiveDraftRecord[] {
  try {
    const raw = localStorage.getItem(LIVE_CATALOG_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveLiveCatalog(catalog: LiveDraftRecord[]): void {
  try {
    localStorage.setItem(LIVE_CATALOG_KEY, JSON.stringify(catalog.slice(0, 100)));
  } catch {
    // ignore storage quota errors
  }
}

function mergeDraftCatalogs(
  local: LiveDraftRecord[],
  remote: Array<{
    id?: string;
    titulo: string;
    area?: string;
    atualizado_em: string;
    created_at?: string;
    updated_at?: string;
    editor_markdown?: string;
    structured_doc?: NotionDoc;
    doc: NotionDoc;
  }>,
): LiveDraftRecord[] {
  const byId = new Map<string, LiveDraftRecord>();
  for (const item of local) {
    byId.set(item.id, item);
  }
  for (const r of remote) {
    const id = r.id || `legacy_${r.titulo || "sem_titulo"}`;
    const remoteUpdated = r.updated_at || r.atualizado_em || new Date().toISOString();
    const candidate: LiveDraftRecord = {
      id,
      title: r.titulo || r.doc?.titulo || "Sem título",
      area: normalizeGrandeArea(r.area),
      editorMarkdown: r.editor_markdown ?? "",
      structuredDoc: r.structured_doc ?? r.doc ?? null,
      createdAt: r.created_at || remoteUpdated,
      updatedAt: remoteUpdated,
    };
    const existing = byId.get(id);
    if (!existing) {
      byId.set(id, candidate);
    } else {
      const existingTs = new Date(existing.updatedAt).getTime() || 0;
      const remoteTs = new Date(candidate.updatedAt).getTime() || 0;
      if (remoteTs > existingTs) {
        byId.set(id, {
          ...candidate,
          editorMarkdown: candidate.editorMarkdown || existing.editorMarkdown,
          structuredDoc: candidate.structuredDoc || existing.structuredDoc,
        });
      }
    }
  }
  return Array.from(byId.values()).sort(
    (a, b) => (new Date(b.updatedAt).getTime() || 0) - (new Date(a.updatedAt).getTime() || 0),
  );
}

interface Props {
  dark?: boolean;
  focusMode?: boolean;
  onToggleFullscreen?: () => void;
  defaultParent: string;
  onSubChange: (sub: NotionSub) => void;
  onSendToAnki: (text: string, tag: string) => void;
}

function mdTableCell(val: unknown): string {
  return String(val ?? "")
    .replace(/\r?\n/g, "<br>")
    .replace(/\|/g, "\\|")
    .trim();
}

function docToMarkdown(doc: NotionDoc): string {
  const lines: string[] = [];
  if (doc.titulo) lines.push(`# ${doc.titulo}`);
  const walk = (blocos: NotionBlockSpec[]): string[] => {
    const out: string[] = [];
    for (const b of blocos) {
      const bt = String(b.tipo || "").toLowerCase();
      const txt = String(b.texto || "").trim();
      if ((bt === "h1" || bt === "heading_1") && txt) out.push(`## ${txt}`);
      else if ((bt === "h2" || bt === "heading_2") && txt) out.push(`### ${txt}`);
      else if ((bt === "h3" || bt === "heading_3") && txt) out.push(`#### ${txt}`);
      else if (bt === "bullet" || bt === "bulleted_list_item" || bt === "number" || bt === "numbered_list_item" || bt === "lista") {
        const ordered = bt === "number" || bt === "numbered_list_item";
        const itens = b.itens || (txt ? [txt] : []);
        itens.forEach((it, idx) => {
          const prefix = ordered ? `${idx + 1}.` : "-";
          if (typeof it === "string") {
            if (it.trim()) out.push(`${prefix} ${it.trim()}`);
          } else {
            if (it.texto?.trim()) out.push(`${prefix} ${it.texto.trim()}`);
            (it.subitens || []).forEach((s) => {
              if (s?.trim()) out.push(`  - ${s.trim()}`);
            });
          }
        });
      } else if (bt === "table" || bt === "tabela") {
        const rawRows = [
          ...(Array.isArray(b.colunas) && b.colunas.length ? [b.colunas as unknown[]] : []),
          ...((b.linhas || []) as unknown[][]),
        ].filter((r) => Array.isArray(r) && r.length > 0);
        if (rawRows.length > 0) {
          const ncols = Math.max(...rawRows.map((r) => r.length));
          const norm = rawRows.map((r) => [...r.map(mdTableCell), ...Array(Math.max(0, ncols - r.length)).fill("")]);
          out.push(`| ${norm[0].join(" | ")} |`);
          out.push(`| ${Array(ncols).fill("---").join(" | ")} |`);
          norm.slice(1).forEach((r) => out.push(`| ${r.join(" | ")} |`));
        }
      } else if (bt === "columns" || bt === "column_list") {
        ((b.colunas || []) as NotionBlockSpec[]).forEach((c) => {
          if (c.titulo) out.push(`#### ${c.titulo}`);
          if (c.texto) out.push(c.texto);
          (c.itens || []).forEach((it) => out.push(`- ${typeof it === "string" ? it : it.texto}`));
          if (c.blocos) out.push(...walk(c.blocos));
        });
      } else if (bt === "fluxograma" || bt === "flow") {
        const etapas = Array.isArray(b.etapas) ? b.etapas : [];
        if (etapas.length) out.push(`- ${b.titulo ? `${b.titulo}: ` : ""}${etapas.join(" → ")}`);
      } else if (bt === "callout" || bt === "revisar") {
        const titleStr = bt === "revisar" ? "REVISAR" : String(b.titulo || "").trim();
        const hasBody = Boolean(txt || (b.itens && b.itens.length) || (b.filhos && b.filhos.length));
        if (!titleStr && !hasBody) continue;
        if (titleStr) out.push(`> **${titleStr}**`);
        if (txt) {
          txt.split(/\r?\n/).forEach((ln) => out.push(ln.trim() ? `> ${ln}` : ">"));
        }
        (b.itens || []).forEach((it) => {
          if (typeof it === "string") {
            if (it.trim()) out.push(`> - ${it.trim()}`);
          } else {
            if (it.texto?.trim()) out.push(`> - ${it.texto.trim()}`);
            (it.subitens || []).forEach((s) => {
              if (s?.trim()) out.push(`>   - ${s.trim()}`);
            });
          }
        });
        if (b.filhos && b.filhos.length) {
          walk(b.filhos).forEach((ln) => out.push(ln.trim() ? `> ${ln}` : ">"));
        }
      } else if (bt === "toggle" && (txt || b.filhos?.length || b.itens?.length)) {
        if (txt) out.push(`**${txt}**`);
        (b.itens || []).forEach((it) => out.push(`- ${typeof it === "string" ? it : it.texto}`));
        if (b.filhos) out.push(...walk(b.filhos));
      } else if (bt === "divider") {
        out.push("---");
      } else if (txt && bt !== "toc" && bt !== "table_of_contents" && bt !== "image_anchor") {
        out.push(txt);
      }
    }
    return out;
  };
  lines.push(...walk(doc.blocos || []));
  return lines.join("\n").trim();
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || "").split(",")[1] || "");
    reader.onerror = () => reject(new Error("Falha ao ler arquivo."));
    reader.readAsDataURL(file);
  });
}

function loadSavedLive(): { tema: string; doc: NotionDoc | null } {
  try {
    const raw = localStorage.getItem(LIVE_STATE_KEY);
    if (raw) {
      const p = JSON.parse(raw);
      return { tema: String(p.tema || ""), doc: p.doc && Array.isArray(p.doc.blocos) ? p.doc : null };
    }
  } catch {
    // ignora
  }
  return { tema: "", doc: null };
}

function markdownToNotionDoc(title: string, markdown: string): NotionDoc {
  const blocos: NotionBlockSpec[] = [];
  const lines = (markdown || "").split(/\r?\n/);
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trim();

    if (!line) {
      i += 1;
      continue;
    }

    if (/^---+$/.test(line)) {
      blocos.push({ tipo: "divider" });
      i += 1;
      continue;
    }

    if (line.startsWith("### ")) {
      blocos.push({ tipo: "heading_3", texto: line.slice(4).trim() });
      i += 1;
      continue;
    }
    if (line.startsWith("## ")) {
      blocos.push({ tipo: "heading_2", texto: line.slice(3).trim() });
      i += 1;
      continue;
    }
    if (line.startsWith("# ")) {
      blocos.push({ tipo: "heading_1", texto: line.slice(2).trim() });
      i += 1;
      continue;
    }

    const doubleAnchorMatch = line.match(/^\[\[(IMG_\d+)\]\]$/i);
    if (doubleAnchorMatch) {
      blocos.push({ tipo: "image_anchor", ref: doubleAnchorMatch[1].toUpperCase() });
      i += 1;
      continue;
    }

    const imgMatch = line.match(/^!\[([^\]]*)\]\(([^)]+)\)$/);
    if (imgMatch) {
      blocos.push({ tipo: "image_anchor", ref: imgMatch[1] || "IMG", caption: imgMatch[1] || "" });
      i += 1;
      continue;
    }

    const anchorMatch = line.match(/^\[(?:IMG|IMAGEM):\s*([^\]]+)\]$/i);
    if (anchorMatch) {
      blocos.push({ tipo: "image_anchor", ref: anchorMatch[1].trim() });
      i += 1;
      continue;
    }

    if (line.startsWith("<details>") || line.startsWith("<details ")) {
      let summary = "Detalhes";
      const bodyLines: string[] = [];
      i += 1;
      while (i < lines.length) {
        const cur = lines[i].trim();
        if (cur === "</details>") {
          i += 1;
          break;
        }
        const sumMatch = cur.match(/^<summary>(.*)<\/summary>$/i);
        if (sumMatch) {
          summary = sumMatch[1].trim();
        } else if (cur) {
          bodyLines.push(cur);
        }
        i += 1;
      }
      blocos.push({
        tipo: "toggle",
        titulo: summary,
        texto: bodyLines.join("\n"),
      });
      continue;
    }

    if (line.startsWith("|") && line.endsWith("|")) {
      const tableRows: string[][] = [];
      while (i < lines.length) {
        const tLine = lines[i].trim();
        if (!tLine.startsWith("|")) break;
        if (/^\|[\s:-]+\|/.test(tLine) && !/[a-zA-Z0-9À-ÿ]/.test(tLine)) {
          i += 1;
          continue;
        }
        const cells = tLine
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
        tableRows.push(cells);
        i += 1;
      }
      if (tableRows.length > 0) {
        blocos.push({ tipo: "table", linhas: tableRows });
      }
      continue;
    }

    if (/^[-*+]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        const indent = lines[i].match(/^(\s*)/)?.[1].length ?? 0;
        const prefix = indent >= 2 ? "  ".repeat(Math.floor(indent / 2)) : "";
        items.push(prefix + lines[i].trim().replace(/^[-*+]\s+/, ""));
        i += 1;
      }
      blocos.push({ tipo: "bulleted_list", itens: items });
      continue;
    }

    if (/^\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        const indent = lines[i].match(/^(\s*)/)?.[1].length ?? 0;
        const prefix = indent >= 2 ? "  ".repeat(Math.floor(indent / 2)) : "";
        items.push(prefix + lines[i].trim().replace(/^\d+\.\s+/, ""));
        i += 1;
      }
      blocos.push({ tipo: "numbered_list", itens: items });
      continue;
    }

    if (line.startsWith("> ")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith("> ")) {
        quoteLines.push(lines[i].trim().slice(2));
        i += 1;
      }
      blocos.push({ tipo: "callout", cor: "gray_background", texto: quoteLines.join("\n") });
      continue;
    }

    blocos.push({ tipo: "paragraph", texto: line });
    i += 1;
  }

  return { titulo: title || "Resumo Original", blocos };
}

export function NotionPage({ dark = false, focusMode = false, defaultParent, onSubChange, onSendToAnki }: Props) {
  const initialLive = useRef(loadSavedLive());
  const actionLockRef = useRef(false);
  const [showOriginal, setShowOriginal] = useState(true);
  const optAbortRef = useRef<AbortController | null>(null);
  const matAbortRef = useRef<AbortController | null>(null);
  const [sub, setSub] = useState<NotionSub>("live");
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");
  const [createdCopyUrl, setCreatedCopyUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [aiMeta, setAiMeta] = useState<AiMeta | null>(null);
  const [aiBatchSummary, setAiBatchSummary] = useState<string | null>(null);
  const [polishing, setPolishing] = useState(false);
  const [polishNotes, setPolishNotes] = useState<string[]>([]);
  const [parentId, setParentId] = useState(defaultParent);
  const [extraImages, setExtraImages] = useState<Record<string, ExtraImageUpload>>({});
  const [imgCaption, setImgCaption] = useState("");

  // Live
  const [liveView, setLiveView] = useState<"editor" | "history">("editor");
  const [liveCatalog, setLiveCatalog] = useState<LiveDraftRecord[]>(() => loadLiveCatalog());
  const liveCatalogRef = useRef(liveCatalog);
  liveCatalogRef.current = liveCatalog;
  const [activeDraftId, setActiveDraftId] = useState<string>(() => {
    try {
      const savedId = localStorage.getItem(LIVE_ACTIVE_ID_KEY);
      const catalog = loadLiveCatalog();
      if (savedId && catalog.some((d) => d.id === savedId)) return savedId;
      if (catalog.length > 0) return catalog[0].id;
    } catch {
      // ignore
    }
    return generateDraftId();
  });
  const activeCatalogEntry = useMemo(
    () => liveCatalog.find((d) => d.id === activeDraftId) || null,
    [liveCatalog, activeDraftId],
  );
  const [temaAula, setTemaAula] = useState(() => activeCatalogEntry?.title || initialLive.current.tema);
  const [liveArea, setLiveArea] = useState<GrandeArea>(() => activeCatalogEntry?.area || "Clínica Médica");
  const [activeEditorMarkdown, setActiveEditorMarkdown] = useState<string>(
    () => activeCatalogEntry?.editorMarkdown || "",
  );
  const [activeEditorHtml, setActiveEditorHtml] = useState<string>("");
  const [liveEditorText, setLiveEditorText] = useState<string>(() => activeCatalogEntry?.editorMarkdown || "");
  const [hasTopicContent, setHasTopicContent] = useState(() => Boolean(activeCatalogEntry?.editorMarkdown?.trim()));
  const topicoRef = useRef(activeCatalogEntry?.editorMarkdown || "");
  const [composerReset, setComposerReset] = useState(0);
  const [targetHeadingIdx, setTargetHeadingIdx] = useState("auto");
  const [extraInstr, setExtraInstr] = useState("");
  const [liveDoc, setLiveDoc] = useState<NotionDoc | null>(
    () => activeCatalogEntry?.structuredDoc ?? initialLive.current.doc,
  );
  const [liveTouched, setLiveTouched] = useState<number[]>([]);
  const [undoStack, setUndoStack] = useState<NotionDoc[]>([]);
  const [liveSyncStatus, setLiveSyncStatus] = useState<"local" | "saving" | "synced">("local");
  const deviceIdRef = useRef<string>("");
  if (!deviceIdRef.current) {
    try {
      const existing = sessionStorage.getItem("notion_live_device_id");
      if (existing) {
        deviceIdRef.current = existing;
      } else {
        const generated =
          typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
            ? crypto.randomUUID()
            : `dev_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
        sessionStorage.setItem("notion_live_device_id", generated);
        deviceIdRef.current = generated;
      }
    } catch {
      deviceIdRef.current = `dev_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
    }
  }
  const isApplyingRemoteUpdateRef = useRef(false);
  const isSyncingRef = useRef(false);
  const lastAutoSyncAtRef = useRef(0);
  const lastLocalEditAtRef = useRef<number>(0);
  const pendingRemoteTimerRef = useRef<number | null>(null);
  const latestDraftStateRef = useRef({
    activeDraftId: "",
    temaAula: "",
    liveArea: "",
    liveEditorText: "",
    liveDoc: null as NotionDoc | null,
    hasDirty: false,
  });
  const [livePreviewOpen, setLivePreviewOpen] = useState<boolean>(() => {
    try {
      const saved = localStorage.getItem("notion_live_preview_open");
      return saved === null ? true : saved === "true";
    } catch {
      return true;
    }
  });
  const [liveStats, setLiveStats] = useState<{ words: number; chars: number }>({ words: 0, chars: 0 });

  useEffect(() => {
    try {
      localStorage.setItem("notion_live_preview_open", String(livePreviewOpen));
    } catch {
      // ignore storage errors
    }
  }, [livePreviewOpen]);

  const [liveAutoEnabled, setLiveAutoEnabled] = useState<boolean>(() => {
    try {
      const saved = localStorage.getItem(LIVE_AUTO_KEY);
      return saved === null ? true : saved === "true";
    } catch {
      return true;
    }
  });
  const [liveAutoStatus, setLiveAutoStatus] = useState<{
    state: "idle" | "structuring" | "evaluating" | "updated" | "error";
    label?: string;
  }>({ state: "idle" });

  const initialSectionState = useMemo(() => loadDraftSectionState(activeDraftId), [activeDraftId]);
  const structuredHashesRef = useRef<Record<number, string>>(initialSectionState.hashes);
  const lastEvaluatedSigRef = useRef<string>(initialSectionState.lastPolishSig);
  const autoQueueRunningRef = useRef(false);
  const evalSeqRef = useRef(0);
  const liveDocRef = useRef<NotionDoc | null>(liveDoc);
  const temaAulaRef = useRef(temaAula);
  const extraInstrRef = useRef(extraInstr);

  useEffect(() => {
    liveDocRef.current = liveDoc;
  }, [liveDoc]);

  useEffect(() => {
    temaAulaRef.current = temaAula;
  }, [temaAula]);

  useEffect(() => {
    extraInstrRef.current = extraInstr;
  }, [extraInstr]);

  useEffect(() => {
    structuredHashesRef.current = initialSectionState.hashes;
    lastEvaluatedSigRef.current = initialSectionState.lastPolishSig;
    evalSeqRef.current += 1;
    setLiveAutoStatus({ state: "idle" });
  }, [initialSectionState]);

  useEffect(() => {
    try {
      localStorage.setItem(LIVE_AUTO_KEY, String(liveAutoEnabled));
    } catch {
      // ignore storage errors
    }
  }, [liveAutoEnabled]);

  // Optimize (Biblioteca Visual + Editor focado)
  const [searchQ, setSearchQ] = useState("");
  const [pages, setPages] = useState<NotionPageSummary[]>([]);
  const [currentFolderId, setCurrentFolderId] = useState<string | null>(null);
  const [libraryBooted, setLibraryBooted] = useState(false);
  const [loadingList, setLoadingList] = useState(false);
  const [loadingPageId, setLoadingPageId] = useState<string | null>(null);
  const [wakingNotice, setWakingNotice] = useState(false);
  const [retryAction, setRetryAction] = useState<{ label: string; fn: () => void } | null>(null);
  const [recentPages, setRecentPages] = useState<RecentNotionPage[]>(() => loadRecentNotionPages());
  const [formattedIds, setFormattedIds] = useState<Set<string>>(() => loadFormattedNotionIds());
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [switcherQ, setSwitcherQ] = useState("");
  const switcherRef = useRef<HTMLDivElement | null>(null);
  const basePagesCacheRef = useRef<NotionPageSummary[]>([]);
  const [origPage, setOrigPage] = useState<{
    page_id: string;
    title: string;
    markdown: string;
    media: NotionMediaItem[];
    child_pages?: NotionChildPageRef[];
    sections?: Array<{ index: number; title: string; text: string; chars: number }>;
    unsupported_blocks: Array<{ id: string; type: string }>;
    can_replace_original: boolean;
  } | null>(null);
  const [optInstr, setOptInstr] = useState("");
  const [optChunks, setOptChunks] = useState<Array<{ index: number; title: string; text: string; chars: number }>>([]);
  const [optSelected, setOptSelected] = useState<number[]>([]);
  const [optProgress, setOptProgress] = useState<
    Array<{ index: number; title: string; status: "pending" | "running" | "done" | "error" }>
  >([]);
  const [optSectionResults, setOptSectionResults] = useState<
    Record<number, { section_title: string; blocos: NotionDoc["blocos"]; correcoes_tecnicas?: string[] }>
  >({});
  const [optConsolidating, setOptConsolidating] = useState(false);
  const [optDoc, setOptDoc] = useState<NotionDoc | null>(null);
  const [optUndo, setOptUndo] = useState<NotionDoc | null>(null);
  const [optAudit, setOptAudit] = useState<Record<string, number>>({});
  const [confirmReplace, setConfirmReplace] = useState(false);

  // Material
  const [matTema, setMatTema] = useState("");
  const [matText, setMatText] = useState("");
  const [matInstr, setMatInstr] = useState("");
  const [matChunks, setMatChunks] = useState<Array<{ index: number; title: string; text: string; chars: number }>>([]);
  const [matFileName, setMatFileName] = useState("");
  const [matSelected, setMatSelected] = useState<number[]>([]);
  const [matProgress, setMatProgress] = useState<
    Array<{ index: number; title: string; status: "pending" | "running" | "done" | "error" }>
  >([]);
  const [matSectionResults, setMatSectionResults] = useState<
    Record<number, { section_title: string; blocos: NotionDoc["blocos"]; correcoes_tecnicas?: string[] }>
  >({});
  const [matConsolidating, setMatConsolidating] = useState(false);
  const [matDoc, setMatDoc] = useState<NotionDoc | null>(null);
  const [matUndo, setMatUndo] = useState<NotionDoc | null>(null);

  useEffect(() => {
    try {
      localStorage.setItem(LIVE_STATE_KEY, JSON.stringify({ tema: temaAula, doc: liveDoc }));
      localStorage.setItem(LIVE_ACTIVE_ID_KEY, activeDraftId);
    } catch {
      // ignora quota
    }
  }, [temaAula, liveDoc, activeDraftId]);

  const applyRemoteDraftIfNewer = useCallback(
    (remote: {
      id?: string;
      titulo?: string;
      area?: string;
      editor_markdown?: string;
      structured_doc?: NotionDoc;
      updated_at?: string;
      doc?: NotionDoc;
    }) => {
      const remoteId = remote.id || "";
      if (!remoteId || remoteId !== latestDraftStateRef.current.activeDraftId) return;
      const remoteUpdatedAt = remote.updated_at || "";
      const localRecord = liveCatalogRef.current.find((d) => d.id === remoteId);
      const localUpdatedAt = localRecord?.updatedAt || "";
      if (remoteUpdatedAt && localUpdatedAt && remoteUpdatedAt <= localUpdatedAt) return;

      const applyNow = () => {
        isApplyingRemoteUpdateRef.current = true;
        window.setTimeout(() => {
          isApplyingRemoteUpdateRef.current = false;
        }, 200);
        const nextTitle = remote.titulo || remote.doc?.titulo || "";
        if (nextTitle) setTemaAula(nextTitle);
        if (remote.area !== undefined) setLiveArea(remote.area as GrandeArea);
        if (remote.editor_markdown !== undefined) setLiveEditorText(remote.editor_markdown);
        if (remote.structured_doc !== undefined) setLiveDoc(remote.structured_doc || null);
        latestDraftStateRef.current.hasDirty = false;
        setLiveSyncStatus("synced");
      };

      const msSinceEdit = Date.now() - lastLocalEditAtRef.current;
      if (msSinceEdit < 1500) {
        if (pendingRemoteTimerRef.current) window.clearTimeout(pendingRemoteTimerRef.current);
        pendingRemoteTimerRef.current = window.setTimeout(() => {
          pendingRemoteTimerRef.current = null;
          applyNow();
        }, 1500);
      } else {
        applyNow();
      }
    },
    [],
  );

  const syncLiveDraftsFromCloud = useCallback(
    async (automatic = false) => {
      if (isSyncingRef.current) return;
      if (automatic) {
        const now = Date.now();
        if (now - lastAutoSyncAtRef.current < 10000) return;
        lastAutoSyncAtRef.current = now;
      }
      isSyncingRef.current = true;
      try {
        const res = await api.notionDrafts();
        const cloudDrafts = res.drafts || [];
        setLiveCatalog((prev) => {
          const merged = mergeDraftCatalogs(prev, cloudDrafts);
          saveLiveCatalog(merged);
          return merged;
        });
        const activeRemote = cloudDrafts.find((d) => d.id === latestDraftStateRef.current.activeDraftId);
        if (activeRemote) {
          applyRemoteDraftIfNewer(activeRemote);
        }
      } catch {
        // Offline or auth not ready: keep local catalog intact
      } finally {
        isSyncingRef.current = false;
      }
    },
    [applyRemoteDraftIfNewer],
  );

  useEffect(() => {
    syncLiveDraftsFromCloud();
    const onFocus = () => syncLiveDraftsFromCloud(true);
    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        syncLiveDraftsFromCloud(true);
      }
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [syncLiveDraftsFromCloud]);

  useEffect(() => {
    if (sub !== "live") return;
    const es = new EventSource(api.liveDraftsEventsUrl());
    es.onmessage = (ev) => {
      try {
        const payload = JSON.parse(ev.data) as {
          type?: string;
          device_id?: string;
          id?: string;
          draft?: {
            id?: string;
            titulo: string;
            area?: string;
            atualizado_em: string;
            created_at?: string;
            updated_at?: string;
            editor_markdown?: string;
            structured_doc?: NotionDoc;
            doc: NotionDoc;
          };
        };
        if (payload.device_id === deviceIdRef.current) return;
        if (payload.type === "draft_updated" && payload.draft) {
          const remoteDraft = payload.draft;
          setLiveCatalog((prev) => {
            const merged = mergeDraftCatalogs(prev, [remoteDraft]);
            saveLiveCatalog(merged);
            return merged;
          });
          applyRemoteDraftIfNewer(remoteDraft);
        } else if (payload.type === "draft_deleted" && payload.id) {
          const deletedId = payload.id;
          setLiveCatalog((prev) => {
            const next = prev.filter((d) => d.id !== deletedId);
            saveLiveCatalog(next);
            return next;
          });
        }
      } catch {
        // Ignore malformed SSE payload
      }
    };
    return () => {
      es.close();
    };
  }, [sub, applyRemoteDraftIfNewer]);

  useEffect(() => {
    latestDraftStateRef.current = {
      ...latestDraftStateRef.current,
      activeDraftId,
      temaAula,
      liveArea,
      liveEditorText,
      liveDoc,
    };

    if (isApplyingRemoteUpdateRef.current) {
      return;
    }

    const hasAnyContent = Boolean(temaAula.trim() || liveEditorText.trim() || liveDoc);
    if (!hasAnyContent) return;

    lastLocalEditAtRef.current = Date.now();
    latestDraftStateRef.current.hasDirty = true;

    const nowIso = new Date().toISOString();
    setLiveCatalog((prev) => {
      const existing = prev.find((d) => d.id === activeDraftId);
      const updatedRecord: LiveDraftRecord = {
        id: activeDraftId,
        title: temaAula.trim() || liveDoc?.titulo || "Sem título",
        area: liveArea,
        editorMarkdown: liveEditorText,
        structuredDoc: liveDoc,
        createdAt: existing?.createdAt || nowIso,
        updatedAt: nowIso,
      };
      const next = [updatedRecord, ...prev.filter((d) => d.id !== activeDraftId)];
      saveLiveCatalog(next);
      return next;
    });

    setLiveSyncStatus("saving");
    const timer = window.setTimeout(() => {
      const docToSync: NotionDoc = liveDoc ?? {
        titulo: temaAula.trim() || "Sem título",
        blocos: [],
      };
      api
        .notionSaveDraft(docToSync, {
          id: activeDraftId,
          area: liveArea,
          editor_markdown: liveEditorText,
          structured_doc: liveDoc,
          updated_at: nowIso,
          deviceId: deviceIdRef.current,
        })
        .then(() => {
          latestDraftStateRef.current.hasDirty = false;
          setLiveSyncStatus("synced");
        })
        .catch(() => setLiveSyncStatus("local"));
    }, 800);

    return () => window.clearTimeout(timer);
  }, [activeDraftId, temaAula, liveArea, liveEditorText, liveDoc]);

  useEffect(() => {
    const flushOnExit = () => {
      const s = latestDraftStateRef.current;
      if (!s.hasDirty) return;
      const hasAnyContent = Boolean(s.temaAula.trim() || s.liveEditorText.trim() || s.liveDoc);
      if (!hasAnyContent) return;
      s.hasDirty = false;
      const docToSync: NotionDoc = s.liveDoc ?? {
        titulo: s.temaAula.trim() || "Sem título",
        blocos: [],
      };
      api
        .notionSaveDraft(docToSync, {
          id: s.activeDraftId,
          area: s.liveArea,
          editor_markdown: s.liveEditorText,
          structured_doc: s.liveDoc,
          updated_at: new Date().toISOString(),
          deviceId: deviceIdRef.current,
          keepalive: true,
        })
        .catch(() => {});
    };
    const onVisibilityHide = () => {
      if (document.visibilityState === "hidden") flushOnExit();
    };
    document.addEventListener("visibilitychange", onVisibilityHide);
    window.addEventListener("pagehide", flushOnExit);
    return () => {
      document.removeEventListener("visibilitychange", onVisibilityHide);
      window.removeEventListener("pagehide", flushOnExit);
    };
  }, []);

  useEffect(() => {
    if (!loadingPageId && !loadingList) {
      setWakingNotice(false);
      return;
    }
    const timer = window.setTimeout(() => setWakingNotice(true), 3000);
    return () => window.clearTimeout(timer);
  }, [loadingPageId, loadingList]);

  const fetchNotionLibrary = useCallback(async (q: string) => {
    setLoadingList(true);
    setError("");
    setRetryAction(null);
    try {
      const r = await api.notionSearch(q, 100);
      setPages(r.pages);
      if (!q.trim()) {
        basePagesCacheRef.current = r.pages;
      }
    } catch (e) {
      const msg = isTransientNetworkError(e)
        ? `${(e as Error).message} Se o servidor do Render estiver acordando, aguarde alguns segundos e clique em Tentar novamente.`
        : (e as Error).message;
      setError(msg);
      setRetryAction({ label: "Tentar novamente", fn: () => void fetchNotionLibrary(q) });
    } finally {
      setLoadingList(false);
    }
  }, []);

  // A listagem inicial da biblioteca usa /api/notion/children dentro de NotionLibraryBrowser.

  useEffect(() => {
    if (!switcherOpen) return;
    const onDown = (e: MouseEvent) => {
      if (switcherRef.current && !switcherRef.current.contains(e.target as Node)) {
        setSwitcherOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSwitcherOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [switcherOpen]);

  const handleSearchQueryChange = (q: string) => {
    setSearchQ(q);
    if (!q.trim() && basePagesCacheRef.current.length > 0) {
      setPages(basePagesCacheRef.current);
    }
  };

  const changeSub = (next: NotionSub) => {
    setError("");
    setOkMsg("");
    setRetryAction(null);
    setSub(next);
    onSubChange(next);
  };

  const clearFeedback = () => {
    setError("");
    setOkMsg("");
    setRetryAction(null);
  };

  /** Registra provedor/modelo/tempo da resposta de IA e devolve o rótulo para o toast. */
  function aiLabel(env: Parameters<typeof extractAiMeta>[0]): string {
    const m = extractAiMeta(env);
    if (m) {
      setAiMeta(m);
      setAiBatchSummary(null);
    }
    const l = formatAiMeta(m);
    return l ? ` · ${l}` : "";
  }

  const aiLegendText = aiBatchSummary || formatAiMeta(aiMeta);
  const aiLegend = aiLegendText ? (
    <p className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400" title={aiMeta?.fallback_used ? "Fallback automático para OpenRouter" : undefined}>
      IA: {aiLegendText}
    </p>
  ) : null;

  async function runGuarded<T>(fn: () => Promise<T>): Promise<T | undefined> {
    if (actionLockRef.current) return undefined;
    actionLockRef.current = true;
    setBusy(true);
    try {
      return await fn();
    } finally {
      actionLockRef.current = false;
      setBusy(false);
    }
  }

  type SectionChunkItem = { index: number; title: string; text: string; chars?: number };
  type SectionResultItem = { section_title: string; blocos: NotionDoc["blocos"]; correcoes_tecnicas?: string[] };
  type ProgressItem = { index: number; title: string; status: "pending" | "running" | "done" | "error" };

  async function runSectionPool(opts: {
    tema: string;
    chosen: SectionChunkItem[];
    toRun: SectionChunkItem[];
    instrucao: string;
    signal: AbortSignal;
    initialResults: Record<number, SectionResultItem>;
    setSectionResults: (v: Record<number, SectionResultItem>) => void;
    setDoc: (v: NotionDoc) => void;
    setProgress: (updater: (prev: ProgressItem[]) => ProgressItem[]) => void;
  }): Promise<{
    resultsMap: Record<number, SectionResultItem>;
    metas: AiMeta[];
    errors: string[];
  }> {
    const CONCURRENCY = 3;
    const resultsMap: Record<number, SectionResultItem> = { ...opts.initialResults };
    const metas: AiMeta[] = [];
    const errors: string[] = [];
    let cursor = 0;

    const buildPreview = (map: Record<number, SectionResultItem>) => {
      const blocos: NotionDoc["blocos"] = [];
      for (const ch of opts.chosen) {
        const s = map[ch.index];
        if (!s) continue;
        if (blocos.length > 0) blocos.push({ tipo: "divider" });
        blocos.push(...(s.blocos || []));
      }
      return blocos;
    };

    const processOne = async (c: (typeof opts.toRun)[number]) => {
      if (opts.signal.aborted) return;
      const origIdx = opts.chosen.findIndex((x) => x.index === c.index);
      opts.setProgress((prev) =>
        prev.map((item) => (item.index === c.index ? { ...item, status: "running" } : item))
      );
      try {
        const secEnv = await api.notionGenerateSection(
          {
            tema: opts.tema,
            section_title: c.title,
            section_text: c.text,
            section_index: Math.max(0, origIdx),
            total_sections: opts.chosen.length,
            instrucao_usuario: opts.instrucao,
          },
          { signal: opts.signal }
        );
        if (opts.signal.aborted) return;
        const m = extractAiMeta(secEnv);
        if (m) metas.push(m);
        const secData = secEnv.dados;
        resultsMap[c.index] = {
          section_title: secData.section_title || c.title,
          blocos: secData.blocos || [],
          correcoes_tecnicas: secData.correcoes_tecnicas || [],
        };
        opts.setSectionResults({ ...resultsMap });
        opts.setDoc({ titulo: opts.tema, blocos: buildPreview(resultsMap) });
        opts.setProgress((prev) =>
          prev.map((item) => (item.index === c.index ? { ...item, status: "done" } : item))
        );
      } catch (err) {
        if ((err as Error)?.name === "AbortError" || opts.signal.aborted) {
          opts.setProgress((prev) =>
            prev.map((item) => (item.index === c.index ? { ...item, status: "error" } : item))
          );
          return;
        }
        errors.push(`${c.title}: ${(err as Error).message}`);
        opts.setProgress((prev) =>
          prev.map((item) => (item.index === c.index ? { ...item, status: "error" } : item))
        );
      }
    };

    const worker = async () => {
      while (cursor < opts.toRun.length) {
        if (opts.signal.aborted) return;
        const c = opts.toRun[cursor];
        cursor += 1;
        await processOne(c);
      }
    };

    if (opts.toRun.length > 1 && !opts.signal.aborted) {
      cursor = 1;
      await processOne(opts.toRun[0]);
    }
    if (cursor < opts.toRun.length && !opts.signal.aborted) {
      await Promise.all(
        Array.from({ length: Math.min(CONCURRENCY, opts.toRun.length - cursor) }, () => worker())
      );
    }
    if (opts.signal.aborted) {
      throw new DOMException("Operação cancelada pelo usuário.", "AbortError");
    }
    return { resultsMap, metas, errors };
  }

  async function openNotionPage(pageOrId: NotionPageSummary | string, refresh = false) {
    const rawId = typeof pageOrId === "string" ? pageOrId.trim() : pageOrId.id;
    if (!rawId) return;
    setLoadingPageId(rawId);
    await runGuarded(async () => {
      clearFeedback();
      try {
        const data = await api.notionReadPage(rawId, refresh);
        setOrigPage(data);
        const secs = Array.isArray(data.sections) ? data.sections : [];
        setOptChunks(secs);
        setOptSelected(secs.map((s) => s.index));
        setOptProgress([]);
        setOptSectionResults({});
        setOptConsolidating(false);
        setOptDoc(null);
        setOptUndo(null);
        setConfirmReplace(false);
        setSwitcherOpen(false);
        setSwitcherQ("");

        const normLoaded = normalizeNotionId(data.page_id);
        const fromList =
          typeof pageOrId !== "string"
            ? pageOrId
            : pages.find((p) => normalizeNotionId(p.id) === normLoaded) ||
              basePagesCacheRef.current.find((p) => normalizeNotionId(p.id) === normLoaded);

        const summaryForRecent: NotionPageSummary = fromList
          ? { ...fromList, id: data.page_id, title: data.title || fromList.title }
          : {
              id: data.page_id,
              title: data.title,
              url: "",
              last_edited_time: new Date().toISOString(),
            };
        setRecentPages(recordRecentNotionPage(summaryForRecent));
        setOkMsg(`Carregada: ${data.title} · ${data.media.length} imagem(ns) protegida(s).`);
      } catch (e) {
        const msg = isTransientNetworkError(e)
          ? `${(e as Error).message} Se o servidor estiver acordando, clique em Tentar novamente.`
          : (e as Error).message;
        setError(msg);
        setRetryAction({
          label: "Tentar novamente",
          fn: () => void openNotionPage(pageOrId, true),
        });
      } finally {
        setLoadingPageId(null);
      }
    });
  }

  const quickSwitchList = useMemo(() => {
    const pool = pages.length > 0 ? pages : recentPages;
    const tree = buildNotionTree(pool, formattedIds);
    const list = switcherQ.trim()
      ? getVisibleNotionNodes(tree, { query: switcherQ, sortBy: "recent" })
      : tree.nodes.filter((n) => !n.isFolder);
    return list.filter((n) => !n.isFolder).slice(0, 12);
  }, [pages, recentPages, formattedIds, switcherQ]);

  const origPageMeta = useMemo(() => {
    if (!origPage) return null;
    const norm = normalizeNotionId(origPage.page_id);
    const match =
      pages.find((p) => normalizeNotionId(p.id) === norm) ||
      recentPages.find((p) => normalizeNotionId(p.id) === norm);
    const parentTitle = match?.parent_title || "";
    const specialty = detectNotionSpecialty(origPage.title, parentTitle);
    return {
      specialty,
      visual: SPECIALTY_VISUALS[specialty],
      moduleBadge: extractModuleBadge(origPage.title),
      parentTitle,
      isFormatted: formattedIds.has(norm),
    };
  }, [origPage, pages, recentPages, formattedIds]);

  const mediaPreviewMap: Record<string, string> = {};
  for (const [k, v] of Object.entries(extraImages)) mediaPreviewMap[k] = v.preview_url;
  if (origPage?.media) {
    for (const m of origPage.media) {
      const ref = m.ref;
      const url = m.url;
      if (ref && url && !mediaPreviewMap[ref]) {
        mediaPreviewMap[ref] = url;
      }
    }
  }

  async function attachImage(file: File | null, targetSetter: (fn: (prev: NotionDoc | null) => NotionDoc | null) => void) {
    if (!file) return;
    clearFeedback();
    if (file.size > MAX_IMG_BYTES) {
      setError("Imagem excede 5 MiB (limite do plano gratuito do Notion).");
      return;
    }
    const b64 = await fileToBase64(file);
    const ref = `IMG_NEW_${Object.keys(extraImages).length + 1}`;
    const preview_url = URL.createObjectURL(file);
    const filename = file.name || `slide_${ref.toLowerCase()}.png`;
    setExtraImages((prev) => ({
      ...prev,
      [ref]: { filename, data_b64: b64, content_type: file.type || "image/png", caption: imgCaption.trim(), preview_url },
    }));
    targetSetter((prev) => {
      const base: NotionDoc = prev || { titulo: temaAula.trim() || "Resumo de Aula", blocos: [{ tipo: "toc" }] };
      return { ...base, blocos: [...base.blocos, { tipo: "image_anchor", ref, caption: imgCaption.trim() }] };
    });
    setImgCaption("");
    setOkMsg(`Imagem [${ref}] anexada ao resumo (será enviada ao publicar no Notion).`);
  }

  async function handlePolishDoc(source: NotionSub) {
    const target = source === "live" ? liveDoc : source === "optimize" ? optDoc : matDoc;
    if (!target || actionLockRef.current || polishing) return;
    actionLockRef.current = true;
    clearFeedback();
    setPolishing(true);
    try {
      const foco = source === "live" ? extraInstr : source === "optimize" ? optInstr : matInstr;
      const env = await api.notionPolish({
        doc: target,
        foco_estetico: foco,
        media_items: source === "optimize" ? origPage?.media || [] : [],
      });
      if (source === "live") {
        setUndoStack((prev) => [...prev.slice(-14), structuredClone(target)]);
        setLiveDoc(env.dados.doc);
        setLiveTouched([]);
      } else if (source === "optimize") {
        setOptUndo(structuredClone(target));
        setOptDoc(env.dados.doc);
        setOptAudit(env.dados.audit || {});
      } else {
        setMatUndo(structuredClone(target));
        setMatDoc(env.dados.doc);
      }
      const notes = [...(env.dados.melhorias_aplicadas || []), ...env.avisos];
      setPolishNotes(notes);
      const st = env.dados.stats;
      setOkMsg(`Conferência concluída · ${st.blocos_antes} → ${st.blocos_depois} blocos${aiLabel(env)}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      actionLockRef.current = false;
      setPolishing(false);
    }
  }

  async function publishNew(doc: NotionDoc) {
    await runGuarded(async () => {
      clearFeedback();
      setCreatedCopyUrl("");
      try {
        const created = await api.notionPublishNew(parentId, doc, extraImages);
        setCreatedCopyUrl(created.url || "");
        const countInfo = typeof created.blocks_written === "number" ? ` (${created.blocks_written} blocos)` : "";
        setOkMsg(`Cópia criada no Notion${countInfo}.`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  function sanitizeFilename(name: string): string {
    return (name || "resumo")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-zA-Z0-9_-]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 80) || "resumo";
  }

  function downloadMarkdown(doc: NotionDoc) {
    const md = docToMarkdown(doc);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${sanitizeFilename(doc.titulo || "resumo")}.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  async function downloadPdf(doc: NotionDoc) {
    await runGuarded(async () => {
      clearFeedback();
      try {
        const title = doc.titulo || "Resumo Médico";
        const md = docToMarkdown(doc);
        const blob = await api.notionExportPdf(title, md);
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${sanitizeFilename(title)}.pdf`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function saveDraft(doc: NotionDoc) {
    await runGuarded(async () => {
      clearFeedback();
      try {
        await api.notionSaveDraft(doc);
        setOkMsg("Rascunho salvo na nuvem.");
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  const liveHeadings = (liveDoc?.blocos || [])
    .map((b, idx) => ({ idx, tipo: String(b.tipo || "").toLowerCase(), texto: String(b.texto || "").trim() }))
    .filter((h) => ["h1", "heading_1", "h2", "heading_2", "h3", "heading_3"].includes(h.tipo) && h.texto);

  async function handleAddLiveTopic(serializedOverride?: string) {
    const payload = (serializedOverride ?? topicoRef.current).trim();
    if (!payload || actionLockRef.current || polishing) return;
    await runGuarded(async () => {
      clearFeedback();
      const directives: string[] = [
        "Respeite fielmente qualquer bloco explícito marcado pelo aluno ([BLOCO TABELA], [BLOCO 2 COLUNAS], [BLOCO CALLOUT], [BLOCO FLUXOGRAMA]) e suas cores semânticas, refinando redação e organização no padrão estruturado.",
      ];
      if (targetHeadingIdx !== "auto") {
        const chosen = liveHeadings.find((h) => String(h.idx) === targetHeadingIdx);
        if (chosen) directives.push(`Posicionar ou reorganizar dentro da seção [${chosen.idx}] "${chosen.texto}".`);
      }
      if (extraInstr.trim()) directives.push(extraInstr.trim());

      try {
        const env = await api.notionLiveStep({
          current_doc: liveDoc,
          tema_aula: temaAula,
          novo_topico: payload,
          instrucao_extra: directives.join(" "),
        });
        if (liveDoc) setUndoStack((prev) => [...prev.slice(-14), structuredClone(liveDoc)]);
        evalSeqRef.current += 1;
        setLiveDoc(env.dados.doc);
        setLiveTouched(env.dados.touched_indices || []);
        setExtraInstr("");
        setTargetHeadingIdx("auto");
        if (env.telemetria.model) setOkMsg(`Organizado no resumo${aiLabel(env)}`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  const runSilentLiveEvaluation = useCallback(
    async (sig: string, draftId: string) => {
      const target = liveDocRef.current;
      if (!target) return;
      const mySeq = ++evalSeqRef.current;
      setLiveAutoStatus({ state: "evaluating" });
      try {
        const env = await api.notionPolish({
          doc: target,
          foco_estetico: extraInstrRef.current,
          media_items: [],
        });
        if (mySeq !== evalSeqRef.current) return;
        liveDocRef.current = env.dados.doc;
        setLiveDoc(env.dados.doc);
        setLiveTouched([]);
        lastEvaluatedSigRef.current = sig;
        saveDraftSectionState(draftId, {
          hashes: structuredHashesRef.current,
          lastPolishSig: sig,
        });
        setLiveAutoStatus({ state: "updated" });
      } catch {
        if (mySeq === evalSeqRef.current) {
          setLiveAutoStatus({ state: "idle" });
        }
      }
    },
    [],
  );

  const runAutoSectionQueue = useCallback(async () => {
    if (autoQueueRunningRef.current || actionLockRef.current || polishing) return;
    if (!liveAutoEnabled || sub !== "live" || liveView !== "editor") return;

    const draftId = activeDraftId;
    const sections = splitLiveMarkdownSections(topicoRef.current);
    const eligible = getEligibleAutoSections(sections, structuredHashesRef.current);
    if (eligible.length === 0) return;

    autoQueueRunningRef.current = true;
    let structuredAny = false;

    try {
      for (const sec of eligible) {
        if (!liveAutoEnabled) break;
        evalSeqRef.current += 1;
        setLiveAutoStatus({ state: "structuring", label: sec.heading });

        const priorTitles = sections
          .slice(0, sec.index)
          .map((s) => s.heading)
          .filter(Boolean);
        const directives: string[] = [
          "Respeite fielmente qualquer bloco explícito marcado pelo aluno ([BLOCO TABELA], [BLOCO 2 COLUNAS], [BLOCO CALLOUT], [BLOCO FLUXOGRAMA]) e suas cores semânticas, refinando redação e organização no padrão estruturado.",
        ];
        if (priorTitles.length > 0) {
          directives.push(
            `Títulos já presentes no documento: ${priorTitles.join(" | ")}. Mantenha coerência hierárquica e evite repetição.`,
          );
        }

        const env = await api.notionLiveStep({
          current_doc: liveDocRef.current,
          tema_aula: temaAulaRef.current,
          novo_topico: sec.raw,
          instrucao_extra: directives.join(" "),
        });

        liveDocRef.current = env.dados.doc;
        setLiveDoc(env.dados.doc);
        setLiveTouched(env.dados.touched_indices || []);

        structuredHashesRef.current = {
          ...structuredHashesRef.current,
          [sec.index]: sec.contentHash,
        };
        saveDraftSectionState(draftId, {
          hashes: structuredHashesRef.current,
          lastPolishSig: lastEvaluatedSigRef.current,
        });
        structuredAny = true;
      }

      if (structuredAny) {
        const hashEntries = Object.entries(structuredHashesRef.current).sort(
          ([a], [b]) => Number(a) - Number(b),
        );
        const currentSig = hashEntries.map(([k, v]) => `${k}:${v}`).join("|");
        if (hashEntries.length >= 2 && currentSig !== lastEvaluatedSigRef.current) {
          await runSilentLiveEvaluation(currentSig, draftId);
        } else {
          setLiveAutoStatus({ state: "updated" });
        }
      }
    } catch {
      setLiveAutoStatus({ state: "error" });
    } finally {
      autoQueueRunningRef.current = false;
    }
  }, [activeDraftId, liveAutoEnabled, liveView, polishing, runSilentLiveEvaluation, sub]);

  useEffect(() => {
    if (sub !== "live" || liveView !== "editor" || !liveAutoEnabled) return;
    const timer = window.setTimeout(() => {
      void runAutoSectionQueue();
    }, 1200);
    return () => window.clearTimeout(timer);
  }, [liveEditorText, liveAutoEnabled, sub, liveView, activeDraftId, runAutoSectionQueue]);

  const cardSurface =
    "border-slate-200 bg-white text-slate-900 dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22] dark:text-[#F0F6FC]";
  const inputSurface =
    "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none dark:border-[rgba(240,246,252,0.14)] dark:bg-[#0D1117] dark:text-[#F0F6FC] dark:placeholder:text-[#7D8590] dark:focus:border-sky-400";
  const subtleBtn =
    "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-[rgba(240,246,252,0.14)] dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:hover:bg-slate-700";

  return (
    <div className={sub === "live" ? (focusMode ? "mx-auto w-full" : "mx-auto w-full sm:w-[96%] max-w-[1680px]") : ""}>
      {!focusMode && (
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 sm:mb-4 sm:gap-3">
          <div>
            <h1 className="text-base font-bold tracking-tight text-slate-950 sm:text-xl dark:text-[#F0F6FC]">Notion Studio</h1>
            <p className="hidden text-xs text-[#475569] sm:block dark:text-[#CBD5E1]">
              Resumos estruturados, editor contínuo e auditoria
            </p>
          </div>
          <div className="flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1 shadow-2xs dark:border-[rgba(240,246,252,0.12)] dark:bg-[#161B22]">
            {(
              [
                ["live", "Ao vivo"],
                ["optimize", "Editar / Otimizar"],
                ["material", "Novo (Tema / PDF)"],
              ] as Array<[NotionSub, string]>
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => changeSub(id)}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition sm:px-3 ${
                  sub === id
                    ? "bg-slate-900 text-white dark:bg-sky-600 dark:text-white"
                    : "text-slate-600 hover:bg-slate-100 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      {wakingNotice && (loadingPageId || loadingList) && (
        <div className="mb-4 flex items-center gap-2 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-xs text-sky-900 dark:border-sky-500/35 dark:bg-sky-950/45 dark:text-sky-200">
          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-sky-600 dark:text-sky-400" />
          <span>Conectando ao Notion (se o servidor estiver acordando, pode levar até 60s)...</span>
        </div>
      )}
      {error && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800 dark:border-red-500/35 dark:bg-red-950/50 dark:text-red-200">
          <span className="min-w-0 flex-1">{error}</span>
          <div className="flex shrink-0 items-center gap-2">
            {retryAction && (
              <button
                type="button"
                onClick={retryAction.fn}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-red-300 bg-white px-3 py-1 font-semibold text-red-800 transition hover:bg-red-100 dark:border-red-500/40 dark:bg-red-950/80 dark:text-red-100 dark:hover:bg-red-900"
              >
                <RefreshCw className="h-3 w-3" />
                <span>{retryAction.label}</span>
              </button>
            )}
            <button
              type="button"
              onClick={clearFeedback}
              title="Fechar aviso"
              aria-label="Fechar aviso"
              className="rounded-md p-1 text-red-700 transition hover:bg-red-100 dark:text-red-300 dark:hover:bg-red-900/60"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
      {okMsg && (
        <div className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-950/45 dark:text-emerald-200">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
          <span>
            {okMsg}
            {createdCopyUrl && (
              <a
                href={createdCopyUrl}
                target="_blank"
                rel="noreferrer"
                className="ml-2 underline font-semibold hover:opacity-80"
              >
                Abrir cópia no Notion
              </a>
            )}
          </span>
        </div>
      )}
      {polishNotes.length > 0 && (
        <div className="mb-4 rounded-xl border border-indigo-200 bg-indigo-50/75 px-4 py-3 text-xs text-indigo-950 dark:border-indigo-500/35 dark:bg-indigo-950/45 dark:text-indigo-100">
          <div className="flex items-center justify-between gap-2 font-semibold">
            <span className="inline-flex items-center gap-1.5 tabular-nums">
              <Wand2 className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
              Ajustes aplicados pela 2ª camada ({polishNotes.length})
            </span>
            <button type="button" onClick={() => setPolishNotes([])} className="rounded p-0.5 hover:bg-indigo-500/20">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <ul className="mt-1.5 list-disc space-y-0.5 pl-5 opacity-90">
            {polishNotes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </div>
      )}

      {sub === "live" && (
        <div className={`rounded-2xl bg-[#F1F5F9] dark:bg-transparent dark:p-0 ${focusMode ? "p-1.5 sm:p-2" : "p-2 sm:p-4"}`}>
          {/* Navegação da aba Ao vivo: Editor | Resumos anteriores (N) + Modo Foco */}
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex rounded-xl border border-[#CBD5E1] bg-white p-1 shadow-2xs dark:border-[#334155] dark:bg-[#111827]">
              <button
                type="button"
                onClick={() => setLiveView("editor")}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  liveView === "editor"
                    ? "bg-blue-600 text-white shadow-xs"
                    : "text-[#475569] hover:text-[#0F172A] dark:text-[#CBD5E1] dark:hover:text-white"
                }`}
              >
                Editor
              </button>
              <button
                type="button"
                onClick={() => setLiveView("history")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  liveView === "history"
                    ? "bg-blue-600 text-white shadow-xs"
                    : "text-[#475569] hover:text-[#0F172A] dark:text-[#CBD5E1] dark:hover:text-white"
                }`}
              >
                <FolderOpen className="h-3.5 w-3.5" />
                <span>Resumos anteriores</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold tabular-nums ${
                    liveView === "history"
                      ? "bg-blue-500 text-white"
                      : "bg-slate-200 text-[#334155] dark:bg-slate-700 dark:text-[#CBD5E1]"
                  }`}
                >
                  {liveCatalog.length}
                </span>
              </button>
            </div>

            {liveView === "editor" && !livePreviewOpen && (
              <button
                type="button"
                onClick={() => setLivePreviewOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-semibold text-[#334155] shadow-2xs transition hover:bg-slate-50 dark:border-[#334155] dark:bg-[#111827] dark:text-[#CBD5E1] dark:hover:bg-slate-800"
              >
                <PanelRightOpen className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
                <span>Preview</span>
              </button>
            )}
          </div>

          {liveView === "history" ? (
            <LiveDraftsLibrary
              drafts={liveCatalog}
              activeDraftId={activeDraftId}
              onSelectDraft={(draft) => {
                setActiveDraftId(draft.id);
                setTemaAula(draft.title === "Sem título" ? "" : draft.title);
                setLiveArea(draft.area);
                setActiveEditorMarkdown(draft.editorMarkdown);
                setActiveEditorHtml("");
                setLiveEditorText(draft.editorMarkdown);
                topicoRef.current = draft.editorMarkdown;
                setHasTopicContent(Boolean(draft.editorMarkdown.trim()));
                setLiveDoc(draft.structuredDoc);
                setUndoStack([]);
                setLiveTouched([]);
                setComposerReset((n) => n + 1);
                setLiveView("editor");
              }}
              onDeleteDraft={(id) => {
                setLiveCatalog((prev) => {
                  const next = prev.filter((d) => d.id !== id);
                  saveLiveCatalog(next);
                  return next;
                });
                if (id === activeDraftId) {
                  const newId = generateDraftId();
                  setActiveDraftId(newId);
                  setTemaAula("");
                  setLiveArea("Clínica Médica");
                  setActiveEditorMarkdown("");
                  setLiveEditorText("");
                  topicoRef.current = "";
                  setHasTopicContent(false);
                  setLiveDoc(null);
                  setUndoStack([]);
                  setLiveTouched([]);
                  setComposerReset((n) => n + 1);
                }
                api.notionDeleteDraft(id, deviceIdRef.current).catch(() => {});
              }}
            />
          ) : (
          <div
            className={`grid grid-cols-1 items-start gap-5 ${
              livePreviewOpen ? "lg:grid-cols-[minmax(0,1.85fr)_minmax(340px,1fr)]" : "lg:grid-cols-1"
            }`}
          >
            {/* Coluna esquerda: Folha contínua limpa (Editor) */}
            <div className="space-y-3">
              <div className="rounded-2xl border border-[#CBD5E1] bg-white p-5 sm:p-6 shadow-sm dark:border-[#334155] dark:bg-[#111827]">
                {/* Título grande + seletor discreto de Grande Área */}
                <div className="mb-3 flex flex-col gap-2 border-b border-slate-200 pb-2 sm:flex-row sm:items-center sm:justify-between dark:border-[#334155]">
                  <input
                    className="w-full bg-transparent text-2xl font-bold tracking-tight text-[#0F172A] placeholder:text-slate-400 focus:outline-none dark:text-[#F8FAFC] dark:placeholder:text-slate-500"
                    value={temaAula}
                    onChange={(e) => setTemaAula(e.target.value)}
                    placeholder="Título"
                  />
                  <select
                    aria-label="Grande Área"
                    value={liveArea}
                    onChange={(e) => setLiveArea(e.target.value as GrandeArea)}
                    className="shrink-0 rounded-lg border border-[#CBD5E1] bg-slate-50 px-2.5 py-1 text-xs font-semibold text-[#334155] focus:border-blue-600 focus:outline-none dark:border-[#334155] dark:bg-[#0D1117] dark:text-[#CBD5E1] dark:focus:border-blue-400"
                  >
                    {GRANDE_AREAS.map((area) => (
                      <option key={area} value={area} className="bg-white text-slate-900 dark:bg-[#111827] dark:text-[#F8FAFC]">
                        {area}
                      </option>
                    ))}
                  </select>
                </div>

                {liveHeadings.length > 0 && (
                  <div className="mb-3 flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-[#475569] dark:text-[#CBD5E1]">Onde encaixar:</span>
                    <select
                      className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1 text-xs font-medium text-[#334155] focus:border-blue-600 focus:outline-none dark:border-[#334155] dark:bg-[#0D1117] dark:text-[#CBD5E1] dark:focus:border-blue-400"
                      value={targetHeadingIdx}
                      onChange={(e) => setTargetHeadingIdx(e.target.value)}
                    >
                      <option value="auto" className="bg-white text-slate-900 dark:bg-[#111827] dark:text-[#F8FAFC]">
                        Automático (IA decide o melhor lugar ou funde seções)
                      </option>
                      {liveHeadings.map((h) => (
                        <option key={h.idx} value={String(h.idx)} className="bg-white text-slate-900 dark:bg-[#111827] dark:text-[#F8FAFC]">
                          Na seção: {h.texto}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div className="min-h-[62vh]">
                  <NotionLiveEditor
                    key={activeDraftId}
                    dark={dark}
                    resetSignal={composerReset}
                    storageKey={`${COMPOSER_DRAFT_KEY}_${activeDraftId}`}
                    initialMarkdown={activeEditorMarkdown}
                    initialHtml={activeEditorHtml}
                    onChange={(ser, has, html) => {
                      topicoRef.current = ser;
                      setLiveEditorText(ser);
                      setActiveEditorHtml(html || "");
                      setHasTopicContent(has);
                      const trimmed = ser.trim();
                      const words = trimmed ? trimmed.split(/\s+/).length : 0;
                      setLiveStats({ words, chars: ser.length });
                    }}
                    onSubmit={(ser) => handleAddLiveTopic(ser)}
                    onPasteImage={(file) => attachImage(file, setLiveDoc)}
                  />
                </div>

                {/* Barra única limpa no rodapé do editor */}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-3 dark:border-[#334155]">
                  <div className="flex items-center gap-3 text-xs text-[#475569] dark:text-[#CBD5E1]">
                    <span className="tabular-nums">
                      {liveStats.words} {liveStats.words === 1 ? "palavra" : "palavras"} · {liveStats.chars} chars
                    </span>
                    <span
                      className={`inline-flex items-center gap-1.5 ${
                        liveSyncStatus === "synced"
                          ? "text-emerald-700 dark:text-emerald-400"
                          : liveSyncStatus === "saving"
                            ? "text-amber-600 dark:text-amber-400"
                            : "text-slate-500 dark:text-slate-400"
                      }`}
                    >
                      {liveSyncStatus === "synced" ? "● Sincronizado" : liveSyncStatus === "saving" ? "Sincronizando..." : "Salvo local (offline)"}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={!undoStack.length}
                      onClick={() => {
                        const prev = undoStack[undoStack.length - 1];
                        setUndoStack((s) => s.slice(0, -1));
                        setLiveDoc(prev);
                        setLiveTouched([]);
                      }}
                      className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-medium text-[#334155] tabular-nums transition hover:bg-slate-50 disabled:opacity-45 dark:border-[#334155] dark:bg-[#1F2630] dark:text-[#CBD5E1] dark:hover:bg-slate-700"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Desfazer ({undoStack.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setActiveDraftId(generateDraftId());
                        setTemaAula("");
                        setLiveArea("Clínica Médica");
                        setActiveEditorMarkdown("");
                        setLiveEditorText("");
                        topicoRef.current = "";
                        setHasTopicContent(false);
                        setLiveDoc(null);
                        setUndoStack([]);
                        setLiveTouched([]);
                        setPolishNotes([]);
                        setTargetHeadingIdx("auto");
                        setComposerReset((n) => n + 1);
                      }}
                      className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-medium text-[#334155] transition hover:bg-slate-50 dark:border-[#334155] dark:bg-[#1F2630] dark:text-[#CBD5E1] dark:hover:bg-slate-700"
                    >
                      <FilePlus2 className="h-3.5 w-3.5" />
                      Novo resumo
                    </button>
                    <button
                      type="button"
                      disabled={busy || polishing || !hasTopicContent}
                      onClick={() => handleAddLiveTopic()}
                      className="inline-flex items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-xs sm:text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:bg-slate-300 disabled:text-slate-600 dark:disabled:bg-slate-800 dark:disabled:text-slate-400"
                    >
                      <Sparkles className="h-4 w-4" />
                      {busy ? "Organizando..." : "Estruturar"}
                    </button>
                  </div>
                </div>
                {aiLegend}
              </div>

              {liveDoc && (
                <div className="rounded-2xl border border-[#CBD5E1] bg-white p-4 shadow-sm dark:border-[#334155] dark:bg-[#111827]">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={busy || polishing}
                      onClick={() => handlePolishDoc("live")}
                      className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-900 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-500/35 dark:bg-indigo-950/50 dark:text-indigo-200 dark:hover:bg-indigo-950/80"
                    >
                      <Wand2 className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
                      {polishing ? "Polindo (2ª camada)..." : "Polir estética"}
                    </button>
                    <button
                      type="button"
                      disabled={busy || polishing}
                      onClick={() => publishNew(liveDoc)}
                      className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-blue-700 disabled:bg-slate-300 disabled:text-slate-600 dark:disabled:bg-slate-800 dark:disabled:text-slate-400"
                    >
                      <UploadCloud className="h-4 w-4" />
                      Publicar no Notion
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => saveDraft(liveDoc)}
                      className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-medium text-[#334155] hover:bg-slate-50 disabled:opacity-50 dark:border-[#334155] dark:bg-[#1F2630] dark:text-[#CBD5E1] dark:hover:bg-slate-700"
                    >
                      <Save className="h-3.5 w-3.5" />
                      Salvar rascunho
                    </button>
                    <button
                      type="button"
                      onClick={() => onSendToAnki(docToMarkdown(liveDoc), liveDoc.titulo || temaAula)}
                      className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-medium text-[#334155] hover:bg-slate-50 dark:border-[#334155] dark:bg-[#1F2630] dark:text-[#CBD5E1] dark:hover:bg-slate-700"
                    >
                      <Layers className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
                      Gerar Cards V4
                    </button>
                    <button
                      type="button"
                      onClick={() => downloadMarkdown(liveDoc)}
                      className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-medium text-[#334155] hover:bg-slate-50 dark:border-[#334155] dark:bg-[#1F2630] dark:text-[#CBD5E1] dark:hover:bg-slate-700"
                    >
                      Baixar .md
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => downloadPdf(liveDoc)}
                      className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-medium text-[#334155] hover:bg-slate-50 disabled:opacity-50 dark:border-[#334155] dark:bg-[#1F2630] dark:text-[#CBD5E1] dark:hover:bg-slate-700"
                    >
                      Baixar .pdf
                    </button>
                  </div>
                  <details className="mt-3 border-t border-slate-200 pt-2.5 dark:border-[#334155]">
                    <summary className="flex cursor-pointer items-center gap-1.5 text-xs font-medium text-[#475569] dark:text-[#CBD5E1]">
                      <ImagePlus className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
                      Página-mãe & Anexar imagem (até 5 MiB)
                    </summary>
                    <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <input
                        className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${inputSurface}`}
                        value={parentId}
                        onChange={(e) => setParentId(e.target.value)}
                        placeholder="Página-mãe no Notion (ID ou URL)"
                      />
                      <input
                        className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${inputSurface}`}
                        value={imgCaption}
                        onChange={(e) => setImgCaption(e.target.value)}
                        placeholder="Legenda opcional da imagem"
                      />
                    </div>
                    <input
                      className="mt-2 w-full text-xs text-[#475569] file:mr-2.5 file:rounded-lg file:border-0 file:bg-slate-100 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-[#334155] dark:text-[#CBD5E1] dark:file:bg-[#1F2630] dark:file:text-[#F0F6FC]"
                      type="file"
                      accept="image/png,image/jpeg,image/webp"
                      onChange={(e) => attachImage(e.target.files?.[0] || null, setLiveDoc)}
                    />
                  </details>
                </div>
              )}
            </div>

            {/* Coluna direita: Painel ativo ("Espiar & Pedir ajuste na hora") */}
            {livePreviewOpen && (
              <div className="flex flex-col overflow-hidden rounded-2xl border border-[#CBD5E1] bg-white shadow-sm lg:sticky lg:top-4 lg:max-h-[calc(100vh-140px)] dark:border-[#334155] dark:bg-[#111827]">
                <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-4 py-2.5 dark:border-[#334155]">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="shrink-0 text-xs font-semibold text-[#334155] dark:text-[#CBD5E1]">
                      Preview
                    </span>
                    {liveAutoStatus.state === "structuring" && (
                      <span className="inline-flex max-w-[180px] items-center gap-1 truncate rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700 dark:bg-blue-950/60 dark:text-blue-300">
                        <Loader2 className="h-2.5 w-2.5 shrink-0 animate-spin" />
                        <span className="truncate">
                          Estruturando &ldquo;{liveAutoStatus.label || "seção"}&rdquo;...
                        </span>
                      </span>
                    )}
                    {liveAutoStatus.state === "evaluating" && (
                      <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-medium text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
                        <Loader2 className="h-2.5 w-2.5 shrink-0 animate-spin" />
                        <span>Avaliando estrutura...</span>
                      </span>
                    )}
                    {liveAutoStatus.state === "updated" && (
                      <span className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-medium text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                        Atualizado
                      </span>
                    )}
                    {liveAutoStatus.state === "error" && (
                      <span
                        className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-medium text-amber-700 dark:bg-amber-950/60 dark:text-amber-300"
                        title="Falha na estruturação automática — clique em Estruturar para tentar novamente."
                      >
                        Falha na IA
                      </span>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={liveAutoEnabled}
                      onClick={() => setLiveAutoEnabled((v) => !v)}
                      title="Estruturação automática ao abrir próximo título (# ou ##)"
                      className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] font-medium transition ${
                        liveAutoEnabled
                          ? "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-500/40 dark:bg-blue-950/50 dark:text-blue-300"
                          : "border-[#CBD5E1] bg-slate-50 text-[#64748B] dark:border-[#334155] dark:bg-slate-800 dark:text-[#94A3B8]"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          liveAutoEnabled ? "bg-blue-600 dark:bg-blue-400" : "bg-slate-400"
                        }`}
                      />
                      <span>Auto</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setLivePreviewOpen(false)}
                      title="Recolher preview"
                      className="inline-flex items-center gap-1 rounded-md border border-[#CBD5E1] bg-slate-50 px-2 py-1 text-[11px] font-medium text-[#334155] hover:bg-slate-100 dark:border-[#334155] dark:bg-slate-800 dark:text-[#CBD5E1] dark:hover:bg-slate-700"
                    >
                      <PanelRightClose className="h-3.5 w-3.5" />
                      <span>Recolher</span>
                    </button>
                  </div>
                </div>

                <div className="flex-1 overflow-y-auto p-4 sm:p-5">
                  <NotionDocPreview
                    doc={liveDoc}
                    dark={dark}
                    touchedIndices={liveTouched}
                    mediaPreview={mediaPreviewMap}
                    onRemoveBlock={(idx) =>
                      setLiveDoc((prev) => (prev ? { ...prev, blocos: prev.blocos.filter((_, i) => i !== idx) } : prev))
                    }
                  />
                </div>

                <div className="border-t border-slate-200 p-3 dark:border-[#334155]">
                  <div className="flex items-center gap-2">
                    <input
                      className="min-w-0 flex-1 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs text-[#0F172A] placeholder:text-slate-400 focus:border-blue-600 focus:outline-none dark:border-[#334155] dark:bg-[#0D1117] dark:text-[#F8FAFC] dark:placeholder:text-slate-500 dark:focus:border-blue-400"
                      value={extraInstr}
                      onChange={(e) => setExtraInstr(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          if (liveDoc && extraInstr.trim() && !busy && !polishing) {
                            void handlePolishDoc("live");
                          }
                        }
                      }}
                      placeholder="Pedir ajuste..."
                    />
                    <button
                      type="button"
                      disabled={!liveDoc || !extraInstr.trim() || busy || polishing}
                      onClick={() => handlePolishDoc("live")}
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:bg-slate-300 disabled:text-slate-600 dark:disabled:bg-slate-800 dark:disabled:text-slate-400"
                    >
                      {polishing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <span>Aplicar</span>}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
          )}
        </div>
      )}

      {sub === "optimize" && (
        <div className="space-y-4">
          {!origPage ? (
            <NotionLibraryBrowser
              loadingPageId={loadingPageId}
              busy={busy}
              onOpenPage={(pageId) => void openNotionPage(pageId)}
              onError={(msg) => setError(msg)}
            />
          ) : (
            <div className="space-y-4">
              {/* Barra superior compacta em foco total */}
              <div className={`rounded-2xl border px-3 py-2.5 shadow-2xs ${cardSurface}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex min-w-0 flex-1 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setOrigPage(null);
                        setOptDoc(null);
                        setOptUndo(null);
                        setConfirmReplace(false);
                        setSidebarOpen(false);
                        setSwitcherOpen(false);
                      }}
                      className={`inline-flex shrink-0 items-center gap-1 rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition active:scale-[0.98] ${subtleBtn}`}
                    >
                      <ArrowLeft className="h-3.5 w-3.5" />
                      <span>Biblioteca</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => setSidebarOpen((v) => !v)}
                      title={sidebarOpen ? "Ocultar painel da biblioteca" : "Abrir painel lateral da biblioteca"}
                      className={`hidden shrink-0 items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-xs font-medium transition lg:inline-flex ${subtleBtn}`}
                    >
                      {sidebarOpen ? (
                        <PanelLeftClose className="h-3.5 w-3.5 text-sky-500" />
                      ) : (
                        <PanelLeftOpen className="h-3.5 w-3.5 text-sky-500" />
                      )}
                      <span>{sidebarOpen ? "Foco total" : "Painel"}</span>
                    </button>

                    <div className="flex min-w-0 items-center gap-2 pl-1">
                      <span
                        className={`h-2.5 w-2.5 shrink-0 rounded-full ${
                          origPageMeta?.visual.dotColor || "bg-sky-500"
                        }`}
                      />
                      <h2
                        className="truncate text-sm font-bold tracking-tight text-slate-950 dark:text-[#F0F6FC]"
                        style={{ fontFamily: "var(--font-display)" }}
                      >
                        {origPage.title}
                      </h2>
                      {origPageMeta?.moduleBadge && (
                        <span
                          className={`hidden shrink-0 rounded-full border px-2 py-0.5 text-[10.5px] font-bold sm:inline-flex ${origPageMeta.visual.badgeClass}`}
                        >
                          {origPageMeta.moduleBadge}
                        </span>
                      )}
                      {origPageMeta?.isFormatted && (
                        <span className="hidden shrink-0 items-center gap-1 rounded-full border border-emerald-300/80 bg-emerald-50 px-2 py-0.5 text-[10.5px] font-bold text-emerald-700 sm:inline-flex dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300">
                          <Sparkles className="h-2.5 w-2.5" />
                          Formatada
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Seletor rápido de páginas sem sair da leitura/edição */}
                  <div className="flex shrink-0 items-center gap-2">
                    <div className="relative" ref={switcherRef}>
                      <button
                        type="button"
                        aria-expanded={switcherOpen}
                        onClick={() => setSwitcherOpen((v) => !v)}
                        className={`inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-xs font-medium transition active:scale-[0.98] ${subtleBtn}`}
                      >
                        <span>Trocar resumo</span>
                        <ChevronDown className="h-3.5 w-3.5 opacity-70" />
                      </button>

                      {switcherOpen && (
                        <div className="absolute right-0 z-30 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-2xl border border-slate-200 bg-white p-2.5 shadow-xl dark:border-[rgba(240,246,252,0.16)] dark:bg-[#161B22]">
                          <div className="relative mb-2">
                            <Search className="pointer-events-none absolute top-2 left-2.5 h-3.5 w-3.5 text-slate-400 dark:text-[#7D8590]" />
                            <input
                              autoFocus
                              value={switcherQ}
                              onChange={(e) => setSwitcherQ(e.target.value)}
                              placeholder="Ir para outro resumo..."
                              className={`w-full rounded-lg border py-1.5 pr-2.5 pl-8 text-xs ${inputSurface}`}
                            />
                          </div>
                          <div className="max-h-64 space-y-1 overflow-y-auto">
                            {quickSwitchList.length === 0 ? (
                              <div className="px-2 py-3 text-center text-xs text-slate-500 dark:text-[#9BA3B0]">
                                Nenhum resumo correspondente.
                              </div>
                            ) : (
                              quickSwitchList.map((item) => {
                                const isCurrent =
                                  normalizeNotionId(item.id) === normalizeNotionId(origPage.page_id);
                                return (
                                  <button
                                    key={item.id}
                                    type="button"
                                    disabled={busy}
                                    onClick={() => void openNotionPage(item)}
                                    className={`flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs transition ${
                                      isCurrent
                                        ? "bg-sky-50 font-semibold text-sky-900 dark:bg-sky-950/50 dark:text-sky-200"
                                        : "text-slate-800 hover:bg-slate-100 dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                                    }`}
                                  >
                                    <span className={`h-2 w-2 shrink-0 rounded-full ${item.visual.dotColor}`} />
                                    <div className="min-w-0 flex-1">
                                      <div className="truncate">{item.title}</div>
                                      {item.pathLabel && (
                                        <div className="truncate text-[10px] text-slate-400 dark:text-[#7D8590]">
                                          {item.pathLabel}
                                        </div>
                                      )}
                                    </div>
                                    {item.moduleBadge && (
                                      <span className="shrink-0 text-[10px] font-bold text-slate-400 dark:text-[#7D8590]">
                                        {item.moduleBadge}
                                      </span>
                                    )}
                                  </button>
                                );
                              })
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              </div>

              {/* Conteúdo: painel lateral recolhível opcional (lg:) + leitura/edição focada (max-w-3xl) */}
              <div className={sidebarOpen ? "grid grid-cols-1 items-start gap-5 lg:grid-cols-12" : ""}>
                {sidebarOpen && (
                  <aside className="hidden lg:sticky lg:top-16 lg:col-span-4 lg:block lg:max-h-[calc(100dvh-5rem)] lg:overflow-y-auto lg:pr-1">
                    <NotionLibraryBrowser
                      compact
                      selectedPageId={origPage.page_id}
                      loadingPageId={loadingPageId}
                      busy={busy}
                      onOpenPage={(pageId) => void openNotionPage(pageId)}
                      onError={(msg) => setError(msg)}
                    />
                  </aside>
                )}

                <div className={sidebarOpen ? "lg:col-span-8" : ""}>
                  <div className="mx-auto w-full max-w-3xl space-y-4">
                    <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                      {!origPage.can_replace_original && (
                        <div className="mb-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900 dark:border-amber-500/35 dark:bg-amber-950/45 dark:text-amber-200">
                          Blocos não suportados detectados ({origPage.unsupported_blocks.map((b) => b.type).join(", ")}). A substituição direta foi bloqueada para proteger a página — publique como nova cópia.
                        </div>
                      )}
                      {origPage.child_pages && origPage.child_pages.length > 0 && (
                        <div className="mb-3 rounded-xl border border-sky-200/80 bg-sky-50/70 p-3 dark:border-sky-500/30 dark:bg-sky-950/30">
                          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-sky-900 dark:text-sky-200">
                            <FolderOpen className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                            <span>Subpáginas vinculadas ({origPage.child_pages.length})</span>
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {origPage.child_pages.map((cp) => (
                              <button
                                key={cp.id || cp.title}
                                type="button"
                                disabled={busy || !cp.id}
                                onClick={() => cp.id && void openNotionPage(cp.id)}
                                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-800 transition hover:border-sky-400 hover:bg-sky-50 disabled:opacity-50 dark:border-sky-500/35 dark:bg-[#161B22] dark:text-[#F0F6FC] dark:hover:bg-[#1F2630]"
                              >
                                <FileText className="h-3 w-3 text-sky-500" />
                                <span>{cp.title}</span>
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                      {optChunks.length > 0 && (
                        <div className="mb-3 space-y-1.5">
                          <div className="flex items-center justify-between text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                            <span className="tabular-nums">
                              {optSelected.length}/{optChunks.length} seção(ões) selecionada(s)
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                setOptSelected((prev) =>
                                  prev.length === optChunks.length ? [] : optChunks.map((c) => c.index)
                                )
                              }
                              className="font-semibold text-sky-600 hover:text-sky-500 dark:text-sky-400"
                            >
                              {optSelected.length === optChunks.length ? "Desmarcar todas" : "Selecionar todas"}
                            </button>
                          </div>
                          <div className={`max-h-48 space-y-1 overflow-y-auto rounded-lg border p-2.5 ${inputSurface}`}>
                            {optChunks.map((c) => {
                              const label = /^\d+(?:\.\d+)*[.)]\s/.test(c.title.trim()) ? c.title : `${c.index + 1}. ${c.title}`;
                              return (
                                <label key={c.index} className="flex cursor-pointer items-center gap-2 text-xs">
                                  <input
                                    type="checkbox"
                                    checked={optSelected.includes(c.index)}
                                    onChange={(e) =>
                                      setOptSelected((prev) =>
                                        e.target.checked ? [...prev, c.index] : prev.filter((x) => x !== c.index)
                                      )
                                    }
                                  />
                                  <span className="min-w-0 flex-1 truncate">{label}</span>
                                  <span className="shrink-0 text-[11px] text-slate-400 tabular-nums">({c.chars} chars)</span>
                                </label>
                              );
                            })}
                          </div>
                        </div>
                      )}
                      <textarea rows={1}
                        className={`mb-3 w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                        value={optInstr}
                        onChange={(e) => setOptInstr(e.target.value)}
                        placeholder="Instrução adicional (opcional)"
                      />
                      {optProgress.length > 0 && (
                        <div className="mb-3 rounded-xl border border-sky-200/80 bg-sky-50/70 p-3 text-xs dark:border-sky-500/30 dark:bg-sky-950/35">
                          <div className="mb-2 font-semibold text-sky-900 dark:text-sky-200">
                            Progresso por seção
                          </div>
                          <div className="space-y-1">
                            {optProgress.map((p) => {
                              const label = /^\d+(?:\.\d+)*[.)]\s/.test(p.title.trim()) ? p.title : `${p.index + 1}. ${p.title}`;
                              return (
                                <div key={p.index} className="flex items-center gap-2">
                                  {p.status === "running" ? (
                                    <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-sky-600 dark:text-sky-400" />
                                  ) : p.status === "done" ? (
                                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                                  ) : p.status === "error" ? (
                                    <span className="inline-block h-2 w-2 shrink-0 rounded-full bg-rose-500" />
                                  ) : (
                                    <span className="inline-block h-2 w-2 shrink-0 rounded-full bg-slate-300 dark:bg-slate-600" />
                                  )}
                                  <span
                                    className={`min-w-0 flex-1 truncate ${
                                      p.status === "running"
                                        ? "font-semibold text-sky-950 dark:text-sky-100"
                                        : p.status === "done"
                                        ? "text-slate-700 dark:text-[#D1D9E0]"
                                        : p.status === "error"
                                        ? "font-medium text-rose-700 dark:text-rose-300"
                                        : "text-slate-500 dark:text-[#9BA3B0]"
                                    }`}
                                  >
                                    {label}
                                  </span>
                                </div>
                              );
                            })}
                            {optConsolidating && (
                              <div className="mt-1.5 flex items-center gap-2 border-t border-sky-200/70 pt-1.5 font-semibold text-indigo-800 dark:border-sky-500/25 dark:text-indigo-300">
                                <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
                                <span>Consolidando resumo...</span>
                              </div>
                            )}
                          </div>
                        </div>
                      )}
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          disabled={busy || (optChunks.length > 0 && optSelected.length === 0)}
                          onClick={() =>
                            runGuarded(async () => {
                              clearFeedback();
                              const controller = new AbortController();
                              optAbortRef.current = controller;
                              const batchStart = Date.now();
                              try {
                                const chosen = optChunks.filter((c) => optSelected.includes(c.index));
                                if (chosen.length >= 2) {
                                  setOptSectionResults({});
                                  setOptProgress(chosen.map((c) => ({ index: c.index, title: c.title, status: "pending" })));
                                  setOptConsolidating(false);

                                  const anchorInstr =
                                    origPage.media.length > 0
                                      ? `${optInstr ? `${optInstr}\n` : ""}Preserve todas as âncoras [[IMG_k]] presentes no trecho usando {"tipo": "image_anchor", "ref": "IMG_k"}.`
                                      : optInstr;

                                  const poolRes = await runSectionPool({
                                    tema: origPage.title,
                                    chosen,
                                    toRun: chosen,
                                    instrucao: anchorInstr,
                                    signal: controller.signal,
                                    initialResults: {},
                                    setSectionResults: setOptSectionResults,
                                    setDoc: setOptDoc,
                                    setProgress: setOptProgress,
                                  });

                                  if (poolRes.errors.length > 0) {
                                    setError(`Falha em ${poolRes.errors.length} seção(ões): ${poolRes.errors[0]}. Clique em "Tentar novamente só seções com erro" para continuar.`);
                                    return;
                                  }

                                  setOptConsolidating(true);
                                  const consEnv = await api.notionConsolidate(
                                    {
                                      tema: origPage.title,
                                      sections: chosen.map((c) => poolRes.resultsMap[c.index]).filter(Boolean),
                                      instrucao_usuario: optInstr,
                                    },
                                    { signal: controller.signal }
                                  );
                                  const wallSecs = (Date.now() - batchStart) / 1000;
                                  setOptConsolidating(false);
                                  setOptDoc(consEnv.dados.doc);
                                  setOptUndo(null);
                                  setOptAudit({});
                                  setFormattedIds(markNotionPageFormatted(origPage.page_id));
                                  const consMeta = extractAiMeta(consEnv);
                                  if (consMeta) setAiMeta(consMeta);
                                  const batchSummary = formatBatchAiMeta([...poolRes.metas, consMeta], wallSecs);
                                  setAiBatchSummary(batchSummary);
                                  setOkMsg(`Otimizado (${chosen.length} seções · ${batchSummary})`);
                                } else {
                                  setOptProgress([]);
                                  const sourceMd = chosen.length === 1 && optChunks.length > 1 ? chosen[0].text : origPage.markdown;
                                  const env = await api.notionOptimize(
                                    {
                                      source_markdown: sourceMd,
                                      titulo_atual: origPage.title,
                                      instrucao_usuario: optInstr,
                                      media_items: origPage.media,
                                      unsupported_blocks: origPage.unsupported_blocks,
                                    },
                                    { signal: controller.signal }
                                  );
                                  if (controller.signal.aborted) return;
                                  setOptDoc(env.dados.doc);
                                  setOptUndo(null);
                                  setOptAudit(env.dados.audit || {});
                                  setFormattedIds(markNotionPageFormatted(origPage.page_id));
                                  setOkMsg(`Otimizado${aiLabel(env)}`);
                                }
                              } catch (e) {
                                setOptConsolidating(false);
                                setOptProgress((prev) =>
                                  prev.map((item) => (item.status === "running" ? { ...item, status: "error" } : item))
                                );
                                if ((e as Error)?.name === "AbortError" || controller.signal.aborted) {
                                  setError("Auditoria/otimização cancelada.");
                                } else {
                                  setError((e as Error).message);
                                }
                              } finally {
                                optAbortRef.current = null;
                              }
                            })
                          }
                          className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                        >
                          {busy ? "Auditando..." : "Otimizar"}
                        </button>
                        {!busy && optProgress.some((p) => p.status === "error" || (p.status === "pending" && optProgress.some((x) => x.status === "done"))) && (
                          <button
                            type="button"
                            onClick={() =>
                              runGuarded(async () => {
                                clearFeedback();
                                const controller = new AbortController();
                                optAbortRef.current = controller;
                                const batchStart = Date.now();
                                try {
                                  const chosen = optChunks.filter((c) => optSelected.includes(c.index));
                                  const pendingOrErr = chosen.filter((c) => {
                                    const st = optProgress.find((p) => p.index === c.index)?.status;
                                    return st === "error" || st === "pending" || !optSectionResults[c.index];
                                  });
                                  const anchorInstr =
                                    origPage.media.length > 0
                                      ? `${optInstr ? `${optInstr}\n` : ""}Preserve todas as âncoras [[IMG_k]] presentes no trecho usando {"tipo": "image_anchor", "ref": "IMG_k"}.`
                                      : optInstr;

                                  const poolRes = await runSectionPool({
                                    tema: origPage.title,
                                    chosen,
                                    toRun: pendingOrErr,
                                    instrucao: anchorInstr,
                                    signal: controller.signal,
                                    initialResults: optSectionResults,
                                    setSectionResults: setOptSectionResults,
                                    setDoc: setOptDoc,
                                    setProgress: setOptProgress,
                                  });

                                  if (poolRes.errors.length > 0) {
                                    setError(`Falha em ${poolRes.errors.length} seção(ões): ${poolRes.errors[0]}.`);
                                    return;
                                  }

                                  setOptConsolidating(true);
                                  const consEnv = await api.notionConsolidate(
                                    {
                                      tema: origPage.title,
                                      sections: chosen.map((c) => poolRes.resultsMap[c.index]).filter(Boolean),
                                      instrucao_usuario: optInstr,
                                    },
                                    { signal: controller.signal }
                                  );
                                  const wallSecs = (Date.now() - batchStart) / 1000;
                                  setOptConsolidating(false);
                                  setOptDoc(consEnv.dados.doc);
                                  setOptUndo(null);
                                  setFormattedIds(markNotionPageFormatted(origPage.page_id));
                                  const consMeta = extractAiMeta(consEnv);
                                  if (consMeta) setAiMeta(consMeta);
                                  const batchSummary = formatBatchAiMeta([...poolRes.metas, consMeta], wallSecs);
                                  setAiBatchSummary(batchSummary);
                                  setOkMsg(`Seções recuperadas e consolidadas (${batchSummary})`);
                                } catch (e) {
                                  setOptConsolidating(false);
                                  setOptProgress((prev) =>
                                    prev.map((item) => (item.status === "running" ? { ...item, status: "error" } : item))
                                  );
                                  if ((e as Error)?.name === "AbortError" || controller.signal.aborted) {
                                    setError("Auditoria/otimização cancelada.");
                                  } else {
                                    setError((e as Error).message);
                                  }
                                } finally {
                                  optAbortRef.current = null;
                                }
                              })
                            }
                            className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100 dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-200"
                          >
                            Tentar novamente só seções com erro
                          </button>
                        )}
                        {busy && optAbortRef.current && (
                          <button
                            type="button"
                            onClick={() => optAbortRef.current?.abort()}
                            className={`rounded-xl border px-3 py-2 text-xs font-medium ${subtleBtn}`}
                          >
                            Cancelar
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => onSendToAnki(optDoc ? docToMarkdown(optDoc) : origPage.markdown, optDoc?.titulo || origPage.title)}
                          className={`rounded-xl border px-4 py-2 text-xs font-medium ${subtleBtn}`}
                        >
                          {optDoc ? "Gerar Cards V4 do resumo" : "Gerar Cards V4 do original"}
                        </button>
                      </div>
                      {aiLegend}

                      {optDoc && (
                        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                          <div className={`rounded-xl border p-3.5 ${cardSurface}`}>
                            <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Correções (antes:)</div>
                            <div className="mt-1 text-xl font-bold tabular-nums">{optAudit.correcoes || 0}</div>
                          </div>
                          <div className={`rounded-xl border p-3.5 ${cardSurface}`}>
                            <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Pontos (conferir:)</div>
                            <div className="mt-1 text-xl font-bold tabular-nums">{optAudit.conferir || 0}</div>
                          </div>
                          <div className={`rounded-xl border p-3.5 ${cardSurface}`}>
                            <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Blocos REVISAR</div>
                            <div className="mt-1 text-xl font-bold tabular-nums">{optAudit.revisar || 0}</div>
                          </div>
                          <div className={`rounded-xl border p-3.5 ${cardSurface}`}>
                            <div className="text-xs text-slate-500 dark:text-[#9BA3B0]">Imagens protegidas</div>
                            <div className="mt-1 text-xl font-bold tabular-nums text-sky-600 dark:text-sky-400">
                              {origPage.media.length}
                            </div>
                          </div>
                        </div>
                      )}

                      <div className="mt-4 rounded-xl border border-slate-200/80 bg-slate-50/60 p-3 dark:border-slate-700/60 dark:bg-slate-900/40">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-medium text-slate-700 tabular-nums dark:text-[#9BA3B0]">
                            Original: {origPage.title} ({origPage.markdown.length} chars · {origPage.media.length} img)
                          </span>
                          <button
                            type="button"
                            onClick={() => setShowOriginal((v) => !v)}
                            className={`rounded-lg border px-2.5 py-1 text-[11px] font-medium ${subtleBtn}`}
                          >
                            {showOriginal ? "Recolher" : "Expandir"}
                          </button>
                        </div>
                        {showOriginal && (
                          <div className="mt-3">
                            <NotionDocPreview
                              doc={markdownToNotionDoc(origPage.title, origPage.markdown)}
                              mediaPreview={mediaPreviewMap}
                            />
                          </div>
                        )}
                      </div>
                    </div>

                    {optDoc && (
                      <div className="space-y-3">

                        <div className={`rounded-2xl border p-5 sm:p-8 shadow-2xs ${cardSurface}`}>
                          <NotionDocPreview
                            doc={optDoc}
                            dark={dark}
                            mediaPreview={mediaPreviewMap}
                            onRemoveBlock={(idx) =>
                              setOptDoc((prev) => (prev ? { ...prev, blocos: prev.blocos.filter((_, i) => i !== idx) } : prev))
                            }
                          />
                        </div>

                        <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                          {origPage.can_replace_original && (
                            <label className="mb-3 flex cursor-pointer items-center gap-2 text-xs text-slate-700 dark:text-[#9BA3B0]">
                              <input type="checkbox" checked={confirmReplace} onChange={(e) => setConfirmReplace(e.target.checked)} />
                              Confirmo substituir o conteúdo original (snapshot salvo automaticamente antes de apagar).
                            </label>
                          )}
                          <div className="flex flex-wrap gap-2">
                            <button
                              type="button"
                              disabled={busy || polishing || !origPage.can_replace_original || !confirmReplace}
                              onClick={() =>
                                runGuarded(async () => {
                                  clearFeedback();
                                  try {
                                    const r = await api.notionReplace({
                                      page_id: origPage.page_id,
                                      doc: optDoc,
                                      media_items: origPage.media,
                                      unsupported_blocks: origPage.unsupported_blocks,
                                      extra_images: extraImages,
                                    });
                                    setFormattedIds(markNotionPageFormatted(origPage.page_id));
                                    setOkMsg(`Atualizada: ${r.appended} blocos · ${r.preserved_images} imagem(ns) preservada(s).`);
                                  } catch (e) {
                                    setError((e as Error).message);
                                  }
                                })
                              }
                              className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-40"
                            >
                              Atualizar página original
                            </button>
                            <button
                              type="button"
                              disabled={busy || polishing}
                              onClick={() => handlePolishDoc("optimize")}
                              className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2 text-xs font-semibold text-indigo-900 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-500/35 dark:bg-indigo-950/50 dark:text-indigo-200 dark:hover:bg-indigo-950/80"
                            >
                              <Wand2 className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
                              {polishing ? "Polindo..." : "Polir estética (2ª camada)"}
                            </button>
                            {optUndo && (
                              <button
                                type="button"
                                onClick={() => {
                                  setOptDoc(optUndo);
                                  setOptUndo(null);
                                }}
                                className={`rounded-xl border px-3 py-2 text-xs font-medium ${subtleBtn}`}
                              >
                                Desfazer polimento
                              </button>
                            )}
                            <button
                              type="button"
                              disabled={busy || polishing}
                              onClick={() => publishNew(optDoc)}
                              className={`rounded-xl border px-4 py-2 text-xs font-semibold ${subtleBtn}`}
                            >
                              Publicar como nova cópia
                            </button>
                            <button
                              type="button"
                              onClick={() => onSendToAnki(docToMarkdown(optDoc), optDoc.titulo)}
                              className={`rounded-xl border px-4 py-2 text-xs font-medium ${subtleBtn}`}
                            >
                              Gerar Cards V4
                            </button>
                            <button
                              type="button"
                              onClick={() => downloadMarkdown(optDoc)}
                              className={`rounded-xl border px-4 py-2 text-xs font-medium ${subtleBtn}`}
                            >
                              Baixar .md
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => downloadPdf(optDoc)}
                              className={`rounded-xl border px-4 py-2 text-xs font-medium disabled:opacity-50 ${subtleBtn}`}
                            >
                              Baixar .pdf
                            </button>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {sub === "material" && (
        <div className="space-y-4">
          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="mb-3">
              <label className="mb-1 block text-xs font-semibold text-slate-700 dark:text-[#9BA3B0]">Tema do resumo</label>
              <input
                className={`w-full rounded-xl border px-3 py-2 text-sm ${inputSurface}`}
                value={matTema}
                onChange={(e) => setMatTema(e.target.value)}
                placeholder="Tema do resumo"
              />
            </div>
            <div className="mb-3">
              <label className="mb-1 block text-xs font-semibold text-slate-700 dark:text-[#9BA3B0]">Arquivo fonte (PDF, DOCX, HTML, PPTX, MD, TXT — opcional)</label>
              <label className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-dashed border-slate-300 bg-slate-50/70 px-3.5 py-2.5 text-xs text-slate-600 transition hover:border-sky-400 hover:bg-sky-50/40 dark:border-[rgba(240,246,252,0.18)] dark:bg-[#0D1117]/60 dark:text-[#9BA3B0] dark:hover:border-sky-500/60 dark:hover:bg-sky-950/20">
                <span className="flex min-w-0 items-center gap-2.5">
                  <UploadCloud className="h-4 w-4 shrink-0 text-sky-600 dark:text-sky-400" />
                  <span className="truncate font-medium text-slate-700 dark:text-[#F0F6FC]">
                    {matFileName || "Clique para selecionar um arquivo"}
                  </span>
                </span>
                {matFileName ? (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      setMatFileName("");
                      setMatChunks([]);
                      setMatSelected([]);
                      setMatProgress([]);
                      setMatSectionResults({});
                    }}
                    title="Remover arquivo"
                    aria-label="Remover arquivo"
                    className="rounded-md p-1 text-slate-500 hover:bg-slate-200/70 hover:text-slate-800 dark:text-[#9BA3B0] dark:hover:bg-[#1F2630] dark:hover:text-[#F0F6FC]"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                ) : (
                  <span className="shrink-0 rounded-lg bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 shadow-2xs ring-1 ring-slate-200 dark:bg-[#1F2630] dark:text-[#F0F6FC] dark:ring-[rgba(240,246,252,0.12)]">
                    Escolher arquivo
                  </span>
                )}
                <input
                  type="file"
                  accept=".pdf,.docx,.pptx,.html,.htm,.md,.txt"
                  className="sr-only"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    setMatFileName(f.name);
                    await runGuarded(async () => {
                      try {
                        const r = await api.pdfChunks(f, 2800);
                        setMatChunks(r.chunks);
                        setMatSelected(r.chunks.map((c) => c.index));
                        setMatProgress([]);
                        setMatSectionResults({});
                        setMatConsolidating(false);
                      } catch (err) {
                        setError((err as Error).message);
                      }
                    });
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
            {matChunks.length > 0 ? (
              <div className="mb-3 space-y-1.5">
                <div className="flex items-center justify-between text-[11px] text-slate-500 dark:text-[#9BA3B0]">
                  <span className="tabular-nums">
                    {matSelected.length}/{matChunks.length} seção(ões) selecionada(s)
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setMatSelected((prev) =>
                        prev.length === matChunks.length ? [] : matChunks.map((c) => c.index)
                      )
                    }
                    className="font-semibold text-sky-600 hover:text-sky-500 dark:text-sky-400"
                  >
                    {matSelected.length === matChunks.length ? "Desmarcar todas" : "Selecionar todas"}
                  </button>
                </div>
                <div className={`max-h-48 space-y-1 overflow-y-auto rounded-lg border p-2.5 ${inputSurface}`}>
                  {matChunks.map((c) => {
                    const label = /^\d+(?:\.\d+)*[.)]\s/.test(c.title.trim()) ? c.title : `${c.index + 1}. ${c.title}`;
                    return (
                      <label key={c.index} className="flex cursor-pointer items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={matSelected.includes(c.index)}
                          onChange={(e) =>
                            setMatSelected((prev) =>
                              e.target.checked ? [...prev, c.index] : prev.filter((x) => x !== c.index)
                            )
                          }
                        />
                        <span className="min-w-0 flex-1 truncate">{label}</span>
                        <span className="shrink-0 text-[11px] text-slate-400 tabular-nums">({c.chars} chars)</span>
                      </label>
                    );
                  })}
                </div>
              </div>
            ) : (
              <textarea
                rows={4}
                className={`mb-3 w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
                value={matText}
                onChange={(e) => setMatText(e.target.value)}
                placeholder="Ou cole um trecho de texto (opcional)"
              />
            )}
            <textarea rows={1}
              className={`mb-3 w-full rounded-xl border px-3 py-2 text-xs ${inputSurface}`}
              value={matInstr}
              onChange={(e) => setMatInstr(e.target.value)}
              placeholder="Foco específico (opcional)"
            />
            {matProgress.length > 0 && (
              <div className="mb-3 rounded-xl border border-sky-200/80 bg-sky-50/70 p-3 text-xs dark:border-sky-500/30 dark:bg-sky-950/35">
                <div className="mb-2 font-semibold text-sky-900 dark:text-sky-200">
                  Progresso das seções
                </div>
                <div className="space-y-1">
                  {matProgress.map((p) => {
                    const label = /^\d+(?:\.\d+)*[.)]\s/.test(p.title.trim()) ? p.title : `${p.index + 1}. ${p.title}`;
                    return (
                      <div key={p.index} className="flex items-center gap-2">
                        {p.status === "running" ? (
                          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-sky-600 dark:text-sky-400" />
                        ) : p.status === "done" ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                        ) : p.status === "error" ? (
                          <span className="inline-block h-2 w-2 shrink-0 rounded-full bg-rose-500" />
                        ) : (
                          <span className="inline-block h-2 w-2 shrink-0 rounded-full bg-slate-300 dark:bg-slate-600" />
                        )}
                        <span
                          className={`min-w-0 flex-1 truncate ${
                            p.status === "running"
                              ? "font-semibold text-sky-950 dark:text-sky-100"
                              : p.status === "done"
                              ? "text-slate-700 dark:text-[#D1D9E0]"
                              : p.status === "error"
                              ? "font-medium text-rose-700 dark:text-rose-300"
                              : "text-slate-500 dark:text-[#9BA3B0]"
                          }`}
                        >
                          {label}
                        </span>
                      </div>
                    );
                  })}
                  {matConsolidating && (
                    <div className="mt-1.5 flex items-center gap-2 border-t border-sky-200/70 pt-1.5 font-semibold text-indigo-800 dark:border-sky-500/25 dark:text-indigo-300">
                      <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
                      <span>Consolidando síntese geral...</span>
                    </div>
                  )}
                </div>
              </div>
            )}
            <div className="flex flex-col gap-2 sm:flex-row">
              <button
                type="button"
                disabled={busy || !matTema.trim() || (matChunks.length > 0 && matSelected.length === 0)}
                onClick={() =>
                  runGuarded(async () => {
                    clearFeedback();
                    const controller = new AbortController();
                    matAbortRef.current = controller;
                    const batchStart = Date.now();
                    try {
                      const chosen = matChunks.filter((c) => matSelected.includes(c.index));
                      if (chosen.length >= 2) {
                        setMatProgress(
                          chosen.map((c) => ({ index: c.index, title: c.title, status: "pending" }))
                        );
                        setMatSectionResults({});
                        setMatConsolidating(false);

                        const poolRes = await runSectionPool({
                          tema: matTema,
                          chosen,
                          toRun: chosen,
                          instrucao: matInstr,
                          signal: controller.signal,
                          initialResults: {},
                          setSectionResults: setMatSectionResults,
                          setDoc: setMatDoc,
                          setProgress: setMatProgress,
                        });

                        if (poolRes.errors.length > 0) {
                          setError(`Falha em ${poolRes.errors.length} seção(ões): ${poolRes.errors[0]}. Clique em "Tentar novamente só seções com erro" para continuar.`);
                          return;
                        }

                        setMatConsolidating(true);
                        const consEnv = await api.notionConsolidate(
                          {
                            tema: matTema,
                            sections: chosen.map((c) => poolRes.resultsMap[c.index]).filter(Boolean),
                            instrucao_usuario: matInstr,
                          },
                          { signal: controller.signal }
                        );
                        const wallSecs = (Date.now() - batchStart) / 1000;
                        setMatConsolidating(false);
                        setMatDoc(consEnv.dados.doc);
                        setMatUndo(null);
                        const consMeta = extractAiMeta(consEnv);
                        if (consMeta) setAiMeta(consMeta);
                        const batchSummary = formatBatchAiMeta([...poolRes.metas, consMeta], wallSecs);
                        setAiBatchSummary(batchSummary);
                        setOkMsg(
                          `Resumo consolidado (${chosen.length} seções · ${batchSummary})`
                        );
                      } else {
                        const trecho = chosen.length === 1 ? chosen[0].text : matText;
                        if (chosen.length === 1) {
                          setMatProgress([{ index: chosen[0].index, title: chosen[0].title, status: "running" }]);
                        } else {
                          setMatProgress([]);
                        }
                        const env = await api.notionFromMaterial(
                          {
                            tema: matTema,
                            material_trecho: trecho,
                            instrucao_usuario: matInstr,
                          },
                          { signal: controller.signal }
                        );
                        if (chosen.length === 1) {
                          setMatProgress([{ index: chosen[0].index, title: chosen[0].title, status: "done" }]);
                        }
                        setMatDoc(env.dados.doc);
                        setMatUndo(null);
                        setOkMsg(`Resumo gerado${aiLabel(env)}`);
                      }
                    } catch (e) {
                      setMatConsolidating(false);
                      setMatProgress((prev) =>
                        prev.map((item) => (item.status === "running" ? { ...item, status: "error" } : item))
                      );
                      if ((e as Error)?.name === "AbortError" || controller.signal.aborted) {
                        setError("Geração cancelada pelo usuário.");
                      } else {
                        setError((e as Error).message);
                      }
                    } finally {
                      matAbortRef.current = null;
                    }
                  })
                }
                className="flex-1 rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
              >
                {busy
                  ? matConsolidating
                    ? "Consolidando resumo..."
                    : matProgress.some((p) => p.status === "running")
                    ? `Gerando ${matProgress.filter((p) => p.status === "running").length} seção(ões) em paralelo...`
                    : "Gerando resumo..."
                  : "Gerar resumo completo"}
              </button>
              {busy && matAbortRef.current && (
                <button
                  type="button"
                  onClick={() => matAbortRef.current?.abort()}
                  className={`rounded-xl border px-3 py-2.5 text-xs font-medium ${subtleBtn}`}
                >
                  Cancelar
                </button>
              )}
              {!busy && matProgress.some((p) => p.status === "error" || (p.status === "pending" && matProgress.some((x) => x.status === "done"))) && (
                <button
                  type="button"
                  onClick={() =>
                    runGuarded(async () => {
                      clearFeedback();
                      const controller = new AbortController();
                      matAbortRef.current = controller;
                      const batchStart = Date.now();
                      try {
                        const chosen = matChunks.filter((c) => matSelected.includes(c.index));
                        const pendingOrErr = chosen.filter((c) => {
                          const st = matProgress.find((p) => p.index === c.index)?.status;
                          return st === "error" || st === "pending" || !matSectionResults[c.index];
                        });
                        const poolRes = await runSectionPool({
                          tema: matTema,
                          chosen,
                          toRun: pendingOrErr,
                          instrucao: matInstr,
                          signal: controller.signal,
                          initialResults: matSectionResults,
                          setSectionResults: setMatSectionResults,
                          setDoc: setMatDoc,
                          setProgress: setMatProgress,
                        });
                        if (poolRes.errors.length > 0) {
                          setError(`Falha em ${poolRes.errors.length} seção(ões): ${poolRes.errors[0]}.`);
                          return;
                        }
                        setMatConsolidating(true);
                        const consEnv = await api.notionConsolidate(
                          {
                            tema: matTema,
                            sections: chosen.map((c) => poolRes.resultsMap[c.index]).filter(Boolean),
                            instrucao_usuario: matInstr,
                          },
                          { signal: controller.signal }
                        );
                        const wallSecs = (Date.now() - batchStart) / 1000;
                        setMatConsolidating(false);
                        setMatDoc(consEnv.dados.doc);
                        setMatUndo(null);
                        const consMeta = extractAiMeta(consEnv);
                        if (consMeta) setAiMeta(consMeta);
                        const batchSummary = formatBatchAiMeta([...poolRes.metas, consMeta], wallSecs);
                        setAiBatchSummary(batchSummary);
                        setOkMsg(`Seções recuperadas e consolidadas (${chosen.length} seções · ${batchSummary})`);
                      } catch (e) {
                        setMatConsolidating(false);
                        setMatProgress((prev) =>
                          prev.map((item) => (item.status === "running" ? { ...item, status: "error" } : item))
                        );
                        if ((e as Error)?.name === "AbortError" || controller.signal.aborted) {
                          setError("Geração cancelada pelo usuário.");
                        } else {
                          setError((e as Error).message);
                        }
                      } finally {
                        matAbortRef.current = null;
                      }
                    })
                  }
                  className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-200"
                >
                  Tentar novamente só seções com erro
                </button>
              )}
            </div>
            {aiLegend}
          </div>

          {matDoc && (
            <div className="space-y-3">
              <div className={`rounded-2xl border p-5 sm:p-8 shadow-2xs ${cardSurface}`}>
                <NotionDocPreview
                  doc={matDoc}
                  dark={dark}
                  mediaPreview={mediaPreviewMap}
                  onRemoveBlock={(idx) => setMatDoc((prev) => (prev ? { ...prev, blocos: prev.blocos.filter((_, i) => i !== idx) } : prev))}
                />
              </div>
              <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                <input
                  className={`mb-2.5 w-full rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                  value={parentId}
                  onChange={(e) => setParentId(e.target.value)}
                  placeholder="Página-mãe no Notion (ID ou URL)"
                />
                <div className="flex flex-wrap gap-2">
                  <button type="button" disabled={busy || polishing} onClick={() => publishNew(matDoc)} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                    Publicar nova página
                  </button>
                  <button
                    type="button"
                    disabled={busy || polishing}
                    onClick={() => handlePolishDoc("material")}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2 text-xs font-semibold text-indigo-900 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-500/35 dark:bg-indigo-950/50 dark:text-indigo-200 dark:hover:bg-indigo-950/80"
                  >
                    <Wand2 className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
                    {polishing ? "Polindo..." : "Polir estética (2ª camada)"}
                  </button>
                  {matUndo && (
                    <button
                      type="button"
                      onClick={() => {
                        setMatDoc(matUndo);
                        setMatUndo(null);
                      }}
                      className={`rounded-xl border px-3 py-2 text-xs font-medium ${subtleBtn}`}
                    >
                      Desfazer polimento
                    </button>
                  )}
                  <button type="button" disabled={busy} onClick={() => saveDraft(matDoc)} className={`rounded-xl border px-4 py-2 text-xs font-medium ${subtleBtn}`}>
                    Salvar rascunho
                  </button>
                  <button type="button" onClick={() => onSendToAnki(docToMarkdown(matDoc), matDoc.titulo)} className={`rounded-xl border px-4 py-2 text-xs font-medium ${subtleBtn}`}>
                    Gerar Cards V4
                  </button>
                  <button type="button" onClick={() => downloadMarkdown(matDoc)} className={`rounded-xl border px-4 py-2 text-xs font-medium ${subtleBtn}`}>
                    Baixar .md
                  </button>
                  <button type="button" disabled={busy} onClick={() => downloadPdf(matDoc)} className={`rounded-xl border px-4 py-2 text-xs font-medium disabled:opacity-50 ${subtleBtn}`}>
                    Baixar .pdf
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
