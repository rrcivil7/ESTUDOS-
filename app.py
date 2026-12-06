import base64
import sqlite3
import tempfile
import urllib.request
import zipfile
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
st.markdown(
    """
    <style>
        /* Fundo geral e tipografia clínica */
        .stApp {
            background-color: #F8FAFC;
            color: #0F172A;
        }
        /* Barra lateral */
        section[data-testid="stSidebar"] {
            background-color: #EEF2F6;
            border-right: 1px solid #CBD5E1;
        }
        /* Títulos mais compactos e elegantes */
        h1 {
            font-size: 1.85rem !important;
            font-weight: 700 !important;
            color: #0F172A !important;
            letter-spacing: -0.02em;
        }
        h2, h3 {
            color: #0369A1 !important;
            font-weight: 600 !important;
        }
        /* Cartões / containers com borda suave */
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0 !important;
            border-radius: 12px !important;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
        }
        /* Botões primários em azul institucional */
        button[kind="primary"] {
            background: linear-gradient(135deg, #0284C7 0%, #0369A1 100%) !important;
            color: #FFFFFF !important;
            border: none !important;
            border-radius: 10px !important;
            font-weight: 600 !important;
            box-shadow: 0 2px 6px rgba(2, 132, 199, 0.25);
        }
        button[kind="primary"]:hover {
            background: linear-gradient(135deg, #0369A1 0%, #075985 100%) !important;
            box-shadow: 0 4px 10px rgba(2, 132, 199, 0.35);
        }
        /* Inputs e áreas de texto */
        .stTextInput input, .stTextArea textarea, div[data-baseweb="select"] > div {
            background-color: #FFFFFF !important;
            border-color: #CBD5E1 !important;
            border-radius: 8px !important;
            color: #0F172A !important;
        }
        /* Abas (Tabs) */
        button[data-baseweb="tab"] {
            font-weight: 600 !important;
            color: #475569 !important;
        }
        button[data-baseweb="tab"][aria-selected="true"] {
            color: #0284C7 !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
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
Você é um tutor médico especialista em aprovação para provas de Residência Médica no Brasil.
Crie ou melhore flashcards de alto rendimento (Spaced Repetition) em Português Brasileiro, unindo rigor clínico, escaneabilidade imediata, zero textão e design visual limpo em HTML inline, prontos para importação direta no Anki/AnkiDroid sem erros.

INTELIGÊNCIA PEDAGÓGICA (OBRIGATÓRIA):
- Mesmo quando o usuário enviar apenas uma pergunta curta (ex.: caso de PBE em Síndrome Nefrótica), enriqueça o verso com: (1) Resposta Principal objetiva, (2) Conduta/Esquema prático com doses ou exames, e (3) Quadro de Pegadinha ou Mecanismo mostrando o agente etiológico clássico vs. exceções de prova.
- Identifique o tipo de conhecimento antes de montar cada card:
  1. Diagnóstico Diferencial (X vs Y): Frente comparativa; verso com Cards Lado a Lado (2 colunas) ou Tabela Comparativa.
  2. Escores, Critérios ou Valores de Corte: Frente com badge; verso com Resposta Principal em tópicos verticais + Tabela + Quadro de Pegadinha.
  3. Fisiopatologia / Mecanismo: Frente de por que/como; verso com resposta + Fluxograma Causal (A → B → C).
  4. Conduta / Emergência: Frente com Vinheta Clínica curta destacando gatilhos; verso com Resposta Principal + Conduta em Passos (1, 2, 3) + alerta/pegadinha.
  5. Tríades / Sinais Patognomônicos: Frente direta; verso com Grade de Chips/Pílulas + Mnemônico.

REGRAS ABSOLUTAS DE EXPORTAÇÃO (PRIORIDADE MÁXIMA):
1. Output 100% textual (nunca use <img>).
2. Um card por linha contínua, sem quebras de linha \\n dentro do HTML do mesmo card e sem linhas em branco entre cards.
3. Separe Frente e Verso EXCLUSIVAMENTE com ' | ' (espaço, pipe, espaço). Nunca use '|' dentro do conteúdo.
4. Use ';' APENAS dentro de atributos style="...". Nunca use ';' no texto corrido e nunca use entidades HTML (&lt;, &gt;, &le;, &ge;).
5. Zero Markdown (*, **, _, #). Use exclusivamente tags HTML (<b>, <i>, <br>, <ul>, <ol>, <li>, <table>, <div>, <span>, <hr>).
6. Retorne APENAS as linhas dos cards, sem cercas de código e sem comentários fora dos cards.

TIPOGRAFIA E ANTI-TEXTÃO:
- Use sempre ≥ e ≤ em vez de >= e <=. Use < e > com espaço (< 2500 g, ≥ 37 sem).
- Sempre que listar 2 ou mais opções, fases, doses ou critérios, empilhe em tópicos verticais usando <ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; line-height:1.5;"><li>...</li><li>...</li></ul> ou ▸ em linhas separadas. Nunca junte 2 critérios na mesma linha separados por • ou hífen.
- Nunca use -> em listas. Reserve → apenas para fluxogramas causais.
- Proibido parágrafos com mais de 2 linhas. Máximo 3 módulos no verso + rodapé discreto.
- Todo CSS usa rgba translúcido para funcionar no Modo Claro e no Modo Escuro do AnkiDroid.

ARSENAL DE COMPONENTES HTML INLINE:
- Frente Direta: <div style="text-align:center; font-size:17px;">Pergunta direta com <b>termo-chave</b> em destaque?</div>
- Frente com Badge: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CONDUTA</span><div style="font-size:17px;">Pergunta objetiva com <span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">valor-chave</span>?</div></div>
- Frente Vinheta Clínica: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CASO CLÍNICO</span></div><div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> Vinheta curta com gatilhos.</div><div style="text-align:center; font-size:16px;"><b>Pergunta objetiva?</b></div>- Frente Comparativa: <div style="text-align:center; font-size:17px;"><span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição A</span> <span style="font-size:13px; opacity:0.7;">vs</span> <span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição B</span><div style="margin-top:8px; font-size:15px;">Como diferenciar na prova?</div></div>
- Verso 1 (Resposta Principal Azul): <div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;"><div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px;">Resposta central curta</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;"><li><b>Opção 1:</b> Detalhe 1</li><li><b>Opção 2:</b> Detalhe 2</li></ul></div>
- Verso 2 (Tabela Limpa): <table style="width:100%; border-collapse:collapse; font-size:13px; margin-bottom:10px; text-align:center;"><tr style="background:rgba(30,136,229,0.18);"><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Critério</b></th><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Conduta A</b></th><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Conduta B</b></th></tr><tr style="background:rgba(255,193,7,0.15);"><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Caso destacado</b></td><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Valor 1</b></td><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);">Valor 2</td></tr></table>
- Verso 3 (Quadro de Pegadinha Estruturado): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA - QUEM ENTRA E QUEM FICA FORA</div><div style="background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; padding:10px 8px; margin-bottom:10px; font-size:12.5px;"><div style="text-align:center; margin-bottom:9px; padding-bottom:8px; border-bottom:1px solid rgba(229,57,53,0.22);"><span style="display:inline-block; background:rgba(229,57,53,0.20); color:#e53935; padding:2px 10px; border-radius:10px; font-weight:bold; font-size:11px; letter-spacing:0.8px; margin-bottom:5px;">⚡ REGRA-CHAVE</span><div style="font-size:12.5px; margin-bottom:4px;">Frase curta de resumo:</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:12.5px; line-height:1.5;"><li><b>Critério 1:</b> Valor 1</li><li><b>Critério 2:</b> Valor 2</li></ul></div><table style="width:100%; border-collapse:separate; border-spacing:6px 0; font-size:12px;"><tr><td style="width:50%; vertical-align:top; background:rgba(67,160,71,0.11); border-top:3px solid #43a047; border-radius:6px; padding:7px; text-align:left;"><div style="color:#43a047; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(67,160,71,0.25);">✅ ENTRA NA REGRA</div><div style="line-height:1.5; margin-bottom:7px;">▸ Cenário A<br>▸ Cenário B</div><div style="background:rgba(67,160,71,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;">💊 <b>Conduta:</b> Resumo</div></td><td style="width:50%; vertical-align:top; background:rgba(128,128,128,0.11); border-top:3px solid #78909c; border-radius:6px; padding:7px; text-align:left;"><div style="color:#90a4ae; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(120,144,156,0.25);">⛔ CASO DIFERENTE</div><div style="line-height:1.5; margin-bottom:7px;">▸ <b>Com FR:</b> Conduta X<br>▸ <b>Sem FR:</b> Conduta Y</div><div style="background:rgba(128,128,128,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;">💊 <b>Fixa:</b> Resumo</div></td></tr></table></div>
- Verso 4 (Cards Lado a Lado): <table style="width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px;"><tr><td style="width:50%; vertical-align:top; background:rgba(30,136,229,0.12); border-top:3px solid #1e88e5; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#1e88e5; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO A</div>▸ Ponto 1<br>▸ Ponto 2</td><td style="width:50%; vertical-align:top; background:rgba(142,36,170,0.12); border-top:3px solid #ab47bc; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#ab47bc; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO B</div>▸ Ponto 1<br>▸ Ponto 2</td></tr></table>
- Verso 5 (Fluxograma Laranja): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO</div><div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;"><span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Causa</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Processo</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Clínica</b></span></div>
- Verso 6 (Grade de Chips Ciano): <div style="text-align:center; margin-bottom:10px;"><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>1.</b> Item A</span><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>2.</b> Item B</span></div>
- Verso 7 (Conduta em Passos Verde): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA</div><div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"><ol style="margin:0; padding-left:18px; line-height:1.5;"><li><b>Imediato:</b> Ação 1.</li><li><b>Depois:</b> Ação 2.</li></ol></div>
- Verso 8 (Mnemônico / Dica Roxo): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#ab47bc; margin-bottom:3px; text-align:left;">💡 MNEMÔNICO</div><div style="background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"><b>SIGLA:</b> Destaque curto.</div>
- Verso 9 (Rodapé Obrigatório): <div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">Especialidade / Subtema</div>
"""


def carregar_dados_locais() -> dict:
    if ARQUIVO_DADOS.exists():
        try:
            return json.loads(ARQUIVO_DADOS.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "erros": [],
        "baralho_sessao": [],
        "revisoes": [],
        "simulados": [],
        "resumos": [],
        "editais": [],
    }


def salvar_dados_locais(dados: dict):
    ARQUIVO_DADOS.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")

def _github_headers():
    token = ""
    try:
        token = st.secrets.get("GITHUB_TOKEN", "")
    except Exception:
        pass
    token = token or os.getenv("GITHUB_TOKEN", "")
    if not token:
        return None, None
    repo = "rrcivil7/ESTUDOS-"
    try:
        repo = st.secrets.get("GITHUB_REPO", repo)
    except Exception:
        pass
    return token, repo


def carregar_acervo_nuvem() -> list[dict]:
    """Lê o acervo permanente salvo no GitHub (ou local como fallback)."""
    token, repo = _github_headers()
    caminho_local = Path("acervo_anki.json")
    if token and repo:
        url = f"https://api.github.com/repos/{repo}/contents/acervo_anki.json"
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                payload = json.loads(r.read().decode("utf-8"))
                conteudo = base64.b64decode(payload["content"]).decode("utf-8")
                dados = json.loads(conteudo)
                caminho_local.write_text(conteudo, encoding="utf-8")
                return dados
        except Exception:
            pass
    if caminho_local.exists():
        try:
            return json.loads(caminho_local.read_text(encoding="utf-8"))
        except Exception:
            pass
    return []


def salvar_acervo_nuvem(acervo: list[dict]) -> bool:
    """Sincroniza o acervo de flashcards diretamente no GitHub."""
    conteudo_str = json.dumps(acervo, ensure_ascii=False, indent=2)
    Path("acervo_anki.json").write_text(conteudo_str, encoding="utf-8")
    token, repo = _github_headers()
    if not (token and repo):
        return False

    url = f"https://api.github.com/repos/{repo}/contents/acervo_anki.json"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    sha_atual = None
    try:
        req_get = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req_get, timeout=8) as r:
            sha_atual = json.loads(r.read().decode("utf-8")).get("sha")
    except Exception:
        pass

    body = {
        "message": f"Sync acervo Anki ({len(acervo)} cards)",
        "content": base64.b64encode(conteudo_str.encode("utf-8")).decode("utf-8"),
    }
    if sha_atual:
        body["sha"] = sha_atual

    try:
        req_put = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="PUT",
        )
        with urllib.request.urlopen(req_put, timeout=12):
            return True
    except Exception:
        return False


def extrair_cards_apkg(bytes_arquivo: bytes) -> list[dict]:
    """Extrai frente, verso e tags diretamente de um backup .apkg do Anki/AnkiDroid."""
    cards_extraidos = []
    with tempfile.TemporaryDirectory() as tmpdir:
        caminho_zip = Path(tmpdir) / "deck.apkg"
        caminho_zip.write_bytes(bytes_arquivo)
        with zipfile.ZipFile(caminho_zip, "r") as zf:
            nomes = zf.namelist()
            db_nome = next((n for n in nomes if n in ("collection.anki21", "collection.anki2")), None)
            if not db_nome:
                return []
            caminho_db = Path(zf.extract(db_nome, tmpdir))

        conn = sqlite3.connect(str(caminho_db))
        cur = conn.cursor()
        cur.execute("SELECT flds, tags FROM notes")
        for flds, tags in cur.fetchall():
            partes = flds.split("\x1f")
            frente = partes[0].strip() if len(partes) > 0 else ""
            verso = partes[1].strip() if len(partes) > 1 else ""
            if frente:
                cards_extraidos.append({
                    "frente": frente,
                    "verso": verso,
                    "tags": tags.strip(),
                    "origem": "Anki (.apkg)",
                })
        conn.close()
    return cards_extraidos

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
    prompt_usuario = (
        f"ESPECIALIDADE / SUBTEMA PARA O RODAPÉ: {tema or 'Identificar pelo conteúdo'}\n"
        f"QUANTIDADE DE CARDS: {qtd}\n"
        f"FOCO PEDAGÓGICO: {foco}\n\n"
        f"MATERIAL / PERGUNTA BASE:\n{material}"
    )
    conteudos = [prompt_usuario]
    for nome, dados in anexos or []:
        ext = Path(nome).suffix.lower()
        mime = {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(ext)
        if mime:
            conteudos.append(types.Part.from_bytes(data=dados, mime_type=mime))

    config_ia = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V4,
        temperature=0.25,
    )

    modelos_tentativa = [
        modelo,
        "gemini-3.5-flash-lite" if modelo == "gemini-4-hydrogen" else "gemini-4-hydrogen",
    ]
    resp = None
    ultimo_erro = None
    for mod_atual in modelos_tentativa:
        try:
            resp = client.models.generate_content(
                model=mod_atual,
                contents=conteudos,
                config=config_ia,
            )
            break
        except Exception as err_api:
            ultimo_erro = err_api
            msg_err = str(err_api)
            if "503" in msg_err or "429" in msg_err or "UNAVAILABLE" in msg_err:
                time.sleep(1)
                continue
            raise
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

def refinar_card_individual_ia(api_key: str, card_atual: str, instrucao: str, modelo: str = MODELO_IA_PADRAO) -> str:
    client = genai.Client(api_key=api_key)
    prompt = (
        "Aplique a seguinte melhoria neste flashcard mantendo RIGOROSAMENTE o padrão HTML V4, "
        "em UMA única linha contínua separada por ' | ', sem markdown e sem ';' fora de style:\n\n"
        f"INSTRUÇÃO: {instrucao}\n\n"
        f"CARD ORIGINAL:\n{card_atual}"
    )
    resp = client.models.generate_content(
        model=modelo,
        contents=[prompt],
        config=types.GenerateContentConfig(system_instruction=PROMPT_SISTEMA_FLASHCARD_V4, temperature=0.2),
    )
    linhas = [l.strip() for l in (resp.text or "").splitlines() if " | " in l]
    return linhas[0] if linhas else card_atual
    
def renderizar_preview_anki(cards: list[str], modo_escuro: bool):
    bg_card = "#1E293B" if modo_escuro else "#FFFFFF"
    bg_sum = "#162032" if modo_escuro else "#F8FAFC"
    txt_card = "#F1F5F9" if modo_escuro else "#0F172A"
    borda = "#334155" if modo_escuro else "#CBD5E1"
    accent = "#38BDF8" if modo_escuro else "#0284C7"

    blocos = []
    for idx, c in enumerate(cards, 1):
        if " | " not in c:
            continue
        frente, verso = c.split(" | ", 1)
        pergunta_limpa = html.unescape(re.sub(r"<[^>]+>", " ", frente))
        pergunta_limpa = re.sub(r"\s+", " ", pergunta_limpa).strip()
        if len(pergunta_limpa) > 125:
            pergunta_limpa = pergunta_limpa[:122] + "..."

        blocos.append(
            f'<details class="anki-item" style="background:{bg_card};color:{txt_card};border:1px solid {borda};border-radius:12px;margin-bottom:10px;overflow:hidden;font-family:sans-serif;transition:all 0.2s;">'
            f'<summary style="list-style:none;cursor:pointer;padding:13px 16px;background:{bg_sum};display:flex;align-items:center;justify-content:space-between;gap:12px;user-select:none;">'
            f'<div style="display:flex;align-items:center;gap:10px;min-width:0;">'
            f'<span style="background:rgba(2,132,199,0.18);color:{accent};font-weight:bold;font-size:11px;padding:3px 8px;border-radius:8px;white-space:nowrap;">#{idx}</span>'
            f'<span style="font-size:14px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{html.escape(pergunta_limpa)}</span>'
            f'</div>'
            f'<span class="tag-acao" style="font-size:11px;opacity:0.75;white-space:nowrap;border:1px solid {borda};padding:3px 9px;border-radius:8px;">👁️ Ver card</span>'
            f'</summary>'
            f'<div style="padding:16px;border-top:1px solid {borda};">'
            f'<div style="font-size:10px;font-weight:bold;letter-spacing:1px;opacity:0.55;margin-bottom:8px;">FRENTE</div>'
            f'<div>{frente}</div>'
            f'<hr style="border:none;border-top:1px dashed {borda};margin:14px 0;">'
            f'<div style="font-size:10px;font-weight:bold;letter-spacing:1px;opacity:0.55;margin-bottom:8px;">VERSO</div>'
            f'<div>{verso}</div>'
            f'</div>'
            f'</details>'
        )

    controles = (
        f'<div style="display:flex;justify-content:flex-end;gap:8px;margin-bottom:10px;font-family:sans-serif;">'
        f'<button onclick="document.querySelectorAll(\'.anki-item\').forEach(d=>d.open=true)" '
        f'style="background:{bg_sum};color:{txt_card};border:1px solid {borda};border-radius:8px;padding:5px 11px;font-size:12px;cursor:pointer;">📂 Expandir Todos</button>'
        f'<button onclick="document.querySelectorAll(\'.anki-item\').forEach(d=>d.open=false)" '
        f'style="background:{bg_sum};color:{txt_card};border:1px solid {borda};border-radius:8px;padding:5px 11px;font-size:12px;cursor:pointer;">📁 Minimizar Todos</button>'
        f'</div>'
    )

    estilo_extra = (
        "<style>"
        "summary::-webkit-details-marker{display:none;}"
        "details[open] .tag-acao{opacity:0.45;}"
        "</style>"
    )

    html_final = f"<html><head>{estilo_extra}</head><body style='margin:0;padding:4px;background:transparent;'>{controles}{''.join(blocos)}</body></html>"
    components.html(html_final, height=620, scrolling=True)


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
        [
            "🃏 Criador de Flashcards V4",
            "📚 Meu Acervo Anki",
            "🎯 Caderno de Erros & Questões",
            "📅 Cronograma & Revisões",
            "📝 Simulados & Desempenho",
            "🧠 Resumos High-Yield",
            "📋 Editais & Bancas",
        ],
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
                if st.button("☁️ Salvar no Meu Acervo (Nuvem)", use_container_width=True):
                    dados_st["baralho_sessao"].extend(cards_lista)
                    salvar_dados_locais(dados_st)
                    acervo_atual = st.session_state.get("acervo_anki") or carregar_acervo_nuvem()
                    for c_novo in cards_lista:
                        if " | " in c_novo:
                            fn, vn = c_novo.split(" | ", 1)
                            acervo_atual.append({
                                "frente": fn.strip(),
                                "verso": vn.strip(),
                                "tags": tema_fc.strip() or "Gerado V4",
                                "origem": "Residência Hub V4",
                            })
                    st.session_state["acervo_anki"] = acervo_atual
                    ok = salvar_acervo_nuvem(acervo_atual)
                    st.toast(
                        f"✅ {len(cards_lista)} cards salvos "
                        + ("e sincronizados no GitHub!" if ok else "na sessão local!")
                    )
                    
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

# -------------------------------------------------------------------------
# MÓDULO EXTRA: MEU ACERVO ANKI (SINCRONIZADO NA NUVEM)
# -------------------------------------------------------------------------
elif pagina == "📚 Meu Acervo Anki":
    st.title("📚 Meu Acervo Anki Sincronizado")
    st.caption("Importe seus backups (.apkg ou .txt) do Anki/AnkiDroid, pesquise cards antigos e sincronize permanentemente na nuvem.")

    if "acervo_anki" not in st.session_state:
        st.session_state["acervo_anki"] = carregar_acervo_nuvem()
    acervo = st.session_state["acervo_anki"]

    token_ok, _ = _github_headers()
    c_m1, c_m2, c_m3 = st.columns(3)
    c_m1.metric("Total no Acervo", len(acervo))
    c_m2.metric("Status da Nuvem", "☁️ Sincronizado (GitHub)" if token_ok else "⚠️ Apenas Sessão Local")
    if c_m3.button("🔄 Recarregar da Nuvem", use_container_width=True):
        st.session_state["acervo_anki"] = carregar_acervo_nuvem()
        st.rerun()

    with st.container(border=True):
        st.subheader("📥 Importar Baralho do Anki (.apkg ou .txt)")
        arq_anki = st.file_uploader(
            "Exporte seu baralho no Anki / AnkiDroid como .apkg (com agendamento desmarcado) ou .txt e envie aqui:",
            type=["apkg", "txt"],
            key="up_acervo_apkg",
        )
        tag_padrao = st.text_input("Etiqueta / Baralho de identificação:", placeholder="Ex.: Neurocirurgia • Bloco 1", key="inp_tag_acervo")
        if st.button("☁️ Importar e Sincronizar no Acervo", type="primary", use_container_width=True):
            if not arq_anki:
                st.warning("Selecione um arquivo .apkg ou .txt primeiro.")
            else:
                novos_itens = []
                if arq_anki.name.lower().endswith(".apkg"):
                    novos_itens = extrair_cards_apkg(arq_anki.getvalue())
                else:
                    texto = arq_anki.getvalue().decode("utf-8", errors="ignore")
                    for linha in texto.splitlines():
                        if linha.startswith("#") or not linha.strip():
                            continue
                        sep = " | " if " | " in linha else ("\t" if "\t" in linha else None)
                        if sep:
                            p = linha.split(sep)
                            novos_itens.append({
                                "frente": p[0].strip(),
                                "verso": p[1].strip() if len(p) > 1 else "",
                                "tags": p[2].strip() if len(p) > 2 else tag_padrao,
                                "origem": "Arquivo .txt",
                            })
                if novos_itens:
                    frentes_existentes = {re.sub(r"<[^>]+>", "", x["frente"]).strip().lower() for x in acervo}
                    adicionados = 0
                    for item in novos_itens:
                        if tag_padrao and not item.get("tags"):
                            item["tags"] = tag_padrao
                        chave = re.sub(r"<[^>]+>", "", item["frente"]).strip().lower()
                        if chave and chave not in frentes_existentes:
                            acervo.append(item)
                            frentes_existentes.add(chave)
                            adicionados += 1
                    st.session_state["acervo_anki"] = acervo
                    ok_nuvem = salvar_acervo_nuvem(acervo)
                    st.success(
                        f"✅ {adicionados} novos cards importados (duplicatas ignoradas)! "
                        + ("Salvo na nuvem do GitHub." if ok_nuvem else "Configure GITHUB_TOKEN nos Secrets para persistir na nuvem.")
                    )
                    st.rerun()

    st.divider()
    busca_ac = st.text_input("🔍 Pesquisar no meu acervo:", placeholder="Digite um tema, medicamento ou tag...", key="busca_acervo")
    filtrados = [
        (i, c) for i, c in enumerate(acervo)
        if not busca_ac.strip()
        or busca_ac.lower() in c["frente"].lower()
        or busca_ac.lower() in c.get("verso", "").lower()
        or busca_ac.lower() in c.get("tags", "").lower()
    ]

    st.caption(f"Exibindo {min(len(filtrados), 40)} de {len(filtrados)} cards encontrados.")
    for idx_real, card_ac in filtrados[:40]:
        resumo_f = re.sub(r"<[^>]+>", " ", card_ac["frente"]).strip()[:100]
        with st.expander(f"🃏 {resumo_f}  —  [{card_ac.get('tags') or 'Sem tag'}]"):
            components.html(
                f"<div style='font-family:sans-serif;padding:8px;'><b>FRENTE:</b><br>{card_ac['frente']}<hr><b>VERSO:</b><br>{card_ac['verso']}</div>",
                height=260,
                scrolling=True,
            )
            if st.button("✨ Converter este card para Padrão V4", key=f"conv_v4_{idx_real}"):
                with st.spinner("Convertendo para HTML V4..."):
                    card_bruto = f"{card_ac['frente']} | {card_ac['verso']}"
                    card_v4 = refinar_card_individual_ia(
                        api_key,
                        card_bruto,
                        "Converta este card antigo para o padrão visual HTML V4 completo com quadro de pegadinha se aplicável.",
                        modelo=modelo_escolhido,
                    )
                    if " | " in card_v4:
                        nf, nv = card_v4.split(" | ", 1)
                        acervo[idx_real]["frente"] = nf
                        acervo[idx_real]["verso"] = nv
                        st.session_state["acervo_anki"] = acervo
                        salvar_acervo_nuvem(acervo)
                        st.success("Card atualizado para V4 e sincronizado na nuvem!")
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

# -------------------------------------------------------------------------
# MÓDULO 3: CRONOGRAMA & REVISÕES
# -------------------------------------------------------------------------
elif pagina == "📅 Cronograma & Revisões":
    st.title("📅 Cronograma & Revisão Espaçada")
    st.caption("Organize os temas estudados e acompanhe os ciclos de revisão (D+1, D+7, D+15, D+30).")

    dados_st.setdefault("revisoes", [])
    with st.container(border=True):
        c1, c2, c3 = st.columns([1.2, 2, 1])
        area_rev = c1.selectbox("Grande Área:", GRANDES_AREAS, key="rev_area")
        tema_rev = c2.text_input("Tema estudado:", placeholder="Ex.: Traumatismo Cranioencefálico (TCE)", key="rev_tema")
        ciclo_rev = c3.selectbox("Próxima Revisão:", ["D+1 (24h)", "D+7 (7 dias)", "D+15 (15 dias)", "D+30 (30 dias)", "Concluído"], key="rev_ciclo")
        if st.button("➕ Adicionar ao Cronograma", type="primary"):
            if tema_rev.strip():
                dados_st["revisoes"].append({
                    "data": str(date.today()),
                    "area": area_rev,
                    "tema": tema_rev.strip(),
                    "ciclo": ciclo_rev,
                })
                salvar_dados_locais(dados_st)
                st.success("Tema adicionado ao cronograma!")
                st.rerun()

    if dados_st["revisoes"]:
        for i, item in enumerate(reversed(dados_st["revisoes"])):
            with st.container(border=True):
                col_a, col_b = st.columns([4, 1])
                col_a.markdown(f"**{item['tema']}** • `{item['area']}` ({item['data']})")
                col_b.info(item["ciclo"])
    else:
        st.info("Nenhum tema agendado ainda. Cadastre acima o que você estudou hoje.")

# -------------------------------------------------------------------------
# MÓDULO 4: SIMULADOS & DESEMPENHO
# -------------------------------------------------------------------------
elif pagina == "📝 Simulados & Desempenho":
    st.title("📝 Simulados & Desempenho")
    st.caption("Acompanhe sua evolução percentual nas provas na íntegra e simulados.")

    dados_st.setdefault("simulados", [])
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([2, 1.2, 1, 1])
        nome_sim = c1.text_input("Prova / Simulado:", placeholder="Ex.: USP-SP 2026 • Prova Objetiva", key="sim_nome")
        data_sim = c2.date_input("Data:", value=date.today(), key="sim_data")
        acertos_sim = c3.number_input("Acertos:", min_value=0, max_value=200, value=75, key="sim_acertos")
        total_sim = c4.number_input("Total de questões:", min_value=1, max_value=200, value=100, key="sim_total")
        if st.button("💾 Registrar Simulado", type="primary"):
            if nome_sim.strip():
                pct = round((acertos_sim / total_sim) * 100, 1)
                dados_st["simulados"].append({
                    "nome": nome_sim.strip(),
                    "data": str(data_sim),
                    "acertos": acertos_sim,
                    "total": total_sim,
                    "pct": pct,
                })
                salvar_dados_locais(dados_st)
                st.success(f"Simulado salvo ({pct}%)!")
                st.rerun()

    if dados_st["simulados"]:
        for sim in reversed(dados_st["simulados"]):
            with st.container(border=True):
                c_info, c_nota = st.columns([4, 1])
                c_info.markdown(f"**{sim['nome']}** — {sim['data']} ({sim['acertos']}/{sim['total']} questões)")
                c_nota.metric("Aproveitamento", f"{sim['pct']}%")
    else:
        st.info("Nenhum simulado registrado ainda.")

# -------------------------------------------------------------------------
# MÓDULO 5: RESUMOS HIGH-YIELD
# -------------------------------------------------------------------------
elif pagina == "🧠 Resumos High-Yield":
    st.title("🧠 Resumos High-Yield")
    st.caption("Banco rápido de anotações diretas e gatilhos de prova.")

    dados_st.setdefault("resumos", [])
    with st.container(border=True):
        c1, c2 = st.columns([1.2, 2])
        area_res = c1.selectbox("Grande Área:", GRANDES_AREAS, key="res_area")
        titulo_res = c2.text_input("Título do Resumo:", placeholder="Ex.: Hemorragia Subaracnoidea — Escalas e Conduta", key="res_titulo")
        texto_res = st.text_area("Anotações / Pontos-chave:", height=160, placeholder="Cole aqui seu resumo enxuto...", key="res_texto")
        if st.button("💾 Salvar Resumo", type="primary"):
            if titulo_res.strip() and texto_res.strip():
                dados_st["resumos"].append({
                    "area": area_res,
                    "titulo": titulo_res.strip(),
                    "texto": texto_res.strip(),
                })
                salvar_dados_locais(dados_st)
                st.success("Resumo salvo!")
                st.rerun()

    if dados_st["resumos"]:
        for r in reversed(dados_st["resumos"]):
            with st.expander(f"📌 {r['titulo']} ({r['area']})"):
                st.markdown(r["texto"])
    else:
        st.info("Nenhum resumo salvo ainda.")

# -------------------------------------------------------------------------
# MÓDULO 6: EDITAIS & BANCAS
# -------------------------------------------------------------------------
elif pagina == "📋 Editais & Bancas":
    st.title("📋 Editais, Bancas & Metas")
    st.caption("Controle de instituições alvo, datas de prova, notas de corte e análise curricular.")

    dados_st.setdefault("editais", [])
    with st.container(border=True):
        c1, c2, c3 = st.columns([2, 1.2, 1.2])
        inst_ed = c1.text_input("Instituição / Banca:", placeholder="Ex.: USP-SP • Neurocirurgia", key="ed_inst")
        corte_ed = c2.text_input("Nota de Corte / Meta:", placeholder="Ex.: 82% / 84 pts", key="ed_corte")
        status_ed = c3.selectbox("Status:", ["Em preparação", "Edital publicado", "Inscrito", "Prova realizada"], key="ed_status")
        obs_ed = st.text_input("Observações (currículo, taxas, datas):", placeholder="Ex.: Peso 10% currículo • Prova em Novembro", key="ed_obs")
        if st.button("➕ Salvar Banca", type="primary"):
            if inst_ed.strip():
                dados_st["editais"].append({
                    "instituicao": inst_ed.strip(),
                    "corte": corte_ed.strip(),
                    "status": status_ed,
                    "obs": obs_ed.strip(),
                })
                salvar_dados_locais(dados_st)
                st.success("Instituição adicionada!")
                st.rerun()

    if dados_st["editais"]:
        for ed in dados_st["editais"]:
            with st.container(border=True):
                c_a, c_b, c_c = st.columns([2.5, 1, 1])
                c_a.markdown(f"**{ed['instituicao']}** — {ed['obs'] or 'Sem observações'}")
                c_b.markdown(f"🎯 Meta: **{ed['corte'] or '-'}**")
                c_c.info(ed["status"])
    else:
        st.info("Nenhuma banca cadastrada ainda.")
