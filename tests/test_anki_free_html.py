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

    def test_semantic_v4_modules_compile_cleanly(self) -> None:
        html = sanitize_free_html(
            '<div class="v4-ans"><div class="v4-ans-title">Miofibroblasto · III → I</div>'
            '<ul class="v4-list"><li><b>Teto:</b> ~80%</li></ul></div>'
            '<table class="v4-split"><tr>'
            '<td class="v4-col-ok"><div class="v4-col-title-ok">✅ ENTRA</div><div class="v4-pill-ok">💊 Ok</div></td>'
            '<td class="v4-col-no"><div class="v4-col-title-no">⛔ FORA</div><div class="v4-pill-no">💊 Não</div></td>'
            '</tr></table>'
            '<div class="v4-footer">Cirurgia / Cicatrização</div>'
        )
        self.assertIn("border-left:4px solid #1e88e5", html)
        self.assertIn("color:#1e88e5", html)
        self.assertIn("border-top:3px solid #43a047", html)
        self.assertNotIn("border:1px solid rgba(128,128,128,0.3)", html)
        self.assertIn("opacity:0.6", html)

    def test_case_list_is_block_and_footer_not_duplicated(self) -> None:
        card = build_free_html_card(
            {
                "frente": (
                    '<div class="v4-center"><span class="v4-badge">ESCORE</span>'
                    '<div class="v4-case"><b>Caso:</b> Trauma:<ul class="v4-list"><li>FC 135</li><li>PA 80x50</li></ul></div>'
                    '<div class="v4-q">Qual a classe?</div></div>'
                ),
                "verso": (
                    '<div class="v4-ans"><div class="v4-ans-title">Classe III</div>'
                    '<ul class="v4-list"><li>Perda 31–40%</li></ul></div>'
                    '<div class="v4-footer">Cirurgia / Trauma</div>'
                ),
                "rodape": "Cirurgia › Trauma",
            }
        )
        self.assertIn("display:block; text-align:left;", card["frente"])
        self.assertNotIn("display:inline-block; text-align:left;", card["frente"])
        self.assertNotIn("Cirurgia › Trauma", card["verso"])
        self.assertEqual(card["verso"].count("opacity:0.6"), 1)

    def test_downscale_vision_image_and_conditional_attach(self) -> None:
        import pymupdf
        from backend.core.workflows import _downscale_vision_image, _should_attach_card_vision

        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1600, 1200), 1)
        big_png = pix.tobytes("png")
        out_bytes, out_mime = _downscale_vision_image(big_png, "image/png", max_side=768)
        self.assertEqual(out_mime, "image/jpeg")
        with pymupdf.open(stream=out_bytes, filetype="jpeg") as doc:
            rect = doc[0].rect
            self.assertLessEqual(max(rect.width, rect.height), 768.5)

        self.assertFalse(_should_attach_card_vision("encurte o texto", "", is_simple_edit=False, has_front_text=True))
        self.assertTrue(_should_attach_card_vision("corrija a legenda da imagem", "", is_simple_edit=False, has_front_text=True))
        self.assertTrue(_should_attach_card_vision("", "", is_simple_edit=False, has_front_text=True))
        self.assertTrue(_should_attach_card_vision("encurte", "", is_simple_edit=False, has_front_text=False))


if __name__ == "__main__":
    unittest.main()
