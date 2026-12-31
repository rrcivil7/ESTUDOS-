"""API FastAPI da migracao-v2: núcleo fail-closed exposto para o frontend React/PWA."""
import asyncio
import base64
import copy
from datetime import date, datetime
import hashlib
import hmac
import json
import os
import re
import threading
import time
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import logging
from pathlib import Path

from backend.core.ai_router import AVAILABLE_MODELS, MODEL_CASCADE, AIRouterError, classify_token_usage, get_active_openrouter_config, get_openrouter_config, router as ai_router
from backend.core.user_auth import (
    DEFAULT_ADMIN_EMAIL,
    AuthUser,
    RequestVaultContext,
    build_request_context,
    format_public_vault,
    get_current_context,
    get_user_vault,
    get_public_supabase_config,
    is_legacy_password_enabled,
    is_supabase_configured,
    reset_current_context,
    save_user_vault,
    set_current_context,
    verify_request_auth,
)


def _attach_usage_telemetry(res: Any, action: str) -> Any:
    if not isinstance(res, dict):
        return res
    tel = res.get("telemetria") or res.get("telemetry") or {}
    if not isinstance(tel, dict):
        tel = {}
    provider = str(tel.get("provider") or res.get("provider") or "")
    model = str(tel.get("model") or res.get("model") or "")
    prompt_tokens = int(tel.get("prompt_tokens") or 0)
    completion_tokens = int(tel.get("completion_tokens") or 0)
    cost_usd = float(tel.get("cost_usd") or 0.0)
    cache_hit = provider == "cache" or model == "local-sha256"
    base64_stripped = bool(tel.get("base64_stripped") or res.get("base64_stripped"))
    escalated = bool(tel.get("fallback_used") or res.get("fallback_used")) and provider == "openrouter"
    classified = classify_token_usage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=cost_usd,
        provider=provider,
        action=action,
        cache_hit=cache_hit,
        base64_stripped=base64_stripped,
        escalated=escalated,
    )
    classified["model"] = model
    classified["reasoning_tokens"] = int(tel.get("reasoning_tokens") or 0)
    classified["cached_tokens"] = int(tel.get("cached_tokens") or 0)
    classified["cost_source"] = str(tel.get("cost_source") or "")
    stier = str(tel.get("service_tier") or res.get("service_tier") or "").strip()
    if stier:
        classified["service_tier"] = stier
    if bool(tel.get("daily_cap_hit") or res.get("daily_cap_hit")):
        classified["daily_cap_hit"] = True
    elapsed_s = float(tel.get("elapsed_s") or res.get("elapsed_s") or 0.0)
    if elapsed_s > 0:
        classified["elapsed_s"] = round(elapsed_s, 1)
    if isinstance(tel.get("usage_breakdown"), dict):
        classified["usage_breakdown"] = tel["usage_breakdown"]
    if isinstance(tel.get("etapas"), list) and tel["etapas"]:
        classified["etapas"] = tel["etapas"]
    res["usage_telemetry"] = classified
    return res

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
from backend.core.anki_client import parse_apkg_bytes
from backend.core.anki_tools import AnkiSearchIndex, find_duplicates, lint_acervo
from backend.core.anki_v4_compiler import export_v4_plaintext_strict, extract_img_tags
from backend.core.collection_search import (
    CollectionIndex,
    ai_search_collection,
    clear_ai_search_cache,
)
from backend.core.config import (
    get_anki_connect_url,
    get_app_password,
    get_gemini_keys,
    get_github_config,
    get_notion_config,
    get_notion_root_page_id,
    get_storage_mode,
)
from backend.core.notion_client import (
    DEFAULT_MAX_IMAGE_BYTES,
    NotionAPIError,
    NotionClient,
    UnsupportedNotionBlocksError,
    clear_notion_page_cache,
)
from backend.core.notion_tools import (
    build_image_block,
    build_notion_blocks,
    find_image_anchors,
    format_notion_id,
    resolve_image_anchors,
)
from backend.core.storage import (
    StudyRepository,
    create_default_repository,
    is_anki_placeholder_card,
    merge_card_partial,
    new_card_fingerprint,
    normalize_anki_tags,
    normalize_deck_path,
    validate_nonempty_front,
)
from backend.core.study_math import compute_acervo_stats
from backend.core.text_tools import chunk_text_by_headings, extract_document_text, html_to_text, normalize_for_search
from backend.core.workflows import _merge_telemetry_dicts, _telemetry as _workflows_telemetry
from backend.core.workflows import (
    audit_v4_card_guidelines,
    build_notion_live_step,
    chat_v4_card,
    consolidate_notion_sections,
    edit_v4_card_spec,
    generate_notion_from_material,
    generate_notion_section,
    generate_v4_cards,
    generate_v4_from_question_image,
    optimize_notion_content,
    optimize_v4_card,
    optimize_v4_cards_batch,
    plan_v4_card_split,
    generate_v4_split_cards,
    apply_v4_card_split,
    polish_and_audit_notion_doc,
    segment_topic_sections,
    triage_notion_images,
)
from backend.schemas import (
    AnkiAgendaCardSaveIn,
    AnkiAgendaIn,
    AnkiAnswerIn,
    AnkiAnswerUndoIn,
    AnkiCardChatIn,
    AnkiCollectionAiSearchIn,
    AnkiCollectionBulkIn,
    AnkiCollectionCardUpdateIn,
    AnkiCollectionSnapshotIn,
    AnkiEditIn,
    AnkiEditSpecIn,
    AnkiExportIn,
    AnkiGenerateIn,
    AnkiNewCardsIn,
    AnkiOptimizeIn,
    AnkiQueueAckIn,
    AnkiReplaceAcervoCardIn,
    AuthCheckIn,
    ConfigUpdateIn,
    ExtraImageIn,
    NotionConsolidateIn,
    NotionDraftSaveIn,
    NotionLiveStepIn,
    NotionMaterialIn,
    NotionOptimizeIn,
    NotionPolishIn,
    NotionPublishNewIn,
    NotionReplaceIn,
    NotionSectionIn,
)

app = FastAPI(title="Estudos API v2", version="2.0.0")

_raw_origins = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000",
)
_origins = [o.strip().rstrip("/") for o in _raw_origins.split(",") if o.strip()]
_origin_regex = os.getenv("CORS_ORIGIN_REGEX", r"https://.*\.vercel\.app")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_origin_regex=_origin_regex or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_STATE_LOCK = threading.RLock()
_PRIMARY_OWNER_EMAIL = (os.getenv("PRIMARY_OWNER_EMAIL", DEFAULT_ADMIN_EMAIL) or DEFAULT_ADMIN_EMAIL).strip().lower()
_REPOS: dict[str, StudyRepository] = {}
_INJECTED_REPO: StudyRepository | None = None
_MIGRATION_INFO: dict[str, Any] = {}
_ACERVO_BUNDLES: dict[str, tuple[list[dict[str, Any]], AnkiSearchIndex | None, dict[str, Any] | None, dict[str, Any] | None]] = {}
_COLLECTION_INDICES: dict[str, CollectionIndex] = {}
_COLLECTION_VERSIONS: dict[str, int] = {}
_NOTION_CHILDREN_TTL_S = 60.0
_NOTION_CHILDREN_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


def _current_storage_namespace() -> tuple[str, str]:
    """Retorna (namespace_key, storage_prefix).
    A conta principal (rrcivil7@gmail.com) e o modo admin legado ficam na raiz (prefix='')
    para preservar 100% do acervo atual. Demais contas ficam isoladas em users/<user_id>/.
    """
    ctx = get_current_context()
    if ctx is None or ctx.user.is_legacy_admin:
        return "root", ""
    email = (ctx.user.email or "").strip().lower()
    if email and email == _PRIMARY_OWNER_EMAIL:
        return "root", ""
    uid = re.sub(r"[^a-zA-Z0-9_-]", "_", str(ctx.user.user_id or "").strip())
    if not uid:
        return "root", ""
    return f"user:{uid}", f"users/{uid}"


def reset_runtime_state(repo: StudyRepository | None = None) -> None:
    """Usado em testes para injetar repositório isolado."""
    global _INJECTED_REPO, _MIGRATION_INFO
    with _STATE_LOCK:
        for _, idx, _, _ in _ACERVO_BUNDLES.values():
            if idx is not None:
                try:
                    idx.close()
                except Exception:
                    pass
        _ACERVO_BUNDLES.clear()
        _COLLECTION_INDICES.clear()
        _COLLECTION_VERSIONS.clear()
        _REPOS.clear()
        _INJECTED_REPO = repo
        _MIGRATION_INFO = {}
        _NOTION_CHILDREN_CACHE.clear()
    clear_ai_search_cache()
    clear_notion_page_cache()


def get_repo() -> StudyRepository:
    global _MIGRATION_INFO
    with _STATE_LOCK:
        if _INJECTED_REPO is not None:
            return _INJECTED_REPO
        ns, prefix = _current_storage_namespace()
        repo = _REPOS.get(ns)
        if repo is None:
            repo = create_default_repository(prefix=prefix)
            if ns == "root":
                try:
                    _MIGRATION_INFO = repo.migrate_from_legacy_if_needed()
                except Exception as exc:
                    _MIGRATION_INFO = {"migrated": False, "error": str(exc)}
            _REPOS[ns] = repo
        return repo


def _get_acervo_bundle(*, force_refresh: bool = False) -> tuple[list[dict[str, Any]], AnkiSearchIndex, dict[str, Any], dict[str, Any]]:
    with _STATE_LOCK:
        ns, _ = _current_storage_namespace()
        existing = _ACERVO_BUNDLES.get(ns)
        if force_refresh or existing is None or existing[1] is None or existing[2] is None or existing[3] is None:
            cards = get_repo().load_acervo(force_refresh=force_refresh) if (force_refresh or existing is None) else existing[0]
            if existing is not None and existing[1] is not None:
                try:
                    existing[1].close()
                except Exception:
                    pass
            idx = AnkiSearchIndex(cards)
            lint = lint_acervo(cards)
            stats = compute_acervo_stats(cards)
            _ACERVO_BUNDLES[ns] = (cards, idx, lint, stats)
            return cards, idx, lint, stats
        return existing[0], existing[1], existing[2], existing[3]


def _invalidate_collection_index() -> None:
    with _STATE_LOCK:
        ns, _ = _current_storage_namespace()
        _COLLECTION_INDICES.pop(ns, None)
        _COLLECTION_VERSIONS[ns] = _COLLECTION_VERSIONS.get(ns, 0) + 1


def _invalidate_acervo_cache(new_cards: list[dict[str, Any]] | None = None) -> None:
    with _STATE_LOCK:
        ns, _ = _current_storage_namespace()
        existing = _ACERVO_BUNDLES.pop(ns, None)
        if existing is not None and existing[1] is not None:
            try:
                existing[1].close()
            except Exception:
                pass
        if new_cards is not None:
            _ACERVO_BUNDLES[ns] = (new_cards, None, None, None)
        _COLLECTION_INDICES.pop(ns, None)
        _COLLECTION_VERSIONS[ns] = _COLLECTION_VERSIONS.get(ns, 0) + 1


def _apply_saved_media_map(repo: StudyRepository, cards: list[dict[str, Any]]) -> None:
    if not cards or not hasattr(repo, "load_anki_media_map"):
        return
    try:
        media_map = repo.load_anki_media_map()
        if media_map:
            from backend.core.medical_images import apply_media_map_to_cards

            apply_media_map_to_cards(cards, media_map)
    except Exception:
        pass


def _get_collection_index(repo: StudyRepository, *, force_refresh: bool = False) -> CollectionIndex:
    with _STATE_LOCK:
        ns, _ = _current_storage_namespace()
        repo_ver = getattr(repo, "data_version", 0)
        cached_idx = _COLLECTION_INDICES.get(ns)
        if (
            not force_refresh
            and cached_idx is not None
            and getattr(cached_idx, "_repo_version", -1) == repo_ver
            and (time.monotonic() - cached_idx.built_at) <= 60.0
        ):
            return cached_idx

        acervo_cards = repo.load_acervo(force_refresh=force_refresh)
        _apply_saved_media_map(repo, acervo_cards)
        cached_bundle = _ACERVO_BUNDLES.get(ns)
        if force_refresh or cached_bundle is None or len(cached_bundle[0]) != len(acervo_cards):
            if cached_bundle is not None and cached_bundle[1] is not None:
                try:
                    cached_bundle[1].close()
                except Exception:
                    pass
            _ACERVO_BUNDLES[ns] = (acervo_cards, None, None, None)

        agenda = repo.load_agenda(force_refresh=force_refresh)
        ag_cards = [c for c in (agenda.get("cards") or []) if isinstance(c, dict)]
        _apply_saved_media_map(repo, ag_cards)
        queue = repo.load_anki_queue(force_refresh=force_refresh)
        srs_map = queue.get("srs_state") if isinstance(queue.get("srs_state"), dict) else None
        pending_answer_cids: set[int] = set()
        for r in queue.get("respostas_pendentes") or []:
            if isinstance(r, dict) and r.get("card_id"):
                try:
                    pending_answer_cids.add(int(r["card_id"]))
                except (TypeError, ValueError):
                    pass

        ver = _COLLECTION_VERSIONS.get(ns, 0) + 1
        _COLLECTION_VERSIONS[ns] = ver

        col_idx = CollectionIndex(
            acervo_cards,
            ag_cards,
            srs_state=srs_map,
            pending_answer_cids=pending_answer_cids,
            version=ver,
        )
        setattr(col_idx, "_repo_version", repo_ver)
        _COLLECTION_INDICES[ns] = col_idx
        return col_idx


def _authenticate_request(authorization: str = "", x_app_password: str = "") -> RequestVaultContext:
    try:
        user = verify_request_auth(authorization, x_app_password)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if user is None:
        if not get_app_password() and not is_supabase_configured():
            return RequestVaultContext(
                user=AuthUser(user_id="local-dev", email="dev@local", plan="admin", is_legacy_admin=True),
                plan="admin",
                plan_active=True,
            )
        raise HTTPException(status_code=401, detail="Sessão inválida ou ausente. Entre com sua conta.")
    try:
        return build_request_context(user)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def require_auth(
    authorization: str = Header(default=""),
    x_app_password: str = Header(default=""),
):
    ctx = await asyncio.to_thread(_authenticate_request, authorization, x_app_password)
    tok = set_current_context(ctx)
    try:
        yield ctx
    finally:
        reset_current_context(tok)


def _resolve_notion_creds(x_notion_token: str = "", x_notion_parent: str = "") -> tuple[str, str]:
    ctx = get_current_context()
    if ctx is not None and not ctx.user.is_admin:
        # Usuarios comuns (Free e Pro) usam exclusivamente o proprio Notion salvo na conta.
        return (ctx.notion_token or "").strip(), (ctx.notion_db_id or "").strip()
    srv_tok, srv_parent = get_notion_config()
    return (x_notion_token or srv_tok).strip(), (x_notion_parent or srv_parent).strip()


def _raise_domain_error(exc: Exception) -> None:
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, UnsupportedNotionBlocksError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, NotionAPIError):
        code = exc.status if 400 <= exc.status < 600 else 502
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    if isinstance(exc, AIRouterError):
        status_map = {"auth_error": 401, "billing_error": 402, "rate_limit": 429, "client_error": 400, "model_404": 502}
        code = status_map.get(exc.kind, 503)
        if code in (502, 503, 504):
            detail: Any = {
                "message": str(exc),
                "kind": exc.kind,
                "tentativas": [
                    {"modelo": a.model, "status": a.status, "tipo": a.kind, "detalhe": a.detail[:120], "elapsed_s": round(a.elapsed_s, 1)}
                    for a in exc.attempts[-8:]
                ],
            }
            raise HTTPException(status_code=code, detail=detail) from exc
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=500, detail=str(exc)) from exc


def _upload_extra_images(
    client: NotionClient, built_blocks: list[dict[str, Any]], extra_images: dict[str, ExtraImageIn]
) -> dict[str, dict[str, Any]]:
    used = set(find_image_anchors(built_blocks))
    resolved: dict[str, dict[str, Any]] = {}
    for ref, info in extra_images.items():
        up_ref = ref.upper()
        if up_ref not in used:
            continue
        raw = base64.b64decode(info.data_b64)
        if len(raw) > DEFAULT_MAX_IMAGE_BYTES:
            raise ValueError(f"Imagem {info.filename} excede o limite de {DEFAULT_MAX_IMAGE_BYTES // (1024 * 1024)} MiB.")
        uid = client.upload_image_bytes(info.filename, raw, content_type=info.content_type)
        resolved[up_ref] = build_image_block(file_upload_id=uid, caption=info.caption.strip())
    return resolved


# --- Saúde e Auth ---

def _openrouter_health(recent_events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cfg = get_openrouter_config()
    configured = bool(cfg["api_key"])
    events = [
        e for e in (recent_events or [])
        if "openrouter" in str(e.get("model") or "").lower() or "claude" in str(e.get("model") or "").lower()
    ]
    ok_count = sum(1 for e in events if e.get("event") == "ok")
    err_count = sum(1 for e in events if e.get("event") != "ok")
    last_used_at = events[0].get("ts") if events else None
    return {
        "configured": configured,
        "enabled": configured,
        "model": cfg["model"],
        "fallback_model": cfg["fallback_model"],
        "ok": ok_count,
        "err": err_count,
        "last_used_at": last_used_at,
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    pool = get_gemini_keys()
    snap = ai_router.get_health_snapshot(pool)
    active_keys = sum(1 for k in snap["keys"] if k["state"] == "active")
    supa_pub = get_public_supabase_config()
    return {
        "status": "ok",
        "storage_mode": get_storage_mode(),
        "auth_required": bool(get_app_password() or is_supabase_configured()),
        "supabase_configured": is_supabase_configured(),
        "supabase_url": supa_pub["url"],
        "supabase_anon_key": supa_pub["anon_key"],
        "legacy_password_enabled": is_legacy_password_enabled(),
        "gemini_keys_total": len(pool),
        "gemini_keys_active": active_keys,
        "ai": snap,
        "openrouter": _openrouter_health(snap.get("recent_events")),
    }


@app.post("/api/auth/check")
def auth_check(body: AuthCheckIn) -> dict[str, bool]:
    if is_supabase_configured():
        raise HTTPException(
            status_code=403,
            detail="Login por senha de administrador desativado. Entre com sua conta (e-mail e senha).",
        )
    expected = get_app_password()
    if not expected:
        return {"ok": True}
    if not hmac.compare_digest(body.password.strip(), expected):
        raise HTTPException(status_code=401, detail="Senha incorreta.")
    return {"ok": True}


class UserKeysUpdateIn(BaseModel):
    gemini_keys_replace: list[str] | None = None
    gemini_keys_add: list[str] | None = None
    gemini_key_remove_ids: list[str] | None = None
    openrouter_key: str | None = None
    notion_token: str | None = None
    notion_db_id: str | None = None


def _vault_dict_from_ctx(ctx: RequestVaultContext) -> dict[str, Any]:
    return {
        "plan": ctx.plan,
        "plan_active": ctx.plan_active,
        "plan_expires_at": ctx.plan_expires_at,
        "gemini_keys": list(ctx.gemini_keys),
        "openrouter_key": ctx.openrouter_key,
        "notion_token": ctx.notion_token,
        "notion_db_id": ctx.notion_db_id,
    }


@app.get("/api/auth/me")
def auth_me(ctx: RequestVaultContext = Depends(require_auth)) -> dict[str, Any]:
    return format_public_vault(ctx.user, _vault_dict_from_ctx(ctx))


@app.get("/api/user/keys")
def get_user_keys_route(ctx: RequestVaultContext = Depends(require_auth)) -> dict[str, Any]:
    return format_public_vault(ctx.user, _vault_dict_from_ctx(ctx))


@app.put("/api/user/keys")
def put_user_keys_route(
    body: UserKeysUpdateIn,
    ctx: RequestVaultContext = Depends(require_auth),
) -> dict[str, Any]:
    try:
        updated = save_user_vault(
            ctx.user,
            gemini_keys_replace=body.gemini_keys_replace,
            gemini_keys_add=body.gemini_keys_add,
            gemini_key_remove_ids=body.gemini_key_remove_ids,
            openrouter_key=body.openrouter_key,
            notion_token=body.notion_token,
            notion_db_id=body.notion_db_id,
        )
        return format_public_vault(ctx.user, updated)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/ai/test-openrouter", dependencies=[Depends(require_auth)])
def test_openrouter() -> dict[str, Any]:
    ctx = get_current_context()
    cfg = get_active_openrouter_config()
    if not cfg.get("api_key"):
        if ctx is not None and not ctx.can_use_server_keys:
            raise HTTPException(
                status_code=400,
                detail="Cadastre sua chave OpenRouter em Configurações ou assine o plano Pro para usar o OpenRouter gerenciado.",
            )
        raise HTTPException(status_code=503, detail="OpenRouter não configurado (OPENROUTER_API_KEY ausente).")
    t0 = time.monotonic()
    try:
        resp = ai_router._generate_openrouter(
            "Responda apenas com uma frase curta: OpenRouter conectado.",
            cfg=cfg,
            gemini_error=None,
            t_start=t0,
            system=None,
            max_tokens=32,
            temperature=0.0,
            json_mode=False,
            fallback_used=False,
        )
        elapsed_s = round(time.monotonic() - t0, 2)
        return {
            "ok": True,
            "model": getattr(resp, "model", None) or getattr(resp, "model_used", ""),
            "elapsed_s": elapsed_s,
            "reply": (resp.text or "").strip()[:120],
        }
    except AIRouterError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Falha ao testar OpenRouter: {exc}") from exc


# --- Sistema e Config ---

@app.get("/api/system/status", dependencies=[Depends(require_auth)])
def system_status(
    x_gemini_keys: str = Header(default=""),
    x_notion_token: str = Header(default=""),
    x_notion_parent: str = Header(default=""),
) -> dict[str, Any]:
    repo = get_repo()
    ctx = get_current_context()
    is_admin = ctx is None or ctx.user.is_admin
    if ctx is not None and not ctx.can_use_server_keys:
        pool = list(ctx.gemini_keys)
    else:
        pool = get_gemini_keys(x_gemini_keys)
    ntok, nparent = _resolve_notion_creds(x_notion_token, x_notion_parent)
    q = repo.load_anki_queue()
    _, gh_repo, gh_branch = get_github_config()
    ai_snap = ai_router.get_health_snapshot(pool)
    return {
        "plan": ctx.plan if ctx is not None else "admin",
        "can_use_server_keys": ctx.can_use_server_keys if ctx is not None else True,
        "ai": ai_snap,
        "openrouter": _openrouter_health(ai_snap.get("recent_events")),
        "available_models": MODEL_CASCADE,
        "storage": {
            "mode": get_storage_mode(),
            "repo": gh_repo if (get_storage_mode() == "github" and is_admin) else "",
            "branch": gh_branch if (get_storage_mode() == "github" and is_admin) else ".local_data",
            "migration": _MIGRATION_INFO if is_admin else {},
        },
        "notion": {"configured": bool(ntok), "has_parent": bool(nparent)},
        "anki_default_url": get_anki_connect_url(),
        "queue_counts": {
            "respostas": len(q.get("respostas_pendentes") or []),
            "edicoes": len(q.get("edicoes_pendentes") or []),
            "novos": len(q.get("novos_pendentes") or []),
        },
    }


@app.post("/api/system/test-gemini", dependencies=[Depends(require_auth)])
def test_gemini(x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        resp = ai_router.generate(
            "Responda apenas: OK",
            max_output_tokens=16,
            timeout_s=20.0,
            extra_keys=x_gemini_keys,
        )
        return {"ok": True, "model": resp.model, "key_index": resp.key_index, "total_s": round(resp.total_s, 2)}
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/system/reset-circuits", dependencies=[Depends(require_auth)])
def reset_circuits() -> dict[str, bool]:
    ctx = get_current_context()
    if ctx is not None and not ctx.user.is_admin:
        raise HTTPException(status_code=403, detail="Apenas administradores podem reiniciar os circuitos globais.")
    ai_router.reset_health()
    return {"ok": True}


@app.post("/api/system/test-notion", dependencies=[Depends(require_auth)])
def test_notion(x_notion_token: str = Header(default="")) -> dict[str, Any]:
    tok, _ = _resolve_notion_creds(x_notion_token)
    if not tok:
        return {"ok": False, "message": "Cadastre seu token do Notion em Configurações."}
    ok, msg = NotionClient(token=tok).test_connection()
    return {"ok": ok, "message": msg}


@app.get("/api/config", dependencies=[Depends(require_auth)])
def get_config_route() -> dict[str, Any]:
    return get_repo().load_config()


@app.put("/api/config", dependencies=[Depends(require_auth)])
def update_config_route(body: ConfigUpdateIn) -> dict[str, Any]:
    repo = get_repo()
    cfg = repo.load_config()
    updates = body.model_dump(exclude_none=True)
    incoming_prefs = updates.pop("preferencias", None)
    cfg.update(updates)
    if isinstance(incoming_prefs, dict):
        merged_prefs = dict(cfg.get("preferencias") or {})
        for k, v in incoming_prefs.items():
            if k == "anki_area_limits" and isinstance(v, dict):
                clean_limits: dict[str, int] = {}
                for area, lim in v.items():
                    area_name = str(area or "").strip()
                    if not area_name:
                        continue
                    try:
                        val = int(lim)
                    except (TypeError, ValueError):
                        continue
                    clean_limits[area_name] = max(0, min(val, 500))
                merged_prefs["anki_area_limits"] = clean_limits
            elif k == "anki_routine" and isinstance(v, dict):
                def _clean_pair(raw_pair: Any, fb_new: int = 15, fb_rev: int | None = 60) -> dict[str, Any]:
                    if not isinstance(raw_pair, dict):
                        return {"new_limit": fb_new, "review_limit": fb_rev}
                    try:
                        n_val = max(0, min(int(raw_pair.get("new_limit", fb_new)), 500))
                    except (TypeError, ValueError):
                        n_val = fb_new
                    raw_rev = raw_pair.get("review_limit", fb_rev)
                    if raw_rev is None:
                        r_val: int | None = None
                    else:
                        try:
                            r_val = max(0, min(int(raw_rev), 5000))
                        except (TypeError, ValueError):
                            r_val = fb_rev
                    return {"new_limit": n_val, "review_limit": r_val}

                raw_order = str(v.get("order_mode") or "reviews_first")
                order_mode = raw_order if raw_order in ("reviews_first", "new_first", "interleaved") else "reviews_first"
                raw_rev_order = str(v.get("review_order") or "due_first")
                review_order = raw_rev_order if raw_rev_order in ("due_first", "random") else "due_first"
                global_def = _clean_pair(v.get("global_default"), 15, 60)
                clean_by_deck: dict[str, dict[str, Any]] = {}
                raw_by_deck = v.get("by_deck")
                if isinstance(raw_by_deck, dict):
                    for area, pair in raw_by_deck.items():
                        area_name = str(area or "").strip()
                        if area_name:
                            clean_by_deck[area_name] = _clean_pair(pair, global_def["new_limit"], global_def["review_limit"])
                routine_payload: dict[str, Any] = {
                    "global_default": global_def,
                    "by_deck": clean_by_deck,
                    "order_mode": order_mode,
                    "review_order": review_order,
                }
                raw_catch_up = v.get("catch_up")
                if isinstance(raw_catch_up, dict):
                    def _clean_int(val: Any, default: int, lo: int, hi: int) -> int:
                        try:
                            return max(lo, min(hi, int(round(float(val)))))
                        except (TypeError, ValueError):
                            return default

                    def _clean_str_list(val: Any) -> list[str]:
                        if not isinstance(val, list):
                            return []
                        seen: set[str] = set()
                        out: list[str] = []
                        for item in val:
                            s = str(item or "").strip()
                            if s and s not in seen:
                                seen.add(s)
                                out.append(s)
                        return out

                    raw_tm = str(raw_catch_up.get("target_mode") or "by_days")
                    target_mode = raw_tm if raw_tm in ("by_days", "by_daily_cap", "by_minutes") else "by_days"
                    raw_strat = str(raw_catch_up.get("strategy") or "smart_triage")
                    strategy = (
                        raw_strat
                        if raw_strat
                        in (
                            "smart_triage",
                            "retrievability_first",
                            "recent_first",
                            "short_ivl_first",
                            "mature_first",
                            "high_risk_first",
                            "oldest_first",
                        )
                        else "smart_triage"
                    )
                    raw_pacing = str(raw_catch_up.get("pacing") or "steady")
                    pacing = raw_pacing if raw_pacing in ("steady", "ramp_up", "front_loaded") else "steady"
                    raw_new_pol = str(raw_catch_up.get("new_cards_policy") or "pause")
                    new_policy = raw_new_pol if raw_new_pol in ("pause", "reduced", "keep") else "pause"
                    raw_dist = str(raw_catch_up.get("deck_distribution") or "proportional")
                    deck_dist = raw_dist if raw_dist in ("proportional", "balanced") else "proportional"

                    clean_catch_up: dict[str, Any] = {
                        "enabled": bool(raw_catch_up.get("enabled", False)),
                        "target_mode": target_mode,
                        "target_days": _clean_int(raw_catch_up.get("target_days"), 7, 1, 60),
                        "daily_review_cap": _clean_int(raw_catch_up.get("daily_review_cap"), 100, 10, 2000),
                        "daily_minutes_budget": _clean_int(raw_catch_up.get("daily_minutes_budget"), 35, 5, 360),
                        "seconds_per_card": _clean_int(raw_catch_up.get("seconds_per_card"), 20, 5, 120),
                        "strategy": strategy,
                        "pacing": pacing,
                        "new_cards_policy": new_policy,
                        "deck_distribution": deck_dist,
                        "included_decks": _clean_str_list(raw_catch_up.get("included_decks")),
                        "priority_decks": _clean_str_list(raw_catch_up.get("priority_decks")),
                        "include_rebound": bool(raw_catch_up.get("include_rebound", True)),
                        "lighter_weekends": bool(raw_catch_up.get("lighter_weekends", False)),
                    }
                    for date_field in ("started_day", "target_end_date"):
                        raw_d = str(raw_catch_up.get(date_field) or "").strip()
                        if len(raw_d) == 10 and raw_d[4] == "-" and raw_d[7] == "-":
                            clean_catch_up[date_field] = raw_d
                    if raw_catch_up.get("baseline_daily_target") is not None:
                        clean_catch_up["baseline_daily_target"] = _clean_int(
                            raw_catch_up.get("baseline_daily_target"), 60, 1, 2000
                        )
                    if raw_catch_up.get("allow_intensive_cram") is not None:
                        clean_catch_up["allow_intensive_cram"] = bool(raw_catch_up.get("allow_intensive_cram"))
                    routine_payload["catch_up"] = clean_catch_up
                merged_prefs["anki_routine"] = routine_payload
            else:
                merged_prefs[k] = v
        cfg["preferencias"] = merged_prefs
    repo.save_config(cfg)
    return cfg


# --- Anki: Fila, Agenda e Acervo ---

@app.get("/api/anki/queue", dependencies=[Depends(require_auth)])
def get_anki_queue(refresh: bool = False) -> dict[str, Any]:
    q = get_repo().load_anki_queue(force_refresh=refresh)
    for item in q.get("novos_pendentes") or []:
        if isinstance(item, dict) and not item.get("fingerprint"):
            item["fingerprint"] = new_card_fingerprint(item)
    return q


from backend.core.srs_engine import (
    apply_sm2_answer,
    build_effective_agenda,
    build_next_reviews_labels,
    compute_agenda_anchor_due,
    compute_answer_step_key,
    compute_overdue_days,
    current_study_day,
    dedup_pending_answers,
    seed_unmigrated_srs,
)


def _load_cards_map_cached(repo: Any, *, include_acervo: bool = False) -> dict[int, dict[str, Any]]:
    by_id: dict[int, dict[str, Any]] = {}
    if include_acervo:
        try:
            for c in repo.load_acervo(force_refresh=False) or []:
                if isinstance(c, dict) and c.get("card_id"):
                    try:
                        cid = int(c["card_id"])
                        if cid > 0:
                            by_id[cid] = c
                    except (TypeError, ValueError):
                        pass
        except Exception:
            pass
    try:
        for c in (repo.load_agenda(force_refresh=False) or {}).get("cards") or []:
            if isinstance(c, dict) and c.get("card_id"):
                try:
                    cid = int(c["card_id"])
                    if cid > 0:
                        by_id[cid] = c
                except (TypeError, ValueError):
                    pass
    except Exception:
        pass
    return by_id


@app.post("/api/anki/queue/answer", dependencies=[Depends(require_auth)])
def enqueue_anki_answer(body: AnkiAnswerIn) -> dict[str, Any]:
    repo = get_repo()
    entry = body.model_dump()
    review_day = str(entry.get("data") or "").strip() or current_study_day()
    entry["data"] = review_day
    entry["ts"] = int(time.time() * 1000)

    agenda_snapshot = repo.load_agenda(force_refresh=False) or {}
    q_preview = repo.load_anki_queue(force_refresh=False)
    srs_preview = q_preview.get("srs_state") if isinstance(q_preview.get("srs_state"), dict) else {}
    has_unmigrated = any(
        isinstance(r, dict) and r.get("card_id") and str(r.get("card_id")) not in srs_preview
        for r in (q_preview.get("respostas_pendentes") or [])
    )
    cards_map = _load_cards_map_cached(repo, include_acervo=has_unmigrated)
    if body.card_id not in cards_map:
        cards_map = _load_cards_map_cached(repo, include_acervo=True)
    card_meta = cards_map.get(body.card_id)

    def _mutate(q: dict[str, Any]) -> bool:
        srs_state = dict(q.get("srs_state") or {})
        for k_old, v_old in list(srs_state.items()):
            if isinstance(v_old, dict) and "prev" in v_old:
                srs_state[k_old] = {kk: vv for kk, vv in v_old.items() if kk != "prev"}
        existing_respostas = list(q.get("respostas_pendentes") or [])
        if existing_respostas:
            srs_state = seed_unmigrated_srs(
                srs_state,
                existing_respostas,
                cards_map,
                fallback_day=review_day,
                agenda=agenda_snapshot,
            )

        cid_key = str(body.card_id)
        prev_st = srs_state.get(cid_key)
        entry_copy = dict(entry)
        entry_copy["step_key"] = compute_answer_step_key(card_meta, prev_st)
        ov_days = compute_overdue_days(card_meta, prev_st, agenda_snapshot, review_day)
        srs_state[cid_key] = apply_sm2_answer(
            card_meta,
            prev_st,
            ease=body.ease,
            review_day=review_day,
            keep_prev=True,
            overdue_days=ov_days,
        )
        q["srs_state"] = srs_state
        existing_respostas.append(entry_copy)
        q["respostas_pendentes"] = dedup_pending_answers(existing_respostas)
        return True

    q = repo.mutate_anki_queue(_mutate)
    _invalidate_collection_index()
    st_saved = (q.get("srs_state") or {}).get(str(body.card_id))
    srs_out = None
    if isinstance(st_saved, dict):
        srs_out = {k: v for k, v in st_saved.items() if k != "prev"}
        merged_for_labels = dict(card_meta) if isinstance(card_meta, dict) else {}
        merged_for_labels.update(srs_out)
        srs_out["next_reviews"] = build_next_reviews_labels(merged_for_labels, review_day=review_day)
    return {
        "ok": True,
        "total_respostas": len(q["respostas_pendentes"]),
        "srs": srs_out,
    }


@app.post("/api/anki/undo", dependencies=[Depends(require_auth)])
def undo_anki_answer(body: AnkiAnswerUndoIn) -> dict[str, Any]:
    repo = get_repo()
    removed_holder = {"removed": False}

    def _mutate(q: dict[str, Any]) -> bool:
        respostas = list(q.get("respostas_pendentes") or [])
        for idx in range(len(respostas) - 1, -1, -1):
            item = respostas[idx]
            if not isinstance(item, dict):
                continue
            if int(item.get("card_id") or 0) != body.card_id:
                continue
            if body.ease is not None and int(item.get("ease") or 0) != body.ease:
                continue
            if body.data and str(item.get("data") or "") != body.data:
                continue
            respostas.pop(idx)
            q["respostas_pendentes"] = respostas
            srs_state = dict(q.get("srs_state") or {})
            cid_key = str(body.card_id)
            cur_st = srs_state.get(cid_key)
            if isinstance(cur_st, dict) and "prev" in cur_st:
                prev_st = cur_st.get("prev")
                if prev_st is None:
                    srs_state.pop(cid_key, None)
                elif isinstance(prev_st, dict):
                    srs_state[cid_key] = prev_st
                q["srs_state"] = srs_state
            removed_holder["removed"] = True
            return True
        return False

    q = repo.mutate_anki_queue(_mutate)
    if removed_holder["removed"]:
        _invalidate_collection_index()
    return {
        "ok": True,
        "removed": removed_holder["removed"],
        "total_respostas": len(q.get("respostas_pendentes") or []),
    }


@app.post("/api/anki/queue/edit", dependencies=[Depends(require_auth)])
def enqueue_anki_edit(body: AnkiEditIn) -> dict[str, Any]:
    try:
        repo = get_repo()
        entry = body.model_dump(exclude_none=True)
        q = repo.upsert_anki_edit(entry)
        return {"ok": True, "total_edicoes": len(q["edicoes_pendentes"])}
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/queue/new", dependencies=[Depends(require_auth)])
def enqueue_anki_new(body: AnkiNewCardsIn) -> dict[str, Any]:
    repo = get_repo()
    entries: list[dict[str, Any]] = []
    for c in body.cards:
        if isinstance(c, dict) and str(c.get("frente", "")).strip():
            entries.append(
                {
                    "frente": str(c["frente"]),
                    "verso": str(c.get("verso", "")),
                    "tags": list(c.get("tags") or []),
                    "deck": str(c.get("deck") or body.deck or "Residência Médica"),
                    "origem": str(c.get("origem", "Flashcard V4")),
                }
            )
    if not entries:
        q = repo.load_anki_queue()
        return {"ok": True, "added": 0, "total_novos": len(q.get("novos_pendentes") or [])}

    def _mutate(q: dict[str, Any]) -> bool:
        q.setdefault("novos_pendentes", []).extend(entries)
        return True

    q = repo.mutate_anki_queue(_mutate)
    return {"ok": True, "added": len(entries), "total_novos": len(q["novos_pendentes"])}


@app.post("/api/anki/queue/ack", dependencies=[Depends(require_auth)])
def ack_anki_queue_route(body: AnkiQueueAckIn) -> dict[str, Any]:
    try:
        return get_repo().ack_anki_queue(
            applied_answers=body.applied_answers,
            applied_card_ids=body.applied_card_ids,
            applied_note_ids=body.applied_note_ids,
            applied_edit_card_ids=body.applied_edit_card_ids,
            applied_new_fingerprints=body.applied_new_fingerprints,
        )
    except Exception as exc:
        _raise_domain_error(exc)


@app.get("/api/anki/agenda", dependencies=[Depends(require_auth)])
def get_anki_agenda(refresh: bool = False) -> dict[str, Any]:
    repo = get_repo()
    agenda = repo.load_agenda(force_refresh=refresh)
    queue = repo.load_anki_queue(force_refresh=refresh)
    day = current_study_day()
    base_date = str(agenda.get("agenda_data") or "").strip()
    srs_map = queue.get("srs_state") if isinstance(queue.get("srs_state"), dict) else {}
    has_unmigrated = any(
        isinstance(r, dict) and r.get("card_id") and str(r.get("card_id")) not in srs_map
        for r in (queue.get("respostas_pendentes") or [])
    )
    need_acervo = bool(
        (base_date and base_date < day)
        or has_unmigrated
        or any(isinstance(st, dict) and str(st.get("due_date") or "") <= day for st in srs_map.values())
    )
    acervo: list[dict[str, Any]] | None = None
    if need_acervo:
        try:
            acervo = repo.load_acervo(force_refresh=False)
        except Exception:
            acervo = None
    eff = build_effective_agenda(agenda, queue, acervo, study_day=day)
    _apply_saved_media_map(repo, eff.get("cards") or [])
    return eff


@app.post("/api/anki/agenda", dependencies=[Depends(require_auth)])
def save_anki_agenda(body: AnkiAgendaIn) -> dict[str, Any]:
    repo = get_repo()
    payload = body.model_dump()
    if not payload["agenda_data"]:
        payload["agenda_data"] = current_study_day()
    clean_cards: list[dict[str, Any]] = []
    for c in payload.get("cards") or []:
        if not isinstance(c, dict):
            continue
        frente = str(c.get("frente") or "")
        verso = str(c.get("verso") or "")
        if not frente.strip() and not verso.strip():
            continue
        entry: dict[str, Any] = {
            **c,
            "deck": str(c.get("deck") or "").strip(),
            "frente": frente,
            "verso": verso,
        }
        clean_cards.append(entry)
    _apply_saved_media_map(repo, clean_cards)
    payload["cards"] = clean_cards
    if payload.get("anchor_due") is None:
        derived_anchor = compute_agenda_anchor_due(payload)
        if derived_anchor is not None:
            payload["anchor_due"] = derived_anchor
    repo.save_agenda(payload)

    # Limpa entradas antigas de srs_state que já foram sincronizadas (sem resposta pendente)
    # para que a nova agenda puxada do Anki Desktop prevaleça sem conflito de reps.
    pruned_srs = 0

    def _prune_synced_srs(q: dict[str, Any]) -> bool:
        nonlocal pruned_srs
        srs_map = q.get("srs_state")
        if not isinstance(srs_map, dict) or not srs_map:
            return False
        pending_cids = {
            str(int(r["card_id"]))
            for r in (q.get("respostas_pendentes") or [])
            if isinstance(r, dict) and r.get("card_id")
        }
        next_srs = {k: v for k, v in srs_map.items() if str(k) in pending_cids}
        pruned_srs = len(srs_map) - len(next_srs)
        if pruned_srs <= 0:
            return False
        q["srs_state"] = next_srs
        return True

    try:
        repo.mutate_anki_queue(_prune_synced_srs)
    except Exception:
        pass

    return {
        "ok": True,
        "count": len(clean_cards),
        "agenda_data": payload["agenda_data"],
        "pruned_srs": pruned_srs,
    }


def _merge_card_content(orig: dict[str, Any], incoming: dict[str, Any], *, default_origem: str = "") -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if "frente" in incoming and incoming["frente"] is not None:
        patch["frente"] = str(incoming["frente"])
    if "verso" in incoming and incoming["verso"] is not None:
        patch["verso"] = str(incoming["verso"])
    if "tags" in incoming and isinstance(incoming.get("tags"), list) and (incoming.get("tags") or not orig.get("tags")):
        patch["tags"] = list(incoming["tags"])
    if incoming.get("origem"):
        patch["origem"] = str(incoming["origem"])
    elif default_origem and not orig.get("origem"):
        patch["origem"] = default_origem
    if incoming.get("rodape") is not None and incoming.get("rodape") != "":
        patch["rodape"] = str(incoming["rodape"])
    if isinstance(incoming.get("spec"), dict):
        patch["spec"] = incoming["spec"]
    if incoming.get("note_id") and not orig.get("note_id"):
        patch["note_id"] = incoming["note_id"]
    if incoming.get("card_id") and not orig.get("card_id"):
        patch["card_id"] = incoming["card_id"]
    if incoming.get("deck") and str(incoming.get("deck")).strip() and not orig.get("deck"):
        patch["deck"] = str(incoming["deck"])
    if "suspended" in incoming and incoming.get("suspended") is not None:
        patch["suspended"] = bool(incoming["suspended"])
    return merge_card_partial(orig, patch)


@app.put("/api/anki/agenda/card", dependencies=[Depends(require_auth)])
@app.post("/api/anki/agenda/card", dependencies=[Depends(require_auth)])
def save_anki_agenda_card(body: AnkiAgendaCardSaveIn) -> dict[str, Any]:
    try:
        repo = get_repo()
        target_cid = body.card_id or body.card.get("card_id")
        target_nid = body.note_id or body.card.get("note_id")
        holder: dict[str, Any] = {"card": None}

        def _safe_int(val: Any) -> int | None:
            if val is None or isinstance(val, bool) or val == "":
                return None
            try:
                return int(val)
            except (TypeError, ValueError):
                return None

        target_cid_int = _safe_int(target_cid)
        target_nid_int = _safe_int(target_nid)

        def _mutate_ag(agenda: dict[str, Any]) -> bool:
            cards = list(agenda.get("cards") or [])
            match_idx: int | None = None
            if target_cid_int is not None:
                for i, item in enumerate(cards):
                    if isinstance(item, dict) and _safe_int(item.get("card_id")) == target_cid_int:
                        match_idx = i
                        break
            if match_idx is None and target_nid_int is not None:
                for i, item in enumerate(cards):
                    if isinstance(item, dict) and _safe_int(item.get("note_id")) == target_nid_int:
                        match_idx = i
                        break
            if (
                match_idx is None
                and target_cid_int is None
                and target_nid_int is None
                and body.index is not None
                and 0 <= body.index < len(cards)
            ):
                match_idx = body.index
            if match_idx is None or not isinstance(cards[match_idx], dict):
                return False

            updated = _merge_card_content(cards[match_idx], body.card, default_origem="Reciclado V4")
            cards[match_idx] = updated
            agenda["cards"] = cards
            holder["card"] = updated
            return True

        repo.mutate_agenda(_mutate_ag)
        saved_card = holder["card"]
        nid = _safe_int((saved_card or {}).get("note_id")) or target_nid_int
        cid = _safe_int((saved_card or {}).get("card_id")) or target_cid_int

        acervo_updated = False
        acervo_holder: dict[str, Any] = {"card": None}
        if nid is not None or cid is not None:
            def _mutate_ac(acervo: list[dict[str, Any]]) -> bool:
                changed = False
                source_card = saved_card if saved_card is not None else body.card
                for i, item in enumerate(acervo):
                    if not isinstance(item, dict):
                        continue
                    item_nid = _safe_int(item.get("note_id"))
                    item_cid = _safe_int(item.get("card_id"))
                    matched = (nid is not None and item_nid == nid) or (
                        nid is None and cid is not None and item_cid == cid
                    )
                    if matched:
                        merged = _merge_card_content(item, source_card, default_origem="Reciclado V4")
                        acervo[i] = merged
                        if acervo_holder["card"] is None or (cid is not None and item_cid == cid):
                            acervo_holder["card"] = merged
                        changed = True
                return changed

            updated_acervo = repo.mutate_acervo(_mutate_ac)
            if acervo_holder["card"] is not None:
                acervo_updated = True
                _invalidate_acervo_cache(updated_acervo)

        if saved_card is None:
            if acervo_holder["card"] is not None:
                saved_card = acervo_holder["card"]
                nid = _safe_int(saved_card.get("note_id")) or nid
                cid = _safe_int(saved_card.get("card_id")) or cid
            else:
                raise HTTPException(status_code=404, detail="Card não encontrado na agenda.")

        enqueued = False
        if body.enqueue_edit and nid:
            edit_payload: dict[str, Any] = {
                "note_id": int(nid),
                "frente": saved_card["frente"],
                "verso": saved_card["verso"],
                "tipo": "v4_recycle",
            }
            if cid:
                edit_payload["card_id"] = int(cid)
            repo.upsert_anki_edit(edit_payload)
            enqueued = True

        return {
            "ok": True,
            "card": saved_card,
            "enqueued_edit": enqueued,
            "acervo_updated": acervo_updated,
        }
    except Exception as exc:
        _raise_domain_error(exc)


def _is_card_suspended(card: dict[str, Any]) -> bool:
    if "suspended" in card and card["suspended"] is not None:
        return bool(card["suspended"])
    return card.get("queue") == -1


def _build_collection_items(repo: StudyRepository, *, force_refresh: bool = False) -> list[dict[str, Any]]:
    acervo, _, _, _ = _get_acervo_bundle(force_refresh=force_refresh)
    agenda = repo.load_agenda(force_refresh=force_refresh)
    ag_cards = [c for c in (agenda.get("cards") or []) if isinstance(c, dict)]

    ag_by_cid: dict[int, dict[str, Any]] = {}
    ag_by_nid: dict[int, dict[str, Any]] = {}
    for c in ag_cards:
        if c.get("card_id"):
            ag_by_cid[int(c["card_id"])] = c
        if c.get("note_id"):
            ag_by_nid.setdefault(int(c["note_id"]), c)

    seen_cids: set[int] = set()
    seen_nids: set[int] = set()
    items: list[dict[str, Any]] = []

    for idx, raw_card in enumerate(acervo):
        if not isinstance(raw_card, dict) or is_anki_placeholder_card(raw_card):
            continue
        card = dict(raw_card)
        cid = int(card["card_id"]) if card.get("card_id") else None
        nid = int(card["note_id"]) if card.get("note_id") else None
        ag_match = (ag_by_cid.get(cid) if cid else None) or (ag_by_nid.get(nid) if nid else None)
        if ag_match:
            for meta_key in (
                "card_id",
                "note_id",
                "deck",
                "type",
                "queue",
                "due",
                "ivl",
                "interval",
                "factor",
                "ease",
                "reps",
                "lapses",
                "left",
                "deck_config",
                "next_reviews",
                "model",
            ):
                if card.get(meta_key) is None and ag_match.get(meta_key) is not None:
                    card[meta_key] = ag_match[meta_key]
            if "suspended" not in card and "suspended" in ag_match:
                card["suspended"] = bool(ag_match["suspended"])
        if isinstance(card.get("tags"), str):
            card["tags"] = normalize_anki_tags(card["tags"])
        elif not isinstance(card.get("tags"), list):
            card["tags"] = []

        if cid:
            seen_cids.add(cid)
        if nid:
            seen_nids.add(nid)
        items.append(
            {
                "index": idx,
                "in_agenda": bool(ag_match),
                "suspended": _is_card_suspended(card),
                "card": card,
            }
        )

    for ag_card in ag_cards:
        if is_anki_placeholder_card(ag_card):
            continue
        cid = int(ag_card["card_id"]) if ag_card.get("card_id") else None
        nid = int(ag_card["note_id"]) if ag_card.get("note_id") else None
        if (cid and cid in seen_cids) or (not cid and nid and nid in seen_nids):
            continue
        card = dict(ag_card)
        if isinstance(card.get("tags"), str):
            card["tags"] = normalize_anki_tags(card["tags"])
        elif not isinstance(card.get("tags"), list):
            card["tags"] = []
        items.append(
            {
                "index": None,
                "in_agenda": True,
                "suspended": _is_card_suspended(card),
                "card": card,
            }
        )

    return items


def _ensure_item_char_counts(it: dict[str, Any]) -> tuple[int, int, int]:
    if "front_len" in it and "back_len" in it and "total_len" in it:
        return int(it["front_len"]), int(it["back_len"]), int(it["total_len"])
    c = it["card"]
    f_len = len(html_to_text(str(c.get("frente", ""))))
    b_len = len(html_to_text(str(c.get("verso", ""))))
    t_len = f_len + b_len
    it["front_len"] = f_len
    it["back_len"] = b_len
    it["total_len"] = t_len
    return f_len, b_len, t_len


@app.get("/api/anki/collection", dependencies=[Depends(require_auth)])
def get_anki_collection(
    q: str = "",
    deck: str = "",
    tag: str = "",
    status: str = "all",
    quick_filter: str = "all",
    sort_by: str = "default",
    sort_dir: str = "desc",
    limit: int = Query(default=80, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    refresh: bool = False,
) -> dict[str, Any]:
    repo = get_repo()
    col_idx = _get_collection_index(repo, force_refresh=refresh)
    return col_idx.query(
        q=q,
        deck=deck,
        tag=tag,
        status=status,
        quick_filter=quick_filter,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )


@app.post("/api/anki/collection/ai-search", dependencies=[Depends(require_auth)])
def ai_search_anki_collection(
    body: AnkiCollectionAiSearchIn,
    x_gemini_keys: str = Header(default=""),
) -> dict[str, Any]:
    try:
        repo = get_repo()
        ns, _ = _current_storage_namespace()
        col_idx = _get_collection_index(repo, force_refresh=False)
        res = ai_search_collection(
            col_idx,
            body.query,
            namespace=ns,
            deck=body.deck,
            tag=body.tag,
            status=body.status,
            limit=body.limit,
            mode=body.mode,
            extra_keys=x_gemini_keys,
            router=ai_router,
        )
        return _attach_usage_telemetry(res, "anki_collection_ai_search")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/collection/snapshot", dependencies=[Depends(require_auth)])
def sync_collection_snapshot(body: AnkiCollectionSnapshotIn) -> dict[str, Any]:
    try:
        repo = get_repo()
        incoming = [c for c in body.cards if isinstance(c, dict)]
        if not incoming:
            raise ValueError("Nenhum card enviado no snapshot.")

        cleaned_incoming: list[dict[str, Any]] = []
        seen_incoming_cids: set[int] = set()
        for raw in incoming:
            if is_anki_placeholder_card(raw):
                continue
            clean_card = dict(raw)
            if "tags" in clean_card:
                clean_card["tags"] = normalize_anki_tags(clean_card.get("tags"))
            if "deck" in clean_card and clean_card["deck"]:
                clean_card["deck"] = normalize_deck_path(str(clean_card["deck"]))
            cid = int(clean_card["card_id"]) if clean_card.get("card_id") else None
            if cid:
                if cid in seen_incoming_cids:
                    continue
                seen_incoming_cids.add(cid)
            cleaned_incoming.append(clean_card)

        _apply_saved_media_map(repo, cleaned_incoming)

        if body.replace:
            updated = repo.replace_acervo(cleaned_incoming)
            _invalidate_acervo_cache(updated)
            return {
                "ok": True,
                "count": len(updated),
                "chunk_index": body.chunk_index,
                "total_chunks": body.total_chunks,
                "replaced": True,
            }

        if not cleaned_incoming:
            current = repo.load_acervo()
            return {
                "ok": True,
                "count": len(current),
                "chunk_index": body.chunk_index,
                "total_chunks": body.total_chunks,
                "replaced": False,
            }

        def _mutate_ac(acervo: list[dict[str, Any]]) -> bool:
            deduped: list[dict[str, Any]] = []
            by_cid: dict[int, int] = {}
            by_nid: dict[int, list[int]] = {}
            for c in acervo:
                if not isinstance(c, dict) or is_anki_placeholder_card(c):
                    continue
                c_cid = int(c["card_id"]) if c.get("card_id") else None
                if c_cid and c_cid in by_cid:
                    continue
                idx = len(deduped)
                deduped.append(c)
                if c_cid:
                    by_cid[c_cid] = idx
                if c.get("note_id"):
                    by_nid.setdefault(int(c["note_id"]), []).append(idx)

            acervo[:] = deduped

            for clean_card in cleaned_incoming:
                cid = int(clean_card["card_id"]) if clean_card.get("card_id") else None
                nid = int(clean_card["note_id"]) if clean_card.get("note_id") else None

                match_idx = by_cid.get(cid) if cid else None
                if match_idx is None and nid and nid in by_nid and len(by_nid[nid]) == 1 and not acervo[by_nid[nid][0]].get("card_id"):
                    match_idx = by_nid[nid][0]

                if match_idx is not None:
                    existing = acervo[match_idx]
                    merged = {**existing, **clean_card}
                    if existing.get("spec") and not clean_card.get("spec"):
                        merged["spec"] = existing["spec"]
                    if existing.get("origem") and "Reciclado" in str(existing.get("origem")):
                        merged["origem"] = existing["origem"]
                    acervo[match_idx] = merged
                else:
                    acervo.append(clean_card)
                    new_idx = len(acervo) - 1
                    if cid:
                        by_cid[cid] = new_idx
                    if nid:
                        by_nid.setdefault(nid, []).append(new_idx)
            return True

        updated = repo.mutate_acervo(_mutate_ac)
        _invalidate_acervo_cache(updated)
        return {
            "ok": True,
            "count": len(updated),
            "chunk_index": body.chunk_index,
            "total_chunks": body.total_chunks,
            "replaced": False,
        }
    except Exception as exc:
        _raise_domain_error(exc)


def _match_card_target(
    item: dict[str, Any],
    *,
    idx: int,
    target_cid: int | None,
    target_nid: int | None,
    target_idx: int | None,
) -> bool:
    if target_cid is not None and item.get("card_id") is not None:
        return int(item["card_id"]) == int(target_cid)
    if target_nid is not None and item.get("note_id") is not None:
        return int(item["note_id"]) == int(target_nid)
    if target_idx is not None and target_cid is None and target_nid is None:
        return idx == target_idx
    return False


@app.put("/api/anki/collection/card", dependencies=[Depends(require_auth)])
@app.post("/api/anki/collection/card", dependencies=[Depends(require_auth)])
def update_anki_collection_card(body: AnkiCollectionCardUpdateIn) -> dict[str, Any]:
    try:
        repo = get_repo()
        raw_card = body.card if isinstance(body.card, dict) else {}
        target_cid = body.card_id if body.card_id is not None else raw_card.get("card_id")
        target_nid = body.note_id if body.note_id is not None else raw_card.get("note_id")
        target_idx = body.index

        if target_cid is None and target_nid is None and target_idx is None:
            raise ValueError("Informe card_id, note_id ou index do card.")

        patch: dict[str, Any] = {}
        for k in ("frente", "verso", "deck", "new_deck", "tags", "suspended", "origem", "rodape", "spec"):
            val = getattr(body, k)
            if val is not None:
                patch[k] = val
            elif k in raw_card and raw_card[k] is not None:
                patch[k] = raw_card[k]

        if not patch:
            raise ValueError("Nenhum campo para atualizar foi informado.")

        # Validação fail-closed antes de qualquer escrita
        if "frente" in patch:
            patch["frente"] = validate_nonempty_front(patch["frente"])
        if "verso" in patch and not isinstance(patch["verso"], str):
            raise ValueError("Verso do card deve ser texto.")
        if "new_deck" in patch or "deck" in patch:
            raw_d = patch.get("new_deck") if "new_deck" in patch else patch.get("deck")
            norm_d = normalize_deck_path(raw_d)
            if not norm_d:
                raise ValueError("Baralho não pode ser vazio.")
            patch["deck"] = norm_d
            patch.pop("new_deck", None)
        if "tags" in patch:
            patch["tags"] = normalize_anki_tags(patch["tags"])

        note_level_patch: dict[str, Any] = {}
        for nk in ("frente", "verso", "tags", "origem", "rodape", "spec"):
            if nk in patch:
                note_level_patch[nk] = patch[nk]

        holder: dict[str, Any] = {"card": None, "acervo_updated": False, "agenda_updated": False}

        def _apply_list_mutation(cards: list[dict[str, Any]], *, allow_index: bool) -> tuple[bool, dict[str, Any] | None]:
            changed = False
            primary: dict[str, Any] | None = None
            matched_nid: int | None = int(target_nid) if target_nid is not None else None
            for i, item in enumerate(cards):
                if not isinstance(item, dict):
                    continue
                if _match_card_target(
                    item,
                    idx=i,
                    target_cid=int(target_cid) if target_cid is not None else None,
                    target_nid=int(target_nid) if target_nid is not None else None,
                    target_idx=target_idx if allow_index else None,
                ):
                    updated = merge_card_partial(item, patch)
                    cards[i] = updated
                    changed = True
                    if primary is None:
                        primary = updated
                    if updated.get("note_id") and matched_nid is None:
                        matched_nid = int(updated["note_id"])

            # Propaga alterações a nível de nota (frente/verso/tags) para cards irmãos do mesmo note_id
            if changed and matched_nid is not None and note_level_patch:
                for i, item in enumerate(cards):
                    if not isinstance(item, dict):
                        continue
                    if item.get("note_id") and int(item["note_id"]) == matched_nid:
                        if target_cid is not None and item.get("card_id") and int(item["card_id"]) == int(target_cid):
                            continue
                        cards[i] = merge_card_partial(item, note_level_patch)
            return changed, primary

        def _mutate_ac(acervo: list[dict[str, Any]]) -> bool:
            changed, primary = _apply_list_mutation(acervo, allow_index=True)
            if changed:
                holder["acervo_updated"] = True
                if primary is not None:
                    holder["card"] = primary
            return changed

        updated_acervo = repo.mutate_acervo(_mutate_ac)
        if holder["acervo_updated"]:
            _invalidate_acervo_cache(updated_acervo)

        def _mutate_ag(agenda: dict[str, Any]) -> bool:
            ag_cards = list(agenda.get("cards") or [])
            changed, primary = _apply_list_mutation(ag_cards, allow_index=False)
            if changed:
                agenda["cards"] = ag_cards
                holder["agenda_updated"] = True
                if holder["card"] is None and primary is not None:
                    holder["card"] = primary
            return changed

        repo.mutate_agenda(_mutate_ag)

        if holder["card"] is None:
            raise HTTPException(status_code=404, detail="Card não encontrado na coleção nem na agenda.")

        saved_card = holder["card"]
        eff_nid = saved_card.get("note_id") or target_nid
        eff_cid = saved_card.get("card_id") or target_cid

        enqueued = False
        total_edicoes = None
        if body.enqueue_edit and (eff_nid or eff_cid):
            edit_entry: dict[str, Any] = {"tipo": "collection_edit"}
            if eff_nid:
                edit_entry["note_id"] = int(eff_nid)
            if eff_cid:
                edit_entry["card_id"] = int(eff_cid)
            if "frente" in patch:
                edit_entry["frente"] = saved_card["frente"]
            if "verso" in patch:
                edit_entry["verso"] = saved_card["verso"]
            if "deck" in patch:
                edit_entry["new_deck"] = saved_card["deck"]
            if "tags" in patch:
                edit_entry["tags"] = list(saved_card.get("tags") or [])
            if "suspended" in patch:
                edit_entry["suspended"] = bool(saved_card.get("suspended"))
            q = repo.upsert_anki_edit(edit_entry)
            enqueued = True
            total_edicoes = len(q.get("edicoes_pendentes") or [])

        return {
            "ok": True,
            "card": saved_card,
            "acervo_updated": holder["acervo_updated"],
            "agenda_updated": holder["agenda_updated"],
            "enqueued_edit": enqueued,
            **({"total_edicoes": total_edicoes} if total_edicoes is not None else {}),
        }
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/collection/bulk", dependencies=[Depends(require_auth)])
def bulk_update_anki_collection(body: AnkiCollectionBulkIn) -> dict[str, Any]:
    try:
        repo = get_repo()
        targets: list[dict[str, int | None]] = []
        for t in body.targets:
            if t.card_id is not None or t.note_id is not None or t.index is not None:
                targets.append({"card_id": t.card_id, "note_id": t.note_id, "index": t.index})
        for cid in body.card_ids:
            targets.append({"card_id": int(cid), "note_id": None, "index": None})
        for nid in body.note_ids:
            targets.append({"card_id": None, "note_id": int(nid), "index": None})

        if not targets:
            raise ValueError("Nenhum card selecionado para ação em lote.")

        action = (body.action or "").strip().lower()
        target_deck: str | None = None
        if body.new_deck is not None or body.deck is not None or action == "move_deck":
            raw_d = body.new_deck if body.new_deck is not None else body.deck
            target_deck = normalize_deck_path(raw_d)
            if not target_deck:
                raise ValueError("Baralho de destino não pode ser vazio.")

        target_suspended: bool | None = body.suspended
        if action == "suspend":
            target_suspended = True
        elif action == "unsuspend":
            target_suspended = False

        set_tags: list[str] | None = normalize_anki_tags(body.tags) if body.tags is not None else None
        add_tags: list[str] = normalize_anki_tags(body.add_tags) if body.add_tags is not None else []
        rem_tags_lower: set[str] = (
            {t.lower() for t in normalize_anki_tags(body.remove_tags)}
            if body.remove_tags is not None
            else set()
        )

        if target_deck is None and target_suspended is None and set_tags is None and not add_tags and not rem_tags_lower:
            raise ValueError("Nenhuma alteração válida especificada para o lote.")

        def _build_card_patch(orig: dict[str, Any]) -> dict[str, Any]:
            p: dict[str, Any] = {}
            if target_deck is not None:
                p["deck"] = target_deck
            if target_suspended is not None:
                p["suspended"] = target_suspended
            if set_tags is not None:
                p["tags"] = list(set_tags)
            elif add_tags or rem_tags_lower:
                cur_tags = normalize_anki_tags(orig.get("tags"))
                kept = [t for t in cur_tags if t.lower() not in rem_tags_lower]
                p["tags"] = normalize_anki_tags([*kept, *add_tags])
            return p

        def _matches_any(item: dict[str, Any], idx: int, *, allow_index: bool) -> bool:
            return any(
                _match_card_target(
                    item,
                    idx=idx,
                    target_cid=t["card_id"],
                    target_nid=t["note_id"],
                    target_idx=t["index"] if allow_index else None,
                )
                for t in targets
            )

        updated_by_key: dict[str, dict[str, Any]] = {}
        holder: dict[str, Any] = {"acervo_updated": False, "agenda_updated": False}

        def _record_updated(card: dict[str, Any], idx: int | None) -> None:
            if card.get("card_id"):
                k = f"cid:{int(card['card_id'])}"
            elif card.get("note_id"):
                k = f"nid:{int(card['note_id'])}"
            else:
                k = f"idx:{idx}"
            updated_by_key[k] = card

        def _mutate_ac(acervo: list[dict[str, Any]]) -> bool:
            changed = False
            touched_nids: dict[int, list[str]] = {}
            for i, item in enumerate(acervo):
                if not isinstance(item, dict):
                    continue
                if _matches_any(item, i, allow_index=True):
                    p = _build_card_patch(item)
                    updated = merge_card_partial(item, p)
                    acervo[i] = updated
                    changed = True
                    _record_updated(updated, i)
                    if "tags" in p and updated.get("note_id"):
                        touched_nids[int(updated["note_id"])] = list(updated.get("tags") or [])
            if touched_nids:
                for i, item in enumerate(acervo):
                    if isinstance(item, dict) and item.get("note_id") and int(item["note_id"]) in touched_nids:
                        new_t = touched_nids[int(item["note_id"])]
                        if item.get("tags") != new_t:
                            acervo[i] = merge_card_partial(item, {"tags": new_t})
            if changed:
                holder["acervo_updated"] = True
            return changed

        updated_acervo = repo.mutate_acervo(_mutate_ac)
        if holder["acervo_updated"]:
            _invalidate_acervo_cache(updated_acervo)

        def _mutate_ag(agenda: dict[str, Any]) -> bool:
            ag_cards = list(agenda.get("cards") or [])
            changed = False
            touched_nids: dict[int, list[str]] = {}
            for i, item in enumerate(ag_cards):
                if not isinstance(item, dict):
                    continue
                if _matches_any(item, i, allow_index=False):
                    p = _build_card_patch(item)
                    updated = merge_card_partial(item, p)
                    ag_cards[i] = updated
                    changed = True
                    _record_updated(updated, None)
                    if "tags" in p and updated.get("note_id"):
                        touched_nids[int(updated["note_id"])] = list(updated.get("tags") or [])
            if touched_nids:
                for i, item in enumerate(ag_cards):
                    if isinstance(item, dict) and item.get("note_id") and int(item["note_id"]) in touched_nids:
                        new_t = touched_nids[int(item["note_id"])]
                        if item.get("tags") != new_t:
                            ag_cards[i] = merge_card_partial(item, {"tags": new_t})
            if changed:
                agenda["cards"] = ag_cards
                holder["agenda_updated"] = True
            return changed

        repo.mutate_agenda(_mutate_ag)

        updated_cards = list(updated_by_key.values())
        if not updated_cards:
            raise HTTPException(status_code=404, detail="Nenhum dos cards selecionados foi encontrado.")

        enqueued_edits = 0
        total_edicoes = None
        if body.enqueue_edit:
            edit_entries: list[dict[str, Any]] = []
            for card in updated_cards:
                nid = card.get("note_id")
                cid = card.get("card_id")
                if not nid and not cid:
                    continue
                entry: dict[str, Any] = {"tipo": "bulk_edit"}
                if nid:
                    entry["note_id"] = int(nid)
                if cid:
                    entry["card_id"] = int(cid)
                if target_deck is not None:
                    entry["new_deck"] = target_deck
                if target_suspended is not None:
                    entry["suspended"] = target_suspended
                if set_tags is not None or add_tags or rem_tags_lower:
                    entry["tags"] = list(card.get("tags") or [])
                edit_entries.append(entry)
            if edit_entries:
                q = repo.upsert_anki_edits_bulk(edit_entries)
                enqueued_edits = len(edit_entries)
                total_edicoes = len(q.get("edicoes_pendentes") or [])

        return {
            "ok": True,
            "updated_count": len(updated_cards),
            "updated_cards": updated_cards,
            "acervo_updated": holder["acervo_updated"],
            "agenda_updated": holder["agenda_updated"],
            "enqueued_edits": enqueued_edits,
            **({"total_edicoes": total_edicoes} if total_edicoes is not None else {}),
        }
    except Exception as exc:
        _raise_domain_error(exc)


@app.get("/api/anki/acervo/summary", dependencies=[Depends(require_auth)])
def acervo_summary(refresh: bool = False) -> dict[str, Any]:
    _, idx, lint, stats = _get_acervo_bundle(force_refresh=refresh)
    return {"stats": stats, "issue_counts": lint["issue_counts"], "flagged_count": lint["flagged_count"], "uses_fts5": idx.uses_fts5}


@app.get("/api/anki/acervo/search", dependencies=[Depends(require_auth)])
def acervo_search(
    q: str = "",
    filtro: str = "todos",
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    cards, idx, lint, _ = _get_acervo_bundle()
    id_to_idx = {id(c): i for i, c in enumerate(cards)}
    pool = [id_to_idx[id(c)] for c in idx.search(q, limit=max(limit, 80)) if id(c) in id_to_idx] if q.strip() else list(range(len(cards)))
    broken_ids = {i for i, rep in lint["flagged"] if "UNBALANCED_HTML" in rep["issues"]} if filtro == "html_quebrado" else set()

    items: list[dict[str, Any]] = []
    for i in pool:
        c = cards[i]
        ftxt = html_to_text(str(c.get("frente", "")))
        vtxt = html_to_text(str(c.get("verso", "")))
        tlen = len(ftxt) + len(vtxt)
        has_img = bool(extract_img_tags(str(c.get("frente", ""))) or extract_img_tags(str(c.get("verso", ""))))
        if filtro == "longos" and tlen <= 500:
            continue
        if filtro == "curtos" and tlen >= 120:
            continue
        if filtro == "com_imagem" and not has_img:
            continue
        if filtro == "sem_tags" and (c.get("tags") or []):
            continue
        if filtro == "html_quebrado" and i not in broken_ids:
            continue
        items.append({"index": i, "total_len": tlen, "has_image": has_img, "preview": ftxt[:100], "card": c})
        if len(items) >= limit:
            break
    return {"total_acervo": len(cards), "returned": len(items), "items": items}


@app.get("/api/anki/acervo/duplicates", dependencies=[Depends(require_auth)])
def acervo_duplicates(
    threshold: float = Query(default=0.85, ge=0.5, le=0.99),
    max_pairs: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    cards, _, _, _ = _get_acervo_bundle()
    pairs = find_duplicates(cards, threshold=threshold, max_pairs=max_pairs)
    enriched = [
        {
            **p,
            "preview_a": html_to_text(str(cards[p["index_a"]].get("frente", "")))[:100],
            "preview_b": html_to_text(str(cards[p["index_b"]].get("frente", "")))[:100],
        }
        for p in pairs
    ]
    return {"pairs": enriched}


@app.post("/api/anki/acervo/replace", dependencies=[Depends(require_auth)])
def acervo_replace(body: AnkiReplaceAcervoCardIn) -> dict[str, Any]:
    try:
        repo = get_repo()
        holder: dict[str, Any] = {"updated": None, "found": False}

        def _mutate_ac(cards: list[dict[str, Any]]) -> bool:
            if body.index >= len(cards):
                return False
            holder["found"] = True
            orig = cards[body.index]
            updated = _merge_card_content(orig, body.card, default_origem="Reciclado V4")
            cards[body.index] = updated
            holder["updated"] = updated
            return True

        updated_cards = repo.mutate_acervo(_mutate_ac)
        if not holder["found"]:
            raise HTTPException(status_code=404, detail="Índice de card fora do acervo.")
        updated = holder["updated"]
        _invalidate_acervo_cache(updated_cards)

        nid = updated.get("note_id")
        cid = updated.get("card_id")
        if nid is not None:
            def _mutate_ag(agenda: dict[str, Any]) -> bool:
                ag_cards = list(agenda.get("cards") or [])
                changed = False
                for i, item in enumerate(ag_cards):
                    if isinstance(item, dict) and item.get("note_id") is not None and int(item["note_id"]) == int(nid):
                        ag_cards[i] = _merge_card_content(item, updated, default_origem="Reciclado V4")
                        changed = True
                if changed:
                    agenda["cards"] = ag_cards
                return changed

            repo.mutate_agenda(_mutate_ag)

        enqueued = False
        if body.enqueue_edit and nid:
            edit_payload: dict[str, Any] = {
                "note_id": int(nid),
                "frente": updated["frente"],
                "verso": updated["verso"],
                "tipo": "v4_recycle",
            }
            if cid:
                edit_payload["card_id"] = int(cid)
            repo.upsert_anki_edit(edit_payload)
            enqueued = True
        return {"ok": True, "index": body.index, "enqueued_edit": enqueued, "card": updated}
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/acervo/import", dependencies=[Depends(require_auth)])
async def acervo_import(file: UploadFile = File(...)) -> dict[str, Any]:
    try:
        raw = await file.read()
        if not raw:
            raise ValueError("Arquivo vazio.")
        name = (file.filename or "").lower()
        if name.endswith(".apkg"):
            cards = parse_apkg_bytes(raw)
        else:
            try:
                cards = json.loads(raw.decode("utf-8"))
            except UnicodeDecodeError as exc:
                raise ValueError("Arquivo JSON deve estar codificado em UTF-8.") from exc
        if not isinstance(cards, list):
            raise ValueError("Arquivo deve conter uma lista de cards.")
        clean_cards = [c for c in cards if isinstance(c, dict)]
        get_repo().save_acervo(clean_cards)
        _invalidate_acervo_cache(clean_cards)
        return {"ok": True, "count": len(clean_cards)}
    except Exception as exc:
        _raise_domain_error(exc)


# --- Anki: IA V4 e Exportação Estrita ---

class AnkiGenerateBody(AnkiGenerateIn):
    study_mode: str = "rapida"


class AnkiOptimizeBody(AnkiOptimizeIn):
    study_mode: str = "rapida"
    prefer_openrouter: bool = False


class AnkiEditSpecBody(AnkiEditSpecIn):
    study_mode: str = "rapida"


@app.post("/api/anki/generate", dependencies=[Depends(require_auth)])
def anki_generate(body: AnkiGenerateBody, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        return _attach_usage_telemetry(generate_v4_cards(
            body.source_text,
            qtd=body.qtd,
            foco_usuario=body.foco_usuario,
            default_tag=body.default_tag,
            study_mode=getattr(body, "study_mode", "rapida") or "rapida",
            extra_keys=x_gemini_keys,
        ), "anki_generate")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/generate-question", dependencies=[Depends(require_auth)])
async def anki_generate_question(
    image: UploadFile = File(...),
    gabarito_informado: str = Form(default=""),
    foco_usuario: str = Form(default=""),
    qtd: int = Form(default=3),
    default_tag: str = Form(default=""),
    study_mode: str = Form(default="rapida"),
    respostas_json: str = Form(default="{}"),
    forcar_continuar: bool = Form(default=False),
    x_gemini_keys: str = Header(default=""),
) -> dict[str, Any]:
    try:
        raw = await image.read()
        resp_map = json.loads(respostas_json) if respostas_json.strip() else {}
        return _attach_usage_telemetry(generate_v4_from_question_image(
            raw,
            image.filename or "questao.png",
            gabarito_informado=gabarito_informado,
            foco_usuario=foco_usuario,
            qtd=qtd,
            default_tag=default_tag,
            study_mode=study_mode or "rapida",
            respostas_usuario=resp_map if isinstance(resp_map, dict) else {},
            forcar_continuar=forcar_continuar,
            extra_keys=x_gemini_keys,
        ), "anki_generate_question")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/optimize", dependencies=[Depends(require_auth)])
def anki_optimize(body: AnkiOptimizeBody, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        effective_card = dict(body.card or {})
        if body.frente and not effective_card.get("frente"):
            effective_card["frente"] = body.frente
        if body.verso and not effective_card.get("verso"):
            effective_card["verso"] = body.verso
        return _attach_usage_telemetry(optimize_v4_card(
            effective_card,
            objetivo=body.objetivo,
            instrucao_extra=body.instrucao_extra,
            instrucao_pontual=body.instrucao_pontual,
            trecho_selecionado=body.trecho_selecionado,
            study_mode=getattr(body, "study_mode", "rapida") or "rapida",
            respostas_usuario=body.respostas_usuario,
            forcar_continuar=body.forcar_continuar,
            prefer_openrouter=bool(getattr(body, "prefer_openrouter", False)),
            extra_keys=x_gemini_keys,
        ), "anki_optimize")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/edit-spec", dependencies=[Depends(require_auth)])
def anki_edit_spec(body: AnkiEditSpecBody, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        effective_card = dict(body.card or {})
        if body.frente and not effective_card.get("frente"):
            effective_card["frente"] = body.frente
        if body.verso and not effective_card.get("verso"):
            effective_card["verso"] = body.verso
        return _attach_usage_telemetry(edit_v4_card_spec(
            effective_card,
            body.instruction,
            trecho_selecionado=body.trecho_selecionado,
            instrucao_extra=body.instrucao_extra,
            study_mode=getattr(body, "study_mode", "rapida") or "rapida",
            extra_keys=x_gemini_keys,
        ), "anki_edit_spec")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/card-chat", dependencies=[Depends(require_auth)])
def anki_card_chat(body: AnkiCardChatIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        return _attach_usage_telemetry(
            chat_v4_card(
                dict(body.card_atual or {}),
                body.mensagem,
                card_original=dict(body.card_original) if isinstance(body.card_original, dict) else None,
                historico=list(body.historico or []),
                trecho_selecionado=body.trecho_selecionado,
                contexto_extra=body.contexto_extra,
                study_mode=getattr(body, "study_mode", "rapida") or "rapida",
                extra_keys=x_gemini_keys,
            ),
            "anki_card_chat",
        )
    except Exception as exc:
        _raise_domain_error(exc)


class AnkiAuditGuidelinesBody(BaseModel):
    card: dict[str, Any] = Field(default_factory=dict)
    frente: str = ""
    verso: str = ""
    deck: str = ""
    tags: Any = None
    foco_usuario: str = ""


@app.post("/api/anki/audit-guidelines", dependencies=[Depends(require_auth)])
def anki_audit_guidelines(
    body: AnkiAuditGuidelinesBody,
    x_gemini_keys: str = Header(default=""),
) -> dict[str, Any]:
    try:
        effective_card = dict(body.card or {})
        if body.frente and not effective_card.get("frente"):
            effective_card["frente"] = body.frente
        if body.verso and not effective_card.get("verso"):
            effective_card["verso"] = body.verso
        if body.deck and not effective_card.get("deck"):
            effective_card["deck"] = body.deck
        if body.tags is not None and not effective_card.get("tags"):
            effective_card["tags"] = body.tags
        return _attach_usage_telemetry(
            audit_v4_card_guidelines(
                effective_card,
                foco_usuario=body.foco_usuario,
                extra_keys=x_gemini_keys,
            ),
            "anki_audit_guidelines",
        )
    except Exception as exc:
        _raise_domain_error(exc)


class AnkiOptimizeBatchPreviewBody(BaseModel):
    cards: list[dict[str, Any]] = Field(default_factory=list)
    skip_already_v4: bool = True
    study_mode: str = "rapida"
    free_only: bool = False


@app.post("/api/anki/optimize-batch-preview", dependencies=[Depends(require_auth)])
def anki_optimize_batch_preview(
    body: AnkiOptimizeBatchPreviewBody,
    x_gemini_keys: str = Header(default=""),
) -> dict[str, Any]:
    try:
        return _attach_usage_telemetry(
            optimize_v4_cards_batch(
                list(body.cards or []),
                skip_already_v4=bool(body.skip_already_v4),
                study_mode=body.study_mode or "rapida",
                free_only=bool(getattr(body, "free_only", False)),
                extra_keys=x_gemini_keys,
            ),
            "anki_optimize_batch_preview",
        )
    except Exception as exc:
        _raise_domain_error(exc)


from pydantic import BaseModel as _SplitBaseModel, Field as _SplitField


class AnkiSplitPlanBody(_SplitBaseModel):
    card: dict[str, Any] = _SplitField(default_factory=dict)
    frente: str = ""
    verso: str = ""
    deck: str = ""
    tags: Any = None
    instrucao_extra: str = ""
    max_fragmentos: int = 4
    study_mode: str = "rapida"


@app.post("/api/anki/split/plan", dependencies=[Depends(require_auth)])
def anki_split_plan(body: AnkiSplitPlanBody, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        effective_card = dict(body.card or {})
        if body.frente and not effective_card.get("frente"):
            effective_card["frente"] = body.frente
        if body.verso and not effective_card.get("verso"):
            effective_card["verso"] = body.verso
        if body.deck and not effective_card.get("deck"):
            effective_card["deck"] = body.deck
        if body.tags is not None and not effective_card.get("tags"):
            effective_card["tags"] = body.tags
        return _attach_usage_telemetry(
            plan_v4_card_split(
                effective_card,
                instrucao_extra=body.instrucao_extra,
                max_fragmentos=body.max_fragmentos,
                study_mode=body.study_mode or "rapida",
                extra_keys=x_gemini_keys,
            ),
            "anki_split_plan",
        )
    except Exception as exc:
        _raise_domain_error(exc)


class AnkiSplitGenerateBody(_SplitBaseModel):
    card: dict[str, Any] = _SplitField(default_factory=dict)
    frente: str = ""
    verso: str = ""
    deck: str = ""
    tags: Any = None
    fragmentos: list[dict[str, Any]] = _SplitField(default_factory=list)
    study_mode: str = "rapida"


@app.post("/api/anki/split/generate", dependencies=[Depends(require_auth)])
def anki_split_generate(body: AnkiSplitGenerateBody, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        effective_card = dict(body.card or {})
        if body.frente and not effective_card.get("frente"):
            effective_card["frente"] = body.frente
        if body.verso and not effective_card.get("verso"):
            effective_card["verso"] = body.verso
        if body.deck and not effective_card.get("deck"):
            effective_card["deck"] = body.deck
        if body.tags is not None and not effective_card.get("tags"):
            effective_card["tags"] = body.tags
        return _attach_usage_telemetry(
            generate_v4_split_cards(
                effective_card,
                body.fragmentos,
                study_mode=body.study_mode or "rapida",
                extra_keys=x_gemini_keys,
            ),
            "anki_split_generate",
        )
    except Exception as exc:
        _raise_domain_error(exc)


class AnkiSplitApplyBody(_SplitBaseModel):
    card: dict[str, Any] = _SplitField(default_factory=dict)
    fragmentos: list[dict[str, Any]] = _SplitField(default_factory=list)
    acao_original: str = "suspend"
    default_deck: str = ""
    index: int | None = None


@app.post("/api/anki/split/apply", dependencies=[Depends(require_auth)])
def anki_split_apply(body: AnkiSplitApplyBody) -> dict[str, Any]:
    try:
        res = apply_v4_card_split(
            get_repo(),
            dict(body.card or {}),
            list(body.fragmentos or []),
            acao_original=body.acao_original,
            default_deck=body.default_deck,
            original_index=body.index,
        )
        if res.get("acervo_updated"):
            _invalidate_acervo_cache()
        elif res.get("agenda_updated"):
            _invalidate_collection_index()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/export", dependencies=[Depends(require_auth)])
def anki_export(body: AnkiExportIn) -> dict[str, Any]:
    return export_v4_plaintext_strict(body.cards, allow_images=body.allow_images)


# --- PDF ---

@app.post("/api/pdf/chunks", dependencies=[Depends(require_auth)])
async def pdf_chunks(
    file: UploadFile = File(...),
    max_chars: int = Form(default=2800),
    x_gemini_keys: str = Header(default=""),
) -> dict[str, Any]:
    try:
        raw = await file.read()
        cleaned = extract_document_text(file.filename or "", raw)
        chunks = segment_topic_sections(
            cleaned,
            max_chars=max(1000, min(max_chars, 2800)),
            use_ai=True,
            extra_keys=x_gemini_keys,
        )
        return {"filename": file.filename, "total_chars": len(cleaned), "chunks": chunks}
    except Exception as exc:
        _raise_domain_error(exc)


# --- Notion ---

@app.get("/api/notion/children", dependencies=[Depends(require_auth)])
def notion_children(
    page_id: str = "",
    refresh: bool = False,
    workspace: bool = False,
    x_notion_token: str = Header(default=""),
) -> dict[str, Any]:
    try:
        tok, _ = _resolve_notion_creds(x_notion_token)
        target_id = page_id.strip()
        if not target_id and not workspace:
            env_root = get_notion_root_page_id()
            if env_root:
                target_id = format_notion_id(env_root)
        elif target_id:
            target_id = format_notion_id(target_id)

        tok_hash = hashlib.sha256(tok.encode("utf-8")).hexdigest()[:16]
        cache_key = (tok_hash, target_id or "__workspace__")
        now = time.monotonic()

        if not refresh:
            with _STATE_LOCK:
                cached = _NOTION_CHILDREN_CACHE.get(cache_key)
                if cached and (now - cached[0]) < _NOTION_CHILDREN_TTL_S:
                    return copy.deepcopy(cached[1])

        data = NotionClient(token=tok).get_page_children_tree(target_id or None)
        with _STATE_LOCK:
            _NOTION_CHILDREN_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(data))
        return data
    except Exception as exc:
        _raise_domain_error(exc)


@app.get("/api/notion/search", dependencies=[Depends(require_auth)])
def notion_search(
    q: str = "",
    page_size: int = Query(default=100, ge=1, le=100),
    x_notion_token: str = Header(default=""),
) -> dict[str, Any]:
    try:
        tok, _ = _resolve_notion_creds(x_notion_token)
        return {"pages": NotionClient(token=tok).search_pages(q, page_size=page_size)}
    except Exception as exc:
        _raise_domain_error(exc)


@app.get("/api/notion/page/{page_id:path}", dependencies=[Depends(require_auth)])
def notion_read_page(
    page_id: str,
    refresh: bool = False,
    x_notion_token: str = Header(default=""),
    x_gemini_keys: str = Header(default=""),
) -> dict[str, Any]:
    try:
        tok, _ = _resolve_notion_creds(x_notion_token)
        data = NotionClient(token=tok).read_page_audited(page_id, use_cache=not refresh)
        data.pop("raw_blocks", None)
        usage_parts: list[dict[str, Any]] = []
        if data.get("media"):
            try:
                triage_res = triage_notion_images(
                    str(data.get("markdown") or ""),
                    data.get("media") or [],
                    extra_keys=x_gemini_keys,
                )
                data["markdown"] = triage_res["markdown"]
                data["media"] = triage_res["media"]
                data["image_triage"] = triage_res["triage"]
                if isinstance(triage_res.get("telemetria"), dict):
                    usage_parts.append(triage_res["telemetria"])
            except Exception as exc:
                logger.info("Triagem de imagens Notion pulada (%s).", exc)
        seg_resps: list[Any] = []
        data["sections"] = segment_topic_sections(
            str(data.get("markdown") or ""),
            max_chars=2800,
            use_ai=True,
            extra_keys=x_gemini_keys,
            usage_sink=seg_resps,
        )
        for r in seg_resps:
            usage_parts.append(_workflows_telemetry(r))
        if usage_parts:
            data["telemetria"] = _merge_telemetry_dicts(usage_parts[0], usage_parts[1:])
        return _attach_usage_telemetry(data, "notion_read_page")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/live-drafts/upload-image", dependencies=[Depends(require_auth)])
async def upload_live_draft_image(file: UploadFile = File(...)) -> dict[str, str]:
    import base64
    import io
    import os
    import uuid
    import urllib.request
    import urllib.error

    allowed_mimes = {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/webp": "webp",
    }
    content_type = (file.content_type or "").lower().split(";")[0].strip()
    if content_type not in allowed_mimes:
        raise HTTPException(status_code=400, detail="Formato não suportado. Use PNG, JPEG ou WebP.")

    raw_bytes = await file.read()
    max_bytes = 8 * 1024 * 1024
    if not raw_bytes or len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=400, detail="Imagem vazia ou maior que 8 MB.")

    ext = allowed_mimes[content_type]
    supabase_url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    supabase_key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or "").strip()

    if supabase_url and supabase_key:
        bucket = "live-images"
        filename = f"{uuid.uuid4().hex}.{ext}"
        headers_base = {
            "Authorization": f"Bearer {supabase_key}",
            "apikey": supabase_key,
        }
        try:
            req_bucket = urllib.request.Request(
                f"{supabase_url}/storage/v1/bucket",
                data=json.dumps({"id": bucket, "name": bucket, "public": True}).encode("utf-8"),
                headers={**headers_base, "Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req_bucket, timeout=5):
                    pass
            except urllib.error.HTTPError as e:
                if e.code not in (400, 409):
                    raise

            req_upload = urllib.request.Request(
                f"{supabase_url}/storage/v1/object/{bucket}/{filename}",
                data=raw_bytes,
                headers={**headers_base, "Content-Type": content_type, "x-upsert": "true"},
                method="POST",
            )
            with urllib.request.urlopen(req_upload, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    return {"url": f"{supabase_url}/storage/v1/object/public/{bucket}/{filename}"}
        except Exception:
            pass

    # Fallback seguro: comprimir/converter para Data URL compacta
    out_bytes = raw_bytes
    out_mime = "image/jpeg" if content_type == "image/jpg" else content_type
    try:
        if len(raw_bytes) > 180 * 1024:
            from PIL import Image as PILImage

            img = PILImage.open(io.BytesIO(raw_bytes))
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGBA")
                fmt = "WEBP"
                out_mime = "image/webp"
            else:
                img = img.convert("RGB")
                fmt = "WEBP"
                out_mime = "image/webp"
            max_w = 1280
            if img.width > max_w:
                ratio = max_w / float(img.width)
                img = img.resize((max_w, max(1, int(img.height * ratio))), PILImage.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format=fmt, quality=80, method=6)
            compressed = buf.getvalue()
            if len(compressed) < len(raw_bytes):
                out_bytes = compressed
    except Exception:
        pass

    b64 = base64.b64encode(out_bytes).decode("ascii")
    return {"url": f"data:{out_mime};base64,{b64}"}


@app.post("/api/notion/live-step", dependencies=[Depends(require_auth)])
def notion_live_step(body: NotionLiveStepIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        out = build_notion_live_step(
            body.current_doc,
            tema_aula=body.tema_aula,
            novo_topico=body.novo_topico,
            instrucao_extra=body.instrucao_extra,
            extra_keys=x_gemini_keys,
        )
        out["dados"].pop("api_blocks", None)
        return _attach_usage_telemetry(out, "notion_live_step")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/notion/optimize", dependencies=[Depends(require_auth)])
def notion_optimize(body: NotionOptimizeIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        out = optimize_notion_content(
            body.source_markdown,
            titulo_atual=body.titulo_atual,
            instrucao_usuario=body.instrucao_usuario,
            media_items=body.media_items,
            unsupported_blocks=body.unsupported_blocks,
            extra_keys=x_gemini_keys,
        )
        out["dados"].pop("api_blocks", None)
        return _attach_usage_telemetry(out, "notion_optimize")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/notion/generate-material", dependencies=[Depends(require_auth)])
def notion_generate_material(body: NotionMaterialIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        out = generate_notion_from_material(
            body.tema,
            material_trecho=body.material_trecho,
            instrucao_usuario=body.instrucao_usuario,
            extra_keys=x_gemini_keys,
        )
        out["dados"].pop("api_blocks", None)
        return _attach_usage_telemetry(out, "notion_generate_material")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/notion/generate-section", dependencies=[Depends(require_auth)])
def notion_generate_section(body: NotionSectionIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        return _attach_usage_telemetry(generate_notion_section(
            body.tema,
            section_title=body.section_title,
            section_text=body.section_text,
            section_index=body.section_index,
            total_sections=body.total_sections,
            instrucao_usuario=body.instrucao_usuario,
            extra_keys=x_gemini_keys,
        ), "notion_generate_section")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/notion/consolidate", dependencies=[Depends(require_auth)])
def notion_consolidate(body: NotionConsolidateIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        out = consolidate_notion_sections(
            body.tema,
            sections=body.sections,
            instrucao_usuario=body.instrucao_usuario,
            extra_keys=x_gemini_keys,
        )
        out["dados"].pop("api_blocks", None)
        return _attach_usage_telemetry(out, "notion_consolidate")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/notion/polish", dependencies=[Depends(require_auth)])
def notion_polish(body: NotionPolishIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        out = polish_and_audit_notion_doc(
            body.doc,
            foco_estetico=body.foco_estetico,
            media_items=body.media_items,
            extra_keys=x_gemini_keys,
        )
        out["dados"].pop("api_blocks", None)
        return _attach_usage_telemetry(out, "notion_polish")
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/notion/publish-new", dependencies=[Depends(require_auth)])
def notion_publish_new(
    body: NotionPublishNewIn,
    x_notion_token: str = Header(default=""),
    x_notion_parent: str = Header(default=""),
) -> dict[str, Any]:
    try:
        tok, default_parent = _resolve_notion_creds(x_notion_token, x_notion_parent)
        clean_default = format_notion_id(default_parent)
        parent_id = format_notion_id(body.parent_page_id or default_parent)
        if not parent_id:
            raise ValueError("Nenhum parent válido encontrado. Informe o ID ou URL da página-mãe no Notion ou configure NOTION_PARENT_PAGE_ID.")
        client = NotionClient(token=tok)
        raw_blocks = build_notion_blocks(body.doc.get("blocos") or [])
        resolved = _upload_extra_images(client, raw_blocks, body.extra_images)
        final_blocks = resolve_image_anchors(raw_blocks, resolved) if find_image_anchors(raw_blocks) else raw_blocks
        title = str(body.doc.get("titulo", "Resumo Médico"))
        try:
            return client.create_child_page(
                parent_id,
                title=title,
                blocks=final_blocks,
            )
        except Exception as primary_exc:
            if clean_default and clean_default != parent_id:
                return client.create_child_page(
                    clean_default,
                    title=title,
                    blocks=final_blocks,
                )
            raise primary_exc
    except Exception as exc:
        _raise_domain_error(exc)


class NotionExportPdfIn(BaseModel):
    title: str = "Resumo Médico"
    markdown: str = ""


@app.post("/api/notion/export-pdf", dependencies=[Depends(require_auth)])
def notion_export_pdf(body: NotionExportPdfIn) -> Response:
    try:
        from backend.core.notion_tools import render_notion_markdown_pdf

        title = str(body.title or "Resumo Médico").strip() or "Resumo Médico"
        pdf_bytes = render_notion_markdown_pdf(title, body.markdown or "")
        safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", title).strip("_")[:80] or "resumo"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"'},
        )
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/notion/replace", dependencies=[Depends(require_auth)])
def notion_replace(body: NotionReplaceIn, x_notion_token: str = Header(default="")) -> dict[str, Any]:
    try:
        tok, _ = _resolve_notion_creds(x_notion_token)
        clean_id = format_notion_id(body.page_id)
        client = NotionClient(token=tok)
        raw_blocks = build_notion_blocks(body.doc.get("blocos") or [])
        extra_res = _upload_extra_images(client, raw_blocks, body.extra_images)
        repo = get_repo()
        title = str(body.doc.get("titulo", "Sem título"))
        return client.replace_page_preserving_images(
            clean_id,
            raw_blocks,
            body.media_items,
            extra_resolved=extra_res,
            unsupported_blocks=body.unsupported_blocks,
            allow_drop_unsupported=body.allow_drop_unsupported,
            snapshot_callback=lambda old_blocks: repo.save_notion_snapshot(clean_id, title, old_blocks),
        )
    except Exception as exc:
        _raise_domain_error(exc)


class _LiveDraftsHub:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]]] = {}

    def subscribe(self, loop: asyncio.AbstractEventLoop, namespace: str = "root") -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=64)
        with self._lock:
            self._clients.setdefault(namespace, set()).add((loop, q))
        return q

    def unsubscribe(
        self,
        loop: asyncio.AbstractEventLoop,
        q: asyncio.Queue[str],
        namespace: str = "root",
    ) -> None:
        with self._lock:
            bucket = self._clients.get(namespace)
            if bucket is not None:
                bucket.discard((loop, q))
                if not bucket:
                    self._clients.pop(namespace, None)

    def publish(self, event: dict[str, Any], namespace: str = "root") -> None:
        payload = json.dumps(event, ensure_ascii=False)
        with self._lock:
            targets = list(self._clients.get(namespace, ()))
        for loop, q in targets:
            def _push(queue: asyncio.Queue[str] = q, data: str = payload) -> None:
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(data)
                except asyncio.QueueFull:
                    pass
            try:
                loop.call_soon_threadsafe(_push)
            except RuntimeError:
                pass


_live_drafts_hub = _LiveDraftsHub()


@app.get("/api/live-drafts/events")
async def live_drafts_events(
    token: str = Query(default=""),
    authorization: str = Header(default=""),
    x_app_password: str = Header(default=""),
) -> StreamingResponse:
    bearer = authorization
    legacy = x_app_password
    if token:
        if token.count(".") == 2 and not bearer:
            bearer = f"Bearer {token}"
        elif not legacy:
            legacy = token
    auth_ctx = await asyncio.to_thread(_authenticate_request, bearer, legacy)
    if auth_ctx is None or getattr(getattr(auth_ctx, "user", None), "is_legacy_admin", False):
        ns = "root"
    else:
        auth_email = (getattr(auth_ctx.user, "email", "") or "").strip().lower()
        auth_uid = re.sub(r"[^a-zA-Z0-9_-]", "_", str(getattr(auth_ctx.user, "user_id", "") or "").strip())
        ns = "root" if (not auth_uid or (auth_email and auth_email == _PRIMARY_OWNER_EMAIL)) else f"user:{auth_uid}"
    loop = asyncio.get_running_loop()
    queue = _live_drafts_hub.subscribe(loop, namespace=ns)

    async def event_stream():
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            _live_drafts_hub.unsubscribe(loop, queue, namespace=ns)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/notion/drafts", dependencies=[Depends(require_auth)])
def notion_list_drafts() -> dict[str, Any]:
    est = get_repo().load_estudos()
    return {"drafts": est.get("resumos_notion") or []}


@app.post("/api/notion/drafts", dependencies=[Depends(require_auth)])
def notion_save_draft(
    body: NotionDraftSaveIn,
    x_device_id: str = Header(default=""),
) -> dict[str, Any]:
    repo = get_repo()
    est = repo.load_estudos()
    now_iso = datetime.now().isoformat()
    entry: dict[str, Any] = {
        "titulo": str(body.doc.get("titulo", "Sem título")),
        "atualizado_em": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "doc": body.doc,
    }
    if body.id:
        entry["id"] = body.id
    if body.area is not None:
        entry["area"] = body.area
    if body.editor_markdown is not None:
        entry["editor_markdown"] = body.editor_markdown
    if body.structured_doc is not None:
        entry["structured_doc"] = body.structured_doc
    if body.created_at:
        entry["created_at"] = body.created_at
    entry["updated_at"] = body.updated_at or now_iso

    existing = est.get("resumos_notion") or []
    if body.id:
        drafts = [d for d in existing if d.get("id") != body.id][:49]
    else:
        drafts = [d for d in existing if d.get("titulo") != entry["titulo"]][:49]
    drafts.insert(0, entry)
    est["resumos_notion"] = drafts
    repo.save_estudos(est)
    _ns, _ = _current_storage_namespace()
    _live_drafts_hub.publish({
        "type": "draft_updated",
        "device_id": x_device_id.strip(),
        "draft": entry,
    }, namespace=_ns)
    return {"ok": True, "count": len(drafts)}


@app.delete("/api/notion/drafts/{draft_id}", dependencies=[Depends(require_auth)])
def notion_delete_draft(
    draft_id: str,
    x_device_id: str = Header(default=""),
) -> dict[str, Any]:
    repo = get_repo()
    est = repo.load_estudos()
    existing = est.get("resumos_notion") or []
    drafts = [d for d in existing if d.get("id") != draft_id and d.get("titulo") != draft_id]
    est["resumos_notion"] = drafts
    repo.save_estudos(est)
    _ns, _ = _current_storage_namespace()
    _live_drafts_hub.publish({
        "type": "draft_deleted",
        "device_id": x_device_id.strip(),
        "id": draft_id,
    }, namespace=_ns)
    return {"ok": True, "count": len(drafts)}



class MedicalImageSearchReq(BaseModel):
    frente: str = ""
    verso: str = ""
    query: str = ""
    limit: int = 24
    lang: str = "auto"
    source: str = "auto"
    verify: bool = True
    exclude_terms: list[str] = Field(default_factory=list)


class MedicalImageApplyReq(BaseModel):
    frente: str = ""
    verso: str = ""
    image_url: str
    thumb_url: str = ""
    page_url: str = ""
    title: str = ""
    source: str = ""
    caption: str = ""
    placement: str = "auto"  # auto | front | back_top | back_bottom
    instruction: str = ""
    tags: list[str] = Field(default_factory=list)
    save_to_library: bool = True


class MedicalImageImportUrlReq(BaseModel):
    image_url: str


class MedicalImageBatchCardIn(BaseModel):
    id: str
    frente: str = ""
    verso: str = ""


class MedicalImageBatchTriageReq(BaseModel):
    cards: list[MedicalImageBatchCardIn] = Field(default_factory=list)


class MedicalImageLibrarySearchReq(BaseModel):
    query: str = ""
    frente: str = ""
    verso: str = ""
    limit: int = 40


def _make_quick_text_ai_call(*, max_output_tokens: int = 1600):
    import inspect
    from backend.core.ai_router import AIRouter

    router = AIRouter()

    def _call(prompt: str) -> str:
        for method_name in ("generate_text", "call_text", "complete_text", "generate"):
            fn = getattr(router, method_name, None)
            if callable(fn):
                sig = inspect.signature(fn)
                kw: dict[str, Any] = {}
                if "task_profile" in sig.parameters:
                    kw["task_profile"] = "mechanical_fast"
                if "fast" in sig.parameters:
                    kw["fast"] = True
                if "temperature" in sig.parameters:
                    kw["temperature"] = 0.0
                if "max_output_tokens" in sig.parameters:
                    kw["max_output_tokens"] = max_output_tokens
                if "response_mime_type" in sig.parameters:
                    kw["response_mime_type"] = "application/json"
                if "timeout_s" in sig.parameters:
                    kw["timeout_s"] = 16.0
                res = fn(prompt, **kw)
                if hasattr(res, "text"):
                    return str(res.text or "")
                if isinstance(res, tuple):
                    return str(res[0] or "")
                if isinstance(res, dict):
                    return str(res.get("text") or res.get("raw") or "")
                return str(res or "")
        return ""

    return _call


def _make_quick_vision_ai_call():
    from backend.core.ai_router import AIRouter

    router = AIRouter()

    def _call(parts: list[Any]) -> str:
        try:
            from google.genai import types as genai_types
        except Exception:
            genai_types = None

        formatted_parts: list[Any] = []
        for p in parts:
            if isinstance(p, dict) and "mime_type" in p and "data" in p:
                if genai_types is not None and hasattr(genai_types.Part, "from_bytes"):
                    formatted_parts.append(
                        genai_types.Part.from_bytes(
                            data=bytes(p["data"]),
                            mime_type=str(p["mime_type"] or "image/jpeg"),
                        )
                    )
                else:
                    formatted_parts.append(p)
            else:
                formatted_parts.append(p)

        res = router.generate(
            formatted_parts,
            task_profile="mechanical_fast",
            prefer_openrouter=False,
            use_openrouter=False,
            fast=True,
            temperature=0.0,
            max_output_tokens=1100,
            response_mime_type="application/json",
            timeout_s=13.0,
            gemini_budget_s=15.0,
        )
        return str(getattr(res, "text", "") or "")

    return _call


@app.post("/api/anki/medical-images/search", dependencies=[Depends(require_auth)])
def anki_medical_images_search(req: MedicalImageSearchReq) -> dict[str, Any]:
    from backend.core.medical_images import search_medical_images

    return search_medical_images(
        frente=req.frente,
        verso=req.verso,
        query=req.query,
        ai_call=_make_quick_text_ai_call(),
        limit=max(2, min(int(req.limit or 24), 24)),
        lang=req.lang,
        source=req.source,
        verify=bool(req.verify),
        vision_call=_make_quick_vision_ai_call() if req.verify else None,
        exclude_terms=list(req.exclude_terms or []),
    )


@app.post("/api/anki/medical-images/apply", dependencies=[Depends(require_auth)])
def anki_medical_images_apply(req: MedicalImageApplyReq) -> dict[str, Any]:
    from backend.core.medical_images import _extract_card_topic_chips, place_image_in_card

    if not (req.image_url or "").strip():
        raise HTTPException(status_code=400, detail="URL da imagem é obrigatória.")
    res = place_image_in_card(
        frente=req.frente,
        verso=req.verso,
        image_url=req.image_url,
        caption=req.caption,
        placement=req.placement,
        instruction=req.instruction,
        ai_call=_make_quick_text_ai_call(),
        thumb_url=req.thumb_url,
        page_url=req.page_url,
    )
    if req.save_to_library and res.get("image_url"):
        try:
            repo = get_repo()
            if hasattr(repo, "record_medical_image_library_item"):
                topic, _ = _extract_card_topic_chips(req.frente, req.verso)
                repo.record_medical_image_library_item(
                    {
                        "image_url": res["image_url"],
                        "thumb_url": res["image_url"],
                        "title": req.title or req.caption or topic or "Imagem médica",
                        "caption": req.caption,
                        "source": req.source or "Meu Acervo",
                        "tags": list(req.tags or []),
                        "card_topic": topic,
                    }
                )
        except Exception:
            pass
    return res


@app.post("/api/anki/medical-images/import-url", dependencies=[Depends(require_auth)])
def anki_medical_images_import_url(req: MedicalImageImportUrlReq) -> dict[str, Any]:
    from backend.core.medical_images import import_image_from_url

    try:
        return import_image_from_url(req.image_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/anki/medical-images/batch-triage", dependencies=[Depends(require_auth)])
def anki_medical_images_batch_triage(req: MedicalImageBatchTriageReq) -> dict[str, Any]:
    from backend.core.medical_images import triage_batch_cards_for_images

    items = triage_batch_cards_for_images(
        [c.model_dump() for c in req.cards],
        ai_call=_make_quick_text_ai_call(max_output_tokens=2800),
    )
    return {"items": items}


@app.post("/api/anki/medical-images/library/search", dependencies=[Depends(require_auth)])
def anki_medical_images_library_search(req: MedicalImageLibrarySearchReq) -> dict[str, Any]:
    from backend.core.medical_images import extract_seed_library_from_cards, filter_and_rank_library_items

    repo = get_repo()
    items = repo.load_medical_image_library() if hasattr(repo, "load_medical_image_library") else []
    if not items:
        try:
            seed_cards: list[dict[str, Any]] = []
            ag = repo.load_agenda()
            if isinstance(ag, dict):
                seed_cards.extend(list(ag.get("cards") or []))
            ac = repo.load_acervo()
            if isinstance(ac, list):
                seed_cards.extend(ac[-250:])
            seeded = extract_seed_library_from_cards(seed_cards, max_items=100)
            if seeded:
                items = seeded
                if hasattr(repo, "save_medical_image_library"):
                    try:
                        repo.save_medical_image_library(seeded, raise_on_conflict=False)
                    except Exception:
                        pass
        except Exception:
            pass

    filtered = filter_and_rank_library_items(
        items,
        query=req.query,
        frente=req.frente,
        verso=req.verso,
        limit=max(4, min(int(req.limit or 40), 80)),
    )
    return {"items": filtered, "total": len(items)}


@app.delete("/api/anki/medical-images/library/{item_id}", dependencies=[Depends(require_auth)])
def anki_medical_images_library_delete(item_id: str) -> dict[str, Any]:
    repo = get_repo()
    if hasattr(repo, "delete_medical_image_library_item"):
        remaining = repo.delete_medical_image_library_item(item_id)
        return {"ok": True, "total": len(remaining)}
    return {"ok": False, "total": 0}



@app.post("/api/anki/media/restore-apkg", dependencies=[Depends(require_auth)])
async def anki_restore_apkg_media(
    file: UploadFile = File(...),
    dry_run: bool = True,
) -> dict[str, Any]:
    from backend.core.medical_images import restore_apkg_media

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Arquivo vazio.")
    if len(raw) > 120 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Arquivo maior que 120 MB.")

    repo = get_repo()
    res = restore_apkg_media(raw, repo, dry_run=dry_run)
    if not dry_run and res.get("updated_acervo"):
        _invalidate_acervo_cache()
    res.pop("updated_acervo", None)
    return res



class MediaBatchFileItem(BaseModel):
    filename: str
    base64: str


class MediaRestoreBatchReq(BaseModel):
    files: list[MediaBatchFileItem]


@app.get("/api/anki/media/missing", dependencies=[Depends(require_auth)])
def anki_list_missing_media() -> dict[str, Any]:
    from backend.core.medical_images import list_missing_local_media

    res = list_missing_local_media(get_repo())
    if res.get("repaired_from_cache", 0) > 0:
        _invalidate_acervo_cache()
    return res


@app.post("/api/anki/media/restore-batch", dependencies=[Depends(require_auth)])
def anki_restore_media_batch(req: MediaRestoreBatchReq) -> dict[str, Any]:
    from backend.core.medical_images import restore_media_batch

    res = restore_media_batch([f.model_dump() for f in req.files], get_repo())
    if res.get("cards_acervo", 0) > 0:
        _invalidate_acervo_cache()
    return res



@app.post("/api/anki/medical-images/upload", dependencies=[Depends(require_auth)])
async def anki_medical_image_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    from backend.core.medical_images import upload_pasted_image_to_supabase

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Imagem vazia.")
    if len(raw) > 12 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Imagem maior que 12 MB.")
    url = upload_pasted_image_to_supabase(raw, file.content_type or "image/png")
    if not url:
        raise HTTPException(status_code=500, detail="Falha ao salvar imagem no Supabase.")
    return {"image_url": url}


# --- Frontend React SPA (servido pelo próprio FastAPI no Render) ---
_FRONTEND_DIST = (Path(__file__).resolve().parent.parent / "frontend" / "dist").resolve()
if (_FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_FRONTEND_DIST / "assets")), name="assets")


_MEDIA_FILE_EXTS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".svg",
    ".bmp",
    ".ico",
    ".avif",
    ".mp3",
    ".wav",
    ".ogg",
    ".m4a",
    ".mp4",
)


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Endpoint não encontrado.")
    if not _FRONTEND_DIST.is_dir():
        raise HTTPException(status_code=404, detail="Frontend não compilado (rode npm run build em frontend/).")
    candidate = (_FRONTEND_DIST / full_path).resolve()
    if full_path and str(candidate).startswith(str(_FRONTEND_DIST)) and candidate.is_file():
        return FileResponse(str(candidate))
    if full_path and full_path.lower().endswith(_MEDIA_FILE_EXTS):
        raise HTTPException(status_code=404, detail="Arquivo de mídia não encontrado.")
    return FileResponse(str(_FRONTEND_DIST / "index.html"))
