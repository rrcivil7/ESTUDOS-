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


def _extract_deck_config(dconf_entry: dict[str, Any] | None) -> dict[str, Any]:
    entry = dconf_entry if isinstance(dconf_entry, dict) else {}
    new_cfg = entry.get("new") if isinstance(entry.get("new"), dict) else {}
    rev_cfg = entry.get("rev") if isinstance(entry.get("rev"), dict) else {}
    lapse_cfg = entry.get("lapse") if isinstance(entry.get("lapse"), dict) else {}

    raw_delays = new_cfg.get("delays")
    delays = (
        [float(x) for x in raw_delays if isinstance(x, (int, float)) and x > 0]
        if isinstance(raw_delays, list)
        else []
    )
    if not delays:
        delays = [1.0, 10.0]

    raw_ints = new_cfg.get("ints")
    ints = [int(x) for x in raw_ints if isinstance(x, (int, float))] if isinstance(raw_ints, list) else []
    graduating_ivl = max(1, ints[0]) if len(ints) >= 1 else 1
    easy_ivl = max(graduating_ivl + 1, ints[1]) if len(ints) >= 2 else 4

    raw_lapse_delays = lapse_cfg.get("delays")
    lapse_delays = (
        [float(x) for x in raw_lapse_delays if isinstance(x, (int, float)) and x > 0]
        if isinstance(raw_lapse_delays, list)
        else []
    )
    if not lapse_delays:
        lapse_delays = [10.0]

    hard_factor = float(rev_cfg.get("hardFactor") if rev_cfg.get("hardFactor") is not None else 1.2)
    easy_bonus = float(rev_cfg.get("ease4") if rev_cfg.get("ease4") is not None else 1.3)
    interval_modifier = float(rev_cfg.get("ivlFct") if rev_cfg.get("ivlFct") is not None else 1.0)
    max_interval = max(1, int(rev_cfg.get("maxIvl") if rev_cfg.get("maxIvl") is not None else 36500))
    lapse_mult = float(lapse_cfg.get("mult") if lapse_cfg.get("mult") is not None else 0.0)
    lapse_min_int = max(1, int(lapse_cfg.get("minInt") if lapse_cfg.get("minInt") is not None else 1))
    leech_threshold = max(1, int(lapse_cfg.get("leechFails") if lapse_cfg.get("leechFails") is not None else 8))

    raw_easy_days = entry.get("easyDaysPercentages")
    easy_days = None
    if isinstance(raw_easy_days, list) and len(raw_easy_days) == 7:
        try:
            easy_days = [round(max(0.0, min(1.0, float(x))), 3) for x in raw_easy_days]
        except (TypeError, ValueError):
            easy_days = None

    out: dict[str, Any] = {
        "delays": delays,
        "lapse_delays": lapse_delays,
        "graduating_ivl": graduating_ivl,
        "easy_ivl": easy_ivl,
        "hard_factor": round(max(0.5, hard_factor), 4),
        "easy_bonus": round(max(1.0, easy_bonus), 4),
        "interval_modifier": round(max(0.1, interval_modifier), 4),
        "lapse_mult": round(max(0.0, lapse_mult), 4),
        "lapse_min_int": lapse_min_int,
        "max_interval": max_interval,
        "leech_threshold": leech_threshold,
    }
    if easy_days is not None:
        out["easy_days"] = easy_days
    return out


def parse_apkg_bytes(apkg_bytes: bytes) -> list[dict[str, Any]]:
    """Extrai notas, histórico SM-2 (cards) e dconf (col) diretamente de um arquivo .apkg."""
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
            tables = {
                str(r[0]).lower()
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }

            decks_map: dict[str, dict[str, Any]] = {}
            dconf_map: dict[str, dict[str, Any]] = {}
            if "col" in tables:
                col_cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(col)").fetchall()}
                sel_cols = [c for c in ("decks", "dconf") if c in col_cols]
                if sel_cols:
                    row = conn.execute(f"SELECT {', '.join(sel_cols)} FROM col LIMIT 1").fetchone()
                    if row:
                        col_data = dict(zip(sel_cols, row))
                        if col_data.get("decks"):
                            try:
                                parsed_decks = json.loads(col_data["decks"])
                                if isinstance(parsed_decks, dict):
                                    decks_map = parsed_decks
                            except Exception:
                                pass
                        if col_data.get("dconf"):
                            try:
                                parsed_dconf = json.loads(col_data["dconf"])
                                if isinstance(parsed_dconf, dict):
                                    dconf_map = parsed_dconf
                            except Exception:
                                pass

            default_dconf = _extract_deck_config(dconf_map.get("1") or next(iter(dconf_map.values()), None))

            cards_by_nid: dict[int, list[dict[str, Any]]] = {}
            if "cards" in tables:
                card_cols = {str(r[1]).lower() for r in conn.execute("PRAGMA table_info(cards)").fetchall()}
                wanted = ["id", "nid", "did", "ord", "type", "queue", "due", "ivl", "factor", "reps", "lapses", "left"]
                present = [c for c in wanted if c in card_cols]
                if "nid" in present:
                    c_cur = conn.execute(f"SELECT {', '.join(present)} FROM cards ORDER BY id")
                    for crow in c_cur.fetchall():
                        rec = dict(zip(present, crow))
                        nid = int(rec["nid"])
                        did_str = str(rec.get("did") or "1")
                        deck_entry = decks_map.get(did_str) if isinstance(decks_map.get(did_str), dict) else {}
                        deck_name = str(deck_entry.get("name") or "")
                        conf_id = str(deck_entry.get("conf") or "1")
                        dconf_entry = dconf_map.get(conf_id) if isinstance(dconf_map.get(conf_id), dict) else None
                        deck_config = _extract_deck_config(dconf_entry) if dconf_entry else dict(default_dconf)

                        ivl_val = int(rec.get("ivl") or 0)
                        factor_val = int(rec.get("factor") or 2500)
                        card_meta: dict[str, Any] = {
                            "type": int(rec.get("type") or 0),
                            "queue": int(rec.get("queue") or 0),
                            "due": int(rec.get("due") or 0),
                            "ivl": ivl_val,
                            "interval": ivl_val,
                            "factor": factor_val,
                            "reps": int(rec.get("reps") or 0),
                            "lapses": int(rec.get("lapses") or 0),
                            "left": int(rec.get("left") or 0),
                            "deck_config": deck_config,
                        }
                        if rec.get("id") is not None:
                            card_meta["card_id"] = int(rec["id"])
                        if deck_name:
                            card_meta["deck"] = deck_name
                        cards_by_nid.setdefault(nid, []).append(card_meta)

            cur = conn.execute("SELECT id, flds, tags FROM notes")
            cards: list[dict[str, Any]] = []
            for note_id, flds, raw_tags in cur.fetchall():
                parts = str(flds or "").split("\x1f")
                frente = parts[0].strip() if len(parts) >= 1 else ""
                verso = parts[1].strip() if len(parts) >= 2 else ""
                if not frente and not verso:
                    continue
                nid_int = int(note_id)
                base_note = {
                    "note_id": nid_int,
                    "frente": frente,
                    "verso": verso,
                    "tags": sanitize_tags(str(raw_tags or "")),
                    "origem": "Importado .apkg",
                }
                linked_cards = cards_by_nid.get(nid_int)
                if linked_cards:
                    for cmeta in linked_cards:
                        cards.append({**base_note, **cmeta})
                else:
                    cards.append(
                        {
                            **base_note,
                            "type": 0,
                            "queue": 0,
                            "due": 0,
                            "ivl": 0,
                            "interval": 0,
                            "factor": 2500,
                            "reps": 0,
                            "lapses": 0,
                            "left": 0,
                            "deck_config": dict(default_dconf),
                        }
                    )
            return cards
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"Estrutura SQLite inválida no .apkg: {exc}") from exc
        finally:
            conn.close()
