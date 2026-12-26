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
        from backend.core.srs_engine import apply_sm2_answer, build_effective_agenda, build_next_reviews_labels
        day = "2026-12-19"
        card = {"card_id": 999001, "deck": "Cirurgia (MEDCURSO)", "type": 0, "queue": 0, "ivl": 0, "reps": 0}
        self.assertEqual(build_next_reviews_labels(card), ["1min", "6min", "10min", "4 dias"])
        # 1º Bom avanca para etapa 10m (ainda hoje)
        st1 = apply_sm2_answer(card, None, ease=3, review_day=day)
        self.assertEqual(st1["due_date"], day)
        self.assertEqual(st1["queue"], 1)
        self.assertEqual(st1["step"], 1)
        self.assertEqual(build_next_reviews_labels(st1), ["1min", "10min", "1 dia", "4 dias"])
        # 2º Bom gradua para amanha
        st2 = apply_sm2_answer(card, st1, ease=3, review_day=day)
        self.assertEqual(st2["due_date"], "2026-12-20")
        agenda = {"agenda_data": day, "agenda_idx": 0, "cards": [card]}
        queue = {
            "srs_state": {"999001": st2},
            "respostas_pendentes": [{"card_id": 999001, "ease": 3, "data": day}],
        }
        res = build_effective_agenda(agenda, queue, study_day=day)
        self.assertEqual(res["today_done_by_deck"]["Cirurgia (MEDCURSO)"]["new"], 1)
        self.assertEqual(res["today_done_by_deck"]["Cirurgia (MEDCURSO)"]["total"], 1)

    def test_reaprendizagem_dificil_fica_hoje_15min_e_overdue_soma_na_revisao(self) -> None:
        from backend.core.srs_engine import build_next_reviews_labels, compute_sm2_intervals
        day = "2026-12-19"
        rev = {"card_id": 500, "queue": 2, "type": 2, "ivl": 10, "factor": 2500, "reps": 3, "lapses": 0}
        # Reaprendizagem apos Errei (Anki nativo: type=3, queue=1)
        s_fail = apply_sm2_answer(rev, None, ease=1, review_day=day)
        self.assertEqual(s_fail["type"], 3)
        self.assertEqual(s_fail["queue"], 1)
        self.assertEqual(build_next_reviews_labels(s_fail), ["10min", "15min", "1 dia", "2 dias"])
        s_hard = apply_sm2_answer(rev, s_fail, ease=2, review_day=day)
        self.assertEqual(s_hard["due_date"], day)
        self.assertEqual(s_hard["type"], 3)
        self.assertEqual(s_hard["queue"], 1)
        # Revisao atrasada 10 dias: Bom = (10 + 5) * 2.5 = 38; Facil = (10 + 10) * 2.5 * 1.3 = 65
        ivls = compute_sm2_intervals({**rev, "overdue_days": 10})
        self.assertEqual(ivls, {1: 0, 2: 12, 3: 38, 4: 65})

    def test_anki_reaprendizagem_type3_queue1_e_aprendizagem_left2_fiel_ao_anki(self) -> None:
        from backend.core.srs_engine import build_next_reviews_labels, compute_sm2_intervals

        # Reaprendizagem real vinda do AnkiConnect: type=3, queue=1, ivl=1, left=1
        relearn_1 = {"card_id": 1771340402672, "type": 3, "queue": 1, "ivl": 1, "factor": 1950, "reps": 18, "lapses": 2, "left": 1}
        self.assertEqual(build_next_reviews_labels(relearn_1), ["10min", "15min", "1 dia", "2 dias"])
        self.assertEqual(compute_sm2_intervals(relearn_1), {1: 0, 2: 0, 3: 1, 4: 2})

        # Reaprendizagem com ivl=6: Facil = grad_days + 1 = 7 dias (regra SM-2 v3)
        relearn_6 = {"card_id": 700, "type": 3, "queue": 1, "ivl": 6, "factor": 2500, "lapses": 1, "left": 1}
        self.assertEqual(compute_sm2_intervals(relearn_6), {1: 0, 2: 0, 3: 6, 4: 7})

        # Aprendizagem real vinda do AnkiConnect: type=1, queue=1, left=2, reps=1 -> ainda na etapa 0 (1m)!
        learn_left2 = {"card_id": 1781443846333, "type": 1, "queue": 1, "ivl": 0, "factor": 0, "reps": 1, "lapses": 0, "left": 2}
        self.assertEqual(build_next_reviews_labels(learn_left2), ["1min", "6min", "10min", "4 dias"])
        st_bom = apply_sm2_answer(learn_left2, None, ease=3, review_day="2026-12-26")
        self.assertEqual(st_bom["due_date"], "2026-12-26")
        self.assertEqual(st_bom["step"], 1)
        self.assertEqual(st_bom["left"], 1)

    def test_overdue_helper_deck_config_easy_days_domingo_e_step_key_dedup(self) -> None:
        from backend.core.srs_engine import (
            compute_answer_step_key,
            compute_overdue_days,
            compute_sm2_intervals,
        )

        # Card atrasado 80 dias com ivl=1, factor=2500 -> Bom = (1+40)*2.5 = 102d, Facil = (1+80)*2.5*1.3 = 263d
        agenda = {
            "agenda_data": "2026-12-17",
            "anchor_due": 686,
            "cards": [
                {"card_id": 801, "queue": 2, "type": 2, "due": 606, "ivl": 1, "factor": 2500, "reps": 2, "lapses": 0}
            ],
        }
        ov = compute_overdue_days(agenda["cards"][0], None, agenda, "2026-12-17")
        self.assertEqual(ov, 80)
        st = apply_sm2_answer(agenda["cards"][0], None, ease=3, review_day="2026-12-17", overdue_days=ov)
        self.assertEqual(st["ivl"], 102)

        # deck_config com chaves do apkg/AnkiConnect + Easy Days (Domingo = 0.0)
        # 2026-12-23 (quarta) + 4 dias = 2026-12-27 (DOMINGO) -> deve deslocar para segunda (5 dias) ou sabado (3 dias)
        new_sun = {
            "type": 0,
            "queue": 0,
            "deck_config": {
                "delays": [1, 10],
                "graduating_ivl": 1,
                "easy_ivl": 4,
                "easy_days": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0],
            },
        }
        ivls_sun = compute_sm2_intervals(new_sun, review_day="2026-12-23")
        from datetime import date, timedelta
        easy_target = date.fromisoformat("2026-12-23") + timedelta(days=ivls_sun[4])
        self.assertNotEqual(easy_target.weekday(), 6)  # 6 = Domingo

        # step_key preserva os 2 cliques de Bom num card novo (1m -> 10m -> 1d)
        card_new = {"card_id": 900, "type": 0, "queue": 0}
        k1 = compute_answer_step_key(card_new, None)
        st1 = apply_sm2_answer(card_new, None, ease=3, review_day="2026-12-26")
        k2 = compute_answer_step_key(card_new, st1)
        self.assertNotEqual(k1, k2)
        deduped = dedup_pending_answers([
            {"card_id": 900, "ease": 3, "data": "2026-12-26", "step_key": k1},
            {"card_id": 900, "ease": 3, "data": "2026-12-26", "step_key": k2},
        ])
        self.assertEqual(len(deduped), 2)

    def test_build_effective_agenda_preserva_next_reviews_nativos_no_mesmo_dia_e_sincronizado_vence_empate(self) -> None:
        native_nr = ["<10min", "1,4 mês", "6,8 meses", "1,1 a"]
        card = {
            "card_id": 950,
            "type": 2,
            "queue": 2,
            "due": 686,
            "ivl": 35,
            "factor": 2650,
            "reps": 4,
            "lapses": 0,
            "next_reviews": native_nr,
        }
        out = build_effective_agenda(
            {"agenda_data": "2026-12-26", "cards": [card]},
            {"respostas_pendentes": [], "srs_state": {}},
            acervo=[],
            study_day="2026-12-26",
        )
        self.assertEqual(out["cards"][0]["next_reviews"], native_nr)

        # Mesmo com reps empatado, se não está mais em respostas_pendentes e agenda_data >= last_date, Desktop vence
        stale = {"ivl": 99, "factor": 2500, "reps": 4, "lapses": 0, "queue": 2, "type": 2, "due_date": "2027-04-01", "last_date": "2026-12-25"}
        out2 = build_effective_agenda(
            {"agenda_data": "2026-12-26", "cards": [card]},
            {"respostas_pendentes": [], "srs_state": {"950": stale}},
            acervo=[],
            study_day="2026-12-26",
        )
        self.assertEqual(len(out2["cards"]), 1)
        self.assertEqual(out2["cards"][0]["ivl"], 35)


if __name__ == "__main__":
    unittest.main()
