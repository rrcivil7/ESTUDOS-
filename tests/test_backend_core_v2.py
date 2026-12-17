from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from backend.core.ai_router import AIRouter
from backend.core.anki_v4_compiler import compile_v4_card, export_v4_plaintext_strict
from backend.core.notion_client import NotionAPIError, NotionClient, UnsupportedNotionBlocksError
from backend.core.notion_tools import build_notion_blocks, detect_unsupported_blocks
from backend.core.storage import LocalJsonStore, StudyRepository, new_card_fingerprint
from backend.core.workflows import (
    build_notion_live_step,
    generate_v4_from_question_image,
    optimize_notion_content,
    optimize_v4_card,
    polish_and_audit_notion_doc,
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


class TestFailClosedStorage(unittest.TestCase):
    def test_granular_ack_keeps_unconfirmed_and_repeats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = StudyRepository(LocalJsonStore(Path(tmp)))
            new_a = {"frente": "FA", "verso": "VA"}
            new_b = {"frente": "FB", "verso": "VB"}
            repo.save_anki_queue(
                {
                    "respostas_pendentes": [
                        {"card_id": 10, "ease": 1},
                        {"card_id": 10, "ease": 3},
                        {"card_id": 20, "ease": 3},
                    ],
                    "edicoes_pendentes": [
                        {"note_id": 100, "frente": "F", "verso": "V"},
                        {"note_id": 200, "frente": "F2", "verso": "V2"},
                    ],
                    "novos_pendentes": [new_a, new_b],
                }
            )
            res = repo.ack_anki_queue(
                applied_answers=[{"card_id": 10, "ease": 1}],
                applied_note_ids=[100],
                applied_new_fingerprints=[new_card_fingerprint(new_a)],
            )
            self.assertEqual(res["removed"], {"respostas": 1, "edicoes": 1, "novos": 1})
            self.assertEqual(res["remaining"], {"respostas": 2, "edicoes": 1, "novos": 1})
            self.assertEqual(res["queue"]["respostas_pendentes"][0], {"card_id": 10, "ease": 3})
            self.assertEqual(res["queue"]["novos_pendentes"], [new_b])

    def test_snapshot_roundtrip_and_traversal_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = StudyRepository(LocalJsonStore(Path(tmp)))
            path = repo.save_notion_snapshot("1234abcd-5678", "Aula", [{"id": "b1"}])
            self.assertTrue(path.startswith("v2/notion_snapshots/"))
            loaded = repo.load_notion_snapshot("1234abcd-5678")
            self.assertEqual(loaded["blocks"], [{"id": "b1"}])
            with self.assertRaises(ValueError):
                repo.save_notion_snapshot("../evil", "x", [])


class TestFailClosedAnkiV4(unittest.TestCase):
    def test_blocks_empty_front_and_reports_dropped_module(self) -> None:
        bad = compile_v4_card({"frente": {"tipo": "direta", "pergunta": ""}, "modulos": [{"tipo": "resposta", "titulo": "X"}]})
        self.assertIn("EMPTY_FRONT", bad["violations"])
        self.assertNotIn("Pergunta", bad["frente"])

        trimmed = compile_v4_card(
            {
                "frente": {"tipo": "direta", "pergunta": "A | B; teste?"},
                "modulos": [
                    {"tipo": "resposta", "titulo": "R"},
                    {"tipo": "chips", "itens": ["1", "2"]},
                    {"tipo": "conduta", "passos": ["P1"]},
                    {"tipo": "mnemonico", "texto": "Sobra"},
                ],
            }
        )
        self.assertEqual(trimmed["violations"], [])
        joined = " ".join(trimmed["avisos"])
        self.assertIn("excedente", joined)
        self.assertIn("'|'", joined)
        self.assertIn("';'", joined)

        exp = export_v4_plaintext_strict([bad, trimmed, {"frente": "X | Y", "verso": "Z"}])
        self.assertEqual(exp["exported"], 1)
        self.assertEqual([b["index"] for b in exp["blocked"]], [1, 3])
        self.assertTrue(exp["avisos"])


class TestFailClosedNotion(unittest.TestCase):
    def test_blocks_unsupported_types_and_snapshots_before_delete(self) -> None:
        raw = [
            {"id": "b1", "type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "Ok"}]}},
            {"id": "b2", "type": "child_database"},
            {"id": "b3", "type": "toggle", "_children": [{"id": "b4", "type": "pdf"}]},
        ]
        unsup = detect_unsupported_blocks(raw)
        self.assertEqual({u["type"] for u in unsup}, {"child_database", "pdf"})

        client = NotionClient(token="ntn_fake", min_interval_s=0.0)
        events: list[str] = []
        client.get_block_children = lambda pid, recursive=False, max_depth=0: raw  # type: ignore[method-assign]
        client.request = lambda m, p, b=None: events.append(f"{m}:{p}") or {}  # type: ignore[method-assign]

        with self.assertRaises(UnsupportedNotionBlocksError):
            client.replace_page_preserving_images("1234567890abcdef1234567890abcdef", build_notion_blocks([{"tipo": "paragraph", "texto": "Novo"}]), [])
        self.assertEqual(events, [])

        safe_raw = [{"id": "b1", "type": "paragraph", "paragraph": {"rich_text": []}}]
        client.get_block_children = lambda pid, recursive=False, max_depth=0: safe_raw  # type: ignore[method-assign]
        client.append_blocks = lambda pid, blks: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]
        with self.assertRaises(NotionAPIError) as ctx:
            client.replace_page_preserving_images(
                "1234567890abcdef1234567890abcdef",
                build_notion_blocks([{"tipo": "paragraph", "texto": "Novo"}]),
                [],
                snapshot_callback=lambda blks: events.append("SNAPSHOT") or "v2/notion_snapshots/abc.json",
            )
        self.assertEqual(events[0], "SNAPSHOT")
        self.assertIn("v2/notion_snapshots/abc.json", str(ctx.exception))


class TestFailClosedWorkflows(unittest.TestCase):
    def test_image_only_card_pauses_without_calling_ai(self) -> None:
        called = []
        r = AIRouter(
            client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: called.append(m) or json.dumps({"cards": [{"frente": "Analise ECG", "modulos": [{"tipo": "resposta", "titulo": "FA"}]}]})),
            clock=lambda: 1000.0,
        )
        card = {"frente": '<img src="ecg.png">', "verso": "FA", "tags": ["Cardio"]}
        paused = optimize_v4_card(card, keys=["k1_xxxx"], router=r)
        self.assertTrue(paused["aguardando_respostas"])
        self.assertEqual(paused["perguntas_pendentes"][0]["id"], "foco_imagem")
        self.assertEqual(called, [])

        resumed = optimize_v4_card(card, forcar_continuar=True, keys=["k1_xxxx"], router=r)
        self.assertFalse(resumed["aguardando_respostas"])
        self.assertIn("ecg.png", resumed["dados"]["card"]["frente"])
        self.assertTrue(resumed["avisos"])

    def test_question_divergent_key_and_ilegivel_pause(self) -> None:
        replies = [
            json.dumps({"ilegivel": True, "motivo_ilegivel": "Print borrado", "cards": []}),
            json.dumps({
                "ilegivel": False,
                "divergencia_gabarito": True,
                "gabarito_sugerido_ia": "D",
                "motivo_divergencia": "Supra em D2/D3/aVF",
                "gabarito_identificado": "A",
                "raciocinio_curto": "Resumo",
                "cards": [{"frente": "IAM inferior?", "modulos": [{"tipo": "resposta", "titulo": "CD"}]}],
            }),
        ]
        r = AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: replies.pop(0)), clock=lambda: 1000.0)
        p1 = generate_v4_from_question_image(b"img", keys=["k1_xxxx"], router=r)
        self.assertTrue(p1["aguardando_respostas"])
        self.assertEqual(p1["perguntas_pendentes"][0]["id"], "transcricao_questao")

        p2 = generate_v4_from_question_image(b"img", gabarito_informado="A", keys=["k1_xxxx"], router=r)
        self.assertTrue(p2["aguardando_respostas"])
        self.assertEqual(p2["perguntas_pendentes"][0]["id"], "decisao_gabarito")

    def test_live_touched_indices_protected_toc_and_failover_aviso(self) -> None:
        def handler(model, contents, config):
            if model == "gemini-4-hydrogen":
                raise RuntimeError("503 UNAVAILABLE")
            return json.dumps({"acao": "replace_index", "indice": 0, "blocos_novos": [{"tipo": "h2", "texto": "Novo"}]})

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        out = build_notion_live_step(
            {"titulo": "Ciclo", "blocos": [{"tipo": "toc"}, {"tipo": "h2", "texto": "Intro"}]},
            tema_aula="Ciclo",
            novo_topico="Fase lútea",
            keys=["k1_xxxx"],
            router=r,
        )
        self.assertEqual(out["dados"]["touched_indices"], [2])
        self.assertEqual(out["dados"]["acao_aplicada"], "append_protected")

        r2 = AIRouter(
            client_factory=lambda k, t: _FakeClient(
                lambda m, c, cfg: json.dumps({
                    "acao": "replace_range",
                    "indice": 1,
                    "indice_fim": 2,
                    "blocos_novos": [{"tipo": "columns", "colunas": [{"titulo": "A", "itens": ["1"]}, {"titulo": "B", "itens": ["2"]}]}],
                })
            ),
            clock=lambda: 1000.0,
        )
        merged_cols = build_notion_live_step(
            {"titulo": "Ciclo", "blocos": [{"tipo": "toc"}, {"tipo": "h2", "texto": "A"}, {"tipo": "paragraph", "texto": "1"}]},
            tema_aula="Ciclo",
            novo_topico="Comparar com B: 2",
            keys=["k1_xxxx"],
            router=r2,
        )
        self.assertEqual(merged_cols["dados"]["acao_aplicada"], "replace_range")
        self.assertEqual(merged_cols["dados"]["touched_indices"], [1])
        self.assertEqual(len(merged_cols["dados"]["doc"]["blocos"]), 2)
        self.assertEqual(out["telemetria"]["failovers"], 1)
        self.assertGreaterEqual(len(out["avisos"]), 2)

        opt = optimize_notion_content(
            "Texto",
            unsupported_blocks=[{"id": "x", "type": "child_database"}],
            keys=["k1_xxxx"],
            router=AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: json.dumps({"titulo": "T", "blocos": [{"tipo": "toc"}, {"tipo": "paragraph", "texto": "Ok"}]})), clock=lambda: 1000.0),
        )
        self.assertFalse(opt["dados"]["can_replace_original"])
        self.assertIn("child_database", " ".join(opt["avisos"]))

    def test_polish_preserves_live_anchor_strips_latex_and_warns_shrink(self) -> None:
        orig_doc = {
            "titulo": "SCA",
            "blocos": [
                {"tipo": "h2", "texto": "Troponina e conduta"},
                {"tipo": "paragraph", "texto": "Texto clinico detalhado " * 20},
                {"tipo": "image_anchor", "ref": "IMG_NEW_1", "caption": "ECG"},
            ],
        }
        replies = [
            json.dumps({"titulo": "SCA", "blocos": [{"tipo": "paragraph", "texto": "Sem imagem"}]}),
            json.dumps({
                "titulo": "SCA",
                "blocos": [
                    {"tipo": "h1", "texto": "SCA"},
                    {"tipo": "paragraph", "texto": "Repetir $FC>110$ e $(ng/L)\\rightarrow 1-2~h$"},
                    {"tipo": "image_anchor", "ref": "IMG_NEW_1", "caption": "ECG"},
                ],
                "melhorias_aplicadas": ["Hierarquia ajustada para H1"],
            }),
        ]
        r = AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: replies.pop(0)), clock=lambda: 1000.0)
        out = polish_and_audit_notion_doc(orig_doc, keys=["k1_xxxx"], router=r)
        blocos = out["dados"]["doc"]["blocos"]
        self.assertEqual(blocos[0]["tipo"], "toc")
        self.assertIn("FC > 110", blocos[2]["texto"])
        self.assertIn("(ng/L) → 1-2 h", blocos[2]["texto"])
        self.assertEqual(out["dados"]["melhorias_aplicadas"], ["Hierarquia ajustada para H1"])
        self.assertTrue(any("volume de texto caiu" in a for a in out["avisos"]))

    def test_no_streamlit_top_level_in_backend_core(self) -> None:
        for p in sorted(Path("backend/core").glob("*.py")):
            for line in p.read_text(encoding="utf-8").splitlines():
                self.assertFalse(line.startswith(("import streamlit", "from streamlit")), str(p))


class _ORResp:
    def __init__(self, status: int = 200, content: str = '{"ok": 1}', model: str = "m-x") -> None:
        self.status_code = status
        self._d = {"model": model, "choices": [{"message": {"content": content}, "finish_reason": "stop"}]}

    def json(self):
        return self._d


class TestOpenRouterFallback(unittest.TestCase):
    def setUp(self) -> None:
        import os

        self._env = dict(os.environ)
        os.environ["OPENROUTER_API_KEY"] = "sk-or-secret123"
        os.environ.pop("OPENROUTER_MODEL", None)
        os.environ.pop("OPENROUTER_FALLBACK_MODEL", None)

    def tearDown(self) -> None:
        import os

        os.environ.clear()
        os.environ.update(self._env)

    def _router(self, gemini_err: str, posts: list, responses: list) -> AIRouter:
        def handler(model, contents, config):
            raise RuntimeError(gemini_err)

        def fake_post(url, **kw):
            posts.append((url, kw))
            r = responses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

        return AIRouter(client_factory=lambda k, t: _FakeClient(handler), http_post=fake_post)

    def test_fallback_on_503_and_504(self) -> None:
        for err in ("503 UNAVAILABLE", "504 DEADLINE_EXCEEDED"):
            posts: list = []
            r = self._router(err, posts, [_ORResp()])
            resp = r.generate("oi", keys=["k1"], max_output_tokens=2048, openrouter_max_tokens=2200,
                              system_instruction="SYS")
            self.assertEqual(resp.provider, "openrouter")
            self.assertEqual(len(posts), 1)
            url, kw = posts[0]
            self.assertTrue(url.endswith("/api/v1/chat/completions"))
            self.assertEqual(kw["json"]["max_tokens"], 2200)
            self.assertEqual(kw["json"]["model"], "anthropic/claude-sonnet-5.5")
            self.assertEqual(kw["json"]["messages"][0], {"role": "system", "content": "SYS"})
            self.assertEqual(kw["headers"]["X-Title"], "ESTUDOS")
            self.assertEqual(kw["timeout"], 30.0)

    def test_no_retry_loop_max_two_calls(self) -> None:
        posts: list = []
        r = self._router("503 UNAVAILABLE", posts, [_ORResp(500), _ORResp(500), _ORResp(500)])
        from backend.core.ai_router import AIRouterError

        with self.assertRaises(AIRouterError):
            r.generate("oi", keys=["k1"])
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[1][1]["json"]["model"], "openrouter/auto")

    def test_disabled_without_key_and_health_hides_secret(self) -> None:
        import os

        posts: list = []
        r = self._router("503 UNAVAILABLE", posts, [])
        os.environ.pop("OPENROUTER_API_KEY")
        from backend.core.ai_router import AIRouterError

        with self.assertRaises(AIRouterError):
            r.generate("oi", keys=["k1"])
        self.assertEqual(posts, [])
        self.assertFalse(r.openrouter_status()["enabled"])
        os.environ["OPENROUTER_API_KEY"] = "sk-or-secret123"
        snap = json.dumps(r.openrouter_status())
        self.assertNotIn("secret123", snap)
        self.assertTrue(r.openrouter_status()["enabled"])

    def test_gemini_success_never_calls_openrouter(self) -> None:
        posts: list = []
        r = AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cf: "ok"), http_post=lambda *a, **k: posts.append(1))
        resp = r.generate("oi", keys=["k1"])
        self.assertEqual(resp.provider, "gemini")
        self.assertEqual(posts, [])

    def test_phase_deadline_jumps_to_openrouter(self) -> None:
        clock = [0.0]

        def handler(model, contents, config):
            clock[0] += 20.0
            raise RuntimeError("timeout")

        posts: list = []
        r = AIRouter(
            client_factory=lambda k, t: _FakeClient(handler),
            clock=lambda: clock[0],
            http_post=lambda url, **kw: (posts.append(kw), _ORResp())[1],
        )
        resp = r.generate("oi", keys=["k1"], gemini_phase_s=35.0)
        self.assertEqual(resp.provider, "openrouter")
        self.assertLessEqual(len([a for a in resp.attempts if not a.model.startswith("openrouter")]), 2)

    def test_fast_mode_timeouts(self):
        import inspect
        from backend.core import workflows as w
        src = inspect.getsource(w)
        self.assertEqual(src.count("gemini_phase_s=12.0"), 2)
        self.assertIn("gemini_phase_s=18.0", src)
        for fn, t in ((w.generate_v4_cards, 10.0),):
            self.assertEqual(inspect.signature(fn).parameters["timeout_s"].default, t)
        self.assertEqual(src.count("timeout_s: float = 7.0"), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
