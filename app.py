import hmac
import json
import os
import random
import sys
import time
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

# Garante que o Streamlit Cloud NUNCA use módulos antigos em cache (sys.modules) após um git push
_LOCAL_MODS = ("styles", "srs_engine", "anki_sync", "anki_bridge", "ai_engine", "notion_engine", "study_analytics")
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
import study_analytics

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
    initial_sidebar_state="auto",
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
        "anki_connect_url": anki_sync.obter_url_anki_padrao(),
        "anki_limite_revisoes": 60,
        "anki_limite_novos": 15,
        "anki_ordem_estudo": "Menor intervalo primeiro (Priorizar frágeis)",
        "anki_limites_por_deck": {},
        "tema": styles.TEMA_PADRAO.copy(),
    },
    "srs": {},
    "historico_revisoes": {},
    "simulados": [],
    "erros": [],
    "resumos_notion": [],
    "progresso_aulas": [],
    "listas_questoes": [],
    "calendario_med": [],
    "notas_estudo": [],
    "apostilas": [],
    "anki_cloud": {
        "agenda_hoje": [],
        "agenda_data": "",
        "agenda_idx": 0,
        "respostas_pendentes": [],
        "edicoes_pendentes": [],
        "novos_pendentes": [],
    },
    "ia_perfil": {
        "ativo": True,
        "estilo_geral": "",
        "estilo_flashcards": "",
        "estilo_notion": "",
        "regras_rapidas": [],
        "historico_versoes": [],
    },
}

if "dados" not in st.session_state:
    st.session_state.dados = anki_sync.carregar_dados_nuvem(json.loads(json.dumps(DADOS_PADRAO)))
if "acervo" not in st.session_state:
    st.session_state.acervo = anki_sync.carregar_acervo_nuvem()
    st.session_state._acervo_ver = 0

dados = st.session_state.dados
cfg = dados.setdefault("config", DADOS_PADRAO["config"].copy())
cfg.setdefault("anki_connect_url", anki_sync.obter_url_anki_padrao())
cfg.setdefault("anki_limite_revisoes", 60)
cfg.setdefault("anki_limite_novos", 15)
cfg.setdefault("anki_ordem_estudo", "Menor intervalo primeiro (Priorizar frágeis)")
cfg.setdefault("anki_limites_por_deck", {})
cfg.setdefault("ia_modo_velocidade", ai_engine.MODO_IA_TURBO)
ai_engine.definir_modo_velocidade_ia(cfg.get("ia_modo_velocidade", ai_engine.MODO_IA_TURBO))
anki_url_ativa = (cfg.get("anki_connect_url") or anki_sync.obter_url_anki_padrao()).strip().rstrip("/")
tema_cfg = cfg.setdefault("tema", styles.TEMA_PADRAO.copy())
for _tk, _tv in styles.TEMA_PADRAO.items():
    tema_cfg.setdefault(_tk, _tv)
dados.setdefault("resumos_notion", [])
dados.setdefault("progresso_aulas", [])
dados.setdefault("listas_questoes", [])
dados.setdefault("calendario_med", [])
dados.setdefault("notas_estudo", [])
dados.setdefault("apostilas", [])
anki_cloud = dados.setdefault("anki_cloud", {})
anki_cloud.setdefault("agenda_hoje", [])
anki_cloud.setdefault("agenda_data", "")
anki_cloud.setdefault("agenda_idx", 0)
anki_cloud.setdefault("respostas_pendentes", [])
anki_cloud.setdefault("edicoes_pendentes", [])
anki_cloud.setdefault("novos_pendentes", [])
ia_perfil = dados.setdefault("ia_perfil", {})
ia_perfil.setdefault("ativo", True)
ia_perfil.setdefault("estilo_geral", "")
ia_perfil.setdefault("estilo_flashcards", "")
ia_perfil.setdefault("estilo_notion", "")
ia_perfil.setdefault("regras_rapidas", [])
ia_perfil.setdefault("historico_versoes", [])
ai_engine.definir_preferencias_dinamicas_ia(ia_perfil)


def _salvar_snapshot_ia_perfil(motivo: str = "Alteração manual"):
    """Salva uma versão anterior das preferências da IA antes de modificar (permite rollback em 1 clique)."""
    snap = {
        "quando": datetime.now().strftime("%d/%m %H:%M"),
        "motivo": motivo[:70],
        "estilo_geral": ia_perfil.get("estilo_geral", ""),
        "estilo_flashcards": ia_perfil.get("estilo_flashcards", ""),
        "estilo_notion": ia_perfil.get("estilo_notion", ""),
        "regras_rapidas": list(ia_perfil.get("regras_rapidas") or []),
    }
    hist = ia_perfil.setdefault("historico_versoes", [])
    hist.insert(0, snap)
    ia_perfil["historico_versoes"] = hist[:15]

# Injeta CSS personalizado (Modo Claro/Escuro + Paleta + Densidade)
tema_resolvido = styles.resolver_tema(tema_cfg)
styles.inject_custom_css(tema_cfg)
site_escuro = tema_resolvido["escuro"]
cor_accent = tema_resolvido["accent_btn_1"]

# ========================
# PROTEÇÃO POR SENHA PRIVADA COM SESSÃO PERSISTENTE NO DISPOSITIVO
# ========================
senha_mestra = _obter_segredo("APP_SENHA")
if senha_mestra:
    _auth_token = hmac.new(
        senha_mestra.encode("utf-8"),
        b"res_os_device_auth_v1",
        "sha256",
    ).hexdigest()[:32]

    # 1. Verifica se acabou de clicar em Sair/Bloquear (limpa localStorage do navegador)
    if st.session_state.pop("_do_logout_clear", False):
        st.components.v1.html(
            "<script>try{window.parent.localStorage.removeItem('res_os_auth_token');}catch(e){}</script>",
            height=0,
            width=0,
        )

    # 2. Restaura sessão via query_param ?auth=... (instantâneo no F5 / retorno ao app) e limpa a URL
    if not st.session_state.get("autenticado_estudos"):
        _q_auth = str(st.query_params.get("auth", "") or "").strip()
        if _q_auth and hmac.compare_digest(_q_auth, _auth_token):
            st.session_state["autenticado_estudos"] = True
            st.session_state["_sync_auth_ls"] = True
            st.query_params.pop("auth", None)
    elif "auth" in st.query_params:
        st.query_params.pop("auth", None)

    # 3. Se ainda não autenticado, tenta recuperar token salvo no localStorage do dispositivo
    if not st.session_state.get("autenticado_estudos"):
        st.components.v1.html(
            """<script>
            try {
                const tok = window.parent.localStorage.getItem('res_os_auth_token');
                if (tok && !window.parent.location.search.includes('auth=')) {
                    const url = new URL(window.parent.location.href);
                    url.searchParams.set('auth', tok);
                    window.parent.location.replace(url.toString());
                }
            } catch(e) {}
            </script>""",
            height=0,
            width=0,
        )
        col_l, col_m, col_r = st.columns([1, 1.4, 1])
        with col_m:
            st.markdown("<div style='height:45px'></div>", unsafe_allow_html=True)
            with st.container(border=True):
                st.markdown("## 🔒 Residência OS • Acesso Privado")
                st.caption("Ambiente exclusivo de estudos para Residência Médica.")
                with st.form("login_privado"):
                    senha_dig = st.text_input("Senha de acesso", type="password", placeholder="Digite sua senha...")
                    lembrar_disp = st.checkbox("Manter conectado neste dispositivo", value=True)
                    entrar = st.form_submit_button("🔓 Entrar", type="primary", use_container_width=True)
                    if entrar:
                        if hmac.compare_digest(senha_dig.strip(), senha_mestra):
                            st.session_state["autenticado_estudos"] = True
                            if lembrar_disp:
                                st.session_state["_sync_auth_ls"] = True
                            st.query_params.pop("auth", None)
                            st.rerun()
                        else:
                            st.error("Senha incorreta.")
        st.stop()

    # Garante que o token esteja salvo no localStorage do dispositivo quando autenticado
    if st.session_state.pop("_sync_auth_ls", False):
        st.components.v1.html(
            f"<script>try{{window.parent.localStorage.setItem('res_os_auth_token', {json.dumps(_auth_token)});}}catch(e){{}}</script>",
            height=0,
            width=0,
        )

anki_bridge.ativar_cola_print()


def _ativar_selecao_trecho_cards():
    """Habilita seleção de qualquer texto/linha com o mouse nos cards com botão flutuante para comentar."""
    st.components.v1.html(
        """<script>
        (function() {
            const win = window.parent;
            const doc = win.document;

            if (win.__resOsSelCleanup) {
                try { win.__resOsSelCleanup(); } catch (e) {}
            }

            if (!doc.getElementById('res-os-sel-style')) {
                const stEl = doc.createElement('style');
                stEl.id = 'res-os-sel-style';
                stEl.textContent = `
                    .res-selectable-card, .res-selectable-card * {
                        user-select: text !important;
                        -webkit-user-select: text !important;
                    }
                    .res-selectable-card ::selection {
                        background: rgba(250, 204, 21, 0.42);
                        color: inherit;
                    }
                    #res-os-sel-pop {
                        position: fixed;
                        z-index: 999999;
                        display: none;
                        align-items: center;
                        gap: 6px;
                        background: #0F172A;
                        color: #F8FAFC;
                        border: 1px solid rgba(56, 189, 248, 0.45);
                        border-radius: 999px;
                        padding: 5px 8px;
                        box-shadow: 0 10px 28px rgba(2, 6, 23, 0.42);
                        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                        font-size: 12px;
                    }
                    #res-os-sel-pop button {
                        border: none;
                        border-radius: 999px;
                        padding: 4px 10px;
                        font-size: 12px;
                        font-weight: 700;
                        cursor: pointer;
                        transition: transform 0.1s ease, opacity 0.15s ease;
                    }
                    #res-os-sel-pop button:hover { transform: translateY(-1px); opacity: 0.94; }
                    #res-os-sel-pop .sel-btn-main { background: #0284C7; color: #FFFFFF; }
                    #res-os-sel-pop .sel-btn-add { background: rgba(148, 163, 184, 0.22); color: #E2E8F0; }
                `;
                doc.head.appendChild(stEl);
            }

            let pop = doc.getElementById('res-os-sel-pop');
            if (!pop) {
                pop = doc.createElement('div');
                pop.id = 'res-os-sel-pop';
                pop.innerHTML = '<button type="button" class="sel-btn-main">📌 Comentar este trecho</button><button type="button" class="sel-btn-add" style="display:none;">➕ Somar</button>';
                doc.body.appendChild(pop);
            }

            const btnMain = pop.querySelector('.sel-btn-main');
            const btnAdd = pop.querySelector('.sel-btn-add');
            let pending = null;

            const hidePop = () => { pop.style.display = 'none'; };

            const findField = (cardEl, exactLabel, prefixFallback) => {
                const scope = cardEl.closest('[data-testid="stVerticalBlockBorderWrapper"]') || doc;
                const searchIn = (root) => {
                    const list = Array.from(root.querySelectorAll('input, textarea'));
                    if (exactLabel) {
                        const hit = list.find(el => el.getAttribute('aria-label') === exactLabel);
                        if (hit) return hit;
                    }
                    if (prefixFallback) {
                        const hit2 = list.find(el => (el.getAttribute('aria-label') || '').startsWith(prefixFallback));
                        if (hit2) return hit2;
                    }
                    return null;
                };
                return searchIn(scope) || searchIn(doc);
            };

            const setReactValue = (el, val) => {
                if (!el) return;
                const proto = el.tagName === 'TEXTAREA'
                    ? win.HTMLTextAreaElement.prototype
                    : win.HTMLInputElement.prototype;
                const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                const prev = el.value;
                setter.call(el, val);
                if (el._valueTracker) {
                    el._valueTracker.setValue(prev);
                }
                el.dispatchEvent(new win.Event('input', { bubbles: true }));
                el.dispatchEvent(new win.Event('change', { bubbles: true }));
            };

            const applySnippet = (appendMode) => {
                if (!pending) return;
                const { cardEl, snippet } = pending;
                const trechoEl = findField(cardEl, cardEl.getAttribute('data-trecho-label'), '🎯 Trecho');
                const commentEl = findField(cardEl, cardEl.getAttribute('data-comment-label'), '✏️');
                if (trechoEl) {
                    const cur = (trechoEl.value || '').trim();
                    const novoVal = (appendMode && cur) ? (cur + '  +  ' + snippet) : snippet;
                    setReactValue(trechoEl, novoVal);
                    trechoEl.style.transition = 'box-shadow 0.2s ease';
                    trechoEl.style.boxShadow = '0 0 0 3px rgba(2, 132, 199, 0.45)';
                    setTimeout(() => { trechoEl.style.boxShadow = ''; }, 1300);
                }
                if (commentEl) {
                    commentEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                    setTimeout(() => commentEl.focus(), 60);
                }
                try { win.getSelection().removeAllRanges(); } catch (e) {}
                hidePop();
            };

            btnMain.onmousedown = (e) => { e.preventDefault(); e.stopPropagation(); applySnippet(false); };
            btnAdd.onmousedown = (e) => { e.preventDefault(); e.stopPropagation(); applySnippet(true); };

            const checkSelection = () => {
                const sel = win.getSelection ? win.getSelection() : null;
                if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
                    hidePop();
                    return;
                }
                const txt = sel.toString().replace(/\s+/g, ' ').trim();
                if (txt.length < 2) {
                    hidePop();
                    return;
                }
                let node = sel.anchorNode;
                if (node && node.nodeType === 3) node = node.parentElement;
                const cardEl = node && node.closest ? node.closest('.res-selectable-card') : null;
                if (!cardEl) {
                    hidePop();
                    return;
                }
                const inFront = !!(node.closest && node.closest('.flashcard-front'));
                const inBack = !!(node.closest && node.closest('.flashcard-back'));
                const lado = inFront ? 'FRENTE' : (inBack ? 'VERSO' : 'CARD');
                const snippet = `[${lado}] "${txt.slice(0, 320)}"`;
                pending = { cardEl, snippet };

                const trechoEl = findField(cardEl, cardEl.getAttribute('data-trecho-label'), '🎯 Trecho');
                btnAdd.style.display = (trechoEl && (trechoEl.value || '').trim().length > 0) ? 'inline-block' : 'none';

                const range = sel.getRangeAt(0);
                const rect = range.getBoundingClientRect();
                if (!rect || (rect.width === 0 && rect.height === 0)) {
                    hidePop();
                    return;
                }
                pop.style.display = 'flex';
                const popW = pop.offsetWidth || 210;
                const left = Math.min(Math.max(12, rect.left + (rect.width - popW) / 2), win.innerWidth - popW - 12);
                const top = rect.top > 56 ? (rect.top - 44) : Math.min(win.innerHeight - 48, rect.bottom + 10);
                pop.style.left = `${Math.round(left)}px`;
                pop.style.top = `${Math.round(top)}px`;
            };

            let selTimer = null;
            const onUp = (e) => {
                if (pop.contains(e.target)) return;
                clearTimeout(selTimer);
                selTimer = setTimeout(checkSelection, 20);
            };
            const onDown = (e) => {
                if (!pop.contains(e.target)) hidePop();
            };
            const onScroll = () => hidePop();

            doc.addEventListener('mouseup', onUp);
            doc.addEventListener('touchend', onUp);
            doc.addEventListener('mousedown', onDown);
            win.addEventListener('scroll', onScroll, true);

            win.__resOsSelCleanup = () => {
                doc.removeEventListener('mouseup', onUp);
                doc.removeEventListener('touchend', onUp);
                doc.removeEventListener('mousedown', onDown);
                win.removeEventListener('scroll', onScroll, true);
            };
        })();
        </script>""",
        height=0,
        width=0,
    )


_ativar_selecao_trecho_cards()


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
    "notion_ultima_telemetria": "",
    "notion_modular_rascunhos": {},
    "cards_ultima_telemetria": "",
    "notion_token_sessao": "",
    "notion_parent_sessao": "",
    "gemini_chaves_extras_sessao": "",
    "cal_ano": 2027 if date.today().month >= 11 else date.today().year,
    "cal_mes": 1 if date.today().month >= 11 else date.today().month,
    "rev_cards_v5": [],
    "rev_copiloto_tema": None,
    "fc_copiloto_chats": {},
    "apostila_cards_v5": [],
    "anki_agenda_hoje": anki_cloud.get("agenda_hoje", []),
    "anki_agenda_idx": int(anki_cloud.get("agenda_idx", 0) or 0),
    "anki_agenda_deck_filtro": "Todos os Baralhos",
    "anki_undo_stack": [],
    "_anki_focus_card_id": None,
    "anki_respostas_pendentes": anki_cloud.get("respostas_pendentes", []),
    "anki_edicoes_pendentes": anki_cloud.get("edicoes_pendentes", []),
    "anki_novos_pendentes": anki_cloud.get("novos_pendentes", []),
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


def _render_copiloto_flashcards(
    *,
    ctx_key: str,
    conteudo: str,
    area: str,
    subtema: str,
    quantidade: int,
    target_state_key: str,
    api_key: str,
    modelo_ia: str,
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "⚡ Atômico Direto (1 Pergunta Pontual → Resposta em 3s)",
    checar_duplicatas: bool = True,
    anexos_lista: list[tuple[str, bytes]] | None = None,
    auto_iniciar: bool = False,
    label_motor: str = "",
    modo_escuro_cards: bool = True,
    telemetry_state_key: str = "",
    limpar_gap: bool = False,
) -> None:
    """
    Copiloto Interativo de Flashcards Atômicos:
    1) A IA lê o conteúdo/tema em déficit, explica o que viu e propõe uma lista numerada de cards ATÔMICOS.
    2) O aluno conversa livremente com a IA para trocar, dividir ou refinar os tópicos.
    3) Em 1 clique, a IA gera os cards atômicos combinados em streaming ao vivo.
    """
    chats = st.session_state.fc_copiloto_chats
    hist: list[dict] = chats.setdefault(ctx_key, [])

    st.caption(
        "🤝 **Copiloto de Cards Atômicos** — A IA explica o que viu de mais cobrado em prova e combina com você "
        "quais micro-cards gerar (**1 pergunta pontual por card**, zero frente gigante, zero verso enciclopédico)."
    )

    def _executar_analise(msg_usuario: str = ""):
        if not api_key:
            st.error("Configure sua Chave Gemini API na barra lateral.")
            return
        if not (conteudo or "").strip() and not anexos_lista:
            st.warning("Cole um texto, resumo ou anexe um print/PDF para a IA analisar.")
            return
        try:
            rel = (
                buscar_relacionados(f"{subtema} {(conteudo or '')[:500]}".strip(), limite=10)
                if checar_duplicatas
                else []
            )
            hist_anterior = list(hist)
            if msg_usuario.strip():
                hist.append({"role": "user", "content": msg_usuario.strip()})
                with st.chat_message("user"):
                    st.markdown(msg_usuario.strip())
            with st.chat_message("assistant"):
                resp_txt = st.write_stream(
                    ai_engine.conversar_planejamento_flashcards_stream_ia(
                        api_key=api_key,
                        conteudo=conteudo,
                        area=area,
                        subtema=subtema,
                        quantidade=int(quantidade),
                        cards_existentes=rel,
                        historico=hist_anterior,
                        mensagem_usuario=msg_usuario.strip(),
                        anexos=anexos_lista,
                        modelo=modelo_ia,
                    )
                )
            hist.append({"role": "assistant", "content": str(resp_txt or "").strip()})
            st.rerun()
        except Exception as exc:
            st.error(f"Erro no Copiloto IA: {exc}")

    def _executar_geracao(usar_plano_chat: bool):
        if not api_key:
            st.error("Configure sua Chave Gemini API na barra lateral.")
            return
        if not (conteudo or "").strip() and not anexos_lista:
            st.warning("Cole um texto, resumo ou anexe um print/PDF.")
            return
        try:
            t_ini = time.perf_counter()
            rel = (
                buscar_relacionados(f"{subtema} {(conteudo or '')[:500]}".strip(), limite=10)
                if checar_duplicatas
                else []
            )
            if rel:
                st.toast(f"Alça Fechada: {len(rel)} cards do seu Anki lidos para evitar repetição!", icon="🔍")

            plano_comb = ""
            if usar_plano_chat and hist:
                ult_ia = next((m["content"] for m in reversed(hist) if m.get("role") == "assistant"), "")
                pedidos_u = [m["content"] for m in hist if m.get("role") == "user"][-3:]
                plano_comb = ult_ia
                if pedidos_u:
                    plano_comb += "\n\nPREFERÊNCIAS EXPLÍCITAS DO ALUNO NA CONVERSA:\n" + "\n".join(
                        f"- {p}" for p in pedidos_u
                    )

            st.session_state[target_state_key] = []
            if limpar_gap:
                st.session_state.gap_resultado = ""
            if telemetry_state_key:
                st.session_state[telemetry_state_key] = ""

            status_slot = st.empty()
            live_slot = st.empty()
            status_slot.markdown(
                f'<div class="live-stream-bar">'
                f'<span><span class="live-dot"></span>Gerando {int(quantidade)} cards atômicos V6 ao vivo...</span>'
                f'<span>{label_motor}</span></div>',
                unsafe_allow_html=True,
            )

            gerados_seq: list[dict] = []
            for cards_parciais, concluido in ai_engine.gerar_flashcards_stream_ia(
                api_key=api_key,
                conteudo=conteudo,
                area=area,
                subtema=subtema,
                quantidade=int(quantidade),
                foco_frente=foco_frente,
                profundidade=profundidade,
                cards_existentes=rel,
                anexos=anexos_lista,
                modelo=modelo_ia,
                plano_combinado=plano_comb,
            ):
                gerados_seq = cards_parciais
                st.session_state[target_state_key] = list(gerados_seq)
                dt_agora = time.perf_counter() - t_ini
                mod_u, _ = ai_engine.obter_info_ultima_chamada()
                if not concluido and gerados_seq:
                    status_slot.markdown(
                        f'<div class="live-stream-bar">'
                        f'<span><span class="live-dot"></span>⚡ {len(gerados_seq)} de {int(quantidade)} card(s) atômicos prontos ao vivo...</span>'
                        f'<span>{dt_agora:.1f}s • {mod_u or label_motor}</span></div>',
                        unsafe_allow_html=True,
                    )
                    with live_slot.container():
                        anki_bridge.renderizar_preview_anki(
                            gerados_seq,
                            modo_escuro=modo_escuro_cards,
                            altura=min(560, 240 + len(gerados_seq) * 140),
                        )

            status_slot.empty()
            live_slot.empty()
            met = ai_engine.obter_metricas_ultima_chamada()
            dt_tot = time.perf_counter() - t_ini
            if telemetry_state_key:
                st.session_state[telemetry_state_key] = (
                    f"⚡ <b>{len(gerados_seq)} cards atômicos V6</b> em <b>{dt_tot:.1f}s</b> "
                    f"(1º token em {met['ttft_s']:.1f}s) • <b>{met['modelo']}</b> • Chave #{met['chave_idx']}"
                )
            if gerados_seq:
                st.success(f"✅ {len(gerados_seq)} card(s) atômicos prontos em {dt_tot:.1f}s!")
            else:
                st.warning("⚠️ Nenhum card pôde ser extraído desta resposta. Tente novamente.")
        except Exception as exc:
            st.error(f"Erro ao gerar cards: {exc}")

    if not hist:
        if auto_iniciar:
            _executar_analise("")
            return
        cb_p, cb_d = st.columns([1.45, 1])
        btn_plan = cb_p.button(
            "💬 Conversar & Planejar Cards com a IA (Recomendado)",
            type="primary",
            use_container_width=True,
            key=f"cop_init_{ctx_key}",
        )
        btn_fast = cb_d.button(
            f"⚡ Gerar {int(quantidade)} Atômicos Direto",
            use_container_width=True,
            key=f"cop_fast_{ctx_key}",
        )
        if btn_plan:
            _executar_analise("")
        elif btn_fast:
            _executar_geracao(usar_plano_chat=False)
    else:
        with st.container(border=True):
            for msg in hist:
                with st.chat_message("assistant" if msg.get("role") == "assistant" else "user"):
                    st.markdown(msg.get("content", ""))

        with st.form(key=f"cop_form_{ctx_key}", clear_on_submit=True):
            fc_in, fc_send = st.columns([4, 1.15])
            msg_u = fc_in.text_input(
                "Converse com a IA:",
                placeholder="Ex: Troca o 2 por dose pediátrica, quebra o 4 em dois cards menores, foca mais em pegadinha...",
                label_visibility="collapsed",
            )
            enviou = fc_send.form_submit_button("💬 Enviar", use_container_width=True)

        if enviou and msg_u.strip():
            _executar_analise(msg_u.strip())

        ca_g, ca_r, ca_c = st.columns([1.7, 0.9, 0.8])
        if ca_g.button(
            "⚡ Gerar Cards Atômicos Combinados",
            type="primary",
            use_container_width=True,
            key=f"cop_gen_{ctx_key}",
        ):
            _executar_geracao(usar_plano_chat=True)
        if ca_r.button("🔄 Reanalisar", use_container_width=True, key=f"cop_re_{ctx_key}"):
            chats[ctx_key] = []
            _executar_analise("")
        if ca_c.button("🧹 Limpar Chat", use_container_width=True, key=f"cop_clr_{ctx_key}"):
            chats[ctx_key] = []
            st.rerun()


def _render_painel_cards_gerados(
    *,
    state_key: str,
    widget_id: str,
    titulo: str = "🃏 Cards V6 Prontos",
    api_key: str,
    modelo_ia: str,
    modo_escuro_cards: bool,
    site_escuro: bool,
    cor_accent: str,
    limpar_gap: bool = False,
) -> None:
    """
    Painel unificado de cards gerados com revisão e apontamento individual para a IA
    (mesmo padrão cirúrgico da aba Cards de Hoje) + memorização opcional nas preferências.
    """
    cards: list[dict] = st.session_state.get(state_key) or []
    if not cards:
        return

    c_h1, c_h2, c_h3, c_h4 = st.columns([1.8, 1.0, 1.0, 0.65])
    c_h1.subheader(f"{titulo} ({len(cards)})")
    if c_h2.button("💾 Salvar no Acervo", key=f"sav_ac_{widget_id}", use_container_width=True):
        atualizar_acervo(list(cards) + st.session_state.acervo)
        st.success("Salvo no acervo e sincronizado com o GitHub!")
    if c_h3.button(
        "📱 Enfileirar p/ Anki (PC)",
        key=f"q_all_{widget_id}",
        use_container_width=True,
        help="Ideal no celular: salva os cards na fila da nuvem para enviar ao Anki em 1 clique no PC",
    ):
        anki_cloud["novos_pendentes"].extend(cards)
        st.session_state.anki_novos_pendentes = anki_cloud["novos_pendentes"]
        salvar_dados(dados)
        st.success(f"☁️ {len(cards)} card(s) salvos na Fila Mobile → Anki!")
    if c_h4.button("🧹 Limpar", key=f"clr_all_{widget_id}", use_container_width=True):
        st.session_state[state_key] = []
        if limpar_gap:
            st.session_state.gap_resultado = ""
        st.rerun()

    anki_bridge.render_anki_send_widget(
        cards,
        widget_id=widget_id,
        modo_escuro=site_escuro,
        cor_destaque=cor_accent,
        anki_url=anki_url_ativa,
    )

    tab_ind, tab_prev, tab_copy = st.tabs([
        "🎯 Revisar & Apontar por Card",
        "👁️ Preview Compacto (AnkiDroid)",
        "📋 Copiar (Frente | Verso)",
    ])

    classe_box = "flashcard-box-dark" if modo_escuro_cards else "flashcard-box"

    with tab_ind:
        st.caption(
            "💡 **Dica:** arraste o mouse sobre qualquer linha/trecho do card e clique em **📌 Comentar este trecho** para apontar o erro exato à IA (ela altera só aquela parte e mantém o resto intacto)."
        )
        for i, c in enumerate(cards):
            tags_c = srs_engine.normalizar_tags(c.get("tags", []))
            tags_lbl = " • ".join(f"`#{t}`" for t in tags_c[:5]) if tags_c else "`Geral`"
            lbl_trecho = f"🎯 Trecho selecionado no Card #{i + 1}"
            lbl_coment = f"✏️ Apontar ajuste à IA no Card #{i + 1}"
            with st.container(border=True):
                st.markdown(f"**Card #{i + 1} de {len(cards)}** — {tags_lbl}")
                f_html = srs_engine.renderizar_conteudo_card_html(c.get("frente", ""), revelar=True)
                v_html = srs_engine.renderizar_conteudo_card_html(c.get("verso", ""), revelar=True)
                st.markdown(
                    f'<div class="{classe_box} res-selectable-card" data-trecho-label="{lbl_trecho}" data-comment-label="{lbl_coment}">'
                    f'<div class="flashcard-badge">✨ CARD #{i + 1} • selecione qualquer texto com o mouse</div>'
                    f'<div class="flashcard-front">{f_html}</div>'
                    f'<div class="flashcard-back">{v_html}</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )

                with st.form(key=f"form_ref_{widget_id}_{i}", clear_on_submit=True):
                    trecho_card = st.text_input(
                        lbl_trecho,
                        placeholder="Selecione qualquer frase/linha no card acima com o mouse e clique em '📌 Comentar este trecho' (opcional)",
                    )
                    inst_card = st.text_input(
                        lbl_coment,
                        placeholder="Ex: Corrija a dose aqui, deixe mais claro, adicione as faixas etárias...",
                    )
                    mem_pref = st.checkbox(
                        "💾 Memorizar este ajuste nas minhas Preferências Permanentes da IA",
                        value=False,
                        help="Salva esta regra para futuros cards (com histórico p/ desfazer em Aparência & Sistema).",
                    )
                    sub_ref = st.form_submit_button(
                        f"✨ Refinar Card #{i + 1} com IA",
                        type="primary",
                        use_container_width=True,
                    )

                if sub_ref:
                    if not api_key:
                        st.warning("Configure a Chave Gemini API na barra lateral.")
                    elif not inst_card.strip():
                        st.warning("Digite o apontamento que deseja fazer neste card.")
                    else:
                        try:
                            if mem_pref:
                                _salvar_snapshot_ia_perfil(f"Regra rápida: {inst_card.strip()[:40]}")
                                if inst_card.strip() not in ia_perfil["regras_rapidas"]:
                                    ia_perfil["regras_rapidas"].append(inst_card.strip())
                                ia_perfil["ativo"] = True
                                ai_engine.definir_preferencias_dinamicas_ia(ia_perfil)
                                salvar_dados(dados)
                            with st.spinner(f"Aplicando seu apontamento no Card #{i + 1}..."):
                                nf, nv = ai_engine.refinar_card_individual_ia(
                                    api_key,
                                    c.get("frente", ""),
                                    c.get("verso", ""),
                                    inst_card.strip(),
                                    modelo=modelo_ia,
                                    trecho_alvo=trecho_card.strip(),
                                )
                                st.session_state[state_key][i]["frente"] = nf
                                st.session_state[state_key][i]["verso"] = nv
                            st.toast(f"✅ Card #{i + 1} refinado!", icon="✨")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Erro ao refinar Card #{i + 1}: {e}")

                ac1, ac2 = st.columns([1.4, 0.8])
                if ac1.button(f"📱 Enfileirar só o Card #{i + 1}", key=f"q_one_{widget_id}_{i}", use_container_width=True):
                    anki_cloud["novos_pendentes"].append(dict(c))
                    st.session_state.anki_novos_pendentes = anki_cloud["novos_pendentes"]
                    salvar_dados(dados)
                    st.toast(f"☁️ Card #{i + 1} salvo na Fila Mobile → Anki!", icon="📱")
                if ac2.button(f"🗑️ Remover", key=f"rm_one_{widget_id}_{i}", use_container_width=True):
                    st.session_state[state_key].pop(i)
                    st.rerun()

                with st.expander(f"🛠️ Editar HTML & Tags manualmente (Card #{i + 1})", expanded=False):
                    with st.form(key=f"form_man_{widget_id}_{i}"):
                        ed_f = st.text_area("Frente (HTML)", value=c.get("frente", ""), height=85)
                        ed_v = st.text_area("Verso (HTML)", value=c.get("verso", ""), height=130)
                        ed_t = st.text_input("Tags (separadas por espaço)", value=" ".join(tags_c))
                        if st.form_submit_button("💾 Aplicar edição manual", use_container_width=True):
                            st.session_state[state_key][i]["frente"] = ed_f
                            st.session_state[state_key][i]["verso"] = ed_v
                            st.session_state[state_key][i]["tags"] = srs_engine.normalizar_tags(ed_t)
                            st.rerun()

    with tab_prev:
        anki_bridge.renderizar_preview_anki(
            cards,
            modo_escuro=modo_escuro_cards,
            altura=min(620, 260 + len(cards) * 140),
        )

    with tab_copy:
        linhas_txt = [
            f"{srs_engine.limpar_html_card(c['frente'])} | {srs_engine.limpar_html_card(c['verso'])}"
            for c in cards
        ]
        st.code("\n".join(linhas_txt), language="html")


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
# SIDEBAR (LIMPA, RÁPIDA E FOCADA)
# ========================
with st.sidebar:
    st.markdown("## 🧠 Residência OS")
    st.caption("Notion Studio V2 • Anki V6 • Gemini 4")

    anki_bridge.render_anki_sidebar_status(anki_url=anki_url_ativa)
    _pend_cloud_tot = (
        len(anki_cloud.get("respostas_pendentes", []))
        + len(anki_cloud.get("edicoes_pendentes", []))
        + len(anki_cloud.get("novos_pendentes", []))
    )
    if _pend_cloud_tot > 0:
        st.caption(f"☁️ **{_pend_cloud_tot}** item(ns) na Fila Mobile → Anki")

    st.markdown("---")
    pagina = st.radio(
        "Navegação",
        [
            "📓 Notion Studio",
            "🃏 Central Anki",
            "📊 Dashboard & Revisões",
            "💬 Preceptor IA",
            "📈 Progresso MEDCURSO & MED",
            "📚 Apostilas & Notas",
            "🎨 Aparência & Sistema",
        ],
        label_visibility="collapsed",
    )

    st.markdown("---")
    st.markdown("### ⚡ Motor IA")

    api_key_srv = _obter_segredo("GEMINI_API_KEY")
    pool_srv = ai_engine.obter_pool_chaves_gemini(st.session_state.gemini_chaves_extras_sessao)
    if pool_srv:
        if len(pool_srv) > 1:
            st.caption(f"✅ Gemini API ({len(pool_srv)} chaves em rotação)")
        else:
            st.caption("✅ Gemini API ativa via servidor")
        api_key = pool_srv[0]
    else:
        api_key_manual = st.text_input("Chave(s) Gemini API", value="", type="password", help="Você pode colar 1 ou várias chaves separadas por vírgula.")
        pool_man = ai_engine.obter_pool_chaves_gemini(api_key_manual)
        api_key = pool_man[0] if pool_man else api_key_manual.strip()
        if api_key_manual.strip():
            st.session_state.gemini_chaves_extras_sessao = api_key_manual.strip()

    modos_ia_keys = list(ai_engine.PERFIS_VELOCIDADE_IA.keys())
    modo_vel_atual = cfg.get("ia_modo_velocidade", ai_engine.MODO_IA_TURBO)
    if modo_vel_atual not in modos_ia_keys:
        modo_vel_atual = ai_engine.MODO_IA_TURBO
    modo_vel_sel = st.selectbox(
        "Velocidade × Qualidade",
        modos_ia_keys,
        index=modos_ia_keys.index(modo_vel_atual),
        format_func=lambda k: ai_engine.PERFIS_VELOCIDADE_IA[k]["label"],
        help="Turbo Elite usa Gemini 4 Hydrogen em modo ágil (LOW): 2.5x mais rápido e muito mais inteligente que o antigo Flash!",
    )
    if modo_vel_sel != modo_vel_atual:
        cfg["ia_modo_velocidade"] = modo_vel_sel
        ai_engine.definir_modo_velocidade_ia(modo_vel_sel)
        salvar_dados(dados)
    else:
        ai_engine.definir_modo_velocidade_ia(modo_vel_sel)

    modelos_vivos = ai_engine.listar_modelos_gemini_disponiveis(api_key) if api_key else list(ai_engine.MODELOS_DISPONIVEIS)
    modelos_opts = ["Automático (Hydrogen → 3.8 Flash)"] + list(dict.fromkeys(ai_engine.MODELOS_DISPONIVEIS + modelos_vivos))[:8]
    modelo_ia_sel = st.selectbox(
        "Modelo IA",
        modelos_opts,
        index=0,
        help="Automático (recomendado): prioriza Gemini 4 Hydrogen com fallback instantâneo para Gemini 3.8 Flash.",
    )
    modelo_ia = "" if modelo_ia_sel.startswith("Automático") else modelo_ia_sel

    _label_motor_ativo = (
        modelo_ia if modelo_ia else ("gemini-3.5-flash-lite" if modo_vel_sel == ai_engine.MODO_IA_INSTANTANEO else "gemini-4-hydrogen")
    )
    _label_modo_curto = ai_engine.PERFIS_VELOCIDADE_IA[modo_vel_sel]["label"]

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
            st.session_state["_do_logout_clear"] = True
            st.query_params.pop("auth", None)
            st.rerun()


# ========================
# PÁGINA 1: DASHBOARD & REVISÕES ESTRATÉGICAS (REFORMULADA)
# ========================
if pagina == "📊 Dashboard & Revisões":
    st.title("📊 Dashboard & Revisões Estratégicas")
    st.caption(
        f"Rumo à **{cfg.get('prova_alvo', 'Residência')}** • Visão unificada: **MEDCURSO 2026** (consolidado) + **MED 2027** + Revisões Espaçadas por Desempenho"
    )

    hoje_str = date.today().isoformat()
    revisados_hoje = dados["historico_revisoes"].get(hoje_str, 0)
    meta_hoje = max(1, int(cfg.get("meta_diaria_cards", 40)))
    try:
        dias_prova = (date.fromisoformat(cfg.get("data_prova", "2027-11-15")) - date.today()).days
    except Exception:
        dias_prova = 0

    est = study_analytics.calcular_estatisticas_progresso(dados)
    mc = est["medcurso"]
    md = est["med"]
    simulados = dados.get("simulados", [])

    # 5 KPIs Executivos
    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Contagem Regressiva</div><div class="kpi-value">{max(0, dias_prova)}d</div><div class="kpi-sub">{cfg.get("prova_alvo", "")}</div></div>',
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">MEDCURSO 2026</div><div class="kpi-value">{mc["pct_progresso"]}%</div><div class="kpi-sub">{mc["concluidas"]}/{mc["total"]} aulas • {mc["pct_acerto"]}% acerto</div></div>',
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">MED 2027 (Novo Ciclo)</div><div class="kpi-value">{md["pct_progresso"]}%</div><div class="kpi-sub">{md["concluidas"]}/{md["total"]} aulas • {len(dados.get("calendario_med", []))} no calendário</div></div>',
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Desempenho Geral</div><div class="kpi-value">{est["pct_acerto_geral"]}%</div><div class="kpi-sub">{est["total_questoes_geral"]:,} questões • {len(simulados)} simulados</div></div>',
            unsafe_allow_html=True,
        )
    with c5:
        st.markdown(
            f'<div class="kpi-card"><div class="kpi-label">Revisões Prioritárias</div><div class="kpi-value">{est["urgentes_count"]}</div><div class="kpi-sub">Cards hoje: {revisados_hoje}/{meta_hoje} • {len(dados.get("apostilas", []))} apostilas</div></div>',
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)
    st.progress(min(1.0, revisados_hoje / meta_hoje), text=f"Meta Diária de Flashcards: {revisados_hoje} de {meta_hoje} cards revisados hoje")

    st.markdown("---")
    tab_rev, tab_listas, tab_erros, tab_caso = st.tabs([
        "🎯 Revisões Estratégicas & Estatísticas",
        "📋 Listas de Questões & Simulados",
        "❌ Caderno de Erros → Card V5",
        "🩺 Casos Clínicos do Baralho (IA)",
    ])

    # ---- TAB 1: REVISÕES ESTRATÉGICAS & RADAR DE DESEMPENHO ----
    with tab_rev:
        col_stat, col_fila = st.columns([1.15, 1.35], gap="large")

        with col_stat:
            with st.container(border=True):
                st.subheader("📊 Desempenho por Grande Área")
                df_areas = pd.DataFrame(est["resumo_areas"])
                if df_areas["Tem Questões"].any():
                    st.bar_chart(df_areas.set_index("Área")["% Acerto"], height=230)
                else:
                    st.info(
                        "Registre seus acertos do **MEDCURSO 2026** (em *📈 Progresso MEDCURSO & MED*) ou suas **Listas de Questões** na aba ao lado para gerar o gráfico de desempenho real por Grande Área!"
                    )
                st.dataframe(
                    df_areas[["Área", "Aulas Concluídas", "Questões", "% Acerto", "Dificuldade Média", "Erros no Caderno"]],
                    use_container_width=True,
                    hide_index=True,
                )

        with col_fila:
            with st.container(border=True):
                st.subheader("🔥 Fila Inteligente de Revisão Espaçada")
                st.caption(
                    "Priorização automática combinando **menor % de acerto + maior dificuldade + erros no caderno + dias desde a última revisão** (intervalos de 7d / 14d / 21d / 35d)."
                )
                revs = est["revisoes"]
                if not revs:
                    st.info(
                        "Nenhuma aula ou lista registrada ainda. Vá em **📈 Progresso MEDCURSO & MED** para carregar o cronograma oficial (1 clique!) e registrar suas dificuldades e acertos."
                    )
                else:
                    filtro_faixa = st.radio(
                        "Filtrar prioridade",
                        ["Todas", "🔴 Prioritária", "🟡 Reforço", "🟢 Em dia"],
                        horizontal=True,
                        label_visibility="collapsed",
                    )
                    revs_filt = [r for r in revs if filtro_faixa == "Todas" or r["faixa"] == filtro_faixa]
                    st.caption(f"Mostrando top {min(10, len(revs_filt))} de {len(revs_filt)} temas")
                    for i_rv, rv in enumerate(revs_filt[:10]):
                        with st.container(border=True):
                            rc_txt, rc_act = st.columns([2.4, 1.2])
                            pct_lbl = f"{rv['pct_acerto']}% ({rv['acertos']}/{rv['questoes']})" if rv["pct_acerto"] is not None else "Sem questões"
                            atraso_lbl = f"atrasada {rv['atraso_dias']}d" if rv["atraso_dias"] > 0 else f"próxima: {rv['proxima_revisao']}"
                            rc_txt.markdown(f"**{rv['faixa']} • {rv['tema']}**")
                            rc_txt.caption(
                                f"{rv['area']} ({rv['ciclo']}) • Acerto: **{pct_lbl}** • Dif.: {'★' * rv['dificuldade']} • {atraso_lbl}"
                            )
                            if rv["idx_progresso"] is not None:
                                if rc_act.button("✅ Revisado Hoje", key=f"rev_ok_{rv['id']}_{i_rv}", type="primary", use_container_width=True):
                                    dados["progresso_aulas"][rv["idx_progresso"]]["ultima_revisao"] = hoje_str
                                    salvar_dados(dados)
                                    st.success(f"Revisão de '{rv['tema']}' registrada! Próxima data recalculada.")
                                    st.rerun()
                            if rc_act.button("💬 Cards Atômicos", key=f"rev_v5_{rv['id']}_{i_rv}", use_container_width=True):
                                st.session_state.rev_copiloto_tema = {
                                    "id": str(rv["id"]),
                                    "tema": rv["tema"],
                                    "area": rv["area"],
                                    "pct_lbl": pct_lbl,
                                    "dificuldade": rv["dificuldade"],
                                    "conteudo": (
                                        f"Tema em déficit de revisão ({rv['area']}): {rv['tema']} "
                                        f"(acerto atual: {pct_lbl}, dificuldade {rv['dificuldade']}/5). "
                                        f"Foque em micro-tópicos pontuais, critérios objetivos, doses/condutas e pegadinhas clássicas de prova."
                                    ),
                                }
                                st.rerun()

        if st.session_state.rev_copiloto_tema:
            rev_cop = st.session_state.rev_copiloto_tema
            with st.container(border=True):
                rc_h1, rc_h2, rc_h3 = st.columns([2.2, 0.8, 0.5])
                rc_h1.markdown(f"### 💬 Copiloto de Cards Atômicos — **{rev_cop['tema']}**")
                qtd_rev_c = rc_h2.number_input("Qtd. Cards", min_value=2, max_value=10, value=4, key="rev_cop_qtd")
                if rc_h3.button("✖️", key="rev_cop_close", help="Fechar Copiloto", use_container_width=True):
                    st.session_state.rev_copiloto_tema = None
                    st.rerun()
                _render_copiloto_flashcards(
                    ctx_key=f"rev_{rev_cop['id']}",
                    conteudo=rev_cop["conteudo"],
                    area=rev_cop["area"],
                    subtema=rev_cop["tema"],
                    quantidade=int(qtd_rev_c),
                    target_state_key="rev_cards_v5",
                    api_key=api_key,
                    modelo_ia=modelo_ia,
                    label_motor=_label_motor_ativo,
                    modo_escuro_cards=modo_escuro_cards,
                )

        if st.session_state.rev_cards_v5:
            _render_painel_cards_gerados(
                state_key="rev_cards_v5",
                widget_id="rev_v5_sender",
                titulo="⚡ Cards Atômicos da Revisão Prioritária",
                api_key=api_key,
                modelo_ia=modelo_ia,
                modo_escuro_cards=modo_escuro_cards,
                site_escuro=site_escuro,
                cor_accent=cor_accent,
            )

    # ---- TAB 2: LISTAS DE QUESTÕES & SIMULADOS ----
    with tab_listas:
        col_lform, col_sform = st.columns(2, gap="large")
        with col_lform:
            with st.container(border=True):
                st.subheader("📝 Registrar Lista de Questões")
                st.caption("Envie listas retrospectivas do MEDCURSO ou atuais do MED — alimenta automaticamente o Radar de Revisões!")
                lc1, lc2 = st.columns(2)
                ciclo_lst = lc1.selectbox("Ciclo", ["MEDCURSO 2026", "MED 2027", "Avulso / Revisão"], key="lst_ciclo")
                area_lst = lc2.selectbox("Grande Área", GRANDES_AREAS, key="lst_area")
                tema_lst = st.text_input("Tema / Lista", placeholder="Ex: Síndromes Coronarianas (Lista 30q)", key="lst_tema")
                lc3, lc4, lc5, lc6 = st.columns(4)
                dt_lst = lc3.date_input("Data", value=date.today(), key="lst_dt")
                tot_lst = lc4.number_input("Questões", min_value=1, max_value=300, value=20, key="lst_tot")
                ac_lst = lc5.number_input("Acertos", min_value=0, max_value=300, value=14, key="lst_ac")
                dif_lst = lc6.slider("Dif. (1–5)", 1, 5, 3, key="lst_dif")
                err_lst = st.text_input("Principais dificuldades / o que errei (opcional)", placeholder="Ex: Confundi indicação de trombolítico x angioplastia...", key="lst_err")
                if st.button("💾 Salvar Lista de Questões", type="primary", use_container_width=True):
                    if tema_lst.strip():
                        ac_valid = min(int(ac_lst), int(tot_lst))
                        dados["listas_questoes"].insert(0, {
                            "data": dt_lst.isoformat(),
                            "ciclo": ciclo_lst,
                            "area": area_lst,
                            "tema": tema_lst.strip(),
                            "total": int(tot_lst),
                            "acertos": ac_valid,
                            "pct": round(ac_valid / int(tot_lst) * 100, 1),
                            "dificuldade": int(dif_lst),
                            "pontos_erro": err_lst.strip(),
                        })
                        salvar_dados(dados)
                        st.success("Lista salva e contabilizada nas estatísticas!")
                        st.rerun()

        with col_sform:
            with st.container(border=True):
                st.subheader("🎯 Registrar Simulado / Prova na Íntegra")
                inst = st.text_input("Instituição / Simulado", placeholder="Ex: USP-SP 2026 / Simulado Medgrupo 04")
                sc1, sc2 = st.columns(2)
                area_sim = sc1.selectbox("Área Principal", ["Geral (Todas)"] + GRANDES_AREAS)
                dt_sim = sc2.date_input("Data da Prova", value=date.today(), key="sim_dt")
                col_a, col_t = st.columns(2)
                acertos = col_a.number_input("Acertos", min_value=0, max_value=200, value=70)
                total = col_t.number_input("Total de Questões", min_value=1, max_value=200, value=100)
                if st.button("💾 Salvar Simulado", type="primary", use_container_width=True):
                    if inst.strip():
                        ac_s = min(int(acertos), int(total))
                        dados["simulados"].append({
                            "data": dt_sim.isoformat(),
                            "instituicao": inst.strip(),
                            "area": area_sim,
                            "acertos": ac_s,
                            "total": int(total),
                            "pct": round(ac_s / int(total) * 100, 1),
                        })
                        salvar_dados(dados)
                        st.success("Simulado salvo!")
                        st.rerun()

        st.markdown("---")
        ch_l, ch_s = st.columns(2, gap="large")
        with ch_l:
            with st.container(border=True):
                st.subheader(f"📚 Histórico de Listas ({len(dados['listas_questoes'])})")
                if dados["listas_questoes"]:
                    df_l = pd.DataFrame(dados["listas_questoes"])
                    st.dataframe(
                        df_l[["data", "ciclo", "area", "tema", "acertos", "total", "pct", "dificuldade"]],
                        use_container_width=True,
                        hide_index=True,
                    )
                else:
                    st.info("Nenhuma lista registrada ainda.")
        with ch_s:
            with st.container(border=True):
                st.subheader(f"📈 Evolução nos Simulados ({len(simulados)})")
                if simulados:
                    df_sim = pd.DataFrame(simulados)
                    st.line_chart(df_sim.set_index("instituicao")["pct"], height=220)
                    st.dataframe(df_sim[["data", "instituicao", "area", "acertos", "total", "pct"]], use_container_width=True, hide_index=True)
                else:
                    st.info("Nenhum simulado registrado ainda.")

    # ---- TAB 3: CADERNO DE ERROS ----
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
            _render_painel_cards_gerados(
                state_key="erro_card_v5",
                widget_id="err_v5_sender",
                titulo="✨ Card V6 Gerado a partir do Erro",
                api_key=api_key,
                modelo_ia=modelo_ia,
                modo_escuro_cards=modo_escuro_cards,
                site_escuro=site_escuro,
                cor_accent=cor_accent,
            )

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
                                with st.spinner("Montando card V5 estratégico com Visão Macro..."):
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

    # ---- TAB 4: CASOS CLÍNICOS DO BARALHO ----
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
                _render_painel_cards_gerados(
                    state_key="questao_cards_v5",
                    widget_id="caso_v5_sender",
                    titulo="⚡ Card V6 da Questão",
                    api_key=api_key,
                    modelo_ia=modelo_ia,
                    modo_escuro_cards=modo_escuro_cards,
                    site_escuro=site_escuro,
                    cor_accent=cor_accent,
                )


# ========================
# PÁGINA 2: PROGRESSO MEDCURSO 2026 & MED 2027 + CALENDÁRIO
# ========================
elif pagina == "📈 Progresso MEDCURSO & MED":
    st.title("📈 Calendário MED, Progresso & Semana a Semana")
    st.caption("Planeje sua rotina no **Calendário MED**, acompanhe o **MED 2027 semana a semana** e mantenha seu histórico retrospectivo do **MEDCURSO 2026**.")

    study_analytics.garantir_campos_semanais(dados["progresso_aulas"])
    est_p = study_analytics.calcular_estatisticas_progresso(dados)

    def _render_aba_ciclo(nome_ciclo: str, key_pref: str, descricao: str):
        itens_ciclo = [p for p in dados["progresso_aulas"] if p.get("ciclo") == nome_ciclo]
        res_c = est_p["medcurso"] if "MEDCURSO" in nome_ciclo else est_p["med"]

        # Calcula semanas totais e semanas fechadas
        semanas_map: dict[int, list[dict]] = {}
        for it in itens_ciclo:
            s_num = int(it.get("semana") or 1)
            semanas_map.setdefault(s_num, []).append(it)
        semanas_ord = sorted(semanas_map.keys())
        tot_sems = len(semanas_ord)
        sems_conc = sum(1 for s in semanas_ord if all(a.get("status") == "Concluída" for a in semanas_map[s]))

        st.markdown(f"#### {descricao}")

        # 1. Faixa minimalista horizontal (substitui st.metric empilhado!)
        st.markdown(
            study_analytics.renderizar_resumo_ciclo_minimalista_html(
                res_c,
                total_semanas=tot_sems,
                semanas_concluidas=sems_conc,
                modo_escuro=site_escuro,
                cor_accent=cor_accent,
            ),
            unsafe_allow_html=True,
        )

        # 2. Ações rápidas de cronograma
        ac_a, ac_b = st.columns([1.4, 1.6])
        if ac_a.button(
            f"📥 Carregar Cronograma Oficial Base ({nome_ciclo})",
            key=f"tpl_{key_pref}",
            type="primary" if not itens_ciclo else "secondary",
            use_container_width=True,
        ):
            existentes_temas = {p["tema"].lower() for p in itens_ciclo}
            novos_tpl = [x for x in study_analytics.gerar_itens_template_ciclo(nome_ciclo) if x["tema"].lower() not in existentes_temas]
            dados["progresso_aulas"].extend(novos_tpl)
            salvar_dados(dados)
            st.success(f"{len(novos_tpl)} aulas organizadas por semana carregadas para {nome_ciclo}!")
            st.rerun()

        if "MED 2027" in nome_ciclo and itens_ciclo:
            if ac_b.button("📅 Enviar Aulas com Data para o Calendário MED", key=f"push_cal_{key_pref}", use_container_width=True):
                exist_cal = {(e.get("data"), e.get("titulo")) for e in dados["calendario_med"]}
                add_c = 0
                for it in itens_ciclo:
                    dt_it = (it.get("data_estudo") or "").strip()[:10]
                    if dt_it and (dt_it, it["tema"]) not in exist_cal:
                        dados["calendario_med"].append({
                            "data": dt_it,
                            "tipo": "Aula MED",
                            "area": it.get("area", "Clínica Médica"),
                            "titulo": it["tema"],
                            "concluido": it.get("status") == "Concluída",
                        })
                        add_c += 1
                if add_c:
                    salvar_dados(dados)
                    st.success(f"📅 {add_c} aula(s) agendadas no Calendário MED!")
                else:
                    st.info("Preencha a coluna `Data` (ex: 2027-02-10) nas aulas abaixo para sincronizá-las no calendário.")

        # 3. Caixinha de Semanas & Aulas + Painel Prático Semana a Semana (Checklist + Meta + Plano Tático IA!)
        semana_filtro_num: int | None = None
        if itens_ciclo and semanas_ord:
            # Sugere automaticamente a primeira semana não concluída como ativa
            sem_padrao = next(
                (s for s in semanas_ord if not all(a.get("status") == "Concluída" for a in semanas_map[s])),
                semanas_ord[0],
            )
            sw_c1, sw_c2, sw_c3 = st.columns([1.4, 1.1, 1.3])
            opcoes_sem = ["Todas as semanas"] + [f"Semana {s:02d}" for s in semanas_ord]
            idx_sem_def = opcoes_sem.index(f"Semana {sem_padrao:02d}") if "MED 2027" in nome_ciclo else 0
            sem_sel_lbl = sw_c1.selectbox("🗓️ Focar na Semana", opcoes_sem, index=idx_sem_def, key=f"sem_sel_{key_pref}")
            meta_q_sem = sw_c2.number_input("🎯 Meta semanal (questões)", min_value=10, max_value=500, value=100, step=10, key=f"meta_qs_{key_pref}")
            semana_ativa_num = int(sem_sel_lbl.split()[-1]) if sem_sel_lbl.startswith("Semana") else sem_padrao
            semana_filtro_num = int(sem_sel_lbl.split()[-1]) if sem_sel_lbl.startswith("Semana") else None

            if sw_c3.button(f"🤖 Plano Tático da Sem {semana_ativa_num:02d}", key=f"plano_ia_{key_pref}", use_container_width=True):
                if not api_key:
                    st.error("Configure a Gemini API na barra lateral.")
                else:
                    try:
                        fracos_sem = [r["tema"] for r in est_p["revisoes"][:10] if r["faixa"].startswith("🔴")]
                        with st.spinner(f"Montando roteiro Seg–Dom da Semana {semana_ativa_num:02d} com `{modelo_ia}`..."):
                            st.session_state[f"plano_sem_{key_pref}"] = study_analytics.gerar_plano_tatico_semana_ia(
                                api_key=api_key,
                                ciclo=nome_ciclo,
                                semana_num=semana_ativa_num,
                                aulas_semana=semanas_map.get(semana_ativa_num, []),
                                temas_fracos=fracos_sem,
                                meta_questoes_semana=int(meta_q_sem),
                                banca=cfg.get("prova_alvo", "USP / ENARE"),
                                modelo=modelo_ia,
                            )
                    except Exception as e:
                        st.error(f"Erro ao gerar plano tático: {e}")

            # Caixinha visual de todas as semanas e suas aulas
            st.markdown(
                study_analytics.renderizar_mapa_semanas_html(
                    itens_ciclo,
                    semana_ativa=semana_ativa_num,
                    modo_escuro=site_escuro,
                    cor_accent=cor_accent,
                ),
                unsafe_allow_html=True,
            )

            # Checklist Prático de Residência da Semana Ativa (Aula • Resumo • Questões • Rev D+7)
            aulas_sem_ativa = semanas_map.get(semana_ativa_num, [])
            if aulas_sem_ativa:
                q_feitas_sem = sum(int(a.get("questoes") or 0) for a in aulas_sem_ativa)
                ac_feitas_sem = sum(int(a.get("acertos") or 0) for a in aulas_sem_ativa)
                pct_sem_ac = f"{round(ac_feitas_sem / q_feitas_sem * 100, 1)}%" if q_feitas_sem > 0 else "—"
                with st.container(border=True):
                    st.markdown(f"##### ✅ Checklist Prático — Semana {semana_ativa_num:02d} ({len(aulas_sem_ativa)} aula(s) • Acerto: **{pct_sem_ac}**)")
                    st.progress(
                        min(1.0, q_feitas_sem / max(1, int(meta_q_sem))),
                        text=f"Meta da Semana {semana_ativa_num:02d}: {q_feitas_sem} de {int(meta_q_sem)} questões feitas",
                    )
                    mudou_chk = False
                    for a_obj in aulas_sem_ativa:
                        aid = a_obj.get("id", "")
                        cc_tit, cc_1, cc_2, cc_3, cc_4 = st.columns([2.2, 0.7, 0.75, 0.8, 0.8])
                        cc_tit.markdown(f"**{a_obj.get('tema', '')}**  \n`{a_obj.get('area', '')}`")
                        v_aula = cc_1.checkbox("🎬 Aula", value=bool(a_obj.get("aula_ok")), key=f"ck_a_{key_pref}_{aid}")
                        v_res = cc_2.checkbox("📓 Resumo", value=bool(a_obj.get("resumo_ok")), key=f"ck_r_{key_pref}_{aid}")
                        v_qst = cc_3.checkbox("📝 Questões", value=bool(a_obj.get("questoes_ok")), key=f"ck_q_{key_pref}_{aid}")
                        v_d7 = cc_4.checkbox("🔁 Rev D+7", value=bool(a_obj.get("revisao_d7_ok")), key=f"ck_d7_{key_pref}_{aid}")
                        if (
                            v_aula != bool(a_obj.get("aula_ok"))
                            or v_res != bool(a_obj.get("resumo_ok"))
                            or v_qst != bool(a_obj.get("questoes_ok"))
                            or v_d7 != bool(a_obj.get("revisao_d7_ok"))
                        ):
                            a_obj["aula_ok"] = v_aula
                            a_obj["resumo_ok"] = v_res
                            a_obj["questoes_ok"] = v_qst
                            a_obj["revisao_d7_ok"] = v_d7
                            if v_aula and v_qst:
                                a_obj["status"] = "Concluída"
                                if not a_obj.get("ultima_revisao"):
                                    a_obj["ultima_revisao"] = date.today().isoformat()
                            elif v_aula or v_res or v_qst:
                                a_obj["status"] = "Em andamento"
                            mudou_chk = True
                    if mudou_chk:
                        salvar_dados(dados)
                        st.rerun()

            if st.session_state.get(f"plano_sem_{key_pref}"):
                with st.container(border=True):
                    pl_h1, pl_h2 = st.columns([3.5, 0.5])
                    pl_h1.markdown(f"#### 🤖 Plano Tático — Semana {semana_ativa_num:02d}")
                    if pl_h2.button("✖️", key=f"clr_pl_{key_pref}"):
                        st.session_state[f"plano_sem_{key_pref}"] = ""
                        st.rerun()
                    st.markdown(st.session_state[f"plano_sem_{key_pref}"])

        # 4. Importador Retrospectivo / Oficial (Texto, CSV ou Print/PDF com IA!)
        with st.expander(f"📤 Importar seu Cronograma / Histórico ({nome_ciclo}) via CSV, Texto ou Print/PDF com IA"):
            ic1, ic2 = st.columns(2)
            with ic1:
                st.markdown("**Opção 1: Colar texto ou CSV**")
                st.caption("Formato livre (1 tema por linha) OU `Área | Tema | Data (AAAA-MM-DD) | Questões | Acertos | Dificuldade (1-5)`")
                txt_cron = st.text_area("Cole aqui seu cronograma ou histórico:", height=120, key=f"txt_cr_{key_pref}")
                up_csv = st.file_uploader("Ou suba um .csv / .txt", type=["csv", "txt"], key=f"csv_cr_{key_pref}")
                if st.button("📥 Importar Linhas", key=f"btn_imp_{key_pref}", use_container_width=True):
                    conteudo_imp = up_csv.read().decode("utf-8", errors="ignore") if up_csv else txt_cron
                    novos_imp = study_analytics.parsear_cronograma_texto_ou_csv(conteudo_imp, nome_ciclo)
                    if novos_imp:
                        study_analytics.garantir_campos_semanais(novos_imp)
                        dados["progresso_aulas"].extend(novos_imp)
                        salvar_dados(dados)
                        st.success(f"✅ {len(novos_imp)} aula(s) importadas para {nome_ciclo}!")
                        st.rerun()
                    else:
                        st.warning("Nenhuma linha válida encontrada.")
            with ic2:
                st.markdown("**Opção 2: Extrair Cronograma de Print ou PDF com IA**")
                up_ia_cr = st.file_uploader("Suba print ou PDF do cronograma oficial", type=["pdf", "png", "jpg", "jpeg", "webp"], accept_multiple_files=True, key=f"ia_cr_{key_pref}")
                if st.button("🤖 Ler Cronograma com IA", key=f"btn_ia_cr_{key_pref}", type="primary", use_container_width=True):
                    if not api_key:
                        st.error("Configure a Gemini API na barra lateral.")
                    elif not up_ia_cr:
                        st.warning("Anexe ao menos um PDF ou imagem do cronograma.")
                    else:
                        try:
                            anex_cr = [(f.name, f.read()) for f in up_ia_cr]
                            with st.spinner("Extraindo aulas e datas do cronograma com Gemini..."):
                                ext_ia = study_analytics.extrair_cronograma_ia(api_key, nome_ciclo, anexos=anex_cr, modelo=modelo_ia)
                            if ext_ia:
                                study_analytics.garantir_campos_semanais(ext_ia)
                                dados["progresso_aulas"].extend(ext_ia)
                                salvar_dados(dados)
                                st.success(f"✅ {len(ext_ia)} aulas extraídas e salvas em {nome_ciclo}!")
                                st.rerun()
                            else:
                                st.warning("Não foi possível extrair aulas deste arquivo.")
                        except Exception as e:
                            st.error(f"Erro na extração IA: {e}")

        # 5. Adicionar 1 aula manualmente
        with st.expander(f"➕ Adicionar 1 Aula Manualmente em {nome_ciclo}"):
            m0, m1, m2, m3 = st.columns([0.65, 1.2, 1.8, 0.95])
            m_sem = m0.number_input("Sem.", min_value=1, max_value=52, value=max(1, len(semanas_ord)), key=f"msem_{key_pref}")
            m_area = m1.selectbox("Grande Área", study_analytics.GRANDES_AREAS_OFICIAIS, key=f"ma_{key_pref}")
            m_tema = m2.text_input("Nome da Aula / Tema", placeholder="Ex: CAR 3 - Síndromes Coronarianas", key=f"mt_{key_pref}")
            m_status = m3.selectbox("Status", ["Concluída", "Em andamento", "Pendente"], index=0 if "MEDCURSO" in nome_ciclo else 2, key=f"ms_{key_pref}")
            m4, m5, m6, m7 = st.columns(4)
            m_dt = m4.date_input("Data", value=date.today(), key=f"md_{key_pref}")
            m_q = m5.number_input("Questões", min_value=0, max_value=500, value=0, key=f"mq_{key_pref}")
            m_ac = m6.number_input("Acertos", min_value=0, max_value=500, value=0, key=f"mac_{key_pref}")
            m_dif = m7.slider("Dificuldade (1–5)", 1, 5, 3, key=f"mdif_{key_pref}")
            m_obs = st.text_input("Observações / pontos que errei (opcional)", key=f"mobs_{key_pref}")
            if st.button("➕ Adicionar Aula", key=f"btn_add_{key_pref}", type="primary"):
                if m_tema.strip():
                    ac_ok = min(int(m_ac), int(m_q)) if int(m_q) > 0 else 0
                    dados["progresso_aulas"].append({
                        "id": f"man_{key_pref}_{len(dados['progresso_aulas']) + 1}_{abs(hash(m_tema)) % 9999}",
                        "ciclo": nome_ciclo,
                        "semana": int(m_sem),
                        "area": m_area,
                        "tema": m_tema.strip(),
                        "status": m_status,
                        "data_estudo": m_dt.isoformat(),
                        "questoes": int(m_q),
                        "acertos": ac_ok,
                        "dificuldade": int(m_dif),
                        "ultima_revisao": m_dt.isoformat() if m_status == "Concluída" else "",
                        "observacoes": m_obs.strip(),
                        "aula_ok": m_status == "Concluída",
                        "resumo_ok": False,
                        "questoes_ok": int(m_q) > 0,
                        "revisao_d7_ok": False,
                    })
                    salvar_dados(dados)
                    st.success("Aula adicionada!")
                    st.rerun()

        # 6. Tabela Editável em Lote (com coluna Sem.!)
        if itens_ciclo:
            st.markdown("---")
            f_c1, f_c2 = st.columns([1.2, 1.8])
            filtro_ar_c = f_c1.selectbox("Filtrar por Área", ["Todas"] + study_analytics.GRANDES_AREAS_OFICIAIS, key=f"far_{key_pref}")
            filtro_st_c = f_c2.radio("Status", ["Todos", "Concluída", "Em andamento", "Pendente"], horizontal=True, key=f"fst_{key_pref}")

            visiveis = [
                p for p in itens_ciclo
                if (semana_filtro_num is None or int(p.get("semana") or 1) == semana_filtro_num)
                and (filtro_ar_c == "Todas" or p.get("area") == filtro_ar_c)
                and (filtro_st_c == "Todos" or p.get("status") == filtro_st_c)
            ]

            if visiveis:
                st.caption("✏️ Edite em lote (Semana, Status, Data AAAA-MM-DD, Questões, Acertos, Dificuldade 1–5 e Observações) e clique em **Salvar Alterações**!")
                df_ed = pd.DataFrame([
                    {
                        "_id": p.get("id", ""),
                        "Sem.": int(p.get("semana") or 1),
                        "Área": p.get("area", "Clínica Médica"),
                        "Tema / Aula": p.get("tema", ""),
                        "Status": p.get("status", "Pendente"),
                        "Data": p.get("data_estudo", ""),
                        "Questões": int(p.get("questoes") or 0),
                        "Acertos": int(p.get("acertos") or 0),
                        "%": round(int(p.get("acertos") or 0) / int(p.get("questoes") or 1) * 100, 1) if int(p.get("questoes") or 0) > 0 else 0.0,
                        "Dif. (1-5)": int(p.get("dificuldade") or 3),
                        "Observações": p.get("observacoes", ""),
                    }
                    for p in visiveis
                ])
                edited_prog = st.data_editor(
                    df_ed.drop(columns=["_id"]),
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Sem.": st.column_config.NumberColumn("Sem.", min_value=1, max_value=52, step=1),
                        "Área": st.column_config.SelectboxColumn("Área", options=study_analytics.GRANDES_AREAS_OFICIAIS),
                        "Status": st.column_config.SelectboxColumn("Status", options=["Concluída", "Em andamento", "Pendente"]),
                        "Questões": st.column_config.NumberColumn("Questões", min_value=0, max_value=500, step=1),
                        "Acertos": st.column_config.NumberColumn("Acertos", min_value=0, max_value=500, step=1),
                        "%": st.column_config.NumberColumn("%", disabled=True, format="%.1f%%"),
                        "Dif. (1-5)": st.column_config.NumberColumn("Dif. (1-5)", min_value=1, max_value=5, step=1),
                    },
                    key=f"ed_prog_{key_pref}",
                )
                if st.button(f"💾 Salvar Alterações de {nome_ciclo}", key=f"save_ed_{key_pref}", type="primary", use_container_width=True):
                    id_map = {p.get("id"): p for p in dados["progresso_aulas"]}
                    for row_i, row_id in enumerate(df_ed["_id"].tolist()):
                        target = id_map.get(row_id)
                        if target is not None:
                            q_n = int(edited_prog.iloc[row_i]["Questões"] or 0)
                            ac_n = min(q_n, int(edited_prog.iloc[row_i]["Acertos"] or 0)) if q_n > 0 else 0
                            target["semana"] = max(1, int(edited_prog.iloc[row_i]["Sem."] or 1))
                            target["area"] = str(edited_prog.iloc[row_i]["Área"])
                            target["tema"] = str(edited_prog.iloc[row_i]["Tema / Aula"])
                            target["status"] = str(edited_prog.iloc[row_i]["Status"])
                            target["data_estudo"] = str(edited_prog.iloc[row_i]["Data"] or "").strip()[:10]
                            target["questoes"] = q_n
                            target["acertos"] = ac_n
                            target["dificuldade"] = max(1, min(5, int(edited_prog.iloc[row_i]["Dif. (1-5)"] or 3)))
                            target["observacoes"] = str(edited_prog.iloc[row_i]["Observações"] or "")
                            if target["status"] == "Concluída" and not target.get("ultima_revisao"):
                                target["ultima_revisao"] = target["data_estudo"] or date.today().isoformat()
                    salvar_dados(dados)
                    st.success(f"✅ Progresso de {nome_ciclo} salvo na nuvem e Radar de Revisões atualizado!")
                    st.rerun()
        else:
            st.info(f"Ainda não há aulas em **{nome_ciclo}**. Clique no botão principal acima para carregar o cronograma oficial base em 1 clique ou importe o seu!")

    # ORDEM EXATA: 1º Calendário | 2º MED 2027 | 3º MEDCURSO 2026 (Retrospectivo)
    tab_cal, tab_med, tab_mc = st.tabs([
        "📅 Calendário MED & Revisões",
        "📗 MED 2027 (Semana a Semana)",
        "📘 MEDCURSO 2026 (Retrospectivo)",
    ])

    with tab_cal:
        # Barra de controle do calendário limpa e bem diagramada (2 faixas alinhadas!)
        with st.container(border=True):
            cal_r1_l, cal_r1_c, cal_r1_r = st.columns([1, 2.2, 1])
            if cal_r1_l.button("◀ Mês Anterior", use_container_width=True, key="cal_prev_btn"):
                if st.session_state.cal_mes == 1:
                    st.session_state.cal_mes = 12
                    st.session_state.cal_ano -= 1
                else:
                    st.session_state.cal_mes -= 1
                st.rerun()
            cal_r1_c.markdown(
                f"<div style='text-align:center;font-weight:800;font-size:1.15rem;padding-top:5px;'>📅 {study_analytics.MESES_PT[st.session_state.cal_mes]} de {st.session_state.cal_ano}</div>",
                unsafe_allow_html=True,
            )
            if cal_r1_r.button("Próximo Mês ▶", use_container_width=True, key="cal_next_btn"):
                if st.session_state.cal_mes == 12:
                    st.session_state.cal_mes = 1
                    st.session_state.cal_ano += 1
                else:
                    st.session_state.cal_mes += 1
                st.rerun()

            cal_r2_1, cal_r2_2, cal_r2_3, cal_r2_4 = st.columns([1.15, 0.85, 1.15, 1.15])
            mes_escolhido = cal_r2_1.selectbox(
                "Mês",
                list(range(1, 13)),
                index=st.session_state.cal_mes - 1,
                format_func=lambda m: study_analytics.MESES_PT[m],
                label_visibility="collapsed",
                key="cal_mes_jump",
            )
            anos_opts = [2026, 2027, 2028]
            ano_idx = anos_opts.index(st.session_state.cal_ano) if st.session_state.cal_ano in anos_opts else 1
            ano_escolhido = cal_r2_2.selectbox(
                "Ano",
                anos_opts,
                index=ano_idx,
                label_visibility="collapsed",
                key="cal_ano_jump",
            )
            if mes_escolhido != st.session_state.cal_mes or ano_escolhido != st.session_state.cal_ano:
                st.session_state.cal_mes = mes_escolhido
                st.session_state.cal_ano = ano_escolhido
                st.rerun()

            if cal_r2_3.button("🚀 Início MED (Jan/27)", use_container_width=True, key="cal_jan27"):
                st.session_state.cal_ano = 2027
                st.session_state.cal_mes = 1
                st.rerun()
            mostrar_rev_auto = cal_r2_4.toggle("🔁 Revisões Auto", value=True, key="cal_rev_auto_tog")

        cal_html = study_analytics.renderizar_calendario_mensal_html(
            ano=st.session_state.cal_ano,
            mes=st.session_state.cal_mes,
            eventos=dados.get("calendario_med", []),
            revisoes_auto=est_p["revisoes"] if mostrar_rev_auto else [],
            modo_escuro=site_escuro,
            cor_accent=cor_accent,
        )
        st.markdown(cal_html, unsafe_allow_html=True)

        st.markdown("<div style='height:12px'></div>", unsafe_allow_html=True)
        cc_add, cc_list = st.columns([1.05, 1.45], gap="large")
        with cc_add:
            with st.container(border=True):
                st.subheader("➕ Agendar no Calendário")
                ev_dt = st.date_input("Data", value=date(st.session_state.cal_ano, st.session_state.cal_mes, 1), key="cal_ev_dt")
                ev_tipo = st.selectbox("Tipo", ["Aula MED", "Revisão", "Simulado", "Meta / Prova"], key="cal_ev_tipo")
                ev_area = st.selectbox("Grande Área", study_analytics.GRANDES_AREAS_OFICIAIS + ["Geral"], key="cal_ev_area")
                ev_tit = st.text_input("Título / Aula", placeholder="Ex: MED CM 1 - Cardiologia / Simulado 01", key="cal_ev_tit")
                if st.button("📅 Adicionar ao Calendário", type="primary", use_container_width=True):
                    if ev_tit.strip():
                        dados["calendario_med"].append({
                            "data": ev_dt.isoformat(),
                            "tipo": ev_tipo,
                            "area": ev_area,
                            "titulo": ev_tit.strip(),
                            "concluido": False,
                        })
                        dados["calendario_med"].sort(key=lambda x: x.get("data", ""))
                        salvar_dados(dados)
                        st.success("Evento agendado!")
                        st.rerun()

        with cc_list:
            with st.container(border=True):
                prefixo_mes = f"{st.session_state.cal_ano:04d}-{st.session_state.cal_mes:02d}"
                evs_mes = [(i, e) for i, e in enumerate(dados.get("calendario_med", [])) if str(e.get("data", "")).startswith(prefixo_mes)]
                st.subheader(f"📋 Agenda de {study_analytics.MESES_PT[st.session_state.cal_mes]}/{st.session_state.cal_ano} ({len(evs_mes)})")
                if not evs_mes:
                    st.info("Nenhum evento agendado manualmente neste mês ainda. Adicione ao lado ou envie suas aulas com data da aba **📗 MED 2027**!")
                else:
                    for idx_real, ev in evs_mes:
                        e_c1, e_c2, e_c3 = st.columns([0.45, 2.7, 0.55])
                        feito_novo = e_c1.checkbox("", value=bool(ev.get("concluido")), key=f"ev_chk_{idx_real}")
                        if feito_novo != bool(ev.get("concluido")):
                            dados["calendario_med"][idx_real]["concluido"] = feito_novo
                            salvar_dados(dados)
                            st.rerun()
                        e_c2.markdown(f"**{ev.get('data', '')[8:10]}/{ev.get('data', '')[5:7]}** • `{ev.get('tipo', '')}` — {ev.get('titulo', '')}")
                        if e_c3.button("🗑️", key=f"ev_del_{idx_real}", help="Remover"):
                            dados["calendario_med"].pop(idx_real)
                            salvar_dados(dados)
                            st.rerun()

    with tab_med:
        _render_aba_ciclo("MED 2027", "med27", "📗 Ciclo MED 2027 — Acompanhamento Semana a Semana")

    with tab_mc:
        _render_aba_ciclo("MEDCURSO 2026", "mc26", "📘 Ciclo MEDCURSO 2026 — Histórico Retrospectivo & Pontos Fracos")


# ========================
# PÁGINA 3: BIBLIOTECA DE APOSTILAS & NOTAS SALVAS
# ========================
elif pagina == "📚 Apostilas & Notas":
    st.title("📚 Biblioteca de Apostilas & Notas de Estudo")
    st.caption("Suba suas apostilas (PDF/TXT/MD), leia e pesquise direto no site, mapeie conteúdos com IA cruzando com seus pontos fracos e guarde suas notas/macetes!")

    tab_ap, tab_notas = st.tabs([
        f"📖 Biblioteca de Apostilas ({len(dados.get('apostilas', []))})",
        f"📝 Notas & Macetes Salvos ({len(dados.get('notas_estudo', []))})",
    ])

    with tab_ap:
        with st.expander("➕ Enviar Nova Apostila para a Biblioteca (PDF, TXT ou MD)", expanded=not bool(dados.get("apostilas"))):
            ap_c1, ap_c2, ap_c3 = st.columns([1.8, 1.2, 1])
            ap_tit = ap_c1.text_input("Nome da Apostila (opcional — usa o nome do arquivo se vazio)", placeholder="Ex: MEDCURSO CAR 3 - Síndromes Coronarianas")
            ap_area = ap_c2.selectbox("Grande Área", study_analytics.GRANDES_AREAS_OFICIAIS, key="ap_up_area")
            ap_ciclo = ap_c3.selectbox("Ciclo", ["MEDCURSO 2026", "MED 2027", "Extra / Diretriz"], key="ap_up_ciclo")
            ap_file = st.file_uploader("Selecione o arquivo da apostila (.pdf, .txt ou .md)", type=["pdf", "txt", "md"], key="ap_file_up")
            if ap_file and st.button("💾 Salvar & Indexar Apostila", type="primary", use_container_width=True):
                try:
                    with st.spinner("Extraindo páginas, sumário e indexando a apostila..."):
                        reg = study_analytics.salvar_apostila_biblioteca(
                            ap_file.name, ap_file.read(), area=ap_area, ciclo=ap_ciclo, titulo=ap_tit
                        )
                        dados["apostilas"].insert(0, reg)
                        salvar_dados(dados)
                        st.success(f"✅ Apostila '{reg['titulo']}' salva ({reg['num_paginas']} páginas indexadas)!")
                        st.rerun()
                except Exception as e:
                    st.error(f"Erro ao processar apostila: {e}")

        apostilas = dados.get("apostilas", [])
        if not apostilas:
            st.info("Nenhuma apostila salva ainda. Envie seu primeiro PDF acima para ler, pesquisar e mapear os conteúdos automaticamente!")
        else:
            fa1, fa2 = st.columns([1.5, 2.5])
            filtro_ap_area = fa1.selectbox("Filtrar por Área", ["Todas"] + study_analytics.GRANDES_AREAS_OFICIAIS, key="ap_flt_area")
            ap_filtradas = [a for a in apostilas if filtro_ap_area == "Todas" or a.get("area") == filtro_ap_area]
            if not ap_filtradas:
                st.info("Nenhuma apostila nesta área.")
            else:
                ap_sel = fa2.selectbox(
                    "Selecione uma apostila para abrir",
                    ap_filtradas,
                    format_func=lambda a: f"📖 [{a.get('ciclo', '')}] {a.get('titulo', '')} ({a.get('num_paginas', 0)} págs • {a.get('area', '')})",
                )
                idx_ap_real = next((i for i, a in enumerate(apostilas) if a.get("id") == ap_sel.get("id")), 0)
                paginas_txt = study_analytics.ler_paginas_apostila_salva(ap_sel)

                with st.container(border=True):
                    ah1, ah2, ah3 = st.columns([2.2, 1.1, 0.7])
                    ah1.markdown(f"### 📖 {ap_sel.get('titulo', '')}")
                    ah1.caption(
                        f"**{ap_sel.get('area', '')}** • {ap_sel.get('ciclo', '')} • {ap_sel.get('num_paginas', len(paginas_txt))} páginas • {ap_sel.get('tamanho_kb', 0)} KB • Enviada em {ap_sel.get('data_upload', '')}"
                    )
                    if ah2.button("🗺️ Mapear Conteúdos com IA", type="primary", use_container_width=True):
                        if not api_key:
                            st.error("Configure a Gemini API na barra lateral.")
                        elif not paginas_txt:
                            st.warning("Arquivo sem texto legível disponível localmente.")
                        else:
                            try:
                                est_ap = study_analytics.calcular_estatisticas_progresso(dados)
                                fracos = [r["tema"] for r in est_ap["revisoes"][:12] if r["faixa"].startswith("🔴")]
                                with st.spinner(f"Lendo e mapeando todos os conteúdos de '{ap_sel['titulo']}' com `{modelo_ia}`..."):
                                    mapa_md, tops = study_analytics.mapear_conteudos_apostila_ia(
                                        api_key, ap_sel, paginas_txt, temas_fracos=fracos, modelo=modelo_ia
                                    )
                                    dados["apostilas"][idx_ap_real]["mapa_ia"] = mapa_md
                                    dados["apostilas"][idx_ap_real]["topicos_mapeados"] = tops
                                    salvar_dados(dados)
                                    st.success(f"✅ Mapeamento concluído ({len(tops)} tópicos detectados)!")
                                    st.rerun()
                            except Exception as e:
                                st.error(f"Erro ao mapear apostila: {e}")
                    if ah3.button("🗑️ Excluir", use_container_width=True):
                        study_analytics.excluir_apostila_biblioteca(ap_sel)
                        dados["apostilas"].pop(idx_ap_real)
                        salvar_dados(dados)
                        st.rerun()

                at_mapa, at_ler, at_acao = st.tabs([
                    "🗺️ Mapa de Conteúdos & Tópicos",
                    "🔍 Ler & Pesquisar na Apostila",
                    "⚡ Gerar Cards V5 ou Resumo Notion",
                ])

                with at_mapa:
                    if ap_sel.get("topicos_mapeados"):
                        chips_ap = "".join(f'<span class="criteria-chip">📌 {t}</span>' for t in ap_sel["topicos_mapeados"][:25])
                        st.markdown(f"<div style='margin-bottom:10px;'>{chips_ap}</div>", unsafe_allow_html=True)
                    if ap_sel.get("mapa_ia"):
                        st.markdown(ap_sel["mapa_ia"])
                    elif ap_sel.get("toc_nativo"):
                        st.markdown("**📑 Sumário nativo extraído do PDF:**")
                        st.code("\n".join(ap_sel["toc_nativo"][:80]), language="text")
                    else:
                        st.info("Clique em **🗺️ Mapear Conteúdos com IA** acima para gerar o índice completo de assuntos e cruzar com seus temas mais fracos!")

                with at_ler:
                    if not paginas_txt:
                        st.warning("Texto completo disponível quando o arquivo está salvo localmente.")
                    else:
                        q_ap = st.text_input("🔎 Buscar termo dentro desta apostila", placeholder="Ex: critérios, tratamento, dose, contraindicação...", key="ap_search_in")
                        if q_ap.strip():
                            achados = study_analytics.buscar_na_apostila(paginas_txt, q_ap)
                            st.caption(f"**{len(achados)}** ocorrência(s) encontrada(s)")
                            for ac_item in achados:
                                with st.container(border=True):
                                    st.markdown(f"**Página {ac_item['pagina']}**")
                                    st.caption(f"...{ac_item['trecho']}...")
                        else:
                            num_p = st.number_input("Ler página", min_value=1, max_value=max(1, len(paginas_txt)), value=1, key="ap_page_num")
                            st.text_area(f"Conteúdo da Página {num_p} de {len(paginas_txt)}", value=paginas_txt[int(num_p) - 1], height=360)

                with at_acao:
                    st.caption("Transforme um trecho ou páginas selecionadas desta apostila direto em **Flashcards V5** ou em um **Resumo Padrão Ouro para o Notion**!")
                    aa1, aa2 = st.columns(2)
                    p_ini = aa1.number_input("Da página", min_value=1, max_value=max(1, len(paginas_txt)), value=1, key="ap_p_ini")
                    p_fim = aa2.number_input("Até a página", min_value=1, max_value=max(1, len(paginas_txt)), value=min(4, max(1, len(paginas_txt))), key="ap_p_fim")
                    trecho_sel = "\n\n".join(paginas_txt[int(p_ini) - 1 : int(p_fim)])[:12000] if paginas_txt else ""

                    ab1, ab2 = st.columns(2)
                    if ab1.button("⚡ Gerar 4 Cards V5 deste Trecho", type="primary", use_container_width=True):
                        if not api_key:
                            st.error("Configure a Gemini API.")
                        elif not trecho_sel.strip():
                            st.warning("Trecho sem texto.")
                        else:
                            try:
                                with st.spinner("Criando 4 flashcards V5 com Tabela Macro a partir da apostila..."):
                                    st.session_state.apostila_cards_v5 = ai_engine.gerar_flashcards_ia(
                                        api_key=api_key,
                                        conteudo=trecho_sel,
                                        area=ap_sel.get("area", "Clínica Médica"),
                                        subtema=ap_sel.get("titulo", ""),
                                        quantidade=4,
                                        modelo=modelo_ia,
                                    )
                            except Exception as e:
                                st.error(f"Erro ao gerar cards: {e}")

                    if ab2.button("📓 Gerar Resumo Padrão Ouro (enviar p/ Notion Studio)", use_container_width=True):
                        if not api_key:
                            st.error("Configure a Gemini API.")
                        elif not trecho_sel.strip():
                            st.warning("Trecho sem texto.")
                        else:
                            try:
                                with st.spinner("Compilando resumo Padrão Ouro a partir da apostila..."):
                                    doc_ap = notion_engine.criar_resumo_notion_estruturado_ia(
                                        api_key=api_key,
                                        titulo=f"{ap_sel.get('titulo', 'Resumo')} (pp. {int(p_ini)}-{int(p_fim)})",
                                        topicos=ap_sel.get("mapa_ia", "")[:2500],
                                        area=ap_sel.get("area", "Clínica Médica"),
                                        banca=cfg.get("prova_alvo", "USP / ENARE"),
                                        material_extra=trecho_sel,
                                        modelo=modelo_ia,
                                    )
                                    st.session_state.notion_doc_ativo = doc_ap
                                    st.success("✅ Resumo pronto! Abra a página **📓 Notion Studio** na barra lateral para revisar e criar a cópia no Notion!")
                            except Exception as e:
                                st.error(f"Erro ao gerar resumo: {e}")

                    if st.session_state.apostila_cards_v5:
                        _render_painel_cards_gerados(
                            state_key="apostila_cards_v5",
                            widget_id="ap_v5_sender",
                            titulo="⚡ Cards V6 da Apostila",
                            api_key=api_key,
                            modelo_ia=modelo_ia,
                            modo_escuro_cards=modo_escuro_cards,
                            site_escuro=site_escuro,
                            cor_accent=cor_accent,
                        )

    # ---- TAB 2: NOTAS & MACETES SALVOS ----
    with tab_notas:
        with st.container(border=True):
            st.subheader("📝 Salvar Nova Nota / Macete / Lembrete")
            nc1, nc2, nc3 = st.columns([1.2, 2, 0.7])
            n_area = nc1.selectbox("Grande Área", study_analytics.GRANDES_AREAS_OFICIAIS + ["Geral"], key="nota_area")
            n_tema = nc2.text_input("Título / Tema da Nota", placeholder="Ex: Macetes de ECG na Emergência", key="nota_tema")
            n_fix = nc3.checkbox("📌 Fixar", value=False, key="nota_fix")
            n_txt = st.text_area("Conteúdo da nota:", height=110, placeholder="Escreva seus macetes, valores de corte, regras de prova ou pendências...", key="nota_txt")
            if st.button("💾 Salvar Nota na Nuvem", type="primary"):
                if n_tema.strip() and n_txt.strip():
                    dados["notas_estudo"].insert(0, {
                        "data": date.today().isoformat(),
                        "area": n_area,
                        "tema": n_tema.strip(),
                        "conteudo": n_txt.strip(),
                        "fixada": bool(n_fix),
                    })
                    salvar_dados(dados)
                    st.success("Nota salva!")
                    st.rerun()

        notas_list = dados.get("notas_estudo", [])
        if notas_list:
            q_nota = st.text_input("🔎 Buscar nas notas salvas", placeholder="Digite tema, área ou palavra...", key="q_nota_busca").strip().lower()
            ordenadas = sorted(enumerate(notas_list), key=lambda x: (not x[1].get("fixada", False), x[0]))
            for idx_n, nt in ordenadas:
                if q_nota and q_nota not in f"{nt.get('tema','')} {nt.get('area','')} {nt.get('conteudo','')}".lower():
                    continue
                with st.container(border=True):
                    nh_l, nh_r = st.columns([3.2, 0.6])
                    pin = "📌 " if nt.get("fixada") else ""
                    nh_l.markdown(f"**{pin}[{nt.get('area', '')}] {nt.get('tema', '')}** — *{nt.get('data', '')}*")
                    nh_l.markdown(nt.get("conteudo", ""))
                    if nh_r.button("🗑️", key=f"del_nota_{idx_n}"):
                        dados["notas_estudo"].pop(idx_n)
                        salvar_dados(dados)
                        st.rerun()
        else:
            st.info("Nenhuma nota salva ainda. Guarde seus macetes e lembretes rápidos acima!")


# ========================
# PÁGINA 4: CENTRAL ANKI (TUDO DE ANKI & FLASHCARDS UNIFICADO!)
# ========================
elif pagina == "🃏 Central Anki":
    st.markdown(
        f'<div class="studio-hero">'
        f'<div><div class="studio-hero-title">🃏 Central Anki • Studio V6</div>'
        f'<div class="studio-hero-sub">Geração em lote ao vivo com Compilador Semântico V6 (zero CSS lento, zero Cloze, reciclagem paralela 4× mais rápida)</div></div>'
        f'<div class="engine-pill">⚡ {_label_motor_ativo} • {_label_modo_curto.split(" ", 1)[-1]}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    tab_srs, tab_criar, tab_otim, tab_sync = st.tabs([
        "🔥 Cards de Hoje",
        "⚡ Criar & Raio-X (Ao Vivo)",
        "♻️ Reciclar Lote (Paralelo)",
        "🔌 Conexão Anki",
    ])

    # ------------------------
    # ABA 1: CRIAR CARDS + RAIO-X DE LACUNAS UNIFICADOS (STREAMING V6)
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
                            "⚡ Atômico Direto (1 Pergunta Pontual → Resposta em 3s)",
                            "🎯 Atômico Completo (+ 1 Módulo Visual: Comparativo/Fluxograma/Pegadinha)",
                        ],
                    )
                    qtd_ia = st.slider("Quantidade de Cards", 1, 15, 5)
                    checar_duplicatas = st.checkbox("Alça Fechada (consultar meu Anki antes de gerar)", value=True)

            anexos_lista_anki = [(f.name, f.getvalue()) for f in (anexos_files or [])]
            _render_copiloto_flashcards(
                ctx_key="anki_criar",
                conteudo=conteudo,
                area=area_ia,
                subtema=subtema_ia,
                quantidade=int(qtd_ia),
                target_state_key="cards_gerados",
                api_key=api_key,
                modelo_ia=modelo_ia,
                foco_frente=foco_frente,
                profundidade=profundidade,
                checar_duplicatas=checar_duplicatas,
                anexos_lista=anexos_lista_anki,
                label_motor=_label_motor_ativo,
                modo_escuro_cards=modo_escuro_cards,
                telemetry_state_key="cards_ultima_telemetria",
                limpar_gap=True,
            )
        else:
            st.caption("A IA audita os cards que você JÁ possui sobre o tema, monta o mapa mental e gera 5 cards V6 apenas das lacunas.")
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
                        t_gap = time.perf_counter()
                        cards_tema = buscar_relacionados(tema_gap, limite=40)
                        st.toast(f"{len(cards_tema)} cards encontrados sobre '{tema_gap}' no seu baralho!", icon="📚")
                        with st.spinner(f"Auditando seus {len(cards_tema)} cards sobre {tema_gap}..."):
                            analise, novos_gap = ai_engine.analisar_lacunas_tema_ia(
                                api_key, tema_gap, banca_gap, cards_tema, modelo=modelo_ia
                            )
                            st.session_state.gap_resultado = analise
                            st.session_state.cards_gerados = novos_gap
                            met_g = ai_engine.obter_metricas_ultima_chamada()
                            st.session_state.cards_ultima_telemetria = (
                                f"🔎 Raio-X + <b>{len(novos_gap)} cards V6</b> em <b>{time.perf_counter() - t_gap:.1f}s</b> • <b>{met_g['modelo']}</b>"
                            )
                    except Exception as e:
                        st.error(f"Erro no Raio-X: {e}")

            if st.session_state.gap_resultado:
                with st.container(border=True):
                    st.markdown(st.session_state.gap_resultado)

        # Área unificada de Preview, Apontamento Individual e Envio para Anki
        if st.session_state.cards_gerados:
            st.markdown("---")
            if st.session_state.cards_ultima_telemetria:
                st.markdown(
                    f'<div class="telemetry-bar">{st.session_state.cards_ultima_telemetria}</div>',
                    unsafe_allow_html=True,
                )
            _render_painel_cards_gerados(
                state_key="cards_gerados",
                widget_id="gen_v5_sender",
                titulo="🃏 Cards V6 Prontos",
                api_key=api_key,
                modelo_ia=modelo_ia,
                modo_escuro_cards=modo_escuro_cards,
                site_escuro=site_escuro,
                cor_accent=cor_accent,
                limpar_gap=True,
            )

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

        # Filtros simples e intuitivos na frente + ajuste fino de caracteres em expander limpo
        todas_tags_otim = sorted({t for item in indice_acervo for t in item["tags"]})
        r2c1, r2c2, r2c3 = st.columns([1.5, 1.1, 1.1])
        filtro_tema_otim = r2c1.text_input("🔎 Filtrar por tema ou palavra (opcional)", placeholder="Ex: cardiologia, sepse, rim...")
        filtro_tag_otim = r2c2.selectbox("🏷️ Tag", ["Todas"] + todas_tags_otim, key="otim_tag_sel")
        ordenacao_otim = r2c3.selectbox(
            "🔃 Ordenar fila por",
            [
                "Mais longos primeiro",
                "Mais curtos primeiro",
                "Verso mais curto primeiro",
                "Verso mais longo primeiro",
                "Frente mais longa primeiro",
                "Aleatório",
            ],
        )

        with st.expander(
            "⚙️ Ajuste fino de caracteres (Frente / Verso / Total) e filtros avançados",
            expanded=preset_sel.startswith("⚙️"),
        ):
            st.caption("Contagem em caracteres de texto limpo (ignorando tags HTML). Deixe o **Máximo = 0** para não limitar o teto.")
            r1c1, r1c2, r1c3, r1c4, r1c5, r1c6 = st.columns(6)
            min_f = r1c1.number_input("Frente Mín.", min_value=0, max_value=5000, step=20, key="otim_min_f")
            max_f = r1c2.number_input("Frente Máx.", min_value=0, max_value=5000, step=20, key="otim_max_f")
            min_v = r1c3.number_input("Verso Mín.", min_value=0, max_value=10000, step=20, key="otim_min_v")
            max_v = r1c4.number_input("Verso Máx.", min_value=0, max_value=10000, step=20, key="otim_max_v")
            min_t = r1c5.number_input("Total Mín.", min_value=0, max_value=15000, step=25, key="otim_min_t")
            max_t = r1c6.number_input("Total Máx.", min_value=0, max_value=15000, step=25, key="otim_max_t")

            r3c1, r3c2, r3c3, r3c4 = st.columns(4)
            ign_v5 = r3c1.checkbox("Ignorar já V5", key="otim_ign_v5")
            ign_img = r3c2.checkbox("Ignorar com <img>", key="otim_ign_img", help="Evita perder imagens locais do Anki ao reescrever o HTML.")
            only_nid = r3c3.checkbox("Apenas com note_id", key="otim_only_nid")
            only_cloze = r3c4.checkbox("Apenas Cloze legado", key="otim_only_cloze")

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

                    t_rec_ini = time.perf_counter()
                    total_lote = len(amostra_cards)
                    st.session_state.cards_enriquecidos = []
                    prog_rec = st.progress(0.0, text=f"⚡ Otimizando {total_lote} card(s) EM PARALELO com {_label_motor_ativo}...")
                    live_rec_slot = st.empty()

                    mapa_otim: dict[int, dict] = {}
                    concluidos_rec = 0
                    falhas_seq = 0
                    for idx_orig, gc in ai_engine.otimizar_cards_paralelo_ia(
                        api_key=api_key,
                        cards_candidatos=amostra_cards,
                        modo=modo_ia_rec,
                        foco_extra=foco_enriq,
                        modelo=modelo_ia,
                        max_workers=4,
                    ):
                        concluidos_rec += 1
                        if gc:
                            mapa_otim[idx_orig] = gc
                            ordenados_agora = [mapa_otim[k] for k in sorted(mapa_otim.keys())]
                            st.session_state.cards_enriquecidos = ordenados_agora
                            dt_rec = time.perf_counter() - t_rec_ini
                            prog_rec.progress(
                                concluidos_rec / total_lote,
                                text=f"⚡ {len(ordenados_agora)} de {total_lote} card(s) otimizados em {dt_rec:.1f}s...",
                            )
                            with live_rec_slot.container():
                                anki_bridge.renderizar_comparativo_reciclagem(
                                    ordenados_agora,
                                    modo_escuro=modo_escuro_cards,
                                    altura=min(620, 280 + len(ordenados_agora) * 160),
                                )
                        else:
                            falhas_seq += 1
                            prog_rec.progress(concluidos_rec / total_lote, text=f"⚡ Processados {concluidos_rec} de {total_lote}...")

                    otimizados_seq = [mapa_otim[k] for k in sorted(mapa_otim.keys())]
                    st.session_state.cards_enriquecidos = otimizados_seq
                    dt_rec_tot = time.perf_counter() - t_rec_ini
                    prog_rec.progress(1.0, text=f"✅ Concluído: {len(otimizados_seq)} de {total_lote} cards reciclados em {dt_rec_tot:.1f}s!")
                    live_rec_slot.empty()
                    if falhas_seq:
                        st.warning(f"⚠️ {len(otimizados_seq)} de {total_lote} card(s) otimizados em {dt_rec_tot:.1f}s ({falhas_seq} falharam).")
                    else:
                        mod_u_r, k_u_r = ai_engine.obter_info_ultima_chamada()
                        st.success(f"✅ Todos os {len(otimizados_seq)} card(s) otimizados em {dt_rec_tot:.1f}s (`{mod_u_r}` • Chave #{k_u_r})!")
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
    # ABA 1 (PRINCIPAL): CARDS DE HOJE (GAMIFICADO • CARD-FIRST • MOBILE-FRIENDLY!)
    # ------------------------
    with tab_srs:
        modo_estudo = st.session_state.get("srs_modo_fonte", "📅 Agenda de Hoje do Anki (Sincronizável)")
        pend_resp = anki_cloud.get("respostas_pendentes", [])
        pend_ed = anki_cloud.get("edicoes_pendentes", [])
        pend_nov = anki_cloud.get("novos_pendentes", [])
        st.session_state.anki_respostas_pendentes = pend_resp
        st.session_state.anki_edicoes_pendentes = pend_ed
        st.session_state.anki_novos_pendentes = pend_nov
        total_fila_cloud = len(pend_resp) + len(pend_ed) + len(pend_nov)

        ok_loc = False
        decks_agenda_existentes = sorted({c.get("deck", "Anki") for c in st.session_state.anki_agenda_hoje if c.get("deck")})
        decks_loc = ["Todos"] + decks_agenda_existentes
        feitos_rev_hoje = 0
        feitos_new_hoje = 0
        lim_rev_cfg = int(cfg.get("anki_limite_revisoes", 60))
        lim_new_cfg = int(cfg.get("anki_limite_novos", 15))
        deck_alvo_seq = st.session_state.anki_agenda_deck_filtro

        if modo_estudo.startswith("📅"):
            ok_loc, _ = anki_sync.check_anki_connection(url=anki_url_ativa)
            if ok_loc:
                decks_loc = ["Todos"] + sorted(set(anki_sync.get_anki_decks(url=anki_url_ativa) + decks_agenda_existentes))

            def _eh_card_novo(c_obj: dict) -> bool:
                if c_obj.get("type") is not None:
                    return int(c_obj.get("type") or 0) == 0
                return int(c_obj.get("reps") or 0) == 0 and int(c_obj.get("interval") or 0) == 0

            # 1) Barra ÚNICA compacta no topo: Seletor do Baralho + Atualizar Nuvem
            if st.session_state.anki_agenda_hoje:
                respondidos_ids = {r.get("card_id") for r in pend_resp if r.get("card_id") is not None}
                contagem_decks_rev: dict[str, int] = {}
                contagem_decks_new: dict[str, int] = {}
                for _c in st.session_state.anki_agenda_hoje:
                    if _c.get("card_id") not in respondidos_ids:
                        _dk = _c.get("deck", "Anki")
                        if _eh_card_novo(_c):
                            contagem_decks_new[_dk] = contagem_decks_new.get(_dk, 0) + 1
                        else:
                            contagem_decks_rev[_dk] = contagem_decks_rev.get(_dk, 0) + 1

                todos_decks_agenda = sorted(set(list(contagem_decks_rev.keys()) + list(contagem_decks_new.keys()) + [c.get("deck", "Anki") for c in st.session_state.anki_agenda_hoje]))
                opcoes_decks_fila = ["Todos os Baralhos"] + todos_decks_agenda
                if st.session_state.anki_agenda_deck_filtro not in opcoes_decks_fila:
                    st.session_state.anki_agenda_deck_filtro = "Todos os Baralhos"

                def _fmt_deck_fila(dk_nome: str) -> str:
                    if dk_nome == "Todos os Baralhos":
                        tot_r = sum(contagem_decks_rev.values())
                        tot_n = sum(contagem_decks_new.values())
                        return f"📚 Todos ({tot_r} rev • {tot_n} novos)"
                    r_cnt = contagem_decks_rev.get(dk_nome, 0)
                    n_cnt = contagem_decks_new.get(dk_nome, 0)
                    return f"🗂️ {dk_nome} ({r_cnt} rev • {n_cnt} novos)"

                sf1, sf2 = st.columns([3.0, 1.0])
                novo_deck_filtro = sf1.selectbox(
                    "Baralho em estudo",
                    opcoes_decks_fila,
                    index=opcoes_decks_fila.index(st.session_state.anki_agenda_deck_filtro),
                    format_func=_fmt_deck_fila,
                    label_visibility="collapsed",
                    key="sel_deck_estudo_seq",
                )
                if novo_deck_filtro != st.session_state.anki_agenda_deck_filtro:
                    st.session_state.anki_agenda_deck_filtro = novo_deck_filtro
                    st.session_state.anki_agenda_idx = 0
                    st.session_state.estudo_revelado = False
                    st.session_state.estudo_explicacao = ""
                    st.session_state.estudo_enriquecido = []
                    st.rerun()
                if sf2.button("🔄 Nuvem", use_container_width=True, key="btn_pull_cloud_top", help="Recarregar agenda/respostas da nuvem"):
                    with st.spinner("Atualizando da nuvem..."):
                        dados_rem = anki_sync.carregar_dados_nuvem(json.loads(json.dumps(DADOS_PADRAO)))
                        ac_rem = dados_rem.get("anki_cloud") or {}
                        dados["anki_cloud"] = {
                            "agenda_hoje": ac_rem.get("agenda_hoje", []),
                            "agenda_data": ac_rem.get("agenda_data", ""),
                            "agenda_idx": int(ac_rem.get("agenda_idx", 0) or 0),
                            "respostas_pendentes": ac_rem.get("respostas_pendentes", []),
                            "edicoes_pendentes": ac_rem.get("edicoes_pendentes", []),
                            "novos_pendentes": ac_rem.get("novos_pendentes", []),
                        }
                        st.session_state.anki_agenda_hoje = dados["anki_cloud"]["agenda_hoje"]
                        st.session_state.anki_agenda_idx = dados["anki_cloud"]["agenda_idx"]
                        st.session_state.anki_respostas_pendentes = dados["anki_cloud"]["respostas_pendentes"]
                        st.session_state.anki_edicoes_pendentes = dados["anki_cloud"]["edicoes_pendentes"]
                        st.session_state.anki_novos_pendentes = dados["anki_cloud"]["novos_pendentes"]
                    st.rerun()

            respondidos_ids_set = {r.get("card_id") for r in pend_resp if r.get("card_id") is not None}
            deck_alvo_seq = st.session_state.anki_agenda_deck_filtro

            # Calcula quantas revisões e novos já foram feitos hoje neste baralho para respeitar a meta diária
            hoje_iso_lim = date.today().isoformat()
            feitos_rev_hoje = sum(
                1 for r in pend_resp
                if (r.get("data") in (None, "", hoje_iso_lim))
                and not r.get("eh_novo", False)
                and (deck_alvo_seq == "Todos os Baralhos" or r.get("deck") == deck_alvo_seq)
            )
            feitos_new_hoje = sum(
                1 for r in pend_resp
                if (r.get("data") in (None, "", hoje_iso_lim))
                and r.get("eh_novo", False)
                and (deck_alvo_seq == "Todos os Baralhos" or r.get("deck") == deck_alvo_seq)
            )

            lim_dk_sel = cfg.get("anki_limites_por_deck", {}).get(deck_alvo_seq, {})
            lim_rev_cfg = int(lim_dk_sel.get("rev", cfg.get("anki_limite_revisoes", 60)))
            lim_new_cfg = int(lim_dk_sel.get("new", cfg.get("anki_limite_novos", 15)))
            ord_sel_cfg = cfg.get("anki_ordem_estudo", "Menor intervalo primeiro (Priorizar frágeis)")

            candidatos_deck = [
                c for c in st.session_state.anki_agenda_hoje
                if c.get("card_id") not in respondidos_ids_set
                and (deck_alvo_seq == "Todos os Baralhos" or c.get("deck") == deck_alvo_seq)
            ]

            revs_cand = [c for c in candidatos_deck if not _eh_card_novo(c)]
            news_cand = [c for c in candidatos_deck if _eh_card_novo(c)]

            if ord_sel_cfg.startswith("Menor intervalo"):
                revs_cand.sort(key=lambda x: (int(x.get("interval") or 0), -int(x.get("lapses") or 0)))
            elif ord_sel_cfg.startswith("Mais erros"):
                revs_cand.sort(key=lambda x: (-int(x.get("lapses") or 0), int(x.get("interval") or 0)))

            cota_rev = max(0, lim_rev_cfg - feitos_rev_hoje) if lim_rev_cfg > 0 else len(revs_cand)
            cota_new = max(0, lim_new_cfg - feitos_new_hoje)

            revs_meta = revs_cand[:cota_rev]
            news_meta = news_cand[:cota_new]

            if ord_sel_cfg.startswith("Novos primeiro"):
                fila = news_meta + revs_meta
            elif ord_sel_cfg.startswith("Misturar"):
                fila = []
                max_len = max(len(revs_meta), len(news_meta))
                for _i in range(max_len):
                    if _i < len(revs_meta):
                        fila.append(revs_meta[_i])
                    if _i < len(news_meta):
                        fila.append(news_meta[_i])
            elif ord_sel_cfg.startswith("Ordem original"):
                set_meta_ids = {id(x) for x in (revs_meta + news_meta)}
                fila = [c for c in candidatos_deck if id(c) in set_meta_ids]
            else:
                fila = revs_meta + news_meta

            # 2) HUD Gamificado Compacto (Streak + XP + Barra de Meta do Baralho + Sync badge)
            if st.session_state.anki_agenda_hoje:
                hoje_s_hud = date.today().isoformat()
                feitas_total_hoje = int(dados.get("historico_revisoes", {}).get(hoje_s_hud, 0) or 0)
                xp_hoje = feitas_total_hoje * 10
                streak_d = srs_engine.calcular_streak(dados.get("historico_revisoes", {}))
                feitos_baralho = feitos_rev_hoje + feitos_new_hoje
                meta_baralho_tot = max(1, feitos_baralho + len(fila))
                pct_meta_bar = min(100, int(round(feitos_baralho / meta_baralho_tot * 100)))
                hud_bg = "#131C2E" if site_escuro else "#FFFFFF"
                hud_bd = "#26344B" if site_escuro else "#E2E8F0"
                hud_fg = "#F1F5F9" if site_escuro else "#0F172A"
                hud_mt = "#94A3B8" if site_escuro else "#64748B"
                hud_tk = "#1E293B" if site_escuro else "#E2E8F0"
                sync_pill = (
                    f'<span style="background:rgba(16,185,129,0.16);color:#10B981;padding:2px 8px;border-radius:999px;font-weight:700;font-size:11px;">☁️ {total_fila_cloud} p/ sync</span>'
                    if total_fila_cloud > 0
                    else ""
                )
                st.markdown(
                    f'<div style="background:{hud_bg};border:1px solid {hud_bd};border-radius:14px;padding:10px 13px;margin:2px 0 8px 0;">'
                    f'<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;font-size:12px;color:{hud_fg};">'
                    f'<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">'
                    f'<span style="font-weight:800;">🔥 {streak_d}d</span>'
                    f'<span style="background:rgba(245,158,11,0.16);color:#F59E0B;padding:2px 8px;border-radius:999px;font-weight:800;font-size:11px;">⚡ {xp_hoje} XP</span>'
                    f'{sync_pill}'
                    f'</div>'
                    f'<span style="font-weight:700;color:{hud_mt};">🎯 {feitos_baralho}/{meta_baralho_tot} ({pct_meta_bar}%) • {len(fila)} restante(s)</span>'
                    f'</div>'
                    f'<div style="height:6px;background:{hud_tk};border-radius:999px;overflow:hidden;margin-top:7px;">'
                    f'<div style="height:100%;width:{pct_meta_bar}%;background:linear-gradient(90deg,{cor_accent},#10B981);border-radius:999px;transition:width 0.3s;"></div>'
                    f'</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )

            usando_agenda_anki = True
            idx_key = "anki_agenda_idx"
            if st.session_state.get("_anki_focus_card_id") is not None and fila:
                _fcid = st.session_state.pop("_anki_focus_card_id", None)
                for _fi, _fc in enumerate(fila):
                    if _fc.get("card_id") == _fcid:
                        st.session_state[idx_key] = _fi
                        break
        else:
            todas_tags_srs = sorted({t for item in indice_acervo for t in item["tags"]})
            col_f1, col_f2, col_f3 = st.columns([1.2, 1.5, 1])
            tag_sel = col_f1.selectbox("Filtrar por Tag", ["Todas"] + todas_tags_srs, key="srs_tag")
            busca_srs = col_f2.text_input("Buscar no card", placeholder="Ex: sepse, pré-eclâmpsia, rim, ATLS...", key="srs_busca")
            apenas_pend = col_f3.checkbox("Apenas pendentes hoje", value=True, key="srs_pend")

            fila = srs_engine.montar_fila_estudo(
                acervo, dados["srs"], filtro_tag=tag_sel, busca=busca_srs, apenas_pendentes=apenas_pend, limite=50, indice=indice_acervo
            )
            usando_agenda_anki = False
            idx_key = "estudo_idx"

        pode_desfazer = bool(st.session_state.anki_undo_stack) or (usando_agenda_anki and bool(anki_cloud.get("respostas_pendentes")))

        def _desfazer_ultima_acao():
            if st.session_state.anki_undo_stack:
                acao_u = st.session_state.anki_undo_stack.pop()
                tipo_u = acao_u.get("tipo")
                if tipo_u == "agenda":
                    cid_u = acao_u.get("card_id")
                    for _ri in range(len(anki_cloud["respostas_pendentes"]) - 1, -1, -1):
                        if anki_cloud["respostas_pendentes"][_ri].get("card_id") == cid_u:
                            anki_cloud["respostas_pendentes"].pop(_ri)
                            break
                    st.session_state.anki_respostas_pendentes = anki_cloud["respostas_pendentes"]
                    h_dt = acao_u.get("hoje")
                    if h_dt and dados["historico_revisoes"].get(h_dt, 0) > 0:
                        dados["historico_revisoes"][h_dt] -= 1
                    if acao_u.get("deck_filtro"):
                        st.session_state.anki_agenda_deck_filtro = acao_u["deck_filtro"]
                    st.session_state["_anki_focus_card_id"] = cid_u
                    salvar_dados(dados)
                elif tipo_u == "skip_agenda":
                    st.session_state[idx_key] = max(0, int(acao_u.get("idx_antes", 0)))
                elif tipo_u == "srs_local":
                    cid_l = acao_u.get("cid")
                    st_ant = acao_u.get("st_card_antes")
                    if st_ant:
                        dados["srs"][cid_l] = st_ant
                    else:
                        dados["srs"].pop(cid_l, None)
                    h_dt = acao_u.get("hoje")
                    if h_dt and dados["historico_revisoes"].get(h_dt, 0) > 0:
                        dados["historico_revisoes"][h_dt] -= 1
                    st.session_state[idx_key] = max(0, int(acao_u.get("idx_antes", 0)))
                    salvar_dados(dados)
            elif usando_agenda_anki and anki_cloud.get("respostas_pendentes"):
                ult_r = anki_cloud["respostas_pendentes"].pop()
                st.session_state.anki_respostas_pendentes = anki_cloud["respostas_pendentes"]
                h_dt = ult_r.get("data") or date.today().isoformat()
                if dados["historico_revisoes"].get(h_dt, 0) > 0:
                    dados["historico_revisoes"][h_dt] -= 1
                st.session_state["_anki_focus_card_id"] = ult_r.get("card_id")
                salvar_dados(dados)
            st.session_state.estudo_revelado = False
            st.session_state.estudo_explicacao = ""
            st.session_state.estudo_enriquecido = []
            st.rerun()

        if not fila:
            if usando_agenda_anki:
                if st.session_state.anki_agenda_hoje:
                    st.success(f"🎉 Todos os cards do baralho **{st.session_state.anki_agenda_deck_filtro}** já foram respondidos nesta sessão! Selecione outro baralho acima ou clique em **🚀 Sincronizar Tudo**.")
                    if pode_desfazer and st.button("↩️ Desfazer Última Resposta", key="undo_empty_fila"):
                        _desfazer_ultima_acao()
                else:
                    st.info("Clique em **📥 Puxar Agenda do Anki** acima para carregar e responder os seus cards devidos hoje aqui no site!")
            else:
                st.success("🎉 Parabéns! Nenhum card pendente para esse filtro hoje.")
                if pode_desfazer and st.button("↩️ Desfazer Última Resposta", key="undo_empty_srs"):
                    _desfazer_ultima_acao()
        elif usando_agenda_anki and st.session_state[idx_key] >= len(fila):
            st.session_state[idx_key] = 0
            st.rerun()
        else:
            idx = st.session_state[idx_key] if usando_agenda_anki else (st.session_state[idx_key] % len(fila))
            card_atual = fila[idx]
            cid = srs_engine.card_id(card_atual)
            st_card = dados["srs"].get(cid, {})
            tags_card = srs_engine.normalizar_tags(card_atual.get("tags", []))
            lf_c = len(srs_engine.texto_plano_card(card_atual.get("frente", "")))
            lv_c = len(srs_engine.texto_plano_card(card_atual.get("verso", "")))

            def _atualizar_card_na_agenda(novos_campos: dict):
                alvo_cid = card_atual.get("card_id")
                for _item in st.session_state.anki_agenda_hoje:
                    if (alvo_cid is not None and _item.get("card_id") == alvo_cid) or (_item is card_atual):
                        _item.update(novos_campos)
                anki_cloud["agenda_hoje"] = st.session_state.anki_agenda_hoje
                salvar_dados(dados)

            if usando_agenda_anki:
                tags_preview = ", ".join(tags_card[:4]) + ("..." if len(tags_card) > 4 else "") if tags_card else "sem tags"
                st.caption(
                    f"📅 Agenda Hoje: **Card {idx + 1} de {len(fila)}** • Baralho: `{card_atual.get('deck', 'Anki')}` "
                    f"• Intervalo: **{card_atual.get('interval', 0)}d** • Reps: {card_atual.get('reps', 0)} • Lapses: {card_atual.get('lapses', 0)} "
                    f"• Tags: `{tags_preview}` • {lf_c}F + {lv_c}V ch"
                )
            else:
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
            st.components.v1.html(
                """<script>
                (function() {
                    const doc = window.parent.document;
                    if (window.parent.__resOsKeyHandler) {
                        doc.removeEventListener('keydown', window.parent.__resOsKeyHandler);
                    }
                    window.parent.__resOsKeyHandler = function(e) {
                        const tag = (e.target && e.target.tagName) ? e.target.tagName.toUpperCase() : '';
                        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (e.target && e.target.isContentEditable)) return;
                        if (e.ctrlKey || e.metaKey || e.altKey) return;
                        const clickBtn = (needle) => {
                            const btns = Array.from(doc.querySelectorAll('button'));
                            const alvo = btns.find(b => !b.disabled && (b.innerText || '').includes(needle));
                            if (alvo) { e.preventDefault(); alvo.click(); return true; }
                            return false;
                        };
                        if (e.code === 'Space') { clickBtn('Mostrar Verso'); }
                        else if (e.key === '1') { clickBtn('Errei'); }
                        else if (e.key === '2') { clickBtn('Difícil'); }
                        else if (e.key === '3') { clickBtn('Bom'); }
                        else if (e.key === '4') { clickBtn('Fácil'); }
                        else if (e.key === 'z' || e.key === 'Z') { clickBtn('Desfazer'); }
                    };
                    doc.addEventListener('keydown', window.parent.__resOsKeyHandler);
                })();
                </script>""",
                height=0,
                width=0,
            )

            if not st.session_state.estudo_revelado:
                col_rev, col_skip, col_undo = st.columns([1.4, 0.8, 0.9])
                if col_rev.button("👁️ Mostrar Verso", type="primary", use_container_width=True):
                    st.session_state.estudo_revelado = True
                    st.rerun()
                if col_skip.button("⏭️ Pular", use_container_width=True):
                    st.session_state.anki_undo_stack.append({"tipo": "skip_agenda", "idx_antes": idx})
                    st.session_state.anki_undo_stack = st.session_state.anki_undo_stack[-20:]
                    st.session_state[idx_key] += 1
                    st.session_state.estudo_explicacao = ""
                    st.session_state.estudo_enriquecido = []
                    st.rerun()
                if col_undo.button("↩️ Desfazer", use_container_width=True, disabled=not pode_desfazer, key="undo_btn_front"):
                    _desfazer_ultima_acao()
            else:
                b1, b2, b3, b4 = st.columns(4)
                nxt = card_atual.get("next_reviews") or []
                l1 = f"🔴 Errei ({nxt[0]})" if len(nxt) >= 1 else "🔴 Errei (1d)"
                l2 = f"🟠 Difícil ({nxt[1]})" if len(nxt) >= 2 else "🟠 Difícil"
                l3 = f"🟢 Bom ({nxt[2]})" if len(nxt) >= 3 else "🟢 Bom"
                l4 = f"🔵 Fácil ({nxt[3]})" if len(nxt) >= 4 else "🔵 Fácil"

                def _avaliar(q: int):
                    hoje_s = date.today().isoformat()
                    dados["historico_revisoes"][hoje_s] = dados["historico_revisoes"].get(hoje_s, 0) + 1
                    if usando_agenda_anki and card_atual.get("card_id") is not None:
                        eh_new_ans = (
                            int(card_atual.get("type") or 0) == 0
                            if card_atual.get("type") is not None
                            else (int(card_atual.get("reps") or 0) == 0 and int(card_atual.get("interval") or 0) == 0)
                        )
                        st.session_state.anki_undo_stack.append({
                            "tipo": "agenda",
                            "card_id": card_atual["card_id"],
                            "hoje": hoje_s,
                            "deck_filtro": st.session_state.anki_agenda_deck_filtro,
                        })
                        st.session_state.anki_undo_stack = st.session_state.anki_undo_stack[-20:]
                        anki_cloud["respostas_pendentes"].append({
                            "card_id": card_atual["card_id"],
                            "ease": q,
                            "deck": card_atual.get("deck", "Anki"),
                            "eh_novo": eh_new_ans,
                            "frente": srs_engine.texto_plano_card(card_atual.get("frente", ""))[:70],
                            "data": hoje_s,
                        })
                        st.session_state.anki_respostas_pendentes = anki_cloud["respostas_pendentes"]
                        anki_cloud["agenda_idx"] = 0
                        salvar_dados(dados)
                        st.session_state[idx_key] = 0
                    else:
                        st.session_state.anki_undo_stack.append({
                            "tipo": "srs_local",
                            "cid": cid,
                            "st_card_antes": dict(st_card) if st_card else {},
                            "idx_antes": st.session_state[idx_key],
                            "hoje": hoje_s,
                        })
                        st.session_state.anki_undo_stack = st.session_state.anki_undo_stack[-20:]
                        dados["srs"][cid] = srs_engine.calcular_sm2(st_card, q)
                        salvar_dados(dados)
                        st.session_state[idx_key] += 1
                    st.session_state.estudo_revelado = False
                    st.session_state.estudo_explicacao = ""
                    st.session_state.estudo_enriquecido = []
                    st.rerun()

                if b1.button(l1, use_container_width=True):
                    _avaliar(1)
                if b2.button(l2, use_container_width=True):
                    _avaliar(2)
                if b3.button(l3, type="primary", use_container_width=True):
                    _avaliar(3)
                if b4.button(l4, use_container_width=True):
                    _avaliar(4)

                st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)
                ia1, ia2, ia3 = st.columns([1.15, 1.25, 0.75])
                _explicar_clicado = ia1.button("🤖 Explicar Raciocínio", use_container_width=True)
                if ia2.button("♻️ Otimizar Este Card (V6)", use_container_width=True):
                    if not api_key:
                        st.warning("Configure a Chave Gemini API na barra lateral.")
                    else:
                        try:
                            with st.spinner(f"Otimizando card no Padrão V6 ({_label_motor_ativo})..."):
                                gc_srs = ai_engine.otimizar_card_unico_ia(
                                    api_key, card_atual, modelo=modelo_ia
                                )
                                st.session_state.estudo_enriquecido = [gc_srs] if gc_srs else []
                        except Exception as e:
                            st.error(f"Erro na IA: {e}")
                if ia3.button("↩️ Desfazer", use_container_width=True, disabled=not pode_desfazer, key="undo_btn_back"):
                    _desfazer_ultima_acao()

                if _explicar_clicado:
                    if not api_key:
                        st.warning("Configure a Chave Gemini API na barra lateral.")
                    else:
                        try:
                            with st.container(border=True):
                                st.session_state.estudo_explicacao = st.write_stream(
                                    ai_engine.explicar_card_stream_ia(
                                        api_key, card_atual.get("frente", ""), card_atual.get("verso", ""), modelo=modelo_ia
                                    )
                                )
                                _met_ex = ai_engine.obter_metricas_ultima_chamada()
                                st.caption(
                                    f"⚡ `{_met_ex['modelo']}` • 1º token em {_met_ex['ttft_s']:.1f}s • Total {_met_ex['total_s']:.1f}s"
                                )
                        except Exception as e:
                            st.error(f"Erro na IA: {e}")
                elif st.session_state.estudo_explicacao:
                    with st.container(border=True):
                        st.markdown(st.session_state.estudo_explicacao)

                if st.session_state.estudo_enriquecido:
                    opt_card = st.session_state.estudo_enriquecido[0]
                    with st.container(border=True):
                        st.markdown("#### ♻️ Novo Card V6 Pronto (Zero Duplicatas)")
                        _met_op = ai_engine.obter_metricas_ultima_chamada()
                        if _met_op.get("modelo"):
                            st.caption(
                                f"⚡ Gerado em {_met_op['total_s']:.1f}s com `{_met_op['modelo']}` (Chave #{_met_op['chave_idx']}) • Fiel às referências do original"
                            )
                        c_opt1, c_opt2 = st.columns([1.6, 1.0]) if ok_loc else (st.container(), None)
                        if c_opt1.button("💾 Aplicar & Enfileirar p/ Anki", key="rep_queue_mob_srs", type="primary", use_container_width=True, help="Atualiza este card agora e salva na fila da nuvem para gravar no Anki em 1 clique"):
                            if opt_card.get("note_id"):
                                anki_cloud["edicoes_pendentes"] = [
                                    e for e in anki_cloud["edicoes_pendentes"] if not (e.get("tipo", "fields") == "fields" and e.get("note_id") == opt_card["note_id"])
                                ] + [{
                                    "tipo": "fields",
                                    "note_id": opt_card["note_id"],
                                    "frente": opt_card["frente"],
                                    "verso": opt_card["verso"],
                                }]
                                st.session_state.anki_edicoes_pendentes = anki_cloud["edicoes_pendentes"]
                            if usando_agenda_anki:
                                _atualizar_card_na_agenda({"frente": opt_card["frente"], "verso": opt_card["verso"]})
                            else:
                                salvar_dados(dados)
                            substituir_cards_no_acervo_site(st.session_state.estudo_enriquecido)
                            st.session_state.estudo_enriquecido = []
                            st.success("✅ Card atualizado aqui e salvo na fila do Anki!")
                            st.rerun()

                        if ok_loc and c_opt2 is not None and opt_card.get("note_id"):
                            if c_opt2.button("⚡ Gravar no Anki Agora", key="rep_anki_dir_srs", use_container_width=True):
                                try:
                                    res_ed_now = anki_sync.aplicar_edicoes_anki([opt_card], url=anki_url_ativa)
                                    if res_ed_now["atualizados"] > 0:
                                        if usando_agenda_anki:
                                            _atualizar_card_na_agenda({"frente": opt_card["frente"], "verso": opt_card["verso"]})
                                        st.success("♻️ Card atualizado NO LUGAR diretamente no Anki!")
                                        st.session_state.estudo_enriquecido = []
                                        st.rerun()
                                    else:
                                        st.warning("Nota não localizada no Anki.")
                                except Exception as e:
                                    st.warning(f"Use **💾 Aplicar & Enfileirar p/ Anki** ({e}).")

                        # Preview nativo responsivo (sem iframe cortado no celular!) com seleção por mouse
                        f_new_h = srs_engine.renderizar_conteudo_card_html(opt_card.get("frente", ""), revelar=True)
                        v_new_h = srs_engine.renderizar_conteudo_card_html(opt_card.get("verso", ""), revelar=True)
                        cls_new = "flashcard-box-dark" if modo_escuro_cards else "flashcard-box"
                        lbl_t_srs = "🎯 Trecho selecionado neste card refeito"
                        lbl_c_srs = "✏️ Pedir ajuste à IA neste card refeito"
                        st.markdown(
                            f'<div class="{cls_new} res-selectable-card" data-trecho-label="{lbl_t_srs}" data-comment-label="{lbl_c_srs}">'
                            f'<div class="flashcard-badge">✨ NOVO PADRÃO V6 • selecione qualquer texto com o mouse</div>'
                            f'<div class="flashcard-front">{f_new_h}</div>'
                            f'<div class="flashcard-back">{v_new_h}</div>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )
                        # Pedir à IA para alterar/refinar algo neste card já refeito!
                        trecho_ref_srs = st.text_input(
                            lbl_t_srs,
                            placeholder="Arraste o mouse sobre qualquer linha do card acima e clique em '📌 Comentar este trecho' (opcional)",
                            key=f"srs_ref_trecho_{card_atual.get('card_id', cid)}",
                        )
                        inst_ref_srs = st.text_input(
                            lbl_c_srs,
                            placeholder="Ex: Mantenha a ref. do DSM-5, corrija a dose, use fluxograma curto...",
                            key=f"srs_ref_opt_in_{card_atual.get('card_id', cid)}",
                        )
                        salvar_pref_perm = st.checkbox(
                            "💾 Memorizar este ajuste nas minhas Preferências Permanentes da IA",
                            value=False,
                            key=f"srs_mem_pref_{card_atual.get('card_id', cid)}",
                            help="Salva esta preferência para futuros cards (com backup automático p/ desfazer em Aparência & Sistema).",
                        )
                        rf1, rf2 = st.columns([1.7, 0.9])
                        if rf1.button("✨ Refinar Card Refeito com IA", key=f"srs_ref_opt_btn_{card_atual.get('card_id', cid)}", use_container_width=True):
                            if not api_key:
                                st.warning("Configure a Chave Gemini API na barra lateral.")
                            elif not inst_ref_srs.strip():
                                st.warning("Digite o que deseja alterar no card refeito.")
                            else:
                                try:
                                    if salvar_pref_perm:
                                        _salvar_snapshot_ia_perfil(f"Regra rápida: {inst_ref_srs.strip()[:40]}")
                                        if inst_ref_srs.strip() not in ia_perfil["regras_rapidas"]:
                                            ia_perfil["regras_rapidas"].append(inst_ref_srs.strip())
                                        ia_perfil["ativo"] = True
                                        ai_engine.definir_preferencias_dinamicas_ia(ia_perfil)
                                        salvar_dados(dados)
                                    with st.spinner("Aplicando seu ajuste cirúrgico no card..."):
                                        nf_r, nv_r = ai_engine.refinar_card_individual_ia(
                                            api_key,
                                            opt_card.get("frente", ""),
                                            opt_card.get("verso", ""),
                                            inst_ref_srs.strip(),
                                            modelo=modelo_ia,
                                            trecho_alvo=trecho_ref_srs.strip(),
                                        )
                                        st.session_state.estudo_enriquecido[0]["frente"] = nf_r
                                        st.session_state.estudo_enriquecido[0]["verso"] = nv_r
                                        st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao refinar: {e}")
                        if rf2.button("🗑️ Descartar", key=f"srs_disc_opt_{card_atual.get('card_id', cid)}", use_container_width=True):
                            st.session_state.estudo_enriquecido = []
                            st.rerun()

                        with st.expander("🔍 Comparar Antes vs. Depois", expanded=False):
                            anki_bridge.renderizar_comparativo_reciclagem(
                                st.session_state.estudo_enriquecido, modo_escuro=modo_escuro_cards, altura=420
                            )

            # Inspetor & Controles Oficiais do Anki (Tags, Baralho, Editar Texto, Suspender & Metadados)
            if usando_agenda_anki:
                with st.expander("🛠️ Controles Oficiais do Card Anki (Tags, Baralho, Editar & Info)", expanded=False):
                    ease_pct = f"{round(float(card_atual.get('factor', 0) or 0) / 10)}%" if card_atual.get("factor") else "—"
                    st.markdown(
                        f"**Card ID:** `{card_atual.get('card_id', '—')}` • **Note ID:** `{card_atual.get('note_id', '—')}` • "
                        f"**Modelo:** `{card_atual.get('model') or 'Básico'}` • **Facilidade (Ease):** `{ease_pct}` • "
                        f"**Intervalo:** `{card_atual.get('interval', 0)}d` • **Reps/Lapses:** `{card_atual.get('reps', 0)} / {card_atual.get('lapses', 0)}`"
                    )

                    col_tg, col_dk = st.columns(2)
                    with col_tg:
                        tags_str_atual = " ".join(tags_card)
                        tags_novas_in = st.text_input(
                            "🏷️ Tags da Nota (separadas por espaço)",
                            value=tags_str_atual,
                            key=f"ctrl_tags_{card_atual.get('card_id')}",
                        )
                        tg_b1, tg_b2 = st.columns(2)
                        novas_t_list = srs_engine.normalizar_tags(tags_novas_in)
                        add_t_list = [t for t in novas_t_list if t not in tags_card]
                        rem_t_list = [t for t in tags_card if t not in novas_t_list]
                        if tg_b1.button("📱 Enfileirar Tags", key=f"q_tags_{card_atual.get('card_id')}", use_container_width=True):
                            if card_atual.get("note_id") and (add_t_list or rem_t_list):
                                anki_cloud["edicoes_pendentes"].append({
                                    "tipo": "tags",
                                    "note_id": card_atual["note_id"],
                                    "add_tags": add_t_list,
                                    "remove_tags": rem_t_list,
                                })
                                st.session_state.anki_edicoes_pendentes = anki_cloud["edicoes_pendentes"]
                                _atualizar_card_na_agenda({"tags": novas_t_list})
                                st.success("☁️ Tags atualizadas na fila para sincronizar com o Anki!")
                                st.rerun()
                        if tg_b2.button("⚡ Aplicar Tags Agora", key=f"d_tags_{card_atual.get('card_id')}", use_container_width=True):
                            if card_atual.get("note_id") and (add_t_list or rem_t_list):
                                try:
                                    r_tg = anki_sync.aplicar_edicoes_anki([{
                                        "tipo": "tags",
                                        "note_id": card_atual["note_id"],
                                        "add_tags": add_t_list,
                                        "remove_tags": rem_t_list,
                                    }], url=anki_url_ativa)
                                    if r_tg["atualizados"] > 0:
                                        _atualizar_card_na_agenda({"tags": novas_t_list})
                                        st.success("✅ Tags aplicadas diretamente no Anki!")
                                        st.rerun()
                                except Exception as e:
                                    st.warning(f"Anki offline ({e}). Use **📱 Enfileirar Tags**!")

                    with col_dk:
                        decks_dest_opts = sorted(set((decks_loc if ok_loc else []) + decks_agenda_existentes + [card_atual.get("deck", "Anki")]))
                        decks_dest_opts = [d for d in decks_dest_opts if d != "Todos"] or [card_atual.get("deck", "Anki")]
                        dk_atual = card_atual.get("deck", "Anki")
                        dk_sel_novo = st.selectbox(
                            "📂 Mover Card para Baralho",
                            decks_dest_opts,
                            index=decks_dest_opts.index(dk_atual) if dk_atual in decks_dest_opts else 0,
                            key=f"ctrl_deck_{card_atual.get('card_id')}",
                        )
                        dk_custom = st.text_input("Ou digite outro baralho (ex: MED::Cardio)", value="", key=f"ctrl_dk_cust_{card_atual.get('card_id')}")
                        dk_destino_final = dk_custom.strip() or dk_sel_novo
                        dk_b1, dk_b2 = st.columns(2)
                        if dk_b1.button("📱 Enfileirar Baralho", key=f"q_dk_{card_atual.get('card_id')}", use_container_width=True):
                            if card_atual.get("card_id") and dk_destino_final != dk_atual:
                                anki_cloud["edicoes_pendentes"].append({
                                    "tipo": "deck",
                                    "card_id": card_atual["card_id"],
                                    "deck": dk_destino_final,
                                })
                                st.session_state.anki_edicoes_pendentes = anki_cloud["edicoes_pendentes"]
                                _atualizar_card_na_agenda({"deck": dk_destino_final, "origem": f"Agenda Anki ({dk_destino_final})"})
                                st.success(f"☁️ Mudança para `{dk_destino_final}` enfileirada!")
                                st.rerun()
                        if dk_b2.button("⚡ Mover Agora", key=f"d_dk_{card_atual.get('card_id')}", use_container_width=True):
                            if card_atual.get("card_id") and dk_destino_final != dk_atual:
                                try:
                                    r_dk = anki_sync.aplicar_edicoes_anki([{
                                        "tipo": "deck",
                                        "card_id": card_atual["card_id"],
                                        "deck": dk_destino_final,
                                    }], url=anki_url_ativa)
                                    if r_dk["atualizados"] > 0:
                                        _atualizar_card_na_agenda({"deck": dk_destino_final, "origem": f"Agenda Anki ({dk_destino_final})"})
                                        st.success(f"✅ Card movido para `{dk_destino_final}` no Anki!")
                                        st.rerun()
                                except Exception as e:
                                    st.warning(f"Anki offline ({e}). Use **📱 Enfileirar Baralho**!")

                    st.markdown("---")
                    ed_frente_man = st.text_area("✏️ Editar Frente (HTML)", value=card_atual.get("frente", ""), height=90, key=f"ctrl_f_{card_atual.get('card_id')}")
                    ed_verso_man = st.text_area("✏️ Editar Verso (HTML)", value=card_atual.get("verso", ""), height=140, key=f"ctrl_v_{card_atual.get('card_id')}")
                    man_c1, man_c2, man_c3 = st.columns(3)
                    if man_c1.button("📱 Enfileirar Edição Manual", key=f"q_man_{card_atual.get('card_id')}", use_container_width=True):
                        if card_atual.get("note_id"):
                            anki_cloud["edicoes_pendentes"].append({
                                "tipo": "fields",
                                "note_id": card_atual["note_id"],
                                "frente": ed_frente_man,
                                "verso": ed_verso_man,
                                "marcar_v5": False,
                            })
                            st.session_state.anki_edicoes_pendentes = anki_cloud["edicoes_pendentes"]
                            _atualizar_card_na_agenda({"frente": ed_frente_man, "verso": ed_verso_man})
                            st.success("☁️ Edição manual salva na fila!")
                            st.rerun()
                    if man_c2.button("⚡ Salvar Direto no Anki", key=f"d_man_{card_atual.get('card_id')}", use_container_width=True):
                        if card_atual.get("note_id"):
                            try:
                                r_mn = anki_sync.aplicar_edicoes_anki([{
                                    "tipo": "fields",
                                    "note_id": card_atual["note_id"],
                                    "frente": ed_frente_man,
                                    "verso": ed_verso_man,
                                    "marcar_v5": False,
                                }], url=anki_url_ativa)
                                if r_mn["atualizados"] > 0:
                                    _atualizar_card_na_agenda({"frente": ed_frente_man, "verso": ed_verso_man})
                                    st.success("✅ Nota atualizada diretamente no Anki!")
                                    st.rerun()
                            except Exception as e:
                                st.warning(f"Anki offline ({e}). Use **📱 Enfileirar Edição Manual**!")
                    if man_c3.button("⏸️ Suspender Card no Anki", key=f"susp_{card_atual.get('card_id')}", use_container_width=True):
                        if card_atual.get("card_id"):
                            anki_cloud["edicoes_pendentes"].append({
                                "tipo": "suspend",
                                "card_id": card_atual["card_id"],
                                "suspender": True,
                            })
                            st.session_state.anki_edicoes_pendentes = anki_cloud["edicoes_pendentes"]
                            st.session_state.anki_agenda_hoje = [
                                c for c in st.session_state.anki_agenda_hoje if c.get("card_id") != card_atual["card_id"]
                            ]
                            anki_cloud["agenda_hoje"] = st.session_state.anki_agenda_hoje
                            salvar_dados(dados)
                            st.session_state.estudo_revelado = False
                            st.info("⏸️ Card suspenso na fila e removido da sessão de hoje.")
                            st.rerun()

        # Painéis de Sincronização & Configurações ficam ABAIXO do card para manter a leitura 100% limpa!
        if total_fila_cloud > 0:
            with st.expander(f"☁️ Sincronizar Fila com Anki ({total_fila_cloud} item(ns))", expanded=False):
                n_p = len(pend_resp)
                c_er = sum(1 for r in pend_resp if r.get("ease") == 1)
                c_di = sum(1 for r in pend_resp if r.get("ease") == 2)
                c_bo = sum(1 for r in pend_resp if r.get("ease") == 3)
                c_fa = sum(1 for r in pend_resp if r.get("ease") == 4)
                detalhes_fila = []
                if n_p:
                    detalhes_fila.append(f"**{n_p} resposta(s)** (🔴{c_er} 🟠{c_di} 🟢{c_bo} 🔵{c_fa})")
                if pend_ed:
                    detalhes_fila.append(f"**{len(pend_ed)} edição(ões) V5**")
                if pend_nov:
                    detalhes_fila.append(f"**{len(pend_nov)} card(s) novo(s)**")
                st.caption("📱 Salvo na nuvem automaticamente: " + " • ".join(detalhes_fila))

                sy1, sy2, sy3 = st.columns([1.8, 1.1, 0.8])
                fazer_web_sync = sy2.checkbox("☁️ Sync AnkiWeb junto", value=True, key="chk_web_sync_ans")
                if sy1.button(f"🚀 Sincronizar Tudo ({total_fila_cloud}) com Anki Agora", type="primary", use_container_width=True, key="btn_sync_ans_py"):
                    try:
                        with st.spinner("Sincronizando com o Anki..."):
                            res_s = anki_sync.sincronizar_fila_nuvem_anki(
                                respostas=pend_resp,
                                edicoes=pend_ed,
                                novos=pend_nov,
                                fazer_sync_web=fazer_web_sync,
                                url=anki_url_ativa,
                            )
                        tot_ok = res_s["respostas_ok"] + res_s["edicoes_ok"] + res_s["novos_ok"]
                        if tot_ok > 0:
                            anki_cloud["respostas_pendentes"] = []
                            anki_cloud["edicoes_pendentes"] = []
                            anki_cloud["novos_pendentes"] = []
                            st.session_state.anki_respostas_pendentes = []
                            st.session_state.anki_edicoes_pendentes = []
                            st.session_state.anki_novos_pendentes = []
                            salvar_dados(dados)
                            web_txt = " + AnkiWeb sincronizado!" if res_s["ankiweb_ok"] else ""
                            st.success(f"✅ Sincronizado: {res_s['respostas_ok']} resp., {res_s['edicoes_ok']} edições e {res_s['novos_ok']} novos{web_txt}")
                            st.rerun()
                        else:
                            st.warning("Nenhum item gravado. Verifique se o Anki Desktop está aberto.")
                    except Exception as e:
                        st.warning(f"Anki offline direto ({e}). Use o botão verde abaixo no PC ou sincronize depois!")
                if sy3.button("🧹 Limpar Fila", use_container_width=True, key="btn_clr_ans"):
                    anki_cloud["respostas_pendentes"] = []
                    anki_cloud["edicoes_pendentes"] = []
                    anki_cloud["novos_pendentes"] = []
                    st.session_state.anki_respostas_pendentes = []
                    st.session_state.anki_edicoes_pendentes = []
                    st.session_state.anki_novos_pendentes = []
                    salvar_dados(dados)
                    st.rerun()

                anki_bridge.render_anki_sync_answers_widget(
                    pend_resp,
                    widget_id="srs_ans_sync",
                    modo_escuro=site_escuro,
                    cor_destaque=cor_accent,
                    edicoes=pend_ed,
                    novos=pend_nov,
                    anki_url=anki_url_ativa,
                )

        with st.expander(
            "⚙️ Configurar Agenda, Limites Diários, Ordem & Fonte",
            expanded=(modo_estudo.startswith("📅") and not bool(st.session_state.anki_agenda_hoje)),
        ):
            novo_modo_est = st.radio(
                "Fonte dos cards",
                ["📅 Agenda de Hoje do Anki (Sincronizável)", "📚 Acervo do Site (SRS Local)"],
                index=0 if modo_estudo.startswith("📅") else 1,
                horizontal=True,
                key="srs_modo_fonte_cfg",
            )
            if novo_modo_est != modo_estudo:
                st.session_state["srs_modo_fonte"] = novo_modo_est
                st.rerun()

            if modo_estudo.startswith("📅"):
                ag1, ag2, ag3, ag4 = st.columns([1.3, 0.75, 1.15, 0.95])
                deck_ag = ag1.selectbox("Baralho do Anki (para puxar)", decks_loc, key="ag_deck_sel")
                inc_novos_ag = ag2.checkbox("Incluir novos", value=False, key="ag_inc_new")
                if ag3.button("📥 Puxar Agenda do Anki", type="primary", use_container_width=True, key="btn_pull_today_py"):
                    try:
                        with st.spinner("Buscando cards de hoje e salvando na nuvem..."):
                            cards_hoje = anki_sync.puxar_agenda_hoje_anki(
                                deck_name=deck_ag,
                                incluir_novos=inc_novos_ag,
                                limite=1500,
                                url=anki_url_ativa,
                            )
                        anki_cloud["agenda_hoje"] = cards_hoje
                        anki_cloud["agenda_data"] = date.today().isoformat()
                        anki_cloud["agenda_idx"] = 0
                        salvar_dados(dados)
                        st.session_state.anki_agenda_hoje = cards_hoje
                        st.session_state.anki_agenda_idx = 0
                        st.session_state.anki_agenda_deck_filtro = "Todos os Baralhos"
                        st.session_state.estudo_revelado = False
                        st.session_state.estudo_explicacao = ""
                        st.session_state.estudo_enriquecido = []
                        st.rerun()
                    except Exception as e:
                        st.warning(f"Anki não conectado direto ({e}). Use a opção pelo navegador abaixo.")

                if ag4.button("🔄 Atualizar da Nuvem", use_container_width=True, key="btn_pull_cloud_mob"):
                    with st.spinner("Sincronizando com a nuvem..."):
                        dados_rem = anki_sync.carregar_dados_nuvem(json.loads(json.dumps(DADOS_PADRAO)))
                        ac_rem = dados_rem.get("anki_cloud") or {}
                        dados["anki_cloud"] = {
                            "agenda_hoje": ac_rem.get("agenda_hoje", []),
                            "agenda_data": ac_rem.get("agenda_data", ""),
                            "agenda_idx": int(ac_rem.get("agenda_idx", 0) or 0),
                            "respostas_pendentes": ac_rem.get("respostas_pendentes", []),
                            "edicoes_pendentes": ac_rem.get("edicoes_pendentes", []),
                            "novos_pendentes": ac_rem.get("novos_pendentes", []),
                        }
                        st.session_state.anki_agenda_hoje = dados["anki_cloud"]["agenda_hoje"]
                        st.session_state.anki_agenda_idx = dados["anki_cloud"]["agenda_idx"]
                        st.session_state.anki_respostas_pendentes = dados["anki_cloud"]["respostas_pendentes"]
                        st.session_state.anki_edicoes_pendentes = dados["anki_cloud"]["edicoes_pendentes"]
                        st.session_state.anki_novos_pendentes = dados["anki_cloud"]["novos_pendentes"]
                    st.rerun()

                if st.session_state.anki_agenda_hoje:
                    lim_por_deck = cfg.setdefault("anki_limites_por_deck", {})
                    dk_cfg_key = st.session_state.anki_agenda_deck_filtro
                    lim_dk_atual = lim_por_deck.get(dk_cfg_key, {})
                    lim_rev_default = int(lim_dk_atual.get("rev", cfg.get("anki_limite_revisoes", 60)))
                    lim_new_default = int(lim_dk_atual.get("new", cfg.get("anki_limite_novos", 15)))
                    ord_opts = [
                        "Menor intervalo primeiro (Priorizar frágeis)",
                        "Revisões primeiro (Revisões → Novos)",
                        "Novos primeiro (Novos → Revisões)",
                        "Mais erros (Lapses) primeiro",
                        "Misturar Revisões e Novos",
                        "Ordem original do Anki",
                    ]
                    ord_atual = cfg.get("anki_ordem_estudo", ord_opts[0])
                    if ord_atual not in ord_opts:
                        ord_atual = ord_opts[0]

                    st.markdown("---")
                    st.caption(f"🎯 **Limites Diários & Ordem ({dk_cfg_key}):** (0 em Revisões = sem limite)")
                    lc1, lc2, lc3, lc4 = st.columns([0.9, 0.9, 1.6, 0.9])
                    in_lim_rev = lc1.number_input("Máx. Revisões/dia", min_value=0, max_value=500, step=5, value=lim_rev_default, key=f"lim_rev_{dk_cfg_key}")
                    in_lim_new = lc2.number_input("Máx. Novos/dia", min_value=0, max_value=200, step=5, value=lim_new_default, key=f"lim_new_{dk_cfg_key}")
                    in_ord_est = lc3.selectbox("Ordem de exibição", ord_opts, index=ord_opts.index(ord_atual), key="sel_ord_anki_est")
                    if lc4.button("💾 Salvar Meta", type="primary", use_container_width=True, key="btn_save_anki_lim"):
                        lim_por_deck[dk_cfg_key] = {"rev": int(in_lim_rev), "new": int(in_lim_new)}
                        if dk_cfg_key == "Todos os Baralhos":
                            cfg["anki_limite_revisoes"] = int(in_lim_rev)
                            cfg["anki_limite_novos"] = int(in_lim_new)
                        cfg["anki_ordem_estudo"] = in_ord_est
                        salvar_dados(dados)
                        st.session_state.anki_agenda_idx = 0
                        st.success("Metas diárias e ordem salvas!")
                        st.rerun()

                if not ok_loc:
                    st.markdown("---")
                    anki_bridge.render_anki_pull_today_widget(
                        modo_escuro=site_escuro, cor_destaque=cor_accent, anki_url=anki_url_ativa
                    )
                    up_ag = st.file_uploader("Suba o arquivo `agenda_hoje_anki.json` baixado acima", type=["json"], key="up_ag_json")
                    if up_ag and st.button("📥 Carregar & Salvar na Nuvem p/ Celular", use_container_width=True):
                        try:
                            loaded_ag = json.loads(up_ag.read().decode("utf-8"))
                            anki_cloud["agenda_hoje"] = loaded_ag
                            anki_cloud["agenda_data"] = date.today().isoformat()
                            anki_cloud["agenda_idx"] = 0
                            salvar_dados(dados)
                            st.session_state.anki_agenda_hoje = loaded_ag
                            st.session_state.anki_agenda_idx = 0
                            st.session_state.anki_agenda_deck_filtro = "Todos os Baralhos"
                            st.session_state.estudo_revelado = False
                            st.rerun()
                        except Exception as e:
                            st.error(f"Erro ao ler arquivo: {e}")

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
        st.caption("Filtros rápidos e intuitivos para encontrar, filtrar e ler qualquer card do seu baralho completo.")
        todas_tags_exp = sorted({t for item in indice_acervo for t in item["tags"]})
        ex1, ex2, ex3, ex4 = st.columns([1.8, 1.1, 1.0, 0.9])
        busca_acervo = ex1.text_input("🔎 Palavra-chave", placeholder="Doença, droga, exame, critério...", key="exp_busca")
        tag_exp = ex2.selectbox("🏷️ Tag", ["Todas"] + todas_tags_exp, key="exp_tag")
        tam_exp = ex3.selectbox("📏 Tamanho", ["Todos", "Curtos (< 250 ch)", "Médios (250–600 ch)", "Longos (> 600 ch)"], key="exp_tam")
        fmt_exp = ex4.selectbox("🎨 Formato", ["Todos", "Padrão V5 ✅", "Legado", "Com Imagem"], key="exp_fmt")

        busca_low = busca_acervo.strip().lower()
        itens_filtrados = []
        for item in indice_acervo:
            if busca_low and busca_low not in item["search"]:
                continue
            if tag_exp != "Todas" and tag_exp not in item["tags"]:
                continue
            if tam_exp.startswith("Curtos") and item["len_total"] >= 250:
                continue
            elif tam_exp.startswith("Médios") and not (250 <= item["len_total"] <= 600):
                continue
            elif tam_exp.startswith("Longos") and item["len_total"] <= 600:
                continue
            if fmt_exp.startswith("Padrão V5") and not item["tem_v5"]:
                continue
            elif fmt_exp == "Legado" and (item["tem_v5"] or item["eh_cloze"]):
                continue
            elif fmt_exp == "Com Imagem" and not item["tem_img"]:
                continue
            itens_filtrados.append(item)

        st.caption(f"Encontrados **{len(itens_filtrados):,}** cards (exibindo até 200 na tabela abaixo)")
        if itens_filtrados:
            df_exp = pd.DataFrame([
                {
                    "Frente": it["fp"][:140],
                    "Verso": it["vp"][:160],
                    "Total (ch)": it["len_total"],
                    "Formato": "V5 ✅" if it["tem_v5"] else ("Cloze" if it["eh_cloze"] else "Legado"),
                    "Tags": ", ".join(it["tags"]),
                }
                for it in itens_filtrados[:200]
            ])
            st.dataframe(df_exp, use_container_width=True, hide_index=True)

            # Visualizador rápido do card selecionado no acervo!
            op_preview = itens_filtrados[:50]
            card_ver_item = st.selectbox(
                "👁️ Visualizar card formatado (selecione um dos resultados acima):",
                op_preview,
                format_func=lambda it: f"[{it['len_total']} ch] {it['fp'][:95]}",
                key="exp_preview_sel",
            )
            if card_ver_item:
                anki_bridge.renderizar_preview_anki([card_ver_item["card"]], modo_escuro=modo_escuro_cards, altura=400)


# ========================
# PÁGINA 3: NOTION STUDIO (EXTENSÃO DIRETA DO NOTION!)
# ========================
elif pagina == "📓 Notion Studio":
    st.markdown(
        f'<div class="studio-hero">'
        f'<div><div class="studio-hero-title">📓 Notion Studio V2 • Resumos Ao Vivo</div>'
        f'<div class="studio-hero-sub">Resumos Padrão Ouro gerados em tempo real (DSL Notion-Pro 2× mais rápida, zero textão, cópia segura direto no Notion + Cards V6 em 1 clique)</div></div>'
        f'<div class="engine-pill">⚡ {_label_motor_ativo} • {_label_modo_curto.split(" ", 1)[-1]}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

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

    def _executar_stream_notion(iterador_docs, titulo_acao: str) -> dict:
        """Renderiza o resumo Notion AO VIVO bloco a bloco conforme chega do streaming e grava telemetria real."""
        t0_n = time.perf_counter()
        status_n = st.empty()
        preview_n = st.empty()
        status_n.markdown(
            f'<div class="live-stream-bar">'
            f'<span><span class="live-dot"></span>{titulo_acao}</span>'
            f'<span>{_label_motor_ativo}</span></div>',
            unsafe_allow_html=True,
        )
        doc_final: dict = {}
        ultimo_render_t = -1.0
        for doc_parc, concluido in iterador_docs:
            doc_final = doc_parc
            dt_n = time.perf_counter() - t0_n
            n_blks = len(doc_parc.get("blocos") or [])
            mod_u, _ = ai_engine.obter_info_ultima_chamada()
            if not concluido and (dt_n - ultimo_render_t) >= 0.35:
                ultimo_render_t = dt_n
                status_n.markdown(
                    f'<div class="live-stream-bar">'
                    f'<span><span class="live-dot"></span>✍️ Montando página Notion ao vivo ({n_blks} blocos)...</span>'
                    f'<span>{dt_n:.1f}s • {mod_u or _label_motor_ativo}</span></div>',
                    unsafe_allow_html=True,
                )
                preview_n.markdown(
                    notion_engine.notion_doc_para_html(doc_parc, modo_escuro=site_escuro),
                    unsafe_allow_html=True,
                )
        status_n.empty()
        preview_n.empty()
        dt_tot = time.perf_counter() - t0_n
        met = ai_engine.obter_metricas_ultima_chamada()
        n_blks_f = len(doc_final.get("blocos") or [])
        st.session_state.notion_ultima_telemetria = (
            f"⚡ <b>{n_blks_f} blocos</b> em <b>{dt_tot:.1f}s</b> "
            f"(1º bloco em {met['ttft_s']:.1f}s) • <b>{met['modelo'] or _label_motor_ativo}</b> • Chave #{met['chave_idx']}"
        )
        return doc_final

    # Barra compacta de conexão Notion (recolhida quando já conectada)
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

    tab_novo, tab_ler, tab_bib = st.tabs([
        "✨ Criar Resumo Ao Vivo",
        "📖 Explorar & Melhorar no Notion",
        f"📚 Biblioteca Local ({len(dados.get('resumos_notion', []))})",
    ])

    # ------------------------
    # ABA 1 (PRINCIPAL): CRIAR NOVO RESUMO AO VIVO (ZERO ATRITO!)
    # ------------------------
    with tab_novo:
        col_n_esq, col_n_dir = st.columns([1.75, 1.0], gap="large")
        with col_n_esq:
            novo_tit = st.text_input(
                "📌 Tema / Título do Resumo",
                placeholder="Ex: CAR 4 — Insuficiência Cardíaca (ICFEr, ICFEp e Descompensada)",
                key="not_new_titulo",
            )
            topicos_in = st.text_area(
                "📝 Tópicos, anotações da aula ou texto para estruturar (opcional — se vazio, a IA cobre o tema completo):",
                height=195,
                placeholder=(
                    "Cole tópicos ou anotações brutas da aula. Ex:\n"
                    "- Classificação (ICFEr vs ICFEp, NYHA, estágios A–D)\n"
                    "- Critérios de Framingham + BNP/NT-proBNP\n"
                    "- 4 pilares que reduzem mortalidade (doses + contraindicações)\n"
                    "- IC descompensada: perfis hemodinâmicos A/B/C/L e manejo na emergência\n"
                    "- Pegadinhas clássicas USP/ENARE"
                ),
                key="not_new_topicos",
            )
            anexos_not = st.file_uploader(
                "📎 Anexar prints de aula, tabelas ou PDFs (opcional)",
                type=["png", "jpg", "jpeg", "webp", "pdf"],
                accept_multiple_files=True,
                key="not_new_uploads",
            )
        with col_n_dir:
            with st.container(border=True):
                perfis_keys = list(notion_engine.PERFIS_RESUMO_NOTION.keys())
                perfil_res_sel = st.selectbox(
                    "🎯 Estilo & Profundidade do Resumo",
                    perfis_keys,
                    index=0,
                    format_func=lambda k: notion_engine.PERFIS_RESUMO_NOTION[k]["label"],
                    key="not_new_perfil",
                )
                c_ic, c_ar = st.columns([0.55, 1.45])
                novo_ico = c_ic.selectbox(
                    "Ícone",
                    ["🫀", "🧠", "🫁", "🩺", "💊", "🩸", "🦴", "🤰", "👶", "🦠", "🔬", "⚡"],
                    key="not_new_ico",
                )
                nova_area = c_ar.selectbox("Grande Área", GRANDES_AREAS, key="not_new_area")
                nova_banca = st.text_input("Banca Foco", value=cfg.get("prova_alvo", "USP / ENARE"), key="not_new_banca")
                usar_anki_new = st.checkbox(
                    "🃏 Cruzar com meus flashcards do Anki sobre este tema",
                    value=False,
                    key="not_new_anki",
                )
                gerar_novo_btn = st.button("⚡ Gerar Resumo Ao Vivo", type="primary", use_container_width=True)

        if gerar_novo_btn:
            if not api_key:
                st.error("Configure a Gemini API na barra lateral.")
            elif not novo_tit.strip() and not topicos_in.strip() and not anexos_not:
                st.warning("Informe o título/tema, cole suas anotações ou anexe um print/PDF.")
            else:
                try:
                    tit_efetivo = novo_tit.strip() or (topicos_in.strip().splitlines()[0][:80] if topicos_in.strip() else "Resumo de Estudo")
                    cards_rel = buscar_relacionados(f"{tit_efetivo} {topicos_in[:400]}", limite=40) if usar_anki_new else []
                    if cards_rel:
                        st.toast(f"{len(cards_rel)} cards do seu Anki usados para enriquecer o resumo!", icon="📚")
                    anexos_bin = [(f.name, f.read()) for f in (anexos_not or [])]
                    doc_criado = _executar_stream_notion(
                        notion_engine.criar_resumo_notion_stream_ia(
                            api_key=api_key,
                            titulo=tit_efetivo,
                            topicos=topicos_in,
                            area=nova_area,
                            banca=nova_banca,
                            icone=novo_ico,
                            perfil_resumo=perfil_res_sel,
                            cards_tema=cards_rel,
                            anexos=anexos_bin,
                            modelo=modelo_ia,
                        ),
                        titulo_acao=f"Gerando resumo '{tit_efetivo}' ao vivo...",
                    )
                    st.session_state.notion_doc_ativo = doc_criado
                    st.session_state.notion_origem_page_id = ""
                    st.session_state.notion_origem_titulo = ""
                    st.session_state.notion_cards_v5 = []
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro ao criar resumo: {e}")

    # ------------------------
    # ABA 2: EXPLORADOR HIERÁRQUICO MEDGRUPO & MELHORIA DE PÁGINAS EXISTENTES
    # ------------------------
    with tab_ler:
        if notion_token and not st.session_state.notion_paginas_cache:
            try:
                with st.spinner("Indexando suas pastas, áreas e aulas do Notion..."):
                    st.session_state.notion_paginas_cache = notion_engine.listar_paginas_notion(notion_token, limite=1000)
            except Exception as e:
                st.error(f"Erro ao listar páginas do Notion: {e}")

        pags_todas = st.session_state.notion_paginas_cache

        if notion_token and pags_todas:
            with st.container(border=True):
                tb1, tb2, tb3, tb4 = st.columns([1.55, 1.45, 0.85, 0.45])
                ver_todas_pastas = tb3.toggle("Todas pastas", value=False, help="Desligado = mostra apenas as abas dentro de MEDGRUPO.")
                hier = notion_engine.construir_navegacao_medgrupo(pags_todas, apenas_medgrupo=not ver_todas_pastas)
                abas_topo = hier["abas_topo"]
                filhos_por_id = hier["filhos_por_id"]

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

            col_area, col_aula = st.columns([1.05, 1.35], gap="large")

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

                    ids_areas_vis = {a["id"] for a in areas_filt}
                    if st.session_state.notion_area_sel_id not in ids_areas_vis and areas_filt:
                        if st.session_state.notion_area_sel_id not in {a["id"] for a in areas_raw}:
                            st.session_state.notion_area_sel_id = areas_filt[0]["id"]
                            st.session_state.notion_area_sel_titulo = areas_filt[0]["titulo"]

                    if areas_filt:
                        for i_ar in range(0, len(areas_filt), 2):
                            c_ar1, c_ar2 = st.columns(2)
                            for c_ar, area_obj in zip((c_ar1, c_ar2), areas_filt[i_ar : i_ar + 2]):
                                n_aulas = len(filhos_por_id.get(area_obj["id"], []))
                                badge_n = f" ({n_aulas})" if n_aulas else ""
                                ativa_ar = area_obj["id"] == st.session_state.notion_area_sel_id
                                if c_ar.button(
                                    f"{area_obj['icone']} {area_obj['titulo']}{badge_n}",
                                    key=f"sel_area_{area_obj['id']}",
                                    type="primary" if ativa_ar else "secondary",
                                    use_container_width=True,
                                    help=f"{area_obj['titulo']} • {n_aulas} sub-aula(s)",
                                ):
                                    st.session_state.notion_area_sel_id = area_obj["id"]
                                    st.session_state.notion_area_sel_titulo = area_obj["titulo"]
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

            with col_aula:
                with st.container(border=True):
                    q_glob = busca_rapida.strip().lower()
                    if q_glob:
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
                                f"{p['icone']} {p['titulo']}  •  📁 {p.get('pasta', '')}",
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
                                        f"{aula.get('icone', '📄')} {aula['titulo']}",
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

        # --- LEITOR & ESTÚDIO IA EM LARGURA TOTAL ---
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
                            if c_sub.button(f"📄 {sp['titulo']}", key=f"subpg_{sp['id']}", use_container_width=True):
                                try:
                                    _abrir_pagina_notion(sp["id"], sp["titulo"], meta_p.get("titulo", ""))
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao abrir subpágina: {e}")

            rt_ler, rt_ia, rt_cards = st.tabs([
                "📖 Ler Resumo",
                "✨ Melhorar / Editar Ao Vivo",
                "⚡ Extrair Cards V6 & .md",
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
                chave_pag_mod = meta_p.get("id") or f"manual::{meta_p.get('titulo', 'resumo')}"
                rascunho_pag = st.session_state.notion_modular_rascunhos.setdefault(
                    chave_pag_mod,
                    {"prontos": {}, "topicos_extras": [], "ultimo_editado": ""},
                )
                prontos_map: dict = rascunho_pag["prontos"]
                extras_list: list[dict] = rascunho_pag["topicos_extras"]

                # Lista unificada de tópicos desta página (originais + eventuais tópicos novos adicionados pelo aluno)
                todos_topicos_mod: list[dict] = []
                if len(secoes_p) >= 2:
                    for s_item in secoes_p:
                        todos_topicos_mod.append({
                            "id": f"sec_{s_item['idx']}",
                            "idx": s_item["idx"],
                            "nivel": s_item["nivel"],
                            "titulo": s_item["titulo"],
                            "markdown": s_item.get("markdown", ""),
                            "custom": False,
                        })
                else:
                    todos_topicos_mod.append({
                        "id": "sec_1",
                        "idx": 1,
                        "nivel": 1,
                        "titulo": meta_p.get("titulo", "Resumo"),
                        "markdown": md_pag,
                        "custom": False,
                    })
                for ex_t in extras_list:
                    todos_topicos_mod.append({
                        "id": ex_t["id"],
                        "idx": len(todos_topicos_mod) + 1,
                        "nivel": 1,
                        "titulo": ex_t["titulo"],
                        "markdown": ex_t.get("markdown", ""),
                        "custom": True,
                    })

                mapa_nomes_topicos = [t["titulo"] for t in todos_topicos_mod]
                qtd_total_mod = len(todos_topicos_mod)
                qtd_prontos_mod = sum(1 for t in todos_topicos_mod if t["id"] in prontos_map)

                with st.container(border=True):
                    st.markdown("#### 🧩 Estúdio Modular por Tópicos → Unificação Coesa (Cópia Segura)")
                    st.caption(
                        "Construa cada tópico separadamente com **100% de profundidade e criatividade** (ou rode todos por partes automaticamente) e depois **junte tudo em uma página contínua, natural e integrada** com Tabela Macro Comparativa + Checklist."
                    )

                    if qtd_prontos_mod > 0:
                        st.progress(
                            min(1.0, qtd_prontos_mod / max(1, qtd_total_mod)),
                            text=f"📦 Montagem desta aula: {qtd_prontos_mod} de {qtd_total_mod} tópico(s) prontos para unificar",
                        )

                    modo_trabalho_ia = st.radio(
                        "Como deseja construir o resumo?",
                        [
                            "🧩 Por Partes (1 tópico por vez → juntar depois — Máxima Qualidade)",
                            "🚀 Aula Inteira Automática por Partes (gera 1 a 1 com alta qualidade + unifica)",
                            "📄 Página Inteira Direta (1 chamada rápida — ideal só para páginas curtas)",
                        ],
                        key=f"not_modo_trab_{chave_pag_mod[:16]}",
                    )

                    modos_melhoria = [
                        "🎨 Reformatar no Padrão Ouro (Callouts coloridos + Colunas + Tabelas + ⚠️ Fact-Check)",
                        "➕ Adicionar e Enriquecer Novos Tópicos neste Resumo",
                        "🩺 Revisão Médica & Fact-Check (corrigir imprecisões e sinalizar com ⚠️)",
                        "⚡ Condensar em Ficha Express de Véspera (mantendo doses e valores de corte)",
                        "🔄 Enriquecer Cruzando com Meu Baralho Anki",
                        "✏️ Instrução Personalizada Livre",
                    ]
                    m_col1, m_col2 = st.columns([2.2, 1])
                    modo_mel = m_col1.selectbox("O que fazer?", modos_melhoria, key=f"not_modo_mel_{chave_pag_mod[:16]}")
                    cruzar_anki_mel = m_col2.checkbox("Cruzar com meu Baralho Anki", value=False, key=f"not_mel_anki_{chave_pag_mod[:16]}")

                    inst_extra_mel = st.text_area(
                        "Instruções extras de didática ou estilo (valem para os tópicos gerados):",
                        height=80,
                        placeholder="Ex: Deixar bem didático, visualmente agradável, com tabelas de diagnóstico diferencial, doses de 1ª linha e pegadinhas 🎯...",
                        key=f"not_inst_ext_{chave_pag_mod[:16]}",
                    )
                    instrucao_final_mod = f"{modo_mel}\n{inst_extra_mel}".strip()

                    # --- FLUXO 1: POR PARTES (1 TÓPICO POR VEZ, SALVANDO NA MONTAGEM) ---
                    if modo_trabalho_ia.startswith("🧩"):
                        opcoes_sel = list(todos_topicos_mod) + [
                            {"id": "__novo__", "idx": qtd_total_mod + 1, "nivel": 1, "titulo": "➕ Adicionar novo tópico a esta aula...", "markdown": "", "custom": True}
                        ]

                        # Sugere automaticamente o próximo tópico ainda pendente!
                        idx_padrao_sel = 0
                        for _i_opt, _opt in enumerate(todos_topicos_mod):
                            if _opt["id"] not in prontos_map:
                                idx_padrao_sel = _i_opt
                                break

                        def _fmt_opt_topico(t_obj: dict) -> str:
                            if t_obj["id"] == "__novo__":
                                return t_obj["titulo"]
                            if t_obj["id"] in prontos_map:
                                n_b = len((prontos_map[t_obj["id"]].get("doc") or {}).get("blocos") or [])
                                return f"✅ {t_obj['idx']}. {t_obj['titulo']} (pronto • {n_b} blocos)"
                            return f"⬜ {t_obj['idx']}. {t_obj['titulo']} ({len(t_obj.get('markdown', '')):,} chars)"

                        top_sel = st.selectbox(
                            "Escolha o tópico para gerar/melhorar agora:",
                            opcoes_sel,
                            index=idx_padrao_sel,
                            format_func=_fmt_opt_topico,
                            key=f"not_sel_top_{chave_pag_mod[:16]}",
                        )

                        novo_top_tit = ""
                        novo_top_notas = ""
                        if top_sel["id"] == "__novo__":
                            novo_top_tit = st.text_input(
                                "Nome do novo tópico para incluir nesta aula:",
                                placeholder="Ex: Doença de Kawasaki, Síndrome Mão-Pé-Boca, Complicações...",
                                key=f"not_new_top_t_{chave_pag_mod[:16]}",
                            )
                            novo_top_notas = st.text_area(
                                "Anotações ou pontos obrigatórios para este tópico novo (opcional):",
                                height=75,
                                placeholder="Deixe vazio para a IA criar completo segundo as diretrizes brasileiras.",
                                key=f"not_new_top_n_{chave_pag_mod[:16]}",
                            )

                        ja_pronto = top_sel["id"] in prontos_map
                        lbl_btn_top = (
                            "🔄 Refazer Este Tópico com Máxima Qualidade (Ao Vivo)"
                            if ja_pronto
                            else ("⚡ Criar & Adicionar Novo Tópico (Ao Vivo)" if top_sel["id"] == "__novo__" else "⚡ Gerar Este Tópico com Máxima Qualidade (Ao Vivo)")
                        )
                        if st.button(lbl_btn_top, type="primary", use_container_width=True, key=f"btn_gen_top_{chave_pag_mod[:16]}"):
                            if not api_key:
                                st.error("Configure ao menos uma Chave Gemini API na barra lateral.")
                            elif top_sel["id"] == "__novo__" and not novo_top_tit.strip():
                                st.warning("Digite o nome do novo tópico que deseja criar.")
                            else:
                                try:
                                    if top_sel["id"] == "__novo__":
                                        tid_alvo = f"custom_{len(extras_list) + 1}_{abs(hash(novo_top_tit.strip())) % 9999}"
                                        tit_sec_alvo = novo_top_tit.strip()
                                        md_sec_alvo = novo_top_notas.strip()
                                        idx_sec_alvo = len(todos_topicos_mod) + 1
                                        mapa_exec = mapa_nomes_topicos + [tit_sec_alvo]
                                        extras_list.append({"id": tid_alvo, "titulo": tit_sec_alvo, "markdown": md_sec_alvo})
                                    else:
                                        tid_alvo = top_sel["id"]
                                        tit_sec_alvo = top_sel["titulo"]
                                        md_sec_alvo = top_sel.get("markdown", "")
                                        idx_sec_alvo = top_sel["idx"]
                                        mapa_exec = mapa_nomes_topicos

                                    rel_cards = (
                                        buscar_relacionados(f"{meta_p.get('titulo', '')} {tit_sec_alvo} {md_sec_alvo[:400]}", limite=18)
                                        if cruzar_anki_mel
                                        else []
                                    )
                                    doc_sec = _executar_stream_notion(
                                        notion_engine.melhorar_secao_modular_stream_ia(
                                            api_key=api_key,
                                            titulo_pagina=meta_p.get("titulo", "Resumo"),
                                            titulo_secao=tit_sec_alvo,
                                            conteudo_secao=md_sec_alvo,
                                            indice_secao=idx_sec_alvo,
                                            total_secoes=len(mapa_exec),
                                            mapa_topicos=mapa_exec,
                                            instrucao=instrucao_final_mod,
                                            banca=cfg.get("prova_alvo", "USP / ENARE"),
                                            icone_pagina=meta_p.get("icone", "🩺"),
                                            cards_relacionados=rel_cards,
                                            modelo=modelo_ia,
                                        ),
                                        titulo_acao=f"Construindo tópico {idx_sec_alvo}/{len(mapa_exec)}: '{tit_sec_alvo}'...",
                                    )
                                    prontos_map[tid_alvo] = {
                                        "id": tid_alvo,
                                        "titulo": tit_sec_alvo,
                                        "doc": doc_sec,
                                        "ordem": idx_sec_alvo,
                                    }
                                    rascunho_pag["ultimo_editado"] = tid_alvo
                                    st.toast(f"✅ Tópico '{tit_sec_alvo}' salvo na montagem!", icon="🧩")
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao gerar tópico: {e}")

                        # Preview imediato do tópico selecionado (ou último gerado) com ajuste rápido individual
                        tid_ver = top_sel["id"] if top_sel["id"] in prontos_map else rascunho_pag.get("ultimo_editado", "")
                        if tid_ver and tid_ver in prontos_map:
                            sec_ver = prontos_map[tid_ver]
                            with st.expander(f"👁️ Preview do tópico pronto: {sec_ver['titulo']}", expanded=True):
                                st.markdown(
                                    notion_engine.notion_doc_para_html(
                                        {**sec_ver["doc"], "incluir_sumario": False, "legenda": ""},
                                        modo_escuro=site_escuro,
                                    ),
                                    unsafe_allow_html=True,
                                )
                                aj_t_c1, aj_t_c2 = st.columns([2.4, 1.0])
                                aj_top_txt = aj_t_c1.text_input(
                                    "Ajustar só este tópico",
                                    placeholder="Ex: Adicione tabela de doses, aprofunde complicações ou deixe mais visual...",
                                    label_visibility="collapsed",
                                    key=f"aj_mod_in_{tid_ver}",
                                )
                                if aj_t_c2.button("✨ Ajustar Tópico", key=f"aj_mod_btn_{tid_ver}", use_container_width=True):
                                    if api_key and aj_top_txt.strip():
                                        try:
                                            doc_aj = _executar_stream_notion(
                                                notion_engine.refinar_notion_doc_stream_ia(
                                                    api_key=api_key,
                                                    doc_atual=sec_ver["doc"],
                                                    instrucao=aj_top_txt.strip(),
                                                    banca=cfg.get("prova_alvo", "USP / ENARE"),
                                                    modelo=modelo_ia,
                                                ),
                                                titulo_acao=f"Refinando tópico '{sec_ver['titulo']}'...",
                                            )
                                            prontos_map[tid_ver]["doc"] = doc_aj
                                            st.rerun()
                                        except Exception as e:
                                            st.error(f"Erro ao ajustar tópico: {e}")

                    # --- FLUXO 2: AULA INTEIRA AUTOMÁTICA POR PARTES (SEM COMPRIMIR NEM PERDER QUALIDADE!) ---
                    elif modo_trabalho_ia.startswith("🚀"):
                        c_auto1, c_auto2 = st.columns(2)
                        pular_prontos = c_auto1.checkbox(
                            "Pular tópicos já prontos (só gerar os pendentes)",
                            value=True,
                            key=f"not_skip_done_{chave_pag_mod[:16]}",
                        )
                        unif_coesa_auto = c_auto2.checkbox(
                            "Unificar no final com Tabela Macro + Checklist Coeso",
                            value=True,
                            key=f"not_coesa_auto_{chave_pag_mod[:16]}",
                        )
                        pendentes_lista = [t for t in todos_topicos_mod if (not pular_prontos or t["id"] not in prontos_map)]
                        st.info(
                            f"⚡ Vai processar **{len(pendentes_lista)} tópico(s)** um a um com dedicação total de atenção "
                            f"(evita resumos rasos!) e depois juntar tudo em um documento contínuo."
                        )
                        if st.button(
                            f"🚀 Construir {len(pendentes_lista)} Tópico(s) por Partes & Unificar",
                            type="primary",
                            use_container_width=True,
                            disabled=len(todos_topicos_mod) == 0,
                            key=f"btn_auto_mod_{chave_pag_mod[:16]}",
                        ):
                            if not api_key:
                                st.error("Configure ao menos uma Chave Gemini API na barra lateral.")
                            else:
                                try:
                                    t_all_ini = time.perf_counter()
                                    prog_all = st.progress(0.0, text="🚀 Iniciando construção modular por partes...")
                                    total_passos = max(1, len(pendentes_lista) + (1 if unif_coesa_auto else 0))

                                    for step_i, t_item in enumerate(pendentes_lista, 1):
                                        prog_all.progress(
                                            (step_i - 1) / total_passos,
                                            text=f"✍️ Construindo tópico {step_i} de {len(pendentes_lista)}: {t_item['titulo']}...",
                                        )
                                        rel_t = (
                                            buscar_relacionados(f"{meta_p.get('titulo', '')} {t_item['titulo']}", limite=12)
                                            if cruzar_anki_mel
                                            else []
                                        )
                                        doc_t = _executar_stream_notion(
                                            notion_engine.melhorar_secao_modular_stream_ia(
                                                api_key=api_key,
                                                titulo_pagina=meta_p.get("titulo", "Resumo"),
                                                titulo_secao=t_item["titulo"],
                                                conteudo_secao=t_item.get("markdown", ""),
                                                indice_secao=t_item["idx"],
                                                total_secoes=len(todos_topicos_mod),
                                                mapa_topicos=mapa_nomes_topicos,
                                                instrucao=instrucao_final_mod,
                                                banca=cfg.get("prova_alvo", "USP / ENARE"),
                                                icone_pagina=meta_p.get("icone", "🩺"),
                                                cards_relacionados=rel_t,
                                                modelo=modelo_ia,
                                            ),
                                            titulo_acao=f"Tópico {step_i}/{len(pendentes_lista)}: {t_item['titulo']}...",
                                        )
                                        prontos_map[t_item["id"]] = {
                                            "id": t_item["id"],
                                            "titulo": t_item["titulo"],
                                            "doc": doc_t,
                                            "ordem": t_item["idx"],
                                        }
                                        rascunho_pag["ultimo_editado"] = t_item["id"]

                                    secoes_ord_unif = [
                                        prontos_map[t["id"]]
                                        for t in todos_topicos_mod
                                        if t["id"] in prontos_map
                                    ]
                                    if unif_coesa_auto and len(secoes_ord_unif) >= 2:
                                        prog_all.progress(
                                            (total_passos - 1) / total_passos,
                                            text="🔗 Costurando todos os tópicos com Tabela Macro Comparativa & Checklist Integrado...",
                                        )
                                        doc_unif_final = notion_engine.unificar_secoes_com_coesao_ia(
                                            api_key=api_key,
                                            titulo_pagina=meta_p.get("titulo", "Resumo"),
                                            icone_pagina=meta_p.get("icone", "🩺"),
                                            secoes_prontas=secoes_ord_unif,
                                            banca=cfg.get("prova_alvo", "USP / ENARE"),
                                            instrucao_geral=inst_extra_mel,
                                            modelo=modelo_ia,
                                        )
                                    else:
                                        doc_unif_final = notion_engine.montar_doc_unificado_secoes(
                                            titulo_pagina=meta_p.get("titulo", "Resumo"),
                                            icone_pagina=meta_p.get("icone", "🩺"),
                                            secoes_prontas=secoes_ord_unif,
                                        )

                                    prog_all.progress(1.0, text="✅ Resumo completo construído por partes e unificado!")
                                    dt_all = time.perf_counter() - t_all_ini
                                    st.session_state.notion_doc_ativo = doc_unif_final
                                    st.session_state.notion_cards_v5 = []
                                    st.session_state.notion_ultima_telemetria = (
                                        f"🧩 <b>{len(secoes_ord_unif)} tópicos unificados</b> ({len(doc_unif_final.get('blocos') or [])} blocos) "
                                        f"em <b>{dt_all:.1f}s</b> • <b>{_label_motor_ativo}</b>"
                                    )
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Erro na construção por partes: {e}")

                    # --- FLUXO 3: PÁGINA INTEIRA DIRETA (1 CHAMADA RÁPIDA) ---
                    else:
                        if st.button("⚡ Gerar Página Inteira Direta Ao Vivo", type="primary", use_container_width=True, key=f"btn_dir_pag_{chave_pag_mod[:16]}"):
                            if not api_key:
                                st.error("Configure ao menos uma Chave Gemini API na barra lateral.")
                            elif not md_pag.strip():
                                st.warning("Esta página não possui texto para melhorar.")
                            else:
                                try:
                                    rel_cards = buscar_relacionados(f"{meta_p.get('titulo', '')} {md_pag[:500]}", limite=25) if cruzar_anki_mel else []
                                    doc_novo = _executar_stream_notion(
                                        notion_engine.melhorar_resumo_notion_stream_ia(
                                            api_key=api_key,
                                            titulo_atual=meta_p.get("titulo", "Resumo"),
                                            conteudo_atual=md_pag,
                                            instrucao=instrucao_final_mod,
                                            banca=cfg.get("prova_alvo", "USP / ENARE"),
                                            icone_atual=meta_p.get("icone", "🩺"),
                                            cards_relacionados=rel_cards,
                                            modelo=modelo_ia,
                                        ),
                                        titulo_acao=f"Reestruturando '{meta_p.get('titulo', 'Resumo')}' ao vivo...",
                                    )
                                    st.session_state.notion_doc_ativo = doc_novo
                                    st.session_state.notion_cards_v5 = []
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao melhorar resumo: {e}")

                # --- PAINEL DE MONTAGEM & UNIFICAÇÃO COESA (SEMPRE VISÍVEL QUANDO HÁ >= 1 TÓPICO PRONTO) ---
                if prontos_map:
                    secoes_prontas_ord = sorted(
                        prontos_map.values(),
                        key=lambda x: (int(x.get("ordem", 999)), str(x.get("titulo", ""))),
                    )
                    with st.container(border=True):
                        st.markdown(f"#### 🔗 Montagem Atual ({len(secoes_prontas_ord)} tópico(s) prontos para juntar)")
                        st.caption(
                            "Seus tópicos ficam salvos aqui enquanto você monta parte por parte. "
                            "Quando quiser, clique em **Juntar com Coesão Natural** para criar a página contínua final (com Tabela Macro Comparativa + Checklist Integrado, preservando 100% de cada tópico!)."
                        )

                        with st.expander(f"📋 Gerenciar & Reordenar os {len(secoes_prontas_ord)} tópico(s) prontos", expanded=False):
                            for i_ord, sp_it in enumerate(secoes_prontas_ord):
                                n_blk_sp = len((sp_it.get("doc") or {}).get("blocos") or [])
                                rc1, rc2, rc3, rc4 = st.columns([3.0, 0.55, 0.55, 0.55])
                                rc1.markdown(f"**{i_ord + 1}. {sp_it['titulo']}** *({n_blk_sp} blocos)*")
                                if rc2.button("⬆️", key=f"up_mod_{sp_it['id']}", disabled=(i_ord == 0), use_container_width=True):
                                    prev_it = secoes_prontas_ord[i_ord - 1]
                                    sp_it["ordem"], prev_it["ordem"] = prev_it["ordem"], sp_it["ordem"]
                                    st.rerun()
                                if rc3.button("⬇️", key=f"dn_mod_{sp_it['id']}", disabled=(i_ord == len(secoes_prontas_ord) - 1), use_container_width=True):
                                    nxt_it = secoes_prontas_ord[i_ord + 1]
                                    sp_it["ordem"], nxt_it["ordem"] = nxt_it["ordem"], sp_it["ordem"]
                                    st.rerun()
                                if rc4.button("🗑️", key=f"rm_mod_{sp_it['id']}", use_container_width=True):
                                    prontos_map.pop(sp_it["id"], None)
                                    st.rerun()

                        u_b1, u_b2, u_b3 = st.columns([2.0, 1.15, 0.65])
                        if u_b1.button(
                            "✨ Juntar Tudo com Coesão Natural + Tabela Macro & Checklist",
                            type="primary",
                            use_container_width=True,
                            key=f"btn_unif_coesa_{chave_pag_mod[:16]}",
                        ):
                            if not api_key:
                                st.error("Configure a Gemini API.")
                            else:
                                try:
                                    t_u = time.perf_counter()
                                    with st.spinner("Costurando todos os tópicos com Visão Geral, Tabela Macro Comparativa e Checklist Integrado..."):
                                        doc_unif = notion_engine.unificar_secoes_com_coesao_ia(
                                            api_key=api_key,
                                            titulo_pagina=meta_p.get("titulo", "Resumo"),
                                            icone_pagina=meta_p.get("icone", "🩺"),
                                            secoes_prontas=secoes_prontas_ord,
                                            banca=cfg.get("prova_alvo", "USP / ENARE"),
                                            instrucao_geral=inst_extra_mel,
                                            modelo=modelo_ia,
                                        )
                                    st.session_state.notion_doc_ativo = doc_unif
                                    st.session_state.notion_cards_v5 = []
                                    dt_u = time.perf_counter() - t_u
                                    st.session_state.notion_ultima_telemetria = (
                                        f"🔗 <b>{len(secoes_prontas_ord)} tópicos unificados com coesão</b> "
                                        f"({len(doc_unif.get('blocos') or [])} blocos) em <b>{dt_u:.1f}s</b>"
                                    )
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Erro ao unificar: {e}")

                        if u_b2.button("⚡ Juntar Direto (Instantâneo)", use_container_width=True, key=f"btn_unif_dir_{chave_pag_mod[:16]}"):
                            doc_dir = notion_engine.montar_doc_unificado_secoes(
                                titulo_pagina=meta_p.get("titulo", "Resumo"),
                                icone_pagina=meta_p.get("icone", "🩺"),
                                secoes_prontas=secoes_prontas_ord,
                            )
                            st.session_state.notion_doc_ativo = doc_dir
                            st.session_state.notion_cards_v5 = []
                            st.session_state.notion_ultima_telemetria = (
                                f"⚡ <b>{len(secoes_prontas_ord)} tópicos juntados instantaneamente</b> "
                                f"({len(doc_dir.get('blocos') or [])} blocos)"
                            )
                            st.rerun()

                        if u_b3.button("🧹 Limpar", use_container_width=True, key=f"btn_clr_mod_{chave_pag_mod[:16]}"):
                            rascunho_pag["prontos"] = {}
                            rascunho_pag["topicos_extras"] = []
                            rascunho_pag["ultimo_editado"] = ""
                            st.rerun()

            with rt_cards:
                c_ex_a, c_ex_b, c_ex_c = st.columns([1.2, 0.9, 0.9])
                area_pg_cards = c_ex_a.selectbox("Grande Área", GRANDES_AREAS, key="not_pg_area_c")
                qtd_pg_cards = c_ex_b.number_input("Qtd. Cards Atômicos", min_value=2, max_value=12, value=5, key="not_pg_qtd_c")
                c_ex_c.download_button(
                    "⬇️ Baixar .md",
                    data=md_pag.encode("utf-8"),
                    file_name=f"{(meta_p.get('titulo') or 'resumo').replace(' ', '_')}.md",
                    mime="text/markdown",
                    use_container_width=True,
                )
                _render_copiloto_flashcards(
                    ctx_key=f"not_pg_{(meta_p.get('id') or meta_p.get('titulo') or 'pag')[:20]}",
                    conteudo=md_pag[:18000],
                    area=area_pg_cards,
                    subtema=meta_p.get("titulo", ""),
                    quantidade=int(qtd_pg_cards),
                    target_state_key="notion_page_cards_v5",
                    api_key=api_key,
                    modelo_ia=modelo_ia,
                    label_motor=_label_motor_ativo,
                    modo_escuro_cards=modo_escuro_cards,
                )
                if st.session_state.notion_page_cards_v5:
                    _render_painel_cards_gerados(
                        state_key="notion_page_cards_v5",
                        widget_id="not_pg_v5_sender",
                        titulo="⚡ Cards Atômicos desta Página",
                        api_key=api_key,
                        modelo_ia=modelo_ia,
                        modo_escuro_cards=modo_escuro_cards,
                        site_escuro=site_escuro,
                        cor_accent=cor_accent,
                    )
                with st.expander("📋 Ver texto Markdown extraído da página"):
                    st.code(md_pag, language="markdown")

    # ------------------------
    # ABA 3: BIBLIOTECA LOCAL (NUVEM GITHUB)
    # ------------------------
    with tab_bib:
        resumos_salvos = dados.get("resumos_notion", [])
        if not resumos_salvos:
            st.info("Nenhum resumo salvo na biblioteca local ainda. Gere um resumo na aba **✨ Criar Resumo Ao Vivo** e clique em **💾 Salvar Biblioteca**.")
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
    # ÁREA ATIVA DE PREVIEW, REFINAMENTO 1-CLIQUE & PUBLICAÇÃO DIRETA NO NOTION
    # ========================
    doc_ativo = st.session_state.notion_doc_ativo
    if doc_ativo:
        st.markdown("---")
        st.subheader(f"🎨 Resumo Pronto: {doc_ativo.get('icone', '🩺')} {doc_ativo.get('titulo', 'Resumo')}")
        if st.session_state.notion_ultima_telemetria:
            st.markdown(
                f'<div class="telemetry-bar">{st.session_state.notion_ultima_telemetria}</div>',
                unsafe_allow_html=True,
            )

        # Painel de publicação direta no Notion (SEMPRE como nova página cópia — nunca altera a original!)
        with st.container(border=True):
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
            b_pub, b_sav, b_dl, b_cards, b_clr = st.columns([1.5, 1, 0.8, 1.2, 0.5])

            tem_destino = bool(destino_escolhido) or bool(destino_manual_id.strip())
            pode_publicar = bool(notion_token) and tem_destino
            if b_pub.button("📤 Enviar Cópia p/ Notion", type="primary", use_container_width=True, disabled=not pode_publicar):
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

            if b_cards.button("⚡ Gerar 6 Cards V6", use_container_width=True):
                if not api_key:
                    st.error("Configure a Gemini API.")
                else:
                    try:
                        t_nc = time.perf_counter()
                        rel_res = buscar_relacionados(md_gerado[:800], limite=12)
                        bar_nc = st.empty()
                        bar_nc.markdown(
                            f'<div class="live-stream-bar"><span><span class="live-dot"></span>Gerando 6 cards V6 deste resumo em chamada única...</span><span>{_label_motor_ativo}</span></div>',
                            unsafe_allow_html=True,
                        )
                        cards_res_fin: list[dict] = []
                        for cp, _ in ai_engine.gerar_flashcards_stream_ia(
                            api_key=api_key,
                            conteudo=md_gerado[:18000],
                            area="Clínica Médica",
                            subtema=doc_ativo.get("titulo", ""),
                            quantidade=6,
                            cards_existentes=rel_res,
                            modelo=modelo_ia,
                        ):
                            cards_res_fin = cp
                        bar_nc.empty()
                        st.session_state.notion_cards_v5 = cards_res_fin
                        st.toast(f"⚡ {len(cards_res_fin)} cards V6 prontos em {time.perf_counter() - t_nc:.1f}s!", icon="🃏")
                    except Exception as e:
                        st.error(f"Erro ao gerar cards: {e}")

            if b_clr.button("✖️", help="Fechar preview", use_container_width=True):
                st.session_state.notion_doc_ativo = None
                st.session_state.notion_cards_v5 = []
                st.session_state.notion_ultima_telemetria = ""
                st.rerun()

        # Barra de Refinamentos Rápidos em 1 Clique (DSL Ao Vivo!)
        st.caption("⚡ **Ajuste rápido em 1 clique** (refina a página ao vivo mantendo o restante intacto):")
        chip_cols = st.columns(len(notion_engine.REFINAMENTOS_RAPIDOS_NOTION))
        instrucao_chip_clicada = ""
        for idx_ch, (lbl_ch, inst_ch) in enumerate(notion_engine.REFINAMENTOS_RAPIDOS_NOTION):
            if chip_cols[idx_ch].button(lbl_ch, key=f"not_chip_ref_{idx_ch}", use_container_width=True):
                instrucao_chip_clicada = inst_ch

        if instrucao_chip_clicada:
            if not api_key:
                st.error("Configure a Gemini API.")
            else:
                try:
                    doc_ref = _executar_stream_notion(
                        notion_engine.refinar_notion_doc_stream_ia(
                            api_key=api_key,
                            doc_atual=doc_ativo,
                            instrucao=instrucao_chip_clicada,
                            banca=cfg.get("prova_alvo", "USP / ENARE"),
                            modelo=modelo_ia,
                        ),
                        titulo_acao="Aplicando refinamento rápido ao vivo...",
                    )
                    st.session_state.notion_doc_ativo = doc_ref
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro ao refinar: {e}")

        # Abas do Preview: Visual Notion, Copiloto de Cards Atômicos, Refinar Livre, Markdown, JSON
        tv_vis, tv_cards, tv_ref, tv_md, tv_json = st.tabs([
            "👁️ Preview Visual (Estilo Notion)",
            "💬 Extrair Cards Atômicos (Copiloto IA)",
            "✨ Pedir Ajuste Personalizado",
            "📋 Markdown (.md)",
            "🧩 Estrutura JSON",
        ])
        with tv_vis:
            st.markdown(notion_engine.notion_doc_para_html(doc_ativo, modo_escuro=site_escuro), unsafe_allow_html=True)
        with tv_cards:
            dc_c1, dc_c2 = st.columns([1.2, 0.8])
            area_doc_c = dc_c1.selectbox("Grande Área", GRANDES_AREAS, key="not_doc_area_c")
            qtd_doc_c = dc_c2.number_input("Qtd. Cards Atômicos", min_value=2, max_value=12, value=6, key="not_doc_qtd_c")
            _render_copiloto_flashcards(
                ctx_key=f"not_doc_{(doc_ativo.get('titulo') or 'resumo')[:20]}",
                conteudo=md_gerado[:18000],
                area=area_doc_c,
                subtema=doc_ativo.get("titulo", ""),
                quantidade=int(qtd_doc_c),
                target_state_key="notion_cards_v5",
                api_key=api_key,
                modelo_ia=modelo_ia,
                label_motor=_label_motor_ativo,
                modo_escuro_cards=modo_escuro_cards,
            )
        with tv_ref:
            ajuste_ped = st.text_area(
                "O que deseja alterar neste resumo antes de enviar ao Notion?",
                placeholder="Ex: Coloque os critérios diagnósticos em tabela colorida, adicione um callout roxo de pegadinhas de ECG e compare droga A vs B lado a lado...",
                height=100,
            )
            if st.button("⚡ Aplicar Ajuste Ao Vivo", type="primary"):
                if not api_key:
                    st.error("Configure a Gemini API.")
                elif ajuste_ped.strip():
                    try:
                        doc_ref_l = _executar_stream_notion(
                            notion_engine.refinar_notion_doc_stream_ia(
                                api_key=api_key,
                                doc_atual=doc_ativo,
                                instrucao=ajuste_ped.strip(),
                                banca=cfg.get("prova_alvo", "USP / ENARE"),
                                modelo=modelo_ia,
                            ),
                            titulo_acao="Aplicando seu ajuste ao vivo...",
                        )
                        st.session_state.notion_doc_ativo = doc_ref_l
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao refinar: {e}")
        with tv_md:
            st.code(md_gerado, language="markdown")
        with tv_json:
            st.code(json.dumps(doc_ativo, ensure_ascii=False, indent=2), language="json")

        if st.session_state.notion_cards_v5:
            _render_painel_cards_gerados(
                state_key="notion_cards_v5",
                widget_id="not_v5_sender",
                titulo="⚡ Cards Atômicos Gerados a partir deste Resumo",
                api_key=api_key,
                modelo_ia=modelo_ia,
                modo_escuro_cards=modo_escuro_cards,
                site_escuro=site_escuro,
                cor_accent=cor_accent,
            )


# ========================
# PÁGINA 4: PRECEPTOR IA (RAG COMPLETO: ANKI + NOTION + APOSTILAS + ERROS + NOTAS)
# ========================
elif pagina == "💬 Preceptor IA":
    st.title("💬 Preceptor IA (Acervo Pessoal Completo)")
    st.caption(
        f"Consulta seu **Anki ({len(acervo):,} cards)**, **Notion ({'conectado' if notion_token else 'offline'})**, "
        f"**Apostilas ({len(dados['apostilas'])})**, **Caderno de Erros ({len(dados['erros'])})** e **Notas ({len(dados['notas_estudo'])})**."
    )

    def _coletar_contexto_pessoal_preceptor(consulta: str) -> tuple[str, list[str]]:
        import re as _re
        palavras = [p.lower() for p in _re.findall(r"\w{4,}", consulta or "")]
        stop_w = {"faca", "faça", "uma", "analise", "análise", "completa", "sobre", "ultimo", "último", "resumo", "enviei", "para", "notion", "capte", "pontos", "principais", "criar", "flashcards", "quais", "como", "meu", "minha", "meus", "minhas", "esse", "essa", "isso", "aqui"}
        termos = [p for p in dict.fromkeys(palavras) if p not in stop_w]

        def _score_txt(txt: str) -> int:
            low = (txt or "").lower()
            if not termos:
                return 0
            return sum(2 if t in low else (1 if len(t) >= 6 and t[:5] in low else 0) for t in termos)

        blocos_ctx: list[str] = []
        fontes_usadas: list[str] = []

        # 1. Páginas ao vivo do Notion (API) — busca rápida (sem 40 databases) e orçamento rígido de 8s para nunca travar
        if notion_token:
            try:
                t_lim_notion = time.monotonic() + 8.0
                pags_n = st.session_state.notion_paginas_cache or st.session_state.get("notion_preceptor_idx_cache")
                if not pags_n:
                    pags_n = notion_engine.listar_paginas_notion(
                        notion_token, limite=80, resolver_databases=False
                    )
                    st.session_state["notion_preceptor_idx_cache"] = pags_n
                ranq_n = sorted(
                    ((_score_txt(f"{p.get('titulo', '')} {p.get('pasta') or p.get('caminho', '')}"), p) for p in pags_n),
                    key=lambda x: x[0],
                    reverse=True,
                )
                escolhidas_n = [p for sc, p in ranq_n if sc > 0][:2]
                if not escolhidas_n and any(k in (consulta or "").lower() for k in ("notion", "resumo", "último", "ultimo")) and pags_n:
                    escolhidas_n = pags_n[:1]
                md_cache = st.session_state.setdefault("notion_md_cache", {})
                for pn in escolhidas_n:
                    restante_s = t_lim_notion - time.monotonic()
                    if restante_s <= 0.8:
                        break
                    pid_n = pn.get("id", "")
                    if not pid_n:
                        continue
                    cached_full = st.session_state.notion_content_cache.get(pid_n)
                    if isinstance(cached_full, dict) and cached_full.get("markdown"):
                        md_n = str(cached_full["markdown"])
                    else:
                        md_n = md_cache.get(pid_n, "")
                    if not md_n:
                        md_n = notion_engine.ler_pagina_notion_markdown(
                            notion_token,
                            pid_n,
                            max_prof=2,
                            timeout_total_s=min(5.0, restante_s),
                        )
                        if md_n:
                            md_cache[pid_n] = md_n
                    if md_n:
                        pasta_pn = pn.get("pasta") or pn.get("caminho") or "Notion"
                        blocos_ctx.append(f"[NOTION AO VIVO: {pn.get('titulo', '')} ({pasta_pn})]\n{md_n[:5500]}")
                        fontes_usadas.append(f"Notion: {pn.get('titulo', '')}")
            except Exception:
                pass

        # 2. Resumos Notion salvos na nuvem (dados["resumos_notion"])
        res_salvos = sorted(
            ((_score_txt(f"{r.get('titulo', '')} {(r.get('markdown') or r.get('conteudo', ''))[:400]}"), r) for r in dados.get("resumos_notion", [])),
            key=lambda x: x[0],
            reverse=True,
        )
        for sc, rs in res_salvos[:2]:
            if sc > 0 or (not fontes_usadas and "resumo" in (consulta or "").lower()):
                txt_rs = str(rs.get("markdown") or rs.get("conteudo") or "")
                blocos_ctx.append(f"[RESUMO SALVO: {rs.get('titulo', '')}]\n{txt_rs[:3500]}")
                fontes_usadas.append(f"Resumo: {rs.get('titulo', '')}")

        # 3. Apostilas mapeadas
        ap_ranq = sorted(
            ((_score_txt(f"{a.get('titulo', '')} {' '.join(a.get('topicos_mapeados') or [])} {a.get('mapa_ia', '')[:500]}"), a) for a in dados.get("apostilas", [])),
            key=lambda x: x[0],
            reverse=True,
        )
        for sc, ap in ap_ranq[:2]:
            if sc > 0:
                txt_ap = ap.get("mapa_ia") or ap.get("amostra_texto") or ""
                blocos_ctx.append(f"[APOSTILA: {ap.get('titulo', '')} ({ap.get('area', '')})]\n{str(txt_ap)[:3000]}")
                fontes_usadas.append(f"Apostila: {ap.get('titulo', '')}")

        # 4. Caderno de Erros & Notas de Estudo
        erros_hit = [e for sc, e in sorted(((_score_txt(f"{e.get('tema', '')} {e.get('motivo') or e.get('conceito', '')}"), e) for e in dados.get("erros", [])), key=lambda x: x[0], reverse=True) if sc > 0][:5]
        if erros_hit:
            blocos_ctx.append("[CADERNO DE ERROS DO ALUNO]\n" + "\n".join(f"- [{e.get('area','')}] {e.get('tema','')}: {e.get('motivo') or e.get('conceito','')}" for e in erros_hit))
            fontes_usadas.append(f"{len(erros_hit)} erro(s)")

        notas_hit = [n for sc, n in sorted(((_score_txt(f"{n.get('tema') or n.get('titulo', '')} {n.get('conteudo', '')}"), n) for n in dados.get("notas_estudo", [])), key=lambda x: x[0], reverse=True) if sc > 0][:3]
        if notas_hit:
            blocos_ctx.append("[NOTAS DO ALUNO]\n" + "\n".join(f"- {n.get('tema') or n.get('titulo','')}: {str(n.get('conteudo',''))[:600]}" for n in notas_hit))
            fontes_usadas.append(f"{len(notas_hit)} nota(s)")

        return "\n\n".join(blocos_ctx), fontes_usadas

    if st.session_state.chat_preceptor:
        for msg in st.session_state.chat_preceptor:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

    with st.form("form_chat_preceptor", clear_on_submit=True):
        pergunta_chat = st.text_input(
            "Sua pergunta ao Preceptor",
            placeholder="Ex: Analise meu último resumo do Notion sobre doenças exantemáticas e crie flashcards!",
        )
        c_env, c_limp = st.columns([3, 1])
        enviado = c_env.form_submit_button("⚡ Perguntar ao Preceptor", type="primary", use_container_width=True)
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
                perg_limpa = pergunta_chat.strip()
                hist_prev = list(st.session_state.chat_preceptor)
                st.session_state.chat_preceptor.append({"role": "user", "content": perg_limpa})
                with st.chat_message("user"):
                    st.markdown(perg_limpa)
                relacionados_chat = buscar_relacionados(perg_limpa, limite=15)
                with st.spinner("🔎 Coletando contexto (Anki, Notion, Apostilas, Erros e Notas)..."):
                    ctx_pessoal, fontes_chat = _coletar_contexto_pessoal_preceptor(perg_limpa)
                with st.chat_message("assistant"):
                    resp_ia = str(
                        st.write_stream(
                            ai_engine.chat_preceptor_stream_ia(
                                api_key,
                                perg_limpa,
                                relacionados_chat,
                                hist_prev,
                                modelo=modelo_ia,
                                contexto_extra=ctx_pessoal,
                            )
                        )
                        or ""
                    ).strip()
                fontes_unicas = list(dict.fromkeys(fontes_chat))
                rodape_fontes = f"\n\n---\n*📚 Fontes consultadas: {len(relacionados_chat)} card(s) Anki" + (f" • {' • '.join(fontes_unicas)}" if fontes_unicas else "") + "*"
                st.session_state.chat_preceptor.append({"role": "assistant", "content": resp_ia + rodape_fontes})
                st.session_state.chat_cards_v5 = []
                st.rerun()
            except Exception as e:
                st.error(f"Erro no chat IA: {e}")

    if st.session_state.chat_preceptor and st.session_state.chat_preceptor[-1]["role"] == "assistant":
        cp_q, cp_b = st.columns([0.8, 2.6])
        qtd_chat_c = cp_q.number_input("Qtd. Cards", min_value=1, max_value=15, value=5, key="chat_v5_qtd")
        if cp_b.button(
            f"⚡ Gerar {int(qtd_chat_c)} Cards V6 da Última Resposta (com Apontamento Individual)",
            type="primary",
            use_container_width=True,
        ):
            if not api_key:
                st.error("Insira sua Chave Gemini API na barra lateral.")
            else:
                try:
                    ultima = st.session_state.chat_preceptor[-1]["content"]
                    with st.spinner(f"Formatando {int(qtd_chat_c)} cards V6 a partir da última resposta..."):
                        st.session_state.chat_cards_v5 = ai_engine.gerar_flashcards_ia(
                            api_key=api_key,
                            conteudo=ultima,
                            area="Clínica Médica",
                            quantidade=int(qtd_chat_c),
                            plano_combinado=ultima,
                            modelo=modelo_ia,
                        )
                except Exception as e:
                    st.error(f"Erro ao gerar cards: {e}")
    if st.session_state.chat_cards_v5:
        st.markdown("---")
        _render_painel_cards_gerados(
            state_key="chat_cards_v5",
            widget_id="chat_v5_sender",
            titulo="🃏 Cards V6 do Preceptor",
            api_key=api_key,
            modelo_ia=modelo_ia,
            modo_escuro_cards=modo_escuro_cards,
            site_escuro=site_escuro,
            cor_accent=cor_accent,
        )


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

        with st.container(border=True):
            st.subheader("🧠 Preferências Dinâmicas da IA (Com Histórico & Voltar Versão)")
            st.caption(
                "Personalize em tempo real como a IA cria/otimiza seus **flashcards, resumos Notion, questões e explicações** — sem perder o cache rápido! Toda mudança salva uma versão anterior para você voltar em 1 clique se não gostar."
            )
            ia_ativo_in = st.toggle(
                "⚡ Ativar minhas preferências personalizadas na IA",
                value=bool(ia_perfil.get("ativo", True)),
                key="ia_pref_ativo_tog",
            )
            est_ger_in = st.text_area(
                "🎯 Estilo Geral da IA (vale para Flashcards, Notion, Questões e Preceptor)",
                value=ia_perfil.get("estilo_geral", ""),
                height=72,
                placeholder="Ex: Linguagem objetiva estilo Medcurso/USP; priorizar diretrizes brasileiras (MS, SBC, FEBRASGO, SBP); citar referências reais quando presentes.",
                key="ia_pref_geral_in",
            )
            est_fc_in = st.text_area(
                "🃏 Preferências para Flashcards (Criação & Otimização)",
                value=ia_perfil.get("estilo_flashcards", ""),
                height=72,
                placeholder="Ex: Prefiro cards criativos, curtos e dinâmicos; usar tabelas apenas para classificações/diferenciais; usar fluxogramas em fisiopatologia.",
                key="ia_pref_fc_in",
            )
            est_nt_in = st.text_area(
                "📓 Preferências para Resumos Notion",
                value=ia_perfil.get("estilo_notion", ""),
                height=68,
                placeholder="Ex: Destacar pegadinhas de prova em callout vermelho; incluir doses de 1ª linha e checklist de revisão de véspera.",
                key="ia_pref_nt_in",
            )

            cpi1, cpi2 = st.columns([1.6, 1.0])
            if cpi1.button("💾 Salvar Preferências da IA", type="primary", use_container_width=True, key="btn_save_ia_pref"):
                _salvar_snapshot_ia_perfil("Antes de salvar preferências")
                ia_perfil["ativo"] = ia_ativo_in
                ia_perfil["estilo_geral"] = est_ger_in.strip()
                ia_perfil["estilo_flashcards"] = est_fc_in.strip()
                ia_perfil["estilo_notion"] = est_nt_in.strip()
                ai_engine.definir_preferencias_dinamicas_ia(ia_perfil)
                salvar_dados(dados)
                st.success("✅ Preferências salvas! A próxima chamada da IA já usará seu estilo (versão anterior guardada no histórico).")
                st.rerun()
            if cpi2.button("♻️ Padrão Original", use_container_width=True, key="btn_reset_ia_pref"):
                _salvar_snapshot_ia_perfil("Antes de restaurar padrão original")
                ia_perfil["estilo_geral"] = ""
                ia_perfil["estilo_flashcards"] = ""
                ia_perfil["estilo_notion"] = ""
                ia_perfil["regras_rapidas"] = []
                ai_engine.definir_preferencias_dinamicas_ia(ia_perfil)
                salvar_dados(dados)
                st.info("♻️ Preferências limpas (padrão de fábrica). Se quiser, você pode restaurar a versão anterior abaixo.")
                st.rerun()

            st.markdown("##### ⚡ Regras Rápidas Acumuladas")
            rr_c1, rr_c2 = st.columns([2.4, 0.9])
            nova_regra_ia = rr_c1.text_input(
                "Adicionar nova regra rápida",
                placeholder="Ex: Sempre destacar o exame padrão-ouro em negrito",
                label_visibility="collapsed",
                key="ia_nova_regra_in",
            )
            if rr_c2.button("➕ Adicionar", use_container_width=True, key="btn_add_regra_ia"):
                if nova_regra_ia.strip():
                    _salvar_snapshot_ia_perfil(f"Add regra: {nova_regra_ia.strip()[:35]}")
                    ia_perfil["regras_rapidas"].append(nova_regra_ia.strip())
                    ai_engine.definir_preferencias_dinamicas_ia(ia_perfil)
                    salvar_dados(dados)
                    st.rerun()

            if ia_perfil.get("regras_rapidas"):
                for _ri_idx, _regra_txt in enumerate(list(ia_perfil["regras_rapidas"])):
                    rc_t, rc_b = st.columns([3.5, 0.55])
                    rc_t.markdown(f"• {_regra_txt}")
                    if rc_b.button("❌", key=f"del_regra_ia_{_ri_idx}", help="Remover regra"):
                        _salvar_snapshot_ia_perfil(f"Remover regra: {_regra_txt[:35]}")
                        ia_perfil["regras_rapidas"].pop(_ri_idx)
                        ai_engine.definir_preferencias_dinamicas_ia(ia_perfil)
                        salvar_dados(dados)
                        st.rerun()
            else:
                st.caption("Nenhuma regra rápida ainda — você pode adicionar aqui ou marcar *Memorizar ajuste* direto na aba Cards de Hoje!")

            hist_v = ia_perfil.get("historico_versoes") or []
            if hist_v:
                with st.expander(f"↩️ Histórico de Versões ({len(hist_v)} salvas — voltar em 1 clique)", expanded=False):
                    for _hv_i, _hv in enumerate(hist_v[:10]):
                        hc1, hc2 = st.columns([2.6, 1.0])
                        n_reg_hv = len(_hv.get("regras_rapidas") or [])
                        hc1.markdown(f"**{_hv.get('quando', '')}** — {_hv.get('motivo', 'Versão')} *({n_reg_hv} regra(s))*")
                        if hc2.button("↩️ Restaurar", key=f"rest_ia_v_{_hv_i}", use_container_width=True):
                            _salvar_snapshot_ia_perfil(f"Antes de restaurar versão de {_hv.get('quando', '')}")
                            ia_perfil["estilo_geral"] = _hv.get("estilo_geral", "")
                            ia_perfil["estilo_flashcards"] = _hv.get("estilo_flashcards", "")
                            ia_perfil["estilo_notion"] = _hv.get("estilo_notion", "")
                            ia_perfil["regras_rapidas"] = list(_hv.get("regras_rapidas") or [])
                            ia_perfil["ativo"] = True
                            ai_engine.definir_preferencias_dinamicas_ia(ia_perfil)
                            salvar_dados(dados)
                            st.success(f"↩️ Versão de {_hv.get('quando', '')} restaurada!")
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
            st.markdown(f"- **GitHub Sync (`GITHUB_TOKEN`):** {'✅ Configurado (branch `' + anki_sync._github_data_branch() + '`)' if anki_sync._github_headers()[0] else '⚠️ Apenas local'}")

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

        with st.container(border=True):
            st.subheader("📱 Sincronização Anki no Celular (Android)")
            st.caption(
                "O **AnkiDroid** não possui AnkiConnect nativo, mas o site já está pronto para você usar no **Android** de 2 formas práticas:"
            )
            st.markdown(
                """
                - **Modo 1 — Fila na Nuvem (Recomendado, 4G/5G sem PC ligado):** Puxe a *Agenda de Hoje* no PC (1 clique) → abra o site no Android e responda/otimize cards normalmente → ao voltar ao PC, clique em **🚀 Sincronizar Tudo** (grava respostas, aplica cards V5 e sincroniza AnkiWeb!).
                - **Modo 2 — Tempo Real no Android (Wi-Fi ou Tailscale HTTPS):** Se quiser sincronizar ao vivo direto do celular com o PC ligado, informe abaixo o endereço remoto do seu AnkiConnect (ex.: `https://seu-pc.ts.net` via Tailscale Serve).
                """
            )
            nova_url_anki = st.text_input(
                "Endereço do AnkiConnect (padrão PC: http://127.0.0.1:8765)",
                value=anki_url_ativa,
                placeholder="http://127.0.0.1:8765 ou https://seu-pc.ts.net",
                key="cfg_anki_url_in",
            )
            ca_u1, ca_u2 = st.columns(2)
            if ca_u1.button("💾 Salvar URL Anki", type="primary", use_container_width=True):
                cfg["anki_connect_url"] = (nova_url_anki or anki_sync.ANKI_URL_PADRAO).strip().rstrip("/")
                salvar_dados(dados)
                st.success(f"URL salva: `{cfg['anki_connect_url']}`")
                st.rerun()
            if ca_u2.button("🧪 Testar Conexão Anki", use_container_width=True):
                ok_au, msg_au = anki_sync.check_anki_connection(url=(nova_url_anki or anki_url_ativa).strip())
                if ok_au:
                    st.success(f"✅ {msg_au}")
                else:
                    st.warning(f"⚠️ Não alcançado pelo servidor ({msg_au}). Em rede local/Tailscale privado, o navegador do celular ainda pode conectar diretamente.")

            with st.expander("⚙️ Configuração do AnkiConnect no PC (para acesso pelo celular / Wi-Fi / Tailscale)"):
                st.markdown(
                    """
                    No **Anki Desktop** → *Ferramentas → Extensões → AnkiConnect → Configuração*, deixe assim e reinicie o Anki:
                    ```json
                    {
                        "apiKey": null,
                        "apiLogPath": null,
                        "ignoreOriginList": [],
                        "webBindAddress": "0.0.0.0",
                        "webBindPort": 8765,
                        "webCorsOriginList": ["*"]
                    }
                    ```
                    💡 **Dica de ouro (Android + Streamlit Cloud HTTPS):** para sincronizar ao vivo no 4G/5G com o PC ligado, instale o **Tailscale** (gratuito) no PC e no Android e rode no PC: `tailscale serve --bg 8765` → cole a URL `https://seu-pc.tailXXXX.ts.net` acima!
                    """
                )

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
