import unittest

from backend.core.srs_engine import (
    apply_sm2_answer,
    build_effective_agenda,
    dedup_pending_answers,
    seed_unmigrated_srs,
)


class TestSrsEngine(unittest.TestCase):
    def test_leco_dedup_e_esconde_no_dia_seguinte(self) -> None:
        leco = {
            "card_id": 1773873201022,
            "deck": "Cirurgia (MEDCURSO)",
            "queue": 2,
            "type": 2,
            "due": 686,
            "ivl": 70,
            "factor": 2350,
            "reps": 5,
            "lapses": 0,
        }
        respostas = [
            {"card_id": 1773873201022, "ease": 2, "data": "2026-12-18"},
            {"card_id": 1773873201022, "ease": 3, "data": "2026-12-18"},
        ]
        deduped = dedup_pending_answers(respostas)
        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0]["ease"], 3)

        out = build_effective_agenda(
            {"agenda_data": "2026-12-17", "agenda_idx": 0, "cards": [leco]},
            {"respostas_pendentes": respostas, "srs_state": {}},
            acervo=[],
            study_day="2026-12-19",
        )
        self.assertEqual(out["cards"], [])
        self.assertEqual(out["srs_deferred_count"], 1)

    def test_cinco_respostas_mesmo_dia_nao_multiplicam_ivl(self) -> None:
        card = {"card_id": 100, "queue": 2, "type": 2, "ivl": 10, "factor": 2500, "reps": 3, "lapses": 0}
        respostas = [{"card_id": 100, "ease": 3, "data": "2026-12-18"}] * 5
        seeded = seed_unmigrated_srs({}, respostas, {100: card})
        self.assertEqual(seeded["100"]["ivl"], 25)
        self.assertEqual(seeded["100"]["reps"], 4)

    def test_errei_mantem_hoje_e_bom_agenda_futuro(self) -> None:
        card = {"card_id": 200, "queue": 2, "type": 2, "ivl": 20, "factor": 2500, "reps": 4, "lapses": 0}
        s_fail = apply_sm2_answer(card, None, ease=1, review_day="2026-12-19", keep_prev=True)
        self.assertEqual(s_fail["due_date"], "2026-12-19")
        self.assertEqual(s_fail["lapses"], 1)

        ag_fail = build_effective_agenda(
            {"agenda_data": "2026-12-19", "cards": [card]},
            {"respostas_pendentes": [], "srs_state": {"200": s_fail}},
            acervo=[],
            study_day="2026-12-19",
        )
        self.assertEqual(len(ag_fail["cards"]), 1)
        self.assertEqual(ag_fail["cards"][0]["lapses"], 1)

        s_pass = apply_sm2_answer(card, s_fail, ease=3, review_day="2026-12-19", keep_prev=True)
        self.assertGreater(s_pass["due_date"], "2026-12-19")
        self.assertEqual(s_pass["prev"]["lapses"], 1)

    def test_card_aprendendo_ivl_1_sai_hoje_e_volta_amanha(self) -> None:
        card = {"card_id": 300, "queue": 1, "type": 1, "ivl": 0, "factor": 0, "reps": 1, "lapses": 0}
        st = apply_sm2_answer(card, None, ease=3, review_day="2026-12-19")
        self.assertEqual(st["due_date"], "2026-12-20")

        hoje = build_effective_agenda(
            {"agenda_data": "2026-12-19", "cards": [card]},
            {"respostas_pendentes": [], "srs_state": {"300": st}},
            acervo=[card],
            study_day="2026-12-19",
        )
        self.assertEqual(hoje["cards"], [])

        amanha = build_effective_agenda(
            {"agenda_data": "2026-12-19", "cards": []},
            {"respostas_pendentes": [], "srs_state": {"300": st}},
            acervo=[card],
            study_day="2026-12-20",
        )
        self.assertEqual(len(amanha["cards"]), 1)
        self.assertEqual(amanha["cards"][0]["ivl"], 1)

    def test_rollover_acervo_ignora_antigos_e_sem_card_id(self) -> None:
        agenda_card = {"card_id": 1, "queue": 2, "due": 686, "ivl": 5, "reps": 2}
        acervo = [
            {"frente": "legado sem id", "queue": 2, "due": 687},
            {"card_id": 2, "queue": 2, "due": 680, "ivl": 5, "reps": 2},
            {"card_id": 3, "queue": 2, "due": 688, "ivl": 10, "reps": 3},
            {"card_id": 4, "queue": 2, "due": 689, "ivl": 10, "reps": 3},
            {"card_id": 5, "queue": 2, "due": 687, "suspended": True},
        ]
        out = build_effective_agenda(
            {"agenda_data": "2026-12-17", "cards": [agenda_card]},
            {"respostas_pendentes": [], "srs_state": {}},
            acervo=acervo,
            study_day="2026-12-19",
        )
        ids = [c["card_id"] for c in out["cards"]]
        self.assertEqual(ids, [1, 3])
        self.assertEqual(out["srs_added_count"], 1)

    def test_desktop_com_reps_maior_prevalece(self) -> None:
        card_desktop = {"card_id": 400, "queue": 2, "type": 2, "ivl": 90, "factor": 2500, "reps": 10, "lapses": 0}
        stale_site = {"ivl": 30, "factor": 2500, "reps": 8, "lapses": 0, "queue": 2, "type": 2, "due_date": "2027-02-01"}
        out = build_effective_agenda(
            {"agenda_data": "2026-12-19", "cards": [card_desktop]},
            {"respostas_pendentes": [], "srs_state": {"400": stale_site}},
            acervo=[],
            study_day="2026-12-19",
        )
        self.assertEqual(len(out["cards"]), 1)
        self.assertEqual(out["cards"][0]["ivl"], 90)


    def test_today_done_by_deck_conta_novos_respondidos(self) -> None:
        from backend.core.srs_engine import apply_sm2_answer, build_effective_agenda
        day = "2026-12-19"
        card = {"card_id": 999001, "deck": "Cirurgia (MEDCURSO)", "type": 0, "queue": 0, "ivl": 0, "reps": 0}
        st = apply_sm2_answer(card, None, ease=3, review_day=day)
        agenda = {"agenda_data": day, "agenda_idx": 0, "cards": [card]}
        queue = {
            "srs_state": {"999001": st},
            "respostas_pendentes": [{"card_id": 999001, "ease": 3, "data": day}],
        }
        res = build_effective_agenda(agenda, queue, study_day=day)
        self.assertEqual(res["today_done_by_deck"]["Cirurgia (MEDCURSO)"]["new"], 1)
        self.assertEqual(res["today_done_by_deck"]["Cirurgia (MEDCURSO)"]["total"], 1)


if __name__ == "__main__":
    unittest.main()
