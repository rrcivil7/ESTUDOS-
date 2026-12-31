"""Leitura unificada de segredos e configurações (zero dependência obrigatória de UI)."""
from __future__ import annotations

import os
import re
from typing import Any

try:
    from dotenv import load_dotenv

    load_dotenv(override=False)
except Exception:
    pass

DEFAULT_GITHUB_REPO = "rrcivil7/ESTUDOS-"
DEFAULT_GITHUB_BRANCH = "data-sync"
DEFAULT_ANKI_URL = "http://127.0.0.1:8765"

_KEY_SPLIT_RE = re.compile(r"[,;\n\r]+")


def _read_streamlit_secret(name: str) -> Any:
    try:
        import streamlit as st

        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return None


def get_secret(name: str, default: str = "") -> str:
    env_val = os.getenv(name)
    if env_val is not None and str(env_val).strip():
        return str(env_val).strip()
    st_val = _read_streamlit_secret(name)
    if st_val is not None and str(st_val).strip():
        return str(st_val).strip()
    return default


def _split_keys(raw: str) -> list[str]:
    if not raw:
        return []
    out: list[str] = []
    for part in _KEY_SPLIT_RE.split(raw):
        cleaned = part.strip().strip("\"'")
        if cleaned:
            out.append(cleaned)
    return out


def get_gemini_keys(extra: str = "") -> list[str]:
    """Coleta e deduplica chaves Gemini preservando a ordem de prioridade."""
    candidates: list[str] = []
    sources = [
        extra,
        get_secret("GEMINI_API_KEYS"),
        get_secret("GEMINI_API_KEY"),
    ] + [get_secret(f"GEMINI_API_KEY_{i}") for i in range(1, 11)]

    seen: set[str] = set()
    for src in sources:
        for key in _split_keys(src):
            if key not in seen:
                seen.add(key)
                candidates.append(key)
    return candidates


DEFAULT_GEMINI_PAID_DAILY_CAP_USD = 0.50


def get_gemini_paid_key() -> str:
    """Chave paga isolada do Google AI Studio (nunca misturada com o pool grátis GEMINI_API_KEY_1..4)."""
    return get_secret("GEMINI_PAID_API_KEY")


def get_gemini_paid_daily_cap_usd() -> float:
    """Teto diário de gasto (USD) na chave paga do Google AI Studio para proteger o saldo."""
    raw = get_secret("GEMINI_PAID_DAILY_CAP_USD")
    if not raw:
        return DEFAULT_GEMINI_PAID_DAILY_CAP_USD
    try:
        val = float(raw.replace(",", "."))
        return max(0.0, val)
    except ValueError:
        return DEFAULT_GEMINI_PAID_DAILY_CAP_USD


def get_github_config() -> tuple[str, str, str]:
    token = get_secret("GITHUB_TOKEN")
    repo = get_secret("GITHUB_REPO", DEFAULT_GITHUB_REPO)
    branch = get_secret("GITHUB_DATA_BRANCH", DEFAULT_GITHUB_BRANCH)
    return token, repo, branch


def get_notion_config() -> tuple[str, str]:
    return get_secret("NOTION_TOKEN"), get_secret("NOTION_PARENT_PAGE_ID")


def get_notion_root_page_id() -> str:
    return get_secret("NOTION_ROOT_PAGE_ID")


def get_anki_connect_url() -> str:
    return get_secret("ANKI_CONNECT_URL", DEFAULT_ANKI_URL).rstrip("/")


def get_app_password() -> str:
    return get_secret("APP_SENHA")


def get_storage_mode() -> str:
    return "github" if get_secret("GITHUB_TOKEN") else "local"
