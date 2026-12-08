import base64
import html
import json
import os
import re
import sqlite3
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import streamlit as st

ACERVO_LOCAL = Path("acervo_anki.json")
BACKUP_LOCAL = Path("backup_acervo_anterior.json")

# Whitelist estrita: BLOQUEIA qualquer ação destrutiva (ex: deleteNotes, deleteDecks, updateNoteFields)
ALLOWED_ANKI_ACTIONS = {
    "version",
    "deckNames",
    "createDeck",
    "modelNames",
    "findNotes",
    "notesInfo",
    "getNumCardsReviewedToday",
    "addNotes",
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
        return sorted(decks) if decks else ["Default"]
    except Exception:
        return ["Default"]


def get_anki_models(url: str = "http://127.0.0.1:8765") -> list[str]:
    try:
        models = anki_connect_invoke("modelNames", url=url, timeout=3)
        return models or ["Básico", "Basic", "Omissão de Palavras", "Cloze"]
    except Exception:
        return ["Básico", "Basic", "Omissão de Palavras", "Cloze"]


def add_cards_to_anki(
    cards: list[dict],
    deck_name: str = "Default",
    url: str = "http://127.0.0.1:8765",
    allow_duplicate: bool = False,
) -> dict:
    """
    Envia uma lista de cards ({frente, verso, tags}) diretamente para o Anki via AnkiConnect.
    Detecta automaticamente se o card é Cloze ({{c1::...}}) ou Básico.
    """
    models = get_anki_models(url)
    cloze_model = next((m for m in models if "cloze" in m.lower() or "omiss" in m.lower()), "Cloze")
    basic_model = next((m for m in models if "basic" in m.lower() or "básico" in m.lower()), "Basic")

    notes = []
    for c in cards:
        frente = c.get("frente", "").strip()
        verso = c.get("verso", "").strip()
        tags = c.get("tags", [])
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split() if t.strip()]

        is_cloze = bool(re.search(r"\{\{c\d+::", frente))
        if is_cloze:
            notes.append({
                "deckName": deck_name,
                "modelName": cloze_model,
                "fields": {"Texto": frente, "Extra": verso} if "omiss" in cloze_model.lower() else {"Text": frente, "Back Extra": verso},
                "options": {"allowDuplicate": allow_duplicate},
                "tags": tags,
            })
        else:
            notes.append({
                "deckName": deck_name,
                "modelName": basic_model,
                "fields": {"Frente": frente, "Verso": verso} if "básico" in basic_model.lower() else {"Front": frente, "Back": verso},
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


def pull_cards_from_anki(deck_name: str | None = None, url: str = "http://127.0.0.1:8765", limit: int = 500) -> list[dict]:
    """Puxa notas reais do AnkiDesktop via AnkiConnect."""
    query = f'deck:"{deck_name}"' if deck_name and deck_name != "Todos" else "deck:*"
    note_ids = anki_connect_invoke("findNotes", {"query": query}, url=url, timeout=8) or []
    if not note_ids:
        return []
    note_ids = note_ids[:limit]
    info_list = anki_connect_invoke("notesInfo", {"notes": note_ids}, url=url, timeout=15) or []
    extracted = []
    for info in info_list:
        fields = info.get("fields", {})
        keys = list(fields.keys())
        frente = html.unescape(re.sub(r"<[^>]+>", " ", fields[keys[0]]["value"])).strip() if len(keys) >= 1 else ""
        verso = html.unescape(re.sub(r"<[^>]+>", " ", fields[keys[1]]["value"])).strip() if len(keys) >= 2 else ""
        if frente:
            extracted.append({
                "frente": re.sub(r"\s+", " ", frente),
                "verso": re.sub(r"\s+", " ", verso),
                "tags": info.get("tags", []),
                "origem": f"AnkiConnect ({deck_name or 'Todos'})",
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


@st.cache_data(ttl=300, show_spinner=False)
def carregar_acervo_nuvem() -> list[dict]:
    """Lê o acervo permanente salvo no GitHub (ou local como fallback)."""
    token, repo = _github_headers()
    if token and repo:
        url = f"https://api.github.com/repos/{repo}/contents/acervo_anki.json"
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                payload = json.loads(r.read().decode("utf-8"))
                conteudo = base64.b64decode(payload["content"]).decode("utf-8")
                dados = json.loads(conteudo)
                ACERVO_LOCAL.write_text(conteudo, encoding="utf-8")
                return dados
        except Exception:
            pass
    if ACERVO_LOCAL.exists():
        try:
            return json.loads(ACERVO_LOCAL.read_text(encoding="utf-8"))
        except Exception:
            pass
    return []


def salvar_acervo_nuvem(acervo: list[dict]) -> bool:
    """Sincroniza o acervo de flashcards localmente e no GitHub."""
    conteudo_str = json.dumps(acervo, ensure_ascii=False, indent=2)
    ACERVO_LOCAL.write_text(conteudo_str, encoding="utf-8")
    carregar_acervo_nuvem.clear()

    token, repo = _github_headers()
    if not (token and repo):
        return False

    url = f"https://api.github.com/repos/{repo}/contents/acervo_anki.json"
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
        "message": f"Sync acervo Anki ({len(acervo)} cards)",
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
        with urllib.request.urlopen(req_put, timeout=12):
            return True
    except Exception:
        return False


def extrair_cards_apkg(bytes_arquivo: bytes) -> list[dict]:
    """Extrai frente, verso e tags diretamente de um backup .apkg do Anki/AnkiDroid."""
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
            frente_raw = partes[0] if len(partes) > 0 else ""
            verso_raw = partes[1] if len(partes) > 1 else ""
            frente = html.unescape(re.sub(r"<[^>]+>", " ", frente_raw)).strip()
            verso = html.unescape(re.sub(r"<[^>]+>", " ", verso_raw)).strip()
            frente = re.sub(r"\s+", " ", frente)
            verso = re.sub(r"\s+", " ", verso)
            if frente:
                cards_extraidos.append({
                    "frente": frente,
                    "verso": verso,
                    "tags": [t for t in (tags or "").strip().split() if t],
                    "origem": "Importado (.apkg)",
                })
        conn.close()
    return cards_extraidos


def buscar_cards_relacionados(acervo: list[dict], consulta: str, limite: int = 8) -> list[dict]:
    """Busca cards existentes no acervo para evitar duplicatas na geração com IA."""
    palavras = [p.lower() for p in re.findall(r"\w{4,}", consulta)]
    if not palavras:
        return []
    resultados = []
    for c in acervo:
        texto = f"{c.get('frente', '')} {c.get('verso', '')} {' '.join(c.get('tags', []))}".lower()
        score = sum(1 for p in palavras if p in texto)
        if score > 0:
            resultados.append((score, c))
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

