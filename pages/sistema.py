"""Saúde do roteador IA (model-first), conexões, credenciais de sessão e aparência."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core.ai_router import AVAILABLE_MODELS, SPEED_PROFILES, TIER_LITE, router
from core.config import get_gemini_keys, get_github_config, get_storage_mode
from core.notion_client import NotionClient
from ui.anki_bridge import render_anki_status_badge
from ui.state import (
    get_ai_params,
    get_anki_url,
    get_notion_creds,
    save_partition,
)
from ui.theme import ACCENT_PRESETS

st.title("Sistema e Saúde")
cfg = st.session_state["cfg"]

st.subheader("Roteador IA (por modelo)")
pool = get_gemini_keys(st.session_state.get("extra_gemini_keys", ""))
snap = router.get_health_snapshot(pool)

m_rows = [
    {
        "Modelo": m["model"],
        "Estado": m["state"],
        "Cooldown (s)": m["cooldown_remaining_s"],
        "OK": m["ok"],
        "Erros": m["err"],
        "TTFT médio (s)": m["avg_ttft_s"] if m["avg_ttft_s"] is not None else "-",
        "Thinking": "Sim" if m["thinking_supported"] else "Desativado",
        "Último motivo": m["reason"][:80] if m["reason"] else "-",
    }
    for m in snap["models"]
]
st.dataframe(pd.DataFrame(m_rows), use_container_width=True, hide_index=True)

last = snap.get("last_call") or {}
if last:
    st.caption(
        f"Última chamada: {last.get('model')} (chave #{last.get('key_index')}) · "
        f"TTFT {last.get('ttft_s')}s · Total {last.get('total_s')}s · Failovers: {last.get('failovers', 0)}"
    )

b1, b2, b3 = st.columns(3)
if b1.button("Testar Gemini agora", type="primary", use_container_width=True):
    with st.spinner("Testando roteador..."):
        try:
            resp = router.generate(
                "Responda apenas: OK",
                tier=TIER_LITE,
                max_output_tokens=16,
                timeout_s=20.0,
                **get_ai_params(),
            )
            st.success(f"OK via {resp.model} (chave #{resp.key_index}) em {resp.total_s:.2f}s.")
        except Exception as exc:
            st.error(str(exc))

if b2.button("Resetar circuitos de modelos", use_container_width=True):
    router.reset_health()
    st.toast("Circuit breakers zerados.")
    st.rerun()

tok, parent = get_notion_creds()
if b3.button("Testar Notion agora", use_container_width=True):
    ok, msg = NotionClient(token=tok).test_connection()
    st.success(msg) if ok else st.error(msg)

if snap["keys"]:
    with st.expander(f"Chaves Gemini ativas ({len(snap['keys'])})"):
        st.dataframe(pd.DataFrame(snap["keys"]), use_container_width=True, hide_index=True)

st.divider()
st.subheader("Armazenamento e Anki")
mode = get_storage_mode()
if mode == "github":
    _, repo, branch = get_github_config()
    st.caption(f"Persistência: GitHub particionado (`{repo}` · branch `{branch}`).")
else:
    st.caption("Persistência: disco local (`.local_data/`).")

mig = st.session_state.get("_migration_info") or {}
if mig.get("migrated"):
    st.info(f"Migração v1 → v2 concluída: {', '.join(mig.get('written', []))}")
elif mig.get("error"):
    st.warning(f"Aviso na checagem de migração: {mig['error']}")

render_anki_status_badge(
    anki_url=get_anki_url(),
    dark=cfg.get("tema") == "dark",
    accent=cfg.get("cor_destaque", "#0284C7"),
)

st.divider()
st.subheader("Aparência e preferências")
c1, c2 = st.columns(2)
tema_sel = c1.radio("Tema", ["light", "dark"], index=0 if cfg.get("tema") != "dark" else 1, horizontal=True)
preset_names = list(ACCENT_PRESETS.keys())
cur_acc = cfg.get("cor_destaque", "#0284C7")
cur_idx = next((i for i, k in enumerate(preset_names) if ACCENT_PRESETS[k].lower() == cur_acc.lower()), 0)
acc_name = c2.selectbox("Cor de destaque", preset_names, index=cur_idx)

if st.button("Salvar aparência"):
    cfg["tema"] = tema_sel
    cfg["cor_destaque"] = ACCENT_PRESETS[acc_name]
    ok, err = save_partition("cfg")
    st.success("Preferências salvas.") if ok else st.error(err)
    st.rerun()

st.divider()
st.subheader("Credenciais temporárias (somente nesta sessão)")
st.caption("Nada digitado aqui é gravado no GitHub ou em disco.")
st.session_state["extra_gemini_keys"] = st.text_input(
    "Chave(s) Gemini extras (separadas por vírgula)",
    value=st.session_state.get("extra_gemini_keys", ""),
    type="password",
)
st.session_state["notion_token_override"] = st.text_input(
    "NOTION_TOKEN temporário",
    value=st.session_state.get("notion_token_override", ""),
    type="password",
)
st.session_state["notion_parent_override"] = st.text_input(
    "NOTION_PARENT_PAGE_ID temporário",
    value=st.session_state.get("notion_parent_override", ""),
)
st.session_state["anki_url_override"] = st.text_input(
    "URL do AnkiConnect",
    value=st.session_state.get("anki_url_override", "") or get_anki_url(),
)

if cfg.get("modo_ia") not in SPEED_PROFILES:
    cfg["modo_ia"] = "turbo"
if cfg.get("modelo_ia") and cfg["modelo_ia"] not in AVAILABLE_MODELS:
    cfg["modelo_ia"] = AVAILABLE_MODELS[0]
