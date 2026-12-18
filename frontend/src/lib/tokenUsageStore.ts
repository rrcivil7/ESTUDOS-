export type TokenAlertLevel = "normal" | "atencao" | "alto";

export interface ModelUsageRow {
  provider: string;
  model: string;
  calls: number;
  prompt_tokens: number;
  cached_tokens: number;
  completion_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_source: string;
}

export interface UsageBreakdown {
  total_cost_usd: number;
  total_tokens: number;
  models_count: number;
  by_model: ModelUsageRow[];
}

export interface TokenUsageEvent {
  id: string;
  timestamp: number;
  action: string;
  provider: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  reasoning_tokens?: number;
  total_tokens: number;
  cost_usd: number;
  cost_source?: string;
  usage_breakdown?: UsageBreakdown;
  cache_hit: boolean;
  base64_stripped: boolean;
  escalated: boolean;
  alert_level: TokenAlertLevel;
  alert_reason: string;
}

const STORAGE_KEY = "estudos_token_usage_v1";
const MAX_EVENTS = 30;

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

let eventsCache: TokenUsageEvent[] = loadEvents();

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
    } else if (total_tokens >= 12000 || cost_usd >= 0.008 || escalated) {
      alert_level = "atencao";
    }
  }

  const event: TokenUsageEvent = {
    id: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    timestamp: Date.now(),
    action: String(raw.action || "ai_call"),
    provider,
    model,
    prompt_tokens,
    completion_tokens,
    reasoning_tokens: Math.max(0, Number(raw.reasoning_tokens || 0)),
    total_tokens,
    cost_usd,
    cost_source: String(raw.cost_source || ""),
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

  saveEvents([...eventsCache, event]);
}

export function getTokenUsageEvents(): TokenUsageEvent[] {
  return eventsCache;
}

export function clearTokenUsageEvents() {
  saveEvents([]);
}

export function subscribeTokenUsage(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
