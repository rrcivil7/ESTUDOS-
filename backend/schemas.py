"""Contratos Pydantic (v2) da API FastAPI — sem from __future__ import annotations."""
from typing import Any

from pydantic import BaseModel, Field


class AuthCheckIn(BaseModel):
    password: str = ""


class ConfigUpdateIn(BaseModel):
    tema: str | None = None
    cor_destaque: str | None = None
    modo_ia: str | None = None
    modelo_ia: str | None = None


class AnkiAnswerIn(BaseModel):
    card_id: int
    ease: int = Field(ge=1, le=4, default=3)
    data: str = ""
    deck: str = ""
    eh_novo: bool = False
    frente: str = ""


class AnkiEditIn(BaseModel):
    note_id: int
    frente: str
    verso: str
    tipo: str = "v4_recycle"


class AnkiNewCardsIn(BaseModel):
    cards: list[dict[str, Any]]
    deck: str = "Residência Médica"


class AnkiQueueAckIn(BaseModel):
    applied_answers: list[dict[str, Any]] = Field(default_factory=list)
    applied_card_ids: list[int] = Field(default_factory=list)
    applied_note_ids: list[int] = Field(default_factory=list)
    applied_new_fingerprints: list[str] = Field(default_factory=list)


class AnkiAgendaIn(BaseModel):
    agenda_data: str = ""
    agenda_idx: int = 0
    cards: list[dict[str, Any]] = Field(default_factory=list)


class AnkiReplaceAcervoCardIn(BaseModel):
    index: int = Field(ge=0)
    card: dict[str, Any]
    enqueue_edit: bool = True


class AnkiGenerateIn(BaseModel):
    source_text: str
    qtd: int = Field(ge=1, le=20, default=6)
    foco_usuario: str = ""
    default_tag: str = ""
    mode: str = "turbo"
    model_override: str | None = None


class AnkiOptimizeIn(BaseModel):
    card: dict[str, Any]
    objetivo: str = "equilibrar"
    instrucao_pontual: str = ""
    respostas_usuario: dict[str, str] = Field(default_factory=dict)
    forcar_continuar: bool = False
    mode: str = "turbo"
    model_override: str | None = None


class AnkiEditSpecIn(BaseModel):
    card: dict[str, Any]
    instruction: str
    mode: str = "turbo"
    model_override: str | None = None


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
    mode: str = "turbo"
    model_override: str | None = None


class NotionOptimizeIn(BaseModel):
    source_markdown: str
    titulo_atual: str = ""
    instrucao_usuario: str = ""
    media_items: list[dict[str, str]] = Field(default_factory=list)
    unsupported_blocks: list[dict[str, str]] = Field(default_factory=list)
    mode: str = "turbo"
    model_override: str | None = None


class NotionMaterialIn(BaseModel):
    tema: str
    material_trecho: str = ""
    instrucao_usuario: str = ""
    mode: str = "turbo"
    model_override: str | None = None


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


class NotionPolishIn(BaseModel):
    doc: dict[str, Any]
    foco_estetico: str = ""
    media_items: list[dict[str, str]] = Field(default_factory=list)
    mode: str = "turbo"
    model_override: str | None = None
