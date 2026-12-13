from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from core.anki_client import add_cards, apply_mobile_queue, check_connection, parse_apkg_bytes
from core.notion_client import NotionClient
from core.notion_tools import build_notion_blocks


class TestAnkiClient(unittest.TestCase):
    def test_parse_apkg_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "collection.anki2"
            conn = sqlite3.connect(str(db_file))
            conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT, tags TEXT)")
            conn.execute(
                "INSERT INTO notes (id, flds, tags) VALUES (?, ?, ?)",
                (101, "O que e sinal de Blumberg?\x1fDor a descompressao brusca em FID", "Cirurgia::Abdome_Agudo"),
            )
            conn.commit()
            conn.close()

            apkg_path = Path(tmp) / "teste.apkg"
            with zipfile.ZipFile(apkg_path, "w") as zf:
                zf.write(db_file, arcname="collection.anki2")

            cards = parse_apkg_bytes(apkg_path.read_bytes())
            self.assertEqual(len(cards), 1)
            self.assertEqual(cards[0]["note_id"], 101)
            self.assertIn("Blumberg", cards[0]["frente"])
            self.assertEqual(cards[0]["tags"], ["Cirurgia::Abdome_Agudo"])

    def test_add_cards_and_apply_queue(self) -> None:
        calls: list[tuple[str, dict]] = []

        def fake_invoke(action: str, params=None, *, url=None, timeout_s=6.0):
            calls.append((action, params or {}))
            if action == "version":
                return 6
            if action == "addNotes":
                return [1001, None]
            return True

        with patch("core.anki_client.invoke_anki", side_effect=fake_invoke):
            ok, msg = check_connection("http://127.0.0.1:8765")
            self.assertTrue(ok)
            self.assertIn("6", msg)

            res = add_cards(
                [
                    {"frente": "Card 1", "verso": "Resp 1", "tags": ["neuro"]},
                    {"frente": "Card dup", "verso": "Resp 2", "tags": []},
                ],
                deck_name="Neuro",
            )
            self.assertEqual(res["added"], 1)
            self.assertEqual(res["skipped"], 1)

            q_res = apply_mobile_queue(
                {
                    "respostas_pendentes": [{"card_id": 55, "ease": 3}],
                    "edicoes_pendentes": [{"note_id": 77, "frente": "Nova F", "verso": "Nova V"}],
                    "novos_pendentes": [{"frente": "Novo", "verso": "Resp", "tags": ["t"]}],
                }
            )
            self.assertEqual(q_res["applied_answers"], 1)
            self.assertEqual(q_res["applied_edits"], 1)
            self.assertEqual(q_res["added_new"], 1)
            self.assertEqual(q_res["remaining_queue"]["respostas_pendentes"], [])


class TestNotionClient(unittest.TestCase):
    def test_read_and_replace_batches(self) -> None:
        client = NotionClient(token="ntn_test_token", min_interval_s=0.0)
        sent_requests: list[tuple[str, str, dict | None]] = []

        def fake_req(method: str, path: str, body=None):
            sent_requests.append((method, path, body))
            if method == "GET" and path.startswith("pages/"):
                return {
                    "id": "12345678-90ab-cdef-1234-567890abcdef",
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "AVC Isquemico"}]}},
                }
            if method == "GET" and "/children" in path:
                return {
                    "results": [
                        {
                            "id": "blk-1",
                            "type": "paragraph",
                            "has_children": False,
                            "paragraph": {"rich_text": [{"plain_text": "Conteudo antigo"}]},
                        }
                    ],
                    "has_more": False,
                }
            return {"id": "created-id", "url": "https://notion.so/created"}

        client.request = fake_req  # type: ignore[method-assign]
        title, md = client.read_page_markdown("1234567890abcdef1234567890abcdef")
        self.assertEqual(title, "AVC Isquemico")
        self.assertEqual(md, "Conteudo antigo")

        blocks = build_notion_blocks([{"tipo": "paragraph", "texto": f"P{i}"} for i in range(130)])
        rep = client.replace_page_blocks("1234567890abcdef1234567890abcdef", blocks)
        self.assertEqual(rep, {"deleted": 1, "appended": 130})
        patch_calls = [r for r in sent_requests if r[0] == "PATCH"]
        self.assertEqual(len(patch_calls), 2)
        self.assertEqual(len(patch_calls[0][2]["children"]), 100)
        self.assertEqual(len(patch_calls[1][2]["children"]), 30)


if __name__ == "__main__":
    unittest.main(verbosity=2)
