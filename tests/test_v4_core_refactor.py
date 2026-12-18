import unittest

from backend.core.study_guardrails import (
    bold_leading_key_html,
    expand_compound_criteria_items,
    guard_clinical_front,
    strip_trilha_pill_html,
)
from backend.core.workflows import edit_v4_card_spec, optimize_v4_card, render_v4_card


class _FakeResp:
    model = "gemini-helium"
    provider = "gemini"
    key_index = 1
    ttft_s = 0.2
    total_s = 0.5
    wall_s = 0.5
    fallback_used = False
    finish_reason = "STOP"
    attempts = []
    prompt_tokens = 200
    completion_tokens = 120
    cached_tokens = 0
    reasoning_tokens = 0
    cost_usd = 0.0
    cost_source = "free_tier"
    usage_ledger = []
    text = "{}"


class _FakeRouter:
    def __init__(self, payload):
        self.payload = payload

    def generate_json(self, prompt, **kwargs):
        return self.payload, _FakeResp()


class TestV4CoreRefactor(unittest.TestCase):
    def test_gestante_35_sem_amputada_eh_restaurada_com_sync(self):
        orig = (
            '<div style="text-align:center; margin-bottom:6px;">'
            '<span>📍 Pancreatite Aguda › Pancreatite biliar na gestação</span></div>'
            '<div>Gestante com 35 semanas, pancreatite biliar leve em remissão: '
            'qual a conduta sobre a colecistectomia?</div>'
        )
        amputada = (
            '<div style="text-align:center; margin-bottom:6px;">'
            '<span>📍 Pancreatite Aguda › Pancreatite biliar na gestação</span></div>'
            '<div>Qual a conduta em relação à colecistectomia?</div>'
        )
        safe, kept, missing = guard_clinical_front(orig, amputada)
        self.assertTrue(kept)
        self.assertIn("35 semanas", safe)
        self.assertIn("gestante", missing)
        self.assertIn("35", missing)
        self.assertEqual(safe.count("📍"), 1)

    def test_gestante_35_sem_reformulada_com_dados_eh_aceita(self):
        orig = "<div>Gestante com 35 semanas, pancreatite biliar leve em remissão: qual a conduta?</div>"
        reformulada = (
            "<div>Gestante (35 sem) com pancreatite biliar leve em remissão: "
            "quando indicar colecistectomia?</div>"
        )
        safe, kept, missing = guard_clinical_front(orig, reformulada)
        self.assertFalse(kept)
        self.assertEqual(missing, [])
        self.assertEqual(safe, reformulada)

    def test_atls_choque_grau_4_preserva_ou_permite_reformulacao(self):
        orig = (
            "<div>Paciente de 55 anos, queda de 6 metros, muito letárgico: "
            "<ul><li>PA: 70 x 40 mmHg</li><li>FC: 145 bpm</li>"
            "<li>FR: 35 irpm</li><li>Déficit de base: -12 mEq/L</li></ul>"
            "Qual o grau do choque?</div>"
        )
        amputada = "<div>Qual o grau de choque hemorrágico e a conduta?</div>"
        safe, kept, missing = guard_clinical_front(orig, amputada)
        self.assertTrue(kept)
        self.assertIn("70/40", missing)
        self.assertIn("-12", missing)
        self.assertIn("145", safe)

        reformulada = (
            "<div>Homem 55a, queda 6 m, letárgico (PA 70/40, FC 145, FR 35, BE −12): "
            "classificação ATLS e necessidade transfusional?</div>"
        )
        safe2, kept2, missing2 = guard_clinical_front(orig, reformulada)
        self.assertFalse(kept2)
        self.assertEqual(missing2, [])
        self.assertEqual(safe2, reformulada)

    def test_instrucao_explicita_libera_edicao_da_frente(self):
        orig = "<div>Gestante com 35 semanas, leve em remissão: conduta?</div>"
        curta = "<div>Quando operar colecistectomia?</div>"
        safe, kept, _ = guard_clinical_front(orig, curta, "Encurte a frente")
        self.assertFalse(kept)
        self.assertEqual(safe, curta)

    def test_criterios_compostos_viram_topicos_verticais_e_preserva_prosa(self):
        items = [
            "Perda estimada: acima de 40% da volemia.",
            "**Critérios presentes:** hipotensão grave, FC > 120 e déficit de base ≤ -10.",
            "Tratamento clínico: manter suporte, dieta oral e acompanhamento até o parto.",
        ]
        got = expand_compound_criteria_items(items)
        self.assertEqual(
            got,
            [
                "Perda estimada: acima de 40% da volemia.",
                "Hipotensão grave",
                "FC > 120",
                "Déficit de base ≤ -10",
                "Tratamento clínico: manter suporte, dieta oral e acompanhamento até o parto.",
            ],
        )

    def test_bold_leading_key_html_deterministico_sem_markdown(self):
        self.assertEqual(
            bold_leading_key_html("Tratamento clínico: manter suporte"),
            "<b>Tratamento clínico:</b> manter suporte",
        )
        self.assertEqual(
            bold_leading_key_html("**Agora (35 sem):** tratamento clínico"),
            "<b>Agora (35 sem):</b> tratamento clínico",
        )
        self.assertEqual(bold_leading_key_html("12:30 administrar ATB"), "12:30 administrar ATB")
        self.assertEqual(bold_leading_key_html("<b>PA:</b> < 90 mmHg"), "<b>PA:</b> < 90 mmHg")

    def test_render_preserva_conduta_fluxograma_e_nao_descarta_modulos(self):
        spec = {
            "frente": {"tipo": "direta", "pergunta": "Qual a conduta no choque grau 4?"},
            "modulos": [
                {
                    "tipo": "resposta",
                    "titulo": "Transfusão maciça imediata",
                    "itens": [
                        "Perda: > 40% da volemia",
                        "Critérios presentes: PA < 90, FC > 120, FR > 30 e BE ≤ -10",
                    ],
                },
                {
                    "tipo": "conduta",
                    "titulo": "Sequência",
                    "passos": ["Ativar PTM 1:1:1", "Controle cirúrgico imediato"],
                },
                {"tipo": "dica", "titulo": "Dica", "texto": "Não atrasar hemoderivado por cristaloide."},
            ],
        }
        card = render_v4_card(spec, study_mode="rapida")
        self.assertIn("<b>Perda:</b>", card["verso"])
        self.assertIn("PA &lt; 90", card["verso"].replace("PA < 90", "PA &lt; 90"))
        self.assertIn("Ativar PTM 1:1:1", card["verso"])
        self.assertIn("Não atrasar hemoderivado", card["verso"])
        self.assertEqual(card["violations"], [])

    def test_optimize_e_edit_sem_typeerror_de_task_profile_e_sync_export_line(self):
        # 1) optimize_v4_card bloqueando amputação e sincronizando export_line/spec
        card_in = {
            "frente": (
                '<div style="text-align:center;"><span>📍 Pancreatite › Gestação</span></div>'
                '<div>Gestante com 35 semanas, pancreatite biliar leve em remissão: qual a conduta?</div>'
            ),
            "verso": "<div>Adiar colecistectomia para o puerpério.</div>",
            "tags": ["Cirurgia::Pancreatite"],
        }
        fake_payload = {
            "cards": [
                {
                    "trilha_contexto": "Pancreatite › Gestação",
                    "frente": {"tipo": "direta", "pergunta": "Qual a conduta na colecistectomia?"},
                    "modulos": [
                        {
                            "tipo": "resposta",
                            "titulo": "Adiar para o puerpério",
                            "itens": [
                                "Tratamento clínico: manter suporte até o parto",
                                "Risco cirúrgico: útero volumoso no 3º trimestre",
                            ],
                        }
                    ],
                }
            ]
        }
        res = optimize_v4_card(card_in, router=_FakeRouter(fake_payload))
        out = res["dados"]["card"]
        self.assertIn("35 semanas", out["frente"])
        self.assertIn("35 semanas", out["export_line"].split(" | ")[0])
        self.assertIn("35 semanas", out["spec"]["frente"]["pergunta"])
        self.assertIn("<b>Tratamento clínico:</b>", out["verso"])
        self.assertTrue(any("Trava clínica ativa" in a for a in res["avisos"]))

        # 2) Delegação edit_v4_card_spec -> optimize_v4_card (sem spec) sem TypeError
        res_edit_no_spec = edit_v4_card_spec(card_in, "Ajuste o texto", router=_FakeRouter(fake_payload))
        self.assertIn("35 semanas", res_edit_no_spec["dados"]["card"]["frente"])

        # 3) Delegação optimize_v4_card -> edit_v4_card_spec (com trecho e spec) sem TypeError
        card_with_spec = dict(out)
        fake_edit = {"cards": [{**out["spec"], "rodape": "Rodapé atualizado"}]}
        res_opt_trecho = optimize_v4_card(
            card_with_spec,
            trecho_selecionado="Adiar para o puerpério",
            instrucao_extra="Atualize rodapé",
            router=_FakeRouter(fake_edit),
        )
        self.assertIn("Rodapé atualizado", res_opt_trecho["dados"]["card"]["verso"])

    def test_strip_trilha_pill_html(self):
        body, pill = strip_trilha_pill_html(
            '<div><span>📍 Tema › Sub</span></div><div>Pergunta real</div>'
        )
        self.assertIn("📍", pill)
        self.assertEqual(body, "<div>Pergunta real</div>")


    def test_pegadinha_atomiza_complicacoes_e_front_sem_espaco_virgula(self):
        spec = {
            "frente": {
                "tipo": "badge",
                "badge": "CONDUTA",
                "pergunta": "Gestante com 35 semanas, pancreatite biliar leve em remissão: qual a conduta?",
                "destaque": "35 semanas",
            },
            "modulos": [
                {
                    "tipo": "resposta",
                    "titulo": "Adiar cirurgia para o puerpério",
                    "subtitulo": "Colecistectomia eletiva após o parto",
                },
                {
                    "tipo": "pegadinha",
                    "cabecalho": "⚠️ PEGADINHA / EXCEÇÃO",
                    "badge": "⚡ EXCEÇÃO DE PROVA",
                    "criterios": [
                        "Apenas em caso de complicação: colangite, sepse, colecistite aguda refratária ou recorrência grave"
                    ],
                },
            ],
        }
        card = render_v4_card(spec, study_mode="rapida")
        self.assertIn("35 semanas</span>,", card["frente"])
        self.assertNotIn("35 semanas</span> ,", card["frente"])
        self.assertIn("▸ Colangite", card["verso"])
        self.assertIn("▸ Sepse", card["verso"])
        self.assertIn("▸ Colecistite aguda refratária", card["verso"])
        self.assertIn("▸ Recorrência grave", card["verso"])
        self.assertEqual(card["violations"], [])

    def test_frente_sem_spoiler_colecistectomia_eh_aceita_pela_trava(self):
        orig = "<div>Gestante com 35 semanas, pancreatite biliar leve em remissão: qual a conduta sobre a colecistectomia?</div>"
        sem_spoiler = "<div>Gestante com 35 semanas, pancreatite biliar leve em remissão: qual a conduta?</div>"
        safe, kept, missing = guard_clinical_front(orig, sem_spoiler)
        self.assertFalse(kept)
        self.assertEqual(missing, [])
        self.assertEqual(safe, sem_spoiler)

if __name__ == "__main__":
    unittest.main()
