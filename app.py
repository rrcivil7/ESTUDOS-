import hmac
import json
import os
import random
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

# Garante que o Streamlit Cloud NUNCA use módulos antigos em cache (sys.modules) após um git push
_LOCAL_MODS = ("styles", "srs_engine", "anki_sync", "anki_bridge", "ai_engine", "notion_engine")
_APP_DIR = Path(__file__).resolve().parent
_stale = False
for _mname in _LOCAL_MODS:
    _mobj = sys.modules.get(_mname)
    _mfile = _APP_DIR / f"{_mname}.py"
    if _mobj is not None and _mfile.exists():
        _cur_mtime = _mfile.stat().st_mtime
        if getattr(_mobj, "__res_os_mtime__", None) != _cur_mtime:
            _stale = True
            break
if _stale:
    for _mname in _LOCAL_MODS:
        sys.modules.pop(_mname, None)

import styles
import srs_engine
import anki_sync
import anki_bridge
import ai_engine
import notion_engine

for _mname in _LOCAL_MODS:
    _mobj = sys.modules.get(_mname)
    _mfile = _APP_DIR / f"{_mname}.py"
    if _mobj is not None and _mfile.exists():
        setattr(_mobj, "__res_os_mtime__", _mfile.stat().st_mtime)

load_dotenv()

st.set_page_config(
    page_title="Residência OS • Central de Estudos",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)
styles.inject_custom_css()

# ========================
# PROTEÇÃO POR SENHA PRIVADA (APP_SENHA nos Secrets/.env)
# ========================
def _obter_segredo(nome: str, padrao: str = "") -> str:
    val = ""
    try:
        val = st.secrets.get(nome, "")
    except Exception:
        pass
    return (str(val) or os.getenv(nome, "") or padrao).strip()


senha_mestra = _obter_segredo("APP_SENHA")
if senha_mestra and not st.session_state.get("autenticado_estudos"):
    col_l, col_m, col_r = st.columns([1, 1.4, 1])
    with col_m:
        st.markdown("<div style='height:45px'></div>", unsafe_allow_html=True)
        with st.container(border=True):
            st.markdown("## 🔒 Residência OS • Acesso Privado")
            st.caption("Ambiente exclusivo de estudos para Residência Médica.")
            with st.form("login_privado"):
                senha_dig = st.text_input("Senha de acesso", type="password", placeholder="Digite sua senha...")
                entrar = st.form_submit_button("🔓 Entrar", type="primary", use_container_width=True)
                if entrar:
                    if hmac.compare_digest(senha_dig.strip(), senha_mestra):
                        st.session_state["autenticado_estudos"] = True
                        st.rerun()
                    else:
                        st.error("Senha incorreta.")
    st.stop()

anki_bridge.ativar_cola_print()

GRANDES_AREAS = [
    "Clínica Médica",
    "Cirurgia Geral",
    "Ginecologia e Obstetrícia",
    "Pediatria",
    "Medicina Preventiva",
    "Neurologia / Neurocirurgia",
]

DADOS_PADRAO = {
    "config": {
        "prova_alvo": "USP / ENARE",
        "data_prova": "2027-11-15",
        "meta_diaria_cards": 40,
        "modo_escuro_cards": True,
    },
    "srs": {},
    "historico_revisoes": {},
    "simulados": [],
    "erros": [],
    "resumos_notion": [],
}


def salvar_dados(d: dict):
    anki_sync.salvar_dados_nuvem(d)


def substituir_cards_no_acervo_site(novos_cards: list[dict]) -> int:
    """Substitui os cards originais correspondentes no acervo do site, criando backup automático antes."""
    acervo_atual = st.session_state.acervo
    if not acervo_atual or not novos_cards:
        return 0
    anki_sync.criar_backup_acervo(acervo_atual)
    trocados = 0
    for nc in novos_cards:
        orig_plana = nc.get("_orig_frente_plana", "")
        orig_nid = nc.get("note_id")
        limpo = {
            "frente": nc["frente"],
            "verso": nc["verso"],
            "tags": nc.get("tags", []),
            "origem": nc.get("origem", "Reciclado V5 IA"),
        }
        if orig_nid:
            limpo["note_id"] = orig_nid
        for idx_a, ca in enumerate(acervo_atual):
            mesmo_nid = orig_nid and ca.get("note_id") == orig_nid
            mesma_frente = orig_plana and srs_engine.texto_plano_card(ca.get("frente", "")) == orig_plana
            if mesmo_nid or mesma_frente:
                acervo_atual[idx_a] = limpo
                trocados += 1
                break
    if trocados:
        st.session_state.acervo = acervo_atual
        st.session_state._acervo_ver = st.session_state.get("_acervo_ver", 0) + 1
        anki_sync.salvar_acervo_nuvem(acervo_atual)
    return trocados


def obter_indice_acervo() -> list[dict]:
    """Retorna o índice pré-calculado do acervo (instantâneo em reruns; só recalcula se o acervo mudar)."""
    ver = st.session_state.get("_acervo_ver", 0)
    if st.session_state.get("_indice_ver") != ver or "_indice_cache" not in st.session_state:
        st.session_state._indice_cache = srs_engine.indexar_acervo(st.session_state.acervo)
        st.session_state._indice_ver = ver
    return st.session_state._indice_cache


# Inicialização segura de estado
if "dados" not in st.session_state:
    st.session_state.dados = anki_sync.carregar_dados_nuvem(json.loads(json.dumps(DADOS_PADRAO)))
if "acervo" not in st.session_state:
    st.session_state.acervo = anki_sync.carregar_acervo_nuvem()
    st.session_state._acervo_ver = 0

for _k, _v in {
    "cards_gerados": [],
    "estudo_idx": 0,
    "estudo_revelado": False,
    "estudo_explicacao": "",
    "estudo_enriquecido": [],
    "gap_resultado": "",
    "gap_cards": [],
    "questao_atual": {},
    "questao_cards_v5": [],
    "chat_preceptor": [],
    "chat_cards_v5": [],
    "cards_enriquecidos": [],
    "erro_card_v5": [],
    "notion_resumo_atual": "",
    "notion_titulo_atual": "",
    "notion_cards_v5": [],
    "notion_texto_otimizar": "",
}.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v

dados = st.session_state.dados
cfg = dados.setdefault("config", DADOS_PADRAO["config"].copy())
dados.setdefault("resumos_notion", [])
acervo = st.session_state.acervo
indice_acervo = obter_indice_acervo()


def atualizar_acervo(novo_acervo: list[dict]):
    st.session_state.acervo = novo_acervo
    st.session_state._acervo_ver = st.session_state.get("_acervo_ver", 0) + 1
    anki_sync.salvar_acervo_nuvem(novo_acervo)


def buscar_relacionados(consulta: str, limite: int = 12) -> list[dict]:
    return anki_sync.buscar_cards_relacionados(acervo, consulta, limite=limite, indice=indice_acervo)


# ========================
# SIDEBAR
# ========================
with st.sidebar:
    st.markdown("## 🧠 Residência OS")
    st.caption("V5 Estratégico • Reciclagem In-Place • Notion Studio")

    anki_bridge.render_anki_sidebar_status()

    st.markdown("---")
    pagina = st.radio(
        "Navegação",
        [
            "📊 Dashboard & Simulados",
            "🧠 Estudo Ativo (SRS)",
            "⚡ Gerador V5 + Alça Fechada",
            "🧬 IA Pro & Reciclar Cards",
            "📓 Resumos Notion Studio",
            "🔄 Anki, Segurança & Senha",
        ],
        label_visibility="collapsed",
    )

    st.markdown("---")
    st.markdown("### ⚙️ Motor IA & Visual")

    api_key_srv = _obter_segredo("GEMINI_API_KEY")
    if api_key_srv:
        st.caption("✅ Gemini API ativa via servidor")
        api_key = api_key_srv
    else:
        api_key = st.text_input("Chave Gemini API", value="", type="password")

    modelo_ia = st.selectbox(
        "Modelo IA",
        ["gemini-3.5-flash-lite", "gemini-4-hydrogen"],
        index=0,
        help="gemini-3.5-flash-lite = resposta ultrarrápida (recomendado). gemini-4-hydrogen = raciocínio mais profundo (mais lento).",
    )

    prev_dark = bool(cfg.get("modo_escuro_cards", True))
    modo_escuro_cards = st.toggle("🌙 Modo Escuro nos Cards (AnkiDroid)", value=prev_dark)
    if modo_escuro_cards != prev_dark:
        cfg["modo_escuro_cards"] = modo_escuro_cards
        salvar_dados(dados)

    with st.expander("🎯 Meta & Prova Alvo"):
        cfg["prova_alvo"] = st.text_input("Prova Alvo", value=cfg.get("prova_alvo", "USP / ENARE"))
        try:
            data_atual = date.fromisoformat(cfg.get("data_prova", "2027-11-15"))
        except Exception:
            data_atual = date(2027, 11, 15)
        nova_data = st.date_input("Data da Prova", value=data_atual)
        cfg["data_prova"] = nova_data.isoformat()
        cfg["meta_diaria_cards"] = st.number_input(
            "Meta Diária (Cards)",
            min_value=5,
            max_value=300,
            value=int(cfg.get("meta_diaria_cards", 40)),
        )
        if st.button("Salvar Metas", use_container_width=True):
            salvar_dados(dados)
            st.success("Metas salvas na nuvem!")

    if senha_mestra:
        st.markdown("---")
        if st.button("🔒 Bloquear / Sair", use_container_width=True):
            st.session_state["autenticado_estudos"] = False
            st.rerun()


# ========================
# PÁGINA 1: DASHBOARD & SIMULADOS
# ========================
if pagina == "📊 Dashboard & Simulados":
    st.title("📊 Dashboard de Performance")
    st.caption(f"Rumo à **{cfg.get('prova_alvo', 'Residência')}** • Visão integrada do seu preparo")

    hoje_str = date.today().isoformat()
    revisados_hoje = dados["historico_revisoes"].get(hoje_str, 0)
    meta_hoje = max(1, int(cfg.get("meta_diaria_cards", 40)))
    try:
        dias_prova = (date.fromisoformat(cfg.get("data_prova", "2027-11-15")) - date.today()).days
    except Exception:
        dias_prova = 0

    simulados = dados.get("simulados", [])
    media_simulados = (
        round(sum(s["acertos"] / max(1, s["total"]) * 100 for s in simulados) / len(simulados), 1)
        if simulados
        else 0.0
    )

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Contagem Regressiva</div><div class="kpi-value">{max(0, dias_prova)}d</div><div class="kpi-sub">{cfg.get("prova_alvo", "")}</div></div>',
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Acervo Anki</div><div class="kpi-value">{len(acervo):,}</div><div class="kpi-sub">{len(dados.get("resumos_notion", []))} resumos Notion</div></div>',
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Revisados Hoje</div><div class="kpi-value">{revisados_hoje}/{meta_hoje}</div><div class="kpi-sub">{min(100, int(revisados_hoje/meta_hoje*100))}% da meta</div></div>',
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Média Simulados</div><div class="kpi-value">{media_simulados}%</div><div class="kpi-sub">{len(simulados)} realizados</div></div>',
            unsafe_allow_html=True,
        )

    st.markdown("<br>", unsafe_allow_html=True)
    st.progress(min(1.0, revisados_hoje / meta_hoje), text=f"Progresso da Meta Diária: {revisados_hoje} de {meta_hoje} cards")

    st.markdown("---")
    tab_sim, tab_erros = st.tabs(["📝 Simulados & Evolução", "❌ Caderno de Erros → Card V5"])

    with tab_sim:
        col_form, col_chart = st.columns([1, 1.5], gap="large")
        with col_form:
            with st.container(border=True):
                st.subheader("Registrar Simulado / Prova")
                inst = st.text_input("Instituição / Simulado", placeholder="Ex: USP-SP 2025 / Simulado 04")
                area_sim = st.selectbox("Área Principal", ["Geral (Todas)"] + GRANDES_AREAS)
                col_a, col_t = st.columns(2)
                acertos = col_a.number_input("Acertos", min_value=0, max_value=200, value=70)
                total = col_t.number_input("Total de Questões", min_value=1, max_value=200, value=100)
                if st.button("Salvar Simulado", type="primary", use_container_width=True):
                    if inst.strip():
                        dados["simulados"].append({
                            "data": hoje_str,
                            "instituicao": inst.strip(),
                            "area": area_sim,
                            "acertos": int(acertos),
                            "total": int(total),
                            "pct": round(acertos / total * 100, 1),
                        })
                        salvar_dados(dados)
                        st.success("Simulado salvo!")
                        st.rerun()
        with col_chart:
            with st.container(border=True):
                st.subheader("Evolução nos Simulados (%)")
                if simulados:
                    df_sim = pd.DataFrame(simulados)
                    st.line_chart(df_sim.set_index("instituicao")["pct"], height=250)
                    st.dataframe(df_sim[["data", "instituicao", "area", "acertos", "total", "pct"]], use_container_width=True, hide_index=True)
                else:
                    st.info("Nenhum simulado registrado ainda. Adicione o primeiro ao lado!")

    with tab_erros:
        with st.container(border=True):
            st.subheader("Registrar Erro de Questão")
            col_e1, col_e2 = st.columns([1, 2])
            area_err = col_e1.selectbox("Grande Área", GRANDES_AREAS, key="err_area")
            tema_err = col_e2.text_input("Tema / Conceito Cobrado", placeholder="Ex: Manejo da cetoacidose diabética")
            motivo_err = st.text_area("Por que errei? / Conduta correta", height=85, placeholder="Ex: Esqueci que K+ < 3.3 contraindica insulina inicial...")
            if st.button("Adicionar ao Caderno de Erros", type="primary"):
                if tema_err.strip() and motivo_err.strip():
                    dados["erros"].insert(0, {
                        "data": hoje_str,
                        "area": area_err,
                        "tema": tema_err.strip(),
                        "motivo": motivo_err.strip(),
                        "convertido": False,
                    })
                    salvar_dados(dados)
                    st.success("Erro salvo no caderno!")
                    st.rerun()

        if st.session_state.erro_card_v5:
            st.markdown("### ✨ Card V5 Gerado a partir do Erro")
            anki_bridge.render_anki_send_widget(st.session_state.erro_card_v5, widget_id="err_v5_sender")
            anki_bridge.renderizar_preview_anki(st.session_state.erro_card_v5, modo_escuro=modo_escuro_cards, altura=420)

        if dados["erros"]:
            st.markdown("### 📚 Seus Erros Recentes")
            for idx, err in enumerate(dados["erros"][:15]):
                with st.container(border=True):
                    c_info, c_act = st.columns([2.8, 1.2])
                    c_info.markdown(f"**[{err['area']}] {err['tema']}** ({err['data']})")
                    c_info.caption(err["motivo"])
                    if c_act.button("✨ Gerar Card V5 com IA", key=f"conv_v5_{idx}", type="primary", use_container_width=True):
                        if not api_key:
                            st.error("Configure a Gemini API na barra lateral.")
                        else:
                            try:
                                with st.spinner("Montando card V5 estratégico com Visão do Tema Maior..."):
                                    novos_err = ai_engine.gerar_flashcards_ia(
                                        api_key=api_key,
                                        conteudo=f"Erro em questão de {err['area']} sobre {err['tema']}: {err['motivo']}",
                                        area=err["area"],
                                        subtema=err["tema"],
                                        quantidade=1,
                                        foco_frente="Vinheta Clínica de Prova",
                                        cards_existentes=buscar_relacionados(err["tema"], limite=6),
                                        modelo=modelo_ia,
                                    )
                                    if novos_err:
                                        st.session_state.erro_card_v5 = novos_err
                                        dados["erros"][idx]["convertido"] = True
                                        salvar_dados(dados)
                                        st.rerun()
                            except Exception as e:
                                st.error(f"Erro ao gerar card: {e}")


# ========================
# PÁGINA 2: ESTUDO ATIVO (SRS)
# ========================
elif pagina == "🧠 Estudo Ativo (SRS)":
    st.title("🧠 Estudo Ativo (Revisão Espaçada)")
    st.caption("Renderização fiel dos seus cards HTML V4/V5 • Reciclagem in-place (zero duplicatas) em 1 clique")

    todas_tags = sorted({t for item in indice_acervo for t in item["tags"]})
    col_f1, col_f2, col_f3 = st.columns([1.2, 1.5, 1])
    tag_sel = col_f1.selectbox("Filtrar por Tag", ["Todas"] + todas_tags)
    busca_srs = col_f2.text_input("Buscar no card", placeholder="Ex: sepse, pré-eclâmpsia, rim, ATLS...")
    apenas_pend = col_f3.checkbox("Apenas pendentes hoje", value=True)

    fila = srs_engine.montar_fila_estudo(
        acervo, dados["srs"], filtro_tag=tag_sel, busca=busca_srs, apenas_pendentes=apenas_pend, limite=50, indice=indice_acervo
    )

    if not fila:
        st.success("🎉 Parabéns! Nenhum card pendente para esse filtro hoje.")
    else:
        idx = st.session_state.estudo_idx % len(fila)
        card_atual = fila[idx]
        cid = srs_engine.card_id(card_atual)
        st_card = dados["srs"].get(cid, {})
        tags_card = srs_engine.normalizar_tags(card_atual.get("tags", []))

        st.caption(f"Card {idx + 1} de {len(fila)} na fila • Tags: {', '.join(tags_card) or 'Geral'}")

        frente_html = srs_engine.renderizar_conteudo_card_html(card_atual.get("frente", ""), revelar=st.session_state.estudo_revelado)
        verso_html = srs_engine.renderizar_conteudo_card_html(card_atual.get("verso", ""), revelar=True)
        classe_box = "flashcard-box-dark" if modo_escuro_cards else "flashcard-box"

        if st.session_state.estudo_revelado:
            html_card = f"""
            <div class="{classe_box}">
                <div class="flashcard-badge">{card_atual.get('origem', 'Acervo Anki')}</div>
                <div class="flashcard-front">{frente_html}</div>
                <div class="flashcard-back">{verso_html}</div>
            </div>
            """
        else:
            html_card = f"""
            <div class="{classe_box}">
                <div class="flashcard-badge">{card_atual.get('origem', 'Acervo Anki')}</div>
                <div class="flashcard-front">{frente_html}</div>
            </div>
            """
        st.markdown(html_card, unsafe_allow_html=True)

        if not st.session_state.estudo_revelado:
            col_rev, col_skip, _ = st.columns([1.2, 0.8, 2])
            if col_rev.button("👁️ Mostrar Verso", type="primary", use_container_width=True):
                st.session_state.estudo_revelado = True
                st.rerun()
            if col_skip.button("⏭️ Pular", use_container_width=True):
                st.session_state.estudo_idx += 1
                st.session_state.estudo_explicacao = ""
                st.session_state.estudo_enriquecido = []
                st.rerun()
        else:
            b1, b2, b3, b4 = st.columns(4)

            def _avaliar(q: int):
                dados["srs"][cid] = srs_engine.calcular_sm2(st_card, q)
                hoje_s = date.today().isoformat()
                dados["historico_revisoes"][hoje_s] = dados["historico_revisoes"].get(hoje_s, 0) + 1
                salvar_dados(dados)
                st.session_state.estudo_idx += 1
                st.session_state.estudo_revelado = False
                st.session_state.estudo_explicacao = ""
                st.session_state.estudo_enriquecido = []
                st.rerun()

            if b1.button("🔴 Errei (1d)", use_container_width=True):
                _avaliar(1)
            if b2.button("🟠 Difícil", use_container_width=True):
                _avaliar(2)
            if b3.button("🟢 Bom", type="primary", use_container_width=True):
                _avaliar(3)
            if b4.button("🔵 Fácil", use_container_width=True):
                _avaliar(4)

            st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)
            ia1, ia2 = st.columns(2)
            if ia1.button("🤖 Explicar Raciocínio + Mapa do Tema", use_container_width=True):
                if not api_key:
                    st.warning("Configure a Chave Gemini API na barra lateral.")
                else:
                    try:
                        with st.spinner("Preceptor IA conectando ao tema maior..."):
                            st.session_state.estudo_explicacao = ai_engine.explicar_card_ia(
                                api_key, card_atual.get("frente", ""), card_atual.get("verso", ""), modelo=modelo_ia
                            )
                    except Exception as e:
                        st.error(f"Erro na IA: {e}")
            if ia2.button("♻️ Reciclar Este Card (Otimizar / Enriquecer V5)", use_container_width=True):
                if not api_key:
                    st.warning("Configure a Chave Gemini API na barra lateral.")
                else:
                    try:
                        with st.spinner("Reciclando para V5 estratégico (compacta se grande / enriquece se raso)..."):
                            st.session_state.estudo_enriquecido = ai_engine.otimizar_ou_enriquecer_cards_ia(
                                api_key, [card_atual], modelo=modelo_ia
                            )
                    except Exception as e:
                        st.error(f"Erro na IA: {e}")

            if st.session_state.estudo_explicacao:
                with st.container(border=True):
                    st.markdown(st.session_state.estudo_explicacao)

            if st.session_state.estudo_enriquecido:
                st.markdown("### ♻️ Reciclagem no Lugar (Antes vs. Depois • Zero Duplicatas)")
                if st.button("💾 Atualizar também no Acervo do Site", key="rep_site_srs", use_container_width=True):
                    n_rep = substituir_cards_no_acervo_site(st.session_state.estudo_enriquecido)
                    if n_rep:
                        st.success("Card substituído no acervo do site (backup automático salvo)!")
                        st.session_state.estudo_enriquecido = []
                        st.rerun()
                anki_bridge.render_anki_recycle_widget(st.session_state.estudo_enriquecido, widget_id="srs_rec_widget")
                anki_bridge.renderizar_comparativo_reciclagem(st.session_state.estudo_enriquecido, modo_escuro=modo_escuro_cards, altura=470)


# ========================
# PÁGINA 3: GERADOR V5 + ALÇA FECHADA
# ========================
elif pagina == "⚡ Gerador V5 + Alça Fechada":
    st.title("⚡ Gerador de Flashcards V5 (Zero Cloze)")
    st.caption("Versos estratégicos com Mecanismo, Pegadinha e 🗺️ Visão do Tema Maior • Alça Fechada com seu Anki")

    col_in, col_cfg = st.columns([1.8, 1], gap="large")
    with col_in:
        conteudo = st.text_area(
            "Cole resumo, questão, diretriz ou dúvida clínica (ou pressione Ctrl+V para colar um print!):",
            height=210,
            placeholder="Ex: PBE na cirrose — diagnóstico, quando dar albumina, profilaxia primária e secundária...",
        )
        anexos_files = st.file_uploader(
            "Anexe prints de questões, tabelas ou PDFs (ou pressione Ctrl+V na tela!)",
            type=["png", "jpg", "jpeg", "webp", "pdf"],
            accept_multiple_files=True,
        )
    with col_cfg:
        with st.container(border=True):
            area_ia = st.selectbox("Grande Área", GRANDES_AREAS)
            subtema_ia = st.text_input("Subtema (Rodapé do card)", placeholder="Ex: Nefrologia / Fisiologia Renal")
            foco_frente = st.selectbox(
                "Foco da Frente (Zero Cloze)",
                [
                    "Automático (Inteligente)",
                    "Vinheta Clínica de Prova",
                    "Diagnóstico Diferencial (A vs B)",
                    "Conduta / Emergência",
                    "Fisiopatologia / Mecanismo",
                    "Escores & Valores de Corte",
                ],
            )
            profundidade = st.selectbox(
                "Profundidade do Verso",
                [
                    "Estratégico Completo (Resposta + Mecanismo/Pegadinha + Visão do Tema Maior)",
                    "Enxuto Alta Velocidade (Resposta + 1 Bloco Estratégico)",
                ],
            )
            qtd_ia = st.slider("Quantidade de Cards", 1, 15, 5)
            checar_duplicatas = st.checkbox("Alça Fechada (consultar meu Anki antes de gerar)", value=True)

            if st.button("🚀 Gerar Flashcards V5", type="primary", use_container_width=True):
                if not api_key:
                    st.error("Insira sua Chave Gemini API na barra lateral.")
                elif not conteudo.strip() and not anexos_files:
                    st.warning("Cole um texto ou anexe um print/PDF.")
                else:
                    try:
                        consulta_ref = f"{subtema_ia} {conteudo}".strip()
                        relacionados = buscar_relacionados(consulta_ref, limite=10) if checar_duplicatas else []
                        if relacionados:
                            st.toast(f"Alça Fechada: {len(relacionados)} cards do seu baralho lidos para evitar repetição!", icon="🔍")
                        anexos_lista = [(f.name, f.read()) for f in (anexos_files or [])]
                        with st.spinner("Construindo flashcards HTML V5 com Visão do Tema Maior..."):
                            novos = ai_engine.gerar_flashcards_ia(
                                api_key=api_key,
                                conteudo=conteudo,
                                area=area_ia,
                                subtema=subtema_ia,
                                quantidade=qtd_ia,
                                foco_frente=foco_frente,
                                profundidade=profundidade,
                                cards_existentes=relacionados,
                                anexos=anexos_lista,
                                modelo=modelo_ia,
                            )
                            st.session_state.cards_gerados = novos
                            st.success(f"✅ {len(novos)} cards V5 prontos!")
                    except Exception as e:
                        st.error(f"Erro ao gerar cards: {e}")

    if st.session_state.cards_gerados:
        st.markdown("---")
        c_h1, c_h2 = st.columns([2.5, 1])
        c_h1.subheader(f"🃏 Cards V5 Gerados ({len(st.session_state.cards_gerados)})")
        if c_h2.button("💾 Salvar no Acervo da Nuvem", use_container_width=True):
            atualizar_acervo(st.session_state.cards_gerados + st.session_state.acervo)
            st.success("Salvo no acervo e sincronizado com o GitHub!")

        anki_bridge.render_anki_send_widget(st.session_state.cards_gerados, widget_id="gen_v5_sender")

        tab_prev, tab_edit, tab_copy = st.tabs(["👁️ Preview Visual Anki", "✏️ Refinar / Editar", "📋 Copiar (Frente | Verso)"])
        with tab_prev:
            anki_bridge.renderizar_preview_anki(st.session_state.cards_gerados, modo_escuro=modo_escuro_cards, altura=600)

        with tab_edit:
            for i, c in enumerate(st.session_state.cards_gerados):
                with st.expander(f"Card #{i+1}: {srs_engine.texto_plano_card(c['frente'])[:95]}"):
                    col_txt, col_ref = st.columns([2.6, 1.2])
                    nova_frente = col_txt.text_area("Frente (HTML)", value=c["frente"], height=85, key=f"gf_{i}")
                    novo_verso = col_txt.text_area("Verso (HTML)", value=c["verso"], height=130, key=f"gv_{i}")
                    st.session_state.cards_gerados[i]["frente"] = nova_frente
                    st.session_state.cards_gerados[i]["verso"] = novo_verso

                    inst_ref = col_ref.text_input(
                        "Pedir melhoria à IA",
                        placeholder="Ex: Adicione tabela comparativa ou aprofunde o Tema Maior",
                        key=f"gref_{i}",
                    )
                    if col_ref.button("✨ Refinar Card V5", key=f"bref_{i}", type="primary", use_container_width=True):
                        if api_key and inst_ref.strip():
                            try:
                                with st.spinner("Refinando card..."):
                                    nf, nv = ai_engine.refinar_card_individual_ia(api_key, nova_frente, novo_verso, inst_ref, modelo=modelo_ia)
                                    st.session_state.cards_gerados[i]["frente"] = nf
                                    st.session_state.cards_gerados[i]["verso"] = nv
                                    st.rerun()
                            except Exception as e:
                                st.error(f"Erro ao refinar: {e}")

        with tab_copy:
            linhas_txt = [
                f"{srs_engine.limpar_html_card(c['frente'])} | {srs_engine.limpar_html_card(c['verso'])}"
                for c in st.session_state.cards_gerados
            ]
            st.code("\n".join(linhas_txt), language="html")


# ========================
# PÁGINA 4: IA PRO & RECICLAR CARDS
# ========================
elif pagina == "🧬 IA Pro & Reciclar Cards":
    st.title("🧬 IA Pro & Reciclagem Inteligente")
    st.caption(f"Operando sobre os seus **{len(acervo):,} cards** • Reciclagem no lugar (Zero Duplicatas, mantém revisões SM-2/FSRS)")

    if not api_key:
        st.warning("Configure sua **Chave Gemini API** na barra lateral para ativar os recursos de IA Pro.")

    tab_rec, tab_gap, tab_caso, tab_chat = st.tabs([
        "♻️ Reciclar & Otimizar Cards",
        "🔍 Raio-X de Lacunas",
        "🩺 Casos Clínicos do Baralho",
        "💬 Chat Preceptor (RAG)",
    ])

    # 1. Reciclador In-Place (Zero Duplicatas!)
    with tab_rec:
        st.subheader("♻️ Reciclar & Otimizar Cards no Lugar (Zero Duplicatas no Anki)")
        st.caption(
            "Compacta cards grandes/verbosos **ou** enriquece cards rasos para o Padrão V5 (com 🗺️ Visão do Tema Maior) e **substitui diretamente a nota original no seu Anki**, mantendo 100% do seu agendamento de revisões."
        )

        modo_otim = st.selectbox(
            "Modo de Reciclagem",
            [
                "Automático (Enriquecer rasos / Compactar longos)",
                "Compactar & Organizar Cards Grandes (Anti-textão)",
                "Enriquecer Cards Rasos (Adicionar Tema Maior)",
            ],
        )

        col_eq1, col_eq2, col_eq3 = st.columns([1.6, 1.1, 1.3])
        filtro_enriq = col_eq1.text_input("Filtrar tema ou palavra (opcional)", placeholder="Ex: Nefrologia, sepse, hipertensão...")
        if "Compactar" in modo_otim:
            lim_chars = col_eq2.slider("Mínimo de caracteres (grandes)", 180, 900, 320)
        else:
            lim_chars = col_eq2.slider("Verso até X caracteres (rasos)", 80, 600, 240)
        foco_enriq = col_eq3.text_input("Instrução extra (opcional)", placeholder="Ex: manter doses e criar tabela")

        candidatos = []
        filtro_low = filtro_enriq.strip().lower()
        for item in indice_acervo:
            if filtro_low and filtro_low not in item["search"]:
                continue
            if "Compactar" in modo_otim:
                if item["len_total"] >= lim_chars:
                    candidatos.append(item["card"])
            elif "Enriquecer" in modo_otim and "Compactar" not in modo_otim:
                if item["len_v"] <= lim_chars or (filtro_low and item["sem_mapa"]):
                    candidatos.append(item["card"])
            else:
                if item["len_total"] >= 350 or item["len_v"] <= lim_chars:
                    candidatos.append(item["card"])

        st.caption(f"Encontrados **{len(candidatos)}** cards elegíveis para reciclagem.")
        col_btn1, col_btn2 = st.columns([1.3, 1])
        qtd_rec = col_btn2.slider("Quantidade por lote", 1, 5, 4)
        if col_btn1.button(f"♻️ Gerar Versão Reciclada V5 ({min(qtd_rec, len(candidatos))} cards)", type="primary", use_container_width=True):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            elif not candidatos:
                st.info("Nenhum card encontrado com esse filtro. Ajuste o tamanho ou o tema.")
            else:
                try:
                    amostra = random.sample(candidatos, min(qtd_rec, len(candidatos)))
                    with st.spinner("Reciclando lote para o Padrão V5 (mantendo vínculo exato com as notas originais)..."):
                        st.session_state.cards_enriquecidos = ai_engine.otimizar_ou_enriquecer_cards_ia(
                            api_key, amostra, modo=modo_otim, foco_extra=foco_enriq, modelo=modelo_ia
                        )
                except Exception as e:
                    st.error(f"Erro na reciclagem IA: {e}")

        if st.session_state.cards_enriquecidos:
            st.markdown("---")
            anki_bridge.render_anki_recycle_widget(st.session_state.cards_enriquecidos, widget_id="tab_rec_widget")
            if st.button("💾 Atualizar também no Acervo do Site (Nuvem)", key="rep_site_tab", use_container_width=True):
                n_rep = substituir_cards_no_acervo_site(st.session_state.cards_enriquecidos)
                st.success(f"♻️ {n_rep} card(s) atualizados no acervo do site (backup automático salvo)!")
            anki_bridge.renderizar_comparativo_reciclagem(st.session_state.cards_enriquecidos, modo_escuro=modo_escuro_cards, altura=580)

    # 2. Raio-X de Lacunas
    with tab_gap:
        st.subheader("🔍 Raio-X de Lacunas do Tema")
        st.caption("A IA audita todos os cards que você JÁ possui sobre um tema, desenha o mapa mental da prova e gera 5 cards V5 apenas para o que falta.")
        col_g1, col_g2, col_g3 = st.columns([2, 1.2, 1])
        tema_gap = col_g1.text_input("Tema / Doença para auditar", placeholder="Ex: Pancreatite Aguda, Pré-eclâmpsia, Cirrose, Trauma...")
        banca_gap = col_g2.text_input("Banca Alvo", value=cfg.get("prova_alvo", "USP / ENARE"))
        if col_g3.button("🔎 Fazer Raio-X", type="primary", use_container_width=True):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            elif not tema_gap.strip():
                st.warning("Digite um tema para analisar.")
            else:
                try:
                    cards_tema = buscar_relacionados(tema_gap, limite=40)
                    st.toast(f"{len(cards_tema)} cards encontrados sobre '{tema_gap}' no seu baralho!", icon="📚")
                    with st.spinner(f"Auditando seus {len(cards_tema)} cards sobre {tema_gap}..."):
                        analise, novos_gap = ai_engine.analisar_lacunas_tema_ia(api_key, tema_gap, banca_gap, cards_tema, modelo=modelo_ia)
                        st.session_state.gap_resultado = analise
                        st.session_state.gap_cards = novos_gap
                except Exception as e:
                    st.error(f"Erro no Raio-X: {e}")

        if st.session_state.gap_resultado:
            with st.container(border=True):
                st.markdown(st.session_state.gap_resultado)
            if st.session_state.gap_cards:
                st.markdown(f"### ⚡ Cards V5 para Preencher Lacunas ({len(st.session_state.gap_cards)})")
                anki_bridge.render_anki_send_widget(st.session_state.gap_cards, widget_id="gap_v5_sender")
                anki_bridge.renderizar_preview_anki(st.session_state.gap_cards, modo_escuro=modo_escuro_cards, altura=540)

    # 3. Casos Clínicos / Questões baseadas no Baralho
    with tab_caso:
        st.subheader("🩺 Simulador de Casos Clínicos do SEU Baralho")
        st.caption("Transforma seus flashcards reais em vinhetas clínicas inéditas (A–E) estilo Residência Médica.")
        col_q1, col_q2 = st.columns([2, 1])
        filtro_caso = col_q1.text_input("Tema específico (deixe vazio para sortear do baralho inteiro)", placeholder="Ex: Cardiologia, Pediatria, AVC...")
        if col_q2.button("🎲 Gerar Questão Inédita", type="primary", use_container_width=True):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            elif not acervo:
                st.warning("Seu acervo está vazio. Importe seus cards primeiro.")
            else:
                try:
                    base = buscar_relacionados(filtro_caso, limite=10) if filtro_caso.strip() else random.sample(acervo, min(5, len(acervo)))
                    if not base:
                        base = random.sample(acervo, min(5, len(acervo)))
                    with st.spinner("Elaborando caso clínico inédito baseado no seu Anki..."):
                        st.session_state.questao_atual = ai_engine.gerar_questao_clinica_ia(api_key, base, banca=cfg.get("prova_alvo", "USP / ENARE"), modelo=modelo_ia)
                        st.session_state.questao_cards_v5 = []
                except Exception as e:
                    st.error(f"Erro ao gerar questão: {e}")

        q = st.session_state.questao_atual
        if q and q.get("enunciado"):
            with st.container(border=True):
                st.markdown(f"**Tema:** `{q.get('tema', 'Residência')}`")
                st.markdown(q["enunciado"])
                alts = q.get("alternativas", {})
                escolha = st.radio(
                    "Selecione sua resposta:",
                    list(alts.keys()),
                    format_func=lambda k: f"{k}) {alts[k]}",
                    key="resp_questao_ia",
                )
                c_ver, c_err, c_v5 = st.columns(3)
                if c_ver.button("✅ Conferir Gabarito", type="primary", use_container_width=True):
                    if escolha == q.get("correta"):
                        st.success(f"🎉 Gabarito {q['correta']} — Você acertou!")
                    else:
                        st.error(f"❌ Gabarito correto: {q.get('correta')}. Você marcou {escolha}.")
                    st.info(q.get("comentario", ""))
                if c_err.button("📝 Salvar no Caderno de Erros", use_container_width=True):
                    dados["erros"].insert(0, {
                        "data": date.today().isoformat(),
                        "area": "Clínica Médica",
                        "tema": q.get("tema", "Questão IA"),
                        "motivo": q.get("comentario", "")[:450],
                        "convertido": False,
                    })
                    salvar_dados(dados)
                    st.success("Adicionado ao Caderno de Erros!")
                if c_v5.button("⚡ Virar Card V5 Estratégico", use_container_width=True):
                    if api_key:
                        try:
                            with st.spinner("Criando card V5 desta questão..."):
                                st.session_state.questao_cards_v5 = ai_engine.gerar_flashcards_ia(
                                    api_key=api_key,
                                    conteudo=f"Questão: {q['enunciado']}\nGabarito ({q.get('correta')}): {q.get('comentario', '')}",
                                    area="Clínica Médica",
                                    subtema=q.get("tema", ""),
                                    quantidade=1,
                                    foco_frente="Vinheta Clínica de Prova",
                                    modelo=modelo_ia,
                                )
                        except Exception as e:
                            st.error(f"Erro ao gerar card: {e}")

            if st.session_state.questao_cards_v5:
                anki_bridge.render_anki_send_widget(st.session_state.questao_cards_v5, widget_id="caso_v5_sender")
                anki_bridge.renderizar_preview_anki(st.session_state.questao_cards_v5, modo_escuro=modo_escuro_cards, altura=420)

    # 4. Chat Preceptor RAG (usando st.form para não vazar para as outras abas!)
    with tab_chat:
        st.subheader("💬 Chat Preceptor com Memória do seu Anki")
        st.caption("Pergunte qualquer dúvida clínica: a IA consulta até 15 cards do seu baralho, conecta ao tema maior e cria cards V5.")

        if st.session_state.chat_preceptor:
            for msg in st.session_state.chat_preceptor:
                with st.chat_message(msg["role"]):
                    st.markdown(msg["content"])

        with st.form("form_chat_preceptor", clear_on_submit=True):
            pergunta_chat = st.text_input(
                "Sua pergunta ao Preceptor",
                placeholder="Ex: Quais critérios de gravidade da pancreatite eu já tenho no meu Anki e como fechar o algoritmo completo?",
            )
            c_env, c_limp = st.columns([3, 1])
            enviado = c_env.form_submit_button("💬 Perguntar ao Preceptor", type="primary", use_container_width=True)
            limpar = c_limp.form_submit_button("🧹 Limpar Chat", use_container_width=True)

        if limpar:
            st.session_state.chat_preceptor = []
            st.session_state.chat_cards_v5 = []
            st.rerun()

        if enviado and pergunta_chat.strip():
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            else:
                try:
                    st.session_state.chat_preceptor.append({"role": "user", "content": pergunta_chat.strip()})
                    relacionados_chat = buscar_relacionados(pergunta_chat, limite=15)
                    with st.spinner(f"Consultando {len(relacionados_chat)} cards do seu baralho..."):
                        resp_ia = ai_engine.chat_preceptor_acervo_ia(
                            api_key, pergunta_chat.strip(), relacionados_chat, st.session_state.chat_preceptor, modelo=modelo_ia
                        )
                    st.session_state.chat_preceptor.append({"role": "assistant", "content": resp_ia})
                    st.session_state.chat_cards_v5 = []
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro no chat IA: {e}")

        if st.session_state.chat_preceptor and st.session_state.chat_preceptor[-1]["role"] == "assistant":
            if st.button("🃏 Transformar Última Explicação em 3 Cards V5 Estratégicos"):
                if api_key:
                    try:
                        ultima = st.session_state.chat_preceptor[-1]["content"]
                        with st.spinner("Gerando 3 cards V5 da explicação do Preceptor..."):
                            st.session_state.chat_cards_v5 = ai_engine.gerar_flashcards_ia(
                                api_key=api_key,
                                conteudo=ultima,
                                area="Clínica Médica",
                                quantidade=3,
                                modelo=modelo_ia,
                            )
                    except Exception as e:
                        st.error(f"Erro ao gerar cards: {e}")
        if st.session_state.chat_cards_v5:
            anki_bridge.render_anki_send_widget(st.session_state.chat_cards_v5, widget_id="chat_v5_sender")
            anki_bridge.renderizar_preview_anki(st.session_state.chat_cards_v5, modo_escuro=modo_escuro_cards, altura=500)


# ========================
# PÁGINA 5: RESUMOS NOTION STUDIO
# ========================
elif pagina == "📓 Resumos Notion Studio":
    st.title("📓 Resumos Notion Studio")
    st.caption("Compile resumos master direto do seu baralho Anki, otimize páginas do Notion e sincronize tudo em alça fechada")

    notion_token_srv, notion_parent_srv = notion_engine.obter_credenciais_notion()
    with st.expander("🔌 Integração Direta com Notion API (Opcional — enviar e puxar páginas em 1 clique)"):
        c_nt1, c_nt2 = st.columns(2)
        notion_token = c_nt1.text_input("NOTION_TOKEN (Internal Integration Secret)", value=notion_token_srv, type="password")
        notion_parent = c_nt2.text_input("NOTION_PARENT_PAGE_ID (ID da página-mãe no Notion)", value=notion_parent_srv)
        if notion_token:
            ok_n, msg_n = notion_engine.testar_notion_api(notion_token)
            if ok_n:
                st.success(f"✅ {msg_n}")
            else:
                st.warning(msg_n)
        else:
            st.caption(
                "Sem API configurada, você ainda pode **copiar/baixar em Markdown perfeito para o Notion** (basta colar com Ctrl+V em qualquer página do Notion). "
                "Para envio em 1 clique, crie uma integração em `notion.so/my-integrations`, compartilhe sua página-mãe com ela e salve `NOTION_TOKEN` e `NOTION_PARENT_PAGE_ID` nos Secrets."
            )

    tab_comp, tab_otim, tab_bib = st.tabs([
        "🧱 Compilar Resumo do Anki",
        "✨ Otimizar Resumo do Notion",
        f"📚 Biblioteca de Resumos ({len(dados.get('resumos_notion', []))})",
    ])

    # Tab 1: Compilar Resumo Master a partir do Anki
    with tab_comp:
        st.subheader("🧱 Compilar Resumo Master para o Notion")
        st.caption("A IA lê até 50 flashcards reais do seu Anki sobre o tema escolhido e compila um Resumo Master estruturado com Callouts, Tabelas, Algoritmo de Conduta e Checklist.")
        col_nc1, col_nc2, col_nc3 = st.columns([2, 1.2, 1.2])
        tema_not = col_nc1.text_input("Tema do Resumo", placeholder="Ex: Pancreatite Aguda, Cetoacidose Diabética, Pré-eclâmpsia...")
        area_not = col_nc2.selectbox("Grande Área", GRANDES_AREAS, key="not_area")
        banca_not = col_nc3.text_input("Banca Foco", value=cfg.get("prova_alvo", "USP / ENARE"), key="not_banca")
        mat_extra_not = st.text_area("Anotações extras / diretriz para fundir no resumo (opcional)", height=90)

        if st.button("🚀 Compilar Resumo Master (Anki → Notion)", type="primary"):
            if not api_key:
                st.error("Configure a Gemini API na barra lateral.")
            elif not tema_not.strip():
                st.warning("Informe o tema do resumo.")
            else:
                try:
                    cards_tema = buscar_relacionados(tema_not, limite=50)
                    st.toast(f"{len(cards_tema)} cards do seu Anki usados na compilação!", icon="📚")
                    with st.spinner(f"Compilando Resumo Master de {tema_not} a partir de {len(cards_tema)} cards..."):
                        resumo_md = notion_engine.compilar_resumo_notion_ia(
                            api_key=api_key,
                            tema=tema_not.strip(),
                            area=area_not,
                            banca=banca_not,
                            cards_tema=cards_tema,
                            material_extra=mat_extra_not,
                            modelo=modelo_ia,
                        )
                        st.session_state.notion_resumo_atual = resumo_md
                        st.session_state.notion_titulo_atual = f"{tema_not.strip()} ({area_not})"
                        st.session_state.notion_cards_v5 = []
                except Exception as e:
                    st.error(f"Erro ao compilar resumo: {e}")

    # Tab 2: Otimizar Resumo Existente do Notion
    with tab_otim:
        st.subheader("✨ Otimizar Resumo Existente do Notion")
        st.caption("Cole seu resumo atual do Notion, suba um `.md`/`.txt` ou puxe direto pela API do Notion para condensar, enriquecer ou cruzar com seu baralho Anki.")

        if notion_token:
            col_pull1, col_pull2 = st.columns([2, 1])
            busca_pag = col_pull1.text_input("Buscar página no seu Notion", placeholder="Digite parte do título...")
            if col_pull2.button("🔎 Buscar no Notion", use_container_width=True):
                try:
                    st.session_state["_notion_pags"] = notion_engine.listar_paginas_notion(notion_token, busca_pag)
                except Exception as e:
                    st.error(f"Erro ao buscar no Notion: {e}")
            pags = st.session_state.get("_notion_pags", [])
            if pags:
                pag_sel = st.selectbox("Selecione a página do Notion para importar:", pags, format_func=lambda p: p["titulo"])
                if st.button("⬇️ Carregar Conteúdo da Página do Notion"):
                    try:
                        st.session_state.notion_texto_otimizar = notion_engine.ler_pagina_notion_markdown(notion_token, pag_sel["id"])
                        st.session_state.notion_titulo_atual = f"{pag_sel['titulo']} (Otimizado)"
                        st.success(f"Página '{pag_sel['titulo']}' carregada!")
                    except Exception as e:
                        st.error(f"Erro ao ler página: {e}")

        up_md = st.file_uploader("Ou suba um arquivo exportado do Notion (.md / .txt)", type=["md", "txt"])
        if up_md is not None:
            st.session_state.notion_texto_otimizar = up_md.read().decode("utf-8", errors="ignore")

        texto_resumo_in = st.text_area(
            "Cole seu resumo do Notion aqui:",
            value=st.session_state.notion_texto_otimizar,
            height=200,
            placeholder="Cole o texto ou Markdown da sua página do Notion...",
        )
        col_o1, col_o2 = st.columns([1.8, 1])
        obj_otim = col_o1.selectbox(
            "Tipo de Otimização",
            [
                "Auditoria Completa: Condensar + Enriquecer com Pegadinhas + Cruzar com Meu Anki",
                "Condensar & Organizar (Anti-textão em Tabelas, Callouts e Checklist)",
                "Enriquecer com Condutas Práticas, Doses e Pegadinhas de Banca",
            ],
        )
        cruzar_anki = col_o2.checkbox("Cruzar com meu Baralho Anki", value=True)

        if st.button("✨ Otimizar Resumo para Notion", type="primary"):
            if not api_key:
                st.error("Configure a Gemini API na barra lateral.")
            elif not texto_resumo_in.strip():
                st.warning("Cole ou importe um resumo primeiro.")
            else:
                try:
                    rel_not = buscar_relacionados(texto_resumo_in[:600], limite=30) if cruzar_anki else []
                    with st.spinner(f"Otimizando resumo (cruzando com {len(rel_not)} cards do seu Anki)..."):
                        otim_md = notion_engine.otimizar_resumo_notion_ia(
                            api_key=api_key,
                            resumo_atual=texto_resumo_in,
                            objetivo=obj_otim,
                            banca=cfg.get("prova_alvo", "USP / ENARE"),
                            cards_relacionados=rel_not,
                            modelo=modelo_ia,
                        )
                        st.session_state.notion_resumo_atual = otim_md
                        if not st.session_state.notion_titulo_atual:
                            st.session_state.notion_titulo_atual = f"Resumo Otimizado ({date.today().isoformat()})"
                        st.session_state.notion_cards_v5 = []
                except Exception as e:
                    st.error(f"Erro ao otimizar resumo: {e}")

    # Resultado ativo do Studio (compartilhado entre Compilar e Otimizar)
    if st.session_state.notion_resumo_atual:
        st.markdown("---")
        st.subheader(f"📄 Resumo Pronto para Notion: {st.session_state.notion_titulo_atual}")
        ac1, ac2, ac3, ac4 = st.columns(4)
        if ac1.button("💾 Salvar na Biblioteca", type="primary", use_container_width=True):
            dados["resumos_notion"].insert(0, {
                "data": date.today().isoformat(),
                "titulo": st.session_state.notion_titulo_atual or "Resumo Master",
                "markdown": st.session_state.notion_resumo_atual,
            })
            salvar_dados(dados)
            st.success("Resumo salvo na biblioteca (nuvem)!")
        ac2.download_button(
            "⬇️ Baixar .md (Notion)",
            data=st.session_state.notion_resumo_atual.encode("utf-8"),
            file_name=f"{(st.session_state.notion_titulo_atual or 'resumo').replace(' ', '_')}.md",
            mime="text/markdown",
            use_container_width=True,
        )
        if ac3.button("📤 Enviar Direto ao Notion", use_container_width=True, disabled=not (notion_token and notion_parent)):
            try:
                with st.spinner("Criando página formatada no seu Notion..."):
                    url_pag = notion_engine.enviar_resumo_para_notion(
                        notion_token,
                        notion_parent,
                        st.session_state.notion_titulo_atual or "Resumo Residência OS",
                        st.session_state.notion_resumo_atual,
                    )
                    st.success(f"✅ Enviado para o Notion! [Abrir página]({url_pag})")
            except Exception as e:
                st.error(f"Erro ao enviar para o Notion: {e}")
        if ac4.button("⚡ Gerar Cards V5 das Lacunas", use_container_width=True):
            if api_key:
                try:
                    with st.spinner("Gerando 5 cards V5 apenas das lacunas deste resumo (Alça Fechada)..."):
                        rel_res = buscar_relacionados(st.session_state.notion_resumo_atual[:800], limite=12)
                        st.session_state.notion_cards_v5 = ai_engine.gerar_flashcards_ia(
                            api_key=api_key,
                            conteudo=st.session_state.notion_resumo_atual,
                            area="Clínica Médica",
                            subtema=st.session_state.notion_titulo_atual,
                            quantidade=5,
                            cards_existentes=rel_res,
                            modelo=modelo_ia,
                        )
                except Exception as e:
                    st.error(f"Erro ao gerar cards do resumo: {e}")

        t_vis, t_md = st.tabs(["👁️ Visualização", "📋 Markdown (Copiar e Colar no Notion)"])
        with t_vis:
            with st.container(border=True):
                st.markdown(st.session_state.notion_resumo_atual)
        with t_md:
            st.code(st.session_state.notion_resumo_atual, language="markdown")

        if st.session_state.notion_cards_v5:
            st.markdown("### ⚡ Cards V5 Gerados a partir do Resumo")
            anki_bridge.render_anki_send_widget(st.session_state.notion_cards_v5, widget_id="not_v5_sender")
            anki_bridge.renderizar_preview_anki(st.session_state.notion_cards_v5, modo_escuro=modo_escuro_cards, altura=500)

    # Tab 3: Biblioteca de Resumos
    with tab_bib:
        resumos_salvos = dados.get("resumos_notion", [])
        if not resumos_salvos:
            st.info("Nenhum resumo salvo ainda. Compile ou otimize seu primeiro resumo nas abas ao lado!")
        else:
            for idx_r, r in enumerate(resumos_salvos):
                with st.expander(f"📓 {r.get('titulo', 'Resumo')} ({r.get('data', '')})"):
                    st.markdown(r.get("markdown", ""))
                    cb1, cb2 = st.columns([1, 1])
                    cb1.download_button(
                        "⬇️ Baixar .md",
                        data=r.get("markdown", "").encode("utf-8"),
                        file_name=f"{r.get('titulo', 'resumo').replace(' ', '_')}.md",
                        mime="text/markdown",
                        key=f"dl_res_{idx_r}",
                    )
                    if cb2.button("✨ Carregar no Otimizador", key=f"load_res_{idx_r}"):
                        st.session_state.notion_texto_otimizar = r.get("markdown", "")
                        st.session_state.notion_titulo_atual = r.get("titulo", "")
                        st.success("Carregado! Vá na aba '✨ Otimizar Resumo do Notion'.")


# ========================
# PÁGINA 6: ANKI, SEGURANÇA & SENHA
# ========================
elif pagina == "🔄 Anki, Segurança & Senha":
    st.title("🔄 Anki em Tempo Real, Segurança & Senha Privada")
    st.caption("Ponte direta pelo navegador preservando HTML + note_id • Proteção blindada contra exclusões")

    anki_bridge.render_anki_hub_widget()

    with st.container(border=True):
        st.subheader("📦 Importar Cards para a Nuvem (.json da API acima ou backup .apkg)")
        st.caption("💡 Dica: importar pelo `.json` puxado do botão verde acima vincula o `note_id` exato de cada card, garantindo reciclagem 100% no lugar sem duplicatas!")
        modo_import = st.radio(
            "Modo de importação",
            [
                "Substituir acervo do site (recomendado — limpa o antigo e evita duplicatas)",
                "Mesclar com o acervo atual (adiciona apenas novos)",
            ],
            index=0,
        )
        arquivo = st.file_uploader("Envie o arquivo .json puxado do Anki acima ou um backup .apkg", type=["json", "apkg"])
        if arquivo and st.button("Sincronizar com Acervo da Nuvem", type="primary"):
            try:
                with st.spinner("Processando e sincronizando cards..."):
                    if arquivo.name.endswith(".json"):
                        extraidos = json.loads(arquivo.read().decode("utf-8"))
                    else:
                        extraidos = anki_sync.extrair_cards_apkg(arquivo.read())

                    if modo_import.startswith("Substituir"):
                        anki_sync.criar_backup_acervo(acervo)
                        vistos = set()
                        limpos = []
                        for e in extraidos:
                            chave = srs_engine.texto_plano_card(e.get("frente", "")).lower()
                            if chave and chave not in vistos and "atualize para a versão mais recente do anki" not in chave:
                                vistos.add(chave)
                                limpos.append(e)
                        atualizar_acervo(limpos)
                        st.success(f"Acervo substituído com sucesso! Backup anterior salvo automaticamente. Total limpo: {len(limpos)} cards.")
                    else:
                        frentes_existentes = {item["fp_low"] for item in indice_acervo}
                        novos = [
                            e for e in extraidos
                            if srs_engine.texto_plano_card(e.get("frente", "")).lower() not in frentes_existentes
                            and srs_engine.texto_plano_card(e.get("frente", ""))
                        ]
                        atualizar_acervo(novos + acervo)
                        st.success(f"{len(novos)} novos cards adicionados ao acervo (total: {len(st.session_state.acervo)})!")
                    st.rerun()
            except Exception as e:
                st.error(f"Erro ao importar arquivo: {e}")

    with st.expander("🔐 Como Ativar Sua Senha Privada (Apenas Você Entra no Site)", expanded=not bool(senha_mestra)):
        if senha_mestra:
            st.success("✅ Senha privada (`APP_SENHA`) ATIVA! Ninguém entra sem sua senha.")
        else:
            st.warning("⚠️ Senha privada ainda não configurada. Ative em 15 segundos:")
        st.markdown(
            """
            1. No **Streamlit Cloud**, clique em **Manage app** (canto inferior direito) → **⋮ → Settings → Secrets**.
            2. Cole as chaves abaixo (substituindo pelos seus valores) e clique em **Save**:
            ```toml
            APP_SENHA = "ColoqueSuaSenhaForteAqui"
            GEMINI_API_KEY = "AIza..."
            GITHUB_TOKEN = "ghp_..."
            # Opcionais para integração direta com Notion:
            NOTION_TOKEN = "ntn_..."
            NOTION_PARENT_PAGE_ID = "id-da-pagina-mae-do-notion"
            ```
            3. O site reinicia automaticamente já trancado pela sua senha e nunca expõe suas chaves no GitHub!
            """
        )

    with st.expander("🛡️ Segurança, Zerar Acervo do Site & Restaurar Backup"):
        st.info(
            "**Blindagem ativa no Anki:** O site possui trava de código (whitelist) que bloqueia 100% qualquer comando de exclusão (`deleteNotes`, `deleteDecks`). "
            "A reciclagem usa `updateNoteFields` no lugar (zero duplicatas, mantendo revisões)."
        )
        st.caption("⚠️ Zerar abaixo limpa **apenas os cards salvos no site/GitHub** (e cria backup automático antes). Seu Anki Desktop **não é alterado**.")
        confirma_zerar = st.checkbox("Confirmo que quero zerar os cards atuais do site para reimportar limpo da API")
        col_z1, col_z2 = st.columns(2)
        if col_z1.button("🗑️ Zerar Acervo do Site Agora", disabled=not confirma_zerar, use_container_width=True):
            anki_sync.criar_backup_acervo(acervo)
            st.session_state.estudo_idx = 0
            atualizar_acervo([])
            st.success("Acervo do site zerado! (Backup automático criado caso queira desfazer.)")
            st.rerun()
        if col_z2.button("♻️ Restaurar Último Backup do Site", use_container_width=True):
            bk = anki_sync.restaurar_backup_acervo()
            if bk is not None:
                atualizar_acervo(bk)
                st.success(f"Backup restaurado com sucesso ({len(bk)} cards)!")
                st.rerun()
            else:
                st.warning("Nenhum backup anterior encontrado ainda.")

    st.markdown("---")
    st.subheader(f"📚 Explorar Acervo ({len(acervo):,} cards)")
    busca_acervo = st.text_input("Pesquisar no acervo completo", placeholder="Digite palavra-chave, doença, droga ou tag...")
    busca_low = busca_acervo.strip().lower()
    filtrados = []
    for item in indice_acervo:
        if not busca_low or busca_low in item["search"]:
            filtrados.append({
                "Frente": item["fp"][:160],
                "Verso": item["vp"][:200],
                "Tags": ", ".join(item["tags"]),
                "ID Anki": item["card"].get("note_id", "—"),
                "Origem": item["card"].get("origem", ""),
            })
            if len(filtrados) >= 100 and not busca_low:
                break
    st.caption(f"Exibindo {min(100, len(filtrados))} cards")
    if filtrados:
        st.dataframe(pd.DataFrame(filtrados[:100]), use_container_width=True, hide_index=True)
