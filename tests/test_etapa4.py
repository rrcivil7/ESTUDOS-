from __future__ import annotations

import json
import unittest

from core.ai_router import AIRouter
from core.workflows import (
    build_notion_live_step,
    edit_v4_card_spec,
    generate_notion_from_material,
    generate_v4_cards,
    generate_v4_from_question_image,
    optimize_notion_content,
    optimize_v4_card,
)


class _FakeResp:
    def __init__(self, text: str) -> None:
        self.text = text
        self.candidates = [type("C", (), {"finish_reason": "STOP"})()]


class _FakeClient:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.models = self

    def generate_content(self, *, model: str, contents, config):
        return _FakeResp(self._handler(model, contents, config))


class TestWorkflows(unittest.TestCase):
    def test_generate_and_edit_v4_card(self) -> None:
        def handler(model, contents, config):
            if "Altere APENAS" in str(contents):
                return json.dumps(
                    {
                        "cards": [
                            {
                                "frente": {"tipo": "direta", "pergunta": "Qual a droga de 1a escolha na angina estavel?"},
                                "modulos": [{"tipo": "resposta", "titulo": "Betabloqueador", "itens": ["Reduz demanda O2"]}],
                                "rodape": "Cardiologia / SCC",
                                "tags": ["Cardio::SCC"],
                            }
                        ]
                    }
                )
            return json.dumps(
                {
                    "cards": [
                        {
                            "frente": {"tipo": "direta", "pergunta": "Qual a droga de 1a escolha na angina estavel?"},
                            "modulos": [
                                {
                                    "tipo": "resposta",
                                    "titulo": "Betabloqueador",
                                    "itens": ["Reduz demanda O2", "Item extra para remover"],
                                }
                            ],
                            "rodape": "Cardiologia / SCC",
                            "tags": ["Cardio::SCC"],
                        }
                    ]
                }
            )

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        cards, _ = generate_v4_cards("Angina estavel", qtd=1, keys=["k1_xxxx"], router=r)
        self.assertEqual(len(cards), 1)
        self.assertIn("Item extra", cards[0]["verso"])

        edited, _ = edit_v4_card_spec(cards[0], "Remova o segundo item", keys=["k1_xxxx"], router=r)
        self.assertNotIn("Item extra", edited["verso"])
        self.assertEqual(edited["violations"], [])

    def test_question_image_and_recycle_preserves_img(self) -> None:
        def handler(model, contents, config):
            if isinstance(contents, list):
                return json.dumps(
                    {
                        "gabarito_identificado": "C",
                        "raciocinio_curto": "Supra em D2, D3, aVF indica IAM inferior.",
                        "cards": [
                            {
                                "frente": {"tipo": "badge", "badge": "CONDUTA", "pergunta": "IAM inferior: quais derivacoes pedir?"},
                                "modulos": [{"tipo": "resposta", "titulo": "V3R e V4R", "itens": ["Rastreio de IAM de VD"]}],
                                "tags": ["Cardio::IAM"],
                            }
                        ],
                    }
                )
            return json.dumps(
                {
                    "cards": [
                        {
                            "frente": {"tipo": "direta", "pergunta": "Identifique o ritmo no ECG"},
                            "modulos": [{"tipo": "resposta", "titulo": "Fibrilacao atrial"}],
                            "tags": ["Cardio::Arritmia"],
                        }
                    ]
                }
            )

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        res, _ = generate_v4_from_question_image(b"fakeimg", "q.png", keys=["k1_xxxx"], router=r)
        self.assertEqual(res["gabarito_identificado"], "C")
        self.assertEqual(len(res["cards"]), 1)

        recycled, _ = optimize_v4_card(
            {"note_id": 42, "frente": 'ECG <img src="fa.png">', "verso": "FA", "tags": []},
            keys=["k1_xxxx"],
            router=r,
        )
        self.assertEqual(recycled["note_id"], 42)
        self.assertIn("fa.png", recycled["frente"])
        self.assertEqual(recycled["violations"], [])

    def test_notion_live_incremental_and_toc_guard(self) -> None:
        prompts: list[str] = []
        replies = [
            json.dumps(
                {
                    "titulo": "SCA",
                    "acao": "append",
                    "blocos_novos": [
                        {"tipo": "h2", "texto": "MONABICHE"},
                        {"tipo": "bullet", "itens": ["DETALHE_ANTIGO_LONGO", "AAS"]},
                    ],
                }
            ),
            json.dumps(
                {
                    "acao": "insert_after_index",
                    "indice": 1,
                    "blocos_novos": [{"tipo": "paragraph", "texto": "Conduta imediata"}],
                }
            ),
            json.dumps(
                {
                    "acao": "replace_index",
                    "indice": 0,
                    "blocos_novos": [{"tipo": "paragraph", "texto": "Nao pode apagar TOC"}],
                }
            ),
        ]

        def handler(model, contents, config):
            prompts.append(str(contents))
            return replies.pop(0)

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        doc1, blocks1, _ = build_notion_live_step(None, tema_aula="SCA", novo_topico="MONABICHE", keys=["k1_xxxx"], router=r)
        self.assertEqual(len(doc1["blocos"]), 3)
        self.assertEqual(blocks1[0]["type"], "table_of_contents")

        doc2, _, _ = build_notion_live_step(doc1, tema_aula="SCA", novo_topico="Intro MOVD", keys=["k1_xxxx"], router=r)
        self.assertEqual(len(doc2["blocos"]), 4)
        self.assertEqual(doc2["blocos"][2]["texto"], "Conduta imediata")
        self.assertIn("MONABICHE", prompts[1])

        doc3, _, _ = build_notion_live_step(doc2, tema_aula="SCA", novo_topico="Extra", keys=["k1_xxxx"], router=r)
        self.assertEqual(doc3["blocos"][0]["tipo"], "toc")
        self.assertEqual(doc3["blocos"][-1]["texto"], "Nao pode apagar TOC")

    def test_notion_optimize_anchor_retry_and_material(self) -> None:
        replies = [
            json.dumps({"titulo": "SCA", "blocos": [{"tipo": "paragraph", "texto": "Esqueci imagem"}]}),
            json.dumps(
                {
                    "titulo": "SCA",
                    "blocos": [
                        {"tipo": "toc"},
                        {"tipo": "image_anchor", "ref": "IMG_1"},
                        {"tipo": "revisar", "texto": "Trecho solto"},
                    ],
                }
            ),
            json.dumps({"titulo": "HAS", "blocos": [{"tipo": "toc"}, {"tipo": "h2", "texto": "Metas"}]}),
        ]

        r = AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: replies.pop(0)), clock=lambda: 1000.0)
        _, blocks2, audit, _ = optimize_notion_content(
            "Texto [[IMG_1]]",
            titulo_atual="SCA",
            media_items=[{"ref": "IMG_1", "kind": "file", "url": "https://s3/x.png", "caption": ""}],
            keys=["k1_xxxx"],
            router=r,
        )
        self.assertEqual(audit["revisar"], 1)
        self.assertTrue(any(b.get("_image_anchor") == "IMG_1" for b in blocks2))

        doc_mat, blocks_mat, _ = generate_notion_from_material("HAS", material_trecho="Meta < 140x90", keys=["k1_xxxx"], router=r)
        self.assertEqual(doc_mat["titulo"], "HAS")
        self.assertEqual(len(blocks_mat), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
