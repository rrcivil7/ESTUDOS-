import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.main as api_mod
from backend.core.storage import LocalJsonStore, StudyRepository, new_card_fingerprint
from backend.core.notion_client import UnsupportedNotionBlocksError


class TestBackendApiV2(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = StudyRepository(LocalJsonStore(Path(self._tmp.name)))
        api_mod.reset_runtime_state(self.repo)
        self.env_patch = patch.dict(os.environ, {"APP_SENHA": ""}, clear=False)
        self.env_patch.start()
        self.client = TestClient(api_mod.app)

    def tearDown(self) -> None:
        self.env_patch.stop()
        api_mod.reset_runtime_state(None)
        self._tmp.cleanup()

    def test_health_and_password_gate(self) -> None:
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

        with patch.dict(os.environ, {"APP_SENHA": "segredo123"}):
            self.assertEqual(self.client.get("/api/config").status_code, 401)
            self.assertEqual(self.client.post("/api/auth/check", json={"password": "errada"}).status_code, 401)
            self.assertEqual(self.client.post("/api/auth/check", json={"password": "segredo123"}).status_code, 200)
            self.assertEqual(self.client.get("/api/config", headers={"X-App-Password": "segredo123"}).status_code, 200)

    def test_queue_granular_ack_and_agenda_one_click(self) -> None:
        self.assertEqual(self.client.post("/api/anki/queue/answer", json={"card_id": 11, "ease": 3}).status_code, 200)
        self.assertEqual(self.client.post("/api/anki/queue/answer", json={"card_id": 22, "ease": 1}).status_code, 200)
        self.assertEqual(self.client.post("/api/anki/queue/edit", json={"note_id": 99, "frente": "F", "verso": "V"}).status_code, 200)
        card_new = {"frente": "Pergunta nova", "verso": "Resposta nova"}
        self.assertEqual(self.client.post("/api/anki/queue/new", json={"cards": [card_new], "deck": "Neuro"}).status_code, 200)

        ack = self.client.post(
            "/api/anki/queue/ack",
            json={
                "applied_answers": [{"card_id": 11, "ease": 3}],
                "applied_note_ids": [99],
                "applied_new_fingerprints": [new_card_fingerprint(card_new)],
            },
        )
        self.assertEqual(ack.status_code, 200)
        self.assertEqual(ack.json()["remaining"], {"respostas": 1, "edicoes": 0, "novos": 0})

        ag_post = self.client.post(
            "/api/anki/agenda",
            json={"agenda_data": "2026-12-13", "cards": [{"card_id": 1, "frente": "A", "verso": "B"}]},
        )
        self.assertEqual(ag_post.status_code, 200)
        ag_get = self.client.get("/api/anki/agenda").json()
        self.assertEqual(len(ag_get["cards"]), 1)

    def test_routine_config_and_undo_endpoint(self) -> None:
        cfg_res = self.client.put(
            "/api/config",
            json={
                "preferencias": {
                    "anki_routine": {
                        "global_default": {"new_limit": 10, "review_limit": None},
                        "by_deck": {"Clínica": {"new_limit": 5, "review_limit": 40}},
                        "order_mode": "interleaved",
                        "review_order": "random",
                    }
                }
            },
        )
        self.assertEqual(cfg_res.status_code, 200)
        routine = cfg_res.json()["preferencias"]["anki_routine"]
        self.assertEqual(routine["order_mode"], "interleaved")
        self.assertEqual(routine["review_order"], "random")
        self.assertIsNone(routine["global_default"]["review_limit"])
        self.assertEqual(routine["by_deck"]["Clínica"]["new_limit"], 5)

        self.client.post("/api/anki/queue/answer", json={"card_id": 101, "ease": 3, "data": "2026-12-15"})
        self.client.post("/api/anki/queue/answer", json={"card_id": 202, "ease": 2, "data": "2026-12-15"})
        self.client.post("/api/anki/queue/answer", json={"card_id": 101, "ease": 4, "data": "2026-12-15"})

        undo_res = self.client.post("/api/anki/undo", json={"card_id": 101, "ease": 4, "data": "2026-12-15"})
        self.assertEqual(undo_res.status_code, 200)
        self.assertTrue(undo_res.json()["removed"])
        self.assertEqual(undo_res.json()["total_respostas"], 2)

        q = self.client.get("/api/anki/queue").json()["respostas_pendentes"]
        self.assertEqual([(x["card_id"], x["ease"]) for x in q], [(101, 3), (202, 2)])

    def test_optimize_image_only_pauses_and_export_strict_blocks(self) -> None:
        opt = self.client.post(
            "/api/anki/optimize",
            json={"card": {"frente": '<img src="ecg.png">', "verso": "FA", "tags": ["Cardio"]}},
        )
        self.assertEqual(opt.status_code, 200)
        body = opt.json()
        self.assertTrue(body["aguardando_respostas"])
        self.assertEqual(body["perguntas_pendentes"][0]["id"], "foco_imagem")

        exp = self.client.post(
            "/api/anki/export",
            json={"cards": [{"frente": "F | quebrada", "verso": "V"}, {"frente": "F ok", "verso": "V ok"}]},
        )
        self.assertEqual(exp.status_code, 200)
        self.assertEqual(exp.json()["exported"], 1)
        self.assertEqual(exp.json()["blocked"][0]["index"], 1)

    def test_anki_optimize_forwards_instrucao_extra(self) -> None:
        fake_env = {
            "dados": {"card": {"frente": "F", "verso": "V", "tags": []}},
            "avisos": [],
            "perguntas_pendentes": [],
            "aguardando_respostas": False,
            "telemetria": {"model": "gemini-4-hydrogen", "key_index": 1, "ttft_s": 0.1, "total_s": 0.2, "failovers": 0},
        }
        with patch.object(api_mod, "optimize_v4_card", return_value=fake_env) as mock_opt:
            r = self.client.post(
                "/api/anki/optimize",
                json={"card": {"frente": "DUM?", "verso": "USG"}, "instrucao_extra": "incluir tabela dos 3 trimestres"},
            )
            self.assertEqual(r.status_code, 200)
            mock_opt.assert_called_once()
            self.assertEqual(mock_opt.call_args.kwargs["instrucao_extra"], "incluir tabela dos 3 trimestres")

    def test_notion_replace_returns_409_on_unsupported_blocks(self) -> None:
        with patch.object(
            api_mod.NotionClient,
            "replace_page_preserving_images",
            side_effect=UnsupportedNotionBlocksError([{"id": "x", "type": "child_database"}]),
        ):
            r = self.client.post(
                "/api/notion/replace",
                headers={"X-Notion-Token": "ntn_fake"},
                json={"page_id": "1234567890abcdef1234567890abcdef", "doc": {"titulo": "T", "blocos": [{"tipo": "paragraph", "texto": "ok"}]}},
            )
            self.assertEqual(r.status_code, 409)
            self.assertIn("child_database", r.json()["detail"])

    def test_notion_polish_route(self) -> None:
        fake_env = {
            "dados": {
                "doc": {"titulo": "SCA", "blocos": [{"tipo": "toc"}, {"tipo": "h1", "texto": "SCA"}]},
                "api_blocks": [{"type": "table_of_contents"}],
                "audit": {"correcoes": 0, "conferir": 1, "revisar": 0},
                "melhorias_aplicadas": ["Tabela criada"],
                "stats": {"blocos_antes": 1, "blocos_depois": 2, "chars_antes": 10, "chars_depois": 12},
            },
            "avisos": [],
            "perguntas_pendentes": [],
            "aguardando_respostas": False,
            "telemetria": {"model": "gemini-4-hydrogen", "key_index": 1, "ttft_s": 0.4, "total_s": 1.2, "failovers": 0},
        }
        with patch.object(api_mod, "polish_and_audit_notion_doc", return_value=fake_env):
            r = self.client.post(
                "/api/notion/polish",
                json={"doc": {"titulo": "SCA", "blocos": [{"tipo": "paragraph", "texto": "oi"}]}},
            )
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertNotIn("api_blocks", body["dados"])
            self.assertEqual(body["dados"]["melhorias_aplicadas"], ["Tabela criada"])

    def test_notion_drafts_and_system_status(self) -> None:
        self.assertEqual(
            self.client.post("/api/notion/drafts", json={"doc": {"titulo": "SCA", "blocos": [{"tipo": "toc"}]}}).status_code,
            200,
        )
        drafts = self.client.get("/api/notion/drafts").json()["drafts"]
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0]["titulo"], "SCA")

        st_res = self.client.get("/api/system/status")
        self.assertEqual(st_res.status_code, 200)
        self.assertIn("ai", st_res.json())

    def test_save_agenda_card_persists_agenda_acervo_and_anki_queue(self) -> None:
        self.repo.save_agenda(
            {
                "agenda_data": "2026-12-15",
                "cards": [
                    {
                        "card_id": 700,
                        "note_id": 800,
                        "deck": "GO (MEDCURSO)",
                        "frente": "Frente antiga",
                        "verso": "Verso antigo",
                        "type": 2,
                        "ivl": 21,
                        "factor": 2500,
                    }
                ],
            }
        )
        self.repo.save_acervo(
            [
                {"note_id": 800, "frente": "Frente antiga", "verso": "Verso antigo", "tags": ["GO"]},
            ]
        )

        res = self.client.put(
            "/api/anki/agenda/card",
            json={
                "index": 0,
                "card_id": 700,
                "note_id": 800,
                "card": {
                    "frente": "Frente V4 nova",
                    "verso": "Verso V4 novo",
                    "tags": ["GO::PreNatal"],
                    "spec": {"frente": {"tipo": "direta", "pergunta": "Frente V4 nova"}, "modulos": []},
                },
                "enqueue_edit": True,
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["enqueued_edit"])
        self.assertTrue(body["acervo_updated"])
        self.assertEqual(body["card"]["ivl"], 21)

        # Sobrevive a recarregamento (GET)
        ag_after = self.client.get("/api/anki/agenda?refresh=true").json()
        self.assertEqual(ag_after["cards"][0]["frente"], "Frente V4 nova")
        self.assertEqual(ag_after["cards"][0]["ivl"], 21)

        # Acervo e fila de edicao do AnkiDroid tambem atualizados
        ac_after = self.repo.load_acervo(force_refresh=True)
        self.assertEqual(ac_after[0]["frente"], "Frente V4 nova")
        q_after = self.client.get("/api/anki/queue?refresh=true").json()
        self.assertEqual(len(q_after["edicoes_pendentes"]), 1)
        self.assertEqual(q_after["edicoes_pendentes"][0]["note_id"], 800)
        self.assertEqual(q_after["edicoes_pendentes"][0]["frente"], "Frente V4 nova")

    def test_optimize_and_edit_spec_forward_trecho_selecionado(self) -> None:
        fake_env = {
            "dados": {"card": {"frente": "F", "verso": "V", "tags": []}},
            "avisos": [],
            "perguntas_pendentes": [],
            "aguardando_respostas": False,
            "telemetria": {"model": "gemini-4-hydrogen", "key_index": 1, "ttft_s": 0.1, "total_s": 0.2, "failovers": 0},
        }
        with patch.object(api_mod, "optimize_v4_card", return_value=fake_env) as mock_opt:
            r = self.client.post(
                "/api/anki/optimize",
                json={
                    "frente": "DUM vs USG?",
                    "verso": "Trocar se > 7d",
                    "trecho_selecionado": "> 7d",
                    "instrucao_extra": "corrigir para > 5-7 d",
                },
            )
            self.assertEqual(r.status_code, 200)
            self.assertEqual(mock_opt.call_args.args[0]["frente"], "DUM vs USG?")
            self.assertEqual(mock_opt.call_args.kwargs["trecho_selecionado"], "> 7d")
            self.assertEqual(mock_opt.call_args.kwargs["instrucao_extra"], "corrigir para > 5-7 d")

        with patch.object(api_mod, "edit_v4_card_spec", return_value=fake_env) as mock_edit:
            r2 = self.client.post(
                "/api/anki/edit-spec",
                json={
                    "card": {"frente": "F1", "verso": "V1", "spec": {"frente": "F1", "modulos": []}},
                    "trecho_selecionado": "V1",
                    "instrucao_extra": "aprofundar critério",
                },
            )
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(mock_edit.call_args.kwargs["trecho_selecionado"], "V1")
            self.assertEqual(mock_edit.call_args.kwargs["instrucao_extra"], "aprofundar critério")

    def test_notion_search_returns_metadata(self) -> None:
        fake_results = {
            "results": [
                {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "url": "https://notion.so/1111",
                    "last_edited_time": "2026-12-15T10:00:00.000Z",
                    "icon": {"type": "emoji", "emoji": "📁"},
                    "parent": {"type": "workspace", "workspace": True},
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "MEDCURSO"}]}},
                },
                {
                    "id": "22222222-2222-2222-2222-222222222222",
                    "url": "https://notion.so/2222",
                    "last_edited_time": "2026-12-15T18:00:00.000Z",
                    "icon": {"type": "emoji", "emoji": "🫀"},
                    "parent": {"type": "page_id", "page_id": "11111111-1111-1111-1111-111111111111"},
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "CAR 3 - SCA"}]}},
                },
            ]
        }
        with patch.object(api_mod.NotionClient, "request", return_value=fake_results) as mock_req:
            r = self.client.get("/api/notion/search?q=", headers={"X-Notion-Token": "ntn_fake"})
            self.assertEqual(r.status_code, 200)
            mock_req.assert_called_once()
            pages = r.json()["pages"]
            self.assertEqual(len(pages), 2)
            self.assertEqual(pages[0]["icon"], "📁")
            self.assertEqual(pages[0]["parent_title"], "")
            self.assertEqual(pages[1]["title"], "CAR 3 - SCA")
            self.assertEqual(pages[1]["icon"], "🫀")
            self.assertEqual(pages[1]["parent_title"], "MEDCURSO")
            self.assertEqual(pages[1]["parent_type"], "page_id")
            self.assertEqual(pages[1]["last_edited_time"], "2026-12-15T18:00:00.000Z")


if __name__ == "__main__":
    unittest.main(verbosity=2)
