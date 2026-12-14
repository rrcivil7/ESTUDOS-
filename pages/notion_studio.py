"""Notion Studio: modo ao vivo incremental, otimização preservando imagens e resumo de material."""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

import streamlit as st

from core.notion_client import DEFAULT_MAX_IMAGE_BYTES, NotionClient
from core.notion_tools import (
    build_image_block,
    build_notion_blocks,
    find_image_anchors,
    format_notion_id,
    resolve_image_anchors,
)
from core.text_tools import chunk_text_by_headings, extract_clean_pdf
from core.workflows import (
    build_notion_live_step,
    generate_notion_from_material,
    optimize_notion_content,
)
from ui.components import render_notion_doc_preview
from ui.state import get_ai_params, get_notion_creds, save_partition


def _doc_spec_to_markdown(doc: dict[str, Any]) -> str:
    """Converte o JSON estruturado do rascunho em Markdown limpo para gerar Flashcards V4."""
    lines: list[str] = []
    if doc.get("titulo"):
        lines.append(f"# {doc['titulo']}")

    def _walk(blocos: list[dict[str, Any]]) -> None:
        for b in blocos:
            if not isinstance(b, dict):
                continue
            bt = str(b.get("tipo", "paragraph")).lower()
            txt = str(b.get("texto", "")).strip()
            if bt in ("h1", "heading_1") and txt:
                lines.append(f"## {txt}")
            elif bt in ("h2", "heading_2") and txt:
                lines.append(f"### {txt}")
            elif bt in ("h3", "heading_3") and txt:
                lines.append(f"#### {txt}")
            elif bt in ("bullet", "bulleted_list_item", "number", "numbered_list_item"):
                for it in (b.get("itens") or ([txt] if txt else [])):
                    if isinstance(it, dict):
                        lines.append(f"- {it.get('texto', '')}")
                        for sub in (it.get("subitens") or []):
                            lines.append(f"  - {sub}")
                    else:
                        lines.append(f"- {it}")
            elif bt == "table":
                rows = ([b["colunas"]] if b.get("colunas") else []) + list(b.get("linhas") or [])
                for r in rows:
                    if isinstance(r, list):
                        lines.append("| " + " | ".join(str(c) for c in r) + " |")
            elif bt in ("columns", "column_list"):
                for col in (b.get("colunas") or []):
                    if isinstance(col, dict):
                        if col.get("titulo"):
                            lines.append(f"#### {col['titulo']}")
                        if col.get("texto"):
                            lines.append(str(col["texto"]))
                        for it in (col.get("itens") or []):
                            lines.append(f"- {it}")
                        if col.get("blocos"):
                            _walk(col["blocos"])
            elif bt in ("callout", "revisar"):
                title = "REVISAR" if bt == "revisar" else str(b.get("titulo", "")).strip()
                if title:
                    lines.append(f"> **{title}:** {txt}".rstrip(": "))
                elif txt:
                    lines.append(f"> {txt}")
                for it in (b.get("itens") or []):
                    lines.append(f"> - {it.get('texto', '') if isinstance(it, dict) else it}")
            elif bt == "toggle" and txt:
                lines.append(f"**{txt}**")
                _walk(b.get("filhos") or [])
            elif txt and bt not in ("toc", "table_of_contents", "image_anchor"):
                lines.append(txt)

    _walk(doc.get("blocos") or [])
    return "\n".join(lines).strip()


def _attach_image_widget(doc: dict[str, Any], key_prefix: str) -> None:
    max_mb = DEFAULT_MAX_IMAGE_BYTES // (1024 * 1024)
    with st.expander(f"Anexar imagem ao resumo (até {max_mb} MiB · enviada ao publicar no Notion)"):
        up = st.file_uploader("Escolha a imagem", type=["png", "jpg", "jpeg", "webp"], key=f"{key_prefix}_img_up")
        cap = st.text_input("Legenda (opcional)", key=f"{key_prefix}_img_cap")
        if up is not None and st.button("Inserir imagem no final do rascunho", key=f"{key_prefix}_img_add"):
            raw = up.getvalue()
            if len(raw) > DEFAULT_MAX_IMAGE_BYTES:
                st.error(f"Imagem maior que {max_mb} MiB (limite do plano gratuito do Notion).")
                return
            uploads = st.session_state["notion_extra_uploads"]
            ref = f"IMG_NEW_{len(uploads) + 1}"
            uploads[ref] = {
                "filename": up.name,
                "bytes": raw,
                "content_type": up.type or "image/png",
                "caption": cap.strip(),
            }
            doc.setdefault("blocos", []).append({"tipo": "image_anchor", "ref": ref, "caption": cap.strip()})
            st.toast(f"Imagem [{ref}] inserida no rascunho.")
            st.rerun()


def _upload_used_extra_images(client: NotionClient, built_blocks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    uploads = st.session_state.get("notion_extra_uploads") or {}
    used_refs = set(find_image_anchors(built_blocks))
    resolved: dict[str, dict[str, Any]] = {}
    for ref in used_refs:
        if ref in uploads:
            info = uploads[ref]
            uid = client.upload_image_bytes(info["filename"], info["bytes"], content_type=info["content_type"])
            resolved[ref] = build_image_block(file_upload_id=uid, caption=info.get("caption", ""))
    return resolved


def _media_preview_bytes() -> dict[str, bytes]:
    return {ref: info["bytes"] for ref, info in (st.session_state.get("notion_extra_uploads") or {}).items()}


def _save_cloud_draft(doc: dict[str, Any]) -> None:
    est = st.session_state["estudos"]
    resumos = est.setdefault("resumos_notion", [])
    entry = {
        "titulo": str(doc.get("titulo", "Sem título")),
        "atualizado_em": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "doc": doc,
    }
    resumos = [r for r in resumos if r.get("titulo") != entry["titulo"]][:19]
    resumos.insert(0, entry)
    est["resumos_notion"] = resumos
    ok, err = save_partition("estudos")
    st.success("Rascunho salvo na nuvem.") if ok else st.error(f"Erro ao salvar: {err}")


def _send_doc_to_anki(doc: dict[str, Any]) -> None:
    st.session_state["anki_source_prefill"] = _doc_spec_to_markdown(doc)
    st.session_state["anki_tag_prefill"] = str(doc.get("titulo", "")).strip()
    st.switch_page("pages/anki_hub.py")


def _publish_as_new_page(doc: dict[str, Any], tok: str, parent: str, key_prefix: str) -> None:
    parent_input = st.text_input(
        "Página-mãe no Notion (ID ou URL)",
        value=parent,
        key=f"{key_prefix}_parent_id",
        help="Deixe o padrão dos secrets ou cole a URL/ID da pasta de destino.",
    )
    if st.button("Publicar nova página no Notion", type="primary", use_container_width=True, key=f"{key_prefix}_pub_new"):
        if not tok:
            st.error("Configure `NOTION_TOKEN` em **Sistema**.")
            return
        if not parent_input.strip():
            st.error("Informe o ID ou URL da página-mãe no Notion.")
            return
        with st.spinner("Enviando blocos e imagens ao Notion..."):
            try:
                client = NotionClient(token=tok)
                raw_blocks = build_notion_blocks(doc.get("blocos") or [])
                resolved = _upload_used_extra_images(client, raw_blocks)
                final_blocks = resolve_image_anchors(raw_blocks, resolved) if find_image_anchors(raw_blocks) else raw_blocks
                created = client.create_child_page(
                    format_notion_id(parent_input),
                    title=str(doc.get("titulo", "Resumo Médico")),
                    blocks=final_blocks,
                )
                st.success(f"Página criada: {created.get('url') or created.get('id')}")
            except Exception as exc:
                st.error(str(exc))


def _render_block_remover(doc: dict[str, Any], key_prefix: str) -> None:
    blocos = doc.get("blocos") or []
    removable = [
        (i, f"#{i} [{b.get('tipo', 'bloco')}] {str(b.get('titulo') or b.get('texto') or b.get('ref') or '')[:55]}")
        for i, b in enumerate(blocos)
        if isinstance(b, dict) and str(b.get("tipo", "")).lower() not in ("toc", "table_of_contents")
    ]
    if not removable:
        return
    with st.expander(f"Remover bloco específico ({len(removable)} blocos)"):
        labels = [lb for _, lb in removable]
        pick = st.selectbox("Bloco", labels, key=f"{key_prefix}_rm_sel")
        if st.button("Remover bloco selecionado", key=f"{key_prefix}_rm_btn"):
            idx = removable[labels.index(pick)][0]
            blocos.pop(idx)
            st.rerun()


def _render_live_mode(tok: str, parent: str) -> None:
    st.caption("Envie um tópico por vez durante a aula. A IA formata apenas o bloco novo e mescla no resumo sem reescrever tudo.")
    tema = st.text_input("Tema da aula", placeholder="Ex.: CAR 3 - Síndromes Coronarianas", key="live_tema")
    topico = st.text_area("Novo tópico / anotação", height=120, placeholder="Cole ou digite suas notas rápidas deste tópico...", key="live_topico")
    extra = st.text_input("Orientação opcional", placeholder="Ex.: montar em tabela / 2 colunas comparativas", key="live_extra")

    b1, b2, b3 = st.columns([2.2, 1, 1])
    if b1.button("Adicionar e organizar tópico", type="primary", use_container_width=True, disabled=not topico.strip()):
        with st.spinner("Incorporando tópico..."):
            try:
                prev = st.session_state.get("notion_live_doc")
                if isinstance(prev, dict):
                    st.session_state.setdefault("_live_undo", []).append(copy.deepcopy(prev))
                merged, _, resp = build_notion_live_step(
                    prev,
                    tema_aula=tema,
                    novo_topico=topico,
                    instrucao_extra=extra,
                    **get_ai_params(),
                )
                st.session_state["notion_live_doc"] = merged
                st.toast(f"Tópico incorporado ({resp.model}, {resp.total_s:.1f}s).")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

    undo_stack = st.session_state.get("_live_undo") or []
    if b2.button("Desfazer", use_container_width=True, disabled=not undo_stack):
        st.session_state["notion_live_doc"] = undo_stack.pop()
        st.rerun()
    if b3.button("Novo resumo", use_container_width=True):
        st.session_state["notion_live_doc"] = None
        st.session_state["_live_undo"] = []
        st.rerun()

    doc = st.session_state.get("notion_live_doc")
    if isinstance(doc, dict) and doc.get("blocos"):
        st.divider()
        render_notion_doc_preview(doc, media_preview=_media_preview_bytes())
        st.divider()
        _attach_image_widget(doc, "live")
        _render_block_remover(doc, "live")
        a1, a2 = st.columns(2)
        if a1.button("Salvar rascunho na nuvem", use_container_width=True, key="live_save_draft"):
            _save_cloud_draft(doc)
        if a2.button("Gerar Flashcards V4 deste resumo", use_container_width=True, key="live_to_anki"):
            _send_doc_to_anki(doc)
        _publish_as_new_page(doc, tok, parent, "live")


def _render_optimize_mode(tok: str, parent: str) -> None:
    st.caption("Carregue uma página do Notion preservando imagens originais via âncoras [[IMG_k]].")
    s1, s2 = st.columns([3, 1])
    busca = s1.text_input("Buscar página no Notion", placeholder="Ex.: Síndromes Coronarianas", key="opt_search_q")
    if s2.button("Buscar", use_container_width=True, disabled=not tok):
        with st.spinner("Consultando Notion..."):
            try:
                st.session_state["notion_pages_cache"] = NotionClient(token=tok).search_pages(busca, page_size=30)
            except Exception as exc:
                st.error(str(exc))

    pages = st.session_state.get("notion_pages_cache") or []
    chosen_id = ""
    if pages:
        opts = [f"{p['title']} ({p['last_edited_time'][:10]})" for p in pages]
        sel = st.selectbox("Páginas encontradas", opts, key="opt_page_sel")
        chosen_id = pages[opts.index(sel)]["id"]

    manual_id = st.text_input("Ou cole a URL / ID da página", value=chosen_id, key="opt_manual_id")
    if st.button("Carregar página do Notion", disabled=not (tok and manual_id.strip())):
        with st.spinner("Lendo blocos e mapeando imagens..."):
            try:
                title, md, media = NotionClient(token=tok).read_page_with_media(manual_id)
                st.session_state["notion_opt_page_id"] = format_notion_id(manual_id)
                st.session_state["_opt_orig_title"] = title
                st.session_state["_opt_orig_md"] = md
                st.session_state["notion_opt_media"] = media
                st.session_state["notion_opt_doc"] = None
                st.session_state["notion_opt_audit"] = {}
                st.success(f"Carregada: **{title}** · {len(md)} chars · {len(media)} imagem(ns) protegida(s).")
            except Exception as exc:
                st.error(str(exc))

    orig_md = st.session_state.get("_opt_orig_md", "")
    if not orig_md:
        return

    media = st.session_state.get("notion_opt_media") or []
    with st.expander(f"Conteúdo original ({len(orig_md)} chars · {len(media)} imagem(ns))"):
        st.text(orig_md[:6000] + ("\n..." if len(orig_md) > 6000 else ""))

    instr = st.text_input("O que deseja melhorar? (opcional)", placeholder="Ex.: criar tabelas comparativas e destacar pegadinhas", key="opt_instr")
    o1, o2 = st.columns(2)
    if o1.button("Otimizar no molde didático", type="primary", use_container_width=True):
        with st.spinner("Auditando e reestruturando no molde didático..."):
            try:
                doc, _, audit, resp = optimize_notion_content(
                    orig_md,
                    titulo_atual=st.session_state.get("_opt_orig_title", ""),
                    instrucao_usuario=instr,
                    media_items=media,
                    **get_ai_params(),
                )
                st.session_state["notion_opt_doc"] = doc
                st.session_state["notion_opt_audit"] = audit
                st.toast(f"Otimizado via {resp.model} em {resp.total_s:.1f}s.")
            except Exception as exc:
                st.error(str(exc))
    if o2.button("Gerar Flashcards V4 do original", use_container_width=True):
        st.session_state["anki_source_prefill"] = orig_md
        st.session_state["anki_tag_prefill"] = st.session_state.get("_opt_orig_title", "")
        st.switch_page("pages/anki_hub.py")

    doc = st.session_state.get("notion_opt_doc")
    if isinstance(doc, dict) and doc.get("blocos"):
        audit = st.session_state.get("notion_opt_audit") or {}
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Correções (antes:)", audit.get("correcoes", 0))
        c2.metric("Pontos (conferir:)", audit.get("conferir", 0))
        c3.metric("Blocos REVISAR", audit.get("revisar", 0))
        c4.metric("Imagens protegidas", len(media))

        render_notion_doc_preview(doc, media_preview=_media_preview_bytes())
        _attach_image_widget(doc, "opt")
        _render_block_remover(doc, "opt")

        st.divider()
        confirm_rep = st.checkbox("Confirmo substituir o conteúdo da página original (se alguma imagem falhar, nada é apagado).")
        p1, p2 = st.columns(2)
        if p1.button("Atualizar página original no Notion", type="primary", use_container_width=True, disabled=not confirm_rep):
            with st.spinner("Validando âncoras, reenviando imagens e atualizando..."):
                try:
                    client = NotionClient(token=tok)
                    raw_blocks = build_notion_blocks(doc["blocos"])
                    extra_res = _upload_used_extra_images(client, raw_blocks)
                    res = client.replace_page_preserving_images(
                        st.session_state["notion_opt_page_id"],
                        raw_blocks,
                        media,
                        extra_resolved=extra_res,
                    )
                    st.success(f"Atualizada: {res['appended']} blocos · {res['preserved_images']} imagem(ns) preservada(s).")
                except Exception as exc:
                    st.error(str(exc))
        if p2.button("Gerar Flashcards V4 do otimizado", use_container_width=True):
            _send_doc_to_anki(doc)
        _publish_as_new_page(doc, tok, parent, "opt_copy")


def _render_material_mode(tok: str, parent: str) -> None:
    tema = st.text_input("Tema do resumo", placeholder="Ex.: Hemorragia Subaracnoidea Aneurismática", key="mat_tema")
    pdf = st.file_uploader("Anexar PDF / slides / capítulo (opcional)", type=["pdf"], key="mat_pdf_up")
    trecho = ""
    if pdf is not None:
        sig = f"{pdf.name}:{pdf.size}"
        if st.session_state.get("_mat_pdf_sig") != sig:
            with st.spinner("Limpando PDF e mapeando seções..."):
                st.session_state["_mat_pdf_chunks"] = chunk_text_by_headings(extract_clean_pdf(pdf.getvalue()), max_chars=10000)
                st.session_state["_mat_pdf_sig"] = sig
        chunks = st.session_state.get("_mat_pdf_chunks") or []
        if chunks:
            labels = [f"{c['index'] + 1}. {c['title']} ({c['chars']} chars)" for c in chunks]
            sel = st.multiselect("Seções para resumir", labels, default=labels[:2], key="mat_chunks_sel")
            trecho = "\n\n".join(chunks[labels.index(lb)]["text"] for lb in sel)
    else:
        trecho = st.text_area("Ou cole um trecho de texto (opcional)", height=140, key="mat_txt_in")

    instr = st.text_input("Foco específico (opcional)", placeholder="Ex.: incluir escores Hunt-Hess e Fisher em tabela", key="mat_instr")
    if st.button("Gerar resumo completo", type="primary", use_container_width=True, disabled=not tema.strip()):
        with st.spinner("Montando resumo no molde didático..."):
            try:
                doc, _, resp = generate_notion_from_material(tema, material_trecho=trecho, instrucao_usuario=instr, **get_ai_params())
                st.session_state["_mat_doc"] = doc
                st.toast(f"Resumo gerado via {resp.model} em {resp.total_s:.1f}s.")
            except Exception as exc:
                st.error(str(exc))

    doc = st.session_state.get("_mat_doc")
    if isinstance(doc, dict) and doc.get("blocos"):
        st.divider()
        render_notion_doc_preview(doc, media_preview=_media_preview_bytes())
        _attach_image_widget(doc, "mat")
        _render_block_remover(doc, "mat")
        b1, b2 = st.columns(2)
        if b1.button("Salvar rascunho na nuvem", use_container_width=True, key="mat_save_draft"):
            _save_cloud_draft(doc)
        if b2.button("Gerar Flashcards V4 deste resumo", use_container_width=True, key="mat_to_anki"):
            _send_doc_to_anki(doc)
        _publish_as_new_page(doc, tok, parent, "mat")


tok, parent = get_notion_creds()
st.title("Notion Studio")
modo = st.radio(
    "Modo Notion",
    ["Ao vivo (tópico a tópico)", "Editar / Otimizar do Notion", "Novo resumo (Tema / PDF)"],
    horizontal=True,
    label_visibility="collapsed",
    key="notion_sub_nav",
)
if modo == "Ao vivo (tópico a tópico)":
    _render_live_mode(tok, parent)
elif modo == "Editar / Otimizar do Notion":
    _render_optimize_mode(tok, parent)
else:
    _render_material_mode(tok, parent)
