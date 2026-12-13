"""Ponte browser -> AnkiConnect local (127.0.0.1:8765) preservando histórico SM-2/FSRS."""
from __future__ import annotations

import html
import json
from typing import Any

import streamlit.components.v1 as components

from core.anki_tools import sanitize_tags
from core.config import get_anki_connect_url
from ui.theme import get_palette


def _safe_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def _widget_css(dark: bool, accent: str) -> str:
    p = get_palette(dark=dark, accent=accent)
    return (
        "<style>"
        "*{box-sizing:border-box;font-family:system-ui,-apple-system,sans-serif;}"
        f"body{{margin:0;padding:0;background:transparent;color:{p['text']};}}"
        f".box{{background:{p['surface']};border:1px solid {p['border']};border-radius:10px;padding:12px 14px;font-size:13px;}}"
        ".row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;}"
        f".muted{{color:{p['muted']};font-size:12px;}}"
        f".badge{{display:inline-flex;align-items:center;gap:6px;padding:3px 9px;border-radius:999px;font-size:12px;font-weight:500;background:{p['surface_alt']};border:1px solid {p['border']};}}"
        ".dot{width:8px;height:8px;border-radius:50%;background:#94A3B8;}"
        ".dot.ok{background:#16A34A;}.dot.err{background:#DC2626;}"
        f"select,button{{font-size:13px;border-radius:8px;padding:7px 12px;border:1px solid {p['border']};background:{p['surface_alt']};color:{p['text']};cursor:pointer;}}"
        f"button.primary{{background:{p['accent']};color:#FFFFFF;border-color:{p['accent']};font-weight:600;}}"
        "button:disabled{opacity:0.55;cursor:not-allowed;}"
        f".log{{margin-top:8px;font-size:12px;color:{p['muted']};line-height:1.45;white-space:pre-line;}}"
        "</style>"
    )


_ANKI_HELPER_JS = """
const SAFE_ACTIONS = new Set([
  'version', 'deckNames', 'createDeck', 'modelNames', 'modelFieldNames',
  'addNotes', 'findCards', 'cardsInfo', 'findNotes', 'notesInfo',
  'updateNoteFields', 'addTags', 'answerCards', 'sync'
]);
async function anki(url, action, params = {}) {
  if (!SAFE_ACTIONS.has(action)) throw new Error('Ação bloqueada: ' + action);
  const res = await fetch(url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action, version: 6, params})
  });
  const data = await res.json();
  if (data.error) throw new Error(data.error);
  return data.result;
}
async function resolveBasicModelAndFields(url) {
  const models = await anki(url, 'modelNames');
  const preferred = models.find(m => /^b[aá]sico$/i.test(m))
    || models.find(m => /^basic$/i.test(m))
    || models.find(m => /b[aá]sico|basic/i.test(m))
    || models[0];
  if (!preferred) throw new Error('Nenhum tipo de nota encontrado no Anki.');
  let fieldNames = [];
  try {
    fieldNames = await anki(url, 'modelFieldNames', {modelName: preferred});
  } catch (e) {}
  if (fieldNames.length >= 2) {
    return {modelName: preferred, frontField: fieldNames[0], backField: fieldNames[1]};
  }
  const isPt = /b[aá]sico/i.test(preferred);
  return {modelName: preferred, frontField: isPt ? 'Frente' : 'Front', backField: isPt ? 'Verso' : 'Back'};
}
"""


def build_status_badge_html(
    *, anki_url: str | None = None, dark: bool = False, accent: str = "#0284C7"
) -> str:
    target = (anki_url or get_anki_connect_url()).rstrip("/")
    tpl = """<!doctype html><html><head><meta charset="utf-8">%%CSS%%</head><body>
    <div class="box" style="padding:7px 10px;">
      <span class="badge"><span id="dot" class="dot"></span><span id="lbl">Verificando Anki...</span></span>
    </div>
    <script>
      %%HELPER%%
      anki(%%URL%%, 'version')
        .then(v => {
          document.getElementById('dot').className = 'dot ok';
          document.getElementById('lbl').textContent = 'Anki online (v' + v + ')';
        })
        .catch(() => {
          document.getElementById('dot').className = 'dot err';
          document.getElementById('lbl').textContent = 'Anki offline neste navegador';
        });
    </script></body></html>"""
    return (
        tpl.replace("%%CSS%%", _widget_css(dark, accent))
        .replace("%%HELPER%%", _ANKI_HELPER_JS)
        .replace("%%URL%%", _safe_json(target))
    )


def render_anki_status_badge(
    *, anki_url: str | None = None, dark: bool = False, accent: str = "#0284C7"
) -> None:
    components.html(build_status_badge_html(anki_url=anki_url, dark=dark, accent=accent), height=44)


def build_send_bridge_html(
    cards: list[dict[str, Any]],
    *,
    default_deck: str = "Residência Médica",
    anki_url: str | None = None,
    dark: bool = False,
    accent: str = "#0284C7",
) -> str:
    normalized = [
        {"frente": str(c.get("frente", "")), "verso": str(c.get("verso", "")), "tags": sanitize_tags(c.get("tags"))}
        for c in cards
        if str(c.get("frente", "")).strip()
    ]
    target = (anki_url or get_anki_connect_url()).rstrip("/")
    tpl = """<!doctype html><html><head><meta charset="utf-8">%%CSS%%</head><body>
    <div class="box">
      <div class="row">
        <div>
          <strong>Enviar %%COUNT%% card(s) ao Anki Desktop</strong>
          <div class="muted">Detecta automaticamente Frente/Verso ou Front/Back · %%URL_TXT%%</div>
        </div>
        <div class="row">
          <select id="deckSel"><option>Carregando baralhos...</option></select>
          <button id="sendBtn" class="primary" disabled>Enviar ao Anki</button>
        </div>
      </div>
      <div id="status" class="log"></div>
    </div>
    <script>
      %%HELPER%%
      const URL = %%URL%%;
      const CARDS = %%CARDS%%;
      const DEFAULT_DECK = %%DECK%%;
      const deckSel = document.getElementById('deckSel');
      const sendBtn = document.getElementById('sendBtn');
      const statusEl = document.getElementById('status');

      (async () => {
        try {
          const decks = await anki(URL, 'deckNames');
          const list = decks.includes(DEFAULT_DECK) ? decks : [DEFAULT_DECK, ...decks];
          deckSel.innerHTML = '';
          for (const d of list) {
            const opt = document.createElement('option');
            opt.value = d; opt.textContent = d;
            if (d === DEFAULT_DECK) opt.selected = true;
            deckSel.appendChild(opt);
          }
          sendBtn.disabled = CARDS.length === 0;
        } catch (e) {
          deckSel.innerHTML = '<option>Anki offline</option>';
          statusEl.textContent = 'Abra o Anki Desktop com AnkiConnect para enviar direto, ou salve na Fila Mobile.';
        }
      })();

      sendBtn.addEventListener('click', async () => {
        sendBtn.disabled = true;
        statusEl.textContent = 'Resolvendo tipo de nota e enviando...';
        try {
          const deckName = deckSel.value;
          await anki(URL, 'createDeck', {deck: deckName});
          const meta = await resolveBasicModelAndFields(URL);
          const notes = CARDS.map(c => ({
            deckName,
            modelName: meta.modelName,
            fields: {[meta.frontField]: c.frente, [meta.backField]: c.verso},
            options: {allowDuplicate: false, duplicateScope: 'deck'},
            tags: c.tags
          }));
          const ids = await anki(URL, 'addNotes', {notes});
          const ok = (ids || []).filter(Boolean).length;
          const dup = notes.length - ok;
          let syncMsg = '';
          try { await anki(URL, 'sync'); syncMsg = ' · AnkiWeb sincronizado.'; } catch (_) {}
          statusEl.textContent = `Concluído (${meta.modelName}): ${ok} adicionado(s), ${dup} duplicado(s) ignorado(s)${syncMsg}`;
        } catch (err) {
          statusEl.textContent = 'Falha ao enviar: ' + err.message;
        } finally {
          sendBtn.disabled = false;
        }
      });
    </script></body></html>"""
    return (
        tpl.replace("%%CSS%%", _widget_css(dark, accent))
        .replace("%%HELPER%%", _ANKI_HELPER_JS)
        .replace("%%COUNT%%", str(len(normalized)))
        .replace("%%URL_TXT%%", html.escape(target))
        .replace("%%URL%%", _safe_json(target))
        .replace("%%CARDS%%", _safe_json(normalized))
        .replace("%%DECK%%", _safe_json(default_deck))
    )


def render_anki_send_bridge(
    cards: list[dict[str, Any]],
    *,
    default_deck: str = "Residência Médica",
    anki_url: str | None = None,
    dark: bool = False,
    accent: str = "#0284C7",
) -> None:
    components.html(
        build_send_bridge_html(cards, default_deck=default_deck, anki_url=anki_url, dark=dark, accent=accent),
        height=118,
    )


def build_queue_sync_bridge_html(
    queue: dict[str, Any],
    *,
    default_deck: str = "Residência Médica",
    anki_url: str | None = None,
    dark: bool = False,
    accent: str = "#0284C7",
) -> str:
    """Aplica respostas, edições (lendo campos reais via notesInfo) e novos cards no Anki Desktop."""
    respostas = list(queue.get("respostas_pendentes") or [])
    edicoes = list(queue.get("edicoes_pendentes") or [])
    novos = list(queue.get("novos_pendentes") or [])
    total = len(respostas) + len(edicoes) + len(novos)
    target = (anki_url or get_anki_connect_url()).rstrip("/")

    tpl = """<!doctype html><html><head><meta charset="utf-8">%%CSS%%</head><body>
    <div class="box">
      <div class="row">
        <div>
          <strong>Aplicar Fila Mobile no Anki Desktop (%%TOTAL%% item(ns))</strong>
          <div class="muted">%%NR%% resposta(s) · %%NE%% edição(ões) · %%NN%% novo(s) · Preserva histórico SM-2/FSRS</div>
        </div>
        <button id="syncBtn" class="primary" %%DISABLED%%>Sincronizar fila agora</button>
      </div>
      <div id="log" class="log"></div>
    </div>
    <script>
      %%HELPER%%
      const URL = %%URL%%;
      const QUEUE = %%QUEUE%%;
      const DEFAULT_DECK = %%DECK%%;
      const btn = document.getElementById('syncBtn');
      const logEl = document.getElementById('log');
      const appendLog = (msg) => { logEl.textContent = (logEl.textContent ? logEl.textContent + '\\n' : '') + msg; };

      btn.addEventListener('click', async () => {
        btn.disabled = true;
        logEl.textContent = '';
        let errors = 0;
        try {
          const ver = await anki(URL, 'version');
          appendLog('Conectado ao AnkiConnect v' + ver + '.');

          const ans = (QUEUE.respostas_pendentes || [])
            .filter(r => r && r.card_id)
            .map(r => ({cardId: Number(r.card_id), ease: Number(r.ease || 3)}));
          if (ans.length) {
            await anki(URL, 'answerCards', {answers: ans});
            appendLog('Respostas aplicadas: ' + ans.length + '.');
          }

          const edits = (QUEUE.edicoes_pendentes || []).filter(e => e && e.note_id);
          if (edits.length) {
            const ids = edits.map(e => Number(e.note_id));
            const infos = await anki(URL, 'notesInfo', {notes: ids});
            const byId = new Map((infos || []).map(n => [Number(n.noteId), n]));
            let okEd = 0;
            const tagged = [];
            for (const ed of edits) {
              const nid = Number(ed.note_id);
              const info = byId.get(nid);
              if (!info || !info.fields) {
                errors++;
                appendLog('Nota não encontrada no Anki (note_id=' + nid + ').');
                continue;
              }
              const ordered = Object.entries(info.fields)
                .sort((a, b) => (a[1].order ?? 0) - (b[1].order ?? 0))
                .map(x => x[0]);
              if (ordered.length < 2) {
                errors++;
                appendLog('Nota com menos de 2 campos (note_id=' + nid + ').');
                continue;
              }
              const fields = {[ordered[0]]: String(ed.frente || ''), [ordered[1]]: String(ed.verso || '')};
              await anki(URL, 'updateNoteFields', {note: {id: nid, fields}});
              tagged.push(nid);
              okEd++;
            }
            if (tagged.length) {
              try { await anki(URL, 'addTags', {notes: tagged, tags: 'Reciclado_V4'}); } catch (_) {}
            }
            appendLog('Edições aplicadas: ' + okEd + '/' + edits.length + '.');
          }

          const novos = (QUEUE.novos_pendentes || []).filter(c => c && c.frente);
          if (novos.length) {
            await anki(URL, 'createDeck', {deck: DEFAULT_DECK});
            const meta = await resolveBasicModelAndFields(URL);
            const notes = novos.map(c => ({
              deckName: c.deck || DEFAULT_DECK,
              modelName: meta.modelName,
              fields: {[meta.frontField]: String(c.frente), [meta.backField]: String(c.verso || '')},
              options: {allowDuplicate: false, duplicateScope: 'deck'},
              tags: Array.isArray(c.tags) ? c.tags : []
            }));
            const added = await anki(URL, 'addNotes', {notes});
            const okNew = (added || []).filter(Boolean).length;
            appendLog('Novos cards adicionados: ' + okNew + '/' + novos.length + '.');
          }

          try {
            await anki(URL, 'sync');
            appendLog('AnkiWeb sincronizado.');
          } catch (se) {
            appendLog('Aviso: sync com AnkiWeb não concluído (' + se.message + ').');
          }

          if (errors === 0) {
            appendLog('Tudo aplicado com sucesso. Agora clique em "Confirmar e limpar fila" abaixo.');
          } else {
            appendLog('Concluído com ' + errors + ' alerta(s). Revise antes de limpar a fila.');
          }
        } catch (err) {
          appendLog('Erro: ' + err.message + '. Nenhum dado da fila na nuvem foi apagado.');
        } finally {
          btn.disabled = false;
        }
      });
    </script></body></html>"""
    return (
        tpl.replace("%%CSS%%", _widget_css(dark, accent))
        .replace("%%HELPER%%", _ANKI_HELPER_JS)
        .replace("%%TOTAL%%", str(total))
        .replace("%%NR%%", str(len(respostas)))
        .replace("%%NE%%", str(len(edicoes)))
        .replace("%%NN%%", str(len(novos)))
        .replace("%%DISABLED%%", "disabled" if total == 0 else "")
        .replace("%%URL%%", _safe_json(target))
        .replace("%%QUEUE%%", _safe_json({"respostas_pendentes": respostas, "edicoes_pendentes": edicoes, "novos_pendentes": novos}))
        .replace("%%DECK%%", _safe_json(default_deck))
    )


def render_anki_queue_sync_bridge(
    queue: dict[str, Any],
    *,
    default_deck: str = "Residência Médica",
    anki_url: str | None = None,
    dark: bool = False,
    accent: str = "#0284C7",
) -> None:
    components.html(
        build_queue_sync_bridge_html(queue, default_deck=default_deck, anki_url=anki_url, dark=dark, accent=accent),
        height=175,
        scrolling=True,
    )


def build_pull_today_bridge_html(
    *, anki_url: str | None = None, limit: int = 300, dark: bool = False, accent: str = "#0284C7"
) -> str:
    """Exporta agenda de hoje (is:due) do Anki Desktop para JSON para upload no site."""
    target = (anki_url or get_anki_connect_url()).rstrip("/")
    tpl = """<!doctype html><html><head><meta charset="utf-8">%%CSS%%</head><body>
    <div class="box">
      <div class="row">
        <div>
          <strong>Puxar agenda de hoje (is:due) do Anki Desktop</strong>
          <div class="muted">Gera o arquivo agenda_hoje.json pelo navegador para enviar abaixo</div>
        </div>
        <div class="row">
          <select id="deckSel"><option value="ALL">Todos os Baralhos</option></select>
          <button id="pullBtn" class="primary">Baixar agenda (.json)</button>
        </div>
      </div>
      <div id="status" class="log"></div>
    </div>
    <script>
      %%HELPER%%
      const URL = %%URL%%;
      const LIMIT = %%LIMIT%%;
      const deckSel = document.getElementById('deckSel');
      const pullBtn = document.getElementById('pullBtn');
      const statusEl = document.getElementById('status');

      (async () => {
        try {
          const decks = await anki(URL, 'deckNames');
          for (const d of decks) {
            const opt = document.createElement('option');
            opt.value = d; opt.textContent = d;
            deckSel.appendChild(opt);
          }
        } catch (_) {
          pullBtn.disabled = true;
          statusEl.textContent = 'Abra o Anki Desktop com AnkiConnect no PC para puxar a agenda.';
        }
      })();

      pullBtn.addEventListener('click', async () => {
        pullBtn.disabled = true;
        statusEl.textContent = 'Consultando cards devidos...';
        try {
          const dk = deckSel.value;
          const query = dk === 'ALL' ? 'is:due' : `deck:"${dk}" is:due`;
          const cids = (await anki(URL, 'findCards', {query}) || []).slice(0, LIMIT);
          if (!cids.length) {
            statusEl.textContent = 'Nenhum card devido encontrado neste filtro.';
            return;
          }
          const infos = await anki(URL, 'cardsInfo', {cards: cids});
          const cards = (infos || []).map(ci => {
            const ordered = Object.values(ci.fields || {}).sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
            return {
              card_id: ci.cardId,
              note_id: ci.note,
              deck: ci.deckName || '',
              frente: ordered[0] ? ordered[0].value : '',
              verso: ordered[1] ? ordered[1].value : ''
            };
          });
          const payload = {
            agenda_data: new Date().toISOString().slice(0, 10),
            agenda_idx: 0,
            cards
          };
          const blob = new Blob([JSON.stringify(payload)], {type: 'application/json'});
          const a = document.createElement('a');
          a.href = URL.startsWith('http') ? window.URL.createObjectURL(blob) : '';
          a.download = 'agenda_hoje.json';
          a.click();
          statusEl.textContent = `Arquivo agenda_hoje.json baixado com ${cards.length} card(s). Envie no campo abaixo.`;
        } catch (err) {
          statusEl.textContent = 'Falha ao puxar agenda: ' + err.message;
        } finally {
          pullBtn.disabled = false;
        }
      });
    </script></body></html>"""
    return (
        tpl.replace("%%CSS%%", _widget_css(dark, accent))
        .replace("%%HELPER%%", _ANKI_HELPER_JS)
        .replace("%%URL%%", _safe_json(target))
        .replace("%%LIMIT%%", str(max(1, int(limit))))
    )


def render_anki_pull_today_bridge(
    *, anki_url: str | None = None, limit: int = 300, dark: bool = False, accent: str = "#0284C7"
) -> None:
    components.html(
        build_pull_today_bridge_html(anki_url=anki_url, limit=limit, dark=dark, accent=accent),
        height=115,
    )
