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

# ========================
# SEGREDOS & ESTADO INICIAL
# ========================
def _obter_segredo(nome: str, padrao: str = "") -> str:
    val = ""
    try:
        val = st.secrets.get(nome, "")
    except Exception:
        pass
    return (str(val) or os.getenv(nome, "") or padrao).strip()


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
        "tema": styles.TEMA_PADRAO.copy(),
    },
    "srs": {},
    "historico_revisoes": {},
    "simulados": [],
    "erros": [],
    "resumos_notion": [],
}

if "dados" not in st.session_state:
    st.session_state.dados = anki_sync.carregar_dados_nuvem(json.loads(json.dumps(DADOS_PADRAO)))
if "acervo" not in st.session_state:
    st.session_state.acervo = anki_sync.carregar_acervo_nuvem()
    st.session_state._acervo_ver = 0

dados = st.session_state.dados
cfg = dados.setdefault("config", DADOS_PADRAO["config"].copy())
tema_cfg = cfg.setdefault("tema", styles.TEMA_PADRAO.copy())
for _tk, _tv in styles.TEMA_PADRAO.items():
    tema_cfg.setdefault(_tk, _tv)
dados.setdefault("resumos_notion", [])

# Injeta CSS personalizado (Modo Claro/Escuro + Paleta + Densidade)
tema_resolvido = styles.resolver_tema(tema_cfg)
styles.inject_custom_css(tema_cfg)
site_escuro = tema_resolvido["escuro"]
cor_accent = tema_resolvido["accent_btn_1"]

# ========================
# PROTEÇÃO POR SENHA PRIVADA (APP_SENHA nos Secrets/.env)
# ========================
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
    "notion_paginas_cache": [],
    "notion_content_cache": {},
    "notion_aulas_cache": {},
    "notion_area_sel_id": "",
    "notion_area_sel_titulo": "",
    "notion_pagina_lida": None,
    "notion_pasta_aberta": "",
    "notion_pag_nav": 0,
    "notion_doc_ativo": None,
    "notion_origem_page_id": "",
    "notion_origem_titulo": "",
    "notion_cards_v5": [],
    "notion_page_cards_v5": [],
    "notion_token_sessao": "",
    "notion_parent_sessao": "",
    "gemini_chaves_extras_sessao": "",
    "otim_preset_aplicado": "📏 Cards Longos / Verbosos (Compactar)",
    "otim_min_f": 0,
    "otim_max_f": 0,
    "otim_min_v": 0,
    "otim_max_v": 0,
    "otim_min_t": 350,
    "otim_max_t": 0,
    "otim_ign_v5": True,
    "otim_ign_img": True,
    "otim_only_nid": False,
    "otim_only_cloze": False,
}.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v

acervo = st.session_state.acervo
indice_acervo = obter_indice_acervo()
stats_acervo = srs_engine.estatisticas_acervo(indice_acervo)

notion_token_srv, notion_parent_srv = notion_engine.obter_credenciais_notion()
notion_token = (st.session_state.notion_token_sessao or notion_token_srv).strip()
notion_parent = (st.session_state.notion_parent_sessao or notion_parent_srv).strip()


def atualizar_acervo(novo_acervo: list[dict]):
    st.session_state.acervo = novo_acervo
    st.session_state._acervo_ver = st.session_state.get("_acervo_ver", 0) + 1
    anki_sync.salvar_acervo_nuvem(novo_acervo)


def buscar_relacionados(consulta: str, limite: int = 12) -> list[dict]:
    return anki_sync.buscar_cards_relacionados(acervo, consulta, limite=limite, indice=indice_acervo)


def aplicar_preset_otimizacao(preset: str):
    """Define valores explícitos e transparentes de caracteres para cada preset de reciclagem."""
    st.session_state.otim_preset_aplicado = preset
    if preset.startswith("📏"):
        st.session_state.otim_min_f = 0
        st.session_state.otim_max_f = 0
        st.session_state.otim_min_v = 0
        st.session_state.otim_max_v = 0
        st.session_state.otim_min_t = 350
        st.session_state.otim_max_t = 0
        st.session_state.otim_ign_v5 = True
        st.session_state.otim_only_cloze = False
    elif preset.startswith("🪶"):
        st.session_state.otim_min_f = 0
        st.session_state.otim_max_f = 0
        st.session_state.otim_min_v = 0
        st.session_state.otim_max_v = 180
        st.session_state.otim_min_t = 0
        st.session_state.otim_max_t = 0
        st.session_state.otim_ign_v5 = True
        st.session_state.otim_only_cloze = False
    elif preset.startswith("🎯"):
        st.session_state.otim_min_f = 0
        st.session_state.otim_max_f = 0
        st.session_state.otim_min_v = 0
        st.session_state.otim_max_v = 0
        st.session_state.otim_min_t = 0
        st.session_state.otim_max_t = 0
        st.session_state.otim_ign_v5 = True
        st.session_state.otim_only_cloze = False
    elif preset.startswith("🔄"):
        st.session_state.otim_min_f = 0
        st.session_state.otim_max_f = 0
        st.session_state.otim_min_v = 0
        st.session_state.otim_max_v = 0
        st.session_state.otim_min_t = 0
        st.session_state.otim_max_t = 0
        st.session_state.otim_ign_v5 = False
        st.session_state.otim_only_cloze = True


# ========================
# SIDEBAR (LIMPA E FOCADA)
# ========================
with st.sidebar:
    st.markdown("## 🧠 Residência OS")
    st.caption("Anki V5 • Notion Studio • Preceptor IA")

    anki_bridge.render_anki_sidebar_status()

    st.markdown("---")
    pagina = st.radio(
        "Navegação",
        [
            "📊 Dashboard & Provas",
            "🃏 Central Anki",
            "📓 Notion Studio",
            "💬 Preceptor IA",
            "🎨 Aparência & Sistema",
        ],
        label_visibility="collapsed",
    )

    st.markdown("---")
    st.markdown("### ⚡ Controles Rápidos")

    api_key_srv = _obter_segredo("GEMINI_API_KEY")
    pool_srv = ai_engine.obter_pool_chaves_gemini(st.session_state.gemini_chaves_extras_sessao)
    if pool_srv:
        if len(pool_srv) > 1:
            st.caption(f"✅ Gemini API ativa ({len(pool_srv)} chaves em rotação)")
        else:
            st.caption("✅ Gemini API ativa via servidor")
        api_key = pool_srv[0]
    else:
        api_key_manual = st.text_input("Chave(s) Gemini API", value="", type="password", help="Você pode colar 1 ou várias chaves separadas por vírgula.")
        pool_man = ai_engine.obter_pool_chaves_gemini(api_key_manual)
        api_key = pool_man[0] if pool_man else api_key_manual.strip()
        if api_key_manual.strip():
            st.session_state.gemini_chaves_extras_sessao = api_key_manual.strip()

    modelos_vivos = ai_engine.listar_modelos_gemini_disponiveis(api_key) if api_key else list(ai_engine.MODELOS_DISPONIVEIS)
    modelos_opts = list(dict.fromkeys(ai_engine.MODELOS_DISPONIVEIS + modelos_vivos))[:10]
    modelo_ia = st.selectbox(
        "Modelo IA",
        modelos_opts,
        index=0,
        help="gemini-3.8-flash = padrão rápido e estável recomendado pela API do Google. Em caso de 503/429 o sistema alterna automaticamente.",
    )

    # Toggle rápido de tema do site na sidebar
    novo_modo_site_escuro = st.toggle("🌙 Tema Escuro (Site)", value=site_escuro)
    if novo_modo_site_escuro != site_escuro:
        tema_cfg["modo_site"] = "Escuro" if novo_modo_site_escuro else "Claro"
        salvar_dados(dados)
        st.rerun()

    prev_dark_cards = bool(cfg.get("modo_escuro_cards", True))
    modo_escuro_cards = st.toggle("🃏 Cards Escuros (AnkiDroid)", value=prev_dark_cards)
    if modo_escuro_cards != prev_dark_cards:
        cfg["modo_escuro_cards"] = modo_escuro_cards
        salvar_dados(dados)

    if senha_mestra:
        st.markdown("---")
        if st.button("🔒 Bloquear / Sair", use_container_width=True):
            st.session_state["autenticado_estudos"] = False
            st.rerun()


# ========================
# PÁGINA 1: DASHBOARD & PROVAS
# ========================
if pagina == "📊 Dashboard & Provas":
    st.title("📊 Dashboard & Provas")
    st.caption(f"Rumo à **{cfg.get('prova_alvo', 'Residência')}** • Visão integrada de desempenho, erros e simulados")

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
        pct_v5 = round(stats_acervo["com_v5"] / max(1, stats_acervo["total"]) * 100)
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Acervo Anki</div><div class="kpi-value">{len(acervo):,}</div><div class="kpi-sub">{pct_v5}% no Padrão V5 • {len(dados.get("resumos_notion", []))} resumos</div></div>',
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

    st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
    st.progress(min(1.0, revisados_hoje / meta_hoje), text=f"Progresso da Meta Diária: {revisados_hoje} de {meta_hoje} cards")

    st.markdown("---")
    tab_sim, tab_erros, tab_caso = st.tabs([
        "📝 Simulados & Evolução",
        "❌ Caderno de Erros → Card V5",
        "🩺 Casos Clínicos do Baralho (IA)",
    ])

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
            anki_bridge.render_anki_send_widget(
                st.session_state.erro_card_v5, widget_id="err_v5_sender", modo_escuro=site_escuro, cor_destaque=cor_accent
            )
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

    with tab_caso:
        st.subheader("🩺 Simulador de Casos Clínicos do SEU Baralho")
        st.caption("Transforma seus flashcards reais em vinhetas clínicas inéditas (A–E) estilo Residência Médica.")
        col_q1, col_q2 = st.columns([2.2, 1])
        filtro_caso = col_q1.text_input("Tema específico (vazio = sortear do baralho inteiro)", placeholder="Ex: Cardiologia, Pediatria, AVC...")
        if col_q2.button("🎲 Gerar Questão Inédita", type="primary", use_container_width=True):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            elif not acervo:
                st.warning("Seu acervo está vazio. Importe seus cards na aba Central Anki.")
            else:
                try:
                    base = buscar_relacionados(filtro_caso, limite=10) if filtro_caso.strip() else random.sample(acervo, min(5, len(acervo)))
                    if not base:
                        base = random.sample(acervo, min(5, len(acervo)))
                    with st.spinner("Elaborando caso clínico inédito baseado no seu Anki..."):
                        st.session_state.questao_atual = ai_engine.gerar_questao_clinica_ia(
                            api_key, base, banca=cfg.get("prova_alvo", "USP / ENARE"), modelo=modelo_ia
                        )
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
                anki_bridge.render_anki_send_widget(
                    st.session_state.questao_cards_v5, widget_id="caso_v5_sender", modo_escuro=site_escuro, cor_destaque=cor_accent
                )
                anki_bridge.renderizar_preview_anki(st.session_state.questao_cards_v5, modo_escuro=modo_escuro_cards, altura=420)


# ========================
# PÁGINA 2: CENTRAL ANKI (TUDO DE ANKI & FLASHCARDS UNIFICADO!)
# ========================
elif pagina == "🃏 Central Anki":
    st.title("🃏 Central Anki & Flashcards V5")
    st.caption(
        f"**{stats_acervo['total']:,} cards** indexados • Média: **{stats_acervo['media_f']}** chars frente / **{stats_acervo['media_v']}** chars verso "
        f"• **{stats_acervo['com_v5']}** no Padrão V5 • **{stats_acervo['com_note_id']}** vinculados por `note_id`"
    )

    tab_criar, tab_otim, tab_srs, tab_sync = st.tabs([
        "⚡ Criar & Raio-X (IA)",
        "♻️ Otimizar & Reciclar Cards",
        "🧠 Estudo Ativo (SRS)",
        "🔌 Conexão & Acervo Anki",
    ])

    # ------------------------
    # ABA 1: CRIAR CARDS + RAIO-X DE LACUNAS UNIFICADOS
    # ------------------------
    with tab_criar:
        modo_criacao = st.radio(
            "Fluxo de criação",
            ["✨ Criar de Texto, Print ou PDF (Alça Fechada)", "🔍 Raio-X de Lacunas de um Tema"],
            horizontal=True,
            label_visibility="collapsed",
        )

        if modo_criacao.startswith("✨"):
            col_in, col_cfg = st.columns([1.8, 1], gap="large")
            with col_in:
                conteudo = st.text_area(
                    "Cole resumo, questão, diretriz ou dúvida clínica (ou pressione Ctrl+V para colar um print!):",
                    height=205,
                    placeholder="Ex: PBE na cirrose — diagnóstico, quando dar albumina, profilaxia primária e secundária...",
                )
                anexos_files = st.file_uploader(
                    "Anexe prints de questões, tabelas ou PDFs (ou Ctrl+V na tela)",
                    type=["png", "jpg", "jpeg", "webp", "pdf"],
                    accept_multiple_files=True,
                    key="anki_gen_uploads",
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
                            "Estratégico Completo (Resposta + Pegadinha + Tabela Comparativa Macro)",
                            "Enxuto Alta Velocidade (Resposta + Tabela/Bloco Compacto)",
                        ],
                    )
                    qtd_ia = st.slider("Quantidade de Cards", 1, 15, 5)
                    checar_duplicatas = st.checkbox("Alça Fechada (consultar meu Anki antes de gerar)", value=True)
                    disparar_geracao = st.button("🚀 Gerar Flashcards V5 (1 a 1 ao vivo)", type="primary", use_container_width=True)

            if disparar_geracao:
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

                        st.session_state.cards_gerados = []
                        st.session_state.gap_resultado = ""
                        prog_gen = st.progress(0.0, text=f"⚡ Gerando card 1 de {qtd_ia} (com Tabela Comparativa Macro)...")
                        live_gen_slot = st.empty()

                        gerados_seq: list[dict] = []
                        for i_seq in range(1, qtd_ia + 1):
                            if i_seq > 1:
                                prog_gen.progress(
                                    (i_seq - 1) / qtd_ia,
                                    text=f"⚡ Gerando card {i_seq} de {qtd_ia}... ({len(gerados_seq)} já pronto(s) abaixo para você ir revisando!)",
                                )
                            card_i = ai_engine.gerar_card_unico_sequencial_ia(
                                api_key=api_key,
                                conteudo=conteudo,
                                area=area_ia,
                                indice_atual=i_seq,
                                total_solicitado=qtd_ia,
                                subtema=subtema_ia,
                                foco_frente=foco_frente,
                                profundidade=profundidade,
                                cards_existentes=relacionados,
                                cards_ja_gerados_lote=gerados_seq,
                                anexos=anexos_lista,
                                modelo=modelo_ia,
                            )
                            if card_i:
                                gerados_seq.append(card_i)
                                st.session_state.cards_gerados = list(gerados_seq)
                                with live_gen_slot.container():
                                    st.info(f"👁️ Acompanhando ao vivo: **{len(gerados_seq)} de {qtd_ia}** card(s) prontos...")
                                    anki_bridge.renderizar_preview_anki(
                                        gerados_seq,
                                        modo_escuro=modo_escuro_cards,
                                        altura=min(620, 260 + len(gerados_seq) * 140),
                                    )

                        prog_gen.progress(1.0, text=f"✅ Concluído: {len(gerados_seq)} de {qtd_ia} cards V5 gerados!")
                        live_gen_slot.empty()
                        if len(gerados_seq) == qtd_ia:
                            st.success(f"✅ Todos os {len(gerados_seq)} cards V5 prontos!")
                        else:
                            st.warning(f"⚠️ Gerados {len(gerados_seq)} de {qtd_ia} cards (tente novamente se quiser completar).")
                    except Exception as e:
                        st.error(f"Erro ao gerar cards: {e}")
        else:
            st.caption("A IA audita os cards que você JÁ possui sobre o tema, monta o mapa mental e gera 5 cards V5 apenas das lacunas.")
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
                            analise, novos_gap = ai_engine.analisar_lacunas_tema_ia(
                                api_key, tema_gap, banca_gap, cards_tema, modelo=modelo_ia
                            )
                            st.session_state.gap_resultado = analise
                            st.session_state.cards_gerados = novos_gap
                    except Exception as e:
                        st.error(f"Erro no Raio-X: {e}")

            if st.session_state.gap_resultado:
                with st.container(border=True):
                    st.markdown(st.session_state.gap_resultado)

        # Área unificada de Preview, Edição e Envio para Anki
        if st.session_state.cards_gerados:
            st.markdown("---")
            c_h1, c_h2, c_h3 = st.columns([2.2, 1, 0.7])
            c_h1.subheader(f"🃏 Cards V5 Prontos ({len(st.session_state.cards_gerados)})")
            if c_h2.button("💾 Salvar no Acervo da Nuvem", use_container_width=True):
                atualizar_acervo(st.session_state.cards_gerados + st.session_state.acervo)
                st.success("Salvo no acervo e sincronizado com o GitHub!")
            if c_h3.button("🧹 Limpar", use_container_width=True):
                st.session_state.cards_gerados = []
                st.session_state.gap_resultado = ""
                st.rerun()

            anki_bridge.render_anki_send_widget(
                st.session_state.cards_gerados, widget_id="gen_v5_sender", modo_escuro=site_escuro, cor_destaque=cor_accent
            )

            sub_prev, sub_edit, sub_copy = st.tabs(["👁️ Preview Visual Anki", "✏️ Editar / Refinar com IA", "📋 Copiar (Frente | Verso)"])
            with sub_prev:
                anki_bridge.renderizar_preview_anki(st.session_state.cards_gerados, modo_escuro=modo_escuro_cards, altura=560)
            with sub_edit:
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
                                        nf, nv = ai_engine.refinar_card_individual_ia(
                                            api_key, nova_frente, novo_verso, inst_ref, modelo=modelo_ia
                                        )
                                        st.session_state.cards_gerados[i]["frente"] = nf
                                        st.session_state.cards_gerados[i]["verso"] = nv
                                        st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao refinar: {e}")
            with sub_copy:
                linhas_txt = [
                    f"{srs_engine.limpar_html_card(c['frente'])} | {srs_engine.limpar_html_card(c['verso'])}"
                    for c in st.session_state.cards_gerados
                ]
                st.code("\n".join(linhas_txt), language="html")

    # ------------------------
    # ABA 2: OTIMIZAR & RECICLAR CARDS (CRITÉRIOS 100% TRANSPARENTES!)
    # ------------------------
    with tab_otim:
        st.subheader("♻️ Otimizar & Reciclar Cards (Critérios Explícitos • Zero Duplicatas)")
        st.caption(
            "Defina exatamente quais cards selecionar pela **contagem de caracteres de texto limpo** (ignorando tags HTML) na **Frente**, no **Verso** e no **Total**, visualize os candidatos antes de rodar a IA e substitua no lugar no Anki mantendo seu histórico SM-2/FSRS."
        )

        # Presets rápidos (1 clique preenche os campos numéricos abaixo)
        presets_otim = [
            "📏 Cards Longos / Verbosos (Compactar)",
            "🪶 Cards Rasos / Curtos (Enriquecer)",
            "🎯 Todos sem Padrão V5 (Adicionar Tema Maior)",
            "🔄 Converter Cloze Legado → Básico V5",
            "⚙️ Critério Personalizado (Manual)",
        ]
        p_col1, p_col2 = st.columns([2.2, 1])
        preset_sel = p_col1.selectbox(
            "Preset rápido de seleção (preenche os critérios abaixo)",
            presets_otim,
            index=presets_otim.index(st.session_state.otim_preset_aplicado)
            if st.session_state.otim_preset_aplicado in presets_otim
            else 0,
        )
        if preset_sel != st.session_state.otim_preset_aplicado and not preset_sel.startswith("⚙️"):
            aplicar_preset_otimizacao(preset_sel)
            st.rerun()
        elif preset_sel != st.session_state.otim_preset_aplicado:
            st.session_state.otim_preset_aplicado = preset_sel

        modo_ia_rec = p_col2.selectbox(
            "Ação da IA sobre os selecionados",
            [
                "Automático (Enriquecer rasos / Compactar longos)",
                "Compactar & Organizar (Anti-textão)",
                "Enriquecer Rasos (Adicionar Tema Maior)",
                "Converter Cloze → Básico V5",
            ],
            index=(
                1 if preset_sel.startswith("📏")
                else 2 if preset_sel.startswith("🪶") or preset_sel.startswith("🎯")
                else 3 if preset_sel.startswith("🔄")
                else 0
            ),
        )

        # Painel de critérios numéricos explícitos
        with st.container(border=True):
            st.markdown("##### 📐 Critérios de Seleção por Caracteres (texto limpo, sem tags HTML)")
            st.caption("Deixe o **Máximo = 0** quando não quiser limitar o teto superior.")

            r1c1, r1c2, r1c3, r1c4, r1c5, r1c6 = st.columns(6)
            min_f = r1c1.number_input("Frente Mín.", min_value=0, max_value=5000, step=20, key="otim_min_f")
            max_f = r1c2.number_input("Frente Máx.", min_value=0, max_value=5000, step=20, key="otim_max_f")
            min_v = r1c3.number_input("Verso Mín.", min_value=0, max_value=10000, step=20, key="otim_min_v")
            max_v = r1c4.number_input("Verso Máx.", min_value=0, max_value=10000, step=20, key="otim_max_v")
            min_t = r1c5.number_input("Total (F+V) Mín.", min_value=0, max_value=15000, step=25, key="otim_min_t")
            max_t = r1c6.number_input("Total (F+V) Máx.", min_value=0, max_value=15000, step=25, key="otim_max_t")

            todas_tags_otim = sorted({t for item in indice_acervo for t in item["tags"]})
            r2c1, r2c2, r2c3 = st.columns([1.4, 1.1, 1.1])
            filtro_tema_otim = r2c1.text_input("Filtrar por tema ou palavra (opcional)", placeholder="Ex: cardiologia, sepse, rim...")
            filtro_tag_otim = r2c2.selectbox("Filtrar por Tag", ["Todas"] + todas_tags_otim, key="otim_tag_sel")
            ordenacao_otim = r2c3.selectbox(
                "Ordenar fila por",
                [
                    "Mais longos primeiro",
                    "Mais curtos primeiro",
                    "Verso mais curto primeiro",
                    "Verso mais longo primeiro",
                    "Frente mais longa primeiro",
                    "Aleatório",
                ],
            )

            r3c1, r3c2, r3c3, r3c4 = st.columns(4)
            ign_v5 = r3c1.checkbox("Ignorar cards já no Padrão V5", key="otim_ign_v5")
            ign_img = r3c2.checkbox("Ignorar cards com imagens (<img>)", key="otim_ign_img", help="Evita perder imagens locais do Anki ao reescrever o HTML.")
            only_nid = r3c3.checkbox("Apenas vinculados (com note_id)", key="otim_only_nid")
            only_cloze = r3c4.checkbox("Apenas Cloze legado ({{c1::}})", key="otim_only_cloze")

        # Filtragem transparente
        elegiveis = srs_engine.filtrar_cards_por_criterios(
            indice_acervo,
            busca=filtro_tema_otim,
            tag=filtro_tag_otim,
            min_frente=int(min_f),
            max_frente=int(max_f),
            min_verso=int(min_v),
            max_verso=int(max_v),
            min_total=int(min_t),
            max_total=int(max_t),
            ignorar_ja_v5=ign_v5,
            ignorar_com_img=ign_img,
            apenas_com_note_id=only_nid,
            apenas_cloze=only_cloze,
            ordenacao=ordenacao_otim,
        )

        # Banner de critério ativo legível
        def _faixa(mn: int, mx: int) -> str:
            if mn == 0 and mx == 0:
                return "qualquer"
            if mx == 0:
                return f"≥ {mn}"
            if mn == 0:
                return f"≤ {mx}"
            return f"{mn} a {mx}"

        pct_elig = round(len(elegiveis) / max(1, stats_acervo["total"]) * 100, 1)
        extras_regra = []
        if ign_v5:
            extras_regra.append("sem Padrão V5")
        if ign_img:
            extras_regra.append("sem &lt;img&gt;")
        if only_nid:
            extras_regra.append("com note_id")
        if only_cloze:
            extras_regra.append("somente Cloze")
        if filtro_tag_otim != "Todas":
            extras_regra.append(f"tag={filtro_tag_otim}")
        if filtro_tema_otim.strip():
            extras_regra.append(f'busca="{filtro_tema_otim.strip()}"')

        chips_html = (
            f'<span class="criteria-chip">Frente: {_faixa(int(min_f), int(max_f))} ch</span>'
            f'<span class="criteria-chip">Verso: {_faixa(int(min_v), int(max_v))} ch</span>'
            f'<span class="criteria-chip">Total (F+V): {_faixa(int(min_t), int(max_t))} ch</span>'
            + "".join(f'<span class="criteria-chip">{ex}</span>' for ex in extras_regra)
        )
        st.markdown(
            f'<div class="criteria-banner">'
            f'<b>🔎 Critério Ativo:</b> {chips_html}<br>'
            f'<b>Resultado:</b> <b>{len(elegiveis):,}</b> de {stats_acervo["total"]:,} cards elegíveis (<b>{pct_elig}%</b> do acervo).'
            f'</div>',
            unsafe_allow_html=True,
        )

        # Pré-visualização e seleção manual/automática antes de chamar a IA
        selecionados_manuais: list[dict] = []
        if elegiveis:
            amostra_vis = elegiveis[:30]
            df_cand = pd.DataFrame([
                {
                    "Selecionar": False,
                    "Frente (prévia)": it["fp"][:110],
                    "Frente (ch)": it["len_f"],
                    "Verso (ch)": it["len_v"],
                    "Total (ch)": it["len_total"],
                    "Formato": "V5 ✅" if it["tem_v5"] else ("Cloze" if it["eh_cloze"] else "Legado"),
                    "Anki ID": "✅" if it["tem_note_id"] else "—",
                }
                for it in amostra_vis
            ])
            with st.expander(f"📋 Ver e escolher cards elegíveis (exibindo top {len(amostra_vis)} de {len(elegiveis):,})", expanded=True):
                st.caption("Marque os cards específicos que deseja otimizar (máx. 8 por lote) **ou** deixe desmarcado para pegar automaticamente os próximos N cards da fila.")
                edited_df = st.data_editor(
                    df_cand,
                    use_container_width=True,
                    hide_index=True,
                    disabled=["Frente (prévia)", "Frente (ch)", "Verso (ch)", "Total (ch)", "Formato", "Anki ID"],
                    key="editor_candidatos_otim",
                )
                idxs_marcados = edited_df.index[edited_df["Selecionar"]].tolist()
                selecionados_manuais = [amostra_vis[i]["card"] for i in idxs_marcados[:8]]

        col_act1, col_act2, col_act3 = st.columns([1.4, 0.9, 1.3])
        foco_enriq = col_act1.text_input("Instrução extra para a IA (opcional)", placeholder="Ex: manter doses, criar tabela comparativa...")
        qtd_rec = col_act2.slider("Lote automático (se nenhum marcado)", 1, 8, 4)

        alvo_lote_count = len(selecionados_manuais) if selecionados_manuais else min(qtd_rec, len(elegiveis))
        rotulo_btn = (
            f"♻️ Otimizar {alvo_lote_count} Card(s) Marcado(s)"
            if selecionados_manuais
            else f"♻️ Otimizar Próximos {alvo_lote_count} Card(s) da Fila"
        )
        if col_act3.button(rotulo_btn, type="primary", use_container_width=True, disabled=alvo_lote_count == 0):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            else:
                try:
                    if selecionados_manuais:
                        amostra_cards = selecionados_manuais
                    elif ordenacao_otim == "Aleatório":
                        amostra_cards = [it["card"] for it in random.sample(elegiveis, min(qtd_rec, len(elegiveis)))]
                    else:
                        amostra_cards = [it["card"] for it in elegiveis[:qtd_rec]]

                    total_lote = len(amostra_cards)
                    st.session_state.cards_enriquecidos = []
                    prog_rec = st.progress(0.0, text=f"♻️ Otimizando card 1 de {total_lote} (preservando Visão Macro Comparativa)...")
                    live_rec_slot = st.empty()

                    otimizados_seq: list[dict] = []
                    falhas_seq = 0
                    for idx_r, orig_c in enumerate(amostra_cards, 1):
                        prev_tit = srs_engine.texto_plano_card(orig_c.get("frente", ""))[:65]
                        if idx_r > 1:
                            prog_rec.progress(
                                (idx_r - 1) / total_lote,
                                text=f"♻️ Otimizando card {idx_r} de {total_lote}: '{prev_tit}...' ({len(otimizados_seq)} já pronto(s) abaixo!)",
                            )
                        gc = ai_engine.otimizar_card_unico_ia(
                            api_key=api_key,
                            card_original=orig_c,
                            modo=modo_ia_rec,
                            foco_extra=foco_enriq,
                            modelo=modelo_ia,
                        )
                        if gc:
                            otimizados_seq.append(gc)
                            st.session_state.cards_enriquecidos = list(otimizados_seq)
                            with live_rec_slot.container():
                                st.info(
                                    f"👁️ Acompanhando ao vivo: **{len(otimizados_seq)} de {total_lote}** card(s) otimizados — você já pode revisar enquanto os demais são gerados!"
                                )
                                anki_bridge.renderizar_comparativo_reciclagem(
                                    otimizados_seq,
                                    modo_escuro=modo_escuro_cards,
                                    altura=min(620, 280 + len(otimizados_seq) * 160),
                                )
                        else:
                            falhas_seq += 1

                    prog_rec.progress(1.0, text=f"✅ Concluído: {len(otimizados_seq)} de {total_lote} cards reciclados no Padrão V5 Macro!")
                    live_rec_slot.empty()
                    if falhas_seq:
                        st.warning(f"⚠️ {len(otimizados_seq)} de {total_lote} card(s) otimizados ({falhas_seq} falharam na resposta da IA).")
                    else:
                        st.success(f"✅ Todos os {len(otimizados_seq)} de {total_lote} card(s) otimizados com sucesso!")
                except Exception as e:
                    st.error(f"Erro na reciclagem IA: {e}")

        if st.session_state.cards_enriquecidos:
            st.markdown("---")
            anki_bridge.render_anki_recycle_widget(
                st.session_state.cards_enriquecidos, widget_id="tab_rec_widget", modo_escuro=site_escuro, cor_destaque=cor_accent
            )
            c_upd1, c_upd2 = st.columns([2, 1])
            if c_upd1.button("💾 Atualizar também no Acervo do Site (Nuvem)", key="rep_site_tab", use_container_width=True):
                n_rep = substituir_cards_no_acervo_site(st.session_state.cards_enriquecidos)
                st.success(f"♻️ {n_rep} card(s) atualizados no acervo do site (backup automático salvo)!")
            if c_upd2.button("🧹 Limpar Comparativo", key="clr_rec_tab", use_container_width=True):
                st.session_state.cards_enriquecidos = []
                st.rerun()
            anki_bridge.renderizar_comparativo_reciclagem(
                st.session_state.cards_enriquecidos, modo_escuro=modo_escuro_cards, altura=580
            )

    # ------------------------
    # ABA 3: ESTUDO ATIVO (SRS)
    # ------------------------
    with tab_srs:
        todas_tags_srs = sorted({t for item in indice_acervo for t in item["tags"]})
        col_f1, col_f2, col_f3 = st.columns([1.2, 1.5, 1])
        tag_sel = col_f1.selectbox("Filtrar por Tag", ["Todas"] + todas_tags_srs, key="srs_tag")
        busca_srs = col_f2.text_input("Buscar no card", placeholder="Ex: sepse, pré-eclâmpsia, rim, ATLS...", key="srs_busca")
        apenas_pend = col_f3.checkbox("Apenas pendentes hoje", value=True, key="srs_pend")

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
            lf_c = len(srs_engine.texto_plano_card(card_atual.get("frente", "")))
            lv_c = len(srs_engine.texto_plano_card(card_atual.get("verso", "")))

            st.caption(
                f"Card {idx + 1} de {len(fila)} na fila • Frente: {lf_c} ch | Verso: {lv_c} ch | Total: {lf_c + lv_c} ch • Tags: {', '.join(tags_card) or 'Geral'}"
            )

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
                            with st.spinner("Reciclando para V5 estratégico..."):
                                st.session_state.estudo_enriquecido = ai_engine.otimizar_ou_enriquecer_cards_ia(
                                    api_key, [card_atual], modelo=modelo_ia
                                )
                        except Exception as e:
                            st.error(f"Erro na IA: {e}")

                if st.session_state.estudo_explicacao:
                    with st.container(border=True):
                        st.markdown(st.session_state.estudo_explicacao)

                if st.session_state.estudo_enriquecido:
                    st.markdown("### ♻️ Reciclagem no Lugar (Antes vs. Depois)")
                    if st.button("💾 Atualizar também no Acervo do Site", key="rep_site_srs", use_container_width=True):
                        n_rep = substituir_cards_no_acervo_site(st.session_state.estudo_enriquecido)
                        if n_rep:
                            st.success("Card substituído no acervo do site (backup automático salvo)!")
                            st.session_state.estudo_enriquecido = []
                            st.rerun()
                    anki_bridge.render_anki_recycle_widget(
                        st.session_state.estudo_enriquecido, widget_id="srs_rec_widget", modo_escuro=site_escuro, cor_destaque=cor_accent
                    )
                    anki_bridge.renderizar_comparativo_reciclagem(
                        st.session_state.estudo_enriquecido, modo_escuro=modo_escuro_cards, altura=470
                    )

    # ------------------------
    # ABA 4: CONEXÃO & ACERVO ANKI
    # ------------------------
    with tab_sync:
        anki_bridge.render_anki_hub_widget(modo_escuro=site_escuro, cor_destaque=cor_accent)

        with st.container(border=True):
            st.subheader("📦 Importar Cards para a Nuvem (.json da API acima ou backup .apkg)")
            st.caption("💡 Importar pelo `.json` puxado do botão verde acima vincula o `note_id` exato de cada card, garantindo reciclagem 100% no lugar!")
            modo_import = st.radio(
                "Modo de importação",
                [
                    "Substituir acervo do site (recomendado — limpa o antigo e evita duplicatas)",
                    "Mesclar com o acervo atual (adiciona apenas novos)",
                ],
                index=0,
            )
            arquivo = st.file_uploader("Envie o arquivo .json puxado do Anki ou um backup .apkg", type=["json", "apkg"])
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
                            st.success(f"Acervo substituído com sucesso! Backup salvo. Total limpo: {len(limpos)} cards.")
                        else:
                            frentes_existentes = {item["fp_low"] for item in indice_acervo}
                            novos = [
                                e for e in extraidos
                                if srs_engine.texto_plano_card(e.get("frente", "")).lower() not in frentes_existentes
                                and srs_engine.texto_plano_card(e.get("frente", ""))
                            ]
                            atualizar_acervo(novos + acervo)
                            st.success(f"{len(novos)} novos cards adicionados (total: {len(st.session_state.acervo)})!")
                        st.rerun()
                except Exception as e:
                    st.error(f"Erro ao importar arquivo: {e}")

        with st.expander("🛡️ Segurança, Zerar Acervo do Site & Restaurar Backup"):
            st.info(
                "**Blindagem ativa no Anki:** Trava de código (whitelist) bloqueia 100% qualquer comando de exclusão (`deleteNotes`, `deleteDecks`). "
                "A reciclagem usa `updateNoteFields` no lugar."
            )
            confirma_zerar = st.checkbox("Confirmo que quero zerar os cards atuais do site (não altera seu Anki Desktop)")
            col_z1, col_z2 = st.columns(2)
            if col_z1.button("🗑️ Zerar Acervo do Site", disabled=not confirma_zerar, use_container_width=True):
                anki_sync.criar_backup_acervo(acervo)
                st.session_state.estudo_idx = 0
                atualizar_acervo([])
                st.success("Acervo do site zerado (backup salvo).")
                st.rerun()
            if col_z2.button("♻️ Restaurar Último Backup", use_container_width=True):
                bk = anki_sync.restaurar_backup_acervo()
                if bk is not None:
                    atualizar_acervo(bk)
                    st.success(f"Backup restaurado ({len(bk)} cards)!")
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
                    "Frente": item["fp"][:140],
                    "Verso": item["vp"][:160],
                    "Ch Frente": item["len_f"],
                    "Ch Verso": item["len_v"],
                    "Ch Total": item["len_total"],
                    "Formato": "V5 ✅" if item["tem_v5"] else ("Cloze" if item["eh_cloze"] else "Legado"),
                    "Tags": ", ".join(item["tags"]),
                    "ID Anki": item["card"].get("note_id", "—"),
                })
                if len(filtrados) >= 120 and not busca_low:
                    break
        st.caption(f"Exibindo {min(120, len(filtrados))} cards")
        if filtrados:
            st.dataframe(pd.DataFrame(filtrados[:120]), use_container_width=True, hide_index=True)


# ========================
# PÁGINA 3: NOTION STUDIO (EXTENSÃO DIRETA DO NOTION!)
# ========================
elif pagina == "📓 Notion Studio":
    st.title("📓 Notion Studio • Extensão Direta com IA")
    st.caption("Navegue pelas suas pastas e páginas do Notion, leia resumos completos aqui dentro, melhore páginas inteiras ou tópicos específicos no Padrão Ouro (sempre criando cópia segura)")

    def _abrir_pagina_notion(page_id: str, titulo_hint: str = "", pasta_hint: str = "", forcar_reload: bool = False):
        cache_pags = st.session_state.notion_content_cache
        if not forcar_reload and page_id in cache_pags:
            st.session_state.notion_pagina_lida = cache_pags[page_id]
        else:
            with st.spinner(f"Carregando '{titulo_hint or 'página'}' do Notion (leitura paralela)..."):
                lida = notion_engine.ler_pagina_notion_completa(notion_token, page_id)
                cache_pags[page_id] = lida
                st.session_state.notion_pagina_lida = lida
        st.session_state.notion_origem_page_id = page_id
        st.session_state.notion_origem_titulo = st.session_state.notion_pagina_lida["meta"].get("titulo", titulo_hint)
        st.session_state.notion_pasta_aberta = pasta_hint
        st.session_state.notion_page_cards_v5 = []

    # Barra compacta de conexão Notion
    with st.expander(
        f"🔌 Conexão Notion API — {'✅ Conectada' if notion_token else '⚠️ Configurar Token'}",
        expanded=not bool(notion_token),
    ):
        cn1, cn2, cn3 = st.columns([1.4, 1.4, 0.8])
        tok_in = cn1.text_input("NOTION_TOKEN (Internal Integration Secret)", value=notion_token, type="password", key="nt_tok_in")
        par_in = cn2.text_input(
            "NOTION_PARENT_PAGE_ID (ID ou URL da página-mãe)",
            value=notion_parent,
            placeholder="Cole o ID ou URL completa da página-mãe no Notion",
            key="nt_par_in",
        )
        if cn3.button("🔌 Testar & Aplicar", use_container_width=True):
            st.session_state.notion_token_sessao = tok_in.strip()
            st.session_state.notion_parent_sessao = notion_engine.formatar_id_notion(par_in)
            notion_token = st.session_state.notion_token_sessao
            notion_parent = st.session_state.notion_parent_sessao
            ok_n, msg_n = notion_engine.testar_notion_api(notion_token)
            if ok_n:
                st.success(f"✅ {msg_n}")
                st.session_state.notion_paginas_cache = []
                st.session_state.notion_content_cache = {}
            else:
                st.error(msg_n)
        if not notion_token:
            st.caption(
                "Crie uma integração em `notion.so/my-integrations`, compartilhe suas páginas de estudo com ela (`⋯ → Conectar a`) e salve `NOTION_TOKEN` e `NOTION_PARENT_PAGE_ID` nos Secrets."
            )

    tab_ler, tab_novo, tab_bib = st.tabs([
        "📖 Explorar & Editar no Notion",
        "➕ Criar Novo Resumo (Tópicos → IA → Notion)",
        f"📚 Biblioteca Local ({len(dados.get('resumos_notion', []))})",
    ])

    # ------------------------
    # ABA 1: EXPLORADOR HIERÁRQUICO MEDGRUPO (PASTA TOPO -> ÁREA À ESQUERDA | AULA AO LADO -> LEITOR EMBAIXO)
    # ------------------------
    with tab_ler:
        # Carrega índice paginado completo na 1ª entrada (até 1000 páginas!)
        if notion_token and not st.session_state.notion_paginas_cache:
            try:
                with st.spinner("Indexando suas pastas, áreas e aulas do Notion..."):
                    st.session_state.notion_paginas_cache = notion_engine.listar_paginas_notion(notion_token, limite=1000)
            except Exception as e:
                st.error(f"Erro ao listar páginas do Notion: {e}")

        pags_todas = st.session_state.notion_paginas_cache

        if notion_token and pags_todas:
            # Barra superior: Pasta dentro de MEDGRUPO + Busca global instantânea + Sync
            with st.container(border=True):
                tb1, tb2, tb3, tb4 = st.columns([1.55, 1.45, 0.85, 0.45])
                ver_todas_pastas = tb3.toggle("Todas pastas", value=False, help="Desligado = mostra apenas as abas dentro de MEDGRUPO.")
                hier = notion_engine.construir_navegacao_medgrupo(pags_todas, apenas_medgrupo=not ver_todas_pastas)
                abas_topo = hier["abas_topo"]
                filhos_por_id = hier["filhos_por_id"]

                # Padrão: seleciona MEDCURSO automaticamente se existir nas abas de MEDGRUPO
                idx_def_aba = 0
                for idx_a, a in enumerate(abas_topo):
                    if "medcurso" in a["titulo"].lower():
                        idx_def_aba = idx_a
                        break

                if abas_topo:
                    rotulo_topo = (
                        f"📁 Aba dentro de {hier['medgrupo_titulo'] or 'MEDGRUPO'}"
                        if not ver_todas_pastas
                        else "📁 Pasta Raiz do Notion"
                    )
                    aba_sel = tb1.selectbox(
                        rotulo_topo,
                        abas_topo,
                        index=idx_def_aba,
                        format_func=lambda p: f"{p['icone']} {p['titulo']} ({len(filhos_por_id.get(p['id'], []))} áreas)",
                        key="not_aba_topo_sel",
                    )
                else:
                    aba_sel = None
                    tb1.warning("Nenhuma pasta com subpáginas encontrada.")

                busca_rapida = tb2.text_input(
                    "🔎 Buscar aula em qualquer área",
                    placeholder="Ex: coronarianas, delirium, pancreatite...",
                    key="not_busca_global",
                )
                if tb4.button("🔄", help="Recarregar árvore completa do Notion", use_container_width=True):
                    try:
                        with st.spinner("Sincronizando todas as pastas e aulas do Notion..."):
                            st.session_state.notion_paginas_cache = notion_engine.listar_paginas_notion(notion_token, limite=1000)
                            st.session_state.notion_content_cache = {}
                            st.session_state.notion_aulas_cache = {}
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro: {e}")

            # 2 Colunas lado a lado: ESQUERDA = Área / Matéria | DIREITA = Aula Específica!
            col_area, col_aula = st.columns([1.05, 1.35], gap="large")

            # --- COLUNA ESQUERDA: ÁREA / MATÉRIA (dentro da aba selecionada acima, ex.: MEDCURSO) ---
            with col_area:
                with st.container(border=True):
                    areas_raw = filhos_por_id.get(aba_sel["id"], []) if aba_sel else []
                    ac_h1, ac_h2 = st.columns([2, 1.1])
                    ac_h1.markdown(f"#### 📚 Áreas em {aba_sel['titulo'] if aba_sel else 'Notion'} ({len(areas_raw)})")
                    ord_areas = ac_h2.radio("Ordem áreas", ["A → Z", "Recentes"], horizontal=True, label_visibility="collapsed", key="not_ord_areas")

                    filtro_area_txt = st.text_input(
                        "Filtrar área",
                        placeholder="🔎 Filtrar área (ex: cardio, neuro, psiq)...",
                        label_visibility="collapsed",
                        key="not_filtro_area",
                    )
                    fa_low = filtro_area_txt.strip().lower()
                    areas_filt = [a for a in areas_raw if not fa_low or fa_low in a["titulo"].lower()]
                    if ord_areas == "A → Z":
                        areas_filt = sorted(areas_filt, key=lambda x: notion_engine.chave_ordenacao_natural(x["titulo"]))

                    # Garante área selecionada válida
                    ids_areas_vis = {a["id"] for a in areas_filt}
                    if st.session_state.notion_area_sel_id not in ids_areas_vis and areas_filt:
                        # Se a área anteriormente selecionada não pertence à nova aba (ex.: trocou MEDCURSO -> MED), limpa
                        if st.session_state.notion_area_sel_id not in {a["id"] for a in areas_raw}:
                            st.session_state.notion_area_sel_id = areas_filt[0]["id"]
                            st.session_state.notion_area_sel_titulo = areas_filt[0]["titulo"]

                    # Exibe as Áreas em grade compacta de 2 colunas para caber tudo limpo sem scroll infinito!
                    if areas_filt:
                        for i_ar in range(0, len(areas_filt), 2):
                            c_ar1, c_ar2 = st.columns(2)
                            for c_ar, area_obj in zip((c_ar1, c_ar2), areas_filt[i_ar : i_ar + 2]):
                                n_aulas = len(filhos_por_id.get(area_obj["id"], []))
                                badge_n = f" ({n_aulas})" if n_aulas else ""
                                ativa_ar = area_obj["id"] == st.session_state.notion_area_sel_id
                                if c_ar.button(
                                    f"{area_obj['icone']} {area_obj['titulo'][:24]}{badge_n}",
                                    key=f"sel_area_{area_obj['id']}",
                                    type="primary" if ativa_ar else "secondary",
                                    use_container_width=True,
                                    help=f"{area_obj['titulo']} • {n_aulas} sub-aula(s)",
                                ):
                                    st.session_state.notion_area_sel_id = area_obj["id"]
                                    st.session_state.notion_area_sel_titulo = area_obj["titulo"]
                                    # Se esta área não tem sub-aulas (ela mesma é o resumo, como PSIQUIATRIA), já abre no leitor!
                                    if n_aulas == 0:
                                        try:
                                            aulas_check = notion_engine.listar_aulas_da_area_notion(notion_token, area_obj["id"], filhos_por_id)
                                            st.session_state.notion_aulas_cache[area_obj["id"]] = aulas_check
                                            if not aulas_check:
                                                _abrir_pagina_notion(
                                                    area_obj["id"],
                                                    area_obj["titulo"],
                                                    aba_sel["titulo"] if aba_sel else "Notion",
                                                )
                                        except Exception:
                                            pass
                                    st.rerun()
                    else:
                        st.info("Nenhuma área encontrada neste filtro.")

            # --- COLUNA DIREITA (AO LADO): AULA ESPECÍFICA ---
            with col_aula:
                with st.container(border=True):
                    q_glob = busca_rapida.strip().lower()
                    if q_glob:
                        # Busca instantânea global por aula
                        res_glob = [
                            p for p in pags_todas
                            if q_glob in p["titulo"].lower() or q_glob in p.get("pasta", "").lower()
                        ]
                        res_glob = sorted(res_glob, key=lambda x: notion_engine.chave_ordenacao_natural(x["titulo"]))
                        st.markdown(f"#### 🔎 Resultados para '{busca_rapida.strip()}' ({len(res_glob)})")
                        if not res_glob:
                            st.info("Nenhuma aula encontrada com esse termo.")
                        for p in res_glob[:20]:
                            ativa_p = p["id"] == st.session_state.notion_origem_page_id
                            if st.button(
                                f"{p['icone']} {p['titulo'][:52]}  •  📁 {p.get('pasta', '')[:20]}",
                                key=f"glob_aula_{p['id']}",
                                type="primary" if ativa_p else "secondary",
                                use_container_width=True,
                            ):
                                try:
                                    _abrir_pagina_notion(p["id"], p["titulo"], p.get("pasta", ""))
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao abrir aula: {e}")
                    else:
                        area_id_at = st.session_state.notion_area_sel_id
                        area_tit_at = st.session_state.notion_area_sel_titulo
                        if area_id_at:
                            if area_id_at not in st.session_state.notion_aulas_cache:
                                aulas_area = notion_engine.listar_aulas_da_area_notion(notion_token, area_id_at, filhos_por_id)
                                st.session_state.notion_aulas_cache[area_id_at] = aulas_area
                            else:
                                aulas_area = st.session_state.notion_aulas_cache[area_id_at]

                            au_h1, au_h2 = st.columns([2.2, 1])
                            au_h1.markdown(f"#### 📄 Aulas de {area_tit_at} ({len(aulas_area)})")
                            if au_h2.button("📖 Abrir página da Área", key="open_area_self", use_container_width=True):
                                try:
                                    _abrir_pagina_notion(area_id_at, area_tit_at, aba_sel["titulo"] if aba_sel else "Notion")
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao abrir: {e}")

                            if aulas_area:
                                id_aberta = st.session_state.notion_origem_page_id
                                for aula in aulas_area:
                                    ativa_au = aula["id"] == id_aberta
                                    if st.button(
                                        f"{aula.get('icone', '📄')} {aula['titulo'][:62]}",
                                        key=f"open_aula_{aula['id']}",
                                        type="primary" if ativa_au else "secondary",
                                        use_container_width=True,
                                    ):
                                        try:
                                            _abrir_pagina_notion(aula["id"], aula["titulo"], f"{aba_sel['titulo'] if aba_sel else ''} / {area_tit_at}")
                                            st.rerun()
                                        except Exception as e:
                                            st.error(f"Erro ao abrir aula: {e}")
                            else:
                                st.info(
                                    f"**{area_tit_at}** não possui sub-aulas separadas — o resumo está escrito diretamente na página da área. "
                                    f"Clique em **📖 Abrir página da Área** acima para ler e editar!"
                                )
                        else:
                            st.info("👈 Selecione uma **Área** ao lado para listar as aulas específicas.")
        elif notion_token:
            st.info("Nenhuma página compartilhada encontrada. Conecte a integração às suas páginas no Notion (`⋯ → Conectar a`).")
        else:
            st.info("Configure o `NOTION_TOKEN` acima para navegar nas suas pastas e aulas do Notion.")

        with st.expander("📋 Ou colar / subir resumo manual (.md / .txt)"):
            up_res = st.file_uploader("Subir .md ou .txt", type=["md", "txt"], key="up_md_notion")
            txt_manual_init = up_res.read().decode("utf-8", errors="ignore") if up_res is not None else ""
            tit_man = st.text_input("Título", value="Resumo Importado")
            txt_man = st.text_area("Conteúdo:", value=txt_manual_init, height=130)
            if st.button("📥 Abrir no Leitor / IA"):
                if txt_man.strip():
                    st.session_state.notion_pagina_lida = {
                        "meta": {"id": "", "titulo": tit_man.strip(), "icone": "📓", "url": ""},
                        "blocos": [],
                        "markdown": txt_man.strip(),
                        "subpaginas": [],
                        "secoes": notion_engine.extrair_secoes_markdown(txt_man.strip()),
                    }
                    st.session_state.notion_origem_page_id = ""
                    st.session_state.notion_origem_titulo = tit_man.strip()
                    st.session_state.notion_pasta_aberta = "Importado manualmente"
                    st.rerun()

        # --- LEITOR & ESTÚDIO IA EM LARGURA TOTAL (ABAIXO DAS 2 COLUNAS DE SELEÇÃO) ---
        pag_lida = st.session_state.notion_pagina_lida
        if pag_lida:
            st.markdown("---")
            meta_p = pag_lida["meta"]
            secoes_p = pag_lida.get("secoes") or []
            subpags_p = pag_lida.get("subpaginas") or []
            md_pag = pag_lida.get("markdown") or ""

            top_r1, top_r2, top_r3 = st.columns([2.8, 0.7, 0.85])
            top_r1.markdown(f"### {meta_p.get('icone', '📄')} {meta_p.get('titulo', 'Página Aberta')}")
            pasta_lbl = st.session_state.notion_pasta_aberta or "Notion"
            top_r1.caption(f"📁 {pasta_lbl} • {len(secoes_p)} tópico(s) • {len(md_pag):,} caracteres")
            if meta_p.get("id") and top_r2.button("🔄 Recarregar", use_container_width=True):
                try:
                    _abrir_pagina_notion(meta_p["id"], meta_p.get("titulo", ""), pasta_lbl, forcar_reload=True)
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro ao recarregar: {e}")
            if meta_p.get("url"):
                top_r3.link_button("↗️ Abrir no Notion", meta_p["url"], use_container_width=True)

            if subpags_p:
                with st.container(border=True):
                    st.markdown(f"**📂 Subpáginas dentro de {meta_p.get('titulo', '')} ({len(subpags_p)}):**")
                    for s_i in range(0, min(len(subpags_p), 18), 3):
                        scols = st.columns(3)
                        for c_sub, sp in zip(scols, subpags_p[s_i : s_i + 3]):
                            if c_sub.button(f"📄 {sp['titulo'][:32]}", key=f"subpg_{sp['id']}", use_container_width=True):
                                try:
                                    _abrir_pagina_notion(sp["id"], sp["titulo"], meta_p.get("titulo", ""))
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao abrir subpágina: {e}")

            rt_ler, rt_ia, rt_cards = st.tabs([
                "📖 Ler Resumo",
                "✨ Melhorar / Editar com IA",
                "⚡ Extrair Cards V5 & .md",
            ])

            with rt_ler:
                if pag_lida.get("blocos"):
                    html_atual = notion_engine.blocos_api_para_html(
                        pag_lida["blocos"],
                        titulo=meta_p.get("titulo", ""),
                        icone=meta_p.get("icone", "📄"),
                        modo_escuro=site_escuro,
                    )
                    st.markdown(html_atual, unsafe_allow_html=True)
                else:
                    with st.container(border=True):
                        st.markdown(md_pag)

            with rt_ia:
                with st.container(border=True):
                    st.markdown("#### ✨ Alterar / Reformatar no Padrão Ouro (Cópia Segura)")

                    conteudo_alvo = md_pag
                    titulo_alvo = meta_p.get("titulo", "Resumo")
                    if len(secoes_p) >= 2:
                        escopo = st.radio(
                            "Escopo da edição com IA:",
                            ["📄 Página inteira", "🎯 Apenas 1 tópico/seção específica (mais rápido e preciso)"],
                            horizontal=True,
                            key="not_escopo_ia",
                        )
                        if escopo.startswith("🎯"):
                            sec_sel = st.selectbox(
                                "Escolha qual tópico desta página deseja melhorar:",
                                secoes_p,
                                format_func=lambda s: f"{'  ' * (s['nivel'] - 1)}📌 {s['titulo']} ({len(s.get('markdown', '')):,} chars)",
                            )
                            conteudo_alvo = sec_sel.get("markdown", "")
                            titulo_alvo = f"{meta_p.get('titulo', '')} — {sec_sel['titulo']} (formatada)"

                    modos_melhoria = [
                        "🎨 Reformatar no Padrão Ouro (Legenda + Sumário + Callouts coloridos + Colunas + Tabelas + ⚠️)",
                        "➕ Adicionar e Enriquecer Novos Tópicos neste Resumo",
                        "🩺 Revisão Médica & Fact-Check (corrigir imprecisões e sinalizar com ⚠️)",
                        "🔄 Enriquecer Cruzando com Meu Baralho Anki",
                        "✏️ Instrução Personalizada Livre",
                    ]
                    m_col1, m_col2 = st.columns([2.2, 1])
                    modo_mel = m_col1.selectbox("O que fazer?", modos_melhoria)
                    cruzar_anki_mel = m_col2.checkbox("Cruzar com meu Baralho Anki", value=False, key="not_mel_anki")

                    inst_extra_mel = st.text_area(
                        "Instruções extras ou novos tópicos para adicionar (opcional):",
                        height=85,
                        placeholder="Ex: Adicione tabela comparativa de doses, callout de pegadinhas e destaque contraindicações...",
                    )
                    if st.button("✨ Gerar Versão Melhorada (Padrão Ouro)", type="primary", use_container_width=True):
                        if not api_key:
                            st.error("Configure ao menos uma Chave Gemini API na barra lateral ou em Aparência & Sistema.")
                        elif not conteudo_alvo.strip():
                            st.warning("A página/seção selecionada não possui texto para melhorar.")
                        else:
                            try:
                                rel_cards = buscar_relacionados(f"{titulo_alvo} {conteudo_alvo[:500]}", limite=25) if cruzar_anki_mel else []
                                instrucao_final = f"{modo_mel}\n{inst_extra_mel}".strip()
                                with st.spinner(f"Reestruturando '{titulo_alvo}' com `{modelo_ia}`..."):
                                    doc_novo = notion_engine.melhorar_resumo_notion_estruturado_ia(
                                        api_key=api_key,
                                        titulo_atual=titulo_alvo,
                                        conteudo_atual=conteudo_alvo,
                                        instrucao=instrucao_final,
                                        banca=cfg.get("prova_alvo", "USP / ENARE"),
                                        icone_atual=meta_p.get("icone", "🩺"),
                                        cards_relacionados=rel_cards,
                                        modelo=modelo_ia,
                                    )
                                    st.session_state.notion_doc_ativo = doc_novo
                                    st.session_state.notion_cards_v5 = []
                                    mod_usado, key_idx = ai_engine.obter_info_ultima_chamada()
                                    st.success(f"✅ Versão Padrão Ouro pronta logo abaixo! (`{mod_usado}` • Chave #{key_idx})")
                            except Exception as e:
                                st.error(f"Erro ao melhorar resumo: {e}")

            with rt_cards:
                c_ex_a, c_ex_b = st.columns(2)
                if c_ex_a.button("⚡ Gerar 5 Cards V5 desta Página (Alça Fechada)", type="primary", use_container_width=True):
                    if not api_key:
                        st.error("Configure a Gemini API.")
                    else:
                        try:
                            rel_pg = buscar_relacionados(f"{meta_p.get('titulo', '')} {md_pag[:500]}", limite=12)
                            with st.spinner("Gerando 5 cards V5 com Tabela Comparativa Macro..."):
                                st.session_state.notion_page_cards_v5 = ai_engine.gerar_flashcards_ia(
                                    api_key=api_key,
                                    conteudo=md_pag[:10000],
                                    area="Clínica Médica",
                                    subtema=meta_p.get("titulo", ""),
                                    quantidade=5,
                                    cards_existentes=rel_pg,
                                    modelo=modelo_ia,
                                )
                        except Exception as e:
                            st.error(f"Erro ao gerar cards: {e}")
                c_ex_b.download_button(
                    "⬇️ Baixar esta Página (.md)",
                    data=md_pag.encode("utf-8"),
                    file_name=f"{(meta_p.get('titulo') or 'resumo').replace(' ', '_')}.md",
                    mime="text/markdown",
                    use_container_width=True,
                )
                if st.session_state.notion_page_cards_v5:
                    anki_bridge.render_anki_send_widget(
                        st.session_state.notion_page_cards_v5, widget_id="not_pg_v5_sender", modo_escuro=site_escuro, cor_destaque=cor_accent
                    )
                    anki_bridge.renderizar_preview_anki(st.session_state.notion_page_cards_v5, modo_escuro=modo_escuro_cards, altura=520)
                with st.expander("📋 Ver texto Markdown extraído da página"):
                    st.code(md_pag, language="markdown")

    # ------------------------
    # ABA 2: CRIAR NOVO RESUMO POR TÓPICOS → IA → NOTION
    # ------------------------
    with tab_novo:
        st.subheader("➕ Criar Novo Resumo Padrão Ouro para o Notion")
        st.caption(
            "Informe o título e os **tópicos que você quer que a IA enriqueça** (opcionalmente cruzando com seus flashcards do Anki e anexos/PDFs). A página já nasce formatada com Sumário, Callouts coloridos, Colunas lado a lado e Tabelas."
        )
        c_n1, c_n2, c_n3, c_n4 = st.columns([2.2, 0.7, 1.3, 1.1])
        novo_tit = c_n1.text_input("Título da nova página no Notion", placeholder="Ex: CAR 4 - INSUFICIÊNCIA CARDÍACA")
        novo_ico = c_n2.selectbox("Ícone", ["🫀", "🧠", "🫁", "🩺", "💊", "🩸", "🦴", "🤰", "👶", "🔬", "📚", "⚡"])
        nova_area = c_n3.selectbox("Grande Área", GRANDES_AREAS, key="not_new_area")
        nova_banca = c_n4.text_input("Banca Foco", value=cfg.get("prova_alvo", "USP / ENARE"), key="not_new_banca")

        topicos_in = st.text_area(
            "📝 Tópicos / Esqueleto a serem enriquecidos pela IA:",
            height=165,
            placeholder=(
                "Ex:\n"
                "- Definição e classificação (ICFEr vs ICFEp, NYHA, estágios A-D)\n"
                "- Quadro clínico e critérios de Framingham\n"
                "- Exames complementares (BNP/NT-proBNP, ECO)\n"
                "- Tratamento farmacológico: drogas que REDUZEM mortalidade (4 pilares!) vs sintomáticos\n"
                "- IC descompensada (perfis hemodinâmicos A/B/C/L e conduta)\n"
                "- Pegadinhas clássicas de prova"
            ),
        )
        c_ex1, c_ex2 = st.columns([1.6, 1])
        mat_extra_new = c_ex1.text_area("Anotações de aula / diretriz extra (opcional)", height=95)
        anexos_not = c_ex2.file_uploader(
            "Anexar prints de aula ou PDF (opcional)",
            type=["png", "jpg", "jpeg", "webp", "pdf"],
            accept_multiple_files=True,
            key="not_new_uploads",
        )
        usar_anki_new = st.checkbox("Cruzar e incorporar meus flashcards do Anki sobre este tema", value=False, key="not_new_anki")

        if st.button("🚀 Gerar Resumo Padrão Ouro com IA", type="primary", use_container_width=True):
            if not api_key:
                st.error("Configure a Gemini API na barra lateral.")
            elif not novo_tit.strip():
                st.warning("Informe o título da nova página.")
            else:
                try:
                    cards_rel = buscar_relacionados(f"{novo_tit} {topicos_in[:400]}", limite=45) if usar_anki_new else []
                    if cards_rel:
                        st.toast(f"{len(cards_rel)} cards do seu Anki usados para enriquecer o resumo!", icon="📚")
                    anexos_bin = [(f.name, f.read()) for f in (anexos_not or [])]
                    with st.spinner(f"Construindo página Notion Padrão Ouro '{novo_tit}'..."):
                        doc_criado = notion_engine.criar_resumo_notion_estruturado_ia(
                            api_key=api_key,
                            titulo=novo_tit.strip(),
                            topicos=topicos_in,
                            area=nova_area,
                            banca=nova_banca,
                            icone=novo_ico,
                            cards_tema=cards_rel,
                            material_extra=mat_extra_new,
                            anexos=anexos_bin,
                            modelo=modelo_ia,
                        )
                        st.session_state.notion_doc_ativo = doc_criado
                        st.session_state.notion_origem_page_id = ""
                        st.session_state.notion_origem_titulo = ""
                        st.session_state.notion_cards_v5 = []
                        mod_usado, key_idx = ai_engine.obter_info_ultima_chamada()
                        st.success(f"✅ Resumo Padrão Ouro gerado! (`{mod_usado}` • Chave #{key_idx}) Revise o preview abaixo e crie a cópia no Notion.")
                except Exception as e:
                    st.error(f"Erro ao criar resumo: {e}")

    # ------------------------
    # ABA 3: BIBLIOTECA LOCAL (NUVEM GITHUB)
    # ------------------------
    with tab_bib:
        resumos_salvos = dados.get("resumos_notion", [])
        if not resumos_salvos:
            st.info("Nenhum resumo salvo na biblioteca local ainda. Gere ou melhore um resumo nas abas ao lado e clique em Salvar.")
        else:
            for idx_r, r in enumerate(resumos_salvos):
                ico_r = r.get("doc", {}).get("icone", "📓") if isinstance(r.get("doc"), dict) else "📓"
                with st.expander(f"{ico_r} {r.get('titulo', 'Resumo')} ({r.get('data', '')})"):
                    if isinstance(r.get("doc"), dict):
                        st.markdown(notion_engine.notion_doc_para_html(r["doc"], modo_escuro=site_escuro), unsafe_allow_html=True)
                    else:
                        st.markdown(r.get("markdown", ""))
                    cb1, cb2, cb3 = st.columns([1.2, 1.2, 0.8])
                    cb1.download_button(
                        "⬇️ Baixar .md",
                        data=(r.get("markdown") or "").encode("utf-8"),
                        file_name=f"{r.get('titulo', 'resumo').replace(' ', '_')}.md",
                        mime="text/markdown",
                        key=f"dl_res_{idx_r}",
                        use_container_width=True,
                    )
                    if cb2.button("✨ Abrir no Editor / Publicar no Notion", key=f"load_res_{idx_r}", use_container_width=True):
                        if isinstance(r.get("doc"), dict):
                            st.session_state.notion_doc_ativo = r["doc"]
                        else:
                            st.session_state.notion_pagina_lida = {
                                "meta": {"id": "", "titulo": r.get("titulo", "Resumo"), "icone": "📓", "url": ""},
                                "blocos": [],
                                "markdown": r.get("markdown", ""),
                            }
                        st.rerun()
                    if cb3.button("🗑️ Remover", key=f"del_res_{idx_r}", use_container_width=True):
                        dados["resumos_notion"].pop(idx_r)
                        salvar_dados(dados)
                        st.rerun()

    # ========================
    # ÁREA ATIVA DE PREVIEW, REFINAMENTO & PUBLICAÇÃO DIRETA NO NOTION
    # ========================
    doc_ativo = st.session_state.notion_doc_ativo
    if doc_ativo:
        st.markdown("---")
        st.subheader(f"🎨 Preview & Publicação no Notion: {doc_ativo.get('icone', '🩺')} {doc_ativo.get('titulo', 'Resumo')}")

        # Painel de publicação direta no Notion (SEMPRE como nova página cópia — nunca altera a original!)
        with st.container(border=True):
            st.caption(
                "🛡️ **Proteção ativa no Notion:** toda publicação ou alteração sempre cria uma **nova página cópia** (ex.: `(formatada)`), mantendo sua página original 100% intacta."
            )
            pub1, pub2, pub3 = st.columns([1.8, 0.55, 1.65])
            doc_ativo["titulo"] = pub1.text_input("Título da nova página (cópia) no Notion", value=doc_ativo.get("titulo", "Resumo"))
            doc_ativo["icone"] = pub2.text_input("Emoji", value=doc_ativo.get("icone", "🩺"))

            opcoes_dest = []
            if st.session_state.notion_origem_page_id:
                opcoes_dest.append({
                    "modo": "ao_lado_original",
                    "id": st.session_state.notion_origem_page_id,
                    "label": f"📄 Cópia ao lado da original ('{st.session_state.notion_origem_titulo[:32]}')",
                })
            if notion_parent:
                opcoes_dest.append({
                    "modo": "parent",
                    "id": notion_parent,
                    "label": f"📁 Nova página na pasta-mãe padrão ({notion_parent[:8]}...)",
                })
            for p in st.session_state.notion_paginas_cache[:25]:
                opcoes_dest.append({
                    "modo": "parent",
                    "id": p["id"],
                    "label": f"{p['icone']} Dentro de: {p['titulo']}",
                })

            destino_escolhido = None
            destino_manual_id = ""
            if opcoes_dest:
                destino_escolhido = pub3.selectbox("Onde criar a cópia no Notion?", opcoes_dest, format_func=lambda x: x["label"])
            else:
                destino_manual_id = pub3.text_input("ID ou URL da página-mãe destino no Notion", value=notion_parent)

            md_gerado = notion_engine.notion_doc_para_markdown(doc_ativo)
            b_pub, b_sav, b_dl, b_cards, b_clr = st.columns([1.5, 1, 0.85, 1.15, 0.55])

            tem_destino = bool(destino_escolhido) or bool(destino_manual_id.strip())
            pode_publicar = bool(notion_token) and tem_destino
            if b_pub.button("📤 Criar Cópia no Notion", type="primary", use_container_width=True, disabled=not pode_publicar):
                try:
                    with st.spinner("Criando nova página cópia no Notion (Sumário, Callouts, Colunas, Tabelas)..."):
                        if destino_escolhido and destino_escolhido["modo"] == "ao_lado_original":
                            _, url_n = notion_engine.publicar_copia_alterada_notion(
                                notion_token,
                                destino_escolhido["id"],
                                doc_ativo,
                                parent_fallback_id=notion_parent,
                            )
                        else:
                            pid_dest = destino_escolhido["id"] if destino_escolhido else destino_manual_id
                            _, url_n = notion_engine.publicar_notion_doc_nova_pagina(
                                notion_token, pid_dest, doc_ativo
                            )
                        st.success(f"✅ Nova página cópia criada no Notion (original 100% preservada)! [Abrir no Notion ↗️]({url_n})")
                        st.session_state.notion_paginas_cache = []
                except Exception as e:
                    st.error(f"Erro ao publicar no Notion: {e}")

            if b_sav.button("💾 Salvar Biblioteca", use_container_width=True):
                dados["resumos_notion"].insert(0, {
                    "data": date.today().isoformat(),
                    "titulo": doc_ativo.get("titulo", "Resumo"),
                    "markdown": md_gerado,
                    "doc": doc_ativo,
                })
                salvar_dados(dados)
                st.success("Salvo na biblioteca na nuvem!")

            b_dl.download_button(
                "⬇️ .md",
                data=md_gerado.encode("utf-8"),
                file_name=f"{(doc_ativo.get('titulo') or 'resumo').replace(' ', '_')}.md",
                mime="text/markdown",
                use_container_width=True,
            )

            if b_cards.button("⚡ Gerar Cards V5", use_container_width=True):
                if not api_key:
                    st.error("Configure a Gemini API.")
                else:
                    try:
                        with st.spinner("Criando 5 cards V5 das lacunas deste resumo (Alça Fechada)..."):
                            rel_res = buscar_relacionados(md_gerado[:800], limite=12)
                            st.session_state.notion_cards_v5 = ai_engine.gerar_flashcards_ia(
                                api_key=api_key,
                                conteudo=md_gerado,
                                area="Clínica Médica",
                                subtema=doc_ativo.get("titulo", ""),
                                quantidade=5,
                                cards_existentes=rel_res,
                                modelo=modelo_ia,
                            )
                    except Exception as e:
                        st.error(f"Erro ao gerar cards: {e}")

            if b_clr.button("✖️", help="Fechar preview", use_container_width=True):
                st.session_state.notion_doc_ativo = None
                st.session_state.notion_cards_v5 = []
                st.rerun()

        # Abas do Preview: Visual Notion, Refinar com IA, Markdown, JSON
        tv_vis, tv_ref, tv_md, tv_json = st.tabs([
            "👁️ Preview Visual (Estilo Notion)",
            "✨ Pedir Ajuste à IA",
            "📋 Markdown (.md)",
            "🧩 Estrutura JSON",
        ])
        with tv_vis:
            st.markdown(notion_engine.notion_doc_para_html(doc_ativo, modo_escuro=site_escuro), unsafe_allow_html=True)
        with tv_ref:
            ajuste_ped = st.text_area(
                "O que deseja alterar neste resumo antes de enviar ao Notion?",
                placeholder="Ex: Coloque os critérios diagnósticos em tabela colorida, adicione um callout roxo de pegadinhas de ECG e compare droga A vs B lado a lado...",
                height=100,
            )
            if st.button("✨ Aplicar Ajuste com IA", type="primary"):
                if not api_key:
                    st.error("Configure a Gemini API.")
                elif ajuste_ped.strip():
                    try:
                        with st.spinner("Refinando estrutura visual do resumo..."):
                            st.session_state.notion_doc_ativo = notion_engine.refinar_notion_doc_ia(
                                api_key=api_key,
                                doc_atual=doc_ativo,
                                instrucao=ajuste_ped.strip(),
                                banca=cfg.get("prova_alvo", "USP / ENARE"),
                                modelo=modelo_ia,
                            )
                            st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao refinar: {e}")
        with tv_md:
            st.code(md_gerado, language="markdown")
        with tv_json:
            st.code(json.dumps(doc_ativo, ensure_ascii=False, indent=2), language="json")

        if st.session_state.notion_cards_v5:
            st.markdown("### ⚡ Cards V5 Gerados a partir deste Resumo")
            anki_bridge.render_anki_send_widget(
                st.session_state.notion_cards_v5, widget_id="not_v5_sender", modo_escuro=site_escuro, cor_destaque=cor_accent
            )
            anki_bridge.renderizar_preview_anki(st.session_state.notion_cards_v5, modo_escuro=modo_escuro_cards, altura=500)


# ========================
# PÁGINA 4: PRECEPTOR IA (RAG ANKI + NOTION)
# ========================
elif pagina == "💬 Preceptor IA":
    st.title("💬 Preceptor IA (Memória do seu Anki)")
    st.caption(f"Consulta até 15 cards reais dos seus **{len(acervo):,} flashcards**, conecta ao Tema Maior e cria Cards V5 na hora.")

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
        anki_bridge.render_anki_send_widget(
            st.session_state.chat_cards_v5, widget_id="chat_v5_sender", modo_escuro=site_escuro, cor_destaque=cor_accent
        )
        anki_bridge.renderizar_preview_anki(st.session_state.chat_cards_v5, modo_escuro=modo_escuro_cards, altura=500)


# ========================
# PÁGINA 5: APARÊNCIA, METAS & SISTEMA
# ========================
elif pagina == "🎨 Aparência & Sistema":
    st.title("🎨 Aparência, Personalização & Sistema")
    st.caption("Personalize cores, modo claro/escuro, fonte, metas de estudo e integrações (tudo salvo automaticamente na nuvem)")

    col_vis, col_meta = st.columns([1.35, 1], gap="large")

    with col_vis:
        with st.container(border=True):
            st.subheader("🎨 Cores & Tema do Site")

            modo_novo = st.radio(
                "Modo de Aparência do Site",
                ["Claro", "Escuro"],
                index=0 if tema_cfg.get("modo_site", "Claro") == "Claro" else 1,
                horizontal=True,
            )

            opcoes_paleta = list(styles.PALETAS_PRESET.keys()) + ["Personalizada"]
            paleta_atual = tema_cfg.get("paleta", "Azul Clínico")
            paleta_sel = st.selectbox(
                "Paleta de Cor de Destaque (botões, abas, badges e gráficos)",
                opcoes_paleta,
                index=opcoes_paleta.index(paleta_atual) if paleta_atual in opcoes_paleta else 0,
            )

            # Mostra swatches das paletas disponíveis
            swatches_html = "".join(
                f'<span class="swatch-preview"><span class="swatch-dot" style="background:{p["accent"]};"></span>{nome}</span> '
                for nome, p in styles.PALETAS_PRESET.items()
            )
            st.markdown(f"<div style='display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 12px 0;'>{swatches_html}</div>", unsafe_allow_html=True)

            cor_custom = tema_cfg.get("cor_personalizada", "#0284C7")
            if paleta_sel == "Personalizada":
                cor_custom = st.color_picker("Escolha sua cor de destaque", value=cor_custom)

            c_t1, c_t2 = st.columns(2)
            sb_esc = c_t1.toggle(
                "Barra lateral escura (no modo claro)",
                value=bool(tema_cfg.get("sidebar_escura", True)),
                disabled=(modo_novo == "Escuro"),
            )
            dens_opts = ["Compacto", "Padrão", "Confortável"]
            dens_sel = c_t2.selectbox(
                "Tamanho da Fonte & Espaçamento",
                dens_opts,
                index=dens_opts.index(tema_cfg.get("densidade", "Padrão"))
                if tema_cfg.get("densidade", "Padrão") in dens_opts
                else 1,
            )

            cb_ap1, cb_ap2 = st.columns([1.6, 1])
            if cb_ap1.button("💾 Aplicar & Salvar Aparência", type="primary", use_container_width=True):
                tema_cfg["modo_site"] = modo_novo
                tema_cfg["paleta"] = paleta_sel
                tema_cfg["cor_personalizada"] = cor_custom
                tema_cfg["sidebar_escura"] = sb_esc
                tema_cfg["densidade"] = dens_sel
                salvar_dados(dados)
                st.success("Tema salvo na nuvem!")
                st.rerun()
            if cb_ap2.button("♻️ Restaurar Padrão", use_container_width=True):
                cfg["tema"] = styles.TEMA_PADRAO.copy()
                salvar_dados(dados)
                st.rerun()

    with col_meta:
        with st.container(border=True):
            st.subheader("🎯 Meta & Prova Alvo")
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
            if st.button("💾 Salvar Metas", type="primary", use_container_width=True):
                salvar_dados(dados)
                st.success("Metas salvas na nuvem!")

        with st.container(border=True):
            st.subheader("🔐 Status das Integrações & Pool de Chaves IA")
            pool_atual = ai_engine.obter_pool_chaves_gemini(st.session_state.gemini_chaves_extras_sessao)
            st.markdown(f"- **Senha Privada (`APP_SENHA`):** {'✅ Ativa' if senha_mestra else '⚠️ Não configurada'}")
            st.markdown(
                f"- **Gemini API (Pool anti-429/503):** {'✅ ' + str(len(pool_atual)) + ' chave(s) ativa(s) em rotação automática' if pool_atual else '⚠️ Nenhuma chave configurada'}"
            )
            st.markdown(f"- **Notion API (`NOTION_TOKEN`):** {'✅ Configurada' if notion_token else '⚠️ Não configurada'}")
            st.markdown(f"- **GitHub Sync (`GITHUB_TOKEN`):** {'✅ Configurado' if anki_sync._github_headers()[0] else '⚠️ Apenas local'}")

            if st.button("🧪 Testar Modelo & Latência da IA Agora", use_container_width=True):
                with st.spinner(f"Testando `{modelo_ia}` e detectando modelos ativos na sua conta..."):
                    vivos_t = ai_engine.listar_modelos_gemini_disponiveis(api_key, forcar=True)
                    ok_t, msg_t = ai_engine.testar_conexao_ia(api_key, modelo_ia)
                    if ok_t:
                        st.success(f"✅ {msg_t}")
                    else:
                        st.error(f"❌ {msg_t}")
                    st.caption(f"Modelos Gemini ativos detectados na sua conta: `{', '.join(vivos_t[:8])}`")

            with st.expander("➕ Adicionar chaves Gemini extras nesta sessão (rotação anti-limite)"):
                extras_in = st.text_area(
                    "Cole 1 chave por linha ou separadas por vírgula:",
                    value=st.session_state.gemini_chaves_extras_sessao,
                    height=80,
                    placeholder="AIzaSy...\nAIzaSy...",
                )
                if st.button("Aplicar Chaves Extras", use_container_width=True):
                    st.session_state.gemini_chaves_extras_sessao = extras_in.strip()
                    n_k = len(ai_engine.obter_pool_chaves_gemini(extras_in.strip()))
                    st.success(f"Pool atualizado: {n_k} chave(s) Gemini ativas!")
                    st.rerun()

    with st.expander("🔑 Guia Rápido: Configurar Secrets & Múltiplas Chaves Gemini no Streamlit Cloud"):
        st.markdown(
            """
            1. No **Streamlit Cloud**, clique em **Manage app** → **⋮ → Settings → Secrets**.
            2. Cole as chaves abaixo e clique em **Save** (você pode adicionar quantas chaves Gemini extras quiser — o sistema gira automaticamente em caso de 429/503!):
            ```toml
            APP_SENHA = "ColoqueSuaSenhaForteAqui"
            GEMINI_API_KEY = "AIza...Chave1"
            GEMINI_API_KEY_2 = "AIza...Chave2"
            GEMINI_API_KEY_3 = "AIza...Chave3"
            # Ou todas juntas em GEMINI_API_KEYS = "AIza1,AIza2,AIza3"
            GITHUB_TOKEN = "ghp_..."
            NOTION_TOKEN = "ntn_..."
            NOTION_PARENT_PAGE_ID = "id-da-pagina-mae-do-notion"
            ```
            3. O site reinicia automaticamente mantendo todas as chaves 100% fora do GitHub.
            """
        )
