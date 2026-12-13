"""Gerenciamento leve de sessão com lazy-load para arquivos pesados (acervo e agenda)."""
from __future__ import annotations

from typing import Any

import streamlit as st

from core.ai_router import DEFAULT_MODEL, MODE_TURBO
from core.anki_tools import AnkiSearchIndex
from core.config import get_anki_connect_url, get_notion_config
from core.storage import (
    StudyRepository,
    create_default_repository,
    default_agenda,
    default_anki_queue,
    default_config,
    default_estudos,
)


@st.cache_resource(show_spinner=False)
def get_repository() -> StudyRepository:
    return create_default_repository()


def queue_pending_count(queue: dict[str, Any] | None) -> int:
    if not isinstance(queue, dict):
        return 0
    return (
        len(queue.get("respostas_pendentes") or [])
        + len(queue.get("edicoes_pendentes") or [])
        + len(queue.get("novos_pendentes") or [])
    )


def ensure_base_state() -> None:
    """Carrega apenas config, estudos leves e fila mobile. Nunca lê 3,5 MB no boot."""
    repo = get_repository()
    if "_v2_booted" not in st.session_state:
        try:
            st.session_state["_migration_info"] = repo.migrate_from_legacy_if_needed()
        except Exception as exc:
            st.session_state["_migration_info"] = {"migrated": False, "error": str(exc)}
        try:
            st.session_state["cfg"] = repo.load_config()
        except Exception as exc:
            st.session_state["cfg"] = default_config()
            st.session_state["_boot_warning"] = f"Falha ao ler config remota: {exc}"
        try:
            st.session_state["estudos"] = repo.load_estudos()
        except Exception:
            st.session_state["estudos"] = default_estudos()
        try:
            st.session_state["anki_queue"] = repo.load_anki_queue()
        except Exception:
            st.session_state["anki_queue"] = default_anki_queue()
        st.session_state["_v2_booted"] = True

    defaults: dict[str, Any] = {
        "extra_gemini_keys": "",
        "notion_token_override": "",
        "notion_parent_override": "",
        "anki_url_override": "",
        "generated_cards": [],
        "last_question_info": {},
        "recycle_candidate": None,
        "recycle_source_idx": None,
        "notion_live_doc": None,
        "notion_opt_doc": None,
        "notion_opt_media": [],
        "notion_opt_page_id": "",
        "notion_opt_audit": {},
        "notion_extra_uploads": {},
        "notion_pages_cache": [],
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def get_acervo(*, force_refresh: bool = False) -> list[dict[str, Any]]:
    """Carrega acervo_anki.json sob demanda (apenas quando a tela precisa)."""
    if force_refresh or "_acervo_data" not in st.session_state:
        repo = get_repository()
        st.session_state["_acervo_data"] = repo.load_acervo(force_refresh=force_refresh)
        st.session_state["_acervo_ver"] = st.session_state.get("_acervo_ver", 0) + 1
    return st.session_state["_acervo_data"]


def is_acervo_loaded() -> bool:
    return "_acervo_data" in st.session_state


def set_acervo(cards: list[dict[str, Any]], *, persist: bool = True) -> tuple[bool, str]:
    old_idx = st.session_state.pop("_acervo_fts_idx", None)
    if old_idx is not None:
        try:
            old_idx.close()
        except Exception:
            pass
    st.session_state["_acervo_data"] = cards
    st.session_state["_acervo_ver"] = st.session_state.get("_acervo_ver", 0) + 1
    if not persist:
        return True, ""
    try:
        get_repository().save_acervo(cards)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def get_acervo_index() -> AnkiSearchIndex:
    cards = get_acervo()
    ver = st.session_state.get("_acervo_ver", 0)
    if st.session_state.get("_acervo_fts_ver") != ver or "_acervo_fts_idx" not in st.session_state:
        old_idx = st.session_state.pop("_acervo_fts_idx", None)
        if old_idx is not None:
            try:
                old_idx.close()
            except Exception:
                pass
        st.session_state["_acervo_fts_idx"] = AnkiSearchIndex(cards)
        st.session_state["_acervo_fts_ver"] = ver
    return st.session_state["_acervo_fts_idx"]


def get_agenda(*, force_refresh: bool = False) -> dict[str, Any]:
    if force_refresh or "_agenda_data" not in st.session_state:
        try:
            st.session_state["_agenda_data"] = get_repository().load_agenda(force_refresh=force_refresh)
        except Exception:
            st.session_state["_agenda_data"] = default_agenda()
    return st.session_state["_agenda_data"]


def save_partition(kind: str) -> tuple[bool, str]:
    repo = get_repository()
    try:
        if kind == "cfg":
            repo.save_config(st.session_state["cfg"])
        elif kind == "estudos":
            repo.save_estudos(st.session_state["estudos"])
        elif kind == "anki_queue":
            repo.save_anki_queue(st.session_state["anki_queue"])
        elif kind == "agenda":
            repo.save_agenda(st.session_state.get("_agenda_data", default_agenda()))
        else:
            return False, f"Partição desconhecida: {kind}"
        return True, ""
    except Exception as exc:
        return False, str(exc)


def get_ai_params() -> dict[str, Any]:
    cfg = st.session_state.get("cfg") or {}
    model = str(cfg.get("modelo_ia", DEFAULT_MODEL) or "").strip()
    return {
        "mode": str(cfg.get("modo_ia", MODE_TURBO) or MODE_TURBO),
        "model_override": model or None,
        "extra_keys": str(st.session_state.get("extra_gemini_keys", "") or ""),
    }


def get_notion_creds() -> tuple[str, str]:
    srv_tok, srv_parent = get_notion_config()
    tok = (st.session_state.get("notion_token_override") or srv_tok).strip()
    parent = (st.session_state.get("notion_parent_override") or srv_parent).strip()
    return tok, parent


def get_anki_url() -> str:
    return (st.session_state.get("anki_url_override") or get_anki_connect_url()).strip().rstrip("/")
