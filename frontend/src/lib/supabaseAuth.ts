export interface SupabaseUser {
  id: string;
  email: string;
}

export interface SupabaseSession {
  access_token: string;
  refresh_token: string;
  expires_at: number; // unix epoch em segundos
  created_at?: number; // unix epoch em segundos do login inicial
  user: SupabaseUser;
}

const SUPA_SESSION_KEY = "estudos_v2_supabase_session";
const LEGACY_PWD_KEY = "estudos_v2_session_pwd";
const LOCAL_CONSOLE_KEY = "estudos_v2_console_config";
const REFRESH_LOCK_NAME = "estudos_supabase_auth_refresh";
const KEEP_ALIVE_INTERVAL_MS = 10 * 60 * 1000; // 10 min
const DEFAULT_MIN_TTL_S = 120;
const PROACTIVE_MIN_TTL_S = 300; // renova quando faltar <= 5 min

function resolveMaxSessionDays(): number {
  const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;
  const raw = env?.VITE_SESSION_MAX_DAYS;
  if (!raw) return 0; // 0 = tempo indeterminado (até sair manualmente ou o Supabase revogar)
  const parsed = Number(raw);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
}

export const SESSION_MAX_DAYS = resolveMaxSessionDays();

export function getSessionStorageKey(): string {
  return SUPA_SESSION_KEY;
}

export function isSessionExpiredByPolicy(session: SupabaseSession, nowSec = Math.floor(Date.now() / 1000)): boolean {
  if (SESSION_MAX_DAYS <= 0) return false;
  if (!session.created_at || session.created_at <= 0) return false;
  return nowSec - session.created_at > SESSION_MAX_DAYS * 86400;
}

let supaUrl = "";
let supaAnonKey = "";
let refreshInFlight: Promise<string> | null = null;

export function configureSupabaseAuth(url: string, anonKey: string): void {
  supaUrl = String(url || "").trim().replace(/\/+$/, "");
  supaAnonKey = String(anonKey || "").trim();
}

export function isSupabaseAuthReady(): boolean {
  return Boolean(supaUrl && supaAnonKey);
}

function translateAuthError(raw: string): string {
  const m = String(raw || "").toLowerCase();
  if (m.includes("invalid login credentials")) return "E-mail ou senha incorretos.";
  if (m.includes("email not confirmed")) {
    return "Confirme seu e-mail antes de entrar (verifique sua caixa de entrada e spam).";
  }
  if (m.includes("user already registered") || m.includes("already been registered")) {
    return "Este e-mail já está cadastrado (se você já usa o APP-HUUFMA, clique em Entrar).";
  }
  if (m.includes("password should be at least") || m.includes("weak password")) {
    return "A senha precisa ter pelo menos 6 caracteres.";
  }
  if (m.includes("rate limit") || m.includes("too many requests")) {
    return "Muitas tentativas em sequência. Aguarde alguns minutos e tente novamente.";
  }
  if (m.includes("unable to validate email")) return "Informe um endereço de e-mail válido.";
  return raw || "Não foi possível concluir a autenticação.";
}

export function wipeLegacyCreds(): void {
  try {
    sessionStorage.removeItem(LEGACY_PWD_KEY);
    localStorage.removeItem(LEGACY_PWD_KEY);
    localStorage.removeItem(LOCAL_CONSOLE_KEY);
  } catch {
    // ignora indisponibilidade de storage
  }
}

export function clearLegacyPasswordStorage(): void {
  try {
    sessionStorage.removeItem(LEGACY_PWD_KEY);
    localStorage.removeItem(LEGACY_PWD_KEY);
  } catch {
    // ignora indisponibilidade de storage
  }
}

export function getStoredSession(): SupabaseSession | null {
  try {
    const raw = localStorage.getItem(SUPA_SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SupabaseSession>;
    if (!parsed.access_token || !parsed.refresh_token || !parsed.user?.id) return null;
    const session: SupabaseSession = {
      access_token: String(parsed.access_token),
      refresh_token: String(parsed.refresh_token),
      expires_at: Number(parsed.expires_at || 0),
      created_at: parsed.created_at ? Number(parsed.created_at) : undefined,
      user: {
        id: String(parsed.user.id),
        email: String(parsed.user.email || ""),
      },
    };
    if (isSessionExpiredByPolicy(session)) {
      clearStoredSession();
      return null;
    }
    return session;
  } catch {
    return null;
  }
}

function saveSession(session: SupabaseSession): void {
  const prev = getStoredSession();
  const nowSec = Math.floor(Date.now() / 1000);
  const sameUser = Boolean(prev && prev.user.id === session.user.id);
  const toStore: SupabaseSession = {
    ...session,
    created_at: sameUser ? prev?.created_at || session.created_at || nowSec : session.created_at || nowSec,
  };
  if (!sameUser) {
    wipeLegacyCreds();
  } else {
    clearLegacyPasswordStorage();
  }
  try {
    localStorage.setItem(SUPA_SESSION_KEY, JSON.stringify(toStore));
  } catch {
    // ignora
  }
}

export function clearStoredSession(): void {
  try {
    localStorage.removeItem(SUPA_SESSION_KEY);
  } catch {
    // ignora
  }
}

function parseTokenPayload(data: Record<string, unknown>): SupabaseSession | null {
  const accessToken = String(data.access_token || "").trim();
  const refreshToken = String(data.refresh_token || "").trim();
  const userObj = (data.user || null) as Record<string, unknown> | null;
  const userId = String(userObj?.id || "").trim();
  const email = String(userObj?.email || "").trim().toLowerCase();
  if (!accessToken || !refreshToken || !userId) return null;
  const nowSec = Math.floor(Date.now() / 1000);
  const expiresAt = data.expires_at
    ? Number(data.expires_at)
    : nowSec + Number(data.expires_in || 3600);
  return {
    access_token: accessToken,
    refresh_token: refreshToken,
    expires_at: expiresAt,
    user: { id: userId, email },
  };
}

async function authFetch(path: string, init: RequestInit): Promise<Record<string, unknown>> {
  if (!isSupabaseAuthReady()) {
    throw new Error("Autenticação Supabase não configurada neste servidor.");
  }
  const resp = await fetch(`${supaUrl}${path}`, {
    ...init,
    headers: {
      apikey: supaAnonKey,
      "Content-Type": "application/json",
      ...((init.headers as Record<string, string> | undefined) || {}),
    },
  });
  const text = await resp.text();
  let data: Record<string, unknown> = {};
  try {
    data = text ? (JSON.parse(text) as Record<string, unknown>) : {};
  } catch {
    data = { message: text };
  }
  if (!resp.ok) {
    const rawMsg = String(data.msg || data.error_description || data.message || data.error || `HTTP ${resp.status}`);
    throw new Error(translateAuthError(rawMsg));
  }
  return data;
}

export async function signInWithPassword(email: string, password: string): Promise<SupabaseSession> {
  const data = await authFetch("/auth/v1/token?grant_type=password", {
    method: "POST",
    body: JSON.stringify({ email: email.trim().toLowerCase(), password }),
  });
  const session = parseTokenPayload(data);
  if (!session) throw new Error("Resposta inválida do servidor de autenticação.");
  saveSession(session);
  return session;
}

export async function signUpWithPassword(
  email: string,
  password: string
): Promise<{ session: SupabaseSession | null; needsEmailConfirmation: boolean }> {
  const redirect = encodeURIComponent(window.location.origin);
  const data = await authFetch(`/auth/v1/signup?redirect_to=${redirect}`, {
    method: "POST",
    body: JSON.stringify({ email: email.trim().toLowerCase(), password }),
  });
  const session = parseTokenPayload(data);
  if (session) {
    saveSession(session);
    return { session, needsEmailConfirmation: false };
  }
  return { session: null, needsEmailConfirmation: true };
}

export async function sendPasswordReset(email: string): Promise<void> {
  const redirect = encodeURIComponent(window.location.origin);
  await authFetch(`/auth/v1/recover?redirect_to=${redirect}`, {
    method: "POST",
    body: JSON.stringify({ email: email.trim().toLowerCase() }),
  });
}

export async function updateSupabasePassword(newPassword: string): Promise<void> {
  const token = await getValidAccessToken();
  if (!token) throw new Error("Sessão de recuperação expirada. Solicite um novo link.");
  await authFetch("/auth/v1/user", {
    method: "PUT",
    headers: { Authorization: `Bearer ${token}` },
    body: JSON.stringify({ password: newPassword }),
  });
}

async function fetchUserByToken(accessToken: string): Promise<SupabaseUser | null> {
  if (!isSupabaseAuthReady() || !accessToken) return null;
  try {
    const resp = await fetch(`${supaUrl}/auth/v1/user`, {
      headers: { apikey: supaAnonKey, Authorization: `Bearer ${accessToken}` },
    });
    if (!resp.ok) return null;
    const data = (await resp.json()) as Record<string, unknown>;
    const id = String(data.id || "").trim();
    if (!id) return null;
    return { id, email: String(data.email || "").trim().toLowerCase() };
  } catch {
    return null;
  }
}

export async function handleAuthCallbackFromUrl(): Promise<{
  handled: boolean;
  isRecovery: boolean;
  error: string;
}> {
  const rawHash = window.location.hash || "";
  if (!rawHash || rawHash.length < 2) {
    return { handled: false, isRecovery: false, error: "" };
  }
  const params = new URLSearchParams(rawHash.slice(1));
  const errDesc = params.get("error_description") || params.get("error") || "";
  const accessToken = params.get("access_token") || "";
  const refreshToken = params.get("refresh_token") || "";
  const type = params.get("type") || "";

  if (!errDesc && !accessToken) {
    return { handled: false, isRecovery: false, error: "" };
  }

  window.history.replaceState({}, document.title, window.location.pathname + window.location.search);

  if (errDesc) {
    return { handled: true, isRecovery: false, error: translateAuthError(errDesc.replace(/\+/g, " ")) };
  }

  const user = await fetchUserByToken(accessToken);
  if (!user || !refreshToken) {
    return { handled: true, isRecovery: false, error: "Link de acesso inválido ou expirado." };
  }

  const expiresIn = Number(params.get("expires_in") || 3600);
  saveSession({
    access_token: accessToken,
    refresh_token: refreshToken,
    expires_at: Math.floor(Date.now() / 1000) + expiresIn,
    user,
  });
  return { handled: true, isRecovery: type === "recovery", error: "" };
}

export interface AccessTokenOptions {
  forceRefresh?: boolean;
  minTtlSeconds?: number;
  failedToken?: string;
}

async function withRefreshLock<T>(fn: () => Promise<T>): Promise<T> {
  try {
    const locks = typeof navigator !== "undefined" ? (navigator as Navigator & { locks?: LockManager }).locks : undefined;
    if (locks && typeof locks.request === "function") {
      return await locks.request(REFRESH_LOCK_NAME, fn);
    }
  } catch {
    // Fallback sem Web Locks API
  }
  return await fn();
}

async function refreshStoredSession(options: AccessTokenOptions = {}): Promise<string> {
  const { forceRefresh = false, minTtlSeconds = DEFAULT_MIN_TTL_S, failedToken = "" } = options;
  const latest = getStoredSession();
  if (!latest) return "";
  const nowSec = Math.floor(Date.now() / 1000);

  if (!forceRefresh && latest.expires_at > nowSec + minTtlSeconds) {
    return latest.access_token;
  }
  if (forceRefresh && failedToken && latest.access_token !== failedToken && latest.expires_at > nowSec + 30) {
    return latest.access_token;
  }
  if (!isSupabaseAuthReady()) {
    return latest.access_token;
  }

  try {
    const resp = await fetch(`${supaUrl}/auth/v1/token?grant_type=refresh_token`, {
      method: "POST",
      headers: {
        apikey: supaAnonKey,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ refresh_token: latest.refresh_token }),
    });
    if (!resp.ok) {
      if (resp.status === 400 || resp.status === 401) {
        let rawErr = "";
        try {
          rawErr = (await resp.text()).toLowerCase();
        } catch {
          rawErr = "";
        }
        // Nunca desloga por limite de taxa temporário.
        if (rawErr.includes("rate limit") || rawErr.includes("too many")) {
          return latest.access_token;
        }
        // Proteção contra corrida entre múltiplas abas (refresh_token rotation):
        // se outra aba já renovou e gravou um refresh_token mais novo, mantém a sessão ativa.
        const after = getStoredSession();
        if (after && after.refresh_token !== latest.refresh_token) {
          return after.access_token;
        }
        clearStoredSession();
        return "";
      }
      // 429 / 5xx: erro transitório — preserva a sessão para tentar depois.
      return latest.access_token;
    }
    const data = (await resp.json()) as Record<string, unknown>;
    const updated = parseTokenPayload(data);
    if (!updated) {
      const after = getStoredSession();
      if (after && after.refresh_token !== latest.refresh_token) {
        return after.access_token;
      }
      return latest.access_token;
    }
    saveSession(updated);
    return updated.access_token;
  } catch {
    // Falha de rede/offline: nunca apaga a sessão salva.
    return latest.access_token;
  }
}

export async function getValidAccessToken(options: AccessTokenOptions = {}): Promise<string> {
  const { forceRefresh = false, minTtlSeconds = DEFAULT_MIN_TTL_S } = options;
  const current = getStoredSession();
  if (!current) return "";
  const nowSec = Math.floor(Date.now() / 1000);
  if (!forceRefresh && current.expires_at > nowSec + minTtlSeconds) {
    return current.access_token;
  }
  if (!isSupabaseAuthReady()) {
    return current.access_token;
  }
  if (refreshInFlight) {
    return refreshInFlight;
  }
  refreshInFlight = withRefreshLock(() => refreshStoredSession(options)).finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

export function startSessionKeepAlive(onSessionLost?: () => void): () => void {
  const check = () => {
    if (!isSupabaseAuthReady()) return;
    if (!getStoredSession()) return;
    void getValidAccessToken({ minTtlSeconds: PROACTIVE_MIN_TTL_S }).then((tok) => {
      if (!tok && !getStoredSession()) {
        onSessionLost?.();
      }
    });
  };

  const onVisibility = () => {
    if (document.visibilityState === "visible") check();
  };
  const onFocus = () => check();
  const onOnline = () => check();
  const onStorage = (e: StorageEvent) => {
    if (e.key === SUPA_SESSION_KEY && !e.newValue) {
      onSessionLost?.();
    }
  };

  const timer = window.setInterval(check, KEEP_ALIVE_INTERVAL_MS);
  document.addEventListener("visibilitychange", onVisibility);
  window.addEventListener("focus", onFocus);
  window.addEventListener("online", onOnline);
  window.addEventListener("storage", onStorage);

  // Checa imediatamente ao iniciar o keep-alive.
  check();

  return () => {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisibility);
    window.removeEventListener("focus", onFocus);
    window.removeEventListener("online", onOnline);
    window.removeEventListener("storage", onStorage);
  };
}

export async function signOutSupabase(): Promise<void> {
  const current = getStoredSession();
  if (current && isSupabaseAuthReady()) {
    try {
      await fetch(`${supaUrl}/auth/v1/logout`, {
        method: "POST",
        headers: {
          apikey: supaAnonKey,
          Authorization: `Bearer ${current.access_token}`,
        },
      });
    } catch {
      // ignora erro de rede no logout
    }
  }
  clearStoredSession();
  wipeLegacyCreds();
}
