import json
import unittest
from unittest.mock import MagicMock, patch

from backend.core.medical_images import (
    _build_fallback_visual_ideas,
    _clean_phrase,
    _extract_card_topic_chips,
    _is_blocked_image_domain,
    search_brave_images,
    search_medical_images,
    search_serpapi_images,
    search_serper_images,
    suggest_visual_search_ideas,
)


def _mock_urlopen_json(payload: dict):
    resp = MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class TestMedicalImagesProviders(unittest.TestCase):
    def test_blocked_image_domains(self):
        self.assertTrue(_is_blocked_image_domain("https://www.shutterstock.com/image/foo.jpg"))
        self.assertTrue(_is_blocked_image_domain("https://i.pinimg.com/originals/abc.png"))
        self.assertTrue(_is_blocked_image_domain("https://media.istockphoto.com/id/123"))
        self.assertFalse(_is_blocked_image_domain("https://radiopaedia.org/images/12345"))
        self.assertFalse(_is_blocked_image_domain("https://upload.wikimedia.org/wikipedia/commons/a/ab/x.png"))

    def test_search_serper_images_filters_and_normalizes(self):
        payload = {
            "images": [
                {
                    "title": "Watermarked",
                    "imageUrl": "https://image.shutterstock.com/a.jpg",
                    "thumbnailUrl": "https://image.shutterstock.com/t.jpg",
                    "link": "https://www.shutterstock.com/image-photo/a",
                    "domain": "www.shutterstock.com",
                },
                {
                    "title": "Billroth II Diagram",
                    "imageUrl": "https://upload.wikimedia.org/b2.png",
                    "thumbnailUrl": "https://upload.wikimedia.org/b2_t.png",
                    "link": "https://commons.wikimedia.org/wiki/File:B2.png",
                    "domain": "commons.wikimedia.org",
                    "imageWidth": 800,
                    "imageHeight": 600,
                },
            ]
        }
        with patch.dict("os.environ", {"SERPER_API_KEY": "test-serper"}, clear=False):
            with patch("urllib.request.urlopen", return_value=_mock_urlopen_json(payload)) as mock_open:
                out = search_serper_images("Billroth II diagram", limit=10, lang="en")
                req = mock_open.call_args[0][0]
                body = json.loads(req.data.decode("utf-8"))
                self.assertEqual(body["gl"], "us")
                self.assertEqual(body["hl"], "en")
                self.assertEqual(req.get_header("X-api-key"), "test-serper")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["title"], "Billroth II Diagram")
        self.assertEqual(out[0]["source"], "Google · commons.wikimedia.org")
        self.assertEqual(out[0]["width"], 800)

    def test_search_serpapi_images_filters_and_normalizes(self):
        payload = {
            "images_results": [
                {
                    "title": "Pinterest noise",
                    "original": "https://i.pinimg.com/pin.jpg",
                    "thumbnail": "https://i.pinimg.com/pin_t.jpg",
                    "link": "https://br.pinterest.com/pin/123/",
                },
                {
                    "title": "STEMI ECG",
                    "original": "https://litfl.com/stemi.jpg",
                    "thumbnail": "https://litfl.com/stemi_t.jpg",
                    "link": "https://litfl.com/stemi-ecg/",
                    "original_width": 1024,
                    "original_height": 512,
                },
            ]
        }
        with patch.dict("os.environ", {"SERPAPI_KEY": "test-serpapi"}, clear=False):
            with patch("backend.core.medical_images._http_get_json", return_value=payload) as mock_get:
                out = search_serpapi_images("STEMI ECG", limit=10, lang="en")
                called_url = mock_get.call_args[0][0]
                self.assertIn("engine=google_images", called_url)
                self.assertIn("gl=us", called_url)
                self.assertIn("hl=en", called_url)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["title"], "STEMI ECG")
        self.assertEqual(out[0]["source"], "Google · litfl.com")

    def test_search_brave_images_respects_lang_and_filter(self):
        payload = {
            "results": [
                {
                    "title": "Blocked",
                    "url": "https://www.alamy.com/stock.html",
                    "properties": {"url": "https://c8.alamy.com/x.jpg"},
                    "thumbnail": {"src": "https://c8.alamy.com/xt.jpg"},
                },
                {
                    "title": "Good Image",
                    "url": "https://radiopaedia.org/cases/1",
                    "properties": {"url": "https://prod-images.radiopaedia.org/1.jpg", "width": 600, "height": 400},
                    "thumbnail": {"src": "https://prod-images.radiopaedia.org/1_t.jpg"},
                },
            ]
        }
        with patch.dict("os.environ", {"BRAVE_API_KEY": "test-brave"}, clear=False):
            with patch("urllib.request.urlopen", return_value=_mock_urlopen_json(payload)) as mock_open:
                out = search_brave_images("pneumothorax xray", limit=10, lang="en")
                req = mock_open.call_args[0][0]
                self.assertIn("search_lang=en", req.full_url)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["source"], "Brave · radiopaedia.org")

    def test_cascade_serper_then_serpapi_then_brave(self):
        env = {
            "SERPER_API_KEY": "k1",
            "SERPAPI_KEY": "k2",
            "BRAVE_API_KEY": "k3",
            "GOOGLE_CSE_KEY": "",
            "GOOGLE_CSE_CX": "",
        }
        serpapi_item = [
            {
                "id": "sa_1",
                "source": "Google · litfl.com",
                "title": "ECG",
                "caption": "ECG",
                "thumb_url": "https://litfl.com/t.jpg",
                "image_url": "https://litfl.com/i.jpg",
                "page_url": "https://litfl.com/",
                "width": 500,
                "height": 300,
            }
        ]
        with patch.dict("os.environ", env, clear=False):
            with patch("backend.core.medical_images.search_serper_images", return_value=[]) as m_serper, \
                 patch("backend.core.medical_images.search_serpapi_images", return_value=serpapi_item) as m_serpapi, \
                 patch("backend.core.medical_images.search_brave_images") as m_brave:
                res = search_medical_images("<b>IAM com supra</b>", "ECG supra ST", limit=24, lang="en")
        m_serper.assert_called_once()
        m_serpapi.assert_called_once()
        m_brave.assert_not_called()
        self.assertEqual(res["provider_used"], "Google Imagens (SerpApi)")
        self.assertTrue(res["google_configured"])
        self.assertEqual(res["configured_providers"]["serper"], True)
        self.assertEqual(res["configured_providers"]["serpapi"], True)
        self.assertEqual(len(res["results"]), 1)

    def test_medical_source_merges_openi_and_wikimedia(self):
        wm = [{"id": "wm_1", "source": "Wikimedia Commons", "image_url": "https://wm/1.png", "title": "A"}]
        nih = [{"id": "nih_1", "source": "Open-i / NIH (PubMed)", "image_url": "https://nih/1.png", "title": "B"}]
        with patch("backend.core.medical_images._search_wikimedia_relaxed", return_value=wm), \
             patch("backend.core.medical_images.search_openi_nih", return_value=nih):
            res = search_medical_images("Ulcera gastrica", "Billroth II", source="medical", lang="en")
        self.assertEqual(res["provider_used"], "Open-i / NIH + Wikimedia")
        urls = [x["image_url"] for x in res["results"]]
        self.assertIn("https://wm/1.png", urls)
        self.assertIn("https://nih/1.png", urls)

    def test_topic_chips_prefer_answer_heading_and_never_truncate_mid_word(self):
        frente = (
            "<div>Na pancreatite crônica com dor refratária e "
            "<b>ducto de Wirsung dilatado &gt; 7 mm</b>, qual é a cirurgia de escolha?</div>"
        )
        verso = (
            "<h2>Cirurgia de Puestow</h2>"
            "<p>Pancreatojejunostomia longitudinal látero-lateral em Y de Roux "
            "(<b>Partington-Rochelle</b>).</p>"
        )
        base, chips = _extract_card_topic_chips(frente, verso)
        self.assertEqual(base, "Cirurgia de Puestow")
        self.assertTrue(all(len(c) <= 52 for c in chips))
        self.assertTrue(all("dila " not in c.lower() for c in chips))
        self.assertFalse(any("esquema medicina" in c.lower() for c in chips))
        # _clean_phrase cuts cleanly at word boundary
        cleaned = _clean_phrase("Na pancreatite crônica com dor refratária e ducto de Wirsung dilatado", 42)
        self.assertFalse(cleaned.endswith("dila"))
        self.assertFalse(cleaned.lower().startswith("na "))

    def test_english_suggestions_do_not_mix_portuguese_topic_chips(self):
        frente = "Na pancreatite crônica com dor refratária e <b>ducto de Wirsung dilatado</b>, qual é a cirurgia?"
        verso = "<h2>Cirurgia de Puestow</h2><p><b>Partington-Rochelle</b></p>"
        ai_resp = json.dumps({
            "queries": [
                "Puestow procedure surgery",
                "longitudinal pancreatojejunostomy diagram",
                "chronic pancreatitis surgery anatomy",
            ]
        })
        item = [{
            "id": "s_1",
            "source": "Google · en.wikipedia.org",
            "title": "Puestow procedure",
            "caption": "Puestow procedure",
            "thumb_url": "https://example.com/t.jpg",
            "image_url": "https://example.com/i.jpg",
            "page_url": "https://en.wikipedia.org/wiki/Puestow_procedure",
            "width": 600,
            "height": 400,
        }]
        with patch.dict("os.environ", {"SERPER_API_KEY": "k1"}, clear=False):
            with patch("backend.core.medical_images.search_serper_images", return_value=item):
                res = search_medical_images(frente, verso, query="", ai_call=lambda _: ai_resp, lang="en")
        self.assertEqual(res["query_used"], "Puestow procedure surgery")
        self.assertFalse(any("pancreatite" in q.lower() for q in res["queries"]))
        self.assertFalse(any("esquema" in q.lower() for q in res["queries"]))

    def test_visual_doubt_fallback_identifies_wirsung_and_puestow(self):
        frente = (
            "<div>Na pancreatite crônica com dor refratária e "
            "<b>ducto de Wirsung dilatado &gt; 7 mm</b>, qual é a cirurgia de escolha?</div>"
        )
        verso = (
            "<h2>Cirurgia de Puestow</h2>"
            "<p>Pancreatojejunostomia longitudinal em Y de Roux. "
            "Diferencial: com massa na cabeça prefere-se a <b>técnica de Frey</b>.</p>"
        )
        ideas = _build_fallback_visual_ideas(frente, verso, lang="pt-br")
        queries = [i["query"].lower() for i in ideas]
        self.assertTrue(any("puestow" in q for q in queries))
        self.assertTrue(any("wirsung" in q for q in queries))
        self.assertTrue(all(i["label"] and i["reason"] for i in ideas))

    def test_pt_br_search_uses_ai_visual_doubt_ideas(self):
        frente = "Na pancreatite crônica com <b>ducto de Wirsung dilatado > 7 mm</b>, qual a cirurgia?"
        verso = "<h2>Cirurgia de Puestow</h2>"
        captured_prompts: list[str] = []

        def fake_ai(prompt: str) -> str:
            captured_prompts.append(prompt)
            return json.dumps({
                "ideas": [
                    {
                        "label": "Wirsung dilatado",
                        "reason": "Mostra como fica a dilatação ductal > 7 mm na imagem",
                        "query": "ducto de Wirsung dilatado pancreatite crônica esquema",
                    },
                    {
                        "label": "Cirurgia de Puestow",
                        "reason": "Esquema da pancreatojejunostomia longitudinal em Y de Roux",
                        "query": "cirurgia de Puestow pancreatojejunostomia esquema",
                    },
                ]
            })

        item = [{
            "id": "s_pt",
            "source": "Google · example.com.br",
            "title": "Ducto de Wirsung",
            "caption": "Ducto de Wirsung",
            "thumb_url": "https://example.com.br/t.jpg",
            "image_url": "https://example.com.br/i.jpg",
            "page_url": "https://example.com.br/wirsung",
            "width": 600,
            "height": 400,
        }]
        with patch.dict("os.environ", {"SERPER_API_KEY": "k1"}, clear=False):
            with patch("backend.core.medical_images.search_serper_images", return_value=item):
                res = search_medical_images(frente, verso, query="", ai_call=fake_ai, lang="pt-br")

        self.assertEqual(len(captured_prompts), 1)
        self.assertIn("PORTUGUES DO BRASIL", captured_prompts[0])
        self.assertIn("DÚVIDA", captured_prompts[0])
        self.assertEqual(res["query_used"], "ducto de Wirsung dilatado pancreatite crônica esquema")
        self.assertEqual(res["suggestions"][0]["label"], "Wirsung dilatado")
        self.assertIn("7 mm", res["suggestions"][0]["reason"])
        ideas_from_helper = suggest_visual_search_ideas(frente, verso, lang="pt-br", ai_call=fake_ai)
        self.assertEqual(len(ideas_from_helper) >= 2, True)

    def test_never_pads_ai_ideas_with_template_detalhes_fallback(self):
        frente = "<div>Qual o tratamento cirúrgico do <b>pseudocisto pancreático</b>?</div>"
        verso = (
            "<div><b>Detalhes</b>: derivação interna.</div>"
            "<div><b>Cistojejunostomia em Y de Roux</b> e <b>Cistogastrostomia</b>.</div>"
        )

        # Mesmo no fallback puro sem IA, "Detalhes" NUNCA pode virar tópico nem query!
        fb = _build_fallback_visual_ideas(frente, verso, lang="pt-br")
        self.assertFalse(any("detalhes" in (i["query"] + " " + i["label"]).lower() for i in fb))

        # Quando a IA devolve 2 ideias, o código NUNCA pode completar até 4 com fallback regex
        ai_resp = json.dumps({
            "ideas": [
                {
                    "label": "Cistojejunostomia em Y de Roux",
                    "reason": "Mostra a anastomose do pseudocisto pancreático com o jejuno",
                    "query_en": "Roux-en-Y cystojejunostomy pancreatic pseudocyst diagram",
                    "query_pt": "cistojejunostomia pseudocisto pancreático esquema",
                    "exclude_terms": ["bariatric", "gastric bypass"],
                    "modality": "surgical_diagram",
                },
                {
                    "label": "Cistogastrostomia endoscópica",
                    "reason": "Drenagem transmural do pseudocisto para o estômago",
                    "query_en": "endoscopic cystogastrostomy pancreatic pseudocyst",
                    "query_pt": "cistogastrostomia endoscópica pseudocisto pancreático",
                    "modality": "surgical_diagram",
                },
            ]
        })
        ideas = suggest_visual_search_ideas(frente, verso, lang="auto", ai_call=lambda _: ai_resp)
        self.assertEqual(len(ideas), 2)
        self.assertEqual(ideas[0]["query_en"], "Roux-en-Y cystojejunostomy pancreatic pseudocyst diagram")
        self.assertFalse(any("detalhes" in i["label"].lower() for i in ideas))

    def test_collision_filter_rejects_bariatric_and_promotes_medical_authority(self):
        from backend.core.medical_images import rerank_and_filter_results

        frente = "Qual o tratamento cirúrgico do pseudocisto pancreático não aderido ao estômago?"
        verso = "<b>Cistojejunostomia em Y de Roux</b>"
        ai_resp = json.dumps({
            "ideas": [
                {
                    "label": "Cistojejunostomia em Y de Roux",
                    "reason": "Mostra derivação do pseudocisto para alça jejunal",
                    "query_en": "Roux-en-Y cystojejunostomy pancreatic pseudocyst diagram",
                    "query_pt": "cistojejunostomia pseudocisto pancreático esquema",
                    "exclude_terms": ["bariatric", "gastric bypass", "bariátrica", "gastroplastia"],
                    "must_match_any": ["pseudocyst", "cystojejunostomy", "pancreas"],
                    "modality": "surgical_diagram",
                }
            ]
        })
        raw_serper = [
            {
                "id": "bad_1",
                "source": "Google · enfermagemilustrada.com",
                "title": "Gastroplastia em Y de Roux - Cirurgia Bariátrica",
                "caption": "Gastroplastia em Y de Roux",
                "thumb_url": "https://enfermagemilustrada.com/t1.jpg",
                "image_url": "https://enfermagemilustrada.com/bariatrica.jpg",
                "page_url": "https://enfermagemilustrada.com/gastroplastia-y-de-roux/",
                "width": 800,
                "height": 800,
            },
            {
                "id": "bad_2",
                "source": "Google · embarcados.com.br",
                "title": "Diagrama esquemático eletrônico",
                "caption": "Circuito",
                "thumb_url": "https://embarcados.com.br/t.png",
                "image_url": "https://embarcados.com.br/c.png",
                "page_url": "https://embarcados.com.br/diagrama",
                "width": 600,
                "height": 400,
            },
            {
                "id": "good_1",
                "source": "Google · pmc.ncbi.nlm.nih.gov",
                "title": "Roux-en-Y cystojejunostomy for pancreatic pseudocyst",
                "caption": "Surgical diagram of pancreatic pseudocyst drainage",
                "thumb_url": "https://pmc.ncbi.nlm.nih.gov/t.jpg",
                "image_url": "https://pmc.ncbi.nlm.nih.gov/fig1.jpg",
                "page_url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC12345/",
                "width": 900,
                "height": 700,
            },
        ]
        captured_queries: list[str] = []

        def fake_serper(q, limit=24, lang="en"):
            captured_queries.append(q)
            return raw_serper if lang == "en" else []

        with patch.dict("os.environ", {"SERPER_API_KEY": "k1"}, clear=False):
            with patch("backend.core.medical_images.search_serper_images", side_effect=fake_serper):
                res = search_medical_images(frente, verso, query="", ai_call=lambda _: ai_resp, lang="auto")

        self.assertTrue(any("-bariatric" in q for q in captured_queries))
        self.assertEqual(len(res["results"]), 1)
        self.assertEqual(res["results"][0]["id"], "good_1")
        self.assertEqual(res["results"][0]["trust_tier"], "high")
        self.assertEqual(len(res["rejected_results"]), 1)
        self.assertEqual(res["rejected_results"][0]["id"], "bad_1")

        # Também testa rerank_and_filter_results direto
        kept, rej = rerank_and_filter_results(raw_serper, query="cystojejunostomy", exclude_terms=["gastroplastia"])
        self.assertEqual([x["id"] for x in kept], ["good_1"])
        self.assertEqual([x["id"] for x in rej], ["bad_1"])

    def test_vlm_vision_verification_promotes_exact_and_rejects_wrong(self):
        from backend.core.medical_images import verify_results_with_vision

        cands = [
            {"id": "c1", "title": "Bypass", "source": "Blog", "thumb_url": "https://x.test/1.jpg", "image_url": "https://x.test/1.jpg", "page_url": "https://x.test/1"},
            {"id": "c2", "title": "Cystojejunostomy", "source": "NIH", "thumb_url": "https://x.test/2.jpg", "image_url": "https://x.test/2.jpg", "page_url": "https://x.test/2"},
            {"id": "c3", "title": "Pancreas anatomy", "source": "Wiki", "thumb_url": "https://x.test/3.jpg", "image_url": "https://x.test/3.jpg", "page_url": "https://x.test/3"},
        ]

        fake_vision_resp = json.dumps({
            "evaluations": [
                {"index": 1, "verdict": "reject", "reason": "Mostra cirurgia bariátrica (tema errado)"},
                {"index": 2, "verdict": "exact", "reason": "Mostra cistojejunostomia em Y de Roux"},
                {"index": 3, "verdict": "related", "reason": "Anatomia geral do pâncreas"},
            ]
        })
        with patch("backend.core.medical_images._download_image_bytes", return_value=(b"\xff\xd8\xff\xe0fake", "image/jpeg")):
            ordered, rejected, verified = verify_results_with_vision(
                "Pseudocisto pancreático",
                "Cistojejunostomia em Y de Roux",
                query="cystojejunostomy diagram",
                candidates=cands,
                vision_call=lambda _parts: fake_vision_resp,
            )

        self.assertTrue(verified)
        self.assertEqual([x["id"] for x in ordered], ["c2", "c3"])
        self.assertEqual(ordered[0]["ai_verdict"], "exact")
        self.assertEqual(ordered[1]["ai_verdict"], "related")
        self.assertEqual([x["id"] for x in rejected], ["c1"])
        self.assertEqual(rejected[0]["ai_verdict"], "reject")

    def test_batch_triage_and_personal_library_ranking(self):
        from backend.core.medical_images import (
            extract_seed_library_from_cards,
            filter_and_rank_library_items,
            triage_batch_cards_for_images,
        )

        cards = [
            {"id": "d1", "frente": "Qual a dose de amoxicilina?", "verso": "50 mg/kg/dia"},
            {"id": "d2", "frente": "Qual o achado no ECG do IAM com supra?", "verso": "Supradesnivelamento ST"},
        ]
        triaged = triage_batch_cards_for_images(cards, ai_call=None)
        self.assertEqual(triaged[0]["id"], "d2")
        self.assertEqual(triaged[0]["needs_image"], "high")
        self.assertEqual(triaged[1]["id"], "d1")
        self.assertEqual(triaged[1]["needs_image"], "low")

        seed_cards = [
            {
                "frente": "<b>Pseudocisto pancreático</b>",
                "verso": '<img src="https://cdn.example.com/p1.jpg" alt="Cistojejunostomia em Y de Roux" />',
                "tags": ["Cirurgia::Pancreas"],
            },
            {
                "frente": "<b>ECG IAM</b>",
                "verso": '<img src="https://cdn.example.com/ecg.png" alt="Supra ST anterior" />',
                "tags": ["Cardio::ECG"],
            },
        ]
        seeded = extract_seed_library_from_cards(seed_cards)
        self.assertEqual(len(seeded), 2)
        ranked = filter_and_rank_library_items(
            seeded,
            query="",
            frente="Tratamento do pseudocisto pancreático",
            verso="Cistojejunostomia",
        )
        self.assertEqual(ranked[0]["image_url"], "https://cdn.example.com/p1.jpg")
        self.assertTrue(ranked[0]["context_match"])


if __name__ == "__main__":
    unittest.main()
