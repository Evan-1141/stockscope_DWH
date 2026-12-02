"""
Tests for StockScope Database Module.
Verifies schema initialization, CRUD operations, transactional persistence,
rollback on failure, and query functions.
"""

from datetime import datetime, timedelta
import pytest
import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import src.database as db
from src.database import (
    Base,
    CaptureSession,
    CaptureJob,
    OrderbookSnapshot,
    BrokerSummarySnapshot,
    OcrAuditLog,
    create_session_record,
    update_session_status,
    create_job_record,
    update_job_status,
    save_orderbook_snapshots,
    save_broker_summary_snapshots,
    save_ocr_audit_logs,
    get_capture_history,
    get_overview_stats,
    query_orderbook_range,
    query_broker_summary_range,
)


def test_database_connection_check():
    """Test db.test_connection returns boolean."""
    res = db.test_connection()
    assert isinstance(res, bool)


@pytest.fixture(autouse=True)
def setup_test_db():
    """Setup isolated in-memory SQLite database for testing ORM and CRUD logic."""
    db.reset_engine()
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    db._engine = test_engine
    db._SessionFactory = sessionmaker(bind=test_engine)
    Base.metadata.create_all(test_engine)
    
    yield test_engine
    
    db.reset_engine()


def test_session_lifecycle():
    """Test creating and updating a capture session."""
    now = datetime.now()
    session_id = create_session_record(now)
    assert session_id is not None
    assert session_id > 0
    
    # Update status to completed
    finished = now + timedelta(seconds=10)
    update_session_status(session_id, "completed", finished_at=finished)
    
    s = db.get_session()
    record = s.query(CaptureSession).filter_by(id=session_id).first()
    assert record is not None
    assert record.status == "completed"
    assert record.finished_at is not None
    s.close()


def test_job_lifecycle():
    """Test creating and updating capture jobs."""
    now = datetime.now()
    session_id = create_session_record(now)
    job_id = create_job_record(session_id, "BBCA", "orderbook", now)
    assert job_id is not None
    
    update_job_status(job_id, "completed", stored_at=now + timedelta(seconds=2))
    
    s = db.get_session()
    job = s.query(CaptureJob).filter_by(id=job_id).first()
    assert job is not None
    assert job.emiten == "BBCA"
    assert job.data_type == "orderbook"
    assert job.status == "completed"
    s.close()


def test_save_orderbook_snapshots():
    """Test saving orderbook DataFrame into OrderbookSnapshot table."""
    now = datetime.now()
    session_id = create_session_record(now)
    job_id = create_job_record(session_id, "BBCA", "orderbook", now)
    
    df = pd.DataFrame([
        {
            "emiten": "BBCA",
            "capture_timestamp": now,
            "level": 1,
            "bid_price": 9500,
            "bid_lot": 15000,
            "offer_price": 9525,
            "offer_lot": 20000,
            "validation_status": "valid",
        },
        {
            "emiten": "BBCA",
            "capture_timestamp": now,
            "level": 2,
            "bid_price": 9475,
            "bid_lot": 10000,
            "offer_price": 9550,
            "offer_lot": 12000,
            "validation_status": "valid",
        },
    ])
    
    success = save_orderbook_snapshots(job_id, df)
    assert success is True
    
    snapshots = query_orderbook_range("BBCA")
    assert len(snapshots) == 2
    assert snapshots[0].bid_price in (9500, 9475)


def test_save_broker_summary_snapshots():
    """Test saving broker summary records."""
    now = datetime.now()
    session_id = create_session_record(now)
    job_id = create_job_record(session_id, "BBRI", "broker_summary", now)
    
    df = pd.DataFrame([
        {
            "emiten": "BBRI",
            "capture_timestamp": now,
            "broker_code": "YP",
            "side": "buyer",
            "order": 1,
            "lot": 50000,
            "val": 45000000000.0,
            "avg_price": 4750.0,
            "validation_status": "valid",
        },
        {
            "emiten": "BBRI",
            "capture_timestamp": now,
            "broker_code": "CC",
            "side": "seller",
            "order": 1,
            "lot": 30000,
            "val": 27000000000.0,
            "avg_price": 4760.0,
            "validation_status": "valid",
        },
    ])
    
    success = save_broker_summary_snapshots(job_id, df)
    assert success is True
    
    snapshots = query_broker_summary_range("BBRI")
    assert len(snapshots) == 2
    codes = {s.broker_code for s in snapshots}
    assert codes == {"YP", "CC"}


def test_save_ocr_audit_logs():
    """Test saving OCR audit logs."""
    now = datetime.now()
    session_id = create_session_record(now)
    job_id = create_job_record(session_id, "BBCA", "orderbook", now)
    
    detections = [
        {"field_name": "bid_price", "text": "9500", "normalized_value": "9500", "confidence": 0.98, "validation_status": "valid"},
        {"field_name": "offer_price", "text": "9525", "normalized_value": "9525", "confidence": 0.95, "validation_status": "valid"},
    ]
    
    success = save_ocr_audit_logs(job_id, detections, processed_at=now)
    assert success is True
    
    s = db.get_session()
    logs = s.query(OcrAuditLog).filter_by(job_id=job_id).all()
    assert len(logs) == 2
    s.close()


def test_overview_stats():
    """Test aggregation of stats across jobs and snapshots."""
    now = datetime.now()
    session_id = create_session_record(now)
    job1 = create_job_record(session_id, "BBCA", "orderbook", now)
    update_job_status(job1, "completed", stored_at=now)
    
    job2 = create_job_record(session_id, "BMRI", "orderbook", now)
    update_job_status(job2, "failed", error_message="Simulated error")
    
    stats = get_overview_stats()
    assert stats["total_jobs"] == 2
    assert stats["completed_jobs"] == 1
    assert stats["failed_jobs"] == 1
    assert stats["distinct_emitens"] == 2


def test_transaction_rollback_on_error():
    """Test that if an invalid record causes an exception, changes are rolled back."""
    now = datetime.now()
    session_id = create_session_record(now)
    job_id = create_job_record(session_id, "BBCA", "orderbook", now)
    
    # We create a dataframe where one row will fail database constraints or type errors
    # In SQLite/SQLAlchemy, feeding a non-integer or bad object where int is expected
    bad_df = pd.DataFrame([
        {
            "emiten": "BBCA",
            "capture_timestamp": now,
            "level": "not_an_int",  # will raise ValueError on int() conversion in save_orderbook_snapshots
            "bid_price": 9500,
        }
    ])
    
    success = save_orderbook_snapshots(job_id, bad_df)
    assert success is False  # Must return False and rollback safely
    
    # Ensure no rows were partially committed
    snapshots = query_orderbook_range("BBCA")
    assert len(snapshots) == 0
