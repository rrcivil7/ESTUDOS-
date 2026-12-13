from __future__ import annotations

import unittest

from core.anki_v4_compiler import (
    compile_v4_card,
    export_v4_plaintext,
    extract_img_tags,
    strip_inline_latex,
    verify_v4_export_line,
)
from core.notion_client import NotionAPIError, NotionClient
from core.notion_tools import (
    blocks_to_markdown_with_media,
    build_notion_blocks,
    count_audit_markers,
)


class TestAnkiV4Compiler(unittest.TestCase):
    def test_strict_v4_rules_on_complex_card(self) -> None:
        spec = {
            "frente": {
                "tipo": "badge",
                "badge": "conduta",
                "pergunta": "Qual a janela e PA para trombolise no AVEi (PA<=185/110; glicemia<50)? [1]",
                "destaque": "AVEi",
            },
            "modulos": [
                {
                    "tipo": "resposta",
                    "titulo": "Ate **4,5 h** do ultimo momento normal",
                    "itens": ["PA <= 185/110 -> antes da infusao", "Manter <180/105 apos • Checar HGT"],
                },
                {
                    "tipo": "tabela",
                    "colunas": ["Droga", "Dose"],
                    "linhas": [["Alteplase", "0,9 mg/kg; max 90 mg"], ["Tenecteplase", "0,25 mg/kg"]],
                    "destaques": [0],
                },
                {
                    "tipo": "pegadinha",
                    "badge": "⚡ REGRA-CHAVE",
                    "resumo": "Quem recebe trombolise | quem nao:",
                    "criterios": ["Idade >= 18 anos", "TC sem sangramento"],
                    "esquerda": {"titulo": "✅ ENTRA", "itens": ["Deficit incapacitante"], "rodape": "💊 Tratar"},
                    "direita": {"titulo": "⛔ FORA", "itens": ["AVEh previo"], "rodape": "📌 Contraindicacao"},
                },
                {"tipo": "mnemonico", "texto": "Deve ser cortado pelo limite de 3 modulos"},
            ],
            "rodape": "Neurologia / AVC Isquemico",
            "tags": ["Neurologia::AVC Isquemico"],
        }
        card = compile_v4_card(spec)
        self.assertEqual(card["violations"], [])
        self.assertIn("PA ≤ 185/110", card["frente"])
        self.assertIn("glicemia < 50", card["frente"])
        self.assertNotIn("[1]", card["frente"])
        self.assertNotIn("limite de 3 modulos", card["verso"])
        self.assertEqual(len(card["export_line"].splitlines()), 1)
        self.assertEqual(card["spec"]["rodape"], "Neurologia / AVC Isquemico")

    def test_flowchart_and_other_fronts_and_recycle_img(self) -> None:
        for front in (
            {"tipo": "direta", "pergunta": "Pergunta direta com **negrito**?"},
            {"tipo": "vinheta", "caso": "Homem 64a, PA 80x50", "pergunta": "Conduta?"},
            {"tipo": "comparativa", "item_a": "Pericardite", "item_b": "IAMCSST", "pergunta": "ECG?"},
        ):
            c = compile_v4_card(
                {
                    "frente": front,
                    "modulos": [
                        {"tipo": "fluxograma", "etapas": ["Ruptura placa", "Trombo", "Oclusao"]},
                        {"tipo": "chips", "itens": ["Hipotensao", "Turgencia jugular", "Bulhas abafadas"]},
                        {"tipo": "conduta", "passos": ["MOVD", "Reperfusao"]},
                    ],
                }
            )
            self.assertEqual(c["violations"], [])
            self.assertIn("→", c["verso"])

        imgs = extract_img_tags('Texto <img src="ecg.png"> fim')
        self.assertEqual(imgs, ['<img src="ecg.png">'])
        recycled = compile_v4_card(
            {"frente": "Analise o ECG", "modulos": [{"tipo": "resposta", "titulo": "IAM inferior"}]},
            preserved_front_imgs=imgs,
            allow_images=True,
        )
        self.assertIn("ecg.png", recycled["frente"])
        self.assertEqual(recycled["violations"], [])
        self.assertIn("IMG_IN_NEW_CARD", verify_v4_export_line(recycled["export_line"], allow_images=False))
        self.assertEqual(export_v4_plaintext([recycled]).count("\n"), 0)

    def test_strip_inline_latex_preserves_reais(self) -> None:
        self.assertEqual(strip_inline_latex("$(ng/L)\\rightarrow 1-2~h$ e $FC>110$"), "(ng/L) → 1-2 h e FC > 110")
        self.assertEqual(strip_inline_latex("Custa R$ 50 e R$ 100"), "Custa R$ 50 e R$ 100")


class TestNotionPdfMoldAndMediaGuard(unittest.TestCase):
    def test_pdf_mold_blocks_and_audit_counts(self) -> None:
        specs = [
            {"tipo": "toc"},
            {
                "tipo": "columns",
                "colunas": [
                    {"titulo": "REDUZEM risco CV", "itens": ["AAS", "Estatina"]},
                    {"titulo": "NÃO reduzem", "itens": ["Nitrato SL"]},
                ],
            },
            {
                "tipo": "callout",
                "titulo": "Contraindicações ao trombolítico",
                "cor": "red_background",
                "icone": "🚫",
                "itens": [{"texto": "Coisas na cabeça", "subitens": ["AVEh prévio", "Tumor craniano"]}],
            },
            {"tipo": "revisar", "texto": "Frase solta no original."},
            {"tipo": "paragraph", "texto": "Sinal de Levine (antes: 'Levigne') e BCC (conferir: risco CV)."},
        ]
        blocks = build_notion_blocks(specs)
        self.assertEqual(blocks[0]["type"], "table_of_contents")
        self.assertEqual(blocks[1]["type"], "column_list")
        self.assertEqual(len(blocks[1]["column_list"]["children"]), 2)
        self.assertEqual(blocks[2]["type"], "callout")
        self.assertEqual(len(blocks[2]["callout"]["children"]), 1)
        counts = count_audit_markers(specs)
        self.assertEqual(counts, {"correcoes": 1, "conferir": 1, "revisar": 1})

    def test_aborts_before_delete_if_image_missing_or_upload_fails(self) -> None:
        raw_page_blocks = [
            {"id": "b1", "type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "Intro"}]}},
            {"id": "b2", "type": "image", "image": {"type": "file", "file": {"url": "https://s3/img.png"}, "caption": []}},
        ]
        md, media = blocks_to_markdown_with_media(raw_page_blocks)
        self.assertIn("[[IMG_1]]", md)
        self.assertEqual(len(media), 1)

        client = NotionClient(token="ntn_fake", min_interval_s=0.0)
        deleted_called = []
        client.replace_page_blocks = lambda pid, blks: deleted_called.append(pid) or {}  # type: ignore[method-assign]

        # 1) IA esqueceu a âncora [[IMG_1]]
        with self.assertRaises(ValueError):
            client.replace_page_preserving_images("1234567890abcdef1234567890abcdef", build_notion_blocks([{"tipo": "paragraph", "texto": "Sem img"}]), media)
        self.assertEqual(deleted_called, [])

        # 2) Falha no upload da imagem -> aborta antes de apagar
        client.download_url_bytes = lambda url: (b"pngbytes", "image/png")  # type: ignore[method-assign]
        client.upload_image_bytes = lambda fn, data, content_type="": (_ for _ in ()).throw(NotionAPIError(500, "falha"))  # type: ignore[method-assign]
        with self.assertRaises(NotionAPIError):
            client.replace_page_preserving_images(
                "1234567890abcdef1234567890abcdef",
                build_notion_blocks([{"tipo": "paragraph", "texto": "[[IMG_1]]"}]),
                media,
            )
        self.assertEqual(deleted_called, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
