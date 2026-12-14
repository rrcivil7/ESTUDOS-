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

export interface AppConfig {
  tema: "light" | "dark";
  cor_destaque: string;
  modo_ia: string;
  modelo_ia: string;
}

export interface SessionCreds {
  appPassword: string;
  geminiKeys: string;
  notionToken: string;
  notionParent: string;
  ankiUrl: string;
}

export interface V4Card {
  frente: string;
  verso: string;
  tags: string[];
  origem?: string;
  rodape?: string;
  note_id?: number;
  spec?: Record<string, unknown>;
  export_line?: string;
  violations?: string[];
  avisos?: string[];
}

export interface AgendaCard {
  card_id?: number;
  note_id?: number;
  deck?: string;
  frente: string;
  verso: string;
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
  }>;
  edicoes_pendentes: Array<{
    note_id: number;
    frente: string;
    verso: string;
    tipo?: string;
  }>;
  novos_pendentes: Array<{
    frente: string;
    verso: string;
    tags?: string[];
    deck?: string;
    origem?: string;
    fingerprint?: string;
  }>;
}

export interface NotionBlockSpec {
  tipo: string;
  texto?: string;
  titulo?: string;
  cor?: string;
  icone?: string;
  ref?: string;
  caption?: string;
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

export interface ExtraImageUpload {
  filename: string;
  data_b64: string;
  content_type: string;
  caption: string;
  preview_url: string;
}

export interface SystemStatus {
  ai: {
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
  };
  available_models: string[];
  speed_profiles: Record<string, { label: string; descricao: string }>;
  storage: { mode: string; repo: string; branch: string; migration: Record<string, unknown> };
  notion: { configured: boolean; has_parent: boolean };
  anki_default_url: string;
  queue_counts: { respostas: number; edicoes: number; novos: number };
}
