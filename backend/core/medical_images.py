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


_VALID_MODALITIES = {
    "surgical_diagram",
    "anatomy",
    "radiology",
    "ecg",
    "dermatology",
    "histology",
    "clinical_photo",
    "flowchart",
}

_EN_ONLY_SITES = (
    "radiopaedia.org",
    "litfl.com",
    "dermnetnz.org",
    "ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov",
    "teachmeanatomy.info",
    "kenhub.com",
)


def _clean_term_list(raw: Any, max_items: int = 6, max_len: int = 36) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        t = re.sub(r"\s+", " ", str(item or "")).strip(" ,;.-–—\"'")
        if len(t) < 2 or len(t) > max_len:
            continue
        key = _normalize_ascii(t)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(t)
        if len(out) >= max_items:
            break
    return out


def _infer_auto_exclude_terms(frente: str, verso: str, query: str = "") -> list[str]:
    """Gera exclusões determinísticas para colisões médicas clássicas (ex.: Y de Roux não-bariátrico)."""
    full = _normalize_ascii(f"{_strip_html(frente, 500)} {_strip_html(verso, 600)} {query}")
    out: list[str] = []

    is_bariatric_card = any(
        k in full
        for k in ("bariatric", "obesidad", "gastroplastia", "bypass gastrico", "gastric bypass", "sleeve", "capella", "fobi")
    )
    mentions_roux_non_bariatric = any(
        k in full
        for k in (
            "cistojejun",
            "cystojejun",
            "pseudocist",
            "pseudocyst",
            "puestow",
            "partington",
            "frey",
            "hepaticojejun",
            "biliodigest",
            "whipple",
            "pancreatojejun",
            "colangiojejun",
            "kasai",
            "cistogastro",
            "cystogastro",
            "y de roux",
            "roux-en-y",
            "roux en y",
        )
    )
    if mentions_roux_non_bariatric and not is_bariatric_card:
        out.extend(["bariatric", "gastric bypass", "bariátrica", "gastroplastia", "emagrecimento", "sleeve"])

    if "esquema" in full and not any(k in full for k in ("eletric", "circuito", "arquitet")):
        out.extend(["elétrico", "tomada", "circuito", "arquitetura"])

    dedup: list[str] = []
    seen: set[str] = set()
    for t in out:
        k = _normalize_ascii(t)
        if k and k not in seen:
            seen.add(k)
            dedup.append(t)
    return dedup[:6]


def _sanitize_visual_idea(
    raw: Any,
    max_query_len: int = 84,
    prefer_lang: str = "auto",
) -> dict[str, Any] | None:
    if isinstance(raw, str):
        q = re.sub(r"\s+", " ", raw).strip()
        if len(q) < 3:
            return None
        q_clean = _truncate_at_word(q, max_query_len)
        return {
            "label": _truncate_at_word(q_clean, 36),
            "reason": "",
            "query": q_clean,
            "query_en": q_clean if not _looks_like_portuguese_or_sentence(q_clean) else "",
            "query_pt": q_clean if _looks_like_portuguese_or_sentence(q_clean) else "",
            "exclude_terms": [],
            "must_match_any": [],
            "modality": "anatomy",
        }
    if not isinstance(raw, dict):
        return None

    raw_q = re.sub(r"\s+", " ", str(raw.get("query") or "")).strip()
    query_en = re.sub(r"\s+", " ", str(raw.get("query_en") or "")).strip()
    query_pt = re.sub(r"\s+", " ", str(raw.get("query_pt") or "")).strip()
    label = re.sub(r"\s+", " ", str(raw.get("label") or "")).strip()
    reason = re.sub(r"\s+", " ", str(raw.get("reason") or "")).strip()
    modality = str(raw.get("modality") or "").strip().lower()
    if modality not in _VALID_MODALITIES:
        modality = "anatomy"

    if not query_en and raw_q and not _looks_like_portuguese_or_sentence(raw_q):
        query_en = raw_q
    if not query_pt and raw_q and _looks_like_portuguese_or_sentence(raw_q):
        query_pt = raw_q

    norm_pref = _normalize_search_lang(prefer_lang)
    if norm_pref == "en":
        effective_q = query_en or raw_q or query_pt
    elif norm_pref == "pt-br":
        effective_q = query_pt or raw_q or query_en
    else:
        # Modo "auto": prioriza termo técnico em EN para maior precisão cirúrgica/radiológica
        effective_q = query_en or raw_q or query_pt

    if len(effective_q) < 3:
        return None
    if _normalize_ascii(label) in _TEMPLATE_NOISE_EXACT or _normalize_ascii(effective_q) in _TEMPLATE_NOISE_EXACT:
        return None

    effective_q = _truncate_at_word(effective_q, max_query_len)
    query_en = _truncate_at_word(query_en, max_query_len) if query_en else ""
    query_pt = _truncate_at_word(query_pt, max_query_len) if query_pt else ""
    if not label:
        label = _truncate_at_word(query_pt or effective_q, 36)

    return {
        "label": _truncate_at_word(label, 38),
        "reason": _truncate_at_word(reason, 120),
        "query": effective_q,
        "query_en": query_en,
        "query_pt": query_pt,
        "exclude_terms": _clean_term_list(raw.get("exclude_terms"), max_items=6),
        "must_match_any": _clean_term_list(raw.get("must_match_any"), max_items=6),
        "modality": modality,
    }


def _build_fallback_visual_ideas(frente: str, verso: str, lang: str = "pt-br") -> list[dict[str, Any]]:
    """Fallback determinístico focado em trechos médicos reais (nunca rótulos genéricos de template V4)."""
    norm_lang = _normalize_search_lang(lang)
    base_topic, _ = _extract_card_topic_chips(frente, verso)
    raw_html = f"{frente or ''}\n{verso or ''}"
    bold_spans = re.findall(r"<(?:b|strong|h[1-4])[^>]*>(.*?)</(?:b|strong|h[1-4])>", raw_html, flags=re.IGNORECASE | re.DOTALL)
    auto_excl = _infer_auto_exclude_terms(frente, verso)

    ideas: list[dict[str, Any]] = []
    seen_q: set[str] = set()

    def _push(label: str, reason: str, query_pt: str, query_en: str = "") -> None:
        item = _sanitize_visual_idea(
            {
                "label": label,
                "reason": reason,
                "query": query_en if norm_lang in ("en", "auto") and query_en else query_pt,
                "query_en": query_en,
                "query_pt": query_pt,
                "exclude_terms": auto_excl,
                "must_match_any": [w for w in re.findall(r"[a-zà-ÿ]{5,}", f"{label} {query_en}", flags=re.I)][:4],
            },
            prefer_lang=norm_lang,
        )
        if not item:
            return
        key = _normalize_ascii(item["query"])
        if key and key not in seen_q:
            seen_q.add(key)
            ideas.append(item)

    en_terms = _deterministic_pt_to_en_queries(f"{_strip_html(frente, 300)} {_strip_html(verso, 300)}")
    if norm_lang == "en":
        for idx, t in enumerate(en_terms[:3]):
            q_en = f"{t} diagram" if "diagram" not in t.lower() else t
            _push(
                t,
                "Suggested visual diagram for this card" if idx == 0 else "Related anatomy or exam",
                query_pt="",
                query_en=q_en,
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

    if base_topic and _normalize_ascii(base_topic) != "medicina" and _is_clean_topic_chip(base_topic):
        q_en0 = f"{en_terms[0]} medical diagram" if en_terms else ""
        _push(
            base_topic,
            "Esquema principal para fixar a anatomia/conceito central do card",
            f"{base_topic} esquema",
            q_en0,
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
        is_diff = bool(re.search(r"diferencial|prefere-se|vs\.?", _strip_html(verso, 500), flags=re.I))
        _push(
            f"{base_topic} vs {hl}" if is_diff else hl,
            "Ajuda a comparar visualmente o diferencial citado no card",
            f"{base_topic} {hl} esquema" if is_diff else f"{hl} esquema",
        )

    return ideas[:4]


def suggest_visual_search_ideas(
    frente: str,
    verso: str,
    user_query: str = "",
    lang: str = "auto",
    ai_call: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    """Usa a IA para identificar dúvidas visuais reais do card e gera buscas bilíngues desambiguadas."""
    f_txt = _strip_html(frente, 550)
    v_txt = _strip_html(verso, 700)
    uq = (user_query or "").strip()
    norm_lang = _normalize_search_lang(lang)
    lang_label = "INGLES" if norm_lang == "en" else "PORTUGUES DO BRASIL"
    auto_excl = _infer_auto_exclude_terms(frente, verso, uq)

    ai_ideas: list[dict[str, Any]] = []
    if ai_call is not None:
        if uq:
            prompt = (
                f"Você é um tutor médico especialista em busca de imagens didáticas para flashcards de Residência.\n"
                f"Transforme o pedido abaixo em 1 a 3 buscas precisas e SEM ambiguidade para Google Imagens ({lang_label} e INGLÊS).\n"
                f"Regras obrigatórias:\n"
                f"- label: título curto (2 a 5 palavras) em PORTUGUÊS.\n"
                f"- reason: 1 frase curta em PORTUGUÊS explicando o que a imagem esclarece.\n"
                f"- query_en: termo médico técnico exato em INGLÊS (3 a 7 palavras) com contexto anatômico desambiguador.\n"
                f"- query_pt: termo médico técnico em PORTUGUÊS (3 a 7 palavras) com contexto anatômico desambiguador.\n"
                f"- exclude_terms: lista de 0 a 5 termos que causam falsos positivos (ex.: se o pedido for cistojejunostomia em Y de Roux, excluir ['bariatric', 'gastric bypass', 'bariátrica', 'gastroplastia']).\n"
                f"- must_match_any: lista de 2 a 5 palavras-chave (EN/PT) que o título/legenda da imagem deveria mencionar.\n"
                f"- modality: um de surgical_diagram | anatomy | radiology | ecg | dermatology | histology | clinical_photo | flowchart.\n"
                f"- Retorne APENAS JSON válido:\n"
                f'{{"ideas": [{{"label": "...", "reason": "...", "query_en": "...", "query_pt": "...", "exclude_terms": [...], "must_match_any": [...], "modality": "..."}}]}}\n\n'
                f"PEDIDO: {uq}\n"
                f"CONTEXTO DO CARD: {f_txt[:260]} | {v_txt[:260]}\n"
            )
        else:
            prompt = (
                f"Você é um tutor médico revisando um flashcard SEM imagem (Residência Médica).\n"
                f"Analise o card e pense: quais conceitos, estruturas anatômicas, achados de exame, "
                f"técnicas cirúrgicas ou diferenciais citados nesse card mais provavelmente geram DÚVIDA "
                f"ou são difíceis de visualizar apenas lendo texto?\n\n"
                f"Retorne de 2 a 4 sugestões de busca em ordem de maior utilidade visual, com termos precisos em INGLÊS e {lang_label} "
                f"ideais para Google Imagens (inclua sempre o órgão/patologia para desambiguar; NUNCA gere rótulos genéricos como 'Detalhes', 'Resumo' ou 'Conduta').\n\n"
                f"Regras obrigatórias:\n"
                f"- label: título curto (2 a 5 palavras) em PORTUGUÊS para o chip na tela.\n"
                f"- reason: 1 frase curta em PORTUGUÊS explicando qual dúvida do card essa imagem resolve.\n"
                f"- query_en: busca médica técnica exata em INGLÊS (3 a 7 palavras, ex.: 'Roux-en-Y cystojejunostomy pancreatic pseudocyst diagram').\n"
                f"- query_pt: busca médica técnica exata em PORTUGUÊS (3 a 7 palavras, ex.: 'cistojejunostomia pseudocisto pancreático esquema').\n"
                f"- exclude_terms: lista de 0 a 5 termos que geram falsos positivos na web (ex.: ['bariatric', 'gastric bypass', 'bariátrica', 'gastroplastia'] quando Y de Roux NÃO for bariátrica).\n"
                f"- must_match_any: 2 a 5 termos obrigatórios de relevância (EN e PT).\n"
                f"- modality: um de surgical_diagram | anatomy | radiology | ecg | dermatology | histology | clinical_photo | flowchart.\n"
                f"- Evite repetir a mesma busca duas vezes.\n"
                f"- Retorne APENAS JSON válido:\n"
                f'{{"ideas": [{{"label": "...", "reason": "...", "query_en": "...", "query_pt": "...", "exclude_terms": [...], "must_match_any": [...], "modality": "..."}}]}}\n\n'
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
                    clean = _sanitize_visual_idea(entry, prefer_lang=norm_lang)
                    if clean:
                        if auto_excl:
                            merged_excl = _clean_term_list(list(clean.get("exclude_terms") or []) + auto_excl, max_items=6)
                            clean["exclude_terms"] = merged_excl
                        ai_ideas.append(clean)
        except Exception:
            ai_ideas = []

    # CRÍTICO: se a IA já retornou >= 1 sugestão válida, NUNCA completar com fallback regex burro
    # (isso causava chips lixo como "Detalhes esquema"!).
    source_list = ai_ideas if ai_ideas else _build_fallback_visual_ideas(frente, verso, lang=norm_lang)

    merged: list[dict[str, Any]] = []
    seen_q: set[str] = set()
    for item in source_list:
        key = _normalize_ascii(item["query"])
        if key and key not in seen_q:
            seen_q.add(key)
            merged.append(item)
        if len(merged) >= 4:
            break
    if not merged:
        default_q = "human anatomy diagram" if norm_lang in ("en", "auto") else "anatomia humana esquema"
        return [
            {
                "label": "Esquema anatômico",
                "reason": "Visualização geral do tema do card",
                "query": default_q,
                "query_en": "human anatomy diagram",
                "query_pt": "anatomia humana esquema",
                "exclude_terms": auto_excl,
                "must_match_any": [],
                "modality": "anatomy",
            }
        ]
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
    "detalhes", "detalhe", "atencao", "atenção", "alerta", "observacao",
    "observação", "dica", "dica de prova", "base teorica", "base teórica",
)

_TEMPLATE_NOISE_EXACT = {
    "detalhes", "detalhe", "caso", "caso clinico", "resumo", "atencao", "alerta",
    "pegadinha", "pegadinha de prova", "dica", "dica de prova", "observacao",
    "observacoes", "obs", "nota", "notas", "criterios", "criterio", "exames",
    "exame", "volume", "controle", "publico-alvo", "publico alvo", "periodicidade",
    "base teorica", "interpretacao", "vantagem", "vantagens", "desvantagem",
    "desvantagens", "esquema", "esquemas", "exemplo", "exemplos", "referencia",
    "referencias", "fonte", "fontes", "passo", "passos", "etapa", "etapas",
    "conduta", "tratamento", "diagnostico", "classificacao", "definicao",
    "fisiopatologia", "quadro clinico", "etiologia", "manejo", "particularidade",
    "particularidades", "indicacao", "indicacoes", "contraindicacao",
    "contraindicacoes", "complicacao", "complicacoes", "prognostico",
    "seguimento", "rastreamento", "prevencao", "mecanismo", "fisiologia",
    "anatomia", "cirurgia", "clinica", "medicina", "pergunta", "resposta",
    "frente", "verso", "importante", "lembrar", "objetivo", "conclusao",
    "sintomas", "sinais", "causas", "fatores de risco", "diferencial",
    "diagnostico diferencial", "detalhes esquema", "resumo esquema",
}

_GENERIC_REFINEMENT_WORDS = {
    "imagem", "imagens", "foto", "fotos", "figura", "figuras", "esquema", "esquemas",
    "diagrama", "diagramas", "desenho", "desenhos", "ilustracao", "ilustracoes",
    "ilustração", "ilustrações", "didatica", "didaticas", "didatico", "didaticos",
    "didática", "didáticas", "didático", "didáticos", "mais", "melhor", "melhores",
    "simples", "bonita", "bonitas", "clara", "claras", "visual", "visuais",
    "cirurgia", "cirurgias", "cirurgico", "cirurgica", "anatomia", "anatomico",
    "exame", "exames", "tabela", "fluxograma", "resumo", "colorido", "colorida",
    "detalhes", "detalhe", "caso", "conduta", "tratamento", "diagnostico",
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
    t = re.sub(r"^[^\wÀ-ÿ]+", "", str(text or "")).strip()
    t = re.sub(r"\s+", " ", t).strip(" :;-–—?!.,•▸►")
    for pref in _CARD_NOISE_PREFIXES:
        t = re.sub(rf"^{re.escape(pref)}\b[\s:;-]*", "", t, flags=re.IGNORECASE).strip()
    t = re.sub(r"\b(qual|quais|como|onde|quando|por que)\b.*$", "", t, flags=re.IGNORECASE).strip(" :;-–—?!.,")
    t = re.sub(r"^(?:n[ao]s?|em|um|uma|paciente\s+com)\s+", "", t, flags=re.IGNORECASE).strip(" :;-–—?!.,")
    return _truncate_at_word(t, max_len)


def _is_clean_topic_chip(text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "")).strip(" :;-–—?!.,•▸►")
    if not t or len(t) < 4 or len(t) > 48:
        return False
    words = t.split()
    if len(words) > 6:
        return False
    low = _normalize_ascii(t)
    if low in _CARD_NOISE_PREFIXES or low in _TEMPLATE_NOISE_EXACT:
        return False
    alpha_tokens = re.findall(r"[a-z]+", low)
    if not alpha_tokens or all(tok in _GENERIC_REFINEMENT_WORDS or tok in _TEMPLATE_NOISE_EXACT for tok in alpha_tokens):
        return False
    if any(low.startswith(p) for p in ("pegadinha", "conduta", "quando a resposta", "a logica", "por que ", "detalhe", "atencao", "alerta")):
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
    if clean_highlights and (f_word_count > 6 or len(f_topic) < 4 or not _is_clean_topic_chip(f_topic)):
        base_topic = clean_highlights[0]
    elif len(f_topic) >= 4 and len(f_topic.split()) <= 6 and _is_clean_topic_chip(f_topic):
        base_topic = f_topic
    elif clean_highlights:
        base_topic = clean_highlights[0]
    else:
        v_topic = _clean_phrase(_strip_html(verso, 120), 42)
        base_topic = v_topic if (len(v_topic) >= 4 and _is_clean_topic_chip(v_topic)) else (f_topic if _is_clean_topic_chip(f_topic) else "medicina")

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
    "freepik.com",
    "embarcados.com.br",
    "vitruvius.com.br",
    "coursebox.ai",
    "mercadolivre.com.br",
    "shopee.com.br",
    "aliexpress.com",
    "etsy.com",
    "brainly.com.br",
    "tiktok.com",
    "instagram.com",
    "facebook.com",
)

_TIER1_MEDICAL_DOMAINS = (
    "radiopaedia.org",
    "litfl.com",
    "dermnetnz.org",
    "ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov",
    "openi.nlm.nih.gov",
    "commons.wikimedia.org",
    "upload.wikimedia.org",
    "teachmeanatomy.info",
    "kenhub.com",
    "msdmanuals.com",
    "merckmanuals.com",
    "nejm.org",
    "bmj.com",
    "thelancet.com",
    "nature.com",
    "springer.com",
    "link.springer.com",
    "sciencedirect.com",
    "scielo.br",
    "uptodate.com",
    "amboss.com",
    "osmosis.org",
    "statpearls.com",
    "mayoclinic.org",
    "clevelandclinic.org",
    "hopkinsmedicine.org",
    "radiologyassistant.nl",
    "radiologykey.com",
    "thoracickey.com",
    "abdominalkey.com",
    "entokey.com",
    "musculoskeletalkey.com",
    "basicmedicalkey.com",
    "clinicalgate.com",
    "pathologyoutlines.com",
    "webpathology.com",
)

_TIER2_MEDICAL_DOMAINS = (
    "medscape.com",
    "emedicine.medscape.com",
    "sanarmed.com",
    "medway.com.br",
    "estrategiamed.com.br",
    "grupomedcof.com.br",
    "medcel.com.br",
    "wikipedia.org",
    "researchgate.net",
    "cbc.org.br",
    "sbp.com.br",
    "sbcp.org.br",
    "amb.org.br",
    "endoscopiaterapeutica.net",
    "semanticscholar.org",
    "mdpi.com",
    "frontiersin.org",
    "wiley.com",
    "onlinelibrary.wiley.com",
    "lww.com",
    "jama.jamanetwork.com",
    "jamanetwork.com",
    "surgicalcore.org",
    "sages.org",
)


def _domain_matches_list(host: str, domain_list: tuple[str, ...]) -> bool:
    h = (host or "").strip().lower()
    if not h:
        return False
    for dom in domain_list:
        if h == dom or h.endswith(f".{dom}"):
            return True
    return False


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
        if _domain_matches_list(host, _BLOCKED_IMAGE_DOMAINS):
            return True
    return False


def _normalize_search_lang(lang: str) -> str:
    l = (lang or "auto").strip().lower()
    if l in ("auto", "smart", "inteligente", "both", "bilingual", "en+pt"):
        return "auto"
    if l in ("en", "en-us", "en-gb", "english", "ingles"):
        return "en"
    return "pt-br"


def _lang_to_gl_hl(lang: str) -> tuple[str, str]:
    if _normalize_search_lang(lang) in ("en", "auto"):
        return "us", "en"
    return "br", "pt-br"


def _query_has_en_only_site(query: str) -> bool:
    low = (query or "").lower()
    return any(f"site:{dom}" in low for dom in _EN_ONLY_SITES)


def _apply_exclude_operators(query: str, exclude_terms: list[str] | None, *, lang_hint: str = "en") -> str:
    """Anexa operadores -termo na query enviada ao Google/Serper sem poluir o input visível."""
    base = re.sub(r"\s+", " ", (query or "")).strip()
    if not base or not exclude_terms:
        return base
    base_norm = _normalize_ascii(base)
    ops: list[str] = []
    seen: set[str] = set()
    for raw_t in exclude_terms:
        t = re.sub(r"[\"'`]+", "", str(raw_t or "")).strip()
        if not t or len(t) < 3:
            continue
        norm = _normalize_ascii(t)
        if not norm or norm in seen or norm in base_norm:
            continue
        # Evita colocar termos em PT numa query EN pura e vice-versa quando já há muitos
        has_pt_accent = any(ch in t.lower() for ch in "áàâãéêíóôõúç")
        if lang_hint == "en" and has_pt_accent:
            continue
        seen.add(norm)
        ops.append(f'-"{t}"' if " " in t else f"-{t}")
        if len(ops) >= 4:
            break
    if not ops:
        return base
    return f"{base} {' '.join(ops)}".strip()


def _item_matches_exclude_term(item: dict[str, Any], exclude_terms: list[str]) -> str:
    if not exclude_terms:
        return ""
    haystack = _normalize_ascii(
        f"{item.get('title') or ''} {item.get('caption') or ''} {item.get('page_url') or ''} {item.get('image_url') or ''}"
    )
    for raw_t in exclude_terms:
        t_norm = _normalize_ascii(raw_t)
        if len(t_norm) < 3:
            continue
        if " " in t_norm:
            if t_norm in haystack:
                return raw_t
        else:
            # Prefixo para pegar variações morfológicas (bariatric / bariatrica / bariatrico)
            stem = t_norm[:7] if len(t_norm) >= 8 else t_norm
            if re.search(rf"\b{re.escape(stem)}", haystack):
                return raw_t
    return ""


def rerank_and_filter_results(
    results: list[dict[str, Any]],
    *,
    query: str = "",
    exclude_terms: list[str] | None = None,
    must_match_any: list[str] | None = None,
    limit: int = 24,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Ranqueia por autoridade médica, relevância de título e filtra colisões/dimensões inválidas."""
    excl = list(exclude_terms or [])
    must = [_normalize_ascii(t) for t in (must_match_any or []) if len(_normalize_ascii(t)) >= 3]
    q_tokens = [
        tok
        for tok in re.findall(r"[a-z0-9]{4,}", _normalize_ascii(re.sub(r"\bsite:[^\s]+", "", query)))
        if tok not in _PT_STOPWORDS and tok not in _GENERIC_REFINEMENT_WORDS and tok not in {"diagram", "anatomy", "medical", "image"}
    ]

    kept: list[tuple[float, int, dict[str, Any]]] = []
    rejected: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for idx, raw_item in enumerate(results or []):
        item = dict(raw_item)
        img_url = str(item.get("image_url") or "").strip()
        if not img_url or img_url in seen_urls:
            continue
        seen_urls.add(img_url)

        page_url = str(item.get("page_url") or "")
        if _is_blocked_image_domain(img_url, page_url, str(item.get("source") or "")):
            continue

        w = int(item.get("width") or 0)
        h = int(item.get("height") or 0)
        if w > 0 and h > 0 and (w < 200 or h < 160):
            continue

        host = _short_domain(page_url or img_url)
        if _domain_matches_list(host, _TIER1_MEDICAL_DOMAINS):
            trust_tier = "high"
            score = 38.0
        elif _domain_matches_list(host, _TIER2_MEDICAL_DOMAINS):
            trust_tier = "medium"
            score = 18.0
        else:
            trust_tier = "standard"
            score = 0.0

        item["trust_tier"] = trust_tier

        # Penalidade para banners extremos
        if w > 0 and h > 0:
            ratio = w / float(h)
            if ratio > 3.5 or ratio < 0.28:
                score -= 22.0
            elif w >= 500 and h >= 350:
                score += 6.0

        # Preserva ligeiramente a ordem do ranking original do Google
        score += max(0.0, 12.0 - idx * 0.45)

        haystack = _normalize_ascii(f"{item.get('title') or ''} {item.get('caption') or ''} {page_url}")

        # Checagem de colisão semântica (ex.: bariátrica em card de pseudocisto pancreático)
        hit_excl = _item_matches_exclude_term(item, excl)
        if hit_excl:
            item["ai_verdict"] = "reject"
            item["ai_reason"] = f"Tema divergente detectado ({hit_excl})"
            item["relevance_score"] = round(score - 90.0, 1)
            rejected.append(item)
            continue

        # Bônus de relevância semântica no título/URL
        must_hits = 0
        for m in must:
            stem = m[:7] if len(m) >= 8 else m
            if stem and stem in haystack:
                must_hits += 1
        score += min(44.0, must_hits * 22.0)

        q_hits = sum(1 for tok in q_tokens if tok[:6] in haystack)
        score += min(24.0, q_hits * 8.0)

        item.setdefault("ai_verdict", "")
        item.setdefault("ai_reason", "")
        item["relevance_score"] = round(score, 1)
        kept.append((score, idx, item))

    kept.sort(key=lambda pair: (-pair[0], pair[1]))
    final_kept = [x[2] for x in kept[:limit]]
    return final_kept, rejected[:12]


_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _download_image_bytes(
    url: str,
    *,
    referer: str = "",
    timeout: float = 5.0,
    max_bytes: int = 8 * 1024 * 1024,
) -> tuple[bytes, str] | None:
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return None
    headers = {
        "User-Agent": _BROWSER_UA,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    if referer and referer.startswith(("http://", "https://")):
        try:
            p = urllib.parse.urlparse(referer)
            if p.scheme and p.netloc:
                headers["Referer"] = f"{p.scheme}://{p.netloc}/"
        except Exception:
            pass
    try:
        req = urllib.request.Request(u, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            ctype = (resp.headers.get("Content-Type") or "").lower().split(";")[0].strip()
    except Exception:
        return None

    if not raw or len(raw) > max_bytes:
        return None
    head = raw[:512].lstrip()
    if head.startswith((b"<!", b"<html", b"<HTML", b"<?xml", b"{")):
        if not (b"<svg" in head.lower() and ctype == "image/svg+xml"):
            return None
    _ext, mime = _detect_image_ext_and_mime(raw, u)
    if ctype.startswith("image/") and ctype != "image/svg+xml":
        mime = ctype
    if not mime.startswith("image/") or mime == "image/svg+xml":
        return None
    return raw, mime


def verify_results_with_vision(
    frente: str,
    verso: str,
    *,
    query: str,
    intent_label: str = "",
    intent_reason: str = "",
    candidates: list[dict[str, Any]],
    vision_call: Callable[[list[Any]], str] | None = None,
    max_candidates: int = 8,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Usa VLM (Gemini Flash Vision) para inspecionar os pixels dos top candidatos e rejeitar falsos positivos."""
    if not vision_call or not candidates:
        return candidates, [], False

    to_inspect = candidates[: max(1, min(int(max_candidates), 10))]
    rest = candidates[len(to_inspect) :]

    def _fetch_one(idx_item: tuple[int, dict[str, Any]]) -> tuple[int, bytes, str] | None:
        i, it = idx_item
        thumb = str(it.get("thumb_url") or it.get("image_url") or "").strip()
        if not thumb:
            return None
        res = _download_image_bytes(
            thumb,
            referer=str(it.get("page_url") or ""),
            timeout=3.5,
            max_bytes=1_500_000,
        )
        if not res and it.get("image_url") and it.get("image_url") != thumb:
            res = _download_image_bytes(
                str(it.get("image_url")),
                referer=str(it.get("page_url") or ""),
                timeout=3.5,
                max_bytes=1_500_000,
            )
        if not res:
            return None
        return (i, res[0], res[1])

    downloaded: list[tuple[int, bytes, str]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(to_inspect))) as pool:
        for res in pool.map(_fetch_one, list(enumerate(to_inspect, start=1))):
            if res is not None:
                downloaded.append(res)

    if not downloaded:
        return candidates, [], False

    f_txt = _strip_html(frente, 320)
    v_txt = _strip_html(verso, 420)
    target_desc = intent_label or query
    reason_line = f"Objetivo visual: {intent_reason}\n" if intent_reason else ""

    intro = (
        "Você é um revisor médico rigoroso validando imagens para um flashcard de Residência Médica.\n"
        "Inspecione CADA imagem numerada abaixo (pixels reais, não apenas o título!) e julgue se ela corresponde "
        "clinicamente ao conceito pedido.\n\n"
        f"CONCEITO PEDIDO: {target_desc} (busca: {query})\n"
        f"{reason_line}"
        f"FRENTE DO CARD: {f_txt}\n"
        f"VERSO DO CARD: {v_txt}\n\n"
        "Regras estritas de veredito:\n"
        "- 'exact': mostra EXATAMENTE a estrutura, técnica cirúrgica, exame ou achado pedido, de forma legível e clinicamente correta.\n"
        "- 'related': está no mesmo órgão/doença e ajuda didaticamente como contexto, mas não mostra o detalhe principal.\n"
        "- 'reject': tema/cirurgia ERRADA (ex.: cirurgia bariátrica quando o card é pseudocisto pancreático!), "
        "imagem não-médica, marca d'água pesada, texto ilegível ou banner promocional.\n\n"
        "Retorne APENAS JSON válido no formato:\n"
        '{"evaluations": [{"index": 1, "verdict": "exact|related|reject", "reason": "motivo curto em PT-BR (max 65 chars)"}]}'
    )

    parts: list[Any] = [intro]
    for idx, raw_bytes, mime in downloaded:
        it = to_inspect[idx - 1]
        title = str(it.get("title") or "")[:80]
        src = str(it.get("source") or "")[:50]
        parts.append(f"\n[Imagem #{idx}] Título: {title} | Fonte: {src}")
        parts.append({"mime_type": mime, "data": raw_bytes})

    try:
        raw_out = vision_call(parts) or ""
        m = re.search(r"\{[\s\S]*\}", raw_out)
        if not m:
            return candidates, [], False
        parsed = json.loads(m.group(0))
        evals = parsed.get("evaluations") or parsed.get("results") or []
    except Exception:
        return candidates, [], False

    eval_map: dict[int, tuple[str, str]] = {}
    for ev in evals:
        if not isinstance(ev, dict):
            continue
        try:
            idx = int(ev.get("index"))
        except Exception:
            continue
        verdict = str(ev.get("verdict") or "").strip().lower()
        if verdict not in ("exact", "related", "reject"):
            continue
        reason = _truncate_at_word(str(ev.get("reason") or ""), 75)
        eval_map[idx] = (verdict, reason)

    if not eval_map:
        return candidates, [], False

    exact_list: list[dict[str, Any]] = []
    related_list: list[dict[str, Any]] = []
    unverified_list: list[dict[str, Any]] = []
    rejected_list: list[dict[str, Any]] = []

    for idx, orig in enumerate(to_inspect, start=1):
        it = dict(orig)
        if idx in eval_map:
            v, r = eval_map[idx]
            it["ai_verdict"] = v
            it["ai_reason"] = r
            if v == "exact":
                exact_list.append(it)
            elif v == "related":
                related_list.append(it)
            else:
                rejected_list.append(it)
        else:
            unverified_list.append(it)

    ordered = exact_list + related_list + unverified_list + [dict(x) for x in rest]
    return ordered, rejected_list, True


def search_medical_images(
    frente: str,
    verso: str,
    query: str = "",
    ai_call: Callable[[str], str] | None = None,
    limit: int = 24,
    lang: str = "auto",
    source: str = "auto",
    verify: bool = False,
    vision_call: Callable[[list[Any]], str] | None = None,
    exclude_terms: list[str] | None = None,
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
    auto_excl_card = _infer_auto_exclude_terms(frente, verso, manual_q)
    extra_excl = _clean_term_list(exclude_terms or [], max_items=6)

    ideas_cache: dict[str, list[dict[str, Any]]] = {}

    def _get_ideas(target_lang: str, *, allow_ai: bool = True, for_manual: str = "") -> list[dict[str, Any]]:
        key = f"{target_lang}:{int(allow_ai)}:{for_manual}"
        if key in ideas_cache:
            return ideas_cache[key]
        if allow_ai and ai_call is not None:
            site_ops = re.findall(r"\bsite:[^\s]+", for_manual, flags=re.IGNORECASE)
            clean_manual = re.sub(r"\bsite:[^\s]+", "", for_manual, flags=re.IGNORECASE).strip()
            ideas = suggest_visual_search_ideas(frente, verso, user_query=clean_manual, lang=target_lang, ai_call=ai_call)
            if site_ops and ideas:
                ops_str = " ".join(site_ops)
                first = dict(ideas[0])
                first["query"] = f"{first['query']} {ops_str}".strip()
                if first.get("query_en"):
                    first["query_en"] = f"{first['query_en']} {ops_str}".strip()
                ideas = [first] + ideas[1:]
            ideas_cache[key] = ideas
        else:
            ideas_cache[key] = _build_fallback_visual_ideas(frente, verso, lang=target_lang)
        return ideas_cache[key]

    active_suggestions: list[dict[str, Any]] = []
    active_idea: dict[str, Any] = {}

    def _resolve_plan() -> tuple[str, str, list[str], list[str], list[str]]:
        """Retorna (query_primary, query_secondary_pt, queries_list, exclude_list, must_match_list)."""
        nonlocal active_suggestions, active_idea
        has_en_site = _query_has_en_only_site(manual_q)

        # Caso 1: busca explícita em EN
        if norm_lang == "en":
            if manual_q and not _looks_like_portuguese_or_sentence(manual_q):
                en_ideas = [{"label": _truncate_at_word(manual_q, 36), "reason": "", "query": manual_q, "query_en": manual_q, "query_pt": "", "exclude_terms": auto_excl_card, "must_match_any": [], "modality": "anatomy"}]
                active_suggestions = en_ideas
                active_idea = en_ideas[0]
                return manual_q, "", [manual_q], _clean_term_list(extra_excl + auto_excl_card), []
            en_ideas = _get_ideas("en", allow_ai=True, for_manual=manual_q)
            active_suggestions = en_ideas[:4]
            active_idea = en_ideas[0] if en_ideas else {}
            en_qs = [x["query"] for x in en_ideas if x.get("query")]
            if manual_q and ("site:" in manual_q.lower() and not _looks_like_portuguese_or_sentence(re.sub(r"\bsite:[^\s]+", "", manual_q))):
                q_list = [manual_q] + [c for c in en_qs if _normalize_ascii(c) != _normalize_ascii(manual_q)][:4]
                return manual_q, "", q_list, _clean_term_list(extra_excl + auto_excl_card + list(active_idea.get("exclude_terms") or [])), list(active_idea.get("must_match_any") or [])
            primary = en_qs[0] if en_qs else "medical diagram"
            excl = _clean_term_list(extra_excl + auto_excl_card + list(active_idea.get("exclude_terms") or []))
            return primary, "", en_qs[:5] or [primary], excl, list(active_idea.get("must_match_any") or [])

        # Caso 2: busca explícita em PT-BR
        if norm_lang == "pt-br":
            if manual_q:
                if _is_generic_refinement(manual_q):
                    combined = f"{base_topic} {manual_q}".strip()
                    active_suggestions = _get_ideas("pt-br", allow_ai=False)[:4]
                    return combined, "", [combined] + [c for c in topic_chips if _normalize_ascii(c) != _normalize_ascii(combined)][:4], _clean_term_list(extra_excl + auto_excl_card), []
                active_suggestions = _get_ideas("pt-br", allow_ai=False)[:4]
                q_list = [manual_q] + [x["query"] for x in active_suggestions if _normalize_ascii(x["query"]) != _normalize_ascii(manual_q)][:4]
                return manual_q, "", q_list, _clean_term_list(extra_excl + auto_excl_card), []
            pt_ideas = _get_ideas("pt-br", allow_ai=True)
            active_suggestions = pt_ideas[:4]
            active_idea = pt_ideas[0] if pt_ideas else {}
            pt_qs = [x["query"] for x in pt_ideas if x.get("query")]
            primary = pt_qs[0] if pt_qs else topic_chips[0]
            excl = _clean_term_list(extra_excl + auto_excl_card + list(active_idea.get("exclude_terms") or []))
            return primary, "", pt_qs[:5] if pt_qs else topic_chips, excl, list(active_idea.get("must_match_any") or [])

        # Caso 3: Modo "auto" (Inteligente bilíngue: EN técnico principal + PT desambiguado em paralelo)
        if manual_q:
            if _is_generic_refinement(manual_q):
                combined = f"{base_topic} {manual_q}".strip()
                ideas = _get_ideas("auto", allow_ai=True, for_manual=combined)
            elif has_en_site and _looks_like_portuguese_or_sentence(re.sub(r"\bsite:[^\s]+", "", manual_q)):
                # Usuário clicou em Radiopaedia/LITFL/DermNet/NIH com query em PT -> traduz automaticamente para EN!
                ideas = _get_ideas("en", allow_ai=True, for_manual=manual_q)
            elif _looks_like_portuguese_or_sentence(manual_q) and ai_call is not None:
                # Usuário digitou em português no modo Auto -> IA gera query_en técnica + exclusões e buscamos EN + PT!
                ideas = _get_ideas("auto", allow_ai=True, for_manual=manual_q)
            else:
                # Query manual limpa em inglês
                excl = _clean_term_list(extra_excl + auto_excl_card)
                active_suggestions = _get_ideas("auto", allow_ai=False)[:4]
                return manual_q, "", [manual_q], excl, []

            active_suggestions = ideas[:4]
            active_idea = ideas[0] if ideas else {}
            q_en = str(active_idea.get("query_en") or active_idea.get("query") or manual_q).strip()
            q_pt = "" if has_en_site else str(active_idea.get("query_pt") or (manual_q if _looks_like_portuguese_or_sentence(manual_q) else "")).strip()
            if _normalize_ascii(q_pt) == _normalize_ascii(q_en):
                q_pt = ""
            excl = _clean_term_list(extra_excl + auto_excl_card + list(active_idea.get("exclude_terms") or []))
            q_list = [x["query"] for x in ideas if x.get("query")][:5] or [q_en]
            return q_en, q_pt, q_list, excl, list(active_idea.get("must_match_any") or [])

        # Auto sem query manual -> IA gera sugestões bilíngues ricas
        ideas = _get_ideas("auto", allow_ai=True)
        active_suggestions = ideas[:4]
        active_idea = ideas[0] if ideas else {}
        q_en = str(active_idea.get("query_en") or active_idea.get("query") or "medical diagram").strip()
        q_pt = str(active_idea.get("query_pt") or "").strip()
        if _normalize_ascii(q_pt) == _normalize_ascii(q_en):
            q_pt = ""
        # Modalidades onde PT quase só traz ruído (ECG, Radiologia, Dermato, Histologia): foca 100% EN técnico
        if str(active_idea.get("modality") or "") in ("radiology", "ecg", "dermatology", "histology"):
            q_pt = ""
        excl = _clean_term_list(extra_excl + auto_excl_card + list(active_idea.get("exclude_terms") or []))
        q_list = [x["query"] for x in ideas if x.get("query")][:5] or [q_en]
        return q_en, q_pt, q_list, excl, list(active_idea.get("must_match_any") or [])

    def _finalize_payload(
        queries: list[str],
        query_used: str,
        raw_results: list[dict[str, Any]],
        provider_used: str,
        *,
        excl: list[str],
        must_match: list[str],
        effective_lang_used: str,
    ) -> dict[str, Any]:
        ranked, rejected_semantic = rerank_and_filter_results(
            raw_results,
            query=query_used,
            exclude_terms=excl,
            must_match_any=must_match,
            limit=effective_limit,
        )
        ai_verified = False
        rejected_vlm: list[dict[str, Any]] = []
        if verify and vision_call is not None and ranked:
            ranked, rejected_vlm, ai_verified = verify_results_with_vision(
                frente,
                verso,
                query=query_used,
                intent_label=str(active_idea.get("label") or ""),
                intent_reason=str(active_idea.get("reason") or ""),
                candidates=ranked,
                vision_call=vision_call,
                max_candidates=8,
            )

        all_rejected = (rejected_vlm + rejected_semantic)[:12]
        suggs = active_suggestions if active_suggestions else _get_ideas("en", allow_ai=False)[:4]
        return {
            "queries": queries,
            "suggestions": suggs,
            "query_used": query_used,
            "results": ranked[:effective_limit],
            "rejected_results": all_rejected,
            "ai_verified": ai_verified,
            "exclude_terms_used": excl,
            "lang_used": effective_lang_used,
            "provider_used": provider_used,
            "configured_providers": configured_providers,
            "google_configured": google_any_configured,
        }

    def _run_free_medical(excl: list[str], must_match: list[str]) -> dict[str, Any]:
        en_ideas = _get_ideas("en", allow_ai=True, for_manual=manual_q)
        nonlocal active_suggestions, active_idea
        if not active_suggestions:
            active_suggestions = en_ideas[:4]
        if not active_idea and en_ideas:
            active_idea = en_ideas[0]
        queries = [x["query"] for x in en_ideas if x.get("query")]
        clean_primary = re.sub(r"\bsite:[^\s]+", "", queries[0] if queries else "medical diagram", flags=re.IGNORECASE).strip() or "medical diagram"
        clean_secondary = re.sub(r"\bsite:[^\s]+", "", queries[1] if len(queries) > 1 else "", flags=re.IGNORECASE).strip()
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_wm1 = pool.submit(_search_wikimedia_relaxed, clean_primary, 12)
            f_nih1 = pool.submit(search_openi_nih, clean_primary, 10)
            f_wm2 = pool.submit(_search_wikimedia_relaxed, clean_secondary, 8) if clean_secondary else None
            wm1 = f_wm1.result()
            nih1 = f_nih1.result()
            wm2 = f_wm2.result() if f_wm2 else []

        interleaved: list[dict[str, Any]] = []
        max_len = max(len(wm1), len(nih1))
        for i in range(max_len):
            if i < len(wm1):
                interleaved.append(wm1[i])
            if i < len(nih1):
                interleaved.append(nih1[i])
        interleaved.extend(wm2)

        return _finalize_payload(
            queries,
            clean_primary,
            interleaved,
            "Open-i / NIH + Wikimedia",
            excl=excl,
            must_match=must_match,
            effective_lang_used="en",
        )

    q_primary, q_secondary_pt, queries, excl_list, must_match_list = _resolve_plan()

    if norm_source == "medical":
        return _run_free_medical(excl_list, must_match_list)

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

    primary_lang_for_api = "pt-br" if norm_lang == "pt-br" else "en"
    outbound_primary = _apply_exclude_operators(q_primary, excl_list, lang_hint=primary_lang_for_api)
    outbound_secondary_pt = (
        _apply_exclude_operators(q_secondary_pt, excl_list, lang_hint="pt-br")
        if (norm_lang == "auto" and q_secondary_pt and not _query_has_en_only_site(q_primary))
        else ""
    )

    def _run_provider(prov: str, q_main: str, q_sec_pt: str) -> tuple[list[dict[str, Any]], str]:
        if prov == "serper" and serper_configured:
            if q_sec_pt:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    f1 = pool.submit(search_serper_images, q_main, max(16, effective_limit), "en")
                    f2 = pool.submit(search_serper_images, q_sec_pt, 8, "pt-br")
                    r1, r2 = f1.result(), f2.result()
                return (r1 + r2), "Google Imagens (Serper)"
            return search_serper_images(q_main, limit=effective_limit, lang=primary_lang_for_api), "Google Imagens (Serper)"

        if prov == "serpapi" and serpapi_configured:
            if q_sec_pt:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    f1 = pool.submit(search_serpapi_images, q_main, max(16, effective_limit), "en")
                    f2 = pool.submit(search_serpapi_images, q_sec_pt, 8, "pt-br")
                    r1, r2 = f1.result(), f2.result()
                return (r1 + r2), "Google Imagens (SerpApi)"
            return search_serpapi_images(q_main, limit=effective_limit, lang=primary_lang_for_api), "Google Imagens (SerpApi)"

        if prov == "google_cse" and google_cse_configured:
            return search_google_images(q_main, limit=min(effective_limit, 10)), "Google Imagens (CSE legado)"

        if prov == "brave" and brave_configured:
            # Brave não lida bem com muitos operadores -termo; usa query limpa
            return search_brave_images(q_primary, limit=effective_limit, lang=primary_lang_for_api), "Brave Imagens"

        return [], ""

    for prov in provider_order:
        raw_res, prov_label = _run_provider(prov, outbound_primary, outbound_secondary_pt)
        if raw_res:
            return _finalize_payload(
                queries,
                q_primary,
                raw_res,
                prov_label,
                excl=excl_list,
                must_match=must_match_list,
                effective_lang_used="en+pt" if outbound_secondary_pt else primary_lang_for_api,
            )

    return _run_free_medical(excl_list, must_match_list)


def mirror_image_to_supabase_detailed(
    image_url: str,
    *,
    fallback_url: str = "",
    referer: str = "",
) -> tuple[str, bool, str]:
    """Baixa imagem externa com headers realistas e espelha no Supabase. Retorna (final_url, mirrored, warning)."""
    url = (image_url or "").strip()
    if not url.startswith(("http://", "https://")):
        return url, False, ""

    supabase_url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    supabase_key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or "").strip()
    if not supabase_url or not supabase_key:
        return url, False, ""

    # Se já está no nosso bucket Supabase, não precisa re-subir
    if url.startswith(f"{supabase_url}/storage/v1/object/public/"):
        return url, True, ""

    downloaded = _download_image_bytes(url, referer=referer or url, timeout=12.0)
    used_fallback = False
    if downloaded is None and fallback_url and fallback_url.strip() != url:
        downloaded = _download_image_bytes(fallback_url.strip(), referer=referer or url, timeout=12.0)
        used_fallback = downloaded is not None

    if downloaded is None:
        return url, False, "Site original bloqueou o download (hotlink/403). Usando URL direta (pode falhar no Anki)."

    raw_bytes, final_mime = downloaded
    ext, detected_mime = _detect_image_ext_and_mime(raw_bytes, url)
    final_mime = detected_mime or final_mime or "image/jpeg"
    if ext == "svg":
        return url, False, "SVG não espelhado automaticamente."

    pub_url = _upload_bytes_to_supabase_dedup(raw_bytes, f"med.{ext}")
    if pub_url:
        warn = "Imagem espelhada via miniatura (original bloqueado pelo site)." if used_fallback else ""
        return pub_url, True, warn
    return url, False, "Falha ao enviar para o storage. Usando URL externa."


def mirror_image_to_supabase(image_url: str) -> str:
    final_url, _mirrored, _warn = mirror_image_to_supabase_detailed(image_url)
    return final_url


def import_image_from_url(image_url: str) -> dict[str, Any]:
    """Baixa uma imagem de URL colada pelo usuário, valida os bytes reais e hospeda no Supabase."""
    url = (image_url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("Informe uma URL http:// ou https:// válida.")

    downloaded = _download_image_bytes(url, referer=url, timeout=15.0)
    if downloaded is None:
        raise ValueError("Não foi possível baixar uma imagem válida desta URL (site bloqueou ou o link não aponta diretamente para uma imagem).")

    raw_bytes, mime = downloaded
    ext, det_mime = _detect_image_ext_and_mime(raw_bytes, url)
    pub_url = _upload_bytes_to_supabase_dedup(raw_bytes, f"url_{uuid.uuid4().hex[:8]}.{ext}")
    if not pub_url:
        # Se Supabase não configurado em dev local, retorna a própria URL validada
        supabase_url = (os.getenv("SUPABASE_URL") or "").strip()
        if supabase_url:
            raise ValueError("Imagem baixada, mas falhou ao salvar no Supabase Storage.")
        return {"url": url, "mirrored": False, "mime": det_mime or mime, "bytes": len(raw_bytes)}

    return {"url": pub_url, "mirrored": True, "mime": det_mime or mime, "bytes": len(raw_bytes)}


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
    thumb_url: str = "",
    page_url: str = "",
) -> dict[str, Any]:
    final_url, mirrored, mirror_warning = mirror_image_to_supabase_detailed(
        image_url,
        fallback_url=thumb_url,
        referer=page_url,
    )
    block = _build_media_block(final_url, caption)
    mode = (placement or "auto").strip().lower()

    def _res(f_out: str, v_out: str, placed_by: str) -> dict[str, Any]:
        return {
            "frente": f_out,
            "verso": v_out,
            "image_url": final_url,
            "placed_by": placed_by,
            "mirrored": mirrored,
            "mirror_warning": mirror_warning,
        }

    if mode == "front":
        return _res(f"{frente}\n{block}".strip(), verso, "front")
    if mode == "back_top":
        return _res(frente, f"{block}\n{verso}".strip(), "back_top")
    if mode == "back_bottom":
        return _res(frente, f"{verso}\n{block}".strip(), "back_bottom")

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
                    return _res(nf.replace(_IMG_PLACEHOLDER, block, 1), nv.replace(_IMG_PLACEHOLDER, ""), "ai")
                if _IMG_PLACEHOLDER in nv:
                    return _res(nf.replace(_IMG_PLACEHOLDER, ""), nv.replace(_IMG_PLACEHOLDER, block, 1), "ai")
        except Exception:
            pass

    return _res(frente, f"{verso}\n{block}".strip(), "back_bottom")


def triage_batch_cards_for_images(
    cards: list[dict[str, Any]],
    ai_call: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    """Triagem em lote (1 chamada IA) para produção em escala: decide quais cards ganham com imagem e já gera queries."""
    clean_cards: list[dict[str, Any]] = []
    for idx, c in enumerate((cards or [])[:25]):
        cid = str(c.get("id") or f"card_{idx}")
        frente = str(c.get("frente") or "")
        verso = str(c.get("verso") or "")
        has_img = bool(re.search(r"<img\b", f"{frente} {verso}", flags=re.I))
        clean_cards.append(
            {
                "id": cid,
                "frente": frente,
                "verso": verso,
                "frente_txt": _strip_html(frente, 220),
                "verso_txt": _strip_html(verso, 280),
                "has_image": has_img,
            }
        )
    if not clean_cards:
        return []

    ai_map: dict[str, dict[str, Any]] = {}
    if ai_call is not None:
        lines = []
        for idx, c in enumerate(clean_cards, start=1):
            lines.append(
                f"[{idx}] id={c['id']} | FRENTE: {c['frente_txt']} | VERSO: {c['verso_txt']}"
            )
        prompt = (
            "Você é um tutor de Residência Médica triando um LOTE de flashcards para ilustração visual em escala.\n"
            "Para cada card abaixo, decida o ganho didático REAL de adicionar uma imagem:\n"
            "- 'high': anatomia, técnica cirúrgica, exame de imagem (RX/TC/RM/USG), ECG, lesão dermatológica, sinal clínico ou classificação visual.\n"
            "- 'medium': fisiopatologia, mecanismo ou algoritmo onde um diagrama ajuda mas não é indispensável.\n"
            "- 'low': decoreba pura de dose, lei/SUS, número, lista textual simples (imagem só poluiria o card).\n\n"
            "Para cada card, devolva também a melhor busca médica bilíngue desambiguada e termos de exclusão de falsos positivos.\n"
            "Retorne APENAS JSON válido:\n"
            '{"items": [{"id": "...", "needs_image": "high|medium|low", "reason": "frase curta PT-BR", '
            '"label": "2-5 palavras PT-BR", "query_en": "3-7 palavras EN técnicas", "query_pt": "3-7 palavras PT", '
            '"exclude_terms": [...], "modality": "surgical_diagram|anatomy|radiology|ecg|dermatology|histology|clinical_photo|flowchart"}]}\n\n'
            + "\n".join(lines)
        )
        try:
            raw = ai_call(prompt) or ""
            m = re.search(r"\{[\s\S]*\}", raw)
            if m:
                parsed = json.loads(m.group(0))
                for entry in (parsed.get("items") or []):
                    if not isinstance(entry, dict):
                        continue
                    eid = str(entry.get("id") or "").strip()
                    if not eid:
                        continue
                    needs = str(entry.get("needs_image") or "medium").strip().lower()
                    if needs not in ("high", "medium", "low"):
                        needs = "medium"
                    idea = _sanitize_visual_idea(entry, prefer_lang="auto")
                    ai_map[eid] = {
                        "needs_image": needs,
                        "reason": _truncate_at_word(str(entry.get("reason") or (idea or {}).get("reason") or ""), 110),
                        "label": (idea or {}).get("label") or "",
                        "query_en": (idea or {}).get("query_en") or (idea or {}).get("query") or "",
                        "query_pt": (idea or {}).get("query_pt") or "",
                        "exclude_terms": (idea or {}).get("exclude_terms") or [],
                        "must_match_any": (idea or {}).get("must_match_any") or [],
                        "modality": (idea or {}).get("modality") or "anatomy",
                    }
        except Exception:
            ai_map = {}

    out: list[dict[str, Any]] = []
    for c in clean_cards:
        cid = c["id"]
        auto_excl = _infer_auto_exclude_terms(c["frente"], c["verso"])
        if cid in ai_map:
            info = dict(ai_map[cid])
            info["exclude_terms"] = _clean_term_list(list(info.get("exclude_terms") or []) + auto_excl, max_items=6)
        else:
            full_txt = f"{c['frente_txt']} {c['verso_txt']}"
            has_cue = bool(_VISUAL_CUE_RE.search(full_txt))
            fb = _build_fallback_visual_ideas(c["frente"], c["verso"], lang="auto")
            first = fb[0] if fb else {}
            info = {
                "needs_image": "high" if has_cue else "low",
                "reason": "Conceito com forte apelo visual (anatomia/exame/cirurgia)" if has_cue else "Card predominantemente textual",
                "label": str(first.get("label") or _truncate_at_word(c["frente_txt"], 34)),
                "query_en": str(first.get("query_en") or first.get("query") or ""),
                "query_pt": str(first.get("query_pt") or first.get("query") or ""),
                "exclude_terms": auto_excl,
                "must_match_any": list(first.get("must_match_any") or []),
                "modality": str(first.get("modality") or "anatomy"),
            }
        out.append(
            {
                "id": cid,
                "has_image": c["has_image"],
                **info,
            }
        )

    priority = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda x: (1 if x["has_image"] else 0, priority.get(x["needs_image"], 1)))
    return out


def extract_seed_library_from_cards(cards: list[dict[str, Any]], max_items: int = 120) -> list[dict[str, Any]]:
    """Extrai imagens HTTPS já usadas nos cards do usuário para popular inicialmente o Meu Acervo Visual."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for card in reversed(cards or []):
        if not isinstance(card, dict):
            continue
        frente = str(card.get("frente") or "")
        verso = str(card.get("verso") or "")
        combined = f"{frente}\n{verso}"
        if "<img" not in combined.lower():
            continue
        topic, _ = _extract_card_topic_chips(frente, verso)
        raw_tags = card.get("tags")
        tags: list[str] = []
        if isinstance(raw_tags, list):
            tags = [str(t).strip() for t in raw_tags if str(t).strip()][:5]
        elif isinstance(raw_tags, str) and raw_tags.strip():
            tags = [t.strip() for t in re.split(r"[\s,;]+", raw_tags) if t.strip()][:5]

        for m in _IMG_SRC_RE.finditer(combined):
            src = _extract_img_src_from_match(m)
            if not src.startswith("https://") or src in seen:
                continue
            seen.add(src)
            alt_m = re.search(r'\balt\s*=\s*"([^"]+)"', m.group(0), flags=re.I)
            alt = html.unescape(alt_m.group(1)).strip() if alt_m else ""
            title = alt if (alt and alt.lower() not in ("imagem médica do flashcard", "imagem do flashcard")) else topic
            out.append(
                {
                    "id": f"seed_{uuid.uuid5(uuid.NAMESPACE_URL, src).hex[:10]}",
                    "image_url": src,
                    "thumb_url": src,
                    "title": _truncate_at_word(title or "Imagem do acervo", 90),
                    "caption": _truncate_at_word(alt or title or "", 140),
                    "source": "Meu Acervo",
                    "tags": tags,
                    "card_topic": _truncate_at_word(topic, 70),
                    "uses": 1,
                }
            )
            if len(out) >= max_items:
                return out
    return out


def filter_and_rank_library_items(
    items: list[dict[str, Any]],
    *,
    query: str = "",
    frente: str = "",
    verso: str = "",
    limit: int = 40,
) -> list[dict[str, Any]]:
    """Filtra e ranqueia itens do Meu Acervo Visual por busca manual e/ou relevância com o card atual."""
    q_norm = _normalize_ascii(query)
    q_tokens = [t for t in re.findall(r"[a-z0-9]{2,}", q_norm) if t not in _PT_STOPWORDS]
    ctx_norm = _normalize_ascii(f"{_strip_html(frente, 260)} {_strip_html(verso, 320)}")
    ctx_tokens = [
        t
        for t in re.findall(r"[a-z0-9]{4,}", ctx_norm)
        if t not in _PT_STOPWORDS and t not in _GENERIC_REFINEMENT_WORDS and t not in _TEMPLATE_NOISE_EXACT
    ][:12]

    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, it in enumerate(items or []):
        if not isinstance(it, dict) or not str(it.get("image_url") or "").startswith(("http://", "https://")):
            continue
        hay = _normalize_ascii(
            f"{it.get('title') or ''} {it.get('caption') or ''} {it.get('card_topic') or ''} {' '.join(it.get('tags') or [])}"
        )
        if q_tokens:
            if not all(tok in hay for tok in q_tokens):
                # Permite match parcial se acertar >= metade dos termos
                hits = sum(1 for tok in q_tokens if tok in hay)
                if hits == 0 or (len(q_tokens) >= 2 and hits < (len(q_tokens) + 1) // 2):
                    continue
                score = hits * 15.0
            else:
                score = 40.0 + len(q_tokens) * 10.0
        else:
            score = 0.0

        ctx_hits = sum(1 for tok in ctx_tokens if tok[:6] in hay)
        score += min(36.0, ctx_hits * 12.0)
        score += min(10.0, float(it.get("uses") or 1) * 1.5)
        item_copy = dict(it)
        item_copy["context_match"] = ctx_hits > 0
        scored.append((score, idx, item_copy))

    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [x[2] for x in scored[:limit]]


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
