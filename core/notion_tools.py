"""Camada determinística do Notion: validação, rich_text <=2000 chars, blocos válidos e batches de 100."""
from __future__ import annotations

import re
from typing import Any

from core.text_tools import normalize_clinical_unicode

NOTION_MAX_TEXT = 2000
NOTION_MAX_BATCH = 100

VALID_COLORS: set[str] = {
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

_INLINE_TOKEN_RE = re.compile(r"(\*\*.+?\*\*|`[^`]+`|(?<!\*)\*(?!\*).+?(?<!\*)\*(?!\*))")
_UUID_HEX_RE = re.compile(r"[0-9a-fA-F]{32}")


def format_notion_id(raw_id: str) -> str:
    """Extrai e formata um UUID de página/database do Notion (aceita URL ou ID puro)."""
    cleaned = str(raw_id or "").replace("-", "")
    matches = _UUID_HEX_RE.findall(cleaned)
    if not matches:
        return str(raw_id or "").strip()
    h = matches[-1].lower()
    return f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def sanitize_color(color: str | None, default: str = "default") -> str:
    c = str(color or "").strip().lower()
    return c if c in VALID_COLORS else default


def split_text_chunks(text: str, max_len: int = NOTION_MAX_TEXT) -> list[str]:
    if not text:
        return []
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_len:
        cut = remaining.rfind("\n", 0, max_len)
        if cut < max_len // 2:
            cut = remaining.rfind(" ", 0, max_len)
        if cut <= 0:
            cut = max_len
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip(" ")
    if remaining:
        chunks.append(remaining)
    return chunks


def to_rich_text(text: str, *, max_len: int = NOTION_MAX_TEXT) -> list[dict[str, Any]]:
    """Converte texto com **negrito**, *itálico* e `código` em array rich_text respeitando 2000 chars."""
    norm = normalize_clinical_unicode(str(text or ""))
    if not norm:
        return []

    out: list[dict[str, Any]] = []
    for token in _INLINE_TOKEN_RE.split(norm):
        if not token:
            continue
        annotations: dict[str, Any] = {}
        content = token
        if token.startswith("**") and token.endswith("**") and len(token) > 4:
            content = token[2:-2]
            annotations["bold"] = True
        elif token.startswith("`") and token.endswith("`") and len(token) > 2:
            content = token[1:-1]
            annotations["code"] = True
        elif token.startswith("*") and token.endswith("*") and len(token) > 2:
            content = token[1:-1]
            annotations["italic"] = True

        for piece in split_text_chunks(content, max_len=max_len):
            item: dict[str, Any] = {"type": "text", "text": {"content": piece}}
            if annotations:
                item["annotations"] = dict(annotations)
            out.append(item)
    return out


def validate_notion_doc(payload: Any) -> tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Documento Notion deve ser um objeto JSON."
    blocks = payload.get("blocos")
    if not isinstance(blocks, list) or not blocks:
        return False, "Documento Notion precisa de lista não vazia em 'blocos'."
    for idx, blk in enumerate(blocks, start=1):
        if not isinstance(blk, dict) or not blk.get("tipo"):
            return False, f"Bloco #{idx} precisa de campo 'tipo'."
    return True, ""


def _build_table_block(rows: list[list[str]], *, has_header: bool = True) -> dict[str, Any] | None:
    clean_rows = [[str(cell) for cell in r] for r in rows if isinstance(r, list)]
    if not clean_rows:
        return None
    width = max(len(r) for r in clean_rows)
    if width <= 0:
        return None
    table_children = []
    for r in clean_rows:
        padded = r + [""] * (width - len(r))
        table_children.append(
            {
                "object": "block",
                "type": "table_row",
                "table_row": {"cells": [to_rich_text(c) for c in padded]},
            }
        )
    return {
        "object": "block",
        "type": "table",
        "table": {
            "table_width": width,
            "has_column_header": has_header,
            "has_row_header": False,
            "children": table_children,
        },
    }


def build_notion_blocks(specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Converte blocos simplificados (tipo/texto/itens/linhas/filhos) em payload oficial da API Notion."""
    blocks: list[dict[str, Any]] = []
    for spec in specs:
        if not isinstance(spec, dict):
            continue
        btype = str(spec.get("tipo", "paragraph")).strip().lower()
        texto = str(spec.get("texto", "")).strip()

        if btype == "divider":
            blocks.append({"object": "block", "type": "divider", "divider": {}})
        elif btype in ("h1", "heading_1", "h2", "heading_2", "h3", "heading_3"):
            mapped = {"h1": "heading_1", "h2": "heading_2", "h3": "heading_3"}.get(btype, btype)
            if texto:
                blocks.append(
                    {
                        "object": "block",
                        "type": mapped,
                        mapped: {"rich_text": to_rich_text(texto), "color": sanitize_color(spec.get("cor"))},
                    }
                )
        elif btype in ("bullet", "bulleted_list_item"):
            itens = spec.get("itens") if isinstance(spec.get("itens"), list) else ([texto] if texto else [])
            for it in itens:
                it_txt = str(it).strip()
                if it_txt:
                    blocks.append(
                        {
                            "object": "block",
                            "type": "bulleted_list_item",
                            "bulleted_list_item": {"rich_text": to_rich_text(it_txt)},
                        }
                    )
        elif btype in ("number", "numbered_list_item"):
            itens = spec.get("itens") if isinstance(spec.get("itens"), list) else ([texto] if texto else [])
            for it in itens:
                it_txt = str(it).strip()
                if it_txt:
                    blocks.append(
                        {
                            "object": "block",
                            "type": "numbered_list_item",
                            "numbered_list_item": {"rich_text": to_rich_text(it_txt)},
                        }
                    )
        elif btype == "callout":
            if texto:
                body: dict[str, Any] = {
                    "rich_text": to_rich_text(texto),
                    "color": sanitize_color(spec.get("cor"), "gray_background"),
                }
                icon = str(spec.get("icone", "")).strip()
                if icon:
                    body["icon"] = {"type": "emoji", "emoji": icon[:2]}
                blocks.append({"object": "block", "type": "callout", "callout": body})
        elif btype == "quote":
            if texto:
                blocks.append(
                    {
                        "object": "block",
                        "type": "quote",
                        "quote": {"rich_text": to_rich_text(texto), "color": sanitize_color(spec.get("cor"))},
                    }
                )
        elif btype == "toggle":
            if texto:
                children = build_notion_blocks(spec.get("filhos") or [])
                body = {"rich_text": to_rich_text(texto)}
                if children:
                    body["children"] = children[:NOTION_MAX_BATCH]
                blocks.append({"object": "block", "type": "toggle", "toggle": body})
        elif btype == "table":
            tbl = _build_table_block(spec.get("linhas") or [], has_header=bool(spec.get("cabecalho", True)))
            if tbl:
                blocks.append(tbl)
        else:
            if texto:
                blocks.append(
                    {
                        "object": "block",
                        "type": "paragraph",
                        "paragraph": {"rich_text": to_rich_text(texto), "color": sanitize_color(spec.get("cor"))},
                    }
                )
    return blocks


def chunk_blocks(blocks: list[dict[str, Any]], batch_size: int = NOTION_MAX_BATCH) -> list[list[dict[str, Any]]]:
    size = max(1, min(batch_size, NOTION_MAX_BATCH))
    return [blocks[i : i + size] for i in range(0, len(blocks), size)]


def _plain_from_rich_text(rich: list[dict[str, Any]] | None) -> str:
    if not isinstance(rich, list):
        return ""
    return "".join(str(item.get("plain_text") or item.get("text", {}).get("content", "")) for item in rich)


def blocks_to_markdown(blocks: list[dict[str, Any]], *, indent: int = 0) -> str:
    """Converte blocos retornados pela API do Notion em Markdown compacto para leitura/IA."""
    lines: list[str] = []
    pad = "  " * indent
    for blk in blocks:
        btype = blk.get("type", "")
        data = blk.get(btype, {}) if isinstance(blk.get(btype), dict) else {}
        txt = _plain_from_rich_text(data.get("rich_text")).strip()
        if btype == "heading_1" and txt:
            lines.append(f"# {txt}")
        elif btype == "heading_2" and txt:
            lines.append(f"## {txt}")
        elif btype == "heading_3" and txt:
            lines.append(f"### {txt}")
        elif btype == "bulleted_list_item" and txt:
            lines.append(f"{pad}- {txt}")
        elif btype == "numbered_list_item" and txt:
            lines.append(f"{pad}1. {txt}")
        elif btype == "to_do" and txt:
            mark = "x" if data.get("checked") else " "
            lines.append(f"{pad}- [{mark}] {txt}")
        elif btype in ("callout", "quote") and txt:
            lines.append(f"{pad}> {txt}")
        elif btype == "divider":
            lines.append("---")
        elif btype == "table_row":
            cells = [_plain_from_rich_text(c).strip() for c in (data.get("cells") or [])]
            lines.append("| " + " | ".join(cells) + " |")
        elif txt:
            lines.append(f"{pad}{txt}")

        children = blk.get("_children")
        if isinstance(children, list) and children:
            sub = blocks_to_markdown(children, indent=indent + 1)
            if sub:
                lines.append(sub)
    return "\n".join(lines).strip()
