"""Ponte browser -> AnkiConnect local (127.0.0.1:8765) sem expor servidor local na nuvem."""
from __future__ import annotations

import json
from typing import Any

import streamlit.components.v1 as components

from core.anki_tools import sanitize_tags
from core.config import get_anki_connect_url


def _base_css(dark: bool, accent: str) -> str:
    bg = "#111827" if dark else "#FFFFFF"
    card_bg = "#1F2937" if dark else "#F8FAFC"
    fg = "#F9FAFB" if dark else "#0F172A"
    muted = "#9CA3AF" if dark else "#475569"
    border = "#374151" if dark else "#E2E8F0"
    return f"""
    <style>
      * {{ box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }}
      body {{ margin: 0; padding: 0; background: transparent; color: {fg}; }}
      .box {{
        background: {bg}; border: 1px solid {border}; border-radius: 10px;
        padding: 12px 14px; font-size: 13px;
      }}
      .row {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }}
      .muted {{ color: {muted}; font-size: 12px; }}
      .badge {{
        display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px;
        border-radius: 999px; font-size: 12px; font-weight: 500;
        background: {card_bg}; border: 1px solid {border};
      }}
      .dot {{ width: 8px; height: 8px; border-radius: 50%; background: #94A3B8; }}
      .dot.ok {{ background: #16A34A; }}
      .dot.err {{ background: #DC2626; }}
      select, button {{
        font-size: 13px; border-radius: 8px; padding: 7px 12px;
        border: 1px solid {border}; background: {card_bg}; color: {fg};
      }}
      button.primary {{
        background: {accent}; color: #FFFFFF; border-color: {accent};
        font-weight: 600; cursor: pointer;
      }}
      button.primary:disabled {{ opacity: 0.55; cursor: not-allowed; }}
      .log {{ margin-top: 8px; font-size: 12px; color: {muted}; line-height: 1.4; }}
    </style>
    """


def render_anki_status_badge(
    *, anki_url: str | None = None, dark: bool = False, accent: str = "#0284C7"
) -> None:
    target = json.dumps((anki_url or get_anki_connect_url()).rstrip("/"))
    css = _base_css(dark, accent)
    html = f"""<!doctype html><html><head><meta charset="utf-8">{css}</head><body>
    <div class="box" style="padding:8px 10px;">
      <div class="row">
        <span class="badge"><span id="dot" class="dot"></span><span id="lbl">Verificando Anki...</span></span>
      </div>
    </div>
    <script>
      const URL = {target};
      fetch(URL, {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{action: "version", version: 6}})
      }})
      .then(r => r.json())
      .then(d => {{
        if (d && !d.error) {{
          document.getElementById("dot").className = "dot ok";
          document.getElementById("lbl").textContent = "Anki online (v" + d.result + ")";
        }} else {{
          throw new Error(d.error || "erro");
        }}
      }})
      .catch(() => {{
        document.getElementById("dot").className = "dot err";
        document.getElementById("lbl").textContent = "Anki offline neste navegador";
      }});
    </script></body></html>"""
    components.html(html, height=46)


def render_anki_send_bridge(
    cards: list[dict[str, Any]],
    *,
    default_deck: str = "Residência Médica",
    anki_url: str | None = None,
    dark: bool = False,
    accent: str = "#0284C7",
) -> None:
    """Envia cards diretamente do navegador do usuário para o AnkiConnect local."""
    normalized = [
        {
            "frente": str(c.get("frente", "")),
            "verso": str(c.get("verso", "")),
            "tags": sanitize_tags(c.get("tags")),
        }
        for c in cards
        if str(c.get("frente", "")).strip()
    ]
    target = json.dumps((anki_url or get_anki_connect_url()).rstrip("/"))
    payload_json = json.dumps(normalized, ensure_ascii=False)
    deck_json = json.dumps(default_deck, ensure_ascii=False)
    css = _base_css(dark, accent)

    html = f"""<!doctype html><html><head><meta charset="utf-8">{css}</head><body>
    <div class="box">
      <div class="row">
        <div>
          <strong>Enviar {len(normalized)} card(s) para o Anki Desktop</strong>
          <div class="muted">Execução direta pelo navegador em {target}</div>
        </div>
        <div class="row">
          <select id="deckSel"><option>Carregando baralhos...</option></select>
          <button id="sendBtn" class="primary" disabled>Enviar ao Anki</button>
        </div>
      </div>
      <div id="status" class="log"></div>
    </div>
    <script>
      const URL = {target};
      const CARDS = {payload_json};
      const DEFAULT_DECK = {deck_json};
      const deckSel = document.getElementById("deckSel");
      const sendBtn = document.getElementById("sendBtn");
      const statusEl = document.getElementById("status");

      async function anki(action, params = {{}}) {{
        const res = await fetch(URL, {{
          method: "POST",
          headers: {{"Content-Type": "application/json"}},
          body: JSON.stringify({{action, version: 6, params}})
        }});
        const data = await res.json();
        if (data.error) throw new Error(data.error);
        return data.result;
      }}

      (async () => {{
        try {{
          const decks = await anki("deckNames");
          deckSel.innerHTML = "";
          const list = decks.includes(DEFAULT_DECK) ? decks : [DEFAULT_DECK, ...decks];
          for (const d of list) {{
            const opt = document.createElement("option");
            opt.value = d;
            opt.textContent = d;
            if (d === DEFAULT_DECK) opt.selected = true;
            deckSel.appendChild(opt);
          }}
          sendBtn.disabled = CARDS.length === 0;
        }} catch (e) {{
          deckSel.innerHTML = "<option>Anki indisponível</option>";
          statusEl.textContent = "Abra o Anki Desktop com AnkiConnect ativo para enviar.";
        }}
      }})();

      sendBtn.addEventListener("click", async () => {{
        sendBtn.disabled = true;
        statusEl.textContent = "Enviando...";
        try {{
          const deckName = deckSel.value;
          await anki("createDeck", {{deck: deckName}});
          const notes = CARDS.map(c => ({{
            deckName,
            modelName: "Básico",
            fields: {{Frente: c.frente, Verso: c.verso}},
            options: {{allowDuplicate: false, duplicateScope: "deck"}},
            tags: c.tags
          }}));
          const ids = await anki("addNotes", {{notes}});
          const ok = (ids || []).filter(Boolean).length;
          const dup = notes.length - ok;
          statusEl.textContent = `Concluído: ${{ok}} adicionado(s), ${{dup}} duplicado(s) ignorado(s).`;
        }} catch (err) {{
          statusEl.textContent = "Falha ao enviar: " + err.message;
        }} finally {{
          sendBtn.disabled = false;
        }}
      }});
    </script></body></html>"""
    components.html(html, height=110)
