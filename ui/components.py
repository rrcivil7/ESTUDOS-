"""Componentes visuais reutilizáveis: preview Flashcard V4, comparativo e preview Notion."""
from __future__ import annotations

import html
import re
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from core.anki_v4_compiler import extract_img_tags
from core.text_tools import html_to_text

_SCRIPT_TAG_RE = re.compile(r"</?script[^>]*>", re.IGNORECASE)
_BOLD_MD_RE = re.compile(r"\*\*(.+?)\*\*")
_CODE_MD_RE = re.compile(r"`([^`]+)`")

_CALLOUT_STYLES: dict[str, tuple[str, str]] = {
    "red_background": ("rgba(229,57,53,0.10)", "#DC2626"),
    "yellow_background": ("rgba(217,119,6,0.11)", "#D97706"),
    "blue_background": ("rgba(2,132,199,0.10)", "#0284C7"),
    "green_background": ("rgba(22,163,74,0.10)", "#16A34A"),
    "purple_background": ("rgba(124,58,237,0.10)", "#7C3AED"),
    "orange_background": ("rgba(234,88,12,0.10)", "#EA580C"),
    "gray_background": ("rgba(100,116,139,0.10)", "#64748B"),
}


def _neutralize_script(raw_html: str) -> str:
    return _SCRIPT_TAG_RE.sub("", str(raw_html or ""))


def _estimate_height(text_len: int, *, base: int = 210, per_100: int = 34, cap: int = 620) -> int:
    return max(base, min(cap, base + (text_len // 100) * per_100))


def build_v4_preview_html(
    card: dict[str, Any], *, dark: bool = False, show_back: bool = True
) -> str:
    bg = "#14181F" if dark else "#FFFFFF"
    fg = "#ECEFF4" if dark else "#1E293B"
    border = "#2E3748" if dark else "#CBD5E1"
    hr = "rgba(148,163,184,0.28)"
    tag_bg = "rgba(148,163,184,0.16)"

    frente = _neutralize_script(card.get("frente", ""))
    verso = _neutralize_script(card.get("verso", ""))
    tags = [html.escape(str(t)) for t in (card.get("tags") or [])]
    violations = [html.escape(str(v)) for v in (card.get("violations") or [])]

    tags_html = ""
    if tags:
        pills = "".join(
            f'<span style="display:inline-block;font-size:11px;padding:2px 7px;border-radius:999px;background:{tag_bg};margin:2px;">{t}</span>'
            for t in tags[:8]
        )
        tags_html = f'<div style="margin-top:10px;text-align:center;">{pills}</div>'

    warn_html = ""
    if violations:
        warn_html = (
            '<div style="margin-top:8px;padding:6px 8px;border-radius:6px;font-size:11px;'
            'background:rgba(220,38,38,0.14);color:#EF4444;text-align:center;">'
            f'Alertas V4: {", ".join(violations)}</div>'
        )

    back_html = (
        f'<hr style="border:none;border-top:1px dashed {hr};margin:14px 0;"><div>{verso}</div>'
        if show_back
        else '<div style="margin-top:14px;text-align:center;font-size:12px;opacity:0.55;">Verso oculto</div>'
    )

    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<style>*{box-sizing:border-box;}body{margin:0;padding:2px;background:transparent;"
        f"font-family:system-ui,-apple-system,sans-serif;color:{fg};}}"
        f".anki-shell{{background:{bg};border:1px solid {border};border-radius:12px;padding:16px 14px;}}"
        "img{max-width:100%;height:auto;border-radius:6px;}</style></head><body>"
        f'<div class="anki-shell"><div>{frente}</div>{back_html}{tags_html}{warn_html}</div>'
        "</body></html>"
    )


def render_v4_card_preview(
    card: dict[str, Any], *, dark: bool = False, show_back: bool = True, height: int | None = None
) -> None:
    content_len = len(html_to_text(str(card.get("frente", ""))))
    if show_back:
        content_len += len(html_to_text(str(card.get("verso", ""))))
    h = height or _estimate_height(content_len, base=160 if not show_back else 240)
    components.html(build_v4_preview_html(card, dark=dark, show_back=show_back), height=h, scrolling=True)


def build_compare_html(
    original: dict[str, Any], updated: dict[str, Any], *, dark: bool = False
) -> str:
    old_f = html_to_text(str(original.get("frente", "")))
    old_v = html_to_text(str(original.get("verso", "")))
    new_f = html_to_text(str(updated.get("frente", "")))
    new_v = html_to_text(str(updated.get("verso", "")))
    imgs_orig = len(extract_img_tags(str(original.get("frente", ""))) + extract_img_tags(str(original.get("verso", ""))))
    imgs_new = len(extract_img_tags(str(updated.get("frente", ""))) + extract_img_tags(str(updated.get("verso", ""))))

    bg = "#14181F" if dark else "#FFFFFF"
    fg = "#ECEFF4" if dark else "#1E293B"
    border = "#2E3748" if dark else "#CBD5E1"
    muted = "#94A3B8" if dark else "#475569"

    img_note = f" · Imagens: {imgs_orig} → {imgs_new}" if imgs_orig else ""
    summary = f"Frente: {len(old_f)} → {len(new_f)} chars · Verso: {len(old_v)} → {len(new_v)} chars{img_note}"

    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<style>*{box-sizing:border-box;}body{margin:0;padding:2px;background:transparent;"
        f"font-family:system-ui,-apple-system,sans-serif;color:{fg};}}"
        f".meta{{font-size:12px;color:{muted};margin-bottom:8px;}}"
        ".grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;}"
        "@media (max-width:680px){.grid{grid-template-columns:1fr;}}"
        f".col{{background:{bg};border:1px solid {border};border-radius:10px;padding:12px;font-size:13.5px;}}"
        ".lbl{font-size:11px;font-weight:700;letter-spacing:0.8px;text-transform:uppercase;margin-bottom:8px;}"
        "hr{border:none;border-top:1px dashed rgba(148,163,184,0.3);margin:10px 0;}"
        "img{max-width:100%;height:auto;border-radius:6px;}</style></head><body>"
        f'<div class="meta">{html.escape(summary)}</div>'
        '<div class="grid">'
        '<div class="col"><div class="lbl" style="color:#64748B;">Antes</div>'
        f"{_neutralize_script(original.get('frente', ''))}<hr>{_neutralize_script(original.get('verso', ''))}</div>"
        '<div class="col"><div class="lbl" style="color:#0284C7;">Depois (V4)</div>'
        f"{_neutralize_script(updated.get('frente', ''))}<hr>{_neutralize_script(updated.get('verso', ''))}</div>"
        "</div></body></html>"
    )


def render_v4_compare(
    original: dict[str, Any], updated: dict[str, Any], *, dark: bool = False, height: int = 440
) -> None:
    components.html(build_compare_html(original, updated, dark=dark), height=height, scrolling=True)


def extract_toc_entries(doc: dict[str, Any]) -> list[tuple[int, str]]:
    entries: list[tuple[int, str]] = []
    for blk in doc.get("blocos") or []:
        if not isinstance(blk, dict):
            continue
        bt = str(blk.get("tipo", "")).lower()
        txt = str(blk.get("texto", "")).strip()
        if not txt:
            continue
        if bt in ("h1", "heading_1"):
            entries.append((0, txt))
        elif bt in ("h2", "heading_2"):
            entries.append((1, txt))
        elif bt in ("h3", "heading_3"):
            entries.append((2, txt))
    return entries


def _md_inline_safe(text: str) -> str:
    esc = html.escape(str(text or ""))
    esc = _CODE_MD_RE.sub(r"<code>\1</code>", esc)
    esc = _BOLD_MD_RE.sub(r"<strong>\1</strong>", esc)
    return esc.replace("\n", "<br>")


def _format_bullets_md(itens: list[Any], *, ordered: bool = False, indent: int = 0) -> str:
    lines: list[str] = []
    pad = "  " * indent
    for i, item in enumerate(itens, start=1):
        prefix = f"{i}. " if ordered else "- "
        if isinstance(item, dict):
            txt = str(item.get("texto", "")).strip()
            if txt:
                lines.append(f"{pad}{prefix}{txt}")
            subs = item.get("subitens") or []
            if subs:
                lines.append(_format_bullets_md(subs, ordered=False, indent=indent + 1))
        else:
            txt = str(item or "").strip()
            if txt:
                lines.append(f"{pad}{prefix}{txt}")
    return "\n".join(lines)


def _render_notion_block_list(
    blocks: list[dict[str, Any]], doc: dict[str, Any], media_preview: dict[str, bytes]
) -> None:
    for blk in blocks:
        if not isinstance(blk, dict):
            continue
        bt = str(blk.get("tipo", "paragraph")).lower()
        txt = str(blk.get("texto", "")).strip()

        if bt in ("toc", "table_of_contents"):
            toc = extract_toc_entries(doc)
            if toc:
                md_toc = "\n".join(f"{'  ' * lvl}- {label}" for lvl, label in toc)
                with st.expander("Sumário automático", expanded=True):
                    st.markdown(md_toc)
        elif bt in ("h1", "heading_1") and txt:
            st.markdown(f"## {txt}")
        elif bt in ("h2", "heading_2") and txt:
            st.markdown(f"### {txt}")
        elif bt in ("h3", "heading_3") and txt:
            st.markdown(f"#### {txt}")
        elif bt == "divider":
            st.divider()
        elif bt in ("bullet", "bulleted_list_item", "number", "numbered_list_item"):
            itens = blk.get("itens") if isinstance(blk.get("itens"), list) else ([txt] if txt else [])
            if itens:
                st.markdown(_format_bullets_md(itens, ordered=bt in ("number", "numbered_list_item")))
        elif bt == "table":
            rows = list(blk.get("linhas") or [])
            cols = blk.get("colunas")
            if isinstance(cols, list) and cols:
                rows = [cols] + rows
            if rows:
                width = max(len(r) for r in rows if isinstance(r, list))
                header = [str(c).replace("|", "/") for c in (rows[0] + [""] * width)[:width]]
                sep = ["---"] * width
                body = [
                    "| " + " | ".join(str(c).replace("|", "/").replace("\n", " ") for c in (r + [""] * width)[:width]) + " |"
                    for r in rows[1:]
                    if isinstance(r, list)
                ]
                st.markdown("\n".join(["| " + " | ".join(header) + " |", "| " + " | ".join(sep) + " |"] + body))
        elif bt in ("columns", "column_list"):
            cols_spec = [c for c in (blk.get("colunas") or []) if isinstance(c, dict)]
            if cols_spec:
                ui_cols = st.columns(len(cols_spec))
                for ui_c, c_spec in zip(ui_cols, cols_spec):
                    with ui_c:
                        with st.container(border=True):
                            if c_spec.get("titulo"):
                                st.markdown(f"**{c_spec['titulo']}**")
                            if c_spec.get("texto"):
                                st.markdown(str(c_spec["texto"]))
                            if c_spec.get("itens"):
                                st.markdown(_format_bullets_md(c_spec["itens"]))
                            if c_spec.get("blocos"):
                                _render_notion_block_list(c_spec["blocos"], doc, media_preview)
        elif bt in ("callout", "revisar"):
            cor = str(blk.get("cor", "yellow_background" if bt == "revisar" else "gray_background"))
            bg, border_c = _CALLOUT_STYLES.get(cor, _CALLOUT_STYLES["gray_background"])
            icon = html.escape(str(blk.get("icone", "⚠️" if bt == "revisar" else "")))
            titulo = "REVISAR" if bt == "revisar" else str(blk.get("titulo", "")).strip()
            parts = []
            if titulo:
                parts.append(f'<div style="font-weight:700;margin-bottom:4px;">{icon} {_md_inline_safe(titulo)}</div>')
            if txt:
                prefix = f"{icon} " if icon and not titulo else ""
                parts.append(f"<div>{prefix}{_md_inline_safe(txt)}</div>")
            itens = blk.get("itens") or []
            if itens:
                lis = []
                for it in itens:
                    if isinstance(it, dict):
                        sub_lis = "".join(f"<li>{_md_inline_safe(s)}</li>" for s in (it.get("subitens") or []))
                        lis.append(f"<li>{_md_inline_safe(it.get('texto', ''))}" + (f"<ul>{sub_lis}</ul>" if sub_lis else "") + "</li>")
                    else:
                        lis.append(f"<li>{_md_inline_safe(it)}</li>")
                parts.append(f'<ul style="margin:6px 0 0 18px;padding:0;">{"".join(lis)}</ul>')
            st.markdown(
                f'<div style="background:{bg};border-left:4px solid {border_c};border-radius:8px;'
                f'padding:10px 14px;margin:8px 0;">{"".join(parts)}</div>',
                unsafe_allow_html=True,
            )
        elif bt == "toggle" and txt:
            with st.expander(txt, expanded=False):
                _render_notion_block_list(blk.get("filhos") or [], doc, media_preview)
        elif bt == "quote" and txt:
            st.markdown(f"> {txt}")
        elif bt == "image_anchor":
            ref = str(blk.get("ref", "")).upper()
            if ref in media_preview:
                st.image(media_preview[ref], caption=blk.get("caption") or ref, use_container_width=True)
            else:
                st.info(f"Imagem preservada na posição: [{ref}]")
        elif txt:
            st.markdown(txt)


def render_notion_doc_preview(
    doc: dict[str, Any], *, media_preview: dict[str, bytes] | None = None
) -> None:
    if not isinstance(doc, dict) or not doc.get("blocos"):
        st.caption("Nenhum bloco no rascunho ainda.")
        return
    if doc.get("titulo"):
        st.subheader(str(doc["titulo"]))
    _render_notion_block_list(doc["blocos"], doc, media_preview or {})
