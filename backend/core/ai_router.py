"""Roteador Gemini orientado a MODELO com circuit breakers independentes e JSON estrito."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
import re
import threading
import time
from typing import Any, Callable, Iterator, Literal

from backend.core.config import get_gemini_keys

TIER_LITE = "lite"
TIER_FLASH = "flash"
TIER_PRO = "pro"

MODE_INSTANTANEO = "instantaneo"
MODE_TURBO = "turbo"
MODE_PROFUNDO = "profundo"

DEFAULT_MODEL = "gemini-4-hydrogen"
AVAILABLE_MODELS: list[str] = [
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

MODEL_CHAINS: dict[str, list[str]] = {
    TIER_LITE: [
        "gemini-3.5-flash-lite",
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
    ],
    TIER_FLASH: [
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ],
    TIER_PRO: [
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ],
}

SPEED_PROFILES: dict[str, dict[str, str]] = {
    MODE_TURBO: {
        "label": "Turbo (Padrão)",
        "descricao": "Hydrogen com raciocínio leve (LOW); equilíbrio entre latência e precisão clínica.",
    },
    MODE_PROFUNDO: {
        "label": "Profundo",
        "descricao": "Hydrogen com raciocínio estendido (MEDIUM); ideal para capítulos densos e revisão crítica.",
    },
    MODE_INSTANTANEO: {
        "label": "Instantâneo",
        "descricao": "3.5 Flash-Lite (MINIMAL); menor latência para triagens e rascunhos rápidos.",
    },
}

ErrorKind = Literal[
    "thinking_400",
    "model_404",
    "auth_error",
    "rate_limit",
    "model_outage",
    "client_error",
]

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_DEFAULT_MODEL = "anthropic/claude-sonnet-5.5"
OPENROUTER_DEFAULT_FALLBACK = "openrouter/auto"
OPENROUTER_JSON_SUFFIX = "Responda APENAS com um JSON válido, sem texto fora do JSON."


def _default_http_post(url: str, **kwargs: Any) -> Any:
    import httpx

    return httpx.post(url, **kwargs)


_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)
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


def resolve_thinking_level(tier: str, mode: str) -> str:
    if mode == MODE_INSTANTANEO:
        return "MINIMAL"
    if mode == MODE_PROFUNDO:
        return "LOW" if tier == TIER_LITE else "MEDIUM"
    return "MINIMAL" if tier == TIER_LITE else "LOW"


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
    return None


def repair_and_parse_json(raw: str) -> Any:
    """Extrai e corrige ruídos comuns (cercas markdown e vírgulas finais) antes de parsear JSON."""
    if not raw or not raw.strip():
        raise ValueError("Resposta vazia ao esperar JSON.")

    candidates: list[str] = []
    stripped = raw.strip()
    candidates.append(stripped)

    for match in _FENCE_RE.findall(stripped):
        inner = match.strip()
        if inner:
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
        http_options=types.HttpOptions(timeout=int(max(5.0, timeout_s) * 1000)),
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


class AIRouter:
    """
    Regras de resiliência:
    - Falha de modelo (5xx/timeout/vazio): abre circuito do MODELO para todas as chaves.
    - 404: desativa o modelo na sessão.
    - 401/403: desativa apenas a chave e segue no mesmo modelo.
    - 429: cooldown no par (modelo, chave) e tenta no máximo 1 chave extra;
      se 2 chaves distintas baterem 429 dentro da janela, abre o circuito do MODELO.
    """

    def __init__(
        self,
        *,
        client_factory: Callable[[str, float], Any] | None = None,
        clock: Callable[[], float] | None = None,
        base_model_cooldown_s: float = 180.0,
        max_model_cooldown_s: float = 600.0,
        pair_429_cooldown_s: float = 45.0,
        cross_key_429_window_s: float = 45.0,
        max_keys_on_429: int = 2,
        auth_cooldown_s: float = 3600.0,
        not_found_cooldown_s: float = 86400.0,
        http_post: Callable[..., Any] | None = None,
    ) -> None:
        self._http_post = http_post or _default_http_post
        self._or_state: dict[str, Any] = {"ok": None, "err": "", "last_used_at": None}
        self._client_factory = client_factory or _default_client_factory
        self._clock = clock or time.time
        self._base_model_cooldown_s = base_model_cooldown_s
        self._max_model_cooldown_s = max_model_cooldown_s
        self._pair_429_cooldown_s = pair_429_cooldown_s
        self._cross_key_429_window_s = cross_key_429_window_s
        self._max_keys_on_429 = max(1, max_keys_on_429)
        self._auth_cooldown_s = auth_cooldown_s
        self._not_found_cooldown_s = not_found_cooldown_s

        self._lock = threading.Lock()
        self._clients: dict[tuple[str, int], Any] = {}
        self._model_open_until: dict[str, float] = {}
        self._model_strikes: dict[str, int] = {}
        self._model_reason: dict[str, str] = {}
        self._model_disabled: set[str] = set()
        self._models_no_thinking: set[str] = set()
        self._model_429_hits: dict[str, dict[str, float]] = {}
        self._pair_429_until: dict[tuple[str, str], float] = {}
        self._key_dead_until: dict[str, float] = {}
        self._model_stats: dict[str, dict[str, Any]] = {}
        self._last_response_meta: dict[str, Any] = {}

    def reset_health(self) -> None:
        with self._lock:
            self._model_open_until.clear()
            self._model_strikes.clear()
            self._model_reason.clear()
            self._model_disabled.clear()
            self._model_429_hits.clear()
            self._pair_429_until.clear()
            self._key_dead_until.clear()

    def _get_client(self, api_key: str, timeout_s: float) -> Any:
        cache_key = (key_fingerprint(api_key), int(max(5.0, timeout_s)))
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

    def _build_model_order(
        self, tier: str, mode: str, model_override: str | None, now: float
    ) -> list[str]:
        if mode == MODE_INSTANTANEO:
            base = list(MODEL_CHAINS[TIER_LITE])
        else:
            base = list(MODEL_CHAINS.get(tier, MODEL_CHAINS[TIER_FLASH]))

        if model_override and model_override.strip():
            base = list(dict.fromkeys([model_override.strip()] + base))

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

    def _record_rate_limit(self, model: str, kfp: str, now: float, reason: str) -> bool:
        """Retorna True se >= 2 chaves distintas bateram 429 na janela (saturação do modelo)."""
        trip_now = False
        with self._lock:
            self._pair_429_until[(model, kfp)] = now + self._pair_429_cooldown_s
            hits = self._model_429_hits.setdefault(model, {})
            cutoff = now - self._cross_key_429_window_s
            hits = {fp: ts for fp, ts in hits.items() if ts >= cutoff}
            hits[kfp] = now
            self._model_429_hits[model] = hits
            trip_now = len(hits) >= 2
        if trip_now:
            self._trip_model(
                model,
                now,
                f"Saturação global 429 ({len(hits)} chaves na janela): {reason}",
            )
        return trip_now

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
            self._model_429_hits.pop(model, None)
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

    def _eligible_keys_for_model(
        self, model: str, keys: list[str], now: float
    ) -> list[tuple[int, str, str]]:
        with self._lock:
            alive = [
                (idx, raw, key_fingerprint(raw))
                for idx, raw in enumerate(keys, start=1)
                if self._key_dead_until.get(key_fingerprint(raw), 0.0) <= now
            ]
            fresh = [t for t in alive if self._pair_429_until.get((model, t[2]), 0.0) <= now]
            cooled = sorted(
                (t for t in alive if self._pair_429_until.get((model, t[2]), 0.0) > now),
                key=lambda t: self._pair_429_until.get((model, t[2]), 0.0),
            )
        return fresh + cooled

    def _generate_gemini(
        self,
        contents: Any,
        *,
        deadline: float | None = None,
        light_thinking: bool = False,
        tier: str = TIER_FLASH,
        mode: str = MODE_TURBO,
        model_override: str | None = None,
        keys: list[str] | None = None,
        extra_keys: str = "",
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        timeout_s: float = 40.0,
        response_mime_type: str | None = None,
        response_schema: Any = None,
    ) -> AIResponse:
        pool = self._resolve_keys(keys, extra_keys)
        if not pool:
            raise AIRouterError("auth_error", "Nenhuma chave Gemini configurada.")

        now = self._clock()
        models = self._build_model_order(tier, mode, model_override, now)
        attempts: list[AttemptLog] = []
        base_thinking = "MINIMAL" if light_thinking else resolve_thinking_level(tier, mode)

        for model in models:
            now = self._clock()
            if deadline is not None and now >= deadline:
                raise AIRouterError(
                    "model_outage", "Teto de tempo da fase Gemini estourado.", attempts=attempts
                )
            candidates = self._eligible_keys_for_model(model, pool, now)
            if not candidates:
                raise AIRouterError(
                    "auth_error",
                    "Todas as chaves Gemini foram marcadas como inválidas/sem permissão.",
                    attempts=attempts,
                )

            rate_limit_tries = 0
            for key_idx, raw_key, kfp in candidates:
                if deadline is not None and self._clock() >= deadline:
                    raise AIRouterError(
                        "model_outage", "Teto de tempo da fase Gemini estourado.", attempts=attempts
                    )
                att_timeout = timeout_s
                if deadline is not None:
                    att_timeout = min(timeout_s, max(5.0, deadline - self._clock()))
                client = self._get_client(raw_key, att_timeout)
                with self._lock:
                    use_thinking = model not in self._models_no_thinking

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
                        if kind == "thinking_400" and use_thinking:
                            with self._lock:
                                self._models_no_thinking.add(model)
                            use_thinking = False
                            continue
                        break
                else:
                    continue

                now = self._clock()
                if kind == "client_error":
                    raise AIRouterError(kind, f"Requisição rejeitada pela API: {safe_msg}", attempts=attempts)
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
                    rate_limit_tries += 1
                    tripped = self._record_rate_limit(model, kfp, now, safe_msg)
                    if tripped or rate_limit_tries >= self._max_keys_on_429:
                        break
                    continue

        last = attempts[-1].detail if attempts else "Sem detalhes."
        last_kind = attempts[-1].kind if attempts else "model_outage"
        raise AIRouterError(
            last_kind,
            f"Todos os modelos falharam ({len(attempts)} tentativa(s)). Último erro: {last}",
            attempts=attempts,
        )

    # ------------------------------------------------------------------ OpenRouter
    def _openrouter_models(self) -> list[str]:
        primary = os.getenv("OPENROUTER_MODEL", "").strip() or OPENROUTER_DEFAULT_MODEL
        fallback = os.getenv("OPENROUTER_FALLBACK_MODEL", "").strip() or OPENROUTER_DEFAULT_FALLBACK
        return list(dict.fromkeys([primary, fallback]))

    @staticmethod
    def openrouter_enabled() -> bool:
        return bool(os.getenv("OPENROUTER_API_KEY", "").strip())

    def _openrouter_generate(
        self,
        contents: Any,
        *,
        system_instruction: str | None,
        temperature: float | None,
        max_tokens: int,
        timeout_s: float,
        json_mode: bool,
        attempts: list[AttemptLog],
    ) -> AIResponse:
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        if not isinstance(contents, str):
            raise AIRouterError("client_error", "OpenRouter: conteúdo multimodal não suportado.")
        # system estático (sem timestamps/dados variáveis) => prefixo estável p/ prompt caching.
        system = (system_instruction or "").strip()
        if json_mode:
            system = (system + "\n\n" if system else "") + OPENROUTER_JSON_SUFFIX
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": contents})
        headers = {
            "Authorization": f"Bearer {api_key}",
            "HTTP-Referer": "https://medrigo.onrender.com",
            "X-Title": "ESTUDOS",
            "Content-Type": "application/json",
        }
        last_err = ""
        # No máximo 1 tentativa por modelo (primário + fallback), sem retry em loop.
        for idx, model in enumerate(self._openrouter_models(), start=1):
            body: dict[str, Any] = {"model": model, "messages": messages, "max_tokens": int(max_tokens)}
            if temperature is not None:
                body["temperature"] = temperature
            t0 = self._clock()
            try:
                r = self._http_post(OPENROUTER_URL, headers=headers, json=body, timeout=timeout_s)
                status = int(getattr(r, "status_code", 200))
                if status >= 400:
                    raise RuntimeError(f"HTTP {status}")
                data = r.json()
                choice = (data.get("choices") or [{}])[0]
                text = str((choice.get("message") or {}).get("content") or "")
                if not text.strip():
                    raise RuntimeError("empty_response")
                used = str(data.get("model") or model)
                elapsed = max(0.0, self._clock() - t0)
                attempts.append(AttemptLog(model=f"openrouter:{model}", key_index=idx, status="ok", elapsed_s=elapsed))
                with self._lock:
                    self._or_state.update(ok=True, err="", last_used_at=self._clock())
                return AIResponse(
                    text=text,
                    model=used,
                    key_index=idx,
                    ttft_s=elapsed,
                    total_s=elapsed,
                    finish_reason=str(choice.get("finish_reason") or ""),
                    attempts=attempts,
                    provider="openrouter",
                )
            except Exception as exc:
                last_err = mask_secrets(f"{type(exc).__name__}: {exc}", [api_key])[:180]
                attempts.append(
                    AttemptLog(
                        model=f"openrouter:{model}",
                        key_index=idx,
                        status="error",
                        kind=classify_error(last_err),
                        detail=last_err,
                        elapsed_s=max(0.0, self._clock() - t0),
                    )
                )
        with self._lock:
            self._or_state.update(ok=False, err=last_err, last_used_at=self._clock())
        raise AIRouterError("model_outage", f"OpenRouter falhou: {last_err}", attempts=attempts)

    def generate(
        self,
        contents: Any,
        *,
        gemini_phase_s: float | None = None,
        openrouter_max_tokens: int | None = None,
        openrouter_timeout_s: float | None = None,
        **kwargs: Any,
    ) -> AIResponse:
        deadline = self._clock() + gemini_phase_s if gemini_phase_s else None
        try:
            return self._generate_gemini(contents, deadline=deadline, **kwargs)
        except AIRouterError as exc:
            if exc.kind == "client_error" or not self.openrouter_enabled():
                raise
            mot = kwargs.get("max_output_tokens") or 4096
            max_tokens = int(openrouter_max_tokens or min(int(mot), 8192))
            timeout = openrouter_timeout_s or (50.0 if max_tokens >= 8192 else 30.0)
            try:
                return self._openrouter_generate(
                    contents,
                    system_instruction=kwargs.get("system_instruction"),
                    temperature=kwargs.get("temperature"),
                    max_tokens=max_tokens,
                    timeout_s=timeout,
                    json_mode=bool(kwargs.get("response_mime_type")),
                    attempts=list(exc.attempts),
                )
            except AIRouterError as exc2:
                raise AIRouterError(
                    exc2.kind,
                    f"{exc} | {exc2}",
                    attempts=exc2.attempts,
                ) from exc2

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

        if not retry_on_invalid:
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
        retry_kwargs = dict(kwargs)
        retry_kwargs.pop("model_override", None)
        resp2 = self.generate(repair_prompt, **retry_kwargs)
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
        tier: str = TIER_FLASH,
        mode: str = MODE_TURBO,
        model_override: str | None = None,
        keys: list[str] | None = None,
        extra_keys: str = "",
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        timeout_s: float = 45.0,
    ) -> Iterator[str]:
        pool = self._resolve_keys(keys, extra_keys)
        if not pool:
            raise AIRouterError("auth_error", "Nenhuma chave Gemini configurada.")

        now = self._clock()
        models = self._build_model_order(tier, mode, model_override, now)
        attempts: list[AttemptLog] = []
        base_thinking = resolve_thinking_level(tier, mode)

        for model in models:
            now = self._clock()
            candidates = self._eligible_keys_for_model(model, pool, now)
            if not candidates:
                raise AIRouterError(
                    "auth_error",
                    "Todas as chaves Gemini foram marcadas como inválidas/sem permissão.",
                    attempts=attempts,
                )

            rate_limit_tries = 0
            for key_idx, raw_key, kfp in candidates:
                client = self._get_client(raw_key, timeout_s)
                with self._lock:
                    use_thinking = model not in self._models_no_thinking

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
                if kind == "client_error":
                    raise AIRouterError(kind, f"Requisição rejeitada pela API: {safe_msg}", attempts=attempts)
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
                    rate_limit_tries += 1
                    tripped = self._record_rate_limit(model, kfp, now, safe_msg)
                    if tripped or rate_limit_tries >= self._max_keys_on_429:
                        break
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
            for m in AVAILABLE_MODELS:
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
                keys_info.append(
                    {
                        "key_index": idx,
                        "fingerprint": fp,
                        "state": "invalid" if dead_rem > 0 else "active",
                        "cooldown_remaining_s": dead_rem,
                    }
                )
            last_meta = dict(self._last_response_meta)
        return {"models": models_info, "keys": keys_info, "last_call": last_meta, "openrouter": self.openrouter_status()}

    def openrouter_status(self) -> dict[str, Any]:
        models = self._openrouter_models()
        with self._lock:
            st = dict(self._or_state)
        return {
            "enabled": self.openrouter_enabled(),
            "model": models[0],
            "fallback_model": models[-1],
            "ok": st["ok"],
            "err": st["err"],
            "last_used_at": st["last_used_at"],
        }


router = AIRouter()
