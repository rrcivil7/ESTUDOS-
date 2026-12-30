"""Persistência particionada (GitHub branch data-sync com suporte >1 MB e fallback local)."""
from __future__ import annotations

import base64
from collections import Counter
import copy
import hashlib
import html
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Protocol
import urllib.error
import urllib.parse
import urllib.request

from backend.core.config import get_github_config, get_storage_mode

PATH_CONFIG = "v2/config.json"
PATH_ESTUDOS = "v2/estudos.json"
PATH_ANKI_QUEUE = "v2/anki_queue.json"
PATH_AGENDA = "v2/agenda_hoje.json"
PATH_ACERVO = "acervo_anki.json"
PATH_ANKI_MEDIA_MAP = "v2/anki_media_map.json"
PATH_MEDICAL_IMAGE_LIBRARY = "v2/medical_image_library.json"
PATH_LEGACY_DADOS = "dados_estudos.json"
PATH_SNAPSHOT_PREFIX = "v2/notion_snapshots/"


def new_card_fingerprint(card: dict[str, Any]) -> str:
    raw = f"{card.get('frente', '')}\x1f{card.get('verso', '')}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


SCHEDULING_META_FIELDS = (
    "card_id",
    "note_id",
    "type",
    "queue",
    "due",
    "ivl",
    "interval",
    "factor",
    "ease",
    "reps",
    "lapses",
    "left",
    "deck_config",
    "next_reviews",
    "model",
)

_IMG_TAG_RE = re.compile(r"<img\b", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def normalize_deck_path(deck: Any) -> str:
    if deck is None:
        return ""
    if not isinstance(deck, str):
        raise ValueError("Baralho deve ser uma string.")
    parts = [p.strip() for p in deck.strip().split("::") if p.strip()]
    return "::".join(parts)


def normalize_anki_tags(tags: Any) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        raw_items = [t for t in re.split(r"[,;\s]+", tags) if t.strip()]
    elif isinstance(tags, list):
        raw_items = []
        for item in tags:
            if not isinstance(item, str):
                raise ValueError("Cada tag deve ser uma string.")
            raw_items.append(item)
    else:
        raise ValueError("Campo 'tags' deve ser uma lista de strings.")

    out: list[str] = []
    seen_lower: set[str] = set()
    for raw in raw_items:
        cleaned = re.sub(r"\s+", "_", raw.strip())
        if not cleaned:
            continue
        low = cleaned.lower()
        if low not in seen_lower:
            seen_lower.add(low)
            out.append(cleaned)
    return out


def validate_nonempty_front(frente: Any) -> str:
    if not isinstance(frente, str):
        raise ValueError("Frente do card deve ser texto.")
    plain = html.unescape(_HTML_TAG_RE.sub(" ", frente)).replace("\xa0", " ").strip()
    has_img = bool(_IMG_TAG_RE.search(frente))
    if not plain and not has_img:
        raise ValueError("Frente do card não pode ser vazia.")
    return frente


_PLACEHOLDER_PREFIXES = (
    "atualize para a versão mais recente do anki",
    "atualize para a versao mais recente do anki",
    "please update to the latest anki version",
)


def is_anki_placeholder_card(card: dict[str, Any]) -> bool:
    if not isinstance(card, dict):
        return False
    for key in ("frente", "verso"):
        raw = str(card.get(key) or "")
        plain = html.unescape(_HTML_TAG_RE.sub(" ", raw)).replace("\xa0", " ")
        plain = re.sub(r"\s+", " ", plain).strip().lower()
        if any(plain.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES):
            return True
    return False


def merge_card_partial(orig: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Mescla edição parcial preservando obrigatoriamente todos os campos de agendamento SM-2/FSRS."""
    merged = copy.deepcopy(orig)

    # Normaliza tags legadas se armazenadas como string
    if isinstance(merged.get("tags"), str):
        merged["tags"] = normalize_anki_tags(merged["tags"])

    # Preserva estritamente campos de agendamento existentes (só preenche card_id/note_id se faltavam)
    for id_key in ("card_id", "note_id"):
        if not merged.get(id_key) and patch.get(id_key):
            try:
                val = int(patch[id_key])
                if val > 0:
                    merged[id_key] = val
            except (TypeError, ValueError):
                pass
    for meta_key in SCHEDULING_META_FIELDS:
        if meta_key in ("card_id", "note_id"):
            continue
        if meta_key in orig:
            merged[meta_key] = copy.deepcopy(orig[meta_key])
        elif meta_key in patch and patch[meta_key] is not None:
            merged[meta_key] = copy.deepcopy(patch[meta_key])

    if "frente" in patch and patch["frente"] is not None:
        merged["frente"] = validate_nonempty_front(patch["frente"])

    if "verso" in patch and patch["verso"] is not None:
        if not isinstance(patch["verso"], str):
            raise ValueError("Verso do card deve ser texto.")
        merged["verso"] = patch["verso"]

    has_new_deck = "new_deck" in patch and patch["new_deck"] is not None
    has_deck = "deck" in patch and patch["deck"] is not None
    if has_new_deck or has_deck:
        raw_deck = patch["new_deck"] if has_new_deck else patch["deck"]
        norm_deck = normalize_deck_path(raw_deck)
        if not norm_deck:
            raise ValueError("Baralho não pode ser vazio.")
        merged["deck"] = norm_deck

    if "tags" in patch and patch["tags"] is not None:
        merged["tags"] = normalize_anki_tags(patch["tags"])

    if "suspended" in patch and patch["suspended"] is not None:
        is_susp = bool(patch["suspended"])
        merged["suspended"] = is_susp
        if not is_susp and merged.get("queue") == -1:
            t_raw = merged.get("type")
            try:
                t_int = int(t_raw) if t_raw is not None else -1
            except (TypeError, ValueError):
                t_int = -1
            if t_int == 0:
                merged["queue"] = 0
            elif t_int in (1, 3):
                merged["queue"] = 1
            elif t_int == 2:
                merged["queue"] = 2
            else:
                raw_ivl = merged.get("ivl") if merged.get("ivl") is not None else merged.get("interval")
                try:
                    ivl_int = int(raw_ivl) if raw_ivl is not None else 0
                except (TypeError, ValueError):
                    ivl_int = 0
                merged["queue"] = 2 if ivl_int > 0 else 0

    if patch.get("origem"):
        merged["origem"] = str(patch["origem"])
    if "rodape" in patch and patch["rodape"] is not None:
        merged["rodape"] = str(patch["rodape"])
    if isinstance(patch.get("spec"), dict):
        merged["spec"] = copy.deepcopy(patch["spec"])

    return merged


def _prepare_edit_entry(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Entrada de edição inválida.")
    nid: int | None = None
    cid: int | None = None
    if raw.get("note_id") is not None:
        try:
            val = int(raw["note_id"])
            if val > 0:
                nid = val
        except (TypeError, ValueError) as exc:
            raise ValueError("note_id inválido.") from exc
    if raw.get("card_id") is not None:
        try:
            val = int(raw["card_id"])
            if val > 0:
                cid = val
        except (TypeError, ValueError) as exc:
            raise ValueError("card_id inválido.") from exc
    if nid is None and cid is None:
        raise ValueError("Edição deve informar note_id ou card_id.")

    entry: dict[str, Any] = {}
    if nid is not None:
        entry["note_id"] = nid
    if cid is not None:
        entry["card_id"] = cid

    if "frente" in raw and raw["frente"] is not None:
        entry["frente"] = validate_nonempty_front(raw["frente"])
    if "verso" in raw and raw["verso"] is not None:
        if not isinstance(raw["verso"], str):
            raise ValueError("Verso do card deve ser texto.")
        entry["verso"] = raw["verso"]

    has_new_deck = "new_deck" in raw and raw["new_deck"] is not None
    has_deck = "deck" in raw and raw["deck"] is not None
    if has_new_deck or has_deck:
        raw_deck = raw["new_deck"] if has_new_deck else raw["deck"]
        norm_deck = normalize_deck_path(raw_deck)
        if not norm_deck:
            raise ValueError("Baralho não pode ser vazio.")
        entry["new_deck"] = norm_deck

    if "tags" in raw and raw["tags"] is not None:
        entry["tags"] = normalize_anki_tags(raw["tags"])

    if "suspended" in raw and raw["suspended"] is not None:
        entry["suspended"] = bool(raw["suspended"])

    if raw.get("tipo"):
        entry["tipo"] = str(raw["tipo"])
    now_ms = int(time.time() * 1000)
    entry["updated_at"] = now_ms // 1000
    entry["ts"] = now_ms
    return entry


def _edit_entries_match(existing: dict[str, Any], incoming_nid: int | None, incoming_cid: int | None) -> bool:
    ex_nid = int(existing["note_id"]) if existing.get("note_id") else None
    ex_cid = int(existing["card_id"]) if existing.get("card_id") else None
    if incoming_nid and ex_nid and incoming_nid == ex_nid:
        if not incoming_cid or not ex_cid or incoming_cid == ex_cid:
            return True
        return False
    if incoming_cid and ex_cid and incoming_cid == ex_cid:
        return True
    return False


def _merge_into_edit_queue(edicoes: list[dict[str, Any]], clean_entry: dict[str, Any]) -> list[dict[str, Any]]:
    in_nid = clean_entry.get("note_id")
    in_cid = clean_entry.get("card_id")

    matched_indices: list[int] = []
    for idx, item in enumerate(edicoes):
        if isinstance(item, dict) and _edit_entries_match(item, in_nid, in_cid):
            matched_indices.append(idx)

    result: list[dict[str, Any]] = []
    if matched_indices:
        merged: dict[str, Any] = {}
        for m_idx in matched_indices:
            base_item = edicoes[m_idx]
            for k, v in base_item.items():
                if v is not None:
                    merged[k] = copy.deepcopy(v)
        for k, v in clean_entry.items():
            if v is not None:
                merged[k] = copy.deepcopy(v)

        first_idx = matched_indices[0]
        matched_set = set(matched_indices)
        for idx, item in enumerate(edicoes):
            if idx == first_idx:
                result.append(merged)
            elif idx not in matched_set:
                result.append(item)
    else:
        result = list(edicoes)
        result.append(clean_entry)

    # Se alterou campos de nota (frente/verso/tags) e existem outros cards da mesma nota na fila, propaga
    if in_nid:
        note_level_keys = [k for k in ("frente", "verso", "tags") if k in clean_entry]
        if note_level_keys:
            for item in result:
                if not isinstance(item, dict):
                    continue
                ex_nid = int(item["note_id"]) if item.get("note_id") else None
                ex_cid = int(item["card_id"]) if item.get("card_id") else None
                if ex_nid == in_nid and (not in_cid or ex_cid != in_cid):
                    for k in note_level_keys:
                        item[k] = copy.deepcopy(clean_entry[k])
                    item["updated_at"] = clean_entry["updated_at"]

    return result


_COMPACT_PATHS = {PATH_ACERVO, PATH_AGENDA}
_PROTECTED_BRANCHES = {"main", "master"}


def default_config() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "tema": "light",
        "cor_destaque": "#0284C7",
        "modo_ia": "turbo",
        "modelo_ia": "gemini-4-hydrogen",
        "ia_perfil": {},
        "preferencias": {},
    }


def default_estudos() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "resumos_notion": [],
        "historico_revisoes": {},
        "progresso_aulas": [],
        "listas_questoes": [],
        "erros": [],
        "simulados": [],
        "calendario_med": [],
        "notas_estudo": [],
    }


def default_anki_queue() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "respostas_pendentes": [],
        "edicoes_pendentes": [],
        "novos_pendentes": [],
        "srs_state": {},
    }


def default_agenda() -> dict[str, Any]:
    return {
        "agenda_data": "",
        "agenda_idx": 0,
        "cards": [],
    }


class StorageBackend(Protocol):
    def read_json(self, path: str, *, force_refresh: bool = False) -> Any | None: ...
    def write_json(self, path: str, data: Any, message: str) -> bool: ...
    def exists(self, path: str) -> bool: ...


def _serialize_json(path: str, data: Any) -> str:
    if path in _COMPACT_PATHS or path.startswith(PATH_SNAPSHOT_PREFIX):
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(data, ensure_ascii=False, indent=2)


class LocalJsonStore:
    """Backend em disco para desenvolvimento offline e testes determinísticos."""

    def __init__(self, root_dir: str | Path = ".local_data") -> None:
        self.root = Path(root_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _resolve(self, path: str) -> Path:
        full = (self.root / path).resolve()
        root_res = self.root.resolve()
        if not str(full).startswith(str(root_res)):
            raise ValueError(f"Caminho fora do diretório de dados: {path}")
        return full

    def exists(self, path: str) -> bool:
        return self._resolve(path).is_file()

    def read_json(self, path: str, *, force_refresh: bool = False) -> Any | None:
        target = self._resolve(path)
        with self._lock:
            if not target.is_file():
                return None
            return json.loads(target.read_text(encoding="utf-8"))

    def write_json(self, path: str, data: Any, message: str) -> bool:
        target = self._resolve(path)
        payload = _serialize_json(path, data)
        with self._lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(target)
        return True


class GitHubBranchStore:
    """Backend via GitHub API gravando exclusivamente na branch de dados (nunca em main/master)."""

    def __init__(
        self,
        token: str,
        repo: str,
        branch: str = "data-sync",
        *,
        timeout_s: float = 20.0,
        cache_ttl_s: float = 60.0,
    ) -> None:
        clean_branch = branch.strip()
        if clean_branch in _PROTECTED_BRANCHES:
            raise ValueError(f"Gravação bloqueada na branch protegida: {clean_branch}")
        self.token = token.strip()
        self.repo = repo.strip()
        self.branch = clean_branch
        self.timeout_s = timeout_s
        self.cache_ttl_s = cache_ttl_s
        self._lock = threading.Lock()
        self._sha_cache: dict[str, str] = {}
        self._data_cache: dict[str, tuple[float, Any]] = {}

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "estudos-v2-storage",
            "Content-Type": "application/json",
        }

    def _request_json(
        self, method: str, endpoint: str, body: dict[str, Any] | None = None
    ) -> tuple[int, Any]:
        url = f"https://api.github.com/repos/{self.repo}/{endpoint.lstrip('/')}"
        raw_body = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=raw_body, headers=self._headers(), method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(err_body)
            except Exception:
                parsed = {"message": err_body}
            return exc.code, parsed

    def _lookup_sha_from_dir(self, path: str) -> str | None:
        parent = str(Path(path).parent)
        name = Path(path).name
        prefix = "" if parent in ("", ".") else f"/{urllib.parse.quote(parent)}"
        ref = urllib.parse.quote(self.branch, safe="")
        status, payload = self._request_json("GET", f"contents{prefix}?ref={ref}")
        if status != 200 or not isinstance(payload, list):
            return None
        for entry in payload:
            if isinstance(entry, dict) and entry.get("name") == name:
                return entry.get("sha")
        return None

    def _read_blob_text(self, sha: str) -> str | None:
        status, payload = self._request_json("GET", f"git/blobs/{sha}")
        if status != 200 or not isinstance(payload, dict):
            return None
        content_b64 = payload.get("content", "")
        return base64.b64decode(content_b64).decode("utf-8")

    def _fetch_remote_sha(self, path: str) -> str | None:
        quoted = urllib.parse.quote(path)
        ref = urllib.parse.quote(self.branch, safe="")
        status, payload = self._request_json("GET", f"contents/{quoted}?ref={ref}")
        if status == 200 and isinstance(payload, dict):
            sha = payload.get("sha")
            if sha:
                with self._lock:
                    self._sha_cache[path] = sha
            return sha
        if status == 403:
            sha = self._lookup_sha_from_dir(path)
            if sha:
                with self._lock:
                    self._sha_cache[path] = sha
            return sha
        return None

    def exists(self, path: str) -> bool:
        with self._lock:
            if path in self._sha_cache:
                return True
        return self._fetch_remote_sha(path) is not None

    def read_json(self, path: str, *, force_refresh: bool = False) -> Any | None:
        now = time.time()
        if not force_refresh:
            with self._lock:
                cached = self._data_cache.get(path)
                if cached and (now - cached[0]) <= self.cache_ttl_s:
                    return copy.deepcopy(cached[1])

        quoted = urllib.parse.quote(path)
        ref = urllib.parse.quote(self.branch, safe="")
        status, payload = self._request_json("GET", f"contents/{quoted}?ref={ref}")
        raw_text: str | None = None
        sha: str | None = None

        if status == 200 and isinstance(payload, dict):
            sha = payload.get("sha")
            if payload.get("content") and payload.get("encoding") == "base64":
                raw_text = base64.b64decode(payload["content"]).decode("utf-8")
            elif sha:
                raw_text = self._read_blob_text(sha)
        elif status == 403:
            sha = self._lookup_sha_from_dir(path)
            if sha:
                raw_text = self._read_blob_text(sha)
        elif status == 404:
            return None
        else:
            msg = payload.get("message", status) if isinstance(payload, dict) else status
            raise RuntimeError(f"Erro ao ler {path} em {self.branch}: {msg}")

        if raw_text is None:
            return None

        data = json.loads(raw_text)
        with self._lock:
            if sha:
                self._sha_cache[path] = sha
            self._data_cache[path] = (now, copy.deepcopy(data))
        return data

    def write_json(
        self,
        path: str,
        data: Any,
        message: str,
        *,
        raise_on_conflict: bool = False,
        max_attempts: int = 5,
    ) -> bool:
        payload_str = _serialize_json(path, data)
        content_b64 = base64.b64encode(payload_str.encode("utf-8")).decode("ascii")
        quoted = urllib.parse.quote(path)

        for attempt in range(max(1, max_attempts)):
            with self._lock:
                sha = self._sha_cache.get(path)
            if sha is None:
                sha = self._fetch_remote_sha(path)

            body: dict[str, Any] = {
                "message": message,
                "content": content_b64,
                "branch": self.branch,
            }
            if sha:
                body["sha"] = sha

            status, resp = self._request_json("PUT", f"contents/{quoted}", body)
            if status in (200, 201):
                new_sha = resp.get("content", {}).get("sha") if isinstance(resp, dict) else None
                with self._lock:
                    if new_sha:
                        self._sha_cache[path] = new_sha
                    self._data_cache[path] = (time.time(), copy.deepcopy(data))
                return True
            if status in (409, 422):
                with self._lock:
                    self._sha_cache.pop(path, None)
                    self._data_cache.pop(path, None)
                if raise_on_conflict:
                    raise GitHubConflictError(f"Conflito {status} ao salvar {path} em {self.branch}.")
                if attempt + 1 < max_attempts:
                    self._fetch_remote_sha(path)
                    time.sleep(min(0.4, 0.05 * (attempt + 1)))
                    continue
            if status >= 500 and attempt + 1 < max_attempts:
                time.sleep(min(0.6, 0.15 * (attempt + 1)))
                continue
            msg = resp.get("message", status) if isinstance(resp, dict) else status
            raise RuntimeError(f"Erro ao salvar {path} em {self.branch}: {msg}")
        return False


class GitHubConflictError(RuntimeError):
    """Sinaliza conflito HTTP 409/422 para permitir reload + merge antes de reenviar."""


class StudyRepository:
    """Interface particionada de dados com migração segura, lock de escrita e retry 409."""

    def __init__(self, backend: StorageBackend) -> None:
        self.backend = backend
        self._timers: dict[str, threading.Timer] = {}
        self._pending_fns: dict[str, Callable[[], None]] = {}
        self._lock = threading.Lock()
        self._write_lock = threading.RLock()
        self.data_version: int = 0

    def _bump_version(self) -> None:
        self.data_version += 1

    def load_config(self, *, force_refresh: bool = False) -> dict[str, Any]:
        base = default_config()
        raw = self.backend.read_json(PATH_CONFIG, force_refresh=force_refresh)
        if isinstance(raw, dict):
            base.update(raw)
        return base

    def save_config(self, cfg: dict[str, Any]) -> bool:
        with self._write_lock:
            clean = default_config()
            clean.update(cfg)
            return self.backend.write_json(PATH_CONFIG, clean, "sync(v2): config")

    def load_estudos(self, *, force_refresh: bool = False) -> dict[str, Any]:
        base = default_estudos()
        raw = self.backend.read_json(PATH_ESTUDOS, force_refresh=force_refresh)
        if isinstance(raw, dict):
            for k in ("anki_cloud", "agenda_hoje"):
                raw.pop(k, None)
            base.update(raw)
        return base

    def save_estudos(self, data: dict[str, Any]) -> bool:
        with self._write_lock:
            clean = default_estudos()
            clean.update({k: v for k, v in data.items() if k not in ("anki_cloud", "agenda_hoje")})
            return self.backend.write_json(PATH_ESTUDOS, clean, "sync(v2): estudos")

    def load_anki_queue(self, *, force_refresh: bool = False) -> dict[str, Any]:
        base = default_anki_queue()
        raw = self.backend.read_json(PATH_ANKI_QUEUE, force_refresh=force_refresh)
        if isinstance(raw, dict):
            for k in base:
                if k in raw:
                    base[k] = raw[k]
        if not isinstance(base.get("srs_state"), dict):
            base["srs_state"] = {}
        return base

    def save_anki_queue(self, queue: dict[str, Any], *, raise_on_conflict: bool = False) -> bool:
        # Trava determinística: agenda_hoje nunca volta para dentro da fila leve.
        clean = {
            "schema_version": 2,
            "respostas_pendentes": list(queue.get("respostas_pendentes", [])),
            "edicoes_pendentes": list(queue.get("edicoes_pendentes", [])),
            "novos_pendentes": list(queue.get("novos_pendentes", [])),
        }
        srs_raw = queue.get("srs_state")
        if isinstance(srs_raw, dict) and srs_raw:
            clean["srs_state"] = copy.deepcopy(srs_raw)
        with self._write_lock:
            if isinstance(self.backend, GitHubBranchStore) or hasattr(self.backend, "write_json"):
                try:
                    ok = self.backend.write_json(
                        PATH_ANKI_QUEUE,
                        clean,
                        "sync(v2): fila anki",
                        raise_on_conflict=raise_on_conflict,
                    )
                except TypeError:
                    ok = self.backend.write_json(PATH_ANKI_QUEUE, clean, "sync(v2): fila anki")
                if ok:
                    self._bump_version()
                return ok
        return False

    def mutate_anki_queue(self, mutator: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
        """Executa read-modify-write atômico na fila com reload automático em caso de conflito 409."""
        with self._write_lock:
            for attempt in range(4):
                current = self.load_anki_queue(force_refresh=(attempt > 0))
                working = copy.deepcopy(current)
                changed = mutator(working)
                if not changed:
                    return working
                try:
                    self.save_anki_queue(working, raise_on_conflict=True)
                    return working
                except GitHubConflictError:
                    if attempt == 3:
                        self.save_anki_queue(working, raise_on_conflict=False)
                        return working
                    continue
            return self.load_anki_queue(force_refresh=True)

    def ack_anki_queue(
        self,
        *,
        applied_answers: list[dict[str, Any]] | None = None,
        applied_card_ids: list[int] | None = None,
        applied_note_ids: list[int] | None = None,
        applied_edit_card_ids: list[int] | None = None,
        applied_new_fingerprints: list[str] | None = None,
    ) -> dict[str, Any]:
        """Remove da fila APENAS os itens confirmados pelo AnkiConnect local (seguro contra 409)."""
        summary: dict[str, Any] = {}

        def _apply_ack(current: dict[str, Any]) -> bool:
            pair_budget: Counter[tuple[int, int]] = Counter()
            for ans in applied_answers or []:
                if isinstance(ans, dict) and ans.get("card_id"):
                    pair_budget[(int(ans["card_id"]), int(ans.get("ease", 3)))] += 1
            cid_budget: Counter[int] = Counter(int(c) for c in (applied_card_ids or []))
            nid_budget: Counter[int] = Counter(int(n) for n in (applied_note_ids or []))
            edit_cid_budget: Counter[int] = Counter(int(c) for c in (applied_edit_card_ids or []))
            fp_budget: Counter[str] = Counter(str(fp) for fp in (applied_new_fingerprints or []))

            rem_answers, removed_answers = [], 0
            for item in current.get("respostas_pendentes") or []:
                cid = int(item["card_id"]) if isinstance(item, dict) and item.get("card_id") else None
                ease = int(item.get("ease", 3)) if isinstance(item, dict) else 3
                if cid is not None and pair_budget[(cid, ease)] > 0:
                    pair_budget[(cid, ease)] -= 1
                    removed_answers += 1
                elif cid is not None and cid_budget[cid] > 0:
                    cid_budget[cid] -= 1
                    removed_answers += 1
                else:
                    rem_answers.append(item)

            rem_edits, removed_edits = [], 0
            for item in current.get("edicoes_pendentes") or []:
                nid = int(item["note_id"]) if isinstance(item, dict) and item.get("note_id") else None
                cid = int(item["card_id"]) if isinstance(item, dict) and item.get("card_id") else None
                if cid is not None and edit_cid_budget[cid] > 0:
                    edit_cid_budget[cid] -= 1
                    if nid is not None and nid_budget[nid] > 0:
                        nid_budget[nid] -= 1
                    removed_edits += 1
                elif nid is not None and nid_budget[nid] > 0:
                    nid_budget[nid] -= 1
                    removed_edits += 1
                else:
                    rem_edits.append(item)

            rem_new, removed_new = [], 0
            for item in current.get("novos_pendentes") or []:
                fp = new_card_fingerprint(item) if isinstance(item, dict) else ""
                if fp and fp_budget[fp] > 0:
                    fp_budget[fp] -= 1
                    removed_new += 1
                else:
                    rem_new.append(item)

            current["schema_version"] = 2
            current["respostas_pendentes"] = rem_answers
            current["edicoes_pendentes"] = rem_edits
            current["novos_pendentes"] = rem_new
            summary["removed"] = {"respostas": removed_answers, "edicoes": removed_edits, "novos": removed_new}
            summary["remaining"] = {"respostas": len(rem_answers), "edicoes": len(rem_edits), "novos": len(rem_new)}
            return bool(removed_answers or removed_edits or removed_new)

        with self._write_lock:
            for attempt in range(4):
                current = self.load_anki_queue(force_refresh=True)
                working = copy.deepcopy(current)
                changed = _apply_ack(working)
                if not changed:
                    return {**summary, "queue": working}
                try:
                    self.save_anki_queue(working, raise_on_conflict=True)
                    return {**summary, "queue": working}
                except GitHubConflictError:
                    if attempt == 3:
                        self.save_anki_queue(working, raise_on_conflict=False)
                        return {**summary, "queue": working}
                    continue
            return {**summary, "queue": self.load_anki_queue(force_refresh=True)}

    def _snapshot_path(self, page_id: str) -> str:
        raw = str(page_id or "").strip()
        if not raw or ".." in raw or "/" in raw or "\\" in raw or not re.fullmatch(r"[A-Za-z0-9_-]{4,80}", raw):
            raise ValueError(f"page_id inválido para snapshot: {raw!r}")
        return f"{PATH_SNAPSHOT_PREFIX}{raw}.json"

    def save_notion_snapshot(self, page_id: str, title: str, raw_blocks: list[dict[str, Any]]) -> str:
        path = self._snapshot_path(page_id)
        payload = {"page_id": page_id, "title": title, "saved_at": int(time.time()), "blocks": raw_blocks}
        self.backend.write_json(path, payload, f"backup(v2): snapshot notion {page_id[:12]}")
        return path

    def load_notion_snapshot(self, page_id: str) -> dict[str, Any] | None:
        raw = self.backend.read_json(self._snapshot_path(page_id), force_refresh=True)
        return raw if isinstance(raw, dict) else None

    def load_agenda(self, *, force_refresh: bool = False) -> dict[str, Any]:
        base = default_agenda()
        raw = self.backend.read_json(PATH_AGENDA, force_refresh=force_refresh)
        if isinstance(raw, dict):
            cards = raw.get("cards", raw.get("agenda_hoje", []))
            base["agenda_data"] = str(raw.get("agenda_data", ""))
            base["agenda_idx"] = int(raw.get("agenda_idx", 0) or 0)
            base["cards"] = cards if isinstance(cards, list) else []
            if raw.get("anchor_due") is not None:
                try:
                    base["anchor_due"] = int(raw["anchor_due"])
                except (TypeError, ValueError):
                    pass
        return base

    def save_agenda(self, agenda: dict[str, Any], *, raise_on_conflict: bool = False) -> bool:
        clean: dict[str, Any] = {
            "agenda_data": str(agenda.get("agenda_data", "")),
            "agenda_idx": int(agenda.get("agenda_idx", 0) or 0),
            "cards": list(agenda.get("cards", agenda.get("agenda_hoje", []))),
        }
        if agenda.get("anchor_due") is not None:
            try:
                clean["anchor_due"] = int(agenda["anchor_due"])
            except (TypeError, ValueError):
                pass
        with self._write_lock:
            try:
                ok = self.backend.write_json(
                    PATH_AGENDA,
                    clean,
                    "sync(v2): agenda do dia",
                    raise_on_conflict=raise_on_conflict,
                )
            except TypeError:
                ok = self.backend.write_json(PATH_AGENDA, clean, "sync(v2): agenda do dia")
            if ok:
                self._bump_version()
            return ok

    def mutate_agenda(self, mutator: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
        """Executa read-modify-write atômico na agenda com reload automático em conflito 409."""
        with self._write_lock:
            for attempt in range(4):
                current = self.load_agenda(force_refresh=(attempt > 0))
                working = copy.deepcopy(current)
                changed = mutator(working)
                if not changed:
                    return working
                try:
                    self.save_agenda(working, raise_on_conflict=True)
                    return working
                except GitHubConflictError:
                    if attempt == 3:
                        self.save_agenda(working, raise_on_conflict=False)
                        return working
                    continue
            return self.load_agenda(force_refresh=True)

    def load_acervo(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        raw = self.backend.read_json(PATH_ACERVO, force_refresh=force_refresh)
        return raw if isinstance(raw, list) else []

    def save_acervo(self, cards: list[dict[str, Any]], *, raise_on_conflict: bool = False) -> bool:
        with self._write_lock:
            try:
                ok = self.backend.write_json(
                    PATH_ACERVO,
                    cards,
                    f"sync(v2): acervo anki ({len(cards)} cards)",
                    raise_on_conflict=raise_on_conflict,
                )
            except TypeError:
                ok = self.backend.write_json(
                    PATH_ACERVO, cards, f"sync(v2): acervo anki ({len(cards)} cards)"
                )
            if ok:
                self._bump_version()
            return ok

    def replace_acervo(self, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Substitui o acervo_anki.json do zero de forma atômica (sem carregar lixo antigo)."""
        clean_cards = [copy.deepcopy(c) for c in cards if isinstance(c, dict) and not is_anki_placeholder_card(c)]
        with self._write_lock:
            for attempt in range(4):
                try:
                    self.save_acervo(clean_cards, raise_on_conflict=True)
                    return clean_cards
                except GitHubConflictError:
                    if attempt == 3:
                        self.save_acervo(clean_cards, raise_on_conflict=False)
                        return clean_cards
                    continue
            return clean_cards

    def mutate_acervo(self, mutator: Callable[[list[dict[str, Any]]], bool]) -> list[dict[str, Any]]:
        """Executa read-modify-write atômico no acervo com reload automático em conflito 409."""
        with self._write_lock:
            for attempt in range(4):
                current = self.load_acervo(force_refresh=(attempt > 0))
                working = copy.deepcopy(current)
                changed = mutator(working)
                if not changed:
                    return working
                try:
                    self.save_acervo(working, raise_on_conflict=True)
                    return working
                except GitHubConflictError:
                    if attempt == 3:
                        self.save_acervo(working, raise_on_conflict=False)
                        return working
                    continue
            return self.load_acervo(force_refresh=True)

    def load_anki_media_map(self, *, force_refresh: bool = False) -> dict[str, str]:
        raw = self.backend.read_json(PATH_ANKI_MEDIA_MAP, force_refresh=force_refresh)
        if not isinstance(raw, dict):
            return {}
        out: dict[str, str] = {}
        for k, v in raw.items():
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if ks and vs.startswith(("http://", "https://")):
                out[ks] = vs
        return out

    def save_anki_media_map(self, media_map: dict[str, str], *, raise_on_conflict: bool = False) -> bool:
        clean: dict[str, str] = {}
        for k, v in (media_map or {}).items():
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if ks and vs.startswith(("http://", "https://")):
                clean[ks] = vs
        with self._write_lock:
            try:
                ok = self.backend.write_json(
                    PATH_ANKI_MEDIA_MAP,
                    clean,
                    f"sync(v2): mapa de mídia Anki ({len(clean)} arquivos)",
                    raise_on_conflict=raise_on_conflict,
                )
            except TypeError:
                ok = self.backend.write_json(
                    PATH_ANKI_MEDIA_MAP,
                    clean,
                    f"sync(v2): mapa de mídia Anki ({len(clean)} arquivos)",
                )
            if ok:
                self._bump_version()
            return ok

    def merge_anki_media_map(self, additions: dict[str, str]) -> dict[str, str]:
        """Mescla novos mapeamentos filename -> URL pública de forma atômica."""
        clean_add = {
            str(k or "").strip(): str(v or "").strip()
            for k, v in (additions or {}).items()
            if str(k or "").strip() and str(v or "").strip().startswith(("http://", "https://"))
        }
        if not clean_add:
            return self.load_anki_media_map()
        with self._write_lock:
            for attempt in range(4):
                current = self.load_anki_media_map(force_refresh=(attempt > 0))
                merged = dict(current)
                changed = False
                for k, v in clean_add.items():
                    if merged.get(k) != v:
                        merged[k] = v
                        changed = True
                if not changed:
                    return merged
                try:
                    self.save_anki_media_map(merged, raise_on_conflict=True)
                    return merged
                except GitHubConflictError:
                    if attempt == 3:
                        self.save_anki_media_map(merged, raise_on_conflict=False)
                        return merged
                    continue
            return self.load_anki_media_map(force_refresh=True)

    def load_medical_image_library(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        raw = self.backend.read_json(PATH_MEDICAL_IMAGE_LIBRARY, force_refresh=force_refresh)
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for it in raw:
            if not isinstance(it, dict):
                continue
            url = str(it.get("image_url") or "").strip()
            if not url.startswith(("http://", "https://")) or url in seen:
                continue
            seen.add(url)
            out.append(dict(it))
        return out

    def save_medical_image_library(self, items: list[dict[str, Any]], *, raise_on_conflict: bool = False) -> bool:
        clean: list[dict[str, Any]] = []
        seen: set[str] = set()
        for it in (items or [])[:500]:
            if not isinstance(it, dict):
                continue
            url = str(it.get("image_url") or "").strip()
            if not url.startswith(("http://", "https://")) or url in seen:
                continue
            seen.add(url)
            clean.append(dict(it))
        with self._write_lock:
            try:
                ok = self.backend.write_json(
                    PATH_MEDICAL_IMAGE_LIBRARY,
                    clean,
                    f"sync(v2): biblioteca visual médica ({len(clean)} imagens)",
                    raise_on_conflict=raise_on_conflict,
                )
            except TypeError:
                ok = self.backend.write_json(
                    PATH_MEDICAL_IMAGE_LIBRARY,
                    clean,
                    f"sync(v2): biblioteca visual médica ({len(clean)} imagens)",
                )
            if ok:
                self._bump_version()
            return ok

    def record_medical_image_library_item(self, item: dict[str, Any]) -> list[dict[str, Any]]:
        url = str((item or {}).get("image_url") or "").strip()
        if not url.startswith(("http://", "https://")):
            return self.load_medical_image_library()
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with self._write_lock:
            for attempt in range(4):
                current = self.load_medical_image_library(force_refresh=(attempt > 0))
                existing_idx = next((i for i, x in enumerate(current) if str(x.get("image_url") or "").strip() == url), -1)
                if existing_idx >= 0:
                    prev = dict(current.pop(existing_idx))
                    prev["uses"] = int(prev.get("uses") or 1) + 1
                    prev["last_used_at"] = now_iso
                    if item.get("caption"):
                        prev["caption"] = str(item["caption"])[:160]
                    if item.get("title") and (not prev.get("title") or prev.get("title") == "Imagem do acervo"):
                        prev["title"] = str(item["title"])[:100]
                    if item.get("card_topic"):
                        prev["card_topic"] = str(item["card_topic"])[:90]
                    tags_prev = [str(t) for t in (prev.get("tags") or []) if str(t).strip()]
                    tags_new = [str(t) for t in (item.get("tags") or []) if str(t).strip()]
                    merged_tags = list(dict.fromkeys(tags_prev + tags_new))[:8]
                    prev["tags"] = merged_tags
                    entry = prev
                else:
                    entry = {
                        "id": str(item.get("id") or f"lib_{hashlib.sha1(url.encode('utf-8')).hexdigest()[:12]}"),
                        "image_url": url,
                        "thumb_url": str(item.get("thumb_url") or url).strip(),
                        "title": str(item.get("title") or item.get("caption") or "Imagem médica").strip()[:100],
                        "caption": str(item.get("caption") or "").strip()[:160],
                        "source": str(item.get("source") or "Meu Acervo").strip()[:60],
                        "tags": [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()][:8],
                        "card_topic": str(item.get("card_topic") or "").strip()[:90],
                        "uses": 1,
                        "created_at": now_iso,
                        "last_used_at": now_iso,
                    }
                updated = [entry] + current[:499]
                try:
                    self.save_medical_image_library(updated, raise_on_conflict=True)
                    return updated
                except GitHubConflictError:
                    if attempt == 3:
                        self.save_medical_image_library(updated, raise_on_conflict=False)
                        return updated
                    continue
            return self.load_medical_image_library(force_refresh=True)

    def delete_medical_image_library_item(self, item_id: str) -> list[dict[str, Any]]:
        target = str(item_id or "").strip()
        if not target:
            return self.load_medical_image_library()
        with self._write_lock:
            current = self.load_medical_image_library(force_refresh=True)
            updated = [x for x in current if str(x.get("id") or "") != target and str(x.get("image_url") or "") != target]
            if len(updated) != len(current):
                self.save_medical_image_library(updated, raise_on_conflict=False)
            return updated

    def upsert_anki_edit(self, edit_entry: dict[str, Any]) -> dict[str, Any]:
        """Mescla edição pendente do mesmo note_id/card_id preservando alterações anteriores."""
        clean_entry = _prepare_edit_entry(edit_entry)

        def _mutate(q: dict[str, Any]) -> bool:
            edicoes = list(q.get("edicoes_pendentes") or [])
            q["edicoes_pendentes"] = _merge_into_edit_queue(edicoes, clean_entry)
            return True

        return self.mutate_anki_queue(_mutate)

    def upsert_anki_edits_bulk(self, edit_entries: list[dict[str, Any]]) -> dict[str, Any]:
        """Mescla um lote de edições pendentes em uma única mutação atômica da fila."""
        clean_entries = [_prepare_edit_entry(e) for e in edit_entries]
        if not clean_entries:
            return self.load_anki_queue()

        def _mutate(q: dict[str, Any]) -> bool:
            edicoes = list(q.get("edicoes_pendentes") or [])
            for clean_entry in clean_entries:
                edicoes = _merge_into_edit_queue(edicoes, clean_entry)
            q["edicoes_pendentes"] = edicoes
            return True

        return self.mutate_anki_queue(_mutate)

    def migrate_from_legacy_if_needed(self) -> dict[str, Any]:
        """Particiona dados_estudos.json legado para v2/*.json sem apagar o arquivo original."""
        need_cfg = not self.backend.exists(PATH_CONFIG)
        need_est = not self.backend.exists(PATH_ESTUDOS)
        need_q = not self.backend.exists(PATH_ANKI_QUEUE)
        need_ag = not self.backend.exists(PATH_AGENDA)
        if not (need_cfg or need_est or need_q):
            return {"migrated": False, "written": [], "queue_counts": {}}

        legacy = self.backend.read_json(PATH_LEGACY_DADOS, force_refresh=True)
        if not isinstance(legacy, dict):
            return {"migrated": False, "written": [], "queue_counts": {}}

        written: list[str] = []
        if need_cfg:
            cfg = default_config()
            if isinstance(legacy.get("config"), dict):
                cfg["preferencias"] = legacy["config"]
            if isinstance(legacy.get("ia_perfil"), dict):
                cfg["ia_perfil"] = legacy["ia_perfil"]
            self.save_config(cfg)
            written.append(PATH_CONFIG)

        if need_est:
            est = default_estudos()
            for field in (
                "resumos_notion",
                "historico_revisoes",
                "progresso_aulas",
                "listas_questoes",
                "erros",
                "simulados",
                "calendario_med",
                "notas_estudo",
            ):
                if field in legacy:
                    est[field] = legacy[field]
            self.save_estudos(est)
            written.append(PATH_ESTUDOS)

        ac = legacy.get("anki_cloud") if isinstance(legacy.get("anki_cloud"), dict) else {}
        queue_counts = {
            "respostas_pendentes": len(ac.get("respostas_pendentes", [])),
            "edicoes_pendentes": len(ac.get("edicoes_pendentes", [])),
            "novos_pendentes": len(ac.get("novos_pendentes", [])),
        }
        if need_q:
            self.save_anki_queue(ac)
            written.append(PATH_ANKI_QUEUE)

        if need_ag and ac.get("agenda_hoje"):
            self.save_agenda(
                {
                    "agenda_data": ac.get("agenda_data", ""),
                    "agenda_idx": ac.get("agenda_idx", 0),
                    "cards": ac.get("agenda_hoje", []),
                }
            )
            written.append(PATH_AGENDA)

        return {"migrated": bool(written), "written": written, "queue_counts": queue_counts}

    def schedule_write(self, key: str, fn: Callable[[], None], delay_s: float = 1.5) -> None:
        with self._lock:
            prev = self._timers.pop(key, None)
            if prev:
                prev.cancel()
            self._pending_fns[key] = fn

            def _run() -> None:
                with self._lock:
                    self._timers.pop(key, None)
                    task = self._pending_fns.pop(key, None)
                if task:
                    task()

            timer = threading.Timer(delay_s, _run)
            timer.daemon = True
            self._timers[key] = timer
            timer.start()

    def flush(self) -> None:
        with self._lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()
            tasks = list(self._pending_fns.values())
            self._pending_fns.clear()
        for task in tasks:
            task()


class PrefixedStorageBackend:
    """Isola leitura/escrita de um usuario sob um prefixo (ex.: users/<user_id>/)."""

    def __init__(self, inner: StorageBackend, prefix: str = "") -> None:
        clean = str(prefix or "").strip().strip("/")
        self._inner = inner
        self._prefix = f"{clean}/" if clean else ""

    def _p(self, path: str) -> str:
        rel = str(path or "").lstrip("/")
        return f"{self._prefix}{rel}" if self._prefix else rel

    def read_json(self, path: str, *, force_refresh: bool = False) -> Any | None:
        return self._inner.read_json(self._p(path), force_refresh=force_refresh)

    def write_json(self, path: str, data: Any, message: str, **kwargs: Any) -> bool:
        return self._inner.write_json(self._p(path), data, message, **kwargs)

    def exists(self, path: str) -> bool:
        return self._inner.exists(self._p(path))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def create_default_repository(
    local_dir: str | Path = ".local_data",
    *,
    prefix: str = "",
) -> StudyRepository:
    if get_storage_mode() == "github":
        token, repo, branch = get_github_config()
        backend: StorageBackend = GitHubBranchStore(token=token, repo=repo, branch=branch)
    else:
        backend = LocalJsonStore(root_dir=local_dir)
    if prefix:
        backend = PrefixedStorageBackend(backend, prefix=prefix)
    return StudyRepository(backend)
