import html
import json
import re
import streamlit.components.v1 as components

from srs_engine import limpar_html_card, texto_plano_card


def ativar_cola_print():
    """Permite colar prints com Ctrl+V diretamente no uploader de arquivos do Streamlit."""
    components.html(
        """
        <script>
        (function() {
            let doc = window.parent.document;
            if (!doc || window.parent._studyPasteOn) return;
            window.parent._studyPasteOn = true;
            doc.addEventListener("paste", function(e) {
                const cd = e.clipboardData;
                if (!cd || !cd.items) return;
                const files = [];
                for (let i = 0; i < cd.items.length; i++) {
                    if (cd.items[i].kind === "file") {
                        const f = cd.items[i].getAsFile();
                        if (f) files.push(new File([f], "print_estudo.png", { type: f.type || "image/png" }));
                    }
                }
                if (!files.length) return;
                const dz = doc.querySelector('[data-testid="stFileUploaderDropzone"]');
                const inp = dz && dz.querySelector('input[type="file"]');
                if (!inp) return;
                e.preventDefault();
                const dt = new DataTransfer();
                files.forEach(f => dt.items.add(f));
                inp.files = dt.files;
                inp.dispatchEvent(new Event("change", { bubbles: true }));
            }, true);
        })();
        </script>
        """,
        height=0,
        width=0,
    )


def renderizar_preview_anki(cards: list[dict], modo_escuro: bool = False, altura: int = 560):
    """Preview interativo fiel ao AnkiDesktop/AnkiDroid (Claro/Escuro) para cards HTML V5."""
    bg_card = "#1E293B" if modo_escuro else "#FFFFFF"
    bg_sum = "#162032" if modo_escuro else "#F8FAFC"
    txt_card = "#F1F5F9" if modo_escuro else "#0F172A"
    borda = "#334155" if modo_escuro else "#CBD5E1"
    accent = "#38BDF8" if modo_escuro else "#0284C7"

    blocos = []
    for idx, c in enumerate(cards, 1):
        frente = limpar_html_card(c.get("frente", ""))
        verso = limpar_html_card(c.get("verso", ""))
        if not frente:
            continue
        pergunta_limpa = texto_plano_card(frente)
        if len(pergunta_limpa) > 120:
            pergunta_limpa = pergunta_limpa[:117] + "..."

        blocos.append(
            f'<details class="anki-item" {"open" if (len(cards) <= 4 or idx == 1) else ""} style="background:{bg_card};color:{txt_card};border:1px solid {borda};border-radius:12px;margin-bottom:10px;overflow:hidden;font-family:\'Plus Jakarta Sans\',sans-serif;">'
            f'<summary style="list-style:none;cursor:pointer;padding:13px 16px;background:{bg_sum};display:flex;align-items:center;justify-content:space-between;gap:12px;user-select:none;">'
            f'<div style="display:flex;align-items:center;gap:10px;min-width:0;">'
            f'<span style="background:rgba(2,132,199,0.18);color:{accent};font-weight:bold;font-size:11px;padding:3px 8px;border-radius:8px;white-space:nowrap;">#{idx}</span>'
            f'<span style="font-size:14px;font-weight:600;line-height:1.35;white-space:normal;overflow-wrap:break-word;">{html.escape(pergunta_limpa)}</span>'
            f'</div>'
            f'<span class="tag-acao" style="font-size:11px;opacity:0.8;white-space:nowrap;border:1px solid {borda};padding:3px 9px;border-radius:8px;">👁️ Abrir card</span>'
            f'</summary>'
            f'<div style="padding:18px;border-top:1px solid {borda};">'
            f'<div style="font-size:10px;font-weight:bold;letter-spacing:1px;opacity:0.55;margin-bottom:8px;">FRENTE</div>'
            f'<div>{frente}</div>'
            f'<hr style="border:none;border-top:1px dashed {borda};margin:16px 0;">'
            f'<div style="font-size:10px;font-weight:bold;letter-spacing:1px;opacity:0.55;margin-bottom:8px;">VERSO ESTRATÉGICO</div>'
            f'<div>{verso}</div>'
            f'</div>'
            f'</details>'
        )

    controles = (
        f'<div style="display:flex;justify-content:flex-end;gap:8px;margin-bottom:10px;font-family:sans-serif;">'
        f'<button onclick="document.querySelectorAll(\'.anki-item\').forEach(d=>d.open=true)" '
        f'style="background:{bg_sum};color:{txt_card};border:1px solid {borda};border-radius:8px;padding:5px 11px;font-size:12px;cursor:pointer;">📂 Expandir Todos</button>'
        f'<button onclick="document.querySelectorAll(\'.anki-item\').forEach(d=>d.open=false)" '
        f'style="background:{bg_sum};color:{txt_card};border:1px solid {borda};border-radius:8px;padding:5px 11px;font-size:12px;cursor:pointer;">📁 Minimizar Todos</button>'
        f'</div>'
    )

    estilo_extra = (
        "<style>"
        "summary::-webkit-details-marker{display:none;}"
        "details[open] .tag-acao{opacity:0.45;}"
        "</style>"
    )

    html_final = f"<html><head>{estilo_extra}</head><body style='margin:0;padding:4px;background:transparent;'>{controles}{''.join(blocos)}</body></html>"
    components.html(html_final, height=altura, scrolling=True)


def render_anki_sidebar_status(anki_url: str = "http://127.0.0.1:8765"):
    """Widget leve na sidebar que testa a conexão direta Navegador -> AnkiConnect (PC ou URL remota/Tailscale)."""
    url_js = json.dumps((anki_url or "http://127.0.0.1:8765").strip().rstrip("/"))
    html_code = f"""
    <div id="anki-status" title="Clique para retestar conexão com AnkiConnect" style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        display: inline-flex; align-items: center; gap: 8px; cursor: pointer;
        padding: 6px 12px; border-radius: 999px; font-size: 12px; font-weight: 700;
        background: rgba(148, 163, 184, 0.15); color: #CBD5E1; border: 1px solid rgba(148, 163, 184, 0.3);
        width: 100%; box-sizing: border-box; justify-content: center;
    ">
        <span id="dot">●</span> <span id="txt">Verificando Anki...</span>
    </div>
    <script>
      const ANKI_SB_URL = {url_js};
      async function checkAnki() {{
        const box = document.getElementById('anki-status');
        const txt = document.getElementById('txt');
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), 1600);
        try {{
          const res = await fetch(ANKI_SB_URL, {{
            method: 'POST',
            signal: ctrl.signal,
            body: JSON.stringify({{ action: 'version', version: 6 }})
          }});
          clearTimeout(timer);
          const data = await res.json();
          if (data && data.result) {{
            box.style.background = 'rgba(16, 185, 129, 0.18)';
            box.style.color = '#34D399';
            box.style.borderColor = 'rgba(16, 185, 129, 0.45)';
            txt.textContent = 'Anki Conectado (v' + data.result + ')';
            return;
          }}
        }} catch (e) {{ clearTimeout(timer); }}
        box.style.background = 'rgba(245, 158, 11, 0.18)';
        box.style.color = '#FBBF24';
        box.style.borderColor = 'rgba(245, 158, 11, 0.45)';
        txt.textContent = 'Anki Offline (Fila Nuvem ativa)';
      }}
      document.getElementById('anki-status').addEventListener('click', checkAnki);
      checkAnki();
    </script>
    """
    components.html(html_code, height=40)


def _widget_palette(modo_escuro: bool = False, cor_destaque: str = "#0284C7") -> dict:
    return {
        "bg": "#131C2E" if modo_escuro else "#FFFFFF",
        "bg_sub": "#1A253A" if modo_escuro else "#F8FAFC",
        "bg_btn_sec": "#1E293B" if modo_escuro else "#F1F5F9",
        "text": "#F1F5F9" if modo_escuro else "#0F172A",
        "muted": "#94A3B8" if modo_escuro else "#64748B",
        "body": "#CBD5E1" if modo_escuro else "#334155",
        "border": "#334155" if modo_escuro else "#CBD5E1",
        "accent": cor_destaque or "#0284C7",
    }


def render_anki_send_widget(
    cards: list[dict],
    widget_id: str = "anki_sender",
    allow_replace: bool = False,
    modo_escuro: bool = False,
    cor_destaque: str = "#0284C7",
    anki_url: str = "http://127.0.0.1:8765",
):
    """
    Ponte direta Navegador -> Anki Desktop (funciona mesmo no Streamlit Cloud!).
    Envia cards no modelo Básico preservando 100% do HTML V5 estratégico com proteção blindada.
    Quando allow_replace=True, oferece também substituição explícita e confirmada via updateNoteFields.
    """
    pal = _widget_palette(modo_escuro, cor_destaque)
    anki_url_clean = (anki_url or "http://127.0.0.1:8765").strip().rstrip("/")
    anki_url_js = json.dumps(anki_url_clean)
    cards_clean = [
        {
            "frente": limpar_html_card(c.get("frente", "")),
            "verso": limpar_html_card(c.get("verso", "")),
            "tags": c.get("tags", []) if isinstance(c.get("tags"), list) else [],
            "note_id": c.get("note_id"),
            "orig_frente_plana": c.get("_orig_frente_plana", ""),
        }
        for c in cards
        if c.get("frente")
    ]
    cards_json = json.dumps(cards_clean, ensure_ascii=False)
    replace_ui = (
        f"""
      <div style="margin-top:10px; padding-top:10px; border-top:1px dashed {pal['border']}; display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px;">
        <div style="display:flex; align-items:center; gap:8px; font-size:12px; color:#F59E0B;">
          <input type="checkbox" id="confirm-rep-{widget_id}" />
          <label for="confirm-rep-{widget_id}"><b>Substituir originais no Anki:</b> atualiza os campos dos cards antigos correspondentes (não apaga nada).</label>
        </div>
        <button id="btn-replace-{widget_id}" disabled style="
            background: #F59E0B; color: #FFFFFF; border: none; border-radius: 9px;
            padding: 8px 14px; font-size: 12.5px; font-weight: 700; cursor: pointer; opacity: 0.55;
        ">♻️ Substituir Originais no Anki</button>
      </div>
        """
        if allow_replace
        else ""
    )
    widget_height = 210 if allow_replace else 160
    html_code = f"""
    <div style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        background: {pal['bg']}; border: 1px solid {pal['border']}; border-radius: 14px;
        padding: 16px 18px; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.08);
    ">
      <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">
        <div>
          <div style="font-size:15px; font-weight:700; color:{pal['text']};">🛡️ Envio Blindado para o seu Anki Desktop (HTML V5 Básico)</div>
          <div id="conn-msg-{widget_id}" style="font-size:12px; color:{pal['muted']}; margin-top:2px;">Conectando ao Anki em {html.escape(anki_url_clean)}...</div>
        </div>
        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <select id="deck-select-{widget_id}" style="
              padding: 8px 12px; border-radius: 8px; border: 1px solid {pal['border']};
              font-size: 13px; font-weight: 600; color: {pal['text']}; background: {pal['bg_sub']}; min-width: 190px;
          ">
            <option value="Residencia_OS_Inbox">Residencia_OS_Inbox</option>
          </select>
          <button id="btn-send-{widget_id}" disabled style="
              background: {pal['accent']};
              color: #FFFFFF; border: none; border-radius: 9px; padding: 9px 16px;
              font-size: 13px; font-weight: 700; cursor: pointer; opacity: 0.6;
          ">📤 Enviar {len(cards_clean)} Novo(s) ao Anki</button>
          <button id="btn-sync-{widget_id}" disabled style="
              background: {pal['bg_btn_sec']}; color: {pal['text']}; border: 1px solid {pal['border']};
              border-radius: 9px; padding: 9px 12px; font-size: 13px; font-weight: 600; cursor: pointer; opacity: 0.6;
          ">☁️ Sync AnkiWeb</button>
        </div>
      </div>
      <div style="margin-top:8px; display:flex; align-items:center; gap:8px; font-size:12px; color:{pal['body']};">
        <input type="checkbox" id="safe-inbox-{widget_id}" checked />
        <label for="safe-inbox-{widget_id}"><b>Modo Blindado (Quarentena):</b> enviar novos cards para <code>Residencia_OS_Inbox</code> + tag <code>ResidenciaOS_IA</code>.</label>
      </div>
      {replace_ui}
      <div id="result-box-{widget_id}" style="margin-top:10px; font-size:13px; font-weight:600; display:none;"></div>
    </div>

    <script>
      const CARDS = {cards_json};
      const ANKI_API_URL = {anki_url_js};
      const SAFE_ACTIONS = new Set(['version', 'deckNames', 'createDeck', 'modelNames', 'addNotes', 'findNotes', 'notesInfo', 'updateNoteFields', 'sync']);
      const msgEl = document.getElementById('conn-msg-{widget_id}');
      const deckEl = document.getElementById('deck-select-{widget_id}');
      const safeInboxEl = document.getElementById('safe-inbox-{widget_id}');
      const btnSend = document.getElementById('btn-send-{widget_id}');
      const btnSync = document.getElementById('btn-sync-{widget_id}');
      const btnRep = document.getElementById('btn-replace-{widget_id}');
      const chkRep = document.getElementById('confirm-rep-{widget_id}');
      const resBox = document.getElementById('result-box-{widget_id}');
      let availableModels = [];
      let ankiReady = false;

      async function ankiCall(action, params = {{}}) {{
        if (!SAFE_ACTIONS.has(action)) {{
          throw new Error('Ação bloqueada por segurança: ' + action);
        }}
        const r = await fetch(ANKI_API_URL, {{
          method: 'POST',
          body: JSON.stringify({{ action, version: 6, params }})
        }});
        const d = await r.json();
        if (d.error) throw new Error(d.error);
        return d.result;
      }}

      async function initBridge() {{
        try {{
          const ver = await ankiCall('version');
          const decks = await ankiCall('deckNames');
          availableModels = await ankiCall('modelNames');
          deckEl.innerHTML = '';
          const allDecks = Array.from(new Set(['Residencia_OS_Inbox', ...decks])).sort();
          allDecks.forEach(d => {{
            const opt = document.createElement('option');
            opt.value = d;
            opt.textContent = d;
            if (d === 'Residencia_OS_Inbox') opt.selected = true;
            deckEl.appendChild(opt);
          }});
          ankiReady = true;
          msgEl.innerHTML = '<span style="color:#059669; font-weight:700;">● Conectado ao Anki (v' + ver + ')</span> • Proteção ativa: zero exclusões permitidas.';
          btnSend.disabled = false;
          btnSend.style.opacity = '1';
          btnSync.disabled = false;
          btnSync.style.opacity = '1';
        }} catch (e) {{
          msgEl.innerHTML = '<span style="color:#D97706; font-weight:700;">○ Anki não detectado.</span> Abra o Anki no PC, adicione <code>"*"</code> em <code>webCorsOriginList</code> do AnkiConnect e reinicie o Anki.';
        }}
      }}

      if (chkRep && btnRep) {{
        chkRep.addEventListener('change', () => {{
          const ok = ankiReady && chkRep.checked;
          btnRep.disabled = !ok;
          btnRep.style.opacity = ok ? '1' : '0.55';
        }});

        btnRep.addEventListener('click', async () => {{
          btnRep.disabled = true;
          btnRep.textContent = '⏳ Substituindo...';
          resBox.style.display = 'block';
          resBox.style.color = '#B45309';
          resBox.textContent = 'Localizando notas originais e atualizando campos...';

          let atualizados = 0;
          let naoEncontrados = 0;
          for (const c of CARDS) {{
            let nid = c.note_id;
            if (!nid && c.orig_frente_plana) {{
              const snippet = c.orig_frente_plana.replace(/"/g, '').slice(0, 60).trim();
              if (snippet.length >= 8) {{
                try {{
                  const found = await ankiCall('findNotes', {{ query: '"' + snippet + '"' }});
                  if (found && found.length === 1) nid = found[0];
                }} catch (e) {{}}
              }}
            }}
            if (!nid) {{
              naoEncontrados++;
              continue;
            }}
            try {{
              const infos = await ankiCall('notesInfo', {{ notes: [nid] }});
              const keys = infos && infos[0] ? Object.keys(infos[0].fields || {{}}) : [];
              if (keys.length >= 2) {{
                const fields = {{}};
                fields[keys[0]] = c.frente;
                fields[keys[1]] = c.verso;
                await ankiCall('updateNoteFields', {{ note: {{ id: nid, fields }} }});
                atualizados++;
              }} else {{
                naoEncontrados++;
              }}
            }} catch (e) {{
              naoEncontrados++;
            }}
          }}
          resBox.style.color = atualizados > 0 ? '#059669' : '#DC2626';
          resBox.textContent = '♻️ ' + atualizados + ' card(s) substituídos diretamente no Anki!' + (naoEncontrados > 0 ? ' (' + naoEncontrados + ' não localizados — envie como novo se desejar)' : '');
          btnRep.disabled = false;
          btnRep.textContent = '♻️ Substituir Originais no Anki';
        }});
      }}

      btnSend.addEventListener('click', async () => {{
        const deckName = safeInboxEl.checked ? 'Residencia_OS_Inbox' : deckEl.value;
        btnSend.disabled = true;
        btnSend.textContent = '⏳ Enviando...';
        resBox.style.display = 'block';
        resBox.style.color = '#0369A1';
        resBox.textContent = 'Garantindo baralho "' + deckName + '" e enviando cards HTML V5...';

        try {{
          await ankiCall('createDeck', {{ deck: deckName }});
        }} catch (e) {{}}

        const basicModel = availableModels.find(m => m.toLowerCase() === 'básico' || m.toLowerCase() === 'basic')
          || availableModels.find(m => m.toLowerCase().includes('básico') || m.toLowerCase().includes('basic'))
          || 'Basic';

        const notes = CARDS.map(c => {{
          const frente = (c.frente || '').trim();
          const verso = (c.verso || '').trim();
          const baseTags = Array.isArray(c.tags) ? c.tags : [];
          const tags = Array.from(new Set([...baseTags, 'ResidenciaOS_IA']));
          const fields = basicModel.toLowerCase().includes('básico')
            ? {{ 'Frente': frente, 'Verso': verso }}
            : {{ 'Front': frente, 'Back': verso }};
          return {{ deckName, modelName: basicModel, fields, options: {{ allowDuplicate: false }}, tags }};
        }});

        try {{
          const ids = await ankiCall('addNotes', {{ notes }});
          const okCount = ids.filter(id => id !== null).length;
          const dupCount = ids.length - okCount;
          resBox.style.color = '#059669';
          resBox.textContent = '✅ ' + okCount + ' card(s) V5 adicionados com segurança em "' + deckName + '"!' + (dupCount > 0 ? ' (' + dupCount + ' já existiam/ignorados)' : '');
        }} catch (err) {{
          resBox.style.color = '#DC2626';
          resBox.textContent = '❌ Erro ao enviar: ' + err.message;
        }} finally {{
          btnSend.disabled = false;
          btnSend.textContent = '📤 Enviar ' + CARDS.length + ' Novo(s) ao Anki';
        }}
      }});

      btnSync.addEventListener('click', async () => {{
        btnSync.disabled = true;
        btnSync.textContent = '⏳ Sincronizando...';
        try {{
          await ankiCall('sync');
          resBox.style.display = 'block';
          resBox.style.color = '#059669';
          resBox.textContent = '☁️ AnkiDesktop sincronizado com AnkiWeb!';
        }} catch (err) {{
          resBox.style.display = 'block';
          resBox.style.color = '#DC2626';
          resBox.textContent = '❌ Erro no sync: ' + err.message;
        }} finally {{
          btnSync.disabled = false;
          btnSync.textContent = '☁️ Sync AnkiWeb';
        }}
      }});

      initBridge();
    </script>
    """
    components.html(html_code, height=widget_height)


def render_anki_hub_widget(
    modo_escuro: bool = False,
    cor_destaque: str = "#0284C7",
    anki_url: str = "http://127.0.0.1:8765",
):
    """Painel completo de conexão direta Navegador -> Anki Desktop na Central Anki."""
    anki_url_clean = (anki_url or "http://127.0.0.1:8765").strip().rstrip("/")
    anki_url_js = json.dumps(anki_url_clean)
    pal = _widget_palette(modo_escuro, cor_destaque)
    help_bg = "rgba(245, 158, 11, 0.12)" if modo_escuro else "#FFFBEB"
    help_border = "rgba(245, 158, 11, 0.35)" if modo_escuro else "#FDE68A"
    help_color = "#FCD34D" if modo_escuro else "#92400E"
    html_code = f"""
    <div style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        background: {pal['bg']}; border: 1px solid {pal['border']}; border-radius: 16px;
        padding: 20px 22px; box-shadow: 0 4px 14px rgba(15, 23, 42, 0.08);
    ">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">
        <div>
          <div style="font-size:17px; font-weight:800; color:{pal['text']};">🔌 Ponte Direta Navegador ↔ Anki Desktop</div>
          <div id="hub-status" style="font-size:13px; color:{pal['muted']}; margin-top:4px;">Testando conexão com {html.escape(anki_url_clean)}...</div>
        </div>
        <button id="hub-retry" style="
            background: {pal['accent']}; color: #FFFFFF; border: none; border-radius: 9px;
            padding: 8px 14px; font-size: 13px; font-weight: 700; cursor: pointer;
        ">🔄 Testar Conexão</button>
      </div>

      <div id="hub-connected-panel" style="display:none; margin-top:16px; padding-top:16px; border-top:1px solid {pal['border']};">
        <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
          <select id="hub-deck" style="
              padding: 9px 12px; border-radius: 8px; border: 1px solid {pal['border']};
              font-size: 13px; font-weight: 600; color: {pal['text']}; background: {pal['bg_sub']}; min-width: 240px;
          "></select>
          <button id="hub-export" style="
              background: linear-gradient(135deg, #059669 0%, #047857 100%);
              color: #FFFFFF; border: none; border-radius: 9px; padding: 9px 16px;
              font-size: 13px; font-weight: 700; cursor: pointer;
          ">⬇️ Puxar Baralho do Anki (HTML Preservado)</button>
          <button id="hub-sync" style="
              background: {pal['bg_btn_sec']}; color: {pal['text']}; border: 1px solid {pal['border']};
              border-radius: 9px; padding: 9px 14px; font-size: 13px; font-weight: 600; cursor: pointer;
          ">☁️ Sincronizar AnkiWeb</button>
        </div>
        <div id="hub-stats" style="margin-top:12px; font-size:13px; color:{pal['body']};"></div>
      </div>

      <div id="hub-help-panel" style="display:none; margin-top:14px; background:{help_bg}; border:1px solid {help_border}; border-radius:10px; padding:12px 14px; font-size:13px; color:{help_color}; line-height:1.5;">
        <b>Como conectar em 30 segundos (funciona direto no site na nuvem!):</b><br>
        1. No Anki, abra <b>Ferramentas → Extensões → Anki-Connect → Configurar</b>.<br>
        2. Em <code>"webCorsOriginList"</code>, deixe assim: <code>["http://localhost", "*"]</code> e clique em <b>OK</b>.<br>
        3. <b>Feche e abra o Anki novamente</b> e clique em <b>Testar Conexão</b> acima.
      </div>
    </div>

    <script>
      const ANKI_API_URL = {anki_url_js};
      const SAFE_HUB_ACTIONS = new Set(['version', 'deckNames', 'getNumCardsReviewedToday', 'findNotes', 'notesInfo', 'sync']);
      const statusEl = document.getElementById('hub-status');
      const connPanel = document.getElementById('hub-connected-panel');
      const helpPanel = document.getElementById('hub-help-panel');
      const deckSel = document.getElementById('hub-deck');
      const statsEl = document.getElementById('hub-stats');

      async function callAnki(action, params = {{}}) {{
        if (!SAFE_HUB_ACTIONS.has(action)) {{
          throw new Error('Ação bloqueada por segurança: ' + action);
        }}
        const r = await fetch(ANKI_API_URL, {{ method: 'POST', body: JSON.stringify({{ action, version: 6, params }}) }});
        const d = await r.json();
        if (d.error) throw new Error(d.error);
        return d.result;
      }}

      async function testConnection() {{
        statusEl.textContent = 'Testando conexão com ' + ANKI_API_URL + '...';
        try {{
          const ver = await callAnki('version');
          const decks = await callAnki('deckNames');
          const reviewedToday = await callAnki('getNumCardsReviewedToday');
          statusEl.innerHTML = '<span style="color:#10B981; font-weight:700;">✅ CONECTADO!</span> AnkiConnect v' + ver + ' • ' + decks.length + ' baralhos encontrados • ' + reviewedToday + ' cards revisados hoje no Anki.';
          deckSel.innerHTML = '';
          const optAll = document.createElement('option');
          optAll.value = '__ALL__'; optAll.textContent = '📚 TODOS OS BARALHOS (Coleção Completa)';
          deckSel.appendChild(optAll);
          decks.sort().forEach(d => {{
            const o = document.createElement('option');
            o.value = d; o.textContent = d;
            deckSel.appendChild(o);
          }});
          connPanel.style.display = 'block';
          helpPanel.style.display = 'none';
        }} catch (e) {{
          statusEl.innerHTML = '<span style="color:#F59E0B; font-weight:700;">⚠️ Não conectado ainda.</span> Veja o passo simples abaixo.';
          connPanel.style.display = 'none';
          helpPanel.style.display = 'block';
        }}
      }}

      document.getElementById('hub-retry').addEventListener('click', testConnection);

      document.getElementById('hub-sync').addEventListener('click', async () => {{
        statsEl.textContent = '⏳ Sincronizando com AnkiWeb...';
        try {{
          await callAnki('sync');
          statsEl.innerHTML = '<span style="color:#10B981; font-weight:700;">☁️ Sincronização com AnkiWeb concluída!</span>';
        }} catch (e) {{
          statsEl.innerHTML = '<span style="color:#EF4444;">Erro: ' + e.message + '</span>';
        }}
      }});

      document.getElementById('hub-export').addEventListener('click', async () => {{
        const deck = deckSel.value;
        const query = deck === '__ALL__' ? 'deck:*' : 'deck:"' + deck + '"';
        const label = deck === '__ALL__' ? 'Coleção Completa' : deck;
        statsEl.textContent = '⏳ Lendo cards de "' + label + '" (preservando HTML)...';
        try {{
          const noteIds = await callAnki('findNotes', {{ query }});
          if (!noteIds.length) {{
            statsEl.textContent = 'Nenhum card encontrado.';
            return;
          }}
          const cards = [];
          for (let i = 0; i < noteIds.length; i += 500) {{
            const batch = noteIds.slice(i, i + 500);
            statsEl.textContent = '⏳ Importando lote ' + Math.min(i + 500, noteIds.length) + ' de ' + noteIds.length + '...';
            const infos = await callAnki('notesInfo', {{ notes: batch }});
            infos.forEach(n => {{
              const keys = Object.keys(n.fields || {{}});
              const frente = keys[0] ? (n.fields[keys[0]].value || '').trim() : '';
              const verso = keys[1] ? (n.fields[keys[1]].value || '').trim() : '';
              if (frente) {{
                cards.push({{
                  note_id: n.noteId,
                  frente,
                  verso,
                  tags: n.tags || [],
                  origem: 'Anki (' + label + ')'
                }});
              }}
            }});
          }}

          const blob = new Blob([JSON.stringify(cards, null, 2)], {{ type: 'application/json' }});
          const a = document.createElement('a');
          a.href = window.URL.createObjectURL(blob);
          a.download = 'anki_sync_' + label.replace(/[^a-zA-Z0-9]/g, '_') + '.json';
          a.click();
          statsEl.innerHTML = '<span style="color:#10B981; font-weight:700;">✅ ' + cards.length + ' cards puxados com HTML intacto!</span> Envie o arquivo baixado no importador logo abaixo.';
        }} catch (e) {{
          statsEl.innerHTML = '<span style="color:#EF4444;">Erro ao puxar: ' + e.message + '</span>';
        }}
      }});

      testConnection();
    </script>
    """
    components.html(html_code, height=265)


def renderizar_comparativo_reciclagem(cards: list[dict], modo_escuro: bool = False, altura: int = 580):
    """Mostra comparativo Antes vs. Depois para cards reciclados (otimizados/enriquecidos)."""
    bg_card = "#1E293B" if modo_escuro else "#FFFFFF"
    bg_sum = "#162032" if modo_escuro else "#F8FAFC"
    bg_old = "rgba(239, 68, 68, 0.06)" if modo_escuro else "#FEF2F2"
    bg_new = "rgba(16, 185, 129, 0.06)" if modo_escuro else "#ECFDF5"
    txt_card = "#F1F5F9" if modo_escuro else "#0F172A"
    borda = "#334155" if modo_escuro else "#CBD5E1"

    blocos = []
    for idx, c in enumerate(cards, 1):
        old_f = limpar_html_card(c.get("_orig_frente", ""))
        old_v = limpar_html_card(c.get("_orig_verso", ""))
        new_f = limpar_html_card(c.get("frente", ""))
        new_v = limpar_html_card(c.get("verso", ""))
        old_lf, old_lv = len(texto_plano_card(old_f)), len(texto_plano_card(old_v))
        new_lf, new_lv = len(texto_plano_card(new_f)), len(texto_plano_card(new_v))
        titulo = texto_plano_card(new_f)[:95]

        blocos.append(
            f'<details class="rec-item" {"open" if (len(cards) <= 4 or idx == 1) else ""} style="background:{bg_card};color:{txt_card};border:1px solid {borda};border-radius:12px;margin-bottom:12px;overflow:hidden;font-family:\'Plus Jakarta Sans\',sans-serif;">'
            f'<summary style="list-style:none;cursor:pointer;padding:12px 16px;background:{bg_sum};display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">'
            f'<span style="font-size:13.5px;font-weight:700;">♻️ Card #{idx}: {html.escape(titulo)}</span>'
            f'<span style="font-size:11px;opacity:0.85;border:1px solid {borda};padding:2px 9px;border-radius:8px;font-family:monospace;">'
            f'Frente {old_lf}→{new_lf} • Verso {old_lv}→{new_lv} • Total {old_lf + old_lv}→{new_lf + new_lv} chars</span>'
            f'</summary>'
            f'<div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;padding:14px;border-top:1px solid {borda};">'
            f'<div style="background:{bg_old};border:1px solid rgba(239,68,68,0.28);border-radius:10px;padding:12px;">'
            f'<div style="font-size:11px;font-weight:800;color:#EF4444;margin-bottom:6px;">❌ CARD ANTIGO ({old_lf}F + {old_lv}V = {old_lf + old_lv} chars)</div>'
            f'<div style="font-size:13px;margin-bottom:8px;">{old_f or "<i>(Original)</i>"}</div>'
            f'<hr style="border:none;border-top:1px dashed rgba(239,68,68,0.3);margin:8px 0;">'
            f'<div style="font-size:12.5px;opacity:0.9;">{old_v or "<i>(Verso vazio)</i>"}</div>'
            f'</div>'
            f'<div style="background:{bg_new};border:1px solid rgba(16,185,129,0.35);border-radius:10px;padding:12px;">'
            f'<div style="font-size:11px;font-weight:800;color:#10B981;margin-bottom:6px;">✅ NOVO CARD V5 ({new_lf}F + {new_lv}V = {new_lf + new_lv} chars)</div>'
            f'<div style="margin-bottom:8px;">{new_f}</div>'
            f'<hr style="border:none;border-top:1px dashed rgba(16,185,129,0.35);margin:8px 0;">'
            f'<div>{new_v}</div>'
            f'</div>'
            f'</div>'
            f'</details>'
        )

    html_final = (
        "<html><head><style>summary::-webkit-details-marker{display:none;} "
        "@media (max-width:760px){div[style*='grid-template-columns']{grid-template-columns:1fr !important;}}</style></head>"
        f"<body style='margin:0;padding:4px;background:transparent;'>{''.join(blocos)}</body></html>"
    )
    components.html(html_final, height=altura, scrolling=True)


def render_anki_recycle_widget(
    cards: list[dict],
    widget_id: str = "anki_recycler",
    modo_escuro: bool = False,
    cor_destaque: str = "#0284C7",
    anki_url: str = "http://127.0.0.1:8765",
):
    """
    Widget dedicado à RECICLAGEM NO LUGAR (ZERO DUPLICATAS NO ANKI).
    Localiza automaticamente a nota original no Anki (por note_id ou busca inteligente sem HTML),
    atualiza Frente/Verso mantendo 100% do histórico de revisões (SM-2/FSRS) e nunca cria card repetido.
    """
    anki_url_clean = (anki_url or "http://127.0.0.1:8765").strip().rstrip("/")
    anki_url_js = json.dumps(anki_url_clean)
    pal = _widget_palette(modo_escuro, cor_destaque)
    payload_cards = [
        {
            "frente": limpar_html_card(c.get("frente", "")),
            "verso": limpar_html_card(c.get("verso", "")),
            "tags": c.get("tags", []) if isinstance(c.get("tags"), list) else [],
            "note_id": c.get("note_id"),
            "orig_frente_plana": c.get("_orig_frente_plana", ""),
        }
        for c in cards
        if c.get("frente")
    ]
    cards_json = json.dumps(payload_cards, ensure_ascii=False)
    html_code = f"""
    <div style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        background: {pal['bg']}; border: 1px solid {pal['border']}; border-radius: 14px;
        padding: 16px 18px; box-shadow: 0 2px 10px rgba(15, 23, 42, 0.08);
    ">
      <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">
        <div>
          <div style="font-size:15px; font-weight:800; color:{pal['text']};">♻️ Reciclagem no Lugar no Anki (Zero Duplicatas • Mantém Agendamento)</div>
          <div id="rec-status-{widget_id}" style="font-size:12.5px; color:{pal['muted']}; margin-top:3px;">Localizando os cards originais no seu Anki Desktop...</div>
        </div>
        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <button id="rec-apply-{widget_id}" disabled style="
              background: linear-gradient(135deg, #059669 0%, #047857 100%);
              color: #FFFFFF; border: none; border-radius: 9px; padding: 9px 16px;
              font-size: 13px; font-weight: 700; cursor: pointer; opacity: 0.55;
          ">♻️ Substituir no Lugar no Anki</button>
          <button id="rec-add-unmatched-{widget_id}" style="
              display:none; background: {pal['accent']}; color: #FFFFFF; border: none;
              border-radius: 9px; padding: 9px 14px; font-size: 12.5px; font-weight: 700; cursor: pointer;
          ">📤 Enviar Não-Localizados</button>
          <button id="rec-sync-{widget_id}" disabled style="
              background: {pal['bg_btn_sec']}; color: {pal['text']}; border: 1px solid {pal['border']};
              border-radius: 9px; padding: 9px 12px; font-size: 13px; font-weight: 600; cursor: pointer; opacity: 0.55;
          ">☁️ Sync AnkiWeb</button>
        </div>
      </div>
      <div id="rec-list-{widget_id}" style="margin-top:10px; font-size:12px; color:{pal['body']}; display:flex; flex-direction:column; gap:4px;"></div>
      <div id="rec-result-{widget_id}" style="margin-top:10px; font-size:13px; font-weight:700; display:none;"></div>
    </div>

    <script>
      const REC_CARDS = {cards_json};
      const ANKI_API_URL = {anki_url_js};
      const SAFE_REC_ACTIONS = new Set(['version', 'deckNames', 'createDeck', 'modelNames', 'findNotes', 'notesInfo', 'updateNoteFields', 'addTags', 'addNotes', 'sync']);
      const statusEl = document.getElementById('rec-status-{widget_id}');
      const listEl = document.getElementById('rec-list-{widget_id}');
      const resEl = document.getElementById('rec-result-{widget_id}');
      const btnApply = document.getElementById('rec-apply-{widget_id}');
      const btnUnmatched = document.getElementById('rec-add-unmatched-{widget_id}');
      const btnSync = document.getElementById('rec-sync-{widget_id}');

      let matchedPairs = [];
      let unmatchedCards = [];
      let availableModels = [];

      function stripHtml(s) {{
        const div = document.createElement('div');
        div.innerHTML = s || '';
        return (div.textContent || div.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase();
      }}

      function similarity(a, b) {{
        if (!a || !b) return 0;
        if (a === b) return 1.0;
        const wa = new Set(a.split(/[^a-z0-9à-ú]+/i).filter(w => w.length >= 3));
        const wb = new Set(b.split(/[^a-z0-9à-ú]+/i).filter(w => w.length >= 3));
        if (!wa.size || !wb.size) return 0;
        let inter = 0;
        wa.forEach(w => {{ if (wb.has(w)) inter++; }});
        return inter / Math.max(wa.size, wb.size);
      }}

      async function ankiCall(action, params = {{}}) {{
        if (!SAFE_REC_ACTIONS.has(action)) {{
          throw new Error('Ação bloqueada por segurança (exclusões proibidas): ' + action);
        }}
        const r = await fetch(ANKI_API_URL, {{
          method: 'POST',
          body: JSON.stringify({{ action, version: 6, params }})
        }});
        const d = await r.json();
        if (d.error) throw new Error(d.error);
        return d.result;
      }}

      async function locateNoteInAnki(card) {{
        // 1. Se já tem note_id direto da API, valida se existe
        if (card.note_id) {{
          try {{
            const infos = await ankiCall('notesInfo', {{ notes: [card.note_id] }});
            if (infos && infos[0] && infos[0].noteId) {{
              return infos[0];
            }}
          }} catch (e) {{}}
        }}
        // 2. Fallback inteligente: busca pelas 4 palavras mais distintivas (imune a tags HTML no Anki!)
        const targetPlain = (card.orig_frente_plana || '').toLowerCase();
        const words = targetPlain
          .split(/[^a-z0-9à-ú]+/i)
          .filter(w => w.length >= 4)
          .sort((a, b) => b.length - a.length);
        const topWords = Array.from(new Set(words)).slice(0, 4);
        if (!topWords.length) return null;

        let ids = [];
        for (let k = Math.min(4, topWords.length); k >= 2; k--) {{
          const query = topWords.slice(0, k).join(' ');
          try {{
            ids = await ankiCall('findNotes', {{ query }});
            if (ids && ids.length > 0 && ids.length <= 40) break;
          }} catch (e) {{}}
        }}
        if (!ids || !ids.length) return null;

        const infos = await ankiCall('notesInfo', {{ notes: ids.slice(0, 30) }});
        let bestNote = null;
        let bestScore = 0;
        for (const info of infos) {{
          const keys = Object.keys(info.fields || {{}});
          if (!keys.length) continue;
          const candPlain = stripHtml(info.fields[keys[0]].value);
          const sc = similarity(targetPlain, candPlain);
          if (sc > bestScore) {{
            bestScore = sc;
            bestNote = info;
          }}
        }}
        return bestScore >= 0.65 ? bestNote : null;
      }}

      async function scanMatches() {{
        try {{
          const ver = await ankiCall('version');
          availableModels = await ankiCall('modelNames');
          matchedPairs = [];
          unmatchedCards = [];
          listEl.innerHTML = '';

          for (let i = 0; i < REC_CARDS.length; i++) {{
            const c = REC_CARDS[i];
            const found = await locateNoteInAnki(c);
            const row = document.createElement('div');
            const label = (c.orig_frente_plana || '').slice(0, 75);
            if (found) {{
              matchedPairs.push({{ card: c, note: found }});
              row.innerHTML = '<span style="color:#059669; font-weight:700;">✅ Card #' + (i+1) + ' localizado (Nota #' + found.noteId + ')</span> — substituirá no lugar: <i>' + label + '...</i>';
            }} else {{
              unmatchedCards.push(c);
              row.innerHTML = '<span style="color:#D97706; font-weight:700;">⚠️ Card #' + (i+1) + ' não encontrado no Anki</span> (puxe sua coleção pela API para vincular o note_id): <i>' + label + '...</i>';
            }}
            listEl.appendChild(row);
          }}

          statusEl.innerHTML = '<span style="color:#059669; font-weight:700;">● Anki v' + ver + ' conectado</span> • ' + matchedPairs.length + ' de ' + REC_CARDS.length + ' prontos para reciclagem in-place (zero duplicatas!).';
          btnSync.disabled = false;
          btnSync.style.opacity = '1';

          if (matchedPairs.length > 0) {{
            btnApply.disabled = false;
            btnApply.style.opacity = '1';
            btnApply.textContent = '♻️ Reciclar ' + matchedPairs.length + ' Card(s) no Lugar (Zero Duplicatas)';
          }}
          if (unmatchedCards.length > 0) {{
            btnUnmatched.style.display = 'inline-block';
            btnUnmatched.textContent = '📤 Enviar apenas os ' + unmatchedCards.length + ' Não-Localizados';
          }}
        }} catch (e) {{
          statusEl.innerHTML = '<span style="color:#D97706; font-weight:700;">○ Anki não detectado.</span> Abra o Anki Desktop com AnkiConnect (CORS <code>"*"</code>) para reciclar no lugar.';
        }}
      }}

      btnApply.addEventListener('click', async () => {{
        btnApply.disabled = true;
        btnApply.textContent = '⏳ Reciclando no lugar...';
        resEl.style.display = 'block';
        resEl.style.color = '#0369A1';
        resEl.textContent = 'Atualizando Frente e Verso das notas originais (mantendo seu histórico SM-2/FSRS)...';

        let ok = 0;
        let fail = 0;
        const okIds = [];
        for (const pair of matchedPairs) {{
          try {{
            const keys = Object.keys(pair.note.fields || {{}});
            if (keys.length >= 2) {{
              const fields = {{}};
              fields[keys[0]] = pair.card.frente;
              fields[keys[1]] = pair.card.verso;
              await ankiCall('updateNoteFields', {{ note: {{ id: pair.note.noteId, fields }} }});
              okIds.push(pair.note.noteId);
              ok++;
            }} else {{
              fail++;
            }}
          }} catch (e) {{
            fail++;
          }}
        }}
        if (okIds.length) {{
          try {{
            await ankiCall('addTags', {{ notes: okIds, tags: 'Reciclado_V5' }});
          }} catch (e) {{}}
        }}
        resEl.style.color = ok > 0 ? '#059669' : '#DC2626';
        resEl.textContent = '♻️ ' + ok + ' card(s) reciclados NO LUGAR no seu Anki! Zero duplicatas criadas e agendamento 100% mantido.' + (fail ? ' (' + fail + ' falharam)' : '');
        btnApply.disabled = false;
        btnApply.textContent = '♻️ Reciclar ' + matchedPairs.length + ' Card(s) no Lugar (Zero Duplicatas)';
      }});

      btnUnmatched.addEventListener('click', async () => {{
        btnUnmatched.disabled = true;
        try {{
          await ankiCall('createDeck', {{ deck: 'Residencia_OS_Inbox' }});
        }} catch (e) {{}}
        const basicModel = availableModels.find(m => m.toLowerCase() === 'básico' || m.toLowerCase() === 'basic')
          || availableModels.find(m => m.toLowerCase().includes('básico') || m.toLowerCase().includes('basic'))
          || 'Basic';
        const notes = unmatchedCards.map(c => {{
          const fields = basicModel.toLowerCase().includes('básico')
            ? {{ 'Frente': c.frente, 'Verso': c.verso }}
            : {{ 'Front': c.frente, 'Back': c.verso }};
          return {{ deckName: 'Residencia_OS_Inbox', modelName: basicModel, fields, options: {{ allowDuplicate: false }}, tags: ['ResidenciaOS_IA', 'Reciclado_V5'] }};
        }});
        try {{
          const ids = await ankiCall('addNotes', {{ notes }});
          const added = ids.filter(x => x !== null).length;
          resEl.style.display = 'block';
          resEl.style.color = '#059669';
          resEl.textContent = '📤 ' + added + ' card(s) não localizados foram enviados ao Residencia_OS_Inbox.';
        }} catch (err) {{
          resEl.style.display = 'block';
          resEl.style.color = '#DC2626';
          resEl.textContent = '❌ Erro: ' + err.message;
        }} finally {{
          btnUnmatched.disabled = false;
        }}
      }});

      btnSync.addEventListener('click', async () => {{
        btnSync.disabled = true;
        btnSync.textContent = '⏳ Sync...';
        try {{
          await ankiCall('sync');
          resEl.style.display = 'block';
          resEl.style.color = '#059669';
          resEl.textContent = '☁️ AnkiDesktop sincronizado com AnkiWeb!';
        }} catch (err) {{
          resEl.style.display = 'block';
          resEl.style.color = '#DC2626';
          resEl.textContent = '❌ Erro no sync: ' + err.message;
        }} finally {{
          btnSync.disabled = false;
          btnSync.textContent = '☁️ Sync AnkiWeb';
        }}
      }});

      scanMatches();
    </script>
    """
    components.html(html_code, height=165 + min(140, len(payload_cards) * 26))



def render_anki_pull_today_widget(
    modo_escuro: bool = False,
    cor_destaque: str = "#0284C7",
    anki_url: str = "http://127.0.0.1:8765",
):
    """
    Widget direto Navegador -> Anki Desktop para puxar a AGENDA DE HOJE (`is:due`)
    mesmo quando o site estiver rodando na nuvem (Streamlit Cloud).
    """
    pal = _widget_palette(modo_escuro, cor_destaque)
    anki_url_clean = (anki_url or "http://127.0.0.1:8765").strip().rstrip("/")
    anki_url_js = json.dumps(anki_url_clean)
    html_code = f"""
    <div style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        background: {pal['bg']}; border: 1px solid {pal['border']}; border-radius: 14px;
        padding: 14px 16px;
    ">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
        <div>
          <div style="font-size:14px; font-weight:800; color:{pal['text']};">📅 Puxar Agenda de Hoje pelo Navegador (PC ou Mobile c/ Túnel)</div>
          <div id="td-status" style="font-size:12px; color:{pal['muted']}; margin-top:2px;">Verificando cards devidos hoje em {html.escape(anki_url_clean)}...</div>
        </div>
        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <select id="td-deck" style="padding:7px 10px; border-radius:8px; border:1px solid {pal['border']}; background:{pal['bg_sub']}; color:{pal['text']}; font-size:12.5px; font-weight:600; min-width:170px;">
            <option value="__ALL__">Todos os Baralhos</option>
          </select>
          <label style="font-size:12px; color:{pal['body']}; display:flex; align-items:center; gap:4px;">
            <input type="checkbox" id="td-inc-new" /> Incluir novos
          </label>
          <button id="td-pull-btn" disabled style="
              background: {pal['accent']}; color:#FFF; border:none; border-radius:8px;
              padding:8px 14px; font-size:12.5px; font-weight:700; cursor:pointer; opacity:0.6;
          ">⬇️ Baixar Agenda de Hoje (.json)</button>
        </div>
      </div>
      <div id="td-msg" style="margin-top:8px; font-size:12px; font-weight:600; color:{pal['body']};"></div>
    </div>
    <script>
      const ANKI_URL = {anki_url_js};
      const SAFE_TD = new Set(['version', 'deckNames', 'findCards', 'cardsInfo', 'notesInfo']);
      const stEl = document.getElementById('td-status');
      const dkEl = document.getElementById('td-deck');
      const incNew = document.getElementById('td-inc-new');
      const btnPull = document.getElementById('td-pull-btn');
      const msgEl = document.getElementById('td-msg');

      async function callAnki(action, params = {{}}) {{
        if (!SAFE_TD.has(action)) throw new Error('Bloqueado: ' + action);
        const r = await fetch(ANKI_URL, {{ method: 'POST', body: JSON.stringify({{ action, version: 6, params }}) }});
        const d = await r.json();
        if (d.error) throw new Error(d.error);
        return d.result;
      }}

      async function initToday() {{
        try {{
          await callAnki('version');
          const decks = await callAnki('deckNames');
          const dueIds = await callAnki('findCards', {{ query: 'is:due' }});
          dkEl.innerHTML = '<option value="__ALL__">📚 Todos os Baralhos</option>';
          decks.sort().forEach(d => {{
            const o = document.createElement('option');
            o.value = d; o.textContent = d;
            dkEl.appendChild(o);
          }});
          stEl.innerHTML = '<span style="color:#10B981;font-weight:700;">● Conectado</span> • <b>' + dueIds.length + '</b> card(s) agendado(s) para revisão hoje no Anki.';
          btnPull.disabled = false;
          btnPull.style.opacity = '1';
        }} catch (e) {{
          stEl.innerHTML = '<span style="color:#F59E0B;font-weight:700;">○ Anki não detectado.</span> Abra o Anki Desktop com AnkiConnect (CORS <code>"*"</code>).';
        }}
      }}

      btnPull.addEventListener('click', async () => {{
        btnPull.disabled = true;
        msgEl.textContent = '⏳ Buscando cards da agenda de hoje...';
        try {{
          const dk = dkEl.value;
          const stFilter = incNew.checked ? '(is:due OR is:new)' : 'is:due';
          const query = dk === '__ALL__' ? stFilter : ('deck:"' + dk + '" ' + stFilter);
          const ids = (await callAnki('findCards', {{ query }})).slice(0, 1500);
          if (!ids.length) {{
            msgEl.textContent = '🎉 Nenhum card pendente para esse filtro hoje!';
            btnPull.disabled = false;
            return;
          }}
          const infos = [];
          for (let i = 0; i < ids.length; i += 100) {{
            msgEl.textContent = '⏳ Baixando cards (' + Math.min(i + 100, ids.length) + ' de ' + ids.length + ')...';
            const lote = await callAnki('cardsInfo', {{ cards: ids.slice(i, i + 100) }});
            if (Array.isArray(lote)) infos.push(...lote);
          }}
          const noteIds = Array.from(new Set(infos.map(ci => ci.note).filter(n => n !== undefined && n !== null)));
          const tagsByNote = {{}};
          for (let i = 0; i < noteIds.length; i += 100) {{
            try {{
              const ninfos = await callAnki('notesInfo', {{ notes: noteIds.slice(i, i + 100) }});
              (ninfos || []).forEach(ni => {{
                if (ni && ni.noteId !== undefined) tagsByNote[ni.noteId] = ni.tags || [];
              }});
            }} catch (_) {{}}
          }}
          const out = [];
          infos.forEach(ci => {{
            const flds = ci.fields || {{}};
            const ks = Object.keys(flds);
            const frente = ks[0] ? (flds[ks[0]].value || '').trim() : (ci.question || '');
            const verso = ks[1] ? (flds[ks[1]].value || '').trim() : (ci.answer || '');
            if (frente) {{
              out.push({{
                card_id: ci.cardId,
                note_id: ci.note,
                deck: ci.deckName || 'Anki',
                model: ci.modelName || '',
                frente,
                verso,
                tags: tagsByNote[ci.note] || [],
                interval: ci.interval || 0,
                ivl: ci.interval || 0,
                reps: ci.reps || 0,
                lapses: ci.lapses || 0,
                factor: ci.factor || 0,
                type: ci.type || 0,
                queue: ci.queue || 0,
                ...(typeof ci.due === 'number' ? {{ due: ci.due }} : {{}}),
                ...(typeof ci.left === 'number' ? {{ left: ci.left }} : {{}}),
                next_reviews: ci.nextReviews || [],
                origem: 'Agenda Anki (' + (ci.deckName || 'Hoje') + ')'
              }});
            }}
          }});
          const blob = new Blob([JSON.stringify(out, null, 2)], {{ type: 'application/json' }});
          const a = document.createElement('a');
          a.href = window.URL.createObjectURL(blob);
          a.download = 'agenda_hoje_anki.json';
          a.click();
          msgEl.innerHTML = '<span style="color:#10B981;">✅ ' + out.length + ' card(s) da agenda baixados! Envie o arquivo no campo logo abaixo para responder aqui.</span>';
        }} catch (e) {{
          msgEl.innerHTML = '<span style="color:#EF4444;">❌ Erro: ' + e.message + '</span>';
        }} finally {{
          btnPull.disabled = false;
        }}
      }});
      initToday();
    </script>
    """
    components.html(html_code, height=130)


def render_anki_sync_answers_widget(
    respostas: list[dict],
    widget_id: str = "anki_ans_sync",
    modo_escuro: bool = False,
    cor_destaque: str = "#0284C7",
    edicoes: list[dict] | None = None,
    novos: list[dict] | None = None,
    anki_url: str = "http://127.0.0.1:8765",
):
    """
    Ponte direta Navegador -> AnkiConnect (PC local ou URL remota/Tailscale) para sincronizar em 1 clique:
    - Respostas marcadas no site/celular (`answerCards`),
    - Otimizações V5 feitas no celular (`updateNoteFields` + tag `Reciclado_V5`),
    - Cards novos enfileirados no celular (`addNotes` na quarentena `Residencia_OS_Inbox`),
    - e `sync` com AnkiWeb (100% não-destrutivo).
    """
    pal = _widget_palette(modo_escuro, cor_destaque)
    anki_url_clean = (anki_url or "http://127.0.0.1:8765").strip().rstrip("/")
    anki_url_js = json.dumps(anki_url_clean)
    payload_ans = [
        {"cardId": int(r["card_id"]), "ease": max(1, min(4, int(r["ease"])))}
        for r in (respostas or [])
        if r.get("card_id") is not None
    ]
    payload_ed = []
    for e in (edicoes or []):
        tipo = e.get("tipo", "fields")
        if tipo == "deck" and e.get("card_id") is not None and e.get("deck"):
            payload_ed.append({"tipo": "deck", "card_id": int(e["card_id"]), "deck": str(e["deck"])})
        elif tipo == "tags" and e.get("note_id") is not None:
            payload_ed.append({
                "tipo": "tags",
                "note_id": int(e["note_id"]),
                "add_tags": " ".join(e.get("add_tags") or []),
                "remove_tags": " ".join(e.get("remove_tags") or []),
            })
        elif tipo == "suspend" and e.get("card_id") is not None:
            payload_ed.append({"tipo": "suspend", "card_id": int(e["card_id"]), "suspender": bool(e.get("suspender", True))})
        elif e.get("note_id") is not None and e.get("frente"):
            payload_ed.append({
                "tipo": "fields",
                "note_id": int(e["note_id"]),
                "frente": limpar_html_card(e.get("frente", "")),
                "verso": limpar_html_card(e.get("verso", "")),
                "marcar_v5": bool(e.get("marcar_v5", True)),
            })
    payload_new = [
        {
            "frente": limpar_html_card(c.get("frente", "")),
            "verso": limpar_html_card(c.get("verso", "")),
            "tags": c.get("tags", []) if isinstance(c.get("tags"), list) else [],
        }
        for c in (novos or [])
        if c.get("frente")
    ]
    total_itens = len(payload_ans) + len(payload_ed) + len(payload_new)
    resumo_parts = []
    if payload_ans:
        resumo_parts.append(f"{len(payload_ans)} resposta(s)")
    if payload_ed:
        resumo_parts.append(f"{len(payload_ed)} otimização(ões) V5")
    if payload_new:
        resumo_parts.append(f"{len(payload_new)} card(s) novo(s)")
    resumo_txt = " + ".join(resumo_parts) or "0 itens"

    ans_json = json.dumps(payload_ans, ensure_ascii=False)
    ed_json = json.dumps(payload_ed, ensure_ascii=False)
    new_json = json.dumps(payload_new, ensure_ascii=False)

    html_code = f"""
    <div style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        background: {pal['bg']}; border: 1px solid {pal['border']}; border-radius: 14px;
        padding: 14px 16px;
    ">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
        <div>
          <div style="font-size:14.5px; font-weight:800; color:{pal['text']};">🔄 Sincronizar Fila ({resumo_txt}) pelo Navegador</div>
          <div id="ans-st-{widget_id}" style="font-size:12px; color:{pal['muted']}; margin-top:2px;">Destino: <code>{html.escape(anki_url_clean)}</code> • Grava respostas, atualiza cards V5 e sincroniza AnkiWeb.</div>
        </div>
        <div style="display:flex; gap:8px; flex-wrap:wrap;">
          <button id="ans-send-{widget_id}" style="
              background: linear-gradient(135deg, #059669 0%, #047857 100%);
              color:#FFF; border:none; border-radius:9px; padding:9px 15px;
              font-size:12.5px; font-weight:700; cursor:pointer;
          ">🚀 Sincronizar {total_itens} Item(ns) + AnkiWeb</button>
        </div>
      </div>
      <div id="ans-res-{widget_id}" style="margin-top:8px; font-size:12.5px; font-weight:700; display:none;"></div>
    </div>
    <script>
      const ANSWERS = {ans_json};
      const EDITS = {ed_json};
      const NEW_CARDS = {new_json};
      const ANKI_API = {anki_url_js};
      const SAFE_ANS = new Set(['version', 'answerCards', 'notesInfo', 'updateNoteFields', 'addTags', 'removeTags', 'changeDeck', 'suspend', 'unsuspend', 'createDeck', 'modelNames', 'addNotes', 'sync']);
      const btn = document.getElementById('ans-send-{widget_id}');
      const resEl = document.getElementById('ans-res-{widget_id}');

      async function callA(action, params = {{}}) {{
        if (!SAFE_ANS.has(action)) throw new Error('Ação bloqueada: ' + action);
        const r = await fetch(ANKI_API, {{ method: 'POST', body: JSON.stringify({{ action, version: 6, params }}) }});
        const d = await r.json();
        if (d.error) throw new Error(d.error);
        return d.result;
      }}

      btn.addEventListener('click', async () => {{
        btn.disabled = true;
        btn.textContent = '⏳ Sincronizando...';
        resEl.style.display = 'block';
        resEl.style.color = '{pal["accent"]}';
        resEl.textContent = 'Conectando ao AnkiConnect...';
        try {{
          await callA('version');
          let okAns = 0, okEd = 0, okNew = 0;

          if (ANSWERS.length) {{
            resEl.textContent = 'Gravando ' + ANSWERS.length + ' resposta(s) no agendador...';
            const r = await callA('answerCards', {{ answers: ANSWERS }});
            okAns = (r || []).filter(Boolean).length;
          }}

          if (EDITS.length) {{
            resEl.textContent = 'Aplicando ' + EDITS.length + ' alteração(ões) de cards/tags/baralho...';
            for (const ed of EDITS) {{
              try {{
                if (ed.tipo === 'deck' && ed.card_id && ed.deck) {{
                  try {{ await callA('createDeck', {{ deck: ed.deck }}); }} catch (_) {{}}
                  await callA('changeDeck', {{ cards: [ed.card_id], deck: ed.deck }});
                  okEd++;
                }} else if (ed.tipo === 'tags' && ed.note_id) {{
                  if (ed.add_tags) await callA('addTags', {{ notes: [ed.note_id], tags: ed.add_tags }});
                  if (ed.remove_tags) await callA('removeTags', {{ notes: [ed.note_id], tags: ed.remove_tags }});
                  okEd++;
                }} else if (ed.tipo === 'suspend' && ed.card_id) {{
                  await callA(ed.suspender ? 'suspend' : 'unsuspend', {{ cards: [ed.card_id] }});
                  okEd++;
                }} else if (ed.note_id && ed.frente) {{
                  const infos = await callA('notesInfo', {{ notes: [ed.note_id] }});
                  const flds = (infos && infos[0] && infos[0].fields) ? infos[0].fields : {{}};
                  const ks = Object.keys(flds);
                  if (ks.length >= 2) {{
                    const fields = {{}};
                    fields[ks[0]] = ed.frente;
                    fields[ks[1]] = ed.verso;
                    await callA('updateNoteFields', {{ note: {{ id: ed.note_id, fields }} }});
                    if (ed.marcar_v5 !== false) {{
                      try {{ await callA('addTags', {{ notes: [ed.note_id], tags: 'Reciclado_V5' }}); }} catch (_) {{}}
                    }}
                    okEd++;
                  }}
                }}
              }} catch (_) {{}}
            }}
          }}

          if (NEW_CARDS.length) {{
            resEl.textContent = 'Enviando ' + NEW_CARDS.length + ' card(s) novo(s) para Residencia_OS_Inbox...';
            try {{ await callA('createDeck', {{ deck: 'Residencia_OS_Inbox' }}); }} catch (_) {{}}
            const models = await callA('modelNames');
            const basicModel = (models || []).find(m => m.toLowerCase().includes('básico') || m.toLowerCase().includes('basic')) || 'Basic';
            const isPt = basicModel.toLowerCase().includes('básico');
            const notes = NEW_CARDS.map(c => ({{
              deckName: 'Residencia_OS_Inbox',
              modelName: basicModel,
              fields: isPt ? {{ Frente: c.frente, Verso: c.verso }} : {{ Front: c.frente, Back: c.verso }},
              options: {{ allowDuplicate: false }},
              tags: Array.from(new Set([...(c.tags || []), 'ResidenciaOS_IA', 'Mobile_Queue']))
            }}));
            const added = await callA('addNotes', {{ notes }});
            okNew = (added || []).filter(x => x !== null).length;
          }}

          let webMsg = '';
          try {{
            await callA('sync');
            webMsg = ' • ☁️ AnkiWeb sincronizado!';
          }} catch (e) {{
            webMsg = ' • (Sync AnkiWeb opcional)';
          }}
          resEl.style.color = '#10B981';
          resEl.textContent = '✅ Concluído: ' + okAns + ' resposta(s), ' + okEd + ' edição(ões) V5 e ' + okNew + ' card(s) novo(s)!' + webMsg + ' Agora clique em "Limpar Fila".';
        }} catch (err) {{
          resEl.style.color = '#EF4444';
          resEl.textContent = '❌ Erro: ' + err.message + ' (confirme se o Anki Desktop está aberto ou configure o túnel HTTPS).';
        }} finally {{
          btn.disabled = false;
          btn.textContent = '🚀 Sincronizar {total_itens} Item(ns) + AnkiWeb';
        }}
      }});
    </script>
    """
    components.html(html_code, height=120)
