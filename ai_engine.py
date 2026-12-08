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
