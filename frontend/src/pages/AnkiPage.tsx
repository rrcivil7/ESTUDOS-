import { useEffect, useState } from "react";
import { AvisosBanner } from "../components/AvisosBanner";
import { FlashcardV4Compare, FlashcardV4Preview } from "../components/FlashcardV4Preview";
import { PerguntasCard } from "../components/PerguntasCard";
import { getAnkiDecks, pullDueTodayFromAnki, sendCardsToAnki, syncQueueWithAnki } from "../lib/ankiLocal";
import { api } from "../lib/api";
import type { AgendaCard, AnkiQueue, PerguntaPendente, V4Card } from "../lib/types";

type SubTab = "revisar" | "criar" | "reciclar" | "sync";
type CreateMode = "foto" | "texto" | "tema" | "pdf";

interface Props {
  dark: boolean;
  ankiUrl: string;
  aiMode: string;
  modelOverride: string | null;
  prefillText: string;
  prefillTag: string;
  onClearPrefill: () => void;
  onQueueChange: () => void;
}

function stripHtml(raw: string): string {
  return String(raw || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

export function AnkiPage({
  dark,
  ankiUrl,
  aiMode,
  modelOverride,
  prefillText,
  prefillTag,
  onClearPrefill,
  onQueueChange,
}: Props) {
  const [sub, setSub] = useState<SubTab>("revisar");
  const [cardDark, setCardDark] = useState(dark);
  const [avisos, setAvisos] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");
  const [busy, setBusy] = useState(false);

  // Revisar mobile
  const [agendaLoaded, setAgendaLoaded] = useState(false);
  const [agendaData, setAgendaData] = useState("");
  const [agendaCards, setAgendaCards] = useState<AgendaCard[]>([]);
  const [deckFilter, setDeckFilter] = useState("ALL");
  const [revPos, setRevPos] = useState(0);
  const [revealed, setRevealed] = useState(false);
  const [revOptInstr, setRevOptInstr] = useState("");
  const [revOptDraft, setRevOptDraft] = useState<V4Card | null>(null);
  const [revPerguntas, setRevPerguntas] = useState<PerguntaPendente[]>([]);

  // Criar V4
  const [createMode, setCreateMode] = useState<CreateMode>("foto");
  const [tagPadrao, setTagPadrao] = useState("");
  const [qtd, setQtd] = useState(3);
  const [qFile, setQFile] = useState<File | null>(null);
  const [qPreviewUrl, setQPreviewUrl] = useState("");
  const [qGab, setQGab] = useState("");
  const [qFoco, setQFoco] = useState("");
  const [qInfo, setQInfo] = useState<{ gab: string; raciocinio: string } | null>(null);
  const [qPerguntas, setQPerguntas] = useState<PerguntaPendente[]>([]);
  const [srcText, setSrcText] = useState("");
  const [temaText, setTemaText] = useState("");
  const [focoText, setFocoText] = useState("");
  const [pdfChunks, setPdfChunks] = useState<Array<{ index: number; title: string; text: string; chars: number }>>([]);
  const [pdfSelected, setPdfSelected] = useState<number[]>([]);
  const [genCards, setGenCards] = useState<V4Card[]>([]);
  const [editInputs, setEditInputs] = useState<Record<number, string>>({});
  const [deckDest, setDeckDest] = useState("Residência Médica");
  const [exportText, setExportText] = useState("");

  // Reciclar & Acervo
  const [acervoSummary, setAcervoSummary] = useState<{
    total: number;
    issue_counts: Record<string, number>;
  } | null>(null);
  const [recQuery, setRecQuery] = useState("");
  const [recFiltro, setRecFiltro] = useState("todos");
  const [recItems, setRecItems] = useState<Array<{ index: number; total_len: number; has_image: boolean; preview: string; card: V4Card }>>([]);
  const [recSelIdx, setRecSelIdx] = useState<number | null>(null);
  const [recObj, setRecObj] = useState("equilibrar");
  const [recInstr, setRecInstr] = useState("");
  const [recCand, setRecCand] = useState<V4Card | null>(null);
  const [recRefino, setRecRefino] = useState("");
  const [recPerguntas, setRecPerguntas] = useState<PerguntaPendente[]>([]);
  const [dups, setDups] = useState<Array<{ index_a: number; index_b: number; similarity: number; preview_a: string; preview_b: string }>>([]);

  // Sync
  const [queue, setQueue] = useState<AnkiQueue | null>(null);
  const [syncDeck, setSyncDeck] = useState("Residência Médica");
  const [localDecks, setLocalDecks] = useState<string[]>([]);
  const [pullDeck, setPullDeck] = useState("ALL");
  const [syncLogs, setSyncLogs] = useState<string[]>([]);

  useEffect(() => {
    setCardDark(dark);
  }, [dark]);

  useEffect(() => {
    if (prefillText) {
      setSrcText(prefillText);
      if (prefillTag) setTagPadrao(prefillTag);
      setCreateMode("texto");
      setQtd(6);
      setSub("criar");
      onClearPrefill();
    }
  }, [prefillText, prefillTag, onClearPrefill]);

  useEffect(() => {
    if (sub === "revisar" && !agendaLoaded) {
      api
        .getAgenda()
        .then((res) => {
          setAgendaData(res.agenda_data || "");
          setAgendaCards(res.cards || []);
          setAgendaLoaded(true);
        })
        .catch((e) => setError((e as Error).message));
    }
    if (sub === "sync") {
      api
        .getQueue(true)
        .then(setQueue)
        .catch((e) => setError((e as Error).message));
      getAnkiDecks(ankiUrl)
        .then(setLocalDecks)
        .catch(() => setLocalDecks([]));
    }
  }, [sub, agendaLoaded, ankiUrl]);

  const clearFeedback = () => {
    setError("");
    setOkMsg("");
  };

  // --- Revisar ---
  const decksInAgenda = Array.from(new Set(agendaCards.map((c) => c.deck || "").filter(Boolean))).sort();
  const filteredAgenda = agendaCards
    .map((card, origIdx) => ({ card, origIdx }))
    .filter((x) => deckFilter === "ALL" || x.card.deck === deckFilter);
  const curEntry = filteredAgenda.length ? filteredAgenda[revPos % filteredAgenda.length] : null;

  async function answerCurrent(ease: number) {
    if (!curEntry) return;
    clearFeedback();
    const { card } = curEntry;
    if (card.card_id) {
      try {
        await api.enqueueAnswer({
          card_id: card.card_id,
          ease,
          deck: card.deck || "",
          frente: stripHtml(card.frente).slice(0, 120),
        });
        onQueueChange();
      } catch (e) {
        setError((e as Error).message);
        return;
      }
    }
    setRevealed(false);
    setRevOptDraft(null);
    setRevPerguntas([]);
    setRevPos((p) => (filteredAgenda.length ? (p + 1) % filteredAgenda.length : 0));
  }

  async function runRevOptimize(respostas?: Record<string, string>, forcar = false) {
    if (!curEntry) return;
    clearFeedback();
    setBusy(true);
    try {
      const env = await api.optimizeCard({
        card: { ...curEntry.card, tags: [] },
        objetivo: "equilibrar",
        instrucao_pontual: revOptInstr,
        respostas_usuario: respostas,
        forcar_continuar: forcar,
        mode: aiMode,
        model_override: modelOverride,
      });
      setAvisos(env.avisos);
      setRevPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
      setRevOptDraft(env.dados.card);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function approveRevOptimize() {
    if (!curEntry || !revOptDraft) return;
    clearFeedback();
    const next = [...agendaCards];
    next[curEntry.origIdx] = { ...curEntry.card, frente: revOptDraft.frente, verso: revOptDraft.verso };
    setAgendaCards(next);
    if (curEntry.card.note_id) {
      try {
        await api.enqueueEdit({ note_id: curEntry.card.note_id, frente: revOptDraft.frente, verso: revOptDraft.verso });
        onQueueChange();
        setOkMsg("Edição adicionada à Fila Mobile.");
      } catch (e) {
        setError((e as Error).message);
      }
    }
    setRevOptDraft(null);
    setRevOptInstr("");
  }

  // --- Criar V4 ---
  async function runQuestionImage(respostas?: Record<string, string>, forcar = false) {
    if (!qFile) return;
    clearFeedback();
    setBusy(true);
    setExportText("");
    try {
      const fd = new FormData();
      fd.append("image", qFile);
      fd.append("gabarito_informado", qGab);
      fd.append("foco_usuario", qFoco);
      fd.append("qtd", String(qtd));
      fd.append("default_tag", tagPadrao);
      fd.append("respostas_json", JSON.stringify(respostas || {}));
      fd.append("forcar_continuar", String(forcar));
      fd.append("mode", aiMode);
      fd.append("model_override", modelOverride || "");
      const env = await api.generateQuestion(fd);
      setAvisos(env.avisos);
      setQPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
      setQInfo({ gab: env.dados.gabarito_identificado, raciocinio: env.dados.raciocinio_curto });
      setGenCards(env.dados.cards || []);
      if (env.telemetria.model) {
        setOkMsg(`${env.dados.cards.length} card(s) via ${env.telemetria.model} (${env.telemetria.total_s}s).`);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function runTextGenerate(content: string) {
    if (!content.trim()) return;
    clearFeedback();
    setBusy(true);
    setExportText("");
    try {
      const env = await api.generateCards({
        source_text: content,
        qtd,
        foco_usuario: focoText,
        default_tag: tagPadrao,
        mode: aiMode,
        model_override: modelOverride,
      });
      setAvisos(env.avisos);
      setQPerguntas([]);
      setQInfo(null);
      setGenCards(env.dados.cards || []);
      setOkMsg(`${env.dados.cards.length} card(s) via ${env.telemetria.model} (${env.telemetria.total_s}s).`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function handleEditGenerated(idx: number) {
    const instr = (editInputs[idx] || "").trim();
    if (!instr || !genCards[idx]) return;
    clearFeedback();
    setBusy(true);
    try {
      const env = await api.editCardSpec({
        card: genCards[idx],
        instruction: instr,
        mode: aiMode,
        model_override: modelOverride,
      });
      setAvisos(env.avisos);
      setGenCards((prev) => prev.map((c, i) => (i === idx ? env.dados.card : c)));
      setEditInputs((prev) => ({ ...prev, [idx]: "" }));
      setOkMsg(`Card ${idx + 1} atualizado.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function handleExportStrict(download: boolean) {
    clearFeedback();
    try {
      const res = await api.exportStrict(genCards, false);
      setAvisos(res.avisos);
      setExportText(res.text);
      if (res.exported === 0) {
        setError("Nenhum card válido para exportar. Corrija os bloqueios acima.");
        return;
      }
      if (download) {
        const blob = new Blob([res.text], { type: "text/plain;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `flashcards_v4_${new Date().toISOString().slice(0, 10)}.txt`;
        a.click();
      }
      setOkMsg(`${res.exported} card(s) pronto(s) para o AnkiDroid.`);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function handleSendDirect() {
    clearFeedback();
    const valid = genCards.filter((c) => !(c.violations && c.violations.length));
    if (valid.length !== genCards.length) {
      setAvisos([`${genCards.length - valid.length} card(s) com violação V4 foram bloqueados do envio.`]);
    }
    if (!valid.length) {
      setError("Nenhum card válido para enviar ao Anki.");
      return;
    }
    setBusy(true);
    try {
      const r = await sendCardsToAnki(ankiUrl, valid, deckDest);
      setOkMsg(`Enviado: ${r.added} adicionado(s), ${r.skipped} duplicado(s) ignorado(s)${r.synced ? " · AnkiWeb sincronizado." : "."}`);
    } catch (e) {
      setError(`Anki offline ou erro: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  // --- Reciclar ---
  async function loadAcervo(q = recQuery, f = recFiltro, refresh = false) {
    clearFeedback();
    setBusy(true);
    try {
      if (refresh || !acervoSummary) {
        const sum = await api.acervoSummary(refresh);
        setAcervoSummary({ total: sum.stats.total, issue_counts: sum.issue_counts });
      }
      const res = await api.acervoSearch(q, f, 50);
      setRecItems(res.items);
      setRecSelIdx(res.items.length ? res.items[0].index : null);
      setRecCand(null);
      setRecPerguntas([]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const selectedRec = recItems.find((it) => it.index === recSelIdx) || null;

  async function runRecOptimize(respostas?: Record<string, string>, forcar = false) {
    if (!selectedRec) return;
    clearFeedback();
    setBusy(true);
    try {
      const env = await api.optimizeCard({
        card: selectedRec.card,
        objetivo: recObj,
        instrucao_pontual: recInstr,
        respostas_usuario: respostas,
        forcar_continuar: forcar,
        mode: aiMode,
        model_override: modelOverride,
      });
      setAvisos(env.avisos);
      setRecPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
      setRecCand(env.dados.card);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function approveRec() {
    if (!selectedRec || !recCand) return;
    clearFeedback();
    setBusy(true);
    try {
      const r = await api.acervoReplace(selectedRec.index, recCand, true);
      setRecCand(null);
      setRecItems((prev) => prev.map((it) => (it.index === selectedRec.index ? { ...it, card: recCand } : it)));
      if (r.enqueued_edit) onQueueChange();
      setOkMsg(`Card #${selectedRec.index} salvo${r.enqueued_edit ? " e enfileirado para o Anki Desktop." : "."}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  // --- Sync 1 clique ---
  async function handleOneClickSync() {
    if (!queue) return;
    clearFeedback();
    setBusy(true);
    setSyncLogs(["Iniciando sincronização com AnkiConnect local..."]);
    try {
      const res = await syncQueueWithAnki(ankiUrl, queue, syncDeck);
      setSyncLogs(res.logs);
      const { applied_answers, applied_note_ids, applied_new_fingerprints } = res.ackPayload;
      if (applied_answers.length || applied_note_ids.length || applied_new_fingerprints.length) {
        const ack = await api.ackQueue(res.ackPayload);
        setQueue(ack.queue);
        onQueueChange();
        setSyncLogs((prev) => [
          ...prev,
          `Fila confirmada no servidor: removidos ${ack.removed.respostas} resp., ${ack.removed.edicoes} ed., ${ack.removed.novos} novos.`,
        ]);
      }
      if (res.errors > 0) {
        setAvisos([`${res.errors} item(ns) não puderam ser aplicados e permaneceram salvos na fila.`]);
      } else {
        setOkMsg("Sincronização concluída sem erros.");
      }
    } catch (e) {
      setError(`Falha ao sincronizar: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleOneClickPullAgenda() {
    clearFeedback();
    setBusy(true);
    try {
      const ag = await pullDueTodayFromAnki(ankiUrl, pullDeck, 300);
      const saved = await api.saveAgenda(ag);
      setAgendaCards(ag.cards);
      setAgendaData(saved.agenda_data);
      setAgendaLoaded(true);
      setRevPos(0);
      setRevealed(false);
      setOkMsg(`Agenda enviada para a nuvem: ${saved.count} card(s) devido(s).`);
    } catch (e) {
      setError(`Erro ao puxar agenda: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="row-between" style={{ marginBottom: 10 }}>
        <h2 style={{ margin: 0 }}>Central Anki</h2>
        <label className="row muted" style={{ cursor: "pointer" }}>
          <input type="checkbox" checked={cardDark} onChange={(e) => setCardDark(e.target.checked)} />
          Preview escuro
        </label>
      </div>

      <div className="subtabs">
        {(
          [
            ["revisar", "Revisar (Mobile)"],
            ["criar", "Criar V4"],
            ["reciclar", "Reciclar & Acervo"],
            ["sync", "Sincronizar"],
          ] as Array<[SubTab, string]>
        ).map(([id, label]) => (
          <button key={id} type="button" className={`btn ${sub === id ? "active" : ""}`} onClick={() => setSub(id)}>
            {label}
          </button>
        ))}
      </div>

      <AvisosBanner avisos={avisos} onDismiss={() => setAvisos([])} />
      {error && <div className="banner-err">{error}</div>}
      {okMsg && <div className="banner-ok">{okMsg}</div>}

      {sub === "revisar" && (
        <div>
          {!curEntry ? (
            <div className="card muted">
              Nenhuma agenda carregada. Abra a aba <strong>Sincronizar</strong> no PC com o Anki Desktop aberto para puxar seus cards devidos em 1 clique.
            </div>
          ) : (
            <div>
              <div className="row-between field">
                <select className="select select-compact" value={deckFilter} onChange={(e) => { setDeckFilter(e.target.value); setRevPos(0); setRevealed(false); }}>
                  <option value="ALL">Todos os baralhos ({agendaCards.length})</option>
                  {decksInAgenda.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
                <span className="muted">
                  {(revPos % filteredAgenda.length) + 1} / {filteredAgenda.length} · {curEntry.card.deck || "Sem baralho"} {agendaData ? `· ${agendaData}` : ""}
                </span>
              </div>
              <div className="progress-bar">
                <div className="progress-fill" style={{ width: `${(((revPos % filteredAgenda.length) + 1) / filteredAgenda.length) * 100}%` }} />
              </div>

              <FlashcardV4Preview card={curEntry.card} dark={cardDark} showBack={revealed} />

              <div style={{ marginTop: 12 }}>
                {!revealed ? (
                  <div className="row">
                    <button type="button" className="btn btn-primary" style={{ flex: 3 }} onClick={() => setRevealed(true)}>
                      Mostrar resposta
                    </button>
                    <button type="button" className="btn" style={{ flex: 1 }} onClick={() => { setRevPos((p) => (p + 1) % filteredAgenda.length); setRevOptDraft(null); }}>
                      Pular
                    </button>
                  </div>
                ) : (
                  <div className="ease-grid">
                    <button type="button" className="btn btn-danger" onClick={() => answerCurrent(1)}>Errei</button>
                    <button type="button" className="btn" onClick={() => answerCurrent(2)}>Difícil</button>
                    <button type="button" className="btn btn-primary" onClick={() => answerCurrent(3)}>Bom</button>
                    <button type="button" className="btn" onClick={() => answerCurrent(4)}>Fácil</button>
                  </div>
                )}
              </div>

              {revealed && (
                <details className="card" style={{ marginTop: 14 }}>
                  <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 13.5 }}>Otimizar este card para V4</summary>
                  <div className="row" style={{ marginTop: 10 }}>
                    <input className="input" style={{ flex: 1 }} value={revOptInstr} onChange={(e) => setRevOptInstr(e.target.value)} placeholder="O que melhorar? (opcional)" />
                    <button type="button" className="btn btn-primary" disabled={busy} onClick={() => runRevOptimize()}>
                      {busy ? "Gerando..." : "Gerar V4"}
                    </button>
                  </div>
                  <div style={{ marginTop: 10 }}>
                    <PerguntasCard perguntas={revPerguntas} loading={busy} onSubmit={(r) => runRevOptimize(r, false)} onSkip={() => runRevOptimize({}, true)} />
                  </div>
                  {revOptDraft && (
                    <div style={{ marginTop: 10 }}>
                      <FlashcardV4Compare original={curEntry.card} updated={revOptDraft} dark={cardDark} />
                      <div className="row" style={{ marginTop: 10 }}>
                        <button type="button" className="btn btn-primary" onClick={approveRevOptimize}>Aprovar e enfileirar edição</button>
                        <button type="button" className="btn" onClick={() => setRevOptDraft(null)}>Descartar</button>
                      </div>
                    </div>
                  )}
                </details>
              )}
            </div>
          )}
        </div>
      )}

      {sub === "criar" && (
        <div>
          <div className="card">
            <div className="subtabs">
              {(
                [
                  ["foto", "Foto de questão"],
                  ["texto", "Texto / Resumo"],
                  ["tema", "Tema solto"],
                  ["pdf", "PDF / Slides"],
                ] as Array<[CreateMode, string]>
              ).map(([m, lbl]) => (
                <button key={m} type="button" className={`btn btn-sm ${createMode === m ? "active" : ""}`} onClick={() => { setCreateMode(m); setQtd(m === "foto" ? 3 : 6); }}>
                  {lbl}
                </button>
              ))}
            </div>

            <div className="row field">
              <div style={{ flex: 3, minWidth: 200 }}>
                <label className="label">Tag padrão</label>
                <input className="input" value={tagPadrao} onChange={(e) => setTagPadrao(e.target.value)} placeholder="Ex.: Cardiologia::SCA" />
              </div>
              <div style={{ width: 96 }}>
                <label className="label">Qtd.</label>
                <input className="input" type="number" min={1} max={20} value={qtd} onChange={(e) => setQtd(Number(e.target.value) || 3)} />
              </div>
            </div>

            {createMode === "foto" && (
              <div>
                <div className="field">
                  <label className="label">Print ou foto da questão</label>
                  <input
                    className="input"
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => {
                      const f = e.target.files?.[0] || null;
                      setQFile(f);
                      setQPreviewUrl(f ? URL.createObjectURL(f) : "");
                      setQPerguntas([]);
                    }}
                  />
                </div>
                {qPreviewUrl && <img src={qPreviewUrl} alt="Prévia da questão" style={{ maxWidth: "100%", maxHeight: 320, borderRadius: 8, marginBottom: 10 }} />}
                <div className="row field">
                  <div style={{ width: 170 }}>
                    <label className="label">Gabarito (opcional)</label>
                    <input className="input" value={qGab} onChange={(e) => setQGab(e.target.value)} placeholder="Ex.: C" />
                  </div>
                  <div style={{ flex: 1, minWidth: 200 }}>
                    <label className="label">Foco / detalhe (opcional)</label>
                    <input className="input" value={qFoco} onChange={(e) => setQFoco(e.target.value)} placeholder="Ex.: focar na contraindicação" />
                  </div>
                </div>
                <button type="button" className="btn btn-primary btn-block" disabled={busy || !qFile} onClick={() => runQuestionImage()}>
                  {busy ? "Analisando questão..." : "Analisar questão e gerar cards V4"}
                </button>
              </div>
            )}

            {createMode === "texto" && (
              <div>
                <div className="field">
                  <label className="label">Resumo ou trecho</label>
                  <textarea className="textarea" style={{ minHeight: 160 }} value={srcText} onChange={(e) => setSrcText(e.target.value)} placeholder="Cole o conteúdo..." />
                </div>
                <div className="field">
                  <input className="input" value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Orientação opcional (ex.: priorizar conduta e valores de corte)" />
                </div>
                <button type="button" className="btn btn-primary btn-block" disabled={busy || !srcText.trim()} onClick={() => runTextGenerate(srcText)}>
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4"}
                </button>
              </div>
            )}

            {createMode === "tema" && (
              <div>
                <div className="field">
                  <label className="label">Tema médico</label>
                  <input className="input" value={temaText} onChange={(e) => setTemaText(e.target.value)} placeholder="Ex.: Diagnóstico e conduta no IAM de VD" />
                </div>
                <div className="field">
                  <input className="input" value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Foco opcional (ex.: nível SUS-SP / ENARE)" />
                </div>
                <button type="button" className="btn btn-primary btn-block" disabled={busy || !temaText.trim()} onClick={() => runTextGenerate(`Tema: ${temaText}`)}>
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4 do tema"}
                </button>
              </div>
            )}

            {createMode === "pdf" && (
              <div>
                <div className="field">
                  <input
                    className="input"
                    type="file"
                    accept="application/pdf"
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      if (!f) return;
                      clearFeedback();
                      setBusy(true);
                      try {
                        const r = await api.pdfChunks(f);
                        setPdfChunks(r.chunks);
                        setPdfSelected(r.chunks.length ? [0] : []);
                      } catch (err) {
                        setError((err as Error).message);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  />
                </div>
                {pdfChunks.length > 0 && (
                  <div className="field" style={{ maxHeight: 180, overflowY: "auto" }}>
                    {pdfChunks.map((c) => (
                      <label key={c.index} className="row" style={{ marginBottom: 4, cursor: "pointer", fontSize: 13 }}>
                        <input
                          type="checkbox"
                          checked={pdfSelected.includes(c.index)}
                          onChange={(e) =>
                            setPdfSelected((prev) => (e.target.checked ? [...prev, c.index] : prev.filter((x) => x !== c.index)))
                          }
                        />
                        {c.index + 1}. {c.title} ({c.chars} chars)
                      </label>
                    ))}
                  </div>
                )}
                <button
                  type="button"
                  className="btn btn-primary btn-block"
                  disabled={busy || !pdfSelected.length}
                  onClick={() => runTextGenerate(pdfChunks.filter((c) => pdfSelected.includes(c.index)).map((c) => c.text).join("\n\n"))}
                >
                  {busy ? "Gerando cards V4..." : "Gerar cards das seções selecionadas"}
                </button>
              </div>
            )}
          </div>

          <PerguntasCard perguntas={qPerguntas} loading={busy} onSubmit={(r) => runQuestionImage(r, false)} onSkip={() => runQuestionImage({}, true)} />

          {qInfo && (qInfo.gab || qInfo.raciocinio) && (
            <div className="card">
              <strong>Gabarito considerado: {qInfo.gab || "-"}</strong>
              {qInfo.raciocinio && <p style={{ margin: "4px 0 0" }}>{qInfo.raciocinio}</p>}
            </div>
          )}

          {genCards.length > 0 && (
            <div>
              <div className="row-between" style={{ margin: "14px 0 8px" }}>
                <strong>Cards gerados ({genCards.length})</strong>
                <button type="button" className="btn btn-sm" onClick={() => { setGenCards([]); setQInfo(null); setExportText(""); }}>
                  Limpar lista
                </button>
              </div>

              {genCards.map((c, i) => (
                <div key={i} className="card">
                  <div className="muted" style={{ marginBottom: 6 }}>Card {i + 1} · {c.origem || "Flashcard V4"}</div>
                  <FlashcardV4Preview card={c} dark={cardDark} showBack />
                  <div className="row" style={{ marginTop: 10 }}>
                    <input
                      className="input"
                      style={{ flex: 1 }}
                      value={editInputs[i] || ""}
                      onChange={(e) => setEditInputs((prev) => ({ ...prev, [i]: e.target.value }))}
                      placeholder="Ajuste pontual (ex.: tirar item 2, trocar para tabela...)"
                    />
                    <button type="button" className="btn btn-sm" disabled={busy} onClick={() => handleEditGenerated(i)}>Ajustar</button>
                    <button type="button" className="btn btn-sm btn-danger" onClick={() => setGenCards((prev) => prev.filter((_, idx) => idx !== i))}>
                      Remover
                    </button>
                  </div>
                </div>
              ))}

              <div className="card">
                <div className="field">
                  <label className="label">Baralho de destino</label>
                  <input className="input" value={deckDest} onChange={(e) => setDeckDest(e.target.value)} />
                </div>
                <div className="row">
                  <button type="button" className="btn btn-primary" disabled={busy} onClick={handleSendDirect}>Enviar ao Anki Desktop</button>
                  <button
                    type="button"
                    className="btn"
                    disabled={busy}
                    onClick={async () => {
                      clearFeedback();
                      try {
                        const r = await api.enqueueNew(genCards, deckDest);
                        onQueueChange();
                        setOkMsg(`${r.added} card(s) salvo(s) na Fila Mobile.`);
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}
                  >
                    Salvar na Fila Mobile
                  </button>
                  <button type="button" className="btn" onClick={() => handleExportStrict(true)}>Baixar .txt AnkiDroid</button>
                  <button type="button" className="btn" onClick={() => handleExportStrict(false)}>Ver bloco | </button>
                </div>
                {exportText && (
                  <div style={{ marginTop: 10 }}>
                    <div className="row-between" style={{ marginBottom: 4 }}>
                      <span className="muted">1 card por linha · separador exclusivo ` | `</span>
                      <button type="button" className="btn btn-sm" onClick={() => navigator.clipboard.writeText(exportText)}>Copiar tudo</button>
                    </div>
                    <div className="code-box">{exportText}</div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {sub === "reciclar" && (
        <div>
          {!acervoSummary ? (
            <div className="card">
              <p className="muted" style={{ marginTop: 0 }}>O acervo completo só é carregado sob demanda para manter o site rápido.</p>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => loadAcervo("", "todos", true)}>
                {busy ? "Carregando acervo..." : "Carregar acervo da nuvem"}
              </button>
            </div>
          ) : (
            <div>
              <div className="grid-4 field">
                <div className="metric"><div className="metric-label">Total</div><div className="metric-value">{acervoSummary.total}</div></div>
                <div className="metric"><div className="metric-label">Longos (&gt; 580)</div><div className="metric-value">{acervoSummary.issue_counts.LONG_TOTAL || 0}</div></div>
                <div className="metric"><div className="metric-label">HTML quebrado</div><div className="metric-value">{acervoSummary.issue_counts.UNBALANCED_HTML || 0}</div></div>
                <div className="metric"><div className="metric-label">Sem tags</div><div className="metric-value">{acervoSummary.issue_counts.NO_TAGS || 0}</div></div>
              </div>

              <div className="card">
                <div className="row field">
                  <input className="input" style={{ flex: 2 }} value={recQuery} onChange={(e) => setRecQuery(e.target.value)} placeholder="Busca rápida FTS5..." />
                  <select className="select" style={{ flex: 1 }} value={recFiltro} onChange={(e) => setRecFiltro(e.target.value)}>
                    <option value="todos">Todos</option>
                    <option value="longos">Longos (&gt; 500 chars)</option>
                    <option value="curtos">Curtos (&lt; 120 chars)</option>
                    <option value="html_quebrado">HTML quebrado</option>
                    <option value="com_imagem">Com imagem</option>
                    <option value="sem_tags">Sem tags</option>
                  </select>
                  <button type="button" className="btn btn-primary" disabled={busy} onClick={() => loadAcervo(recQuery, recFiltro, false)}>Filtrar</button>
                </div>

                {recItems.length > 0 && (
                  <select className="select" value={recSelIdx ?? ""} onChange={(e) => { setRecSelIdx(Number(e.target.value)); setRecCand(null); setRecPerguntas([]); }}>
                    {recItems.map((it) => (
                      <option key={it.index} value={it.index}>
                        #{it.index} ({it.total_len}c{it.has_image ? ", img" : ""}) — {it.preview.slice(0, 75)}
                      </option>
                    ))}
                  </select>
                )}
              </div>

              <details className="card">
                <summary style={{ cursor: "pointer", fontSize: 13, fontWeight: 600 }}>Detectar possíveis duplicados (trigramas)</summary>
                <button
                  type="button"
                  className="btn btn-sm"
                  style={{ marginTop: 8 }}
                  disabled={busy}
                  onClick={async () => {
                    const r = await api.acervoDuplicates();
                    setDups(r.pairs);
                  }}
                >
                  Buscar duplicados (≥ 85%)
                </button>
                {dups.map((p, i) => (
                  <div key={i} className="muted" style={{ marginTop: 6 }}>
                    {Math.round(p.similarity * 100)}% · #{p.index_a}: {p.preview_a} || #{p.index_b}: {p.preview_b}
                  </div>
                ))}
              </details>

              {selectedRec && (
                <div className="card">
                  <div className="row field">
                    <select className="select" style={{ width: 160 }} value={recObj} onChange={(e) => setRecObj(e.target.value)}>
                      <option value="equilibrar">Equilibrar</option>
                      <option value="compactar">Compactar</option>
                      <option value="detalhar">Detalhar</option>
                    </select>
                    <input className="input" style={{ flex: 1 }} value={recInstr} onChange={(e) => setRecInstr(e.target.value)} placeholder="Instrução pontual (opcional)" />
                    <button type="button" className="btn btn-primary" disabled={busy} onClick={() => runRecOptimize()}>
                      {busy ? "Gerando..." : "Gerar versão V4"}
                    </button>
                  </div>

                  <PerguntasCard perguntas={recPerguntas} loading={busy} onSubmit={(r) => runRecOptimize(r, false)} onSkip={() => runRecOptimize({}, true)} />

                  {recCand ? (
                    <div>
                      <FlashcardV4Compare original={selectedRec.card} updated={recCand} dark={cardDark} />
                      <div className="row" style={{ marginTop: 10 }}>
                        <input className="input" style={{ flex: 1 }} value={recRefino} onChange={(e) => setRecRefino(e.target.value)} placeholder="Refino fino..." />
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={busy || !recRefino.trim()}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              const env = await api.editCardSpec({ card: recCand, instruction: recRefino, mode: aiMode, model_override: modelOverride });
                              setAvisos(env.avisos);
                              setRecCand(env.dados.card);
                              setRecRefino("");
                            } catch (e) {
                              setError((e as Error).message);
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          Refinar
                        </button>
                      </div>
                      <div className="row" style={{ marginTop: 10 }}>
                        <button type="button" className="btn btn-primary" disabled={busy} onClick={approveRec}>Aprovar e salvar no acervo</button>
                        <button type="button" className="btn" onClick={() => setRecCand(null)}>Descartar</button>
                      </div>
                    </div>
                  ) : (
                    <FlashcardV4Preview card={selectedRec.card} dark={cardDark} showBack />
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {sub === "sync" && (
        <div>
          <div className="grid-3 field">
            <div className="metric"><div className="metric-label">Respostas pendentes</div><div className="metric-value">{queue?.respostas_pendentes.length ?? "-"}</div></div>
            <div className="metric"><div className="metric-label">Edições pendentes</div><div className="metric-value">{queue?.edicoes_pendentes.length ?? "-"}</div></div>
            <div className="metric"><div className="metric-label">Novos pendentes</div><div className="metric-value">{queue?.novos_pendentes.length ?? "-"}</div></div>
          </div>

          <div className="card">
            <strong>1. Sincronizar Fila Mobile → Anki Desktop (1 clique)</strong>
            <p className="muted" style={{ margin: "4px 0 10px" }}>
              Aplica respostas, atualiza notas preservando SM-2/FSRS e remove do servidor apenas os itens confirmados.
            </p>
            <div className="row">
              <input className="input" style={{ flex: 1 }} value={syncDeck} onChange={(e) => setSyncDeck(e.target.value)} placeholder="Baralho padrão para novos cards" />
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !queue || queue.respostas_pendentes.length + queue.edicoes_pendentes.length + queue.novos_pendentes.length === 0}
                onClick={handleOneClickSync}
              >
                {busy ? "Sincronizando..." : "Sincronizar fila agora"}
              </button>
            </div>
            {syncLogs.length > 0 && <div className="code-box" style={{ marginTop: 10 }}>{syncLogs.join("\n")}</div>}
          </div>

          <div className="card">
            <strong>2. Puxar agenda de hoje (Anki Desktop → Nuvem em 1 clique)</strong>
            <div className="row" style={{ marginTop: 10 }}>
              <select className="select" style={{ flex: 1 }} value={pullDeck} onChange={(e) => setPullDeck(e.target.value)}>
                <option value="ALL">Todos os baralhos</option>
                {localDecks.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={handleOneClickPullAgenda}>
                {busy ? "Puxando..." : "Puxar is:due para o celular"}
              </button>
            </div>
          </div>

          <div className="card">
            <strong>3. Atualizar acervo pesquisável (.apkg ou .json)</strong>
            <input
              className="input"
              style={{ marginTop: 8 }}
              type="file"
              accept=".apkg,.json"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                clearFeedback();
                setBusy(true);
                try {
                  const r = await api.acervoImport(f);
                  setAcervoSummary(null);
                  setOkMsg(`Acervo importado com ${r.count} cards.`);
                } catch (err) {
                  setError((err as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
