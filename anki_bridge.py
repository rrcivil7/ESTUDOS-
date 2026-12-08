import json
import streamlit.components.v1 as components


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


def render_anki_send_widget(cards: list[dict], widget_id: str = "anki_sender"):
    """
    Ponte direta Navegador -> Anki Desktop (funciona mesmo no Streamlit Cloud!).
    Lista os baralhos reais do usuário e envia os cards em 1 clique sem apagar nada.
    """
    cards_json = json.dumps(cards, ensure_ascii=False)
    html_code = f"""
    <div style="
        font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
        background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 14px;
        padding: 16px 18px; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
    ">
      <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">
        <div>
          <div style="font-size:15px; font-weight:700; color:#0F172A;">🛡️ Envio Blindado para o seu Anki Desktop</div>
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
          ">📤 Enviar {len(cards)} Card(s) ao Anki</button>
          <button id="btn-sync-{widget_id}" disabled style="
              background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;
              border-radius: 9px; padding: 9px 12px; font-size: 13px; font-weight: 600; cursor: pointer; opacity: 0.6;
          ">☁️ Sync AnkiWeb</button>
        </div>
      </div>
      <div style="margin-top:8px; display:flex; align-items:center; gap:8px; font-size:12px; color:#334155;">
        <input type="checkbox" id="safe-inbox-{widget_id}" checked />
        <label for="safe-inbox-{widget_id}"><b>Modo Blindado (Quarentena):</b> enviar sempre para o baralho isolado <code>Residencia_OS_Inbox</code> + tag <code>ResidenciaOS_IA</code> (nunca toca nos seus baralhos originais).</label>
      </div>
      <div id="result-box-{widget_id}" style="margin-top:10px; font-size:13px; font-weight:600; display:none;"></div>
    </div>

    <script>
      const CARDS = {cards_json};
      const ANKI_URL = 'http://127.0.0.1:8765';
      const SAFE_ACTIONS = new Set(['version', 'deckNames', 'createDeck', 'modelNames', 'addNotes', 'sync']);
      const msgEl = document.getElementById('conn-msg-{widget_id}');
      const deckEl = document.getElementById('deck-select-{widget_id}');
      const safeInboxEl = document.getElementById('safe-inbox-{widget_id}');
      const btnSend = document.getElementById('btn-send-{widget_id}');
      const btnSync = document.getElementById('btn-sync-{widget_id}');
      const resBox = document.getElementById('result-box-{widget_id}');
      let availableModels = [];

      async function ankiCall(action, params = {{}}) {{
        if (!SAFE_ACTIONS.has(action)) {{
          throw new Error('Ação bloqueada por segurança (somente leitura/adição permitida): ' + action);
        }}
        const r = await fetch(ANKI_URL, {{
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
          msgEl.innerHTML = '<span style="color:#059669; font-weight:700;">● Conectado ao Anki (v' + ver + ')</span> • Proteção ativa: zero risco de apagar ou alterar cards próprios.';
          btnSend.disabled = false;
          btnSend.style.opacity = '1';
          btnSync.disabled = false;
          btnSync.style.opacity = '1';
        }} catch (e) {{
          msgEl.innerHTML = '<span style="color:#D97706; font-weight:700;">○ Anki não detectado.</span> Abra o Anki no PC, adicione <code>"*"</code> em <code>webCorsOriginList</code> do AnkiConnect e reinicie o Anki.';
        }}
      }}

      btnSend.addEventListener('click', async () => {{
        const deckName = safeInboxEl.checked ? 'Residencia_OS_Inbox' : deckEl.value;
        btnSend.disabled = true;
        btnSend.textContent = '⏳ Enviando...';
        resBox.style.display = 'block';
        resBox.style.color = '#0369A1';
        resBox.textContent = 'Garantindo baralho "' + deckName + '" e enviando cards...';

        try {{
          await ankiCall('createDeck', {{ deck: deckName }});
        }} catch (e) {{}}

        const clozeModel = availableModels.find(m => m.toLowerCase().includes('cloze') || m.toLowerCase().includes('omiss')) || 'Cloze';
        const basicModel = availableModels.find(m => m.toLowerCase().includes('básico') || m.toLowerCase().includes('basic')) || 'Basic';

        const notes = CARDS.map(c => {{
          const frente = (c.frente || '').trim();
          const verso = (c.verso || '').trim();
          const baseTags = Array.isArray(c.tags) ? c.tags : [];
          const tags = Array.from(new Set([...baseTags, 'ResidenciaOS_IA']));
          const isCloze = /\\{{\\{{c\\d+::/.test(frente);
          if (isCloze) {{
            const fields = clozeModel.toLowerCase().includes('omiss')
              ? {{ 'Texto': frente, 'Extra': verso }}
              : {{ 'Text': frente, 'Back Extra': verso }};
            return {{ deckName, modelName: clozeModel, fields, options: {{ allowDuplicate: false }}, tags }};
          }} else {{
            const fields = basicModel.toLowerCase().includes('básico')
              ? {{ 'Frente': frente, 'Verso': verso }}
              : {{ 'Front': frente, 'Back': verso }};
            return {{ deckName, modelName: basicModel, fields, options: {{ allowDuplicate: false }}, tags }};
          }}
        }});

        try {{
          const ids = await ankiCall('addNotes', {{ notes }});
          const okCount = ids.filter(id => id !== null).length;
          const dupCount = ids.length - okCount;
          resBox.style.color = '#059669';
          resBox.textContent = '✅ ' + okCount + ' card(s) adicionados com segurança em "' + deckName + '"!' + (dupCount > 0 ? ' (' + dupCount + ' já existiam/ignorados)' : '');
        }} catch (err) {{
          resBox.style.color = '#DC2626';
          resBox.textContent = '❌ Erro ao enviar: ' + err.message;
        }} finally {{
          btnSend.disabled = false;
          btnSend.textContent = '📤 Enviar ' + CARDS.length + ' Card(s) ao Anki';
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
    components.html(html_code, height=160)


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
          ">⬇️ Puxar Baralho do Anki (JSON)</button>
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
      const URL = 'http://127.0.0.1:8765';
      const statusEl = document.getElementById('hub-status');
      const connPanel = document.getElementById('hub-connected-panel');
      const helpPanel = document.getElementById('hub-help-panel');
      const deckSel = document.getElementById('hub-deck');
      const statsEl = document.getElementById('hub-stats');

      async function callAnki(action, params = {}) {
        const r = await fetch(URL, { method: 'POST', body: JSON.stringify({ action, version: 6, params }) });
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
        statsEl.textContent = '⏳ Lendo cards do baralho "' + deck + '"...';
        try {
          const noteIds = await callAnki('findNotes', { query: 'deck:"' + deck + '"' });
          if (!noteIds.length) {
            statsEl.textContent = 'Nenhum card encontrado nesse baralho.';
            return;
          }
          const slice = noteIds.slice(0, 2000);
          const infos = await callAnki('notesInfo', { notes: slice });
          const clean = s => (s || '').replace(/<[^>]+>/g, ' ').replace(/\\s+/g, ' ').trim();
          const cards = infos.map(n => {
            const keys = Object.keys(n.fields || {});
            return {
              frente: keys[0] ? clean(n.fields[keys[0]].value) : '',
              verso: keys[1] ? clean(n.fields[keys[1]].value) : '',
              tags: n.tags || [],
              origem: 'Anki (' + deck + ')'
            };
          }).filter(c => c.frente);

          const blob = new Blob([JSON.stringify(cards, null, 2)], { type: 'application/json' });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = 'anki_sync_' + deck.replace(/[^a-zA-Z0-9]/g, '_') + '.json';
          a.click();
          statsEl.innerHTML = '<span style="color:#059669; font-weight:700;">✅ ' + cards.length + ' cards puxados!</span> Envie o arquivo baixado no importador logo abaixo para atualizar a nuvem.';
        } catch (e) {
          statsEl.innerHTML = '<span style="color:#DC2626;">Erro ao puxar: ' + e.message + '</span>';
        }
      });

      testConnection();
    </script>
    """
    components.html(html_code, height=235)
