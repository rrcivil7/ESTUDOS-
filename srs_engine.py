import hashlib
import html
import re
from datetime import date, timedelta
import unicodedata
from html.parser import HTMLParser


def normalizar_sem_acento(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(texto or ""))
    sem = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", sem.lower()).strip()


def normalizar_tags(tags) -> list[str]:
    """Garante que tags sempre sejam retornadas como list[str] limpa, ignorando lixo HTML de importações antigas."""
    if not tags:
        return []
    raw_list = (
        [str(t).strip() for t in tags]
        if isinstance(tags, list)
        else [t.strip() for t in re.split(r"[\s,]+", str(tags))]
    )
    limpas = []
    for t in raw_list:
        if not t or len(t) > 60:
            continue
        if any(ch in t for ch in ("<", ">", "=", '"', "'", ";")):
            continue
        limpas.append(t)
    return limpas


def limpar_html_card(texto: str) -> str:
    """
    Limpa artefatos comuns de importação CSV/TXT (aspas duplas externas e \"\" duplicadas)
    preservando o HTML rico dos cards Anki (divs, tabelas, cores rgba, listas).
    Remove apenas tags perigosas (<script>, <iframe>).
    """
    if not texto:
        return ""
    s = texto.strip()
    # Desfaz escape de CSV tipo: "<div style=""..."">...</div>"
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        if '""' in inner or "<div" in inner or "<table" in inner:
            s = inner.replace('""', '"')
    # Sanitização básica de segurança mantendo todo o HTML visual do Anki
    s = re.sub(r"<\s*script[^>]*>.*?<\s*/\s*script\s*>", "", s, flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"<\s*iframe[^>]*>.*?<\s*/\s*iframe\s*>", "", s, flags=re.IGNORECASE | re.DOTALL)
    return s.strip()


def texto_plano_card(texto: str) -> str:
    """Extrai texto legível sem tags HTML para busca, indexação e resumos."""
    s = limpar_html_card(texto)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s).strip()


def card_id(card: dict) -> str:
    """Gera um ID determinístico para cada flashcard baseado no texto plano da frente."""
    raw = texto_plano_card(card.get("frente", "")).lower()
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


def renderizar_conteudo_card_html(texto: str, revelar: bool = True) -> str:
    """
    Prepara Frente ou Verso para exibição fiel no navegador:
    - Se já for HTML estruturado (ex: cards V4/V5 do Anki), preserva o design rico.
    - Se for texto puro, converte quebras de linha com segurança.
    - Se houver algum Cloze legado no baralho antigo, renderiza também sem quebrar.
    """
    s = limpar_html_card(texto)
    tem_html = bool(re.search(r"<(div|table|span|b|i|br|ul|ol|li|p|hr)\b", s, flags=re.IGNORECASE))
    if not tem_html:
        s = html.escape(s).replace("\n", "<br>")

    # Suporte compatível caso existam cards Cloze legados no baralho antigo
    def _repl_cloze(match):
        conteudo = match.group(2)
        dica = match.group(4) if match.group(4) else "..."
        if revelar:
            return f'<span class="cloze-revealed">{conteudo}</span>'
        return f'<span class="cloze-blank">[{dica}]</span>'

    return re.sub(r"\{\{c(\d+)::([^:}]+)(::([^}]+))?\}\}", _repl_cloze, s)


def calcular_sm2(estado_atual: dict | None, qualidade: int) -> dict:
    """
    Algoritmo SM-2 adaptado para Residência Médica:
    qualidade: 1 = Errei, 2 = Difícil, 3 = Bom, 4 = Fácil
    """
    hoje = date.today()
    if not estado_atual:
        estado_atual = {
            "ease": 2.5,
            "interval": 0,
            "reps": 0,
            "lapses": 0,
        }

    ease = float(estado_atual.get("ease", 2.5))
    interval = int(estado_atual.get("interval", 0))
    reps = int(estado_atual.get("reps", 0))
    lapses = int(estado_atual.get("lapses", 0))

    if qualidade == 1:  # Errei
        reps = 0
        interval = 1
        lapses += 1
        ease = max(1.3, ease - 0.2)
    elif qualidade == 2:  # Difícil
        if reps == 0:
            interval = 1
        else:
            interval = max(1, int(round(interval * 1.2)))
        reps += 1
        ease = max(1.3, ease - 0.15)
    elif qualidade == 3:  # Bom
        if reps == 0:
            interval = 1
        elif reps == 1:
            interval = 6
        else:
            interval = int(round(interval * ease))
        reps += 1
    else:  # Fácil (4)
        if reps == 0:
            interval = 4
        elif reps == 1:
            interval = 10
        else:
            interval = int(round(interval * ease * 1.3))
        reps += 1
        ease = min(3.0, ease + 0.15)

    proxima = (hoje + timedelta(days=interval)).isoformat()
    return {
        "ease": round(ease, 2),
        "interval": interval,
        "reps": reps,
        "lapses": lapses,
        "next_review": proxima,
        "last_review": hoje.isoformat(),
    }


def indexar_acervo(acervo: list[dict]) -> list[dict]:
    """
    Pré-calcula texto plano, busca minúscula, tags normalizadas, contagem exata de caracteres
    (frente, verso e total), flags de formato (V5, Cloze, imagem, note_id) e ID de cada card
    UMA ÚNICA VEZ em memória (elimina dezenas de milhares de regex por clique).
    """
    indice = []
    for idx_orig, c in enumerate(acervo):
        frente_raw = c.get("frente", "")
        verso_raw = c.get("verso", "")
        fp = texto_plano_card(frente_raw)
        if not fp or "atualize para a versão mais recente do anki" in fp.lower():
            continue
        vp = texto_plano_card(verso_raw)
        tags = normalizar_tags(c.get("tags", []))
        fp_low = fp.lower()
        cid = hashlib.md5(fp_low.encode("utf-8")).hexdigest()[:12]
        len_f = len(fp)
        len_v = len(vp)
        tem_v5 = any(
            marc in verso_raw
            for marc in (
                "VISÃO DO TEMA MAIOR",
                "QUADRO COMPARATIVO",
                "rgba(2,132,199,0.12)",
                "rgba(30,136,229,0.13)",
            )
        ) or str(c.get("origem") or "") in ("Reciclado Python V6", "Flashcard V6")
        eh_cloze = bool(re.search(r"\{\{c\d+::", frente_raw))
        tem_img = "<img" in frente_raw.lower() or "<img" in verso_raw.lower()
        indice.append({
            "idx": idx_orig,
            "card": c,
            "fp": fp,
            "vp": vp,
            "fp_low": fp_low,
            "search": f"{fp_low} {vp.lower()} {' '.join(tags).lower()}",
            "fp_norm": normalizar_sem_acento(fp_low),
            "search_norm": normalizar_sem_acento(f"{fp_low} {vp.lower()} {' '.join(tags).lower()}"),
            "tags": tags,
            "cid": cid,
            "len_f": len_f,
            "len_v": len_v,
            "len_total": len_f + len_v,
            "tem_v5": tem_v5,
            "sem_mapa": not tem_v5,
            "eh_cloze": eh_cloze,
            "tem_img": tem_img,
            "tem_note_id": bool(c.get("note_id")),
        })
    return indice


def estatisticas_acervo(indice: list[dict]) -> dict:
    """Retorna métricas resumidas de tamanho e qualidade do acervo para orientar critérios de otimização."""
    n = len(indice)
    if not n:
        return {
            "total": 0,
            "media_f": 0,
            "media_v": 0,
            "media_total": 0,
            "com_v5": 0,
            "cloze": 0,
            "com_note_id": 0,
            "com_img": 0,
        }
    return {
        "total": n,
        "media_f": round(sum(i["len_f"] for i in indice) / n),
        "media_v": round(sum(i["len_v"] for i in indice) / n),
        "media_total": round(sum(i["len_total"] for i in indice) / n),
        "com_v5": sum(1 for i in indice if i["tem_v5"]),
        "cloze": sum(1 for i in indice if i["eh_cloze"]),
        "com_note_id": sum(1 for i in indice if i["tem_note_id"]),
        "com_img": sum(1 for i in indice if i["tem_img"]),
    }


def filtrar_cards_por_criterios(
    indice: list[dict],
    busca: str = "",
    tag: str = "Todas",
    min_frente: int = 0,
    max_frente: int = 0,
    min_verso: int = 0,
    max_verso: int = 0,
    min_total: int = 0,
    max_total: int = 0,
    ignorar_ja_v5: bool = False,
    ignorar_com_img: bool = True,
    apenas_com_note_id: bool = False,
    apenas_cloze: bool = False,
    ordenacao: str = "Mais longos primeiro",
) -> list[dict]:
    """
    Aplica filtros transparentes e explícitos de tamanho (caracteres de texto limpo em Frente, Verso e Total)
    e atributos do card. Valores máximos iguais a 0 significam 'sem limite superior'.
    """
    busca_low = normalizar_sem_acento(busca)
    elegiveis = []
    for item in indice:
        if tag != "Todas" and tag not in item["tags"]:
            continue
        if busca_low and busca_low not in item.get("search_norm", item["search"]):
            continue
        if item["len_f"] < min_frente:
            continue
        if max_frente > 0 and item["len_f"] > max_frente:
            continue
        if item["len_v"] < min_verso:
            continue
        if max_verso > 0 and item["len_v"] > max_verso:
            continue
        if item["len_total"] < min_total:
            continue
        if max_total > 0 and item["len_total"] > max_total:
            continue
        if ignorar_ja_v5 and item["tem_v5"]:
            continue
        if ignorar_com_img and item["tem_img"]:
            continue
        if apenas_com_note_id and not item["tem_note_id"]:
            continue
        if apenas_cloze and not item["eh_cloze"]:
            continue
        elegiveis.append(item)

    if ordenacao == "Mais longos primeiro":
        elegiveis.sort(key=lambda x: x["len_total"], reverse=True)
    elif ordenacao == "Mais curtos primeiro":
        elegiveis.sort(key=lambda x: x["len_total"])
    elif ordenacao == "Verso mais curto primeiro":
        elegiveis.sort(key=lambda x: x["len_v"])
    elif ordenacao == "Verso mais longo primeiro":
        elegiveis.sort(key=lambda x: x["len_v"], reverse=True)
    elif ordenacao == "Frente mais longa primeiro":
        elegiveis.sort(key=lambda x: x["len_f"], reverse=True)
    return elegiveis


def montar_fila_estudo(
    acervo: list[dict],
    srs_state: dict,
    filtro_tag: str = "Todas",
    busca: str = "",
    apenas_pendentes: bool = True,
    limite: int = 50,
    indice: list[dict] | None = None,
) -> list[dict]:
    """Filtra e ordena os cards para a sessão de estudo ativo em poucos milissegundos."""
    hoje_str = date.today().isoformat()
    busca_low = normalizar_sem_acento(busca)
    fila_devidos = []
    fila_novos = []

    itens = indice if indice is not None else indexar_acervo(acervo)
    for item in itens:
        if filtro_tag != "Todas" and filtro_tag not in item["tags"]:
            continue
        if busca_low and busca_low not in item.get("search_norm", item["search"]):
            continue

        st_card = srs_state.get(item["cid"])
        if not st_card:
            fila_novos.append(item["card"])
        else:
            if not apenas_pendentes or st_card.get("next_review", "9999-12-31") <= hoje_str:
                fila_devidos.append(item["card"])

    combinado = fila_devidos + fila_novos
    return combinado[:limite]


def calcular_streak(historico_revisoes: dict | None) -> int:
    """Calcula a ofensiva (dias consecutivos com pelo menos 1 card revisado até hoje ou ontem)."""
    if not isinstance(historico_revisoes, dict) or not historico_revisoes:
        return 0
    hoje = date.today()
    streak = 0
    dia = hoje
    if int(historico_revisoes.get(dia.isoformat(), 0) or 0) <= 0:
        dia = hoje - timedelta(days=1)
    while int(historico_revisoes.get(dia.isoformat(), 0) or 0) > 0:
        streak += 1
        dia -= timedelta(days=1)
    return streak


_LATEX_UNICODE_MAP = [
    (r"\$\s*\\le(?:q)?\s*\$", "≤"), (r"\$\s*\\ge(?:q)?\s*\$", "≥"),
    (r"\$\s*\\rightarrow\s*\$", "→"), (r"\$\s*\\leftarrow\s*\$", "←"),
    (r"\$\s*\\pm\s*\$", "±"), (r"\$\s*\\times\s*\$", "×"),
    (r"\$\s*\\mu\s*\$", "μ"), (r"\$\s*\\alpha\s*\$", "α"),
    (r"\$\s*\\beta\s*\$", "β"), (r"\$\s*\\Delta\s*\$", "Δ"),
    (r"\$\s*\\neq\s*\$", "≠"), (r"\$\s*\\approx\s*\$", "≈"),
    (r"\\le(?:q)?\b", "≤"), (r"\\ge(?:q)?\b", "≥"),
    (r"\\rightarrow\b", "→"), (r"\\pm\b", "±"), (r"\\times\b", "×"), (r"\\neq\b", "≠"),
]


def normalizar_unicode_clinico(texto: str) -> str:
    txt = str(texto or "")
    for pat, rep in _LATEX_UNICODE_MAP:
        txt = re.sub(pat, rep, txt)
    txt = txt.replace(">=", "≥").replace("<=", "≤").replace("->", "→")
    return re.sub(r"\[\d+\]", "", txt)


def md_para_html_seguro(texto: str) -> str:
    txt = normalizar_unicode_clinico(texto).strip().replace(";", ",")
    txt = re.sub(r"(?is)<\s*(/?(?:script|iframe|object|embed|img)[^>]*)>", "", txt)
    txt = re.sub(r"!!(.+?)!!", r'<span style="color:#e53935; font-weight:bold;">\1</span>', txt)
    txt = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", txt)
    txt = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", txt)
    txt = re.sub(r"`([^`]+?)`", r'<span style="background:rgba(255,193,7,0.22); padding:1px 5px; border-radius:4px; font-weight:bold;">\1</span>', txt)
    return txt


def _compactar_html_v6(s: str) -> str:
    txt = normalizar_unicode_clinico(s).strip()
    txt = txt.replace("&ge;", "≥").replace("&le;", "≤").replace("&gt;", ">").replace("&lt;", "<")
    txt = re.sub(r"&(ge|le|gt|lt)(?![a-zA-Z0-9;])", lambda m: {"ge": "≥", "le": "≤", "gt": ">", "lt": "<"}[m.group(1)], txt)
    return re.sub(r"\s*\r?\n\s*", " ", txt).strip()


def compilar_card_v6(spec: dict, tag_padrao: str = "Residencia_OS", origem: str = "Flashcard V6") -> dict:
    if not isinstance(spec, dict):
        return {}
    badge = str(spec.get("badge") or "").strip().upper()[:32]
    caso = str(spec.get("caso") or "").strip()
    cond_a = str(spec.get("cond_a") or "").strip()
    cond_b = str(spec.get("cond_b") or "").strip()
    frente_txt = str(spec.get("frente") or "").strip()
    resp_central = str(spec.get("resposta_central") or "").strip()
    pontos = [str(p).strip() for p in (spec.get("pontos") or []) if str(p).strip()]
    modulos = [m for m in (spec.get("modulos") or []) if isinstance(m, dict)][:2]
    rodape = str(spec.get("rodape") or "").strip()
    imgs = [str(im).strip() for im in (spec.get("_imagens_html") or []) if str(im).strip()]

    if cond_a and cond_b:
        frente_html = (
            f'<div style="text-align:center; font-size:17px;">'
            f'<span style="background:rgba(30,136,229,0.15); color:#1e88e5; padding:2px 8px; border-radius:6px; font-weight:bold;">{md_para_html_seguro(cond_a)}</span> '
            f'<span style="font-size:13px; opacity:0.7;">vs</span> '
            f'<span style="background:rgba(142,36,170,0.15); color:#ab47bc; padding:2px 8px; border-radius:6px; font-weight:bold;">{md_para_html_seguro(cond_b)}</span>'
            f'<div style="margin-top:8px; font-size:15px;">{md_para_html_seguro(frente_txt)}</div></div>'
        )
    else:
        fp_list = []
        if badge:
            fp_list.append(f'<span style="display:inline-block; font-size:11px; font-weight:bold; letter-spacing:1px; color:#1e88e5; background:rgba(30,136,229,0.15); padding:2px 9px; border-radius:12px; margin-bottom:8px;">{md_para_html_seguro(badge)}</span>')
        if caso:
            fp_list.append(f'<div style="text-align:left; background:rgba(128,128,128,0.10); border-left:3px solid #78909c; border-radius:6px; padding:8px 10px; margin-bottom:8px; font-size:15px;"><b>Caso:</b> {md_para_html_seguro(caso)}</div>')
        fp_list.append(f'<div style="font-size:17px;">{md_para_html_seguro(frente_txt)}</div>')
        frente_html = f'<div style="text-align:center;">{"".join(fp_list)}</div>'

    v_parts = []
    tit_a = f'<div style="font-size:18px; font-weight:bold; color:#1e88e5; margin-bottom:{"6px" if pontos else "0"};">{md_para_html_seguro(resp_central)}</div>' if resp_central else ""
    ul_a = (
        '<ul style="display:inline-block; text-align:left; margin:0; padding-left:18px; font-size:14px; line-height:1.5;">'
        + "".join(f'<li>{md_para_html_seguro(re.sub(r"^[-•*▸]+\\s*", "", pt))}</li>' for pt in pontos)
        + "</ul>"
    ) if pontos else ""
    v_parts.append(f'<div style="background:rgba(30,136,229,0.13); border-left:4px solid #1e88e5; border-radius:6px; padding:9px 12px; margin-bottom:10px; text-align:center;">{tit_a}{ul_a}</div>')

    for mod in modulos:
        tipo = str(mod.get("tipo") or "").lower().strip()
        if tipo == "lado_a_lado":
            ca = "<br>".join(f'▸ {md_para_html_seguro(re.sub(r"^[-•*▸]+\\s*", "", str(x)))}' for x in (mod.get("itens_a") or []) if str(x).strip())
            cb = "<br>".join(f'▸ {md_para_html_seguro(re.sub(r"^[-•*▸]+\\s*", "", str(x)))}' for x in (mod.get("itens_b") or []) if str(x).strip())
            v_parts.append(
                f'<table style="width:100%; border-collapse:separate; border-spacing:6px 0; margin-bottom:10px;"><tr>'
                f'<td style="width:50%; vertical-align:top; background:rgba(30,136,229,0.12); border-top:3px solid #1e88e5; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#1e88e5; font-weight:bold; text-align:center; margin-bottom:5px;">{md_para_html_seguro(mod.get("titulo_a") or "OPÇÃO A")}</div>{ca}</td>'
                f'<td style="width:50%; vertical-align:top; background:rgba(142,36,170,0.12); border-top:3px solid #ab47bc; border-radius:6px; padding:8px; text-align:left; font-size:13px;"><div style="color:#ab47bc; font-weight:bold; text-align:center; margin-bottom:5px;">{md_para_html_seguro(mod.get("titulo_b") or "OPÇÃO B")}</div>{cb}</td></tr></table>'
            )
        elif tipo == "tabela":
            cols = [str(c) for c in (mod.get("colunas") or []) if str(c).strip()]
            linhas = [r for r in (mod.get("linhas") or []) if isinstance(r, (list, tuple))]
            dest_idx = mod.get("linha_destaque", -1)
            if cols and linhas:
                ths = "".join(f'<th style="padding:6px; border:1px solid rgba(128,128,128,0.3);"><b>{md_para_html_seguro(c)}</b></th>' for c in cols)
                trs = []
                for ri, row in enumerate(linhas):
                    cels = list(row) + [""] * max(0, len(cols) - len(row))
                    bg = ' style="background:rgba(255,193,7,0.15);"' if ri == dest_idx else ""
                    tds = "".join(
                        f'<td style="padding:6px; border:1px solid rgba(128,128,128,0.3);">{"<b>" if (ci == 0 or ri == dest_idx) else ""}{md_para_html_seguro(str(val))}{"</b>" if (ci == 0 or ri == dest_idx) else ""}</td>'
                        for ci, val in enumerate(cels[:len(cols)])
                    )
                    trs.append(f"<tr{bg}>{tds}</tr>")
                v_parts.append(f'<table style="width:100%; border-collapse:collapse; font-size:13px; margin-bottom:10px; text-align:center;"><tr style="background:rgba(30,136,229,0.18);">{ths}</tr>{"".join(trs)}</table>')
        elif tipo == "fluxograma":
            etapas = [str(e).strip() for e in (mod.get("etapas") or []) if str(e).strip()]
            if etapas:
                cf = " <b>→</b> ".join(f'<span style="background:rgba(251,140,0,0.18); padding:2px 6px; border-radius:4px;"><b>{md_para_html_seguro(e)}</b></span>' for e in etapas)
                v_parts.append(f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#fb8c00; margin-bottom:4px; text-align:left;">🔬 MECANISMO</div><div style="background:rgba(251,140,0,0.12); border-left:4px solid #fb8c00; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:center; font-size:13px;">{cf}</div>')
        elif tipo == "conduta":
            passos = [re.sub(r"^(?:\d+[.)]|[-•*▸])\s*", "", str(p)) for p in (mod.get("passos") or []) if str(p).strip()]
            if passos:
                lisc = "".join(f"<li>{md_para_html_seguro(p)}</li>" for p in passos)
                v_parts.append(f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#43a047; margin-bottom:3px; text-align:left;">✅ CONDUTA</div><div style="background:rgba(67,160,71,0.12); border-left:4px solid #43a047; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;"><ol style="margin:0; padding-left:18px; line-height:1.5;">{lisc}</ol></div>')
        elif tipo == "chips":
            ich = [str(x).strip() for x in (mod.get("itens") or []) if str(x).strip()]
            if ich:
                sp = "".join(f'<span style="display:inline-block; background:rgba(0,150,136,0.15); border:1px solid rgba(0,150,136,0.4); color:#26a69a; padding:4px 8px; border-radius:6px; margin:2px; font-size:13px;"><b>{i}.</b> {md_para_html_seguro(ch)}</span>' for i, ch in enumerate(ich, 1))
                v_parts.append(f'<div style="text-align:center; margin-bottom:10px;">{sp}</div>')
        elif tipo == "pegadinha_contraste":
            eb = "<br>".join(f'▸ {md_para_html_seguro(re.sub(r"^[-•*▸]+\\s*", "", str(x)))}' for x in (mod.get("entra") or []) if str(x).strip())
            fb = "<br>".join(f'▸ {md_para_html_seguro(re.sub(r"^[-•*▸]+\\s*", "", str(x)))}' for x in (mod.get("fora") or []) if str(x).strip())
            v_parts.append(
                f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA DE PROVA</div>'
                f'<div style="background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; padding:10px 8px; margin-bottom:10px; font-size:12.5px;">'
                f'<div style="text-align:center; margin-bottom:9px; padding-bottom:8px; border-bottom:1px solid rgba(229,57,53,0.22);"><span style="display:inline-block; background:rgba(229,57,53,0.20); color:#e53935; padding:2px 10px; border-radius:10px; font-weight:bold; font-size:11px; margin-bottom:5px;">⚡ REGRA-CHAVE</span><div>{md_para_html_seguro(mod.get("regra") or "")}</div></div>'
                f'<table style="width:100%; border-collapse:separate; border-spacing:6px 0; font-size:12px;"><tr>'
                f'<td style="width:50%; vertical-align:top; background:rgba(67,160,71,0.11); border-top:3px solid #43a047; border-radius:6px; padding:7px; text-align:left;"><div style="color:#43a047; font-weight:bold; text-align:center; margin-bottom:5px;">{md_para_html_seguro(mod.get("entra_titulo") or "✅ ENTRA")}</div>{eb}</td>'
                f'<td style="width:50%; vertical-align:top; background:rgba(128,128,128,0.11); border-top:3px solid #78909c; border-radius:6px; padding:7px; text-align:left;"><div style="color:#90a4ae; font-weight:bold; text-align:center; margin-bottom:5px;">{md_para_html_seguro(mod.get("fora_titulo") or "⛔ FORA")}</div>{fb}</td></tr></table></div>'
            )
        elif tipo == "pegadinha":
            pegs = [re.sub(r"^[-•*▸]+\s*", "", str(p)) for p in (mod.get("itens") or []) if str(p).strip()]
            if pegs:
                cp = "<br>".join(f"▸ {md_para_html_seguro(p)}" for p in pegs)
                v_parts.append(f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#e53935; margin-bottom:4px; text-align:left;">🚨 PEGADINHA DE PROVA</div><div style="background:rgba(229,57,53,0.09); border-left:4px solid #e53935; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:13px; line-height:1.5;">{cp}</div>')
        elif tipo == "mnemonico" and str(mod.get("texto") or "").strip():
            v_parts.append(f'<div style="font-size:11px; font-weight:bold; letter-spacing:1px; color:#ab47bc; margin-bottom:3px; text-align:left;">💡 MNEMÔNICO</div><div style="background:rgba(142,36,170,0.12); border-left:4px solid #ab47bc; border-radius:6px; padding:8px 10px; margin-bottom:10px; text-align:left; font-size:14px;">{md_para_html_seguro(mod["texto"])}</div>')

    if imgs:
        v_parts.append(f'<div style="text-align:center; margin-bottom:8px;">{" ".join(imgs)}</div>')
    if rodape:
        v_parts.append(f'<div style="margin-top:8px; font-size:11px; opacity:0.6; text-align:center;">{md_para_html_seguro(rodape)}</div>')

    tags_f = normalizar_tags(spec.get("tags")) or [tag_padrao]
    return {"frente": _compactar_html_v6(frente_html), "verso": _compactar_html_v6("".join(v_parts)), "tags": tags_f, "origem": origem, "_schema": spec}


def saneamento_card_legado(card: dict) -> dict | None:
    if not isinstance(card, dict):
        return None
    frente = limpar_html_card(card.get("frente", ""))
    verso = limpar_html_card(card.get("verso", ""))
    tags_raw = card.get("tags", [])
    if "\t" in frente:
        partes_t = [p.strip() for p in frente.split("\t") if p.strip()]
        if len(partes_t) >= 2:
            frente = limpar_html_card(partes_t[0])
            verso = f"{', '.join(limpar_html_card(p) for p in partes_t[1:])}, {verso}".strip(", ")
            if isinstance(tags_raw, str) and "<" in tags_raw:
                verso = f"{verso}, {limpar_html_card(tags_raw)}".strip(", ")
                tags_raw = []
    frente = _compactar_html_v6(frente)
    verso = _compactar_html_v6(verso)
    if not frente or "atualize para a versão mais recente do anki" in frente.lower():
        return None
    verso = re.sub(r'\bbgcolor\s*=\s*"#[0-9a-fA-F]{3,6}"', 'style="background:rgba(30,136,229,0.14);"', verso, flags=re.I)
    verso = re.sub(r'style="color:#FFFFFF"', "", verso, flags=re.I)
    novo = dict(card)
    novo["frente"] = frente
    novo["verso"] = verso
    novo["tags"] = normalizar_tags(tags_raw)
    return novo


class _LegacyCardExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_h3 = self.in_li = self.in_table = self.in_tr = self.in_cell = False
        self.h3_buf, self.li_buf, self.bullets, self.tables, self.cur_table, self.cur_row, self.cell_buf, self.imgs, self.plain_parts = [], [], [], [], [], [], [], [], []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "h3": self.in_h3 = True
        elif t == "li": self.in_li, self.li_buf = True, []
        elif t == "table": self.in_table, self.cur_table = True, []
        elif t == "tr" and self.in_table: self.in_tr, self.cur_row = True, []
        elif t in ("th", "td") and self.in_tr: self.in_cell, self.cell_buf = True, []
        elif t == "img":
            src = dict((k.lower(), v or "") for k, v in attrs).get("src", "")
            if src: self.imgs.append(f'<img src="{html.escape(src)}" style="max-width:100%; border-radius:6px; margin:3px;">')

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "h3": self.in_h3 = False
        elif t == "li" and self.in_li:
            self.in_li = False
            txt = re.sub(r"\s+", " ", "".join(self.li_buf)).strip()
            if txt: self.bullets.append(txt)
        elif t in ("th", "td") and self.in_cell:
            self.in_cell = False
            self.cur_row.append(re.sub(r"\s+", " ", "".join(self.cell_buf)).strip())
        elif t == "tr" and self.in_tr:
            self.in_tr = False
            if any(self.cur_row): self.cur_table.append(self.cur_row)
        elif t == "table" and self.in_table:
            self.in_table = False
            if self.cur_table: self.tables.append(self.cur_table)

    def handle_data(self, data):
        if self.in_h3: self.h3_buf.append(data)
        elif self.in_li: self.li_buf.append(data)
        elif self.in_cell: self.cell_buf.append(data)
        elif not self.in_table: self.plain_parts.append(data)


def reciclar_card_deterministico(card: dict) -> dict:
    san = saneamento_card_legado(card)
    if not san:
        return dict(card)
    f_orig, v_orig = san["frente"], san["verso"]
    f_plana = texto_plano_card(f_orig)
    if any(m in v_orig for m in ("rgba(30,136,229,0.13)", "rgba(30,136,229,0.12)", "VISÃO DO TEMA MAIOR")):
        out = dict(san)
        out["_orig_frente"], out["_orig_verso"], out["_orig_frente_plana"] = card.get("frente", ""), card.get("verso", ""), f_plana
        return out
    p = _LegacyCardExtractor()
    p.feed(v_orig)
    rodape, v_sem_ref = "", v_orig
    m_ref = re.search(r"\(([^()]{6,95})\)\s*(?:<br\s*/?>|\s)*$", v_orig, flags=re.I)
    if m_ref:
        rodape = re.sub(r"<[^>]+>", "", m_ref.group(1)).strip()
        v_sem_ref = v_orig[:m_ref.start()].strip()
    resp_c = re.sub(r"\s+", " ", "".join(p.h3_buf)).strip()
    if not resp_c:
        mb = re.match(r"^\s*<b>(.*?)</b>", v_sem_ref, flags=re.I | re.S)
        resp_c = re.sub(r"<[^>]+>", "", mb.group(1)).strip() if mb else re.sub(r"\s+", " ", "".join(p.plain_parts)).strip()[:160]
    pontos = list(p.bullets)
    if not pontos:
        sem = re.sub(r"(?is)<table.*?>.*?</table>|<h3>.*?</h3>", "", v_sem_ref)
        pontos = [t for t in (re.sub(r"<[^>]+>", "", x).strip() for x in re.split(r"<br\s*/?>", sem, flags=re.I)) if t and t != resp_c][:6]
    mods = [{"tipo": "tabela", "colunas": p.tables[0][0], "linhas": p.tables[0][1:]}] if (p.tables and len(p.tables[0]) >= 2) else []
    spec = {"frente": f_plana, "resposta_central": resp_c, "pontos": pontos, "modulos": mods, "rodape": rodape or str(card.get("deck") or ""), "tags": san.get("tags", []), "_imagens_html": p.imgs}
    comp = compilar_card_v6(spec, tag_padrao="Residencia_OS", origem="Reciclado Python V6")
    comp["_orig_frente"], comp["_orig_verso"], comp["_orig_frente_plana"] = card.get("frente", ""), card.get("verso", ""), f_plana
    if card.get("note_id"):
        comp["note_id"] = card["note_id"]
    return comp


def saneamento_lote_acervo(acervo: list[dict]) -> tuple[list[dict], dict]:
    limpos, vistos, removidos, reparados = [], set(), 0, 0
    for c in acervo or []:
        fa, va = str(c.get("frente", "")), str(c.get("verso", ""))
        san = saneamento_card_legado(c)
        if not san:
            removidos += 1
            continue
        ch = normalizar_sem_acento(texto_plano_card(san["frente"]))
        if not ch or ch in vistos:
            removidos += 1
            continue
        vistos.add(ch)
        if san["frente"] != fa or san["verso"] != va:
            reparados += 1
        limpos.append(san)
    return limpos, {"total_final": len(limpos), "reparados": reparados, "removidos": removidos}


def aplicar_patch_card(card: dict, patch: dict) -> dict:
    if not isinstance(patch, dict):
        return dict(card)
    out = dict(card)
    if isinstance(out.get("_schema"), dict) and (isinstance(patch.get("schema_updates"), dict) or isinstance(patch.get("add_modulo"), dict)):
        ns = dict(out["_schema"])
        for k, v in (patch.get("schema_updates") or {}).items():
            if v is not None:
                ns[k] = v
        if isinstance(patch.get("add_modulo"), dict) and patch["add_modulo"].get("tipo"):
            ns["modulos"] = (list(ns.get("modulos") or []) + [patch["add_modulo"]])[-2:]
        rc = compilar_card_v6(ns, tag_padrao=(out.get("tags") or ["Residencia_OS"])[0], origem=out.get("origem", "Flashcard V6"))
        out["frente"], out["verso"], out["_schema"] = rc["frente"], rc["verso"], ns
        return out
    for sub in patch.get("substituicoes") or []:
        if isinstance(sub, dict):
            lado = "frente" if str(sub.get("lado", "")).lower() == "frente" else "verso"
            de, para = str(sub.get("de") or ""), str(sub.get("para") or "")
            if de and de in out.get(lado, ""):
                out[lado] = _compactar_html_v6(out[lado].replace(de, md_para_html_seguro(para), 1))
    return out
