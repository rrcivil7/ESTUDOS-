from __future__ import annotations

import os
from pathlib import Path
import py_compile
import tempfile
import unittest
from unittest.mock import patch


class TestArchitectureAndAppBoot(unittest.TestCase):
    def test_all_v2_files_compile(self) -> None:
        targets = (
            [Path("app.py")]
            + sorted(Path("core").glob("*.py"))
            + sorted(Path("ui").glob("*.py"))
            + sorted(Path("pages").glob("*.py"))
        )
        self.assertGreaterEqual(len(targets), 16)
        for path in targets:
            py_compile.compile(str(path), doraise=True)

    def test_core_has_no_top_level_streamlit_import(self) -> None:
        for path in sorted(Path("core").glob("*.py")):
            for line in path.read_text(encoding="utf-8").splitlines():
                self.assertFalse(
                    line.startswith("import streamlit") or line.startswith("from streamlit"),
                    f"Import top-level de streamlit encontrado em {path}",
                )

    def test_headless_streamlit_boot_and_navigation(self) -> None:
        from streamlit.testing.v1 import AppTest

        with tempfile.TemporaryDirectory() as tmp:
            clean_env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "APP_SENHA", "GEMINI_API_KEY", "NOTION_TOKEN")}
            with patch.dict(os.environ, clean_env, clear=True):
                cwd = os.getcwd()
                try:
                    os.environ["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
                    at = AppTest.from_file(str(Path(cwd) / "app.py"), default_timeout=20)
                    at.run()
                    self.assertEqual(list(at.exception), [], f"Exceção em Central Anki: {list(at.exception)}")

                    for page_path in ("pages/notion_studio.py", "pages/planejamento.py", "pages/sistema.py"):
                        at.switch_page(page_path)
                        at.run()
                        self.assertEqual(list(at.exception), [], f"Exceção em {page_path}: {list(at.exception)}")
                finally:
                    os.chdir(cwd)


if __name__ == "__main__":
    unittest.main(verbosity=2)
