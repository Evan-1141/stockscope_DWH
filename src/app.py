"""
StockScope — Market Intelligence Dashboard
Visual data capture & warehouse analytics terminal for Indonesian stock market data.
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import altair as alt
import pandas as pd
import streamlit as st

# Ensure project root is importable when running `streamlit run src/app.py`
PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.capture import (
    capture_orderbook,
    find_stockbit_window,
    get_all_visible_windows,
    get_foreground_window_title,
)
from src.uia_stockbit import probe_stockbit_connection
from src.uia_capture import persist_uia_broker_summary
from src.config import (
    ACTIVE_PREPROCESSING_STRATEGY,
    BROKER_SUMMARY_ROI,
    CAPTURE_INTERVAL_SECONDS,
    CONFIDENCE_THRESHOLD,
    DB_HOST,
    DB_NAME,
    DB_PORT,
    DB_USER,
    ORDERBOOK_ROI,
    PREPROCESSING_STRATEGIES,
    TIMEZONE,
    TIMEZONE_LABEL,
    get_emiten_list,
    setup_logging,
)
from src.dashboard_service import (
    broker_records_to_df,
    build_export_dataframe,
    compute_broker_kpis,
    compute_warehouse_validity,
    dataframe_to_excel_bytes,
    filter_broker_summary_df,
    format_broker_display_table,
    format_idr_value,
    get_symbol_choices,
    orderbook_records_to_df,
    prepare_broker_comparison_df,
    prepare_broker_trend_df,
    prepare_butterfly_chart_data,
    summarize_job_message,
)
from src.database import (
    cleanup_stuck_processing_jobs,
    delete_failed_jobs,
    delete_legacy_non_uia_jobs,
    get_broker_summary_by_job,
    get_capture_activity_data,
    get_capture_history,
    get_job_audit_logs,
    get_overview_stats,
    get_saved_broker_summary_jobs,
    get_session_history,
    get_stocks_captured_summary,
    get_table_row_counts,
    init_database,
    query_broker_summary_range,
    query_orderbook_range,
    test_connection,
)
from src.idx_tickers import IDX_MASTER_TICKERS, get_company_name, search_idx_tickers
from src.ocr import detect_text
from src.scheduler import scheduler
from src.ui_components import (
    COLOR_BORDER,
    COLOR_NEGATIVE,
    COLOR_POSITIVE,
    COLOR_TEXT_MUTED,
    COLOR_TEXT_SECONDARY,
    build_broker_butterfly_chart,
    build_broker_comparison_chart,
    build_broker_trend_chart,
    build_capture_activity_chart,
    inject_theme_css,
    render_context_notice,
    render_empty_state,
    render_error_state,
    render_kpi_card,
    render_page_header,
    render_quality_progress,
    render_section_header,
    render_sidebar_footer,
    render_sidebar_header,
    render_sidebar_target_card,
)

logger = setup_logging("stockscope.dashboard")

# --- Page Configuration ---
st.set_page_config(
    page_title="StockScope | Market Intelligence",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_theme_css()


# --- Cached Data Loaders & Helpers ---
def check_database_status(force: bool = False) -> bool:
    """Check MySQL connectivity with 30s session cache to keep tab switching instant."""
    now = datetime.now()
    if not force and "db_connected" in st.session_state:
        last_check = st.session_state.get("db_last_checked")
        if last_check and (now - last_check).total_seconds() < 30:
            return bool(st.session_state.db_connected)

    try:
        is_ok = test_connection()
        st.session_state.db_connected = is_ok
        st.session_state.db_last_checked = now
        if is_ok:
            st.session_state.pop("db_error", None)
        return is_ok
    except Exception as exc:
        st.session_state.db_connected = False
        st.session_state.db_error = str(exc)
        st.session_state.db_last_checked = now
        return False


if "db_connected" not in st.session_state:
    check_database_status()


@st.cache_data(ttl=15)
def load_overview_metrics() -> Optional[Dict[str, Any]]:
    try:
        return get_overview_stats()
    except Exception as exc:
        logger.error(f"Failed loading overview metrics: {exc}")
        return None


@st.cache_data(ttl=60)
def load_symbol_list(db_ok: bool) -> List[str]:
    return get_symbol_choices(db_ok)


@st.cache_data(ttl=15)
def load_orderbook_cached(symbol: str, start_iso: str, end_iso: str) -> pd.DataFrame:
    s = datetime.fromisoformat(start_iso)
    e = datetime.fromisoformat(end_iso)
    return orderbook_records_to_df(query_orderbook_range(symbol, s, e, limit=1500))


@st.cache_data(ttl=15)
def load_broker_cached(
    symbol: str,
    start_iso: str,
    end_iso: str,
    transaction_mode: Optional[str] = None,
) -> pd.DataFrame:
    s = datetime.fromisoformat(start_iso)
    e = datetime.fromisoformat(end_iso)
    return broker_records_to_df(
        query_broker_summary_range(symbol, s, e, limit=2500, transaction_mode=transaction_mode)
    )


@st.cache_data(ttl=15)
def load_history_cached(limit: int = 100) -> List[Dict[str, Any]]:
    return get_capture_history(limit=limit)


@st.cache_data(ttl=15)
def load_session_history_cached(limit: int = 25) -> List[Dict[str, Any]]:
    return get_session_history(limit=limit)


@st.cache_data(ttl=15)
def load_saved_broker_jobs_cached(
    emiten: Optional[str] = None,
    transaction_mode: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    return get_saved_broker_summary_jobs(emiten=emiten, transaction_mode=transaction_mode, limit=limit)


@st.cache_data(ttl=15)
def load_broker_by_job_cached(job_id: int) -> pd.DataFrame:
    return broker_records_to_df(get_broker_summary_by_job(job_id))


@st.cache_data(ttl=15)
def load_stocks_captured_cached() -> List[Dict[str, Any]]:
    return get_stocks_captured_summary()


def _legacy_ocr_batch_capture_disabled(key_prefix: str) -> None:
    """Execute a one-shot capture cycle with explicit progress bar and status feedback."""
    with st.status("Menjalankan capture visual...", expanded=True) as status_box:
        prog = st.progress(15, text="Memverifikasi jendela Stockbit...")
        res = scheduler.run_once()
        prog.progress(100, text="Selesai memproses siklus capture.")
        st.cache_data.clear()

        if res.get("status") == "completed":
            status_box.update(
                label=f"Capture berhasil ({res.get('completed', 0)}/{res.get('total', 0)} job selesai)",
                state="complete",
                expanded=False,
            )
            st.toast("Snapshot berhasil disimpan ke warehouse.", icon="✅")
            st.rerun()
        else:
            err_detail = res.get("error") or f"{res.get('failed', 0)} job gagal dijalankan."
            status_box.update(label="Capture mengalami kegagalan", state="error", expanded=True)
            render_error_state(
                title="Capture Tidak Dapat Diselesaikan",
                message=err_detail,
                hint="Pastikan jendela browser Stockbit terbuka dan tidak diminimize, lalu cek tab Capture History.",
            )


def get_uia_stockbit_status(force: bool = False) -> Dict[str, Any]:
    """Read a distinct Stockbit browser window; never inspect the Streamlit tab."""
    if force or "uia_stockbit_status" not in st.session_state:
        st.session_state.uia_stockbit_status = probe_stockbit_connection()
    return st.session_state.uia_stockbit_status


def run_manual_capture_with_progress(
    key_prefix: str,
    ticker: str,
    source_trade_date=None,
    transaction_mode: str = "net",
) -> None:
    """Read, validate, and persist one user-confirmed UIA Broker Summary snapshot."""
    with st.status(f"Mengambil Broker Summary UIA untuk {ticker or 'ticker belum diisi'}...", expanded=True) as status_box:
        result = get_uia_stockbit_status(force=True)
        st.session_state.uia_last_capture = {"ticker": ticker, **result}
        if result["validation_status"] == "STRUCTURE_VALID__DISPLAY_COMPARISON_REQUIRED":
            persisted = persist_uia_broker_summary(
                result, ticker, source_trade_date=source_trade_date,
                transaction_mode=transaction_mode,
            )
            st.session_state.uia_last_persist = persisted
            if persisted["success"]:
                st.cache_data.clear()
                label = (
                    f"Snapshot sama sudah ada pada job #{persisted['job_id']}; duplikasi dilewati."
                    if persisted["deduplicated"]
                    else f"{persisted['records_saved']} baris UIA disimpan pada job #{persisted['job_id']}."
                )
                status_box.update(label=label, state="complete", expanded=True)
                st.success(
                    f"Sumber UIA tersimpan: {persisted['valid_records']} valid, "
                    f"{persisted['review_records']} perlu review."
                )
            else:
                status_box.update(label="Capture UIA tidak disimpan", state="error", expanded=True)
                render_error_state("Penyimpanan UIA Gagal", persisted["error"], "Periksa ticker, koneksi MySQL, dan struktur Broker Summary.")
        else:
            status_box.update(label="Capture UIA ditolak / belum tervalidasi", state="error", expanded=True)
            render_error_state(
                title="Broker Summary Belum Dapat Dicapture",
                message=result.get("error") or "Struktur tabel belum memenuhi kontrak UIA.",
                hint="Buka Stockbit di jendela browser lain, login, tampilkan Broker Summary, dan jangan minimize browser.",
            )


def render_uia_connection_status(status: Dict[str, Any]) -> None:
    """Present evidence from the read-only UIA probe in the Streamlit dashboard."""
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Jendela Stockbit", "Ditemukan" if status.get("browser_found") else "Tidak ditemukan")
    c2.metric("Broker Summary", "Terdeteksi" if status.get("broker_summary_detected") else "Tidak terdeteksi")
    c3.metric("Baris UIA", str(status.get("rows_extracted", 0)))
    c4.metric("Validasi", str(status.get("validation_status", "NOT_VALIDATED")))
    if status.get("window_title"):
        st.caption(f"Target UIA: {status['window_title']} | foreground: {status.get('is_foreground', False)}")
    if status.get("error"):
        render_error_state(
            "Diagnostik Koneksi Stockbit", status["error"],
            "Gunakan browser/jendela lain untuk Stockbit (bukan tab localhost), login, buka Broker Summary, dan jangan minimize jendela.",
        )
    elif status.get("records"):
        preview = []
        for record in status["records"][:10]:
            preview.append({
                "Buy broker": record["buy"]["broker_code"], "Buy value": record["buy"]["value"],
                "Buy lot": record["buy"]["lot"], "Buy avg": record["buy"]["avg_price"],
                "Sell broker": record["sell"]["broker_code"], "Sell value": record["sell"]["value"],
                "Sell lot": record["sell"]["lot"], "Sell avg": record["sell"]["avg_price"],
            })
        st.dataframe(pd.DataFrame(preview), use_container_width=True, hide_index=True)
        st.warning("Struktur UIA valid bukan bukti akurasi visual. Cocokkan baris di atas dengan tabel Stockbit sebelum mengaktifkan batch.")


# --- Evaluate Target Window & Scheduler State ---
uia_status = get_uia_stockbit_status()
stockbit_detection_error = uia_status.get("error")
stockbit_window_obj = None
is_stockbit_locked = bool(uia_status.get("browser_found"))
sched_stats = scheduler.stats
stockbit_target_label = (
    f"UIA: {str(uia_status.get('window_title') or '')[:42]}"
    if is_stockbit_locked else "Menunggu jendela Stockbit terpisah"
)


# --- Sidebar Control Deck ---
render_sidebar_header()

with st.sidebar:
    c_ref, c_lbl = st.columns([0.32, 0.68])
    with c_ref:
        if st.button("↻", help="Perbarui deteksi jendela Stockbit", key="sidebar_refresh_stockbit", use_container_width=True):
            st.rerun()
    with c_lbl:
        st.caption("Periksa ulang kunci jendela")

    render_sidebar_target_card(is_stockbit_locked, stockbit_target_label)
    st.caption(
        f"Broker Summary: {'terdeteksi' if uia_status.get('broker_summary_detected') else 'belum terdeteksi'} "
        f"| Baris UIA: {uia_status.get('rows_extracted', 0)}"
    )
    st.caption(f"Validasi: {uia_status.get('validation_status', 'NOT_VALIDATED')}")

    if not is_stockbit_locked and not stockbit_detection_error:
        st.caption("Buka Stockbit di jendela browser terpisah, lalu tekan ↻.")

    if st.button("Periksa UIA", type="primary", use_container_width=True, key="sidebar_quick_snap"):
        get_uia_stockbit_status(force=True)
        st.rerun()

render_sidebar_footer(
    db_connected=st.session_state.get("db_connected", False),
    scheduler_running=sched_stats.get("is_running", False),
    run_count=sched_stats.get("run_count", 0),
    stockbit_locked=is_stockbit_locked,
    timezone_label=TIMEZONE_LABEL,
)


# --- Top Terminal Navigation ---
NAV_PAGES = [
    "Overview",
    "Broker Summary",
    "Orderbook",
    "Capture History",
    "Data Export",
    "Settings",
]

if "active_nav_page" not in st.session_state or st.session_state.active_nav_page not in NAV_PAGES:
    st.session_state.active_nav_page = "Overview"

selected_page = st.segmented_control(
    "Terminal Navigation",
    NAV_PAGES,
    default=st.session_state.active_nav_page,
    label_visibility="collapsed",
    key="top_terminal_nav",
)

if not selected_page:
    selected_page = st.session_state.active_nav_page
else:
    st.session_state.active_nav_page = selected_page


def require_database_or_stop(context_name: str) -> None:
    """Render clean offline state and stop page execution when MySQL is unavailable."""
    if not st.session_state.get("db_connected"):
        render_empty_state(
            title="Database Warehouse Offline",
            description=f"StockScope tidak dapat terhubung ke MySQL untuk memuat {context_name}. Pastikan layanan MySQL (Laragon) aktif.",
            hint="Aktifkan MySQL di Laragon, lalu buka Settings → Test Connection.",
        )
        st.stop()


# ==============================================================================
# 1. OVERVIEW
# ==============================================================================
if selected_page == "Overview":
    render_page_header(
        title="Market Intelligence Overview",
        subtitle="Ringkasan status data warehouse, validitas Broker Summary & Orderbook, serta status job capture.",
        badges=[
            (f"TIMEZONE: {TIMEZONE_LABEL}", "neutral"),
            ("WAREHOUSE: ONLINE" if st.session_state.get("db_connected") else "WAREHOUSE: OFFLINE",
             "positive" if st.session_state.get("db_connected") else "negative"),
            ("LOCKED" if is_stockbit_locked else "STANDBY",
             "positive" if is_stockbit_locked else "warning"),
        ],
    )

    require_database_or_stop("halaman Overview")

    stats = load_overview_metrics()
    if stats is None:
        render_error_state(
            title="Gagal Memuat Ringkasan Warehouse",
            message="Terjadi kendala saat membaca statistik dari MySQL.",
            hint="Periksa koneksi database di tab Settings.",
        )
        st.stop()

    validity = compute_warehouse_validity(stats)
    total_jobs = stats.get("total_jobs", 0)
    completed_jobs = stats.get("completed_jobs", 0)
    failed_jobs = stats.get("failed_jobs", 0)
    processing_jobs = stats.get("processing_jobs", 0)
    distinct_emitens = stats.get("distinct_emitens", 0)
    total_broker_records = stats.get("total_broker_records", 0)
    last_cap = stats.get("latest_capture")
    latest_session_status = stats.get("latest_session_status")
    latest_session_finished = stats.get("latest_session_finished_at")

    # Core 4 KPI Cards (Ticker Count, Broksum Records, Data Validity, Job Status)
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            label="Jumlah Ticker",
            value=f"{distinct_emitens:,}",
            subtext=f"Watchlist aktif: {len(get_emiten_list())} emiten",
            status="accent",
            badge="AKTIF" if distinct_emitens > 0 else "KOSONG",
        )
    with k2:
        render_kpi_card(
            label="Record Broksum",
            value=f"{total_broker_records:,}",
            subtext=f"Valid: {stats.get('valid_broker', 0):,} | Review: {stats.get('review_broker', 0):,}",
            status="positive" if total_broker_records > 0 else "neutral",
            badge="BROKSUM",
        )
    with k3:
        uia_tot = stats.get("uia_broker_total", 0)
        uia_val = stats.get("uia_broker_valid", 0)
        if uia_tot > 0:
            uia_pct = (uia_val / uia_tot) * 100.0
            render_kpi_card(
                label="Validitas UIA",
                value=f"{uia_pct:.1f}%",
                subtext=f"{uia_val:,}/{uia_tot:,} baris UIA valid",
                status="positive" if uia_pct >= 85 else "warning",
                badge="UIA",
            )
        else:
            val_pct_str = f"{validity['valid_pct']:.1f}%" if validity["valid_pct"] is not None else "—"
            render_kpi_card(
                label="Validitas Data",
                value=val_pct_str,
                subtext=f"{validity['total_evaluated']:,} total record dievaluasi",
                status="positive" if (validity["valid_pct"] or 0) >= 85 else "warning" if validity["valid_pct"] is not None else "neutral",
                badge="QUALITY",
            )
    with k4:
        job_ratio_str = f"{completed_jobs}/{total_jobs}" if total_jobs > 0 else "0/0"
        closing_txt = (
            f"Closing: {latest_session_finished.strftime('%H:%M:%S')} {TIMEZONE_LABEL}"
            if latest_session_finished
            else f"Sesi terakhir: {latest_session_status or 'belum ada'}"
        )
        render_kpi_card(
            label="Status Job (Selesai)",
            value=job_ratio_str,
            subtext=closing_txt,
            status="positive" if total_jobs > 0 and failed_jobs == 0 else "warning" if failed_jobs > 0 else "neutral",
            badge=(latest_session_status or "IDLE").upper(),
        )

    st.markdown("")

    # Middle Telemetry Row: Data Validity Progress & Scheduler / Closing Status
    mid_l, mid_r = st.columns([1.1, 0.9])

    with mid_l:
        with st.container(border=True):
            render_section_header(
                "Indeks Validitas Data Warehouse",
                "Proporsi record tervalidasi di tabel Broker Summary & Orderbook.",
                badge_text="TERVALIDASI" if validity["total_evaluated"] > 0 else "BELUM ADA DATA",
                badge_type="positive" if (validity["valid_pct"] or 0) >= 85 else "neutral",
            )
            render_quality_progress(
                validity["valid"],
                validity["needs_review"],
                validity["invalid"],
            )
            if last_cap:
                st.caption(
                    f"Capture terakhir tercatat pada {last_cap.strftime('%Y-%m-%d %H:%M:%S')} {TIMEZONE_LABEL} "
                    f"({stats.get('latest_job_emiten') or '—'} · {stats.get('latest_job_type') or '—'})."
                )

    with mid_r:
        with st.container(border=True):
            sched_running = sched_stats.get("is_running", False)
            state_label = sched_stats.get("state_label", "STOPPED")
            badge_type = "neutral" if not sched_running else "warning" if sched_stats.get("run_count", 0) == 0 else "positive"

            render_section_header(
                "Status Mesin Capture & Closing Job",
                sched_stats.get("state_desc", "Scheduler sedang berhenti"),
                badge_text=state_label,
                badge_type=badge_type,
            )

            sc1, sc2, sc3 = st.columns(3)
            with sc1:
                st.metric("Interval", f"{CAPTURE_INTERVAL_SECONDS}s")
            with sc2:
                st.metric("Siklus Aktif", str(sched_stats.get("run_count", 0)))
            with sc3:
                st.metric("Job Berjalan", str(processing_jobs))

            sessions = load_session_history_cached(limit=1)
            if sessions:
                s0 = sessions[0]
                fin_str = s0["finished_at"].strftime("%Y-%m-%d %H:%M:%S") if s0["finished_at"] else "Masih berjalan"
                st.caption(
                    f"Sesi #{s0['session_id']} ({s0['status'].upper()}): "
                    f"{s0['completed_jobs']}/{s0['total_jobs']} job selesai · Closing: {fin_str}"
                )

            b1, b2 = st.columns(2)
            with b1:
                if st.button("Periksa Koneksi UIA", type="primary", use_container_width=True, key="ov_check_uia"):
                    get_uia_stockbit_status(force=True)
                    st.rerun()
            with b2:
                if st.button("Refresh Data Warehouse", use_container_width=True, key="ov_refresh_wh"):
                    st.cache_data.clear()
                    st.rerun()

    st.markdown("")

    # Historical Capture Activity Chart
    with st.container(border=True):
        render_section_header(
            "Aktivitas Capture Historis Terbaru",
            "Distribusi status eksekusi dari 100 job terakhir pada warehouse.",
        )
        act_df = get_capture_activity_data(limit=100)
        if not act_df.empty:
            st.altair_chart(build_capture_activity_chart(act_df, TIMEZONE_LABEL), use_container_width=True)
        else:
            render_empty_state(
                title="Belum Ada Aktivitas Capture",
                description="Grafik timeline akan terisi secara otomatis setelah capture UIA dijalankan.",
                hint="Buka tab Broker Summary atau Settings untuk menjalankan Capture UIA 1 Ticker.",
            )

    st.markdown("")

    # Stocks Captured & MySQL Relational Warehouse Tables (Reference PDF + Pangkalan Data)
    ov_b1, ov_b2 = st.columns([1.35, 0.65])
    with ov_b1:
        with st.container(border=True):
            render_section_header(
                "Stocks Captured",
                "Ringkasan saham yang telah terekam pada MySQL warehouse beserta jumlah baris Broker Summary dan Orderbook.",
                badge_text=f"{distinct_emitens} TICKER",
                badge_type="accent",
            )
            stocks_summary = load_stocks_captured_cached()
            if stocks_summary:
                st.dataframe(
                    pd.DataFrame(stocks_summary),
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Updated": st.column_config.DatetimeColumn("Updated", format="YYYY-MM-DD HH:mm:ss"),
                    },
                )
            else:
                st.info("Belum ada data saham yang tersimpan di warehouse.")

    with ov_b2:
        with st.container(border=True):
            render_section_header(
                "Ringkasan Tabel MySQL",
                f"Database `{DB_NAME}` (5 tabel relasional ternormalisasi).",
                badge_text="MYSQL",
                badge_type="positive",
            )
            tbl_counts = get_table_row_counts()
            if tbl_counts:
                st.dataframe(pd.DataFrame(tbl_counts), use_container_width=True, hide_index=True)

    st.markdown("")

    # Quick IDX Master Stock Search Directory
    with st.expander(f"Cari Saham BEI (Master {len(IDX_MASTER_TICKERS)} Emiten Utama)"):
        search_q = st.text_input(
            "Cari kode saham, nama perusahaan, atau sektor",
            placeholder="Contoh: BBCA, Bank Mandiri, Energy...",
            key="ov_idx_search",
        )
        matched_tickers = search_idx_tickers(search_q)
        if matched_tickers:
            st.dataframe(
                pd.DataFrame(matched_tickers).rename(
                    columns={"ticker": "Kode", "company_name": "Nama Perusahaan", "sector": "Sektor"}
                ),
                use_container_width=True,
                hide_index=True,
                height=240,
            )
        else:
            st.caption("Tidak ada emiten yang cocok dengan kata kunci pencarian.")


# ==============================================================================
# 2. BROKER SUMMARY (PRIMARY ANALYTICAL VIEW — REFERENCE PDF GAMBAR 4.5)
# ==============================================================================
elif selected_page == "Broker Summary":
    render_page_header(
        title="Broker Summary & Flow Analytics",
        subtitle="Ringkasan pembelian & penjualan broker berbasis Windows UI Automation (UIA) dan riwayat MySQL.",
        badges=[
            ("PRIORITAS UTAMA", "accent"),
            ("UIA LOCKED" if is_stockbit_locked else "UIA STANDBY", "positive" if is_stockbit_locked else "warning"),
            (f"TIMEZONE: {TIMEZONE_LABEL}", "neutral"),
        ],
    )

    require_database_or_stop("data Broker Summary")

    # Quick UIA Capture Panel right inside Broker Summary (Single Ticker & Guided Batch Queue)
    with st.expander("Capture Broker Summary via UIA (Single Ticker & Batch Queue)", expanded=False):
        cap_tab1, cap_tab2 = st.tabs(["Single Ticker (1 Saham)", "Batch Queue (Multi-Ticker)"])

        with cap_tab1:
            q_c1, q_c2, q_c3, q_c4 = st.columns([1.2, 1.1, 1.0, 1.2])
            with q_c1:
                bs_uia_ticker = st.text_input(
                    "Ticker yang tampil di Stockbit",
                    value=st.session_state.get("uia_ticker", "BBCA"),
                    key="bs_uia_ticker_input",
                    placeholder="Contoh: BBCA",
                )
            with q_c2:
                bs_uia_date = st.date_input("Tanggal Data Sumber", value=datetime.now().date(), key="bs_uia_date_input")
            with q_c3:
                bs_uia_mode = st.selectbox("Mode Sumber", ["net", "gross", "tidak tersedia"], key="bs_uia_mode_input")
            with q_c4:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                if st.button("Probe UIA Stockbit", use_container_width=True, key="bs_uia_probe_btn"):
                    get_uia_stockbit_status(force=True)
                    st.rerun()

            render_uia_connection_status(st.session_state.get("uia_stockbit_status", uia_status))
            bs_visual_ok = st.checkbox(
                "Saya sudah membandingkan baris UIA di atas dengan tabel Stockbit yang sedang tampil.",
                key="bs_uia_visual_confirmed",
            )
            if st.button(
                "Capture & Simpan ke MySQL",
                type="primary",
                use_container_width=True,
                key="bs_uia_save_btn",
                disabled=not bs_visual_ok,
            ):
                run_manual_capture_with_progress("bs_uia", bs_uia_ticker, bs_uia_date, bs_uia_mode)

        with cap_tab2:
            st.caption(
                "Antrean Batch Terpandu (UIA Read-Only): masukkan beberapa ticker, buka ticker aktif pada jendela Stockbit, "
                "lalu klik 'Capture Target Aktif' untuk menyimpan dan otomatis lanjut ke ticker berikutnya."
            )
            bq_c1, bq_c2, bq_c3 = st.columns([2.0, 1.0, 0.9])
            with bq_c1:
                batch_raw = st.text_input(
                    "Daftar Ticker (pisah koma)",
                    value="BBCA, BBRI, BMRI, BBNI, TLKM",
                    key="uia_batch_input",
                )
            with bq_c2:
                batch_date = st.date_input("Tanggal Bursa", value=datetime.now().date(), key="uia_batch_date")
            with bq_c3:
                batch_mode = st.selectbox("Mode", ["net", "gross"], key="uia_batch_mode")

            if st.button("Siapkan / Reset Antrean Batch", key="uia_batch_init"):
                tickers_clean = [t.strip().upper() for t in batch_raw.split(",") if t.strip()]
                st.session_state.uia_batch_queue = tickers_clean
                st.session_state.uia_batch_idx = 0
                st.session_state.uia_batch_log = []

            queue = st.session_state.get("uia_batch_queue", [])
            q_idx = st.session_state.get("uia_batch_idx", 0)
            q_log = st.session_state.get("uia_batch_log", [])

            if queue:
                done_cnt = min(q_idx, len(queue))
                st.progress(done_cnt / len(queue), text=f"Progres Batch: {done_cnt}/{len(queue)} ticker diproses")
                if q_idx < len(queue):
                    cur_ticker = queue[q_idx]
                    comp_name = get_company_name(cur_ticker)
                    st.info(
                        f"Target Aktif ({q_idx + 1}/{len(queue)}): **{cur_ticker}**"
                        + (f" — {comp_name}" if comp_name else "")
                        + ". Buka halaman Broker Summary saham ini di Stockbit lalu klik tombol di bawah."
                    )
                    bc1, bc2 = st.columns(2)
                    with bc1:
                        if st.button(f"Capture Target: {cur_ticker}", type="primary", use_container_width=True, key="uia_batch_capture_cur"):
                            probe_res = get_uia_stockbit_status(force=True)
                            if probe_res["validation_status"] == "STRUCTURE_VALID__DISPLAY_COMPARISON_REQUIRED":
                                p_res = persist_uia_broker_summary(
                                    probe_res, cur_ticker, source_trade_date=batch_date, transaction_mode=batch_mode
                                )
                                st.cache_data.clear()
                                if p_res["success"]:
                                    st_label = "Isi Sama (Duplikasi)" if p_res["deduplicated"] else "Tersimpan Baru"
                                    q_log.append({
                                        "Waktu": datetime.now().strftime("%H:%M:%S"),
                                        "Ticker": cur_ticker,
                                        "Tanggal": str(batch_date),
                                        "Status": st_label,
                                        "Job ID": p_res["job_id"],
                                        "Baris": p_res["records_saved"],
                                    })
                                    st.session_state.uia_batch_idx = q_idx + 1
                                    st.session_state.uia_batch_log = q_log
                                    st.rerun()
                                else:
                                    q_log.append({
                                        "Waktu": datetime.now().strftime("%H:%M:%S"),
                                        "Ticker": cur_ticker,
                                        "Tanggal": str(batch_date),
                                        "Status": f"Gagal: {p_res['error']}",
                                        "Job ID": None,
                                        "Baris": 0,
                                    })
                                    st.session_state.uia_batch_log = q_log
                                    st.rerun()
                            else:
                                st.error(probe_res.get("error") or "Struktur Broker Summary belum terdeteksi via UIA.")
                    with bc2:
                        if st.button(f"Lewati {cur_ticker}", use_container_width=True, key="uia_batch_skip"):
                            q_log.append({
                                "Waktu": datetime.now().strftime("%H:%M:%S"),
                                "Ticker": cur_ticker,
                                "Tanggal": str(batch_date),
                                "Status": "Dilewati",
                                "Job ID": None,
                                "Baris": 0,
                            })
                            st.session_state.uia_batch_idx = q_idx + 1
                            st.session_state.uia_batch_log = q_log
                            st.rerun()
                else:
                    st.success(f"Antrean batch selesai ({len(queue)}/{len(queue)} ticker telah diproses).")

                if q_log:
                    st.dataframe(pd.DataFrame(q_log), use_container_width=True, hide_index=True)

    # --- Top Saved Capture Selector & Filter Controls (Reference PDF Gambar 4.5) ---
    saved_jobs = load_saved_broker_jobs_cached(limit=50)
    symbols = load_symbol_list(st.session_state.get("db_connected", False))

    mode_col, refresh_col = st.columns([4.2, 0.8])
    with mode_col:
        saved_options: List[Any] = ["RANGE"] + saved_jobs
        default_saved_idx = 1 if saved_jobs else 0

        def _fmt_saved_job(opt: Any) -> str:
            if opt == "RANGE":
                return "Filter Rentang Tanggal (Gabungan Snapshot)"
            dt_lbl = str(opt["source_trade_date"]) if opt.get("source_trade_date") else opt["captured_at"].strftime("%Y-%m-%d")
            mode_lbl = str(opt.get("transaction_mode") or "—").upper()
            src_lbl = str(opt.get("source_method") or "legacy").upper()
            return (
                f"{opt['emiten']} · {dt_lbl} · {mode_lbl} · {src_lbl} "
                f"(Job #{opt['job_id']} · {opt['total_rows']} baris · {opt['captured_at'].strftime('%H:%M:%S')})"
            )

        selected_saved = st.selectbox(
            "Saved Capture",
            options=saved_options,
            index=default_saved_idx,
            format_func=_fmt_saved_job,
            key="bs_saved_capture_select",
        )
    with refresh_col:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        if st.button("Refresh", key="bs_refresh_btn", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

    # Load DataFrame either from selected Saved Job OR from Date Range query
    active_symbol = ""
    active_trade_label = ""
    active_mode_label = "NET/GROSS"
    bs_df_range = pd.DataFrame()

    if selected_saved != "RANGE":
        active_symbol = selected_saved["emiten"]
        active_trade_label = (
            str(selected_saved["source_trade_date"])
            if selected_saved.get("source_trade_date")
            else selected_saved["captured_at"].strftime("%Y-%m-%d")
        )
        active_mode_label = str(selected_saved.get("transaction_mode") or "tidak tercatat").upper()
        with st.spinner("Memuat snapshot Broker Summary tersimpan..."):
            bs_df = load_broker_by_job_cached(int(selected_saved["job_id"]))
            # Also load recent range for trend chart if >= 2 timestamps exist
            bs_df_range = load_broker_cached(
                active_symbol,
                (datetime.now() - timedelta(days=30)).isoformat(),
                datetime.now().isoformat(),
            )
    else:
        f1, f2, f3, f4 = st.columns([1.2, 1.1, 1.1, 1.0])
        with f1:
            active_symbol = st.selectbox("Ticker", symbols, index=0, key="bs_symbol_select")
        with f2:
            date_from_bs = st.date_input("Dari Tanggal", value=datetime.now() - timedelta(days=14), key="bs_df")
        with f3:
            date_to_bs = st.date_input("Sampai Tanggal", value=datetime.now(), key="bs_dt")
        with f4:
            mode_filter_lbl = st.selectbox("Mode Transaksi", ["Semua", "Net", "Gross"], key="bs_mode_filter")

        if date_from_bs > date_to_bs:
            render_error_state(
                title="Rentang Tanggal Tidak Valid",
                message="Tanggal awal lebih besar daripada tanggal akhir.",
                hint="Pilih rentang tanggal perdagangan yang valid.",
            )
            st.stop()

        active_trade_label = f"{date_from_bs} s/d {date_to_bs}"
        active_mode_label = mode_filter_lbl.upper()
        start_dt_bs = datetime.combine(date_from_bs, datetime.min.time())
        end_dt_bs = datetime.combine(date_to_bs, datetime.max.time())

        with st.spinner("Memuat data Broker Summary dari MySQL..."):
            bs_df = load_broker_cached(
                active_symbol,
                start_dt_bs.isoformat(),
                end_dt_bs.isoformat(),
                transaction_mode=mode_filter_lbl,
            )
            bs_df_range = bs_df

    if bs_df.empty:
        render_empty_state(
            title=f"Belum Ada Data Broker Summary untuk {active_symbol or 'Ticker Terpilih'}",
            description="Tidak ditemukan snapshot Broker Summary tersimpan untuk pilihan saat ini.",
            hint="Buka panel 'Capture Broker Summary Baru via UIA (1 Ticker)' di atas atau perluas rentang tanggal.",
        )
        st.stop()

    # --- Secondary Filters: Side, Broker Code, Sort Order, Chart Metric ---
    available_brokers = sorted(bs_df["broker_code"].dropna().astype(str).str.upper().unique().tolist())
    has_side_data = "side" in bs_df.columns and bs_df["side"].dropna().nunique() > 0

    sf1, sf2, sf3, sf4 = st.columns([1.0, 1.5, 1.0, 0.9])
    with sf1:
        sel_side = st.selectbox(
            "Kategori Side",
            ["Semua", "Buyer", "Seller"] if has_side_data else ["Semua"],
            index=0,
            key="bs_side_filter",
            disabled=not has_side_data,
        )
    with sf2:
        sel_brokers = st.multiselect(
            "Filter Kode Broker",
            options=available_brokers,
            default=[],
            placeholder="Semua kode broker",
            key="bs_broker_filter",
        )
    with sf3:
        sel_sort = st.selectbox(
            "Urutkan Tabel",
            ["Nilai (Value)", "Lot", "Peringkat"],
            index=0,
            key="bs_sort_by",
        )
    with sf4:
        sel_chart_metric = st.selectbox(
            "Metrik Grafik",
            ["Value", "Lot"],
            index=0,
            key="bs_chart_metric",
        )

    filtered_bs = filter_broker_summary_df(
        bs_df,
        selected_brokers=sel_brokers,
        side_filter=sel_side,
        snapshot_ts="ALL",
    )

    if filtered_bs.empty:
        render_empty_state(
            title="Tidak Ada Baris yang Cocok dengan Filter",
            description="Kombinasi filter side dan kode broker tidak menghasilkan data.",
            hint="Kosongkan filter Kode Broker atau ubah Kategori Side ke 'Semua'.",
        )
        st.stop()

    kpis = compute_broker_kpis(filtered_bs)

    # --- 5 Reference-Style KPI Cards (Gambar 4.5: Stock, Buy Value, Sell Value, Top Buyer, Top Seller) ---
    bk1, bk2, bk3, bk4, bk5 = st.columns(5)
    with bk1:
        comp_nm = get_company_name(active_symbol)
        sub_stock = f"{comp_nm[:28]} · {active_trade_label}" if comp_nm else f"{active_trade_label} · {active_mode_label}"
        render_kpi_card(
            label="Stock",
            value=active_symbol,
            subtext=sub_stock,
            status="accent",
        )
    with bk2:
        render_kpi_card(
            label="Buy Value",
            value=f"Rp {format_idr_value(kpis['total_buy_val'])}",
            subtext=f"{kpis['buyer_rows']} buyers · {kpis['total_buy_lot']:,} lot",
            status="positive",
            badge="BUY",
        )
    with bk3:
        render_kpi_card(
            label="Sell Value",
            value=f"Rp {format_idr_value(kpis['total_sell_val'])}",
            subtext=f"{kpis['seller_rows']} sellers · {kpis['total_sell_lot']:,} lot",
            status="negative",
            badge="SELL",
        )
    with bk4:
        tb_code = kpis.get("top_buyer_code") or "—"
        tb_avg = f"avg {kpis['top_buyer_avg']:,.0f}" if kpis.get("top_buyer_avg") else "avg —"
        render_kpi_card(
            label="Top Buyer",
            value=tb_code,
            subtext=tb_avg,
            status="positive",
        )
    with bk5:
        ts_code = kpis.get("top_seller_code") or "—"
        ts_avg = f"avg {kpis['top_seller_avg']:,.0f}" if kpis.get("top_seller_avg") else "avg —"
        render_kpi_card(
            label="Top Seller",
            value=ts_code,
            subtext=ts_avg,
            status="negative",
        )

    st.markdown("")

    # --- Diverging Butterfly Chart: Top Buyers vs Top Sellers (Reference PDF Gambar 4.5) ---
    metric_key = "val" if sel_chart_metric == "Value" else "lot"
    butterfly = prepare_butterfly_chart_data(filtered_bs, metric=metric_key, top_n=10)
    with st.container(border=True):
        render_section_header(
            f"Top Buyers and Sellers ({sel_chart_metric})",
            f"Perbandingan broker pembeli (kiri, hijau) dan broker penjual (kanan, merah) berdasarkan data aktual {active_symbol}.",
            badge_text=active_mode_label,
            badge_type="accent",
        )
        if not butterfly["buyers"].empty or not butterfly["sellers"].empty:
            st.altair_chart(
                build_broker_butterfly_chart(butterfly["buyers"], butterfly["sellers"], metric_label=sel_chart_metric),
                use_container_width=True,
            )
        else:
            st.info(f"Data {sel_chart_metric} belum tersedia untuk ditampilkan pada grafik perbandingan.")

    st.markdown("")

    # --- Side-by-Side Detail Tables (Reference PDF Gambar 4.5) ---
    side_lower = filtered_bs["side"].fillna("").astype(str).str.lower()
    buyer_slice = filtered_bs[side_lower == "buyer"]
    seller_slice = filtered_bs[side_lower == "seller"]

    if sel_side == "Buyer":
        with st.container(border=True):
            render_section_header(f"Buyers ({active_mode_label})", f"Diurutkan berdasarkan {sel_sort}", "BUYER", "positive")
            st.dataframe(format_broker_display_table(buyer_slice, sort_by=sel_sort), use_container_width=True, hide_index=True)
    elif sel_side == "Seller":
        with st.container(border=True):
            render_section_header(f"Sellers ({active_mode_label})", f"Diurutkan berdasarkan {sel_sort}", "SELLER", "negative")
            st.dataframe(format_broker_display_table(seller_slice, sort_by=sel_sort), use_container_width=True, hide_index=True)
    else:
        t_col1, t_col2 = st.columns(2)
        with t_col1:
            with st.container(border=True):
                render_section_header(f"Buyers ({active_mode_label})", f"Diurutkan berdasarkan {sel_sort}", "BUYER", "positive")
                if not buyer_slice.empty:
                    st.dataframe(format_broker_display_table(buyer_slice, sort_by=sel_sort), use_container_width=True, hide_index=True)
                else:
                    st.info("Tidak ada baris Buyer pada snapshot ini.")
        with t_col2:
            with st.container(border=True):
                render_section_header(f"Sellers ({active_mode_label})", f"Diurutkan berdasarkan {sel_sort}", "SELLER", "negative")
                if not seller_slice.empty:
                    st.dataframe(format_broker_display_table(seller_slice, sort_by=sel_sort), use_container_width=True, hide_index=True)
                else:
                    st.info("Tidak ada baris Seller pada snapshot ini.")

    st.caption(
        "Catatan kolom sumber: Stockbit UIA menampilkan Kode Broker, Value, Lot, dan Avg Price. "
        "Kolom Tipe Broker (Asing/Lokal) dan Frekuensi tidak diekspos oleh tabel visual UIA sehingga tidak ditampilkan / tidak diisi nilai buatan."
    )

    # --- Optional Multi-Timestamp Trend Chart ---
    trend_source = filter_broker_summary_df(
        bs_df_range,
        selected_brokers=sel_brokers,
        side_filter=sel_side,
        snapshot_ts="ALL",
    )
    trend_df = prepare_broker_trend_df(trend_source, top_n=6)
    if not trend_df.empty:
        st.markdown("")
        with st.container(border=True):
            render_section_header(
                "Tren Aktivitas Broker Antar Waktu",
                "Pergerakan net lot (+Buyer / -Seller) lintas timestamp capture aktual.",
            )
            st.altair_chart(build_broker_trend_chart(trend_df, TIMEZONE_LABEL), use_container_width=True)


# ==============================================================================
# 3. ORDERBOOK (SECONDARY VIEW — KEPT INTACT)
# ==============================================================================
elif selected_page == "Orderbook":
    render_page_header(
        title="Orderbook Depth & Queue Distribution",
        subtitle="Distribusi antrean Bid/Offer dari hasil visual capture Stockbit.",
        badges=[
            ("LEVEL DEPTH: 10-TIER", "accent"),
            (f"TIMEZONE: {TIMEZONE_LABEL}", "neutral"),
        ],
    )

    require_database_or_stop("data Orderbook")

    render_context_notice(
        "Catatan Analitis: Rasio Bid/Offer mencerminkan volume lot antrean pada saat snapshot diambil, "
        "bukan jaminan arah pergerakan harga maupun eksekusi transaksi."
    )

    ctrl_col1, ctrl_col2, ctrl_col3, ctrl_col4 = st.columns([1.2, 1.2, 1.2, 0.8])
    symbols = load_symbol_list(st.session_state.get("db_connected", False))
    with ctrl_col1:
        sel_symbol = st.selectbox("Symbol", symbols, index=0)
    with ctrl_col2:
        date_from = st.date_input("Dari Tanggal", value=datetime.now() - timedelta(days=7), key="ob_df")
    with ctrl_col3:
        date_to = st.date_input("Sampai Tanggal", value=datetime.now(), key="ob_dt")
    with ctrl_col4:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        if st.button("Refresh Query", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

    if date_from > date_to:
        render_error_state("Rentang Tanggal Tidak Valid", "Tanggal awal harus lebih kecil atau sama dengan tanggal akhir.")
        st.stop()

    start_dt = datetime.combine(date_from, datetime.min.time())
    end_dt = datetime.combine(date_to, datetime.max.time())

    with st.spinner("Memuat snapshot Orderbook..."):
        ob_df = load_orderbook_cached(sel_symbol, start_dt.isoformat(), end_dt.isoformat())

    if not ob_df.empty:
        timestamps = sorted(ob_df["capture_timestamp"].unique(), reverse=True)
        selected_ts = st.selectbox(
            "Pilih Snapshot Timestamp",
            timestamps,
            format_func=lambda ts: f"{ts.strftime('%Y-%m-%d %H:%M:%S')} ({len(ob_df[ob_df['capture_timestamp'] == ts])} level)",
            index=0,
        )

        active_df = ob_df[ob_df["capture_timestamp"] == selected_ts].sort_values("level")
        best_bid_price = active_df["bid_price"].dropna().iloc[0] if not active_df["bid_price"].dropna().empty else None
        best_offer_price = active_df["offer_price"].dropna().iloc[0] if not active_df["offer_price"].dropna().empty else None
        total_bid_lots = int(active_df["bid_lot"].dropna().sum())
        total_offer_lots = int(active_df["offer_lot"].dropna().sum())
        spread_pts = (best_offer_price - best_bid_price) if (best_offer_price and best_bid_price) else None
        spread_pct = ((spread_pts / best_bid_price) * 100) if (spread_pts is not None and best_bid_price) else None
        ratio_val = (total_bid_lots / total_offer_lots) if total_offer_lots > 0 else None

        ob_k1, ob_k2, ob_k3, ob_k4 = st.columns(4)
        with ob_k1:
            render_kpi_card("Best Bid (L1)", f"{int(best_bid_price):,}" if best_bid_price else "—", "Harga bid tertinggi", "positive")
        with ob_k2:
            render_kpi_card("Best Offer (L1)", f"{int(best_offer_price):,}" if best_offer_price else "—", "Harga offer terendah", "negative")
        with ob_k3:
            render_kpi_card(
                "Bid-Offer Spread",
                f"{int(spread_pts):,}" if spread_pts is not None else "—",
                f"{spread_pct:.2f}% spread" if spread_pct is not None else "Spread tidak tersedia",
                "neutral",
            )
        with ob_k4:
            render_kpi_card(
                "Queue Ratio",
                f"{ratio_val:.2f}x" if ratio_val is not None else "—",
                f"Bid: {total_bid_lots:,} | Offer: {total_offer_lots:,}",
                "positive" if (ratio_val or 0) > 1.0 else "negative" if ratio_val else "neutral",
            )

        st.markdown("")
        with st.container(border=True):
            render_section_header(f"Tabel Orderbook — {sel_symbol}", f"Snapshot {selected_ts.strftime('%Y-%m-%d %H:%M:%S')} {TIMEZONE_LABEL}")
            disp_df = pd.DataFrame({
                "Level": active_df["level"],
                "Bid Lot": active_df["bid_lot"].apply(lambda x: f"{int(x):,}" if pd.notna(x) else "—"),
                "Bid Price": active_df["bid_price"].apply(lambda x: f"{int(x):,}" if pd.notna(x) else "—"),
                "Offer Price": active_df["offer_price"].apply(lambda x: f"{int(x):,}" if pd.notna(x) else "—"),
                "Offer Lot": active_df["offer_lot"].apply(lambda x: f"{int(x):,}" if pd.notna(x) else "—"),
                "Validasi": active_df["validation_status"].map(
                    lambda x: "Valid" if x == "valid" else "Review" if x == "needs_review" else "Invalid"
                ),
            })
            st.dataframe(disp_df, use_container_width=True, hide_index=True)

        st.markdown("")
        with st.container(border=True):
            render_section_header("Distribusi Lot per Level", "Perbandingan volume antrean Bid vs Offer")
            melt_df = active_df[["level", "bid_lot", "offer_lot"]].melt(
                id_vars=["level"],
                value_vars=["bid_lot", "offer_lot"],
                var_name="Queue Side",
                value_name="Lot Volume",
            )
            melt_df["Queue Side"] = melt_df["Queue Side"].map({"bid_lot": "Bid (Buyer)", "offer_lot": "Offer (Seller)"})
            depth_chart = (
                alt.Chart(melt_df)
                .mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2)
                .encode(
                    x=alt.X("level:O", title="Orderbook Tier"),
                    y=alt.Y("Lot Volume:Q", title="Volume (Lots)"),
                    color=alt.Color(
                        "Queue Side:N",
                        scale=alt.Scale(domain=["Bid (Buyer)", "Offer (Seller)"], range=[COLOR_POSITIVE, COLOR_NEGATIVE]),
                        legend=alt.Legend(title="Sisi", orient="top"),
                    ),
                    xOffset="Queue Side:N",
                    tooltip=["level:O", "Queue Side:N", "Lot Volume:Q"],
                )
                .properties(height=270)
                .configure_view(strokeWidth=0)
                .configure_axis(labelColor=COLOR_TEXT_SECONDARY, titleColor=COLOR_TEXT_MUTED, domainColor=COLOR_BORDER)
            )
            st.altair_chart(depth_chart, use_container_width=True)
    else:
        render_empty_state(
            title=f"Belum Ada Data Orderbook untuk {sel_symbol}",
            description=f"Tidak ditemukan snapshot Orderbook pada periode {date_from} s/d {date_to}.",
            hint="Jalankan capture manual atau aktifkan scheduler pada tab Overview.",
        )


# ==============================================================================
# 4. CAPTURE HISTORY & SESSION CLOSING STATUS
# ==============================================================================
elif selected_page == "Capture History":
    render_page_header(
        title="Capture History & Session Status",
        subtitle="Riwayat sesi capture, status closing batch, dan audit eksekusi job.",
        badges=[
            ("AUDIT WAREHOUSE", "accent"),
            (f"TIMEZONE: {TIMEZONE_LABEL}", "neutral"),
        ],
    )

    require_database_or_stop("riwayat Capture History")

    try:
        cleanup_stuck_processing_jobs(max_age_minutes=5)
    except Exception:
        pass

    # --- Section A: Capture Sessions & Closing Status ---
    with st.container(border=True):
        render_section_header(
            "Status Sesi & Closing Job",
            "Ringkasan batch eksekusi (CaptureSession) beserta waktu mulai, closing, dan tingkat keberhasilan job.",
        )
        sessions = load_session_history_cached(limit=20)
        if sessions:
            sess_df = pd.DataFrame([
                {
                    "Session ID": s["session_id"],
                    "Mulai": s["started_at"],
                    "Closing": s["finished_at"],
                    "Durasi (s)": s["duration_seconds"],
                    "Status": s["status"].upper(),
                    "Selesai / Total": f"{s['completed_jobs']}/{s['total_jobs']}",
                    "Gagal": s["failed_jobs"],
                }
                for s in sessions
            ])
            st.dataframe(
                sess_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Mulai": st.column_config.DatetimeColumn("Mulai", format="YYYY-MM-DD HH:mm:ss"),
                    "Closing": st.column_config.DatetimeColumn("Closing", format="YYYY-MM-DD HH:mm:ss"),
                    "Durasi (s)": st.column_config.NumberColumn("Durasi (s)", format="%.2f s"),
                },
            )
        else:
            st.info("Belum ada sesi capture yang tercatat di database.")

    st.markdown("")

    # --- Section B: Job History Filters & KPIs ---
    f_c1, f_c2, f_c3 = st.columns([1.0, 1.5, 1.5])
    with f_c1:
        hist_limit = st.selectbox("Batas Record", [25, 50, 100, 250], index=1)
    with f_c2:
        status_filter = st.multiselect(
            "Filter Status Job",
            options=["completed", "failed", "processing", "pending"],
            default=["completed", "failed", "processing"],
        )
    with f_c3:
        type_filter = st.multiselect(
            "Filter Tipe Data",
            options=["broker_summary", "orderbook"],
            default=["broker_summary", "orderbook"],
        )

    all_jobs = load_history_cached(limit=hist_limit)
    if all_jobs:
        df_all = pd.DataFrame(all_jobs)
        if status_filter:
            df_all = df_all[df_all["status"].isin(status_filter)]
        if type_filter:
            df_all = df_all[df_all["data_type"].isin(type_filter)]

        total_f = len(df_all)
        comp_f = int((df_all["status"] == "completed").sum()) if total_f > 0 else 0
        fail_f = int((df_all["status"] == "failed").sum()) if total_f > 0 else 0
        avg_dur = df_all["duration_seconds"].dropna().mean() if not df_all["duration_seconds"].dropna().empty else None

        m_c1, m_c2, m_c3, m_c4 = st.columns(4)
        with m_c1:
            render_kpi_card("Total Job Tampil", f"{total_f:,}", "Sesuai filter aktif", "neutral")
        with m_c2:
            rate_str = f"{(comp_f / total_f * 100):.1f}%" if total_f > 0 else "—"
            render_kpi_card("Tingkat Sukses", rate_str, f"{comp_f} job selesai", "positive")
        with m_c3:
            render_kpi_card("Job Gagal", f"{fail_f:,}", "Membutuhkan evaluasi", "negative" if fail_f > 0 else "neutral")
        with m_c4:
            render_kpi_card("Rata-rata Durasi", f"{avg_dur:.2f}s" if avg_dur else "—", "Waktu capture s/d simpan", "accent")

        st.markdown("")

        # Clean User-Facing Job Table (no raw technical exceptions on main view)
        with st.container(border=True):
            render_section_header("Riwayat Eksekusi Job", f"Menampilkan {len(df_all)} job terbaru")
            if not df_all.empty:
                source_method = df_all.get("source_method", pd.Series("legacy / tidak tercatat", index=df_all.index))
                source_trade_date = df_all.get("source_trade_date", pd.Series(None, index=df_all.index))
                transaction_mode = df_all.get("transaction_mode", pd.Series("—", index=df_all.index))
                display_history = pd.DataFrame({
                    "Job ID": df_all["id"],
                    "Waktu Capture": df_all["captured_at"],
                    "Ticker": df_all["emiten"],
                    "Tipe": df_all["data_type"],
                    "Sumber": source_method.fillna("legacy / tidak tercatat").astype(str).str.upper(),
                    "Tanggal Sumber": source_trade_date,
                    "Mode": transaction_mode.fillna("—"),
                    "Durasi (s)": df_all["duration_seconds"],
                    "Status": df_all["status"].str.upper(),
                    "Ringkasan": [
                        summarize_job_message(st_val, err_val)
                        for st_val, err_val in zip(df_all["status"], df_all["error_message"])
                    ],
                })
                st.dataframe(
                    display_history,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Job ID": st.column_config.NumberColumn("Job ID", width="small"),
                        "Waktu Capture": st.column_config.DatetimeColumn("Waktu Capture", format="YYYY-MM-DD HH:mm:ss"),
                        "Durasi (s)": st.column_config.NumberColumn("Durasi (s)", format="%.2f s"),
                    },
                )
            else:
                st.info("Tidak ada job yang cocok dengan filter status/tipe saat ini.")

        # Quarantined Technical Diagnostics & Maintenance
        if not df_all.empty:
            st.markdown("")
            with st.expander("Log Diagnostik Teknis, Audit OCR & Pemeliharaan"):
                sel_job_id = st.selectbox("Pilih Job ID untuk inspeksi diagnostik", df_all["id"].tolist())
                job_row = df_all[df_all["id"] == sel_job_id].iloc[0]

                d1, d2 = st.columns([1.1, 0.9])
                with d1:
                    st.markdown(f"**Status:** `{job_row['status']}`")
                    raw_err = job_row.get("error_message")
                    if pd.notna(raw_err) and str(raw_err).strip():
                        st.error(f"Detail Error Teknis: {raw_err}")
                    else:
                        st.success("Tidak ada pesan error pada job ini.")

                    audit_rows = get_job_audit_logs(int(sel_job_id), limit=50)
                    if audit_rows:
                        st.caption(f"Sampel Log Audit OCR ({len(audit_rows)} entri):")
                        st.dataframe(pd.DataFrame(audit_rows), use_container_width=True, hide_index=True)
                    else:
                        st.caption("Tidak ada log audit OCR tersimpan untuk job ini.")

                with d2:
                    scr_path = job_row.get("raw_screenshot_path")
                    if scr_path and Path(scr_path).exists():
                        st.image(str(scr_path), caption=f"Screenshot Job #{sel_job_id}", use_container_width=True)
                    else:
                        st.caption("File screenshot mentah tidak tersedia di disk.")

                st.divider()
                m_col1, m_col2 = st.columns(2)
                with m_col1:
                    if st.button("Bersihkan Record Job Gagal", help="Hapus seluruh job berstatus failed dari riwayat pengujian"):
                        deleted_cnt = delete_failed_jobs()
                        st.cache_data.clear()
                        st.toast(f"Berhasil menghapus {deleted_cnt} record job gagal.", icon="🧹")
                        st.rerun()
                with m_col2:
                    confirm_legacy = st.text_input(
                        "Ketik HAPUS LEGACY untuk bersihkan data OCR uji coba lama (pertahankan data UIA)",
                        key="confirm_delete_legacy",
                        placeholder="HAPUS LEGACY",
                    )
                    if st.button(
                        "Hapus Data Legacy Non-UIA",
                        disabled=(confirm_legacy.strip().upper() != "HAPUS LEGACY"),
                        help="Menghapus job non-UIA lama agar warehouse hanya berisi capture UIA terverifikasi",
                    ):
                        del_leg = delete_legacy_non_uia_jobs()
                        st.cache_data.clear()
                        st.toast(f"Berhasil menghapus {del_leg} job legacy non-UIA.", icon="🧹")
                        st.rerun()
    else:
        render_empty_state(
            title="Riwayat Job Masih Kosong",
            description="Belum ada eksekusi capture yang tersimpan di database.",
            hint="Jalankan capture dari sidebar atau halaman Overview.",
        )


# ==============================================================================
# 5. DATA EXPORT
# ==============================================================================
elif selected_page == "Data Export":
    render_page_header(
        title="Warehouse Data Export",
        subtitle="Ekstrak data historis Broker Summary atau Orderbook ke format CSV dan Excel.",
        badges=[
            ("FORMAT: CSV / XLSX", "accent"),
            ("READ-ONLY WAREHOUSE", "positive"),
        ],
    )

    require_database_or_stop("ekspor data warehouse")

    symbols = load_symbol_list(st.session_state.get("db_connected", False))

    with st.container(border=True):
        render_section_header("Parameter Query Ekspor", "Tentukan dataset, ticker, rentang tanggal, dan format berkas.")
        e1, e2, e3, e4 = st.columns(4)
        with e1:
            target_dataset = st.selectbox("Dataset", ["Broker Summary Snapshots", "Orderbook Snapshots"])
        with e2:
            export_symbol = st.selectbox("Ticker", symbols)
        with e3:
            exp_date_from = st.date_input("Dari Tanggal", value=datetime.now() - timedelta(days=30), key="exp_df")
        with e4:
            exp_date_to = st.date_input("Sampai Tanggal", value=datetime.now(), key="exp_dt")

        exp_side = "Semua"
        exp_brokers: List[str] = []
        if target_dataset == "Broker Summary Snapshots":
            ef1, ef2 = st.columns(2)
            with ef1:
                exp_side = st.selectbox("Filter Kategori Side", ["Semua", "Buyer", "Seller"], key="exp_side")
            with ef2:
                exp_broker_input = st.text_input("Filter Kode Broker (opsional, pisah koma)", placeholder="Contoh: YP, CC, AK", key="exp_brokers")
                if exp_broker_input.strip():
                    exp_brokers = [b.strip().upper() for b in exp_broker_input.split(",") if b.strip()]

        export_format = st.radio("Format Berkas", ["CSV (.csv)", "Excel (.xlsx)"], horizontal=True)

    if exp_date_from > exp_date_to:
        render_error_state("Rentang Tanggal Tidak Valid", "Tanggal awal ekspor tidak boleh melebihi tanggal akhir.")
        st.stop()

    exp_start_dt = datetime.combine(exp_date_from, datetime.min.time())
    exp_end_dt = datetime.combine(exp_date_to, datetime.max.time())

    with st.spinner("Menyiapkan pratinjau ekspor..."):
        export_df = build_export_dataframe(
            dataset=target_dataset,
            symbol=export_symbol,
            start_dt=exp_start_dt,
            end_dt=exp_end_dt,
            side_filter=exp_side,
            broker_codes=exp_brokers,
        )

    st.markdown("")
    if not export_df.empty:
        with st.container(border=True):
            render_section_header(
                f"Pratinjau Ekspor ({len(export_df):,} baris ditemukan)",
                "Menampilkan maksimal 10 baris pertama sebelum diunduh.",
                badge_text="SIAP UNDUH",
                badge_type="positive",
            )
            st.dataframe(export_df.head(10), use_container_width=True, hide_index=True)

            file_base = f"stockscope_{target_dataset.lower().replace(' ', '_')}_{export_symbol}_{exp_date_from}_{exp_date_to}"
            dl_c1, _ = st.columns([1.2, 2.8])
            with dl_c1:
                if "CSV" in export_format:
                    st.download_button(
                        label="Download CSV",
                        data=export_df.to_csv(index=False).encode("utf-8"),
                        file_name=f"{file_base}.csv",
                        mime="text/csv",
                        type="primary",
                        use_container_width=True,
                    )
                else:
                    try:
                        xlsx_bytes = dataframe_to_excel_bytes(export_df)
                        st.download_button(
                            label="Download Excel (.xlsx)",
                            data=xlsx_bytes,
                            file_name=f"{file_base}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            type="primary",
                            use_container_width=True,
                        )
                    except Exception as exc:
                        render_error_state("Gagal Membuat File Excel", str(exc), "Coba pilih format CSV atau periksa paket openpyxl.")
    else:
        render_empty_state(
            title="Tidak Ada Data untuk Diekspor",
            description=f"Query mengembalikan 0 baris untuk {target_dataset} ({export_symbol}) pada {exp_date_from} s/d {exp_date_to}.",
            hint="Perluas rentang tanggal atau pilih ticker lain yang sudah memiliki data capture.",
        )


# ==============================================================================
# 6. SETTINGS
# ==============================================================================
elif selected_page == "Settings":
    render_page_header(
        title="Application Settings & Diagnostics",
        subtitle="Pengaturan jadwal capture, koneksi warehouse MySQL, dan panel diagnostik teknis.",
        badges=[
            (f"TIMEZONE: {TIMEZONE_LABEL}", "neutral"),
            ("DB ONLINE" if st.session_state.get("db_connected") else "DB OFFLINE",
             "positive" if st.session_state.get("db_connected") else "negative"),
        ],
    )

    s_col1, s_col2 = st.columns(2)

    with s_col1:
        with st.container(border=True):
            render_section_header(
                "Kontrol Otomasi & Jadwal",
                "Atur daemon capture berkala atau jalankan satu siklus capture manual.",
                badge_text=sched_stats.get("state_label", "STOPPED"),
                badge_type="positive" if sched_stats.get("is_running") else "neutral",
            )
            m1, m2 = st.columns(2)
            with m1:
                st.metric("Interval Capture", f"{CAPTURE_INTERVAL_SECONDS} detik")
            with m2:
                st.metric("Zona Waktu", TIMEZONE_LABEL)

            st.caption(f"Daftar Ticker Terpantau: {', '.join(get_emiten_list())}")

            sc_b1, sc_b2 = st.columns(2)
            with sc_b1:
                if not scheduler.is_running:
                    st.button("Start Daemon", type="primary", use_container_width=True, key="settings_start_daemon", disabled=True)
                    st.caption("Dinonaktifkan sampai satu ticker diverifikasi manual terhadap tabel Stockbit.")
                else:
                    if st.button("Stop Daemon", use_container_width=True, key="settings_stop_daemon"):
                        scheduler.stop()
                        st.rerun()
            with sc_b2:
                if st.button("Probe UIA 1 Ticker", use_container_width=True, key="settings_single_capture"):
                    get_uia_stockbit_status(force=True)
                    st.rerun()

        st.markdown("")

        with st.container(border=True):
            render_section_header(
                "Kesehatan Database Warehouse",
                "Verifikasi konektivitas dan kelengkapan skema tabel MySQL.",
                badge_text="ONLINE" if st.session_state.get("db_connected") else "OFFLINE",
                badge_type="positive" if st.session_state.get("db_connected") else "negative",
            )
            db_b1, db_b2 = st.columns(2)
            with db_b1:
                if st.button("Test Database Connection", use_container_width=True, key="settings_test_database_connection"):
                    ok = check_database_status(force=True)
                    if ok:
                        st.success("Koneksi MySQL berhasil diverifikasi.")
                    else:
                        render_error_state(
                            "Koneksi MySQL Gagal",
                            "Tidak dapat menjangkau server MySQL.",
                            "Pastikan service MySQL di Laragon aktif dan konfigurasi .env sesuai.",
                        )
            with db_b2:
                if st.button("Verify / Init Tables", use_container_width=True):
                    if init_database():
                        check_database_status(force=True)
                        st.success("Skema tabel warehouse berhasil diverifikasi.")
                    else:
                        render_error_state("Inisialisasi Gagal", "Tidak dapat memverifikasi atau membuat tabel database.")

    with s_col2:
        with st.container(border=True):
            render_section_header(
                "Koneksi UIA Stockbit (Read-only)",
                "Target harus browser Stockbit terpisah; localhost StockScope dikecualikan.",
                badge_text=str(uia_status.get("validation_status", "NOT_VALIDATED")),
                badge_type="positive" if uia_status.get("broker_summary_detected") else "warning",
            )
            ticker_probe = st.text_input(
                "Ticker yang sedang terlihat di Stockbit", value=st.session_state.get("uia_ticker", ""),
                key="uia_ticker", placeholder="Contoh: BBCA (UIA tidak akan menavigasi halaman)",
            )
            uia_trade_date = st.date_input(
                "Tanggal data yang sedang tampil di Stockbit", value=datetime.now().date(), key="uia_trade_date",
                help="Historical capture hanya menyimpan tanggal yang sedang dibuka pengguna di Stockbit; aplikasi tidak mengubah tanggal pada browser.",
            )
            uia_transaction_mode = st.selectbox(
                "Mode transaksi sumber", ["net", "gross", "tidak tersedia"], key="uia_transaction_mode",
                help="Dipilih hanya sebagai metadata. Nilai tidak akan dibuat bila sumber UIA tidak menampilkannya.",
            )
            if st.button("Test Connection", use_container_width=True, key="settings_test_uia_connection"):
                get_uia_stockbit_status(force=True)
                st.rerun()
            render_uia_connection_status(st.session_state.get("uia_stockbit_status", uia_status))
            visual_confirmed = st.checkbox(
                "Saya sudah membandingkan nilai UIA dengan tabel Stockbit yang tampil.",
                key="uia_visual_confirmed",
            )
            if st.button(
                "Capture & Simpan UIA 1 Ticker", type="primary", use_container_width=True,
                key="settings_uia_capture_one", disabled=not visual_confirmed,
            ):
                run_manual_capture_with_progress(
                    "settings_uia", ticker_probe, uia_trade_date, uia_transaction_mode,
                )

        st.markdown("")

        with st.container(border=True):
            render_section_header(
                "Kebijakan Capture",
                "Pencegahan batch sebelum validasi satu ticker.",
                badge_text="UIA READ-ONLY",
                badge_type="warning",
            )
            st.caption(
                "Test Connection membaca jendela Stockbit terpisah via Windows UI Automation tanpa fokus, klik, keyboard, OCR, atau network interception. "
                "Capture satu ticker menyimpan hanya setelah checkbox perbandingan visual dikonfirmasi; batch/scheduler tetap ditahan."
            )

    st.markdown("")

    # Quarantined Technical Configuration & Diagnostics
    with st.expander("Diagnostik Teknis & Konfigurasi Internal (Developer Only)"):
        t1, t2 = st.columns(2)
        with t1:
            st.markdown("**Konfigurasi Database & Region**")
            st.json({
                "db_host": DB_HOST,
                "db_port": DB_PORT,
                "db_name": DB_NAME,
                "db_user": DB_USER,
                "timezone": TIMEZONE,
                "orderbook_roi": str(ORDERBOOK_ROI),
                "broker_summary_roi": str(BROKER_SUMMARY_ROI),
                "active_preprocessing": ACTIVE_PREPROCESSING_STRATEGY,
                "confidence_threshold": CONFIDENCE_THRESHOLD,
            })
            st.caption("Kalibrasi ROI CLI: `python scripts/calibrate_roi.py`")

        with t2:
            st.markdown("**Matriks Strategi Preprocessing**")
            st.json(PREPROCESSING_STRATEGIES)

        st.markdown("**Jendela Desktop Terdeteksi**")
        try:
            all_win = get_all_visible_windows()
            if all_win:
                win_data = [
                    {"Title": w.title, "Position": f"{w.left},{w.top}", "Dimensions": f"{w.width}x{w.height}"}
                    for w in all_win
                ]
                st.dataframe(pd.DataFrame(win_data), use_container_width=True, hide_index=True)
            else:
                st.caption("Tidak ada jendela desktop terdeteksi dari sesi proses saat ini.")
        except Exception as exc:
            st.caption(f"Gagal mengenumerasi jendela: {exc}")
