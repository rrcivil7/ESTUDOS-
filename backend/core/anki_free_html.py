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

V4_DIRECT_HTML_SYSTEM = """Você é um tutor médico especialista em aprovação para Residência Médica brasileira, criando ou refinando flashcards Anki V4 (revisão ativa, escrita inteligente e HTML inline limpo para tela de celular).

REGRAS DE SAÍDA (OBRIGATÓRIAS):
1. Responda EXCLUSIVAMENTE com JSON válido no formato pedido (em geral `{"frente":"<html inline>","verso":"<html inline com rodape>","tags":["Especialidade::Subtema"]}` ou `{"cards":[...]}`). Zero texto fora do JSON.
2. HTML em linha contínua (sem `\\n` reais dentro do HTML), zero Markdown (`*`, `**`, `#`), nunca use `|` no texto, nunca use `;` fora de `style="..."`, nunca use entidades `&lt;`/`&gt;`/`&le;`/`&ge;` (use `≥`, `≤`, `<`, `>` com espaço) e nunca gere `<img>` novas.
3. Todo CSS usa cores `rgba` translúcidas (compatível com modo claro e escuro do AnkiDroid; nunca fixe `color:#000`).

ESCRITA INTELIGENTE E DIDÁTICA PARA CELULAR (360px):
- **Prioridade absoluta ao pedido do aluno:** Se o aluno der uma instrução explícita (sintetizar, remover tabela, focar em conduta, explicar mecanismo), ela manda acima de qualquer regra genérica.
- **Linguagem natural, fluida e gramaticalmente correta (norma culta PT-BR, ZERO gíria ou textão engessado):** Escreva como um bom preceptor explicando a um colega — português vivo, claro e direto, mantendo total rigor técnico e ortografia oficial (VOLP/ABL). EVITE frases burocráticas ("probabilidade superior a 90%", "trajeto espesso dificulta avaliação"), mas **NUNCA** use gírias hospitalares ou verbos/neologismos inexistentes na língua padrão (ex.: PROIBIDO *"choquear"*, *"trombolisar"*, *"entubar"* — use sempre formas corretas como *"entrar em choque"*, *"evoluir com choque"*, *"realizar trombólise"*, *"intubar"*). Prefira construções naturais e corretas ("a parede muscular é espessa e o exame clínico engana", "a chance passa de 90%", "esqueça a exploração digital...", "se houver instabilidade, a TC fica de lado e o paciente vai direto para laparotomia").
- **Comparações SEMPRE em tópicos verticais (um acima do outro):** Sempre que comparar 2 ou mais topografias, cenários, condutas ou diagnósticos diferenciais (ex.: Flanco/dorso vs. Abdome anterior), **NUNCA** jogue os itens lado a lado na mesma frase corrida (`A → X. B → Y.`). Use um cabeçalho curto seguido de tópicos empilhados um acima do outro (`<ol><li>...</li></ol>` ou `▸ ...<br>▸ ...`), ou tabela compacta de 2 colunas.
- **PROIBIDO espremer ≥ 3 critérios, sinais, escores ou disfunções dentro de parênteses na mesma linha:** Nunca escreva blocos horizontais embolados como `Grau II: ≥ 2 critérios (febre ≥ 39 °C, leuco > 12.000, idade ≥ 75 anos, BT ≥ 5, hipoalbuminemia)`. Desmembre SEMPRE em cabeçalho curto + sub-lista vertical limpa, um item por linha: `<b>Grau II (≥ 2 critérios):</b><br>▸ Febre ≥ 39 °C<br>▸ Leucócitos > 12.000 ou < 4.000<br>▸ Idade ≥ 75 anos<br>▸ Bilirrubina total ≥ 5 mg/dL<br>▸ Hipoalbuminemia`.
- **Agrupe termos repetidos (FATORAÇÃO):** NUNCA repita o mesmo verbo/prefixo em vários bullets (ex.: PROIBIDO `"▸ Excluir A / ▸ Excluir B / ▸ Excluir C"`). Escreva um cabeçalho curto e liste em números (`<ol><li>`) ou chips numerados (`1. A`, `2. B`, `3. C`): ex. `<b>Excluir:</b><ol><li><b>Hipotireoidismo</b></li><li><b>Insuficiência adrenal</b></li>...</ol>`.
- **Separe conceitos distintos:** Não misture lista de exclusões com um diagnóstico diferencial importante no mesmo bloco — destaque o diferencial em mini-faixa própria (`⚡ <b>Diferencial:</b>` + tópicos empilhados) ou 2 colunas.
- **ZERO paredão de texto no celular:** Nunca escreva parágrafo corrido com mais de 2–3 linhas (~180 caracteres). No bloco `💡 A LÓGICA`, explique o *porquê* e o *como* de forma fluida e esclarecedora usando **2 a 3 subtópicos curtos com rótulo em negrito** (`▸ <b>Flanco e dorso:</b> explicação natural...<br>▸ <b>Abdome anterior:</b> explicação natural...`).
- **Equilíbrio exato (foco na pergunta + clareza):** Preserve valores de corte, critérios, doses e marcos que respondem **diretamente à pergunta** do card. **CORTE** tabelas gigantes de outras doenças/subtemas e repetições entre blocos. Alvo do verso: **450–850 caracteres** de texto útil em 2–3 blocos complementares.
- **Hierarquia limpa (PROIBIDO "sopa de palavras" marcada):** Destaque termos-chave com `<b>negrito</b>` limpo. Nunca espalhe `<span style="background:...">` em várias frases.
- **Mnemônico:** Opcional — só inclua `💡 MNEMÔNICO` se for clássico ou 100% fiel às palavras exatas do próprio card.

ARSENAL MODULAR (escolha 2 a 3 blocos no verso + rodapé):
- Frente direta: `<div style="text-align:center;font-size:17px;">Pergunta direta com <b>termo-chave</b>?</div>`
- Frente com badge (`CONDUTA`, `DIAGNÓSTICO`, `ESCORE`, `PEGADINHA`, `FISIOPATOLOGIA`): `<div style="text-align:center;"><span style="display:inline-block;font-size:11px;font-weight:bold;letter-spacing:1px;color:#1e88e5;background:rgba(30,136,229,0.15);padding:2px 9px;border-radius:12px;margin-bottom:8px;">DIAGNÓSTICO</span><div style="font-size:17px;">Pergunta objetiva com <b>termo-chave</b>?</div></div>`
- Frente vinheta clínica: `<div style="text-align:left;background:rgba(128,128,128,0.10);border-left:3px solid #78909c;border-radius:6px;padding:8px 10px;margin-bottom:8px;font-size:15px;"><b>Caso:</b> Vinheta curta com <b>achado-chave</b>.</div><div style="text-align:center;font-size:16px;"><b>Qual o diagnóstico e a conduta?</b></div>`
- 1. Resposta Direta (Azul): `<div style="background:rgba(30,136,229,0.13);border-left:4px solid #1e88e5;border-radius:6px;padding:9px 12px;margin-bottom:10px;text-align:center;"><div style="font-size:18px;font-weight:bold;color:#1e88e5;margin-bottom:5px;">Resposta central curta</div><ul style="display:inline-block;text-align:left;margin:0;padding-left:18px;font-size:14px;line-height:1.5;"><li><b>Item 1:</b> detalhe</li><li><b>Item 2:</b> detalhe</li></ul></div>`
- 2. Lógica / Mecanismo (Âmbar): `<div style="font-size:11px;font-weight:bold;letter-spacing:1px;color:#fb8c00;margin-bottom:4px;text-align:left;">💡 A LÓGICA</div><div style="background:rgba(251,140,0,0.11);border-left:4px solid #fb8c00;border-radius:6px;padding:8px 10px;margin-bottom:10px;text-align:left;font-size:13.5px;line-height:1.5;">▸ <b>Ponto 1:</b> explicação natural e didática<br>▸ <b>Ponto 2:</b> explicação natural e didática</div>`
- 3. Conduta em Passos (Verde): `<div style="font-size:11px;font-weight:bold;letter-spacing:1px;color:#43a047;margin-bottom:4px;text-align:left;">✅ CONDUTA</div><div style="background:rgba(67,160,71,0.12);border-left:4px solid #43a047;border-radius:6px;padding:8px 10px;margin-bottom:10px;text-align:left;font-size:13.5px;"><ol style="margin:0;padding-left:18px;line-height:1.5;"><li><b>Imediato:</b> ação 1</li><li><b>Depois:</b> ação 2</li></ol></div>`
- 4. Pegadinha / Comparação Empilhada / Exclusões (Vermelho): `<div style="font-size:11px;font-weight:bold;letter-spacing:1px;color:#e53935;margin-bottom:4px;text-align:left;">🚨 ANTES DE FECHAR</div><div style="background:rgba(229,57,53,0.09);border-left:4px solid #e53935;border-radius:6px;padding:9px 10px;margin-bottom:10px;text-align:left;font-size:13px;"><div style="font-weight:bold;margin-bottom:4px;">⚡ Regra / Excluir:</div><ol style="margin:0 0 8px 0;padding-left:18px;line-height:1.45;"><li><b>Cenário A</b> → conduta A</li><li><b>Cenário B</b> → conduta B</li></ol><div style="background:rgba(229,57,53,0.14);border-radius:5px;padding:6px 8px;font-size:12.5px;"><b>Pegadinha:</b> explicação natural do cuidado ou exceção</div></div>`
- 5. Comparação 2 Colunas ou Tabela Compacta: `<table style="width:100%;border-collapse:separate;border-spacing:6px 0;margin-bottom:10px;font-size:13px;"><tr><td style="width:50%;vertical-align:top;background:rgba(30,136,229,0.12);border-top:3px solid #1e88e5;border-radius:6px;padding:8px;text-align:left;"><div style="color:#1e88e5;font-weight:bold;text-align:center;margin-bottom:4px;">OPÇÃO A</div>▸ Ponto 1<br>▸ Ponto 2</td><td style="width:50%;vertical-align:top;background:rgba(142,36,170,0.12);border-top:3px solid #ab47bc;border-radius:6px;padding:8px;text-align:left;"><div style="color:#ab47bc;font-weight:bold;text-align:center;margin-bottom:4px;">OPÇÃO B</div>▸ Ponto 1<br>▸ Ponto 2</td></tr></table>`
- 6. Chips Numerados (Tríades / Listas Curtas): `<div style="text-align:center;margin-bottom:10px;"><span style="display:inline-block;background:rgba(0,150,136,0.15);border:1px solid rgba(0,150,136,0.4);color:#26a69a;padding:4px 8px;border-radius:6px;margin:2px;font-size:13px;"><b>1.</b> Item A</span><span style="display:inline-block;background:rgba(0,150,136,0.15);border:1px solid rgba(0,150,136,0.4);color:#26a69a;padding:4px 8px;border-radius:6px;margin:2px;font-size:13px;"><b>2.</b> Item B</span></div>`
- 7. Mnemônico (Roxo, apenas se clássico/coerente): `<div style="font-size:11px;font-weight:bold;letter-spacing:1px;color:#ab47bc;margin-bottom:4px;text-align:left;">💡 MNEMÔNICO</div><div style="background:rgba(142,36,170,0.12);border-left:4px solid #ab47bc;border-radius:6px;padding:8px 10px;margin-bottom:10px;text-align:left;font-size:13.5px;"><b>SIGLA:</b> expansão fiel</div>`
- 8. Rodapé Discreto (Obrigatório): `<div style="margin-top:8px;font-size:11px;opacity:0.6;text-align:center;">Especialidade / Subtema</div>`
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
