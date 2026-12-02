"""
StockScope Dashboard Service Layer
Separates UI presentation from database queries, DataFrame analytics,
Broker Summary aggregations, and export generation.
"""

from datetime import datetime
from io import BytesIO
from typing import Any, Dict, List, Optional, Sequence

import pandas as pd

from src.config import get_emiten_list, setup_logging
from src.database import (
    get_distinct_job_emitens,
    query_broker_summary_range,
    query_orderbook_range,
)

logger = setup_logging("stockscope.dashboard_service")


def get_symbol_choices(db_connected: bool) -> List[str]:
    """Return sorted stock tickers available in the warehouse or fallback watchlist."""
    configured = get_emiten_list()
    if not db_connected:
        return configured
    db_emitens = get_distinct_job_emitens()
    if not db_emitens:
        return configured
    merged = sorted(set(db_emitens) | set(configured))
    return merged


def orderbook_records_to_df(records: Sequence[Any]) -> pd.DataFrame:
    """Convert OrderbookSnapshot ORM objects into a clean Pandas DataFrame."""
    if not records:
        return pd.DataFrame()
    return pd.DataFrame([
        {
            "id": r.id,
            "emiten": r.emiten,
            "capture_timestamp": r.capture_timestamp,
            "level": r.level,
            "bid_lot": r.bid_lot,
            "bid_price": r.bid_price,
            "offer_price": r.offer_price,
            "offer_lot": r.offer_lot,
            "validation_status": r.validation_status,
        }
        for r in records
    ])


def broker_records_to_df(records: Sequence[Any]) -> pd.DataFrame:
    """Convert BrokerSummarySnapshot ORM objects into a clean Pandas DataFrame."""
    if not records:
        return pd.DataFrame()
    return pd.DataFrame([
        {
            "id": r.id,
            "emiten": r.emiten,
            "capture_timestamp": r.capture_timestamp,
            "broker_code": r.broker_code,
            "side": r.side,
            "broker_order": r.broker_order,
            "lot": r.lot,
            "val": r.val,
            "avg_price": r.avg_price,
            "validation_status": r.validation_status,
        }
        for r in records
    ])


def format_idr_value(val: Optional[float]) -> str:
    """Format Indonesian Rupiah transaction values cleanly for display tables."""
    if val is None or pd.isna(val):
        return "—"
    abs_val = abs(val)
    if abs_val >= 1e12:
        return f"{val / 1e12:.2f}T"
    if abs_val >= 1e9:
        return f"{val / 1e9:.2f}B"
    if abs_val >= 1e6:
        return f"{val / 1e6:.2f}M"
    if abs_val >= 1e3:
        return f"{val / 1e3:.1f}K"
    return f"{val:,.0f}"


def filter_broker_summary_df(
    df: pd.DataFrame,
    selected_brokers: Optional[List[str]] = None,
    side_filter: str = "Semua",
    snapshot_ts: Optional[Any] = None,
) -> pd.DataFrame:
    """
    Filter a Broker Summary DataFrame by snapshot timestamp, side (Buyer/Seller),
    and selected broker codes without mutating the source DataFrame.
    """
    if df.empty:
        return df.copy()

    filtered = df.copy()

    if snapshot_ts is not None and snapshot_ts != "ALL":
        filtered = filtered[filtered["capture_timestamp"] == snapshot_ts]

    side_norm = (side_filter or "Semua").strip().lower()
    if side_norm in ("buyer", "seller"):
        filtered = filtered[filtered["side"].astype(str).str.lower() == side_norm]

    if selected_brokers:
        codes_upper = {c.strip().upper() for c in selected_brokers if c}
        filtered = filtered[
            filtered["broker_code"].fillna("").astype(str).str.upper().isin(codes_upper)
        ]

    return filtered


def compute_broker_kpis(df: pd.DataFrame) -> Dict[str, Any]:
    """Compute Broker Summary KPIs strictly from filtered actual database records."""
    if df.empty:
        return {
            "total_records": 0,
            "total_buy_lot": 0,
            "total_sell_lot": 0,
            "total_buy_val": 0.0,
            "total_sell_val": 0.0,
            "net_flow_lot": 0,
            "buyer_rows": 0,
            "seller_rows": 0,
            "unique_brokers": 0,
            "valid_pct": None,
            "top_buyer_code": None,
            "top_buyer_avg": None,
            "top_buyer_val": None,
            "top_seller_code": None,
            "top_seller_avg": None,
            "top_seller_val": None,
        }

    side_series = df["side"].fillna("").astype(str).str.lower()
    buyer_df = df[side_series == "buyer"]
    seller_df = df[side_series == "seller"]

    total_buy_lot = int(buyer_df["lot"].dropna().sum()) if not buyer_df.empty else 0
    total_sell_lot = int(seller_df["lot"].dropna().sum()) if not seller_df.empty else 0
    total_buy_val = float(buyer_df["val"].dropna().sum()) if not buyer_df.empty else 0.0
    total_sell_val = float(seller_df["val"].dropna().sum()) if not seller_df.empty else 0.0

    def _top_broker(slice_df: pd.DataFrame):
        valid_rows = slice_df[slice_df["broker_code"].notna()].copy()
        if valid_rows.empty:
            return None, None, None
        sort_col = "val" if valid_rows["val"].notna().any() else "lot"
        if valid_rows[sort_col].notna().any():
            top_row = valid_rows.sort_values(sort_col, ascending=False, na_position="last").iloc[0]
        else:
            top_row = valid_rows.iloc[0]
        return (
            str(top_row["broker_code"]),
            float(top_row["avg_price"]) if pd.notna(top_row.get("avg_price")) else None,
            float(top_row["val"]) if pd.notna(top_row.get("val")) else None,
        )

    tb_code, tb_avg, tb_val = _top_broker(buyer_df)
    ts_code, ts_avg, ts_val = _top_broker(seller_df)

    valid_count = int((df["validation_status"] == "valid").sum()) if "validation_status" in df.columns else len(df)
    valid_pct = round((valid_count / len(df)) * 100.0, 1) if len(df) > 0 else None

    return {
        "total_records": len(df),
        "total_buy_lot": total_buy_lot,
        "total_sell_lot": total_sell_lot,
        "total_buy_val": total_buy_val,
        "total_sell_val": total_sell_val,
        "net_flow_lot": total_buy_lot - total_sell_lot,
        "buyer_rows": len(buyer_df),
        "seller_rows": len(seller_df),
        "unique_brokers": int(df["broker_code"].dropna().nunique()),
        "valid_pct": valid_pct,
        "top_buyer_code": tb_code,
        "top_buyer_avg": tb_avg,
        "top_buyer_val": tb_val,
        "top_seller_code": ts_code,
        "top_seller_avg": ts_avg,
        "top_seller_val": ts_val,
    }


def sort_broker_df(df: pd.DataFrame, sort_by: str = "Nilai (Value)") -> pd.DataFrame:
    """Sort Broker Summary rows by Value, Lot, or Rank (broker_order)."""
    if df.empty:
        return df.copy()
    key = (sort_by or "Nilai (Value)").lower()
    if "lot" in key:
        return df.sort_values(by=["lot", "val"], ascending=[False, False], na_position="last").copy()
    if "peringkat" in key or "rank" in key:
        return df.sort_values(by=["broker_order", "val"], ascending=[True, False], na_position="last").copy()
    return df.sort_values(by=["val", "lot"], ascending=[False, False], na_position="last").copy()


def format_broker_display_table(df: pd.DataFrame, sort_by: str = "Peringkat") -> pd.DataFrame:
    """Format a Broker Summary slice into a readable table for Streamlit display."""
    if df.empty:
        return pd.DataFrame()

    ordered = sort_broker_df(df, sort_by=sort_by)

    disp = pd.DataFrame({
        "#": ordered["broker_order"].apply(lambda x: int(x) if pd.notna(x) else None),
        "Broker": ordered["broker_code"].fillna("—"),
        "Lot": ordered["lot"].apply(lambda x: f"{int(x):,}" if pd.notna(x) else "—"),
        "Value": ordered["val"].apply(format_idr_value),
        "Avg": ordered["avg_price"].apply(lambda x: f"{x:,.0f}" if pd.notna(x) else "—"),
        "Status": ordered["validation_status"].fillna("unknown").map(
            lambda s: "Valid" if s == "valid" else "Review" if s == "needs_review" else "Invalid"
        ),
    })
    return disp


def prepare_butterfly_chart_data(
    df: pd.DataFrame,
    metric: str = "val",
    top_n: int = 10,
) -> Dict[str, pd.DataFrame]:
    """
    Prepare Top Buyers (left) and Top Sellers (right) DataFrames aligned by rank
    for the reference PDF diverging butterfly chart (Gambar 4.5).
    """
    empty = {"buyers": pd.DataFrame(), "sellers": pd.DataFrame()}
    if df.empty:
        return empty

    metric_col = "val" if metric == "val" else "lot"
    valid = df[df["broker_code"].notna() & df[metric_col].notna()].copy()
    if valid.empty:
        return empty

    valid["side"] = valid["side"].fillna("").astype(str).str.lower()

    def _side_top(side_name: str) -> pd.DataFrame:
        sub = valid[valid["side"] == side_name]
        if sub.empty:
            return pd.DataFrame()
        agg = (
            sub.groupby("broker_code", as_index=False)
            .agg(
                lot=("lot", "sum"),
                val=("val", "sum"),
                avg_price=("avg_price", "mean"),
            )
            .sort_values(metric_col, ascending=False)
            .head(top_n)
            .reset_index(drop=True)
        )
        agg["rank"] = agg.index + 1
        agg["metric_val"] = agg[metric_col].astype(float)
        agg["label"] = (
            agg["val"].apply(format_idr_value)
            if metric_col == "val"
            else agg["lot"].apply(lambda x: f"{int(x):,}")
        )
        return agg

    return {
        "buyers": _side_top("buyer"),
        "sellers": _side_top("seller"),
    }


def prepare_broker_comparison_df(df: pd.DataFrame, top_n: int = 12) -> pd.DataFrame:
    """Aggregate actual Broker Summary rows by broker_code and side for comparison charts."""
    if df.empty:
        return pd.DataFrame()

    valid = df[df["broker_code"].notna() & df["lot"].notna()].copy()
    if valid.empty:
        return pd.DataFrame()

    valid["side"] = valid["side"].fillna("unknown").astype(str).str.lower()
    grouped = (
        valid.groupby(["broker_code", "side"], as_index=False)
        .agg(
            total_lot=("lot", "sum"),
            total_val=("val", "sum"),
            avg_price=("avg_price", "mean"),
        )
    )

    top_codes = (
        grouped.groupby("broker_code")["total_lot"]
        .sum()
        .nlargest(top_n)
        .index
    )
    return grouped[grouped["broker_code"].isin(top_codes)].copy()


def prepare_broker_trend_df(df: pd.DataFrame, top_n: int = 6) -> pd.DataFrame:
    """
    Build a time-series trend DataFrame across capture timestamps when >= 2 timestamps exist.
    Returns empty DataFrame if fewer than 2 timestamps exist in actual records.
    """
    if df.empty or "capture_timestamp" not in df.columns:
        return pd.DataFrame()

    valid = df[df["broker_code"].notna() & df["lot"].notna()].copy()
    if valid.empty or valid["capture_timestamp"].nunique() < 2:
        return pd.DataFrame()

    valid["side"] = valid["side"].fillna("unknown").astype(str).str.lower()
    valid["signed_lot"] = valid.apply(
        lambda r: int(r["lot"]) if r["side"] == "buyer" else -int(r["lot"]) if r["side"] == "seller" else 0,
        axis=1,
    )

    top_codes = (
        valid.groupby("broker_code")["lot"]
        .sum()
        .nlargest(top_n)
        .index
    )
    trend = (
        valid[valid["broker_code"].isin(top_codes)]
        .groupby(["capture_timestamp", "broker_code", "side"], as_index=False)
        .agg(lot=("lot", "sum"), signed_lot=("signed_lot", "sum"))
        .sort_values("capture_timestamp")
    )
    return trend


def summarize_job_message(status: str, error_message: Optional[str]) -> str:
    """
    Translate raw technical job exceptions into concise user-facing summaries
    for main tables while keeping full raw text inside Diagnostic Logs.
    """
    if status == "completed":
        return "Captured & stored cleanly"
    if status in ("processing", "pending"):
        return "Job in progress"
    if not error_message:
        return "Failed without diagnostic detail"

    msg_lower = error_message.lower()
    if "stockbit window" in msg_lower or "window" in msg_lower:
        return "Target window unavailable"
    if "ocr" in msg_lower or "no text" in msg_lower:
        return "OCR extraction failed"
    if "database" in msg_lower or "snapshot" in msg_lower:
        return "Database storage error"
    if "timed out" in msg_lower or "interrupted" in msg_lower:
        return "Job interrupted or timed out"
    return "Execution error (see diagnostics)"


def compute_warehouse_validity(stats: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Combine Broker Summary and Orderbook validation stats into a unified quality summary."""
    if not stats:
        return {
            "total_evaluated": 0,
            "valid": 0,
            "needs_review": 0,
            "invalid": 0,
            "valid_pct": None,
        }

    valid = int(stats.get("valid_orderbook", 0)) + int(stats.get("valid_broker", 0))
    review = int(stats.get("review_orderbook", 0)) + int(stats.get("review_broker", 0))
    invalid = int(stats.get("invalid_orderbook", 0)) + int(stats.get("invalid_broker", 0))
    total = valid + review + invalid
    valid_pct = round((valid / total) * 100.0, 1) if total > 0 else None

    return {
        "total_evaluated": total,
        "valid": valid,
        "needs_review": review,
        "invalid": invalid,
        "valid_pct": valid_pct,
    }


def build_export_dataframe(
    dataset: str,
    symbol: str,
    start_dt: datetime,
    end_dt: datetime,
    side_filter: str = "Semua",
    broker_codes: Optional[List[str]] = None,
    limit: int = 10000,
) -> pd.DataFrame:
    """Fetch and filter warehouse data for CSV/Excel export."""
    if dataset == "Orderbook Snapshots":
        records = query_orderbook_range(symbol, start_dt, end_dt, limit=limit)
        return orderbook_records_to_df(records)

    records = query_broker_summary_range(symbol, start_dt, end_dt, limit=limit)
    df = broker_records_to_df(records)
    return filter_broker_summary_df(
        df,
        selected_brokers=broker_codes,
        side_filter=side_filter,
        snapshot_ts="ALL",
    )


def dataframe_to_excel_bytes(df: pd.DataFrame) -> bytes:
    """Serialize a DataFrame into an XLSX byte payload."""
    buf = BytesIO()
    df.to_excel(buf, index=False, engine="openpyxl")
    buf.seek(0)
    return buf.getvalue()
