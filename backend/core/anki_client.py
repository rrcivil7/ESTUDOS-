"""Cliente determinístico para AnkiConnect, importação .apkg e fila mobile."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
from typing import Any
import urllib.error
import urllib.request
import zipfile

from backend.core.anki_tools import sanitize_tags
from backend.core.config import get_anki_connect_url

ANKI_CONNECT_VERSION = 6


class AnkiConnectError(RuntimeError):
    pass


def invoke_anki(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    url: str | None = None,
    timeout_s: float = 6.0,
) -> Any:
    target = (url or get_anki_connect_url()).rstrip("/")
    payload = json.dumps(
        {"action": action, "version": ANKI_CONNECT_VERSION, "params": params or {}},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        target,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AnkiConnectError(f"AnkiConnect inacessível em {target}: {exc}") from exc

    if not isinstance(data, dict) or "error" not in data:
        raise AnkiConnectError(f"Resposta inválida do AnkiConnect para '{action}'.")
    if data["error"]:
        raise AnkiConnectError(f"Erro AnkiConnect ({action}): {data['error']}")
    return data.get("result")


def check_connection(url: str | None = None) -> tuple[bool, str]:
    try:
        ver = invoke_anki("version", url=url, timeout_s=2.5)
        return True, f"Conectado (v{ver})"
    except AnkiConnectError as exc:
        return False, str(exc)


def list_decks(url: str | None = None) -> list[str]:
    res = invoke_anki("deckNames", url=url)
    return sorted(str(d) for d in (res or []))


def list_models(url: str | None = None) -> list[str]:
    res = invoke_anki("modelNames", url=url)
    return sorted(str(m) for m in (res or []))


def ensure_deck(deck_name: str, *, url: str | None = None) -> None:
    clean = str(deck_name or "").strip()
    if clean:
        invoke_anki("createDeck", {"deck": clean}, url=url)


def _card_to_note_payload(
    card: dict[str, Any], *, deck_name: str, model_name: str = "Básico"
) -> dict[str, Any]:
    tags = sanitize_tags(card.get("tags"))
    is_cloze = "cloze" in model_name.lower() or "{{c" in str(card.get("frente", ""))
    if is_cloze:
        fields = {
            "Texto": str(card.get("frente", "")),
            "Extra": str(card.get("verso", "")),
        }
    else:
        fields = {
            "Frente": str(card.get("frente", "")),
            "Verso": str(card.get("verso", "")),
        }
    return {
        "deckName": deck_name,
        "modelName": model_name,
        "fields": fields,
        "options": {"allowDuplicate": False, "duplicateScope": "deck"},
        "tags": tags,
    }


def add_cards(
    cards: list[dict[str, Any]],
    *,
    deck_name: str,
    model_name: str = "Básico",
    url: str | None = None,
) -> dict[str, Any]:
    if not cards:
        return {"added": 0, "skipped": 0, "note_ids": []}
    ensure_deck(deck_name, url=url)
    notes = [_card_to_note_payload(c, deck_name=deck_name, model_name=model_name) for c in cards]
    result = invoke_anki("addNotes", {"notes": notes}, url=url, timeout_s=15.0) or []
    added_ids = [nid for nid in result if nid]
    return {
        "added": len(added_ids),
        "skipped": len(notes) - len(added_ids),
        "note_ids": added_ids,
    }


def pull_due_today(
    *,
    deck_name: str | None = None,
    limit: int = 250,
    url: str | None = None,
) -> list[dict[str, Any]]:
    query = "is:due"
    if deck_name and deck_name != "Todos os Baralhos":
        query = f'deck:"{deck_name}" is:due'
    card_ids = invoke_anki("findCards", {"query": query}, url=url, timeout_s=10.0) or []
    selected = card_ids[: max(1, int(limit))]
    if not selected:
        return []
    infos = invoke_anki("cardsInfo", {"cards": selected}, url=url, timeout_s=15.0) or []
    out: list[dict[str, Any]] = []
    for info in infos:
        fields = info.get("fields") or {}
        field_vals = [v.get("value", "") for v in fields.values() if isinstance(v, dict)]
        frente = field_vals[0] if len(field_vals) >= 1 else ""
        verso = field_vals[1] if len(field_vals) >= 2 else ""
        out.append(
            {
                "card_id": info.get("cardId"),
                "note_id": info.get("note"),
                "deck": info.get("deckName", ""),
                "frente": frente,
                "verso": verso,
                "tags": [],
            }
        )
    return out


def apply_mobile_queue(
    queue: dict[str, Any],
    *,
    default_deck: str = "Residência Médica",
    default_model: str = "Básico",
    url: str | None = None,
) -> dict[str, Any]:
    """Processa respostas, edições e novos cards pendentes da fila mobile no AnkiConnect."""
    respostas = list(queue.get("respostas_pendentes") or [])
    edicoes = list(queue.get("edicoes_pendentes") or [])
    novos = list(queue.get("novos_pendentes") or [])

    applied_answers = 0
    if respostas:
        answers_payload = [
            {"cardId": int(r["card_id"]), "ease": int(r.get("ease", 3))}
            for r in respostas
            if r.get("card_id")
        ]
        if answers_payload:
            invoke_anki("answerCards", {"answers": answers_payload}, url=url, timeout_s=12.0)
            applied_answers = len(answers_payload)

    applied_edits = 0
    for ed in edicoes:
        nid = ed.get("note_id")
        if not nid:
            continue
        fields = ed.get("fields") or {
            "Frente": str(ed.get("frente", "")),
            "Verso": str(ed.get("verso", "")),
        }
        invoke_anki(
            "updateNoteFields",
            {"note": {"id": int(nid), "fields": fields}},
            url=url,
            timeout_s=8.0,
        )
        applied_edits += 1

    added_new = 0
    if novos:
        res_new = add_cards(
            novos,
            deck_name=default_deck,
            model_name=default_model,
            url=url,
        )
        added_new = res_new["added"]

    if applied_answers or applied_edits or added_new:
        try:
            invoke_anki("sync", url=url, timeout_s=15.0)
        except AnkiConnectError:
            pass

    return {
        "applied_answers": applied_answers,
        "applied_edits": applied_edits,
        "added_new": added_new,
        "remaining_queue": {
            "schema_version": 2,
            "respostas_pendentes": [],
            "edicoes_pendentes": [],
            "novos_pendentes": [],
        },
    }


def parse_apkg_bytes(apkg_bytes: bytes) -> list[dict[str, Any]]:
    """Extrai notas (frente, verso, tags) diretamente de um arquivo .apkg sem precisar de Anki aberto."""
    if not apkg_bytes:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        zip_path = tmp_path / "deck.apkg"
        zip_path.write_bytes(apkg_bytes)

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
                db_member = None
                for candidate in ("collection.anki21", "collection.anki2"):
                    if candidate in names:
                        db_member = candidate
                        break
                if db_member is None:
                    raise ValueError("Arquivo .apkg sem banco collection.anki2/anki21.")
                db_path = tmp_path / db_member
                db_path.write_bytes(zf.read(db_member))
        except zipfile.BadZipFile as exc:
            raise ValueError("Arquivo .apkg corrompido ou formato ZIP inválido.") from exc

        try:
            conn = sqlite3.connect(str(db_path))
        except sqlite3.DatabaseError as exc:
            raise ValueError("Banco SQLite interno do .apkg corrompido.") from exc
        try:
            cur = conn.execute("SELECT id, flds, tags FROM notes")
            cards: list[dict[str, Any]] = []
            for note_id, flds, raw_tags in cur.fetchall():
                parts = str(flds or "").split("\x1f")
                frente = parts[0].strip() if len(parts) >= 1 else ""
                verso = parts[1].strip() if len(parts) >= 2 else ""
                if not frente and not verso:
                    continue
                cards.append(
                    {
                        "note_id": int(note_id),
                        "frente": frente,
                        "verso": verso,
                        "tags": sanitize_tags(str(raw_tags or "")),
                        "origem": "Importado .apkg",
                    }
                )
            return cards
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"Estrutura SQLite inválida no .apkg: {exc}") from exc
        finally:
            conn.close()
