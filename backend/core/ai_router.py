"""Roteador Gemini orientado a MODELO com orquestração thread-safe de 4 chaves e parser resiliente."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import hashlib
import json
import logging
import re
import threading
import time
from typing import Any, Callable, Iterator, Literal

from backend.core.config import get_gemini_keys, get_secret

logger = logging.getLogger("estudos.ai_router")

TIER_LITE = "lite"
TIER_FLASH = "flash"
TIER_PRO = "pro"

DEFAULT_MODEL = "gemini-4-hydrogen"
MODEL_CASCADE: list[str] = [
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
]
AVAILABLE_MODELS: list[str] = list(MODEL_CASCADE)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODEL = "anthropic/claude-sonnet-5.5"
DEFAULT_OPENROUTER_FALLBACK_MODEL = "openrouter/auto"
OPENROUTER_FALLBACK_KINDS = ("model_outage", "rate_limit", "auth_error", "model_404")
OPENROUTER_TIMEOUT_S = 60.0

ErrorKind = Literal[
    "thinking_400",
    "model_404",
    "auth_error",
    "rate_limit",
    "model_outage",
    "client_error",
]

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


def key_fingerprint(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:8]


def mask_secrets(text: str, keys: list[str]) -> str:
    masked = str(text)
    for k in keys:
        if k and len(k) >= 6 and k in masked:
            masked = masked.replace(k, f"***{k[-3:]}")
    return masked


def classify_error(msg: str) -> ErrorKind:
    text = str(msg)
    low = text.lower()

    if ("400" in text or "invalid_argument" in low) and any(
        tok in low for tok in ("thinking", "thinking_level", "thinking_budget")
    ):
        return "thinking_400"

    if any(
        tok in low
        for tok in ("404", "not_found", "is not found", "no longer available", "does not exist")
    ):
        return "model_404"

    if any(
        tok in low
        for tok in (
            "401",
            "403",
            "api_key_invalid",
            "api key not valid",
            "invalid api key",
            "permission_denied",
            "unauthenticated",
        )
    ):
        return "auth_error"

    if any(
        tok in low
        for tok in (
            "429",
            "resource_exhausted",
            "resourceexhausted",
            "quota",
            "rate limit",
            "too many requests",
        )
    ):
        return "rate_limit"

    if any(
        tok in low
        for tok in (
            "500",
            "502",
            "503",
            "504",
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
    ):
        return "model_outage"

    if "400" in text or "invalid_argument" in low:
        return "client_error"

    return "model_outage"


def resolve_thinking_level(model: str) -> str:
    """Nível de raciocínio fixo por modelo da cascata (sem dependência de seleção manual)."""
    low = str(model).lower()
    if any(tok in low for tok in ("lite", "3.5", "3.6")):
        return "MINIMAL"
    return "LOW"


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


def _default_client_factory(api_key: str, timeout_s: float) -> Any:
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=int(max(10.0, timeout_s) * 1000)),
    )


def _build_genai_config(
    *,
    thinking_level: str | None,
    system_instruction: str | None,
    temperature: float | None,
    max_output_tokens: int | None,
    response_mime_type: str | None,
    response_schema: Any,
) -> Any:
    try:
        from google.genai import types
    except Exception:
        cfg: dict[str, Any] = {}
        if thinking_level:
            cfg["thinking_level"] = thinking_level
        if system_instruction:
            cfg["system_instruction"] = system_instruction
        if temperature is not None:
            cfg["temperature"] = temperature
        if max_output_tokens is not None:
            cfg["max_output_tokens"] = max_output_tokens
        if response_mime_type:
            cfg["response_mime_type"] = response_mime_type
        if response_schema is not None:
            cfg["response_schema"] = response_schema
        return cfg

    kwargs: dict[str, Any] = {}
    if thinking_level:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    if temperature is not None:
        kwargs["temperature"] = temperature
    if max_output_tokens is not None:
        kwargs["max_output_tokens"] = max_output_tokens
    if response_mime_type:
        kwargs["response_mime_type"] = response_mime_type
    if response_schema is not None:
        kwargs["response_schema"] = response_schema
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
) -> tuple[str, str]:
    """Uma única chamada HTTP (zero retry). Retorna (texto, modelo_efetivo)."""
    import httpx

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload: dict[str, Any] = {"model": model, "messages": messages, "max_tokens": int(max_tokens)}
    if temperature is not None:
        payload["temperature"] = temperature
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    resp = httpx.post(
        OPENROUTER_URL,
        json=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        timeout=timeout_s,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"OpenRouter HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    text = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
    if not str(text).strip():
        raise RuntimeError("OpenRouter resposta vazia")
    return str(text), str(data.get("model") or model)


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
        auth_cooldown_s: float = 3600.0,
        not_found_cooldown_s: float = 86400.0,
    ) -> None:
        self._client_factory = client_factory or _default_client_factory
        self._clock = clock or time.time
        self._base_model_cooldown_s = base_model_cooldown_s
        self._max_model_cooldown_s = max_model_cooldown_s
        self._key_429_cooldown_s = key_429_cooldown_s
        self._auth_cooldown_s = auth_cooldown_s
        self._not_found_cooldown_s = not_found_cooldown_s

        self._lock = threading.Lock()
        self._clients: dict[tuple[str, int], Any] = {}
        self._model_open_until: dict[str, float] = {}
        self._model_strikes: dict[str, int] = {}
        self._model_reason: dict[str, str] = {}
        self._model_disabled: set[str] = set()
        self._models_no_thinking: set[str] = set()
        self._key_429_until: dict[str, float] = {}
        self._pair_429_until: dict[tuple[str, str], float] = {}
        self._key_dead_until: dict[str, float] = {}
        self._model_stats: dict[str, dict[str, Any]] = {}
        self._last_response_meta: dict[str, Any] = {}
        self._recent_events: deque[dict[str, Any]] = deque(maxlen=40)

    def reset_health(self) -> None:
        with self._lock:
            self._model_open_until.clear()
            self._model_strikes.clear()
            self._model_reason.clear()
            self._model_disabled.clear()
            self._key_429_until.clear()
            self._pair_429_until.clear()
            self._key_dead_until.clear()
            self._recent_events.clear()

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
        cache_key = (key_fingerprint(api_key), int(max(10.0, timeout_s)))
        with self._lock:
            client = self._clients.get(cache_key)
        if client is None:
            client = self._client_factory(api_key, timeout_s)
            with self._lock:
                self._clients[cache_key] = client
        return client

    def _resolve_keys(self, keys: list[str] | None, extra_keys: str) -> list[str]:
        if keys is not None:
            return [k.strip() for k in keys if k and k.strip()]
        return get_gemini_keys(extra_keys)

    def _build_model_order(self, now: float) -> list[str]:
        base = list(MODEL_CASCADE)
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

    def _mark_key_rate_limited(self, model: str, kfp: str, now: float) -> None:
        with self._lock:
            until = now + self._key_429_cooldown_s
            self._key_429_until[kfp] = max(self._key_429_until.get(kfp, 0.0), until)
            self._pair_429_until[(model, kfp)] = until

    def _mark_key_dead(self, kfp: str, now: float) -> None:
        with self._lock:
            self._key_dead_until[kfp] = now + self._auth_cooldown_s

    def _record_success(
        self, model: str, key_index: int, ttft_s: float, total_s: float, attempts: list[AttemptLog]
    ) -> None:
        with self._lock:
            self._model_strikes.pop(model, None)
            self._model_open_until.pop(model, None)
            self._model_reason.pop(model, None)
            st = self._model_stats.setdefault(model, {"ok": 0, "err": 0, "ttft_sum": 0.0})
            st["ok"] += 1
            st["ttft_sum"] += ttft_s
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
        """Ordena chaves livres primeiro (sem cooldown 429 nem auth), depois por menor cooldown."""
        with self._lock:
            alive = [
                (idx, raw, key_fingerprint(raw))
                for idx, raw in enumerate(keys, start=1)
                if self._key_dead_until.get(key_fingerprint(raw), 0.0) <= now
            ]
            # 1) Totalmente livres (nem globalmente nem no par modelo+chave)
            fully_free = [
                t
                for t in alive
                if self._key_429_until.get(t[2], 0.0) <= now
                and self._pair_429_until.get((model, t[2]), 0.0) <= now
            ]
            # 2) Livres para este modelo específico (mesmo se 429 em outro modelo)
            model_free = [
                t
                for t in alive
                if t not in fully_free and self._pair_429_until.get((model, t[2]), 0.0) <= now
            ]
            # 3) Em cooldown neste modelo, ordenadas pelo menor tempo restante
            cooled = sorted(
                (t for t in alive if self._pair_429_until.get((model, t[2]), 0.0) > now),
                key=lambda t: self._pair_429_until.get((model, t[2]), 0.0),
            )
        return fully_free + model_free + cooled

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
        **_ignored: Any,
    ) -> AIResponse:
        """Gemini (cascata) e, se falhar por indisponibilidade/quota/auth, fallback único no OpenRouter.
        Quando prefer_openrouter=True e OPENROUTER_API_KEY estiver configurada, tenta OpenRouter primeiro
        e só cai para Gemini (modo rápido) se o OpenRouter falhar.
        """
        t_start = self._clock()
        cfg = get_openrouter_config()
        if prefer_openrouter and use_openrouter and cfg["api_key"]:
            or_max_tokens = int(openrouter_max_tokens or 8192)
            or_error: AIRouterError | None = None
            try:
                return self._generate_openrouter(
                    contents,
                    cfg=cfg,
                    gemini_error=None,
                    t_start=t_start,
                    system=system_instruction,
                    max_tokens=or_max_tokens,
                    temperature=temperature,
                    json_mode=response_mime_type == "application/json",
                    fallback_used=False,
                )
            except AIRouterError as exc:
                or_error = exc
            # Fallback para Gemini em modo rápido (respeitando piso mínimo de 10s da API Gemini)
            resp = self._generate_gemini(
                contents,
                keys=keys,
                extra_keys=extra_keys,
                system_instruction=system_instruction,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                timeout_s=max(10.0, 12.0),
                response_mime_type=response_mime_type,
                response_schema=response_schema,
                fast=True,
                gemini_budget_s=18.0,
            )
            if or_error is not None:
                resp.attempts = list(or_error.attempts) + list(resp.attempts)
            resp.fallback_used = True
            resp.wall_s = max(0.0, self._clock() - t_start)
            return resp

        try:
            resp = self._generate_gemini(
                contents,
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
            )
            resp.wall_s = max(0.0, self._clock() - t_start)
            return resp
        except AIRouterError as exc:
            if not use_openrouter or not cfg["api_key"] or exc.kind not in OPENROUTER_FALLBACK_KINDS:
                raise
            return self._generate_openrouter(
                contents,
                cfg=cfg,
                gemini_error=exc,
                t_start=t_start,
                system=system_instruction,
                max_tokens=int(openrouter_max_tokens or max_output_tokens or 4096),
                temperature=temperature,
                json_mode=response_mime_type == "application/json",
                fallback_used=True,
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
    ) -> AIResponse:
        prompt = _contents_to_text(contents)
        attempts = list(gemini_error.attempts) if gemini_error is not None else []
        models: list[str] = []
        for m in (cfg["model"], cfg["fallback_model"]):
            if m and m not in models:
                models.append(m)
        last_msg = ""
        for model in models:  # no máximo 1 tentativa por modelo
            t0 = self._clock()
            try:
                text, used = _call_openrouter(
                    cfg["api_key"],
                    model,
                    prompt,
                    system=system,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    json_mode=json_mode,
                    timeout_s=OPENROUTER_TIMEOUT_S,
                )
            except Exception as exc:
                elapsed = max(0.0, self._clock() - t0)
                last_msg = mask_secrets(str(exc), [cfg["api_key"]])
                attempts.append(
                    AttemptLog(model=f"openrouter:{model}", key_index=0, status="error", kind="model_outage", detail=last_msg[:180], elapsed_s=elapsed)
                )
                self._push_event(event="error", model=f"openrouter:{model}", key_index=0, kind="model_outage", detail=last_msg, elapsed_s=elapsed)
                continue
            now = self._clock()
            elapsed = max(0.0, now - t0)
            attempts.append(AttemptLog(model=f"openrouter:{used}", key_index=0, status="ok", elapsed_s=elapsed))
            self._push_event(event="ok", model=f"openrouter:{used}", key_index=0, detail="fallback" if fallback_used else "primary", elapsed_s=elapsed)
            return AIResponse(
                text=text,
                model=used,
                key_index=0,
                ttft_s=elapsed,
                total_s=elapsed,
                attempts=attempts,
                provider="openrouter",
                fallback_used=fallback_used,
                wall_s=max(0.0, now - t_start),
            )
        err_prefix = f"Gemini falhou ({gemini_error}) e OpenRouter também falhou" if gemini_error is not None else "OpenRouter falhou"
        raise AIRouterError(
            "model_outage",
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
    ) -> AIResponse:
        pool = self._resolve_keys(keys, extra_keys)
        if not pool:
            raise AIRouterError("auth_error", "Nenhuma chave Gemini configurada.")
        deadline = (self._clock() + gemini_budget_s) if gemini_budget_s else None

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

            base_thinking = "MINIMAL" if fast else resolve_thinking_level(model)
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
                    use_thinking = bool(base_thinking) and (model not in self._models_no_thinking)
                if pair_until > now and (has_free_left or model != models[-1]):
                    continue

                attempt_timeout = timeout_s
                if deadline is not None:
                    remaining = deadline - self._clock()
                    if remaining <= 0.5:
                        raise AIRouterError(
                            "model_outage",
                            f"Teto de {gemini_budget_s:.0f}s da fase Gemini esgotado.",
                            attempts=attempts,
                        )
                    attempt_timeout = max(10.0, min(timeout_s, remaining))
                client = self._get_client(raw_key, attempt_timeout)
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
                        self._record_success(model, key_idx, elapsed, elapsed, attempts)
                        return AIResponse(
                            text=text,
                            model=model,
                            key_index=key_idx,
                            ttft_s=elapsed,
                            total_s=elapsed,
                            finish_reason=finish_reason,
                            attempts=attempts,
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

                now = self._clock()
                if kind in ("client_error", "thinking_400"):
                    logger.error("Gemini client_error em %s key=#%s: %s", model, key_idx, safe_msg[:160])
                    raise AIRouterError("client_error", f"Requisição rejeitada pela API: {safe_msg}", attempts=attempts)
                if kind == "model_404":
                    logger.warning("Gemini model_404 em %s; desativando modelo na sessão.", model)
                    self._trip_model(model, now, safe_msg, disable=True)
                    break
                if kind == "model_outage":
                    logger.warning("Gemini indisponível (%s) em %s; pulando imediatamente para próximo modelo.", safe_msg[:100], model)
                    self._trip_model(model, now, safe_msg)
                    break
                if kind == "auth_error":
                    logger.warning("Chave Gemini #%s inválida/sem permissão (%s); rotacionando.", key_idx, safe_msg[:100])
                    self._mark_key_dead(kfp, now)
                    continue
                if kind == "rate_limit":
                    self._mark_key_rate_limited(model, kfp, now)
                    logger.warning("Rate limit 429 em %s key=#%s; cooldown %.0fs e rotacionando chave.", model, key_idx, self._key_429_cooldown_s)
                    continue

        last = attempts[-1].detail if attempts else "Sem detalhes."
        last_kind = attempts[-1].kind if attempts else "model_outage"
        raise AIRouterError(
            last_kind,
            f"Todos os modelos falharam ({len(attempts)} tentativa(s)). Último erro: {last}",
            attempts=attempts,
        )

    def generate_json(
        self,
        contents: Any,
        *,
        validator: Callable[[Any], tuple[bool, str]] | None = None,
        response_schema: Any = None,
        retry_on_invalid: bool = True,
        **kwargs: Any,
    ) -> tuple[Any, AIResponse]:
        kwargs["response_mime_type"] = "application/json"
        if response_schema is not None:
            kwargs["response_schema"] = response_schema

        resp = self.generate(contents, **kwargs)
        err_reason = ""
        try:
            parsed = repair_and_parse_json(resp.text)
            if validator is None:
                return parsed, resp
            ok, err_reason = validator(parsed)
            if ok:
                return parsed, resp
        except ValueError as exc:
            err_reason = str(exc)

        if not retry_on_invalid or resp.provider == "openrouter":
            raise AIRouterError(
                "client_error",
                f"Saída estruturada inválida ({resp.model}): {err_reason}",
                attempts=resp.attempts,
                partial_text=resp.text,
            )

        repair_prompt = (
            "Corrija a saída abaixo para retornar APENAS um JSON válido que resolva este erro: "
            f"{err_reason}.\n\nSaída anterior:\n{resp.text[:6000]}"
        )
        resp2 = self.generate(repair_prompt, **kwargs)
        try:
            parsed2 = repair_and_parse_json(resp2.text)
        except ValueError as exc:
            raise AIRouterError(
                "model_outage",
                f"Falha ao obter JSON válido após retry ({resp2.model}): {exc}",
                attempts=resp.attempts + resp2.attempts,
                partial_text=resp2.text,
            ) from exc

        if validator is not None:
            ok2, err2 = validator(parsed2)
            if not ok2:
                raise AIRouterError(
                    "client_error",
                    f"JSON fora do contrato após retry ({resp2.model}): {err2}",
                    attempts=resp.attempts + resp2.attempts,
                    partial_text=resp2.text,
                )
        return parsed2, resp2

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
                        self._record_success(model, key_idx, ttft, total, attempts)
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
                    self._mark_key_rate_limited(model, kfp, now)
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
        pool = keys if keys is not None else get_gemini_keys()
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
        }


router = AIRouter()
