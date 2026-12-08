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
            f'<details class="anki-item" {"open" if len(cards) <= 2 else ""} style="background:{bg_card};color:{txt_card};border:1px solid {borda};border-radius:12px;margin-bottom:10px;overflow:hidden;font-family:\'Plus Jakarta Sans\',sans-serif;">'
            f'<summary style="list-style:none;cursor:pointer;padding:13px 16px;background:{bg_sum};display:flex;align-items:center;justify-content:space-between;gap:12px;user-select:none;">'
            f'<div style="display:flex;align-items:center;gap:10px;min-width:0;">'
            f'<span style="background:rgba(2,132,199,0.18);color:{accent};font-weight:bold;font-size:11px;padding:3px 8px;border-radius:8px;white-space:nowrap;">#{idx}</span>'
            f'<span style="font-size:14px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{html.escape(pergunta_limpa)}</span>'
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


def render_anki_sidebar_status():
    """Widget leve na sidebar que testa a conexão direta Navegador -> Anki Desktop (127.0.0.1:8765)."""
    html_code = """
    <div id="anki-status" style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        display: inline-flex; align-items: center; gap: 8px;
        padding: 6px 12px; border-radius: 999px; font-size: 12px; font-weight: 700;
        background: rgba(148, 163, 184, 0.15); color: #CBD5E1; border: 1px solid rgba(148, 163, 184, 0.3);
        width: 100%; box-sizing: border-box; justify-content: center;
    ">
        <span id="dot">●</span> <span id="txt">Verificando Anki...</span>
    </div>
    <script>
      async function checkAnki() {
        const box = document.getElementById('anki-status');
        const txt = document.getElementById('txt');
        try {
          const res = await fetch('http://127.0.0.1:8765', {
            method: 'POST',
            body: JSON.stringify({ action: 'version', version: 6 })
          });
          const data = await res.json();
          if (data && data.result) {
            box.style.background = 'rgba(16, 185, 129, 0.18)';
            box.style.color = '#34D399';
            box.style.borderColor = 'rgba(16, 185, 129, 0.45)';
            txt.textContent = 'Anki Conectado (v' + data.result + ')';
            return;
          }
        } catch (e) {}
        box.style.background = 'rgba(245, 158, 11, 0.18)';
        box.style.color = '#FBBF24';
        box.style.borderColor = 'rgba(245, 158, 11, 0.45)';
        txt.textContent = 'Anki Desconectado';
      }
      checkAnki();
      setInterval(checkAnki, 8000);
    </script>
    """
    components.html(html_code, height=40)


def render_anki_send_widget(cards: list[dict], widget_id: str = "anki_sender", allow_replace: bool = False):
    """
    Ponte direta Navegador -> Anki Desktop (funciona mesmo no Streamlit Cloud!).
    Envia cards no modelo Básico preservando 100% do HTML V5 estratégico com proteção blindada.
    Quando allow_replace=True, oferece também substituição explícita e confirmada via updateNoteFields.
    """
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
      <div style="margin-top:10px; padding-top:10px; border-top:1px dashed #CBD5E1; display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px;">
        <div style="display:flex; align-items:center; gap:8px; font-size:12px; color:#92400E;">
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
        background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 14px;
        padding: 16px 18px; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
    ">
      <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">
        <div>
          <div style="font-size:15px; font-weight:700; color:#0F172A;">🛡️ Envio Blindado para o seu Anki Desktop (HTML V5 Básico)</div>
          <div id="conn-msg-{widget_id}" style="font-size:12px; color:#64748B; margin-top:2px;">Conectando ao Anki em 127.0.0.1:8765...</div>
        </div>
        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <select id="deck-select-{widget_id}" style="
              padding: 8px 12px; border-radius: 8px; border: 1px solid #CBD5E1;
              font-size: 13px; font-weight: 600; color: #0F172A; background: #F8FAFC; min-width: 190px;
          ">
            <option value="Residencia_OS_Inbox">Residencia_OS_Inbox</option>
          </select>
          <button id="btn-send-{widget_id}" disabled style="
              background: linear-gradient(135deg, #0284C7 0%, #0369A1 100%);
              color: #FFFFFF; border: none; border-radius: 9px; padding: 9px 16px;
              font-size: 13px; font-weight: 700; cursor: pointer; opacity: 0.6;
          ">📤 Enviar {len(cards_clean)} Novo(s) ao Anki</button>
          <button id="btn-sync-{widget_id}" disabled style="
              background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;
              border-radius: 9px; padding: 9px 12px; font-size: 13px; font-weight: 600; cursor: pointer; opacity: 0.6;
          ">☁️ Sync AnkiWeb</button>
        </div>
      </div>
      <div style="margin-top:8px; display:flex; align-items:center; gap:8px; font-size:12px; color:#334155;">
        <input type="checkbox" id="safe-inbox-{widget_id}" checked />
        <label for="safe-inbox-{widget_id}"><b>Modo Blindado (Quarentena):</b> enviar novos cards para <code>Residencia_OS_Inbox</code> + tag <code>ResidenciaOS_IA</code>.</label>
      </div>
      {replace_ui}
      <div id="result-box-{widget_id}" style="margin-top:10px; font-size:13px; font-weight:600; display:none;"></div>
    </div>

    <script>
      const CARDS = {cards_json};
      const ANKI_API_URL = 'http://127.0.0.1:8765';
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


def render_anki_hub_widget():
    """Painel completo de conexão direta Navegador -> Anki Desktop na página Conexão Anki."""
    html_code = """
    <div style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 16px;
        padding: 20px 22px; box-shadow: 0 4px 14px rgba(15, 23, 42, 0.05);
    ">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">
        <div>
          <div style="font-size:17px; font-weight:800; color:#0F172A;">🔌 Ponte Direta Navegador ↔ Anki Desktop</div>
          <div id="hub-status" style="font-size:13px; color:#64748B; margin-top:4px;">Testando conexão com http://127.0.0.1:8765...</div>
        </div>
        <button id="hub-retry" style="
            background: #0284C7; color: #FFFFFF; border: none; border-radius: 9px;
            padding: 8px 14px; font-size: 13px; font-weight: 700; cursor: pointer;
        ">🔄 Testar Conexão</button>
      </div>

      <div id="hub-connected-panel" style="display:none; margin-top:16px; padding-top:16px; border-top:1px solid #E2E8F0;">
        <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
          <select id="hub-deck" style="
              padding: 9px 12px; border-radius: 8px; border: 1px solid #CBD5E1;
              font-size: 13px; font-weight: 600; color: #0F172A; background: #F8FAFC; min-width: 240px;
          "></select>
          <button id="hub-export" style="
              background: linear-gradient(135deg, #059669 0%, #047857 100%);
              color: #FFFFFF; border: none; border-radius: 9px; padding: 9px 16px;
              font-size: 13px; font-weight: 700; cursor: pointer;
          ">⬇️ Puxar Baralho do Anki (HTML Preservado)</button>
          <button id="hub-sync" style="
              background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;
              border-radius: 9px; padding: 9px 14px; font-size: 13px; font-weight: 600; cursor: pointer;
          ">☁️ Sincronizar AnkiWeb</button>
        </div>
        <div id="hub-stats" style="margin-top:12px; font-size:13px; color:#334155;"></div>
      </div>

      <div id="hub-help-panel" style="display:none; margin-top:14px; background:#FFFBEB; border:1px solid #FDE68A; border-radius:10px; padding:12px 14px; font-size:13px; color:#92400E; line-height:1.5;">
        <b>Como conectar em 30 segundos (funciona direto no site na nuvem!):</b><br>
        1. No Anki, abra <b>Ferramentas → Extensões → Anki-Connect → Configurar</b>.<br>
        2. Em <code>"webCorsOriginList"</code>, deixe assim: <code>["http://localhost", "*"]</code> e clique em <b>OK</b>.<br>
        3. <b>Feche e abra o Anki novamente</b> e clique em <b>Testar Conexão</b> acima.
      </div>
    </div>

    <script>
      const ANKI_API_URL = 'http://127.0.0.1:8765';
      const SAFE_HUB_ACTIONS = new Set(['version', 'deckNames', 'getNumCardsReviewedToday', 'findNotes', 'notesInfo', 'sync']);
      const statusEl = document.getElementById('hub-status');
      const connPanel = document.getElementById('hub-connected-panel');
      const helpPanel = document.getElementById('hub-help-panel');
      const deckSel = document.getElementById('hub-deck');
      const statsEl = document.getElementById('hub-stats');

      async function callAnki(action, params = {}) {
        if (!SAFE_HUB_ACTIONS.has(action)) {
          throw new Error('Ação bloqueada por segurança: ' + action);
        }
        const r = await fetch(ANKI_API_URL, { method: 'POST', body: JSON.stringify({ action, version: 6, params }) });
        const d = await r.json();
        if (d.error) throw new Error(d.error);
        return d.result;
      }

      async function testConnection() {
        statusEl.textContent = 'Testando conexão com http://127.0.0.1:8765...';
        try {
          const ver = await callAnki('version');
          const decks = await callAnki('deckNames');
          const reviewedToday = await callAnki('getNumCardsReviewedToday');
          statusEl.innerHTML = '<span style="color:#059669; font-weight:700;">✅ CONECTADO!</span> AnkiConnect v' + ver + ' • ' + decks.length + ' baralhos encontrados • ' + reviewedToday + ' cards revisados hoje no Anki.';
          deckSel.innerHTML = '';
          const optAll = document.createElement('option');
          optAll.value = '__ALL__'; optAll.textContent = '📚 TODOS OS BARALHOS (Coleção Completa)';
          deckSel.appendChild(optAll);
          decks.sort().forEach(d => {
            const o = document.createElement('option');
            o.value = d; o.textContent = d;
            deckSel.appendChild(o);
          });
          connPanel.style.display = 'block';
          helpPanel.style.display = 'none';
        } catch (e) {
          statusEl.innerHTML = '<span style="color:#D97706; font-weight:700;">⚠️ Não conectado ainda.</span> Veja o passo simples abaixo.';
          connPanel.style.display = 'none';
          helpPanel.style.display = 'block';
        }
      }

      document.getElementById('hub-retry').addEventListener('click', testConnection);

      document.getElementById('hub-sync').addEventListener('click', async () => {
        statsEl.textContent = '⏳ Sincronizando com AnkiWeb...';
        try {
          await callAnki('sync');
          statsEl.innerHTML = '<span style="color:#059669; font-weight:700;">☁️ Sincronização com AnkiWeb concluída!</span>';
        } catch (e) {
          statsEl.innerHTML = '<span style="color:#DC2626;">Erro: ' + e.message + '</span>';
        }
      });

      document.getElementById('hub-export').addEventListener('click', async () => {
        const deck = deckSel.value;
        const query = deck === '__ALL__' ? 'deck:*' : 'deck:"' + deck + '"';
        const label = deck === '__ALL__' ? 'Coleção Completa' : deck;
        statsEl.textContent = '⏳ Lendo cards de "' + label + '" (preservando HTML)...';
        try {
          const noteIds = await callAnki('findNotes', { query });
          if (!noteIds.length) {
            statsEl.textContent = 'Nenhum card encontrado.';
            return;
          }
          // Lê em lotes de 500 para suportar coleções enormes sem travar
          const cards = [];
          for (let i = 0; i < noteIds.length; i += 500) {
            const batch = noteIds.slice(i, i + 500);
            statsEl.textContent = '⏳ Importando lote ' + Math.min(i + 500, noteIds.length) + ' de ' + noteIds.length + '...';
            const infos = await callAnki('notesInfo', { notes: batch });
            infos.forEach(n => {
              const keys = Object.keys(n.fields || {});
              const frente = keys[0] ? (n.fields[keys[0]].value || '').trim() : '';
              const verso = keys[1] ? (n.fields[keys[1]].value || '').trim() : '';
              if (frente) {
                cards.push({
                  note_id: n.noteId,
                  frente,
                  verso,
                  tags: n.tags || [],
                  origem: 'Anki (' + label + ')'
                });
              }
            });
          }

          const blob = new Blob([JSON.stringify(cards, null, 2)], { type: 'application/json' });
          const a = document.createElement('a');
          a.href = window.URL.createObjectURL(blob);
          a.download = 'anki_sync_' + label.replace(/[^a-zA-Z0-9]/g, '_') + '.json';
          a.click();
          statsEl.innerHTML = '<span style="color:#059669; font-weight:700;">✅ ' + cards.length + ' cards puxados com HTML intacto!</span> Envie o arquivo baixado no importador logo abaixo.';
        } catch (e) {
          statsEl.innerHTML = '<span style="color:#DC2626;">Erro ao puxar: ' + e.message + '</span>';
        }
      });

      testConnection();
    </script>
    """
    components.html(html_code, height=245)
