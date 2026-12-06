import html
import json
import os
import time
import re
from datetime import date, datetime
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

st.set_page_config(
    page_title="Central de Estudos • Residência",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

MODELO_IA_PADRAO = "gemini-4-hydrogen"
ARQUIVO_DADOS = Path("dados_estudos.json")

GRANDES_AREAS = [
    "Clínica Médica",
    "Cirurgia Geral",
    "Neurologia / Neurocirurgia",
    "Ginecologia e Obstetrícia",
    "Pediatria",
    "Medicina Preventiva",
]

PROMPT_SISTEMA_FLASHCARD_V4 = """
Você é um tutor médico especialista em aprovação para provas de Residência Medica no Brasil.
Crie ou melhore flashcards de alto rendimento (Spaced Repetition) em Português Brasileiro, unindo rigor clínico, escaneabilidade imediata, zero textão e design visual limpo em HTML inline, prontos para importação direta no Anki/AnkiDroid sem erros.

REGRAS ABSOLUTAS DE EXPORTAÇÃO (PRIORIDADE MÁXIMA):
1. Bloqueio de imagens: Output 100% textual. Nunca inclua tags <img> ou mídia.
2. Um card por linha: Cada flashcard deve ocupar EXATAMENTE uma linha contínua, sem quebras de linha \\n dentro do HTML do mesmo card e sem linhas em branco entre cards.
3. Separador exclusivo ( | ): Separe a Frente (Pergunta) do Verso (Resposta) usando EXCLUSIVAMENTE ' | ' (espaço, pipe, espaço). Nunca use '|' dentro do conteúdo do card.
4. Ponto e vírgula (;) restrito ao CSS: Use ';' APENAS dentro de atributos style="...". Nunca use ';' no texto corrido e nunca use entidades HTML com ponto e vírgula (&lt;, &gt;, &le;, &ge;).
5. Zero Markdown: Nunca use *, **, _ ou # para formatação. Use exclusivamente tags HTML (<b>, <i>, <br>, <ul>, <ol>, <li>, <table>, <div>, <span>, <hr>).
6. Texto limpo: Nunca inclua citações como [1].
7. Retorne APENAS as linhas dos cards, sem cercas de código ``` e sem comentários antes ou depois.

TIPOGRAFIA, SÍMBOLOS E TÓPICOS:
- Operadores matemáticos Unicode: Use sempre ≥ e ≤ em vez de >= e <=. Use < e > com espaço (ex.: < 2500 g, ≥ 37 sem, ≤ 48 h).
- Tópicos verticais para 2 ou mais opções/critérios/cenários: Sempre que listar 2 ou mais opções, fases, doses ou critérios, coloque-os em tópicos um acima do outro usando <ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; line-height:1.5;"><li>...</li><li>...</li></ul> ou ▸ em linhas separadas dentro de subcards. Nunca junte 2 critérios na mesma linha separados por • ou hífen.
- Símbolos limpos: Nunca use -> em listas. Reserve → apenas para fluxogramas causais (Causa → Processo → Clínica).
- Anti-textão: Proibido parágrafos com mais de 2 linhas. Máximo 3 módulos no verso + rodapé discreto.
- CSS translúcido com rgba para funcionar tanto no Modo Claro quanto no Modo Escuro do AnkiDroid.

COMPONENTES HTML INLINE DE REFERÊNCIA:
- Frente Direta: <div style="text-align:center; font-size:17px;">Pergunta direta com <b>termo-chave</b> em destaque?</div>
- Frente com Badge: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CONDUTA</span><div style="font-size:17px;">Pergunta objetiva com <span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">valor-chave</span>?</div></div>
- Frente Vinheta: <div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> Vinheta curta.</div><div style="text-align:center; font-size:16px;"><b>Pergunta?</b></div>
- Frente Comparativa: <div style="text-align:center; font-size:17px;"><span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição A</span> <span style="font-size:13px; opacity:0.7;">vs</span> <span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição B</span><div style="margin-top:8px; font-size:15px;">Como diferenciar?</div></div>
- Verso Resposta Principal: <div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;"><div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px;">Resposta central</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;"><li><b>Opção 1:</b> Detalhe</li><li><b>Opção 2:</b> Detalhe</li></ul></div>
- Verso Cards Lado a Lado: <table style="width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px;"><tr><td style="width:50%; vertical-align:top; background:rgba(30,136,229,0.12); border-top:3px solid #1e88e5; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#1e88e5; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO A</div>▸ Ponto 1<br>▸ Ponto 2</td><td style="width:50%; vertical-align:top; background:rgba(142,36,170,0.12); border-top:3px solid #ab47bc; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#ab47bc; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO B</div>▸ Ponto 1<br>▸ Ponto 2</td></tr></table>
- Verso Fluxograma: <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO</div><div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;"><span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Causa</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Processo</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Clínica</b></span></div>
- Verso Conduta: <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA</div><div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"><ol style="margin:0; padding-left:18px; line-height:1.5;"><li><b>Imediato:</b> Ação 1.</li><li><b>Depois:</b> Ação 2.</li></ol></div>
- Rodapé obrigatório: <div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">Especialidade / Subtema</div>
"""


def carregar_dados_locais() -> dict:
    if ARQUIVO_DADOS.exists():
        try:
            return json.loads(ARQUIVO_DADOS.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"erros": [], "baralho_sessao": []}


def salvar_dados_locais(dados: dict):
    ARQUIVO_DADOS.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


def ativar_cola_print():
    components.html(
        """
        <script>
        (function() {
            let doc = window.parent.document;
            if (!doc || window.parent._studyPasteOn) return;
            window.parent._studyPasteOn = true;
            doc.addEventListener("paste", function(e) {
                const cd = e.clipboardData;
                if (!cd || !cd.items) return;
                const files = [];
                for (let i = 0; i < cd.items.length; i++) {
                    if (cd.items[i].kind === "file") {
                        const f = cd.items[i].getAsFile();
                        if (f) files.push(new File([f], "print_estudo.png", { type: f.type || "image/png" }));
                    }
                }
                if (!files.length) return;
                const dz = doc.querySelector('[data-testid="stFileUploaderDropzone"]');
                const inp = dz && dz.querySelector('input[type="file"]');
                if (!inp) return;
                e.preventDefault();
                const dt = new DataTransfer();
                files.forEach(f => dt.items.add(f));
                inp.files = dt.files;
                inp.dispatchEvent(new Event("change", { bubbles: true }));
            }, true);
        })();
        </script>
        """,
        height=0,
        width=0,
    )
    
def gerar_flashcards_ia(
    api_key: str,
    tema: str,
    material: str,
    qtd: int,
    foco: str,
    modelo: str = MODELO_IA_PADRAO,
    anexos=None,
) -> list[str]:    
    if not api_key:
        raise ValueError("Configure sua GEMINI_API_KEY na barra lateral ou no arquivo .env.")
    client = genai.Client(api_key=api_key)
    prompt = (
        f"{PROMPT_SISTEMA_FLASHCARD_V4}\n\n"
        f"ESPECIALIDADE / SUBTEMA PARA O RODAPÉ: {tema or 'Identificar pelo conteúdo'}\n"
        f"QUANTIDADE APROXIMADA DE CARDS: {qtd}\n"
        f"FOCO PEDAGÓGICO: {foco}\n\n"
        f"CONTEÚDO BASE (RESUMO / QUESTÃO / AULA):\n{material}"
    )
    conteudos = [prompt]
    for nome, dados in anexos or []:
        ext = Path(nome).suffix.lower()
        mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext)
        if mime:
            conteudos.append(types.Part.from_bytes(data=dados, mime_type=mime))

    modelos_tentativa = [modelo, "gemini-3.5-flash-lite" if modelo == "gemini-4-hydrogen" else "gemini-4-hydrogen"]
    resp = None
    ultimo_erro = None
    for idx_m, mod_atual in enumerate(modelos_tentativa):
        for tentativa in range(2):
            try:
                resp = client.models.generate_content(
                    model=mod_atual,
                    contents=conteudos,
                    config=types.GenerateContentConfig(temperature=0.2),
                )
                break
            except Exception as err_api:
                ultimo_erro = err_api
                msg_err = str(err_api)
                if "503" in msg_err or "429" in msg_err or "UNAVAILABLE" in msg_err:
                    time.sleep(2 * (tentativa + 1))
                    continue
                raise
        if resp is not None:
            break
    if resp is None and ultimo_erro:
        raise ultimo_erro
    bruto = (resp.text or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\n?", "", bruto)
    bruto = re.sub(r"\n?```$", "", bruto)

    linhas_validas = []
    for linha in bruto.splitlines():
        l = linha.strip()
        if " | " in l:
            frente, verso = l.split(" | ", 1)
            verso_limpo = verso.replace(" | ", " / ")
            linhas_validas.append(f"{frente.strip()} | {verso_limpo.strip()}")
    return linhas_validas


def validar_card_v4(linha: str) -> list[str]:
    avisos = []
    if linha.count(" | ") != 1:
        avisos.append("Separador ' | ' inválido")
    if ">=" in linha or "<=" in linha:
        avisos.append("Contém >= ou <= (trocar por ≥ / ≤)")
    if "->" in linha:
        avisos.append("Contém '->'")
    sem_style = re.sub(r'style="[^"]*"', "", linha)
    if ";" in sem_style:
        avisos.append("Ponto e vírgula fora de style")
    return avisos


def renderizar_preview_anki(cards: list[str], modo_escuro: bool):
    bg_card = "#1E293B" if modo_escuro else "#FFFFFF"
    txt_card = "#F1F5F9" if modo_escuro else "#0F172A"
    borda = "#334155" if modo_escuro else "#CBD5E1"

    blocos = []
    for idx, c in enumerate(cards, 1):
        if " | " not in c:
            continue
        frente, verso = c.split(" | ", 1)
        blocos.append(
            f'<div style="background:{bg_card};color:{txt_card};border:1px solid {borda};border-radius:14px;padding:16px;margin-bottom:14px;font-family:sans-serif;">'
            f'<div style="font-size:11px;opacity:0.6;margin-bottom:8px;">CARD #{idx} • FRENTE</div>'
            f'<div>{frente}</div>'
            f'<hr style="border:none;border-top:1px dashed {borda};margin:14px 0;">'
            f'<div style="font-size:11px;opacity:0.6;margin-bottom:8px;">VERSO</div>'
            f'<div>{verso}</div>'
            f'</div>'
        )
    html_final = f"<html><body style='margin:0;padding:4px;background:transparent;'>{''.join(blocos)}</body></html>"
    components.html(html_final, height=min(780, max(260, len(cards) * 240)), scrolling=True)


# ---------------------------------------------------------------------------
# ESTADO E SIDEBAR
# ---------------------------------------------------------------------------
if "dados_estudo" not in st.session_state:
    st.session_state["dados_estudo"] = carregar_dados_locais()
if "nav_estudo" not in st.session_state:
    st.session_state["nav_estudo"] = "🃏 Criador de Flashcards V4"
if "_prefill_fc_tema" in st.session_state:
    st.session_state["inp_fc_tema"] = st.session_state.pop("_prefill_fc_tema")
if "_prefill_fc_mat" in st.session_state:
    st.session_state["inp_fc_mat"] = st.session_state.pop("_prefill_fc_mat")


# Bloqueio de acesso privado (exige APP_SENHA configurada nos Secrets)
senha_mestra = ""
try:
    senha_mestra = st.secrets.get("APP_SENHA", "")
except Exception:
    pass
senha_mestra = senha_mestra or os.getenv("APP_SENHA", "")

if senha_mestra:
    if not st.session_state.get("autenticado_estudos"):
        st.markdown("## 🔒 Acesso Restrito • Residência Hub")
        senha_dig = st.text_input("Digite sua senha de acesso:", type="password")
        if st.button("Entrar", type="primary"):
            if senha_dig == senha_mestra:
                st.session_state["autenticado_estudos"] = True
                st.rerun()
            else:
                st.error("Senha incorreta.")
        st.stop()

ativar_cola_print()

# Chave carregada APENAS no servidor (nunca exposta no campo de texto)
api_key_servidor = ""
try:
    api_key_servidor = st.secrets.get("GEMINI_API_KEY", "")
except Exception:
    pass
api_key_servidor = api_key_servidor or os.getenv("GEMINI_API_KEY", "")

with st.sidebar:
    st.markdown("## 🧠 Residência Hub")
    st.caption("Foco • Repetição Espaçada • Alta Performance")
    pagina = st.radio(
        "Módulos",
        ["🃏 Criador de Flashcards V4", "🎯 Caderno de Erros & Questões"],
        key="nav_estudo",
        label_visibility="collapsed",
    )
    st.divider()

    if api_key_servidor:
        st.success("🔑 API Key conectada no servidor", icon="✅")
        api_key = api_key_servidor
    else:
        api_key = st.text_input(
            "GEMINI_API_KEY (opcional):",
            type="password",
            placeholder="Cole sua chave AIza...",
        )

    modelo_escolhido = st.selectbox(
        "Modelo Gemini:",
        ["gemini-4-hydrogen", "gemini-3.5-flash-lite"],
        index=0,
    )
    dados_st = st.session_state["dados_estudo"]
    st.caption(f"📊 {len(dados_st['erros'])} erros registrados • 🃏 {len(dados_st['baralho_sessao'])} cards acumulados")

# ---------------------------------------------------------------------------
# MÓDULO 1: CRIADOR DE FLASHCARDS V4 (ANKI)
# ---------------------------------------------------------------------------
if pagina == "🃏 Criador de Flashcards V4":
    st.title("🃏 Gerador de Flashcards V4 (Anki / AnkiDroid)")
    st.caption("Gera cards em HTML inline translúcido, 1 por linha, separados por `|` e validados contra quebra de importação.")

    with st.container(border=True):
        c1, c2, c3 = st.columns([2, 1.3, 1])
        with c1:
            tema_fc = st.text_input(
                "Especialidade / Subtema (rodapé):",
                key="inp_fc_tema",
                placeholder="Ex.: Neurocirurgia / TCE • Cardiologia / SCA",
            )
        with c2:
            foco_fc = st.selectbox(
                "Estilo predominante:",
                [
                    "Adaptativo (escolher melhor layout por conceito)",
                    "Pegadinhas e exceções de prova",
                    "Conduta, escores e valores de corte",
                    "Diagnóstico diferencial (X vs Y)",
                ],
            )
        with c3:
            qtd_fc = st.number_input("Qtd. de cards:", min_value=1, max_value=25, value=5)

        material_fc = st.text_area(
            "Cole seu resumo do Notion, trecho de aula, questão comentada ou flashcard antigo para melhorar:",
            key="inp_fc_mat",
            height=190,
            placeholder="Cole aqui o conteúdo ou um card antigo que você quer transformar no padrão V4...",
        )
        up_fc = st.file_uploader(
            "Ou cole um print (`Ctrl + V`) / envie PDF da questão ou slide:",
            type=["pdf", "png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="up_fc_files",
        )

        if st.button("✨ Gerar Flashcards V4 Prontos para o Anki", type="primary", use_container_width=True):
            if not material_fc.strip() and not up_fc:
                st.warning("Cole um conteúdo, resumo ou print primeiro.")
            else:
                anexos = [(f.name, f.getvalue()) for f in up_fc or []]
                with st.spinner("Montando cards V4 com HTML inline..."):
                    try:
                        novos_cards = gerar_flashcards_ia(
                            api_key,    
                            tema_fc, 
                            material_fc, 
                            qtd_fc, 
                            foco_fc, 
                            modelo=modelo_escolhido, 
                            anexos=anexos
                        )                        
                        st.session_state["cards_atuais"] = novos_cards
                        st.session_state["txt_cards_edit"] = "\n".join(novos_cards)
                    except Exception as e:
                        st.error(f"Erro ao gerar cards: {e}")

    if st.session_state.get("cards_atuais"):
        st.markdown("---")
        tab_copy, tab_prev, tab_edit = st.tabs([
            "📋 Copiar / Baixar para o Anki",
            "👁️ Pré-visualização AnkiDroid",
            "✏️ Editar HTML Bruto",
        ])

        with tab_edit:
            txt_editado = st.text_area(
                "Edite diretamente (1 card por linha, separado por ' | '):",
                key="txt_cards_edit",
                height=240,
            )
            cards_lista = [l.strip() for l in txt_editado.splitlines() if " | " in l]

        with tab_copy:
            for i, c in enumerate(cards_lista, 1):
                probs = validar_card_v4(c)
                if probs:
                    st.warning(f"Card #{i}: {', '.join(probs)}")
            bloco_anki = "\n".join(cards_lista)
            st.code(bloco_anki, language=None)

            b1, b2 = st.columns(2)
            with b1:
                st.download_button(
                    f"⬇️ Baixar .TXT para Importar no Anki ({len(cards_lista)} cards)",
                    data=bloco_anki.encode("utf-8"),
                    file_name=f"anki_v4_{date.today().isoformat()}.txt",
                    mime="text/plain",
                    type="primary",
                    use_container_width=True,
                )
            with b2:
                if st.button("➕ Acumular no Baralho da Sessão", use_container_width=True):
                    dados_st["baralho_sessao"].extend(cards_lista)
                    salvar_dados_locais(dados_st)
                    st.toast(f"✅ {len(cards_lista)} cards adicionados ao baralho acumulado!")

        with tab_prev:
            modo_prev = st.radio("Simular tema do AnkiDroid:", ["Modo Escuro", "Modo Claro"], horizontal=True)
            renderizar_preview_anki(cards_lista, modo_escuro=(modo_prev == "Modo Escuro"))

    if dados_st["baralho_sessao"]:
        with st.expander(f"📦 Baralho Acumulado ({len(dados_st['baralho_sessao'])} cards prontos para importação única)", expanded=False):
            tudo_txt = "\n".join(dados_st["baralho_sessao"])
            st.code(tudo_txt, language=None)
            bc1, bc2 = st.columns([3, 1])
            with bc1:
                st.download_button(
                    "⬇️ Baixar Baralho Completo (.TXT)",
                    data=tudo_txt.encode("utf-8"),
                    file_name=f"baralho_completo_{date.today().isoformat()}.txt",
                    mime="text/plain",
                    use_container_width=True,
                )
            with bc2:
                if st.button("🗑️ Zerar baralho", use_container_width=True):
                    dados_st["baralho_sessao"] = []
                    salvar_dados_locais(dados_st)
                    st.rerun()

# ---------------------------------------------------------------------------
# MÓDULO 2: CADERNO DE ERROS & QUESTÕES HIGH-YIELD
# ---------------------------------------------------------------------------
elif pagina == "🎯 Caderno de Erros & Questões":
    st.title("🎯 Caderno de Erros & Questões")
    st.caption("Registre os pontos cegos de simulados e transforme cada erro em flashcard V4 com 1 clique.")

    with st.expander("➕ Registrar Novo Erro / Conceito de Prova", expanded=True):
        e1, e2, e3 = st.columns([1.4, 1.6, 1.2])
        with e1:
            area_err = st.selectbox("Grande Área:", GRANDES_AREAS)
        with e2:
            tema_err = st.text_input("Assunto específico:", placeholder="Ex.: Hemorragia Subaracnoidea / Escala de Fisher")
        with e3:
            motivo_err = st.selectbox(
                "Tipo de erro:",
                ["Lacuna teórica", "Pegadinha / Exceção", "Escore / Valor de corte", "Conduta / Fluxograma"],
            )

        conc_err = st.text_area(
            "O que você errou e qual é a regra correta que não pode mais esquecer?",
            height=120,
            placeholder="Ex.: Confundi indicação de nimodipino na HSA aneurismática — deve ser iniciado para TODOS os pacientes (60 mg VO 4/4h por 21 dias) para prevenir isquemia cerebral tardia, e não apenas quando já há vasoespasmo...",
        )
        banca_err = st.text_input("Banca / Prova (opcional):", placeholder="Ex.: USP-SP 2026 • SUS-SP • ENARE")

        if st.button("💾 Salvar no Caderno de Erros", type="primary", use_container_width=True):
            if not tema_err.strip() or not conc_err.strip():
                st.warning("Preencha o assunto e o conceito aprendido.")
            else:
                dados_st["erros"].insert(
                    0,
                    {
                        "id": datetime.now().strftime("%Y%m%d%H%M%S%f"),
                        "data": date.today().strftime("%d/%m/%Y"),
                        "area": area_err,
                        "tema": tema_err.strip(),
                        "motivo": motivo_err,
                        "conceito": conc_err.strip(),
                        "banca": banca_err.strip(),
                    },
                )
                salvar_dados_locais(dados_st)
                st.toast("✅ Erro salvo no caderno!")
                st.rerun()

    st.markdown("---")
    f1, f2 = st.columns([1.5, 2.5])
    with f1:
        filtro_area = st.selectbox("Filtrar por Área:", ["Todas"] + GRANDES_AREAS)
    with f2:
        busca_err = st.text_input("🔎 Buscar tema, conceito ou banca:", placeholder="Ex.: Fisher, USP, nimodipino...")

    erros_filtrados = dados_st["erros"]
    if filtro_area != "Todas":
        erros_filtrados = [e for e in erros_filtrados if e["area"] == filtro_area]
    if busca_err.strip():
        tb = busca_err.strip().lower()
        erros_filtrados = [
            e for e in erros_filtrados
            if tb in e["tema"].lower() or tb in e["conceito"].lower() or tb in e.get("banca", "").lower()
        ]

    if not erros_filtrados:
        st.info("Nenhum registro encontrado. Adicione acima os pontos que errar nas questões!")
    else:
        for item in erros_filtrados:
            with st.container(border=True):
                c_info, c_btn1, c_btn2 = st.columns([4.2, 1.5, 0.5])
                with c_info:
                    banca_tag = f" • `{item['banca']}`" if item.get("banca") else ""
                    st.markdown(f"**{item['area']}** — **{item['tema']}**{banca_tag}")
                    st.caption(f"📅 {item['data']} • 🏷️ {item['motivo']}")
                    st.write(item["conceito"])
                with c_btn1:
                    if st.button("🃏 Virar Card V4", key=f"fc_{item['id']}", type="primary", use_container_width=True):
                        st.session_state["_prefill_fc_tema"] = f"{item['area']} / {item['tema']}"
                        st.session_state["_prefill_fc_mat"] = f"Tipo de erro: {item['motivo']}\nConceito-chave: {item['conceito']}"
                        st.session_state["nav_estudo"] = "🃏 Criador de Flashcards V4"
                        st.rerun()
                with c_btn2:
                    if st.button("🗑️", key=f"del_{item['id']}", use_container_width=True):
                        dados_st["erros"] = [e for e in dados_st["erros"] if e["id"] != item["id"]]
                        salvar_dados_locais(dados_st)
                        st.rerun()
