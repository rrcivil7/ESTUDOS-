"""Contratos Pydantic (v2) da API FastAPI — sem from __future__ import annotations."""
from typing import Any

from pydantic import BaseModel, Field


class AuthCheckIn(BaseModel):
    password: str = ""


class ConfigUpdateIn(BaseModel):
    tema: str | None = None
    cor_destaque: str | None = None
    preferencias: dict[str, Any] | None = None


class AnkiAnswerIn(BaseModel):
    card_id: int
    ease: int = Field(ge=1, le=4, default=3)
    data: str = ""
    deck: str = ""
    eh_novo: bool = False
    frente: str = ""


class AnkiAnswerUndoIn(BaseModel):
    card_id: int
    ease: int | None = Field(default=None, ge=1, le=4)
    data: str = ""


class AnkiEditIn(BaseModel):
    note_id: int | None = None
    card_id: int | None = None
    frente: str | None = None
    verso: str | None = None
    new_deck: str | None = None
    deck: str | None = None
    tags: list[str] | None = None
    suspended: bool | None = None
    tipo: str = "v4_recycle"


class AnkiNewCardsIn(BaseModel):
    cards: list[dict[str, Any]]
    deck: str = "Residência Médica"


class AnkiQueueAckIn(BaseModel):
    applied_answers: list[dict[str, Any]] = Field(default_factory=list)
    applied_card_ids: list[int] = Field(default_factory=list)
    applied_note_ids: list[int] = Field(default_factory=list)
    applied_edit_card_ids: list[int] = Field(default_factory=list)
    applied_new_fingerprints: list[str] = Field(default_factory=list)


class AnkiAgendaIn(BaseModel):
    agenda_data: str = ""
    agenda_idx: int = 0
    anchor_due: int | None = None
    cards: list[dict[str, Any]] = Field(default_factory=list)


class AnkiAgendaCardSaveIn(BaseModel):
    index: int | None = Field(default=None, ge=0)
    card_id: int | None = None
    note_id: int | None = None
    card: dict[str, Any]
    enqueue_edit: bool = True


class AnkiReplaceAcervoCardIn(BaseModel):
    index: int = Field(ge=0)
    card: dict[str, Any]
    enqueue_edit: bool = True


class AnkiCollectionCardUpdateIn(BaseModel):
    card_id: int | None = None
    note_id: int | None = None
    index: int | None = Field(default=None, ge=0)
    frente: str | None = None
    verso: str | None = None
    deck: str | None = None
    new_deck: str | None = None
    tags: list[str] | None = None
    suspended: bool | None = None
    origem: str | None = None
    rodape: str | None = None
    spec: dict[str, Any] | None = None
    card: dict[str, Any] | None = None
    enqueue_edit: bool = True


class AnkiCollectionBulkTarget(BaseModel):
    card_id: int | None = None
    note_id: int | None = None
    index: int | None = Field(default=None, ge=0)


class AnkiCollectionBulkIn(BaseModel):
    targets: list[AnkiCollectionBulkTarget] = Field(default_factory=list)
    card_ids: list[int] = Field(default_factory=list)
    note_ids: list[int] = Field(default_factory=list)
    action: str = ""
    deck: str | None = None
    new_deck: str | None = None
    tags: list[str] | None = None
    add_tags: list[str] | None = None
    remove_tags: list[str] | None = None
    suspended: bool | None = None
    enqueue_edit: bool = True


class AnkiCollectionSnapshotIn(BaseModel):
    cards: list[dict[str, Any]] = Field(default_factory=list)
    chunk_index: int = Field(default=0, ge=0)
    total_chunks: int = Field(default=1, ge=1)
    replace: bool = False


class AnkiCollectionAiSearchIn(BaseModel):
    query: str
    deck: str = ""
    tag: str = ""
    status: str = "all"
    limit: int = Field(default=40, ge=1, le=100)
    mode: str = "fast"


class AnkiGenerateIn(BaseModel):
    source_text: str
    qtd: int = Field(ge=1, le=20, default=6)
    foco_usuario: str = ""
    default_tag: str = ""


class AnkiOptimizeIn(BaseModel):
    card: dict[str, Any] = Field(default_factory=dict)
    frente: str = ""
    verso: str = ""
    objetivo: str = "equilibrar"
    instrucao_extra: str = ""
    instrucao_pontual: str = ""
    trecho_selecionado: str = ""
    respostas_usuario: dict[str, str] = Field(default_factory=dict)
    forcar_continuar: bool = False


class AnkiEditSpecIn(BaseModel):
    card: dict[str, Any] = Field(default_factory=dict)
    frente: str = ""
    verso: str = ""
    instruction: str = ""
    instrucao_extra: str = ""
    trecho_selecionado: str = ""


class AnkiCardChatIn(BaseModel):
    card_atual: dict[str, Any] = Field(default_factory=dict)
    card_original: dict[str, Any] | None = None
    mensagem: str = ""
    historico: list[dict[str, Any]] = Field(default_factory=list)
    trecho_selecionado: str = ""
    contexto_extra: str = ""
    study_mode: str = "rapida"


class AnkiExportIn(BaseModel):
    cards: list[dict[str, Any]]
    allow_images: bool = False


class ExtraImageIn(BaseModel):
    filename: str = "imagem.png"
    data_b64: str
    content_type: str = "image/png"
    caption: str = ""


class NotionLiveStepIn(BaseModel):
    current_doc: dict[str, Any] | None = None
    tema_aula: str = ""
    novo_topico: str
    instrucao_extra: str = ""


class NotionOptimizeIn(BaseModel):
    source_markdown: str
    titulo_atual: str = ""
    instrucao_usuario: str = ""
    media_items: list[dict[str, str]] = Field(default_factory=list)
    unsupported_blocks: list[dict[str, str]] = Field(default_factory=list)


class NotionMaterialIn(BaseModel):
    tema: str
    material_trecho: str = ""
    instrucao_usuario: str = ""


class NotionPublishNewIn(BaseModel):
    parent_page_id: str = ""
    doc: dict[str, Any]
    extra_images: dict[str, ExtraImageIn] = Field(default_factory=dict)


class NotionReplaceIn(BaseModel):
    page_id: str
    doc: dict[str, Any]
    media_items: list[dict[str, str]] = Field(default_factory=list)
    unsupported_blocks: list[dict[str, str]] | None = None
    allow_drop_unsupported: bool = False
    extra_images: dict[str, ExtraImageIn] = Field(default_factory=dict)


class NotionDraftSaveIn(BaseModel):
    doc: dict[str, Any]
    id: str | None = None
    area: str | None = None
    editor_markdown: str | None = None
    structured_doc: dict[str, Any] | None = None
    created_at: str | None = None
    updated_at: str | None = None


class NotionPolishIn(BaseModel):
    doc: dict[str, Any]
    foco_estetico: str = ""
    media_items: list[dict[str, str]] = Field(default_factory=list)


class NotionSectionIn(BaseModel):
    tema: str
    section_title: str
    section_text: str
    section_index: int = Field(default=0, ge=0)
    total_sections: int = Field(default=1, ge=1)
    instrucao_usuario: str = ""


class NotionConsolidateIn(BaseModel):
    tema: str
    sections: list[dict[str, Any]] = Field(default_factory=list)
    instrucao_usuario: str = ""

