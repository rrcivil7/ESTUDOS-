"""Testes de integridade de estudo, indexação rápida da Coleção e Busca Inteligente com IA."""
from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.main as main_mod
from backend.core.ai_router import AIResponse
from backend.core.collection_search import CollectionIndex, ai_search_collection, clear_ai_search_cache
from backend.core.srs_engine import build_effective_agenda
from backend.core.storage import LocalJsonStore, PrefixedStorageBackend, StudyRepository, merge_card_partial


class _FakeAiRouter:
    def __init__(self, responses: list[tuple[dict, AIResponse] | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    def generate_json(self, contents, **kwargs):
        self.calls.append({"contents": contents, "kwargs": kwargs})
        if not self._responses:
            raise RuntimeError("No more fake responses")
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _fake_resp(model: str = "gemini-3-flash-preview") -> AIResponse:
    return AIResponse(
        text="{}",
        model=model,
        key_index=0,
        ttft_s=0.2,
        total_s=0.6,
        provider="gemini",
        prompt_tokens=120,
        completion_tokens=80,
    )


class TestStudySafetyAndCollectionHub(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self._env_patch = patch.dict(
            "os.environ",
            {"APP_SENHA": "", "SUPABASE_URL": "", "SUPABASE_ANON_KEY": ""},
            clear=False,
        )
        self._env_patch.start()
        self.repo = StudyRepository(LocalJsonStore(self.tmp.name))
        main_mod.reset_runtime_state(self.repo)
        self.client = TestClient(main_mod.app)

    def tearDown(self) -> None:
        main_mod.reset_runtime_state(None)
        self._env_patch.stop()
        self.tmp.cleanup()

    def test_unsuspend_restores_active_queue_and_reenters_day_rollover(self) -> None:
        suspended_card = {
            "card_id": 501,
            "note_id": 5001,
            "deck": "Clínica Médica",
            "frente": "Critérios de Duke para endocardite",
            "verso": "2 maiores, 1 maior + 3 menores ou 5 menores",
            "type": 2,
            "queue": -1,
            "due": 102,
            "ivl": 20,
            "factor": 2500,
            "lapses": 1,
            "suspended": True,
        }
        self.repo.save_acervo([suspended_card])
        self.repo.save_agenda(
            {
                "agenda_data": "2026-12-20",
                "anchor_due": 100,
                "cards": [
                    {
                        "card_id": 500,
                        "note_id": 5000,
                        "deck": "Clínica Médica",
                        "frente": "Card âncora",
                        "verso": "Resp",
                        "type": 2,
                        "queue": 2,
                        "due": 100,
                        "ivl": 10,
                    }
                ],
            }
        )

        # Reativa o card suspenso pela Coleção
        r = self.client.put(
            "/api/anki/collection/card",
            json={"card_id": 501, "suspended": False, "enqueue_edit": True},
        )
        self.assertEqual(r.status_code, 200)
        saved = r.json()["card"]
        self.assertFalse(saved["suspended"])
        self.assertEqual(saved["queue"], 2)  # Restaurado de -1 para 2 (revisão)!

        # Na virada do dia (2026-12-23 -> cutoff_due=103 >= due=102), o card reativado DEVE entrar na agenda!
        eff = build_effective_agenda(
            self.repo.load_agenda(),
            self.repo.load_anki_queue(),
            self.repo.load_acervo(),
            study_day="2026-12-23",
        )
        cids = [c["card_id"] for c in eff["cards"]]
        self.assertIn(501, cids)

        # Também garante proteção em srs_engine mesmo se registro legado tiver suspended=False + queue=-1
        legacy_unsuspended = {**suspended_card, "card_id": 502, "suspended": False, "queue": -1}
        eff2 = build_effective_agenda(
            self.repo.load_agenda(),
            self.repo.load_anki_queue(),
            [legacy_unsuspended],
            study_day="2026-12-23",
        )
        self.assertIn(502, [c["card_id"] for c in eff2["cards"]])

        # Novo card reativado restaura queue=0
        new_unsusp = merge_card_partial(
            {"card_id": 503, "type": 0, "queue": -1, "suspended": True, "frente": "Q", "verso": "A"},
            {"suspended": False},
        )
        self.assertEqual(new_unsusp["queue"], 0)

    def test_prefixed_storage_forwards_raise_on_conflict_kwargs(self) -> None:
        captured: list[dict] = []

        class _SpyBackend:
            def read_json(self, path: str, *, force_refresh: bool = False):
                return None

            def write_json(self, path: str, data, message: str, **kwargs):
                captured.append({"path": path, "kwargs": kwargs})
                return True

            def exists(self, path: str) -> bool:
                return False

        prefixed = PrefixedStorageBackend(_SpyBackend(), prefix="users/u123")
        prefixed.write_json("v2/anki_queue.json", {"ok": 1}, "msg", raise_on_conflict=True)
        self.assertEqual(captured[0]["path"], "users/u123/v2/anki_queue.json")
        self.assertTrue(captured[0]["kwargs"].get("raise_on_conflict"))

    def test_collection_fast_facets_quick_filters_pagination_and_split_cache_invalidation(self) -> None:
        long_text = "x" * 550
        cards = [
            {
                "card_id": 1,
                "note_id": 101,
                "deck": "Clínica::Nefro",
                "frente": "Qual o achado clássico da GNPE?",
                "verso": "Consumo transitório de C3 (até 8 semanas) e gibas subepiteliais.",
                "tags": ["NEF.1"],
                "type": 2,
                "queue": 2,
                "ivl": 45,
                "lapses": 3,
            },
            {
                "card_id": 2,
                "note_id": 102,
                "deck": "Cirurgia::Trauma",
                "frente": "Conduta no pneumotórax hipertensivo",
                "verso": f"{long_text} <img src='https://example.com/rx.png' />",
                "tags": [],
                "type": 0,
                "queue": 0,
                "ivl": 0,
                "lapses": 0,
            },
            {
                "card_id": 3,
                "note_id": 103,
                "deck": "GO::Obstetrícia",
                "frente": "Dose de ataque do MgSO4 no esquema Zuspan",
                "verso": "4g IV em 15-20 min, manutenção 1-2 g/h IV.",
                "tags": ["OBS.2"],
                "type": 2,
                "queue": 2,
                "ivl": 120,
                "lapses": 0,
            },
        ]
        self.repo.save_acervo(cards)

        # Paginação + deck_counts + tag_counts + previews
        r1 = self.client.get("/api/anki/collection?limit=2&offset=0").json()
        self.assertEqual(r1["total_collection"], 3)
        self.assertEqual(r1["returned"], 2)
        self.assertTrue(r1["has_more"])
        self.assertEqual(r1["deck_counts"]["Clínica::Nefro"], 1)
        self.assertEqual(r1["tag_counts"]["NEF.1"], 1)
        self.assertIn("GNPE", r1["items"][0]["front_preview"])

        # Quick filters
        self.assertEqual(
            [it["card"]["card_id"] for it in self.client.get("/api/anki/collection?quick_filter=lapses").json()["items"]],
            [1],
        )
        self.assertEqual(
            [it["card"]["card_id"] for it in self.client.get("/api/anki/collection?quick_filter=with_image").json()["items"]],
            [2],
        )
        self.assertEqual(
            [it["card"]["card_id"] for it in self.client.get("/api/anki/collection?quick_filter=long").json()["items"]],
            [2],
        )
        self.assertEqual(
            [it["card"]["card_id"] for it in self.client.get("/api/anki/collection?quick_filter=no_tags").json()["items"]],
            [2],
        )

        # Split apply com suspend DEVE invalidar cache da coleção imediatamente
        sp = self.client.post(
            "/api/anki/split/apply",
            json={
                "card": cards[1],
                "acao_original": "suspend",
                "fragmentos": [
                    {"frente": "Frag 1", "verso": "Resp 1", "deck": "Cirurgia::Trauma", "tags": ["ATLS"]}
                ],
            },
        )
        self.assertEqual(sp.status_code, 200)
        susp = self.client.get("/api/anki/collection?status=suspended").json()
        self.assertEqual([it["card"]["card_id"] for it in susp["items"]], [2])

    def test_ai_topic_search_expands_clinical_synonyms_reranks_caches_and_falls_back(self) -> None:
        clear_ai_search_cache()
        cards = [
            {
                "card_id": 10,
                "note_id": 110,
                "deck": "Clínica::Nefro",
                "frente": "Na GNPE, quanto tempo dura a queda de C3?",
                "verso": "Normaliza em até 8 semanas; se persistir > 8 semanas, biopsiar.",
                "tags": ["NEF.1"],
                "type": 2,
                "queue": 2,
            },
            {
                "card_id": 11,
                "note_id": 111,
                "deck": "Clínica::Cardio",
                "frente": "Quando fazer cardioversão elétrica na FA instável?",
                "verso": "Imediatamente com choque sincronizado.",
                "tags": ["CAR.2"],
                "type": 2,
                "queue": 2,
            },
            {
                "card_id": 12,
                "note_id": 112,
                "deck": "Clínica::Geral",
                "frente": "Como fazer o exame físico do abdome?",
                "verso": "Inspeção, ausculta, percussão e palpação.",
                "tags": ["SEM.1"],
                "type": 2,
                "queue": 2,
            },
        ]
        self.repo.save_acervo(cards)

        # 1) Busca IA por "glomerulonefrite com complemento baixo" encontra card 10 (que só tem "GNPE" e "C3"!)
        fake_router = _FakeAiRouter(
            [
                (
                    {
                        "intent_summary": "Glomerulonefrites que consomem complemento (C3/CH50)",
                        "exact_phrases": ["queda de c3"],
                        "terms": ["GNPE", "C3", "CH50", "GNDA", "biopsiar"],
                        "boost_tags": ["NEF.1"],
                        "boost_decks": ["Clínica::Nefro"],
                    },
                    _fake_resp(),
                ),
                (
                    {
                        "summary": "Encontrado 1 card sobre consumo de complemento na GNPE.",
                        "topics": ["Complemento / Biópsia"],
                        "matches": [
                            {
                                "cand_id": 0,
                                "score": 96,
                                "topic": "Complemento / Biópsia",
                                "reason": "Detalha duração da queda de C3 na GNPE e indicação de biópsia.",
                            }
                        ],
                    },
                    _fake_resp(),
                ),
            ]
        )

        with patch.object(main_mod, "ai_router", fake_router):
            r = self.client.post(
                "/api/anki/collection/ai-search",
                json={"query": "glomerulonefrite com complemento baixo"},
            )
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(body["returned"], 1)
            self.assertEqual(body["items"][0]["card"]["card_id"], 10)
            self.assertEqual(body["items"][0]["ai_score"], 96)
            self.assertEqual(body["items"][0]["ai_topic"], "Complemento / Biópsia")
            self.assertEqual(len(fake_router.calls), 2)

            # 2) Segunda chamada idêntica usa cache instantâneo (0 novas chamadas à IA!)
            r_cached = self.client.post(
                "/api/anki/collection/ai-search",
                json={"query": "glomerulonefrite com complemento baixo"},
            )
            self.assertEqual(r_cached.status_code, 200)
            self.assertTrue(r_cached.json()["cached"])
            self.assertEqual(len(fake_router.calls), 2)

        # 3) Sigla curta "FA" NÃO deve dar falso positivo em "fazer" (word boundary!)
        idx = CollectionIndex(cards, [])
        fake_fa = _FakeAiRouter(
            [
                (
                    {
                        "intent_summary": "Fibrilação atrial",
                        "exact_phrases": [],
                        "terms": ["FA", "cardioversão"],
                        "boost_tags": [],
                        "boost_decks": [],
                    },
                    _fake_resp(),
                ),
                RuntimeError("rerank timeout simulado"),  # testa fallback gracioso da etapa 3!
            ]
        )
        res_fa = ai_search_collection(idx, "FA", router=fake_fa)
        self.assertEqual([it["card"]["card_id"] for it in res_fa["items"]], [11])
        self.assertEqual(res_fa["ai_mode"], "ai_expanded")
        self.assertTrue(len(res_fa["avisos"]) >= 1)

    def test_ai_search_deep_scan_and_fallback(self):
        cards = [
            {"card_id": 21, "note_id": 21, "deck": "GO::Pré-natal", "tags": ["gestacao"], "frente": "Qual fármaco anti-hipertensivo é contraindicado na gestação?", "verso": "IECA e BRA (teratogênicos)."},
            {"card_id": 22, "note_id": 22, "deck": "Clínica::Cardio", "tags": ["has"], "frente": "Primeira linha para HAS em paciente negro sem DRC?", "verso": "BCC ou tiazídico."},
        ]
        idx = CollectionIndex(cards, [])
        fake_deep = _FakeAiRouter(
            [
                (
                    {
                        "summary": "Encontrado 1 card sobre contraindicação na gestação.",
                        "topics": ["Contraindicações"],
                        "matches": [
                            {"cand_id": 0, "score": 97, "topic": "Contraindicações", "reason": "IECA/BRA contraindicados na gestação."},
                            {"cand_id": 999, "score": 99, "topic": "Alucinado", "reason": "ID inexistente deve ser descartado."},
                        ],
                    },
                    _fake_resp(),
                )
            ]
        )
        res = ai_search_collection(idx, "contraindicação absoluta na gestação", mode="deep", router=fake_deep)
        self.assertEqual(res["search_mode"], "deep")
        self.assertEqual(res["ai_mode"], "ai_deep_scan")
        self.assertEqual(res["scanned_total"], 2)
        self.assertEqual([it["card"]["card_id"] for it in res["items"]], [21])
        # Verifica que o catálogo vai no system_instruction (para ativar cache_control ephemeral no OpenRouter)
        self.assertEqual(len(fake_deep.calls), 1)
        call_kwargs = fake_deep.calls[0]["kwargs"]
        self.assertTrue(call_kwargs["prefer_openrouter"])
        self.assertEqual(call_kwargs["task_profile"], "collection_deep_scan")
        self.assertIn("[0]", call_kwargs["system_instruction"])
        self.assertIn("[1]", call_kwargs["system_instruction"])

        # Se Varredura Completa falhar, cai graciosamente para busca rápida
        clear_ai_search_cache()
        fake_fallback = _FakeAiRouter(
            [
                RuntimeError("OpenRouter deep scan indisponível"),
                (
                    {
                        "intent_summary": "Gestação anti-hipertensivo",
                        "exact_phrases": [],
                        "terms": ["gestação", "IECA", "contraindicado"],
                        "boost_tags": ["gestacao"],
                        "boost_decks": [],
                    },
                    _fake_resp(),
                ),
                (
                    {
                        "summary": "Fallback rápido encontrou o card.",
                        "topics": ["Contraindicações"],
                        "matches": [{"cand_id": 0, "score": 92, "topic": "Contraindicações", "reason": "IECA na gestação."}],
                    },
                    _fake_resp(),
                ),
            ]
        )
        res_fb = ai_search_collection(idx, "contraindicação na gestação", mode="deep", router=fake_fallback)
        self.assertEqual(res_fb["search_mode"], "fast")
        self.assertEqual([it["card"]["card_id"] for it in res_fb["items"]], [21])
        self.assertTrue(any("fallback" in a.lower() for a in res_fb["avisos"]))
        # Verifica tetos curtos nas chamadas Google da busca rápida
        self.assertLessEqual(fake_fallback.calls[1]["kwargs"]["gemini_budget_s"], 6.0)
        self.assertLessEqual(fake_fallback.calls[2]["kwargs"]["gemini_budget_s"], 9.0)


if __name__ == "__main__":
    unittest.main()
