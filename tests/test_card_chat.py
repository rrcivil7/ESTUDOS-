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
        self.assertEqual(router.calls[0]["kwargs"]["task_profile"], "active_study_chat")
        self.assertEqual(router.calls[0]["kwargs"]["prefer_openrouter"], False)
        self.assertEqual(router.calls[0]["kwargs"]["use_paid_gemini"], False)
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
                if kwargs.get("use_openrouter") is False:
                    resp = SimpleNamespace(
                        text='{"correcoes":[{"card_idx":1,"errado":"definiçao","correto":"definição"}]}',
                        model="gemini-3.5-flash-lite",
                        provider="gemini",
                        key_index=0,
                        ttft_s=0.8,
                        total_s=4.2,
                        wall_s=4.2,
                        finish_reason="stop",
                        attempts=[SimpleNamespace(model="gemini-3.5-flash-lite", kind="")],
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
                                "model": "gemini-3.5-flash-lite",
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
        self.assertEqual(stage_ids, ["geracao"])
        by_model = res["usage_breakdown"]["by_model"]
        self.assertEqual({m["model"] for m in by_model}, {"z-ai/glm-5.4"})
        self.assertEqual(res["prompt_tokens"], 1000)
        self.assertEqual(res["completion_tokens"], 200)
        self.assertAlmostEqual(res["cost_usd"], 0.005, places=6)

        from backend.core.workflows import _proofread_cards_ptbr_meta

        rev_cards, rev_stages, _ = _proofread_cards_ptbr_meta(
            [{"frente": "<div>Qual a definiçao?</div>", "verso": "<div>Resposta limpa</div>"}],
            router=router,
            source_model="z-ai/glm-5.4",
            run_llm=True,
        )
        self.assertEqual(rev_stages[0]["stage"], "revisor_ptbr")
        self.assertEqual(rev_stages[0]["status"], "corrigido")
        self.assertEqual(rev_stages[0]["model"], "gemini-3.5-flash-lite")
        self.assertIn("definição", rev_cards[0]["frente"])

    def test_optimize_reports_proofreader_timeout_as_error_stage(self):
        from backend.core.workflows import _proofread_cards_ptbr_meta

        class _TimeoutProofreaderRouter(_MockRouter):
            def is_gemini_healthy(self, **kwargs):
                return True

            def generate_json(self, contents, **kwargs):
                if kwargs.get("use_openrouter") is False:
                    raise TimeoutError("Request timed out after 4.5s")
                return super().generate_json(contents, **kwargs)

        router = _TimeoutProofreaderRouter(
            {"frente": "<div>Pergunta</div>", "verso": "<div>Resposta</div>", "tags": ["Clinica::Teste"]}
        )
        rev_cards, rev_stages, _ = _proofread_cards_ptbr_meta(
            [{"frente": "<div>Pergunta</div>", "verso": "<div>Resposta</div>"}],
            router=router,
            source_model="z-ai/glm-5.4",
            run_llm=True,
        )
        rev_stage = next(s for s in rev_stages if s["stage"] == "revisor_ptbr")
        self.assertEqual(rev_stage["status"], "erro")
        self.assertIn("timeout", rev_stage["detail"].lower())
        self.assertIn("Resposta", rev_cards[0]["verso"])

    def test_chat_reports_cross_audit_stage_and_usage(self):
        class _FullChatRouter(_MockRouter):
            def is_gemini_healthy(self, **kwargs):
                return True

            def generate(self, contents, **kwargs):
                self.calls.append({"kind": "generate", "contents": contents, "kwargs": kwargs})
                return SimpleNamespace(
                    text="O aluno tem razão: use 'entrar em choque'.",
                    model="gemini-4-hydrogen",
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
                            "model": "gemini-4-hydrogen",
                            "prompt_tokens": 180,
                            "completion_tokens": 30,
                            "cost_usd": 0.0,
                            "cost_source": "free_tier",
                            "elapsed_s": 1.8,
                        }
                    ],
                )

            def generate_json(self, contents, **kwargs):
                if kwargs.get("use_openrouter") is False:
                    resp = SimpleNamespace(
                        text='{"correcoes":[]}',
                        model="gemini-3.5-flash-lite",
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
                                "model": "gemini-3.5-flash-lite",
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
        self.assertEqual(stage_ids, ["auditoria_chat", "chat", "filtro_ptbr"])
        self.assertNotIn("choquear", res["dados"]["card"]["verso"].lower())
        self.assertEqual(res["telemetria"]["etapas"], res["etapas"])
        self.assertIn("gemini-4-hydrogen", {m["model"] for m in res["usage_breakdown"]["by_model"]})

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
                    "provider": "gemini_paid",
                    "model": "gemini-helium",
                    "service_tier": "flex",
                    "prompt_tokens": 250,
                    "completion_tokens": 25,
                    "cost_usd": 0.001,
                    "cost_source": "estimated_flex",
                    "elapsed_s": 4.5,
                },
            ]
        )
        self.assertAlmostEqual(bd["total_elapsed_s"], 7.2, places=2)
        self.assertAlmostEqual(bd["total_cost_usd"], 0.003, places=5)
        by_model = {r["model"]: r for r in bd["by_model"]}
        self.assertAlmostEqual(by_model["z-ai/glm-5.4"]["elapsed_s"], 2.7, places=2)
        self.assertAlmostEqual(by_model["gemini-helium"]["elapsed_s"], 4.5, places=2)

    def test_complexity_routing_sends_simple_edits_to_flash_lite_and_clinical_to_helium(self):
        from backend.core.ai_router import CARD_GEMINI_CASCADE

        router_simple = _MockRouter(
            {"frente": "<div>Qual o diagnóstico?</div>", "verso": "<div>Colangite aguda</div>", "tags": ["Cirurgia::Vias_Biliares"]}
        )
        optimize_v4_card(
            {"frente": "<div>Qual o diagnostico?</div>", "verso": "<div>Colangite aguda</div>"},
            instrucao_extra="Corrija apenas a ortografia e acentuação",
            router=router_simple,
        )
        kw_simple = router_simple.calls[0]["kwargs"]
        self.assertEqual(kw_simple["task_profile"], "simple_card_edit")
        self.assertEqual(kw_simple["gemini_models"], ["gemini-3.5-flash-lite"])
        self.assertEqual(kw_simple["use_paid_gemini"], False)
        self.assertEqual(kw_simple["gemini_budget_s"], 8.0)

        router_clinical = _MockRouter(
            {"frente": "<div>Critérios de Tóquio na Colangite?</div>", "verso": "<div><b>Grau II:</b><br>▸ Febre ≥ 39 °C</div>", "tags": ["Cirurgia::Vias_Biliares"]}
        )
        optimize_v4_card(
            {"frente": "<div>Critérios de Tóquio na Colangite?</div>", "verso": "<div>Grau II (febre, leuco, idade, BT, albumina)</div>"},
            instrucao_extra="Melhore a visualização gráfica em tópicos um acima do outro e confira critérios de Tóquio",
            router=router_clinical,
        )
        kw_clin = router_clinical.calls[0]["kwargs"]
        self.assertEqual(kw_clin["task_profile"], "deep_card")
        self.assertEqual(kw_clin["gemini_models"], CARD_GEMINI_CASCADE)
        self.assertEqual(kw_clin["thinking_level"], "MEDIUM")
        self.assertEqual(kw_clin["use_paid_gemini"], False)

    def test_vertical_stacking_validator_rejects_cramped_tg18_parentheses(self):
        from backend.core.study_guardrails import has_cramped_parenthetical_list

        # Reproduz o bug exato das capturas de Colangite Aguda (Grau II/III embolados em parênteses)
        cramped_verso = (
            "<div><b>Grau II (Moderada):</b> ≥ 2 critérios "
            "(febre ≥ 39 °C, leuco > 12.000 ou < 4.000, idade ≥ 75 anos, BT ≥ 5, glicemia > 200)</div>"
        )
        stacked_verso = (
            "<div><b>Grau II (Moderada — ≥ 2 critérios):</b><br>"
            "▸ Febre ≥ 39 °C<br>"
            "▸ Leucócitos > 12.000 ou < 4.000<br>"
            "▸ Idade ≥ 75 anos<br>"
            "▸ Bilirrubina total ≥ 5 mg/dL<br>"
            "▸ Hipoalbuminemia</div>"
        )
        self.assertTrue(has_cramped_parenthetical_list(cramped_verso))
        self.assertEqual(has_cramped_parenthetical_list(stacked_verso), [])

        validator_results: list[tuple[bool, str]] = []

        class _ValidatorCheckRouter(_MockRouter):
            def generate_json(self, contents, **kwargs):
                val = kwargs.get("validator")
                if callable(val):
                    validator_results.append(val({"frente": "<div>Colangite</div>", "verso": cramped_verso}))
                    validator_results.append(val({"frente": "<div>Colangite</div>", "verso": stacked_verso}))
                return super().generate_json(contents, **kwargs)

        router = _ValidatorCheckRouter({"frente": "<div>Colangite</div>", "verso": stacked_verso})
        optimize_v4_card(
            {"frente": "<div>Colangite</div>", "verso": cramped_verso},
            instrucao_extra="Melhore a visualização gráfica em tópicos um acima do outro",
            router=router,
        )
        self.assertEqual(len(validator_results), 2)
        self.assertFalse(validator_results[0][0])
        self.assertIn("parênteses", validator_results[0][1].lower())
        self.assertTrue(validator_results[1][0])

    def test_proofreader_skips_llm_call_for_helium_and_hydrogen_but_runs_local_slang_filter(self):
        class _HeliumRouter(_MockRouter):
            def is_gemini_healthy(self, **kwargs):
                return True

            def generate_json(self, contents, **kwargs):
                self.calls.append({"contents": contents, "kwargs": kwargs})
                resp = SimpleNamespace(
                    text="{}",
                    model="gemini-helium",
                    provider="gemini",
                    key_index=1,
                    ttft_s=0.5,
                    total_s=1.0,
                    wall_s=1.0,
                    finish_reason="stop",
                    attempts=[],
                    fallback_used=False,
                    base64_stripped=False,
                    prompt_tokens=500,
                    completion_tokens=200,
                    cached_tokens=0,
                    reasoning_tokens=100,
                    cost_usd=0.0,
                    cost_source="free_tier",
                    usage_ledger=[],
                )
                return {
                    "frente": "<div>Pergunta?</div>",
                    "verso": "<div>Pode até choquear se atrasar.</div>",
                    "tags": ["Clinica::Choque"],
                }, resp

        router = _HeliumRouter({})
        res = optimize_v4_card(
            {"frente": "<div>Pergunta?</div>", "verso": "<div>Resposta</div>"},
            router=router,
        )
        # Apenas 1 chamada LLM (não chamou revisor_ptbr extra), mas filtro determinístico local corrigiu 'choquear'
        self.assertEqual(len(router.calls), 1)
        self.assertIn("entrar em choque", res["dados"]["card"]["verso"])
        self.assertEqual([s["stage"] for s in res["etapas"]], ["geracao", "filtro_ptbr"])

    def test_audit_v4_card_guidelines_uses_google_search_and_returns_sources_and_suggested_card(self):
        from unittest.mock import patch
        from backend.core.workflows import audit_v4_card_guidelines

        seen_kwargs: list[dict] = []

        class _AuditRouter:
            def is_paid_daily_cap_reached(self):
                return False

            def generate(self, contents, **kwargs):
                seen_kwargs.append(kwargs)
                return SimpleNamespace(
                    text=(
                        '{"status": "erro_encontrado", '
                        '"resumo": "No TG18 Grau II, o 5º critério é hipoalbuminemia (< 0,7x LIN), não glicemia > 200 (Ranson).", '
                        '"achados": [{"trecho": "glicemia > 200", "problema": "Critério de Ranson trocado no TG18", '
                        '"correcao": "Hipoalbuminemia (< 0,7 × limite inferior da normalidade)", "diretriz": "Tokyo Guidelines 2018 (TG18)"}], '
                        '"card_sugerido": {"frente": "<div>Classificação de Tóquio (TG18) na Colangite Aguda?</div>", '
                        '"verso": "<div><b>Grau II (≥ 2 critérios):</b><br>▸ Febre ≥ 39 °C<br>▸ Leucócitos > 12.000 ou < 4.000<br>▸ Idade ≥ 75 anos<br>▸ BT ≥ 5 mg/dL<br>▸ Hipoalbuminemia</div>", '
                        '"tags": ["Cirurgia::Vias_Biliares"]}}'
                    ),
                    model="gemini-4-hydrogen",
                    provider="gemini_paid",
                    service_tier="standard",
                    key_index=0,
                    ttft_s=1.1,
                    total_s=2.4,
                    wall_s=2.4,
                    finish_reason="stop",
                    attempts=[],
                    fallback_used=False,
                    base64_stripped=False,
                    prompt_tokens=900,
                    completion_tokens=300,
                    cached_tokens=0,
                    reasoning_tokens=400,
                    cost_usd=0.0066,
                    cost_source="estimated_standard",
                    grounding_sources=[
                        {
                            "title": "Tokyo Guidelines 2018: diagnostic criteria and severity grading of acute cholangitis",
                            "uri": "https://pubmed.ncbi.nlm.nih.gov/29032584/",
                            "domain": "pubmed.ncbi.nlm.nih.gov",
                        }
                    ],
                    usage_ledger=[],
                )

        with patch("backend.core.workflows.get_active_gemini_paid_key", return_value="paid_test_key"):
            res = audit_v4_card_guidelines(
                {
                    "card_id": 77,
                    "deck": "Cirurgia (MEDCURSO)",
                    "frente": "<div>Classificação de Tóquio na Colangite Aguda?</div>",
                    "verso": "<div>Grau II: febre ≥ 39 °C, leuco > 12.000, idade ≥ 75, BT ≥ 5, glicemia > 200</div>",
                    "tags": ["Cirurgia::Vias_Biliares"],
                },
                router=_AuditRouter(),
            )

        self.assertTrue(seen_kwargs[0]["enable_google_search"])
        self.assertTrue(seen_kwargs[0]["use_paid_gemini"])
        self.assertEqual(res["dados"]["status"], "erro_encontrado")
        self.assertTrue(res["dados"]["usou_busca_web"])
        self.assertEqual(len(res["dados"]["fontes"]), 1)
        self.assertIn("hipoalbuminemia", res["dados"]["achados"][0]["correcao"].lower())
        self.assertIsNotNone(res["dados"]["card_sugerido"])
        self.assertEqual(res["dados"]["card_sugerido"]["card_id"], 77)

    def test_optimize_v4_cards_batch_skips_images_and_uses_flex_tier(self):
        from backend.core.workflows import optimize_v4_cards_batch

        batch_resp_payload = {
            "cards": [
                {
                    "batch_key": "cid:1",
                    "frente": "<div>Qual a tríade de Charcot?</div>",
                    "verso": "<div>Febre, icterícia e dor em QSD. Pode choquear se evoluir para Reynolds.</div>",
                    "tags": ["Cirurgia::Vias_Biliares"],
                    "nota_ia": "Organizado em V4.",
                },
                {
                    "batch_key": "cid:4",
                    "frente": "<div>Qual a pêntade de Reynolds?</div>",
                    "verso": "<div>Charcot + hipotensão + alteração do sensório.</div>",
                    "tags": ["Cirurgia::Vias_Biliares"],
                    "nota_ia": "Estruturado.",
                },
            ]
        }
        router = _MockRouter(batch_resp_payload)
        res = optimize_v4_cards_batch(
            [
                {"batch_key": "cid:1", "card_id": 1, "frente": "Tríade de Charcot?", "verso": "Febre, icterícia, dor QSD"},
                {"batch_key": "cid:2", "card_id": 2, "frente": '<img src="ecg.png">Qual ritmo?', "verso": "FA"},
                {
                    "batch_key": "cid:3",
                    "card_id": 3,
                    "frente": "Card já V4?",
                    "verso": '<div style="background:rgba(30,136,229,0.13);border-left:4px solid #1e88e5;">Já formatado</div>',
                },
                {"batch_key": "cid:4", "card_id": 4, "frente": "Pêntade de Reynolds?", "verso": "Charcot + choque + confusão"},
            ],
            skip_already_v4=True,
            router=router,
        )

        # Apenas 1 chamada IA em lote Flex para os 2 elegíveis (cid:2 imagem e cid:3 já V4 foram pulados)
        self.assertEqual(len(router.calls), 1)
        kw = router.calls[0]["kwargs"]
        self.assertEqual(kw["paid_service_tier"], "flex")
        self.assertEqual(kw["allow_flex_fallback_to_standard"], False)
        self.assertEqual(kw["thinking_level"], "MEDIUM")
        self.assertEqual(kw["paid_thinking_level"], "HIGH")
        self.assertEqual(kw["use_paid_gemini"], True)
        self.assertEqual(res["dados"]["skipped_ids"], ["cid:2", "cid:3"])
        self.assertEqual(res["dados"]["processed_count"], 2)
        self.assertIn("cid:1", res["dados"]["drafts"])
        self.assertIn("cid:4", res["dados"]["drafts"])
        self.assertNotIn("choquear", res["dados"]["drafts"]["cid:1"]["verso"].lower())
        self.assertIn("entrar em choque", res["dados"]["drafts"]["cid:1"]["verso"].lower())

    def test_v4_system_prompt_includes_ptbr_review_and_keeps_medium_thinking(self):
        from backend.core.anki_free_html import V4_DIRECT_HTML_SYSTEM

        self.assertIn("VOLP/ABL", V4_DIRECT_HTML_SYSTEM)
        self.assertIn("força tensional", V4_DIRECT_HTML_SYSTEM)
        router = _MockRouter(
            {"frente": "<div>Pergunta?</div>", "verso": "<div>Resposta</div>", "tags": ["Clinica::Teste"]}
        )
        res = optimize_v4_card(
            {"frente": "<div>Pergunta?</div>", "verso": "<div>Resposta</div>", "tags": ["Clinica::Teste"]},
            router=router,
        )
        self.assertEqual(len(router.calls), 1)
        self.assertEqual(router.calls[0]["kwargs"]["thinking_level"], "MEDIUM")
        self.assertEqual([s["stage"] for s in (res.get("etapas") or [])], ["geracao"])

    def test_user_auth_ttl_cache_and_invalidation(self):
        from unittest.mock import patch
        from backend.core import user_auth

        user_auth.clear_auth_caches()
        get_calls = {"auth": 0, "vault": 0}

        def _fake_get(url, **kwargs):
            if url.endswith("/auth/v1/user"):
                get_calls["auth"] += 1
                return SimpleNamespace(status_code=200, json=lambda: {"id": "uid-1", "email": "aluno@example.com"})
            get_calls["vault"] += 1
            return SimpleNamespace(
                status_code=200,
                json=lambda: [{"plan": "pro", "plan_expires_at": None, "gemini_keys": [], "openrouter_key": ""}],
            )

        def _fake_post(url, **kwargs):
            return SimpleNamespace(status_code=200, json=lambda: [])

        with (
            patch("backend.core.user_auth._supabase_url", return_value="https://example.supabase.co"),
            patch("backend.core.user_auth._supabase_anon_key", return_value="anon-key"),
            patch("backend.core.user_auth._supabase_service_key", return_value="svc-key"),
            patch("backend.core.user_auth.httpx.get", side_effect=_fake_get),
            patch("backend.core.user_auth.httpx.post", side_effect=_fake_post),
        ):
            u1 = user_auth.verify_bearer_token("Bearer tok-abc")
            u2 = user_auth.verify_bearer_token("Bearer tok-abc")
            self.assertIsNotNone(u1)
            self.assertEqual(u1.user_id, u2.user_id)
            self.assertEqual(get_calls["auth"], 1)

            v1 = user_auth.get_user_vault(u1)
            v2 = user_auth.get_user_vault(u1)
            self.assertEqual(v1["plan"], "pro")
            self.assertEqual(v2["plan"], "pro")
            self.assertEqual(get_calls["vault"], 1)

            user_auth.save_user_vault(u1, notion_db_id="db-123")
            self.assertEqual(get_calls["vault"], 2)

    def test_clinical_omission_guardrail_rejects_dropped_cutoffs_unless_shorten_requested(self):
        orig_card = {
            "frente": "Qual a classe pelo ATLS 10?",
            "verso": (
                "Classe III: perda 31–40% (1.500–2.000 mL), FC 120–140 bpm, "
                "FR 30–40 irpm, diurese 5–15 mL/h, déficit de base -6 a -10 mEq/L."
            ),
            "tags": ["Cirurgia::Trauma"],
        }
        truncated_out = {
            "frente": '<div class="v4-q">Qual a classe pelo ATLS 10?</div>',
            "verso": '<div class="v4-ans"><div class="v4-ans-title">Classe III</div><ul class="v4-list"><li>Perda 31–40%</li><li>FC 120–140</li></ul></div>',
            "tags": ["Cirurgia::Trauma"],
        }
        full_out = {
            "frente": '<div class="v4-q">Qual a classe pelo ATLS 10?</div>',
            "verso": (
                '<div class="v4-ans"><div class="v4-ans-title">Classe III</div></div>'
                '<table class="v4-table"><tr><th>Param</th><th>Corte</th></tr>'
                "<tr><td>Perda</td><td>31–40% (1.500–2.000 mL)</td></tr>"
                "<tr><td>FC</td><td>120–140</td></tr>"
                "<tr><td>FR</td><td>30–40</td></tr>"
                "<tr><td>Diurese</td><td>5–15 mL/h</td></tr>"
                "<tr><td>BE</td><td>-6 a -10 mEq/L</td></tr></table>"
            ),
            "tags": ["Cirurgia::Trauma"],
        }

        router = _MockRouter(full_out)
        optimize_v4_card(orig_card, router=router)
        validator = router.calls[0]["kwargs"]["validator"]
        ok_bad, msg_bad = validator(truncated_out)
        self.assertFalse(ok_bad)
        self.assertIn("Omissão clínica", msg_bad)
        ok_good, _ = validator(full_out)
        self.assertTrue(ok_good)

        # Se o aluno pediu explicitamente para encurtar, o validador libera
        router_short = _MockRouter(truncated_out)
        optimize_v4_card(orig_card, instrucao_extra="encurte bastante o card", router=router_short)
        ok_short, _ = router_short.calls[0]["kwargs"]["validator"](truncated_out)
        self.assertTrue(ok_short)


if __name__ == "__main__":
    unittest.main()
