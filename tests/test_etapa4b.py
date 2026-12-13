from __future__ import annotations

import re
import unittest

from ui.anki_bridge import (
    build_pull_today_bridge_html,
    build_queue_sync_bridge_html,
    build_send_bridge_html,
    build_status_badge_html,
)
from ui.components import build_compare_html, build_v4_preview_html, extract_toc_entries
from ui.state import queue_pending_count
from ui.theme import DEFAULT_ACCENT, build_theme_css, sanitize_accent

_UNREPLACED_RE = re.compile(r"%%[A-Z0-9_]+%%")


class TestThemeAndState(unittest.TestCase):
    def test_sanitize_accent_and_css(self) -> None:
        self.assertEqual(sanitize_accent("#0F766E"), "#0F766E")
        self.assertEqual(sanitize_accent("red;}</style>"), DEFAULT_ACCENT)
        css = build_theme_css(dark=True, accent="#0F766E")
        self.assertEqual(_UNREPLACED_RE.findall(css), [])
        self.assertIn("#0F766E", css)
        self.assertIn("white-space: normal !important;", css)
        self.assertIn("@media (max-width: 768px)", css)

    def test_queue_pending_count(self) -> None:
        q = {"respostas_pendentes": [1] * 28, "edicoes_pendentes": [2] * 23, "novos_pendentes": []}
        self.assertEqual(queue_pending_count(q), 51)
        self.assertEqual(queue_pending_count(None), 0)


class TestComponents(unittest.TestCase):
    def test_v4_preview_neutralizes_script_and_shows_violations(self) -> None:
        card = {
            "frente": "<div>Pergunta<script>alert(1)</script></div>",
            "verso": "<div>Resposta</div>",
            "tags": ["Cardio::SCA"],
            "violations": ["ARROW_ASCII"],
        }
        html_out = build_v4_preview_html(card, dark=True, show_back=True)
        self.assertNotIn("<script>", html_out)
        self.assertIn("Cardio::SCA", html_out)
        self.assertIn("ARROW_ASCII", html_out)

    def test_compare_and_toc(self) -> None:
        html_cmp = build_compare_html(
            {"frente": 'A <img src="x.png">', "verso": "B" * 100},
            {"frente": 'A <img src="x.png">', "verso": "B" * 40},
        )
        self.assertIn("Imagens: 1 → 1", html_cmp)
        self.assertIn("100 → 40", html_cmp)

        toc = extract_toc_entries(
            {"blocos": [{"tipo": "toc"}, {"tipo": "h1", "texto": "SCC"}, {"tipo": "h2", "texto": "Tratamento"}]}
        )
        self.assertEqual(toc, [(0, "SCC"), (1, "Tratamento")])


class TestAnkiBridgeHtml(unittest.TestCase):
    def test_all_bridges_have_no_unreplaced_tokens(self) -> None:
        h1 = build_status_badge_html(anki_url="http://127.0.0.1:8765")
        h2 = build_send_bridge_html([{"frente": "F </script>", "verso": "V", "tags": ["Neuro"]}])
        h3 = build_queue_sync_bridge_html(
            {
                "respostas_pendentes": [{"card_id": 1, "ease": 3}] * 28,
                "edicoes_pendentes": [{"note_id": 2, "frente": "NF", "verso": "NV"}] * 23,
                "novos_pendentes": [],
            }
        )
        h4 = build_pull_today_bridge_html(limit=250)

        for chunk in (h1, h2, h3, h4):
            self.assertEqual(_UNREPLACED_RE.findall(chunk), [])

        self.assertIn("F <\\/script>", h2)
        self.assertIn("modelFieldNames", h2)
        self.assertIn("51 item(ns)", h3)
        self.assertIn("updateNoteFields", h3)
        self.assertIn("answerCards", h3)
        self.assertIn("agenda_hoje.json", h4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
