import base64
import html
import json
import os
import re
import sqlite3
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import streamlit as st

from srs_engine import indexar_acervo, limpar_html_card, normalizar_tags, texto_plano_card

ACERVO_LOCAL = Path("acervo_anki.json")
DADOS_LOCAL = Path("dados_estudos.json")
BACKUP_LOCAL = Path("backup_acervo_anterior.json")

# Whitelist estrita: BLOQUEIA qualquer ação destrutiva (ex: deleteNotes, deleteDecks)
ALLOWED_ANKI_ACTIONS = {
    "version",
    "deckNames",
    "createDeck",
    "modelNames",
    "findNotes",
    "notesInfo",
    "getNumCardsReviewedToday",
    "addNotes",
    "updateNoteFields",
    "addTags",
    "sync",
}


def anki_connect_invoke(action: str, params: dict | None = None, url: str = "http://127.0.0.1:8765", timeout: int = 5) -> Any:
    """Executa uma chamada JSON-RPC segura para o AnkiConnect (apenas ações não-destrutivas)."""
    if action not in ALLOWED_ANKI_ACTIONS:
        raise PermissionError(f"Ação bloqueada por segurança (somente leitura/adição permitida): {action}")
    payload = json.dumps({"action": action, "version": 6, "params": params or {}}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if res.get("error"):
            raise RuntimeError(res["error"])
        return res.get("result")


def check_anki_connection(url: str = "http://127.0.0.1:8765") -> tuple[bool, str]:
    """Verifica se o AnkiConnect está acessível em tempo real."""
    try:
        version = anki_connect_invoke("version", url=url, timeout=2)
        return True, f"AnkiConnect v{version} conectado"
    except Exception as e:
        return False, str(e)


def get_anki_decks(url: str = "http://127.0.0.1:8765") -> list[str]:
    try:
        decks = anki_connect_invoke("deckNames", url=url, timeout=3)
        return sorted(decks) if decks else ["Residencia_OS_Inbox"]
    except Exception:
        return ["Residencia_OS_Inbox"]


def get_anki_models(url: str = "http://127.0.0.1:8765") -> list[str]:
    try:
        models = anki_connect_invoke("modelNames", url=url, timeout=3)
        return models or ["Básico", "Basic"]
    except Exception:
        return ["Básico", "Basic"]


def add_cards_to_anki(
    cards: list[dict],
    deck_name: str = "Residencia_OS_Inbox",
    url: str = "http://127.0.0.1:8765",
    allow_duplicate: bool = False,
) -> dict:
    """
    Envia cards ({frente, verso, tags}) diretamente para o Anki via AnkiConnect
    no modelo Básico (preservando todo o HTML V5 estratégico) sem apagar nada.
    """
    try:
        anki_connect_invoke("createDeck", {"deck": deck_name}, url=url, timeout=3)
    except Exception:
        pass

    models = get_anki_models(url)
    basic_model = next((m for m in models if "básico" in m.lower() or "basic" in m.lower()), "Basic")

    notes = []
    for c in cards:
        frente = limpar_html_card(c.get("frente", ""))
        verso = limpar_html_card(c.get("verso", ""))
        tags = list(dict.fromkeys(normalizar_tags(c.get("tags", [])) + ["ResidenciaOS_IA"]))
        if not frente:
            continue

        fields = (
            {"Frente": frente, "Verso": verso}
            if "básico" in basic_model.lower()
            else {"Front": frente, "Back": verso}
        )
        notes.append({
            "deckName": deck_name,
            "modelName": basic_model,
            "fields": fields,
            "options": {"allowDuplicate": allow_duplicate},
            "tags": tags,
        })

    if not notes:
        return {"enviados": 0, "duplicados_ou_erro": 0, "ids": []}

    result = anki_connect_invoke("addNotes", {"notes": notes}, url=url, timeout=10)
    ids = [r for r in (result or []) if r is not None]
    return {
        "enviados": len(ids),
        "duplicados_ou_erro": len(notes) - len(ids),
        "ids": ids,
    }


def pull_cards_from_anki(deck_name: str | None = None, url: str = "http://127.0.0.1:8765", limit: int = 2000) -> list[dict]:
    """Puxa notas reais do AnkiDesktop preservando o HTML rico."""
    query = f'deck:"{deck_name}"' if deck_name and deck_name != "Todos" else "deck:*"
    note_ids = anki_connect_invoke("findNotes", {"query": query}, url=url, timeout=8) or []
    if not note_ids:
        return []
    note_ids = note_ids[:limit]
    info_list = anki_connect_invoke("notesInfo", {"notes": note_ids}, url=url, timeout=20) or []
    extracted = []
    for info in info_list:
        fields = info.get("fields", {})
        keys = list(fields.keys())
        frente = fields[keys[0]]["value"].strip() if len(keys) >= 1 else ""
        verso = fields[keys[1]]["value"].strip() if len(keys) >= 2 else ""
        if texto_plano_card(frente):
            extracted.append({
                "frente": frente,
                "verso": verso,
                "tags": info.get("tags", []),
                "origem": f"Anki ({deck_name or 'Todos'})",
            })
    return extracted


def sync_anki_web(url: str = "http://127.0.0.1:8765") -> bool:
    """Dispara sincronização do AnkiDesktop com AnkiWeb."""
    try:
        anki_connect_invoke("sync", url=url, timeout=10)
        return True
    except Exception:
        return False


def _github_headers():
    token = ""
    try:
        token = st.secrets.get("GITHUB_TOKEN", "")
    except Exception:
        pass
    token = token or os.getenv("GITHUB_TOKEN", "")
    if not token:
        return None, None
    repo = "rrcivil7/ESTUDOS-"
    try:
        repo = st.secrets.get("GITHUB_REPO", repo)
    except Exception:
        pass
    return token, repo


def _github_ler_json(caminho_repo: str) -> Any | None:
    """Lê um JSON do GitHub suportando arquivos > 1 MB via Git Blobs API."""
    token, repo = _github_headers()
    if not (token and repo):
        return None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    url = f"https://api.github.com/repos/{repo}/contents/{caminho_repo}"
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as r:
            payload = json.loads(r.read().decode("utf-8"))
        b64_data = (payload.get("content") or "").strip()
        if not b64_data and payload.get("sha"):
            # Arquivos > 1 MB no GitHub retornam content vazio -> busca pelo Git Blobs API
            blob_url = f"https://api.github.com/repos/{repo}/git/blobs/{payload['sha']}"
            req_blob = urllib.request.Request(blob_url, headers=headers)
            with urllib.request.urlopen(req_blob, timeout=20) as rb:
                b64_data = (json.loads(rb.read().decode("utf-8")).get("content") or "").strip()
        if b64_data:
            conteudo = base64.b64decode(b64_data).decode("utf-8")
            return json.loads(conteudo)
    except Exception:
        return None
    return None


def _github_salvar_json(caminho_repo: str, conteudo_str: str, mensagem: str) -> bool:
    """Salva/atualiza um JSON no GitHub via Contents API."""
    token, repo = _github_headers()
    if not (token and repo):
        return False

    url = f"https://api.github.com/repos/{repo}/contents/{caminho_repo}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    sha_atual = None
    try:
        req_get = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req_get, timeout=8) as r:
            sha_atual = json.loads(r.read().decode("utf-8")).get("sha")
    except Exception:
        pass

    body = {
        "message": mensagem,
        "content": base64.b64encode(conteudo_str.encode("utf-8")).decode("utf-8"),
    }
    if sha_atual:
        body["sha"] = sha_atual

    try:
        req_put = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="PUT",
        )
        with urllib.request.urlopen(req_put, timeout=20):
            return True
    except Exception:
        return False


@st.cache_data(ttl=300, show_spinner=False)
def carregar_acervo_nuvem() -> list[dict]:
    """Lê o acervo permanente salvo no GitHub (suporta >1 MB) com fallback local."""
    dados = _github_ler_json("acervo_anki.json")
    if isinstance(dados, list):
        try:
            ACERVO_LOCAL.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        return dados
    if ACERVO_LOCAL.exists():
        try:
            return json.loads(ACERVO_LOCAL.read_text(encoding="utf-8"))
        except Exception:
            pass
    return []


def _github_salvar_async(caminho_repo: str, conteudo_str: str, mensagem: str):
    """Dispara o sync com o GitHub em background para nunca travar a interface do usuário."""
    token, repo = _github_headers()
    if not (token and repo):
        return

    def _worker():
        url = f"https://api.github.com/repos/{repo}/contents/{caminho_repo}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        }
        sha_atual = None
        try:
            req_get = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req_get, timeout=8) as r:
                sha_atual = json.loads(r.read().decode("utf-8")).get("sha")
        except Exception:
            pass

        body = {
            "message": mensagem,
            "content": base64.b64encode(conteudo_str.encode("utf-8")).decode("utf-8"),
        }
        if sha_atual:
            body["sha"] = sha_atual

        try:
            req_put = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers=headers,
                method="PUT",
            )
            with urllib.request.urlopen(req_put, timeout=20):
                pass
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def salvar_acervo_nuvem(acervo: list[dict]) -> bool:
    """Salva instantaneamente no disco local e sincroniza com o GitHub em segundo plano."""
    conteudo_str = json.dumps(acervo, ensure_ascii=False, separators=(",", ":"))
    ACERVO_LOCAL.write_text(conteudo_str, encoding="utf-8")
    carregar_acervo_nuvem.clear()
    _github_salvar_async("acervo_anki.json", conteudo_str, f"Sync acervo Anki ({len(acervo)} cards)")
    return True


def carregar_dados_nuvem(padrao: dict) -> dict:
    """Carrega dados de estudo (simulados, erros, SRS, resumos Notion) da nuvem ou disco local."""
    remoto = _github_ler_json("dados_estudos.json")
    if isinstance(remoto, dict):
        for k, v in padrao.items():
            if k not in remoto:
                remoto[k] = v
        try:
            DADOS_LOCAL.write_text(json.dumps(remoto, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        return remoto
    if DADOS_LOCAL.exists():
        try:
            d = json.loads(DADOS_LOCAL.read_text(encoding="utf-8"))
            for k, v in padrao.items():
                if k not in d:
                    d[k] = v
            return d
        except Exception:
            pass
    return padrao


def salvar_dados_nuvem(dados: dict) -> bool:
    """Salva instantaneamente localmente e sincroniza com o GitHub em segundo plano (zero travamento)."""
    conteudo_str = json.dumps(dados, ensure_ascii=False, indent=2)
    DADOS_LOCAL.write_text(conteudo_str, encoding="utf-8")
    _github_salvar_async("dados_estudos.json", conteudo_str, "Sync progresso de estudos (Residência OS)")
    return True


def extrair_cards_apkg(bytes_arquivo: bytes) -> list[dict]:
    """Extrai frente, verso (preservando HTML) e tags de um backup .apkg do Anki/AnkiDroid."""
    cards_extraidos = []
    with tempfile.TemporaryDirectory() as tmpdir:
        apkg_path = Path(tmpdir) / "deck.apkg"
        apkg_path.write_bytes(bytes_arquivo)
        with zipfile.ZipFile(apkg_path, "r") as z:
            db_name = "collection.anki21" if "collection.anki21" in z.namelist() else "collection.anki2"
            if db_name not in z.namelist():
                return []
            z.extract(db_name, tmpdir)
            db_path = Path(tmpdir) / db_name

        conn = sqlite3.connect(str(db_path))
        cur = conn.cursor()
        cur.execute("SELECT flds, tags FROM notes")
        for flds, tags in cur.fetchall():
            partes = flds.split("\x1f")
            frente_raw = partes[0].strip() if len(partes) > 0 else ""
            verso_raw = partes[1].strip() if len(partes) > 1 else ""
            if texto_plano_card(frente_raw):
                cards_extraidos.append({
                    "frente": frente_raw,
                    "verso": verso_raw,
                    "tags": normalizar_tags(tags),
                    "origem": "Importado (.apkg)",
                })
        conn.close()
    return cards_extraidos


def buscar_cards_relacionados(
    acervo: list[dict],
    consulta: str,
    limite: int = 12,
    indice: list[dict] | None = None,
) -> list[dict]:
    """Busca ultrarrápida (<3 ms com índice) de cards existentes para Alça Fechada e RAG."""
    palavras = [p.lower() for p in re.findall(r"\w{3,}", consulta)]
    stop = {"para", "com", "que", "uma", "sobre", "qual", "quais", "como", "mais", "dos", "das", "por", "nao", "não"}
    palavras = list(dict.fromkeys(p for p in palavras if p not in stop))[:12]
    if not palavras:
        return []
    itens = indice if indice is not None else indexar_acervo(acervo)
    resultados = []
    for item in itens:
        texto = item["search"]
        fp_low = item["fp_low"]
        score = sum(2 if p in fp_low else 1 for p in palavras if p in texto)
        if score > 0:
            resultados.append((score, item["card"]))
    resultados.sort(key=lambda x: x[0], reverse=True)
    return [c for _, c in resultados[:limite]]


def criar_backup_acervo(acervo: list[dict]) -> bool:
    """Salva uma cópia de segurança antes de qualquer operação de zerar/substituir."""
    if not acervo:
        return False
    try:
        BACKUP_LOCAL.write_text(json.dumps(acervo, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


def restaurar_backup_acervo() -> list[dict] | None:
    """Restaura o último backup salvo antes de uma limpeza/substituição."""
    if not BACKUP_LOCAL.exists():
        return None
    try:
        return json.loads(BACKUP_LOCAL.read_text(encoding="utf-8"))
    except Exception:
        return None
