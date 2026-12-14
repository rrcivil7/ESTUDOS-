"""Ponto de entrada mínimo (v2): autenticação opcional, tema, sidebar leve e st.navigation."""
from __future__ import annotations

import hmac

import streamlit as st

from core.ai_router import AVAILABLE_MODELS, MODE_TURBO, SPEED_PROFILES
from core.config import get_app_password
from ui.anki_bridge import render_anki_status_badge
from ui.state import ensure_base_state, get_anki_url, queue_pending_count
from ui.theme import apply_theme

st.set_page_config(page_title="Estudos", layout="wide", initial_sidebar_state="auto")


def _check_password_gate() -> bool:
    expected = get_app_password()
    if not expected or st.session_state.get("_auth_ok"):
        return True
    st.title("Acesso restrito")
    typed = st.text_input("Senha", type="password")
    if st.button("Entrar", type="primary"):
        if hmac.compare_digest(typed.strip(), expected):
            st.session_state["_auth_ok"] = True
            st.rerun()
        st.error("Senha incorreta.")
    return False


if not _check_password_gate():
    st.stop()

ensure_base_state()
cfg = st.session_state["cfg"]
is_dark = cfg.get("tema") == "dark"
accent = str(cfg.get("cor_destaque", "#0284C7"))
apply_theme(dark=is_dark, accent=accent)

if st.session_state.get("_boot_warning"):
    st.warning(st.session_state.pop("_boot_warning"))

nav = st.navigation(
    [
        st.Page("pages/anki_hub.py", title="Central Anki", default=True),
        st.Page("pages/notion_studio.py", title="Notion Studio"),
        st.Page("pages/planejamento.py", title="Planejamento (Etapa 5)"),
        st.Page("pages/sistema.py", title="Sistema"),
    ]
)

with st.sidebar:
    st.caption("Motor IA")
    speed_keys = list(SPEED_PROFILES.keys())
    cur_mode = cfg.get("modo_ia", MODE_TURBO)
    mode_idx = speed_keys.index(cur_mode) if cur_mode in speed_keys else 0
    cfg["modo_ia"] = st.selectbox(
        "Perfil",
        speed_keys,
        index=mode_idx,
        format_func=lambda k: SPEED_PROFILES[k]["label"],
        label_visibility="collapsed",
        key="sb_ia_mode",
    )
    model_opts = ["Automático (cadeia)"] + AVAILABLE_MODELS
    cur_model = cfg.get("modelo_ia", "")
    m_idx = model_opts.index(cur_model) if cur_model in model_opts else 0
    picked_model = st.selectbox(
        "Modelo",
        model_opts,
        index=m_idx,
        label_visibility="collapsed",
        key="sb_ia_model",
    )
    cfg["modelo_ia"] = "" if picked_model.startswith("Automático") else picked_model

    pend = queue_pending_count(st.session_state.get("anki_queue"))
    st.caption(f"Fila mobile: **{pend}** pendente(s)")
    render_anki_status_badge(anki_url=get_anki_url(), dark=is_dark, accent=accent)

nav.run()
