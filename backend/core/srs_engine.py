"""Motor SM-2 server-side (alinhado ao preset padrão do AnkiDroid) e rollover diário."""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
from typing import Any

STUDY_TZ = timezone(timedelta(hours=-3))
STUDY_ROLLOVER_HOUR = 4


def current_study_day(now: datetime | None = None) -> str:
    ref = now.astimezone(STUDY_TZ) if now is not None else datetime.now(STUDY_TZ)
    return (ref - timedelta(hours=STUDY_ROLLOVER_HOUR)).date().isoformat()


def add_days(day_str: str, days: int) -> str:
    return (date.fromisoformat(day_str) + timedelta(days=int(days))).isoformat()


def days_between(start_day: str, end_day: str) -> int:
    return (date.fromisoformat(end_day) - date.fromisoformat(start_day)).days


def _is_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize_factor(raw_factor: Any, raw_ease: Any = None) -> int:
    val = _to_float(raw_factor, 0.0)
    if val <= 0:
        val = _to_float(raw_ease, 0.0)
    if val <= 0:
        return 2500
    scaled = round(val * 1000) if val <= 10 else round(val)
    return max(1300, min(5000, scaled))


def normalize_deck_config(raw_cfg: Any) -> dict[str, Any]:
    """Normaliza deck_config aceitando tanto chaves do Anki/apkg quanto chaves legadas do site."""
    cfg = raw_cfg if isinstance(raw_cfg, dict) else {}

    raw_delays = cfg.get("delays")
    delays = (
        [float(x) for x in raw_delays if isinstance(x, (int, float)) and float(x) > 0]
        if isinstance(raw_delays, list)
        else []
    )
    if not delays:
        delays = [1.0, 10.0]

    raw_lapse_delays = cfg.get("lapse_delays")
    lapse_delays = (
        [float(x) for x in raw_lapse_delays if isinstance(x, (int, float)) and float(x) > 0]
        if isinstance(raw_lapse_delays, list)
        else []
    )
    if not lapse_delays:
        lapse_delays = [10.0]

    grad_ivl = max(
        1,
        _to_int(
            cfg.get("graduating_ivl") if cfg.get("graduating_ivl") is not None else cfg.get("graduating_interval"),
            1,
        ),
    )
    easy_ivl = max(
        grad_ivl + 1,
        _to_int(
            cfg.get("easy_ivl") if cfg.get("easy_ivl") is not None else cfg.get("easy_interval"),
            4,
        ),
    )
    hard_factor = max(0.5, _to_float(cfg.get("hard_factor"), 1.2))
    easy_bonus = max(1.0, _to_float(cfg.get("easy_bonus"), 1.3))
    interval_modifier = max(0.1, _to_float(cfg.get("interval_modifier"), 1.0))
    lapse_mult = max(
        0.0,
        _to_float(
            cfg.get("lapse_mult") if cfg.get("lapse_mult") is not None else cfg.get("new_interval"),
            0.0,
        ),
    )
    lapse_min_int = max(
        1,
        _to_int(
            cfg.get("lapse_min_int") if cfg.get("lapse_min_int") is not None else cfg.get("min_interval"),
            1,
        ),
    )
    max_interval = max(
        1,
        _to_int(
            cfg.get("max_interval") if cfg.get("max_interval") is not None else cfg.get("max_ivl"),
            36500,
        ),
    )
    leech_threshold = max(1, _to_int(cfg.get("leech_threshold"), 8))

    raw_easy_days = cfg.get("easy_days")
    easy_days: list[float] | None = None
    if isinstance(raw_easy_days, list) and len(raw_easy_days) == 7:
        try:
            easy_days = [max(0.0, min(1.0, float(x))) for x in raw_easy_days]
        except (TypeError, ValueError):
            easy_days = None

    return {
        "delays": delays,
        "lapse_delays": lapse_delays,
        "graduating_ivl": grad_ivl,
        "easy_ivl": easy_ivl,
        "hard_factor": hard_factor,
        "easy_bonus": easy_bonus,
        "interval_modifier": interval_modifier,
        "lapse_mult": lapse_mult,
        "lapse_min_int": lapse_min_int,
        "max_interval": max_interval,
        "leech_threshold": leech_threshold,
        "easy_days": easy_days,
    }


def _format_num_pt(val: float) -> str:
    text = f"{val:.1f}"
    if text.endswith(".0"):
        text = text[:-2]
    return text.replace(".", ",")


def format_step_minutes(minutes: float) -> str:
    m = max(1.0, float(minutes))
    if m >= 1440.0:
        return format_pt_interval(max(1, round(m / 1440.0)))
    if m >= 60.0:
        return f"{_format_num_pt(m / 60.0)}h"
    return f"{int(round(m))}min"


def format_pt_interval(days: int, *, ease: int = 3, is_learning: bool = False) -> str:
    if days <= 0 or (is_learning and ease == 1):
        return "10min"
    if days == 1:
        return "1 dia"
    if days < 30:
        return f"{days} dias"
    if days < 365:
        return f"{_format_num_pt(days / 30.0)} meses"
    return f"{_format_num_pt(days / 365.0)} anos"


def _classify_stage(card_or_state: dict[str, Any]) -> str:
    """Classifica fielmente o estágio Anki (new / learning / relearning / review).

    No SQLite/AnkiConnect real do Anki:
    - Reaprendizagem intradia tem `type=3, queue=1` (e day-learn tem `queue=3`).
    - Estados legados do site podem ter `type=2, queue=3`.
    """
    queue = _to_int(card_or_state.get("queue"), -1)
    typ = _to_int(card_or_state.get("type"), -1)
    raw_ivl = card_or_state.get("ivl") if card_or_state.get("ivl") is not None else card_or_state.get("interval")
    ivl = max(0, _to_int(raw_ivl, 0))
    lapses = max(0, _to_int(card_or_state.get("lapses"), 0))

    if typ == 3:
        return "relearning"
    if queue == 3 and typ != 1:
        return "relearning"
    if typ == 1 or queue == 1:
        return "learning"
    if queue == 0 or (typ == 0 and queue not in (1, 2, 3)):
        return "new"
    if queue == 2 or typ == 2:
        if ivl <= 0:
            return "relearning" if lapses > 0 else "learning"
        return "review"
    return "new"


def _infer_learning_step(card_or_state: dict[str, Any], stage: str, steps: list[float]) -> int:
    if stage == "new" or not steps:
        return 0
    max_idx = len(steps) - 1
    if card_or_state.get("step") is not None:
        return max(0, min(max_idx, _to_int(card_or_state.get("step"), 0)))
    raw_left = _to_int(card_or_state.get("left"), 0)
    if raw_left > 0:
        rem_today = (raw_left % 1000 or raw_left // 1000) if raw_left >= 1000 else raw_left
        return max(0, min(max_idx, len(steps) - rem_today))
    if stage == "learning" and len(steps) >= 2:
        return 1 if _to_int(card_or_state.get("reps"), 0) >= 1 else 0
    return 0


def _hard_step_minutes(steps: list[float], cur_idx: int) -> float:
    if not steps:
        return 6.0
    if cur_idx == 0 and len(steps) >= 2:
        return round((steps[0] + steps[1]) / 2.0)
    if len(steps) == 1:
        return round(steps[0] * 1.5)
    return steps[min(cur_idx, len(steps) - 1)]


def _apply_easy_days(
    days: int,
    review_day: str | None,
    easy_days: list[float] | None,
    *,
    min_ivl: int = 3,
    max_ivl: int = 36500,
) -> int:
    """Desloca intervalos >= 3 dias para fora de Dias de Descanso (ex.: Domingo = Mínimo)."""
    if not easy_days or len(easy_days) != 7 or days < 3 or not review_day or not _is_iso_date(review_day):
        return days
    base = date.fromisoformat(review_day)
    target = base + timedelta(days=days)
    if easy_days[target.weekday()] > 0.05:
        return days

    low = max(min_ivl, days - 2)
    high = min(max_ivl, days + 2)
    best_days = days
    best_score = easy_days[target.weekday()]
    for delta in (1, -1, 2, -2):
        cand = days + delta
        if cand < low or cand > high:
            continue
        w = easy_days[(base + timedelta(days=cand)).weekday()]
        if w > best_score:
            best_score = w
            best_days = cand
            if w >= 0.9:
                break
    return best_days


def compute_sm2_intervals(
    card_or_state: dict[str, Any],
    *,
    review_day: str | None = None,
) -> dict[int, int]:
    """Retorna o intervalo em DIAS para cada botão (0 = permanece em etapa de minutos hoje)."""
    stage = _classify_stage(card_or_state)
    raw_ivl = card_or_state.get("ivl") if card_or_state.get("ivl") is not None else card_or_state.get("interval")
    ivl = max(0, _to_int(raw_ivl, 0))
    factor = normalize_factor(card_or_state.get("factor"), card_or_state.get("ease"))
    overdue = max(0, _to_int(card_or_state.get("overdue_days"), 0))
    cfg = normalize_deck_config(card_or_state.get("deck_config"))
    max_ivl = cfg["max_interval"]
    easy_days = cfg["easy_days"]

    if stage in ("new", "learning"):
        steps = cfg["delays"]
        step = 0 if stage == "new" else _infer_learning_step(card_or_state, stage, steps)
        again_days = min(max_ivl, max(1, round(steps[0] / 1440.0))) if steps[0] >= 1440.0 else 0
        hard_min = _hard_step_minutes(steps, step)
        hard_days = min(max_ivl, max(1, round(hard_min / 1440.0))) if hard_min >= 1440.0 else 0
        if step + 1 < len(steps):
            nxt = steps[step + 1]
            good_days = min(max_ivl, max(1, round(nxt / 1440.0))) if nxt >= 1440.0 else 0
        else:
            good_days = min(max_ivl, cfg["graduating_ivl"])
        easy_ivl = min(max_ivl, max(cfg["graduating_ivl"] + 1, cfg["easy_ivl"]))
        if easy_days and review_day:
            if good_days >= 3:
                good_days = _apply_easy_days(good_days, review_day, easy_days, min_ivl=3, max_ivl=max_ivl)
            easy_ivl = _apply_easy_days(
                easy_ivl, review_day, easy_days, min_ivl=max(3, good_days + 1), max_ivl=max_ivl
            )
        return {1: again_days, 2: hard_days, 3: good_days, 4: easy_ivl}

    if stage == "relearning":
        steps = cfg["lapse_delays"]
        step = _infer_learning_step(card_or_state, stage, steps)
        again_days = min(max_ivl, max(1, round(steps[0] / 1440.0))) if steps[0] >= 1440.0 else 0
        hard_min = _hard_step_minutes(steps, step)
        hard_days = min(max_ivl, max(1, round(hard_min / 1440.0))) if hard_min >= 1440.0 else 0
        grad_days = min(max_ivl, max(cfg["lapse_min_int"], ivl) if ivl > 0 else cfg["lapse_min_int"])
        if step + 1 < len(steps):
            nxt = steps[step + 1]
            good_days = min(max_ivl, max(1, round(nxt / 1440.0))) if nxt >= 1440.0 else 0
        else:
            good_days = grad_days
        # Regra exata do Anki SM-2 v3 em reaprendizagem: Fácil = intervalo de graduação + 1 dia
        easy_ivl = min(max_ivl, grad_days + 1)
        if easy_days and review_day:
            if good_days >= 3:
                good_days = _apply_easy_days(good_days, review_day, easy_days, min_ivl=3, max_ivl=max_ivl)
            if easy_ivl >= 3:
                easy_ivl = _apply_easy_days(
                    easy_ivl, review_day, easy_days, min_ivl=max(3, good_days + 1), max_ivl=max_ivl
                )
        return {1: again_days, 2: hard_days, 3: good_days, 4: easy_ivl}

    ef = factor / 1000.0
    interval_mod = cfg["interval_modifier"]
    hard_days = min(max_ivl, max(ivl + 1, round(ivl * cfg["hard_factor"] * interval_mod)))
    good_days = min(max_ivl, max(hard_days + 1, round((ivl + overdue / 2.0) * ef * interval_mod)))
    easy_ivl = min(max_ivl, max(good_days + 1, round((ivl + overdue) * ef * cfg["easy_bonus"] * interval_mod)))

    if easy_days and review_day:
        hard_days = _apply_easy_days(hard_days, review_day, easy_days, min_ivl=max(3, ivl + 1), max_ivl=max_ivl)
        good_days = _apply_easy_days(good_days, review_day, easy_days, min_ivl=max(3, hard_days + 1), max_ivl=max_ivl)
        easy_ivl = _apply_easy_days(easy_ivl, review_day, easy_days, min_ivl=max(3, good_days + 1), max_ivl=max_ivl)

    return {1: 0, 2: hard_days, 3: good_days, 4: easy_ivl}


def build_next_reviews_labels(
    card_or_state: dict[str, Any],
    *,
    review_day: str | None = None,
) -> list[str]:
    stage = _classify_stage(card_or_state)
    cfg = normalize_deck_config(card_or_state.get("deck_config"))
    intervals = compute_sm2_intervals(card_or_state, review_day=review_day)

    if stage in ("new", "learning"):
        steps = cfg["delays"]
        step = 0 if stage == "new" else _infer_learning_step(card_or_state, stage, steps)
        again_lbl = format_pt_interval(intervals[1], ease=1) if intervals[1] > 0 else format_step_minutes(steps[0])
        hard_lbl = (
            format_pt_interval(intervals[2], ease=2)
            if intervals[2] > 0
            else format_step_minutes(_hard_step_minutes(steps, step))
        )
        if intervals[3] > 0:
            good_lbl = format_pt_interval(intervals[3], ease=3)
        elif step + 1 < len(steps):
            good_lbl = format_step_minutes(steps[step + 1])
        else:
            good_lbl = format_pt_interval(cfg["graduating_ivl"], ease=3)
        easy_lbl = format_pt_interval(intervals[4], ease=4)
        return [again_lbl, hard_lbl, good_lbl, easy_lbl]

    if stage == "relearning":
        steps = cfg["lapse_delays"]
        step = _infer_learning_step(card_or_state, stage, steps)
        again_lbl = format_pt_interval(intervals[1], ease=1) if intervals[1] > 0 else format_step_minutes(steps[0])
        hard_lbl = (
            format_pt_interval(intervals[2], ease=2)
            if intervals[2] > 0
            else format_step_minutes(_hard_step_minutes(steps, step))
        )
        if intervals[3] > 0:
            good_lbl = format_pt_interval(intervals[3], ease=3)
        elif step + 1 < len(steps):
            good_lbl = format_step_minutes(steps[step + 1])
        else:
            good_lbl = format_pt_interval(cfg["lapse_min_int"], ease=3)
        easy_lbl = format_pt_interval(intervals[4], ease=4)
        return [again_lbl, hard_lbl, good_lbl, easy_lbl]

    lapse_first = cfg["lapse_delays"][0] if cfg["lapse_delays"] else 10.0
    return [
        format_step_minutes(lapse_first),
        format_pt_interval(intervals[2], ease=2),
        format_pt_interval(intervals[3], ease=3),
        format_pt_interval(intervals[4], ease=4),
    ]


def _strip_prev(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(state, dict):
        return None
    return {k: copy.deepcopy(v) for k, v in state.items() if k != "prev"}


def compute_agenda_anchor_due(agenda: dict[str, Any] | None) -> int | None:
    if not isinstance(agenda, dict):
        return None
    explicit = agenda.get("anchor_due")
    if explicit is not None:
        val = _to_int(explicit, -1)
        if val >= 0:
            return val
    anchor_due: int | None = None
    for c in agenda.get("cards") or []:
        if not isinstance(c, dict):
            continue
        if _to_int(c.get("queue"), 0) == 2 and c.get("due") is not None:
            due_val = _to_int(c.get("due"), -1)
            if due_val >= 0 and (anchor_due is None or due_val > anchor_due):
                anchor_due = due_val
    return anchor_due


def compute_overdue_days(
    base_card: dict[str, Any] | None,
    current_state: dict[str, Any] | None,
    agenda: dict[str, Any] | None,
    review_day: str,
) -> int:
    """Calcula o atraso real em dias de um card de revisão para o SM-2 do Anki."""
    clean_day = review_day if _is_iso_date(review_day) else current_study_day()
    if isinstance(current_state, dict):
        if _classify_stage(current_state) != "review":
            return 0
        due_date = str(current_state.get("due_date") or "").strip()
        if _is_iso_date(due_date):
            return max(0, days_between(due_date, clean_day))
        return 0

    if not isinstance(base_card, dict) or _classify_stage(base_card) != "review":
        return 0
    if base_card.get("overdue_days") is not None:
        return max(0, _to_int(base_card.get("overdue_days"), 0))
    if base_card.get("due") is None or not isinstance(agenda, dict):
        return 0
    base_agenda_data = str(agenda.get("agenda_data") or "").strip()
    anchor_due = compute_agenda_anchor_due(agenda)
    if not _is_iso_date(base_agenda_data) or anchor_due is None:
        return 0
    due_val = _to_int(base_card.get("due"), -1)
    if due_val < 0:
        return 0
    today_due = anchor_due + max(0, days_between(base_agenda_data, clean_day))
    return max(0, today_due - due_val)


def compute_answer_step_key(
    base_card: dict[str, Any] | None,
    current_state: dict[str, Any] | None,
) -> str:
    """Identificador estável da etapa antes da resposta para deduplicar só cliques duplicados no mesmo passo."""
    src: dict[str, Any] = {}
    if isinstance(base_card, dict):
        src.update(base_card)
    if isinstance(current_state, dict):
        src.update(current_state)
    stage = _classify_stage(src)
    cfg = normalize_deck_config(src.get("deck_config"))
    if stage == "new":
        return "new:0"
    if stage == "learning":
        return f"learn:{_infer_learning_step(src, stage, cfg['delays'])}"
    if stage == "relearning":
        return f"relearn:{_infer_learning_step(src, stage, cfg['lapse_delays'])}"
    return "review"


def apply_sm2_answer(
    base_card: dict[str, Any] | None,
    current_state: dict[str, Any] | None,
    *,
    ease: int,
    review_day: str,
    keep_prev: bool = True,
    overdue_days: int = 0,
) -> dict[str, Any]:
    clean_day = review_day if _is_iso_date(review_day) else current_study_day()
    has_meta = isinstance(current_state, dict) or isinstance(base_card, dict)
    src: dict[str, Any] = {}
    if isinstance(base_card, dict):
        src.update(base_card)
    if isinstance(current_state, dict):
        src.update(current_state)

    stage = _classify_stage(src)
    raw_ivl = src.get("ivl") if src.get("ivl") is not None else src.get("interval")
    ivl = max(0, _to_int(raw_ivl, 0))
    factor = normalize_factor(src.get("factor"), src.get("ease"))
    reps = max(0, _to_int(src.get("reps"), 0))
    lapses = max(0, _to_int(src.get("lapses"), 0))
    cfg = normalize_deck_config(src.get("deck_config"))
    active_steps = cfg["lapse_delays"] if stage == "relearning" else cfg["delays"]
    step = _infer_learning_step(src, stage, active_steps)
    eff_overdue = max(0, overdue_days, _to_int(src.get("overdue_days"), 0)) if stage == "review" else 0
    is_pure_review = stage == "review"

    lapse_mult = cfg["lapse_mult"]
    min_ivl = cfg["lapse_min_int"]
    max_ivl = cfg["max_interval"]
    leech_threshold = cfg["leech_threshold"]

    intervals = compute_sm2_intervals(
        {
            **src,
            "ivl": ivl,
            "factor": factor,
            "step": step,
            "overdue_days": eff_overdue,
        },
        review_day=clean_day,
    )
    clamped_ease = max(1, min(4, int(ease)))
    new_step = 0
    new_left = 0
    is_leech = False

    if clamped_ease == 1:
        if is_pure_review:
            new_ivl = min(max_ivl, max(min_ivl, round(ivl * lapse_mult * cfg["interval_modifier"]))) if ivl > 0 else min_ivl
            new_factor = max(1300, factor - 200)
            new_lapses = lapses + 1
            new_queue = 1
            new_type = 3
            new_left = len(cfg["lapse_delays"])
            half_thresh = max(1, leech_threshold // 2)
            if new_lapses >= leech_threshold and (new_lapses == leech_threshold or (new_lapses - leech_threshold) % half_thresh == 0):
                is_leech = True
        elif stage == "relearning":
            new_ivl = max(min_ivl, ivl)
            new_factor = factor
            new_lapses = lapses
            new_queue = 1
            new_type = 3
            new_left = len(cfg["lapse_delays"])
        else:
            new_ivl = 0
            new_factor = factor
            new_lapses = lapses
            new_queue = 1
            new_type = 1
            new_left = len(cfg["delays"])
        new_step = 0
        due_date = clean_day
    elif intervals[clamped_ease] <= 0:
        # Permanece em etapa de minutos hoje (ex.: Novo + Difícil/Bom na 1ª etapa, ou Reaprendizagem + Difícil 15min)
        if stage == "relearning":
            new_ivl = max(min_ivl, ivl)
            new_queue = 1
            new_type = 3
            new_step = min(len(cfg["lapse_delays"]) - 1, step + 1) if clamped_ease == 3 else step
            new_left = max(1, len(cfg["lapse_delays"]) - new_step)
        else:
            new_ivl = 0
            new_queue = 1
            new_type = 1
            new_step = min(len(cfg["delays"]) - 1, step + 1) if clamped_ease == 3 else step
            new_left = max(1, len(cfg["delays"]) - new_step)
        new_factor = factor
        new_lapses = lapses
        due_date = clean_day
    else:
        new_ivl = max(1, min(max_ivl, intervals[clamped_ease]))
        delta = -150 if clamped_ease == 2 else (150 if clamped_ease == 4 else 0)
        new_factor = max(1300, min(5000, factor + delta)) if is_pure_review else factor
        new_lapses = lapses
        new_queue = 2
        new_type = 2
        new_step = 0
        new_left = 0
        due_date = add_days(clean_day, new_ivl)

    next_state: dict[str, Any] = {
        "ivl": new_ivl,
        "factor": new_factor,
        "reps": reps + 1,
        "lapses": new_lapses,
        "queue": new_queue,
        "type": new_type,
        "step": new_step,
        "left": new_left,
        "due_date": due_date,
        "last_date": clean_day,
        "last_ease": clamped_ease,
    }
    if is_leech:
        next_state["leech"] = True
    if not has_meta:
        next_state["no_meta"] = True
    elif isinstance(current_state, dict) and current_state.get("no_meta"):
        next_state["no_meta"] = True

    if keep_prev:
        next_state["prev"] = _strip_prev(current_state)
    return next_state


def dedup_pending_answers(respostas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplica cliques repetidos no mesmo passo sem destruir transições reais de etapas (ex.: 1m -> 10m -> 1d)."""
    kept_indices: set[int] = set()
    legacy_groups: dict[tuple[int, str], list[tuple[int, dict[str, Any]]]] = {}
    step_groups: dict[tuple[int, str, str], list[tuple[int, dict[str, Any]]]] = {}

    for idx, item in enumerate(respostas):
        if not isinstance(item, dict):
            continue
        cid = _to_int(item.get("card_id"), 0)
        if cid <= 0:
            kept_indices.add(idx)
            continue
        day = str(item.get("data") or "").strip()
        step_key = str(item.get("step_key") or "").strip()
        if step_key:
            step_groups.setdefault((cid, day, step_key), []).append((idx, item))
        else:
            legacy_groups.setdefault((cid, day), []).append((idx, item))

    def _keep_group(grp: list[tuple[int, dict[str, Any]]]) -> None:
        last_pass: tuple[int, dict[str, Any]] | None = None
        last_lapse_before_pass: tuple[int, dict[str, Any]] | None = None
        last_lapse: tuple[int, dict[str, Any]] | None = None
        for idx, item in grp:
            ease = _to_int(item.get("ease"), 3)
            if ease == 1:
                last_lapse = (idx, item)
            else:
                if last_lapse is not None:
                    last_lapse_before_pass = last_lapse
                last_pass = (idx, item)
        if last_pass is not None:
            if last_lapse_before_pass is not None:
                kept_indices.add(last_lapse_before_pass[0])
            kept_indices.add(last_pass[0])
            if last_lapse is not None and last_lapse[0] > last_pass[0]:
                kept_indices.add(last_lapse[0])
        elif last_lapse is not None:
            kept_indices.add(last_lapse[0])

    for grp in legacy_groups.values():
        _keep_group(grp)
    for grp in step_groups.values():
        _keep_group(grp)

    return [respostas[i] for i in range(len(respostas)) if i in kept_indices]


def seed_unmigrated_srs(
    srs_state: dict[str, Any] | None,
    respostas: list[dict[str, Any]] | None,
    cards_by_id: dict[int, dict[str, Any]] | None,
    *,
    fallback_day: str | None = None,
    agenda: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out = copy.deepcopy(srs_state) if isinstance(srs_state, dict) else {}
    if not respostas:
        return out
    deduped = dedup_pending_answers(respostas)
    by_cid: dict[int, list[dict[str, Any]]] = {}
    for item in deduped:
        if not isinstance(item, dict):
            continue
        cid = _to_int(item.get("card_id"), 0)
        if cid <= 0 or str(cid) in out:
            continue
        by_cid.setdefault(cid, []).append(item)

    lookup = cards_by_id or {}
    default_day = fallback_day or current_study_day()
    for cid, entries in by_cid.items():
        latest_day = max(str(e.get("data") or "").strip() for e in entries)
        day_entries = [e for e in entries if str(e.get("data") or "").strip() == latest_day]
        use_day = latest_day if _is_iso_date(latest_day) else default_day
        base = lookup.get(cid)
        st: dict[str, Any] | None = None
        for entry in day_entries:
            ov = compute_overdue_days(base, st, agenda, use_day)
            st = apply_sm2_answer(
                base,
                st,
                ease=_to_int(entry.get("ease"), 3),
                review_day=use_day,
                keep_prev=False,
                overdue_days=ov,
            )
        if st is not None:
            out[str(cid)] = st
    return out


def build_effective_agenda(
    agenda: dict[str, Any],
    queue: dict[str, Any],
    acervo: list[dict[str, Any]] | None = None,
    *,
    study_day: str | None = None,
) -> dict[str, Any]:
    day = study_day if (study_day and _is_iso_date(study_day)) else current_study_day()
    base_agenda_data = str(agenda.get("agenda_data") or "").strip()
    raw_cards = [c for c in (agenda.get("cards") or []) if isinstance(c, dict)]

    agenda_by_id: dict[int, dict[str, Any]] = {}
    seen_ids: set[int] = set()
    for c in raw_cards:
        cid = _to_int(c.get("card_id"), 0)
        if cid > 0:
            agenda_by_id[cid] = c
            seen_ids.add(cid)
    anchor_due = compute_agenda_anchor_due(agenda)

    acervo_by_id: dict[int, dict[str, Any]] = {}
    for c in acervo or []:
        if not isinstance(c, dict):
            continue
        cid = _to_int(c.get("card_id"), 0)
        if cid > 0 and cid not in acervo_by_id:
            acervo_by_id[cid] = c

    all_cards_by_id = {**acervo_by_id, **agenda_by_id}
    pending_respostas = queue.get("respostas_pendentes") if isinstance(queue.get("respostas_pendentes"), list) else []
    pending_cids: set[int] = {
        _to_int(r.get("card_id"), 0)
        for r in pending_respostas
        if isinstance(r, dict) and _to_int(r.get("card_id"), 0) > 0
    }
    effective_srs = seed_unmigrated_srs(
        queue.get("srs_state") if isinstance(queue.get("srs_state"), dict) else {},
        pending_respostas,
        all_cards_by_id,
        fallback_day=day,
        agenda=agenda,
    )

    candidates = list(raw_cards)
    added_count = 0
    today_due: int | None = None
    if _is_iso_date(base_agenda_data) and anchor_due is not None:
        today_due = anchor_due + max(0, days_between(base_agenda_data, day))

    def _is_card_suspended_effective(card_obj: dict[str, Any]) -> bool:
        if "suspended" in card_obj and card_obj["suspended"] is not None:
            return bool(card_obj["suspended"])
        return _to_int(card_obj.get("queue"), 0) == -1

    def _effective_queue_for_rollover(card_obj: dict[str, Any]) -> int:
        q_val = _to_int(card_obj.get("queue"), 0)
        if q_val != -1:
            return q_val
        t_val = _to_int(card_obj.get("type"), -1)
        if t_val == 0:
            return 0
        if t_val in (1, 3):
            return 1
        if t_val == 2:
            return 2
        raw_ivl = card_obj.get("ivl") if card_obj.get("ivl") is not None else card_obj.get("interval")
        return 2 if _to_int(raw_ivl, 0) > 0 else 0

    # Rollover automático a partir dos cards reais (com card_id) do acervo
    if _is_iso_date(base_agenda_data) and base_agenda_data < day and anchor_due is not None and acervo_by_id:
        cutoff_due = anchor_due + days_between(base_agenda_data, day)
        new_candidates_by_deck: dict[str, list[dict[str, Any]]] = {}
        for cid, c in acervo_by_id.items():
            if cid in seen_ids or _is_card_suspended_effective(c):
                continue
            c_queue = _effective_queue_for_rollover(c)
            if c_queue == 2 and c.get("due") is not None:
                due_val = _to_int(c.get("due"), -1)
                if anchor_due < due_val <= cutoff_due:
                    candidates.append(c)
                    seen_ids.add(cid)
                    added_count += 1
            elif c_queue == 0 and _to_int(c.get("type"), 0) == 0:
                deck_key = str(c.get("deck") or "").strip() or "Sem baralho"
                new_candidates_by_deck.setdefault(deck_key, []).append(c)

        # Completa novos do acervo quando a agenda congelada ficou com poucos novos por baralho
        existing_new_by_deck: dict[str, int] = {}
        for c in candidates:
            cid_c = _to_int(c.get("card_id"), 0)
            if cid_c > 0 and str(cid_c) in effective_srs:
                continue
            if _to_int(c.get("type"), 0) == 0 and _effective_queue_for_rollover(c) == 0:
                dk = str(c.get("deck") or "").strip() or "Sem baralho"
                existing_new_by_deck[dk] = existing_new_by_deck.get(dk, 0) + 1
        for dk, pool in new_candidates_by_deck.items():
            have = existing_new_by_deck.get(dk, 0)
            need = max(0, 30 - have)
            if need <= 0:
                continue
            pool.sort(key=lambda item: _to_int(item.get("due"), 0))
            for item in pool[:need]:
                cid_item = _to_int(item.get("card_id"), 0)
                if cid_item > 0 and cid_item not in seen_ids:
                    candidates.append(item)
                    seen_ids.add(cid_item)
                    added_count += 1

    # Reinsere cards do SRS oficial que já venceram hoje (ex.: ivl=1 ou Errei) mesmo fora da agenda congelada
    if acervo_by_id and effective_srs:
        for cid_str, st in effective_srs.items():
            if not isinstance(st, dict):
                continue
            due_date = str(st.get("due_date") or "").strip()
            if not due_date or due_date > day:
                continue
            cid = _to_int(cid_str, 0)
            if cid <= 0 or cid in seen_ids:
                continue
            c = acervo_by_id.get(cid)
            if c is None or _is_card_suspended_effective(c):
                continue
            candidates.append(c)
            seen_ids.add(cid)
            added_count += 1

    out_cards: list[dict[str, Any]] = []
    deferred_count = 0
    for c in candidates:
        cid = _to_int(c.get("card_id"), 0)
        st = effective_srs.get(str(cid)) if cid > 0 else None
        if isinstance(st, dict):
            st_reps = _to_int(st.get("reps"), 0)
            c_reps = _to_int(c.get("reps"), 0)
            st_last_date = str(st.get("last_date") or "").strip()
            synced_agenda_fresh = (
                cid not in pending_cids
                and _is_iso_date(base_agenda_data)
                and _is_iso_date(st_last_date)
                and base_agenda_data >= st_last_date
                and c_reps >= st_reps
            )
            desktop_wins = not st.get("no_meta") and (c_reps > st_reps or synced_agenda_fresh)
            if not desktop_wins:
                due_date = str(st.get("due_date") or "").strip()
                if due_date and due_date > day:
                    deferred_count += 1
                    continue
                merged = dict(c)
                merged["ivl"] = _to_int(st.get("ivl"), 0)
                merged["interval"] = merged["ivl"]
                merged["factor"] = normalize_factor(st.get("factor"))
                merged["reps"] = st_reps
                merged["lapses"] = _to_int(st.get("lapses"), 0)
                merged["queue"] = _to_int(st.get("queue"), 2)
                merged["type"] = _to_int(st.get("type"), 2)
                merged["step"] = _to_int(st.get("step"), 0)
                if st.get("left") is not None:
                    merged["left"] = _to_int(st.get("left"), 0)
                if _classify_stage(merged) == "review" and _is_iso_date(due_date):
                    merged["overdue_days"] = max(0, days_between(due_date, day))
                merged["next_reviews"] = build_next_reviews_labels(merged, review_day=day)
                out_cards.append(merged)
                continue

        merged = dict(c)
        if _classify_stage(merged) == "review" and today_due is not None and merged.get("due") is not None:
            due_val = _to_int(merged.get("due"), today_due)
            if due_val >= 0:
                merged["overdue_days"] = max(0, today_due - due_val)
        # Preserva next_reviews reais vindos do AnkiConnect quando a agenda é de hoje e o card não foi alterado no site
        existing_nr = merged.get("next_reviews")
        keep_native_nr = (
            isinstance(existing_nr, list)
            and len(existing_nr) == 4
            and all(isinstance(x, str) and x.strip() for x in existing_nr)
            and base_agenda_data == day
        )
        if not keep_native_nr:
            merged["next_reviews"] = build_next_reviews_labels(merged, review_day=day)
        out_cards.append(merged)

    answered_today_ids: set[int] = set()
    for r in pending_respostas:
        if not isinstance(r, dict):
            continue
        if str(r.get("data") or "").strip() == day:
            rcid = _to_int(r.get("card_id"), 0)
            if rcid > 0:
                answered_today_ids.add(rcid)

    today_done_by_deck: dict[str, dict[str, int]] = {}
    for cid, st in effective_srs.items():
        if not isinstance(st, dict):
            continue
        cid_int = _to_int(cid, 0)
        reviewed_day = str(
            st.get("last_review") or st.get("last_review_date") or st.get("review_day") or st.get("last_date") or ""
        ).strip()
        if reviewed_day != day and cid_int not in answered_today_ids:
            continue

        base_card = all_cards_by_id.get(cid_int) or {}
        deck_name = str(base_card.get("deck") or "").strip() or "Sem baralho"
        b_type = _to_int(base_card.get("type"), -1)
        b_queue = _to_int(base_card.get("queue"), -1)
        was_new = b_type == 0 or b_queue == 0
        was_learning = (not was_new) and (b_type in (1, 3) or b_queue in (1, 3))

        nxt = str(st.get("due_date") or st.get("next_review") or "").strip()
        finished_today = bool(nxt and nxt > day)
        if not finished_today and not was_new:
            continue

        bucket = today_done_by_deck.setdefault(
            deck_name, {"new": 0, "review": 0, "learning": 0, "total": 0}
        )
        if was_new:
            bucket["new"] += 1
        elif was_learning:
            bucket["learning"] += 1
        else:
            bucket["review"] += 1
        if finished_today:
            bucket["total"] += 1

    return {
        "agenda_data": base_agenda_data or day,
        "agenda_idx": _to_int(agenda.get("agenda_idx"), 0),
        "anchor_due": anchor_due,
        "cards": out_cards,
        "effective_date": day,
        "srs_deferred_count": deferred_count,
        "srs_added_count": added_count,
        "today_done_by_deck": today_done_by_deck,
    }
