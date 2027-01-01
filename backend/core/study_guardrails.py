"""Guardrails determinísticos do Flashcard V4: integridade clínica, critérios verticais e densidade."""
from __future__ import annotations

import re
from typing import Any

from backend.core.text_tools import html_to_text

_DIV_TOKEN_RE = re.compile(r"<div\b[^>]*>|</div>", re.IGNORECASE)
_ANY_TAG_RE = re.compile(r"<[^>]+>")
_LEADING_LIST_INDEX_RE = re.compile(r"(?m)^\s*\d+[.)]\s+")
_BP_PAIR_RE = re.compile(r"(?<![\d.,])(\d{2,3})\s*[x×/]\s*(\d{2,3})(?![\d.,])")
_NUMBER_TOKEN_RE = re.compile(r"(?<![A-Za-zÀ-ÿ\d.,\-−–])([+\-−–]?\d+(?:[.,]\d+)?)(?![.,\d])")

_USER_FRONT_EDIT_RE = re.compile(
    r"\b(encurt\w*|resum\w*|remov\w*|tir\w*|apag\w*|alter\w*|mud\w*|reescrev\w*|reformul\w*|troc\w*"
    r"|adicion\w*|inclu\w*|acrescent\w*|coloq\w*|coloc\w*|insir\w*|inser\w*|bot\w*|p[oõ]e)\b"
    r".{0,45}\b(frente|pergunta|vinheta|caso|dados|valores|exames|sinais|grau|tokyo|atlanta)\b",
    re.IGNORECASE,
)

# Qualificadores que mudam conduta clínica e não costumam sumir dentro de siglas padrão.
# Lookbehinds mantidos com largura fixa para compatibilidade com stdlib re.
_CLINICAL_QUALIFIERS: list[tuple[str, str]] = [
    ("não gestante", r"\bn[aã]o\s+gestant\w*\b"),
    ("gestante", r"(?<!n[aã]o\s)\b(?:gestant\w*|gesta[cç][aã]o|gr[aá]vid\w*)\b"),
    ("puerpério/puérpera", r"\bpu[eé]rp\w*\b"),
    ("recém-nascido/RN", r"\b(?:rn|rec[eé]m[- ]nascid\w*|neonat\w*)\b"),
    ("lactente", r"\blactent\w*\b"),
    ("criança/pediátrico", r"\b(?:crian[cç]a|pedi[aá]tric\w*|pr[eé][- ]escolar|escolar)\b"),
    ("idoso", r"\bidos[oa]s?\b"),
    ("leve", r"\bleves?\b"),
    ("moderado/a", r"\bmoderad[oa]s?\b"),
    ("grave", r"\bgraves?\b"),
    ("em remissão", r"\bremiss[aã]o\b"),
    ("refratário/a", r"\brefrat[aá]ri[oa]s?\b"),
    ("recorrente", r"\brecorrent\w*\b"),
    ("instável", r"\binst[aá]ve(?:l|is)\b"),
    ("estável", r"(?<!in)\best[aá]ve(?:l|is)\b"),
    ("alteração do sensório", r"\b(?:let[aá]rgic[oa]s?|sonolent[oa]s?|confus[oa]s?|rebaixamento|torpor\w*|comatos[oa]s?)\b"),
    ("assintomático/a", r"\bassintom[aá]tic[oa]s?\b"),
    ("sintomático/a", r"(?<!as)\bsintom[aá]tic[oa]s?\b"),
    ("não complicada", r"\b(?:n[aã]o\s+complicad[ao]s?|descomplicad[ao]s?)\b"),
    ("complicada", r"(?<!n[aã]o\s)(?<!des)\bcomplicad[ao]s?\b"),
    ("imunossuprimido/a", r"\b(?:imunossuprimid\w*|imunodeprimid\w*)\b"),
    ("alérgico/a", r"\bal[eé]rgic\w*\b"),
    ("unilateral", r"\bunilateral\b"),
    ("bilateral", r"\bbilateral\b"),
]

_GENERIC_CRITERIA_LABEL_RE = re.compile(
    r"(?:^|\b)(?:crit[eé]rios?|achados?|par[aâ]metros?|sinais?|altera[cç][oõ]es?|manifesta[cç][oõ]es?|"
    r"sintomas?|dados|fatores|indicadores|caracter[ií]sticas|"
    r"complica[cç][aã]o|complica[cç][oõ]es|exce[cç][aã]o|exce[cç][oõ]es|"
    r"indica[cç][oõ]es?|contraindica[cç][oõ]es?|urg[eê]ncias?)\b",
    re.IGNORECASE,
)
_CLINICAL_METRIC_RE = re.compile(
    r"(?:[<>≥≤]|\d+(?:[.,]\d+)?\s*(?:mmHg|bpm|irpm|mEq|mg|mcg|g|kg|mL|L|cm|mm|%|h|horas?|dias?|min|sem(?:anas?)?)|"
    r"\b(?:PA|PAS|PAD|PAM|FC|FR|BE|SpO2|SatO2|GCS|Glasgow|TFG|K\+?|Na\+?|pH|lactato)\b)",
    re.IGNORECASE,
)
_SPLIT_CLAUSE_RE = re.compile(r",\s+(?![^(]*\))|\s+(?:e|ou)\s+(?![^(]*\))")
_MD_BOLD_RE = re.compile(r"\*\*([^*\n]+)\*\*")
_LEADING_KEY_RE = re.compile(
    r"^([0-9A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9 /+°ºª%≥≤<>–()-]{1,40}):\s+(.+)$"
)
_DETAILS_RE = re.compile(r"<details\b.*?</details>", re.IGNORECASE | re.DOTALL)


def _normalize_compare_text(text: str) -> str:
    s = str(text or "").replace("\xa0", " ").replace("−", "-").replace("–", "-")
    return re.sub(r"\s+", " ", s.strip().lower())


def strip_trilha_pill_html(front_html: str) -> tuple[str, str]:
    """Separa o pill inicial 📍 (trilha_contexto) do corpo real da Frente."""
    raw = str(front_html or "").strip()
    m_open = re.match(r"^\s*(<div\b[^>]*>)", raw, flags=re.IGNORECASE)
    if not m_open:
        return raw, ""
    depth = 1
    end_idx = -1
    for tok in _DIV_TOKEN_RE.finditer(raw, m_open.end()):
        if tok.group(0).lower().startswith("</"):
            depth -= 1
            if depth == 0:
                end_idx = tok.end()
                break
        else:
            depth += 1
    if end_idx == -1:
        return raw, ""
    first_div = raw[:end_idx]
    lower_div = first_div.lower()
    plain_div = _ANY_TAG_RE.sub("", first_div).strip()
    if "📍" in first_div and "<img" not in lower_div and "<ul" not in lower_div and len(plain_div) <= 220:
        return raw[end_idx:].strip(), first_div.strip()
    return raw, ""


def extract_clinical_anchors(plain_text: str) -> dict[str, list[tuple[str, str]]]:
    """Extrai números clínicos (mesmo 1 único) e qualificadores que mudam a conduta."""
    cleaned = _LEADING_LIST_INDEX_RE.sub("", str(plain_text or ""))
    norm = _normalize_compare_text(cleaned)

    numbers: list[tuple[str, str]] = []
    seen_labels: set[str] = set()

    # 1) Pares pressóricos/razões (ex.: 70 x 40 <-> 70/40)
    def _mask_bp(match: re.Match[str]) -> str:
        a, b = match.group(1), match.group(2)
        label = f"{a}/{b}"
        if label not in seen_labels:
            seen_labels.add(label)
            numbers.append((label, rf"(?<!\d){a}\s*[x×/]\s*{b}(?!\d)"))
        return " " * len(match.group(0))

    norm_no_bp = _BP_PAIR_RE.sub(_mask_bp, norm)

    # 2) Números individuais (preservando sinal negativo em casos como BE -12)
    for m in _NUMBER_TOKEN_RE.finditer(norm_no_bp):
        tok = m.group(1).lstrip("+").replace(",", ".")
        if tok in seen_labels:
            continue
        seen_labels.add(tok)
        if tok.startswith("-"):
            digits = re.escape(tok[1:]).replace(r"\.", r"[.,]")
            numbers.append((tok, rf"(?<![\d.,])-\s*{digits}(?![.,\d])"))
        else:
            esc = re.escape(tok).replace(r"\.", r"[.,]")
            numbers.append((tok, rf"(?<![\-\d.,]){esc}(?:[a-zÀ-ÿ]{{0,4}})?(?![.,]\d)(?!\d)"))

    # 3) Qualificadores clínicos decisivos
    qualifiers: list[tuple[str, str]] = []
    for label, pattern in _CLINICAL_QUALIFIERS:
        if re.search(pattern, norm, flags=re.IGNORECASE):
            qualifiers.append((label, pattern))

    return {"numbers": numbers, "qualifiers": qualifiers}


def guard_clinical_front(
    original_front_html: str,
    generated_front_html: str,
    user_instruction: str = "",
) -> tuple[str, bool, list[str]]:
    """
    Permite reformular a Frente para ficar mais clara/estratégica, mas restaura o
    corpo original se a IA amputar dados numéricos ou qualificadores decisivos.
    A checagem ignora o pill 📍 para impedir que a IA esconda dados no breadcrumb.
    """
    orig_body, orig_pill = strip_trilha_pill_html(original_front_html)
    gen_body, gen_pill = strip_trilha_pill_html(generated_front_html)
    active_pill = gen_pill or orig_pill

    if not orig_body.strip():
        return generated_front_html, False, []
    if _USER_FRONT_EDIT_RE.search(user_instruction or ""):
        return generated_front_html, False, []

    orig_plain = html_to_text(orig_body).strip()
    gen_plain = html_to_text(gen_body).strip()
    if not gen_plain:
        restored = f"{active_pill}{orig_body}" if active_pill else orig_body
        return re.sub(r"[\r\n]+", " ", restored).strip(), True, ["pergunta vazia"]

    anchors = extract_clinical_anchors(orig_plain)
    gen_norm = _normalize_compare_text(gen_plain)
    missing: list[str] = []
    for label, pat in anchors["numbers"]:
        if not re.search(pat, gen_norm, flags=re.IGNORECASE):
            missing.append(label)
    for label, pat in anchors["qualifiers"]:
        if not re.search(pat, gen_norm, flags=re.IGNORECASE):
            missing.append(label)

    if missing:
        restored = f"{active_pill}{orig_body}" if active_pill else orig_body
        return re.sub(r"[\r\n]+", " ", restored).strip(), True, missing

    return generated_front_html, False, []


def protect_clinical_front(
    original_front: str,
    generated_front: str,
    user_instruction: str = "",
) -> tuple[str, bool]:
    """Compatibilidade com assinatura anterior."""
    safe_front, kept, _ = guard_clinical_front(original_front, generated_front, user_instruction)
    return safe_front, kept


def _capitalize_clause(text: str) -> str:
    s = text.strip().rstrip(".,;")
    if not s:
        return ""
    if s[0].islower():
        return s[0].upper() + s[1:]
    return s


def expand_compound_criteria_items(items: list[str]) -> list[str]:
    """
    Divide itens compostos de critérios/achados distintos (ex.: 'Critérios presentes:
    hipotensão grave, FC > 120 e déficit de base ≤ -10') em tópicos verticais separados,
    sem quebrar frases coesas de conduta clínica.
    """
    out: list[str] = []
    for raw in items or []:
        s = _MD_BOLD_RE.sub(r"\1", str(raw or "")).strip()
        if not s:
            continue
        m_kv = _LEADING_KEY_RE.match(s)
        if m_kv:
            key, body = m_kv.group(1).strip(), m_kv.group(2).strip()
            if _GENERIC_CRITERIA_LABEL_RE.search(key):
                parts = [p.strip() for p in _SPLIT_CLAUSE_RE.split(body) if p and p.strip()]
                if len(parts) >= 2:
                    out.extend(_capitalize_clause(p) for p in parts if _capitalize_clause(p))
                    continue
            out.append(s)
            continue

        # Sem rótulo: divide apenas se ≥ 2 cláusulas contiverem métricas/operadores clínicos
        parts = [p.strip() for p in _SPLIT_CLAUSE_RE.split(s) if p and p.strip()]
        metric_hits = sum(1 for p in parts if _CLINICAL_METRIC_RE.search(p))
        if len(parts) >= 2 and metric_hits >= 2:
            out.extend(_capitalize_clause(p) for p in parts if _capitalize_clause(p))
        else:
            out.append(s)
    return out


def bold_leading_key_html(item_html: str) -> str:
    """Converte **negrito** residual em <b> e destaca deterministicamente 'Chave: valor'."""
    s = _MD_BOLD_RE.sub(r"<b>\1</b>", str(item_html or "")).strip()
    if not s:
        return ""
    low = s.lower()
    if low.startswith("<b") or low.startswith("<strong") or low.startswith("<span"):
        return s
    m = _LEADING_KEY_RE.match(s)
    if not m:
        return s
    key, rest = m.group(1).strip(), m.group(2).strip()
    if re.match(r"^\d{1,2}:\d{2}\b", s) or key.lower() in ("http", "https", "ftp") or key.endswith(".") or len(key.split()) > 6:
        return s
    return f"<b>{key}:</b> {rest}"


def sync_compiled_card_front(
    card: dict[str, Any],
    new_front_html: str,
    *,
    preserved_front_plain: str = "",
    allow_images: bool = False,
) -> dict[str, Any]:
    """Atualiza frente, export_line, violations e spec.frente de forma atômica."""
    from backend.core.anki_v4_compiler import verify_v4_export_line

    clean_front = re.sub(r"[\r\n]+", " ", str(new_front_html or "")).strip()
    verso_html = str(card.get("verso") or "").strip()
    card["frente"] = clean_front
    card["export_line"] = f"{clean_front} | {verso_html}"
    prev_struct = [v for v in (card.get("violations") or []) if v in ("EMPTY_FRONT", "EMPTY_BACK")]
    card["violations"] = list(
        dict.fromkeys(prev_struct + verify_v4_export_line(card["export_line"], allow_images=allow_images))
    )
    if preserved_front_plain and isinstance(card.get("spec"), dict):
        spec_copy = dict(card["spec"])
        spec_copy["frente"] = {"tipo": "direta", "pergunta": preserved_front_plain}
        card["spec"] = spec_copy
    return card


def audit_v4_card_quality(card: dict[str, Any]) -> list[str]:
    """Avisos não bloqueantes de densidade e legibilidade mobile."""
    avisos: list[str] = []
    verso = str(card.get("verso") or "")
    visible_plain = html_to_text(_DETAILS_RE.sub("", verso)).strip()
    if len(visible_plain) < 25:
        avisos.append("Verso muito curto (< 25 caracteres visíveis).")
    elif len(visible_plain) > 680:
        avisos.append(
            f"Verso longo ({len(visible_plain)} chars visíveis); considere recolher detalhes em <details>."
        )
    rows = re.findall(r"<tr\b.*?</tr>", verso, flags=re.IGNORECASE | re.DOTALL)
    if len(rows) > 4:  # 1 cabeçalho + até 3 linhas de dados
        avisos.append(f"Tabela com {len(rows) - 1} linhas de dados (ideal ≤ 3 no celular).")
    for r in rows[:2]:
        cols = len(re.findall(r"<t[hd]\b", r, flags=re.IGNORECASE))
        if cols > 3:
            avisos.append(f"Tabela com {cols} colunas (ideal ≤ 3 no celular).")
            break
    return avisos


_HTML_TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")

_PTBR_MEDICAL_SLANG_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\bchoquear\b", re.IGNORECASE), "entrar em choque", "choquear → entrar em choque"),
    (re.compile(r"\bchoqueia\b", re.IGNORECASE), "entra em choque", "choqueia → entra em choque"),
    (re.compile(r"\bchoqueiam\b", re.IGNORECASE), "entram em choque", "choqueiam → entram em choque"),
    (re.compile(r"\bchoqueou\b", re.IGNORECASE), "entrou em choque", "choqueou → entrou em choque"),
    (re.compile(r"\bchoqueava\b", re.IGNORECASE), "entrava em choque", "choqueava → entrava em choque"),
    (re.compile(r"\bchoqueando\b", re.IGNORECASE), "entrando em choque", "choqueando → entrando em choque"),
    (re.compile(r"\bchoquead([oa]s?)\b", re.IGNORECASE), "em choque", "choqueado/a → em choque"),
    (re.compile(r"\bentubar\b", re.IGNORECASE), "intubar", "entubar → intubar"),
    (re.compile(r"\bentuba\b", re.IGNORECASE), "intuba", "entuba → intuba"),
    (re.compile(r"\bentubam\b", re.IGNORECASE), "intubam", "entubam → intubam"),
    (re.compile(r"\bentubou\b", re.IGNORECASE), "intubou", "entubou → intubou"),
    (re.compile(r"\bentubando\b", re.IGNORECASE), "intubando", "entubando → intubando"),
    (re.compile(r"\bentubad([oa]s?)\b", re.IGNORECASE), r"intubad\1", "entubado/a → intubado/a"),
    (re.compile(r"\bentuba[cç][aã]o\b", re.IGNORECASE), "intubação", "entubação → intubação"),
    (re.compile(r"\bdesentubar\b", re.IGNORECASE), "extubar", "desentubar → extubar"),
    (re.compile(r"\bdesentubad([oa]s?)\b", re.IGNORECASE), r"extubad\1", "desentubado/a → extubado/a"),
    (re.compile(r"\bdesentuba[cç][aã]o\b", re.IGNORECASE), "extubação", "desentubação → extubação"),
]


def _preserve_initial_case(original: str, replacement: str) -> str:
    if not original or not replacement:
        return replacement
    if original.isupper() and len(original) > 2:
        return replacement.upper()
    if original[0].isupper() and replacement[0].islower():
        return replacement[0].upper() + replacement[1:]
    return replacement


def sanitize_ptbr_medical_slang(raw_html: str) -> tuple[str, list[str]]:
    """Corrige gírias/vícios médicos não dicionarizados apenas em nós de texto HTML (preserva tags e URLs)."""
    text = str(raw_html or "")
    if not text:
        return "", []
    parts = _HTML_TAG_SPLIT_RE.split(text)
    applied: list[str] = []
    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        if not seg:
            continue
        for pat, repl_tpl, label in _PTBR_MEDICAL_SLANG_RULES:
            def _sub(m: re.Match[str], _tpl: str = repl_tpl, _lbl: str = label) -> str:
                if _lbl not in applied:
                    applied.append(_lbl)
                expanded = m.expand(_tpl)
                return _preserve_initial_case(m.group(0), expanded)

            seg = pat.sub(_sub, seg)
        parts[idx] = seg
    return "".join(parts), applied


def apply_text_node_patches(
    raw_html: str, patches: list[dict[str, str]] | None
) -> tuple[str, list[str]]:
    """Aplica correções ortográficas pontuais somente em nós de texto HTML, sem alterar tags ou atributos."""
    text = str(raw_html or "")
    if not text or not patches:
        return text, []

    valid_patches: list[tuple[str, str]] = []
    for p in patches:
        if not isinstance(p, dict):
            continue
        wrong = str(p.get("errado") or "").strip()
        right = str(p.get("correto") or "").strip()
        if not wrong or not right or wrong == right:
            continue
        if len(wrong) < 3 or len(wrong) > 120 or len(right) > len(wrong) * 3 + 30:
            continue
        if "<" in wrong or ">" in wrong or "<" in right or ">" in right:
            continue
        valid_patches.append((wrong, right))

    if not valid_patches:
        return text, []

    parts = _HTML_TAG_SPLIT_RE.split(text)
    applied: list[str] = []
    for wrong, right in valid_patches:
        # Evita substituir parte interna de palavra quando wrong começa/termina com letra
        prefix = r"(?<!\w)" if wrong[0].isalnum() else ""
        suffix = r"(?!\w)" if wrong[-1].isalnum() else ""
        pat = re.compile(prefix + re.escape(wrong) + suffix)
        replaced_here = False
        for idx in range(0, len(parts), 2):
            seg = parts[idx]
            if not seg or wrong not in seg:
                continue
            new_seg, cnt = pat.subn(lambda _m, _r=right: _r, seg)
            if cnt > 0:
                parts[idx] = new_seg
                replaced_here = True
        if replaced_here:
            applied.append(f"{wrong} → {right}")
    return "".join(parts), applied


_VERTICAL_STACKING_REQ_RE = re.compile(
    r"(?:t[oó]picos?\s+vertic\w*|um\s+acima\s+do\s+outro|um\s+embaixo\s+do\s+outro|"
    r"empilh\w*|lista\s+vertical|desmembr\w*|par[eê]nteses?|"
    r"visualiza[cç][aã]o\s+gr[aá]fica.*t[oó]pico|t[oó]pico.*acima)",
    re.IGNORECASE,
)
_PAREN_BLOCK_RE = re.compile(r"\(([^()]{25,})\)")


def wants_vertical_stacking(instruction: str) -> bool:
    """Retorna True se o aluno pediu explicitamente tópicos verticais / empilhar itens um acima do outro."""
    return bool(_VERTICAL_STACKING_REQ_RE.search(str(instruction or "")))


_REAL_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9:-]*(?:\s+[^<>]*)?/?>")


def has_cramped_parenthetical_list(html_str: str, *, min_items: int = 4) -> list[str]:
    """Detecta blocos de texto com >= min_items itens separados por vírgula espremidos dentro de parênteses."""
    raw = str(html_str or "")
    if not raw or "(" not in raw:
        return []
    plain = _REAL_HTML_TAG_RE.sub(" ", raw)
    plain = re.sub(r"\s+", " ", plain).strip()
    offenders: list[str] = []
    for m in _PAREN_BLOCK_RE.finditer(plain):
        inner = m.group(1).strip()
        # Separa por vírgulas que não sejam decimais (ex.: 0,7 ou 1,5)
        items = [part.strip() for part in re.split(r",(?!\d)", inner) if part.strip()]
        if len(items) >= max(3, int(min_items)):
            offenders.append(f"({inner[:120]})")
    return offenders


_MULTI_BLOCK_REQ_RE = re.compile(
    r"(?:"
    r"(?:sem|n[aã]o)\s+(?:deixar|ficar|colocar|botar|manter)?\s*(?:em\s+)?(?:s[oó]\s+|apenas\s+)?(?:um|1)\s+(?:s[oó]\s+)?(?:bloco|m[oó]dulo|quadro|card|caixa)|"
    r"(?:em\s+)?(?:um|1)\s+(?:bloco|m[oó]dulo)\s+s[oó]\s+n[aã]o|"
    r"(?:divid\w*|separ\w*|quebr\w*|desmembr\w*|reestrutur\w*|organiz\w*)\s+(?:o\s+verso\s+)?em\s+(?:\d+|dois|tr[eê]s|v[aá]rios|m[uú]ltiplos|mais\s+de\s+um)?\s*(?:blocos|m[oó]dulos|quadros|caixas|se[cç][oõ]es|etapas)|"
    r"mais\s+de\s+(?:um|1)\s+(?:bloco|m[oó]dulo|quadro)|"
    r"(?:blocos|m[oó]dulos)\s+(?:separados|distintos|diferentes)"
    r")",
    re.IGNORECASE,
)

_V4_MODULE_CLASS_RE = re.compile(
    r"""\bclass\s*=\s*["'][^"']*(?<![a-z0-9-])(v4-ans|v4-steps|v4-trap|v4-table|v4-split|v4-flow|v4-chips|v4-mnem|v4-mnemonic)(?![a-z0-9-])""",
    re.IGNORECASE,
)

_V4_INLINE_MODULE_RE = re.compile(
    r"""<(?:div|table|details)\b[^>]*\bstyle\s*=\s*["'][^"']*(?:border-left\s*:\s*4px\s+solid|border-collapse\s*:\s*(?:collapse|separate)|background\s*:\s*rgba\((?:30,136,229|67,160,71|229,57,53|251,140,0|142,36,170))""",
    re.IGNORECASE,
)


def wants_multiple_blocks(instruction: str) -> bool:
    """Retorna True se o aluno pediu explicitamente para NÃO deixar o verso em um único bloco/módulo."""
    return bool(_MULTI_BLOCK_REQ_RE.search(str(instruction or "")))


def count_v4_verso_modules(html_str: str) -> int:
    """Conta quantos módulos visuais distintos existem no verso V4 (excluindo rodapé).

    Nota: `v4-split` interno a um `v4-trap` conta como parte do mesmo módulo de pegadinha,
    não como um segundo módulo independente.
    """
    raw = str(html_str or "")
    if not raw.strip():
        return 0

    class_matches = [m.lower() for m in _V4_MODULE_CLASS_RE.findall(raw)]
    if class_matches:
        has_trap = "v4-trap" in class_matches
        count = 0
        trap_splits_to_ignore = class_matches.count("v4-trap") if has_trap else 0
        for cls in class_matches:
            if cls == "v4-split" and trap_splits_to_ignore > 0:
                trap_splits_to_ignore -= 1
                continue
            count += 1
        if "<details" in raw.lower():
            count += 1
        return count

    inline_matches = _V4_INLINE_MODULE_RE.findall(raw)
    if inline_matches:
        trap_cnt = len(re.findall(r"border-left\s*:\s*4px\s+solid\s+#e53935|rgba\(229,57,53,0\.09\)", raw, flags=re.I))
        split_cnt = len(re.findall(r"border-collapse\s*:\s*separate", raw, flags=re.I))
        return max(1, len(inline_matches) - min(trap_cnt, split_cnt))
    return 0


