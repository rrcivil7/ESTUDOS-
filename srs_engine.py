import hashlib
import html
import re
from datetime import date, timedelta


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
        )
        eh_cloze = bool(re.search(r"\{\{c\d+::", frente_raw))
        tem_img = "<img" in frente_raw.lower() or "<img" in verso_raw.lower()
        indice.append({
            "idx": idx_orig,
            "card": c,
            "fp": fp,
            "vp": vp,
            "fp_low": fp_low,
            "search": f"{fp_low} {vp.lower()} {' '.join(tags).lower()}",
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
    busca_low = (busca or "").strip().lower()
    elegiveis = []
    for item in indice:
        if tag != "Todas" and tag not in item["tags"]:
            continue
        if busca_low and busca_low not in item["search"]:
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
    busca_low = busca.strip().lower()
    fila_devidos = []
    fila_novos = []

    itens = indice if indice is not None else indexar_acervo(acervo)
    for item in itens:
        if filtro_tag != "Todas" and filtro_tag not in item["tags"]:
            continue
        if busca_low and busca_low not in item["search"]:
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
