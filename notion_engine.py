import base64
import concurrent.futures
import html
import json
import mimetypes
import os
import re
import threading
import time
import urllib.error
import uuid
import urllib.request
from pathlib import Path
from typing import Any, Iterator

import streamlit as st
from google import genai
from google.genai import types

import ai_engine
import srs_engine

MODELO_IA_PADRAO = getattr(ai_engine, "MODELO_IA_PADRAO", "gemini-4-hydrogen")
NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
try:
    import requests as _requests
    from requests.adapters import HTTPAdapter as _HTTPAdapter
except Exception:
    _requests = None
    _HTTPAdapter = None

_NOTION_SEMAPHORE = threading.Semaphore(2)
_NOTION_RATE_LOCK = threading.Lock()
_NOTION_NEXT_TS = 0.0
_NOTION_MIN_INTERVAL = 0.42
_NOTION_SESSION = None
_NOTION_SESSION_LOCK = threading.Lock()
_NOTION_PAGE_CACHE: dict[tuple[str, str], tuple[float, dict]] = {}
_NOTION_LIST_CACHE: dict[tuple[str, str, int, bool], tuple[float, list[dict]]] = {}
_NOTION_CACHE_LOCK = threading.Lock()


def _aguardar_slot_notion() -> None:
    """Espaça requisições em ~0.42s (~2.4 req/s) para não estourar o limite de taxa da API do Notion."""
    global _NOTION_NEXT_TS
    with _NOTION_RATE_LOCK:
        agora = time.monotonic()
        espera = max(0.0, _NOTION_NEXT_TS - agora)
        _NOTION_NEXT_TS = max(agora, _NOTION_NEXT_TS) + _NOTION_MIN_INTERVAL
    if espera > 0:
        time.sleep(min(espera, 1.0))


def _penalizar_bucket_notion(espera_s: float) -> None:
    """Empurra o próximo slot para depois do backoff em caso de HTTP 429."""
    global _NOTION_NEXT_TS
    with _NOTION_RATE_LOCK:
        _NOTION_NEXT_TS = max(_NOTION_NEXT_TS, time.monotonic()) + max(1.0, espera_s)


def _get_notion_session():
    """Sessão HTTP Keep-Alive com pool de 16 conexões (evita múltiplos handshakes TLS)."""
    global _NOTION_SESSION
    if _requests is None:
        return None
    if _NOTION_SESSION is None:
        with _NOTION_SESSION_LOCK:
            if _NOTION_SESSION is None:
                s = _requests.Session()
                adapter = _HTTPAdapter(pool_connections=16, pool_maxsize=16)
                s.mount("https://", adapter)
                s.mount("http://", adapter)
                _NOTION_SESSION = s
    return _NOTION_SESSION


def limpar_cache_notion() -> None:
    """Limpa caches em memória de listagem e leitura de páginas do Notion."""
    with _NOTION_CACHE_LOCK:
        _NOTION_PAGE_CACHE.clear()
        _NOTION_LIST_CACHE.clear()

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

EMOJIS_NOTION_SEGUROS = {
    "💡", "📌", "🔬", "🧱", "💥", "🧪", "✅", "🚨", "🚫", "💔", "⚠️",
    "🎯", "🩺", "💊", "🫀", "🧠", "🫁", "🩸", "🦴", "🤰", "👶", "🦠",
    "📋", "📊", "📈", "📝", "📚", "📖", "📄", "📁", "🔍", "🔎", "⚡",
    "🔥", "💧", "⏱️", "🔪", "💉", "🛡️", "🧭", "🔀", "🔴", "🟠", "🟡",
    "🟢", "🔵", "🟣", "👉", "⭐", "❗", "❓", "💬", "🖼️", "📑", "🗂️",
}


def _sanitizar_emoji_notion(icone: Any, padrao: str = "💡") -> str:
    s = str(icone or "").strip()
    if not s:
        return padrao
    if s in EMOJIS_NOTION_SEGUROS:
        return s
    primeiro = s[0]
    if primeiro in EMOJIS_NOTION_SEGUROS:
        return primeiro
    return padrao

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


def _notion_request(method: str, path: str, token: str, body: dict | None = None, timeout: int = 12, max_retries: int = 2) -> Any:
    if method.upper() == "DELETE":
        raise PermissionError("Ação bloqueada por segurança: o app nunca apaga ou sobrescreve páginas/blocos existentes no Notion.")
    url = f"{NOTION_API_BASE}{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }
    sess = _get_notion_session()
    ultimo_erro: Exception | None = None
    for tentativa in range(max_retries + 1):
        try:
            _aguardar_slot_notion()
            with _NOTION_SEMAPHORE:
                if sess is not None:
                    resp = sess.request(method.upper(), url, headers=headers, json=body, timeout=timeout)
                    if resp.status_code >= 400:
                        detalhe = ""
                        try:
                            detalhe = (resp.json() or {}).get("message", "")
                        except Exception:
                            pass
                        if resp.status_code in (429, 500, 502, 503, 504) and tentativa < max_retries:
                            retry_after = resp.headers.get("Retry-After")
                            try:
                                espera = float(retry_after) if retry_after else (0.7 * (2 ** tentativa))
                            except ValueError:
                                espera = 0.7 * (2 ** tentativa)
                            espera = min(max(espera, 0.4), 4.0)
                            if resp.status_code == 429:
                                _penalizar_bucket_notion(espera)
                            time.sleep(espera)
                            ultimo_erro = RuntimeError(f"HTTP {resp.status_code}: {detalhe or resp.reason}")
                            continue
                        raise RuntimeError(f"Notion API HTTP {resp.status_code}: {detalhe or resp.reason}")
                    return resp.json() if resp.content else {}
                else:
                    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
                    req = urllib.request.Request(url, data=data, headers=headers, method=method)
                    with urllib.request.urlopen(req, timeout=timeout) as r_u:
                        raw = r_u.read().decode("utf-8")
                        return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            detalhe = ""
            try:
                err_body = json.loads(e.read().decode("utf-8"))
                detalhe = err_body.get("message", "")
            except Exception:
                pass
            if e.code in (429, 500, 502, 503, 504) and tentativa < max_retries:
                retry_after = e.headers.get("Retry-After") if e.headers else None
                try:
                    espera = float(retry_after) if retry_after else (0.7 * (2 ** tentativa))
                except ValueError:
                    espera = 0.7 * (2 ** tentativa)
                espera = min(max(espera, 0.4), 4.0)
                if e.code == 429:
                    _penalizar_bucket_notion(espera)
                time.sleep(espera)
                ultimo_erro = e
                continue
            raise RuntimeError(f"Notion API HTTP {e.code}: {detalhe or e.reason}") from e
        except RuntimeError:
            raise
        except Exception as e:
            if tentativa < max_retries:
                time.sleep(0.6 * (tentativa + 1))
                ultimo_erro = e
                continue
            raise RuntimeError(f"Notion API falha de rede: {e}") from e
    raise RuntimeError(f"Notion API falhou após {max_retries + 1} tentativas: {ultimo_erro}")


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


def listar_paginas_notion(token: str, busca: str = "", limite: int = 2000, resolver_databases: bool = True, forcar_reload: bool = False) -> list[dict]:
    """
    Lista TODAS as páginas compartilhadas com a integração no Notion (paginação até `limite` páginas),
    resolvendo o nome da pasta-mãe, databases em lote e pais `block_id` (colunas/toggles/callouts)
    para garantir 100% da hierarquia MEDGRUPO → Área → Aula.
    """
    cache_key = (token[-12:] if token else "", busca.strip().lower(), int(limite), bool(resolver_databases))
    if not forcar_reload:
        with _NOTION_CACHE_LOCK:
            hit_l = _NOTION_LIST_CACHE.get(cache_key)
            if hit_l and (time.monotonic() - hit_l[0]) < 300.0:
                return list(hit_l[1])

    paginas: list[dict] = []
    vistos_ids: set[str] = set()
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
            pid_item = item.get("id", "")
            if not pid_item or pid_item in vistos_ids:
                continue
            vistos_ids.add(pid_item)
            titulo, title_prop = _extrair_titulo_e_prop_pagina(item)
            parent = item.get("parent", {}) or {}
            parent_type = parent.get("type", "")
            parent_id = parent.get(parent_type, "") if parent_type in ("page_id", "database_id", "block_id") else ""
            paginas.append({
                "id": pid_item,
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

    # Resolve metadados de TODAS as databases em lote via /search (1 chamada para até 100 databases)
    id_para_titulo = {p["id"]: p["titulo"] for p in paginas}
    db_ids = list({p["parent_id"] for p in paginas if p["parent_type"] == "database_id" and p["parent_id"]})
    db_info: dict[str, dict] = {}
    if db_ids and resolver_databases:
        db_cursor = None
        for _ in range(10):
            db_body: dict[str, Any] = {
                "filter": {"value": "database", "property": "object"},
                "page_size": 100,
            }
            if db_cursor:
                db_body["start_cursor"] = db_cursor
            try:
                db_res = _notion_request("POST", "/search", token, body=db_body, timeout=15)
            except Exception:
                break
            for db in db_res.get("results", []):
                did = db.get("id", "")
                if not did:
                    continue
                tit = "".join(t.get("plain_text", "") for t in (db.get("title") or [])).strip()
                par = db.get("parent") or {}
                pt = par.get("type", "")
                pid_owner = par.get(pt, "") if pt in ("page_id", "block_id") else ""
                db_info[did] = {
                    "titulo": tit or "Database",
                    "owner_page_id": pid_owner if pt == "page_id" else "",
                    "owner_block_id": pid_owner if pt == "block_id" else "",
                }
            if not db_res.get("has_more") or not db_res.get("next_cursor"):
                break
            db_cursor = db_res["next_cursor"]

        # Fallback individual apenas para databases que não vieram no search em lote
        faltantes = [did for did in db_ids if did not in db_info]
        if faltantes:
            def _fetch_db(did: str) -> tuple[str, dict]:
                try:
                    db = _notion_request("GET", f"/databases/{did}", token, timeout=10)
                    tit = "".join(t.get("plain_text", "") for t in (db.get("title") or [])).strip()
                    par = db.get("parent") or {}
                    pt = par.get("type", "")
                    pid_owner = par.get(pt, "") if pt in ("page_id", "block_id") else ""
                    return did, {
                        "titulo": tit or "Database",
                        "owner_page_id": pid_owner if pt == "page_id" else "",
                        "owner_block_id": pid_owner if pt == "block_id" else "",
                    }
                except Exception:
                    return did, {"titulo": "Database", "owner_page_id": "", "owner_block_id": ""}

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(faltantes))) as ex:
                for did, info in ex.map(_fetch_db, faltantes[:40]):
                    db_info[did] = info

    # Resolve pais `block_id` (ex.: páginas ou databases dentro de colunas, toggles ou callouts)
    block_ids_para_resolver: set[str] = {
        p["parent_id"] for p in paginas if p["parent_type"] == "block_id" and p["parent_id"]
    }
    for info in db_info.values():
        obid = info.get("owner_block_id", "")
        if obid:
            block_ids_para_resolver.add(obid)

    block_to_page: dict[str, str] = {}
    if block_ids_para_resolver and resolver_databases:
        for bid_init in list(block_ids_para_resolver)[:40]:
            if bid_init in block_to_page:
                continue
            caminho: list[str] = []
            atual_bid = bid_init
            owner_page = ""
            for _ in range(4):
                if atual_bid in block_to_page:
                    owner_page = block_to_page[atual_bid]
                    break
                caminho.append(atual_bid)
                try:
                    blk = _notion_request("GET", f"/blocks/{formatar_id_notion(atual_bid)}", token, timeout=8)
                except Exception:
                    break
                par = blk.get("parent") or {}
                pt = par.get("type", "")
                if pt == "page_id":
                    owner_page = par.get("page_id", "")
                    break
                elif pt == "block_id" and par.get("block_id"):
                    atual_bid = par["block_id"]
                else:
                    break
            for cb in caminho:
                block_to_page[cb] = owner_page

    for p in paginas:
        pt = p["parent_type"]
        pid = p["parent_id"]
        if pt == "page_id" and pid in id_para_titulo:
            p["pasta"] = id_para_titulo[pid]
            p["parent_page_efetivo"] = pid
        elif pt == "database_id" and pid in db_info:
            info = db_info[pid]
            owner = info.get("owner_page_id") or block_to_page.get(info.get("owner_block_id", ""), "")
            p["parent_page_efetivo"] = owner or pid
            p["pasta"] = id_para_titulo.get(owner) or info.get("titulo") or "Database"
        elif pt == "block_id" and pid in block_to_page and block_to_page[pid]:
            owner = block_to_page[pid]
            p["parent_page_efetivo"] = owner
            p["pasta"] = id_para_titulo.get(owner) or "Outras Páginas"
        elif pt == "workspace":
            p["pasta"] = "Raiz do Workspace"
        else:
            p["pasta"] = "Outras Páginas"

    with _NOTION_CACHE_LOCK:
        _NOTION_LIST_CACHE[cache_key] = (time.monotonic(), list(paginas))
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
    Usa primeiro a árvore já em memória (0 ms); se vazia, consulta diretamente os blocos filhos
    (com paginação e suporte a colunas/toggles) e eventuais databases embutidas dentro da página da Área.
    """
    em_memoria = filhos_por_id.get(area_id, [])
    if em_memoria:
        return sorted(em_memoria, key=lambda x: chave_ordenacao_natural(x["titulo"]))

    # Fallback direto via API (para child_page ou child_database que não vieram no search)
    encontradas: list[dict] = []
    vistos: set[str] = set()

    def _coletar_blocos(block_id: str, prof: int = 0) -> None:
        if prof > 2:
            return
        pid = formatar_id_notion(block_id)
        cursor = None
        while True:
            qs = f"?page_size=100{f'&start_cursor={cursor}' if cursor else ''}"
            res = _notion_request("GET", f"/blocks/{pid}/children{qs}", token, timeout=12)
            for blk in res.get("results", []):
                bt = blk.get("type", "")
                if bt == "child_page":
                    bid_c = blk.get("id", "")
                    if bid_c and bid_c not in vistos:
                        vistos.add(bid_c)
                        encontradas.append({
                            "id": bid_c,
                            "titulo": (blk.get("child_page") or {}).get("title", "Aula"),
                            "icone": "📄",
                            "url": "",
                            "last_edited_time": (blk.get("last_edited_time") or "")[:10],
                            "pasta": "",
                        })
                elif bt == "child_database":
                    try:
                        q_cursor = None
                        while True:
                            qbody: dict[str, Any] = {"page_size": 100}
                            if q_cursor:
                                qbody["start_cursor"] = q_cursor
                            qres = _notion_request("POST", f"/databases/{blk['id']}/query", token, body=qbody, timeout=12)
                            for item in qres.get("results", []):
                                if item.get("archived") or item.get("in_trash"):
                                    continue
                                iid = item.get("id", "")
                                if iid and iid not in vistos:
                                    vistos.add(iid)
                                    tit, _ = _extrair_titulo_e_prop_pagina(item)
                                    encontradas.append({
                                        "id": iid,
                                        "titulo": tit,
                                        "icone": _extrair_icone_pagina(item),
                                        "url": item.get("url", ""),
                                        "last_edited_time": (item.get("last_edited_time") or "")[:10],
                                        "pasta": "",
                                    })
                            if not qres.get("has_more") or not qres.get("next_cursor"):
                                break
                            q_cursor = qres["next_cursor"]
                    except Exception:
                        pass
                elif blk.get("has_children") and bt in ("column_list", "column", "toggle", "callout", "synced_block"):
                    _coletar_blocos(blk["id"], prof + 1)
            if not res.get("has_more") or not res.get("next_cursor"):
                break
            cursor = res["next_cursor"]

    try:
        _coletar_blocos(area_id, 0)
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


def ler_blocos_recursivo(
    token: str,
    block_id: str,
    profundidade: int = 0,
    max_prof: int = 3,
    deadline_ts: float | None = None,
) -> list[dict]:
    """
    Lê toda a árvore de blocos da página usando um ÚNICO pool paralelo global (BFS por nível),
    sem criar ThreadPoolExecutor aninhado — 3x a 5x mais rápido em páginas longas do MEDCURSO.
    """
    if deadline_ts is not None and time.monotonic() >= deadline_ts:
        return []

    def _fetch_children(bid_raw: str) -> list[dict]:
        bid = formatar_id_notion(bid_raw)
        out: list[dict] = []
        cursor = None
        while True:
            if deadline_ts is not None and time.monotonic() >= deadline_ts:
                break
            qs = f"?page_size=100{f'&start_cursor={cursor}' if cursor else ''}"
            res = _notion_request("GET", f"/blocks/{bid}/children{qs}", token, timeout=14)
            out.extend(res.get("results", []))
            if not res.get("has_more") or not res.get("next_cursor"):
                break
            cursor = res["next_cursor"]
        return out

    raiz = _fetch_children(block_id)
    nivel_atual = raiz

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for prof in range(profundidade, max_prof):
            if deadline_ts is not None and time.monotonic() >= deadline_ts:
                break
            para_expandir = [
                blk for blk in nivel_atual
                if blk.get("has_children") and blk.get("type", "") in _TIPOS_COM_FILHOS_LEITURA
            ]
            if deadline_ts is not None:
                para_expandir = para_expandir[:24]
            if not para_expandir:
                break

            futs = {ex.submit(_fetch_children, blk["id"]): blk for blk in para_expandir}
            proximo_nivel: list[dict] = []
            for fut in concurrent.futures.as_completed(futs):
                blk = futs[fut]
                try:
                    filhos = fut.result()
                except Exception:
                    filhos = []
                blk["_children"] = filhos
                proximo_nivel.extend(filhos)
            nivel_atual = proximo_nivel

    return raiz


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


def extrair_imagens_dos_blocos(blocos: list[dict]) -> list[dict]:
    """Cataloga todas as imagens com IDs estáveis (IMG_1, IMG_2...) e anota `_img_id` nos blocos."""
    imagens: list[dict] = []
    secao_atual = ["Introdução"]

    def _walk(lista: list[dict]):
        for b in lista or []:
            bt = b.get("type", "")
            if bt in ("heading_1", "heading_2", "heading_3"):
                rich = (b.get(bt) or {}).get("rich_text", [])
                tit = "".join(r.get("plain_text", "") for r in rich).strip()
                if tit:
                    secao_atual[0] = tit
            elif bt == "image":
                bdata = b.get("image") or {}
                img_kind = bdata.get("type", "")
                url = (bdata.get("external") or {}).get("url") or (bdata.get("file") or {}).get("url") or ""
                if url:
                    img_id = f"IMG_{len(imagens) + 1}"
                    b["_img_id"] = img_id
                    cap = "".join(r.get("plain_text", "") for r in (bdata.get("caption") or [])).strip()
                    imagens.append({
                        "id": img_id,
                        "block_id": b.get("id", ""),
                        "url": url,
                        "kind": img_kind or ("file" if ("amazonaws.com" in url or "notion-static" in url) else "external"),
                        "caption": cap,
                        "secao_titulo": secao_atual[0],
                    })
            if b.get("_children"):
                _walk(b["_children"])

    _walk(blocos)
    return imagens


def baixar_imagem_bytes(url: str, timeout: int = 7, max_bytes: int = 4_500_000) -> tuple[bytes, str] | None:
    """Baixa bytes de uma imagem do Notion/web com validação de tipo MIME e teto de tamanho."""
    if not url or not url.startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ResidenciaOS/2.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            data = resp.read(max_bytes + 1)
            if not data or len(data) > max_bytes:
                return None
            if ctype not in ("image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"):
                guess, _ = mimetypes.guess_type(url.split("?")[0])
                ctype = (guess or "image/png").lower()
            if ctype == "image/jpg":
                ctype = "image/jpeg"
            if not ctype.startswith("image/"):
                ctype = "image/png"
            return data, ctype
    except Exception:
        return None


def preparar_cache_imagens_notion(
    imagens: list[dict],
    cache: dict[str, tuple[bytes, str]],
    max_imgs: int = 8,
    timeout_each: int = 6,
) -> dict[str, tuple[bytes, str]]:
    """Baixa em paralelo (e guarda em cache) os bytes das imagens originais antes que a URL S3 expire."""
    pendentes = [im for im in (imagens or [])[:max_imgs] if im.get("id") and im["id"] not in cache and im.get("url")]
    if not pendentes:
        return cache

    def _fetch(im: dict):
        res = baixar_imagem_bytes(im["url"], timeout=timeout_each)
        if res:
            cache[im["id"]] = res

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(pendentes))) as ex:
        list(ex.map(_fetch, pendentes))
    return cache


def preparar_cache_imagens_notion_async(
    imagens: list[dict],
    cache: dict[str, tuple[bytes, str]],
    max_imgs: int = 6,
    timeout_each: int = 5,
) -> None:
    """Baixa imagens em background (0 ms de bloqueio ao abrir o resumo)."""
    if not imagens:
        return
    threading.Thread(
        target=preparar_cache_imagens_notion,
        args=(list(imagens), cache, max_imgs, timeout_each),
        daemon=True,
    ).start()


def imagem_para_data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _upload_imagem_para_notion(token: str, data: bytes, filename: str, mime: str) -> str:
    """Faz upload nativo de imagem para o workspace do Notion via File Upload API (single_part)."""
    ext = mimetypes.guess_extension(mime) or ".png"
    if ext == ".jpe":
        ext = ".jpg"
    nome_seg = re.sub(r"[^a-zA-Z0-9._-]", "_", filename or f"img{ext}")
    if "." not in nome_seg:
        nome_seg += ext

    criado = _notion_request(
        "POST",
        "/file_uploads",
        token,
        body={"mode": "single_part", "filename": nome_seg[:80], "content_type": mime},
        timeout=15,
    )
    upload_id = criado.get("id", "")
    if not upload_id:
        raise RuntimeError("Notion File Upload não retornou ID.")

    boundary = f"----ResOSUpload{uuid.uuid4().hex}"
    parte_hdr = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{nome_seg[:80]}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8")
    parte_fim = f"\r\n--{boundary}--\r\n".encode("utf-8")
    payload = parte_hdr + data + parte_fim

    url_send = f"{NOTION_API_BASE}/file_uploads/{upload_id}/send"
    headers = {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    }
    _aguardar_slot_notion()
    req = urllib.request.Request(url_send, data=payload, headers=headers, method="POST")
    with _NOTION_SEMAPHORE:
        with urllib.request.urlopen(req, timeout=25) as resp:
            resp.read()
    return upload_id


def extrair_secoes_pagina(blocos: list[dict]) -> list[dict]:
    """Divide uma página longa do Notion em seções pelos headings (H1/H2/H3), preservando imagens por tópico."""
    secoes: list[dict] = []
    atual: dict | None = None
    bloco_buf: list[dict] = []

    def _coletar_img_ids(lista: list[dict]) -> list[str]:
        ids: list[str] = []
        for b in lista or []:
            if b.get("_img_id"):
                ids.append(b["_img_id"])
            if b.get("_children"):
                ids.extend(_coletar_img_ids(b["_children"]))
        return ids

    def _flush():
        if atual is not None:
            atual["markdown"] = blocos_api_para_markdown(bloco_buf)
            atual["qtd_blocos"] = len(bloco_buf)
            atual["imagens_ids"] = _coletar_img_ids(bloco_buf)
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
        elif btype == "image":
            img_id = blk.get("_img_id", "")
            cap = "".join(r.get("plain_text", "") for r in (bdata.get("caption") or [])).strip()
            if img_id:
                linhas.append(f"{indent}[IMAGEM {img_id}{f' — {cap}' if cap else ''}]")
        elif btype == "child_page":
            linhas.append(f"{indent}📄 Subpágina: {bdata.get('title', '')}")
        elif txt:
            linhas.append(f"{indent}{txt}")
            if filhos:
                linhas.append(blocos_api_para_markdown(filhos, nivel + 1))
    return "\n".join(l for l in linhas if l is not None).strip()


def ler_pagina_notion_markdown(
    token: str,
    page_id: str,
    max_prof: int = 3,
    timeout_total_s: float | None = None,
) -> str:
    """Extrai o conteúdo de uma página do Notion (com teto opcional de profundidade e tempo total)."""
    deadline_ts = (time.monotonic() + float(timeout_total_s)) if timeout_total_s else None
    blocos = ler_blocos_recursivo(token, page_id, max_prof=max_prof, deadline_ts=deadline_ts)
    return blocos_api_para_markdown(blocos)


def ler_pagina_notion_completa(token: str, page_id: str, forcar_reload: bool = False) -> dict:
    """Lê metadados e blocos EM PARALELO com cache TTL (10 min) para abertura rápida."""
    pid = formatar_id_notion(page_id)
    cache_key = (token[-12:] if token else "", pid)
    agora = time.monotonic()
    if not forcar_reload:
        with _NOTION_CACHE_LOCK:
            hit = _NOTION_PAGE_CACHE.get(cache_key)
            if hit and (agora - hit[0]) < 600.0:
                return hit[1]

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        f_meta = ex.submit(obter_metadados_pagina, token, pid)
        f_blocos = ex.submit(ler_blocos_recursivo, token, pid)
        meta = f_meta.result()
        blocos = f_blocos.result()

    imagens = extrair_imagens_dos_blocos(blocos)
    md = blocos_api_para_markdown(blocos)
    subpaginas = extrair_subpaginas_dos_blocos(blocos)
    secoes = extrair_secoes_pagina(blocos)
    res = {
        "meta": meta,
        "blocos": blocos,
        "markdown": md,
        "subpaginas": subpaginas,
        "secoes": secoes,
        "imagens": imagens,
        "imagens_mapa": {im["id"]: im for im in imagens},
    }
    with _NOTION_CACHE_LOCK:
        if len(_NOTION_PAGE_CACHE) >= 40:
            mais_antiga = min(_NOTION_PAGE_CACHE.items(), key=lambda kv: kv[1][0])[0]
            _NOTION_PAGE_CACHE.pop(mais_antiga, None)
        _NOTION_PAGE_CACHE[cache_key] = (time.monotonic(), res)
    return res


# ========================
# RENDERIZAÇÃO HTML FIEL AO NOTION (CLARO & ESCURO)
# ========================
def _notion_css_base(modo_escuro: bool) -> str:
    bg = "#0F172A" if modo_escuro else "#FFFFFF"
    fg = "#E2E8F0" if modo_escuro else "#2F2E2B"
    muted = "#94A3B8" if modo_escuro else "rgba(55, 53, 47, 0.62)"
    border = "#283548" if modo_escuro else "rgba(55, 53, 47, 0.11)"
    tbl_hdr = "#1E293B" if modo_escuro else "#F7F6F3"
    code_bg = "rgba(148, 163, 184, 0.18)" if modo_escuro else "rgba(135, 131, 120, 0.14)"
    red_hl = "#F87171" if modo_escuro else "#D44C47"
    green_hl = "#34D399" if modo_escuro else "#2E7D32"
    blue_hl = "#60A5FA" if modo_escuro else "#1D6FA5"
    shadow = "0 10px 30px rgba(2, 6, 23, 0.35)" if modo_escuro else "0 4px 20px rgba(15, 23, 42, 0.05)"
    css = f"""<style>
.notion-page {{font-family:'Plus Jakarta Sans',ui-sans-serif,-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,sans-serif;background:{bg};color:{fg};border:1px solid {border};border-radius:16px;padding:1.85rem 2.15rem;line-height:1.6;font-size:0.96rem;box-shadow:{shadow};}}
.notion-header {{display:flex;align-items:center;gap:0.8rem;margin-bottom:1.1rem;padding-bottom:0.8rem;border-bottom:1px solid {border};}}
.notion-page-icon {{font-size:2.35rem;line-height:1;}}
.notion-page-title {{font-size:1.72rem !important;font-weight:800 !important;letter-spacing:-0.025em;margin:0 !important;color:{fg} !important;line-height:1.2;}}
.notion-toc {{margin:0.8rem 0 1.35rem 0;padding:0.85rem 1.05rem;border-radius:12px;border:1px solid {border};background:{"rgba(148,163,184,0.06)" if modo_escuro else "rgba(55,53,47,0.028)"};}}
.notion-toc-title {{font-size:0.74rem;font-weight:800;text-transform:uppercase;letter-spacing:0.07em;color:{muted};margin-bottom:0.45rem;}}
.notion-toc-item {{display:block;font-size:0.86rem;padding:2.5px 0;color:{muted};text-decoration:none;transition:color 0.12s ease;}}
.notion-toc-item:hover {{color:{fg};}}
.notion-toc-1 {{font-weight:700;margin-left:0;color:{fg};}}
.notion-toc-2 {{margin-left:1.1rem;}}
.notion-toc-3 {{margin-left:2.1rem;font-size:0.82rem;}}
.notion-h1 {{font-size:1.36rem;font-weight:800;margin:1.5rem 0 0.7rem 0;padding:0.5rem 0.85rem;border-radius:10px;line-height:1.25;letter-spacing:-0.015em;}}
.notion-h2 {{font-size:1.16rem;font-weight:750;margin:1.25rem 0 0.55rem 0;padding:0.4rem 0.75rem;border-radius:9px;line-height:1.25;}}
.notion-h3 {{font-size:1.04rem;font-weight:700;margin:1.05rem 0 0.45rem 0;padding:0.15rem 0.25rem;border-radius:6px;line-height:1.3;}}
.notion-callout {{display:flex;gap:0.75rem;border-radius:12px;padding:0.9rem 1.05rem;margin:0.65rem 0;border:1px solid {border};align-items:flex-start;}}
.notion-callout-icon {{font-size:1.3rem;line-height:1.35;flex-shrink:0;}}
.notion-callout-body {{flex:1;min-width:0;}}
.notion-callout-title {{font-weight:750;margin-bottom:0.28rem;font-size:0.97rem;}}
.notion-cols {{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:0.9rem;margin:0.75rem 0;align-items:stretch;}}
.notion-col > .notion-callout {{height:100%;margin:0;}}
.notion-ul, .notion-ol {{margin:0.25rem 0 0.25rem 1.25rem;padding:0;}}
.notion-ul li, .notion-ol li {{margin:0.26rem 0;}}
.notion-table-wrap {{overflow-x:auto;margin:0.85rem 0;border-radius:10px;border:1px solid {border};}}
.notion-table {{width:100%;border-collapse:collapse;font-size:0.89rem;}}
.notion-table th, .notion-table td {{border:1px solid {border};padding:0.55rem 0.75rem;text-align:left;vertical-align:top;}}
.notion-table thead th {{background:{tbl_hdr};font-weight:750;font-size:0.84rem;letter-spacing:0.01em;}}
.notion-hr {{border:none;border-top:1px solid {border};margin:1.35rem 0;}}
.notion-toggle {{border:1px solid {border};border-radius:10px;padding:0.6rem 0.9rem;margin:0.55rem 0;}}
.notion-toggle summary {{cursor:pointer;font-weight:700;}}
.notion-code {{background:{code_bg};padding:0.12rem 0.4rem;border-radius:5px;font-family:'JetBrains Mono',monospace;font-size:0.85em;}}
.hl-red {{color:{red_hl};font-weight:750;}}
.hl-green {{color:{green_hl};font-weight:750;}}
.hl-blue {{color:{blue_hl};font-weight:750;}}
.notion-todo {{list-style:none;margin-left:0;padding-left:0;}}
.notion-todo li {{margin:0.32rem 0;}}
.notion-figure {{margin:0.9rem auto;text-align:center;padding:0.65rem;border:1px solid {border};border-radius:12px;background:{"rgba(148,163,184,0.06)" if modo_escuro else "#FAFAFA"};max-width:680px;}}
.notion-figure img {{max-width:100%;max-height:420px;object-fit:contain;border-radius:8px;display:block;margin:0 auto;}}
.notion-figcaption {{font-size:0.82rem;color:{muted};margin-top:0.45rem;font-style:italic;}}
@media (max-width:768px) {{.notion-page {{padding:1.1rem 1rem;border-radius:12px;}} .notion-cols {{grid-template-columns:1fr;}}}}
</style>"""
    return css


def _cor_css(cor: str | None, modo_escuro: bool) -> tuple[str, str]:
    mapa = NOTION_CSS_COLORS_DARK if modo_escuro else NOTION_CSS_COLORS_LIGHT
    c = (cor or "default").strip().lower()
    return mapa.get(c, mapa["default"])


def _inline_texto_para_html(texto: str) -> str:
    """Converte **negrito**, *itálico*, `código`, !!vermelho!!, @@verde:...@@ e @@azul:...@@ em HTML seguro (zero LaTeX)."""
    limpo = ai_engine._normalizar_unicode_clinico(str(texto or ""))
    s = html.escape(limpo)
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


def _render_bloco_doc_html(
    blk: dict,
    modo_escuro: bool,
    imagens_mapa: dict | None = None,
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
) -> str:
    if not isinstance(blk, dict):
        return ""
    tipo = (blk.get("tipo") or "paragrafo").lower()
    cor = blk.get("cor", "default")
    fg, bg = _cor_css(cor, modo_escuro)

    if tipo == "imagem":
        img_id = str(blk.get("img_id") or "").strip()
        info_im = (imagens_mapa or {}).get(img_id, {}) if img_id else {}
        src = ""
        if img_id and imagens_bytes_cache and img_id in imagens_bytes_cache:
            b_data, b_mime = imagens_bytes_cache[img_id]
            src = imagem_para_data_uri(b_data, b_mime)
        if not src:
            src = str(blk.get("url") or info_im.get("url") or "").strip()
        cap = str(blk.get("caption") or info_im.get("caption") or "").strip()
        if not src:
            return f'<div class="notion-figure"><div class="notion-figcaption">🖼️ {html.escape(cap or img_id or "Imagem")}</div></div>'
        cap_html = f'<figcaption class="notion-figcaption">{_inline_texto_para_html(cap)}</figcaption>' if cap else ""
        return f'<figure class="notion-figure"><img src="{html.escape(src)}" alt="{html.escape(cap or img_id)}"/>{cap_html}</figure>'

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
        esq = _render_bloco_doc_html(blk.get("esquerda", {}), modo_escuro, imagens_mapa, imagens_bytes_cache)
        dir_ = _render_bloco_doc_html(blk.get("direita", {}), modo_escuro, imagens_mapa, imagens_bytes_cache)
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


def notion_doc_para_html(
    doc: dict,
    modo_escuro: bool = False,
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
    selectable: bool = False,
    trecho_label: str = "",
    comment_label: str = "",
) -> str:
    """Renderiza um documento estruturado notion_doc no estilo visual fiel ao Notion (com imagens e seleção por mouse)."""
    titulo = html.escape(str(doc.get("titulo") or "Resumo Notion"))
    icone = html.escape(str(doc.get("icone") or "🩺"))
    legenda = doc.get("legenda", "")
    blocos = doc.get("blocos", []) or []
    imagens_mapa = doc.get("imagens_mapa") or {}

    sel_cls = " res-selectable-notion" if selectable else ""
    sel_attrs = (
        f' data-trecho-label="{html.escape(trecho_label)}" data-comment-label="{html.escape(comment_label)}"'
        if selectable
        else ""
    )
    partes = [_notion_css_base(modo_escuro), f'<div class="notion-page{sel_cls}"{sel_attrs}>']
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
        partes.append(_render_bloco_doc_html(blk, modo_escuro, imagens_mapa, imagens_bytes_cache))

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
        elif t == "imagem":
            cap = str(blk.get("caption") or blk.get("img_id") or "Imagem").strip()
            url = str(blk.get("url") or (doc.get("imagens_mapa") or {}).get(blk.get("img_id", ""), {}).get("url") or "").strip()
            if url:
                linhas.append(f"\n![{cap}]({url})")
            else:
                linhas.append(f"\n> 🖼️ {cap}")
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
    md = re.sub(r"!!(.*?)!!", lambda m: f"**{m.group(1).replace('**', '').strip()}**", md)
    md = re.sub(r"\*{3,}", "**", md)
    md = re.sub(r"@@(?:verde|azul):(.+?)@@", r"**\1**", md)
    md = (
        md.replace("$\\gt$", ">").replace("$\\lt$", "<")
        .replace("$\\ge$", "≥").replace("$\\le$", "≤")
        .replace("$≥$", "≥").replace("$≤$", "≤")
        .replace("$<$", "<").replace("$>$", ">")
    )
    return md.strip()


def _rich_text_chunks(texto: str, default_color: str = "default") -> list[dict]:
    """
    Converte texto com **negrito**, *itálico*, `código`, !!vermelho!!, @@verde:...@@ e @@azul:...@@
    em array rich_text válido para a API do Notion (dividindo trechos longos sem truncar).
    """
    raw = str(texto or "")
    if not raw.strip():
        return [{"type": "text", "text": {"content": " "}}]

    padrao = re.compile(r"(!!.+?!!|@@verde:.+?@@|@@azul:.+?@@|\*\*[^*]+\*\*|(?<!\*)\*[^*\n]+?\*(?!\*)|`[^`]+`)")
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
            content = p[2:-2].replace("**", "").strip()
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
        elif p.startswith("*") and p.endswith("*") and not p.startswith("**") and len(p) > 2:
            content = p[1:-1]
            ann["italic"] = True
        elif p.startswith("`") and p.endswith("`") and len(p) > 2:
            content = p[1:-1]
            ann["code"] = True

        for idx_s in range(0, len(content), 1900):
            pedaco = content[idx_s : idx_s + 1900]
            if not pedaco:
                continue
            obj: dict[str, Any] = {"type": "text", "text": {"content": pedaco}}
            if ann:
                obj["annotations"] = dict(ann)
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
    icone = _sanitizar_emoji_notion(blk.get("icone"), "💡")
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


def _doc_bloco_para_api_items(blk: dict, imagens_mapa: dict | None = None) -> list[dict]:
    """Retorna lista de instruções de upload (block, columns ou image)."""
    if not isinstance(blk, dict):
        return []
    tipo = (blk.get("tipo") or "paragrafo").lower()

    if tipo == "imagem":
        img_id = str(blk.get("img_id") or "").strip()
        info_im = (imagens_mapa or {}).get(img_id, {}) if img_id else {}
        url = str(blk.get("url") or info_im.get("url") or "").strip()
        cap = str(blk.get("caption") or info_im.get("caption") or "").strip()
        img_kind = str(blk.get("kind") or info_im.get("kind") or "external").strip()
        if img_id or url:
            return [{
                "kind": "image",
                "img_id": img_id,
                "url": url,
                "caption": cap,
                "img_kind": img_kind,
            }]
        return []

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
    imagens_mapa = doc.get("imagens_mapa") or {}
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
        itens.extend(_doc_bloco_para_api_items(b, imagens_mapa=imagens_mapa))
    return itens


def _resolver_bloco_imagem_api(
    token: str,
    it: dict,
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
) -> dict:
    """Converte um item de imagem em bloco nativo do Notion (external ou file_upload permanente)."""
    img_id = str(it.get("img_id") or "").strip()
    url = str(it.get("url") or "").strip()
    cap = str(it.get("caption") or "").strip()
    img_kind = str(it.get("img_kind") or "external").strip()
    cap_rt = _rich_text_chunks(cap) if cap else []

    eh_s3_temp = ("amazonaws.com" in url) or ("notion-static.com" in url) or (img_kind in ("file", "local"))
    if not eh_s3_temp and url.startswith(("http://", "https://")):
        img_obj: dict[str, Any] = {"type": "external", "external": {"url": url}}
        if cap_rt:
            img_obj["caption"] = cap_rt
        return {"object": "block", "type": "image", "image": img_obj}

    dados_img = (imagens_bytes_cache or {}).get(img_id) if img_id else None
    if not dados_img and url:
        dados_img = baixar_imagem_bytes(url, timeout=8)
    if dados_img:
        try:
            b_data, b_mime = dados_img
            up_id = _upload_imagem_para_notion(token, b_data, f"{img_id or 'imagem'}.png", b_mime)
            img_obj = {"type": "file_upload", "file_upload": {"id": up_id}}
            if cap_rt:
                img_obj["caption"] = cap_rt
            return {"object": "block", "type": "image", "image": img_obj}
        except Exception:
            pass

    fallback_blk, _ = _callout_para_bloco_api(
        {"icone": "🖼️", "cor": "gray_background", "titulo": "Imagem clínica", "texto": cap or img_id or "Consulte imagem na página original"},
        inline_children=True,
    )
    return fallback_blk


def _enviar_itens_para_parent(
    token: str,
    parent_block_id: str,
    itens: list[dict],
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
):
    """Envia lotes de blocos à API do Notion, com upload permanente de imagens e 2º passe para column_list."""
    pid = formatar_id_notion(parent_block_id)
    lote_tamanho = 80
    for i in range(0, len(itens), lote_tamanho):
        sub_itens = itens[i : i + lote_tamanho]
        payload_blocks = [
            _resolver_bloco_imagem_api(token, it, imagens_bytes_cache=imagens_bytes_cache)
            if it["kind"] == "image"
            else it["block"]
            for it in sub_itens
        ]
        resp = _notion_request("PATCH", f"/blocks/{pid}/children", token, body={"children": payload_blocks}, timeout=25)
        criados = resp.get("results", [])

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
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
) -> tuple[str, str]:
    """Cria uma página nova no padrão ouro dentro da página-mãe ou database escolhido no Notion."""
    pid = formatar_id_notion(parent_page_id)
    titulo = str(doc.get("titulo") or "Resumo Residência OS")[:180]
    icone = _sanitizar_emoji_notion(doc.get("icone"), "🩺")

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
        _enviar_itens_para_parent(token, new_page_id, itens, imagens_bytes_cache=imagens_bytes_cache)
    return new_page_id, page.get("url", "")


def publicar_copia_alterada_notion(
    token: str,
    page_id_original: str,
    doc: dict,
    parent_fallback_id: str = "",
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
) -> tuple[str, str]:
    """SEMPRE cria uma nova página cópia da página original preservando a original intacta."""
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
            token, pid, doc_copia, parent_type="database_id", title_prop_name=meta.get("title_prop") or "title", imagens_bytes_cache=imagens_bytes_cache
        )
    if ptype == "page_id" and pid:
        return publicar_notion_doc_nova_pagina(token, pid, doc_copia, parent_type="page_id", imagens_bytes_cache=imagens_bytes_cache)
    if parent_fallback_id.strip():
        return publicar_notion_doc_nova_pagina(token, parent_fallback_id, doc_copia, parent_type="page_id", imagens_bytes_cache=imagens_bytes_cache)
    return publicar_notion_doc_nova_pagina(token, page_id_original, doc_copia, parent_type="page_id", imagens_bytes_cache=imagens_bytes_cache)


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
# NOTION STUDIO V2 — ENGINE DE STREAMING EM TEMPO REAL (DSL NOTION-MARKDOWN PRO)
# 45% menos tokens que JSON bruto, 2x mais rápido, 100% imune a JSON truncado e renderizado AO VIVO!
# ========================
PERFIS_RESUMO_NOTION: dict[str, dict[str, str]] = {
    "padrao_ouro": {
        "label": "📘 Padrão Ouro Completo (Estudo & Revisão)",
        "instrucao": (
            "Crie um resumo médico COMPLETO, didático e visualmente impecável no Padrão Ouro: "
            "Definição & Fisiopatologia-chave → Classificações/Escores em TABELA colorida → "
            "Quadro Clínico (Típico vs Atípico em COLUNAS quando aplicável) → Investigação & Exame Padrão-Ouro (roxo) → "
            "Algoritmo de Conduta & Doses de 1ª Linha vs Contraindicações/Pegadinhas em COLUNAS → "
            "Checklist rápido de revisão de véspera."
        ),
    },
    "express": {
        "label": "⚡ Revisão Express (Véspera • 2 min)",
        "instrucao": (
            "Crie uma ficha cirúrgica ULTRA-CONCISA para revisão de véspera em 2 minutos: "
            "apenas valores de corte, critérios diagnósticos essenciais, 1 tabela decisória central, "
            "condutas de 1ª linha vs contraindicações lado a lado, Top 5 Pegadinhas 🎯 e 3 itens de checklist. "
            "Máxima densidade clínica com zero prolixidade."
        ),
    },
    "profundo": {
        "label": "🔬 Profundo & Diretrizes (Doses + Divergências)",
        "instrucao": (
            "Crie um resumo médico APROFUNDADO nível R1/USP/ENARE: inclua fisiopatologia explicada, "
            "todas as classificações e escores em tabelas coloridas, posologias e doses exatas de 1ª e 2ª linha, "
            "condutas em populações especiais (gestante, DRC, idoso, pediatria quando aplicável), "
            "divergências entre diretrizes brasileiras e internacionais (ex.: MS vs FEBRASGO, SBC vs AHA, KDIGO, ATLS), "
            "pegadinhas clássicas de banca 🎯 e checklist final."
        ),
    },
}

REFINAMENTOS_RAPIDOS_NOTION: list[tuple[str, str]] = [
    ("📊 + Tabelas comparativas", "Converta classificações, diferenciais ou condutas por cenário em tabelas coloridas mais claras e escaneáveis."),
    ("🎯 + Pegadinhas de prova", "Adicione um bloco focado nas pegadinhas clássicas e distratores mais cobrados em provas USP/ENARE/SUS-SP sobre este tema."),
    ("💊 + Doses & Posologias", "Detalhe posologias, doses de ataque/manutenção, vias de administração e ajustes críticos das drogas de 1ª linha."),
    ("✂️ Mais conciso", "Deixe o resumo 30% mais telegráfico e escaneável (máximo 1–2 linhas por bullet), sem perder nenhum valor de corte ou dose."),
    ("✅ + Checklist véspera", "Adicione ao final um checklist objetivo de 5 pontos de ouro para revisão na véspera da prova."),
]

PROMPT_SISTEMA_NOTION_OURO = """PAPEL: Você é um Preceptor Sênior de Residência Médica (USP, UNIFESP, SUS-SP, ENARE).
SEU OBJETIVO NÃO É RESUMIR NEM ENXUGAR AS ANOTAÇÕES DO ALUNO.
Seu objetivo é:
1. PRESERVAR 100% de TODOS os subtópicos, critérios, exceções, mnemônicos, síndromes associadas e observações clínicas do texto original (NUNCA apagar um subtópico inteiro como Manifestações Cutâneas, Síndrome de Evans, Capilaroscopia ou Tratamento).
2. COMPLEMENTAR ATIVAMENTE AS LACUNAS DE CONTEÚDO: se o texto original estiver incompleto em fisiopatologia, exame padrão-ouro, critérios diagnósticos, doses-chave, tratamento de manutenção ou manejo por órgão-alvo, VOCÊ DEVE ADICIONAR o conteúdo técnico que falta para o material ficar completo para provas de Residência.
3. TRATAMENTO COMPLETO OBRIGATÓRIO EM TODA DOENÇA: toda doença deve terminar com um bloco estruturado contendo:
   - Terapia Base & Manutenção Contínua (metas, tempo, monitorização de toxicidade);
   - Estratificação por Gravidade ou Órgão-Alvo (leve/moderada/grave ou órgão a órgão);
   - Indução vs. Manutenção (1ª e 2ª linha com posologias clássicas de prova);
   - Contraindicações Absolutas em !!...!! explicando o PORQUÊ fisiopatológico.
4. ZERO LATEX: NUNCA use `$`, `\\gt`, `\\lt`, `\\ge`, `\\le`. Use sempre símbolos Unicode puros: `>`, `<`, `≥`, `≤`, `→`.
5. ZERO TEXTÃO: escreva em bullets objetivos de 1 a 2 linhas, tabelas comparativas e callouts visuais. Conteúdo denso e completo, mas escaneável.
6. Use emojis variados nos títulos `#` (NUNCA repita `🚨` em todos os `#`).

1. IDIOMA, RIGOR CLÍNICO E ANTI-ALUCINAÇÃO (INEGOCIÁVEIS):
- Escreva 100% em **Português Brasileiro médico**, com terminologia exata das provas de Residência e diretrizes brasileiras e internacionais atualizadas (Ministério da Saúde, SBC, SBPT, KDIGO, ATLS 10ª ed., ACLS/PALS, FEBRASGO, SBP, SBD, AMB, Surviving Sepsis).
- NUNCA invente doses, valores de corte, escores, critérios, epônimos ou nomes de estudos.
- Use sempre unidades brasileiras (mg/dL, mEq/L, mmHg, mL/min/1,73m², UI/L, g/dL) e símbolos Unicode puros (`≥`, `≤`, `→`, `±`, `×`, `μ`, `α`, `β`, `Δ`).
- PROIBIDO LATEX (`$...$`, `\\le`, `\\ge`, `\\rightarrow`).
- Quando houver divergência conhecida cobrada em prova (ex.: MS vs FEBRASGO no rastreamento de mama; SBC vs AHA em alvos pressóricos), explicite de forma telegráfica qual referência adota cada conduta.

2. ARQUITETURA VISUAL OURO (ESCANEÁVEL EM 2 SEGUNDOS, ZERO TEXTÃO):
- Proibido parágrafos corridos longos (máximo 2 linhas por item/frase).
- Use **negrito** em valores de corte, fármacos de 1ª linha e prazos.
- Use `!!TEXTO CRÍTICO!!` para alertas vermelhos de proibição/perigo (ex.: `!!NUNCA usar Nitrato no IAM de VD!!`).
- Use `@@verde:texto@@` e `@@azul:texto@@` para destaques pontuais quando agregarem leitura rápida.
- Use a paleta semântica do Notion:
  * `blue_background`: Definição (🧱), Exame físico (🩺), Fisiopatologia (🔬), Farmacologia (💊).
  * `yellow_background`: Quadro clínico típico (💥), Apresentações atípicas (🤫), Investigação (🔎).
  * `green_background`: 1ª linha / Reduz mortalidade (✅), Suporte clínico (💧), Medidas não-farmacológicas (🏃).
  * `red_background`: Emergência / Alerta crítico (🚨), Contraindicações absolutas (🚫), Cirurgia/Invasivo (🔪), Tempo-alvo (⏱️).
  * `purple_background`: Padrão-ouro / Exame-chave (🧪), Padrões clássicos de prova (🎯).
  * `orange_background`: Gravidade / Conduta intermediária (⚠️).
  * `pink_background`: Diagnóstico diferencial marcante (💔).
  * `gray_background`: Conduta secundária / Fact-check (⚠️).
- **PADRÃO OURO DE TRATAMENTO & MANUTENÇÃO (OBRIGATÓRIO EM TODA DOENÇA):**
  Nunca liste apenas complicações soltas! Toda seção de tratamento deve explicar a lógica clínica completa para provas de Residência em 4 camadas claras (usando callouts, colunas ou tabela):
  1. **Terapia Base & Manutenção Contínua:** o que todo paciente recebe, metas terapêuticas (ex.: INR, alvos), tempo de uso e monitorização obrigatória (ex.: fundo de olho anual na hidroxicloroquina).
  2. **Estratificação por Gravidade ou Órgão-Alvo:** diferenciar claramente conduta em formas leves, moderadas e graves (ou por órgão acometido: pele, rim, pulmão, SNC, TGI, vascular).
  3. **Indução vs. Manutenção & Esquemas de 1ª/2ª Linha:** especificar o que é usado na fase aguda/ataque (ex.: pulsoterapia, ciclofosfamida, HNF+varfarina) vs. o que fica na manutenção crônica (ex.: micofenolato, azatioprina, varfarina isolada, metotrexato), incluindo principais toxicidades cobradas em prova.
  4. **Proibições Absolutas & Raciocínio Fisiopatológico (`!!...!!` + `🎯`):** explicar o PORQUÊ clínico das contraindicações e armadilhas (ex.: por que manter IECA na crise renal esclerodérmica mesmo com leve subida de creatinina; por que corticoide é proscrito na crise renal; por que evitar DOACs na SAAF de alto risco).

3. FORMATO DE SAÍDA OBRIGATÓRIO — NOTION-MARKDOWN PRO (RÁPIDO, LIMPO, ZERO JSON):
Responda EXCLUSIVAMENTE no formato abaixo (sem blocos ```markdown ao redor, sem texto conversacional antes ou depois):

@META icone=🫀 | titulo=Título Curto e Direto da Página
@LEGENDA ⚠️ = ponto revisado • 🎯 = pegadinha de prova • Verde = 1ª linha / reduz mortalidade • !!Vermelho!! = contraindicação absoluta

# [red_background] 🚨 GRANDE PILAR DO TEMA (H1 colorido)
## [blue_background] 🔷 SUBDIVISÃO IMPORTANTE (H2 colorido)
### [red] ⏱️ Subtópico padronizado (H3 texto colorido: blue, red, green, purple, orange)

:::callout icon=🧱 color=blue_background title="Definição & Critérios"
- Item principal com **valor de corte ≥ X**.
- **Subgrupo:**
  - Subitem 1 telegráfico
  - Subitem 2 telegráfico
:::

:::colunas
:::esquerda icon=✅ color=green_background title="Reduzem Mortalidade (1ª Linha)"
- **Droga A:** dose e indicação
- **Droga B:** dose e indicação
:::
:::direita icon=🚫 color=red_background title="Contraindicações & Pegadinhas 🎯"
- !!NUNCA fazer X na situação Y!!
- 🎯 **Pegadinha:** exceção clássica de prova
:::
:::

| Cenário | Conduta de Escolha | Ponto-Chave / Meta |
|---|---|---|
| [green_background] **Cenário 1** | Conduta A | Meta **≤ 90 min** |
| [yellow_background] **Cenário 2** | Conduta B | Atenção ao detalhe |
| [red_background] **Cenário Grave** | Conduta C | !!Alerta vermelho!! |

:::toggle title="🔬 Detalhes de Fisiopatologia / Doses Extras" color=default
- Detalhe complementar aprofundado
:::

---

- [ ] Item 1 do checklist de véspera
- [ ] Item 2 do checklist de véspera

4. REGRAS DE OPERAÇÃO POR TIPO DE TAREFA:
- **Criação do zero**: entregue o tema completo conforme o perfil solicitado (Padrão Ouro, Express ou Profundo), incorporando eventuais cards Anki/anotações/PDFs do aluno.
- **Revisão / Melhoria de resumo existente**:
  * PRESERVE 100% das informações clinicamente corretas, doses, observações pessoais válidas e mnemônicos que já estavam no resumo original do aluno.
  * **NUNCA apague silenciosamente uma anotação incorreta ou desatualizada**: corrija com rigor clínico e sinalize explicitamente com `⚠️ (antes: "trecho antigo")` ou crie um callout cinza `⚠️ REVISAR`.
  * Transforme texto corrido em hierarquia colorida, callouts, colunas lado a lado e tabelas comparativas.
- **Refinamento cirúrgico**: aplique EXATAMENTE a modificação solicitada preservando o restante da página intacto.

5. IMAGENS CLÍNICAS DO RESUMO ORIGINAL (PRESERVAÇÃO SELETIVA):
- Quando o material trouxer imagens identificadas como `IMG_1`, `IMG_2`, etc., você pode mantê-las no tópico apropriado usando em uma linha isolada:
  `:::imagem id=IMG_1 caption="Legenda clínica objetiva descrevendo o achado"`
- MANTENHA quando agregar valor visual real para prova (ex.: lesões dermatológicas, RX, TC, RM, USG, ECG, fundoscopia, lâminas, anatomia, algoritmos/diagramas nítidos).
- OMITA imagens decorativas, cabeçalhos genéricos ou prints de texto corrido já convertido em blocos/tabelas.
- NUNCA invente um `id` de imagem que não tenha sido fornecido no prompt.

6. REGRAS SINTÁTICAS RÍGIDAS:
- Cores válidas: `default`, `gray`, `brown`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`, `red` e suas versões `*_background`.
- Sempre feche cada `:::callout`, `:::toggle` e `:::colunas` com `:::` em sua própria linha (`:::imagem ...` ocupa 1 linha e NÃO precisa de `:::`).
- Nas tabelas, coloque o marcador opcional de cor `[cor_background]` no início da 1ª célula de cada linha que merecer destaque semântico.
""".strip()


def _extrair_atributos_diretiva(header: str) -> dict[str, str]:
    """Extrai pares `chave="valor"` ou `chave=valor` de diretivas :::callout / :::esquerda / :::toggle."""
    attrs: dict[str, str] = {}
    for m in re.finditer(r'([a-zA-Z_]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s]+))', header or ""):
        k = m.group(1).lower()
        v = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else (m.group(4) or ""))
        attrs[k] = v.strip()
    for m_cor in re.finditer(
        r"(?<!=)\b(blue_background|orange_background|red_background|green_background|yellow_background|purple_background|pink_background|gray_background)\b",
        header or "",
    ):
        attrs.setdefault("color", m_cor.group(1))
    return attrs


def _parsear_lista_com_subitens(linhas: list[str]) -> tuple[list[Any], str]:
    """Separa texto solto e itens de lista (com 1 nível de subitens indentados)."""
    itens: list[Any] = []
    textos: list[str] = []

    for raw in linhas:
        if not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        s = raw.strip()
        m_bul = re.match(r"^(?:[-•*▸]|\d+[.)])\s+(.+)$", s)
        if m_bul:
            conteudo = ai_engine._normalizar_unicode_clinico(m_bul.group(1).strip())
            if indent >= 2 and itens:
                ultimo = itens[-1]
                if isinstance(ultimo, dict):
                    ultimo.setdefault("subitens", []).append(conteudo)
                else:
                    itens[-1] = {"texto": str(ultimo), "subitens": [conteudo]}
            else:
                itens.append(conteudo)
        else:
            limpo = ai_engine._normalizar_unicode_clinico(s)
            if itens:
                # Continuação/subitem sem hífen dentro de lista
                ultimo = itens[-1]
                if isinstance(ultimo, dict):
                    ultimo.setdefault("subitens", []).append(limpo)
                else:
                    itens.append(limpo)
            else:
                textos.append(limpo)

    return itens, " ".join(textos).strip()


def parsear_notion_dsl_para_doc(
    texto: str,
    titulo_fallback: str = "Resumo Notion",
    icone_fallback: str = "🩺",
    imagens_mapa: dict | None = None,
) -> dict:
    """
    Parser incremental ultrarrápido de Notion-Markdown Pro DSL → `notion_doc` estruturado.
    Funciona tanto em texto COMPLETO quanto em texto PARCIAL durante streaming ao vivo!
    Aceita também fallback JSON legado caso seja fornecido.
    """
    raw = (texto or "").strip()
    raw = re.sub(r"^```(?:markdown|md|json|notion)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)

    # Retrocompatibilidade: se a resposta vier em JSON estruturado válido
    if raw.startswith("{") and '"blocos"' in raw:
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and isinstance(obj.get("blocos"), list):
                obj.setdefault("titulo", titulo_fallback)
                obj.setdefault("icone", icone_fallback)
                obj.setdefault("incluir_sumario", True)
                return obj
        except Exception:
            pass

    titulo = titulo_fallback
    icone = icone_fallback
    legenda = ""
    blocos: list[dict] = []

    linhas = raw.splitlines()
    n = len(linhas)
    i = 0

    def _montar_callout(attrs: dict[str, str], corpo: list[str]) -> dict:
        itens_c, texto_c = _parsear_lista_com_subitens(corpo)
        icone_raw = (attrs.get("icon") or attrs.get("icone") or "").strip()
        cor_raw = (attrs.get("color") or attrs.get("cor") or "").strip()
        if icone_raw.lower() in CORES_NOTION_VALIDAS:
            if not cor_raw:
                cor_raw = icone_raw
            icone_raw = ""
        blk: dict[str, Any] = {
            "tipo": "callout",
            "icone": _sanitizar_emoji_notion(icone_raw, "💡"),
            "cor": _normalizar_cor_notion(cor_raw, "gray_background"),
            "titulo": ai_engine._normalizar_unicode_clinico(attrs.get("title") or attrs.get("titulo") or ""),
        }
        if texto_c:
            blk["texto"] = texto_c
        if itens_c:
            blk["itens"] = itens_c
        return blk

    while i < n:
        linha = linhas[i]
        s = linha.strip()

        if not s:
            i += 1
            continue

        # Metadados @META e @LEGENDA
        if s.upper().startswith("@META"):
            resto = s[5:].strip()
            for parte in resto.split("|"):
                if "=" in parte:
                    k, v = parte.split("=", 1)
                    kl = k.strip().lower()
                    vl = v.strip().strip('"').strip("'")
                    if kl in ("icone", "icon") and vl:
                        icone = vl
                    elif kl in ("titulo", "title") and vl:
                        titulo = ai_engine._normalizar_unicode_clinico(vl)
            i += 1
            continue

        if s.upper().startswith("@LEGENDA"):
            legenda = ai_engine._normalizar_unicode_clinico(s[8:].strip().lstrip(":").strip())
            i += 1
            continue

        # Imagem inline :::imagem id=IMG_1 caption="..."
        if s.lower().startswith(":::imagem") or s.lower().startswith(":::image"):
            attrs_im = _extrair_atributos_diretiva(s.split(None, 1)[1] if " " in s else "")
            img_id = (attrs_im.get("id") or attrs_im.get("img_id") or "").strip()
            info_im = (imagens_mapa or {}).get(img_id, {}) if img_id else {}
            url_im = (attrs_im.get("url") or info_im.get("url") or "").strip()
            cap_im = ai_engine._normalizar_unicode_clinico(attrs_im.get("caption") or attrs_im.get("legenda") or info_im.get("caption") or "")
            if img_id or url_im:
                blocos.append({
                    "tipo": "imagem",
                    "img_id": img_id,
                    "url": url_im,
                    "kind": info_im.get("kind", "external"),
                    "caption": cap_im,
                })
            i += 1
            if i < n and linhas[i].strip() == ":::":
                i += 1
            continue

        # Imagem Markdown ![Legenda](IMG_1) ou ![Legenda](https://...)
        m_img_md = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", s)
        if m_img_md:
            cap_m = ai_engine._normalizar_unicode_clinico(m_img_md.group(1).strip())
            ref_m = m_img_md.group(2).strip()
            if ref_m in (imagens_mapa or {}):
                info_m = (imagens_mapa or {})[ref_m]
                blocos.append({
                    "tipo": "imagem",
                    "img_id": ref_m,
                    "url": info_m.get("url", ""),
                    "kind": info_m.get("kind", "external"),
                    "caption": cap_m or info_m.get("caption", ""),
                })
            elif ref_m.startswith(("http://", "https://")):
                blocos.append({"tipo": "imagem", "img_id": "", "url": ref_m, "kind": "external", "caption": cap_m})
            i += 1
            continue

        # Divider
        if s in ("---", "***", "___"):
            blocos.append({"tipo": "divider"})
            i += 1
            continue

        # Headings: # [cor] Texto
        m_h = re.match(r"^(#{1,3})\s+(?:\[([a-zA-Z_]+)\]\s*)?(.+)$", s)
        if m_h:
            lvl = len(m_h.group(1))
            cor_h = _normalizar_cor_notion(m_h.group(2), "default")
            txt_h = ai_engine._normalizar_unicode_clinico(m_h.group(3).strip())
            blocos.append({"tipo": f"h{lvl}", "texto": txt_h, "cor": cor_h})
            i += 1
            continue

        # Bloco :::callout
        if s.lower().startswith(":::callout"):
            attrs = _extrair_atributos_diretiva(s[10:])
            i += 1
            corpo: list[str] = []
            while i < n and linhas[i].strip() != ":::":
                if linhas[i].strip().lower().startswith(":::") and linhas[i].strip() != ":::":
                    break
                corpo.append(linhas[i])
                i += 1
            if i < n and linhas[i].strip() == ":::":
                i += 1
            blocos.append(_montar_callout(attrs, corpo))
            continue

        # Bloco :::toggle
        if s.lower().startswith(":::toggle"):
            attrs = _extrair_atributos_diretiva(s[9:])
            i += 1
            corpo = []
            while i < n and linhas[i].strip() != ":::":
                if linhas[i].strip().lower().startswith(":::") and linhas[i].strip() != ":::":
                    break
                corpo.append(linhas[i])
                i += 1
            if i < n and linhas[i].strip() == ":::":
                i += 1
            itens_t, texto_t = _parsear_lista_com_subitens(corpo)
            t_blk: dict[str, Any] = {
                "tipo": "toggle",
                "titulo": ai_engine._normalizar_unicode_clinico(attrs.get("title") or attrs.get("titulo") or "Detalhes"),
                "cor": _normalizar_cor_notion(attrs.get("color") or attrs.get("cor"), "default"),
                "itens": itens_t,
            }
            if texto_t:
                t_blk["texto"] = texto_t
            blocos.append(t_blk)
            continue

        # Bloco :::colunas (:::esquerda ... :::direita ...)
        if s.lower().startswith(":::colunas"):
            i += 1
            esq_attrs: dict[str, str] = {}
            dir_attrs: dict[str, str] = {}
            esq_lines: list[str] = []
            dir_lines: list[str] = []
            lado = ""
            fechamentos_vistos = 0

            while i < n:
                cur = linhas[i].strip()
                cur_low = cur.lower()
                if cur_low.startswith(":::esquerda") or cur_low.startswith(":::left"):
                    lado = "esq"
                    esq_attrs = _extrair_atributos_diretiva(cur.split(None, 1)[1] if " " in cur else "")
                    i += 1
                    continue
                if cur_low.startswith(":::direita") or cur_low.startswith(":::right"):
                    lado = "dir"
                    dir_attrs = _extrair_atributos_diretiva(cur.split(None, 1)[1] if " " in cur else "")
                    i += 1
                    continue
                if cur == ":::":
                    fechamentos_vistos += 1
                    i += 1
                    if lado == "dir":
                        # Verifica se há mais um `:::` de fechamento do bloco :::colunas logo abaixo
                        if i < n and linhas[i].strip() == ":::":
                            i += 1
                        break
                    if lado == "esq":
                        # Pode fechar a esquerda e seguir para :::direita
                        lado = "entre"
                        continue
                    # Se fechou fora de lado, encerra :::colunas
                    break
                if cur_low.startswith(":::") and not cur_low.startswith(":::esq") and not cur_low.startswith(":::dir"):
                    break
                if lado == "esq":
                    esq_lines.append(linhas[i])
                elif lado == "dir":
                    dir_lines.append(linhas[i])
                i += 1

            c_esq = _montar_callout(esq_attrs or {"icon": "✅", "color": "green_background", "title": "Coluna 1"}, esq_lines)
            if dir_attrs or dir_lines:
                c_dir = _montar_callout(dir_attrs or {"icon": "🚫", "color": "red_background", "title": "Coluna 2"}, dir_lines)
                blocos.append({"tipo": "colunas", "esquerda": c_esq, "direita": c_dir})
            elif esq_attrs or esq_lines:
                # Durante streaming: esquerda já está pronta enquanto direita ainda chega!
                blocos.append({"tipo": "colunas", "esquerda": c_esq, "direita": {"tipo": "callout", "icone": "⏳", "cor": "gray_background", "titulo": "Carregando comparativo..."}})
            continue

        # Ignora marcadores órfãos
        if s == ":::":
            i += 1
            continue

        # Tabela Markdown (| Col1 | Col2 |)
        if s.startswith("|") and s.count("|") >= 2:
            tab_lines = []
            while i < n and linhas[i].strip().startswith("|"):
                tab_lines.append(linhas[i].strip())
                i += 1
            if tab_lines:
                cols = [ai_engine._normalizar_unicode_clinico(c.strip()) for c in tab_lines[0].strip("|").split("|")]
                linhas_tab: list[dict] = []
                for raw_r in tab_lines[1:]:
                    if re.match(r"^\|?[\s\-:|]+\|?$", raw_r):
                        continue
                    cels = [c.strip() for c in raw_r.strip("|").split("|")]
                    rcor = "default"
                    if cels:
                        m_rc = re.match(r"^\[([a-zA-Z_]+)\]\s*(.*)$", cels[0])
                        if m_rc:
                            rcor = _normalizar_cor_notion(m_rc.group(1), "default")
                            cels[0] = m_rc.group(2).strip()
                    cels = [ai_engine._normalizar_unicode_clinico(c) for c in cels]
                    while len(cels) < len(cols):
                        cels.append("")
                    linhas_tab.append({"cor": rcor, "celulas": cels[: len(cols)]})
                if cols:
                    blocos.append({
                        "tipo": "tabela",
                        "cor_cabecalho": "blue_background",
                        "colunas": cols,
                        "linhas": linhas_tab,
                    })
            continue

        # Checklist (- [ ] / - [x])
        if re.match(r"^[-*]\s+\[[ xX]\]\s+", s):
            ck_itens = []
            while i < n:
                m_ck = re.match(r"^[-*]\s+\[([ xX])\]\s+(.+)$", linhas[i].strip())
                if not m_ck:
                    break
                ck_itens.append({
                    "checked": m_ck.group(1).lower() == "x",
                    "texto": ai_engine._normalizar_unicode_clinico(m_ck.group(2).strip()),
                })
                i += 1
            blocos.append({"tipo": "checklist", "itens": ck_itens})
            continue

        # Blockquote > ... -> Callout elegante
        if s.startswith("> "):
            q_lines = []
            while i < n and linhas[i].strip().startswith(">"):
                q_lines.append(linhas[i].strip().lstrip(">").strip())
                i += 1
            primeiro = q_lines[0] if q_lines else ""
            cor_q = "red_background" if ("🚨" in primeiro or "!!" in primeiro or "PEGADINHA" in primeiro.upper()) else "yellow_background"
            ic_q = "🚨" if cor_q == "red_background" else "💡"
            blocos.append({
                "tipo": "callout",
                "icone": ic_q,
                "cor": cor_q,
                "titulo": "",
                "texto": ai_engine._normalizar_unicode_clinico(" ".join(q_lines)),
            })
            continue

        # Lista com marcadores ou numerada
        if re.match(r"^(?:[-•*▸]|\d+[.)])\s+", s):
            ordenada = bool(re.match(r"^\d+[.)]\s+", s))
            l_buf = []
            while i < n:
                st_l = linhas[i].strip()
                if not st_l:
                    break
                if re.match(r"^[-*]\s+\[[ xX]\]\s+", st_l):
                    break
                if re.match(r"^(?:[-•*▸]|\d+[.)])\s+", st_l) or (len(linhas[i]) - len(linhas[i].lstrip(" \t")) >= 2):
                    l_buf.append(linhas[i])
                    i += 1
                else:
                    break
            itens_l, _ = _parsear_lista_com_subitens(l_buf)
            if itens_l:
                blocos.append({"tipo": "lista", "ordenada": ordenada, "itens": itens_l})
            continue

        # Parágrafo curto
        blocos.append({"tipo": "paragrafo", "texto": ai_engine._normalizar_unicode_clinico(s)})
        i += 1

    doc_out: dict[str, Any] = {
        "titulo": titulo or titulo_fallback,
        "icone": icone or icone_fallback,
        "legenda": legenda,
        "incluir_sumario": True,
        "blocos": blocos,
    }
    if imagens_mapa:
        doc_out["imagens_mapa"] = dict(imagens_mapa)
    return doc_out


def notion_doc_para_dsl(doc: dict) -> str:
    """Serializa um `notion_doc` de volta para Notion-Markdown Pro DSL (45% menor que JSON para refinamentos ultrarrápidos!)."""
    linhas = [f"@META icone={doc.get('icone', '🩺')} | titulo={doc.get('titulo', 'Resumo')}"]
    if doc.get("legenda"):
        linhas.append(f"@LEGENDA {doc['legenda']}")
    linhas.append("")

    def _emit_itens(itens: list, ordenada: bool = False):
        for idx_i, it in enumerate(itens or [], 1):
            pref = f"{idx_i}." if ordenada else "-"
            if isinstance(it, dict):
                linhas.append(f"{pref} {it.get('texto', '')}")
                for sub in it.get("subitens", []) or []:
                    linhas.append(f"  - {sub}")
            else:
                linhas.append(f"{pref} {it}")

    def _emit_callout_body(c: dict):
        if c.get("texto"):
            linhas.append(str(c["texto"]))
        _emit_itens(c.get("itens", []))

    for blk in doc.get("blocos", []) or []:
        if not isinstance(blk, dict):
            continue
        t = (blk.get("tipo") or "paragrafo").lower()
        cor = blk.get("cor", "default")
        if t in ("h1", "h2", "h3"):
            hashes = "#" * int(t[1])
            cor_tag = f"[{cor}] " if cor and cor != "default" else ""
            linhas.append(f"\n{hashes} {cor_tag}{blk.get('texto', '')}")
        elif t == "imagem":
            img_id = str(blk.get("img_id") or "").strip()
            url_i = str(blk.get("url") or "").strip()
            cap_i = str(blk.get("caption") or "").replace('"', "'").strip()
            if img_id:
                linhas.append(f'\n:::imagem id={img_id} caption="{cap_i}"')
            elif url_i:
                linhas.append(f'\n:::imagem url="{url_i}" caption="{cap_i}"')
        elif t == "divider":
            linhas.append("\n---")
        elif t == "callout":
            ic = blk.get("icone", "💡")
            tit = str(blk.get("titulo", "")).replace('"', "'")
            linhas.append(f'\n:::callout icon={ic} color={cor} title="{tit}"')
            _emit_callout_body(blk)
            linhas.append(":::")
        elif t == "colunas":
            esq = blk.get("esquerda") or {}
            dir_ = blk.get("direita") or {}
            linhas.append("\n:::colunas")
            tit_e = str(esq.get("titulo", "")).replace('"', "'")
            linhas.append(f':::esquerda icon={esq.get("icone", "✅")} color={esq.get("cor", "green_background")} title="{tit_e}"')
            _emit_callout_body(esq)
            linhas.append(":::")
            tit_d = str(dir_.get("titulo", "")).replace('"', "'")
            linhas.append(f':::direita icon={dir_.get("icone", "🚫")} color={dir_.get("cor", "red_background")} title="{tit_d}"')
            _emit_callout_body(dir_)
            linhas.append(":::")
            linhas.append(":::")
        elif t == "tabela":
            cols = blk.get("colunas", []) or []
            if cols:
                linhas.append("\n| " + " | ".join(str(c) for c in cols) + " |")
                linhas.append("|" + "|".join(["---"] * len(cols)) + "|")
                for row in blk.get("linhas", []) or []:
                    if isinstance(row, dict):
                        cels = [str(c) for c in (row.get("celulas") or [])]
                        rcor = row.get("cor", "default")
                    else:
                        cels = [str(c) for c in (row if isinstance(row, list) else [row])]
                        rcor = "default"
                    if cels and rcor and rcor != "default":
                        cels[0] = f"[{rcor}] {cels[0]}"
                    linhas.append("| " + " | ".join(cels) + " |")
        elif t == "lista":
            linhas.append("")
            _emit_itens(blk.get("itens", []), ordenada=bool(blk.get("ordenada")))
        elif t == "checklist":
            linhas.append("")
            for it in blk.get("itens", []) or []:
                if isinstance(it, dict):
                    mk = "x" if it.get("checked") else " "
                    linhas.append(f"- [{mk}] {it.get('texto', '')}")
                else:
                    linhas.append(f"- [ ] {it}")
        elif t == "toggle":
            tit = str(blk.get("titulo", "Detalhes")).replace('"', "'")
            linhas.append(f'\n:::toggle title="{tit}" color={cor}')
            if blk.get("texto"):
                linhas.append(str(blk["texto"]))
            _emit_itens(blk.get("itens", []))
            linhas.append(":::")
        elif blk.get("texto"):
            linhas.append(f"\n{blk['texto']}")

    return "\n".join(linhas).strip()


def _parsear_json_notion(texto: str, titulo_fallback: str = "Resumo Notion", icone_fallback: str = "🩺") -> dict:
    """Mantido por retrocompatibilidade: delega ao parser unificado DSL + JSON."""
    return parsear_notion_dsl_para_doc(texto, titulo_fallback=titulo_fallback, icone_fallback=icone_fallback)


def criar_resumo_notion_stream_ia(
    api_key: str,
    titulo: str,
    topicos: str,
    area: str,
    banca: str,
    icone: str = "🩺",
    perfil_resumo: str = "padrao_ouro",
    cards_tema: list[dict] | None = None,
    material_extra: str = "",
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = "",
) -> Iterator[tuple[dict, bool]]:
    """
    MOTOR NOTION STUDIO V2 (STREAMING AO VIVO):
    Gera a página Notion no formato DSL Notion-Markdown Pro e entrega snapshots progressivos
    `notion_doc` a cada novo bloco/linha, para o aluno já ler a página formatada em ~2s!
    Yields: `(doc_atual, finalizado)`.
    """
    cards_txt = "\n".join(
        f"- P: {srs_engine.texto_plano_card(c.get('frente', ''))[:160]} | R: {srs_engine.texto_plano_card(c.get('verso', ''))[:210]}"
        for c in (cards_tema or [])[:40]
    )
    perfil_info = PERFIS_RESUMO_NOTION.get(perfil_resumo, PERFIS_RESUMO_NOTION["padrao_ouro"])

    prompt = (
        f"TAREFA: Criar página completa de resumo médico para o Notion em **Notion-Markdown Pro**.\n"
        f"- Título desejado: {titulo}\n"
        f"- Emoji sugerido: {icone}\n"
        f"- Grande Área: {area}\n"
        f"- Banca Foco: {banca}\n"
        f"- Perfil do Resumo: {perfil_info['label']}\n"
        f"- Diretriz do Perfil: {perfil_info['instrucao']}\n\n"
        f"TÓPICOS / ESQUELETO SOLICITADO PELO ALUNO:\n"
        f"{topicos.strip() or '(Cobrir o tema completo: definição, fisiopatologia-chave, classificações/escores, quadro clínico, investigação/padrão-ouro, conduta/doses, complicações e pegadinhas 🎯)'}\n"
    )
    if cards_txt:
        prompt += f"\nCARDS DO ANKI DO ALUNO PARA INCORPORAR ({len(cards_tema or [])}):\n{cards_txt}\n"
    if material_extra.strip():
        prompt += f"\nANOTAÇÕES / MATERIAL EXTRA DO ALUNO:\n{material_extra[:14000]}\n"

    contents: list[Any] = [prompt]
    for nome, dados_bin in anexos or []:
        ext = Path(nome).suffix.lower()
        mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext)
        if mime:
            contents.append(types.Part.from_bytes(data=dados_bin, mime_type=mime))

    buffer = ""
    ultimo_emit_len = 0
    for chunk in ai_engine.executar_chamada_ia_stream(
        contents=contents,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        zero_thinking=True,
        timeout_ms=80_000,
        api_key=api_key,
        modelo_override=modelo or None,
    ):
        buffer += chunk
        # Atualiza o preview a cada ~180 caracteres ou quebra de bloco para fluidez máxima sem flicker
        if (len(buffer) - ultimo_emit_len) >= 180 or ":::\n" in chunk or "\n#" in chunk:
            ultimo_emit_len = len(buffer)
            doc_parc = parsear_notion_dsl_para_doc(buffer, titulo_fallback=titulo, icone_fallback=icone)
            if doc_parc.get("blocos"):
                yield doc_parc, False

    doc_final = parsear_notion_dsl_para_doc(buffer, titulo_fallback=titulo, icone_fallback=icone)
    yield doc_final, True


def criar_resumo_notion_estruturado_ia(
    api_key: str,
    titulo: str,
    topicos: str,
    area: str,
    banca: str,
    icone: str = "🩺",
    perfil_resumo: str = "padrao_ouro",
    cards_tema: list[dict] | None = None,
    material_extra: str = "",
    anexos: list[tuple[str, bytes]] | None = None,
    modelo: str = "",
) -> dict:
    """Wrapper síncrono que utiliza o motor rápido V2 (DSL Notion-Markdown Pro)."""
    doc_final: dict = {}
    for doc_p, _ in criar_resumo_notion_stream_ia(
        api_key=api_key,
        titulo=titulo,
        topicos=topicos,
        area=area,
        banca=banca,
        icone=icone,
        perfil_resumo=perfil_resumo,
        cards_tema=cards_tema,
        material_extra=material_extra,
        anexos=anexos,
        modelo=modelo,
    ):
        doc_final = doc_p
    return doc_final


def _montar_contexto_imagens_ia(
    imagens_disponiveis: list[dict] | None,
    modo_imagens: str = "ia",
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
) -> tuple[str, list[Any], dict[str, dict]]:
    """Monta diretriz de curadoria + anexos multimodais para a IA avaliar quais imagens clínicas manter."""
    imgs = list(imagens_disponiveis or [])
    imagens_mapa = {im["id"]: im for im in imgs if im.get("id")}
    if not imgs or modo_imagens == "nenhuma":
        return "\nIMAGENS: Não inclua blocos `:::imagem`.\n", [], {}

    linhas_cat = [
        f"- {im['id']} (seção: {im.get('secao_titulo', 'Geral')}; legenda: {im.get('caption') or 'sem legenda'})"
        for im in imgs
    ]
    partes_visuais: list[Any] = []

    if modo_imagens == "todas":
        bloco_txt = (
            f"\nIMAGENS SELECIONADAS PELO ALUNO PARA MANTER ({len(imgs)}):\n"
            + "\n".join(linhas_cat)
            + "\nREGRA: Inclua TODAS essas imagens nos tópicos correspondentes usando `:::imagem id=IMG_X caption=\"Legenda clínica objetiva\"`.\n"
        )
        return bloco_txt, partes_visuais, imagens_mapa

    cache_uso = imagens_bytes_cache if imagens_bytes_cache is not None else {}
    preparar_cache_imagens_notion(imgs, cache_uso, max_imgs=6, timeout_each=5)
    for im in imgs[:6]:
        dado = cache_uso.get(im["id"])
        if dado:
            b_data, b_mime = dado
            partes_visuais.append(f"[PRÉVIA VISUAL DE {im['id']} — seção '{im.get('secao_titulo', '')}', legenda: '{im.get('caption', '')}']:")
            partes_visuais.append(types.Part.from_bytes(data=b_data, mime_type=b_mime))

    bloco_txt = (
        f"\nIMAGENS PRESENTES NO RESUMO ORIGINAL ({len(imgs)}):\n"
        + "\n".join(linhas_cat)
        + "\nREGRA DE CURADORIA CLÍNICA DE IMAGENS: analise o conteúdo visual das imagens anexadas e o contexto. "
        + "MANTENHA com `:::imagem id=IMG_X caption=\"Legenda clínica objetiva\"` APENAS as que tenham valor clínico/didático real "
        + "(lesões dermatológicas, RX/TC/RM/USG, ECG, lâminas, anatomia, esquemas claros). "
        + "DESCARTE prints de texto corrido, banners decorativos ou imagens redundantes.\n"
    )
    return bloco_txt, partes_visuais, imagens_mapa


def melhorar_resumo_notion_stream_ia(
    api_key: str,
    titulo_atual: str,
    conteudo_atual: str,
    instrucao: str,
    banca: str,
    icone_atual: str = "🩺",
    cards_relacionados: list[dict] | None = None,
    modelo: str = "",
    imagens_disponiveis: list[dict] | None = None,
    modo_imagens: str = "ia",
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
) -> Iterator[tuple[dict, bool]]:
    """Reestrutura, faz fact-check (⚠️) e preserva imagens clínicas de um resumo Notion ao vivo."""
    bloco_anki = ""
    if cards_relacionados:
        amostra = "\n".join(
            f"- {srs_engine.texto_plano_card(c.get('frente', ''))[:150]} => {srs_engine.texto_plano_card(c.get('verso', ''))[:170]}"
            for c in cards_relacionados[:30]
        )
        bloco_anki = f"\nCARDS RELACIONADOS DO ANKI DO ALUNO ({len(cards_relacionados)}):\n{amostra}\n"

    bloco_imgs, partes_visuais, imagens_mapa = _montar_contexto_imagens_ia(
        imagens_disponiveis, modo_imagens=modo_imagens, imagens_bytes_cache=imagens_bytes_cache
    )

    titulo_sug = titulo_atual if "(formatada)" in titulo_atual.lower() else f"{titulo_atual} (formatada)"
    prompt = (
        f"TAREFA: Revisar, reestruturar e aprimorar o resumo Notion abaixo em **Notion-Markdown Pro** (Padrão Ouro).\n"
        f"- Título sugerido: {titulo_sug}\n"
        f"- Ícone atual: {icone_atual}\n"
        f"- Banca Foco: {banca}\n"
        f"- Objetivo / Instrução do aluno: {instrucao}\n"
        f"- REGRA DE FIDELIDADE: Preserve 100% das informações corretas, doses, valores de corte e mnemônicos do aluno. "
        f"Só altere erros clínicos reais, marcando-os explicitamente com `⚠️ (antes: \"trecho antigo\")`.\n"
        f"{bloco_imgs}{bloco_anki}\n"
        f"RESUMO ORIGINAL DO ALUNO:\n"
        f"{conteudo_atual[:42000]}"
    )

    contents: Any = [prompt] + partes_visuais if partes_visuais else prompt
    buffer = ""
    ultimo_emit_len = 0
    for chunk in ai_engine.executar_chamada_ia_stream(
        contents=contents,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        zero_thinking=True,
        timeout_ms=85_000,
        api_key=api_key,
        modelo_override=modelo or None,
    ):
        buffer += chunk
        if (len(buffer) - ultimo_emit_len) >= 180 or ":::\n" in chunk or "\n#" in chunk:
            ultimo_emit_len = len(buffer)
            doc_parc = parsear_notion_dsl_para_doc(
                buffer, titulo_fallback=titulo_sug, icone_fallback=icone_atual, imagens_mapa=imagens_mapa
            )
            if doc_parc.get("blocos"):
                yield doc_parc, False

    doc_final = parsear_notion_dsl_para_doc(
        buffer, titulo_fallback=titulo_sug, icone_fallback=icone_atual, imagens_mapa=imagens_mapa
    )
    yield doc_final, True


def melhorar_resumo_notion_estruturado_ia(
    api_key: str,
    titulo_atual: str,
    conteudo_atual: str,
    instrucao: str,
    banca: str,
    icone_atual: str = "🩺",
    cards_relacionados: list[dict] | None = None,
    modelo: str = "",
    imagens_disponiveis: list[dict] | None = None,
    modo_imagens: str = "ia",
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
) -> dict:
    """Wrapper síncrono retrocompatível usando o motor V2."""
    doc_final: dict = {}
    for doc_p, _ in melhorar_resumo_notion_stream_ia(
        api_key=api_key,
        titulo_atual=titulo_atual,
        conteudo_atual=conteudo_atual,
        instrucao=instrucao,
        banca=banca,
        icone_atual=icone_atual,
        cards_relacionados=cards_relacionados,
        modelo=modelo,
        imagens_disponiveis=imagens_disponiveis,
        modo_imagens=modo_imagens,
        imagens_bytes_cache=imagens_bytes_cache,
    ):
        doc_final = doc_p
    return doc_final


def refinar_notion_doc_stream_ia(
    api_key: str,
    doc_atual: dict,
    instrucao: str,
    banca: str,
    modelo: str = "",
    trecho_alvo: str = "",
) -> Iterator[tuple[dict, bool]]:
    """Refinamento cirúrgico do resumo Notion; quando `trecho_alvo` é informado, altera apenas aquele trecho."""
    tit_fb = doc_atual.get("titulo", "Resumo")
    ico_fb = doc_atual.get("icone", "🩺")
    imagens_mapa = dict(doc_atual.get("imagens_mapa") or {})
    dsl_atual = notion_doc_para_dsl(doc_atual)

    bloco_alvo = (
        f"TRECHO EXATO SELECIONADO PELO ALUNO COM O MOUSE (O PONTO A ALTERAR ESTÁ EXCLUSIVAMENTE AQUI):\n"
        f">>> {trecho_alvo.strip()} <<<\n\n"
        f"REGRA CIRÚRGICA ESTRITA: localize esse trecho específico no documento, aplique o ajuste APENAS nele "
        f"e mantenha TODOS os demais blocos, tabelas e diretivas `:::imagem` 100% IDÊNTICOS.\n\n"
        if (trecho_alvo or "").strip()
        else ""
    )

    prompt = (
        f"TAREFA: Refinamento cirúrgico do resumo Notion abaixo (foco banca {banca}).\n"
        f"Aplique EXATAMENTE a modificação solicitada preservando todo o restante do conteúdo (inclusive todos os `:::imagem`) intacto, "
        f"e devolva a página completa atualizada no formato **Notion-Markdown Pro**.\n\n"
        f"{bloco_alvo}"
        f"MODIFICAÇÃO PEDIDA PELO ALUNO:\n{instrucao}\n\n"
        f"DOCUMENTO NOTION ATUAL:\n{dsl_atual[:36000]}"
    )

    buffer = ""
    ultimo_emit_len = 0
    for chunk in ai_engine.executar_chamada_ia_stream(
        contents=prompt,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        zero_thinking=True,
        timeout_ms=75_000,
        api_key=api_key,
        modelo_override=modelo or None,
    ):
        buffer += chunk
        if (len(buffer) - ultimo_emit_len) >= 180 or ":::\n" in chunk or "\n#" in chunk:
            ultimo_emit_len = len(buffer)
            doc_parc = parsear_notion_dsl_para_doc(
                buffer, titulo_fallback=tit_fb, icone_fallback=ico_fb, imagens_mapa=imagens_mapa
            )
            if doc_parc.get("blocos"):
                yield doc_parc, False

    doc_final = parsear_notion_dsl_para_doc(
        buffer, titulo_fallback=tit_fb, icone_fallback=ico_fb, imagens_mapa=imagens_mapa
    )
    yield doc_final, True


def refinar_notion_doc_ia(
    api_key: str,
    doc_atual: dict,
    instrucao: str,
    banca: str,
    modelo: str = "",
    trecho_alvo: str = "",
) -> dict:
    """Wrapper síncrono retrocompatível para refinamento cirúrgico de documento Notion."""
    doc_final: dict = {}
    for doc_p, _ in refinar_notion_doc_stream_ia(
        api_key=api_key,
        doc_atual=doc_atual,
        instrucao=instrucao,
        banca=banca,
        modelo=modelo,
        trecho_alvo=trecho_alvo,
    ):
        doc_final = doc_p
    return doc_final


# Wrappers retrocompatíveis (caso algum fluxo legado chame as versões Markdown)
def compilar_resumo_notion_ia(
    api_key: str,
    tema: str,
    area: str,
    banca: str,
    cards_tema: list[dict],
    material_extra: str = "",
    modelo: str = "",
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
    modelo: str = "",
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


# ========================
# ESTÚDIO MODULAR POR TÓPICOS (CONSTRUÇÃO POR PARTES → UNIFICAÇÃO COESA E CONTÍNUA)
# ========================
CORES_H1_MODULAR = [
    "blue_background",
    "purple_background",
    "green_background",
    "orange_background",
    "red_background",
    "pink_background",
]


def melhorar_secao_modular_stream_ia(
    api_key: str,
    titulo_pagina: str,
    titulo_secao: str,
    conteudo_secao: str,
    indice_secao: int,
    total_secoes: int,
    mapa_topicos: list[str],
    instrucao: str,
    banca: str,
    icone_pagina: str = "🩺",
    cor_h1_sugerida: str = "",
    cards_relacionados: list[dict] | None = None,
    modelo: str = "",
    imagens_disponiveis: list[dict] | None = None,
    modo_imagens: str = "ia",
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
) -> Iterator[tuple[dict, bool]]:
    """Gera/melhora 1 tópico com profundidade e curadoria multimodal de imagens clínicas."""
    cor_h1 = cor_h1_sugerida or CORES_H1_MODULAR[(max(1, indice_secao) - 1) % len(CORES_H1_MODULAR)]

    mapa_linhas = []
    for i_m, t_m in enumerate(mapa_topicos or [], 1):
        marc = "  👈 [TÓPICO ATUAL QUE VOCÊ ESTÁ ESCREVENDO]" if i_m == indice_secao else ""
        mapa_linhas.append(f"{i_m}. {t_m}{marc}")
    bloco_mapa = "\n".join(mapa_linhas) if mapa_linhas else f"1. {titulo_secao} 👈 [TÓPICO ATUAL]"

    bloco_anki = ""
    if cards_relacionados:
        amostra = "\n".join(
            f"- {srs_engine.texto_plano_card(c.get('frente', ''))[:150]} => {srs_engine.texto_plano_card(c.get('verso', ''))[:170]}"
            for c in cards_relacionados[:20]
        )
        bloco_anki = f"\nCARDS RELACIONADOS DO ANKI DO ALUNO ({len(cards_relacionados)}):\n{amostra}\n"

    bloco_imgs, partes_visuais, imagens_mapa = _montar_contexto_imagens_ia(
        imagens_disponiveis, modo_imagens=modo_imagens, imagens_bytes_cache=imagens_bytes_cache
    )

    eh_novo_topico = not (conteudo_secao or "").strip()
    bloco_base = (
        f"CONTEÚDO ORIGINAL DESTE TÓPICO (preserve 100% dos acertos, doses e mnemônicos; sinalize correções com ⚠️):\n{conteudo_secao[:22000]}"
        if not eh_novo_topico
        else f"ESTE É UM TÓPICO NOVO ADICIONADO PELO ALUNO AO CAPÍTULO '{titulo_pagina}': crie o conteúdo completo do zero com altíssimo rendimento para {banca}."
    )

    prompt = (
        f"TAREFA MODULAR DE ALTA QUALIDADE: Construir a **Seção {indice_secao} de {total_secoes}** da aula **{titulo_pagina}** em **Notion-Markdown Pro**.\n"
        f"- Banca Foco: {banca}\n"
        f"- Objetivo / Instrução do aluno: {instrucao}\n\n"
        f"MAPA COMPLETO DOS TÓPICOS DESTA AULA (para continuidade narrativa e diferenciais cruzados):\n"
        f"{bloco_mapa}\n\n"
        f"REGRAS DE QUALIDADE MÁXIMA E ENCAIXE CONTÍNUO:\n"
        f"1. Dedique 100% da sua criatividade e didática APENAS ao tópico **{titulo_secao}** — seja completo, visualmente agradável, escaneável e memorável (use callouts semânticos variados, `:::colunas` lado a lado quando houver pares/diferenciais, tabelas coloridas para critérios/doses/classificações e pegadinhas 🎯).\n"
        f"2. Comece DIRETAMENTE com `# [{cor_h1}] <Emoji temático> {titulo_secao}` (NÃO inclua `@LEGENDA`, NÃO crie introdução genérica da aula inteira e NÃO crie checklist final da página — esses elementos serão unificados automaticamente ao juntar os tópicos!).\n"
        f"3. Quando relevante para prova, faça pontes breves e naturais com os tópicos irmãos listados no mapa acima (ex.: diferenciando de outro tópico da mesma aula).\n"
        f"4. PROIBIDO texto superficial ou resumido demais: entregue um material de estudo realmente rico, didático e gostoso de revisar.\n"
        f"{bloco_imgs}{bloco_anki}\n"
        f"{bloco_base}"
    )

    contents: Any = [prompt] + partes_visuais if partes_visuais else prompt
    buffer = ""
    ultimo_emit_len = 0
    for chunk in ai_engine.executar_chamada_ia_stream(
        contents=contents,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        zero_thinking=True,
        timeout_ms=75_000,
        api_key=api_key,
        modelo_override=modelo or None,
    ):
        buffer += chunk
        if (len(buffer) - ultimo_emit_len) >= 180 or ":::\n" in chunk or "\n#" in chunk:
            ultimo_emit_len = len(buffer)
            doc_parc = parsear_notion_dsl_para_doc(
                buffer, titulo_fallback=titulo_secao, icone_fallback=icone_pagina, imagens_mapa=imagens_mapa
            )
            if doc_parc.get("blocos"):
                yield doc_parc, False

    doc_final = parsear_notion_dsl_para_doc(
        buffer, titulo_fallback=titulo_secao, icone_fallback=icone_pagina, imagens_mapa=imagens_mapa
    )
    yield doc_final, True


def _extrair_resumo_compacto_secao(titulo: str, doc_secao: dict) -> str:
    """Extrai um esqueleto compacto (títulos, callouts, primeiras linhas de tabelas) de uma seção pronta."""
    linhas = [f"### TÓPICO: {titulo}"]
    for blk in (doc_secao.get("blocos") or [])[:25]:
        if not isinstance(blk, dict):
            continue
        t = (blk.get("tipo") or "").lower()
        if t in ("h1", "h2", "h3"):
            linhas.append(f"- [{t.upper()}] {blk.get('texto', '')[:120]}")
        elif t == "callout":
            tit_c = blk.get("titulo") or blk.get("texto") or ""
            itens_c = blk.get("itens") or []
            amostra_it = []
            for it in itens_c[:3]:
                txt_it = it.get("texto", "") if isinstance(it, dict) else str(it)
                amostra_it.append(txt_it[:90])
            linhas.append(f"- Callout ({tit_c[:60]}): {' | '.join(amostra_it)}")
        elif t == "colunas":
            esq = blk.get("esquerda") or {}
            dir_ = blk.get("direita") or {}
            linhas.append(f"- Comparativo lado a lado: {esq.get('titulo', '')[:50]} vs {dir_.get('titulo', '')[:50]}")
        elif t == "tabela":
            cols = ", ".join(str(c) for c in (blk.get("colunas") or [])[:5])
            linhas.append(f"- Tabela ({cols}) com {len(blk.get('linhas') or [])} linha(s)")
    return "\n".join(linhas)[:950]


def _normalizar_blocos_secao_para_uniao(titulo_secao: str, doc_secao: dict, idx_secao: int) -> list[dict]:
    """Limpa bordas duplicadas (dividers extras / legenda repetida) e garante cabeçalho H1 colorido harmônico."""
    blocos_raw = list(doc_secao.get("blocos") or [])
    # Remove dividers soltos nas pontas
    while blocos_raw and isinstance(blocos_raw[0], dict) and blocos_raw[0].get("tipo") == "divider":
        blocos_raw.pop(0)
    while blocos_raw and isinstance(blocos_raw[-1], dict) and blocos_raw[-1].get("tipo") == "divider":
        blocos_raw.pop()

    # Remove eventual callout de legenda duplicado dentro da seção individual
    filtrados: list[dict] = []
    for b in blocos_raw:
        if (
            isinstance(b, dict)
            and b.get("tipo") == "callout"
            and "legenda" in str(b.get("titulo", "")).lower()
            and not b.get("itens")
        ):
            continue
        filtrados.append(b)

    if not filtrados:
        return []

    cor_h1 = CORES_H1_MODULAR[(max(1, idx_secao) - 1) % len(CORES_H1_MODULAR)]
    primeiro = filtrados[0]
    if isinstance(primeiro, dict) and primeiro.get("tipo") == "h1":
        # Garante que o H1 tenha cor harmônica caso tenha vindo default
        if not primeiro.get("cor") or primeiro.get("cor") == "default":
            primeiro = {**primeiro, "cor": cor_h1}
            filtrados[0] = primeiro
    else:
        filtrados.insert(0, {"tipo": "h1", "texto": f"📌 {titulo_secao}", "cor": cor_h1})

    return filtrados


def montar_doc_unificado_secoes(
    titulo_pagina: str,
    icone_pagina: str,
    secoes_prontas: list[dict],
    blocos_abertura: list[dict] | None = None,
    blocos_fechamento: list[dict] | None = None,
    legenda_custom: str = "",
) -> dict:
    """
    Junta todas as seções construídas por partes em UM ÚNICO `notion_doc` contínuo,
    preservando 100% da riqueza de cada tópico (zero compressão!) + abertura/fechamento integrados.
    Cada item em `secoes_prontas` deve ser `{"titulo": str, "doc": dict}`.
    """
    blocos_finais: list[dict] = []

    if blocos_abertura:
        for b in blocos_abertura:
            if isinstance(b, dict):
                blocos_finais.append(b)
        if blocos_finais and blocos_finais[-1].get("tipo") != "divider":
            blocos_finais.append({"tipo": "divider"})

    for idx_s, sec in enumerate(secoes_prontas, 1):
        tit_s = str(sec.get("titulo") or f"Tópico {idx_s}").strip()
        doc_s = sec.get("doc") or {}
        blks_sec = _normalizar_blocos_secao_para_uniao(tit_s, doc_s, idx_s)
        if not blks_sec:
            continue
        if blocos_finais and blocos_finais[-1].get("tipo") != "divider":
            blocos_finais.append({"tipo": "divider"})
        blocos_finais.extend(blks_sec)

    if blocos_fechamento:
        if blocos_finais and blocos_finais[-1].get("tipo") != "divider":
            blocos_finais.append({"tipo": "divider"})
        for b in blocos_fechamento:
            if isinstance(b, dict):
                blocos_finais.append(b)

    titulo_limpo = titulo_pagina.strip() or "Resumo Unificado"
    if "(formatada)" not in titulo_limpo.lower():
        titulo_limpo = f"{titulo_limpo} (formatada)"

    legenda = legenda_custom.strip() or (
        "⚠️ = ponto revisado • 🎯 = pegadinha de prova • Verde = 1ª linha / reduz mortalidade • !!Vermelho!! = contraindicação absoluta"
    )

    imagens_unificadas: dict[str, dict] = {}
    for sec in secoes_prontas or []:
        im_map = (sec.get("doc") or {}).get("imagens_mapa") or {}
        imagens_unificadas.update(im_map)

    doc_unif: dict[str, Any] = {
        "titulo": titulo_limpo,
        "icone": icone_pagina or "🩺",
        "legenda": legenda,
        "incluir_sumario": True,
        "blocos": blocos_finais,
    }
    if imagens_unificadas:
        doc_unif["imagens_mapa"] = imagens_unificadas
    return doc_unif


def unificar_secoes_com_coesao_ia(
    api_key: str,
    titulo_pagina: str,
    icone_pagina: str,
    secoes_prontas: list[dict],
    banca: str,
    instrucao_geral: str = "",
    modelo: str = "",
) -> dict:
    """
    UNIFICAÇÃO COESA DE ALTA QUALIDADE (~4–6s):
    Mantém 100% do conteúdo rico de cada tópico já gerado (sem resumir/empobrecer!)
    e usa a IA para criar a costura natural da aula inteira:
      1) Abertura: Visão Geral + Tabela Macro Comparativa integrando TODOS os tópicos lado a lado.
      2) Fechamento: Conexões & Diagnósticos Diferenciais Cruzados + Checklist Final Integrado de Véspera.
    """
    if not secoes_prontas:
        return montar_doc_unificado_secoes(titulo_pagina, icone_pagina, [])

    esqueletos = "\n\n".join(
        _extrair_resumo_compacto_secao(str(s.get("titulo", "")), s.get("doc") or {})
        for s in secoes_prontas
    )

    prompt = (
        f"TAREFA DE COESÃO & SÍNTESE INTEGRADORA: O aluno construiu a aula **{titulo_pagina}** em {len(secoes_prontas)} tópicos detalhados (banca foco: {banca}).\n"
        f"NÃO reescreva os tópicos individuais — eles já estão completos e serão encaixados intactos entre a abertura e o fechamento!\n"
        f"Sua missão é criar APENAS as duas camadas integradoras em **Notion-Markdown Pro** separadas EXATAMENTE pelas linhas `===ABERTURA===` e `===FECHAMENTO===`:\n\n"
        f"===ABERTURA===\n"
        f"1. Um callout curto `:::callout icon=🧭 color=blue_background title=\"Visão Geral & Fio Condutor da Aula\"` (2–3 bullets apresentando a lógica clínica que conecta todos os tópicos).\n"
        f"2. Se houver ≥ 2 tópicos comparáveis (doenças, síndromes, classes ou cenários), uma **TABELA MACRO COMPARATIVA** rica e colorida contrastando TODOS os tópicos da aula lado a lado (ex.: Agente/Causa | Achado Patognomônico | Exame/Critério | Conduta 1ª Linha / Pegadinha) — excelente para memorização global!\n\n"
        f"===FECHAMENTO===\n"
        f"1. Um bloco `# [purple_background] 🔀 SÍNTESE FINAL & DIAGNÓSTICOS DIFERENCIAIS CRUZADOS` seguido de `:::colunas` ou `:::callout` destacando as confusões clássicas entre os tópicos desta aula que mais derrubam candidatos na {banca}.\n"
        f"2. Um **Checklist Final Integrado de Véspera** (`- [ ] ...`) com 5 a 7 pontos de ouro cobrindo a aula inteira.\n\n"
        f"{f'DIRETRIZ EXTRA DO ALUNO: {instrucao_geral}' if instrucao_geral.strip() else ''}\n\n"
        f"TÓPICOS JÁ CONSTRUÍDOS QUE SERÃO ENCAIXADOS NO MEIO:\n{esqueletos[:18000]}"
    )

    resp = ai_engine.executar_chamada_ia(
        contents=prompt,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        zero_thinking=True,
        timeout_ms=55_000,
        api_key=api_key,
        modelo_override=modelo or None,
    )
    texto = (resp.text or "").strip() if resp else ""

    bloco_ab_txt = ""
    bloco_fe_txt = ""
    if "===ABERTURA===" in texto and "===FECHAMENTO===" in texto:
        _, resto = texto.split("===ABERTURA===", 1)
        bloco_ab_txt, bloco_fe_txt = resto.split("===FECHAMENTO===", 1)
    elif "===FECHAMENTO===" in texto:
        bloco_ab_txt, bloco_fe_txt = texto.split("===FECHAMENTO===", 1)
    else:
        bloco_ab_txt = texto

    doc_ab = parsear_notion_dsl_para_doc(bloco_ab_txt.strip(), titulo_fallback=titulo_pagina, icone_fallback=icone_pagina) if bloco_ab_txt.strip() else {}
    doc_fe = parsear_notion_dsl_para_doc(bloco_fe_txt.strip(), titulo_fallback=titulo_pagina, icone_fallback=icone_pagina) if bloco_fe_txt.strip() else {}

    return montar_doc_unificado_secoes(
        titulo_pagina=titulo_pagina,
        icone_pagina=icone_pagina,
        secoes_prontas=secoes_prontas,
        blocos_abertura=doc_ab.get("blocos") or [],
        blocos_fechamento=doc_fe.get("blocos") or [],
        legenda_custom=doc_ab.get("legenda") or "",
    )


# ========================
# EDITOR POR PARTES (IGUAL FLASHCARDS: SELEÇÃO POR MOUSE + REFINAMENTO CIRÚRGICO EM 2–4s)
# ========================
def blocos_api_para_notion_doc(pag_lida: dict) -> dict:
    """
    Converte uma página real lida da API do Notion diretamente em `notion_doc` editável (0 ms),
    preservando headings coloridos, callouts, colunas, tabelas, listas, toggles e imagens originais!
    """
    meta = pag_lida.get("meta") or {}
    blocos_api = pag_lida.get("blocos") or []
    imagens_mapa = dict(pag_lida.get("imagens_mapa") or {})

    def _itens_de_filhos(lista: list[dict]) -> list[Any]:
        itens: list[Any] = []
        for b in lista or []:
            bt = b.get("type", "")
            bd = b.get(bt, {}) or {}
            tx = _rich_text_api_para_md(bd.get("rich_text", [])).strip()
            subs = [
                _rich_text_api_para_md((sb.get(sb.get("type", ""), {}) or {}).get("rich_text", [])).strip()
                for sb in (b.get("_children") or [])
            ]
            subs = [s for s in subs if s]
            if tx:
                itens.append({"texto": tx, "subitens": subs} if subs else tx)
        return itens

    def _conv_callout(blk: dict) -> dict:
        bd = blk.get("callout") or {}
        ic = (bd.get("icon") or {}).get("emoji", "💡")
        cor = _normalizar_cor_notion(bd.get("color"), "gray_background")
        tx = _rich_text_api_para_md(bd.get("rich_text", [])).strip()
        its = _itens_de_filhos(blk.get("_children") or [])
        out: dict[str, Any] = {"tipo": "callout", "icone": ic, "cor": cor, "titulo": "", "texto": tx}
        if its:
            out["itens"] = its
        return out

    def _conv_lista_blocos(lista: list[dict]) -> list[dict]:
        out: list[dict] = []
        i = 0
        while i < len(lista):
            blk = lista[i]
            bt = blk.get("type", "")
            bd = blk.get(bt, {}) or {}
            filhos = blk.get("_children") or []
            cor = _normalizar_cor_notion(bd.get("color"), "default")
            tx = _rich_text_api_para_md(bd.get("rich_text", [])).strip()

            if bt in ("heading_1", "heading_2", "heading_3"):
                out.append({"tipo": f"h{bt[-1]}", "texto": tx, "cor": cor})
                if filhos:
                    out.extend(_conv_lista_blocos(filhos))
            elif bt == "divider":
                out.append({"tipo": "divider"})
            elif bt == "callout":
                out.append(_conv_callout(blk))
            elif bt == "column_list":
                cols_conv = []
                for col in filhos[:2]:
                    c_ch = col.get("_children") or []
                    if c_ch and c_ch[0].get("type") == "callout":
                        cols_conv.append(_conv_callout(c_ch[0]))
                    else:
                        its_c = _itens_de_filhos(c_ch)
                        cols_conv.append({"tipo": "callout", "icone": "📌", "cor": "gray_background", "titulo": "", "itens": its_c})
                if len(cols_conv) == 2:
                    out.append({"tipo": "colunas", "esquerda": cols_conv[0], "direita": cols_conv[1]})
                elif len(cols_conv) == 1:
                    out.append(cols_conv[0])
            elif bt == "table":
                rows_raw = [
                    [_rich_text_api_para_md(c).replace("\n", " ").strip() for c in (r.get("table_row") or {}).get("cells", [])]
                    for r in filhos
                    if r.get("type") == "table_row"
                ]
                if rows_raw:
                    cols_hdr = rows_raw[0]
                    linhas_t = [{"cor": "default", "celulas": r} for r in rows_raw[1:]]
                    out.append({"tipo": "tabela", "cor_cabecalho": "blue_background", "colunas": cols_hdr, "linhas": linhas_t})
            elif bt in ("bulleted_list_item", "numbered_list_item"):
                ordenada = bt == "numbered_list_item"
                buf_l = []
                while i < len(lista) and lista[i].get("type") == bt:
                    buf_l.append(lista[i])
                    i += 1
                its_l = _itens_de_filhos(buf_l)
                if its_l:
                    out.append({"tipo": "lista", "ordenada": ordenada, "itens": its_l})
                continue
            elif bt == "to_do":
                buf_ck = []
                while i < len(lista) and lista[i].get("type") == "to_do":
                    d_ck = lista[i].get("to_do") or {}
                    buf_ck.append({"checked": bool(d_ck.get("checked")), "texto": _rich_text_api_para_md(d_ck.get("rich_text", [])).strip()})
                    i += 1
                out.append({"tipo": "checklist", "itens": buf_ck})
                continue
            elif bt == "toggle":
                out.append({"tipo": "toggle", "titulo": tx or "Detalhes", "cor": cor, "itens": _itens_de_filhos(filhos)})
            elif bt == "image":
                img_id = blk.get("_img_id", "")
                url = (bd.get("external") or {}).get("url") or (bd.get("file") or {}).get("url") or ""
                cap = "".join(r.get("plain_text", "") for r in (bd.get("caption") or [])).strip()
                if img_id or url:
                    out.append({
                        "tipo": "imagem",
                        "img_id": img_id,
                        "url": url,
                        "kind": bd.get("type", "external"),
                        "caption": cap,
                    })
            elif bt == "quote" and tx:
                out.append({"tipo": "callout", "icone": "💬", "cor": "gray_background", "titulo": "", "texto": tx})
            elif tx:
                out.append({"tipo": "paragrafo", "texto": tx})
                if filhos:
                    out.extend(_conv_lista_blocos(filhos))
            i += 1
        return out

    blocos_doc = _conv_lista_blocos(blocos_api)
    if not blocos_doc and pag_lida.get("markdown"):
        return parsear_notion_dsl_para_doc(
            pag_lida["markdown"],
            titulo_fallback=meta.get("titulo", "Resumo"),
            icone_fallback=meta.get("icone", "🩺"),
            imagens_mapa=imagens_mapa,
        )
    doc_out: dict[str, Any] = {
        "titulo": meta.get("titulo", "Resumo"),
        "icone": meta.get("icone", "🩺"),
        "legenda": "",
        "incluir_sumario": True,
        "blocos": blocos_doc,
    }
    if imagens_mapa:
        doc_out["imagens_mapa"] = imagens_mapa
    return doc_out


def agrupar_blocos_em_partes(doc: dict) -> list[dict]:
    """
    Agrupa `doc["blocos"]` em partes/seções lógicas (por H1/H2, ou grupos de 4 blocos se não houver headings)
    para edição individual com IA e seleção por mouse igual aos flashcards!
    Retorna lista de `{"idx": int, "titulo": str, "start": int, "end": int, "blocos": list[dict]}`.
    """
    blocos = doc.get("blocos") or []
    if not blocos:
        return []

    has_h1 = any(isinstance(b, dict) and b.get("tipo") == "h1" for b in blocos)
    has_h2 = any(isinstance(b, dict) and b.get("tipo") == "h2" for b in blocos)
    split_tipos = ("h1",) if has_h1 else (("h2",) if has_h2 else ("h3",))

    # Se tiver apenas 1 H1 mas vários H2, quebra por H1 e H2 para partes mais granulares!
    h1_count = sum(1 for b in blocos if isinstance(b, dict) and b.get("tipo") == "h1")
    h2_count = sum(1 for b in blocos if isinstance(b, dict) and b.get("tipo") == "h2")
    if h1_count <= 2 and h2_count >= 2:
        split_tipos = ("h1", "h2")

    partes: list[dict] = []
    cur_start = 0
    cur_titulo = "Abertura / Visão Geral"
    cur_blocos: list[dict] = []

    def _flush(end_idx: int):
        # Ignora partes compostas só por divider
        uteis = [b for b in cur_blocos if isinstance(b, dict) and b.get("tipo") != "divider"]
        if uteis:
            partes.append({
                "idx": len(partes) + 1,
                "titulo": cur_titulo,
                "start": cur_start,
                "end": end_idx,
                "blocos": list(cur_blocos),
            })

    for idx, blk in enumerate(blocos):
        bt = (blk.get("tipo") or "").lower() if isinstance(blk, dict) else ""
        if bt in split_tipos:
            if cur_blocos:
                _flush(idx)
            cur_start = idx
            cur_titulo = str(blk.get("texto") or f"Parte {len(partes) + 1}").strip()
            cur_blocos = [blk]
        else:
            cur_blocos.append(blk)

    if cur_blocos:
        _flush(len(blocos))

    # Fallback: se tudo caiu em 1 parte gigante (> 8 blocos) sem headings suficientes, divide a cada 5 blocos
    if len(partes) == 1 and len(blocos) > 8:
        partes = []
        step = 5
        for st_i in range(0, len(blocos), step):
            sl = blocos[st_i : st_i + step]
            first_txt = next(
                (str(b.get("texto") or b.get("titulo") or "").strip() for b in sl if isinstance(b, dict) and (b.get("texto") or b.get("titulo"))),
                f"Parte {len(partes) + 1}",
            )
            partes.append({
                "idx": len(partes) + 1,
                "titulo": first_txt[:65],
                "start": st_i,
                "end": min(len(blocos), st_i + step),
                "blocos": sl,
            })

    return partes


def notion_parte_para_html(
    blocos_parte: list[dict],
    modo_escuro: bool = False,
    imagens_mapa: dict | None = None,
    imagens_bytes_cache: dict[str, tuple[bytes, str]] | None = None,
    trecho_label: str = "",
    comment_label: str = "",
) -> str:
    """Renderiza APENAS uma parte/seção do resumo Notion pronta para seleção com o mouse."""
    sel_attrs = (
        f' data-trecho-label="{html.escape(trecho_label)}" data-comment-label="{html.escape(comment_label)}"'
        if trecho_label
        else ""
    )
    corpo = "".join(
        _render_bloco_doc_html(b, modo_escuro, imagens_mapa=imagens_mapa, imagens_bytes_cache=imagens_bytes_cache)
        for b in (blocos_parte or [])
    )
    return f'{_notion_css_base(modo_escuro)}<div class="notion-page res-selectable-notion" style="padding:1.15rem 1.35rem;margin:0;"{sel_attrs}>{corpo}</div>'


def refinar_parte_notion_stream_ia(
    api_key: str,
    titulo_pagina: str,
    parte_titulo: str,
    blocos_parte: list[dict],
    instrucao: str,
    banca: str,
    imagens_mapa: dict | None = None,
    modelo: str = "",
    trecho_alvo: str = "",
) -> Iterator[tuple[list[dict], bool]]:
    """
    Refinamento cirúrgico ULTRA-RÁPIDO (2–4s!) de APENAS 1 parte/seção do resumo Notion:
    envia somente os blocos daquela parte + o `trecho_alvo` selecionado com o mouse,
    retornando a lista atualizada de blocos daquela parte sem tocar no restante do resumo!
    """
    im_map = dict(imagens_mapa or {})
    dsl_parte_raw = notion_doc_para_dsl({"titulo": parte_titulo, "blocos": blocos_parte, "imagens_mapa": im_map})
    dsl_parte = "\n".join(l for l in dsl_parte_raw.splitlines() if not l.startswith("@META") and not l.startswith("@LEGENDA")).strip()

    bloco_alvo = (
        f"TRECHO EXATO SELECIONADO PELO ALUNO COM O MOUSE (O PONTO A ALTERAR ESTÁ EXCLUSIVAMENTE AQUI):\n"
        f">>> {trecho_alvo.strip()} <<<\n\n"
        f"REGRA CIRÚRGICA ESTRITA: localize esse trecho específico nesta parte, altere APENAS ali e mantenha todo o restante da parte (inclusive eventuais `:::imagem`) 100% intacto.\n\n"
        if (trecho_alvo or "").strip()
        else ""
    )

    prompt = (
        f"TAREFA: Edição cirúrgica de APENAS UMA SEÇÃO ('{parte_titulo}') da aula '{titulo_pagina}' (banca foco: {banca}).\n"
        f"Regras obrigatórias:\n"
        f"1. Devolva APENAS os blocos desta seção atualizados em **Notion-Markdown Pro** (NÃO inclua `@META`, `@LEGENDA`, sumário nem outras seções da aula).\n"
        f"2. Preserve todas as diretivas `:::imagem` desta seção e tudo que o aluno não pediu para mudar.\n\n"
        f"{bloco_alvo}"
        f"INSTRUÇÃO DO ALUNO PARA ESTA PARTE:\n{instrucao}\n\n"
        f"CONTEÚDO ATUAL DESTA PARTE:\n{dsl_parte[:14000]}"
    )

    buffer = ""
    ultimo_emit_len = 0
    for chunk in ai_engine.executar_chamada_ia_stream(
        contents=prompt,
        task_tier=ai_engine.TIER_CAMADA_2_FLASH,
        system_instruction=PROMPT_SISTEMA_NOTION_OURO,
        zero_thinking=True,
        timeout_ms=45_000,
        api_key=api_key,
        modelo_override=modelo or None,
    ):
        buffer += chunk
        if (len(buffer) - ultimo_emit_len) >= 140 or ":::\n" in chunk or "\n#" in chunk:
            ultimo_emit_len = len(buffer)
            doc_p = parsear_notion_dsl_para_doc(buffer, titulo_fallback=parte_titulo, imagens_mapa=im_map)
            if doc_p.get("blocos"):
                yield doc_p["blocos"], False

    doc_f = parsear_notion_dsl_para_doc(buffer, titulo_fallback=parte_titulo, imagens_mapa=im_map)
    yield (doc_f.get("blocos") or list(blocos_parte)), True


def _subdividir_secoes_grandes(secoes: list[dict], max_chars: int = 2400) -> list[dict]:
    """Quebra seções muito longas em sub-blocos equilibrados pelos subtítulos internos (ex.: Diagnóstico:, Tratamento:)."""
    sub_pat = re.compile(
        r"^(?:\*{0,2}[A-ZÀ-Ú0-9][^\n]{2,70}:\*{0,2}|\*{0,2}(?:Diagnóstico|Tratamento|Clínica|Fisiopatologia|Epidemiologia|Manifestações|Formas clínicas|Classificação|Complicações|Exames|Conduta|TTO|DX)\b[^\n]{0,60}\*{0,2})$",
        re.IGNORECASE,
    )
    saida: list[dict] = []
    for sec in secoes or []:
        md = (sec.get("markdown") or "").strip()
        if len(md) <= max_chars:
            saida.append(dict(sec))
            continue
        blocos_txt: list[tuple[str, list[str]]] = []
        tit_cur = sec.get("titulo", "Tópico")
        buf: list[str] = []
        for ln in md.splitlines():
            s = ln.strip()
            eh_sub = bool(s and not s.startswith(("-", "*", "•", "|", ">")) and not re.match(r"^\d+\.", s) and sub_pat.match(s))
            if eh_sub and sum(len(x) for x in buf) >= 900:
                blocos_txt.append((tit_cur, buf))
                tit_cur = f"{sec.get('titulo', 'Tópico')} — {s.rstrip(':').strip()[:48]}"
                buf = [ln]
            else:
                buf.append(ln)
        if buf:
            blocos_txt.append((tit_cur, buf))
        if len(blocos_txt) <= 1:
            saida.append(dict(sec))
            continue
        for sub_i, (sub_tit, sub_lns) in enumerate(blocos_txt, 1):
            sub_md = "\n".join(sub_lns).strip()
            imgs_sub = [im_id for im_id in (sec.get("imagens_ids") or []) if im_id in sub_md]
            saida.append({
                "idx": len(saida) + 1,
                "nivel": sec.get("nivel", 1),
                "titulo": sub_tit,
                "markdown": sub_md,
                "imagens_ids": imgs_sub if imgs_sub else (sec.get("imagens_ids") or [] if sub_i == 1 else []),
            })
    for i_f, item_f in enumerate(saida, 1):
        item_f["idx"] = i_f
    return saida


def auditar_perdas_resumo(md_original: str, doc_gerado: dict) -> list[str]:
    """Compara em <5ms (Python puro) termos-chave do original (negritos e siglas) contra o resumo gerado."""
    if not (md_original or "").strip() or not isinstance(doc_gerado, dict):
        return []
    md_novo_norm = srs_engine.normalizar_sem_acento(notion_doc_para_markdown(doc_gerado))
    candidatos: list[str] = []
    # 1) Termos em negrito no original (2 a 45 chars)
    for m in re.findall(r"\*\*([^*]{3,45})\*\*", md_original):
        limpo = re.sub(r"[^\wÀ-ÿ\s/-]", "", m).strip()
        if len(limpo) >= 4 and len(limpo.split()) <= 4:
            candidatos.append(limpo)
    # 2) Siglas médicas em maiúscula (3 a 10 chars)
    stop_sig = {"NAO", "COM", "POR", "QUE", "MAS", "DOS", "DAS", "PARA", "MAIS", "COMO", "TIPO", "TODO", "TODOS", "SEMPRE", "NUNCA", "PODE", "APENAS", "ENTRETANTO", "OBS", "NOTA"}
    for sig in re.findall(r"\b[A-Z]{3,10}\b", md_original):
        if sig not in stop_sig:
            candidatos.append(sig)

    faltando: list[str] = []
    vistos: set[str] = set()
    for termo in candidatos:
        tn = srs_engine.normalizar_sem_acento(termo)
        if not tn or len(tn) < 3 or tn in vistos:
            continue
        vistos.add(tn)
        # Considera presente se o termo inteiro ou a palavra principal (>=5 chars) aparecer no gerado
        palavras = [p for p in tn.split() if len(p) >= 4]
        presente = (tn in md_novo_norm) or (bool(palavras) and all(p in md_novo_norm for p in palavras))
        if not presente:
            faltando.append(termo)
            if len(faltando) >= 15:
                break
    return faltando


def aprofundar_aula_paralelo_ia(
    api_key: str,
    pag_lida: dict,
    banca: str = "USP / ENARE",
    foco_extra: str = "",
    modelo: str = "",
    max_workers: int = 3,
) -> dict:
    """
    Divisão inteligente Código x IA:
    - Python divide a aula em tópicos independentes e gerencia estrutura/cores/imagens.
    - IA foca 100% em profundidade médica (doses, critérios, fisiopatologia, pegadinhas) em paralelo (3 tópicos por vez),
      eliminando cortes por limite de tokens e acelerando 3x.
    """
    meta = pag_lida.get("meta") or {}
    titulo_pag = meta.get("titulo") or "Resumo"
    icone_pag = meta.get("icone") or "🩺"
    secoes = pag_lida.get("secoes") or []
    secoes = _subdividir_secoes_grandes(secoes, max_chars=2000)
    imgs_orig = pag_lida.get("imagens") or []
    imagens_mapa = dict(pag_lida.get("imagens_mapa") or {})

    # Se a aula tiver menos de 2 seções, usa o documento inteiro como 1 bloco
    if len(secoes) < 2:
        doc_base = formatar_notion_doc_deterministico(blocos_api_para_notion_doc(pag_lida))
        doc_enr, _ = enriquecer_resumo_por_fora_ia(api_key, doc_base, banca=banca, instrucao_extra=foco_extra, modelo=modelo)
        return doc_enr

    mapa_nomes = [s["titulo"] for s in secoes]
    instrucao_medica = (
        "MODO ENRIQUECIMENTO DE ALTO RENDIMENTO (LIMPO E SEM TEXTÃO): "
        "1) PRESERVE 100% dos fatos, regras, exceções, porcentagens, mnemônicos e síndromes do original. "
        "2) TRATAMENTO OBRIGATÓRIO: se o tópico envolver doença/condição clínica, SEMPRE entregue ao final um bloco dedicado de "
        "`✅ Tratamento & Conduta` (1ª linha, doses-chave, manutenção e contraindicações absolutas em !!...!!) — NUNCA comprima ou omita o tratamento no final. "
        "3) ENRIQUECER SEM CARREGAR: adicione apenas o que realmente cai em prova (doses essenciais, pegadinhas 🎯, diferenciais objetivos). "
        "Use frases telegráficas (máximo 1 a 2 linhas por bullet), ZERO enrolação e ZERO parágrafos longos. "
        "4) FORMATAÇÃO LIMPA: NUNCA use `**` dentro de `!!...!!` (escreva `!!texto crítico!!`, nunca `!!**texto**!!`). "
        "Use emoji temático variado no H1 de cada doença (NÃO repita `🚨` em todos os H1). "
        "Use sempre `icon=<emoji> color=<cor_background> title=\"...\"`. Sinalize correções médicas com ⚠️ (antes: ...)."
        + (f"\nPEDIDO EXTRA DO ALUNO: {foco_extra.strip()}" if foco_extra.strip() else "")
    )

    def _processar_secao(sec: dict) -> tuple[int, dict]:
        imgs_sec = [im for im in imgs_orig if im["id"] in set(sec.get("imagens_ids") or [])]
        cor_h1 = CORES_H1_MODULAR[(max(1, sec["idx"]) - 1) % len(CORES_H1_MODULAR)]
        mapa_linhas = [
            f"{i_m}. {t_m}{'  👈 [TÓPICO ATUAL QUE VOCÊ ESTÁ ESCREVENDO]' if i_m == sec['idx'] else ''}"
            for i_m, t_m in enumerate(mapa_nomes, 1)
        ]
        bloco_mapa = "\n".join(mapa_linhas) if mapa_linhas else f"1. {sec['titulo']} 👈 [TÓPICO ATUAL]"
        bloco_imgs, partes_visuais, _ = _montar_contexto_imagens_ia(
            imgs_sec, modo_imagens="todas" if imgs_sec else "nenhuma"
        )
        conteudo_sec = sec.get("markdown", "")
        eh_novo_topico = not (conteudo_sec or "").strip()
        bloco_base = (
            f"CONTEÚDO ORIGINAL DESTE TÓPICO (preserve 100% dos acertos, doses e mnemônicos; sinalize correções com ⚠️):\n{conteudo_sec[:22000]}"
            if not eh_novo_topico
            else f"ESTE É UM TÓPICO NOVO ADICIONADO PELO ALUNO AO CAPÍTULO '{titulo_pag}': crie o conteúdo completo do zero com altíssimo rendimento para {banca}."
        )
        eh_bloco_tto = bool(re.search(r"tratam|condut|manej|terap|\btto\b", sec.get("titulo", ""), re.I))
        if eh_bloco_tto or " — " not in sec.get("titulo", ""):
            diretriz_subbloco = (
                "ESTE BLOCO CONTÉM O TRATAMENTO: entregue o Protocolo Completo de Terapêutica & Manutenção nas 4 camadas obrigatórias "
                "(1. Base & Manutenção Contínua + Monitorização; 2. Estratificação por Gravidade/Órgão-Alvo; 3. Indução vs. Manutenção com 1ª/2ª linha; "
                "4. Contraindicações Absolutas em !!...!! com o raciocínio fisiopatológico do PORQUÊ). Preserve 100% das observações do aluno!"
            )
        else:
            diretriz_subbloco = (
                "ESTE SUB-BLOCO É DE BASE/DIAGNÓSTICO (O tratamento desta doença está sendo gerado em outro sub-bloco dedicado): "
                "foque 100% em aprofundar fisiopatologia, critérios, escores, classificações, anticorpos e pegadinhas 🎯 sem repetir o tratamento aqui."
            )
        prompt = (
            f"TAREFA MODULAR DE ALTA QUALIDADE: Construir a **Seção {sec['idx']} de {len(secoes)}** da aula **{titulo_pag}** em **Notion-Markdown Pro**.\n"
            f"- Banca Foco: {banca}\n"
            f"- Objetivo / Instrução do aluno: {instrucao_medica}\n"
            f"- Diretriz deste sub-bloco: {diretriz_subbloco}\n\n"
            f"MAPA COMPLETO DOS TÓPICOS DESTA AULA (para continuidade narrativa e diferenciais cruzados):\n"
            f"{bloco_mapa}\n\n"
            f"REGRAS DE QUALIDADE MÁXIMA E ENCAIXE CONTÍNUO:\n"
            f"1. Dedique 100% da sua criatividade e didática APENAS ao tópico **{sec['titulo']}** — seja completo, visualmente agradável, escaneável e memorável (use callouts semânticos variados, `:::colunas` lado a lado quando houver pares/diferenciais, tabelas coloridas para critérios/doses/classificações e pegadinhas 🎯).\n"
            f"2. Comece DIRETAMENTE com `# [{cor_h1}] <Emoji temático> {sec['titulo']}` (NÃO inclua `@LEGENDA`, NÃO crie introdução genérica da aula inteira e NÃO crie checklist final da página — esses elementos serão unificados automaticamente ao juntar os tópicos!).\n"
            f"3. Quando relevante para prova, faça pontes breves e naturais com os tópicos irmãos listados no mapa acima (ex.: diferenciando de outro tópico da mesma aula).\n"
            f"4. PROIBIDO texto superficial ou resumido demais: entregue um material de estudo realmente rico, didático e gostoso de revisar.\n"
            f"{bloco_imgs}\n"
            f"{bloco_base}"
        )
        contents: Any = [prompt] + partes_visuais if partes_visuais else prompt
        try:
            resp = ai_engine.executar_chamada_ia(
                contents=contents,
                task_tier=ai_engine.TIER_CAMADA_2_FLASH,
                system_instruction=PROMPT_SISTEMA_NOTION_OURO,
                zero_thinking=False,
                thinking_level="low",
                max_output_tokens=8192,
                timeout_ms=90_000,
                api_key=api_key,
                modelo_override=modelo or None,
            )
            doc_sec = parsear_notion_dsl_para_doc(
                resp.text or "",
                titulo_fallback=sec["titulo"],
                icone_fallback=icone_pag,
                imagens_mapa=imagens_mapa,
            )
        except Exception:
            doc_sec = parsear_notion_dsl_para_doc(
                sec.get("markdown", ""),
                titulo_fallback=sec["titulo"],
                icone_fallback=icone_pag,
                imagens_mapa=imagens_mapa,
            )
        return sec["idx"], {"titulo": sec["titulo"], "doc": formatar_notion_doc_deterministico(doc_sec)}

    resultados: dict[int, dict] = {}
    workers = max(1, min(int(max_workers), len(secoes)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_processar_secao, s) for s in secoes]
        for fut in concurrent.futures.as_completed(futs):
            idx_s, item_s = fut.result()
            resultados[idx_s] = item_s

    secoes_ord = [resultados[k] for k in sorted(resultados.keys())]
    doc_unif = montar_doc_unificado_secoes(titulo_pag, icone_pag, secoes_ord)
    if imagens_mapa:
        doc_unif["imagens_mapa"] = {**imagens_mapa, **(doc_unif.get("imagens_mapa") or {})}
    doc_unif = formatar_notion_doc_deterministico(doc_unif)
    try:
        doc_unif, _ = enriquecer_resumo_por_fora_ia(api_key, doc_unif, banca=banca, instrucao_extra=foco_extra, modelo=modelo)
    except Exception:
        pass
    doc_final = formatar_notion_doc_deterministico(doc_unif)
    doc_final["_auditoria_perdas"] = auditar_perdas_resumo(pag_lida.get("markdown", ""), doc_final)
    return doc_final
