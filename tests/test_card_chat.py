import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.core.user_auth import (
    AuthUser,
    RequestVaultContext,
    get_current_context,
    reset_current_context,
    set_current_context,
)
from backend.core.workflows import chat_v4_card, optimize_v4_card
from backend.main import _attach_usage_telemetry


class _MockRouter:
    def __init__(self, payload, *, model="test-model", provider="openrouter", prompt_tokens=120, completion_tokens=80, cost_usd=0.0012):
        self.payload = payload
        self.model = model
        self.provider = provider
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.cost_usd = cost_usd
        self.calls = []
        self.seen_user_ids = []

    def generate_json(self, contents, **kwargs):
        validator = kwargs.get("validator")
        ctx = get_current_context()
        self.seen_user_ids.append(ctx.user.user_id if ctx and ctx.user else None)
        self.calls.append({"contents": contents, "kwargs": kwargs})
        payload = self.payload
        if isinstance(payload, list):
            # Sequência de respostas para testar validação rejeitando a 1ª e aceitando a 2ª
            for candidate in payload:
                if validator:
                    ok, reason = validator(candidate)
                    if not ok:
                        continue
                return candidate, self._resp()
            raise AssertionError("Nenhum payload mock passou no validator.")
        if validator:
            ok, reason = validator(payload)
            if not ok:
                raise ValueError(f"Validator rejected mock payload: {reason}")
        return payload, self._resp()

    def _resp(self):
        return SimpleNamespace(
            model=self.model,
            provider=self.provider,
            ttft_s=0.45,
            total_s=1.25,
            wall_s=1.25,
            fallback_used=False,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            cached_tokens=0,
            reasoning_tokens=0,
            cost_usd=self.cost_usd,
            cost_source="openrouter",
            key_index=0,
            attempts=[],
            finish_reason="stop",
            text="{}",
            usage_ledger=None,
        )


class TestCardChat(unittest.TestCase):
    def test_pure_question_does_not_update_card(self):
        router = _MockRouter(
            {
                "resposta_usuario": "Sim, você entendeu corretamente: a primeira escolha no choque anafilático é adrenalina IM no vasto lateral.",
                "atualizou_card": False,
                "resumo_mudanca": "",
                "card": None,
            }
        )
        card = {
            "card_id": 101,
            "note_id": 202,
            "deck": "Clínica::Emergência",
            "frente": "<div>Qual a conduta imediata na anafilaxia?</div>",
            "verso": "<div><b>Adrenalina IM</b> 0,3-0,5 mg</div>",
            "tags": ["Clinica::Emergencia"],
        }
        res = chat_v4_card(
            card,
            "Entendi certo que adrenalina IM vem antes do corticoide?",
            historico=[{"role": "user", "content": "Oi"}, {"role": "assistant", "content": "Pode perguntar."}],
            study_mode="rapida",
            router=router,
        )
        self.assertEqual(res["dados"]["atualizou_card"], False)
        self.assertIsNone(res["dados"]["card"])
        self.assertIn("adrenalina IM", res["dados"]["resposta_usuario"])
        self.assertEqual(res["dados"]["resumo_mudanca"], "")
        self.assertEqual(router.calls[0]["kwargs"]["task_profile"], "clinical_card")
        self.assertTrue(len(router.calls[0]["kwargs"]["system_instruction"]) >= 1024)

    def test_edit_request_preserves_images_and_blocks_empty_td(self):
        bad_payload = {
            "resposta_usuario": "Vou organizar em tabela.",
            "atualizou_card": True,
            "resumo_mudanca": "Organizou em tabela.",
            "card": {
                "frente": "<div>Qual o achado?</div>",
                "verso": "<table><tr><td>Item</td><td>   </td></tr></table>",
                "tags": ["Cardio::ECG"],
            },
        }
        good_payload = {
            "resposta_usuario": "Deixei mais enxuto e mantive os valores críticos.",
            "atualizou_card": True,
            "resumo_mudanca": "Verso resumido em tabela completa.",
            "card": {
                "frente": "<div>Qual o achado?</div>",
                "verso": "<table><tr><td><b>Critério</b></td><td><b>Supra ST</b></td></tr></table>",
                "rodape": "Cardiologia / ECG",
                "tags": ["Cardio::ECG"],
            },
        }
        router = _MockRouter([bad_payload, good_payload])
        card = {
            "card_id": 77,
            "note_id": 88,
            "deck": "Cardiologia::ECG",
            "frente": '<div>Qual o ritmo? <img src="https://example.com/ecg.png" alt="ECG" /></div>',
            "verso": "<div>Fibrilação atrial</div>",
            "tags": ["Cardio::ECG"],
        }
        with patch("backend.core.workflows._build_card_vision_contents", side_effect=lambda f, v, p: p):
            res = chat_v4_card(
                card,
                "Deixe mais enxuto em uma tabela",
                study_mode="estrategica",
                router=router,
            )
        self.assertTrue(res["dados"]["atualizou_card"])
        self.assertEqual(res["dados"]["resumo_mudanca"], "Verso resumido em tabela completa.")
        updated = res["dados"]["card"]
        self.assertIsNotNone(updated)
        self.assertEqual(updated["card_id"], 77)
        self.assertEqual(updated["note_id"], 88)
        self.assertEqual(updated["deck"], "Cardiologia::ECG")
        # Imagem original preservada mesmo sem a IA repetir <img>
        self.assertIn("https://example.com/ecg.png", updated["frente"])
        # Validador bloqueou o payload com <td> vazia
        validator = router.calls[0]["kwargs"]["validator"]
        ok_bad, err_bad = validator(bad_payload)
        self.assertFalse(ok_bad)
        self.assertIn("<td>", err_bad)

    def test_contextvar_and_usage_telemetry_preserved(self):
        router = _MockRouter(
            {
                "resposta_usuario": "Corrigindo: nesse caso a conduta é cardioversão sincronizada.",
                "atualizou_card": False,
                "resumo_mudanca": "",
                "card": None,
            }
        )
        token = set_current_context(
            RequestVaultContext(user=AuthUser(user_id="user-chat-test-1", email="test@example.com"))
        )
        try:
            res = chat_v4_card(
                {"frente": "<div>Taquicardia instável</div>", "verso": "<div>Cardioversão</div>"},
                "Posso usar amiodarona primeiro?",
                router=router,
            )
            self.assertEqual(router.seen_user_ids, ["user-chat-test-1"])
            attached = _attach_usage_telemetry(res, "anki_card_chat")
            self.assertIn("usage_telemetry", attached)
            self.assertEqual(attached["usage_telemetry"]["action"], "anki_card_chat")
            self.assertEqual(attached["usage_telemetry"]["model"], "test-model")
        finally:
            reset_current_context(token)

    def test_optimize_returns_optional_nota_ia(self):
        router = _MockRouter(
            {
                "frente": "<div>Frente V4</div>",
                "verso": "<div>Verso V4</div>",
                "tags": ["Clinica::Geral"],
                "nota_ia": "Resumi o verso e destaquei o valor de corte para facilitar a revisão.",
            }
        )
        res = optimize_v4_card(
            {"frente": "<div>Frente antiga</div>", "verso": "<div>Verso antigo longo</div>", "tags": ["Clinica::Geral"]},
            router=router,
        )
        self.assertEqual(
            res["dados"]["nota_ia"],
            "Resumi o verso e destaquei o valor de corte para facilitar a revisão.",
        )

    def test_optimize_handles_missing_nota_ia(self):
        router = _MockRouter(
            {
                "frente": "<div>Frente V4</div>",
                "verso": "<div>Verso V4</div>",
                "tags": ["Clinica::Geral"],
            }
        )
        res = optimize_v4_card(
            {"frente": "<div>Frente antiga</div>", "verso": "<div>Verso antigo</div>"},
            router=router,
        )
        self.assertEqual(res["dados"]["nota_ia"], "")

    def test_contexto_extra_injected_when_provided(self):
        router = _MockRouter(
            {
                "resposta_usuario": "Mantenho este fragmento atômico focado apenas na dose.",
                "atualizou_card": False,
                "resumo_mudanca": "",
                "card": None,
            }
        )
        ctx_text = "Este card é o fragmento #2 (Dose de ataque) extraído do card original; mantenha-o atômico."
        res = chat_v4_card(
            {"frente": "<div>Dose de ataque?</div>", "verso": "<div>15 mg/kg</div>"},
            "Faltou alguma exceção do card original?",
            card_original={"frente": "<div>Card mãe completo</div>", "verso": "<div>Conduta + dose + exceções</div>"},
            contexto_extra=ctx_text,
            router=router,
        )
        sent_prompt = str(router.calls[0]["contents"])
        self.assertIn("CONTEXTO ADICIONAL", sent_prompt)
        self.assertIn(ctx_text, sent_prompt)
        self.assertFalse(res["dados"]["atualizou_card"])
        self.assertEqual(router.calls[0]["kwargs"].get("reasoning_effort"), "medium")
        self.assertIn("VOLP", router.calls[0]["kwargs"]["system_instruction"])

    def test_chat_passes_real_history_and_cross_audit_on_challenge(self):
        class _CrossAuditRouter(_MockRouter):
            def is_gemini_healthy(self, **kwargs):
                return True

            def generate(self, contents, **kwargs):
                self.calls.append({"kind": "generate", "contents": contents, "kwargs": kwargs})
                return SimpleNamespace(
                    text="O aluno tem razão: 'choquear' é gíria coloquial não dicionarizada; use 'entrar em choque'.",
                    model="gemini-3-flash-preview",
                    provider="gemini",
                )

        router = _CrossAuditRouter(
            {
                "resposta_usuario": "Você tem razão: troquei 'choquear' por 'entrar em choque'.",
                "atualizou_card": True,
                "resumo_mudanca": "Substituído 'choquear' por 'entrar em choque'.",
                "card": {
                    "frente": "<div>Pancreatite moderada?</div>",
                    "verso": "<div>O paciente pode até choquear em &lt; 48h.</div>",
                    "tags": ["Gastro::Pancreatite"],
                },
            }
        )
        res = chat_v4_card(
            {"frente": "<div>Pancreatite moderada?</div>", "verso": "<div>O paciente pode até choquear.</div>"},
            "Não seria chocar? Está com erro de grafia.",
            historico=[
                {"role": "user", "content": "Está com erro de grafia"},
                {"role": "assistant", "content": "Não encontrei erro"},
            ],
            router=router,
        )
        chat_call = next(c for c in router.calls if "validator" in c["kwargs"])
        self.assertEqual(
            chat_call["kwargs"].get("history_messages"),
            [
                {"role": "user", "content": "Está com erro de grafia"},
                {"role": "assistant", "content": "Não encontrei erro"},
            ],
        )
        self.assertIn("PARECER INDEPENDENTE DE AUDITORIA", str(chat_call["contents"]))
        # Trava deterministica + revisor garantem que 'choquear' nao vaze no card atualizado
        self.assertNotIn("choquear", res["dados"]["card"]["verso"].lower())
        self.assertIn("entrar em choque", res["dados"]["card"]["verso"].lower())

    def test_contextualizar_requires_details_drawer_and_sanitizes_slang(self):
        bad_without_details = {
            "frente": "<div>Frente</div>",
            "verso": "<div>Verso sem gaveta</div>",
            "tags": ["Gastro::Pancreatite"],
        }
        good_with_details = {
            "frente": '<div><span>📍 Gastro › Pancreatite</span></div><div>Qual a definição?</div>',
            "verso": (
                "<div>O paciente pode até choquear.</div>"
                '<details><summary>🧭 Entender do zero (contexto &amp; mapa do tema)</summary>'
                "<div>▸ <b>Onde isso entra:</b> Classificação de Atlanta</div></details>"
            ),
            "tags": ["Gastro::Pancreatite"],
            "nota_ia": "Adicionada trilha e gaveta Entender do zero.",
        }
        router = _MockRouter([bad_without_details, good_with_details])
        res = optimize_v4_card(
            {
                "frente": "<div>Qual a definição?</div>",
                "verso": "<div>Definição</div>",
                "deck": "Gastroenterologia::Pancreatite",
                "tags": ["Gastro::Pancreatite"],
            },
            objetivo="contextualizar",
            router=router,
        )
        sent_prompt = str(router.calls[0]["contents"])
        self.assertIn("MODO CONTEXTUALIZAR DO ZERO", sent_prompt)
        self.assertIn("Baralho atual: Gastroenterologia::Pancreatite", sent_prompt)
        self.assertIn("<details>", res["dados"]["card"]["verso"])
        self.assertNotIn("choquear", res["dados"]["card"]["verso"].lower())
        self.assertIn("entrar em choque", res["dados"]["card"]["verso"].lower())

    def test_optimize_reports_all_pipeline_stages_and_merged_usage(self):
        class _TwoStageRouter(_MockRouter):
            def is_gemini_healthy(self, **kwargs):
                return True

            def generate_json(self, contents, **kwargs):
                self.calls.append({"contents": contents, "kwargs": kwargs})
                if kwargs.get("prefer_openrouter") is False:
                    resp = SimpleNamespace(
                        text='{"correcoes":[{"card_idx":1,"errado":"definiçao","correto":"definição"}]}',
                        model="gemini-3-flash-preview",
                        provider="gemini",
                        key_index=0,
                        ttft_s=0.8,
                        total_s=4.2,
                        wall_s=4.2,
                        finish_reason="stop",
                        attempts=[SimpleNamespace(model="gemini-3-flash-preview", kind="")],
                        fallback_used=False,
                        base64_stripped=False,
                        prompt_tokens=300,
                        completion_tokens=40,
                        cached_tokens=0,
                        reasoning_tokens=0,
                        cost_usd=0.0,
                        cost_source="free_tier",
                        usage_ledger=[
                            {
                                "provider": "gemini",
                                "model": "gemini-3-flash-preview",
                                "prompt_tokens": 300,
                                "completion_tokens": 40,
                                "cached_tokens": 0,
                                "reasoning_tokens": 0,
                                "cost_usd": 0.0,
                                "cost_source": "free_tier",
                                "elapsed_s": 4.2,
                            }
                        ],
                    )
                    return {"correcoes": [{"card_idx": 1, "errado": "definiçao", "correto": "definição"}]}, resp

                payload = {
                    "frente": "<div>Qual a definiçao?</div>",
                    "verso": "<div>Resposta limpa</div>",
                    "tags": ["Clinica::Teste"],
                    "nota_ia": "Organizado.",
                }
                resp = SimpleNamespace(
                    text="{}",
                    model="z-ai/glm-5.4",
                    provider="openrouter",
                    key_index=0,
                    ttft_s=1.0,
                    total_s=2.7,
                    wall_s=2.7,
                    finish_reason="stop",
                    attempts=[SimpleNamespace(model="z-ai/glm-5.4", kind="")],
                    fallback_used=False,
                    base64_stripped=False,
                    prompt_tokens=1000,
                    completion_tokens=200,
                    cached_tokens=0,
                    reasoning_tokens=50,
                    cost_usd=0.005,
                    cost_source="api_exact",
                    usage_ledger=[
                        {
                            "provider": "openrouter",
                            "model": "z-ai/glm-5.4",
                            "prompt_tokens": 1000,
                            "completion_tokens": 200,
                            "cached_tokens": 0,
                            "reasoning_tokens": 50,
                            "cost_usd": 0.005,
                            "cost_source": "api_exact",
                            "elapsed_s": 2.7,
                        }
                    ],
                )
                return payload, resp

        router = _TwoStageRouter({})
        res = optimize_v4_card(
            {"frente": "<div>Pergunta?</div>", "verso": "<div>Resposta</div>", "tags": ["Clinica::Teste"]},
            router=router,
        )
        etapas = res.get("etapas") or []
        stage_ids = [s["stage"] for s in etapas]
        self.assertEqual(stage_ids, ["geracao", "revisor_ptbr"])
        rev_stage = etapas[1]
        self.assertEqual(rev_stage["status"], "corrigido")
        self.assertEqual(rev_stage["model"], "gemini-3-flash-preview")
        self.assertIn("definição", res["dados"]["card"]["frente"])
        by_model = res["usage_breakdown"]["by_model"]
        self.assertEqual({m["model"] for m in by_model}, {"z-ai/glm-5.4", "gemini-3-flash-preview"})
        self.assertAlmostEqual(res["usage_breakdown"]["total_elapsed_s"], 6.9, places=1)
        self.assertEqual(res["prompt_tokens"], 1300)
        self.assertEqual(res["completion_tokens"], 240)
        self.assertAlmostEqual(res["cost_usd"], 0.005, places=6)

    def test_optimize_reports_proofreader_timeout_as_error_stage(self):
        class _TimeoutProofreaderRouter(_MockRouter):
            def is_gemini_healthy(self, **kwargs):
                return True

            def generate_json(self, contents, **kwargs):
                if kwargs.get("prefer_openrouter") is False:
                    raise TimeoutError("Request timed out after 4.5s")
                return super().generate_json(contents, **kwargs)

        router = _TimeoutProofreaderRouter(
            {"frente": "<div>Pergunta</div>", "verso": "<div>Resposta</div>", "tags": ["Clinica::Teste"]}
        )
        res = optimize_v4_card(
            {"frente": "<div>Pergunta</div>", "verso": "<div>Resposta</div>", "tags": ["Clinica::Teste"]},
            router=router,
        )
        rev_stage = next(s for s in res["etapas"] if s["stage"] == "revisor_ptbr")
        self.assertEqual(rev_stage["status"], "erro")
        self.assertIn("timeout", rev_stage["detail"].lower())
        self.assertIn("Resposta", res["dados"]["card"]["verso"])

    def test_chat_reports_cross_audit_stage_and_usage(self):
        class _FullChatRouter(_MockRouter):
            def is_gemini_healthy(self, **kwargs):
                return True

            def generate(self, contents, **kwargs):
                self.calls.append({"kind": "generate", "contents": contents, "kwargs": kwargs})
                return SimpleNamespace(
                    text="O aluno tem razão: use 'entrar em choque'.",
                    model="gemini-3-flash-preview",
                    provider="gemini",
                    ttft_s=0.5,
                    total_s=1.8,
                    wall_s=1.8,
                    attempts=[],
                    prompt_tokens=180,
                    completion_tokens=30,
                    cached_tokens=0,
                    reasoning_tokens=0,
                    cost_usd=0.0,
                    cost_source="free_tier",
                    usage_ledger=[
                        {
                            "provider": "gemini",
                            "model": "gemini-3-flash-preview",
                            "prompt_tokens": 180,
                            "completion_tokens": 30,
                            "cost_usd": 0.0,
                            "cost_source": "free_tier",
                            "elapsed_s": 1.8,
                        }
                    ],
                )

            def generate_json(self, contents, **kwargs):
                if kwargs.get("prefer_openrouter") is False:
                    resp = SimpleNamespace(
                        text='{"correcoes":[]}',
                        model="gemini-3-flash-preview",
                        provider="gemini",
                        key_index=0,
                        ttft_s=0.4,
                        total_s=1.2,
                        wall_s=1.2,
                        attempts=[],
                        prompt_tokens=200,
                        completion_tokens=15,
                        cached_tokens=0,
                        reasoning_tokens=0,
                        cost_usd=0.0,
                        cost_source="free_tier",
                        usage_ledger=[
                            {
                                "provider": "gemini",
                                "model": "gemini-3-flash-preview",
                                "prompt_tokens": 200,
                                "completion_tokens": 15,
                                "cost_usd": 0.0,
                                "cost_source": "free_tier",
                                "elapsed_s": 1.2,
                            }
                        ],
                    )
                    return {"correcoes": []}, resp
                return super().generate_json(contents, **kwargs)

        router = _FullChatRouter(
            {
                "resposta_usuario": "Corrigido para 'entrar em choque'.",
                "atualizou_card": True,
                "resumo_mudanca": "Ajuste gramatical",
                "card": {
                    "frente": "<div>Pancreatite?</div>",
                    "verso": "<div>Pode até choquear.</div>",
                    "tags": ["Gastro::Pancreatite"],
                },
            }
        )
        res = chat_v4_card(
            {"frente": "<div>Pancreatite?</div>", "verso": "<div>Pode choquear.</div>"},
            "Está com erro de grafia?",
            router=router,
        )
        stage_ids = [s["stage"] for s in res["etapas"]]
        self.assertEqual(stage_ids, ["auditoria_chat", "chat", "filtro_ptbr", "revisor_ptbr"])
        self.assertNotIn("choquear", res["dados"]["card"]["verso"].lower())
        self.assertEqual(res["telemetria"]["etapas"], res["etapas"])
        self.assertIn("gemini-3-flash-preview", {m["model"] for m in res["usage_breakdown"]["by_model"]})

    def test_build_usage_breakdown_accumulates_elapsed_s(self):
        from backend.core.ai_router import build_usage_breakdown

        bd = build_usage_breakdown(
            [
                {
                    "provider": "openrouter",
                    "model": "z-ai/glm-5.4",
                    "prompt_tokens": 500,
                    "completion_tokens": 100,
                    "cost_usd": 0.002,
                    "elapsed_s": 2.7,
                },
                {
                    "provider": "gemini",
                    "model": "gemini-3-flash-preview",
                    "prompt_tokens": 250,
                    "completion_tokens": 25,
                    "cost_usd": 0.0,
                    "elapsed_s": 4.5,
                },
            ]
        )
        self.assertAlmostEqual(bd["total_elapsed_s"], 7.2, places=2)
        by_model = {r["model"]: r for r in bd["by_model"]}
        self.assertAlmostEqual(by_model["z-ai/glm-5.4"]["elapsed_s"], 2.7, places=2)
        self.assertAlmostEqual(by_model["gemini-3-flash-preview"]["elapsed_s"], 4.5, places=2)


if __name__ == "__main__":
    unittest.main()
