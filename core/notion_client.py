"""Cliente HTTP determinístico para API do Notion com rate limiting, retry e paginação."""
from __future__ import annotations

import json
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from core.config import get_notion_config
from core.notion_tools import NOTION_MAX_BATCH, blocks_to_markdown, chunk_blocks, format_notion_id

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"


class NotionAPIError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"Notion API ({status}): {message}")
        self.status = status


class NotionClient:
    """Wrapper com espaçamento mínimo entre requisições e retry automático em 429/5xx."""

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

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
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
                    err_json = json.loads(err_text)
                    msg = str(err_json.get("message", err_text))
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

    def test_connection(self) -> tuple[bool, str]:
        try:
            me = self.request("GET", "users/me")
            name = me.get("name") or me.get("id") or "Integração ativa"
            return True, f"Conectado ({name})"
        except NotionAPIError as exc:
            return False, str(exc)

    def search_pages(self, query: str = "", *, page_size: int = 50) -> list[dict[str, Any]]:
        body: dict[str, Any] = {
            "filter": {"value": "page", "property": "object"},
            "page_size": max(1, min(int(page_size), 100)),
        }
        if query.strip():
            body["query"] = query.strip()
        res = self.request("POST", "search", body)
        pages: list[dict[str, Any]] = []
        for item in res.get("results") or []:
            pages.append(
                {
                    "id": item.get("id", ""),
                    "title": extract_page_title(item),
                    "url": item.get("url", ""),
                    "last_edited_time": item.get("last_edited_time", ""),
                }
            )
        return pages

    def get_block_children(
        self, block_id: str, *, recursive: bool = True, max_depth: int = 2
    ) -> list[dict[str, Any]]:
        clean_id = format_notion_id(block_id)
        collected: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            qs = f"page_size={NOTION_MAX_BATCH}"
            if cursor:
                qs += f"&start_cursor={urllib.parse.quote(cursor)}"
            res = self.request("GET", f"blocks/{clean_id}/children?{qs}")
            results = res.get("results") or []
            for blk in results:
                if recursive and max_depth > 0 and blk.get("has_children"):
                    blk["_children"] = self.get_block_children(
                        blk["id"], recursive=True, max_depth=max_depth - 1
                    )
                collected.append(blk)
            if not res.get("has_more"):
                break
            cursor = res.get("next_cursor")
            if not cursor:
                break
        return collected

    def read_page_markdown(self, page_id: str) -> tuple[str, str]:
        clean_id = format_notion_id(page_id)
        meta = self.request("GET", f"pages/{clean_id}")
        title = extract_page_title(meta)
        blocks = self.get_block_children(clean_id, recursive=True, max_depth=2)
        return title, blocks_to_markdown(blocks)

    def append_blocks(self, parent_block_id: str, blocks: list[dict[str, Any]]) -> int:
        clean_id = format_notion_id(parent_block_id)
        sent = 0
        for batch in chunk_blocks(blocks, batch_size=NOTION_MAX_BATCH):
            self.request("PATCH", f"blocks/{clean_id}/children", {"children": batch})
            sent += len(batch)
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
        return {"deleted": deleted, "appended": appended}

    def create_child_page(
        self,
        parent_page_id: str,
        *,
        title: str,
        blocks: list[dict[str, Any]] | None = None,
        icon_emoji: str = "",
    ) -> dict[str, Any]:
        clean_parent = format_notion_id(parent_page_id)
        batches = chunk_blocks(blocks or [], batch_size=NOTION_MAX_BATCH)
        first_batch = batches[0] if batches else []

        body: dict[str, Any] = {
            "parent": {"page_id": clean_parent},
            "properties": {
                "title": {
                    "title": [{"type": "text", "text": {"content": str(title or "Sem título")[:200]}}]
                }
            },
        }
        if icon_emoji:
            body["icon"] = {"type": "emoji", "emoji": icon_emoji[:2]}
        if first_batch:
            body["children"] = first_batch

        created = self.request("POST", "pages", body)
        page_id = created.get("id", "")
        for extra_batch in batches[1:]:
            self.append_blocks(page_id, extra_batch)
        return {"id": page_id, "url": created.get("url", ""), "title": title}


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
