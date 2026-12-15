from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import main as api_mod
from backend.core.config import get_app_password, get_gemini_keys, get_github_config, get_notion_config
from backend.core.notion_client import NotionClient, format_notion_id
from backend.core.storage import (
    GitHubBranchStore,
    PATH_AGENDA,
    PATH_ANKI_QUEUE,
    PATH_CONFIG,
)
from backend.core.workflows import generate_notion_from_material, generate_v4_cards


@unittest.skipUnless(os.getenv("RUN_LIVE_TESTS") == "1", "Live tests require RUN_LIVE_TESTS=1")
class TestLiveSmokeReadOnly(unittest.TestCase):
    def test_01_health_four_keys_and_real_auth_login(self) -> None:
        client = TestClient(api_mod.app)
        resp = client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body.get("status"), "ok")
        self.assertGreaterEqual(int(body.get("gemini_keys_total", 0)), 4)
        self.assertGreaterEqual(int(body.get("gemini_keys_active", 0)), 4)
        self.assertIn("ai", body)

        app_pwd = get_app_password()
        self.assertTrue(bool(app_pwd), "APP_SENHA deve estar configurada para testar login real.")
        auth_resp = client.post("/api/auth/check", json={"password": app_pwd})
        self.assertEqual(auth_resp.status_code, 200)
        self.assertTrue(auth_resp.json().get("ok"))

        bad_resp = client.post("/api/auth/check", json={"password": app_pwd + "_errada"})
        self.assertEqual(bad_resp.status_code, 401)

        status_resp = client.get("/api/system/status", headers={"X-App-Password": app_pwd})
        self.assertEqual(status_resp.status_code, 200)

    def test_02_live_gemini_v4_topics_and_notion_car3(self) -> None:
        keys = get_gemini_keys()
        self.assertGreaterEqual(len(keys), 4)

        v4_res = generate_v4_cards(
            (
                "Síndrome Nefrótica: presença de >= 4 critérios clássicos no módulo principal de resposta: "
                "1) Proteinúria maciça (> 3,5 g/24h ou > 50 mg/kg/dia); "
                "2) Hipoalbuminemia (< 2,5 g/dL); "
                "3) Edema generalizado; "
                "4) Hiperlipidemia / lipidúria."
            ),
            default_tag="Nefro::Glomerulopatias",
            qtd=1,
            keys=keys,
        )
        cards = v4_res["dados"]["cards"]
        self.assertGreaterEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual(card.get("violations"), [])
        self.assertTrue("▸" in card["verso"] or "•" in card["verso"], f"Verso sem marcador de tópico: {card['verso']}")
        self.assertIn("text-align:left", card["verso"])

        notion_res = generate_notion_from_material(
            "HAS — Resumo CAR 3",
            material_trecho=(
                "Hipertensão Arterial Sistêmica (HAS): diagnóstico >= 140/90 mmHg no consultório (ou MAPA/MRPA), "
                "classes de 1ª linha (IECA/BRA, BCC diidropiridínico, Tiazídico), "
                "emergência hipertensiva (lesão de órgão-alvo aguda) vs urgência hipertensiva."
            ),
            instrucao_usuario=(
                "Resumo curto e didático (máximo 10 blocos): abra com Síntese Rápida e inclua "
                "obrigatoriamente callouts coloridos, 1 tabela comparativa e 1 bloco toggle."
            ),
            keys=keys,
        )
        doc = notion_res["dados"]["doc"]
        blocos = doc.get("blocos") or []
        self.assertGreaterEqual(len(blocos), 4)
        tipos = {str(b.get("tipo", "")).lower() for b in blocos if isinstance(b, dict)}
        self.assertIn("callout", tipos)
        self.assertIn("table", tipos)
        self.assertIn("toggle", tipos)
        callout_colors = {
            str(b.get("cor", "")).lower()
            for b in blocos
            if isinstance(b, dict) and str(b.get("tipo", "")).lower() == "callout"
        }
        self.assertTrue(
            bool(callout_colors & {"blue_background", "yellow_background", "red_background", "green_background"}),
            f"Cores de callout encontradas: {callout_colors}",
        )

    def test_03_readonly_notion_parent_and_github_data_sync(self) -> None:
        notion_token, notion_parent_id = get_notion_config()
        self.assertTrue(notion_token, "NOTION_TOKEN ausente")
        self.assertTrue(notion_parent_id, "NOTION_PARENT_PAGE_ID ausente")

        nc = NotionClient(token=notion_token)
        me = nc.request("GET", "users/me")
        self.assertIn("object", me)
        parent_id = format_notion_id(notion_parent_id)
        page = nc.request("GET", f"pages/{parent_id}")
        self.assertEqual(page.get("object"), "page")

        gh_token, gh_repo, gh_branch = get_github_config()
        self.assertTrue(gh_token, "GITHUB_TOKEN ausente")
        self.assertTrue(gh_repo, "GITHUB_REPO ausente")
        self.assertTrue(gh_branch, "GITHUB_DATA_BRANCH ausente")

        gh = GitHubBranchStore(token=gh_token, repo=gh_repo, branch=gh_branch)
        # Somente leitura (GET) — nunca escreve na branch data-sync
        queue = gh.read_json(PATH_ANKI_QUEUE, force_refresh=True)
        agenda = gh.read_json(PATH_AGENDA, force_refresh=True)
        config = gh.read_json(PATH_CONFIG, force_refresh=True)
        self.assertTrue(queue is None or isinstance(queue, dict))
        self.assertTrue(agenda is None or isinstance(agenda, dict))
        self.assertTrue(config is None or isinstance(config, dict))


if __name__ == "__main__":
    unittest.main()
