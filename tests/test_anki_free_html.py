import unittest
from backend.core.anki_free_html import build_free_html_card, parse_free_html_json, sanitize_free_html


class TestAnkiFreeHtml(unittest.TestCase):
    def test_inline_classes_and_table_preserved(self) -> None:
        html = sanitize_free_html(
            '<div class="v4-ans"><b>Colangite</b></div>'
            '<table class="v4-table"><tr><th>Grau</th><th>Critério</th></tr>'
            '<tr><td>I</td><td>Sem critérios</td></tr>'
            '<tr><td>II</td><td>▸ Febre<br>▸ GB &gt; 12k</td></tr>'
            '<tr><td>III</td><td>Choque</td></tr></table>'
            '<script>alert(1)</script>'
        )
        self.assertNotIn("<script", html.lower())
        self.assertIn("border-collapse:collapse", html)
        self.assertIn(">III</td>", html)
        self.assertIn("▸ Febre<br>▸ GB &gt; 12k", html)

    def test_build_card_preserves_images(self) -> None:
        card = build_free_html_card(
            {"frente": '<div class="v4-q">Qual o grau?</div>', "verso": '<div class="v4-ans">Grau III</div>'},
            preserved_front_imgs=['<img src="x.png">'],
        )
        self.assertIn('<img src="x.png">', card["frente"])
        self.assertEqual(card["modo_render"], "html_livre")

    def test_parse_json_markdown_fence(self) -> None:
        parsed = parse_free_html_json('```json\n{"frente":"A","verso":"B"}\n```')
        self.assertEqual(parsed["frente"], "A")


if __name__ == "__main__":
    unittest.main()
