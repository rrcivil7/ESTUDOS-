from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backend.main as api_mod
from backend.core.ai_router import AIRouter, AIRouterError, MODEL_CASCADE
from backend.core.anki_v4_compiler import compile_v4_card, enforce_v4_topics_html, export_v4_plaintext_strict
from backend.core.notion_client import NotionClient, UnsupportedNotionBlocksError
from backend.core.notion_tools import NOTION_MAX_BATCH, NOTION_MAX_TEXT, build_notion_blocks
from backend.core.storage import GitHubBranchStore, LocalJsonStore, StudyRepository


class _FakeResp:
    def __init__(self, text: str, finish_reason: str = "STOP") -> None:
        self.text = text
        self.candidates = [type("C", (), {"finish_reason": finish_reason})()]


class _FakeClient:
    def __init__(self, api_key: str, handler) -> None:
        self.api_key = api_key
        self._handler = handler
        self.models = self

    def generate_content(self, *, model: str, contents, config):
        return self._handler(self.api_key, model, contents, config)


class TestBackendEdgeCasesAndHardening(unittest.TestCase):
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

    def test_empty_and_malformed_anki_payloads(self) -> None:
        # 1) Generate com texto vazio retorna 200 com lista vazia e aviso
        gen = self.client.post("/api/anki/generate", json={"source_text": "   ", "qtd": 3})
        self.assertEqual(gen.status_code, 200)
        self.assertEqual(gen.json()["dados"]["cards"], [])
        self.assertTrue(gen.json()["avisos"])

        # 2) Export vazio e com item malformado / HTML quebrado / pipes / scripts
        exp = self.client.post(
            "/api/anki/export",
            json={
                "cards": [
                    {},
                    {"frente": "Pergunta | pipe", "verso": "Resp"},
                    {"frente": "A; B", "verso": "V; C"},
                    {"frente": "Pergunta limpa", "verso": "<div>Resposta limpa</div>"},
                ]
            },
        )
        self.assertEqual(exp.status_code, 200)
        body = exp.json()
        self.assertEqual(body["exported"], 1)
        self.assertEqual(len(body["blocked"]), 3)

        # 3) Queue/new com cards vazios não suja a fila
        qnew = self.client.post("/api/anki/queue/new", json={"cards": [{"frente": ""}, {"verso": "sem frente"}], "deck": "CM"})
        self.assertEqual(qnew.status_code, 200)
        self.assertEqual(qnew.json()["added"], 0)

        # 4) Agenda filtra cards sem frente/verso e normaliza deck
        ag = self.client.post(
            "/api/anki/agenda",
            json={
                "agenda_data": "2026-12-15",
                "cards": [
                    {"frente": "", "verso": ""},
                    {"card_id": 10, "deck": "  Clínica Médica  ", "frente": "P1", "verso": "R1"},
                ],
            },
        )
        self.assertEqual(ag.status_code, 200)
        self.assertEqual(ag.json()["count"], 1)
        loaded_ag = self.client.get("/api/anki/agenda").json()
        self.assertEqual(loaded_ag["cards"][0]["deck"], "Clínica Médica")

    def test_nonexistent_acervo_indices_and_corrupt_imports_return_4xx(self) -> None:
        # Acervo vazio: busca, resumo e duplicados funcionam sem erro
        self.assertEqual(self.client.get("/api/anki/acervo/summary").json()["stats"]["total"], 0)
        self.assertEqual(self.client.get("/api/anki/acervo/search?q=cardio*foo&filtro=inexistente").json()["returned"], 0)
        self.assertEqual(self.client.get("/api/anki/acervo/duplicates").json()["pairs"], [])

        # Índice fora do acervo retorna 404
        rep = self.client.post("/api/anki/acervo/replace", json={"index": 99, "card": {"frente": "A", "verso": "B"}})
        self.assertEqual(rep.status_code, 404)

        # Import de arquivo vazio -> 400
        imp_empty = self.client.post("/api/anki/acervo/import", files={"file": ("vazio.json", b"", "application/json")})
        self.assertEqual(imp_empty.status_code, 400)

        # Import de JSON inválido ou não-lista -> 400
        imp_bad_json = self.client.post("/api/anki/acervo/import", files={"file": ("bad.json", b"{not json", "application/json")})
        self.assertEqual(imp_bad_json.status_code, 400)

        imp_obj = self.client.post("/api/anki/acervo/import", files={"file": ("obj.json", b'{"a":1}', "application/json")})
        self.assertEqual(imp_obj.status_code, 400)

        # Import de .apkg corrompido -> 400 (não 500)
        imp_bad_zip = self.client.post("/api/anki/acervo/import", files={"file": ("broken.apkg", b"not-a-zip", "application/octet-stream")})
        self.assertEqual(imp_bad_zip.status_code, 400)

        # Import de zip válido porém sem collection.anki2 -> 400
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("readme.txt", "sem banco")
        imp_no_db = self.client.post("/api/anki/acervo/import", files={"file": ("nodb.apkg", buf.getvalue(), "application/octet-stream")})
        self.assertEqual(imp_no_db.status_code, 400)

    def test_config_preferences_merge_and_clamp_area_limits(self) -> None:
        r1 = self.client.put(
            "/api/config",
            json={
                "tema": "dark",
                "preferencias": {
                    "anki_area_limits": {"Clínica Médica (MEDCURSO)": 40, "TESTE": -10, "EXAGERO": 9999},
                    "outra_pref": True,
                },
            },
        )
        self.assertEqual(r1.status_code, 200)
        prefs = r1.json()["preferencias"]
        self.assertEqual(prefs["anki_area_limits"]["Clínica Médica (MEDCURSO)"], 40)
        self.assertEqual(prefs["anki_area_limits"]["TESTE"], 0)
        self.assertEqual(prefs["anki_area_limits"]["EXAGERO"], 500)
        self.assertTrue(prefs["outra_pref"])

        # Nova atualização parcial de preferencias preserva 'outra_pref'
        r2 = self.client.put("/api/config", json={"preferencias": {"anki_area_limits": {"GO (MEDCURSO)": 25}}})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json()["preferencias"]["outra_pref"])
        self.assertEqual(r2.json()["preferencias"]["anki_area_limits"], {"GO (MEDCURSO)": 25})

    def test_v4_compiler_handles_broken_html_scripts_pipes_and_unbalanced_divs(self) -> None:
        dirty = compile_v4_card(
            {
                "frente": {
                    "tipo": "direta",
                    "pergunta": '<script>alert(1)</script>Conduta se K+ >= 6.5 & ECG alterado | urgente; risco?',
                },
                "modulos": [
                    {
                        "tipo": "resposta",
                        "titulo": "Medidas imediatas",
                        "itens": [
                            "Gluconato de cálcio 10% -> estabiliza membrana",
                            "Insulina regular + glicose; salbutamol",
                        ],
                    }
                ],
            }
        )
        self.assertEqual(dirty["violations"], [])
        self.assertNotIn("<script", dirty["frente"])
        self.assertNotIn("|", dirty["frente"])
        self.assertIn("≥", dirty["frente"])
        self.assertEqual(dirty["verso"].count("▸"), 2)

        # enforce_v4_topics_html nunca quebra com div desbalanceado ou HTML vazio
        self.assertEqual(enforce_v4_topics_html(""), "")
        broken_div = '<div style="color:red"><div>Item 1<br>Item 2'
        self.assertIsInstance(enforce_v4_topics_html(broken_div), str)

        # export_v4_plaintext_strict ignora entradas não-dict sem exceção
        exp = export_v4_plaintext_strict([dirty, "corrupt_entry"])  # type: ignore[list-item]
        self.assertEqual(exp["exported"], 1)
        self.assertEqual(exp["blocked"], [{"index": 2, "reasons": ["INVALID_CARD"]}])

    def test_gemini_client_error_400_and_auth_401_and_api_http_mapping(self) -> None:
        # 400 client_error (não-thinking) aborta com AIRouterError('client_error') -> HTTP 400
        def bad_req_handler(key, model, contents, config):
            raise RuntimeError("400 INVALID_ARGUMENT: prompt too large")

        bad_router = AIRouter(client_factory=lambda k, t: _FakeClient(k, bad_req_handler), clock=lambda: 1000.0)
        with self.assertRaises(AIRouterError) as ctx:
            bad_router.generate("oi", keys=["k1_secret_xxxx"])
        self.assertEqual(ctx.exception.kind, "client_error")
        self.assertNotIn("k1_secret_xxxx", str(ctx.exception))

        # 401/403 desativa chave e rotaciona no mesmo modelo
        def auth_handler(key, model, contents, config):
            if key == "bad_key_1111":
                raise RuntimeError("401 API_KEY_INVALID: bad_key_1111")
            return _FakeResp("ok-key2")

        auth_router = AIRouter(client_factory=lambda k, t: _FakeClient(k, auth_handler), clock=lambda: 1000.0)
        res = auth_router.generate("oi", keys=["bad_key_1111", "good_key_2222"])
        self.assertEqual(res.text, "ok-key2")
        self.assertEqual(res.key_index, 2)

        # Mapeamento HTTP na FastAPI para 429, 503 e 400
        with patch.object(api_mod, "generate_v4_cards", side_effect=AIRouterError("rate_limit", "429 quota")):
            r429 = self.client.post("/api/anki/generate", json={"source_text": "HAS"})
            self.assertEqual(r429.status_code, 429)

        with patch.object(api_mod, "generate_v4_cards", side_effect=AIRouterError("model_outage", "503 unavailable")):
            r503 = self.client.post("/api/anki/generate", json={"source_text": "HAS"})
            self.assertEqual(r503.status_code, 503)

        with patch.object(api_mod, "generate_v4_cards", side_effect=AIRouterError("client_error", "400 invalid")):
            r400 = self.client.post("/api/anki/generate", json={"source_text": "HAS"})
            self.assertEqual(r400.status_code, 400)

    def test_notion_block_limits_and_409_ack_conflict_resilience(self) -> None:
        # Notion divide texto > 2000 e pagina > 100 blocos
        blocks = build_notion_blocks([{"tipo": "paragraph", "texto": "X" * 4200}] + [{"tipo": "paragraph", "texto": f"P{i}"} for i in range(105)])
        self.assertGreater(len(blocks), NOTION_MAX_BATCH)
        for b in blocks:
            if b.get("type") == "paragraph":
                for rt in b["paragraph"]["rich_text"]:
                    self.assertLessEqual(len(rt["text"]["content"]), NOTION_MAX_TEXT)

        # Conflito 409 durante ack_anki_queue recarrega e preserva novo item adicionado concorrentemente
        remote = {
            "v2/anki_queue.json": (
                "sha-1",
                {
                    "schema_version": 2,
                    "respostas_pendentes": [{"card_id": 1, "ease": 3}, {"card_id": 2, "ease": 2}],
                    "edicoes_pendentes": [],
                    "novos_pendentes": [],
                },
            )
        }
        puts = 0

        class _AckConflictStore(GitHubBranchStore):
            def _request_json(self, method: str, endpoint: str, payload=None):
                nonlocal puts
                path = endpoint.split("contents/", 1)[1].split("?")[0].replace("%2F", "/")
                if method == "GET":
                    sha, data = remote[path]
                    return 200, {"sha": sha, "encoding": "base64", "content": base64.b64encode(json.dumps(data).encode()).decode()}
                if method == "PUT":
                    puts += 1
                    if puts == 1:
                        # Outro dispositivo adicionou card_id 99 enquanto este ack rodava
                        remote[path] = (
                            "sha-2",
                            {
                                "schema_version": 2,
                                "respostas_pendentes": [
                                    {"card_id": 1, "ease": 3},
                                    {"card_id": 2, "ease": 2},
                                    {"card_id": 99, "ease": 4},
                                ],
                                "edicoes_pendentes": [],
                                "novos_pendentes": [],
                            },
                        )
                        return 409, {"message": "conflict"}
                    new_data = json.loads(base64.b64decode(payload["content"]).decode())
                    remote[path] = ("sha-3", new_data)
                    return 200, {"content": {"sha": "sha-3"}}
                return 404, {}

        repo = StudyRepository(_AckConflictStore(token="ghp_fake", repo="o/r", branch="data-sync"))
        ack = repo.ack_anki_queue(applied_answers=[{"card_id": 1, "ease": 3}])
        self.assertEqual(ack["removed"]["respostas"], 1)
        remaining_ids = [r["card_id"] for r in ack["queue"]["respostas_pendentes"]]
        self.assertEqual(remaining_ids, [2, 99])


if __name__ == "__main__":
    unittest.main(verbosity=2)
