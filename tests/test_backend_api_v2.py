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

        with patch.dict(os.environ, {"APP_SENHA": "segredo123", "SUPABASE_URL": "", "SUPABASE_ANON_KEY": "", "SUPABASE_SERVICE_ROLE_KEY": ""}):
            self.assertEqual(self.client.get("/api/config").status_code, 401)
            self.assertEqual(self.client.post("/api/auth/check", json={"password": "errada"}).status_code, 401)
            self.assertEqual(self.client.post("/api/auth/check", json={"password": "segredo123"}).status_code, 200)
            self.assertEqual(self.client.get("/api/config", headers={"X-App-Password": "segredo123"}).status_code, 200)

    def test_supabase_disables_legacy_password_and_auto_admin(self) -> None:
        from unittest.mock import MagicMock
        import backend.core.user_auth as ua

        supa_env = {
            "APP_SENHA": "segredo123",
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_ANON_KEY": "anon-test-key",
            "ADMIN_EMAILS": "",
            "PRIMARY_OWNER_EMAIL": "",
        }
        with patch.dict(os.environ, supa_env, clear=False):
            h = self.client.get("/api/health").json()
            self.assertTrue(h["auth_required"])
            self.assertTrue(h["supabase_configured"])
            self.assertFalse(h["legacy_password_enabled"])

            self.assertEqual(self.client.post("/api/auth/check", json={"password": "segredo123"}).status_code, 403)
            self.assertEqual(self.client.get("/api/config", headers={"X-App-Password": "segredo123"}).status_code, 401)

            self.assertTrue(ua.is_admin_email("rrcivil7@gmail.com"))
            self.assertTrue(ua.is_admin_email("  RRCIVIL7@GMAIL.COM "))
            self.assertFalse(ua.is_admin_email("outro@gmail.com"))

            fake_user_resp = MagicMock()
            fake_user_resp.status_code = 200
            fake_user_resp.json.return_value = {"id": "uid-owner", "email": "RRCIVIL7@GMAIL.COM"}
            fake_vault_resp = MagicMock()
            fake_vault_resp.status_code = 200
            fake_vault_resp.json.return_value = [{"plan": "free", "gemini_keys": []}]

            with patch("backend.core.user_auth.httpx.get", side_effect=[fake_user_resp, fake_vault_resp]):
                me = self.client.get("/api/auth/me", headers={"Authorization": "Bearer fake.jwt.token"})
            self.assertEqual(me.status_code, 200)
            body = me.json()
            self.assertEqual(body["email"], "rrcivil7@gmail.com")
            self.assertEqual(body["plan"], "admin")
            self.assertTrue(body["plan_active"])
            self.assertTrue(body["can_use_server_keys"])
            self.assertFalse(body["is_legacy_admin"])

            fake_other_resp = MagicMock()
            fake_other_resp.status_code = 200
            fake_other_resp.json.return_value = {"id": "uid-other", "email": "aluno@gmail.com"}
            fake_other_vault = MagicMock()
            fake_other_vault.status_code = 200
            fake_other_vault.json.return_value = [{"plan": "free", "gemini_keys": []}]

            with patch("backend.core.user_auth.httpx.get", side_effect=[fake_other_resp, fake_other_vault]):
                other_me = self.client.get("/api/auth/me", headers={"Authorization": "Bearer other.jwt.token"})
            self.assertEqual(other_me.status_code, 200)
            self.assertEqual(other_me.json()["plan"], "free")
            self.assertFalse(other_me.json()["can_use_server_keys"])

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

    def test_routine_catch_up_config_sanitization(self) -> None:
        cfg_res = self.client.put(
            "/api/config",
            json={
                "preferencias": {
                    "anki_routine": {
                        "global_default": {"new_limit": 15, "review_limit": 60},
                        "by_deck": {"Clínica": {"new_limit": 10, "review_limit": 50}},
                        "order_mode": "reviews_first",
                        "review_order": "due_first",
                        "catch_up": {
                            "enabled": True,
                            "target_mode": "by_days",
                            "target_days": 10,
                            "daily_review_cap": 9999,
                            "daily_minutes_budget": 45,
                            "seconds_per_card": 20,
                            "strategy": "smart_triage",
                            "pacing": "ramp_up",
                            "new_cards_policy": "pause",
                            "deck_distribution": "proportional",
                            "included_decks": ["Clínica", "Clínica", ""],
                            "priority_decks": ["Clínica"],
                            "include_rebound": True,
                            "lighter_weekends": True,
                            "started_day": "2026-12-28",
                            "target_end_date": "2027-01-06",
                        },
                    }
                }
            },
        )
        self.assertEqual(cfg_res.status_code, 200)
        routine = cfg_res.json()["preferencias"]["anki_routine"]
        cu = routine["catch_up"]
        self.assertTrue(cu["enabled"])
        self.assertEqual(cu["target_mode"], "by_days")
        self.assertEqual(cu["target_days"], 10)
        self.assertEqual(cu["daily_review_cap"], 2000)
        self.assertEqual(cu["strategy"], "smart_triage")
        self.assertEqual(cu["pacing"], "ramp_up")
        self.assertEqual(cu["included_decks"], ["Clínica"])
        self.assertEqual(cu["started_day"], "2026-12-28")
        self.assertEqual(cu["target_end_date"], "2027-01-06")
        self.assertEqual(routine["by_deck"]["Clínica"], {"new_limit": 10, "review_limit": 50})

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

    def test_collection_sequential_edits_merge_and_preserve_scheduling_metadata(self) -> None:
        base_card = {
            "card_id": 901,
            "note_id": 1901,
            "deck": "Clínica::Cardio",
            "frente": "Frente original",
            "verso": "Verso original",
            "tags": ["Cardio"],
            "type": 2,
            "queue": 2,
            "due": 120,
            "ivl": 45,
            "interval": 45,
            "factor": 2650,
            "reps": 14,
            "lapses": 2,
            "left": 0,
            "deck_config": {"graduating_ivl": 2, "easy_ivl": 5},
        }
        self.repo.save_acervo([dict(base_card)])
        self.repo.save_agenda({"agenda_data": "2026-12-15", "cards": [dict(base_card)]})

        # 1) Troca baralho
        r1 = self.client.put(
            "/api/anki/collection/card",
            json={"card_id": 901, "note_id": 1901, "deck": " Cirurgia :: Trauma "},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["card"]["deck"], "Cirurgia::Trauma")

        # 2) Atualiza tags (com espacos internos e duplicatas)
        r2 = self.client.put(
            "/api/anki/collection/card",
            json={
                "card_id": 901,
                "note_id": 1901,
                "tags": ["Trauma Toracico", "ATLS", "trauma_toracico", "SUS  SP"],
            },
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["card"]["tags"], ["Trauma_Toracico", "ATLS", "SUS_SP"])

        # 3) Edita texto frente/verso
        r3 = self.client.put(
            "/api/anki/collection/card",
            json={"card_id": 901, "note_id": 1901, "frente": "Nova pergunta?", "verso": "Nova resposta!"},
        )
        self.assertEqual(r3.status_code, 200)

        # 4) Suspende o card
        r4 = self.client.put(
            "/api/anki/collection/card",
            json={"card_id": 901, "note_id": 1901, "suspended": True},
        )
        self.assertEqual(r4.status_code, 200)
        card_out = r4.json()["card"]

        # Todos os campos SM-2/FSRS preservados intactos
        for key, expected in (
            ("card_id", 901),
            ("note_id", 1901),
            ("type", 2),
            ("queue", 2),
            ("due", 120),
            ("ivl", 45),
            ("factor", 2650),
            ("reps", 14),
            ("lapses", 2),
            ("left", 0),
            ("deck_config", {"graduating_ivl": 2, "easy_ivl": 5}),
        ):
            self.assertEqual(card_out[key], expected)

        # Acervo e Agenda atualizados atomicamente sem perda de histórico
        ac = self.repo.load_acervo(force_refresh=True)[0]
        ag = self.repo.load_agenda(force_refresh=True)["cards"][0]
        for store_card in (ac, ag):
            self.assertEqual(store_card["deck"], "Cirurgia::Trauma")
            self.assertEqual(store_card["tags"], ["Trauma_Toracico", "ATLS", "SUS_SP"])
            self.assertEqual(store_card["frente"], "Nova pergunta?")
            self.assertEqual(store_card["verso"], "Nova resposta!")
            self.assertTrue(store_card["suspended"])
            self.assertEqual(store_card["ivl"], 45)
            self.assertEqual(store_card["factor"], 2650)
            self.assertEqual(store_card["lapses"], 2)

        # edicoes_pendentes fundiu tudo em 1 único item sem descartar nada
        q = self.client.get("/api/anki/queue?refresh=true").json()
        self.assertEqual(len(q["edicoes_pendentes"]), 1)
        ed = q["edicoes_pendentes"][0]
        self.assertEqual(ed["note_id"], 1901)
        self.assertEqual(ed["card_id"], 901)
        self.assertEqual(ed["new_deck"], "Cirurgia::Trauma")
        self.assertEqual(ed["tags"], ["Trauma_Toracico", "ATLS", "SUS_SP"])
        self.assertEqual(ed["frente"], "Nova pergunta?")
        self.assertEqual(ed["verso"], "Nova resposta!")
        self.assertTrue(ed["suspended"])

    def test_collection_validation_bulk_and_safe_ack(self) -> None:
        c1 = {
            "card_id": 1001,
            "note_id": 2001,
            "deck": "Pediatria",
            "frente": "P1",
            "verso": "R1",
            "tags": ["Ped Geral"],
            "type": 2,
            "queue": 2,
            "ivl": 12,
            "factor": 2400,
            "lapses": 1,
        }
        c2 = {
            "card_id": 1002,
            "note_id": 2002,
            "deck": "Pediatria",
            "frente": "P2",
            "verso": "R2",
            "tags": ["Neonatologia"],
            "type": 0,
            "queue": 0,
            "ivl": 0,
            "factor": 2500,
            "lapses": 0,
        }
        self.repo.save_acervo([c1, c2])
        self.repo.save_agenda({"agenda_data": "2026-12-15", "cards": [c1, c2]})

        # Payloads inválidos devem falhar com HTTP 400
        self.assertEqual(
            self.client.put("/api/anki/collection/card", json={"card_id": 1001, "deck": "   "}).status_code,
            400,
        )
        self.assertEqual(
            self.client.put("/api/anki/collection/card", json={"card_id": 1001, "deck": "::"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.put("/api/anki/collection/card", json={"card_id": 1001, "frente": "<div>  </div>"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/api/anki/collection/bulk", json={"targets": [], "action": "suspend"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/anki/collection/bulk",
                json={"targets": [{"card_id": 1001}], "action": "move_deck", "new_deck": ""},
            ).status_code,
            400,
        )

        # Frente só com imagem continua válida
        img_ok = self.client.put(
            "/api/anki/collection/card",
            json={"card_id": 1001, "frente": '<img src="rx.png">'},
        )
        self.assertEqual(img_ok.status_code, 200)

        # Bulk move + add_tags + suspend em lote
        b1 = self.client.post(
            "/api/anki/collection/bulk",
            json={
                "targets": [{"card_id": 1001}, {"card_id": 1002}],
                "action": "move_deck",
                "new_deck": "Pediatria :: Neo",
                "add_tags": ["Prova  SUS", "prova_sus", "Neo"],
            },
        )
        self.assertEqual(b1.status_code, 200)
        self.assertEqual(b1.json()["updated_count"], 2)

        b2 = self.client.post(
            "/api/anki/collection/bulk",
            json={"targets": [{"card_id": 1001}, {"card_id": 1002}], "action": "suspend"},
        )
        self.assertEqual(b2.status_code, 200)

        # Resposta confirmada de card_id=1001 NÃO deve remover a edição pendente de card_id=1001
        self.client.post("/api/anki/queue/answer", json={"card_id": 1001, "ease": 3})
        ack_ans = self.client.post(
            "/api/anki/queue/ack",
            json={"applied_answers": [{"card_id": 1001, "ease": 3}], "applied_card_ids": [1001]},
        )
        self.assertEqual(ack_ans.status_code, 200)
        self.assertEqual(ack_ans.json()["remaining"], {"respostas": 0, "edicoes": 2, "novos": 0})

        # Confirmar apenas card_id=1001 nas edições mantém card_id=1002 na fila
        ack_ed = self.client.post(
            "/api/anki/queue/ack",
            json={"applied_edit_card_ids": [1001]},
        )
        self.assertEqual(ack_ed.status_code, 200)
        self.assertEqual(ack_ed.json()["remaining"]["edicoes"], 1)
        rem_ed = ack_ed.json()["queue"]["edicoes_pendentes"][0]
        self.assertEqual(rem_ed["card_id"], 1002)
        self.assertEqual(rem_ed["new_deck"], "Pediatria::Neo")
        self.assertEqual(rem_ed["tags"], ["Neonatologia", "Prova_SUS", "Neo"])
        self.assertTrue(rem_ed["suspended"])

        # Coleção filtrada por status=suspended retorna ambos e preserva ivl/factor/lapses
        col = self.client.get("/api/anki/collection?status=suspended").json()
        self.assertEqual(col["suspended_count"], 2)
        c1_out = next(it["card"] for it in col["items"] if it["card"]["card_id"] == 1001)
        self.assertEqual(c1_out["ivl"], 12)
        self.assertEqual(c1_out["factor"], 2400)
        self.assertEqual(c1_out["lapses"], 1)

    def test_notion_read_page_skips_child_page_recursion_and_uses_ttl_cache(self) -> None:
        calls: list[str] = []

        def fake_request(self_client, method: str, path: str, body=None):
            calls.append(f"{method}:{path}")
            if path == "pages/11111111-1111-1111-1111-111111111111":
                return {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "PEDIATRIA"}]}},
                }
            if path.startswith("blocks/11111111-1111-1111-1111-111111111111/children"):
                return {
                    "results": [
                        {
                            "id": "b-head",
                            "type": "heading_1",
                            "has_children": False,
                            "heading_1": {"rich_text": [{"plain_text": "Visão Geral"}]},
                        },
                        {
                            "id": "22222222-2222-2222-2222-222222222222",
                            "type": "child_page",
                            "has_children": True,
                            "child_page": {"title": "PED 5 - Bronquiolite"},
                        },
                        {
                            "id": "33333333-3333-3333-3333-333333333333",
                            "type": "child_database",
                            "has_children": True,
                            "child_database": {"title": "Cronograma"},
                        },
                        {
                            "id": "b-toggle",
                            "type": "toggle",
                            "has_children": True,
                            "toggle": {"rich_text": [{"plain_text": "Detalhes"}]},
                        },
                    ],
                    "has_more": False,
                }
            if path.startswith("blocks/b-toggle/children"):
                return {
                    "results": [
                        {
                            "id": "b-p",
                            "type": "paragraph",
                            "has_children": False,
                            "paragraph": {"rich_text": [{"plain_text": "Texto dentro do toggle"}]},
                        }
                    ],
                    "has_more": False,
                }
            raise AssertionError(f"Não deveria entrar recursivamente em {path}")

        with patch.object(api_mod.NotionClient, "request", autospec=True, side_effect=fake_request):
            r1 = self.client.get(
                "/api/notion/page/11111111111111111111111111111111",
                headers={"X-Notion-Token": "ntn_fake_cache"},
            )
            self.assertEqual(r1.status_code, 200)
            body = r1.json()
            self.assertEqual(body["title"], "PEDIATRIA")
            self.assertIn("Texto dentro do toggle", body["markdown"])
            self.assertIn("PED 5 - Bronquiolite", body["markdown"])
            self.assertEqual(
                body["child_pages"],
                [{"id": "22222222-2222-2222-2222-222222222222", "title": "PED 5 - Bronquiolite"}],
            )
            self.assertFalse(any("22222222" in c or "33333333" in c for c in calls))
            first_call_count = len(calls)

            # Segunda chamada dentro do TTL de 60s usa o cache em memória (0 requisições extras)
            r2 = self.client.get(
                "/api/notion/page/11111111111111111111111111111111",
                headers={"X-Notion-Token": "ntn_fake_cache"},
            )
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(len(calls), first_call_count)
            self.assertEqual(r2.json()["child_pages"], body["child_pages"])

            # refresh=true força nova leitura
            r3 = self.client.get(
                "/api/notion/page/11111111111111111111111111111111?refresh=true",
                headers={"X-Notion-Token": "ntn_fake_cache"},
            )
            self.assertEqual(r3.status_code, 200)
            self.assertGreater(len(calls), first_call_count)

    def test_notion_search_paginates_safely(self) -> None:
        pages_responses = [
            {
                "results": [
                    {
                        "id": "11111111-1111-1111-1111-111111111111",
                        "url": "https://notion.so/1",
                        "last_edited_time": "2026-12-15T10:00:00.000Z",
                        "parent": {"type": "workspace", "workspace": True},
                        "properties": {"title": {"type": "title", "title": [{"plain_text": "MEDCURSO"}]}},
                    }
                ],
                "has_more": True,
                "next_cursor": "cur_2",
            },
            {
                "results": [
                    {
                        "id": "22222222-2222-2222-2222-222222222222",
                        "url": "https://notion.so/2",
                        "last_edited_time": "2026-12-15T11:00:00.000Z",
                        "parent": {"type": "page_id", "page_id": "11111111-1111-1111-1111-111111111111"},
                        "properties": {"title": {"type": "title", "title": [{"plain_text": "PEDIATRIA"}]}},
                    }
                ],
                "has_more": False,
                "next_cursor": None,
            },
        ]
        with patch.object(api_mod.NotionClient, "request", side_effect=pages_responses) as mock_req:
            r = self.client.get("/api/notion/search?q=", headers={"X-Notion-Token": "ntn_fake"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(mock_req.call_count, 2)
            items = r.json()["pages"]
            self.assertEqual(len(items), 2)
            self.assertEqual(items[1]["parent_id"], "11111111-1111-1111-1111-111111111111")
            self.assertEqual(items[1]["parent_type"], "page_id")
            self.assertEqual(items[1]["parent_title"], "MEDCURSO")

    def test_collection_snapshot_chunked_replace_dedup_and_placeholder_filter(self) -> None:
        self.repo.save_acervo(
            [
                {"card_id": 9001, "note_id": 9001, "deck": "Lixo", "frente": "Card antigo 1", "verso": "V1"},
                {"card_id": 9002, "note_id": 9002, "deck": "Lixo", "frente": "Card antigo 2", "verso": "V2"},
                {
                    "card_id": 9003,
                    "note_id": 9003,
                    "deck": "Padrão",
                    "frente": "Atualize para a versão mais recente do Anki para visualizar este cartão.",
                    "verso": "",
                },
            ]
        )

        # Lote 0 com replace=True elimina lixo antigo, deduplica card_id=101 e descarta placeholder EN
        r0 = self.client.post(
            "/api/anki/collection/snapshot",
            json={
                "chunk_index": 0,
                "total_chunks": 2,
                "replace": True,
                "cards": [
                    {"card_id": 101, "note_id": 1001, "deck": "Clínica", "frente": "Q1", "verso": "A1"},
                    {"card_id": 101, "note_id": 1001, "deck": "Clínica", "frente": "Q1 dup", "verso": "A1"},
                    {"card_id": 102, "note_id": 1002, "deck": "Cirurgia", "frente": "Q2", "verso": "A2"},
                    {
                        "card_id": 103,
                        "note_id": 1003,
                        "deck": "Padrão",
                        "frente": "<p>Please update to the latest Anki version</p>",
                        "verso": "",
                    },
                ],
            },
        )
        self.assertEqual(r0.status_code, 200)
        self.assertEqual(r0.json()["count"], 2)

        # Lote 1 com replace=False anexa novos deduplicando por card_id
        r1 = self.client.post(
            "/api/anki/collection/snapshot",
            json={
                "chunk_index": 1,
                "total_chunks": 2,
                "replace": False,
                "cards": [
                    {"card_id": 102, "note_id": 1002, "deck": "Cirurgia", "frente": "Q2", "verso": "A2"},
                    {"card_id": 104, "note_id": 1004, "deck": "Pediatria", "frente": "Q4", "verso": "A4"},
                ],
            },
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["count"], 3)

        col = self.client.get("/api/anki/collection?refresh=true").json()
        self.assertEqual(col["total_collection"], 3)
        self.assertEqual([it["card"]["card_id"] for it in col["items"]], [101, 102, 104])

    def test_collection_sorting_ivl_due_lapses_and_char_counts(self) -> None:
        self.repo.save_acervo(
            [
                {
                    "card_id": 1,
                    "note_id": 11,
                    "deck": "Clínica",
                    "frente": "<div><b>Curto</b></div>",
                    "verso": "<span>Resposta bem longa com detalhes extras</span>",
                    "ivl": 10,
                    "due": 500,
                    "lapses": 1,
                    "factor": 2500,
                },
                {
                    "card_id": 2,
                    "note_id": 12,
                    "deck": "Clínica",
                    "frente": "<p>Pergunta muito extensa para testar frente</p>",
                    "verso": "<i>Ok</i>",
                    "ivl": 90,
                    "due": 120,
                    "lapses": 7,
                    "factor": 2100,
                },
                {
                    "card_id": 3,
                    "note_id": 13,
                    "deck": "Clínica",
                    "frente": "Médio texto",
                    "verso": "Verso médio aqui",
                    "ivl": 30,
                    "due": 300,
                    "lapses": 0,
                    "factor": 2800,
                },
            ]
        )

        ivl_desc = self.client.get("/api/anki/collection?sort_by=ivl&sort_dir=desc").json()["items"]
        self.assertEqual([it["card"]["card_id"] for it in ivl_desc], [2, 3, 1])

        due_asc = self.client.get("/api/anki/collection?sort_by=due&sort_dir=asc").json()["items"]
        self.assertEqual([it["card"]["card_id"] for it in due_asc], [2, 3, 1])

        lapses_desc = self.client.get("/api/anki/collection?sort_by=lapses&sort_dir=desc").json()["items"]
        self.assertEqual([it["card"]["card_id"] for it in lapses_desc], [2, 1, 3])

        front_desc = self.client.get("/api/anki/collection?sort_by=front_len&sort_dir=desc").json()["items"]
        self.assertEqual([it["card"]["card_id"] for it in front_desc], [2, 3, 1])
        self.assertEqual(front_desc[-1]["front_len"], 5)  # "Curto" sem contar <div><b>

        back_desc = self.client.get("/api/anki/collection?sort_by=back_len&sort_dir=desc").json()["items"]
        self.assertEqual([it["card"]["card_id"] for it in back_desc], [1, 3, 2])
        self.assertEqual(back_desc[-1]["back_len"], 2)  # "Ok" sem contar <i>

        total_desc = self.client.get("/api/anki/collection?sort_by=total_len&sort_dir=desc").json()["items"]
        self.assertEqual([it["card"]["card_id"] for it in total_desc], [1, 2, 3])

    def test_notion_children_hierarchy_order_and_root_filter(self) -> None:
        root_id = "11111111-1111-1111-1111-111111111111"
        col_list_id = "22222222-2222-2222-2222-222222222222"
        col1_id = "33333333-3333-3333-3333-333333333333"
        col2_id = "44444444-4444-4444-4444-444444444444"
        child_a_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        child_b_id = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
        child_c_id = "cccccccc-cccc-cccc-cccc-cccccccccccc"
        empty_id = "dddddddd-dddd-dddd-dddd-dddddddddddd"

        visited_blocks: list[str] = []

        def fake_request(self_client, method: str, path: str, body=None):
            if method == "POST" and path == "search":
                return {
                    "results": [
                        {
                            "id": root_id,
                            "parent": {"type": "workspace"},
                            "icon": {"type": "emoji", "emoji": "🏥"},
                            "properties": {"title": {"type": "title", "title": [{"plain_text": "MEDCURSO"}]}},
                        },
                        {
                            "id": "99999999-9999-9999-9999-999999999999",
                            "parent": {"type": "page_id", "page_id": root_id},
                            "properties": {"title": {"type": "title", "title": [{"plain_text": "Anemias hemolíticas"}]}},
                        },
                    ],
                    "has_more": False,
                }
            if method == "GET" and path == f"pages/{root_id}":
                return {
                    "id": root_id,
                    "icon": {"type": "emoji", "emoji": "🏥"},
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "MEDCURSO"}]}},
                }
            if method == "GET" and path.startswith("blocks/"):
                block_id = path.split("/")[1]
                visited_blocks.append(block_id)
                if block_id == root_id:
                    return {
                        "results": [
                            {
                                "id": child_a_id,
                                "type": "child_page",
                                "has_children": True,
                                "child_page": {"title": "PEDIATRIA"},
                            },
                            {
                                "id": col_list_id,
                                "type": "column_list",
                                "has_children": True,
                            },
                            {
                                "id": empty_id,
                                "type": "child_page",
                                "has_children": False,
                                "child_page": {"title": ""},
                            },
                            {
                                "id": child_c_id,
                                "type": "child_page",
                                "has_children": True,
                                "child_page": {"title": "GINECOLOGIA"},
                            },
                        ],
                        "has_more": False,
                    }
                if block_id == col_list_id:
                    return {
                        "results": [
                            {"id": col1_id, "type": "column", "has_children": True},
                            {"id": col2_id, "type": "column", "has_children": True},
                        ],
                        "has_more": False,
                    }
                if block_id == col1_id:
                    return {
                        "results": [
                            {
                                "id": child_b_id,
                                "type": "child_page",
                                "has_children": True,
                                "child_page": {"title": "CARDIOLOGIA"},
                            }
                        ],
                        "has_more": False,
                    }
                if block_id == col2_id:
                    return {
                        "results": [
                            {
                                "id": "p-intro",
                                "type": "paragraph",
                                "paragraph": {"rich_text": [{"plain_text": "Resumo geral"}]},
                            }
                        ],
                        "has_more": False,
                    }
            raise AssertionError(f"Unexpected Notion request: {method} {path}")

        with patch.object(api_mod.NotionClient, "request", autospec=True, side_effect=fake_request):
            # 1. Raiz sem page_id retorna apenas parent.type == workspace
            r_root = self.client.get("/api/notion/children", headers={"X-Notion-Token": "ntn_test"})
            self.assertEqual(r_root.status_code, 200)
            root_data = r_root.json()
            self.assertEqual(root_data["id"], "")
            self.assertEqual([c["title"] for c in root_data["children"]], ["MEDCURSO"])

            # 2. Filhos de MEDCURSO preservam ordem exata, entram em column_list/column, filtram "Sem título" vazio e NÃO entram em child_page
            r_med = self.client.get(
                f"/api/notion/children?page_id={root_id}",
                headers={"X-Notion-Token": "ntn_test"},
            )
            self.assertEqual(r_med.status_code, 200)
            med_data = r_med.json()
            self.assertEqual(med_data["title"], "MEDCURSO")
            self.assertEqual(med_data["icon"], "🏥")
            self.assertTrue(med_data["has_content"])
            self.assertEqual(
                [c["title"] for c in med_data["children"]],
                ["PEDIATRIA", "CARDIOLOGIA", "GINECOLOGIA"],
            )
            self.assertNotIn(child_a_id, visited_blocks)
            self.assertNotIn(child_b_id, visited_blocks)
            self.assertNotIn(child_c_id, visited_blocks)

            # 3. Cache de 60s evita nova chamada sem refresh=true, e refresh=true força nova leitura
            count_before = len(visited_blocks)
            r_cached = self.client.get(
                f"/api/notion/children?page_id={root_id}",
                headers={"X-Notion-Token": "ntn_test"},
            )
            self.assertEqual(r_cached.status_code, 200)
            self.assertEqual(len(visited_blocks), count_before)

            r_refresh = self.client.get(
                f"/api/notion/children?page_id={root_id}&refresh=true",
                headers={"X-Notion-Token": "ntn_test"},
            )
            self.assertEqual(r_refresh.status_code, 200)
            self.assertGreater(len(visited_blocks), count_before)

    def test_pdf_chunks_multiformat_and_invalid_rejection(self) -> None:
        html_bytes = (
            "<html><style>body{}</style><script>bad()</script>"
            "<h1>Protocolo AVC</h1><p>Trombólise em até 4,5h.</p>"
            "<table><tr><th>Exame</th><th>Meta</th></tr><tr><td>PA</td><td>&lt; 185/110</td></tr></table></html>"
        ).encode("utf-8")
        r_html = self.client.post(
            "/api/pdf/chunks",
            files={"file": ("avc.html", html_bytes, "text/html")},
            data={"max_chars": "5000"},
        )
        self.assertEqual(r_html.status_code, 200)
        body = r_html.json()
        self.assertEqual(body["filename"], "avc.html")
        self.assertGreater(body["total_chars"], 0)
        self.assertEqual(body["chunks"][0]["title"], "Protocolo AVC")
        self.assertNotIn("bad()", body["chunks"][0]["text"])
        self.assertIn("| Exame | Meta |", body["chunks"][0]["text"])

        r_md = self.client.post(
            "/api/pdf/chunks",
            files={"file": ("resumo.md", b"# Sepse\nBundle de 1 hora.", "text/markdown")},
        )
        self.assertEqual(r_md.status_code, 200)
        self.assertEqual(r_md.json()["chunks"][0]["title"], "Sepse")

        r_doc = self.client.post(
            "/api/pdf/chunks",
            files={"file": ("antigo.doc", b"legacy", "application/msword")},
        )
        self.assertEqual(r_doc.status_code, 400)
        self.assertIn(".docx", r_doc.json()["detail"])

        r_bad = self.client.post(
            "/api/pdf/chunks",
            files={"file": ("arquivo.exe", b"mz", "application/octet-stream")},
        )
        self.assertEqual(r_bad.status_code, 400)

    def test_pdf_chunks_and_notion_section_consolidate_routes(self) -> None:
        import fitz

        doc = fitz.open()
        page = doc.new_page()
        body = (
            "1. Anatomia e Fisiologia\n\n"
            "• JOD-BASEDOW: hipertireoidismo induzido por iodo em bócio.\n"
            + ("O transportador Na+/I- capta iodeto para organificação na tireoglobulina (TG).\n" * 60)
            + "\n\n2. Paratireoides e Cálcio\n\n"
            + ("Hiperparatireoidismo primário com PTH elevado e cálcio aumentado.\n" * 30)
        )
        page.insert_text((40, 40), body, fontsize=8)
        pdf_bytes = doc.tobytes()
        doc.close()

        r_chunks = self.client.post(
            "/api/pdf/chunks",
            files={"file": ("tireoide.pdf", pdf_bytes, "application/pdf")},
            data={"max_chars": "10000"},
        )
        self.assertEqual(r_chunks.status_code, 200)
        chunks = r_chunks.json()["chunks"]
        self.assertTrue(chunks)
        self.assertTrue(all(c["chars"] <= 6000 for c in chunks))
        self.assertFalse(any("JOD-BASEDOW" in c["title"] for c in chunks))

        sec_env = {
            "dados": {"section_title": "1. Anatomia", "blocos": [{"tipo": "h1", "texto": "1. Anatomia"}], "correcoes_tecnicas": []},
            "avisos": [],
            "perguntas_pendentes": [],
            "aguardando_respostas": False,
            "telemetria": {"model": "gemini-4-hydrogen", "key_index": 1, "ttft_s": 0.1, "total_s": 0.3, "failovers": 0},
        }
        cons_env = {
            "dados": {
                "doc": {"titulo": "Tireoide CAR 3", "blocos": [{"tipo": "toc"}, {"tipo": "h1", "texto": "1. Anatomia"}]},
                "api_blocks": [{"type": "table_of_contents"}],
                "sections_count": 1,
                "section_titles": ["1. Anatomia"],
            },
            "avisos": [],
            "perguntas_pendentes": [],
            "aguardando_respostas": False,
            "telemetria": {"model": "gemini-4-hydrogen", "key_index": 1, "ttft_s": 0.1, "total_s": 0.2, "failovers": 0},
        }
        with patch.object(api_mod, "generate_notion_section", return_value=sec_env), patch.object(
            api_mod, "consolidate_notion_sections", return_value=cons_env
        ):
            r_sec = self.client.post(
                "/api/notion/generate-section",
                json={"tema": "Tireoide", "section_title": "1. Anatomia", "section_text": "Texto", "section_index": 0, "total_sections": 1},
            )
            self.assertEqual(r_sec.status_code, 200)
            self.assertEqual(r_sec.json()["dados"]["section_title"], "1. Anatomia")

            r_cons = self.client.post(
                "/api/notion/consolidate",
                json={"tema": "Tireoide", "sections": [sec_env["dados"]]},
            )
            self.assertEqual(r_cons.status_code, 200)
            self.assertNotIn("api_blocks", r_cons.json()["dados"])
            self.assertEqual(r_cons.json()["dados"]["doc"]["titulo"], "Tireoide CAR 3")


if __name__ == "__main__":
    unittest.main(verbosity=2)

