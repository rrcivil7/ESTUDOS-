"""API FastAPI da migracao-v2: núcleo fail-closed exposto para o frontend React/PWA."""
import base64
from datetime import date, datetime
import hmac
import json
import os
import threading
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import logging
from pathlib import Path

from backend.core.ai_router import AVAILABLE_MODELS, MODEL_CASCADE, AIRouterError, router as ai_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
from backend.core.anki_client import parse_apkg_bytes
from backend.core.anki_tools import AnkiSearchIndex, find_duplicates, lint_acervo
from backend.core.anki_v4_compiler import export_v4_plaintext_strict, extract_img_tags
from backend.core.config import (
    get_anki_connect_url,
    get_app_password,
    get_gemini_keys,
    get_github_config,
    get_notion_config,
    get_storage_mode,
)
from backend.core.notion_client import (
    DEFAULT_MAX_IMAGE_BYTES,
    NotionAPIError,
    NotionClient,
    UnsupportedNotionBlocksError,
)
from backend.core.notion_tools import (
    build_image_block,
    build_notion_blocks,
    find_image_anchors,
    format_notion_id,
    resolve_image_anchors,
)
from backend.core.storage import StudyRepository, create_default_repository, new_card_fingerprint
from backend.core.study_math import compute_acervo_stats
from backend.core.text_tools import chunk_text_by_headings, extract_clean_pdf, html_to_text
from backend.core.workflows import (
    build_notion_live_step,
    edit_v4_card_spec,
    generate_notion_from_material,
    generate_v4_cards,
    generate_v4_from_question_image,
    optimize_notion_content,
    optimize_v4_card,
    polish_and_audit_notion_doc,
)
from backend.schemas import (
    AnkiAgendaCardSaveIn,
    AnkiAgendaIn,
    AnkiAnswerIn,
    AnkiAnswerUndoIn,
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
    NotionDraftSaveIn,
    NotionLiveStepIn,
    NotionMaterialIn,
    NotionOptimizeIn,
    NotionPolishIn,
    NotionPublishNewIn,
    NotionReplaceIn,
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
_REPO: StudyRepository | None = None
_MIGRATION_INFO: dict[str, Any] = {}
_ACERVO_CACHE: list[dict[str, Any]] | None = None
_ACERVO_INDEX: AnkiSearchIndex | None = None
_ACERVO_LINT: dict[str, Any] | None = None
_ACERVO_STATS: dict[str, Any] | None = None


def reset_runtime_state(repo: StudyRepository | None = None) -> None:
    """Usado em testes para injetar repositório isolado."""
    global _REPO, _MIGRATION_INFO, _ACERVO_CACHE, _ACERVO_INDEX, _ACERVO_LINT, _ACERVO_STATS
    with _STATE_LOCK:
        if _ACERVO_INDEX is not None:
            try:
                _ACERVO_INDEX.close()
            except Exception:
                pass
        _REPO = repo
        _MIGRATION_INFO = {}
        _ACERVO_CACHE = None
        _ACERVO_INDEX = None
        _ACERVO_LINT = None
        _ACERVO_STATS = None


def get_repo() -> StudyRepository:
    global _REPO, _MIGRATION_INFO
    with _STATE_LOCK:
        if _REPO is None:
            _REPO = create_default_repository()
            try:
                _MIGRATION_INFO = _REPO.migrate_from_legacy_if_needed()
            except Exception as exc:
                _MIGRATION_INFO = {"migrated": False, "error": str(exc)}
        return _REPO


def _get_acervo_bundle(*, force_refresh: bool = False) -> tuple[list[dict[str, Any]], AnkiSearchIndex, dict[str, Any], dict[str, Any]]:
    global _ACERVO_CACHE, _ACERVO_INDEX, _ACERVO_LINT, _ACERVO_STATS
    with _STATE_LOCK:
        if force_refresh or _ACERVO_CACHE is None:
            cards = get_repo().load_acervo(force_refresh=force_refresh)
            if _ACERVO_INDEX is not None:
                try:
                    _ACERVO_INDEX.close()
                except Exception:
                    pass
            _ACERVO_CACHE = cards
            _ACERVO_INDEX = AnkiSearchIndex(cards)
            _ACERVO_LINT = lint_acervo(cards)
            _ACERVO_STATS = compute_acervo_stats(cards)
        return _ACERVO_CACHE, _ACERVO_INDEX, _ACERVO_LINT, _ACERVO_STATS


def _invalidate_acervo_cache(new_cards: list[dict[str, Any]] | None = None) -> None:
    global _ACERVO_CACHE, _ACERVO_INDEX, _ACERVO_LINT, _ACERVO_STATS
    with _STATE_LOCK:
        if _ACERVO_INDEX is not None:
            try:
                _ACERVO_INDEX.close()
            except Exception:
                pass
        _ACERVO_CACHE = new_cards
        _ACERVO_INDEX = None
        _ACERVO_LINT = None
        _ACERVO_STATS = None


def require_auth(x_app_password: str = Header(default="")) -> None:
    expected = get_app_password()
    if not expected:
        return
    if not x_app_password or not hmac.compare_digest(x_app_password.strip(), expected):
        raise HTTPException(status_code=401, detail="Senha inválida ou ausente.")


def _resolve_notion_creds(x_notion_token: str = "", x_notion_parent: str = "") -> tuple[str, str]:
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
        status_map = {"auth_error": 401, "rate_limit": 429, "client_error": 400, "model_404": 502}
        raise HTTPException(status_code=status_map.get(exc.kind, 503), detail=str(exc)) from exc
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

@app.get("/api/health")
def health() -> dict[str, Any]:
    pool = get_gemini_keys()
    snap = ai_router.get_health_snapshot(pool)
    active_keys = sum(1 for k in snap["keys"] if k["state"] == "active")
    return {
        "status": "ok",
        "storage_mode": get_storage_mode(),
        "auth_required": bool(get_app_password()),
        "gemini_keys_total": len(pool),
        "gemini_keys_active": active_keys,
        "ai": snap,
    }


@app.post("/api/auth/check")
def auth_check(body: AuthCheckIn) -> dict[str, bool]:
    expected = get_app_password()
    if not expected:
        return {"ok": True}
    if not hmac.compare_digest(body.password.strip(), expected):
        raise HTTPException(status_code=401, detail="Senha incorreta.")
    return {"ok": True}


# --- Sistema e Config ---

@app.get("/api/system/status", dependencies=[Depends(require_auth)])
def system_status(
    x_gemini_keys: str = Header(default=""),
    x_notion_token: str = Header(default=""),
    x_notion_parent: str = Header(default=""),
) -> dict[str, Any]:
    repo = get_repo()
    pool = get_gemini_keys(x_gemini_keys)
    ntok, nparent = _resolve_notion_creds(x_notion_token, x_notion_parent)
    q = repo.load_anki_queue()
    _, gh_repo, gh_branch = get_github_config()
    return {
        "ai": ai_router.get_health_snapshot(pool),
        "available_models": MODEL_CASCADE,
        "storage": {
            "mode": get_storage_mode(),
            "repo": gh_repo if get_storage_mode() == "github" else "",
            "branch": gh_branch if get_storage_mode() == "github" else ".local_data",
            "migration": _MIGRATION_INFO,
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
    ai_router.reset_health()
    return {"ok": True}


@app.post("/api/system/test-notion", dependencies=[Depends(require_auth)])
def test_notion(x_notion_token: str = Header(default="")) -> dict[str, Any]:
    tok, _ = _resolve_notion_creds(x_notion_token)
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
                merged_prefs["anki_routine"] = {
                    "global_default": global_def,
                    "by_deck": clean_by_deck,
                    "order_mode": order_mode,
                    "review_order": review_order,
                }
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


@app.post("/api/anki/queue/answer", dependencies=[Depends(require_auth)])
def enqueue_anki_answer(body: AnkiAnswerIn) -> dict[str, Any]:
    repo = get_repo()
    entry = body.model_dump()
    if not entry["data"]:
        entry["data"] = date.today().isoformat()

    def _mutate(q: dict[str, Any]) -> bool:
        q.setdefault("respostas_pendentes", []).append(entry)
        return True

    q = repo.mutate_anki_queue(_mutate)
    return {"ok": True, "total_respostas": len(q["respostas_pendentes"])}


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
            removed_holder["removed"] = True
            return True
        return False

    q = repo.mutate_anki_queue(_mutate)
    return {
        "ok": True,
        "removed": removed_holder["removed"],
        "total_respostas": len(q.get("respostas_pendentes") or []),
    }


@app.post("/api/anki/queue/edit", dependencies=[Depends(require_auth)])
def enqueue_anki_edit(body: AnkiEditIn) -> dict[str, Any]:
    repo = get_repo()
    entry = body.model_dump()
    q = repo.upsert_anki_edit(entry)
    return {"ok": True, "total_edicoes": len(q["edicoes_pendentes"])}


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
            applied_new_fingerprints=body.applied_new_fingerprints,
        )
    except Exception as exc:
        _raise_domain_error(exc)


@app.get("/api/anki/agenda", dependencies=[Depends(require_auth)])
def get_anki_agenda(refresh: bool = False) -> dict[str, Any]:
    return get_repo().load_agenda(force_refresh=refresh)


@app.post("/api/anki/agenda", dependencies=[Depends(require_auth)])
def save_anki_agenda(body: AnkiAgendaIn) -> dict[str, Any]:
    payload = body.model_dump()
    if not payload["agenda_data"]:
        payload["agenda_data"] = date.today().isoformat()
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
    payload["cards"] = clean_cards
    get_repo().save_agenda(payload)
    return {"ok": True, "count": len(clean_cards), "agenda_data": payload["agenda_data"]}


def _merge_card_content(orig: dict[str, Any], incoming: dict[str, Any], *, default_origem: str = "") -> dict[str, Any]:
    merged = dict(orig)
    merged["frente"] = str(incoming.get("frente", orig.get("frente", "")))
    merged["verso"] = str(incoming.get("verso", orig.get("verso", "")))
    if "tags" in incoming and isinstance(incoming.get("tags"), list) and (incoming.get("tags") or not orig.get("tags")):
        merged["tags"] = list(incoming["tags"])
    elif "tags" not in merged and isinstance(orig.get("tags"), list):
        merged["tags"] = list(orig["tags"])
    if incoming.get("origem"):
        merged["origem"] = str(incoming["origem"])
    elif default_origem and not merged.get("origem"):
        merged["origem"] = default_origem
    if incoming.get("rodape"):
        merged["rodape"] = str(incoming["rodape"])
    if isinstance(incoming.get("spec"), dict):
        merged["spec"] = incoming["spec"]
    for key in ("note_id", "card_id", "deck"):
        if incoming.get(key) and not merged.get(key):
            merged[key] = incoming[key]
    return merged


@app.put("/api/anki/agenda/card", dependencies=[Depends(require_auth)])
@app.post("/api/anki/agenda/card", dependencies=[Depends(require_auth)])
def save_anki_agenda_card(body: AnkiAgendaCardSaveIn) -> dict[str, Any]:
    repo = get_repo()
    target_cid = body.card_id or body.card.get("card_id")
    target_nid = body.note_id or body.card.get("note_id")
    holder: dict[str, Any] = {"card": None}

    def _mutate_ag(agenda: dict[str, Any]) -> bool:
        cards = list(agenda.get("cards") or [])
        match_idx: int | None = None
        if target_cid is not None:
            for i, item in enumerate(cards):
                if isinstance(item, dict) and item.get("card_id") is not None and int(item["card_id"]) == int(target_cid):
                    match_idx = i
                    break
        if match_idx is None and target_nid is not None:
            for i, item in enumerate(cards):
                if isinstance(item, dict) and item.get("note_id") is not None and int(item["note_id"]) == int(target_nid):
                    match_idx = i
                    break
        if match_idx is None and body.index is not None and 0 <= body.index < len(cards):
            match_idx = body.index
        if match_idx is None or not isinstance(cards[match_idx], dict):
            return False

        updated = _merge_card_content(cards[match_idx], body.card, default_origem="Reciclado V4")
        cards[match_idx] = updated
        agenda["cards"] = cards
        holder["card"] = updated
        return True

    repo.mutate_agenda(_mutate_ag)
    if holder["card"] is None:
        raise HTTPException(status_code=404, detail="Card não encontrado na agenda.")

    saved_card = holder["card"]
    nid = saved_card.get("note_id") or target_nid

    acervo_updated = False
    if nid is not None:
        def _mutate_ac(acervo: list[dict[str, Any]]) -> bool:
            changed = False
            for i, item in enumerate(acervo):
                if isinstance(item, dict) and item.get("note_id") is not None and int(item["note_id"]) == int(nid):
                    acervo[i] = _merge_card_content(item, saved_card, default_origem="Reciclado V4")
                    changed = True
            return changed

        updated_acervo = repo.mutate_acervo(_mutate_ac)
        acervo_updated = any(
            isinstance(it, dict) and it.get("note_id") is not None and int(it["note_id"]) == int(nid)
            and str(it.get("frente", "")) == saved_card["frente"]
            for it in updated_acervo
        )
        if acervo_updated:
            _invalidate_acervo_cache(updated_acervo)

    enqueued = False
    if body.enqueue_edit and nid:
        repo.upsert_anki_edit(
            {
                "note_id": int(nid),
                "frente": saved_card["frente"],
                "verso": saved_card["verso"],
                "tipo": "v4_recycle",
            }
        )
        enqueued = True

    return {
        "ok": True,
        "card": saved_card,
        "enqueued_edit": enqueued,
        "acervo_updated": acervo_updated,
    }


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
        repo.upsert_anki_edit(
            {"note_id": int(nid), "frente": updated["frente"], "verso": updated["verso"], "tipo": "v4_recycle"}
        )
        enqueued = True
    return {"ok": True, "index": body.index, "enqueued_edit": enqueued, "card": updated}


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

@app.post("/api/anki/generate", dependencies=[Depends(require_auth)])
def anki_generate(body: AnkiGenerateIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        return generate_v4_cards(
            body.source_text,
            qtd=body.qtd,
            foco_usuario=body.foco_usuario,
            default_tag=body.default_tag,
            extra_keys=x_gemini_keys,
        )
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/generate-question", dependencies=[Depends(require_auth)])
async def anki_generate_question(
    image: UploadFile = File(...),
    gabarito_informado: str = Form(default=""),
    foco_usuario: str = Form(default=""),
    qtd: int = Form(default=3),
    default_tag: str = Form(default=""),
    respostas_json: str = Form(default="{}"),
    forcar_continuar: bool = Form(default=False),
    x_gemini_keys: str = Header(default=""),
) -> dict[str, Any]:
    try:
        raw = await image.read()
        resp_map = json.loads(respostas_json) if respostas_json.strip() else {}
        return generate_v4_from_question_image(
            raw,
            image.filename or "questao.png",
            gabarito_informado=gabarito_informado,
            foco_usuario=foco_usuario,
            qtd=qtd,
            default_tag=default_tag,
            respostas_usuario=resp_map if isinstance(resp_map, dict) else {},
            forcar_continuar=forcar_continuar,
            extra_keys=x_gemini_keys,
        )
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/optimize", dependencies=[Depends(require_auth)])
def anki_optimize(body: AnkiOptimizeIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        effective_card = dict(body.card or {})
        if body.frente and not effective_card.get("frente"):
            effective_card["frente"] = body.frente
        if body.verso and not effective_card.get("verso"):
            effective_card["verso"] = body.verso
        return optimize_v4_card(
            effective_card,
            objetivo=body.objetivo,
            instrucao_extra=body.instrucao_extra,
            instrucao_pontual=body.instrucao_pontual,
            trecho_selecionado=body.trecho_selecionado,
            respostas_usuario=body.respostas_usuario,
            forcar_continuar=body.forcar_continuar,
            extra_keys=x_gemini_keys,
        )
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/edit-spec", dependencies=[Depends(require_auth)])
def anki_edit_spec(body: AnkiEditSpecIn, x_gemini_keys: str = Header(default="")) -> dict[str, Any]:
    try:
        effective_card = dict(body.card or {})
        if body.frente and not effective_card.get("frente"):
            effective_card["frente"] = body.frente
        if body.verso and not effective_card.get("verso"):
            effective_card["verso"] = body.verso
        return edit_v4_card_spec(
            effective_card,
            body.instruction,
            trecho_selecionado=body.trecho_selecionado,
            instrucao_extra=body.instrucao_extra,
            extra_keys=x_gemini_keys,
        )
    except Exception as exc:
        _raise_domain_error(exc)


@app.post("/api/anki/export", dependencies=[Depends(require_auth)])
def anki_export(body: AnkiExportIn) -> dict[str, Any]:
    return export_v4_plaintext_strict(body.cards, allow_images=body.allow_images)


# --- PDF ---

@app.post("/api/pdf/chunks", dependencies=[Depends(require_auth)])
async def pdf_chunks(file: UploadFile = File(...), max_chars: int = Form(default=9500)) -> dict[str, Any]:
    try:
        raw = await file.read()
        cleaned = extract_clean_pdf(raw)
        chunks = chunk_text_by_headings(cleaned, max_chars=max(1000, min(max_chars, 25000)))
        return {"filename": file.filename, "total_chars": len(cleaned), "chunks": chunks}
    except Exception as exc:
        _raise_domain_error(exc)


# --- Notion ---

@app.get("/api/notion/search", dependencies=[Depends(require_auth)])
def notion_search(
    q: str = "",
    page_size: int = Query(default=30, ge=1, le=100),
    x_notion_token: str = Header(default=""),
) -> dict[str, Any]:
    try:
        tok, _ = _resolve_notion_creds(x_notion_token)
        return {"pages": NotionClient(token=tok).search_pages(q, page_size=page_size)}
    except Exception as exc:
        _raise_domain_error(exc)


@app.get("/api/notion/page/{page_id:path}", dependencies=[Depends(require_auth)])
def notion_read_page(page_id: str, x_notion_token: str = Header(default="")) -> dict[str, Any]:
    try:
        tok, _ = _resolve_notion_creds(x_notion_token)
        data = NotionClient(token=tok).read_page_audited(page_id)
        data.pop("raw_blocks", None)
        return data
    except Exception as exc:
        _raise_domain_error(exc)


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
        return out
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
        return out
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
        return out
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
        return out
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
        parent_id = format_notion_id(body.parent_page_id or default_parent)
        if not parent_id:
            raise ValueError("Informe o ID ou URL da página-mãe no Notion.")
        client = NotionClient(token=tok)
        raw_blocks = build_notion_blocks(body.doc.get("blocos") or [])
        resolved = _upload_extra_images(client, raw_blocks, body.extra_images)
        final_blocks = resolve_image_anchors(raw_blocks, resolved) if find_image_anchors(raw_blocks) else raw_blocks
        return client.create_child_page(
            parent_id,
            title=str(body.doc.get("titulo", "Resumo Médico")),
            blocks=final_blocks,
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


@app.get("/api/notion/drafts", dependencies=[Depends(require_auth)])
def notion_list_drafts() -> dict[str, Any]:
    est = get_repo().load_estudos()
    return {"drafts": est.get("resumos_notion") or []}


@app.post("/api/notion/drafts", dependencies=[Depends(require_auth)])
def notion_save_draft(body: NotionDraftSaveIn) -> dict[str, Any]:
    repo = get_repo()
    est = repo.load_estudos()
    entry = {
        "titulo": str(body.doc.get("titulo", "Sem título")),
        "atualizado_em": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "doc": body.doc,
    }
    drafts = [d for d in (est.get("resumos_notion") or []) if d.get("titulo") != entry["titulo"]][:19]
    drafts.insert(0, entry)
    est["resumos_notion"] = drafts
    repo.save_estudos(est)
    return {"ok": True, "count": len(drafts)}


# --- Frontend React SPA (servido pelo próprio FastAPI no Render) ---
_FRONTEND_DIST = (Path(__file__).resolve().parent.parent / "frontend" / "dist").resolve()
if (_FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Endpoint não encontrado.")
    if not _FRONTEND_DIST.is_dir():
        raise HTTPException(status_code=404, detail="Frontend não compilado (rode npm run build em frontend/).")
    candidate = (_FRONTEND_DIST / full_path).resolve()
    if full_path and str(candidate).startswith(str(_FRONTEND_DIST)) and candidate.is_file():
        return FileResponse(str(candidate))
    return FileResponse(str(_FRONTEND_DIST / "index.html"))
