import json
import os
import random
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from ai_engine import (
    MODELO_IA_PADRAO,
    analisar_lacunas_tema_ia,
    auditar_cards_ia,
    chat_preceptor_acervo_ia,
    explicar_card_ia,
    gerar_flashcards_ia,
    gerar_questao_clinica_ia,
    refinar_card_individual_ia,
)
from anki_bridge import (
    render_anki_hub_widget,
    render_anki_send_widget,
    render_anki_sidebar_status,
)
from anki_sync import (
    add_cards_to_anki,
    buscar_cards_relacionados,
    carregar_acervo_nuvem,
    check_anki_connection,
    criar_backup_acervo,
    extrair_cards_apkg,
    get_anki_decks,
    pull_cards_from_anki,
    restaurar_backup_acervo,
    salvar_acervo_nuvem,
    sync_anki_web,
)
from srs_engine import (
    calcular_sm2,
    card_id,
    formatar_cloze_html,
    montar_fila_estudo,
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
            "anki_url": "http://127.0.0.1:8765",
            "anki_deck": "Default",
        },
        "srs": {},
        "historico_revisoes": {},  # {"YYYY-MM-DD": count}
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


# Inicialização de estado
if "dados" not in st.session_state:
    st.session_state.dados = carregar_dados_locais()
if "acervo" not in st.session_state:
    st.session_state.acervo = carregar_acervo_nuvem()
if "cards_gerados" not in st.session_state:
    st.session_state.cards_gerados = []
if "estudo_idx" not in st.session_state:
    st.session_state.estudo_idx = 0
if "estudo_revelado" not in st.session_state:
    st.session_state.estudo_revelado = False
if "estudo_explicacao" not in st.session_state:
    st.session_state.estudo_explicacao = ""
if "gap_resultado" not in st.session_state:
    st.session_state.gap_resultado = ""
if "gap_cards" not in st.session_state:
    st.session_state.gap_cards = []
if "questao_atual" not in st.session_state:
    st.session_state.questao_atual = {}
if "chat_preceptor" not in st.session_state:
    st.session_state.chat_preceptor = []
if "cards_auditados" not in st.session_state:
    st.session_state.cards_auditados = []

dados = st.session_state.dados
cfg = dados["config"]
acervo = st.session_state.acervo

# ========================
# SIDEBAR
# ========================
with st.sidebar:
    st.markdown("## 🧠 Residência OS")
    st.caption("Plataforma Integrada • IA + Anki em Alça Fechada")

    # Status AnkiConnect direto pelo navegador do usuário (funciona no Streamlit Cloud!)
    anki_url = cfg.get("anki_url", "http://127.0.0.1:8765")
    anki_ok, anki_msg = check_anki_connection(anki_url)
    render_anki_sidebar_status()

    st.markdown("---")
    pagina = st.radio(
        "Navegação",
        [
            "📊 Dashboard & Simulados",
            "🧠 Estudo Ativo (SRS)",
            "⚡ Gerador IA + Alça Fechada",
            "🧬 IA Pro sobre seu Anki",
            "🔄 Conexão Anki & Acervo",
        ],
        label_visibility="collapsed",
    )

    st.markdown("---")
    st.markdown("### ⚙️ Configurações Rápidas")
    api_key_env = os.getenv("GEMINI_API_KEY", "")
    try:
        api_key_env = api_key_env or st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        pass
    api_key = st.text_input("Chave Gemini API", value=api_key_env, type="password")
    modelo_ia = st.selectbox(
        "Modelo IA",
        ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-4-hydrogen"],
        index=0,
    )

    if anki_ok:
        decks = get_anki_decks(anki_url)
        idx_deck = decks.index(cfg["anki_deck"]) if cfg.get("anki_deck") in decks else 0
        cfg["anki_deck"] = st.selectbox("Baralho Alvo (Anki)", decks, index=idx_deck)

    with st.expander("🎯 Meta & Prova Alvo"):
        cfg["prova_alvo"] = st.text_input("Prova Alvo", value=cfg.get("prova_alvo", "USP / ENARE"))
        data_atual = date.fromisoformat(cfg.get("data_prova", "2027-11-15"))
        nova_data = st.date_input("Data da Prova", value=data_atual)
        cfg["data_prova"] = nova_data.isoformat()
        cfg["meta_diaria_cards"] = st.number_input("Meta Diária (Cards)", min_value=5, max_value=300, value=int(cfg.get("meta_diaria_cards", 40)))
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
            f'<div class="kpi-card"><div class="kpi-label">Acervo Anki</div><div class="kpi-value">{len(acervo):,}</div><div class="kpi-sub">Cards disponíveis</div></div>',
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
    tab_sim, tab_erros = st.tabs(["📝 Simulados & Evolução", "❌ Caderno de Erros → Anki"])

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
            motivo_err = st.text_area("Por que errei? / Conduta correta", height=80, placeholder="Ex: Esqueci que o K+ < 3.3 contraindica insulina inicial...")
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

        if dados["erros"]:
            st.markdown("### 📚 Seus Erros Recentes")
            for idx, err in enumerate(dados["erros"][:15]):
                with st.container(border=True):
                    c_info, c_act = st.columns([3, 1])
                    c_info.markdown(f"**[{err['area']}] {err['tema']}** ({err['data']})")
                    c_info.caption(err["motivo"])
                    if not err.get("convertido"):
                        if c_act.button("⚡ Virar Card Anki", key=f"conv_{idx}", use_container_width=True):
                            novo_card = {
                                "frente": f"[{err['area']}] {err['tema']}: qual o ponto-chave / conduta?",
                                "verso": err["motivo"],
                                "tags": [err["area"].replace(" ", "_"), "Caderno_Erros"],
                                "origem": "Caderno de Erros",
                            }
                            acervo.insert(0, novo_card)
                            salvar_acervo_nuvem(acervo)
                            if anki_ok:
                                add_cards_to_anki([novo_card], deck_name=cfg["anki_deck"], url=anki_url)
                            dados["erros"][idx]["convertido"] = True
                            salvar_dados_locais(dados)
                            st.success("Card criado e sincronizado!")
                            st.rerun()
                    else:
                        c_act.success("No Anki ✓")


# ========================
# PÁGINA 2: ESTUDO ATIVO (SRS)
# ========================
elif pagina == "🧠 Estudo Ativo (SRS)":
    st.title("🧠 Estudo Ativo (Revisão Espaçada)")
    st.caption("Algoritmo SM-2 rodando diretamente sobre o seu acervo de flashcards")

    todas_tags = sorted({t for c in acervo for t in c.get("tags", []) if t})
    col_f1, col_f2, col_f3 = st.columns([1.2, 1.5, 1])
    tag_sel = col_f1.selectbox("Filtrar por Tag", ["Todas"] + todas_tags)
    busca_srs = col_f2.text_input("Buscar no card", placeholder="Ex: sepse, pré-eclâmpsia, ATLS...")
    apenas_pend = col_f3.checkbox("Apenas pendentes hoje", value=True)

    fila = montar_fila_estudo(acervo, dados["srs"], filtro_tag=tag_sel, busca=busca_srs, apenas_pendentes=apenas_pend, limite=50)

    if not fila:
        st.success("🎉 Parabéns! Nenhum card pendente para esse filtro hoje.")
    else:
        idx = st.session_state.estudo_idx % len(fila)
        card_atual = fila[idx]
        cid = card_id(card_atual)
        st_card = dados["srs"].get(cid, {})

        st.caption(f"Card {idx + 1} de {len(fila)} na fila • Tags: {', '.join(card_atual.get('tags', [])) or 'Geral'}")

        frente_html = formatar_cloze_html(card_atual.get("frente", ""), revelar=st.session_state.estudo_revelado)
        verso_html = formatar_cloze_html(card_atual.get("verso", ""), revelar=True)

        if st.session_state.estudo_revelado:
            html_card = f"""
            <div class="flashcard-box">
                <div class="flashcard-badge">{card_atual.get('origem', 'Acervo Anki')}</div>
                <div class="flashcard-front">{frente_html}</div>
                <div class="flashcard-back">{verso_html}</div>
            </div>
            """
        else:
            html_card = f"""
            <div class="flashcard-box">
                <div class="flashcard-badge">{card_atual.get('origem', 'Acervo Anki')}</div>
                <div class="flashcard-front">{frente_html}</div>
            </div>
            """
        st.markdown(html_card, unsafe_allow_html=True)

        if not st.session_state.estudo_revelado:
            col_rev, _ = st.columns([1, 2])
            if col_rev.button("👁️ Mostrar Resposta", type="primary", use_container_width=True):
                st.session_state.estudo_revelado = True
                st.rerun()
        else:
            b1, b2, b3, b4, b5 = st.columns(5)
            def _avaliar(q: int):
                dados["srs"][cid] = calcular_sm2(st_card, q)
                hoje_s = date.today().isoformat()
                dados["historico_revisoes"][hoje_s] = dados["historico_revisoes"].get(hoje_s, 0) + 1
                salvar_dados_locais(dados)
                st.session_state.estudo_idx += 1
                st.session_state.estudo_revelado = False
                st.session_state.estudo_explicacao = ""
                st.rerun()

            if b1.button("🔴 Errei (1d)", use_container_width=True):
                _avaliar(1)
            if b2.button("🟠 Difícil", use_container_width=True):
                _avaliar(2)
            if b3.button("🟢 Bom", type="primary", use_container_width=True):
                _avaliar(3)
            if b4.button("🔵 Fácil", use_container_width=True):
                _avaliar(4)
            if b5.button("🤖 Explicar IA", use_container_width=True):
                if not api_key:
                    st.warning("Configure a Chave Gemini API na barra lateral.")
                else:
                    with st.spinner("Preceptor IA analisando..."):
                        st.session_state.estudo_explicacao = explicar_card_ia(
                            api_key, card_atual.get("frente", ""), card_atual.get("verso", ""), modelo=modelo_ia
                        )

            if st.session_state.estudo_explicacao:
                st.info(st.session_state.estudo_explicacao)


# ========================
# PÁGINA 3: GERADOR IA + ALÇA FECHADA
# ========================
elif pagina == "⚡ Gerador IA + Alça Fechada":
    st.title("⚡ Gerador de Flashcards IA")
    st.caption("Alça Fechada: a IA consulta seu acervo antes de gerar e envia direto para o seu Anki")

    col_in, col_cfg = st.columns([2, 1], gap="large")
    with col_in:
        conteudo = st.text_area(
            "Cole o resumo, enunciado da questão ou diretriz:",
            height=200,
            placeholder="Ex: Paciente com dor torácica típica e supra de ST em V1-V4...",
        )
        img_file = st.file_uploader("Ou envie um print/imagem de questão ou tabela (opcional)", type=["png", "jpg", "jpeg"])
    with col_cfg:
        with st.container(border=True):
            area_ia = st.selectbox("Grande Área", GRANDES_AREAS)
            estilo_ia = st.selectbox("Estilo do Card", ["Cloze (Omissão)", "Pergunta e Resposta"])
            qtd_ia = st.slider("Quantidade de Cards", 3, 20, 8)
            checar_duplicatas = st.checkbox("Alça Fechada (evitar duplicatas do meu Anki)", value=True)
            auto_enviar_anki = st.checkbox("Auto-enviar para o Anki após gerar", value=anki_ok)

            if st.button("🚀 Gerar Flashcards", type="primary", use_container_width=True):
                if not api_key:
                    st.error("Insira sua Chave Gemini API na barra lateral.")
                elif not conteudo.strip() and not img_file:
                    st.warning("Cole um texto ou envie uma imagem.")
                else:
                    relacionados = buscar_cards_relacionados(acervo, conteudo) if checar_duplicatas else []
                    if relacionados:
                        st.toast(f"Alça Fechada: {len(relacionados)} cards relacionados encontrados no seu acervo!", icon="🔍")
                    img_bytes = img_file.read() if img_file else None
                    with st.spinner("Gerando flashcards de alto rendimento..."):
                        novos = gerar_flashcards_ia(
                            api_key=api_key,
                            conteudo=conteudo,
                            area=area_ia,
                            quantidade=qtd_ia,
                            estilo=estilo_ia,
                            cards_existentes=relacionados,
                            imagem_bytes=img_bytes,
                            modelo=modelo_ia,
                        )
                        st.session_state.cards_gerados = novos
                        if auto_enviar_anki and anki_ok and novos:
                            res = add_cards_to_anki(novos, deck_name=cfg["anki_deck"], url=anki_url)
                            st.success(f"{len(novos)} cards gerados! {res['enviados']} enviados automaticamente ao Anki.")
                        else:
                            st.success(f"{len(novos)} cards gerados!")

    if st.session_state.cards_gerados:
        st.markdown("---")
        c_h1, c_h2 = st.columns([2.5, 1])
        c_h1.subheader(f"📝 Cards Gerados ({len(st.session_state.cards_gerados)})")
        if c_h2.button("💾 Salvar Todos no Acervo (Nuvem)", use_container_width=True):
            st.session_state.acervo = st.session_state.cards_gerados + st.session_state.acervo
            salvar_acervo_nuvem(st.session_state.acervo)
            st.success("Salvo no acervo e sincronizado com GitHub!")

        # Ponte direta Navegador -> Anki Desktop (funciona no Streamlit Cloud sem ngrok!)
        render_anki_send_widget(st.session_state.cards_gerados, widget_id="gen_sender")

        for i, c in enumerate(st.session_state.cards_gerados):
            with st.container(border=True):
                col_txt, col_ref = st.columns([3, 1])
                nova_frente = col_txt.text_input("Frente", value=c["frente"], key=f"gf_{i}")
                novo_verso = col_txt.text_area("Verso", value=c["verso"], height=68, key=f"gv_{i}")
                st.session_state.cards_gerados[i]["frente"] = nova_frente
                st.session_state.cards_gerados[i]["verso"] = novo_verso

                inst_ref = col_ref.text_input("Refinar com IA", placeholder="Ex: Deixe mais curto", key=f"gref_{i}")
                if col_ref.button("✨ Refinar", key=f"bref_{i}", use_container_width=True):
                    if api_key and inst_ref.strip():
                        nf, nv = refinar_card_individual_ia(api_key, nova_frente, novo_verso, inst_ref, modelo=modelo_ia)
                        st.session_state.cards_gerados[i]["frente"] = nf
                        st.session_state.cards_gerados[i]["verso"] = nv
                        st.rerun()


# ========================
# PÁGINA 4: IA PRO SOBRE SEU ANKI
# ========================
elif pagina == "🧬 IA Pro sobre seu Anki":
    st.title("🧬 IA Pro sobre seu Baralho Anki")
    st.caption(f"Preceptor pessoal operando diretamente sobre os seus **{len(acervo):,} cards** • 100% não-destrutivo")

    if not api_key:
        st.warning("Configure sua **Chave Gemini API** na barra lateral para ativar os recursos de IA Pro.")

    tab_gap, tab_caso, tab_chat, tab_audit = st.tabs([
        "🔍 Raio-X de Lacunas",
        "🩺 Casos Clínicos do Baralho",
        "💬 Chat Preceptor (RAG)",
        "✨ Auditoria de Cards Longos",
    ])

    # 1. Raio-X de Lacunas
    with tab_gap:
        st.subheader("🔍 Raio-X de Lacunas para a Prova")
        st.caption("A IA lê todos os cards que você JÁ tem sobre um tema, identifica o que falta para gabaritar na sua banca e gera cards apenas para as lacunas.")
        col_g1, col_g2, col_g3 = st.columns([2, 1.2, 1])
        tema_gap = col_g1.text_input("Tema / Doença para auditar", placeholder="Ex: Pancreatite Aguda, Pré-eclâmpsia, Sepse, Trauma...")
        banca_gap = col_g2.text_input("Banca Alvo", value=cfg.get("prova_alvo", "USP / ENARE"))
        if col_g3.button("🔎 Fazer Raio-X", type="primary", use_container_width=True):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            elif not tema_gap.strip():
                st.warning("Digite um tema para analisar.")
            else:
                cards_tema = buscar_cards_relacionados(acervo, tema_gap, limite=40)
                st.toast(f"{len(cards_tema)} cards encontrados sobre '{tema_gap}' no seu baralho!", icon="📚")
                with st.spinner(f"Preceptor IA auditando seus {len(cards_tema)} cards sobre {tema_gap}..."):
                    analise, novos_gap = analisar_lacunas_tema_ia(api_key, tema_gap, banca_gap, cards_tema, modelo=modelo_ia)
                    st.session_state.gap_resultado = analise
                    st.session_state.gap_cards = novos_gap

        if st.session_state.gap_resultado:
            with st.container(border=True):
                st.markdown(st.session_state.gap_resultado)
            if st.session_state.gap_cards:
                st.markdown(f"### ⚡ Cards Sugeridos para Preencher Lacunas ({len(st.session_state.gap_cards)})")
                render_anki_send_widget(st.session_state.gap_cards, widget_id="gap_sender")
                for gc in st.session_state.gap_cards:
                    with st.container(border=True):
                        st.markdown(f"**Frente:** {gc['frente']}")
                        st.caption(f"**Verso:** {gc['verso']}")

    # 2. Casos Clínicos / Questões baseadas no Baralho
    with tab_caso:
        st.subheader("🩺 Gerador de Questões Clínicas do SEU Baralho")
        st.caption("Transforma seus flashcards reais em vinhetas clínicas inéditas (A–E) no estilo Residência Médica.")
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
                c_ver, c_err = st.columns([1, 1])
                if c_ver.button("✅ Conferir Gabarito", type="primary", use_container_width=True):
                    if escolha == q.get("correta"):
                        st.success(f"🎉 Gabarito {q['correta']} — Você acertou!")
                    else:
                        st.error(f"❌ Gabarito correto: {q.get('correta')}. Você marcou {escolha}.")
                    st.info(q.get("comentario", ""))
                if c_err.button("📝 Mandar Conceito para Caderno de Erros", use_container_width=True):
                    dados["erros"].insert(0, {
                        "data": date.today().isoformat(),
                        "area": "Clínica Médica",
                        "tema": q.get("tema", "Questão IA"),
                        "motivo": q.get("comentario", "")[:400],
                        "convertido": False,
                    })
                    salvar_dados_locais(dados)
                    st.success("Adicionado ao Caderno de Erros!")

    # 3. Chat Preceptor RAG sobre o Baralho
    with tab_chat:
        st.subheader("💬 Chat Preceptor com Memória do seu Anki")
        st.caption("Pergunte qualquer dúvida clínica: a IA consulta seus flashcards automaticamente e responde citando o que você já estuda.")
        for msg in st.session_state.chat_preceptor:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        pergunta_chat = st.chat_input("Ex: Quais critérios de gravidade da pancreatite eu já tenho no meu Anki e o que falta?")
        if pergunta_chat:
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            else:
                st.session_state.chat_preceptor.append({"role": "user", "content": pergunta_chat})
                with st.chat_message("user"):
                    st.markdown(pergunta_chat)
                relacionados_chat = buscar_cards_relacionados(acervo, pergunta_chat, limite=12)
                with st.chat_message("assistant"):
                    with st.spinner(f"Consultando {len(relacionados_chat)} cards do seu baralho..."):
                        resp_ia = chat_preceptor_acervo_ia(
                            api_key, pergunta_chat, relacionados_chat, st.session_state.chat_preceptor, modelo=modelo_ia
                        )
                        st.markdown(resp_ia)
                st.session_state.chat_preceptor.append({"role": "assistant", "content": resp_ia})

    # 4. Auditoria de Cards Longos (Não-destrutiva)
    with tab_audit:
        st.subheader("✨ Auditoria & Otimização de Cards Longos")
        st.caption("Encontra os cards mais extensos/verbosos do seu acervo e propõe versões curtas em Cloze — **sem nunca alterar nem apagar seus cards originais**.")
        min_chars = st.slider("Considerar cards com mais de X caracteres:", 150, 600, 260)
        longos = [c for c in acervo if len(c.get("frente", "")) + len(c.get("verso", "")) >= min_chars]
        st.caption(f"Encontrados **{len(longos)}** cards extensos no seu acervo.")
        if st.button("✨ Auditar Amostra de 6 Cards Longos com IA", type="primary"):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            elif not longos:
                st.info("Nenhum card acima desse tamanho!")
            else:
                amostra_longos = random.sample(longos, min(6, len(longos)))
                with st.spinner("IA reescrevendo amostra no padrão ouro Cloze..."):
                    st.session_state.cards_auditados = auditar_cards_ia(api_key, amostra_longos, modelo=modelo_ia)

        if st.session_state.cards_auditados:
            render_anki_send_widget(st.session_state.cards_auditados, widget_id="audit_sender")
            for ac in st.session_state.cards_auditados:
                with st.container(border=True):
                    st.markdown(f"**Cloze Otimizado:** {ac['frente']}")
                    st.caption(f"**Extra:** {ac['verso']}")


# ========================
# PÁGINA 5: CONEXÃO ANKI & ACERVO
# ========================
elif pagina == "🔄 Conexão Anki & Acervo":
    st.title("🔄 Conexão Anki em Tempo Real & Acervo")
    st.caption("Ponte direta pelo seu navegador para o Anki Desktop • Proteção blindada contra apagamento")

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
                        chave = e.get("frente", "").strip().lower()
                        if chave and chave not in vistos:
                            vistos.add(chave)
                            limpos.append(e)
                    st.session_state.acervo = limpos
                    salvar_acervo_nuvem(st.session_state.acervo)
                    st.success(f"Acervo substituído com sucesso! Backup anterior salvo automaticamente. Total limpo: {len(limpos)} cards.")
                else:
                    frentes_existentes = {c["frente"].strip().lower() for c in acervo}
                    novos = [e for e in extraidos if e.get("frente", "").strip().lower() not in frentes_existentes]
                    st.session_state.acervo = novos + acervo
                    salvar_acervo_nuvem(st.session_state.acervo)
                    st.success(f"{len(novos)} novos cards adicionados ao acervo (total: {len(st.session_state.acervo)})!")
                st.rerun()

    with st.expander("🛡️ Segurança, Zerar Acervo do Site & Restaurar Backup"):
        st.info(
            "**Blindagem ativa no Anki:** O site possui trava de código (whitelist) que permite **apenas leitura e adição de novos cards** (`addNotes` sem duplicatas). É tecnicamente impossível apagar ou sobrescrever seus cards próprios no Anki Desktop."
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
    filtrados = [
        c for c in acervo
        if not busca_acervo.strip()
        or busca_acervo.lower() in f"{c.get('frente', '')} {c.get('verso', '')} {' '.join(c.get('tags', []))}".lower()
    ]
    st.caption(f"Exibindo {min(100, len(filtrados))} de {len(filtrados)} cards encontrados")
    if filtrados:
        df_ac = pd.DataFrame(filtrados[:100])
        st.dataframe(df_ac[["frente", "verso", "tags", "origem"]], use_container_width=True, hide_index=True)
