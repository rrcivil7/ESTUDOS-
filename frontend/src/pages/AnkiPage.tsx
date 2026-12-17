import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Clipboard,
  Download,
  Image as ImageIcon,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Trash2,
} from "lucide-react";
import { AvisosBanner } from "../components/AvisosBanner";
import { FlashcardV4Compare, FlashcardV4Preview } from "../components/FlashcardV4Preview";
import { PerguntasCard } from "../components/PerguntasCard";
import { getAnkiDecks, pullDueTodayFromAnki, sendCardsToAnki, syncQueueWithAnki } from "../lib/ankiLocal";
import { api, formatAiBadge } from "../lib/api";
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
  const [aiBadge, setAiBadge] = useState("");
  const [busy, setBusy] = useState(false);
  const [optRunning, setOptRunning] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  function cancelOptimize() {
    abortRef.current?.abort();
  }
  function optimizedMsg(env: Parameters<typeof formatAiBadge>[0]): string {
    const label = formatAiBadge(env);
    setAiBadge(label);
    return label ? `Card melhorado · ${label}` : "Card melhorado";
  }

  // Revisar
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

  // Reciclar
  const [acervoSummary, setAcervoSummary] = useState<{ total: number; issue_counts: Record<string, number> } | null>(null);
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
      api.getQueue(true).then(setQueue).catch((e) => setError((e as Error).message));
      getAnkiDecks(ankiUrl).then(setLocalDecks).catch(() => setLocalDecks([]));
    }
  }, [sub, agendaLoaded, ankiUrl]);

  const clearFeedback = () => {
    setError("");
    setOkMsg("");
  };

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
        await api.enqueueAnswer({ card_id: card.card_id, ease, deck: card.deck || "", frente: stripHtml(card.frente).slice(0, 120) });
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
    setOptRunning(true);
    const ac = new AbortController();
    abortRef.current = ac;
    try {
      const env = await api.optimizeCard({
        card: { ...curEntry.card, tags: [] },
        objetivo: "equilibrar",
        instrucao_pontual: revOptInstr,
        respostas_usuario: respostas,
        forcar_continuar: forcar,
        mode: aiMode,
        model_override: modelOverride,
      }, ac.signal);
      setAvisos(env.avisos);
      setRevPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
      setRevOptDraft(env.dados.card);
      if (env.dados.card) setOkMsg(optimizedMsg(env));
    } catch (e) {
      if ((e as Error).name === "AbortError") setError("Operação cancelada.");
      else setError((e as Error).message);
    } finally {
      setBusy(false);
      setOptRunning(false);
      abortRef.current = null;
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
      if (env.telemetria.model) { const b = formatAiBadge(env); setAiBadge(b); setOkMsg(`${env.dados.cards.length} card(s) · ${b}`); }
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
      { const b = formatAiBadge(env); setAiBadge(b); setOkMsg(`${env.dados.cards.length} card(s) · ${b}`); }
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
      const env = await api.editCardSpec({ card: genCards[idx], instruction: instr, mode: aiMode, model_override: modelOverride });
      setAvisos(env.avisos);
      setGenCards((prev) => prev.map((c, i) => (i === idx ? env.dados.card : c)));
      setEditInputs((prev) => ({ ...prev, [idx]: "" }));
      { const b = formatAiBadge(env); setAiBadge(b); setOkMsg(`Card ${idx + 1} atualizado${b ? " · " + b : ""}`); }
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
        setError("Nenhum card válido para exportar.");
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
    if (!valid.length) {
      setError("Nenhum card válido para enviar ao Anki.");
      return;
    }
    setBusy(true);
    try {
      const r = await sendCardsToAnki(ankiUrl, valid, deckDest);
      setOkMsg(`Enviado: ${r.added} adicionado(s), ${r.skipped} duplicado(s) ignorado(s)${r.synced ? " · AnkiWeb sincronizado." : "."}`);
    } catch (e) {
      setError(formatAnkiConnectError(e, "Anki offline ou erro"));
    } finally {
      setBusy(false);
    }
  }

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
    setOptRunning(true);
    const ac = new AbortController();
    abortRef.current = ac;
    try {
      const env = await api.optimizeCard({
        card: selectedRec.card,
        objetivo: recObj,
        instrucao_pontual: recInstr,
        respostas_usuario: respostas,
        forcar_continuar: forcar,
        mode: aiMode,
        model_override: modelOverride,
      }, ac.signal);
      setAvisos(env.avisos);
      setRecPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
      setRecCand(env.dados.card);
      if (env.dados.card) setOkMsg(optimizedMsg(env));
    } catch (e) {
      if ((e as Error).name === "AbortError") setError("Operação cancelada.");
      else setError((e as Error).message);
    } finally {
      setBusy(false);
      setOptRunning(false);
      abortRef.current = null;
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

  function formatAnkiConnectError(err: unknown, prefix: string): string {
    const msg = (err as Error)?.message || String(err || "");
    if (/failed to fetch|networkerror|load failed|fetch|econnrefused|err_connection_refused/i.test(msg)) {
      return "AnkiConnect não encontrado neste dispositivo. Esta sincronização deve ser feita pelo PC com o Anki Desktop aberto.";
    }
    return `${prefix}: ${msg}`;
  }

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
      if (res.errors > 0) setAvisos([`${res.errors} item(ns) falharam e permaneceram na fila.`]);
      else setOkMsg("Sincronização concluída sem erros.");
    } catch (e) {
      setError(formatAnkiConnectError(e, "Falha ao sincronizar"));
    } finally {
      setBusy(false);
    }
  }

  async function handleOneClickPullAgenda() {
    clearFeedback();
    setBusy(true);
    try {
      const ag = await pullDueTodayFromAnki(ankiUrl, pullDeck, 1500);
      const saved = await api.saveAgenda(ag);
      setAgendaCards(ag.cards);
      setAgendaData(saved.agenda_data);
      setAgendaLoaded(true);
      setRevPos(0);
      setRevealed(false);
      setOkMsg(`Agenda enviada para a nuvem: ${saved.count} card(s) devido(s).`);
    } catch (e) {
      setError(formatAnkiConnectError(e, "Erro ao puxar agenda"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">Central Anki</h1>
          <p className="text-xs text-slate-500">Revisão mobile, criação Flashcard V4, auditoria do acervo e sincronização</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-600">
            <input type="checkbox" checked={cardDark} onChange={(e) => setCardDark(e.target.checked)} />
            Card escuro
          </label>
          <div className="flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1 shadow-2xs">
            {(
              [
                ["revisar", "Revisar"],
                ["criar", "Criar V4"],
                ["reciclar", "Reciclar"],
                ["sync", "Sincronizar"],
              ] as Array<[SubTab, string]>
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setSub(id)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  sub === id ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <AvisosBanner avisos={avisos} onDismiss={() => setAvisos([])} />
      {error && <div className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">{error}</div>}
      {okMsg && (
        <div className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{okMsg}</span>
        </div>
      )}
      {aiBadge && (
        <div data-testid="ai-badge" className="mb-3 text-[11px] text-slate-500">
          IA: <span className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono">{aiBadge}</span>
        </div>
      )}

      {sub === "revisar" && (
        <div>
          {!curEntry ? (
            <div className="rounded-xl border border-slate-200 bg-white p-6 text-center text-sm text-slate-500 shadow-2xs">
              Nenhuma agenda carregada. Abra <strong>Sincronizar</strong> no PC com o Anki Desktop aberto para puxar seus cards devidos em 1 clique.
            </div>
          ) : (
            <div className="mx-auto max-w-2xl">
              <div className="mb-2 flex items-center justify-between gap-2">
                <select
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800"
                  value={deckFilter}
                  onChange={(e) => {
                    setDeckFilter(e.target.value);
                    setRevPos(0);
                    setRevealed(false);
                  }}
                >
                  <option value="ALL">Todos os baralhos ({agendaCards.length})</option>
                  {decksInAgenda.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
                <span className="text-xs text-slate-500">
                  <strong>{(revPos % filteredAgenda.length) + 1}</strong> / {filteredAgenda.length} · {curEntry.card.deck || "Sem baralho"} {agendaData ? `· ${agendaData}` : ""}
                </span>
              </div>

              <div className="mb-3 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                <div
                  className="h-full bg-sky-600 transition-all"
                  style={{ width: `${(((revPos % filteredAgenda.length) + 1) / filteredAgenda.length) * 100}%` }}
                />
              </div>

              <FlashcardV4Preview card={curEntry.card} dark={cardDark} showBack={revealed} />

              <div className="mt-4">
                {!revealed ? (
                  <div className="grid grid-cols-4 gap-2">
                    <button
                      type="button"
                      onClick={() => setRevealed(true)}
                      className="col-span-3 rounded-xl bg-slate-900 py-3 text-sm font-semibold text-white hover:bg-slate-800"
                    >
                      Mostrar resposta
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setRevPos((p) => (p + 1) % filteredAgenda.length);
                        setRevOptDraft(null);
                      }}
                      className="rounded-xl border border-slate-200 bg-white py-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      Pular
                    </button>
                  </div>
                ) : (
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <button type="button" onClick={() => answerCurrent(1)} className="rounded-xl border border-red-200 bg-red-50 py-3 text-xs font-semibold text-red-700 hover:bg-red-100">Errei</button>
                    <button type="button" onClick={() => answerCurrent(2)} className="rounded-xl border border-slate-200 bg-white py-3 text-xs font-semibold text-slate-700 hover:bg-slate-50">Difícil</button>
                    <button type="button" onClick={() => answerCurrent(3)} className="rounded-xl bg-slate-900 py-3 text-xs font-semibold text-white hover:bg-slate-800">Bom</button>
                    <button type="button" onClick={() => answerCurrent(4)} className="rounded-xl border border-emerald-200 bg-emerald-50 py-3 text-xs font-semibold text-emerald-700 hover:bg-emerald-100">Fácil</button>
                  </div>
                )}
              </div>

              {revealed && (
                <details className="mt-4 rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                  <summary className="cursor-pointer text-xs font-semibold text-slate-700">Otimizar este card para V4</summary>
                  <div className="mt-3 flex gap-2">
                    <input
                      className="flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
                      value={revOptInstr}
                      onChange={(e) => setRevOptInstr(e.target.value)}
                      placeholder="O que melhorar? (opcional)"
                    />
                    <button type="button" disabled={busy} onClick={() => runRevOptimize()} className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white">
                      {busy ? "Melhorando card..." : "Gerar V4"}
                    </button>
                    {optRunning && <button type="button" onClick={cancelOptimize} className="text-[11px] text-slate-500 underline">Cancelar</button>}
                  </div>
                  <div className="mt-3">
                    <PerguntasCard perguntas={revPerguntas} loading={busy} onSubmit={(r) => runRevOptimize(r, false)} onSkip={() => runRevOptimize({}, true)} />
                  </div>
                  {revOptDraft && (
                    <div className="mt-3 space-y-2.5">
                      <FlashcardV4Compare original={curEntry.card} updated={revOptDraft} dark={cardDark} />
                      <div className="flex gap-2">
                        <button type="button" onClick={approveRevOptimize} className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white">Aprovar e enfileirar edição</button>
                        <button type="button" onClick={() => setRevOptDraft(null)} className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-600">Descartar</button>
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
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="mb-3 flex flex-wrap gap-1.5">
              {(
                [
                  ["foto", "Foto de questão"],
                  ["texto", "Texto / Resumo"],
                  ["tema", "Tema solto"],
                  ["pdf", "PDF / Slides"],
                ] as Array<[CreateMode, string]>
              ).map(([m, lbl]) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => {
                    setCreateMode(m);
                    setQtd(m === "foto" ? 3 : 6);
                  }}
                  className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                    createMode === m ? "border-sky-600 bg-sky-50 text-sky-800" : "border-slate-200 bg-slate-50 text-slate-600"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>

            <div className="mb-3 grid grid-cols-1 gap-3 sm:grid-cols-4">
              <div className="sm:col-span-3">
                <label className="mb-1 block text-xs font-semibold text-slate-700">Tag padrão</label>
                <input
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900"
                  value={tagPadrao}
                  onChange={(e) => setTagPadrao(e.target.value)}
                  placeholder="Ex.: Cardiologia::SCA"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Qtd.</label>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={qtd}
                  onChange={(e) => setQtd(Number(e.target.value) || 3)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-900"
                />
              </div>
            </div>

            {createMode === "foto" && (
              <div className="space-y-3">
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="w-full text-xs text-slate-600"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    setQFile(f);
                    setQPreviewUrl(f ? URL.createObjectURL(f) : "");
                    setQPerguntas([]);
                  }}
                />
                {qPreviewUrl && <img src={qPreviewUrl} alt="Questão" className="max-h-72 rounded-xl border border-slate-200" />}
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <input className="rounded-lg border border-slate-200 px-3 py-2 text-xs" value={qGab} onChange={(e) => setQGab(e.target.value)} placeholder="Gabarito (ex.: C)" />
                  <input className="rounded-lg border border-slate-200 px-3 py-2 text-xs sm:col-span-2" value={qFoco} onChange={(e) => setQFoco(e.target.value)} placeholder="Ponto que achou mais interessante (opcional)" />
                </div>
                <button
                  type="button"
                  disabled={busy || !qFile}
                  onClick={() => runQuestionImage()}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  <Sparkles className="h-4 w-4 text-sky-400" />
                  {busy ? "Analisando questão..." : "Analisar questão e gerar cards V4"}
                </button>
              </div>
            )}

            {createMode === "texto" && (
              <div className="space-y-2.5">
                <textarea
                  rows={6}
                  className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900"
                  value={srcText}
                  onChange={(e) => setSrcText(e.target.value)}
                  placeholder="Cole o resumo ou trecho..."
                />
                <input className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs" value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Orientação opcional" />
                <button type="button" disabled={busy || !srcText.trim()} onClick={() => runTextGenerate(srcText)} className="w-full rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4"}
                </button>
              </div>
            )}

            {createMode === "tema" && (
              <div className="space-y-2.5">
                <input className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900" value={temaText} onChange={(e) => setTemaText(e.target.value)} placeholder="Ex.: Diagnóstico e conduta no IAM de VD" />
                <input className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs" value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Foco opcional (ex.: nível SUS-SP / ENARE)" />
                <button type="button" disabled={busy || !temaText.trim()} onClick={() => runTextGenerate(`Tema: ${temaText}`)} className="w-full rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4 do tema"}
                </button>
              </div>
            )}

            {createMode === "pdf" && (
              <div className="space-y-2.5">
                <input
                  type="file"
                  accept="application/pdf"
                  className="w-full text-xs text-slate-600"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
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
                {pdfChunks.length > 0 && (
                  <div className="max-h-40 space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                    {pdfChunks.map((c) => (
                      <label key={c.index} className="flex cursor-pointer items-center gap-2 text-xs text-slate-700">
                        <input
                          type="checkbox"
                          checked={pdfSelected.includes(c.index)}
                          onChange={(e) => setPdfSelected((prev) => (e.target.checked ? [...prev, c.index] : prev.filter((x) => x !== c.index)))}
                        />
                        {c.index + 1}. {c.title} ({c.chars} chars)
                      </label>
                    ))}
                  </div>
                )}
                <button
                  type="button"
                  disabled={busy || !pdfSelected.length}
                  onClick={() => runTextGenerate(pdfChunks.filter((c) => pdfSelected.includes(c.index)).map((c) => c.text).join("\n\n"))}
                  className="w-full rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white disabled:opacity-50"
                >
                  {busy ? "Gerando cards V4..." : "Gerar cards das seções selecionadas"}
                </button>
              </div>
            )}
          </div>

          <PerguntasCard perguntas={qPerguntas} loading={busy} onSubmit={(r) => runQuestionImage(r, false)} onSkip={() => runQuestionImage({}, true)} />

          {qInfo && (qInfo.gab || qInfo.raciocinio) && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/90 p-4 text-xs text-amber-950">
              <div className="font-bold">Gabarito considerado: {qInfo.gab || "-"}</div>
              {qInfo.raciocinio && <p className="mt-1 leading-relaxed">{qInfo.raciocinio}</p>}
            </div>
          )}

          {genCards.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-bold text-slate-900">Cards gerados ({genCards.length})</span>
                <button type="button" onClick={() => { setGenCards([]); setQInfo(null); setExportText(""); }} className="text-xs font-medium text-slate-500 hover:text-slate-800">
                  Limpar lista
                </button>
              </div>

              {genCards.map((c, i) => (
                <div key={i} className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                  <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
                    <span className="font-semibold uppercase tracking-wider text-sky-700">Card {i + 1} · {c.origem || "V4"}</span>
                    <button type="button" onClick={() => setGenCards((prev) => prev.filter((_, idx) => idx !== i))} className="text-slate-400 hover:text-red-600">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <FlashcardV4Preview card={c} dark={cardDark} showBack />
                  <div className="mt-3 flex gap-2">
                    <input
                      className="flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
                      value={editInputs[i] || ""}
                      onChange={(e) => setEditInputs((prev) => ({ ...prev, [i]: e.target.value }))}
                      placeholder="Pedir alteração pontual (ex.: tirar item 2, trocar para tabela...)"
                    />
                    <button type="button" disabled={busy} onClick={() => handleEditGenerated(i)} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100">
                      Ajustar
                    </button>
                  </div>
                </div>
              ))}

              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <label className="mb-1 block text-xs font-semibold text-slate-700">Baralho de destino</label>
                <input className="mb-3 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs" value={deckDest} onChange={(e) => setDeckDest(e.target.value)} />
                <div className="flex flex-wrap gap-2">
                  <button type="button" disabled={busy} onClick={handleSendDirect} className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white">
                    <Send className="h-3.5 w-3.5" />
                    Enviar ao Anki Desktop
                  </button>
                  <button
                    type="button"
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
                    className="rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Salvar na Fila Mobile
                  </button>
                  <button type="button" onClick={() => handleExportStrict(true)} className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50">
                    <Download className="h-3.5 w-3.5" />
                    Baixar .txt AnkiDroid
                  </button>
                  <button type="button" onClick={() => handleExportStrict(false)} className="rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50">
                    Ver bloco |
                  </button>
                </div>

                {exportText && (
                  <div className="mt-3">
                    <div className="mb-1 flex items-center justify-between text-xs text-slate-500">
                      <span>1 card por linha · separador exclusivo ` | `</span>
                      <button type="button" onClick={() => navigator.clipboard.writeText(exportText)} className="inline-flex items-center gap-1 font-semibold text-sky-700">
                        <Clipboard className="h-3 w-3" /> Copiar tudo
                      </button>
                    </div>
                    <pre className="max-h-56 overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-xs text-slate-800">{exportText}</pre>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {sub === "reciclar" && (
        <div className="space-y-4">
          {!acervoSummary ? (
            <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-2xs">
              <p className="mb-3 text-xs text-slate-500">O acervo completo só é carregado sob demanda para manter a navegação instantânea.</p>
              <button type="button" disabled={busy} onClick={() => loadAcervo("", "todos", true)} className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white">
                {busy ? "Carregando acervo..." : "Carregar acervo da nuvem"}
              </button>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs"><div className="text-xs text-slate-500">Total</div><div className="mt-1 text-xl font-bold">{acervoSummary.total}</div></div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs"><div className="text-xs text-slate-500">Longos (&gt; 580)</div><div className="mt-1 text-xl font-bold">{acervoSummary.issue_counts.LONG_TOTAL || 0}</div></div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs"><div className="text-xs text-slate-500">HTML quebrado</div><div className="mt-1 text-xl font-bold">{acervoSummary.issue_counts.UNBALANCED_HTML || 0}</div></div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs"><div className="text-xs text-slate-500">Sem tags</div><div className="mt-1 text-xl font-bold">{acervoSummary.issue_counts.NO_TAGS || 0}</div></div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <div className="mb-3 flex flex-wrap gap-2">
                  <div className="relative min-w-[200px] flex-1">
                    <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400" />
                    <input className="w-full rounded-xl border border-slate-200 py-2 pr-3 pl-9 text-xs" value={recQuery} onChange={(e) => setRecQuery(e.target.value)} placeholder="Busca rápida FTS5..." />
                  </div>
                  <select className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs" value={recFiltro} onChange={(e) => setRecFiltro(e.target.value)}>
                    <option value="todos">Todos</option>
                    <option value="longos">Longos (&gt; 500 chars)</option>
                    <option value="curtos">Curtos (&lt; 120 chars)</option>
                    <option value="html_quebrado">HTML quebrado</option>
                    <option value="com_imagem">Com imagem</option>
                    <option value="sem_tags">Sem tags</option>
                  </select>
                  <button type="button" disabled={busy} onClick={() => loadAcervo(recQuery, recFiltro, false)} className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white">Filtrar</button>
                </div>

                {recItems.length > 0 && (
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    {recItems.slice(0, 12).map((it) => {
                      const active = it.index === recSelIdx;
                      return (
                        <button
                          key={it.index}
                          type="button"
                          onClick={() => {
                            setRecSelIdx(it.index);
                            setRecCand(null);
                            setRecPerguntas([]);
                          }}
                          className={`rounded-xl border p-3.5 text-left transition ${
                            active ? "border-sky-600 bg-sky-50/40 ring-1 ring-sky-200" : "border-slate-200 bg-white hover:border-slate-300"
                          }`}
                        >
                          <div className="mb-1.5 flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded-md bg-sky-50 px-2 py-0.5 text-[11px] font-bold text-sky-800">#{it.index}</span>
                              <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-slate-600">
                                {it.total_len} chars
                              </span>
                              {it.has_image && <ImageIcon className="h-3.5 w-3.5 text-amber-600" />}
                            </div>
                            <span className="inline-flex items-center gap-0.5 text-xs font-semibold text-sky-700">
                              Abrir <ArrowRight className="h-3 w-3" />
                            </span>
                          </div>
                          <div className="line-clamp-2 text-xs font-medium text-slate-800">{it.preview || "(Frente apenas com imagem)"}</div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              <details className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                <summary className="cursor-pointer text-xs font-semibold text-slate-700">Detectar possíveis duplicados (trigramas)</summary>
                <button type="button" disabled={busy} onClick={async () => setDups((await api.acervoDuplicates()).pairs)} className="mt-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium">
                  Buscar duplicados (≥ 85%)
                </button>
                <div className="mt-2 space-y-1">
                  {dups.map((p, i) => (
                    <div key={i} className="text-xs text-slate-600">
                      <strong>{Math.round(p.similarity * 100)}%</strong> · #{p.index_a}: {p.preview_a} || #{p.index_b}: {p.preview_b}
                    </div>
                  ))}
                </div>
              </details>

              {selectedRec && (
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
                  <div className="mb-3 flex flex-wrap gap-2">
                    <select className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs" value={recObj} onChange={(e) => setRecObj(e.target.value)}>
                      <option value="equilibrar">Equilibrar</option>
                      <option value="compactar">Compactar</option>
                      <option value="detalhar">Detalhar</option>
                    </select>
                    <input className="min-w-[200px] flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs" value={recInstr} onChange={(e) => setRecInstr(e.target.value)} placeholder="Instrução pontual (opcional)" />
                    <button type="button" disabled={busy} onClick={() => runRecOptimize()} className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white">
                      {busy ? "Melhorando card..." : "Gerar versão V4"}
                    </button>
                    {optRunning && <button type="button" onClick={cancelOptimize} className="text-[11px] text-slate-500 underline">Cancelar</button>}
                  </div>

                  <PerguntasCard perguntas={recPerguntas} loading={busy} onSubmit={(r) => runRecOptimize(r, false)} onSkip={() => runRecOptimize({}, true)} />

                  {recCand ? (
                    <div className="space-y-3">
                      <FlashcardV4Compare original={selectedRec.card} updated={recCand} dark={cardDark} />
                      <div className="flex gap-2">
                        <input className="flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs" value={recRefino} onChange={(e) => setRecRefino(e.target.value)} placeholder="Refino fino..." />
                        <button
                          type="button"
                          disabled={busy || !recRefino.trim()}
                          onClick={async () => {
                            setBusy(true);
                            setOptRunning(true);
                            const ac = new AbortController();
                            abortRef.current = ac;
                            try {
                              const env = await api.editCardSpec({ card: recCand, instruction: recRefino, mode: aiMode, model_override: modelOverride }, ac.signal);
                              setAvisos(env.avisos);
                              setRecCand(env.dados.card);
                              setRecRefino("");
                              setOkMsg(optimizedMsg(env));
                            } catch (e) {
                              if ((e as Error).name === "AbortError") setError("Operação cancelada.");
                              else setError((e as Error).message);
                            } finally {
                              setBusy(false);
                              setOptRunning(false);
                              abortRef.current = null;
                            }
                          }}
                          className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold"
                        >
                          Refinar
                        </button>
                        {optRunning && <button type="button" onClick={cancelOptimize} className="text-[11px] text-slate-500 underline">Cancelar</button>}
                      </div>
                      <div className="flex gap-2">
                        <button type="button" disabled={busy} onClick={approveRec} className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white">Aprovar e salvar no acervo</button>
                        <button type="button" onClick={() => setRecCand(null)} className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs font-medium text-slate-600">Descartar</button>
                      </div>
                    </div>
                  ) : (
                    <FlashcardV4Preview card={selectedRec.card} dark={cardDark} showBack />
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {sub === "sync" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs"><div className="text-xs text-slate-500">Respostas pendentes</div><div className="mt-1 text-2xl font-bold">{queue?.respostas_pendentes.length ?? "-"}</div></div>
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs"><div className="text-xs text-slate-500">Edições pendentes</div><div className="mt-1 text-2xl font-bold">{queue?.edicoes_pendentes.length ?? "-"}</div></div>
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs"><div className="text-xs text-slate-500">Novos pendentes</div><div className="mt-1 text-2xl font-bold">{queue?.novos_pendentes.length ?? "-"}</div></div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="text-sm font-bold text-slate-900">1. Sincronizar Fila Mobile → Anki Desktop (1 clique)</div>
            <p className="mt-1 mb-3 text-xs text-slate-500">Aplica respostas, atualiza notas preservando SM-2/FSRS e remove do servidor apenas os itens confirmados.</p>
            <div className="flex flex-wrap gap-2">
              <input className="min-w-[200px] flex-1 rounded-xl border border-slate-200 px-3 py-2 text-xs" value={syncDeck} onChange={(e) => setSyncDeck(e.target.value)} />
              <button
                type="button"
                disabled={busy || !queue || queue.respostas_pendentes.length + queue.edicoes_pendentes.length + queue.novos_pendentes.length === 0}
                onClick={handleOneClickSync}
                className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white disabled:opacity-40"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {busy ? "Sincronizando..." : "Sincronizar fila agora"}
              </button>
            </div>
            {syncLogs.length > 0 && <pre className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-xs text-slate-800">{syncLogs.join("\n")}</pre>}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="mb-3 text-sm font-bold text-slate-900">2. Puxar agenda de hoje (Anki Desktop → Nuvem em 1 clique)</div>
            <div className="flex flex-wrap gap-2">
              <select className="min-w-[200px] flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs" value={pullDeck} onChange={(e) => setPullDeck(e.target.value)}>
                <option value="ALL">Todos os baralhos</option>
                {localDecks.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
              <button type="button" disabled={busy} onClick={handleOneClickPullAgenda} className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white">
                {busy ? "Puxando..." : "Puxar is:due para o celular"}
              </button>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
            <div className="mb-2 text-sm font-bold text-slate-900">3. Atualizar acervo pesquisável (.apkg ou .json)</div>
            <input
              type="file"
              accept=".apkg,.json"
              className="w-full text-xs text-slate-600"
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
