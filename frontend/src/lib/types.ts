export interface Telemetry {
  model: string;
  key_index: number;
  ttft_s: number;
  total_s: number;
  failovers: number;
}

export interface PerguntaPendente {
  id: string;
  pergunta: string;
  placeholder?: string;
  opcoes?: string[];
  obrigatoria?: boolean;
}

export interface Envelope<T> {
  dados: T;
  avisos: string[];
  perguntas_pendentes: PerguntaPendente[];
  aguardando_respostas: boolean;
  telemetria: Telemetry;
}

export type AnkiOrderMode = "reviews_first" | "new_first" | "interleaved";
export type AnkiReviewOrder = "due_first" | "random";

export type AnkiCatchUpStrategy =
  | "smart_triage"
  | "retrievability_first"
  | "recent_first"
  | "short_ivl_first"
  | "mature_first"
  | "high_risk_first"
  | "oldest_first";

export type AnkiCatchUpTargetMode = "by_days" | "by_daily_cap" | "by_minutes";
export type AnkiCatchUpPacing = "steady" | "ramp_up" | "front_loaded";
export type AnkiCatchUpNewPolicy = "pause" | "reduced" | "keep";
export type AnkiCatchUpDeckDistribution = "proportional" | "balanced";

export interface AnkiCatchUpConfig {
  enabled: boolean;
  target_mode: AnkiCatchUpTargetMode;
  target_days: number;
  daily_review_cap: number;
  daily_minutes_budget: number;
  seconds_per_card: number;
  strategy: AnkiCatchUpStrategy;
  pacing: AnkiCatchUpPacing;
  new_cards_policy: AnkiCatchUpNewPolicy;
  deck_distribution: AnkiCatchUpDeckDistribution;
  included_decks: string[];
  priority_decks: string[];
  include_rebound: boolean;
  lighter_weekends: boolean;
  started_day?: string;
  target_end_date?: string;
  /** Meta diária base registrada ao iniciar o plano, usada para proteger contra sobrecarga em atrasos dentro do plano */
  baseline_daily_target?: number;
  /** Se true, permite modo intensivo (sem teto de proteção) para tentar manter a data final mesmo após atraso */
  allow_intensive_cram?: boolean;
}

export interface AreaTypeLimits {
  new_limit: number;
  review_limit: number | null;
}

export interface AnkiRoutineConfig {
  global_default: AreaTypeLimits;
  by_deck: Record<string, AreaTypeLimits>;
  order_mode: AnkiOrderMode;
  review_order: AnkiReviewOrder;
  catch_up?: AnkiCatchUpConfig;
}

export interface AppConfig {
  tema: "light" | "dark";
  cor_destaque: string;
  preferencias?: {
    anki_area_limits?: Record<string, number>;
    anki_routine?: AnkiRoutineConfig;
    anki_deck_order?: string[];
    [key: string]: unknown;
  };
}

export interface SessionCreds {
  appPassword: string;
  geminiKeys: string;
  notionToken: string;
  notionParent: string;
  ankiUrl: string;
}

export interface AnkiDeckConfig {
  delays?: number[];
  lapse_delays?: number[];
  graduating_ivl?: number;
  easy_ivl?: number;
  hard_factor?: number;
  easy_bonus?: number;
  interval_modifier?: number;
  lapse_mult?: number;
  lapse_min_int?: number;
  max_interval?: number;
  leech_threshold?: number;
  easy_days?: number[];
}

export interface V4Card {
  frente: string;
  verso: string;
  tags: string[];
  origem?: string;
  rodape?: string;
  note_id?: number;
  card_id?: number;
  deck?: string;
  suspended?: boolean;
  type?: number;
  queue?: number;
  due?: number;
  ivl?: number;
  interval?: number;
  factor?: number;
  ease?: number;
  reps?: number;
  lapses?: number;
  left?: number;
  deck_config?: AnkiDeckConfig;
  spec?: Record<string, unknown>;
  export_line?: string;
  violations?: string[];
  avisos?: string[];
}

export interface AgendaCard {
  card_id?: number;
  note_id?: number;
  deck?: string;
  suspended?: boolean;
  frente: string;
  verso: string;
  tags?: string[];
  origem?: string;
  rodape?: string;
  spec?: Record<string, unknown>;
  type?: number;
  queue?: number;
  next_reviews?: string[];
  interval?: number;
  ivl?: number;
  ease?: number;
  factor?: number;
  due?: number;
  overdue_days?: number;
  reps?: number;
  lapses?: number;
  left?: number;
  deck_config?: AnkiDeckConfig;
  step?: number;
  due_date?: string;
}

export type SyncConflictStrategy = "last_write_wins" | "site_wins" | "anki_wins";

export interface AnkiQueueEditItem {
  note_id?: number;
  card_id?: number;
  frente?: string;
  verso?: string;
  new_deck?: string;
  tags?: string[];
  suspended?: boolean;
  tipo?: string;
  updated_at?: number;
  ts?: number;
}

export interface AnkiSrsStateEntry {
  ivl: number;
  factor: number;
  reps: number;
  lapses: number;
  queue: number;
  type: number;
  step?: number;
  left?: number;
  due_date: string;
  last_date: string;
  last_ease: number;
  leech?: boolean;
  no_meta?: boolean;
}

export interface AnkiQueue {
  schema_version: number;
  respostas_pendentes: Array<{
    card_id: number;
    ease: number;
    data?: string;
    deck?: string;
    eh_novo?: boolean;
    frente?: string;
    step_key?: string;
    ts?: number;
  }>;
  edicoes_pendentes: AnkiQueueEditItem[];
  novos_pendentes: Array<{
    frente: string;
    verso: string;
    tags?: string[];
    deck?: string;
    origem?: string;
    fingerprint?: string;
  }>;
  srs_state?: Record<string, AnkiSrsStateEntry>;
}

export type CollectionSortBy = "default" | "ivl" | "due" | "lapses" | "front_len" | "back_len" | "total_len";
export type CollectionQuickFilter = "all" | "lapses" | "new" | "learning" | "review" | "long" | "with_image" | "no_tags";

export interface AnkiCollectionItem {
  index: number | null;
  in_agenda: boolean;
  suspended: boolean;
  front_len?: number;
  back_len?: number;
  total_len?: number;
  has_image?: boolean;
  front_preview?: string;
  back_preview?: string;
  ai_score?: number;
  ai_topic?: string;
  ai_reason?: string;
  card: V4Card;
}

export interface AnkiCollectionResponse {
  total_collection: number;
  active_count: number;
  suspended_count: number;
  filtered_total: number;
  returned: number;
  has_more?: boolean;
  collection_version?: number;
  decks: string[];
  deck_counts?: Record<string, number>;
  tags: string[];
  tag_counts?: Record<string, number>;
  items: AnkiCollectionItem[];
}

export interface AnkiCollectionAiSearchResponse {
  ok: boolean;
  query: string;
  summary: string;
  intent_summary: string;
  expanded_terms: string[];
  topics: string[];
  total_candidates: number;
  scanned_total?: number;
  returned: number;
  search_mode?: "fast" | "deep";
  ai_mode: string;
  cached?: boolean;
  avisos: string[];
  items: AnkiCollectionItem[];
  provider?: string;
  model_used?: string;
  elapsed_s?: number;
  fallback_used?: boolean;
  prompt_tokens?: number;
  completion_tokens?: number;
  cached_tokens?: number;
  cost_usd?: number;
}

export interface NotionBlockSpec {
  tipo: string;
  texto?: string;
  titulo?: string;
  cor?: string;
  icone?: string;
  ref?: string;
  caption?: string;
  etapas?: string[];
  itens?: Array<string | { texto: string; subitens?: string[] }>;
  colunas?: unknown[];
  linhas?: string[][];
  filhos?: NotionBlockSpec[];
  blocos?: NotionBlockSpec[];
}

export interface NotionDoc {
  titulo: string;
  blocos: NotionBlockSpec[];
}

export interface NotionMediaItem {
  ref: string;
  kind: string;
  url: string;
  caption: string;
}

export interface NotionPageSummary {
  id: string;
  title: string;
  url: string;
  last_edited_time: string;
  icon?: string;
  parent_id?: string;
  parent_type?: string;
  parent_title?: string;
}

export interface NotionChildPageRef {
  id: string;
  title: string;
}

export interface ExtraImageUpload {
  filename: string;
  data_b64: string;
  content_type: string;
  caption: string;
  preview_url: string;
}

export interface AIRouterEvent {
  timestamp: number;
  event: string;
  model: string;
  key_index: number;
  kind: string;
  detail: string;
  elapsed_s: number;
}

export interface SystemStatus {
  ai: {
    cascade?: string[];
    models: Array<{
      model: string;
      state: string;
      cooldown_remaining_s: number;
      ok: number;
      err: number;
      avg_ttft_s: number | null;
      thinking_supported: boolean;
      reason: string;
    }>;
    keys: Array<{
      key_index: number;
      fingerprint: string;
      state: string;
      cooldown_remaining_s: number;
    }>;
    last_call: Record<string, unknown>;
    recent_events?: AIRouterEvent[];
  };
  available_models: string[];
  storage: { mode: string; repo: string; branch: string; migration: Record<string, unknown> };
  notion: { configured: boolean; has_parent: boolean };
  anki_default_url: string;
  queue_counts: { respostas: number; edicoes: number; novos: number };
}

export interface UserVaultKeyItem {
  id: string;
  masked: string;
}

export interface UserVault {
  user_id: string;
  email: string;
  is_legacy_admin: boolean;
  plan: "free" | "pro" | "admin" | string;
  plan_active: boolean;
  plan_expires_at: string | null;
  can_use_server_keys: boolean;
  gemini_keys_count: number;
  gemini_keys: UserVaultKeyItem[];
  has_openrouter_key: boolean;
  openrouter_key_masked: string;
  has_notion_token: boolean;
  notion_token_masked: string;
  notion_db_id: string;
}

export interface UserVaultUpdate {
  gemini_keys_replace?: string[];
  gemini_keys_add?: string[];
  gemini_key_remove_ids?: string[];
  openrouter_key?: string;
  notion_token?: string;
  notion_db_id?: string;
}
