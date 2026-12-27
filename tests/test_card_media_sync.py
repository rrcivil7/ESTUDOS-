from __future__ import annotations

import base64
import unittest
from unittest.mock import patch

from backend.core.medical_images import (
    _detect_image_ext_and_mime,
    _find_local_srcs_in_cards,
    apply_media_map_to_cards,
    list_missing_local_media,
    restore_media_batch,
)


class _FakeRepo:
    def __init__(self, agenda_cards=None, acervo_cards=None, media_map=None):
        self.agenda = {"agenda_data": "2026-12-26", "agenda_idx": 0, "cards": list(agenda_cards or [])}
        self.acervo = list(acervo_cards or [])
        self.media_map = dict(media_map or {})

    def load_anki_media_map(self, *, force_refresh: bool = False):
        return dict(self.media_map)

    def merge_anki_media_map(self, additions: dict[str, str]):
        self.media_map.update(additions)
        return dict(self.media_map)

    def mutate_agenda(self, mutator):
        mutator(self.agenda)
        return self.agenda

    def mutate_acervo(self, mutator):
        mutator(self.acervo)
        return self.acervo


class CardMediaSyncTest(unittest.TestCase):
    def test_detect_mime_from_magic_bytes_for_extensionless_anki_files(self):
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        jpg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF"
        webp_bytes = b"RIFF\x24\x00\x00\x00WEBPVP8 "
        gif_bytes = b"GIF89a\x01\x00\x01\x00"

        self.assertEqual(_detect_image_ext_and_mime(png_bytes, "51069"), ("png", "image/png"))
        self.assertEqual(_detect_image_ext_and_mime(jpg_bytes, "51069"), ("jpg", "image/jpeg"))
        self.assertEqual(_detect_image_ext_and_mime(webp_bytes, "49033"), ("webp", "image/webp"))
        self.assertEqual(_detect_image_ext_and_mime(gif_bytes, "12345"), ("gif", "image/gif"))

    def test_find_and_replace_handles_standard_double_quoted_and_url_encoded_imgs(self):
        cards = [
            {
                "frente": '<img src="paste-abc.jpg"> <img src=""legacy_double.png"">',
                "verso": '<img alt="Q" src="51069"> <img src="my%20diagram.png"> <img src="https://cdn.example.com/ok.png">',
            }
        ]
        found = _find_local_srcs_in_cards(cards)
        self.assertEqual(found, {"paste-abc.jpg", "legacy_double.png", "51069", "my%20diagram.png"})

        media_map = {
            "paste-abc.jpg": "https://supa.test/live-images/anki_1.jpg",
            "legacy_double.png": "https://supa.test/live-images/anki_2.png",
            "51069": "https://supa.test/live-images/anki_3.png",
            "my diagram.png": "https://supa.test/live-images/anki_4.png",
        }
        changed, count = apply_media_map_to_cards(cards, media_map)
        self.assertTrue(changed)
        self.assertEqual(count, 1)
        self.assertIn('src="https://supa.test/live-images/anki_1.jpg"', cards[0]["frente"])
        self.assertIn('src="https://supa.test/live-images/anki_2.png"', cards[0]["frente"])
        self.assertIn('src="https://supa.test/live-images/anki_3.png"', cards[0]["verso"])
        self.assertIn('src="https://supa.test/live-images/anki_4.png"', cards[0]["verso"])
        self.assertIn('src="https://cdn.example.com/ok.png"', cards[0]["verso"])

    def test_restore_persists_media_map_and_subsequent_sync_preserves_urls(self):
        repo = _FakeRepo(
            agenda_cards=[{"card_id": 1, "frente": '<img src="paste-1.jpg">', "verso": "ok"}],
            acervo_cards=[{"card_id": 1, "frente": '<img src="paste-1.jpg">', "verso": "ok"}],
        )
        png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n123456").decode("ascii")
        with patch(
            "backend.core.medical_images._upload_bytes_to_supabase_dedup",
            return_value="https://supa.test/live-images/anki_saved.png",
        ):
            res = restore_media_batch([{"filename": "paste-1.jpg", "base64": png_b64}], repo)

        self.assertEqual(res["uploaded"], 1)
        self.assertEqual(repo.media_map.get("paste-1.jpg"), "https://supa.test/live-images/anki_saved.png")
        self.assertIn("https://supa.test/live-images/anki_saved.png", repo.agenda["cards"][0]["frente"])

        # Simula novo sync do Anki Desktop trazendo o nome local novamente
        repo.agenda["cards"] = [{"card_id": 1, "frente": '<img src="paste-1.jpg">', "verso": "ok"}]
        missing = list_missing_local_media(repo)
        self.assertEqual(missing["count"], 0)
        self.assertEqual(missing["repaired_from_cache"], 1)
        self.assertIn("https://supa.test/live-images/anki_saved.png", repo.agenda["cards"][0]["frente"])


if __name__ == "__main__":
    unittest.main()
