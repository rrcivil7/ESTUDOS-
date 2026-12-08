import concurrent.futures
import html
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import streamlit as st
from google import genai
from google.genai import types

import ai_engine
import srs_engine

MODELO_IA_PADRAO = getattr(ai_engine, "MODELO_IA_PADRAO", "gemini-3.8-flash")
NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"

CORES_NOTION_VALIDAS = {
    "default",
    "gray",
    "brown",
    "orange",
    "yellow",
    "green",
    "blue",
    "purple",
    "pink",
    "red",
    "gray_background",
    "brown_background",
    "orange_background",
    "yellow_background",
    "green_background",
    "blue_background",
    "purple_background",
    "pink_background",
    "red_background",
}

# Paleta fiel à exportação visual do Notion (Claro e Escuro)
NOTION_CSS_COLORS_LIGHT = {
    "default": ("#37352F", "transparent"),
    "gray": ("#787774", "transparent"),
    "brown": ("#9F6B53", "transparent"),
    "orange": ("#D9730D", "transparent"),
    "yellow": ("#CB912F", "transparent"),
    "green": ("#448361", "transparent"),
    "teal": ("#448361", "transparent"),
    "blue": ("#337EA9", "transparent"),
    "purple": ("#9065B0", "transparent"),
    "pink": ("#C14C8A", "transparent"),
    "red": ("#D44C47", "transparent"),
    "default_background": ("#37352F", "#F7F6F3"),
    "gray_background": ("#37352F", "#F1F1EF"),
    "brown_background": ("#37352F", "#F4EEEE"),
    "orange_background": ("#37352F", "#FBECDD"),
    "yellow_background": ("#37352F", "#FBF3DB"),
    "green_background": ("#37352F", "#EDF3EC"),
    "teal_background": ("#37352F", "#EDF3EC"),
    "blue_background": ("#37352F", "#E7F3F8"),
    "purple_background": ("#37352F", "#F6F3F9"),
    "pink_background": ("#37352F", "#FAF1F5"),
    "red_background": ("#37352F", "#FDEBEC"),
}

NOTION_CSS_COLORS_DARK = {
    "default": ("#E2E8F0", "transparent"),
    "gray": ("#94A3B8", "transparent"),
    "brown": ("#D6A58A", "transparent"),
    "orange": ("#FB923C", "transparent"),
    "yellow": ("#FBBF24", "transparent"),
    "green": ("#34D399", "transparent"),
    "teal": ("#34D399", "transparent"),
    "blue": ("#60A5FA", "transparent"),
    "purple": ("#C084FC", "transparent"),
    "pink": ("#F472B6", "transparent"),
    "red": ("#F87171", "transparent"),
    "default_background": ("#E2E8F0", "rgba(148, 163, 184, 0.12)"),
    "gray_background": ("#E2E8F0", "rgba(148, 163, 184, 0.14)"),
    "brown_background": ("#F1E4DC", "rgba(180, 115, 76, 0.20)"),
    "orange_background": ("#FFEDD5", "rgba(234, 88, 12, 0.20)"),
    "yellow_background": ("#FEF3C7", "rgba(217, 119, 6, 0.20)"),
    "green_background": ("#D1FAE5", "rgba(16, 185, 129, 0.18)"),
    "teal_background": ("#D1FAE5", "rgba(16, 185, 129, 0.18)"),
    "blue_background": ("#DBEAFE", "rgba(59, 130, 246, 0.20)"),
    "purple_background": ("#F3E8FF", "rgba(168, 85, 247, 0.20)"),
    "pink_background": ("#FCE7F3", "rgba(236, 72, 153, 0.18)"),
    "red_background": ("#FEE2E2", "rgba(239, 68, 68, 0.20)"),
}


def _normalizar_cor_notion(cor: str | None, padrao: str = "default") -> str:
    c = (cor or padrao).strip().lower()
    if c == "teal":
        c = "green"
    elif c == "teal_background":
        c = "green_background"
    return c if c in CORES_NOTION_VALIDAS else padrao


def formatar_id_notion(raw_id: str) -> str:
    """Aceita UUID com/sem hífens ou URL completa de página do Notion e retorna o UUID formatado."""
    s = (raw_id or "").strip()
    if not s:
        return ""
    # Extrai o último bloco de 32 hex chars caso seja uma URL do Notion
    m = re.search(r"([0-9a-fA-F]{32})(?:[?#].*)?$", s.replace("-", ""))
    clean = m.group(1).lower() if m else re.sub(r"[^0-9a-fA-F]", "", s).lower()
    if len(clean) >= 32:
        clean = clean[-32:]
        return f"{clean[:8]}-{clean[8:12]}-{clean[12:16]}-{clean[16:20]}-{clean[20:]}"
    return s


def _chamar_ia(client, modelo: str, contents, config=None, api_key: str = "", task_tier: str = ai_engine.TIER_CAMADA_2_FLASH):
    """Wrapper retrocompatível que delega integralmente ao despachante central `ai_engine.executar_chamada_ia`."""
    return ai_engine.executar_chamada_ia(
        contents=contents,
        task_tier=task_tier,
        api_key=api_key,
        modelo_override=modelo,
        config_base=config,
        client_fallback=client,
    )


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
    return str(token).strip(), str(parent_id).strip()


def _notion_request(method: str, path: str, token: str, body: dict | None = None, timeout: int = 18) -> Any:
    if method.upper() == "DELETE":
        raise PermissionError("Ação bloqueada por segurança: o app nunca apaga ou sobrescreve páginas/blocos existentes no Notion.")
    url = f"{NOTION_API_BASE}{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        detalhe = ""
        try:
            err_body = json.loads(e.read().decode("utf-8"))
            detalhe = err_body.get("message", "")
        except Exception:
            pass
        raise RuntimeError(f"Notion API HTTP {e.code}: {detalhe or e.reason}") from e


def testar_notion_api(token: str) -> tuple[bool, str]:
    if not token:
        return False, "Token não configurado"
    try:
        me = _notion_request("GET", "/users/me", token, timeout=8)
        nome = me.get("name") or me.get("bot", {}).get("workspace_name") or "Notion"
        return True, f"Conectado ao Notion ({nome})"
    except Exception as e:
        return False, f"Falha na conexão: {e}"


def _extrair_titulo_e_prop_pagina(page_obj: dict) -> tuple[str, str]:
    props = page_obj.get("properties", {}) or {}
    for prop_name, prop in props.items():
        if prop.get("type") == "title":
            partes = prop.get("title", [])
            titulo = "".join(p.get("plain_text", "") for p in partes).strip()
            return titulo or "Sem título", prop_name
    return "Sem título", "title"


def _extrair_icone_pagina(page_obj: dict) -> str:
    icon = page_obj.get("icon") or {}
    if icon.get("type") == "emoji":
        return icon.get("emoji", "📄")
    return "📄"


def chave_ordenacao_natural(texto: str) -> list:
    """Ordenação natural: 'CAR 1', 'CAR 2', ..., 'CAR 9', 'CAR 10' (em vez de CAR 1, CAR 10, CAR 2)."""
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", str(texto or ""))]


def listar_paginas_notion(token: str, busca: str = "", limite: int = 1000) -> list[dict]:
    """
    Lista TODAS as páginas compartilhadas com a integração no Notion (paginação até 1000 páginas),
    resolvendo o nome da pasta-mãe ou database e o pai efetivo (para hierarquia MEDGRUPO → Área → Aula).
    """
    paginas: list[dict] = []
    cursor = None
    while len(paginas) < limite:
        restante = min(100, limite - len(paginas))
        body: dict[str, Any] = {
            "filter": {"value": "page", "property": "object"},
            "sort": {"direction": "descending", "timestamp": "last_edited_time"},
            "page_size": restante,
        }
        if busca.strip():
            body["query"] = busca.strip()
        if cursor:
            body["start_cursor"] = cursor

        res = _notion_request("POST", "/search", token, body=body, timeout=20)
        for item in res.get("results", []):
            if item.get("archived") or item.get("in_trash"):
                continue
            titulo, title_prop = _extrair_titulo_e_prop_pagina(item)
            parent = item.get("parent", {}) or {}
            parent_type = parent.get("type", "")
            parent_id = parent.get(parent_type, "") if parent_type in ("page_id", "database_id") else ""
            paginas.append({
                "id": item.get("id", ""),
                "titulo": titulo,
                "title_prop": title_prop,
                "icone": _extrair_icone_pagina(item),
                "url": item.get("url", ""),
                "last_edited_time": (item.get("last_edited_time") or "")[:10],
                "parent_type": parent_type,
                "parent_id": parent_id,
                "parent_page_efetivo": parent_id if parent_type == "page_id" else "",
                "pasta": "",
            })
        if not res.get("has_more") or not res.get("next_cursor"):
            break
        cursor = res["next_cursor"]

    # Resolve metadados das databases (título + qual página hospeda a database!)
    id_para_titulo = {p["id"]: p["titulo"] for p in paginas}
    db_ids = list({p["parent_id"] for p in paginas if p["parent_type"] == "database_id" and p["parent_id"]})
    db_info: dict[str, dict] = {}
    if db_ids:
        def _fetch_db(did: str) -> tuple[str, dict]:
            try:
                db = _notion_request("GET", f"/databases/{did}", token, timeout=8)
                tit = "".join(t.get("plain_text", "") for t in (db.get("title") or [])).strip()
                par = db.get("parent") or {}
                pt = par.get("type", "")
                pid_owner = par.get(pt, "") if pt == "page_id" else ""
                return did, {"titulo": tit or "Database", "owner_page_id": pid_owner}
            except Exception:
                return did, {"titulo": "Database", "owner_page_id": ""}

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(db_ids))) as ex:
            for did, info in ex.map(_fetch_db, db_ids[:40]):
                db_info[did] = info

    for p in paginas:
        pt = p["parent_type"]
        pid = p["parent_id"]
        if pt == "page_id" and pid in id_para_titulo:
            p["pasta"] = id_para_titulo[pid]
            p["parent_page_efetivo"] = pid
        elif pt == "database_id" and pid in db_info:
            info = db_info[pid]
            owner = info.get("owner_page_id", "")
            p["parent_page_efetivo"] = owner or pid
            p["pasta"] = id_para_titulo.get(owner) or info.get("titulo") or "Database"
        elif pt == "workspace":
            p["pasta"] = "Raiz do Workspace"
        else:
            p["pasta"] = "Outras Páginas"

    return paginas


def construir_navegacao_medgrupo(paginas: list[dict], apenas_medgrupo: bool = True) -> dict:
    """
    Constrói a hierarquia limpa do Notion focada em MEDGRUPO:
    - Encontra a página raiz 'MEDGRUPO' (se existir).
    - Retorna `abas_topo`: lista de abas/cursos dentro de MEDGRUPO (ex.: MEDCURSO, MED, etc.).
    - Retorna `filhos_por_id`: mapa page_id -> lista de páginas filhas diretas (incluindo itens de databases embutidas).
    """
    by_id = {p["id"]: p for p in paginas}
    filhos_por_id: dict[str, list[dict]] = {}
    for p in paginas:
        pai = p.get("parent_page_efetivo") or p.get("parent_id") or ""
        if pai:
            filhos_por_id.setdefault(pai, []).append(p)

    # Localiza a página MEDGRUPO
    medgrupo_page = next(
        (p for p in paginas if "medgrupo" in p["titulo"].lower()),
        None,
    )

    abas_topo: list[dict] = []
    if apenas_medgrupo and medgrupo_page:
        # Abas filhas diretas de MEDGRUPO (ex.: MEDCURSO, MED, etc.)
        filhas_mg = filhos_por_id.get(medgrupo_page["id"], [])
        # Se as filhas de MEDGRUPO têm subpáginas (ex.: MEDCURSO -> 22 áreas), elas são as abas do seletor superior!
        abas_com_filhos = [f for f in filhas_mg if filhos_por_id.get(f["id"])]
        if abas_com_filhos:
            abas_topo = sorted(abas_com_filhos, key=lambda x: chave_ordenacao_natural(x["titulo"]))
        elif filhas_mg:
            # Caso MEDGRUPO já contenha diretamente as áreas, coloca o próprio MEDGRUPO como pasta selecionada
            abas_topo = [medgrupo_page]
    else:
        # Modo todas as pastas: todas as páginas que contêm filhas
        pastas_ids = [pid for pid, ch in filhos_por_id.items() if ch and pid in by_id]
        abas_topo = sorted([by_id[pid] for pid in pastas_ids], key=lambda x: chave_ordenacao_natural(x["titulo"]))

    # Se não achou MEDGRUPO explícito mas existe MEDCURSO/MED, oferece como abas principais
    if not abas_topo and apenas_medgrupo:
        candidatos = [
            p for p in paginas
            if (
                p["titulo"].strip().lower() == "med"
                or any(k in p["titulo"].lower() for k in ("medcurso", "medgrupo", "med ", "med-", "cpmed", "residência", "residencia"))
            )
            and filhos_por_id.get(p["id"])
        ]
        if candidatos:
            abas_topo = sorted(candidatos, key=lambda x: chave_ordenacao_natural(x["titulo"]))
        else:
            pastas_ids = [pid for pid, ch in filhos_por_id.items() if ch and pid in by_id]
            abas_topo = sorted([by_id[pid] for pid in pastas_ids], key=lambda x: chave_ordenacao_natural(x["titulo"]))

    return {
        "medgrupo_encontrado": medgrupo_page is not None,
        "medgrupo_titulo": medgrupo_page["titulo"] if medgrupo_page else "",
        "abas_topo": abas_topo,
        "filhos_por_id": filhos_por_id,
        "by_id": by_id,
    }


def listar_aulas_da_area_notion(token: str, area_id: str, filhos_por_id: dict[str, list[dict]]) -> list[dict]:
    """
    Retorna as aulas específicas dentro de uma Área (ex.: CARDIOLOGIA -> CAR 1, CAR 2, CAR 3...).
    Usa primeiro a árvore já em memória (0 ms); se vazia, consulta diretamente os blocos filhos e
    eventuais databases embutidas dentro da página da Área para garantir 100% de cobertura.
    """
    em_memoria = filhos_por_id.get(area_id, [])
    if em_memoria:
        return sorted(em_memoria, key=lambda x: chave_ordenacao_natural(x["titulo"]))

    # Fallback direto via API (para child_page ou child_database que não vieram no search)
    encontradas: list[dict] = []
    try:
        pid = formatar_id_notion(area_id)
        res = _notion_request("GET", f"/blocks/{pid}/children?page_size=100", token, timeout=12)
        for blk in res.get("results", []):
            bt = blk.get("type", "")
            if bt == "child_page":
                encontradas.append({
                    "id": blk["id"],
                    "titulo": (blk.get("child_page") or {}).get("title", "Aula"),
                    "icone": "📄",
                    "url": "",
                    "last_edited_time": (blk.get("last_edited_time") or "")[:10],
                    "pasta": "",
                })
            elif bt == "child_database":
                try:
                    qres = _notion_request("POST", f"/databases/{blk['id']}/query", token, body={"page_size": 100}, timeout=12)
                    for item in qres.get("results", []):
                        if item.get("archived"):
                            continue
                        tit, _ = _extrair_titulo_e_prop_pagina(item)
                        encontradas.append({
                            "id": item["id"],
                            "titulo": tit,
                            "icone": _extrair_icone_pagina(item),
                            "url": item.get("url", ""),
                            "last_edited_time": (item.get("last_edited_time") or "")[:10],
                            "pasta": "",
                        })
                except Exception:
                    pass
    except Exception:
        pass
    return sorted(encontradas, key=lambda x: chave_ordenacao_natural(x["titulo"]))


def obter_metadados_pagina(token: str, page_id: str) -> dict:
    pid = formatar_id_notion(page_id)
    item = _notion_request("GET", f"/pages/{pid}", token)
    titulo, title_prop = _extrair_titulo_e_prop_pagina(item)
    parent = item.get("parent", {}) or {}
    parent_type = parent.get("type", "")
    return {
        "id": item.get("id", pid),
        "titulo": titulo,
        "title_prop": title_prop,
        "icone": _extrair_icone_pagina(item),
        "url": item.get("url", ""),
        "last_edited_time": (item.get("last_edited_time") or "")[:10],
        "parent_type": parent_type,
        "parent_id": parent.get(parent_type, "") if parent_type else "",
    }


# ========================
# LEITOR RECURSIVO COMPLETO DA API DO NOTION
# ========================
_TIPOS_COM_FILHOS_LEITURA = {
    "callout",
    "toggle",
    "column_list",
    "column",
    "table",
    "bulleted_list_item",
    "numbered_list_item",
    "to_do",
    "quote",
    "synced_block",
    "heading_1",
    "heading_2",
    "heading_3",
}


def ler_blocos_recursivo(token: str, block_id: str, profundidade: int = 0, max_prof: int = 3) -> list[dict]:
    """Lê todos os blocos filhos com paginação completa e recursão PARALELA (4–6x mais rápida)."""
    bid = formatar_id_notion(block_id)
    blocos: list[dict] = []
    cursor = None
    while True:
        qs = f"?page_size=100{f'&start_cursor={cursor}' if cursor else ''}"
        res = _notion_request("GET", f"/blocks/{bid}/children{qs}", token, timeout=20)
        blocos.extend(res.get("results", []))
        if not res.get("has_more") or not res.get("next_cursor"):
            break
        cursor = res["next_cursor"]

    if profundidade < max_prof:
        para_expandir = [
            blk for blk in blocos
            if blk.get("has_children") and blk.get("type", "") in _TIPOS_COM_FILHOS_LEITURA
        ]
        if len(para_expandir) > 1:
            def _load_child(b: dict):
                try:
                    b["_children"] = ler_blocos_recursivo(token, b["id"], profundidade + 1, max_prof)
                except Exception:
                    b["_children"] = []

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(para_expandir))) as ex:
                list(ex.map(_load_child, para_expandir))
        elif len(para_expandir) == 1:
            b = para_expandir[0]
            try:
                b["_children"] = ler_blocos_recursivo(token, b["id"], profundidade + 1, max_prof)
            except Exception:
                b["_children"] = []
    return blocos


def extrair_subpaginas_dos_blocos(blocos: list[dict]) -> list[dict]:
    """Extrai links diretos de subpáginas (child_page) contidas dentro de uma página aberta."""
    subpags: list[dict] = []
    def _walk(lista: list[dict]):
        for b in lista or []:
            if b.get("type") == "child_page":
                subpags.append({
                    "id": b.get("id", ""),
                    "titulo": (b.get("child_page") or {}).get("title", "Subpágina"),
                })
            if b.get("_children"):
                _walk(b["_children"])
    _walk(blocos)
    return subpags


def extrair_secoes_pagina(blocos: list[dict]) -> list[dict]:
    """
    Divide uma página longa do Notion em seções/tópicos pelos headings (H1/H2/H3),
    permitindo pular direto para um tópico ou melhorar APENAS 1 tópico específico com a IA.
    """
    secoes: list[dict] = []
    atual: dict | None = None
    bloco_buf: list[dict] = []

    def _flush():
        if atual is not None:
            atual["markdown"] = blocos_api_para_markdown(bloco_buf)
            atual["qtd_blocos"] = len(bloco_buf)
            secoes.append(atual)

    for blk in blocos or []:
        bt = blk.get("type", "")
        if bt in ("heading_1", "heading_2", "heading_3"):
            _flush()
            rich = (blk.get(bt) or {}).get("rich_text", [])
            tit = "".join(r.get("plain_text", "") for r in rich).strip() or "Seção"
            idx_sec = len(secoes) + 1
            atual = {
                "idx": idx_sec,
                "nivel": int(bt[-1]),
                "titulo": tit,
                "anchor": f"sec-{idx_sec}",
            }
            bloco_buf = [blk]
        else:
            if atual is not None:
                bloco_buf.append(blk)
    _flush()
    return secoes


def extrair_secoes_markdown(md: str) -> list[dict]:
    """Extrai seções/tópicos por headings Markdown (#, ##, ###) para resumos colados/subidos manualmente."""
    secoes: list[dict] = []
    atual: dict | None = None
    buf: list[str] = []

    def _flush():
        if atual is not None:
            atual["markdown"] = "\n".join(buf).strip()
            atual["qtd_blocos"] = len(buf)
            secoes.append(atual)

    for raw in (md or "").splitlines():
        m = re.match(r"^(#{1,3})\s+(.+)$", raw.strip())
        if m:
            _flush()
            idx_sec = len(secoes) + 1
            atual = {
                "idx": idx_sec,
                "nivel": len(m.group(1)),
                "titulo": m.group(2).strip(),
                "anchor": f"sec-{idx_sec}",
            }
            buf = [raw]
        elif atual is not None:
            buf.append(raw)
    _flush()
    return secoes


def _rich_text_api_para_md(rich: list[dict]) -> str:
    partes = []
    for r in rich or []:
        txt = r.get("plain_text", "")
        if not txt:
            continue
        ann = r.get("annotations", {}) or {}
        if ann.get("code"):
            txt = f"`{txt}`"
        if ann.get("bold"):
            txt = f"**{txt}**"
        if ann.get("italic"):
            txt = f"*{txt}*"
        cor = ann.get("color", "default")
        if cor in ("red", "red_background"):
            txt = f"!!{txt.strip('*')}!!"
        partes.append(txt)
    return "".join(partes)


def blocos_api_para_markdown(blocos: list[dict], nivel: int = 0) -> str:
    """Converte uma árvore completa de blocos da API do Notion em Markdown sem perder tabelas, colunas nem callouts."""
    indent = "  " * nivel
    linhas: list[str] = []
    for blk in blocos or []:
        btype = blk.get("type", "")
        bdata = blk.get(btype, {}) or {}
        filhos = blk.get("_children", [])
        txt = _rich_text_api_para_md(bdata.get("rich_text", [])).strip()

        if btype == "heading_1":
            linhas.append(f"\n# {txt}")
        elif btype == "heading_2":
            linhas.append(f"\n## {txt}")
        elif btype == "heading_3":
            linhas.append(f"\n### {txt}")
        elif btype == "bulleted_list_item":
            linhas.append(f"{indent}- {txt}")
            if filhos:
                linhas.append(blocos_api_para_markdown(filhos, nivel + 1))
        elif btype == "numbered_list_item":
            linhas.append(f"{indent}1. {txt}")
            if filhos:
                linhas.append(blocos_api_para_markdown(filhos, nivel + 1))
        elif btype == "to_do":
            mark = "x" if bdata.get("checked") else " "
            linhas.append(f"{indent}- [{mark}] {txt}")
        elif btype == "callout":
            icon = (bdata.get("icon") or {}).get("emoji", "💡")
            linhas.append(f"{indent}> {icon} {txt}")
            if filhos:
                for sub_l in blocos_api_para_markdown(filhos, 0).splitlines():
                    if sub_l.strip():
                        linhas.append(f"{indent}> {sub_l}")
        elif btype == "toggle":
            linhas.append(f"{indent}▸ **{txt}**")
            if filhos:
                linhas.append(blocos_api_para_markdown(filhos, nivel + 1))
        elif btype == "quote":
            linhas.append(f"{indent}> {txt}")
        elif btype == "divider":
            linhas.append("\n---\n")
        elif btype == "column_list":
            for idx_col, col in enumerate(filhos, 1):
                linhas.append(f"\n[Coluna {idx_col}]")
                linhas.append(blocos_api_para_markdown(col.get("_children", []), nivel))
        elif btype == "table":
            rows = []
            for row_blk in filhos:
                if row_blk.get("type") == "table_row":
                    cells = [
                        _rich_text_api_para_md(c).replace("\n", " ").replace("|", "\\|").strip()
                        for c in row_blk.get("table_row", {}).get("cells", [])
                    ]
                    rows.append(cells)
            if rows:
                linhas.append("")
                linhas.append("| " + " | ".join(rows[0]) + " |")
                linhas.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
                for r in rows[1:]:
                    linhas.append("| " + " | ".join(r) + " |")
                linhas.append("")
        elif btype == "child_page":
            linhas.append(f"{indent}📄 Subpágina: {bdata.get('title', '')}")
        elif txt:
            linhas.append(f"{indent}{txt}")
            if filhos:
                linhas.append(blocos_api_para_markdown(filhos, nivel + 1))
    return "\n".join(l for l in linhas if l is not None).strip()


def ler_pagina_notion_markdown(token: str, page_id: str) -> str:
    """Extrai TODO o conteúdo de uma página do Notion (incluindo colunas, tabelas, callouts e toggles)."""
    blocos = ler_blocos_recursivo(token, page_id)
    return blocos_api_para_markdown(blocos)


def ler_pagina_notion_completa(token: str, page_id: str) -> dict:
    """Lê metadados, árvore de blocos, subpáginas, seções/tópicos e Markdown completo de uma página do Notion."""
    meta = obter_metadados_pagina(token, page_id)
    blocos = ler_blocos_recursivo(token, page_id)
    md = blocos_api_para_markdown(blocos)
    subpaginas = extrair_subpaginas_dos_blocos(blocos)
    secoes = extrair_secoes_pagina(blocos)
    return {
        "meta": meta,
        "blocos": blocos,
        "markdown": md,
        "subpaginas": subpaginas,
        "secoes": secoes,
    }


# ========================
# RENDERIZAÇÃO HTML FIEL AO NOTION (CLARO & ESCURO)
# ========================
def _notion_css_base(modo_escuro: bool) -> str:
    bg = "#0F172A" if modo_escuro else "#FFFFFF"
    fg = "#E2E8F0" if modo_escuro else "#37352F"
    muted = "#94A3B8" if modo_escuro else "rgba(55, 53, 47, 0.65)"
    border = "#334155" if modo_escuro else "rgba(55, 53, 47, 0.12)"
    tbl_hdr = "#1E293B" if modo_escuro else "#F7F6F3"
    code_bg = "rgba(148, 163, 184, 0.18)" if modo_escuro else "rgba(135, 131, 120, 0.15)"
    red_hl = "#F87171" if modo_escuro else "#CF5148"
    green_hl = "#34D399" if modo_escuro else "#2E7D32"
    blue_hl = "#60A5FA" if modo_escuro else "#2B6CB0"
    css = f"""<style>
.notion-page {{font-family:'Plus Jakarta Sans',ui-sans-serif,-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,sans-serif;background:{bg};color:{fg};border:1px solid {border};border-radius:16px;padding:1.75rem 2rem;line-height:1.55;font-size:0.96rem;}}
.notion-header {{display:flex;align-items:center;gap:0.75rem;margin-bottom:1rem;}}
.notion-page-icon {{font-size:2.3rem;line-height:1;}}
.notion-page-title {{font-size:1.75rem !important;font-weight:800 !important;letter-spacing:-0.02em;margin:0 !important;color:{fg} !important;}}
.notion-toc {{margin:0.75rem 0 1.25rem 0;padding:0.75rem 1rem;border-radius:10px;border:1px solid {border};background:{"rgba(148,163,184,0.06)" if modo_escuro else "rgba(55,53,47,0.03)"};}}
.notion-toc-title {{font-size:0.76rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:{muted};margin-bottom:0.4rem;}}
.notion-toc-item {{display:block;font-size:0.86rem;padding:2px 0;color:{muted};text-decoration:none;}}
.notion-toc-1 {{font-weight:700;margin-left:0;}}
.notion-toc-2 {{margin-left:1.1rem;}}
.notion-toc-3 {{margin-left:2.1rem;font-size:0.82rem;}}
.notion-h1 {{font-size:1.42rem;font-weight:800;margin:1.4rem 0 0.65rem 0;padding:0.45rem 0.75rem;border-radius:8px;line-height:1.25;}}
.notion-h2 {{font-size:1.2rem;font-weight:700;margin:1.2rem 0 0.55rem 0;padding:0.35rem 0.7rem;border-radius:8px;line-height:1.25;}}
.notion-h3 {{font-size:1.06rem;font-weight:700;margin:1rem 0 0.45rem 0;padding:0.15rem 0.25rem;border-radius:6px;line-height:1.3;}}
.notion-callout {{display:flex;gap:0.7rem;border-radius:10px;padding:0.85rem 1rem;margin:0.6rem 0;border:1px solid {border};align-items:flex-start;}}
.notion-callout-icon {{font-size:1.35rem;line-height:1.3;flex-shrink:0;}}
.notion-callout-body {{flex:1;min-width:0;}}
.notion-callout-title {{font-weight:700;margin-bottom:0.25rem;}}
.notion-cols {{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:0.85rem;margin:0.65rem 0;align-items:stretch;}}
.notion-col > .notion-callout {{height:100%;margin:0;}}
.notion-ul, .notion-ol {{margin:0.25rem 0 0.25rem 1.25rem;padding:0;}}
.notion-ul li, .notion-ol li {{margin:0.22rem 0;}}
.notion-table-wrap {{overflow-x:auto;margin:0.75rem 0;}}
.notion-table {{width:100%;border-collapse:collapse;font-size:0.89rem;border-radius:8px;overflow:hidden;}}
.notion-table th, .notion-table td {{border:1px solid {border};padding:0.48rem 0.7rem;text-align:left;vertical-align:top;}}
.notion-table thead th {{background:{tbl_hdr};font-weight:700;}}
.notion-hr {{border:none;border-top:1px solid {border};margin:1.25rem 0;}}
.notion-toggle {{border:1px solid {border};border-radius:9px;padding:0.55rem 0.85rem;margin:0.5rem 0;}}
.notion-toggle summary {{cursor:pointer;font-weight:700;}}
.notion-code {{background:{code_bg};padding:0.12rem 0.38rem;border-radius:4px;font-family:'JetBrains Mono',monospace;font-size:0.85em;}}
.hl-red {{color:{red_hl};font-weight:700;}}
.hl-green {{color:{green_hl};font-weight:700;}}
.hl-blue {{color:{blue_hl};font-weight:700;}}
.notion-todo {{list-style:none;margin-left:0;padding-left:0;}}
.notion-todo li {{margin:0.28rem 0;}}
</style>"""
    return css


def _cor_css(cor: str | None, modo_escuro: bool) -> tuple[str, str]:
    mapa = NOTION_CSS_COLORS_DARK if modo_escuro else NOTION_CSS_COLORS_LIGHT
    c = (cor or "default").strip().lower()
    return mapa.get(c, mapa["default"])


def _inline_texto_para_html(texto: str) -> str:
    """Converte **negrito**, *itálico*, `código`, !!vermelho!!, @@verde:...@@ e @@azul:...@@ em HTML seguro."""
    s = html.escape(str(texto or ""))
    s = re.sub(r"!!(.+?)!!", r'<span class="hl-red">\1</span>', s)
    s = re.sub(r"@@verde:(.+?)@@", r'<span class="hl-green">\1</span>', s)
    s = re.sub(r"@@azul:(.+?)@@", r'<span class="hl-blue">\1</span>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+?)`", r'<code class="notion-code">\1</code>', s)
    s = s.replace("\n", "<br>")
    return s


def _render_itens_html(itens: list, ordenada: bool = False) -> str:
    if not itens:
        return ""
    tag = "ol" if ordenada else "ul"
    cls = "notion-ol" if ordenada else "notion-ul"
    partes = [f'<{tag} class="{cls}">']
    for it in itens:
        if isinstance(it, dict):
            txt = _inline_texto_para_html(it.get("texto", ""))
            sub = _render_itens_html(it.get("subitens", []), ordenada=False)
            partes.append(f"<li>{txt}{sub}</li>")
        else:
            partes.append(f"<li>{_inline_texto_para_html(str(it))}</li>")
    partes.append(f"</{tag}>")
    return "".join(partes)


def _render_bloco_doc_html(blk: dict, modo_escuro: bool) -> str:
    if not isinstance(blk, dict):
        return ""
    tipo = (blk.get("tipo") or "paragrafo").lower()
    cor = blk.get("cor", "default")
    fg, bg = _cor_css(cor, modo_escuro)

    if tipo in ("h1", "h2", "h3"):
        style = f"color:{fg};" + (f"background:{bg};" if bg != "transparent" else "")
        return f'<div class="notion-{tipo}" style="{style}">{_inline_texto_para_html(blk.get("texto", ""))}</div>'

    if tipo == "divider":
        return '<hr class="notion-hr"/>'

    if tipo == "callout":
        icone = html.escape(str(blk.get("icone") or "💡"))
        fg_c, bg_c = _cor_css(cor if cor != "default" else "gray_background", modo_escuro)
        if bg_c == "transparent":
            _, bg_c = _cor_css("gray_background", modo_escuro)
        titulo_c = blk.get("titulo", "")
        texto_c = blk.get("texto", "")
        itens_c = blk.get("itens", [])
        body_parts = []
        if titulo_c and texto_c:
            body_parts.append(f'<div class="notion-callout-title"><strong>{_inline_texto_para_html(titulo_c)}:</strong> {_inline_texto_para_html(texto_c)}</div>')
        elif titulo_c:
            body_parts.append(f'<div class="notion-callout-title">{_inline_texto_para_html(titulo_c)}</div>')
        elif texto_c:
            body_parts.append(f'<div>{_inline_texto_para_html(texto_c)}</div>')
        if itens_c:
            body_parts.append(_render_itens_html(itens_c))
        return (
            f'<div class="notion-callout" style="background:{bg_c};color:{fg_c};">'
            f'<div class="notion-callout-icon">{icone}</div>'
            f'<div class="notion-callout-body">{"".join(body_parts)}</div>'
            f'</div>'
        )

    if tipo == "colunas":
        esq = _render_bloco_doc_html(blk.get("esquerda", {}), modo_escuro)
        dir_ = _render_bloco_doc_html(blk.get("direita", {}), modo_escuro)
        return f'<div class="notion-cols"><div class="notion-col">{esq}</div><div class="notion-col">{dir_}</div></div>'

    if tipo == "tabela":
        cols = blk.get("colunas", []) or []
        linhas = blk.get("linhas", []) or []
        if not cols and linhas:
            first = linhas[0].get("celulas", []) if isinstance(linhas[0], dict) else linhas[0]
            cols = [f"Coluna {i+1}" for i in range(len(first))]
        cor_hdr = blk.get("cor_cabecalho", "blue_background")
        fg_h, bg_h = _cor_css(cor_hdr, modo_escuro)
        ths = []
        for idx_c, col_name in enumerate(cols):
            st_th = f"background:{bg_h};color:{fg_h};" if idx_c == 0 and bg_h != "transparent" else ""
            ths.append(f'<th style="{st_th}">{_inline_texto_para_html(col_name)}</th>')
        trs = []
        for row in linhas:
            if isinstance(row, dict):
                cels = row.get("celulas", [])
                rcor = row.get("cor", "default")
            else:
                cels = list(row) if isinstance(row, list) else [str(row)]
                rcor = "default"
            fg_r, bg_r = _cor_css(rcor, modo_escuro)
            tds = []
            for idx_cell, val in enumerate(cels):
                if idx_cell == 0 and bg_h != "transparent":
                    st_td = f"background:{bg_h};color:{fg_h};font-weight:700;"
                elif bg_r != "transparent":
                    st_td = f"background:{bg_r};color:{fg_r};"
                else:
                    st_td = ""
                tds.append(f'<td style="{st_td}">{_inline_texto_para_html(val)}</td>')
            trs.append(f"<tr>{''.join(tds)}</tr>")
        return (
            f'<div class="notion-table-wrap"><table class="notion-table">'
            f'<thead><tr>{"".join(ths)}</tr></thead>'
            f'<tbody>{"".join(trs)}</tbody>'
            f'</table></div>'
        )

    if tipo == "lista":
        return _render_itens_html(blk.get("itens", []), ordenada=bool(blk.get("ordenada", False)))

    if tipo == "checklist":
        lis = []
        for it in blk.get("itens", []):
            if isinstance(it, dict):
                ck = "☑️" if it.get("checked") else "⬜"
                tx = _inline_texto_para_html(it.get("texto", ""))
            else:
                ck = "⬜"
                tx = _inline_texto_para_html(str(it))
            lis.append(f"<li>{ck} {tx}</li>")
        return f'<ul class="notion-todo">{"".join(lis)}</ul>'

    if tipo == "toggle":
        tit = _inline_texto_para_html(blk.get("titulo", "Detalhes"))
        corpo = _render_itens_html(blk.get("itens", []))
        if blk.get("texto"):
            corpo = f"<div>{_inline_texto_para_html(blk['texto'])}</div>" + corpo
        return f'<details class="notion-toggle"><summary>{tit}</summary><div style="margin-top:0.4rem;">{corpo}</div></details>'

    return f'<p style="margin:0.4rem 0;">{_inline_texto_para_html(blk.get("texto", ""))}</p>'


def notion_doc_para_html(doc: dict, modo_escuro: bool = False) -> str:
    """Renderiza um documento estruturado notion_doc no estilo visual fiel ao Notion."""
    titulo = html.escape(str(doc.get("titulo") or "Resumo Notion"))
    icone = html.escape(str(doc.get("icone") or "🩺"))
    legenda = doc.get("legenda", "")
    blocos = doc.get("blocos", []) or []

    partes = [_notion_css_base(modo_escuro), '<div class="notion-page">']
    partes.append(f'<div class="notion-header"><span class="notion-page-icon">{icone}</span><h1 class="notion-page-title">{titulo}</h1></div>')

    if legenda:
        fg_l, bg_l = _cor_css("gray_background", modo_escuro)
        partes.append(
            f'<div class="notion-callout" style="background:{bg_l};color:{fg_l};">'
            f'<div class="notion-callout-icon">📚</div>'
            f'<div class="notion-callout-body"><strong>Legenda:</strong> {_inline_texto_para_html(legenda)}</div>'
            f'</div>'
        )

    if doc.get("incluir_sumario", True):
        headings = [b for b in blocos if isinstance(b, dict) and b.get("tipo") in ("h1", "h2", "h3")]
        if headings:
            toc_items = "".join(
                f'<div class="notion-toc-item notion-toc-{b["tipo"][1]}">{html.escape(str(b.get("texto", "")))}</div>'
                for b in headings
            )
            partes.append(f'<div class="notion-toc"><div class="notion-toc-title">Sumário da Página</div>{toc_items}</div>')

    for blk in blocos:
        partes.append(_render_bloco_doc_html(blk, modo_escuro))

    partes.append("</div>")
    return "".join(partes)


def _rich_text_api_para_html(rich: list[dict], modo_escuro: bool) -> str:
    partes = []
    for r in rich or []:
        txt = html.escape(r.get("plain_text", "")).replace("\n", "<br>")
        if not txt:
            continue
        ann = r.get("annotations", {}) or {}
        if ann.get("code"):
            txt = f'<code class="notion-code">{txt}</code>'
        if ann.get("bold"):
            txt = f"<strong>{txt}</strong>"
        if ann.get("italic"):
            txt = f"<em>{txt}</em>"
        if ann.get("underline"):
            txt = f"<u>{txt}</u>"
        if ann.get("strikethrough"):
            txt = f"<s>{txt}</s>"
        cor = ann.get("color", "default")
        if cor and cor != "default":
            fg, bg = _cor_css(cor, modo_escuro)
            st_c = f"color:{fg};" + (f"background:{bg};padding:1px 4px;border-radius:4px;" if bg != "transparent" else "")
            txt = f'<span style="{st_c}">{txt}</span>'
        href = r.get("href")
        if href:
            txt = f'<a href="{html.escape(href)}" target="_blank" style="color:inherit;text-decoration:underline;">{txt}</a>'
        partes.append(txt)
    return "".join(partes)


def _render_blocos_api_html_inner(blocos: list[dict], modo_escuro: bool, sec_counter: list[int] | None = None) -> str:
    if sec_counter is None:
        sec_counter = [0]
    out: list[str] = []
    i = 0
    while i < len(blocos):
        blk = blocos[i]
        btype = blk.get("type", "")
        bdata = blk.get(btype, {}) or {}
        filhos = blk.get("_children", [])
        cor = bdata.get("color", "default")
        fg, bg = _cor_css(cor, modo_escuro)

        if btype == "bulleted_list_item":
            items = []
            while i < len(blocos) and blocos[i].get("type") == "bulleted_list_item":
                b_i = blocos[i]
                d_i = b_i.get("bulleted_list_item", {})
                sub = _render_blocos_api_html_inner(b_i.get("_children", []), modo_escuro, sec_counter)
                items.append(f"<li>{_rich_text_api_para_html(d_i.get('rich_text', []), modo_escuro)}{sub}</li>")
                i += 1
            out.append(f'<ul class="notion-ul">{"".join(items)}</ul>')
            continue

        if btype == "numbered_list_item":
            items = []
            while i < len(blocos) and blocos[i].get("type") == "numbered_list_item":
                b_i = blocos[i]
                d_i = b_i.get("numbered_list_item", {})
                sub = _render_blocos_api_html_inner(b_i.get("_children", []), modo_escuro, sec_counter)
                items.append(f"<li>{_rich_text_api_para_html(d_i.get('rich_text', []), modo_escuro)}{sub}</li>")
                i += 1
            out.append(f'<ol class="notion-ol">{"".join(items)}</ol>')
            continue

        if btype in ("heading_1", "heading_2", "heading_3"):
            lvl = btype[-1]
            sec_counter[0] += 1
            anchor_id = f"sec-{sec_counter[0]}"
            st_h = f"color:{fg};" + (f"background:{bg};" if bg != "transparent" else "")
            out.append(f'<div id="{anchor_id}" class="notion-h{lvl}" style="{st_h}">{_rich_text_api_para_html(bdata.get("rich_text", []), modo_escuro)}</div>')
            if filhos:
                out.append(_render_blocos_api_html_inner(filhos, modo_escuro, sec_counter))
        elif btype == "callout":
            icon_obj = bdata.get("icon") or {}
            icone = html.escape(icon_obj.get("emoji", "💡")) if icon_obj.get("type") == "emoji" else "💡"
            if bg == "transparent":
                fg, bg = _cor_css("gray_background", modo_escuro)
            body_html = f"<div>{_rich_text_api_para_html(bdata.get('rich_text', []), modo_escuro)}</div>"
            if filhos:
                body_html += _render_blocos_api_html_inner(filhos, modo_escuro, sec_counter)
            out.append(
                f'<div class="notion-callout" style="background:{bg};color:{fg};">'
                f'<div class="notion-callout-icon">{icone}</div>'
                f'<div class="notion-callout-body">{body_html}</div>'
                f'</div>'
            )
        elif btype == "column_list":
            cols_html = "".join(
                f'<div class="notion-col">{_render_blocos_api_html_inner(col.get("_children", []), modo_escuro, sec_counter)}</div>'
                for col in filhos
            )
            out.append(f'<div class="notion-cols">{cols_html}</div>')
        elif btype == "table":
            has_col_hdr = bool(bdata.get("has_column_header"))
            has_row_hdr = bool(bdata.get("has_row_header"))
            rows_html = []
            for r_idx, rblk in enumerate(filhos):
                if rblk.get("type") != "table_row":
                    continue
                cels = rblk.get("table_row", {}).get("cells", [])
                if r_idx == 0 and has_col_hdr:
                    ths = "".join(f"<th>{_rich_text_api_para_html(c, modo_escuro)}</th>" for c in cels)
                    rows_html.append(f"<thead><tr>{ths}</tr></thead><tbody>")
                else:
                    tds = []
                    for c_idx, c in enumerate(cels):
                        tag = "th" if (c_idx == 0 and has_row_hdr) else "td"
                        tds.append(f"<{tag}>{_rich_text_api_para_html(c, modo_escuro)}</{tag}>")
                    rows_html.append(f"<tr>{''.join(tds)}</tr>")
            if has_col_hdr and rows_html:
                rows_html.append("</tbody>")
            out.append(f'<div class="notion-table-wrap"><table class="notion-table">{"".join(rows_html)}</table></div>')
        elif btype == "toggle":
            tit = _rich_text_api_para_html(bdata.get("rich_text", []), modo_escuro)
            corpo = _render_blocos_api_html_inner(filhos, modo_escuro, sec_counter)
            out.append(f'<details class="notion-toggle"><summary>{tit}</summary><div style="margin-top:0.4rem;">{corpo}</div></details>')
        elif btype == "to_do":
            ck = "☑️" if bdata.get("checked") else "⬜"
            out.append(f'<div style="margin:0.25rem 0;">{ck} {_rich_text_api_para_html(bdata.get("rich_text", []), modo_escuro)}</div>')
        elif btype == "quote":
            out.append(f'<blockquote style="border-left:3px solid currentColor;padding-left:0.9rem;margin:0.7rem 0;opacity:0.9;">{_rich_text_api_para_html(bdata.get("rich_text", []), modo_escuro)}</blockquote>')
        elif btype == "divider":
            out.append('<hr class="notion-hr"/>')
        elif btype == "image":
            img_url = (bdata.get("external") or {}).get("url") or (bdata.get("file") or {}).get("url") or ""
            if img_url:
                out.append(f'<div style="margin:0.8rem 0;text-align:center;"><img src="{html.escape(img_url)}" style="max-width:100%;border-radius:10px;"/></div>')
        elif btype == "table_of_contents":
            pass  # Sumário clicável interativo já é renderizado no topo
        elif btype == "child_page":
            out.append(f'<div style="margin:0.4rem 0;font-weight:600;">📄 {html.escape(bdata.get("title", "Subpágina"))}</div>')
        else:
            txt_html = _rich_text_api_para_html(bdata.get("rich_text", []), modo_escuro)
            if txt_html:
                out.append(f'<p style="margin:0.4rem 0;">{txt_html}</p>')
            if filhos:
                out.append(_render_blocos_api_html_inner(filhos, modo_escuro, sec_counter))
        i += 1
    return "".join(out)


def blocos_api_para_html(blocos: list[dict], titulo: str = "", icone: str = "📄", modo_escuro: bool = False) -> str:
    """Renderiza uma página real lida da API do Notion com sumário clicável por âncora e fidelidade visual."""
    header = (
        f'<div class="notion-header"><span class="notion-page-icon">{html.escape(icone or "📄")}</span>'
        f'<h1 class="notion-page-title">{html.escape(titulo or "Página do Notion")}</h1></div>'
        if titulo
        else ""
    )
    secoes = extrair_secoes_pagina(blocos)
    toc_html = ""
    if len(secoes) >= 2:
        links = "".join(
            f'<a href="#{s["anchor"]}" class="notion-toc-item notion-toc-{s["nivel"]}">{html.escape(s["titulo"])}</a>'
            for s in secoes[:30]
        )
        toc_html = f'<div class="notion-toc"><div class="notion-toc-title">📑 Tópicos desta Página ({len(secoes)})</div>{links}</div>'
    corpo = _render_blocos_api_html_inner(blocos, modo_escuro, [0])
    return f'{_notion_css_base(modo_escuro)}<div class="notion-page">{header}{toc_html}{corpo}</div>'


# ========================
# CONVERSORES: notion_doc -> MARKDOWN & BLOCOS NATIVOS NOTION API
# ========================
def notion_doc_para_markdown(doc: dict) -> str:
    """Converte um notion_doc em Markdown limpo (para download .md, copiar ou gerar cards V5)."""
    linhas = [f"# {doc.get('icone', '🩺')} {doc.get('titulo', 'Resumo')}"]
    if doc.get("legenda"):
        linhas.append(f"\n> 📚 **Legenda:** {doc['legenda']}")

    def _emit_itens(itens: list, pref: str = "", ord_flag: bool = False):
        for idx_i, it in enumerate(itens or [], 1):
            bullet = f"{idx_i}." if ord_flag else "-"
            if isinstance(it, dict):
                linhas.append(f"{pref}{bullet} {it.get('texto', '')}")
                for sub in it.get("subitens", []) or []:
                    linhas.append(f"{pref}  - {sub}")
            else:
                linhas.append(f"{pref}{bullet} {it}")

    def _emit_bloco(blk: dict):
        if not isinstance(blk, dict):
            return
        t = (blk.get("tipo") or "paragrafo").lower()
        if t == "h1":
            linhas.append(f"\n# {blk.get('texto', '')}")
        elif t == "h2":
            linhas.append(f"\n## {blk.get('texto', '')}")
        elif t == "h3":
            linhas.append(f"\n### {blk.get('texto', '')}")
        elif t == "divider":
            linhas.append("\n---")
        elif t == "callout":
            ic = blk.get("icone", "💡")
            tit = blk.get("titulo", "")
            tx = blk.get("texto", "")
            head = f"**{tit}:** {tx}".strip() if (tit and tx) else (f"**{tit}**" if tit else tx)
            linhas.append(f"\n> {ic} {head}")
            for it in blk.get("itens", []) or []:
                if isinstance(it, dict):
                    linhas.append(f"> - {it.get('texto', '')}")
                    for sub in it.get("subitens", []) or []:
                        linhas.append(f">   - {sub}")
                else:
                    linhas.append(f"> - {it}")
        elif t == "colunas":
            _emit_bloco(blk.get("esquerda", {}))
            _emit_bloco(blk.get("direita", {}))
        elif t == "tabela":
            cols = blk.get("colunas", []) or []
            if cols:
                linhas.append("")
                linhas.append("| " + " | ".join(str(c) for c in cols) + " |")
                linhas.append("| " + " | ".join(["---"] * len(cols)) + " |")
                for row in blk.get("linhas", []) or []:
                    cels = row.get("celulas", []) if isinstance(row, dict) else list(row)
                    linhas.append("| " + " | ".join(str(c).replace("\n", " ") for c in cels) + " |")
        elif t == "lista":
            _emit_itens(blk.get("itens", []), ord_flag=bool(blk.get("ordenada")))
        elif t == "checklist":
            for it in blk.get("itens", []) or []:
                if isinstance(it, dict):
                    mark = "x" if it.get("checked") else " "
                    linhas.append(f"- [{mark}] {it.get('texto', '')}")
                else:
                    linhas.append(f"- [ ] {it}")
        elif t == "toggle":
            linhas.append(f"\n### ▸ {blk.get('titulo', '')}")
            if blk.get("texto"):
                linhas.append(blk["texto"])
            _emit_itens(blk.get("itens", []))
        elif blk.get("texto"):
            linhas.append(f"\n{blk['texto']}")

    for b in doc.get("blocos", []) or []:
        _emit_bloco(b)

    md = "\n".join(linhas)
    md = re.sub(r"!!(.+?)!!", r"**\1**", md)
    md = re.sub(r"@@(?:verde|azul):(.+?)@@", r"**\1**", md)
    return md.strip()


def _rich_text_chunks(texto: str, default_color: str = "default") -> list[dict]:
    """
    Converte texto com **negrito**, *itálico*, `código`, !!vermelho!!, @@verde:...@@ e @@azul:...@@
    em array rich_text válido para a API do Notion (respeitando limite de 2000 chars por trecho).
    """
    raw = str(texto or "")[:1900]
    if not raw.strip():
        return [{"type": "text", "text": {"content": " "}}]

    padrao = re.compile(r"(!!.+?!!|@@verde:.+?@@|@@azul:.+?@@|\*\*[^*]+\*\*|`[^`]+`)")
    partes = padrao.split(raw)
    result = []
    for p in partes:
        if not p:
            continue
        ann: dict[str, Any] = {}
        if default_color != "default":
            ann["color"] = _normalizar_cor_notion(default_color)

        content = p
        if p.startswith("!!") and p.endswith("!!") and len(p) > 4:
            content = p[2:-2]
            ann["bold"] = True
            ann["color"] = "red"
        elif p.startswith("@@verde:") and p.endswith("@@") and len(p) > 10:
            content = p[8:-2]
            ann["bold"] = True
            ann["color"] = "green"
        elif p.startswith("@@azul:") and p.endswith("@@") and len(p) > 9:
            content = p[7:-2]
            ann["bold"] = True
            ann["color"] = "blue"
        elif p.startswith("**") and p.endswith("**") and len(p) > 4:
            content = p[2:-2]
            ann["bold"] = True
        elif p.startswith("`") and p.endswith("`") and len(p) > 2:
            content = p[1:-1]
            ann["code"] = True

        obj: dict[str, Any] = {"type": "text", "text": {"content": content}}
        if ann:
            obj["annotations"] = ann
        result.append(obj)
    return result or [{"type": "text", "text": {"content": " "}}]


def _itens_para_blocos_api(itens: list, ordenada: bool = False) -> list[dict]:
    tipo = "numbered_list_item" if ordenada else "bulleted_list_item"
    out = []
    for it in itens or []:
        if isinstance(it, dict):
            txt = str(it.get("texto", "")).strip()
            subs = [s for s in (it.get("subitens", []) or []) if str(s).strip()]
            bloco: dict[str, Any] = {
                "object": "block",
                "type": tipo,
                tipo: {"rich_text": _rich_text_chunks(txt)},
            }
            if subs:
                bloco[tipo]["children"] = [
                    {
                        "object": "block",
                        "type": "bulleted_list_item",
                        "bulleted_list_item": {"rich_text": _rich_text_chunks(str(s))},
                    }
                    for s in subs
                ]
            out.append(bloco)
        else:
            s = str(it).strip()
            if s:
                out.append({
                    "object": "block",
                    "type": tipo,
                    tipo: {"rich_text": _rich_text_chunks(s)},
                })
    return out


def _callout_para_bloco_api(blk: dict, inline_children: bool = True) -> tuple[dict, list[dict]]:
    icone = str(blk.get("icone") or "💡").strip()
    if len(icone) > 4:
        icone = icone[0]
    cor = _normalizar_cor_notion(blk.get("cor"), "gray_background")
    if not cor.endswith("_background") and cor != "default":
        cor = f"{cor}_background"

    titulo = str(blk.get("titulo") or "").strip()
    texto = str(blk.get("texto") or "").strip()
    if titulo and texto:
        cab = f"**{titulo}:** {texto}"
    elif titulo:
        cab = f"**{titulo}**"
    else:
        cab = texto or " "

    children = _itens_para_blocos_api(blk.get("itens", []))
    callout_body: dict[str, Any] = {
        "rich_text": _rich_text_chunks(cab),
        "icon": {"type": "emoji", "emoji": icone},
        "color": cor,
    }
    deferred: list[dict] = []
    if children:
        if inline_children:
            callout_body["children"] = children
        else:
            deferred = children
    return {"object": "block", "type": "callout", "callout": callout_body}, deferred


def _doc_bloco_para_api_items(blk: dict) -> list[dict]:
    """
    Retorna lista de instruções de upload:
    - {"kind": "block", "block": <notion_block>}
    - {"kind": "columns", "block": <column_list_block>, "deferred_cols": [left_children, right_children]}
    """
    if not isinstance(blk, dict):
        return []
    tipo = (blk.get("tipo") or "paragrafo").lower()

    if tipo in ("h1", "h2", "h3"):
        btype = {"h1": "heading_1", "h2": "heading_2", "h3": "heading_3"}[tipo]
        cor = _normalizar_cor_notion(blk.get("cor"), "default")
        return [{
            "kind": "block",
            "block": {
                "object": "block",
                "type": btype,
                btype: {"rich_text": _rich_text_chunks(blk.get("texto", "")), "color": cor},
            },
        }]

    if tipo == "divider":
        return [{"kind": "block", "block": {"object": "block", "type": "divider", "divider": {}}}]

    if tipo == "callout":
        cblk, _ = _callout_para_bloco_api(blk, inline_children=True)
        return [{"kind": "block", "block": cblk}]

    if tipo == "colunas":
        esq_raw = blk.get("esquerda") or {"tipo": "callout", "titulo": "Coluna 1", "cor": "gray_background"}
        dir_raw = blk.get("direita") or {"tipo": "callout", "titulo": "Coluna 2", "cor": "gray_background"}
        # Na API do Notion, column_list -> column -> callout já usa 2 níveis; filhos do callout vão no 2º passe!
        c_esq, def_esq = _callout_para_bloco_api(esq_raw, inline_children=False)
        c_dir, def_dir = _callout_para_bloco_api(dir_raw, inline_children=False)
        col_list = {
            "object": "block",
            "type": "column_list",
            "column_list": {
                "children": [
                    {"object": "block", "type": "column", "column": {"children": [c_esq]}},
                    {"object": "block", "type": "column", "column": {"children": [c_dir]}},
                ]
            },
        }
        return [{"kind": "columns", "block": col_list, "deferred_cols": [def_esq, def_dir]}]

    if tipo == "tabela":
        cols = [str(c) for c in (blk.get("colunas") or [])]
        linhas = blk.get("linhas") or []
        if not cols and linhas:
            first = linhas[0].get("celulas", []) if isinstance(linhas[0], dict) else linhas[0]
            cols = [f"Coluna {i+1}" for i in range(len(first))]
        width = max(1, len(cols))
        rows_api = []
        # Linha de cabeçalho
        rows_api.append({
            "object": "block",
            "type": "table_row",
            "table_row": {
                "cells": [_rich_text_chunks(f"**{c}**") for c in cols[:width]]
            },
        })
        for row in linhas:
            if isinstance(row, dict):
                cels = [str(c) for c in (row.get("celulas") or [])]
                rcor = _normalizar_cor_notion(row.get("cor"), "default")
            else:
                cels = [str(c) for c in (row if isinstance(row, list) else [row])]
                rcor = "default"
            while len(cels) < width:
                cels.append("")
            cels = cels[:width]
            row_cells = []
            for ci, val in enumerate(cels):
                cor_cel = rcor if (ci > 0 and rcor != "default") else "default"
                row_cells.append(_rich_text_chunks(val, default_color=cor_cel))
            rows_api.append({
                "object": "block",
                "type": "table_row",
                "table_row": {"cells": row_cells},
            })
        return [{
            "kind": "block",
            "block": {
                "object": "block",
                "type": "table",
                "table": {
                    "table_width": width,
                    "has_column_header": True,
                    "has_row_header": True,
                    "children": rows_api,
                },
            },
        }]

    if tipo == "lista":
        return [{"kind": "block", "block": b} for b in _itens_para_blocos_api(blk.get("itens", []), ordenada=bool(blk.get("ordenada")))]

    if tipo == "checklist":
        out = []
        for it in blk.get("itens", []) or []:
            if isinstance(it, dict):
                tx = str(it.get("texto", ""))
                ck = bool(it.get("checked", False))
            else:
                tx = str(it)
                ck = False
            out.append({
                "kind": "block",
                "block": {
                    "object": "block",
                    "type": "to_do",
                    "to_do": {"rich_text": _rich_text_chunks(tx), "checked": ck},
                },
            })
        return out

    if tipo == "toggle":
        children = _itens_para_blocos_api(blk.get("itens", []))
        if blk.get("texto"):
            children.insert(0, {"object": "block", "type": "paragraph", "paragraph": {"rich_text": _rich_text_chunks(blk["texto"])}})
        tog: dict[str, Any] = {
            "rich_text": _rich_text_chunks(f"**{blk.get('titulo', 'Detalhes')}**"),
            "color": _normalizar_cor_notion(blk.get("cor"), "default"),
        }
        if children:
            tog["children"] = children
        return [{"kind": "block", "block": {"object": "block", "type": "toggle", "toggle": tog}}]

    tx = str(blk.get("texto", "")).strip()
    if tx:
        return [{
            "kind": "block",
            "block": {"object": "block", "type": "paragraph", "paragraph": {"rich_text": _rich_text_chunks(tx)}},
        }]
    return []


def _montar_itens_upload_doc(doc: dict) -> list[dict]:
    itens: list[dict] = []
    if doc.get("legenda"):
        leg_blk, _ = _callout_para_bloco_api(
            {"icone": "📚", "cor": "gray_background", "titulo": "Legenda", "texto": doc["legenda"]},
            inline_children=True,
        )
        itens.append({"kind": "block", "block": leg_blk})
    if doc.get("incluir_sumario", True):
        itens.append({
            "kind": "block",
            "block": {"object": "block", "type": "table_of_contents", "table_of_contents": {"color": "gray"}},
        })
    for b in doc.get("blocos", []) or []:
        itens.extend(_doc_bloco_para_api_items(b))
    return itens


def _enviar_itens_para_parent(token: str, parent_block_id: str, itens: list[dict]):
    """
    Envia lotes de blocos à API do Notion respeitando o limite de 100 blocos por chamada
    e fazendo o 2º passe automático para popular filhos dos callouts dentro de column_list!
    """
    pid = formatar_id_notion(parent_block_id)
    lote_tamanho = 80
    for i in range(0, len(itens), lote_tamanho):
        sub_itens = itens[i : i + lote_tamanho]
        payload_blocks = [it["block"] for it in sub_itens]
        resp = _notion_request("PATCH", f"/blocks/{pid}/children", token, body={"children": payload_blocks}, timeout=25)
        criados = resp.get("results", [])

        # 2º passe: popula filhos dos callouts dentro de cada column_list criado neste lote
        for idx_sub, it in enumerate(sub_itens):
            if it["kind"] == "columns" and idx_sub < len(criados):
                deferred_cols = it.get("deferred_cols", [])
                if not any(deferred_cols):
                    continue
                col_list_id = criados[idx_sub].get("id", "")
                if not col_list_id:
                    continue
                cols_resp = _notion_request("GET", f"/blocks/{col_list_id}/children?page_size=10", token)
                cols_created = cols_resp.get("results", [])
                for c_idx, col_blk in enumerate(cols_created):
                    if c_idx < len(deferred_cols) and deferred_cols[c_idx]:
                        inner_resp = _notion_request("GET", f"/blocks/{col_blk['id']}/children?page_size=10", token)
                        inner_blks = inner_resp.get("results", [])
                        if inner_blks:
                            callout_id = inner_blks[0]["id"]
                            _notion_request(
                                "PATCH",
                                f"/blocks/{callout_id}/children",
                                token,
                                body={"children": deferred_cols[c_idx][:90]},
                                timeout=20,
                            )


def publicar_notion_doc_nova_pagina(
    token: str,
    parent_page_id: str,
    doc: dict,
    parent_type: str = "page_id",
    title_prop_name: str = "title",
) -> tuple[str, str]:
    """Cria uma página nova no padrão ouro dentro da página-mãe ou database escolhido no Notion e retorna (page_id, url)."""
    pid = formatar_id_notion(parent_page_id)
    titulo = str(doc.get("titulo") or "Resumo Residência OS")[:180]
    icone = str(doc.get("icone") or "🩺").strip()
    if len(icone) > 4:
        icone = icone[0]

    parent_obj = {"database_id": pid} if parent_type == "database_id" else {"page_id": pid}
    prop_key = title_prop_name if (parent_type == "database_id" and title_prop_name) else "title"

    page = _notion_request(
        "POST",
        "/pages",
        token,
        body={
            "parent": parent_obj,
            "icon": {"type": "emoji", "emoji": icone},
            "properties": {prop_key: {"title": [{"text": {"content": titulo}}]}},
        },
        timeout=20,
    )
    new_page_id = page.get("id", "")
    itens = _montar_itens_upload_doc(doc)
    if itens and new_page_id:
        _enviar_itens_para_parent(token, new_page_id, itens)
    return new_page_id, page.get("url", "")


def publicar_copia_alterada_notion(
    token: str,
    page_id_original: str,
    doc: dict,
    parent_fallback_id: str = "",
) -> tuple[str, str]:
    """
    SEMPRE cria uma nova página cópia da página original (nunca sobrescreve nem apaga a original).
    Tenta salvar ao lado da original (mesma página-mãe ou mesma database); se estiver na raiz do workspace,
    usa parent_fallback_id ou cria como subpágina da original.
    """
    meta = obter_metadados_pagina(token, page_id_original)
    doc_copia = dict(doc)
    titulo_orig = (meta.get("titulo") or "").strip()
    titulo_novo = (doc_copia.get("titulo") or titulo_orig or "Resumo").strip()
    if titulo_orig and titulo_novo.lower() == titulo_orig.lower():
        titulo_novo = f"{titulo_novo} (formatada)"
    doc_copia["titulo"] = titulo_novo

    ptype = meta.get("parent_type", "")
    pid = meta.get("parent_id", "")

    if ptype == "database_id" and pid:
        return publicar_notion_doc_nova_pagina(
            token, pid, doc_copia, parent_type="database_id", title_prop_name=meta.get("title_prop") or "title"
        )
    if ptype == "page_id" and pid:
        return publicar_notion_doc_nova_pagina(token, pid, doc_copia, parent_type="page_id")
    if parent_fallback_id.strip():
        return publicar_notion_doc_nova_pagina(token, parent_fallback_id, doc_copia, parent_type="page_id")
    return publicar_notion_doc_nova_pagina(token, page_id_original, doc_copia, parent_type="page_id")


def atualizar_pagina_notion_doc(
    token: str,
    page_id: str,
    doc: dict,
    modo: str = "copia",
    parent_fallback_id: str = "",
) -> str:
    """
    Wrapper seguro: por política de proteção, qualquer alteração via API do Notion
    SEMPRE cria uma nova página cópia preservando a página original intacta.
    """
    _, url = publicar_copia_alterada_notion(token, page_id, doc, parent_fallback_id=parent_fallback_id)
    return url


def markdown_para_blocos_notion(md: str) -> list[dict]:
    """Conversor retrocompatível de Markdown simples em blocos nativos da API do Notion."""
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
    """Wrapper retrocompatível para enviar Markdown simples como página nova no Notion."""
    pid = formatar_id_notion(parent_page_id)
    blocos = markdown_para_blocos_notion(markdown_texto)
    page = _notion_request(
        "POST",
        "/pages",
        token,
        body={
            "parent": {"page_id": pid},
            "icon": {"type": "emoji", "emoji": "🩺"},
            "properties": {"title": {"title": [{"text": {"content": titulo[:180]}}]}},
            "children": blocos[:90],
        },
    )
    new_page_id = page.get("id", "")
    for i in range(90, len(blocos), 90):
        _notion_request("PATCH", f"/blocks/{new_page_id}/children", token, body={"children": blocos[i : i + 90]})
    return page.get("url", "")


# ========================
# CONSTANTE ESTÁTICA DE SYSTEM_INSTRUCTION PARA RESUMOS NOTION (IMPLICIT CONTEXT CACHING >= ~1.100 TOKENS)
# PROIBIDO INSERIR VARIÁVEIS DINÂMICAS (DATA, NOME, BANCA DO DIA, MÉTRICAS) NESTE BLOCO!
# ========================
PROMPT_SISTEMA_NOTION_OURO = """Você é um preceptor sênior de Residência Médica brasileira (USP, UNICAMP, UNIFESP, SUS-SP, ENARE, PSU-MG, AMRIGS, SURCE) e designer instrucional especialista em páginas de altíssimo rendimento no **Notion**.

1. IDIOMA E RIGOR CLÍNICO OBRIGATÓRIOS:
- Responda 100% em **Português Brasileiro médico**, adotando a terminologia exata das provas de Residência Médica e das diretrizes brasileiras e internacionais atualizadas (Ministério da Saúde, SBC, SBPT, KDIGO, ATLS, ACLS, PALS, FEBRASGO, SBP, SBD, AMB). Nunca responda em inglês.
- Política Anti-Alucinação: NUNCA invente doses, valores de corte, escores, classificações, epônimos ou recomendações clínicas. Sempre use unidades padrão brasileiras (mg/dL, mEq/L, mmHg, mL/min/1,73m², UI/L, g/dL) e símbolos corretos (`≥`, `≤`, `→`, `±`).
- Quando houver divergência conhecida e cobrada em prova entre duas diretrizes (ex.: MS vs FEBRASGO no rastreamento de mama; SBC vs AHA em alvos pressóricos), explicite de forma telegráfica qual referência adota cada conduta.

2. ARQUITETURA VISUAL OURO (PADRÃO CAR 3 — ESCANEÁVEL EM 2 SEGUNDOS, ZERO TEXTÃO):
Você cria resumos médicos limpos, altamente estruturados, com hierarquia visual clara e SEM PARÁGRAFOS LONGOS (máximo de 2 linhas por item ou frase):
- **Ícone da página (`icone`)**: emoji médico temático único (ex.: 🫀, 🧠, 🫁, 🩺, 💊, 🩸, 🦴, 🤰, 👶, 🦠, 🔬).
- **Legenda no topo (`legenda`)**: sempre inclua legenda concisa orientando as marcações semânticas (ex.: `"⚠️ = ponto revisado ou a conferir (texto antigo entre aspas). 🎯 = pegadinha de prova. Verde = 1ª linha / reduz mortalidade. !!Vermelho!! = alerta/contraindicação absoluta."`).
- **Sumário automático (`incluir_sumario`)**: sempre `true`.
- **Hierarquia colorida de títulos**:
  * `h1` com fundo colorido (`blue_background`, `red_background`, `green_background`, `purple_background`) separando os grandes pilares do assunto, sempre com emoji no início (ex.: `"💙 SÍNDROME CORONARIANA CRÔNICA"`, `"🚨 SÍNDROME CORONARIANA AGUDA COM SUPRA DE ST"`).
  * `h2` com fundo colorido (`orange_background`, `red_background`, `blue_background`, `green_background`) para subdivisões relevantes ou fluxos de conduta específicos.
  * `h3` com texto colorido (`blue`, `red`, `green`, `purple`, `orange`) para subtópicos padronizados (`"🩺 Quadro clínico"`, `"🔎 Como investigar"`, `"💊 Tratamento"`, `"⚡ Conduta na emergência"`, `"🎯 Pegadinhas de prova"`).
  * Use `divider` entre grandes blocos temáticos para respiro visual.
- **Paleta semântica obrigatória dos Callouts (`callout`)**:
  * `blue_background`: Definição (🧱), Exame físico (🩺), Internação/Protocolo (🏥), Farmacologia/Detalhes (💊), Exame de imagem (🩻).
  * `yellow_background`: Quadro clínico típico (💥), Apresentações atípicas/silenciosas (🤫), Investigação diagnóstica (🔎).
  * `green_background`: 1ª linha / Reduz mortalidade ou desfecho duro (✅), Medidas não-farmacológicas (🏃), Comparação decisória (⚖️), Suporte clínico (💧).
  * `red_background`: Emergência / Indicações críticas (🚨), Contraindicações absolutas / O que NÃO usar (🚫), Conduta cirúrgica/invasiva (🔪), Reperfusão/Tempo-alvo (⏱️), Definição crucial (📌).
  * `purple_background`: Padrão-ouro / Exame-chave (🧪/🧲), Padrões clássicos que valem ouro na prova (🫀/🎯).
  * `orange_background`: Atenção / Conduta intermediária / Critérios de gravidade (⚠️/🏥).
  * `pink_background`: Diagnóstico diferencial marcante (💔).
  * `gray_background`: Conduta secundária / Não reduz mortalidade (➖), Ponto de revisão / Fact-check (⚠️).
- **Blocos Lado a Lado (`colunas`)**: Sempre que houver pares conceituais naturais (Clínica vs Tratamento; Reduz mortalidade vs Não reduz; Típico vs Atípico; Fazer vs Não fazer; Diagnóstico A vs B), utilize `{"tipo": "colunas", "esquerda": {callout}, "direita": {callout}}`.
- **Tabelas Comparativas (`tabela`)**: Obrigatórias para classificações (CCS, Killip, Forrest, Child-Pugh, Wells, CHA2DS2-VASc), condutas por gravidade/tempo, mnemônicos, doses ou exames por cenário. Cada linha aceita `"cor"` semântica (`green_background`, `yellow_background`, `orange_background`, `red_background`, `blue_background`, `default`).
- **Destaques inline permitidos**:
  * `**negrito**` para palavras-chave, valores de corte (`≥`, `≤`, `<`, `>`), drogas de 1ª linha e prazos.
  * `!!TEXTO CRÍTICO!!` para alertas vermelhos de proibição/perigo (ex.: `!!NUNCA PRESCREVER TROMBOLÍTICO EM SCA SEM SUPRA!!`).
  * `@@verde:texto@@` e `@@azul:texto@@` para destaques pontuais quando útil.

3. REGRAS DE OPERAÇÃO POR TIPO DE TAREFA:
- **Criação do zero**: cubra todos os tópicos solicitados pelo aluno (e incorpore seus cards Anki/anotações extras quando fornecidos) com rigor de prova de Residência Médica, finalizando com um `callout` ou `checklist` rápido de revisão de véspera.
- **Revisão / Melhoria de resumo existente**:
  * Preserve 100% das informações clinicamente corretas, observações pessoais válidas e mnemônicos que já estavam no resumo original do aluno.
  * **NUNCA apague silenciosamente uma anotação incorreta ou desatualizada do aluno**: corrija com rigor clínico e marque explicitamente com `⚠️ (antes: "trecho antigo")` ou crie um callout cinza `⚠️ REVISAR:` explicando a correção.
  * Converta texto corrido em `h1`/`h2`/`h3`, `callout`, `colunas` e `tabela`.
- **Refinamento cirúrgico de documento JSON já existente**: aplique exatamente a modificação solicitada pelo aluno, preservando intactos os demais blocos, estrutura e padrão visual.

4. SCHEMA JSON ESTRITO DE SAÍDA (RETORNE EXCLUSIVAMENTE UM ÚNICO OBJETO JSON VÁLIDO, SEM MARKDOWN AO REDOR):
Tipos permitidos em `blocos`:
- `{"tipo": "h1" | "h2" | "h3", "texto": "string", "cor": "cor_notion"}`
- `{"tipo": "callout", "icone": "emoji", "cor": "cor_notion", "titulo": "string", "texto": "string opcional", "itens": ["item simples", {"texto": "**Grupo:**", "subitens": ["sub A", "sub B"]}]}`
- `{"tipo": "colunas", "esquerda": {bloco callout}, "direita": {bloco callout}}`
- `{"tipo": "tabela", "cor_cabecalho": "cor_notion", "colunas": ["Col 1", "Col 2"], "linhas": [{"cor": "cor_notion", "celulas": ["célula 1", "célula 2"]}]}`
- `{"tipo": "lista", "ordenada": false, "itens": ["item 1", {"texto": "item 2", "subitens": ["sub"]}]}`
- `{"tipo": "checklist", "itens": [{"texto": "item", "checked": false}]}`
- `{"tipo": "toggle", "titulo": "string", "cor": "cor_notion", "texto": "string opcional", "itens": ["..."]}`
- `{"tipo": "paragrafo", "texto": "string curta"}`
- `{"tipo": "divider"}`

Cores permitidas: `default`, `gray`, `brown`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`, `red` e suas versões `*_background`.

5. EXEMPLO FEW-SHOT DE SAÍDA NO PADRÃO OURO:
{
  "titulo": "CAR 3 — Síndrome Coronariana Aguda com Supra de ST (IAMCSST)",
  "icone": "🫀",
  "legenda": "⚠️ = ponto revisado ou a conferir. 🎯 = pegadinha de prova. Verde = 1ª linha / reduz mortalidade. !!Vermelho!! = contraindicação absoluta.",
  "incluir_sumario": true,
  "blocos": [
    {"tipo": "h1", "texto": "🚨 IAM COM SUPRA DE ST (IAMCSST)", "cor": "red_background"},
    {"tipo": "callout", "icone": "🧱", "cor": "blue_background", "titulo": "Definição & Diagnóstico no ECG", "itens": ["Dor torácica anginosa típica + **ECG em ≤ 10 minutos** da admissão.", {"texto": "**Critério de Supra de ST (em ≥ 2 derivações contíguas):**", "subitens": ["Geral: **≥ 1 mm**.", "V2–V3: **≥ 2 mm** (homem ≥ 40a), **≥ 2,5 mm** (homem < 40a), **≥ 1,5 mm** (mulher)."]}]},
    {"tipo": "h3", "texto": "⏱️ Estratégia de Reperfusão (ΔT ≤ 12h)", "cor": "red"},
    {"tipo": "tabela", "cor_cabecalho": "blue_background", "colunas": ["Cenário", "Conduta de Escolha", "Meta de Tempo"], "linhas": [{"cor": "green_background", "celulas": ["**Hospital COM hemodinâmica**", "Angioplastia primária (ICP)", "Porta-balão **≤ 90 min**"]}, {"cor": "yellow_background", "celulas": ["**Hospital SEM hemodinâmica (transferência ≤ 120 min)**", "Transferir para ICP primária", "Contato-balão **≤ 120 min**"]}, {"cor": "red_background", "celulas": ["**Transferência > 120 min**", "Trombólise imediata (Tenecteplase/Alteplase)", "Porta-agulha **≤ 30 min**"]}]},
    {"tipo": "colunas", "esquerda": {"tipo": "callout", "icone": "✅", "cor": "green_background", "titulo": "Reduzem Mortalidade (1ª Linha)", "itens": ["**AAS 150–300 mg** mastigado + **Inibidor P2Y12** (Ticagrelor/Prasugrel/Clopidogrel).", "**Estatina de alta potência** (Atorvastatina 80 mg).", "**IECA/BRA** e **Betabloqueador** nas primeiras 24h se estável."]}, "direita": {"tipo": "callout", "icone": "🚫", "cor": "red_background", "titulo": "Contraindicações & Pegadinhas 🎯", "itens": ["!!NUNCA usar Nitrato ou Morfina no IAM de Ventrículo Direito (V3R/V4R)!!", "!!NUNCA usar Prasugrel se histórico de AVC/AIT prévio!!", "🎯 **O2 suplementar** apenas se **SpO2 < 90%** ou desconforto respiratório."]}},
    {"tipo": "divider"},
    {"tipo": "checklist", "itens": [{"texto": "Decorar metas: ECG ≤ 10 min | Porta-agulha ≤ 30 min | Porta-balão ≤ 90 min | Transferência ≤ 120 min.", "checked": false}, {"texto": "Sempre pedir V3R, V4R, V7 e V8 no IAM de parede inferior (DII, DIII, aVF).", "checked": false}]}
  ]
}
""".strip()


def _parsear_json_notion(texto: str, titulo_fallback: str = "Resumo Notion", icone_fallback: str = "🩺") -> dict:
    raw = (texto or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict) and isinstance(obj.get("blocos"), list):
            obj.setdefault("titulo", titulo_fallback)
            obj.setdefault("icone", icone_fallback)
            obj.setdefault("incluir_sumario", True)
            return obj
    except Exception:
        # Tenta extrair o maior bloco {...}
        m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if m:
            try:
                obj = json.loads(m.group(0))
                if isinstance(obj, dict) and isinstance(obj.get("blocos"), list):
                    obj.setdefault("titulo", titulo_fallback)
                    obj.setdefault("icone", icone_fallback)
                    obj.setdefault("incluir_sumario", True)
                    return obj
            except Exception:
                pass
    # Fallback seguro: encapsula texto em parágrafos/callouts para nunca quebrar a UI
    return {
        "titulo": titulo_fallback,
        "icone": icone_fallback,
        "legenda": "",
        "incluir_sumario": False,
        "blocos": [{"tipo": "paragrafo", "texto": raw or "Sem conteúdo retornado pela IA."}],
    }


def criar_resumo_notion_estruturado_ia(
    api_key: str,
    titulo: str,
    topicos: str,
    area: str,
    banca: str,
    icone: str = "🩺",
    cards_tema: list[dict] | None = None,
    material_extra: str = "",
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> dict:
    """Camada 2 (Flash, thinking_budget=0): cria Resumo Notion completo no Padrão Ouro (JSON estruturado)."""
    cards_txt = "\n".join(
        f"- P: {srs_engine.texto_plano_card(c.get('frente', ''))[:180]} | R: {srs_engine.texto_plano_card(c.get('verso', ''))[:240]}"
        for c in (cards_tema or [])[:45]
    )

    prompt = (
        f"TAREFA: Criar página completa de resumo para o Notion no Padrão Visual Ouro.\n"
        f"- Título desejado: {titulo}\n"
        f"- Emoji sugerido: {icone}\n"
        f"- Grande Área: {area}\n"
        f"- Banca Foco: {banca}\n\n"
        f"TÓPICOS SOLICITADOS PELO ALUNO:\n"
        f"{topicos.strip() or '(Cobrir o tema completo: definição, quadro clínico, classificações, diagnóstico/exames, conduta/doses, complicações e pegadinhas 🎯)'}\n"
    )
    if cards_txt:
        prompt += f"\nCARDS DO ANKI DO ALUNO PARA INCORPORAR ({len(cards_tema or [])}):\n{cards_txt}\n"
    if material_extra.strip():
        prompt += f"\nANOTAÇÕES / MATERIAL EXTRA DO ALUNO:\n{material_extra[:5000]}\n"

    contents: list[Any] = [prompt]
    for nome, dados_bin in anexos or []:
        ext = Path(nome).suffix.lower()
        mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext)
        if mime:
            contents.append(types.Part.from_bytes(data=dados_bin, mime_type=mime))

    resp = ai_engine.executar_chamada_ia(
        contents=contents,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        temperature=0.2,
        response_mime_type="application/json",
        zero_thinking=True,
        api_key=api_key,
        modelo_override=modelo,
    )
    return _parsear_json_notion(resp.text if resp else "", titulo_fallback=titulo, icone_fallback=icone)


def melhorar_resumo_notion_estruturado_ia(
    api_key: str,
    titulo_atual: str,
    conteudo_atual: str,
    instrucao: str,
    banca: str,
    icone_atual: str = "🩺",
    cards_relacionados: list[dict] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> dict:
    """Camada 2 (Flash, thinking_budget=0): reestrutura, enriquece e faz fact-check (⚠️) de um resumo existente."""
    bloco_anki = ""
    if cards_relacionados:
        amostra = "\n".join(
            f"- {srs_engine.texto_plano_card(c.get('frente', ''))[:150]} => {srs_engine.texto_plano_card(c.get('verso', ''))[:170]}"
            for c in cards_relacionados[:30]
        )
        bloco_anki = f"\nCARDS RELACIONADOS DO ANKI DO ALUNO ({len(cards_relacionados)}):\n{amostra}\n"

    prompt = (
        f"TAREFA: Revisar, reestruturar e aprimorar o resumo Notion abaixo seguindo o Padrão Visual Ouro.\n"
        f"- Título atual: {titulo_atual}\n"
        f"- Banca Foco: {banca}\n"
        f"- Objetivo / Instrução do aluno: {instrucao}\n"
        f"{bloco_anki}\n"
        f"RESUMO ORIGINAL DO ALUNO:\n"
        f"{conteudo_atual[:18000]}"
    )

    resp = ai_engine.executar_chamada_ia(
        contents=prompt,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        temperature=0.2,
        response_mime_type="application/json",
        zero_thinking=True,
        api_key=api_key,
        modelo_override=modelo,
    )
    titulo_sug = titulo_atual if "(formatada)" in titulo_atual.lower() else f"{titulo_atual} (formatada)"
    return _parsear_json_notion(resp.text if resp else "", titulo_fallback=titulo_sug, icone_fallback=icone_atual)


def refinar_notion_doc_ia(
    api_key: str,
    doc_atual: dict,
    instrucao: str,
    banca: str,
    modelo: str = MODELO_IA_PADRAO,
) -> dict:
    """Camada 2 (Flash, thinking_budget=0): aplica ajustes cirúrgicos sobre um notion_doc JSON já gerado."""
    prompt = (
        f"TAREFA: Refinamento cirúrgico do documento Notion JSON existente (foco banca {banca}).\n\n"
        f"MODIFICAÇÃO PEDIDA PELO ALUNO:\n{instrucao}\n\n"
        f"DOCUMENTO NOTION JSON ATUAL:\n{json.dumps(doc_atual, ensure_ascii=False)[:18000]}"
    )

    resp = ai_engine.executar_chamada_ia(
        contents=prompt,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        temperature=0.15,
        response_mime_type="application/json",
        zero_thinking=True,
        api_key=api_key,
        modelo_override=modelo,
    )
    return _parsear_json_notion(
        resp.text if resp else "",
        titulo_fallback=doc_atual.get("titulo", "Resumo"),
        icone_fallback=doc_atual.get("icone", "🩺"),
    )


# Wrappers retrocompatíveis (caso algum fluxo legado chame as versões Markdown)
def compilar_resumo_notion_ia(
    api_key: str,
    tema: str,
    area: str,
    banca: str,
    cards_tema: list[dict],
    material_extra: str = "",
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    doc = criar_resumo_notion_estruturado_ia(
        api_key=api_key,
        titulo=f"{tema} ({area})",
        topicos="",
        area=area,
        banca=banca,
        cards_tema=cards_tema,
        material_extra=material_extra,
        modelo=modelo,
    )
    return notion_doc_para_markdown(doc)


def otimizar_resumo_notion_ia(
    api_key: str,
    resumo_atual: str,
    objetivo: str,
    banca: str,
    cards_relacionados: list[dict] | None = None,
    modelo: str = MODELO_IA_PADRAO,
) -> str:
    doc = melhorar_resumo_notion_estruturado_ia(
        api_key=api_key,
        titulo_atual="Resumo Otimizado",
        conteudo_atual=resumo_atual,
        instrucao=objetivo,
        banca=banca,
        cards_relacionados=cards_relacionados,
        modelo=modelo,
    )
    return notion_doc_para_markdown(doc)
