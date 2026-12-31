"""
Autenticacao multi-usuario (Supabase Auth + compatibilidade admin via senha)
e cofre criptografado de chaves BYOK (estudos_api_keys) isolado por user_id.
"""
from __future__ import annotations

import contextvars
import hashlib
import hmac
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover
    Fernet = None  # type: ignore[assignment]
    InvalidToken = Exception  # type: ignore[assignment]

from backend.core.config import get_app_password, get_secret


def _supabase_url() -> str:
    return (get_secret("SUPABASE_URL") or os.getenv("SUPABASE_URL", "")).strip().rstrip("/")


def _supabase_anon_key() -> str:
    return (get_secret("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_ANON_KEY", "")).strip()


def get_public_supabase_config() -> dict[str, str]:
    url = _supabase_url()
    anon = _supabase_anon_key()
    if not url or not anon:
        return {"url": "", "anon_key": ""}
    return {"url": url, "anon_key": anon}


def is_supabase_configured() -> bool:
    return bool(_supabase_url() and (_supabase_anon_key() or _supabase_service_key()))


def _supabase_service_key() -> str:
    return (get_secret("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")).strip()


DEFAULT_ADMIN_EMAIL = "rrcivil7@gmail.com"


def _admin_emails() -> set[str]:
    raw = get_secret("ADMIN_EMAILS") or os.getenv("ADMIN_EMAILS", "")
    emails = {e.strip().lower() for e in raw.split(",") if e.strip()}
    primary = (get_secret("PRIMARY_OWNER_EMAIL") or os.getenv("PRIMARY_OWNER_EMAIL", DEFAULT_ADMIN_EMAIL)).strip().lower()
    if primary:
        emails.add(primary)
    emails.add(DEFAULT_ADMIN_EMAIL)
    return emails


def is_admin_email(email: str | None) -> bool:
    clean = str(email or "").strip().lower()
    return bool(clean and clean in _admin_emails())


def is_legacy_password_enabled() -> bool:
    """Senha legada só fica ativa se Supabase não estiver configurado."""
    return bool(get_app_password() and not is_supabase_configured())


def _require_fernet() -> Any:
    if Fernet is None:
        raise RuntimeError(
            "Biblioteca 'cryptography' não instalada no servidor. "
            "Instale backend/requirements.txt antes de salvar ou ler chaves."
        )
    master = (get_secret("APP_MASTER_KEY") or os.getenv("APP_MASTER_KEY", "")).strip()
    if not master:
        raise RuntimeError(
            "APP_MASTER_KEY não configurada no servidor. "
            "Defina a chave Fernet nas variáveis de ambiente para proteger as chaves dos usuários."
        )
    try:
        return Fernet(master.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError("APP_MASTER_KEY inválida (precisa ser uma chave Fernet válida).") from exc


def encrypt_secret(value: str) -> str:
    clean = str(value or "").strip()
    if not clean:
        return ""
    if clean.startswith("gAAAAA"):
        return clean
    f = _require_fernet()
    return f.encrypt(clean.encode("utf-8")).decode("utf-8")


def decrypt_secret(value: str) -> str:
    clean = str(value or "").strip()
    if not clean:
        return ""
    if not clean.startswith("gAAAAA"):
        # Compatibilidade apenas caso uma chave tenha sido inserida manualmente para teste.
        return clean
    try:
        f = _require_fernet()
        return f.decrypt(clean.encode("utf-8")).decode("utf-8")
    except (InvalidToken, RuntimeError):
        return ""


def mask_key(key: str) -> str:
    k = str(key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "****"
    return f"{k[:4]}...{k[-4:]}"


def key_fingerprint(key: str) -> str:
    return hashlib.sha256(str(key or "").strip().encode("utf-8")).hexdigest()[:12]


def _dedupe_keys(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items or []:
        for part in str(item or "").replace(";", "\n").replace(",", "\n").splitlines():
            k = part.strip()
            if k and k not in seen:
                seen.add(k)
                out.append(k)
    return out


@dataclass
class AuthUser:
    user_id: str
    email: str
    plan: str = "free"  # 'free' | 'pro' | 'admin'
    is_legacy_admin: bool = False
    access_token: str = ""

    @property
    def is_admin(self) -> bool:
        return self.plan == "admin" or self.is_legacy_admin


@dataclass
class RequestVaultContext:
    user: AuthUser
    plan: str = "free"
    plan_active: bool = False
    plan_expires_at: str | None = None
    gemini_keys: list[str] = field(default_factory=list)
    openrouter_key: str = ""
    notion_token: str = ""
    notion_db_id: str = ""

    @property
    def can_use_server_keys(self) -> bool:
        return self.user.is_legacy_admin or self.plan == "admin" or (self.plan == "pro" and self.plan_active)


_current_ctx: contextvars.ContextVar[RequestVaultContext | None] = contextvars.ContextVar(
    "estudos_request_vault_ctx", default=None
)


def set_current_context(ctx: RequestVaultContext | None) -> contextvars.Token[RequestVaultContext | None]:
    return _current_ctx.set(ctx)


def reset_current_context(token: contextvars.Token[RequestVaultContext | None]) -> None:
    _current_ctx.reset(token)


def get_current_context() -> RequestVaultContext | None:
    return _current_ctx.get()


_AUTH_CACHE_TTL_S = 90.0
_AUTH_CACHE_MAX = 256
_AUTH_CACHE_LOCK = threading.Lock()
_TOKEN_CACHE: dict[str, tuple[float, AuthUser]] = {}
_VAULT_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def clear_auth_caches() -> None:
    with _AUTH_CACHE_LOCK:
        _TOKEN_CACHE.clear()
        _VAULT_CACHE.clear()


def _copy_vault(vault: dict[str, Any]) -> dict[str, Any]:
    out = dict(vault)
    out["gemini_keys"] = list(vault.get("gemini_keys") or [])
    return out


def verify_bearer_token(authorization: str) -> AuthUser | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    url = _supabase_url()
    anon = _supabase_anon_key() or _supabase_service_key()
    if not token or not url or not anon:
        return None
    tok_key = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now_mono = time.monotonic()
    with _AUTH_CACHE_LOCK:
        cached = _TOKEN_CACHE.get(tok_key)
        if cached is not None and cached[0] > now_mono:
            return cached[1]
    try:
        resp = httpx.get(
            f"{url}/auth/v1/user",
            headers={"Authorization": f"Bearer {token}", "apikey": anon},
            timeout=8.0,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Falha ao validar sessão no Supabase: {exc}") from exc
    if resp.status_code != 200:
        return None
    data = resp.json()
    uid = str(data.get("id") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    if not uid:
        return None
    plan = "admin" if is_admin_email(email) else "free"
    user = AuthUser(user_id=uid, email=email, plan=plan, access_token=token)
    with _AUTH_CACHE_LOCK:
        if len(_TOKEN_CACHE) >= _AUTH_CACHE_MAX:
            _TOKEN_CACHE.clear()
        _TOKEN_CACHE[tok_key] = (time.monotonic() + _AUTH_CACHE_TTL_S, user)
    return user


def verify_request_auth(authorization: str = "", x_app_password: str = "") -> AuthUser | None:
    user = verify_bearer_token(authorization)
    if user is not None:
        return user
    if is_legacy_password_enabled():
        expected = get_app_password()
        if expected and x_app_password and hmac.compare_digest(x_app_password.strip(), expected):
            return AuthUser(user_id="legacy-admin", email="admin@local", plan="admin", is_legacy_admin=True)
    return None


def _rest_headers(user: AuthUser, *, upsert: bool = False) -> dict[str, str]:
    svc = _supabase_service_key()
    if svc:
        apikey = svc
        bearer = svc
    else:
        anon = _supabase_anon_key()
        if not anon or not user.access_token:
            raise RuntimeError("SUPABASE_SERVICE_ROLE_KEY ou SUPABASE_ANON_KEY + token do usuário ausentes.")
        apikey = anon
        bearer = user.access_token
    headers = {
        "apikey": apikey,
        "Authorization": f"Bearer {bearer}",
        "Content-Type": "application/json",
    }
    if upsert:
        headers["Prefer"] = "resolution=merge-duplicates,return=representation"
    return headers


def _is_pro_active(plan: str, expires_at: str | None) -> bool:
    if plan == "admin":
        return True
    if plan != "pro":
        return False
    if not expires_at:
        return True
    try:
        dt = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt >= datetime.now(timezone.utc)
    except ValueError:
        return False


def get_user_vault(user: AuthUser) -> dict[str, Any]:
    if user.is_legacy_admin:
        return {
            "plan": "admin",
            "plan_active": True,
            "plan_expires_at": None,
            "gemini_keys": [],
            "openrouter_key": "",
            "notion_token": "",
            "notion_db_id": "",
        }
    now_mono = time.monotonic()
    with _AUTH_CACHE_LOCK:
        cached = _VAULT_CACHE.get(user.user_id)
        if cached is not None and cached[0] > now_mono:
            return _copy_vault(cached[1])
    url = _supabase_url()
    if not url:
        raise RuntimeError("SUPABASE_URL não configurada no servidor.")
    try:
        resp = httpx.get(
            f"{url}/rest/v1/estudos_api_keys",
            params={"user_id": f"eq.{user.user_id}", "select": "*"},
            headers=_rest_headers(user, upsert=False),
            timeout=8.0,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Erro de conexão ao ler cofre no Supabase: {exc}") from exc
    if resp.status_code != 200:
        raise RuntimeError(f"Erro ao ler chaves no Supabase (HTTP {resp.status_code}).")
    rows = resp.json()
    row = rows[0] if isinstance(rows, list) and rows else {}
    raw_plan = "admin" if is_admin_email(user.email) else str(row.get("plan") or "free")
    expires_at = row.get("plan_expires_at")
    active = _is_pro_active(raw_plan, expires_at)
    effective_plan = raw_plan if active else "free"
    gem_keys = _dedupe_keys([decrypt_secret(k) for k in (row.get("gemini_keys") or [])])
    vault = {
        "plan": effective_plan,
        "plan_active": active,
        "plan_expires_at": expires_at,
        "gemini_keys": gem_keys,
        "openrouter_key": decrypt_secret(str(row.get("openrouter_key") or "")),
        "notion_token": decrypt_secret(str(row.get("notion_token") or "")),
        "notion_db_id": str(row.get("notion_db_id") or "").strip(),
    }
    with _AUTH_CACHE_LOCK:
        if len(_VAULT_CACHE) >= _AUTH_CACHE_MAX:
            _VAULT_CACHE.clear()
        _VAULT_CACHE[user.user_id] = (time.monotonic() + _AUTH_CACHE_TTL_S, _copy_vault(vault))
    return vault


def build_request_context(user: AuthUser) -> RequestVaultContext:
    vault = get_user_vault(user)
    return RequestVaultContext(
        user=user,
        plan=str(vault["plan"]),
        plan_active=bool(vault["plan_active"]),
        plan_expires_at=vault["plan_expires_at"],
        gemini_keys=list(vault["gemini_keys"]),
        openrouter_key=str(vault["openrouter_key"] or ""),
        notion_token=str(vault["notion_token"] or ""),
        notion_db_id=str(vault["notion_db_id"] or ""),
    )


def format_public_vault(user: AuthUser, vault: dict[str, Any]) -> dict[str, Any]:
    gem_keys: list[str] = list(vault.get("gemini_keys") or [])
    or_key = str(vault.get("openrouter_key") or "")
    nt_tok = str(vault.get("notion_token") or "")
    plan = str(vault.get("plan") or "free")
    plan_active = bool(vault.get("plan_active"))
    return {
        "user_id": user.user_id,
        "email": user.email,
        "is_legacy_admin": user.is_legacy_admin,
        "plan": plan,
        "plan_active": plan_active,
        "plan_expires_at": vault.get("plan_expires_at"),
        "can_use_server_keys": user.is_legacy_admin or plan == "admin" or (plan == "pro" and plan_active),
        "gemini_keys_count": len(gem_keys),
        "gemini_keys": [
            {"id": key_fingerprint(k), "masked": mask_key(k)}
            for k in gem_keys
        ],
        "has_openrouter_key": bool(or_key),
        "openrouter_key_masked": mask_key(or_key) if or_key else "",
        "has_notion_token": bool(nt_tok),
        "notion_token_masked": mask_key(nt_tok) if nt_tok else "",
        "notion_db_id": str(vault.get("notion_db_id") or ""),
    }


def save_user_vault(
    user: AuthUser,
    *,
    gemini_keys_replace: list[str] | None = None,
    gemini_keys_add: list[str] | None = None,
    gemini_key_remove_ids: list[str] | None = None,
    openrouter_key: str | None = None,
    notion_token: str | None = None,
    notion_db_id: str | None = None,
) -> dict[str, Any]:
    if user.is_legacy_admin:
        raise ValueError("Entre com uma conta Supabase para salvar chaves na nuvem.")
    url = _supabase_url()
    if not url:
        raise RuntimeError("SUPABASE_URL não configurada no servidor.")
    payload: dict[str, Any] = {
        "user_id": user.user_id,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if gemini_keys_replace is not None or gemini_keys_add is not None or gemini_key_remove_ids is not None:
        if gemini_keys_replace is not None:
            merged = _dedupe_keys(gemini_keys_replace)
        else:
            current = get_user_vault(user)
            merged = list(current.get("gemini_keys") or [])
        if gemini_keys_add:
            merged = _dedupe_keys(merged + list(gemini_keys_add))
        if gemini_key_remove_ids:
            drop = {str(x).strip() for x in gemini_key_remove_ids if str(x).strip()}
            merged = [k for k in merged if key_fingerprint(k) not in drop]
        payload["gemini_keys"] = [encrypt_secret(k) for k in merged]
    if openrouter_key is not None:
        payload["openrouter_key"] = encrypt_secret(openrouter_key)
    if notion_token is not None:
        payload["notion_token"] = encrypt_secret(notion_token)
    if notion_db_id is not None:
        payload["notion_db_id"] = str(notion_db_id or "").strip()

    try:
        resp = httpx.post(
            f"{url}/rest/v1/estudos_api_keys",
            params={"on_conflict": "user_id"},
            headers=_rest_headers(user, upsert=True),
            json=payload,
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Erro de conexão ao salvar chaves no Supabase: {exc}") from exc
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Erro ao salvar chaves no Supabase (HTTP {resp.status_code}).")
    with _AUTH_CACHE_LOCK:
        _VAULT_CACHE.pop(user.user_id, None)
    return get_user_vault(user)
