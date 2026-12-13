"""Design system sóbrio (claro/escuro, 1 cor de destaque, layout vertical mobile-first)."""
from __future__ import annotations

import re

import streamlit as st

DEFAULT_ACCENT = "#0284C7"
ACCENT_PRESETS: dict[str, str] = {
    "Azul clínico": "#0284C7",
    "Verde petróleo": "#0F766E",
    "Grafite": "#334155",
    "Índigo": "#4338CA",
    "Âmbar": "#B45309",
}
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def sanitize_accent(color: str | None) -> str:
    val = str(color or "").strip()
    return val if _HEX_RE.fullmatch(val) else DEFAULT_ACCENT


def get_palette(dark: bool = False, accent: str | None = None) -> dict[str, str]:
    acc = sanitize_accent(accent)
    if dark:
        return {
            "bg": "#0B1220",
            "surface": "#111827",
            "surface_alt": "#1F2937",
            "text": "#F8FAFC",
            "muted": "#94A3B8",
            "border": "#263244",
            "accent": acc,
        }
    return {
        "bg": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_alt": "#F1F5F9",
        "text": "#0F172A",
        "muted": "#475569",
        "border": "#E2E8F0",
        "accent": acc,
    }


def build_theme_css(dark: bool = False, accent: str | None = None) -> str:
    p = get_palette(dark=dark, accent=accent)
    tpl = """
    <style>
      :root {
        --est-bg: %%BG%%;
        --est-surface: %%SURFACE%%;
        --est-surface-alt: %%SURFACE_ALT%%;
        --est-text: %%TEXT%%;
        --est-muted: %%MUTED%%;
        --est-border: %%BORDER%%;
        --est-accent: %%ACCENT%%;
      }
      .stApp {
        background-color: var(--est-bg);
        color: var(--est-text);
      }
      section[data-testid="stSidebar"] {
        background-color: var(--est-surface);
        border-right: 1px solid var(--est-border);
      }
      .block-container {
        max-width: 1080px;
        padding-top: 1.5rem;
        padding-bottom: 3rem;
      }
      .stButton > button, .stDownloadButton > button {
        white-space: normal !important;
        word-break: break-word;
        line-height: 1.25;
        min-height: 40px;
        border-radius: 8px;
        font-weight: 500;
      }
      .stButton > button[kind="primary"] {
        background-color: var(--est-accent);
        border-color: var(--est-accent);
        color: #FFFFFF;
      }
      div[data-testid="stMetric"] {
        background: var(--est-surface);
        border: 1px solid var(--est-border);
        border-radius: 10px;
        padding: 12px 14px;
      }
      .est-card {
        background: var(--est-surface);
        border: 1px solid var(--est-border);
        border-radius: 10px;
        padding: 14px 16px;
        margin-bottom: 10px;
      }
      .est-muted {
        color: var(--est-muted);
        font-size: 0.88rem;
      }
      @media (max-width: 768px) {
        .block-container {
          padding-left: 0.75rem;
          padding-right: 0.75rem;
          padding-top: 0.9rem;
        }
        div[data-testid="stHorizontalBlock"] {
          gap: 0.5rem;
        }
        .stButton > button, .stDownloadButton > button {
          width: 100%;
          min-height: 44px;
          font-size: 0.94rem;
        }
      }
    </style>
    """
    return (
        tpl.replace("%%BG%%", p["bg"])
        .replace("%%SURFACE%%", p["surface"])
        .replace("%%SURFACE_ALT%%", p["surface_alt"])
        .replace("%%TEXT%%", p["text"])
        .replace("%%MUTED%%", p["muted"])
        .replace("%%BORDER%%", p["border"])
        .replace("%%ACCENT%%", p["accent"])
    )


def apply_theme(dark: bool = False, accent: str | None = None) -> dict[str, str]:
    st.markdown(build_theme_css(dark=dark, accent=accent), unsafe_allow_html=True)
    return get_palette(dark=dark, accent=accent)
