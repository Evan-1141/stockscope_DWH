"""Tests for the UIA-only Broker Summary persistence path."""

import json
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import pandas as pd

import src.database as db
import src.uia_capture as uia_capture
from src.database import Base, BrokerSummarySnapshot, CaptureJob
from src.uia_stockbit import extract_broker_summary_rows


FIXTURE = Path(__file__).parent / "fixtures" / "uia_broker_summary_observed.json"


def _extraction():
    nodes = {node["id"]: node for node in json.loads(FIXTURE.read_text(encoding="utf-8"))["nodes"]}
    result = extract_broker_summary_rows(nodes)
    assert result["error"] is None
    return result


def setup_function():
    db.reset_engine()
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    db._engine = engine
    db._SessionFactory = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)


def teardown_function():
    db.reset_engine()


def test_parse_display_number_keeps_stockbit_units_exact():
    assert uia_capture.parse_display_number("371.9K") == 371_900
    assert uia_capture.parse_display_number("224.8B") == 224_800_000_000
    assert uia_capture.parse_display_number("6,040") == 6040
    assert uia_capture.parse_display_number(None) is None
    assert uia_capture.parse_display_number("-") is None


def test_uia_rows_keep_missing_cells_as_null_and_not_zero():
    frame = uia_capture.uia_rows_to_dataframe(_extraction()["rows"], "BBCA", __import__("datetime").datetime(2026, 12, 1))
    assert set(frame["side"]) == {"buyer", "seller"}
    assert frame.iloc[0]["broker_code"] == "BK"
    incomplete = frame[frame["broker_code"] == "MG"].iloc[0]
    assert pd.isna(incomplete["lot"])
    assert pd.isna(incomplete["avg_price"])
    assert incomplete["validation_status"] == "needs_review"


def test_persist_uia_capture_stores_metadata_and_skips_identical_snapshot(monkeypatch):
    monkeypatch.setattr(uia_capture, "init_database", lambda: True)
    extraction = _extraction()
    first = uia_capture.persist_uia_broker_summary(extraction, "BBCA", date(2026, 12, 1), "net")
    assert first["success"] is True
    assert first["deduplicated"] is False
    assert first["records_saved"] > 0

    second = uia_capture.persist_uia_broker_summary(extraction, "BBCA", date(2026, 12, 1), "net")
    assert second["success"] is True
    assert second["deduplicated"] is True
    assert second["job_id"] == first["job_id"]

    session = db.get_session()
    job = session.get(CaptureJob, first["job_id"])
    assert job.source_method == "uia"
    assert job.source_trade_date == date(2026, 12, 1)
    assert job.transaction_mode == "net"
    assert session.query(BrokerSummarySnapshot).count() == first["records_saved"]
    incomplete = session.query(BrokerSummarySnapshot).filter_by(broker_code="MG").one()
    assert incomplete.lot is None
    assert incomplete.avg_price is None
    session.close()
