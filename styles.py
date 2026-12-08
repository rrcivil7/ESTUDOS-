import streamlit as st

PALETAS_PRESET = {
    "Azul Clínico": {"accent": "#0284C7", "accent_dark": "#0369A1", "accent_soft": "#38BDF8"},
    "Esmeralda Med": {"accent": "#059669", "accent_dark": "#047857", "accent_soft": "#34D399"},
    "Índigo Pro": {"accent": "#4F46E5", "accent_dark": "#4338CA", "accent_soft": "#818CF8"},
    "Violeta Studio": {"accent": "#7C3AED", "accent_dark": "#6D28D9", "accent_soft": "#A78BFA"},
    "Cardio Crimson": {"accent": "#E11D48", "accent_dark": "#BE123C", "accent_soft": "#FB7185"},
    "Âmbar Foco": {"accent": "#D97706", "accent_dark": "#B45309", "accent_soft": "#FBBF24"},
}

TEMA_PADRAO = {
    "modo_site": "Claro",          # "Claro" ou "Escuro"
    "paleta": "Azul Clínico",      # Chave em PALETAS_PRESET ou "Personalizada"
    "cor_personalizada": "#0284C7",
    "sidebar_escura": True,        # Sidebar escura elegante (ou acompanha o tema claro)
    "densidade": "Padrão",         # "Compacto", "Padrão", "Confortável"
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = (hex_color or "#0284C7").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (2, 132, 199)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (2, 132, 199)


def _darken_hex(hex_color: str, factor: float = 0.80) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    return f"#{max(0, int(r * factor)):02X}{max(0, int(g * factor)):02X}{max(0, int(b * factor)):02X}"


def _lighten_hex(hex_color: str, amount: float = 0.32) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    nr = min(255, int(r + (255 - r) * amount))
    ng = min(255, int(g + (255 - g) * amount))
    nb = min(255, int(b + (255 - b) * amount))
    return f"#{nr:02X}{ng:02X}{nb:02X}"


def resolver_tema(tema_cfg: dict | None = None) -> dict:
    """Resolve todas as variáveis visuais a partir da configuração salva pelo usuário."""
    cfg = {**TEMA_PADRAO, **(tema_cfg or {})}
    escuro = cfg.get("modo_site") == "Escuro"
    paleta_nome = cfg.get("paleta", "Azul Clínico")

    if paleta_nome in PALETAS_PRESET:
        p = PALETAS_PRESET[paleta_nome]
        accent = p["accent"]
        accent_dark = p["accent_dark"]
        accent_soft = p["accent_soft"]
    else:
        accent = cfg.get("cor_personalizada", "#0284C7")
        accent_dark = _darken_hex(accent, 0.78)
        accent_soft = _lighten_hex(accent, 0.35)

    r, g, b = _hex_to_rgb(accent)
    accent_rgba_12 = f"rgba({r}, {g}, {b}, 0.12)"
    accent_rgba_22 = f"rgba({r}, {g}, {b}, 0.22)"
    accent_rgba_35 = f"rgba({r}, {g}, {b}, 0.35)"

    densidade = cfg.get("densidade", "Padrão")
    font_base = {"Compacto": "14px", "Padrão": "15px", "Confortável": "16.5px"}.get(densidade, "15px")
    pad_card = {"Compacto": "0.85rem 1rem", "Padrão": "1.15rem 1.25rem", "Confortável": "1.35rem 1.5rem"}.get(
        densidade, "1.15rem 1.25rem"
    )

    sidebar_escura = True if escuro else bool(cfg.get("sidebar_escura", True))

    return {
        "escuro": escuro,
        "sidebar_escura": sidebar_escura,
        "accent": accent_soft if escuro else accent,
        "accent_btn_1": accent,
        "accent_btn_2": accent_dark,
        "accent_rgba_12": accent_rgba_12,
        "accent_rgba_22": accent_rgba_22,
        "accent_rgba_35": accent_rgba_35,
        "bg_main": "#0B1120" if escuro else "#F4F7FB",
        "bg_card": "#131C2E" if escuro else "#FFFFFF",
        "bg_surface": "#1A253A" if escuro else "#F8FAFC",
        "bg_input": "#162033" if escuro else "#FFFFFF",
        "text_primary": "#F1F5F9" if escuro else "#0F172A",
        "text_secondary": "#94A3B8" if escuro else "#475569",
        "border": "#26344B" if escuro else "#E2E8F0",
        "border_strong": "#334155" if escuro else "#CBD5E1",
        "sb_bg_1": "#090F1D" if escuro else ("#0F172A" if sidebar_escura else "#FFFFFF"),
        "sb_bg_2": "#131C2E" if escuro else ("#1E293B" if sidebar_escura else "#F1F5F9"),
        "sb_text": "#E2E8F0" if sidebar_escura else "#0F172A",
        "sb_muted": "#94A3B8" if sidebar_escura else "#475569",
        "sb_border": "#26344B" if sidebar_escura else "#E2E8F0",
        "sb_input_bg": "#1E293B" if sidebar_escura else "#FFFFFF",
        "sb_input_text": "#F8FAFC" if sidebar_escura else "#0F172A",
        "font_base": font_base,
        "pad_card": pad_card,
    }


def inject_custom_css(tema_cfg: dict | None = None):
    t = resolver_tema(tema_cfg)
    escuro = t["escuro"]

    dark_overrides = (
        f"""
        /* Ajustes globais de widgets Streamlit no Modo Escuro */
        header[data-testid="stHeader"] {{
            background-color: {t["bg_main"]} !important;
        }}
        header[data-testid="stHeader"] button,
        header[data-testid="stHeader"] span,
        header[data-testid="stHeader"] svg,
        [data-testid="stSidebarCollapsedControl"] button,
        [data-testid="stSidebarCollapsedControl"] span,
        [data-testid="stSidebarCollapsedControl"] svg,
        [data-testid="stExpandSidebarButton"] span,
        [data-testid="stExpandSidebarButton"] svg {{
            color: {t["text_primary"]} !important;
        }}
        .stMarkdown, .stText, p, li, label, .stCaption, [data-testid="stCaptionContainer"] {{
            color: {t["text_primary"]};
        }}
        [data-testid="stCaptionContainer"] *, .stCaption {{
            color: {t["text_secondary"]} !important;
        }}
        .stApp code {{
            background-color: rgba(148, 163, 184, 0.18) !important;
            color: {t["accent"]} !important;
            border: 1px solid rgba(148, 163, 184, 0.25) !important;
            border-radius: 6px !important;
            padding: 0.1rem 0.35rem !important;
        }}
        .stApp .stTextInput input,
        .stApp .stTextArea textarea,
        .stApp .stNumberInput input,
        .stApp .stDateInput input,
        .stApp div[data-testid="stTextInputRootElement"],
        .stApp div[data-testid="stTextInputRootElement"] > div,
        .stApp .stDateInput [data-baseweb="input"],
        .stApp .stDateInput [data-baseweb="base-input"],
        .stApp .stDateInput [data-baseweb="input"] > div,
        .stApp .stSelectbox [data-baseweb="select"],
        .stApp .stSelectbox [data-baseweb="select"] > div,
        .stApp .stSelectbox [data-baseweb="select"] > div > div,
        .stApp [data-baseweb="select"] > div,
        .stApp [data-baseweb="input"],
        .stApp [data-baseweb="base-input"] {{
            background-color: {t["bg_input"]} !important;
            color: {t["text_primary"]} !important;
            border-color: {t["border_strong"]} !important;
        }}
        .stApp .stSelectbox [data-baseweb="select"] span,
        .stApp .stSelectbox [data-baseweb="select"] div,
        .stApp .stSelectbox [data-baseweb="select"] input,
        .stApp .stSelectbox [data-baseweb="select"] svg {{
            color: {t["text_primary"]} !important;
        }}
        .stTextInput input::placeholder,
        .stTextArea textarea::placeholder,
        .stNumberInput input::placeholder,
        .stDateInput input::placeholder {{
            color: {t["text_secondary"]} !important;
            opacity: 0.85 !important;
        }}
        /* Botões internos de NumberInput (+/-) e Password (olho) */
        .stApp div[data-testid="stNumberInput"] button,
        .stApp div[data-testid="stTextInput"] button,
        .stApp div[data-testid="stTextInputRootElement"] button {{
            background-color: {t["bg_surface"]} !important;
            color: {t["text_primary"]} !important;
            border-color: {t["border_strong"]} !important;
        }}
        .stApp div[data-testid="stNumberInput"] button svg,
        .stApp div[data-testid="stTextInput"] button svg,
        .stApp div[data-testid="stTextInputRootElement"] button svg {{
            color: {t["text_primary"]} !important;
        }}
        /* Tooltips (?) */
        .stApp [data-testid="stTooltipIcon"] svg,
        .stApp button[data-testid="stTooltipHoverTarget"] svg {{
            color: {t["text_secondary"]} !important;
            stroke: {t["text_secondary"]} !important;
        }}
        div[data-baseweb="popover"] ul,
        div[data-baseweb="popover"] > div,
        div[data-baseweb="menu"] {{
            background-color: {t["bg_card"]} !important;
            color: {t["text_primary"]} !important;
            border: 1px solid {t["border_strong"]} !important;
        }}
        div[data-baseweb="menu"] li,
        div[data-baseweb="menu"] li * {{
            color: {t["text_primary"]} !important;
        }}
        div[data-baseweb="menu"] li:hover {{
            background-color: {t["accent_rgba_22"]} !important;
        }}
        /* Expander (corrige fundo branco no cabeçalho!) */
        div[data-testid="stExpander"],
        div[data-testid="stExpander"] > details,
        div[data-testid="stExpander"] details summary,
        div[data-testid="stExpander"] summary {{
            background-color: {t["bg_surface"]} !important;
            color: {t["text_primary"]} !important;
            border-color: {t["border"]} !important;
            border-radius: 12px !important;
        }}
        div[data-testid="stExpander"] summary:hover {{
            background-color: {t["bg_card"]} !important;
        }}
        div[data-testid="stExpander"] summary *,
        div[data-testid="stExpander"] summary svg {{
            color: {t["text_primary"]} !important;
            fill: {t["text_primary"]} !important;
        }}
        div[data-testid="stExpanderDetails"] {{
            background-color: {t["bg_card"]} !important;
            color: {t["text_primary"]} !important;
        }}
        /* Tabelas Glide (st.dataframe / st.data_editor) adaptadas ao modo escuro */
        div[data-testid="stDataFrame"] {{
            border-radius: 12px !important;
            overflow: hidden !important;
            border: 1px solid {t["border_strong"]} !important;
        }}
        div[data-testid="stDataFrame"] > div {{
            filter: invert(0.90) hue-rotate(180deg) contrast(0.96);
        }}
        div[data-testid="stFileUploaderDropzone"] {{
            background-color: {t["bg_surface"]} !important;
            border-color: {t["border_strong"]} !important;
            color: {t["text_primary"]} !important;
        }}
        div[data-testid="stAlert"] {{
            background-color: {t["bg_surface"]} !important;
            border: 1px solid {t["border_strong"]} !important;
        }}
        button[kind="secondary"] {{
            background-color: {t["bg_surface"]} !important;
            color: {t["text_primary"]} !important;
            border: 1px solid {t["border_strong"]} !important;
        }}
        button[kind="secondary"]:hover {{
            border-color: {t["accent"]} !important;
            color: {t["accent"]} !important;
        }}
        div[data-testid="stChatMessage"] {{
            background-color: {t["bg_card"]} !important;
            border: 1px solid {t["border"]} !important;
            border-radius: 14px !important;
        }}
        """
        if escuro
        else f"""
        header[data-testid="stHeader"] {{
            background-color: rgba(244, 247, 251, 0.85) !important;
        }}
        div[data-testid="stExpander"] {{
            background-color: {t["bg_card"]} !important;
            border-color: {t["border"]} !important;
            border-radius: 12px !important;
        }}
        """
    )

    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

        :root {{
            --bg-main: {t["bg_main"]};
            --bg-card: {t["bg_card"]};
            --bg-surface: {t["bg_surface"]};
            --text-primary: {t["text_primary"]};
            --text-secondary: {t["text_secondary"]};
            --accent-primary: {t["accent"]};
            --accent-btn-1: {t["accent_btn_1"]};
            --accent-btn-2: {t["accent_btn_2"]};
            --accent-soft: {t["accent_rgba_12"]};
            --border-subtle: {t["border"]};
            --border-strong: {t["border_strong"]};
            --shadow-sm: 0 1px 3px rgba(15, 23, 42, 0.06), 0 1px 2px rgba(15, 23, 42, 0.04);
            --shadow-md: 0 10px 25px -5px rgba(15, 23, 42, 0.12), 0 8px 10px -6px rgba(15, 23, 42, 0.05);
        }}

        html, body, [class*="css"] {{
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
            font-size: {t["font_base"]};
        }}

        .stApp {{
            background-color: var(--bg-main) !important;
            color: var(--text-primary) !important;
        }}
        .block-container {{
            padding-top: 2.3rem !important;
        }}

        /* Sidebar personalizada */
        section[data-testid="stSidebar"] {{
            background: linear-gradient(180deg, {t["sb_bg_1"]} 0%, {t["sb_bg_2"]} 100%) !important;
            border-right: 1px solid {t["sb_border"]};
        }}
        section[data-testid="stSidebar"] h1,
        section[data-testid="stSidebar"] h2,
        section[data-testid="stSidebar"] h3,
        section[data-testid="stSidebar"] p,
        section[data-testid="stSidebar"] span,
        section[data-testid="stSidebar"] label,
        section[data-testid="stSidebar"] div[data-testid="stMarkdownContainer"] {{
            color: {t["sb_text"]} !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] * {{
            color: {t["sb_muted"]} !important;
        }}
        section[data-testid="stSidebar"] .stSelectbox [data-baseweb="select"],
        section[data-testid="stSidebar"] .stSelectbox [data-baseweb="select"] > div,
        section[data-testid="stSidebar"] .stSelectbox [data-baseweb="select"] > div > div,
        section[data-testid="stSidebar"] [data-baseweb="select"] > div,
        section[data-testid="stSidebar"] div[data-testid="stTextInputRootElement"],
        section[data-testid="stSidebar"] div[data-testid="stTextInputRootElement"] > div,
        section[data-testid="stSidebar"] [data-baseweb="input"],
        section[data-testid="stSidebar"] [data-baseweb="base-input"],
        section[data-testid="stSidebar"] .stTextInput input,
        section[data-testid="stSidebar"] .stNumberInput input {{
            background-color: {t["sb_input_bg"]} !important;
            border-color: {t["sb_border"]} !important;
            color: {t["sb_input_text"]} !important;
        }}
        section[data-testid="stSidebar"] .stSelectbox [data-baseweb="select"] div,
        section[data-testid="stSidebar"] .stSelectbox [data-baseweb="select"] span,
        section[data-testid="stSidebar"] .stSelectbox [data-baseweb="select"] input,
        section[data-testid="stSidebar"] div[data-testid="stTextInputRootElement"] button {{
            background-color: {t["sb_input_bg"]} !important;
            color: {t["sb_input_text"]} !important;
        }}
        section[data-testid="stSidebar"] .stSelectbox [data-baseweb="select"] svg,
        section[data-testid="stSidebar"] div[data-testid="stTextInputRootElement"] button svg {{
            background-color: transparent !important;
            color: {t["sb_muted"]} !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stTooltipIcon"] svg,
        section[data-testid="stSidebar"] button[data-testid="stTooltipHoverTarget"] svg {{
            background-color: transparent !important;
            color: {t["sb_muted"]} !important;
            stroke: {t["sb_muted"]} !important;
        }}
        section[data-testid="stSidebar"] button[kind="secondary"] {{
            background-color: {t["sb_input_bg"]} !important;
            color: {t["sb_text"]} !important;
            border: 1px solid {t["sb_border"]} !important;
        }}
        section[data-testid="stSidebar"] hr {{
            border-color: {t["sb_border"]} !important;
        }}
        /* Destaque no item ativo do menu radio da sidebar */
        section[data-testid="stSidebar"] div[role="radiogroup"] label {{
            padding: 0.45rem 0.65rem !important;
            border-radius: 10px !important;
            margin-bottom: 2px !important;
            transition: background 0.15s ease;
        }}
        section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {{
            background: {t["accent_rgba_22"]} !important;
        }}

        /* Headers */
        h1 {{
            font-size: 1.85rem !important;
            font-weight: 800 !important;
            color: var(--text-primary) !important;
            letter-spacing: -0.03em !important;
            margin-bottom: 0.25rem !important;
        }}
        h2, h3 {{
            color: var(--text-primary) !important;
            font-weight: 700 !important;
            letter-spacing: -0.02em !important;
        }}

        /* Elevated Cards */
        div[data-testid="stVerticalBlockBorderWrapper"] {{
            background-color: var(--bg-card);
            border: 1px solid var(--border-subtle) !important;
            border-radius: 16px !important;
            box-shadow: var(--shadow-sm);
            transition: border-color 0.15s ease, box-shadow 0.15s ease;
        }}

        /* KPI Metric Card */
        .kpi-card {{
            background: var(--bg-card);
            border: 1px solid var(--border-subtle);
            border-radius: 16px;
            padding: {t["pad_card"]};
            min-height: 118px;
            box-shadow: var(--shadow-sm);
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            gap: 0.35rem;
        }}
        .kpi-label {{
            font-size: 0.76rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: var(--text-secondary);
        }}
        .kpi-value {{
            font-size: 1.72rem;
            font-weight: 800;
            color: var(--text-primary);
            line-height: 1.1;
        }}
        .kpi-sub {{
            font-size: 0.82rem;
            color: var(--accent-primary);
            font-weight: 600;
        }}

        /* Caixa de Critério Transparente */
        .criteria-banner {{
            background: {t["accent_rgba_12"]};
            border: 1px solid {t["accent_rgba_35"]};
            border-left: 4px solid var(--accent-primary);
            border-radius: 12px;
            padding: 0.9rem 1.1rem;
            margin: 0.6rem 0 1rem 0;
            color: var(--text-primary);
            font-size: 0.9rem;
            line-height: 1.5;
        }}
        .criteria-chip {{
            display: inline-block;
            background: var(--bg-card);
            border: 1px solid var(--border-strong);
            border-radius: 999px;
            padding: 0.14rem 0.6rem;
            font-size: 0.78rem;
            font-weight: 700;
            color: var(--text-primary);
            margin: 2px 4px 2px 0;
            font-family: 'JetBrains Mono', monospace;
        }}

        /* Flashcard Interactive Surface (Light & Dark Anki-faithful) */
        .flashcard-box {{
            background: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-radius: 20px;
            padding: 1.75rem 1.75rem;
            box-shadow: var(--shadow-md);
            min-height: 220px;
            max-width: 100%;
            box-sizing: border-box;
            overflow-wrap: break-word;
            word-wrap: break-word;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: stretch;
            margin: 0.75rem 0 1.25rem 0;
            color: #0F172A;
        }}
        .flashcard-box-dark {{
            background: #1E293B;
            border: 1px solid #334155;
            border-radius: 20px;
            padding: 1.75rem 1.75rem;
            box-shadow: var(--shadow-md);
            min-height: 220px;
            max-width: 100%;
            box-sizing: border-box;
            overflow-wrap: break-word;
            word-wrap: break-word;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: stretch;
            margin: 0.75rem 0 1.25rem 0;
            color: #F1F5F9;
        }}
        .flashcard-box *, .flashcard-box-dark * {{
            max-width: 100%;
            box-sizing: border-box;
        }}
        .flashcard-badge {{
            align-self: center;
            display: inline-block;
            background: {t["accent_rgba_12"]};
            color: var(--accent-primary);
            font-size: 0.74rem;
            font-weight: 700;
            padding: 0.25rem 0.75rem;
            border-radius: 999px;
            margin-bottom: 1rem;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }}
        .flashcard-front {{
            font-size: 1.12rem;
            font-weight: 500;
            line-height: 1.55;
            text-align: center;
            white-space: normal;
            overflow-wrap: break-word;
        }}
        .flashcard-back {{
            margin-top: 1.5rem;
            padding-top: 1.5rem;
            border-top: 2px dashed rgba(148, 163, 184, 0.45);
            font-size: 1rem;
            line-height: 1.55;
            width: 100%;
            white-space: normal;
            overflow-wrap: break-word;
        }}
        .cloze-blank {{
            background: #DBEAFE;
            color: #1D4ED8;
            font-weight: 700;
            padding: 0.1rem 0.45rem;
            border-radius: 6px;
            font-family: 'JetBrains Mono', monospace;
        }}
        .cloze-revealed {{
            background: #D1FAE5;
            color: #065F46;
            font-weight: 700;
            padding: 0.1rem 0.45rem;
            border-radius: 6px;
        }}

        /* Buttons — nunca cortar texto com "..." */
        .stButton > button,
        .stDownloadButton > button,
        .stLinkButton > a {{
            height: auto !important;
            min-height: 2.5rem !important;
            padding: 0.48rem 0.85rem !important;
            white-space: normal !important;
            word-break: normal !important;
            overflow-wrap: break-word !important;
            line-height: 1.28 !important;
        }}
        .stButton > button p,
        .stButton > button span,
        .stButton > button div[data-testid="stMarkdownContainer"],
        .stDownloadButton > button p,
        .stLinkButton > a p {{
            white-space: normal !important;
            overflow: visible !important;
            text-overflow: clip !important;
            word-break: normal !important;
            overflow-wrap: break-word !important;
            line-height: 1.28 !important;
        }}
        button[kind="primary"] {{
            background: linear-gradient(135deg, var(--accent-btn-1) 0%, var(--accent-btn-2) 100%) !important;
            color: #FFFFFF !important;
            border: none !important;
            border-radius: 10px !important;
            font-weight: 600 !important;
            box-shadow: 0 2px 6px {t["accent_rgba_22"]};
            transition: all 0.15s ease !important;
        }}
        button[kind="primary"]:hover {{
            filter: brightness(1.06);
            box-shadow: 0 4px 12px {t["accent_rgba_35"]};
            transform: translateY(-1px);
        }}
        button[kind="secondary"] {{
            border-radius: 10px !important;
            font-weight: 600 !important;
        }}

        /* Tabs modernos com pill sutil */
        div[data-baseweb="tab-list"] {{
            gap: 0.35rem !important;
            border-bottom: 1px solid var(--border-subtle) !important;
            padding-bottom: 2px !important;
        }}
        button[data-baseweb="tab"] {{
            font-weight: 600 !important;
            font-size: 0.92rem !important;
            color: var(--text-secondary) !important;
            border-radius: 10px 10px 0 0 !important;
            padding: 0.55rem 0.9rem !important;
            transition: background 0.15s ease, color 0.15s ease !important;
        }}
        button[data-baseweb="tab"]:hover {{
            background: var(--accent-soft) !important;
            color: var(--text-primary) !important;
        }}
        button[data-baseweb="tab"][aria-selected="true"] {{
            color: var(--accent-primary) !important;
            font-weight: 700 !important;
        }}
        div[data-baseweb="tab-highlight"] {{
            background-color: var(--accent-primary) !important;
            height: 3px !important;
            border-radius: 999px !important;
        }}

        /* Studio V2 Hero & Live Telemetry Components */
        .studio-hero {{
            background: var(--bg-card);
            border: 1px solid var(--border-subtle);
            border-radius: 18px;
            padding: 1.15rem 1.4rem;
            margin-bottom: 1rem;
            box-shadow: var(--shadow-sm);
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 1rem;
            flex-wrap: wrap;
        }}
        .studio-hero-title {{
            font-size: 1.45rem;
            font-weight: 800;
            letter-spacing: -0.025em;
            color: var(--text-primary);
            margin: 0;
            line-height: 1.2;
        }}
        .studio-hero-sub {{
            font-size: 0.88rem;
            color: var(--text-secondary);
            margin-top: 0.25rem;
            line-height: 1.45;
        }}
        .engine-pill {{
            display: inline-flex;
            align-items: center;
            gap: 7px;
            padding: 0.38rem 0.8rem;
            border-radius: 999px;
            background: {t["accent_rgba_12"]};
            border: 1px solid {t["accent_rgba_35"]};
            color: var(--accent-primary);
            font-size: 0.78rem;
            font-weight: 700;
            font-family: 'JetBrains Mono', monospace;
            white-space: nowrap;
        }}
        @keyframes streamPulse {{
            0%, 100% {{ opacity: 1; }}
            50% {{ opacity: 0.45; }}
        }}
        .live-stream-bar {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.8rem;
            flex-wrap: wrap;
            background: {t["accent_rgba_12"]};
            border: 1px solid {t["accent_rgba_35"]};
            border-radius: 12px;
            padding: 0.65rem 1rem;
            margin: 0.5rem 0 0.9rem 0;
            font-size: 0.86rem;
            font-weight: 600;
            color: var(--text-primary);
        }}
        .live-dot {{
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: var(--accent-primary);
            margin-right: 6px;
            animation: streamPulse 1.1s ease-in-out infinite;
        }}
        .telemetry-bar {{
            display: inline-flex;
            align-items: center;
            gap: 10px;
            flex-wrap: wrap;
            background: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: 10px;
            padding: 0.4rem 0.85rem;
            font-size: 0.8rem;
            color: var(--text-secondary);
            font-family: 'JetBrains Mono', monospace;
            margin-bottom: 0.65rem;
        }}
        .telemetry-bar b {{
            color: var(--text-primary);
        }}

        /* Swatch de paleta na página de Aparência */
        .swatch-preview {{
            display: inline-flex;
            align-items: center;
            gap: 8px;
            padding: 6px 12px;
            border-radius: 10px;
            border: 1px solid var(--border-subtle);
            background: var(--bg-surface);
            font-size: 0.85rem;
            font-weight: 600;
            color: var(--text-primary);
        }}
        .swatch-dot {{
            width: 14px;
            height: 14px;
            border-radius: 50%;
            display: inline-block;
        }}

        /* Otimização Mobile (Android / telas <= 768px): empilha layouts principais em 100% e evita cortes */
        @media (max-width: 768px) {{
            .studio-hero {{
                padding: 0.85rem 1rem !important;
                border-radius: 14px !important;
            }}
            .studio-hero-title {{
                font-size: 1.18rem !important;
            }}
            .engine-pill {{
                white-space: normal !important;
                line-height: 1.3 !important;
            }}
            .block-container {{
                padding-top: 0.55rem !important;
                padding-left: 0.65rem !important;
                padding-right: 0.65rem !important;
                padding-bottom: 2.5rem !important;
            }}
            h1 {{
                font-size: 1.32rem !important;
                line-height: 1.22 !important;
                margin-bottom: 0.3rem !important;
            }}
            h2 {{
                font-size: 1.12rem !important;
            }}
            h3, h4 {{
                font-size: 1.02rem !important;
                word-break: normal !important;
                overflow-wrap: break-word !important;
            }}
            /* Por padrão no celular, blocos horizontais empilham em 100% (nunca esmagam painéis ou títulos) */
            div[data-testid="stHorizontalBlock"] {{
                flex-wrap: wrap !important;
                gap: 0.45rem !important;
            }}
            div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {{
                min-width: 100% !important;
                flex: 1 1 100% !important;
            }}
            /* Grade 2×2 confortável APENAS para linhas puras de botões (sem containers aninhados, títulos ou inputs) */
            div[data-testid="stHorizontalBlock"]:not(:has(div[data-testid="stVerticalBlockBorderWrapper"])):not(:has(div[data-testid="stHorizontalBlock"])):not(:has(h1, h2, h3, h4, input, textarea, [data-baseweb="select"], [data-testid="stRadio"])) > div[data-testid="stColumn"] {{
                min-width: 46% !important;
                flex: 1 1 46% !important;
            }}
            .flashcard-box, .flashcard-box-dark {{
                padding: 1rem 0.9rem !important;
                border-radius: 14px !important;
                min-height: 150px !important;
                margin: 0.4rem 0 0.75rem 0 !important;
            }}
            .flashcard-front {{
                font-size: 1rem !important;
                line-height: 1.45 !important;
            }}
            .flashcard-back {{
                margin-top: 1rem !important;
                padding-top: 1rem !important;
                font-size: 0.93rem !important;
            }}
            .flashcard-back table {{
                display: block !important;
                overflow-x: auto !important;
                -webkit-overflow-scrolling: touch;
            }}
            .stButton > button,
            .stDownloadButton > button,
            .stLinkButton > a {{
                min-height: 44px !important;
                height: auto !important;
                font-size: 0.88rem !important;
                padding: 0.48rem 0.65rem !important;
                white-space: normal !important;
                line-height: 1.25 !important;
            }}
            button[data-baseweb="tab"] {{
                font-size: 0.82rem !important;
                padding-left: 8px !important;
                padding-right: 8px !important;
            }}
        }}

        {dark_overrides}
        </style>
        """,
        unsafe_allow_html=True,
    )
