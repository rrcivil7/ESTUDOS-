"""Compilador determinístico Flashcard V4 (JSON estruturado -> HTML inline Anki/AnkiDroid)."""
from __future__ import annotations

import copy
import html
import re
from typing import Any

from backend.core.anki_tools import sanitize_tags

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_ANY_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_STYLE_ATTR_RE = re.compile(r'style="[^"]*"')
_ENTITY_SEMI_RE = re.compile(r"&[a-zA-Z#0-9]+;")
_DISPLAY_LATEX_RE = re.compile(r"\$\$([^$\n]{1,320}?)\$\$")
_PAREN_LATEX_RE = re.compile(r"\\\((.+?)\\\)|\\\[(.+?)\\\]", re.DOTALL)
_INLINE_LATEX_RE = re.compile(
    r"(?<![A-Za-zÀ-ÖØ-öø-ÿ])\$(?!\s)(?!\d+(?:[.,]\d+)?(?:\s|$|[),.;:!?]))([^$\n]{1,300})(?<!\s)\$"
)
_UNCLOSED_LATEX_RE = re.compile(r"(?<![A-Za-zÀ-ÖØ-öø-ÿ])\$(?=[^\n$]{1,120}\\[A-Za-z]+)")
_CITATION_RE = re.compile(r"\[\d+(?:\s*[,;-]\s*\d+)*\]")
_BOLD_MD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_MD_RE = re.compile(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)")
_LEADING_BULLET_RE = re.compile(r"^\s*(?:▸|•|‣|-|\*|->|→)+\s*")

_PROTECT_MAP: list[tuple[str, str]] = [
    ("<b>", "\ue001"),
    ("</b>", "\ue002"),
    ("<i>", "\ue003"),
    ("</i>", "\ue004"),
    ("<br>", "\ue005"),
]

_SUPERSCRIPT_MAP = str.maketrans("0123456789+-m", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ᵐ")
_SUBSCRIPT_MAP = str.maketrans("0123456789+-", "₀₁₂₃₄₅₆₇₈₉₊₋")
_SUP_RE = re.compile(r"\^\{([^{}]+)\}|\^([0-9+\-m])")
_SUB_RE = re.compile(r"_\{([^{}]+)\}|_([0-9+\-])")
_FRAC_RE = re.compile(r"\\d?frac\{([^{}]+)\}\{([^{}]+)\}")
_TEXT_WRAP_RE = re.compile(r"\\(?:text|mathrm|mathbf|textbf|textit|operatorname|mathit)\{([^{}]*)\}")

_LATEX_TOKENS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\\left\s*([(\[{|])"), r"\1"),
    (re.compile(r"\\right\s*([)\]}|])"), r"\1"),
    (re.compile(r"\\rightarrow|\\to\b|\\Rightarrow"), " → "),
    (re.compile(r"\\leftarrow|\\Leftarrow"), " ← "),
    (re.compile(r"\\leftrightarrow|\\Leftrightarrow"), " ↔ "),
    (re.compile(r"\\uparrow"), "↑"),
    (re.compile(r"\\downarrow"), "↓"),
    (re.compile(r"\\updownarrow"), "↕"),
    (re.compile(r"\\geq|\\ge\b"), " ≥ "),
    (re.compile(r"\\leq|\\le\b"), " ≤ "),
    (re.compile(r"\\neq|\\ne\b"), " ≠ "),
    (re.compile(r"\\approx\b"), " ≈ "),
    (re.compile(r"\\sim\b"), "~"),
    (re.compile(r"\\pm\b"), " ± "),
    (re.compile(r"\\times\b"), " × "),
    (re.compile(r"\\cdot\b"), "·"),
    (re.compile(r"\\infty\b"), "∞"),
    (re.compile(r"\\degree\b|\^\{\\circ\}|\^\\circ"), "°"),
    (re.compile(r"\\alpha\b"), "α"),
    (re.compile(r"\\beta\b"), "β"),
    (re.compile(r"\\gamma\b"), "γ"),
    (re.compile(r"\\delta\b"), "δ"),
    (re.compile(r"\\Delta\b"), "Δ"),
    (re.compile(r"\\mu\b"), "μ"),
    (re.compile(r"\\kappa\b"), "κ"),
    (re.compile(r"\\lambda\b"), "λ"),
    (re.compile(r"\\sigma\b"), "σ"),
    (re.compile(r"\^\{\\prime\\prime\}"), '"'),
    (re.compile(r"\^\{\\prime\}"), "'"),
    (re.compile(r"\\%"), "%"),
    (re.compile(r"\\[,;:]|\\q?quad\b"), " "),
    (re.compile(r"~(?!\d)"), " "),
]

_BADGE_COLORS: dict[str, tuple[str, str]] = {
    "CONDUTA": ("#43a047", "rgba(67,160,71,0.15)"),
    "DIAGNOSTICO": ("#1e88e5", "rgba(30,136,229,0.15)"),
    "DIAGNÓSTICO": ("#1e88e5", "rgba(30,136,229,0.15)"),
    "ESCORE": ("#00897b", "rgba(0,137,123,0.15)"),
    "PEGADINHA": ("#e53935", "rgba(229,57,53,0.15)"),
    "FISIOPATOLOGIA": ("#fb8c00", "rgba(251,140,0,0.15)"),
}


def _convert_latex_inner(inner: str) -> str:
    for _ in range(3):
        updated = _FRAC_RE.sub(r"\1/\2", inner)
        updated = _TEXT_WRAP_RE.sub(r"\1", updated)
        if updated == inner:
            break
        inner = updated
    for pat, rep in _LATEX_TOKENS:
        inner = pat.sub(rep, inner)

    def _sup_repl(m: re.Match[str]) -> str:
        val = m.group(1) if m.group(1) is not None else m.group(2)
        if val and all(ch in "0123456789+-m" for ch in val):
            return val.translate(_SUPERSCRIPT_MAP)
        return val or ""

    def _sub_repl(m: re.Match[str]) -> str:
        val = m.group(1) if m.group(1) is not None else m.group(2)
        if val and all(ch in "0123456789+-" for ch in val):
            return val.translate(_SUBSCRIPT_MAP)
        return val or ""

    inner = _SUP_RE.sub(_sup_repl, inner)
    inner = _SUB_RE.sub(_sub_repl, inner)
    inner = inner.replace("{", "").replace("}", "")
    inner = re.sub(r"\s*([<>])\s*", r" \1 ", inner)
    inner = re.sub(r"(?<=\w)\s*\+\s*(?=\w)", " + ", inner)
    return re.sub(r"\s{2,}", " ", inner).strip()


def strip_inline_latex(text: str) -> str:
    """Converte trechos $...$, $$...$$ e \\(...\\) em Unicode limpo sem alterar R$/US$ nem quebrar parênteses."""
    if not text:
        return ""
    out = text
    if "\\(" in out or "\\[" in out:
        out = _PAREN_LATEX_RE.sub(lambda m: _convert_latex_inner(m.group(1) or m.group(2) or ""), out)
    if "$" not in out:
        return out
    out = _DISPLAY_LATEX_RE.sub(lambda m: _convert_latex_inner(m.group(1)), out)
    out = _INLINE_LATEX_RE.sub(lambda m: _convert_latex_inner(m.group(1)), out)
    if "$" in out and _UNCLOSED_LATEX_RE.search(out):
        out = _UNCLOSED_LATEX_RE.sub("", out)
        for pat, rep in _LATEX_TOKENS:
            if pat.pattern.startswith(r"\\"):
                out = pat.sub(rep, out)
    return out



def extract_img_tags(raw_html: str) -> list[str]:
    if not raw_html:
        return []
    return [re.sub(r"[\r\n]+", " ", tag).strip() for tag in _IMG_TAG_RE.findall(raw_html)]


def clean_v4_text(raw: Any, *, allow_arrow: bool = False) -> str:
    """Limpa texto para cumprir 100% das regras de exportação do Flashcard V4."""
    s = str(raw or "")
    if not s.strip():
        return ""

    s = html.unescape(s).replace("\u00a0", " ")
    s = _SCRIPT_STYLE_RE.sub(" ", s)
    s = strip_inline_latex(s)
    s = re.sub(r"<\s*strong\b[^>]*>", "<b>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*/\s*strong\s*>", "</b>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*em\b[^>]*>", "<i>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*/\s*em\s*>", "</i>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*b\b[^>]*>", "<b>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*/\s*b\s*>", "</b>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*i\b[^>]*>", "<i>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*/\s*i\s*>", "</i>", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*br\s*/?\s*>", "<br>", s, flags=re.IGNORECASE)
    s = _BOLD_MD_RE.sub(r"<b>\1</b>", s)
    s = _ITALIC_MD_RE.sub(r"<i>\1</i>", s)

    for tag, token in _PROTECT_MAP:
        s = s.replace(tag, token)

    s = _ANY_TAG_RE.sub("", s)
    s = _CITATION_RE.sub("", s)

    s = re.sub(r"(?<!-)<->(?!-)", "↔", s)
    if allow_arrow:
        s = re.sub(r"(?<!-)->(?!>)", "→", s)
        s = re.sub(r"(?<!<)<-(?!-)", "←", s)
    else:
        s = re.sub(r"(?<!-)->(?!>)", "—", s)
        s = re.sub(r"(?<!<)<-(?!-)", "—", s)

    s = re.sub(r"\s*(?<![<>=!])>=(?!=)\s*", " ≥ ", s)
    s = re.sub(r"\s*(?<![<>=!])<=(?!=)\s*", " ≤ ", s)
    s = re.sub(r"\s*(?<![<>=!])!=(?!=)\s*", " ≠ ", s)
    s = re.sub(r"\+/-", "±", s)

    s = re.sub(r"(?<!\s)<", " <", s)
    s = re.sub(r"<(?!\s)", "< ", s)
    s = re.sub(r"(?<!\s)>", " >", s)
    s = re.sub(r">(?!\s)", "> ", s)

    s = s.replace("|", "/")
    s = re.sub(r"\s*;\s*", ", ", s)
    s = s.replace("**", "").replace("*", "").replace("#", "")
    s = re.sub(r"(?<!\w)_+|_+(?!\w)", "", s)
    s = re.sub(r"[\r\n]+", " ", s)
    s = re.sub(r"[ \t]{2,}", " ", s).strip()

    for tag, token in _PROTECT_MAP:
        s = s.replace(token, tag)
    return s


def _normalize_items(raw_items: Any) -> list[str]:
    if isinstance(raw_items, str):
        raw_list = [raw_items]
    elif isinstance(raw_items, list):
        raw_list = [str(x) for x in raw_items]
    else:
        return []
    out: list[str] = []
    for entry in raw_list:
        for piece in re.split(r"\s*•\s*|\r?\n+", entry):
            stripped = _LEADING_BULLET_RE.sub("", piece).strip()
            cleaned = clean_v4_text(stripped)
            if cleaned:
                out.append(cleaned)
    return out


def _render_front(front: Any) -> str:
    """Renderiza frente V4 sem inventar texto quando o campo está ausente ou vazio."""
    if isinstance(front, str):
        txt = clean_v4_text(front)
        return f'<div style="text-align:center; font-size:17px;">{txt}</div>' if txt else ""
    if not isinstance(front, dict):
        return ""

    kind = str(front.get("tipo", "direta")).strip().lower()
    caso_ctx = clean_v4_text(front.get("caso", front.get("contexto", front.get("vinheta", ""))))
    destaque = clean_v4_text(front.get("destaque", ""))

    def _apply_destaque(txt: str) -> str:
        if destaque and destaque in txt:
            hl = f'<span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">{destaque}</span>'
            return txt.replace(destaque, hl, 1)
        return txt

    if kind == "badge":
        perg = clean_v4_text(front.get("pergunta", front.get("texto", "")))
        if not perg and not caso_ctx:
            return ""
        badge = clean_v4_text(front.get("badge", "CONCEITO")).upper() or "CONCEITO"
        fg, bg = _BADGE_COLORS.get(badge, ("#1e88e5", "rgba(30,136,229,0.15)"))
        perg_hl = _apply_destaque(perg) if perg else ""
        caso_block = ""
        if caso_ctx and caso_ctx not in perg:
            caso_block = (
                f'<div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid {fg}; '
                f'border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;">{_apply_destaque(caso_ctx)}</div>'
            )
        perg_block = f'<div style="font-size:17px;">{perg_hl}</div>' if perg_hl else ""
        return (
            '<div style="text-align:center;">'
            f'<span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:{fg}; background:{bg}; padding:2px 9px; border-radius:12px; margin-bottom:8px;">{badge}</span>'
            f"{caso_block}{perg_block}"
            "</div>"
        )
    raw_dados = front.get("dados") or front.get("exames") or front.get("sinais")
    dados_items = _normalize_items(raw_dados) if raw_dados else []
    if kind in ("vinheta", "caso_clinico", "caso clínico", "caso-clinico", "caso", "vinheta_clinica") or (
        kind != "comparativa" and (caso_ctx or dados_items)
    ):
        perg = clean_v4_text(front.get("pergunta", front.get("texto", "")))
        if not caso_ctx and not dados_items and not perg:
            return ""
        if not caso_ctx and not dados_items:
            return f'<div style="text-align:center; font-size:17px;">{_apply_destaque(perg)}</div>'

        def _fmt_dado(item: str) -> str:
            txt = _apply_destaque(item)
            if ":" in txt and "<b>" not in txt.lower():
                k, v = txt.split(":", 1)
                if k.strip():
                    return f"▸ <b>{k.strip()}:</b> {v.strip()}"
            return f"▸ {txt}"

        dados_html = ""
        if dados_items:
            mt = "margin-top:6px; " if caso_ctx else ""
            linhas = "<br>".join(_fmt_dado(it) for it in dados_items)
            dados_html = f'<div style="{mt}line-height:1.45; font-size:14.5px;">{linhas}</div>'

        caso_line = f"<b>Caso:</b> {_apply_destaque(caso_ctx)}" if caso_ctx else ""
        mb = "margin-bottom:8px; " if perg else ""
        box_html = (
            f'<div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; '
            f'border-radius:6px; padding:8px 10px; {mb}font-size:15px;">{caso_line}{dados_html}</div>'
        )
        if not perg:
            return box_html
        return f'{box_html}<div style="text-align:center; font-size:16px;"><b>{_apply_destaque(perg)}</b></div>'
    if kind == "comparativa":
        a = clean_v4_text(front.get("item_a", ""))
        b = clean_v4_text(front.get("item_b", ""))
        if not a or not b:
            return ""
        perg = clean_v4_text(front.get("pergunta", "Como diferenciar na prova?"))
        return (
            '<div style="text-align:center; font-size:17px;">'
            f'<span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">{a}</span> '
            '<span style="font-size:13px; opacity:0.7;">vs</span> '
            f'<span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">{b}</span>'
            f'<div style="margin-top:8px; font-size:15px;">{perg}</div>'
            "</div>"
        )
    texto = clean_v4_text(front.get("pergunta", front.get("texto", "")))
    return f'<div style="text-align:center; font-size:17px;">{_apply_destaque(texto)}</div>' if texto else ""


def _render_subcard(sub: dict[str, Any], fg: str, bg: str, pill_bg: str, default_title: str) -> str:
    title = clean_v4_text(sub.get("titulo", default_title))
    items = _normalize_items(sub.get("itens"))
    body = "<br>".join(f"▸ {it}" for it in items)
    rodape = clean_v4_text(sub.get("rodape", ""))
    pill = (
        f'<div style="background:{pill_bg}; border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center; margin-top:7px;">{rodape}</div>'
        if rodape
        else ""
    )
    return (
        f'<td style="width:50%; vertical-align:top; background:{bg}; border-top:3px solid {fg}; border-radius:6px; padding:7px; text-align:left;">'
        f'<div style="color:{fg}; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(128,128,128,0.25);">{title}</div>'
        f'<div style="line-height:1.5;">{body}</div>'
        f"{pill}</td>"
    )


_MULTI_NUMBER_RE = re.compile(r"(?:^|\s)\d+[.)]\s+")
_HAS_MARKER_RE = re.compile(r"^\s*(?:<[^>]+>\s*)*(?:▸|•|\d+[.)])")
_UL_BLOCK_RE = re.compile(r"<ul\b([^>]*)>(.*?)</ul>", re.IGNORECASE | re.DOTALL)
_LI_ITEM_RE = re.compile(r"<li\b[^>]*>(.*?)</li>", re.IGNORECASE | re.DOTALL)
_DIV_TOKEN_RE = re.compile(r"<div\b[^>]*>|</div>", re.IGNORECASE)


def _extract_first_top_div(html: str) -> tuple[str, str, str, int] | None:
    """Retorna (open_tag, inner_body, close_tag, end_idx) do 1º bloco <div> balanceado."""
    m_open = re.match(r"^\s*(<div\b[^>]*>)", html, flags=re.IGNORECASE)
    if not m_open:
        return None
    open_tag = m_open.group(1)
    body_start = m_open.end()
    depth = 1
    for tok in _DIV_TOKEN_RE.finditer(html, body_start):
        if tok.group(0).lower().startswith("</"):
            depth -= 1
            if depth == 0:
                return open_tag, html[body_start : tok.start()], tok.group(0), tok.end()
        else:
            depth += 1
    return None


def _split_multi_answer_title(raw_title: Any) -> tuple[str, list[str]]:
    """Se titulo bruto contiver >=2 respostas em linhas/marcadores/numeração, extrai para lista."""
    raw = str(raw_title or "").strip()
    if not raw:
        return "", []
    if re.search(r"<br\s*/?>|\r?\n|[•▸]", raw, flags=re.IGNORECASE):
        parts = [
            _LEADING_BULLET_RE.sub("", p).strip()
            for p in re.split(r"<br\s*/?>|\r?\n+|\s*[•▸]\s*", raw, flags=re.IGNORECASE)
            if p and p.strip()
        ]
        if len(parts) >= 2:
            if parts[0].endswith(":") and len(parts) >= 3:
                return clean_v4_text(parts[0].rstrip(":")), [clean_v4_text(p) for p in parts[1:] if clean_v4_text(p)]
            return "", [clean_v4_text(p) for p in parts if clean_v4_text(p)]
    if len(_MULTI_NUMBER_RE.findall(raw)) >= 2:
        parts = [p.strip() for p in re.split(r"(?:^|\s)\d+[.)]\s+", raw) if p and p.strip()]
        if len(parts) >= 2:
            return "", [clean_v4_text(p) for p in parts if clean_v4_text(p)]
    return clean_v4_text(raw), []


from backend.core.study_guardrails import bold_leading_key_html, expand_compound_criteria_items


def _format_topic_lines_html(items: list[str], *, font_size: str = "14px") -> str:
    rows = "".join(
        f'<div style="margin:3px 0; text-align:left;">▸ {bold_leading_key_html(it)}</div>'
        for it in items
    )
    return f'<div style="text-align:left; font-size:{font_size}; line-height:1.45; margin-top:2px;">{rows}</div>'


def enforce_v4_topics_html(verso_html: str) -> str:
    """Pós-processador HTML determinístico: >= 2 itens viram tópicos alinhados à esquerda com marcador."""
    out = str(verso_html or "")
    if not out.strip():
        return ""

    # 1) Normaliza qualquer <ul> com >= 2 itens para alinhamento à esquerda com marcador visual ▸
    def _fix_ul(match: re.Match[str]) -> str:
        inner = match.group(2)
        items = [it.strip() for it in _LI_ITEM_RE.findall(inner) if it and it.strip()]
        if len(items) < 2:
            return match.group(0)
        fixed_lis = []
        for it in items:
            if _HAS_MARKER_RE.match(it):
                fixed_lis.append(f'<li style="margin:2px 0; text-align:left;">{it}</li>')
            else:
                fixed_lis.append(f'<li style="margin:2px 0; text-align:left;">▸ {it}</li>')
        return (
            '<ul style="list-style:none; text-align:left; margin:4px 0 0 0; padding:0; font-size:14px; line-height:1.55;">'
            f'{"".join(fixed_lis)}</ul>'
        )

    out = _UL_BLOCK_RE.sub(_fix_ul, out)

    # 2) Garante que na primeira caixa (resposta principal) >= 2 linhas soltas separadas por <br> virem tópicos
    parsed_box = _extract_first_top_div(out)
    if parsed_box:
        open_tag, body, close_tag, end_idx = parsed_box
        # Só atua se ainda não tiver <ul> ou lista ▸ formatada e houver <br> com >= 2 linhas
        if "<ul" not in body.lower() and "▸" not in body and "•" not in body and re.search(r"<br\s*/?>", body, flags=re.IGNORECASE):
            # Preserva eventual div de título no topo + converte corpo com <br> em tópicos
            m_head = re.match(r"^\s*(<div\b[^>]*>.*?</div>)\s*(.*)$", body, flags=re.IGNORECASE | re.DOTALL)
            head_html = m_head.group(1) if m_head else ""
            rest = m_head.group(2) if m_head else body
            # Remove wrapper único se rest for <div ...>linha1<br>linha2</div>
            m_wrap = re.match(r"^\s*<div\b[^>]*>(.*)</div>\s*$", rest, flags=re.IGNORECASE | re.DOTALL)
            inner_rest = m_wrap.group(1) if m_wrap else rest
            lines = [
                _LEADING_BULLET_RE.sub("", seg).strip()
                for seg in re.split(r"<br\s*/?>", inner_rest, flags=re.IGNORECASE)
                if seg and seg.strip()
            ]
            if len(lines) >= 2:
                rows = "".join(f'<div style="margin:2px 0; text-align:left;">▸ {ln}</div>' for ln in lines)
                new_rest = f'<div style="text-align:left; font-size:14px; line-height:1.55; margin-top:4px;">{rows}</div>'
                out = f"{open_tag}{head_html}{new_rest}{close_tag}" + out[end_idx:]

    return re.sub(r"[\r\n]+", " ", out).strip()


def _render_module(mod: dict[str, Any]) -> str:
    kind = str(mod.get("tipo", "resposta")).strip().lower()

    if kind == "resposta":
        raw_titulo = mod.get("titulo", mod.get("texto", ""))
        itens = _normalize_items(mod.get("itens"))
        if not itens:
            titulo, extracted = _split_multi_answer_title(raw_titulo)
            itens = extracted
        else:
            titulo = clean_v4_text(raw_titulo)

        if itens:
            itens = expand_compound_criteria_items(itens)
        if not titulo and not itens:
            return ""
        ul = ""
        if len(itens) >= 2:
            ul = _format_topic_lines_html(itens, font_size="13.5px")
        elif len(itens) == 1:
            ul = f'<div style="font-size:13.5px; line-height:1.45; text-align:left;">{bold_leading_key_html(itens[0])}</div>'
        subtitulo = clean_v4_text(mod.get("subtitulo", ""))
        sub_html = (
            f'<div style="font-size:14px; line-height:1.45; opacity:0.92; margin-bottom:{"6px" if ul else "0"}; text-align:left;">{subtitulo}</div>'
            if subtitulo
            else ""
        )
        header_html = (
            f'<div style="font-size:22px; line-height:1.25; font-weight:800; letter-spacing:-0.01em; color:#1e88e5; margin-bottom:{"6px" if (sub_html or ul) else "0"};">{titulo}</div>'
            if titulo
            else ""
        )
        return (
            '<div style="background:rgba(30,136,229,0.14); border-left:4px solid #1e88e5; border-radius:8px; padding:12px 14px; margin-bottom:10px; text-align:left;">'
            f"{header_html}{sub_html}{ul}</div>"
        )

    if kind == "tabela":
        cols = [clean_v4_text(c) for c in (mod.get("colunas") or mod.get("headers") or [])]
        rows = mod.get("linhas") or mod.get("rows") or []
        destaques = set(int(i) for i in (mod.get("destaques") or []) if str(i).isdigit())
        if not cols and rows and isinstance(rows[0], list):
            cols = [clean_v4_text(c) for c in rows[0]]
            rows = rows[1:]
        if not cols:
            return ""
        ths = "".join(f'<th style="padding:6px 8px; border:1px solid rgba(128,128,128,0.3);"><b>{c}</b></th>' for c in cols)
        trs = [f'<tr style="background:rgba(30,136,229,0.18);">{ths}</tr>']
        for r_idx, row in enumerate(rows):
            if not isinstance(row, list):
                continue
            padded = list(row) + [""] * max(0, len(cols) - len(row))
            bg = ' style="background:rgba(255,193,7,0.15);"' if r_idx in destaques else ""
            def _fmt_table_cell(raw_cell: Any) -> str:
                if isinstance(raw_cell, (list, tuple)):
                    parts = [clean_v4_text(x, allow_arrow=True) for x in raw_cell if clean_v4_text(x, allow_arrow=True)]
                else:
                    raw_s = str(raw_cell or "").strip()
                    if not raw_s:
                        return ""
                    if re.search(r"<br\s*/?>|\r?\n", raw_s, flags=re.IGNORECASE):
                        parts = [
                            clean_v4_text(_LEADING_BULLET_RE.sub("", seg).strip(), allow_arrow=True)
                            for seg in re.split(r"<br\s*/?>|\r?\n+", raw_s, flags=re.IGNORECASE)
                            if clean_v4_text(_LEADING_BULLET_RE.sub("", seg).strip(), allow_arrow=True)
                        ]
                    elif "•" in raw_s and len(raw_s) >= 45:
                        parts = [
                            clean_v4_text(_LEADING_BULLET_RE.sub("", seg).strip(), allow_arrow=True)
                            for seg in raw_s.split("•")
                            if clean_v4_text(_LEADING_BULLET_RE.sub("", seg).strip(), allow_arrow=True)
                        ]
                    else:
                        return clean_v4_text(raw_s, allow_arrow=True)
                if len(parts) >= 2:
                    linhas = [
                        (f"▸ {pt}" if not pt.startswith(("▸", "•", "-")) else pt)
                        for pt in parts
                    ]
                    return f'<div style="text-align:left; line-height:1.45;">{"<br>".join(linhas)}</div>'
                if len(parts) == 1:
                    return parts[0]
                return ""

            tds = "".join(
                f'<td style="padding:6px 8px; border:1px solid rgba(128,128,128,0.3);">{_fmt_table_cell(cell)}</td>'
                for cell in padded[: len(cols)]
            )
            trs.append(f"<tr{bg}>{tds}</tr>")
        return f'<div style="overflow-x:auto; margin-bottom:10px;"><table style="width:100%; border-collapse:collapse; font-size:13px; text-align:center;">{"".join(trs)}</table></div>'

    if kind == "pegadinha":
        cab = clean_v4_text(mod.get("cabecalho", "🚨 PEGADINHA DE PROVA"))
        badge = clean_v4_text(mod.get("badge", "⚡ REGRA-CHAVE"))
        resumo = clean_v4_text(mod.get("resumo", mod.get("texto", "")))
        criterios = expand_compound_criteria_items(_normalize_items(mod.get("criterios") or mod.get("itens")))
        crit_html = ""
        if len(criterios) >= 2:
            crit_html = _format_topic_lines_html(criterios, font_size="12.5px")
        elif len(criterios) == 1:
            crit_html = f'<div style="font-size:12.5px; line-height:1.5; text-align:left;">▸ {bold_leading_key_html(criterios[0])}</div>'
        esq = mod.get("esquerda")
        dir_ = mod.get("direita")
        has_pair = isinstance(esq, dict) and isinstance(dir_, dict)
        border_bottom = " margin-bottom:9px; padding-bottom:8px; border-bottom:1px solid rgba(229,57,53,0.22);" if has_pair else ""
        pair_html = ""
        if has_pair:
            td_l = _render_subcard(esq, "#43a047", "rgba(67,160,71,0.11)", "rgba(67,160,71,0.16)", "✅ ENTRA NA REGRA")
            td_r = _render_subcard(dir_, "#78909c", "rgba(128,128,128,0.11)", "rgba(128,128,128,0.16)", "⛔ CASO DIFERENTE")
            pair_html = f'<table style="width:100%; border-collapse:separate; border-spacing:6px 0; font-size:12px;"><tr>{td_l}{td_r}</tr></table>'
        return (
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">{cab}</div>'
            '<div style="background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; padding:10px 8px; margin-bottom:10px; font-size:12.5px;">'
            f'<div style="text-align:center;{border_bottom}">'
            f'<span style="display:inline-block; background:rgba(229,57,53,0.20); color:#e53935; padding:2px 10px; border-radius:10px; font-weight:bold; font-size:11px; letter-spacing:0.8px; margin-bottom:5px;">{badge}</span>'
            + (f'<div style="font-size:12.5px; margin-bottom:4px;">{resumo}</div>' if resumo else "")
            + f"{crit_html}</div>{pair_html}</div>"
        )

    if kind == "comparacao":
        esq = mod.get("esquerda") or {}
        dir_ = mod.get("direita") or {}
        td_l = _render_subcard(esq, "#1e88e5", "rgba(30,136,229,0.12)", "rgba(30,136,229,0.18)", "OPÇÃO A")
        td_r = _render_subcard(dir_, "#ab47bc", "rgba(142,36,170,0.12)", "rgba(142,36,170,0.18)", "OPÇÃO B")
        return f'<table style="width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px; font-size:13px;"><tr>{td_l}{td_r}</tr></table>'

    if kind == "fluxograma":
        titulo = clean_v4_text(mod.get("titulo", "🔬 MECANISMO"))
        raw_etapas = mod.get("etapas") or mod.get("passos") or mod.get("itens") or []
        etapas = [clean_v4_text(e, allow_arrow=True) for e in raw_etapas if str(e).strip()]
        if not etapas:
            return ""
        chain = " <b>→</b> ".join(
            f'<span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>{et}</b></span>'
            for et in etapas
        )
        return (
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">{titulo}</div>'
            f'<div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px; line-height:1.9;">{chain}</div>'
        )

    if kind == "chips":
        itens = _normalize_items(mod.get("itens"))
        if not itens:
            return ""
        pills = "".join(
            f'<span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>{i}.</b> {it}</span>'
            for i, it in enumerate(itens, start=1)
        )
        return f'<div style="text-align:center; margin-bottom:10px;">{pills}</div>'

    if kind == "conduta":
        titulo = clean_v4_text(mod.get("titulo", "✅ CONDUTA"))
        passos = _normalize_items(mod.get("passos") or mod.get("itens"))
        if not passos:
            return ""
        if len(passos) >= 2:
            body_html = "".join(f'<div style="margin:2px 0; text-align:left;">▸ <b>{i}.</b> {p}</div>' for i, p in enumerate(passos, start=1))
        else:
            body_html = f'<div style="text-align:left;">{passos[0]}</div>'
        return (
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">{titulo}</div>'
            f'<div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px; line-height:1.55;">{body_html}</div>'
        )

    if kind in ("mnemonico", "dica"):
        default_title = "💎 DICA DE OURO" if kind == "dica" else "💡 MNEMÔNICO"
        titulo = clean_v4_text(mod.get("titulo", default_title))
        texto = clean_v4_text(mod.get("texto", ""))
        itens = _normalize_items(mod.get("itens"))
        if not texto and not itens:
            return ""
        parts: list[str] = []
        if texto:
            parts.append(f"<div>{texto}</div>")
        if len(itens) >= 2:
            parts.append(_format_topic_lines_html(itens, font_size="14px"))
        elif len(itens) == 1:
            parts.append(f'<div style="margin-top:4px;">{itens[0]}</div>')
        return (
            f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#ab47bc; margin-bottom:3px; text-align:left;">{titulo}</div>'
            f'<div style="background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px; line-height:1.55;">{"".join(parts)}</div>'
        )

    if kind == "secoes":
        grupos = mod.get("grupos") or mod.get("secoes") or []
        if not isinstance(grupos, list):
            return ""
        blocks: list[str] = []
        for g in grupos:
            if not isinstance(g, dict):
                continue
            gtit = clean_v4_text(g.get("titulo", ""))
            gitens = expand_compound_criteria_items(_normalize_items(g.get("itens")))
            if not gtit and not gitens:
                continue
            head = f'<div style="font-weight:700; font-size:14px; margin-bottom:3px; text-align:left;">• {gtit}</div>' if gtit else ""
            body = "".join(
                f'<div style="margin:2px 0 2px 12px; font-size:13.5px; line-height:1.45; text-align:left;">▸ {bold_leading_key_html(it)}</div>'
                for it in gitens
            )
            blocks.append(f'<div style="margin-bottom:8px;">{head}{body}</div>')
        if not blocks:
            return ""
        return f'<div style="padding:2px 4px; margin-bottom:6px; text-align:left;">{"".join(blocks)}</div>'

    return ""


def validate_v4_payload(payload: Any) -> tuple[bool, str]:
    items = payload.get("cards") if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        return False, "Esperada lista não vazia em 'cards'."
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            return False, f"Card #{idx} deve ser um objeto JSON."
        if not item.get("frente"):
            return False, f"Card #{idx} sem 'frente'."
        mods = item.get("modulos")
        if not isinstance(mods, list) or not mods:
            return False, f"Card #{idx} precisa de 1 a 3 blocos em 'modulos'."
    return True, ""


def verify_v4_export_line(line: str, *, allow_images: bool = False) -> list[str]:
    """Audita uma linha `frente | verso` contra todas as regras absolutas do Flashcard V4."""
    errors: list[str] = []
    if "\n" in line or "\r" in line:
        errors.append("NEWLINE_IN_CARD")
    if line.count(" | ") != 1 or line.count("|") != 1:
        errors.append("BAD_PIPE_COUNT")
    no_style = _STYLE_ATTR_RE.sub("", line)
    if ";" in no_style:
        errors.append("SEMICOLON_OUTSIDE_STYLE")
    if _ENTITY_SEMI_RE.search(line):
        errors.append("HTML_ENTITY_WITH_SEMICOLON")
    if not allow_images and _IMG_TAG_RE.search(line):
        errors.append("IMG_IN_NEW_CARD")

    plain = _ANY_TAG_RE.sub(" ", line)
    if ">=" in plain or "<=" in plain:
        errors.append("ASCII_INEQUALITY")
    if "->" in plain or "<-" in plain:
        errors.append("ARROW_ASCII")
    if "**" in plain or "__" in plain or re.search(r"(?:^|\s)#{1,6}\s", plain):
        errors.append("MARKDOWN_LEAK")
    return errors


def _scan_spec_sanitizations(spec: dict[str, Any]) -> list[str]:
    found_pipe = False
    found_semi = False

    def _walk(val: Any) -> None:
        nonlocal found_pipe, found_semi
        if isinstance(val, str):
            stripped = html.unescape(_ANY_TAG_RE.sub("", val))
            if "|" in stripped:
                found_pipe = True
            if ";" in stripped:
                found_semi = True
        elif isinstance(val, list):
            for item in val:
                _walk(item)
        elif isinstance(val, dict):
            for k, v in val.items():
                if k != "tags":
                    _walk(v)

    _walk({"frente": spec.get("frente"), "modulos": spec.get("modulos"), "rodape": spec.get("rodape")})
    notes: list[str] = []
    if found_pipe:
        notes.append("Caractere '|' substituído por '/' no texto para proteger o separador do Anki.")
    if found_semi:
        notes.append("Ponto e vírgula ';' convertido em ',' fora do CSS para cumprir a regra V4.")
    return notes


def _has_visible_content(raw_html: str, *, allow_images: bool = False) -> bool:
    plain = _ANY_TAG_RE.sub("", str(raw_html or "")).strip()
    return bool(plain) or (allow_images and bool(extract_img_tags(raw_html)))


def compile_v4_card(
    spec: dict[str, Any],
    *,
    default_tag: str = "",
    origem: str = "Flashcard V4",
    preserved_front_imgs: list[str] | None = None,
    preserved_back_imgs: list[str] | None = None,
    allow_images: bool = False,
) -> dict[str, Any]:
    if not isinstance(spec, dict):
        spec = {}
    avisos = _scan_spec_sanitizations(spec)
    violations: list[str] = []

    frente_html = _render_front(spec.get("frente"))
    if allow_images and preserved_front_imgs:
        imgs = "".join(t.replace("|", "") for t in preserved_front_imgs)
        frente_html += f'<div style="margin-top:8px; text-align:center;">{imgs}</div>'
    if not _has_visible_content(frente_html, allow_images=allow_images):
        violations.append("EMPTY_FRONT")
        avisos.append("Card bloqueado: frente vazia ou incompleta.")

    raw_mods = spec.get("modulos")
    all_mods = [m for m in (raw_mods if isinstance(raw_mods, list) else []) if isinstance(m, dict)]
    if len(all_mods) > 3:
        dropped = [str(m.get("tipo", "bloco")) for m in all_mods[3:]]
        avisos.append(
            f"{len(dropped)} módulo(s) excedente(s) descartado(s) pela trava V4 (máx. 3): {', '.join(dropped)}."
        )

    rendered_mods = [m for m in (_render_module(m) for m in all_mods[:3]) if m]
    if allow_images and preserved_back_imgs:
        imgs = "".join(t.replace("|", "") for t in preserved_back_imgs)
        rendered_mods.append(f'<div style="margin-top:8px; text-align:center;">{imgs}</div>')
    if not rendered_mods:
        violations.append("EMPTY_BACK")
        avisos.append("Card bloqueado: verso sem nenhum módulo válido.")

    rodape = clean_v4_text(spec.get("rodape") or default_tag.replace("::", " / ") or "Residência Médica")
    rendered_mods.append(f'<div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">{rodape}</div>')

    frente_html = re.sub(r"</span>\s+([,.;:?!])", r"</span>\1", frente_html)
    frente_html = re.sub(r"[\r\n]+", " ", frente_html).strip()
    verso_html = enforce_v4_topics_html(re.sub(r"[\r\n]+", " ", "".join(rendered_mods)).strip())
    tags = sanitize_tags(spec.get("tags"), default_tag=default_tag)
    export_line = f"{frente_html} | {verso_html}"
    violations = list(dict.fromkeys(violations + verify_v4_export_line(export_line, allow_images=allow_images)))

    card: dict[str, Any] = {
        "frente": frente_html,
        "verso": verso_html,
        "tags": tags,
        "origem": origem,
        "rodape": rodape,
        "spec": copy.deepcopy(spec),
        "export_line": export_line,
        "violations": violations,
        "avisos": avisos,
    }
    if spec.get("note_id"):
        card["note_id"] = spec["note_id"]
    return card


def compile_v4_batch(
    payload: Any, *, default_tag: str = "", origem: str = "Flashcard V4"
) -> list[dict[str, Any]]:
    items = payload.get("cards") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []
    return [
        compile_v4_card(it, default_tag=default_tag, origem=origem)
        for it in items
        if isinstance(it, dict)
    ]


def export_v4_plaintext_strict(
    cards: list[dict[str, Any]], *, allow_images: bool = False
) -> dict[str, Any]:
    """Fail-closed: exporta apenas cards 100% válidos e lista os bloqueados com motivo."""
    lines: list[str] = []
    blocked: list[dict[str, Any]] = []
    for idx, c in enumerate(cards or [], start=1):
        if not isinstance(c, dict):
            blocked.append({"index": idx, "reasons": ["INVALID_CARD"]})
            continue
        f = str(c.get("frente", "")).strip()
        v = str(c.get("verso", "")).strip()
        raw_viol = c.get("violations")
        reasons = list(raw_viol) if isinstance(raw_viol, list) else []
        if not _has_visible_content(f, allow_images=allow_images):
            reasons.append("EMPTY_FRONT")
        if not _has_visible_content(v, allow_images=allow_images):
            reasons.append("EMPTY_BACK")
        line = f"{f} | {v}"
        reasons.extend(verify_v4_export_line(line, allow_images=allow_images))
        reasons = list(dict.fromkeys(reasons))
        if reasons:
            blocked.append({"index": idx, "reasons": reasons})
        else:
            lines.append(line)

    avisos: list[str] = []
    if blocked:
        det = "; ".join(f"Card #{b['index']} ({', '.join(b['reasons'])})" for b in blocked)
        avisos.append(f"{len(blocked)} card(s) bloqueado(s) na exportação estrita: {det}.")
    return {"text": "\n".join(lines), "exported": len(lines), "blocked": blocked, "avisos": avisos}


def export_v4_plaintext(cards: list[dict[str, Any]], *, allow_images: bool = False) -> str:
    return export_v4_plaintext_strict(cards, allow_images=allow_images)["text"]
