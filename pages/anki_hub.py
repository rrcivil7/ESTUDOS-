"""Central Anki (mobile-first): revisão vertical, criação V4, reciclagem e sincronização."""
from __future__ import annotations

from datetime import date
import json
from typing import Any

import streamlit as st

from core.anki_client import parse_apkg_bytes
from core.anki_tools import find_duplicates, lint_acervo
from core.anki_v4_compiler import export_v4_plaintext, extract_img_tags
from core.storage import default_anki_queue
from core.study_math import compute_acervo_stats
from core.text_tools import chunk_text_by_headings, extract_clean_pdf, html_to_text
from core.workflows import (
    edit_v4_card_spec,
    generate_v4_cards,
    generate_v4_from_question_image,
    optimize_v4_card,
)
from ui.anki_bridge import (
    render_anki_pull_today_bridge,
    render_anki_queue_sync_bridge,
    render_anki_send_bridge,
)
from ui.components import render_v4_card_preview, render_v4_compare
from ui.state import (
    get_acervo,
    get_acervo_index,
    get_agenda,
    get_ai_params,
    get_anki_url,
    is_acervo_loaded,
    queue_pending_count,
    save_partition,
    set_acervo,
)


def _is_dark() -> bool:
    return (st.session_state.get("cfg") or {}).get("tema") == "dark"


def _accent() -> str:
    return str((st.session_state.get("cfg") or {}).get("cor_destaque", "#0284C7"))


def _queue_new_cards(cards: list[dict[str, Any]], deck: str) -> tuple[bool, str]:
    q = st.session_state["anki_queue"]
    novos = q.setdefault("novos_pendentes", [])
    for c in cards:
        if str(c.get("frente", "")).strip():
            novos.append(
                {
                    "frente": c["frente"],
                    "verso": c.get("verso", ""),
                    "tags": list(c.get("tags") or []),
                    "deck": deck.strip() or "Residência Médica",
                    "origem": c.get("origem", "Flashcard V4"),
                }
            )
    return save_partition("anki_queue")


@st.fragment
def _render_revisar_mobile() -> None:
    agenda = get_agenda()
    cards = agenda.get("cards") or []
    if not cards:
        st.info("Nenhuma agenda carregada ainda. Vá em **Sincronizar** no PC para puxar `is:due` do Anki.")
        return

    decks = ["Todos os baralhos"] + sorted({str(c.get("deck", "")).strip() for c in cards if c.get("deck")})
    c_f1, c_f2 = st.columns([3, 1])
    deck_sel = c_f1.selectbox("Filtrar baralho", decks, key="rev_deck_sel")
    dark_card = c_f2.toggle("Card escuro", value=_is_dark(), key="rev_card_dark")

    filtered = [
        (idx, c) for idx, c in enumerate(cards)
        if deck_sel == "Todos os baralhos" or c.get("deck") == deck_sel
    ]
    if not filtered:
        st.caption("Nenhum card neste baralho.")
        return

    pos = int(st.session_state.get("_rev_pos", 0) or 0) % len(filtered)
    orig_idx, card = filtered[pos]
    st.caption(
        f"Card {pos + 1} de {len(filtered)} · {card.get('deck') or 'Sem baralho'} "
        f"· Agenda de {agenda.get('agenda_data') or 'sem data'}"
    )
    st.progress((pos + 1) / len(filtered))

    revealed = bool(st.session_state.get("_rev_revealed", False))
    render_v4_card_preview(card, dark=dark_card, show_back=revealed)

    if not revealed:
        b1, b2 = st.columns([3, 1])
        if b1.button("Mostrar resposta", type="primary", use_container_width=True, key="rev_show_btn"):
            st.session_state["_rev_revealed"] = True
            st.rerun(scope="fragment")
        if b2.button("Pular", use_container_width=True, key="rev_skip_btn"):
            st.session_state["_rev_pos"] = (pos + 1) % len(filtered)
            st.rerun(scope="fragment")
        return

    cols = st.columns(4)
    labels = [(1, "Errei"), (2, "Difícil"), (3, "Bom"), (4, "Fácil")]
    for col, (ease, lbl) in zip(cols, labels):
        btn_type = "primary" if ease == 3 else "secondary"
        if col.button(lbl, type=btn_type, use_container_width=True, key=f"rev_ease_{ease}"):
            if card.get("card_id"):
                st.session_state["anki_queue"].setdefault("respostas_pendentes", []).append(
                    {
                        "card_id": card["card_id"],
                        "data": date.today().isoformat(),
                        "deck": card.get("deck", ""),
                        "ease": ease,
                        "eh_novo": False,
                        "frente": html_to_text(str(card.get("frente", "")))[:120],
                    }
                )
                ok, err = save_partition("anki_queue")
                st.toast("Resposta salva na fila." if ok else f"Erro ao salvar fila: {err}")
            st.session_state["_rev_revealed"] = False
            st.session_state["_rev_pos"] = (pos + 1) % len(filtered)
            agenda["agenda_idx"] = orig_idx
            st.rerun(scope="fragment")

    with st.expander("Otimizar este card para V4 (entra na fila de edições)"):
        instr = st.text_input("O que melhorar? (opcional)", key=f"rev_opt_instr_{orig_idx}")
        if st.button("Gerar versão V4", key=f"rev_opt_go_{orig_idx}"):
            with st.spinner("Reestruturando card..."):
                try:
                    new_c, resp = optimize_v4_card(card, instrucao_pontual=instr, **get_ai_params())
                    st.session_state["_rev_opt_draft"] = new_c
                    st.toast(f"Gerado via {resp.model} em {resp.total_s:.1f}s")
                except Exception as exc:
                    st.error(str(exc))

        draft = st.session_state.get("_rev_opt_draft")
        if isinstance(draft, dict):
            render_v4_compare(card, draft, dark=dark_card, height=360)
            c_ok, c_no = st.columns(2)
            if c_ok.button("Aprovar e enfileirar edição", type="primary", key=f"rev_opt_save_{orig_idx}"):
                cards[orig_idx] = {**card, "frente": draft["frente"], "verso": draft["verso"]}
                if card.get("note_id"):
                    st.session_state["anki_queue"].setdefault("edicoes_pendentes", []).append(
                        {
                            "note_id": card["note_id"],
                            "frente": draft["frente"],
                            "verso": draft["verso"],
                            "tipo": "v4_recycle",
                        }
                    )
                    save_partition("anki_queue")
                st.session_state.pop("_rev_opt_draft", None)
                st.toast("Edição adicionada à Fila Mobile.")
                st.rerun(scope="fragment")
            if c_no.button("Descartar rascunho", key=f"rev_opt_drop_{orig_idx}"):
                st.session_state.pop("_rev_opt_draft", None)
                st.rerun(scope="fragment")


@st.fragment
def _render_generated_cards_panel() -> None:
    cards: list[dict[str, Any]] = st.session_state.get("generated_cards") or []
    q_info = st.session_state.get("last_question_info") or {}
    if q_info.get("gabarito_identificado") or q_info.get("raciocinio_curto"):
        with st.container(border=True):
            st.markdown(f"**Gabarito considerado:** {q_info.get('gabarito_identificado', '-')}")
            if q_info.get("raciocinio_curto"):
                st.write(q_info["raciocinio_curto"])

    if not cards:
        return

    st.divider()
    h1, h2, h3 = st.columns([2, 1, 1])
    h1.subheader(f"Cards gerados ({len(cards)})")
    dark_prev = h2.toggle("Preview escuro", value=_is_dark(), key="gen_prev_dark")
    if h3.button("Limpar lista", use_container_width=True, key="gen_clear_all"):
        st.session_state["generated_cards"] = []
        st.session_state["last_question_info"] = {}
        st.rerun(scope="fragment")

    for i, card in enumerate(cards):
        with st.container(border=True):
            st.caption(f"Card {i + 1} · {card.get('origem', 'Flashcard V4')}")
            render_v4_card_preview(card, dark=dark_prev, show_back=True)
            e_col, b_edit, b_del = st.columns([4, 1.3, 0.9])
            instr = e_col.text_input(
                "Ajuste pontual",
                placeholder="Ex.: tirar item 2, trocar para tabela, deixar mais curto...",
                label_visibility="collapsed",
                key=f"gen_edit_txt_{i}",
            )
            if b_edit.button("Ajustar", use_container_width=True, key=f"gen_edit_btn_{i}"):
                if instr.strip():
                    with st.spinner("Aplicando ajuste..."):
                        try:
                            updated, resp = edit_v4_card_spec(card, instr, **get_ai_params())
                            cards[i] = updated
                            st.toast(f"Card {i + 1} atualizado ({resp.model}, {resp.total_s:.1f}s).")
                            st.rerun(scope="fragment")
                        except Exception as exc:
                            st.error(str(exc))
            if b_del.button("Remover", use_container_width=True, key=f"gen_del_btn_{i}"):
                cards.pop(i)
                st.rerun(scope="fragment")

    deck_dest = st.text_input("Baralho de destino", value="Residência Médica", key="gen_deck_dest")
    render_anki_send_bridge(
        cards, default_deck=deck_dest, anki_url=get_anki_url(), dark=_is_dark(), accent=_accent()
    )

    c_q, c_dl = st.columns(2)
    if c_q.button("Salvar na Fila Mobile (para enviar depois no PC)", use_container_width=True, key="gen_to_queue"):
        ok, err = _queue_new_cards(cards, deck_dest)
        st.success("Cards salvos na Fila Mobile.") if ok else st.error(f"Erro ao salvar: {err}")

    plain = export_v4_plaintext(cards)
    c_dl.download_button(
        "Baixar .txt para AnkiDroid (frente | verso)",
        data=plain.encode("utf-8"),
        file_name=f"flashcards_v4_{date.today().isoformat()}.txt",
        mime="text/plain",
        use_container_width=True,
    )
    with st.expander("Copiar bloco plaintext (1 card por linha, separador | )"):
        st.code(plain, language="text")


def _render_criar_v4() -> None:
    if "anki_source_prefill" in st.session_state:
        st.session_state["create_text_input"] = st.session_state.pop("anki_source_prefill")
        st.session_state["create_mode_radio"] = "Texto / Resumo"
    if "anki_tag_prefill" in st.session_state:
        st.session_state["create_tag_input"] = st.session_state.pop("anki_tag_prefill")

    origem_modo = st.radio(
        "Origem",
        ["Foto de questão", "Texto / Resumo", "Tema solto", "PDF / Slides"],
        horizontal=True,
        label_visibility="collapsed",
        key="create_mode_radio",
    )

    c_tag, c_qtd = st.columns([3, 1])
    tag_padrao = c_tag.text_input("Tag padrão (ex.: Cardiologia::SCA)", key="create_tag_input")
    qtd = c_qtd.number_input("Qtd.", min_value=1, max_value=20, value=3 if origem_modo == "Foto de questão" else 6)

    if origem_modo == "Foto de questão":
        img = st.file_uploader("Envie print ou foto da questão", type=["png", "jpg", "jpeg", "webp"], key="q_img_up")
        g1, g2 = st.columns([1.2, 2.8])
        gab = g1.text_input("Gabarito (opcional)", placeholder="Ex.: C (vazio = IA resolve)")
        foco = g2.text_input("Ponto que achou mais interessante (opcional)", placeholder="Ex.: focar na contraindicação")
        if img is not None:
            st.image(img, use_container_width=True)
        if st.button("Analisar questão e gerar cards V4", type="primary", use_container_width=True, disabled=img is None):
            with st.spinner("Analisando imagem e compilando cards V4..."):
                try:
                    res, resp = generate_v4_from_question_image(
                        img.getvalue(),
                        img.name,
                        gabarito_informado=gab,
                        foco_usuario=foco,
                        qtd=int(qtd),
                        default_tag=tag_padrao,
                        **get_ai_params(),
                    )
                    st.session_state["last_question_info"] = {
                        "gabarito_identificado": res["gabarito_identificado"],
                        "raciocinio_curto": res["raciocinio_curto"],
                    }
                    st.session_state["generated_cards"] = res["cards"]
                    st.toast(f"{len(res['cards'])} card(s) via {resp.model} em {resp.total_s:.1f}s")
                except Exception as exc:
                    st.error(str(exc))

    elif origem_modo == "Texto / Resumo":
        src = st.text_area("Cole o resumo ou trecho", height=220, key="create_text_input")
        foco = st.text_input("Orientação opcional", placeholder="Ex.: priorizar conduta e valores de corte", key="txt_foco")
        if st.button("Gerar flashcards V4", type="primary", use_container_width=True, disabled=not src.strip()):
            with st.spinner("Compilando flashcards V4..."):
                try:
                    cards, resp = generate_v4_cards(
                        src, qtd=int(qtd), foco_usuario=foco, default_tag=tag_padrao, **get_ai_params()
                    )
                    st.session_state["last_question_info"] = {}
                    st.session_state["generated_cards"] = cards
                    st.toast(f"{len(cards)} card(s) via {resp.model} em {resp.total_s:.1f}s")
                except Exception as exc:
                    st.error(str(exc))

    elif origem_modo == "Tema solto":
        tema = st.text_input("Tema médico", placeholder="Ex.: Diagnóstico diferencial e conduta no IAM de VD")
        foco = st.text_input("Foco opcional", placeholder="Ex.: nível SUS-SP / ENARE, foco em pegadinhas")
        if st.button("Gerar flashcards V4 do tema", type="primary", use_container_width=True, disabled=not tema.strip()):
            with st.spinner("Gerando flashcards V4..."):
                try:
                    cards, resp = generate_v4_cards(
                        f"Tema: {tema}", qtd=int(qtd), foco_usuario=foco, default_tag=tag_padrao, **get_ai_params()
                    )
                    st.session_state["last_question_info"] = {}
                    st.session_state["generated_cards"] = cards
                    st.toast(f"{len(cards)} card(s) via {resp.model} em {resp.total_s:.1f}s")
                except Exception as exc:
                    st.error(str(exc))

    else:
        pdf_file = st.file_uploader("Envie PDF ou slides", type=["pdf"], key="fc_pdf_up")
        if pdf_file is not None:
            sig = f"{pdf_file.name}:{pdf_file.size}"
            if st.session_state.get("_fc_pdf_sig") != sig:
                with st.spinner("Limpando PDF e dividindo por seções..."):
                    cleaned = extract_clean_pdf(pdf_file.getvalue())
                    st.session_state["_fc_pdf_chunks"] = chunk_text_by_headings(cleaned, max_chars=9000)
                    st.session_state["_fc_pdf_sig"] = sig
            chunks = st.session_state.get("_fc_pdf_chunks") or []
            if chunks:
                labels = [f"{c['index'] + 1}. {c['title']} ({c['chars']} chars)" for c in chunks]
                chosen = st.multiselect("Selecione as seções", labels, default=labels[:1])
                selected_text = "\n\n".join(chunks[labels.index(lb)]["text"] for lb in chosen)
                foco = st.text_input("Foco opcional", key="pdf_fc_foco")
                if st.button("Gerar cards das seções", type="primary", use_container_width=True, disabled=not selected_text):
                    with st.spinner("Gerando flashcards V4..."):
                        try:
                            cards, resp = generate_v4_cards(
                                selected_text, qtd=int(qtd), foco_usuario=foco, default_tag=tag_padrao, **get_ai_params()
                            )
                            st.session_state["last_question_info"] = {}
                            st.session_state["generated_cards"] = cards
                            st.toast(f"{len(cards)} card(s) via {resp.model} em {resp.total_s:.1f}s")
                        except Exception as exc:
                            st.error(str(exc))

    _render_generated_cards_panel()


@st.fragment
def _render_reciclar_acervo() -> None:
    if not is_acervo_loaded():
        st.caption("O acervo completo só é carregado sob demanda para manter o site rápido.")
        if st.button("Carregar acervo da nuvem", type="primary"):
            with st.spinner("Carregando acervo..."):
                get_acervo()
            st.rerun(scope="fragment")
        return

    acervo = get_acervo()
    if not acervo:
        st.info("Acervo vazio. Importe um `.apkg` ou `acervo_anki.json` na aba **Sincronizar**.")
        return

    ver = st.session_state.get("_acervo_ver", 0)
    if st.session_state.get("_lint_ver") != ver:
        st.session_state["_stats_cache"] = compute_acervo_stats(acervo)
        st.session_state["_lint_cache"] = lint_acervo(acervo)
        st.session_state["_lint_ver"] = ver

    stats = st.session_state["_stats_cache"]
    lint = st.session_state["_lint_cache"]
    counts = lint["issue_counts"]

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total de cards", stats["total"])
    m2.metric("Longos (> 580)", counts.get("LONG_TOTAL", 0))
    m3.metric("HTML quebrado", counts.get("UNBALANCED_HTML", 0))
    m4.metric("Sem tags", counts.get("NO_TAGS", 0))

    f1, f2 = st.columns([2, 1.5])
    query = f1.text_input("Busca rápida (FTS5)", placeholder="Ex.: nimodipino, wellens, cetoacidose...", key="rec_q")
    filtro = f2.selectbox(
        "Triagem determinística",
        ["Todos", "Longos (> 500 chars)", "Curtos / rasos (< 120 chars)", "HTML quebrado", "Com imagem", "Sem tags"],
        key="rec_filter",
    )

    id_to_idx = {id(c): i for i, c in enumerate(acervo)}
    pool_indices = [id_to_idx[id(c)] for c in get_acervo_index().search(query, limit=60) if id(c) in id_to_idx] if query.strip() else list(range(len(acervo)))

    matched: list[int] = []
    for i in pool_indices:
        c = acervo[i]
        total_len = len(html_to_text(str(c.get("frente", "")))) + len(html_to_text(str(c.get("verso", ""))))
        has_img = bool(extract_img_tags(str(c.get("frente", ""))) or extract_img_tags(str(c.get("verso", ""))))
        if filtro == "Longos (> 500 chars)" and total_len <= 500:
            continue
        if filtro == "Curtos / rasos (< 120 chars)" and total_len >= 120:
            continue
        if filtro == "Com imagem" and not has_img:
            continue
        if filtro == "Sem tags" and (c.get("tags") or []):
            continue
        if filtro == "HTML quebrado":
            flagged_ids = {idx for idx, rep in lint["flagged"] if "UNBALANCED_HTML" in rep["issues"]}
            if i not in flagged_ids:
                continue
        matched.append(i)

    with st.expander("Detectar possíveis duplicados (trigramas)"):
        if st.button("Buscar duplicados (≥ 85%)"):
            st.session_state["_dups_cache"] = find_duplicates(acervo, threshold=0.85, max_pairs=25)
        for pair in (st.session_state.get("_dups_cache") or [])[:15]:
            fa = html_to_text(str(acervo[pair["index_a"]].get("frente", "")))[:90]
            fb = html_to_text(str(acervo[pair["index_b"]].get("frente", "")))[:90]
            st.caption(f"{int(pair['similarity'] * 100)}% · #{pair['index_a']}: {fa}  ||  #{pair['index_b']}: {fb}")

    if not matched:
        st.caption("Nenhum card encontrado nesse filtro.")
        return

    st.caption(f"{len(matched)} card(s) encontrado(s). Mostrando até 50 primeiros.")
    shown = matched[:50]
    options = [
        f"#{i} ({len(html_to_text(str(acervo[i].get('frente', '')))) + len(html_to_text(str(acervo[i].get('verso', ''))))}c) — "
        f"{html_to_text(str(acervo[i].get('frente', '')))[:75]}"
        for i in shown
    ]
    sel_label = st.selectbox("Selecione o card para auditar/otimizar", options, key="rec_sel_card")
    card_idx = shown[options.index(sel_label)]
    original = acervo[card_idx]

    o1, o2 = st.columns([1.2, 2.8])
    objetivo = o1.selectbox("Objetivo", ["equilibrar", "compactar", "detalhar"], key="rec_obj")
    instrucao = o2.text_input("Instrução pontual (opcional)", placeholder="Ex.: atualizar dose, destacar pegadinha...", key="rec_instr")
    dark_cmp = st.toggle("Preview escuro", value=_is_dark(), key="rec_dark")

    if st.button("Gerar versão V4 otimizada", type="primary", use_container_width=True):
        with st.spinner("Reestruturando card (imagens preservadas automaticamente)..."):
            try:
                cand, resp = optimize_v4_card(original, objetivo=objetivo, instrucao_pontual=instrucao, **get_ai_params())
                st.session_state["recycle_candidate"] = cand
                st.session_state["recycle_source_idx"] = card_idx
                st.toast(f"Gerado via {resp.model} em {resp.total_s:.1f}s")
            except Exception as exc:
                st.error(str(exc))

    if st.session_state.get("recycle_source_idx") == card_idx and isinstance(st.session_state.get("recycle_candidate"), dict):
        cand = st.session_state["recycle_candidate"]
        render_v4_compare(original, cand, dark=dark_cmp)
        r_txt, r_btn = st.columns([4, 1.2])
        refino = r_txt.text_input("Pedir ajuste fino", label_visibility="collapsed", placeholder="Ex.: remover pegadinha...", key="rec_refino")
        if r_btn.button("Refinar", use_container_width=True) and refino.strip():
            with st.spinner("Refinando..."):
                try:
                    cand2, _ = edit_v4_card_spec(cand, refino, **get_ai_params())
                    st.session_state["recycle_candidate"] = cand2
                    st.rerun(scope="fragment")
                except Exception as exc:
                    st.error(str(exc))

        s1, s2 = st.columns(2)
        if s1.button("Aprovar e salvar no acervo", type="primary", use_container_width=True):
            updated_entry = {
                "frente": cand["frente"],
                "verso": cand["verso"],
                "tags": cand.get("tags", original.get("tags", [])),
                "origem": cand.get("origem", "Reciclado V4"),
            }
            if original.get("note_id"):
                updated_entry["note_id"] = original["note_id"]
                st.session_state["anki_queue"].setdefault("edicoes_pendentes", []).append(
                    {"note_id": original["note_id"], "frente": cand["frente"], "verso": cand["verso"], "tipo": "v4_recycle"}
                )
                save_partition("anki_queue")
            acervo[card_idx] = updated_entry
            ok, err = set_acervo(acervo, persist=True)
            st.session_state["recycle_candidate"] = None
            st.success("Acervo atualizado." if ok else f"Atualizado em sessão; erro ao subir: {err}")
            st.rerun(scope="fragment")
        if s2.button("Descartar", use_container_width=True):
            st.session_state["recycle_candidate"] = None
            st.rerun(scope="fragment")
    else:
        render_v4_card_preview(original, dark=dark_cmp, show_back=True)


def _render_sincronizar() -> None:
    q = st.session_state["anki_queue"]
    total = queue_pending_count(q)
    c1, c2, c3 = st.columns(3)
    c1.metric("Respostas pendentes", len(q.get("respostas_pendentes") or []))
    c2.metric("Edições pendentes", len(q.get("edicoes_pendentes") or []))
    c3.metric("Novos pendentes", len(q.get("novos_pendentes") or []))

    deck_def = st.text_input("Baralho padrão para novos cards da fila", value="Residência Médica", key="sync_deck_def")
    render_anki_queue_sync_bridge(q, default_deck=deck_def, anki_url=get_anki_url(), dark=_is_dark(), accent=_accent())

    if total > 0:
        confirm = st.checkbox("Confirmo que o log acima aplicou os itens com sucesso no Anki Desktop.")
        if st.button("Confirmar e limpar fila da nuvem", disabled=not confirm):
            st.session_state["anki_queue"] = default_anki_queue()
            ok, err = save_partition("anki_queue")
            st.success("Fila limpa na nuvem.") if ok else st.error(f"Erro ao limpar: {err}")
            st.rerun()

    st.divider()
    render_anki_pull_today_bridge(anki_url=get_anki_url(), limit=300, dark=_is_dark(), accent=_accent())
    ag_up = st.file_uploader("Enviar agenda_hoje.json para revisar no celular", type=["json"], key="sync_ag_up")
    if ag_up is not None and st.button("Salvar agenda na nuvem", type="primary"):
        try:
            payload = json.loads(ag_up.getvalue().decode("utf-8"))
            cards_ag = payload.get("cards", payload.get("agenda_hoje", []))
            st.session_state["_agenda_data"] = {
                "agenda_data": str(payload.get("agenda_data", date.today().isoformat())),
                "agenda_idx": 0,
                "cards": cards_ag,
            }
            ok, err = save_partition("agenda")
            st.success(f"Agenda salva ({len(cards_ag)} cards).") if ok else st.error(err)
        except Exception as exc:
            st.error(f"JSON inválido: {exc}")

    st.divider()
    st.markdown("**Atualizar acervo pesquisável**")
    ac_up = st.file_uploader("Importar .apkg ou acervo_anki.json", type=["apkg", "json"], key="sync_ac_up")
    if ac_up is not None and st.button("Importar e salvar acervo"):
        with st.spinner("Processando arquivo..."):
            try:
                if ac_up.name.lower().endswith(".apkg"):
                    parsed_cards = parse_apkg_bytes(ac_up.getvalue())
                else:
                    parsed_cards = json.loads(ac_up.getvalue().decode("utf-8"))
                ok, err = set_acervo(parsed_cards, persist=True)
                st.success(f"Acervo atualizado com {len(parsed_cards)} cards.") if ok else st.error(err)
            except Exception as exc:
                st.error(f"Falha ao importar: {exc}")


st.title("Central Anki")
sub = st.radio(
    "Modo Anki",
    ["Revisar (Mobile)", "Criar V4", "Reciclar & Acervo", "Sincronizar"],
    horizontal=True,
    label_visibility="collapsed",
    key="anki_sub_nav",
)
if sub == "Revisar (Mobile)":
    _render_revisar_mobile()
elif sub == "Criar V4":
    _render_criar_v4()
elif sub == "Reciclar & Acervo":
    _render_reciclar_acervo()
else:
    _render_sincronizar()
