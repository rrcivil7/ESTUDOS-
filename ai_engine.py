import json
import os
import re
import time
from pathlib import Path

from google import genai
from google.genai import types

from srs_engine import texto_plano_card

MODELO_IA_PADRAO = "gemini-2.5-flash-lite"
MODELOS_DISPONIVEIS = [
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
]
MODELOS_FALLBACK_CADEIA = [
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
]
_CLIENT_CACHE: dict[str, genai.Client] = {}
_CHAVE_COOLDOWN: dict[str, float] = {}
_MODELOS_VIVOS_CACHE: dict[str, tuple[float, list[str]]] = {}
_MODELOS_404_CONHECIDOS: set[str] = set()
_ULTIMO_MODELO_USADO: str = ""
_ULTIMA_CHAVE_IDX: int = 1


def obter_pool_chaves_gemini(chave_manual: str = "") -> list[str]:
    """
    Reúne TODAS as chaves Gemini configuradas (Secrets, .env ou campo manual) para rotação automática:
    suporta GEMINI_API_KEY (única ou separada por vírgula/linha), GEMINI_API_KEYS e GEMINI_API_KEY_2..10.
    """
    brutas: list[str] = []

    def _split_add(val):
        if not val:
            return
        if isinstance(val, (list, tuple)):
            for item in val:
                _split_add(item)
            return
        for parte in re.split(r"[\s,;]+", str(val).strip()):
            p = parte.strip().strip('"').strip("'")
            if p and len(p) >= 15:
                brutas.append(p)

    _split_add(chave_manual)

    try:
        import streamlit as st

        for nome in ["GEMINI_API_KEY", "GEMINI_API_KEYS"] + [f"GEMINI_API_KEY_{i}" for i in range(1, 11)]:
            val = st.secrets.get(nome, "")
            if val:
                _split_add(val)
    except Exception:
        pass

    for nome in ["GEMINI_API_KEY", "GEMINI_API_KEYS"] + [f"GEMINI_API_KEY_{i}" for i in range(1, 11)]:
        val = os.getenv(nome, "")
        if val:
            _split_add(val)

    return list(dict.fromkeys(brutas))


def obter_info_ultima_chamada() -> tuple[str, int]:
    """Retorna (modelo_usado, indice_chave_1based) da última chamada Gemini bem-sucedida."""
    return _ULTIMO_MODELO_USADO, _ULTIMA_CHAVE_IDX


def _get_client(api_key: str) -> genai.Client:
    """Reutiliza o cliente Gemini/TLS em memória com timeout ágil de 45s para evitar travamentos."""
    cli = _CLIENT_CACHE.get(api_key)
    if cli is None:
        cli = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=45_000),
        )
        _CLIENT_CACHE[api_key] = cli
    return cli


def listar_modelos_gemini_disponiveis(api_key: str = "", forcar: bool = False) -> list[str]:
    """
    Consulta `client.models.list()` (cache 10 min) para detectar os modelos Gemini de texto
    efetivamente ativos na conta do usuário — eliminando chamadas 404 a modelos descontinuados.
    """
    chaves = obter_pool_chaves_gemini(api_key)
    if not chaves:
        return list(MODELOS_DISPONIVEIS)
    chave_ref = chaves[0]
    agora = time.time()
    cached = _MODELOS_VIVOS_CACHE.get(chave_ref)
    if not forcar and cached and (agora - cached[0]) < 600:
        return cached[1]

    encontrados: list[str] = []
    ignorar = ("embedding", "imagen", "veo", "tts", "audio", "live", "robotics", "computer-use", "aqa", "bisect", "learnlm")
    try:
        cli = _get_client(chave_ref)
        for m in cli.models.list():
            nome_raw = getattr(m, "name", "") or ""
            nome = nome_raw.replace("models/", "").strip()
            low = nome.lower()
            if not low.startswith("gemini-") or any(b in low for b in ("image","tts","audio","live","embedding","computer")):
                continue
            if any(x in low for x in ignorar):
                continue
            acoes = getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None) or []
            if acoes and not any("generatecontent" in str(a).lower() for a in acoes):
                continue
            encontrados.append(nome)
    except Exception:
        return list(MODELOS_DISPONIVEIS)

    if not encontrados:
        return list(MODELOS_DISPONIVEIS)

    # Prioriza modelos Flash mais novos (3.8-flash, 3.5-flash-lite, etc.) e depois modelos Pro/Hydrogen
    def _prioridade(m_name: str) -> tuple[int, str]:
        l = m_name.lower()
        if l == "gemini-2.5-flash-lite":
            return (0, l)
        if l == "gemini-3.5-flash-lite":
            return (1, l)
        if "flash" in l and "lite" not in l and "exp" not in l:
            return (2, l)
        if "flash-lite" in l:
            return (3, l)
        if l == "gemini-4-hydrogen":
            return (4, l)
        if "flash" in l:
            return (5, l)
        return (6, l)

    ordenados = sorted(list(dict.fromkeys(encontrados)), key=_prioridade)
    _MODELOS_VIVOS_CACHE[chave_ref] = (agora, ordenados)
    return ordenados


def testar_conexao_ia(api_key: str = "", modelo: str = MODELO_IA_PADRAO) -> tuple[bool, str]:
    """Executa um teste ultrarrápido ('OK') para medir latência real e confirmar qual modelo/chave respondeu."""
    chaves = obter_pool_chaves_gemini(api_key)
    if not chaves:
        return False, "Nenhuma chave Gemini API configurada."
    t0 = time.perf_counter()
    try:
        resp = _chamar_gemini(
            _get_client(chaves[0]),
            modelo,
            "Responda apenas com a palavra: OK",
            api_key=api_key,
        )
        dt = time.perf_counter() - t0
        mod_u, k_idx = obter_info_ultima_chamada()
        txt = (resp.text or "").strip()[:40] if resp else ""
        return True, f"Respondeu '{txt}' em {dt:.1f}s usando `{mod_u}` (Chave #{k_idx} de {len(chaves)})"
    except Exception as e:
        dt = time.perf_counter() - t0
        return False, f"Falhou após {dt:.1f}s: {e}"


PROMPT_SISTEMA_FLASHCARD_V5 = """
Você é um tutor médico sênior especialista em aprovação nas provas de Residência Médica mais concorridas do Brasil (USP, UNICAMP, UNIFESP, SUS-SP, ENARE).
Crie ou enriqueça flashcards de ALTO RENDIMENTO em Português Brasileiro no formato BÁSICO (Frente e Verso), unindo rigor clínico, escaneabilidade imediata, zero textão e design visual limpo em HTML inline, compatível com Modo Claro e Modo Escuro do AnkiDesktop e AnkiDroid.

REGRA INEGOCIÁVEL — ZERO CLOZE:
- NUNCA use formato Cloze ({{c1::...}}). O aluno NÃO gosta de cards Cloze.
- Toda frente deve ser uma pergunta clínica ativa (Vinheta Clínica curta, Pergunta Direta com gatilho destacado, ou Comparativa A vs B).

FILOSOFIA V5 — RESPOSTA IMEDIATA + VISÃO MACRO COMPARATIVA DO TEMA (OBRIGATÓRIA):
O objetivo central do verso é que o aluno, ao revisar UM card pontual, entenda exatamente **ONDE esse cenário se posiciona em relação ao tema inteiro** (comparando gravidade, temporalidade, fases da doença, diagnósticos diferenciais ou condutas irmãs)!
Portanto, o VERSO deve entregar:
1. **Resposta Principal Azul (topo)**: resposta direta e escaneável em 2 segundos (título + 2–3 bullets telegráficos com indicação/mecanismo/dose).
2. **Pegadinha Clássica de Banca (vermelho)** ou **Mecanismo/Conduta** (quando relevante): o erro que derruba candidatos e exceções absolutas.
3. **🗺️ VISÃO MACRO & COMPARATIVA DO TEMA (OBRIGATÓRIA NO MODO COMPLETO)**:
   - Sempre que o conceito fizer parte de um espectro de **gravidade, temporalidade, classificação, condutas por cenário ou diagnósticos diferenciais** (ex.: Pancreatite leve vs necrose estéril vs necrose infectada vs colangite/CPRE vs pseudocisto; SCA sem supra vs com supra vs IAM de VD; HDA varicosa vs não varicosa; GNPE vs Berger vs GNRP; etc.), construa uma **TABELA COMPARATIVA MACRO ENXUTA** (3 a 6 linhas, células curtas/telegráficas de no máximo 8–10 palavras cada, zero textão!) situando **todos os cenários comparáveis do tema**.
   - **DESTAQUE OBRIGATORIAMENTE A LINHA DO CARD ATUAL** dentro dessa tabela usando fundo destacado (`background:rgba(255,193,7,0.18);` ou `background:rgba(30,136,229,0.20);`) e o marcador **`👉 ESTE CARD`**!
   - Se o card original já trouxer uma tabela comparativa ou lista de cenários do tema, **NUNCA descarte esses cenários** — preserve-os e condense-os na Tabela Comparativa Macro em HTML `rgba` limpo (compatível com Modo Claro e Escuro), garantindo que o aluno mantenha a visão do tema como um todo!
4. **Rodapé** com Especialidade / Subtema.

ESCOLHA INTELIGENTE DE LAYOUT POR TIPO DE CONHECIMENTO:
- Conduta por Cenário / Gravidade / Temporalidade: Frente Vinheta Clínica ou Badge; Verso com Resposta Principal Azul + Pegadinha Vermelha + **Tabela Comparativa Macro (🗺️ VISÃO MACRO & COMPARATIVA DO TEMA)** com a linha `👉 ESTE CARD` destacada + Rodapé.
- Diagnóstico Diferencial (A vs B vs C): Frente Comparativa ou Vinheta; Verso com Resposta Principal Azul + **Tabela Comparativa Macro** diferenciando os quadros + Pegadinha + Rodapé.
- Escores, Critérios ou Valores de Corte: Frente com Badge; Verso com Resposta Principal Azul + Tabela de Faixas/Condutas com linha atual destacada + Pegadinha + Rodapé.
- Fisiopatologia / Mecanismo: Frente Direta; Verso com Resposta Principal Azul + Fluxograma Causal (A → B → C) + Tabela Comparativa Macro (ou Cards Lado a Lado) + Rodapé.

REGRAS TÉCNICAS DE EXPORTAÇÃO:
1. Output 100% textual HTML inline (nunca use <img>).
2. Separe os 3 campos EXCLUSIVAMENTE com ` ||| ` no formato:
   FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO
   (Nunca use `|||` dentro do conteúdo HTML e nunca envolva a resposta em cercas ```markdown.)
3. Zero Markdown (*, **, _, #). Use exclusivamente tags HTML (`<b>`, `<i>`, `<br>`, `<ul>`, `<ol>`, `<li>`, `<table>`, `<tr>`, `<th>`, `<td>`, `<div>`, `<span>`).
4. Use `≥` e `≤` em vez de `>=` e `<=`. Reserve `→` para fluxogramas e relações diretas.
5. Anti-textão: proibido parágrafos corridos > 2 linhas. Células de tabela devem ser telegráficas e diretas.
6. Todo CSS usa cores `rgba(...)` translúcidas (NUNCA use `bgcolor="#..."` sólido claro nem texto preto fixo) para funcionar perfeitamente no Modo Claro e Modo Escuro do Anki.

ARSENAL DE COMPONENTES HTML INLINE V5:
- Frente Direta: <div style="text-align:center; font-size:17px;">Pergunta direta com <b>termo-chave</b> em destaque?</div>
- Frente com Badge: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CONDUTA</span><div style="font-size:17px;">Pergunta objetiva com <span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">valor-chave</span>?</div></div>
- Frente Vinheta Clínica: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CASO CLÍNICO</span></div><div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> Vinheta curta com gatilhos clínicos.</div><div style="text-align:center; font-size:16px;"><b>Pergunta objetiva?</b></div>
- Frente Comparativa: <div style="text-align:center; font-size:17px;"><span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição A</span> <span style="font-size:13px; opacity:0.7;">vs</span> <span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição B</span><div style="margin-top:8px; font-size:15px;">Como diferenciar na prova?</div></div>
- Verso 1 (Resposta Principal Azul): <div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;"><div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px;">Resposta central curta</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;"><li><b>Ponto 1:</b> Detalhe curto</li><li><b>Ponto 2:</b> Detalhe curto</li></ul></div>
- Verso 2 (Quadro de Pegadinha Vermelho): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA DE PROVA</div><div style="background:rgba(229,57,53,0.10); border-left:4px solid #e53935; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px; line-height:1.5;">▸ <b>Armadilha:</b> Detalhe.<br>▸ <b>Exceção:</b> Detalhe.</div>
- Verso 3 (Fluxograma Mecanismo Laranja): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO / RACIOCÍNIO</div><div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;"><span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Causa</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Processo</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Clínica</b></span></div>
- Verso 4 (Conduta em Passos Verde): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA PRÁTICA</div><div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px;"><ol style="margin:0; padding-left:18px; line-height:1.5;"><li><b>Imediato:</b> Ação 1.</li><li><b>Depois:</b> Ação 2.</li></ol></div>
- Verso 5 (MAPA MACRO COMPARATIVO — Visão do Tema Como Um Todo com linha do card destacada): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#00897b; margin-bottom:4px; text-align:left;">🗺️ VISÃO DO TEMA MAIOR (COMPARATIVO MACRO)</div><table style="width:100%; border-collapse:collapse; font-size:12.5px; margin-bottom:10px; text-align:left;"><tr style="background:rgba(0,137,123,0.18);"><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Cenário / Gravidade</b></th><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Conduta de Escolha</b></th><th style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Ponto-Chave (Prova)</b></th></tr><tr><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Cenário A (Leve)</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Conduta A</td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Detalhe A</td></tr><tr style="background:rgba(255,193,7,0.18);"><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>👉 ESTE CARD (Cenário B)</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Conduta B (Urgência)</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Detalhe crítico B</b></td></tr><tr><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);"><b>Cenário C (Tardio/Crônico)</b></td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Conduta C</td><td style="padding:5px 7px; border:1px solid rgba(128,128,128,0.28);">Detalhe C</td></tr></table>
- Verso 6 (Rodapé Obrigatório): <div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">Especialidade / Subtema</div>
"""


def _chamar_gemini(client, modelo: str, contents, config=None, api_key: str = ""):
    """
    Motor rápido e resiliente anti-503/429/404:
    - Pula imediatamente modelos marcados como 404 (descontinuados) sem desperdiçar tempo.
    - Descobre modelos vivos reais na conta (ex.: gemini-2.5-flash-lite, gemini-3.5-flash-lite, etc.).
    - Em 503 (sobrecarga), alterna imediatamente para o próximo modelo rápido sem travar.
    - Em 429 (cota), gira automaticamente para a próxima chave do pool.
    """
    global _ULTIMO_MODELO_USADO, _ULTIMA_CHAVE_IDX

    chaves = obter_pool_chaves_gemini(api_key)
    agora = time.time()
    chaves_ordenadas = sorted(chaves, key=lambda k: _CHAVE_COOLDOWN.get(k, 0.0) > agora)
    clientes_tentativa: list[tuple[int, str, genai.Client]] = []
    if chaves_ordenadas:
        for idx_k, k in enumerate(chaves_ordenadas, 1):
            clientes_tentativa.append((idx_k, k, _get_client(k)))
    elif client is not None:
        clientes_tentativa.append((1, api_key or "default", client))

    vivos = listar_modelos_gemini_disponiveis(api_key) if chaves_ordenadas else MODELOS_FALLBACK_CADEIA
    candidatos_raw = list(dict.fromkeys([modelo] + MODELOS_FALLBACK_CADEIA + vivos[:5]))
    modelos_tentativa = [m for m in candidatos_raw if m and m not in _MODELOS_404_CONHECIDOS][:6]
    if not modelos_tentativa:
        modelos_tentativa = [modelo or MODELO_IA_PADRAO]

    ultimo_erro = None

    for mod in modelos_tentativa:
        modelo_inexistente = False
        modelo_sobrecarregado = False

        for idx_k, key_str, cli in clientes_tentativa:
            try:
                resp = cli.models.generate_content(model=mod, contents=contents, config=config)
                _ULTIMO_MODELO_USADO = mod
                _ULTIMA_CHAVE_IDX = idx_k
                return resp
            except Exception as err:
                ultimo_erro = err
                msg = str(err)
                eh_nao_enc = any(x in msg for x in ("404", "NOT_FOUND", "is not found", "no longer available", "does not exist"))
                eh_quota = any(x in msg for x in ("429", "RESOURCE_EXHAUSTED", "QUOTA"))
                eh_chave_inv = any(x in msg for x in ("401", "403", "API_KEY_INVALID", "PERMISSION_DENIED"))
                eh_indisp = any(x in msg for x in ("503", "500", "502", "504", "UNAVAILABLE", "OVERLOADED", "DEADLINE_EXCEEDED", "timed out"))

                if eh_nao_enc:
                    _MODELOS_404_CONHECIDOS.add(mod)
                    modelo_inexistente = True
                    break
                if eh_quota or eh_chave_inv:
                    _CHAVE_COOLDOWN[key_str] = time.time() + 60.0
                    continue  # tenta próxima chave no mesmo modelo
                if eh_indisp:
                    # 503 é sobrecarga do modelo nos servidores do Google: muda imediatamente para o próximo modelo!
                    modelo_sobrecarregado = True
                    break
                raise

        if modelo_inexistente or modelo_sobrecarregado:
            continue

    if ultimo_erro:
        raise ultimo_erro
    return None


def _limpar_bloco_html_unico(s: str) -> str:
    """Compacta quebras de linha acidentais dentro de um trecho HTML sem danificar o conteúdo."""
    return re.sub(r"\s*\r?\n\s*", " ", (s or "").strip()).strip()


def _parsear_card_unico_v5(texto: str, tag_padrao: str, origem: str) -> dict | None:
    """
    Parser blindado para 1 único card: 100% imune a quebras de linha internas no HTML!
    Aceita FRENTE ||| VERSO ||| TAGS mesmo que o HTML venha distribuído em várias linhas.
    """
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
    bruto = re.sub(r"\s*```$", "", bruto)
    if "|||" not in bruto:
        return None
    # Remove eventuais marcadores ===CARD=== se a IA incluir
    bruto = bruto.replace("===CARD===", "").strip()
    partes = bruto.split("|||")
    if len(partes) < 2:
        return None
    frente = _limpar_bloco_html_unico(partes[0])
    # Remove prefixo acidental tipo "1. " ou "Card 1:" antes da primeira tag HTML
    frente = re.sub(r"^(?:card\s*\d+\s*[:\-]\s*|\d+\.\s+)(?=<)", "", frente, flags=re.IGNORECASE).strip()
    verso = _limpar_bloco_html_unico(partes[1])
    if not frente or not verso:
        return None
    tags_raw = _limpar_bloco_html_unico(partes[2]) if len(partes) >= 3 else tag_padrao
    tags = [t.strip("#").strip() for t in re.split(r"[\s,]+", tags_raw) if t.strip() and "<" not in t and ">" not in t]
    if not tags:
        tags = [tag_padrao]
    return {
        "frente": frente,
        "verso": verso,
        "tags": tags,
        "origem": origem,
    }


def _parsear_cards_v5(texto: str, tag_padrao: str, origem: str) -> list[dict]:
    """Extrai múltiplos cards no formato FRENTE ||| VERSO ||| TAGS suportando separador ===CARD=== ou 1 por linha."""
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
    bruto = re.sub(r"\s*```$", "", bruto)

    if "===CARD===" in bruto:
        blocos = [b.strip() for b in bruto.split("===CARD===") if "|||" in b]
        cards = []
        for b in blocos:
            c = _parsear_card_unico_v5(b, tag_padrao, origem)
            if c:
                cards.append(c)
        if cards:
            return cards

    # Tenta linha a linha (quando cada card está em 1 linha)
    cards = []
    for linha in bruto.splitlines():
        linha = linha.strip()
        if "|||" not in linha:
            continue
        c = _parsear_card_unico_v5(linha, tag_padrao, origem)
        if c:
            cards.append(c)

    # Fallback: se o modelo gerou 1 card multilinha (ex: 1 ocorrência de ||| distribuída em várias linhas)
    if not cards and "|||" in bruto:
        c = _parsear_card_unico_v5(bruto, tag_padrao, origem)
        if c:
            cards.append(c)
    return cards


def gerar_card_unico_sequencial_ia(
    api_key: str,
    conteudo: str,
    area: str,
    indice_atual: int,
    total_solicitado: int,
    subtema: str = "",
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "Estratégico Completo (Resposta + Pegadinha + Tabela Comparativa Macro)",
    cards_existentes: list[dict] | None = None,
    cards_ja_gerados_lote: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> dict | None:
    """
    Gera EXATAMENTE 1 flashcard V5 por chamada (para execução sequencial com exibição progressiva ao vivo).
    Recebe os cards já gerados no mesmo lote para garantir zero repetição e cobertura complementar do conteúdo.
    """
    client = _get_client(api_key)

    bloco_evitar = []
    for c in (cards_existentes or [])[:10]:
        bloco_evitar.append(f"- [Já no Anki] {texto_plano_card(c.get('frente', ''))[:140]}")
    for i_g, c in enumerate(cards_ja_gerados_lote or [], 1):
        bloco_evitar.append(f"- [Já gerado neste lote #{i_g}] {texto_plano_card(c.get('frente', ''))[:140]}")

    contexto_duplicatas = ""
    if bloco_evitar:
        contexto_duplicatas = (
            "\nNÃO REPITA NENHUMA DAS PERGUNTAS ABAIXO (crie um ângulo novo, complementar e de alto rendimento):\n"
            + "\n".join(bloco_evitar)
            + "\n"
        )

    instrucao_prof = (
        "OBRIGATÓRIO NO VERSO: (1) Resposta Principal Azul, (2) Pegadinha de Prova ou Mecanismo/Conduta quando pertinente, "
        "(3) 🗺️ VISÃO DO TEMA MAIOR (COMPARATIVO MACRO) em forma de **TABELA COMPARATIVA ENXUTA** (3 a 6 linhas comparando cenários/gravidade/temporalidade/diferenciais do tema inteiro, com a linha `👉 ESTE CARD` destacada em amarelo/azul!) + Rodapé."
        if "Completo" in profundidade
        else "Verso direto e enxuto: (1) Resposta Principal Azul + (2) Tabela Comparativa Macro compacta (3 linhas destacando 👉 ESTE CARD) OU Pegadinha + Rodapé."
    )

    prompt = f"""Crie EXATAMENTE 1 flashcard V5 (Card {indice_atual} de {total_solicitado} deste lote).
ESPECIALIDADE / SUBTEMA PARA O RODAPÉ: {area} / {subtema or 'Identificar pelo conteúdo'}
FOCO DA FRENTE: {foco_frente}
PROFUNDIDADE DO VERSO: {instrucao_prof}
{contexto_duplicatas}
REGRAS ESTRITAS:
- ZERO Cloze!
- Retorne APENAS ESTE 1 CARD no formato:
FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO

CONTEÚDO / QUESTÃO / ANOTAÇÃO DO ALUNO:
{conteudo}
"""

    contents: list = [prompt]
    for nome, dados_bin in anexos or []:
        ext = Path(nome).suffix.lower()
        mime = {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(ext)
        if mime:
            contents.append(types.Part.from_bytes(data=dados_bin, mime_type=mime))

    config = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.25,
    )
    tag_pad = area.replace(" ", "_")
    for tentativa in range(2):
        resp = _chamar_gemini(client, modelo, contents, config=config, api_key=api_key)
        card = _parsear_card_unico_v5(resp.text if resp else "", tag_pad, "IA V5 Estratégico")
        if card:
            return card
        if tentativa == 0:
            contents = [prompt + "\nATENÇÃO: responda EXATAMENTE no formato FRENTE_HTML ||| VERSO_HTML ||| TAGS sem texto extra."]
    return None


def gerar_flashcards_ia(
    api_key: str,
    conteudo: str,
    area: str,
    subtema: str = "",
    quantidade: int = 6,
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "Estratégico Completo (Resposta + Pegadinha + Tabela Comparativa Macro)",
    cards_existentes: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """
    Gera exatamente `quantidade` flashcards HTML V5 sequencialmente (garantindo contagem exata
    e Tabela Comparativa Macro em cada card).
    """
    gerados: list[dict] = []
    for idx in range(1, max(1, int(quantidade)) + 1):
        c = gerar_card_unico_sequencial_ia(
            api_key=api_key,
            conteudo=conteudo,
            area=area,
            indice_atual=idx,
            total_solicitado=quantidade,
            subtema=subtema,
            foco_frente=foco_frente,
            profundidade=profundidade,
            cards_existentes=cards_existentes,
            cards_ja_gerados_lote=gerados,
            anexos=anexos,
            modelo=modelo,
        )
        if c:
            gerados.append(c)
    return gerados


def refinar_card_individual_ia(
    api_key: str,
    frente: str,
    verso: str,
    instrucao: str,
    modelo: str = MODELO_IA_PADRAO,
) -> tuple[str, str]:
    """Refina um card V5 mantendo HTML rico (zero Cloze) e Tabela Comparativa Macro."""
    client = _get_client(api_key)
    prompt = f"""Aplique a melhoria solicitada abaixo mantendo RIGOROSAMENTE o padrão HTML V5 (ZERO Cloze e com Tabela Comparativa Macro na Visão do Tema Maior),
no formato:
NOVA_FRENTE_HTML ||| NOVO_VERSO_HTML ||| TAGS

INSTRUÇÃO DO ALUNO: {instrucao}

FRENTE ATUAL: {frente}
VERSO ATUAL: {verso}"""
    config = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.2,
    )
    resp = _chamar_gemini(client, modelo, prompt, config=config, api_key=api_key)
    card = _parsear_card_unico_v5(resp.text if resp else "", "Refinado", "IA Refinado")
    if card:
        return card["frente"], card["verso"]
    return frente, verso


def explicar_card_ia(
    api_key: str,
    frente: str,
    verso: str,
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    """Explica o raciocínio clínico e situa o card no tema maior durante o Estudo Ativo."""
    client = _get_client(api_key)
    frente_limpa = texto_plano_card(frente)
    verso_limpo = texto_plano_card(verso)
    prompt = f"""Você é o preceptor pessoal de Residência Médica do aluno.
Para o flashcard abaixo, entregue uma revisão estratégica rápida e brilhante em Markdown (curta e escaneável):
1. **🎯 Raciocínio Clínico**: Por que a resposta é essa.
2. **🗺️ Visão Macro Comparativa do Tema**: Tabela comparativa curta situando este cenário frente aos cenários irmãos (gravidade, temporalidade ou diferenciais).
3. **🚨 Pegadinha de Banca**: O erro clássico que derruba candidatos nas provas (USP/ENARE/SUS-SP).

FRENTE: {frente_limpa}
VERSO: {verso_limpo}"""
    resp = _chamar_gemini(client, modelo, prompt, api_key=api_key)
    return (resp.text or "").strip() if resp else ""


def otimizar_card_unico_ia(
    api_key: str,
    card_original: dict,
    modo: str = "Automático (Enriquecer rasos / Compactar longos)",
    foco_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> dict | None:
    """
    Otimiza/recicla EXATAMENTE 1 card original preservando 100% do conteúdo (até 3.000 chars sem cortar tabelas!)
    e construindo a Tabela Comparativa Macro (🗺️ VISÃO DO TEMA MAIOR) com a linha do card destacada.
    Preserva vínculo (_orig_frente, _orig_verso, _orig_frente_plana, note_id) para reciclagem in-place.
    """
    client = _get_client(api_key)
    frente_plana = texto_plano_card(card_original.get("frente", ""))
    verso_plano = texto_plano_card(card_original.get("verso", ""))
    tem_tabela_orig = "<table" in (card_original.get("verso", "") or "").lower()

    if "Cloze" in modo:
        instrucao_modo = (
            "MODO CONVERSÃO CLOZE → BÁSICO V5: Este card está em formato Cloze ({{c1::...}}). "
            "Converta para pergunta clínica ativa na Frente (ZERO Cloze!) e Verso V5 completo com Resposta Principal Azul + Pegadinha + Tabela Comparativa Macro destacando 👉 ESTE CARD."
        )
    elif "Compactar" in modo:
        instrucao_modo = (
            "MODO COMPACTAÇÃO ESTRATÉGICA (ANTI-TEXTÃO COM VISÃO MACRO PRESERVADA): Este card está longo/verboso. "
            "Elimine parágrafos corridos longos, mantendo 100% da precisão clínica em: (1) Resposta Principal Azul enxuta, "
            "(2) Pegadinha de Prova (se houver) e (3) 🗺️ VISÃO DO TEMA MAIOR (COMPARATIVO MACRO) em TABELA HTML `rgba` COMPACTA (3–6 linhas, células telegráficas!) "
            "comparando este cenário com os demais cenários/gravidades/temporalidades do tema e destacando a linha `👉 ESTE CARD`!"
        )
    elif "Enriquecer" in modo and "Compactar" not in modo:
        instrucao_modo = (
            "MODO ENRIQUECIMENTO ESTRATÉGICO: Este card está raso/seco. "
            "Transforme o Verso em uma revisão ativa V5 completa: Resposta Principal Azul + Pegadinha de Prova + "
            "🗺️ VISÃO DO TEMA MAIOR (COMPARATIVO MACRO) em TABELA HTML `rgba` (3–5 linhas situando este caso frente a cenários comparáveis em gravidade/temporalidade/conduta, com a linha `👉 ESTE CARD` destacada!)."
        )
    else:
        instrucao_modo = (
            "MODO AUTOMÁTICO INTELIGENTE: Se o card estiver longo/verboso, elimine textão e reorganize de forma escaneável; "
            "se estiver raso, enriqueça com raciocínio e pegadinha. Em AMBOS os casos, entregue obrigatoriamente a "
            "🗺️ VISÃO DO TEMA MAIOR (COMPARATIVO MACRO) em TABELA HTML `rgba` enxuta situando `👉 ESTE CARD` em relação aos cenários irmãos (gravidade, temporalidade, conduta ou diagnóstico diferencial)!"
        )

    nota_tabela = (
        "\n⚠️ ATENÇÃO CRÍTICA: O card original JÁ POSSUI uma tabela comparativa valiosa! "
        "NÃO JOGUE FORA os cenários/linhas comparativas do original — condense e aprimore essa tabela no bloco `🗺️ VISÃO DO TEMA MAIOR (COMPARATIVO MACRO)` usando HTML `rgba` compatível com Modo Claro/Escuro e destaque a linha correspondente a ESTE CARD com `👉 ESTE CARD`!\n"
        if tem_tabela_orig
        else ""
    )

    prompt = f"""{instrucao_modo}
{nota_tabela}
REGRAS OBRIGATÓRIAS:
- Frente: pergunta clínica ativa em HTML V5 limpo (ZERO Cloze).
- Verso: Resposta Principal Azul + Pegadinha/Mecanismo + **Tabela Comparativa Macro** (🗺️ VISÃO DO TEMA MAIOR, destacando `👉 ESTE CARD` frente a cenários similares por gravidade/temporalidade/conduta) + Rodapé Especialidade / Subtema.
- Todo CSS com `rgba(...)` translúcido (zero cores fixas claras como bgcolor="#A7C7E7").
{f'- Instrução extra do aluno: {foco_extra}' if foco_extra.strip() else ''}

CARD ORIGINAL A OTIMIZAR:
- FRENTE ({len(frente_plana)} chars): {frente_plana[:900]}
- VERSO COMPLETO ({len(verso_plano)} chars): {verso_plano[:3000]}

Retorne APENAS ESTE 1 CARD no formato:
FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO"""

    config = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.25,
    )

    gc = None
    for tentativa in range(2):
        resp = _chamar_gemini(client, modelo, prompt if tentativa == 0 else prompt + "\nATENÇÃO: responda exclusivamente no formato FRENTE_HTML ||| VERSO_HTML ||| TAGS.", config=config, api_key=api_key)
        gc = _parsear_card_unico_v5(resp.text if resp else "", "Otimizado_V5", "Otimizador V5 IA")
        if gc:
            break

    if not gc:
        return None

    gc["_orig_frente"] = card_original.get("frente", "")
    gc["_orig_verso"] = card_original.get("verso", "")
    gc["_orig_frente_plana"] = frente_plana
    if card_original.get("note_id"):
        gc["note_id"] = card_original["note_id"]
    if card_original.get("tags"):
        orig_tags = card_original["tags"] if isinstance(card_original["tags"], list) else []
        gc["tags"] = list(dict.fromkeys(orig_tags + gc.get("tags", [])))
    return gc


def otimizar_ou_enriquecer_cards_ia(
    api_key: str,
    cards_candidatos: list[dict],
    modo: str = "Automático (Enriquecer rasos / Compactar longos)",
    foco_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """
    Otimiza/enriquece TODOS os cards candidatos sequencialmente (1 por chamada),
    garantindo a quantidade exata solicitada e preservando tabelas comparativas macro.
    """
    lote = cards_candidatos[:8]
    gerados: list[dict] = []
    for orig in lote:
        gc = otimizar_card_unico_ia(
            api_key=api_key,
            card_original=orig,
            modo=modo,
            foco_extra=foco_extra,
            modelo=modelo,
        )
        if gc:
            gerados.append(gc)
    return gerados


def enriquecer_cards_existentes_ia(
    api_key: str,
    cards_candidatos: list[dict],
    foco_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """Alias retrocompatível para otimizar_ou_enriquecer_cards_ia."""
    return otimizar_ou_enriquecer_cards_ia(
        api_key=api_key,
        cards_candidatos=cards_candidatos,
        modo="Automático (Enriquecer rasos / Compactar longos)",
        foco_extra=foco_extra,
        modelo=modelo,
    )


def analisar_lacunas_tema_ia(
    api_key: str,
    tema: str,
    banca: str,
    cards_tema: list[dict],
    modelo: str = MODELO_IA_PADRAO,
) -> tuple[str, list[dict]]:
    """
    Raio-X de Lacunas: audita até 35 cards do tema e gera o Raio-X + 5 cards V5
    separados por ===CARD=== (imune a HTML multilinha) com Tabela Comparativa Macro.
    """
    client = _get_client(api_key)
    resumo_cards = "\n".join(
        f"- {texto_plano_card(c.get('frente', ''))[:140]} => {texto_plano_card(c.get('verso', ''))[:100]}"
        for c in cards_tema[:35]
    ) or "(Nenhum card encontrado sobre esse tema no acervo atual.)"

    prompt = f"""Tema analisado: {tema} | Banca alvo: {banca}
Cards que o aluno JÁ POSSUI sobre este tema ({len(cards_tema)}):
{resumo_cards}

Entregue DUAS partes separadas EXATAMENTE pela linha `===CARDS_V5===`:

PARTE 1 (Markdown objetivo e cirúrgico):
- **✅ Cobertura Atual**: O que o baralho já domina bem.
- **🚨 Lacunas Críticas de Prova ({banca})**: Condutas, classificações, escores, diagnósticos diferenciais ou atualizações que FALTAM no baralho.
- **🗺️ Mapa Mental do Tema**: Esqueleto em 4–6 tópicos de tudo que cai sobre {tema}.

===CARDS_V5===

PARTE 2 (EXATAMENTE 5 flashcards no padrão HTML V5 — ZERO Cloze — cobrindo APENAS as lacunas críticas acima, cada um com Resposta Azul + Pegadinha + Tabela Comparativa Macro na 🗺️ VISÃO DO TEMA MAIOR destacando 👉 ESTE CARD + Rodapé):
Separe cada card com uma linha contendo exatamente `===CARD===`, e dentro de cada card use:
FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO"""

    config_v5 = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.25,
    )
    resp = _chamar_gemini(client, modelo, prompt, config=config_v5, api_key=api_key)
    texto = (resp.text or "").strip() if resp else ""
    if "===CARDS_V5===" in texto:
        analise, bloco_cards = texto.split("===CARDS_V5===", 1)
    else:
        analise, bloco_cards = texto, texto

    novos_cards = _parsear_cards_v5(bloco_cards, f"{tema.replace(' ', '_')} Lacuna_IA", f"Lacuna IA ({tema})")
    return analise.strip(), novos_cards


def gerar_questao_clinica_ia(
    api_key: str,
    cards_base: list[dict],
    banca: str = "USP / ENARE",
    modelo: str = MODELO_IA_PADRAO,
) -> dict:
    """
    Transforma cards reais do baralho do aluno em uma questão inédita estilo Residência Médica
    com vinheta clínica completa, 5 alternativas (A–E) e gabarito comentado.
    """
    client = _get_client(api_key)
    amostra = "\n".join(
        f"- Frente: {texto_plano_card(c.get('frente', ''))[:200]} | Verso: {texto_plano_card(c.get('verso', ''))[:200]}"
        for c in cards_base[:5]
    )
    prompt = f"""Crie UMA questão inédita de Residência Médica no padrão exigente da banca {banca}, inspirada nos conceitos abaixo do baralho do aluno.
CONCEITOS DO BARALHO:
{amostra}

Retorne APENAS um JSON válido com as chaves exatas:
{{
  "enunciado": "Caso clínico realista e detalhado com dados vitais/exames...",
  "alternativas": {{
    "A": "...",
    "B": "...",
    "C": "...",
    "D": "...",
    "E": "..."
  }},
  "correta": "A",
  "comentario": "Explicação clínica completa: por que a correta está certa, por que cada outra alternativa está errada e qual o conceito-chave do tema maior.",
  "tema": "Nome curto do tema"
}}"""
    resp = _chamar_gemini(
        client,
        modelo,
        prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
        api_key=api_key,
    )
    try:
        return json.loads((resp.text or "{}") if resp else "{}")
    except Exception:
        return {}


def chat_preceptor_acervo_ia(
    api_key: str,
    pergunta: str,
    cards_relacionados: list[dict],
    historico: list[dict],
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    """Chat Preceptor RAG que responde citando os flashcards reais do aluno + visão integrada do tema maior."""
    client = _get_client(api_key)
    contexto_cards = "\n".join(
        f"[Card {i+1}] Frente: {texto_plano_card(c.get('frente', ''))[:200]} | Verso: {texto_plano_card(c.get('verso', ''))[:220]}"
        for i, c in enumerate(cards_relacionados[:15])
    ) or "(Nenhum card diretamente relacionado encontrado no acervo.)"

    hist_txt = "\n".join(
        f"{'Aluno' if m['role'] == 'user' else 'Preceptor'}: {m['content'][:350]}"
        for m in historico[-6:]
    )

    prompt = f"""Você é o Preceptor Pessoal de Residência Médica do aluno.
Você tem acesso direto aos flashcards reais do baralho Anki dele listados abaixo.
Sempre que relevante:
1. Cite explicitamente o que ele JÁ estuda no baralho (ex.: "No seu Card 2 você já revisa...").
2. Conecte esse ponto ao **Tema Maior** (algoritmo completo, diagnósticos diferenciais e condutas irmãs).
3. Aponte pegadinhas de banca e o que vale a pena transformar em novo flashcard V5.

CARDS DO ACERVO RELACIONADOS:
{contexto_cards}

HISTÓRICO RECENTE:
{hist_txt}

PERGUNTA DO ALUNO:
{pergunta}"""
    resp = _chamar_gemini(client, modelo, prompt, api_key=api_key)
    return (resp.text or "").strip() if resp else ""
