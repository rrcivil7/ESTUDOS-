import json
import os
import random
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from ai_engine import (
    MODELO_IA_PADRAO,
    analisar_lacunas_tema_ia,
    chat_preceptor_acervo_ia,
    explicar_card_ia,
    gerar_flashcards_ia,
    gerar_questao_clinica_ia,
    otimizar_ou_enriquecer_cards_ia,
    refinar_card_individual_ia,
)
from anki_bridge import (
    ativar_cola_print,
    render_anki_hub_widget,
    render_anki_send_widget,
    render_anki_sidebar_status,
    renderizar_preview_anki,
)
from anki_sync import (
    buscar_cards_relacionados,
    carregar_acervo_nuvem,
    criar_backup_acervo,
    extrair_cards_apkg,
    restaurar_backup_acervo,
    salvar_acervo_nuvem,
)
from srs_engine import (
    calcular_sm2,
    card_id,
    limpar_html_card,
    montar_fila_estudo,
    normalizar_tags,
    renderizar_conteudo_card_html,
    texto_plano_card,
)
from styles import inject_custom_css

load_dotenv()

st.set_page_config(
    page_title="Residência OS • Central de Estudos",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_custom_css()

# Bloqueio opcional de acesso privado (caso APP_SENHA esteja nos Secrets/.env)
senha_mestra = ""
try:
    senha_mestra = st.secrets.get("APP_SENHA", "")
except Exception:
    pass
senha_mestra = senha_mestra or os.getenv("APP_SENHA", "")

if senha_mestra and not st.session_state.get("autenticado_estudos"):
    st.markdown("## 🔒 Acesso Privado • Residência OS")
    senha_dig = st.text_input("Digite sua senha de acesso:", type="password")
    if st.button("Entrar", type="primary"):
        if senha_dig == senha_mestra:
            st.session_state["autenticado_estudos"] = True
            st.rerun()
        else:
            st.error("Senha incorreta.")
    st.stop()

ativar_cola_print()

ARQUIVO_DADOS = Path("dados_estudos.json")
GRANDES_AREAS = [
    "Clínica Médica",
    "Cirurgia Geral",
    "Ginecologia e Obstetrícia",
    "Pediatria",
    "Medicina Preventiva",
    "Neurologia / Neurocirurgia",
]


def carregar_dados_locais() -> dict:
    padrao = {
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
    }
    if ARQUIVO_DADOS.exists():
        try:
            d = json.loads(ARQUIVO_DADOS.read_text(encoding="utf-8"))
            for k, v in padrao.items():
                if k not in d:
                    d[k] = v
            return d
        except Exception:
            pass
    return padrao


def salvar_dados_locais(dados: dict):
    ARQUIVO_DADOS.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


def substituir_cards_no_acervo_site(novos_cards: list[dict]) -> int:
    """Substitui os cards originais correspondentes no acervo do site, criando backup automático antes."""
    acervo_atual = st.session_state.acervo
    if not acervo_atual or not novos_cards:
        return 0
    criar_backup_acervo(acervo_atual)
    trocados = 0
    for nc in novos_cards:
        orig_plana = nc.get("_orig_frente_plana", "")
        orig_nid = nc.get("note_id")
        limpo = {
            "frente": nc["frente"],
            "verso": nc["verso"],
            "tags": nc.get("tags", []),
            "origem": nc.get("origem", "Otimizado V5 IA"),
        }
        if orig_nid:
            limpo["note_id"] = orig_nid
        for idx_a, ca in enumerate(acervo_atual):
            mesmo_nid = orig_nid and ca.get("note_id") == orig_nid
            mesma_frente = orig_plana and texto_plano_card(ca.get("frente", "")) == orig_plana
            if mesmo_nid or mesma_frente:
                acervo_atual[idx_a] = limpo
                trocados += 1
                break
    if trocados:
        st.session_state.acervo = acervo_atual
        salvar_acervo_nuvem(acervo_atual)
    return trocados


# Inicialização de estado
defaults = {
    "dados": None,
    "acervo": None,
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
}
for k, v in defaults.items():
    if k not in st.session_state:
        if k == "dados":
            st.session_state[k] = carregar_dados_locais()
        elif k == "acervo":
            st.session_state[k] = carregar_acervo_nuvem()
        else:
            st.session_state[k] = v

dados = st.session_state.dados
cfg = dados["config"]
acervo = st.session_state.acervo


# ========================
# SIDEBAR
# ========================
with st.sidebar:
    st.markdown("## 🧠 Residência OS")
    st.caption("Cards V5 Estratégicos • Zero Cloze • Anki Blindado")

    render_anki_sidebar_status()

    st.markdown("---")
    pagina = st.radio(
        "Navegação",
        [
            "📊 Dashboard & Simulados",
            "🧠 Estudo Ativo (SRS)",
            "⚡ Gerador V5 + Alça Fechada",
            "🧬 IA Pro sobre seu Anki",
            "🔄 Conexão Anki & Acervo",
        ],
        label_visibility="collapsed",
    )

    st.markdown("---")
    st.markdown("### ⚙️ Motor IA & Visual")

    # Carrega chave do servidor sem expor no campo
    api_key_srv = ""
    try:
        api_key_srv = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        pass
    api_key_srv = api_key_srv or os.getenv("GEMINI_API_KEY", "")

    if api_key_srv:
        st.caption("✅ Gemini API conectada via servidor")
        api_key = api_key_srv
    else:
        api_key = st.text_input("Chave Gemini API", value="", type="password")

    modelo_ia = st.selectbox(
        "Modelo IA",
        ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-4-hydrogen"],
        index=0,
    )
    modo_escuro_cards = st.toggle(
        "🌙 Modo Escuro nos Cards (AnkiDroid)",
        value=bool(cfg.get("modo_escuro_cards", True)),
    )
    cfg["modo_escuro_cards"] = modo_escuro_cards

    with st.expander("🎯 Meta & Prova Alvo"):
        cfg["prova_alvo"] = st.text_input("Prova Alvo", value=cfg.get("prova_alvo", "USP / ENARE"))
        data_atual = date.fromisoformat(cfg.get("data_prova", "2027-11-15"))
        nova_data = st.date_input("Data da Prova", value=data_atual)
        cfg["data_prova"] = nova_data.isoformat()
        cfg["meta_diaria_cards"] = st.number_input(
            "Meta Diária (Cards)",
            min_value=5,
            max_value=300,
            value=int(cfg.get("meta_diaria_cards", 40)),
        )
        if st.button("Salvar Metas", use_container_width=True):
            salvar_dados_locais(dados)
            st.success("Metas salvas!")


# ========================
# PÁGINA 1: DASHBOARD & SIMULADOS
# ========================
if pagina == "📊 Dashboard & Simulados":
    st.title("📊 Dashboard de Performance")
    st.caption(f"Rumo à **{cfg['prova_alvo']}** • Visão em tempo real do seu preparo")

    hoje_str = date.today().isoformat()
    revisados_hoje = dados["historico_revisoes"].get(hoje_str, 0)
    meta_hoje = max(1, int(cfg.get("meta_diaria_cards", 40)))
    dias_prova = (date.fromisoformat(cfg["data_prova"]) - date.today()).days

    simulados = dados.get("simulados", [])
    media_simulados = (
        round(sum(s["acertos"] / max(1, s["total"]) * 100 for s in simulados) / len(simulados), 1)
        if simulados
        else 0.0
    )

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Contagem Regressiva</div><div class="kpi-value">{max(0, dias_prova)}d</div><div class="kpi-sub">{cfg["prova_alvo"]}</div></div>',
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Acervo Anki</div><div class="kpi-value">{len(acervo):,}</div><div class="kpi-sub">Cards sincronizados</div></div>',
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
                        salvar_dados_locais(dados)
                        st.success("Simulado registrado!")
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
                    salvar_dados_locais(dados)
                    st.success("Erro salvo no caderno!")
                    st.rerun()

        if st.session_state.erro_card_v5:
            st.markdown("### ✨ Card V5 Gerado a partir do Erro")
            render_anki_send_widget(st.session_state.erro_card_v5, widget_id="err_v5_sender")
            renderizar_preview_anki(st.session_state.erro_card_v5, modo_escuro=modo_escuro_cards, altura=420)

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
                            with st.spinner("Montando card V5 estratégico com Visão do Tema Maior..."):
                                novos_err = gerar_flashcards_ia(
                                    api_key=api_key,
                                    conteudo=f"Erro em questão de {err['area']} sobre {err['tema']}: {err['motivo']}",
                                    area=err["area"],
                                    subtema=err["tema"],
                                    quantidade=1,
                                    foco_frente="Vinheta Clínica de Prova",
                                    cards_existentes=buscar_cards_relacionados(acervo, err["tema"], limite=6),
                                    modelo=modelo_ia,
                                )
                                if novos_err:
                                    st.session_state.erro_card_v5 = novos_err
                                    dados["erros"][idx]["convertido"] = True
                                    salvar_dados_locais(dados)
                                    st.rerun()


# ========================
# PÁGINA 2: ESTUDO ATIVO (SRS)
# ========================
elif pagina == "🧠 Estudo Ativo (SRS)":
    st.title("🧠 Estudo Ativo (Revisão Espaçada)")
    st.caption("Renderização fiel dos seus cards HTML V4/V5 • Enriquecimento com IA em 1 clique")

    todas_tags = sorted({t for c in acervo for t in normalizar_tags(c.get("tags", []))})
    col_f1, col_f2, col_f3 = st.columns([1.2, 1.5, 1])
    tag_sel = col_f1.selectbox("Filtrar por Tag", ["Todas"] + todas_tags)
    busca_srs = col_f2.text_input("Buscar no card", placeholder="Ex: sepse, pré-eclâmpsia, rim, ATLS...")
    apenas_pend = col_f3.checkbox("Apenas pendentes hoje", value=True)

    fila = montar_fila_estudo(acervo, dados["srs"], filtro_tag=tag_sel, busca=busca_srs, apenas_pendentes=apenas_pend, limite=50)

    if not fila:
        st.success("🎉 Parabéns! Nenhum card pendente para esse filtro hoje.")
    else:
        idx = st.session_state.estudo_idx % len(fila)
        card_atual = fila[idx]
        cid = card_id(card_atual)
        st_card = dados["srs"].get(cid, {})
        tags_card = normalizar_tags(card_atual.get("tags", []))

        st.caption(f"Card {idx + 1} de {len(fila)} na fila • Tags: {', '.join(tags_card) or 'Geral'}")

        frente_html = renderizar_conteudo_card_html(card_atual.get("frente", ""), revelar=st.session_state.estudo_revelado)
        verso_html = renderizar_conteudo_card_html(card_atual.get("verso", ""), revelar=True)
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
                dados["srs"][cid] = calcular_sm2(st_card, q)
                hoje_s = date.today().isoformat()
                dados["historico_revisoes"][hoje_s] = dados["historico_revisoes"].get(hoje_s, 0) + 1
                salvar_dados_locais(dados)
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
                    with st.spinner("Preceptor IA conectando ao tema maior..."):
                        st.session_state.estudo_explicacao = explicar_card_ia(
                            api_key, card_atual.get("frente", ""), card_atual.get("verso", ""), modelo=modelo_ia
                        )
            if ia2.button("✨ Otimizar / Enriquecer → Padrão V5", use_container_width=True):
                if not api_key:
                    st.warning("Configure a Chave Gemini API na barra lateral.")
                else:
                    with st.spinner("Otimizando/enriquecendo para V5 estratégico com Visão do Tema Maior..."):
                        st.session_state.estudo_enriquecido = otimizar_ou_enriquecer_cards_ia(
                            api_key, [card_atual], modelo=modelo_ia
                        )

            if st.session_state.estudo_explicacao:
                with st.container(border=True):
                    st.markdown(st.session_state.estudo_explicacao)

            if st.session_state.estudo_enriquecido:
                st.markdown("### ✨ Versão Otimizada / Enriquecida V5")
                if st.button("♻️ Substituir Original no Acervo do Site", key="rep_site_srs", use_container_width=True):
                    n_rep = substituir_cards_no_acervo_site(st.session_state.estudo_enriquecido)
                    if n_rep:
                        st.success("Card substituído no acervo do site (backup automático salvo)!")
                        st.session_state.estudo_enriquecido = []
                        st.rerun()
                    else:
                        st.warning("Card original não localizado no acervo do site.")
                render_anki_send_widget(st.session_state.estudo_enriquecido, widget_id="srs_enriq_sender", allow_replace=True)
                renderizar_preview_anki(st.session_state.estudo_enriquecido, modo_escuro=modo_escuro_cards, altura=420)


# ========================
# PÁGINA 3: GERADOR V5 + ALÇA FECHADA
# ========================
elif pagina == "⚡ Gerador V5 + Alça Fechada":
    st.title("⚡ Gerador de Flashcards V5 (Zero Cloze)")
    st.caption("Versos estratégicos com Mecanismo, Pegadinha e 🗺️ Visão do Tema Maior • Alça Fechada com seu Anki")

    col_in, col_cfg = st.columns([1.8, 1], gap="large")
    with col_in:
        conteudo = st.text_area(
            "Cole resumo, questão, diretriz ou dúvida clínica (também pode colar print com Ctrl+V!):",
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
                    consulta_ref = f"{subtema_ia} {conteudo}".strip()
                    relacionados = buscar_cards_relacionados(acervo, consulta_ref, limite=10) if checar_duplicatas else []
                    if relacionados:
                        st.toast(f"Alça Fechada: {len(relacionados)} cards do seu baralho lidos para evitar repetição!", icon="🔍")
                    anexos_lista = [(f.name, f.read()) for f in (anexos_files or [])]
                    with st.spinner("Construindo flashcards HTML V5 com Visão do Tema Maior..."):
                        novos = gerar_flashcards_ia(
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

    if st.session_state.cards_gerados:
        st.markdown("---")
        c_h1, c_h2 = st.columns([2.5, 1])
        c_h1.subheader(f"🃏 Cards V5 Gerados ({len(st.session_state.cards_gerados)})")
        if c_h2.button("💾 Salvar no Acervo da Nuvem", use_container_width=True):
            st.session_state.acervo = st.session_state.cards_gerados + st.session_state.acervo
            salvar_acervo_nuvem(st.session_state.acervo)
            st.success("Salvo no acervo e sincronizado com o GitHub!")

        render_anki_send_widget(st.session_state.cards_gerados, widget_id="gen_v5_sender")

        tab_prev, tab_edit, tab_copy = st.tabs(["👁️ Preview Visual Anki", "✏️ Refinar / Editar", "📋 Copiar (Frente | Verso)"])
        with tab_prev:
            renderizar_preview_anki(st.session_state.cards_gerados, modo_escuro=modo_escuro_cards, altura=600)

        with tab_edit:
            for i, c in enumerate(st.session_state.cards_gerados):
                with st.expander(f"Card #{i+1}: {texto_plano_card(c['frente'])[:95]}"):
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
                            with st.spinner("Refinando card..."):
                                nf, nv = refinar_card_individual_ia(api_key, nova_frente, novo_verso, inst_ref, modelo=modelo_ia)
                                st.session_state.cards_gerados[i]["frente"] = nf
                                st.session_state.cards_gerados[i]["verso"] = nv
                                st.rerun()

        with tab_copy:
            linhas_txt = [
                f"{limpar_html_card(c['frente'])} | {limpar_html_card(c['verso'])}"
                for c in st.session_state.cards_gerados
            ]
            st.code("\n".join(linhas_txt), language="html")


# ========================
# PÁGINA 4: IA PRO SOBRE SEU ANKI
# ========================
elif pagina == "🧬 IA Pro sobre seu Anki":
    st.title("🧬 IA Pro sobre seu Baralho Anki")
    st.caption(f"Preceptor pessoal sobre os seus **{len(acervo):,} cards** • 100% V5 Estratégico (Zero Cloze) & Blindado")

    if not api_key:
        st.warning("Configure sua **Chave Gemini API** na barra lateral para ativar os recursos de IA Pro.")

    tab_gap, tab_enriq, tab_caso, tab_chat = st.tabs([
        "🔍 Raio-X de Lacunas",
        "✨ Otimizar & Enriquecer (→ V5)",
        "🩺 Casos Clínicos do Baralho",
        "💬 Chat Preceptor (RAG)",
    ])

    # 1. Raio-X de Lacunas
    with tab_gap:
        st.subheader("🔍 Raio-X de Lacunas do Tema")
        st.caption("A IA audita todos os cards que você JÁ possui sobre um tema, desenha o mapa mental da prova e gera 5 cards V5 (com Visão do Tema Maior) apenas para o que falta.")
        col_g1, col_g2, col_g3 = st.columns([2, 1.2, 1])
        tema_gap = col_g1.text_input("Tema / Doença para auditar", placeholder="Ex: Pancreatite Aguda, Pré-eclâmpsia, Cirrose, Trauma...")
        banca_gap = col_g2.text_input("Banca Alvo", value=cfg.get("prova_alvo", "USP / ENARE"))
        if col_g3.button("🔎 Fazer Raio-X", type="primary", use_container_width=True):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            elif not tema_gap.strip():
                st.warning("Digite um tema para analisar.")
            else:
                cards_tema = buscar_cards_relacionados(acervo, tema_gap, limite=40)
                st.toast(f"{len(cards_tema)} cards encontrados sobre '{tema_gap}' no seu baralho!", icon="📚")
                with st.spinner(f"Auditando seus {len(cards_tema)} cards sobre {tema_gap} e gerando cards V5 para as lacunas..."):
                    analise, novos_gap = analisar_lacunas_tema_ia(api_key, tema_gap, banca_gap, cards_tema, modelo=modelo_ia)
                    st.session_state.gap_resultado = analise
                    st.session_state.gap_cards = novos_gap

        if st.session_state.gap_resultado:
            with st.container(border=True):
                st.markdown(st.session_state.gap_resultado)
            if st.session_state.gap_cards:
                st.markdown(f"### ⚡ Cards V5 para Preencher Lacunas ({len(st.session_state.gap_cards)})")
                render_anki_send_widget(st.session_state.gap_cards, widget_id="gap_v5_sender")
                renderizar_preview_anki(st.session_state.gap_cards, modo_escuro=modo_escuro_cards, altura=540)

    # 2. Otimizador & Enriquecedor Unificado (Compacta longos / Enriquece rasos -> V5)
    with tab_enriq:
        st.subheader("✨ Otimizar & Enriquecer Cards (→ Padrão V5)")
        st.caption(
            "Unificado: **compacta e organiza cards grandes/verbosos** (anti-textão) OU **enriquece cards rasos** com Mecanismo, Pegadinha e 🗺️ Visão do Tema Maior. "
            "Depois você escolhe se envia como novos ou **substitui os antigos** com segurança."
        )

        modo_otim = st.selectbox(
            "Objetivo da Otimização",
            [
                "Automático (Enriquecer rasos / Compactar longos)",
                "Compactar & Organizar Cards Grandes (Anti-textão)",
                "Enriquecer Cards Rasos (Adicionar Tema Maior)",
            ],
        )

        col_eq1, col_eq2, col_eq3 = st.columns([1.6, 1.1, 1.3])
        filtro_enriq = col_eq1.text_input("Filtrar tema (opcional)", placeholder="Ex: Nefrologia, sepse, hipertensão...")
        if "Compactar" in modo_otim:
            lim_chars = col_eq2.slider("Mínimo de caracteres (grandes)", 180, 900, 320)
        else:
            lim_chars = col_eq2.slider("Verso até X caracteres (rasos)", 80, 600, 240)
        foco_enriq = col_eq3.text_input("Foco extra (opcional)", placeholder="Ex: manter doses e criar tabela")

        candidatos = []
        for c in acervo:
            fp = texto_plano_card(c.get("frente", ""))
            vp = texto_plano_card(c.get("verso", ""))
            if not fp or "atualize para a versão mais recente do anki" in fp.lower():
                continue
            if filtro_enriq.strip() and filtro_enriq.lower() not in f"{fp} {vp}".lower():
                continue
            if "Compactar" in modo_otim:
                if (len(fp) + len(vp)) >= lim_chars:
                    candidatos.append(c)
            elif "Enriquecer" in modo_otim and "Compactar" not in modo_otim:
                sem_mapa = "VISÃO DO TEMA MAIOR" not in c.get("verso", "")
                if len(vp) <= lim_chars or (filtro_enriq.strip() and sem_mapa):
                    candidatos.append(c)
            else:
                # Automático: inclui muito longos (>= 350) ou rasos (<= lim_chars)
                if (len(fp) + len(vp)) >= 350 or len(vp) <= lim_chars:
                    candidatos.append(c)

        st.caption(f"Encontrados **{len(candidatos)}** cards elegíveis para este modo.")
        if st.button("✨ Processar 4 Cards para Padrão V5 Agora", type="primary"):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            elif not candidatos:
                st.info("Nenhum card encontrado com esse filtro. Ajuste o tamanho ou o tema.")
            else:
                amostra = random.sample(candidatos, min(4, len(candidatos)))
                with st.spinner("Processando cards para o Padrão V5 (organizando/enriquecendo)..."):
                    st.session_state.cards_enriquecidos = otimizar_ou_enriquecer_cards_ia(
                        api_key, amostra, modo=modo_otim, foco_extra=foco_enriq, modelo=modelo_ia
                    )

        if st.session_state.cards_enriquecidos:
            if st.button("♻️ Substituir os 4 Cards Originais no Acervo do Site", key="rep_site_tab", use_container_width=True):
                n_rep = substituir_cards_no_acervo_site(st.session_state.cards_enriquecidos)
                st.success(f"♻️ {n_rep} card(s) substituídos no acervo do site (backup automático salvo)!")
            render_anki_send_widget(st.session_state.cards_enriquecidos, widget_id="enriq_v5_sender", allow_replace=True)
            renderizar_preview_anki(st.session_state.cards_enriquecidos, modo_escuro=modo_escuro_cards, altura=560)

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
                base = buscar_cards_relacionados(acervo, filtro_caso, limite=10) if filtro_caso.strip() else random.sample(acervo, min(5, len(acervo)))
                if not base:
                    base = random.sample(acervo, min(5, len(acervo)))
                with st.spinner("Elaborando caso clínico inédito baseado no seu Anki..."):
                    st.session_state.questao_atual = gerar_questao_clinica_ia(api_key, base, banca=cfg.get("prova_alvo", "USP / ENARE"), modelo=modelo_ia)
                    st.session_state.questao_cards_v5 = []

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
                    salvar_dados_locais(dados)
                    st.success("Adicionado ao Caderno de Erros!")
                if c_v5.button("⚡ Virar Card V5 Estratégico", use_container_width=True):
                    if api_key:
                        with st.spinner("Criando card V5 desta questão..."):
                            st.session_state.questao_cards_v5 = gerar_flashcards_ia(
                                api_key=api_key,
                                conteudo=f"Questão: {q['enunciado']}\nGabarito ({q.get('correta')}): {q.get('comentario', '')}",
                                area="Clínica Médica",
                                subtema=q.get("tema", ""),
                                quantidade=1,
                                foco_frente="Vinheta Clínica de Prova",
                                modelo=modelo_ia,
                            )

            if st.session_state.questao_cards_v5:
                render_anki_send_widget(st.session_state.questao_cards_v5, widget_id="caso_v5_sender")
                renderizar_preview_anki(st.session_state.questao_cards_v5, modo_escuro=modo_escuro_cards, altura=420)

    # 4. Chat Preceptor RAG sobre o Baralho
    with tab_chat:
        st.subheader("💬 Chat Preceptor com Memória do seu Anki")
        st.caption("Pergunte qualquer dúvida clínica: a IA consulta até 15 cards do seu baralho, conecta ao tema maior e permite transformar a explicação em cards V5.")
        for msg in st.session_state.chat_preceptor:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        pergunta_chat = st.chat_input("Ex: Quais critérios de gravidade da pancreatite eu já tenho no meu Anki e como fechar o algoritmo completo?")
        if pergunta_chat:
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            else:
                st.session_state.chat_preceptor.append({"role": "user", "content": pergunta_chat})
                with st.chat_message("user"):
                    st.markdown(pergunta_chat)
                relacionados_chat = buscar_cards_relacionados(acervo, pergunta_chat, limite=15)
                with st.chat_message("assistant"):
                    with st.spinner(f"Consultando {len(relacionados_chat)} cards do seu baralho..."):
                        resp_ia = chat_preceptor_acervo_ia(
                            api_key, pergunta_chat, relacionados_chat, st.session_state.chat_preceptor, modelo=modelo_ia
                        )
                        st.markdown(resp_ia)
                st.session_state.chat_preceptor.append({"role": "assistant", "content": resp_ia})
                st.session_state.chat_cards_v5 = []

        if st.session_state.chat_preceptor and st.session_state.chat_preceptor[-1]["role"] == "assistant":
            if st.button("🃏 Transformar Última Explicação em 3 Cards V5 Estratégicos"):
                if api_key:
                    ultima = st.session_state.chat_preceptor[-1]["content"]
                    with st.spinner("Gerando 3 cards V5 da explicação do Preceptor..."):
                        st.session_state.chat_cards_v5 = gerar_flashcards_ia(
                            api_key=api_key,
                            conteudo=ultima,
                            area="Clínica Médica",
                            quantidade=3,
                            modelo=modelo_ia,
                        )
        if st.session_state.chat_cards_v5:
            render_anki_send_widget(st.session_state.chat_cards_v5, widget_id="chat_v5_sender")
            renderizar_preview_anki(st.session_state.chat_cards_v5, modo_escuro=modo_escuro_cards, altura=500)


# ========================
# PÁGINA 5: CONEXÃO ANKI & ACERVO
# ========================
elif pagina == "🔄 Conexão Anki & Acervo":
    st.title("🔄 Conexão Anki em Tempo Real & Acervo")
    st.caption("Ponte direta pelo navegador preservando HTML • Proteção blindada contra apagamento")

    render_anki_hub_widget()

    with st.container(border=True):
        st.subheader("📦 Importar Cards para a Nuvem (.apkg ou .json do botão acima)")
        modo_import = st.radio(
            "Modo de importação",
            [
                "Substituir acervo do site (recomendado — limpa o antigo e evita duplicatas)",
                "Mesclar com o acervo atual (adiciona apenas novos)",
            ],
            index=0,
        )
        arquivo = st.file_uploader("Envie seu backup .apkg ou o arquivo .json puxado do Anki acima", type=["apkg", "json"])
        if arquivo and st.button("Sincronizar com Acervo da Nuvem", type="primary"):
            with st.spinner("Processando e sincronizando cards..."):
                if arquivo.name.endswith(".json"):
                    extraidos = json.loads(arquivo.read().decode("utf-8"))
                else:
                    extraidos = extrair_cards_apkg(arquivo.read())

                if modo_import.startswith("Substituir"):
                    criar_backup_acervo(acervo)
                    vistos = set()
                    limpos = []
                    for e in extraidos:
                        chave = texto_plano_card(e.get("frente", "")).lower()
                        if chave and chave not in vistos and "atualize para a versão mais recente do anki" not in chave:
                            vistos.add(chave)
                            limpos.append(e)
                    st.session_state.acervo = limpos
                    salvar_acervo_nuvem(st.session_state.acervo)
                    st.success(f"Acervo substituído com sucesso! Backup anterior salvo automaticamente. Total limpo: {len(limpos)} cards.")
                else:
                    frentes_existentes = {texto_plano_card(c.get("frente", "")).lower() for c in acervo}
                    novos = [
                        e for e in extraidos
                        if texto_plano_card(e.get("frente", "")).lower() not in frentes_existentes
                        and texto_plano_card(e.get("frente", ""))
                    ]
                    st.session_state.acervo = novos + acervo
                    salvar_acervo_nuvem(st.session_state.acervo)
                    st.success(f"{len(novos)} novos cards adicionados ao acervo (total: {len(st.session_state.acervo)})!")
                st.rerun()

    with st.expander("🛡️ Segurança, Zerar Acervo do Site & Restaurar Backup"):
        st.info(
            "**Blindagem ativa no Anki:** O site possui trava de código (whitelist) que permite **apenas leitura e adição de novos cards** (`addNotes` sem duplicatas, modelo Básico HTML). É tecnicamente impossível apagar ou sobrescrever seus cards próprios no Anki Desktop."
        )
        st.caption("⚠️ Zerar abaixo limpa **apenas os cards salvos no site/GitHub** (e cria um backup automático antes). Seu Anki Desktop **não é alterado**.")
        confirma_zerar = st.checkbox("Confirmo que quero zerar os cards atuais do site para reimportar limpo da API")
        col_z1, col_z2 = st.columns(2)
        if col_z1.button("🗑️ Zerar Acervo do Site Agora", disabled=not confirma_zerar, use_container_width=True):
            criar_backup_acervo(acervo)
            st.session_state.acervo = []
            st.session_state.estudo_idx = 0
            salvar_acervo_nuvem([])
            st.success("Acervo do site zerado! (Backup automático criado caso queira desfazer.)")
            st.rerun()
        if col_z2.button("♻️ Restaurar Último Backup do Site", use_container_width=True):
            bk = restaurar_backup_acervo()
            if bk is not None:
                st.session_state.acervo = bk
                salvar_acervo_nuvem(bk)
                st.success(f"Backup restaurado com sucesso ({len(bk)} cards)!")
                st.rerun()
            else:
                st.warning("Nenhum backup anterior encontrado ainda.")

    st.markdown("---")
    st.subheader(f"📚 Explorar Acervo ({len(acervo):,} cards)")
    busca_acervo = st.text_input("Pesquisar no acervo completo", placeholder="Digite palavra-chave, doença, droga ou tag...")
    filtrados = []
    for c in acervo:
        fp = texto_plano_card(c.get("frente", ""))
        vp = texto_plano_card(c.get("verso", ""))
        tg = ", ".join(normalizar_tags(c.get("tags", [])))
        if not busca_acervo.strip() or busca_acervo.lower() in f"{fp} {vp} {tg}".lower():
            filtrados.append({
                "Frente": fp[:160],
                "Verso": vp[:200],
                "Tags": tg,
                "Origem": c.get("origem", ""),
            })
    st.caption(f"Exibindo {min(100, len(filtrados))} de {len(filtrados)} cards encontrados")
    if filtrados:
        st.dataframe(pd.DataFrame(filtrados[:100]), use_container_width=True, hide_index=True)
