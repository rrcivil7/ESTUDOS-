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

    def test_compact_v4_html_for_ai_preserves_v4_classes(self) -> None:
        from backend.core.anki_free_html import compact_v4_html_for_ai

        compiled = build_free_html_card(
            {
                "frente": (
                    '<div class="v4-case"><b>Caso:</b> AR em uso de MTX.</div>'
                    '<div class="v4-center"><span class="v4-badge">CONDUTA</span>'
                    '<div class="v4-q">Qual a conduta?</div></div>'
                ),
                "verso": (
                    '<div class="v4-ans"><div class="v4-ans-title">Escalonar terapia</div>'
                    '<ul class="v4-list"><li>Degrau 1</li></ul></div>'
                    '<div class="v4-footer">Reumatologia / AR</div>'
                ),
            }
        )
        front_compact = compact_v4_html_for_ai(compiled["frente"])
        back_compact = compact_v4_html_for_ai(compiled["verso"])
        self.assertIn('class="v4-case"', front_compact)
        self.assertIn('class="v4-badge"', front_compact)
        self.assertIn('class="v4-ans"', back_compact)
        self.assertIn('class="v4-footer"', back_compact)
        self.assertNotIn("style=", back_compact)

    def test_wants_multiple_blocks_and_module_count(self) -> None:
        from backend.core.study_guardrails import count_v4_verso_modules, wants_multiple_blocks

        self.assertTrue(wants_multiple_blocks("reformular o verso sem deixar só um bloco e deixando mais claro"))
        self.assertTrue(wants_multiple_blocks("não deixar em um bloco só"))
        self.assertTrue(wants_multiple_blocks("divida o verso em 2 blocos"))
        self.assertFalse(wants_multiple_blocks("corrija a ortografia da frente"))

        single_mod = '<div class="v4-ans"><div class="v4-ans-title">A</div></div><div class="v4-footer">F</div>'
        two_mods = (
            '<div class="v4-ans"><div class="v4-ans-title">A</div></div>'
            '<div class="v4-steps-lbl">✅ CONDUTA</div>'
            '<div class="v4-steps"><ol class="v4-ol"><li>Passo 1</li></ol></div>'
            '<div class="v4-footer">F</div>'
        )
        self.assertEqual(count_v4_verso_modules(single_mod), 1)
        self.assertEqual(count_v4_verso_modules(two_mods), 2)
        self.assertEqual(count_v4_verso_modules(sanitize_free_html(single_mod)), 1)
        self.assertEqual(count_v4_verso_modules(sanitize_free_html(two_mods)), 2)

    def test_edit_v4_card_spec_rejects_single_block_and_noop_and_preserves_classes(self) -> None:
        from backend.core.ai_router import AIResponse
        from backend.core.workflows import edit_v4_card_spec

        draft = build_free_html_card(
            {
                "frente": (
                    '<div class="v4-case"><b>Caso:</b> AR em MTX mantém 6 articulações inflamadas.</div>'
                    '<div class="v4-center"><span class="v4-badge">CONDUTA</span>'
                    '<div class="v4-q">Qual a conduta imediata?</div></div>'
                ),
                "verso": (
                    '<div class="v4-ans"><div class="v4-ans-title">Escalonar terapia</div>'
                    '<ul class="v4-list"><li>Degrau 1 — Otimizar MTX</li></ul></div>'
                    '<div class="v4-footer">Reumatologia / AR</div>'
                ),
            }
        )

        captured: dict = {}

        class _FakeRouter:
            def generate_json(self, contents, **kwargs):
                captured["contents"] = contents
                validator = kwargs["validator"]
                # 1) Same card (no-op) + single block must be rejected
                ok_same, err_same = validator(
                    {"frente": draft["frente"], "verso": draft["verso"], "nota_ia": "Mudei"}
                )
                captured["ok_same"] = ok_same
                captured["err_same"] = err_same

                # 2) Different text but still 1 block must be rejected for multi-block request
                ok_one, err_one = validator(
                    {
                        "frente": draft["frente"],
                        "verso": '<div class="v4-ans"><div class="v4-ans-title">Escalonar já</div></div>',
                        "nota_ia": "Reescrevi",
                    }
                )
                captured["ok_one"] = ok_one
                captured["err_one"] = err_one

                # 3) Multi-block valid output passes
                good = {
                    "frente": draft["frente"],
                    "verso": (
                        '<div class="v4-ans"><div class="v4-ans-title">Escalonar terapia (Treat-to-Target)</div></div>'
                        '<div class="v4-steps-lbl">✅ DEGRAUS</div>'
                        '<div class="v4-steps"><ol class="v4-ol"><li><b>Degrau 1:</b> Otimizar MTX até 25 mg/sem.</li></ol></div>'
                        '<div class="v4-footer">Reumatologia / AR</div>'
                    ),
                    "nota_ia": "Separei o veredito em módulo azul e os degraus em módulo verde de conduta.",
                }
                ok_good, err_good = validator(good)
                captured["ok_good"] = ok_good
                captured["err_good"] = err_good
                return good, AIResponse(text="{}", provider="openrouter", model="fake-model", key_index=0, ttft_s=0.1, total_s=0.2)

        res = edit_v4_card_spec(
            draft,
            "reformular o verso sem deixar só um bloco e deixando mais claro",
            router=_FakeRouter(),
        )
        self.assertIn('class="v4-badge"', captured["contents"])
        self.assertIn('class="v4-ans"', captured["contents"])
        self.assertIn("MODO REFINAMENTO DE RASCUNHO V4", captured["contents"])
        self.assertFalse(captured["ok_same"])
        self.assertFalse(captured["ok_one"])
        self.assertIn("apenas 1 bloco", captured["err_one"])
        self.assertTrue(captured["ok_good"], captured["err_good"])
        self.assertIn("border-left:4px solid #43a047", res["dados"]["card"]["verso"])

    def test_v4_node_and_pills_use_inline_block_and_clean_line_height(self) -> None:
        html = sanitize_free_html(
            '<div class="v4-q"><span class="v4-pill-a">Doença A</span> '
            '<span class="v4-vs">vs</span> <span class="v4-pill-b">Doença B</span></div>'
            '<div class="v4-ans"><div class="v4-ans-title">C1q (mais forte) · C2 (mais comum)</div>'
            '<ul class="v4-list"><li>Colágeno III → I</li></ul></div>'
            '<div class="v4-flow"><span class="v4-node">↓ <b>Prostaglandinas</b></span> '
            '<b>→</b> <span class="v4-node">Vasoconstrição aferente</span>'
            '<br>↓<br><span class="v4-node">↓ <b>TFG</b></span></div>'
        )
        self.assertIn("display:block; width:fit-content; max-width:100%; background:rgba(251,140,0,0.18);", html)
        self.assertIn("margin:0 auto;", html)
        self.assertIn("color:#fb8c00; font-weight:bold; font-size:13px;", html)
        self.assertEqual(html.count(">↓</div>"), 2)
        self.assertNotIn("<b>→</b>", html)
        self.assertIn("↓ <b>TFG</b>", html)
        self.assertIn("Colágeno III → I", html)
        self.assertIn("display:inline-block; background:rgba(30,136,229,0.15);", html)
        self.assertIn("display:inline-block; background:rgba(142,36,170,0.15);", html)
        self.assertIn("line-height:1.3;", html)

    def test_v4_direct_html_system_is_compact_and_keeps_all_core_rules(self) -> None:
        from backend.core.anki_free_html import V4_DIRECT_HTML_SYSTEM

        self.assertLess(len(V4_DIRECT_HTML_SYSTEM), 6200)
        self.assertGreaterEqual(len(V4_DIRECT_HTML_SYSTEM), 2500)
        for token in (
            "ZERO OMISSÃO CLÍNICA",
            "VOLP/ABL",
            "força tensional",
            "v4-ans-title",
            "v4-table",
            "v4-trap",
            "v4-flow",
            "v4-node",
            "v4-steps",
            "v4-chips",
            "v4-mnem",
            "v4-footer",
        ):
            self.assertIn(token, V4_DIRECT_HTML_SYSTEM)

    def test_compact_v4_html_for_ai_strips_legacy_noise_and_roundtrips_flow_nodes(self) -> None:
        from backend.core.anki_free_html import compact_v4_html_for_ai

        legacy = (
            '<!-- comentario --><div id="x" dir="auto" data-pm-slice="1 1 []" style="margin:0">'
            '<font color="#111" face="Arial">Texto clínico</font>'
            '<span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;">Nó legado</span>'
            '<td colspan="2" width="120" bgcolor="#fff">Célula</td>'
            '<img src="ecg.png" width="400"></div>'
        )
        compacted = compact_v4_html_for_ai(legacy)
        self.assertNotIn("comentario", compacted)
        self.assertNotIn("<font", compacted)
        self.assertNotIn("data-pm-slice", compacted)
        self.assertNotIn('dir="auto"', compacted)
        self.assertNotIn('bgcolor=', compacted)
        self.assertIn("Texto clínico", compacted)
        self.assertIn('<span class="v4-node">Nó legado</span>', compacted)
        self.assertIn('<td colspan="2">Célula</td>', compacted)
        self.assertIn('<img src="ecg.png" width="400">', compacted)


if __name__ == "__main__":
    unittest.main()
