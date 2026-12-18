"""Guardrails determinísticos: preserva dados clínicos essenciais sem impedir reformulação estratégica."""
from __future__ import annotations

import re

from backend.core.text_tools import html_to_text

_NUMBER_RE = re.compile(r"(?<![A-Za-zÀ-ÿ])\d+(?:[.,]\d+)?(?![A-Za-zÀ-ÿ])")
_LIST_MARKER_RE = re.compile(r"(<li\b|^\s*[•\-*]\s+)", re.IGNORECASE | re.MULTILINE)
_USER_FRONT_EDIT_RE = re.compile(
    r"\b(encurt\w*|resum\w*|alter\w*|mud\w*|reescrev\w*|reformul\w*|troc\w*)\s+(?:a\s+)?(?:frente|pergunta)\b",
    re.IGNORECASE,
)


def is_clinical_vignette_front(front_html: str) -> bool:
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
    """
    Só restaura a frente original se for uma vinheta clínica e a IA tiver
    apagado os números/dados essenciais (PA, FC, FR, BE, idade, doses).
    Se a IA reformular a pergunta mantendo os dados, a nova frente é aceita.
    """
    if not original_front or not original_front.strip():
        return generated_front, False
    if _USER_FRONT_EDIT_RE.search(user_instruction or ""):
        return generated_front, False
    if not is_clinical_vignette_front(original_front):
        return generated_front, False

    orig_plain = html_to_text(original_front).strip()
    gen_plain = html_to_text(generated_front or "").strip()
    if not gen_plain:
        return original_front, True

    orig_nums = {n.replace(",", ".") for n in _NUMBER_RE.findall(orig_plain)}
    gen_nums = {n.replace(",", ".") for n in _NUMBER_RE.findall(gen_plain)}

    # Se havia >= 2 números na vinheta e a IA perdeu mais da metade, restaura a original
    if len(orig_nums) >= 2 and len(orig_nums & gen_nums) < (len(orig_nums) * 0.5):
        return original_front, True

    return generated_front, False
