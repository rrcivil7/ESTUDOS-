"""Orquestradores fail-closed (Python puro): envelope único {dados, avisos, perguntas_pendentes}."""
from __future__ import annotations

import copy
import json
import mimetypes
from typing import Any

from backend.core.ai_router import (
    AIRouter,
    AIResponse,
    MODE_TURBO,
    TIER_FLASH,
    TIER_PRO,
    router as default_router,
)
from backend.core.anki_tools import sanitize_tags
from backend.core.anki_v4_compiler import (
    compile_v4_batch,
    compile_v4_card,
    extract_img_tags,
    validate_v4_payload,
)
from backend.core.notion_tools import (
    build_notion_blocks,
    count_audit_markers,
    find_image_anchors,
    summarize_unsupported_blocks,
    validate_notion_doc,
)
from backend.core.text_tools import html_to_text, normalize_for_search

_NO_INFO_TOKENS = {"nao tenho", "nao sei", "continuar", "pular", "seguir assim", "ignorar"}

_V4_SYSTEM = """Você é um preceptor médico especialista em provas de Residência Médica no Brasil.
Responda EXCLUSIVAMENTE com JSON válido no contrato solicitado, sem texto fora do JSON.

Regras pedagógicas e formais do Flashcard V4:
- Crie cards de alto rendimento clínico (conduta, critérios, valores de corte, diagnósticos diferenciais, fisiopatologia e pegadinhas clássicas). Evite perguntas banais.
- Use operadores Unicode ≥ e ≤ (nunca >= ou <=). Para < e > estritos, deixe espaço (ex.: < 2500 g, > 140x90).
- Nunca use -> em listas; use → apenas dentro de 'etapas' de fluxograma causal.
- Nunca inclua imagens, HTML cru complexo, citações [1] ou ponto e vírgula no texto corrido.
- Escolha de 1 a 3 módulos por card entre:
  1) {"tipo": "resposta", "titulo": "Resposta central curta", "itens": ["Critério 1", "Critério 2"]}
  2) {"tipo": "tabela", "colunas": ["Coluna A", "Coluna B"], "linhas": [["v1", "v2"]], "destaques": [0]}
  3) {"tipo": "pegadinha", "cabecalho": "🚨 PEGADINHA DE PROVA", "badge": "⚡ REGRA-CHAVE", "resumo": "Resumo curto", "criterios": ["Critério 1", "Critério 2"], "esquerda": {"titulo": "✅ ENTRA", "itens": ["Cenário A"], "rodape": "💊 Conduta"}, "direita": {"titulo": "⛔ FORA", "itens": ["Cenário B"], "rodape": "📌 Exceção"}}
  4) {"tipo": "comparacao", "esquerda": {"titulo": "CONDIÇÃO A", "itens": ["Ponto 1", "Ponto 2"], "rodape": "🎯 Chave A"}, "direita": {"titulo": "CONDIÇÃO B", "itens": ["Ponto 1", "Ponto 2"], "rodape": "🎯 Chave B"}}
  5) {"tipo": "fluxograma", "titulo": "🔬 MECANISMO", "etapas": ["Causa", "Processo", "Clínica"]}
  6) {"tipo": "chips", "itens": ["Achado 1", "Achado 2", "Achado 3"]}
  7) {"tipo": "conduta", "titulo": "✅ CONDUTA", "passos": ["Passo imediato", "Passo seguinte"]}
  8) {"tipo": "mnemonico", "titulo": "💡 MNEMÔNICO", "texto": "SIGLA: significado curto"}
- Tipos de 'frente':
  - {"tipo": "direta", "pergunta": "Pergunta objetiva com **termo-chave**?"}
  - {"tipo": "badge", "badge": "CONDUTA|DIAGNOSTICO|ESCORE|PEGADINHA|FISIOPATOLOGIA", "pergunta": "Pergunta?", "destaque": "valor-chave"}
  - {"tipo": "vinheta", "caso": "Vinheta clínica curta com gatilhos.", "pergunta": "Qual a conduta imediata?"}
  - {"tipo": "comparativa", "item_a": "Condição A", "item_b": "Condição B", "pergunta": "Como diferenciar?"}
- Contrato JSON: {"cards": [{"frente": {...}, "modulos": [...], "rodape": "Especialidade / Subtema", "tags": ["Area::Subtema"]}]}"""

_NOTION_BLOCKS_GUIDE = """Tipos de blocos aceitos:
- {"tipo": "toc"} (sumário automático; apenas no início do documento completo)
- {"tipo": "h1"|"h2"|"h3", "texto": "..."}
- {"tipo": "paragraph", "texto": "..."}
- {"tipo": "bullet"|"number", "itens": ["...", {"texto": "Item pai", "subitens": ["Subitem 1", "Subitem 2"]}]}
- {"tipo": "columns", "colunas": [{"titulo": "COLUNA A", "cor": "blue", "itens": ["..."]}, {"titulo": "COLUNA B", "cor": "purple", "itens": ["..."]}]}
- {"tipo": "table", "colunas": ["Coluna 1", "Coluna 2"], "linhas": [["Dado 1", "Dado 2"]]}
- {"tipo": "callout", "titulo": "Título", "cor": "red_background", "icone": "🚫", "texto": "Macete opcional", "itens": [{"texto": "Item", "subitens": ["Detalhe"]}]}
- {"tipo": "toggle", "texto": "Pegadinhas de prova", "filhos": [...]}
- {"tipo": "revisar", "texto": "Explicação de trecho solto sem contexto"}
- {"tipo": "image_anchor", "ref": "IMG_1"}
Regras de rigor:
- Preserve macetes, siglas e ênfases do aluno em **negrito** ou CAIXA ALTA estratégica.
- Use ≥, ≤, → e ± em texto puro (sem LaTeX $...$).
- Auditoria clínica não-destrutiva:
  - Corrija acentos, concordância e digitação simples SILENCIOSAMENTE (NÃO escreva `antes:` para coisas como "tem" → "têm").
  - Reserve `termo correto (antes: "original")` EXCLUSIVAMENTE para erros clínicos, anatômicos, farmacológicos, numéricos ou de epônimo (ex.: sinal de Levine (antes: "Levigne")).
  - Para nuances ou divergências de diretriz, anote inline: `(conferir: explicação curta)`.
  - Para trecho solto sem contexto, crie `{"tipo": "revisar", "texto": "explicação"}`."""

_NOTION_SYSTEM = (
    "Você é um editor médico especialista em resumos de alta retenção para Residência Médica no Notion.\n"
    'Responda EXCLUSIVAMENTE com JSON válido: {"titulo": "Título", "blocos": [...]}.\n'
    'Comece com {"tipo": "toc"} seguido de definição curta (1 linha) ou seção inicial.\n'
    + _NOTION_BLOCKS_GUIDE
)

_NOTION_LIVE_SYSTEM = (
    "Você está montando um resumo de aula no Notion de forma INCREMENTAL (tópico por tópico).\n"
    "NÃO reescreva o resumo inteiro. Retorne APENAS os blocos do tópico recém-enviado em JSON válido:\n"
    '{"titulo": "Título opcional", "acao": "append|insert_after_index|replace_index", '
    '"indice": 0, "blocos_novos": [...]}\n'
    "- Prefira 'append' quando for um novo tópico sequencial.\n"
    "- Use 'insert_after_index' apenas quando o tópico pertencer claramente a uma seção já existente.\n"
    "- Nunca inclua bloco 'toc' em 'blocos_novos' (o sistema mantém no topo).\n"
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


def _failover_avisos(resp: AIResponse | None) -> list[str]:
    if resp is None or len(resp.attempts) <= 1:
        return []
    failed = [f"{a.model} ({a.kind or 'erro'})" for a in resp.attempts[:-1]]
    return [f"Failover automático: {' → '.join(failed)} → respondido por {resp.model} (chave #{resp.key_index})."]


def _envelope(
    dados: Any,
    *,
    avisos: list[str] | None = None,
    perguntas: list[dict[str, Any]] | None = None,
    resp: AIResponse | None = None,
) -> dict[str, Any]:
    clean_avisos = list(dict.fromkeys(_failover_avisos(resp) + [a for a in (avisos or []) if a]))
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


def _build_doc_outline(blocos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    outline: list[dict[str, Any]] = []
    for idx, blk in enumerate(blocos):
        if not isinstance(blk, dict):
            continue
        btype = str(blk.get("tipo", "paragraph")).lower()
        preview = ""
        if btype in ("toc", "table_of_contents"):
            preview = "[Sumário automático]"
        elif btype == "image_anchor":
            preview = f"[[{blk.get('ref', 'IMG')}]]"
        elif btype == "table":
            cols = blk.get("colunas") or (blk.get("linhas")[0] if blk.get("linhas") else [])
            preview = "Tabela: " + " | ".join(str(c) for c in cols[:4])
        elif btype in ("columns", "column_list"):
            titles = [str(c.get("titulo", "")).strip() for c in (blk.get("colunas") or []) if isinstance(c, dict)]
            preview = "Colunas: " + " vs ".join(t for t in titles if t)
        elif blk.get("titulo"):
            preview = str(blk["titulo"])
        elif blk.get("texto"):
            preview = str(blk["texto"])
        elif isinstance(blk.get("itens"), list) and blk["itens"]:
            first = blk["itens"][0]
            txt = first.get("texto", "") if isinstance(first, dict) else str(first)
            preview = f"{len(blk['itens'])} item(ns): {txt}"
        outline.append({"idx": idx, "tipo": btype, "resumo": preview.replace("\n", " ")[:90]})
    return outline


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
    if acao not in ("append", "insert_after_index", "replace_index"):
        return False, "Campo 'acao' deve ser 'append', 'insert_after_index' ou 'replace_index'."
    return True, ""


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
    raw_idx = patch.get("indice")
    idx: int | None = None
    if raw_idx is not None and not isinstance(raw_idx, bool):
        try:
            idx = int(raw_idx)
        except (TypeError, ValueError):
            idx = None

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
            avisos.append(f"Índice sugerido pela IA ({raw_idx}) está fora do resumo; tópico anexado ao final.")
    elif acao == "replace_index":
        if idx is not None and 0 <= idx < len(blocos):
            target_type = str(blocos[idx].get("tipo", "")).lower()
            if target_type in ("toc", "table_of_contents", "image_anchor", "image"):
                start = len(blocos)
                blocos.extend(novos)
                acao_real = "append_protected"
                avisos.append(f"Bloco protegido #{idx} ({target_type}) foi preservado; conteúdo anexado ao final.")
            else:
                start = idx
                blocos[idx : idx + 1] = novos
                acao_real = "replace_index"
        else:
            start = len(blocos)
            blocos.extend(novos)
            acao_real = "append_fallback"
            avisos.append(f"Índice de substituição ({raw_idx}) inválido; tópico anexado ao final.")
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
    mode: str = MODE_TURBO,
    model_override: str | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 35.0,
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
        tier=TIER_FLASH,
        mode=mode,
        model_override=model_override,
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
    mode: str = MODE_TURBO,
    model_override: str | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 40.0,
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
        tier=TIER_FLASH,
        mode=mode,
        model_override=model_override,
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
                    "pergunta": f"Qual gabarito devo usar como base definitiva dos flashcards?",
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
    instrucao_pontual: str = "",
    respostas_usuario: dict[str, str] | None = None,
    forcar_continuar: bool = False,
    mode: str = MODE_TURBO,
    model_override: str | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 30.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    frente_raw = str(card.get("frente", ""))
    verso_raw = str(card.get("verso", ""))
    front_imgs = extract_img_tags(frente_raw)
    back_imgs = extract_img_tags(verso_raw)
    front_txt = html_to_text(frente_raw)
    has_imgs = bool(front_imgs or back_imgs)
    foco_img = str((respostas_usuario or {}).get("foco_imagem", "")).strip()

    if not front_txt and not front_imgs:
        return _envelope({"card": None}, avisos=["Card original possui frente totalmente vazia (sem texto e sem imagem)."])

    avisos: list[str] = []
    if not front_txt and front_imgs and not instrucao_pontual.strip():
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
        "compactar": "Card longo/verboso: enxugue em tópicos verticais escaneáveis sem perder pontos de corte nem condutas.",
        "detalhar": "Card muito curto/raso: contextualize clinicamente, inclua critérios, doses ou pegadinha clássica.",
        "equilibrar": "Otimize para o padrão Flashcard V4: pergunta ativa precisa + verso estruturado e escaneável.",
    }
    diretriz = objetivos_map.get(objetivo, objetivos_map["equilibrar"])
    extra = instrucao_pontual.strip() or (foco_img if not _is_no_info(foco_img) else "")
    if extra:
        diretriz += f"\nSolicitação específica do aluno: {extra}"

    prompt = (
        f"Reestruture o flashcard abaixo no padrão Flashcard V4.\nDiretriz: {diretriz}\n"
        + ("Observação: imagens originais serão preservadas pelo sistema; não invente tags <img>.\n" if has_imgs else "")
        + f"\nFrente atual:\n{front_txt or '(apenas imagem)'}\n"
        + f"\nVerso atual:\n{html_to_text(verso_raw)}\n"
        + f"\nTags atuais: {', '.join(sanitize_tags(card.get('tags'))) or 'nenhuma'}"
    )
    parsed, resp = router.generate_json(
        prompt,
        validator=validate_v4_payload,
        tier=TIER_FLASH,
        mode=mode,
        model_override=model_override,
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
    instruction: str,
    *,
    mode: str = MODE_TURBO,
    model_override: str | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 30.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(instruction or "").strip():
        return _envelope({"card": card}, avisos=["Descreva o ajuste desejado antes de editar o card."])
    spec_atual = card.get("spec")
    if not isinstance(spec_atual, dict):
        return optimize_v4_card(
            card,
            instrucao_pontual=instruction,
            mode=mode,
            model_override=model_override,
            keys=keys,
            extra_keys=extra_keys,
            timeout_s=timeout_s,
            router=router,
        )

    front_imgs = extract_img_tags(str(card.get("frente", "")))
    back_imgs = extract_img_tags(str(card.get("verso", "")))
    has_imgs = bool(front_imgs or back_imgs)
    prompt = (
        "Altere APENAS o que o aluno pediu no JSON estruturado deste flashcard V4, mantendo o restante intacto.\n"
        f"Pedido do aluno: {instruction.strip()}\n\n"
        f"JSON atual:\n{json.dumps({'cards': [spec_atual]}, ensure_ascii=False)}"
    )
    parsed, resp = router.generate_json(
        prompt,
        validator=validate_v4_payload,
        tier=TIER_FLASH,
        mode=mode,
        model_override=model_override,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=2048,
        system_instruction=_V4_SYSTEM,
    )
    new_spec = (parsed.get("cards") or [spec_atual])[0]
    if card.get("note_id"):
        new_spec["note_id"] = card["note_id"]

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
    mode: str = MODE_TURBO,
    model_override: str | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 30.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(novo_topico or "").strip():
        return _envelope({"doc": current_doc, "touched_indices": [], "acao_aplicada": "noop"}, avisos=["Digite um tópico antes de adicionar."])
    base_doc = (
        current_doc
        if isinstance(current_doc, dict) and current_doc.get("blocos")
        else {"titulo": tema_aula.strip() or "Resumo de Aula", "blocos": [{"tipo": "toc"}]}
    )
    outline = _build_doc_outline(base_doc["blocos"])
    prompt = (
        f"Tema da aula: {tema_aula.strip() or base_doc.get('titulo', 'Resumo de Aula')}\n"
        f"Estrutura atual (índice compacto): {json.dumps(outline, ensure_ascii=False)}\n"
        + (f"Orientação adicional: {instrucao_extra.strip()}\n" if instrucao_extra.strip() else "")
        + f"\nNovo tópico enviado agora:\n{novo_topico.strip()}"
    )
    patch, resp = router.generate_json(
        prompt,
        validator=_validate_notion_live_patch,
        tier=TIER_FLASH,
        mode=mode,
        model_override=model_override,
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
    mode: str = MODE_TURBO,
    model_override: str | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 55.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(source_markdown or "").strip():
        return _envelope({"doc": None, "can_replace_original": False}, avisos=["Conteúdo original vazio."])
    required_refs = [m["ref"].upper() for m in (media_items or []) if m.get("ref")]
    prompt = (
        "Reestruture e otimize o resumo abaixo no molde visual didático para o Notion.\n"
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
        tier=TIER_PRO,
        mode=mode,
        model_override=model_override,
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
    mode: str = MODE_TURBO,
    model_override: str | None = None,
    keys: list[str] | None = None,
    extra_keys: str = "",
    timeout_s: float = 55.0,
    router: AIRouter = default_router,
) -> dict[str, Any]:
    if not str(tema or "").strip():
        return _envelope({"doc": None}, avisos=["Informe o tema do resumo."])
    prompt = (
        f"Crie um resumo didático completo para Residência Médica sobre: {tema.strip()}.\n"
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
        tier=TIER_PRO,
        mode=mode,
        model_override=model_override,
        keys=keys,
        extra_keys=extra_keys,
        timeout_s=timeout_s,
        max_output_tokens=8192,
        system_instruction=_NOTION_SYSTEM,
    )
    if not parsed.get("titulo"):
        parsed["titulo"] = tema.strip()
    return _envelope({"doc": parsed, "api_blocks": build_notion_blocks(parsed["blocos"])}, resp=resp)
