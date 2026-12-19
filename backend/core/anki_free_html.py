"""
Motor HTML livre (Caminho A) para Flashcards V4.
Deixa a IA escolher o melhor layout didático sem moldes rígidos nem cortes pós-IA,
mantendo consistência visual via classes convertidas para CSS inline (AnkiDroid-safe)
e sanitização leve de segurança.
"""
from __future__ import annotations

import json
import re
from typing import Any

from backend.core.study_guardrails import html_to_text

FREE_HTML_SYSTEM = (
    "Você é um tutor médico de residência criando ou refinando um flashcard de alto rendimento.\n"
    "Liberdade total de estrutura: escolha o formato mais didático para o pedido do aluno "
    "(tabela comparativa, tópicos verticais dentro de células, fluxograma em texto, lista de critérios por grau, etc.).\n"
    "NUNCA corte conteúdo clínico relevante, nunca resuma graus quando pedidos e nunca adicione spoiler na frente.\n\n"
    "Use HTML limpo com estas classes opcionais (o sistema converte em CSS compatível com AnkiDroid):\n"
    '- Frente: <div class="v4-case">...</div> para caso clínico/dados (pode usar <br> e <b>); '
    '<div class="v4-q">...</div> para a pergunta.\n'
    '- Verso: <div class="v4-ans">...</div> para a resposta principal; '
    '<table class="v4-table"><thead><tr><th>...</th></tr></thead><tbody><tr><td>...</td></tr></tbody></table> '
    'para comparações/graus (dentro de <td> você pode usar <br> e ▸ para tópicos verticais); '
    '<ul class="v4-list"><li>...</li></ul> para listas curtas; '
    '<div class="v4-trap">...</div> para pegadinha/exceção de prova.\n\n'
    'Responda EXCLUSIVAMENTE com JSON válido no formato:\n'
    '{"frente": "<html...>", "verso": "<html...>", "rodape": "Especialidade › Tema", "tags": ["Especialidade::Tema"]}'
)

_CLASS_STYLES: dict[str, str] = {
    "v4-case": (
        "text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; "
        "border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:14.5px; line-height:1.45;"
    ),
    "v4-q": "text-align:center; font-size:16px; font-weight:700; line-height:1.4;",
    "v4-ans": (
        "text-align:left; background:rgba(30,136,229,0.14); border-left:4px solid #1e88e5; "
        "border-radius:8px; padding:10px 12px; margin-bottom:10px; font-size:14.5px; line-height:1.45;"
    ),
    "v4-table": (
        "width:100%; border-collapse:collapse; font-size:13px; margin:8px 0 10px 0; "
        "text-align:left; line-height:1.4;"
    ),
    "v4-trap": (
        "text-align:left; background:rgba(229,57,53,0.09); border-left:4px solid #e53935; "
        "border-radius:8px; padding:9px 11px; margin-top:8px; font-size:13px; line-height:1.45;"
    ),
    "v4-list": "text-align:left; margin:4px 0 8px 0; padding-left:18px; font-size:13.5px; line-height:1.5;",
}

_SCRIPT_RE = re.compile(r"<(script|iframe|object|embed|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_SELF_CLOSE_DANGER_RE = re.compile(r"<(script|iframe|object|embed|link|meta)\b[^>]*?/?>", re.IGNORECASE)
_EVENT_ATTR_RE = re.compile(r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_JS_HREF_RE = re.compile(r"""(href|src)\s*=\s*(["'])\s*javascript:[^"']*\2""", re.IGNORECASE)
_CLASS_ATTR_RE = re.compile(r"""<([a-z0-9]+)\b([^>]*?)\bclass\s*=\s*(["'])([^"']+)\3([^>]*)>""", re.IGNORECASE)
_STYLE_ATTR_RE = re.compile(r"""\bstyle\s*=\s*(["'])([^"']*)\1""", re.IGNORECASE)
_CELL_RE = re.compile(r"<(th|td)\b([^>]*)>", re.IGNORECASE)


def _inline_v4_classes(html: str) -> str:
    def _replace_class(m: re.Match[str]) -> str:
        tag, before, _q, classes_raw, after = m.groups()
        extra_styles = [
            _CLASS_STYLES[c] for c in classes_raw.split() if c in _CLASS_STYLES
        ]
        if not extra_styles:
            return m.group(0)
        attrs = f"{before} {after}".strip()
        style_str = " ".join(extra_styles)
        sm = _STYLE_ATTR_RE.search(attrs)
        if sm:
            merged = f"{sm.group(2).rstrip('; ')}; {style_str}"
            attrs = _STYLE_ATTR_RE.sub(f'style="{merged}"', attrs, count=1)
        else:
            attrs = f'{attrs} style="{style_str}"'.strip()
        return f"<{tag} {attrs}>"

    out = _CLASS_ATTR_RE.sub(_replace_class, html)

    def _style_cell(m: re.Match[str]) -> str:
        tag, attrs = m.group(1).lower(), m.group(2)
        if "border:" in attrs.lower():
            return m.group(0)
        base = "padding:6px 8px; border:1px solid rgba(128,128,128,0.3); vertical-align:top;"
        if tag == "th":
            base += " background:rgba(30,136,229,0.18); font-weight:700; text-align:center;"
        sm = _STYLE_ATTR_RE.search(attrs)
        if sm:
            merged = f"{sm.group(2).rstrip('; ')}; {base}"
            attrs = _STYLE_ATTR_RE.sub(f'style="{merged}"', attrs, count=1)
        else:
            attrs = f'{attrs} style="{base}"'.strip()
        return f"<{tag} {attrs}>"

    return _CELL_RE.sub(_style_cell, out)


def sanitize_free_html(html: str, *, preserved_imgs: list[str] | None = None) -> str:
    out = str(html or "").strip()
    if not out:
        return ""
    out = _SCRIPT_RE.sub("", out)
    out = _SELF_CLOSE_DANGER_RE.sub("", out)
    out = _EVENT_ATTR_RE.sub("", out)
    out = _JS_HREF_RE.sub(r'\1=""', out)
    out = _inline_v4_classes(out)
    out = re.sub(r"[\r\n]+", " ", out).strip()
    if preserved_imgs and "<img" not in out.lower():
        imgs_html = "".join(t.replace("|", "") for t in preserved_imgs)
        out += f'<div style="margin-top:8px; text-align:center;">{imgs_html}</div>'
    return out


def build_free_html_card(
    payload: dict[str, Any],
    *,
    origem: str = "HTML Livre",
    note_id: Any = None,
    fallback_tags: list[str] | None = None,
    preserved_front_imgs: list[str] | None = None,
    preserved_back_imgs: list[str] | None = None,
) -> dict[str, Any]:
    frente = sanitize_free_html(str(payload.get("frente") or ""), preserved_imgs=preserved_front_imgs)
    verso = sanitize_free_html(str(payload.get("verso") or ""), preserved_imgs=preserved_back_imgs)
    rodape = str(payload.get("rodape") or "").strip()
    if rodape and rodape not in verso:
        verso += (
            f'<div style="text-align:center; font-size:11.5px; opacity:0.72; margin-top:8px;">'
            f"{rodape}</div>"
        )
    raw_tags = payload.get("tags") or fallback_tags or []
    tags = [str(t).strip() for t in raw_tags if str(t).strip()][:5] if isinstance(raw_tags, list) else []
    card: dict[str, Any] = {
        "frente": frente,
        "verso": verso,
        "rodape": rodape,
        "tags": tags,
        "origem": origem,
        "modo_render": "html_livre",
        "frente_plain": html_to_text(frente),
        "verso_plain": html_to_text(verso),
        "avisos": [],
    }
    if note_id:
        card["note_id"] = note_id
    return card


def parse_free_html_json(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and (data.get("frente") or data.get("verso")):
            return data
    except Exception:
        pass
    m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if m:
        data = json.loads(m.group(0))
        if isinstance(data, dict) and (data.get("frente") or data.get("verso")):
            return data
    raise ValueError("Resposta HTML livre não retornou JSON válido com frente/verso.")
