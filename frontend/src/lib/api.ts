import type {
  AgendaCard,
  AnkiQueue,
  AppConfig,
  Envelope,
  ExtraImageUpload,
  NotionDoc,
  NotionMediaItem,
  SessionCreds,
  SystemStatus,
  V4Card,
} from "./types";

const CREDS_KEY = "estudos_v2_session_creds";

export function loadSessionCreds(): SessionCreds {
  try {
    const raw = sessionStorage.getItem(CREDS_KEY);
    if (raw) {
      const p = JSON.parse(raw);
      return {
        appPassword: String(p.appPassword || ""),
        geminiKeys: String(p.geminiKeys || ""),
        notionToken: String(p.notionToken || ""),
        notionParent: String(p.notionParent || ""),
        ankiUrl: String(p.ankiUrl || "http://127.0.0.1:8765"),
      };
    }
  } catch {
    // ignora storage indisponivel
  }
  return {
    appPassword: "",
    geminiKeys: "",
    notionToken: "",
    notionParent: "",
    ankiUrl: "http://127.0.0.1:8765",
  };
}

export function saveSessionCreds(creds: SessionCreds): void {
  try {
    sessionStorage.setItem(CREDS_KEY, JSON.stringify(creds));
  } catch {
    // ignora
  }
}

const API_BASE = (import.meta.env.VITE_API_BASE || "").replace(/\/+$/, "");

function authHeaders(isJson = true): Record<string, string> {
  const c = loadSessionCreds();
  const h: Record<string, string> = {};
  if (isJson) h["Content-Type"] = "application/json";
  if (c.appPassword) h["X-App-Password"] = c.appPassword;
  if (c.geminiKeys) h["X-Gemini-Keys"] = c.geminiKeys;
  if (c.notionToken) h["X-Notion-Token"] = c.notionToken;
  if (c.notionParent) h["X-Notion-Parent"] = c.notionParent;
  return h;
}

async function req<T>(path: string, init?: RequestInit, isJson = true): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { ...authHeaders(isJson), ...(init?.headers as Record<string, string> | undefined) },
  });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const raw = (data as { detail?: unknown } | null)?.detail;
    let detail: string;
    if (typeof raw === "string" && raw.trim()) detail = raw;
    else if (raw !== undefined && raw !== null && raw !== "") detail = JSON.stringify(raw);
    else detail = `Erro HTTP ${res.status}`;
    if ([502, 503, 504].includes(res.status) && !detail.includes(String(res.status))) {
      detail = `[${res.status}] ${detail}`;
    }
    throw new Error(detail);
  }
  return data as T;
}

function stripPreviewUrls(map: Record<string, ExtraImageUpload>) {
  const out: Record<string, Omit<ExtraImageUpload, "preview_url">> = {};
  for (const [k, v] of Object.entries(map)) {
    out[k] = { filename: v.filename, data_b64: v.data_b64, content_type: v.content_type, caption: v.caption };
  }
  return out;
}

export const api = {
  health: () => req<{ status: string; storage_mode: string; auth_required: boolean }>("/api/health"),
  checkAuth: (password: string) =>
    req<{ ok: boolean }>("/api/auth/check", { method: "POST", body: JSON.stringify({ password }) }),

  getSystemStatus: () => req<SystemStatus>("/api/system/status"),
  testGemini: () => req<{ ok: boolean; model: string; key_index: number; total_s: number }>("/api/system/test-gemini", { method: "POST" }),
  resetCircuits: () => req<{ ok: boolean }>("/api/system/reset-circuits", { method: "POST" }),
  testNotion: () => req<{ ok: boolean; message: string }>("/api/system/test-notion", { method: "POST" }),
  getConfig: () => req<AppConfig>("/api/config"),
  updateConfig: (patch: Partial<AppConfig>) =>
    req<AppConfig>("/api/config", { method: "PUT", body: JSON.stringify(patch) }),

  getQueue: (refresh = false) => req<AnkiQueue>(`/api/anki/queue?refresh=${refresh}`),
  enqueueAnswer: (payload: { card_id: number; ease: number; deck?: string; frente?: string }) =>
    req<{ ok: boolean; total_respostas: number }>("/api/anki/queue/answer", { method: "POST", body: JSON.stringify(payload) }),
  enqueueEdit: (payload: { note_id: number; frente: string; verso: string }) =>
    req<{ ok: boolean; total_edicoes: number }>("/api/anki/queue/edit", { method: "POST", body: JSON.stringify(payload) }),
  enqueueNew: (cards: V4Card[], deck: string) =>
    req<{ ok: boolean; added: number; total_novos: number }>("/api/anki/queue/new", { method: "POST", body: JSON.stringify({ cards, deck }) }),
  ackQueue: (payload: {
    applied_answers: Array<{ card_id: number; ease: number }>;
    applied_note_ids: number[];
    applied_new_fingerprints: string[];
  }) => req<{ removed: Record<string, number>; remaining: Record<string, number>; queue: AnkiQueue }>("/api/anki/queue/ack", { method: "POST", body: JSON.stringify(payload) }),

  getAgenda: (refresh = false) => req<{ agenda_data: string; agenda_idx: number; cards: AgendaCard[] }>(`/api/anki/agenda?refresh=${refresh}`),
  saveAgenda: (payload: { agenda_data: string; agenda_idx: number; cards: AgendaCard[] }) =>
    req<{ ok: boolean; count: number; agenda_data: string }>("/api/anki/agenda", { method: "POST", body: JSON.stringify(payload) }),

  acervoSummary: (refresh = false) =>
    req<{ stats: { total: number }; issue_counts: Record<string, number>; flagged_count: number; uses_fts5: boolean }>(`/api/anki/acervo/summary?refresh=${refresh}`),
  acervoSearch: (q: string, filtro: string, limit = 50) =>
    req<{ total_acervo: number; returned: number; items: Array<{ index: number; total_len: number; has_image: boolean; preview: string; card: V4Card }> }>(
      `/api/anki/acervo/search?q=${encodeURIComponent(q)}&filtro=${encodeURIComponent(filtro)}&limit=${limit}`
    ),
  acervoDuplicates: () =>
    req<{ pairs: Array<{ index_a: number; index_b: number; similarity: number; preview_a: string; preview_b: string }> }>("/api/anki/acervo/duplicates"),
  acervoReplace: (index: number, card: V4Card, enqueue_edit = true) =>
    req<{ ok: boolean; index: number; enqueued_edit: boolean }>("/api/anki/acervo/replace", { method: "POST", body: JSON.stringify({ index, card, enqueue_edit }) }),
  acervoImport: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ ok: boolean; count: number }>("/api/anki/acervo/import", { method: "POST", body: fd }, false);
  },

  generateCards: (body: { source_text: string; qtd: number; foco_usuario: string; default_tag: string; mode: string; model_override: string | null }) =>
    req<Envelope<{ cards: V4Card[] }>>("/api/anki/generate", { method: "POST", body: JSON.stringify(body) }),
  generateQuestion: (fd: FormData) =>
    req<Envelope<{ gabarito_identificado: string; raciocinio_curto: string; cards: V4Card[] }>>("/api/anki/generate-question", { method: "POST", body: fd }, false),
  optimizeCard: (body: {
    card: V4Card;
    objetivo: string;
    instrucao_pontual: string;
    respostas_usuario?: Record<string, string>;
    forcar_continuar?: boolean;
    mode: string;
    model_override: string | null;
  }, signal?: AbortSignal) => req<Envelope<{ card: V4Card | null }>>("/api/anki/optimize", { method: "POST", body: JSON.stringify(body), signal }),
  editCardSpec: (body: { card: V4Card; instruction: string; mode: string; model_override: string | null }, signal?: AbortSignal) =>
    req<Envelope<{ card: V4Card }>>("/api/anki/edit-spec", { method: "POST", body: JSON.stringify(body), signal }),
  exportStrict: (cards: V4Card[], allow_images = false) =>
    req<{ text: string; exported: number; blocked: Array<{ index: number; reasons: string[] }>; avisos: string[] }>("/api/anki/export", { method: "POST", body: JSON.stringify({ cards, allow_images }) }),

  pdfChunks: (file: File, maxChars = 9500) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("max_chars", String(maxChars));
    return req<{ filename: string; total_chars: number; chunks: Array<{ index: number; title: string; text: string; chars: number }> }>("/api/pdf/chunks", { method: "POST", body: fd }, false);
  },

  notionSearch: (q: string) =>
    req<{ pages: Array<{ id: string; title: string; url: string; last_edited_time: string }> }>(`/api/notion/search?q=${encodeURIComponent(q)}`),
  notionReadPage: (pageId: string) =>
    req<{ page_id: string; title: string; markdown: string; media: NotionMediaItem[]; unsupported_blocks: Array<{ id: string; type: string }>; can_replace_original: boolean }>(
      `/api/notion/page/${encodeURIComponent(pageId)}`
    ),
  notionLiveStep: (body: { current_doc: NotionDoc | null; tema_aula: string; novo_topico: string; instrucao_extra: string; mode: string; model_override: string | null }) =>
    req<Envelope<{ doc: NotionDoc; touched_indices: number[]; acao_aplicada: string }>>("/api/notion/live-step", { method: "POST", body: JSON.stringify(body) }),
  notionOptimize: (body: {
    source_markdown: string;
    titulo_atual: string;
    instrucao_usuario: string;
    media_items: NotionMediaItem[];
    unsupported_blocks: Array<{ id: string; type: string }>;
    mode: string;
    model_override: string | null;
  }) => req<Envelope<{ doc: NotionDoc; audit: Record<string, number>; unsupported_blocks: Array<{ id: string; type: string }>; can_replace_original: boolean }>>("/api/notion/optimize", { method: "POST", body: JSON.stringify(body) }),
  notionFromMaterial: (body: { tema: string; material_trecho: string; instrucao_usuario: string; mode: string; model_override: string | null }) =>
    req<Envelope<{ doc: NotionDoc }>>("/api/notion/generate-material", { method: "POST", body: JSON.stringify(body) }),
  notionPolish: (body: {
    doc: NotionDoc;
    foco_estetico: string;
    media_items: NotionMediaItem[];
    mode: string;
    model_override: string | null;
  }) =>
    req<
      Envelope<{
        doc: NotionDoc;
        audit: Record<string, number>;
        melhorias_aplicadas: string[];
        stats: { blocos_antes: number; blocos_depois: number; chars_antes: number; chars_depois: number };
      }>
    >("/api/notion/polish", { method: "POST", body: JSON.stringify(body) }),
  notionPublishNew: (parent_page_id: string, doc: NotionDoc, extra_images: Record<string, ExtraImageUpload>) =>
    req<{ id: string; url: string; title: string }>("/api/notion/publish-new", { method: "POST", body: JSON.stringify({ parent_page_id, doc, extra_images: stripPreviewUrls(extra_images) }) }),
  notionReplace: (body: {
    page_id: string;
    doc: NotionDoc;
    media_items: NotionMediaItem[];
    unsupported_blocks: Array<{ id: string; type: string }>;
    extra_images: Record<string, ExtraImageUpload>;
  }) => req<{ deleted: number; appended: number; preserved_images: number; snapshot: string }>("/api/notion/replace", {
    method: "POST",
    body: JSON.stringify({ ...body, extra_images: stripPreviewUrls(body.extra_images) }),
  }),
  notionDrafts: () => req<{ drafts: Array<{ titulo: string; atualizado_em: string; doc: NotionDoc }> }>("/api/notion/drafts"),
  notionSaveDraft: (doc: NotionDoc) =>
    req<{ ok: boolean; count: number }>("/api/notion/drafts", { method: "POST", body: JSON.stringify({ doc }) }),
};
