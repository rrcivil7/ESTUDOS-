export interface AnkiAnswerSrsState {
  ivl?: number;
  factor?: number;
  reps?: number;
  lapses?: number;
  queue?: number;
  type?: number;
  step?: number;
  due_date?: string;
  next_reviews?: string[];
}


export interface RestoreApkgMediaResult {
  dry_run: boolean;
  archive_files: number;
  matched_files: number;
  missing_files: number;
  cards_agenda: number;
  cards_acervo: number;
  uploaded: number;
  sample_files?: string[];
  message?: string;
}


export interface MedicalImageItem {
  id: string;
  source: string;
  title: string;
  caption: string;
  thumb_url: string;
  image_url: string;
  page_url: string;
  width: number;
  height: number;
  trust_tier?: "high" | "medium" | "standard";
  ai_verdict?: "exact" | "related" | "reject" | "";
  ai_reason?: string;
  relevance_score?: number;
}

export interface MedicalImageSuggestion {
  label: string;
  reason: string;
  query: string;
  query_en?: string;
  query_pt?: string;
  exclude_terms?: string[];
  must_match_any?: string[];
  modality?: string;
}

export interface MedicalImageLibraryItem {
  id: string;
  image_url: string;
  thumb_url: string;
  title: string;
  caption: string;
  source: string;
  tags: string[];
  card_topic: string;
  uses: number;
  context_match?: boolean;
  last_used_at?: string;
}

export interface MedicalImageBatchTriageItem {
  id: string;
  has_image: boolean;
  needs_image: "high" | "medium" | "low";
  reason: string;
  label: string;
  query_en: string;
  query_pt: string;
  exclude_terms: string[];
  must_match_any?: string[];
  modality: string;
}

import { recordTokenUsage } from "./tokenUsageStore.ts";
import type { AiStageMeta, UsageBreakdown } from "./tokenUsageStore.ts";
export type { AiStageMeta, UsageBreakdown };
import { getStoredSession, getValidAccessToken } from "./supabaseAuth.ts";
import type { UserVault, UserVaultKeyItem, UserVaultUpdate } from "./types";
export type { UserVault, UserVaultKeyItem, UserVaultUpdate };
import type {
  AgendaCard,
  AnkiCollectionAiSearchResponse,
  AnkiCollectionResponse,
  AnkiQueue,
  AppConfig,
  CollectionQuickFilter,
  CollectionSortBy,
  Envelope,
  ExtraImageUpload,
  NotionChildPageRef,
  NotionDoc,
  NotionMediaItem,
  NotionPageSummary,
  SessionCreds,
  SystemStatus,
  V4Card,
} from "./types";

export type StudyMode = "rapida" | "estrategica";

const SESSION_PWD_KEY = "estudos_v2_session_pwd";
const LEGACY_SESSION_KEY = "estudos_v2_session_creds";
const LOCAL_CONSOLE_KEY = "estudos_v2_console_config";

export function loadSessionCreds(): SessionCreds {
  const appPassword = "";
  let geminiKeys = "";
  let notionToken = "";
  let notionParent = "";
  let ankiUrl = "http://127.0.0.1:8765";

  try {
    sessionStorage.removeItem(SESSION_PWD_KEY);
    localStorage.removeItem(SESSION_PWD_KEY);
    const legacyRaw = sessionStorage.getItem(LEGACY_SESSION_KEY);
    if (legacyRaw) {
      const p = JSON.parse(legacyRaw);
      geminiKeys = String(p.geminiKeys || "");
      notionToken = String(p.notionToken || "");
      notionParent = String(p.notionParent || "");
      ankiUrl = String(p.ankiUrl || ankiUrl);
    }
  } catch {
    // ignora sessionStorage indisponivel
  }

  try {
    const localRaw = localStorage.getItem(LOCAL_CONSOLE_KEY);
    if (localRaw) {
      const p = JSON.parse(localRaw);
      if (p.geminiKeys !== undefined) geminiKeys = String(p.geminiKeys || "");
      if (p.notionToken !== undefined) notionToken = String(p.notionToken || "");
      if (p.notionParent !== undefined) notionParent = String(p.notionParent || "");
      if (p.ankiUrl !== undefined && String(p.ankiUrl).trim()) ankiUrl = String(p.ankiUrl);
    }
  } catch {
    // ignora localStorage indisponivel
  }

  return { appPassword, geminiKeys, notionToken, notionParent, ankiUrl };
}

export function saveSessionCreds(creds: SessionCreds): void {
  try {
    sessionStorage.removeItem(SESSION_PWD_KEY);
    localStorage.removeItem(SESSION_PWD_KEY);
    sessionStorage.removeItem(LEGACY_SESSION_KEY);
  } catch {
    // ignora
  }

  try {
    localStorage.setItem(
      LOCAL_CONSOLE_KEY,
      JSON.stringify({
        geminiKeys: creds.geminiKeys || "",
        notionToken: creds.notionToken || "",
        notionParent: creds.notionParent || "",
        ankiUrl: creds.ankiUrl || "http://127.0.0.1:8765",
      })
    );
  } catch {
    // ignora
  }
}

export function clearLocalConsoleCreds(): void {
  try {
    localStorage.removeItem(LOCAL_CONSOLE_KEY);
  } catch {
    // ignora
  }
}

const API_BASE = (import.meta.env?.VITE_API_BASE || "").replace(/\/+$/, "");

function authHeaders(isJson = true, bearerToken?: string): Record<string, string> {
  const h: Record<string, string> = {};
  if (isJson) h["Content-Type"] = "application/json";
  const token = (bearerToken !== undefined ? bearerToken : getStoredSession()?.access_token || "").trim();
  if (token) {
    h["Authorization"] = `Bearer ${token}`;
    return h;
  }
  const c = loadSessionCreds();
  if (c.geminiKeys) h["X-Gemini-Keys"] = c.geminiKeys;
  if (c.notionToken) h["X-Notion-Token"] = c.notionToken;
  if (c.notionParent) h["X-Notion-Parent"] = c.notionParent;
  return h;
}

export interface AiMeta {
  provider: "gemini" | "openrouter" | string;
  model_used: string;
  elapsed_s: number;
  fallback_used: boolean;
  prompt_tokens?: number;
  completion_tokens?: number;
  cached_tokens?: number;
  reasoning_tokens?: number;
  cost_usd?: number;
  cost_source?: string;
  service_tier?: string;
  grounding_sources?: GroundingSource[];
  daily_cap_hit?: boolean;
  primary_elapsed_s?: number;
  client_elapsed_s?: number;
  http_overhead_s?: number;
  etapas?: AiStageMeta[];
  usage_breakdown?: UsageBreakdown;
}

export interface GroundingSource {
  title: string;
  uri: string;
  domain?: string;
}

export interface GuidelineAuditFinding {
  trecho: string;
  problema: string;
  correcao: string;
  diretriz: string;
}

export interface GuidelineAuditData {
  status: "atualizado" | "atencao" | "erro_encontrado";
  resumo: string;
  achados: GuidelineAuditFinding[];
  fontes: GroundingSource[];
  usou_busca_web: boolean;
  card_sugerido: V4Card | null;
}

export interface BatchOptimizePreviewData {
  drafts: Record<string, V4Card>;
  notas: Record<string, string>;
  skipped_ids: string[];
  processed_count: number;
}

export type AiEnvelope<T> = Envelope<T> & Partial<AiMeta>;

export interface CardChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface CardChatData {
  resposta_usuario: string;
  atualizou_card: boolean;
  resumo_mudanca: string;
  card: V4Card | null;
  grounding_sources?: GroundingSource[];
}

export type SplitOriginalAction = "suspend" | "replace" | "keep";

export interface SplitPlanFragment {
  id: string;
  titulo: string;
  tipo: string;
  foco: string;
  manter_conteudo: string;
  frente_sugerida: string;
  deck: string;
  tags: string[];
  incluir_imagens: boolean;
  instrucao_extra?: string;
}

export interface SplitPlanData {
  vale_fragmentar: boolean;
  motivo: string;
  fragmentos: SplitPlanFragment[];
  origem_deck: string;
  origem_tags: string[];
  tem_imagens: boolean;
}

export interface SplitGeneratedCard extends V4Card {
  fragment_id?: string;
  titulo?: string;
  tipo?: string;
  incluir_imagens?: boolean;
  model_used?: string;
  provider?: string;
  elapsed_s?: number;
}

export interface SplitGenerateError {
  id: string;
  titulo: string;
  erro: string;
}

export interface SplitGenerateData {
  cards: SplitGeneratedCard[];
  erros: SplitGenerateError[];
  origem_deck: string;
  origem_tags: string[];
}

export interface SplitApplyResult {
  ok: boolean;
  acao_original: SplitOriginalAction;
  original_atualizado: boolean;
  agenda_updated: boolean;
  acervo_updated: boolean;
  enqueued_edit: boolean;
  total_edicoes?: number;
  replaced_with?: { frente: string; deck: string; tags: string[] } | null;
  added_new: number;
  total_novos: number;
  avisos: string[];
}

function fmtSecsPt(v: number): string {
  return `${Math.max(0, v).toFixed(1).replace(".", ",")}s`;
}

function shortModelName(model?: string): string {
  return String(model || "").replace(/^[^/]+\//, "");
}

function compactStageLabel(stage: AiStageMeta): string {
  if (stage.stage === "revisor_ptbr") return "Revisor PT-BR";
  if (stage.stage === "auditoria_chat") return "Auditoria";
  if (stage.stage === "auditoria_diretriz") return "Diretriz Web";
  if (stage.stage === "retry_truncamento") return "Retry";
  if (stage.stage === "filtro_ptbr") return "Filtro PT-BR";
  return shortModelName(stage.model) || stage.label || stage.stage;
}

export function formatProviderLabel(
  provider?: string,
  serviceTier?: string,
  costSource?: string
): string {
  const p = String(provider || "").toLowerCase();
  const tier = String(serviceTier || "").toLowerCase();
  const src = String(costSource || "").toLowerCase();
  if (p === "gemini_paid") {
    if (tier === "flex" || src === "estimated_flex") return "Gemini Pago Flex";
    return "Gemini Pago";
  }
  if (p === "gemini" || p === "gemini_free") return "Gemini Grátis";
  if (p === "openrouter") return "OpenRouter";
  if (p === "local") return "Local";
  return String(provider || "");
}

/** Ex.: `glm-5.4 (2,7s) + Revisor PT-BR (4,5s) · 7,3s` ou `Gemini Pago Flex · gemini-helium · 2,7s`. */
export function formatAiMeta(meta?: Partial<AiMeta> | null): string {
  if (!meta || !meta.provider || !meta.model_used) return "";
  const provider = formatProviderLabel(meta.provider, meta.service_tier, meta.cost_source);
  const model = shortModelName(meta.model_used);
  const serverSecs = typeof meta.elapsed_s === "number" ? meta.elapsed_s : undefined;
  const clientSecs = typeof meta.client_elapsed_s === "number" ? meta.client_elapsed_s : undefined;
  const showClientNote =
    serverSecs !== undefined && clientSecs !== undefined && clientSecs - serverSecs >= 0.6;

  const etapas = Array.isArray(meta.etapas) ? meta.etapas : [];
  const primaryStage = etapas.find(
    (s) => s.stage === "geracao" || s.stage === "geracao_split" || s.stage === "chat"
  );
  const extraStages = etapas.filter((s) => {
    if (s === primaryStage) return false;
    if (s.status === "pulado") return false;
    if (s.stage === "filtro_ptbr") return s.status === "corrigido";
    return true;
  });

  if (primaryStage && extraStages.length > 0) {
    const parts: string[] = [
      `${shortModelName(primaryStage.model || meta.model_used)} (${fmtSecsPt(primaryStage.elapsed_s)})`,
    ];
    for (const s of extraStages) {
      const label = compactStageLabel(s);
      if (s.stage === "filtro_ptbr") {
        parts.push(`${label} (corrigiu)`);
      } else if (s.status === "erro") {
        const isTimeout = String(s.detail || "").toLowerCase().includes("timeout");
        parts.push(`${label} (${fmtSecsPt(s.elapsed_s)}${isTimeout ? " timeout" : " erro"})`);
      } else {
        parts.push(`${label} (${fmtSecsPt(s.elapsed_s)})`);
      }
    }
    const totalShown = showClientNote ? clientSecs! : (serverSecs ?? primaryStage.elapsed_s);
    const totalLabel = showClientNote ? `Total real ${fmtSecsPt(totalShown)}` : `Total ${fmtSecsPt(totalShown)}`;
    return `${parts.join(" + ")} · ${totalLabel}`;
  }

  const secs = serverSecs !== undefined ? ` · ${fmtSecsPt(serverSecs)}` : "";
  const extraNet = showClientNote ? ` (real ${fmtSecsPt(clientSecs!)})` : "";
  return `${provider} · ${model}${secs}${extraNet}`;
}

export function extractAiMeta(env?: Partial<AiMeta> | null): AiMeta | null {
  if (!env || !env.provider || !env.model_used) return null;
  const serverElapsed = Number(env.elapsed_s ?? 0);
  const clientElapsed =
    typeof env.client_elapsed_s === "number" && env.client_elapsed_s >= 0
      ? Number(env.client_elapsed_s)
      : undefined;
  const httpOverhead =
    typeof env.http_overhead_s === "number" && env.http_overhead_s >= 0
      ? Number(env.http_overhead_s)
      : clientElapsed !== undefined
      ? Math.max(0, Math.round((clientElapsed - serverElapsed) * 10) / 10)
      : undefined;
  return {
    provider: env.provider,
    model_used: env.model_used,
    elapsed_s: serverElapsed,
    fallback_used: Boolean(env.fallback_used),
    prompt_tokens: Number(env.prompt_tokens ?? 0),
    completion_tokens: Number(env.completion_tokens ?? 0),
    cached_tokens: Number(env.cached_tokens ?? 0),
    reasoning_tokens: Number(env.reasoning_tokens ?? 0),
    cost_usd: Number(env.cost_usd ?? 0),
    cost_source: env.cost_source ? String(env.cost_source) : undefined,
    service_tier: env.service_tier ? String(env.service_tier) : undefined,
    grounding_sources:
      Array.isArray(env.grounding_sources) && env.grounding_sources.length > 0
        ? env.grounding_sources
        : undefined,
    daily_cap_hit: Boolean(env.daily_cap_hit) || undefined,
    primary_elapsed_s:
      typeof env.primary_elapsed_s === "number" && env.primary_elapsed_s >= 0
        ? Number(env.primary_elapsed_s)
        : undefined,
    client_elapsed_s: clientElapsed,
    http_overhead_s: httpOverhead,
    etapas: Array.isArray(env.etapas) && env.etapas.length > 0 ? env.etapas : undefined,
    usage_breakdown:
      env.usage_breakdown && Array.isArray(env.usage_breakdown.by_model)
        ? env.usage_breakdown
        : undefined,
  };
}

/** Ex.: `Total: 24,3s · 6x OpenRouter (claude-haiku-5.5) · Cache: 72% · ~US$ 0,009` */
export function formatBatchAiMeta(
  metas: Array<Partial<AiMeta> | null | undefined>,
  wallTotalS: number
): string {
  const counts = new Map<string, number>();
  let totalPromptTokens = 0;
  let totalCachedTokens = 0;
  let totalCostUsd = 0;
  for (const m of metas) {
    if (!m || !m.provider || !m.model_used) continue;
    const provider =
      m.provider === "openrouter"
        ? "OpenRouter"
        : m.provider === "gemini"
        ? "Gemini"
        : String(m.provider);
    const model = String(m.model_used).replace(/^[^/]+\//, "");
    const key = `${provider} (${model})`;
    counts.set(key, (counts.get(key) || 0) + 1);
    totalPromptTokens += Number(m.prompt_tokens ?? 0);
    totalCachedTokens += Number(m.cached_tokens ?? 0);
    if (String(m.provider).toLowerCase() !== "gemini") {
      totalCostUsd += Number(m.cost_usd ?? 0);
    }
  }
  const totalStr = `Total: ${wallTotalS.toFixed(1).replace(".", ",")}s`;
  if (counts.size === 0) return totalStr;
  const parts = Array.from(counts.entries()).map(([label, cnt]) => `${cnt}x ${label}`);
  const cachePct = totalPromptTokens > 0 ? Math.round((100 * totalCachedTokens) / totalPromptTokens) : 0;
  if (cachePct > 0) parts.push(`Cache: ${cachePct}%`);
  if (totalCostUsd > 0) parts.push(`~US$ ${totalCostUsd.toFixed(3).replace(".", ",")}`);
  return `${totalStr} · ${parts.join(" · ")}`;
}

export class ApiError extends Error {
  status: number;
  transient: boolean;
  detailData?: unknown;

  constructor(message: string, status = 0, transient = false, detailData?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.transient = transient;
    this.detailData = detailData;
  }
}

export function isTransientNetworkError(err: unknown): boolean {
  if (err instanceof ApiError) return err.transient;
  if (!(err instanceof Error)) return false;
  const msg = err.message.toLowerCase();
  return (
    err.name === "AbortError" ||
    msg.includes("failed to fetch") ||
    msg.includes("networkerror") ||
    msg.includes("network request failed") ||
    msg.includes("load failed") ||
    msg.includes("timeout") ||
    msg.includes("offline")
  );
}

async function req<T>(
  path: string,
  init?: RequestInit,
  isJson = true,
  timeoutMs = 35000
): Promise<T> {
  const startedAt = Date.now();
  const perfStart = typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : startedAt;
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  if (init?.signal) {
    if (init.signal.aborted) controller.abort();
    else init.signal.addEventListener("abort", () => controller.abort(), { once: true });
  }

  const isPublicRoute = path === "/api/health" || path.startsWith("/api/auth/check");
  const bearer = isPublicRoute ? "" : await getValidAccessToken();
  const doFetch = (tok: string) =>
    fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
      headers: { ...authHeaders(isJson, tok), ...(init?.headers as Record<string, string> | undefined) },
    });
  let res: Response;
  try {
    res = await doFetch(bearer);
    if (!isPublicRoute && res.status === 401 && getStoredSession()?.refresh_token) {
      const refreshed = await getValidAccessToken({ forceRefresh: true, failedToken: bearer });
      if (refreshed && refreshed !== bearer) {
        res = await doFetch(refreshed);
      }
    }
  } catch (err) {
    window.clearTimeout(timer);
    if (err instanceof Error && err.name === "AbortError") {
      if (init?.signal?.aborted) {
        throw err;
      }
      const elapsedS = Math.max(1, Math.round((Date.now() - startedAt) / 1000));
      throw new ApiError(
        `Tempo esgotado após ${elapsedS}s — o servidor pode estar acordando (cold start) ou a página do Notion demorou para responder.`,
        0,
        true
      );
    }
    throw new ApiError("Sem conexão com o servidor. Verifique sua internet.", 0, true);
  } finally {
    window.clearTimeout(timer);
  }

  const text = await res.text();
  const perfEnd = typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : Date.now();
  const clientElapsedS = Math.max(0, Math.round(((perfEnd - perfStart) / 1000) * 10) / 10);
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const rawDetailAny = (data as { detail?: unknown } | null)?.detail;
    const isJsonDetail = rawDetailAny !== null && typeof rawDetailAny === "object";
    const rawDetail = isJsonDetail
      ? String((rawDetailAny as { message?: unknown }).message ?? JSON.stringify(rawDetailAny))
      : (rawDetailAny as string | undefined);
    // Repassa o detail JSON real (502/503/504 da IA) em vez da mensagem genérica de reinício.
    const detail = isJsonDetail ? rawDetail || `Erro HTTP ${res.status}` : formatHttpErrorDetail(res.status, text, rawDetail);
    const transient = res.status >= 500 || res.status === 429;
    throw new ApiError(detail, res.status, transient, isJsonDetail ? rawDetailAny : undefined);
  }
  if (data && typeof data === "object") {
    const obj = data as Record<string, unknown>;
    const tel = obj.usage_telemetry ?? obj.telemetry ?? obj.telemetria;
    const hasAiMeta = Boolean(tel && typeof tel === "object") || Boolean(obj.model_used) || Boolean(obj.etapas);
    if (hasAiMeta) {
      obj.client_elapsed_s = clientElapsedS;
      if (typeof obj.elapsed_s === "number") {
        obj.http_overhead_s = Math.max(0, Math.round((clientElapsedS - obj.elapsed_s) * 10) / 10);
      }
    }
    if (tel && typeof tel === "object") {
      const telObj = tel as Record<string, unknown>;
      telObj.client_elapsed_s = clientElapsedS;
      if (!telObj.etapas && Array.isArray(obj.etapas)) {
        telObj.etapas = obj.etapas;
      }
      if (typeof telObj.elapsed_s !== "number" && typeof obj.elapsed_s === "number") {
        telObj.elapsed_s = obj.elapsed_s;
      }
      recordTokenUsage(telObj);
    }
  }
  return data as T;
}

export function formatHttpErrorDetail(status: number, rawText: string, parsedDetail?: string): string {
  const trimmed = String(rawText || "").trimStart().toLowerCase();
  const trimmedDetail = String(parsedDetail || "").trimStart().toLowerCase();
  const isHtmlBody =
    trimmed.startsWith("<!doctype") ||
    trimmed.startsWith("<html") ||
    trimmedDetail.startsWith("<!doctype") ||
    trimmedDetail.startsWith("<html");
  if (status === 502 || status === 503 || status === 504 || isHtmlBody) {
    return `O servidor reiniciou ou atingiu o limite temporário (HTTP ${status}). Aguarde alguns segundos e tente novamente.`;
  }
  return parsedDetail || `Erro HTTP ${status}`;
}

function stripPreviewUrls(map: Record<string, ExtraImageUpload>) {
  const out: Record<string, Omit<ExtraImageUpload, "preview_url">> = {};
  for (const [k, v] of Object.entries(map)) {
    out[k] = { filename: v.filename, data_b64: v.data_b64, content_type: v.content_type, caption: v.caption };
  }
  return out;
}

export const api = {
  health: () =>
    req<{
      status: string;
      storage_mode: string;
      auth_required: boolean;
      supabase_configured?: boolean;
      supabase_url?: string;
      supabase_anon_key?: string;
      legacy_password_enabled?: boolean;
      gemini_keys_total?: number;
      gemini_keys_active?: number;
    }>("/api/health"),
  checkAuth: (password: string) =>
    req<{ ok: boolean }>("/api/auth/check", { method: "POST", body: JSON.stringify({ password }) }),
  getAuthMe: () => req<UserVault>("/api/auth/me"),
  getUserKeys: () => req<UserVault>("/api/user/keys"),
  updateUserKeys: (patch: UserVaultUpdate) =>
    req<UserVault>("/api/user/keys", { method: "PUT", body: JSON.stringify(patch) }),

  getSystemStatus: () => req<SystemStatus>("/api/system/status"),
  testGemini: () => req<{ ok: boolean; model: string; key_index: number; total_s: number }>("/api/system/test-gemini", { method: "POST" }),
  resetCircuits: () => req<{ ok: boolean }>("/api/system/reset-circuits", { method: "POST" }),
  testNotion: () => req<{ ok: boolean; message: string }>("/api/system/test-notion", { method: "POST" }),
  getConfig: () => req<AppConfig>("/api/config"),
  updateConfig: (patch: Partial<AppConfig>) =>
    req<AppConfig>("/api/config", { method: "PUT", body: JSON.stringify(patch) }),

  getQueue: (refresh = false) => req<AnkiQueue>(`/api/anki/queue?refresh=${refresh}`),
  enqueueAnswer: (payload: { card_id: number; ease: number; deck?: string; frente?: string }) =>
    req<{ ok: boolean; total_respostas: number; srs?: AnkiAnswerSrsState | null }>("/api/anki/queue/answer", { method: "POST", body: JSON.stringify(payload) }),
  undoAnswer: (payload: { card_id: number; ease?: number; data?: string }) =>
    req<{ ok: boolean; removed: boolean; total_respostas: number }>("/api/anki/undo", { method: "POST", body: JSON.stringify(payload) }),
  enqueueEdit: (payload: { note_id: number; frente: string; verso: string }) =>
    req<{ ok: boolean; total_edicoes: number }>("/api/anki/queue/edit", { method: "POST", body: JSON.stringify(payload) }),
  enqueueNew: (cards: V4Card[], deck: string) =>
    req<{ ok: boolean; added: number; total_novos: number }>("/api/anki/queue/new", { method: "POST", body: JSON.stringify({ cards, deck }) }),
  ackQueue: (payload: {
    applied_answers: Array<{ card_id: number; ease: number }>;
    applied_note_ids: number[];
    applied_edit_card_ids?: number[];
    applied_new_fingerprints: string[];
  }) => req<{ removed: Record<string, number>; remaining: Record<string, number>; queue: AnkiQueue }>("/api/anki/queue/ack", { method: "POST", body: JSON.stringify(payload) }),

  getAgenda: (refresh = false) => req<{ agenda_data: string; agenda_idx: number; cards: AgendaCard[] }>(`/api/anki/agenda?refresh=${refresh}`),
  saveAgenda: (payload: { agenda_data: string; agenda_idx: number; anchor_due?: number; cards: AgendaCard[] }) =>
    req<{ ok: boolean; count: number; agenda_data: string; pruned_srs?: number }>("/api/anki/agenda", { method: "POST", body: JSON.stringify(payload) }),
  saveAgendaCard: (payload: {
    index?: number;
    card_id?: number;
    note_id?: number;
    card: V4Card;
    enqueue_edit?: boolean;
  }) =>
    req<{ ok: boolean; card: AgendaCard; enqueued_edit: boolean; acervo_updated?: boolean }>("/api/anki/agenda/card", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  getCollection: (
    params: {
      q?: string;
      deck?: string;
      tag?: string;
      status?: "all" | "active" | "suspended";
      quick_filter?: CollectionQuickFilter;
      sort_by?: CollectionSortBy;
      sort_dir?: "asc" | "desc";
      limit?: number;
      offset?: number;
      refresh?: boolean;
    } = {},
    opts?: { signal?: AbortSignal }
  ) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.deck) qs.set("deck", params.deck);
    if (params.tag) qs.set("tag", params.tag);
    if (params.status) qs.set("status", params.status);
    if (params.quick_filter && params.quick_filter !== "all") qs.set("quick_filter", params.quick_filter);
    if (params.sort_by && params.sort_by !== "default") qs.set("sort_by", params.sort_by);
    if (params.sort_dir) qs.set("sort_dir", params.sort_dir);
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    if (params.offset !== undefined) qs.set("offset", String(params.offset));
    if (params.refresh) qs.set("refresh", "true");
    return req<AnkiCollectionResponse>(`/api/anki/collection?${qs.toString()}`, { signal: opts?.signal });
  },
  aiSearchCollection: (
    body: {
      query: string;
      deck?: string;
      tag?: string;
      status?: "all" | "active" | "suspended";
      limit?: number;
      mode?: "fast" | "deep";
    },
    opts?: { signal?: AbortSignal }
  ) =>
    req<AnkiCollectionAiSearchResponse>(
      "/api/anki/collection/ai-search",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      65_000
    ),
  syncCollectionSnapshot: (
    payload:
      | V4Card[]
      | { cards: V4Card[]; chunk_index?: number; total_chunks?: number; replace?: boolean }
  ) => {
    const body = Array.isArray(payload) ? { cards: payload } : payload;
    return req<{ ok: boolean; count: number; chunk_index?: number; total_chunks?: number; replaced?: boolean }>(
      "/api/anki/collection/snapshot",
      {
        method: "POST",
        body: JSON.stringify(body),
      },
      true,
      60000
    );
  },
  updateCollectionCard: (payload: {
    card_id?: number;
    note_id?: number;
    index?: number | null;
    frente?: string;
    verso?: string;
    deck?: string;
    new_deck?: string;
    tags?: string[];
    suspended?: boolean;
    enqueue_edit?: boolean;
  }) =>
    req<{
      ok: boolean;
      card: AgendaCard;
      acervo_updated: boolean;
      agenda_updated: boolean;
      enqueued_edit: boolean;
      total_edicoes?: number;
    }>("/api/anki/collection/card", {
      method: "PUT",
      body: JSON.stringify({
        ...payload,
        index: payload.index ?? undefined,
      }),
    }),
  collectionBulk: (payload: {
    targets: Array<{ card_id?: number; note_id?: number; index?: number | null }>;
    action: "move_deck" | "add_tags" | "remove_tags" | "set_tags" | "suspend" | "unsuspend" | "update";
    deck?: string;
    new_deck?: string;
    tags?: string[];
    add_tags?: string[];
    remove_tags?: string[];
    suspended?: boolean;
    enqueue_edit?: boolean;
  }) =>
    req<{
      ok: boolean;
      updated_count: number;
      updated_cards: AgendaCard[];
      acervo_updated: boolean;
      agenda_updated: boolean;
      enqueued_edits: number;
      total_edicoes?: number;
    }>("/api/anki/collection/bulk", {
      method: "POST",
      body: JSON.stringify({
        ...payload,
        targets: payload.targets.map((t) => ({
          ...(t.card_id !== undefined ? { card_id: t.card_id } : {}),
          ...(t.note_id !== undefined ? { note_id: t.note_id } : {}),
          ...(typeof t.index === "number" ? { index: t.index } : {}),
        })),
      }),
    }),

  acervoSummary: (refresh = false) =>
    req<{ stats: { total: number }; issue_counts: Record<string, number>; flagged_count: number; uses_fts5: boolean }>(`/api/anki/acervo/summary?refresh=${refresh}`),
  acervoSearch: (q: string, filtro: string, limit = 50) =>
    req<{ total_acervo: number; returned: number; items: Array<{ index: number; total_len: number; has_image: boolean; preview: string; card: V4Card }> }>(
      `/api/anki/acervo/search?q=${encodeURIComponent(q)}&filtro=${encodeURIComponent(filtro)}&limit=${limit}`
    ),
  acervoDuplicates: () =>
    req<{ pairs: Array<{ index_a: number; index_b: number; similarity: number; preview_a: string; preview_b: string }> }>("/api/anki/acervo/duplicates"),
  acervoReplace: (index: number, card: V4Card, enqueue_edit = true) =>
    req<{ ok: boolean; index: number; enqueued_edit: boolean; card?: V4Card }>("/api/anki/acervo/replace", {
      method: "POST",
      body: JSON.stringify({ index, card, enqueue_edit }),
    }),
  listMissingMedia: () =>
    req<{ missing_files: string[]; count: number; cards_agenda: number; cards_acervo: number; repaired_from_cache?: number }>(
      "/api/anki/media/missing"
    ),
  restoreMediaBatch: (files: Array<{ filename: string; base64: string }>) =>
    req<{ uploaded: number; cards_agenda: number; cards_acervo: number }>(
      "/api/anki/media/restore-batch",
      { method: "POST", body: JSON.stringify({ files }) }
    ),
  restoreApkgMedia: (file: File, dryRun = true) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<RestoreApkgMediaResult>(`/api/anki/media/restore-apkg?dry_run=${dryRun ? "true" : "false"}`, {
      method: "POST",
      body: fd,
    });
  },
  acervoImport: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ ok: boolean; count: number }>("/api/anki/acervo/import", { method: "POST", body: fd }, false);
  },

  generateCards: (
    body: {
      source_text: string;
      qtd: number;
      foco_usuario: string;
      default_tag: string;
      study_mode?: StudyMode;
    },
    opts?: { signal?: AbortSignal }
  ) =>
    req<AiEnvelope<{ cards: V4Card[] }>>("/api/anki/generate", { method: "POST", body: JSON.stringify(body), signal: opts?.signal }, true, 180_000),
  generateQuestion: (fd: FormData, opts?: { signal?: AbortSignal }) =>
    req<AiEnvelope<{ gabarito_identificado: string; raciocinio_curto: string; cards: V4Card[] }>>(
      "/api/anki/generate-question",
      { method: "POST", body: fd, signal: opts?.signal },
      false,
      180_000
    ),
  searchMedicalImages: (body: {
    frente: string;
    verso: string;
    query?: string;
    limit?: number;
    lang?: "auto" | "pt-br" | "en";
    source?: "auto" | "google" | "serper" | "serpapi" | "medical" | "brave";
    verify?: boolean;
    exclude_terms?: string[];
  }) =>
    req<{
      queries: string[];
      suggestions?: MedicalImageSuggestion[];
      query_used: string;
      results: MedicalImageItem[];
      rejected_results?: MedicalImageItem[];
      ai_verified?: boolean;
      exclude_terms_used?: string[];
      lang_used?: string;
      provider_used?: string;
      google_configured?: boolean;
      configured_providers?: {
        serper?: boolean;
        serpapi?: boolean;
        brave?: boolean;
        google_cse?: boolean;
      };
    }>(
      "/api/anki/medical-images/search",
      {
        method: "POST",
        body: JSON.stringify(body),
      },
      true,
      45_000
    ),
  applyMedicalImage: (body: {
    frente: string;
    verso: string;
    image_url: string;
    thumb_url?: string;
    page_url?: string;
    title?: string;
    source?: string;
    caption?: string;
    placement?: string;
    instruction?: string;
    tags?: string[];
    save_to_library?: boolean;
  }) =>
    req<{
      frente: string;
      verso: string;
      image_url: string;
      placed_by: string;
      mirrored?: boolean;
      mirror_warning?: string;
    }>("/api/anki/medical-images/apply", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  uploadMedicalImage: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ image_url: string }>("/api/anki/medical-images/upload", { method: "POST", body: fd }, false, 30_000);
  },
  importMedicalImageUrl: (image_url: string) =>
    req<{ url: string; mirrored: boolean; mime?: string; bytes?: number }>(
      "/api/anki/medical-images/import-url",
      { method: "POST", body: JSON.stringify({ image_url }) },
      true,
      30_000
    ),
  triageBatchMedicalImages: (cards: { id: string; frente: string; verso: string }[]) =>
    req<{ items: MedicalImageBatchTriageItem[] }>(
      "/api/anki/medical-images/batch-triage",
      { method: "POST", body: JSON.stringify({ cards }) },
      true,
      45_000
    ),
  searchMedicalImageLibrary: (body: { query?: string; frente?: string; verso?: string; limit?: number }) =>
    req<{ items: MedicalImageLibraryItem[]; total: number }>(
      "/api/anki/medical-images/library/search",
      { method: "POST", body: JSON.stringify(body) },
      true,
      20_000
    ),
  deleteMedicalImageLibraryItem: (itemId: string) =>
    req<{ ok: boolean; total: number }>(
      `/api/anki/medical-images/library/${encodeURIComponent(itemId)}`,
      { method: "DELETE" }
    ),
  optimizeCard: (body: {
    card: V4Card;
    frente?: string;
    verso?: string;
    objetivo?: string;
    instrucao_extra?: string;
    instrucao_pontual?: string;
    trecho_selecionado?: string;
    study_mode?: StudyMode;
    respostas_usuario?: Record<string, string>;
    forcar_continuar?: boolean;
    prefer_openrouter?: boolean;
  }, opts?: { signal?: AbortSignal }) =>
    req<AiEnvelope<{ card: V4Card | null; nota_ia?: string }>>("/api/anki/optimize", { method: "POST", body: JSON.stringify(body), signal: opts?.signal }, true, 90_000),
  chatCard: (body: {
    card_atual: V4Card;
    card_original?: V4Card | null;
    mensagem: string;
    historico?: CardChatMessage[];
    trecho_selecionado?: string;
    contexto_extra?: string;
    study_mode?: StudyMode;
  }, opts?: { signal?: AbortSignal }) =>
    req<AiEnvelope<CardChatData>>(
      "/api/anki/card-chat",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      90_000
    ),
  auditCardGuidelines: (body: {
    card: V4Card;
    frente?: string;
    verso?: string;
    deck?: string;
    tags?: string[];
    foco_usuario?: string;
  }, opts?: { signal?: AbortSignal }) =>
    req<AiEnvelope<GuidelineAuditData>>(
      "/api/anki/audit-guidelines",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      90_000
    ),
  optimizeCardsBatchPreview: (body: {
    cards: Array<V4Card & { batch_key: string }>;
    skip_already_v4?: boolean;
    study_mode?: StudyMode;
    free_only?: boolean;
  }, opts?: { signal?: AbortSignal }) =>
    req<AiEnvelope<BatchOptimizePreviewData>>(
      "/api/anki/optimize-batch-preview",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      210_000
    ),
  editCardSpec: (body: {
    card: V4Card;
    frente?: string;
    verso?: string;
    instruction: string;
    instrucao_extra?: string;
    trecho_selecionado?: string;
    study_mode?: StudyMode;
  }, opts?: { signal?: AbortSignal }) =>
    req<AiEnvelope<{ card: V4Card; nota_ia?: string }>>(
      "/api/anki/edit-spec",
      {
        method: "POST",
        signal: opts?.signal,
        body: JSON.stringify({
          ...body,
          frente: body.frente ?? body.card?.frente ?? "",
          verso: body.verso ?? body.card?.verso ?? "",
          instrucao_extra: body.instrucao_extra ?? body.instruction,
        }),
      },
      true,
      90000
    ),
  splitCardPlan: (
    body: {
      card: V4Card;
      frente?: string;
      verso?: string;
      deck?: string;
      tags?: string[];
      instrucao_extra?: string;
      max_fragmentos?: number;
      study_mode?: StudyMode;
    },
    opts?: { signal?: AbortSignal }
  ) =>
    req<AiEnvelope<SplitPlanData>>(
      "/api/anki/split/plan",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      60_000
    ),
  splitCardGenerate: (
    body: {
      card: V4Card;
      frente?: string;
      verso?: string;
      deck?: string;
      tags?: string[];
      fragmentos: SplitPlanFragment[];
      study_mode?: StudyMode;
    },
    opts?: { signal?: AbortSignal }
  ) =>
    req<AiEnvelope<SplitGenerateData>>(
      "/api/anki/split/generate",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      120_000
    ),
  splitCardApply: (body: {
    card: V4Card;
    fragmentos: Array<{
      frente: string;
      verso: string;
      tags?: string[];
      deck?: string;
      origem?: string;
      rodape?: string;
    }>;
    acao_original: SplitOriginalAction;
    default_deck?: string;
    index?: number;
  }) =>
    req<SplitApplyResult>("/api/anki/split/apply", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  exportStrict: (cards: V4Card[], allow_images = false) =>
    req<{ text: string; exported: number; blocked: Array<{ index: number; reasons: string[] }>; avisos: string[] }>("/api/anki/export", { method: "POST", body: JSON.stringify({ cards, allow_images }) }),

  pdfChunks: (file: File, maxChars = 5500) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("max_chars", String(maxChars));
    return req<{ filename: string; total_chars: number; chunks: Array<{ index: number; title: string; text: string; chars: number }> }>("/api/pdf/chunks", { method: "POST", body: fd }, false, 90000);
  },

  notionChildren: (pageId?: string, opts?: { refresh?: boolean; workspace?: boolean }) => {
    const params = new URLSearchParams();
    if (pageId) params.set("page_id", pageId);
    if (opts?.refresh) params.set("refresh", "true");
    if (opts?.workspace) params.set("workspace", "true");
    const qs = params.toString();
    return req<{
      id: string;
      title: string;
      icon?: string | null;
      has_content: boolean;
      children: Array<{ id: string; title: string; icon?: string | null }>;
    }>(`/api/notion/children${qs ? `?${qs}` : ""}`, undefined, true, 45000);
  },
  notionSearch: (q: string, pageSize = 100) =>
    req<{ pages: NotionPageSummary[] }>(
      `/api/notion/search?q=${encodeURIComponent(q)}&page_size=${pageSize}`,
      undefined,
      true,
      45000
    ),
  notionReadPage: (pageId: string, refresh = false) =>
    req<{
      page_id: string;
      title: string;
      markdown: string;
      media: NotionMediaItem[];
      child_pages?: NotionChildPageRef[];
      sections?: Array<{ index: number; title: string; text: string; chars: number }>;
      unsupported_blocks: Array<{ id: string; type: string }>;
      can_replace_original: boolean;
    }>(
      `/api/notion/page/${encodeURIComponent(pageId)}${refresh ? "?refresh=true" : ""}`,
      undefined,
      true,
      60000
    ),
  notionLiveStep: (body: { current_doc: NotionDoc | null; tema_aula: string; novo_topico: string; instrucao_extra: string }) =>
    req<AiEnvelope<{ doc: NotionDoc; touched_indices: number[]; acao_aplicada: string }>>("/api/notion/live-step", { method: "POST", body: JSON.stringify(body) }, true, 180_000),
  uploadLiveDraftImage: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ url: string }>("/api/live-drafts/upload-image", { method: "POST", body: fd }, true, 30_000);
  },
  notionOptimize: (
    body: {
      source_markdown: string;
      titulo_atual: string;
      instrucao_usuario: string;
      media_items: NotionMediaItem[];
      unsupported_blocks: Array<{ id: string; type: string }>;
    },
    opts?: { signal?: AbortSignal }
  ) =>
    req<
      AiEnvelope<{
        doc: NotionDoc;
        audit: Record<string, number>;
        unsupported_blocks: Array<{ id: string; type: string }>;
        can_replace_original: boolean;
      }>
    >("/api/notion/optimize", { method: "POST", body: JSON.stringify(body), signal: opts?.signal }, true, 180_000),
  notionFromMaterial: (
    body: { tema: string; material_trecho: string; instrucao_usuario: string },
    opts?: { signal?: AbortSignal }
  ) =>
    req<AiEnvelope<{ doc: NotionDoc }>>(
      "/api/notion/generate-material",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      180_000
    ),
  notionGenerateSection: (
    body: {
      tema: string;
      section_title: string;
      section_text: string;
      section_index: number;
      total_sections: number;
      instrucao_usuario: string;
    },
    opts?: { signal?: AbortSignal }
  ) =>
    req<AiEnvelope<{ section_title: string; blocos: NotionDoc["blocos"]; correcoes_tecnicas: string[] }>>(
      "/api/notion/generate-section",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      180_000
    ),
  notionConsolidate: (
    body: {
      tema: string;
      sections: Array<{ section_title: string; blocos: NotionDoc["blocos"]; correcoes_tecnicas?: string[] }>;
      instrucao_usuario: string;
    },
    opts?: { signal?: AbortSignal }
  ) =>
    req<AiEnvelope<{ doc: NotionDoc; sections_count: number; section_titles: string[] }>>(
      "/api/notion/consolidate",
      { method: "POST", body: JSON.stringify(body), signal: opts?.signal },
      true,
      180_000
    ),
  notionPolish: (body: {
    doc: NotionDoc;
    foco_estetico: string;
    media_items: NotionMediaItem[];
  }) =>
    req<
      AiEnvelope<{
        doc: NotionDoc;
        audit: Record<string, number>;
        melhorias_aplicadas: string[];
        stats: { blocos_antes: number; blocos_depois: number; chars_antes: number; chars_depois: number };
      }>
    >("/api/notion/polish", { method: "POST", body: JSON.stringify(body) }, true, 180_000),
  notionPublishNew: (parent_page_id: string, doc: NotionDoc, extra_images: Record<string, ExtraImageUpload>) =>
    req<{ id: string; url: string; title: string; blocks_written?: number }>("/api/notion/publish-new", { method: "POST", body: JSON.stringify({ parent_page_id, doc, extra_images: stripPreviewUrls(extra_images) }) }, true, 180_000),
  notionReplace: (body: {
    page_id: string;
    doc: NotionDoc;
    media_items: NotionMediaItem[];
    unsupported_blocks: Array<{ id: string; type: string }>;
    extra_images: Record<string, ExtraImageUpload>;
  }) => req<{ deleted: number; appended: number; preserved_images: number; snapshot: string }>(
    "/api/notion/replace",
    {
      method: "POST",
      body: JSON.stringify({ ...body, extra_images: stripPreviewUrls(body.extra_images) }),
    },
    true,
    180_000
  ),
  notionDrafts: () =>
    req<{
      drafts: Array<{
        id?: string;
        titulo: string;
        area?: string;
        atualizado_em: string;
        created_at?: string;
        updated_at?: string;
        editor_markdown?: string;
        structured_doc?: NotionDoc;
        doc: NotionDoc;
      }>;
    }>("/api/notion/drafts"),
  liveDraftsEventsUrl: () => {
    const supa = getStoredSession()?.access_token?.trim();
    return supa ? `/api/live-drafts/events?token=${encodeURIComponent(supa)}` : "/api/live-drafts/events";
  },
  notionSaveDraft: (
    doc: NotionDoc,
    meta?: {
      id?: string;
      area?: string;
      editor_markdown?: string;
      structured_doc?: NotionDoc | null;
      created_at?: string;
      updated_at?: string;
      deviceId?: string;
      keepalive?: boolean;
    },
  ) =>
    req<{ ok: boolean; count: number }>("/api/notion/drafts", {
      method: "POST",
      ...(meta?.deviceId ? { headers: { "X-Device-Id": meta.deviceId } } : {}),
      ...(meta?.keepalive ? { keepalive: true } : {}),
      body: JSON.stringify({
        doc,
        ...(meta?.id ? { id: meta.id } : {}),
        ...(meta?.area !== undefined ? { area: meta.area } : {}),
        ...(meta?.editor_markdown !== undefined ? { editor_markdown: meta.editor_markdown } : {}),
        ...(meta?.structured_doc ? { structured_doc: meta.structured_doc } : {}),
        ...(meta?.created_at ? { created_at: meta.created_at } : {}),
        ...(meta?.updated_at ? { updated_at: meta.updated_at } : {}),
      }),
    }),
  notionDeleteDraft: (draftId: string, deviceId?: string) =>
    req<{ ok: boolean; count: number }>(`/api/notion/drafts/${encodeURIComponent(draftId)}`, {
      method: "DELETE",
      ...(deviceId ? { headers: { "X-Device-Id": deviceId } } : {}),
    }),
  notionExportPdf: async (title: string, markdown: string): Promise<Blob> => {
    const bearer = await getValidAccessToken();
    const doFetch = (tok: string) =>
      fetch(`${API_BASE}/api/notion/export-pdf`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...authHeaders(true, tok),
        },
        body: JSON.stringify({ title, markdown }),
      });
    let res = await doFetch(bearer);
    if (res.status === 401 && getStoredSession()?.refresh_token) {
      const refreshed = await getValidAccessToken({ forceRefresh: true, failedToken: bearer });
      if (refreshed && refreshed !== bearer) {
        res = await doFetch(refreshed);
      }
    }
    if (!res.ok) {
      const txt = await res.text().catch(() => "");
      throw new Error(txt || `Erro ao gerar PDF (${res.status})`);
    }
    return res.blob();
  },
  testOpenRouter: () =>
    req<{ ok: boolean; model: string; elapsed_s: number; reply: string }>("/api/ai/test-openrouter", { method: "POST" }, true, 30_000),
};
