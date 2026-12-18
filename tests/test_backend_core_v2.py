from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from backend.core.ai_router import AIRouter
from backend.core.anki_v4_compiler import compile_v4_card, export_v4_plaintext_strict
from backend.core.notion_client import NotionAPIError, NotionClient, UnsupportedNotionBlocksError
from backend.core.notion_tools import build_notion_blocks, detect_unsupported_blocks
from backend.core.storage import LocalJsonStore, StudyRepository, new_card_fingerprint
from backend.core.text_tools import extract_document_text
from backend.core.workflows import (
    build_notion_live_step,
    generate_v4_from_question_image,
    optimize_notion_content,
    optimize_v4_card,
    polish_and_audit_notion_doc,
)


class _FakeResp:
    def __init__(self, text: str) -> None:
        self.text = text
        self.candidates = [type("C", (), {"finish_reason": "STOP"})()]


class _FakeClient:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.models = self

    def generate_content(self, *, model: str, contents, config):
        return _FakeResp(self._handler(model, contents, config))


class TestFailClosedStorage(unittest.TestCase):
    def test_granular_ack_keeps_unconfirmed_and_repeats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = StudyRepository(LocalJsonStore(Path(tmp)))
            new_a = {"frente": "FA", "verso": "VA"}
            new_b = {"frente": "FB", "verso": "VB"}
            repo.save_anki_queue(
                {
                    "respostas_pendentes": [
                        {"card_id": 10, "ease": 1},
                        {"card_id": 10, "ease": 3},
                        {"card_id": 20, "ease": 3},
                    ],
                    "edicoes_pendentes": [
                        {"note_id": 100, "frente": "F", "verso": "V"},
                        {"note_id": 200, "frente": "F2", "verso": "V2"},
                    ],
                    "novos_pendentes": [new_a, new_b],
                }
            )
            res = repo.ack_anki_queue(
                applied_answers=[{"card_id": 10, "ease": 1}],
                applied_note_ids=[100],
                applied_new_fingerprints=[new_card_fingerprint(new_a)],
            )
            self.assertEqual(res["removed"], {"respostas": 1, "edicoes": 1, "novos": 1})
            self.assertEqual(res["remaining"], {"respostas": 2, "edicoes": 1, "novos": 1})
            self.assertEqual(res["queue"]["respostas_pendentes"][0], {"card_id": 10, "ease": 3})
            self.assertEqual(res["queue"]["novos_pendentes"], [new_b])

    def test_snapshot_roundtrip_and_traversal_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = StudyRepository(LocalJsonStore(Path(tmp)))
            path = repo.save_notion_snapshot("1234abcd-5678", "Aula", [{"id": "b1"}])
            self.assertTrue(path.startswith("v2/notion_snapshots/"))
            loaded = repo.load_notion_snapshot("1234abcd-5678")
            self.assertEqual(loaded["blocks"], [{"id": "b1"}])
            with self.assertRaises(ValueError):
                repo.save_notion_snapshot("../evil", "x", [])


class TestFailClosedAnkiV4(unittest.TestCase):
    def test_blocks_empty_front_and_reports_dropped_module(self) -> None:
        bad = compile_v4_card({"frente": {"tipo": "direta", "pergunta": ""}, "modulos": [{"tipo": "resposta", "titulo": "X"}]})
        self.assertIn("EMPTY_FRONT", bad["violations"])
        self.assertNotIn("Pergunta", bad["frente"])

        trimmed = compile_v4_card(
            {
                "frente": {"tipo": "direta", "pergunta": "A | B; teste?"},
                "modulos": [
                    {"tipo": "resposta", "titulo": "R"},
                    {"tipo": "chips", "itens": ["1", "2"]},
                    {"tipo": "conduta", "passos": ["P1"]},
                    {"tipo": "mnemonico", "texto": "Sobra"},
                ],
            }
        )
        self.assertEqual(trimmed["violations"], [])
        joined = " ".join(trimmed["avisos"])
        self.assertIn("excedente", joined)
        self.assertIn("'|'", joined)
        self.assertIn("';'", joined)

        exp = export_v4_plaintext_strict([bad, trimmed, {"frente": "X | Y", "verso": "Z"}])
        self.assertEqual(exp["exported"], 1)
        self.assertEqual([b["index"] for b in exp["blocked"]], [1, 3])
        self.assertTrue(exp["avisos"])

    def test_v4_modular_blocks_mobile_title_and_scrollable_table(self) -> None:
        card = compile_v4_card(
            {
                "frente": {
                    "tipo": "badge",
                    "badge": "DIAGNÓSTICO",
                    "pergunta": "Quando trocar a DUM pela USG no 1º trimestre?",
                    "destaque": "1º trimestre",
                },
                "modulos": [
                    {
                        "tipo": "resposta",
                        "titulo": "Trocar se diferença > 5–7 dias",
                        "itens": ["CCN entre 10 e 84 mm", "Preferir USG se DUM incerta"],
                    },
                    {
                        "tipo": "tabela",
                        "colunas": ["Trimestre", "Parâmetro", "Trocar se"],
                        "linhas": [["1º tri", "CCN", "> 5–7 d"], ["2º tri", "DBP/CC", "> 10–14 d"]],
                        "destaques": [0],
                    },
                    {
                        "tipo": "dica",
                        "texto": "No 1º trimestre a margem é menor porque o CCN varia pouco.",
                    },
                ],
                "rodape": "Obstetrícia / Idade Gestacional",
                "tags": ["Obstetricia::PreNatal"],
            }
        )
        self.assertEqual(card["violations"], [])
        self.assertIn("DIAGNÓSTICO", card["frente"])
        self.assertIn("font-size:22px; line-height:1.25; font-weight:800;", card["verso"])
        self.assertIn("rgba(30,136,229,0.14)", card["verso"])
        self.assertIn("overflow-x:auto;", card["verso"])
        self.assertIn("💎 DICA DE OURO", card["verso"])
        self.assertIn("Obstetrícia / Idade Gestacional", card["verso"])


class TestFailClosedNotion(unittest.TestCase):
    def test_blocks_unsupported_types_and_snapshots_before_delete(self) -> None:
        raw = [
            {"id": "b1", "type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "Ok"}]}},
            {"id": "b2", "type": "child_database"},
            {"id": "b3", "type": "toggle", "_children": [{"id": "b4", "type": "pdf"}]},
        ]
        unsup = detect_unsupported_blocks(raw)
        self.assertEqual({u["type"] for u in unsup}, {"child_database", "pdf"})

        client = NotionClient(token="ntn_fake", min_interval_s=0.0)
        events: list[str] = []
        client.get_block_children = lambda pid, recursive=False, max_depth=0: raw  # type: ignore[method-assign]
        client.request = lambda m, p, b=None: events.append(f"{m}:{p}") or {}  # type: ignore[method-assign]

        with self.assertRaises(UnsupportedNotionBlocksError):
            client.replace_page_preserving_images("1234567890abcdef1234567890abcdef", build_notion_blocks([{"tipo": "paragraph", "texto": "Novo"}]), [])
        self.assertEqual(events, [])

        safe_raw = [{"id": "b1", "type": "paragraph", "paragraph": {"rich_text": []}}]
        client.get_block_children = lambda pid, recursive=False, max_depth=0: safe_raw  # type: ignore[method-assign]
        client.append_blocks = lambda pid, blks: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]
        with self.assertRaises(NotionAPIError) as ctx:
            client.replace_page_preserving_images(
                "1234567890abcdef1234567890abcdef",
                build_notion_blocks([{"tipo": "paragraph", "texto": "Novo"}]),
                [],
                snapshot_callback=lambda blks: events.append("SNAPSHOT") or "v2/notion_snapshots/abc.json",
            )
        self.assertEqual(events[0], "SNAPSHOT")
        self.assertIn("v2/notion_snapshots/abc.json", str(ctx.exception))


class TestFailClosedWorkflows(unittest.TestCase):
    def test_image_only_card_pauses_without_calling_ai(self) -> None:
        called = []
        r = AIRouter(
            client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: called.append(m) or json.dumps({"cards": [{"frente": "Analise ECG", "modulos": [{"tipo": "resposta", "titulo": "FA"}]}]})),
            clock=lambda: 1000.0,
        )
        card = {"frente": '<img src="ecg.png">', "verso": "FA", "tags": ["Cardio"]}
        paused = optimize_v4_card(card, keys=["k1_xxxx"], router=r)
        self.assertTrue(paused["aguardando_respostas"])
        self.assertEqual(paused["perguntas_pendentes"][0]["id"], "foco_imagem")
        self.assertEqual(called, [])

        resumed = optimize_v4_card(card, forcar_continuar=True, keys=["k1_xxxx"], router=r)
        self.assertFalse(resumed["aguardando_respostas"])
        self.assertIn("ecg.png", resumed["dados"]["card"]["frente"])
        self.assertTrue(resumed["avisos"])

    def test_optimize_v4_forwards_instrucao_extra(self) -> None:
        seen_prompts: list[str] = []
        seen_sys: list[str] = []

        def handler(m, contents, cfg):
            seen_prompts.append(str(contents))
            sys_txt = cfg.get("system_instruction", "") if isinstance(cfg, dict) else getattr(cfg, "system_instruction", "")
            seen_sys.append(str(sys_txt))
            return json.dumps(
                {
                    "cards": [
                        {
                            "frente": {"tipo": "badge", "badge": "DIAGNÓSTICO", "pergunta": "DUM vs USG no 1º tri?", "destaque": "1º tri"},
                            "modulos": [
                                {"tipo": "resposta", "titulo": "Trocar se > 5–7 d", "itens": ["Usar CCN", "DUM incerta usa USG"]},
                                {"tipo": "tabela", "colunas": ["Tri", "Corte"], "linhas": [["1º", "> 5–7 d"], ["2º", "> 10–14 d"], ["3º", "> 21 d"]]},
                                {"tipo": "pegadinha", "resumo": "CCN entre 10 e 84 mm é o padrão ouro."},
                            ],
                            "rodape": "Obstetrícia / IG",
                        }
                    ]
                }
            )

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        out = optimize_v4_card(
            {"frente": "DUM vs USG?", "verso": "Trocar se > 7d", "tags": ["GO"]},
            instrucao_extra="incluir tabela dos 3 trimestres",
            keys=["k1_xxxx"],
            router=r,
        )
        self.assertFalse(out["aguardando_respostas"])
        self.assertIn("incluir tabela dos 3 trimestres", seen_prompts[0])
        self.assertIn("PRIORIDADE MÁXIMA", seen_prompts[0])
        self.assertIn("NUNCA gere card raso de apenas 1 caixinha", seen_sys[0])
        self.assertIn("overflow-x:auto;", out["dados"]["card"]["verso"])

    def test_question_divergent_key_and_ilegivel_pause(self) -> None:
        replies = [
            json.dumps({"ilegivel": True, "motivo_ilegivel": "Print borrado", "cards": []}),
            json.dumps({
                "ilegivel": False,
                "divergencia_gabarito": True,
                "gabarito_sugerido_ia": "D",
                "motivo_divergencia": "Supra em D2/D3/aVF",
                "gabarito_identificado": "A",
                "raciocinio_curto": "Resumo",
                "cards": [{"frente": "IAM inferior?", "modulos": [{"tipo": "resposta", "titulo": "CD"}]}],
            }),
        ]
        r = AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: replies.pop(0)), clock=lambda: 1000.0)
        p1 = generate_v4_from_question_image(b"img", keys=["k1_xxxx"], router=r)
        self.assertTrue(p1["aguardando_respostas"])
        self.assertEqual(p1["perguntas_pendentes"][0]["id"], "transcricao_questao")

        p2 = generate_v4_from_question_image(b"img", gabarito_informado="A", keys=["k1_xxxx"], router=r)
        self.assertTrue(p2["aguardando_respostas"])
        self.assertEqual(p2["perguntas_pendentes"][0]["id"], "decisao_gabarito")

    def test_live_touched_indices_protected_toc_and_failover_aviso(self) -> None:
        from unittest.mock import patch
        import backend.core.ai_router as ar

        def handler(model, contents, config):
            if model == ar.MODEL_CASCADE[0]:
                raise RuntimeError("503 UNAVAILABLE")
            return json.dumps({"acao": "replace_index", "indice": 0, "blocos_novos": [{"tipo": "h2", "texto": "Novo"}]})

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        with patch.object(ar, "get_openrouter_config", return_value={"api_key": "", "model": "", "fallback_model": ""}):
            out = build_notion_live_step(
                {"titulo": "Ciclo", "blocos": [{"tipo": "toc"}, {"tipo": "h2", "texto": "Intro"}]},
                tema_aula="Ciclo",
                novo_topico="Fase lútea",
                keys=["k1_xxxx"],
                router=r,
            )
        self.assertEqual(out["dados"]["touched_indices"], [2])
        self.assertEqual(out["dados"]["acao_aplicada"], "append_protected")

        r2 = AIRouter(
            client_factory=lambda k, t: _FakeClient(
                lambda m, c, cfg: json.dumps({
                    "acao": "replace_range",
                    "indice": 1,
                    "indice_fim": 2,
                    "blocos_novos": [{"tipo": "columns", "colunas": [{"titulo": "A", "itens": ["1"]}, {"titulo": "B", "itens": ["2"]}]}],
                })
            ),
            clock=lambda: 1000.0,
        )
        merged_cols = build_notion_live_step(
            {"titulo": "Ciclo", "blocos": [{"tipo": "toc"}, {"tipo": "h2", "texto": "A"}, {"tipo": "paragraph", "texto": "1"}]},
            tema_aula="Ciclo",
            novo_topico="Comparar com B: 2",
            keys=["k1_xxxx"],
            router=r2,
        )
        self.assertEqual(merged_cols["dados"]["acao_aplicada"], "replace_range")
        self.assertEqual(merged_cols["dados"]["touched_indices"], [1])
        self.assertEqual(len(merged_cols["dados"]["doc"]["blocos"]), 2)
        self.assertEqual(out["telemetria"]["failovers"], 1)
        self.assertEqual(len(out["avisos"]), 1)
        self.assertFalse(any("Failover" in a for a in out["avisos"]))

        opt = optimize_notion_content(
            "Texto",
            unsupported_blocks=[{"id": "x", "type": "child_database"}],
            keys=["k1_xxxx"],
            router=AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: json.dumps({"titulo": "T", "blocos": [{"tipo": "toc"}, {"tipo": "paragraph", "texto": "Ok"}]})), clock=lambda: 1000.0),
        )
        self.assertFalse(opt["dados"]["can_replace_original"])
        self.assertIn("child_database", " ".join(opt["avisos"]))

    def test_polish_preserves_live_anchor_strips_latex_and_warns_shrink(self) -> None:
        orig_doc = {
            "titulo": "SCA",
            "blocos": [
                {"tipo": "h2", "texto": "Troponina e conduta"},
                {"tipo": "paragraph", "texto": "Texto clinico detalhado " * 20},
                {"tipo": "image_anchor", "ref": "IMG_NEW_1", "caption": "ECG"},
            ],
        }
        reply = json.dumps({
            "titulo_final": "SCA",
            "sintese_rapida": ["**Troponina**: **seriada 0/1-2h** na suspeita de SCA."],
            "correcoes_tecnicas": [],
        })
        r = AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: reply), clock=lambda: 1000.0)
        out = polish_and_audit_notion_doc(orig_doc, keys=["k1_xxxx"], router=r)
        blocos = out["dados"]["doc"]["blocos"]
        self.assertEqual(blocos[0]["tipo"], "toc")
        self.assertEqual(blocos[1]["titulo"], "Síntese Rápida")
        self.assertTrue(any(b.get("tipo") == "image_anchor" and b.get("ref") == "IMG_NEW_1" for b in blocos))
        self.assertTrue(any("Texto clinico detalhado" in str(b.get("texto", "")) for b in blocos))

    def test_no_streamlit_top_level_in_backend_core(self) -> None:
        for p in sorted(Path("backend/core").glob("*.py")):
            for line in p.read_text(encoding="utf-8").splitlines():
                self.assertFalse(line.startswith(("import streamlit", "from streamlit")), str(p))

    def test_parse_apkg_extracts_card_history_and_dconf(self) -> None:
        import io
        import sqlite3
        import zipfile
        from backend.core.anki_client import parse_apkg_bytes

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "collection.anki21"
            conn = sqlite3.connect(str(db_path))
            conn.execute("CREATE TABLE col (id integer primary key, decks text, dconf text)")
            conn.execute("CREATE TABLE notes (id integer primary key, flds text, tags text)")
            conn.execute(
                "CREATE TABLE cards (id integer primary key, nid integer, did integer, ord integer, "
                "type integer, queue integer, due integer, ivl integer, factor integer, reps integer, lapses integer, left integer)"
            )
            decks = {
                "10": {"id": 10, "name": "GO (MEDCURSO)", "conf": 2},
            }
            dconf = {
                "2": {
                    "id": 2,
                    "name": "Residência",
                    "new": {"delays": [1, 10, 30], "ints": [2, 5]},
                    "rev": {"hardFactor": 1.2, "ease4": 1.35, "ivlFct": 1.0},
                    "lapse": {"delays": [15], "mult": 0.2, "minInt": 2},
                }
            }
            conn.execute("INSERT INTO col (id, decks, dconf) VALUES (1, ?, ?)", (json.dumps(decks), json.dumps(dconf)))
            conn.execute("INSERT INTO notes (id, flds, tags) VALUES (1001, ?, ?)", ("DUM vs USG?\x1fCCN > 5-7 d", "GO::PreNatal"))
            conn.execute("INSERT INTO notes (id, flds, tags) VALUES (1002, ?, ?)", ("Pré-eclâmpsia?\x1fPA >= 140x90", "GO::DHEG"))
            conn.execute(
                "INSERT INTO cards (id, nid, did, ord, type, queue, due, ivl, factor, reps, lapses, left) "
                "VALUES (5001, 1001, 10, 0, 2, 2, 42, 30, 2500, 12, 1, 0)"
            )
            conn.execute(
                "INSERT INTO cards (id, nid, did, ord, type, queue, due, ivl, factor, reps, lapses, left) "
                "VALUES (5002, 1002, 10, 0, 1, 1, 99, 0, 2500, 1, 0, 2002)"
            )
            conn.commit()
            conn.close()

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.write(db_path, arcname="collection.anki21")

            cards = parse_apkg_bytes(buf.getvalue())
            self.assertEqual(len(cards), 2)
            rev = next(c for c in cards if c["note_id"] == 1001)
            self.assertEqual(rev["card_id"], 5001)
            self.assertEqual(rev["deck"], "GO (MEDCURSO)")
            self.assertEqual(rev["type"], 2)
            self.assertEqual(rev["queue"], 2)
            self.assertEqual(rev["due"], 42)
            self.assertEqual(rev["ivl"], 30)
            self.assertEqual(rev["factor"], 2500)
            self.assertEqual(rev["reps"], 12)
            self.assertEqual(rev["lapses"], 1)
            self.assertEqual(rev["left"], 0)
            self.assertEqual(rev["deck_config"]["delays"], [1.0, 10.0, 30.0])
            self.assertEqual(rev["deck_config"]["lapse_delays"], [15.0])
            self.assertEqual(rev["deck_config"]["graduating_ivl"], 2)
            self.assertEqual(rev["deck_config"]["easy_ivl"], 5)
            self.assertEqual(rev["deck_config"]["easy_bonus"], 1.35)
            self.assertEqual(rev["deck_config"]["lapse_mult"], 0.2)
            self.assertEqual(rev["deck_config"]["lapse_min_int"], 2)

            learn = next(c for c in cards if c["note_id"] == 1002)
            self.assertEqual(learn["type"], 1)
            self.assertEqual(learn["left"], 2002)

    def test_surgical_trecho_selecionado_optimize_and_sequential_edit(self) -> None:
        from backend.core.workflows import edit_v4_card_spec

        seen_prompts: list[str] = []

        def handler(m, contents, cfg):
            seen_prompts.append(str(contents))
            return json.dumps(
                {
                    "cards": [
                        {
                            "frente": {"tipo": "badge", "badge": "DIAGNÓSTICO", "pergunta": "Corte de proteinúria?", "destaque": "proteinúria"},
                            "modulos": [
                                {"tipo": "resposta", "titulo": "≥ 300 mg/24h", "itens": ["Relação P/C ≥ 0,3", "Fita ≥ 2+ se indisponível"]},
                                {"tipo": "pegadinha", "resumo": "Não exige proteinúria se houver disfunção orgânica."},
                            ],
                            "rodape": "Obstetrícia / DHEG",
                            "tags": ["GO::DHEG"],
                        }
                    ]
                }
            )

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)

        # 1) Antes da melhoria V4: card cru com trecho_selecionado
        out1 = optimize_v4_card(
            {"note_id": 77, "frente": "Corte de proteinúria na pré-eclâmpsia?", "verso": "≥ 300 mg/24h ou fita ≥ 1+", "tags": ["GO::DHEG"]},
            trecho_selecionado="fita ≥ 1+",
            instrucao_extra="corrigir valor de corte para ≥ 2+",
            keys=["k1_xxxx"],
            router=r,
        )
        self.assertIn("MODIFICAÇÃO CIRÚRGICA POR TRECHO SELECIONADO", seen_prompts[0])
        self.assertIn("fita ≥ 1+", seen_prompts[0])
        self.assertIn("corrigir valor de corte para ≥ 2+", seen_prompts[0])
        self.assertIn("PRESERVE INTACTO", seen_prompts[0])
        self.assertEqual(out1["dados"]["card"]["note_id"], 77)

        # 2) Depois da melhoria V4 (card já tem spec): múltiplos refinos cirúrgicos sequenciais
        out2 = edit_v4_card_spec(
            out1["dados"]["card"],
            instruction="aprofundar critério de disfunção hepática (TGO ≥ 2x)",
            trecho_selecionado="Não exige proteinúria se houver disfunção orgânica.",
            keys=["k1_xxxx"],
            router=r,
        )
        self.assertIn("MODIFICAÇÃO CIRÚRGICA NO JSON ESTRUTURADO", seen_prompts[1])
        self.assertIn("Não exige proteinúria se houver disfunção orgânica.", seen_prompts[1])
        self.assertIn("PRESERVE 100% INTACTOS", seen_prompts[1])
        self.assertEqual(out2["dados"]["card"]["note_id"], 77)
        self.assertEqual(out2["dados"]["card"]["tags"], ["GO::DHEG"])

    def test_repository_mutate_agenda_and_acervo_with_409_retry(self) -> None:
        from backend.core.storage import GitHubConflictError

        class ConflictOnceStore(LocalJsonStore):
            def __init__(self, root_dir: Path) -> None:
                super().__init__(root_dir)
                self.conflicts_left = 1

            def write_json(self, path: str, data, message: str, *, raise_on_conflict: bool = False) -> bool:
                if raise_on_conflict and self.conflicts_left > 0:
                    self.conflicts_left -= 1
                    raise GitHubConflictError("409 simulated")
                return super().write_json(path, data, message)

        with tempfile.TemporaryDirectory() as tmp:
            repo = StudyRepository(ConflictOnceStore(Path(tmp)))
            repo.save_agenda({"agenda_data": "2026-12-15", "cards": [{"card_id": 1, "note_id": 10, "frente": "Antiga", "verso": "V"}]})

            def _upd(ag):
                ag["cards"][0]["frente"] = "Nova V4"
                return True

            res = repo.mutate_agenda(_upd)
            self.assertEqual(res["cards"][0]["frente"], "Nova V4")
            self.assertEqual(repo.load_agenda(force_refresh=True)["cards"][0]["frente"], "Nova V4")

            repo.upsert_anki_edit({"note_id": 10, "frente": "A1", "verso": "V1"})
            repo.upsert_anki_edit({"note_id": 10, "frente": "A2", "verso": "V2"})
            q = repo.load_anki_queue(force_refresh=True)
            self.assertEqual(len(q["edicoes_pendentes"]), 1)
            self.assertEqual(q["edicoes_pendentes"][0]["frente"], "A2")


def _make_min_docx() -> bytes:
    doc_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Cardiologia</w:t></w:r></w:p>
    <w:p><w:pPr><w:pStyle w:val="Título 2"/></w:pPr><w:r><w:t>Insuficiência Cardíaca</w:t></w:r></w:p>
    <w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>IECA reduz mortalidade</w:t></w:r></w:p>
    <w:tbl>
      <w:tr><w:tc><w:p><w:r><w:t>Classe</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Fármaco</w:t></w:r></w:p></w:tc></w:tr>
      <w:tr><w:tc><w:p><w:r><w:t>Betabloqueador</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Carvedilol</w:t></w:r></w:p></w:tc></w:tr>
    </w:tbl>
  </w:body>
</w:document>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _make_min_pptx() -> bytes:
    slide1 = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <p:cSld><p:spTree>
    <p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>Sepse</a:t></a:r></a:p></p:txBody></p:sp>
    <p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:pPr lvl="0"/><a:r><a:t>Antibiótico na 1a hora</a:t></a:r></a:p></p:txBody></p:sp>
  </p:spTree></p:cSld>
</p:sld>"""
    slide2 = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <p:cSld><p:spTree>
    <p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:pPr><a:buChar char="•"/></a:pPr><a:r><a:t>Noradrenalina se PAM &lt; 65</a:t></a:r></a:p></p:txBody></p:sp>
  </p:spTree></p:cSld>
</p:sld>"""
    notes2 = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <p:cSld><p:spTree>
    <p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>Lactato seriado</a:t></a:r></a:p></p:txBody></p:sp>
  </p:spTree></p:cSld>
</p:notes>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ppt/slides/slide2.xml", slide2)
        zf.writestr("ppt/slides/slide1.xml", slide1)
        zf.writestr("ppt/notesSlides/notesSlide2.xml", notes2)
    return buf.getvalue()


class TestMultiFormatExtractor(unittest.TestCase):
    def test_docx_pptx_html_md_txt_and_rejections(self) -> None:
        docx_out = extract_document_text("resumo.docx", _make_min_docx())
        self.assertIn("# Cardiologia", docx_out)
        self.assertIn("## Insuficiência Cardíaca", docx_out)
        self.assertIn("- IECA reduz mortalidade", docx_out)
        self.assertIn("| Classe | Fármaco |", docx_out)
        self.assertIn("| Betabloqueador | Carvedilol |", docx_out)

        pptx_out = extract_document_text("aula.pptx", _make_min_pptx())
        self.assertLess(pptx_out.index("## Slide 1"), pptx_out.index("## Slide 2"))
        self.assertIn("- Antibiótico na 1a hora", pptx_out)
        self.assertIn("- Noradrenalina se PAM < 65", pptx_out)
        self.assertIn("[Notas]\nLactato seriado", pptx_out)

        raw_html = (
            "<html><head><style>.x{color:red}</style><script>alert(1)</script></head>"
            "<body><nav>Menu</nav><h1>Emergência &amp; UTI</h1>"
            "<ul><li>O2 suplementar&nbsp;imediato</li></ul>"
            "<table><tr><th>Item</th><th>Alvo</th></tr><tr><td>PAM</td><td>&gt;= 65</td></tr></table>"
            "<footer>Rodapé</footer></body></html>"
        ).encode("utf-8")
        html_out = extract_document_text("guia.html", raw_html)
        self.assertNotIn("alert(1)", html_out)
        self.assertNotIn("color:red", html_out)
        self.assertNotIn("Menu", html_out)
        self.assertNotIn("Rodapé", html_out)
        self.assertIn("# Emergência & UTI", html_out)
        self.assertIn("- O2 suplementar imediato", html_out)
        self.assertIn("| Item | Alvo |", html_out)

        self.assertEqual(extract_document_text("nota.md", "## Título\nTexto".encode("utf-8")), "## Título\nTexto")
        self.assertEqual(extract_document_text("nota.txt", "Coração e pulmão".encode("cp1252")), "Coração e pulmão")

        with self.assertRaises(ValueError) as doc_err:
            extract_document_text("antigo.doc", b"binary-doc")
        self.assertIn(".docx", str(doc_err.exception))

        with self.assertRaises(ValueError):
            extract_document_text("planilha.xlsx", b"abc")


class TestPdfChunkerAndCar3Sanitizer(unittest.TestCase):
    def test_pdf_chunker_ignores_uppercase_bullet_terms_and_respects_ceiling_and_tail(self) -> None:
        from backend.core.text_tools import chunk_text_by_headings, clean_pdf_pages

        sec1 = (
            "1. Anatomia e Fisiologia\n\n"
            + ("O transportador NIS (Na+/I-) capta iodeto; a TPO promove organificação na tireoglobulina (TG) (~85% T4).\n\n" * 36)
        )
        sec2 = (
            "2. Hipertireoidismo e Graves\n\n"
            "• JOD-BASEDOW: hipertireoidismo induzido por sobrecarga de iodo em bócio nodular.\n"
            "Em pacientes com autonomia nodular, o fenômeno de\n"
            "JOD-BASEDOW\n"
            "pode ser desencadeado após contraste iodado ou amiodarona.\n\n"
            "• WOLFF-CHAIKOFF: excesso agudo de iodo inibe a TPO temporariamente.\n\n"
            "TRAB:\n"
            "Anticorpo estimulador do receptor de TSH.\n\n"
            + ("Quadro clínico com taquicardia, exoftalmia e mixedema pré-tibial; tratar com metimazol ou PTU.\n\n" * 82)
        )
        sec3 = (
            "3. Hipotireoidismo e Tireoidites\n\n"
            + ("Tireoidite de Hashimoto com anti-TPO positivo; levotiroxina em jejum; ajuste na gestação (+30%).\n\n" * 38)
        )
        sec4 = (
            "4. Nódulo e Câncer\n\n"
            + ("USG cervical, PAAF conforme TIRADS e Bethesda; carcinoma papilífero com corpos psamomatosos e 131I.\n\n" * 38)
        )
        sec5 = (
            "5. Paratireoides e Cálcio\n\n"
            + ("Hiperparatireoidismo primário por adenoma: PTH elevado, Ca2+ alto, fósforo baixo.\n\n" * 42)
            + "Marcador final obrigatório: PARATIREOIDES_FIM_INTEGRAL_CALCIO."
        )

        cleaned = clean_pdf_pages(["APOSTILA ENDOCRINO 2026\n" + sec1 + "\n1", "APOSTILA ENDOCRINO 2026\n" + sec2 + "\n2", "APOSTILA ENDOCRINO 2026\n" + sec3 + sec4 + sec5 + "\n3"])
        chunks = chunk_text_by_headings(cleaned, max_chars=9500)

        self.assertGreaterEqual(len(chunks), 6)
        titles = [c["title"] for c in chunks]
        self.assertFalse(any("JOD-BASEDOW" in t for t in titles), titles)
        self.assertFalse(any("WOLFF-CHAIKOFF" in t for t in titles), titles)
        self.assertFalse(any(t.startswith("TRAB") for t in titles), titles)
        self.assertTrue(any("1. Anatomia e Fisiologia" in t for t in titles), titles)
        self.assertTrue(any("2. Hipertireoidismo e Graves" in t for t in titles), titles)
        self.assertTrue(any("3. Hipotireoidismo e Tireoidites" in t for t in titles), titles)
        self.assertTrue(any("4. Nódulo e Câncer" in t for t in titles), titles)
        self.assertTrue(any("5. Paratireoides e Cálcio" in t for t in titles), titles)
        self.assertTrue(all(3500 <= c["chars"] <= 6000 for c in chunks), [c["chars"] for c in chunks])
        self.assertTrue(all(len(c["text"]) == c["chars"] for c in chunks))
        self.assertIn("PARATIREOIDES_FIM_INTEGRAL_CALCIO", chunks[-1]["text"])

        # Verifica sobreposição (~250 chars) entre partes da seção longa
        graves_parts = [c for c in chunks if "2. Hipertireoidismo e Graves" in c["title"]]
        self.assertGreaterEqual(len(graves_parts), 2)
        tail_words = graves_parts[0]["text"][-120:].strip()
        self.assertIn(tail_words[-40:], graves_parts[1]["text"])

    def test_car3_sanitizer_preserves_parentheses_and_converts_latex_safely(self) -> None:
        from backend.core.anki_v4_compiler import strip_inline_latex
        from backend.core.notion_tools import split_flow_steps
        from backend.core.workflows import generate_notion_from_material, sanitize_car3_doc

        raw = (
            "Captação $Na^+/I^-$ na tireoglobulina (TG), bloqueio (Wolff-Chaikoff: inibe a TPO) "
            "com $TSH \\ge 10~mUI/L$, radioiodo $^{131}I$, $500/mm^3$, $Ca^{2+}$ (~85%), "
            "e custo R$ 50 ou R$100/US$250 e $$FC > 110$$."
        )
        converted = strip_inline_latex(raw)
        self.assertIn("(TG)", converted)
        self.assertIn("(Wolff-Chaikoff: inibe a TPO)", converted)
        self.assertIn("(~85%),", converted)
        self.assertIn("Na⁺/I⁻", converted)
        self.assertIn("TSH ≥ 10 mUI/L", converted)
        self.assertIn("¹³¹I", converted)
        self.assertIn("500/mm³", converted)
        self.assertIn("Ca²⁺", converted)
        self.assertIn("R$ 50", converted)
        self.assertIn("R$100/US$250", converted)
        self.assertIn("FC > 110", converted)
        self.assertNotIn("$", converted.replace("R$", "").replace("US$", ""))
        self.assertEqual(converted.count("("), converted.count(")"))

        # Split de fluxograma preserva parênteses e ordem exata
        steps = split_flow_steps("Triagem (TG → inibe a TPO) → Dosar $TSH \\ge 10$ → Conduta (~85%)")
        self.assertEqual(len(steps), 3)
        self.assertEqual(steps[0], "Triagem (TG → inibe a TPO)")
        self.assertEqual(steps[2], "Conduta (~85%)")

        sanitized = sanitize_car3_doc(
            {
                "titulo": "Tireoide $TSH \\ge 10$",
                "blocos": [
                    {
                        "tipo": "fluxograma",
                        "titulo": "Manejo",
                        "etapas": ["Passo 1 (TG)", "Passo 2 <- Passo 1B", "Passo 3 (~85%),"],
                    }
                ],
            }
        )
        self.assertEqual(sanitized["titulo"], "Tireoide TSH ≥ 10")
        etapas = sanitized["blocos"][0]["etapas"]
        self.assertEqual(len(etapas), 3)
        self.assertNotIn("←", " ".join(etapas))
        self.assertEqual(etapas[0], "Passo 1 (TG)")
        self.assertEqual(etapas[2], "Passo 3 (~85%),")

        # Pipeline multi-seção + consolidação CAR 3 com errata limpa sem quebrar parênteses
        seen_sys: list[str] = []

        def handler(model, contents, cfg):
            sys_txt = cfg.get("system_instruction", "") if isinstance(cfg, dict) else getattr(cfg, "system_instruction", "")
            seen_sys.append(str(sys_txt))
            if "CONSOLIDAÇÃO FINAL" in str(sys_txt):
                return json.dumps(
                    {
                        "titulo": "Tireoide e Paratireoides CAR 3",
                        "sintese_rapida": {
                            "tipo": "callout",
                            "cor": "blue_background",
                            "icone": "⚡",
                            "titulo": "Síntese Rápida — Pontos-Chave",
                            "itens": ["Fisiologia NIS/TPO", "Conduta final paratireoides"],
                        },
                        "correcoes_tecnicas": [],
                    }
                )
            return json.dumps(
                {
                    "titulo_secao": "Seção",
                    "blocos": [
                        {"tipo": "h1", "texto": "Seção"},
                        {
                            "tipo": "paragraph",
                            "texto": "Organificação na (TG (antes: \"Tg errada\") e inibe a TPO) com $Na^+/I^-$ em (~85%),",
                        },
                    ],
                    "correcoes_tecnicas": ["Ajustado termo técnico da fonte."],
                }
            )

        long_pdf_txt = (
            "1. Anatomia e Fisiologia\n\n" + ("Conteúdo de fisiologia tireoidiana com NIS e TPO. " * 90)
            + "\n\n2. Paratireoides e Cálcio\n\n" + ("Conteúdo final de paratireoides e cálcio sérico. " * 90)
        )
        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        out = generate_notion_from_material("Tireoide", material_trecho=long_pdf_txt, keys=["k1_xxxx"], router=r)
        doc = out["dados"]["doc"]
        self.assertEqual(doc["blocos"][0]["tipo"], "toc")
        self.assertTrue(any("FIDELIDADE MÁXIMA" in s for s in seen_sys))
        # Errata inline removida sem desbalancear (TG ... e inibe a TPO)
        para_texts = [b.get("texto", "") for b in doc["blocos"] if b.get("tipo") == "paragraph"]
        self.assertTrue(any("(TG e inibe a TPO)" in t and "Na⁺/I⁻" in t and "(~85%)," in t for t in para_texts), para_texts)
        self.assertFalse(any("(antes:" in t.lower() for t in para_texts), para_texts)
        # Callout único ao final com Correções técnicas aplicadas à fonte
        last_blk = doc["blocos"][-1]
        self.assertEqual(last_blk["tipo"], "callout")
        self.assertEqual(last_blk["titulo"], "Correções técnicas aplicadas à fonte")


class TestNotionSummaryPriorityCopyAndPdf(unittest.TestCase):
    def test_prefer_openrouter_first_and_fallback_to_gemini(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from backend.core import ai_router as ar

        gemini_calls: list[str] = []

        def fake_gemini_factory(api_key: str, timeout_s: float):
            class _Models:
                def generate_content(self, *, model, contents, config):
                    gemini_calls.append(model)
                    return SimpleNamespace(text='{"ok": true, "via": "gemini"}')

            return SimpleNamespace(models=_Models())

        router = ar.AIRouter(client_factory=fake_gemini_factory)

        # 1) prefer_openrouter=True com OPENROUTER_API_KEY configurada -> OpenRouter primeiro, sem chamar Gemini
        with (
            patch.object(ar, "get_openrouter_config", return_value={"api_key": "or-key", "model": "anthropic/claude-sonnet-5.5", "fallback_model": "openrouter/auto"}),
            patch.object(ar, "_call_openrouter", return_value=('{"ok": true, "via": "openrouter"}', "anthropic/claude-sonnet-5.5")) as or_mock,
        ):
            resp = router.generate("teste", keys=["gem-key"], prefer_openrouter=True)
            self.assertEqual(resp.provider, "openrouter")
            self.assertFalse(resp.fallback_used)
            self.assertEqual(or_mock.call_count, 1)
            self.assertEqual(gemini_calls, [])

        # 2) prefer_openrouter=True quando OpenRouter falha -> cai para Gemini em fallback
        with (
            patch.object(ar, "get_openrouter_config", return_value={"api_key": "or-key", "model": "m1", "fallback_model": "m2"}),
            patch.object(ar, "_call_openrouter", side_effect=RuntimeError("503 OpenRouter down")),
        ):
            resp = router.generate("teste", keys=["gem-key"], prefer_openrouter=True)
            self.assertEqual(resp.provider, "gemini")
            self.assertTrue(resp.fallback_used)
            self.assertTrue(len(gemini_calls) >= 1)

    def test_anki_keeps_gemini_first(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from backend.core import ai_router as ar

        gemini_calls: list[str] = []

        def fake_gemini_factory(api_key: str, timeout_s: float):
            class _Models:
                def generate_content(self, *, model, contents, config):
                    gemini_calls.append(model)
                    return SimpleNamespace(text='{"cards": []}')

            return SimpleNamespace(models=_Models())

        router = ar.AIRouter(client_factory=fake_gemini_factory)
        with (
            patch.object(ar, "get_openrouter_config", return_value={"api_key": "or-key", "model": "m1", "fallback_model": "m2"}),
            patch.object(ar, "_call_openrouter", side_effect=AssertionError("Não deveria chamar OpenRouter antes do Gemini")),
        ):
            resp = router.generate("flashcards", keys=["gem-key"], prefer_openrouter=False)
            self.assertEqual(resp.provider, "gemini")
            self.assertFalse(resp.fallback_used)
            self.assertTrue(len(gemini_calls) >= 1)

    def test_notion_create_copy_batches_over_100_and_splits_rich_text(self):
        from backend.core.notion_client import NotionClient

        calls: list[tuple[str, str, dict]] = []

        def fake_transport(method: str, path: str, body: dict | None):
            calls.append((method, path, body or {}))
            if method == "POST" and path == "pages":
                return {"id": "new-page-123", "url": "https://notion.so/new-page-123"}
            if method == "PATCH" and path.endswith("/children"):
                return {"results": [{"id": f"blk-{i}"} for i in range(len((body or {}).get("children") or []))]}
            return {}

        client = NotionClient(token="ntn_test")
        client.request = fake_transport
        long_text = "A" * 4200
        blocks = [
            {"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": long_text}}]}},
            {"object": "block", "type": "image", "image": {"type": "external", "external": {"url": "[[IMG_1]]"}}},
        ] + [
            {"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": f"Bloco {i}"}}]}}
            for i in range(150)
        ]

        res = client.create_child_page("parent-123", title="Cópia Teste", blocks=blocks)
        self.assertEqual(res["id"], "new-page-123")
        self.assertEqual(res["blocks_written"], 151)  # 150 + 1 parágrafo longo (imagem [[IMG_1]] ignorada)
        # Primeiro POST pages com <= 100 blocos e rich_text fatiado <= 1900 chars
        post_pages = [c for c in calls if c[0] == "POST" and c[1] == "pages"]
        self.assertEqual(len(post_pages), 1)
        first_children = post_pages[0][2]["children"]
        self.assertEqual(len(first_children), 100)
        rt_segments = first_children[0]["paragraph"]["rich_text"]
        self.assertTrue(len(rt_segments) >= 3)
        self.assertTrue(all(len(seg["text"]["content"]) <= 1900 for seg in rt_segments))
        # Segundo lote via PATCH blocks/.../children com os 51 restantes
        patch_calls = [c for c in calls if c[0] == "PATCH"]
        self.assertEqual(len(patch_calls), 1)
        self.assertEqual(len(patch_calls[0][2]["children"]), 51)

    def test_notion_export_pdf_returns_valid_pdf_with_ptbr_accents(self):
        from backend.core.notion_tools import (
            compute_pdf_safe_box,
            render_notion_markdown_pdf,
            sanitize_pdf_text,
        )

        # Valida sanitização e layout seguro mesmo sem fpdf instalado na VM
        raw = "🩺 Cefaleia em Salvas: O₂ 100% + β₂-agonista, ≥ 15 min, áéíóúãõç 🚨 ⚠️ 🧠"
        sanitized = sanitize_pdf_text(raw, allow_unicode=True)
        self.assertNotIn("🩺", sanitized)
        self.assertNotIn("🚨", sanitized)
        self.assertNotIn("⚠️", sanitized)
        self.assertIn("O2 100%", sanitized)
        self.assertIn("β2-agonista", sanitized)
        self.assertIn("≥ 15 min", sanitized)
        self.assertIn("áéíóúãõç", sanitized)

        x, w = compute_pdf_safe_box(178.0, 16.0, indent=20.0, min_w=40.0)
        self.assertEqual(x, 36.0)
        self.assertGreaterEqual(w, 40.0)
        self.assertEqual(w, 158.0)

        try:
            import fpdf  # noqa: F401
        except ImportError:
            self.skipTest("fpdf2 não instalado neste ambiente")

        md = (
            "# 🩺 Cefaleias Primárias\n\n"
            "## 🚨 Sinais de Alarme (Red Flags)\n"
            "- Início súbito (**thunderclap**) ou ≥ 50 anos.\n"
            "  - Indicar TC de crânio sem contraste.\n\n"
            "> ⚠️ Atenção: O₂ a 100% (12–15 L/min) é 1ª linha na crise de salvas; evitar β₂.\n\n"
            "| Tipo | Duração | Abortivo<br>1ª Escolha |\n"
            "| --- | --- | --- |\n"
            "| Enxaqueca | 4–72 h | Sumatriptano<br>ou AINE |\n"
            "| Salvas | 15–180 min | O₂ 100%<br>Sumatriptano SC |\n"
        )
        pdf_bytes = render_notion_markdown_pdf("Resumo: Cefaleias 🧠", md)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_bytes), 1000)


class TestSurgicalNotionAndRoutingFixes(unittest.TestCase):
    def test_topic_segmentation_ignores_long_uppercase_sentences_and_caps_at_2800(self) -> None:
        from backend.core.workflows import segment_topic_sections

        long_para = " ".join(["Critério clínico e fisiopatológico relevante para residência médica."] * 65)
        text = (
            "Epidemiologia:\n"
            "Prevalência maior em mulheres jovens.\n"
            "TODOS ESTES FATORES PROPICIAM O DESENVOLVIMENTO DE TROMBOSE ARTERIAL E VENOSA NO LÚPUS ERITEMATOSO SISTÊMICO.\n"
            "- LIVEDO RETICULAR DIFUSO E ÚLCERAS DE MEMBROS INFERIORES\n\n"
            "Fisiopatologia:\n"
            + long_para
            + "\n\nSAF/SAAF\n"
            "Anticorpos antifosfolípides incluem anticardiolipina, anti-beta2-glicoproteína I e anticoagulante lúpico.\n"
        )
        sections = segment_topic_sections(text, max_chars=2800, use_ai=False)
        self.assertGreaterEqual(len(sections), 3)
        titles = [s["title"] for s in sections]
        self.assertFalse(any("TODOS ESTES FATORES" in t for t in titles))
        self.assertFalse(any("LIVEDO RETICULAR" in t for t in titles))
        self.assertTrue(any("Epidemiologia" in t for t in titles))
        self.assertTrue(any("SAF/SAAF" in t for t in titles))
        self.assertTrue(all(s["chars"] <= 2800 for s in sections))

    def test_sanitize_car3_blocks_recovers_missing_tipo_and_schema_fallback(self) -> None:
        from unittest.mock import patch
        from backend.core.notion_tools import _sanitize_car3_blocks, validate_notion_doc

        raw_blocks = [
            {"type": "h2", "text": "Critérios Diagnósticos"},
            {"headers": ["Exame", "Ponto de Corte"], "rows": [["Anti-dsDNA", "Positivo"]]},
            {"items": ["Fan positivo", "Complemento baixo"]},
            {"titulo": "Atenção", "cor": "yellow_background", "content": "Não confundir com AR."},
            {"text": "Parágrafo sem tipo explícito."},
            {},  # corrompido/vazio deve ser descartado sem quebrar
        ]
        cleaned = _sanitize_car3_blocks(raw_blocks)
        self.assertEqual(len(cleaned), 5)
        self.assertEqual(cleaned[0]["tipo"], "h2")
        self.assertEqual(cleaned[1]["tipo"], "tabela")
        self.assertEqual(cleaned[2]["tipo"], "lista")
        self.assertEqual(cleaned[3]["tipo"], "callout")
        self.assertEqual(cleaned[4]["tipo"], "paragrafo")

        ok, err = validate_notion_doc({"titulo": "LES", "blocos": raw_blocks})
        self.assertTrue(ok, err)

        # Erro de schema no OpenRouter deve acionar fallback automático para Gemini
        r = AIRouter(
            client_factory=lambda k, t: _FakeClient(
                lambda m, c, cfg: json.dumps({"titulo": "LES", "blocos": [{"texto": "Recuperado via Gemini"}]})
            ),
            clock=lambda: 1000.0,
        )
        with (
            patch(
                "backend.core.ai_router.get_openrouter_config",
                return_value={"api_key": "sk-or-test", "model": "anthropic/claude-sonnet-5.5", "fallback_model": ""},
            ),
            patch("backend.core.ai_router._call_openrouter", return_value=('{"blocos": [}', "anthropic/claude-sonnet-5.5")),
        ):
            parsed, resp = r.generate_json(
                "Gere JSON",
                prefer_openrouter=True,
                validator=validate_notion_doc,
                keys=["k1_xxxx"],
            )
            self.assertEqual(resp.provider, "gemini")
            self.assertTrue(resp.fallback_used)
            self.assertEqual(parsed["blocos"][0]["tipo"], "paragrafo")

    def test_gemini_global_round_robin_and_multisection_interleaving_with_cooldown(self) -> None:
        from unittest.mock import patch
        from backend.core.workflows import generate_notion_section

        seen_keys: list[str] = []
        r = AIRouter(
            client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: seen_keys.append(k) or '{"ok": true}'),
            clock=lambda: 1000.0,
        )
        pool = ["key1_aaaa", "key2_bbbb", "key3_cccc", "key4_dddd"]
        got_indices = [r.generate("Oi", keys=pool, use_openrouter=False).key_index for _ in range(5)]
        self.assertEqual(got_indices, [1, 2, 3, 4, 1])

        # Intercalação multi-seção + cooldown 120s no OpenRouter após 503
        now_box = [2000.0]
        or_calls: list[str] = []
        gem_calls: list[str] = []
        r2 = AIRouter(
            client_factory=lambda k, t: _FakeClient(
                lambda m, c, cfg: gem_calls.append(k)
                or json.dumps({"titulo_secao": "Sec", "blocos": [{"tipo": "paragraph", "texto": "Via Gemini"}]})
            ),
            clock=lambda: now_box[0],
            openrouter_cooldown_s=120.0,
        )

        def fake_or(api_key, model, prompt, **kwargs):
            or_calls.append(model)
            if model in ("anthropic/claude-sonnet-5.5", "deepseek/deepseek-v4.1-flash"):
                raise RuntimeError("OpenRouter HTTP 503: overloaded")
            return json.dumps({"titulo_secao": "Sec", "blocos": [{"tipo": "paragraph", "texto": "Via OR Fallback"}]}), model

        with (
            patch(
                "backend.core.ai_router.get_openrouter_config",
                return_value={"api_key": "sk-or-test", "model": "anthropic/claude-sonnet-5.5", "fallback_model": "openrouter/auto"},
            ),
            patch("backend.core.ai_router._call_openrouter", side_effect=fake_or),
        ):
            # Seção 0 (ímpar 1): tenta OpenRouter primário -> 503 -> entra em cooldown 120s -> usa openrouter/auto
            env0 = generate_notion_section("LES", section_title="S1", section_text="Texto 1", section_index=0, total_sections=4, prefer_openrouter=True, keys=pool, router=r2)
            self.assertEqual(env0["telemetria"]["provider"], "openrouter")
            self.assertFalse(r2.is_openrouter_primary_healthy())

            # Seção 1 (par 2): vai direto para Gemini saudável
            env1 = generate_notion_section("LES", section_title="S2", section_text="Texto 2", section_index=1, total_sections=4, keys=pool, router=r2)
            self.assertEqual(env1["telemetria"]["provider"], "gemini")

            # Seção 2 (ímpar 3): como primário do OpenRouter está em cooldown 120s, vai direto para Gemini saudável sem bater no 503
            or_count_before = len(or_calls)
            env2 = generate_notion_section("LES", section_title="S3", section_text="Texto 3", section_index=2, total_sections=4, keys=pool, router=r2)
            self.assertEqual(env2["telemetria"]["provider"], "gemini")
            self.assertEqual(len(or_calls), or_count_before)

    def test_markdown_export_has_valid_table_separator_br_and_full_callout_body(self) -> None:
        from backend.core.notion_tools import doc_to_markdown

        doc = {
            "titulo": "Lúpus Eritematoso Sistêmico",
            "blocos": [
                {
                    "tipo": "tabela",
                    "colunas": ["Classe", "Histologia"],
                    "linhas": [["Classe III", "Proliferativa focal\n< 50% glomérulos"]],
                },
                {
                    "tipo": "callout",
                    "titulo": "Síntese Rápida — Pontos-Chave",
                    "cor": "blue_background",
                    "texto": "Resumo essencial de prova:",
                    "itens": ["Anti-dsDNA correlaciona-se com atividade renal", "Hidroxicloroquina para todos os pacientes"],
                },
            ],
        }
        md = doc_to_markdown(doc)
        self.assertIn("| Classe | Histologia |\n| --- | --- |\n| Classe III | Proliferativa focal<br>< 50% glomérulos |", md)
        self.assertIn("> **Síntese Rápida — Pontos-Chave**", md)
        self.assertIn("> Resumo essencial de prova:", md)
        self.assertIn("> - Anti-dsDNA correlaciona-se com atividade renal", md)
        self.assertIn("> - Hidroxicloroquina para todos os pacientes", md)

    def test_image_placeholder_never_becomes_isolated_section_and_is_preserved(self) -> None:
        from backend.core.workflows import segment_topic_sections

        text = (
            "Epidemiologia:\n"
            + ("Prevalência maior em mulheres jovens com manifestações sistêmicas variadas. " * 18)
            + "\n\n[[IMG_1]]\n\n"
            + "Quadro Clínico:\n"
            + ("Artrite não erosiva, fotossensibilidade, serosite e nefrite lúpica. " * 18)
        )
        sections = segment_topic_sections(text, max_chars=2800, use_ai=False)
        titles = [s["title"] for s in sections]
        self.assertFalse(any("IMG_1" in t for t in titles))
        self.assertTrue(all(len(s["text"].replace("[[IMG_1]]", "").strip()) >= 80 for s in sections))
        self.assertTrue(any("[[IMG_1]]" in s["text"] for s in sections))

    def test_short_sections_merge_with_neighbors_within_limit(self) -> None:
        from backend.core.workflows import segment_topic_sections

        p1 = "Introdução:\n" + ("Conceito inicial importante de clínica médica. " * 12)  # ~560 chars
        p2 = "Epidemiologia:\n" + ("Dados epidemiológicos detalhados de incidência. " * 12)  # ~580 chars
        p3 = "Fisiopatologia:\n" + ("Mecanismo imunológico com deposição de imunocomplexos. " * 25)  # ~1400 chars
        p4 = "TTO.\n" + ("Hidroxicloroquina para todos os pacientes e corticoide se necessário." * 3)  # ~220 chars
        p5 = "Prognóstico:\n" + ("Sobrevida em 10 anos superior a 90% com tratamento precoce. " * 10)  # ~590 chars
        full = "\n\n".join([p1, p2, p3, p4, p5])

        sections = segment_topic_sections(full, max_chars=2800, use_ai=False)
        self.assertLessEqual(len(sections), 4)
        self.assertTrue(all(s["chars"] <= 2900 for s in sections))
        self.assertTrue(any("Hidroxicloroquina" in s["text"] for s in sections))

    def test_correcoes_tecnicas_deduplicated_in_merge_and_markdown(self) -> None:
        from backend.core.notion_tools import doc_to_markdown
        from backend.core.workflows import _append_errata_callout, dedupe_correcoes_tecnicas

        raw = [
            'Corrigido “TSH > 10” para “TSH ≥ 10 mUI/L”.',
            'corrigido "TSH > 10" para "TSH ≥ 10 mUI/L"',
            '  Corrigido   “TSH > 10”   para   “TSH ≥ 10 mUI/L”;  ',
            'Ajustada dose de ataque de amiodarona para 150 mg IV.',
        ]
        deduped = dedupe_correcoes_tecnicas(raw)
        self.assertEqual(len(deduped), 2)

        blocos = _append_errata_callout(
            [{"tipo": "h1", "texto": "Resumo"}],
            raw,
        )
        md = doc_to_markdown({"titulo": "Tireoide", "blocos": blocos})
        self.assertEqual(md.lower().count("tsh ≥ 10 mui/l"), 1)
        self.assertEqual(md.lower().count("amiodarona"), 1)

    def test_aggregate_batch_telemetry_counts_and_wall_time(self) -> None:
        from backend.core.workflows import aggregate_batch_telemetry

        metas = [
            {"provider": "openrouter", "model_used": "anthropic/claude-sonnet-5.5", "elapsed_s": 14.2},
            {"provider": "gemini", "model_used": "gemini-3.8-flash", "elapsed_s": 8.4},
            {"provider": "openrouter", "model_used": "anthropic/claude-sonnet-5.5", "elapsed_s": 12.1},
            {"provider": "gemini", "model_used": "gemini-3.8-flash", "elapsed_s": 9.3},
            {"provider": "openrouter", "model_used": "anthropic/claude-sonnet-5.5", "elapsed_s": 10.1},
        ]
        agg = aggregate_batch_telemetry(metas, wall_total_s=41.8)
        self.assertEqual(agg["total_s"], 41.8)
        self.assertIn("Total: 41,8s", agg["summary"])
        self.assertIn("3x OpenRouter (claude-sonnet-5.5)", agg["summary"])
        self.assertIn("2x Gemini (gemini-3.8-flash)", agg["summary"])

    def test_segmentation_moves_trailing_orphan_heading_to_next_section(self) -> None:
        from backend.core.workflows import _rebalance_trailing_orphan_headings, segment_topic_sections

        # Caso direto de rebalanceamento
        sec1 = (
            "Cefaleia em Salvas",
            "Cefaleia trigêmino-autonômica com dor periorbitária intensa e lacrimejamento ipsilateral.\nTTO.: 1. Abortivo",
        )
        sec2 = (
            "Conduta na Crise",
            "- Oxigênio a 100% 12–15 L/min em máscara não reinalante.\n- Sumatriptano 6 mg SC.",
        )
        rebalanced = _rebalance_trailing_orphan_headings([sec1, sec2], max_chars=2800)
        self.assertFalse(rebalanced[0][1].endswith("TTO.: 1. Abortivo"))
        self.assertTrue(rebalanced[1][1].startswith("TTO.: 1. Abortivo"))

        # Caso ponta-a-ponta com segment_topic_sections > 2800 chars
        long_intro = "\n\n".join(
            [f"Critério diagnóstico #{i}: dor unilateral pulsátil com fotofobia e náuseas." for i in range(45)]
        )
        full_text = (
            "Enxaqueca:\n"
            + long_intro
            + "\nTTO.: 1. Abortivo\n\n"
            + "- Sumatriptano 50–100 mg VO ou 6 mg SC na crise.\n"
            + "- Profilaxia com propranolol, topiramato ou amitriptilina se >= 4 dias/mês.\n"
        )
        sections = segment_topic_sections(full_text, max_chars=2800, use_ai=False)
        self.assertGreaterEqual(len(sections), 2)
        for sec in sections[:-1]:
            last_line = sec["text"].strip().splitlines()[-1].strip()
            self.assertNotEqual(last_line, "TTO.: 1. Abortivo")

    def test_triage_notion_images_extracts_text_table_and_preserves_visual_clinical(self) -> None:
        from unittest.mock import MagicMock
        from backend.core.workflows import triage_notion_images

        md = (
            "# Cefaleias\n\n"
            "Critérios diagnósticos:\n[[IMG_1]] (Tabela ICHD-3)\n\n"
            "Achado de RM:\n[[IMG_2]]\n\n"
            "Imagem com falha de download:\n[[IMG_3]]\n"
        )
        media = [
            {"ref": "IMG_1", "kind": "external", "url": "https://example.com/tabela.png", "caption": "Tabela ICHD-3"},
            {"ref": "IMG_2", "kind": "external", "url": "https://example.com/rm_cranio.png", "caption": ""},
            {"ref": "IMG_3", "kind": "external", "url": "https://example.com/timeout.png", "caption": ""},
        ]

        fake_router = MagicMock()

        # Para determinismo total no mock, cada download retorna bytes identificáveis
        def ident_download(url: str, timeout_s: float) -> tuple[bytes, str]:
            if "timeout" in url:
                raise TimeoutError("timed out")
            if "tabela" in url:
                return b"BYTES_TABELA", "image/png"
            return b"BYTES_VISUAL", "image/png"

        def ident_generate_json(contents, **kwargs):
            part = contents[0]
            raw_bytes = getattr(part, "data", None)
            if raw_bytes is None and isinstance(part, dict):
                raw_bytes = part.get("data")
            if raw_bytes is None and hasattr(part, "inline_data"):
                raw_bytes = getattr(part.inline_data, "data", None)
            if raw_bytes == b"BYTES_TABELA":
                return (
                    {
                        "tipo": "TEXTO_TABELA_QUESTAO",
                        "conteudo_extraido": "| Critério | Enxaqueca |\n| --- | --- |\n| Duração | 4–72 h |",
                    },
                    MagicMock(),
                )
            return {"tipo": "VISUAL_CLINICO", "conteudo_extraido": ""}, MagicMock()

        fake_router.generate_json.side_effect = ident_generate_json
        res = triage_notion_images(md, media, download_fn=ident_download, router=fake_router)

        self.assertNotIn("[[IMG_1]]", res["markdown"])
        self.assertIn("| Critério | Enxaqueca |", res["markdown"])
        self.assertIn("[[IMG_2]]", res["markdown"])
        self.assertIn("[[IMG_3]]", res["markdown"])
        kept_refs = [m["ref"] for m in res["media"]]
        self.assertEqual(kept_refs, ["IMG_2", "IMG_3"])

    def test_correcoes_tecnicas_dedupes_near_duplicate_wordings(self) -> None:
        from unittest.mock import MagicMock
        from backend.core.workflows import dedupe_correcoes_tecnicas, polish_and_audit_notion_doc

        near_dups = [
            "Corrigida dose máxima de sumatriptano para 200 mg/dia (antes: 300 mg/dia).",
            "Ajustada a dose máxima de sumatriptano para 200 mg/dia (antes: '300 mg/dia').",
            "Oxigênio 100% na cefaleia em salvas: fluxo correto 12–15 L/min.",
            "Fluxo correto de oxigênio 100% na cefaleia em salvas: 12–15 L/min.",
        ]
        deduped = dedupe_correcoes_tecnicas(near_dups)
        self.assertEqual(len(deduped), 2)

        # Garante que polish_and_audit_notion_doc também colapsa callouts duplicados
        doc = {
            "titulo": "Cefaleias",
            "blocos": [
                {"tipo": "toc"},
                {"tipo": "h1", "texto": "Cefaleia em Salvas"},
                {"tipo": "paragraph", "texto": "Oxigênio 100% 12–15 L/min."},
                {
                    "tipo": "callout",
                    "titulo": "Correções técnicas aplicadas à fonte",
                    "cor": "gray_background",
                    "icone": "📝",
                    "itens": [near_dups[0]],
                },
            ],
        }
        fake_router = MagicMock()
        fake_router.generate_json.return_value = (
            {
                "titulo": "Cefaleias",
                "blocos": [
                    {"tipo": "toc"},
                    {"tipo": "h1", "texto": "Cefaleia em Salvas"},
                    {"tipo": "paragraph", "texto": "Oxigênio 100% 12–15 L/min."},
                    {
                        "tipo": "callout",
                        "titulo": "Correções técnicas aplicadas à fonte",
                        "cor": "gray_background",
                        "icone": "📝",
                        "itens": [near_dups[0], near_dups[1]],
                    },
                ],
                "melhorias_aplicadas": ["Polimento"],
            },
            MagicMock(provider="openrouter", model_used="m1", elapsed_s=1.0, fallback_used=False, attempts=[]),
        )
        out = polish_and_audit_notion_doc(doc, router=fake_router)
        errata_callouts = [
            b
            for b in out["dados"]["doc"]["blocos"]
            if b.get("tipo") == "callout" and "correções técnicas" in str(b.get("titulo", "")).lower()
        ]
        self.assertEqual(len(errata_callouts), 1)
        self.assertEqual(len(errata_callouts[0]["itens"]), 1)

    def test_openrouter_reasoning_effort_and_400_fallback(self) -> None:
        from unittest.mock import MagicMock, patch
        from backend.core import ai_router

        ai_router._OPENROUTER_NO_REASONING_MODELS.clear()
        calls: list[dict] = []

        def fake_post(url, json=None, headers=None, timeout=None):
            calls.append(dict(json or {}))
            resp = MagicMock()
            if len(calls) == 1:
                resp.status_code = 400
                resp.text = "Unsupported parameter: reasoning.effort"
                return resp
            resp.status_code = 200
            resp.json.return_value = {
                "model": "anthropic/claude-haiku-5.5",
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 200,
                    "prompt_tokens_details": {"cached_tokens": 700},
                },
            }
            return resp

        fake_httpx = MagicMock(post=fake_post)
        with patch.dict("sys.modules", {"httpx": fake_httpx}):
            text, used, usage = ai_router._call_openrouter(
                "sk-test",
                "anthropic/claude-haiku-5.5",
                "Oi",
                system="Sys",
                max_tokens=1000,
                temperature=0.2,
                json_mode=True,
                timeout_s=10.0,
                reasoning_effort="low",
            )
        self.assertEqual(text, '{"ok": true}')
        self.assertEqual(used, "anthropic/claude-haiku-5.5")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].get("reasoning"), {"effort": "low"})
        self.assertNotIn("reasoning", calls[1])
        self.assertIn("anthropic/claude-haiku-5.5", ai_router._OPENROUTER_NO_REASONING_MODELS)
        self.assertEqual(usage["cached_tokens"], 700)
        self.assertGreater(usage["cost_usd"], 0.0)

    def test_cache_warmup_section_1_before_parallel_sections(self) -> None:
        import asyncio

        events: list[str] = []

        async def run_pool(to_run: list[int]) -> list[int]:
            results: dict[int, int] = {}
            cursor = 0

            async def process_one(idx: int) -> None:
                events.append(f"start-{idx}")
                await asyncio.sleep(0.01)
                results[idx] = idx
                events.append(f"end-{idx}")

            async def worker() -> None:
                nonlocal cursor
                while cursor < len(to_run):
                    c = to_run[cursor]
                    cursor += 1
                    await process_one(c)

            if len(to_run) > 1:
                cursor = 1
                await process_one(to_run[0])
            if cursor < len(to_run):
                await asyncio.gather(*(worker() for _ in range(min(3, len(to_run) - cursor))))
            return [results[i] for i in to_run]

        ordered = asyncio.run(run_pool([0, 1, 2, 3]))
        self.assertEqual(ordered, [0, 1, 2, 3])
        self.assertLess(events.index("end-0"), events.index("start-1"))
        self.assertLess(events.index("end-0"), events.index("start-2"))
        self.assertLess(events.index("end-0"), events.index("start-3"))

    def test_polish_slim_preserves_all_section_blocks_and_adds_sintese(self) -> None:
        from backend.core.workflows import polish_and_audit_notion_doc

        doc = {
            "titulo": "Asma",
            "blocos": [
                {"tipo": "h2", "texto": "Diagnóstico"},
                {"tipo": "paragraph", "texto": "Espirometria com VEF1/CVF < 0,7."},
                {"tipo": "image_anchor", "ref": "IMG_1", "caption": "Espirometria"},
                {
                    "tipo": "callout",
                    "titulo": "Correções Técnicas",
                    "itens": [{"texto": "Item A"}, {"texto": "Item A repetido"}],
                },
            ],
        }
        fake_router = type(
            "_R",
            (),
            {
                "generate_json": lambda *a, **kw: (
                    {
                        "titulo_final": "Asma Brônquica",
                        "sintese_rapida": ["**Diagnóstico**: **VEF1/CVF < 0,7** com resposta ao BD."],
                        "correcoes_tecnicas": ["Item A"],
                    },
                    None,
                )
            },
        )()
        out = polish_and_audit_notion_doc(doc, router=fake_router)
        res_doc = out["dados"]["doc"]
        self.assertEqual(res_doc["titulo"], "Asma Brônquica")
        blocos = res_doc["blocos"]
        self.assertTrue(any(b.get("tipo") == "image_anchor" and b.get("ref") == "IMG_1" for b in blocos))
        self.assertTrue(any("Espirometria com VEF1/CVF < 0,7." in str(b.get("texto", "")) for b in blocos))
        self.assertTrue(any(b.get("titulo") == "Síntese Rápida" for b in blocos))

    def test_aggregate_batch_telemetry_cache_and_cost(self) -> None:
        from backend.core.workflows import aggregate_batch_telemetry

        metas = [
            {
                "provider": "openrouter",
                "model_used": "anthropic/claude-haiku-5.5",
                "elapsed_s": 4.0,
                "prompt_tokens": 1000,
                "completion_tokens": 300,
                "cached_tokens": 0,
                "cost_usd": 0.004,
            },
            {
                "provider": "openrouter",
                "model_used": "anthropic/claude-haiku-5.5",
                "elapsed_s": 3.0,
                "prompt_tokens": 1000,
                "completion_tokens": 300,
                "cached_tokens": 800,
                "cost_usd": 0.002,
            },
            {
                "provider": "gemini",
                "model_used": "gemini-3.8-flash",
                "elapsed_s": 5.0,
                "prompt_tokens": 500,
                "completion_tokens": 200,
                "cached_tokens": 0,
                "cost_usd": 99.0,  # Gemini gratuito deve somar 0.0
            },
        ]
        agg = aggregate_batch_telemetry(metas, wall_total_s=12.0)
        self.assertEqual(agg["cache_hit_pct"], round(100 * 800 / 2500))
        self.assertAlmostEqual(agg["estimated_cost_usd"], 0.006, places=6)
        self.assertIn("Cache: 32%", agg["summary"])
        self.assertIn("~US$ 0,006", agg["summary"])

    def test_pdf_export_endpoint_and_sanitize_have_no_re_name_error(self) -> None:
        from unittest.mock import patch
        from backend.core.notion_tools import render_notion_markdown_pdf, sanitize_pdf_text
        from backend.main import NotionExportPdfIn, notion_export_pdf

        cleaned = sanitize_pdf_text("https://example.com/" + "a" * 70 + "   texto   clínico")
        self.assertIn("texto clínico", cleaned)

        with patch("backend.core.notion_tools.render_notion_markdown_pdf", return_value=b"%PDF-1.4\n%ok"):
            resp = notion_export_pdf(NotionExportPdfIn(title="Cefaleias (HSA / HII)", markdown="# Teste"))
        self.assertEqual(resp.media_type, "application/pdf")
        self.assertTrue(resp.body.startswith(b"%PDF-"))
        self.assertIn("Cefaleias_HSA_HII.pdf", resp.headers.get("content-disposition", ""))

        try:
            import fpdf  # noqa: F401
        except ImportError:
            return
        pdf_bytes = render_notion_markdown_pdf("Cefaleias", "> **Síntese**\n>\n> - HSA e HII")
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))

    def test_short_section_never_uses_flash_lite_and_scales_max_tokens(self) -> None:
        from unittest.mock import patch
        from backend.core import ai_router as ar
        from backend.core.workflows import generate_notion_section

        seen_or_tokens: list[int] = []
        seen_gemini_models: list[str] = []

        def fake_or(api_key, model, prompt, **kwargs):
            seen_or_tokens.append(int(kwargs.get("max_tokens") or 0))
            payload = {
                "titulo_secao": "Sinais de Alarme",
                "blocos": [
                    {"tipo": "h1", "texto": "Sinais de Alarme"},
                    {"tipo": "bullet", "itens": ["Início súbito em trovoada (HSA)", "TC sem contraste imediata", "RNM preferível em < 6 anos"] * 18},
                ],
                "correcoes_tecnicas": [],
            }
            return json.dumps(payload), model, {"prompt_tokens": 100, "completion_tokens": 200, "cached_tokens": 0, "cost_usd": 0.001, "finish_reason": "stop"}

        r = AIRouter(
            client_factory=lambda k, t: _FakeClient(
                lambda m, c, cfg: seen_gemini_models.append(m)
                or json.dumps(
                    {
                        "titulo_secao": "Sinais de Alarme",
                        "blocos": [
                            {"tipo": "h1", "texto": "Sinais de Alarme"},
                            {"tipo": "bullet", "itens": ["Item detalhado de cefaleia " * 25]},
                        ],
                    }
                )
            ),
            clock=lambda: 1000.0,
        )

        short_txt = "Sinais de alarme na cefaleia: thunderclap, febre, imunossupressão. " * 16  # ~1056 chars
        long_txt = "Cefaleia e questões comentadas de residência médica com condutas detalhadas. " * 45  # ~3465 chars

        with (
            patch.object(ar, "get_openrouter_config", return_value={"api_key": "sk-or-test", "model": "anthropic/claude-haiku-5.5", "fallback_model": "openai/gpt-6-luna"}),
            patch.object(ar, "_call_openrouter", side_effect=fake_or),
        ):
            generate_notion_section("Cefaleias", section_title="Sec 1", section_text=short_txt, section_index=0, total_sections=5, prefer_openrouter=True, keys=["k1_xxxx"], router=r)
            generate_notion_section("Cefaleias", section_title="Sec 5", section_text=long_txt, section_index=4, total_sections=5, prefer_openrouter=True, keys=["k1_xxxx"], router=r)

        self.assertGreaterEqual(seen_or_tokens[0], 3200)
        self.assertEqual(seen_or_tokens[1], 8192)
        self.assertEqual(seen_gemini_models, [])

        # Se OpenRouter falhar e precisar cair no Gemini, deve priorizar gemini-3.8-flash (nunca flash-lite primeiro)
        from backend.core.workflows import clear_ai_result_cache
        clear_ai_result_cache()
        with (
            patch.object(ar, "get_openrouter_config", return_value={"api_key": "sk-or-test", "model": "anthropic/claude-haiku-5.5", "fallback_model": "openai/gpt-6-luna"}),
            patch.object(ar, "_call_openrouter", side_effect=RuntimeError("OpenRouter HTTP 503: down")),
        ):
            generate_notion_section("Cefaleias", section_title="Sec 1", section_text=short_txt, section_index=0, total_sections=1, keys=["k1_xxxx"], router=r)
        self.assertTrue(seen_gemini_models)
        self.assertEqual(seen_gemini_models[0], "gemini-3.8-flash")
        self.assertNotIn("gemini-3.5-flash-lite", seen_gemini_models)

    def test_coverage_lock_and_finish_reason_length_trigger_retry(self) -> None:
        import json as json_mod
        from unittest.mock import MagicMock, patch
        from backend.core import ai_router as ar
        from backend.core.workflows import generate_notion_section

        # 1) finish_reason == "length" no _call_openrouter propaga para AIResponse e dispara retry com max_tokens=8192
        call_max_tokens: list[int] = []
        prompts_seen: list[str] = []

        def fake_post(url, json=None, headers=None, timeout=None):
            payload = dict(json or {})
            call_max_tokens.append(int(payload.get("max_tokens") or 0))
            prompts_seen.append(str(payload.get("messages", [{}])[-1].get("content", "")))
            resp = MagicMock()
            resp.status_code = 200
            if len(call_max_tokens) == 1:
                # 1ª resposta: finish_reason="length" (truncada no meio)
                body_json = '{"titulo_secao": "Questões", "blocos": [{"tipo": "h1", "texto": "Questões"}, {"tipo": "bullet", "itens": ["Questão 3 - c) Enxaqueca com disautonomia ' + ("completa " * 60) + '"]}]}'
                fr = "length"
            elif len(call_max_tokens) == 2:
                # 2ª resposta (retry de truncamento): completa, mas propositalmente curta para também testar trava de cobertura
                body_json = '{"titulo_secao": "Aura", "blocos": [{"tipo": "h3", "texto": "### 1"}]}'
                fr = "stop"
            else:
                # 3ª resposta (retry de cobertura): completa e rica
                body_json = json_mod.dumps(
                    {
                        "titulo_secao": "Aura e Dor na Enxaqueca",
                        "blocos": [
                            {"tipo": "h1", "texto": "Aura e Dor na Enxaqueca"},
                            {"tipo": "bullet", "itens": ["Aura visual típica dura 5 a 60 minutos com progressão gradual. " * 12]},
                        ],
                    }
                )
                fr = "stop"
            resp.json.return_value = {
                "model": "anthropic/claude-haiku-5.5",
                "choices": [{"finish_reason": fr, "message": {"content": body_json}}],
                "usage": {"prompt_tokens": 500, "completion_tokens": 400},
            }
            return resp

        r = AIRouter(client_factory=lambda k, t: _FakeClient(lambda m, c, cfg: "{}"), clock=lambda: 1000.0)
        sec_text = "Aura na enxaqueca: sintomas visuais positivos e negativos durando 5 a 60 minutos. " * 15  # ~1230 chars

        with (
            patch.dict("sys.modules", {"httpx": MagicMock(post=fake_post)}),
            patch.object(ar, "get_openrouter_config", return_value={"api_key": "sk-or-test", "model": "anthropic/claude-haiku-5.5", "fallback_model": "openai/gpt-6-luna"}),
        ):
            out = generate_notion_section("Cefaleias", section_title="Aura", section_text=sec_text, section_index=2, total_sections=5, keys=["k1_xxxx"], router=r)

        self.assertEqual(len(call_max_tokens), 3)
        self.assertLess(call_max_tokens[0], 8192)
        self.assertEqual(call_max_tokens[1], 8192)
        self.assertEqual(call_max_tokens[2], 8192)
        self.assertIn("A resposta anterior omitiu conteúdo da fonte", prompts_seen[2])
        self.assertEqual(out["dados"]["section_title"], "Aura e Dor na Enxaqueca")
        self.assertGreaterEqual(len(out["dados"]["blocos"]), 2)

    def test_triage_notion_images_covers_up_to_16_and_retries_transient_failure(self) -> None:
        from unittest.mock import MagicMock
        from backend.core.workflows import triage_notion_images

        media = [
            {"ref": f"IMG_{i}", "kind": "external", "url": f"https://example.com/q{i}.png", "caption": ""}
            for i in range(1, 13)
        ]
        md = "\n\n".join(f"Bloco {i}: [[IMG_{i}]]" for i in range(1, 13))

        attempts_by_ref: dict[str, int] = {}

        def fake_download(url: str, timeout_s: float) -> tuple[bytes, str]:
            return url.encode("utf-8"), "image/png"

        def fake_generate_json(contents, **kwargs):
            part = contents[0]
            raw = getattr(part, "data", None) or (part.get("data") if isinstance(part, dict) else b"")
            url_txt = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            ref_num = url_txt.split("/q")[-1].split(".")[0]
            attempts_by_ref[ref_num] = attempts_by_ref.get(ref_num, 0) + 1
            if ref_num == "1" and attempts_by_ref[ref_num] == 1:
                raise TimeoutError("429/timeout transitório na Questão 1")
            return (
                {
                    "tipo": "TEXTO_TABELA_QUESTAO",
                    "conteudo_extraido": f"Questão {ref_num}: Enunciado completo com alternativas a) b) c) d) e).",
                },
                MagicMock(),
            )

        fake_router = MagicMock()
        fake_router.generate_json.side_effect = fake_generate_json

        res = triage_notion_images(md, media, keys=["k1", "k2"], download_fn=fake_download, router=fake_router)
        self.assertEqual(res["media"], [])
        self.assertEqual(attempts_by_ref["1"], 2)
        for i in range(1, 13):
            self.assertNotIn(f"[[IMG_{i}]]", res["markdown"])
            self.assertIn(f"Questão {i}: Enunciado completo", res["markdown"])

    def test_polish_preserves_and_counts_correcoes_tecnicas(self) -> None:
        from unittest.mock import MagicMock
        from backend.core.workflows import polish_and_audit_notion_doc

        doc = {
            "titulo": "Cefaleias",
            "blocos": [
                {"tipo": "toc"},
                {"tipo": "h1", "texto": "Sinais de alarme"},
                {"tipo": "paragraph", "texto": "Ruptura de aneurisma intracraniano e meningites virais e bacterianas."},
                {
                    "tipo": "callout",
                    "titulo": "Correções técnicas aplicadas à fonte",
                    "cor": "gray_background",
                    "icone": "📝",
                    "itens": [
                        "Corrigido 'aneurisma de carótida' para aneurisma intracraniano / dissecção de carótida.",
                        "Corrigida grafia de 'Náuseas, Vômicos' para 'Náuseas, vômitos' e 'Meningitis' para 'Meningites'.",
                    ],
                },
            ],
        }
        fake_router = MagicMock()
        # Simula LLM devolvendo correcoes_tecnicas vazio mesmo com erratas existentes
        fake_router.generate_json.return_value = (
            {
                "titulo_final": "Cefaleias",
                "sintese_rapida": ["**HSA:** **Cefaleia em trovoada** exige **TC sem contraste**."],
                "correcoes_tecnicas": [],
            },
            MagicMock(provider="openrouter", model_used="claude-haiku-5.5", elapsed_s=1.0, fallback_used=False, attempts=[]),
        )
        out = polish_and_audit_notion_doc(doc, router=fake_router)
        self.assertEqual(out["dados"]["audit"]["correcoes"], 2)
        errata_callouts = [
            b
            for b in out["dados"]["doc"]["blocos"]
            if b.get("tipo") == "callout" and "correções técnicas" in str(b.get("titulo", "")).lower()
        ]
        self.assertEqual(len(errata_callouts), 1)
        self.assertEqual(len(errata_callouts[0]["itens"]), 2)

    def test_deterministic_car3_visual_pollution_cleaner(self) -> None:
        from backend.core.workflows import _merge_two_titles, sanitize_car3_doc

        self.assertEqual(_merge_two_titles("Visão Geral", "1. Abortivo"), "Visão Geral")
        self.assertEqual(_merge_two_titles("Cefaleia em Salvas", "TTO.: 1. Abortivo"), "Cefaleia em Salvas")

        dirty_doc = {
            "titulo": "CEFALEIAS NA HSA E HII",
            "blocos": [
                {"tipo": "toc"},
                {"tipo": "h1", "texto": "Visão Geral · 1. Abortivo"},
                {"tipo": "h2", "texto": "TRATAMENTO ABORTIVO COM AINES NA HSA E ICHD-3"},
                {"tipo": "h3", "texto": "### 1"},  # heading vazio/número solto -> remover
                {"tipo": "paragraph", "texto": "AINEs e triptanos na crise aguda."},
                {"tipo": "h2", "texto": "EPIDEMIOLOGIA SEM CONTEÚDO"},  # sem conteúdo antes do próximo H2 -> remover
                {"tipo": "h2", "texto": "1. Definição"},
                {"tipo": "paragraph", "texto": "Cefaleia primária prevalente."},
                {"tipo": "h2", "texto": "2. Quadro clínico"},
                {"tipo": "paragraph", "texto": "Dor pulsátil unilateral."},
                {"tipo": "h2", "texto": "1. Abortivo"},  # numeração reiniciada -> remover prefixos numéricos quebrados
                {"tipo": "paragraph", "texto": "Sumatriptano e AINEs."},
                {
                    "tipo": "callout",
                    "titulo": "ATENÇÃO CLÍNICA",
                    "cor": "yellow_background",
                    "itens": [
                        "Alerta terapêutico fundamental para provas de residência médica.",
                        "Evitar triptanos na doença arterial coronariana.",
                    ],
                },
                {
                    "tipo": "callout",
                    "titulo": "Clichê Puro",
                    "cor": "yellow_background",
                    "texto": "Tratamento agudo e preventivo obrigatório.",
                },
            ],
        }

        cleaned = sanitize_car3_doc(dirty_doc)
        self.assertEqual(cleaned["titulo"], "Cefaleias na HSA e HII")
        blocos = cleaned["blocos"]
        headings = [b["texto"] for b in blocos if b.get("tipo") in ("h1", "h2", "h3")]

        self.assertIn("Visão Geral", headings)
        self.assertNotIn("Visão Geral · 1. Abortivo", headings)
        self.assertIn("Tratamento abortivo com AINEs na HSA e ICHD-3", headings)
        self.assertFalse(any(h in ("1", "### 1") for h in headings), headings)
        self.assertFalse(any("Epidemiologia" in h for h in headings), headings)
        # Numeração reiniciada removida de H2
        self.assertIn("Definição", headings)
        self.assertIn("Quadro clínico", headings)
        self.assertIn("Abortivo", headings)
        self.assertFalse(any(h.startswith(("1. ", "2. ")) for h in headings), headings)

        # Clichês removidos
        callouts = [b for b in blocos if b.get("tipo") == "callout"]
        self.assertEqual(len(callouts), 1)
        self.assertEqual(callouts[0]["titulo"], "Atenção clínica")
        self.assertEqual(callouts[0]["itens"], ["Evitar triptanos na doença arterial coronariana."])


class TestV4PedagogyAndStudyModes(unittest.TestCase):
    def test_rapid_card_limits_explanations_and_differential_table(self) -> None:
        from backend.core.workflows import render_v4_card

        spec = {
            "frente": {"tipo": "badge", "badge": "CONDUTA", "pergunta": "Qual conduta?", "destaque": "conduta"},
            "modulos": [
                {"tipo": "resposta", "titulo": "Resposta direta", "itens": ["Opção A com detalhe", "Opção B com detalhe", "Opção C com detalhe", "Excesso"]},
                {
                    "tipo": "tabela",
                    "colunas": ["Achado", "Opção", "Indicação", "Excesso"],
                    "linhas": [["A", "A1", "A2", "A3"], ["B", "B1", "B2", "B3"], ["C", "C1", "C2", "C3"]],
                },
                {"tipo": "comparacao", "esquerda": {"titulo": "X"}, "direita": {"titulo": "Y"}},
            ],
            "logica_mecanismo": "Explicação concorrente que deve ser omitida.",
            "explicacao_base": ["Não deve ser visível."],
        }

        card = render_v4_card(spec, study_mode="rapida")
        self.assertIn("Resposta direta", card["verso"])
        self.assertNotIn("A3", card["verso"])
        self.assertNotIn("B3", card["verso"])
        self.assertNotIn("C1", card["verso"])
        self.assertNotIn("Explicação concorrente", card["verso"])
        self.assertNotIn("Não deve ser visível", card["verso"])
        self.assertNotIn("CONDUTA", card["verso"])

    def test_render_v4_card_pedagogy_blocks_and_legacy_compat(self) -> None:
        from backend.core.workflows import render_v4_card

        legacy_spec = {
            "frente": {
                "tipo": "badge",
                "badge": "CONDUTA",
                "pergunta": "Qual a cirurgia na pancreatite crônica com ducto > 7 mm?",
                "destaque": "ducto > 7 mm",
            },
            "modulos": [
                {"tipo": "resposta", "titulo": "Puestow (partington-rochelle)", "itens": ["Drenagem longitudinal"]},
                {"tipo": "pegadinha", "resumo": "Não resseca cabeça pancreática."},
            ],
            "rodape": "Cirurgia / Pâncreas",
            "tags": ["Cirurgia::Pancreas"],
        }
        legacy_direct = compile_v4_card(legacy_spec)
        legacy_rendered = render_v4_card(legacy_spec)
        self.assertEqual(legacy_rendered["frente"], legacy_direct["frente"])
        self.assertEqual(legacy_rendered["verso"], legacy_direct["verso"])
        self.assertEqual(legacy_rendered["violations"], [])

        enriched_spec = {
            **legacy_spec,
            "trilha_contexto": "Pancreatite Crônica › Dor refratária › Cirurgia",
            "logica_mecanismo": "Ducto > 7 mm = dor por hipertensão ductal; Puestow abre o ducto ao comprido e costura o jejuno para descomprimir sem ressecar.",
            "explicacao_base": [
                "Algoritmo: 1º analgesia/enzimas → se dor refratária e ducto dilatado, drenar.",
                "Puestow = drenagem pura (poupa parênquima). Frey = escava cabeça + drena.",
                "Macete: Puestow = 'P' de 'Pipe' (cano aberto ao comprido).",
            ],
        }

        rapida_card = render_v4_card(enriched_spec, study_mode="rapida")
        self.assertEqual(rapida_card["violations"], [])
        self.assertIn("Pancreatite Crônica › Dor refratária › Cirurgia", rapida_card["frente"])
        self.assertLess(rapida_card["frente"].index("Pancreatite Crônica"), rapida_card["frente"].index("CONDUTA"))
        self.assertIn("💡 A LÓGICA", rapida_card["verso"])
        self.assertLess(rapida_card["verso"].index("Puestow"), rapida_card["verso"].index("💡 A LÓGICA"))
        self.assertLess(rapida_card["verso"].index("💡 A LÓGICA"), rapida_card["verso"].index("PEGADINHA DE PROVA"))
        self.assertNotIn("<details", rapida_card["verso"])

        estrategica_card = render_v4_card(enriched_spec, study_mode="estrategica")
        self.assertEqual(estrategica_card["violations"], [])
        self.assertIn("<details ", estrategica_card["verso"])
        self.assertNotIn("<details open", estrategica_card["verso"])
        self.assertIn("Macete: Puestow", estrategica_card["verso"])

        exp = export_v4_plaintext_strict([legacy_rendered, rapida_card, estrategica_card])
        self.assertEqual(exp["exported"], 3)
        self.assertEqual(exp["blocked"], [])

    def test_generate_and_optimize_v4_study_mode_prompts_and_gemini_first(self) -> None:
        from unittest.mock import patch
        from backend.core import ai_router as ar
        from backend.core.workflows import generate_v4_cards, optimize_v4_card

        seen_prompts: list[str] = []
        seen_sys: list[str] = []
        seen_gemini_models: list[str] = []

        sample_reply = json.dumps(
            {
                "cards": [
                    {
                        "trilha_contexto": "Pancreatite Crônica › Visão Geral › Algoritmo",
                        "frente": {
                            "tipo": "badge",
                            "badge": "MAPA GERAL",
                            "pergunta": "Qual a lógica de escolha cirúrgica na pancreatite crônica?",
                            "destaque": "escolha cirúrgica",
                        },
                        "modulos": [
                            {
                                "tipo": "resposta",
                                "titulo": "Guiada pelo calibre ductal e massa cefálica",
                                "itens": ["Ducto > 7 mm sem massa: Puestow", "Ducto > 7 mm + massa cefálica: Frey/Beger"],
                            },
                            {
                                "tipo": "tabela",
                                "colunas": ["Técnica", "O que faz", "Indicação"],
                                "linhas": [
                                    ["Puestow", "Abre ducto e anastomosa jejuno", "Ducto > 7 mm sem massa"],
                                    ["Frey", "Escava cabeça + drena ducto", "Ducto > 7 mm + massa"],
                                    ["Whipple", "Duodenopancreatectomia", "Suspeita de neoplasia"],
                                ],
                            },
                        ],
                        "logica_mecanismo": "Dor nasce da hipertensão ductal ou inflamação na cabeça; escolhe-se drenar, escavar ou ressecar.",
                        "explicacao_base": [
                            "Entra após falha clínica (analgesia e enzimas).",
                            "Macete: Puestow = Pipe aberto, Frey = Fatiar cabeça por dentro + drenar.",
                        ],
                        "rodape": "Cirurgia / Pâncreas",
                        "tags": ["Cirurgia::Pancreas"],
                    }
                ]
            }
        )

        def handler(model, contents, cfg):
            seen_gemini_models.append(model)
            seen_prompts.append(str(contents))
            sys_txt = cfg.get("system_instruction", "") if isinstance(cfg, dict) else getattr(cfg, "system_instruction", "")
            seen_sys.append(str(sys_txt))
            return sample_reply

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        with (
            patch.object(ar, "get_openrouter_config", return_value={"api_key": "or-key", "model": "m1", "fallback_model": "m2"}),
            patch.object(ar, "_call_openrouter", side_effect=AssertionError("Anki deve manter Gemini-first (fast=False)")),
        ):
            gen_rapida = generate_v4_cards("Pancreatite crônica", qtd=4, keys=["k1_xxxx"], router=r)
            gen_est = generate_v4_cards("Pancreatite crônica", qtd=4, study_mode="estrategica", keys=["k1_xxxx"], router=r)
            opt_est = optimize_v4_card(
                {"frente": "Cirurgia na pancreatite crônica?", "verso": "Puestow se ducto > 7 mm", "tags": ["Cirurgia"]},
                study_mode="estrategica",
                keys=["k1_xxxx"],
                router=r,
            )

        self.assertEqual(len(seen_gemini_models), 3)
        self.assertEqual(seen_gemini_models[0], ar.MODEL_CASCADE[0])
        self.assertIn("resposta direta", seen_sys[0])
        self.assertIn("sem texto fora do JSON", seen_sys[0])
        self.assertIn("REVISÃO RÁPIDA", seen_prompts[0])
        self.assertNotIn("<details", gen_rapida["dados"]["cards"][0]["verso"])
        self.assertNotIn("A LÓGICA", gen_rapida["dados"]["cards"][0]["verso"])

        self.assertIn("ESCADA ESTRATÉGICA", seen_prompts[1])
        self.assertIn("ZERO DOMÍNIO", seen_prompts[1])
        self.assertIn("<details ", gen_est["dados"]["cards"][0]["verso"])
        self.assertNotIn("<details open", gen_est["dados"]["cards"][0]["verso"])
        self.assertNotIn("A LÓGICA", gen_est["dados"]["cards"][0]["verso"])

        self.assertIn("ZERO DOMÍNIO", seen_prompts[2])
        self.assertIn("<details ", opt_est["dados"]["card"]["verso"])
        self.assertNotIn("<details open", opt_est["dados"]["card"]["verso"])

    def test_anki_routes_accept_optional_study_mode_and_legacy_payloads(self) -> None:
        import asyncio
        from unittest.mock import AsyncMock, MagicMock, patch
        from backend.main import (
            AnkiEditSpecBody,
            AnkiGenerateBody,
            AnkiOptimizeBody,
            anki_edit_spec,
            anki_generate,
            anki_generate_question,
            anki_optimize,
            app,
        )

        # Verifica registro das rotas no FastAPI
        route_paths = {getattr(r, "path", "") for r in app.routes}
        for ep in ("/api/anki/generate", "/api/anki/generate-question", "/api/anki/optimize", "/api/anki/edit-spec"):
            self.assertIn(ep, route_paths)

        fake_card = {
            "frente": "<div>Pergunta</div>",
            "verso": "<div>Resposta</div>",
            "tags": ["Go::Obstetricia"],
            "violations": [],
            "avisos": [],
        }
        fake_env = {
            "dados": {"cards": [fake_card]},
            "avisos": [],
            "perguntas_pendentes": [],
            "aguardando_respostas": False,
            "telemetria": {"model": "gemini-3.8-flash", "key_index": 1, "ttft_s": 0.1, "total_s": 0.2, "failovers": 0},
        }
        fake_card_env = {**fake_env, "dados": {"card": fake_card}}
        fake_q_env = {**fake_env, "dados": {"gabarito_identificado": "A", "raciocinio_curto": "Ok", "cards": [fake_card]}}

        with (
            patch("backend.main.generate_v4_cards", return_value=fake_env) as gen_mock,
            patch("backend.main.generate_v4_from_question_image", return_value=fake_q_env) as q_mock,
            patch("backend.main.optimize_v4_card", return_value=fake_card_env) as opt_mock,
            patch("backend.main.edit_v4_card_spec", return_value=fake_card_env) as edit_mock,
        ):
            gen_legacy = AnkiGenerateBody.model_validate({"source_text": "Tema", "qtd": 3})
            self.assertEqual(gen_legacy.study_mode, "rapida")
            self.assertEqual(anki_generate(gen_legacy)["dados"]["cards"], [fake_card])
            self.assertEqual(gen_mock.call_args.kwargs["study_mode"], "rapida")

            gen_est = AnkiGenerateBody.model_validate({"source_text": "Tema", "qtd": 3, "study_mode": "estrategica"})
            anki_generate(gen_est)
            self.assertEqual(gen_mock.call_args.kwargs["study_mode"], "estrategica")

            opt_legacy = AnkiOptimizeBody.model_validate({"card": {"frente": "F", "verso": "V"}})
            self.assertEqual(opt_legacy.study_mode, "rapida")
            anki_optimize(opt_legacy)
            self.assertEqual(opt_mock.call_args.kwargs["study_mode"], "rapida")

            opt_est = AnkiOptimizeBody.model_validate({"card": {"frente": "F", "verso": "V"}, "study_mode": "estrategica"})
            anki_optimize(opt_est)
            self.assertEqual(opt_mock.call_args.kwargs["study_mode"], "estrategica")

            edit_legacy = AnkiEditSpecBody.model_validate({"card": {"frente": "F", "verso": "V"}, "instruction": "Ajustar"})
            self.assertEqual(edit_legacy.study_mode, "rapida")
            anki_edit_spec(edit_legacy)
            self.assertEqual(edit_mock.call_args.kwargs["study_mode"], "rapida")

            edit_est = AnkiEditSpecBody.model_validate({"card": {"frente": "F", "verso": "V"}, "instruction": "Ajustar", "study_mode": "estrategica"})
            anki_edit_spec(edit_est)
            self.assertEqual(edit_mock.call_args.kwargs["study_mode"], "estrategica")

            import inspect

            sig_q = inspect.signature(anki_generate_question)
            self.assertEqual(sig_q.parameters["study_mode"].default.default, "rapida")

            fake_upload = MagicMock()
            fake_upload.filename = "q.png"
            fake_upload.read = AsyncMock(return_value=b"pngbytes")
            res_q = asyncio.run(
                anki_generate_question(
                    image=fake_upload,
                    gabarito_informado="",
                    foco_usuario="",
                    qtd=3,
                    default_tag="",
                    study_mode="estrategica",
                    respostas_json="{}",
                    forcar_continuar=False,
                    x_gemini_keys="",
                )
            )
            self.assertEqual(res_q["dados"]["gabarito_identificado"], "A")
            self.assertEqual(q_mock.call_args.kwargs["study_mode"], "estrategica")


class TestUnifiedV4AndCacheFixes(unittest.TestCase):
    def test_gemini_circuit_breaker_quarantines_after_two_failures_and_resets(self) -> None:
        from backend.core.ai_router import (
            MODEL_CASCADE,
            reset_gemini_circuit_breaker,
            resolve_thinking_level,
        )

        self.assertEqual(resolve_thinking_level("gemini-3.8-flash"), "LOW")
        self.assertEqual(resolve_thinking_level("gemini-4-hydrogen"), "LOW")
        self.assertEqual(resolve_thinking_level("gemini-3.5-flash-lite"), "MINIMAL")

        calls: list[tuple[str, str]] = []
        now = 1000.0

        def make_client(api_key: str, timeout_s: float):
            class _M:
                def generate_content(self, *, model, contents, config):
                    calls.append((api_key, model))
                    if api_key == "key_1" and model == MODEL_CASCADE[0]:
                        raise RuntimeError("503 UNAVAILABLE")
                    return _FakeResp("ok")

            return type("C", (), {"models": _M()})()

        r = AIRouter(client_factory=make_client, clock=lambda: now)
        # 1ª chamada: key_1 falha (1/2) -> key_2 atende no mesmo modelo
        res1 = r.generate("p1", keys=["key_1", "key_2"], use_openrouter=False)
        self.assertEqual(res1.text, "ok")
        self.assertIn(("key_1", MODEL_CASCADE[0]), calls)

        # 2ª chamada: key_1 falha (2/2 -> quarentena 90s) -> key_2 atende
        calls.clear()
        r._rr_cursor = 0
        res2 = r.generate("p2", keys=["key_1", "key_2"], use_openrouter=False)
        self.assertEqual(res2.text, "ok")
        self.assertIn(("key_1", MODEL_CASCADE[0]), calls)

        # 3ª chamada: dentro dos 90s, (key_1, MODEL_CASCADE[0]) é pulado em 0ms sem invocação
        calls.clear()
        r._rr_cursor = 0
        res3 = r.generate("p3", keys=["key_1", "key_2"], use_openrouter=False)
        self.assertEqual(res3.text, "ok")
        self.assertNotIn(("key_1", MODEL_CASCADE[0]), calls)
        self.assertIn(("key_2", MODEL_CASCADE[0]), calls)

        # reset_gemini_circuit_breaker(r) limpa estado
        reset_gemini_circuit_breaker(r)
        calls.clear()
        r._rr_cursor = 0
        r.generate("p4", keys=["key_1", "key_2"], use_openrouter=False)
        self.assertIn(("key_1", MODEL_CASCADE[0]), calls)

    def test_v4_fast_failover_static_system_truncation_retry_and_no_word_cut(self) -> None:
        from unittest.mock import patch
        from backend.core.ai_router import AIResponse
        from backend.core.workflows import edit_v4_card_spec, optimize_v4_card

        recorded_kwargs: list[dict] = []
        long_pegadinha = (
            "Na colecistite aguda litiásica com crise biliar anterior, a ultrassonografia mostra "
            "espessamento de parede vesicular (> 4 mm), líquido pericolecístico e sinal de Murphy "
            "ultrassonográfico positivo sem necessidade de aguardar tomografia."
        )
        full_card_json = {
            "cards": [
                {
                    "frente": {"tipo": "badge", "badge": "CONDUTA", "pergunta": "Conduta na colecistite aguda?", "destaque": "colecistite aguda"},
                    "modulos": [
                        {"tipo": "resposta", "titulo": "Colecistectomia videolaparoscópica precoce", "itens": ["ATB + hidratação", "Cirurgia em até 72h"]},
                        {"tipo": "pegadinha", "resumo": long_pegadinha},
                    ],
                    "rodape": "Cirurgia / Vias Biliares",
                }
            ]
        }

        call_num = 0

        def fake_gen_json(prompt, **kwargs):
            nonlocal call_num
            call_num += 1
            recorded_kwargs.append({"prompt": prompt, **kwargs})
            if call_num == 1:
                return full_card_json, AIResponse(
                    text='{"cards":[{"frente":"x","modulos":[{"tipo":"resposta","titulo":"y"}]}]}',
                    model="anthropic/claude-haiku-5.5",
                    key_index=0,
                    ttft_s=0.2,
                    total_s=0.4,
                    finish_reason="length",
                    provider="openrouter",
                    fallback_used=True,
                )
            return full_card_json, AIResponse(
                text=json.dumps(full_card_json),
                model="gemini-3.8-flash",
                key_index=1,
                ttft_s=0.1,
                total_s=0.2,
                finish_reason="STOP",
            )

        r = AIRouter(clock=lambda: 1000.0)
        with patch.object(r, "generate_json", side_effect=fake_gen_json):
            out1 = optimize_v4_card(
                {"frente": "Colecistite aguda?", "verso": "Colecistectomia"},
                instrucao_extra="detalhar sinais ultrassonográficos",
                keys=["k1_xxxx"],
                router=r,
            )
            out2 = edit_v4_card_spec(
                out1["dados"]["card"],
                instruction="adicionar critério de Tokyo III",
                keys=["k1_xxxx"],
                router=r,
            )

        # Chamada 1 (inicial) + Chamada 2 (retry 4096 por finish_reason='length') + Chamada 3 (edit_v4_card_spec)
        self.assertEqual(len(recorded_kwargs), 3)
        self.assertEqual(recorded_kwargs[0]["reasoning_effort"], "low")
        self.assertLessEqual(recorded_kwargs[0]["gemini_budget_s"], 10.0)
        self.assertGreaterEqual(recorded_kwargs[0]["openrouter_max_tokens"], 2400)
        self.assertEqual(recorded_kwargs[1]["openrouter_max_tokens"], 4096)
        self.assertEqual(recorded_kwargs[2]["reasoning_effort"], "low")
        self.assertLessEqual(recorded_kwargs[2]["gemini_budget_s"], 10.0)
        self.assertGreaterEqual(recorded_kwargs[2]["openrouter_max_tokens"], 2400)

        # Prefixo system 100% estático e >= 1024 chars para OpenRouter prompt caching
        self.assertEqual(recorded_kwargs[0]["system_instruction"], recorded_kwargs[2]["system_instruction"])
        self.assertGreaterEqual(len(recorded_kwargs[0]["system_instruction"]), 1024)

        # Pegadinha longa preservada integralmente sem corte no meio da palavra
        self.assertIn("crise biliar anterior", out1["dados"]["card"]["verso"])
        self.assertIn("aguardar tomografia.", out1["dados"]["card"]["verso"])

    def test_v4_html_table_css_and_inline_tag_punctuation_cleanup(self) -> None:
        from backend.core.workflows import _polish_v4_html, render_v4_card

        card = render_v4_card(
            {
                "frente": {
                    "tipo": "badge",
                    "badge": "OBSTETRÍCIA",
                    "pergunta": "Conduta na gestação com 35 semanas , quando indicar?",
                    "destaque": "35 semanas",
                },
                "modulos": [
                    {"tipo": "resposta", "titulo": "Avaliar vitalidade fetal"},
                    {
                        "tipo": "tabela",
                        "colunas": ["Trimestre", "Gestação"],
                        "linhas": [["1º trimestre", "CCN"], ["3º trimestre", "Perfil biofísico"]],
                    },
                ],
                "rodape": "GO / Obstetrícia",
            }
        )
        self.assertIn("35 semanas</span>,", card["frente"])
        self.assertNotIn("35 semanas</span> ,", card["frente"])
        self.assertNotIn("word-break: break-all", card["verso"])
        self.assertNotIn("word-break:break-all", card["verso"])
        self.assertNotIn("overflow-wrap: anywhere", card["verso"])
        self.assertNotIn("overflow-wrap:anywhere", card["verso"])
        self.assertIn("word-break:normal", card["verso"])
        self.assertIn("overflow-wrap:break-word", card["verso"])
        self.assertIn("hyphens:none", card["verso"])
        self.assertIn("table-layout:auto", card["verso"])
        self.assertIn("overflow-x:auto;", card["verso"])

        # Também limpa tags inline seguidas de pontuação solta diretamente
        cleaned = _polish_v4_html(
            '<span style="color:red">35 semanas</span> , <strong>alta</strong> . <code>pH &lt; 7,2</code> :'
            '<table style="width:100%"><tr><td style="word-break: break-all; overflow-wrap: anywhere;">gestação</td></tr></table>'
        )
        self.assertIn("35 semanas</span>,", cleaned)
        self.assertIn("alta</strong>.", cleaned)
        self.assertIn("7,2</code>:", cleaned)
        self.assertNotIn("break-all", cleaned)
        self.assertNotIn("anywhere", cleaned)
        self.assertIn("overflow-x:auto;", cleaned)

    def test_sha256_cache_for_car3_section_and_image_triage(self) -> None:
        from unittest.mock import patch
        from backend.core import ai_router as ar
        from backend.core.workflows import (
            aggregate_batch_telemetry,
            clear_ai_result_cache,
            generate_notion_section,
            triage_notion_images,
        )

        clear_ai_result_cache()
        ai_calls: list[str] = []

        def handler(model, contents, cfg):
            ai_calls.append(model)
            txt = str(contents)
            if "Classifique esta imagem" in txt:
                return json.dumps({"tipo": "TEXTO_TABELA_QUESTAO", "conteudo_extraido": "| Item | Valor |\n| --- | --- |\n| TSH | 12 |"})
            return json.dumps(
                {
                    "titulo_secao": "Tireoide",
                    "blocos": [
                        {"tipo": "h1", "texto": "Tireoide"},
                        {"tipo": "paragraph", "texto": "Hipotireoidismo primário: TSH elevado e T4L baixo na avaliação inicial; iniciar levotiroxina em jejum pela manhã e reavaliar em 6 a 8 semanas com ajuste na gestação."},
                        {"tipo": "callout", "cor": "blue_background", "icone": "📌", "titulo": "Corte", "itens": ["TSH ≥ 10 mUI/L: tratar mesmo assintomático com levotiroxina em jejum."]},
                    ],
                    "correcoes_tecnicas": [],
                }
            )

        r = AIRouter(client_factory=lambda k, t: _FakeClient(handler), clock=lambda: 1000.0)
        sec_txt = "Hipotireoidismo primário: TSH elevado e T4L baixo. Tratar se TSH >= 10 mUI/L com levotiroxina em jejum. " * 4

        with patch.object(ar, "get_openrouter_config", return_value={"api_key": "", "model": "", "fallback_model": ""}):
            # 1) Primeira chamada CAR 3 -> chama IA
            s1 = generate_notion_section(
                "Tireoide",
                section_title="Tireoide",
                section_text=sec_txt,
                section_index=1,
                total_sections=2,
                instrucao_usuario="foco em gestantes",
                keys=["k1_xxxx"],
                router=r,
            )
            self.assertEqual(len(ai_calls), 1)
            self.assertTrue(s1["dados"]["blocos"])

            # 2) Segunda chamada idêntica -> cache hit com 0 chamadas de IA e cost_usd == 0.0
            s2 = generate_notion_section(
                "Tireoide",
                section_title="Tireoide",
                section_text=sec_txt,
                section_index=1,
                total_sections=2,
                instrucao_usuario="foco em gestantes",
                keys=["k1_xxxx"],
                router=r,
            )
            self.assertEqual(len(ai_calls), 1)
            self.assertEqual(s2["cost_usd"], 0.0)
            self.assertTrue(s2.get("cache_hit"))
            agg = aggregate_batch_telemetry([s1["telemetria"], s2["telemetria"]])
            self.assertIn("Cache", agg["summary"])

            # 3) Alterar instrução -> nova chave SHA-256 -> chama IA normalmente
            generate_notion_section(
                "Tireoide",
                section_title="Tireoide",
                section_text=sec_txt,
                section_index=1,
                total_sections=2,
                instrucao_usuario="foco em idosos",
                keys=["k1_xxxx"],
                router=r,
            )
            self.assertEqual(len(ai_calls), 2)

            # 4) Triagem/OCR de imagens -> 2ª chamada com mesmos bytes retorna do cache com 0 chamadas de IA
            ai_calls.clear()
            media = [{"ref": "IMG_1", "kind": "external", "url": "https://example.com/q1.png", "caption": ""}]
            t1 = triage_notion_images(
                "Texto [[IMG_1]]",
                media,
                keys=["k1_xxxx"],
                download_fn=lambda url, t: (b"same-image-bytes", "image/png"),
                router=r,
            )
            self.assertEqual(len(ai_calls), 1)
            self.assertTrue(t1["triage"][0]["replaced"])

            t2 = triage_notion_images(
                "Texto [[IMG_1]]",
                media,
                keys=["k1_xxxx"],
                download_fn=lambda url, t: (b"same-image-bytes", "image/png"),
                router=r,
            )
            self.assertEqual(len(ai_calls), 1)
            self.assertTrue(t2["triage"][0]["replaced"])
            self.assertEqual(t2["markdown"], t1["markdown"])

        clear_ai_result_cache()


class TestLiveDraftsSSEHub(unittest.TestCase):
    def test_hub_subscribe_publish_unsubscribe(self) -> None:
        import asyncio
        from backend.main import _LiveDraftsHub

        async def _run() -> None:
            hub = _LiveDraftsHub()
            loop = asyncio.get_running_loop()
            q = hub.subscribe(loop)
            hub.publish({"type": "draft_updated", "device_id": "dev-1", "draft": {"id": "d1", "titulo": "Teste"}})
            await asyncio.sleep(0)
            msg = q.get_nowait()
            data = json.loads(msg)
            self.assertEqual(data["type"], "draft_updated")
            self.assertEqual(data["device_id"], "dev-1")
            self.assertEqual(data["draft"]["id"], "d1")
            hub.unsubscribe(loop, q)
            hub.publish({"type": "draft_deleted", "device_id": "dev-1", "id": "d1"})
            await asyncio.sleep(0)
            self.assertTrue(q.empty())

        asyncio.run(_run())


class TestCostShieldAndTelemetry(unittest.TestCase):
    def test_card_media_wrappers_are_preserved_for_ai_edits(self) -> None:
        from backend.core.workflows import _extract_preserved_card_images

        first = '<div class="card-media"><img src="https://cdn.example/a.png" alt="RX" loading="lazy" /></div>'
        second = '<div class="card-media"><img src="https://cdn.example/b.png" alt="ECG" loading="lazy" /></div>'
        standalone = '<img src="https://cdn.example/c.png" alt="TC" loading="lazy" />'
        preserved = _extract_preserved_card_images(f"{first}{second}{standalone}")

        self.assertEqual(preserved[:2], [first, second])
        self.assertEqual(preserved[2], standalone)

    def test_strip_and_restore_heavy_media_for_ai(self) -> None:
        from backend.core.workflows import restore_heavy_media, strip_heavy_media_for_ai

        b64 = "data:image/png;base64," + ("A" * 500)
        src = f"Texto antes\n\n![Slide 1]({b64})\n\nTexto depois"
        cleaned, media_map = strip_heavy_media_for_ai(src)
        self.assertIn("[[IMG_1]]", cleaned)
        self.assertNotIn("base64,", cleaned)
        self.assertEqual(len(media_map), 1)
        restored = restore_heavy_media(cleaned, media_map)
        self.assertEqual(restored, src)

    def test_ai_router_central_base64_guard_marks_base64_stripped(self) -> None:
        from backend.core.ai_router import AIRouter, AIResponse

        r = AIRouter()
        captured: dict[str, str] = {}

        def _fake_gemini(contents, **kwargs):
            captured["contents"] = str(contents)
            captured["system"] = str(kwargs.get("system_instruction") or "")
            return AIResponse(text="ok", model="gemini-3.8-flash", key_index=1, ttft_s=0.1, total_s=0.2)

        r._generate_gemini = _fake_gemini  # type: ignore[method-assign]
        b64 = "data:image/jpeg;base64," + ("B" * 260)
        resp = r.generate(f"Prompt com {b64}", system_instruction=f"Sys {b64}")
        self.assertTrue(resp.base64_stripped)
        self.assertIn("[IMAGEM_OMITIDA_BASE64]", captured["contents"])
        self.assertIn("[IMAGEM_OMITIDA_BASE64]", captured["system"])
        self.assertNotIn("BBBBBBBBBB", captured["contents"])

    def test_generate_notion_section_uses_gemini_first_by_default(self) -> None:
        from backend.core.ai_router import AIResponse
        from backend.core.workflows import clear_ai_result_cache, generate_notion_section

        clear_ai_result_cache()
        calls: list[dict[str, object]] = []

        class _FakeRouter:
            def generate_json(self, prompt, **kwargs):
                calls.append({"prefer_openrouter": kwargs.get("prefer_openrouter"), "fast": kwargs.get("fast")})
                payload = {
                    "section_title": "Cardiologia",
                    "blocos": [
                        {"tipo": "h2", "texto": "Cardiologia"},
                        {"tipo": "bullet", "texto": "Insuficiência cardíaca com fração de ejeção reduzida."},
                        {"tipo": "bullet", "texto": "IECA, betabloqueador, espironolactona e iSGLT2."},
                    ],
                    "correcoes_tecnicas": [],
                }
                return payload, AIResponse(
                    text="{}",
                    model="gemini-3.8-flash",
                    key_index=1,
                    ttft_s=0.1,
                    total_s=0.2,
                    provider="gemini",
                )

        res = generate_notion_section(
            "Cardiologia",
            section_title="ICFER",
            section_text="Insuficiência cardíaca com fração de ejeção reduzida: IECA, BB, espironolactona, iSGLT2.",
            router=_FakeRouter(),  # type: ignore[arg-type]
        )
        self.assertEqual(len(calls), 1)
        self.assertFalse(calls[0]["prefer_openrouter"])
        self.assertFalse(calls[0]["fast"])
        self.assertEqual(res["telemetria"]["provider"], "gemini")

    def test_classify_token_usage_levels(self) -> None:
        from backend.core.ai_router import classify_token_usage

        normal = classify_token_usage(1000, 500, 0.0, "gemini", "notion_generate_section")
        self.assertEqual(normal["alert_level"], "normal")
        self.assertEqual(normal["total_tokens"], 1500)

        atencao = classify_token_usage(10000, 3000, 0.002, "gemini", "notion_optimize")
        self.assertEqual(atencao["alert_level"], "atencao")

        atencao_esc = classify_token_usage(1000, 500, 0.001, "openrouter", "notion_optimize", escalated=True)
        self.assertEqual(atencao_esc["alert_level"], "atencao")

        alto = classify_token_usage(20000, 6000, 0.005, "gemini", "notion_polish")
        self.assertEqual(alto["alert_level"], "alto")

        alto_b64 = classify_token_usage(100, 50, 0.0, "gemini", "anki_generate", base64_stripped=True)
        self.assertEqual(alto_b64["alert_level"], "alto")


    def test_markdown_to_notion_blocks_side_image_column_list(self) -> None:
        from backend.core.notion_tools import markdown_to_notion_blocks

        md = (
            "Fratura incompleta pediátrica com cortical íntegra.\n\n"
            "![Fratura em galho verde|side:right](https://exemplo.com/rx.png)"
        )
        blocks = markdown_to_notion_blocks(md)
        self.assertEqual(len(blocks), 1)
        col_list = blocks[0]
        self.assertEqual(col_list["type"], "column_list")
        cols = col_list["column_list"]["children"]
        self.assertEqual(len(cols), 2)
        self.assertEqual(cols[0]["type"], "column")
        self.assertEqual(cols[1]["type"], "column")
        self.assertEqual(cols[0]["column"]["children"][0]["type"], "paragraph")
        img_blk = cols[1]["column"]["children"][0]
        self.assertEqual(img_blk["type"], "image")
        self.assertEqual(img_blk["image"]["external"]["url"], "https://exemplo.com/rx.png")
        self.assertEqual(img_blk["image"]["caption"][0]["text"]["content"], "Fratura em galho verde")

        md_data = "Texto mantido.\n\n![Local|side:left](data:image/png;base64,AAAA)"
        blocks_data = markdown_to_notion_blocks(md_data)
        self.assertEqual(len(blocks_data), 1)
        self.assertEqual(blocks_data[0]["type"], "paragraph")


if __name__ == "__main__":
    unittest.main(verbosity=2)




