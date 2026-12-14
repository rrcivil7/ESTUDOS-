"""Espaço modular reservado para a Etapa 5 (revisões, cronograma, erros, simulados e Preceptor IA)."""
from __future__ import annotations

import streamlit as st

st.title("Planejamento e Revisões")
st.info(
    "A estrutura de dados (`v2/estudos.json`) e os cálculos (`core/study_math.py`) já estão prontos. "
    "Assim que validarmos Anki Hub e Notion Studio no seu uso real, plugamos aqui — cada um em seu módulo isolado — "
    "os painéis de Revisões Espaçadas, Cronograma, Caderno de Erros, Simulados e Preceptor IA."
)

est = st.session_state.get("estudos") or {}
c1, c2, c3, c4 = st.columns(4)
c1.metric("Aulas", len(est.get("progresso_aulas") or []))
c2.metric("Listas de questões", len(est.get("listas_questoes") or []))
c3.metric("Erros registrados", len(est.get("erros") or []))
c4.metric("Rascunhos Notion", len(est.get("resumos_notion") or []))
