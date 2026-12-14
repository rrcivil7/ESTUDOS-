"""Utilitários determinísticos de texto clínico, HTML e extração/limpeza de PDF."""
from __future__ import annotations

from collections import Counter
import html
import re
import unicodedata
from typing import Any

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_BLOCK_BREAK_RE = re.compile(r"</?(?:br|p|div|li|tr|h[1-6]|hr)[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_HYPHEN_BREAK_RE = re.compile(r"([A-Za-zÀ-ÖØ-öø-ÿ])-\n([a-zà-öø-ÿ])")
_INLINE_WRAP_RE = re.compile(r"(?<![.!?:;\n])\n(?=[a-zà-öø-ÿ])")
_HEADING_RE = re.compile(
    r"^(?:#{1,4}\s+.+|\d+(?:\.\d+){0,2}\s+[A-ZÀ-ÖØ-Þ][^\n]{2,90}|[A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ0-9\s\-/()]{4,80})$"
)
_PAGE_NUM_RE = re.compile(r"^(?:p[áa]g(?:ina)?\.?\s*)?\d+(?:\s*(?:/|de)\s*\d+)?$", re.IGNORECASE)

_UNICODE_SUBS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<![<>=!])>=(?!=)"), "≥"),
    (re.compile(r"(?<![<>=!])<=(?!=)"), "≤"),
    (re.compile(r"(?<![<>=!])!=(?!=)"), "≠"),
    (re.compile(r"\+/-"), "±"),
    (re.compile(r"(?<!-)<->(?!-)"), "↔"),
    (re.compile(r"(?<!-)->(?!>)"), "→"),
    (re.compile(r"(?<!<)<-(?!-)"), "←"),
]


def normalize_clinical_unicode(text: str) -> str:
    """Converte operadores ASCII em símbolos Unicode limpos (use em texto plano, não em HTML cru)."""
    if not text:
        return ""
    out = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    for pattern, repl in _UNICODE_SUBS:
        out = pattern.sub(repl, out)
    out = _MULTI_SPACE_RE.sub(" ", out)
    out = _MULTI_NEWLINE_RE.sub("\n\n", out)
    return out.strip()


def strip_accents(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_for_search(text: str) -> str:
    plain = strip_accents(text).lower()
    plain = re.sub(r"[^a-z0-9\s]+", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


def html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    cleaned = _SCRIPT_STYLE_RE.sub(" ", raw_html)
    cleaned = _BLOCK_BREAK_RE.sub("\n", cleaned)
    cleaned = _TAG_RE.sub("", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = cleaned.replace("\u00a0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return text.strip()


def clean_pdf_pages(pages: list[str], *, min_repeat_ratio: float = 0.5) -> str:
    """Remove cabeçalhos/rodapés repetitivos, numeração de página e corrige quebras com hífen."""
    non_empty = [p.replace("\r\n", "\n").replace("\r", "\n").strip() for p in pages if p and p.strip()]
    if not non_empty:
        return ""

    split_pages = [[ln.strip() for ln in p.splitlines() if ln.strip()] for p in non_empty]
    repeated_edges: set[str] = set()

    if len(split_pages) >= 3:
        threshold = max(2, int(len(split_pages) * min_repeat_ratio))
        edge_counter: Counter[str] = Counter()
        for lines in split_pages:
            edges = set(lines[:2] + lines[-2:])
            for edge in edges:
                if len(edge) <= 120:
                    edge_counter[edge] += 1
        repeated_edges = {ln for ln, count in edge_counter.items() if count >= threshold}

    cleaned_pages: list[str] = []
    for lines in split_pages:
        kept: list[str] = []
        total = len(lines)
        for idx, ln in enumerate(lines):
            is_edge = idx < 2 or idx >= total - 2
            if is_edge and (ln in repeated_edges or _PAGE_NUM_RE.match(ln)):
                continue
            kept.append(ln)
        page_text = "\n".join(kept)
        page_text = _HYPHEN_BREAK_RE.sub(r"\1\2", page_text)
        page_text = _INLINE_WRAP_RE.sub(" ", page_text)
        if page_text.strip():
            cleaned_pages.append(page_text.strip())

    return normalize_clinical_unicode("\n\n".join(cleaned_pages))


def extract_pdf_pages(pdf_bytes: bytes, *, max_pages: int | None = None) -> list[str]:
    """Extrai texto página a página usando PyMuPDF (import sob demanda)."""
    import fitz

    pages: list[str] = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        limit = min(len(doc), max_pages) if max_pages else len(doc)
        for idx in range(limit):
            pages.append(doc[idx].get_text("text") or "")
    return pages


def extract_clean_pdf(pdf_bytes: bytes, *, max_pages: int | None = None) -> str:
    return clean_pdf_pages(extract_pdf_pages(pdf_bytes, max_pages=max_pages))


def chunk_text_by_headings(text: str, *, max_chars: int = 8000) -> list[dict[str, Any]]:
    """Divide texto longo em blocos coerentes por título/seção respeitando max_chars."""
    clean = (text or "").strip()
    if not clean:
        return []

    sections: list[tuple[str, list[str]]] = []
    current_title = "Introdução"
    current_lines: list[str] = []

    for line in clean.splitlines():
        stripped = line.strip()
        if stripped and _HEADING_RE.match(stripped) and not stripped.endswith("."):
            if current_lines:
                sections.append((current_title, current_lines))
                current_lines = []
            current_title = stripped.lstrip("#").strip()
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_title, current_lines))

    chunks: list[dict[str, Any]] = []
    for title, lines in sections:
        body = "\n".join(lines).strip()
        if not body:
            continue
        if len(body) <= max_chars:
            chunks.append({"index": len(chunks), "title": title, "text": body, "chars": len(body)})
            continue

        paragraphs = [p.strip() for p in re.split(r"\n{2,}", body) if p.strip()]
        buf: list[str] = []
        buf_len = 0
        part = 1
        for para in paragraphs:
            if len(para) > max_chars:
                if buf:
                    joined = "\n\n".join(buf)
                    chunks.append(
                        {"index": len(chunks), "title": f"{title} (parte {part})", "text": joined, "chars": len(joined)}
                    )
                    buf, buf_len = [], 0
                    part += 1
                for start in range(0, len(para), max_chars):
                    piece = para[start : start + max_chars].strip()
                    chunks.append(
                        {"index": len(chunks), "title": f"{title} (parte {part})", "text": piece, "chars": len(piece)}
                    )
                    part += 1
                continue

            extra = len(para) + (2 if buf else 0)
            if buf and buf_len + extra > max_chars:
                joined = "\n\n".join(buf)
                chunks.append(
                    {"index": len(chunks), "title": f"{title} (parte {part})", "text": joined, "chars": len(joined)}
                )
                buf, buf_len = [para], len(para)
                part += 1
            else:
                buf.append(para)
                buf_len += extra

        if buf:
            joined = "\n\n".join(buf)
            label = f"{title} (parte {part})" if part > 1 else title
            chunks.append({"index": len(chunks), "title": label, "text": joined, "chars": len(joined)})

    return chunks
