"""Cálculos determinísticos de progresso, acurácia e agendamento de revisões."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any

from backend.core.text_tools import html_to_text

GRANDES_AREAS: list[str] = [
    "Clínica Médica",
    "Cirurgia Geral",
    "Ginecologia e Obstetrícia",
    "Pediatria",
    "Medicina Preventiva",
]

_INTERVALS_LOW = [1, 3, 7, 14, 30]
_INTERVALS_MID = [3, 7, 15, 30, 60]
_INTERVALS_HIGH = [7, 21, 45, 90, 120]


def accuracy_pct(acertos: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round((max(0, acertos) / total) * 100.0, 1)


def next_review_interval_days(acc_pct: float, review_count: int = 0) -> int:
    """Define o próximo intervalo (em dias) por faixa de acerto e número de revisões feitas."""
    step = max(0, int(review_count))
    if acc_pct < 60.0:
        table = _INTERVALS_LOW
    elif acc_pct < 80.0:
        table = _INTERVALS_MID
    else:
        table = _INTERVALS_HIGH
    return table[min(step, len(table) - 1)]


def next_review_date(acc_pct: float, review_count: int = 0, *, base_date: date | None = None) -> str:
    ref = base_date or date.today()
    return (ref + timedelta(days=next_review_interval_days(acc_pct, review_count))).isoformat()


def get_due_items(items: list[dict[str, Any]], *, today: date | None = None, date_key: str = "proxima_revisao") -> list[dict[str, Any]]:
    ref_iso = (today or date.today()).isoformat()
    due = []
    for item in items:
        dt = str(item.get(date_key, "")).strip()
        if dt and dt <= ref_iso:
            due.append(item)
    due.sort(key=lambda x: str(x.get(date_key, "")))
    return due


def compute_acervo_stats(cards: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(cards)
    if total == 0:
        return {"total": 0, "unique_tags": 0, "avg_chars": 0, "without_tags": 0, "top_tags": []}

    tag_counter: Counter[str] = Counter()
    total_chars = 0
    without_tags = 0
    for card in cards:
        f_len = len(html_to_text(str(card.get("frente", ""))))
        v_len = len(html_to_text(str(card.get("verso", ""))))
        total_chars += f_len + v_len
        tags = card.get("tags") or []
        if not tags:
            without_tags += 1
        for t in tags:
            tag_counter[str(t)] += 1

    return {
        "total": total,
        "unique_tags": len(tag_counter),
        "avg_chars": round(total_chars / total),
        "without_tags": without_tags,
        "top_tags": tag_counter.most_common(12),
    }


def compute_study_summary(estudos: dict[str, Any], *, today: date | None = None) -> dict[str, Any]:
    aulas = estudos.get("progresso_aulas") or []
    listas = estudos.get("listas_questoes") or []
    erros = estudos.get("erros") or []
    simulados = estudos.get("simulados") or []

    total_q = sum(int(x.get("total", 0) or 0) for x in listas)
    acertos_q = sum(int(x.get("acertos", 0) or 0) for x in listas)

    by_area: dict[str, dict[str, Any]] = {
        area: {"aulas": 0, "aulas_concluidas": 0, "questoes": 0, "acertos": 0, "erros_abertos": 0}
        for area in GRANDES_AREAS
    }
    for a in aulas:
        bucket = by_area.setdefault(
            str(a.get("area", "Geral")),
            {"aulas": 0, "aulas_concluidas": 0, "questoes": 0, "acertos": 0, "erros_abertos": 0},
        )
        bucket["aulas"] += 1
        if a.get("concluida"):
            bucket["aulas_concluidas"] += 1
    for l in listas:
        bucket = by_area.setdefault(
            str(l.get("area", "Geral")),
            {"aulas": 0, "aulas_concluidas": 0, "questoes": 0, "acertos": 0, "erros_abertos": 0},
        )
        bucket["questoes"] += int(l.get("total", 0) or 0)
        bucket["acertos"] += int(l.get("acertos", 0) or 0)
    for e in erros:
        if e.get("resolvido"):
            continue
        bucket = by_area.setdefault(
            str(e.get("area", "Geral")),
            {"aulas": 0, "aulas_concluidas": 0, "questoes": 0, "acertos": 0, "erros_abertos": 0},
        )
        bucket["erros_abertos"] += 1

    for bucket in by_area.values():
        bucket["acuracia"] = accuracy_pct(bucket["acertos"], bucket["questoes"])

    due_aulas = get_due_items(aulas, today=today)
    due_erros = get_due_items([e for e in erros if not e.get("resolvido")], today=today)

    return {
        "aulas_total": len(aulas),
        "aulas_concluidas": sum(1 for a in aulas if a.get("concluida")),
        "questoes_total": total_q,
        "questoes_acertos": acertos_q,
        "acuracia_geral": accuracy_pct(acertos_q, total_q),
        "erros_abertos": sum(1 for e in erros if not e.get("resolvido")),
        "simulados_total": len(simulados),
        "revisoes_vencidas": len(due_aulas) + len(due_erros),
        "due_aulas": due_aulas,
        "due_erros": due_erros,
        "by_area": by_area,
    }
