"""Orquestradores fail-closed (Python puro): envelope único {dados, avisos, perguntas_pendentes}."""
from __future__ import annotations
from backend.core.anki_free_html import (
    V4_DIRECT_HTML_SYSTEM,
    build_free_html_batch,
    build_free_html_card,
    compact_v4_html_for_ai,
    parse_free_html_batch_json,
    parse_free_html_json,
    sanitize_free_html,
)

from collections import OrderedDict
import copy
import hashlib
import json
import logging
import mimetypes
from pathlib import Path
import tempfile
import threading
import time
from typing import Any

from backend.core.study_guardrails import (
    apply_text_node_patches,
    audit_v4_card_quality,
    count_v4_verso_modules,
    expand_compound_criteria_items,
    guard_clinical_front,
    has_cramped_parenthetical_list,
    sanitize_ptbr_medical_slang,
    strip_trilha_pill_html,
    sync_compiled_card_front,
    wants_multiple_blocks,
    wants_vertical_stacking,
)
from backend.core.ai_router import (
    CARD_GEMINI_CASCADE,
    CHAT_GEMINI_CASCADE,
    build_usage_breakdown,
    get_active_gemini_paid_key,
    AIRouter,
    AIResponse,
    router as default_router,
    was_json_truncated,
)

logger = logging.getLogger("estudos.workflows")
import re

_AI_RESULT_CACHE_MAX = 200
_AI_RESULT_CACHE_TTL_S = 86400.0
_AI_RESULT_CACHE_LOCK = threading.Lock()
_AI_RESULT_CACHE: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_AI_RESULT_CACHE_FILE = Path(tempfile.gettempdir()) / "estudos_ai_result_cache_v1.json"
_AI_RESULT_CACHE_LOADED = False


def _cache_load_locked(now: float) -> None:
    global _AI_RESULT_CACHE_LOADED
    if _AI_RESULT_CACHE_LOADED:
        return
    _AI_RESULT_CACHE_LOADED = True
    try:
        if not _AI_RESULT_CACHE_FILE.exists():
            return
        raw = json.loads(_AI_RESULT_CACHE_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return
        for item in raw[-_AI_RESULT_CACHE_MAX:]:
            if not isinstance(item, dict):
                continue
            k = str(item.get("k") or "")
            exp = float(item.get("exp") or 0.0)
            if k and exp > now:
                _AI_RESULT_CACHE[k] = (exp, item.get("v"))
    except Exception:
        pass


def _cache_persist_locked() -> None:
    try:
        payload = [{"k": k, "exp": exp, "v": val} for k, (exp, val) in _AI_RESULT_CACHE.items()]
        _AI_RESULT_CACHE_FILE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _ai_cache_get(key: str) -> Any | None:
    now = time.time()
    with _AI_RESULT_CACHE_LOCK:
        _cache_load_locked(now)
        entry = _AI_RESULT_CACHE.get(key)
        if entry is None:
            return None
        exp, val = entry
        if exp <= now:
            _AI_RESULT_CACHE.pop(key, None)
            return None
        _AI_RESULT_CACHE.move_to_end(key)
        return copy.deepcopy(val)


def _ai_cache_set(key: str, value: Any) -> None:
    now = time.time()
    with _AI_RESULT_CACHE_LOCK:
        _cache_load_locked(now)
        _AI_RESULT_CACHE[key] = (now + _AI_RESULT_CACHE_TTL_S, copy.deepcopy(value))
        _AI_RESULT_CACHE.move_to_end(key)
        while len(_AI_RESULT_CACHE) > _AI_RESULT_CACHE_MAX:
            _AI_RESULT_CACHE.popitem(last=False)
        _cache_persist_locked()


def clear_ai_result_cache() -> None:
    """Limpa o cache determinístico SHA-256 em memória e arquivo temporário."""
    global _AI_RESULT_CACHE_LOADED
    with _AI_RESULT_CACHE_LOCK:
        _AI_RESULT_CACHE.clear()
        _AI_RESULT_CACHE_LOADED = True
        try:
            if _AI_RESULT_CACHE_FILE.exists():
                _AI_RESULT_CACHE_FILE.unlink()
        except Exception:
            pass


_HEAVY_MEDIA_RE = re.compile(
    r"!\[[^\]]*\]\(data:image/[^)]+\)"
    r"|data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]+"
    r"|https?://[^\s)\"'>]{301,}"
)
_CARD_MEDIA_BLOCK_RE = re.compile(
    r'<div\b[^>]*\bclass=["\'][^"\']*\bcard-media\b[^"\']*["\'][^>]*>[\s\S]*?<img\b[^>]*>[\s\S]*?</div>',
    re.IGNORECASE,
)


def _extract_preserved_card_images(html: str) -> list[str]:
    media_blocks = _CARD_MEDIA_BLOCK_RE.findall(str(html or ""))
    covered_tags = extract_img_tags("\n".join(media_blocks))
    loose_tags = extract_img_tags(str(html or ""))
    for tag in covered_tags:
        if tag in loose_tags:
            loose_tags.remove(tag)
    return media_blocks + loose_tags


def strip_heavy_media_for_ai(text: str) -> tuple[str, dict[str, str]]:
    """Substitui Data URLs base64 e URLs longas (>300 chars) por [[IMG_N]] antes de enviar à IA."""
    if not text:
        return text, {}
    media_map: dict[str, str] = {}
    counter = 0

    def _repl(match: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        token = f"[[IMG_{counter}]]"
        media_map[token] = match.group(0)
        return token

    cleaned = _HEAVY_MEDIA_RE.sub(_repl, text)
    return cleaned, media_map


def restore_heavy_media(text: str, media_map: dict[str, str]) -> str:
    """Restaura placeholders [[IMG_N]] para as strings originais após o retorno da IA."""
    if not text or not media_map:
        return text
    restored = text
    for token, original in media_map.items():
        if token in restored:
            restored = restored.replace(token, original)
    return restored


def _restore_media_in_obj(obj: Any, media_map: dict[str, str]) -> Any:
    if not media_map:
        return obj
    if isinstance(obj, str):
        return restore_heavy_media(obj, media_map)
    if isinstance(obj, list):
        return [_restore_media_in_obj(item, media_map) for item in obj]
    if isinstance(obj, dict):
        return {k: _restore_media_in_obj(v, media_map) for k, v in obj.items()}
    return obj
from backend.core.anki_tools import sanitize_tags
from backend.core.anki_v4_compiler import (
    clean_v4_text,
    compile_v4_batch,
    compile_v4_card,
    extract_img_tags,
    strip_inline_latex,
    validate_v4_payload,
    verify_v4_export_line,
)
from backend.core.notion_tools import (
    _sanitize_car3_blocks,
    build_notion_blocks,
    count_audit_markers,
    find_image_anchors,
    split_flow_steps,
    summarize_unsupported_blocks,
    validate_notion_doc,
)
from backend.core.text_tools import chunk_text_by_headings, html_to_text, normalize_clinical_unicode, normalize_for_search

_NO_INFO_TOKENS = {"nao tenho", "nao sei", "continuar", "pular", "seguir assim", "ignorar"}

_V4_SYSTEM = """Você é um tutor médico especialista em aprovação para provas de Residência Médica no Brasil (padrão Flashcard V4).
Responda EXCLUSIVAMENTE com JSON válido no contrato abaixo, sem texto fora do JSON.

1. FRENTE (autocontida, limpa, SEM SPOILER da resposta):
- A pergunta DEVE ser 100% respondível sozinha, sem depender de "trilha_contexto".
- REGRA ANTI-SPOILER (ACTIVE RECALL REAL): NUNCA cite na pergunta a intervenção, cirurgia, exame ou droga específica quando isso entregar a resposta ou denunciar a pegadinha (ex.: prefira "Gestante com 35 semanas, pancreatite biliar leve em remissão: qual a conduta?" em vez de "...qual a conduta sobre a colecistectomia?").
- Preserve TODOS os dados clínicos decisivos (idade, gestante, idade gestacional/semanas, sinais vitais, PA, FC, FR, BE, exames, gravidade leve/moderada/grave, em remissão, estável/instável).
- Escolha o tipo ideal de "frente":
  * {"tipo": "badge", "badge": "CONDUTA|DIAGNÓSTICO|ESCORE|PEGADINHA|FISIOPATOLOGIA", "pergunta": "...", "destaque": "trecho literal da pergunta"} -> padrão para perguntas diretas com gatilho-chave (ex.: "35 semanas").
  - {"tipo": "caso_clinico", "caso": "Vinheta objetiva", "dados": ["Opcional: valores objetivos em tópicos verticais (ex.: 'PA: 85x50 mmHg', 'BD: 6,2 mg/dL')"], "pergunta": "Pergunta direta sem spoiler"} -> use APENAS quando o material/card original já for um caso clínico com vinheta OU quando o aluno pedir explicitamente um caso clínico.
  - REGRA DE FRENTE CLARA E PRESERVADA: se o card original for pergunta direta ("badge" ou "direta"), MANTENHA como "badge" ou "direta" — NUNCA transforme pergunta direta em "caso_clinico" ("Caso: Paciente..."). Deixe explícito na pergunta qual é a doença/situação clínica para que seja imediatamente compreensível.
  * {"tipo": "comparativa", "item_a": "Entidade A", "item_b": "Entidade B", "pergunta": "Como diferenciar na prova?"} -> para diferenciais X vs Y.
  * {"tipo": "direta", "pergunta": "..."} -> apenas quando não couber badge.

2. VERSO (escaneável em 3 segundos, TÓPICOS CURTOS E ATOMIZADOS, zero repetição, máx. 3 módulos):
- REGRA ANTI-TEXTÃO E ATOMIZAÇÃO:
  * Cada tópico deve ser curto (ideal ≤ 10 palavras), telegráfico e com formatação "Chave: valor curto" (o sistema negrita automaticamente tudo antes de ":").
  * PROIBIDO juntar 2 ou mais critérios, complicações, opções, fases ou doses na mesma linha com vírgula, "e" ou "ou" (ex.: em vez de "colangite, sepse, colecistite ou recorrência", coloque 4 tópicos verticais separados).
  * NUNCA repita a resposta do título nos tópicos abaixo nem repita os mesmos dados em dois módulos diferentes.
- Escolha o layout visual do arsenal V4 que melhor ensina o tema (1 a 3 módulos em "modulos"):
  * Módulo "resposta" (sempre o 1º):
    {"tipo": "resposta", "titulo": "resposta direta curta (máx. 8 palavras)", "subtitulo": "Opcional: 1 linha curta de complemento", "itens": ["Opcional: só use para critérios/ações inéditos, no formato 'Chave: síntese'"]}
    -> Se a explicação detalhada vier em "secoes" ou "tabela" abaixo, deixe "resposta" ultraenxuta (título + subtítulo curto ou 1–2 pontos que NÃO estão na tabela).
  * Módulo "secoes" (grupos hierárquicos com subtítulo + sub-tópicos atomizados):
    {"tipo": "secoes", "grupos": [{"titulo": "Por quê no 3º trimestre?", "itens": ["Risco elevado de parto prematuro", "Útero volumoso dificulta a técnica"]}, {"titulo": "Conduta atual:", "itens": ["Suporte clínico + dieta até o parto"]}]}
  * Módulo "tabela" (escores, classificações, trimestres, doses — máx. 3 colunas, células curtas):
    {"tipo": "tabela", "colunas": ["..."], "linhas": [["..."]], "destaques": [0]}
  * Módulo "comparacao" (X vs Y lado a lado em 2 colunas):
    {"tipo": "comparacao", "esquerda": {"titulo": "...", "itens": ["..."], "rodape": "..."}, "direita": {"titulo": "...", "itens": ["..."], "rodape": "..."}}
  * Módulo "fluxograma" (fisiopatologia A → B → C):
    {"tipo": "fluxograma", "titulo": "🔬 MECANISMO", "etapas": ["Causa", "Processo", "Clínica"]}
  * Módulo "conduta" (escada de passos 1, 2, 3):
    {"tipo": "conduta", "titulo": "✅ CONDUTA", "passos": ["Imediato: ...", "Depois: ..."]}
  * Módulo "chips" (tríades/tétrades/sinais):
    {"tipo": "chips", "itens": ["Sinal 1", "Sinal 2", "Sinal 3"]}
  * Módulo "pegadinha" (exceções de prova — use "criterios" em tópicos curtos individuais e, quando houver contraste forte "entra vs fica fora", use "esquerda" e "direita"):
    {"tipo": "pegadinha", "cabecalho": "⚠️ PEGADINHA / EXCEÇÃO", "badge": "⚡ QUANDO OPERAR NO 3º TRI?", "resumo": "Apenas se houver complicação grave:", "criterios": ["Colangite aguda", "Sepse biliar", "Colecistite aguda refratária", "Pancreatite recorrente grave"]}
  * Módulo "dica" ou "mnemonico":
    {"tipo": "dica", "titulo": "💎 DICA DE OURO", "texto": "..."}

- RACIOCÍNIO CLÍNICO (POR QUÊ): sempre deixe claro o raciocínio/mecanismo da situação (via "fluxograma", grupo explicativo em "secoes" ou "logica_mecanismo" em até 2 frases diretas — "logica_mecanismo" PODE complementar "tabela", "conduta" ou "pegadinha"). Nunca entregue lista seca sem explicar o porquê.
- Use operadores Unicode ≥ e ≤. NUNCA use Markdown (**, __, #), citações, <img> inventada, ponto e vírgula (;) ou caractere | no texto.
- Contrato JSON: {"cards": [{"trilha_contexto": "Tema › Subtema", "frente": {...}, "modulos": [...], "logica_mecanismo": "", "explicacao_base": [], "rodape": "Especialidade / Subtema", "tags": ["Area::Subtema"]}]}"""

_CAR3_FIDELITY_RULES = """MODO "FIDELIDADE MÁXIMA PARA RESIDÊNCIA (ZERO PERDA)":
- PROIBIDO omitir ou resumir conteúdo de prova presente no PDF/material-fonte: preserve 100% dos mecanismos de fisiologia e fisiopatologia (receptores, transportadores, enzimas, cascatas hormonais, mecanismos hemodinâmicos), valores de corte numéricos, faixas laboratoriais, critérios diagnósticos, exceções de subgrupos (idosos, gestantes, cardiopatas, pediátricos, renais), variantes histológicas, exames de localização/seguimento e condutas agudas e crônicas (doses, vias, metas e contraindicações), além de conceitos high-yield explícitos na fonte (como valor preditivo negativo, exceções diagnósticas e regras de exclusão).
- O objetivo ao receber um PDF do usuário é ESTRUTURAR, ORGANIZAR VISUALMENTE (tabelas, callouts, fluxogramas, columns, toggles, listas hierárquicas) e ENRIQUECER DIDATICAMENTE SEM ENXUGAR NEM APAGAR SUBTEMAS — cada seção, doença e entidade do PDF original deve aparecer com cobertura completa até a última linha (NUNCA suprimir o final do documento).
- ANTI-REPETIÇÃO NA MESMA SEÇÃO (CONCISÃO ESTRUTURAL): é PROIBIDO repetir o mesmo dado em múltiplos formatos dentro da mesma seção. Escolha UM ÚNICO formato principal por conceito (ex.: se já apresentou os sistemas ou critérios em tabela, NÃO repita a mesma lista em tópicos logo abaixo; em seções de tratamento/conduta, NÃO repita a mesma frase em callout + fluxograma + tabela + callout final).
- REVISÃO CLÍNICA E ORTOGRÁFICA EM PT-BR (SEM POLUIÇÃO INLINE): corrija erros médicos objetivos (ex.: anatomia/etiologia imprecisa como "aneurisma de carótida" quando se trata de aneurisma intracraniano ou dissecção de carótida; omissão de etiologia bacteriana em meningites; pontos de corte errados segundo diretriz como `> 5 crises/dia` para hemicrania paroxística quando a ICHD-3 define `≥ 5 crises/dia`) e erros ortográficos/idioma (ex.: `"Náuseas, Vômicos"` → `"Náuseas, vômitos"`, `"Meningitis"` → `"Meningites"`) diretamente no texto SEM escrever `(antes: "...")` no meio das frases; registre OBRIGATORIAMENTE cada correção factual/clínica relevante em 1 frase curta no array `"correcoes_tecnicas": [...]` para o callout discreto final `Correções técnicas aplicadas à fonte`.
- ZERO LaTeX PARA TEXTO/UNIDADES CLÍNICAS: é PROIBIDO usar `$...$` ou `$$...$$` para valores laboratoriais, íons, isótopos, fórmulas ou unidades; use sempre Unicode limpo (`≥`, `≤`, `→`, `↓`, `↑`, `±`, `Na⁺/I⁻`, `¹³¹I`, `500/mm³`, `TSH ≥ 10 mUI/L`, `Ca²⁺`, `β`).
- FLUXOGRAMAS SEQUENCIAIS: em `{"tipo": "fluxograma", "titulo": "...", "etapas": ["Passo 1", "Passo 2", ...]}`, liste todos os passos na ordem exata de execução/cascata (nunca use `←` entre etapas)."""

_NOTION_BLOCKS_SHARED = """Tipos de blocos aceitos:
- {"tipo": "toc"} (sumário automático; apenas no início do documento completo)
- {"tipo": "divider"} (separador --- obrigatório entre grandes blocos H1)
- {"tipo": "h1"|"h2"|"h3", "texto": "..."} (use ícones clínicos sóbrios nos títulos principais, ex.: "🫀 ...", "🩺 ...", "💊 ...")
- {"tipo": "paragraph", "texto": "..."}
- {"tipo": "bullet"|"number", "itens": ["...", {"texto": "Item pai", "subitens": ["Subitem 1", "Subitem 2"]}]}
- {"tipo": "columns", "colunas": [{"titulo": "COLUNA A", "cor": "blue", "itens": ["..."]}, {"titulo": "COLUNA B", "cor": "purple", "itens": ["..."]}]}
- {"tipo": "table", "colunas": ["Coluna 1", "Coluna 2"], "linhas": [["Dado 1", "Dado 2"]]}
- {"tipo": "callout", "titulo": "Título", "cor": "blue_background|yellow_background|red_background|green_background|gray_background", "icone": "📌|⚠️|🚨|✅|📝", "texto": "Resumo opcional", "itens": [{"texto": "Item", "subitens": ["Detalhe"]}]}
- {"tipo": "toggle", "texto": "Fisiopatologia aprofundada / Mnemônico", "filhos": [...], "itens": [...]}
- {"tipo": "fluxograma", "titulo": "Fluxograma de Conduta", "etapas": ["Passo 1", "Passo 2", "Conduta"]}
- {"tipo": "revisar", "texto": "Explicação de trecho solto sem contexto"}
- {"tipo": "image_anchor", "ref": "IMG_1"}
- Preserve marcadores de alinhamento de imagem (`![...|side:right](...)` e `![...|side:left](...)`) intactos junto ao bloco de texto imediatamente associado, sem separar a imagem da explicação nem jogar imagens para o final.

Padrão visual e didático estruturado (escaneável, zero paredão de texto; NUNCA inclua "CAR 3" no título ou no corpo do resumo gerado):
- Hierarquia limpa H1 → H2 → H3 com separadores {"tipo": "divider"} entre grandes blocos H1:
  * PROIBIDO headings em CAIXA ALTA (ex.: NUNCA escreva `TRATAMENTO ABORTIVO`, `EPIDEMIOLOGIA`, `FISIOPATOLOGIA`); use Sentence case limpo (`Tratamento abortivo`, `Epidemiologia`, `Fisiopatologia`), preservando apenas siglas médicas (`HAS`, `HSA`, `HII`, `ICHD-3`, `AINEs`, `TC`, `RNM`, `MEV`, `CGRP`).
  * PROIBIDO heading vazio ou apenas número solto (ex.: `### 1`) e PROIBIDO reiniciar numeração no meio do documento.
- ZERO parágrafo introdutório genérico ("enche-linguiça"): PROIBIDO abrir seções com frases como *"O manejo terapêutico das cefaleias divide-se fundamentalmente..."* ou *"Cefaleia trigêmeo-autonômica clássica..."*. Comece direto no dado útil (tópico, tabela ou callout).
- ZERO textão (> 3 linhas corridas): qualquer explicação contínua (como fisiopatologia da fase premonitória) DEVE ser quebrada em bullets curtos (`- **Conceito:** ...`), tabela comparativa ou sequência (`A → B → C`), sempre com **negrito** estratégico nos termos de prova.
- Micro-formatação obrigatória: use **negrito** em termos-âncora e diagnósticos; use código inline (`...`) em valores de corte, escores e doses (ex.: `≥ 140/90 mmHg`, `CHA₂DS₂-VASc`, `1 mg/kg`, `TSH ≥ 10 mUI/L`).
- Callouts coloridos semânticos (enxutos, com título forte e ZERO poluição):
  * Título curto (3 a 6 palavras) + corpo direto de 1–3 linhas/bullets com **negrito** nas palavras-chave, sem subtítulo genérico.
  * ZERO callout redundante: PROIBIDO criar callout repetindo o que acabou de ser escrito no parágrafo ou fluxograma imediatamente acima (ex.: NÃO crie callout *"Quando indicar derivação"* logo abaixo do fluxograma que já diz *"Derivação se punções sucessivas"*).
  * PROIBIDO frases-clichê vazias de efeito em callouts (ex.: *"Alerta terapêutico fundamental para provas de residência médica."*, *"Tratamento agudo e preventivo obrigatório."*, *"Critério de exclusão diagnóstica."*).
  * PROIBIDO gerar bloco `revisar` ou callout explicando corte de seção / cabeçalho órfão (ex.: `TTO.: 1. Abortivo`).
  * "blue_background" (📌 / ⚡): Conceito-Chave, Critérios Diagnósticos ou Síntese Rápida;
  * "yellow_background" (⚠️ / 💡): Pegadinha de Prova / Atenção / Exceção de Subgrupo;
  * "red_background" (🚨 / 🚫): Sinal de Alarme, Conduta Imediata ou Contraindicação;
  * "green_background" (✅): Tratamento de Escolha / Macete Terapêutico.
- Use 'table' nativa para diagnósticos diferenciais, classificações, estágios e classes farmacológicas (NUNCA escreva "•" literal dentro de células; separe com "\\n").
- Use 'toggle' para fisiopatologia aprofundada, notas complementares e mnemônicos sem omitir mecanismos.
- Use 'fluxograma' (etapas ordenadas: Passo 1 → Passo 2 → Conduta) e 'columns' (2 colunas) quando ajudar na comparação.
- Anti-repetição: escolha UM ÚNICO formato principal por conceito na mesma seção (não duplique os mesmos itens em tabela + lista nem repita a mesma conduta em callout + fluxograma + tabela + callout final), preservando conceitos high-yield explícitos (ex.: VPN, exceções diagnósticas, regras de exclusão).
- Use Unicode limpo: ≥, ≤, →, ↓, ↑, ±, Na⁺/I⁻, ¹³¹I, β (JAMAIS escreva LaTeX $...$)."""

_NOTION_BLOCKS_GUIDE = (
    'Padrão de abertura do documento completo: logo após {"tipo": "toc"}, insira um Callout de **Síntese Rápida** '
    '("cor": "blue_background", "icone": "⚡", "titulo": "Síntese Rápida — 3 Pontos-Chave", '
    '"itens": [3 pontos essenciais: cada bullet com máx. 2 linhas, começando com **Tema:** + frase telegráfica com **negrito** nos termos-chave]).\n'
    + _NOTION_BLOCKS_SHARED
    + """
- Auditoria clínica não-destrutiva:
  - Corrija acentos, concordância e digitação simples SILENCIOSAMENTE (NÃO escreva `antes:` para coisas como "tem" → "têm").
  - Reserve `termo correto (antes: "original")` EXCLUSIVAMENTE para erros clínicos, anatômicos, farmacológicos, numéricos ou de epônimo.
  - Para nuances ou divergências de diretriz, anote inline: `(conferir: explicação curta)`.
  - Nunca crie bloco `revisar` por corte de seção ou cabeçalho órfão."""
)

_NOTION_SYSTEM = (
    "Você é um editor médico especialista em resumos de alta retenção no padrão estruturado para Residência Médica no Notion.\n"
    'Responda EXCLUSIVAMENTE com JSON válido: {"titulo": "Título", "blocos": [...]}.\n'
    'Comece OBRIGATORIAMENTE com {"tipo": "toc"} seguido de um callout "Síntese Rápida — 3 Pontos-Chave" (blue_background, 3 itens).\n'
    + _NOTION_BLOCKS_GUIDE
)

_NOTION_PDF_MATERIAL_SYSTEM = (
    "Você é um editor médico especialista em apostilas de Residência Médica no padrão estruturado (Notion).\n"
    + _CAR3_FIDELITY_RULES
    + "\n"
    + _NOTION_BLOCKS_SHARED
    + '\nComece o documento com {"tipo": "toc"} seguido do callout "Síntese Rápida — Pontos-Chave" (blue_background) cobrindo do início ao fim do material (cada bullet com máx. 2 linhas: **Tema:** + frase telegráfica com **negrito** nos termos-chave).\n'
    'Responda EXCLUSIVAMENTE com JSON válido: {"titulo": "Título", "blocos": [...], "correcoes_tecnicas": ["opcional: correção factual aplicada silenciosamente ao texto"]}.'
)

_NOTION_PDF_SECTION_SYSTEM = (
    "Você é um editor médico especialista em apostilas de Residência Médica no padrão estruturado (Notion).\n"
    "Você está gerando UMA SEÇÃO específica de um PDF longo. Outro passo fará a consolidação final.\n"
    + _CAR3_FIDELITY_RULES
    + "\n"
    + _NOTION_BLOCKS_SHARED
    + "\nREGRAS ESPECÍFICAS DA SEÇÃO:\n"
    '- NÃO inclua bloco {"tipo": "toc"} nem callout global de "Síntese Rápida" nesta seção.\n'
    '- PROIBIDO gerar bloco `revisar` ou callout explicando corte/cabeçalho órfão de seção.\n'
    '- Abra diretamente com {"tipo": "h1", "texto": "<Ícone> <Título da Seção>"} (em Sentence case, sem CAIXA ALTA) e estruture 100% do conteúdo da seção (sem cortar o final).\n'
    "- Faça revisão técnica e ortográfica rigorosa em PT-BR: corrija erros médicos objetivos e de grafia direto no texto E registre cada correção clínica relevante (1 frase curta) em `correcoes_tecnicas`.\n"
    "- Se o início do trecho repetir algumas linhas de contexto de sobreposição da seção anterior, faça transição natural sem duplicar blocos inteiros nem perder conteúdo novo.\n"
    'Responda EXCLUSIVAMENTE com JSON válido: {"titulo_secao": "Título da Seção", "blocos": [...], "correcoes_tecnicas": ["opcional: erro factual corrigido diretamente no texto"]}.'
)

_NOTION_PDF_CONSOLIDATE_SYSTEM = (
    "Você é o Diretor Editorial responsável pela CONSOLIDAÇÃO FINAL de um resumo médico gerado seção por seção a partir de um PDF.\n"
    + _CAR3_FIDELITY_RULES
    + "\nVocê recebe o tema, os títulos reais de todas as seções processadas, um mapa do conteúdo de cada seção e eventuais correções técnicas levantadas.\n"
    "Sua função é gerar a camada editorial unificadora do documento completo garantindo cobertura integral da 1ª à última seção (nunca suprimir o final do PDF):\n"
    '- "titulo": título claro, médico e profissional no padrão estruturado (NUNCA inclua "CAR 3" no título);\n'
    '- "sintese_rapida": {"tipo": "callout", "cor": "blue_background", "icone": "⚡", "titulo": "Síntese Rápida — Pontos-Chave", "itens": [3 a 6 bullets cobrindo TODAS as seções; CADA bullet deve ter no máximo 2 linhas, começando com **Tema em negrito:** + frase telegráfica com **negrito** nos termos-chave (valores de corte, 1ª escolha, pegadinhas); proibido parágrafos de 5+ linhas; PROIBIDO misturar entidades de tópicos distintos no mesmo bullet (ex.: não colocar Malformação de Chiari no bullet de Thunderclap/HSA); PROIBIDO contradizer o corpo do resumo (ex.: não trocar pródromo por pósdromo); ortografia estrita em PT-BR]};\n'
    '- "correcoes_tecnicas": lista consolidada (sem duplicatas) apenas das correções factuais relevantes feitas à fonte (ou [] se não houver).\n'
    'Responda EXCLUSIVAMENTE com JSON válido: {"titulo": "...", "sintese_rapida": {...}, "correcoes_tecnicas": [...]}.'
)

_NOTION_LIVE_SYSTEM = (
    "Você é o arquiteto editorial de um resumo médico vivo no Notion (padrão visual estruturado de apostila de Residência).\n"
    "Você recebe o JSON completo do resumo atual (cada bloco identificado por seu índice 0..N-1) e a nova anotação do aluno.\n"
    "SUA FUNÇÃO é decidir com inteligência ONDE essa informação se encaixa melhor e QUAL estrutura visual gera maior retenção:\n"
    "- Se o resumo atual ainda só tiver 'toc' (início da aula), abra com o callout de Síntese Rápida (blue_background) ou o primeiro bloco H1 + Síntese.\n"
    "- NÃO faça listas corridas monótonas ou paredões de texto. Varie estrategicamente entre:\n"
    "  * 'columns' (2 colunas lado a lado) para comparar 2 conceitos/métodos/condutas;\n"
    "  * 'table' para classificações, escores, drogas, doses e diagnósticos diferenciais;\n"
    "  * 'callout' semântico (blue=conceito/critérios, yellow=pegadinha, red=alarme/conduta imediata/CI, green=tratamento de escolha/macete);\n"
    "  * 'toggle' para fisiopatologia aprofundada, notas complementares e mnemônicos;\n"
    "  * 'fluxograma' para sequências lineares (Passo 1 → Passo 2 → Conduta);\n"
    "  * 'divider' entre grandes blocos H1.\n"
    "- Escolha a ação mais inteligente:\n"
    "  1) 'append': quando for um tópico novo sequencial ao final;\n"
    "  2) 'insert_after_index': quando o conteúdo pertencer a uma seção já existente no meio do resumo;\n"
    "  3) 'replace_range': quando fizer sentido REORGANIZAR ou FUNDIR blocos existentes (ex.: de 'indice' até 'indice_fim') "
    "para transformar anotações antigas + o novo tópico em uma tabela unificada, 2 colunas comparativas ou seção mais limpa.\n"
    "- Nunca inclua bloco 'toc' em 'blocos_novos' (o Python mantém o sumário no topo automaticamente).\n"
    "- Se houver blocos 'image_anchor' no intervalo reorganizado, preserve-os obrigatoriamente.\n"
    "Responda EXCLUSIVAMENTE com JSON válido:\n"
    '{"titulo": "Título opcional", "acao": "append|insert_after_index|replace_range", '
    '"indice": 0, "indice_fim": 0, "blocos_novos": [...]}\n'
    + _NOTION_BLOCKS_GUIDE
)


def _is_no_info(value: str) -> bool:
    norm = normalize_for_search(value)
    return bool(norm) and norm in _NO_INFO_TOKENS


def _ai_meta(resp: AIResponse | None) -> dict[str, Any]:
    if resp is None:
        return {}
    meta: dict[str, Any] = {
        "provider": resp.provider,
        "model_used": resp.model,
        "elapsed_s": round(resp.wall_s or resp.total_s, 1),
        "fallback_used": bool(resp.fallback_used),
        "prompt_tokens": int(getattr(resp, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(resp, "completion_tokens", 0) or 0),
        "cached_tokens": int(getattr(resp, "cached_tokens", 0) or 0),
        "reasoning_tokens": int(getattr(resp, "reasoning_tokens", 0) or 0),
        "cost_usd": float(getattr(resp, "cost_usd", 0.0) or 0.0),
        "cost_source": str(getattr(resp, "cost_source", "free_tier" if resp.provider == "gemini" else "estimated")),
        "usage_breakdown": build_usage_breakdown(getattr(resp, "usage_ledger", None)),
    }
    stier = str(getattr(resp, "service_tier", "") or "").strip()
    if stier:
        meta["service_tier"] = stier
    sources = list(getattr(resp, "grounding_sources", None) or [])
    if sources:
        meta["grounding_sources"] = sources
    if bool(getattr(resp, "daily_cap_hit", False)):
        meta["daily_cap_hit"] = True
    return meta


def _stage_from_resp(
    stage: str,
    label: str,
    resp: AIResponse | None,
    *,
    elapsed_s: float | None = None,
    status: str = "ok",
    detail: str = "",
) -> dict[str, Any]:
    eff_elapsed = (
        max(0.0, float(elapsed_s))
        if elapsed_s is not None
        else max(0.0, float(getattr(resp, "wall_s", 0.0) or getattr(resp, "total_s", 0.0) or 0.0))
    )
    attempts = list(getattr(resp, "attempts", None) or [])
    failovers = max(0, len(attempts) - 1)
    auto_detail = detail
    if not auto_detail and failovers > 0:
        auto_detail = f"{failovers} failover(s)"
    prov = str(getattr(resp, "provider", "") or "")
    stier = str(getattr(resp, "service_tier", "") or "").strip()
    out = {
        "stage": stage,
        "label": label,
        "provider": prov,
        "model": str(getattr(resp, "model", "") or ""),
        "elapsed_s": round(eff_elapsed, 2),
        "status": status,
        "detail": auto_detail,
        "failovers": failovers,
        "prompt_tokens": int(getattr(resp, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(resp, "completion_tokens", 0) or 0),
        "cached_tokens": int(getattr(resp, "cached_tokens", 0) or 0),
        "reasoning_tokens": int(getattr(resp, "reasoning_tokens", 0) or 0),
        "cost_usd": 0.0 if prov == "gemini" else float(getattr(resp, "cost_usd", 0.0) or 0.0),
        "cost_source": str(getattr(resp, "cost_source", "free_tier" if prov == "gemini" else "estimated")),
    }
    if stier:
        out["service_tier"] = stier
    return out


def _merge_pipeline_response(
    primary: AIResponse,
    extra_resps: list[AIResponse],
    *,
    total_wall_s: float,
) -> AIResponse:
    """Combina ledger/tokens/custo/attempts de todas as chamadas reais mantendo o modelo primário visível."""
    from backend.core.ai_router import merge_usage_ledgers

    extras = [r for r in extra_resps if r is not None]
    merged = copy.copy(primary)
    all_resps = [primary, *extras]
    if extras:
        for attr in ("prompt_tokens", "completion_tokens", "cached_tokens", "reasoning_tokens"):
            if hasattr(merged, attr) or any(hasattr(r, attr) for r in extras):
                setattr(merged, attr, sum(int(getattr(r, attr, 0) or 0) for r in all_resps))
        total_cost = 0.0
        for r in all_resps:
            if str(getattr(r, "provider", "") or "").lower() != "gemini":
                total_cost += float(getattr(r, "cost_usd", 0.0) or 0.0)
        merged.cost_usd = round(total_cost, 6)
        merged.attempts = [a for r in all_resps for a in (getattr(r, "attempts", None) or [])]
        merged.usage_ledger = merge_usage_ledgers(*(getattr(r, "usage_ledger", None) for r in all_resps))
        merged_sources: list[dict[str, str]] = []
        seen_uris: set[str] = set()
        for r in all_resps:
            for src in getattr(r, "grounding_sources", None) or []:
                uri = str(src.get("uri") or "") if isinstance(src, dict) else ""
                if uri and uri not in seen_uris:
                    seen_uris.add(uri)
                    merged_sources.append(dict(src))
        if merged_sources:
            merged.grounding_sources = merged_sources
        if any(bool(getattr(r, "daily_cap_hit", False)) for r in all_resps):
            merged.daily_cap_hit = True
    merged.wall_s = round(max(float(total_wall_s), float(getattr(primary, "wall_s", 0.0) or getattr(primary, "total_s", 0.0) or 0.0)), 2)
    return merged


def _telemetry(resp: AIResponse | None) -> dict[str, Any]:
    if resp is None:
        return {"model": "", "key_index": 0, "ttft_s": 0.0, "total_s": 0.0, "failovers": 0}
    return {
        "model": resp.model,
        "key_index": resp.key_index,
        "ttft_s": round(resp.ttft_s, 2),
        "total_s": round(resp.total_s, 2),
        "failovers": max(0, len(resp.attempts) - 1),
        **_ai_meta(resp),
    }


def _envelope(
    dados: Any,
    *,
    avisos: list[str] | None = None,
    perguntas: list[dict[str, Any]] | None = None,
    resp: AIResponse | None = None,
    etapas: list[dict[str, Any]] | None = None,
    primary_elapsed_s: float | None = None,
) -> dict[str, Any]:
    if resp is not None and len(resp.attempts) > 1:
        failed = [f"{a.model} ({a.kind or 'erro'})" for a in resp.attempts[:-1]]
        logger.info("Telemetria failover workflow: %s -> %s (key=#%s)", " -> ".join(failed), resp.model, resp.key_index)
    clean_avisos = list(dict.fromkeys(a for a in (avisos or []) if a))
    q_list = list(perguntas or [])
    tel = _telemetry(resp)
    meta = _ai_meta(resp)
    if etapas:
        tel["etapas"] = list(etapas)
        meta["etapas"] = list(etapas)
    if primary_elapsed_s is not None:
        tel["primary_elapsed_s"] = round(max(0.0, float(primary_elapsed_s)), 1)
        meta["primary_elapsed_s"] = round(max(0.0, float(primary_elapsed_s)), 1)
    return {
        "dados": dados,
        "avisos": clean_avisos,
        "perguntas_pendentes": q_list,
        "aguardando_respostas": bool(q_list),
        "telemetria": tel,
        **meta,
    }


def _merge_telemetry_dicts(base: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any]:
    """Soma tokens/custo/ledger de dicts de telemetria (formato `_ai_meta`) em uma cópia de `base`."""
    from backend.core.ai_router import merge_usage_ledgers

    parts = [d for d in [base, *others] if isinstance(d, dict) and d]
    out = dict(base or {})
    if len(parts) <= 1:
        return out
    for k in ("prompt_tokens", "completion_tokens", "cached_tokens", "reasoning_tokens"):
        out[k] = sum(int(d.get(k) or 0) for d in parts)
    out["cost_usd"] = sum(float(d.get("cost_usd") or 0.0) for d in parts)
    out["elapsed_s"] = round(sum(float(d.get("elapsed_s") or 0.0) for d in parts), 1)
    out["fallback_used"] = any(bool(d.get("fallback_used")) for d in parts)
    if any(bool(d.get("daily_cap_hit")) for d in parts):
        out["daily_cap_hit"] = True
    ledger = merge_usage_ledgers(*[((d.get("usage_breakdown") or {}).get("calls")) for d in parts])
    if ledger:
        out["usage_breakdown"] = build_usage_breakdown(ledger)
    real = [d for d in parts if str(d.get("provider") or "") != "cache" and d.get("provider")]
    pool = real or parts
    providers = list(dict.fromkeys(str(d.get("provider") or "") for d in pool if d.get("provider")))
    models = list(dict.fromkeys(str(d.get("model_used") or d.get("model") or "") for d in pool if (d.get("model_used") or d.get("model"))))
    if providers:
        out["provider"] = providers[0] if len(providers) == 1 else "misto"
    if models:
        out["model_used"] = " + ".join(models)[:120]
        if "model" in out:
            out["model"] = out["model_used"]
    sources = {str(d.get("cost_source") or "") for d in parts if d.get("cost_source")}
    if "api_exact" in sources:
        out["cost_source"] = "api_exact"
    elif "estimated_flex" in sources:
        out["cost_source"] = "estimated_flex"
    elif "estimated_standard" in sources:
        out["cost_source"] = "estimated_standard"
    elif "estimated" in sources:
        out["cost_source"] = "estimated"
    elif sources:
        out["cost_source"] = next(iter(sources))
    return out


def _merge_envelope_usage(base: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any]:
    """Mescla telemetria de envelopes `others` no envelope `base` (topo + `telemetria`)."""
    tels = [e.get("telemetria") or {} for e in others if isinstance(e, dict)]
    merged = _merge_telemetry_dicts(base.get("telemetria") or {}, tels)
    base["telemetria"] = merged
    for k in (
        "provider", "model_used", "elapsed_s", "fallback_used", "prompt_tokens", "completion_tokens",
        "cached_tokens", "reasoning_tokens", "cost_usd", "cost_source", "usage_breakdown",
        "service_tier", "grounding_sources", "daily_cap_hit",
    ):
        if k in merged:
            base[k] = merged[k]
    return base


def _collect_card_avisos(cards: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for idx, c in enumerate(cards, start=1):
        for msg in c.get("avisos") or []:
            out.append(f"Card #{idx}: {msg}")
    return out


def _make_part(data: bytes, mime_type: str) -> Any:
    try:
        from google.genai import types

        return types.Part.from_bytes(data=data, mime_type=mime_type)
    except Exception:
        return {"mime_type": mime_type, "data": data}


def _serialize_indexed_blocks(blocos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Envia ao Gemini o documento completo indexado para decisão editorial precisa."""
    indexed: list[dict[str, Any]] = []
    for idx, blk in enumerate(blocos):
        if isinstance(blk, dict):
            indexed.append({"idx": idx, **blk})
    return indexed


def _validate_notion_live_patch(payload: Any) -> tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Esperado objeto JSON com 'acao' e 'blocos_novos'."
    raw_novos = payload.get("blocos_novos")
    if not isinstance(raw_novos, list) or not raw_novos:
        return False, "Campo 'blocos_novos' deve ser uma lista não vazia de blocos."
    novos = _sanitize_car3_blocks(raw_novos)
    payload["blocos_novos"] = novos
    if not novos:
        return False, "Campo 'blocos_novos' deve ser uma lista não vazia de blocos."
    for idx, blk in enumerate(novos, start=1):
        if not isinstance(blk, dict) or not blk.get("tipo"):
            return False, f"Bloco novo #{idx} precisa de campo 'tipo'."
    acao = str(payload.get("acao", "append")).strip().lower()
    if acao not in ("append", "insert_after_index", "replace_range", "replace_index"):
        return False, "Campo 'acao' deve ser 'append', 'insert_after_index' ou 'replace_range'."
    return True, ""


def _parse_opt_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _merge_notion_live_patch(
    base_doc: dict[str, Any], patch: dict[str, Any], tema_aula: str
) -> tuple[dict[str, Any], list[int], str, list[str]]:
    merged = copy.deepcopy(base_doc)
    avisos: list[str] = []
    blocos = [b for b in (merged.get("blocos") or []) if isinstance(b, dict)]
    if not any(str(b.get("tipo", "")).lower() in ("toc", "table_of_contents") for b in blocos):
        blocos.insert(0, {"tipo": "toc"})

    raw_novos = [b for b in (patch.get("blocos_novos") or []) if isinstance(b, dict)]
    novos = [b for b in raw_novos if str(b.get("tipo", "")).lower() not in ("toc", "table_of_contents")]
    if len(novos) < len(raw_novos):
        avisos.append("Bloco 'toc' duplicado retornado pela IA foi ignorado; sumário do topo mantido.")

    acao = str(patch.get("acao", "append")).strip().lower()
    idx = _parse_opt_int(patch.get("indice"))
    idx_end = _parse_opt_int(patch.get("indice_fim"))

    acao_real = "append"
    if acao == "insert_after_index":
        if idx is not None and 0 <= idx < len(blocos):
            start = idx + 1
            blocos[start:start] = novos
            acao_real = "insert_after_index"
        else:
            start = len(blocos)
            blocos.extend(novos)
            acao_real = "append_fallback"
            avisos.append(f"Índice sugerido ({patch.get('indice')}) fora do resumo; tópico anexado ao final.")
    elif acao in ("replace_range", "replace_index"):
        end = idx if acao == "replace_index" or idx_end is None else idx_end
        if idx is not None and end is not None and 0 <= idx <= end < len(blocos):
            target_slice = blocos[idx : end + 1]
            protected_types = {"toc", "table_of_contents", "image_anchor", "image"}
            has_protected = any(str(b.get("tipo", "")).lower() in protected_types for b in target_slice)
            # Se o intervalo contem imagem mas a IA preservou a ancora dentro de novos, permite substituir
            orig_anchors = {str(b.get("ref", "")).upper() for b in target_slice if str(b.get("tipo", "")).lower() == "image_anchor"}
            new_anchors = set(find_image_anchors(build_notion_blocks(novos)))
            has_toc = any(str(b.get("tipo", "")).lower() in ("toc", "table_of_contents") for b in target_slice)
            if has_toc or (has_protected and not orig_anchors.issubset(new_anchors)):
                start = len(blocos)
                blocos.extend(novos)
                acao_real = "append_protected"
                avisos.append(f"Intervalo #{idx}..#{end} contém bloco protegido (sumário ou imagem); conteúdo anexado ao final.")
            else:
                start = idx
                blocos[idx : end + 1] = novos
                acao_real = "replace_range"
        else:
            start = len(blocos)
            blocos.extend(novos)
            acao_real = "append_fallback"
            avisos.append(f"Intervalo de reorganização ({idx}..{end}) inválido; tópico anexado ao final.")
    else:
        start = len(blocos)
        blocos.extend(novos)

    touched = list(range(start, start + len(novos)))
    titulo_atual = str(merged.get("titulo", "")).strip()
    titulo_novo = str(patch.get("titulo", "")).strip()
    merged["titulo"] = (
        tema_aula.strip()
        or (titulo_atual if titulo_atual and titulo_atual != "Resumo de Aula" else titulo_novo)
        or "Resumo de Aula"
    )
    merged["blocos"] = blocos
    return merged, touched, acao_real, avisos


_V4_TAG_PAIR_CACHE: dict[str, re.Pattern[str]] = {}


def _normalize_study_mode(study_mode: str | None) -> str:
    val = str(study_mode or "rapida").strip().lower()
    if val in ("estrategica", "estratégica", "zero_dominio", "zero-dominio", "zero domínio"):
        return "estrategica"
    return "rapida"


def _study_mode_guidelines(study_mode: str | None, *, is_batch: bool = False) -> str:
    escada = (
        "- VISÃO DE CONJUNTO NO LOTE: quando o tema for amplo, abra com 1 card panorâmico/algoritmo geral "
        "(badge 'MAPA GERAL' ou 'ALGORITMO') antes de descer para cortes específicos.\n"
        if is_batch
        else ""
    )
    return (
        "PADRÃO ÚNICO FLASHCARD V4 (técnico, aprofundado, sem repetição e fiel aos fatos):\n"
        + escada
        + "- PRECISÃO FACTUAL (ANTI-ALUCINAÇÃO): preserve integralmente os dados clínicos corretos do card/texto original. "
        "Corrija apenas erro técnico evidente. Não invente doses, cortes, classificações ou condutas que não estejam "
        "no material de origem ou no consenso médico estabelecido.\n"
        "- 'frente': direta e clara (só use 'caso_clinico' se o original já trouxer caso clínico ou se o aluno pedir).\n"
        "- 'verso': 'resposta' objetiva no topo (1 critério por linha quando houver lista) + 2 módulos de alto rendimento "
        "bem encadeados ('secoes', 'tabela' completa sem omitir colunas/graus, 'fluxograma', 'conduta' ou 'pegadinha' "
        "com exceções reais de prova). Se o aluno escrever uma instrução específica, siga-a como prioridade."
    )


def _normalize_v4_explicacao_items(raw_exp: Any) -> list[str]:
    if isinstance(raw_exp, list):
        raw_list = [str(x) for x in raw_exp if str(x or "").strip()]
    elif isinstance(raw_exp, str) and raw_exp.strip():
        raw_list = [raw_exp]
    else:
        return []
    out: list[str] = []
    lead_re = re.compile(r"^\s*(?:▸|•|‣|-|\*|->|→)+\s*")
    for entry in raw_list:
        for piece in re.split(r"\s*•\s*|\s*▸\s*|\r?\n+", entry):
            stripped = lead_re.sub("", piece).strip()
            cleaned = clean_v4_text(stripped, allow_arrow=True)
            if cleaned:
                out.append(" ".join(cleaned.split()[:10]))
                if len(out) >= 3:
                    return out
    return out


def _find_first_top_tag_end(html_str: str, tag: str = "div") -> int | None:
    pat = _V4_TAG_PAIR_CACHE.get(tag)
    if pat is None:
        pat = re.compile(rf"<{tag}\b[^>]*>|</{tag}>", re.IGNORECASE)
        _V4_TAG_PAIR_CACHE[tag] = pat
    m_open = re.match(rf"^\s*<{tag}\b[^>]*>", html_str, flags=re.IGNORECASE)
    if not m_open:
        return None
    depth = 1
    for tok in pat.finditer(html_str, m_open.end()):
        if tok.group(0).lower().startswith("</"):
            depth -= 1
            if depth == 0:
                return tok.end()
        else:
            depth += 1
    return None


def _scan_v4_extra_sanitizations(spec: dict[str, Any], existing_avisos: list[str]) -> list[str]:
    found_pipe = False
    found_semi = False
    tag_re = re.compile(r"</?[a-zA-Z][^>]*>")

    def _walk(val: Any) -> None:
        nonlocal found_pipe, found_semi
        if isinstance(val, str):
            stripped = tag_re.sub("", val)
            if "|" in stripped:
                found_pipe = True
            if ";" in stripped:
                found_semi = True
        elif isinstance(val, list):
            for it in val:
                _walk(it)

    for key in ("trilha_contexto", "logica_mecanismo", "explicacao_base"):
        _walk(spec.get(key))

    out = list(existing_avisos)
    pipe_msg = "Caractere '|' substituído por '/' no texto para proteger o separador do Anki."
    semi_msg = "Ponto e vírgula ';' convertido em ',' fora do CSS para cumprir a regra V4."
    if found_pipe and pipe_msg not in out:
        out.append(pipe_msg)
    if found_semi and semi_msg not in out:
        out.append(semi_msg)
    return out


_V4_INLINE_PUNCT_RE = re.compile(r"(</(?:span|strong|b|em|i|code|mark)>)\s+([,.:;?!])", re.IGNORECASE)
_V4_BAD_WRAP_RE = re.compile(r"(?:word-break\s*:\s*break-all|overflow-wrap\s*:\s*anywhere)\s*;?\s*", re.IGNORECASE)
_V4_CELL_TAG_RE = re.compile(r"<(th|td)\b([^>]*)>", re.IGNORECASE)
_V4_TABLE_TAG_RE = re.compile(r"<table\b([^>]*)>", re.IGNORECASE)
_V4_TABLE_BLOCK_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.IGNORECASE | re.DOTALL)


def _merge_inline_style(attrs: str, overrides: dict[str, str]) -> str:
    m = re.search(r'style\s*=\s*"([^"]*)"', attrs, flags=re.IGNORECASE)
    raw_style = m.group(1) if m else ""
    raw_style = _V4_BAD_WRAP_RE.sub("", raw_style)
    parts: list[str] = []
    seen_keys: set[str] = set()
    for decl in raw_style.split(";"):
        decl = decl.strip()
        if not decl or ":" not in decl:
            continue
        k, v = decl.split(":", 1)
        kl = k.strip().lower()
        if kl in overrides:
            continue
        seen_keys.add(kl)
        parts.append(f"{k.strip()}:{v.strip()}")
    for k, v in overrides.items():
        parts.append(f"{k}:{v}")
    new_style = "; ".join(parts) + ";"
    if m:
        return attrs[: m.start()] + f'style="{new_style}"' + attrs[m.end() :]
    return f'{attrs} style="{new_style}"'


def _polish_v4_html(html_str: str) -> str:
    """Limpa espaço antes de pontuação após tags inline e garante CSS responsivo em tabelas V4."""
    out = str(html_str or "")
    if not out:
        return ""
    out = _V4_INLINE_PUNCT_RE.sub(r"\1\2", out)
    out = _V4_BAD_WRAP_RE.sub("", out)
    if "<table" in out.lower():
        out = _V4_TABLE_TAG_RE.sub(
            lambda m: "<table" + _merge_inline_style(m.group(1), {"table-layout": "auto", "font-size": "12.5px"}) + ">",
            out,
        )
        out = _V4_CELL_TAG_RE.sub(
            lambda m: f"<{m.group(1).lower()}"
            + _merge_inline_style(
                m.group(2),
                {
                    "word-break": "normal",
                    "overflow-wrap": "break-word",
                    "hyphens": "none",
                    "padding": "6px 8px",
                    "font-size": "12.5px",
                },
            )
            + ">",
            out,
        )

        def _ensure_table_wrap(match: re.Match[str]) -> str:
            start = match.start()
            prefix = out[max(0, start - 120) : start].lower()
            if "overflow-x:auto" in prefix or "overflow-x: auto" in prefix:
                return match.group(0)
            return f'<div style="overflow-x:auto; margin-bottom:10px;">{match.group(0)}</div>'

        out = _V4_TABLE_BLOCK_RE.sub(_ensure_table_wrap, out)
    return out


def render_v4_card(
    spec: dict[str, Any],
    *,
    study_mode: str = "rapida",
    default_tag: str = "",
    origem: str = "Flashcard V4",
    preserved_front_imgs: list[str] | None = None,
    preserved_back_imgs: list[str] | None = None,
    allow_images: bool = False,
    max_table_rows_override: int | None = None,
) -> dict[str, Any]:
    """Renderiza card V4 respeitando todos os módulos do modelo base sem picotar frases."""
    norm_mode = _normalize_study_mode(study_mode)
    render_spec = spec
    has_mid_module = False
    if isinstance(spec, dict):
        render_spec = dict(spec)
        modules = spec.get("modulos")
        if isinstance(modules, list):
            cleaned_mods: list[dict[str, Any]] = []
            for raw_mod in modules:
                if not isinstance(raw_mod, dict):
                    continue
                mod = dict(raw_mod)
                kind = str(mod.get("tipo", "")).strip().lower()
                if kind == "resposta":
                    raw_items = mod.get("itens")
                    if isinstance(raw_items, list):
                        expanded = expand_compound_criteria_items([str(x) for x in raw_items if str(x or "").strip()])
                        mod["itens"] = expanded[:6]
                elif kind == "tabela":
                    cols = mod.get("colunas")
                    if isinstance(cols, list):
                        mod["colunas"] = cols[:3]
                    rows = mod.get("linhas")
                    if isinstance(rows, list):
                        max_rows = max_table_rows_override if max_table_rows_override else 8
                        mod["linhas"] = [row[:4] if isinstance(row, list) else row for row in rows[:max_rows]]
                    has_mid_module = True
                elif kind in ("secoes", "comparacao", "fluxograma", "conduta", "chips"):
                    has_mid_module = True
                elif kind == "pegadinha":
                    raw_criteria = mod.get("criterios") or mod.get("itens")
                    if isinstance(raw_criteria, str):
                        mod["criterios"] = [raw_criteria]
                    elif isinstance(raw_criteria, list):
                        mod["criterios"] = [str(x) for x in raw_criteria if str(x or "").strip()][:5]
                cleaned_mods.append(mod)
                if len(cleaned_mods) >= 3:
                    break
            if cleaned_mods:
                render_spec["modulos"] = cleaned_mods

        if norm_mode == "rapida":
            render_spec["explicacao_base"] = []

    card = compile_v4_card(
        render_spec,
        default_tag=default_tag,
        origem=origem,
        preserved_front_imgs=preserved_front_imgs,
        preserved_back_imgs=preserved_back_imgs,
        allow_images=allow_images,
    )
    if not isinstance(spec, dict):
        return card

    base_violations = list(card.get("violations") or [])
    if "EMPTY_FRONT" in base_violations or "EMPTY_BACK" in base_violations:
        return card

    raw_trilha = str(spec.get("trilha_contexto") or "").strip()
    if raw_trilha:
        raw_trilha = re.sub(r"\s*(?:->|→)\s*", " › ", raw_trilha)
    trilha_txt = clean_v4_text(raw_trilha, allow_arrow=True) if raw_trilha else ""
    logica_txt = "" if has_mid_module else clean_v4_text(spec.get("logica_mecanismo") or "", allow_arrow=True)
    if logica_txt:
        logica_txt = " ".join(re.split(r"(?<=[.!?])\s+", logica_txt)[:2])
    exp_items = [] if norm_mode == "rapida" else _normalize_v4_explicacao_items(spec.get("explicacao_base"))

    frente_html = str(card.get("frente") or "")
    verso_html = str(card.get("verso") or "")

    if trilha_txt:
        trilha_html = (
            '<div style="text-align:center; margin-bottom:6px;">'
            f'<span style="display:inline-block; font-size:11px; font-weight:600; letter-spacing:0.3px; opacity:0.78; background:rgba(128,128,128,0.12); padding:2px 9px; border-radius:999px;">📍 {trilha_txt}</span>'
            "</div>"
        )
        frente_html = f"{trilha_html}{frente_html}"

    if logica_txt:
        logica_html = (
            '<div style="background:rgba(245,158,11,0.11); border-left:4px solid #f59e0b; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13.5px; line-height:1.5;">'
            '<div style="font-size:11px; font-weight:bold; letter-spacing:0.8px; color:#f59e0b; margin-bottom:3px;">💡 A LÓGICA</div>'
            f"<div>{logica_txt}</div>"
            "</div>"
        )
        stripped_verso = verso_html.lstrip()
        first_end = (
            _find_first_top_tag_end(verso_html, "table")
            if stripped_verso.lower().startswith("<table")
            else _find_first_top_tag_end(verso_html, "div")
        )
        if first_end is not None:
            verso_html = verso_html[:first_end] + logica_html + verso_html[first_end:]
        else:
            verso_html = logica_html + verso_html

    if exp_items:
        if len(exp_items) >= 2:
            exp_body = "".join(f'<div style="margin:2px 0; text-align:left;">▸ {it}</div>' for it in exp_items)
        else:
            exp_body = f'<div style="text-align:left;">{exp_items[0]}</div>'
        exp_html = (
            '<details style="background:rgba(128,128,128,0.09); border:1px solid rgba(128,128,128,0.28); border-radius:8px; padding:8px 10px; margin-top:4px; margin-bottom:8px; text-align:left; font-size:13px; line-height:1.5;">'
            '<summary style="cursor:pointer; font-weight:bold; font-size:12.5px; color:#1e88e5;">🧭 Entender do zero (mapa & macete)</summary>'
            f'<div style="margin-top:6px; padding-top:6px; border-top:1px solid rgba(128,128,128,0.22);">{exp_body}</div>'
            "</details>"
        )
        footer_marker = '<div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">'
        footer_idx = verso_html.rfind(footer_marker)
        if footer_idx != -1:
            verso_html = verso_html[:footer_idx] + exp_html + verso_html[footer_idx:]
        else:
            verso_html = verso_html + exp_html

    frente_html = _polish_v4_html(re.sub(r"[\r\n]+", " ", frente_html).strip())
    verso_html = _polish_v4_html(re.sub(r"[\r\n]+", " ", verso_html).strip())
    export_line = f"{frente_html} | {verso_html}"

    preserved_structural = [v for v in base_violations if v in ("EMPTY_FRONT", "EMPTY_BACK")]
    card["frente"] = frente_html
    card["verso"] = verso_html
    card["export_line"] = export_line
    card["violations"] = list(
        dict.fromkeys(preserved_structural + verify_v4_export_line(export_line, allow_images=allow_images))
    )
    if trilha_txt or logica_txt or exp_items:
        card["avisos"] = _scan_v4_extra_sanitizations(spec, list(card.get("avisos") or []))
    return card


def render_v4_batch(
    payload: Any,
    *,
    study_mode: str = "rapida",
    default_tag: str = "",
    origem: str = "Flashcard V4",
) -> list[dict[str, Any]]:
    items = payload.get("cards") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []
    return [
        render_v4_card(it, study_mode=study_mode, default_tag=default_tag, origem=origem)
        for it in items
        if isinstance(it, dict)
    ]


def _call_v4_json_with_retry(
    router: AIRouter,
    prompt: str,
    *,
    keys: list[str] | None,
    extra_keys: str,
    timeout_s: float,
    gemini_budget_s: float,
    max_tokens: int,
    retry_max_tokens: int,
    task_profile: str = "batch_volume",
) -> tuple[dict[str, Any], AIResponse]:
    eff_effort = "medium"
    parsed, resp = router.generate_json(
        prompt,
        fast=False,
        gemini_budget_s=gemini_budget_s,
        openrouter_max_tokens=max_tokens,
        task_profile=task_profile,
        reasoning_effort=eff_effort,
        validator=validate_v4_payload,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=max_tokens,
        system_instruction=_V4_SYSTEM,
    )
    if _is_response_truncated(resp):
        logger.warning(
            "Resposta V4 truncada (finish_reason=%r); executando 1 retry com max_tokens=%d.",
            getattr(resp, "finish_reason", ""),
            retry_max_tokens,
        )
        try:
            retry_prompt = (
                "A resposta anterior foi truncada no meio. Retorne o JSON completo sem cortar nenhuma palavra ou bloco.\n\n"
                + prompt
            )
            parsed_r, resp_r = router.generate_json(
                retry_prompt,
                fast=False,
                gemini_budget_s=gemini_budget_s,
                openrouter_max_tokens=retry_max_tokens,
                task_profile=task_profile,
                reasoning_effort=eff_effort,
                validator=validate_v4_payload,
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=timeout_s,
                max_output_tokens=retry_max_tokens,
                system_instruction=_V4_SYSTEM,
            )
            if not _is_response_truncated(resp_r) or len(str(resp_r.text or "")) >= len(str(resp.text or "")):
                return parsed_r, resp_r
        except Exception as exc:
            logger.warning("Retry de truncamento V4 falhou (%s); mantendo resposta anterior.", exc)
    return parsed, resp


def generate_v4_cards(
    source_text: str,
    *,
    qtd: int = 6,
    foco_usuario: str = "",
    default_tag: str = "",
    study_mode: str = "rapida",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 12.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(source_text or "").strip():
        return _envelope({"cards": []}, avisos=["Envie um tema ou texto antes de gerar flashcards."])
    cleaned_source, media_map = strip_heavy_media_for_ai(source_text)
    target_qtd = max(1, min(int(qtd), 20))
    qty_clause = (
        "Crie EXATAMENTE 1 flashcard focado no padrão Flashcard V4 (HTML inline) sobre o conteúdo abaixo.\n"
        if target_qtd == 1
        else f"Crie aproximadamente {target_qtd} flashcards no padrão Flashcard V4 (HTML inline) sobre o conteúdo abaixo.\n"
    )
    user_prompt = (
        qty_clause
        + 'Responda EXCLUSIVAMENTE com JSON válido no formato: '
        '{"cards": [{"frente": "<html inline V4>", "verso": "<html inline V4 com rodape discreto>", "tags": ["Especialidade::Subtema"]}]}\n'
        + (f"Foco/orientação específica do aluno: {foco_usuario.strip()}\n" if foco_usuario.strip() else "")
        + (f"Tag padrão sugerida: {default_tag.strip()}\n" if default_tag.strip() else "")
        + f"\nConteúdo-base:\n{cleaned_source.strip()[:24000]}"
    )

    def _validate_batch(obj: Any) -> tuple[bool, str]:
        if isinstance(obj, list):
            raw_cards = obj
        elif isinstance(obj, dict) and isinstance(obj.get("cards"), list):
            raw_cards = obj["cards"]
        elif isinstance(obj, dict) and str(obj.get("frente", "")).strip() and str(obj.get("verso", "")).strip():
            return True, ""
        else:
            return False, "Esperado JSON com lista 'cards'."
        ok = any(isinstance(c, dict) and str(c.get("frente", "")).strip() and str(c.get("verso", "")).strip() for c in raw_cards)
        return (True, "") if ok else (False, "Nenhum card válido com frente e verso encontrado.")

    eff_timeout = max(float(timeout_s or 0.0), 30.0)
    t_wf = time.perf_counter()
    parsed, raw_resp = router.generate_json(
        user_prompt,
        fast=False,
        prefer_openrouter=False,
        use_paid_gemini=False,
        gemini_models=list(CARD_GEMINI_CASCADE),
        thinking_level="MEDIUM",
        validator=_validate_batch,
        system_instruction=V4_DIRECT_HTML_SYSTEM,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=eff_timeout,
        gemini_budget_s=35.0,
        openrouter_max_tokens=8192,
        max_output_tokens=12288,
        task_profile="deep_card",
    )
    primary_elapsed = time.perf_counter() - t_wf
    etapas: list[dict[str, Any]] = [
        _stage_from_resp("geracao", "Geração V4", raw_resp, elapsed_s=primary_elapsed)
    ]
    extra_resps: list[AIResponse] = []
    if _is_response_truncated(raw_resp):
        logger.warning(
            "generate_v4_cards truncado (finish_reason=%r); executando 1 retry com max_output_tokens=16384.",
            getattr(raw_resp, "finish_reason", ""),
        )
        t_retry = time.perf_counter()
        try:
            retry_prompt = (
                "A resposta anterior foi truncada no meio. Retorne o JSON completo sem cortar nenhuma palavra, tag HTML ou card.\n\n"
                + user_prompt
            )
            parsed_r, resp_r = router.generate_json(
                retry_prompt,
                fast=False,
                prefer_openrouter=False,
                use_paid_gemini=False,
                gemini_models=list(CARD_GEMINI_CASCADE),
                thinking_level="MEDIUM",
                validator=_validate_batch,
                system_instruction=V4_DIRECT_HTML_SYSTEM,
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=eff_timeout,
                gemini_budget_s=12.0,
                openrouter_max_tokens=12288,
                max_output_tokens=16384,
                task_profile="deep_card",
            )
            retry_elapsed = time.perf_counter() - t_retry
            used_retry = not _is_response_truncated(resp_r) or len(str(resp_r.text or "")) >= len(str(raw_resp.text or ""))
            etapas.append(
                _stage_from_resp(
                    "retry_truncamento",
                    "Retry (truncamento)",
                    resp_r,
                    elapsed_s=retry_elapsed,
                    status="applied" if used_retry else "skipped",
                    detail="Resposta completa obtida no retry" if used_retry else "Mantida resposta anterior",
                )
            )
            if used_retry:
                extra_resps.append(raw_resp)
                parsed, raw_resp = parsed_r, resp_r
            else:
                extra_resps.append(resp_r)
        except Exception as exc:
            logger.warning("Retry de truncamento em generate_v4_cards falhou (%s); mantendo resposta anterior.", exc)
    if isinstance(parsed, list):
        parsed = {"cards": parsed}
    elif isinstance(parsed, dict) and "cards" not in parsed and "frente" in parsed:
        parsed = {"cards": [parsed]}
    parsed = _restore_media_in_obj(parsed, media_map)
    cards = build_free_html_batch(parsed, default_tag=default_tag, origem=f"Flashcard V4 ({raw_resp.model})")
    cards, rev_stages, rev_resps = _proofread_cards_ptbr_meta(
        cards, keys=keys, extra_keys=extra_keys, router=router, source_model=str(raw_resp.model or "")
    )
    etapas.extend(rev_stages)
    merged_resp = _merge_pipeline_response(raw_resp, [*extra_resps, *rev_resps], total_wall_s=time.perf_counter() - t_wf)
    return _envelope(
        {"cards": cards},
        avisos=_collect_card_avisos(cards),
        resp=merged_resp,
        etapas=etapas,
        primary_elapsed_s=primary_elapsed,
    )


def generate_v4_from_question_image(
    image_bytes: bytes,
    filename: str = "questao.png",
    *,
    gabarito_informado: str = "",
    foco_usuario: str = "",
    qtd: int = 3,
    default_tag: str = "",
    study_mode: str = "rapida",
    respostas_usuario: dict[str, str] | None = None,
    forcar_continuar: bool = False,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 45.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not image_bytes:
        return _envelope({"gabarito_identificado": "", "raciocinio_curto": "", "cards": []}, avisos=["Nenhuma imagem recebida."])

    norm_mode = _normalize_study_mode(study_mode)
    mode_guide = _study_mode_guidelines(norm_mode, is_batch=True)
    resp_map = respostas_usuario or {}
    transcricao = str(resp_map.get("transcricao_questao", "")).strip()
    decisao_gab = str(resp_map.get("decisao_gabarito", "")).strip()
    mime = mimetypes.guess_type(filename)[0] or "image/png"
    gab = gabarito_informado.strip()

    if decisao_gab and not _is_no_info(decisao_gab):
        regra_gab = f"O aluno confirmou explicitamente a decisão sobre o gabarito: '{decisao_gab}'. Siga essa definição e defina divergencia_gabarito=false."
    elif gab:
        regra_gab = (
            f"O aluno informou o GABARITO: '{gab}'. Se houver divergência clínica inequívoca com as diretrizes atuais, "
            "sinalize divergencia_gabarito=true, preencha gabarito_sugerido_ia e motivo_divergencia."
        )
    else:
        regra_gab = "O aluno NÃO informou o gabarito. Resolva clinicamente com rigor e indique a alternativa correta em 'gabarito_identificado'."

    prompt = (
        f"Analise a imagem desta questão de Residência Médica.\n{regra_gab}\n"
        f"{mode_guide}\n"
        "Se a imagem estiver borrada, cortada ou ilegível a ponto de exigir chute, marque ilegivel=true e explique em motivo_ilegivel.\n"
        + (f"Transcrição/esclarecimento do aluno: {transcricao}\n" if transcricao and not _is_no_info(transcricao) else "")
        + (f"Ponto destacado pelo aluno: {foco_usuario.strip()}\n" if foco_usuario.strip() else "")
        + f"Gere de 1 a {max(1, min(int(qtd), 8))} flashcards V4.\n"
        'JSON: {"ilegivel": false, "motivo_ilegivel": "", "divergencia_gabarito": false, '
        '"gabarito_sugerido_ia": "", "motivo_divergencia": "", "gabarito_identificado": "Letra/resposta", '
        '"raciocinio_curto": "Até 3 linhas", "cards": [{"frente": "<html inline V4>", "verso": "<html inline V4 com rodape discreto>", "tags": ["Especialidade::Subtema"]}]}'
    )

    def _validator(obj: Any) -> tuple[bool, str]:
        if not isinstance(obj, dict):
            return False, "Esperado objeto JSON raiz."
        if bool(obj.get("ilegivel")):
            return True, ""
        raw_cards = obj.get("cards")
        if not isinstance(raw_cards, list) or not raw_cards:
            return False, "Esperada lista nao vazia em cards."
        if not any(isinstance(c, dict) and str(c.get("frente", "")).strip() and str(c.get("verso", "")).strip() for c in raw_cards):
            return False, "Cada card deve conter frente e verso em HTML V4."
        return True, ""

    q_max_tokens = 12288 if norm_mode == "estrategica" else 8192
    t_wf = time.perf_counter()
    parsed, resp = router.generate_json(
        [_make_part(image_bytes, mime), prompt],
        validator=_validator,
        prefer_openrouter=False,
        use_paid_gemini=False,
        gemini_models=list(CARD_GEMINI_CASCADE),
        thinking_level="MEDIUM",
        task_profile="deep_card",
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        gemini_budget_s=35.0,
        openrouter_max_tokens=q_max_tokens,
        max_output_tokens=q_max_tokens,
        system_instruction=V4_DIRECT_HTML_SYSTEM,
    )
    primary_elapsed = time.perf_counter() - t_wf
    extra_resps: list[AIResponse] = []
    etapas: list[dict[str, Any]] = [
        _stage_from_resp("geracao", "Geração (questão)", resp, elapsed_s=primary_elapsed)
    ]
    if _is_response_truncated(resp):
        logger.warning(
            "generate_v4_from_question_image truncado (finish_reason=%r); executando 1 retry com max_output_tokens=16384.",
            getattr(resp, "finish_reason", ""),
        )
        t_retry = time.perf_counter()
        try:
            retry_prompt = (
                "A resposta anterior foi truncada no meio. Retorne o JSON completo com todos os cards e tabelas inteiras, sem cortar nada.\n\n"
                + prompt
            )
            parsed_r, resp_r = router.generate_json(
                [_make_part(image_bytes, mime), retry_prompt],
                validator=_validator,
                prefer_openrouter=False,
                use_paid_gemini=False,
                gemini_models=list(CARD_GEMINI_CASCADE),
                thinking_level="MEDIUM",
                task_profile="deep_card",
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=max(float(timeout_s or 0.0), 32.0),
                gemini_budget_s=28.0,
                openrouter_max_tokens=16384,
                max_output_tokens=16384,
                system_instruction=V4_DIRECT_HTML_SYSTEM,
            )
            retry_elapsed = time.perf_counter() - t_retry
            extra_resps.append(resp_r)
            etapas.append(
                _stage_from_resp(
                    "retry_truncamento",
                    "Retry (truncamento)",
                    resp_r,
                    elapsed_s=retry_elapsed,
                    detail="resposta anterior truncada",
                )
            )
            if not _is_response_truncated(resp_r) or len(str(resp_r.text or "")) >= len(str(resp.text or "")):
                extra_resps.remove(resp_r)
                extra_resps.insert(0, resp)
                parsed, resp = parsed_r, resp_r
        except Exception as exc:
            logger.warning("Retry de truncamento em generate_v4_from_question_image falhou (%s); mantendo anterior.", exc)
            etapas.append(
                {
                    "stage": "retry_truncamento",
                    "label": "Retry (truncamento)",
                    "provider": str(getattr(resp, "provider", "") or ""),
                    "model": str(getattr(resp, "model", "") or ""),
                    "elapsed_s": round(time.perf_counter() - t_retry, 2),
                    "status": "erro",
                    "detail": "retry falhou — mantida anterior",
                    "failovers": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "cached_tokens": 0,
                    "reasoning_tokens": 0,
                    "cost_usd": 0.0,
                    "cost_source": "free_tier",
                }
            )
    cards = build_free_html_batch(parsed, default_tag=default_tag, origem=f"Questão V4 ({resp.model})")
    cards, rev_stages, rev_resps = _proofread_cards_ptbr_meta(
        cards, keys=keys, extra_keys=extra_keys, router=router, source_model=str(resp.model or "")
    )
    etapas.extend(rev_stages)
    extra_resps.extend(rev_resps)
    merged_resp = _merge_pipeline_response(resp, extra_resps, total_wall_s=time.perf_counter() - t_wf)
    avisos = _collect_card_avisos(cards)
    dados = {
        "gabarito_identificado": str(parsed.get("gabarito_identificado", gab)).strip(),
        "raciocinio_curto": str(parsed.get("raciocinio_curto", "")).strip(),
        "cards": cards,
    }

    if bool(parsed.get("ilegivel")):
        motivo = str(parsed.get("motivo_ilegivel") or "Texto da imagem ilegível ou incompleto.").strip()
        avisos.append(f"Imagem insuficiente para leitura segura: {motivo}")
        if not forcar_continuar and not _is_no_info(transcricao):
            return _envelope(
                dados,
                avisos=avisos,
                perguntas=[
                    {
                        "id": "transcricao_questao",
                        "pergunta": "A imagem ficou ilegível ou cortada. Cole o trecho faltante ou envie um print mais nítido.",
                        "placeholder": "Cole aqui o enunciado/alternativas (ou responda 'não tenho')",
                        "opcoes": [],
                        "obrigatoria": False,
                    }
                ],
                resp=merged_resp,
                etapas=etapas,
                primary_elapsed_s=primary_elapsed,
            )
        return _envelope(dados, avisos=avisos, resp=merged_resp, etapas=etapas, primary_elapsed_s=primary_elapsed)

    if gab and bool(parsed.get("divergencia_gabarito")) and not decisao_gab and not forcar_continuar:
        sug = str(parsed.get("gabarito_sugerido_ia") or "outra alternativa").strip()
        motivo = str(parsed.get("motivo_divergencia") or "Possível conflito clínico com o gabarito informado.").strip()
        avisos.append(f"Possível divergência de gabarito ({gab} vs. {sug}): {motivo}")
        return _envelope(
            dados,
            avisos=avisos,
            perguntas=[
                {
                    "id": "decisao_gabarito",
                    "pergunta": "Qual gabarito devo usar como base definitiva dos flashcards?",
                    "placeholder": "",
                    "opcoes": [f"Manter gabarito informado ({gab})", f"Seguir sugestão clínica ({sug})"],
                    "obrigatoria": True,
                }
            ],
            resp=merged_resp,
            etapas=etapas,
            primary_elapsed_s=primary_elapsed,
        )

    return _envelope(dados, avisos=avisos, resp=merged_resp, etapas=etapas, primary_elapsed_s=primary_elapsed)


_PTBR_PROOFREAD_SYSTEM = (
    "Você é um revisor ortográfico e gramatical estrito de português brasileiro (VOLP/ABL) para flashcards médicos.\n"
    "Sua ÚNICA tarefa é apontar erros objetivos de grafia, acentuação, concordância ou gírias/neologismos não dicionarizados "
    "(ex.: 'choquear' -> 'entrar em choque', 'entubar' -> 'intubar', 'trombolisar' -> 'realizar trombólise').\n"
    "PROIBIDO reescrever frases corretas, alterar estilo didático, mudar termos médicos válidos (siglas, epônimos, fármacos) "
    "ou sugerir sinônimos por preferência estética.\n"
    'Se tudo estiver correto em PT-BR padrão, retorne {"correcoes": []}.\n'
    'Responda EXCLUSIVAMENTE com JSON válido: {"correcoes": [{"card_idx": 1, "errado": "trecho curto exato", "correto": "trecho corrigido"}]}.'
)

_CHAT_CHALLENGE_RE = re.compile(
    r"\b(erro[s]?|grafia|ortograf\w*|gram[aá]t\w*|portugu[eê]s|g[ií]ria|neologismo|"
    r"errad[oa]s?|incorret[oa]s?|alucin\w*|discordo|confere|conferir|diretriz\w*|protocolo|atualiz\w*|"
    r"n[aã]o\s+seria|nao\s+seria|t[aá]\s+certo|est[aá]\s+certo)\b|"
    r"\btem\s+certeza\b",
    re.IGNORECASE,
)

_SIMPLE_EDIT_SIGNAL_RE = re.compile(
    r"\b(ortograf\w*|acento\w*|acentua[cç][aã]o|pontua[cç][aã]o|grafia|typo|digita[cç][aã]o|"
    r"corrig\w*\s+(?:o\s+)?portugu[eê]s|negrito|it[aá]lico|rodap[eé]|tags?|etiqueta|"
    r"trocar?\s+(?:a\s+palavra|o\s+termo|por)|substitu\w*|apag\w*\s+(?:essa|esta|o\s+trecho|a\s+linha|emoji)|"
    r"remov\w*\s+(?:essa|esta|a\s+linha|o\s+trecho|emoji)|encurt\w*\s+(?:essa|esta|a\s+frase|o\s+trecho))\b",
    re.IGNORECASE,
)

_CLINICAL_OR_STRUCTURAL_RE = re.compile(
    r"\b(diretriz\w*|protocolo|dose\w*|posolog\w*|crit[eé]rio\w*|conduta\w*|tratamento|diagn[oó]stic\w*|"
    r"fisiopatolog\w*|mecanismo|diferencial|tabela|grau\s*[i123v]|escore|classifica[cç][aã]o|"
    r"tokyo|tg18|ranson|atlanta|pegadinha|explic\w*|aprofund\w*|adicion\w*|inclu\w*|acrescent\w*|"
    r"contextualiz\w*|confer\w*|alucin\w*|discordo|por\s*qu[eê]|qual\s+(?:o|a)|como\s+funciona|"
    r"t[oó]picos?\s+vertic\w*|um\s+acima\s+do\s+outro|empilh\w*|reestrutur\w*|reorganiz\w*|"
    r"reformul\w*|bloco\w*|m[oó]dulo\w*|divid\w*|separ\w*|mais\s+clar\w*|"
    r"visualiza[cç][aã]o|melhor\w*\s+(?:o\s+card|a\s+did[aá]tica|o\s+layout))\b|\?",
    re.IGNORECASE,
)


def _classify_card_edit_intent(
    instrucao: str,
    trecho: str = "",
    objetivo: str = "",
    *,
    has_images: bool = False,
) -> str:
    """Classifica deterministicamente se a edição é trivial/mecânica ('simple_card_edit') ou clínica/estrutural ('deep_card')."""
    if has_images:
        return "deep_card"
    if str(objetivo or "").strip().lower() == "contextualizar":
        return "deep_card"
    txt = str(instrucao or "").strip()
    if not txt or len(txt) > 240:
        return "deep_card"
    if _CLINICAL_OR_STRUCTURAL_RE.search(txt):
        return "deep_card"
    if _SIMPLE_EDIT_SIGNAL_RE.search(txt):
        return "simple_card_edit"
    if trecho and len(txt) <= 90 and re.search(r"\b(encurt\w*|resum\w*|limp\w*|tir\w*|remov\w*|troc\w*|corrig\w*)\b", txt, re.IGNORECASE):
        return "simple_card_edit"
    return "deep_card"


def _is_high_quality_ptbr_model(model: str) -> bool:
    """Modelos que já escrevem PT-BR culto sem vícios de gíria (dispensam chamada extra do micro-revisor LLM)."""
    m = str(model or "").strip().lower()
    if not m:
        return False
    return any(tok in m for tok in ("helium", "hydrogen", "sonnet", "gpt-6.1-terra"))


def _refresh_card_plain_fields(card: dict[str, Any]) -> None:
    if "frente_plain" in card:
        card["frente_plain"] = html_to_text(str(card.get("frente") or ""))
    if "verso_plain" in card:
        card["verso_plain"] = html_to_text(str(card.get("verso") or ""))
    if "export_line" in card:
        f_clean = re.sub(r"[\r\n]+", " ", str(card.get("frente") or "")).strip()
        v_clean = re.sub(r"[\r\n]+", " ", str(card.get("verso") or "")).strip()
        card["export_line"] = f"{f_clean} | {v_clean}"


def _proofread_cards_ptbr_meta(
    cards: list[dict[str, Any]],
    *,
    keys: list[str] | None = None,
    extra_keys: str = "",
    router: AIRouter = default_router,
    source_model: str = "",
    run_llm: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[AIResponse]]:
    """Camada silenciosa pós-geração com telemetria completa (filtro determinístico 0ms sempre ativo; revisão PT-BR LLM incorporada ao prompt principal)."""
    stages: list[dict[str, Any]] = []
    extra_resps: list[AIResponse] = []
    if not cards:
        return cards, stages, extra_resps

    # 1) Trava determinística instantânea (0ms, R$ 0)
    t_local = time.perf_counter()
    local_logs: list[str] = []
    for c in cards:
        if not isinstance(c, dict):
            continue
        f_fixed, f_log = sanitize_ptbr_medical_slang(str(c.get("frente") or ""))
        v_fixed, v_log = sanitize_ptbr_medical_slang(str(c.get("verso") or ""))
        c["frente"] = f_fixed
        c["verso"] = v_fixed
        local_logs.extend(f_log + v_log)
        _refresh_card_plain_fields(c)
    local_elapsed = time.perf_counter() - t_local
    if local_logs:
        uniq_local = list(dict.fromkeys(local_logs))
        stages.append(
            {
                "stage": "filtro_ptbr",
                "label": "Filtro gírias PT-BR",
                "provider": "local",
                "model": "determinístico",
                "elapsed_s": round(local_elapsed, 2),
                "status": "corrigido",
                "detail": ", ".join(uniq_local[:3]),
                "failovers": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "cached_tokens": 0,
                "reasoning_tokens": 0,
                "cost_usd": 0.0,
                "cost_source": "free_tier",
            }
        )

    # Revisão PT-BR (VOLP/ABL) já incorporada ao prompt principal (V4_DIRECT_HTML_SYSTEM / OpenRouter) para evitar 2ª chamada sequencial (~4s+).
    if not run_llm or _is_high_quality_ptbr_model(source_model):
        return cards, stages, extra_resps

    # 2) Micro-revisor ortográfico silencioso via Gemini Flash-Lite grátis (fail-open, só patch pontual)
    is_healthy_fn = getattr(router, "is_gemini_healthy", None)
    if not callable(is_healthy_fn):
        return cards, stages, extra_resps
    try:
        if not is_healthy_fn(keys=keys, extra_keys=extra_keys):
            stages.append(
                {
                    "stage": "revisor_ptbr",
                    "label": "Revisor PT-BR",
                    "provider": "gemini",
                    "model": "indisponível",
                    "elapsed_s": 0.0,
                    "status": "pulado",
                    "detail": "Gemini em cooldown / sem chave",
                    "failovers": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "cached_tokens": 0,
                    "reasoning_tokens": 0,
                    "cost_usd": 0.0,
                    "cost_source": "free_tier",
                }
            )
            return cards, stages, extra_resps
    except Exception:
        return cards, stages, extra_resps

    card_blocks: list[str] = []
    valid_indices: list[int] = []
    for idx, c in enumerate(cards):
        if not isinstance(c, dict):
            continue
        f_txt = html_to_text(str(c.get("frente") or "")).strip()
        v_txt = html_to_text(str(c.get("verso") or "")).strip()
        if not f_txt and not v_txt:
            continue
        valid_indices.append(idx)
        card_blocks.append(f"[Card #{len(valid_indices)}]\nFrente: {f_txt}\nVerso: {v_txt}")

    if not card_blocks:
        return cards, stages, extra_resps

    prompt = "Audite apenas ortografia, acentuação, concordância e gírias/neologismos não dicionarizados em PT-BR:\n\n" + "\n\n".join(card_blocks)

    def _validate_patches(obj: Any) -> tuple[bool, str]:
        if not isinstance(obj, dict) or not isinstance(obj.get("correcoes"), list):
            return False, "Esperado objeto com lista 'correcoes'."
        return True, ""

    t_rev = time.perf_counter()
    try:
        parsed, rev_resp = router.generate_json(
            prompt,
            fast=True,
            prefer_openrouter=False,
            use_openrouter=False,
            validator=_validate_patches,
            system_instruction=_PTBR_PROOFREAD_SYSTEM,
            keys=keys,
            extra_keys=extra_keys,
            timeout_s=4.5,
            gemini_budget_s=5.0,
            max_output_tokens=600,
            temperature=0.0,
            thinking_level="LOW",
            retry_on_invalid=False,
        )
        rev_elapsed = time.perf_counter() - t_rev
        extra_resps.append(rev_resp)
        raw_patches = parsed.get("correcoes") if isinstance(parsed, dict) else []
        patches_by_card: dict[int, list[dict[str, str]]] = {}
        for item in raw_patches or []:
            if not isinstance(item, dict):
                continue
            try:
                pos = int(item.get("card_idx") or 1) - 1
            except (TypeError, ValueError):
                pos = 0
            if 0 <= pos < len(valid_indices):
                real_idx = valid_indices[pos]
                patches_by_card.setdefault(real_idx, []).append(
                    {
                        "errado": str(item.get("errado") or ""),
                        "correto": str(item.get("correto") or ""),
                    }
                )
        applied_logs: list[str] = []
        for real_idx, card_patches in patches_by_card.items():
            c = cards[real_idx]
            f_patched, f_logs = apply_text_node_patches(str(c.get("frente") or ""), card_patches)
            v_patched, v_logs = apply_text_node_patches(str(c.get("verso") or ""), card_patches)
            if f_logs or v_logs:
                c["frente"] = f_patched
                c["verso"] = v_patched
                _refresh_card_plain_fields(c)
                applied_logs.extend(f_logs + v_logs)
                logger.info("Revisor PT-BR aplicou correção cirúrgica: %s", f_logs + v_logs)
        if applied_logs:
            detail_msg = f"{len(applied_logs)} correção(ões): " + ", ".join(applied_logs[:2])
            status_val = "corrigido"
        else:
            detail_msg = "sem erros encontrados"
            status_val = "ok"
        stages.append(
            _stage_from_resp(
                "revisor_ptbr",
                "Revisor PT-BR",
                rev_resp,
                elapsed_s=rev_elapsed,
                status=status_val,
                detail=detail_msg,
            )
        )
    except Exception as exc:
        rev_elapsed = time.perf_counter() - t_rev
        err_short = str(exc).strip().splitlines()[0][:100] if str(exc).strip() else "falha/timeout"
        is_timeout = "timeout" in err_short.lower() or "teto de" in err_short.lower() or "timed out" in err_short.lower()
        stages.append(
            {
                "stage": "revisor_ptbr",
                "label": "Revisor PT-BR",
                "provider": "gemini",
                "model": "gemini-fast",
                "elapsed_s": round(rev_elapsed, 2),
                "status": "erro",
                "detail": ("timeout — ignorado (card mantido)" if is_timeout else f"ignorado: {err_short}"),
                "failovers": len(getattr(exc, "attempts", None) or []),
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "cached_tokens": 0,
                "reasoning_tokens": 0,
                "cost_usd": 0.0,
                "cost_source": "free_tier",
            }
        )
        logger.debug("Revisor PT-BR silencioso ignorado (fail-open): %s", exc)
    return cards, stages, extra_resps


def _proofread_cards_ptbr(
    cards: list[dict[str, Any]],
    *,
    keys: list[str] | None = None,
    extra_keys: str = "",
    router: AIRouter = default_router,
) -> list[dict[str, Any]]:
    """Compatibilidade simples: retorna apenas a lista de cards revisados."""
    out_cards, _, _ = _proofread_cards_ptbr_meta(cards, keys=keys, extra_keys=extra_keys, router=router)
    return out_cards


def _maybe_cross_audit_card_challenge_meta(
    *,
    frente_plain: str,
    verso_plain: str,
    mensagem: str,
    history_messages: list[dict[str, str]] | None = None,
    trecho: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    router: AIRouter = default_router,
) -> tuple[str, dict[str, Any] | None, AIResponse | None]:
    """Quando o aluno contesta erro/diretriz/grafia no chat, faz segunda opinião independente.
    Se GEMINI_PAID_API_KEY estiver configurada e dentro do teto diário, usa gemini-4-hydrogen + Google Search Grounding
    (aproveitando as 5.000 buscas grátis/mês) para validar contra diretrizes reais."""
    msg = str(mensagem or "").strip()
    if not msg:
        return "", None, None
    is_challenge = bool(_CHAT_CHALLENGE_RE.search(msg))
    if not is_challenge and len(history_messages or []) >= 2 and len(msg) <= 180 and "?" in msg:
        is_challenge = True
    if not is_challenge:
        return "", None, None

    paid_key_ready = bool(get_active_gemini_paid_key()) and not (
        callable(getattr(router, "is_paid_daily_cap_reached", None))
        and router.is_paid_daily_cap_reached()
    )

    is_healthy_fn = getattr(router, "is_gemini_healthy", None)
    free_healthy = False
    if callable(is_healthy_fn):
        try:
            free_healthy = bool(is_healthy_fn(keys=keys, extra_keys=extra_keys))
        except Exception:
            free_healthy = False

    if not paid_key_ready and not free_healthy:
        if not callable(is_healthy_fn):
            return "", None, None
        return "", {
            "stage": "auditoria_chat",
            "label": "Auditoria cruzada",
            "provider": "gemini",
            "model": "indisponível",
            "elapsed_s": 0.0,
            "status": "pulado",
            "detail": "Gemini em cooldown / sem chave",
            "failovers": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "reasoning_tokens": 0,
            "cost_usd": 0.0,
            "cost_source": "free_tier",
        }, None

    audit_prompt = (
        "Você é um auditor médico independente (segunda opinião neutra) de medicina baseada em evidências e português PT-BR (VOLP/ABL).\n"
        "Analise com total imparcialidade — SEM defender o card nem respostas anteriores:\n"
        "1) Há erro clínico, critério/dose/ponto de corte desatualizado ou trocado (conferindo diretrizes atuais como PCDT/MS, PNI, SBC, SBD, TG18, ATLS/ACLS, FEBRASGO), ou erro de grafia/gíria não dicionarizada?\n"
        "2) Quem tem razão na dúvida/contestação do aluno: o aluno ou o card?\n"
        "Responda em no máximo 4 frases curtas, diretas e citando a diretriz/critério correto se houver divergência.\n\n"
        f"Frente do card: {frente_plain[:800]}\n"
        f"Verso do card: {verso_plain[:1400]}\n"
        + (f'Trecho destacado: "{trecho}"\n' if trecho else "")
        + f"Contestação do aluno: {msg}"
    )
    t_audit = time.perf_counter()
    try:
        if paid_key_ready:
            resp = router.generate(
                audit_prompt,
                fast=False,
                prefer_openrouter=False,
                use_openrouter=False,
                use_paid_gemini=True,
                skip_free_gemini=True,
                paid_service_tier="standard",
                enable_google_search=True,
                gemini_models=list(CHAT_GEMINI_CASCADE),
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=14.0,
                max_output_tokens=2048,
                thinking_level="MEDIUM",
            )
        else:
            resp = router.generate(
                audit_prompt,
                fast=True,
                prefer_openrouter=False,
                use_openrouter=False,
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=4.5,
                gemini_budget_s=5.0,
                max_output_tokens=300,
                temperature=0.0,
                thinking_level="LOW",
            )
        audit_elapsed = time.perf_counter() - t_audit
        txt = str(getattr(resp, "text", "") or "").strip()[:900]
        sources = list(getattr(resp, "grounding_sources", None) or [])
        if sources:
            src_lines = "; ".join(f"{s.get('title', '')} ({s.get('uri', '')})" for s in sources[:3])
            txt = f"{txt}\nFontes web consultadas: {src_lines}"
        stage = _stage_from_resp(
            "auditoria_chat",
            "Auditoria Web (Diretriz)" if paid_key_ready else "Auditoria cruzada",
            resp,
            elapsed_s=audit_elapsed,
            status="ok",
            detail=(
                f"busca web ({len(sources)} fonte(s))"
                if sources
                else "parecer independente enviado ao chat"
            ),
        )
        return txt, stage, resp
    except Exception as exc:
        audit_elapsed = time.perf_counter() - t_audit
        err_short = str(exc).strip().splitlines()[0][:100] if str(exc).strip() else "falha/timeout"
        is_timeout = "timeout" in err_short.lower() or "teto de" in err_short.lower() or "timed out" in err_short.lower()
        logger.debug("Auditoria cruzada do chat ignorada (fail-open): %s", exc)
        return "", {
            "stage": "auditoria_chat",
            "label": "Auditoria cruzada",
            "provider": "gemini_paid" if paid_key_ready else "gemini",
            "model": "gemini-4-hydrogen" if paid_key_ready else "gemini-fast",
            "elapsed_s": round(audit_elapsed, 2),
            "status": "erro",
            "detail": ("timeout — ignorada" if is_timeout else f"ignorada: {err_short}"),
            "failovers": len(getattr(exc, "attempts", None) or []),
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "reasoning_tokens": 0,
            "cost_usd": 0.0,
            "cost_source": "free_tier",
        }, None


def _maybe_cross_audit_card_challenge(
    *,
    frente_plain: str,
    verso_plain: str,
    mensagem: str,
    history_messages: list[dict[str, str]] | None = None,
    trecho: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    router: AIRouter = default_router,
) -> str:
    txt, _, _ = _maybe_cross_audit_card_challenge_meta(
        frente_plain=frente_plain,
        verso_plain=verso_plain,
        mensagem=mensagem,
        history_messages=history_messages,
        trecho=trecho,
        keys=keys,
        extra_keys=extra_keys,
        router=router,
    )
    return txt


GUIDELINE_AUDIT_SYSTEM = (
    "Você é um médico auditor especialista em Residência Médica brasileira e diretrizes atuais "
    "(Ministério da Saúde/PCDT, PNI, SBC, SBD, SBP, FEBRASGO, SBPT, Tokyo Guidelines TG18, ATLS/ACLS, Surviving Sepsis, UpToDate).\n"
    "Sua tarefa é auditar rigorosamente UM flashcard contra diretrizes médicas atualizadas (usando a busca web quando disponível).\n"
    "Procure especialmente:\n"
    "- Critérios trocados entre escores (ex.: confundir Ranson com Tokyo TG18, como colocar glicemia > 200 no lugar de hipoalbuminemia);\n"
    "- Doses, faixas etárias, pontos de corte, esquemas antibióticos ou vacinais desatualizados;\n"
    "- Condutas que mudaram em diretrizes recentes do Brasil (MS/PCDT/PNI/sociedades brasileiras).\n\n"
    "Responda EXCLUSIVAMENTE com um JSON válido no formato:\n"
    "{\n"
    '  "status": "atualizado" | "atencao" | "erro_encontrado",\n'
    '  "resumo": "Veredito objetivo em 1 a 3 frases claras.",\n'
    '  "achados": [\n'
    '    {"trecho": "trecho do card", "problema": "o que está errado/desatualizado", "correcao": "dado correto segundo diretriz", "diretriz": "nome e ano da diretriz"}\n'
    "  ],\n"
    '  "card_sugerido": null | {"frente": "<html inline V4>", "verso": "<html inline V4 com rodape>", "tags": ["Especialidade::Subtema"]}\n'
    "}\n"
    "Se status == 'atualizado', devolva achados=[] e card_sugerido=null. "
    "Se status == 'erro_encontrado' ou 'atencao' com correção objetiva, devolva card_sugerido no padrão Flashcard V4 (com critérios empilhados verticalmente, sem parênteses embolados)."
)


def audit_v4_card_guidelines(
    card: dict[str, Any],
    *,
    foco_usuario: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 28.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """Audita um flashcard contra diretrizes médicas atualizadas usando Google Search Grounding na chave paga Google (ou fallback sem busca)."""
    from backend.core.ai_router import repair_and_parse_json

    frente_raw = str(card.get("frente") or "")
    verso_raw = str(card.get("verso") or "")
    clean_front_raw, _ = strip_trilha_pill_html(frente_raw)
    front_imgs = _extract_preserved_card_images(frente_raw)
    back_imgs = _extract_preserved_card_images(verso_raw)
    front_txt = html_to_text(clean_front_raw).strip()
    back_txt = html_to_text(verso_raw).strip()
    tags_cur = sanitize_tags(card.get("tags"))
    deck_cur = str(card.get("deck") or card.get("baralho") or "").strip()

    if not front_txt and not back_txt:
        return _envelope(
            {
                "status": "atencao",
                "resumo": "Card sem texto suficiente para conferência em diretrizes.",
                "achados": [],
                "fontes": [],
                "usou_busca_web": False,
                "card_sugerido": None,
            },
            avisos=["Card vazio."],
        )

    paid_key_ready = bool(get_active_gemini_paid_key()) and not (
        callable(getattr(router, "is_paid_daily_cap_reached", None))
        and router.is_paid_daily_cap_reached()
    )

    prompt = (
        "Audite o flashcard abaixo contra as diretrizes médicas brasileiras e internacionais mais atuais:\n\n"
        f"Frente:\n{front_txt or '(apenas imagem)'}\n\n"
        f"Verso:\n{back_txt or '(vazio)'}\n\n"
        + (f"Baralho: {deck_cur}\n" if deck_cur else "")
        + (f"Tags: {', '.join(tags_cur)}\n" if tags_cur else "")
        + (f"Ponto específico que o aluno quer conferir: {foco_usuario.strip()}\n" if str(foco_usuario or "").strip() else "")
        + "\nRetorne EXCLUSIVAMENTE o JSON pedido (sem texto fora do JSON)."
    )

    t_wf = time.perf_counter()
    # Com Google Search Grounding ativo, chamamos router.generate (sem response_mime_type JSON para evitar 400 na API) e parseamos com repair_and_parse_json.
    resp = router.generate(
        prompt,
        fast=False,
        prefer_openrouter=False,
        use_paid_gemini=True,
        skip_free_gemini=paid_key_ready,
        paid_service_tier="standard",
        enable_google_search=paid_key_ready,
        gemini_models=list(CHAT_GEMINI_CASCADE),
        thinking_level="MEDIUM",
        system_instruction=GUIDELINE_AUDIT_SYSTEM,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=max(float(timeout_s or 0.0), 28.0),
        gemini_budget_s=14.0,
        max_output_tokens=8192,
        openrouter_max_tokens=8192,
        task_profile="deep_audit",
    )
    elapsed = time.perf_counter() - t_wf
    sources = list(getattr(resp, "grounding_sources", None) or [])
    usou_busca_web = bool(paid_key_ready and getattr(resp, "provider", "") == "gemini_paid")

    parsed: dict[str, Any] = {}
    try:
        obj = repair_and_parse_json(str(getattr(resp, "text", "") or ""))
        if isinstance(obj, dict):
            parsed = obj
    except ValueError:
        parsed = {
            "status": "atencao",
            "resumo": str(getattr(resp, "text", "") or "").strip()[:1200] or "Não foi possível estruturar a auditoria.",
            "achados": [],
            "card_sugerido": None,
        }

    status_val = str(parsed.get("status") or "atencao").strip().lower()
    if status_val not in ("atualizado", "atencao", "erro_encontrado"):
        status_val = "atencao"
    resumo = str(parsed.get("resumo") or "").strip() or "Conferência concluída."
    raw_achados = parsed.get("achados") if isinstance(parsed.get("achados"), list) else []
    achados: list[dict[str, str]] = []
    for item in raw_achados[:8]:
        if not isinstance(item, dict):
            continue
        problema = str(item.get("problema") or "").strip()
        correcao = str(item.get("correcao") or "").strip()
        if not problema and not correcao:
            continue
        achados.append(
            {
                "trecho": str(item.get("trecho") or "").strip()[:240],
                "problema": problema[:400],
                "correcao": correcao[:400],
                "diretriz": str(item.get("diretriz") or "").strip()[:180],
            }
        )

    card_sugerido: dict[str, Any] | None = None
    raw_sug = parsed.get("card_sugerido")
    if isinstance(raw_sug, dict) and str(raw_sug.get("frente") or "").strip() and str(raw_sug.get("verso") or "").strip():
        card_sugerido = build_free_html_card(
            raw_sug,
            origem=f"Auditoria Diretriz ({resp.model})",
            note_id=card.get("note_id"),
            fallback_tags=tags_cur,
            preserved_front_imgs=front_imgs,
            preserved_back_imgs=back_imgs,
        )
        if card.get("card_id") is not None:
            card_sugerido["card_id"] = card.get("card_id")
        if deck_cur:
            card_sugerido["deck"] = deck_cur

    avisos: list[str] = []
    if not usou_busca_web:
        avisos.append("Busca web (Google Search Grounding) indisponível sem GEMINI_PAID_API_KEY ativa; conferência feita apenas com conhecimento do modelo.")

    etapas = [
        _stage_from_resp(
            "auditoria_diretriz",
            "Conferir diretriz (Web)" if usou_busca_web else "Conferir diretriz",
            resp,
            elapsed_s=elapsed,
            status="ok",
            detail=f"{status_val} · {len(sources)} fonte(s)" if sources else status_val,
        )
    ]
    return _envelope(
        {
            "status": status_val,
            "resumo": resumo,
            "achados": achados,
            "fontes": sources,
            "usou_busca_web": usou_busca_web,
            "card_sugerido": card_sugerido,
        },
        avisos=avisos,
        resp=resp,
        etapas=etapas,
        primary_elapsed_s=elapsed,
    )




_VISION_KEYWORDS_RE = re.compile(
    r"\b(imagem|imagens|foto|fotos|figura|figuras|desenho|esquema|ilustra\w*|legenda|seta|setas|"
    r"esquerda|direita|ecg|eletro\w*|rx|raio[- ]?x|radiograf\w*|tc|tomograf\w*|rm|resson\w*|"
    r"usg|ultrass\w*|ecocard\w*|endoscop\w*|histolog\w*|lâmina|lamina|anatom\w*|gráfico|grafico|"
    r"visual|olhe|veja|mostra)\b",
    re.IGNORECASE,
)


def _should_attach_card_vision(
    instrucao_extra: str,
    trecho_selecionado: str,
    *,
    is_simple_edit: bool,
    has_front_text: bool,
) -> bool:
    """Decide se vale baixar e enviar os pixels das imagens para a IA."""
    if is_simple_edit:
        return False
    if not has_front_text:
        return True
    extra_s = str(instrucao_extra or "").strip()
    trecho_s = str(trecho_selecionado or "").strip()
    if extra_s or trecho_s:
        return bool(_VISION_KEYWORDS_RE.search(f"{extra_s} {trecho_s}"))
    return True


def _downscale_vision_image(
    data: bytes,
    mime: str,
    *,
    max_side: int = 768,
    jpg_quality: int = 78,
) -> tuple[bytes, str]:
    """Reduz imagens grandes para no máximo `max_side` px (JPEG) usando PyMuPDF já instalado,
    cortando ~60–75% dos tokens de visão sem perder legibilidade clínica."""
    if not data or mime == "image/gif":
        return data, mime
    try:
        import pymupdf

        ext_map = {
            "image/png": "png",
            "image/jpeg": "jpeg",
            "image/jpg": "jpeg",
            "image/webp": "webp",
        }
        ftype = ext_map.get(mime.lower(), "jpeg")
        with pymupdf.open(stream=data, filetype=ftype) as doc:
            if len(doc) == 0:
                return data, mime
            page = doc[0]
            rect = page.rect
            longest = max(rect.width, rect.height)
            if longest <= 0:
                return data, mime
            needs_resize = longest > float(max_side)
            needs_reencode = mime.lower() != "image/jpeg" and len(data) > 140_000
            if not needs_resize and not needs_reencode:
                return data, mime
            scale = min(1.0, float(max_side) / float(longest))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            compressed = pix.tobytes("jpeg", jpg_quality=jpg_quality)
            if compressed and (needs_resize or len(compressed) < len(data)):
                return compressed, "image/jpeg"
    except Exception:
        pass
    return data, mime


def _build_card_vision_contents(
    frente_html: str,
    verso_html: str,
    prompt: str,
    max_images: int = 4,
) -> Any:
    """Baixa as <img> HTTP(S) do card, comprime/redimensiona para economizar tokens de visão,
    numera cada uma com URL exata e anexa os pixels reais."""
    import urllib.request
    from concurrent.futures import ThreadPoolExecutor

    raw_html = f"{frente_html or ''}\n{verso_html or ''}"
    found_urls = re.findall(r'<img\b[^>]*\bsrc=["\'](https?://[^"\']+)["\']', raw_html, flags=re.IGNORECASE)
    urls: list[str] = []
    for u in found_urls:
        u_clean = u.strip()
        if u_clean and u_clean not in urls:
            urls.append(u_clean)
        if len(urls) >= max_images:
            break

    if not urls:
        return prompt

    def _fetch(url: str) -> tuple[str, bytes, str] | None:
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Accept": "image/*,*/*;q=0.8",
                },
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                data = resp.read(3 * 1024 * 1024 + 1)
                if not data or len(data) > 3 * 1024 * 1024:
                    return None
                if not ctype.startswith("image/"):
                    low = url.lower()
                    if ".png" in low:
                        ctype = "image/png"
                    elif ".webp" in low:
                        ctype = "image/webp"
                    elif ".gif" in low:
                        ctype = "image/gif"
                    else:
                        ctype = "image/jpeg"
                data, ctype = _downscale_vision_image(data, ctype)
                return (url, data, ctype)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=min(len(urls), 4)) as pool:
        fetched = [r for r in pool.map(_fetch, urls) if r is not None]

    if not fetched:
        return prompt

    mapping_lines = []
    parts: list[Any] = [
        (
            "INSTRUÇÃO OBRIGATÓRIA DE VISÃO COMPUTACIONAL:\n"
            "Você está recebendo os pixels reais de cada imagem do card abaixo.\n"
            "1. Olhe o desenho/foto de cada IMAGEM numerada antes de escrever qualquer legenda.\n"
            "2. Só descreva estruturas anatômicas, cirurgias ou rótulos que você realmente VÊ nos pixels daquela imagem específica.\n"
            "3. Nunca copie legenda de outra imagem nem invente classificação que não aparece no desenho.\n"
            "4. Mantenha a URL exata (src) de cada imagem intacta."
        )
    ]
    for idx, (url, data, mime) in enumerate(fetched, start=1):
        mapping_lines.append(f"- IMAGEM {idx} <-> src=\"{url}\"")
        parts.append(f"=== IMAGEM {idx} (URL: {url}) ===")
        parts.append(_make_part(data, mime))

    parts.append(
        "Mapeamento das imagens anexadas:\n"
        + "\n".join(mapping_lines)
        + "\n\n"
        + prompt
    )
    return parts


def optimize_v4_card(
    card: dict[str, Any],
    *,
    objetivo: str = "equilibrar",
    instrucao_extra: str = "",
    instrucao_pontual: str = "",
    trecho_selecionado: str = "",
    study_mode: str = "rapida",
    respostas_usuario: dict[str, str] | None = None,
    forcar_continuar: bool = False,
    prefer_openrouter: bool = False,
    is_refinement: bool = False,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 7.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    frente_raw = str(card.get("frente", ""))
    verso_raw = str(card.get("verso", ""))
    clean_front_raw, _ = strip_trilha_pill_html(frente_raw)
    front_imgs = _extract_preserved_card_images(frente_raw)
    back_imgs = _extract_preserved_card_images(verso_raw)
    front_txt = html_to_text(clean_front_raw).strip()
    foco_img = str((respostas_usuario or {}).get("foco_imagem", "")).strip()
    extra_parts = [p.strip() for p in (instrucao_extra, instrucao_pontual) if p and p.strip()]
    extra = "\n".join(extra_parts) if extra_parts else (foco_img if not _is_no_info(foco_img) else "")
    trecho = str(trecho_selecionado or "").strip()

    if not front_txt and not front_imgs:
        return _envelope({"card": None}, avisos=["Card original possui frente totalmente vazia (sem texto e sem imagem)."])

    avisos: list[str] = []
    if not front_txt and front_imgs and not extra and not trecho:
        if not foco_img and not forcar_continuar:
            return _envelope(
                {"card": None},
                avisos=["Frente exclusivamente visual: pausado antes de chamar a IA para não inventar pergunta."],
                perguntas=[
                    {
                        "id": "foco_imagem",
                        "pergunta": "A frente deste card contém apenas imagem, sem texto. O que a pergunta deve cobrar sobre ela?",
                        "placeholder": "Ex.: Identificar o ritmo no ECG e conduta imediata",
                        "opcoes": [],
                        "obrigatoria": False,
                    }
                ],
            )
        if forcar_continuar or _is_no_info(foco_img):
            avisos.append("Card reestruturado apenas com base no verso (frente visual sem descrição fornecida).")

    norm_objetivo = str(objetivo or "").strip().lower()
    is_contextualizar = norm_objetivo == "contextualizar"
    deck_label = str(card.get("deck") or card.get("baralho") or "").strip()

    pedido_parts: list[str] = []
    if is_contextualizar:
        pedido_parts.append(
            "MODO CONTEXTUALIZAR DO ZERO (OBRIGATÓRIO):\n"
            "O aluno clicou em 'Contextualizar' porque quer entender onde este card se encaixa no assunto todo, "
            "mesmo que tenha esquecido a matéria.\n"
            "1) FRENTE: preserve a pergunta e os dados clínicos originais, adicionando no topo uma trilha discreta "
            "(sem spoiler da resposta): "
            '`<div style="text-align:center;margin-bottom:6px;"><span style="display:inline-block;font-size:11px;font-weight:600;letter-spacing:0.3px;opacity:0.78;background:rgba(128,128,128,0.12);padding:2px 9px;border-radius:999px;">📍 Especialidade › Tema › Subtema</span></div>`.\n'
            "2) VERSO PRINCIPAL: preserve a resposta direta no topo e a lógica existente (sem cortar dados clínicos nem inventar informações).\n"
            "3) GAVETA RECOLHÍVEL OBRIGATÓRIA (logo antes do rodapé do verso): inclua exatamente este bloco `<details>` "
            "para o aluno revisar o contexto completo quando quiser:\n"
            '`<details style="background:rgba(128,128,128,0.09);border:1px solid rgba(128,128,128,0.28);border-radius:8px;padding:8px 10px;margin-top:6px;margin-bottom:8px;text-align:left;font-size:13px;line-height:1.5;">'
            '<summary style="cursor:pointer;font-weight:bold;font-size:12.5px;color:#1e88e5;">🧭 Entender do zero (contexto &amp; mapa do tema)</summary>'
            '<div style="margin-top:6px;padding-top:6px;border-top:1px solid rgba(128,128,128,0.22);">'
            "▸ <b>Onde isso entra:</b> 1 frase situando o conceito dentro da classificação/algoritmo completo do tema<br>"
            "▸ <b>Base do raciocínio:</b> 1–2 frases explicando o mecanismo ou porquê desde o básico<br>"
            "▸ <b>Mapa rápido / diferencial:</b> contraste curto com os cenários ou graus vizinhos para não confundir na prova"
            "</div></details>`\n"
            "4) Para este modo contextualizado, o verso pode chegar a 1.200 caracteres (pois a gaveta fica recolhida)."
        )
        if extra and extra != "":
            pedido_parts.append("Diretriz complementar:\n" + extra)
    elif trecho:
        pedido_parts.append(f'Trecho selecionado pelo aluno: "{trecho}"')
        if extra:
            pedido_parts.append("Pedido do aluno:\n" + extra)
        else:
            pedido_parts.append("Pedido do aluno: melhore este trecho preservando o restante do card no padrão Flashcard V4.")
    elif extra:
        pedido_parts.append(
            "Pedido explícito do aluno (PRIORIDADE ABSOLUTA — obedeça rigorosamente, inclusive se pedir para sintetizar, encurtar ou remover tabelas/blocos excedentes):\n"
            + extra
        )
    else:
        pedido_parts.append(
            "Melhore este flashcard no padrão Flashcard V4 (revisão ativa, escrita inteligente para celular):\n"
            "- Escolha os módulos pelo TIPO do card (escore/critérios → tabela `.v4-table` com TODOS os parâmetros; comparação → `.v4-split` 2 colunas; conduta → `.v4-steps` verde; mecanismo causal → `.v4-flow` laranja). NÃO force um bloco genérico '💡 A LÓGICA' em cards de escore/tabela.\n"
            "- ZERO OMISSÃO CLÍNICA: corte gordura verbal e repetições, mas PRESERVE obrigatoriamente todos os parâmetros numéricos, valores de corte (FR, FC, PA, diurese, déficit de base, doses, faixas), exceções, atualizações de diretriz e qualquer mnemônico/macete já presente no card original.\n"
            "- Tópicos verticais obrigatórios: nunca esprema ≥ 3 critérios ou valores na mesma linha separados por vírgula ou dentro de parênteses."
        )

    is_already_v4 = bool(is_refinement or _card_looks_like_v4(frente_raw, verso_raw))
    require_multiple_blocks = wants_multiple_blocks(extra)

    if is_already_v4 and (extra or trecho) and not is_contextualizar:
        pedido_parts.append(
            "MODO REFINAMENTO DE RASCUNHO V4 (ATENÇÃO):\n"
            "- O card abaixo JÁ está formatado em Flashcard V4 (as classes `v4-*` mostram o layout visual atual exato).\n"
            "- Aplique DE FATO a mudança pedida pelo aluno sobre este rascunho — NÃO devolva o mesmo layout nem o mesmo texto inalterado.\n"
            "- Preserve o que o aluno não pediu para mudar.\n"
            '- No campo "nota_ia", descreva EXCLUSIVAMENTE o que você mudou NESTA rodada (nunca descreva badges, caixas ou formatações que já existiam no rascunho).'
        )
    if require_multiple_blocks:
        pedido_parts.append(
            "REGRA ESTRUTURAL OBRIGATÓRIA (MÚLTIPLOS MÓDULOS NO VERSO):\n"
            "O aluno pediu explicitamente para NÃO deixar o verso em um único bloco.\n"
            "Estruture o verso em **2 ou 3 módulos visuais V4 distintos e complementares** (além do rodapé `.v4-footer`), "
            "por exemplo: `.v4-ans` (veredito curto no topo) + `.v4-steps` (conduta/degraus em verde) ou `.v4-table` / `.v4-flow` / `.v4-trap`. "
            "É PROIBIDO concentrar todo o verso dentro de um único `<div class=\"v4-ans\">`."
        )

    pedido_parts.append(
        'Além de "frente", "verso" e "tags", inclua opcionalmente o campo "nota_ia" no JSON '
        "(1 a 2 frases curtas sobre a melhoria aplicada)."
    )

    front_for_ai = compact_v4_html_for_ai(clean_front_raw) if clean_front_raw else "(apenas imagem)"
    back_for_ai = compact_v4_html_for_ai(verso_raw)

    user_prompt = (
        "\n\n".join(pedido_parts)
        + f"\n\nFrente atual:\n{front_for_ai}"
        + f"\n\nVerso atual:\n{back_for_ai}"
        + (f"\n\nBaralho atual: {deck_label}" if deck_label else "")
        + f"\n\nTags atuais: {', '.join(sanitize_tags(card.get('tags'))) or 'nenhuma'}"
    )

    def _has_empty_table_cell(html_str: str) -> bool:
        for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", str(html_str or ""), flags=re.IGNORECASE | re.DOTALL):
            txt = html_to_text(cell).strip()
            if not txt:
                return True
        return False

    def _norm_html_cmp(html_str: str) -> str:
        return re.sub(r"\s+", " ", sanitize_free_html(html_str)).strip()

    def _extract_clinical_numbers(html_str: str) -> set[str]:
        plain = html_to_text(str(html_str or ""))
        # Remove anos entre parênteses (ex.: 2018, 2025) e unidades isoladas para focar em valores/cortes clínicos
        cleaned = re.sub(r"\b(?:19|20)\d{2}\b", " ", plain)
        nums: set[str] = set()
        for raw_n in re.findall(r"\d+(?:[.,]\d+)?", cleaned):
            norm = raw_n.replace(".", "").replace(",", ".")
            if norm.endswith(".0"):
                norm = norm[:-2]
            if norm:
                nums.add(norm)
        return nums

    def _find_clinical_omission_issue(orig_html: str, new_html: str) -> str:
        orig_nums = _extract_clinical_numbers(orig_html)
        if len(orig_nums) < 5:
            return ""
        new_nums = _extract_clinical_numbers(new_html)
        kept = orig_nums & new_nums
        if len(kept) / float(len(orig_nums)) < 0.70:
            missing = sorted(orig_nums - new_nums)[:8]
            return (
                "Omissão clínica detectada: o verso novo apagou múltiplos valores numéricos/cortes do card original "
                f"(faltando: {', '.join(missing)}). Preserve TODOS os critérios, parâmetros numéricos e cortes do original em tabela ou tópicos verticais."
            )
        return ""

    allow_shorten = bool(
        re.search(
            r"\b(encurt\w*|resum\w*|sintetiz\w*|enxug\w*|curt\w*|remov\w*|tir\w*|apag\w*|cort\w*|simplifi\w*)\b",
            extra,
            flags=re.IGNORECASE,
        )
    )
    orig_front_cmp = _norm_html_cmp(clean_front_raw) if clean_front_raw else ""
    orig_back_cmp = _norm_html_cmp(verso_raw) if verso_raw else ""
    require_vertical_stack = wants_vertical_stacking(extra)

    def _validate_single(obj: Any) -> tuple[bool, str]:
        if isinstance(obj, list) and obj and isinstance(obj[0], dict):
            obj = obj[0]
        if isinstance(obj, dict) and isinstance(obj.get("cards"), list) and obj["cards"]:
            obj = obj["cards"][0]
        if not isinstance(obj, dict) or not str(obj.get("frente", "")).strip() or not str(obj.get("verso", "")).strip():
            return False, "JSON precisa conter frente e verso em HTML V4."
        frente_out = str(obj.get("frente", ""))
        verso_out = str(obj.get("verso", ""))
        if _has_empty_table_cell(verso_out):
            return False, "Tabela ou subcard com célula vazia; preencha todas as colunas completamente."
        if is_contextualizar and "<details" not in verso_out.lower():
            return False, "No modo contextualizar, inclua a gaveta recolhível <details> '🧭 Entender do zero' no verso."
        cramped = has_cramped_parenthetical_list(verso_out, min_items=4)
        if cramped and (require_vertical_stack or not allow_shorten):
            return (
                False,
                "Critérios/itens ainda estão espremidos dentro de parênteses na mesma linha "
                f"({cramped[0][:80]}). Desmembre OBRIGATORIAMENTE em tópicos verticais (um item por linha com ▸ ...<br> ou <li>).",
            )
        if not allow_shorten and not trecho:
            omission_err = _find_clinical_omission_issue(verso_raw, verso_out)
            if omission_err:
                return False, omission_err
        if require_multiple_blocks and count_v4_verso_modules(verso_out) < 2:
            return (
                False,
                "O aluno pediu explicitamente para NÃO deixar o verso em apenas 1 bloco. "
                "Separe o verso em pelo menos 2 módulos visuais V4 distintos (ex.: .v4-ans para o veredito direto + .v4-steps, .v4-table, .v4-flow ou .v4-trap), além do rodapé.",
            )
        if is_already_v4 and (extra or trecho) and not is_contextualizar:
            if _norm_html_cmp(frente_out) == orig_front_cmp and _norm_html_cmp(verso_out) == orig_back_cmp:
                return (
                    False,
                    "O card retornado é idêntico ao rascunho atual, sem aplicar o ajuste pedido pelo aluno. "
                    "Aplique de fato a alteração solicitada no HTML do card.",
                )
        return True, ""

    edit_profile = _classify_card_edit_intent(
        extra,
        trecho,
        norm_objetivo,
        has_images=bool(front_imgs or back_imgs),
    )
    is_simple_edit = edit_profile == "simple_card_edit"

    attach_vision = _should_attach_card_vision(
        extra,
        trecho,
        is_simple_edit=is_simple_edit,
        has_front_text=bool(front_txt),
    )
    eff_timeout = max(float(timeout_s or 0.0), 20.0)
    t_wf = time.perf_counter()
    vision_contents = (
        _build_card_vision_contents(
            str(card.get("frente") or ""),
            str(card.get("verso") or ""),
            user_prompt,
        )
        if attach_vision
        else user_prompt
    )
    t_gen = time.perf_counter()
    parsed, raw_resp = router.generate_json(
        vision_contents,
        fast=is_simple_edit,
        prefer_openrouter=bool(prefer_openrouter and not is_simple_edit),
        use_paid_gemini=False,
        gemini_models=["gemini-3.5-flash-lite"] if is_simple_edit else list(CARD_GEMINI_CASCADE),
        thinking_level="LOW" if is_simple_edit else "MEDIUM",
        validator=_validate_single,
        system_instruction=V4_DIRECT_HTML_SYSTEM,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=15.0 if is_simple_edit else eff_timeout,
        gemini_budget_s=8.0 if is_simple_edit else 30.0,
        openrouter_max_tokens=4096 if is_simple_edit else 8192,
        max_output_tokens=4096 if is_simple_edit else 8192,
        task_profile=edit_profile,
    )
    primary_elapsed = time.perf_counter() - t_gen
    etapas: list[dict[str, Any]] = [
        _stage_from_resp(
            "geracao",
            "Ajuste rápido V4" if is_simple_edit else "Otimização V4",
            raw_resp,
            elapsed_s=primary_elapsed,
        )
    ]
    extra_resps: list[AIResponse] = []
    if _is_response_truncated(raw_resp):
        logger.warning(
            "optimize_v4_card truncado (finish_reason=%r); executando 1 retry com max_output_tokens=12288.",
            getattr(raw_resp, "finish_reason", ""),
        )
        t_retry = time.perf_counter()
        try:
            retry_prompt = (
                "A resposta anterior foi truncada no meio. Retorne o JSON completo com TODAS as células, tabelas e caixas preenchidas, sem cortar nada.\n\n"
                + user_prompt
            )
            retry_contents = (
                _build_card_vision_contents(
                    str(card.get("frente") or ""),
                    str(card.get("verso") or ""),
                    retry_prompt,
                )
                if attach_vision
                else retry_prompt
            )
            parsed_r, resp_r = router.generate_json(
                retry_contents,
                fast=False,
                prefer_openrouter=False,
                use_paid_gemini=False,
                gemini_models=list(CARD_GEMINI_CASCADE),
                thinking_level="MEDIUM",
                validator=_validate_single,
                system_instruction=V4_DIRECT_HTML_SYSTEM,
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=max(eff_timeout, 32.0),
                gemini_budget_s=28.0,
                openrouter_max_tokens=8192,
                max_output_tokens=12288,
                task_profile="deep_card",
            )
            retry_elapsed = time.perf_counter() - t_retry
            used_retry = not _is_response_truncated(resp_r) or len(str(resp_r.text or "")) >= len(str(raw_resp.text or ""))
            etapas.append(
                _stage_from_resp(
                    "retry_truncamento",
                    "Retry (resposta truncada)",
                    resp_r,
                    elapsed_s=retry_elapsed,
                    status="ok" if used_retry else "erro",
                    detail="substituiu resposta truncada" if used_retry else "mantida resposta anterior",
                )
            )
            if used_retry:
                extra_resps.append(raw_resp)
                parsed, raw_resp = parsed_r, resp_r
            else:
                extra_resps.append(resp_r)
        except Exception as exc:
            retry_elapsed = time.perf_counter() - t_retry
            etapas.append(
                {
                    "stage": "retry_truncamento",
                    "label": "Retry (resposta truncada)",
                    "provider": str(getattr(raw_resp, "provider", "") or ""),
                    "model": str(getattr(raw_resp, "model", "") or ""),
                    "elapsed_s": round(retry_elapsed, 2),
                    "status": "erro",
                    "detail": f"falhou — mantida anterior: {str(exc)[:80]}",
                    "failovers": len(getattr(exc, "attempts", None) or []),
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "cached_tokens": 0,
                    "reasoning_tokens": 0,
                    "cost_usd": 0.0,
                    "cost_source": "free_tier",
                }
            )
            logger.warning("Retry de truncamento em optimize_v4_card falhou (%s); mantendo resposta anterior.", exc)
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        parsed = parsed[0]
    if isinstance(parsed, dict) and isinstance(parsed.get("cards"), list) and parsed["cards"]:
        parsed = parsed["cards"][0]

    nota_ia = str(parsed.get("nota_ia") or "").strip() if isinstance(parsed, dict) else ""

    updated = build_free_html_card(
        parsed,
        origem=f"Flashcard V4 ({raw_resp.model})",
        note_id=card.get("note_id"),
        fallback_tags=sanitize_tags(card.get("tags")),
        preserved_front_imgs=front_imgs,
        preserved_back_imgs=back_imgs,
    )
    rev_cards, rev_stages, rev_resps = _proofread_cards_ptbr_meta(
        [updated], keys=keys, extra_keys=extra_keys, router=router, source_model=str(raw_resp.model or "")
    )
    updated = rev_cards[0]
    etapas.extend(rev_stages)
    extra_resps.extend(rev_resps)
    merged_resp = _merge_pipeline_response(raw_resp, extra_resps, total_wall_s=time.perf_counter() - t_wf)
    return _envelope(
        {"card": updated, "nota_ia": nota_ia},
        avisos=avisos,
        resp=merged_resp,
        etapas=etapas,
        primary_elapsed_s=primary_elapsed,
    )


def _card_looks_like_v4(frente_html: str, verso_html: str) -> bool:
    """Heurística leve para detectar se o card já está estruturado no padrão visual V4."""
    v = str(verso_html or "").lower()
    if not v:
        return False
    has_v4_box = (
        "border-left:4px solid" in v
        or "border-left: 4px solid" in v
        or "rgba(30,136,229" in v
        or "rgba(251,140,0" in v
        or "rgba(67,160,71" in v
        or "rgba(229,57,53" in v
    )
    return has_v4_box


def optimize_v4_cards_batch(
    cards: list[dict[str, Any]],
    *,
    skip_already_v4: bool = True,
    study_mode: str = "rapida",
    free_only: bool = False,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 48.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """Pré-otimiza um lote de até 5 cards só-texto em 1 única chamada (Gemini Grátis 1 tentativa -> Gemini Pago Flex 50% OFF + cache 95%).
    Cards com <img> são sempre ignorados no lote (permanecem para otimização 1-a-1 com visão)."""
    raw_list = [c for c in (cards or []) if isinstance(c, dict)][:5]
    if not raw_list:
        return _envelope(
            {"drafts": {}, "notas": {}, "skipped_ids": [], "processed_count": 0},
            avisos=["Nenhum card enviado para otimização em lote."],
        )

    def _strip_styles_for_batch(html_str: str) -> str:
        cleaned = re.sub(r'\s+(?:style|class)\s*=\s*(?:"[^"]*"|\'[^\']*\')', "", str(html_str or ""), flags=re.IGNORECASE)
        return re.sub(r"\s{2,}", " ", cleaned).strip()

    eligible: list[tuple[str, dict[str, Any]]] = []
    skipped_ids: list[str] = []
    for idx, c in enumerate(raw_list, start=1):
        bkey = str(c.get("batch_key") or c.get("review_key") or c.get("card_id") or c.get("note_id") or f"item_{idx}").strip()
        frente_raw = str(c.get("frente") or "")
        verso_raw = str(c.get("verso") or "")
        if "<img" in frente_raw.lower() or "<img" in verso_raw.lower():
            skipped_ids.append(bkey)
            continue
        if not html_to_text(frente_raw).strip():
            skipped_ids.append(bkey)
            continue
        if skip_already_v4 and _card_looks_like_v4(frente_raw, verso_raw):
            skipped_ids.append(bkey)
            continue
        eligible.append((bkey, c))

    if not eligible:
        return _envelope(
            {"drafts": {}, "notas": {}, "skipped_ids": skipped_ids, "processed_count": 0},
            avisos=["Todos os cards do lote foram pulados (possuem imagem ou já estão em V4)."],
        )

    blocks: list[str] = []
    for bkey, c in eligible:
        clean_front, _ = strip_trilha_pill_html(str(c.get("frente") or ""))
        f_ai = _strip_styles_for_batch(clean_front)
        v_ai = _strip_styles_for_batch(str(c.get("verso") or ""))
        deck_lbl = str(c.get("deck") or c.get("baralho") or "").strip()
        tags_lbl = ", ".join(sanitize_tags(c.get("tags"))) or "nenhuma"
        blocks.append(
            f"[CARD batch_key=\"{bkey}\"]\n"
            f"Baralho: {deck_lbl or 'não informado'}\n"
            f"Tags: {tags_lbl}\n"
            f"Frente atual: {f_ai[:1400]}\n"
            f"Verso atual: {v_ai[:2600]}"
        )

    user_prompt = (
        f"TAREFA EM LOTE: Otimize os {len(eligible)} flashcards abaixo no padrão Flashcard V4 (revisão ativa para celular, "
        "critérios/listas empilhados verticalmente — NUNCA esprema ≥ 3 critérios dentro de parênteses na mesma linha — e rigor clínico).\n"
        "PRESERVE obrigatoriamente qualquer mnemônico, acrônimo ou macete já presente no card original (no bloco roxo v4-mnem ou integrado aos critérios).\n"
        "Preserve 100% o campo `batch_key` exato de cada card na resposta.\n"
        'Responda EXCLUSIVAMENTE com JSON válido no formato:\n'
        '{"cards": [{"batch_key": "...", "frente": "<html inline V4>", "verso": "<html inline V4 com rodape discreto>", '
        '"tags": ["Especialidade::Subtema"], "nota_ia": "1 frase curta do ajuste"}]}\n\n'
        + "\n\n---\n\n".join(blocks)
    )

    valid_keys = {bkey for bkey, _ in eligible}

    def _validate_batch_opt(obj: Any) -> tuple[bool, str]:
        if isinstance(obj, list):
            items = obj
        elif isinstance(obj, dict) and isinstance(obj.get("cards"), list):
            items = obj["cards"]
        else:
            return False, "Esperado objeto JSON com lista 'cards'."
        matched = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            f = str(item.get("frente") or "").strip()
            v = str(item.get("verso") or "").strip()
            if f and v:
                matched += 1
        if matched == 0:
            return False, "Nenhum card válido retornado no lote."
        return True, ""

    paid_key_ready = (not free_only) and bool(get_active_gemini_paid_key()) and not (
        hasattr(router, "is_paid_daily_cap_exceeded") and router.is_paid_daily_cap_exceeded()
    )
    t_wf = time.perf_counter()
    parsed, raw_resp = router.generate_json(
        user_prompt,
        fast=False,
        prefer_openrouter=False,
        skip_free_gemini=paid_key_ready,
        use_paid_gemini=not free_only,
        use_openrouter=not free_only,
        paid_service_tier="flex",
        allow_flex_fallback_to_standard=False,
        paid_flex_timeout_s=105.0,
        paid_gemini_models=list(CARD_GEMINI_CASCADE),
        paid_thinking_level="HIGH",
        gemini_models=list(CARD_GEMINI_CASCADE),
        thinking_level="MEDIUM",
        validator=_validate_batch_opt,
        system_instruction=V4_DIRECT_HTML_SYSTEM,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=max(float(timeout_s or 0.0), 105.0),
        gemini_budget_s=90.0 if free_only else 35.0,
        openrouter_max_tokens=12288,
        max_output_tokens=16384,
        task_profile="batch_volume",
    )
    elapsed = time.perf_counter() - t_wf

    raw_out = parsed if isinstance(parsed, list) else (parsed.get("cards") if isinstance(parsed, dict) else [])
    orig_by_key = {bkey: c for bkey, c in eligible}
    drafts: dict[str, dict[str, Any]] = {}
    notas: dict[str, str] = {}

    for pos, item in enumerate(raw_out or []):
        if not isinstance(item, dict):
            continue
        bkey = str(item.get("batch_key") or "").strip()
        if bkey not in valid_keys:
            if pos < len(eligible):
                bkey = eligible[pos][0]
            else:
                continue
        if bkey in drafts:
            continue
        orig = orig_by_key[bkey]
        if not str(item.get("frente") or "").strip() or not str(item.get("verso") or "").strip():
            continue
        built = build_free_html_card(
            item,
            origem=f"Lote V4 Flex ({raw_resp.model})",
            note_id=orig.get("note_id"),
            fallback_tags=sanitize_tags(orig.get("tags")),
        )
        if orig.get("card_id") is not None:
            built["card_id"] = orig.get("card_id")
        deck_orig = str(orig.get("deck") or orig.get("baralho") or "").strip()
        if deck_orig:
            built["deck"] = deck_orig
        # Filtro determinístico local PT-BR (0ms, R$ 0)
        f_fix, _ = sanitize_ptbr_medical_slang(str(built.get("frente") or ""))
        v_fix, _ = sanitize_ptbr_medical_slang(str(built.get("verso") or ""))
        built["frente"] = f_fix
        built["verso"] = v_fix
        _refresh_card_plain_fields(built)
        drafts[bkey] = built
        notas[bkey] = str(item.get("nota_ia") or "").strip()

    etapas = [
        _stage_from_resp(
            "lote_flex",
            f"Lote Flex ({len(drafts)} card(s))",
            raw_resp,
            elapsed_s=elapsed,
            status="ok",
            detail=f"{len(drafts)}/{len(eligible)} otimizado(s)",
        )
    ]
    return _envelope(
        {
            "drafts": drafts,
            "notas": notas,
            "skipped_ids": skipped_ids,
            "processed_count": len(drafts),
        },
        resp=raw_resp,
        etapas=etapas,
        primary_elapsed_s=elapsed,
    )


CARD_CHAT_SYSTEM = (
    "Você é o tutor médico colega especialista em Residência Médica brasileira e criador de Flashcards V4.\n"
    "Você está em uma conversa direta multi-turno com o aluno sobre UM flashcard específico (e suas imagens, se houver).\n\n"
    "CONTRATO DE SAÍDA OBRIGATÓRIO — Responda EXCLUSIVAMENTE com um JSON válido no formato:\n"
    "{\n"
    '  "resposta_usuario": "Resposta direta, clara e clinicamente fundamentada fora do card (responde dúvidas, confirma ou corrige interpretações do aluno e explica o raciocínio ou o que mudou).",\n'
    '  "atualizou_card": false,\n'
    '  "resumo_mudanca": "",\n'
    '  "card": null\n'
    "}\n\n"
    "REGRAS OBRIGATÓRIAS:\n"
    "1. PERGUNTA, DÚVIDA OU VALIDAÇÃO SEM PEDIDO DE EDIÇÃO: Se o aluno apenas fizer uma pergunta, pedir explicação do raciocínio ou conferir se interpretou corretamente (ex.: \"entendi certo que X?\"), responda de forma objetiva e fundamentada em \"resposta_usuario\" e retorne OBRIGATORIAMENTE \"atualizou_card\": false, \"resumo_mudanca\": \"\" e \"card\": null. NÃO reescreva o card sem necessidade.\n"
    "2. PEDIDO DE ALTERAÇÃO NO CARD (OU DÚVIDA + EDIÇÃO): Se o aluno pedir explicitamente uma alteração no card (ex.: deixar mais enxuto, ajustar dose/critério, adicionar pegadinha, reestruturar, aplicar ajuste), responda e explique o que mudou em \"resposta_usuario\", marque \"atualizou_card\": true, preencha \"resumo_mudanca\" (1 frase curta e direta) e devolva \"card\": {\"frente\": \"<html inline V4>\", \"verso\": \"<html inline V4>\", \"rodape\": \"Especialidade / Subtema\", \"tags\": [\"Especialidade::Subtema\"]} seguindo integralmente o padrão Flashcard V4 abaixo — sem células <td> vazias e preservando imagens originais do card (nunca invente novas tags <img>).\n"
    "3. RIGOR CLÍNICO E POSTURA CONTRA TEIMOSIA: Se o aluno estiver errado em um ponto clínico/médico objetivo, corrija com clareza e candura de colega médico (sem bajulação nem rodeios). Porém, NUNCA defenda automaticamente o texto atual do card como se fosse infalível.\n"
    "4. REVISÃO DE PORTUGUÊS, GRAFIA E CLAREZA (ZERO DEFENSIVIDADE): Se o aluno apontar erro de grafia, concordância, gíria ou termo estranho no card, audite o card palavra por palavra do zero segundo a norma padrão do português (VOLP/ABL). Gírias médicas coloquiais não dicionarizadas (ex.: 'choquear', 'trombolisar') NÃO são corretas no texto escrito de um flashcard — reconheça com transparência, explique brevemente (jargão falado vs. norma culta) e já sugira ou aplique (se o aluno pedir ajuste) a forma padrão (ex.: 'entrar em choque', 'evoluir com choque').\n"
    "5. VISÃO COMPUTACIONAL: Se houver imagens (<img>) anexadas no card, analise os pixels reais para responder perguntas sobre ECG, RX, TC, fotos clínicas ou diagramas e preserve as URLs originais (src) ao editar.\n"
    "6. RACIOCÍNIO INTERNO OBJETIVO: valide os pontos clínicos de forma direta e curta; NÃO rascunhe nem reescreva o HTML inteiro no raciocínio interno antes de emitir o JSON final.\n\n"
    "=== PADRÃO VISUAL FLASHCARD V4 (aplicável apenas quando atualizou_card=true) ===\n"
    + V4_DIRECT_HTML_SYSTEM
)


def _has_empty_td_cell(html_str: str) -> bool:
    for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", str(html_str or ""), flags=re.IGNORECASE | re.DOTALL):
        if not html_to_text(cell).strip():
            return True
    return False


def chat_v4_card(
    card_atual: dict[str, Any],
    mensagem: str,
    *,
    card_original: dict[str, Any] | None = None,
    historico: list[dict[str, Any]] | None = None,
    trecho_selecionado: str = "",
    contexto_extra: str = "",
    study_mode: str = "rapida",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 28.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """Chat multi-turno direto com a IA sobre um flashcard V4 (dúvidas clínicas + edições iterativas)."""
    msg_clean = str(mensagem or "").strip()
    if not msg_clean:
        return _envelope(
            {
                "resposta_usuario": "Envie uma dúvida clínica ou pedido de ajuste sobre este card.",
                "atualizou_card": False,
                "resumo_mudanca": "",
                "card": None,
            },
            avisos=["Mensagem vazia."],
        )

    cur = card_atual if isinstance(card_atual, dict) else {}
    orig = card_original if isinstance(card_original, dict) else None
    norm_mode = _normalize_study_mode(study_mode)

    frente_raw = str(cur.get("frente") or "")
    verso_raw = str(cur.get("verso") or "")
    clean_front_raw, _ = strip_trilha_pill_html(frente_raw)
    front_imgs = _extract_preserved_card_images(frente_raw)
    back_imgs = _extract_preserved_card_images(verso_raw)
    tags_cur = sanitize_tags(cur.get("tags"))
    deck_cur = str(cur.get("deck") or (orig.get("deck") if orig else "") or "").strip()

    # Sanitiza histórico em turnos reais user/assistant (últimas 10 mensagens)
    history_messages: list[dict[str, str]] = []
    for item in (historico or [])[-10:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        if role not in ("user", "assistant"):
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        if len(content) > 1500:
            content = content[:1500].rstrip() + "..."
        history_messages.append({"role": role, "content": content})

    mode_note = (
        "Modo de estudo: estratégica (aprofunde raciocínio fisiopatológico, critérios e pegadinhas quando relevante)."
        if norm_mode == "estrategica"
        else "Modo de estudo: rápida (seja conciso, direto e escaneável)."
    )

    parts: list[str] = [mode_note]

    parts.append(
        "=== CARD ATUAL (estado vivo) ===\n"
        f"Frente atual:\n{clean_front_raw or '(apenas imagem)'}\n\n"
        f"Verso atual:\n{verso_raw or '(vazio)'}\n\n"
        f"Tags atuais: {', '.join(tags_cur) or 'nenhuma'}"
    )

    if orig and (
        str(orig.get("frente") or "").strip() != frente_raw.strip()
        or str(orig.get("verso") or "").strip() != verso_raw.strip()
    ):
        orig_front_plain = html_to_text(str(orig.get("frente") or "")).strip()[:600]
        orig_back_plain = html_to_text(str(orig.get("verso") or "")).strip()[:900]
        parts.append(
            "=== CARD ORIGINAL (resumo do ponto de partida) ===\n"
            f"Frente original: {orig_front_plain or '(sem texto)'}\n"
            f"Verso original: {orig_back_plain or '(sem texto)'}"
        )

    ctx_extra = str(contexto_extra or "").strip()
    if ctx_extra:
        parts.append(f"=== CONTEXTO ADICIONAL (FRAGMENTO / ORIGEM) ===\n{ctx_extra}")

    trecho = str(trecho_selecionado or "").strip()
    if trecho:
        parts.append(f'=== TRECHO SELECIONADO PELO ALUNO ===\n"{trecho}"')

    t_wf = time.perf_counter()
    etapas: list[dict[str, Any]] = []
    extra_resps: list[AIResponse] = []

    cross_audit, audit_stage, audit_resp = _maybe_cross_audit_card_challenge_meta(
        frente_plain=html_to_text(clean_front_raw).strip(),
        verso_plain=html_to_text(verso_raw).strip(),
        mensagem=msg_clean,
        history_messages=history_messages,
        trecho=trecho,
        keys=keys,
        extra_keys=extra_keys,
        router=router,
    )
    if audit_stage is not None:
        etapas.append(audit_stage)
    if audit_resp is not None:
        extra_resps.append(audit_resp)
    if cross_audit:
        parts.append(
            "=== PARECER INDEPENDENTE DE AUDITORIA (LEITURA OBRIGATÓRIA) ===\n"
            f"{cross_audit}\n"
            "Se este parecer apontar erro, gíria não dicionarizada ou razão do aluno, reconheça com transparência, "
            "não defenda o texto anterior e sugira ou aplique a correção padrão."
        )

    parts.append(f"=== MENSAGEM ATUAL DO ALUNO ===\n{msg_clean}")
    user_prompt = "\n\n".join(parts)

    require_vertical_stack = wants_vertical_stacking(msg_clean)
    require_multiple_blocks = wants_multiple_blocks(msg_clean)
    is_challenge_msg = bool(_CHAT_CHALLENGE_RE.search(msg_clean))
    is_simple_chat_edit = (
        not is_challenge_msg
        and _classify_card_edit_intent(msg_clean, trecho, "", has_images=bool(front_imgs or back_imgs))
        == "simple_card_edit"
    )

    def _validate_chat(obj: Any) -> tuple[bool, str]:
        if not isinstance(obj, dict):
            return False, "Resposta precisa ser um objeto JSON."
        resp_txt = str(obj.get("resposta_usuario") or "").strip()
        if not resp_txt:
            return False, "Campo resposta_usuario é obrigatório e não pode estar vazio."
        atualizou = bool(obj.get("atualizou_card", False))
        if atualizou:
            c = obj.get("card")
            if not isinstance(c, dict):
                return False, "Quando atualizou_card=true, o campo card deve ser um objeto com frente e verso."
            cf = str(c.get("frente") or "").strip()
            cv = str(c.get("verso") or "").strip()
            if not cf or not cv:
                return False, "Quando atualizou_card=true, card.frente e card.verso são obrigatórios."
            if _has_empty_td_cell(cv):
                return False, "Tabela ou subcard com célula <td> vazia; preencha todas as colunas completamente."
            if require_vertical_stack:
                cramped = has_cramped_parenthetical_list(cv, min_items=4)
                if cramped:
                    return (
                        False,
                        "Critérios/itens ainda estão espremidos dentro de parênteses na mesma linha "
                        f"({cramped[0][:80]}). Empilhe cada critério em tópico vertical (▸ ...<br> ou <li>).",
                    )
            if require_multiple_blocks and count_v4_verso_modules(cv) < 2:
                return (
                    False,
                    "O aluno pediu explicitamente para NÃO deixar o verso em apenas 1 bloco. "
                    "Separe o verso em pelo menos 2 módulos visuais V4 distintos (ex.: .v4-ans + .v4-steps, .v4-table, .v4-flow ou .v4-trap), além do rodapé.",
                )
        return True, ""

    eff_timeout = max(float(timeout_s or 0.0), 28.0)
    vision_contents = _build_card_vision_contents(frente_raw, verso_raw, user_prompt)
    max_toks = 10240 if norm_mode == "estrategica" else 8192
    chat_thinking = "LOW" if is_simple_chat_edit else ("HIGH" if (is_challenge_msg or norm_mode == "estrategica") else "MEDIUM")
    chat_profile = "simple_card_edit" if is_simple_chat_edit else "active_study_chat"
    chat_models = ["gemini-3.5-flash-lite"] if is_simple_chat_edit else list(CHAT_GEMINI_CASCADE)

    t_chat = time.perf_counter()
    parsed, raw_resp = router.generate_json(
        vision_contents,
        fast=is_simple_chat_edit,
        prefer_openrouter=False,
        use_paid_gemini=False,
        gemini_models=chat_models,
        thinking_level=chat_thinking,
        validator=_validate_chat,
        system_instruction=CARD_CHAT_SYSTEM,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=15.0 if is_simple_chat_edit else eff_timeout,
        gemini_budget_s=8.0 if is_simple_chat_edit else 35.0,
        openrouter_max_tokens=4096 if is_simple_chat_edit else max_toks,
        max_output_tokens=4096 if is_simple_chat_edit else max_toks,
        task_profile=chat_profile,
        reasoning_effort=None if is_simple_chat_edit else "medium",
        history_messages=history_messages or None,
    )
    primary_elapsed = time.perf_counter() - t_chat
    etapas.append(_stage_from_resp("chat", "Tutor do card", raw_resp, elapsed_s=primary_elapsed))
    if _is_response_truncated(raw_resp):
        retry_toks = max(max_toks + 4096, 12288)
        logger.warning(
            "chat_v4_card truncado (finish_reason=%r); executando 1 retry com max_tokens=%d.",
            getattr(raw_resp, "finish_reason", ""),
            retry_toks,
        )
        t_retry = time.perf_counter()
        try:
            retry_contents = _build_card_vision_contents(
                frente_raw,
                verso_raw,
                "A resposta anterior foi truncada no meio. Retorne o JSON completo sem cortar nenhuma palavra ou tag HTML.\n\n"
                + user_prompt,
            )
            parsed_r, resp_r = router.generate_json(
                retry_contents,
                fast=False,
                prefer_openrouter=False,
                use_paid_gemini=False,
                gemini_models=list(CHAT_GEMINI_CASCADE),
                thinking_level="MEDIUM",
                validator=_validate_chat,
                system_instruction=CARD_CHAT_SYSTEM,
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=eff_timeout,
                gemini_budget_s=28.0,
                openrouter_max_tokens=retry_toks,
                max_output_tokens=retry_toks,
                task_profile="active_study_chat",
                reasoning_effort="medium",
                history_messages=history_messages or None,
            )
            retry_elapsed = time.perf_counter() - t_retry
            used_retry = not _is_response_truncated(resp_r) or len(str(resp_r.text or "")) >= len(str(raw_resp.text or ""))
            etapas.append(
                _stage_from_resp(
                    "retry_truncamento",
                    "Retry (truncamento)",
                    resp_r,
                    elapsed_s=retry_elapsed,
                    status="applied" if used_retry else "skipped",
                    detail="Resposta completa obtida no retry" if used_retry else "Mantida resposta anterior",
                )
            )
            if used_retry:
                extra_resps.append(raw_resp)
                parsed, raw_resp = parsed_r, resp_r
            else:
                extra_resps.append(resp_r)
        except Exception as exc:
            logger.warning("Retry de truncamento em chat_v4_card falhou (%s); mantendo resposta anterior.", exc)

    resposta_usuario = str(parsed.get("resposta_usuario") or "").strip()
    atualizou_card = bool(parsed.get("atualizou_card", False))
    resumo_mudanca = str(parsed.get("resumo_mudanca") or "").strip() if atualizou_card else ""
    updated_card: dict[str, Any] | None = None

    if atualizou_card and isinstance(parsed.get("card"), dict):
        model_label = getattr(raw_resp, "model", "") or "IA"
        updated_card = build_free_html_card(
            parsed["card"],
            origem=f"Flashcard V4 ({model_label})",
            note_id=cur.get("note_id") if cur.get("note_id") is not None else (orig.get("note_id") if orig else None),
            fallback_tags=tags_cur or sanitize_tags(orig.get("tags") if orig else None),
            preserved_front_imgs=front_imgs,
            preserved_back_imgs=back_imgs,
        )
        # Mantém identificadores de estudo e deck coerentes (sem sobrescrever deck)
        card_id_keep = cur.get("card_id") if cur.get("card_id") is not None else (orig.get("card_id") if orig else None)
        if card_id_keep is not None:
            updated_card["card_id"] = card_id_keep
        if deck_cur:
            updated_card["deck"] = deck_cur
        if not updated_card.get("tags") and tags_cur:
            updated_card["tags"] = tags_cur
        rev_cards, rev_stages, rev_resps = _proofread_cards_ptbr_meta(
            [updated_card], keys=keys, extra_keys=extra_keys, router=router, source_model=str(raw_resp.model or "")
        )
        updated_card = rev_cards[0]
        etapas.extend(rev_stages)
        extra_resps.extend(rev_resps)

    merged_resp = _merge_pipeline_response(raw_resp, extra_resps, total_wall_s=time.perf_counter() - t_wf)
    grounding_sources = list(getattr(merged_resp, "grounding_sources", None) or [])
    return _envelope(
        {
            "resposta_usuario": resposta_usuario,
            "atualizou_card": atualizou_card and updated_card is not None,
            "resumo_mudanca": resumo_mudanca,
            "card": updated_card,
            "grounding_sources": grounding_sources,
        },
        resp=merged_resp,
        etapas=etapas,
        primary_elapsed_s=primary_elapsed,
    )



SPLIT_PLAN_SYSTEM = """Você é um especialista em Anki de alta performance para Residência Médica brasileira (princípio do conhecimento mínimo / cards atômicos).
Sua tarefa é analisar UM flashcard existente e decidir se vale fragmentá-lo em 2 ou mais cards independentes, curtos, didáticos e diretos (cada um testando UM único conceito-chave compreensível, respondível em 5–15 segundos).

Regras obrigatórias de atomização inteligente:
1. Não invente dados clínicos fora do card original. Distribua TODOS os dados relevantes do original (valores de corte, prazos, critérios, exceções e pegadinhas) no campo "manter_conteudo" dos fragmentos para que nada se perca na divisão.
2. NUNCA fatie o texto mecanicamente ("parte 1", "parte 2"). Separe por eixo cognitivo real: ex. (a) Regra geral / Diagnóstico, (b) Critérios / Valores de corte, (c) Conduta / Esquema terapêutico, (d) Exceção / Pegadinha de prova, (e) Fisiopatologia / Por quê.
3. Deixe o conceito-chave compreensível em cada fragmento: no campo "foco", explicite QUAL é a lógica ou gatilho central que o aluno deve dominar (não apenas um rótulo genérico).
4. Se o card já for atômico e enxuto (1 único alvo de memória claro), retorne "vale_fragmentar": false, "fragmentos": [] e explique em 1 frase no campo "motivo".
5. Quando valer fragmentar, gere entre 2 e N fragmentos realmente distintos (onde N é o máximo pedido), sem sobreposição desnecessária.
6. Cada "frente_sugerida" deve ser autocontida, sem spoiler da resposta, e deixar explícito o que o aluno precisa responder (ex.: "critérios", "janela ideal", "esquema", "indicações", "por quê").
7. Se o card original tiver imagens, marque "incluir_imagens": true apenas nos fragmentos que realmente dependem da imagem.
8. Responda exclusivamente em JSON válido seguindo exatamente este schema:
{
  "vale_fragmentar": true,
  "motivo": "Explicação curta (1 frase) do porquê dividir em fragmentos melhora o entendimento e a retenção.",
  "fragmentos": [
    {
      "titulo": "Rótulo curto (3 a 7 palavras)",
      "tipo": "CONDUTA",
      "foco": "Conceito-chave e lógica/gatilho exato de memória que este card deve ensinar e cobrar.",
      "manter_conteudo": "Fatos, números, critérios e exceções do card original que precisam aparecer neste card.",
      "frente_sugerida": "Pergunta direta, autocontida e sem spoiler sugerida para a frente do card.",
      "incluir_imagens": false
    }
  ]
}"""


def plan_v4_card_split(
    card: dict[str, Any],
    *,
    instrucao_extra: str = "",
    max_fragmentos: int = 4,
    study_mode: str = "rapida",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 18.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """Analisa um card denso e sugere um plano rápido de fragmentação em cards atômicos."""
    frente_raw = str(card.get("frente", ""))
    verso_raw = str(card.get("verso", ""))
    clean_front_raw, _ = strip_trilha_pill_html(frente_raw)
    front_imgs = _extract_preserved_card_images(frente_raw)
    back_imgs = _extract_preserved_card_images(verso_raw)
    front_txt = html_to_text(clean_front_raw).strip()
    back_txt = html_to_text(verso_raw).strip()
    tags_list = sanitize_tags(card.get("tags"))
    origem_deck = str(card.get("deck") or card.get("baralho") or card.get("deck_name") or "").strip()
    max_n = max(2, min(int(max_fragmentos or 4), 5))
    has_imgs = bool(front_imgs or back_imgs)

    if not front_txt and not back_txt:
        return _envelope(
            {
                "vale_fragmentar": False,
                "motivo": "Card sem texto suficiente para planejar fragmentação.",
                "fragmentos": [],
                "origem_deck": origem_deck,
                "origem_tags": tags_list,
                "tem_imagens": has_imgs,
            },
            avisos=["Card sem conteúdo textual para analisar."],
        )

    img_note = ""
    if has_imgs:
        img_note = (
            f"\n\nImagens presentes no card original: {len(front_imgs)} na frente, "
            f"{len(back_imgs)} no verso."
        )
    extra_note = f"\n\nPreferência do aluno:\n{instrucao_extra.strip()}" if str(instrucao_extra or "").strip() else ""

    prompt = (
        f"Máximo de fragmentos permitidos: {max_n}."
        f"{extra_note}"
        f"\n\nFrente do card:\n{front_txt or '(apenas imagem)'}"
        f"\n\nVerso do card:\n{back_txt or '(vazio)'}"
        f"\n\nBaralho atual: {origem_deck or 'não informado'}"
        f"\nTags atuais: {', '.join(tags_list) or 'nenhuma'}"
        f"{img_note}"
    )

    def _validate_plan(obj: Any) -> tuple[bool, str]:
        if not isinstance(obj, dict):
            return False, "Resposta precisa ser um objeto JSON."
        frags = obj.get("fragmentos")
        if not isinstance(frags, list):
            return False, "Campo 'fragmentos' precisa ser uma lista."
        vale = bool(obj.get("vale_fragmentar", len(frags) >= 2))
        if vale and len(frags) < 2:
            return False, "Quando vale_fragmentar=true, inclua pelo menos 2 fragmentos."
        for i, item in enumerate(frags[:max_n]):
            if not isinstance(item, dict):
                return False, f"Fragmento {i + 1} precisa ser um objeto."
            if not str(item.get("titulo") or "").strip() or not str(item.get("foco") or "").strip():
                return False, f"Fragmento {i + 1} precisa ter 'titulo' e 'foco' preenchidos."
        return True, ""

    parsed, raw_resp = router.generate_json(
        prompt,
        fast=False,
        prefer_openrouter=False,
        use_paid_gemini=False,
        gemini_models=list(CARD_GEMINI_CASCADE),
        thinking_level="MEDIUM",
        validator=_validate_plan,
        system_instruction=SPLIT_PLAN_SYSTEM,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=max(float(timeout_s or 0.0), 30.0),
        gemini_budget_s=35.0,
        openrouter_max_tokens=4096,
        max_output_tokens=8192,
        task_profile="atomic_split",
    )

    raw_frags = parsed.get("fragmentos") if isinstance(parsed, dict) else []
    norm_frags: list[dict[str, Any]] = []
    for idx, item in enumerate((raw_frags or [])[:max_n], start=1):
        if not isinstance(item, dict):
            continue
        titulo = str(item.get("titulo") or "").strip()
        foco = str(item.get("foco") or "").strip()
        if not titulo or not foco:
            continue
        norm_frags.append(
            {
                "id": f"frag_{idx}",
                "titulo": titulo[:90],
                "tipo": str(item.get("tipo") or "CONCEITO").strip().upper()[:24],
                "foco": foco,
                "manter_conteudo": str(item.get("manter_conteudo") or "").strip(),
                "frente_sugerida": str(item.get("frente_sugerida") or "").strip(),
                "deck": origem_deck,
                "tags": list(tags_list),
                "incluir_imagens": bool(item.get("incluir_imagens")) and has_imgs,
            }
        )

    vale_final = bool(parsed.get("vale_fragmentar", len(norm_frags) >= 2)) and len(norm_frags) >= 2
    motivo = str(parsed.get("motivo") or "").strip()
    if not vale_final and not motivo:
        motivo = "O card já parece suficientemente focado em um único alvo de memória."

    avisos: list[str] = []
    if _is_response_truncated(raw_resp):
        avisos.append("A resposta do planejador atingiu o limite de tokens; confira os fragmentos antes de gerar.")

    return _envelope(
        {
            "vale_fragmentar": vale_final,
            "motivo": motivo,
            "fragmentos": norm_frags if vale_final else [],
            "origem_deck": origem_deck,
            "origem_tags": tags_list,
            "tem_imagens": has_imgs,
        },
        avisos=avisos,
        resp=raw_resp,
    )


def _merge_parallel_ai_responses(resps: list[AIResponse], wall_s: float) -> AIResponse:
    """Agrega tokens, custo e usage_ledger de múltiplas chamadas paralelas."""
    from backend.core.ai_router import merge_usage_ledgers

    first = resps[0]
    models = list(dict.fromkeys(str(r.model or "") for r in resps if str(r.model or "")))
    providers = list(dict.fromkeys(str(r.provider or "") for r in resps if str(r.provider or "")))
    merged = AIResponse(
        text="",
        model=(" + ".join(models)[:120] or str(first.model or "")),
        key_index=int(getattr(first, "key_index", 0) or 0),
        ttft_s=max(float(getattr(r, "ttft_s", 0.0) or 0.0) for r in resps),
        total_s=sum(float(getattr(r, "total_s", 0.0) or 0.0) for r in resps),
        finish_reason="length" if any(str(getattr(r, "finish_reason", "")) == "length" for r in resps) else "stop",
        attempts=[a for r in resps for a in (getattr(r, "attempts", None) or [])],
        provider=(providers[0] if len(providers) == 1 else ("misto" if providers else "")),
    )
    for attr, val in (
        ("wall_s", float(wall_s)),
        ("fallback_used", any(bool(getattr(r, "fallback_used", False)) for r in resps)),
        ("base64_stripped", any(bool(getattr(r, "base64_stripped", False)) for r in resps)),
        ("prompt_tokens", sum(int(getattr(r, "prompt_tokens", 0) or 0) for r in resps)),
        ("completion_tokens", sum(int(getattr(r, "completion_tokens", 0) or 0) for r in resps)),
        ("cached_tokens", sum(int(getattr(r, "cached_tokens", 0) or 0) for r in resps)),
        ("reasoning_tokens", sum(int(getattr(r, "reasoning_tokens", 0) or 0) for r in resps)),
        ("cost_usd", sum(float(getattr(r, "cost_usd", 0.0) or 0.0) for r in resps)),
    ):
        if hasattr(merged, attr):
            setattr(merged, attr, val)
    if hasattr(merged, "usage_ledger"):
        merged.usage_ledger = merge_usage_ledgers(*(getattr(r, "usage_ledger", None) for r in resps))
    if hasattr(merged, "cost_source"):
        sources = {str(getattr(r, "cost_source", "") or "") for r in resps if getattr(r, "cost_source", None)}
        if not sources:
            merged.cost_source = "free_tier" if merged.provider == "gemini" else "estimated"
        elif len(sources) == 1:
            merged.cost_source = next(iter(sources))
        elif "api_exact" in sources:
            merged.cost_source = "api_exact"
        elif "estimated_flex" in sources:
            merged.cost_source = "estimated_flex"
        elif "estimated_standard" in sources:
            merged.cost_source = "estimated_standard"
        elif "estimated" in sources:
            merged.cost_source = "estimated"
        else:
            merged.cost_source = "free_tier"
    return merged


def generate_v4_split_cards(
    card: dict[str, Any],
    fragmentos: list[dict[str, Any]],
    *,
    study_mode: str = "rapida",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 28.0,
    max_workers: int = 4,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """Gera em paralelo os flashcards V4 atômicos a partir do plano aprovado pelo aluno."""
    from concurrent.futures import ThreadPoolExecutor
    import contextvars
    import time

    frente_raw = str(card.get("frente", ""))
    verso_raw = str(card.get("verso", ""))
    clean_front_raw, _ = strip_trilha_pill_html(frente_raw)
    front_imgs = _extract_preserved_card_images(frente_raw)
    back_imgs = _extract_preserved_card_images(verso_raw)
    has_imgs = bool(front_imgs or back_imgs)
    front_txt = html_to_text(clean_front_raw).strip()
    back_txt = html_to_text(verso_raw).strip()
    origem_deck = str(card.get("deck") or card.get("baralho") or card.get("deck_name") or "").strip()
    origem_tags = sanitize_tags(card.get("tags"))

    valid_frags: list[dict[str, Any]] = []
    for idx, raw in enumerate((fragmentos or [])[:5], start=1):
        if not isinstance(raw, dict):
            continue
        titulo = str(raw.get("titulo") or "").strip()
        foco = str(raw.get("foco") or "").strip()
        frente_sug = str(raw.get("frente_sugerida") or "").strip()
        if not (titulo or foco or frente_sug):
            continue
        frag_tags = sanitize_tags(raw.get("tags")) if raw.get("tags") is not None else list(origem_tags)
        valid_frags.append(
            {
                "id": str(raw.get("id") or f"frag_{idx}").strip(),
                "titulo": (titulo or f"Fragmento {idx}")[:90],
                "tipo": str(raw.get("tipo") or "CONCEITO").strip().upper()[:24],
                "foco": foco or frente_sug or titulo,
                "manter_conteudo": str(raw.get("manter_conteudo") or "").strip(),
                "frente_sugerida": frente_sug,
                "instrucao_extra": str(raw.get("instrucao_extra") or "").strip(),
                "deck": str(raw.get("deck") or origem_deck).strip(),
                "tags": frag_tags,
                "incluir_imagens": bool(raw.get("incluir_imagens")) and has_imgs,
            }
        )

    if not valid_frags:
        return _envelope(
            {"cards": [], "erros": []},
            avisos=["Nenhum fragmento válido foi enviado para geração."],
        )

    def _has_empty_table_cell(html_str: str) -> bool:
        for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", str(html_str or ""), flags=re.IGNORECASE | re.DOTALL):
            if not html_to_text(cell).strip():
                return True
        return False

    def _validate_single(obj: Any) -> tuple[bool, str]:
        if isinstance(obj, list) and obj and isinstance(obj[0], dict):
            obj = obj[0]
        if isinstance(obj, dict) and isinstance(obj.get("cards"), list) and obj["cards"]:
            obj = obj["cards"][0]
        if not isinstance(obj, dict) or not str(obj.get("frente", "")).strip() or not str(obj.get("verso", "")).strip():
            return False, "JSON precisa conter frente e verso em HTML V4."
        if _has_empty_table_cell(str(obj.get("verso", ""))):
            return False, "Tabela ou subcard com célula vazia; preencha todas as colunas completamente."
        return True, ""

    eff_timeout = max(float(timeout_s or 0.0), 28.0)

    def _build_one(pos: int, frag: dict[str, Any]) -> tuple[int, dict[str, Any], AIResponse]:
        parts = [
            "TAREFA: Crie EXATAMENTE 1 flashcard atômico no padrão Flashcard V4, derivado do card original abaixo.",
            f"Título do fragmento: {frag['titulo']} (tipo: {frag['tipo']})",
            f"Alvo único de memória (foco exclusivo deste card): {frag['foco']}",
        ]
        if frag["frente_sugerida"]:
            parts.append(f"Frente sugerida (pode refinar para ficar ainda mais clara e direta): {frag['frente_sugerida']}")
        if frag["manter_conteudo"]:
            parts.append(
                "Conteúdo obrigatório deste fragmento (inclua todos os valores de corte, prazos, critérios e exceções aqui):\n"
                + frag["manter_conteudo"]
            )
        if frag["instrucao_extra"]:
            parts.append("Preferência adicional do aluno:\n" + frag["instrucao_extra"])

        parts.append(
            "Regras obrigatórias de qualidade:\n"
            "- Comece o verso diretamente pela RESPOSTA OBJETIVA no topo.\n"
            "- Deixe o conceito-chave fácil de entender (inclua a lógica/porquê em 1 linha direta ou fluxograma curto quando ajudar na compreensão).\n"
            "- Não duplique o mesmo conteúdo em quadro de destaque e tabela logo abaixo.\n"
            "- A frente deve deixar explícito o que precisa ser respondido (ex.: critérios, esquema, indicações, janela ideal).\n"
            "- NÃO despeje conteúdo que pertença a outros fragmentos; mantenha este card curto e atômico.\n"
            "- Retorne um único objeto JSON com as chaves 'frente', 'verso' e 'rodape' (opcional)."
        )
        parts.append(
            f"Card original apenas como referência clínica (não copie tudo):\n"
            f"Frente original: {front_txt or '(apenas imagem)'}\n"
            f"Verso original: {back_txt or '(vazio)'}"
        )
        prompt = "\n\n".join(parts)

        keep_imgs = bool(frag["incluir_imagens"])
        contents: Any = (
            _build_card_vision_contents(
                str(card.get("frente") or ""),
                str(card.get("verso") or ""),
                prompt,
            )
            if keep_imgs
            else prompt
        )

        parsed, raw_resp = router.generate_json(
            contents,
            fast=False,
            prefer_openrouter=False,
            use_paid_gemini=False,
            gemini_models=list(CARD_GEMINI_CASCADE),
            thinking_level="MEDIUM",
            validator=_validate_single,
            system_instruction=V4_DIRECT_HTML_SYSTEM,
            keys=keys,
            extra_keys=extra_keys,
            timeout_s=eff_timeout,
            gemini_budget_s=35.0,
            openrouter_max_tokens=8192,
            max_output_tokens=8192,
            task_profile="clinical_card",
        )
        if _is_response_truncated(raw_resp):
            logger.warning(
                "generate_v4_split_cards truncado em %s (finish_reason=%r); 1 retry com max_tokens=12288.",
                frag["id"],
                getattr(raw_resp, "finish_reason", ""),
            )
            try:
                retry_prompt = (
                    "A resposta anterior foi truncada. Retorne o JSON completo sem cortar nenhuma tag ou célula.\n\n"
                    + prompt
                )
                retry_contents: Any = (
                    _build_card_vision_contents(
                        str(card.get("frente") or ""),
                        str(card.get("verso") or ""),
                        retry_prompt,
                    )
                    if keep_imgs
                    else retry_prompt
                )
                parsed_r, resp_r = router.generate_json(
                    retry_contents,
                    fast=False,
                    prefer_openrouter=False,
                    use_paid_gemini=False,
                    gemini_models=list(CARD_GEMINI_CASCADE),
                    thinking_level="MEDIUM",
                    validator=_validate_single,
                    system_instruction=V4_DIRECT_HTML_SYSTEM,
                    keys=keys,
                    extra_keys=extra_keys,
                    timeout_s=max(eff_timeout, 32.0),
                    gemini_budget_s=28.0,
                    openrouter_max_tokens=12288,
                    max_output_tokens=12288,
                    task_profile="clinical_card",
                )
                if not _is_response_truncated(resp_r) or len(str(resp_r.text or "")) >= len(str(raw_resp.text or "")):
                    parsed, raw_resp = parsed_r, resp_r
            except Exception as exc:
                logger.warning("Retry de truncamento em split %s falhou (%s); mantendo anterior.", frag["id"], exc)

        if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
            parsed = parsed[0]
        if isinstance(parsed, dict) and isinstance(parsed.get("cards"), list) and parsed["cards"]:
            parsed = parsed["cards"][0]

        built = build_free_html_card(
            parsed,
            origem=f"Flashcard V4 Split ({raw_resp.model})",
            note_id=None,
            fallback_tags=frag["tags"],
            preserved_front_imgs=front_imgs if keep_imgs else None,
            preserved_back_imgs=back_imgs if keep_imgs else None,
        )
        # Mantém explicitamente deck/tags escolhidos para este fragmento
        built["tags"] = list(frag["tags"]) if frag["tags"] else list(built.get("tags") or [])
        built["deck"] = frag["deck"]
        built["fragment_id"] = frag["id"]
        built["titulo"] = frag["titulo"]
        built["tipo"] = frag["tipo"]
        built["incluir_imagens"] = keep_imgs
        built["model_used"] = str(raw_resp.model or "")
        built["provider"] = str(raw_resp.provider or "")
        built["elapsed_s"] = round(float(getattr(raw_resp, "wall_s", 0.0) or raw_resp.total_s or 0.0), 1)
        return pos, built, raw_resp

    t0 = time.perf_counter()
    workers = min(max(1, int(max_workers or 4)), len(valid_frags), 4)
    results_by_pos: dict[int, tuple[dict[str, Any], AIResponse]] = {}
    erros: list[dict[str, str]] = []

    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {}
        for pos, frag in enumerate(valid_frags):
            # Cada thread recebe uma cópia própria do ContextVar de autenticação
            ctx = contextvars.copy_context()
            fut = pool.submit(ctx.run, _build_one, pos, frag)
            future_map[fut] = (pos, frag)
        for fut, (pos, frag) in future_map.items():
            try:
                idx_out, built_card, resp_item = fut.result()
                results_by_pos[idx_out] = (built_card, resp_item)
            except Exception as exc:
                logger.warning("Falha ao gerar fragmento %s (%s): %s", frag["id"], frag["titulo"], exc)
                erros.append({"id": frag["id"], "titulo": frag["titulo"], "erro": str(exc)[:220]})

    wall_s = time.perf_counter() - t0
    ordered_cards = [results_by_pos[i][0] for i in sorted(results_by_pos)]
    ordered_resps = [results_by_pos[i][1] for i in sorted(results_by_pos)]

    if not ordered_cards:
        raise RuntimeError(
            "Nenhum fragmento pôde ser gerado: "
            + "; ".join(f"{e['titulo']}: {e['erro']}" for e in erros)
        )

    ordered_cards, rev_stages, rev_resps = _proofread_cards_ptbr_meta(ordered_cards, keys=keys, extra_keys=extra_keys, router=router)

    avisos: list[str] = []
    if erros:
        avisos.append(
            f"{len(erros)} de {len(valid_frags)} fragmento(s) falharam e podem ser gerados novamente: "
            + ", ".join(e["titulo"] for e in erros)
        )

    agg_resp = _merge_parallel_ai_responses(ordered_resps, wall_s)
    etapas: list[dict[str, Any]] = [
        _stage_from_resp(
            "geracao_split",
            f"Fragmentação paralela ({len(ordered_cards)} cards)",
            agg_resp,
            elapsed_s=wall_s,
        ),
        *rev_stages,
    ]
    merged_resp = _merge_pipeline_response(agg_resp, rev_resps, total_wall_s=time.perf_counter() - t0)
    return _envelope(
        {
            "cards": ordered_cards,
            "erros": erros,
            "origem_deck": origem_deck,
            "origem_tags": origem_tags,
        },
        avisos=avisos,
        resp=merged_resp,
        etapas=etapas,
        primary_elapsed_s=wall_s,
    )


def _safe_int_id(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        s = str(value).strip()
        if not s:
            return None
        return int(float(s)) if "." in s else int(s)
    except (TypeError, ValueError):
        return None


def apply_v4_card_split(
    repo: Any,
    card: dict[str, Any],
    fragmentos: list[dict[str, Any]],
    *,
    acao_original: str = "suspend",
    default_deck: str = "",
    original_index: int | None = None,
) -> dict[str, Any]:
    """Persiste a fragmentação: aplica ação no original (suspend/replace/keep) e enfileira novos cards."""
    acao = str(acao_original or "suspend").strip().lower()
    if acao not in ("suspend", "replace", "keep"):
        raise ValueError(f"acao_original inválida: {acao!r}. Use 'suspend', 'replace' ou 'keep'.")

    orig_nid = _safe_int_id(card.get("note_id"))
    orig_cid = _safe_int_id(card.get("card_id"))
    orig_deck = str(card.get("deck") or card.get("baralho") or card.get("deck_name") or "").strip()
    orig_tags = sanitize_tags(card.get("tags"))
    fallback_deck = str(default_deck or orig_deck or "Residência Médica").strip() or "Residência Médica"

    avisos: list[str] = []
    clean_frags: list[dict[str, Any]] = []
    for idx, raw in enumerate(fragmentos or [], start=1):
        if not isinstance(raw, dict):
            avisos.append(f"Fragmento #{idx} ignorado (formato inválido).")
            continue
        frente = str(raw.get("frente") or "").strip()
        verso = str(raw.get("verso") or "").strip()
        if not frente or not verso:
            avisos.append(f"Fragmento #{idx} ignorado (frente ou verso vazio).")
            continue
        raw_tags = raw.get("tags")
        tags = sanitize_tags(raw_tags) if raw_tags is not None else list(orig_tags)
        deck = str(raw.get("deck") or fallback_deck).strip() or fallback_deck
        origem = str(raw.get("origem") or "Flashcard V4 Split").strip() or "Flashcard V4 Split"
        rodape = str(raw.get("rodape") or "").strip()
        clean_frags.append(
            {
                "frente": frente,
                "verso": verso,
                "tags": tags,
                "deck": deck,
                "origem": origem,
                "rodape": rodape,
            }
        )

    if not clean_frags:
        raise ValueError("Nenhum fragmento válido (com frente e verso preenchidos) para salvar.")

    def _matches_item(item: dict[str, Any], *, prefer_card: bool) -> bool:
        it_cid = _safe_int_id(item.get("card_id"))
        it_nid = _safe_int_id(item.get("note_id"))
        if prefer_card:
            if orig_cid is not None and it_cid is not None:
                return it_cid == orig_cid
            if orig_cid is None and orig_nid is not None and it_nid is not None:
                return it_nid == orig_nid
            return False
        if orig_nid is not None and it_nid is not None:
            return it_nid == orig_nid
        if orig_cid is not None and it_cid is not None:
            return it_cid == orig_cid
        return False

    def _apply_to_dict(item: dict[str, Any], frag: dict[str, Any] | None, *, update_content: bool, update_deck: bool) -> dict[str, Any]:
        updated = dict(item)
        if acao == "suspend":
            updated["suspended"] = True
        elif acao == "replace" and frag is not None:
            if update_content:
                updated["frente"] = frag["frente"]
                updated["verso"] = frag["verso"]
                updated["tags"] = list(frag["tags"])
                updated["origem"] = frag["origem"]
                if frag["rodape"]:
                    updated["rodape"] = frag["rodape"]
            if update_deck and frag["deck"]:
                updated["deck"] = frag["deck"]
        return updated

    agenda_updated = False
    acervo_updated = False
    enqueued_edit = False
    total_edicoes: int | None = None
    replaced_frag: dict[str, Any] | None = None
    to_enqueue_new = list(clean_frags)

    if acao in ("suspend", "replace"):
        if acao == "replace":
            replaced_frag = clean_frags[0]
            to_enqueue_new = clean_frags[1:]

        matched_deck_before = orig_deck
        matched_nid = orig_nid
        matched_cid = orig_cid

        def _mutate_ag(agenda: dict[str, Any]) -> bool:
            nonlocal agenda_updated, matched_deck_before, matched_nid, matched_cid
            cards = list(agenda.get("cards") or [])
            changed = False
            if acao == "suspend":
                has_cid_match = orig_cid is not None and any(
                    isinstance(it, dict) and _safe_int_id(it.get("card_id")) == orig_cid for it in cards
                )
                for i, it in enumerate(cards):
                    if not isinstance(it, dict):
                        continue
                    hit = (_safe_int_id(it.get("card_id")) == orig_cid) if has_cid_match else _matches_item(it, prefer_card=True)
                    if not hit and orig_nid is not None and not has_cid_match:
                        hit = _safe_int_id(it.get("note_id")) == orig_nid
                    if hit:
                        cards[i] = _apply_to_dict(it, None, update_content=False, update_deck=False)
                        matched_nid = matched_nid or _safe_int_id(it.get("note_id"))
                        matched_cid = matched_cid or _safe_int_id(it.get("card_id"))
                        changed = True
                if not changed and original_index is not None and 0 <= original_index < len(cards) and isinstance(cards[original_index], dict):
                    it = cards[original_index]
                    cards[original_index] = _apply_to_dict(it, None, update_content=False, update_deck=False)
                    matched_nid = matched_nid or _safe_int_id(it.get("note_id"))
                    matched_cid = matched_cid or _safe_int_id(it.get("card_id"))
                    changed = True
            else:
                # replace: atualiza conteúdo por note_id (ou card_id/index) e deck no card correspondente
                for i, it in enumerate(cards):
                    if not isinstance(it, dict):
                        continue
                    content_hit = _matches_item(it, prefer_card=False)
                    deck_hit = _matches_item(it, prefer_card=True) or (orig_cid is None and content_hit)
                    if content_hit or deck_hit:
                        if deck_hit and not matched_deck_before:
                            matched_deck_before = str(it.get("deck") or "").strip()
                        cards[i] = _apply_to_dict(it, replaced_frag, update_content=content_hit, update_deck=deck_hit)
                        matched_nid = matched_nid or _safe_int_id(it.get("note_id"))
                        matched_cid = matched_cid or _safe_int_id(it.get("card_id"))
                        changed = True
                if not changed and original_index is not None and 0 <= original_index < len(cards) and isinstance(cards[original_index], dict):
                    it = cards[original_index]
                    if not matched_deck_before:
                        matched_deck_before = str(it.get("deck") or "").strip()
                    cards[original_index] = _apply_to_dict(it, replaced_frag, update_content=True, update_deck=True)
                    matched_nid = matched_nid or _safe_int_id(it.get("note_id"))
                    matched_cid = matched_cid or _safe_int_id(it.get("card_id"))
                    changed = True
            if changed:
                agenda["cards"] = cards
                agenda_updated = True
            return changed

        repo.mutate_agenda(_mutate_ag)

        if matched_nid is not None or matched_cid is not None:
            def _mutate_ac(acervo: list[dict[str, Any]]) -> bool:
                nonlocal acervo_updated, matched_deck_before
                changed = False
                if acao == "suspend":
                    has_cid_match = matched_cid is not None and any(
                        isinstance(it, dict) and _safe_int_id(it.get("card_id")) == matched_cid for it in acervo
                    )
                    for i, it in enumerate(acervo):
                        if not isinstance(it, dict):
                            continue
                        hit = (
                            (_safe_int_id(it.get("card_id")) == matched_cid)
                            if has_cid_match
                            else (matched_nid is not None and _safe_int_id(it.get("note_id")) == matched_nid)
                        )
                        if hit:
                            acervo[i] = _apply_to_dict(it, None, update_content=False, update_deck=False)
                            changed = True
                else:
                    for i, it in enumerate(acervo):
                        if not isinstance(it, dict):
                            continue
                        content_hit = (
                            (matched_nid is not None and _safe_int_id(it.get("note_id")) == matched_nid)
                            or (matched_nid is None and matched_cid is not None and _safe_int_id(it.get("card_id")) == matched_cid)
                        )
                        deck_hit = (
                            (matched_cid is not None and _safe_int_id(it.get("card_id")) == matched_cid)
                            or (matched_cid is None and content_hit)
                        )
                        if content_hit or deck_hit:
                            if deck_hit and not matched_deck_before:
                                matched_deck_before = str(it.get("deck") or "").strip()
                            acervo[i] = _apply_to_dict(it, replaced_frag, update_content=content_hit, update_deck=deck_hit)
                            changed = True
                if changed:
                    acervo_updated = True
                return changed

            repo.mutate_acervo(_mutate_ac)

        if matched_nid is not None or matched_cid is not None:
            if acao == "suspend":
                edit_entry: dict[str, Any] = {"tipo": "collection_edit", "suspended": True}
            else:
                assert replaced_frag is not None
                edit_entry = {
                    "tipo": "v4_recycle",
                    "frente": replaced_frag["frente"],
                    "verso": replaced_frag["verso"],
                    "tags": list(replaced_frag["tags"]),
                }
                if replaced_frag["deck"] and replaced_frag["deck"] != matched_deck_before:
                    edit_entry["new_deck"] = replaced_frag["deck"]
            if matched_nid is not None:
                edit_entry["note_id"] = matched_nid
            if matched_cid is not None:
                edit_entry["card_id"] = matched_cid
            q_edit = repo.upsert_anki_edit(edit_entry)
            enqueued_edit = True
            total_edicoes = len(q_edit.get("edicoes_pendentes") or [])
        elif not agenda_updated and not acervo_updated:
            avisos.append(
                "Card original sem note_id/card_id e não encontrado na agenda: novos fragmentos foram salvos, mas o original não foi alterado."
            )

    new_entries = [
        {
            "frente": f["frente"],
            "verso": f["verso"],
            "tags": list(f["tags"]),
            "deck": f["deck"],
            "origem": f["origem"],
        }
        for f in to_enqueue_new
    ]
    if new_entries:
        def _mutate_q(q: dict[str, Any]) -> bool:
            q.setdefault("novos_pendentes", []).extend(new_entries)
            return True

        q_new = repo.mutate_anki_queue(_mutate_q)
        total_novos = len(q_new.get("novos_pendentes") or [])
    else:
        q_cur = repo.load_anki_queue()
        total_novos = len(q_cur.get("novos_pendentes") or [])

    return {
        "ok": True,
        "acao_original": acao,
        "original_atualizado": bool(agenda_updated or acervo_updated or enqueued_edit),
        "agenda_updated": agenda_updated,
        "acervo_updated": acervo_updated,
        "enqueued_edit": enqueued_edit,
        **({"total_edicoes": total_edicoes} if total_edicoes is not None else {}),
        "replaced_with": (
            {"frente": replaced_frag["frente"], "deck": replaced_frag["deck"], "tags": replaced_frag["tags"]}
            if replaced_frag is not None
            else None
        ),
        "added_new": len(new_entries),
        "total_novos": total_novos,
        "avisos": avisos,
    }


def edit_v4_card_spec(
    card: dict[str, Any],
    instruction: str = "",
    *,
    trecho_selecionado: str = "",
    instrucao_extra: str = "",
    study_mode: str = "rapida",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 7.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    merged_extra = "\n".join(p.strip() for p in (instruction, instrucao_extra) if p and p.strip())
    return optimize_v4_card(
        card,
        instrucao_extra=merged_extra,
        trecho_selecionado=trecho_selecionado,
        study_mode=study_mode,
        is_refinement=True,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        router=router,
    )


def _validate_notion_preserving_anchors(required_refs: list[str]):
    def _check(payload: Any) -> tuple[bool, str]:
        ok, err = validate_notion_doc(payload)
        if not ok:
            return False, err
        if required_refs:
            built = build_notion_blocks(payload.get("blocos") or [])
            present = set(find_image_anchors(built))
            missing = [r for r in required_refs if r.upper() not in present]
            if missing:
                return False, f"Âncoras de imagem obrigatórias omitidas: {', '.join(missing)}"
        return True, ""

    return _check


def build_notion_live_step(
    current_doc: dict[str, Any] | None,
    *,
    tema_aula: str,
    novo_topico: str,
    instrucao_extra: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 40.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(novo_topico or "").strip():
        return _envelope({"doc": current_doc, "touched_indices": [], "acao_aplicada": "noop"}, avisos=["Digite um tópico antes de adicionar."])
    base_doc = (
        current_doc
        if isinstance(current_doc, dict) and current_doc.get("blocos")
        else {"titulo": tema_aula.strip() or "Resumo de Aula", "blocos": [{"tipo": "toc"}]}
    )
    indexed_blocks = _serialize_indexed_blocks(base_doc["blocos"])
    prompt = (
        f"Tema da aula: {tema_aula.strip() or base_doc.get('titulo', 'Resumo de Aula')}\n"
        f"Resumo atual completo (com índices 0..{len(indexed_blocks) - 1}):\n"
        f"{json.dumps(indexed_blocks, ensure_ascii=False)}\n"
        + (f"Diretriz estrutural/editorial do aluno: {instrucao_extra.strip()}\n" if instrucao_extra.strip() else "")
        + f"\nNova anotação / tópico do aluno:\n{novo_topico.strip()}"
    )
    light_prompt, live_media_map = strip_heavy_media_for_ai(prompt)
    patch, resp = router.generate_json(
        light_prompt,
        openrouter_max_tokens=8192,
        prefer_openrouter=False,
        task_profile="batch_volume",
        temperature=0.1,
        gemini_budget_s=45.0,
        validator=_validate_notion_live_patch,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=8192,
        system_instruction=_NOTION_LIVE_SYSTEM,
    )
    if live_media_map:
        patch = _restore_media_in_obj(patch, live_media_map)
    merged, touched, acao_real, merge_avisos = _merge_notion_live_patch(base_doc, patch, tema_aula)
    merged = _sanitize_doc_spec(merged)
    api_blocks = build_notion_blocks(merged["blocos"])
    return _envelope(
        {"doc": merged, "api_blocks": api_blocks, "touched_indices": touched, "acao_aplicada": acao_real},
        avisos=merge_avisos,
        resp=resp,
    )


_IMAGE_TRIAGE_PROMPT = """Classifique esta imagem de um material médico de Residência em exatamente UM tipo:
1) "TEXTO_TABELA_QUESTAO": QUALQUER print contendo enunciado de questão de prova, alternativas (a/b/c/d/e ou A/B/C/D/E), tabela digitada, fluxograma puramente textual, critérios diagnósticos (ex.: ICHD-3) ou slide só com texto.
   REGRA OBRIGATÓRIA: se houver enunciado de questão ou alternativas a/b/c/d/e ou tabela/critérios digitados, classifique OBRIGATORIAMENTE como "TEXTO_TABELA_QUESTAO" e transcreva INTEGRALMENTE 100% do enunciado + todas as alternativas (a/b/c/d/e) + gabarito/comentário se visíveis + tabelas em Markdown (| col |) em "conteudo_extraido", sem resumir nem omitir nada.
2) "VISUAL_CLINICO": apenas foto de lesão/achado clínico, TC/RNM/RX/ECG, anatomia ou gráfico/desenho puramente visual sem texto de questão/tabela/critérios.
   Neste caso, retorne "conteudo_extraido": "".
Responda EXCLUSIVAMENTE com JSON válido: {"tipo": "TEXTO_TABELA_QUESTAO"|"VISUAL_CLINICO", "conteudo_extraido": "..."}"""


def _download_image_for_triage(url: str, timeout_s: float = 10.0) -> tuple[bytes, str]:
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "EstudosNotionBot/1.0"})
    with urllib.request.urlopen(req, timeout=max(2.0, float(timeout_s))) as resp:
        ctype = str(resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        data = resp.read(8 * 1024 * 1024)
    if not ctype.startswith("image/"):
        ctype = mimetypes.guess_type(url.split("?")[0])[0] or "image/png"
    return data, ctype


_TRIAGE_PROMPT_VERSION = hashlib.sha256(_IMAGE_TRIAGE_PROMPT.encode("utf-8")).hexdigest()[:12]


def triage_notion_images(
    markdown: str,
    media_items: list[dict[str, str]] | None,
    *,
    keys: list[str] | None = None,
    extra_keys: str = "",
    per_image_timeout_s: float = 12.0,
    max_images: int = 16,
    download_fn: Any = None,
    force_refresh: bool = False,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """Triagem de imagens [[IMG_N]] com Gemini 3.8 Flash:
    - TEXTO_TABELA_QUESTAO: extrai conteúdo estruturado, substitui [[IMG_N]] e remove imagem redundante.
    - VISUAL_CLINICO ou erro/timeout: preserva [[IMG_N]] e mantém a imagem no local exato.
    """
    items = [dict(m) for m in (media_items or []) if isinstance(m, dict)]
    if not items or not str(markdown or "").strip():
        return {"markdown": markdown, "media": items, "triage": []}

    fetcher = download_fn or _download_image_for_triage
    triage_resps: list[AIResponse] = []
    _triage_t0 = time.monotonic()
    to_process = items[: max(0, int(max_images))]
    overflow = items[max(0, int(max_images)) :]

    def _classify_one(item: dict[str, str]) -> dict[str, Any]:
        ref = str(item.get("ref") or "").strip().upper()
        url = str(item.get("url") or "").strip()
        if not ref or not url or not (url.startswith("http://") or url.startswith("https://")):
            return {"item": item, "ref": ref, "classification": "VISUAL_CLINICO", "replaced": False, "text": ""}
        try:
            img_bytes, mime = fetcher(url, per_image_timeout_s)
            if not img_bytes:
                return {"item": item, "ref": ref, "classification": "FALLBACK_EMPTY", "replaced": False, "text": ""}
        except Exception as exc:
            logger.info("Triagem de imagem %s falhou no download (%s); mantendo [[%s]].", ref, exc, ref)
            return {"item": item, "ref": ref, "classification": "FALLBACK_DOWNLOAD_ERROR", "replaced": False, "text": ""}

        img_cache_key = "triage:" + hashlib.sha256(img_bytes + f"|{_TRIAGE_PROMPT_VERSION}".encode("utf-8")).hexdigest()
        if not force_refresh:
            cached = _ai_cache_get(img_cache_key)
            if isinstance(cached, dict) and "classification" in cached:
                return {
                    "item": item,
                    "ref": ref,
                    "classification": str(cached["classification"]),
                    "replaced": bool(cached.get("replaced")),
                    "text": str(cached.get("text") or ""),
                    "cache_hit": True,
                }

        last_exc: Exception | None = None
        for attempt in range(2):
            attempt_keys = keys
            if attempt == 1 and isinstance(keys, list) and len(keys) > 1:
                attempt_keys = keys[1:] + keys[:1]
            try:
                parsed, _resp = router.generate_json(
                    [_make_part(img_bytes, mime or "image/png"), _IMAGE_TRIAGE_PROMPT],
                    prefer_openrouter=False,
                    use_openrouter=False,
                    task_profile="mechanical_fast",
                    timeout_s=max(10.0, float(per_image_timeout_s) + (4.0 if attempt else 0.0)),
                    gemini_budget_s=max(14.0, float(per_image_timeout_s) + 6.0 + (4.0 if attempt else 0.0)),
                    max_output_tokens=6144,
                    keys=attempt_keys,
                    extra_keys=extra_keys,
                )
                if _resp is not None:
                    triage_resps.append(_resp)
                kind = str(parsed.get("tipo") or "").strip().upper() if isinstance(parsed, dict) else ""
                extracted = str(parsed.get("conteudo_extraido") or "").strip() if isinstance(parsed, dict) else ""
                if kind == "TEXTO_TABELA_QUESTAO" and not extracted and attempt == 0:
                    continue
                if kind == "TEXTO_TABELA_QUESTAO" and extracted:
                    _ai_cache_set(
                        img_cache_key,
                        {"classification": "TEXTO_TABELA_QUESTAO", "replaced": True, "text": extracted},
                    )
                    return {
                        "item": item,
                        "ref": ref,
                        "classification": "TEXTO_TABELA_QUESTAO",
                        "replaced": True,
                        "text": extracted,
                    }
                _ai_cache_set(
                    img_cache_key,
                    {"classification": "VISUAL_CLINICO", "replaced": False, "text": ""},
                )
                return {"item": item, "ref": ref, "classification": "VISUAL_CLINICO", "replaced": False, "text": ""}
            except Exception as exc:
                last_exc = exc
                logger.info("Triagem de imagem %s tentativa %d falhou na IA (%s).", ref, attempt + 1, exc)

        logger.info("Triagem de imagem %s falhou na IA após retry (%s); mantendo [[%s]].", ref, last_exc, ref)
        return {"item": item, "ref": ref, "classification": "FALLBACK_AI_ERROR", "replaced": False, "text": ""}

    results: list[dict[str, Any]] = []
    if len(to_process) == 1:
        results = [_classify_one(to_process[0])]
    elif to_process:
        import contextvars
        from concurrent.futures import ThreadPoolExecutor

        parent_ctx = contextvars.copy_context()
        with ThreadPoolExecutor(max_workers=min(4, len(to_process))) as pool:
            futures = [pool.submit(parent_ctx.copy().run, _classify_one, it) for it in to_process]
            results = [f.result() for f in futures]

    updated_md = str(markdown)
    kept_media: list[dict[str, str]] = []
    triage_log: list[dict[str, Any]] = []

    for res in results:
        ref = res["ref"]
        if res["replaced"] and ref:
            pattern = re.compile(rf"\[\[{re.escape(ref)}\]\](?:\s*\([^)\n]*\))?")
            if pattern.search(updated_md):
                updated_md = pattern.sub(lambda _m, rep=res["text"]: rep, updated_md)
                triage_log.append({"ref": ref, "classification": res["classification"], "replaced": True})
                continue
        kept_media.append(res["item"])
        triage_log.append({"ref": ref, "classification": res["classification"], "replaced": False})

    for ov in overflow:
        kept_media.append(ov)
        triage_log.append(
            {"ref": str(ov.get("ref") or "").upper(), "classification": "SKIPPED_LIMIT", "replaced": False}
        )

    out: dict[str, Any] = {"markdown": updated_md, "media": kept_media, "triage": triage_log}
    real_resps = [r for r in triage_resps if isinstance(r, AIResponse)]
    if real_resps:
        merged_resp = (
            real_resps[0]
            if len(real_resps) == 1
            else _merge_parallel_ai_responses(real_resps, time.monotonic() - _triage_t0)
        )
        out["telemetria"] = _telemetry(merged_resp)
    return out


def optimize_notion_content(
    source_markdown: str,
    *,
    titulo_atual: str = "",
    instrucao_usuario: str = "",
    media_items: list[dict[str, str]] | None = None,
    unsupported_blocks: list[dict[str, str]] | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 95.0,
    prefer_openrouter: bool = False,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(source_markdown or "").strip():
        return _envelope({"doc": None, "can_replace_original": False}, avisos=["Conteúdo original vazio."])
    cleaned_source, media_map = strip_heavy_media_for_ai(source_markdown)
    required_refs = [m["ref"].upper() for m in (media_items or []) if m.get("ref")]
    prompt = (
        "Reestruture e otimize o resumo abaixo no padrão visual estruturado para o Notion.\n"
        + (f"Título atual: {titulo_atual.strip()}\n" if titulo_atual.strip() else "")
        + (f"Pedido específico do aluno: {instrucao_usuario.strip()}\n" if instrucao_usuario.strip() else "")
        + (
            f"OBRIGATÓRIO: preserve TODAS as âncoras de imagem ({', '.join(required_refs)}) usando bloco "
            '{"tipo": "image_anchor", "ref": "IMG_X"} na posição correspondente.\n'
            if required_refs
            else ""
        )
        + f"\nConteúdo do resumo:\n{cleaned_source.strip()[:30000]}"
    )
    parsed, resp = router.generate_json(
        prompt,
        openrouter_max_tokens=8192,
        prefer_openrouter=prefer_openrouter,
        fast=False,
        task_profile="batch_volume",
        validator=_validate_notion_preserving_anchors(required_refs),
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=16384,
        system_instruction=_NOTION_SYSTEM,
    )
    parsed = _restore_media_in_obj(parsed, media_map)
    if not parsed.get("titulo") and titulo_atual.strip():
        parsed["titulo"] = titulo_atual.strip()
    parsed = sanitize_car3_doc(parsed)
    api_blocks = build_notion_blocks(parsed["blocos"])
    audit = count_audit_markers(parsed["blocos"])
    unsup = list(unsupported_blocks or [])
    avisos: list[str] = []
    if unsup:
        avisos.append(
            f"Substituição direta bloqueada: a página original possui blocos não suportados ({summarize_unsupported_blocks(unsup)}). "
            "Publique como nova cópia para não perder nada."
        )
    return _envelope(
        {
            "doc": parsed,
            "api_blocks": api_blocks,
            "audit": audit,
            "unsupported_blocks": unsup,
            "can_replace_original": len(unsup) == 0,
        },
        avisos=avisos,
        resp=resp,
    )


def _validate_notion_section(payload: Any) -> tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Seção deve ser um objeto JSON."
    raw_blocks = payload.get("blocos")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        return False, "Seção precisa de lista não vazia em 'blocos'."
    blocks = _sanitize_car3_blocks(raw_blocks)
    payload["blocos"] = blocks
    if not blocks:
        return False, "Seção precisa de lista não vazia em 'blocos'."
    for idx, blk in enumerate(blocks, start=1):
        if not isinstance(blk, dict) or not blk.get("tipo"):
            return False, f"Bloco #{idx} da seção precisa de campo 'tipo'."
    return True, ""


def _validate_notion_consolidation(payload: Any) -> tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Consolidação deve ser um objeto JSON."
    if not str(payload.get("titulo", "")).strip():
        return False, "Consolidação precisa de campo 'titulo'."
    sr = payload.get("sintese_rapida")
    if not isinstance(sr, dict) or not (sr.get("itens") or sr.get("texto")):
        return False, "Consolidação precisa de objeto 'sintese_rapida' com 'itens'."
    return True, ""


def _strip_inline_antes_balanced(text: str) -> tuple[str, list[str]]:
    """Remove ocorrências inline '(antes: ...)' com contagem balanceada de parênteses sem corromper outros parênteses."""
    if not text or "antes" not in text.lower():
        return text, []
    out_parts: list[str] = []
    extracted: list[str] = []
    pos = 0
    n = len(text)
    pat = re.compile(r"\(\s*antes\s*:", re.IGNORECASE)
    while pos < n:
        m = pat.search(text, pos)
        if not m:
            out_parts.append(text[pos:])
            break
        start = m.start()
        depth = 0
        end = -1
        for i in range(start, n):
            ch = text[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        if end == -1:
            out_parts.append(text[pos:])
            break
        before = text[pos:start]
        if before.endswith(" ") and end + 1 < n and text[end + 1] in (" ", ",", ".", ";", ":", ")", "\n"):
            before = before[:-1]
        out_parts.append(before)
        inner_note = text[start + 1 : end].strip()
        if inner_note:
            extracted.append(inner_note)
        pos = end + 1
    cleaned = re.sub(r"[ \t]{2,}", " ", "".join(out_parts)).strip()
    return cleaned, extracted


def _extract_inline_erratas(node: Any, erratas: list[str]) -> Any:
    if isinstance(node, str):
        cleaned, found = _strip_inline_antes_balanced(node)
        erratas.extend(found)
        return cleaned
    if isinstance(node, list):
        return [_extract_inline_erratas(item, erratas) for item in node]
    if isinstance(node, dict):
        return {
            k: (v if k in _STRUCTURAL_SPEC_KEYS else _extract_inline_erratas(v, erratas))
            for k, v in node.items()
        }
    return node


def _normalize_correction_key(text: Any) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    s = (
        s.replace("“", '"')
        .replace("”", '"')
        .replace("«", '"')
        .replace("»", '"')
        .replace("‘", "'")
        .replace("’", "'")
        .replace("—", "-")
        .replace("–", "-")
    )
    s = s.lower()
    s = re.sub(r"\s+", " ", s).strip()
    # Normaliza espaços ao redor de aspas e pontuação final simples
    s = re.sub(r'"\s+', '"', s)
    s = re.sub(r'\s+"', '"', s)
    s = re.sub(r"\s+([.,;:!?])", r"\1", s)
    s = s.rstrip(".;,: ")
    return s


_CORRECTION_STOPWORDS = {
    "a", "o", "os", "as", "de", "da", "do", "das", "dos", "em", "na", "no",
    "nas", "nos", "para", "por", "com", "sem", "que", "se", "ao", "aos",
    "um", "uma", "foi", "era", "ser", "ter", "e", "ou", "antes", "corrigido",
    "corrigida", "corrigidos", "corrigidas", "alterado", "alterada", "fonte",
    "texto", "original", "observacao", "nota", "ajuste", "ajustado", "ajustada",
}


def _correction_key_tokens(text: str) -> set[str]:
    norm = normalize_for_search(text)
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", norm)
        if len(tok) >= 2 and tok not in _CORRECTION_STOPWORDS
    }
    return tokens


def dedupe_correcoes_tecnicas(items: list[Any]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    kept_tokens: list[set[str]] = []
    for raw in items or []:
        txt = str(raw or "").strip()
        if not txt:
            continue
        key = _normalize_correction_key(txt)
        if not key or key in seen:
            continue
        tokens = _correction_key_tokens(txt)
        is_near_dup = False
        if len(tokens) >= 2:
            for prev_tokens in kept_tokens:
                if len(prev_tokens) < 2:
                    continue
                inter = len(tokens & prev_tokens)
                if not inter:
                    continue
                union = len(tokens | prev_tokens)
                jaccard = inter / union
                containment = inter / min(len(tokens), len(prev_tokens))
                if jaccard >= 0.65 or (min(len(tokens), len(prev_tokens)) >= 3 and containment >= 0.78):
                    is_near_dup = True
                    break
        if is_near_dup:
            continue
        seen.add(key)
        kept_tokens.append(tokens)
        out.append(txt)
    return out


def _append_errata_callout(blocos: list[dict[str, Any]], correcoes: list[str]) -> list[dict[str, Any]]:
    collected: list[str] = list(correcoes or [])
    filtered: list[dict[str, Any]] = []
    for blk in blocos:
        if (
            isinstance(blk, dict)
            and str(blk.get("tipo", "")).lower() == "callout"
            and "correcoes tecnicas" in normalize_for_search(str(blk.get("titulo", "")))
        ):
            if str(blk.get("texto") or "").strip():
                collected.append(str(blk.get("texto")).strip())
            for it in blk.get("itens") or []:
                txt = str(it.get("texto") if isinstance(it, dict) else it).strip()
                if txt:
                    collected.append(txt)
            continue
        filtered.append(blk)
    clean_notes = dedupe_correcoes_tecnicas(collected)
    if not clean_notes:
        return filtered
    filtered.append(
        {
            "tipo": "callout",
            "titulo": "Correções técnicas aplicadas à fonte",
            "cor": "gray_background",
            "icone": "📝",
            "itens": clean_notes,
        }
    )
    return filtered


def _block_signature(blk: dict[str, Any]) -> str:
    raw = json.dumps(
        {k: v for k, v in blk.items() if k not in _STRUCTURAL_SPEC_KEYS},
        ensure_ascii=False,
        sort_keys=True,
    )
    return normalize_for_search(raw)


def _section_digest(sec_title: str, blocos: list[dict[str, Any]]) -> str:
    headings = [
        str(b.get("texto", "")).strip()
        for b in blocos
        if isinstance(b, dict) and str(b.get("tipo", "")).lower() in ("h1", "h2", "heading_1", "heading_2") and b.get("texto")
    ]
    sample_items: list[str] = []
    for b in blocos:
        if not isinstance(b, dict):
            continue
        bt = str(b.get("tipo", "")).lower()
        if bt in ("paragraph", "callout", "fluxograma") and (b.get("texto") or b.get("titulo") or b.get("etapas")):
            txt = str(b.get("titulo") or b.get("texto") or " → ".join(b.get("etapas") or [])).strip()
            if txt:
                sample_items.append(txt[:140])
        elif bt in ("bullet", "number") and isinstance(b.get("itens"), list):
            for it in b["itens"][:3]:
                t = str(it.get("texto") if isinstance(it, dict) else it).strip()
                if t:
                    sample_items.append(t[:120])
        if len(sample_items) >= 5:
            break
    return f"- Seção '{sec_title}': tópicos={headings[:6]} | destaques={sample_items[:5]}"


_KNOWN_TOPIC_HEADERS: set[str] = {
    "introducao",
    "definicao",
    "conceito",
    "epidemiologia",
    "etiologia",
    "fisiopatologia",
    "patogenese",
    "quadro clinico",
    "manifestacoes clinicas",
    "diagnostico",
    "criterios diagnosticos",
    "exames complementares",
    "diagnostico diferencial",
    "classificacao",
    "tratamento",
    "conduta",
    "manejo",
    "prognostico",
    "complicacoes",
    "prevencao",
    "seguimento",
    "saf/saaf",
}

_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*•◦▪‣–—]|\d+\s*[)\]])\s+")
_MD_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$")
_NUMBERED_HEADING_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*|[IVXLCDM]+)[.)]\s+(.+?)\s*$")


_IMG_ANCHOR_TEXT_RE = re.compile(r"\[\[IMG_\d+\]\]")
_PART_SUFFIX_RE = re.compile(r"\s*\(parte\s+\d+/\d+\)\s*$", re.IGNORECASE)
_BOLD_SUBHEADING_RE = re.compile(r"^\s*\*\*([^*\n]{3,55})\*\*\s*:?\s*$")
_INLINE_PREFIX_HEADING_RE = re.compile(r"^\s*([A-ZÀ-Ú][^:\n]{2,40}):\s+\S")


def _detect_clean_structural_heading(line: str) -> str | None:
    """Camada 1: detecta cabeçalhos estruturais reais. NUNCA trata frases > 60 chars, bullets ou [[IMG_N]] como título."""
    s = str(line or "").strip()
    if len(s) < 2:
        return None
    if _IMG_ANCHOR_TEXT_RE.search(s):
        return None

    # 1) Markdown explícito (#, ##, ###)
    m_md = _MD_HEADING_RE.match(s)
    if m_md:
        title = m_md.group(1).strip().rstrip(":").strip()
        return title[:80] if title and not _IMG_ANCHOR_TEXT_RE.search(title) else None

    # 2) NUNCA bullets ou frases longas (> 60 chars)
    if _BULLET_PREFIX_RE.match(s) or len(s) > 60:
        return None

    # Ignora linhas que terminam como frase comum
    if s.endswith((".", ",", ";", "?", "!")):
        return None

    # 3) Linhas curtas terminadas em ':' (ex.: Epidemiologia:, Manifestações renais:)
    if s.endswith(":"):
        candidate = s[:-1].strip()
        if len(candidate) >= 2 and len(candidate.split()) <= 7 and not re.match(r"^\d+:\d+$", s):
            return candidate
        return None

    # 4) Títulos numerados curtos (ex.: 1. Epidemiologia, 2.1 Manifestações Renais)
    m_num = _NUMBERED_HEADING_RE.match(s)
    if m_num:
        cand = m_num.group(1).strip()
        if 2 <= len(cand) <= 55 and len(cand.split()) <= 7:
            return s

    # 5) Cabeçalhos médicos conhecidos ou siglas curtas (ex.: SAF/SAAF)
    norm = normalize_for_search(s)
    if norm in _KNOWN_TOPIC_HEADERS:
        return s

    # 6) CAIXA ALTA curta e sem pontuação de frase (ex.: SAF/SAAF, QUADRO CLÍNICO) — nunca frases longas
    alpha = [ch for ch in s if ch.isalpha()]
    if alpha and all(ch.isupper() for ch in alpha) and len(s) <= 40 and len(s.split()) <= 4:
        return s

    return None


def _derive_subpart_title(base_title: str, part_body: str, part_idx: int, total_parts: int) -> str:
    """Deriva um título coerente a partir do primeiro subtítulo/tema real encontrado dentro do trecho."""
    clean_base = _PART_SUFFIX_RE.sub("", str(base_title or "").strip()).strip() or "Seção"
    base_norm = normalize_for_search(clean_base)
    lines = [ln.strip() for ln in str(part_body or "").splitlines() if ln.strip()]
    for ln in lines[:18]:
        if _IMG_ANCHOR_TEXT_RE.search(ln):
            continue
        sub = _detect_clean_structural_heading(ln)
        is_major = bool(sub and (_MD_HEADING_RE.match(ln) or _NUMBERED_HEADING_RE.match(ln) or normalize_for_search(sub) in _KNOWN_TOPIC_HEADERS))
        if not sub:
            m_bold = _BOLD_SUBHEADING_RE.match(ln)
            if m_bold:
                sub = m_bold.group(1).strip().rstrip(":").strip()
            else:
                m_pre = _INLINE_PREFIX_HEADING_RE.match(ln)
                if m_pre:
                    cand = m_pre.group(1).strip()
                    if (
                        len(cand.split()) <= 5
                        and normalize_for_search(cand) not in {"obs", "nota", "atencao", "ex", "exemplo", "fonte"}
                        and not re.match(r"^\d+$", cand)
                    ):
                        sub = cand
        if not sub:
            continue
        sub_norm = normalize_for_search(sub)
        if not sub_norm or sub_norm == base_norm:
            continue
        if is_major or base_norm == "visao geral":
            return sub[:75]
        return f"{clean_base} — {sub}"[:75]
    return f"{clean_base} (parte {part_idx}/{total_parts})"


def _subdivide_oversized_section(title: str, body: str, max_chars: int = 2800) -> list[tuple[str, str]]:
    """Subdivide deterministicamente uma seção > max_chars em blocos completos de ~1.800–2.500 chars (<= max_chars)."""
    clean = body.strip()
    if len(clean) <= max_chars:
        return [(title, clean)]

    target_chars = min(max_chars, max(1600, int(max_chars * 0.85)))
    # Quebra por parágrafos, depois linhas, depois frases
    raw_units = [u.strip() for u in re.split(r"\n\s*\n", clean) if u.strip()]
    units: list[str] = []
    for u in raw_units:
        if len(u) <= max_chars:
            units.append(u)
            continue
        lines = [ln.strip() for ln in u.splitlines() if ln.strip()]
        for ln in lines:
            if len(ln) <= max_chars:
                units.append(ln)
            else:
                sents = [st.strip() for st in re.split(r"(?<=[.!?;])\s+", ln) if st.strip()]
                for st in sents:
                    if len(st) <= max_chars:
                        units.append(st)
                    else:
                        # Quebra segura por espaço de palavras
                        pos = 0
                        while pos < len(st):
                            end = min(len(st), pos + target_chars)
                            if end < len(st):
                                sp = st.rfind(" ", pos, end)
                                if sp > pos + 200:
                                    end = sp
                            piece = st[pos:end].strip()
                            if piece:
                                units.append(piece)
                            pos = end

    parts: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for unit in units:
        add_len = len(unit) + (2 if buf else 0)
        if buf and (buf_len + add_len > max_chars or (buf_len >= 1800 and buf_len + add_len > target_chars)):
            parts.append("\n\n".join(buf))
            buf = [unit]
            buf_len = len(unit)
        else:
            buf.append(unit)
            buf_len += add_len
    if buf:
        parts.append("\n\n".join(buf))

    total = len(parts)
    if total <= 1:
        return [(title, clean[:max_chars])]
    return [(_derive_subpart_title(title, p, i, total), p) for i, p in enumerate(parts, start=1)]


def _base_theme_key(title: str) -> str:
    clean = _PART_SUFFIX_RE.sub("", str(title or "").strip())
    clean = clean.split("—")[0].split("·")[0].strip()
    return normalize_for_search(clean)


def _is_tiny_image_section(title: str, body: str) -> bool:
    has_img = bool(_IMG_ANCHOR_TEXT_RE.search(body) or _IMG_ANCHOR_TEXT_RE.search(title))
    if not has_img:
        return False
    non_img = _IMG_ANCHOR_TEXT_RE.sub("", body).strip()
    return len(non_img) < 80


_ORPHAN_MERGE_RIGHT_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]\s*\S{1,35}|[A-ZÀ-Ú]{2,8}\.?:(?:\s+\S{1,35})?)$"
)


def _clean_heading_orphan_suffix(text: str) -> str:
    """Remove sufixos residuais de corte na segmentação (ex.: 'Visão Geral · 1. Abortivo' -> 'Visão Geral') e marcadores 'TTO.:' órfãos."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = re.sub(
        r"\s*·\s*(?:\d+(?:\.\d+)*[.)]\s*[^·\n]{1,40}|[A-ZÀ-Ú]{2,8}\.?:(?:\s+[^·\n]{0,40})?)\s*$",
        "",
        s,
    ).strip()
    s = re.sub(r"^\s*(?:TTO\.?:)\s*(?=\d+[.)]\s+|\S|$)", "", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"\s+\bTTO\.?:\s*$", "", s, flags=re.IGNORECASE).strip()
    return s.rstrip(" ·").strip()


def _merge_two_titles(t_left: str, t_right: str, *, left_is_image: bool = False, right_is_image: bool = False) -> str:
    clean_left = _clean_heading_orphan_suffix(t_left) or str(t_left or "").strip()
    clean_right = _clean_heading_orphan_suffix(t_right) or str(t_right or "").strip()
    if right_is_image or _IMG_ANCHOR_TEXT_RE.search(t_right):
        return clean_left
    if left_is_image or _IMG_ANCHOR_TEXT_RE.search(t_left):
        return clean_right
    if not clean_right or _ORPHAN_MERGE_RIGHT_RE.match(t_right.strip()) or _ORPHAN_MERGE_RIGHT_RE.match(clean_right):
        return clean_left
    b_left = _base_theme_key(clean_left)
    b_right = _base_theme_key(clean_right)
    if b_left and b_left == b_right:
        no_part = _PART_SUFFIX_RE.sub("", clean_left).strip()
        return no_part or clean_left
    if normalize_for_search(clean_right) in normalize_for_search(clean_left):
        return clean_left
    if normalize_for_search(clean_left) in normalize_for_search(clean_right):
        return clean_right
    combined = f"{clean_left} · {clean_right}"
    return combined[:75].rstrip(" ·")


def _merge_short_sections(
    sections: list[tuple[str, str]],
    *,
    min_chars: int = 900,
    max_merge_chars: int = 2800,
    min_sections: int = 1,
) -> list[tuple[str, str]]:
    """Consolida seções curtas (< 900 chars) e blinda placeholders [[IMG_N]] para nunca virarem seção isolada."""
    work = [(str(t or "Seção").strip(), str(b or "").strip()) for t, b in sections if str(b or "").strip()]
    if len(work) <= 1:
        return work

    # Passo 1: âncoras de imagem isoladas (< 80 chars úteis) SEMPRE são absorvidas pela seção adjacente
    changed = True
    while changed and len(work) > 1:
        changed = False
        for i, (t, b) in enumerate(work):
            if not _is_tiny_image_section(t, b):
                continue
            if i > 0:
                pt, pb = work[i - 1]
                work[i - 1] = (_merge_two_titles(pt, t, right_is_image=True), f"{pb.rstrip()}\n\n{b.lstrip()}")
                work.pop(i)
            else:
                nt, nb = work[i + 1]
                work[i + 1] = (_merge_two_titles(t, nt, left_is_image=True), f"{b.rstrip()}\n\n{nb.lstrip()}")
                work.pop(i)
            changed = True
            break

    # Passo 2: mescla seções curtas (< min_chars) com a vizinha mais coerente até max_merge_chars
    changed = True
    while changed and len(work) > max(1, min_sections):
        changed = False
        for i, (t, b) in enumerate(work):
            if len(b) >= min_chars:
                continue
            can_prev = i > 0 and (len(work[i - 1][1]) + 2 + len(b) <= max_merge_chars)
            can_next = i + 1 < len(work) and (len(b) + 2 + len(work[i + 1][1]) <= max_merge_chars)
            if not can_prev and not can_next:
                continue

            cur_theme = _base_theme_key(t)
            prev_same = can_prev and bool(cur_theme) and (_base_theme_key(work[i - 1][0]) == cur_theme)
            next_same = can_next and bool(cur_theme) and (_base_theme_key(work[i + 1][0]) == cur_theme)

            if prev_same:
                target = "prev"
            elif next_same:
                target = "next"
            elif can_prev and (not can_next or len(work[i - 1][1]) <= len(work[i + 1][1])):
                target = "prev"
            else:
                target = "next"

            if target == "prev":
                pt, pb = work[i - 1]
                work[i - 1] = (_merge_two_titles(pt, t), f"{pb.rstrip()}\n\n{b.lstrip()}")
                work.pop(i)
            else:
                nt, nb = work[i + 1]
                work[i + 1] = (_merge_two_titles(t, nt), f"{b.rstrip()}\n\n{nb.lstrip()}")
                work.pop(i)
            changed = True
            break

    return work


_ORPHAN_MARKER_RE = re.compile(
    r"^(?:[A-ZÀ-Ú]{2,8}\.?:|\d+(?:\.\d+)*[.)]|[IVXLCDM]+[.)])\s*\S",
)


def _is_orphan_heading_line(line: str) -> bool:
    """Detecta se uma linha final isolada é apenas título/marcador de início de tópico (ex.: 'TTO.: 1. Abortivo')."""
    s = str(line or "").strip()
    if not s or len(s) > 65 or _IMG_ANCHOR_TEXT_RE.search(s):
        return False
    if _BULLET_PREFIX_RE.match(s) and not s.endswith(":"):
        return False
    if _detect_clean_structural_heading(s) is not None:
        return True
    if _BOLD_SUBHEADING_RE.match(s):
        return True
    if s.endswith((".", "?", "!", ";")):
        return False
    words = s.split()
    if len(words) > 7:
        return False
    if s.endswith(":"):
        return True
    if _ORPHAN_MARKER_RE.match(s) and (":" in s or len(words) <= 5):
        return True
    return False


def _rebalance_trailing_orphan_headings(
    sections: list[tuple[str, str]],
    *,
    max_chars: int = 2800,
) -> list[tuple[str, str]]:
    """Move 1–2 linhas finais órfãs de título/marcador para o início da seção seguinte."""
    work = [(t, b) for t, b in sections if b.strip()]
    if len(work) <= 1:
        return work
    for i in range(len(work) - 1):
        t_cur, b_cur = work[i]
        t_nxt, b_nxt = work[i + 1]
        raw_lines = b_cur.rstrip().splitlines()
        # Verifica até 2 últimas linhas não vazias
        non_empty_indices = [idx for idx, ln in enumerate(raw_lines) if ln.strip()]
        if len(non_empty_indices) < 2:
            continue
        move_from_idx: int | None = None
        for k in (1, 2):
            if len(non_empty_indices) <= k:
                break
            tail_indices = non_empty_indices[-k:]
            if all(_is_orphan_heading_line(raw_lines[idx]) for idx in tail_indices):
                move_from_idx = tail_indices[0]
        if move_from_idx is None:
            continue
        prefix_body = "\n".join(raw_lines[:move_from_idx]).strip()
        moved_block = "\n".join(ln.strip() for ln in raw_lines[move_from_idx:] if ln.strip()).strip()
        if not prefix_body or not moved_block:
            continue
        new_next = f"{moved_block}\n{b_nxt.lstrip()}"
        if len(new_next) <= max_chars:
            work[i] = (t_cur, prefix_body)
            work[i + 1] = (t_nxt, new_next)
    return work


def segment_topic_sections(
    text: str,
    *,
    max_chars: int = 2800,
    use_ai: bool = True,
    keys: list[str] | None = None,
    extra_keys: str = "",
    router: AIRouter = default_router,
    usage_sink: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """Pipeline em 2 camadas + mesclagem inteligente:
    1) Detecção estrutural limpa (determinística, sem falsos positivos em frases >60 chars ou [[IMG_N]]).
    2) Refinamento por IA leve (Gemini rápido) se <3 seções ou qualquer seção >2800 chars + subdivisão determinística <=2800 chars.
    3) Consolidação de seções curtas (<900 chars) e blindagem de [[IMG_N]].
    """
    clean = str(text or "").strip()
    if not clean:
        return []
    eff_max = max(800, min(int(max_chars or 2800), 2800))

    # Camada 1: detecção estrutural determinística
    sections: list[tuple[str, str]] = []
    cur_title = "Visão Geral"
    cur_lines: list[str] = []
    for line in clean.splitlines():
        heading = _detect_clean_structural_heading(line)
        if heading:
            prev = "\n".join(cur_lines).strip()
            if prev:
                sections.append((cur_title, prev))
            cur_title = heading
            cur_lines = [line.strip()]
        else:
            cur_lines.append(line)
    tail = "\n".join(cur_lines).strip()
    if tail:
        sections.append((cur_title, tail))
    if not sections:
        sections = [("Visão Geral", clean)]

    # Camada 2: refinamento leve por Gemini rápido se <3 seções válidas ou alguma seção > eff_max
    needs_ai = use_ai and len(clean) > 1200 and (len(sections) < 3 or any(len(body) > eff_max for _, body in sections))
    if needs_ai:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", clean) if p.strip()]
        if len(paragraphs) < 4:
            paragraphs = [ln.strip() for ln in clean.splitlines() if ln.strip()]
        if len(paragraphs) >= 3:
            # Agrupa em no máximo 80 blocos numerados para caber no prompt rápido
            step = max(1, (len(paragraphs) + 79) // 80)
            grouped_p: list[str] = [
                "\n\n".join(paragraphs[i : i + step]) for i in range(0, len(paragraphs), step)
            ]
            preview_lines = [f"[P{idx}] {p[:140].replace(chr(10), ' ')}" for idx, p in enumerate(grouped_p)]
            ai_prompt = (
                "Identifique os títulos temáticos reais e onde começa cada seção neste material médico.\n"
                f"Retorne JSON: {{\"secoes\": [{{\"titulo\": \"Título curto e limpo\", \"inicio_p\": 0}}]}} "
                f"(índices entre 0 e {len(grouped_p) - 1}, em ordem crescente, para que cada seção tenha no máximo ~2500 chars).\n\n"
                + "\n".join(preview_lines)
            )
            try:
                parsed, _seg_resp = router.generate_json(
                    ai_prompt,
                    prefer_openrouter=False,
                    use_openrouter=False,
                    fast=True,
                    max_output_tokens=1024,
                    timeout_s=15.0,
                    gemini_budget_s=18.0,
                    keys=keys,
                    extra_keys=extra_keys,
                    system_instruction="Você segmenta textos médicos em tópicos limpos. Responda APENAS JSON válido.",
                )
                if usage_sink is not None and _seg_resp is not None:
                    usage_sink.append(_seg_resp)
                raw_secs = parsed.get("secoes") if isinstance(parsed, dict) else None
                if isinstance(raw_secs, list) and len(raw_secs) >= 2:
                    markers: list[tuple[int, str]] = []
                    last_idx = -1
                    for item in raw_secs:
                        if not isinstance(item, dict):
                            continue
                        try:
                            p_idx = int(item.get("inicio_p"))
                        except (TypeError, ValueError):
                            continue
                        t = str(item.get("titulo") or "").strip()
                        if 0 <= p_idx < len(grouped_p) and p_idx > last_idx and t and not _IMG_ANCHOR_TEXT_RE.search(t):
                            markers.append((p_idx, t[:70]))
                            last_idx = p_idx
                    if len(markers) >= 2:
                        if markers[0][0] > 0:
                            markers.insert(0, (0, "Visão Geral"))
                        ai_sections: list[tuple[str, str]] = []
                        for i_m, (start_p, m_title) in enumerate(markers):
                            end_p = markers[i_m + 1][0] if i_m + 1 < len(markers) else len(grouped_p)
                            body = "\n\n".join(grouped_p[start_p:end_p]).strip()
                            if body:
                                ai_sections.append((m_title, body))
                        if ai_sections:
                            sections = ai_sections
            except Exception as exc:
                logger.info("Refinamento leve de tópicos via Gemini pulado (%s); usando divisão determinística.", exc)

    # Garantia rígida de limite <= eff_max (2800 chars) em todas as seções
    bounded: list[tuple[str, str]] = []
    for title, body in sections:
        bounded.extend(_subdivide_oversized_section(title, body, max_chars=eff_max))

    # Consolidação de seções curtas (< 900 chars) + blindagem de [[IMG_N]]
    merge_cap = min(2900, max(eff_max, 2800))
    consolidated = _merge_short_sections(
        bounded,
        min_chars=900,
        max_merge_chars=merge_cap,
        min_sections=3 if len(clean) > 4000 else 1,
    )
    consolidated = _rebalance_trailing_orphan_headings(consolidated, max_chars=merge_cap)

    return [
        {"index": idx, "title": t, "text": b, "chars": len(b)}
        for idx, (t, b) in enumerate(consolidated)
    ]


_PRESERVED_ACRONYMS: dict[str, str] = {
    "has": "HAS",
    "hsa": "HSA",
    "hii": "HII",
    "ichd-3": "ICHD-3",
    "ichd": "ICHD",
    "aines": "AINEs",
    "aine": "AINE",
    "tc": "TC",
    "rnm": "RNM",
    "rm": "RM",
    "mev": "MEV",
    "cgrp": "CGRP",
    "hiv": "HIV",
    "les": "LES",
    "saf": "SAF",
    "saaf": "SAAF",
    "avc": "AVC",
    "ait": "AIT",
    "car": "CAR",
    "snc": "SNC",
    "lcr": "LCR",
    "sca": "SCA",
    "iam": "IAM",
    "ecg": "ECG",
    "uti": "UTI",
    "pa": "PA",
    "fc": "FC",
    "pam": "PAM",
    "tsh": "TSH",
    "t4": "T4",
    "t3": "T3",
    "pth": "PTH",
    "usg": "USG",
    "paaf": "PAAF",
    "ieca": "IECA",
    "bra": "BRA",
    "iv": "IV",
    "ev": "EV",
    "vo": "VO",
    "im": "IM",
    "sc": "SC",
    "sl": "SL",
    "rx": "RX",
    "dheg": "DHEG",
    "dum": "DUM",
    "ccn": "CCN",
    "eeg": "EEG",
    "fan": "FAN",
    "tpo": "TPO",
    "trab": "TRAB",
    "nis": "NIS",
    "tg": "TG",
    "dpoc": "DPOC",
    "tep": "TEP",
    "tvp": "TVP",
    "pcr": "PCR",
    "vhs": "VHS",
    "vpn": "VPN",
    "vpp": "VPP",
    "sus": "SUS",
    "oms": "OMS",
    "drc": "DRC",
    "ira": "IRA",
    "icc": "ICC",
    "nihss": "NIHSS",
    "tgo": "TGO",
    "tgp": "TGP",
    "bav": "BAV",
    "fa": "FA",
    "acls": "ACLS",
    "atls": "ATLS",
    "pals": "PALS",
    "cta": "CTA",
    "pt-br": "PT-BR",
    "sna": "SNA",
    "vef1": "VEF1",
    "cvf": "CVF",
    "spo2": "SpO2",
    "pao2": "PaO2",
    "paco2": "PaCO2",
    "tirads": "TIRADS",
    "birads": "BI-RADS",
    "bi-rads": "BI-RADS",
    "ii": "II",
    "iii": "III",
    "iv": "IV",
    "vi": "VI",
}

_CALLOUT_CLICHE_PHRASES: set[str] = {
    "alerta terapeutico fundamental para provas de residencia medica",
    "alerta terapeutico fundamental para provas de residencia",
    "tratamento agudo e preventivo obrigatorio",
    "criterio de exclusao diagnostica",
    "alerta clinico fundamental para provas de residencia medica",
    "alerta clinico fundamental para provas de residencia",
    "conduta imediata obrigatoria em provas",
}

_HEADING_TYPES_MAP: dict[str, int] = {
    "h1": 1,
    "heading_1": 1,
    "h2": 2,
    "heading_2": 2,
    "h3": 3,
    "heading_3": 3,
}

_NUMBERED_PREFIX_WITH_EMOJI_RE = re.compile(
    r"^((?:[^\w\s]\s*)*)(\d+(?:\.\d+)*)\s*[.)\-–—:]\s+(.+)$"
)
_BARE_NUMBER_HEADING_RE = re.compile(
    r"^(?:#+\s*)?(?:\d+(?:\.\d+)*|[IVXLCDM]+)?[.):\-–—\s]*$"
)


def _normalize_uppercase_heading(text: str) -> str:
    """Converte headings totalmente em CAIXA ALTA para Sentence case preservando siglas médicas conhecidas."""
    s = re.sub(r"^\s*#{1,6}\s*", "", str(text or "").strip()).strip()
    if not s:
        return ""
    tokens = re.findall(r"[A-Za-zÀ-Úà-ú0-9]+(?:-[A-Za-zÀ-Úà-ú0-9]+)*", s)
    non_acronym_alpha = [
        tok
        for tok in tokens
        if any(c.isalpha() for c in tok) and tok.lower() not in _PRESERVED_ACRONYMS
    ]
    if not non_acronym_alpha:
        return s
    # Só converte se todas as palavras não-siglas com >= 2 letras estiverem sem minúsculas (CAIXA ALTA)
    multi_alpha = [tok for tok in non_acronym_alpha if sum(c.isalpha() for c in tok) >= 2]
    if not multi_alpha or any(any(c.islower() for c in tok) for tok in multi_alpha):
        return s

    first_alpha_done = False

    def _repl(m: re.Match[str]) -> str:
        nonlocal first_alpha_done
        tok = m.group(0)
        low = tok.lower()
        if not any(c.isalpha() for c in tok):
            return tok
        if low in _PRESERVED_ACRONYMS:
            first_alpha_done = True
            return _PRESERVED_ACRONYMS[low]
        out = low
        if not first_alpha_done:
            out = out[0].upper() + out[1:]
            first_alpha_done = True
        return out

    return re.sub(r"[A-Za-zÀ-Úà-ú0-9]+(?:-[A-Za-zÀ-Úà-ú0-9]+)*", _repl, s)


def _clean_heading_text(text: str) -> str:
    cleaned = _clean_heading_orphan_suffix(text)
    cleaned = re.sub(r"^\s*#{1,6}\s*", "", cleaned).strip()
    if not cleaned:
        return ""
    no_emoji = re.sub(r"[^\w\s./):\-–—#]", "", cleaned).strip()
    if _BARE_NUMBER_HEADING_RE.fullmatch(no_emoji):
        return ""
    return _normalize_uppercase_heading(cleaned)


def _is_cliche_callout_line(text: str) -> bool:
    norm = normalize_for_search(str(text or "").strip().rstrip(".;:! "))
    return bool(norm) and norm in _CALLOUT_CLICHE_PHRASES


def _is_orphan_revisar_block(blk: dict[str, Any]) -> bool:
    txt = str(blk.get("texto") or "").strip()
    if not txt:
        return True
    low = normalize_for_search(txt)
    return any(
        tok in low
        for tok in ("corte de secao", "cabecalho orfao", "trecho solto", "tto.:", "tto:")
    )


def _clean_single_block_pollution(blk: dict[str, Any]) -> dict[str, Any] | None:
    bt = str(blk.get("tipo") or "").strip().lower()
    b = copy.deepcopy(blk)

    if bt in _HEADING_TYPES_MAP:
        txt = _clean_heading_text(str(b.get("texto") or b.get("titulo") or ""))
        if not txt:
            return None
        b["texto"] = txt
        if "titulo" in b:
            b.pop("titulo", None)
        return b

    if bt == "revisar" and _is_orphan_revisar_block(b):
        return None

    if bt == "callout":
        titulo = _clean_heading_text(str(b.get("titulo") or ""))
        if titulo:
            b["titulo"] = titulo
        raw_txt = str(b.get("texto") or "").strip()
        if raw_txt:
            kept_lines = [ln for ln in raw_txt.splitlines() if ln.strip() and not _is_cliche_callout_line(ln)]
            b["texto"] = "\n".join(kept_lines).strip()
        if isinstance(b.get("itens"), list):
            clean_itens: list[Any] = []
            for it in b["itens"]:
                if isinstance(it, dict):
                    it_txt = str(it.get("texto") or it.get("titulo") or "").strip()
                    if it_txt and not _is_cliche_callout_line(it_txt):
                        clean_itens.append(it)
                else:
                    it_txt = str(it or "").strip()
                    if it_txt and not _is_cliche_callout_line(it_txt):
                        clean_itens.append(it_txt)
            b["itens"] = clean_itens
        if isinstance(b.get("filhos"), list):
            b["filhos"] = clean_car3_blocks(b["filhos"])
        has_body = bool(
            str(b.get("texto") or "").strip()
            or (b.get("itens") or [])
            or (b.get("filhos") or [])
        )
        if not has_body:
            return None
        return b

    if bt in ("columns", "column_list") and isinstance(b.get("colunas"), list):
        new_cols = []
        for col in b["colunas"]:
            if not isinstance(col, dict):
                continue
            c_copy = dict(col)
            if c_copy.get("titulo"):
                cleaned_ct = _clean_heading_text(str(c_copy["titulo"]))
                if cleaned_ct:
                    c_copy["titulo"] = cleaned_ct
                else:
                    c_copy.pop("titulo", None)
            if isinstance(c_copy.get("blocos"), list):
                c_copy["blocos"] = clean_car3_blocks(c_copy["blocos"])
            new_cols.append(c_copy)
        b["colunas"] = new_cols
        return b

    if bt == "toggle" and isinstance(b.get("filhos"), list):
        b["filhos"] = clean_car3_blocks(b["filhos"])
        return b

    return b


def _normalize_broken_heading_numbering(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove prefixos numéricos em H1/H2/H3 quando houver reinício (ex.: 1..5 -> 1..2) ou duplicação."""
    for target_level in (1, 2, 3):
        numbered_entries: list[tuple[int, tuple[int, ...], str, str]] = []
        for idx, blk in enumerate(blocks):
            bt = str(blk.get("tipo") or "").strip().lower()
            if _HEADING_TYPES_MAP.get(bt) != target_level:
                continue
            txt = str(blk.get("texto") or "").strip()
            m = _NUMBERED_PREFIX_WITH_EMOJI_RE.match(txt)
            if not m:
                continue
            emoji_prefix, num_str, rest = m.group(1), m.group(2), m.group(3).strip()
            if not rest:
                continue
            num_tuple = tuple(int(p) for p in num_str.split("."))
            numbered_entries.append((idx, num_tuple, emoji_prefix, rest))

        if len(numbered_entries) < 2:
            continue
        has_inconsistency = False
        seen_nums: set[tuple[int, ...]] = set()
        prev_num: tuple[int, ...] | None = None
        for _, num_tuple, _, _ in numbered_entries:
            if num_tuple in seen_nums or (prev_num is not None and num_tuple <= prev_num):
                has_inconsistency = True
                break
            seen_nums.add(num_tuple)
            prev_num = num_tuple
        if not has_inconsistency:
            continue

        for idx, _, emoji_prefix, rest in numbered_entries:
            clean_rest = rest[0].upper() + rest[1:] if rest and rest[0].islower() else rest
            blocks[idx]["texto"] = f"{emoji_prefix}{clean_rest}".strip()
    return blocks


def clean_car3_blocks(blocks: list[Any]) -> list[dict[str, Any]]:
    """Limpeza determinística anti-poluição visual nos blocos CAR 3."""
    if not isinstance(blocks, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for raw_b in blocks:
        if not isinstance(raw_b, dict):
            continue
        res = _clean_single_block_pollution(raw_b)
        if res is not None:
            cleaned.append(res)

    # Remove headings vazios sem conteúdo abaixo antes do próximo heading de mesmo/maior nível, divider ou fim
    changed = True
    while changed and cleaned:
        changed = False
        to_drop: set[int] = set()
        for i, blk in enumerate(cleaned):
            bt = str(blk.get("tipo") or "").strip().lower()
            lvl = _HEADING_TYPES_MAP.get(bt)
            if lvl is None:
                continue
            has_content = False
            for j in range(i + 1, len(cleaned)):
                nbt = str(cleaned[j].get("tipo") or "").strip().lower()
                if nbt == "divider":
                    break
                nlvl = _HEADING_TYPES_MAP.get(nbt)
                if nlvl is not None:
                    if nlvl <= lvl:
                        break
                    continue
                if nbt in ("toc", "table_of_contents"):
                    continue
                if _doc_text_length(cleaned[j]) > 0 or nbt in ("image_anchor", "image"):
                    has_content = True
                    break
            if not has_content:
                to_drop.add(i)
        if to_drop:
            cleaned = [b for idx, b in enumerate(cleaned) if idx not in to_drop]
            changed = True

    # Remove divisores consecutivos ou no final
    deduped_dividers: list[dict[str, Any]] = []
    for blk in cleaned:
        bt = str(blk.get("tipo") or "").strip().lower()
        if bt == "divider":
            if not deduped_dividers:
                continue
            prev_bt = str(deduped_dividers[-1].get("tipo") or "").strip().lower()
            if prev_bt in ("divider", "toc", "table_of_contents"):
                continue
        deduped_dividers.append(blk)
    while deduped_dividers and str(deduped_dividers[-1].get("tipo") or "").strip().lower() == "divider":
        deduped_dividers.pop()

    return _normalize_broken_heading_numbering(deduped_dividers)


def _is_response_truncated(resp: AIResponse | None) -> bool:
    if resp is None:
        return False
    fr = str(getattr(resp, "finish_reason", "") or "").strip().lower()
    if fr in ("length", "max_tokens", "finish_reason_max_tokens") or "max_tokens" in fr:
        return True
    txt = str(getattr(resp, "text", "") or "")
    return bool(txt) and was_json_truncated(txt)


def _count_substantive_blocks(blocos: list[dict[str, Any]]) -> int:
    count = 0
    for b in blocos:
        if not isinstance(b, dict):
            continue
        bt = str(b.get("tipo") or "").strip().lower()
        if bt in ("divider", "toc", "table_of_contents"):
            continue
        if bt in ("image_anchor", "image"):
            count += 1
            continue
        if _doc_text_length(b) >= 4:
            count += 1
    return count


def _has_only_loose_heading(blocos: list[dict[str, Any]]) -> bool:
    non_struct = [
        b
        for b in blocos
        if isinstance(b, dict) and str(b.get("tipo") or "").strip().lower() not in ("divider", "toc", "table_of_contents")
    ]
    if not non_struct:
        return True
    return all(str(b.get("tipo") or "").strip().lower() in _HEADING_TYPES_MAP for b in non_struct)


_CAR3_SECTION_PROMPT_VERSION = hashlib.sha256(_NOTION_PDF_SECTION_SYSTEM.encode("utf-8")).hexdigest()[:12]


def generate_notion_section(
    tema: str,
    *,
    section_title: str,
    section_text: str,
    section_index: int = 0,
    total_sections: int = 1,
    instrucao_usuario: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 95.0,
    force_refresh: bool = False,
    prefer_openrouter: bool = False,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(section_text or "").strip():
        return _envelope(
            {"section_title": section_title, "blocos": [], "correcoes_tecnicas": []},
            avisos=[f"Seção '{section_title}' vazia."],
        )
    cleaned_section_text, media_map = strip_heavy_media_for_ai(section_text)
    expected_refs = list(dict.fromkeys(re.findall(r"\[\[(IMG_\d+)\]\]", cleaned_section_text)))
    anchor_note = (
        "\nOBRIGATÓRIO: preserve TODAS estas âncoras de imagem usando "
        '{"tipo": "image_anchor", "ref": "IMG_X"} na posição correspondente: '
        + ", ".join(expected_refs)
        + ".\n"
        if expected_refs
        else ""
    )
    prompt = (
        f"Tema geral do resumo: {tema.strip() or section_title.strip()}\n"
        f"Seção atual ({section_index + 1} de {max(1, total_sections)}): {section_title.strip()}\n"
        + (f"Foco solicitado: {instrucao_usuario.strip()}\n" if instrucao_usuario.strip() else "")
        + anchor_note
        + "\nEstruture 100% do conteúdo deste trecho no padrão estruturado sem omitir mecanismos, valores de corte, exceções de subgrupos, histologia, exames ou condutas (do início até a última linha):\n"
        + f"\n{cleaned_section_text.strip()[:9000]}"
    )

    # Gemini grátis primeiro por padrão; só escala para OpenRouter se prefer_openrouter=True ou se Gemini falhar/truncar
    use_openrouter_first = bool(prefer_openrouter)
    eff_fast = False
    eff_timeout = timeout_s
    eff_budget = None if use_openrouter_first else 35.0

    sec_cache_key = "car3_sec:" + hashlib.sha256(
        json.dumps(
            {
                "section_text": section_text,
                "user_instruction": instrucao_usuario,
                "prompt_version": _CAR3_SECTION_PROMPT_VERSION,
                "prefer_openrouter": bool(use_openrouter_first),
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    if not force_refresh:
        cached_sec = _ai_cache_get(sec_cache_key)
        if isinstance(cached_sec, dict) and "blocos" in cached_sec:
            cache_resp = AIResponse(
                text="",
                model="local-sha256",
                key_index=0,
                ttft_s=0.0,
                total_s=0.0,
                provider="cache",
                fallback_used=False,
                wall_s=0.0,
                prompt_tokens=0,
                completion_tokens=0,
                cached_tokens=0,
                cost_usd=0.0,
            )
            env = _envelope(copy.deepcopy(cached_sec), resp=cache_resp)
            env["cache_hit"] = True
            env["telemetria"]["cache_hit"] = True
            return env

    or_max_tokens = min(8192, max(3200, int(len(section_text) * 2.5)))

    def _call_section(
        call_prompt: str,
        *,
        prefer_or: bool,
        max_tok: int,
        call_timeout: float,
        call_budget: float | None,
    ) -> tuple[dict[str, Any], AIResponse]:
        return router.generate_json(
            call_prompt,
            openrouter_max_tokens=max_tok,
            prefer_openrouter=prefer_or,
            use_openrouter=True,
            fast=False,
            gemini_budget_s=call_budget,
            task_profile="batch_volume",
            validator=_validate_notion_section,
            keys=keys,
            extra_keys=extra_keys,
            timeout_s=call_timeout,
            max_output_tokens=16384,
            system_instruction=_NOTION_PDF_SECTION_SYSTEM,
        )

    def _build_section_result(parsed_obj: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str], str, int]:
        raw_blocos = [
            b
            for b in (parsed_obj.get("blocos") or [])
            if isinstance(b, dict) and str(b.get("tipo", "")).lower() not in ("toc", "table_of_contents")
        ]
        raw_corr = parsed_obj.get("correcoes_tecnicas")
        correcoes = [str(c).strip() for c in raw_corr if str(c).strip()] if isinstance(raw_corr, list) else []
        inline_erratas: list[str] = []
        clean_blocos = _extract_inline_antes_balanced_list(raw_blocos, inline_erratas)
        sanitized = clean_car3_blocks(_sanitize_doc_spec(clean_blocos))
        if expected_refs:
            present_refs = set(find_image_anchors(build_notion_blocks(sanitized)))
            for ref in expected_refs:
                if ref not in present_refs:
                    sanitized.append({"tipo": "image_anchor", "ref": ref})
        all_corr = dedupe_correcoes_tecnicas(correcoes + inline_erratas)
        raw_sec_title = normalize_clinical_unicode(
            strip_inline_latex(str(parsed_obj.get("titulo_secao") or section_title).strip())
        )
        sec_title_clean = _clean_heading_text(raw_sec_title) or _clean_heading_text(section_title) or section_title.strip()
        rendered_chars = _doc_text_length(sanitized)
        return sanitized, all_corr, sec_title_clean, rendered_chars

    parsed, resp = _call_section(
        prompt,
        prefer_or=use_openrouter_first,
        max_tok=or_max_tokens,
        call_timeout=eff_timeout,
        call_budget=eff_budget,
    )
    sanitized_blocos, all_corr, sec_title_out, rendered_chars = _build_section_result(parsed)
    all_resps: list[Any] = [resp]
    _sec_t0 = time.monotonic()

    # Trava 1: retry automático se saída foi truncada (finish_reason == "length" / MAX_TOKENS ou JSON reparado no corte)
    if _is_response_truncated(resp):
        logger.warning(
            "Seção '%s' truncada (finish_reason=%r); executando 1 retry com max_tokens=8192.",
            section_title,
            getattr(resp, "finish_reason", ""),
        )
        try:
            trunc_prompt = (
                "A resposta anterior foi truncada no final. Reescreva 100% desta seção do início ao fim no padrão estruturado sem cortar alternativas, gabaritos ou tabelas finais.\n\n"
                + prompt
            )
            parsed_t, resp_t = _call_section(
                trunc_prompt,
                prefer_or=True,
                max_tok=8192,
                call_timeout=timeout_s,
                call_budget=None,
            )
            all_resps.append(resp_t)
            b_t, c_t, t_t, r_t = _build_section_result(parsed_t)
            if not _is_response_truncated(resp_t) or r_t >= rendered_chars:
                sanitized_blocos, all_corr, sec_title_out, rendered_chars = b_t, c_t, t_t, r_t
                resp = resp_t
        except Exception as exc:
            logger.warning("Retry de truncamento na seção '%s' falhou (%s); mantendo saída recuperada.", section_title, exc)

    # Trava 2: integridade de cobertura determinística (rejeita amputação < 35% ou < 2 blocos substantivos ou heading solto)
    substantive_count = _count_substantive_blocks(sanitized_blocos)
    needs_coverage_retry = len(section_text) >= 300 and (
        rendered_chars < int(len(section_text) * 0.35)
        or substantive_count < 2
        or _has_only_loose_heading(sanitized_blocos)
    )
    if needs_coverage_retry:
        logger.warning(
            "Seção '%s' falhou na trava de cobertura (src=%d, rendered=%d, blocos=%d); executando 1 retry via OpenRouter.",
            section_title,
            len(section_text),
            rendered_chars,
            substantive_count,
        )
        coverage_prompt = (
            "A resposta anterior omitiu conteúdo da fonte. Reescreva 100% dos tópicos e fatos desta seção no formato estruturado sem resumir nem omitir itens.\n\n"
            + prompt
        )
        try:
            parsed_c, resp_c = _call_section(
                coverage_prompt,
                prefer_or=True,
                max_tok=8192,
                call_timeout=timeout_s,
                call_budget=None,
            )
            all_resps.append(resp_c)
            b_c, c_c, t_c, r_c = _build_section_result(parsed_c)
            if b_c and (r_c >= rendered_chars or _has_only_loose_heading(sanitized_blocos)):
                sanitized_blocos, all_corr, sec_title_out, rendered_chars = b_c, c_c, t_c, r_c
                resp = resp_c
        except Exception as exc:
            logger.warning("Retry de cobertura na seção '%s' falhou (%s); mantendo melhor saída disponível.", section_title, exc)

    dados = _restore_media_in_obj({
        "section_title": sec_title_out,
        "blocos": sanitized_blocos,
        "correcoes_tecnicas": _sanitize_doc_spec(all_corr),
    }, media_map)
    if sanitized_blocos:
        _ai_cache_set(sec_cache_key, dados)
    final_resp = resp
    if len(all_resps) > 1 and all(isinstance(r, AIResponse) for r in all_resps):
        final_resp = _merge_parallel_ai_responses(all_resps, time.monotonic() - _sec_t0)
    return _envelope(dados, resp=final_resp)


def _extract_inline_antes_balanced_list(blocos: list[dict[str, Any]], erratas: list[str]) -> list[dict[str, Any]]:
    return _extract_inline_erratas(blocos, erratas)


def consolidate_notion_sections(
    tema: str,
    *,
    sections: list[dict[str, Any]],
    instrucao_usuario: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 95.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    valid_sections = [s for s in (sections or []) if isinstance(s, dict) and (s.get("blocos") or [])]
    if not valid_sections:
        return _envelope({"doc": None}, avisos=["Nenhuma seção gerada para consolidar."])

    merged_blocks: list[dict[str, Any]] = []
    all_correcoes: list[str] = []
    digests: list[str] = []
    section_titles: list[str] = []

    for idx_s, sec in enumerate(valid_sections):
        sec_title = str(sec.get("section_title") or sec.get("title") or f"Seção {idx_s + 1}").strip()
        section_titles.append(sec_title)
        sec_blocos = [
            b
            for b in (sec.get("blocos") or [])
            if isinstance(b, dict) and str(b.get("tipo", "")).lower() not in ("toc", "table_of_contents")
        ]
        for c in sec.get("correcoes_tecnicas") or []:
            if str(c).strip():
                all_correcoes.append(str(c).strip())
        digests.append(_section_digest(sec_title, sec_blocos))

        if idx_s > 0 and merged_blocks and str(merged_blocks[-1].get("tipo", "")).lower() != "divider":
            merged_blocks.append({"tipo": "divider"})

        recent_sigs = {
            _block_signature(b)
            for b in merged_blocks[-4:]
            if isinstance(b, dict) and str(b.get("tipo", "")).lower() not in ("divider", "h1", "heading_1", "image_anchor", "image")
        }
        for b in sec_blocos:
            bt = str(b.get("tipo", "")).lower()
            if idx_s > 0 and bt not in ("divider", "h1", "heading_1", "h2", "heading_2", "image_anchor", "image"):
                sig = _block_signature(b)
                if sig and len(sig) > 25 and sig in recent_sigs:
                    continue
            merged_blocks.append(b)

    deduped_prompt_corr = dedupe_correcoes_tecnicas(all_correcoes)
    prompt = (
        f"Tema do resumo: {tema.strip() or section_titles[0]}\n"
        + (f"Foco solicitado: {instrucao_usuario.strip()}\n" if instrucao_usuario.strip() else "")
        + f"\nSeções geradas ({len(valid_sections)}, da 1ª à última):\n"
        + "\n".join(digests)
        + (
            "\n\nCorreções técnicas levantadas nas seções:\n" + "\n".join(f"- {c}" for c in deduped_prompt_corr)
            if deduped_prompt_corr
            else ""
        )
    )
    parsed, resp = router.generate_json(
        prompt,
        openrouter_max_tokens=8192,
        prefer_openrouter=False,
        task_profile="batch_volume",
        validator=_validate_notion_consolidation,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=8192,
        system_instruction=_NOTION_PDF_CONSOLIDATE_SYSTEM,
    )

    final_title = str(parsed.get("titulo") or tema).strip() or "Resumo Médico"
    sr = parsed.get("sintese_rapida")
    if not isinstance(sr, dict):
        sr = {
            "tipo": "callout",
            "cor": "blue_background",
            "icone": "⚡",
            "titulo": "Síntese Rápida — Pontos-Chave",
            "itens": section_titles[:5],
        }
    else:
        sr = {
            "tipo": "callout",
            "cor": sr.get("cor") or "blue_background",
            "icone": sr.get("icone") or "⚡",
            "titulo": sr.get("titulo") or "Síntese Rápida — Pontos-Chave",
            "itens": sr.get("itens") or section_titles[:5],
            **({"texto": sr["texto"]} if sr.get("texto") else {}),
        }

    cons_corr = parsed.get("correcoes_tecnicas")
    if isinstance(cons_corr, list):
        all_correcoes.extend(str(c).strip() for c in cons_corr if str(c).strip())

    inline_erratas: list[str] = []
    clean_merged = _extract_inline_erratas(merged_blocks, inline_erratas)
    all_correcoes.extend(inline_erratas)

    final_blocos = [{"tipo": "toc"}, sr, *clean_merged]
    final_blocos = _append_errata_callout(final_blocos, all_correcoes)
    doc = sanitize_car3_doc({"titulo": final_title, "blocos": final_blocos})

    return _envelope(
        {
            "doc": doc,
            "api_blocks": build_notion_blocks(doc["blocos"]),
            "audit": count_audit_markers(doc["blocos"]),
            "sections_count": len(valid_sections),
            "section_titles": section_titles,
        },
        resp=resp,
    )


def aggregate_batch_telemetry(
    metas: list[dict[str, Any]],
    *,
    wall_total_s: float | None = None,
) -> dict[str, Any]:
    """Agrega telemetria de múltiplas chamadas (provedor/modelo/contagem, cache e custo)."""
    counts: dict[tuple[str, str], int] = {}
    sum_elapsed = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cached_tokens = 0
    total_cost_usd = 0.0
    for m in metas or []:
        if not isinstance(m, dict):
            continue
        raw_prov = str(m.get("provider") or "").strip().lower()
        raw_model = str(m.get("model_used") or m.get("model") or "").strip()
        if not raw_prov or not raw_model:
            continue
        prov_label = "OpenRouter" if raw_prov == "openrouter" else "Gemini" if raw_prov == "gemini" else raw_prov.title()
        short_model = raw_model.split("/")[-1]
        key = (prov_label, short_model)
        counts[key] = counts.get(key, 0) + 1
        try:
            sum_elapsed += float(m.get("elapsed_s") or 0.0)
        except (TypeError, ValueError):
            pass
        try:
            total_prompt_tokens += int(m.get("prompt_tokens") or 0)
            total_completion_tokens += int(m.get("completion_tokens") or 0)
            total_cached_tokens += int(m.get("cached_tokens") or 0)
            if raw_prov != "gemini":
                total_cost_usd += float(m.get("cost_usd") or 0.0)
        except (TypeError, ValueError):
            pass

    total_s = float(wall_total_s) if wall_total_s is not None else sum_elapsed
    cache_hit_pct = round(100 * total_cached_tokens / max(1, total_prompt_tokens)) if total_prompt_tokens > 0 else 0
    estimated_cost_usd = round(total_cost_usd, 6)

    parts = [f"{cnt}x {prov} ({mod})" for (prov, mod), cnt in counts.items()]
    total_str = f"Total: {total_s:.1f}s".replace(".", ",")
    summary_parts = [total_str, *parts]
    if cache_hit_pct > 0:
        summary_parts.append(f"Cache: {cache_hit_pct}%")
    if estimated_cost_usd > 0:
        summary_parts.append(f"~US$ {estimated_cost_usd:.3f}".replace(".", ","))
    summary = " · ".join(summary_parts) if parts else total_str
    return {
        "total_s": round(total_s, 2),
        "breakdown": [
            {"provider": prov, "model": mod, "count": cnt}
            for (prov, mod), cnt in counts.items()
        ],
        "prompt_tokens": total_prompt_tokens,
        "completion_tokens": total_completion_tokens,
        "cached_tokens": total_cached_tokens,
        "cache_hit_pct": cache_hit_pct,
        "estimated_cost_usd": estimated_cost_usd,
        "summary": summary,
    }


def generate_notion_from_material(
    tema: str,
    *,
    material_trecho: str = "",
    instrucao_usuario: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 95.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(tema or "").strip():
        return _envelope({"doc": None}, avisos=["Informe o tema do resumo."])

    raw_material = material_trecho.strip()
    if len(raw_material) > 6000:
        chunks = chunk_text_by_headings(raw_material, max_chars=5500)
        if len(chunks) > 1:
            sec_results: list[dict[str, Any]] = []
            sec_envs: list[dict[str, Any]] = []
            for ch in chunks:
                sec_env = generate_notion_section(
                    tema,
                    section_title=ch["title"],
                    section_text=ch["text"],
                    section_index=ch["index"],
                    total_sections=len(chunks),
                    instrucao_usuario=instrucao_usuario,
                    keys=keys,
                    extra_keys=extra_keys,
                    timeout_s=timeout_s,
                    router=router,
                )
                sec_results.append(sec_env["dados"])
                sec_envs.append(sec_env)
            consolidated_env = consolidate_notion_sections(
                tema,
                sections=sec_results,
                instrucao_usuario=instrucao_usuario,
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=timeout_s,
                router=router,
            )
            if isinstance(consolidated_env, dict):
                _merge_envelope_usage(consolidated_env, sec_envs)
            return consolidated_env

    prompt = (
        f"Crie um resumo didático completo no padrão estruturado para Residência Médica sobre: {tema.strip()}.\n"
        + (f"Foco solicitado: {instrucao_usuario.strip()}\n" if instrucao_usuario.strip() else "")
        + (
            f"\nBaseie-se integralmente neste material (sem omitir detalhes do início ao fim):\n{raw_material}"
            if raw_material
            else "\nUse as diretrizes médicas atuais cobradas nas provas de Residência no Brasil."
        )
    )
    parsed, resp = router.generate_json(
        prompt,
        openrouter_max_tokens=8192,
        prefer_openrouter=False,
        task_profile="batch_volume",
        validator=validate_notion_doc,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=16384,
        system_instruction=_NOTION_PDF_MATERIAL_SYSTEM,
    )
    if not parsed.get("titulo"):
        parsed["titulo"] = tema.strip()
    raw_corr = parsed.pop("correcoes_tecnicas", None)
    correcoes = [str(c).strip() for c in raw_corr if str(c).strip()] if isinstance(raw_corr, list) else []
    inline_erratas: list[str] = []
    clean_blocos = _extract_inline_erratas(parsed.get("blocos") or [], inline_erratas)
    final_blocos = _append_errata_callout(clean_blocos, correcoes + inline_erratas)
    doc = sanitize_car3_doc({"titulo": parsed["titulo"], "blocos": final_blocos})
    return _envelope({"doc": doc, "api_blocks": build_notion_blocks(doc["blocos"])}, resp=resp)


_STRUCTURAL_SPEC_KEYS = {"tipo", "cor", "icone", "ref", "url", "file_upload_id", "idx"}

_NOTION_POLISH_SYSTEM = """Você é o Diretor Editorial e Revisor Clínico (2ª camada) de resumos médicos de Residência no Notion.
Sua referência estética e estrutural é o padrão premium estruturado (escaneável, didático, fidelidade máxima; NUNCA inclua "CAR 3" no título ou no corpo do resumo gerado).

Você recebe o JSON completo de um resumo já montado e deve devolvê-lo POLIDO, CONFERIDO e VISUALMENTE EQUILIBRADO.

CHECKLIST ESTÉTICO E ESTRUTURAL (PADRÃO ESTRUTURADO — FIDELIDADE MÁXIMA / ZERO PERDA):
1. ABERTURA OBRIGATÓRIA E HIERARQUIA LIMPA:
   - Comece sempre com {"tipo": "toc"} seguido de um Callout de **Síntese Rápida** ("cor": "blue_background", "icone": "⚡", "titulo": "Síntese Rápida — Pontos-Chave", "itens": [3 a 6 bullets cobrindo do início ao fim; CADA bullet deve ter no máximo 2 linhas, começando com **Tema em negrito:** + frase telegráfica com **negrito** nos termos-chave (valores de corte, 1ª escolha, pegadinhas); proibido parágrafos de 5+ linhas]).
   - Use 'h1' (com ícone clínico sóbrio) apenas para GRANDES BLOCOS temáticos, separados por {"tipo": "divider"} (`---`).
   - 'h2' para SUBSEÇÕES claras; 'h3' para SUBTÓPICOS pontuais.
   - Use **negrito** em termos-âncora/diagnósticos e código inline (`...`) em valores de corte, escores e doses (ex.: `≥ 140/90 mmHg`, `CHA₂DS₂-VASc`, `1 mg/kg`, `TSH ≥ 10 mUI/L`).
2. RITMO VISUAL, ANTI-TEXTÃO E CALLOUTS ENXUTOS:
   - REGRA ANTI-TEXTÃO: qualquer explicação com mais de 3 linhas corridas DEVE ser quebrada em subtópicos (`- **Conceito:** ...`), tabela comparativa ou sequência (`A → B → C`), sempre com **negrito** estratégico.
   - Converta classificações, diferenciais, estágios, escores e classes farmacológicas em {"tipo": "table", "colunas": [...], "linhas": [...]} (sem "•" literal dentro das células; use "\\n").
   - Converta comparações binárias em {"tipo": "columns", "colunas": [{"titulo": "...", "cor": "...", "itens": [...]}, {"titulo": "...", "cor": "...", "itens": [...]}]}.
   - Converta algoritmos/condutas sequenciais em {"tipo": "fluxograma", "titulo": "...", "etapas": ["Passo 1", "Passo 2", "Conduta"]} na ordem exata (nunca use `←` entre etapas).
   - Use {"tipo": "toggle", "texto": "...", "filhos": [...], "itens": [...]} para fisiopatologia aprofundada, notas complementares e mnemônicos.
   - Callouts enxutos e sem redundância:
     * Título curto e impactante (3 a 6 palavras) + corpo ultra-sucinto (máx. 2–3 linhas ou 2–3 bullets curtos com **negrito**).
     * PROIBIDO callout amarelo repetindo uma frase/conduta já dita no bloco imediatamente acima.
     * PROIBIDO criar bloco `revisar` ou callout explicando corte/cabeçalho órfão de seção.
     * "blue_background" (📌/⚡): Conceito-Chave / Critérios / Síntese
     * "yellow_background" (⚠️/💡): Pegadinha de Prova / Atenção / Exceção de Subgrupo
     * "red_background" (🚨/🚫): Sinal de Alarme / Conduta Imediata / Contraindicação
     * "green_background" (✅): Tratamento de Escolha / Macete
3. REGRAS DE PRESERVAÇÃO (PROIBIDO OMITIR CONTEÚDO DE PROVA):
   - PROIBIDO apagar ou resumir mecanismos fisiopatológicos, valores de corte, critérios diagnósticos, exceções de subgrupos, variantes histológicas, exames de localização/seguimento, condutas agudas/crônicas ou o final do documento.
   - Se existirem blocos 'image_anchor' (ex.: IMG_1, IMG_NEW_1), MANTENHA TODOS obrigatoriamente na posição adequada.
   - Use texto limpo com Unicode (`≥`, `≤`, `→`, `↓`, `↑`, `±`, `Na⁺/I⁻`, `¹³¹I`, `500/mm³`, `TSH ≥ 10 mUI/L`, `β`) — JAMAIS escreva LaTeX `$...$`.
4. AUDITORIA CLÍNICA LIMPA:
   - Corrija acentos, concordância, digitação e erros factuais diretamente no texto de forma limpa, SEM escrever `(antes: "...")` inline no meio das frases.
   - Se o resumo já trouxer o callout `Correções técnicas aplicadas à fonte` ao final, mantenha-o SEM duplicar nem parafrasear itens já listados.

Responda EXCLUSIVAMENTE com JSON válido:
{"titulo": "Título do Resumo", "blocos": [...], "melhorias_aplicadas": ["Descrição curta da melhoria 1", "Descrição curta da melhoria 2"]}"""


def _coerce_flow_etapas(blk: dict[str, Any]) -> list[str]:
    raw = blk.get("etapas") if isinstance(blk.get("etapas"), list) else (
        blk.get("passos") if isinstance(blk.get("passos"), list) else blk.get("itens")
    )
    items: list[str] = []
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict):
                val = str(entry.get("texto") or entry.get("titulo") or entry.get("label") or "").strip()
            else:
                val = str(entry or "").strip()
            val = normalize_clinical_unicode(strip_inline_latex(val)).strip("→←↓ \t\r\n")
            val = re.sub(r"\s*(?:←|<-)\s*", " → ", val)
            if val:
                items.append(val)
    elif isinstance(blk.get("texto"), str) and blk["texto"].strip():
        cleaned_txt = normalize_clinical_unicode(strip_inline_latex(blk["texto"]))
        for piece in split_flow_steps(cleaned_txt):
            p = re.sub(r"\s*(?:←|<-)\s*", " → ", piece).strip("→←↓ \t\r\n")
            if p:
                items.append(p)
    return items


def _sanitize_doc_spec(node: Any) -> Any:
    """Remove LaTeX inline simples e normaliza símbolos clínicos Unicode no spec JSON sem quebrar parênteses."""
    if isinstance(node, str):
        return normalize_clinical_unicode(strip_inline_latex(node))
    if isinstance(node, list):
        return [_sanitize_doc_spec(item) for item in node]
    if isinstance(node, dict):
        sanitized = {
            k: (v if k in _STRUCTURAL_SPEC_KEYS else _sanitize_doc_spec(v))
            for k, v in node.items()
        }
        if isinstance(sanitized.get("blocos"), list):
            sanitized["blocos"] = _sanitize_car3_blocks(sanitized["blocos"])
        if str(sanitized.get("tipo", "")).strip().lower() in ("fluxograma", "flow"):
            etapas = _coerce_flow_etapas(sanitized)
            if etapas:
                sanitized["etapas"] = etapas
                sanitized.pop("passos", None)
        return sanitized
    return node


def sanitize_car3_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Sanitizador público de saída CAR 3 (LaTeX -> Unicode limpo, fluxogramas ordenados, anti-poluição visual)."""
    cleaned = _sanitize_doc_spec(doc)
    if isinstance(cleaned, dict):
        if cleaned.get("titulo"):
            t_clean = _clean_heading_text(str(cleaned["titulo"]))
            if t_clean:
                cleaned["titulo"] = t_clean
        if isinstance(cleaned.get("blocos"), list):
            cleaned["blocos"] = clean_car3_blocks(cleaned["blocos"])
    return cleaned


def _doc_text_length(node: Any) -> int:
    if isinstance(node, str):
        return len(node.strip())
    if isinstance(node, list):
        return sum(_doc_text_length(item) for item in node)
    if isinstance(node, dict):
        return sum(_doc_text_length(v) for k, v in node.items() if k not in _STRUCTURAL_SPEC_KEYS)
    return 0


def polish_and_audit_notion_doc(
    doc: dict[str, Any],
    *,
    foco_estetico: str = "",
    media_items: list[dict[str, str]] | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 45.0,
    prefer_openrouter: bool = False,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """2ª camada enxuta: gera apenas síntese rápida e deduplica correções técnicas sem reescrever os blocos CAR 3."""
    if not isinstance(doc, dict) or not (doc.get("blocos") or []):
        return _envelope({"doc": doc, "melhorias_aplicadas": []}, avisos=["Resumo vazio: nada para conferir ou polir."])

    orig_blocos = [b for b in (doc.get("blocos") or []) if isinstance(b, dict)]
    orig_len = _doc_text_length(orig_blocos)
    orig_count = len(orig_blocos)

    existing_erratas: list[str] = []
    content_blocos: list[dict[str, Any]] = []
    compact_lines: list[str] = []
    for b in orig_blocos:
        tipo = str(b.get("tipo", "")).lower()
        title_norm = normalize_for_search(str(b.get("titulo", "")))
        if tipo == "callout" and "correcoes tecnicas" in title_norm:
            if str(b.get("texto") or "").strip():
                existing_erratas.append(str(b.get("texto")).strip())
            for it in b.get("itens") or []:
                txt = str(it.get("texto") if isinstance(it, dict) else it).strip()
                if txt:
                    existing_erratas.append(txt)
            continue
        if tipo == "callout" and "sintese rapida" in title_norm:
            continue
        content_blocos.append(b)
        if tipo in ("h1", "h2", "h3", "heading_1", "heading_2", "heading_3"):
            t = str(b.get("texto") or "").strip()
            if t:
                compact_lines.append(f"## {t}")
        elif tipo in ("bullet", "number", "numbered", "numbered_list_item", "bulleted_list_item", "lista", "callout", "paragraph", "paragrafo"):
            t = str(b.get("texto") or "").strip()
            btit = str(b.get("titulo") or "").strip()
            if btit and tipo == "callout":
                compact_lines.append(f"[{btit}] {t[:140]}".strip())
            elif t:
                compact_lines.append(f"- {t[:160]}")
            for it in (b.get("itens") or [])[:4]:
                it_txt = str(it.get("texto") if isinstance(it, dict) else it).strip()
                if it_txt:
                    compact_lines.append(f"  * {it_txt[:140]}")
        elif tipo in ("fluxograma", "flow"):
            etapas = b.get("etapas") if isinstance(b.get("etapas"), list) else []
            if etapas:
                compact_lines.append(f"- Fluxo {b.get('titulo') or ''}: {' → '.join(str(e) for e in etapas[:6])}"[:180])
        elif tipo in ("table", "tabela"):
            cols = b.get("colunas") if isinstance(b.get("colunas"), list) else []
            if cols:
                compact_lines.append(f"- Tabela ({' | '.join(str(c) for c in cols[:5])})")

    inline_erratas: list[str] = []
    content_blocos = _extract_inline_erratas(content_blocos, inline_erratas)
    all_existing_erratas = dedupe_correcoes_tecnicas(existing_erratas + inline_erratas)

    compact_summary, media_map_summary = strip_heavy_media_for_ai("\n".join(compact_lines[:80]))
    erratas_text, media_map_err = strip_heavy_media_for_ai("\n".join(f"- {e}" for e in all_existing_erratas[:30]))
    media_map = {**media_map_summary, **media_map_err}
    prompt = (
        f"Título atual: {str(doc.get('titulo') or 'Resumo Médico').strip()}\n"
        + (f"Foco do aluno: {foco_estetico.strip()}\n" if foco_estetico.strip() else "")
        + "\nRetorne APENAS um JSON mínimo com:\n"
        + '- "titulo_final": string (opcional, apenas se precisar normalizar o título)\n'
        + '- "sintese_rapida": lista de 5 a 6 bullets telegráficos (máx. 2 linhas cada, iniciando com **Tema em negrito** + **palavras-chave em negrito**). '
        + "PROIBIDO misturar entidades de tópicos distintos no mesmo bullet (ex.: não colocar Malformação de Chiari no bullet de Thunderclap/HSA), "
        + "PROIBIDO contradizer o corpo do resumo (ex.: não trocar pródromo por pósdromo) e exija ortografia estrita em PT-BR.\n"
        + '- "correcoes_tecnicas": lista deduplicada e enxuta preservando todas as correções técnicas válidas abaixo (sem descartar correções clínicas nem repetir itens com redações parecidas)\n\n'
        + f"Resumo compacto do conteúdo:\n{compact_summary}\n"
        + (f"\nCorreções técnicas brutas:\n{erratas_text}\n" if erratas_text else "")
    )

    parsed, resp = router.generate_json(
        prompt,
        fast=False,
        gemini_budget_s=20.0,
        openrouter_max_tokens=1200,
        prefer_openrouter=prefer_openrouter,
        task_profile="batch_volume",
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=1200,
        system_instruction=(
            "Você é um auditor médico conciso em PT-BR. Retorne APENAS JSON válido com "
            "titulo_final, sintese_rapida (5-6 bullets fiéis ao texto, sem misturar tópicos distintos e sem contradizer fases/critérios do corpo) "
            "e correcoes_tecnicas (lista deduplicada preservando correções clínicas reais). "
            "Não reescreva nem devolva os blocos das seções."
        ),
    )

    titulo_final = str(parsed.get("titulo_final") or doc.get("titulo") or "Resumo Médico").strip() or "Resumo Médico"
    raw_sintese = parsed.get("sintese_rapida") or []
    sintese_itens = [str(s).strip() for s in raw_sintese if str(s).strip()][:6] if isinstance(raw_sintese, list) else []
    raw_corr = parsed.get("correcoes_tecnicas")
    parsed_corr = [str(c).strip() for c in raw_corr if str(c).strip()] if isinstance(raw_corr, list) else []
    corr_list = dedupe_correcoes_tecnicas(parsed_corr if parsed_corr else all_existing_erratas)

    final_blocos: list[dict[str, Any]] = []
    has_toc = any(str(b.get("tipo", "")).lower() in ("toc", "table_of_contents") for b in content_blocos)
    if not has_toc:
        final_blocos.append({"tipo": "toc"})

    inserted_sintese = False
    for b in content_blocos:
        final_blocos.append(b)
        if not inserted_sintese and str(b.get("tipo", "")).lower() in ("toc", "table_of_contents") and sintese_itens:
            final_blocos.append(
                {
                    "tipo": "callout",
                    "titulo": "Síntese Rápida",
                    "icone": "⚡",
                    "cor": "blue_background",
                    "itens": [{"texto": s} for s in sintese_itens],
                }
            )
            inserted_sintese = True

    if not inserted_sintese and sintese_itens:
        insert_idx = 1 if final_blocos and str(final_blocos[0].get("tipo", "")).lower() in ("toc", "table_of_contents") else 0
        final_blocos.insert(
            insert_idx,
            {
                "tipo": "callout",
                "titulo": "Síntese Rápida",
                "icone": "⚡",
                "cor": "blue_background",
                "itens": [{"texto": s} for s in sintese_itens],
            },
        )

    final_blocos = _append_errata_callout(final_blocos, corr_list)
    polished_doc = sanitize_car3_doc({"titulo": titulo_final, "blocos": final_blocos})
    api_blocks = build_notion_blocks(polished_doc["blocos"])
    audit = count_audit_markers(polished_doc["blocos"])
    new_len = _doc_text_length(polished_doc["blocos"])

    return _envelope(
        {
            "doc": polished_doc,
            "api_blocks": api_blocks,
            "audit": audit,
            "melhorias_aplicadas": ["Síntese rápida adicionada", "Correções técnicas deduplicadas"],
            "stats": {
                "blocos_antes": orig_count,
                "blocos_depois": len(polished_doc["blocos"]),
                "chars_antes": orig_len,
                "chars_depois": new_len,
            },
        },
        avisos=[],
        resp=resp,
    )
