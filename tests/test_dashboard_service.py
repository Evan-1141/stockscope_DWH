"""Tests for StockScope dashboard service layer and Streamlit UI rendering."""

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest

APP_PATH = str(Path(__file__).resolve().parent.parent / "src" / "app.py")

from src.dashboard_service import (
    compute_broker_kpis,
    compute_warehouse_validity,
    filter_broker_summary_df,
    format_broker_display_table,
    format_idr_value,
    prepare_broker_comparison_df,
    prepare_broker_trend_df,
    prepare_butterfly_chart_data,
    sort_broker_df,
    summarize_job_message,
)


def _sample_broker_df() -> pd.DataFrame:
    t1 = datetime(2026, 11, 25, 10, 0, 0)
    t2 = datetime(2026, 11, 25, 10, 5, 0)
    return pd.DataFrame([
        {"id": 1, "emiten": "BBCA", "capture_timestamp": t1, "broker_code": "YP", "side": "buyer", "broker_order": 1, "lot": 1000, "val": 9.5e9, "avg_price": 9500.0, "validation_status": "valid"},
        {"id": 2, "emiten": "BBCA", "capture_timestamp": t1, "broker_code": "CC", "side": "seller", "broker_order": 1, "lot": 600, "val": 5.7e9, "avg_price": 9525.0, "validation_status": "valid"},
        {"id": 3, "emiten": "BBCA", "capture_timestamp": t2, "broker_code": "YP", "side": "buyer", "broker_order": 1, "lot": 1400, "val": 13.3e9, "avg_price": 9510.0, "validation_status": "needs_review"},
        {"id": 4, "emiten": "BBCA", "capture_timestamp": t2, "broker_code": "AK", "side": "seller", "broker_order": 1, "lot": 900, "val": 8.5e9, "avg_price": 9500.0, "validation_status": "valid"},
    ])


def test_filter_broker_summary_by_side_and_codes():
    df = _sample_broker_df()
    buyers = filter_broker_summary_df(df, selected_brokers=["yp"], side_filter="Buyer", snapshot_ts="ALL")
    assert len(buyers) == 2
    assert set(buyers["broker_code"]) == {"YP"}
    assert set(buyers["side"]) == {"buyer"}


def test_compute_broker_kpis_exact_totals():
    df = _sample_broker_df()
    kpis = compute_broker_kpis(df)
    assert kpis["total_records"] == 4
    assert kpis["total_buy_lot"] == 2400
    assert kpis["total_sell_lot"] == 1500
    assert kpis["net_flow_lot"] == 900
    assert kpis["unique_brokers"] == 3
    assert kpis["valid_pct"] == 75.0
    assert kpis["top_buyer_code"] == "YP"
    assert kpis["top_seller_code"] == "AK"


def test_prepare_broker_comparison_and_trend():
    df = _sample_broker_df()
    comp = prepare_broker_comparison_df(df, top_n=5)
    assert not comp.empty
    assert set(comp["broker_code"]) == {"YP", "CC", "AK"}

    # Diverging butterfly chart data
    butterfly = prepare_butterfly_chart_data(df, metric="val", top_n=5)
    assert list(butterfly["buyers"]["broker_code"]) == ["YP"]
    assert list(butterfly["sellers"]["broker_code"]) == ["AK", "CC"]

    # Sorting by Lot, Value, Peringkat
    by_lot = sort_broker_df(df, "Lot")
    assert by_lot.iloc[0]["lot"] == 1400

    # With 2 timestamps, trend is populated
    trend = prepare_broker_trend_df(df, top_n=5)
    assert not trend.empty
    assert trend["capture_timestamp"].nunique() == 2

    # With only 1 timestamp, trend must remain empty (never fabricated)
    single_ts = df[df["capture_timestamp"] == df["capture_timestamp"].iloc[0]]
    assert prepare_broker_trend_df(single_ts).empty


def test_format_idr_value_and_display_table_handles_missing():
    assert format_idr_value(None) == "—"
    assert format_idr_value(12_500_000_000.0) == "12.50B"
    assert format_idr_value(450_000_000.0) == "450.00M"

    df = pd.DataFrame([
        {"capture_timestamp": datetime.now(), "broker_order": 1, "broker_code": "YP", "lot": None, "val": None, "avg_price": 9500.0, "validation_status": "needs_review"}
    ])
    disp = format_broker_display_table(df)
    assert disp.iloc[0]["Lot"] == "—"
    assert disp.iloc[0]["Value"] == "—"
    assert disp.iloc[0]["Status"] == "Review"


def test_compute_warehouse_validity_and_job_summaries():
    validity = compute_warehouse_validity({
        "valid_orderbook": 8,
        "review_orderbook": 1,
        "invalid_orderbook": 1,
        "valid_broker": 10,
        "review_broker": 0,
        "invalid_broker": 0,
    })
    assert validity["total_evaluated"] == 20
    assert validity["valid"] == 18
    assert validity["valid_pct"] == 90.0

    assert summarize_job_message("completed", None) == "Captured & stored cleanly"
    assert summarize_job_message("failed", "WindowNotFoundError: Stockbit window missing") == "Target window unavailable"
    assert summarize_job_message("failed", "OCR detected no text") == "OCR extraction failed"


def test_butterfly_chart_builder_produces_valid_altair_spec():
    """Verify the PDF-reference diverging butterfly chart compiles to a valid Vega-Lite spec."""
    from src.ui_components import build_broker_butterfly_chart

    df = _sample_broker_df()
    bf = prepare_butterfly_chart_data(df, metric="val", top_n=10)
    chart = build_broker_butterfly_chart(bf["buyers"], bf["sellers"], metric_label="Value")
    spec = chart.to_dict()
    assert "hconcat" in spec
    assert len(spec["hconcat"]) == 2


def test_saved_broker_jobs_and_stocks_captured_summary():
    """Verify new database read helpers work cleanly against an in-memory warehouse."""
    from datetime import date
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import src.database as db
    from src.database import Base

    db.reset_engine()
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    db._engine = engine
    db._SessionFactory = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)

    try:
        now = datetime(2026, 12, 2, 17, 40, 0)
        sid = db.create_session_record(now)
        jid = db.create_job_record(
            sid, "BBCA", "broker_summary", now,
            source_method="uia", source_trade_date=date(2026, 12, 1),
            transaction_mode="net", content_hash="abc123",
        )
        df = pd.DataFrame([
            {"emiten": "BBCA", "capture_timestamp": now, "broker_code": "ZP", "side": "buyer", "order": 1, "lot": 371900, "val": 224.8e9, "avg_price": 6040.0, "validation_status": "valid"},
            {"emiten": "BBCA", "capture_timestamp": now, "broker_code": "CC", "side": "seller", "order": 1, "lot": 200100, "val": 120.7e9, "avg_price": 6035.0, "validation_status": "valid"},
        ])
        assert db.save_broker_summary_snapshots(jid, df) is True
        db.update_job_status(jid, "completed", stored_at=now)
        db.update_session_status(sid, "completed", finished_at=now)

        saved = db.get_saved_broker_summary_jobs(emiten="BBCA")
        assert len(saved) == 1
        assert saved[0]["job_id"] == jid
        assert saved[0]["source_method"] == "uia"
        assert saved[0]["total_rows"] == 2

        by_job = db.get_broker_summary_by_job(jid)
        assert len(by_job) == 2

        stocks = db.get_stocks_captured_summary()
        assert len(stocks) == 1
        assert stocks[0]["Stock"] == "BBCA"
        assert stocks[0]["Broker Rows"] == 2
        assert stocks[0]["Latest Method"] == "UIA"
    finally:
        db.reset_engine()

