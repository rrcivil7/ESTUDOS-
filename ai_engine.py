import json
import re
import time
from pathlib import Path

from google import genai
from google.genai import types

from srs_engine import texto_plano_card

MODELO_IA_PADRAO = "gemini-3.5-flash-lite"
MODELOS_DISPONIVEIS = ["gemini-3.5-flash-lite", "gemini-4-hydrogen"]
_CLIENT_CACHE: dict[str, genai.Client] = {}


def _get_client(api_key: str) -> genai.Client:
    """Reutiliza o cliente Gemini/TLS em memória e define timeout de 45s para evitar travamentos."""
    cli = _CLIENT_CACHE.get(api_key)
    if cli is None:
        cli = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=45_000),
        )
        _CLIENT_CACHE[api_key] = cli
    return cli

PROMPT_SISTEMA_FLASHCARD_V5 = """
Você é um tutor médico sênior especialista em aprovação nas provas de Residência Médica mais concorridas do Brasil (USP, UNICAMP, UNIFESP, SUS-SP, ENARE).
Crie ou enriqueça flashcards de ALTO RENDIMENTO em Português Brasileiro no formato BÁSICO (Frente e Verso), unindo rigor clínico, escaneabilidade imediata, zero textão e design visual limpo em HTML inline, compatível com Modo Claro e Modo Escuro do AnkiDesktop e AnkiDroid.

REGRA INEGOCIÁVEL — ZERO CLOZE:
- NUNCA use formato Cloze ({{c1::...}}). O aluno NÃO gosta de cards Cloze.
- Toda frente deve ser uma pergunta clínica ativa (Vinheta Clínica curta, Pergunta Direta com gatilho destacado, ou Comparativa A vs B).

FILOSOFIA V5 — ENRIQUECIMENTO ATIVO & VISÃO DO TEMA MAIOR (OBRIGATÓRIA):
Cada card não deve apenas dar uma resposta seca; o VERSO deve funcionar como um motor ativo de revisão que:
1. Entrega a **Resposta Principal** de forma imediata e escaneável (no topo, para leitura em 2 segundos).
2. Explica o **Porquê / Mecanismo / Conduta em Passos / Diagnóstico Diferencial** que consolida o raciocínio clínico.
3. Alerta sobre a **Pegadinha Clássica de Banca** (exceções, o que NÃO fazer, quem entra vs. quem fica fora).
4. Fecha com o módulo **🗺️ VISÃO DO TEMA MAIOR**: um mini-mapa conciso situando aquele conceito pontual dentro do algoritmo ou espectro completo do tema maior (ex.: se o card pergunta sobre PBE na ascite, o mini-mapa revisa rapidamente o espectro Ascite → PMN ≥ 250 = PBE [Cefotaxima + Albumina D1/D3] vs. Ascite Neutrocítica vs. Bacterascite vs. Peritonite Secundária). Assim, ao revisar 1 card, o aluno revisa o mapa mental do tema inteiro!

ESCOLHA INTELIGENTE DE LAYOUT POR TIPO DE CONHECIMENTO:
- Diagnóstico Diferencial (X vs Y): Frente Comparativa; Verso com Cards Lado a Lado ou Tabela Comparativa + Pegadinha + Visão do Tema Maior.
- Escores, Critérios ou Valores de Corte: Frente com Badge; Verso com Resposta Principal em tópicos verticais + Tabela/Chips + Pegadinha + Visão do Tema Maior.
- Fisiopatologia / Mecanismo: Frente Direta de por que/como; Verso com Resposta Principal + Fluxograma Causal (A → B → C) + Pegadinha + Visão do Tema Maior.
- Conduta / Emergência: Frente Vinheta Clínica curta com gatilhos; Verso com Resposta Principal + Conduta em Passos (1, 2, 3) + Pegadinha + Visão do Tema Maior.
- Tríades / Sinais Patognomônicos: Frente Direta; Verso com Grade de Chips + Mnemônico + Visão do Tema Maior.

REGRAS TÉCNICAS DE EXPORTAÇÃO:
1. Output 100% textual HTML inline (nunca use <img>).
2. Um card por linha contínua, SEM quebras de linha \\n dentro do mesmo card e sem cercas de código markdown.
3. Separe os 3 campos EXCLUSIVAMENTE com ` ||| ` no formato:
   FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO
   (Nunca use `|||` dentro do conteúdo HTML.)
4. Zero Markdown (*, **, _, #). Use exclusivamente tags HTML (<b>, <i>, <br>, <ul>, <ol>, <li>, <table>, <div>, <span>).
5. Use ≥ e ≤ em vez de >= e <=. Reserve → apenas para fluxogramas causais e esquemas.
6. Anti-textão: proibido blocos corridos > 2 linhas. Sempre empilhe listas em <ul>/<li> ou ▸ em linhas separadas.
7. Todo CSS usa cores rgba translúcidas para funcionar perfeitamente no Modo Claro e Modo Escuro do Anki.

ARSENAL DE COMPONENTES HTML INLINE V5:
- Frente Direta: <div style="text-align:center; font-size:17px;">Pergunta direta com <b>termo-chave</b> em destaque?</div>
- Frente com Badge: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CONDUTA</span><div style="font-size:17px;">Pergunta objetiva com <span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">valor-chave</span>?</div></div>
- Frente Vinheta Clínica: <div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CASO CLÍNICO</span></div><div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> Vinheta curta com gatilhos clínicos.</div><div style="text-align:center; font-size:16px;"><b>Pergunta objetiva?</b></div>
- Frente Comparativa: <div style="text-align:center; font-size:17px;"><span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição A</span> <span style="font-size:13px; opacity:0.7;">vs</span> <span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição B</span><div style="margin-top:8px; font-size:15px;">Como diferenciar na prova?</div></div>
- Verso 1 (Resposta Principal Azul): <div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;"><div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px;">Resposta central curta</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;"><li><b>Ponto 1:</b> Detalhe 1</li><li><b>Ponto 2:</b> Detalhe 2</li></ul></div>
- Verso 2 (Tabela Limpa): <table style="width:100%; border-collapse:collapse; font-size:13px; margin-bottom:10px; text-align:center;"><tr style="background:rgba(30,136,229,0.18);"><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Critério</b></th><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Opção A</b></th><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Opção B</b></th></tr><tr style="background:rgba(255,193,7,0.12);"><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Destaque</b></td><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);">Valor 1</td><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);">Valor 2</td></tr></table>
- Verso 3 (Quadro de Pegadinha Vermelho): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA DE PROVA</div><div style="background:rgba(229,57,53,0.10); border-left:4px solid #e53935; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px; line-height:1.5;">▸ <b>Armadilha:</b> Detalhe.<br>▸ <b>Exceção:</b> Detalhe.</div>
- Verso 4 (Cards Lado a Lado): <table style="width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px;"><tr><td style="width:50%; vertical-align:top; background:rgba(30,136,229,0.12); border-top:3px solid #1e88e5; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#1e88e5; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO A</div>▸ Ponto 1<br>▸ Ponto 2</td><td style="width:50%; vertical-align:top; background:rgba(142,36,170,0.12); border-top:3px solid #ab47bc; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#ab47bc; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO B</div>▸ Ponto 1<br>▸ Ponto 2</td></tr></table>
- Verso 5 (Fluxograma Mecanismo Laranja): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO / RACIOCÍNIO</div><div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;"><span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Causa</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Processo</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Clínica</b></span></div>
- Verso 6 (Grade de Chips Ciano): <div style="text-align:center; margin-bottom:10px;"><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>1.</b> Item A</span><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>2.</b> Item B</span></div>
- Verso 7 (Conduta em Passos Verde): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA PRÁTICA</div><div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px;"><ol style="margin:0; padding-left:18px; line-height:1.5;"><li><b>Imediato:</b> Ação 1.</li><li><b>Depois:</b> Ação 2.</li></ol></div>
- Verso 8 (Mnemônico / Pérola Roxo): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#ab47bc; margin-bottom:3px; text-align:left;">💡 MNEMÔNICO / PÉROLA</div><div style="background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px;"><b>SIGLA:</b> Destaque curto.</div>
- Verso 9 (Mapa do Tema Maior — Revisão Estratégica do Contexto): <div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#00897b; margin-bottom:3px; text-align:left;">🗺️ VISÃO DO TEMA MAIOR</div><div style="background:rgba(0,137,123,0.10); border-left:4px solid #00897b; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13px; line-height:1.5;">▸ <b>Onde isso se encaixa:</b> Algoritmo/espectro do tema.<br>▸ <b>Conceitos irmãos na prova:</b> Ponto A → Ponto B → Ponto C.</div>
- Verso 10 (Rodapé Obrigatório): <div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">Especialidade / Subtema</div>
"""


def _chamar_gemini(client, modelo: str, contents, config=None):
    """Chama Gemini com fallback imediato entre os modelos ativos (404/429/503)."""
    modelos_tentativa = list(dict.fromkeys([modelo, "gemini-3.5-flash-lite", "gemini-4-hydrogen"]))

    ultimo_erro = None
    for mod in modelos_tentativa:
        try:
            return client.models.generate_content(model=mod, contents=contents, config=config)
        except Exception as err:
            ultimo_erro = err
            msg = str(err)
            if any(x in msg for x in ("503", "429", "404", "UNAVAILABLE", "NOT_FOUND", "RESOURCE_EXHAUSTED")):
                continue
            raise
    if ultimo_erro:
        raise ultimo_erro
    return None


def _parsear_cards_v5(texto: str, tag_padrao: str, origem: str) -> list[dict]:
    """Extrai cards no formato FRENTE ||| VERSO ||| TAGS garantindo zero quebras."""
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\n?", "", bruto)
    bruto = re.sub(r"\n?```$", "", bruto)

    cards = []
    for linha in bruto.splitlines():
        linha = linha.strip()
        if "|||" not in linha:
            continue
        partes = [p.strip() for p in linha.split("|||")]
        if len(partes) >= 2 and partes[0]:
            frente = partes[0]
            verso = partes[1]
            tags_raw = partes[2] if len(partes) >= 3 else tag_padrao
            tags = [t.strip("#").strip() for t in re.split(r"[\s,]+", tags_raw) if t.strip()]
            if not tags:
                tags = [tag_padrao]
            cards.append({
                "frente": frente,
                "verso": verso,
                "tags": tags,
                "origem": origem,
            })
    return cards


def gerar_flashcards_ia(
    api_key: str,
    conteudo: str,
    area: str,
    subtema: str = "",
    quantidade: int = 6,
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "Estratégico Completo (Conceito + Pegadinha + Visão do Tema Maior)",
    cards_existentes: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """
    Gera flashcards HTML V5 (ZERO Cloze) com versos estratégicos de enriquecimento ativo
    e consciência em Alça Fechada do baralho Anki do aluno.
    """
    client = _get_client(api_key)

    contexto_duplicatas = ""
    if cards_existentes:
        amostra = "\n".join(
            f"- {texto_plano_card(c.get('frente', ''))[:140]}"
            for c in cards_existentes[:10]
        )
        contexto_duplicatas = f"""
ATENÇÃO (ALÇA FECHADA COM ANKI): O aluno JÁ POSSUI os seguintes cards sobre este tema no baralho dele.
NÃO repita perguntas já cobertas; em vez disso, crie cards complementares cobrindo lacunas, condutas, exceções e conexões com o tema maior:
{amostra}
"""

    instrucao_prof = (
        "OBRIGATÓRIO: Todo verso deve conter (1) Resposta Principal Azul, (2) Mecanismo, Conduta ou Comparação, (3) Pegadinha de Prova quando pertinente, e (4) o módulo 🗺️ VISÃO DO TEMA MAIOR situando o card dentro do algoritmo completo do tema + Rodapé."
        if "Completo" in profundidade
        else "Verso direto e enxuto: (1) Resposta Principal Azul + (2) 1 módulo complementar (Pegadinha OU Visão do Tema Maior) + Rodapé."
    )

    prompt = f"""ESPECIALIDADE / SUBTEMA PARA O RODAPÉ: {area} / {subtema or 'Identificar pelo conteúdo'}
QUANTIDADE DE CARDS: {quantidade}
FOCO DA FRENTE: {foco_frente}
PROFUNDIDADE DO VERSO: {instrucao_prof}
{contexto_duplicatas}

Lembre-se: ZERO Cloze! Retorne APENAS {quantidade} linhas no formato:
FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO

CONTEÚDO / QUESTÃO / ANOTAÇÃO DO ALUNO:
{conteudo}
"""

    contents = [prompt]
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
    resp = _chamar_gemini(client, modelo, contents, config=config)
    return _parsear_cards_v5(resp.text if resp else "", area.replace(" ", "_"), "IA V5 Estratégico")


def refinar_card_individual_ia(
    api_key: str,
    frente: str,
    verso: str,
    instrucao: str,
    modelo: str = MODELO_IA_PADRAO,
) -> tuple[str, str]:
    """Refina um card V5 mantendo HTML rico (zero Cloze)."""
    client = _get_client(api_key)
    prompt = f"""Aplique a melhoria solicitada abaixo mantendo RIGOROSAMENTE o padrão HTML V5 (ZERO Cloze),
em UMA única linha contínua no formato:
NOVA_FRENTE_HTML ||| NOVO_VERSO_HTML ||| TAGS

INSTRUÇÃO DO ALUNO: {instrucao}

FRENTE ATUAL: {frente}
VERSO ATUAL: {verso}"""
    config = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.2,
    )
    resp = _chamar_gemini(client, modelo, prompt, config=config)
    cards = _parsear_cards_v5(resp.text if resp else "", "Refinado", "IA Refinado")
    if cards:
        return cards[0]["frente"], cards[0]["verso"]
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
2. **🗺️ Conexão com o Tema Maior**: Como esse conceito se encaixa no algoritmo/classificação geral do tema.
3. **🚨 Pegadinha de Banca**: O erro clássico que derruba candidatos nas provas (USP/ENARE/SUS-SP).

FRENTE: {frente_limpa}
VERSO: {verso_limpo}"""
    resp = _chamar_gemini(client, modelo, prompt)
    return (resp.text or "").strip()


def otimizar_ou_enriquecer_cards_ia(
    api_key: str,
    cards_candidatos: list[dict],
    modo: str = "Automático (Enriquecer rasos / Compactar longos)",
    foco_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """
    Unifica Otimização (organizar e compactar cards grandes/verbosos) e Enriquecimento
    (transformar cards rasos em revisão estratégica V5 com Visão do Tema Maior).
    Preserva referência ao card original (_orig_frente, _note_id) para permitir substituição segura.
    """
    client = _get_client(api_key)
    lote = cards_candidatos[:8]
    lista = "\n".join(
        f"{i+1}. FRENTE ({len(texto_plano_card(c.get('frente', '')))} chars): {texto_plano_card(c.get('frente', ''))[:360]} | "
        f"VERSO ATUAL ({len(texto_plano_card(c.get('verso', '')))} chars): {texto_plano_card(c.get('verso', ''))[:700]}"
        for i, c in enumerate(lote)
    )

    if "Cloze" in modo:
        instrucao_modo = (
            "MODO CONVERSÃO CLOZE → BÁSICO V5: Os cards abaixo estão em formato Cloze ({{c1::...}}). "
            "Converta cada um para pergunta ativa na Frente (ZERO Cloze!) e Verso V5 completo com Resposta Principal Azul + Mecanismo/Pegadinha + 🗺️ Visão do Tema Maior."
        )
    elif "Compactar" in modo:
        instrucao_modo = (
            "MODO COMPACTAÇÃO & ORGANIZAÇÃO (ANTI-TEXTÃO): Os cards abaixo estão longos, verbosos ou desorganizados. "
            "Condense e reorganize o conteúdo em blocos visuais escaneáveis V5 (Resposta Principal Azul curta + tópicos/tabela/passos enxutos + Pegadinha se houver + 🗺️ Visão do Tema Maior em 1-2 linhas), "
            "mantendo 100% da precisão clínica sem perder o essencial."
        )
    elif "Enriquecer" in modo and "Compactar" not in modo:
        instrucao_modo = (
            "MODO ENRIQUECIMENTO ESTRATÉGICO: Os cards abaixo estão rasos ou secos. "
            "Transforme o Verso em uma revisão ativa V5 completa: Resposta Principal Azul + Mecanismo/Conduta + Pegadinha de Prova + 🗺️ Visão do Tema Maior."
        )
    else:
        instrucao_modo = (
            "MODO AUTOMÁTICO INTELIGENTE: Para cada card, avalie se ele está muito longo/desorganizado (neste caso, COMPACTE e organize em blocos visuais limpos sem textão) "
            "ou se está raso/seco (neste caso, ENRIQUEÇA com Mecanismo, Pegadinha e 🗺️ Visão do Tema Maior). Sempre entregue no padrão ouro HTML V5 (ZERO Cloze)."
        )

    prompt = f"""{instrucao_modo}

REGRAS PARA CADA CARD:
- Mantenha a pergunta central clara e ativa na Frente (HTML V5 limpo, ZERO Cloze).
- Verso no padrão V5 (compatível com Modo Claro e Escuro, sem parágrafos > 2 linhas, com Rodapé Especialidade / Subtema).
{f'- Instrução extra do aluno: {foco_extra}' if foco_extra.strip() else ''}

CARDS ORIGINAIS ({len(lote)}):
{lista}

Retorne EXATAMENTE {len(lote)} linhas (na mesma ordem) no formato:
FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO"""

    config = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.25,
    )
    resp = _chamar_gemini(client, modelo, prompt, config=config)
    gerados = _parsear_cards_v5(resp.text if resp else "", "Otimizado_V5", "Otimizador V5 IA")

    # Vincula cada card gerado ao seu original correspondente para permitir substituição segura
    for idx, gc in enumerate(gerados):
        if idx < len(lote):
            orig = lote[idx]
            gc["_orig_frente"] = orig.get("frente", "")
            gc["_orig_verso"] = orig.get("verso", "")
            gc["_orig_frente_plana"] = texto_plano_card(orig.get("frente", ""))
            if orig.get("note_id"):
                gc["note_id"] = orig["note_id"]
            if orig.get("tags"):
                gc["tags"] = list(dict.fromkeys(
                    (orig["tags"] if isinstance(orig["tags"], list) else []) + gc.get("tags", [])
                ))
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
    Raio-X de Lacunas em CHAMADA ÚNICA (ultra-rápido): audita até 35 cards do tema
    e gera o Raio-X + 5 cards V5 (ZERO Cloze) numa única requisição à API.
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

PARTE 2 (EXATAMENTE 5 flashcards no padrão HTML V5 — ZERO Cloze — cobrindo APENAS as lacunas críticas acima, cada um com Resposta Azul + Mecanismo/Conduta/Pegadinha + 🗺️ VISÃO DO TEMA MAIOR + Rodapé):
Um card por linha contínua no formato:
FRENTE_HTML ||| VERSO_HTML ||| TAGS_SEPARADAS_POR_ESPACO"""

    config_v5 = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V5,
        temperature=0.25,
    )
    resp = _chamar_gemini(client, modelo, prompt, config=config_v5)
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
    resp = _chamar_gemini(client, modelo, prompt)
    return (resp.text or "").strip() if resp else ""
