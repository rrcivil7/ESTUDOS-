import base64
import html
import json
import os
import re
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import streamlit as st

from srs_engine import indexar_acervo, limpar_html_card, normalizar_sem_acento, normalizar_tags, texto_plano_card

ACERVO_LOCAL = Path("acervo_anki.json")
DADOS_LOCAL = Path("dados_estudos.json")
AGENDA_LOCAL = Path("agenda_hoje.json")
BACKUP_LOCAL = Path("backup_acervo_anterior.json")
ANKI_URL_PADRAO = "http://127.0.0.1:8765"

# Whitelist estrita: BLOQUEIA qualquer ação destrutiva (ex: deleteNotes, deleteDecks)
ALLOWED_ANKI_ACTIONS = {
    "version",
    "deckNames",
    "createDeck",
    "modelNames",
    "findNotes",
    "notesInfo",
    "findCards",
    "cardsInfo",
    "answerCards",
    "getNumCardsReviewedToday",
    "addNotes",
    "updateNoteFields",
    "addTags",
    "removeTags",
    "changeDeck",
    "suspend",
    "unsuspend",
    "sync",
}


def obter_url_anki_padrao() -> str:
    """Retorna a URL padrão do AnkiConnect (aceita ANKI_CONNECT_URL via Secrets/.env para uso mobile/Tailscale)."""
    val = ""
    try:
        val = st.secrets.get("ANKI_CONNECT_URL", "")
    except Exception:
        pass
    val = (str(val) or os.getenv("ANKI_CONNECT_URL", "") or ANKI_URL_PADRAO).strip().rstrip("/")
    return val or ANKI_URL_PADRAO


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
                "note_id": info.get("noteId"),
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


def puxar_agenda_hoje_anki(
    deck_name: str | None = None,
    incluir_novos: bool = False,
    limite: int = 1500,
    url: str = ANKI_URL_PADRAO,
) -> list[dict]:
    """
    Puxa os cards reais agendados para HOJE no Anki Desktop (`is:due`, ou `is:due OR is:new`),
    preservando `card_id` (para enviar respostas via `answerCards`) e `note_id` (para otimização in-place).
    """
    filtro_estado = "(is:due OR is:new)" if incluir_novos else "is:due"
    if deck_name and deck_name != "Todos":
        query = f'deck:"{deck_name}" {filtro_estado}'
    else:
        query = filtro_estado

    card_ids = anki_connect_invoke("findCards", {"query": query}, url=url, timeout=10) or []
    if not card_ids:
        return []
    card_ids = card_ids[:limite]

    cards_extraidos: list[dict] = []
    note_ids: list[int] = []
    for i in range(0, len(card_ids), 80):
        lote_ids = card_ids[i : i + 80]
        infos = anki_connect_invoke("cardsInfo", {"cards": lote_ids}, url=url, timeout=20) or []
        for ci in infos:
            fields = ci.get("fields", {}) or {}
            keys = list(fields.keys())
            frente = fields[keys[0]].get("value", "").strip() if len(keys) >= 1 else (ci.get("question") or "").strip()
            verso = fields[keys[1]].get("value", "").strip() if len(keys) >= 2 else (ci.get("answer") or "").strip()
            if not texto_plano_card(frente):
                continue
            nid = ci.get("note")
            if nid is not None:
                note_ids.append(int(nid))
            ivl_val = ci.get("interval", 0)
            card_obj = {
                "card_id": ci.get("cardId"),
                "note_id": nid,
                "deck": ci.get("deckName", "Anki"),
                "model": ci.get("modelName", ""),
                "frente": frente,
                "verso": verso,
                "tags": [],
                "interval": ivl_val,
                "ivl": ivl_val,
                "reps": ci.get("reps", 0),
                "lapses": ci.get("lapses", 0),
                "factor": ci.get("factor", 0),
                "type": ci.get("type", 0),
                "queue": ci.get("queue", 0),
                "next_reviews": ci.get("nextReviews") or [],
                "origem": f"Agenda Anki ({ci.get('deckName', 'Hoje')})",
            }
            if ci.get("due") is not None:
                card_obj["due"] = ci.get("due")
            if ci.get("left") is not None:
                card_obj["left"] = ci.get("left")
            cards_extraidos.append(card_obj)

    # Enriquecimento com tags reais das notas via notesInfo
    tags_por_nota: dict[int, list[str]] = {}
    uniq_nids = list(dict.fromkeys(note_ids))
    for i in range(0, len(uniq_nids), 80):
        try:
            ninfos = anki_connect_invoke("notesInfo", {"notes": uniq_nids[i : i + 80]}, url=url, timeout=15) or []
            for ni in ninfos:
                if ni.get("noteId") is not None:
                    tags_por_nota[int(ni["noteId"])] = ni.get("tags") or []
        except Exception:
            pass
    for c in cards_extraidos:
        if c.get("note_id") is not None:
            c["tags"] = tags_por_nota.get(int(c["note_id"]), [])

    return cards_extraidos


def sincronizar_respostas_anki(
    respostas: list[dict],
    fazer_sync_web: bool = True,
    url: str = "http://127.0.0.1:8765",
) -> dict:
    """
    Envia as respostas marcadas no site (`card_id` + `ease` 1..4) diretamente para o agendador real
    do Anki Desktop via `answerCards` e opcionalmente sincroniza com AnkiWeb.
    """
    payload = [
        {"cardId": int(r["card_id"]), "ease": max(1, min(4, int(r["ease"])))}
        for r in respostas
        if r.get("card_id") is not None
    ]
    if not payload:
        return {"sincronizados": 0, "falhas": 0, "ankiweb_ok": False}

    res = anki_connect_invoke("answerCards", {"answers": payload}, url=url, timeout=15) or []
    ok = sum(1 for x in res if x)
    fail = len(payload) - ok
    ankiweb_ok = sync_anki_web(url=url) if (fazer_sync_web and ok > 0) else False
    return {"sincronizados": ok, "falhas": fail, "ankiweb_ok": ankiweb_ok}


def aplicar_edicoes_anki(
    edicoes: list[dict],
    url: str = ANKI_URL_PADRAO,
) -> dict:
    """
    Aplica edições/otimizações V5, alterações de tags, mudança de baralho (`changeDeck`)
    e suspensão (`suspend`) diretamente no Anki via AnkiConnect (100% não-destrutivo).
    """
    if not edicoes:
        return {"atualizados": 0, "falhas": 0}
    ok = 0
    fail = 0
    for ed in edicoes:
        acao = ed.get("tipo", "fields")
        nid = ed.get("note_id")
        cid = ed.get("card_id")
        try:
            if acao == "deck" and cid is not None and ed.get("deck"):
                try:
                    anki_connect_invoke("createDeck", {"deck": ed["deck"]}, url=url, timeout=5)
                except Exception:
                    pass
                anki_connect_invoke("changeDeck", {"cards": [int(cid)], "deck": ed["deck"]}, url=url, timeout=8)
                ok += 1
            elif acao == "tags" and nid is not None:
                add_t = " ".join(normalizar_tags(ed.get("add_tags", [])))
                rem_t = " ".join(normalizar_tags(ed.get("remove_tags", [])))
                if add_t:
                    anki_connect_invoke("addTags", {"notes": [int(nid)], "tags": add_t}, url=url, timeout=6)
                if rem_t:
                    anki_connect_invoke("removeTags", {"notes": [int(nid)], "tags": rem_t}, url=url, timeout=6)
                ok += 1
            elif acao == "suspend" and cid is not None:
                act = "suspend" if ed.get("suspender", True) else "unsuspend"
                anki_connect_invoke(act, {"cards": [int(cid)]}, url=url, timeout=6)
                ok += 1
            else:
                if not nid:
                    fail += 1
                    continue
                infos = anki_connect_invoke("notesInfo", {"notes": [int(nid)]}, url=url, timeout=8) or []
                fields = (infos[0].get("fields") or {}) if infos else {}
                keys = list(fields.keys())
                if len(keys) >= 2:
                    anki_connect_invoke(
                        "updateNoteFields",
                        {
                            "note": {
                                "id": int(nid),
                                "fields": {
                                    keys[0]: limpar_html_card(ed.get("frente", "")),
                                    keys[1]: limpar_html_card(ed.get("verso", "")),
                                },
                            }
                        },
                        url=url,
                        timeout=8,
                    )
                    if ed.get("marcar_v5", True):
                        try:
                            anki_connect_invoke("addTags", {"notes": [int(nid)], "tags": "Reciclado_V5"}, url=url, timeout=5)
                        except Exception:
                            pass
                    ok += 1
                else:
                    fail += 1
        except Exception:
            fail += 1
    return {"atualizados": ok, "falhas": fail}


def sincronizar_fila_nuvem_anki(
    respostas: list[dict] | None = None,
    edicoes: list[dict] | None = None,
    novos: list[dict] | None = None,
    deck_novos: str = "Residencia_OS_Inbox",
    fazer_sync_web: bool = True,
    url: str = ANKI_URL_PADRAO,
) -> dict:
    """
    Sincronização unificada (1 clique): grava respostas (`answerCards`), aplica otimizações V5 in-place
    (`updateNoteFields`), envia cards novos para a quarentena (`addNotes`) e dispara `sync` no AnkiWeb.
    """
    res_ans = {"sincronizados": 0, "falhas": 0}
    if respostas:
        r = sincronizar_respostas_anki(respostas, fazer_sync_web=False, url=url)
        res_ans = {"sincronizados": r["sincronizados"], "falhas": r["falhas"]}

    res_ed = aplicar_edicoes_anki(edicoes or [], url=url) if edicoes else {"atualizados": 0, "falhas": 0}
    res_new = add_cards_to_anki(novos or [], deck_name=deck_novos, url=url) if novos else {"enviados": 0, "duplicados_ou_erro": 0}

    houve_mudanca = (res_ans["sincronizados"] + res_ed["atualizados"] + res_new["enviados"]) > 0
    ankiweb_ok = sync_anki_web(url=url) if (fazer_sync_web and houve_mudanca) else False
    return {
        "respostas_ok": res_ans["sincronizados"],
        "respostas_falha": res_ans["falhas"],
        "edicoes_ok": res_ed["atualizados"],
        "edicoes_falha": res_ed["falhas"],
        "novos_ok": res_new["enviados"],
        "novos_falha": res_new["duplicados_ou_erro"],
        "ankiweb_ok": ankiweb_ok,
    }


_GITHUB_QUEUE_LOCK = threading.Lock()
_GITHUB_UPLOAD_LOCK = threading.Lock()
_GITHUB_PENDING: dict[str, tuple[str, str]] = {}
_GITHUB_TIMERS: dict[str, threading.Timer] = {}
_GITHUB_BRANCH_OK: set[str] = set()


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


def _github_data_branch() -> str:
    """Retorna a branch dedicada aos JSONs de estudo (padrão: data-sync, isolada da main)."""
    branch = ""
    try:
        branch = st.secrets.get("GITHUB_DATA_BRANCH", "")
    except Exception:
        pass
    return (str(branch) or os.getenv("GITHUB_DATA_BRANCH", "") or "data-sync").strip()


def _garantir_branch_dados(token: str, repo: str, branch: str) -> str:
    """Garante que a branch de dados exista no GitHub (cria a partir da main se ainda não existir)."""
    if not branch or branch == "main":
        return "main"
    cache_key = f"{repo}@{branch}"
    if cache_key in _GITHUB_BRANCH_OK:
        return branch

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    try:
        req_chk = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/git/ref/heads/{branch}",
            headers=headers,
        )
        with urllib.request.urlopen(req_chk, timeout=8):
            _GITHUB_BRANCH_OK.add(cache_key)
            return branch
    except urllib.error.HTTPError as e:
        if e.code != 404:
            return branch
    except Exception:
        return branch

    # Branch ainda não existe: cria a partir do HEAD atual da main
    try:
        req_main = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/git/ref/heads/main",
            headers=headers,
        )
        with urllib.request.urlopen(req_main, timeout=8) as rm:
            main_sha = (json.loads(rm.read().decode("utf-8")).get("object") or {}).get("sha", "")
        if main_sha:
            body_ref = json.dumps({"ref": f"refs/heads/{branch}", "sha": main_sha}).encode("utf-8")
            req_cr = urllib.request.Request(
                f"https://api.github.com/repos/{repo}/git/refs",
                data=body_ref,
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req_cr, timeout=10):
                _GITHUB_BRANCH_OK.add(cache_key)
                return branch
    except urllib.error.HTTPError as e:
        if e.code == 422:
            _GITHUB_BRANCH_OK.add(cache_key)
            return branch
    except Exception:
        pass
    return "main"


def _github_ler_json(caminho_repo: str) -> Any | None:
    """Lê um JSON da branch de dados (com fallback para main na migração) suportando > 1 MB via Blobs API."""
    token, repo = _github_headers()
    if not (token and repo):
        return None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    branch_pref = _github_data_branch()
    refs_tentativa = [branch_pref, "main"] if branch_pref != "main" else ["main"]

    for ref_atual in refs_tentativa:
        url = f"https://api.github.com/repos/{repo}/contents/{caminho_repo}?ref={ref_atual}"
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
            continue
    return None


def _github_salvar_json(caminho_repo: str, conteudo_str: str, mensagem: str) -> bool:
    """Salva/atualiza um JSON na branch de dados com lock serializado e retry automático em HTTP 409."""
    token, repo = _github_headers()
    if not (token and repo):
        return False

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    b64_content = base64.b64encode(conteudo_str.encode("utf-8")).decode("utf-8")

    with _GITHUB_UPLOAD_LOCK:
        branch = _garantir_branch_dados(token, repo, _github_data_branch())
        url_base = f"https://api.github.com/repos/{repo}/contents/{caminho_repo}"

        for tentativa in range(3):
            sha_atual = None
            try:
                req_get = urllib.request.Request(f"{url_base}?ref={branch}", headers=headers)
                with urllib.request.urlopen(req_get, timeout=10) as r:
                    sha_atual = json.loads(r.read().decode("utf-8")).get("sha")
            except Exception:
                pass

            body: dict[str, Any] = {
                "message": mensagem,
                "content": b64_content,
                "branch": branch,
            }
            if sha_atual:
                body["sha"] = sha_atual

            try:
                req_put = urllib.request.Request(
                    url_base,
                    data=json.dumps(body).encode("utf-8"),
                    headers=headers,
                    method="PUT",
                )
                with urllib.request.urlopen(req_put, timeout=25):
                    return True
            except urllib.error.HTTPError as e:
                if e.code in (409, 422, 500, 502, 503) and tentativa < 2:
                    time.sleep(0.6 * (tentativa + 1))
                    continue
                return False
            except Exception:
                if tentativa < 2:
                    time.sleep(0.6 * (tentativa + 1))
                    continue
                return False
    return False


@st.cache_data(ttl=300, show_spinner=False)
def carregar_acervo_nuvem() -> list[dict]:
    """Lê o acervo permanente salvo no GitHub (suporta >1 MB) com fallback local."""
    dados = _github_ler_json("acervo_anki.json")
    if isinstance(dados, list):
        try:
            ACERVO_LOCAL.write_text(json.dumps(dados, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        except Exception:
            pass
        return dados
    if ACERVO_LOCAL.exists():
        try:
            return json.loads(ACERVO_LOCAL.read_text(encoding="utf-8"))
        except Exception:
            pass
    return []


def _github_salvar_async(caminho_repo: str, conteudo_str: str, mensagem: str, debounce_s: float = 2.5):
    """
    Agrupa salvamentos rápidos em lote (debounce) e envia apenas o snapshot mais recente
    para a branch de dados em background — zero travamento e zero 409 Conflict em cliques rápidos.
    """
    token, repo = _github_headers()
    if not (token and repo):
        return

    def _flush():
        while True:
            with _GITHUB_QUEUE_LOCK:
                item = _GITHUB_PENDING.pop(caminho_repo, None)
                _GITHUB_TIMERS.pop(caminho_repo, None)
            if not item:
                return
            c_str, msg = item
            _github_salvar_json(caminho_repo, c_str, msg)
            with _GITHUB_QUEUE_LOCK:
                if caminho_repo not in _GITHUB_PENDING:
                    return

    with _GITHUB_QUEUE_LOCK:
        _GITHUB_PENDING[caminho_repo] = (conteudo_str, mensagem)
        timer_ant = _GITHUB_TIMERS.get(caminho_repo)
        if timer_ant is not None:
            timer_ant.cancel()
        t = threading.Timer(max(0.2, float(debounce_s)), _flush)
        t.daemon = True
        _GITHUB_TIMERS[caminho_repo] = t
        t.start()


def salvar_acervo_nuvem(acervo: list[dict]) -> bool:
    """Salva instantaneamente no disco local e sincroniza com a branch de dados no GitHub."""
    conteudo_str = json.dumps(acervo, ensure_ascii=False, separators=(",", ":"))
    ACERVO_LOCAL.write_text(conteudo_str, encoding="utf-8")
    carregar_acervo_nuvem.clear()
    _github_salvar_async("acervo_anki.json", conteudo_str, f"Sync acervo Anki ({len(acervo)} cards)", debounce_s=1.0)
    return True


def carregar_agenda_nuvem() -> dict:
    """Carrega a agenda de revisão diária (`agenda_hoje.json`) do GitHub com fallback local."""
    padrao_agenda = {"agenda_hoje": [], "agenda_data": "", "agenda_idx": 0}
    remoto = _github_ler_json("agenda_hoje.json")
    if isinstance(remoto, dict):
        for k, v in padrao_agenda.items():
            if k not in remoto:
                remoto[k] = v
        try:
            AGENDA_LOCAL.write_text(json.dumps(remoto, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        except Exception:
            pass
        return remoto
    if AGENDA_LOCAL.exists():
        try:
            d = json.loads(AGENDA_LOCAL.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                for k, v in padrao_agenda.items():
                    if k not in d:
                        d[k] = v
                return d
        except Exception:
            pass
    return dict(padrao_agenda)


def salvar_agenda_nuvem(agenda_dict: dict) -> bool:
    """Salva `agenda_hoje.json` localmente (compacto) e agenda push assíncrono no GitHub."""
    payload = {
        "agenda_hoje": agenda_dict.get("agenda_hoje", []),
        "agenda_data": agenda_dict.get("agenda_data", ""),
        "agenda_idx": agenda_dict.get("agenda_idx", 0),
    }
    conteudo_str = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    AGENDA_LOCAL.write_text(conteudo_str, encoding="utf-8")
    _github_salvar_async("agenda_hoje.json", conteudo_str, "Sync agenda Anki (Residência OS)", debounce_s=2.0)
    return True


def _migrar_agenda_legada_se_necessario(dados: dict) -> None:
    """Migra `anki_cloud.agenda_hoje` legado para `agenda_hoje.json` na primeira leitura."""
    ac = dados.get("anki_cloud")
    if not isinstance(ac, dict):
        return
    legado = ac.get("agenda_hoje")
    if not isinstance(legado, list) or not legado:
        return
    atual = carregar_agenda_nuvem()
    if not atual.get("agenda_hoje"):
        salvar_agenda_nuvem(
            {
                "agenda_hoje": legado,
                "agenda_data": ac.get("agenda_data", ""),
                "agenda_idx": ac.get("agenda_idx", 0),
            }
        )


def carregar_dados_nuvem(padrao: dict) -> dict:
    """Carrega dados de estudo (simulados, erros, SRS, resumos Notion) da nuvem ou disco local."""
    remoto = _github_ler_json("dados_estudos.json")
    if isinstance(remoto, dict):
        for k, v in padrao.items():
            if k not in remoto:
                remoto[k] = v
        try:
            DADOS_LOCAL.write_text(json.dumps(remoto, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        except Exception:
            pass
        _migrar_agenda_legada_se_necessario(remoto)
        return remoto
    if DADOS_LOCAL.exists():
        try:
            d = json.loads(DADOS_LOCAL.read_text(encoding="utf-8"))
            for k, v in padrao.items():
                if k not in d:
                    d[k] = v
            _migrar_agenda_legada_se_necessario(d)
            return d
        except Exception:
            pass
    return padrao


def salvar_dados_nuvem(dados: dict) -> bool:
    """Salva instantaneamente localmente (compacto) e agrupa o push para a branch de dados no GitHub."""
    dados_enxutos = dict(dados)
    ac = dados_enxutos.get("anki_cloud")
    if isinstance(ac, dict):
        dados_enxutos["anki_cloud"] = {
            "respostas_pendentes": ac.get("respostas_pendentes", []),
            "edicoes_pendentes": ac.get("edicoes_pendentes", []),
            "novos_pendentes": ac.get("novos_pendentes", []),
            "agenda_data": ac.get("agenda_data", ""),
            "agenda_idx": ac.get("agenda_idx", 0),
        }
    resumos = dados_enxutos.get("resumos_notion")
    if isinstance(resumos, list):
        resumos_enxutos = []
        for r in resumos:
            if isinstance(r, dict) and isinstance(r.get("doc"), dict) and r["doc"].get("blocos"):
                r_copia = {k: v for k, v in r.items() if k != "markdown"}
                resumos_enxutos.append(r_copia)
            else:
                resumos_enxutos.append(r)
        dados_enxutos["resumos_notion"] = resumos_enxutos

    conteudo_str = json.dumps(dados_enxutos, ensure_ascii=False, separators=(",", ":"))
    DADOS_LOCAL.write_text(conteudo_str, encoding="utf-8")
    _github_salvar_async("dados_estudos.json", conteudo_str, "Sync progresso de estudos (Residência OS)", debounce_s=2.5)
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
    palavras = re.findall(r"[a-z0-9]{3,}", normalizar_sem_acento(consulta))
    stop = {"para", "com", "que", "uma", "sobre", "qual", "quais", "como", "mais", "dos", "das", "por", "nao", "não"}
    palavras = list(dict.fromkeys(p for p in palavras if p not in stop))[:12]
    if not palavras:
        return []
    itens = indice if indice is not None else indexar_acervo(acervo)
    resultados = []
    for item in itens:
        texto = item.get("search_norm", item["search"])
        fp_low = item.get("fp_norm", item["fp_low"])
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
