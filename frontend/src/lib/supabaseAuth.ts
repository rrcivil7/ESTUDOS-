export interface SupabaseUser {
  id: string;
  email: string;
}

export interface SupabaseSession {
  access_token: string;
  refresh_token: string;
  expires_at: number; // unix epoch em segundos
  user: SupabaseUser;
}

const SUPA_SESSION_KEY = "estudos_v2_supabase_session";
const LEGACY_PWD_KEY = "estudos_v2_session_pwd";
const LOCAL_CONSOLE_KEY = "estudos_v2_console_config";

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

function wipeLegacyCreds(): void {
  try {
    sessionStorage.removeItem(LEGACY_PWD_KEY);
    localStorage.removeItem(LOCAL_CONSOLE_KEY);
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
    return {
      access_token: String(parsed.access_token),
      refresh_token: String(parsed.refresh_token),
      expires_at: Number(parsed.expires_at || 0),
      user: {
        id: String(parsed.user.id),
        email: String(parsed.user.email || ""),
      },
    };
  } catch {
    return null;
  }
}

function saveSession(session: SupabaseSession): void {
  const prev = getStoredSession();
  if (!prev || prev.user.id !== session.user.id) {
    wipeLegacyCreds();
  } else {
    try {
      sessionStorage.removeItem(LEGACY_PWD_KEY);
    } catch {
      // ignora
    }
  }
  try {
    localStorage.setItem(SUPA_SESSION_KEY, JSON.stringify(session));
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

export async function getValidAccessToken(): Promise<string> {
  const current = getStoredSession();
  if (!current) return "";
  const nowSec = Math.floor(Date.now() / 1000);
  if (current.expires_at > nowSec + 60) {
    return current.access_token;
  }
  if (!isSupabaseAuthReady()) {
    return current.access_token;
  }
  if (refreshInFlight) {
    return refreshInFlight;
  }
  refreshInFlight = (async () => {
    try {
      const resp = await fetch(`${supaUrl}/auth/v1/token?grant_type=refresh_token`, {
        method: "POST",
        headers: {
          apikey: supaAnonKey,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ refresh_token: current.refresh_token }),
      });
      if (!resp.ok) {
        if (resp.status === 400 || resp.status === 401) {
          clearStoredSession();
          return "";
        }
        return current.access_token;
      }
      const data = (await resp.json()) as Record<string, unknown>;
      const updated = parseTokenPayload(data);
      if (!updated) {
        clearStoredSession();
        return "";
      }
      saveSession(updated);
      return updated.access_token;
    } catch {
      return current.access_token;
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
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
