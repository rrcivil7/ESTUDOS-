# Instruções do Repositório — ESTUDOS- (V2)

Plataforma de estudos médicos (FastAPI + React/TypeScript PWA) hospedada no Render, com roteamento automático de chaves/modelos Gemini, geração e edição no padrão **Notion CAR 3**, compilador **Anki Flashcard V4** e sincronização bidirecional na branch `data-sync` do GitHub.

## Arquitetura Principal
- **`backend/main.py` & `backend/schemas.py`**: API FastAPI servindo endpoints REST `/api/*` e build estático de `frontend/dist` em produção (`render.yaml`). Autenticação via header `X-App-Password` (`APP_SENHA`). `/api/health` expõe status de chaves Gemini, cooldowns e telemetria sem expor segredos.
- **`backend/core/ai_router.py`**: Orquestração thread-safe (`RLock`) com cascata fixa `MODEL_CASCADE = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.5-flash"]` e pool `GEMINI_API_KEY`..`GEMINI_API_KEY_4`.
  - **429 / `RESOURCE_EXHAUSTED` / `quota`**: mantém o mesmo modelo, aplica cooldown de **60s** na chave e rotaciona imediatamente para a próxima chave livre.
  - **500 / 502 / 503 / 504 / `UNAVAILABLE` / `overloaded` / timeout**: pula imediatamente para o próximo modelo da cascata sem desperdiçar tentativas em outras chaves do modelo congestionado.
  - **400 / `INVALID_ARGUMENT` citando `thinking`**: reenvia imediatamente sem `thinking_config` e memoriza o modelo em `_models_no_thinking`.
  - **Parser resiliente**: `clean_code_fences` e `repair_and_parse_json` removem cercas ```` ```html ````/```` ```json ```` e recuperam JSON parcial/truncado mantendo a raiz estrutural.
  - Telemetria de failover fica registrada apenas em logs do servidor, `/api/health` e `Console Dev` (nunca em banners na interface de estudo).
- **`backend/core/workflows.py`**: Pipelines de geração/otimização/revisão (Anki V4, Questões, Notion CAR 3, Studio Live, Polimento e Auditoria de Imagens).
- **`backend/core/anki_v4_compiler.py`**: Compilador fail-closed de flashcards V4 com pós-processador determinístico `enforce_v4_topics_html`: listas ou blocos principais com `>= 2` respostas viram tópicos alinhados à esquerda com marcador `▸`, preservando cards de resposta única intactos.
- **`backend/core/notion_tools.py` & `backend/core/notion_client.py`**: Padrão didático **CAR 3** (callout inicial *Síntese Rápida*, H1→H3, divisores, negrito/código inline, callouts semânticos azul/amarelo/vermelho/verde, tabelas nativas, toggles, fluxogramas lineares, 2 colunas). Divide automaticamente textos `> 2.000` chars (`NOTION_MAX_TEXT`) e pagina envios `> 100` blocos (`NOTION_MAX_BATCH` + `_overflow_children`).
- **`backend/core/storage.py`**: `GitHubBranchStore` e `StudyRepository` na branch `data-sync` com retry automático em HTTP `409`/`422`, recarga de SHA e `mutate_anki_queue` atômico para evitar perda de fila/agenda.
- **`frontend/src/`**: PWA React/TypeScript + Tailwind com barra superior minimalista (`Notion` | `Anki` + menu `⚙️`), página Anki mobile-first (`100dvh`, barra inferior fixa, isolamento Shadow DOM para HTML de cards, trava contra duplo clique, confirmação granular antes de limpar fila) e `RichNoteComposer` preservando `/comandos`, `Tab`/`Shift+Tab`, seleção multi-linha e `Ctrl+V` de prints. Configurações locais do `Console Dev` são persistidas em `localStorage`.

## Variáveis de Ambiente
- Gemini: `GEMINI_API_KEY`, `GEMINI_API_KEY_2`, `GEMINI_API_KEY_3`, `GEMINI_API_KEY_4`
- Acesso: `APP_SENHA`
- Persistência GitHub: `GITHUB_TOKEN`, `GITHUB_REPO`, `GITHUB_DATA_BRANCH`
- Notion: `NOTION_TOKEN`, `NOTION_PARENT_PAGE_ID`
- **Nunca** imprima, logue ou comite valores reais de chaves, tokens ou senhas.

## Comandos de Verificação e Build
- **Testes unitários offline (com mocks):**
  ```bash
  python3 -m unittest discover -s tests -v
  ```
- **Suíte completa incluindo testes reais (somente leitura em Notion/GitHub):**
  ```bash
  RUN_LIVE_TESTS=1 python3 -m unittest discover -s tests -v
  ```
- **Typecheck e build do frontend:**
  ```bash
  cd frontend && npx tsc --noEmit && npm run build
  ```
