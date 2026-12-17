"""Cliente HTTP determinístico para API do Notion com rate limit, retry e preservação/upload de imagens."""
from __future__ import annotations

import copy
import hashlib
import json
import mimetypes
from pathlib import Path
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request
import uuid

from backend.core.config import get_notion_config
from backend.core.notion_tools import (
    NOTION_MAX_BATCH,
    blocks_to_markdown,
    blocks_to_markdown_with_media,
    build_image_block,
    chunk_blocks,
    detect_unsupported_blocks,
    extract_child_pages,
    find_image_anchors,
    summarize_unsupported_blocks,
    format_notion_id,
    resolve_image_anchors,
)

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
DEFAULT_MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MiB (limite do plano gratuito do Notion)
NON_RECURSIVE_BLOCK_TYPES: set[str] = {"child_page", "child_database"}
PAGE_READ_CACHE_TTL_S = 60.0


class UnsupportedNotionBlocksError(RuntimeError):
    def __init__(self, unsupported: list[dict[str, str]]) -> None:
        self.unsupported = unsupported
        resumo = summarize_unsupported_blocks(unsupported)
        super().__init__(f"Substituição bloqueada: a página contém blocos que seriam perdidos ({resumo}). Crie uma cópia nova.")


class NotionAPIError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"Notion API ({status}): {message}")
        self.status = status


def _encode_multipart(filename: str, content_bytes: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = f"----EstudosV2{uuid.uuid4().hex}"
    safe_name = Path(filename or "imagem.png").name.replace('"', "")
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    return head + content_bytes + tail, boundary


class NotionClient:
    """Wrapper com espaçamento mínimo entre requisições, retry em 429/5xx e file_uploads."""

    def __init__(
        self,
        token: str | None = None,
        *,
        min_interval_s: float = 0.35,
        timeout_s: float = 15.0,
        max_retries: int = 2,
    ) -> None:
        default_token, _ = get_notion_config()
        self.token = (token if token is not None else default_token).strip()
        self.min_interval_s = max(0.0, min_interval_s)
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._lock = threading.Lock()
        self._next_allowed_ts = 0.0

    def _wait_slot(self) -> None:
        if self.min_interval_s <= 0:
            return
        with self._lock:
            now = time.monotonic()
            wait = self._next_allowed_ts - now
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
            self._next_allowed_ts = now + self.min_interval_s

    def _penalize(self, delay_s: float) -> None:
        with self._lock:
            self._next_allowed_ts = max(self._next_allowed_ts, time.monotonic() + delay_s)

    def _headers(self, content_type: str = "application/json") -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": content_type,
            "User-Agent": "estudos-v2-notion",
        }

    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if not self.token:
            raise NotionAPIError(401, "NOTION_TOKEN não configurado.")

        url = f"{NOTION_API_BASE}/{path.lstrip('/')}"
        raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None

        for attempt in range(self.max_retries + 1):
            self._wait_slot()
            req = urllib.request.Request(url, data=raw_body, headers=self._headers(), method=method)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    text = resp.read().decode("utf-8")
                    return json.loads(text) if text else {}
            except urllib.error.HTTPError as exc:
                err_text = exc.read().decode("utf-8", errors="replace")
                try:
                    msg = str(json.loads(err_text).get("message", err_text))
                except Exception:
                    msg = err_text

                if exc.code == 429 and attempt < self.max_retries:
                    retry_after = float(exc.headers.get("Retry-After", "1.5") or 1.5)
                    self._penalize(retry_after)
                    time.sleep(min(retry_after, 5.0))
                    continue
                if exc.code >= 500 and attempt < self.max_retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                raise NotionAPIError(exc.code, msg) from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < self.max_retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                raise NotionAPIError(503, f"Falha de rede Notion: {exc}") from exc
        raise NotionAPIError(500, "Falha inesperada na requisição Notion.")

    def download_url_bytes(self, url: str, *, max_bytes: int = DEFAULT_MAX_IMAGE_BYTES) -> tuple[bytes, str]:
        req = urllib.request.Request(url, headers={"User-Agent": "estudos-v2-notion"})
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise NotionAPIError(413, f"Imagem excede o limite de {max_bytes // (1024 * 1024)} MiB.")
            ctype = resp.headers.get("Content-Type", "image/png").split(";")[0].strip()
            return data, ctype or "image/png"

    def upload_image_bytes(
        self,
        filename: str,
        content_bytes: bytes,
        *,
        content_type: str = "",
        max_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
    ) -> str:
        """Envia imagem via API oficial POST /v1/file_uploads e retorna o file_upload_id."""
        if not self.token:
            raise NotionAPIError(401, "NOTION_TOKEN não configurado.")
        if not content_bytes:
            raise ValueError("Arquivo de imagem vazio.")
        if len(content_bytes) > max_bytes:
            raise NotionAPIError(413, f"Imagem '{filename}' excede {max_bytes // (1024 * 1024)} MiB.")

        guessed = mimetypes.guess_type(filename)[0] or "image/png"
        mime = (content_type or guessed).strip()
        created = self.request(
            "POST",
            "file_uploads",
            {"mode": "single_part", "filename": Path(filename).name, "content_type": mime},
        )
        upload_id = str(created.get("id", "")).strip()
        if not upload_id:
            raise NotionAPIError(500, "Notion não retornou 'id' ao iniciar file_upload.")

        multipart_body, boundary = _encode_multipart(filename, content_bytes, mime)
        self._wait_slot()
        url = f"{NOTION_API_BASE}/file_uploads/{upload_id}/send"
        req = urllib.request.Request(
            url,
            data=multipart_body,
            headers=self._headers(content_type=f"multipart/form-data; boundary={boundary}"),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                resp.read()
        except urllib.error.HTTPError as exc:
            err_text = exc.read().decode("utf-8", errors="replace")
            raise NotionAPIError(exc.code, f"Falha ao enviar bytes da imagem: {err_text}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise NotionAPIError(503, f"Falha de rede no upload da imagem: {exc}") from exc
        return upload_id

    def test_connection(self) -> tuple[bool, str]:
        try:
            me = self.request("GET", "users/me")
            name = me.get("name") or me.get("id") or "Integração ativa"
            return True, f"Conectado ({name})"
        except NotionAPIError as exc:
            return False, str(exc)

    def search_pages(self, query: str = "", *, page_size: int = 50, max_pages: int = 5) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        for _ in range(max(1, max_pages)):
            body: dict[str, Any] = {
                "filter": {"value": "page", "property": "object"},
                "sort": {"direction": "descending", "timestamp": "last_edited_time"},
                "page_size": max(1, min(int(page_size), 100)),
            }
            if query.strip():
                body["query"] = query.strip()
            if cursor:
                body["start_cursor"] = cursor
            res = self.request("POST", "search", body)
            results.extend(res.get("results") or [])
            next_cursor = res.get("next_cursor")
            if not res.get("has_more") or not next_cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor

        title_by_id: dict[str, str] = {}
        for item in results:
            pid = str(item.get("id", "") or "")
            title = extract_page_title(item)
            if pid:
                norm = format_notion_id(pid)
                title_by_id[norm] = title
                _remember_page_title(norm, title)

        out: list[dict[str, Any]] = []
        for item in results:
            parent_type, parent_id = extract_parent_info(item)
            norm_parent = format_notion_id(parent_id) if parent_id else ""
            parent_title = ""
            if norm_parent:
                parent_title = title_by_id.get(norm_parent) or _lookup_cached_title(norm_parent)
            out.append(
                {
                    "id": item.get("id", ""),
                    "title": extract_page_title(item),
                    "url": item.get("url", ""),
                    "last_edited_time": item.get("last_edited_time", ""),
                    "icon": extract_page_icon(item),
                    "parent_id": norm_parent,
                    "parent_type": parent_type,
                    "parent_title": parent_title,
                }
            )
        return out

    def list_workspace_root_pages(self) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            body: dict[str, Any] = {
                "filter": {"value": "page", "property": "object"},
                "page_size": 100,
            }
            if cursor:
                body["start_cursor"] = cursor
            res = self.request("POST", "search", body)
            for item in (res.get("results") or []):
                if item.get("archived") or item.get("in_trash"):
                    continue
                parent = item.get("parent") or {}
                if parent.get("type") != "workspace":
                    continue
                title = extract_page_title(item)
                if not title or title == "Sem título":
                    continue
                collected.append(
                    {
                        "id": item.get("id", ""),
                        "title": title,
                        "icon": extract_page_icon(item),
                    }
                )
            next_cursor = res.get("next_cursor")
            if not res.get("has_more") or not next_cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return collected

    def get_page_children_tree(self, page_id: str | None = None) -> dict[str, Any]:
        if not page_id or not str(page_id).strip():
            return {
                "id": "",
                "title": "Início",
                "icon": None,
                "has_content": False,
                "children": self.list_workspace_root_pages(),
            }

        clean_id = format_notion_id(page_id)
        meta = self.request("GET", f"pages/{clean_id}")
        title = extract_page_title(meta)
        icon = extract_page_icon(meta)
        top_blocks = self.get_block_children(clean_id, recursive=False, max_depth=0)

        children: list[dict[str, Any]] = []
        has_content = False
        visited_layout_ids: set[str] = set()

        def _walk(blocks: list[dict[str, Any]]) -> None:
            nonlocal has_content
            for blk in blocks:
                if blk.get("archived") or blk.get("in_trash"):
                    continue
                btype = str(blk.get("type") or "")
                if btype == "child_page":
                    cp_title = str((blk.get("child_page") or {}).get("title") or "").strip() or "Sem título"
                    cp_has_children = bool(blk.get("has_children"))
                    if cp_title == "Sem título" and not cp_has_children:
                        continue
                    children.append(
                        {
                            "id": blk.get("id", ""),
                            "title": cp_title,
                            "icon": extract_page_icon(blk),
                        }
                    )
                    continue

                if btype in ("column_list", "column", "synced_block"):
                    target_id = str(blk.get("id") or "")
                    if btype == "synced_block":
                        synced_from = (blk.get("synced_block") or {}).get("synced_from")
                        if isinstance(synced_from, dict) and synced_from.get("block_id"):
                            target_id = str(synced_from["block_id"])
                    if target_id and target_id not in visited_layout_ids and (blk.get("has_children") or btype == "synced_block"):
                        visited_layout_ids.add(target_id)
                        sub_blocks = self.get_block_children(target_id, recursive=False, max_depth=0)
                        _walk(sub_blocks)
                    continue

                if btype == "paragraph":
                    rt = (blk.get("paragraph") or {}).get("rich_text") or []
                    if any(str(x.get("plain_text", "")).strip() for x in rt):
                        has_content = True
                elif btype and btype != "child_database":
                    has_content = True

        _walk(top_blocks)
        return {
            "id": clean_id,
            "title": title,
            "icon": icon,
            "has_content": has_content,
            "children": children,
        }

    def get_block_children(
        self, block_id: str, *, recursive: bool = True, max_depth: int = 3, max_pages: int = 50
    ) -> list[dict[str, Any]]:
        clean_id = format_notion_id(block_id)
        collected: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        for _ in range(max(1, max_pages)):
            qs = f"page_size={NOTION_MAX_BATCH}"
            if cursor:
                qs += f"&start_cursor={urllib.parse.quote(cursor)}"
            res = self.request("GET", f"blocks/{clean_id}/children?{qs}")
            for blk in (res.get("results") or []):
                btype = str(blk.get("type") or "").strip()
                if (
                    recursive
                    and max_depth > 0
                    and blk.get("has_children")
                    and btype not in NON_RECURSIVE_BLOCK_TYPES
                ):
                    blk["_children"] = self.get_block_children(
                        blk["id"], recursive=True, max_depth=max_depth - 1, max_pages=max_pages
                    )
                collected.append(blk)
            next_cursor = res.get("next_cursor")
            if not res.get("has_more") or not next_cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return collected

    def read_page_audited(self, page_id: str, *, use_cache: bool = True) -> dict[str, Any]:
        clean_id = format_notion_id(page_id)
        if use_cache and clean_id:
            cached = _get_cached_page_read(self.token, clean_id)
            if cached is not None:
                return cached

        meta = self.request("GET", f"pages/{clean_id}")
        title = extract_page_title(meta)
        _remember_page_title(clean_id, title)
        raw_blocks = self.get_block_children(clean_id, recursive=True, max_depth=3)
        md, media = blocks_to_markdown_with_media(raw_blocks)
        unsupported = detect_unsupported_blocks(raw_blocks)
        child_pages = extract_child_pages(raw_blocks)
        data = {
            "page_id": clean_id,
            "title": title,
            "markdown": md,
            "media": media,
            "child_pages": child_pages,
            "raw_blocks": raw_blocks,
            "unsupported_blocks": unsupported,
            "can_replace_original": len(unsupported) == 0,
        }
        if use_cache and clean_id:
            _set_cached_page_read(self.token, clean_id, data)
        return copy.deepcopy(data)

    def read_page_with_media(self, page_id: str) -> tuple[str, str, list[dict[str, str]]]:
        clean_id = format_notion_id(page_id)
        meta = self.request("GET", f"pages/{clean_id}")
        title = extract_page_title(meta)
        blocks = self.get_block_children(clean_id, recursive=True, max_depth=3)
        md, media = blocks_to_markdown_with_media(blocks)
        return title, md, media

    def read_page_markdown(self, page_id: str) -> tuple[str, str]:
        clean_id = format_notion_id(page_id)
        meta = self.request("GET", f"pages/{clean_id}")
        title = extract_page_title(meta)
        blocks = self.get_block_children(clean_id, recursive=True, max_depth=2)
        return title, blocks_to_markdown(blocks)

    @staticmethod
    def _detach_overflow(batch: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]]]:
        clean: list[dict[str, Any]] = []
        overflow: dict[int, list[dict[str, Any]]] = {}
        for idx, blk in enumerate(batch):
            if not isinstance(blk, dict):
                continue
            cloned = dict(blk)
            extra = cloned.pop("_overflow_children", None)
            if isinstance(extra, list) and extra:
                overflow[len(clean)] = extra
            clean.append(cloned)
        return clean, overflow

    def append_blocks(self, parent_block_id: str, blocks: list[dict[str, Any]]) -> int:
        clean_id = format_notion_id(parent_block_id)
        sent = 0
        for batch in chunk_blocks(blocks, batch_size=NOTION_MAX_BATCH):
            clean_batch, overflow = self._detach_overflow(batch)
            if not clean_batch:
                continue
            resp = self.request("PATCH", f"blocks/{clean_id}/children", {"children": clean_batch})
            sent += len(clean_batch)
            if overflow and isinstance(resp, dict):
                results = resp.get("results") or []
                for idx, extra_children in overflow.items():
                    if idx < len(results) and isinstance(results[idx], dict) and results[idx].get("id"):
                        sent += self.append_blocks(results[idx]["id"], extra_children)
        return sent

    def replace_page_blocks(self, page_id: str, new_blocks: list[dict[str, Any]]) -> dict[str, int]:
        clean_id = format_notion_id(page_id)
        existing = self.get_block_children(clean_id, recursive=False, max_depth=0)
        deleted = 0
        for blk in existing:
            bid = blk.get("id")
            if bid and not blk.get("archived"):
                self.request("DELETE", f"blocks/{bid}")
                deleted += 1
        appended = self.append_blocks(clean_id, new_blocks)
        clear_notion_page_cache(clean_id)
        return {"deleted": deleted, "appended": appended}

    def replace_page_preserving_images(
        self,
        page_id: str,
        blocks_with_anchors: list[dict[str, Any]],
        media_items: list[dict[str, str]],
        *,
        extra_resolved: dict[str, dict[str, Any]] | None = None,
        unsupported_blocks: list[dict[str, str]] | None = None,
        allow_drop_unsupported: bool = False,
        snapshot_callback: Callable[[list[dict[str, Any]]], str | None] | None = None,
    ) -> dict[str, Any]:
        """Fail-closed: barra blocos não suportados, valida/sobe imagens e salva snapshot antes de apagar."""
        clean_id = format_notion_id(page_id)
        existing_top: list[dict[str, Any]] | None = None
        if unsupported_blocks is None:
            existing_top = self.get_block_children(clean_id, recursive=False, max_depth=0)
            unsupported_blocks = detect_unsupported_blocks(existing_top)
        if unsupported_blocks and not allow_drop_unsupported:
            raise UnsupportedNotionBlocksError(unsupported_blocks)

        required_refs = [m["ref"].upper() for m in media_items]
        present = set(find_image_anchors(blocks_with_anchors))
        missing = [r for r in required_refs if r not in present]
        if missing:
            raise ValueError(
                f"Imagens originais ausentes ({', '.join(missing)}). Página mantida intacta no Notion."
            )

        staged: dict[str, dict[str, Any]] = dict(extra_resolved or {})
        for item in media_items:
            ref = item["ref"].upper()
            caption = item.get("caption", "")
            if item.get("kind") == "external":
                staged[ref] = build_image_block(external_url=item["url"], caption=caption)
            else:
                raw_bytes, ctype = self.download_url_bytes(item["url"])
                ext = mimetypes.guess_extension(ctype) or ".png"
                uid = self.upload_image_bytes(f"{ref.lower()}{ext}", raw_bytes, content_type=ctype)
                staged[ref] = build_image_block(file_upload_id=uid, caption=caption)

        final_blocks = resolve_image_anchors(blocks_with_anchors, staged, required_refs=required_refs)
        if existing_top is None:
            existing_top = self.get_block_children(clean_id, recursive=False, max_depth=0)

        snap_ref = ""
        if snapshot_callback is not None:
            snap_ref = str(snapshot_callback(existing_top) or "")

        deleted = 0
        for blk in existing_top:
            bid = blk.get("id")
            if bid and not blk.get("archived"):
                self.request("DELETE", f"blocks/{bid}")
                deleted += 1

        try:
            appended = self.append_blocks(clean_id, final_blocks)
        except Exception as exc:
            snap_note = f" Snapshot prévio salvo em: {snap_ref}." if snap_ref else ""
            raise NotionAPIError(
                500,
                f"Falha ao gravar novos blocos após apagar {deleted} bloco(s) antigo(s).{snap_note} Detalhe: {exc}",
            ) from exc

        clear_notion_page_cache(clean_id)
        return {
            "deleted": deleted,
            "appended": appended,
            "preserved_images": len(media_items),
            "snapshot": snap_ref,
        }

    @staticmethod
    def _sanitize_blocks_for_notion(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Garante que nenhum rich_text ultrapasse 1900 chars e que imagens inválidas/[[IMG_N]] não abortem o POST."""
        max_len = 1900

        def _split_rt_list(rt_list: list[Any]) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for item in rt_list:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "text" and isinstance(item.get("text"), dict):
                    content = str(item["text"].get("content") or "")
                    if len(content) <= max_len:
                        out.append(item)
                    else:
                        for i in range(0, len(content), max_len):
                            seg = copy.deepcopy(item)
                            seg["text"]["content"] = content[i : i + max_len]
                            out.append(seg)
                else:
                    out.append(item)
            return out[:100]

        def _clean_block(blk: dict[str, Any]) -> dict[str, Any] | None:
            if not isinstance(blk, dict):
                return None
            b = copy.deepcopy(blk)
            btype = str(b.get("type") or "").strip()
            if btype == "image":
                img = b.get("image") or {}
                itype = img.get("type")
                url = ""
                if itype == "external":
                    url = str((img.get("external") or {}).get("url") or "").strip()
                elif itype == "file":
                    url = str((img.get("file") or {}).get("url") or "").strip()
                if not url or "[[IMG_" in url or not (url.startswith("http://") or url.startswith("https://")):
                    return None
            payload = b.get(btype)
            if isinstance(payload, dict):
                if isinstance(payload.get("rich_text"), list):
                    payload["rich_text"] = _split_rt_list(payload["rich_text"])
                if isinstance(payload.get("children"), list):
                    cleaned_children = [_clean_block(c) for c in payload["children"]]
                    payload["children"] = [c for c in cleaned_children if c is not None]
                if btype == "table_row" and isinstance(payload.get("cells"), list):
                    payload["cells"] = [_split_rt_list(cell) if isinstance(cell, list) else cell for cell in payload["cells"]]
            if isinstance(b.get("_overflow_children"), list):
                cleaned_ov = [_clean_block(c) for c in b["_overflow_children"]]
                b["_overflow_children"] = [c for c in cleaned_ov if c is not None]
            return b

        cleaned = [_clean_block(blk) for blk in (blocks or [])]
        return [c for c in cleaned if c is not None]

    def create_child_page(
        self,
        parent_page_id: str,
        *,
        title: str,
        blocks: list[dict[str, Any]] | None = None,
        icon_emoji: str = "",
    ) -> dict[str, Any]:
        clean_parent = format_notion_id(parent_page_id)
        all_blocks = self._sanitize_blocks_for_notion(blocks or [])
        batches = chunk_blocks(all_blocks, batch_size=NOTION_MAX_BATCH)
        first_has_overflow = bool(batches and any(isinstance(b, dict) and "_overflow_children" in b for b in batches[0]))
        body: dict[str, Any] = {
            "parent": {"page_id": clean_parent},
            "properties": {
                "title": {"title": [{"type": "text", "text": {"content": str(title or "Sem título")[:200]}}]}
            },
        }
        if icon_emoji:
            body["icon"] = {"type": "emoji", "emoji": icon_emoji[:2]}
        first_written = 0
        if batches and not first_has_overflow:
            clean_first, _ = self._detach_overflow(batches[0])
            body["children"] = clean_first
            first_written = len(clean_first)
        created = self.request("POST", "pages", body)
        page_id = created.get("id", "")
        remaining = all_blocks if first_has_overflow else [b for batch in batches[1:] for b in batch]
        appended = self.append_blocks(page_id, remaining) if remaining else 0
        return {
            "id": page_id,
            "url": created.get("url", ""),
            "title": title,
            "blocks_written": first_written + appended,
        }


_PAGE_TITLE_CACHE: dict[str, str] = {}
_PAGE_TITLE_CACHE_LOCK = threading.Lock()

_PAGE_READ_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_PAGE_READ_CACHE_LOCK = threading.Lock()


def _token_cache_key(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()[:16]


def _get_cached_page_read(token: str, page_id: str, *, ttl_s: float = PAGE_READ_CACHE_TTL_S) -> dict[str, Any] | None:
    clean_id = format_notion_id(page_id)
    if not clean_id:
        return None
    key = (_token_cache_key(token), clean_id)
    now = time.monotonic()
    with _PAGE_READ_CACHE_LOCK:
        entry = _PAGE_READ_CACHE.get(key)
        if not entry:
            return None
        ts, payload = entry
        if (now - ts) >= ttl_s:
            _PAGE_READ_CACHE.pop(key, None)
            return None
        return copy.deepcopy(payload)


def _set_cached_page_read(token: str, page_id: str, payload: dict[str, Any]) -> None:
    clean_id = format_notion_id(page_id)
    if not clean_id:
        return
    key = (_token_cache_key(token), clean_id)
    now = time.monotonic()
    with _PAGE_READ_CACHE_LOCK:
        if len(_PAGE_READ_CACHE) >= 120:
            expired = [k for k, (ts, _) in _PAGE_READ_CACHE.items() if (now - ts) >= PAGE_READ_CACHE_TTL_S]
            for k in expired:
                _PAGE_READ_CACHE.pop(k, None)
            if len(_PAGE_READ_CACHE) >= 120:
                _PAGE_READ_CACHE.clear()
        _PAGE_READ_CACHE[key] = (now, copy.deepcopy(payload))


def clear_notion_page_cache(page_id: str | None = None) -> None:
    with _PAGE_READ_CACHE_LOCK:
        if page_id is None:
            _PAGE_READ_CACHE.clear()
            return
        clean_id = format_notion_id(page_id)
        for k in [k for k in _PAGE_READ_CACHE if k[1] == clean_id]:
            _PAGE_READ_CACHE.pop(k, None)


def _remember_page_title(page_id: str, title: str) -> None:
    norm = format_notion_id(page_id)
    clean_title = str(title or "").strip()
    if not norm or not clean_title or clean_title == "Sem título":
        return
    with _PAGE_TITLE_CACHE_LOCK:
        if len(_PAGE_TITLE_CACHE) > 500:
            _PAGE_TITLE_CACHE.clear()
        _PAGE_TITLE_CACHE[norm] = clean_title


def _lookup_cached_title(page_id: str) -> str:
    norm = format_notion_id(page_id)
    if not norm:
        return ""
    with _PAGE_TITLE_CACHE_LOCK:
        return _PAGE_TITLE_CACHE.get(norm, "")


def extract_page_icon(page_obj: dict[str, Any]) -> str:
    icon = page_obj.get("icon")
    if isinstance(icon, dict):
        itype = str(icon.get("type") or "")
        if itype == "emoji":
            return str(icon.get("emoji") or "").strip()
        if itype == "external":
            return str((icon.get("external") or {}).get("url") or "").strip()
        if itype == "file":
            return str((icon.get("file") or {}).get("url") or "").strip()
    return ""


def extract_parent_info(page_obj: dict[str, Any]) -> tuple[str, str]:
    parent = page_obj.get("parent")
    if isinstance(parent, dict):
        ptype = str(parent.get("type") or "").strip()
        if ptype == "page_id":
            return ptype, str(parent.get("page_id") or "").strip()
        if ptype == "database_id":
            return ptype, str(parent.get("database_id") or "").strip()
        if ptype == "block_id":
            return ptype, str(parent.get("block_id") or "").strip()
        return ptype, ""
    return "", ""


def extract_page_title(page_obj: dict[str, Any]) -> str:
    props = page_obj.get("properties")
    if isinstance(props, dict):
        for prop in props.values():
            if isinstance(prop, dict) and prop.get("type") == "title":
                items = prop.get("title") or []
                txt = "".join(str(x.get("plain_text", "")) for x in items).strip()
                if txt:
                    return txt
    return "Sem título"
