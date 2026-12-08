import hashlib
import html
import re
from datetime import date, timedelta


def normalizar_tags(tags) -> list[str]:
    """Garante que tags sempre sejam retornadas como list[str] limpa."""
    if not tags:
        return []
    if isinstance(tags, list):
        return [str(t).strip() for t in tags if str(t).strip()]
    return [t.strip() for t in re.split(r"[\s,]+", str(tags)) if t.strip()]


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
    Pré-calcula texto plano, busca minúscula, tags normalizadas, tamanho e ID de cada card
    UMA ÚNICA VEZ em memória (elimina dezenas de milhares de regex por clique).
    """
    indice = []
    for c in acervo:
        fp = texto_plano_card(c.get("frente", ""))
        if not fp or "atualize para a versão mais recente do anki" in fp.lower():
            continue
        vp = texto_plano_card(c.get("verso", ""))
        tags = normalizar_tags(c.get("tags", []))
        fp_low = fp.lower()
        cid = hashlib.md5(fp_low.encode("utf-8")).hexdigest()[:12]
        indice.append({
            "card": c,
            "fp": fp,
            "vp": vp,
            "fp_low": fp_low,
            "search": f"{fp_low} {vp.lower()} {' '.join(tags).lower()}",
            "tags": tags,
            "cid": cid,
            "len_total": len(fp) + len(vp),
            "len_v": len(vp),
            "sem_mapa": "VISÃO DO TEMA MAIOR" not in c.get("verso", ""),
        })
    return indice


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
