import unittest

from backend.core.anki_v4_compiler import compile_v4_card


class TestV4FrontPreservation(unittest.TestCase):
    def test_caso_clinico_preserva_vinheta_e_pergunta(self) -> None:
        spec = {
            "frente": {
                "tipo": "caso_clinico",
                "caso": (
                    "Paciente internado com Pancreatite Aguda de origem biliar apresenta súbita piora clínica no "
                    "segundo dia, com Bilirrubina Direta subindo, dor biliar intensa e febre alta com calafrios."
                ),
                "pergunta": "Qual é a conduta de urgência mandatória?",
            },
            "modulos": [
                {"tipo": "resposta", "titulo": "CPRE imediata (descompressão biliar)", "subtitulo": "Associar ATB IV"}
            ],
            "rodape": "Gastroenterologia / Pancreatite Aguda",
            "tags": ["Gastroenterologia::Pancreatite"],
        }
        card = compile_v4_card(spec)
        self.assertIn("Bilirrubina Direta", card["frente"])
        self.assertIn("febre alta com calafrios", card["frente"])
        self.assertIn("Qual é a conduta de urgência mandatória?", card["frente"])

    def test_badge_com_contexto_nao_descarta_contexto(self) -> None:
        spec = {
            "frente": {
                "tipo": "badge",
                "badge": "CONDUTA",
                "contexto": "Pancreatite aguda grave com coleção necrótica estéril no 7º dia.",
                "pergunta": "Qual a conduta no 7º dia?",
                "destaque": "7º dia",
            },
            "modulos": [{"tipo": "resposta", "titulo": "Conduta conservadora"}],
            "rodape": "Gastro",
            "tags": ["Gastro::Pancreatite"],
        }
        card = compile_v4_card(spec)
        self.assertIn("CONDUTA", card["frente"])
        self.assertIn("coleção necrótica estéril", card["frente"])
        self.assertIn("Qual a conduta no", card["frente"])

    def test_tipo_desconhecido_com_caso_nao_descarta_caso(self) -> None:
        spec = {
            "frente": {
                "tipo": "direta",
                "caso": "Homem, 68 anos, síncope ao esforço e sopro sistólico rude em foco aórtico.",
                "pergunta": "Qual a conduta pré-operatória?",
            },
            "modulos": [{"tipo": "resposta", "titulo": "Adiar cirurgia e solicitar Ecocardiograma"}],
            "rodape": "Cardiologia",
            "tags": ["Cardio::Valvopatias"],
        }
        card = compile_v4_card(spec)
        self.assertIn("síncope ao esforço", card["frente"])
        self.assertIn("Qual a conduta pré-operatória?", card["frente"])

    def test_caso_clinico_com_dados_empilhados_renderiza_topicos(self) -> None:
        spec = {
            "frente": {
                "tipo": "caso_clinico",
                "caso": "Paciente no 2º dia de pancreatite biliar evolui com piora súbita.",
                "dados": [
                    "Tax: 39,1 °C com calafrios",
                    "PA: 85x50 mmHg",
                    "Bilirrubina direta: 6,4 mg/dL",
                ],
                "pergunta": "Qual o diagnóstico, o grau (Tokyo) e a conduta?",
            },
            "modulos": [{"tipo": "resposta", "titulo": "Colangite aguda Grau III — CPRE urgente"}],
            "rodape": "Gastroenterologia",
            "tags": ["Gastro::Colangite"],
        }
        card = compile_v4_card(spec)
        self.assertIn("<b>Tax:</b> 39,1 °C com calafrios", card["frente"])
        self.assertIn("<b>PA:</b> 85x50 mmHg", card["frente"])
        self.assertIn("<br>", card["frente"])
        self.assertIn("grau (Tokyo)", card["frente"])


if __name__ == "__main__":
    unittest.main()
