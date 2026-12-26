"""Índice em memória de alta velocidade e busca inteligente por tema/tópico com IA para a Coleção Anki."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import logging
import re
import threading
import time
from typing import Any

from backend.core.ai_router import AIResponse, AIRouter, merge_usage_ledgers, router as default_router
from backend.core.storage import is_anki_placeholder_card, normalize_anki_tags, normalize_deck_path
from backend.core.text_tools import html_to_text, normalize_for_search

logger = logging.getLogger("estudos.collection_search")

_IMG_TAG_RE = re.compile(r"<img\b", re.IGNORECASE)
_STOPWORDS_PT = {
    "a", "as", "o", "os", "de", "da", "do", "das", "dos", "e", "em", "no", "na", "nos", "nas",
    "um", "uma", "uns", "umas", "para", "por", "com", "sem", "sobre", "entre", "que", "qual",
    "quais", "como", "quando", "onde", "card", "cards", "flashcard", "flashcards", "tema",
    "topico", "topicos", "todos", "todas", "tudo", "falam", "fala", "mostre", "buscar", "busca",
    "procurar", "quero", "ver", "meus", "minhas", "sobre", "doenca", "paciente", "pacientes",
}


def is_card_suspended_flag(card: dict[str, Any]) -> bool:
    if "suspended" in card and card["suspended"] is not None:
        return bool(card["suspended"])
    return card.get("queue") == -1


@dataclass
class CollectionEntry:
    index: int | None
    in_agenda: bool
    suspended: bool
    card: dict[str, Any]
    deck_norm: str
    tags_lower: list[str]
    front_plain: str
    back_plain: str
    front_len: int
    back_len: int
    total_len: int
    has_image: bool
    front_norm: str
    back_norm: str
    deck_norm_search: str
    tags_norm_search: str
    search_blob: str

    def to_api_item(self, *, ai_meta: dict[str, Any] | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "index": self.index,
            "in_agenda": self.in_agenda,
            "suspended": self.suspended,
            "front_len": self.front_len,
            "back_len": self.back_len,
            "total_len": self.total_len,
            "has_image": self.has_image,
            "front_preview": self.front_plain[:220],
            "back_preview": self.back_plain[:240],
            "card": self.card,
        }
        if ai_meta:
            out["ai_score"] = ai_meta.get("score")
            out["ai_topic"] = ai_meta.get("topic", "")
            out["ai_reason"] = ai_meta.get("reason", "")
        return out


def _make_entry(card: dict[str, Any], *, index: int | None, in_agenda: bool) -> CollectionEntry:
    f_raw = str(card.get("frente") or "")
    v_raw = str(card.get("verso") or "")
    f_plain = html_to_text(f_raw)
    v_plain = html_to_text(v_raw)
    has_img = bool(_IMG_TAG_RE.search(f_raw) or _IMG_TAG_RE.search(v_raw))
    deck_norm = normalize_deck_path(card.get("deck") or "")
    raw_tags = card.get("tags")
    if isinstance(raw_tags, str):
        tags_list = normalize_anki_tags(raw_tags)
        card["tags"] = tags_list
    elif isinstance(raw_tags, list):
        tags_list = [str(t).strip() for t in raw_tags if isinstance(t, str) and t.strip()]
    else:
        tags_list = []
        card["tags"] = tags_list
    tags_lower = [t.lower() for t in tags_list]

    f_norm = normalize_for_search(f_plain)
    v_norm = normalize_for_search(v_plain)
    d_norm = normalize_for_search(deck_norm)
    t_norm = normalize_for_search(" ".join(tags_list))
    blob = f"{f_norm} {v_norm} {d_norm} {t_norm}".strip()

    return CollectionEntry(
        index=index,
        in_agenda=in_agenda,
        suspended=is_card_suspended_flag(card),
        card=card,
        deck_norm=deck_norm,
        tags_lower=tags_lower,
        front_plain=f_plain,
        back_plain=v_plain,
        front_len=len(f_plain),
        back_len=len(v_plain),
        total_len=len(f_plain) + len(v_plain),
        has_image=has_img,
        front_norm=f_norm,
        back_norm=v_norm,
        deck_norm_search=d_norm,
        tags_norm_search=t_norm,
        search_blob=blob,
    )


def _overlay_srs_on_card(
    card: dict[str, Any],
    srs_map: dict[str, Any] | None,
    pending_answer_cids: set[int] | None = None,
) -> None:
    if not srs_map or not card.get("card_id"):
        return
    try:
        cid_int = int(card["card_id"])
    except (TypeError, ValueError):
        return
    if pending_answer_cids is not None and cid_int not in pending_answer_cids:
        return
    st = srs_map.get(str(cid_int))
    if not isinstance(st, dict):
        return
    try:
        st_reps = int(st.get("reps") or 0)
        c_reps = int(card.get("reps") or 0)
    except (TypeError, ValueError):
        return
    if st_reps < c_reps and not st.get("no_meta"):
        return
    for k in ("ivl", "factor", "reps", "lapses", "type", "step", "due_date"):
        if st.get(k) is not None:
            card[k] = st[k]
    if st.get("ivl") is not None:
        card["interval"] = st["ivl"]
    # Nunca sobrescreve suspensão explícita com queue do SRS
    if not is_card_suspended_flag(card) and st.get("queue") is not None:
        card["queue"] = st["queue"]


class CollectionIndex:
    """Índice pré-computado da coleção inteira para filtros, contadores e ordenações em < 15ms."""

    def __init__(
        self,
        acervo: list[dict[str, Any]],
        agenda_cards: list[dict[str, Any]],
        *,
        srs_state: dict[str, Any] | None = None,
        pending_answer_cids: set[int] | None = None,
        version: int = 1,
    ) -> None:
        self.version = version
        self.built_at = time.monotonic()
        self.entries: list[CollectionEntry] = []

        ag_by_cid: dict[int, dict[str, Any]] = {}
        ag_by_nid: dict[int, dict[str, Any]] = {}
        for c in agenda_cards:
            if not isinstance(c, dict):
                continue
            if c.get("card_id"):
                try:
                    ag_by_cid[int(c["card_id"])] = c
                except (TypeError, ValueError):
                    pass
            if c.get("note_id"):
                try:
                    ag_by_nid.setdefault(int(c["note_id"]), c)
                except (TypeError, ValueError):
                    pass

        seen_cids: set[int] = set()
        seen_nids: set[int] = set()

        for idx, raw_card in enumerate(acervo):
            if not isinstance(raw_card, dict) or is_anki_placeholder_card(raw_card):
                continue
            card = dict(raw_card)
            cid = None
            nid = None
            try:
                cid = int(card["card_id"]) if card.get("card_id") else None
            except (TypeError, ValueError):
                cid = None
            try:
                nid = int(card["note_id"]) if card.get("note_id") else None
            except (TypeError, ValueError):
                nid = None

            ag_match = (ag_by_cid.get(cid) if cid else None) or (ag_by_nid.get(nid) if nid else None)
            if ag_match:
                for meta_key in (
                    "card_id", "note_id", "deck", "type", "queue", "due",
                    "ivl", "interval", "factor", "ease", "reps", "lapses",
                    "left", "deck_config", "next_reviews", "model",
                ):
                    if card.get(meta_key) is None and ag_match.get(meta_key) is not None:
                        card[meta_key] = ag_match[meta_key]
                if "suspended" not in card and "suspended" in ag_match:
                    card["suspended"] = bool(ag_match["suspended"])

            _overlay_srs_on_card(card, srs_state, pending_answer_cids)
            if cid:
                seen_cids.add(cid)
            if nid:
                seen_nids.add(nid)
            self.entries.append(_make_entry(card, index=idx, in_agenda=bool(ag_match)))

        for ag_card in agenda_cards:
            if not isinstance(ag_card, dict) or is_anki_placeholder_card(ag_card):
                continue
            cid = None
            nid = None
            try:
                cid = int(ag_card["card_id"]) if ag_card.get("card_id") else None
            except (TypeError, ValueError):
                cid = None
            try:
                nid = int(ag_card["note_id"]) if ag_card.get("note_id") else None
            except (TypeError, ValueError):
                nid = None
            if (cid and cid in seen_cids) or (not cid and nid and nid in seen_nids):
                continue
            card = dict(ag_card)
            _overlay_srs_on_card(card, srs_state, pending_answer_cids)
            self.entries.append(_make_entry(card, index=None, in_agenda=True))

        self.decks: list[str] = []
        self.deck_counts: dict[str, int] = {}
        self.tags: list[str] = []
        self.tag_counts: dict[str, int] = {}
        self.suspended_count: int = 0
        self.active_count: int = 0
        self._recompute_facets()

    def _recompute_facets(self) -> None:
        deck_counter: Counter[str] = Counter()
        tag_counter: Counter[str] = Counter()
        tag_display: dict[str, str] = {}
        suspended = 0

        for ent in self.entries:
            if ent.deck_norm:
                deck_counter[ent.deck_norm] += 1
            for t in ent.card.get("tags") or []:
                if isinstance(t, str) and t.strip():
                    clean_t = t.strip()
                    low = clean_t.lower()
                    tag_display.setdefault(low, clean_t)
                    tag_counter[tag_display[low]] += 1
            if ent.suspended:
                suspended += 1

        self.decks = sorted(deck_counter.keys())
        self.deck_counts = dict(deck_counter)
        self.tags = sorted(tag_counter.keys(), key=lambda s: s.lower())
        self.tag_counts = dict(tag_counter)
        self.suspended_count = suspended
        self.active_count = len(self.entries) - suspended

    def filter_entries(
        self,
        *,
        q: str = "",
        deck: str = "",
        tag: str = "",
        status: str = "all",
        quick_filter: str = "all",
    ) -> list[CollectionEntry]:
        norm_q = normalize_for_search(q)
        q_tokens = [tok for tok in norm_q.split() if tok]
        norm_deck_filter = normalize_deck_path(deck) if deck and deck.upper() != "ALL" else ""
        norm_tag_filter = tag.strip().lower() if tag else ""
        qf = (quick_filter or "all").strip().lower()

        filtered: list[CollectionEntry] = []
        for ent in self.entries:
            if status == "active" and ent.suspended:
                continue
            if status == "suspended" and not ent.suspended:
                continue
            if norm_deck_filter:
                if ent.deck_norm != norm_deck_filter and not ent.deck_norm.startswith(f"{norm_deck_filter}::"):
                    continue
            if norm_tag_filter:
                if not any(t == norm_tag_filter or t.startswith(f"{norm_tag_filter}::") for t in ent.tags_lower):
                    continue
            if qf and qf != "all":
                c = ent.card
                if qf == "lapses" and int(c.get("lapses") or 0) <= 0:
                    continue
                if qf == "new" and c.get("type") != 0:
                    continue
                if qf == "learning" and c.get("type") not in (1, 3):
                    continue
                if qf == "review" and c.get("type") != 2:
                    continue
                if qf == "long" and ent.total_len <= 500:
                    continue
                if qf == "with_image" and not ent.has_image:
                    continue
                if qf == "no_tags" and ent.tags_lower:
                    continue
            if q_tokens:
                blob = ent.search_blob
                if not all(tok in blob for tok in q_tokens):
                    continue
            filtered.append(ent)
        return filtered

    def query(
        self,
        *,
        q: str = "",
        deck: str = "",
        tag: str = "",
        status: str = "all",
        quick_filter: str = "all",
        sort_by: str = "default",
        sort_dir: str = "desc",
        limit: int = 80,
        offset: int = 0,
    ) -> dict[str, Any]:
        filtered = self.filter_entries(q=q, deck=deck, tag=tag, status=status, quick_filter=quick_filter)

        clean_sort_by = (sort_by or "default").strip().lower()
        is_asc = (sort_dir or "desc").strip().lower() == "asc"
        if clean_sort_by in ("ivl", "due", "lapses", "front_len", "back_len", "total_len"):
            with_vals: list[tuple[float, int, CollectionEntry]] = []
            without_vals: list[CollectionEntry] = []
            for idx_pos, ent in enumerate(filtered):
                c = ent.card
                val: float | None = None
                if clean_sort_by == "ivl":
                    raw = c.get("ivl") if c.get("ivl") is not None else c.get("interval")
                    val = float(raw) if raw is not None else None
                elif clean_sort_by == "due":
                    raw = c.get("due")
                    val = float(raw) if raw is not None else None
                elif clean_sort_by == "lapses":
                    raw = c.get("lapses")
                    val = float(raw) if raw is not None else None
                elif clean_sort_by == "front_len":
                    val = float(ent.front_len)
                elif clean_sort_by == "back_len":
                    val = float(ent.back_len)
                else:
                    val = float(ent.total_len)

                if val is None:
                    without_vals.append(ent)
                else:
                    with_vals.append((val, idx_pos, ent))
            with_vals.sort(key=lambda x: (x[0], x[1]) if is_asc else (-x[0], x[1]))
            filtered = [x[2] for x in with_vals] + without_vals

        sliced = filtered[offset : offset + limit]
        return {
            "total_collection": len(self.entries),
            "active_count": self.active_count,
            "suspended_count": self.suspended_count,
            "filtered_total": len(filtered),
            "returned": len(sliced),
            "has_more": (offset + len(sliced)) < len(filtered),
            "collection_version": self.version,
            "decks": list(self.decks),
            "deck_counts": dict(self.deck_counts),
            "tags": list(self.tags),
            "tag_counts": dict(self.tag_counts),
            "items": [ent.to_api_item() for ent in sliced],
        }


# --- Busca Inteligente com IA por Tema / Tópico ---

_AI_SEARCH_CACHE_LOCK = threading.RLock()
_AI_SEARCH_CACHE_TTL_S = 300.0
_AI_SEARCH_CACHE: dict[tuple[str, int, str, str, str, str, int, str], tuple[float, dict[str, Any]]] = {}


def clear_ai_search_cache() -> None:
    with _AI_SEARCH_CACHE_LOCK:
        _AI_SEARCH_CACHE.clear()


_EXPAND_SYSTEM = """Você é um bibliotecário médico especialista em provas de Residência Médica brasileira (MEDCURSO/ENARE/USP/SUS-SP).
Sua tarefa é transformar uma busca em linguagem natural sobre flashcards Anki em termos de busca de alta revocação para localizar TODOS os cards sobre o tema/tópico pedido.

Regras:
1. Inclua sinônimos clínicos em português, siglas médicas muito usadas em flashcards (ex: GNPE, PAC, TEP, IAMCSST, LES, DRC, HAS, DM2, ITU, MgSO4, ATLS, BAV, FA, TVP, HDA, DHEG, SOP, RN), fármacos-chave, critérios/escores e epônimos relacionados ao tema.
2. Mantenha os termos curtos (1 a 3 palavras) e sem pontuação desnecessária.
3. Escolha apenas tags e baralhos que REALMENTE existam nas listas fornecidas (ou deixe vazio se não houver correspondência clara).
4. Responda EXCLUSIVAMENTE em JSON válido com este schema:
{
  "intent_summary": "Frase curta (max 110 chars) confirmando o tema buscado",
  "exact_phrases": ["frase exata 1", "frase exata 2"],
  "terms": ["termo1", "sigla2", "droga3", "criterio4"],
  "boost_tags": ["TagExistente1"],
  "boost_decks": ["BaralhoExistente1"]
}"""


_RERANK_SYSTEM = """Você é um tutor especialista em Residência Médica selecionando flashcards de uma coleção pessoal.
Dado o pedido do aluno e uma lista numerada de candidatos [id], selecione APENAS os cards realmente pertinentes ao tema/tópico pedido, descarte falsos positivos e ordene do mais relevante para o menos relevante.

Regras:
1. Só inclua cand_id que EXISTAM na lista fornecida e sejam clinicamente pertinentes ao pedido.
2. Atribua um "topic" curto (2 a 4 palavras, ex: "Diagnóstico", "Tratamento / Dose", "Critérios", "Fisiopatologia", "Pegadinha de Prova") agrupando cards semelhantes sob o mesmo rótulo.
3. Escreva "reason" curtíssimo (max 90 chars) explicando por que o card entra na busca.
4. "score" de 0 a 100 (use >= 55 para cards relevantes).
5. Escreva "summary" (1 a 2 frases objetivas) resumindo o que foi encontrado na coleção do aluno para esse tema.
6. Responda EXCLUSIVAMENTE em JSON válido:
{
  "summary": "Resumo objetivo do que foi encontrado na coleção.",
  "topics": ["Subtópico 1", "Subtópico 2"],
  "matches": [
    {"cand_id": 0, "score": 95, "topic": "Subtópico 1", "reason": "Traz critérios diagnósticos e conduta inicial."}
  ]
}"""


_DEEP_SCAN_SYSTEM_PREFIX = """Você é um tutor especialista em Residência Médica fazendo uma VARREDURA COMPLETA no catálogo inteiro de flashcards pessoais do aluno.
Abaixo está o catálogo numerado [id] de TODOS os cards da coleção filtrada (formato: [id] Baralho #tags | Frente).

Regras estritas:
1. Varra o catálogo de ponta a ponta e selecione TODOS os cards clinicamente pertinentes ao pedido do aluno (até o limite solicitado), inclusive cards conceituais/indiretos que não repitam exatamente as palavras da pergunta.
2. NUNCA invente ou chute cand_id — só retorne IDs [id] que existam exatamente no catálogo abaixo.
3. Ordene do mais relevante para o menos relevante ("score" de 0 a 100, use >= 55 para relevantes).
4. Agrupe com "topic" curto (2 a 4 palavras, ex: "Diagnóstico", "Tratamento / Dose", "Contraindicações", "Critérios", "Pegadinha de Prova").
5. Escreva "reason" curtíssimo (max 90 chars) e "summary" objetivo (1 a 2 frases).
6. Responda EXCLUSIVAMENTE em JSON válido:
{
  "summary": "Resumo objetivo do que foi encontrado na varredura completa.",
  "topics": ["Subtópico 1", "Subtópico 2"],
  "matches": [
    {"cand_id": 0, "score": 95, "topic": "Subtópico 1", "reason": "Aborda diretamente a conduta pedida."}
  ]
}

CATÁLOGO COMPLETO DE CARDS:
"""


# Teto de segurança de ~185k tokens (~700k chars) para manter a Varredura Completa
# confortavelmente abaixo dos degraus de preço/precisão de 200k (Muse Ember) e 272k (GPT-6 Luna).
_DEEP_SCAN_MAX_CHARS = 700_000


def _build_deep_scan_catalog(pool: list[CollectionEntry]) -> tuple[str, int]:
    """Monta catálogo determinístico de 100% do pool (Frente + Tags + Baralho curto) para maximizar cache de prompt."""
    total = len(pool)
    if total == 0:
        return "", 0

    # Ajusta dinamicamente o tamanho da frente caso o acervo cresça muito (3.2k cards => ~160 chars/card ≈ 440k chars ≈ 110k tokens).
    budget_per_card = max(60, min(180, (_DEEP_SCAN_MAX_CHARS // max(1, total)) - 36))
    lines: list[str] = []
    acc_chars = 0
    included = 0
    for idx_pos, ent in enumerate(pool):
        deck_leaf = ent.deck_norm.split("::")[-1].strip()[:36] if ent.deck_norm else "Geral"
        tags_raw = [str(t).strip() for t in (ent.card.get("tags") or []) if str(t).strip()][:3]
        tags_str = (" " + " ".join(f"#{t[:20]}" for t in tags_raw)) if tags_raw else ""
        front_snip = ent.front_plain[:budget_per_card].replace("\n", " ").strip()
        if not front_snip:
            front_snip = ent.back_plain[:budget_per_card].replace("\n", " ").strip()
        line = f"[{idx_pos}] {deck_leaf}{tags_str} | {front_snip}"
        if acc_chars + len(line) + 1 > _DEEP_SCAN_MAX_CHARS and included > 0:
            break
        lines.append(line)
        acc_chars += len(line) + 1
        included += 1
    return "\n".join(lines), included


def _term_hits(term_norm: str, text_norm: str, short_patterns: dict[str, re.Pattern[str]]) -> bool:
    if not term_norm or not text_norm:
        return False
    if len(term_norm) <= 3:
        pat = short_patterns.get(term_norm)
        if pat is None:
            pat = re.compile(rf"(?:^|\b){re.escape(term_norm)}(?:\b|$)")
            short_patterns[term_norm] = pat
        return bool(pat.search(text_norm))
    return term_norm in text_norm


def _score_candidates(
    pool: list[CollectionEntry],
    *,
    raw_query: str,
    exact_phrases: list[str],
    expanded_terms: list[str],
    boost_tags: list[str],
    boost_decks: list[str],
    top_k: int = 55,
) -> list[tuple[float, CollectionEntry]]:
    norm_query = normalize_for_search(raw_query)
    orig_tokens = [
        t for t in norm_query.split()
        if len(t) >= 2 and t not in _STOPWORDS_PT
    ]
    if not orig_tokens:
        orig_tokens = [t for t in norm_query.split() if len(t) >= 2]

    norm_phrases = [
        normalize_for_search(p) for p in exact_phrases
        if isinstance(p, str) and len(normalize_for_search(p)) >= 4
    ]
    if len(norm_query) >= 4 and len(orig_tokens) >= 2 and norm_query not in norm_phrases:
        norm_phrases.insert(0, norm_query)

    seen_terms: set[str] = set(orig_tokens)
    clean_expanded: list[str] = []
    for raw_t in expanded_terms:
        nt = normalize_for_search(str(raw_t or ""))
        if not nt or len(nt) < 2 or nt in _STOPWORDS_PT or nt in seen_terms:
            continue
        seen_terms.add(nt)
        clean_expanded.append(nt)

    boost_tags_low = {t.strip().lower() for t in boost_tags if isinstance(t, str) and t.strip()}
    boost_decks_norm = {normalize_deck_path(d).lower() for d in boost_decks if isinstance(d, str) and d.strip()}
    short_patterns: dict[str, re.Pattern[str]] = {}

    scored: list[tuple[float, int, CollectionEntry]] = []
    for pos, ent in enumerate(pool):
        score = 0.0
        distinct_hits = 0

        for ph in norm_phrases:
            if ph in ent.front_norm:
                score += 10.0
                distinct_hits += 2
            elif ph in ent.back_norm:
                score += 6.0
                distinct_hits += 1

        for tok in orig_tokens:
            hit = False
            if _term_hits(tok, ent.front_norm, short_patterns):
                score += 5.5
                hit = True
            if _term_hits(tok, ent.tags_norm_search, short_patterns):
                score += 4.5
                hit = True
            if _term_hits(tok, ent.back_norm, short_patterns):
                score += 2.5
                hit = True
            if _term_hits(tok, ent.deck_norm_search, short_patterns):
                score += 1.2
                hit = True
            if hit:
                distinct_hits += 1

        for term in clean_expanded[:22]:
            hit = False
            if _term_hits(term, ent.front_norm, short_patterns):
                score += 3.2
                hit = True
            if _term_hits(term, ent.tags_norm_search, short_patterns):
                score += 2.8
                hit = True
            if _term_hits(term, ent.back_norm, short_patterns):
                score += 1.6
                hit = True
            if hit:
                distinct_hits += 1

        if score <= 0.0:
            # Só considera boost_tags isoladamente se o usuário realmente não teve match textual
            if boost_tags_low and any(
                t in boost_tags_low or any(t.startswith(f"{bt}::") for bt in boost_tags_low)
                for t in ent.tags_lower
            ):
                score += 3.0
                distinct_hits += 1
            else:
                continue
        else:
            if boost_tags_low and any(
                t in boost_tags_low or any(t.startswith(f"{bt}::") for bt in boost_tags_low)
                for t in ent.tags_lower
            ):
                score += 2.5
            if boost_decks_norm and ent.deck_norm.lower() in boost_decks_norm:
                score += 1.2

        if distinct_hits >= 2:
            score += min(6.0, distinct_hits * 1.1)

        scored.append((score, pos, ent))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [(s, e) for s, _, e in scored[:top_k]]


def _combine_telemetry(resps: list[AIResponse], wall_s: float) -> dict[str, Any]:
    if not resps:
        return {
            "provider": "local",
            "model": "local-index",
            "model_used": "local-index",
            "elapsed_s": round(wall_s, 2),
            "fallback_used": False,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "reasoning_tokens": 0,
            "cost_usd": 0.0,
            "usage_ledger": [],
        }
    last = resps[-1]
    ledger = merge_usage_ledgers(*(r.usage_ledger for r in resps))
    return {
        "provider": last.provider,
        "model": last.model,
        "model_used": last.model,
        "elapsed_s": round(wall_s, 2),
        "fallback_used": any(r.fallback_used for r in resps),
        "prompt_tokens": sum(int(r.prompt_tokens or 0) for r in resps),
        "completion_tokens": sum(int(r.completion_tokens or 0) for r in resps),
        "cached_tokens": sum(int(r.cached_tokens or 0) for r in resps),
        "reasoning_tokens": sum(int(r.reasoning_tokens or 0) for r in resps),
        "cost_usd": round(sum(float(r.cost_usd or 0.0) for r in resps), 6),
        "cost_source": last.cost_source,
        "usage_ledger": ledger,
    }


def ai_search_collection(
    index: CollectionIndex,
    query: str,
    *,
    namespace: str = "root",
    deck: str = "",
    tag: str = "",
    status: str = "all",
    limit: int = 40,
    mode: str = "fast",
    keys: list[str] | None = None,
    extra_keys: str = "",
    router: AIRouter = default_router,
) -> dict[str, Any]:
    """Busca inteligente por tema/tópico:
    - mode='fast' (padrão): 3 etapas (Expansão IA -> Recall local <15ms -> Rerank clínico IA em até 90 candidatos).
    - mode='deep': Varredura Completa em 100% do acervo filtrado (Frentes + Tags + Baralho em ~110k tokens com prompt caching no OpenRouter).
    """
    clean_q = str(query or "").strip()
    if len(clean_q) < 2:
        raise ValueError("Informe um tema, tópico ou pergunta com pelo menos 2 caracteres.")

    clean_mode = "deep" if str(mode or "").strip().lower() == "deep" else "fast"
    eff_limit = max(1, min(int(limit or 40), 100))
    cache_key = (
        namespace,
        index.version,
        normalize_for_search(clean_q),
        normalize_deck_path(deck) if deck and deck.upper() != "ALL" else "",
        tag.strip().lower(),
        status,
        eff_limit,
        clean_mode,
    )
    now = time.monotonic()
    with _AI_SEARCH_CACHE_LOCK:
        cached = _AI_SEARCH_CACHE.get(cache_key)
        if cached and (now - cached[0]) <= _AI_SEARCH_CACHE_TTL_S:
            hit = dict(cached[1])
            hit["cached"] = True
            return hit

    t0 = time.monotonic()
    pool = index.filter_entries(q="", deck=deck, tag=tag, status=status, quick_filter="all")
    if not pool:
        return {
            "ok": True,
            "query": clean_q,
            "summary": "Nenhum card disponível nos filtros de baralho/status atuais.",
            "intent_summary": clean_q,
            "expanded_terms": [],
            "topics": [],
            "total_candidates": 0,
            "scanned_total": 0,
            "returned": 0,
            "search_mode": clean_mode,
            "ai_mode": "empty_pool",
            "cached": False,
            "avisos": [],
            "items": [],
            "telemetria": _combine_telemetry([], time.monotonic() - t0),
        }

    ai_resps: list[AIResponse] = []
    avisos: list[str] = []

    def _validate_matches_payload(obj: Any) -> tuple[bool, str]:
        if not isinstance(obj, dict):
            return False, "Esperado objeto JSON."
        matches = obj.get("matches")
        if not isinstance(matches, list):
            return False, "Campo 'matches' deve ser lista."
        return True, ""

    def _parse_ranked_matches(
        parsed: dict[str, Any],
        source_entries: list[CollectionEntry],
    ) -> tuple[list[dict[str, Any]], str, list[str]]:
        parsed_summary = str(parsed.get("summary") or "").strip()
        raw_topics = [str(t).strip() for t in (parsed.get("topics") or []) if str(t).strip()]
        seen_ids: set[int] = set()
        topic_set: list[str] = []
        out_items: list[dict[str, Any]] = []
        for m in parsed.get("matches") or []:
            if not isinstance(m, dict):
                continue
            try:
                pos_id = int(m.get("cand_id"))
            except (TypeError, ValueError):
                continue
            if pos_id < 0 or pos_id >= len(source_entries) or pos_id in seen_ids:
                continue
            seen_ids.add(pos_id)
            try:
                sc = max(0, min(100, int(round(float(m.get("score", 75))))))
            except (TypeError, ValueError):
                sc = 75
            topic_lbl = str(m.get("topic") or "Geral").strip()[:48] or "Geral"
            reason_lbl = str(m.get("reason") or "").strip()[:120]
            if topic_lbl not in topic_set:
                topic_set.append(topic_lbl)
            ent = source_entries[pos_id]
            out_items.append(
                ent.to_api_item(ai_meta={"score": sc, "topic": topic_lbl, "reason": reason_lbl})
            )
            if len(out_items) >= eff_limit:
                break
        return out_items, parsed_summary, (raw_topics[:8] if raw_topics else topic_set[:8])

    # --- Modo Varredura Completa: envia 100% do catálogo compacto no system_instruction (prompt cache) ---
    if clean_mode == "deep":
        catalog_text, scanned_count = _build_deep_scan_catalog(pool)
        deep_system = _DEEP_SCAN_SYSTEM_PREFIX + catalog_text
        deep_user_prompt = (
            f"Pedido do aluno: {clean_q}\n"
            f"Retorne no máximo {eff_limit} cards relevantes, ordenados do mais relevante para o menos relevante."
        )
        try:
            deep_parsed, deep_resp = router.generate_json(
                deep_user_prompt,
                fast=True,
                prefer_openrouter=True,
                validator=_validate_matches_payload,
                system_instruction=deep_system,
                keys=keys,
                extra_keys=extra_keys,
                timeout_s=35.0,
                gemini_budget_s=10.0,
                max_output_tokens=3072,
                openrouter_max_tokens=3072,
                task_profile="collection_deep_scan",
            )
            ai_resps.append(deep_resp)
            matched_items, summary, topics = _parse_ranked_matches(deep_parsed, pool[:scanned_count])
            if not summary:
                if matched_items:
                    summary = f"Varredura completa analisou {scanned_count} card(s) e encontrou {len(matched_items)} correspondência(s)."
                else:
                    summary = f"Varredura completa analisou {scanned_count} card(s), mas nenhum tratava diretamente de “{clean_q}”."
            tel = _combine_telemetry(ai_resps, time.monotonic() - t0)
            result: dict[str, Any] = {
                "ok": True,
                "query": clean_q,
                "summary": summary,
                "intent_summary": clean_q,
                "expanded_terms": [],
                "topics": topics,
                "total_candidates": scanned_count,
                "scanned_total": scanned_count,
                "returned": len(matched_items),
                "search_mode": "deep",
                "ai_mode": "ai_deep_scan",
                "cached": False,
                "avisos": avisos,
                "items": matched_items,
                "telemetria": tel,
                "provider": tel.get("provider"),
                "model_used": tel.get("model_used"),
                "elapsed_s": tel.get("elapsed_s"),
                "fallback_used": tel.get("fallback_used"),
                "prompt_tokens": tel.get("prompt_tokens"),
                "completion_tokens": tel.get("completion_tokens"),
                "cached_tokens": tel.get("cached_tokens"),
                "cost_usd": tel.get("cost_usd"),
            }
            with _AI_SEARCH_CACHE_LOCK:
                if len(_AI_SEARCH_CACHE) > 80:
                    oldest_key = min(_AI_SEARCH_CACHE.items(), key=lambda kv: kv[1][0])[0]
                    _AI_SEARCH_CACHE.pop(oldest_key, None)
                _AI_SEARCH_CACHE[cache_key] = (time.monotonic(), result)
            return result
        except Exception as exc:
            logger.warning("Varredura Completa IA falhou (%s); caindo para busca híbrida rápida.", exc)
            avisos.append("Varredura completa indisponível no momento — usando busca híbrida rápida como fallback.")

    top_tags = [t for t, _ in sorted(index.tag_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:60]]
    decks_sample = index.decks[:40]

    # --- Etapa 1: Expansão semântica / clínica do tema (teto curto no Google para não travar) ---
    intent_summary = clean_q
    exact_phrases: list[str] = []
    expanded_terms: list[str] = []
    boost_tags: list[str] = []
    boost_decks: list[str] = []
    ai_stage1_ok = False

    expand_prompt = (
        f"Pedido do estudante: {clean_q}\n"
        f"Baralhos disponíveis: {', '.join(decks_sample) if decks_sample else '(nenhum)'}\n"
        f"Tags mais frequentes: {', '.join(top_tags) if top_tags else '(nenhuma)'}"
    )

    def _validate_expand(obj: Any) -> tuple[bool, str]:
        if not isinstance(obj, dict):
            return False, "Esperado objeto JSON."
        terms = obj.get("terms")
        if not isinstance(terms, list) or not terms:
            return False, "Campo 'terms' deve ser lista não vazia."
        return True, ""

    try:
        exp_parsed, exp_resp = router.generate_json(
            expand_prompt,
            fast=True,
            prefer_openrouter=False,
            validator=_validate_expand,
            system_instruction=_EXPAND_SYSTEM,
            keys=keys,
            extra_keys=extra_keys,
            timeout_s=9.0,
            gemini_budget_s=6.0,
            max_output_tokens=1024,
            openrouter_max_tokens=1024,
            task_profile="mechanical_fast",
        )
        ai_resps.append(exp_resp)
        ai_stage1_ok = True
        intent_summary = str(exp_parsed.get("intent_summary") or clean_q).strip()[:160]
        exact_phrases = [str(x).strip() for x in (exp_parsed.get("exact_phrases") or []) if str(x).strip()][:6]
        expanded_terms = [str(x).strip() for x in (exp_parsed.get("terms") or []) if str(x).strip()][:22]
        boost_tags = [str(x).strip() for x in (exp_parsed.get("boost_tags") or []) if str(x).strip()][:10]
        boost_decks = [str(x).strip() for x in (exp_parsed.get("boost_decks") or []) if str(x).strip()][:6]
    except Exception as exc:
        logger.warning("Busca IA etapa 1 falhou (%s); usando busca local inteligente.", exc)
        avisos.append("IA de expansão indisponível no momento — exibindo correspondências locais inteligentes.")

    # --- Etapa 2: Recall rápido local em toda a coleção (< 15ms, peneira ampliada para 95) ---
    candidates = _score_candidates(
        pool,
        raw_query=clean_q,
        exact_phrases=exact_phrases,
        expanded_terms=expanded_terms,
        boost_tags=boost_tags,
        boost_decks=boost_decks,
        top_k=95,
    )

    if not candidates:
        tel = _combine_telemetry(ai_resps, time.monotonic() - t0)
        return {
            "ok": True,
            "query": clean_q,
            "summary": f"Não encontrei cards compatíveis com “{clean_q}” na coleção atual.",
            "intent_summary": intent_summary,
            "expanded_terms": expanded_terms[:14],
            "topics": [],
            "total_candidates": 0,
            "scanned_total": len(pool),
            "returned": 0,
            "search_mode": "fast",
            "ai_mode": "ai_expanded" if ai_stage1_ok else "local_fallback",
            "cached": False,
            "avisos": avisos,
            "items": [],
            "telemetria": tel,
            "provider": tel.get("provider"),
            "model_used": tel.get("model_used"),
            "elapsed_s": tel.get("elapsed_s"),
            "fallback_used": tel.get("fallback_used"),
        }

    # --- Etapa 3: Rerank clínico e agrupamento por subtópicos (até 90 candidatos, teto curto no Google) ---
    rerank_pool = candidates[:90]
    rerank_entries = [ent for _, ent in rerank_pool]
    rerank_lines: list[str] = []
    for cid_pos, ent in enumerate(rerank_entries):
        tags_str = " ".join(f"#{t}" for t in (ent.card.get("tags") or [])[:4])
        f_snip = ent.front_plain[:140].replace("\n", " ")
        v_snip = ent.back_plain[:140].replace("\n", " ")
        rerank_lines.append(f"[{cid_pos}] {ent.deck_norm or 'Sem baralho'} {tags_str} | F: {f_snip} | V: {v_snip}")

    rerank_prompt = (
        f"Pedido do aluno: {clean_q}\n"
        f"Intenção identificada: {intent_summary}\n"
        f"Retorne no máximo {eff_limit} cards relevantes, ordenados por relevância.\n\n"
        "Candidatos:\n" + "\n".join(rerank_lines)
    )

    matched_items: list[dict[str, Any]] = []
    summary = ""
    topics: list[str] = []
    ai_mode = "ai_full" if ai_stage1_ok else "ai_rerank"

    try:
        rr_parsed, rr_resp = router.generate_json(
            rerank_prompt,
            fast=True,
            prefer_openrouter=False,
            validator=_validate_matches_payload,
            system_instruction=_RERANK_SYSTEM,
            keys=keys,
            extra_keys=extra_keys,
            timeout_s=14.0,
            gemini_budget_s=9.0,
            max_output_tokens=2560,
            openrouter_max_tokens=2560,
            task_profile="mechanical_fast",
        )
        ai_resps.append(rr_resp)
        matched_items, summary, topics = _parse_ranked_matches(rr_parsed, rerank_entries)
    except Exception as exc:
        logger.warning("Busca IA etapa 3 (rerank) falhou (%s); usando ranking expandido.", exc)
        avisos.append("Rerank clínico temporariamente indisponível — exibindo cards encontrados pela expansão semântica.")
        ai_mode = "ai_expanded" if ai_stage1_ok else "local_fallback"

    # Fallback gracioso caso o rerank tenha falhado (não quando a IA deliberadamente filtrou tudo com sucesso, salvo se 0)
    if not matched_items and ai_mode != "ai_full":
        max_sc = candidates[0][0] if candidates else 1.0
        for raw_sc, ent in candidates[:eff_limit]:
            norm_sc = max(40, min(98, int(round((raw_sc / max(max_sc, 1.0)) * 95))))
            matched_items.append(
                ent.to_api_item(
                    ai_meta={
                        "score": norm_sc,
                        "topic": ent.deck_norm.split("::")[0] if ent.deck_norm else "Coleção",
                        "reason": "Correspondência por conceitos e termos clínicos do tema.",
                    }
                )
            )

    if not summary:
        if matched_items:
            summary = f"Encontrados {len(matched_items)} card(s) relacionados a “{intent_summary}”."
        else:
            summary = f"A IA analisou {len(rerank_pool)} candidato(s), mas nenhum tratava diretamente de “{clean_q}”."

    tel = _combine_telemetry(ai_resps, time.monotonic() - t0)
    result = {
        "ok": True,
        "query": clean_q,
        "summary": summary,
        "intent_summary": intent_summary,
        "expanded_terms": expanded_terms[:16],
        "topics": topics,
        "total_candidates": len(candidates),
        "scanned_total": len(pool),
        "returned": len(matched_items),
        "search_mode": "fast",
        "ai_mode": ai_mode,
        "cached": False,
        "avisos": avisos,
        "items": matched_items,
        "telemetria": tel,
        "provider": tel.get("provider"),
        "model_used": tel.get("model_used"),
        "elapsed_s": tel.get("elapsed_s"),
        "fallback_used": tel.get("fallback_used"),
        "prompt_tokens": tel.get("prompt_tokens"),
        "completion_tokens": tel.get("completion_tokens"),
        "cached_tokens": tel.get("cached_tokens"),
        "cost_usd": tel.get("cost_usd"),
    }

    with _AI_SEARCH_CACHE_LOCK:
        if len(_AI_SEARCH_CACHE) > 80:
            oldest_key = min(_AI_SEARCH_CACHE.items(), key=lambda kv: kv[1][0])[0]
            _AI_SEARCH_CACHE.pop(oldest_key, None)
        _AI_SEARCH_CACHE[cache_key] = (time.monotonic(), result)

    return result
