from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from core.ai_router import AIRouter, AIRouterError, repair_and_parse_json
from core.storage import (
    GitHubBranchStore,
    LocalJsonStore,
    PATH_AGENDA,
    PATH_ANKI_QUEUE,
    PATH_CONFIG,
    PATH_ESTUDOS,
    PATH_LEGACY_DADOS,
    StudyRepository,
)


class _FakeResp:
    def __init__(self, text: str, finish_reason: str = "STOP") -> None:
        self.text = text
        self.candidates = [type("C", (), {"finish_reason": finish_reason})()]


class _FakeClient:
    def __init__(self, api_key: str, handler, stream_handler=None) -> None:
        self.api_key = api_key
        self._handler = handler
        self._stream_handler = stream_handler
        self.models = self

    def generate_content(self, *, model: str, contents, config):
        return self._handler(self.api_key, model, contents, config)

    def generate_content_stream(self, *, model: str, contents, config):
        return self._stream_handler(self.api_key, model, contents, config)


class TestAIRouter(unittest.TestCase):
    def test_model_outage_skips_remaining_keys(self) -> None:
        calls: list[tuple[str, str]] = []

        def handler(key, model, contents, config):
            calls.append((model, key))
            if model == "gemini-4-hydrogen":
                raise RuntimeError("503 UNAVAILABLE: overloaded")
            return _FakeResp("ok-flash")

        r = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        resp = r.generate("oi", keys=["secret_key_1", "secret_key_2", "secret_key_3"])
        self.assertEqual(resp.text, "ok-flash")
        self.assertEqual(calls, [("gemini-4-hydrogen", "secret_key_1"), ("gemini-3.8-flash", "secret_key_1")])
        snap = {m["model"]: m for m in r.get_health_snapshot(["secret_key_1"])["models"]}
        self.assertEqual(snap["gemini-4-hydrogen"]["state"], "open")

    def test_auth_error_rotates_key_same_model(self) -> None:
        calls: list[tuple[str, str]] = []

        def handler(key, model, contents, config):
            calls.append((model, key))
            if key == "bad_key_123":
                raise RuntimeError("401 API_KEY_INVALID for bad_key_123")
            return _FakeResp("ok-same-model")

        r = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        resp = r.generate("oi", keys=["bad_key_123", "good_key_456"])
        self.assertEqual(resp.model, "gemini-4-hydrogen")
        self.assertEqual(resp.key_index, 2)
        self.assertEqual(calls, [("gemini-4-hydrogen", "bad_key_123"), ("gemini-4-hydrogen", "good_key_456")])

    def test_rate_limit_two_keys_trips_model_circuit(self) -> None:
        calls: list[tuple[str, str]] = []

        def handler(key, model, contents, config):
            calls.append((model, key))
            if model == "gemini-4-hydrogen":
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return _FakeResp("ok-fallback")

        r = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        resp = r.generate("oi", keys=["k1_xxxx", "k2_xxxx", "k3_xxxx"])
        self.assertEqual(resp.model, "gemini-3.8-flash")
        self.assertEqual(
            calls,
            [
                ("gemini-4-hydrogen", "k1_xxxx"),
                ("gemini-4-hydrogen", "k2_xxxx"),
                ("gemini-3.8-flash", "k1_xxxx"),
            ],
        )
        snap = {m["model"]: m for m in r.get_health_snapshot(["k1_xxxx"])["models"]}
        self.assertEqual(snap["gemini-4-hydrogen"]["state"], "open")

    def test_404_disables_model_immediately(self) -> None:
        calls: list[tuple[str, str]] = []

        def handler(key, model, contents, config):
            calls.append((model, key))
            if model == "gemini-4-hydrogen":
                raise RuntimeError("404 NOT_FOUND")
            return _FakeResp("ok")

        r = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        r.generate("oi", keys=["k1_xxxx", "k2_xxxx"])
        self.assertEqual(len(calls), 2)
        snap = {m["model"]: m for m in r.get_health_snapshot(["k1_xxxx"])["models"]}
        self.assertEqual(snap["gemini-4-hydrogen"]["state"], "disabled")

    def test_thinking_400_retries_without_thinking(self) -> None:
        seen_cfg = []

        def handler(key, model, contents, config):
            seen_cfg.append(config)
            has_thinking = (
                getattr(config, "thinking_config", None) is not None
                if not isinstance(config, dict)
                else "thinking_level" in config
            )
            if has_thinking:
                raise RuntimeError("400 INVALID_ARGUMENT: thinking_level not supported")
            return _FakeResp("ok-no-thinking")

        r = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        resp = r.generate("oi", keys=["k1_xxxx"])
        self.assertEqual(resp.text, "ok-no-thinking")
        self.assertEqual(len(seen_cfg), 2)
        resp2 = r.generate("oi2", keys=["k1_xxxx"])
        self.assertEqual(resp2.text, "ok-no-thinking")
        self.assertEqual(len(seen_cfg), 3)

    def test_empty_response_triggers_model_failover(self) -> None:
        def handler(key, model, contents, config):
            if model == "gemini-4-hydrogen":
                return _FakeResp("   ")
            return _FakeResp("recuperado")

        r = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        resp = r.generate("oi", keys=["k1_xxxx", "k2_xxxx"])
        self.assertEqual(resp.text, "recuperado")
        self.assertEqual(resp.model, "gemini-3.8-flash")

    def test_repair_and_parse_json(self) -> None:
        raw = 'Segue resultado:\n```json\n{"tema": "AVC {isquemico}", "itens": [1, 2,],}\n```'
        parsed = repair_and_parse_json(raw)
        self.assertEqual(parsed, {"tema": "AVC {isquemico}", "itens": [1, 2]})

    def test_stream_failover_before_first_chunk(self) -> None:
        def stream_handler(key, model, contents, config):
            if model == "gemini-4-hydrogen":
                raise RuntimeError("503 service unavailable")
            yield _FakeResp("parte 1 ")
            yield _FakeResp("parte 2")

        r = AIRouter(
            client_factory=lambda k, t: _FakeClient(k, None, stream_handler),
            clock=lambda: 1000.0,
        )
        out = "".join(r.generate_stream("oi", keys=["k1_xxxx", "k2_xxxx"]))
        self.assertEqual(out, "parte 1 parte 2")

    def test_secret_masked_in_error(self) -> None:
        secret = "AIzaSuperSecretToken987654"

        def handler(key, model, contents, config):
            raise RuntimeError(f"503 failure echoing {secret}")

        r = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        with self.assertRaises(AIRouterError) as ctx:
            r.generate("oi", keys=[secret])
        self.assertNotIn(secret, str(ctx.exception))
        self.assertNotIn(secret, json.dumps(r.get_health_snapshot([secret])))


class TestStorage(unittest.TestCase):
    def test_blocks_protected_branch(self) -> None:
        with self.assertRaises(ValueError):
            GitHubBranchStore(token="t", repo="u/r", branch="main")
        with self.assertRaises(ValueError):
            GitHubBranchStore(token="t", repo="u/r", branch="master")

    def test_legacy_migration_preserves_queue_and_splits_agenda(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalJsonStore(Path(tmp))
            legacy = {
                "config": {"fonte": 16},
                "ia_perfil": {"estilo": "direto"},
                "resumos_notion": [{"id": "p1"}, {"id": "p2"}],
                "anki_cloud": {
                    "agenda_data": "2026-12-08",
                    "agenda_idx": 4,
                    "agenda_hoje": [{"id": i} for i in range(990)],
                    "respostas_pendentes": [{"cid": i} for i in range(28)],
                    "edicoes_pendentes": [{"nid": i} for i in range(23)],
                    "novos_pendentes": [],
                },
            }
            store.write_json(PATH_LEGACY_DADOS, legacy, "seed")
            repo = StudyRepository(store)
            res = repo.migrate_from_legacy_if_needed()
            self.assertTrue(res["migrated"])
            self.assertEqual(set(res["written"]), {PATH_CONFIG, PATH_ESTUDOS, PATH_ANKI_QUEUE, PATH_AGENDA})

            q = repo.load_anki_queue()
            self.assertEqual(len(q["respostas_pendentes"]), 28)
            self.assertEqual(len(q["edicoes_pendentes"]), 23)
            self.assertNotIn("agenda_hoje", q)

            ag = repo.load_agenda()
            self.assertEqual(len(ag["cards"]), 990)
            self.assertEqual(ag["agenda_idx"], 4)

            est = repo.load_estudos()
            self.assertEqual(len(est["resumos_notion"]), 2)
            self.assertNotIn("anki_cloud", est)

            self.assertTrue(store.exists(PATH_LEGACY_DADOS))
            res2 = repo.migrate_from_legacy_if_needed()
            self.assertFalse(res2["migrated"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
