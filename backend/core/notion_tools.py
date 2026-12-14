"""Camada determinística do Notion: molde didático (TOC, colunas, callouts aninhados, âncoras de imagem)."""
from __future__ import annotations

import copy
import re
from typing import Any

from backend.core.anki_v4_compiler import strip_inline_latex
from backend.core.text_tools import normalize_clinical_unicode

NOTION_MAX_TEXT = 2000
NOTION_MAX_BATCH = 100
IMAGE_ANCHOR_RE = re.compile(r"\[\[(IMG_\d+)\]\]")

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
    """Converte **negrito**, *itálico*, `código` e LaTeX simples para rich_text <= 2000 chars."""
    cleaned = strip_inline_latex(str(text or ""))
    norm = normalize_clinical_unicode(cleaned)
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


def _build_bullet_item(entry: Any, *, ordered: bool = False) -> dict[str, Any] | None:
    btype = "numbered_list_item" if ordered else "bulleted_list_item"
    if isinstance(entry, dict):
        txt = str(entry.get("texto", "")).strip()
        subs = entry.get("subitens") or []
    else:
        txt = str(entry or "").strip()
        subs = []
    if not txt:
        return None
    body: dict[str, Any] = {"rich_text": to_rich_text(txt)}
    children = []
    for sub in subs:
        child = _build_bullet_item(sub, ordered=False)
        if child:
            children.append(child)
    if children:
        body["children"] = children[:NOTION_MAX_BATCH]
    return {"object": "block", "type": btype, btype: body}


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


def _build_column_list(col_specs: list[Any]) -> list[dict[str, Any]]:
    columns: list[dict[str, Any]] = []
    for col in col_specs:
        if not isinstance(col, dict):
            continue
        inner_specs: list[dict[str, Any]] = []
        titulo = str(col.get("titulo", "")).strip()
        cor = col.get("cor")
        if titulo:
            inner_specs.append({"tipo": "h3", "texto": titulo, "cor": cor})
        if isinstance(col.get("texto"), str) and col["texto"].strip():
            inner_specs.append({"tipo": "paragraph", "texto": col["texto"]})
        if isinstance(col.get("itens"), list):
            inner_specs.append({"tipo": "bullet", "itens": col["itens"]})
        if isinstance(col.get("blocos"), list):
            inner_specs.extend(col["blocos"])
        built = build_notion_blocks(inner_specs, _in_column=True)
        if built:
            columns.append({"object": "block", "type": "column", "column": {"children": built[:NOTION_MAX_BATCH]}})
    if len(columns) < 2:
        flat: list[dict[str, Any]] = []
        for c in columns:
            flat.extend(c["column"]["children"])
        return flat
    return [{"object": "block", "type": "column_list", "column_list": {"children": columns}}]


def build_image_block(
    *,
    external_url: str = "",
    file_upload_id: str = "",
    caption: str = "",
) -> dict[str, Any]:
    if file_upload_id:
        img_body: dict[str, Any] = {"type": "file_upload", "file_upload": {"id": file_upload_id}}
    elif external_url:
        img_body = {"type": "external", "external": {"url": external_url}}
    else:
        raise ValueError("Imagem precisa de file_upload_id ou external_url.")
    if caption.strip():
        img_body["caption"] = to_rich_text(caption.strip())
    return {"object": "block", "type": "image", "image": img_body}


def build_notion_blocks(specs: list[dict[str, Any]], *, _in_column: bool = False) -> list[dict[str, Any]]:
    """Converte JSON didático simplificado em payload oficial da API do Notion."""
    blocks: list[dict[str, Any]] = []
    for spec in specs:
        if not isinstance(spec, dict):
            continue
        btype = str(spec.get("tipo", "paragraph")).strip().lower()
        texto = str(spec.get("texto", "")).strip()

        if btype in ("toc", "table_of_contents"):
            blocks.append(
                {
                    "object": "block",
                    "type": "table_of_contents",
                    "table_of_contents": {"color": sanitize_color(spec.get("cor"), "gray")},
                }
            )
        elif btype == "divider":
            blocks.append({"object": "block", "type": "divider", "divider": {}})
        elif btype == "image_anchor":
            ref = str(spec.get("ref", "")).strip().upper()
            if ref:
                blocks.append({"_image_anchor": ref, "caption": str(spec.get("caption", "")).strip()})
        elif btype == "image":
            if spec.get("file_upload_id") or spec.get("url"):
                blocks.append(
                    build_image_block(
                        external_url=str(spec.get("url", "")).strip(),
                        file_upload_id=str(spec.get("file_upload_id", "")).strip(),
                        caption=str(spec.get("caption", "")).strip(),
                    )
                )
        elif btype in ("columns", "column_list"):
            cols = spec.get("colunas") or []
            if _in_column:
                for col in cols:
                    if isinstance(col, dict):
                        blocks.extend(build_notion_blocks(col.get("blocos") or [], _in_column=True))
            else:
                blocks.extend(_build_column_list(cols))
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
        elif btype in ("bullet", "bulleted_list_item", "number", "numbered_list_item"):
            ordered = btype in ("number", "numbered_list_item")
            itens = spec.get("itens") if isinstance(spec.get("itens"), list) else ([texto] if texto else [])
            for it in itens:
                built = _build_bullet_item(it, ordered=ordered)
                if built:
                    blocks.append(built)
        elif btype in ("callout", "revisar"):
            titulo = str(spec.get("titulo", "")).strip()
            if btype == "revisar":
                header_text = f"**REVISAR:** {texto}" if texto else "**REVISAR**"
                cor = sanitize_color(spec.get("cor"), "yellow_background")
                icon = str(spec.get("icone", "⚠️")).strip()
                children: list[dict[str, Any]] = []
            else:
                header_text = f"**{titulo}**" if titulo else texto
                cor = sanitize_color(spec.get("cor"), "gray_background")
                icon = str(spec.get("icone", "")).strip()
                children = []
                if titulo and texto:
                    children.append(
                        {"object": "block", "type": "paragraph", "paragraph": {"rich_text": to_rich_text(texto)}}
                    )
                for it in (spec.get("itens") or []):
                    b = _build_bullet_item(it)
                    if b:
                        children.append(b)
                if spec.get("filhos"):
                    children.extend(build_notion_blocks(spec["filhos"], _in_column=_in_column))
            if header_text:
                body: dict[str, Any] = {"rich_text": to_rich_text(header_text), "color": cor}
                if icon:
                    body["icon"] = {"type": "emoji", "emoji": icon[:2]}
                if children:
                    body["children"] = children[:NOTION_MAX_BATCH]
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
                children = build_notion_blocks(spec.get("filhos") or [], _in_column=_in_column)
                body = {"rich_text": to_rich_text(texto)}
                if children:
                    body["children"] = children[:NOTION_MAX_BATCH]
                blocks.append({"object": "block", "type": "toggle", "toggle": body})
        elif btype == "table":
            rows = spec.get("linhas") or []
            if spec.get("colunas") and isinstance(spec["colunas"], list):
                rows = [spec["colunas"]] + list(rows)
            tbl = _build_table_block(rows, has_header=bool(spec.get("cabecalho", True)))
            if tbl:
                blocks.append(tbl)
        else:
            if texto:
                m = IMAGE_ANCHOR_RE.fullmatch(texto)
                if m:
                    blocks.append({"_image_anchor": m.group(1), "caption": ""})
                else:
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


def blocks_to_markdown_with_media(
    blocks: list[dict[str, Any]], *, indent: int = 0, _media: list[dict[str, str]] | None = None
) -> tuple[str, list[dict[str, str]]]:
    """Converte blocos Notion em Markdown compacto preservando imagens como âncoras [[IMG_k]]."""
    media = _media if _media is not None else []
    lines: list[str] = []
    pad = "  " * indent
    for blk in blocks:
        btype = blk.get("type", "")
        data = blk.get(btype, {}) if isinstance(blk.get(btype), dict) else {}
        if btype == "image":
            kind = data.get("type", "")
            url = (data.get(kind) or {}).get("url", "") if kind in ("file", "external") else ""
            if url:
                ref = f"IMG_{len(media) + 1}"
                caption = _plain_from_rich_text(data.get("caption")).strip()
                media.append({"ref": ref, "kind": kind, "url": url, "caption": caption})
                lines.append(f"[[{ref}]]" + (f" ({caption})" if caption else ""))
            continue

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
            sub, _ = blocks_to_markdown_with_media(children, indent=indent + 1, _media=media)
            if sub:
                lines.append(sub)
    return "\n".join(lines).strip(), media


def blocks_to_markdown(blocks: list[dict[str, Any]], *, indent: int = 0) -> str:
    md, _ = blocks_to_markdown_with_media(blocks, indent=indent)
    return md


def find_image_anchors(blocks: list[dict[str, Any]]) -> list[str]:
    found: list[str] = []
    for blk in blocks:
        if not isinstance(blk, dict):
            continue
        if "_image_anchor" in blk:
            found.append(str(blk["_image_anchor"]).upper())
            continue
        btype = blk.get("type", "")
        body = blk.get(btype)
        if isinstance(body, dict) and isinstance(body.get("children"), list):
            found.extend(find_image_anchors(body["children"]))
    return found


def resolve_image_anchors(
    blocks: list[dict[str, Any]],
    resolved_by_ref: dict[str, dict[str, Any]],
    *,
    required_refs: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Substitui âncoras _image_anchor por blocos de imagem reais; trava se faltar alguma imagem."""
    if required_refs:
        present = set(find_image_anchors(blocks))
        missing = [r for r in required_refs if r.upper() not in present]
        if missing:
            raise ValueError(
                f"Imagens originais ausentes no documento ({', '.join(missing)}). "
                "Nenhuma alteração foi aplicada no Notion."
            )

    def _replace_list(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for blk in items:
            if "_image_anchor" in blk:
                ref = str(blk["_image_anchor"]).upper()
                if ref not in resolved_by_ref:
                    raise ValueError(f"Referência de imagem desconhecida ou não preparada: {ref}")
                out.append(copy.deepcopy(resolved_by_ref[ref]))
                continue
            cloned = copy.deepcopy(blk)
            btype = cloned.get("type", "")
            body = cloned.get(btype)
            if isinstance(body, dict) and isinstance(body.get("children"), list):
                body["children"] = _replace_list(body["children"])
            out.append(cloned)
        return out

    return _replace_list(blocks)


def count_audit_markers(text_or_blocks: Any) -> dict[str, int]:
    """Conta anotações não-destrutivas (antes:, conferir:, REVISAR:) geradas na auditoria."""
    blob = str(text_or_blocks or "")
    revisar_hits = len(re.findall(r"\bREVISAR\s*:", blob))
    if isinstance(text_or_blocks, list):
        revisar_hits += sum(
            1 for b in text_or_blocks if isinstance(b, dict) and str(b.get("tipo", "")).lower() == "revisar"
        )
    return {
        "correcoes": len(re.findall(r"\(\s*antes\s*:", blob, flags=re.IGNORECASE)),
        "conferir": len(re.findall(r"\(\s*conferir\s*:", blob, flags=re.IGNORECASE)),
        "revisar": revisar_hits,
    }


EDITABLE_NOTION_BLOCK_TYPES: set[str] = {
    "paragraph",
    "heading_1",
    "heading_2",
    "heading_3",
    "bulleted_list_item",
    "numbered_list_item",
    "to_do",
    "toggle",
    "quote",
    "callout",
    "divider",
    "table",
    "table_row",
    "column_list",
    "column",
    "table_of_contents",
    "image",
}


def detect_unsupported_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Lista blocos (incluindo filhos) que seriam perdidos ao reescrever a página."""
    found: list[dict[str, str]] = []
    for blk in blocks or []:
        if not isinstance(blk, dict):
            continue
        btype = str(blk.get("type", "")).strip()
        bid = str(blk.get("id", ""))
        if btype == "image":
            data = blk.get("image") if isinstance(blk.get("image"), dict) else {}
            kind = str(data.get("type", ""))
            url = (data.get(kind) or {}).get("url", "") if kind in ("file", "external") else ""
            if not url:
                found.append({"id": bid, "type": "image_sem_url"})
        elif btype and btype not in EDITABLE_NOTION_BLOCK_TYPES:
            found.append({"id": bid, "type": btype})
        children = blk.get("_children")
        if isinstance(children, list) and children:
            found.extend(detect_unsupported_blocks(children))
    return found


def summarize_unsupported_blocks(items: list[dict[str, str]]) -> str:
    counts: dict[str, int] = {}
    for it in items or []:
        t = str(it.get("type", "desconhecido"))
        counts[t] = counts.get(t, 0) + 1
    return ", ".join(f"{t} ({n})" for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
