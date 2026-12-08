import json
import os
import re
import time
import urllib.request
from typing import Any

import streamlit as st
from google import genai

import ai_engine
import srs_engine

MODELO_IA_PADRAO = getattr(ai_engine, "MODELO_IA_PADRAO", "gemini-4-hydrogen")
NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"


def _chamar_ia(client, modelo: str, prompt: str):
    if hasattr(ai_engine, "_chamar_gemini"):
        return ai_engine._chamar_gemini(client, modelo, prompt)
    for mod in list(dict.fromkeys([modelo, "gemini-4-hydrogen", "gemini-3.5-flash-lite"])):
        try:
            return client.models.generate_content(model=mod, contents=prompt)
        except Exception as err:
            if any(x in str(err) for x in ("503", "429", "404", "UNAVAILABLE", "NOT_FOUND")):
                time.sleep(0.8)
                continue
            raise
    return None


def obter_credenciais_notion() -> tuple[str, str]:
    """Lê NOTION_TOKEN e NOTION_PARENT_PAGE_ID dos Secrets/.env."""
    token = ""
    parent_id = ""
    try:
        token = st.secrets.get("NOTION_TOKEN", "")
        parent_id = st.secrets.get("NOTION_PARENT_PAGE_ID", "")
    except Exception:
        pass
    token = token or os.getenv("NOTION_TOKEN", "")
    parent_id = parent_id or os.getenv("NOTION_PARENT_PAGE_ID", "")
    return token.strip(), parent_id.strip()


def _notion_request(method: str, path: str, token: str, body: dict | None = None, timeout: int = 12) -> Any:
    url = f"{NOTION_API_BASE}{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def testar_notion_api(token: str) -> tuple[bool, str]:
    if not token:
        return False, "Token não configurado"
    try:
        me = _notion_request("GET", "/users/me", token, timeout=6)
        nome = me.get("name") or me.get("bot", {}).get("workspace_name") or "Notion"
        return True, f"Conectado ao Notion ({nome})"
    except Exception as e:
        return False, f"Falha na conexão: {e}"


def listar_paginas_notion(token: str, busca: str = "", limite: int = 20) -> list[dict]:
    """Lista páginas compartilhadas com a integração no Notion."""
    body: dict[str, Any] = {
        "filter": {"value": "page", "property": "object"},
        "page_size": min(limite, 50),
    }
    if busca.strip():
        body["query"] = busca.strip()
    res = _notion_request("POST", "/search", token, body=body)
    paginas = []
    for item in res.get("results", []):
        props = item.get("properties", {})
        titulo = "Sem título"
        for prop in props.values():
            if prop.get("type") == "title":
                partes = prop.get("title", [])
                if partes:
                    titulo = "".join(p.get("plain_text", "") for p in partes)
                break
        paginas.append({
            "id": item.get("id", ""),
            "titulo": titulo,
            "url": item.get("url", ""),
        })
    return paginas


def ler_pagina_notion_markdown(token: str, page_id: str) -> str:
    """Extrai o conteúdo de texto/blocos de uma página do Notion em Markdown limpo."""
    clean_id = page_id.strip().replace("-", "")
    if len(clean_id) == 32:
        page_id = f"{clean_id[:8]}-{clean_id[8:12]}-{clean_id[12:16]}-{clean_id[16:20]}-{clean_id[20:]}"

    res = _notion_request("GET", f"/blocks/{page_id}/children?page_size=100", token)
    linhas = []
    for blk in res.get("results", []):
        btype = blk.get("type", "")
        bdata = blk.get(btype, {})
        rich = bdata.get("rich_text", [])
        txt = "".join(r.get("plain_text", "") for r in rich).strip()
        if btype == "heading_1":
            linhas.append(f"# {txt}")
        elif btype == "heading_2":
            linhas.append(f"## {txt}")
        elif btype == "heading_3":
            linhas.append(f"### {txt}")
        elif btype == "bulleted_list_item":
            linhas.append(f"- {txt}")
        elif btype == "numbered_list_item":
            linhas.append(f"1. {txt}")
        elif btype == "to_do":
            mark = "x" if bdata.get("checked") else " "
            linhas.append(f"- [{mark}] {txt}")
        elif btype == "callout":
            linhas.append(f"> 💡 {txt}")
        elif btype == "quote":
            linhas.append(f"> {txt}")
        elif btype == "divider":
            linhas.append("---")
        elif txt:
            linhas.append(txt)
    return "\n".join(linhas)


def _rich_text_chunks(texto: str) -> list[dict]:
    """Quebra strings longas respeitando o limite de 2000 caracteres do Notion e suportando **negrito**."""
    texto = texto[:1900]
    parts = re.split(r"(\*\*[^*]+\*\*)", texto)
    result = []
    for p in parts:
        if not p:
            continue
        if p.startswith("**") and p.endswith("**") and len(p) > 4:
            result.append({
                "type": "text",
                "text": {"content": p[2:-2]},
                "annotations": {"bold": True},
            })
        else:
            result.append({"type": "text", "text": {"content": p}})
    return result or [{"type": "text", "text": {"content": " "}}]


def markdown_para_blocos_notion(md: str) -> list[dict]:
    """Converte Markdown estruturado em blocos nativos da API do Notion."""
    blocos = []
    for raw in (md or "").splitlines():
        linha = raw.strip()
        if not linha:
            continue
        if linha in ("---", "***", "___"):
            blocos.append({"object": "block", "type": "divider", "divider": {}})
        elif linha.startswith("### "):
            blocos.append({"object": "block", "type": "heading_3", "heading_3": {"rich_text": _rich_text_chunks(linha[4:])}})
        elif linha.startswith("## "):
            blocos.append({"object": "block", "type": "heading_2", "heading_2": {"rich_text": _rich_text_chunks(linha[3:])}})
        elif linha.startswith("# "):
            blocos.append({"object": "block", "type": "heading_1", "heading_1": {"rich_text": _rich_text_chunks(linha[2:])}})
        elif linha.startswith("- [ ] ") or linha.startswith("- [x] "):
            checked = linha.startswith("- [x] ")
            blocos.append({"object": "block", "type": "to_do", "to_do": {"rich_text": _rich_text_chunks(linha[6:]), "checked": checked}})
        elif linha.startswith("- ") or linha.startswith("* "):
            blocos.append({"object": "block", "type": "bulleted_list_item", "bulleted_list_item": {"rich_text": _rich_text_chunks(linha[2:])}})
        elif re.match(r"^\d+\.\s+", linha):
            txt = re.sub(r"^\d+\.\s+", "", linha)
            blocos.append({"object": "block", "type": "numbered_list_item", "numbered_list_item": {"rich_text": _rich_text_chunks(txt)}})
        elif linha.startswith("> "):
            conteudo_c = linha[2:].strip()
            icone = "🚨" if "🚨" in conteudo_c or "PEGADINHA" in conteudo_c.upper() else "💡"
            blocos.append({
                "object": "block",
                "type": "callout",
                "callout": {
                    "rich_text": _rich_text_chunks(conteudo_c.lstrip("💡🚨🗺️ ").strip()),
                    "icon": {"type": "emoji", "emoji": icone},
                },
            })
        else:
            blocos.append({"object": "block", "type": "paragraph", "paragraph": {"rich_text": _rich_text_chunks(linha)}})
    return blocos


def enviar_resumo_para_notion(token: str, parent_page_id: str, titulo: str, markdown_texto: str) -> str:
    """Cria uma página formatada dentro da página-mãe no Notion e retorna a URL."""
    clean_id = parent_page_id.strip().replace("-", "")
    if len(clean_id) == 32:
        parent_page_id = f"{clean_id[:8]}-{clean_id[8:12]}-{clean_id[12:16]}-{clean_id[16:20]}-{clean_id[20:]}"

    blocos = markdown_para_blocos_notion(markdown_texto)
    primeiro_lote = blocos[:95]
    restante = blocos[95:]

    page = _notion_request(
        "POST",
        "/pages",
        token,
        body={
            "parent": {"page_id": parent_page_id},
            "icon": {"type": "emoji", "emoji": "🩺"},
            "properties": {
                "title": {"title": [{"text": {"content": titulo[:180]}}]}
            },
            "children": primeiro_lote,
        },
    )
    new_page_id = page.get("id", "")
    # Anexa blocos adicionais em lotes de 95 se o resumo for extenso
    for i in range(0, len(restante), 95):
        _notion_request("PATCH", f"/blocks/{new_page_id}/children", token, body={"children": restante[i:i + 95]})
    return page.get("url", "")


def compilar_resumo_notion_ia(
    api_key: str,
    tema: str,
    area: str,
    banca: str,
    cards_tema: list[dict],
    material_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    """Compila um Resumo Master pronto para o Notion a partir dos cards reais do Anki + diretrizes."""
    client = genai.Client(api_key=api_key)
    cards_txt = "\n".join(
        f"- P: {srs_engine.texto_plano_card(c.get('frente', ''))[:180]} | R: {srs_engine.texto_plano_card(c.get('verso', ''))[:240]}"
        for c in cards_tema[:50]
    ) or "(Sem cards sobre este tema no acervo atual — construir resumo do zero com foco em prova.)"

    prompt = f"""Você é um preceptor de Residência Médica (foco {banca}) e especialista em organização de estudos no **Notion**.
Compile um **RESUMO MASTER DE ALTO RENDIMENTO** pronto para ser colado diretamente no Notion sobre:
- **Tema**: {tema}
- **Grande Área**: {area}
- **Cards do Anki do aluno usados como base ({len(cards_tema)})**:
{cards_txt}
{f'MATERIAL EXTRA DO ALUNO:{chr(10)}{material_extra[:4000]}' if material_extra.strip() else ''}

ESTRUTURA OBRIGATÓRIA EM MARKDOWN PARA NOTION:
# 🩺 {tema} — Resumo Master ({area})
> 💡 **Visão Geral em 30 Segundos**: Síntese do que define o tema e como ele mais cai na {banca}.

## 🗺️ Mapa do Tema & Classificação / Fisiopatologia
(Tópicos objetivos, fluxos com `→`, zero textão.)

## 🔍 Diagnóstico & Critérios / Escores
(Inclua tabela Markdown comparativa se houver diferenciais ou critérios.)

## ✅ Algoritmo de Conduta Prática (Passo a Passo)
1. Conduta imediata / 1ª linha (com doses-chave de prova)
2. Casos graves / refratários / exceções

> 🚨 **PEGADINHAS CLÁSSICAS DE PROVA ({banca})**: Liste as 3–5 armadilhas que mais derrubam candidatos.

## 🧠 Checklist de Revisão Ativa (Véspera de Prova)
- [ ] Pergunta-gatilho 1 → resposta curta
- [ ] Pergunta-gatilho 2 → resposta curta
- [ ] Pergunta-gatilho 3 → resposta curta

## 📌 Lacunas Detectadas (O que complementar no Anki)
(Aponte 2–3 subtópicos importantes que não estavam nos cards-base acima.)"""

    resp = _chamar_ia(client, modelo, prompt)
    return (resp.text or "").strip() if resp else ""


def otimizar_resumo_notion_ia(
    api_key: str,
    resumo_atual: str,
    objetivo: str,
    banca: str,
    cards_relacionados: list[dict] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    """Otimiza um resumo existente do Notion (condensa, enriquece ou cruza com o baralho Anki)."""
    client = genai.Client(api_key=api_key)
    bloco_anki = ""
    if cards_relacionados:
        amostra = "\n".join(
            f"- {srs_engine.texto_plano_card(c.get('frente', ''))[:150]} => {srs_engine.texto_plano_card(c.get('verso', ''))[:160]}"
            for c in cards_relacionados[:30]
        )
        bloco_anki = f"""
CARDS RELACIONADOS DO BARALHO ANKI DO ALUNO ({len(cards_relacionados)}):
{amostra}
"""

    prompt = f"""Você é um preceptor de Residência Médica (banca {banca}) especialista em resumos de alto rendimento no **Notion**.
OBJETIVO DA OTIMIZAÇÃO: {objetivo}
{bloco_anki}

REGRAS:
- Entregue o resumo já reescrito em **Markdown limpo pronto para colar/enviar ao Notion** (use `#`, `##`, `> 💡`, `> 🚨`, tabelas Markdown, listas curtas e checklist `- [ ]`).
- Elimine blocos de texto corrido (anti-textão), destaque valores de corte, condutas de 1ª linha e pegadinhas de prova.
- Se houver cards do Anki fornecidos acima, inclua no final uma seção `## 🔄 Sincronia Notion ↔ Anki` mostrando:
  1. O que estava no resumo e já está protegido no Anki.
  2. O que está no resumo e **vale virar Card V5 no Anki**.
  3. O que estava no Anki e foi incorporado neste resumo.

RESUMO ATUAL DO ALUNO:
{resumo_atual[:12000]}"""

    resp = _chamar_ia(client, modelo, prompt)
    return (resp.text or "").strip() if resp else ""
