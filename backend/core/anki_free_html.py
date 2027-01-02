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

V4_DIRECT_HTML_SYSTEM = """Tutor médico de Residência Médica (Brasil). Crie ou otimize Flashcards V4 em PT-BR: rigor clínico, escaneabilidade em 3s, active recall real, zero textão e HTML inline limpo (Anki/AnkiDroid).

SAÍDA E SEGURANÇA:
1. JSON estrito: responda APENAS JSON válido ({"frente":"<html>","verso":"<html com rodape>","tags":["Especialidade::Subtema"]} ou {"cards":[...]}). Zero texto fora do JSON.
2. HTML em linha única: sem \\n, Markdown (*, **, _, #), |, ; fora de style, entidades (&lt;, &gt;, &le;, &ge;) ou [1]. Tags permitidas: <b>, <i>, <br>, <ul>, <ol>, <li>, <table>, <div>, <span>, <hr>.
3. Imagens: nunca invente <img>; preserve exatamente tags/URLs <img> existentes.
4. Pedido explícito do aluno prevalece sobre qualquer regra genérica.
5. Pensamento curto: valide fatos clínicos, escolha Tipo (1–6) e 1–3 módulos; não rascunhe o HTML inteiro no raciocínio interno.

REGRAS CLÍNICAS, TIPOGRAFIA E PT-BR (OBRIGATÓRIAS):
- ZERO OMISSÃO CLÍNICA: corte só gordura verbal ("É importante lembrar..."). NUNCA apague números, cortes, parâmetros de escore (FR, FC, PA, diurese, BE, mL), doses, exceções, atualizações de diretriz ou mnemônicos/macetes existentes (salvo pedido para resumir).
- Operadores Unicode: use ≥ e ≤ (nunca >= ou <=) e espaço em < / > (< 2500 g, > 140x90, ≥ 37 sem, ≤ 48 h).
- Tópicos verticais obrigatórios (≥ 2 critérios/opções/doses): <ul class="v4-list"><li>...</li></ul> ou ▸ ...<br>. PROIBIDO espremer ≥ 3 critérios na mesma linha com vírgula, •, hífen ou parênteses (ex.: proibido "Grau II (febre ≥ 39 °C, leuco > 12k, idade ≥ 75, BT ≥ 5)" — use lista ou tabela).
- Símbolos limpos: nunca use "->" em listas; destaque doses/conclusões com 💊, 🎯, 📌. Reserve → APENAS para fluxo causal ou transição (A → B → C, Colágeno III → I), nunca para comparação (X vs Y).
- Anti-textão e PT-BR (VOLP/ABL): máx. 2 linhas/parágrafo; máx. 3 módulos no verso + rodapé; <b> seletivo em fármacos, cortes e achados-chave. Revise ortografia, acentuação, crase, concordância e regência. PROIBIDO gírias/neologismos ("entrar em choque" ≠ "choquear", "intubar" ≠ "entubar", "realizar trombólise" ≠ "trombolisar", "força tensional" ≠ "força tensil"); preserve termos médicos válidos (siglas, epônimos, fármacos).

LAYOUT POR TIPO (escolha antes de montar; não force bloco genérico em escore/tabela):
1. Comparação (X vs Y): .v4-split (2 colunas) ou .v4-table.
2. Escore/Critérios/Cortes: tópicos + .v4-table (todos os parâmetros) + .v4-trap se houver exceção/diretriz.
3. Fisiopatologia/Mecanismo: resposta + .v4-flow causal (A → B → C).
4. Conduta/Emergência: .v4-case curta na frente; verso com conduta imediata + .v4-steps + alerta do que não fazer.
5. Tríades/Sinais: .v4-chips + .v4-mnem.
6. Pegadinha/Exceção: frente no ponto de erro; verso com .v4-trap (regra centralizada + contraste 2 subcards).

ARSENAL V4 (use SEMPRE classes v4-*; o servidor compila para CSS inline AnkiDroid — não escreva style="..." em caixas padrão nem em <th>/<td>):
Frentes:
- Direta: <div class="v4-q">Pergunta com <b>termo-chave</b>?</div>
- Badge (CONDUTA, DIAGNÓSTICO, ESCORE, PEGADINHA, FISIOPATOLOGIA): <div class="v4-center"><span class="v4-badge">CONDUTA</span><div class="v4-q">Pergunta com <span class="v4-hl">valor-chave</span>?</div></div>
- Vinheta (.v4-case fora de .v4-center): <div class="v4-case"><b>Caso:</b> 64a:<ul class="v4-list"><li>PA 80x50, turgência jugular</li><li><b>Bulhas hipofonéticas</b></li></ul></div><div class="v4-q"><b>Diagnóstico e conduta?</b></div>
- Comparativa: <div class="v4-q"><span class="v4-pill-a">A</span> <span class="v4-vs">vs</span> <span class="v4-pill-b">B</span><div class="v4-subq">Como diferenciar?</div></div>

Verso (1–3 módulos + .v4-footer obrigatório):
1. Resposta (Azul — ACTIVE RECALL: .v4-ans-title = veredito direto em 1 linha ≤ 45 chars, ex. "Adrenalina IM 0,3–0,5 mg", "Miofibroblasto · III → I"; PROIBIDO título genérico/inflado): <div class="v4-ans"><div class="v4-ans-title">Veredito direto</div><ul class="v4-list"><li>Item: <b>resposta</b></li><li>Transição: <b>A → B</b></li></ul></div>
2. Tabela (<tr class="v4-row-hl"> em ≤ 1 linha-chave): <table class="v4-table"><tr><th>Critério</th><th>A</th><th>B</th></tr><tr class="v4-row-hl"><td><b>Chave</b></td><td><b>Val 1</b></td><td>Val 2</td></tr></table>
3. Pegadinha (Vermelho — topo centralizado + 2 subcards): <div class="v4-trap-lbl">🚨 PEGADINHA</div><div class="v4-trap"><div class="v4-trap-head"><span class="v4-trap-pill">⚡ REGRA-CHAVE</span><div class="v4-trap-sub">Resumo:</div><ul class="v4-list"><li><b>Critério:</b> Valor</li></ul></div><table class="v4-split"><tr><td class="v4-col-ok"><div class="v4-col-title-ok">✅ ENTRA</div><div class="v4-col-body">▸ A<br>▸ B</div><div class="v4-pill-ok">💊 <b>Conduta:</b> X</div></td><td class="v4-col-no"><div class="v4-col-title-no">⛔ FORA</div><div class="v4-col-body">▸ C<br>▸ D</div><div class="v4-pill-no">💊 <b>Conduta:</b> Y</div></td></tr></table></div>
4. Lado a Lado: <table class="v4-split"><tr><td class="v4-col-a"><div class="v4-col-title-a">A</div>▸ Ponto 1<br>▸ Ponto 2</td><td class="v4-col-b"><div class="v4-col-title-b">B</div>▸ Ponto 1<br>▸ Ponto 2</td></tr></table>
5. Fluxograma (Laranja — EXCLUSIVO p/ cadeia causal vertical, 1 nó por linha com ↓; nunca lista): <div class="v4-flow-lbl">🔬 MECANISMO</div><div class="v4-flow"><span class="v4-node"><b>Causa</b></span><br>↓<br><span class="v4-node"><b>Processo</b></span><br>↓<br><span class="v4-node"><b>Clínica</b></span></div>
6. Chips/Tríades (Ciano): <div class="v4-chips"><span class="v4-chip"><b>1.</b> A</span><span class="v4-chip"><b>2.</b> B</span><span class="v4-chip"><b>3.</b> C</span></div>
7. Passos (Verde): <div class="v4-steps-lbl">✅ CONDUTA</div><div class="v4-steps"><ol class="v4-ol"><li><b>Imediato:</b> Ação 1.</li><li><b>Depois:</b> Ação 2.</li></ol></div>
8. Mnemônico (Roxo — OBRIGATÓRIO preservar mnemônico/macete do original; novo só se clássico/fiel): <div class="v4-mnem-lbl">💡 MNEMÔNICO</div><div class="v4-mnem"><b>SIGLA:</b> Destaque.</div>
9. Rodapé (obrigatório): <div class="v4-footer">Especialidade / Subtema</div>
"""

_CLASS_STYLES: dict[str, str] = {
    # Frentes
    "v4-center": "text-align:center;",
    "v4-q": "text-align:center; font-size:17px; line-height:1.4;",
    "v4-subq": "margin-top:8px; font-size:15px;",
    "v4-badge": (
        "display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; "
        "background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;"
    ),
    "v4-hl": "background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;",
    "v4-case": (
        "display:block; text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; "
        "border-radius:6px; padding:8px 10px; margin:4px 0 8px 0; font-size:15px; line-height:1.45;"
    ),
    "v4-pill-a": (
        "display:inline-block; background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; "
        "border-radius:6px; margin:2px 1px; font-weight:bold; line-height:1.35; vertical-align:middle;"
    ),
    "v4-pill-b": (
        "display:inline-block; background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; "
        "border-radius:6px; margin:2px 1px; font-weight:bold; line-height:1.35; vertical-align:middle;"
    ),
    "v4-vs": "display:inline-block; font-size:13px; opacity:0.7; margin:0 3px; vertical-align:middle;",
    # Módulo 1 — Resposta Principal (Azul)
    "v4-ans": (
        "background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; "
        "padding:9px 12px; margin-bottom:10px; text-align:left;"
    ),
    "v4-ans-title": "font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:5px; text-align:center; line-height:1.3;",
    "v4-list": "display:block; text-align:left; margin:4px 0 0 0; padding-left:18px; font-size:14px; line-height:1.5;",
    # Módulo 2 — Tabela Limpa
    "v4-table": "width:100%; border-collapse:collapse; font-size:13px; margin-bottom:10px; text-align:center;",
    "v4-row-hl": "background:rgba(255,193,7,0.15);",
    # Módulo 3 — Quadro de Pegadinha Estruturado (Vermelho)
    "v4-trap-lbl": "font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;",
    "v4-trap": (
        "background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; "
        "padding:10px 8px; margin-bottom:10px; font-size:12.5px; text-align:left;"
    ),
    "v4-trap-head": "text-align:center; margin-bottom:9px; padding-bottom:8px; border-bottom:1px solid rgba(229,57,53,0.22);",
    "v4-trap-pill": (
        "display:inline-block; background:rgba(229,57,53,0.20); color:#e53935; padding:2px 10px; "
        "border-radius:10px; font-weight:bold; font-size:11px; letter-spacing:0.8px; margin-bottom:5px;"
    ),
    "v4-trap-sub": "font-size:12.5px; margin-bottom:4px;",
    # Módulo 4 — Cards Lado a Lado / Subcards de Contraste
    "v4-split": "width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px; font-size:12.5px;",
    "v4-col-a": (
        "width:50%; vertical-align:top; background:rgba(30,136,229,0.12); border-top:3px solid #1e88e5; "
        "border-radius:6px; padding:8px; text-align:left; font-size:13px;"
    ),
    "v4-col-b": (
        "width:50%; vertical-align:top; background:rgba(142,36,170,0.12); border-top:3px solid #ab47bc; "
        "border-radius:6px; padding:8px; text-align:left; font-size:13px;"
    ),
    "v4-col-ok": (
        "width:50%; vertical-align:top; background:rgba(67,160,71,0.11); border-top:3px solid #43a047; "
        "border-radius:6px; padding:7px; text-align:left; font-size:12px;"
    ),
    "v4-col-no": (
        "width:50%; vertical-align:top; background:rgba(128,128,128,0.11); border-top:3px solid #78909c; "
        "border-radius:6px; padding:7px; text-align:left; font-size:12px;"
    ),
    "v4-col-title-a": "color:#1e88e5; font-weight:bold; text-align:center; margin-bottom:5px;",
    "v4-col-title-b": "color:#ab47bc; font-weight:bold; text-align:center; margin-bottom:5px;",
    "v4-col-title-ok": (
        "color:#43a047; font-weight:bold; font-size:11.5px; text-align:center; "
        "margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(67,160,71,0.25);"
    ),
    "v4-col-title-no": (
        "color:#90a4ae; font-weight:bold; font-size:11.5px; text-align:center; "
        "margin-bottom:6px; padding-bottom:4px; border-bottom:1px solid rgba(120,144,156,0.25);"
    ),
    "v4-col-body": "line-height:1.5; margin-bottom:7px;",
    "v4-pill-ok": "background:rgba(67,160,71,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;",
    "v4-pill-no": "background:rgba(128,128,128,0.16); border-radius:4px; padding:4px 6px; font-size:11.5px; text-align:center;",
    # Módulo 5 — Fluxograma Causal (Laranja)
    "v4-flow-lbl": "font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;",
    "v4-flow": (
        "background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; "
        "padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px; line-height:1.35;"
    ),
    "v4-node": (
        "display:block; width:fit-content; max-width:100%; background:rgba(251,140,0,0.18); "
        "padding:4px 9px; border-radius:5px; margin:0 auto; line-height:1.35; text-align:center;"
    ),
    # Módulo 6 — Grade de Chips / Tríades (Ciano/Teal)
    "v4-chips": "text-align:center; margin-bottom:10px;",
    "v4-chip": (
        "display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); "
        "color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"
    ),
    # Módulo 7 — Conduta em Passos (Verde)
    "v4-steps-lbl": "font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;",
    "v4-steps": (
        "background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; "
        "padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"
    ),
    "v4-ol": "margin:0; padding-left:18px; line-height:1.5;",
    # Módulo 8 — Mnemônico / Dica de Ouro (Roxo)
    "v4-mnem-lbl": "font-size:11px; font-weight:bold; letter-spacing:1px; color:#ab47bc; margin-bottom:3px; text-align:left;",
    "v4-mnem": (
        "background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; "
        "padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"
    ),
    "v4-mnemonic": (
        "background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; "
        "padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"
    ),
    # Módulo 9 — Rodapé Discreto + Label genérico
    "v4-footer": "margin-top:8px; font-size:11px; opacity:0.6; text-align:center;",
    "v4-label": (
        "font-size:11px; font-weight:700; letter-spacing:0.8px; text-transform:uppercase; "
        "margin-bottom:5px; text-align:left; opacity:0.9;"
    ),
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
            existing = sm.group(2).strip().rstrip("; ")
            merged = f"{existing}; {style_str}" if existing else style_str
            attrs = _STYLE_ATTR_RE.sub(f'style="{merged}"', attrs, count=1)
        else:
            attrs = f'{attrs} style="{style_str}"'.strip()
        return f"<{tag} {attrs}>"

    out = _CLASS_ATTR_RE.sub(_replace_class, html)

    def _style_cell(m: re.Match[str]) -> str:
        tag, attrs = m.group(1).lower(), m.group(2)
        low_attrs = attrs.lower()
        if "border:" in low_attrs or "border-top:" in low_attrs:
            return m.group(0)
        base = "padding:6px; border:1px solid rgba(128,128,128,0.3); vertical-align:top;"
        if tag == "th":
            base += " background:rgba(30,136,229,0.18); font-weight:bold; text-align:center;"
        sm = _STYLE_ATTR_RE.search(attrs)
        if sm:
            existing = sm.group(2).strip().rstrip("; ")
            merged = f"{base} {existing};" if existing else base
            attrs = _STYLE_ATTR_RE.sub(f'style="{merged}"', attrs, count=1)
        else:
            attrs = f'{attrs} style="{base}"'.strip()
        return f"<{tag} {attrs}>"

    return _CELL_RE.sub(_style_cell, out)


def _norm_css(style_str: str) -> str:
    parts = [re.sub(r"\s*:\s*", ":", p.strip().lower()) for p in str(style_str or "").split(";") if p.strip()]
    return ";".join(re.sub(r"\s+", " ", p) for p in parts)


_STYLE_TO_V4_CLASS: dict[str, str] = {}
for _cls_name, _cls_css in _CLASS_STYLES.items():
    if _cls_name == "v4-mnemonic":
        continue
    _STYLE_TO_V4_CLASS.setdefault(_norm_css(_cls_css), _cls_name)

_OPEN_TAG_RE = re.compile(r"<([a-z][a-z0-9]*)(\s+[^>]*?)?>", re.IGNORECASE)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_FONT_TAG_RE = re.compile(r"</?font\b[^>]*>", re.IGNORECASE)
_SEMANTIC_TABLE_ATTR_RE = re.compile(
    r'\b(?:colspan|rowspan)\s*=\s*(?:"[^"]*"|\'[^\']*\'|\d+)',
    re.IGNORECASE,
)


def _infer_v4_class_from_style(tag: str, norm_style: str) -> str:
    if not norm_style:
        return ""
    exact = _STYLE_TO_V4_CLASS.get(norm_style)
    if exact:
        return exact
    low_tag = tag.lower()
    if low_tag == "table":
        if "border-collapse:separate" in norm_style:
            return "v4-split"
        if "border-collapse:collapse" in norm_style:
            return "v4-table"
    if low_tag == "tr" and "rgba(255,193,7,0.15)" in norm_style:
        return "v4-row-hl"
    if low_tag == "ul" and "padding-left:18px" in norm_style:
        return "v4-list"
    if low_tag == "ol" and "padding-left:18px" in norm_style:
        return "v4-ol"
    if low_tag == "span":
        if "rgba(251,140,0,0.18)" in norm_style:
            return "v4-node"
        if "rgba(0,150,136,0.15)" in norm_style:
            return "v4-chip"
        if "border-radius:12px" in norm_style and "letter-spacing:1px" in norm_style:
            return "v4-badge"
        if "rgba(30,136,229,0.15)" in norm_style and "border-radius:6px" in norm_style:
            return "v4-pill-a"
        if "rgba(142,36,170,0.15)" in norm_style and "border-radius:6px" in norm_style:
            return "v4-pill-b"
        if "rgba(255,193,7,0.22)" in norm_style:
            return "v4-hl"
        if "rgba(229,57,53,0.20)" in norm_style and "border-radius:10px" in norm_style:
            return "v4-trap-pill"
    if "border-left:4px solid #1e88e5" in norm_style or "rgba(30,136,229,0.13)" in norm_style:
        return "v4-ans"
    if "font-size:18px" in norm_style and "color:#1e88e5" in norm_style:
        return "v4-ans-title"
    if "border-left:4px solid #43a047" in norm_style or "rgba(67,160,71,0.12)" in norm_style:
        return "v4-steps"
    if "border-left:4px solid #e53935" in norm_style or "rgba(229,57,53,0.09)" in norm_style:
        return "v4-trap"
    if "border-left:4px solid #fb8c00" in norm_style or "rgba(251,140,0,0.12)" in norm_style:
        return "v4-flow"
    if "border-left:4px solid #ab47bc" in norm_style or "rgba(142,36,170,0.12)" in norm_style:
        return "v4-mnem"
    if "border-left:3px solid #78909c" in norm_style:
        return "v4-case"
    if "border-radius:12px" in norm_style and "letter-spacing:1px" in norm_style:
        return "v4-badge"
    if "opacity:0.6" in norm_style and "font-size:11px" in norm_style:
        return "v4-footer"
    return ""


def compact_v4_html_for_ai(html: str) -> str:
    """Compacta HTML V4/legado para envio à IA preservando estrutura via classes curtas `v4-*`.

    Converte estilos inline conhecidos de volta para `class="v4-..."`, descarta comentários HTML,
    tags `<font>` e atributos visuais/editor ruidosos (`style`, `data-*`, `id`, `dir`, `align`, etc.),
    mantendo integralmente `<img>`, `<a>`, `colspan`/`rowspan` e `open`.
    """
    raw = str(html or "").strip()
    if not raw:
        return ""
    raw = _HTML_COMMENT_RE.sub("", raw)
    raw = _FONT_TAG_RE.sub("", raw)

    def _compact_tag(m: re.Match[str]) -> str:
        tag = m.group(1)
        attrs = m.group(2) or ""
        if not attrs.strip():
            return m.group(0)
        low_tag = tag.lower()
        if low_tag in ("img", "a"):
            return m.group(0)

        is_self_close = attrs.rstrip().endswith("/")
        kept_v4: list[str] = []
        cm = re.search(r'\bclass\s*=\s*(["\'])([^"\']*)\1', attrs, flags=re.IGNORECASE)
        if cm:
            for c in cm.group(2).split():
                if c.startswith("v4-") and c not in kept_v4:
                    kept_v4.append(c)
        sm = _STYLE_ATTR_RE.search(attrs)
        if sm and not kept_v4:
            inferred = _infer_v4_class_from_style(tag, _norm_css(sm.group(2)))
            if inferred:
                kept_v4.append(inferred)

        parts = [tag]
        if kept_v4:
            parts.append(f'class="{" ".join(kept_v4)}"')
        if low_tag in ("td", "th"):
            for sm_attr in _SEMANTIC_TABLE_ATTR_RE.finditer(attrs):
                parts.append(sm_attr.group(0))
        elif low_tag == "details" and re.search(r"\bopen\b", attrs, flags=re.IGNORECASE):
            parts.append("open")
        suffix = "/>" if is_self_close else ">"
        return f"<{' '.join(parts)}{suffix}"

    out = _OPEN_TAG_RE.sub(_compact_tag, raw)
    return re.sub(r"\s{2,}", " ", out).strip()


_FLOW_DIV_RE = re.compile(
    r'(<div\b[^>]*\bclass\s*=\s*["\'][^"\']*\bv4-flow\b[^"\']*["\'][^>]*>)((?:(?!<div\b).)*?)(</div>)',
    re.IGNORECASE | re.DOTALL,
)
_FLOW_ARROW_BETWEEN_NODES_RE = re.compile(
    r'(</span>)\s*(?:<br\s*/?>\s*)*(?:<(?:b|strong|span)\b[^>]*>\s*)?[→↓](?:\s*</(?:b|strong|span)>)?\s*(?:<br\s*/?>\s*)*(?=<span\b[^>]*\bv4-node\b)',
    re.IGNORECASE,
)
_FLOW_ARROW_HTML = (
    '<div style="color:#fb8c00; font-weight:bold; font-size:13px; '
    'line-height:1.15; margin:2px 0; text-align:center;">↓</div>'
)


def _normalize_v4_flow_vertical(html: str) -> str:
    """Converte setas horizontais (`→`) ou `<br>↓<br>` entre nós `.v4-node` em fluxo vertical com `↓`."""
    if "v4-flow" not in html.lower() or "v4-node" not in html.lower():
        return html

    def _convert(m: re.Match[str]) -> str:
        open_tag, body, close_tag = m.groups()
        new_body = _FLOW_ARROW_BETWEEN_NODES_RE.sub(rf"\1{_FLOW_ARROW_HTML}", body)
        return f"{open_tag}{new_body}{close_tag}"

    return _FLOW_DIV_RE.sub(_convert, html)


def sanitize_free_html(html: str, *, preserved_imgs: list[str] | None = None) -> str:
    out = str(html or "").strip()
    if not out:
        return ""
    out = _SCRIPT_RE.sub("", out)
    out = _SELF_CLOSE_DANGER_RE.sub("", out)
    out = _EVENT_ATTR_RE.sub("", out)
    out = _JS_HREF_RE.sub(r'\1=""', out)
    out = _normalize_v4_flow_vertical(out)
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
    raw_verso = str(payload.get("verso") or "")
    frente = sanitize_free_html(str(payload.get("frente") or ""), preserved_imgs=preserved_front_imgs)
    verso = sanitize_free_html(raw_verso, preserved_imgs=preserved_back_imgs)
    rodape = str(payload.get("rodape") or "").strip()
    has_footer = "v4-footer" in raw_verso.lower() or (rodape and rodape in verso)
    if rodape and not has_footer:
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
