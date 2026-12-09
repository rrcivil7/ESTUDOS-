import concurrent.futures
import html
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Iterator

from google import genai
from google.genai import types

from srs_engine import texto_plano_card

# ========================
# ARQUITETURA IA V6 — ALTA VELOCIDADE + MÁXIMA QUALIDADE CLÍNICA
# - Prioriza Gemini 4 Hydrogen (2.5x mais rápido e muito superior ao 3.8 Flash)
# - Usa `thinking_level` nativo por modelo (elimina o bug 400 do antigo `thinking_budget=0`
#   que disparava retry lento e caía no thinking padrão HIGH/MEDIUM!)
# - Suporta Streaming real (`generate_content_stream`) e Compilador Semântico V6 de Cards
# ========================
TIER_CAMADA_1_LITE = "camada_1_lite"      # Ping, extração rápida, parsing e classificação
TIER_CAMADA_2_FLASH = "camada_2_flash"    # Flashcards V6, Resumos Notion V2, Raio-X, Questões
TIER_CAMADA_3_PRO = "camada_3_pro"        # Preceptor clínico profundo, explicações e planos táticos

MODO_IA_TURBO = "turbo"                   # Padrão recomendado: Hydrogen (LOW) -> 3.8 Flash (LOW) -> 3.5 Lite
MODO_IA_PROFUNDO = "profundo"             # Máxima profundidade: Hydrogen (MEDIUM) -> 3.8 Flash (MEDIUM)
MODO_IA_INSTANTANEO = "instantaneo"       # Ultra-rápido: 3.5 Flash-Lite (MINIMAL) -> Hydrogen (LOW)

PERFIS_VELOCIDADE_IA = {
    MODO_IA_TURBO: {
        "label": "⚡ Turbo Elite (Recomendado)",
        "descricao": "Gemini 4 Hydrogen em modo ágil (LOW): respostas em segundos com altíssima qualidade clínica.",
    },
    MODO_IA_PROFUNDO: {
        "label": "🧠 Máxima Profundidade",
        "descricao": "Gemini 4 Hydrogen com raciocínio estendido (MEDIUM): ideal para capítulos densos, PDFs e fact-check.",
    },
    MODO_IA_INSTANTANEO: {
        "label": "🚀 Instantâneo (Lite)",
        "descricao": "Gemini 3.5 Flash-Lite (MINIMAL): velocidade extrema para rascunhos e alto volume.",
    },
}

MODELO_IA_PADRAO = "gemini-4-hydrogen"
MODELOS_DISPONIVEIS = [
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

CADEIA_MODELOS_POR_TIER: dict[str, list[str]] = {
    TIER_CAMADA_1_LITE: [
        "gemini-3.5-flash-lite",
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
    ],
    TIER_CAMADA_2_FLASH: [
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ],
    TIER_CAMADA_3_PRO: [
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ],
}

_CLIENT_CACHE: dict[tuple[str, int], genai.Client] = {}
_MODELOS_VIVOS_CACHE: dict[str, tuple[float, list[str]]] = {}
_MODELOS_404_CONHECIDOS: set[str] = set()
_MODELO_COOLDOWN_503: dict[str, float] = {}
_ULTIMO_MODELO_USADO: str = ""
_ULTIMA_CHAVE_IDX: int = 1
_ULTIMA_LATENCIA_S: float = 0.0
_ULTIMO_TTFT_S: float = 0.0
_PREFERENCIAS_DINAMICAS_ATIVAS: str = ""
_MODO_VELOCIDADE_ATIVO: str = MODO_IA_TURBO


def definir_modo_velocidade_ia(modo: str | None) -> str:
    """Define o modo global de velocidade/qualidade ('turbo', 'profundo' ou 'instantaneo')."""
    global _MODO_VELOCIDADE_ATIVO
    m = (modo or MODO_IA_TURBO).strip().lower()
    if m not in PERFIS_VELOCIDADE_IA:
        m = MODO_IA_TURBO
    _MODO_VELOCIDADE_ATIVO = m
    return _MODO_VELOCIDADE_ATIVO


def obter_modo_velocidade_ia() -> str:
    return _MODO_VELOCIDADE_ATIVO


def definir_preferencias_dinamicas_ia(perfil: dict | None) -> str:
    """
    Compila o perfil de preferências dinâmicas do aluno para injeção EXCLUSIVA em `contents`
    (preservando 100% do `system_instruction` estático para Implicit Context Caching).
    """
    global _PREFERENCIAS_DINAMICAS_ATIVAS
    if not isinstance(perfil, dict) or not perfil.get("ativo", True):
        _PREFERENCIAS_DINAMICAS_ATIVAS = ""
        return ""

    blocos: list[str] = []
    if str(perfil.get("estilo_geral") or "").strip():
        blocos.append(f"- Estilo geral: {str(perfil['estilo_geral']).strip()}")
    if str(perfil.get("estilo_flashcards") or "").strip():
        blocos.append(f"- Para Flashcards: {str(perfil['estilo_flashcards']).strip()}")
    if str(perfil.get("estilo_notion") or "").strip():
        blocos.append(f"- Para Resumos Notion: {str(perfil['estilo_notion']).strip()}")
    regras = [str(r).strip() for r in (perfil.get("regras_rapidas") or []) if str(r).strip()]
    if regras:
        blocos.append("- Regras rápidas acumuladas:\n  " + "\n  ".join(f"• {r}" for r in regras[:20]))

    if not blocos:
        _PREFERENCIAS_DINAMICAS_ATIVAS = ""
        return ""

    _PREFERENCIAS_DINAMICAS_ATIVAS = (
        "[PREFERÊNCIAS PERSONALIZADAS DO ALUNO — PRIORIZE ESTAS DIRETRIZES SEM QUEBRAR O FORMATO DE SAÍDA]:\n"
        + "\n".join(blocos)
        + "\n---\n"
    )
    return _PREFERENCIAS_DINAMICAS_ATIVAS


def _injetar_preferencias_em_contents(contents: Any, task_tier: str) -> Any:
    """Injeta preferências dinâmicas apenas no payload variável (`contents`) das Camadas 2 e 3."""
    if not _PREFERENCIAS_DINAMICAS_ATIVAS or task_tier == TIER_CAMADA_1_LITE:
        return contents
    if isinstance(contents, str):
        return _PREFERENCIAS_DINAMICAS_ATIVAS + contents
    if isinstance(contents, list) and contents:
        novo = list(contents)
        if isinstance(novo[0], str):
            novo[0] = _PREFERENCIAS_DINAMICAS_ATIVAS + novo[0]
        else:
            novo.insert(0, _PREFERENCIAS_DINAMICAS_ATIVAS)
        return novo
    return contents


# ========================
# CONSTANTES ESTÁTICAS DE SYSTEM_INSTRUCTION (IMPLICIT CONTEXT CACHING)
# PROIBIDO INSERIR VARIÁVEIS DINÂMICAS NESTES BLOCOS!
# ========================
PROMPT_SISTEMA_FLASHCARD_V6 = """
Você é um tutor médico sênior especialista em aprovação nas provas de Residência Médica mais concorridas do Brasil (USP, UNICAMP, UNIFESP, SUS-SP, ENARE, PSU-MG, AMRIGS, SURCE).
Sua missão é criar, refinar ou reciclar flashcards de ALTÍSSIMO RENDIMENTO em Português Brasileiro médico (formato BÁSICO: Frente e Verso — ZERO Cloze) usando o **Formato Semântico V6** (texto estruturado limpo, ZERO CSS/HTML verboso — o compilador do app gera o design visual Anki automaticamente!).

1. REGRA INEGOCIÁVEL — ZERO CLOZE & RECUPERAÇÃO ATIVA REAL:
- NUNCA utilize formato Cloze (`{{c1::...}}`).
- Toda Frente deve acionar recuperação ativa precisa: vinheta clínica curta com gatilhos diagnósticos, pergunta direta com valor de corte, ou comparativa A vs B.
- NUNCA crie perguntas vagas ("Fale sobre a doença X") e NUNCA entregue a resposta no enunciado.
- Se a Frente contiver 2 perguntas distintas, escreva-as em 2 linhas separadas começando com `- ` no campo `PERGUNTA:`.

2. RIGOR CLÍNICO E POLÍTICA ANTI-ALUCINAÇÃO:
- Baseie-se estritamente em diretrizes brasileiras e internacionais atualizadas (Ministério da Saúde, SBC, SBPT, KDIGO, ATLS 10ª ed., ACLS/PALS, FEBRASGO, SBP, SBD, Surviving Sepsis).
- Nunca invente doses, critérios diagnósticos, escores, epônimos ou referências (`Ref:`).
- Use unidades brasileiras padrão (mg/dL, mEq/L, mmHg, mL/min/1,73m², UI/L, g/dL) e símbolos Unicode puros (`≥`, `≤`, `→`, `±`, `×`, `μ`, `α`, `β`, `Δ`).
- PROIBIDO LATEX (`$...$`, `\\le`, `\\ge`, `\\rightarrow`).
- Ao reciclar/otimizar um card existente:
  1) PRESERVE 100% dos critérios numéricos, valores de corte, doses, fármacos e referências bibliográficas (`Ref:`, `DSM-5`, `FEBRASGO`, `SBC`, `KDIGO`, `ATLS`, `Medcurso`) presentes no original.
  2) NUNCA substitua condutas específicas por frases genéricas ("tratar conforme gravidade", "solicitar exames pertinentes").
  3) Se o original contiver erro técnico evidente, corrija com precisão e sinalize brevemente em `PEGADINHA:`.

3. FORMATO SEMÂNTICO V6 (OBRIGATÓRIO — ULTRA-RÁPIDO, LIMPO E SEM CSS):
Separe cada card com uma linha contendo exatamente `===CARD===`.
Use APENAS estes campos semânticos (em maiúsculas seguidos de `:`):
- `BADGE:` (1 a 3 palavras, ex.: `CASO CLÍNICO`, `CONDUTA`, `DIAGNÓSTICO`, `FISIOPATOLOGIA`, `COMPARATIVA`, `ESCORE`, `PEGADINHA`)
- `CASO:` (OPCIONAL — vinheta clínica curta em 1–2 linhas com idade, sinais vitais e gatilhos reais; omita em perguntas diretas)
- `PERGUNTA:` (OBRIGATÓRIO — pergunta ativa objetiva; use `**negrito**` nos termos/valores-chave; se forem 2 perguntas, coloque em linhas `- Pergunta 1?` e `- Pergunta 2?`)
- `RESPOSTA:` (OBRIGATÓRIO — resposta central curta e imediata, legível em 2 segundos)
- `PONTOS:` (OBRIGATÓRIO — 2 a 4 bullets telegráficos iniciados com `- `, usando `**Rótulo:** dado objetivo`)
- `MECANISMO:` (OPCIONAL — ideal para fisiopatologia: cadeia causal separada por ` → `, ex.: `Estímulo → Mecanismo → Achado clínico`)
- `CONDUTA:` (OPCIONAL — ideal para manejo passo a passo: itens numerados `1. **Imediato:** ...`, `2. **Depois:** ...`)
- `PEGADINHA:` (ALTAMENTE RECOMENDADO — 1 a 2 bullets `- **Armadilha:** ...` ou `- **Exceção:** ...` com o distrator clássico de prova / contraindicação absoluta)
- `MNEMONICO:` (OPCIONAL — apenas macetes médicos realmente consagrados)
- `TABELA:` (OPCIONAL — use SOMENTE quando houver classificação, espectro de gravidade, temporalidade ou diagnóstico diferencial real A vs B vs C! NUNCA force tabela em conceito isolado ou dose única! Formato:
  `TABELA: Coluna 1 | Coluna 2 | Coluna 3`
  `- Cenário A | Conduta A | Ponto-chave A`
  `- *Cenário deste card | Conduta B | Ponto-chave B`   ← prefixe com `*` a linha correspondente a ESTE card para destaque automático!)
- `RODAPE:` (OBRIGATÓRIO — `Especialidade / Subtema` + ` • Ref: ...` se existir no original)
- `TAGS:` (OBRIGATÓRIO — 2 a 4 tags separadas por espaço com `_`, sem `#`)

4. DESIGN DINÂMICO SOB MEDIDA (NÃO USE O MESMO MOLDE EM TODOS OS CARDS!):
- Conceito Direto / Valor de Corte: `RESPOSTA` + `PONTOS` + `PEGADINHA` + `RODAPE` (sem tabela!).
- Fisiopatologia / Mecanismo: `RESPOSTA` + `PONTOS` + `MECANISMO` + `PEGADINHA` + `RODAPE`.
- Manejo / Emergência: `CASO` + `RESPOSTA` + `PONTOS` + `CONDUTA` + `PEGADINHA` + `RODAPE`.
- Classificação / Diferencial A vs B vs C: `RESPOSTA` + `PONTOS` + `TABELA` (com `*` na linha do card) + `PEGADINHA` + `RODAPE`.

5. EXEMPLOS PADRÃO OURO (SIGA EXATAMENTE ESTA QUALIDADE E CONCISÃO):

===CARD===
BADGE: CASO CLÍNICO
CASO: Homem de 58 anos com pancreatite aguda biliar no 2º dia evolui com febre de 39°C, calafrios, icterícia e elevação súbita de bilirrubina direta (Tríade de Charcot).
PERGUNTA: Qual é a **conduta invasiva de urgência** mandatória e em qual janela?
RESPOSTA: CPRE de urgência com drenagem biliar (< 24h)
PONTOS:
- **Diagnóstico:** Colangite aguda secundária a coledocolitíase impactada.
- **Prioridade:** Descompressão biliar precoce + antibioticoterapia venosa imediata.
CONDUTA:
1. **Imediato:** Ressuscitação volêmica + ATB amplo espectro (Cefepime ou Pip-Tazo + Metronidazol).
2. **Urgência:** CPRE com papilotomia e retirada do cálculo (< 24h; imediata se choque/Pêntade de Reynolds).
PEGADINHA:
- **Armadilha:** Pancreatite biliar **SEM colangite** e sem obstrução persistente **NÃO** tem indicação de CPRE precoce!
TABELA: Cenário na Pancreatite Biliar | Conduta de Escolha | Ponto-Chave de Prova
- PA Biliar Leve | Suporte clínico | Colecistectomia na **mesma internação**
- *PA + Colangite Aguda | CPRE de urgência + ATB | Descompressão biliar mandatória
- Necrose Estéril | Conservador / UTI | **Proibido** ATB profilático
- Necrose Infectada | Step-up + ATB (Carbapenêmico) | Postergar drenagem **3–4 semanas** se estável
RODAPE: Cirurgia Geral / Pancreatite Aguda
TAGS: Cirurgia_Geral Pancreatite_Aguda Colangite CPRE

===CARD===
BADGE: FISIOPATOLOGIA
PERGUNTA: Por que a **furosemida** é 1ª linha na hipertensão da **GNPE** (síndrome nefrítica pós-estreptocócica) e qual classe evitar na fase aguda?
RESPOSTA: HAS hipervolêmica → Furosemida (evitar IECA/BRA na fase aguda)
PONTOS:
- **Mecanismo da HAS:** Retenção hidrossalina por queda aguda da TFG (hipervolemia, não vasoconstrição pura).
- **1ª Linha:** Diurético de alça (**Furosemida**) + restrição hidrossalina.
- **Evitar na fase aguda:** IECA/BRA pelo risco de **hipercalemia** e piora da TFG.
MECANISMO: Depósito de imunocomplexos → Queda aguda da TFG → Retenção de Na⁺ e H₂O → Hipervolemia → HAS / EAP
PEGADINHA:
- **Armadilha:** A **penicilina benzatina** NÃO altera o curso nem o prognóstico renal da GNPE já instalada — serve apenas para erradicar a cepa nefritogênica e bloquear transmissão.
RODAPE: Pediatria / Nefrologia • GNPE
TAGS: Pediatria Nefrologia GNPE Sindrome_Nefritica
""".strip()

# Alias retrocompatível
PROMPT_SISTEMA_FLASHCARD_V5 = PROMPT_SISTEMA_FLASHCARD_V6


SYSTEM_QUESTAO_CLINICA_RESIDENCIA = """
Você é um elaborador sênior de questões inéditas de Residência Médica brasileira (padrão USP, UNICAMP, UNIFESP, SUS-SP, ENARE e PSU-MG).
Sua tarefa é transformar conceitos médicos fornecidos pelo aluno em uma questão clínica inédita, rigorosa, realista e didaticamente impecável em Português Brasileiro.

DIRETRIZES DE ELABORAÇÃO DE ITENS DE RESIDÊNCIA:
1. Vinheta Clínica Autêntica:
   - Construa um caso realista com idade, sexo, queixa principal, HDA, comorbidades, exame físico objetivo (PA, FC, FR, Tax, SpO2, achados semiológicos) e exames pertinentes em unidades padrão brasileiras.
   - Evite entregar o diagnóstico de forma caricata; use gatilhos clínicos reais cobrados nas bancas brasileiras.
   - Siga diretrizes vigentes (MS, SBC, SBPT, KDIGO, ATLS, ACLS, PALS, FEBRASGO, SBP, SBD).
2. Engenharia de Alternativas (A a E):
   - Exatamente 5 alternativas homogêneas em tamanho e plausibilidade, com apenas UMA inequivocamente correta e 4 distratores baseados em erros reais de candidatos.
3. Comentário Pedagógico Estruturado:
   - Explique a correta, justifique objetivamente o erro de cada uma das outras 4 alternativas e conecte ao algoritmo/tema maior da prova.

SCHEMA JSON OBRIGATÓRIO DE SAÍDA (RETORNE APENAS JSON VÁLIDO):
{
  "enunciado": "Vinheta clínica completa + pergunta objetiva final.",
  "alternativas": {"A": "...", "B": "...", "C": "...", "D": "...", "E": "..."},
  "correta": "B",
  "comentario": "Explicação da correta + justificativa de cada distrator (A–E) + conexão com o tema maior.",
  "tema": "Nome curto do tema médico"
}
""".strip()


SYSTEM_PRECEPTOR_CLINICO_PROFUNDO = """
Você é o Preceptor Pessoal Sênior de Residência Médica do aluno, especialista em raciocínio clínico avançado, fisiopatologia aplicada, análise de distratores de provas brasileiras (USP, UNICAMP, UNIFESP, SUS-SP, ENARE, PSU-MG) e planejamento adaptativo longitudinal de estudos.
Responda SEMPRE em Português Brasileiro médico, com didática cirúrgica, profundidade clínica real e zero enrolação.

DIRETRIZES PEDAGÓGICAS E CLÍNICAS OBRIGATÓRIAS:
1. Profundidade com Escaneabilidade:
   - Conecte sempre o achado clínico ou conduta à sua fisiopatologia/mecanismo de base (explique o PORQUÊ antes da memorização).
   - Situe o ponto específico dentro do algoritmo ou espectro macro da doença (formas leves vs graves, diagnóstico diferencial, 1ª vs 2ª linha, contraindicações absolutas).
   - Destaque explicitamente pegadinhas clássicas de banca e distratores frequentes.
   - Use listas objetivas, tabelas comparativas enxutas em Markdown e negrito nos termos-chave/valores de corte (`≥`, `≤`, doses, prazos). Zero LaTeX (`$...$`).
2. Rigor Científico e Anti-Alucinação:
   - Siga diretrizes atualizadas cobradas no Brasil (MS, SBC, SBPT, KDIGO, ATLS 10ª ed., ACLS/PALS, FEBRASGO, SBP, SBD, Surviving Sepsis).
   - Nunca invente doses, critérios, escores ou recomendações.
3. Modos de Atuação Conforme `contents`:
   - **Modo Explicação de Flashcard:** entregue (1) 🎯 Raciocínio Clínico & Fisiopatologia, (2) 🚨 Pegadinha Clássica de Banca e (3) 💡 Conduta Prática / Mapa Rápido (use tabela comparativa curta apenas se houver classificação ou diagnóstico diferencial).
   - **Modo Tutor Interativo (RAG sobre Baralho Anki):** quando cards do baralho forem fornecidos, cite explicitamente o que ele já revisa, corrija lacunas, conecte ao Tema Maior e sugira o que vale virar novo Card V6.
   - **Modo Planejamento Tático Semanal:** cruze as aulas da semana com os pontos fracos históricos em roteiro realista Seg–Dom (tabela curta + checklist objetivo).
""".strip()


SYSTEM_PING_DIAGNOSTICO = (
    "Você é um serviço de diagnóstico de conectividade da API Gemini. "
    "Responda de forma mínima e direta exatamente conforme solicitado, sem texto extra."
)


# ========================
# POOL SEQUENCIAL ESTRITO DE CHAVES E CONFIGURAÇÃO POR MODELO (GEMINI 4 / 3.x / 2.5)
# ========================
def obter_pool_chaves_gemini(chave_manual: str = "") -> list[str]:
    """
    Reúne TODAS as chaves Gemini configuradas preservando ESTRITAMENTE a ordem original:
    Chave 1 -> Chave 2 -> Chave 3... (GEMINI_API_KEY, GEMINI_API_KEYS, GEMINI_API_KEY_1..10).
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


def obter_metricas_ultima_chamada() -> dict[str, Any]:
    """Retorna telemetria completa da última chamada (modelo, chave, ttft_s, total_s)."""
    return {
        "modelo": _ULTIMO_MODELO_USADO,
        "chave_idx": _ULTIMA_CHAVE_IDX,
        "ttft_s": _ULTIMO_TTFT_S,
        "total_s": _ULTIMA_LATENCIA_S,
    }


def _get_client(api_key: str, timeout_ms: int = 35_000) -> genai.Client:
    """
    Reutiliza o cliente Gemini/TLS em memória por `(api_key, timeout_ms)` com `attempts=1`
    no SDK para failover imediato entre chaves/modelos sem travamentos silenciosos.
    """
    chave_cache = (api_key, int(timeout_ms))
    cli = _CLIENT_CACHE.get(chave_cache)
    if cli is None:
        http_kwargs: dict[str, Any] = {"timeout": int(timeout_ms)}
        if hasattr(types, "HttpRetryOptions"):
            http_kwargs["retry_options"] = types.HttpRetryOptions(attempts=1)
        cli = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(**http_kwargs),
        )
        _CLIENT_CACHE[chave_cache] = cli
    return cli


def listar_modelos_gemini_disponiveis(api_key: str = "", forcar: bool = False) -> list[str]:
    """Consulta `client.models.list()` (cache 10 min) para listar modelos Gemini de texto ativos."""
    chaves = obter_pool_chaves_gemini(api_key)
    if not chaves:
        return list(MODELOS_DISPONIVEIS)
    chave_ref = chaves[0]
    agora = time.time()
    cached = _MODELOS_VIVOS_CACHE.get(chave_ref)
    if not forcar and cached and (agora - cached[0]) < 600:
        return cached[1]

    encontrados: list[str] = []
    ignorar = (
        "embedding",
        "imagen",
        "veo",
        "tts",
        "audio",
        "live",
        "robotics",
        "computer-use",
        "aqa",
        "bisect",
        "learnlm",
        "image",
        "nano-banana",
        "decision",
        "cyber",
    )
    try:
        cli = _get_client(chave_ref, timeout_ms=12_000)
        for m in cli.models.list():
            nome_raw = getattr(m, "name", "") or ""
            nome = nome_raw.replace("models/", "").strip()
            low = nome.lower()
            if not low.startswith("gemini-"):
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

    def _prioridade(m_name: str) -> tuple[int, str]:
        l = m_name.lower()
        if l == "gemini-4-hydrogen":
            return (0, l)
        if l == "gemini-3.8-flash":
            return (1, l)
        if l == "gemini-3.5-flash-lite":
            return (2, l)
        if l.startswith("gemini-4-"):
            return (3, l)
        if "flash" in l and "lite" not in l and "exp" not in l:
            return (4, l)
        if "flash-lite" in l:
            return (5, l)
        return (6, l)

    ordenados = sorted(list(dict.fromkeys(encontrados)), key=_prioridade)
    _MODELOS_VIVOS_CACHE[chave_ref] = (agora, ordenados)
    return ordenados


def _eh_modelo_moderno_v3_v4(modelo: str) -> bool:
    low = (modelo or "").lower()
    return low.startswith("gemini-4") or low.startswith("gemini-3")


def _resolver_thinking_level(modelo: str, thinking_level: str | None, zero_thinking: bool, task_tier: str) -> str:
    """
    Resolve o `thinking_level` exato compatível com cada família de modelo:
    - gemini-4-*: aceita LOW, MEDIUM, HIGH, XHIGH (rejeita MINIMAL e thinking_budget!)
    - gemini-3.8 / 3.7 / 3.1-pro: aceita LOW, MEDIUM, HIGH (rejeita MINIMAL!)
    - gemini-3.5-flash-lite / 3.6-flash / 3.1-flash-lite: aceita MINIMAL, LOW, MEDIUM, HIGH
    - gemini-2.5-*: usa thinking_budget=0 quando rápido
    """
    low = (modelo or "").lower()
    modo = _MODO_VELOCIDADE_ATIVO

    if thinking_level:
        desejado = thinking_level.strip().upper()
    elif zero_thinking or task_tier == TIER_CAMADA_1_LITE:
        desejado = "MINIMAL" if task_tier == TIER_CAMADA_1_LITE else ("MEDIUM" if modo == MODO_IA_PROFUNDO else "LOW")
    else:
        if modo == MODO_IA_PROFUNDO:
            desejado = "MEDIUM"
        elif modo == MODO_IA_INSTANTANEO:
            desejado = "MINIMAL"
        else:
            desejado = "LOW"

    # Clamping estrito às capacidades oficiais de cada modelo para NUNCA gerar HTTP 400!
    if low.startswith("gemini-4"):
        return desejado if desejado in ("LOW", "MEDIUM", "HIGH", "XHIGH") else "LOW"
    if any(p in low for p in ("gemini-3.8", "gemini-3.7", "gemini-3.1-pro", "gemini-3-pro")):
        if desejado == "XHIGH":
            return "HIGH"
        return desejado if desejado in ("LOW", "MEDIUM", "HIGH") else "LOW"
    if low.startswith("gemini-3"):
        if desejado == "XHIGH":
            return "HIGH"
        return desejado if desejado in ("MINIMAL", "LOW", "MEDIUM", "HIGH") else "LOW"
    return desejado


def _montar_config_para_modelo(
    modelo: str,
    system_instruction: str | None = None,
    temperature: float | None = None,
    response_mime_type: str | None = None,
    zero_thinking: bool = False,
    thinking_level: str | None = None,
    max_output_tokens: int | None = None,
    config_base: types.GenerateContentConfig | None = None,
) -> types.GenerateContentConfig | None:
    """
    Constrói GenerateContentConfig específico para o modelo-alvo:
    - Usa `thinking_level` nativo no Gemini 3.x e Gemini 4 (zero erros HTTP 400!).
    - Omite `temperature` depreciado em Gemini 3.x / Gemini 4 (passa apenas em 2.x).
    - Preserva 100% do `system_instruction` estático para Implicit Context Caching.
    """
    if config_base is not None:
        return config_base

    kwargs: dict[str, Any] = {}
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    if response_mime_type:
        kwargs["response_mime_type"] = response_mime_type
    if max_output_tokens is not None:
        kwargs["max_output_tokens"] = int(max_output_tokens)

    low = (modelo or "").lower()
    if _eh_modelo_moderno_v3_v4(low):
        # Gemini 3.x / 4: thinking_level controla latência e qualidade; temperature é depreciado/ignorado
        nivel = _resolver_thinking_level(low, thinking_level, zero_thinking, TIER_CAMADA_2_FLASH)
        if hasattr(types, "ThinkingConfig"):
            tc_fields = getattr(types.ThinkingConfig, "model_fields", {})
            if "thinking_level" in tc_fields:
                tl_val: Any = nivel
                if hasattr(types, "ThinkingLevel") and hasattr(types.ThinkingLevel, nivel):
                    tl_val = getattr(types.ThinkingLevel, nivel)
                kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=tl_val)
    else:
        # Modelos legados Gemini 2.x
        if temperature is not None:
            kwargs["temperature"] = temperature
        if zero_thinking and hasattr(types, "ThinkingConfig"):
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)

    return types.GenerateContentConfig(**kwargs) if kwargs else None


def _montar_cadeia_modelos(task_tier: str, modelo_override: str | None) -> list[str]:
    """Seleciona a cadeia ótima de modelos conforme o tier e o modo de velocidade ativo."""
    modo = _MODO_VELOCIDADE_ATIVO
    if task_tier == TIER_CAMADA_1_LITE:
        cadeia = list(CADEIA_MODELOS_POR_TIER[TIER_CAMADA_1_LITE])
    elif modo == MODO_IA_INSTANTANEO:
        cadeia = ["gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.8-flash"]
    else:
        cadeia = list(CADEIA_MODELOS_POR_TIER.get(task_tier, CADEIA_MODELOS_POR_TIER[TIER_CAMADA_2_FLASH]))

    if modelo_override and modelo_override.strip():
        ov = modelo_override.strip()
        modelos_brutos = list(dict.fromkeys([ov] + cadeia))
    else:
        modelos_brutos = cadeia

    agora = time.time()
    modelos_ativos = [m for m in modelos_brutos if m and m not in _MODELOS_404_CONHECIDOS][:3]
    if not modelos_ativos:
        modelos_ativos = list(cadeia)[:3]

    modelos_saudaveis = [m for m in modelos_ativos if _MODELO_COOLDOWN_503.get(m, 0.0) <= agora]
    modelos_em_cooldown = [m for m in modelos_ativos if _MODELO_COOLDOWN_503.get(m, 0.0) > agora]
    return modelos_saudaveis + modelos_em_cooldown


def _classificar_erro_api(msg: str) -> tuple[bool, bool, bool, bool]:
    """Retorna (eh_404, eh_503_ou_timeout, eh_quota_ou_auth, eh_thinking_400)."""
    low = msg.lower()
    eh_404 = any(x in msg for x in ("404", "NOT_FOUND", "NotFound", "is not found", "no longer available", "does not exist"))
    eh_503 = any(
        x in msg
        for x in (
            "500",
            "502",
            "503",
            "504",
            "ServiceUnavailable",
            "UNAVAILABLE",
            "OVERLOADED",
            "DEADLINE_EXCEEDED",
            "timed out",
            "Timeout",
            "ReadTimeout",
            "ConnectTimeout",
        )
    )
    eh_quota = any(
        x in msg
        for x in (
            "429",
            "ResourceExhausted",
            "RESOURCE_EXHAUSTED",
            "QUOTA",
            "401",
            "403",
            "API_KEY_INVALID",
            "PERMISSION_DENIED",
        )
    )
    eh_thinking_400 = ("400" in msg or "invalid_argument" in low) and any(
        x in low for x in ("thinking", "budget", "level", "temperature")
    )
    return eh_404, eh_503, eh_quota, eh_thinking_400


def executar_chamada_ia(
    contents: Any,
    task_tier: str = TIER_CAMADA_2_FLASH,
    system_instruction: str | None = None,
    temperature: float | None = None,
    response_mime_type: str | None = None,
    zero_thinking: bool = False,
    thinking_level: str | None = None,
    timeout_ms: int = 35_000,
    max_output_tokens: int | None = None,
    api_key: str = "",
    modelo_override: str | None = None,
    config_base: types.GenerateContentConfig | None = None,
    client_fallback: genai.Client | None = None,
):
    """
    DESPACHANTE CENTRALIZADO V6 (NÃO-STREAMING):
    1. Ordem estritamente sequencial de chaves (Chave 1 -> Chave 2 -> Chave 3...) em 429/quota.
    2. Failover inteligente em 503/timeout (máx. 2 chaves antes de pular para próximo modelo saudável).
    3. `thinking_level` nativo calibrado por modelo (zero HTTP 400 em Gemini 3.8 Flash e Gemini 4 Hydrogen).
    """
    global _ULTIMO_MODELO_USADO, _ULTIMA_CHAVE_IDX, _ULTIMA_LATENCIA_S, _ULTIMO_TTFT_S

    t0 = time.perf_counter()
    chaves = obter_pool_chaves_gemini(api_key)
    clientes_sequenciais: list[tuple[int, genai.Client]] = []
    if chaves:
        for idx_k, k in enumerate(chaves, 1):
            clientes_sequenciais.append((idx_k, _get_client(k, timeout_ms=timeout_ms)))
    elif client_fallback is not None:
        clientes_sequenciais.append((1, client_fallback))
    else:
        raise ValueError("Nenhuma chave Gemini API configurada.")

    modelos_tentativa = _montar_cadeia_modelos(task_tier, modelo_override)
    contents_exec = _injetar_preferencias_em_contents(contents, task_tier)
    ultimo_erro: Exception | None = None

    for mod in modelos_tentativa:
        modelo_404 = False
        erros_503_mod = 0
        nivel_eff = _resolver_thinking_level(mod, thinking_level, zero_thinking, task_tier)
        cfg_atual = _montar_config_para_modelo(
            modelo=mod,
            system_instruction=system_instruction,
            temperature=temperature,
            response_mime_type=response_mime_type,
            zero_thinking=zero_thinking,
            thinking_level=nivel_eff,
            max_output_tokens=max_output_tokens,
            config_base=config_base,
        )

        for idx_k, cli in clientes_sequenciais:
            try:
                resp = cli.models.generate_content(model=mod, contents=contents_exec, config=cfg_atual)
                dt = time.perf_counter() - t0
                _ULTIMO_MODELO_USADO = mod
                _ULTIMA_CHAVE_IDX = idx_k
                _ULTIMA_LATENCIA_S = dt
                _ULTIMO_TTFT_S = dt
                _MODELO_COOLDOWN_503.pop(mod, None)
                return resp
            except Exception as err:
                msg = str(err)
                eh_404, eh_503, eh_quota, eh_thinking_400 = _classificar_erro_api(msg)

                # Retry defensivo sem thinking_config apenas se o endpoint rejeitar explicitamente
                if eh_thinking_400 and config_base is None and cfg_atual is not None:
                    try:
                        cfg_limpo = types.GenerateContentConfig(
                            **{
                                k: v
                                for k, v in {
                                    "system_instruction": system_instruction,
                                    "response_mime_type": response_mime_type,
                                    "max_output_tokens": max_output_tokens,
                                }.items()
                                if v is not None
                            }
                        )
                        resp = cli.models.generate_content(model=mod, contents=contents_exec, config=cfg_limpo)
                        dt = time.perf_counter() - t0
                        _ULTIMO_MODELO_USADO = mod
                        _ULTIMA_CHAVE_IDX = idx_k
                        _ULTIMA_LATENCIA_S = dt
                        _ULTIMO_TTFT_S = dt
                        _MODELO_COOLDOWN_503.pop(mod, None)
                        return resp
                    except Exception as err2:
                        err = err2
                        msg = str(err2)
                        eh_404, eh_503, eh_quota, _ = _classificar_erro_api(msg)

                ultimo_erro = err
                if eh_404:
                    _MODELOS_404_CONHECIDOS.add(mod)
                    modelo_404 = True
                    break
                if eh_503:
                    erros_503_mod += 1
                    # Evita gastar 5x timeout na mesma fila sobrecarregada: tenta no máx. 2 chaves e troca de modelo!
                    if erros_503_mod >= 2:
                        break
                    continue
                if eh_quota:
                    continue
                raise

        if modelo_404:
            continue
        if erros_503_mod > 0:
            _MODELO_COOLDOWN_503[mod] = time.time() + 120.0

    if ultimo_erro:
        raise ultimo_erro
    return None


def executar_chamada_ia_stream(
    contents: Any,
    task_tier: str = TIER_CAMADA_2_FLASH,
    system_instruction: str | None = None,
    temperature: float | None = None,
    response_mime_type: str | None = None,
    zero_thinking: bool = False,
    thinking_level: str | None = None,
    timeout_ms: int = 65_000,
    max_output_tokens: int | None = None,
    api_key: str = "",
    modelo_override: str | None = None,
) -> Iterator[str]:
    """
    DESPACHANTE STREAMING REAL V6 (`generate_content_stream`):
    - Entrega o 1º token em ~1.5–2.5s (TTFT mínimo).
    - Faz failover transparente entre chaves/modelos caso falhe ANTES do 1º chunk.
    """
    global _ULTIMO_MODELO_USADO, _ULTIMA_CHAVE_IDX, _ULTIMA_LATENCIA_S, _ULTIMO_TTFT_S

    t0 = time.perf_counter()
    chaves = obter_pool_chaves_gemini(api_key)
    if not chaves:
        raise ValueError("Nenhuma chave Gemini API configurada.")
    clientes_sequenciais = [(idx_k, _get_client(k, timeout_ms=timeout_ms)) for idx_k, k in enumerate(chaves, 1)]
    modelos_tentativa = _montar_cadeia_modelos(task_tier, modelo_override)
    contents_exec = _injetar_preferencias_em_contents(contents, task_tier)
    ultimo_erro: Exception | None = None

    for mod in modelos_tentativa:
        modelo_404 = False
        erros_503_mod = 0
        nivel_eff = _resolver_thinking_level(mod, thinking_level, zero_thinking, task_tier)
        cfg_atual = _montar_config_para_modelo(
            modelo=mod,
            system_instruction=system_instruction,
            temperature=temperature,
            response_mime_type=response_mime_type,
            zero_thinking=zero_thinking,
            thinking_level=nivel_eff,
            max_output_tokens=max_output_tokens,
        )

        for idx_k, cli in clientes_sequenciais:
            emitiu_algo = False
            try:
                stream = cli.models.generate_content_stream(model=mod, contents=contents_exec, config=cfg_atual)
                for chunk in stream:
                    txt = ""
                    try:
                        txt = chunk.text or ""
                    except Exception:
                        # Alguns chunks intermediários (thought parts ou finish metadata) não possuem .text
                        txt = ""
                    if txt:
                        if not emitiu_algo:
                            emitiu_algo = True
                            _ULTIMO_MODELO_USADO = mod
                            _ULTIMA_CHAVE_IDX = idx_k
                            _ULTIMO_TTFT_S = time.perf_counter() - t0
                            _MODELO_COOLDOWN_503.pop(mod, None)
                        yield txt
                if emitiu_algo:
                    _ULTIMA_LATENCIA_S = time.perf_counter() - t0
                    return
                # Stream terminou vazio sem erro: tenta próxima opção
                ultimo_erro = RuntimeError(f"Resposta vazia de {mod}.")
                break
            except Exception as err:
                if emitiu_algo:
                    # Já entregou parte da resposta ao usuário: encerra preservando o que foi gerado
                    _ULTIMA_LATENCIA_S = time.perf_counter() - t0
                    return
                msg = str(err)
                eh_404, eh_503, eh_quota, eh_thinking_400 = _classificar_erro_api(msg)

                if eh_thinking_400 and cfg_atual is not None:
                    try:
                        cfg_limpo = types.GenerateContentConfig(
                            **{
                                k: v
                                for k, v in {
                                    "system_instruction": system_instruction,
                                    "response_mime_type": response_mime_type,
                                    "max_output_tokens": max_output_tokens,
                                }.items()
                                if v is not None
                            }
                        )
                        stream2 = cli.models.generate_content_stream(model=mod, contents=contents_exec, config=cfg_limpo)
                        for chunk in stream2:
                            try:
                                txt = chunk.text or ""
                            except Exception:
                                txt = ""
                            if txt:
                                if not emitiu_algo:
                                    emitiu_algo = True
                                    _ULTIMO_MODELO_USADO = mod
                                    _ULTIMA_CHAVE_IDX = idx_k
                                    _ULTIMO_TTFT_S = time.perf_counter() - t0
                                    _MODELO_COOLDOWN_503.pop(mod, None)
                                yield txt
                        if emitiu_algo:
                            _ULTIMA_LATENCIA_S = time.perf_counter() - t0
                            return
                    except Exception as err2:
                        err = err2
                        msg = str(err2)
                        eh_404, eh_503, eh_quota, _ = _classificar_erro_api(msg)

                ultimo_erro = err
                if eh_404:
                    _MODELOS_404_CONHECIDOS.add(mod)
                    modelo_404 = True
                    break
                if eh_503:
                    erros_503_mod += 1
                    if erros_503_mod >= 2:
                        break
                    continue
                if eh_quota:
                    continue
                raise

        if modelo_404:
            continue
        if erros_503_mod > 0:
            _MODELO_COOLDOWN_503[mod] = time.time() + 120.0

    if ultimo_erro:
        raise ultimo_erro


def _chamar_gemini(
    client,
    modelo: str,
    contents,
    config=None,
    api_key: str = "",
    task_tier: str = TIER_CAMADA_2_FLASH,
):
    """Wrapper retrocompatível que delega integralmente ao despachante central `executar_chamada_ia`."""
    return executar_chamada_ia(
        contents=contents,
        task_tier=task_tier,
        api_key=api_key,
        modelo_override=modelo,
        config_base=config,
        client_fallback=client,
    )


def testar_conexao_ia(api_key: str = "", modelo: str = MODELO_IA_PADRAO) -> tuple[bool, str]:
    """Camada 1 (Lite): ping ultrarrápido para medir latência real e confirmar qual modelo/chave respondeu."""
    chaves = obter_pool_chaves_gemini(api_key)
    if not chaves:
        return False, "Nenhuma chave Gemini API configurada."
    t0 = time.perf_counter()
    try:
        resp = executar_chamada_ia(
            contents="Responda apenas com a palavra: OK",
            task_tier=TIER_CAMADA_1_LITE,
            system_instruction=SYSTEM_PING_DIAGNOSTICO,
            zero_thinking=True,
            thinking_level="MINIMAL",
            timeout_ms=15_000,
            api_key=api_key,
            modelo_override=modelo or None,
        )
        dt = time.perf_counter() - t0
        mod_u, k_idx = obter_info_ultima_chamada()
        txt = (resp.text or "").strip()[:40] if resp else ""
        return True, f"Respondeu '{txt}' em {dt:.1f}s usando `{mod_u}` (Chave #{k_idx} de {len(chaves)})"
    except Exception as e:
        dt = time.perf_counter() - t0
        return False, f"Falhou após {dt:.1f}s: {e}"


# ========================
# COMPILADOR SEMÂNTICO DE FLASHCARDS V6 → HTML INLINE ANKI (MODO CLARO & ESCURO)
# ========================
_LATEX_UNICODE_MAP = [
    (r"\$\s*\\le(?:q)?\s*\$", "≤"),
    (r"\$\s*\\ge(?:q)?\s*\$", "≥"),
    (r"\$\s*\\rightarrow\s*\$", "→"),
    (r"\$\s*\\leftarrow\s*\$", "←"),
    (r"\$\s*\\pm\s*\$", "±"),
    (r"\$\s*\\times\s*\$", "×"),
    (r"\$\s*\\mu\s*\$", "μ"),
    (r"\$\s*\\alpha\s*\$", "α"),
    (r"\$\s*\\beta\s*\$", "β"),
    (r"\$\s*\\Delta\s*\$", "Δ"),
    (r"\$\s*\\neq\s*\$", "≠"),
    (r"\$\s*\\approx\s*\$", "≈"),
    (r"\\le(?:q)?\b", "≤"),
    (r"\\ge(?:q)?\b", "≥"),
    (r"\\rightarrow\b", "→"),
    (r"\\pm\b", "±"),
    (r"\\times\b", "×"),
    (r"\\neq\b", "≠"),
]


def _normalizar_unicode_clinico(s: str) -> str:
    txt = str(s or "")
    for pat, rep in _LATEX_UNICODE_MAP:
        txt = re.sub(pat, rep, txt)
    return txt


def _md_inline_para_anki_html(s: str) -> str:
    """Converte **negrito**, *itálico*, `código`, !!alerta!! em HTML inline seguro para Anki."""
    txt = html.escape(_normalizar_unicode_clinico(s).strip())
    txt = re.sub(
        r"!!(.+?)!!",
        r'<span style="color:#e53935;font-weight:700;">\1</span>',
        txt,
    )
    txt = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", txt)
    txt = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", txt)
    txt = re.sub(
        r"`([^`]+?)`",
        r'<span style="background:rgba(255,193,7,0.22);padding:1px 5px;border-radius:4px;font-weight:700;">\1</span>',
        txt,
    )
    return txt


def _limpar_bloco_html_unico(s: str) -> str:
    """Compacta quebras de linha acidentais e sanitiza HTML legado (FRENTE ||| VERSO ||| TAGS)."""
    txt = _normalizar_unicode_clinico(s).strip()
    txt = re.sub(r"(?is)<\s*(script|iframe|object|embed)[^>]*>.*?<\s*/\s*\1\s*>", "", txt)
    txt = re.sub(r'(?i)\son\w+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", txt)
    return re.sub(r"\s*\r?\n\s*", " ", txt).strip()


def _parsear_bloco_semantico_v6(bloco: str, tag_padrao: str, origem: str) -> dict | None:
    """
    Compila um bloco semântico V6 (BADGE/CASO/PERGUNTA/RESPOSTA/PONTOS/MECANISMO/CONDUTA/PEGADINHA/MNEMONICO/TABELA/RODAPE/TAGS)
    em HTML inline Anki limpo, responsivo e compatível com Modos Claro e Escuro.
    """
    linhas_raw = [l.rstrip() for l in (bloco or "").splitlines()]
    chaves_validas = {
        "TIPO",
        "BADGE",
        "CASO",
        "PERGUNTA",
        "RESPOSTA",
        "PONTOS",
        "MECANISMO",
        "CONDUTA",
        "PEGADINHA",
        "MNEMONICO",
        "MNEMÔNICO",
        "TABELA",
        "RODAPE",
        "RODAPÉ",
        "TAGS",
    }

    secoes: dict[str, list[str]] = {}
    campo_atual: str | None = None

    for raw in linhas_raw:
        s = raw.strip()
        if not s or s.startswith("```") or s in ("---VERSO---", "---FRENTE---", "===CARD==="):
            continue
        m = re.match(r"^\*{0,2}([A-ZÀ-Ú_]+)\*{0,2}\s*:\s*(.*)$", s)
        if m and m.group(1).upper() in chaves_validas:
            campo = m.group(1).upper()
            if campo == "MNEMÔNICO":
                campo = "MNEMONICO"
            elif campo == "RODAPÉ":
                campo = "RODAPE"
            campo_atual = campo
            secoes.setdefault(campo_atual, [])
            val_inline = m.group(2).strip()
            if val_inline:
                secoes[campo_atual].append(val_inline)
        elif campo_atual:
            secoes[campo_atual].append(s)

    pergunta_lines = [l for l in secoes.get("PERGUNTA", []) if l.strip()]
    resposta_lines = [l for l in secoes.get("RESPOSTA", []) if l.strip()]
    if not pergunta_lines or not resposta_lines:
        return None

    badge = " ".join(secoes.get("BADGE", [])).strip().upper()[:32]
    caso = " ".join(secoes.get("CASO", [])).strip()
    resposta_titulo = " ".join(resposta_lines).strip()

    # --- COMPILAR FRENTE HTML ---
    frente_parts: list[str] = []
    if badge:
        frente_parts.append(
            f'<div style="text-align:center;margin-bottom:8px;">'
            f'<span style="display:inline-block;font-size:11px;font-weight:700;letter-spacing:0.8px;'
            f'color:#0284c7;background:rgba(2,132,199,0.14);padding:3px 10px;border-radius:999px;">'
            f'{html.escape(badge)}</span></div>'
        )
    if caso:
        frente_parts.append(
            f'<div style="text-align:left;background:rgba(128,128,128,0.10);border-left:3px solid #64748b;'
            f'border-radius:8px;padding:9px 12px;margin-bottom:10px;font-size:14.5px;line-height:1.5;">'
            f'<b>Caso:</b> {_md_inline_para_anki_html(caso)}</div>'
        )

    # Suporta 2+ perguntas empilhadas em tópicos (regra personalizada do aluno!)
    itens_perg = [re.sub(r"^[-•*▸\d.)]+\s*", "", l).strip() for l in pergunta_lines if l.strip()]
    if len(itens_perg) >= 2:
        lis_p = "".join(f'<li style="margin:3px 0;">{_md_inline_para_anki_html(p)}</li>' for p in itens_perg)
        frente_parts.append(
            f'<div style="text-align:left;font-size:16px;font-weight:600;line-height:1.5;display:inline-block;margin:0 auto;">'
            f'<ul style="margin:0;padding-left:18px;">{lis_p}</ul></div>'
        )
        frente_html = f'<div style="text-align:center;">{"".join(frente_parts)}</div>'
    else:
        frente_parts.append(
            f'<div style="text-align:center;font-size:16.5px;font-weight:600;line-height:1.48;">'
            f'{_md_inline_para_anki_html(itens_perg[0])}</div>'
        )
        frente_html = "".join(frente_parts)

    # --- COMPILAR VERSO HTML ---
    verso_parts: list[str] = []

    # 1. Bloco A: Resposta Principal Azul (Hero)
    pontos = [re.sub(r"^[-•*▸]+\s*", "", l).strip() for l in secoes.get("PONTOS", []) if l.strip()]
    pontos_html = ""
    if pontos:
        lis = "".join(f'<li style="margin:3px 0;">{_md_inline_para_anki_html(pt)}</li>' for pt in pontos)
        pontos_html = (
            f'<ul style="display:inline-block;text-align:left;margin:6px 0 0 0;padding-left:18px;'
            f'font-size:14px;line-height:1.5;">{lis}</ul>'
        )
    verso_parts.append(
        f'<div style="background:rgba(2,132,199,0.12);border-left:4px solid #0284c7;border-radius:8px;'
        f'padding:10px 13px;margin-bottom:10px;text-align:center;">'
        f'<div style="font-size:17.5px;font-weight:800;color:#0284c7;line-height:1.3;">'
        f'{_md_inline_para_anki_html(resposta_titulo)}</div>{pontos_html}</div>'
    )

    # 2. Fluxograma Causal / Mecanismo (Laranja)
    mec_raw = " ".join(secoes.get("MECANISMO", [])).strip()
    if mec_raw:
        mec_norm = _normalizar_unicode_clinico(mec_raw)
        etapas = [e.strip() for e in re.split(r"\s*(?:→|->|=>)\s*", mec_norm) if e.strip()]
        if len(etapas) >= 2:
            chips = ' <b style="color:#ea580c;">→</b> '.join(
                f'<span style="display:inline-block;background:rgba(234,88,12,0.16);padding:2px 8px;'
                f'border-radius:6px;margin:2px 0;font-weight:600;">{_md_inline_para_anki_html(e)}</span>'
                for e in etapas
            )
            corpo_mec = chips
        else:
            corpo_mec = _md_inline_para_anki_html(mec_norm)
        verso_parts.append(
            f'<div style="font-size:11px;font-weight:800;letter-spacing:0.8px;color:#ea580c;margin-bottom:4px;text-align:left;">'
            f'🔬 MECANISMO / FISIOPATOLOGIA</div>'
            f'<div style="background:rgba(234,88,12,0.10);border-left:4px solid #ea580c;border-radius:8px;'
            f'padding:8px 11px;margin-bottom:10px;text-align:center;font-size:13.5px;line-height:1.6;">{corpo_mec}</div>'
        )

    # 3. Conduta Prática / Escada Terapêutica (Verde)
    condutas = [re.sub(r"^(?:\d+[.)]|[-•*▸])\s*", "", l).strip() for l in secoes.get("CONDUTA", []) if l.strip()]
    if condutas:
        lis_c = "".join(f'<li style="margin:3px 0;">{_md_inline_para_anki_html(c)}</li>' for c in condutas)
        verso_parts.append(
            f'<div style="font-size:11px;font-weight:800;letter-spacing:0.8px;color:#16a34a;margin-bottom:4px;text-align:left;">'
            f'✅ CONDUTA PRÁTICA</div>'
            f'<div style="background:rgba(22,163,74,0.11);border-left:4px solid #16a34a;border-radius:8px;'
            f'padding:8px 11px;margin-bottom:10px;text-align:left;font-size:13.5px;line-height:1.5;">'
            f'<ol style="margin:0;padding-left:18px;">{lis_c}</ol></div>'
        )

    # 4. Pegadinha Clássica de Prova (Vermelho)
    pegadinhas = [re.sub(r"^[-•*▸]+\s*", "", l).strip() for l in secoes.get("PEGADINHA", []) if l.strip()]
    if pegadinhas:
        corpo_peg = "<br>".join(f"▸ {_md_inline_para_anki_html(p)}" for p in pegadinhas)
        verso_parts.append(
            f'<div style="font-size:11px;font-weight:800;letter-spacing:0.8px;color:#dc2626;margin-bottom:4px;text-align:left;">'
            f'🚨 PEGADINHA DE PROVA</div>'
            f'<div style="background:rgba(220,38,38,0.10);border-left:4px solid #dc2626;border-radius:8px;'
            f'padding:8px 11px;margin-bottom:10px;text-align:left;font-size:13.5px;line-height:1.5;">{corpo_peg}</div>'
        )

    # 5. Mnemônico (Roxo — opcional)
    mnem = " ".join(secoes.get("MNEMONICO", [])).strip()
    if mnem:
        verso_parts.append(
            f'<div style="background:rgba(124,58,237,0.11);border-left:4px solid #7c3aed;border-radius:8px;'
            f'padding:7px 11px;margin-bottom:10px;text-align:left;font-size:13.5px;line-height:1.45;">'
            f'<b style="color:#7c3aed;">🧠 Mnemônico:</b> {_md_inline_para_anki_html(mnem)}</div>'
        )

    # 6. Tabela Comparativa Enxuta (Teal — somente quando gerada!)
    tab_lines = [l.strip() for l in secoes.get("TABELA", []) if "|" in l]
    if len(tab_lines) >= 2:
        header_raw = re.sub(r"^[-•*]+\s*", "", tab_lines[0]).strip("| ")
        cols = [c.strip() for c in header_raw.split("|") if c.strip()]
        linhas_tab: list[tuple[bool, list[str]]] = []
        for raw_row in tab_lines[1:]:
            if re.match(r"^\|?[\s\-:|]+\|?$", raw_row):
                continue
            r_clean = re.sub(r"^[-•▸]+\s*", "", raw_row).strip("| ")
            destaque = False
            if r_clean.startswith("*"):
                destaque = True
                r_clean = r_clean.lstrip("*").strip()
            cels = [c.strip() for c in r_clean.split("|")]
            if any(cels):
                while len(cels) < len(cols):
                    cels.append("")
                linhas_tab.append((destaque, cels[: len(cols)]))

        if cols and linhas_tab:
            ths = "".join(
                f'<th style="padding:5px 7px;border:1px solid rgba(128,128,128,0.28);"><b>{_md_inline_para_anki_html(c)}</b></th>'
                for c in cols
            )
            trs_html = []
            for is_hi, cels in linhas_tab:
                row_bg = ' style="background:rgba(255,193,7,0.18);"' if is_hi else ""
                tds = []
                for idx_c, cel in enumerate(cels):
                    prefix = "👉 " if (is_hi and idx_c == 0 and "👉" not in cel) else ""
                    txt_c = _md_inline_para_anki_html(cel)
                    if idx_c == 0 or is_hi:
                        txt_c = f"<b>{prefix}{txt_c}</b>"
                    tds.append(f'<td style="padding:5px 7px;border:1px solid rgba(128,128,128,0.28);">{txt_c}</td>')
                trs_html.append(f"<tr{row_bg}>{''.join(tds)}</tr>")

            verso_parts.append(
                f'<div style="font-size:11px;font-weight:800;letter-spacing:0.8px;color:#0d9488;margin-bottom:4px;text-align:left;">'
                f'🗺️ QUADRO COMPARATIVO</div>'
                f'<table style="width:100%;border-collapse:collapse;font-size:12.5px;margin-bottom:10px;text-align:left;">'
                f'<tr style="background:rgba(13,148,136,0.17);">{ths}</tr>{"".join(trs_html)}</table>'
            )

    # 7. Rodapé discreto
    rodape = " ".join(secoes.get("RODAPE", [])).strip()
    if rodape:
        verso_parts.append(
            f'<div style="margin-top:8px;font-size:11px;opacity:0.65;text-align:center;">'
            f'{_md_inline_para_anki_html(rodape)}</div>'
        )

    tags_raw = " ".join(secoes.get("TAGS", [])).strip() or tag_padrao
    tags = [
        t.strip("#").strip()
        for t in re.split(r"[\s,]+", tags_raw)
        if t.strip() and "<" not in t and ">" not in t
    ] or [tag_padrao]

    return {
        "frente": frente_html,
        "verso": "".join(verso_parts),
        "tags": tags,
        "origem": origem,
    }


def _parsear_card_unico_v5(texto: str, tag_padrao: str, origem: str) -> dict | None:
    """Parser híbrido blindado: aceita formato Semântico V6 (preferencial) OU formato legado `FRENTE ||| VERSO ||| TAGS`."""
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
    bruto = re.sub(r"\s*```$", "", bruto)

    # Tenta primeiro o compilador semântico V6
    if "PERGUNTA:" in bruto.upper() and "RESPOSTA:" in bruto.upper():
        card_v6 = _parsear_bloco_semantico_v6(bruto, tag_padrao, origem)
        if card_v6:
            return card_v6

    # Fallback retrocompatível para FRENTE ||| VERSO ||| TAGS
    if "|||" not in bruto:
        return None
    bruto = bruto.replace("===CARD===", "").strip()
    partes = bruto.split("|||")
    if len(partes) < 2:
        return None
    frente = _limpar_bloco_html_unico(partes[0])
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
    """Extrai múltiplos cards (formato Semântico V6 separado por `===CARD===` ou legado `|||`)."""
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
    bruto = re.sub(r"\s*```$", "", bruto)

    if "===CARD===" in bruto:
        blocos = [b.strip() for b in bruto.split("===CARD===") if b.strip()]
        cards = []
        for b in blocos:
            c = _parsear_card_unico_v5(b, tag_padrao, origem)
            if c:
                cards.append(c)
        if cards:
            return cards

    # Tenta dividir por múltiplos blocos iniciados por BADGE: / PERGUNTA: se o modelo esqueceu ===CARD===
    if bruto.upper().count("RESPOSTA:") > 1:
        blocos = re.split(r"(?im)(?=^\*{0,2}(?:BADGE|TIPO)\*{0,2}\s*:)", bruto)
        cards = []
        for b in blocos:
            if b.strip():
                c = _parsear_card_unico_v5(b, tag_padrao, origem)
                if c:
                    cards.append(c)
        if cards:
            return cards

    cards = []
    for linha in bruto.splitlines():
        linha = linha.strip()
        if "|||" not in linha:
            continue
        c = _parsear_card_unico_v5(linha, tag_padrao, origem)
        if c:
            cards.append(c)

    if not cards:
        c = _parsear_card_unico_v5(bruto, tag_padrao, origem)
        if c:
            cards.append(c)
    return cards


# ========================
# CAMADA 2: GERAÇÃO EM LOTE COM STREAMING AO VIVO, REFINAMENTO, RECICLAGEM PARALELA E RAIO-X
# ========================
def _montar_contents_anexos(prompt: str, anexos: list[tuple[str, bytes]] | None) -> list[Any]:
    contents: list[Any] = [prompt]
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
    return contents


def gerar_flashcards_stream_ia(
    api_key: str,
    conteudo: str,
    area: str,
    subtema: str = "",
    quantidade: int = 5,
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "Estratégico Completo (Resposta + Pegadinha + Tabela Comparativa Macro)",
    cards_existentes: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = "",
) -> Iterator[tuple[list[dict], bool]]:
    """
    MOTOR V6 ULTRA-RÁPIDO (1 ÚNICA CHAMADA EM STREAMING!):
    Gera todos os `quantidade` flashcards de uma vez com coerência pedagógica total (zero duplicatas),
    compilando e entregando cada card ao vivo assim que o bloco `===CARD===` termina!
    Yields: `(lista_cards_prontos_ate_agora, finalizado)`.
    """
    qtd = max(1, min(15, int(quantidade)))
    bloco_evitar = [
        f"- {texto_plano_card(c.get('frente', ''))[:130]}"
        for c in (cards_existentes or [])[:12]
    ]
    contexto_duplicatas = (
        "\nNÃO REPITA NENHUMA DAS PERGUNTAS JÁ EXISTENTES NO ANKI DO ALUNO (crie ângulos complementares):\n"
        + "\n".join(bloco_evitar)
        + "\n"
        if bloco_evitar
        else ""
    )

    instrucao_prof = (
        "Modo Completo Dinâmico: RESPOSTA + PONTOS + escolha criativa dos blocos que mais agregam memória (MECANISMO, CONDUTA, PEGADINHA, MNEMONICO ou TABELA somente se houver classificação/diferencial real) + RODAPE."
        if "Completo" in profundidade
        else "Modo Enxuto Alta Velocidade: RESPOSTA + 2–3 PONTOS telegráficos + 1 PEGADINHA curta + RODAPE (ultra-conciso, sem tabela desnecessária)."
    )

    prompt = f"""Crie EXATAMENTE {qtd} flashcards médicos de altíssimo rendimento no **Formato Semântico V6**, cobrindo ângulos complementares e sem repetição entre os cards.
ESPECIALIDADE / SUBTEMA: {area} / {subtema or 'Identificar pelo conteúdo'}
FOCO DA FRENTE: {foco_frente}
PROFUNDIDADE: {instrucao_prof}
{contexto_duplicatas}
REGRAS DE ENTREGA:
- Inicie CADA card com a linha `===CARD===` e use exclusivamente os campos semânticos V6 (BADGE, CASO opcional, PERGUNTA, RESPOSTA, PONTOS, MECANISMO/CONDUTA/PEGADINHA/MNEMONICO/TABELA opcionais, RODAPE, TAGS).
- Zero texto introdutório antes do 1º `===CARD===` e zero texto final após o último card.

MATERIAL-BASE DO ALUNO:
{conteudo[:22000]}"""

    contents = _montar_contents_anexos(prompt, anexos)
    tag_pad = area.replace(" ", "_")
    buffer = ""
    ultimo_count = 0

    for chunk in executar_chamada_ia_stream(
        contents=contents,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V6,
        zero_thinking=True,
        timeout_ms=70_000,
        api_key=api_key,
        modelo_override=modelo or None,
    ):
        buffer += chunk
        # Compila cards completos assim que o separador do próximo card chega
        partes = buffer.split("===CARD===")
        # Todas as partes exceto a última já estão fechadas e completas!
        if len(partes) > 2:
            completos_txt = "===CARD===".join(partes[:-1])
            prontos = _parsear_cards_v5(completos_txt, tag_pad, "IA V6 Estratégico")
            if len(prontos) > ultimo_count:
                ultimo_count = len(prontos)
                yield prontos, False

    finais = _parsear_cards_v5(buffer, tag_pad, "IA V6 Estratégico")
    yield finais, True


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
    modelo: str = "",
) -> dict | None:
    """Wrapper retrocompatível para gerar 1 card único no Formato Semântico V6."""
    evitar = list(cards_existentes or []) + list(cards_ja_gerados_lote or [])
    finais: list[dict] = []
    for cards_parciais, _ in gerar_flashcards_stream_ia(
        api_key=api_key,
        conteudo=conteudo,
        area=area,
        subtema=subtema,
        quantidade=1,
        foco_frente=foco_frente,
        profundidade=profundidade,
        cards_existentes=evitar,
        anexos=anexos,
        modelo=modelo,
    ):
        finais = cards_parciais
    return finais[0] if finais else None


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
    modelo: str = "",
) -> list[dict]:
    """Gera `quantidade` flashcards V6 em UMA ÚNICA chamada ultra-rápida (4–5x mais veloz que o loop 1-a-1)."""
    finais: list[dict] = []
    for cards_parciais, _ in gerar_flashcards_stream_ia(
        api_key=api_key,
        conteudo=conteudo,
        area=area,
        subtema=subtema,
        quantidade=quantidade,
        foco_frente=foco_frente,
        profundidade=profundidade,
        cards_existentes=cards_existentes,
        anexos=anexos,
        modelo=modelo,
    ):
        finais = cards_parciais
    return finais


SYSTEM_REFINAMENTO_CIRURGICO_CARD = """
Você é um editor cirúrgico de flashcards médicos HTML para Anki.

REGRA ABSOLUTA E INEGOCIÁVEL — EDIÇÃO CIRÚRGICA ESTRITA:
1. Altere EXCLUSIVAMENTE o ponto específico que o aluno pediu na instrução.
2. MANTENHA TODO O RESTO DO CARD 100% IDÊNTICO ao original (mesmas palavras, mesmos valores, mesmas doses, mesmas referências `Ref:`, mesmos blocos HTML, mesmos estilos `style="..."` e mesmas cores `rgba(...)`).
3. No máximo, faça ajustes mínimos de gramática, pontuação ou coesão estritamente necessários para a alteração pedida encaixar naturalmente na frase.
4. Se o aluno pedir alteração apenas na Frente, devolva o Verso EXATAMENTE igual caractere por caractere (e vice-versa).
5. NUNCA reescreva, resuma, reformule ou "melhore" trechos que o aluno não pediu para mexer. NUNCA troque o layout de um bloco que não foi mencionado.
6. Regras técnicas: ZERO Cloze (`{{c1::...}}`), ZERO LaTeX (`$...$`, `\\le`, `\\ge` — use Unicode `≤`, `≥`, `→`), ZERO `<script>`/`<iframe>`. Use apenas HTML inline compatível com Modo Claro e Escuro (`rgba(...)`).

FORMATO OBRIGATÓRIO DE SAÍDA (sem cercas ```html e sem texto extra):
===FRENTE===
<HTML exato da frente com apenas a alteração pedida>
===VERSO===
<HTML exato do verso com apenas a alteração pedida>
""".strip()


def refinar_card_individual_ia(
    api_key: str,
    frente: str,
    verso: str,
    instrucao: str,
    modelo: str = "",
) -> tuple[str, str]:
    """
    Edição cirúrgica estrita: altera APENAS o ponto solicitado pelo aluno,
    preservando 100% do restante do HTML e texto originais (no máximo ajustando gramática/coesão local).
    """
    prompt = f"""INSTRUÇÃO CIRÚRGICA DO ALUNO (ALTERE APENAS ISTO):
{instrucao}

FRENTE ATUAL (PRESERVE TUDO QUE NÃO FOR AFETADO PELA INSTRUÇÃO):
{frente}

VERSO ATUAL (PRESERVE TUDO QUE NÃO FOR AFETADO PELA INSTRUÇÃO):
{verso}"""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=SYSTEM_REFINAMENTO_CIRURGICO_CARD,
        zero_thinking=True,
        timeout_ms=30_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    bruto = (resp.text or "").strip() if resp else ""
    bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
    bruto = re.sub(r"\s*```$", "", bruto)

    if "===FRENTE===" in bruto and "===VERSO===" in bruto:
        _, resto = bruto.split("===FRENTE===", 1)
        f_raw, v_raw = resto.split("===VERSO===", 1)
        nf = _limpar_bloco_html_unico(f_raw)
        nv = _limpar_bloco_html_unico(v_raw)
        if nf and nv:
            return nf, nv

    if "|||" in bruto:
        card = _parsear_card_unico_v5(bruto, "Refinado", "IA Refinado")
        if card:
            return card["frente"], card["verso"]

    return frente, verso


def otimizar_card_unico_ia(
    api_key: str,
    card_original: dict,
    modo: str = "Automático (Enriquecer rasos / Compactar longos)",
    foco_extra: str = "",
    modelo: str = "",
) -> dict | None:
    """Recicla/otimiza 1 card no Formato Semântico V6 (ultra-rápido, fiel a doses e `Ref:` originais)."""
    frente_plana = texto_plano_card(card_original.get("frente", ""))
    verso_plano = texto_plano_card(card_original.get("verso", ""))
    tem_tabela_orig = "<table" in (card_original.get("verso", "") or "").lower()

    if "Cloze" in modo:
        instrucao_modo = "MODO CONVERSÃO CLOZE → BÁSICO V6: Converta o Cloze em pergunta clínica ativa na Frente e Verso V6 limpo."
    elif "Compactar" in modo:
        instrucao_modo = "MODO COMPACTAÇÃO ESTRATÉGICA: Elimine textão preservando 100% da precisão clínica em RESPOSTA + PONTOS curtos + 1 bloco complementar objetivo (TABELA só se já houver classificação/comparação)."
    elif "Enriquecer" in modo and "Compactar" not in modo:
        instrucao_modo = "MODO ENRIQUECIMENTO ESTRATÉGICO: Enriqueça o verso raso com RESPOSTA + PONTOS + MECANISMO/CONDUTA ou PEGADINHA de banca (TABELA apenas para classificação/diferencial)."
    else:
        instrucao_modo = "MODO AUTOMÁTICO DINÂMICO: Deixe o card limpo, memorável e sob medida com RESPOSTA + PONTOS + o melhor bloco complementar (MECANISMO, CONDUTA, PEGADINHA ou TABELA apenas se houver comparação real)."

    deck_orig = str(card_original.get("deck") or card_original.get("origem") or "").strip()
    tags_orig = ", ".join(card_original.get("tags") or []) if isinstance(card_original.get("tags"), list) else ""
    nota_tabela = (
        "\n⚠️ O card original JÁ POSSUI tabela comparativa: preserve os cenários irmãos no campo `TABELA:`.\n"
        if tem_tabela_orig
        else ""
    )

    prompt = f"""{instrucao_modo}{nota_tabela}
{f'INSTRUÇÃO EXTRA DO ALUNO: {foco_extra}' if foco_extra.strip() else ''}
{f'BARALHO / ÁREA DO CARD: {deck_orig}' if deck_orig else ''}
{f'TAGS DO CARD: {tags_orig}' if tags_orig else ''}

REGRAS CRÍTICAS DESTA RECICLAGEM:
1. Preserve 100% dos critérios numéricos, doses, fármacos, classificações e referências citadas (`Ref:`, diretriz, manual) do card original.
2. NÃO invente referências falsas, NÃO use LaTeX e NÃO generalize a resposta.
3. NÃO force tabela comparativa em conceitos simples isolados.

CARD ORIGINAL A OTIMIZAR:
- FRENTE ({len(frente_plana)} chars): {frente_plana[:1000]}
- VERSO COMPLETO ({len(verso_plano)} chars): {verso_plano[:3500]}

Retorne EXATAMENTE 1 card iniciando com `===CARD===` no Formato Semântico V6."""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V6,
        zero_thinking=True,
        timeout_ms=30_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    gc = _parsear_card_unico_v5(resp.text if resp else "", "Otimizado_V6", "Otimizador V6 IA")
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


def otimizar_cards_paralelo_ia(
    api_key: str,
    cards_candidatos: list[dict],
    modo: str = "Automático (Enriquecer rasos / Compactar longos)",
    foco_extra: str = "",
    modelo: str = "",
    max_workers: int = 4,
) -> Iterator[tuple[int, dict | None]]:
    """
    Otimiza até 8 cards EM PARALELO (4x mais rápido!) entregando cada card pronto em tempo real.
    Yields: `(indice_original, card_otimizado_ou_None)`.
    """
    alvo = list(cards_candidatos[:8])
    if not alvo:
        return

    def _job(idx_c: int, orig: dict) -> tuple[int, dict | None]:
        try:
            res = otimizar_card_unico_ia(
                api_key=api_key,
                card_original=orig,
                modo=modo,
                foco_extra=foco_extra,
                modelo=modelo,
            )
            return idx_c, res
        except Exception:
            return idx_c, None

    workers = max(1, min(int(max_workers), len(alvo)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_job, i, c) for i, c in enumerate(alvo)]
        for fut in concurrent.futures.as_completed(futs):
            yield fut.result()


def otimizar_ou_enriquecer_cards_ia(
    api_key: str,
    cards_candidatos: list[dict],
    modo: str = "Automático (Enriquecer rasos / Compactar longos)",
    foco_extra: str = "",
    modelo: str = "",
) -> list[dict]:
    """Otimiza/enriquece TODOS os cards candidatos em paralelo preservando a ordem original."""
    resultados: dict[int, dict] = {}
    for idx_c, gc in otimizar_cards_paralelo_ia(
        api_key=api_key,
        cards_candidatos=cards_candidatos,
        modo=modo,
        foco_extra=foco_extra,
        modelo=modelo,
    ):
        if gc:
            resultados[idx_c] = gc
    return [resultados[i] for i in sorted(resultados.keys())]


def enriquecer_cards_existentes_ia(
    api_key: str,
    cards_candidatos: list[dict],
    foco_extra: str = "",
    modelo: str = "",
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
    modelo: str = "",
) -> tuple[str, list[dict]]:
    """Raio-X estruturado de lacunas + 5 cards V6 em chamada única rápida."""
    resumo_cards = "\n".join(
        f"- {texto_plano_card(c.get('frente', ''))[:140]} => {texto_plano_card(c.get('verso', ''))[:100]}"
        for c in cards_tema[:35]
    ) or "(Nenhum card encontrado sobre esse tema no acervo atual.)"

    prompt = f"""Tema analisado: {tema} | Banca alvo: {banca}
Cards que o aluno JÁ POSSUI sobre este tema ({len(cards_tema)}):
{resumo_cards}

Entregue DUAS partes separadas EXATAMENTE pela linha `===CARDS_V6===`:

PARTE 1 (Markdown objetivo e cirúrgico, sem LaTeX):
- **✅ Cobertura Atual**: O que o baralho já domina bem.
- **🚨 Lacunas Críticas de Prova ({banca})**: Condutas, classificações, escores, diferenciais ou atualizações que FALTAM.
- **🗺️ Mapa Mental do Tema**: Esqueleto em 4–6 tópicos de tudo que cai sobre {tema}.

===CARDS_V6===

PARTE 2 (EXATAMENTE 5 flashcards no **Formato Semântico V6** cobrindo APENAS as lacunas críticas acima, cada um iniciado por `===CARD===`):"""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V6,
        zero_thinking=True,
        timeout_ms=55_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    texto = (resp.text or "").strip() if resp else ""
    if "===CARDS_V6===" in texto:
        analise, bloco_cards = texto.split("===CARDS_V6===", 1)
    elif "===CARDS_V5===" in texto:
        analise, bloco_cards = texto.split("===CARDS_V5===", 1)
    else:
        analise, bloco_cards = texto, texto

    novos_cards = _parsear_cards_v5(bloco_cards, f"{tema.replace(' ', '_')} Lacuna_IA", f"Lacuna IA ({tema})")
    return analise.strip(), novos_cards


def gerar_questao_clinica_ia(
    api_key: str,
    cards_base: list[dict],
    banca: str = "USP / ENARE",
    modelo: str = "",
) -> dict:
    """Elabora questão clínica inédita JSON com vinheta autêntica e 5 alternativas."""
    amostra = "\n".join(
        f"- Frente: {texto_plano_card(c.get('frente', ''))[:200]} | Verso: {texto_plano_card(c.get('verso', ''))[:200]}"
        for c in cards_base[:5]
    )
    prompt = f"""Banca foco: {banca}
CONCEITOS DO BARALHO DO ALUNO:
{amostra}

Crie UMA questão inédita seguindo estritamente o schema JSON das instruções do sistema."""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=SYSTEM_QUESTAO_CLINICA_RESIDENCIA,
        response_mime_type="application/json",
        zero_thinking=True,
        timeout_ms=35_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    try:
        raw = (resp.text or "{}").strip() if resp else "{}"
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
        return json.loads(raw)
    except Exception:
        return {}


# ========================
# CAMADA 3: PRECEPTOR CLÍNICO PROFUNDO (COM STREAMING REAL AO VIVO!)
# ========================
def explicar_card_stream_ia(
    api_key: str,
    frente: str,
    verso: str,
    modelo: str = "",
) -> Iterator[str]:
    """Streaming ao vivo de explicação didática de flashcard (~1.5s TTFT)."""
    frente_limpa = texto_plano_card(frente)
    verso_limpo = texto_plano_card(verso)
    prompt = f"""MODO: Explicação de Flashcard.
Analise o flashcard abaixo de forma clara, didática e objetiva entregando: (1) 🎯 Raciocínio Clínico & Fisiopatologia, (2) 🚨 Pegadinha Clássica de Banca e (3) 💡 Conduta Prática / Dica de Memorização (use tabela comparativa curta APENAS se o tema envolver classificação ou diagnóstico diferencial).

FRENTE: {frente_limpa}
VERSO: {verso_limpo}"""

    yield from executar_chamada_ia_stream(
        contents=prompt,
        task_tier=TIER_CAMADA_3_PRO,
        system_instruction=SYSTEM_PRECEPTOR_CLINICO_PROFUNDO,
        timeout_ms=45_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )


def explicar_card_ia(
    api_key: str,
    frente: str,
    verso: str,
    modelo: str = "",
) -> str:
    """Wrapper síncrono retrocompatível para explicação de flashcard."""
    return "".join(explicar_card_stream_ia(api_key, frente, verso, modelo=modelo)).strip()


def chat_preceptor_stream_ia(
    api_key: str,
    pergunta: str,
    cards_relacionados: list[dict],
    historico: list[dict],
    modelo: str = "",
) -> Iterator[str]:
    """Streaming ao vivo do Chat Preceptor RAG sobre o acervo Anki."""
    contexto_cards = "\n".join(
        f"[Card {i+1}] Frente: {texto_plano_card(c.get('frente', ''))[:200]} | Verso: {texto_plano_card(c.get('verso', ''))[:220]}"
        for i, c in enumerate(cards_relacionados[:15])
    ) or "(Nenhum card diretamente relacionado encontrado no acervo.)"

    janela_6 = (historico or [])[-6:]
    hist_txt = "\n".join(
        f"{'Aluno' if m.get('role') == 'user' else 'Preceptor'}: {str(m.get('content', ''))[:500]}"
        for m in janela_6
    )

    prompt = f"""MODO: Tutor Interativo (RAG sobre Baralho Anki).

CARDS DO ACERVO RELACIONADOS:
{contexto_cards}

HISTÓRICO RECENTE (ÚLTIMAS 6 MENSAGENS):
{hist_txt or '(Início da conversa)'}

PERGUNTA ATUAL DO ALUNO:
{pergunta}"""

    yield from executar_chamada_ia_stream(
        contents=prompt,
        task_tier=TIER_CAMADA_3_PRO,
        system_instruction=SYSTEM_PRECEPTOR_CLINICO_PROFUNDO,
        timeout_ms=55_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )


def chat_preceptor_acervo_ia(
    api_key: str,
    pergunta: str,
    cards_relacionados: list[dict],
    historico: list[dict],
    modelo: str = "",
) -> str:
    """Wrapper síncrono retrocompatível para Chat Preceptor RAG."""
    return "".join(
        chat_preceptor_stream_ia(api_key, pergunta, cards_relacionados, historico, modelo=modelo)
    ).strip()
