import hashlib
import html
import re
from datetime import date, datetime, timedelta


def card_id(card: dict) -> str:
    """Gera um ID determinístico para cada flashcard baseado na frente."""
    raw = card.get("frente", "").strip().lower()
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


def formatar_cloze_html(texto: str, revelar: bool = False) -> str:
    """Renderiza marcações {{c1::resposta::dica}} ou {{c1::resposta}} em HTML limpo."""
    escaped = html.escape(texto)

    def _repl(match):
        conteudo = match.group(2)
        dica = match.group(4) if match.group(4) else "..."
        if revelar:
            return f'<span class="cloze-revealed">{conteudo}</span>'
        return f'<span class="cloze-blank">[{dica}]</span>'

    return re.sub(r"\{\{c(\d+)::([^:}]+)(::([^}]+))?\}\}", _repl, escaped)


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


def montar_fila_estudo(
    acervo: list[dict],
    srs_state: dict,
    filtro_tag: str = "Todas",
    busca: str = "",
    apenas_pendentes: bool = True,
    limite: int = 50,
) -> list[dict]:
    """Filtra e ordena os cards para a sessão de estudo ativo."""
    hoje_str = date.today().isoformat()
    busca_low = busca.strip().lower()
    fila_devidos = []
    fila_novos = []

    for c in acervo:
        tags = c.get("tags", [])
        if filtro_tag != "Todas" and filtro_tag not in tags:
            continue
        if busca_low:
            texto = f"{c.get('frente', '')} {c.get('verso', '')} {' '.join(tags)}".lower()
            if busca_low not in texto:
                continue

        cid = card_id(c)
        st_card = srs_state.get(cid)
        if not st_card:
            fila_novos.append(c)
        else:
            if not apenas_pendentes or st_card.get("next_review", "9999-12-31") <= hoje_str:
                fila_devidos.append(c)

    # Prioriza cards devidos hoje, depois novos
    combinado = fila_devidos + fila_novos
    return combinado[:limite]
