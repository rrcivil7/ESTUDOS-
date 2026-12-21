"""Motor SM-2 server-side e rollover diário para tornar o site a central oficial."""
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
    return max(1300, min(4000, scaled))


def _format_num_pt(val: float) -> str:
    text = f"{val:.1f}"
    if text.endswith(".0"):
        text = text[:-2]
    return text.replace(".", ",")


def format_pt_interval(days: int, *, ease: int = 3, is_learning: bool = False) -> str:
    if days <= 0 or (is_learning and ease == 1):
        return "<10min"
    if days == 1:
        return "1 dia"
    if days < 30:
        return f"{days} dias"
    if days < 365:
        return f"{_format_num_pt(days / 30.0)} meses"
    return f"{_format_num_pt(days / 365.0)} anos"


def compute_sm2_intervals(card_or_state: dict[str, Any]) -> dict[int, int]:
    queue = _to_int(card_or_state.get("queue"), 0)
    raw_ivl = card_or_state.get("ivl") if card_or_state.get("ivl") is not None else card_or_state.get("interval")
    ivl = max(0, _to_int(raw_ivl, 0))
    factor = normalize_factor(card_or_state.get("factor"), card_or_state.get("ease"))
    cfg = card_or_state.get("deck_config") if isinstance(card_or_state.get("deck_config"), dict) else {}
    hard_factor = max(1.0, _to_float(cfg.get("hard_factor"), 1.2))
    interval_mod = max(0.1, _to_float(cfg.get("interval_modifier"), 1.0))
    easy_bonus = max(1.0, _to_float(cfg.get("easy_bonus"), 1.3))

    if queue in (0, 1, 3) or ivl <= 0:
        if queue == 3 and ivl > 0:
            good_days = max(1, ivl)
            hard_days = max(1, min(good_days, round(good_days * 0.5))) if good_days > 1 else 1
            easy_days = max(good_days + 1, round(good_days * easy_bonus * interval_mod))
            return {1: 0, 2: hard_days, 3: good_days, 4: easy_days}
        return {1: 0, 2: 1, 3: 1, 4: 4}

    ef = factor / 1000.0
    hard_days = max(ivl + 1, round(ivl * hard_factor * interval_mod))
    good_days = max(hard_days + 1, round(ivl * ef * interval_mod))
    easy_days = max(good_days + 1, round(ivl * ef * easy_bonus * interval_mod))
    return {1: 0, 2: hard_days, 3: good_days, 4: easy_days}


def build_next_reviews_labels(card_or_state: dict[str, Any]) -> list[str]:
    queue = _to_int(card_or_state.get("queue"), 0)
    raw_ivl = card_or_state.get("ivl") if card_or_state.get("ivl") is not None else card_or_state.get("interval")
    ivl = max(0, _to_int(raw_ivl, 0))
    is_learning = queue in (0, 1, 3)
    intervals = compute_sm2_intervals(card_or_state)
    hard_label = "15min" if (queue == 3 and ivl <= 1) else format_pt_interval(intervals[2], ease=2, is_learning=is_learning)
    return [
        format_pt_interval(intervals[1], ease=1, is_learning=True),
        hard_label,
        format_pt_interval(intervals[3], ease=3, is_learning=is_learning),
        format_pt_interval(intervals[4], ease=4, is_learning=is_learning),
    ]


def _strip_prev(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(state, dict):
        return None
    return {k: copy.deepcopy(v) for k, v in state.items() if k != "prev"}


def apply_sm2_answer(
    base_card: dict[str, Any] | None,
    current_state: dict[str, Any] | None,
    *,
    ease: int,
    review_day: str,
    keep_prev: bool = True,
) -> dict[str, Any]:
    clean_day = review_day if _is_iso_date(review_day) else current_study_day()
    has_meta = isinstance(current_state, dict) or isinstance(base_card, dict)
    src: dict[str, Any] = {}
    if isinstance(base_card, dict):
        src.update(base_card)
    if isinstance(current_state, dict):
        src.update(current_state)

    queue = _to_int(src.get("queue"), 0)
    typ = _to_int(src.get("type"), 0)
    raw_ivl = src.get("ivl") if src.get("ivl") is not None else src.get("interval")
    ivl = max(0, _to_int(raw_ivl, 0))
    factor = normalize_factor(src.get("factor"), src.get("ease"))
    reps = max(0, _to_int(src.get("reps"), 0))
    lapses = max(0, _to_int(src.get("lapses"), 0))
    is_review = queue == 2 or typ == 2

    intervals = compute_sm2_intervals({**src, "queue": queue, "ivl": ivl, "factor": factor})
    clamped_ease = max(1, min(4, int(ease)))

    cfg = src.get("deck_config") if isinstance(src.get("deck_config"), dict) else {}
    new_ivl_mult = max(0.0, _to_float(cfg.get("new_interval"), 0.0))
    min_ivl = max(1, _to_int(cfg.get("min_interval"), 1))
    if clamped_ease == 1:
        new_ivl = max(min_ivl, round(ivl * new_ivl_mult)) if is_review and ivl > 0 else 0
        new_factor = max(1300, factor - 200) if is_review else factor
        new_lapses = lapses + 1 if is_review else lapses
        new_queue = 3 if is_review else 1
        new_type = 2 if is_review else 1
        due_date = clean_day
    else:
        new_ivl = max(1, intervals[clamped_ease])
        delta = -150 if clamped_ease == 2 else (150 if clamped_ease == 4 else 0)
        new_factor = max(1300, min(4000, factor + delta)) if is_review else factor
        new_lapses = lapses
        new_queue = 2
        new_type = 2
        due_date = add_days(clean_day, new_ivl)

    next_state: dict[str, Any] = {
        "ivl": new_ivl,
        "factor": new_factor,
        "reps": reps + 1,
        "lapses": new_lapses,
        "queue": new_queue,
        "type": new_type,
        "due_date": due_date,
        "last_date": clean_day,
        "last_ease": clamped_ease,
    }
    if not has_meta:
        next_state["no_meta"] = True
    elif isinstance(current_state, dict) and current_state.get("no_meta"):
        next_state["no_meta"] = True

    if keep_prev:
        next_state["prev"] = _strip_prev(current_state)
    return next_state


def dedup_pending_answers(respostas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mantém no máximo 1 lapse antes do acerto e 1 acerto final por (card_id, data)."""
    kept_indices: set[int] = set()
    groups: dict[tuple[int, str], list[tuple[int, dict[str, Any]]]] = {}

    for idx, item in enumerate(respostas):
        if not isinstance(item, dict):
            continue
        cid = _to_int(item.get("card_id"), 0)
        if cid <= 0:
            kept_indices.add(idx)
            continue
        day = str(item.get("data") or "").strip()
        groups.setdefault((cid, day), []).append((idx, item))

    for grp in groups.values():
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

    return [respostas[i] for i in range(len(respostas)) if i in kept_indices]


def seed_unmigrated_srs(
    srs_state: dict[str, Any] | None,
    respostas: list[dict[str, Any]] | None,
    cards_by_id: dict[int, dict[str, Any]] | None,
    *,
    fallback_day: str | None = None,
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
            st = apply_sm2_answer(base, st, ease=_to_int(entry.get("ease"), 3), review_day=use_day, keep_prev=False)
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
    anchor_due: int | None = None
    for c in raw_cards:
        cid = _to_int(c.get("card_id"), 0)
        if cid > 0:
            agenda_by_id[cid] = c
            seen_ids.add(cid)
        if _to_int(c.get("queue"), 0) == 2 and c.get("due") is not None:
            due_val = _to_int(c.get("due"), -1)
            if due_val >= 0 and (anchor_due is None or due_val > anchor_due):
                anchor_due = due_val

    acervo_by_id: dict[int, dict[str, Any]] = {}
    for c in acervo or []:
        if not isinstance(c, dict):
            continue
        cid = _to_int(c.get("card_id"), 0)
        if cid > 0 and cid not in acervo_by_id:
            acervo_by_id[cid] = c

    all_cards_by_id = {**acervo_by_id, **agenda_by_id}
    effective_srs = seed_unmigrated_srs(
        queue.get("srs_state") if isinstance(queue.get("srs_state"), dict) else {},
        queue.get("respostas_pendentes") if isinstance(queue.get("respostas_pendentes"), list) else [],
        all_cards_by_id,
        fallback_day=day,
    )

    candidates = list(raw_cards)
    added_count = 0

    # Rollover automático a partir dos cards reais (com card_id) do acervo
    if _is_iso_date(base_agenda_data) and base_agenda_data < day and anchor_due is not None and acervo_by_id:
        cutoff_due = anchor_due + days_between(base_agenda_data, day)
        for cid, c in acervo_by_id.items():
            if cid in seen_ids or c.get("suspended"):
                continue
            if _to_int(c.get("queue"), 0) != 2 or c.get("due") is None:
                continue
            due_val = _to_int(c.get("due"), -1)
            if anchor_due < due_val <= cutoff_due:
                candidates.append(c)
                seen_ids.add(cid)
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
            if c is None or c.get("suspended"):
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
            desktop_wins = (
                not st.get("no_meta")
                and _to_int(c.get("reps"), 0) > _to_int(st.get("reps"), 0)
            )
            if not desktop_wins:
                due_date = str(st.get("due_date") or "").strip()
                if due_date and due_date > day:
                    deferred_count += 1
                    continue
                merged = dict(c)
                merged["ivl"] = _to_int(st.get("ivl"), 0)
                merged["interval"] = merged["ivl"]
                merged["factor"] = normalize_factor(st.get("factor"))
                merged["reps"] = _to_int(st.get("reps"), 0)
                merged["lapses"] = _to_int(st.get("lapses"), 0)
                merged["queue"] = _to_int(st.get("queue"), 2)
                merged["type"] = _to_int(st.get("type"), 2)
                merged["next_reviews"] = build_next_reviews_labels(merged)
                out_cards.append(merged)
                continue
        out_cards.append(c)

    answered_today_ids: set[int] = set()
    for r in (queue.get("respostas_pendentes") or []):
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
            st.get("last_review") or st.get("last_review_date") or st.get("review_day") or ""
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
        "cards": out_cards,
        "effective_date": day,
        "srs_deferred_count": deferred_count,
        "srs_added_count": added_count,
        "today_done_by_deck": today_done_by_deck,
    }
