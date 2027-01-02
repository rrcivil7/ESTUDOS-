"""Roteador Gemini orientado a MODELO com orquestração thread-safe de 4 chaves e parser resiliente."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import hashlib
import json
import logging
import math
import re
import threading
import time
from typing import Any, Callable, Iterator, Literal

from backend.core.config import (
    get_gemini_keys,
    get_gemini_paid_daily_cap_usd,
    get_gemini_paid_key,
    get_secret,
)
from backend.core.user_auth import get_current_context


def get_active_openrouter_config() -> dict[str, str]:
    """Retorna OpenRouter do servidor apenas para Pro/Admin (ou sem contexto).
    Usuarios Free usam exclusivamente a propria chave salva no cofre."""
    cfg = get_openrouter_config()
    ctx = get_current_context()
    if ctx is None or ctx.can_use_server_keys:
        return cfg
    out = dict(cfg)
    out["api_key"] = (ctx.openrouter_key or "").strip()
    return out


def get_active_gemini_paid_key() -> str:
    """Retorna GEMINI_PAID_API_KEY apenas para Pro/Admin (ou sem contexto).
    Usuarios Free (BYOK) nunca consomem a chave paga do servidor."""
    ctx = get_current_context()
    if ctx is not None and not ctx.can_use_server_keys:
        return ""
    return get_gemini_paid_key()


logger = logging.getLogger("estudos.ai_router")

TIER_LITE = "lite"
TIER_FLASH = "flash"
TIER_PRO = "pro"

DEFAULT_MODEL = "gemini-helium"
# Cascata geral (Notion e chamadas genéricas): sem 3.5-flash (deprecated) e sem 3.8-flash (sobe de preço em 01/01/2027 e alucina 55%).
MODEL_CASCADE: list[str] = [
    "gemini-helium",
    "gemini-4-hydrogen",
    "gemini-3.6-flash",
]
# Cascatas enxutas dedicadas para Cards e Estudo Ativo (máx. 2 modelos na fase grátis para nunca travar).
CARD_GEMINI_CASCADE: list[str] = [
    "gemini-helium",
    "gemini-4-hydrogen",
]
CHAT_GEMINI_CASCADE: list[str] = [
    "gemini-4-hydrogen",
    "gemini-helium",
]
FAST_MODEL_CASCADE: list[str] = [
    "gemini-3.5-flash-lite",
    "gemini-helium",
    "gemini-4-hydrogen",
]
AVAILABLE_MODELS: list[str] = list(MODEL_CASCADE)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODEL = "openai/gpt-6.1-terra"
DEFAULT_OPENROUTER_FALLBACK_MODEL = "qwen/qwen4-max"
OPENROUTER_FALLBACK_KINDS = ("model_outage", "rate_limit", "auth_error", "model_404")
OPENROUTER_TIMEOUT_S = 45.0

# Perfis segmentados:
# - Cards/Estudo Ativo: Gemini Grátis (cascata enxuta com teto rígido) -> Gemini Pago Flex/Standard -> OpenRouter fallback
# - Ajustes simples/mecânicos: gemini-3.5-flash-lite grátis -> claude-haiku-5.5 / deepseek-v4.1-flash
# - Notion mantém Gemini grátis (4 chaves) primeiro (use_paid_gemini=False).
TASK_PROFILES: dict[str, dict[str, Any]] = {
    "mechanical_fast": {
        "temperature": 0.0,
        "fast": True,
        "thinking_level": "LOW",
        "gemini_models": ["gemini-3.5-flash-lite"],
        "openrouter_models": [
            "anthropic/claude-haiku-5.5",
            "deepseek/deepseek-v4.1-flash-1214",
            "openai/gpt-6-luna",
            "minimax/minimax-m3.1-flash",
        ],
        "reasoning_effort": None,
    },
    "simple_card_edit": {
        "temperature": 0.1,
        "fast": True,
        "thinking_level": "LOW",
        "gemini_models": ["gemini-3.5-flash-lite"],
        "openrouter_models": [
            "anthropic/claude-haiku-5.5",
            "deepseek/deepseek-v4.1-flash-1214",
            "openai/gpt-6-luna",
        ],
        "reasoning_effort": None,
    },
    "batch_volume": {
        "temperature": 0.25,
        "fast": False,
        "thinking_level": "MEDIUM",
        "gemini_models": list(CARD_GEMINI_CASCADE),
        "openrouter_models": [
            "anthropic/claude-sonnet-5.6",
            "mistralai/mistral-5-flash",
            "moonshotai/kimi-k3.2-flash",
        ],
        "reasoning_effort": "low",
    },
    "surgical_edit": {
        "temperature": 0.2,
        "fast": False,
        "thinking_level": "MEDIUM",
        "gemini_models": list(CARD_GEMINI_CASCADE),
        "openrouter_models": [
            "anthropic/claude-sonnet-5.6",
            "mistralai/mistral-5-flash",
            "moonshotai/kimi-k3.2-flash",
        ],
        "reasoning_effort": "low",
    },
    "deep_card": {
        "temperature": 0.25,
        "fast": False,
        "thinking_level": "MEDIUM",
        "gemini_models": list(CARD_GEMINI_CASCADE),
        "openrouter_models": [
            "anthropic/claude-sonnet-5.6",
            "mistralai/mistral-5-flash",
            "moonshotai/kimi-k3.2-flash",
        ],
        "reasoning_effort": "low",
    },
    "clinical_card": {
        "temperature": 0.25,
        "fast": False,
        "thinking_level": "MEDIUM",
        "gemini_models": list(CARD_GEMINI_CASCADE),
        "openrouter_models": [
            "anthropic/claude-sonnet-5.6",
            "mistralai/mistral-5-flash",
            "moonshotai/kimi-k3.2-flash",
        ],
        "reasoning_effort": "low",
    },
    "active_study_chat": {
        "temperature": 0.2,
        "fast": False,
        "thinking_level": "MEDIUM",
        "gemini_models": list(CHAT_GEMINI_CASCADE),
        "openrouter_models": [
            "anthropic/claude-sonnet-5.6",
            "mistralai/mistral-5-flash",
            "moonshotai/kimi-k3.2-flash",
        ],
        "reasoning_effort": "medium",
    },
    "atomic_split": {
        "temperature": 0.25,
        "fast": False,
        "thinking_level": "MEDIUM",
        "gemini_models": list(CARD_GEMINI_CASCADE),
        "openrouter_models": [
            "anthropic/claude-sonnet-5.6",
            "mistralai/mistral-5-flash",
            "moonshotai/kimi-k3.2-flash",
        ],
        "reasoning_effort": "low",
    },
    "deep_audit": {
        "temperature": 0.1,
        "fast": False,
        "thinking_level": "HIGH",
        "gemini_models": list(CHAT_GEMINI_CASCADE),
        "openrouter_models": [
            "anthropic/claude-sonnet-5.6",
            "qwen/qwen4-max",
            "deepseek/deepseek-v4-pro",
        ],
        "reasoning_effort": "medium",
    },
    "collection_deep_scan": {
        "temperature": 0.0,
        "fast": True,
        "thinking_level": "LOW",
        "gemini_models": ["gemini-3.5-flash-lite"],
        "openrouter_models": [
            "openai/gpt-6-luna",
            "deepseek/deepseek-v4.1-flash-1017",
            "meta/muse-ember-1.1",
        ],
        "reasoning_effort": None,
    },
}

ErrorKind = Literal[
    "thinking_400",
    "billing_error",
    "model_404",
    "auth_error",
    "rate_limit",
    "model_outage",
    "client_error",
]

_HTTP_STATUS_RE = re.compile(r"(?:^|\b(?:http|status(?:\s*code)?)\s*[:=]?\s*)(\d{3})\b", re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json|JSON|html|HTML|[a-zA-Z0-9_-]+)?\s*(.*?)```", re.DOTALL)
_LEADING_FENCE_RE = re.compile(r"^\s*```(?:json|JSON|html|HTML|[a-zA-Z0-9_-]+)?\s*\n?", re.DOTALL)
_TRAILING_FENCE_RE = re.compile(r"\n?\s*```\s*$")
_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")


@dataclass
class AttemptLog:
    model: str
    key_index: int
    status: str
    kind: str = ""
    detail: str = ""
    elapsed_s: float = 0.0


@dataclass
class AIResponse:
    text: str
    model: str
    key_index: int
    ttft_s: float
    total_s: float
    finish_reason: str = ""
    attempts: list[AttemptLog] = field(default_factory=list)
    provider: str = "gemini"
    fallback_used: bool = False
    wall_s: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    cost_source: str = "free_tier"
    usage_ledger: list[dict[str, Any]] = field(default_factory=list)
    base64_stripped: bool = False
    service_tier: str = ""
    grounding_sources: list[dict[str, str]] = field(default_factory=list)
    daily_cap_hit: bool = False


class AIRouterError(RuntimeError):
    def __init__(
        self,
        kind: str,
        message: str,
        *,
        attempts: list[AttemptLog] | None = None,
        partial_text: str = "",
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.attempts = attempts or []
        self.partial_text = partial_text


def _estimate_gemini_cost_usd(
    model: str,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
    reasoning_tokens: int = 0,
    *,
    service_tier: str = "standard",
) -> float:
    """Calcula custo real da API paga do Google AI Studio (incluindo thinking tokens na tarifa de output e cache 95% off)."""
    m = (model or "").lower()
    if "flash-lite" in m:
        in_rate, cache_rate, out_rate = 0.30, 0.015, 2.50
    elif "helium" in m or "hydrogen" in m or "3.6-flash" in m or "3.8-flash" in m:
        in_rate, cache_rate, out_rate = 1.50, 0.075, 7.50
    elif "pro" in m:
        in_rate, cache_rate, out_rate = 2.00, 0.10, 12.00
    else:
        in_rate, cache_rate, out_rate = 1.50, 0.075, 7.50
    if str(service_tier or "").strip().lower() == "flex":
        in_rate *= 0.5
        cache_rate *= 0.5
        out_rate *= 0.5
    non_cached_in = max(0, int(prompt_tokens) - int(cached_tokens))
    # Na Gemini API paga, thoughts_token_count (reasoning_tokens) é cobrado na tarifa de output junto com candidates_token_count.
    billable_out = max(0, int(completion_tokens)) + max(0, int(reasoning_tokens))
    return (
        non_cached_in * in_rate
        + max(0, int(cached_tokens)) * cache_rate
        + billable_out * out_rate
    ) / 1_000_000.0


def build_usage_breakdown(ledger: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Consolida o extrato transparente por chamada e por modelo."""
    calls = [dict(c) for c in (ledger or []) if isinstance(c, dict)]
    by_model_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    total_cost = 0.0
    total_tokens = 0
    total_elapsed_s = 0.0
    for c in calls:
        prov = str(c.get("provider") or "")
        mod = str(c.get("model") or "")
        stier = str(c.get("service_tier") or "")
        p_tok = max(0, int(c.get("prompt_tokens") or 0))
        cached_tok = max(0, int(c.get("cached_tokens") or 0))
        c_tok = max(0, int(c.get("completion_tokens") or 0))
        r_tok = max(0, int(c.get("reasoning_tokens") or 0))
        elapsed = max(0.0, float(c.get("elapsed_s") or 0.0))
        is_free_gemini = prov in ("gemini", "gemini_free")
        cost = 0.0 if is_free_gemini else float(c.get("cost_usd") or 0.0)
        default_src = "free_tier" if is_free_gemini else (
            "estimated_flex" if prov == "gemini_paid" and stier == "flex" else
            "estimated_standard" if prov == "gemini_paid" else "estimated"
        )
        cost_src = str(c.get("cost_source") or default_src)
        total_cost += cost
        total_tokens += p_tok + c_tok
        total_elapsed_s += elapsed
        k = (prov, mod, stier)
        entry = by_model_map.get(k)
        if entry is None:
            entry = {
                "provider": prov,
                "model": mod,
                "service_tier": stier,
                "calls": 0,
                "prompt_tokens": 0,
                "cached_tokens": 0,
                "completion_tokens": 0,
                "reasoning_tokens": 0,
                "total_tokens": 0,
                "elapsed_s": 0.0,
                "cost_usd": 0.0,
                "cost_source": cost_src,
            }
            by_model_map[k] = entry
        entry["calls"] += 1
        entry["prompt_tokens"] += p_tok
        entry["cached_tokens"] += cached_tok
        entry["completion_tokens"] += c_tok
        entry["reasoning_tokens"] += r_tok
        entry["total_tokens"] += p_tok + c_tok
        entry["elapsed_s"] = round(entry["elapsed_s"] + elapsed, 2)
        entry["cost_usd"] = round(entry["cost_usd"] + cost, 6)
        if cost_src == "api_exact":
            entry["cost_source"] = "api_exact"
    return {
        "total_cost_usd": round(total_cost, 6),
        "total_tokens": total_tokens,
        "total_elapsed_s": round(total_elapsed_s, 2),
        "models_count": len(by_model_map),
        "calls": calls,
        "by_model": list(by_model_map.values()),
    }


def merge_usage_ledgers(*ledgers: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for lg in ledgers:
        if lg:
            merged.extend(dict(item) for item in lg if isinstance(item, dict))
    return merged


def _extract_gemini_usage(resp: Any) -> dict[str, int]:
    meta = getattr(resp, "usage_metadata", None)
    if meta is None:
        return {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0, "reasoning_tokens": 0}
    return {
        "prompt_tokens": int(getattr(meta, "prompt_token_count", 0) or 0),
        "completion_tokens": int(getattr(meta, "candidates_token_count", 0) or 0),
        "cached_tokens": int(getattr(meta, "cached_content_token_count", 0) or 0),
        "reasoning_tokens": int(getattr(meta, "thoughts_token_count", 0) or 0),
    }


def _extract_gemini_grounding_sources(resp: Any) -> list[dict[str, str]]:
    """Extrai fontes web consultadas via Google Search Grounding (título, URI e domínio)."""
    sources: list[dict[str, str]] = []
    seen_uris: set[str] = set()
    try:
        candidates = getattr(resp, "candidates", None) or []
        for cand in candidates:
            gm = getattr(cand, "grounding_metadata", None)
            if gm is None:
                continue
            chunks = getattr(gm, "grounding_chunks", None) or []
            for ch in chunks:
                web = getattr(ch, "web", None)
                if web is None and isinstance(ch, dict):
                    web = ch.get("web")
                if web is None:
                    continue
                uri = str(
                    getattr(web, "uri", None) or (web.get("uri") if isinstance(web, dict) else "") or ""
                ).strip()
                title = str(
                    getattr(web, "title", None) or (web.get("title") if isinstance(web, dict) else "") or ""
                ).strip()
                domain = str(
                    getattr(web, "domain", None) or (web.get("domain") if isinstance(web, dict) else "") or ""
                ).strip()
                if not uri or uri in seen_uris:
                    continue
                seen_uris.add(uri)
                sources.append(
                    {
                        "title": title or domain or uri,
                        "uri": uri,
                        "domain": domain,
                    }
                )
    except Exception:
        pass
    return sources


def key_fingerprint(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:8]


def mask_secrets(text: str, keys: list[str]) -> str:
    masked = str(text)
    for k in keys:
        if k and len(k) >= 6 and k in masked:
            masked = masked.replace(k, f"***{k[-3:]}")
    return masked


_RESIDUAL_BASE64_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]{200,}")


def _strip_residual_base64(value: Any) -> tuple[Any, bool]:
    if isinstance(value, str):
        cleaned, count = _RESIDUAL_BASE64_RE.subn("[IMAGEM_OMITIDA_BASE64]", value)
        return cleaned, count > 0
    if isinstance(value, list):
        any_stripped = False
        out = []
        for item in value:
            cleaned_item, stripped = _strip_residual_base64(item)
            any_stripped = any_stripped or stripped
            out.append(cleaned_item)
        return out, any_stripped
    if isinstance(value, tuple):
        any_stripped = False
        out = []
        for item in value:
            cleaned_item, stripped = _strip_residual_base64(item)
            any_stripped = any_stripped or stripped
            out.append(cleaned_item)
        return tuple(out), any_stripped
    if isinstance(value, dict):
        any_stripped = False
        out = {}
        for k, v in value.items():
            cleaned_v, stripped = _strip_residual_base64(v)
            any_stripped = any_stripped or stripped
            out[k] = cleaned_v
        return out, any_stripped
    return value, False


def classify_token_usage(
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
    provider: str,
    action: str,
    cache_hit: bool = False,
    base64_stripped: bool = False,
    escalated: bool = False,
) -> dict[str, Any]:
    p_tok = max(0, int(prompt_tokens or 0))
    c_tok = max(0, int(completion_tokens or 0))
    total_tokens = p_tok + c_tok
    cost = float(cost_usd or 0.0)

    alert_level = "normal"
    alert_reason = ""
    if total_tokens >= 25000 or cost >= 0.02 or bool(base64_stripped):
        alert_level = "alto"
        if base64_stripped:
            alert_reason = "Base64 bloqueado automaticamente"
        elif cost >= 0.02:
            alert_reason = "Custo elevado nesta ação"
        else:
            alert_reason = "Consumo elevado nesta ação"
    elif total_tokens >= 12000 or cost >= 0.008 or bool(escalated):
        alert_level = "atencao"
        if escalated:
            alert_reason = "Escalado para modelo pago"
        else:
            alert_reason = "Consumo moderado nesta ação"

    return {
        "action": str(action or ""),
        "provider": str(provider or ""),
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "total_tokens": total_tokens,
        "cost_usd": round(cost, 6),
        "cache_hit": bool(cache_hit),
        "base64_stripped": bool(base64_stripped),
        "escalated": bool(escalated),
        "alert_level": alert_level,
        "alert_reason": alert_reason,
    }


def _has_http_code(text: str, *codes: int) -> bool:
    for code in codes:
        if re.search(rf"\b{code}\b", text):
            return True
    return False


def _extract_explicit_http_status(text: str) -> int | None:
    m = _HTTP_STATUS_RE.search(text.strip())
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def classify_error(msg: str) -> ErrorKind:
    text = str(msg)
    low = text.lower()
    http_status = _extract_explicit_http_status(text)

    if (http_status == 400 or _has_http_code(text, 400) or "invalid_argument" in low) and any(
        tok in low for tok in ("thinking", "thinking_level", "thinking_budget")
    ):
        return "thinking_400"

    if "manually set deadline" in low and "too short" in low:
        return "model_outage"

    # Quando há status HTTP explícito na resposta, respeita-o primeiro
    # para evitar que números no corpo (ex.: "500000", "line 404", "limit 429") causem falso positivo.
    if http_status is not None:
        if http_status == 402:
            return "billing_error"
        if http_status in (401, 403):
            return "auth_error"
        if http_status == 404:
            return "model_404"
        if http_status == 429:
            return "rate_limit"
        if http_status == 400:
            return "client_error"
        if 500 <= http_status <= 599:
            return "model_outage"

    if (
        _has_http_code(text, 402)
        or any(
            tok in low
            for tok in (
                "payment required",
                "insufficient credits",
                "out of credits",
                "credit limit",
                "more credits",
            )
        )
    ):
        return "billing_error"

    if (
        _has_http_code(text, 404)
        or any(
            tok in low
            for tok in ("not_found", "is not found", "no longer available", "does not exist")
        )
    ):
        return "model_404"

    if (
        _has_http_code(text, 401, 403)
        or any(
            tok in low
            for tok in (
                "api_key_invalid",
                "api key not valid",
                "invalid api key",
                "permission_denied",
                "unauthenticated",
            )
        )
    ):
        return "auth_error"

    if (
        _has_http_code(text, 429)
        or any(
            tok in low
            for tok in (
                "resource_exhausted",
                "resourceexhausted",
                "quota",
                "rate limit",
                "too many requests",
            )
        )
    ):
        return "rate_limit"

    if (
        _has_http_code(text, 500, 502, 503, 504)
        or any(
            tok in low
            for tok in (
                "unavailable",
                "overloaded",
                "deadline_exceeded",
                "internal",
                "timed out",
                "timeout",
                "readtimeout",
                "connecttimeout",
                "connection reset",
                "connectionerror",
                "remoteprotocolerror",
                "empty_response",
                "server disconnected",
            )
        )
    ):
        return "model_outage"

    if _has_http_code(text, 400) or "invalid_argument" in low:
        return "client_error"

    return "model_outage"


def resolve_thinking_level(model: str, requested: str | None = None) -> str:
    """Nível de raciocínio seguro: respeita LOW/MEDIUM/HIGH quando solicitado; padrão MEDIUM."""
    if requested:
        req = str(requested).strip().upper()
        if req in ("LOW", "MEDIUM", "HIGH"):
            return req
    return "MEDIUM"


def clean_code_fences(raw: str) -> str:
    """Remove cercas markdown (```html, ```json, ```) mesmo se truncadas no final."""
    s = str(raw or "").strip()
    if not s:
        return ""
    m = _FENCE_RE.search(s)
    if m and m.group(1).strip():
        return m.group(1).strip()
    if _LEADING_FENCE_RE.match(s):
        s = _LEADING_FENCE_RE.sub("", s, count=1)
        s = _TRAILING_FENCE_RE.sub("", s)
    return s.strip()


def _extract_balanced_json(text: str) -> str | None:
    starts = [i for i, ch in enumerate(text) if ch in "{["]
    for start in starts:
        opening = text[start]
        closing = "}" if opening == "{" else "]"
        depth = 0
        in_str = False
        escape = False
        for idx in range(start, len(text)):
            ch = text[idx]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opening:
                depth += 1
            elif ch == closing:
                depth -= 1
                if depth == 0:
                    return text[start : idx + 1]
        if depth > 0:
            break
    return None


def _recover_truncated_json(text: str) -> Any | None:
    """Tenta recuperar JSON parcial/truncado (ex.: MAX_TOKENS) fechando strings e colchetes."""
    s = text.strip()
    idx_obj = s.find("{")
    idx_arr = s.find("[")
    starts = [i for i in (idx_obj, idx_arr) if i >= 0]
    if not starts:
        return None
    base = s[min(starts) :]

    # Tenta progressivamente: inteiro fechado -> cortando na última vírgula -> último objeto '}' completo
    cuts: list[str] = [base]
    last_brace = base.rfind("}")
    if last_brace > 0:
        cuts.append(base[: last_brace + 1])
    last_comma = base.rfind(",")
    if last_comma > 0:
        cuts.append(base[:last_comma])

    for candidate in cuts:
        stack: list[str] = []
        in_str = False
        escape = False
        for ch in candidate:
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                stack.append("}")
            elif ch == "[":
                stack.append("]")
            elif ch in ("}", "]") and stack and stack[-1] == ch:
                stack.pop()

        repaired = candidate.rstrip()
        if in_str:
            if repaired.endswith("\\"):
                repaired = repaired[:-1]
            repaired += '"'
        repaired = repaired.rstrip().rstrip(",")
        repaired = _TRAILING_COMMA_RE.sub(r"\1", repaired)
        repaired += "".join(reversed(stack))
        try:
            return json.loads(repaired, strict=False)
        except json.JSONDecodeError:
            continue
    return None


def repair_and_parse_json(raw: str) -> Any:
    """Extrai e corrige cercas markdown, vírgulas finais e respostas parciais/truncadas."""
    if not raw or not raw.strip():
        raise ValueError("Resposta vazia ao esperar JSON.")

    candidates: list[str] = []
    stripped = raw.strip()
    candidates.append(stripped)

    cleaned_fence = clean_code_fences(stripped)
    if cleaned_fence and cleaned_fence not in candidates:
        candidates.append(cleaned_fence)

    for match in _FENCE_RE.findall(stripped):
        inner = match.strip()
        if inner and inner not in candidates:
            candidates.append(inner)

    for base in list(candidates):
        balanced = _extract_balanced_json(base)
        if balanced and balanced not in candidates:
            candidates.append(balanced)

    last_err: Exception | None = None
    for cand in candidates:
        for variant in (cand, _TRAILING_COMMA_RE.sub(r"\1", cand)):
            try:
                return json.loads(variant, strict=False)
            except json.JSONDecodeError as exc:
                last_err = exc

    for cand in candidates:
        recovered = _recover_truncated_json(cand)
        if recovered is not None:
            logger.warning("JSON parcial recuperado deterministicamente após truncamento.")
            return recovered

    raise ValueError(f"JSON inválido após reparo determinístico: {last_err}")


def was_json_truncated(raw: str) -> bool:
    """Retorna True se o JSON só pôde ser recuperado por fechamento de corte abrupto (_recover_truncated_json)."""
    if not raw or not raw.strip():
        return False
    stripped = raw.strip()
    candidates: list[str] = [stripped]
    cleaned_fence = clean_code_fences(stripped)
    if cleaned_fence and cleaned_fence not in candidates:
        candidates.append(cleaned_fence)
    for match in _FENCE_RE.findall(stripped):
        inner = match.strip()
        if inner and inner not in candidates:
            candidates.append(inner)
    for base in list(candidates):
        balanced = _extract_balanced_json(base)
        if balanced and balanced not in candidates:
            candidates.append(balanced)
    for cand in candidates:
        for variant in (cand, _TRAILING_COMMA_RE.sub(r"\1", cand)):
            try:
                json.loads(variant, strict=False)
                return False
            except json.JSONDecodeError:
                continue
    for cand in candidates:
        if _recover_truncated_json(cand) is not None:
            return True
    return False


def is_response_truncated(resp: AIResponse | None) -> bool:
    """Retorna True se a resposta foi cortada por limite de tokens (finish_reason) ou JSON truncado."""
    if resp is None:
        return False
    fr = str(getattr(resp, "finish_reason", "") or "").strip().lower()
    if fr in ("length", "max_tokens", "finish_reason_max_tokens") or "max_tokens" in fr:
        return True
    txt = str(getattr(resp, "text", "") or "")
    return bool(txt) and was_json_truncated(txt)


def _extract_response_text(resp: Any) -> tuple[str, str]:
    finish_reason = ""
    try:
        cands = getattr(resp, "candidates", None) or []
        if cands:
            fr = getattr(cands[0], "finish_reason", "")
            finish_reason = str(fr) if fr else ""
    except Exception:
        pass

    try:
        txt = resp.text
        if txt:
            return str(txt), finish_reason
    except Exception:
        pass

    parts_out: list[str] = []
    try:
        for cand in getattr(resp, "candidates", None) or []:
            content = getattr(cand, "content", None)
            for part in getattr(content, "parts", None) or []:
                t = getattr(part, "text", None)
                if t:
                    parts_out.append(str(t))
    except Exception:
        pass
    return "".join(parts_out), finish_reason


GEMINI_MIN_SERVER_DEADLINE_S = 10


def _default_client_factory(api_key: str, timeout_s: float) -> Any:
    from google import genai
    from google.genai import types

    eff_timeout = max(3.0, float(timeout_s))
    server_deadline = max(GEMINI_MIN_SERVER_DEADLINE_S, math.ceil(eff_timeout))
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=int(eff_timeout * 1000),
            headers={"X-Server-Timeout": str(server_deadline)},
        ),
    )


def _is_temperature_deprecated_gemini(model: str) -> bool:
    """Gemini 3.5-flash-lite, 3.6+, 3.8+, 4-* e Helium depreciam temperature/top_p/top_k."""
    m = (model or "").strip().lower()
    if not m:
        return False
    return any(
        tok in m
        for tok in (
            "helium",
            "hydrogen",
            "gemini-4",
            "gemini-3.5-flash-lite",
            "gemini-3.6",
            "gemini-3.8",
        )
    )


def _build_genai_config(
    *,
    thinking_level: str | None,
    system_instruction: str | None,
    temperature: float | None,
    max_output_tokens: int | None,
    response_mime_type: str | None,
    response_schema: Any,
    model: str = "",
    service_tier: str | None = None,
    enable_google_search: bool = False,
) -> Any:
    eff_temp = None if _is_temperature_deprecated_gemini(model) else temperature
    eff_tier = str(service_tier or "").strip().lower() or None
    try:
        from google.genai import types
    except Exception:
        cfg: dict[str, Any] = {}
        if thinking_level:
            cfg["thinking_level"] = thinking_level
        if system_instruction:
            cfg["system_instruction"] = system_instruction
        if eff_temp is not None:
            cfg["temperature"] = eff_temp
        if max_output_tokens is not None:
            cfg["max_output_tokens"] = max_output_tokens
        if response_mime_type:
            cfg["response_mime_type"] = response_mime_type
        if response_schema is not None:
            cfg["response_schema"] = response_schema
        if eff_tier in ("flex", "standard", "priority"):
            cfg["service_tier"] = eff_tier
        if enable_google_search:
            cfg["tools"] = [{"google_search": {}}]
        return cfg

    kwargs: dict[str, Any] = {}
    if thinking_level:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    if eff_temp is not None:
        kwargs["temperature"] = eff_temp
    if max_output_tokens is not None:
        kwargs["max_output_tokens"] = max_output_tokens
    if response_mime_type:
        kwargs["response_mime_type"] = response_mime_type
    if response_schema is not None:
        kwargs["response_schema"] = response_schema
    if eff_tier in ("flex", "standard", "priority"):
        kwargs["service_tier"] = eff_tier
    if enable_google_search:
        kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
    return types.GenerateContentConfig(**kwargs)


def get_openrouter_config() -> dict[str, str]:
    return {
        "api_key": get_secret("OPENROUTER_API_KEY"),
        "model": get_secret("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL),
        "fallback_model": get_secret("OPENROUTER_FALLBACK_MODEL", DEFAULT_OPENROUTER_FALLBACK_MODEL),
    }


def _contents_to_text(contents: Any) -> str:
    """Achata `contents` (str, Part ou lista) em texto puro para provedores só-texto."""
    if isinstance(contents, str):
        return contents
    if isinstance(contents, (list, tuple)):
        return "\n".join(t for t in (_contents_to_text(c) for c in contents) if t)
    text = getattr(contents, "text", None)
    return text if isinstance(text, str) else ""


_OPENROUTER_NO_REASONING_MODELS: set[str] = set()
_OPENROUTER_NO_QUANT_FILTER_MODELS: set[str] = set()


def _estimate_openrouter_cost_usd(
    model: str, prompt_tokens: int, cached_tokens: int, completion_tokens: int
) -> float:
    m = (model or "").lower()
    if "claude-haiku-5.5" in m or "gpt-6-luna" in m:
        in_rate, cache_rate, out_rate = 0.10, 0.01, 0.50
    elif "gpt-6.1-terra" in m:
        in_rate, cache_rate, out_rate = 1.00, 0.05, 5.00
    elif "glm-5.4" in m:
        in_rate, cache_rate, out_rate = 1.00, 0.10, 3.20
    elif "qwen4-max" in m:
        in_rate, cache_rate, out_rate = 1.425, 0.07125, 4.275
    elif "mistral-5-flash" in m:
        in_rate, cache_rate, out_rate = 0.17, 0.02, 0.48
    elif "mistral-5-nano" in m:
        in_rate, cache_rate, out_rate = 0.08, 0.01, 0.24
    elif "mistral-large-4" in m:
        in_rate, cache_rate, out_rate = 0.70, 0.07, 2.10
    elif "sonnet" in m:
        in_rate, cache_rate, out_rate = 2.00, 0.10, 10.00
    elif "minimax-m3.1-flash" in m:
        in_rate, cache_rate, out_rate = 0.075, 0.007, 0.30
    elif "minimax-m4" in m:
        in_rate, cache_rate, out_rate = 0.80, 0.05, 3.10
    elif "kimi-k3.2-flash" in m:
        in_rate, cache_rate, out_rate = 0.30, 0.006, 1.20
    elif "inkling-2-small" in m:
        in_rate, cache_rate, out_rate = 0.15, 0.03, 0.50
    elif "deepseek-v4-pro" in m:
        in_rate, cache_rate, out_rate = 0.89, 0.20, 1.507
    elif "deepseek-v4.1-flash-1017" in m:
        in_rate, cache_rate, out_rate = 0.045, 0.0025, 0.250
    elif "deepseek-v4.1-flash" in m:
        in_rate, cache_rate, out_rate = 0.020, 0.018, 0.100
    elif "muse-ember-1.1" in m:
        in_rate, cache_rate, out_rate = 0.070, 0.0020, 0.350
    elif "qwen3.8-flash" in m:
        in_rate, cache_rate, out_rate = 0.15, 0.016, 0.47
    else:
        in_rate, cache_rate, out_rate = 0.10, 0.01, 0.50
    non_cached_in = max(0, int(prompt_tokens) - int(cached_tokens))
    return (
        non_cached_in * in_rate
        + int(cached_tokens) * cache_rate
        + int(completion_tokens) * out_rate
    ) / 1_000_000.0


def _extract_openrouter_media(contents: Any) -> list[dict[str, Any]]:
    """Extrai partes de imagem (types.Part.inline_data ou dict {mime_type, data}) para o formato image_url do OpenRouter."""
    import base64

    out: list[dict[str, Any]] = []
    if contents is None or isinstance(contents, str):
        return out
    if isinstance(contents, (list, tuple)):
        for item in contents:
            out.extend(_extract_openrouter_media(item))
        return out
    mime = ""
    raw_data: Any = None
    if isinstance(contents, dict):
        if "mime_type" in contents and "data" in contents:
            mime = str(contents.get("mime_type") or "").strip().lower()
            raw_data = contents.get("data")
        elif isinstance(contents.get("inline_data"), dict):
            inline = contents["inline_data"]
            mime = str(inline.get("mime_type") or "").strip().lower()
            raw_data = inline.get("data")
    else:
        inline = getattr(contents, "inline_data", None)
        if inline is not None:
            mime = str(getattr(inline, "mime_type", "") or "").strip().lower()
            raw_data = getattr(inline, "data", None)
    if not mime.startswith("image/") or not raw_data:
        return out
    if isinstance(raw_data, (bytes, bytearray)):
        b64 = base64.b64encode(bytes(raw_data)).decode("ascii")
    elif isinstance(raw_data, str):
        b64 = raw_data.strip()
    else:
        return out
    if b64:
        out.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
    return out


def _call_openrouter(
    api_key: str,
    model: str,
    prompt: str,
    *,
    system: str | None,
    max_tokens: int,
    temperature: float | None,
    json_mode: bool,
    timeout_s: float,
    reasoning_effort: str | None = None,
    media_parts: list[dict[str, Any]] | None = None,
    history_messages: list[dict[str, str]] | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Uma única chamada HTTP (zero retry, exceto fallback único de reasoning 400 e filtro de quantização 400/404). Retorna (texto, modelo_efetivo, usage_meta)."""
    import httpx

    low_model = model.lower()
    uses_explicit_cache = low_model.startswith(("anthropic/", "qwen/"))

    messages: list[dict[str, Any]] = []
    if system:
        if uses_explicit_cache and len(system) >= 1024:
            messages.append(
                {
                    "role": "system",
                    "content": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                }
            )
        else:
            messages.append({"role": "system", "content": system})
    valid_history: list[dict[str, str]] = []
    for h in history_messages or []:
        if not isinstance(h, dict):
            continue
        role = str(h.get("role") or "").strip().lower()
        content = str(h.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            valid_history.append({"role": role, "content": content})
    for idx, h in enumerate(valid_history):
        is_last_hist = idx == len(valid_history) - 1
        if uses_explicit_cache and is_last_hist and len(h["content"]) >= 120:
            messages.append(
                {
                    "role": h["role"],
                    "content": [{"type": "text", "text": h["content"], "cache_control": {"type": "ephemeral"}}],
                }
            )
        else:
            messages.append({"role": h["role"], "content": h["content"]})
    user_content: Any = (
        [{"type": "text", "text": prompt}, *media_parts]
        if media_parts
        else prompt
    )
    messages.append({"role": "user", "content": user_content})
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": int(max_tokens),
        "usage": {"include": True},
    }
    if temperature is not None:
        payload["temperature"] = temperature
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if reasoning_effort and model not in _OPENROUTER_NO_REASONING_MODELS:
        payload["reasoning"] = {"effort": reasoning_effort}
    if low_model.startswith("google/"):
        raise RuntimeError(f"Modelo Google bloqueado no OpenRouter por política do projeto: {model}")
    if low_model.startswith("deepseek/") and model not in _OPENROUTER_NO_QUANT_FILTER_MODELS:
        payload["provider"] = {
            "quantizations": ["fp8", "bf16", "fp16"],
            "sort": "throughput",
            "allow_fallbacks": True,
        }
    elif low_model.startswith("anthropic/") and model not in _OPENROUTER_NO_QUANT_FILTER_MODELS:
        # Roteamento sticky no provedor Anthropic maximiza cache de prompt (até 95% de desconto)
        payload["provider"] = {
            "order": ["Anthropic"],
            "allow_fallbacks": True,
        }
    elif low_model.startswith("qwen/") and model not in _OPENROUTER_NO_QUANT_FILTER_MODELS:
        # Roteamento sticky no Alibaba preserva cache explícito do Qwen4 Max (95% OFF)
        payload["provider"] = {
            "order": ["Alibaba"],
            "allow_fallbacks": True,
        }
    elif low_model.startswith("mistralai/") and model not in _OPENROUTER_NO_QUANT_FILTER_MODELS:
        # Roteamento sticky no Mistral preserva cache implícito de prefixo (90% OFF)
        payload["provider"] = {
            "order": ["Mistral"],
            "allow_fallbacks": True,
        }
    elif low_model.startswith("moonshotai/") and model not in _OPENROUTER_NO_QUANT_FILTER_MODELS:
        # Evita alternância de provedores (sort=throughput) que quebrava o cache implícito de 98% OFF
        payload["provider"] = {
            "order": ["Moonshot AI"],
            "allow_fallbacks": True,
        }
    elif low_model.startswith("z-ai/") and model not in _OPENROUTER_NO_QUANT_FILTER_MODELS:
        # Evita sort=throughput no GLM-5.4 (forçava endpoints caros como Modal a $1.40/$4.40)
        payload["provider"] = {
            "allow_fallbacks": True,
        }
    elif model not in _OPENROUTER_NO_QUANT_FILTER_MODELS:
        payload["provider"] = {
            "sort": "throughput",
            "allow_fallbacks": True,
        }

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    resp = httpx.post(
        OPENROUTER_URL,
        json=payload,
        headers=headers,
        timeout=timeout_s,
    )
    for _ in range(2):
        low_text = resp.text.lower()
        if (
            resp.status_code == 400
            and "reasoning" in payload
            and ("reasoning" in low_text or "effort" in low_text)
        ):
            _OPENROUTER_NO_REASONING_MODELS.add(model)
            payload.pop("reasoning", None)
            resp = httpx.post(
                OPENROUTER_URL,
                json=payload,
                headers=headers,
                timeout=timeout_s,
            )
            continue
        if (
            resp.status_code in (400, 404)
            and "provider" in payload
            and any(tok in low_text for tok in ("provider", "quantiz", "no endpoints"))
        ):
            _OPENROUTER_NO_QUANT_FILTER_MODELS.add(model)
            payload.pop("provider", None)
            logger.warning(
                "OpenRouter HTTP %s rejeitou filtro de quantização em %s; memorizado e reenviado sem filtro.",
                resp.status_code,
                model,
            )
            resp = httpx.post(
                OPENROUTER_URL,
                json=payload,
                headers=headers,
                timeout=timeout_s,
            )
            continue
        break

    if resp.status_code >= 400:
        raise RuntimeError(f"OpenRouter HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    choice = (data.get("choices") or [{}])[0] or {}
    text = (choice.get("message") or {}).get("content") or ""
    if not str(text).strip():
        raise RuntimeError("OpenRouter resposta vazia")
    finish_reason = str(choice.get("finish_reason") or choice.get("native_finish_reason") or "").strip()
    used_model = str(data.get("model") or model)
    usage = data.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    details = usage.get("prompt_tokens_details") or {}
    comp_details = usage.get("completion_tokens_details") or {}
    cached_tokens = int(details.get("cached_tokens") or usage.get("cache_read_input_tokens") or 0)
    reasoning_tokens = int(comp_details.get("reasoning_tokens") or 0)
    if finish_reason.lower() == "length":
        logger.warning(
            "OpenRouter resposta truncada (finish_reason=length): model=%s completion_tokens=%d reasoning_tokens=%d",
            used_model,
            completion_tokens,
            reasoning_tokens,
        )
    raw_cost = usage.get("cost")
    if raw_cost is not None:
        cost_usd = float(raw_cost)
        cost_source = "api_exact"
    else:
        cost_usd = _estimate_openrouter_cost_usd(used_model, prompt_tokens, cached_tokens, completion_tokens)
        cost_source = "estimated"
    usage_meta = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cached_tokens": cached_tokens,
        "reasoning_tokens": reasoning_tokens,
        "cost_usd": cost_usd,
        "cost_source": cost_source,
        "finish_reason": finish_reason,
    }
    return str(text), used_model, usage_meta


class AIRouter:
    """
    Orquestrador thread-safe com cascata fixa de modelos e rotação de até 4 chaves:
    - 429/RESOURCE_EXHAUSTED/quota: mantém o mesmo modelo, põe a chave em cooldown de 60s e rotaciona.
    - 500/502/503/504/UNAVAILABLE/overloaded/timeout/vazio: pula imediatamente para o próximo modelo da cascata.
    - 400 citando thinking: reenvia imediatamente sem thinking_config e memoriza o modelo em set em memória.
    - 401/403: desativa apenas a chave e segue no mesmo modelo.
    - 404: desativa o modelo na sessão.
    """

    def __init__(
        self,
        *,
        client_factory: Callable[[str, float], Any] | None = None,
        clock: Callable[[], float] | None = None,
        base_model_cooldown_s: float = 180.0,
        max_model_cooldown_s: float = 180.0,
        key_429_cooldown_s: float = 60.0,
        key_429_repeat_cooldown_s: float = 900.0,
        auth_cooldown_s: float = 3600.0,
        not_found_cooldown_s: float = 86400.0,
        openrouter_cooldown_s: float = 120.0,
        circuit_quarantine_s: float = 90.0,
    ) -> None:
        self._client_factory = client_factory or _default_client_factory
        self._clock = clock or time.time
        self._base_model_cooldown_s = base_model_cooldown_s
        self._max_model_cooldown_s = max_model_cooldown_s
        self._key_429_cooldown_s = key_429_cooldown_s
        self._key_429_repeat_cooldown_s = key_429_repeat_cooldown_s
        self._auth_cooldown_s = auth_cooldown_s
        self._not_found_cooldown_s = not_found_cooldown_s
        self._openrouter_cooldown_s = openrouter_cooldown_s
        self._circuit_quarantine_s = circuit_quarantine_s

        self._lock = threading.Lock()
        self._clients: dict[tuple[str, int], Any] = {}
        self._model_open_until: dict[str, float] = {}
        self._model_strikes: dict[str, int] = {}
        self._model_reason: dict[str, str] = {}
        self._model_disabled: set[str] = set()
        self._models_no_thinking: set[str] = set()
        self._key_429_until: dict[str, float] = {}
        self._pair_429_until: dict[tuple[str, str], float] = {}
        self._pair_429_strikes: dict[tuple[str, str], int] = {}
        self._key_dead_until: dict[str, float] = {}
        self._cb_failures: dict[tuple[int, str], int] = {}
        self._cb_quarantine_until: dict[tuple[int, str], float] = {}
        self._openrouter_open_until: dict[str, float] = {}
        self._in_flight_keys: dict[str, int] = {}
        self._rr_cursor: int = 0
        self._model_stats: dict[str, dict[str, Any]] = {}
        self._last_response_meta: dict[str, Any] = {}
        self._recent_events: deque[dict[str, Any]] = deque(maxlen=40)
        self._paid_spend_date: str = ""
        self._paid_spend_usd: float = 0.0

    def reset_health(self) -> None:
        with self._lock:
            self._model_open_until.clear()
            self._model_strikes.clear()
            self._model_reason.clear()
            self._model_disabled.clear()
            self._key_429_until.clear()
            self._pair_429_until.clear()
            self._pair_429_strikes.clear()
            self._key_dead_until.clear()
            self._cb_failures.clear()
            self._cb_quarantine_until.clear()
            self._openrouter_open_until.clear()
            self._in_flight_keys.clear()
            self._rr_cursor = 0
            self._recent_events.clear()
            self._paid_spend_date = ""
            self._paid_spend_usd = 0.0

    def _current_utc_date(self, now: float | None = None) -> str:
        ts = self._clock() if now is None else now
        return time.strftime("%Y-%m-%d", time.gmtime(ts))

    def get_paid_daily_spend_usd(self) -> float:
        today = self._current_utc_date()
        with self._lock:
            if self._paid_spend_date != today:
                self._paid_spend_date = today
                self._paid_spend_usd = 0.0
            return round(self._paid_spend_usd, 6)

    def is_paid_daily_cap_reached(self) -> bool:
        cap = get_gemini_paid_daily_cap_usd()
        if cap <= 0.0:
            return False
        return self.get_paid_daily_spend_usd() >= cap

    def _record_paid_spend_usd(self, cost_usd: float, now: float) -> None:
        if cost_usd <= 0.0:
            return
        today = self._current_utc_date(now)
        with self._lock:
            if self._paid_spend_date != today:
                self._paid_spend_date = today
                self._paid_spend_usd = 0.0
            self._paid_spend_usd += float(cost_usd)

    def _push_event(
        self,
        *,
        event: str,
        model: str,
        key_index: int,
        kind: str = "",
        detail: str = "",
        elapsed_s: float = 0.0,
    ) -> None:
        entry = {
            "timestamp": round(self._clock(), 2),
            "event": event,
            "model": model,
            "key_index": key_index,
            "kind": kind,
            "detail": detail[:180],
            "elapsed_s": round(elapsed_s, 2),
        }
        with self._lock:
            self._recent_events.appendleft(entry)

    def _get_client(self, api_key: str, timeout_s: float) -> Any:
        eff_timeout = max(3.0, float(timeout_s))
        cache_key = (key_fingerprint(api_key), int(round(eff_timeout * 10)))
        with self._lock:
            client = self._clients.get(cache_key)
        if client is None:
            client = self._client_factory(api_key, eff_timeout)
            with self._lock:
                self._clients[cache_key] = client
        return client

    def _resolve_keys(self, keys: list[str] | None, extra_keys: str) -> list[str]:
        ctx = get_current_context()
        if ctx is not None and not ctx.can_use_server_keys:
            # Usuario Free (BYOK): ignora pool do servidor e headers do navegador;
            # usa exclusivamente as chaves salvas em estudos_api_keys.
            return [k.strip() for k in ctx.gemini_keys if k and k.strip()]
        if keys is not None:
            return [k.strip() for k in keys if k and k.strip()]
        srv = get_gemini_keys(extra_keys)
        if srv:
            return srv
        if ctx is not None and ctx.gemini_keys:
            return [k.strip() for k in ctx.gemini_keys if k and k.strip()]
        return []

    def _build_model_order(
        self,
        now: float,
        *,
        fast: bool = False,
        models_override: list[str] | None = None,
    ) -> list[str]:
        if models_override:
            base = [str(m).strip() for m in models_override if str(m).strip()]
        else:
            base = list(FAST_MODEL_CASCADE if fast else MODEL_CASCADE)
        with self._lock:
            active = [m for m in base if m not in self._model_disabled]
            if not active:
                active = base
            healthy = [m for m in active if self._model_open_until.get(m, 0.0) <= now]
            cooled = sorted(
                (m for m in active if self._model_open_until.get(m, 0.0) > now),
                key=lambda m: self._model_open_until.get(m, 0.0),
            )
        return healthy + cooled

    def _has_any_free_candidate(
        self, models: list[str], pool: list[str], now: float
    ) -> bool:
        """Retorna True se houver pelo menos 1 par (modelo, chave grátis) fora de cooldown 429/quarentena/auth."""
        if not models or not pool:
            return False
        with self._lock:
            for model in models:
                if model in self._model_disabled or self._model_open_until.get(model, 0.0) > now:
                    continue
                for idx, raw in enumerate(pool, start=1):
                    fp = key_fingerprint(raw)
                    if self._key_dead_until.get(fp, 0.0) > now:
                        continue
                    if self._pair_429_until.get((model, fp), 0.0) > now:
                        continue
                    if self._cb_quarantine_until.get((idx, model), 0.0) > now:
                        continue
                    return True
        return False

    def _trip_model(self, model: str, now: float, reason: str, *, disable: bool = False) -> None:
        with self._lock:
            if disable:
                self._model_disabled.add(model)
                self._model_open_until[model] = now + self._not_found_cooldown_s
            else:
                strikes = self._model_strikes.get(model, 0) + 1
                self._model_strikes[model] = strikes
                cooldown = min(
                    self._max_model_cooldown_s,
                    self._base_model_cooldown_s * (2 ** (strikes - 1)),
                )
                self._model_open_until[model] = now + cooldown
            self._model_reason[model] = reason[:220]
            st = self._model_stats.setdefault(model, {"ok": 0, "err": 0, "ttft_sum": 0.0})
            st["err"] += 1

    def _mark_key_rate_limited(self, model: str, kfp: str, now: float, detail: str = "") -> float:
        """Cooldown progressivo de 429: 1º erro RPM -> 60s; 2º+ consecutivo -> 15 min; cota zero/diária -> 30 min imediato."""
        d_low = str(detail or "").lower()
        is_hard_quota = any(
            tok in d_low
            for tok in ("limit: 0", "limit=0", "perday", "per_day", "requestsperday", "daily", "free_tier_requests")
        )
        with self._lock:
            strikes = self._pair_429_strikes.get((model, kfp), 0) + 1
            self._pair_429_strikes[(model, kfp)] = strikes
            if is_hard_quota:
                cooldown = max(1800.0, self._key_429_repeat_cooldown_s)
            else:
                cooldown = (
                    self._key_429_cooldown_s
                    if strikes == 1
                    else max(self._key_429_cooldown_s, self._key_429_repeat_cooldown_s)
                )
            until = now + cooldown
            self._key_429_until[kfp] = max(self._key_429_until.get(kfp, 0.0), until)
            self._pair_429_until[(model, kfp)] = until
            return cooldown

    def _mark_key_dead(self, kfp: str, now: float) -> None:
        with self._lock:
            self._key_dead_until[kfp] = now + self._auth_cooldown_s

    def _is_pair_quarantined(self, key_index: int, model: str, now: float) -> bool:
        with self._lock:
            until = self._cb_quarantine_until.get((key_index, model), 0.0)
            if until > now:
                return True
            if until > 0.0:
                self._cb_quarantine_until.pop((key_index, model), None)
                self._cb_failures.pop((key_index, model), None)
            return False

    def _record_pair_failure(self, key_index: int, model: str, now: float) -> bool:
        with self._lock:
            pair = (key_index, model)
            cnt = self._cb_failures.get(pair, 0) + 1
            self._cb_failures[pair] = cnt
            if cnt >= 2:
                self._cb_quarantine_until[pair] = now + self._circuit_quarantine_s
                return True
            return False

    def _record_success(
        self,
        model: str,
        key_index: int,
        ttft_s: float,
        total_s: float,
        attempts: list[AttemptLog],
        *,
        kfp: str | None = None,
    ) -> None:
        with self._lock:
            self._model_strikes.pop(model, None)
            self._model_open_until.pop(model, None)
            self._model_reason.pop(model, None)
            self._cb_failures.pop((key_index, model), None)
            self._cb_quarantine_until.pop((key_index, model), None)
            if kfp:
                self._pair_429_strikes.pop((model, kfp), None)
            st = self._model_stats.setdefault(model, {"ok": 0, "err": 0, "ttft_sum": 0.0})
            st["ok"] += 1
            st["ttft_sum"] += ttft_s
            if key_index > 0:
                self._rr_cursor = max(0, int(key_index))
            self._last_response_meta = {
                "model": model,
                "key_index": key_index,
                "ttft_s": round(ttft_s, 2),
                "total_s": round(total_s, 2),
                "failovers": max(0, len(attempts) - 1),
                "last_switch_reason": attempts[-2].detail if len(attempts) >= 2 else "",
                "timestamp": self._clock(),
            }
        self._push_event(
            event="ok",
            model=model,
            key_index=key_index,
            detail=f"failovers={max(0, len(attempts) - 1)}",
            elapsed_s=total_s,
        )
        if len(attempts) > 1:
            logger.info(
                "Gemini failover concluído: model=%s key=#%s total=%.2fs failovers=%d",
                model,
                key_index,
                total_s,
                len(attempts) - 1,
            )

    def _eligible_keys_for_model(
        self, model: str, keys: list[str], now: float
    ) -> list[tuple[int, str, str]]:
        """Ordena chaves em round-robin global: livres primeiro (sem cooldown 429 nem auth), depois por menor cooldown."""
        if not keys:
            return []
        with self._lock:
            start = self._rr_cursor % len(keys)
            indexed = list(enumerate(keys, start=1))
            rotated = indexed[start:] + indexed[:start]
            alive = [
                (idx, raw, key_fingerprint(raw))
                for idx, raw in rotated
                if self._key_dead_until.get(key_fingerprint(raw), 0.0) <= now
            ]
            # 1) Totalmente livres (nem globalmente nem no par modelo+chave)
            fully_free = sorted(
                (
                    t
                    for t in alive
                    if self._key_429_until.get(t[2], 0.0) <= now
                    and self._pair_429_until.get((model, t[2]), 0.0) <= now
                ),
                key=lambda t: self._in_flight_keys.get(t[2], 0),
            )
            # 2) Livres para este modelo específico (mesmo se 429 em outro modelo)
            model_free = sorted(
                (
                    t
                    for t in alive
                    if t not in fully_free and self._pair_429_until.get((model, t[2]), 0.0) <= now
                ),
                key=lambda t: self._in_flight_keys.get(t[2], 0),
            )
            # 3) Em cooldown neste modelo, ordenadas pelo menor tempo restante
            cooled = sorted(
                (t for t in alive if self._pair_429_until.get((model, t[2]), 0.0) > now),
                key=lambda t: self._pair_429_until.get((model, t[2]), 0.0),
            )
        return fully_free + model_free + cooled

    def is_gemini_healthy(self, keys: list[str] | None = None, extra_keys: str = "") -> bool:
        pool = self._resolve_keys(keys, extra_keys)
        if not pool:
            return False
        now = self._clock()
        with self._lock:
            return any(
                m not in self._model_disabled
                and self._model_open_until.get(m, 0.0) <= now
                and self._key_dead_until.get(key_fingerprint(k), 0.0) <= now
                and self._key_429_until.get(key_fingerprint(k), 0.0) <= now
                and self._cb_quarantine_until.get((idx, m), 0.0) <= now
                for m in MODEL_CASCADE
                for idx, k in enumerate(pool, start=1)
            )

    def is_openrouter_primary_healthy(self) -> bool:
        cfg = get_active_openrouter_config()
        if not cfg.get("api_key"):
            return False
        now = self._clock()
        batch_primary = TASK_PROFILES["batch_volume"]["openrouter_models"][0]
        with self._lock:
            return (
                self._openrouter_open_until.get(cfg["model"], 0.0) <= now
                and self._openrouter_open_until.get(batch_primary, 0.0) <= now
            )

    @staticmethod
    def _prepend_history_to_contents(
        contents: Any, history_messages: list[dict[str, str]] | None
    ) -> Any:
        if not history_messages:
            return contents
        lines = []
        for h in history_messages:
            if not isinstance(h, dict):
                continue
            role = str(h.get("role") or "").strip().lower()
            content = str(h.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                label = "Aluno" if role == "user" else "Tutor IA"
                lines.append(f"{label}: {content}")
        if not lines:
            return contents
        hist_block = "=== HISTÓRICO RECENTE DA CONVERSA ===\n" + "\n".join(lines)
        if isinstance(contents, str):
            return f"{hist_block}\n\n{contents}"
        if isinstance(contents, list):
            return [hist_block, *contents]
        return contents

    def generate(
        self,
        contents: Any,
        *,
        keys: list[str] | None = None,
        extra_keys: str = "",
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        timeout_s: float = 45.0,
        response_mime_type: str | None = None,
        response_schema: Any = None,
        fast: bool = False,
        gemini_budget_s: float | None = None,
        openrouter_max_tokens: int | None = None,
        use_openrouter: bool = True,
        prefer_openrouter: bool = False,
        reasoning_effort: str | None = None,
        task_profile: str | None = None,
        history_messages: list[dict[str, str]] | None = None,
        models_override: list[str] | None = None,
        gemini_models: list[str] | None = None,
        thinking_level: str | None = None,
        use_paid_gemini: bool = False,
        paid_service_tier: str = "flex",
        allow_flex_fallback_to_standard: bool = True,
        paid_flex_timeout_s: float = 14.0,
        paid_api_key: str | None = None,
        paid_gemini_models: list[str] | None = None,
        paid_thinking_level: str | None = None,
        enable_google_search: bool = False,
        skip_free_gemini: bool = False,
        **_ignored: Any,
    ) -> AIResponse:
        """Orquestrador multi-camada:
        - Padrão (prefer_openrouter=False): Gemini Grátis (cascata enxuta + teto de tempo + pulo 0ms se esgotado)
          -> Gemini Pago isolado (se use_paid_gemini=True, Flex com fallback rápido para Standard e teto diário USD)
          -> OpenRouter fallback.
        - Quando prefer_openrouter=True: tenta OpenRouter primeiro e cai para Gemini se falhar.
        """
        t_start = self._clock()
        contents, _c_b64 = _strip_residual_base64(contents)
        if system_instruction is not None:
            system_instruction, _s_b64 = _strip_residual_base64(system_instruction)
        else:
            _s_b64 = False
        _b64_stripped = bool(_c_b64 or _s_b64)
        if _b64_stripped:
            logger.warning("Trava central AIRouter: base64 residual removido antes do envio à IA.")
        cfg = get_active_openrouter_config()
        resolved_paid_key = (paid_api_key or "").strip() if paid_api_key is not None else get_active_gemini_paid_key()
        _req_ctx = get_current_context()
        if _req_ctx is not None and not _req_ctx.can_use_server_keys:
            if not _req_ctx.gemini_keys and not (use_openrouter and cfg.get("api_key")):
                raise AIRouterError(
                    "auth_error",
                    "Cadastre pelo menos uma chave da API do Gemini em Configurações para usar o plano grátis (ou assine o Pro).",
                )
        profile = TASK_PROFILES.get(str(task_profile or "").strip())
        if models_override is None:
            models_override = list(profile["openrouter_models"]) if profile else None
        if gemini_models is None and profile and profile.get("gemini_models"):
            gemini_models = list(profile["gemini_models"])
        if profile and reasoning_effort is None:
            reasoning_effort = profile.get("reasoning_effort")
        profile_thinking = (
            str(thinking_level).strip().upper()
            if thinking_level
            else (str(profile.get("thinking_level")) if (profile and profile.get("thinking_level")) else None)
        )
        if profile and "fast" in profile and not fast:
            fast = bool(profile["fast"])
        if profile and "temperature" in profile and temperature is None:
            temperature = float(profile["temperature"])

        if prefer_openrouter and use_openrouter and cfg["api_key"]:
            or_max_tokens = int(openrouter_max_tokens or 8192)
            or_error: AIRouterError | None = None
            try:
                resp_or = self._generate_openrouter(
                    contents,
                    cfg=cfg,
                    gemini_error=None,
                    t_start=t_start,
                    system=system_instruction,
                    max_tokens=or_max_tokens,
                    temperature=temperature,
                    json_mode=response_mime_type == "application/json",
                    fallback_used=False,
                    models_override=models_override,
                    reasoning_effort=reasoning_effort,
                    history_messages=history_messages,
                )
                if _b64_stripped:
                    resp_or.base64_stripped = True
                return resp_or
            except AIRouterError as exc:
                or_error = exc
            # Fallback para Gemini respeitando o modo fast solicitado (evita cair em flash-lite quando fast=False)
            try:
                resp = self._generate_gemini(
                    self._prepend_history_to_contents(contents, history_messages),
                    keys=keys,
                    extra_keys=extra_keys,
                    system_instruction=system_instruction,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    timeout_s=max(10.0, 15.0 if not fast else 12.0),
                    response_mime_type=response_mime_type,
                    response_schema=response_schema,
                    fast=fast,
                    gemini_budget_s=22.0 if not fast else 18.0,
                    thinking_level=profile_thinking,
                    gemini_models=gemini_models,
                )
            except AIRouterError as gem_exc:
                if or_error is not None:
                    gem_exc.attempts = list(or_error.attempts) + list(gem_exc.attempts)
                raise
            if or_error is not None:
                resp.attempts = list(or_error.attempts) + list(resp.attempts)
            resp.fallback_used = True
            resp.wall_s = max(0.0, self._clock() - t_start)
            if _b64_stripped:
                resp.base64_stripped = True
            return resp

        gemini_contents = self._prepend_history_to_contents(contents, history_messages)
        has_paid_fallback = bool(use_paid_gemini and resolved_paid_key)
        has_or_fallback = bool(use_openrouter and cfg.get("api_key"))
        accumulated_attempts: list[AttemptLog] = []
        last_gemini_err: AIRouterError | None = None
        daily_cap_hit = False

        # Fase 1: Pool Grátis Gemini (exceto quando explicitamente pulado ou quando Google Search Grounding pago foi pedido)
        run_free_phase = not skip_free_gemini and not (enable_google_search and has_paid_fallback)
        if run_free_phase:
            try:
                resp = self._generate_gemini(
                    gemini_contents,
                    keys=keys,
                    extra_keys=extra_keys,
                    system_instruction=system_instruction,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    timeout_s=timeout_s,
                    response_mime_type=response_mime_type,
                    response_schema=response_schema,
                    fast=fast,
                    gemini_budget_s=gemini_budget_s,
                    thinking_level=profile_thinking,
                    gemini_models=gemini_models,
                    skip_cooled_free_pool=(has_paid_fallback or has_or_fallback),
                )
                resp.wall_s = max(0.0, self._clock() - t_start)
                if _b64_stripped:
                    resp.base64_stripped = True
                return resp
            except AIRouterError as exc:
                last_gemini_err = exc
                accumulated_attempts.extend(exc.attempts)
                if exc.kind not in OPENROUTER_FALLBACK_KINDS:
                    raise

        # Fase 2: Chave Paga Isolada do Google AI Studio (Flex -> Standard, com teto diário de segurança)
        if has_paid_fallback:
            paid_models = (
                list(paid_gemini_models)
                if paid_gemini_models
                else (list(gemini_models) if gemini_models else list(CARD_GEMINI_CASCADE))
            )
            eff_paid_thinking = (
                str(paid_thinking_level).strip().upper()
                if paid_thinking_level
                else profile_thinking
            )
            try:
                resp_paid = self._generate_gemini_paid(
                    gemini_contents,
                    api_key=resolved_paid_key,
                    models=paid_models,
                    system_instruction=system_instruction,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    timeout_s=timeout_s,
                    flex_timeout_s=paid_flex_timeout_s,
                    response_mime_type=response_mime_type,
                    response_schema=response_schema,
                    thinking_level=eff_paid_thinking,
                    service_tier=paid_service_tier,
                    allow_flex_fallback_to_standard=allow_flex_fallback_to_standard,
                    enable_google_search=enable_google_search,
                    prior_attempts=accumulated_attempts,
                    t_start=t_start,
                    fallback_used=bool(run_free_phase and last_gemini_err is not None),
                )
                if _b64_stripped:
                    resp_paid.base64_stripped = True
                return resp_paid
            except AIRouterError as paid_exc:
                if paid_exc.kind == "billing_error" and "teto diário" in str(paid_exc).lower():
                    daily_cap_hit = True
                last_gemini_err = paid_exc
                accumulated_attempts = list(paid_exc.attempts)
                if paid_exc.kind == "client_error":
                    raise

        # Fase 3: OpenRouter fallback
        if not has_or_fallback:
            if last_gemini_err is not None:
                raise last_gemini_err
            raise AIRouterError(
                "auth_error",
                "Nenhuma chave Gemini ou OpenRouter disponível.",
                attempts=accumulated_attempts,
            )

        if last_gemini_err is None:
            last_gemini_err = AIRouterError(
                "model_outage",
                "Fase Gemini ignorada ou indisponível.",
                attempts=accumulated_attempts,
            )
        else:
            last_gemini_err.attempts = accumulated_attempts

        resp_fb = self._generate_openrouter(
            contents,
            cfg=cfg,
            gemini_error=last_gemini_err,
            t_start=t_start,
            system=system_instruction,
            max_tokens=int(openrouter_max_tokens or max_output_tokens or 8192),
            temperature=temperature,
            json_mode=response_mime_type == "application/json",
            fallback_used=True,
            models_override=models_override,
            reasoning_effort=reasoning_effort,
            history_messages=history_messages,
        )
        resp_fb.daily_cap_hit = daily_cap_hit
        if _b64_stripped:
            resp_fb.base64_stripped = True
        return resp_fb

    def _generate_gemini_paid(
        self,
        contents: Any,
        *,
        api_key: str,
        models: list[str],
        system_instruction: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        timeout_s: float,
        flex_timeout_s: float,
        response_mime_type: str | None,
        response_schema: Any,
        thinking_level: str | None,
        service_tier: str,
        allow_flex_fallback_to_standard: bool,
        enable_google_search: bool,
        prior_attempts: list[AttemptLog],
        t_start: float,
        fallback_used: bool,
    ) -> AIResponse:
        attempts = list(prior_attempts)
        if not api_key:
            raise AIRouterError("auth_error", "GEMINI_PAID_API_KEY não configurada.", attempts=attempts)

        cap_usd = get_gemini_paid_daily_cap_usd()
        spent_usd = self.get_paid_daily_spend_usd()
        if cap_usd > 0.0 and spent_usd >= cap_usd:
            msg = f"Teto diário da chave paga Google atingido (US$ {spent_usd:.4f} / US$ {cap_usd:.2f})."
            logger.warning(msg)
            attempts.append(
                AttemptLog(
                    model="gemini_paid:cap",
                    key_index=0,
                    status="skipped",
                    kind="billing_error",
                    detail=msg[:180],
                )
            )
            raise AIRouterError("billing_error", msg, attempts=attempts)

        req_tier = str(service_tier or "flex").strip().lower()
        if req_tier not in ("flex", "standard"):
            req_tier = "flex"
        # Google Search Grounding funciona melhor no Standard; se flex for pedido com search, permite fallback imediato
        tier_chain = (
            ["flex", "standard"]
            if (req_tier == "flex" and allow_flex_fallback_to_standard)
            else [req_tier]
        )

        last_err_msg = ""
        last_kind: ErrorKind = "model_outage"
        paid_phase_start = self._clock()

        for model_idx, model in enumerate(models):
            if (
                model_idx > 0
                and req_tier == "flex"
                and not allow_flex_fallback_to_standard
                and (self._clock() - paid_phase_start) >= max(20.0, flex_timeout_s * 0.85)
            ):
                break
            base_thinking = resolve_thinking_level(model, thinking_level)
            with self._lock:
                use_thinking = bool(base_thinking) and (model not in self._models_no_thinking)

            for tier in tier_chain:
                if tier == "flex" and model_idx > 0 and not allow_flex_fallback_to_standard:
                    elapsed_paid = max(0.0, self._clock() - paid_phase_start)
                    eff_timeout = max(20.0, flex_timeout_s - elapsed_paid)
                else:
                    eff_timeout = flex_timeout_s if tier == "flex" else max(timeout_s, 20.0)
                client = self._get_client(api_key, eff_timeout)
                kind: ErrorKind = "model_outage"
                safe_msg = ""

                for _retry_thinking in range(2):
                    t0 = self._clock()
                    try:
                        cfg = _build_genai_config(
                            thinking_level=base_thinking if use_thinking else None,
                            system_instruction=system_instruction,
                            temperature=temperature,
                            max_output_tokens=max_output_tokens,
                            response_mime_type=response_mime_type,
                            response_schema=response_schema,
                            model=model,
                            service_tier=tier,
                            enable_google_search=enable_google_search,
                        )
                        resp = client.models.generate_content(
                            model=model, contents=contents, config=cfg
                        )
                        text, finish_reason = _extract_response_text(resp)
                        now = self._clock()
                        elapsed = max(0.0, now - t0)
                        if not text.strip():
                            raise RuntimeError(f"empty_response (finish_reason={finish_reason})")
                        g_usage = _extract_gemini_usage(resp)
                        cost_usd = _estimate_gemini_cost_usd(
                            model,
                            g_usage["prompt_tokens"],
                            g_usage["cached_tokens"],
                            g_usage["completion_tokens"],
                            g_usage["reasoning_tokens"],
                            service_tier=tier,
                        )
                        self._record_paid_spend_usd(cost_usd, now)
                        grounding_sources = (
                            _extract_gemini_grounding_sources(resp) if enable_google_search else []
                        )
                        cost_src = "estimated_flex" if tier == "flex" else "estimated_standard"
                        attempts.append(
                            AttemptLog(
                                model=f"gemini_paid:{model}:{tier}",
                                key_index=0,
                                status="ok",
                                elapsed_s=elapsed,
                            )
                        )
                        self._push_event(
                            event="ok",
                            model=f"gemini_paid:{model}:{tier}",
                            key_index=0,
                            detail=f"cost=${cost_usd:.5f}",
                            elapsed_s=elapsed,
                        )
                        return AIResponse(
                            text=text,
                            model=model,
                            key_index=0,
                            ttft_s=elapsed,
                            total_s=elapsed,
                            finish_reason=finish_reason,
                            attempts=attempts,
                            provider="gemini_paid",
                            fallback_used=fallback_used,
                            wall_s=max(0.0, now - t_start),
                            prompt_tokens=g_usage["prompt_tokens"],
                            completion_tokens=g_usage["completion_tokens"],
                            cached_tokens=g_usage["cached_tokens"],
                            reasoning_tokens=g_usage["reasoning_tokens"],
                            cost_usd=round(cost_usd, 6),
                            cost_source=cost_src,
                            service_tier=tier,
                            grounding_sources=grounding_sources,
                            usage_ledger=[{
                                "stage": "fallback" if fallback_used else "primary",
                                "provider": "gemini_paid",
                                "model": model,
                                "service_tier": tier,
                                "key_index": 0,
                                "prompt_tokens": g_usage["prompt_tokens"],
                                "cached_tokens": g_usage["cached_tokens"],
                                "completion_tokens": g_usage["completion_tokens"],
                                "reasoning_tokens": g_usage["reasoning_tokens"],
                                "cost_usd": round(cost_usd, 6),
                                "cost_source": cost_src,
                                "elapsed_s": round(elapsed, 2),
                            }],
                        )
                    except Exception as exc:
                        elapsed = max(0.0, self._clock() - t0)
                        safe_msg = mask_secrets(str(exc), [api_key])
                        kind = classify_error(safe_msg)
                        last_err_msg = safe_msg
                        last_kind = kind
                        attempts.append(
                            AttemptLog(
                                model=f"gemini_paid:{model}:{tier}",
                                key_index=0,
                                status="error",
                                kind=kind,
                                detail=safe_msg[:180],
                                elapsed_s=elapsed,
                            )
                        )
                        self._push_event(
                            event="error",
                            model=f"gemini_paid:{model}:{tier}",
                            key_index=0,
                            kind=kind,
                            detail=safe_msg,
                            elapsed_s=elapsed,
                        )
                        if kind == "thinking_400" and use_thinking:
                            with self._lock:
                                self._models_no_thinking.add(model)
                            use_thinking = False
                            continue
                        break

                if kind in ("auth_error", "billing_error"):
                    logger.error("Gemini Pago %s em %s: %s", kind, model, safe_msg[:160])
                    raise AIRouterError(kind, f"Chave paga Google falhou ({kind}): {safe_msg}", attempts=attempts)
                if kind == "client_error":
                    # Se Flex ou service_tier não for suportado pelo endpoint/modelo, tenta Standard antes de abortar
                    if tier == "flex" and "standard" in tier_chain:
                        logger.warning("Gemini Pago Flex rejeitado em %s (%s); tentando Standard.", model, safe_msg[:120])
                        continue
                    raise AIRouterError("client_error", f"Requisição rejeitada pela API paga: {safe_msg}", attempts=attempts)
                if kind == "model_404":
                    break
                if tier == "flex" and "standard" in tier_chain:
                    logger.warning(
                        "Gemini Pago Flex indisponível/lento em %s (%s); subindo para Standard.",
                        model,
                        safe_msg[:120],
                    )
                    continue
                # Standard falhou neste modelo -> próximo modelo pago
                break

        raise AIRouterError(
            last_kind,
            f"Gemini Pago falhou em todos os modelos ({len(attempts)} tentativa(s)): {last_err_msg}",
            attempts=attempts,
        )

    def _generate_openrouter(
        self,
        contents: Any,
        *,
        cfg: dict[str, str],
        gemini_error: AIRouterError | None,
        t_start: float,
        system: str | None,
        max_tokens: int,
        temperature: float | None,
        json_mode: bool,
        fallback_used: bool = True,
        models_override: list[str] | None = None,
        reasoning_effort: str | None = None,
        history_messages: list[dict[str, str]] | None = None,
    ) -> AIResponse:
        prompt = _contents_to_text(contents)
        media_parts = _extract_openrouter_media(contents)
        attempts = list(gemini_error.attempts) if gemini_error is not None else []
        models: list[str] = []
        raw_models = models_override if models_override is not None else [cfg["model"], cfg["fallback_model"]]
        for m in raw_models:
            if m and m not in models:
                models.append(m)
        last_msg = ""
        last_kind: str = "model_outage"
        for model in models:  # no máximo 1 tentativa por modelo
            now = self._clock()
            with self._lock:
                open_until = self._openrouter_open_until.get(model, 0.0)
            if open_until > now:
                rem = int(round(open_until - now))
                last_msg = f"Modelo {model} em cooldown ({rem}s restantes)."
                attempts.append(
                    AttemptLog(model=f"openrouter:{model}", key_index=0, status="skipped", kind="model_outage", detail=last_msg)
                )
                continue
            t0 = self._clock()
            try:
                eff_or_reasoning = (
                    "medium"
                    if reasoning_effort == "low" and not model.lower().startswith("anthropic/claude-sonnet")
                    else reasoning_effort
                )
                call_kwargs: dict[str, Any] = {
                    "system": system,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "json_mode": json_mode,
                    "timeout_s": OPENROUTER_TIMEOUT_S,
                    "reasoning_effort": eff_or_reasoning,
                }
                if media_parts:
                    call_kwargs["media_parts"] = media_parts
                if history_messages:
                    call_kwargs["history_messages"] = history_messages
                call_res = _call_openrouter(
                    cfg["api_key"],
                    model,
                    prompt,
                    **call_kwargs,
                )
                if isinstance(call_res, tuple) and len(call_res) == 3:
                    text, used, usage_meta = call_res
                else:
                    text, used = call_res  # type: ignore[misc]
                    usage_meta = {}
            except Exception as exc:
                err_now = self._clock()
                elapsed = max(0.0, err_now - t0)
                last_msg = mask_secrets(str(exc), [cfg["api_key"]])
                kind = classify_error(last_msg)
                last_kind = kind
                if kind == "billing_error":
                    logger.error(
                        "ALERTA BILLING OpenRouter (HTTP 402 / sem créditos) em %s: %s. Abortando modelos OpenRouter sem cooldown.",
                        model,
                        last_msg[:180],
                    )
                elif kind in ("rate_limit", "model_outage"):
                    with self._lock:
                        self._openrouter_open_until[model] = err_now + self._openrouter_cooldown_s
                    logger.warning(
                        "OpenRouter %s em %s; cooldown %.0fs e desviando imediatamente.",
                        kind,
                        model,
                        self._openrouter_cooldown_s,
                    )
                attempts.append(
                    AttemptLog(model=f"openrouter:{model}", key_index=0, status="error", kind=kind, detail=last_msg[:180], elapsed_s=elapsed)
                )
                self._push_event(event="error", model=f"openrouter:{model}", key_index=0, kind=kind, detail=last_msg, elapsed_s=elapsed)
                if kind == "billing_error":
                    break
                continue
            now = self._clock()
            elapsed = max(0.0, now - t0)
            with self._lock:
                self._openrouter_open_until.pop(model, None)
            attempts.append(AttemptLog(model=f"openrouter:{used}", key_index=0, status="ok", elapsed_s=elapsed))
            self._push_event(event="ok", model=f"openrouter:{used}", key_index=0, detail="fallback" if fallback_used else "primary", elapsed_s=elapsed)
            return AIResponse(
                text=text,
                model=used,
                key_index=0,
                ttft_s=elapsed,
                total_s=elapsed,
                finish_reason=str(usage_meta.get("finish_reason") or ""),
                attempts=attempts,
                provider="openrouter",
                fallback_used=fallback_used,
                wall_s=max(0.0, now - t_start),
                prompt_tokens=int(usage_meta.get("prompt_tokens") or 0),
                completion_tokens=int(usage_meta.get("completion_tokens") or 0),
                cached_tokens=int(usage_meta.get("cached_tokens") or 0),
                reasoning_tokens=int(usage_meta.get("reasoning_tokens") or 0),
                cost_usd=float(usage_meta.get("cost_usd") or 0.0),
                cost_source=str(usage_meta.get("cost_source") or "estimated"),
                usage_ledger=[{
                    "stage": "fallback" if fallback_used else "primary",
                    "provider": "openrouter",
                    "model": used,
                    "key_index": 0,
                    "prompt_tokens": int(usage_meta.get("prompt_tokens") or 0),
                    "cached_tokens": int(usage_meta.get("cached_tokens") or 0),
                    "completion_tokens": int(usage_meta.get("completion_tokens") or 0),
                    "reasoning_tokens": int(usage_meta.get("reasoning_tokens") or 0),
                    "cost_usd": float(usage_meta.get("cost_usd") or 0.0),
                    "cost_source": str(usage_meta.get("cost_source") or "estimated"),
                    "elapsed_s": round(elapsed, 2),
                }],
            )
        err_prefix = f"Gemini falhou ({gemini_error}) e OpenRouter também falhou" if gemini_error is not None else "OpenRouter falhou"
        raise AIRouterError(
            "billing_error" if last_kind == "billing_error" else "model_outage",
            f"{err_prefix}: {last_msg}",
            attempts=attempts,
        )

    def _generate_gemini(
        self,
        contents: Any,
        *,
        keys: list[str] | None = None,
        extra_keys: str = "",
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        timeout_s: float = 45.0,
        response_mime_type: str | None = None,
        response_schema: Any = None,
        fast: bool = False,
        gemini_budget_s: float | None = None,
        thinking_level: str | None = None,
        gemini_models: list[str] | None = None,
        skip_cooled_free_pool: bool = False,
        max_outage_attempts_per_model: int | None = None,
    ) -> AIResponse:
        pool = self._resolve_keys(keys, extra_keys)
        if not pool:
            _sctx = get_current_context()
            if _sctx is not None and not _sctx.can_use_server_keys:
                raise AIRouterError(
                    "auth_error",
                    "Cadastre pelo menos uma chave da API do Gemini em Configurações para usar o plano grátis (ou assine o Pro).",
                )
            raise AIRouterError("auth_error", "Nenhuma chave Gemini configurada.")
        deadline = (self._clock() + gemini_budget_s) if gemini_budget_s else None

        now = self._clock()
        models = self._build_model_order(now, fast=fast, models_override=gemini_models)
        attempts: list[AttemptLog] = []

        # Pulo em 0 ms quando todo o pool grátis está em cooldown/quarentena e existe fallback (pago ou OpenRouter)
        if skip_cooled_free_pool and not self._has_any_free_candidate(models, pool, now):
            msg = "Pool grátis Gemini inteiramente em cooldown; pulando fase grátis em 0ms."
            logger.info(msg)
            attempts.append(
                AttemptLog(
                    model="gemini_free:pool",
                    key_index=0,
                    status="skipped",
                    kind="rate_limit",
                    detail=msg,
                )
            )
            raise AIRouterError("rate_limit", msg, attempts=attempts)

        if max_outage_attempts_per_model is not None:
            outage_cap = max(1, int(max_outage_attempts_per_model))
        else:
            # Se um modelo está fora (503/504/timeout) em uma chave, normalmente está fora nas demais:
            # 1 tentativa por modelo evita desperdiçar tempo nas outras chaves grátis antes de trocar de modelo.
            outage_cap = 1

        for model in models:
            now = self._clock()
            if skip_cooled_free_pool:
                with self._lock:
                    model_down = (model in self._model_disabled) or (self._model_open_until.get(model, 0.0) > now)
                if model_down:
                    attempts.append(
                        AttemptLog(
                            model=model,
                            key_index=0,
                            status="skipped",
                            kind="circuit_breaker",
                            detail=f"Modelo {model} já em cooldown; pulado em 0ms.",
                        )
                    )
                    continue
            candidates = self._eligible_keys_for_model(model, pool, now)
            if not candidates:
                raise AIRouterError(
                    "auth_error",
                    "Todas as chaves Gemini foram marcadas como inválidas/sem permissão.",
                    attempts=attempts,
                )

            base_thinking = resolve_thinking_level(model, thinking_level)
            tried_fps: set[str] = set()
            outage_attempts_this_model = 0

            for key_idx, raw_key, kfp in candidates:
                if kfp in tried_fps:
                    continue
                tried_fps.add(kfp)

                if self._is_pair_quarantined(key_idx, model, now):
                    attempts.append(
                        AttemptLog(
                            model=model,
                            key_index=key_idx,
                            status="skipped",
                            kind="circuit_breaker",
                            detail=f"Par (key=#{key_idx}, {model}) em quarentena.",
                        )
                    )
                    continue

                with self._lock:
                    pair_until = self._pair_429_until.get((model, kfp), 0.0)
                    has_free_left = any(
                        fp not in tried_fps and self._pair_429_until.get((model, fp), 0.0) <= now
                        for _, _, fp in candidates
                    )
                    use_thinking = bool(base_thinking) and (model not in self._models_no_thinking)
                if pair_until > now and (has_free_left or model != models[-1] or skip_cooled_free_pool):
                    continue

                attempt_timeout = timeout_s
                if deadline is not None:
                    remaining = deadline - self._clock()
                    if remaining < 2.0:
                        raise AIRouterError(
                            "model_outage",
                            f"Teto de {gemini_budget_s:.0f}s da fase Gemini esgotado.",
                            attempts=attempts,
                        )
                    if len(models) > 1:
                        b_val = float(gemini_budget_s or timeout_s)
                        if b_val >= 75.0:
                            per_attempt_cap = min(70.0, b_val * 0.78)
                        elif b_val >= 45.0:
                            per_attempt_cap = min(50.0, b_val * 0.78)
                        elif b_val >= 30.0:
                            per_attempt_cap = min(28.0, max(22.0, b_val * 0.78))
                        else:
                            per_attempt_cap = max(min(10.0, b_val), b_val * 0.45)
                    else:
                        per_attempt_cap = timeout_s
                    attempt_timeout = min(remaining, max(min(3.0, remaining), min(timeout_s, remaining, per_attempt_cap)))
                client = self._get_client(raw_key, attempt_timeout)
                kind: ErrorKind = "model_outage"
                safe_msg = ""

                with self._lock:
                    self._in_flight_keys[kfp] = self._in_flight_keys.get(kfp, 0) + 1
                    self._rr_cursor = max(0, int(key_idx))
                try:
                    for _retry_thinking in range(2):
                        t0 = self._clock()
                        try:
                            cfg = _build_genai_config(
                                thinking_level=base_thinking if use_thinking else None,
                                system_instruction=system_instruction,
                                temperature=temperature,
                                max_output_tokens=max_output_tokens,
                                response_mime_type=response_mime_type,
                                response_schema=response_schema,
                                model=model,
                            )
                            resp = client.models.generate_content(
                                model=model, contents=contents, config=cfg
                            )
                            text, finish_reason = _extract_response_text(resp)
                            elapsed = max(0.0, self._clock() - t0)
                            if not text.strip():
                                raise RuntimeError(f"empty_response (finish_reason={finish_reason})")
                            attempts.append(
                                AttemptLog(model=model, key_index=key_idx, status="ok", elapsed_s=elapsed)
                            )
                            self._record_success(model, key_idx, elapsed, elapsed, attempts, kfp=kfp)
                            g_usage = _extract_gemini_usage(resp)
                            return AIResponse(
                                text=text,
                                model=model,
                                key_index=key_idx,
                                ttft_s=elapsed,
                                total_s=elapsed,
                                finish_reason=finish_reason,
                                attempts=attempts,
                                prompt_tokens=g_usage["prompt_tokens"],
                                completion_tokens=g_usage["completion_tokens"],
                                cached_tokens=g_usage["cached_tokens"],
                                reasoning_tokens=g_usage["reasoning_tokens"],
                                cost_usd=0.0,
                                cost_source="free_tier",
                                usage_ledger=[{
                                    "stage": "primary",
                                    "provider": "gemini",
                                    "model": model,
                                    "key_index": key_idx,
                                    "prompt_tokens": g_usage["prompt_tokens"],
                                    "cached_tokens": g_usage["cached_tokens"],
                                    "completion_tokens": g_usage["completion_tokens"],
                                    "reasoning_tokens": g_usage["reasoning_tokens"],
                                    "cost_usd": 0.0,
                                    "cost_source": "free_tier",
                                    "elapsed_s": round(elapsed, 2),
                                }],
                            )
                        except Exception as exc:
                            elapsed = max(0.0, self._clock() - t0)
                            safe_msg = mask_secrets(str(exc), pool)
                            kind = classify_error(safe_msg)
                            attempts.append(
                                AttemptLog(
                                    model=model,
                                    key_index=key_idx,
                                    status="error",
                                    kind=kind,
                                    detail=safe_msg[:180],
                                    elapsed_s=elapsed,
                                )
                            )
                            self._push_event(
                                event="error",
                                model=model,
                                key_index=key_idx,
                                kind=kind,
                                detail=safe_msg,
                                elapsed_s=elapsed,
                            )
                            if kind == "thinking_400" and use_thinking:
                                with self._lock:
                                    self._models_no_thinking.add(model)
                                use_thinking = False
                                logger.warning("Modelo %s rejeitou thinking_config (400); memorizado e reenviado sem thinking.", model)
                                continue
                            break
                    else:
                        continue
                finally:
                    with self._lock:
                        cur_cnt = self._in_flight_keys.get(kfp, 0)
                        if cur_cnt <= 1:
                            self._in_flight_keys.pop(kfp, None)
                        else:
                            self._in_flight_keys[kfp] = cur_cnt - 1

                now = self._clock()
                if kind in ("client_error", "thinking_400"):
                    logger.error("Gemini client_error em %s key=#%s: %s", model, key_idx, safe_msg[:160])
                    raise AIRouterError("client_error", f"Requisição rejeitada pela API: {safe_msg}", attempts=attempts)
                if kind == "model_404":
                    logger.warning("Gemini model_404 em %s; desativando modelo na sessão.", model)
                    self._trip_model(model, now, safe_msg, disable=True)
                    break
                if kind == "model_outage":
                    outage_attempts_this_model += 1
                    quarantined = self._record_pair_failure(key_idx, model, now)
                    if quarantined:
                        logger.warning(
                            "Circuit breaker: (key=#%s, %s) em quarentena por %.0fs.",
                            key_idx,
                            model,
                            self._circuit_quarantine_s,
                        )
                    has_more_healthy_keys = any(
                        fp not in tried_fps and not self._is_pair_quarantined(k_i, model, now)
                        for k_i, _, fp in candidates
                    )
                    if outage_attempts_this_model < outage_cap and has_more_healthy_keys:
                        logger.warning(
                            "Gemini indisponível (%s) em %s key=#%s; tentando mais 1 chave saudável (%d/%d).",
                            safe_msg[:100],
                            model,
                            key_idx,
                            outage_attempts_this_model,
                            outage_cap,
                        )
                        continue
                    logger.warning("Gemini indisponível (%s) em %s; pulando imediatamente para próximo modelo.", safe_msg[:100], model)
                    self._trip_model(model, now, safe_msg)
                    break
                if kind == "auth_error":
                    logger.warning("Chave Gemini #%s inválida/sem permissão (%s); rotacionando.", key_idx, safe_msg[:100])
                    self._mark_key_dead(kfp, now)
                    continue
                if kind == "rate_limit":
                    quarantined = self._record_pair_failure(key_idx, model, now)
                    if quarantined:
                        logger.warning(
                            "Circuit breaker 429: (key=#%s, %s) em quarentena por %.0fs.",
                            key_idx,
                            model,
                            self._circuit_quarantine_s,
                        )
                    cd_s = self._mark_key_rate_limited(model, kfp, now, detail=safe_msg)
                    logger.warning("Rate limit 429 em %s key=#%s; cooldown %.0fs e rotacionando chave.", model, key_idx, cd_s)
                    continue

        last = attempts[-1].detail if attempts else "Sem detalhes."
        last_kind = attempts[-1].kind if attempts else "model_outage"
        raise AIRouterError(
            last_kind,
            f"Todos os modelos falharam ({len(attempts)} tentativa(s)). Último erro: {last}",
            attempts=attempts,
        )

    @staticmethod
    def _build_json_repair_contents(
        original_contents: Any,
        err_reason: str,
        previous_text: str,
    ) -> Any:
        repair_block = (
            "A saída anterior falhou na validação JSON/schema.\n"
            f"Erro detectado: {err_reason}.\n"
            "Reescreva usando fielmente o pedido/material original abaixo (sem inventar dados) e retorne APENAS um JSON completo e válido.\n\n"
            f"Saída anterior (com erro):\n{previous_text[:6000]}"
        )
        if isinstance(original_contents, str):
            return (
                "=== PEDIDO E MATERIAL ORIGINAL ===\n"
                f"{original_contents[:18000]}\n\n"
                f"=== CORREÇÃO SOLICITADA ===\n{repair_block}"
            )
        if isinstance(original_contents, list):
            return [*original_contents, f"\n=== CORREÇÃO SOLICITADA ===\n{repair_block}"]
        if isinstance(original_contents, tuple):
            return [*original_contents, f"\n=== CORREÇÃO SOLICITADA ===\n{repair_block}"]
        return repair_block

    def _try_parse_and_validate(
        self,
        text: str,
        validator: Callable[[Any], tuple[bool, str]] | None,
        *,
        resp: AIResponse | None = None,
        reject_truncated: bool = False,
    ) -> tuple[bool, Any, str]:
        if reject_truncated and resp is not None and is_response_truncated(resp):
            fr = str(getattr(resp, "finish_reason", "") or "truncated")
            return False, None, f"Resposta truncada (finish_reason={fr})."
        try:
            parsed = repair_and_parse_json(text)
        except ValueError as exc:
            return False, None, str(exc)
        if validator is None:
            return True, parsed, ""
        ok, err_reason = validator(parsed)
        return ok, parsed, err_reason

    def generate_json(
        self,
        contents: Any,
        *,
        validator: Callable[[Any], tuple[bool, str]] | None = None,
        response_schema: Any = None,
        retry_on_invalid: bool = True,
        reject_truncated: bool = False,
        **kwargs: Any,
    ) -> tuple[Any, AIResponse]:
        kwargs["response_mime_type"] = "application/json"
        if response_schema is not None:
            kwargs["response_schema"] = response_schema

        t_start = self._clock()
        resp = self.generate(contents, **kwargs)
        ok, parsed, err_reason = self._try_parse_and_validate(
            resp.text, validator, resp=resp, reject_truncated=reject_truncated
        )
        if ok:
            return parsed, resp

        attempts = list(resp.attempts)
        attempts.append(
            AttemptLog(
                model=resp.model,
                key_index=resp.key_index,
                status="error",
                kind="model_outage",
                detail=f"schema: {err_reason[:150]}",
            )
        )
        logger.warning(
            "Saída estruturada inválida em %s (%s): %s; iniciando fallback.",
            resp.provider,
            resp.model,
            err_reason[:160],
        )

        cfg = get_active_openrouter_config()
        use_openrouter = bool(kwargs.get("use_openrouter", True))

        _gj_profile_name = str(kwargs.get("task_profile") or "").strip()
        _gj_profile = TASK_PROFILES.get(_gj_profile_name)
        _gj_models_override = kwargs.get("models_override") or (list(_gj_profile["openrouter_models"]) if _gj_profile else None)
        _gj_effort = kwargs.get("reasoning_effort") or (_gj_profile.get("reasoning_effort") if _gj_profile else None)
        _gj_thinking = (
            str(kwargs.get("thinking_level")).strip().upper()
            if kwargs.get("thinking_level")
            else (str(_gj_profile.get("thinking_level")) if (_gj_profile and _gj_profile.get("thinking_level")) else None)
        )
        _gj_gemini_models = kwargs.get("gemini_models") or (
            list(_gj_profile["gemini_models"]) if (_gj_profile and _gj_profile.get("gemini_models")) else None
        )
        _gj_history = kwargs.get("history_messages")
        fallback_or_max_tokens = int(
            kwargs.get("openrouter_max_tokens") or kwargs.get("max_output_tokens") or 8192
        )

        if resp.provider == "openrouter":
            repair_or_contents = (
                self._build_json_repair_contents(contents, err_reason, resp.text)
                if retry_on_invalid
                else contents
            )
            # 1) Tenta os modelos restantes do perfil/fallback sem repetir nenhum já tentado
            tried_or_models: set[str] = {resp.model}
            for att in attempts:
                if att.model.startswith("openrouter:"):
                    tried_or_models.add(att.model.removeprefix("openrouter:"))
            candidate_or_models = (
                list(_gj_models_override)
                if _gj_models_override
                else [cfg.get("model", ""), cfg.get("fallback_model", "")]
            )
            remaining_or_models: list[str] = []
            for m in candidate_or_models:
                if m and m not in tried_or_models and m not in remaining_or_models:
                    remaining_or_models.append(m)

            if remaining_or_models and cfg.get("api_key"):
                try:
                    resp_fb = self._generate_openrouter(
                        repair_or_contents,
                        cfg=cfg,
                        gemini_error=None,
                        t_start=t_start,
                        system=kwargs.get("system_instruction"),
                        max_tokens=fallback_or_max_tokens,
                        temperature=kwargs.get("temperature"),
                        json_mode=True,
                        fallback_used=True,
                        models_override=remaining_or_models,
                        reasoning_effort=_gj_effort,
                        history_messages=_gj_history,
                    )
                    ok_fb, parsed_fb, err_fb = self._try_parse_and_validate(
                        resp_fb.text, validator, resp=resp_fb, reject_truncated=reject_truncated
                    )
                    if ok_fb:
                        resp_fb.attempts = attempts + list(resp_fb.attempts)
                        resp_fb.usage_ledger = merge_usage_ledgers(resp.usage_ledger, resp_fb.usage_ledger)
                        return parsed_fb, resp_fb
                    attempts.extend(resp_fb.attempts)
                    err_reason = err_fb
                except AIRouterError as exc:
                    attempts.extend(exc.attempts)

            # 2) Fallback para Gemini saudável respeitando o modo fast solicitado
            eff_fast = bool(kwargs.get("fast", False))
            try:
                resp_gem = self._generate_gemini(
                    self._prepend_history_to_contents(repair_or_contents, _gj_history),
                    keys=kwargs.get("keys"),
                    extra_keys=kwargs.get("extra_keys", ""),
                    system_instruction=kwargs.get("system_instruction"),
                    temperature=kwargs.get("temperature"),
                    max_output_tokens=kwargs.get("max_output_tokens"),
                    timeout_s=max(10.0, 15.0),
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    fast=eff_fast,
                    gemini_budget_s=22.0,
                    thinking_level=_gj_thinking,
                    gemini_models=_gj_gemini_models,
                )
                ok_g, parsed_g, err_g = self._try_parse_and_validate(
                    resp_gem.text, validator, resp=resp_gem, reject_truncated=reject_truncated
                )
                if ok_g:
                    resp_gem.attempts = attempts + list(resp_gem.attempts)
                    resp_gem.usage_ledger = merge_usage_ledgers(resp.usage_ledger, resp_gem.usage_ledger)
                    resp_gem.fallback_used = True
                    resp_gem.wall_s = max(0.0, self._clock() - t_start)
                    return parsed_g, resp_gem
                attempts.extend(resp_gem.attempts)
                err_reason = err_g
            except AIRouterError as exc:
                attempts.extend(exc.attempts)

        else:
            # Gemini (grátis ou pago) retornou JSON inválido: tenta 1 reparo com o material original e, se persistir, cai para OpenRouter
            if retry_on_invalid:
                repair_contents = self._build_json_repair_contents(contents, err_reason, resp.text)
                gemini_kwargs = dict(kwargs)
                gemini_kwargs["use_openrouter"] = False
                gemini_kwargs["prefer_openrouter"] = False
                if resp.provider == "gemini_paid":
                    gemini_kwargs["skip_free_gemini"] = True
                try:
                    resp2 = self.generate(repair_contents, **gemini_kwargs)
                    ok2, parsed2, err2 = self._try_parse_and_validate(
                        resp2.text, validator, resp=resp2, reject_truncated=reject_truncated
                    )
                    if ok2:
                        resp2.attempts = attempts + list(resp2.attempts)
                        resp2.usage_ledger = merge_usage_ledgers(resp.usage_ledger, resp2.usage_ledger)
                        return parsed2, resp2
                    attempts.extend(resp2.attempts)
                    err_reason = err2
                except AIRouterError as exc:
                    attempts.extend(exc.attempts)

            if use_openrouter and cfg.get("api_key"):
                or_had_billing_error = any(
                    att.model.startswith("openrouter:") and att.kind == "billing_error"
                    for att in attempts
                )
                tried_or_models_g: set[str] = {
                    att.model.removeprefix("openrouter:")
                    for att in attempts
                    if att.model.startswith("openrouter:")
                }
                cand_or_g = (
                    list(_gj_models_override)
                    if _gj_models_override
                    else [cfg.get("model", ""), cfg.get("fallback_model", "")]
                )
                rem_or_g: list[str] = []
                for m in cand_or_g:
                    if m and m not in tried_or_models_g and m not in rem_or_g:
                        rem_or_g.append(m)
                if not or_had_billing_error and rem_or_g:
                    try:
                        resp_or = self._generate_openrouter(
                            contents,
                            cfg=cfg,
                            gemini_error=None,
                            t_start=t_start,
                            system=kwargs.get("system_instruction"),
                            max_tokens=fallback_or_max_tokens,
                            temperature=kwargs.get("temperature"),
                            json_mode=True,
                            fallback_used=True,
                            models_override=rem_or_g,
                            reasoning_effort=_gj_effort,
                            history_messages=_gj_history,
                        )
                        ok_or, parsed_or, err_or = self._try_parse_and_validate(
                            resp_or.text, validator, resp=resp_or, reject_truncated=reject_truncated
                        )
                        if ok_or:
                            resp_or.attempts = attempts + list(resp_or.attempts)
                            resp_or.usage_ledger = merge_usage_ledgers(resp.usage_ledger, resp_or.usage_ledger)
                            return parsed_or, resp_or
                        attempts.extend(resp_or.attempts)
                        err_reason = err_or
                    except AIRouterError as exc:
                        attempts.extend(exc.attempts)

        raise AIRouterError(
            "model_outage",
            f"Saída estruturada inválida após fallback ({resp.model}): {err_reason}",
            attempts=attempts,
            partial_text=resp.text,
        )

    def generate_stream(
        self,
        contents: Any,
        *,
        keys: list[str] | None = None,
        extra_keys: str = "",
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        timeout_s: float = 45.0,
        **_ignored: Any,
    ) -> Iterator[str]:
        pool = self._resolve_keys(keys, extra_keys)
        if not pool:
            raise AIRouterError("auth_error", "Nenhuma chave Gemini configurada.")

        now = self._clock()
        models = self._build_model_order(now)
        attempts: list[AttemptLog] = []

        for model in models:
            now = self._clock()
            candidates = self._eligible_keys_for_model(model, pool, now)
            if not candidates:
                raise AIRouterError(
                    "auth_error",
                    "Todas as chaves Gemini foram marcadas como inválidas/sem permissão.",
                    attempts=attempts,
                )

            base_thinking = resolve_thinking_level(model)
            tried_fps: set[str] = set()

            for key_idx, raw_key, kfp in candidates:
                if kfp in tried_fps:
                    continue
                tried_fps.add(kfp)

                with self._lock:
                    pair_until = self._pair_429_until.get((model, kfp), 0.0)
                    has_free_left = any(
                        fp not in tried_fps and self._pair_429_until.get((model, fp), 0.0) <= now
                        for _, _, fp in candidates
                    )
                    use_thinking = model not in self._models_no_thinking
                if pair_until > now and (has_free_left or model != models[-1]):
                    continue

                client = self._get_client(raw_key, timeout_s)
                kind: ErrorKind = "model_outage"
                safe_msg = ""

                for _retry_thinking in range(2):
                    t0 = self._clock()
                    emitted: list[str] = []
                    ttft = 0.0
                    try:
                        cfg = _build_genai_config(
                            thinking_level=base_thinking if use_thinking else None,
                            system_instruction=system_instruction,
                            temperature=temperature,
                            max_output_tokens=max_output_tokens,
                            response_mime_type=None,
                            response_schema=None,
                            model=model,
                        )
                        stream = client.models.generate_content_stream(
                            model=model, contents=contents, config=cfg
                        )
                        for chunk in stream:
                            piece, _ = _extract_response_text(chunk)
                            if piece:
                                if not emitted:
                                    ttft = max(0.0, self._clock() - t0)
                                emitted.append(piece)
                                yield piece

                        if not emitted:
                            raise RuntimeError("empty_response (stream sem texto)")

                        total = max(0.0, self._clock() - t0)
                        attempts.append(
                            AttemptLog(model=model, key_index=key_idx, status="ok", elapsed_s=total)
                        )
                        self._record_success(model, key_idx, ttft, total, attempts, kfp=kfp)
                        return
                    except Exception as exc:
                        elapsed = max(0.0, self._clock() - t0)
                        safe_msg = mask_secrets(str(exc), pool)
                        kind = classify_error(safe_msg)
                        attempts.append(
                            AttemptLog(
                                model=model,
                                key_index=key_idx,
                                status="error",
                                kind=kind,
                                detail=safe_msg[:180],
                                elapsed_s=elapsed,
                            )
                        )
                        self._push_event(
                            event="error",
                            model=model,
                            key_index=key_idx,
                            kind=kind,
                            detail=safe_msg,
                            elapsed_s=elapsed,
                        )
                        if emitted:
                            if kind == "model_outage":
                                self._trip_model(model, self._clock(), safe_msg)
                            raise AIRouterError(
                                kind,
                                f"Stream interrompido em {model}: {safe_msg}",
                                attempts=attempts,
                                partial_text="".join(emitted),
                            ) from exc
                        if kind == "thinking_400" and use_thinking:
                            with self._lock:
                                self._models_no_thinking.add(model)
                            use_thinking = False
                            continue
                        break
                else:
                    continue

                now = self._clock()
                if kind in ("client_error", "thinking_400"):
                    raise AIRouterError("client_error", f"Requisição rejeitada pela API: {safe_msg}", attempts=attempts)
                if kind == "model_404":
                    self._trip_model(model, now, safe_msg, disable=True)
                    break
                if kind == "model_outage":
                    self._trip_model(model, now, safe_msg)
                    break
                if kind == "auth_error":
                    self._mark_key_dead(kfp, now)
                    continue
                if kind == "rate_limit":
                    self._mark_key_rate_limited(model, kfp, now, detail=safe_msg)
                    continue

        last = attempts[-1].detail if attempts else "Sem detalhes."
        last_kind = attempts[-1].kind if attempts else "model_outage"
        raise AIRouterError(
            last_kind,
            f"Todos os modelos falharam no stream ({len(attempts)} tentativa(s)). Último erro: {last}",
            attempts=attempts,
        )

    def get_health_snapshot(self, keys: list[str] | None = None) -> dict[str, Any]:
        now = self._clock()
        pool = keys if keys is not None else self._resolve_keys(None, "")
        paid_configured = bool(get_active_gemini_paid_key())
        paid_spend = self.get_paid_daily_spend_usd()
        paid_cap = get_gemini_paid_daily_cap_usd()
        with self._lock:
            models_info = []
            for m in MODEL_CASCADE:
                until = self._model_open_until.get(m, 0.0)
                rem = max(0, int(round(until - now)))
                if m in self._model_disabled:
                    state = "disabled"
                elif rem > 0:
                    state = "open"
                else:
                    state = "healthy"
                st = self._model_stats.get(m, {"ok": 0, "err": 0, "ttft_sum": 0.0})
                avg_ttft = round(st["ttft_sum"] / st["ok"], 2) if st["ok"] else None
                models_info.append(
                    {
                        "model": m,
                        "state": state,
                        "cooldown_remaining_s": rem,
                        "ok": st["ok"],
                        "err": st["err"],
                        "avg_ttft_s": avg_ttft,
                        "thinking_supported": m not in self._models_no_thinking,
                        "reason": self._model_reason.get(m, ""),
                    }
                )
            keys_info = []
            for idx, raw in enumerate(pool, start=1):
                fp = key_fingerprint(raw)
                dead_rem = max(0, int(round(self._key_dead_until.get(fp, 0.0) - now)))
                rl_rem = max(0, int(round(self._key_429_until.get(fp, 0.0) - now)))
                if dead_rem > 0:
                    kstate = "invalid"
                    rem_s = dead_rem
                elif rl_rem > 0:
                    kstate = "cooldown"
                    rem_s = rl_rem
                else:
                    kstate = "active"
                    rem_s = 0
                keys_info.append(
                    {
                        "key_index": idx,
                        "fingerprint": fp,
                        "state": kstate,
                        "cooldown_remaining_s": rem_s,
                    }
                )
            last_meta = dict(self._last_response_meta)
            events = list(self._recent_events)
        return {
            "cascade": list(MODEL_CASCADE),
            "models": models_info,
            "keys": keys_info,
            "last_call": last_meta,
            "recent_events": events,
            "paid_gemini": {
                "configured": paid_configured,
                "daily_spend_usd": paid_spend,
                "daily_cap_usd": paid_cap,
                "cap_reached": bool(paid_cap > 0.0 and paid_spend >= paid_cap),
            },
        }


router = AIRouter()


def reset_gemini_circuit_breaker(target: AIRouter | None = None) -> None:
    """Limpa o estado do circuit breaker em memória para isolamento limpo em testes."""
    inst = target if target is not None else router
    inst.reset_health()
