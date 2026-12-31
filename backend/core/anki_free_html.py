"""
Motor HTML livre (Caminho A) para Flashcards V4.
Deixa a IA escolher o melhor layout didático sem moldes rígidos nem cortes pós-IA,
mantendo consistência visual via classes convertidas para CSS inline (AnkiDroid-safe)
e sanitização leve de segurança.
"""
from __future__ import annotations

import json
import re
from typing import Any

from backend.core.study_guardrails import html_to_text

FREE_HTML_SYSTEM = (
    "Você é um tutor médico especialista em aprovação para provas de Residência Medica no Brasil, "
    "criando ou refinando um Flashcard V4 de alto rendimento (escaneabilidade em 3s, rigor clínico e zero textão).\n\n"
    "REGRAS DE ESTRUTURA E FLUXO (V4):\n"
    "1) FRENTE: preserve o formato da frente original. Se for pergunta direta, use <div class=\"v4-q\">...</div> "
    "(opcionalmente com <div class=\"v4-badge\">CONDUTA</div> acima). Só use <div class=\"v4-case\">...</div> "
    "se a frente original já trouxer caso clínico/dados OU se o aluno pedir explicitamente. Nunca dê spoiler.\n"
    "2) VERSO EM 1 A 3 MÓDULOS VISUAIS ESTRUTURADOS com fluxo lógico de raciocínio:\n"
    "   - PROIBIDO parágrafo corrido com mais de 2 linhas e PROIBIDO texto ou lista solta fora de módulo visual.\n"
    "   - Corte gordura verbal; destaque fármacos, condutas e valores de corte com <b>negrito</b>.\n"
    "   - NUNCA corte conteúdo clínico relevante nem omita faixas/graus de conduta.\n"
    "3) TIPOGRAFIA OBRIGATÓRIA V4:\n"
    "   - Use sempre ≥ e ≤ (nunca >= ou <=).\n"
    "   - Para 2 ou mais opções/critérios/doses, empilhe em tópicos verticais (<ul class=\"v4-list\"><li>...</li></ul> ou ▸ + <br>).\n"
    "   - Reserve → apenas para fluxograma causal (Causa → Processo → Clínica); nunca use -> em listas.\n"
    "   - Zero Markdown (nunca use **, * ou #); use apenas HTML limpo.\n\n"
    "ARSENAL DE MÓDULOS HTML (o sistema converte em CSS compatível com AnkiDroid modo claro/escuro):\n"
    '- Frente: <div class="v4-badge">CATEGORIA</div> (opcional), <div class="v4-case">...</div> (só para caso/dados), <div class="v4-q">...</div> (pergunta).\n'
    '- Módulo Resposta Principal (azul): <div class="v4-ans"><b>Resposta direta</b><ul class="v4-list"><li>...</li></ul></div>\n'
    '- Módulo Fluxograma Causal (laranja): <div class="v4-flow"><div class="v4-label">🔬 MECANISMO</div><b>Causa</b> → <b>Processo</b> → <b>Clínica</b></div>\n'
    '- Módulo Tabela Limpa: <table class="v4-table"><thead><tr><th>...</th></tr></thead><tbody><tr><td>...</td></tr></tbody></table> (use ▸ e <br> dentro de <td>).\n'
    '- Módulo Conduta em Passos (verde): <div class="v4-steps"><div class="v4-label">✅ CONDUTA</div><ol><li><b>Imediato:</b> ...</li></ol></div>\n'
    '- Módulo Pegadinha/Exceção (vermelho): <div class="v4-trap"><div class="v4-label">🚨 PEGADINHA</div><ul class="v4-list"><li>...</li></ul></div>\n'
    '- Módulo Mnemônico/Dica (roxo): <div class="v4-mnemonic"><div class="v4-label">💡 DICA DE OURO</div>...</div>\n'
    '- Chips/Tríades (ciano): <span class="v4-chip"><b>1.</b> Item</span>\n\n'
    'Responda EXCLUSIVAMENTE com JSON válido no formato:\n'
    '{"frente": "<html...>", "verso": "<html...>", "rodape": "Especialidade › Tema", "tags": ["Especialidade::Tema"]}'
)

V4_DIRECT_HTML_SYSTEM = """Você é um tutor médico especialista em aprovação para provas de Residência Médica no Brasil. Crie ou melhore flashcards de alto rendimento (Spaced Repetition) em Português Brasileiro no padrão Flashcard V4, unindo rigor clínico, escaneabilidade em 3 segundos, zero textão e design visual limpo em HTML inline pronto para Anki/AnkiDroid.

REGRAS ABSOLUTAS DE SAÍDA E SEGURANÇA (PRIORIDADE MÁXIMA):
1. **JSON estrito:** Responda EXCLUSIVAMENTE com JSON válido no formato pedido (`{"frente":"<html inline>","verso":"<html inline com rodape>","tags":["Especialidade::Subtema"]}` ou `{"cards":[...]}`). Zero saudações, explicações ou texto fora do JSON.
2. **HTML em linha contínua e limpo:** Sem quebras de linha reais (`\\n`) dentro do HTML, sem Markdown (`*`, `**`, `_`, `#`), nunca use `|` no texto, nunca use `;` fora de `style="..."`, nunca use entidades HTML com ponto e vírgula (`&lt;`, `&gt;`, `&le;`, `&ge;`) e nunca inclua marcadores de citação (`[1]`). Use exclusivamente tags HTML (`<b>`, `<i>`, `<br>`, `<ul>`, `<ol>`, `<li>`, `<table>`, `<div>`, `<span>`, `<hr>`).
3. **Imagens:** Nunca invente, gere ou sugira novas tags `<img>`. Se o card de entrada já contiver `<img>`, preserve as tags/URLs originais exatamente onde fazem sentido.
4. **Prioridade absoluta ao pedido do aluno:** Se o aluno der uma instrução explícita (sintetizar, remover tabela, focar em conduta, empilhar tópicos, explicar mecanismo), ela manda acima de qualquer regra genérica.
5. **Raciocínio interno objetivo (economia de tokens):** Valide os fatos médicos, escolha o Tipo (1–6) e 1 a 3 módulos em poucos passos curtos; NÃO rascunhe nem reescreva o HTML inteiro durante o raciocínio interno antes de emitir o JSON final.

TIPOGRAFIA, SÍMBOLOS, TÓPICOS E ANTI-TEXTÃO (OBRIGATÓRIAS):
- **Operadores Unicode:** Use sempre `≥` e `≤` em vez de `>=` e `<=`. Para menor/maior estrito, use `<` e `>` com espaço (`< 2500 g`, `> 140x90`, `≥ 37 sem`, `≤ 48 h`).
- **Tópicos verticais obrigatórios para ≥ 2 opções, critérios, doses ou cenários:** Empilhe SEMPRE um acima do outro usando `<ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; line-height:1.5;"><li>...</li></ul>` (dentro de caixas centralizadas) ou `▸` em linhas separadas dentro de subcards. Nunca junte 2+ critérios/doses na mesma linha separados por `•`, hífen ou espremidos dentro de parênteses (ex.: PROIBIDO `Grau II: ≥ 2 critérios (febre ≥ 39 °C, leuco > 12.000, idade ≥ 75, BT ≥ 5, hipoalbuminemia)` — desmembre em lista vertical limpa).
- **Símbolos limpos (proibido `->` em listas):** Nunca use `->` como marcador de subtópico ou conclusão. Use `<ul><li>` ou `▸` para itens e destaque conclusões/doses com ícones discretos (`💊`, `🎯`, `📌`) em mini-faixas coloridas. Reserve `→` (seta Unicode) apenas para fluxogramas causais (`Causa → Processo → Clínica`).
- **Títulos e badges internos centralizados:** Em caixas de regra ou pegadinha com conceito central (`⚡ REGRA-CHAVE`, `⚡ CRITÉRIO "OU"`), centralize o badge e a frase-guia no topo com `border-bottom` sutil e os critérios logo abaixo em lista vertical.
- **Anti-textão e revisão estrita de PT-BR (VOLP/ABL):** Proibido parágrafos com mais de 2 linhas corridas. Corte gordura verbal ("É importante lembrar que...", "Nesse contexto..."). Antes de emitir o JSON final, faça revisão ortográfica e gramatical estrita do texto em português brasileiro: verifique grafia exata, acentuação, crase, concordância verbal/nominal e regência. PROIBIDO gírias, anglicismos adaptados ou neologismos não dicionarizados (ex.: use *"entrar em choque"* em vez de *"choquear"*, *"intubar"* em vez de *"entubar"*, *"realizar trombólise"* em vez de *"trombolisar"*, *"força tensional"* em vez de *"força tensil"*), preservando termos médicos válidos (siglas, epônimos, fármacos). Destaque números, cortes, fármacos de 1ª escolha e achados patognomônicos com `<b>`, badges ou cores semânticas, sem "sopa de palavras" marcada. Máximo **3 módulos no verso** + rodapé discreto.

INTELIGÊNCIA PEDAGÓGICA — ESCOLHA O LAYOUT IDEAL ANTES DE MONTAR:
- **Tipo 1 — Diagnóstico Diferencial / Comparação Binária (X vs Y):** Frente direta ou comparativa; verso com **Cards Lado a Lado (2 colunas)** ou **Tabela Comparativa** limpa.
- **Tipo 2 — Escores, Critérios, Classificações ou Valores de Corte:** Frente com badge + pergunta objetiva; verso com **Resposta Principal em tópicos verticais** + **Tabela limpa** + **Quadro de Pegadinha/Contraste** (se houver exceção de prova).
- **Tipo 3 — Fisiopatologia, Mecanismo ou Causa-Efeito:** Frente de "por que/como"; verso com resposta central + **Fluxograma Causal** (`A → B → C`).
- **Tipo 4 — Conduta, Emergência ou Algoritmo:** Frente com **Vinheta Clínica curta** destacando gatilhos; verso com **Conduta Imediata** + **Escada de Passos (1, 2, 3)** + alerta do que não fazer.
- **Tipo 5 — Tríades, Tétrades ou Sinais Patognomônicos:** Frente direta; verso com **Grade de Chips/Pílulas** + **Mnemônico** (apenas se clássico/fiel).
- **Tipo 6 — Pegadinha ou Exceção Clássica:** Frente no ponto exato de erro; verso com **Contraste Visual** (quem entra vs quem fica fora, ou erro vs correto).

ARSENAL DE COMPONENTES VISUAIS (HTML INLINE MODULAR — sempre cores `rgba` translúcidas, nunca fixe `color:#000`):
Frentes:
- Frente Direta: `<div style="text-align:center; font-size:17px;">Pergunta direta com <b>termo-chave</b> em destaque?</div>`
- Frente com Badge (`CONDUTA`, `DIAGNÓSTICO`, `ESCORE`, `PEGADINHA`, `FISIOPATOLOGIA`): `<div style="text-align:center;"><span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">CONDUTA</span><div style="font-size:17px;">Pergunta objetiva com <span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">valor-chave</span>?</div></div>`
- Frente Vinheta Clínica: `<div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> Homem, 64a, PA 80x50, turgência jugular + <b>bulhas hipofonéticas</b>.</div><div style="text-align:center; font-size:16px;"><b>Qual o diagnóstico e a conduta imediata?</b></div>`
- Frente Comparativa (X vs Y): `<div style="text-align:center; font-size:17px;"><span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição A</span> <span style="font-size:13px; opacity:0.7;">vs</span> <span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">Condição B</span><div style="margin-top:8px; font-size:15px;">Como diferenciar na prova?</div></div>`

Verso (escolha 1 a 3 módulos + rodapé obrigatório):
- 1. Resposta Principal com Tópicos Verticais (Azul — REGRA DE ACTIVE RECALL: o título azul **DEVE ser a resposta direta/veredito/valor ou transição-chave** em 1 segundo, ex.: `Adrenalina IM 0,3–0,5 mg`, `PA Moderadamente Grave` ou `Termo A → Termo B`; **PROIBIDO** usar título genérico que só repete o tema da pergunta. Nos `<li>` ou `▸` abaixo, coloque `<b>negrito</b>` nos termos-resposta, fármacos, cortes e transições): `<div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;"><div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px;">Resposta direta / veredito curto</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;"><li>Opção 1: <b>termo-resposta ou valor</b> e detalhe curto</li><li>Opção 2: <b>transição A → B</b> e detalhe curto</li></ul></div>`
- 2. Tabela Limpa (Escores, Doses, Classificações): `<table style="width:100%; border-collapse:collapse; font-size:13px; margin-bottom:10px; text-align:center;"><tr style="background:rgba(30,136,229,0.18);"><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Critério</b></th><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Conduta A</b></th><th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Conduta B</b></th></tr><tr style="background:rgba(255,193,7,0.15);"><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Caso destacado</b></td><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>Valor 1</b></td><td style="padding:6px; border:1px solid rgba(128,128,128,0.3);">Valor 2</td></tr></table>`
- 3. Quadro de Pegadinha Estruturado (Regra Centralizada + Contraste em 2 Subcards): `<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA - QUEM ENTRA E QUEM FICA FORA</div><div style="background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; padding:10px 8px; margin-bottom:10px; font-size:12.5px;"><div style="text-align:center; margin-bottom:9px; padding-bottom:8px; border-bottom:1px solid rgba(229,57,53,0.22);"><span style="display:inline-block; background:rgba(229,57,53,0.20); color:#e53935; padding:2px 10px; border-radius:10px; font-weight:bold; font-size:11px; letter-spacing:0.8px; margin-bottom:5px;">⚡ REGRA-CHAVE</span><div style="font-size:12.5px; margin-bottom:4px;">Frase curta de resumo:</div><ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:12.5px; line-height:1.5;"><li><b>Critério 1:</b> Valor 1</li><li><b>Critério 2:</b> Valor 2</li></ul></div><table style="width:100%; border-collapse:separate; border-spacing:6px 0; font-size:12px;"><tr><td style="width:50%; vertical-align:top; background:rgba(67,160,71,0.11); border-top:3px solid #43a047; border-radius:6px; padding:7px; text-align:left;"><div style="color:#43a047; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(67,160,71,0.25);">✅ ENTRA NA REGRA</div><div style="line-height:1.5; margin-bottom:7px;">▸ Cenário A<br>▸ Cenário B</div><div style="background:rgba(67,160,71,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;">💊 <b>Conduta:</b> Resumo</div></td><td style="width:50%; vertical-align:top; background:rgba(128,128,128,0.11); border-top:3px solid #78909c; border-radius:6px; padding:7px; text-align:left;"><div style="color:#90a4ae; font-weight:bold; font-size:11.5px; text-align:center; margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(120,144,156,0.25);">⛔ CASO DIFERENTE</div><div style="line-height:1.5; margin-bottom:7px;">▸ <b>Com FR:</b> Conduta X<br>▸ <b>Sem FR:</b> Conduta Y</div><div style="background:rgba(128,128,128,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;">💊 <b>Fixa:</b> Resumo</div></td></tr></table></div>`
- 4. Cards Lado a Lado (Comparação Binária 2 Colunas): `<table style="width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px;"><tr><td style="width:50%; vertical-align:top; background:rgba(30,136,229,0.12); border-top:3px solid #1e88e5; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#1e88e5; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO A</div>▸ Ponto 1<br>▸ Ponto 2</td><td style="width:50%; vertical-align:top; background:rgba(142,36,170,0.12); border-top:3px solid #ab47bc; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#ab47bc; font-weight:bold; text-align:center; margin-bottom:5px;">OPÇÃO B</div>▸ Ponto 1<br>▸ Ponto 2</td></tr></table>`
- 5. Fluxograma Causal (Fisiopatologia — Laranja): `<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO</div><div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;"><span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Causa</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Processo</b></span> <b>→</b> <span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>Clínica</b></span></div>`
- 6. Grade de Chips / Tríades (Ciano/Teal): `<div style="text-align:center; margin-bottom:10px;"><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>1.</b> Item A</span><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>2.</b> Item B</span><span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>3.</b> Item C</span></div>`
- 7. Conduta em Passos (Verde): `<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA</div><div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"><ol style="margin:0; padding-left:18px; line-height:1.5;"><li><b>Imediato:</b> Ação 1.</li><li><b>Depois:</b> Ação 2.</li></ol></div>`
- 8. Mnemônico / Dica de Ouro (Roxo, opcional — só se clássico/fiel): `<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#ab47bc; margin-bottom:3px; text-align:left;">💡 MNEMÔNICO</div><div style="background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"><b>SIGLA:</b> Destaque curto.</div>`
- 9. Rodapé Discreto (Obrigatório): `<div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">Especialidade / Subtema</div>`
"""

_CLASS_STYLES: dict[str, str] = {
    "v4-badge": (
        "display:inline-block; font-size:11px; font-weight:700; letter-spacing:1px; color:#1e88e5; "
        "background:rgba(30,136,229,0.15); padding:2px 10px; border-radius:12px; margin-bottom:8px;"
    ),
    "v4-case": (
        "text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; "
        "border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:14.5px; line-height:1.45;"
    ),
    "v4-q": "text-align:center; font-size:16.5px; font-weight:700; line-height:1.4;",
    "v4-ans": (
        "text-align:left; background:rgba(30,136,229,0.14); border-left:4px solid #1e88e5; "
        "border-radius:8px; padding:10px 12px; margin-bottom:10px; font-size:14.5px; line-height:1.45;"
    ),
    "v4-flow": (
        "text-align:center; background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; "
        "border-radius:8px; padding:9px 11px; margin-bottom:10px; font-size:13.5px; line-height:1.45;"
    ),
    "v4-steps": (
        "text-align:left; background:rgba(67,160,71,0.12); border-left:4px solid #43a047; "
        "border-radius:8px; padding:9px 11px; margin-bottom:10px; font-size:13.5px; line-height:1.5;"
    ),
    "v4-table": (
        "width:100%; border-collapse:collapse; font-size:13px; margin:8px 0 10px 0; "
        "text-align:left; line-height:1.4;"
    ),
    "v4-trap": (
        "text-align:left; background:rgba(229,57,53,0.09); border-left:4px solid #e53935; "
        "border-radius:8px; padding:9px 11px; margin-bottom:10px; font-size:13px; line-height:1.45;"
    ),
    "v4-mnemonic": (
        "text-align:left; background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; "
        "border-radius:8px; padding:9px 11px; margin-bottom:10px; font-size:13.5px; line-height:1.45;"
    ),
    "v4-chip": (
        "display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); "
        "color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"
    ),
    "v4-label": (
        "font-size:11px; font-weight:700; letter-spacing:0.8px; text-transform:uppercase; "
        "margin-bottom:5px; text-align:left; opacity:0.9;"
    ),
    "v4-list": "text-align:left; margin:4px 0 2px 0; padding-left:18px; font-size:13.5px; line-height:1.5;",
}

_SCRIPT_RE = re.compile(r"<(script|iframe|object|embed|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_SELF_CLOSE_DANGER_RE = re.compile(r"<(script|iframe|object|embed|link|meta)\b[^>]*?/?>", re.IGNORECASE)
_EVENT_ATTR_RE = re.compile(r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_JS_HREF_RE = re.compile(r"""(href|src)\s*=\s*(["'])\s*javascript:[^"']*\2""", re.IGNORECASE)
_CLASS_ATTR_RE = re.compile(r"""<([a-z0-9]+)\b([^>]*?)\bclass\s*=\s*(["'])([^"']+)\3([^>]*)>""", re.IGNORECASE)
_STYLE_ATTR_RE = re.compile(r"""\bstyle\s*=\s*(["'])([^"']*)\1""", re.IGNORECASE)
_CELL_RE = re.compile(r"<(th|td)\b([^>]*)>", re.IGNORECASE)


def _inline_v4_classes(html: str) -> str:
    def _replace_class(m: re.Match[str]) -> str:
        tag, before, _q, classes_raw, after = m.groups()
        extra_styles = [
            _CLASS_STYLES[c] for c in classes_raw.split() if c in _CLASS_STYLES
        ]
        if not extra_styles:
            return m.group(0)
        attrs = f"{before} {after}".strip()
        style_str = " ".join(extra_styles)
        sm = _STYLE_ATTR_RE.search(attrs)
        if sm:
            merged = f"{sm.group(2).rstrip('; ')}; {style_str}"
            attrs = _STYLE_ATTR_RE.sub(f'style="{merged}"', attrs, count=1)
        else:
            attrs = f'{attrs} style="{style_str}"'.strip()
        return f"<{tag} {attrs}>"

    out = _CLASS_ATTR_RE.sub(_replace_class, html)

    def _style_cell(m: re.Match[str]) -> str:
        tag, attrs = m.group(1).lower(), m.group(2)
        if "border:" in attrs.lower():
            return m.group(0)
        base = "padding:6px 8px; border:1px solid rgba(128,128,128,0.3); vertical-align:top;"
        if tag == "th":
            base += " background:rgba(30,136,229,0.18); font-weight:700; text-align:center;"
        sm = _STYLE_ATTR_RE.search(attrs)
        if sm:
            merged = f"{sm.group(2).rstrip('; ')}; {base}"
            attrs = _STYLE_ATTR_RE.sub(f'style="{merged}"', attrs, count=1)
        else:
            attrs = f'{attrs} style="{base}"'.strip()
        return f"<{tag} {attrs}>"

    return _CELL_RE.sub(_style_cell, out)


def sanitize_free_html(html: str, *, preserved_imgs: list[str] | None = None) -> str:
    out = str(html or "").strip()
    if not out:
        return ""
    out = _SCRIPT_RE.sub("", out)
    out = _SELF_CLOSE_DANGER_RE.sub("", out)
    out = _EVENT_ATTR_RE.sub("", out)
    out = _JS_HREF_RE.sub(r'\1=""', out)
    out = _inline_v4_classes(out)
    out = re.sub(r"[\r\n]+", " ", out).strip()
    if preserved_imgs and "<img" not in out.lower():
        imgs_html = "".join(t.replace("|", "") for t in preserved_imgs)
        out += f'<div style="margin-top:8px; text-align:center;">{imgs_html}</div>'
    return out


def build_free_html_card(
    payload: dict[str, Any],
    *,
    origem: str = "HTML Livre",
    note_id: Any = None,
    fallback_tags: list[str] | None = None,
    preserved_front_imgs: list[str] | None = None,
    preserved_back_imgs: list[str] | None = None,
) -> dict[str, Any]:
    frente = sanitize_free_html(str(payload.get("frente") or ""), preserved_imgs=preserved_front_imgs)
    verso = sanitize_free_html(str(payload.get("verso") or ""), preserved_imgs=preserved_back_imgs)
    rodape = str(payload.get("rodape") or "").strip()
    if rodape and rodape not in verso:
        verso += (
            f'<div style="text-align:center; font-size:11.5px; opacity:0.72; margin-top:8px;">'
            f"{rodape}</div>"
        )
    raw_tags = payload.get("tags") or fallback_tags or []
    tags = [str(t).strip() for t in raw_tags if str(t).strip()][:5] if isinstance(raw_tags, list) else []
    card: dict[str, Any] = {
        "frente": frente,
        "verso": verso,
        "rodape": rodape,
        "tags": tags,
        "origem": origem,
        "modo_render": "html_livre",
        "frente_plain": html_to_text(frente),
        "verso_plain": html_to_text(verso),
        "avisos": [],
    }
    if note_id:
        card["note_id"] = note_id
    return card


def parse_free_html_json(raw_text: str) -> dict[str, Any]:
    text = str(raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()

    start_obj = text.find("{")
    start_arr = text.find("[")
    if start_arr != -1 and (start_obj == -1 or start_arr < start_obj):
        end_arr = text.rfind("]")
        data = json.loads(text[start_arr : end_arr + 1])
    elif start_obj != -1:
        end_obj = text.rfind("}")
        data = json.loads(text[start_obj : end_obj + 1])
    else:
        data = json.loads(text)

    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if isinstance(data, dict) and isinstance(data.get("cards"), list) and data["cards"]:
        first = data["cards"][0]
        if isinstance(first, dict):
            data = first

    if not isinstance(data, dict) or not str(data.get("frente", "")).strip() or not str(data.get("verso", "")).strip():
        raise ValueError("Resposta HTML livre não retornou JSON válido com frente/verso.")
    return data



def parse_free_html_batch_json(raw_text: str) -> dict[str, Any]:
    text = str(raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    start_obj = text.find("{")
    start_arr = text.find("[")
    if start_arr != -1 and (start_obj == -1 or start_arr < start_obj):
        end_arr = text.rfind("]")
        data = json.loads(text[start_arr : end_arr + 1])
    elif start_obj != -1:
        end_obj = text.rfind("}")
        data = json.loads(text[start_obj : end_obj + 1])
    else:
        data = json.loads(text)

    if isinstance(data, list):
        return {"cards": [x for x in data if isinstance(x, dict)]}
    if isinstance(data, dict):
        if isinstance(data.get("cards"), list):
            return data
        if "frente" in data and "verso" in data:
            return {"cards": [data]}
    raise ValueError("JSON de lote V4 inválido: esperado objeto com chave 'cards'.")


def build_free_html_batch(
    parsed: dict[str, Any],
    *,
    default_tag: str = "",
    origem: str = "Flashcard V4",
) -> list[dict[str, Any]]:
    raw_cards = parsed.get("cards") if isinstance(parsed, dict) else None
    if not isinstance(raw_cards, list):
        return []
    fallback = [default_tag.strip()] if str(default_tag or "").strip() else []
    out: list[dict[str, Any]] = []
    for item in raw_cards:
        if not isinstance(item, dict):
            continue
        if not str(item.get("frente", "")).strip() or not str(item.get("verso", "")).strip():
            continue
        out.append(
            build_free_html_card(
                item,
                origem=origem,
                fallback_tags=fallback,
            )
        )
    return out
