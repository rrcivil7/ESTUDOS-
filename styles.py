import streamlit as st


def inject_custom_css():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

        :root {
            --bg-main: #F4F7FB;
            --bg-card: #FFFFFF;
            --bg-sidebar: #0F172A;
            --text-primary: #0F172A;
            --text-secondary: #475569;
            --accent-primary: #0284C7;
            --accent-secondary: #0EA5E9;
            --accent-success: #10B981;
            --accent-warning: #F59E0B;
            --accent-danger: #EF4444;
            --border-subtle: #E2E8F0;
            --shadow-sm: 0 1px 3px rgba(15, 23, 42, 0.05), 0 1px 2px rgba(15, 23, 42, 0.03);
            --shadow-md: 0 10px 25px -5px rgba(15, 23, 42, 0.07), 0 8px 10px -6px rgba(15, 23, 42, 0.03);
        }

        html, body, [class*="css"] {
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
        }

        .stApp {
            background-color: var(--bg-main);
            color: var(--text-primary);
        }

        /* Sidebar Dark Clinical Theme */
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0F172A 0%, #1E293B 100%) !important;
            border-right: 1px solid #334155;
        }
        section[data-testid="stSidebar"] * {
            color: #E2E8F0 !important;
        }
        section[data-testid="stSidebar"] .stSelectbox div[data-baseweb="select"] > div,
        section[data-testid="stSidebar"] .stTextInput input,
        section[data-testid="stSidebar"] .stNumberInput input {
            background-color: #1E293B !important;
            border-color: #334155 !important;
            color: #F8FAFC !important;
        }
        section[data-testid="stSidebar"] hr {
            border-color: #334155 !important;
        }

        /* Headers */
        h1 {
            font-size: 1.9rem !important;
            font-weight: 800 !important;
            color: #0F172A !important;
            letter-spacing: -0.03em !important;
            margin-bottom: 0.25rem !important;
        }
        h2, h3 {
            color: #0F172A !important;
            font-weight: 700 !important;
            letter-spacing: -0.02em !important;
        }

        /* Elevated Cards */
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background-color: var(--bg-card);
            border: 1px solid var(--border-subtle) !important;
            border-radius: 16px !important;
            box-shadow: var(--shadow-sm);
            transition: transform 0.15s ease, box-shadow 0.15s ease;
        }

        /* KPI Metric Card */
        .kpi-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 16px;
            padding: 1.15rem 1.25rem;
            box-shadow: var(--shadow-sm);
            display: flex;
            flex-direction: column;
            gap: 0.35rem;
        }
        .kpi-label {
            font-size: 0.78rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #64748B;
        }
        .kpi-value {
            font-size: 1.75rem;
            font-weight: 800;
            color: #0F172A;
            line-height: 1.1;
        }
        .kpi-sub {
            font-size: 0.82rem;
            color: #0284C7;
            font-weight: 600;
        }

        /* Flashcard Interactive Surface (Light & Dark Anki-faithful) */
        .flashcard-box {
            background: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-radius: 20px;
            padding: 2rem 2rem;
            box-shadow: var(--shadow-md);
            min-height: 220px;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: stretch;
            margin: 0.75rem 0 1.25rem 0;
            color: #0F172A;
        }
        .flashcard-box-dark {
            background: #1E293B;
            border: 1px solid #334155;
            border-radius: 20px;
            padding: 2rem 2rem;
            box-shadow: var(--shadow-md);
            min-height: 220px;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: stretch;
            margin: 0.75rem 0 1.25rem 0;
            color: #F1F5F9;
        }
        .flashcard-badge {
            align-self: center;
            display: inline-block;
            background: rgba(2, 132, 199, 0.14);
            color: #0284C7;
            font-size: 0.74rem;
            font-weight: 700;
            padding: 0.25rem 0.75rem;
            border-radius: 999px;
            margin-bottom: 1rem;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        .flashcard-front {
            font-size: 1.15rem;
            font-weight: 500;
            line-height: 1.55;
            text-align: center;
        }
        .flashcard-back {
            margin-top: 1.5rem;
            padding-top: 1.5rem;
            border-top: 2px dashed rgba(148, 163, 184, 0.45);
            font-size: 1rem;
            line-height: 1.55;
            width: 100%;
        }
        .cloze-blank {
            background: #DBEAFE;
            color: #1D4ED8;
            font-weight: 700;
            padding: 0.1rem 0.45rem;
            border-radius: 6px;
            font-family: 'JetBrains Mono', monospace;
        }
        .cloze-revealed {
            background: #D1FAE5;
            color: #065F46;
            font-weight: 700;
            padding: 0.1rem 0.45rem;
            border-radius: 6px;
        }

        /* Status Pills */
        .status-pill-online {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(16, 185, 129, 0.15);
            color: #10B981 !important;
            border: 1px solid rgba(16, 185, 129, 0.35);
            padding: 0.25rem 0.7rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
        }
        .status-pill-offline {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(245, 158, 11, 0.15);
            color: #F59E0B !important;
            border: 1px solid rgba(245, 158, 11, 0.35);
            padding: 0.25rem 0.7rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
        }

        /* Buttons */
        button[kind="primary"] {
            background: linear-gradient(135deg, #0284C7 0%, #0369A1 100%) !important;
            color: #FFFFFF !important;
            border: none !important;
            border-radius: 10px !important;
            font-weight: 600 !important;
            box-shadow: 0 2px 6px rgba(2, 132, 199, 0.25);
            transition: all 0.15s ease !important;
        }
        button[kind="primary"]:hover {
            background: linear-gradient(135deg, #0369A1 0%, #075985 100%) !important;
            box-shadow: 0 4px 12px rgba(2, 132, 199, 0.35);
            transform: translateY(-1px);
        }
        button[kind="secondary"] {
            border-radius: 10px !important;
            font-weight: 600 !important;
        }

        /* Tabs */
        button[data-baseweb="tab"] {
            font-weight: 600 !important;
            font-size: 0.92rem !important;
            color: #64748B !important;
        }
        button[data-baseweb="tab"][aria-selected="true"] {
            color: #0284C7 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
