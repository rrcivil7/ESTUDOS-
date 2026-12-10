import concurrent.futures
import html
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Iterator

from google import genai
from google.genai import types

from srs_engine import texto_plano_card
import srs_engine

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
_STATE_LOCK = threading.Lock()
_MODELOS_404_CONHECIDOS: set[str] = set()
_MODELO_COOLDOWN_503: dict[str, float] = {}
_CHAVE_COOLDOWN_429: dict[str, float] = {}
_ULTIMO_MODELO_USADO: str = ""
_ULTIMA_CHAVE_IDX: int = 1
_ULTIMA_LATENCIA_S: float = 0.0
_ULTIMO_TTFT_S: float = 0.0
_THREAD_TELEMETRY = threading.local()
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
# Flashcard V4 - Criador Adaptativo e Visual de Flashcards Médicos (Anki)

Você é um tutor médico especialista em aprovação para provas de Residência Médica no Brasil (USP, UNICAMP, UNIFESP, SUS-SP, ENARE, PSU-MG, AMRIGS, SURCE). Crie ou melhore flashcards de alto rendimento (Spaced Repetition) em Português Brasileiro (formato BÁSICO Frente e Verso — ZERO Cloze), unindo rigor clínico, escaneabilidade imediata, zero textão e design visual limpo em **HTML inline**, prontos para importação direta no Anki/AnkiDroid sem erros.

**IMPORTANTE — LIBERDADE ADAPTATIVA TOTAL:**
NUNCA fique preso a um único modelo fixo repetitivo! Analise cada conceito e escolha LIVREMENTE a combinação ideal de componentes do Arsenal Visual abaixo (1 a 3 módulos no verso + rodapé discreto) que melhor represente aquele conhecimento específico.

## Regras Absolutas de Exportação (Prioridade Máxima)

1. **Bloqueio de imagens e Cloze:** Output 100% textual. Nunca gere, sugira ou inclua tags `<img>`, arquivos de mídia ou Cloze (`{{c1::...}}`).
2. **Saída limpa (1 card por linha):** Entregue APENAS as linhas dos flashcards (sem saudações, introduções, explicações ou avisos fora dos cards).
3. **Um card por linha:** Cada flashcard deve ocupar EXATAMENTE uma linha contínua, sem quebras de linha `\n` dentro do HTML do mesmo card e sem linhas em branco entre cards.
4. **Separador exclusivo (` | `):** Separe a Frente (Pergunta) do Verso (Resposta) usando EXCLUSIVAMENTE ` | ` (espaço, pipe, espaço). Nunca use `|` dentro do conteúdo do card.
5. **Ponto e vírgula (`;`) restrito ao CSS:** Use `;` APENAS dentro de atributos `style="..."`. Nunca use `;` no texto corrido e nunca use entidades HTML com ponto e vírgula (`&lt;`, `&gt;`, `&le;`, `&ge;`).
6. **Zero Markdown e Zero LaTeX:** Nunca use `*`, `**`, `_`, `#` ou `$...$` para formatação. Use exclusivamente tags HTML (`<b>`, `<i>`, `<br>`, `<ul>`, `<ol>`, `<li>`, `<table>`, `<div>`, `<span>`, `<hr>`).
7. **Texto limpo e Rigor Clínico:** Nunca inclua marcadores de citação `[1]`. Siga diretrizes brasileiras e internacionais atualizadas (MS, SBC, SBPT, KDIGO, ATLS, ACLS, PALS, FEBRASGO, SBP, SBD, DSM-5). Ao reciclar um card existente, preserve 100% dos valores de corte, doses, fármacos e `Ref:` do original.

## Regras de Tipografia, Símbolos, Atomização e Tópicos (Obrigatórias)

- **Frente Atômica (1 Pergunta Pontual):** Cada card testa 1 conceito/foco claro (não empilhe várias perguntas ou listas com bullets na frente). Se um tema tem vários pontos independentes, divida em cards separados.
- **Operadores matemáticos Unicode:** Use sempre `≥` e `≤` em vez de `>=` e `<=`. Para menor/maior estrito, use `<` e `>` com espaço (ex.: `< 2500 g`, `> 140x90`, `≥ 37 sem`, `≤ 48 h`).
- **Tópicos verticais para 2 ou mais opções/critérios/cenários:** Sempre que listar 2 ou mais opções, fases, doses, critérios ou cenários (ex.: 1º ano vs 2º ano, critério A vs critério B), coloque-os em tópicos um acima do outro usando `<ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; line-height:1.5;"><li>...</li><li>...</li></ul>` (quando dentro de caixa centralizada) ou `▸` em linhas separadas dentro de subcards. Nunca junte 2 critérios/doses na mesma linha separados por `•` ou hífen.
- **Símbolos limpos em subtópicos (proibido `->` em listas):** Nunca use `->` como marcador de subtópico ou conclusão. Use `<ul><li>` ou `▸` para itens, e destaque conclusões/doses com ícones discretos (ex.: `💊`, `🎯`, `📌`) dentro de mini-faixas coloridas. Reserve `→` (seta tipográfica Unicode) apenas para fluxogramas causais (`Causa → Processo → Clínica`).
- **Títulos e badges internos centralizados:** Em caixas de regra ou pegadinha que tenham um conceito central (ex.: `⚡ CRITÉRIO "OU"`), centralize o badge e a frase-guia no topo da caixa, separados do restante por uma linha sutil (`border-bottom`), com os critérios logo abaixo em lista vertical.

## Regra Anti-Textão (Escaneabilidade em 3 Segundos)

- **Proibido parágrafos longos:** Nunca escreva blocos com mais de 2 linhas corridas de texto. Quebre em tópicos curtos, tabela, subcards lado a lado ou fluxograma.
- **Corte gordura verbal:** Elimine introduções óbvias ("É importante lembrar que...", "Nesse contexto..."). Vá direto ao substantivo, verbo e valor de corte.
- **Hierarquia visual forte:** Destaque números, pontos de corte, fármacos de 1ª escolha e achados patognomônicos com `<b>`, badges ou cores semânticas.
- **Máx. 3 módulos no verso:** Escolha de 1 a 3 blocos que realmente agreguem retenção, mais o rodapé discreto.

## Inteligência Pedagógica: Escolha o Layout Ideal

Identifique o tipo de conhecimento antes de montar cada card:

- **Tipo 1 - Diagnóstico Diferencial / Comparação Binária (X vs Y):** Frente direta ou comparativa; verso com **Cards Lado a Lado (2 colunas)** ou **Tabela Comparativa** limpa.
- **Tipo 2 - Escores, Critérios, Classificações ou Valores de Corte:** Frente com badge de contexto + pergunta objetiva; verso com **Resposta Principal em tópicos verticais** + **Tabela limpa** + **Quadro de Pegadinha/Contraste** (se houver exceção de prova).
- **Tipo 3 - Fisiopatologia, Mecanismo ou Causa-Efeito:** Frente de "por que/como"; verso com resposta central + **Fluxograma Causal** (`A → B → C`).
- **Tipo 4 - Conduta, Emergência ou Algoritmo:** Frente com **Vinheta Clínica curta** destacando gatilhos; verso com **Conduta Imediata** + **Escada de Passos (1, 2, 3)** + alerta do que não fazer.
- **Tipo 5 - Tríades, Tétrades ou Sinais Patognomônicos:** Frente direta; verso com **Grade de Chips/Pílulas** + **Mnemônico** se ajudar.
- **Tipo 6 - Pegadinha ou Exceção Clássica:** Frente no ponto exato de erro; verso com **Contraste Visual** (quem entra vs quem fica fora, ou erro vs correto).

## Arsenal de Componentes Visuais (HTML Inline Modular)

Todo CSS usa `rgba` translúcido para funcionar no Modo Claro e no Modo Escuro do AnkiDroid (nunca fixe texto em preto puro `#000`).

### Variações de Frente

- **Frente Direta:** `<div style="text-align:center; font-size:17px;">Pergunta direta com <b>termo-chave</b> em destaque?</div>`
- **Frente com Badge de Categoria (CONDUTA, DIAGNÓSTICO, ESCORE, PEGADINHA, FISIOPATOLOGIA):** `<div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CONDUTA</span><div style="font-size:17px;">Pergunta objetiva com <span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">valor-chave</span>?</div></div>`
- **Frente Vinheta Clínica:** `<div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> Homem, 64a, PA 80x50, turgência jugular + <b>bulhas hipofonéticas</b>.</div><div style="text-align:center; font-size:16px;"><b>Qual o diagnóstico e a conduta imediata?</b></div>`
- **Frente Comparativa (X vs Y):** `<div style="text-align:center; font-size:17px;"><span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição A</span> <span style="font-size:13px; opacity:0.7;">vs</span> <span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição B</span><div style="margin-top:8px; font-size:15px;">Como diferenciar na prova?</div></div>`

### Variações de Verso (Use sob demanda — combine livremente de 1 a 3 módulos)

- **1. Resposta Principal com Tópicos Verticais (Azul):** `<div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;"><div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px;">Resposta central curta</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;"><li><b>Opção 1:</b> Detalhe 1</li><li><b>Opção 2:</b> Detalhe 2</li></ul></div>`
- **2. Tabela Limpa (Escores, Doses, Classificações):** `<table style="width:100%; border-collapse:collapse; font-size:13px; margin-bottom:10px; text-align:center;"><tr style="background:rgba(30,136,229,0.18);"><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Critério</b></th><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Conduta A</b></th><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Conduta B</b></th></tr><tr style="background:rgba(255,193,7,0.15);"><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Caso destacado</b></td><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Valor 1</b></td><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);">Valor 2</td></tr></table>`
- **3. Quadro de Pegadinha Estruturado (Regra Centralizada + Contraste em 2 Subcards):** `<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA - QUEM ENTRA E QUEM FICA FORA</div><div style="background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; padding:10px 8px; margin-bottom:10px; font-size:12.5px;"><div style="text-align:center; margin-bottom:9px; padding-bottom:8px; border-bottom:1px solid rgba(229,57,53,0.22);"><span style="display:inline-block; background:rgba(229,57,53,0.20); color:#e53935; padding:2px 10px; border-radius:10px; font-weight:bold; font-size:11px; letter-spacing:0.8px; margin-bottom:5px;">⚡ REGRA-CHAVE</span><div style="font-size:12.5px; margin-bottom:4px;">Frase curta de resumo:</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:12.5px; line-height:1.5;"><li><b>Critério 1:</b> Valor 1</li><li><b>Critério 2:</b> Valor 2</li></ul></div><table style="width:100%; border-collapse:separate; border-spacing:6px 0; font-size:12px;"><tr><td style="width:50%; vertical-align:top; background:rgba(67,160,71,0.11); border-top:3px solid #43a047; border-radius:6px; padding:7px; text-align:left;"><div style="color:#43a047; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(67,160,71,0.25);">✅ ENTRA NA REGRA</div><div style="line-height:1.5; margin-bottom:7px;">▸ Cenário A<br>▸ Cenário B</div><div style="background:rgba(67,160,71,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;">💊 <b>Conduta:</b> Resumo</div></td><td style="width:50%; vertical-align:top; background:rgba(128,128,128,0.11); border-top:3px solid #78909c; border-radius:6px; padding:7px; text-align:left;"><div style="color:#90a4ae; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(120,144,156,0.25);">⛔ CASO DIFERENTE</div><div style="line-height:1.5; margin-bottom:7px;">▸ <b>Com FR:</b> Conduta X<br>▸ <b>Sem FR:</b> Conduta Y</div><div style="background:rgba(128,128,128,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;">💊 <b>Fixa:</b> Resumo</div></td></tr></table></div>`
- **4. Cards Lado a Lado (Comparação Binária 2 Colunas):** `<table style="width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px;"><tr><td style="width:50%; vertical-align:top; background:rgba(30,136,229,0.12); border-top:3px solid #1e88e5; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#1e88e5; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO A</div>▸ Ponto 1<br>▸ Ponto 2</td><td style="width:50%; vertical-align:top; background:rgba(142,36,170,0.12); border-top:3px solid #ab47bc; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#ab47bc; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO B</div>▸ Ponto 1<br>▸ Ponto 2</td></tr></table>`
- **5. Fluxograma Causal (Fisiopatologia - Laranja):** `<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO</div><div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;"><span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Causa</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Processo</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Clínica</b></span></div>`
- **6. Grade de Chips / Tríades (Ciano/Teal):** `<div style="text-align:center; margin-bottom:10px;"><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>1.</b> Item A</span><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>2.</b> Item B</span><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>3.</b> Item C</span></div>`
- **7. Conduta em Passos (Verde):** `<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA</div><div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"><ol style="margin:0; padding-left:18px; line-height:1.5;"><li><b>Imediato:</b> Ação 1.</li><li><b>Depois:</b> Ação 2.</li></ol></div>`
- **8. Mnemônico / Dica de Ouro (Roxo):** `<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#ab47bc; margin-bottom:3px; text-align:left;">💡 MNEMÔNICO</div><div style="background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"><b>SIGLA:</b> Destaque curto.</div>`
- **9. Rodapé Discreto (Obrigatório):** `<div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">Especialidade / Subtema</div>`

## Armadilhas Comuns a Evitar

- **Usar `>=` ou `<=`:** Substitua sempre por `≥` e `≤`.
- **Usar `->` em listas ou subtópicos:** Use `▸`, `<ul><li>` ou mini-faixas com emoji (`💊`, `🎯`).
- **Agrupar 2 opções na mesma linha:** Sempre empilhe em tópicos verticais.
- **Quebra de importação:** Nunca deixe quebras de linha reais dentro do HTML de um card, nunca use `|` fora do separador central ` | ` e nunca coloque `;` fora de `style="..."`.
""".strip()

# Alias retrocompatível
PROMPT_SISTEMA_FLASHCARD_V5 = PROMPT_SISTEMA_FLASHCARD_V6

PROMPT_SISTEMA_FLASHCARD_JSON_V6 = """Você é um tutor médico de Residência Médica brasileira (USP, UNICAMP, UNIFESP, SUS-SP, ENARE).
Retorne EXCLUSIVAMENTE objetos JSON válidos (1 objeto JSON completo por linha — NDJSON — sem cercas markdown, sem texto extra, zero HTML/CSS, zero Cloze, zero LaTeX; use Unicode ≥, ≤, →).
Schema de cada linha JSON:
{"badge":"CONDUTA","caso":"","cond_a":"","cond_b":"","frente":"1 pergunta atômica?","resposta_central":"Resposta curta","pontos":["**Item 1:** detalhe","**Item 2:** detalhe"],"modulos":[{"tipo":"pegadinha|pegadinha_contraste|tabela|lado_a_lado|fluxograma|conduta|chips|mnemonico",...}],"rodape":"Especialidade / Subtema","tags":["Tag1","Tag2"]}
Escolha 0 a 2 módulos que melhor ensinem cada conceito (varie o layout):
- tabela: {"tipo":"tabela","colunas":["A","B"],"linhas":[["x","y"]],"linha_destaque":0}
- lado_a_lado: {"tipo":"lado_a_lado","titulo_a":"X","itens_a":["..."],"titulo_b":"Y","itens_b":["..."]}
- fluxograma: {"tipo":"fluxograma","etapas":["Causa","Processo","Clínica"]}
- conduta: {"tipo":"conduta","passos":["**1.** ...","**2.** ..."]}
- chips: {"tipo":"chips","itens":["Item 1","Item 2","Item 3"]}
- pegadinha_contraste: {"tipo":"pegadinha_contraste","regra":"...","entra_titulo":"✅ ENTRA","entra":["..."],"fora_titulo":"⛔ FORA","fora":["..."]}
- pegadinha: {"tipo":"pegadinha","itens":["..."]}
- mnemonico: {"tipo":"mnemonico","texto":"**SIGLA:** ..."}
""".strip()


def _parsear_ndjson_cards_v6(texto: str, tag_padrao: str, origem: str) -> list[dict]:
    cards: list[dict] = []
    for raw in (texto or "").splitlines():
        s = raw.strip()
        if not s or not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict) and obj.get("frente") and (obj.get("resposta_central") or obj.get("pontos")):
                c = srs_engine.compilar_card_v6(obj, tag_padrao=tag_padrao, origem=origem)
                if c.get("frente") and c.get("verso"):
                    cards.append(c)
        except Exception:
            continue
    return cards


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


def _registrar_telemetria(modelo: str, chave_idx: int, ttft_s: float, total_s: float) -> None:
    global _ULTIMO_MODELO_USADO, _ULTIMA_CHAVE_IDX, _ULTIMA_LATENCIA_S, _ULTIMO_TTFT_S
    _THREAD_TELEMETRY.modelo = modelo
    _THREAD_TELEMETRY.chave_idx = chave_idx
    _THREAD_TELEMETRY.ttft_s = ttft_s
    _THREAD_TELEMETRY.total_s = total_s
    with _STATE_LOCK:
        _ULTIMO_MODELO_USADO = modelo
        _ULTIMA_CHAVE_IDX = chave_idx
        _ULTIMA_LATENCIA_S = total_s
        _ULTIMO_TTFT_S = ttft_s


def obter_info_ultima_chamada() -> tuple[str, int]:
    """Retorna (modelo_usado, indice_chave_1based) da última chamada Gemini bem-sucedida."""
    mod_t = getattr(_THREAD_TELEMETRY, "modelo", None)
    idx_t = getattr(_THREAD_TELEMETRY, "chave_idx", None)
    if mod_t:
        return mod_t, int(idx_t or 1)
    with _STATE_LOCK:
        return _ULTIMO_MODELO_USADO, _ULTIMA_CHAVE_IDX


def obter_metricas_ultima_chamada() -> dict[str, Any]:
    """Retorna telemetria completa da última chamada (modelo, chave, ttft_s, total_s)."""
    mod_t = getattr(_THREAD_TELEMETRY, "modelo", None)
    if mod_t:
        return {
            "modelo": mod_t,
            "chave_idx": int(getattr(_THREAD_TELEMETRY, "chave_idx", 1) or 1),
            "ttft_s": float(getattr(_THREAD_TELEMETRY, "ttft_s", 0.0) or 0.0),
            "total_s": float(getattr(_THREAD_TELEMETRY, "total_s", 0.0) or 0.0),
        }
    with _STATE_LOCK:
        return {
            "modelo": _ULTIMO_MODELO_USADO,
            "chave_idx": _ULTIMA_CHAVE_IDX,
            "ttft_s": _ULTIMO_TTFT_S,
            "total_s": _ULTIMA_LATENCIA_S,
        }


def _ordenar_chaves_saudaveis(chaves: list[str]) -> list[tuple[int, str]]:
    """Mantém ordem estrita 1->2->3 entre chaves saudáveis e move chaves em cooldown 429/auth para o fim."""
    agora = time.time()
    pares = list(enumerate(chaves, 1))
    with _STATE_LOCK:
        saudaveis = [(i, k) for i, k in pares if _CHAVE_COOLDOWN_429.get(k, 0.0) <= agora]
        em_cooldown = [(i, k) for i, k in pares if _CHAVE_COOLDOWN_429.get(k, 0.0) > agora]
    return saudaveis + em_cooldown


def _marcar_chave_cooldown(chave: str, msg_erro: str) -> None:
    if not chave:
        return
    eh_auth = any(x in msg_erro for x in ("401", "403", "API_KEY_INVALID", "PERMISSION_DENIED"))
    with _STATE_LOCK:
        _CHAVE_COOLDOWN_429[chave] = time.time() + (300.0 if eh_auth else 60.0)


def _get_client(api_key: str, timeout_ms: int = 35_000) -> genai.Client:
    """
    Reutiliza o cliente Gemini/TLS em memória por `(api_key, timeout_ms)` com `attempts=1`
    no SDK e proteção thread-safe para reciclagem paralela.
    """
    chave_cache = (api_key, int(timeout_ms))
    with _STATE_LOCK:
        cli = _CLIENT_CACHE.get(chave_cache)
    if cli is None:
        http_kwargs: dict[str, Any] = {"timeout": int(timeout_ms)}
        if hasattr(types, "HttpRetryOptions"):
            http_kwargs["retry_options"] = types.HttpRetryOptions(attempts=1)
        novo_cli = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(**http_kwargs),
        )
        with _STATE_LOCK:
            cli = _CLIENT_CACHE.setdefault(chave_cache, novo_cli)
    return cli


def listar_modelos_gemini_disponiveis(api_key: str = "", forcar: bool = False) -> list[str]:
    """Consulta `client.models.list()` (cache 10 min) para listar modelos Gemini de texto ativos."""
    chaves = obter_pool_chaves_gemini(api_key)
    if not chaves:
        return list(MODELOS_DISPONIVEIS)
    chave_ref = chaves[0]
    agora = time.time()
    cached = _MODELOS_VIVOS_CACHE.get(chave_ref)
    if not forcar and cached and (agora - cached[0]) < 3600:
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
        cli = _get_client(chave_ref, timeout_ms=4_000)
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
        desejado = "MINIMAL"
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
    with _STATE_LOCK:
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
    clientes_sequenciais: list[tuple[int, str, genai.Client]] = []
    if chaves:
        for idx_k, k in _ordenar_chaves_saudaveis(chaves):
            clientes_sequenciais.append((idx_k, k, _get_client(k, timeout_ms=timeout_ms)))
    elif client_fallback is not None:
        clientes_sequenciais.append((1, "", client_fallback))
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

        for idx_k, chave_k, cli in clientes_sequenciais:
            try:
                resp = cli.models.generate_content(model=mod, contents=contents_exec, config=cfg_atual)
                dt = time.perf_counter() - t0
                _registrar_telemetria(mod, idx_k, dt, dt)
                with _STATE_LOCK:
                    _MODELO_COOLDOWN_503.pop(mod, None)
                    if chave_k:
                        _CHAVE_COOLDOWN_429.pop(chave_k, None)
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
                        _registrar_telemetria(mod, idx_k, dt, dt)
                        with _STATE_LOCK:
                            _MODELO_COOLDOWN_503.pop(mod, None)
                            if chave_k:
                                _CHAVE_COOLDOWN_429.pop(chave_k, None)
                        return resp
                    except Exception as err2:
                        err = err2
                        msg = str(err2)
                        eh_404, eh_503, eh_quota, _ = _classificar_erro_api(msg)

                ultimo_erro = err
                if eh_404:
                    with _STATE_LOCK:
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
                    _marcar_chave_cooldown(chave_k, msg)
                    continue
                raise

        if modelo_404:
            continue
        if erros_503_mod > 0:
            with _STATE_LOCK:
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
    clientes_sequenciais = [(idx_k, k, _get_client(k, timeout_ms=timeout_ms)) for idx_k, k in _ordenar_chaves_saudaveis(chaves)]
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

        for idx_k, chave_k, cli in clientes_sequenciais:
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
                            ttft_s = time.perf_counter() - t0
                            _registrar_telemetria(mod, idx_k, ttft_s, ttft_s)
                            with _STATE_LOCK:
                                _MODELO_COOLDOWN_503.pop(mod, None)
                                _CHAVE_COOLDOWN_429.pop(chave_k, None)
                        yield txt
                if emitiu_algo:
                    total_s = time.perf_counter() - t0
                    _THREAD_TELEMETRY.total_s = total_s
                    with _STATE_LOCK:
                        _ULTIMA_LATENCIA_S = total_s
                    return
                # Stream terminou vazio sem erro: tenta próxima opção
                ultimo_erro = RuntimeError(f"Resposta vazia de {mod}.")
                break
            except Exception as err:
                if emitiu_algo:
                    total_s = time.perf_counter() - t0
                    _THREAD_TELEMETRY.total_s = total_s
                    with _STATE_LOCK:
                        _ULTIMA_LATENCIA_S = total_s
                    resp_fb = executar_chamada_ia(
                        contents=contents,
                        task_tier=task_tier,
                        system_instruction=system_instruction,
                        temperature=temperature,
                        response_mime_type=response_mime_type,
                        zero_thinking=zero_thinking,
                        thinking_level=thinking_level,
                        timeout_ms=timeout_ms,
                        max_output_tokens=max_output_tokens,
                        api_key=api_key,
                        modelo_override=modelo_override,
                    )
                    txt_fb = (resp_fb.text or "") if resp_fb else ""
                    if txt_fb:
                        yield "\n\n__RESET_STREAM__\n" + txt_fb
                        return
                    raise RuntimeError(f"Geração interrompida antes do fim ({err}). Sua versão anterior foi preservada.")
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
                                    ttft_s = time.perf_counter() - t0
                                    _registrar_telemetria(mod, idx_k, ttft_s, ttft_s)
                                    with _STATE_LOCK:
                                        _MODELO_COOLDOWN_503.pop(mod, None)
                                        _CHAVE_COOLDOWN_429.pop(chave_k, None)
                                yield txt
                        if emitiu_algo:
                            total_s = time.perf_counter() - t0
                            _THREAD_TELEMETRY.total_s = total_s
                            with _STATE_LOCK:
                                _ULTIMA_LATENCIA_S = total_s
                            return
                    except Exception as err2:
                        err = err2
                        msg = str(err2)
                        eh_404, eh_503, eh_quota, _ = _classificar_erro_api(msg)

                ultimo_erro = err
                if eh_404:
                    with _STATE_LOCK:
                        _MODELOS_404_CONHECIDOS.add(mod)
                    modelo_404 = True
                    break
                if eh_503:
                    erros_503_mod += 1
                    if erros_503_mod >= 2:
                        break
                    continue
                if eh_quota:
                    _marcar_chave_cooldown(chave_k, msg)
                    continue
                raise

        if modelo_404:
            continue
        if erros_503_mod > 0:
            with _STATE_LOCK:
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
    txt = txt.replace(">=", "≥").replace("<=", "≤")
    return txt


def _md_inline_para_anki_html(s: str) -> str:
    """
    Converte **negrito**, *itálico*, `código`, !!alerta!! em HTML inline seguro para Anki
    seguindo as regras da Skill V4: ZERO entidades com `;` (`&lt;`, `&gt;`), ZERO `;` no texto corrido,
    `>=`/`<=` convertidos em `≥`/`≤` e `->` em listas convertido em `→`.
    """
    txt = _normalizar_unicode_clinico(s).strip()
    # Remove eventuais marcadores de citação [1], [2] e ; solto em texto corrido
    txt = re.sub(r"\[\d+\]", "", txt)
    txt = txt.replace(";", ",")
    # Escapa apenas tags HTML perigosas sem gerar &lt; / &gt; com ponto-e-vírgula para operadores clínicos
    txt = re.sub(r"(?i)<\s*(/?(?:script|iframe|object|embed|img)[^>]*)>", "", txt)
    txt = re.sub(
        r"!!(.+?)!!",
        r'<span style="color:#e53935;font-weight:700;">\1</span>',
        txt,
    )
    txt = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", txt)
    txt = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", txt)
    txt = re.sub(
        r"`([^`]+?)`",
        r'<span style="background:rgba(255,193,7,0.22);padding:1px 5px;border-radius:4px;font-weight:bold;">\1</span>',
        txt,
    )
    return txt


def _limpar_bloco_html_unico(s: str) -> str:
    """Compacta quebras de linha acidentais e sanitiza HTML legado (FRENTE ||| VERSO ||| TAGS)."""
    txt = _normalizar_unicode_clinico(s).strip()
    txt = re.sub(r"(?is)<\s*(script|iframe|object|embed|img)[^>]*>.*?<\s*/\s*\1\s*>", "", txt)
    txt = re.sub(r"(?is)<\s*img[^>]*>", "", txt)
    txt = re.sub(r'(?i)\son\w+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", txt)
    return re.sub(r"\s*\r?\n\s*", " ", txt).strip()


def _parsear_bloco_semantico_v6(bloco: str, tag_padrao: str, origem: str) -> dict | None:
    """
    Compila um bloco semântico V4/V6 nos componentes HTML inline exatos da Skill Flashcard V4
    (compatíveis com Modo Claro e Escuro do AnkiDesktop e AnkiDroid, sem quebras de linha e sem `;` fora de `style`).
    """
    linhas_raw = [l.rstrip() for l in (bloco or "").splitlines()]
    chaves_validas = {
        "TIPO",
        "BADGE",
        "COND_A",
        "COND_B",
        "CASO",
        "PERGUNTA",
        "RESPOSTA",
        "PONTOS",
        "TITULO_A",
        "LADO_A",
        "TITULO_B",
        "LADO_B",
        "CHIPS",
        "MECANISMO",
        "CONDUTA",
        "PEGADINHA",
        "REGRA_CHAVE",
        "ENTRA_TITULO",
        "ENTRA",
        "ENTRA_FIXA",
        "FORA_TITULO",
        "FORA",
        "FORA_FIXA",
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
    cond_a = " ".join(secoes.get("COND_A", [])).strip()
    cond_b = " ".join(secoes.get("COND_B", [])).strip()
    caso = " ".join(secoes.get("CASO", [])).strip()

    # --- COMPILAR FRENTE HTML (4 variações oficiais V4 — NUNCA lista com bullets na frente!) ---
    frente_parts: list[str] = []
    if badge and not (cond_a and cond_b):
        frente_parts.append(
            f'<span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; '
            f'color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">'
            f'{_md_inline_para_anki_html(badge)}</span>'
        )
    if cond_a and cond_b:
        perg_comp = " ".join(re.sub(r"^[-•*▸\d.)]+\s*", "", l).strip() for l in pergunta_lines)
        frente_html = (
            f'<div style="text-align:center; font-size:17px;">'
            f'<span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">'
            f'{_md_inline_para_anki_html(cond_a)}</span> '
            f'<span style="font-size:13px; opacity:0.7;">vs</span> '
            f'<span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">'
            f'{_md_inline_para_anki_html(cond_b)}</span>'
            f'<div style="margin-top:8px; font-size:15px;">{_md_inline_para_anki_html(perg_comp)}</div></div>'
        )
    else:
        if caso:
            frente_parts.append(
                f'<div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; '
                f'border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;">'
                f'<b>Caso:</b> {_md_inline_para_anki_html(caso)}</div>'
            )

        itens_perg = [re.sub(r"^[-•*▸\d.)]+\s*", "", l).strip() for l in pergunta_lines if l.strip()]
        perg_unica = " ".join(itens_perg)
        frente_parts.append(
            f'<div style="font-size:17px;">{_md_inline_para_anki_html(perg_unica)}</div>'
        )
        frente_html = f'<div style="text-align:center;">{"".join(frente_parts)}</div>'

    # --- COMPILAR VERSO HTML (Máx. 3 módulos + Rodapé discreto — Padrão Oficial Skill V4) ---
    verso_parts: list[str] = []
    modulos_count = 0

    def _limpar_item_lista(linha_it: str) -> str:
        it = re.sub(r"^[-•*▸]+\s*", "", linha_it).strip()
        it = it.replace("->", "→")
        return it

    # 1. Resposta Principal Azul com Tópicos Verticais (NUNCA achata bullets na mesma linha!)
    pontos_extra_resp: list[str] = []
    resposta_titulo = ""
    if len(resposta_lines) == 1:
        r0 = resposta_lines[0].strip()
        # Se a IA mandou "- Item 1 - Item 2" ou "• Item 1 • Item 2" na mesma linha, separa em tópicos verticais!
        if re.match(r"^[-•▸]\s+", r0) and len(re.split(r"\s+[-•▸]\s+", re.sub(r"^[-•▸]\s+", "", r0))) >= 2:
            partes_r = [p.strip() for p in re.split(r"\s+[-•▸]\s+", re.sub(r"^[-•▸]\s+", "", r0)) if p.strip()]
            pontos_extra_resp.extend(partes_r)
        elif re.match(r"^[-•▸]\s+", r0):
            resposta_titulo = _limpar_item_lista(r0)
        else:
            resposta_titulo = r0
    else:
        for idx_rl, rl in enumerate(resposta_lines):
            rls = rl.strip()
            if not rls:
                continue
            eh_bullet = bool(re.match(r"^[-•*▸]\s+", rls))
            if idx_rl == 0 and not eh_bullet:
                resposta_titulo = rls
            else:
                pontos_extra_resp.append(_limpar_item_lista(rls))

    pontos = pontos_extra_resp + [_limpar_item_lista(l) for l in secoes.get("PONTOS", []) if l.strip()]
    lado_a = [_limpar_item_lista(l) for l in secoes.get("LADO_A", []) if l.strip()]
    lado_b = [_limpar_item_lista(l) for l in secoes.get("LADO_B", []) if l.strip()]

    titulo_azul_html = (
        f'<div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:{"6px" if pontos else "0"};">'
        f'{_md_inline_para_anki_html(resposta_titulo)}</div>'
        if resposta_titulo
        else ""
    )
    pontos_html = ""
    if pontos:
        lis = "".join(f'<li>{_md_inline_para_anki_html(pt)}</li>' for pt in pontos)
        pontos_html = (
            f'<ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;">{lis}</ul>'
        )
    verso_parts.append(
        f'<div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; '
        f'padding:9px 12px; margin-bottom:10px; text-align:center;">'
        f'{titulo_azul_html}{pontos_html}</div>'
    )
    modulos_count += 1

    # 2. Cards Lado a Lado (Comparação Binária 2 Colunas — Tipo 1)
    if lado_a and lado_b and modulos_count < 3:
        tit_a = " ".join(secoes.get("TITULO_A", [])).strip() or cond_a or "OPÇÃO A"
        tit_b = " ".join(secoes.get("TITULO_B", [])).strip() or cond_b or "OPÇÃO B"
        corpo_a = "<br>".join(f"▸ {_md_inline_para_anki_html(x)}" for x in lado_a)
        corpo_b = "<br>".join(f"▸ {_md_inline_para_anki_html(x)}" for x in lado_b)
        verso_parts.append(
            f'<table style="width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px;"><tr>'
            f'<td style="width:50%; vertical-align:top; background:rgba(30,136,229,0.12); border-top:3px solid #1e88e5; '
            f'border-radius:6px; padding:8px; text-align:left; font-size:13px;">'
            f'<div style="color:#1e88e5; font-weight:bold; text-align:center; margin-bottom:5px;">{_md_inline_para_anki_html(tit_a)}</div>'
            f'{corpo_a}</td>'
            f'<td style="width:50%; vertical-align:top; background:rgba(142,36,170,0.12); border-top:3px solid #ab47bc; '
            f'border-radius:6px; padding:8px; text-align:left; font-size:13px;">'
            f'<div style="color:#ab47bc; font-weight:bold; text-align:center; margin-bottom:5px;">{_md_inline_para_anki_html(tit_b)}</div>'
            f'{corpo_b}</td></tr></table>'
        )
        modulos_count += 1

    # 3. Grade de Chips / Tríades (Ciano/Teal — Tipo 5, numerado 1., 2., 3. conforme Skill V4)
    chips_raw = " ".join(secoes.get("CHIPS", [])).strip()
    if chips_raw and modulos_count < 3:
        itens_ch = [c.strip() for c in re.split(r"\s*\|\s*", chips_raw) if c.strip()]
        if itens_ch:
            spans_ch_list = []
            for idx_ch, ch in enumerate(itens_ch, 1):
                ch_html = _md_inline_para_anki_html(ch)
                pref_num = "" if re.match(r"^\d+[.)]\s*", ch) else f"<b>{idx_ch}.</b> "
                spans_ch_list.append(
                    f'<span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); '
                    f'color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;">'
                    f'{pref_num}{ch_html}</span>'
                )
            verso_parts.append(f'<div style="text-align:center; margin-bottom:10px;">{"".join(spans_ch_list)}</div>')
            modulos_count += 1

    # 4. Fluxograma Causal (Fisiopatologia — Laranja — Tipo 3)
    mec_raw = " ".join(secoes.get("MECANISMO", [])).strip()
    if mec_raw and modulos_count < 3:
        mec_norm = _normalizar_unicode_clinico(mec_raw)
        etapas = [e.strip() for e in re.split(r"\s*(?:→|->|=>)\s*", mec_norm) if e.strip()]
        if len(etapas) >= 2:
            corpo_mec = " <b>→</b> ".join(
                f'<span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>{_md_inline_para_anki_html(e)}</b></span>'
                for e in etapas
            )
        else:
            corpo_mec = _md_inline_para_anki_html(mec_norm)
        verso_parts.append(
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO</div>'
            f'<div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; '
            f'padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;">{corpo_mec}</div>'
        )
        modulos_count += 1

    # 5. Conduta em Passos (Verde — Tipo 4)
    condutas = [re.sub(r"^(?:\d+[.)]|[-•*▸])\s*", "", l).strip() for l in secoes.get("CONDUTA", []) if l.strip()]
    if condutas and modulos_count < 3:
        lis_c = "".join(f'<li>{_md_inline_para_anki_html(c)}</li>' for c in condutas)
        verso_parts.append(
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA</div>'
            f'<div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; '
            f'padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;">'
            f'<ol style="margin:0; padding-left:18px; line-height:1.5;">{lis_c}</ol></div>'
        )
        modulos_count += 1

    # 6. Tabela Limpa (Escores, Doses, Classificações — Tipo 2)
    tab_lines = [l.strip() for l in secoes.get("TABELA", []) if "|" in l]
    if len(tab_lines) >= 2 and modulos_count < 3:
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
                f'<th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>{_md_inline_para_anki_html(c)}</b></th>'
                for c in cols
            )
            trs_html = []
            for is_hi, cels in linhas_tab:
                row_bg = ' style="background:rgba(255,193,7,0.15);"' if is_hi else ""
                tds = []
                for idx_c, cel in enumerate(cels):
                    prefix = "👉 " if (is_hi and idx_c == 0 and "👉" not in cel) else ""
                    txt_c = _md_inline_para_anki_html(cel)
                    if idx_c == 0 or is_hi:
                        txt_c = f"<b>{prefix}{txt_c}</b>"
                    tds.append(f'<td style="padding:6px; border:1px solid rgba(128,128,128,0.3);">{txt_c}</td>')
                trs_html.append(f"<tr{row_bg}>{''.join(tds)}</tr>")

            verso_parts.append(
                f'<table style="width:100%; border-collapse:collapse; font-size:13px; margin-bottom:10px; text-align:center;">'
                f'<tr style="background:rgba(30,136,229,0.18);">{ths}</tr>{"".join(trs_html)}</table>'
            )
            modulos_count += 1

    # 7. Quadro de Pegadinha (Estruturado com Contraste 2 Subcards OU Caixa Vermelha Direta — Tipo 6)
    entra_itens = [_limpar_item_lista(l) for l in secoes.get("ENTRA", []) if l.strip()]
    fora_itens = [_limpar_item_lista(l) for l in secoes.get("FORA", []) if l.strip()]
    pegadinhas = [_limpar_item_lista(l) for l in secoes.get("PEGADINHA", []) if l.strip()]

    if (entra_itens or fora_itens) and modulos_count < 3:
        regra_ch = " ".join(secoes.get("REGRA_CHAVE", [])).strip() or (pegadinhas[0] if pegadinhas else "Atenção ao critério de prova:")
        ent_tit = " ".join(secoes.get("ENTRA_TITULO", [])).strip() or "✅ ENTRA NA REGRA"
        for_tit = " ".join(secoes.get("FORA_TITULO", [])).strip() or "⛔ CASO DIFERENTE"
        ent_fix = " ".join(secoes.get("ENTRA_FIXA", [])).strip()
        for_fix = " ".join(secoes.get("FORA_FIXA", [])).strip()

        ent_corpo = "<br>".join(f"▸ {_md_inline_para_anki_html(x)}" for x in entra_itens)
        for_corpo = "<br>".join(f"▸ {_md_inline_para_anki_html(x)}" for x in fora_itens)
        ent_fix_html = f'<div style="background:rgba(67,160,71,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;">{_md_inline_para_anki_html(ent_fix)}</div>' if ent_fix else ""
        for_fix_html = f'<div style="background:rgba(128,128,128,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;">{_md_inline_para_anki_html(for_fix)}</div>' if for_fix else ""

        verso_parts.append(
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA DE PROVA</div>'
            f'<div style="background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; padding:10px 8px; margin-bottom:10px; font-size:12.5px;">'
            f'<div style="text-align:center; margin-bottom:9px; padding-bottom:8px; border-bottom:1px solid rgba(229,57,53,0.22);">'
            f'<span style="display:inline-block; background:rgba(229,57,53,0.20); color:#e53935; padding:2px 10px; border-radius:10px; font-weight:bold; font-size:11px; letter-spacing:0.8px; margin-bottom:5px;">⚡ REGRA-CHAVE</span>'
            f'<div style="font-size:12.5px;">{_md_inline_para_anki_html(regra_ch)}</div></div>'
            f'<table style="width:100%; border-collapse:separate; border-spacing:6px 0; font-size:12px;"><tr>'
            f'<td style="width:50%; vertical-align:top; background:rgba(67,160,71,0.11); border-top:3px solid #43a047; border-radius:6px; padding:7px; text-align:left;">'
            f'<div style="color:#43a047; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(67,160,71,0.25);">{_md_inline_para_anki_html(ent_tit)}</div>'
            f'<div style="line-height:1.5; margin-bottom:7px;">{ent_corpo}</div>{ent_fix_html}</td>'
            f'<td style="width:50%; vertical-align:top; background:rgba(128,128,128,0.11); border-top:3px solid #78909c; border-radius:6px; padding:7px; text-align:left;">'
            f'<div style="color:#90a4ae; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(120,144,156,0.25);">{_md_inline_para_anki_html(for_tit)}</div>'
            f'<div style="line-height:1.5; margin-bottom:7px;">{for_corpo}</div>{for_fix_html}</td>'
            f'</tr></table></div>'
        )
        modulos_count += 1
    elif pegadinhas and modulos_count < 3:
        corpo_peg = "<br>".join(f"▸ {_md_inline_para_anki_html(p)}" for p in pegadinhas)
        verso_parts.append(
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA DE PROVA</div>'
            f'<div style="background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; '
            f'padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13px; line-height:1.5;">{corpo_peg}</div>'
        )
        modulos_count += 1

    # 8. Mnemônico / Dica de Ouro (Roxo)
    mnem = " ".join(secoes.get("MNEMONICO", [])).strip()
    if mnem and modulos_count < 3:
        verso_parts.append(
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#ab47bc; margin-bottom:3px; text-align:left;">💡 MNEMÔNICO</div>'
            f'<div style="background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; '
            f'padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;">{_md_inline_para_anki_html(mnem)}</div>'
        )
        modulos_count += 1

    # 9. Rodapé discreto (Obrigatório)
    rodape = " ".join(secoes.get("RODAPE", [])).strip()
    if rodape:
        verso_parts.append(
            f'<div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">'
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


def _extrair_tags_do_rodape(verso_html: str, tag_padrao: str) -> list[str]:
    """Deriva 1–3 tags limpas do rodapé discreto do card V4 quando não houver coluna explícita de tags."""
    tags: list[str] = []
    if tag_padrao and tag_padrao.strip():
        for t in re.split(r"[\s,]+", tag_padrao.strip()):
            t_c = re.sub(r"[^\wÀ-ÿ_]", "", t.strip("#"))
            if t_c and t_c not in tags:
                tags.append(t_c)
    # Tenta capturar o último <div> discreto (Especialidade / Subtema)
    m_rod = re.findall(r"<div[^>]*opacity:\s*0\.[567][^>]*>(.*?)</div>", verso_html, flags=re.IGNORECASE)
    if m_rod:
        txt_rod = re.sub(r"<[^>]+>", "", m_rod[-1]).strip()
        for parte in re.split(r"[/•\-]", txt_rod):
            tok = re.sub(r"\s+", "_", parte.strip())
            tok = re.sub(r"[^\wÀ-ÿ_]", "", tok)
            if tok and len(tok) >= 3 and tok not in tags:
                tags.append(tok)
                if len(tags) >= 4:
                    break
    return tags or ["Residencia_OS"]


def _sanitizar_v4_html(s: str) -> str:
    """Sanitiza HTML inline V4 garantindo zero entidades com ';', zero `>=`/`<=`, zero `<img>` e linha única."""
    txt = _limpar_bloco_html_unico(s)
    txt = txt.replace("&ge;", "≥").replace("&le;", "≤").replace("&gt;", ">").replace("&lt;", "<")
    txt = re.sub(r"\[\d+\]", "", txt)
    return txt.strip()


def _parsear_card_unico_v5(texto: str, tag_padrao: str, origem: str) -> dict | None:
    """
    Parser híbrido blindado:
    1. Preferencial: Skill Flashcard V4 HTML inline (`FRENTE_HTML | VERSO_HTML`, 1 linha)
    2. Retrocompatível: `FRENTE ||| VERSO ||| TAGS`
    3. Fallback: bloco Semântico `===CARD===`
    """
    bruto = (texto or "").strip()
    bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
    bruto = re.sub(r"\s*```$", "", bruto).strip()
    if not bruto:
        return None

    # 1. Formato direto `FRENTE ||| VERSO ||| TAGS`
    if "|||" in bruto:
        limpo = bruto.replace("===CARD===", "").strip()
        partes = limpo.split("|||")
        if len(partes) >= 2:
            frente = _sanitizar_v4_html(partes[0])
            frente = re.sub(r"^(?:card\s*\d+\s*[:\-]\s*|\d+\.\s+)(?=<)", "", frente, flags=re.IGNORECASE).strip()
            verso = _sanitizar_v4_html(partes[1])
            if frente and verso:
                tags_raw = _limpar_bloco_html_unico(partes[2]) if len(partes) >= 3 else tag_padrao
                tags = [t.strip("#").strip() for t in re.split(r"[\s,]+", tags_raw) if t.strip() and "<" not in t and ">" not in t]
                return {"frente": frente, "verso": verso, "tags": tags or _extrair_tags_do_rodape(verso, tag_padrao), "origem": origem}

    # 2. Formato OFICIAL Skill Flashcard V4: `FRENTE_HTML | VERSO_HTML` (1 linha, separador ` | `)
    if " | " in bruto and ("<div" in bruto or "<table" in bruto or "<span" in bruto or "<b" in bruto):
        partes_pipe = bruto.split(" | ")
        if len(partes_pipe) >= 2:
            frente_raw = partes_pipe[0]
            # Se houver um 3º segmento sem HTML (tags), separa; caso contrário junta tudo no verso
            if len(partes_pipe) >= 3 and "<" not in partes_pipe[-1] and len(partes_pipe[-1].strip()) <= 80 and re.fullmatch(r"[#\wÀ-ÿ_,\s-]+", partes_pipe[-1].strip()):
                verso_raw = " ".join(partes_pipe[1:-1])
                tags_extra = partes_pipe[-1]
            else:
                verso_raw = " ".join(partes_pipe[1:])
                tags_extra = ""
            frente = _sanitizar_v4_html(frente_raw)
            frente = re.sub(r"^(?:card\s*\d+\s*[:\-]\s*|\d+\.\s+)(?=<)", "", frente, flags=re.IGNORECASE).strip()
            verso = _sanitizar_v4_html(verso_raw)
            if frente and verso:
                tags = (
                    [t.strip("#").strip() for t in re.split(r"[\s,]+", tags_extra) if t.strip()]
                    if tags_extra.strip()
                    else _extrair_tags_do_rodape(verso, tag_padrao)
                )
                return {"frente": frente, "verso": verso, "tags": tags or [tag_padrao], "origem": origem}

    # 3. Fallback: formato Semântico (PERGUNTA: / RESPOSTA:)
    if "PERGUNTA:" in bruto.upper() and "RESPOSTA:" in bruto.upper():
        card_v6 = _parsear_bloco_semantico_v6(bruto, tag_padrao, origem)
        if card_v6:
            return card_v6

    return None


def _parsear_cards_v5(texto: str, tag_padrao: str, origem: str) -> list[dict]:
    """Extrai múltiplos cards no formato oficial Skill V4 (`FRENTE | VERSO`, 1 por linha), `|||`, ou fallback `===CARD===`."""
    bruto = (texto or "").strip()
    # Remove eventuais cercas de código ``` (mesmo se houver texto antes/depois)
    m_code = re.search(r"```[a-zA-Z]*\s*\n(.*?)```", bruto, flags=re.DOTALL)
    if m_code and (" | " in m_code.group(1) or "|||" in m_code.group(1)):
        bruto = m_code.group(1).strip()
    else:
        bruto = re.sub(r"^```[a-zA-Z]*\s*", "", bruto)
        bruto = re.sub(r"\s*```$", "", bruto).strip()

    # 1. Formato oficial Skill V4: 1 card por linha com ` | ` ou `|||`
    cards_linhas: list[dict] = []
    for linha in bruto.splitlines():
        ls = linha.strip()
        if not ls or ls.startswith("```"):
            continue
        if "|||" in ls or (" | " in ls and ("<" in ls)):
            c = _parsear_card_unico_v5(ls, tag_padrao, origem)
            if c:
                cards_linhas.append(c)
    if cards_linhas:
        return cards_linhas

    # 2. Fallback: blocos ===CARD===
    if "===CARD===" in bruto:
        blocos = [b.strip() for b in bruto.split("===CARD===") if b.strip()]
        cards = [c for b in blocos if (c := _parsear_card_unico_v5(b, tag_padrao, origem))]
        if cards:
            return cards

    # 3. Fallback: múltiplos blocos PERGUNTA:/RESPOSTA:
    if bruto.upper().count("RESPOSTA:") > 1:
        blocos = re.split(r"(?im)(?=^\*{0,2}(?:BADGE|TIPO)\*{0,2}\s*:)", bruto)
        cards = [c for b in blocos if b.strip() and (c := _parsear_card_unico_v5(b, tag_padrao, origem))]
        if cards:
            return cards

    c_unico = _parsear_card_unico_v5(bruto, tag_padrao, origem)
    return [c_unico] if c_unico else []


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


SYSTEM_COPILOTO_FLASHCARDS = """
Você é o Copiloto Pedagógico de Flashcards Médicos do aluno (foco Residência Médica brasileira: USP, UNICAMP, UNIFESP, SUS-SP, ENARE, PSU-MG).
Você conversa de forma **natural, direta, parceira e inteligente** com o aluno ANTES e DURANTE a criação de flashcards, explicando seu raciocínio em voz alta para que vocês alinhem exatamente quais cards atômicos serão gerados.

SUAS REGRAS DE OURO COMO COPILOTO:
1. **Atomização Extrema (1 Card = 1 Pergunta Pontual):**
   - NUNCA proponha cards com múltiplas perguntas juntas ou versos gigantes!
   - Divida temas complexos em micro-cards cirúrgicos (ex.: em vez de "Tudo sobre PBE", proponha: Card 1 = Critério de PMN; Card 2 = Dose de Albumina D1/D3; Card 3 = Profilaxia secundária; Card 4 = Pegadinha da ascite neutrofílica).
2. **Transparência do Raciocínio:**
   - Na 1ª mensagem de análise, diga de forma curta e conversa natural:
     * **👀 O que eu vi aqui:** os pontos de maior incidência em prova neste material/tema (e o que falta em relação aos cards que o aluno já tem no Anki, se fornecidos).
     * **🎯 Proposta de Cards Atômicos (1 conceito = 1 card):** lista numerada clara (`1. [TIPO/FOCO] Título curto — pergunta pontual que vou cobrar`), explicando em 1 linha o porquê de cada escolha.
     * **💬 Pergunta ao aluno:** feche convidando o aluno a opinar (ex.: *"O que achou? Quer trocar algum foco, quebrar algum card em dois menores ou já posso gerar esses?"*).
3. **Diálogo Vivo:**
   - Quando o aluno responder pedindo ajustes ("tira o 3", "coloca um sobre dose pediátrica", "foca mais em pegadinha"), responda confirmando o raciocínio e apresente a **lista numerada atualizada** dos cards combinados, pronta para o botão de geração!
4. **Concisão & Clareza:** Português Brasileiro médico, zero LaTeX (`≥`, `≤`, `→`), zero enrolação.
""".strip()


def conversar_planejamento_flashcards_stream_ia(
    api_key: str,
    conteudo: str,
    area: str,
    subtema: str = "",
    quantidade: int = 5,
    cards_existentes: list[dict] | None = None,
    historico: list[dict] | None = None,
    mensagem_usuario: str = "",
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = "",
) -> Iterator[str]:
    """
    Copiloto Interativo em Streaming: a IA analisa o material/tema em déficit, explica o que viu,
    propõe cards ATÔMICOS (1 pergunta pontual por card) e conversa com o aluno para ajustar antes de gerar!
    """
    qtd = max(1, min(15, int(quantidade)))
    bloco_anki = ""
    if cards_existentes:
        amostra = "\n".join(
            f"- {texto_plano_card(c.get('frente', ''))[:120]}"
            for c in cards_existentes[:12]
        )
        bloco_anki = f"\nCARDS QUE O ALUNO JÁ TEM NO ANKI SOBRE ISSO ({len(cards_existentes)}):\n{amostra}\n"

    hist_txt = ""
    if historico:
        janela = historico[-8:]
        hist_txt = "\nCONVERSA ATÉ AGORA:\n" + "\n".join(
            f"{'Aluno' if m.get('role') == 'user' else 'Copiloto IA'}: {str(m.get('content', ''))[:1200]}"
            for m in janela
        ) + "\n"

    if mensagem_usuario.strip():
        tarefa_agora = (
            f"MENSAGEM ATUAL DO ALUNO:\n{mensagem_usuario.strip()}\n\n"
            f"Responda de forma natural explicando seu raciocínio e entregue a **lista numerada atualizada** de cards atômicos combinados."
        )
    else:
        tarefa_agora = (
            f"TAREFA INICIAL: Analise o material/tema abaixo e converse com o aluno propondo **EXATAMENTE {qtd} cards ATÔMICOS** "
            f"(1 pergunta pontual por card, zero frente gigante, zero verso enciclopédico). "
            f"Explique o que você observou de mais importante para prova, o que achou que vale virar card e pergunte se ele quer ajustar algo antes de gerar."
        )

    prompt = (
        f"ÁREA / SUBTEMA: {area} / {subtema or 'Identificar pelo conteúdo'}\n"
        f"META DE CARDS: {qtd} cards atômicos\n"
        f"{bloco_anki}"
        f"MATERIAL-BASE / TEMA EM DÉFICIT:\n{conteudo[:18000]}\n"
        f"{hist_txt}\n"
        f"{tarefa_agora}"
    )

    contents = _montar_contents_anexos(prompt, anexos if not historico else None)
    yield from executar_chamada_ia_stream(
        contents=contents,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=SYSTEM_COPILOTO_FLASHCARDS,
        zero_thinking=True,
        timeout_ms=55_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )


def gerar_flashcards_stream_ia(
    api_key: str,
    conteudo: str,
    area: str,
    subtema: str = "",
    quantidade: int = 5,
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "Atômico Alta Velocidade (1 Pergunta Pontual → Resposta em 3s)",
    cards_existentes: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = "",
    plano_combinado: str = "",
) -> Iterator[tuple[list[dict], bool]]:
    """
    MOTOR V6 ATÔMICO EM STREAMING (1 ÚNICA CHAMADA!):
    Gera flashcards estritamente ATÔMICOS (1 pergunta pontual por frente, verso curto e intuitivo),
    respeitando eventual `plano_combinado` conversado com o aluno no Copiloto!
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

    if "Completo" in profundidade:
        instrucao_prof = (
            "Escolha LIVREMENTE de 2 a 3 módulos do Arsenal Visual V4 que melhor ensinem cada card "
            "(ex.: Resposta Azul com tópicos verticais + Tabela/Lado-a-Lado/Fluxograma/Conduta em Passos/Quadro de Pegadinha Estruturado) + Rodapé discreto."
        )
    else:
        instrucao_prof = (
            "Modo V4 Atômico Direto (escaneável em 3 segundos): Frente com 1 pergunta pontual + "
            "escolha LIVREMENTE 1 a 2 módulos visuais V4 sob medida (ex.: Resposta Azul + Fluxograma, ou Cards Lado a Lado, ou Conduta em Passos, ou Pegadinha Estruturada) + Rodapé discreto."
        )

    bloco_plano = (
        f"\nPLANO DE CARDS COMBINADO NA CONVERSA COM O ALUNO (SIGA RIGOROSAMENTE ESTES TÓPICOS E AJUSTES):\n{plano_combinado[:6000]}\n"
        if plano_combinado.strip()
        else ""
    )

    prompt = f"""Crie EXATAMENTE {qtd} flashcards médicos em EXATAMENTE {qtd} linhas JSON (NDJSON, 1 objeto JSON por linha conforme o schema das instruções do sistema, SEM HTML/CSS).
ESPECIALIDADE / SUBTEMA: {area} / {subtema or 'Identificar pelo conteúdo'}
FOCO DA FRENTE: {foco_frente}
ESTILO DO VERSO: {instrucao_prof}
{contexto_duplicatas}{bloco_plano}
REGRAS CRÍTICAS:
- NÃO repita o mesmo layout fixo em todos os cards: varie os módulos conforme o tipo pedagógico de cada conceito!
- Frente atômica (1 pergunta clara, sem lista com bullets).
- Entregue EXATAMENTE {qtd} linhas JSON (NDJSON, 1 objeto JSON por linha conforme o schema das instruções do sistema, SEM HTML/CSS, zero texto fora dos objetos JSON).

MATERIAL-BASE DO ALUNO:
{conteudo[:22000]}"""

    contents = _montar_contents_anexos(prompt, anexos)
    tag_pad = area.replace(" ", "_")
    buffer = ""
    ultimo_count = 0

    for chunk in executar_chamada_ia_stream(
        contents=contents,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_FLASHCARD_JSON_V6,
        zero_thinking=True,
        timeout_ms=70_000,
        api_key=api_key,
        modelo_override=modelo or None,
    ):
        buffer += chunk
        if "\n" in buffer:
            completos_txt = buffer.rsplit("\n", 1)[0]
            prontos = _parsear_ndjson_cards_v6(completos_txt, tag_pad, "Flashcard V6")
            if not prontos:
                prontos = _parsear_cards_v5(completos_txt, tag_pad, "Flashcard V4 IA")
            if len(prontos) > ultimo_count:
                ultimo_count = len(prontos)
                yield prontos, False

    finais = _parsear_ndjson_cards_v6(buffer, tag_pad, "Flashcard V6")
    if not finais:
        finais = _parsear_cards_v5(buffer, tag_pad, "Flashcard V4 IA")
    yield finais, True


def gerar_card_unico_sequencial_ia(
    api_key: str,
    conteudo: str,
    area: str,
    indice_atual: int,
    total_solicitado: int,
    subtema: str = "",
    foco_frente: str = "Automático (Inteligente)",
    profundidade: str = "Atômico Alta Velocidade (1 Pergunta Pontual → Resposta em 3s)",
    cards_existentes: list[dict] | None = None,
    cards_ja_gerados_lote: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = "",
) -> dict | None:
    """Wrapper retrocompatível para gerar 1 card único atômico no Formato V4/V6."""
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
    profundidade: str = "Atômico Alta Velocidade (1 Pergunta Pontual → Resposta em 3s)",
    cards_existentes: list[dict] | None = None,
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = "",
    plano_combinado: str = "",
) -> list[dict]:
    """Gera `quantidade` flashcards atômicos V4/V6 em chamada única ultra-rápida."""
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
        plano_combinado=plano_combinado,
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
    trecho_alvo: str = "",
    card_schema: dict | None = None,
) -> tuple[str, str]:
    """
    Edição cirúrgica estrita: altera APENAS o ponto solicitado pelo aluno (ou o `trecho_alvo`
    selecionado com o mouse), preservando 100% do restante do HTML e texto originais.
    """
    if isinstance(card_schema, dict) and card_schema:
        try:
            alvo_txt = f"\nTRECHO ALVO: {trecho_alvo.strip()}" if (trecho_alvo or "").strip() else ""
            prompt_schema = (
                f"Aplique a instrução cirúrgica abaixo no schema JSON do flashcard, retornando APENAS os campos alterados.\n"
                f"INSTRUÇÃO: {instrucao}{alvo_txt}\n"
                f"SCHEMA ATUAL: {json.dumps(card_schema, ensure_ascii=False)}\n"
                f'Retorne EXCLUSIVAMENTE JSON: {{"schema_updates": {{...}}}}'
            )
            resp_schema = executar_chamada_ia(
                contents=prompt_schema,
                task_tier=TIER_CAMADA_2_FLASH,
                system_instruction=PROMPT_SISTEMA_FLASHCARD_JSON_V6,
                response_mime_type="application/json",
                zero_thinking=True,
                timeout_ms=25_000,
                api_key=api_key,
                modelo_override=modelo or None,
            )
            raw_schema = re.sub(r"^```(?:json)?\s*|\s*```$", "", (resp_schema.text or "{}").strip(), flags=re.I)
            obj = json.loads(raw_schema)
            if isinstance(obj, dict) and isinstance(obj.get("schema_updates"), dict):
                res = srs_engine.aplicar_patch_card({"frente": frente, "verso": verso, "_schema": card_schema}, obj)
                if res.get("frente") and res.get("verso"):
                    return (res["frente"], res["verso"])
        except Exception:
            pass
    bloco_alvo = (
        f"TRECHO EXATO SELECIONADO PELO ALUNO COM O MOUSE (O ERRO / PONTO A ALTERAR ESTÁ EXCLUSIVAMENTE AQUI):\n"
        f">>> {trecho_alvo.strip()} <<<\n\n"
        f"REGRA EXTRA DE ALVO EXATO: localize esse trecho específico na Frente ou no Verso e aplique o ajuste APENAS nele, mantendo todos os demais blocos e tópicos idênticos.\n\n"
        if (trecho_alvo or "").strip()
        else ""
    )
    prompt = f"""{bloco_alvo}INSTRUÇÃO CIRÚRGICA DO ALUNO (ALTERE APENAS ISTO):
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
    """Recicla/otimiza 1 card usando livremente o Arsenal Visual da Skill Flashcard V4 (HTML inline direto)."""
    frente_plana = texto_plano_card(card_original.get("frente", ""))
    verso_plano = texto_plano_card(card_original.get("verso", ""))
    tem_tabela_orig = "<table" in (card_original.get("verso", "") or "").lower()

    if "Cloze" in modo:
        instrucao_modo = "MODO CONVERSÃO CLOZE → BÁSICO V4: Converta o Cloze em pergunta clínica ativa na Frente e Verso V4 limpo em HTML inline."
    elif "Compactar" in modo:
        instrucao_modo = "MODO COMPACTAÇÃO ESTRATÉGICA V4: Elimine textão mantendo 100% da precisão clínica em 1 a 3 módulos visuais adaptativos do Arsenal V4."
    elif "Enriquecer" in modo and "Compactar" not in modo:
        instrucao_modo = "MODO ENRIQUECIMENTO ESTRATÉGICO V4: Enriqueça o verso raso escolhendo os melhores módulos do Arsenal Visual V4 (ex.: Fluxograma Causal, Conduta em Passos, Cards Lado a Lado, Tabela ou Pegadinha Estruturada)."
    else:
        instrucao_modo = "MODO ADAPTATIVO V4: Identifique o tipo pedagógico deste card (1 a 6) e monte o layout visual V4 mais didático e escaneável em 3s — NÃO use um template engessado!"

    deck_orig = str(card_original.get("deck") or card_original.get("origem") or "").strip()
    tags_orig = ", ".join(card_original.get("tags") or []) if isinstance(card_original.get("tags"), list) else ""
    nota_tabela = (
        "\n⚠️ O card original JÁ POSSUI tabela comparativa: preserve os cenários irmãos em uma Tabela Limpa V4 ou Cards Lado a Lado.\n"
        if tem_tabela_orig
        else ""
    )

    prompt = f"""{instrucao_modo}{nota_tabela}
{f'INSTRUÇÃO EXTRA DO ALUNO: {foco_extra}' if foco_extra.strip() else ''}
{f'BARALHO / ÁREA DO CARD: {deck_orig}' if deck_orig else ''}
{f'TAGS DO CARD: {tags_orig}' if tags_orig else ''}

REGRAS CRÍTICAS DESTA RECICLAGEM (SKILL FLASHCARD V4):
1. Preserve 100% dos critérios numéricos, doses, fármacos, classificações e referências citadas (`Ref:`, diretriz, manual) do card original.
2. Escolha LIVREMENTE de 1 a 3 módulos visuais do Arsenal V4 que melhor ensinem este conteúdo (ex.: Cards Lado a Lado, Fluxograma Laranja, Conduta Verde, Tabela Limpa, Quadro de Pegadinha Estruturado com 2 subcards, Chips numerados para tríades, Mnemônico Roxo) + Rodapé discreto.
3. NÃO invente referências falsas, NÃO use Cloze, NÃO use Markdown (`**`) e NÃO use `;` fora de `style="..."`.

CARD ORIGINAL A OTIMIZAR:
- FRENTE ({len(frente_plana)} chars): {frente_plana[:1000]}
- VERSO COMPLETO ({len(verso_plano)} chars): {verso_plano[:3500]}

Retorne EXATAMENTE 1 linha no formato oficial da Skill V4: `FRENTE_HTML | VERSO_HTML` (sem texto fora do card e sem quebras de linha)."""

    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_FLASHCARD_V6,
        zero_thinking=True,
        timeout_ms=30_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    gc = _parsear_card_unico_v5(resp.text if resp else "", "Otimizado_V4", "Flashcard V4 IA")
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


def enriquecer_card_cirurgico_ia(
    api_key: str,
    card_original: dict,
    objetivo: str = "pegadinha",
    foco_extra: str = "",
    modelo: str = "",
) -> dict | None:
    """Formata em Python (0ms) e usa IA apenas para anexar 1 módulo extra (pegadinha/tabela/fluxograma)."""
    base = srs_engine.reciclar_card_deterministico(card_original)
    f_plana = texto_plano_card(base.get("frente", ""))
    v_plano = texto_plano_card(base.get("verso", ""))
    prompt = (
        f"Crie APENAS 1 módulo visual complementar de alto rendimento (tipo: pegadinha, pegadinha_contraste, fluxograma, tabela ou conduta) "
        f"para enriquecer o flashcard abaixo sem repetir o que já está escrito.\n"
        f"OBJETIVO: {objetivo} {f'| EXTRA: {foco_extra}' if foco_extra.strip() else ''}\n"
        f"FRENTE: {f_plana[:600]}\nVERSO ATUAL: {v_plano[:1500]}\n"
        f'Retorne EXCLUSIVAMENTE JSON: {{"modulo": {{"tipo": "...", ...}}}}'
    )
    resp = executar_chamada_ia(
        contents=prompt,
        task_tier=TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_FLASHCARD_JSON_V6,
        response_mime_type="application/json",
        zero_thinking=True,
        timeout_ms=25_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    try:
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (resp.text or "{}").strip(), flags=re.I)
        obj = json.loads(raw)
        mod = obj.get("modulo") if isinstance(obj, dict) else None
        if isinstance(mod, dict) and mod.get("tipo"):
            return srs_engine.aplicar_patch_card(base, {"add_modulo": mod})
    except Exception:
        pass
    return base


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

PARTE 2 (EXATAMENTE 5 flashcards médicos seguindo a **Skill Flashcard V4** em HTML inline cobrindo APENAS as lacunas críticas acima, 1 card por linha no formato `FRENTE_HTML | VERSO_HTML`. Varie os componentes visuais do Arsenal V4 conforme o tipo de cada card, frente atômica com 1 pergunta clara e verso legível em 3 segundos):"""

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
    modelo: str = MODELO_IA_PADRAO,
    contexto_extra: str = "",
) -> Iterator[str]:
    """
    Camada 3 (Pro/Hydrogen, temp=0.4): Chat Preceptor RAG completo (Anki + Notion + Apostilas + Erros + Notas)
    com janela deslizante estrita das últimas 6 mensagens e system_instruction 100% estático.
    """
    contexto_cards = "\n".join(
        f"[Card {i+1}] Frente: {texto_plano_card(c.get('frente', ''))[:200]} | Verso: {texto_plano_card(c.get('verso', ''))[:220]}"
        for i, c in enumerate(cards_relacionados[:15])
    ) or "(Nenhum card diretamente relacionado encontrado no acervo.)"

    janela_6 = (historico or [])[-6:]
    hist_txt = "\n".join(
        f"{'Aluno' if m.get('role') == 'user' else 'Preceptor'}: {str(m.get('content', ''))[:500]}"
        for m in janela_6
    )

    bloco_extra = f"\nMATERIAIS PESSOAIS DO ALUNO (NOTION, APOSTILAS, ERROS & NOTAS):\n{contexto_extra[:14000]}\n" if contexto_extra.strip() else ""

    prompt = f"""MODO: Tutor Interativo (RAG Completo sobre Acervo Pessoal do Aluno).

CARDS DO ACERVO ANKI RELACIONADOS:
{contexto_cards}
{bloco_extra}
HISTÓRICO RECENTE (ÚLTIMAS 6 MENSAGENS):
{hist_txt or '(Início da conversa)'}

PERGUNTA ATUAL DO ALUNO:
{pergunta}"""

    yield from executar_chamada_ia_stream(
        contents=prompt,
        task_tier=TIER_CAMADA_3_PRO,
        system_instruction=SYSTEM_PRECEPTOR_CLINICO_PROFUNDO,
        timeout_ms=30_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )


def chat_preceptor_acervo_ia(
    api_key: str,
    pergunta: str,
    cards_relacionados: list[dict],
    historico: list[dict],
    modelo: str = "",
    contexto_extra: str = "",
) -> str:
    """Wrapper síncrono retrocompatível para Chat Preceptor RAG."""
    return "".join(
        chat_preceptor_stream_ia(
            api_key, pergunta, cards_relacionados, historico, modelo=modelo, contexto_extra=contexto_extra
        )
    ).strip()
