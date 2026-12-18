"""Guardrails determinísticos (Fase 1: preservação de vinheta clínica na Frente)."""
from __future__ import annotations

import re

from backend.core.text_tools import html_to_text

_NUMBER_RE = re.compile(r"(?<![A-Za-zÀ-ÿ])\d+(?:[.,]\d+)?(?![A-Za-zÀ-ÿ])")
_LIST_MARKER_RE = re.compile(r"(<li\b|^\s*[•\-*]\s+)", re.IGNORECASE | re.MULTILINE)
_USER_FRONT_EDIT_RE = re.compile(
    r"\b(encurt\w*\s+a\s+frente|resum\w*\s+a\s+frente|alter\w*\s+a\s+frente|"
    r"mud\w*\s+a\s+frente|reescrev\w*\s+a\s+frente|troc\w*\s+a\s+pergunta)\b",
    re.IGNORECASE,
)


def is_clinical_vignette_front(front_html: str) -> bool:
    """Identifica frente com caso clínico / dados vitais que não deve ser truncada pela IA."""
    plain = html_to_text(front_html or "").strip()
    if not plain:
        return False
    has_list = bool(_LIST_MARKER_RE.search(front_html or ""))
    num_count = len(_NUMBER_RE.findall(plain))
    return len(plain) > 120 or has_list or num_count >= 2


def protect_clinical_front(
    original_front: str,
    generated_front: str,
    user_instruction: str = "",
) -> tuple[str, bool]:
    """Trava dura em Python: preserva a Frente clínica salvo ordem explícita do aluno."""
    if not original_front or not original_front.strip():
        return generated_front, False
    if _USER_FRONT_EDIT_RE.search(user_instruction or ""):
        return generated_front, False
    if is_clinical_vignette_front(original_front):
        orig_len = len(html_to_text(original_front).strip())
        gen_len = len(html_to_text(generated_front or "").strip())
        # Só interfere se a IA encurtou/apagou parte relevante da vinheta (< 85% do tamanho)
        if gen_len < int(orig_len * 0.85):
            return original_front, True
    return generated_front, False
