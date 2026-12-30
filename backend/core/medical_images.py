from __future__ import annotations

import html
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

_USER_AGENT = "ESTUDOS-MedApp/1.0 (medical-study-flashcards; contact: admin@medrigo.onrender.com)"
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_IMG_PLACEHOLDER = "[[MEDICAL_IMAGE_HERE]]"


def _strip_html(raw: str, max_len: int = 1200) -> str:
    txt = _TAG_RE.sub(" ", str(raw or ""))
    txt = html.unescape(txt)
    txt = _WS_RE.sub(" ", txt).strip()
    return txt[:max_len]


def _http_get_json(url: str, timeout: int = 8) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def search_wikimedia_commons(query: str, limit: int = 6) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return []
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": f"{q} filetype:bitmap|drawing",
            "gsrlimit": str(max(limit * 2, 10)),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "960",
        }
    )
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    try:
        data = _http_get_json(url, timeout=8)
    except Exception:
        return []

    pages = (data.get("query") or {}).get("pages") or {}
    out: list[dict[str, Any]] = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 999)):
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = str(info.get("mime") or "").lower()
        if not any(m in mime for m in ("image/jpeg", "image/png", "image/webp", "image/svg")):
            continue
        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
        if width and height and (width < 220 or height < 180):
            continue

        thumb = str(info.get("thumburl") or info.get("url") or "").strip()
        full_url = str(info.get("url") or thumb).strip()
        if not thumb:
            continue
        # Para SVG, sempre usar o thumburl rasterizado em PNG pelo Wikimedia
        image_url = thumb if "svg" in mime else (thumb or full_url)

        meta = info.get("extmetadata") or {}
        desc_raw = (meta.get("ImageDescription") or {}).get("value") or ""
        title_clean = str(page.get("title") or "").replace("File:", "").rsplit(".", 1)[0].replace("_", " ").strip()
        caption = _strip_html(desc_raw, 180) or title_clean

        out.append(
            {
                "id": f"wm_{page.get('pageid', uuid.uuid4().hex[:8])}",
                "source": "Wikimedia Commons",
                "title": title_clean[:100] or "Imagem médica",
                "caption": caption,
                "thumb_url": thumb,
                "image_url": image_url,
                "page_url": str(info.get("descriptionurl") or ""),
                "width": width,
                "height": height,
            }
        )
        if len(out) >= limit:
            break
    return out


def search_openi_nih(query: str, limit: int = 6) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return []
    params = urllib.parse.urlencode({"m": "1", "n": str(max(limit + 2, 8)), "query": q})
    url = f"https://openi.nlm.nih.gov/api/search?{params}"
    try:
        data = _http_get_json(url, timeout=8)
    except Exception:
        return []

    items = data.get("list") or []
    out: list[dict[str, Any]] = []
    for item in items:
        img_large = str(item.get("imgLarge") or item.get("imgThumbLarge") or "").strip()
        img_thumb = str(item.get("imgThumbLarge") or item.get("imgThumb") or img_large).strip()
        if not img_large:
            continue
        if img_large.startswith("/"):
            img_large = f"https://openi.nlm.nih.gov{img_large}"
        if img_thumb.startswith("/"):
            img_thumb = f"https://openi.nlm.nih.gov{img_thumb}"

        title = _strip_html(str(item.get("title") or ""), 110) or "Imagem clínica (NIH)"
        caption = _strip_html(str((item.get("imgGrid150") and item.get("caption")) or item.get("caption") or title), 180)

        out.append(
            {
                "id": f"nih_{item.get('uid', uuid.uuid4().hex[:8])}",
                "source": "Open-i / NIH (PubMed)",
                "title": title,
                "caption": caption,
                "thumb_url": img_thumb,
                "image_url": img_large,
                "page_url": str(item.get("pmc_url") or ""),
                "width": 0,
                "height": 0,
            }
        )
        if len(out) >= limit:
            break
    return out


_PT_STOPWORDS = {
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "para", "pra", "por", "com", "sem", "sobre", "entre",
    "que", "como", "mais", "menos", "muito", "imagem", "imagens", "foto", "fotos",
    "figura", "figuras", "esquema", "esquemas", "diagrama", "diagramas", "didatica",
    "didaticas", "didatico", "didaticos", "ilustracao", "ilustracoes", "mostrando",
    "exemplo", "exemplos", "quero", "ver", "buscar", "preciso", "tratamento", "correcao",
    "manejo", "abordagem", "conduta", "tecnica", "tecnicas", "tipo", "tipos",
}

_PT_EN_MEDICAL: list[tuple[str, str]] = [
    ("ulcera gastrica", "gastric ulcer"),
    ("ulceras gastricas", "gastric ulcer"),
    ("ulcera peptica", "peptic ulcer"),
    ("ulceras pepticas", "peptic ulcer"),
    ("ulcera duodenal", "duodenal ulcer"),
    ("doenca ulcerosa peptica", "peptic ulcer disease"),
    ("billroth", "Billroth gastrectomy"),
    ("gastrectomia", "gastrectomy"),
    ("vagotomia", "vagotomy"),
    ("y de roux", "Roux-en-Y"),
    ("cirurgia", "surgery"),
    ("cirurgias", "surgery"),
    ("anatomia", "anatomy"),
    ("fisiologia", "physiology"),
    ("estomago", "stomach"),
    ("figado", "liver"),
    ("pancreas", "pancreas"),
    ("vesicula", "gallbladder"),
    ("apendicite", "appendicitis"),
    ("hernia", "hernia"),
    ("fratura", "fracture"),
    ("radiografia", "X-ray"),
    ("tomografia", "CT scan"),
    ("ressonancia", "MRI"),
    ("eletrocardiograma", "ECG"),
    ("endoscopia", "endoscopy"),
    ("infarto", "myocardial infarction"),
    ("pneumonia", "pneumonia"),
    ("derrame pleural", "pleural effusion"),
    ("pneumotorax", "pneumothorax"),
    ("avc", "stroke"),
    ("edema", "edema"),
    ("lesao", "lesion"),
    ("cancer", "carcinoma"),
    ("tumor", "tumor"),
]


def _normalize_ascii(text: str) -> str:
    import unicodedata
    nfd = unicodedata.normalize("NFD", str(text or ""))
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn").lower()


def _looks_like_portuguese_or_sentence(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    low = t.lower()
    if any(ch in low for ch in "áàâãéêíóôõúç?!"):
        return True
    norm = _normalize_ascii(t)
    tokens = re.findall(r"[a-z]+", norm)
    if len(tokens) >= 4:
        return True
    return any(w in _PT_STOPWORDS for w in tokens)


def _deterministic_pt_to_en_queries(text: str) -> list[str]:
    norm = _normalize_ascii(text)
    norm_clean = re.sub(r"[^a-z0-9\s-]", " ", norm)
    matched_en: list[str] = []
    for pt, en in _PT_EN_MEDICAL:
        if pt in norm_clean and en not in matched_en:
            matched_en.append(en)
    out: list[str] = []
    if len(matched_en) >= 2:
        out.append(f"{matched_en[0]} {matched_en[1]}")
    for term in matched_en:
        if term not in out:
            out.append(term)
    if not out:
        tokens = [w for w in norm_clean.split() if len(w) >= 4 and w not in _PT_STOPWORDS]
        if tokens:
            out.append(" ".join(tokens[:3]))
            if len(tokens) > 1:
                out.append(tokens[0])
    # Deduplica mantendo ordem
    dedup: list[str] = []
    for q in out:
        qq = q.strip()
        if qq and qq.lower() not in {x.lower() for x in dedup}:
            dedup.append(qq)
    return dedup[:4]


_VISUAL_CUE_RE = re.compile(
    r"\b("
    r"ducto|arteria|artéria|veia|nervo|musculo|músculo|ligamento|valva|valvula|válvula|"
    r"lobo|segmento|triangulo|triângulo|canal|orificio|orifício|anastomose|fistula|fístula|"
    r"hernia|hérnia|massa|tumor|lesao|lesão|ulcera|úlcera|dilatad[oa]|estenose|obstrucao|obstrução|"
    r"derrame|pneumotorax|pneumotórax|fratura|luxacao|luxação|hematoma|abscesso|edema|"
    r"ecg|rx|radiografia|tomografia|tc|rm|ressonancia|ressonância|usg|ultrassom|endoscopia|"
    r"cirurgia|tecnica|técnica|reconstrucao|reconstrução|manobra|sinal|achado|padrao|padrão|"
    r"wirsung|pancreas|pâncreas|biliar|coledoco|colédoco|esofago|esôfago|duodeno|jejuno|colon|cólon"
    r")\b",
    flags=re.IGNORECASE,
)


def _sanitize_visual_idea(raw: Any, max_query_len: int = 64) -> dict[str, str] | None:
    if isinstance(raw, str):
        q = re.sub(r"\s+", " ", raw).strip()
        if len(q) < 3:
            return None
        return {"label": _truncate_at_word(q, 34), "reason": "", "query": _truncate_at_word(q, max_query_len)}
    if not isinstance(raw, dict):
        return None
    query = re.sub(r"\s+", " ", str(raw.get("query") or "")).strip()
    label = re.sub(r"\s+", " ", str(raw.get("label") or "")).strip()
    reason = re.sub(r"\s+", " ", str(raw.get("reason") or "")).strip()
    if len(query) < 3:
        return None
    if not label:
        label = _truncate_at_word(query, 34)
    return {
        "label": _truncate_at_word(label, 36),
        "reason": _truncate_at_word(reason, 110),
        "query": _truncate_at_word(query, max_query_len),
    }


def _build_fallback_visual_ideas(frente: str, verso: str, lang: str = "pt-br") -> list[dict[str, str]]:
    """Fallback determinístico focado em trechos com apelo visual (anatomia, exame, cirurgia, diferencial)."""
    norm_lang = _normalize_search_lang(lang)
    base_topic, _ = _extract_card_topic_chips(frente, verso)
    raw_html = f"{frente or ''}\n{verso or ''}"
    bold_spans = re.findall(r"<(?:b|strong|h[1-4])[^>]*>(.*?)</(?:b|strong|h[1-4])>", raw_html, flags=re.IGNORECASE | re.DOTALL)

    ideas: list[dict[str, str]] = []
    seen_q: set[str] = set()

    def _push(label: str, reason: str, query: str) -> None:
        item = _sanitize_visual_idea({"label": label, "reason": reason, "query": query})
        if not item:
            return
        key = _normalize_ascii(item["query"])
        if key and key not in seen_q:
            seen_q.add(key)
            ideas.append(item)

    if norm_lang == "en":
        en_terms = _deterministic_pt_to_en_queries(f"{_strip_html(frente, 300)} {_strip_html(verso, 300)}")
        for idx, t in enumerate(en_terms[:3]):
            _push(
                t,
                "Suggested visual diagram for this card" if idx == 0 else "Related anatomy or exam",
                f"{t} diagram" if "diagram" not in t.lower() else t,
            )
        return ideas[:4]

    # 1) Procura destaques em negrito/titulo que contenham pistas visuais (ex.: "ducto de Wirsung dilatado")
    visual_highlights: list[str] = []
    other_highlights: list[str] = []
    seen_hl: set[str] = set()
    for span in bold_spans:
        txt = _clean_phrase(_strip_html(span, 90), 42)
        txt = re.sub(r"\s*[<>]=?\s*\d+(?:[.,]\d+)?\s*(?:mm|cm|m|%|h|dias?)?\s*$", "", txt, flags=re.IGNORECASE).strip(" :;-–—")
        low = _normalize_ascii(txt)
        if not _is_clean_topic_chip(txt) or low in seen_hl:
            continue
        seen_hl.add(low)
        if _VISUAL_CUE_RE.search(txt):
            visual_highlights.append(txt)
        else:
            other_highlights.append(txt)

    if base_topic and _normalize_ascii(base_topic) != "medicina":
        _push(
            base_topic,
            "Esquema principal para fixar a anatomia/conceito central do card",
            f"{base_topic} esquema",
        )

    for hl in visual_highlights:
        if _normalize_ascii(hl) == _normalize_ascii(base_topic):
            continue
        _push(
            hl,
            "Ponto visual citado no card que costuma gerar dúvida sem imagem",
            f"{hl} esquema",
        )
        if len(ideas) >= 3:
            break

    # Se houver diferencial/comparação (ex.: "técnica de Frey", "Billroth II")
    for hl in other_highlights:
        if len(ideas) >= 4:
            break
        if _normalize_ascii(hl) == _normalize_ascii(base_topic):
            continue
        if _normalize_ascii(base_topic) in _normalize_ascii(hl):
            continue
        _push(
            f"{base_topic} vs {hl}" if re.search(r"diferencial|prefere-se|vs\.?", _strip_html(verso, 500), flags=re.I) else hl,
            "Ajuda a comparar visualmente o diferencial citado no card",
            f"{base_topic} {hl} esquema" if re.search(r"diferencial|prefere-se|vs\.?", _strip_html(verso, 500), flags=re.I) else f"{hl} esquema",
        )

    return ideas[:4]


def suggest_visual_search_ideas(
    frente: str,
    verso: str,
    user_query: str = "",
    lang: str = "pt-br",
    ai_call: Callable[[str], str] | None = None,
) -> list[dict[str, str]]:
    """Usa a IA para identificar o que no card mais gera dúvida sem imagem e sugere buscas focadas."""
    f_txt = _strip_html(frente, 500)
    v_txt = _strip_html(verso, 650)
    uq = (user_query or "").strip()
    norm_lang = _normalize_search_lang(lang)
    lang_label = "INGLES" if norm_lang == "en" else "PORTUGUES DO BRASIL"

    ai_ideas: list[dict[str, str]] = []
    if ai_call is not None:
        if uq:
            prompt = (
                f"Você ajuda estudantes de medicina a encontrar imagens didáticas para flashcards.\n"
                f"Transforme o pedido abaixo em até 3 buscas curtas e objetivas em {lang_label} "
                f"(para Google Imagens) que realmente mostrem o conceito graficamente.\n"
                f"Regras:\n"
                f"- Cada item tem: label (2 a 4 palavras), reason (1 frase curta explicando o que a imagem esclarece), query (3 a 6 palavras em {lang_label}).\n"
                f"- Retorne APENAS JSON válido: "
                f'{{"ideas": [{{"label": "...", "reason": "...", "query": "..."}}]}}.\n\n'
                f"PEDIDO: {uq}\n"
                f"CONTEXTO DO CARD: {f_txt[:220]} | {v_txt[:220]}\n"
            )
        else:
            prompt = (
                f"Você é um tutor médico revisando um flashcard SEM imagem.\n"
                f"Analise o card e pense: quais conceitos, estruturas anatômicas, achados de exame, "
                f"técnicas cirúrgicas ou diferenciais citados nesse card mais provavelmente geram DÚVIDA "
                f"ou são difíceis de visualizar apenas lendo texto?\n\n"
                f"Retorne de 3 a 4 sugestões de busca em ordem de maior utilidade visual, usando termos em {lang_label} "
                f"ideais para Google Imagens (ex.: para um card de Puestow, sugerir mostrar 'ducto de Wirsung dilatado' "
                f"em imagem/esquema, o esquema da 'cirurgia de Puestow', e a comparação 'Puestow vs Frey').\n\n"
                f"Regras obrigatórias:\n"
                f"- label: título curto (2 a 5 palavras) em PORTUGUÊS para o chip na tela.\n"
                f"- reason: 1 frase curta em PORTUGUÊS explicando qual dúvida do card essa imagem resolve.\n"
                f"- query: termo de busca limpo e específico em {lang_label} (3 a 6 palavras, sem frases de pergunta).\n"
                f"- Evite repetir a mesma busca duas vezes.\n"
                f"- Retorne APENAS JSON válido:\n"
                f'{{"ideas": [{{"label": "...", "reason": "...", "query": "..."}}]}}\n\n'
                f"FRENTE: {f_txt}\n"
                f"VERSO: {v_txt}\n"
            )
        try:
            raw = ai_call(prompt) or ""
            m = re.search(r"\{[\s\S]*\}", raw)
            if m:
                parsed = json.loads(m.group(0))
                raw_list = parsed.get("ideas") or parsed.get("suggestions") or parsed.get("queries") or []
                for entry in raw_list:
                    clean = _sanitize_visual_idea(entry)
                    if clean:
                        ai_ideas.append(clean)
        except Exception:
            ai_ideas = []

    fallback_ideas = _build_fallback_visual_ideas(frente, verso, lang=norm_lang)
    merged: list[dict[str, str]] = []
    seen_q: set[str] = set()
    for item in (ai_ideas + fallback_ideas):
        key = _normalize_ascii(item["query"])
        if key and key not in seen_q:
            seen_q.add(key)
            merged.append(item)
        if len(merged) >= 4:
            break
    if not merged:
        default_q = "human anatomy diagram" if norm_lang == "en" else "anatomia humana esquema"
        return [{"label": "Esquema anatômico", "reason": "Visualização geral do tema do card", "query": default_q}]
    return merged


def suggest_medical_queries(
    frente: str,
    verso: str,
    user_query: str = "",
    ai_call: Callable[[str], str] | None = None,
) -> list[str]:
    ideas = suggest_visual_search_ideas(frente, verso, user_query=user_query, lang="en", ai_call=ai_call)
    return [x["query"] for x in ideas if x.get("query")][:4] or ["human anatomy diagram"]


def _search_wikimedia_relaxed(query: str, limit: int = 6) -> list[dict[str, Any]]:
    res = search_wikimedia_commons(query, limit=limit)
    if res:
        return res
    # Fallback sem filtro de filetype restrito
    q = (query or "").strip()
    if not q:
        return []
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": q,
            "gsrlimit": str(max(limit * 2, 10)),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "960",
        }
    )
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    try:
        data = _http_get_json(url, timeout=8)
    except Exception:
        return []
    pages = (data.get("query") or {}).get("pages") or {}
    out: list[dict[str, Any]] = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 999)):
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = str(info.get("mime") or "").lower()
        if not mime.startswith("image/"):
            continue
        thumb = str(info.get("thumburl") or info.get("url") or "").strip()
        if not thumb:
            continue
        title_clean = str(page.get("title") or "").replace("File:", "").rsplit(".", 1)[0].replace("_", " ").strip()
        out.append(
            {
                "id": f"wm_{page.get('pageid', uuid.uuid4().hex[:8])}",
                "source": "Wikimedia Commons",
                "title": title_clean[:100] or "Imagem médica",
                "caption": title_clean[:180],
                "thumb_url": thumb,
                "image_url": thumb,
                "page_url": str(info.get("descriptionurl") or ""),
                "width": int(info.get("width") or 0),
                "height": int(info.get("height") or 0),
            }
        )
        if len(out) >= limit:
            break
    return out


_CARD_NOISE_PREFIXES = (
    "conduta", "diagnostico", "diagnóstico", "tratamento", "etiologia",
    "quadro clinico", "quadro clínico", "fisiopatologia", "pegadinha de prova",
    "definicao", "definição", "classificacao", "classificação", "resumo",
    "conduta pre-operatoria", "conduta pré-operatória", "manejo",
)

_GENERIC_REFINEMENT_WORDS = {
    "imagem", "imagens", "foto", "fotos", "figura", "figuras", "esquema", "esquemas",
    "diagrama", "diagramas", "desenho", "desenhos", "ilustracao", "ilustracoes",
    "ilustração", "ilustrações", "didatica", "didaticas", "didatico", "didaticos",
    "didática", "didáticas", "didático", "didáticos", "mais", "melhor", "melhores",
    "simples", "bonita", "bonitas", "clara", "claras", "visual", "visuais",
    "cirurgia", "cirurgias", "cirurgico", "cirurgica", "anatomia", "anatomico",
    "exame", "exames", "tabela", "fluxograma", "resumo", "colorido", "colorida",
    "em", "de", "da", "do", "das", "dos", "para", "com", "sobre", "por", "favor",
}


def _truncate_at_word(text: str, max_len: int) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(t) <= max_len:
        return t
    cut = t[:max_len]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.strip(" :;-–—?!.,•▸►")


def _clean_phrase(text: str, max_len: int = 44) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip(" :;-–—?!.,•▸►")
    for pref in _CARD_NOISE_PREFIXES:
        t = re.sub(rf"^{re.escape(pref)}\b[\s:;-]*", "", t, flags=re.IGNORECASE).strip()
    t = re.sub(r"\b(qual|quais|como|onde|quando|por que)\b.*$", "", t, flags=re.IGNORECASE).strip(" :;-–—?!.,")
    t = re.sub(r"^(?:n[ao]s?|em|um|uma|paciente\s+com)\s+", "", t, flags=re.IGNORECASE).strip(" :;-–—?!.,")
    return _truncate_at_word(t, max_len)


def _is_clean_topic_chip(text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t or len(t) < 4 or len(t) > 48:
        return False
    words = t.split()
    if len(words) > 6:
        return False
    low = _normalize_ascii(t)
    if low in _CARD_NOISE_PREFIXES:
        return False
    if any(low.startswith(p) for p in ("pegadinha", "conduta", "quando a resposta", "a logica", "por que ")):
        return False
    if any(w in low for w in ("particularidade", "sem vagotomia", "obrigatoria", "normo ou")):
        return False
    return True


def _extract_card_topic_chips(frente: str, verso: str) -> tuple[str, list[str]]:
    # Extrai termos destacados em negrito/titulos do HTML do card (sem gastar IA)
    # Prioriza o verso (normalmente traz o nome da doenca/cirurgia/diagnostico)
    verso_html = str(verso or "")
    frente_html = str(frente or "")
    verso_headings = re.findall(r"<h[1-4][^>]*>(.*?)</h[1-4]>", verso_html, flags=re.IGNORECASE | re.DOTALL)
    highlights = (
        verso_headings
        + re.findall(r"<(?:b|strong)[^>]*>(.*?)</(?:b|strong)>", verso_html, flags=re.IGNORECASE | re.DOTALL)
        + re.findall(r"<(?:b|strong|h[1-4])[^>]*>(.*?)</(?:b|strong|h[1-4])>", frente_html, flags=re.IGNORECASE | re.DOTALL)
    )
    clean_highlights: list[str] = []
    seen_hl: set[str] = set()
    for h in highlights:
        txt = _clean_phrase(_strip_html(h, 80), 42)
        low = _normalize_ascii(txt)
        if not _is_clean_topic_chip(txt) or low in seen_hl:
            continue
        seen_hl.add(low)
        clean_highlights.append(txt)

    f_plain = _strip_html(frente, 260)
    f_topic = _clean_phrase(f_plain, 42)
    f_word_count = len(f_plain.split())
    # Se a frente for uma pergunta longa (caso clinico), prefere o titulo/destaque curto do verso
    if clean_highlights and (f_word_count > 6 or len(f_topic) < 4):
        base_topic = clean_highlights[0]
    elif len(f_topic) >= 4 and len(f_topic.split()) <= 6:
        base_topic = f_topic
    elif clean_highlights:
        base_topic = clean_highlights[0]
    else:
        v_topic = _clean_phrase(_strip_html(verso, 120), 42)
        base_topic = v_topic if len(v_topic) >= 4 else (f_topic or "medicina")

    chips: list[str] = []

    def _add(q: str) -> None:
        qq = re.sub(r"\s+", " ", q).strip()
        norm = _normalize_ascii(qq)
        if qq and len(qq) <= 52 and norm not in {_normalize_ascii(x) for x in chips}:
            chips.append(qq)

    # 1) Busca principal limpa + esquema
    _add(f"{base_topic} esquema")
    # 2) Ate 3 subtopicos especificos destacados no card (curtos e legiveis)
    for hl in clean_highlights:
        if _normalize_ascii(hl) == _normalize_ascii(base_topic):
            continue
        if _normalize_ascii(hl) in _normalize_ascii(base_topic):
            continue
        _add(hl)
        if len(chips) >= 4:
            break
    # 3) Variacoes curtas de foco para 1 clique
    _add(f"{base_topic} anatomia")
    _add(f"{base_topic} diagrama")

    return base_topic, chips[:5]


def _is_generic_refinement(query: str) -> bool:
    tokens = re.findall(r"[a-zà-ÿ0-9]+", (query or "").lower())
    if not tokens:
        return False
    return all(tok in _GENERIC_REFINEMENT_WORDS for tok in tokens)


_BLOCKED_IMAGE_DOMAINS = (
    "shutterstock.com",
    "istockphoto.com",
    "dreamstime.com",
    "alamy.com",
    "123rf.com",
    "depositphotos.com",
    "gettyimages.com",
    "vecteezy.com",
    "stock.adobe.com",
    "bigstockphoto.com",
    "canstockphoto.com",
    "pinterest.com",
    "pinimg.com",
)


def _is_blocked_image_domain(*urls: str) -> bool:
    for u in urls:
        raw = (u or "").strip().lower()
        if not raw:
            continue
        try:
            host = (urllib.parse.urlparse(raw).hostname or "").lower()
        except Exception:
            host = raw
        if not host:
            continue
        for dom in _BLOCKED_IMAGE_DOMAINS:
            if host == dom or host.endswith(f".{dom}"):
                return True
    return False


def _normalize_search_lang(lang: str) -> str:
    l = (lang or "pt-br").strip().lower()
    if l in ("en", "en-us", "en-gb", "english", "ingles"):
        return "en"
    return "pt-br"


def _lang_to_gl_hl(lang: str) -> tuple[str, str]:
    if _normalize_search_lang(lang) == "en":
        return "us", "en"
    return "br", "pt-br"


def search_medical_images(
    frente: str,
    verso: str,
    query: str = "",
    ai_call: Callable[[str], str] | None = None,
    limit: int = 24,
    lang: str = "pt-br",
    source: str = "auto",
) -> dict[str, Any]:
    manual_q = (query or "").strip()
    effective_limit = max(2, min(int(limit or 24), 24))
    norm_lang = _normalize_search_lang(lang)
    norm_source = (source or "auto").strip().lower()

    serper_configured = bool((os.getenv("SERPER_API_KEY") or "").strip())
    serpapi_configured = bool(((os.getenv("SERPAPI_KEY") or os.getenv("SERP_API_KEY")) or "").strip())
    brave_configured = bool((os.getenv("BRAVE_API_KEY") or "").strip())
    google_cse_configured = bool((os.getenv("GOOGLE_CSE_KEY") or "").strip() and (os.getenv("GOOGLE_CSE_CX") or "").strip())
    configured_providers = {
        "serper": serper_configured,
        "serpapi": serpapi_configured,
        "brave": brave_configured,
        "google_cse": google_cse_configured,
    }
    google_any_configured = serper_configured or serpapi_configured or google_cse_configured

    base_topic, topic_chips = _extract_card_topic_chips(frente, verso)
    en_ideas_cache: list[dict[str, str]] | None = None
    pt_ideas_cache: list[dict[str, str]] | None = None

    def _get_en_ideas() -> list[dict[str, str]]:
        nonlocal en_ideas_cache
        if en_ideas_cache is not None:
            return en_ideas_cache
        if manual_q and not _looks_like_portuguese_or_sentence(manual_q):
            en_ideas_cache = [{"label": _truncate_at_word(manual_q, 34), "reason": "", "query": manual_q}]
        else:
            site_ops = re.findall(r"\bsite:[^\s]+", manual_q, flags=re.IGNORECASE)
            clean_manual = re.sub(r"\bsite:[^\s]+", "", manual_q, flags=re.IGNORECASE).strip()
            ideas = suggest_visual_search_ideas(frente, verso, user_query=clean_manual, lang="en", ai_call=ai_call)
            if site_ops and ideas:
                ops_str = " ".join(site_ops)
                first = dict(ideas[0])
                first["query"] = f"{first['query']} {ops_str}".strip()
                ideas = [first] + ideas[1:]
            en_ideas_cache = ideas
        return en_ideas_cache

    def _get_en_queries() -> list[str]:
        return [x["query"] for x in _get_en_ideas() if x.get("query")]

    def _get_pt_ideas(allow_ai: bool) -> list[dict[str, str]]:
        nonlocal pt_ideas_cache
        if pt_ideas_cache is not None:
            return pt_ideas_cache
        if allow_ai:
            pt_ideas_cache = suggest_visual_search_ideas(frente, verso, user_query="", lang="pt-br", ai_call=ai_call)
        else:
            pt_ideas_cache = _build_fallback_visual_ideas(frente, verso, lang="pt-br")
        return pt_ideas_cache

    active_suggestions: list[dict[str, str]] = []

    def _build_q(prefer_en: bool = False) -> tuple[str, list[str]]:
        nonlocal active_suggestions
        if prefer_en:
            en_ideas = _get_en_ideas()
            en_qs = [x["query"] for x in en_ideas if x.get("query")]
            active_suggestions = en_ideas[:4]
            if manual_q and (not _looks_like_portuguese_or_sentence(manual_q) or "site:" in manual_q.lower()):
                return manual_q, [manual_q] + [c for c in en_qs if _normalize_ascii(c) != _normalize_ascii(manual_q)][:4]
            primary = en_qs[0] if en_qs else "medical diagram"
            if len(en_qs) >= 2:
                return primary, en_qs[:5]
            chips = en_qs + [c for c in topic_chips if _normalize_ascii(c) not in {_normalize_ascii(x) for x in en_qs}]
            return primary, chips[:5]

        if manual_q:
            active_suggestions = _get_pt_ideas(allow_ai=False)[:4]
            if _is_generic_refinement(manual_q):
                combined = f"{base_topic} {manual_q}".strip()
                return combined, [combined] + [c for c in topic_chips if _normalize_ascii(c) != _normalize_ascii(combined)][:4]
            return manual_q, [manual_q] + [x["query"] for x in active_suggestions if _normalize_ascii(x["query"]) != _normalize_ascii(manual_q)][:4]

        pt_ideas = _get_pt_ideas(allow_ai=True)
        active_suggestions = pt_ideas[:4]
        pt_qs = [x["query"] for x in pt_ideas if x.get("query")]
        primary = pt_qs[0] if pt_qs else topic_chips[0]
        return primary, pt_qs[:5] if pt_qs else topic_chips

    def _payload(queries: list[str], query_used: str, results: list[dict[str, Any]], provider_used: str) -> dict[str, Any]:
        suggs = active_suggestions if active_suggestions else _get_en_ideas()[:4]
        return {
            "queries": queries,
            "suggestions": suggs,
            "query_used": query_used,
            "results": results,
            "provider_used": provider_used,
            "configured_providers": configured_providers,
            "google_configured": google_any_configured,
        }

    def _run_free_medical() -> dict[str, Any]:
        queries = _get_en_queries()
        clean_primary = re.sub(r"\bsite:[^\s]+", "", queries[0] if queries else "medical diagram", flags=re.IGNORECASE).strip() or "medical diagram"
        clean_secondary = re.sub(r"\bsite:[^\s]+", "", queries[1] if len(queries) > 1 else "", flags=re.IGNORECASE).strip()
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_wm1 = pool.submit(_search_wikimedia_relaxed, clean_primary, 12)
            f_nih1 = pool.submit(search_openi_nih, clean_primary, 10)
            f_wm2 = pool.submit(_search_wikimedia_relaxed, clean_secondary, 8) if clean_secondary else None
            wm1 = f_wm1.result()
            nih1 = f_nih1.result()
            wm2 = f_wm2.result() if f_wm2 else []

        seen: set[str] = set()
        merged: list[dict[str, Any]] = []
        # Intercala Wikimedia e Open-i/NIH para misturar esquemas vetoriais + exames clinicos reais
        interleaved: list[dict[str, Any]] = []
        max_len = max(len(wm1), len(nih1))
        for i in range(max_len):
            if i < len(wm1):
                interleaved.append(wm1[i])
            if i < len(nih1):
                interleaved.append(nih1[i])
        interleaved.extend(wm2)

        for item in interleaved:
            key = item.get("image_url") or item.get("id")
            if key and key not in seen:
                seen.add(key)
                merged.append(item)
                if len(merged) >= effective_limit:
                    break
        return _payload(queries, clean_primary, merged, "Open-i / NIH + Wikimedia")

    if norm_source == "medical":
        return _run_free_medical()

    q_used, queries = _build_q(prefer_en=(norm_lang == "en"))

    # Ordem de cascata: Serper -> SerpApi -> Google CSE (legado) -> Brave -> Open-i/NIH + Wikimedia
    provider_order: list[str]
    if norm_source == "serper":
        provider_order = ["serper", "serpapi", "brave"]
    elif norm_source == "serpapi":
        provider_order = ["serpapi", "serper", "brave"]
    elif norm_source == "brave":
        provider_order = ["brave", "serper", "serpapi"]
    elif norm_source == "google":
        provider_order = ["serper", "serpapi", "google_cse"]
    else:
        provider_order = ["serper", "serpapi", "google_cse", "brave"]

    for prov in provider_order:
        if prov == "serper" and serper_configured:
            s_results = search_serper_images(q_used, limit=effective_limit, lang=norm_lang)
            if s_results:
                return _payload(queries, q_used, s_results, "Google Imagens (Serper)")
        elif prov == "serpapi" and serpapi_configured:
            sa_results = search_serpapi_images(q_used, limit=effective_limit, lang=norm_lang)
            if sa_results:
                return _payload(queries, q_used, sa_results, "Google Imagens (SerpApi)")
        elif prov == "google_cse" and google_cse_configured:
            g_results = search_google_images(q_used, limit=min(effective_limit, 10))
            if g_results:
                return _payload(queries, q_used, g_results, "Google Imagens (CSE legado)")
        elif prov == "brave" and brave_configured:
            b_results = search_brave_images(q_used, limit=effective_limit, lang=norm_lang)
            if b_results:
                return _payload(queries, q_used, b_results, "Brave Imagens")

    return _run_free_medical()


def mirror_image_to_supabase(image_url: str) -> str:
    url = (image_url or "").strip()
    if not url.startswith(("http://", "https://")):
        return url

    supabase_url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    supabase_key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or "").strip()
    if not supabase_url or not supabase_key:
        return url

    try:
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT}, method="GET")
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_bytes = resp.read()
            ctype = (resp.headers.get("Content-Type") or "").lower().split(";")[0].strip()
    except Exception:
        return url

    if not raw_bytes or len(raw_bytes) > 8 * 1024 * 1024:
        return url

    ext_map = {
        "image/png": ("png", "image/png"),
        "image/jpeg": ("jpg", "image/jpeg"),
        "image/jpg": ("jpg", "image/jpeg"),
        "image/webp": ("webp", "image/webp"),
    }
    ext, final_mime = ext_map.get(ctype, ("jpg", "image/jpeg"))
    bucket = "live-images"
    filename = f"med_{uuid.uuid4().hex}.{ext}"
    headers_base = {
        "Authorization": f"Bearer {supabase_key}",
        "apikey": supabase_key,
    }
    try:
        upload_req = urllib.request.Request(
            f"{supabase_url}/storage/v1/object/{bucket}/{filename}",
            data=raw_bytes,
            headers={**headers_base, "Content-Type": final_mime, "x-upsert": "true"},
            method="POST",
        )
        with urllib.request.urlopen(upload_req, timeout=15):
            pass
        return f"{supabase_url}/storage/v1/object/public/{bucket}/{filename}"
    except Exception:
        return url


def _build_media_block(image_url: str, caption: str = "") -> str:
    safe_url = html.escape(image_url.strip(), quote=True)
    safe_alt = html.escape((caption or "Imagem médica do flashcard").strip()[:140], quote=True)
    cap_html = ""
    if caption.strip():
        safe_cap = html.escape(caption.strip()[:160])
        cap_html = f'<div style="font-size:11px;opacity:0.75;margin-top:4px;text-align:center;">{safe_cap}</div>'
    return (
        f'<div class="card-media" style="margin:10px auto;text-align:center;">'
        f'<img src="{safe_url}" alt="{safe_alt}" loading="lazy" '
        f'style="max-width:100%;max-height:320px;border-radius:10px;display:inline-block;" />'
        f"{cap_html}</div>"
    )


def place_image_in_card(
    frente: str,
    verso: str,
    image_url: str,
    caption: str = "",
    placement: str = "auto",
    instruction: str = "",
    ai_call: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    final_url = mirror_image_to_supabase(image_url)
    block = _build_media_block(final_url, caption)
    mode = (placement or "auto").strip().lower()

    if mode == "front":
        return {"frente": f"{frente}\n{block}".strip(), "verso": verso, "image_url": final_url, "placed_by": "front"}
    if mode == "back_top":
        return {"frente": frente, "verso": f"{block}\n{verso}".strip(), "image_url": final_url, "placed_by": "back_top"}
    if mode == "back_bottom":
        return {"frente": frente, "verso": f"{verso}\n{block}".strip(), "image_url": final_url, "placed_by": "back_bottom"}

    # Modo "auto" ou com instrução livre: IA escolhe exatamente onde inserir [[MEDICAL_IMAGE_HERE]]
    if ai_call is not None:
        instr_line = f"Instrução do usuário sobre onde colocar: {instruction.strip()}\n" if instruction.strip() else ""
        prompt = (
            "Você vai inserir UMA imagem médica em um flashcard HTML (padrão Anki V4).\n"
            f"REGRAS OBRIGATÓRIAS:\n"
            f"1. Retorne APENAS um JSON válido no formato {{\"frente\": \"...\", \"verso\": \"...\"}}.\n"
            f"2. NÃO reescreva, NÃO resuma e NÃO apague o HTML existente do card.\n"
            f"3. Insira EXATAMENTE o marcador literal {_IMG_PLACEHOLDER} uma única vez no ponto mais didático "
            f"(na frente ou no verso, respeitando a instrução do usuário se houver).\n\n"
            f"Legenda da imagem: {caption or 'Imagem médica relacionada ao card'}\n"
            f"{instr_line}\n"
            f"FRENTE ATUAL:\n{frente}\n\nVERSO ATUAL:\n{verso}\n"
        )
        try:
            raw = ai_call(prompt) or ""
            m = re.search(r"\{[\s\S]*\}", raw)
            if m:
                parsed = json.loads(m.group(0))
                nf = str(parsed.get("frente") or frente)
                nv = str(parsed.get("verso") or verso)
                if _IMG_PLACEHOLDER in nf:
                    return {
                        "frente": nf.replace(_IMG_PLACEHOLDER, block, 1),
                        "verso": nv.replace(_IMG_PLACEHOLDER, ""),
                        "image_url": final_url,
                        "placed_by": "ai",
                    }
                if _IMG_PLACEHOLDER in nv:
                    return {
                        "frente": nf.replace(_IMG_PLACEHOLDER, ""),
                        "verso": nv.replace(_IMG_PLACEHOLDER, block, 1),
                        "image_url": final_url,
                        "placed_by": "ai",
                    }
        except Exception:
            pass

    return {"frente": frente, "verso": f"{verso}\n{block}".strip(), "image_url": final_url, "placed_by": "back_bottom"}


_IMG_SRC_RE = re.compile(
    r'(<img\b[^>]*?\bsrc\s*=\s*)(?:"{2}([^"]+)"{2}|"([^"]+)"|\'([^\']+)\'|([^\s"\'<>]+))',
    flags=re.I,
)


def _extract_img_src_from_match(m: re.Match[str]) -> str:
    raw = m.group(2) or m.group(3) or m.group(4) or m.group(5) or ""
    return html.unescape(raw).strip()


def _detect_image_ext_and_mime(raw_bytes: bytes, orig_filename: str) -> tuple[str, str]:
    head = raw_bytes[:512]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif", "image/gif"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp", "image/webp"
    if b"<svg" in head.lower():
        return "svg", "image/svg+xml"

    low = (orig_filename or "").lower()
    if low.endswith(".png"):
        return "png", "image/png"
    if low.endswith(".webp"):
        return "webp", "image/webp"
    if low.endswith(".gif"):
        return "gif", "image/gif"
    if low.endswith(".svg"):
        return "svg", "image/svg+xml"
    return "jpg", "image/jpeg"


def _extract_media_entries_from_archive(raw_bytes: bytes) -> dict[str, bytes]:
    import io
    import zipfile

    entries: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        names = set(zf.namelist())
        if "media" in names:
            try:
                media_raw = zf.read("media").decode("utf-8", errors="strict")
                media_map = json.loads(media_raw)
                if isinstance(media_map, dict):
                    for key, fname in media_map.items():
                        if key in names and isinstance(fname, str) and fname.strip():
                            entries[fname.strip()] = zf.read(key)
            except Exception:
                pass
        # Fallback: .zip direto da pasta collection.media
        for name in names:
            base = name.rsplit("/", 1)[-1].strip()
            if not base or base in ("media", "collection.anki2", "collection.anki21", "collection.anki21b"):
                continue
            low = base.lower()
            if low.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg")):
                if base not in entries:
                    entries[base] = zf.read(name)
    return entries


def _upload_bytes_to_supabase_dedup(raw_bytes: bytes, orig_filename: str) -> str | None:
    import hashlib

    supabase_url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    supabase_key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or "").strip()
    if not supabase_url or not supabase_key or not raw_bytes:
        return None

    ext, mime = _detect_image_ext_and_mime(raw_bytes, orig_filename)

    digest = hashlib.sha1(raw_bytes).hexdigest()[:20]
    bucket = "live-images"
    filename = f"anki_{digest}.{ext}"
    headers = {
        "Authorization": f"Bearer {supabase_key}",
        "apikey": supabase_key,
        "Content-Type": mime,
        "x-upsert": "true",
    }
    try:
        req = urllib.request.Request(
            f"{supabase_url}/storage/v1/object/{bucket}/{filename}",
            data=raw_bytes,
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20):
            pass
        return f"{supabase_url}/storage/v1/object/public/{bucket}/{filename}"
    except Exception:
        return None


def _is_local_anki_src(src: str) -> bool:
    s = (src or "").strip()
    if not s:
        return False
    low = s.lower()
    if low.startswith(("http://", "https://", "data:", "blob:", "/")):
        return False
    return True


def _lookup_media_url(raw_src: str, url_map: dict[str, str]) -> str | None:
    if not raw_src or not url_map:
        return None
    direct = url_map.get(raw_src)
    if direct:
        return direct
    unquoted = urllib.parse.unquote(raw_src).strip()
    if unquoted and unquoted in url_map:
        return url_map[unquoted]
    base = unquoted.rsplit("/", 1)[-1].strip()
    if base and base in url_map:
        return url_map[base]
    return None


def _find_local_srcs_in_cards(cards: list[dict[str, Any]]) -> set[str]:
    found: set[str] = set()
    for card in cards:
        if not isinstance(card, dict):
            continue
        for field in ("frente", "verso"):
            txt = str(card.get(field) or "")
            if not txt or "<img" not in txt.lower():
                continue
            for m in _IMG_SRC_RE.finditer(txt):
                src = _extract_img_src_from_match(m)
                if _is_local_anki_src(src):
                    found.add(src)
    return found


def _replace_srcs_in_cards(cards: list[dict[str, Any]], url_map: dict[str, str]) -> tuple[bool, int]:
    if not url_map:
        return False, 0
    changed_any = False
    cards_touched = 0
    for card in cards:
        if not isinstance(card, dict):
            continue
        card_changed = False
        for field in ("frente", "verso"):
            txt = str(card.get(field) or "")
            if not txt or "<img" not in txt.lower():
                continue

            def _sub(m: re.Match[str]) -> str:
                raw_src = _extract_img_src_from_match(m)
                new_url = _lookup_media_url(raw_src, url_map)
                if not new_url:
                    return m.group(0)
                return f'{m.group(1)}"{html.escape(new_url, quote=True)}"'

            new_txt = _IMG_SRC_RE.sub(_sub, txt)
            if new_txt != txt:
                card[field] = new_txt
                card_changed = True
                changed_any = True
        if card_changed:
            cards_touched += 1
    return changed_any, cards_touched


def apply_media_map_to_cards(cards: list[dict[str, Any]], media_map: dict[str, str]) -> tuple[bool, int]:
    """Reescreve in-place quaisquer <img src="arquivo_local"> usando o mapa persistido na nuvem."""
    return _replace_srcs_in_cards(cards, media_map)


def restore_apkg_media(raw_bytes: bytes, repo: Any, *, dry_run: bool = True) -> dict[str, Any]:
    entries = _extract_media_entries_from_archive(raw_bytes)
    if not entries:
        return {
            "dry_run": dry_run,
            "archive_files": 0,
            "matched_files": 0,
            "missing_files": 0,
            "cards_agenda": 0,
            "cards_acervo": 0,
            "uploaded": 0,
            "message": "Nenhuma imagem encontrada no arquivo. No Anki, exporte como .apkg marcando 'Incluir mídia' e 'Suporte a versões antigas do Anki' (ou envie um .zip da pasta collection.media).",
        }

    needed: set[str] = set()
    agenda_cards_count = 0
    acervo_cards_count = 0

    def _entry_key_for_src(src: str) -> str | None:
        if src in entries:
            return src
        unquoted = urllib.parse.unquote(src).strip()
        if unquoted in entries:
            return unquoted
        base = unquoted.rsplit("/", 1)[-1].strip()
        if base in entries:
            return base
        return None

    def _scan_ag(agenda: dict[str, Any]) -> bool:
        nonlocal agenda_cards_count
        cards = list(agenda.get("cards") or [])
        srcs = _find_local_srcs_in_cards(cards)
        needed.update(srcs)
        for c in cards:
            if isinstance(c, dict) and any(_entry_key_for_src(s) for s in _find_local_srcs_in_cards([c])):
                agenda_cards_count += 1
        return False

    def _scan_ac(acervo: list[dict[str, Any]]) -> bool:
        nonlocal acervo_cards_count
        srcs = _find_local_srcs_in_cards(acervo)
        needed.update(srcs)
        for c in acervo:
            if isinstance(c, dict) and any(_entry_key_for_src(s) for s in _find_local_srcs_in_cards([c])):
                acervo_cards_count += 1
        return False

    repo.mutate_agenda(_scan_ag)
    repo.mutate_acervo(_scan_ac)

    matched_pairs: dict[str, str] = {}
    missing: list[str] = []
    for src in sorted(needed):
        ek = _entry_key_for_src(src)
        if ek:
            matched_pairs[src] = ek
        else:
            missing.append(src)
    matched = sorted(matched_pairs.keys())

    if dry_run or not matched:
        return {
            "dry_run": True,
            "archive_files": len(entries),
            "matched_files": len(matched),
            "missing_files": len(missing),
            "cards_agenda": agenda_cards_count,
            "cards_acervo": acervo_cards_count,
            "uploaded": 0,
            "sample_files": matched[:6],
        }

    url_map: dict[str, str] = {}
    uploaded_by_entry: dict[str, str] = {}
    for src, entry_key in matched_pairs.items():
        if entry_key not in uploaded_by_entry:
            pub_url = _upload_bytes_to_supabase_dedup(entries[entry_key], entry_key)
            if pub_url:
                uploaded_by_entry[entry_key] = pub_url
        if entry_key in uploaded_by_entry:
            url_map[src] = uploaded_by_entry[entry_key]
            url_map[entry_key] = uploaded_by_entry[entry_key]

    persisted_map = url_map
    if url_map and hasattr(repo, "merge_anki_media_map"):
        try:
            persisted_map = repo.merge_anki_media_map(url_map)
        except Exception:
            persisted_map = url_map

    touched_ag = 0
    touched_ac = 0

    def _apply_ag(agenda: dict[str, Any]) -> bool:
        nonlocal touched_ag
        cards = list(agenda.get("cards") or [])
        changed, cnt = _replace_srcs_in_cards(cards, persisted_map)
        touched_ag = cnt
        if changed:
            agenda["cards"] = cards
        return changed

    def _apply_ac(acervo: list[dict[str, Any]]) -> bool:
        nonlocal touched_ac
        changed, cnt = _replace_srcs_in_cards(acervo, persisted_map)
        touched_ac = cnt
        return changed

    if persisted_map:
        repo.mutate_agenda(_apply_ag)
        updated_ac = repo.mutate_acervo(_apply_ac)
    else:
        updated_ac = None

    return {
        "dry_run": False,
        "archive_files": len(entries),
        "matched_files": len(matched),
        "missing_files": len(missing),
        "cards_agenda": touched_ag,
        "cards_acervo": touched_ac,
        "uploaded": len(uploaded_by_entry),
        "updated_acervo": updated_ac is not None and touched_ac > 0,
    }


def list_missing_local_media(repo: Any) -> dict[str, Any]:
    saved_map: dict[str, str] = {}
    if hasattr(repo, "load_anki_media_map"):
        try:
            saved_map = repo.load_anki_media_map()
        except Exception:
            saved_map = {}

    # Se já existem URLs persistidas no mapa, repara imediatamente os cards locais antes de listar pendências
    repaired_from_cache = 0
    if saved_map:
        def _repair_ag(agenda: dict[str, Any]) -> bool:
            nonlocal repaired_from_cache
            cards = list(agenda.get("cards") or [])
            changed, cnt = _replace_srcs_in_cards(cards, saved_map)
            if changed:
                agenda["cards"] = cards
                repaired_from_cache += cnt
            return changed

        def _repair_ac(acervo: list[dict[str, Any]]) -> bool:
            nonlocal repaired_from_cache
            changed, cnt = _replace_srcs_in_cards(acervo, saved_map)
            if changed:
                repaired_from_cache += cnt
            return changed

        repo.mutate_agenda(_repair_ag)
        repo.mutate_acervo(_repair_ac)

    missing_set: set[str] = set()
    cards_agenda = 0
    cards_acervo = 0

    def _scan_ag(agenda: dict[str, Any]) -> bool:
        nonlocal cards_agenda
        for c in (agenda.get("cards") or []):
            if isinstance(c, dict):
                srcs = _find_local_srcs_in_cards([c])
                if srcs:
                    cards_agenda += 1
                    missing_set.update(srcs)
        return False

    def _scan_ac(acervo: list[dict[str, Any]]) -> bool:
        nonlocal cards_acervo
        for c in acervo:
            if isinstance(c, dict):
                srcs = _find_local_srcs_in_cards([c])
                if srcs:
                    cards_acervo += 1
                    missing_set.update(srcs)
        return False

    repo.mutate_agenda(_scan_ag)
    repo.mutate_acervo(_scan_ac)
    files = sorted(missing_set)
    return {
        "missing_files": files,
        "count": len(files),
        "cards_agenda": cards_agenda,
        "cards_acervo": cards_acervo,
        "repaired_from_cache": repaired_from_cache,
    }


def restore_media_batch(files: list[dict[str, str]], repo: Any) -> dict[str, Any]:
    import base64

    url_map: dict[str, str] = {}
    uploaded_count = 0
    for item in files:
        fname = str(item.get("filename") or "").strip()
        b64 = str(item.get("base64") or "").strip()
        if not fname or not b64:
            continue
        try:
            raw = base64.b64decode(b64)
        except Exception:
            continue
        pub_url = _upload_bytes_to_supabase_dedup(raw, fname)
        if pub_url:
            uploaded_count += 1
            url_map[fname] = pub_url
            unquoted = urllib.parse.unquote(fname).strip()
            if unquoted:
                url_map[unquoted] = pub_url

    persisted_map = url_map
    if url_map and hasattr(repo, "merge_anki_media_map"):
        try:
            persisted_map = repo.merge_anki_media_map(url_map)
        except Exception:
            persisted_map = url_map

    touched_ag = 0
    touched_ac = 0

    def _apply_ag(agenda: dict[str, Any]) -> bool:
        nonlocal touched_ag
        cards = list(agenda.get("cards") or [])
        changed, cnt = _replace_srcs_in_cards(cards, persisted_map)
        touched_ag = cnt
        if changed:
            agenda["cards"] = cards
        return changed

    def _apply_ac(acervo: list[dict[str, Any]]) -> bool:
        nonlocal touched_ac
        changed, cnt = _replace_srcs_in_cards(acervo, persisted_map)
        touched_ac = cnt
        return changed

    if persisted_map:
        repo.mutate_agenda(_apply_ag)
        repo.mutate_acervo(_apply_ac)

    return {
        "uploaded": uploaded_count,
        "cards_agenda": touched_ag,
        "cards_acervo": touched_ac,
    }


def _short_domain(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        host = (urllib.parse.urlparse(raw).hostname or "").lower()
    except Exception:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host[:40]


def search_serper_images(query: str, limit: int = 24, lang: str = "pt-br") -> list[dict[str, Any]]:
    api_key = (os.getenv("SERPER_API_KEY") or "").strip()
    q = (query or "").strip()
    if not api_key or not q:
        return []
    gl, hl = _lang_to_gl_hl(lang)
    payload = json.dumps(
        {
            "q": q,
            "num": min(max(int(limit or 24) + 12, 24), 40),
            "gl": gl,
            "hl": hl,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://google.serper.dev/images",
        data=payload,
        headers={
            "X-API-KEY": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return []
    items = data.get("images") or []
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for idx, it in enumerate(items):
        img_url = str(it.get("imageUrl") or "").strip()
        if not img_url or img_url in seen:
            continue
        page_url = str(it.get("link") or "").strip()
        if _is_blocked_image_domain(img_url, page_url, str(it.get("domain") or "")):
            continue
        thumb_url = str(it.get("thumbnailUrl") or img_url).strip()
        title = str(it.get("title") or "Imagem médica").strip()
        domain = str(it.get("domain") or _short_domain(page_url or img_url)).strip()
        if domain.startswith("www."):
            domain = domain[4:]
        source_label = f"Google · {domain}" if domain else "Google Imagens (Serper)"
        seen.add(img_url)
        out.append(
            {
                "id": f"serper_{idx}_{uuid.uuid4().hex[:6]}",
                "source": source_label,
                "title": title[:100],
                "caption": title[:180],
                "thumb_url": thumb_url,
                "image_url": img_url,
                "page_url": page_url,
                "width": int(it.get("imageWidth") or 0),
                "height": int(it.get("imageHeight") or 0),
            }
        )
        if len(out) >= limit:
            break
    return out


def search_serpapi_images(query: str, limit: int = 24, lang: str = "pt-br") -> list[dict[str, Any]]:
    api_key = ((os.getenv("SERPAPI_KEY") or os.getenv("SERP_API_KEY")) or "").strip()
    q = (query or "").strip()
    if not api_key or not q:
        return []
    gl, hl = _lang_to_gl_hl(lang)
    params = urllib.parse.urlencode(
        {
            "engine": "google_images",
            "q": q,
            "api_key": api_key,
            "gl": gl,
            "hl": hl,
            "safe": "active",
            "ijn": "0",
        }
    )
    url = f"https://serpapi.com/search.json?{params}"
    try:
        data = _http_get_json(url, timeout=15)
    except Exception:
        return []
    items = data.get("images_results") or data.get("image_results") or []
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for idx, it in enumerate(items):
        img_url = str(it.get("original") or "").strip()
        if not img_url or img_url in seen:
            continue
        page_url = str(it.get("link") or "").strip()
        raw_source = str(it.get("source") or "").strip()
        if _is_blocked_image_domain(img_url, page_url, raw_source):
            continue
        thumb_url = str(it.get("thumbnail") or img_url).strip()
        title = str(it.get("title") or "Imagem médica").strip()
        domain = _short_domain(page_url or img_url)
        source_label = f"Google · {domain}" if domain else "Google Imagens (SerpApi)"
        seen.add(img_url)
        out.append(
            {
                "id": f"serpapi_{idx}_{uuid.uuid4().hex[:6]}",
                "source": source_label,
                "title": title[:100],
                "caption": title[:180],
                "thumb_url": thumb_url,
                "image_url": img_url,
                "page_url": page_url,
                "width": int(it.get("original_width") or 0),
                "height": int(it.get("original_height") or 0),
            }
        )
        if len(out) >= limit:
            break
    return out


def search_google_images(query: str, limit: int = 8) -> list[dict[str, Any]]:
    api_key = (os.getenv("GOOGLE_CSE_KEY") or "").strip()
    cx = (os.getenv("GOOGLE_CSE_CX") or "").strip()
    q = (query or "").strip()
    if not api_key or not cx or not q:
        return []
    params = urllib.parse.urlencode(
        {
            "key": api_key,
            "cx": cx,
            "q": q,
            "searchType": "image",
            "num": str(min(max(limit, 1), 10)),
            "safe": "active",
            "imgSize": "large",
        }
    )
    url = f"https://www.googleapis.com/customsearch/v1?{params}"
    try:
        data = _http_get_json(url, timeout=8)
    except Exception:
        return []
    items = data.get("items") or []
    out: list[dict[str, Any]] = []
    for idx, it in enumerate(items):
        link = str(it.get("link") or "").strip()
        if not link:
            continue
        img_info = it.get("image") or {}
        page_url = str(img_info.get("contextLink") or "")
        if _is_blocked_image_domain(link, page_url):
            continue
        thumb = str(img_info.get("thumbnailLink") or link).strip()
        title = str(it.get("title") or "Imagem médica").strip()
        domain = _short_domain(page_url or link)
        out.append(
            {
                "id": f"gcse_{idx}_{uuid.uuid4().hex[:6]}",
                "source": f"Google · {domain}" if domain else "Google Imagens",
                "title": title[:100],
                "caption": title[:180],
                "thumb_url": thumb,
                "image_url": link,
                "page_url": page_url,
                "width": int(img_info.get("width") or 0),
                "height": int(img_info.get("height") or 0),
            }
        )
    return out


def upload_pasted_image_to_supabase(raw_bytes: bytes, mime: str = "image/png") -> str | None:
    ext = "png"
    m = (mime or "").lower()
    if "jpeg" in m or "jpg" in m:
        ext = "jpg"
    elif "webp" in m:
        ext = "webp"
    elif "gif" in m:
        ext = "gif"
    return _upload_bytes_to_supabase_dedup(raw_bytes, f"paste.{ext}")


def search_brave_images(query: str, limit: int = 8, lang: str = "pt-br") -> list[dict[str, Any]]:
    api_key = (os.getenv("BRAVE_API_KEY") or "").strip()
    q = (query or "").strip()
    if not api_key or not q:
        return []
    search_lang = "en" if _normalize_search_lang(lang) == "en" else "pt-br"
    params = urllib.parse.urlencode(
        {
            "q": q,
            "count": str(min(max(limit + 12, 24), 50)),
            "safesearch": "strict",
            "search_lang": search_lang,
        }
    )
    req = urllib.request.Request(
        f"https://api.search.brave.com/res/v1/images/search?{params}",
        headers={
            "Accept": "application/json",
            "X-Subscription-Token": api_key,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []
    results = data.get("results") or []
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for idx, it in enumerate(results):
        props = it.get("properties") or {}
        thumb_obj = it.get("thumbnail") or {}
        img_url = str(props.get("url") or it.get("url") or "").strip()
        page_url = str(it.get("url") or "").strip()
        if not img_url or img_url in seen:
            continue
        if _is_blocked_image_domain(img_url, page_url):
            continue
        thumb_url = str(thumb_obj.get("src") or img_url).strip()
        title = str(it.get("title") or "Imagem médica").strip()
        domain = _short_domain(page_url or img_url)
        seen.add(img_url)
        out.append(
            {
                "id": f"brave_{idx}_{uuid.uuid4().hex[:6]}",
                "source": f"Brave · {domain}" if domain else "Brave Imagens",
                "title": title[:100],
                "caption": title[:180],
                "thumb_url": thumb_url,
                "image_url": img_url,
                "page_url": page_url,
                "width": int(props.get("width") or 0),
                "height": int(props.get("height") or 0),
            }
        )
        if len(out) >= limit:
            break
    return out
