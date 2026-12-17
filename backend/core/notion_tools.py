"""Camada determinística do Notion: molde didático (TOC, colunas, callouts aninhados, âncoras de imagem)."""
from __future__ import annotations

import copy
import logging
import re
from typing import Any

from backend.core.anki_v4_compiler import strip_inline_latex
from backend.core.text_tools import normalize_clinical_unicode

logger = logging.getLogger("estudos.notion_tools")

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


def split_flow_steps(text: str) -> list[str]:
    """Divide passos de fluxograma por → / -> / ↓ somente fora de parênteses/colchetes."""
    s = str(text or "").strip()
    if not s:
        return []
    steps: list[str] = []
    buf: list[str] = []
    depth = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in "([":
            depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch in ")]" and depth > 0:
            depth -= 1
            buf.append(ch)
            i += 1
            continue
        if depth == 0:
            if ch in ("→", "↓"):
                piece = "".join(buf).strip("→←↓ \t\r\n")
                if piece:
                    steps.append(piece)
                buf = []
                i += 1
                continue
            if s.startswith("->", i):
                piece = "".join(buf).strip("→←↓ \t\r\n")
                if piece:
                    steps.append(piece)
                buf = []
                i += 2
                continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip("→←↓ \t\r\n")
    if tail:
        steps.append(tail)
    return steps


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

    # Garante limite de 100 elementos rich_text por bloco sem perder texto
    if len(out) > NOTION_MAX_BATCH:
        full_plain = "".join(i["text"]["content"] for i in out)
        out = [{"type": "text", "text": {"content": c}} for c in split_text_chunks(full_plain, max_len=max_len)[:NOTION_MAX_BATCH]]
    return out


_BLOCK_KEY_SYNONYMS: tuple[tuple[str, str], ...] = (
    ("type", "tipo"),
    ("text", "texto"),
    ("content", "texto"),
    ("items", "itens"),
    ("rows", "linhas"),
    ("headers", "colunas"),
    ("title", "titulo"),
    ("color", "cor"),
    ("icon", "icone"),
    ("children", "filhos"),
    ("steps", "etapas"),
)


def _sanitize_car3_blocks(blocks: Any) -> list[dict[str, Any]]:
    """Normaliza chaves sinônimas, infere 'tipo' ausente e descarta blocos vazios/corrompidos sem quebrar a seção."""
    if not isinstance(blocks, list):
        return []
    out: list[dict[str, Any]] = []
    for raw_blk in blocks:
        if isinstance(raw_blk, str):
            txt = raw_blk.strip()
            if txt:
                out.append({"tipo": "paragrafo", "texto": txt})
            continue
        if not isinstance(raw_blk, dict):
            logger.warning("Bloco CAR 3 descartado (não é dict): %r", raw_blk)
            continue

        blk = dict(raw_blk)
        for src_key, dst_key in _BLOCK_KEY_SYNONYMS:
            if src_key in blk:
                val = blk[src_key]
                if not blk.get(dst_key) and val is not None and val != "" and val != []:
                    blk[dst_key] = val

        # Recursivamente saneia filhos e colunas aninhadas
        if isinstance(blk.get("filhos"), list):
            blk["filhos"] = _sanitize_car3_blocks(blk["filhos"])
        if isinstance(blk.get("colunas"), list) and blk["colunas"] and isinstance(blk["colunas"][0], dict):
            new_cols: list[Any] = []
            for col in blk["colunas"]:
                if isinstance(col, dict) and isinstance(col.get("blocos"), list):
                    c_copy = dict(col)
                    c_copy["blocos"] = _sanitize_car3_blocks(c_copy["blocos"])
                    new_cols.append(c_copy)
                else:
                    new_cols.append(col)
            blk["colunas"] = new_cols

        raw_tipo = str(blk.get("tipo") or "").strip()
        if not raw_tipo:
            cols = blk.get("colunas")
            rows = blk.get("linhas")
            itens = blk.get("itens")
            titulo = str(blk.get("titulo") or "").strip()
            texto = str(blk.get("texto") or "").strip()
            cor = str(blk.get("cor") or "").strip()
            etapas = blk.get("etapas")
            filhos = blk.get("filhos")
            ref = str(blk.get("ref") or "").strip()

            if isinstance(cols, list) and cols and isinstance(cols[0], dict):
                blk["tipo"] = "columns"
            elif rows or cols:
                blk["tipo"] = "tabela"
            elif itens:
                blk["tipo"] = "lista"
            elif titulo and (texto or cor or filhos):
                blk["tipo"] = "callout"
            elif texto:
                blk["tipo"] = "paragrafo"
            elif etapas:
                blk["tipo"] = "fluxograma"
            elif filhos:
                blk["tipo"] = "toggle"
            elif ref:
                blk["tipo"] = "image_anchor"
            elif titulo:
                blk["tipo"] = "h3"
                blk["texto"] = titulo
            else:
                logger.warning("Bloco CAR 3 descartado por estar vazio/corrompido: %r", raw_blk)
                continue

        out.append(blk)
    return out


def validate_notion_doc(payload: Any) -> tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Documento Notion deve ser um objeto JSON."
    raw_blocks = payload.get("blocos")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        return False, "Documento Notion precisa de lista não vazia em 'blocos'."
    blocks = _sanitize_car3_blocks(raw_blocks)
    payload["blocos"] = blocks
    if not blocks:
        return False, "Documento Notion precisa de lista não vazia em 'blocos'."
    for idx, blk in enumerate(blocks, start=1):
        if not isinstance(blk, dict) or not blk.get("tipo"):
            return False, f"Bloco #{idx} precisa de campo 'tipo'."
    return True, ""


def _coerce_items_list(raw: Any, fallback_text: str = "") -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        return [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if fallback_text:
        return [ln.strip() for ln in fallback_text.splitlines() if ln.strip()]
    return []


def _attach_children_with_overflow(
    block_wrapper: dict[str, Any], body: dict[str, Any], children: list[dict[str, Any]]
) -> None:
    if not children:
        return
    body["children"] = children[:NOTION_MAX_BATCH]
    if len(children) > NOTION_MAX_BATCH:
        block_wrapper["_overflow_children"] = children[NOTION_MAX_BATCH:]


def _build_bullet_item(entry: Any, *, ordered: bool = False) -> dict[str, Any] | None:
    btype = "numbered_list_item" if ordered else "bulleted_list_item"
    if isinstance(entry, dict):
        txt = str(entry.get("texto", "") or entry.get("titulo", "")).strip()
        subs = entry.get("subitens") if isinstance(entry.get("subitens"), list) else []
    else:
        txt = str(entry or "").strip()
        subs = []
    if not txt:
        return None
    # Se item único ultrapassar 2000 chars, preserva tudo em rich_text chunked (<= 2000 por item)
    body: dict[str, Any] = {"rich_text": to_rich_text(txt)}
    children = []
    for sub in subs:
        child = _build_bullet_item(sub, ordered=False)
        if child:
            children.append(child)
    blk = {"object": "block", "type": btype, btype: body}
    _attach_children_with_overflow(blk, body, children)
    return blk


def _build_table_block(rows: list[Any], *, has_header: bool = True) -> dict[str, Any] | None:
    clean_rows: list[list[str]] = []
    for r in rows:
        if isinstance(r, list):
            clean_rows.append([str(cell if cell is not None else "") for cell in r])
        elif isinstance(r, tuple):
            clean_rows.append([str(cell if cell is not None else "") for cell in r])
        elif isinstance(r, dict):
            clean_rows.append([str(v if v is not None else "") for v in r.values()])
        elif r is not None and str(r).strip():
            clean_rows.append([str(r).strip()])
    clean_rows = [r for r in clean_rows if any(c.strip() for c in r)]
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
                "table_row": {"cells": [to_rich_text(c) for c in padded[:width]]},
            }
        )
    table_body: dict[str, Any] = {
        "table_width": width,
        "has_column_header": has_header,
        "has_row_header": False,
        "children": table_children[:NOTION_MAX_BATCH],
    }
    blk: dict[str, Any] = {"object": "block", "type": "table", "table": table_body}
    if len(table_children) > NOTION_MAX_BATCH:
        blk["_overflow_children"] = table_children[NOTION_MAX_BATCH:]
    return blk


def _build_column_list(col_specs: Any) -> list[dict[str, Any]]:
    if not isinstance(col_specs, list):
        return []
    columns: list[dict[str, Any]] = []
    for col in col_specs:
        if isinstance(col, str) and col.strip():
            col = {"texto": col.strip()}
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
            col_body: dict[str, Any] = {"children": built[:NOTION_MAX_BATCH]}
            col_blk: dict[str, Any] = {"object": "block", "type": "column", "column": col_body}
            if len(built) > NOTION_MAX_BATCH:
                col_blk["_overflow_children"] = built[NOTION_MAX_BATCH:]
            columns.append(col_blk)
    if len(columns) < 2:
        flat: list[dict[str, Any]] = []
        for c in columns:
            flat.extend(c["column"]["children"])
            if c.get("_overflow_children"):
                flat.extend(c["_overflow_children"])
        return flat
    return [{"object": "block", "type": "column_list", "column_list": {"children": columns[:NOTION_MAX_BATCH]}}]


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


_MD_IMG_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")


def _parse_md_image_marker(raw_alt: str) -> tuple[str, str]:
    alt = raw_alt.strip()
    if re.search(r"\|side:right$", alt, re.IGNORECASE):
        clean = re.sub(r"\|side:right$", "", alt, flags=re.IGNORECASE).strip()
        return clean, "side:right"
    if re.search(r"\|side:left$", alt, re.IGNORECASE):
        clean = re.sub(r"\|side:left$", "", alt, flags=re.IGNORECASE).strip()
        return clean, "side:left"
    return alt, "stacked"


def _is_public_http_url(url: str) -> bool:
    u = url.strip().lower()
    return u.startswith("https://") or u.startswith("http://")


def _make_column_list_pair(
    text_block: dict[str, Any],
    image_block: dict[str, Any],
    layout: str,
) -> dict[str, Any]:
    col_text = {"object": "block", "type": "column", "column": {"children": [text_block]}}
    col_img = {"object": "block", "type": "column", "column": {"children": [image_block]}}
    children = [col_img, col_text] if layout == "side:left" else [col_text, col_img]
    return {"object": "block", "type": "column_list", "column_list": {"children": children}}


def markdown_to_notion_blocks(markdown: str) -> list[dict[str, Any]]:
    """Converte Markdown em blocos da API do Notion, transformando imagens |side:right/left em column_list."""
    if not markdown or not markdown.strip():
        return []

    raw_items: list[dict[str, Any]] = []
    for raw_line in markdown.replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue

        img_match = _MD_IMG_LINE_RE.match(line)
        if img_match:
            clean_caption, layout = _parse_md_image_marker(img_match.group(1))
            url = img_match.group(2).strip()
            raw_items.append({"kind": "image", "url": url, "caption": clean_caption, "layout": layout})
            continue

        if line in ("---", "***"):
            raw_items.append({"kind": "block", "pairable": False, "block": {"object": "block", "type": "divider", "divider": {}}})
        elif line.startswith("### "):
            raw_items.append({"kind": "block", "pairable": False, "block": {"object": "block", "type": "heading_3", "heading_3": {"rich_text": to_rich_text(line[4:])}}})
        elif line.startswith("## "):
            raw_items.append({"kind": "block", "pairable": False, "block": {"object": "block", "type": "heading_2", "heading_2": {"rich_text": to_rich_text(line[3:])}}})
        elif line.startswith("# "):
            raw_items.append({"kind": "block", "pairable": False, "block": {"object": "block", "type": "heading_1", "heading_1": {"rich_text": to_rich_text(line[2:])}}})
        elif line.startswith("> "):
            raw_items.append({"kind": "block", "pairable": True, "block": {"object": "block", "type": "quote", "quote": {"rich_text": to_rich_text(line[2:])}}})
        elif line.startswith("- ") or line.startswith("* "):
            raw_items.append({"kind": "block", "pairable": True, "block": {"object": "block", "type": "bulleted_list_item", "bulleted_list_item": {"rich_text": to_rich_text(line[2:])}}})
        elif re.match(r"^\d+\.\s+", line):
            txt = re.sub(r"^\d+\.\s+", "", line)
            raw_items.append({"kind": "block", "pairable": True, "block": {"object": "block", "type": "numbered_list_item", "numbered_list_item": {"rich_text": to_rich_text(txt)}}})
        else:
            raw_items.append({"kind": "block", "pairable": True, "block": {"object": "block", "type": "paragraph", "paragraph": {"rich_text": to_rich_text(line)}}})

    blocks: list[dict[str, Any]] = []
    i = 0
    while i < len(raw_items):
        item = raw_items[i]
        if item["kind"] == "image":
            url = item["url"]
            layout = item["layout"]
            caption = item["caption"]
            if not _is_public_http_url(url):
                logger.warning("Imagem ignorada na publicação Notion por não ser URL http(s) pública: %s", url[:64])
                i += 1
                continue
            img_blk = build_image_block(external_url=url, caption=caption)
            if layout in ("side:right", "side:left"):
                if blocks and blocks[-1].get("type") in ("paragraph", "bulleted_list_item", "numbered_list_item", "quote"):
                    prev_blk = blocks.pop()
                    blocks.append(_make_column_list_pair(prev_blk, img_blk, layout))
                    i += 1
                    continue
                if i + 1 < len(raw_items) and raw_items[i + 1]["kind"] == "block" and raw_items[i + 1]["pairable"]:
                    next_blk = raw_items[i + 1]["block"]
                    blocks.append(_make_column_list_pair(next_blk, img_blk, layout))
                    i += 2
                    continue
            blocks.append(img_blk)
            i += 1
            continue

        blocks.append(item["block"])
        i += 1

    return blocks


def _append_paragraph_chunks(blocks: list[dict[str, Any]], texto: str, color: str) -> None:
    for chunk in split_text_chunks(texto, max_len=NOTION_MAX_TEXT):
        m = IMAGE_ANCHOR_RE.fullmatch(chunk.strip())
        if m:
            blocks.append({"_image_anchor": m.group(1), "caption": ""})
        else:
            blocks.append(
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {"rich_text": to_rich_text(chunk), "color": color},
                }
            )


def build_notion_blocks(specs: list[Any], *, _in_column: bool = False) -> list[dict[str, Any]]:
    """Converte JSON didático simplificado em payload oficial da API do Notion com fallback seguro."""
    if not isinstance(specs, list):
        return []
    blocks: list[dict[str, Any]] = []
    for spec in specs:
        if isinstance(spec, str) and spec.strip():
            _append_paragraph_chunks(blocks, spec.strip(), "default")
            continue
        if not isinstance(spec, dict):
            continue
        raw_tipo = spec.get("tipo", "paragraph")
        btype = str(raw_tipo if raw_tipo is not None else "paragraph").strip().lower()
        texto = str(spec.get("texto", "") or "").strip()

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
                for col in (cols if isinstance(cols, list) else []):
                    if isinstance(col, dict):
                        blocks.extend(build_notion_blocks(col.get("blocos") or [], _in_column=True))
            else:
                built_cols = _build_column_list(cols)
                if built_cols:
                    blocks.extend(built_cols)
                elif texto:
                    _append_paragraph_chunks(blocks, texto, sanitize_color(spec.get("cor")))
        elif btype in ("h1", "heading_1", "h2", "heading_2", "h3", "heading_3"):
            mapped = {"h1": "heading_1", "h2": "heading_2", "h3": "heading_3"}.get(btype, btype)
            heading_txt = texto or str(spec.get("titulo", "")).strip()
            if heading_txt:
                blocks.append(
                    {
                        "object": "block",
                        "type": mapped,
                        mapped: {"rich_text": to_rich_text(heading_txt[:NOTION_MAX_TEXT]), "color": sanitize_color(spec.get("cor"))},
                    }
                )
        elif btype in ("bullet", "bulleted_list_item", "number", "numbered_list_item", "lista"):
            ordered = btype in ("number", "numbered_list_item")
            itens = _coerce_items_list(spec.get("itens"), texto)
            for it in itens:
                built = _build_bullet_item(it, ordered=ordered)
                if built:
                    blocks.append(built)
        elif btype in ("callout", "revisar"):
            titulo = str(spec.get("titulo", "") or "").strip()
            if btype == "revisar":
                header_text = f"**REVISAR:** {texto}" if texto else "**REVISAR**"
                cor = sanitize_color(spec.get("cor"), "yellow_background")
                icon = str(spec.get("icone", "⚠️") or "⚠️").strip()
                children: list[dict[str, Any]] = []
            else:
                itens_raw = _coerce_items_list(spec.get("itens"))
                filhos_raw = spec.get("filhos") if isinstance(spec.get("filhos"), list) else []
                header_text = f"**{titulo}**" if titulo else (texto or "Destaque Clínico")
                cor = sanitize_color(spec.get("cor"), "gray_background")
                icon = str(spec.get("icone", "") or "").strip()
                children = []
                if titulo and texto:
                    for chunk in split_text_chunks(texto, max_len=NOTION_MAX_TEXT):
                        children.append(
                            {"object": "block", "type": "paragraph", "paragraph": {"rich_text": to_rich_text(chunk)}}
                        )
                for it in itens_raw:
                    b = _build_bullet_item(it)
                    if b:
                        children.append(b)
                if filhos_raw:
                    children.extend(build_notion_blocks(filhos_raw, _in_column=_in_column))
                if not titulo and not texto and not children:
                    header_text = ""
            if header_text:
                body: dict[str, Any] = {"rich_text": to_rich_text(header_text[:NOTION_MAX_TEXT]), "color": cor}
                if icon:
                    body["icon"] = {"type": "emoji", "emoji": icon[:2]}
                blk = {"object": "block", "type": "callout", "callout": body}
                _attach_children_with_overflow(blk, body, children)
                blocks.append(blk)
        elif btype in ("fluxograma", "flow"):
            titulo = str(spec.get("titulo", "") or "Fluxograma").strip()
            raw_etapas = spec.get("etapas") if isinstance(spec.get("etapas"), list) else (
                spec.get("passos") if isinstance(spec.get("passos"), list) else spec.get("itens")
            )
            if isinstance(raw_etapas, list):
                etapas = []
                for e in raw_etapas:
                    if isinstance(e, dict):
                        val = str(e.get("texto") or e.get("titulo") or e.get("label") or "").strip()
                    else:
                        val = str(e or "").strip()
                    val = val.strip("→←↓ ").strip()
                    if val:
                        etapas.append(val)
            elif texto:
                etapas = split_flow_steps(texto)
            else:
                etapas = []
            if etapas:
                chain = " → ".join(f"**{e}**" for e in etapas)
                cor = sanitize_color(spec.get("cor"), "orange_background")
                icon = str(spec.get("icone", "🧭") or "🧭").strip()
                header_line = f"**{titulo}:** {chain}" if len(f"{titulo}: {chain}") <= 1800 else f"**{titulo}**"
                body = {"rich_text": to_rich_text(header_line), "color": cor, "icon": {"type": "emoji", "emoji": icon[:2]}}
                if header_line == f"**{titulo}**":
                    body["children"] = [
                        {"object": "block", "type": "paragraph", "paragraph": {"rich_text": to_rich_text(c)}}
                        for c in split_text_chunks(chain, max_len=NOTION_MAX_TEXT)
                    ]
                blocks.append({"object": "block", "type": "callout", "callout": body})
        elif btype == "quote":
            if texto:
                for chunk in split_text_chunks(texto, max_len=NOTION_MAX_TEXT):
                    blocks.append(
                        {
                            "object": "block",
                            "type": "quote",
                            "quote": {"rich_text": to_rich_text(chunk), "color": sanitize_color(spec.get("cor"))},
                        }
                    )
        elif btype == "toggle":
            filhos_raw = spec.get("filhos") if isinstance(spec.get("filhos"), list) else []
            itens_raw = _coerce_items_list(spec.get("itens"))
            children = build_notion_blocks(filhos_raw, _in_column=_in_column)
            for it in itens_raw:
                b = _build_bullet_item(it)
                if b:
                    children.append(b)
            toggle_txt = texto or str(spec.get("titulo", "")).strip() or ("Detalhes" if children else "")
            if toggle_txt:
                body = {"rich_text": to_rich_text(toggle_txt[:NOTION_MAX_TEXT])}
                blk = {"object": "block", "type": "toggle", "toggle": body}
                _attach_children_with_overflow(blk, body, children)
                blocks.append(blk)
        elif btype in ("table", "tabela"):
            linhas = spec.get("linhas")
            rows: list[Any] = list(linhas) if isinstance(linhas, list) else []
            if isinstance(spec.get("colunas"), list) and spec["colunas"]:
                rows = [spec["colunas"]] + rows
            tbl = _build_table_block(rows, has_header=bool(spec.get("cabecalho", True)))
            if tbl:
                blocks.append(tbl)
            elif texto:
                _append_paragraph_chunks(blocks, texto, sanitize_color(spec.get("cor")))
        else:
            # Fallback seguro para blocos desconhecidos ou malformados
            if texto:
                _append_paragraph_chunks(blocks, texto, sanitize_color(spec.get("cor")))
            elif isinstance(spec.get("itens"), list):
                for it in spec["itens"]:
                    built = _build_bullet_item(it)
                    if built:
                        blocks.append(built)
            elif isinstance(spec.get("filhos"), list):
                blocks.extend(build_notion_blocks(spec["filhos"], _in_column=_in_column))
    return blocks


def chunk_blocks(blocks: list[dict[str, Any]], batch_size: int = NOTION_MAX_BATCH) -> list[list[dict[str, Any]]]:
    size = max(1, min(batch_size, NOTION_MAX_BATCH))
    return [blocks[i : i + size] for i in range(0, len(blocks), size)]


def _plain_from_rich_text(rich: list[dict[str, Any]] | None) -> str:
    if not isinstance(rich, list):
        return ""
    return "".join(str(item.get("plain_text") or item.get("text", {}).get("content", "")) for item in rich)


def _md_table_cell(val: Any) -> str:
    return re.sub(r"\r?\n", "<br>", str(val if val is not None else "")).replace("|", "\\|").strip()


def _format_md_table(rows: list[list[Any]]) -> list[str]:
    clean_rows = [[_md_table_cell(c) for c in (r if isinstance(r, list) else [r])] for r in rows if r]
    if not clean_rows:
        return []
    ncols = max(len(r) for r in clean_rows)
    if ncols <= 0:
        return []
    norm = [r + [""] * (ncols - len(r)) for r in clean_rows]
    out = ["| " + " | ".join(norm[0]) + " |", "| " + " | ".join("---" for _ in range(ncols)) + " |"]
    for row in norm[1:]:
        out.append("| " + " | ".join(row) + " |")
    return out


def doc_to_markdown(doc: dict[str, Any]) -> str:
    """Exporta documento CAR 3 para Markdown válido (tabelas com separador e <br>, callouts com corpo completo)."""
    if not isinstance(doc, dict):
        return ""
    lines: list[str] = []
    titulo = str(doc.get("titulo") or "").strip()
    if titulo:
        lines.append(f"# {titulo}")

    seen_errata: set[str] = set()

    def _norm_errata_key(val: str) -> str:
        s = (
            val.replace("“", '"')
            .replace("”", '"')
            .replace("«", '"')
            .replace("»", '"')
            .replace("‘", "'")
            .replace("’", "'")
            .replace("—", "-")
            .replace("–", "-")
            .lower()
        )
        s = re.sub(r"\s+", " ", s).strip()
        s = re.sub(r'"\s+', '"', s)
        s = re.sub(r'\s+"', '"', s)
        s = re.sub(r"\s+([.,;:!?])", r"\1", s)
        return s.rstrip(".;,: ")

    def _walk(blocos: list[Any]) -> list[str]:
        out: list[str] = []
        for raw_b in blocos or []:
            if not isinstance(raw_b, dict):
                continue
            bt = str(raw_b.get("tipo") or "").strip().lower()
            txt = str(raw_b.get("texto") or "").strip()
            if bt in ("h1", "heading_1") and txt:
                out.append(f"## {txt}")
            elif bt in ("h2", "heading_2") and txt:
                out.append(f"### {txt}")
            elif bt in ("h3", "heading_3") and txt:
                out.append(f"#### {txt}")
            elif bt in ("bullet", "bulleted_list_item", "number", "numbered_list_item", "lista"):
                ordered = bt in ("number", "numbered_list_item")
                itens = raw_b.get("itens") or ([txt] if txt else [])
                for idx_i, it in enumerate(itens, start=1):
                    prefix = f"{idx_i}." if ordered else "-"
                    if isinstance(it, dict):
                        it_txt = str(it.get("texto") or it.get("titulo") or "").strip()
                        if it_txt:
                            out.append(f"{prefix} {it_txt}")
                        for sub in it.get("subitens") or []:
                            sub_txt = str(sub or "").strip()
                            if sub_txt:
                                out.append(f"  - {sub_txt}")
                    else:
                        it_txt = str(it or "").strip()
                        if it_txt:
                            out.append(f"{prefix} {it_txt}")
            elif bt in ("table", "tabela"):
                rows: list[list[Any]] = []
                if isinstance(raw_b.get("colunas"), list) and raw_b["colunas"]:
                    rows.append(list(raw_b["colunas"]))
                if isinstance(raw_b.get("linhas"), list):
                    for r in raw_b["linhas"]:
                        if isinstance(r, list):
                            rows.append(list(r))
                out.extend(_format_md_table(rows))
            elif bt in ("columns", "column_list"):
                for col in raw_b.get("colunas") or []:
                    if not isinstance(col, dict):
                        continue
                    if col.get("titulo"):
                        out.append(f"#### {str(col['titulo']).strip()}")
                    if col.get("texto"):
                        out.append(str(col["texto"]).strip())
                    for it in col.get("itens") or []:
                        it_txt = str(it.get("texto") if isinstance(it, dict) else it).strip()
                        if it_txt:
                            out.append(f"- {it_txt}")
                    if isinstance(col.get("blocos"), list):
                        out.extend(_walk(col["blocos"]))
            elif bt in ("fluxograma", "flow"):
                etapas = raw_b.get("etapas") if isinstance(raw_b.get("etapas"), list) else []
                if etapas:
                    head = f"{str(raw_b['titulo']).strip()}: " if raw_b.get("titulo") else ""
                    out.append(f"- {head}{' → '.join(str(e).strip() for e in etapas if str(e).strip())}")
            elif bt in ("callout", "revisar"):
                b_title = "REVISAR" if bt == "revisar" else str(raw_b.get("titulo") or "").strip()
                is_errata = "correções técnicas" in b_title.lower() or "correcoes tecnicas" in b_title.lower()
                has_body = bool(txt or raw_b.get("itens") or raw_b.get("filhos"))
                if not b_title and not has_body:
                    continue
                if b_title:
                    out.append(f"> **{b_title}**")
                if txt:
                    for ln in txt.splitlines():
                        out.append(f"> {ln}" if ln.strip() else ">")
                for it in raw_b.get("itens") or []:
                    if isinstance(it, dict):
                        it_txt = str(it.get("texto") or it.get("titulo") or "").strip()
                        if it_txt:
                            if is_errata:
                                ek = _norm_errata_key(it_txt)
                                if not ek or ek in seen_errata:
                                    continue
                                seen_errata.add(ek)
                            out.append(f"> - {it_txt}")
                        for sub in it.get("subitens") or []:
                            sub_txt = str(sub or "").strip()
                            if sub_txt:
                                out.append(f">   - {sub_txt}")
                    else:
                        it_txt = str(it or "").strip()
                        if it_txt:
                            if is_errata:
                                ek = _norm_errata_key(it_txt)
                                if not ek or ek in seen_errata:
                                    continue
                                seen_errata.add(ek)
                            out.append(f"> - {it_txt}")
                if isinstance(raw_b.get("filhos"), list) and raw_b["filhos"]:
                    for child_ln in _walk(raw_b["filhos"]):
                        out.append(f"> {child_ln}" if child_ln.strip() else ">")
            elif bt == "toggle" and (txt or raw_b.get("filhos") or raw_b.get("itens")):
                if txt:
                    out.append(f"**{txt}**")
                for it in raw_b.get("itens") or []:
                    it_txt = str(it.get("texto") if isinstance(it, dict) else it).strip()
                    if it_txt:
                        out.append(f"- {it_txt}")
                if isinstance(raw_b.get("filhos"), list):
                    out.extend(_walk(raw_b["filhos"]))
            elif bt == "divider":
                out.append("---")
            elif txt and bt not in ("toc", "table_of_contents", "image_anchor"):
                out.append(txt)
        return out

    lines.extend(_walk(doc.get("blocos") or []))
    return "\n".join(lines).strip()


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

        if btype == "table":
            children = blk.get("_children")
            if isinstance(children, list) and children:
                t_rows: list[list[str]] = []
                for ch in children:
                    if ch.get("type") == "table_row":
                        cdata = ch.get("table_row") or {}
                        t_rows.append([_plain_from_rich_text(c) for c in (cdata.get("cells") or [])])
                lines.extend(_format_md_table(t_rows))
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
        elif btype == "child_page":
            ptitle = str(data.get("title") or "Subpágina").strip()
            lines.append(f"{pad}- 📄 Subpágina: {ptitle}")
        elif btype == "child_database":
            dtitle = str(data.get("title") or "Base de dados").strip()
            lines.append(f"{pad}- 🗃️ Base de dados: {dtitle}")
        elif btype == "table_row":
            cells = [_md_table_cell(_plain_from_rich_text(c)) for c in (data.get("cells") or [])]
            lines.append("| " + " | ".join(cells) + " |")
        elif txt:
            lines.append(f"{pad}{txt}")

        children = blk.get("_children")
        if isinstance(children, list) and children:
            sub, _ = blocks_to_markdown_with_media(children, indent=indent + 1, _media=media)
            if sub:
                if btype == "callout":
                    for sub_ln in sub.splitlines():
                        lines.append(f"{pad}> {sub_ln.lstrip()}" if sub_ln.strip() else f"{pad}>")
                else:
                    lines.append(sub)
    return "\n".join(lines).strip(), media


def blocks_to_markdown(blocks: list[dict[str, Any]], *, indent: int = 0) -> str:
    md, _ = blocks_to_markdown_with_media(blocks, indent=indent)
    return md


def extract_child_pages(blocks: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Extrai referências (id, title) de blocos child_page sem entrar recursivamente neles."""
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    def _walk(items: list[dict[str, Any]]) -> None:
        for blk in items or []:
            if not isinstance(blk, dict):
                continue
            btype = str(blk.get("type") or "").strip()
            if btype == "child_page":
                pid = format_notion_id(str(blk.get("id") or ""))
                data = blk.get("child_page") if isinstance(blk.get("child_page"), dict) else {}
                title = str(data.get("title") or "").strip() or "Subpágina"
                key = pid or title
                if key and key not in seen:
                    seen.add(key)
                    found.append({"id": pid, "title": title})
                continue
            children = blk.get("_children")
            if isinstance(children, list) and children:
                _walk(children)

    _walk(blocks)
    return found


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
    """Conta anotações não-destrutivas (antes:, conferir:, REVISAR:) e itens do callout de correções técnicas."""
    blocks_list: list[Any] = []
    if isinstance(text_or_blocks, dict) and isinstance(text_or_blocks.get("blocos"), list):
        blocks_list = text_or_blocks["blocos"]
    elif isinstance(text_or_blocks, list):
        blocks_list = text_or_blocks

    blob = str(text_or_blocks or "")
    revisar_hits = len(re.findall(r"\bREVISAR\s*:", blob))
    conferir_hits = len(re.findall(r"\(\s*conferir\s*:", blob, flags=re.IGNORECASE))

    if blocks_list:
        inline_correcoes = 0
        callout_correcoes = 0
        for b in blocks_list:
            if not isinstance(b, dict):
                inline_correcoes += len(re.findall(r"\(\s*antes\s*:", str(b or ""), flags=re.IGNORECASE))
                continue
            bt = str(b.get("tipo", "")).lower()
            if bt == "revisar":
                revisar_hits += 1
            title_low = str(b.get("titulo") or "").lower()
            is_errata_callout = bt == "callout" and (
                "correções técnicas" in title_low or "correcoes tecnicas" in title_low
            )
            if is_errata_callout:
                itens = b.get("itens") if isinstance(b.get("itens"), list) else []
                non_empty_itens = [
                    it
                    for it in itens
                    if (str(it.get("texto") or it.get("titulo") or "").strip() if isinstance(it, dict) else str(it or "").strip())
                ]
                if non_empty_itens:
                    callout_correcoes += len(non_empty_itens)
                elif str(b.get("texto") or "").strip():
                    callout_correcoes += len([ln for ln in str(b["texto"]).splitlines() if ln.strip()])
            else:
                inline_correcoes += len(re.findall(r"\(\s*antes\s*:", str(b), flags=re.IGNORECASE))
        total_correcoes = inline_correcoes + callout_correcoes
    else:
        total_correcoes = len(re.findall(r"\(\s*antes\s*:", blob, flags=re.IGNORECASE))

    return {
        "correcoes": total_correcoes,
        "conferir": conferir_hits,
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


_PDF_SUBSCRIPT_MAP = str.maketrans(
    {
        "₀": "0",
        "₁": "1",
        "₂": "2",
        "₃": "3",
        "₄": "4",
        "₅": "5",
        "₆": "6",
        "₇": "7",
        "₈": "8",
        "₉": "9",
        "⁰": "0",
        "¹": "1",
        "²": "2",
        "³": "3",
        "⁴": "4",
        "⁵": "5",
        "⁶": "6",
        "⁷": "7",
        "⁸": "8",
        "⁹": "9",
        "⁺": "+",
        "⁻": "-",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "–": "-",
        "—": "-",
        "\u00a0": " ",
    }
)


def sanitize_pdf_text(text: str, *, allow_unicode: bool = True) -> str:
    """Sanitiza texto para fpdf2: remove emojis fora do BMP e dingbats, normaliza subscritos e preserva acentos PT-BR."""
    s = str(text or "").translate(_PDF_SUBSCRIPT_MAP).replace("…", "...")
    cleaned_chars: list[str] = []
    for ch in s:
        cp = ord(ch)
        # Remove variation selectors, ZWJ/ZWNJ/ZWSP/BOM
        if (0xFE00 <= cp <= 0xFE0F) or cp in (0x200B, 0x200C, 0x200D, 0xFEFF):
            continue
        # Remove emojis/símbolos fora do BMP (🩺, 💊, 🚨, 🧠, 🫀, 📝, 🦋, 🔬, etc.)
        if cp > 0xFFFF:
            continue
        # Remove blocos de símbolos/emojis BMP que DejaVuSans/Helvetica não renderizam (⚠️, ⚡, ✅, ❌, etc.)
        if (0x2600 <= cp <= 0x27BF) or (0x2B00 <= cp <= 0x2BFF):
            continue
        cleaned_chars.append(ch)
    s = "".join(cleaned_chars)

    if not allow_unicode:
        for src, dst in (
            ("→", "->"),
            ("↓", "v"),
            ("↑", "^"),
            ("≥", ">="),
            ("≤", "<="),
            ("±", "+/-"),
            ("β", "beta"),
            ("α", "alpha"),
            ("μ", "u"),
            ("•", "-"),
        ):
            s = s.replace(src, dst)
        s = s.encode("latin-1", "replace").decode("latin-1")

    # Quebra tokens muito longos sem espaço (ex.: URLs) para evitar erro de espaço horizontal
    def _break_long_token(m: re.Match[str]) -> str:
        tok = m.group(0)
        return " ".join(tok[i : i + 48] for i in range(0, len(tok), 48))

    out_lines: list[str] = []
    for ln in s.splitlines():
        ln_clean = re.sub(r"[ \t]{2,}", " ", ln).strip()
        ln_clean = re.sub(r"\S{56,}", _break_long_token, ln_clean)
        out_lines.append(ln_clean)
    return "\n".join(out_lines).strip()


def compute_pdf_safe_box(
    epw: float,
    l_margin: float,
    indent: float = 0.0,
    min_w: float = 40.0,
) -> tuple[float, float]:
    """Retorna (x, w) seguros para multi_cell, garantindo w >= min_w (ou epw) e x dentro da área útil."""
    safe_epw = max(40.0, float(epw or 178.0))
    safe_min = min(float(min_w), safe_epw)
    max_indent = max(0.0, safe_epw - safe_min)
    safe_indent = max(0.0, min(float(indent or 0.0), max_indent))
    x = float(l_margin) + safe_indent
    w = max(safe_min, safe_epw - safe_indent)
    return x, w


def render_notion_markdown_pdf(title: str, markdown: str) -> bytes:
    """Renderiza Markdown de estudo em PDF limpo (A4, fundo branco, suporte UTF-8 PT-BR e zero erro de layout)."""
    import os
    from fpdf import FPDF

    dejavu_reg = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    dejavu_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    has_unicode_font = os.path.exists(dejavu_reg) and os.path.exists(dejavu_bold)
    font_family = "DejaVu" if has_unicode_font else "Helvetica"

    class _StudyPDF(FPDF):
        def footer(self) -> None:
            self.set_y(-12)
            self.set_x(self.l_margin)
            self.set_font(font_family, "", 8)
            self.set_text_color(120, 125, 135)
            self.cell(self.epw, 8, f"Página {self.page_no()} / {{nb}}", align="R")

    pdf = _StudyPDF(orientation="P", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_margins(16, 16, 16)
    if has_unicode_font:
        pdf.add_font("DejaVu", "", dejavu_reg)
        pdf.add_font("DejaVu", "B", dejavu_bold)
    pdf.add_page()

    def _safe(text: str) -> str:
        return sanitize_pdf_text(text, allow_unicode=has_unicode_font)

    def _strip_inline_md(text: str) -> str:
        t = re.sub(r"<br\s*/?>", "\n", str(text or ""), flags=re.IGNORECASE)
        t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
        t = re.sub(r"`([^`]+)`", r"\1", t)
        return t

    def _safe_multi_cell(
        h: float,
        text: str,
        *,
        indent: float = 0.0,
        w_override: float | None = None,
        fill: bool = False,
        border: int = 0,
    ) -> None:
        clean_txt = _safe(text)
        if not clean_txt:
            return
        x, w = compute_pdf_safe_box(pdf.epw, pdf.l_margin, indent=indent, min_w=40.0)
        if w_override is not None and w_override > 0:
            w = max(40.0, min(float(w_override), w))
        pdf.set_x(x)
        pdf.multi_cell(w, h, clean_txt, border=border, fill=fill)

    def _safe_fallback_text(text: str) -> None:
        try:
            pdf.set_font(font_family, "", 9.5)
            pdf.set_text_color(30, 41, 59)
            _safe_multi_cell(5.0, _strip_inline_md(text), indent=0.0)
        except Exception:
            pass

    clean_title = str(title or "Resumo Médico").strip() or "Resumo Médico"
    try:
        pdf.set_font(font_family, "B", 16)
        pdf.set_text_color(15, 23, 42)
        _safe_multi_cell(8.0, clean_title, indent=0.0)
        pdf.set_draw_color(203, 213, 225)
        pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.l_margin + pdf.epw, pdf.get_y() + 1)
        pdf.ln(5)
    except Exception:
        _safe_fallback_text(clean_title)

    lines = (markdown or "").splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        stripped = line.strip()

        if not stripped:
            pdf.ln(2.5)
            i += 1
            continue

        if stripped.startswith("---"):
            y = pdf.get_y() + 2
            pdf.set_draw_color(226, 232, 240)
            pdf.line(pdf.l_margin, y, pdf.l_margin + pdf.epw, y)
            pdf.ln(4)
            i += 1
            continue

        # Headings
        if stripped.startswith("### "):
            try:
                pdf.ln(2)
                pdf.set_font(font_family, "B", 11.5)
                pdf.set_text_color(30, 64, 175)
                _safe_multi_cell(6.0, _strip_inline_md(stripped[4:]), indent=0.0)
                pdf.ln(1)
            except Exception:
                _safe_fallback_text(stripped[4:])
            i += 1
            continue
        if stripped.startswith("## "):
            try:
                pdf.ln(3)
                pdf.set_font(font_family, "B", 13)
                pdf.set_text_color(15, 23, 42)
                _safe_multi_cell(6.5, _strip_inline_md(stripped[3:]), indent=0.0)
                pdf.ln(1)
            except Exception:
                _safe_fallback_text(stripped[3:])
            i += 1
            continue
        if stripped.startswith("# "):
            try:
                pdf.ln(3)
                pdf.set_font(font_family, "B", 14.5)
                pdf.set_text_color(15, 23, 42)
                _safe_multi_cell(7.0, _strip_inline_md(stripped[2:]), indent=0.0)
                pdf.ln(1.5)
            except Exception:
                _safe_fallback_text(stripped[2:])
            i += 1
            continue

        # Callout / Quote
        if stripped == ">" or stripped.startswith("> "):
            quote_lines: list[str] = []
            while i < len(lines) and (lines[i].strip() == ">" or lines[i].strip().startswith("> ")):
                ln_q = lines[i].strip()
                quote_lines.append(_strip_inline_md(ln_q[2:] if ln_q.startswith("> ") else ""))
                i += 1
            quote_text = "\n".join(quote_lines)
            try:
                pdf.set_fill_color(241, 245, 249)
                pdf.set_draw_color(59, 130, 246)
                pdf.set_font(font_family, "", 9.5)
                pdf.set_text_color(30, 41, 59)
                y0 = pdf.get_y()
                _safe_multi_cell(5.2, quote_text, indent=4.0, fill=True)
                y1 = pdf.get_y()
                if y1 >= y0:
                    pdf.rect(pdf.l_margin + 1.0, y0, 1.2, max(4.0, y1 - y0), style="F")
                pdf.set_x(pdf.l_margin)
                pdf.ln(2)
            except Exception:
                _safe_fallback_text(quote_text)
            continue

        # Markdown Table
        if stripped.startswith("|") and "|" in stripped[1:]:
            table_rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                row_str = lines[i].strip().strip("|")
                cells = [_strip_inline_md(c.strip()) for c in row_str.split("|")]
                if not all(re.fullmatch(r":?-+:?", c or "-") for c in cells):
                    table_rows.append(cells)
                i += 1
            if table_rows:
                try:
                    num_cols = max(1, max(len(r) for r in table_rows))
                    min_col_w = 22.0
                    if num_cols * min_col_w > pdf.epw:
                        # Tabela ultra-larga: renderiza como blocos estruturados legíveis
                        headers = table_rows[0]
                        pdf.set_font(font_family, "", 8.5)
                        pdf.set_text_color(30, 41, 59)
                        for r_idx, row in enumerate(table_rows[1:] if len(table_rows) > 1 else table_rows):
                            parts = []
                            for c_idx in range(num_cols):
                                val = _safe(row[c_idx] if c_idx < len(row) else "").replace("\n", " / ")
                                hdr = _safe(headers[c_idx] if c_idx < len(headers) else f"Col {c_idx + 1}")
                                if val:
                                    parts.append(f"{hdr}: {val}" if len(table_rows) > 1 and r_idx >= 0 else val)
                            if parts:
                                _safe_multi_cell(4.6, "• " + " | ".join(parts), indent=2.0)
                        pdf.ln(2)
                    else:
                        col_w = max(min_col_w, pdf.epw / num_cols)
                        tbl_font_size = 8.0 if num_cols >= 5 else 8.5
                        line_h = 4.4
                        for r_idx, row in enumerate(table_rows):
                            is_hdr = r_idx == 0
                            pdf.set_font(font_family, "B" if is_hdr else "", tbl_font_size)
                            cell_texts = [_safe(row[c_idx] if c_idx < len(row) else "") for c_idx in range(num_cols)]
                            max_lines = 1
                            for ct in cell_texts:
                                if not ct:
                                    continue
                                wrapped = pdf.multi_cell(max(12.0, col_w - 2.0), line_h, ct, dry_run=True, output="LINES")
                                max_lines = max(max_lines, len(wrapped) or 1)
                            row_h = max(6.0, max_lines * line_h + 1.6)
                            if pdf.get_y() + row_h > pdf.h - pdf.b_margin:
                                pdf.add_page()
                            y_row = pdf.get_y()
                            if is_hdr:
                                pdf.set_fill_color(226, 232, 240)
                                pdf.set_text_color(15, 23, 42)
                            else:
                                pdf.set_fill_color(248, 250, 252) if r_idx % 2 == 1 else pdf.set_fill_color(255, 255, 255)
                                pdf.set_text_color(30, 41, 59)
                            pdf.set_draw_color(203, 213, 225)
                            for c_idx, ct in enumerate(cell_texts):
                                x_cell = pdf.l_margin + c_idx * col_w
                                pdf.rect(x_cell, y_row, col_w, row_h, style="FD")
                                if ct:
                                    pdf.set_xy(x_cell + 1.0, y_row + 0.8)
                                    pdf.multi_cell(max(10.0, col_w - 2.0), line_h, ct, border=0, fill=False)
                            pdf.set_xy(pdf.l_margin, y_row + row_h)
                        pdf.ln(2)
                except Exception:
                    _safe_fallback_text("\n".join(" | ".join(r) for r in table_rows))
            continue

        # Bullet / Numbered list
        m_num = re.match(r"^(\s*)(\d+\.)\s+(.*)$", line)
        m_bul = re.match(r"^(\s*)[-*]\s+(.*)$", line)
        if m_bul or m_num:
            indent_spaces = len((m_bul or m_num).group(1))
            prefix = "• " if m_bul else f"{m_num.group(2)} "
            body_txt = m_bul.group(2) if m_bul else m_num.group(3)
            try:
                pdf.set_font(font_family, "", 10)
                pdf.set_text_color(30, 41, 59)
                indent_mm = 2.0 + min(18.0, (indent_spaces // 2) * 4.0)
                _safe_multi_cell(5.2, prefix + _strip_inline_md(body_txt), indent=indent_mm)
            except Exception:
                _safe_fallback_text(prefix + body_txt)
            i += 1
            continue

        # Normal paragraph
        try:
            pdf.set_font(font_family, "", 10)
            pdf.set_text_color(30, 41, 59)
            _safe_multi_cell(5.3, _strip_inline_md(stripped), indent=0.0)
        except Exception:
            _safe_fallback_text(stripped)
        i += 1

    out = pdf.output()
    return bytes(out)

