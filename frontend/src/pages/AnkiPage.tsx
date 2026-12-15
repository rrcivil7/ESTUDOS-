import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Clipboard,
  Download,
  Image as ImageIcon,
  MoreHorizontal,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Trash2,
  Wand2,
} from "lucide-react";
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
  prefillText,
  prefillTag,
  onClearPrefill,
  onQueueChange,
}: Props) {
  const [sub, setSub] = useState<SubTab>("revisar");
  const [moreOpen, setMoreOpen] = useState(false);
  const [cardDark, setCardDark] = useState(dark);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const actionLockRef = useRef(false);
  const moreMenuRef = useRef<HTMLDivElement | null>(null);

  // Revisar
  const [agendaLoaded, setAgendaLoaded] = useState(false);
  const [agendaData, setAgendaData] = useState("");
  const [agendaCards, setAgendaCards] = useState<AgendaCard[]>([]);
  const [deckFilter, setDeckFilter] = useState("ALL");
  const [revPos, setRevPos] = useState(0);
  const [revealed, setRevealed] = useState(false);
  const [revOptOpen, setRevOptOpen] = useState(false);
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
  const [exportNote, setExportNote] = useState("");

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
    if (!moreOpen) return;
    const onDown = (e: MouseEvent) => {
      if (moreMenuRef.current && !moreMenuRef.current.contains(e.target as Node)) setMoreOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [moreOpen]);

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

  async function runGuarded<T>(fn: () => Promise<T>): Promise<T | undefined> {
    if (actionLockRef.current) return undefined;
    actionLockRef.current = true;
    setBusy(true);
    try {
      return await fn();
    } finally {
      actionLockRef.current = false;
      setBusy(false);
    }
  }

  const decksInAgenda = Array.from(new Set(agendaCards.map((c) => c.deck || "").filter(Boolean))).sort();
  const filteredAgenda = agendaCards
    .map((card, origIdx) => ({ card, origIdx }))
    .filter((x) => deckFilter === "ALL" || x.card.deck === deckFilter);
  const curEntry = filteredAgenda.length ? filteredAgenda[revPos % filteredAgenda.length] : null;
  const currentPosDisplay = filteredAgenda.length ? (revPos % filteredAgenda.length) + 1 : 0;

  async function answerCurrent(ease: number) {
    if (!curEntry) return;
    await runGuarded(async () => {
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
      setRevOptOpen(false);
      setRevOptDraft(null);
      setRevPerguntas([]);
      setRevPos((p) => (filteredAgenda.length ? (p + 1) % filteredAgenda.length : 0));
    });
  }

  async function runRevOptimize(respostas?: Record<string, string>, forcar = false) {
    if (!curEntry) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.optimizeCard({
          card: { ...curEntry.card, tags: [] },
          objetivo: "equilibrar",
          instrucao_pontual: revOptInstr,
          respostas_usuario: respostas,
          forcar_continuar: forcar,
        });
        setRevPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setRevOptDraft(env.dados.card);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function approveRevOptimize() {
    if (!curEntry || !revOptDraft) return;
    await runGuarded(async () => {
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
          return;
        }
      }
      setRevOptDraft(null);
      setRevOptInstr("");
      setRevOptOpen(false);
    });
  }

  async function runQuestionImage(respostas?: Record<string, string>, forcar = false) {
    if (!qFile) return;
    await runGuarded(async () => {
      clearFeedback();
      setExportText("");
      setExportNote("");
      try {
        const fd = new FormData();
        fd.append("image", qFile);
        fd.append("gabarito_informado", qGab);
        fd.append("foco_usuario", qFoco);
        fd.append("qtd", String(qtd));
        fd.append("default_tag", tagPadrao);
        fd.append("respostas_json", JSON.stringify(respostas || {}));
        fd.append("forcar_continuar", String(forcar));
        const env = await api.generateQuestion(fd);
        setQPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setQInfo({ gab: env.dados.gabarito_identificado, raciocinio: env.dados.raciocinio_curto });
        setGenCards(env.dados.cards || []);
        if (env.telemetria.model) setOkMsg(`${env.dados.cards.length} card(s) gerados (${env.telemetria.total_s}s).`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function runTextGenerate(content: string) {
    if (!content.trim()) return;
    await runGuarded(async () => {
      clearFeedback();
      setExportText("");
      setExportNote("");
      try {
        const env = await api.generateCards({
          source_text: content,
          qtd,
          foco_usuario: focoText,
          default_tag: tagPadrao,
        });
        setQPerguntas([]);
        setQInfo(null);
        setGenCards(env.dados.cards || []);
        setOkMsg(`${env.dados.cards.length} card(s) gerados (${env.telemetria.total_s}s).`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function handleEditGenerated(idx: number) {
    const instr = (editInputs[idx] || "").trim();
    if (!instr || !genCards[idx]) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.editCardSpec({ card: genCards[idx], instruction: instr });
        setGenCards((prev) => prev.map((c, i) => (i === idx ? env.dados.card : c)));
        setEditInputs((prev) => ({ ...prev, [idx]: "" }));
        setOkMsg(`Card ${idx + 1} atualizado.`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function handleExportStrict(download: boolean) {
    clearFeedback();
    try {
      const res = await api.exportStrict(genCards, false);
      setExportText(res.text);
      setExportNote(res.avisos.join(" "));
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
    const valid = genCards.filter((c) => !(c.violations && c.violations.length));
    if (!valid.length) {
      setError("Nenhum card válido para enviar ao Anki.");
      return;
    }
    await runGuarded(async () => {
      clearFeedback();
      try {
        const r = await sendCardsToAnki(ankiUrl, valid, deckDest);
        setOkMsg(`Enviado: ${r.added} adicionado(s), ${r.skipped} duplicado(s) ignorado(s)${r.synced ? " · AnkiWeb sincronizado." : "."}`);
      } catch (e) {
        setError(`Anki offline ou erro: ${(e as Error).message}`);
      }
    });
  }

  async function loadAcervo(q = recQuery, f = recFiltro, refresh = false) {
    await runGuarded(async () => {
      clearFeedback();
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
      }
    });
  }

  const selectedRec = recItems.find((it) => it.index === recSelIdx) || null;

  async function runRecOptimize(respostas?: Record<string, string>, forcar = false) {
    if (!selectedRec) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const env = await api.optimizeCard({
          card: selectedRec.card,
          objetivo: recObj,
          instrucao_pontual: recInstr,
          respostas_usuario: respostas,
          forcar_continuar: forcar,
        });
        setRecPerguntas(env.aguardando_respostas ? env.perguntas_pendentes : []);
        setRecCand(env.dados.card);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function approveRec() {
    if (!selectedRec || !recCand) return;
    await runGuarded(async () => {
      clearFeedback();
      try {
        const r = await api.acervoReplace(selectedRec.index, recCand, true);
        setRecCand(null);
        setRecItems((prev) => prev.map((it) => (it.index === selectedRec.index ? { ...it, card: recCand } : it)));
        if (r.enqueued_edit) onQueueChange();
        setOkMsg(`Card #${selectedRec.index} salvo${r.enqueued_edit ? " e enfileirado para o Anki Desktop." : "."}`);
      } catch (e) {
        setError((e as Error).message);
      }
    });
  }

  async function handleOneClickSync() {
    if (!queue) return;
    await runGuarded(async () => {
      clearFeedback();
      setSyncLogs(["Iniciando sincronização com AnkiConnect local..."]);
      try {
        const res = await syncQueueWithAnki(ankiUrl, queue, syncDeck);
        const nextLogs = [...res.logs];
        const { applied_answers, applied_note_ids, applied_new_fingerprints } = res.ackPayload;
        if (applied_answers.length || applied_note_ids.length || applied_new_fingerprints.length) {
          const ack = await api.ackQueue(res.ackPayload);
          setQueue(ack.queue);
          onQueueChange();
          nextLogs.push(
            `Fila confirmada no servidor: removidos ${ack.removed.respostas} resp., ${ack.removed.edicoes} ed., ${ack.removed.novos} novos.`
          );
        }
        if (res.errors > 0) {
          nextLogs.push(`ATENÇÃO: ${res.errors} item(ns) não confirmados permaneceram na fila.`);
          setError(`${res.errors} item(ns) não confirmados pelo Anki permaneceram na fila.`);
        } else {
          setOkMsg("Sincronização concluída sem erros.");
        }
        setSyncLogs(nextLogs);
      } catch (e) {
        setError(`Falha ao sincronizar: ${(e as Error).message}`);
      }
    });
  }

  async function handleOneClickPullAgenda() {
    await runGuarded(async () => {
      clearFeedback();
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
      }
    });
  }

  const cardSurface = dark ? "border-slate-800 bg-slate-900 text-slate-100" : "border-slate-200 bg-white text-slate-900";
  const inputSurface = dark
    ? "border-slate-700 bg-slate-950 text-slate-100 placeholder:text-slate-500"
    : "border-slate-200 bg-white text-slate-900 placeholder:text-slate-400";
  const subtleBtn = dark
    ? "border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700"
    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50";

  return (
    <div className="flex min-h-[calc(100dvh-4.5rem)] flex-col">
      {/* Navegação enxuta: Revisar + Criar V4 em destaque; Reciclar e Sincronizar no menu compacto */}
      <div className="mb-3 flex items-center justify-between gap-2">
        <div
          className={`flex items-center gap-1 rounded-xl border p-1 ${
            dark ? "border-slate-800 bg-slate-900" : "border-slate-200 bg-white shadow-2xs"
          }`}
        >
          <button
            type="button"
            onClick={() => setSub("revisar")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              sub === "revisar"
                ? dark
                  ? "bg-sky-600 text-white"
                  : "bg-slate-900 text-white"
                : dark
                ? "text-slate-300 hover:bg-slate-800"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            Revisar
          </button>
          <button
            type="button"
            onClick={() => setSub("criar")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              sub === "criar"
                ? dark
                  ? "bg-sky-600 text-white"
                  : "bg-slate-900 text-white"
                : dark
                ? "text-slate-300 hover:bg-slate-800"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            Criar V4
          </button>

          <div className="relative" ref={moreMenuRef}>
            <button
              type="button"
              onClick={() => setMoreOpen((v) => !v)}
              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                sub === "reciclar" || sub === "sync"
                  ? dark
                    ? "bg-sky-600 text-white"
                    : "bg-slate-900 text-white"
                  : dark
                  ? "text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                  : "text-slate-500 hover:bg-slate-100 hover:text-slate-800"
              }`}
              title="Mais ferramentas"
            >
              <MoreHorizontal className="h-3.5 w-3.5" />
              {sub === "reciclar" ? <span>Reciclar</span> : sub === "sync" ? <span>Sincronizar</span> : null}
            </button>

            {moreOpen && (
              <div
                className={`absolute left-0 z-30 mt-1.5 w-44 rounded-xl border p-1.5 shadow-xl ${
                  dark ? "border-slate-800 bg-slate-900 text-slate-100" : "border-slate-200 bg-white text-slate-800"
                }`}
              >
                <button
                  type="button"
                  onClick={() => {
                    setSub("reciclar");
                    setMoreOpen(false);
                  }}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-xs font-medium ${
                    sub === "reciclar"
                      ? dark
                        ? "bg-slate-800 text-sky-400"
                        : "bg-sky-50 text-sky-800"
                      : dark
                      ? "hover:bg-slate-800"
                      : "hover:bg-slate-50"
                  }`}
                >
                  <span>Reciclar acervo</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSub("sync");
                    setMoreOpen(false);
                  }}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-xs font-medium ${
                    sub === "sync"
                      ? dark
                        ? "bg-slate-800 text-sky-400"
                        : "bg-sky-50 text-sky-800"
                      : dark
                      ? "hover:bg-slate-800"
                      : "hover:bg-slate-50"
                  }`}
                >
                  <span>Sincronizar Anki</span>
                </button>
              </div>
            )}
          </div>
        </div>

        <label
          className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium ${
            dark ? "border-slate-800 bg-slate-900 text-slate-300" : "border-slate-200 bg-white text-slate-600"
          }`}
        >
          <input type="checkbox" checked={cardDark} onChange={(e) => setCardDark(e.target.checked)} />
          <span className="hidden sm:inline">Card escuro</span>
          <span className="sm:hidden">Escuro</span>
        </label>
      </div>

      {error && <div className="mb-3 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-800">{error}</div>}
      {okMsg && (
        <div className="mb-3 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{okMsg}</span>
        </div>
      )}

      {sub === "revisar" && (
        <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col">
          {!curEntry ? (
            <div className={`rounded-2xl border p-6 text-center text-sm ${cardSurface}`}>
              <p className={dark ? "text-slate-400" : "text-slate-500"}>
                Nenhuma agenda carregada. Abra <strong>••• → Sincronizar Anki</strong> no PC com o Anki Desktop aberto para puxar seus cards devidos em 1 clique.
              </p>
            </div>
          ) : (
            <>
              {/* Barra de progresso ultrafina no topo + seletor compacto + contador discreto */}
              <div className={`mb-2 h-[3px] w-full overflow-hidden rounded-full ${dark ? "bg-slate-800" : "bg-slate-200"}`}>
                <div
                  className="h-full bg-sky-500 transition-all duration-300"
                  style={{ width: `${(currentPosDisplay / filteredAgenda.length) * 100}%` }}
                />
              </div>

              <div className="mb-3 flex items-center justify-between gap-2">
                <select
                  className={`max-w-[65%] truncate rounded-lg border px-2.5 py-1 text-xs focus:outline-none ${inputSurface}`}
                  value={deckFilter}
                  onChange={(e) => {
                    setDeckFilter(e.target.value);
                    setRevPos(0);
                    setRevealed(false);
                    setRevOptOpen(false);
                  }}
                >
                  <option value="ALL">Todos ({agendaCards.length})</option>
                  {decksInAgenda.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
                <span className={`text-xs font-medium tabular-nums ${dark ? "text-slate-400" : "text-slate-500"}`}>
                  {currentPosDisplay}/{filteredAgenda.length}
                  {agendaData ? ` · ${agendaData.slice(5)}` : ""}
                </span>
              </div>

              {/* Card de revisão com respiro e leitura limpa */}
              <div className="flex-1 pb-4">
                <FlashcardV4Preview card={curEntry.card} dark={cardDark} showBack={revealed} />

                {/* Botão discreto para abrir painel recolhido de otimização V4 */}
                {revealed && (
                  <div className="mt-3">
                    {!revOptOpen ? (
                      <div className="flex justify-center">
                        <button
                          type="button"
                          onClick={() => setRevOptOpen(true)}
                          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[11px] font-medium transition ${
                            dark
                              ? "border-slate-800 bg-slate-900/80 text-slate-400 hover:border-slate-700 hover:text-sky-300"
                              : "border-slate-200 bg-white/90 text-slate-500 hover:border-sky-200 hover:text-sky-700"
                          }`}
                        >
                          <Wand2 className="h-3 w-3" />
                          <span>Otimizar este card para V4</span>
                        </button>
                      </div>
                    ) : (
                      <div className={`rounded-2xl border p-4 ${cardSurface}`}>
                        <div className="mb-2.5 flex items-center justify-between">
                          <span className="text-xs font-semibold">Otimizar este card para V4</span>
                          <button
                            type="button"
                            onClick={() => setRevOptOpen(false)}
                            className={`text-xs ${dark ? "text-slate-400 hover:text-slate-200" : "text-slate-500 hover:text-slate-800"}`}
                          >
                            Recolher
                          </button>
                        </div>
                        <div className="flex gap-2">
                          <input
                            className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                            value={revOptInstr}
                            onChange={(e) => setRevOptInstr(e.target.value)}
                            placeholder="O que melhorar? (opcional)"
                          />
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => runRevOptimize()}
                            className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                          >
                            {busy ? "Gerando..." : "Gerar V4"}
                          </button>
                        </div>
                        <div className="mt-3">
                          <PerguntasCard
                            perguntas={revPerguntas}
                            loading={busy}
                            onSubmit={(r) => runRevOptimize(r, false)}
                            onSkip={() => runRevOptimize({}, true)}
                          />
                        </div>
                        {revOptDraft && (
                          <div className="mt-3 space-y-2.5">
                            <FlashcardV4Compare original={curEntry.card} updated={revOptDraft} dark={cardDark} />
                            <div className="flex gap-2">
                              <button
                                type="button"
                                disabled={busy}
                                onClick={approveRevOptimize}
                                className="rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                              >
                                Aprovar e enfileirar edição
                              </button>
                              <button
                                type="button"
                                onClick={() => setRevOptDraft(null)}
                                className={`rounded-lg border px-3 py-2 text-xs font-medium ${subtleBtn}`}
                              >
                                Descartar
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Barra de ação fixa na base da tela ao alcance do polegar */}
              <div
                className={`sticky bottom-0 z-20 -mx-3 mt-auto border-t px-3 pt-2.5 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur-md sm:mx-0 sm:rounded-2xl sm:border sm:px-3 ${
                  dark ? "border-slate-800/90 bg-slate-950/90" : "border-slate-200/90 bg-slate-50/95"
                }`}
              >
                {!revealed ? (
                  <div className="grid grid-cols-4 gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setRevealed(true)}
                      className="col-span-3 min-h-[48px] rounded-xl bg-sky-600 py-3 text-sm font-semibold text-white shadow-xs transition active:scale-[0.99] hover:bg-sky-700 disabled:opacity-50"
                    >
                      Mostrar resposta
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setRevPos((p) => (p + 1) % filteredAgenda.length);
                        setRevOptDraft(null);
                        setRevOptOpen(false);
                      }}
                      className={`min-h-[48px] rounded-xl border py-3 text-xs font-semibold ${subtleBtn}`}
                    >
                      Pular
                    </button>
                  </div>
                ) : (
                  <div className="grid grid-cols-4 gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => answerCurrent(1)}
                      className={`min-h-[48px] rounded-xl border py-3 text-xs font-semibold transition active:scale-[0.98] disabled:opacity-50 ${
                        dark
                          ? "border-red-900/70 bg-red-950/50 text-red-300 hover:bg-red-900/60"
                          : "border-red-200 bg-red-50 text-red-700 hover:bg-red-100"
                      }`}
                    >
                      Errei
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => answerCurrent(2)}
                      className={`min-h-[48px] rounded-xl border py-3 text-xs font-semibold transition active:scale-[0.98] disabled:opacity-50 ${
                        dark
                          ? "border-amber-900/60 bg-amber-950/40 text-amber-300 hover:bg-amber-900/50"
                          : "border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100"
                      }`}
                    >
                      Difícil
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => answerCurrent(3)}
                      className="min-h-[48px] rounded-xl bg-sky-600 py-3 text-xs font-semibold text-white transition active:scale-[0.98] hover:bg-sky-700 disabled:opacity-50"
                    >
                      Bom
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => answerCurrent(4)}
                      className={`min-h-[48px] rounded-xl border py-3 text-xs font-semibold transition active:scale-[0.98] disabled:opacity-50 ${
                        dark
                          ? "border-emerald-900/60 bg-emerald-950/40 text-emerald-300 hover:bg-emerald-900/50"
                          : "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                      }`}
                    >
                      Fácil
                    </button>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {sub === "criar" && (
        <div className="space-y-4">
          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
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
                    createMode === m
                      ? dark
                        ? "border-sky-500 bg-sky-950 text-sky-200"
                        : "border-sky-600 bg-sky-50 text-sky-800"
                      : subtleBtn
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>

            <div className="mb-3 grid grid-cols-1 gap-3 sm:grid-cols-4">
              <div className="sm:col-span-3">
                <label className="mb-1 block text-xs font-semibold opacity-80">Tag padrão</label>
                <input
                  className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`}
                  value={tagPadrao}
                  onChange={(e) => setTagPadrao(e.target.value)}
                  placeholder="Ex.: Cardiologia::SCA"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold opacity-80">Qtd.</label>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={qtd}
                  onChange={(e) => setQtd(Number(e.target.value) || 3)}
                  className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`}
                />
              </div>
            </div>

            {createMode === "foto" && (
              <div className="space-y-3">
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="w-full text-xs opacity-80"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    setQFile(f);
                    setQPreviewUrl(f ? URL.createObjectURL(f) : "");
                    setQPerguntas([]);
                  }}
                />
                {qPreviewUrl && <img src={qPreviewUrl} alt="Questão" className="max-h-72 rounded-xl border border-slate-200" />}
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <input className={`rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={qGab} onChange={(e) => setQGab(e.target.value)} placeholder="Gabarito (ex.: C)" />
                  <input className={`rounded-lg border px-3 py-2 text-xs sm:col-span-2 ${inputSurface}`} value={qFoco} onChange={(e) => setQFoco(e.target.value)} placeholder="Ponto que achou mais interessante (opcional)" />
                </div>
                <button
                  type="button"
                  disabled={busy || !qFile}
                  onClick={() => runQuestionImage()}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                >
                  <Sparkles className="h-4 w-4" />
                  {busy ? "Analisando questão..." : "Analisar questão e gerar cards V4"}
                </button>
              </div>
            )}

            {createMode === "texto" && (
              <div className="space-y-2.5">
                <textarea
                  rows={6}
                  className={`w-full rounded-xl border px-3.5 py-2.5 text-sm ${inputSurface}`}
                  value={srcText}
                  onChange={(e) => setSrcText(e.target.value)}
                  placeholder="Cole o resumo ou trecho..."
                />
                <input className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Orientação opcional" />
                <button type="button" disabled={busy || !srcText.trim()} onClick={() => runTextGenerate(srcText)} className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4"}
                </button>
              </div>
            )}

            {createMode === "tema" && (
              <div className="space-y-2.5">
                <input className={`w-full rounded-xl border px-3.5 py-2.5 text-sm ${inputSurface}`} value={temaText} onChange={(e) => setTemaText(e.target.value)} placeholder="Ex.: Diagnóstico e conduta no IAM de VD" />
                <input className={`w-full rounded-lg border px-3 py-2 text-xs ${inputSurface}`} value={focoText} onChange={(e) => setFocoText(e.target.value)} placeholder="Foco opcional (ex.: nível SUS-SP / ENARE)" />
                <button type="button" disabled={busy || !temaText.trim()} onClick={() => runTextGenerate(`Tema: ${temaText}`)} className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                  {busy ? "Gerando cards V4..." : "Gerar flashcards V4 do tema"}
                </button>
              </div>
            )}

            {createMode === "pdf" && (
              <div className="space-y-2.5">
                <input
                  type="file"
                  accept="application/pdf"
                  className="w-full text-xs opacity-80"
                  onChange={async (e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    await runGuarded(async () => {
                      try {
                        const r = await api.pdfChunks(f);
                        setPdfChunks(r.chunks);
                        setPdfSelected(r.chunks.length ? [0] : []);
                      } catch (err) {
                        setError((err as Error).message);
                      }
                    });
                  }}
                />
                {pdfChunks.length > 0 && (
                  <div className={`max-h-40 space-y-1 overflow-y-auto rounded-lg border p-2.5 ${inputSurface}`}>
                    {pdfChunks.map((c) => (
                      <label key={c.index} className="flex cursor-pointer items-center gap-2 text-xs">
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
                  className="w-full rounded-xl bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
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
                <span className="text-sm font-bold">Cards gerados ({genCards.length})</span>
                <button type="button" onClick={() => { setGenCards([]); setQInfo(null); setExportText(""); setExportNote(""); }} className="text-xs font-medium opacity-70 hover:opacity-100">
                  Limpar lista
                </button>
              </div>

              {genCards.map((c, i) => (
                <div key={i} className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                  <div className="mb-2 flex items-center justify-between text-xs opacity-75">
                    <span className="font-semibold uppercase tracking-wider text-sky-600">Card {i + 1} · {c.origem || "V4"}</span>
                    <button type="button" onClick={() => setGenCards((prev) => prev.filter((_, idx) => idx !== i))} className="hover:text-red-500">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <FlashcardV4Preview card={c} dark={cardDark} showBack />
                  <div className="mt-3 flex gap-2">
                    <input
                      className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`}
                      value={editInputs[i] || ""}
                      onChange={(e) => setEditInputs((prev) => ({ ...prev, [i]: e.target.value }))}
                      placeholder="Pedir alteração pontual (ex.: tirar item 2, trocar para tabela...)"
                    />
                    <button type="button" disabled={busy} onClick={() => handleEditGenerated(i)} className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${subtleBtn}`}>
                      Ajustar
                    </button>
                  </div>
                </div>
              ))}

              <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                <label className="mb-1 block text-xs font-semibold opacity-80">Baralho de destino</label>
                <input className={`mb-3 w-full rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`} value={deckDest} onChange={(e) => setDeckDest(e.target.value)} />
                <div className="flex flex-wrap gap-2">
                  <button type="button" disabled={busy} onClick={handleSendDirect} className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                    <Send className="h-3.5 w-3.5" />
                    Enviar ao Anki Desktop
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      runGuarded(async () => {
                        clearFeedback();
                        try {
                          const r = await api.enqueueNew(genCards, deckDest);
                          onQueueChange();
                          setOkMsg(`${r.added} card(s) salvo(s) na Fila Mobile.`);
                        } catch (e) {
                          setError((e as Error).message);
                        }
                      })
                    }
                    className={`rounded-xl border px-3.5 py-2 text-xs font-medium disabled:opacity-50 ${subtleBtn}`}
                  >
                    Salvar na Fila Mobile
                  </button>
                  <button type="button" onClick={() => handleExportStrict(true)} className={`inline-flex items-center gap-1 rounded-xl border px-3.5 py-2 text-xs font-medium ${subtleBtn}`}>
                    <Download className="h-3.5 w-3.5" />
                    Baixar .txt AnkiDroid
                  </button>
                  <button type="button" onClick={() => handleExportStrict(false)} className={`rounded-xl border px-3.5 py-2 text-xs font-medium ${subtleBtn}`}>
                    Ver bloco |
                  </button>
                </div>

                {exportNote && <p className="mt-2 text-xs text-amber-600">{exportNote}</p>}

                {exportText && (
                  <div className="mt-3">
                    <div className="mb-1 flex items-center justify-between text-xs opacity-70">
                      <span>1 card por linha · separador exclusivo ` | `</span>
                      <button type="button" onClick={() => navigator.clipboard.writeText(exportText)} className="inline-flex items-center gap-1 font-semibold text-sky-600">
                        <Clipboard className="h-3 w-3" /> Copiar tudo
                      </button>
                    </div>
                    <pre className={`max-h-56 overflow-auto rounded-lg border p-3 font-mono text-xs ${inputSurface}`}>{exportText}</pre>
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
            <div className={`rounded-2xl border p-6 shadow-2xs ${cardSurface}`}>
              <p className="mb-3 text-xs opacity-75">O acervo completo só é carregado sob demanda para manter a navegação instantânea.</p>
              <button type="button" disabled={busy} onClick={() => loadAcervo("", "todos", true)} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                {busy ? "Carregando acervo..." : "Carregar acervo da nuvem"}
              </button>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className={`rounded-xl border p-3.5 ${cardSurface}`}><div className="text-xs opacity-65">Total</div><div className="mt-1 text-xl font-bold">{acervoSummary.total}</div></div>
                <div className={`rounded-xl border p-3.5 ${cardSurface}`}><div className="text-xs opacity-65">Longos (&gt; 580)</div><div className="mt-1 text-xl font-bold">{acervoSummary.issue_counts.LONG_TOTAL || 0}</div></div>
                <div className={`rounded-xl border p-3.5 ${cardSurface}`}><div className="text-xs opacity-65">HTML quebrado</div><div className="mt-1 text-xl font-bold">{acervoSummary.issue_counts.UNBALANCED_HTML || 0}</div></div>
                <div className={`rounded-xl border p-3.5 ${cardSurface}`}><div className="text-xs opacity-65">Sem tags</div><div className="mt-1 text-xl font-bold">{acervoSummary.issue_counts.NO_TAGS || 0}</div></div>
              </div>

              <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                <div className="mb-3 flex flex-wrap gap-2">
                  <div className="relative min-w-[200px] flex-1">
                    <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 opacity-50" />
                    <input className={`w-full rounded-xl border py-2 pr-3 pl-9 text-xs ${inputSurface}`} value={recQuery} onChange={(e) => setRecQuery(e.target.value)} placeholder="Busca rápida FTS5..." />
                  </div>
                  <select className={`rounded-xl border px-3 py-2 text-xs ${inputSurface}`} value={recFiltro} onChange={(e) => setRecFiltro(e.target.value)}>
                    <option value="todos">Todos</option>
                    <option value="longos">Longos (&gt; 500 chars)</option>
                    <option value="curtos">Curtos (&lt; 120 chars)</option>
                    <option value="html_quebrado">HTML quebrado</option>
                    <option value="com_imagem">Com imagem</option>
                    <option value="sem_tags">Sem tags</option>
                  </select>
                  <button type="button" disabled={busy} onClick={() => loadAcervo(recQuery, recFiltro, false)} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700">Filtrar</button>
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
                            active
                              ? dark
                                ? "border-sky-500 bg-sky-950/30 ring-1 ring-sky-700"
                                : "border-sky-600 bg-sky-50/40 ring-1 ring-sky-200"
                              : cardSurface
                          }`}
                        >
                          <div className="mb-1.5 flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded-md bg-sky-500/15 px-2 py-0.5 text-[11px] font-bold text-sky-600">#{it.index}</span>
                              <span className="rounded-md bg-slate-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider opacity-75">
                                {it.total_len} chars
                              </span>
                              {it.has_image && <ImageIcon className="h-3.5 w-3.5 text-amber-500" />}
                            </div>
                            <span className="inline-flex items-center gap-0.5 text-xs font-semibold text-sky-600">
                              Abrir <ArrowRight className="h-3 w-3" />
                            </span>
                          </div>
                          <div className="line-clamp-2 text-xs font-medium">{it.preview || "(Frente apenas com imagem)"}</div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              <details className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                <summary className="cursor-pointer text-xs font-semibold">Detectar possíveis duplicados (trigramas)</summary>
                <button type="button" disabled={busy} onClick={async () => setDups((await api.acervoDuplicates()).pairs)} className={`mt-2 rounded-lg border px-3 py-1.5 text-xs font-medium ${subtleBtn}`}>
                  Buscar duplicados (≥ 85%)
                </button>
                <div className="mt-2 space-y-1">
                  {dups.map((p, i) => (
                    <div key={i} className="text-xs opacity-80">
                      <strong>{Math.round(p.similarity * 100)}%</strong> · #{p.index_a}: {p.preview_a} || #{p.index_b}: {p.preview_b}
                    </div>
                  ))}
                </div>
              </details>

              {selectedRec && (
                <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
                  <div className="mb-3 flex flex-wrap gap-2">
                    <select className={`rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`} value={recObj} onChange={(e) => setRecObj(e.target.value)}>
                      <option value="equilibrar">Equilibrar</option>
                      <option value="compactar">Compactar</option>
                      <option value="detalhar">Detalhar</option>
                    </select>
                    <input className={`min-w-[200px] flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`} value={recInstr} onChange={(e) => setRecInstr(e.target.value)} placeholder="Instrução pontual (opcional)" />
                    <button type="button" disabled={busy} onClick={() => runRecOptimize()} className="rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                      {busy ? "Gerando..." : "Gerar versão V4"}
                    </button>
                  </div>

                  <PerguntasCard perguntas={recPerguntas} loading={busy} onSubmit={(r) => runRecOptimize(r, false)} onSkip={() => runRecOptimize({}, true)} />

                  {recCand ? (
                    <div className="space-y-3">
                      <FlashcardV4Compare original={selectedRec.card} updated={recCand} dark={cardDark} />
                      <div className="flex gap-2">
                        <input className={`flex-1 rounded-lg border px-3 py-1.5 text-xs ${inputSurface}`} value={recRefino} onChange={(e) => setRecRefino(e.target.value)} placeholder="Refino fino..." />
                        <button
                          type="button"
                          disabled={busy || !recRefino.trim()}
                          onClick={() =>
                            runGuarded(async () => {
                              try {
                                const env = await api.editCardSpec({ card: recCand, instruction: recRefino });
                                setRecCand(env.dados.card);
                                setRecRefino("");
                              } catch (e) {
                                setError((e as Error).message);
                              }
                            })
                          }
                          className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${subtleBtn}`}
                        >
                          Refinar
                        </button>
                      </div>
                      <div className="flex gap-2">
                        <button type="button" disabled={busy} onClick={approveRec} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">Aprovar e salvar no acervo</button>
                        <button type="button" onClick={() => setRecCand(null)} className={`rounded-xl border px-3.5 py-2 text-xs font-medium ${subtleBtn}`}>Descartar</button>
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
            <div className={`rounded-xl border p-4 ${cardSurface}`}><div className="text-xs opacity-65">Respostas pendentes</div><div className="mt-1 text-2xl font-bold">{queue?.respostas_pendentes.length ?? "-"}</div></div>
            <div className={`rounded-xl border p-4 ${cardSurface}`}><div className="text-xs opacity-65">Edições pendentes</div><div className="mt-1 text-2xl font-bold">{queue?.edicoes_pendentes.length ?? "-"}</div></div>
            <div className={`rounded-xl border p-4 ${cardSurface}`}><div className="text-xs opacity-65">Novos pendentes</div><div className="mt-1 text-2xl font-bold">{queue?.novos_pendentes.length ?? "-"}</div></div>
          </div>

          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="text-sm font-bold">1. Sincronizar Fila Mobile → Anki Desktop (1 clique)</div>
            <p className="mt-1 mb-3 text-xs opacity-70">Aplica respostas, atualiza notas preservando SM-2/FSRS e remove do servidor apenas os itens confirmados pelo Anki.</p>
            <div className="flex flex-wrap gap-2">
              <input className={`min-w-[200px] flex-1 rounded-xl border px-3 py-2 text-xs ${inputSurface}`} value={syncDeck} onChange={(e) => setSyncDeck(e.target.value)} />
              <button
                type="button"
                disabled={busy || !queue || queue.respostas_pendentes.length + queue.edicoes_pendentes.length + queue.novos_pendentes.length === 0}
                onClick={handleOneClickSync}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-40"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {busy ? "Sincronizando..." : "Sincronizar fila agora"}
              </button>
            </div>
            {syncLogs.length > 0 && <pre className={`mt-3 rounded-lg border p-3 font-mono text-xs ${inputSurface}`}>{syncLogs.join("\n")}</pre>}
          </div>

          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="mb-3 text-sm font-bold">2. Puxar agenda de hoje (Anki Desktop → Nuvem em 1 clique)</div>
            <div className="flex flex-wrap gap-2">
              <select className={`min-w-[200px] flex-1 rounded-xl border px-3 py-2 text-xs ${inputSurface}`} value={pullDeck} onChange={(e) => setPullDeck(e.target.value)}>
                <option value="ALL">Todos os baralhos</option>
                {localDecks.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
              <button type="button" disabled={busy} onClick={handleOneClickPullAgenda} className="rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                {busy ? "Puxando..." : "Puxar is:due para o celular"}
              </button>
            </div>
          </div>

          <div className={`rounded-2xl border p-4 shadow-2xs ${cardSurface}`}>
            <div className="mb-2 text-sm font-bold">3. Atualizar acervo pesquisável (.apkg ou .json)</div>
            <input
              type="file"
              accept=".apkg,.json"
              className="w-full text-xs opacity-80"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                await runGuarded(async () => {
                  clearFeedback();
                  try {
                    const r = await api.acervoImport(f);
                    setAcervoSummary(null);
                    setOkMsg(`Acervo importado com ${r.count} cards.`);
                  } catch (err) {
                    setError((err as Error).message);
                  }
                });
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
