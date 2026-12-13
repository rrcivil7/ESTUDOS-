from __future__ import annotations

from datetime import date
import unittest

from core.anki_tools import (
    AnkiSearchIndex,
    compile_cards_payload,
    find_duplicates,
    has_broken_cloze,
    has_unbalanced_html,
    lint_acervo,
    validate_cards_payload,
)
from core.notion_tools import (
    blocks_to_markdown,
    build_notion_blocks,
    chunk_blocks,
    format_notion_id,
    sanitize_color,
    to_rich_text,
)
from core.study_math import accuracy_pct, compute_study_summary, next_review_date
from core.text_tools import chunk_text_by_headings, clean_pdf_pages, html_to_text, normalize_clinical_unicode


class TestTextTools(unittest.TestCase):
    def test_unicode_normalization(self) -> None:
        raw = "PA >= 180/110 e FC <= 50 -> conduta +/- urgente != rotina"
        self.assertEqual(normalize_clinical_unicode(raw), "PA ≥ 180/110 e FC ≤ 50 → conduta ± urgente ≠ rotina")

    def test_clean_pdf_pages_removes_headers_and_hyphens(self) -> None:
        pages = [
            "APOSTILA NEURO 2026\nHemorragia subarac-\nnoidea aneurismatica.\n1",
            "APOSTILA NEURO 2026\nEscala de Hunt-Hess.\n2",
            "APOSTILA NEURO 2026\nPrevencao de vasoes-\npasmo com nimodipino.\n3",
        ]
        cleaned = clean_pdf_pages(pages)
        self.assertNotIn("APOSTILA NEURO 2026", cleaned)
        self.assertIn("subaracnoidea", cleaned)
        self.assertIn("vasoespasmo", cleaned)

    def test_chunk_by_headings(self) -> None:
        txt = "# Quadro Clinico\nCefaleia em trovoada.\n\n# Conduta\n" + ("Texto longo. " * 200)
        chunks = chunk_text_by_headings(txt, max_chars=400)
        self.assertGreaterEqual(len(chunks), 3)
        self.assertEqual(chunks[0]["title"], "Quadro Clinico")
        self.assertTrue(all(c["chars"] <= 400 for c in chunks))

    def test_html_to_text(self) -> None:
        self.assertEqual(html_to_text("<div><b>PA</b> &ge; 140<br>mmHg</div>"), "PA ≥ 140\nmmHg")


class TestAnkiTools(unittest.TestCase):
    def test_validate_and_render_card(self) -> None:
        payload = {
            "cards": [
                {
                    "frente": "Qual janela para trombolise no AVEi?",
                    "resposta": "Ate **4,5h** do ultimo momento assintomatico.",
                    "pontos": ["PA <= 185/110 antes da infusao", "Alteplase ou tenecteplase"],
                    "pegadinha": "Nao confundir com janela de trombectomia.",
                    "tags": ["Neurologia::AVC Isquemico", "neurologia::avc_isquemico"],
                }
            ]
        }
        ok, err = validate_cards_payload(payload)
        self.assertTrue(ok, err)
        cards = compile_cards_payload(payload)
        self.assertEqual(len(cards), 1)
        self.assertIn("<b>4,5h</b>", cards[0]["verso"])
        self.assertIn("PA ≤ 185/110", cards[0]["verso"])
        self.assertIn("Pegadinha:", cards[0]["verso"])
        self.assertEqual(cards[0]["tags"], ["Neurologia::AVC_Isquemico"])

    def test_lint_and_cloze_and_html(self) -> None:
        self.assertTrue(has_broken_cloze("{{c0::erro}}"))
        self.assertTrue(has_broken_cloze("{{c1::sem fechar"))
        self.assertFalse(has_broken_cloze("{{c1::correto::dica}}"))
        self.assertTrue(has_unbalanced_html("<div><b>aberto</div>"))
        self.assertFalse(has_unbalanced_html("<div><b>ok</b><br>fim</div>"))

        cards = [
            {"frente": "Pergunta repetida aqui", "verso": "ok", "tags": ["t1"]},
            {"frente": "Pergunta repetida aqui", "verso": "x" * 500, "tags": []},
        ]
        rep = lint_acervo(cards)
        self.assertEqual(rep["flagged_count"], 1)
        self.assertEqual(rep["issue_counts"]["EXACT_DUPLICATE"], 1)
        self.assertEqual(rep["issue_counts"]["NO_TAGS"], 1)

    def test_fts5_search_and_duplicates(self) -> None:
        cards = [
            {"frente": "Conduta inicial na hemorragia subaracnoidea aneurismatica", "verso": "Nimodipino e controle PA", "tags": ["Neuro"]},
            {"frente": "Conduta inicial na hemorragia subaracnoidea aneurismatica aguda", "verso": "TC cranio", "tags": ["Neuro"]},
            {"frente": "Tratamento de primeira linha da cetoacidose diabetica", "verso": "Hidratacao e insulina", "tags": ["Endocrino"]},
        ]
        idx = AnkiSearchIndex(cards)
        try:
            hits = idx.search("hemorragia-subaracnoidea (nimodipino)!")
            self.assertEqual(len(hits), 1)
            self.assertIn("Nimodipino", hits[0]["verso"])
        finally:
            idx.close()

        dups = find_duplicates(cards, threshold=0.75)
        self.assertEqual(len(dups), 1)
        self.assertEqual((dups[0]["index_a"], dups[0]["index_b"]), (0, 1))


class TestNotionTools(unittest.TestCase):
    def test_format_id_and_color(self) -> None:
        url = "https://www.notion.so/Meu-Resumo-1234567890abcdef1234567890abcdef?pvs=4"
        self.assertEqual(format_notion_id(url), "12345678-90ab-cdef-1234-567890abcdef")
        self.assertEqual(sanitize_color("neon_rainbow", "blue"), "blue")

    def test_rich_text_splits_over_2000(self) -> None:
        rt = to_rich_text("palavra " * 400)
        self.assertGreaterEqual(len(rt), 2)
        self.assertTrue(all(len(item["text"]["content"]) <= 2000 for item in rt))

    def test_build_blocks_and_chunk_100_and_markdown(self) -> None:
        specs = [{"tipo": "h2", "texto": "Resumo"}] + [
            {"tipo": "paragraph", "texto": f"Item {i}"} for i in range(120)
        ]
        blocks = build_notion_blocks(specs)
        self.assertEqual(len(blocks), 121)
        batches = chunk_blocks(blocks)
        self.assertEqual([len(b) for b in batches], [100, 21])
        md = blocks_to_markdown(blocks[:2])
        self.assertEqual(md, "## Resumo\nItem 0")


class TestStudyMath(unittest.TestCase):
    def test_next_review_and_summary(self) -> None:
        ref = date(2026, 12, 13)
        self.assertEqual(accuracy_pct(15, 20), 75.0)
        self.assertEqual(next_review_date(50.0, 0, base_date=ref), "2026-12-14")
        self.assertEqual(next_review_date(75.0, 0, base_date=ref), "2026-12-16")
        self.assertEqual(next_review_date(90.0, 0, base_date=ref), "2026-12-20")

        summary = compute_study_summary(
            {
                "progresso_aulas": [{"area": "Clínica Médica", "concluida": True, "proxima_revisao": "2026-12-10"}],
                "listas_questoes": [{"area": "Clínica Médica", "total": 20, "acertos": 16}],
                "erros": [{"area": "Cirurgia Geral", "resolvido": False, "proxima_revisao": "2026-12-13"}],
                "simulados": [{}],
            },
            today=ref,
        )
        self.assertEqual(summary["acuracia_geral"], 80.0)
        self.assertEqual(summary["revisoes_vencidas"], 2)
        self.assertEqual(summary["erros_abertos"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
