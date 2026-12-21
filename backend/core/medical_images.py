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


def _http_get_json(url: str, timeout: int = 12) -> Any:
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
        data = _http_get_json(url, timeout=12)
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
        data = _http_get_json(url, timeout=12)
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


def suggest_medical_queries(
    frente: str,
    verso: str,
    ai_call: Callable[[str], str] | None = None,
) -> list[str]:
    f_txt = _strip_html(frente, 500)
    v_txt = _strip_html(verso, 700)
    if ai_call is not None:
        prompt = (
            "Você é um assistente de medicina. Leia o flashcard abaixo e retorne APENAS um JSON válido "
            'no formato {"queries": ["termo 1", "termo 2", "termo 3"]} com 2 a 3 termos curtos em INGLÊS '
            "(2 a 5 palavras cada) ideais para buscar imagens médicas reais (diagramas anatômicos/cirúrgicos, "
            "radiografias, ECG, dermatologia ou endoscopia) no Wikimedia Commons e no PubMed Open-i.\n\n"
            f"FRENTE: {f_txt}\nVERSO: {v_txt}\n"
        )
        try:
            raw = ai_call(prompt) or ""
            m = re.search(r"\{[\s\S]*\}", raw)
            if m:
                parsed = json.loads(m.group(0))
                qs = [str(x).strip() for x in (parsed.get("queries") or []) if str(x).strip()]
                if qs:
                    return qs[:3]
        except Exception:
            pass

    # Fallback simples sem IA
    words = [w for w in re.findall(r"[A-Za-zÀ-ÿ0-9-]{4,}", f"{f_txt} {v_txt}")][:5]
    return [" ".join(words)] if words else ["human anatomy diagram"]


def search_medical_images(
    frente: str,
    verso: str,
    query: str = "",
    ai_call: Callable[[str], str] | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    manual_q = (query or "").strip()
    queries = [manual_q] if manual_q else suggest_medical_queries(frente, verso, ai_call=ai_call)
    primary_q = queries[0] if queries else "medical diagram"
    secondary_q = queries[1] if len(queries) > 1 else primary_q

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_wm1 = pool.submit(search_wikimedia_commons, primary_q, 5)
        f_nih = pool.submit(search_openi_nih, primary_q, 5)
        f_wm2 = pool.submit(search_wikimedia_commons, secondary_q, 3) if secondary_q != primary_q else None

        wm1 = f_wm1.result()
        nih = f_nih.result()
        wm2 = f_wm2.result() if f_wm2 else []

    seen: set[str] = set()
    merged: list[dict[str, Any]] = []
    # Intercala Wikimedia e NIH para dar variedade (diagramas + exames reais)
    buckets = [wm1, nih, wm2]
    max_len = max((len(b) for b in buckets), default=0)
    for i in range(max_len):
        for b in buckets:
            if i < len(b):
                item = b[i]
                key = item.get("image_url") or item.get("id")
                if key and key not in seen:
                    seen.add(key)
                    merged.append(item)
                    if len(merged) >= limit:
                        break
        if len(merged) >= limit:
            break

    return {
        "queries": queries,
        "query_used": primary_q,
        "results": merged,
    }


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
