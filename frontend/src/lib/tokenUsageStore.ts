export type TokenAlertLevel = "normal" | "atencao" | "alto";

export interface AiStageMeta {
  stage: string;
  label: string;
  provider: string;
  model: string;
  service_tier?: string;
  elapsed_s: number;
  status: "ok" | "corrigido" | "erro" | "pulado" | string;
  detail?: string;
  failovers?: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  cached_tokens?: number;
  reasoning_tokens?: number;
  cost_usd?: number;
  cost_source?: string;
}

export interface ModelUsageRow {
  provider: string;
  model: string;
  service_tier?: string;
  calls: number;
  prompt_tokens: number;
  cached_tokens: number;
  completion_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_source: string;
  elapsed_s?: number;
}

export interface UsageBreakdown {
  total_cost_usd: number;
  total_tokens: number;
  total_elapsed_s?: number;
  models_count: number;
  by_model: ModelUsageRow[];
}

export interface TokenUsageEvent {
  id: string;
  timestamp: number;
  action: string;
  provider: string;
  model: string;
  service_tier?: string;
  prompt_tokens: number;
  completion_tokens: number;
  cached_tokens?: number;
  reasoning_tokens?: number;
  total_tokens: number;
  cost_usd: number;
  cost_source?: string;
  daily_cap_hit?: boolean;
  elapsed_s?: number;
  client_elapsed_s?: number;
  etapas?: AiStageMeta[];
  usage_breakdown?: UsageBreakdown;
  cache_hit: boolean;
  base64_stripped: boolean;
  escalated: boolean;
  alert_level: TokenAlertLevel;
  alert_reason: string;
}

const STORAGE_KEY = "estudos_token_usage_v1";
const TOTALS_KEY = "estudos_token_usage_totals_v1";
const MAX_EVENTS = 30;

export interface TokenUsageTotals {
  total_tokens: number;
  cost_usd: number;
  total_calls: number;
  free_or_cache_calls: number;
}

type Listener = () => void;
const listeners = new Set<Listener>();

function loadEvents(): TokenUsageEvent[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.slice(-MAX_EVENTS) : [];
  } catch {
    return [];
  }
}

function loadTotals(fallbackEvents: TokenUsageEvent[]): TokenUsageTotals {
  try {
    const raw = localStorage.getItem(TOTALS_KEY);
    if (raw) {
      const p = JSON.parse(raw);
      return {
        total_tokens: Math.max(0, Number(p.total_tokens || 0)),
        cost_usd: Math.max(0, Number(p.cost_usd || 0)),
        total_calls: Math.max(0, Number(p.total_calls || 0)),
        free_or_cache_calls: Math.max(0, Number(p.free_or_cache_calls || 0)),
      };
    }
  } catch {
    // ignore
  }
  return fallbackEvents.reduce<TokenUsageTotals>(
    (acc, e) => ({
      total_tokens: acc.total_tokens + e.total_tokens,
      cost_usd: acc.cost_usd + e.cost_usd,
      total_calls: acc.total_calls + 1,
      free_or_cache_calls:
        acc.free_or_cache_calls +
        (e.cache_hit || (e.cost_usd <= 0 && e.provider !== "openrouter" && e.provider !== "gemini_paid") ? 1 : 0),
    }),
    { total_tokens: 0, cost_usd: 0, total_calls: 0, free_or_cache_calls: 0 }
  );
}

let eventsCache: TokenUsageEvent[] = loadEvents();
let totalsCache: TokenUsageTotals = loadTotals(eventsCache);

function saveTotals(next: TokenUsageTotals) {
  totalsCache = next;
  try {
    localStorage.setItem(TOTALS_KEY, JSON.stringify(totalsCache));
  } catch {
    // ignore
  }
}

function saveEvents(next: TokenUsageEvent[]) {
  eventsCache = next.slice(-MAX_EVENTS);
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(eventsCache));
  } catch {
    // ignore storage quota errors
  }
  listeners.forEach((fn) => fn());
}

export function recordTokenUsage(raw: Partial<TokenUsageEvent> | null | undefined) {
  if (!raw || typeof raw !== "object") return;
  const prompt_tokens = Math.max(0, Number(raw.prompt_tokens || 0));
  const completion_tokens = Math.max(0, Number(raw.completion_tokens || 0));
  const total_tokens = Math.max(0, Number(raw.total_tokens ?? prompt_tokens + completion_tokens));
  const cost_usd = Math.max(0, Number(raw.cost_usd || 0));
  const provider = String(raw.provider || "");
  const model = String(raw.model || "");
  const cache_hit = Boolean(raw.cache_hit || provider === "cache" || model === "local-sha256");
  const base64_stripped = Boolean(raw.base64_stripped);
  const escalated = Boolean(raw.escalated);

  // Ignora respostas puramente vazias sem tokens e sem cache/alerta
  if (total_tokens === 0 && cost_usd === 0 && !cache_hit && !base64_stripped) {
    return;
  }

  let alert_level: TokenAlertLevel =
    raw.alert_level === "alto" || raw.alert_level === "atencao" || raw.alert_level === "normal"
      ? raw.alert_level
      : "normal";
  if (!raw.alert_level) {
    if (total_tokens >= 25000 || cost_usd >= 0.02 || base64_stripped) {
      alert_level = "alto";
    } else if (total_tokens >= 12000 || cost_usd >= 0.008 || escalated || raw.daily_cap_hit) {
      alert_level = "atencao";
    }
  }

  const event: TokenUsageEvent = {
    id: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    timestamp: Date.now(),
    action: String(raw.action || "ai_call"),
    provider,
    model,
    service_tier: raw.service_tier ? String(raw.service_tier) : undefined,
    prompt_tokens,
    completion_tokens,
    cached_tokens: Math.max(0, Number(raw.cached_tokens || 0)),
    reasoning_tokens: Math.max(0, Number(raw.reasoning_tokens || 0)),
    total_tokens,
    cost_usd,
    cost_source: String(raw.cost_source || ""),
    daily_cap_hit: Boolean(raw.daily_cap_hit) || undefined,
    elapsed_s: typeof raw.elapsed_s === "number" && raw.elapsed_s >= 0 ? raw.elapsed_s : undefined,
    client_elapsed_s:
      typeof raw.client_elapsed_s === "number" && raw.client_elapsed_s >= 0
        ? raw.client_elapsed_s
        : undefined,
    etapas: Array.isArray(raw.etapas) && raw.etapas.length > 0 ? raw.etapas : undefined,
    usage_breakdown:
      raw.usage_breakdown && Array.isArray(raw.usage_breakdown.by_model)
        ? raw.usage_breakdown
        : undefined,
    cache_hit,
    base64_stripped,
    escalated,
    alert_level,
    alert_reason: String(raw.alert_reason || ""),
  };

  const isFreeOrCache =
    event.cache_hit || (event.cost_usd <= 0 && event.provider !== "openrouter" && event.provider !== "gemini_paid");
  saveTotals({
    total_tokens: totalsCache.total_tokens + event.total_tokens,
    cost_usd: totalsCache.cost_usd + event.cost_usd,
    total_calls: totalsCache.total_calls + 1,
    free_or_cache_calls: totalsCache.free_or_cache_calls + (isFreeOrCache ? 1 : 0),
  });
  saveEvents([...eventsCache, event]);
}

export function getTokenUsageEvents(): TokenUsageEvent[] {
  return eventsCache;
}

export function getTokenUsageTotals(): TokenUsageTotals {
  return totalsCache;
}

export function clearTokenUsageEvents() {
  saveTotals({ total_tokens: 0, cost_usd: 0, total_calls: 0, free_or_cache_calls: 0 });
  saveEvents([]);
}

export function subscribeTokenUsage(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
