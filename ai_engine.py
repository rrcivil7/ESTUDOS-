import re
from google import genai
from google.genai import types

MODELO_IA_PADRAO = "gemini-2.5-flash"


def gerar_flashcards_ia(
    api_key: str,
    conteudo: str,
    area: str,
    quantidade: int = 8,
    estilo: str = "Cloze (Omissão)",
    cards_existentes: list[dict] | None = None,
    imagem_bytes: bytes | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """
    Gera flashcards de alta performance para Residência Médica com consciência do acervo existente (Alça Fechada).
    Retorna lista de dicts: [{"frente": ..., "verso": ..., "tags": [...]}]
    """
    client = genai.Client(api_key=api_key)

    contexto_duplicatas = ""
    if cards_existentes:
        amostra = "\n".join(
            f"- {c.get('frente', '')[:120]}" for c in cards_existentes[:8]
        )
        contexto_duplicatas = f"""
ATENÇÃO (ALÇA FECHADA COM ANKI): O aluno JÁ POSSUI os seguintes cards sobre esse tema no baralho dele. NÃO repita esses conceitos, foque em lacunas, detalhes de prova, condutas ou diagnósticos diferenciais ainda não cobertos:
{amostra}
"""

    instrucao_estilo = (
        "Use formato Cloze (Omissão de Palavras) com {{c1::termo-chave}} na frente, e no verso coloque uma explicação clínica curta, pérola de prova ou mnemônico."
        if "Cloze" in estilo
        else "Use formato Pergunta Direta e Resposta Objetiva (Frente: caso clínico curto ou pergunta direta de prova; Verso: resposta exata + justificativa de 1-2 linhas)."
    )

    prompt = f"""Você é um preceptor especialista em provas de Residência Médica (USP, UNICAMP, UNIFESP, SUS-SP, ENARE).
Área: {area}
Quantidade desejada: {quantidade} flashcards de altíssimo rendimento.
{instrucao_estilo}
{contexto_duplicatas}

REGRAS ESTRITAS DE FORMATAÇÃO:
Retorne EXATAMENTE um card por linha no formato:
FRENTE ||| VERSO ||| TAGS_SEPARADAS_POR_ESPACO

Exemplo:
Na pancreatite aguda biliar leve, a colecistectomia deve ser realizada {{{{c1::na mesma internação}}}} ||| Evita recorrência precoce de novos episódios biliares. ||| Cirurgia_Geral Pancreatite
Sem numeração, sem markdown (** ou ##), sem texto introdutório ou final.

CONTEÚDO BASE DO ALUNO:
{conteudo}
"""

    contents = [prompt]
    if imagem_bytes:
        contents.append(types.Part.from_bytes(data=imagem_bytes, mime_type="image/png"))

    resp = client.models.generate_content(model=modelo, contents=contents)
    texto = resp.text or ""

    cards = []
    for linha in texto.splitlines():
        linha = linha.strip()
        if "|||" not in linha:
            continue
        partes = [p.strip() for p in linha.split("|||")]
        if len(partes) >= 2 and partes[0]:
            frente = partes[0]
            verso = partes[1]
            tags_raw = partes[2] if len(partes) >= 3 else area.replace(" ", "_")
            tags = [t.strip("#").strip() for t in re.split(r"[\s,]+", tags_raw) if t.strip()]
            cards.append({
                "frente": frente,
                "verso": verso,
                "tags": tags,
                "origem": "IA Residência",
            })
    return cards


def refinar_card_individual_ia(
    api_key: str,
    frente: str,
    verso: str,
    instrucao: str,
    modelo: str = MODELO_IA_PADRAO,
) -> tuple[str, str]:
    """Refina um card específico mantendo o padrão de alta performance."""
    client = genai.Client(api_key=api_key)
    prompt = f"""Refine este flashcard de Residência Médica seguindo a instrução do aluno.
Frente atual: {frente}
Verso atual: {verso}
Instrução: {instrucao}

Retorne APENAS uma linha no formato:
NOVA_FRENTE ||| NOVO_VERSO"""
    resp = client.models.generate_content(model=modelo, contents=prompt)
    texto = (resp.text or "").strip()
    if "|||" in texto:
        p = [x.strip() for x in texto.split("|||", 1)]
        return p[0], p[1]
    return frente, verso


def explicar_card_ia(
    api_key: str,
    frente: str,
    verso: str,
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    """Explica o raciocínio clínico por trás de um card durante o Estudo Ativo."""
    client = genai.Client(api_key=api_key)
    prompt = f"""Você é um preceptor de Residência Médica. Explique de forma objetiva, didática e focada em prova (máx. 5 linhas) o raciocínio clínico deste flashcard, incluindo pegadinhas comuns de banca:
Frente: {frente}
Verso: {verso}"""
    resp = client.models.generate_content(model=modelo, contents=prompt)
    return (resp.text or "").strip()


def analisar_lacunas_tema_ia(
    api_key: str,
    tema: str,
    banca: str,
    cards_tema: list[dict],
    modelo: str = MODELO_IA_PADRAO,
) -> tuple[str, list[dict]]:
    """
    Raio-X de Lacunas: analisa todos os cards que o aluno já possui sobre um tema
    e aponta o que falta para gabaritar na banca-alvo, já sugerindo cards faltantes.
    """
    client = genai.Client(api_key=api_key)
    resumo_cards = "\n".join(
        f"- {c.get('frente', '')[:160]} => {c.get('verso', '')[:120]}"
        for c in cards_tema[:40]
    ) or "(Nenhum card encontrado sobre esse tema no acervo atual.)"

    prompt = f"""Você é um preceptor sênior de Residência Médica especialista na banca {banca}.
Tema analisado: {tema}
Quantidade de cards que o aluno JÁ POSSUI sobre esse tema: {len(cards_tema)}

CARDS ATUAIS DO ALUNO:
{resumo_cards}

Faça duas entregas separadas EXATAMENTE pela linha `===NOVOS_CARDS===`:

PARTE 1 (Análise em Markdown objetivo):
- **Cobertura Atual**: O que o baralho já cobre bem.
- **🚨 Lacunas Críticas de Prova ({banca})**: Condutas, classificações, escores, diagnósticos diferenciais ou pegadinhas de diretriz recente que FALTAM no baralho.
- **🎯 Plano de Ação**: 2 recomendações práticas.

===NOVOS_CARDS===

PARTE 2 (6 flashcards Cloze de altíssimo rendimento APENAS para preencher as lacunas que faltam):
Um card por linha no formato:
FRENTE ||| VERSO ||| TAGS_SEPARADAS_POR_ESPACO
Sem numeração, sem markdown extra."""

    resp = client.models.generate_content(model=modelo, contents=prompt)
    texto = resp.text or ""
    if "===NOVOS_CARDS===" in texto:
        analise, bloco_cards = texto.split("===NOVOS_CARDS===", 1)
    else:
        analise, bloco_cards = texto, ""

    novos_cards = []
    for linha in bloco_cards.splitlines():
        linha = linha.strip()
        if "|||" not in linha:
            continue
        partes = [p.strip() for p in linha.split("|||")]
        if len(partes) >= 2 and partes[0]:
            tags_raw = partes[2] if len(partes) >= 3 else tema.replace(" ", "_")
            tags = [t.strip("#").strip() for t in re.split(r"[\s,]+", tags_raw) if t.strip()]
            novos_cards.append({
                "frente": partes[0],
                "verso": partes[1],
                "tags": tags + ["Gap_Analysis"],
                "origem": f"Lacuna IA ({tema})",
            })
    return analise.strip(), novos_cards


def gerar_questao_clinica_ia(
    api_key: str,
    cards_base: list[dict],
    banca: str = "USP / ENARE",
    modelo: str = MODELO_IA_PADRAO,
) -> dict:
    """
    Transforma cards reais do baralho do aluno em uma questão inédita estilo Residência Médica
    com vinheta clínica completa, 5 alternativas (A-E) e gabarito comentado.
    """
    import json

    client = genai.Client(api_key=api_key)
    amostra = "\n".join(
        f"- Frente: {c.get('frente', '')[:180]} | Verso: {c.get('verso', '')[:180]}"
        for c in cards_base[:5]
    )
    prompt = f"""Crie UMA questão inédita de Residência Médica no padrão da banca {banca}, inspirada nos conceitos abaixo do baralho do aluno.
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
  "comentario": "Explicação clínica completa do porquê a correta está certa e as demais incorretas.",
  "tema": "Nome curto do tema"
}}"""
    resp = client.models.generate_content(
        model=modelo,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    try:
        return json.loads(resp.text or "{}")
    except Exception:
        return {}


def chat_preceptor_acervo_ia(
    api_key: str,
    pergunta: str,
    cards_relacionados: list[dict],
    historico: list[dict],
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    """Chat Preceptor RAG que responde citando os flashcards reais do aluno + diretrizes atuais."""
    client = genai.Client(api_key=api_key)
    contexto_cards = "\n".join(
        f"[Card {i+1}] Frente: {c.get('frente', '')[:200]} | Verso: {c.get('verso', '')[:200]}"
        for i, c in enumerate(cards_relacionados[:12])
    ) or "(Nenhum card diretamente relacionado encontrado no acervo.)"

    hist_txt = "\n".join(
        f"{'Aluno' if m['role'] == 'user' else 'Preceptor'}: {m['content'][:300]}"
        for m in historico[-6:]
    )

    prompt = f"""Você é o Preceptor Pessoal de Residência Médica do aluno.
Você tem acesso direto aos flashcards do baralho Anki dele listados abaixo.
Sempre que relevante, mencione o que JÁ consta no baralho dele (ex: "No seu Card 2...") e complemente com raciocínio clínico, mnemônicos e pegadinhas de prova.

CARDS DO ACERVO RELACIONADOS:
{contexto_cards}

HISTÓRICO RECENTE:
{hist_txt}

PERGUNTA DO ALUNO:
{pergunta}"""
    resp = client.models.generate_content(model=modelo, contents=prompt)
    return (resp.text or "").strip()


def auditar_cards_ia(
    api_key: str,
    cards_candidatos: list[dict],
    modelo: str = MODELO_IA_PADRAO,
) -> list[dict]:
    """Audita cards longos/complexos e propõe versões atômicas em Cloze (sem alterar os originais)."""
    client = genai.Client(api_key=api_key)
    lista = "\n".join(
        f"{i+1}. FRENTE: {c.get('frente', '')[:250]} | VERSO: {c.get('verso', '')[:250]}"
        for i, c in enumerate(cards_candidatos[:6])
    )
    prompt = f"""Você é especialista em otimização de flashcards Anki para Residência Médica (princípio da informação mínima / Cloze).
Reescreva os cards longos/verbosos abaixo em versões ultra-objetivas e de alta retenção.

CARDS ORIGINAIS:
{lista}

Retorne APENAS os cards otimizados, um por linha no formato:
NOVA_FRENTE_CLOZE ||| NOVO_VERSO_CURTO ||| Otimizado_IA
Sem numeração, sem markdown extra."""
    resp = client.models.generate_content(model=modelo, contents=prompt)
    otimizados = []
    for linha in (resp.text or "").splitlines():
        linha = linha.strip()
        if "|||" not in linha:
            continue
        p = [x.strip() for x in linha.split("|||")]
        if len(p) >= 2 and p[0]:
            otimizados.append({
                "frente": p[0],
                "verso": p[1],
                "tags": ["Otimizado_IA"],
                "origem": "Auditoria IA",
            })
    return otimizados

