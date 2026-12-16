"""Utilitários determinísticos de texto clínico, HTML e extração/limpeza multi-formato."""
from __future__ import annotations

from collections import Counter
import html
from html.parser import HTMLParser
import io
import math
from pathlib import Path
import re
import unicodedata
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_BLOCK_BREAK_RE = re.compile(r"</?(?:br|p|div|li|tr|h[1-6]|hr)[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_HYPHEN_BREAK_RE = re.compile(r"([A-Za-zÀ-ÖØ-öø-ÿ])-\n([a-zà-öø-ÿ])")
_INLINE_WRAP_RE = re.compile(r"(?<![.!?:;\n])\n(?=[a-zà-öø-ÿ])")
_PAGE_NUM_RE = re.compile(r"^(?:p[áa]g(?:ina)?\.?\s*)?\d+(?:\s*(?:/|de)\s*\d+)?$", re.IGNORECASE)

_MD_HEADING_RE = re.compile(r"^#{1,4}\s+(.+)$")
_STRUCT_HEADING_RE = re.compile(
    r"^(?:cap[íi]tulo|cap\.?|m[óo]dulo|se[çc][ãa]o|parte|bloco|tema|unidade|aula)\s+(?:\d+|[IVXLCDM]+)\b.*$",
    re.IGNORECASE,
)
_NUM_HEADING_RE = re.compile(r"^(\d+(?:\.\d+){0,2})\.\s+([A-ZÀ-ÖØ-Þ][^\n]{2,85})$")
_ROMAN_HEADING_RE = re.compile(r"^([IVX]{1,5})\s*[-–.)]\s+([A-ZÀ-ÖØ-Þ][^\n]{2,85})$")
_LIST_OR_BRACKET_START_RE = re.compile(r"^(?:[-*•◦▸‣–—>|(\[]|\d+\)\s)")
_NUMBERED_ITEM_RE = re.compile(r"^\d+(?:\.\d+){0,2}[.)]\s")
_UNIT_TOKEN_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mg|mcg|ug|g|kg|ml|mL|L|mUI|UI|mmHg|cm|mm|kcal|mEq|h|min|d|dias|semanas|meses|anos)\b",
    re.IGNORECASE,
)
_PT_STOPWORDS = {
    "a", "o", "as", "os", "e", "ou", "de", "da", "do", "das", "dos",
    "em", "na", "no", "nas", "nos", "com", "para", "por", "sem", "sob", "vs", "vs.",
}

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
    """Remove cabeçalhos/rodapés repetitivos, numeração de página e corrige quebras preservando parágrafos."""
    non_empty = [p.replace("\r\n", "\n").replace("\r", "\n").strip() for p in pages if p and p.strip()]
    if not non_empty:
        return ""

    split_pages: list[list[str]] = []
    for p in non_empty:
        compact: list[str] = []
        for raw_ln in p.splitlines():
            ln = raw_ln.strip()
            if not ln:
                if compact and compact[-1] != "":
                    compact.append("")
            else:
                compact.append(ln)
        while compact and compact[-1] == "":
            compact.pop()
        if compact:
            split_pages.append(compact)

    repeated_edges: set[str] = set()
    if len(split_pages) >= 3:
        threshold = max(2, int(len(split_pages) * min_repeat_ratio))
        edge_counter: Counter[str] = Counter()
        for lines in split_pages:
            nb = [ln for ln in lines if ln]
            edges = set(nb[:2] + nb[-2:])
            for edge in edges:
                if len(edge) <= 120:
                    edge_counter[edge] += 1
        repeated_edges = {ln for ln, count in edge_counter.items() if count >= threshold}

    cleaned_pages: list[str] = []
    for lines in split_pages:
        non_blank_idxs = [i for i, ln in enumerate(lines) if ln]
        edge_idxs = set(non_blank_idxs[:2] + non_blank_idxs[-2:])
        kept: list[str] = []
        for idx, ln in enumerate(lines):
            if not ln:
                if kept and kept[-1] != "":
                    kept.append("")
                continue
            if idx in edge_idxs and (ln in repeated_edges or _PAGE_NUM_RE.match(ln)):
                continue
            kept.append(ln)
        while kept and kept[-1] == "":
            kept.pop()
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


SUPPORTED_DOCUMENT_EXTENSIONS: tuple[str, ...] = (".pdf", ".docx", ".pptx", ".html", ".htm", ".md", ".txt")

_DOCX_HEADING_RE = re.compile(r"^(?:heading|t[íi]tulo)\s*([1-4])$", re.IGNORECASE)
_PPTX_SLIDE_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")


def _decode_text_bytes(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _xml_local_tag(elem: ET.Element) -> str:
    return elem.tag.rsplit("}", 1)[-1] if "}" in elem.tag else elem.tag


def _xml_attr(elem: ET.Element, name: str) -> str:
    for k, v in elem.attrib.items():
        if k == name or k.endswith(f"}}{name}"):
            return v
    return ""


def _format_markdown_table(rows: list[list[str]]) -> str:
    cleaned_rows: list[list[str]] = []
    for row in rows:
        cells = [re.sub(r"\s+", " ", (c or "")).strip().replace("|", "\\|") for c in row]
        if any(cells):
            cleaned_rows.append(cells)
    if not cleaned_rows:
        return ""
    col_count = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (col_count - len(r)) for r in cleaned_rows]
    header = "| " + " | ".join(padded[0]) + " |"
    sep = "| " + " | ".join(["---"] * col_count) + " |"
    body = ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join([header, sep, *body])


def _extract_docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            doc_xml = zf.read("word/document.xml")
            styles_xml = zf.read("word/styles.xml") if "word/styles.xml" in zf.namelist() else b""
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ValueError("Arquivo .docx inválido ou corrompido.") from exc

    style_map: dict[str, str] = {}
    if styles_xml:
        try:
            s_root = ET.fromstring(styles_xml)
            for st in s_root.iter():
                if _xml_local_tag(st) != "style":
                    continue
                sid = _xml_attr(st, "styleId")
                if not sid:
                    continue
                for ch in st:
                    if _xml_local_tag(ch) == "name":
                        sname = _xml_attr(ch, "val")
                        if sname:
                            style_map[sid] = sname
                        break
        except ET.ParseError:
            pass

    try:
        root = ET.fromstring(doc_xml)
    except ET.ParseError as exc:
        raise ValueError("Conteúdo XML do .docx inválido.") from exc

    body = next((el for el in root.iter() if _xml_local_tag(el) == "body"), None)
    if body is None:
        return ""

    def _p_text(p_elem: ET.Element) -> str:
        parts: list[str] = []
        for node in p_elem.iter():
            tag = _xml_local_tag(node)
            if tag == "t" and node.text:
                parts.append(node.text)
            elif tag == "tab":
                parts.append(" ")
            elif tag in {"br", "cr"}:
                parts.append("\n")
        raw = "".join(parts)
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
        return "\n".join(ln for ln in lines if ln).strip()

    def _heading_level(p_elem: ET.Element) -> int | None:
        ppr = next((ch for ch in p_elem if _xml_local_tag(ch) == "pPr"), None)
        if ppr is None:
            return None
        for ch in ppr:
            t = _xml_local_tag(ch)
            if t == "pStyle":
                val = _xml_attr(ch, "val")
                for candidate in (val, style_map.get(val, "")):
                    if not candidate:
                        continue
                    m = _DOCX_HEADING_RE.match(candidate.strip())
                    if m:
                        return int(m.group(1))
                    if candidate.strip().lower() == "title":
                        return 1
                    if candidate.strip().lower() == "subtitle":
                        return 2
            elif t == "outlineLvl":
                val = _xml_attr(ch, "val")
                if val.isdigit() and 0 <= int(val) <= 3:
                    return int(val) + 1
        return None

    def _is_list_item(p_elem: ET.Element) -> bool:
        ppr = next((ch for ch in p_elem if _xml_local_tag(ch) == "pPr"), None)
        if ppr is None:
            return False
        return any(_xml_local_tag(ch) == "numPr" for ch in ppr)

    blocks: list[tuple[str, str]] = []
    for child in body:
        tag = _xml_local_tag(child)
        if tag == "p":
            txt = _p_text(child)
            if not txt:
                continue
            lvl = _heading_level(child)
            if lvl:
                blocks.append(("heading", f"{'#' * lvl} {txt}"))
            elif _is_list_item(child):
                blocks.append(("list", f"- {txt}"))
            else:
                blocks.append(("para", txt))
        elif tag == "tbl":
            rows: list[list[str]] = []
            for tr in child:
                if _xml_local_tag(tr) != "tr":
                    continue
                row_cells: list[str] = []
                for tc in tr:
                    if _xml_local_tag(tc) != "tc":
                        continue
                    cell_parts = [_p_text(p) for p in tc if _xml_local_tag(p) == "p"]
                    row_cells.append(" ".join(p for p in cell_parts if p))
                if row_cells:
                    rows.append(row_cells)
            md_tbl = _format_markdown_table(rows)
            if md_tbl:
                blocks.append(("table", md_tbl))

    if not blocks:
        return ""

    out_parts: list[str] = []
    prev_kind = ""
    for kind, content in blocks:
        if out_parts:
            out_parts.append("\n" if (kind == "list" and prev_kind == "list") else "\n\n")
        out_parts.append(content)
        prev_kind = kind
    return normalize_clinical_unicode("".join(out_parts))


def _extract_pptx_text(data: bytes) -> str:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("Arquivo .pptx inválido ou corrompido.") from exc

    with zf:
        names = set(zf.namelist())
        slides: list[tuple[int, str]] = []
        for name in names:
            m = _PPTX_SLIDE_RE.match(name)
            if m:
                slides.append((int(m.group(1)), name))
        slides.sort(key=lambda item: item[0])
        if not slides:
            raise ValueError("Arquivo .pptx não contém slides legíveis.")

        def _extract_slide_lines(xml_bytes: bytes) -> list[str]:
            root = ET.fromstring(xml_bytes)
            lines: list[str] = []
            for sp in root.iter():
                if _xml_local_tag(sp) != "sp":
                    continue
                ph_type = ""
                for ph in sp.iter():
                    if _xml_local_tag(ph) == "ph":
                        ph_type = _xml_attr(ph, "type").lower()
                        break
                if ph_type in {"sldnum", "sldimg", "ftr", "dt"}:
                    continue
                is_title = ph_type in {"title", "ctrtitle"}
                for p in sp.iter():
                    if _xml_local_tag(p) != "p":
                        continue
                    txt = "".join(t.text or "" for t in p.iter() if _xml_local_tag(t) == "t")
                    txt = re.sub(r"[ \t]+", " ", txt).strip()
                    if not txt:
                        continue
                    ppr = next((ch for ch in p if _xml_local_tag(ch) == "pPr"), None)
                    has_bullet = False
                    if ppr is not None and not is_title:
                        tags = {_xml_local_tag(ch) for ch in ppr}
                        if "buNone" not in tags and ("buChar" in tags or "buAutoNum" in tags or _xml_attr(ppr, "lvl") != ""):
                            has_bullet = True
                    lines.append(f"- {txt}" if has_bullet else txt)
            return lines

        def _find_notes_path(slide_num: int) -> str | None:
            rels_path = f"ppt/slides/_rels/slide{slide_num}.xml.rels"
            if rels_path in names:
                try:
                    rels_root = ET.fromstring(zf.read(rels_path))
                    for rel in rels_root:
                        target = _xml_attr(rel, "Target")
                        if "notesSlide" in target:
                            norm = str(Path("ppt/slides", target).as_posix())
                            # Resolve ../notesSlides/notesSlideN.xml cleanly
                            parts: list[str] = []
                            for seg in norm.split("/"):
                                if seg == "..":
                                    if parts:
                                        parts.pop()
                                elif seg and seg != ".":
                                    parts.append(seg)
                            resolved = "/".join(parts)
                            if resolved in names:
                                return resolved
                except ET.ParseError:
                    pass
            fallback = f"ppt/notesSlides/notesSlide{slide_num}.xml"
            return fallback if fallback in names else None

        sections: list[str] = []
        for num, path in slides:
            try:
                slide_lines = _extract_slide_lines(zf.read(path))
            except ET.ParseError:
                slide_lines = []
            notes_path = _find_notes_path(num)
            notes_lines: list[str] = []
            if notes_path:
                try:
                    notes_lines = _extract_slide_lines(zf.read(notes_path))
                except ET.ParseError:
                    notes_lines = []
            body_parts = list(slide_lines)
            if notes_lines:
                body_parts.append("[Notas]\n" + "\n".join(notes_lines))
            if body_parts:
                sections.append(f"## Slide {num}\n" + "\n".join(body_parts))
            else:
                sections.append(f"## Slide {num}")

    return normalize_clinical_unicode("\n\n".join(sections))


class _StructuredHTMLParser(HTMLParser):
    _IGNORE_TAGS = {"script", "style", "noscript", "nav", "footer"}
    _HEADING_LEVELS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
    _BLOCK_TAGS = {"p", "div", "section", "article", "blockquote", "hr", "ul", "ol", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ignore_depth = 0
        self.blocks: list[str] = []
        self.inline_buf: list[str] = []
        self.heading_level: int | None = None
        self.heading_buf: list[str] = []
        self.in_li = False
        self.li_buf: list[str] = []
        self.in_table = False
        self.table_rows: list[list[str]] = []
        self.current_row: list[str] = []
        self.in_cell = False
        self.cell_buf: list[str] = []

    def _flush_inline(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self.inline_buf)).strip()
        self.inline_buf.clear()
        if text:
            self.blocks.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._IGNORE_TAGS:
            self.ignore_depth += 1
            return
        if self.ignore_depth > 0:
            return
        if t in self._HEADING_LEVELS:
            self._flush_inline()
            self.heading_level = self._HEADING_LEVELS[t]
            self.heading_buf.clear()
        elif t == "table":
            self._flush_inline()
            self.in_table = True
            self.table_rows = []
        elif t == "tr" and self.in_table:
            self.current_row = []
        elif t in {"th", "td"} and self.in_table:
            self.in_cell = True
            self.cell_buf.clear()
        elif t == "li":
            self._flush_inline()
            self.in_li = True
            self.li_buf.clear()
        elif t == "br":
            if self.in_cell:
                self.cell_buf.append(" ")
            elif self.in_li:
                self.li_buf.append(" ")
            elif self.heading_level is not None:
                self.heading_buf.append(" ")
            else:
                self.inline_buf.append("\n")
        elif t in self._BLOCK_TAGS:
            self._flush_inline()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._IGNORE_TAGS:
            if self.ignore_depth > 0:
                self.ignore_depth -= 1
            return
        if self.ignore_depth > 0:
            return
        if t in self._HEADING_LEVELS and self.heading_level is not None:
            text = re.sub(r"\s+", " ", "".join(self.heading_buf)).strip()
            lvl = self.heading_level
            self.heading_level = None
            self.heading_buf.clear()
            if text:
                self.blocks.append(f"{'#' * lvl} {text}")
        elif t in {"th", "td"} and self.in_cell:
            cell = re.sub(r"\s+", " ", "".join(self.cell_buf)).strip()
            self.current_row.append(cell)
            self.in_cell = False
            self.cell_buf.clear()
        elif t == "tr" and self.in_table:
            if self.current_row:
                self.table_rows.append(self.current_row)
            self.current_row = []
        elif t == "table" and self.in_table:
            md_tbl = _format_markdown_table(self.table_rows)
            if md_tbl:
                self.blocks.append(md_tbl)
            self.in_table = False
            self.table_rows = []
        elif t == "li" and self.in_li:
            item = re.sub(r"\s+", " ", "".join(self.li_buf)).strip()
            self.in_li = False
            self.li_buf.clear()
            if item:
                self.blocks.append(f"- {item}")
        elif t in self._BLOCK_TAGS:
            self._flush_inline()

    def handle_data(self, data: str) -> None:
        if self.ignore_depth > 0 or not data:
            return
        clean = data.replace("\u00a0", " ")
        if self.in_cell:
            self.cell_buf.append(clean)
        elif self.heading_level is not None:
            self.heading_buf.append(clean)
        elif self.in_li:
            self.li_buf.append(clean)
        else:
            self.inline_buf.append(clean)

    def get_markdown(self) -> str:
        self._flush_inline()
        out: list[str] = []
        for idx, blk in enumerate(self.blocks):
            if idx > 0:
                prev = self.blocks[idx - 1]
                out.append("\n" if (blk.startswith("- ") and prev.startswith("- ")) else "\n\n")
            out.append(blk)
        return "".join(out)


def _extract_html_text(data: bytes) -> str:
    raw_html = _decode_text_bytes(data)
    parser = _StructuredHTMLParser()
    parser.feed(raw_html)
    parser.close()
    return normalize_clinical_unicode(html.unescape(parser.get_markdown()))


def extract_document_text(filename: str, data: bytes) -> str:
    """Extrai texto estruturado de PDF, DOCX, PPTX, HTML/HTM, MD ou TXT."""
    if not data:
        raise ValueError("O arquivo enviado está vazio.")
    ext = Path(filename or "").suffix.lower()
    if ext == ".doc":
        raise ValueError("Formato .doc antigo (binário) não é suportado. Salve o arquivo como .docx e tente novamente.")
    if ext not in SUPPORTED_DOCUMENT_EXTENSIONS:
        raise ValueError(
            f"Formato de arquivo não suportado ({ext or 'sem extensão'}). "
            f"Formatos aceitos: {', '.join(SUPPORTED_DOCUMENT_EXTENSIONS)}."
        )
    if ext == ".pdf":
        return extract_clean_pdf(data)
    if ext == ".docx":
        return _extract_docx_text(data)
    if ext == ".pptx":
        return _extract_pptx_text(data)
    if ext in {".html", ".htm"}:
        return _extract_html_text(data)
    return _decode_text_bytes(data).replace("\r\n", "\n").replace("\r", "\n").strip()


def _is_real_heading(lines: list[str], idx: int) -> str | None:
    """Detecta apenas títulos reais de capítulo/seção, nunca termos em caixa alta no meio de frases/bullets."""
    s = lines[idx].strip()
    if not s or len(s) < 3 or len(s) > 100:
        return None

    md_m = _MD_HEADING_RE.match(s)
    if md_m:
        title = md_m.group(1).strip()
        if title and not title.endswith((",", ";")):
            return title
        return None

    if _LIST_OR_BRACKET_START_RE.match(s):
        return None
    if s[0].islower():
        return None
    if s.endswith((",", ";", ".")):
        return None
    if any(ch in s for ch in ("=", "≥", "≤", "≠", "<", ">", "%", "~", "→", "←", "↔")):
        return None
    if _UNIT_TOKEN_RE.search(s):
        return None

    prev_blank = idx == 0 or not lines[idx - 1].strip()
    next_blank = idx == len(lines) - 1 or not lines[idx + 1].strip()

    prev_ne = ""
    for j in range(idx - 1, -1, -1):
        if lines[j].strip():
            prev_ne = lines[j].strip()
            break

    next_ne = ""
    for j in range(idx + 1, len(lines)):
        if lines[j].strip():
            next_ne = lines[j].strip()
            break

    if not prev_blank and prev_ne:
        if prev_ne.endswith((",", ";", ":", "-", "(")) or not prev_ne.endswith((".", "!", "?", ")")):
            return None
    if not next_blank and next_ne:
        if next_ne[0].islower() or next_ne[0] in (",", ";", ")", "]"):
            return None

    if _STRUCT_HEADING_RE.match(s):
        return s.rstrip(":").strip()

    if s.endswith(":"):
        return None

    num_m = _NUM_HEADING_RE.match(s)
    if num_m:
        title_part = num_m.group(2).strip()
        words = title_part.split()
        if len(words) > 10:
            return None
        if not prev_blank and prev_ne and _NUMBERED_ITEM_RE.match(prev_ne):
            return None
        if not next_blank and next_ne and _NUMBERED_ITEM_RE.match(next_ne):
            return None
        if next_ne and _NUMBERED_ITEM_RE.match(next_ne):
            return None
        return s

    roman_m = _ROMAN_HEADING_RE.match(s)
    if roman_m and (prev_blank or idx == 0):
        if len(roman_m.group(2).split()) <= 10:
            return s

    alpha_chars = [ch for ch in s if ch.isalpha()]
    words = s.split()
    if len(alpha_chars) >= 5 and all(ch.isupper() for ch in alpha_chars):
        if (prev_blank or idx == 0) and 2 <= len(words) <= 10:
            if next_blank or (next_ne and len(next_ne) >= 20 and not _LIST_OR_BRACKET_START_RE.match(next_ne)):
                return s
        return None

    if prev_blank and next_blank and 2 <= len(words) <= 9 and len(s) <= 75:
        content_words = [w.strip("()[]\"'") for w in words]
        sig_words = [w for w in content_words if w and w.lower() not in _PT_STOPWORDS]
        if len(sig_words) >= 2 and all(w[0].isupper() for w in sig_words if w[0].isalpha()):
            return s

    return None


def _split_oversized_unit(unit: str, limit: int) -> list[str]:
    if len(unit) <= limit:
        return [unit]
    out: list[str] = []
    lines = [ln.strip() for ln in unit.splitlines() if ln.strip()]
    if len(lines) > 1:
        buf: list[str] = []
        buf_len = 0
        for ln in lines:
            extra = len(ln) + (1 if buf else 0)
            if buf and buf_len + extra > limit:
                out.append("\n".join(buf))
                buf, buf_len = [ln], len(ln)
            elif len(ln) > limit:
                if buf:
                    out.append("\n".join(buf))
                    buf, buf_len = [], 0
                out.extend(_split_oversized_unit(ln, limit))
            else:
                buf.append(ln)
                buf_len += extra
        if buf:
            out.append("\n".join(buf))
        return out

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", unit) if s.strip()]
    if len(sentences) > 1:
        buf = []
        buf_len = 0
        for sent in sentences:
            extra = len(sent) + (1 if buf else 0)
            if buf and buf_len + extra > limit:
                out.append(" ".join(buf))
                buf, buf_len = [sent], len(sent)
            elif len(sent) > limit:
                if buf:
                    out.append(" ".join(buf))
                    buf, buf_len = [], 0
                out.extend(_split_oversized_unit(sent, limit))
            else:
                buf.append(sent)
                buf_len += extra
        if buf:
            out.append(" ".join(buf))
        return out

    remaining = unit
    while len(remaining) > limit:
        cut = remaining.rfind(" ", 0, limit)
        if cut <= limit // 3:
            cut = limit
        out.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        out.append(remaining)
    return out


def _tail_overlap(prev_text: str, target_chars: int) -> str:
    if target_chars <= 0 or not prev_text:
        return ""
    if len(prev_text) <= target_chars:
        return prev_text.strip()
    raw = prev_text[-target_chars:]
    m = re.search(r"\s+", raw)
    if m and m.end() < len(raw) - 40:
        return raw[m.end() :].strip()
    return raw.strip()


def _split_section_with_overlap(
    title: str,
    body: str,
    *,
    soft_min: int,
    soft_max: int,
    hard_max: int,
    overlap_chars: int,
) -> list[dict[str, Any]]:
    if len(body) <= hard_max:
        return [{"title": title, "text": body, "chars": len(body)}]

    max_core = max(120, soft_max - overlap_chars) if overlap_chars > 0 else soft_max
    raw_paras = [p.strip() for p in re.split(r"\n{2,}", body) if p.strip()]
    units: list[str] = []
    for p in raw_paras:
        units.extend(_split_oversized_unit(p, max_core))

    n_parts = max(2, math.ceil(len(body) / max(1, max_core)))
    part_target = min(max_core, max(soft_min, math.ceil(len(body) / n_parts)))

    parts_raw: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for idx_u, unit in enumerate(units):
        extra = len(unit) + (2 if buf else 0)
        if buf and (buf_len + extra > hard_max - overlap_chars or (buf_len >= soft_min and buf_len + extra > part_target)):
            remaining_chars = sum(len(u) + 2 for u in units[idx_u:])
            if remaining_chars <= max(0, hard_max - overlap_chars - buf_len) and remaining_chars < max(400, soft_min // 3):
                buf.append(unit)
                buf_len += extra
                continue
            parts_raw.append("\n\n".join(buf))
            buf, buf_len = [unit], len(unit)
        else:
            buf.append(unit)
            buf_len += extra
    if buf:
        parts_raw.append("\n\n".join(buf))

    total_parts = len(parts_raw)
    out: list[dict[str, Any]] = []
    for i, part_body in enumerate(parts_raw):
        if i > 0 and overlap_chars > 0:
            allowed_ov = min(overlap_chars, max(0, hard_max - len(part_body) - 2))
            ov = _tail_overlap(parts_raw[i - 1], allowed_ov)
            full_text = f"{ov}\n\n{part_body}".strip() if ov else part_body
        else:
            full_text = part_body
        label = f"{title} (parte {i + 1}/{total_parts})" if total_parts > 1 else title
        out.append({"title": label, "text": full_text, "chars": len(full_text)})
    return out


def chunk_text_by_headings(
    text: str,
    *,
    max_chars: int = 5500,
    min_chars: int = 3500,
    hard_max_chars: int = 6000,
    overlap_chars: int = 250,
) -> list[dict[str, Any]]:
    """Divide texto longo por seções reais do documento entre 3.500 e 5.500 chars (teto 6.000) com sobreposição."""
    clean = (text or "").strip()
    if not clean:
        return []

    if max_chars >= 3500:
        eff_hard_max = hard_max_chars
        eff_soft_max = min(5500, eff_hard_max)
        eff_soft_min = min(min_chars, eff_soft_max)
        eff_overlap = max(0, overlap_chars)
    elif max_chars >= 1000:
        eff_hard_max = max_chars
        eff_soft_max = max_chars
        eff_soft_min = int(max_chars * 0.65)
        eff_overlap = min(max(0, overlap_chars), max_chars // 10)
    else:
        eff_hard_max = max(100, max_chars)
        eff_soft_max = eff_hard_max
        eff_soft_min = int(eff_hard_max * 0.5)
        eff_overlap = 0

    lines = clean.splitlines()
    sections: list[tuple[str, str]] = []
    current_title = "Introdução"
    current_lines: list[str] = []

    for idx, line in enumerate(lines):
        heading = _is_real_heading(lines, idx)
        if heading:
            body_prev = "\n".join(current_lines).strip()
            if body_prev:
                sections.append((current_title, body_prev))
                current_lines = []
            elif current_title != "Introdução" and not current_lines:
                pass
            current_title = heading
            current_lines = [heading]
        else:
            current_lines.append(line)

    tail_body = "\n".join(current_lines).strip()
    if tail_body:
        sections.append((current_title, tail_body))

    if not sections:
        sections = [("Introdução", clean)]

    # Agrupa seções pequenas adjacentes para manter chunks na faixa 3.500-5.500 chars sem perder títulos reais
    grouped: list[tuple[str, str]] = []
    grp_titles: list[str] = []
    grp_bodies: list[str] = []
    grp_len = 0

    for title, body in sections:
        if grp_bodies and (grp_len >= eff_soft_min or grp_len + 2 + len(body) > eff_soft_max):
            grouped.append((" · ".join(dict.fromkeys(grp_titles)), "\n\n".join(grp_bodies)))
            grp_titles, grp_bodies, grp_len = [], [], 0
        if len(body) > eff_soft_max:
            if grp_bodies:
                grouped.append((" · ".join(dict.fromkeys(grp_titles)), "\n\n".join(grp_bodies)))
                grp_titles, grp_bodies, grp_len = [], [], 0
            grouped.append((title, body))
        else:
            grp_titles.append(title)
            grp_bodies.append(body)
            grp_len += len(body) + (2 if len(grp_bodies) > 1 else 0)

    if grp_bodies:
        grouped.append((" · ".join(dict.fromkeys(grp_titles)), "\n\n".join(grp_bodies)))

    # Se o último grupo ficou muito curto (< 1200) e cabe no grupo anterior respeitando teto rígido, absorve
    if len(grouped) >= 2 and len(grouped[-1][1]) < min(1200, eff_soft_min // 2):
        prev_t, prev_b = grouped[-2]
        last_t, last_b = grouped[-1]
        if len(prev_b) + 2 + len(last_b) <= eff_hard_max:
            combined_t = " · ".join(dict.fromkeys([t for t in (prev_t, last_t) if t]))
            grouped[-2] = (combined_t, f"{prev_b}\n\n{last_b}")
            grouped.pop()

    chunks: list[dict[str, Any]] = []
    for title, body in grouped:
        parts = _split_section_with_overlap(
            title,
            body,
            soft_min=eff_soft_min,
            soft_max=eff_soft_max,
            hard_max=eff_hard_max,
            overlap_chars=eff_overlap,
        )
        for p in parts:
            chunks.append({"index": len(chunks), "title": p["title"], "text": p["text"], "chars": p["chars"]})

    return chunks

