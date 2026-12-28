from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.ai_router import (
    AIRouter,
    AIRouterError,
    MODEL_CASCADE,
    clean_code_fences,
    repair_and_parse_json,
)
from backend.core.anki_v4_compiler import (
    compile_v4_card,
    enforce_v4_topics_html,
    export_v4_plaintext_strict,
)
from backend.core.notion_client import NotionClient
from backend.core.notion_tools import (
    NOTION_MAX_BATCH,
    NOTION_MAX_TEXT,
    build_notion_blocks,
)
from backend.core.storage import (
    GitHubBranchStore,
    LocalJsonStore,
    StudyRepository,
)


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


class TestAIRouterRoutingAndParser(unittest.TestCase):
    def test_429_puts_key_in_60s_cooldown_and_rotates_all_4_keys_same_model(self) -> None:
        now_box = [1000.0]
        calls: list[tuple[str, str]] = []

        def handler(key, model, contents, config):
            calls.append((model, key))
            if key in ("key_1_aaaa", "key_2_bbbb", "key_3_cccc"):
                raise RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")
            return _FakeResp("ok-key4")

        router = AIRouter(
            client_factory=lambda k, t: _FakeClient(k, handler),
            clock=lambda: now_box[0],
        )
        keys = ["key_1_aaaa", "key_2_bbbb", "key_3_cccc", "key_4_dddd"]
        resp = router.generate("teste", keys=keys)

        self.assertEqual(resp.text, "ok-key4")
        self.assertEqual(resp.model, MODEL_CASCADE[0])
        self.assertEqual(resp.key_index, 4)
        self.assertEqual(
            calls,
            [
                (MODEL_CASCADE[0], "key_1_aaaa"),
                (MODEL_CASCADE[0], "key_2_bbbb"),
                (MODEL_CASCADE[0], "key_3_cccc"),
                (MODEL_CASCADE[0], "key_4_dddd"),
            ],
        )

        snap = router.get_health_snapshot(keys)
        k1 = snap["keys"][0]
        self.assertEqual(k1["state"], "cooldown")
        self.assertAlmostEqual(k1["cooldown_remaining_s"], 60.0, places=1)

        # Após 61s, key_1 volta a ficar livre e é usada primeiro
        now_box[0] = 1061.0
        calls.clear()
        def handler_ok(key, model, contents, config):
            calls.append((model, key))
            return _FakeResp("ok-key1-recovered")

        router._clients.clear()
        router._client_factory = lambda k, t: _FakeClient(k, handler_ok)
        resp2 = router.generate("teste2", keys=keys)
        self.assertEqual(resp2.text, "ok-key1-recovered")
        self.assertEqual(calls[0], (MODEL_CASCADE[0], "key_1_aaaa"))

    def test_503_500_502_504_skip_model_immediately_without_wasting_keys(self) -> None:
        calls: list[tuple[str, str]] = []

        def handler(key, model, contents, config):
            calls.append((model, key))
            if model == MODEL_CASCADE[0]:
                raise RuntimeError("503 UNAVAILABLE: overloaded")
            if model == MODEL_CASCADE[1]:
                raise RuntimeError("504 Gateway Timeout")
            return _FakeResp("ok-lite")

        router = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        keys = ["k1_xxxx", "k2_yyyy", "k3_zzzz", "k4_wwww"]
        resp = router.generate("teste", keys=keys)

        self.assertEqual(resp.text, "ok-lite")
        self.assertEqual(resp.model, MODEL_CASCADE[2])
        # Apenas 1 tentativa por modelo indisponível (sem desperdício nas outras chaves)
        self.assertEqual(
            calls,
            [
                (MODEL_CASCADE[0], "k1_xxxx"),
                (MODEL_CASCADE[1], "k1_xxxx"),
                (MODEL_CASCADE[2], "k1_xxxx"),
            ],
        )

    def test_400_thinking_retries_without_thinking_config_and_memorizes_model(self) -> None:
        seen_thinking: list[object] = []

        def handler(key, model, contents, config):
            thinking_cfg = getattr(config, "thinking_config", None)
            seen_thinking.append(thinking_cfg)
            if thinking_cfg is not None:
                raise RuntimeError("400 INVALID_ARGUMENT: thinking_config not supported on model")
            return _FakeResp("ok-no-thinking")

        router = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        resp1 = router.generate("p1", keys=["k1_xxxx"])
        self.assertEqual(resp1.text, "ok-no-thinking")
        self.assertIn(MODEL_CASCADE[0], router._models_no_thinking)

        resp2 = router.generate("p2", keys=["k1_xxxx"])
        self.assertEqual(resp2.text, "ok-no-thinking")
        # 1ª chamada tentou com thinking e depois sem; 2ª já foi direto sem thinking
        self.assertEqual(len(seen_thinking), 3)
        self.assertIsNotNone(seen_thinking[0])
        self.assertIsNone(seen_thinking[1])
        self.assertIsNone(seen_thinking[2])

    def test_thread_safe_concurrent_routing_under_429(self) -> None:
        def handler(key, model, contents, config):
            if key == "k1_xxxx":
                raise RuntimeError("429 quota exceeded")
            return _FakeResp(f"ok-{key[-4:]}")

        router = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        keys = ["k1_xxxx", "k2_yyyy", "k3_zzzz", "k4_wwww"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: router.generate(f"q{i}", keys=keys), range(12)))
        self.assertEqual(len(results), 12)
        self.assertTrue(all(r.text.startswith("ok-") for r in results))

    def test_clean_code_fences_and_recover_truncated_json(self) -> None:
        self.assertEqual(clean_code_fences("```html\n<div>Oi</div>\n```"), "<div>Oi</div>")
        self.assertEqual(clean_code_fences("```json\n{\"a\": 1"), "{\"a\": 1")

        truncated = '```json\n{"titulo": "HAS", "itens": ["IECA", "BRA"], "nota": "truncada'
        parsed = repair_and_parse_json(truncated)
        self.assertIsInstance(parsed, dict)
        self.assertEqual(parsed["titulo"], "HAS")
        self.assertEqual(parsed["itens"], ["IECA", "BRA"])


class TestFlashcardV4TopicsRule(unittest.TestCase):
    def test_single_answer_preserves_clean_non_bullet_layout(self) -> None:
        card = compile_v4_card(
            {
                "frente": {"tipo": "direta", "pergunta": "Droga de escolha na eclâmpsia?"},
                "modulos": [{"tipo": "resposta", "titulo": "Sulfato de magnésio", "itens": []}],
                "tags": ["Obstetricia::DHEG"],
                "rodape": "Obstetrícia",
            }
        )
        self.assertEqual(card["violations"], [])
        self.assertIn("Sulfato de magnésio", card["verso"])
        self.assertNotIn("▸", card["verso"])
        exp = export_v4_plaintext_strict([card])
        self.assertEqual(exp["exported"], 1)
        self.assertEqual(exp["blocked"], [])

    def test_two_or_more_answers_force_left_aligned_topics(self) -> None:
        card = compile_v4_card(
            {
                "frente": {"tipo": "direta", "pergunta": "Quais as 3 classes de 1ª linha na HAS?"},
                "modulos": [
                    {
                        "tipo": "resposta",
                        "titulo": "Principais classes anti-hipertensivas",
                        "itens": ["IECA ou BRA", "Bloqueador do canal de cálcio", "Diurético tiazídico"],
                    }
                ],
                "tags": ["Cardio::HAS"],
            }
        )
        self.assertEqual(card["violations"], [])
        self.assertGreaterEqual(card["verso"].count("▸"), 3)
        self.assertIn("text-align:left", card["verso"])

        # Também testa string multi-resposta numerada inline no titulo sem usar lista no JSON
        card_inline = compile_v4_card(
            {
                "frente": {"tipo": "direta", "pergunta": "Tríade da síndrome nefrótica?"},
                "modulos": [
                    {
                        "tipo": "resposta",
                        "titulo": "1) Proteinúria > 3,5 g/24h 2) Hipoalbuminemia 3) Edema",
                        "itens": [],
                    }
                ],
                "tags": ["Nefro::Glomerulopatia"],
            }
        )
        self.assertGreaterEqual(card_inline["verso"].count("▸"), 3)

        # Pós-processador determinístico também corrige <ul> ou <br> solto com >= 2 itens no bloco principal
        raw_html = (
            '<div style="background:rgba(30,136,229,0.08); border-radius:10px; padding:10px 14px;">'
            '<div><b>Condutas</b></div><div>Pedir ECG<br>Iniciar AAS</div></div>'
        )
        fixed = enforce_v4_topics_html(raw_html)
        self.assertEqual(fixed.count("▸"), 2)
        self.assertIn("text-align:left", fixed)


class TestNotionChunkingAndRichBlocks(unittest.TestCase):
    def test_chunk_over_2000_chars_and_over_100_blocks_and_nested_overflow(self) -> None:
        long_text = "A" * 4500
        raw_blocks: list[dict[str, object]] = [
            {"tipo": "paragrafo", "texto": long_text},
            {"tipo": "tabela", "colunas": ["C1", "C2"], "linhas": [[f"L{i}", f"V{i}"] for i in range(115)]},
            {"tipo": "fluxograma", "titulo": "Manejo", "etapas": ["Chegada", "ECG < 10 min", "Reperfusão"]},
            {"tipo": "desconhecido_malformado", "texto": "Fallback seguro"},
        ] + [{"tipo": "paragrafo", "texto": f"Bloco {i}"} for i in range(105)]

        built = build_notion_blocks(raw_blocks)
        # Texto de 4500 chars foi fatiado em blocos <= NOTION_MAX_TEXT
        para_texts = [
            "".join(rt["text"]["content"] for rt in b["paragraph"]["rich_text"])
            for b in built
            if b.get("type") == "paragraph"
        ]
        self.assertGreaterEqual(len(para_texts), 3)
        self.assertTrue(all(len(t) <= NOTION_MAX_TEXT for t in para_texts[:3]))
        # Fluxograma vira callout legível com setas
        callout_texts = [
            "".join(rt["text"]["content"] for rt in b["callout"]["rich_text"])
            for b in built
            if b.get("type") == "callout"
        ]
        self.assertTrue(any("Chegada → ECG < 10 min → Reperfusão" in t for t in callout_texts))
        # Bloco malformado virou parágrafo fallback sem quebrar
        self.assertTrue(any("Fallback seguro" in t for t in para_texts))

        # Simula envio via NotionClient paginando > 100 blocos + _overflow_children da tabela (> 100 linhas)
        requests_log: list[tuple[str, str, dict | None]] = []

        class _FakeNotion(NotionClient):
            def __init__(self) -> None:
                super().__init__(token="secret_fake")

            def request(self, method: str, endpoint: str, payload=None):
                requests_log.append((method, endpoint, payload))
                if method == "PATCH" and isinstance(payload, dict):
                    children = payload.get("children") or []
                    return {
                        "results": [
                            {"id": f"blk-{len(requests_log)}-{i}", "type": c.get("type", "paragraph")}
                            for i, c in enumerate(children)
                        ]
                    }
                return {"results": []}

        client = _FakeNotion()
        sent = client.append_blocks("11111111222233334444555566667777", built)
        self.assertGreater(sent, 120)
        top_patches = [p for (_, ep, p) in requests_log if ep.startswith("blocks/11111111") and isinstance(p, dict)]
        self.assertGreaterEqual(len(top_patches), 2)
        self.assertTrue(all(len(p["children"]) <= NOTION_MAX_BATCH for p in top_patches))
        # Overflow das linhas da tabela foi enviado para o ID criado da tabela
        overflow_patches = [p for (_, ep, p) in requests_log if not ep.startswith("blocks/11111111") and isinstance(p, dict)]
        self.assertGreaterEqual(len(overflow_patches), 1)


class TestGitHub409ConflictHardening(unittest.TestCase):
    def test_write_json_retries_on_409_and_mutate_queue_merges_without_data_loss(self) -> None:
        remote_files: dict[str, tuple[str, dict]] = {
            "v2/anki_queue.json": (
                "sha-v1",
                {
                    "schema_version": 2,
                    "respostas_pendentes": [{"card_id": 100, "ease": 3}],
                    "edicoes_pendentes": [],
                    "novos_pendentes": [],
                },
            )
        }
        put_calls = 0

        class _FakeGitHubStore(GitHubBranchStore):
            def _request_json(self, method: str, endpoint: str, payload=None):
                nonlocal put_calls
                if method == "GET" and endpoint.startswith("contents/"):
                    path = endpoint.split("contents/", 1)[1].split("?")[0]
                    path = path.replace("%2F", "/")
                    if path not in remote_files:
                        return 404, {"message": "Not Found"}
                    sha, data = remote_files[path]
                    encoded = base64.b64encode(json.dumps(data).encode("utf-8")).decode("ascii")
                    return 200, {"sha": sha, "encoding": "base64", "content": encoded}
                if method == "PUT" and endpoint.startswith("contents/"):
                    put_calls += 1
                    path = endpoint.split("contents/", 1)[1].replace("%2F", "/")
                    current_sha, _ = remote_files[path]
                    if put_calls == 1:
                        # Simula escrita concorrente externa (outro dispositivo acabou de atualizar para sha-v2)
                        remote_files[path] = (
                            "sha-v2",
                            {
                                "schema_version": 2,
                                "respostas_pendentes": [
                                    {"card_id": 100, "ease": 3},
                                    {"card_id": 200, "ease": 4},
                                ],
                                "edicoes_pendentes": [],
                                "novos_pendentes": [],
                            },
                        )
                        return 409, {"message": "sha does not match"}
                    if payload.get("sha") != current_sha:
                        return 409, {"message": "sha mismatch"}
                    new_data = json.loads(base64.b64decode(payload["content"]).decode("utf-8"))
                    remote_files[path] = ("sha-v3", new_data)
                    return 200, {"content": {"sha": "sha-v3"}}
                return 404, {}

        store = _FakeGitHubStore(token="ghp_fake", repo="owner/repo", branch="data-sync")
        repo = StudyRepository(store)
        # Carrega cache inicial (sha-v1)
        initial = repo.load_anki_queue()
        self.assertEqual(len(initial["respostas_pendentes"]), 1)

        # Mutação atômica tenta salvar com sha-v1 -> toma 409 -> recarrega sha-v2 (com card 200!) -> adiciona 300 -> salva sha-v3
        def _append_300(q: dict) -> bool:
            q.setdefault("respostas_pendentes", []).append({"card_id": 300, "ease": 2})
            return True

        merged = repo.mutate_anki_queue(_append_300)
        cids = [item["card_id"] for item in merged["respostas_pendentes"]]
        self.assertEqual(cids, [100, 200, 300])
        self.assertEqual(put_calls, 2)


class TestPtBrGuardrailsAndMultiTurn(unittest.TestCase):
    def test_glm_locked_as_primary_in_anki_profiles(self) -> None:
        from backend.core.ai_router import TASK_PROFILES

        for profile_name in ("deep_card", "clinical_card", "surgical_edit", "atomic_split"):
            self.assertEqual(TASK_PROFILES[profile_name]["openrouter_models"][0], "z-ai/glm-5.4")

    def test_sanitize_ptbr_medical_slang_preserves_html_attributes_and_urls(self) -> None:
        from backend.core.study_guardrails import apply_text_node_patches, sanitize_ptbr_medical_slang

        html_in = (
            '<div style="color:red"><img src="https://example.com/choquear.png" alt="choquear">'
            "O paciente pode até choquear e precisa entubar. Choqueou rápido.</div>"
        )
        cleaned, applied = sanitize_ptbr_medical_slang(html_in)
        self.assertIn('src="https://example.com/choquear.png"', cleaned)
        self.assertIn("pode até entrar em choque", cleaned)
        self.assertIn("precisa intubar", cleaned)
        self.assertIn("Entrou em choque rápido", cleaned)
        self.assertGreaterEqual(len(applied), 3)

        patched, logs = apply_text_node_patches(
            '<span class="errado">Texto com erro de grafia: errado.</span>',
            [{"errado": "errado", "correto": "correto"}],
        )
        self.assertEqual(patched, '<span class="errado">Texto com erro de grafia: correto.</span>')
        self.assertEqual(logs, ["errado → correto"])

    def test_call_openrouter_sends_real_multi_turn_history_messages(self) -> None:
        from unittest.mock import MagicMock, patch
        from backend.core.ai_router import _call_openrouter

        captured: dict = {}

        def _fake_post(url, json=None, headers=None, timeout=None):
            captured["payload"] = json
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "model": "z-ai/glm-5.4",
                "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }
            return resp

        with patch("httpx.post", side_effect=_fake_post):
            _call_openrouter(
                "sk-test",
                "z-ai/glm-5.4",
                "Nova pergunta",
                system="Sys",
                max_tokens=200,
                temperature=0.2,
                json_mode=True,
                timeout_s=10.0,
                history_messages=[
                    {"role": "user", "content": "Está com erro"},
                    {"role": "assistant", "content": "Não achei erro"},
                ],
            )

        msgs = captured["payload"]["messages"]
        self.assertEqual(
            msgs,
            [
                {"role": "system", "content": "Sys"},
                {"role": "user", "content": "Está com erro"},
                {"role": "assistant", "content": "Não achei erro"},
                {"role": "user", "content": "Nova pergunta"},
            ],
        )


class TestAIRouterFallbackHardening(unittest.TestCase):
    def test_classify_error_billing_402_and_http_400_with_500000_in_body(self) -> None:
        from backend.core.ai_router import classify_error

        self.assertEqual(classify_error("OpenRouter HTTP 402: Insufficient credits"), "billing_error")
        self.assertEqual(classify_error("Payment Required: add more credits"), "billing_error")
        # 400 com "500000" no corpo NÃO pode virar model_outage
        self.assertEqual(
            classify_error("OpenRouter HTTP 400: input length 500000 exceeds context window"),
            "client_error",
        )
        self.assertEqual(classify_error("OpenRouter HTTP 503: upstream overloaded"), "model_outage")

    def test_openrouter_402_aborts_immediately_without_cooldown_and_falls_back_to_gemini(self) -> None:
        from unittest.mock import patch

        or_models_called: list[str] = []

        def fake_or(*args, **kwargs):
            or_models_called.append(args[1])
            raise RuntimeError("OpenRouter HTTP 402: Insufficient credits")

        def fake_gemini(key, model, contents, config):
            return _FakeResp('{"ok": true}')

        router = AIRouter(
            client_factory=lambda k, t: _FakeClient(k, fake_gemini),
            clock=lambda: 1000.0,
        )
        with patch("backend.core.ai_router._call_openrouter", side_effect=fake_or), patch(
            "backend.core.ai_router.get_active_openrouter_config",
            return_value={"api_key": "sk-or-test", "model": "z-ai/glm-5.4", "fallback_model": "openai/gpt-6.1-terra"},
        ):
            resp = router.generate(
                "teste",
                keys=["k1_xxxx"],
                prefer_openrouter=True,
                task_profile="deep_card",
            )

        self.assertEqual(resp.provider, "gemini")
        self.assertTrue(resp.fallback_used)
        # Abortou no 1º modelo (não chamou terra nem qwen) e não sujou cooldown
        self.assertEqual(or_models_called, ["z-ai/glm-5.4"])
        self.assertEqual(router._openrouter_open_until, {})

    def test_generate_json_does_not_repeat_failed_openrouter_model_and_keeps_8192_tokens(self) -> None:
        from unittest.mock import patch

        seen_calls: list[tuple[str, int]] = []

        def fake_or(api_key, model, prompt, **kwargs):
            seen_calls.append((model, kwargs.get("max_tokens", 0)))
            if model == "z-ai/glm-5.4":
                raise RuntimeError("OpenRouter HTTP 503: overloaded")
            if model == "openai/gpt-6.1-terra":
                return "nao-eh-json-valido", model, {"finish_reason": "stop"}
            return '{"ok": true}', model, {"finish_reason": "stop"}

        router = AIRouter(clock=lambda: 1000.0)
        with patch("backend.core.ai_router._call_openrouter", side_effect=fake_or), patch(
            "backend.core.ai_router.get_active_openrouter_config",
            return_value={"api_key": "sk-or-test", "model": "z-ai/glm-5.4", "fallback_model": "openai/gpt-6.1-terra"},
        ):
            parsed, resp = router.generate_json(
                "gere json",
                prefer_openrouter=True,
                task_profile="deep_card",
            )

        self.assertEqual(parsed, {"ok": True})
        self.assertEqual(resp.model, "qwen/qwen4-max")
        # Ordem exata sem voltar para glm-5.4, e mantendo 8192 tokens no fallback
        self.assertEqual(
            seen_calls,
            [
                ("z-ai/glm-5.4", 8192),
                ("openai/gpt-6.1-terra", 8192),
                ("qwen/qwen4-max", 8192),
            ],
        )

    def test_generate_json_reject_truncated_triggers_fallback(self) -> None:
        from unittest.mock import patch

        seen_models: list[str] = []

        def fake_or(api_key, model, prompt, **kwargs):
            seen_models.append(model)
            if model == "z-ai/glm-5.4":
                return '{"resposta": "O prazo é de 15 di', model, {"finish_reason": "length"}
            return '{"resposta": "O prazo é de 15 dias."}', model, {"finish_reason": "stop"}

        router = AIRouter(clock=lambda: 1000.0)
        with patch("backend.core.ai_router._call_openrouter", side_effect=fake_or), patch(
            "backend.core.ai_router.get_active_openrouter_config",
            return_value={"api_key": "sk-or-test", "model": "z-ai/glm-5.4", "fallback_model": "openai/gpt-6.1-terra"},
        ):
            parsed, resp = router.generate_json(
                "gere card",
                prefer_openrouter=True,
                task_profile="deep_card",
                reject_truncated=True,
            )

        self.assertEqual(parsed["resposta"], "O prazo é de 15 dias.")
        self.assertEqual(resp.model, "openai/gpt-6.1-terra")
        self.assertEqual(seen_models, ["z-ai/glm-5.4", "openai/gpt-6.1-terra"])

    def test_gemini_json_repair_includes_original_contents(self) -> None:
        seen_prompts: list[str] = []

        def handler(key, model, contents, config):
            seen_prompts.append(str(contents))
            if len(seen_prompts) == 1:
                return _FakeResp("texto invalido sem json")
            return _FakeResp('{"dose": "10 mg"}')

        router = AIRouter(client_factory=lambda k, t: _FakeClient(k, handler), clock=lambda: 1000.0)
        parsed, _ = router.generate_json(
            "Material original: dose de morfina 10 mg IV.",
            keys=["k1_xxxx"],
            use_openrouter=False,
        )
        self.assertEqual(parsed, {"dose": "10 mg"})
        self.assertEqual(len(seen_prompts), 2)
        self.assertIn("dose de morfina 10 mg IV", seen_prompts[1])
        self.assertIn("texto invalido sem json", seen_prompts[1])

    def test_gemini_budget_allows_trying_three_models_on_timeouts(self) -> None:
        now_box = [1000.0]
        timeouts_seen: list[tuple[str, float]] = []

        def factory(api_key: str, timeout_s: float):
            def handler(key, model, contents, config):
                timeouts_seen.append((model, round(timeout_s, 2)))
                if len(timeouts_seen) < 3:
                    now_box[0] += timeout_s
                    raise RuntimeError("504 ReadTimeout")
                return _FakeResp("ok-3rd-model")

            return _FakeClient(api_key, handler)

        router = AIRouter(client_factory=factory, clock=lambda: now_box[0])
        resp = router.generate("teste", keys=["k1_xxxx"], gemini_budget_s=22.0, timeout_s=15.0)
        self.assertEqual(resp.text, "ok-3rd-model")
        self.assertEqual(len(timeouts_seen), 3)
        self.assertEqual(timeouts_seen[0][0], MODEL_CASCADE[0])
        self.assertEqual(timeouts_seen[1][0], MODEL_CASCADE[1])
        self.assertEqual(timeouts_seen[2][0], MODEL_CASCADE[2])

    def test_generate_v4_cards_retries_on_truncated_card(self) -> None:
        from unittest.mock import patch
        from backend.core.ai_router import AIResponse
        from backend.core.workflows import generate_v4_cards

        calls: list[dict] = []

        def fake_gen_json(prompt, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                truncated_text = '{"cards": [{"frente": "Qual o prazo?", "verso": "O prazo é de 15 di'
                return (
                    {"cards": [{"frente": "Qual o prazo?", "verso": "O prazo é de 15 di"}]},
                    AIResponse(
                        text=truncated_text,
                        model="z-ai/glm-5.4",
                        key_index=0,
                        ttft_s=0.1,
                        total_s=0.2,
                        finish_reason="length",
                        provider="openrouter",
                    ),
                )
            full_obj = {"cards": [{"frente": "Qual o prazo?", "verso": "O prazo é de 15 dias.", "tags": ["Clinica::Geral"]}]}
            return (
                full_obj,
                AIResponse(
                    text=json.dumps(full_obj),
                    model="z-ai/glm-5.4",
                    key_index=0,
                    ttft_s=0.1,
                    total_s=0.2,
                    finish_reason="stop",
                    provider="openrouter",
                ),
            )

        r = AIRouter(clock=lambda: 1000.0)
        with patch.object(r, "generate_json", side_effect=fake_gen_json), patch(
            "backend.core.workflows._proofread_cards_ptbr_meta",
            side_effect=lambda cards, **kw: (cards, [], []),
        ):
            res = generate_v4_cards("Conteúdo sobre prazo de 15 dias", qtd=1, router=r)

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["openrouter_max_tokens"], 6144)
        self.assertEqual(calls[1]["openrouter_max_tokens"], 12288)
        self.assertIn("15 dias.", res["dados"]["cards"][0]["verso"])

    def test_default_client_factory_enforces_min_10s_server_timeout_header(self) -> None:
        from backend.core.ai_router import _default_client_factory

        c5 = _default_client_factory("fake-key", 5.0)
        req5 = c5._api_client._build_request("post", "models/gemini-3.5-flash:generateContent", {"contents": []})
        self.assertEqual(req5.timeout, 5.0)
        self.assertEqual(req5.headers.get("X-Server-Timeout"), "10")

        c45 = _default_client_factory("fake-key", 4.5)
        req45 = c45._api_client._build_request("post", "models/gemini-3.5-flash:generateContent", {"contents": []})
        self.assertEqual(req45.timeout, 4.5)
        self.assertEqual(req45.headers.get("X-Server-Timeout"), "10")

        c25 = _default_client_factory("fake-key", 25.0)
        req25 = c25._api_client._build_request("post", "models/gemini-3.5-flash:generateContent", {"contents": []})
        self.assertEqual(req25.timeout, 25.0)
        self.assertEqual(req25.headers.get("X-Server-Timeout"), "25")

    def test_classify_error_http_400_precedence_and_deadline_too_short_safety(self) -> None:
        from backend.core.ai_router import classify_error

        # HTTP 400 com 404/429/402 no corpo continua sendo client_error
        self.assertEqual(classify_error("OpenRouter HTTP 400: line 404 invalid syntax"), "client_error")
        self.assertEqual(classify_error("OpenRouter HTTP 400: max 429 items allowed"), "client_error")
        self.assertEqual(classify_error("OpenRouter HTTP 400: item 402 malformed"), "client_error")
        # Erro de deadline curto nunca deve matar o fallback como client_error
        self.assertEqual(
            classify_error(
                "400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Manually set deadline 5s is too short. Minimum allowed deadline is 10s.'}}"
            ),
            "model_outage",
        )

    def test_generate_json_skips_openrouter_retry_after_billing_402(self) -> None:
        from unittest.mock import patch

        or_calls: list[str] = []

        def fake_or(*args, **kwargs):
            or_calls.append(args[1])
            raise RuntimeError("OpenRouter HTTP 402: Insufficient credits")

        def fake_gemini(key, model, contents, config):
            return _FakeResp("nao eh json")

        router = AIRouter(
            client_factory=lambda k, t: _FakeClient(k, fake_gemini),
            clock=lambda: 1000.0,
        )
        with patch("backend.core.ai_router._call_openrouter", side_effect=fake_or), patch(
            "backend.core.ai_router.get_active_openrouter_config",
            return_value={"api_key": "sk-or-test", "model": "z-ai/glm-5.4", "fallback_model": "openai/gpt-6.1-terra"},
        ):
            with self.assertRaises(AIRouterError) as ctx:
                router.generate_json(
                    "gere json",
                    keys=["k1_xxxx"],
                    prefer_openrouter=True,
                    task_profile="deep_card",
                )

        # OpenRouter só foi tentado 1 vez (no 402 inicial), não foi chamado de novo após falha JSON do Gemini
        self.assertEqual(or_calls, ["z-ai/glm-5.4"])
        self.assertTrue(any(a.kind == "billing_error" for a in ctx.exception.attempts))


if __name__ == "__main__":
    unittest.main()
