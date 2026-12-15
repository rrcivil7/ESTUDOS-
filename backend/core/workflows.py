"""Orquestradores fail-closed (Python puro): envelope único {dados, avisos, perguntas_pendentes}."""
from __future__ import annotations

import copy
import json
import logging
import mimetypes
from typing import Any

from backend.core.ai_router import (
    AIRouter,
    AIResponse,
    router as default_router,
)

logger = logging.getLogger("estudos.workflows")
from backend.core.anki_tools import sanitize_tags
from backend.core.anki_v4_compiler import (
    compile_v4_batch,
    compile_v4_card,
    extract_img_tags,
    strip_inline_latex,
    validate_v4_payload,
)
from backend.core.notion_tools import (
    build_notion_blocks,
    count_audit_markers,
    find_image_anchors,
    summarize_unsupported_blocks,
    validate_notion_doc,
)
from backend.core.text_tools import html_to_text, normalize_clinical_unicode, normalize_for_search

_NO_INFO_TOKENS = {"nao tenho", "nao sei", "continuar", "pular", "seguir assim", "ignorar"}

_V4_SYSTEM = """Você é um preceptor médico especialista em provas de Residência Médica no Brasil.
Responda EXCLUSIVAMENTE com JSON válido no contrato solicitado, sem texto fora do JSON.

Qualidade pedagógica obrigatória (NUNCA gere card raso de apenas 1 caixinha):
1) Frente limpa e contextualizada:
   - Prefira {"tipo": "badge", "badge": "CONDUTA|DIAGNÓSTICO|ESCORE|PEGADINHA|FISIOPATOLOGIA", "pergunta": "Pergunta objetiva com termo/valor-chave?", "destaque": "termo ou valor-chave"} (o valor de 'destaque' deve constar literalmente em 'pergunta').
   - Use "vinheta" para caso clínico curto com gatilhos ou "comparativa" para X vs Y direto.
2) Verso modular completo (OBRIGATÓRIO: 2 a 3 blocos complementares em 'modulos', nunca apenas 1 bloco):
   - Bloco 1 — Resposta Central Curta (sempre primeiro): {"tipo": "resposta", "titulo": "Título objetivo curto (máx. 1-2 linhas, ≤ 55 chars)", "itens": ["Critério/conduta 1", "Critério/conduta 2"]}.
     * REGRA OBRIGATÓRIA DE TÓPICOS (≥ 2 respostas): sempre que o módulo 'resposta' ou qualquer lista interna tiver 2 ou mais respostas/itens, coloque 'titulo' curto e liste OBRIGATORIAMENTE cada resposta separada em 'itens': ["Item 1", "Item 2", ...]. Nunca concatene 2 ou mais respostas numa linha solta.
   - Bloco 2 — Contextualização / Ensino Completo (escolha o módulo mais didático para o tema):
     * {"tipo": "tabela", "colunas": ["Faixa/Fase", "Parâmetro", "Critério"], "linhas": [["1º tri", "CCN", "> 5-7 d"]], "destaques": [0]} (ideal para trimestres, faixas, escores, doses, classificações)
     * {"tipo": "comparacao", "esquerda": {"titulo": "CONDIÇÃO A", "itens": ["Ponto 1", "Ponto 2"], "rodape": "🎯 Chave A"}, "direita": {"titulo": "CONDIÇÃO B", "itens": ["Ponto 1", "Ponto 2"], "rodape": "🎯 Chave B"}} (ideal para diagnóstico diferencial X vs Y)
     * {"tipo": "fluxograma", "titulo": "🔬 MECANISMO", "etapas": ["Causa", "Processo", "Clínica"]} (ideal para fisiopatologia)
     * {"tipo": "conduta", "titulo": "✅ CONDUTA EM PASSOS", "passos": ["Passo imediato", "Passo seguinte"]} (ideal para emergências e algoritmos)
     * {"tipo": "chips", "itens": ["Achado 1", "Achado 2", "Achado 3"]} (ideal para tríades/achados)
   - Bloco 3 — Pegadinha de Prova / Exceção Clássica ou Dica de Ouro:
     * {"tipo": "pegadinha", "cabecalho": "🚨 PEGADINHA DE PROVA", "badge": "⚡ EXCEÇÃO CLÁSSICA", "resumo": "Erro clássico de prova ou exceção (ex.: DUM incerta, CCN 10-84 mm)", "criterios": ["Detalhe 1", "Detalhe 2"]} (opcionalmente inclua "esquerda" e "direita" se comparar ENTRA vs FORA)
     * ou {"tipo": "mnemonico", "titulo": "💎 DICA DE OURO", "texto": "Regra prática curta ou mnemônico", "itens": ["Aplicação opcional"]}
   - Rodapé discreto: "rodape": "Especialidade / Subtema"
   - Tags: "tags": ["Especialidade::Subtema"]

Regras rígidas de tipografia e HTML:
- Use operadores matemáticos Unicode ≥ e ≤ (JAMAIS >= ou <=). Para < e > estritos, deixe espaço (ex.: > 5-7 d, < 2500 g).
- Zero -> em listas; use → apenas dentro de 'etapas' do fluxograma causal.
- Zero parágrafos longos (máx. 2 linhas por item), zero Markdown (não use **, *, # ou __), zero <img>, zero citações [1], zero ';' ou '|' no texto.
- Contrato JSON: {"cards": [{"frente": {...}, "modulos": [...], "rodape": "Especialidade / Subtema", "tags": ["Area::Subtema"]}]}"""

_NOTION_BLOCKS_GUIDE = """Tipos de blocos aceitos:
- {"tipo": "toc"} (sumário automático; apenas no início do documento completo)
- {"tipo": "divider"} (separador --- obrigatório entre grandes blocos H1)
- {"tipo": "h1"|"h2"|"h3", "texto": "..."} (use ícones clínicos sóbrios nos títulos principais, ex.: "🫀 ...", "🩺 ...", "💊 ...")
- {"tipo": "paragraph", "texto": "..."}
- {"tipo": "bullet"|"number", "itens": ["...", {"texto": "Item pai", "subitens": ["Subitem 1", "Subitem 2"]}]}
- {"tipo": "columns", "colunas": [{"titulo": "COLUNA A", "cor": "blue", "itens": ["..."]}, {"titulo": "COLUNA B", "cor": "purple", "itens": ["..."]}]}
- {"tipo": "table", "colunas": ["Coluna 1", "Coluna 2"], "linhas": [["Dado 1", "Dado 2"]]}
- {"tipo": "callout", "titulo": "Título", "cor": "blue_background|yellow_background|red_background|green_background", "icone": "📌|⚠️|🚨|✅", "texto": "Resumo opcional", "itens": [{"texto": "Item", "subitens": ["Detalhe"]}]}
- {"tipo": "toggle", "texto": "Fisiopatologia aprofundada / Mnemônico", "filhos": [...], "itens": [...]}
- {"tipo": "fluxograma", "titulo": "Fluxograma de Conduta", "etapas": ["Passo 1", "Passo 2", "Conduta"]}
- {"tipo": "revisar", "texto": "Explicação de trecho solto sem contexto"}
- {"tipo": "image_anchor", "ref": "IMG_1"}

Padrão visual e didático "CAR 3" (escaneável, zero paredão de texto):
- Abertura obrigatória do documento completo: logo após {"tipo": "toc"}, insira um Callout de **Síntese Rápida** ("cor": "blue_background", "icone": "⚡", "titulo": "Síntese Rápida — 3 Pontos-Chave", "itens": [3 pontos essenciais curtos]).
- Hierarquia limpa H1 → H2 → H3 com separadores {"tipo": "divider"} entre grandes blocos H1.
- Bullets curtos e escaneáveis (máx. 2–3 linhas por bullet). Quebre explicações longas em subitens ou tabelas.
- Micro-formatação obrigatória: use **negrito** em termos-âncora e diagnósticos; use código inline (`...`) em valores de corte, escores e doses (ex.: `≥ 140/90 mmHg`, `CHA₂DS₂-VASc`, `1 mg/kg`, `troponina > p99`).
- Callouts coloridos semânticos (use cores de acordo com a função clínica):
  * "blue_background" (📌 / ⚡): Conceito-Chave, Critérios Diagnósticos ou Síntese Rápida;
  * "yellow_background" (⚠️ / 💡): Pegadinha de Prova / Atenção;
  * "red_background" (🚨 / 🚫): Sinal de Alarme, Conduta Imediata ou Contraindicação;
  * "green_background" (✅): Tratamento de Escolha / Macete Terapêutico.
- Use 'table' nativa para diagnósticos diferenciais, classificações, estágios e classes farmacológicas (NUNCA escreva "•" literal dentro de células; separe com "\\n").
- Use 'toggle' para fisiopatologia aprofundada, notas complementares e mnemônicos, mantendo o corpo principal limpo.
- Use 'fluxograma' (etapas lineares: Passo 1 → Passo 2 → Conduta) e 'columns' (2 colunas) quando ajudar na comparação.
- Use ≥, ≤, → e ± em texto puro (sem LaTeX $...$).
- Auditoria clínica não-destrutiva:
  - Corrija acentos, concordância e digitação simples SILENCIOSAMENTE (NÃO escreva `antes:` para coisas como "tem" → "têm").
  - Reserve `termo correto (antes: "original")` EXCLUSIVAMENTE para erros clínicos, anatômicos, farmacológicos, numéricos ou de epônimo.
  - Para nuances ou divergências de diretriz, anote inline: `(conferir: explicação curta)`.
  - Para trecho solto sem contexto, crie `{"tipo": "revisar", "texto": "explicação"}`."""

_NOTION_SYSTEM = (
    "Você é um editor médico especialista em resumos de alta retenção no padrão 'CAR 3' para Residência Médica no Notion.\n"
    'Responda EXCLUSIVAMENTE com JSON válido: {"titulo": "Título", "blocos": [...]}.\n'
    'Comece OBRIGATORIAMENTE com {"tipo": "toc"} seguido de um callout "Síntese Rápida — 3 Pontos-Chave" (blue_background, 3 itens).\n'
    + _NOTION_BLOCKS_GUIDE
)

_NOTION_LIVE_SYSTEM = (
    "Você é o arquiteto editorial de um resumo médico vivo no Notion (padrão visual 'CAR 3' de apostila de Residência).\n"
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


def _telemetry(resp: AIResponse | None) -> dict[str, Any]:
    if resp is None:
        return {"model": "", "key_index": 0, "ttft_s": 0.0, "total_s": 0.0, "failovers": 0}
    return {
        "model": resp.model,
        "key_index": resp.key_index,
        "ttft_s": round(resp.ttft_s, 2),
        "total_s": round(resp.total_s, 2),
        "failovers": max(0, len(resp.attempts) - 1),
    }


def _envelope(
    dados: Any,
    *,
    avisos: list[str] | None = None,
    perguntas: list[dict[str, Any]] | None = None,
    resp: AIResponse | None = None,
) -> dict[str, Any]:
    if resp is not None and len(resp.attempts) > 1:
        failed = [f"{a.model} ({a.kind or 'erro'})" for a in resp.attempts[:-1]]
        logger.info("Telemetria failover workflow: %s -> %s (key=#%s)", " -> ".join(failed), resp.model, resp.key_index)
    clean_avisos = list(dict.fromkeys(a for a in (avisos or []) if a))
    q_list = list(perguntas or [])
    return {
        "dados": dados,
        "avisos": clean_avisos,
        "perguntas_pendentes": q_list,
        "aguardando_respostas": bool(q_list),
        "telemetria": _telemetry(resp),
    }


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
    novos = payload.get("blocos_novos")
    if not isinstance(novos, list) or not novos:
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


def generate_v4_cards(
    source_text: str,
    *,
    qtd: int = 6,
    foco_usuario: str = "",
    default_tag: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 45.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(source_text or "").strip():
        return _envelope({"cards": []}, avisos=["Envie um tema ou texto antes de gerar flashcards."])
    prompt = (
        f"Crie aproximadamente {max(1, min(int(qtd), 20))} flashcards V4 de alto rendimento "
        "sobre o conteúdo abaixo.\n"
        + (f"Foco/orientação específica do aluno: {foco_usuario.strip()}\n" if foco_usuario.strip() else "")
        + (f"Tag padrão sugerida: {default_tag.strip()}\n" if default_tag.strip() else "")
        + f"\nConteúdo-base:\n{source_text.strip()[:24000]}"
    )
    parsed, resp = router.generate_json(
        prompt,
        validator=validate_v4_payload,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=4096,
        system_instruction=_V4_SYSTEM,
    )
    cards = compile_v4_batch(parsed, default_tag=default_tag, origem=f"Flashcard V4 ({resp.model})")
    return _envelope({"cards": cards}, avisos=_collect_card_avisos(cards), resp=resp)


def generate_v4_from_question_image(
    image_bytes: bytes,
    filename: str = "questao.png",
    *,
    gabarito_informado: str = "",
    foco_usuario: str = "",
    qtd: int = 3,
    default_tag: str = "",
    respostas_usuario: dict[str, str] | None = None,
    forcar_continuar: bool = False,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 45.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not image_bytes:
        return _envelope({"gabarito_identificado": "", "raciocinio_curto": "", "cards": []}, avisos=["Nenhuma imagem recebida."])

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
        "Se a imagem estiver borrada, cortada ou ilegível a ponto de exigir chute, marque ilegivel=true e explique em motivo_ilegivel.\n"
        + (f"Transcrição/esclarecimento do aluno: {transcricao}\n" if transcricao and not _is_no_info(transcricao) else "")
        + (f"Ponto destacado pelo aluno: {foco_usuario.strip()}\n" if foco_usuario.strip() else "")
        + f"Gere de 1 a {max(1, min(int(qtd), 8))} flashcards V4.\n"
        'JSON: {"ilegivel": false, "motivo_ilegivel": "", "divergencia_gabarito": false, '
        '"gabarito_sugerido_ia": "", "motivo_divergencia": "", "gabarito_identificado": "Letra/resposta", '
        '"raciocinio_curto": "Até 3 linhas", "cards": [...]}'
    )

    def _validator(obj: Any) -> tuple[bool, str]:
        if not isinstance(obj, dict):
            return False, "Esperado objeto JSON raiz."
        if bool(obj.get("ilegivel")):
            return True, ""
        return validate_v4_payload(obj)

    parsed, resp = router.generate_json(
        [_make_part(image_bytes, mime), prompt],
        validator=_validator,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=4096,
        system_instruction=_V4_SYSTEM,
    )
    cards = compile_v4_batch(parsed, default_tag=default_tag, origem=f"Questão V4 ({resp.model})")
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
                resp=resp,
            )
        return _envelope(dados, avisos=avisos, resp=resp)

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
            resp=resp,
        )

    return _envelope(dados, avisos=avisos, resp=resp)


def optimize_v4_card(
    card: dict[str, Any],
    *,
    objetivo: str = "equilibrar",
    instrucao_extra: str = "",
    instrucao_pontual: str = "",
    trecho_selecionado: str = "",
    respostas_usuario: dict[str, str] | None = None,
    forcar_continuar: bool = False,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 40.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    frente_raw = str(card.get("frente", ""))
    verso_raw = str(card.get("verso", ""))
    front_imgs = extract_img_tags(frente_raw)
    back_imgs = extract_img_tags(verso_raw)
    front_txt = html_to_text(frente_raw)
    has_imgs = bool(front_imgs or back_imgs)
    foco_img = str((respostas_usuario or {}).get("foco_imagem", "")).strip()
    extra_parts = [p.strip() for p in (instrucao_extra, instrucao_pontual) if p and p.strip()]
    extra = "\n".join(extra_parts) if extra_parts else (foco_img if not _is_no_info(foco_img) else "")
    trecho = str(trecho_selecionado or "").strip()

    if not front_txt and not front_imgs:
        return _envelope({"card": None}, avisos=["Card original possui frente totalmente vazia (sem texto e sem imagem)."])

    if trecho and isinstance(card.get("spec"), dict):
        return edit_v4_card_spec(
            card,
            instruction=extra,
            trecho_selecionado=trecho,
            keys=keys,
            extra_keys=extra_keys,
            timeout_s=timeout_s,
            router=router,
        )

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

    objetivos_map = {
        "compactar": (
            "Card longo/verboso: enxugue em tópicos verticais curtos (máx. 2 linhas por item), "
            "mantendo pontos de corte, condutas e estrutura completa em 2 a 3 blocos modulares."
        ),
        "detalhar": (
            "Card curto/raso: expanda para ensino completo V4 com frente contextualizada (badge + destaque), "
            "Bloco 1 (resposta central), Bloco 2 (tabela/comparação/fluxograma/conduta) e Bloco 3 (pegadinha ou dica de ouro)."
        ),
        "equilibrar": (
            "Transforme o card inteiro para o padrão Flashcard V4 completo de ensino: "
            "frente limpa com badge e destaque + verso modular obrigatório com 2 a 3 blocos complementares "
            "(Bloco 1 resposta central curta azul + Bloco 2 contextualização didática em tabela/comparação/fluxograma/conduta + Bloco 3 pegadinha de prova ou dica de ouro + rodapé)."
        ),
    }
    diretriz = objetivos_map.get(objetivo, objetivos_map["equilibrar"])
    if trecho:
        diretriz += (
            "\nMODIFICAÇÃO CIRÚRGICA POR TRECHO SELECIONADO (PRESERVAR O RESTANTE INTACTO):\n"
            f'Trecho alvo selecionado pelo aluno: "{trecho}"\n'
            + (
                f'Alteração solicitada pelo aluno para esse trecho: "{extra}"\n'
                if extra
                else "Aprimore, corrija ou aprofunde exclusivamente esse trecho.\n"
            )
            + "REGRAS CIRÚRGICAS OBRIGATÓRIAS:\n"
            "1. Altere EXCLUSIVAMENTE o conteúdo correspondente ao trecho alvo indicado acima "
            "(seja para aprofundar, simplificar, corrigir valor de corte ou trocar exemplo).\n"
            "2. PRESERVE INTACTO todo o restante do card (demais pontos da Frente e do Verso, valores, condutas e estrutura V4)."
        )
    elif extra:
        diretriz += (
            f"\nPRIORIDADE MÁXIMA — Solicitação explícita do aluno (o que incluir, remover ou ajustar):\n{extra}\n"
            "Cumpra exatamente o pedido do aluno sem quebrar a estrutura visual em blocos V4."
        )

    prompt = (
        f"Melhore e reestruture o flashcard abaixo no padrão Flashcard V4 completo.\nDiretriz: {diretriz}\n"
        + ("Observação: imagens originais serão preservadas pelo sistema; não invente tags <img>.\n" if has_imgs else "")
        + f"\nFrente atual:\n{front_txt or '(apenas imagem)'}\n"
        + f"\nVerso atual:\n{html_to_text(verso_raw)}\n"
        + f"\nTags atuais: {', '.join(sanitize_tags(card.get('tags'))) or 'nenhuma'}"
    )
    parsed, resp = router.generate_json(
        prompt,
        validator=validate_v4_payload,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=2048,
        system_instruction=_V4_SYSTEM,
    )
    first_spec = (parsed.get("cards") or [{}])[0]
    if card.get("note_id"):
        first_spec["note_id"] = card["note_id"]
    if not first_spec.get("tags") and card.get("tags"):
        first_spec["tags"] = card["tags"]

    compiled = compile_v4_card(
        first_spec,
        origem=f"Reciclado V4 ({resp.model})",
        preserved_front_imgs=front_imgs,
        preserved_back_imgs=back_imgs,
        allow_images=has_imgs,
    )
    return _envelope({"card": compiled}, avisos=avisos + (compiled.get("avisos") or []), resp=resp)


def edit_v4_card_spec(
    card: dict[str, Any],
    instruction: str = "",
    *,
    trecho_selecionado: str = "",
    instrucao_extra: str = "",
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 40.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    effective_instr = "\n".join(p.strip() for p in (instruction, instrucao_extra) if p and p.strip())
    trecho = str(trecho_selecionado or "").strip()
    if not effective_instr and not trecho:
        return _envelope({"card": card}, avisos=["Descreva o ajuste desejado antes de editar o card."])
    spec_atual = card.get("spec")
    if not isinstance(spec_atual, dict):
        return optimize_v4_card(
            card,
            instrucao_extra=effective_instr,
            trecho_selecionado=trecho,
            keys=keys,
            extra_keys=extra_keys,
            timeout_s=timeout_s,
            router=router,
        )

    front_imgs = extract_img_tags(str(card.get("frente", "")))
    back_imgs = extract_img_tags(str(card.get("verso", "")))
    has_imgs = bool(front_imgs or back_imgs)
    if trecho:
        prompt = (
            "MODIFICAÇÃO CIRÚRGICA NO JSON ESTRUTURADO DESTE FLASHCARD V4.\n"
            f'Trecho alvo selecionado pelo aluno: "{trecho}"\n'
            f'Alteração solicitada para esse trecho: "{effective_instr or "Aprimore ou corrija apenas este trecho mantendo o padrão V4."}"\n\n'
            "REGRAS ABSOLUTAS:\n"
            "1. Modifique CIRURGICAMENTE apenas a parte do JSON correspondente ao trecho alvo acima "
            "(aprofundando, simplificando, corrigindo valor de corte ou trocando exemplo).\n"
            "2. PRESERVE 100% INTACTOS todos os demais módulos, títulos, itens, tabelas, pegadinhas, rodapé, tags e a estrutura V4 do JSON atual.\n\n"
            f"JSON atual:\n{json.dumps({'cards': [spec_atual]}, ensure_ascii=False)}"
        )
    else:
        prompt = (
            "Altere APENAS o que o aluno pediu no JSON estruturado deste flashcard V4, mantendo o restante intacto.\n"
            f"Pedido do aluno: {effective_instr}\n\n"
            f"JSON atual:\n{json.dumps({'cards': [spec_atual]}, ensure_ascii=False)}"
        )
    parsed, resp = router.generate_json(
        prompt,
        validator=validate_v4_payload,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=2048,
        system_instruction=_V4_SYSTEM,
    )
    new_spec = (parsed.get("cards") or [spec_atual])[0]
    if card.get("note_id"):
        new_spec["note_id"] = card["note_id"]
    if not new_spec.get("tags") and card.get("tags"):
        new_spec["tags"] = card["tags"]

    updated = compile_v4_card(
        new_spec,
        origem=card.get("origem", f"Editado V4 ({resp.model})"),
        preserved_front_imgs=front_imgs,
        preserved_back_imgs=back_imgs,
        allow_images=has_imgs,
    )
    return _envelope({"card": updated}, avisos=updated.get("avisos") or [], resp=resp)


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
    patch, resp = router.generate_json(
        prompt,
        validator=_validate_notion_live_patch,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=3072,
        system_instruction=_NOTION_LIVE_SYSTEM,
    )
    merged, touched, acao_real, merge_avisos = _merge_notion_live_patch(base_doc, patch, tema_aula)
    api_blocks = build_notion_blocks(merged["blocos"])
    return _envelope(
        {"doc": merged, "api_blocks": api_blocks, "touched_indices": touched, "acao_aplicada": acao_real},
        avisos=merge_avisos,
        resp=resp,
    )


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
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(source_markdown or "").strip():
        return _envelope({"doc": None, "can_replace_original": False}, avisos=["Conteúdo original vazio."])
    required_refs = [m["ref"].upper() for m in (media_items or []) if m.get("ref")]
    prompt = (
        "Reestruture e otimize o resumo abaixo no padrão visual CAR 3 para o Notion.\n"
        + (f"Título atual: {titulo_atual.strip()}\n" if titulo_atual.strip() else "")
        + (f"Pedido específico do aluno: {instrucao_usuario.strip()}\n" if instrucao_usuario.strip() else "")
        + (
            f"OBRIGATÓRIO: preserve TODAS as âncoras de imagem ({', '.join(required_refs)}) usando bloco "
            '{"tipo": "image_anchor", "ref": "IMG_X"} na posição correspondente.\n'
            if required_refs
            else ""
        )
        + f"\nConteúdo do resumo:\n{source_markdown.strip()[:30000]}"
    )
    parsed, resp = router.generate_json(
        prompt,
        validator=_validate_notion_preserving_anchors(required_refs),
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=8192,
        system_instruction=_NOTION_SYSTEM,
    )
    if not parsed.get("titulo") and titulo_atual.strip():
        parsed["titulo"] = titulo_atual.strip()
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
    prompt = (
        f"Crie um resumo didático completo no padrão CAR 3 para Residência Médica sobre: {tema.strip()}.\n"
        + (f"Foco solicitado: {instrucao_usuario.strip()}\n" if instrucao_usuario.strip() else "")
        + (
            f"\nBaseie-se prioritariamente neste trecho:\n{material_trecho.strip()[:30000]}"
            if material_trecho.strip()
            else "\nUse as diretrizes médicas atuais cobradas nas provas de Residência no Brasil."
        )
    )
    parsed, resp = router.generate_json(
        prompt,
        validator=validate_notion_doc,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=8192,
        system_instruction=_NOTION_SYSTEM,
    )
    if not parsed.get("titulo"):
        parsed["titulo"] = tema.strip()
    return _envelope({"doc": parsed, "api_blocks": build_notion_blocks(parsed["blocos"])}, resp=resp)


_STRUCTURAL_SPEC_KEYS = {"tipo", "cor", "icone", "ref", "url", "file_upload_id", "idx"}

_NOTION_POLISH_SYSTEM = """Você é o Diretor Editorial e Revisor Clínico (2ª camada) de resumos médicos de Residência no Notion.
Sua referência estética e estrutural é o padrão premium "CAR 3" (escaneável, didático, zero paredão de texto).

Você recebe o JSON completo de um resumo já montado e deve devolvê-lo POLIDO, CONFERIDO e VISUALMENTE EQUILIBRADO.

CHECKLIST ESTÉTICO E ESTRUTURAL ("CAR 3"):
1. ABERTURA OBRIGATÓRIA E HIERARQUIA LIMPA:
   - Comece sempre com {"tipo": "toc"} seguido de um Callout de **Síntese Rápida** ("cor": "blue_background", "icone": "⚡", "titulo": "Síntese Rápida — 3 Pontos-Chave", "itens": [3 pontos-chave essenciais]).
   - Use 'h1' (com ícone clínico sóbrio) apenas para GRANDES BLOCOS temáticos, separados por {"tipo": "divider"} (`---`).
   - 'h2' para SUBSEÇÕES claras; 'h3' para SUBTÓPICOS pontuais.
   - Mantenha bullets curtos (máx. 2–3 linhas); use **negrito** em termos-âncora/diagnósticos e código inline (`...`) em valores de corte, escores e doses (ex.: `≥ 140/90 mmHg`, `CHA₂DS₂-VASc`, `1 mg/kg`).
2. RITMO VISUAL E BLOCOS NATIVOS RICOS:
   - Converta classificações, diferenciais, estágios, escores e classes farmacológicas em {"tipo": "table", "colunas": [...], "linhas": [...]} (sem "•" literal dentro das células; use "\\n").
   - Converta comparações binárias em {"tipo": "columns", "colunas": [{"titulo": "...", "cor": "...", "itens": [...]}, {"titulo": "...", "cor": "...", "itens": [...]}]}.
   - Converta algoritmos/condutas sequenciais em {"tipo": "fluxograma", "titulo": "...", "etapas": ["Passo 1", "Passo 2", "Conduta"]}.
   - Use {"tipo": "toggle", "texto": "...", "filhos": [...], "itens": [...]} para fisiopatologia aprofundada, notas complementares e mnemônicos.
   - Use Callouts semânticos coloridos:
     * "blue_background" (📌/⚡): Conceito-Chave / Critérios / Síntese
     * "yellow_background" (⚠️/💡): Pegadinha de Prova / Atenção
     * "red_background" (🚨/🚫): Sinal de Alarme / Conduta Imediata / Contraindicação
     * "green_background" (✅): Tratamento de Escolha / Macete
3. REGRAS DE PRESERVAÇÃO (NÃO-DESTRUTIVO):
   - PROIBIDO apagar conteúdo clínico, doses, valores de corte, macetes, exemplos práticos ou raciocínios do resumo.
   - Se existirem blocos 'image_anchor' (ex.: IMG_1, IMG_NEW_1), MANTENHA TODOS obrigatoriamente na posição adequada.
   - Use texto limpo com ≥, ≤, →, ± e β (NUNCA escreva LaTeX $...$).
4. AUDITORIA CLÍNICA:
   - Corrija acentos, concordância e digitação simples SILENCIOSAMENTE (nunca crie 'antes:' para acento).
   - Para erros clínicos, anatômicos, farmacológicos, numéricos ou de epônimo: corrija mantendo termo correto (antes: "original").
   - Para nuances/divergências de diretriz: preserve a anotação e adicione (conferir: explicação curta).
   - Para trechos soltos sem contexto: mova para {"tipo": "revisar", "texto": "explicação"}.

Responda EXCLUSIVAMENTE com JSON válido:
{"titulo": "Título do Resumo", "blocos": [...], "melhorias_aplicadas": ["Descrição curta da melhoria 1", "Descrição curta da melhoria 2"]}"""


def _sanitize_doc_spec(node: Any) -> Any:
    """Remove LaTeX inline simples e normaliza símbolos clínicos Unicode no spec JSON."""
    if isinstance(node, str):
        return normalize_clinical_unicode(strip_inline_latex(node))
    if isinstance(node, list):
        return [_sanitize_doc_spec(item) for item in node]
    if isinstance(node, dict):
        return {
            k: (v if k in _STRUCTURAL_SPEC_KEYS else _sanitize_doc_spec(v))
            for k, v in node.items()
        }
    return node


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
    timeout_s: float = 95.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """2ª camada de IA: confere rigor clínico, reorganiza blocos e aplica o padrão estético CAR 3."""
    if not isinstance(doc, dict) or not (doc.get("blocos") or []):
        return _envelope({"doc": doc, "melhorias_aplicadas": []}, avisos=["Resumo vazio: nada para conferir ou polir."])

    existing_anchors = find_image_anchors(build_notion_blocks(doc.get("blocos") or []))
    media_refs = [str(m.get("ref", "")).upper() for m in (media_items or []) if m.get("ref")]
    required_refs = list(dict.fromkeys(media_refs + existing_anchors))
    orig_len = _doc_text_length(doc.get("blocos") or [])
    orig_count = len(doc.get("blocos") or [])

    anchor_line = (
        f'OBRIGATÓRIO: preserve TODAS estas âncoras de imagem usando {{"tipo": "image_anchor", "ref": "..."}}: {", ".join(required_refs)}.\n'
        if required_refs
        else ""
    )
    prompt = (
        "Revise, audite clinicamente e eleve a organização estética do resumo JSON abaixo "
        "seguindo o padrão visual CAR 3.\n"
        + (f"Pedido específico do aluno para este polimento: {foco_estetico.strip()}\n" if foco_estetico.strip() else "")
        + anchor_line
        + f"\nResumo atual (JSON):\n{json.dumps(doc, ensure_ascii=False)}"
    )

    parsed, resp = router.generate_json(
        prompt,
        validator=_validate_notion_preserving_anchors(required_refs),
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=8192,
        system_instruction=_NOTION_POLISH_SYSTEM,
    )

    raw_melhorias = parsed.pop("melhorias_aplicadas", None)
    melhorias = [str(m).strip() for m in raw_melhorias if str(m).strip()][:10] if isinstance(raw_melhorias, list) else []

    if not str(parsed.get("titulo", "")).strip():
        parsed["titulo"] = str(doc.get("titulo", "Resumo Médico")).strip() or "Resumo Médico"

    blocos = [b for b in (parsed.get("blocos") or []) if isinstance(b, dict)]
    if not any(str(b.get("tipo", "")).lower() in ("toc", "table_of_contents") for b in blocos):
        blocos.insert(0, {"tipo": "toc"})
    parsed["blocos"] = blocos

    polished_doc = _sanitize_doc_spec({"titulo": parsed["titulo"], "blocos": parsed["blocos"]})
    api_blocks = build_notion_blocks(polished_doc["blocos"])
    audit = count_audit_markers(polished_doc["blocos"])
    new_len = _doc_text_length(polished_doc["blocos"])

    avisos: list[str] = []
    if orig_len >= 180 and new_len < int(orig_len * 0.60):
        drop_pct = round((1.0 - (new_len / orig_len)) * 100)
        avisos.append(
            f"Atenção: o volume de texto caiu {drop_pct}% ({orig_len} → {new_len} chars) durante o polimento. "
            "Confira se algum detalhe clínico foi omitido ou clique em Desfazer."
        )

    return _envelope(
        {
            "doc": polished_doc,
            "api_blocks": api_blocks,
            "audit": audit,
            "melhorias_aplicadas": melhorias,
            "stats": {
                "blocos_antes": orig_count,
                "blocos_depois": len(polished_doc["blocos"]),
                "chars_antes": orig_len,
                "chars_depois": new_len,
            },
        },
        avisos=avisos,
        resp=resp,
    )
