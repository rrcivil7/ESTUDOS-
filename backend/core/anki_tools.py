"""Camada determinística de flashcards: validação, renderização HTML, linter, FTS5 e deduplicação."""
from __future__ import annotations

from collections import Counter
import html
import re
import sqlite3
from typing import Any

from backend.core.text_tools import html_to_text, normalize_clinical_unicode, normalize_for_search, strip_accents

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
_CODE_RE = re.compile(r"`([^`]+)`")
_IMG_RE = re.compile(r"<img\b", re.IGNORECASE)
_CLOZE_OPEN_RE = re.compile(r"\{\{c(\d+)::")
_CLOZE_VALID_RE = re.compile(r"\{\{c[1-9]\d*::.*?\}\}", re.DOTALL)
_HTML_TOKEN_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*?(/?)>")
_VOID_TAGS = {"br", "hr", "img", "input", "meta", "link", "col", "area", "base", "source", "wbr"}


def sanitize_tag(tag: str) -> str:
    clean = strip_accents(str(tag or "")).strip()
    clean = re.sub(r"\s+", "_", clean)
    clean = re.sub(r"[^A-Za-z0-9_:\-/]", "", clean)
    clean = re.sub(r"_{2,}", "_", clean)
    return clean.strip("_:")


def sanitize_tags(tags: list[str] | str | None, default_tag: str = "") -> list[str]:
    if isinstance(tags, str):
        raw_list = re.split(r"[,;\s]+", tags)
    elif isinstance(tags, list):
        raw_list = [str(t) for t in tags]
    else:
        raw_list = []

    out: list[str] = []
    seen: set[str] = set()
    for item in raw_list:
        t = sanitize_tag(item)
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    if not out and default_tag:
        dt = sanitize_tag(default_tag)
        if dt:
            out.append(dt)
    return out


def _inline_md_to_safe_html(text: str) -> str:
    norm = normalize_clinical_unicode(text)
    escaped = html.escape(norm, quote=False)
    escaped = _CODE_RE.sub(
        r'<code style="background:#F1F5F9;padding:1px 4px;border-radius:4px;font-size:0.92em;">\1</code>',
        escaped,
    )
    escaped = _BOLD_RE.sub(r"<b>\1</b>", escaped)
    escaped = _ITALIC_RE.sub(r"<i>\1</i>", escaped)
    return escaped.replace("\n", "<br>")


def validate_cards_payload(payload: Any) -> tuple[bool, str]:
    """Valida JSON estruturado de flashcards retornado pela IA."""
    items = payload.get("cards") if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        return False, "Esperada lista não vazia em 'cards'."

    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            return False, f"Card #{idx} não é objeto JSON."
        frente = str(item.get("frente", "")).strip()
        resposta = str(item.get("resposta", item.get("verso", ""))).strip()
        if not frente:
            return False, f"Card #{idx} sem 'frente'."
        if not resposta:
            return False, f"Card #{idx} sem 'resposta'."
        pontos = item.get("pontos")
        if pontos is not None and not isinstance(pontos, list):
            return False, f"Card #{idx}: 'pontos' deve ser lista."
    return True, ""


def render_card_html(
    spec: dict[str, Any],
    *,
    default_tag: str = "",
    origem: str = "IA v2",
) -> dict[str, Any]:
    """Compila um objeto estruturado {frente, resposta, pontos, pegadinha, nota, tags} em HTML Anki."""
    frente_raw = str(spec.get("frente", "")).strip()
    resposta_raw = str(spec.get("resposta", spec.get("verso", ""))).strip()
    pontos_raw = [str(p).strip() for p in (spec.get("pontos") or []) if str(p).strip()]
    pegadinha_raw = str(spec.get("pegadinha", "")).strip()
    nota_raw = str(spec.get("nota", "")).strip()
    tags = sanitize_tags(spec.get("tags"), default_tag=default_tag)

    frente_html = (
        '<div style="font-family:system-ui,-apple-system,sans-serif;font-size:16px;'
        'line-height:1.45;text-align:left;">'
        f"{_inline_md_to_safe_html(frente_raw)}"
        "</div>"
    )

    parts = [
        '<div style="font-family:system-ui,-apple-system,sans-serif;font-size:15px;'
        'line-height:1.5;text-align:left;">',
        f'<div style="font-weight:600;margin-bottom:8px;">{_inline_md_to_safe_html(resposta_raw)}</div>',
    ]

    if pontos_raw:
        lis = "".join(
            f'<li style="margin:3px 0;">{_inline_md_to_safe_html(p)}</li>' for p in pontos_raw
        )
        parts.append(f'<ul style="margin:6px 0 8px 18px;padding:0;">{lis}</ul>')

    if nota_raw:
        parts.append(
            '<div style="margin-top:6px;font-size:0.93em;opacity:0.9;">'
            f"{_inline_md_to_safe_html(nota_raw)}"
            "</div>"
        )

    if pegadinha_raw:
        parts.append(
            '<div style="margin-top:8px;padding:8px 10px;border-left:3px solid #D97706;'
            'background:rgba(217,119,6,0.08);border-radius:4px;font-size:0.93em;">'
            f"<b>Pegadinha:</b> {_inline_md_to_safe_html(pegadinha_raw)}"
            "</div>"
        )

    parts.append("</div>")
    card: dict[str, Any] = {
        "frente": frente_html,
        "verso": "".join(parts),
        "tags": tags,
        "origem": origem,
    }
    if "note_id" in spec and spec["note_id"]:
        card["note_id"] = spec["note_id"]
    return card


def compile_cards_payload(
    payload: Any, *, default_tag: str = "", origem: str = "IA v2"
) -> list[dict[str, Any]]:
    items = payload.get("cards") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []
    return [render_card_html(it, default_tag=default_tag, origem=origem) for it in items if isinstance(it, dict)]


def has_broken_cloze(text: str) -> bool:
    if not text:
        return False
    opens = _CLOZE_OPEN_RE.findall(text)
    if any(int(num) <= 0 for num in opens):
        return True
    if "{{c" in text and text.count("{{") != text.count("}}"):
        return True
    valid_count = len(_CLOZE_VALID_RE.findall(text))
    return len(opens) != valid_count


def has_unbalanced_html(raw_html: str) -> bool:
    if not raw_html or "<" not in raw_html:
        return False
    stack: list[str] = []
    for closing, tag, self_closing in _HTML_TOKEN_RE.findall(raw_html):
        name = tag.lower()
        if self_closing or name in _VOID_TAGS:
            continue
        if not closing:
            stack.append(name)
        else:
            if not stack or stack[-1] != name:
                return True
            stack.pop()
    return bool(stack)


def lint_card(
    card: dict[str, Any],
    *,
    max_front: int = 220,
    max_back: int = 420,
    max_total: int = 580,
) -> dict[str, Any]:
    """Audita um card localmente sem IA e retorna códigos objetivos de problema."""
    f_html = str(card.get("frente", ""))
    v_html = str(card.get("verso", ""))
    f_txt = html_to_text(f_html)
    v_txt = html_to_text(v_html)
    tags = card.get("tags") or []
    has_img = bool(_IMG_RE.search(f_html) or _IMG_RE.search(v_html))
    is_cloze = bool(_CLOZE_OPEN_RE.search(f_txt) or _CLOZE_OPEN_RE.search(v_txt))

    issues: list[str] = []
    if not f_txt and not has_img:
        issues.append("EMPTY_FRONT")
    if not v_txt and not is_cloze and not has_img:
        issues.append("EMPTY_BACK")
    if len(f_txt) > max_front:
        issues.append("LONG_FRONT")
    if len(v_txt) > max_back:
        issues.append("LONG_BACK")
    if (len(f_txt) + len(v_txt)) > max_total:
        issues.append("LONG_TOTAL")
    if has_broken_cloze(f_txt) or has_broken_cloze(v_txt):
        issues.append("BROKEN_CLOZE")
    if has_unbalanced_html(f_html) or has_unbalanced_html(v_html):
        issues.append("UNBALANCED_HTML")
    if not tags:
        issues.append("NO_TAGS")

    severity = 0
    for code in issues:
        if code in ("EMPTY_FRONT", "EMPTY_BACK", "BROKEN_CLOZE"):
            severity += 3
        elif code in ("LONG_TOTAL", "UNBALANCED_HTML"):
            severity += 2
        else:
            severity += 1

    return {
        "issues": issues,
        "severity": severity,
        "front_len": len(f_txt),
        "back_len": len(v_txt),
        "total_len": len(f_txt) + len(v_txt),
        "has_image": has_img,
        "is_cloze": is_cloze,
    }


def lint_acervo(
    cards: list[dict[str, Any]],
    *,
    max_front: int = 220,
    max_back: int = 420,
    max_total: int = 580,
) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    flagged: list[tuple[int, dict[str, Any]]] = []
    seen_fronts: dict[str, int] = {}

    for idx, card in enumerate(cards):
        report = lint_card(card, max_front=max_front, max_back=max_back, max_total=max_total)
        norm_front = normalize_for_search(html_to_text(str(card.get("frente", ""))))
        if norm_front:
            if norm_front in seen_fronts:
                report["issues"].append("EXACT_DUPLICATE")
                report["severity"] += 3
                report["duplicate_of"] = seen_fronts[norm_front]
            else:
                seen_fronts[norm_front] = idx

        for code in report["issues"]:
            counts[code] += 1
        if report["issues"]:
            flagged.append((idx, report))

    flagged.sort(key=lambda item: (-item[1]["severity"], -item[1]["total_len"]))
    return {
        "total": len(cards),
        "flagged_count": len(flagged),
        "issue_counts": dict(counts),
        "flagged": flagged,
    }


def _trigrams(norm_text: str) -> set[str]:
    if len(norm_text) < 3:
        return {norm_text} if norm_text else set()
    padded = f" {norm_text} "
    return {padded[i : i + 3] for i in range(len(padded) - 2)}


def find_duplicates(
    cards: list[dict[str, Any]], *, threshold: float = 0.82, max_pairs: int = 100
) -> list[dict[str, Any]]:
    """Encontra pares de cards com frente muito semelhante usando índice invertido de trigramas."""
    norm_fronts: list[str] = []
    tri_sets: list[set[str]] = []
    inverted: dict[str, list[int]] = {}

    for idx, card in enumerate(cards):
        nf = normalize_for_search(html_to_text(str(card.get("frente", ""))))
        norm_fronts.append(nf)
        tris = _trigrams(nf)
        tri_sets.append(tris)
        if len(nf) < 12:
            continue
        for tg in tris:
            bucket = inverted.setdefault(tg, [])
            if len(bucket) <= 120:
                bucket.append(idx)

    results: list[dict[str, Any]] = []
    for i, tris_i in enumerate(tri_sets):
        if len(norm_fronts[i]) < 12 or not tris_i:
            continue
        overlap: Counter[int] = Counter()
        for tg in tris_i:
            for j in inverted.get(tg, ()):
                if j > i:
                    overlap[j] += 1
        for j, inter in overlap.items():
            tris_j = tri_sets[j]
            union = len(tris_i) + len(tris_j) - inter
            if union <= 0:
                continue
            sim = inter / union
            if sim >= threshold:
                results.append({"index_a": i, "index_b": j, "similarity": round(sim, 3)})

    results.sort(key=lambda r: -r["similarity"])
    return results[:max_pairs]


class AnkiSearchIndex:
    """Índice de busca rápida em memória (SQLite FTS5 com fallback linear seguro)."""

    def __init__(self, cards: list[dict[str, Any]]) -> None:
        self._cards = cards
        self._fts_enabled = False
        self._conn: sqlite3.Connection | None = None
        self._fallback_rows: list[tuple[int, str]] = []
        self._build()

    def _build(self) -> None:
        try:
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.execute(
                "CREATE VIRTUAL TABLE cards_fts USING fts5(front, back, tags, tokenize='unicode61')"
            )
            rows = []
            for idx, card in enumerate(self._cards):
                f_txt = normalize_for_search(html_to_text(str(card.get("frente", ""))))
                v_txt = normalize_for_search(html_to_text(str(card.get("verso", ""))))
                t_txt = normalize_for_search(" ".join(str(t) for t in (card.get("tags") or [])))
                rows.append((idx, f_txt, v_txt, t_txt))
            conn.executemany(
                "INSERT INTO cards_fts(rowid, front, back, tags) VALUES (?, ?, ?, ?)", rows
            )
            self._conn = conn
            self._fts_enabled = True
        except sqlite3.OperationalError:
            for idx, card in enumerate(self._cards):
                blob = normalize_for_search(
                    " ".join(
                        [
                            html_to_text(str(card.get("frente", ""))),
                            html_to_text(str(card.get("verso", ""))),
                            " ".join(str(t) for t in (card.get("tags") or [])),
                        ]
                    )
                )
                self._fallback_rows.append((idx, blob))

    @property
    def uses_fts5(self) -> bool:
        return self._fts_enabled

    def search(self, query: str, *, limit: int = 12) -> list[dict[str, Any]]:
        tokens = [t for t in normalize_for_search(query).split() if len(t) >= 2]
        if not tokens:
            return []

        if self._fts_enabled and self._conn is not None:
            and_expr = " AND ".join(f'"{t}"*' for t in tokens[:8])
            cur = self._conn.execute(
                "SELECT rowid FROM cards_fts WHERE cards_fts MATCH ? ORDER BY bm25(cards_fts, 3.0, 1.0, 2.0) LIMIT ?",
                (and_expr, limit),
            )
            ids = [r[0] for r in cur.fetchall()]
            if not ids and len(tokens) > 1:
                or_expr = " OR ".join(f'"{t}"*' for t in tokens[:8])
                cur = self._conn.execute(
                    "SELECT rowid FROM cards_fts WHERE cards_fts MATCH ? ORDER BY bm25(cards_fts, 3.0, 1.0, 2.0) LIMIT ?",
                    (or_expr, limit),
                )
                ids = [r[0] for r in cur.fetchall()]
            return [self._cards[i] for i in ids if 0 <= i < len(self._cards)]

        scored: list[tuple[int, int]] = []
        for idx, blob in self._fallback_rows:
            hits = sum(1 for t in tokens if t in blob)
            if hits:
                scored.append((hits, idx))
        scored.sort(key=lambda x: -x[0])
        return [self._cards[i] for _, i in scored[:limit]]

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
