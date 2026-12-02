"""
StockScope UI Components & Theming Module
Provides dark analytical terminal aesthetics, native-safe KPI cards,
status badges, progress bars, error/empty states, and Altair charts.
"""

import html
import textwrap
from typing import Any, List, Optional, Tuple

import altair as alt
import pandas as pd
import streamlit as st

# --- Color Palette Constants ---
COLOR_BG_MAIN = "#0B0F14"
COLOR_BG_SIDEBAR = "#10161D"
COLOR_SURFACE = "#151D27"
COLOR_SURFACE_SEC = "#1B2633"
COLOR_BORDER = "#263241"
COLOR_TEXT_PRIMARY = "#E8EDF3"
COLOR_TEXT_SECONDARY = "#93A1B2"
COLOR_TEXT_MUTED = "#64748B"
COLOR_ACCENT = "#4F8CFF"
COLOR_POSITIVE = "#22C55E"
COLOR_NEGATIVE = "#F05252"
COLOR_WARNING = "#EAB308"

_BADGE_COLOR_MAP = {
    "accent": "blue",
    "positive": "green",
    "negative": "red",
    "warning": "orange",
    "neutral": "gray",
}


def inject_theme_css():
    """Inject scoped institutional dark terminal CSS styles without breaking Streamlit widgets."""
    css = f"""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

    html, body, .stApp {{
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        color: {COLOR_TEXT_PRIMARY};
        background-color: {COLOR_BG_MAIN};
    }}

    /* Preserve Material icon ligatures */
    [data-testid="stIconMaterial"],
    [data-testid="stSidebarCollapseButton"] span,
    .material-symbols-rounded,
    .material-symbols-outlined {{
        font-family: "Material Symbols Rounded", "Material Symbols Outlined", sans-serif !important;
    }}

    /* Responsive main workspace padding */
    .main .block-container {{
        padding-top: 1.25rem;
        padding-bottom: 2.5rem;
        padding-left: 1.75rem;
        padding-right: 1.75rem;
        max-width: 100%;
    }}

    @media (max-width: 960px) {{
        .main .block-container {{
            padding-left: 1rem;
            padding-right: 1rem;
            padding-top: 1rem;
        }}
        .terminal-header {{
            padding: 12px 14px;
        }}
    }}

    /* Sidebar Styling */
    section[data-testid="stSidebar"] {{
        background-color: {COLOR_BG_SIDEBAR} !important;
        border-right: 1px solid {COLOR_BORDER};
    }}

    section[data-testid="stSidebar"] .block-container {{
        padding: 1.1rem 1rem 1.75rem 1rem;
    }}

    /* Segmented Navigation Deck */
    div[data-testid="stSegmentedControl"] {{
        background-color: {COLOR_SURFACE} !important;
        border: 1px solid {COLOR_BORDER} !important;
        border-radius: 8px !important;
        padding: 5px !important;
        gap: 6px !important;
        margin-bottom: 18px !important;
        width: 100% !important;
        flex-wrap: wrap !important;
    }}

    div[data-testid="stSegmentedControl"] button {{
        background-color: transparent !important;
        color: {COLOR_TEXT_SECONDARY} !important;
        border: 1px solid transparent !important;
        border-radius: 6px !important;
        font-family: 'Inter', sans-serif !important;
        font-weight: 600 !important;
        font-size: 0.86rem !important;
        padding: 7px 16px !important;
        transition: all 0.15s ease-in-out !important;
    }}

    div[data-testid="stSegmentedControl"] button:hover {{
        background-color: {COLOR_SURFACE_SEC} !important;
        color: {COLOR_TEXT_PRIMARY} !important;
        border-color: {COLOR_BORDER} !important;
    }}

    div[data-testid="stSegmentedControl"] button[aria-selected="true"] {{
        background-color: {COLOR_ACCENT} !important;
        color: #FFFFFF !important;
        font-weight: 700 !important;
        box-shadow: 0 2px 10px rgba(79, 140, 255, 0.3) !important;
    }}

    /* Native Bordered Cards */
    div[data-testid="stVerticalBlockBorderWrapper"] > div {{
        background-color: {COLOR_SURFACE} !important;
        border: 1px solid {COLOR_BORDER} !important;
        border-radius: 8px !important;
        padding: 14px 16px !important;
    }}

    /* Native Metrics (Tabular Numeric Alignment) */
    div[data-testid="stMetric"] {{
        background-color: transparent !important;
    }}

    div[data-testid="stMetricLabel"] {{
        font-size: 0.74rem !important;
        font-weight: 600 !important;
        text-transform: uppercase !important;
        letter-spacing: 0.05em !important;
        color: {COLOR_TEXT_MUTED} !important;
    }}

    div[data-testid="stMetricValue"] {{
        font-family: 'JetBrains Mono', monospace !important;
        font-size: 1.55rem !important;
        font-weight: 600 !important;
        color: {COLOR_TEXT_PRIMARY} !important;
        font-variant-numeric: tabular-nums !important;
        line-height: 1.2 !important;
    }}

    div[data-testid="stCaption"] {{
        font-size: 0.78rem !important;
        color: {COLOR_TEXT_SECONDARY} !important;
    }}

    /* Terminal Header Box */
    .terminal-header {{
        background-color: {COLOR_SURFACE};
        border: 1px solid {COLOR_BORDER};
        border-radius: 8px;
        padding: 14px 18px;
        margin-bottom: 16px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 12px;
    }}

    .terminal-title-area h1 {{
        font-size: 1.28rem;
        font-weight: 700;
        color: {COLOR_TEXT_PRIMARY};
        margin: 0;
        letter-spacing: -0.02em;
    }}

    .terminal-title-area p {{
        font-size: 0.82rem;
        color: {COLOR_TEXT_SECONDARY};
        margin: 3px 0 0 0;
    }}

    .terminal-badges {{
        display: flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
    }}

    /* Status Badges */
    .status-badge {{
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 3px 8px;
        border-radius: 4px;
        font-size: 0.72rem;
        font-weight: 600;
        letter-spacing: 0.03em;
        text-transform: uppercase;
        font-family: 'JetBrains Mono', monospace;
    }}

    .badge-positive {{
        background-color: rgba(34, 197, 94, 0.12);
        color: {COLOR_POSITIVE};
        border: 1px solid rgba(34, 197, 94, 0.28);
    }}

    .badge-negative {{
        background-color: rgba(240, 82, 82, 0.12);
        color: {COLOR_NEGATIVE};
        border: 1px solid rgba(240, 82, 82, 0.28);
    }}

    .badge-warning {{
        background-color: rgba(234, 179, 8, 0.12);
        color: {COLOR_WARNING};
        border: 1px solid rgba(234, 179, 8, 0.28);
    }}

    .badge-accent {{
        background-color: rgba(79, 140, 255, 0.12);
        color: {COLOR_ACCENT};
        border: 1px solid rgba(79, 140, 255, 0.28);
    }}

    .badge-neutral {{
        background-color: rgba(100, 116, 139, 0.14);
        color: {COLOR_TEXT_SECONDARY};
        border: 1px solid {COLOR_BORDER};
    }}

    .status-dot {{
        width: 6px;
        height: 6px;
        border-radius: 50%;
        display: inline-block;
    }}

    .dot-positive {{ background-color: {COLOR_POSITIVE}; }}
    .dot-negative {{ background-color: {COLOR_NEGATIVE}; }}
    .dot-warning {{ background-color: {COLOR_WARNING}; }}
    .dot-accent {{ background-color: {COLOR_ACCENT}; }}
    .dot-neutral {{ background-color: {COLOR_TEXT_MUTED}; }}

    /* Empty & Error States */
    .empty-state-box {{
        background-color: {COLOR_SURFACE};
        border: 1px dashed {COLOR_BORDER};
        border-radius: 8px;
        padding: 32px 20px;
        text-align: center;
        margin: 12px 0;
    }}

    .empty-state-title {{
        font-size: 0.98rem;
        font-weight: 600;
        color: {COLOR_TEXT_PRIMARY};
        margin-top: 10px;
        margin-bottom: 4px;
    }}

    .empty-state-desc {{
        font-size: 0.82rem;
        color: {COLOR_TEXT_MUTED};
        max-width: 480px;
        margin: 0 auto 10px auto;
        line-height: 1.45;
    }}

    /* DataFrames */
    div[data-testid="stDataFrame"] {{
        border: 1px solid {COLOR_BORDER};
        border-radius: 6px;
        overflow: hidden;
        font-variant-numeric: tabular-nums;
    }}

    /* Buttons */
    .stButton button {{
        background-color: {COLOR_SURFACE_SEC};
        color: {COLOR_TEXT_PRIMARY};
        border: 1px solid {COLOR_BORDER};
        border-radius: 6px;
        font-size: 0.84rem;
        font-weight: 500;
        padding: 6px 14px;
        transition: all 0.15s ease-in-out;
    }}

    .stButton button:hover {{
        background-color: #243242;
        border-color: #3b4d63;
        color: #FFFFFF;
    }}

    .stButton button[kind="primary"] {{
        background-color: {COLOR_ACCENT};
        color: #FFFFFF;
        border-color: {COLOR_ACCENT};
        font-weight: 600;
    }}

    .stButton button[kind="primary"]:hover {{
        background-color: #3b79ea;
        border-color: #3b79ea;
    }}

    /* Scoped Select / Input surfaces (leaves radio/checkbox/date popovers intact) */
    div[data-baseweb="select"] > div,
    .stDateInput div[data-baseweb="input"],
    .stTextInput div[data-baseweb="input"],
    .stNumberInput div[data-baseweb="input"] {{
        background-color: {COLOR_SURFACE_SEC} !important;
        border-color: {COLOR_BORDER} !important;
        color: {COLOR_TEXT_PRIMARY} !important;
    }}

    /* Context Notice */
    .context-notice {{
        background-color: rgba(79, 140, 255, 0.06);
        border: 1px solid rgba(79, 140, 255, 0.22);
        border-radius: 6px;
        padding: 9px 12px;
        font-size: 0.78rem;
        color: {COLOR_TEXT_SECONDARY};
        margin-top: 6px;
        margin-bottom: 14px;
        display: flex;
        align-items: flex-start;
        gap: 8px;
        line-height: 1.45;
    }}

    hr {{
        border: none;
        border-top: 1px solid {COLOR_BORDER};
        margin: 14px 0;
    }}
    </style>
    """
    st.markdown(textwrap.dedent(css).strip(), unsafe_allow_html=True)


def render_sidebar_header():
    """Render StockScope logo, title, and tagline in the sidebar."""
    logo_svg = f"""
    <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 14px;">
        <svg width="28" height="28" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
            <rect width="28" height="28" rx="6" fill="{COLOR_SURFACE}" stroke="{COLOR_BORDER}" stroke-width="1.5"/>
            <path d="M6 20L11 15L15 18L22 9" stroke="{COLOR_ACCENT}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
            <circle cx="22" cy="9" r="2" fill="{COLOR_POSITIVE}"/>
            <path d="M19 9H22V12" stroke="{COLOR_ACCENT}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <div>
            <div style="font-size: 1.08rem; font-weight: 700; color: {COLOR_TEXT_PRIMARY}; letter-spacing: -0.02em; line-height: 1.15;">
                StockScope
            </div>
            <div style="font-size: 0.68rem; font-weight: 500; color: {COLOR_TEXT_MUTED}; letter-spacing: 0.03em; text-transform: uppercase;">
                Market Intelligence
            </div>
        </div>
    </div>
    """
    st.sidebar.markdown(textwrap.dedent(logo_svg).strip(), unsafe_allow_html=True)


def render_sidebar_target_card(is_locked: bool, target_label: str):
    """Render Stockbit window lock status card safely in sidebar."""
    safe_label = html.escape(target_label)
    status_color = COLOR_POSITIVE if is_locked else COLOR_WARNING
    dot_cls = "dot-positive" if is_locked else "dot-warning"
    status_txt = "Stockbit Window Locked" if is_locked else "Stockbit Standby"

    card_html = f"""
    <div style="background-color: {COLOR_SURFACE}; border: 1px solid {COLOR_BORDER}; border-radius: 6px; padding: 12px; margin-bottom: 12px;">
        <div style="font-size: 0.70rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: {COLOR_TEXT_MUTED}; margin-bottom: 6px;">
            Target Capture Window
        </div>
        <div style="font-size: 0.86rem; font-weight: 600; color: {status_color}; display: flex; align-items: center; gap: 6px;">
            <span class="status-dot {dot_cls}"></span>
            {status_txt}
        </div>
        <div style="font-size: 0.72rem; color: {COLOR_TEXT_MUTED}; margin-top: 4px; word-break: break-word;">
            {safe_label}
        </div>
    </div>
    """
    st.sidebar.markdown(textwrap.dedent(card_html).strip(), unsafe_allow_html=True)


def render_sidebar_footer(
    db_connected: bool,
    scheduler_running: bool,
    run_count: int = 0,
    stockbit_locked: bool = False,
    timezone_label: str = "WITA",
):
    """Render concise system telemetry badges at the bottom of the sidebar."""
    with st.sidebar:
        st.divider()
        st.caption("SYSTEM TELEMETRY")
        if stockbit_locked:
            st.badge("Target: Stockbit Locked", color="green")
        else:
            st.badge("Target: Standby", color="orange")

        if db_connected:
            st.badge("Warehouse: Connected", color="green")
        else:
            st.badge("Warehouse: Offline", color="red")

        if not scheduler_running:
            st.badge("Scheduler: Stopped", color="gray")
        elif run_count == 0:
            st.badge("Scheduler: Waiting", color="orange")
        else:
            st.badge(f"Scheduler: Active ({run_count})", color="blue")

        st.caption(f"Mode: Visual Capture | {timezone_label}")


def render_page_header(
    title: str,
    subtitle: str,
    badges: Optional[List[Tuple[str, str]]] = None,
):
    """Render top terminal header with safely escaped title, subtitle, and status pills."""
    badges_html = ""
    if badges:
        for text, b_type in badges:
            safe_text = html.escape(text)
            safe_type = b_type if b_type in _BADGE_COLOR_MAP else "neutral"
            badges_html += (
                f'<span class="status-badge badge-{safe_type}">'
                f'<span class="status-dot dot-{safe_type}"></span>{safe_text}</span>'
            )

    header_html = f"""
    <div class="terminal-header">
        <div class="terminal-title-area">
            <h1>{html.escape(title)}</h1>
            <p>{html.escape(subtitle)}</p>
        </div>
        <div class="terminal-badges">
            {badges_html}
        </div>
    </div>
    """
    st.markdown(textwrap.dedent(header_html).strip(), unsafe_allow_html=True)


def render_section_header(title: str, subtitle: str = "", badge_text: Optional[str] = None, badge_type: str = "neutral"):
    """Render a consistent card/section header using native Streamlit widgets."""
    if badge_text:
        col_t, col_b = st.columns([0.75, 0.25])
        with col_t:
            st.markdown(f"**{title}**")
        with col_b:
            st.badge(badge_text, color=_BADGE_COLOR_MAP.get(badge_type, "gray"))
    else:
        st.markdown(f"**{title}**")
    if subtitle:
        st.caption(subtitle)


def render_kpi_card(
    label: str,
    value: Any,
    subtext: str = "",
    status: str = "neutral",
    badge: Optional[str] = None,
):
    """Render an institutional KPI card purely with native Streamlit widgets (zero raw HTML)."""
    with st.container(border=True):
        if badge:
            top_l, top_r = st.columns([0.65, 0.35])
            with top_l:
                st.caption(label.upper())
            with top_r:
                st.badge(badge, color=_BADGE_COLOR_MAP.get(status, "gray"))
            st.metric(label=label.upper(), value=str(value), label_visibility="collapsed")
        else:
            st.metric(label=label.upper(), value=str(value))
        if subtext:
            st.caption(subtext)


def render_quality_progress(valid_count: int, review_count: int, invalid_count: int):
    """Render Data Warehouse Validity progress bar using native Streamlit widgets."""
    total = valid_count + review_count + invalid_count
    if total <= 0:
        st.info("Belum ada data tervalidasi di warehouse. Jalankan capture untuk mulai menghitung metrik validitas.")
        return

    ratio = valid_count / total
    st.progress(ratio, text=f"Validitas Skema Data: {ratio * 100:.1f}% ({valid_count:,} dari {total:,} record)")

    q_c1, q_c2, q_c3 = st.columns(3)
    with q_c1:
        st.metric(label="Valid", value=f"{valid_count:,}")
    with q_c2:
        st.metric(label="Perlu Review", value=f"{review_count:,}")
    with q_c3:
        st.metric(label="Invalid", value=f"{invalid_count:,}")


def render_empty_state(
    title: str,
    description: str,
    hint: Optional[str] = None,
):
    """Render an informative empty state card with safely escaped strings."""
    safe_title = html.escape(title)
    safe_desc = html.escape(description)
    hint_html = (
        f'<div style="font-size: 0.78rem; font-family: monospace; color: {COLOR_ACCENT}; margin-top: 8px;">'
        f'Langkah berikut: {html.escape(hint)}</div>'
        if hint
        else ""
    )

    empty_html = f"""
    <div class="empty-state-box">
        <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="{COLOR_TEXT_MUTED}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" style="margin: 0 auto; opacity: 0.85;">
            <rect x="2" y="3" width="20" height="14" rx="2" ry="2"></rect>
            <line x1="8" y1="21" x2="16" y2="21"></line>
            <line x1="12" y1="17" x2="12" y2="21"></line>
        </svg>
        <div class="empty-state-title">{safe_title}</div>
        <div class="empty-state-desc">{safe_desc}</div>
        {hint_html}
    </div>
    """
    st.markdown(textwrap.dedent(empty_html).strip(), unsafe_allow_html=True)


def render_error_state(title: str, message: str, hint: Optional[str] = None):
    """Render an informative, user-safe error state without leaking raw stacktraces."""
    with st.container(border=True):
        st.error(f"**{title}** — {message}")
        if hint:
            st.caption(f"Saran: {hint}")


def render_context_notice(text: str):
    """Render a subtle analytical disclaimer banner."""
    safe_text = html.escape(text)
    notice_html = f"""
    <div class="context-notice">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="{COLOR_ACCENT}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink: 0; margin-top: 2px;">
            <circle cx="12" cy="12" r="10"></circle>
            <line x1="12" y1="16" x2="12" y2="12"></line>
            <line x1="12" y1="8" x2="12.01" y2="8"></line>
        </svg>
        <div>{safe_text}</div>
    </div>
    """
    st.markdown(textwrap.dedent(notice_html).strip(), unsafe_allow_html=True)


# --- Altair Chart Builders ---

def build_capture_activity_chart(act_df: pd.DataFrame, tz_label: str = "WITA") -> alt.Chart:
    """Build capture job timeline bar chart from actual CaptureJob rows."""
    df = act_df.copy()
    df["time_bin"] = pd.to_datetime(df["captured_at"]).dt.floor("5min")
    timeline = df.groupby(["time_bin", "status"]).size().reset_index(name="count")

    return (
        alt.Chart(timeline)
        .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
        .encode(
            x=alt.X("time_bin:T", title=f"Waktu Capture ({tz_label})", axis=alt.Axis(format="%m-%d %H:%M", grid=False)),
            y=alt.Y("count:Q", title="Jumlah Job", axis=alt.Axis(tickMinStep=1)),
            color=alt.Color(
                "status:N",
                scale=alt.Scale(
                    domain=["completed", "failed", "processing", "pending"],
                    range=[COLOR_POSITIVE, COLOR_NEGATIVE, COLOR_ACCENT, COLOR_WARNING],
                ),
                legend=alt.Legend(title="Status Job", orient="top"),
            ),
            tooltip=["time_bin:T", "status:N", "count:Q"],
        )
        .properties(height=240)
        .configure_view(strokeWidth=0)
        .configure_axis(
            labelColor=COLOR_TEXT_SECONDARY,
            titleColor=COLOR_TEXT_MUTED,
            domainColor=COLOR_BORDER,
        )
    )


def build_broker_comparison_chart(comp_df: pd.DataFrame) -> alt.Chart:
    """Build grouped horizontal bar chart comparing Buyer vs Seller lot volume per broker."""
    return (
        alt.Chart(comp_df)
        .mark_bar(cornerRadiusTopRight=3, cornerRadiusBottomRight=3)
        .encode(
            y=alt.Y("broker_code:N", title="Kode Broker", sort="-x"),
            x=alt.X("total_lot:Q", title="Total Volume (Lots)", axis=alt.Axis(format="~s")),
            yOffset="side:N",
            color=alt.Color(
                "side:N",
                scale=alt.Scale(
                    domain=["buyer", "seller"],
                    range=[COLOR_POSITIVE, COLOR_NEGATIVE],
                ),
                legend=alt.Legend(title="Kategori", orient="top"),
            ),
            tooltip=[
                alt.Tooltip("broker_code:N", title="Broker"),
                alt.Tooltip("side:N", title="Kategori"),
                alt.Tooltip("total_lot:Q", title="Total Lot", format=","),
                alt.Tooltip("total_val:Q", title="Total Val", format=",.0f"),
                alt.Tooltip("avg_price:Q", title="Avg Price", format=",.0f"),
            ],
        )
        .properties(height=300)
        .configure_view(strokeWidth=0)
        .configure_axis(
            labelColor=COLOR_TEXT_SECONDARY,
            titleColor=COLOR_TEXT_MUTED,
            domainColor=COLOR_BORDER,
        )
    )


def build_broker_butterfly_chart(
    buyers_df: pd.DataFrame,
    sellers_df: pd.DataFrame,
    metric_label: str = "Value",
) -> alt.HConcatChart:
    """
    Build a diverging butterfly bar chart modeled on Reference PDF Gambar 4.5:
    Buyers extend left in green, Sellers extend right in red, with value/lot labels.
    """
    max_buy = float(buyers_df["metric_val"].max()) if not buyers_df.empty else 0.0
    max_sell = float(sellers_df["metric_val"].max()) if not sellers_df.empty else 0.0
    max_scale = max(max_buy, max_sell, 1.0) * 1.25
    row_count = max(len(buyers_df), len(sellers_df), 1)
    chart_height = max(180, min(380, row_count * 30 + 36))

    if not buyers_df.empty:
        buy_base = alt.Chart(buyers_df).encode(
            y=alt.Y(
                "broker_code:N",
                sort=alt.EncodingSortField(field="rank", order="ascending"),
                axis=alt.Axis(title=None, ticks=False, domain=False, labelPadding=8, labelFontWeight="bold"),
            )
        )
        buy_bars = buy_base.mark_bar(color=COLOR_POSITIVE, cornerRadiusTopLeft=3, cornerRadiusBottomLeft=3, size=18).encode(
            x=alt.X(
                "metric_val:Q",
                scale=alt.Scale(domain=[0, max_scale], reverse=True),
                axis=alt.Axis(title=f"Buy ({metric_label})", format="~s", grid=False),
            ),
            tooltip=[
                alt.Tooltip("broker_code:N", title="Buyer"),
                alt.Tooltip("label:N", title=metric_label),
                alt.Tooltip("lot:Q", title="Lot", format=","),
                alt.Tooltip("avg_price:Q", title="Avg", format=",.0f"),
            ],
        )
        buy_text = buy_base.mark_text(align="right", dx=-6, color=COLOR_TEXT_SECONDARY, fontSize=11).encode(
            x=alt.X("metric_val:Q", scale=alt.Scale(domain=[0, max_scale], reverse=True)),
            text="label:N",
        )
        left_chart = (buy_bars + buy_text).properties(width=340, height=chart_height, title="Buy")
    else:
        left_chart = (
            alt.Chart(pd.DataFrame({"msg": ["Tidak ada data Buyer"]}))
            .mark_text(color=COLOR_TEXT_MUTED, size=12)
            .encode(text="msg:N")
            .properties(width=340, height=chart_height, title="Buy")
        )

    if not sellers_df.empty:
        sell_base = alt.Chart(sellers_df).encode(
            y=alt.Y(
                "broker_code:N",
                sort=alt.EncodingSortField(field="rank", order="ascending"),
                axis=alt.Axis(title=None, orient="right", ticks=False, domain=False, labelPadding=8, labelFontWeight="bold"),
            )
        )
        sell_bars = sell_base.mark_bar(color=COLOR_NEGATIVE, cornerRadiusTopRight=3, cornerRadiusBottomRight=3, size=18).encode(
            x=alt.X(
                "metric_val:Q",
                scale=alt.Scale(domain=[0, max_scale]),
                axis=alt.Axis(title=f"Sell ({metric_label})", format="~s", grid=False),
            ),
            tooltip=[
                alt.Tooltip("broker_code:N", title="Seller"),
                alt.Tooltip("label:N", title=metric_label),
                alt.Tooltip("lot:Q", title="Lot", format=","),
                alt.Tooltip("avg_price:Q", title="Avg", format=",.0f"),
            ],
        )
        sell_text = sell_base.mark_text(align="left", dx=6, color=COLOR_TEXT_SECONDARY, fontSize=11).encode(
            x=alt.X("metric_val:Q", scale=alt.Scale(domain=[0, max_scale])),
            text="label:N",
        )
        right_chart = (sell_bars + sell_text).properties(width=340, height=chart_height, title="Sell")
    else:
        right_chart = (
            alt.Chart(pd.DataFrame({"msg": ["Tidak ada data Seller"]}))
            .mark_text(color=COLOR_TEXT_MUTED, size=12)
            .encode(text="msg:N")
            .properties(width=340, height=chart_height, title="Sell")
        )

    return (
        alt.hconcat(left_chart, right_chart, spacing=10)
        .resolve_scale(y="independent")
        .configure_view(strokeWidth=0)
        .configure_title(color=COLOR_TEXT_SECONDARY, fontSize=12, anchor="middle")
        .configure_axis(
            labelColor=COLOR_TEXT_PRIMARY,
            titleColor=COLOR_TEXT_MUTED,
            domainColor=COLOR_BORDER,
        )
    )


def build_broker_trend_chart(trend_df: pd.DataFrame, tz_label: str = "WITA") -> alt.Chart:
    """Build multi-timestamp trend chart of signed net lot volume per broker."""
    return (
        alt.Chart(trend_df)
        .mark_line(point=True, strokeWidth=2)
        .encode(
            x=alt.X("capture_timestamp:T", title=f"Waktu Capture ({tz_label})", axis=alt.Axis(format="%m-%d %H:%M", grid=False)),
            y=alt.Y("signed_lot:Q", title="Net Lot (+Buyer / -Seller)", axis=alt.Axis(format="~s")),
            color=alt.Color("broker_code:N", legend=alt.Legend(title="Kode Broker", orient="top")),
            tooltip=[
                alt.Tooltip("capture_timestamp:T", title="Timestamp", format="%Y-%m-%d %H:%M:%S"),
                alt.Tooltip("broker_code:N", title="Broker"),
                alt.Tooltip("side:N", title="Kategori"),
                alt.Tooltip("lot:Q", title="Lot", format=","),
            ],
        )
        .properties(height=280)
        .configure_view(strokeWidth=0)
        .configure_axis(
            labelColor=COLOR_TEXT_SECONDARY,
            titleColor=COLOR_TEXT_MUTED,
            domainColor=COLOR_BORDER,
        )
    )
