"""
StockScope Database Module
Manages MySQL connection, schema, and CRUD operations using SQLAlchemy.
"""

import logging
from datetime import date, datetime
from typing import Optional, List, Dict, Any
import pandas as pd

from sqlalchemy import (
    create_engine,
    text,
    Column,
    Integer,
    BigInteger,
    String,
    Float,
    DateTime,
    Date,
    Text,
    ForeignKey,
    Index,
    Enum as SAEnum,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Session,
    sessionmaker,
    relationship,
)
from sqlalchemy.exc import SQLAlchemyError

from src.config import DATABASE_URL, DATABASE_URL_NO_DB, DB_NAME, setup_logging
from src.utils import now_local

logger = setup_logging("stockscope.database")


# --- ORM Models ---

class Base(DeclarativeBase):
    pass


class CaptureSession(Base):
    __tablename__ = "capture_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    started_at = Column(DateTime, nullable=False)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(20), nullable=False, default="running")  # running, completed, failed
    error_message = Column(Text, nullable=True)

    jobs = relationship("CaptureJob", back_populates="session", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<CaptureSession(id={self.id}, status='{self.status}')>"


class CaptureJob(Base):
    __tablename__ = "capture_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(Integer, ForeignKey("capture_sessions.id"), nullable=False)
    emiten = Column(String(10), nullable=False)
    data_type = Column(String(20), nullable=False)  # orderbook, broker_summary
    captured_at = Column(DateTime, nullable=False)
    ocr_processed_at = Column(DateTime, nullable=True)
    stored_at = Column(DateTime, nullable=True)
    status = Column(String(20), nullable=False, default="pending")  # pending, processing, completed, failed
    error_message = Column(Text, nullable=True)
    raw_screenshot_path = Column(String(500), nullable=True)
    # UIA captures do not create screenshots or OCR logs.  These fields retain
    # the source context necessary to audit a stored Broker Summary snapshot.
    source_method = Column(String(20), nullable=True)
    source_trade_date = Column(Date, nullable=True)
    transaction_mode = Column(String(20), nullable=True)
    content_hash = Column(String(64), nullable=True)

    session = relationship("CaptureSession", back_populates="jobs")
    orderbook_snapshots = relationship("OrderbookSnapshot", back_populates="job", cascade="all, delete-orphan")
    broker_summary_snapshots = relationship("BrokerSummarySnapshot", back_populates="job", cascade="all, delete-orphan")
    ocr_audit_logs = relationship("OcrAuditLog", back_populates="job", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_capture_jobs_emiten", "emiten"),
        Index("ix_capture_jobs_captured_at", "captured_at"),
        Index("ix_capture_jobs_status", "status"),
    )

    def __repr__(self):
        return f"<CaptureJob(id={self.id}, emiten='{self.emiten}', type='{self.data_type}')>"


class OrderbookSnapshot(Base):
    __tablename__ = "orderbook_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(Integer, ForeignKey("capture_jobs.id"), nullable=False)
    emiten = Column(String(10), nullable=False)
    capture_timestamp = Column(DateTime, nullable=False)
    level = Column(Integer, nullable=False)
    bid_price = Column(BigInteger, nullable=True)
    bid_lot = Column(BigInteger, nullable=True)
    offer_price = Column(BigInteger, nullable=True)
    offer_lot = Column(BigInteger, nullable=True)
    validation_status = Column(String(20), nullable=False, default="valid")

    job = relationship("CaptureJob", back_populates="orderbook_snapshots")

    __table_args__ = (
        Index("ix_orderbook_emiten_ts", "emiten", "capture_timestamp"),
    )

    def __repr__(self):
        return f"<OrderbookSnapshot(id={self.id}, emiten='{self.emiten}', level={self.level})>"


class BrokerSummarySnapshot(Base):
    __tablename__ = "broker_summary_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(Integer, ForeignKey("capture_jobs.id"), nullable=False)
    emiten = Column(String(10), nullable=False)
    capture_timestamp = Column(DateTime, nullable=False)
    broker_code = Column(String(10), nullable=True)
    side = Column(String(10), nullable=True)  # buyer, seller
    broker_order = Column(Integer, nullable=True)
    lot = Column(BigInteger, nullable=True)
    val = Column(Float, nullable=True)
    avg_price = Column(Float, nullable=True)
    validation_status = Column(String(20), nullable=False, default="valid")

    job = relationship("CaptureJob", back_populates="broker_summary_snapshots")

    __table_args__ = (
        Index("ix_broker_emiten_ts", "emiten", "capture_timestamp"),
        Index("ix_broker_code", "broker_code"),
    )

    def __repr__(self):
        return f"<BrokerSummarySnapshot(id={self.id}, emiten='{self.emiten}', broker='{self.broker_code}')>"


class OcrAuditLog(Base):
    __tablename__ = "ocr_audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(Integer, ForeignKey("capture_jobs.id"), nullable=False)
    field_name = Column(String(50), nullable=False)
    raw_text = Column(Text, nullable=True)
    normalized_value = Column(String(200), nullable=True)
    confidence_score = Column(Float, nullable=True)
    validation_status = Column(String(20), nullable=False, default="valid")
    processed_at = Column(DateTime, nullable=False)

    job = relationship("CaptureJob", back_populates="ocr_audit_logs")

    __table_args__ = (
        Index("ix_ocr_audit_job", "job_id"),
    )

    def __repr__(self):
        return f"<OcrAuditLog(id={self.id}, field='{self.field_name}')>"


# --- Engine & Session ---

_engine = None
_SessionFactory = None


def get_engine(url: Optional[str] = None):
    """Get or create the SQLAlchemy engine."""
    global _engine
    if _engine is None:
        db_url = url or DATABASE_URL
        connect_args = {}
        if "mysql" in db_url:
            connect_args["connect_timeout"] = 3
        _engine = create_engine(
            db_url,
            pool_pre_ping=True,
            pool_recycle=3600,
            echo=False,
            connect_args=connect_args,
        )
        logger.info("Database engine created")
    return _engine


def get_session() -> Session:
    """Get a new database session."""
    global _SessionFactory
    if _SessionFactory is None:
        engine = get_engine()
        _SessionFactory = sessionmaker(bind=engine)
    return _SessionFactory()


def reset_engine():
    """Reset engine and session factory (for testing or reconnection)."""
    global _engine, _SessionFactory
    if _engine:
        _engine.dispose()
    _engine = None
    _SessionFactory = None


# --- Database Initialization ---

def create_database_if_not_exists():
    """Create the database if it doesn't already exist. Safe to run multiple times."""
    try:
        engine_no_db = create_engine(DATABASE_URL_NO_DB)
        with engine_no_db.connect() as conn:
            conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"))
            conn.commit()
        engine_no_db.dispose()
        logger.info(f"Database '{DB_NAME}' ensured to exist")
        return True
    except Exception as e:
        logger.error(f"Failed to create database: {e}")
        return False


def init_tables():
    """
    Create all tables if they don't exist.
    Safe to run multiple times — does not drop existing tables or data.
    """
    try:
        engine = get_engine()
        Base.metadata.create_all(engine, checkfirst=True)
        _upgrade_capture_job_metadata(engine)
        logger.info("All tables initialized (checkfirst=True)")
        return True
    except Exception as e:
        logger.error(f"Failed to initialize tables: {e}")
        return False


def _upgrade_capture_job_metadata(engine) -> None:
    """Add UIA audit columns to existing installations without altering old data."""
    from sqlalchemy import inspect

    wanted = {
        "source_method": "VARCHAR(20) NULL",
        "source_trade_date": "DATE NULL",
        "transaction_mode": "VARCHAR(20) NULL",
        "content_hash": "VARCHAR(64) NULL",
    }
    existing = {column["name"] for column in inspect(engine).get_columns("capture_jobs")}
    missing = [(name, ddl) for name, ddl in wanted.items() if name not in existing]
    if not missing:
        return
    with engine.begin() as conn:
        for name, ddl in missing:
            conn.execute(text(f"ALTER TABLE capture_jobs ADD COLUMN {name} {ddl}"))
    logger.info("Added UIA capture metadata columns: %s", ", ".join(name for name, _ in missing))


def init_database() -> bool:
    """Full database initialization: create DB + tables."""
    if not create_database_if_not_exists():
        return False
    return init_tables()


def test_connection() -> bool:
    """Test database connectivity. Returns True if successful."""
    try:
        engine = get_engine()
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            result.fetchone()
        logger.info("Database connection test: OK")
        return True
    except Exception as e:
        logger.error(f"Database connection test failed: {e}")
        return False


# --- CRUD Operations ---

def create_session_record(started_at: datetime) -> Optional[int]:
    """Create a new capture session. Returns session ID."""
    session = get_session()
    try:
        record = CaptureSession(started_at=started_at, status="running")
        session.add(record)
        session.commit()
        session_id = record.id
        logger.info(f"Created capture session: {session_id}")
        return session_id
    except SQLAlchemyError as e:
        session.rollback()
        logger.error(f"Failed to create session: {e}")
        return None
    finally:
        session.close()


def update_session_status(
    session_id: int,
    status: str,
    finished_at: Optional[datetime] = None,
    error_message: Optional[str] = None,
):
    """Update capture session status."""
    session = get_session()
    try:
        record = session.get(CaptureSession, session_id)
        if record:
            record.status = status
            if finished_at:
                record.finished_at = finished_at
            if error_message:
                record.error_message = error_message
            session.commit()
            logger.info(f"Session {session_id} updated: status={status}")
    except (SQLAlchemyError, Exception) as e:
        session.rollback()
        logger.error(f"Failed to update session {session_id}: {e}")
    finally:
        session.close()


def create_job_record(
    session_id: int,
    emiten: str,
    data_type: str,
    captured_at: datetime,
    raw_screenshot_path: Optional[str] = None,
    source_method: Optional[str] = None,
    source_trade_date: Optional[date] = None,
    transaction_mode: Optional[str] = None,
    content_hash: Optional[str] = None,
) -> Optional[int]:
    """Create a new capture job. Returns job ID."""
    session = get_session()
    try:
        record = CaptureJob(
            session_id=session_id,
            emiten=emiten,
            data_type=data_type,
            captured_at=captured_at,
            status="pending",
            raw_screenshot_path=raw_screenshot_path,
            source_method=source_method,
            source_trade_date=source_trade_date,
            transaction_mode=transaction_mode,
            content_hash=content_hash,
        )
        session.add(record)
        session.commit()
        job_id = record.id
        logger.info(f"Created job {job_id}: {emiten}/{data_type}")
        return job_id
    except (SQLAlchemyError, Exception) as e:
        session.rollback()
        logger.error(f"Failed to create job: {e}")
        return None
    finally:
        session.close()


def get_completed_job_by_content_hash(content_hash: str) -> Optional[int]:
    """Return an existing completed UIA job for the same source content."""
    if not content_hash:
        return None
    session = get_session()
    try:
        job = (
            session.query(CaptureJob)
            .filter(CaptureJob.content_hash == content_hash, CaptureJob.status == "completed")
            .order_by(CaptureJob.id.desc())
            .first()
        )
        return job.id if job else None
    except Exception as exc:
        logger.warning("Could not check duplicate UIA capture: %s", exc)
        return None
    finally:
        session.close()


def update_job_status(
    job_id: int,
    status: str,
    ocr_processed_at: Optional[datetime] = None,
    stored_at: Optional[datetime] = None,
    error_message: Optional[str] = None,
):
    """Update capture job status."""
    session = get_session()
    try:
        record = session.get(CaptureJob, job_id)
        if record:
            record.status = status
            if ocr_processed_at:
                record.ocr_processed_at = ocr_processed_at
            if stored_at:
                record.stored_at = stored_at
            if error_message:
                record.error_message = error_message
            session.commit()
    except (SQLAlchemyError, Exception) as e:
        session.rollback()
        logger.error(f"Failed to update job {job_id}: {e}")
    finally:
        session.close()


def save_orderbook_snapshots(
    job_id: int,
    df,  # pandas DataFrame
) -> bool:
    """
    Save orderbook snapshots to database in a transaction.
    If any row fails, the entire batch is rolled back.
    """
    session = get_session()
    try:
        records = []
        for _, row in df.iterrows():
            level_val = _to_int_or_none(row.get("level"))
            if level_val is None:
                raise ValueError(f"Invalid level value: {row.get('level')}")
            emiten_str = str(row.get("emiten", "") or "")[:10]
            cap_ts = row.get("capture_timestamp") or now_local()
            v_status = str(row.get("validation_status", "valid") or "valid")[:20]
            record = OrderbookSnapshot(
                job_id=job_id,
                emiten=emiten_str,
                capture_timestamp=cap_ts,
                level=level_val,
                bid_price=_to_int_or_none(row.get("bid_price")),
                bid_lot=_to_int_or_none(row.get("bid_lot")),
                offer_price=_to_int_or_none(row.get("offer_price")),
                offer_lot=_to_int_or_none(row.get("offer_lot")),
                validation_status=v_status,
            )
            records.append(record)
        
        session.add_all(records)
        session.commit()
        logger.info(f"Saved {len(records)} orderbook snapshots for job {job_id}")
        return True
    except (SQLAlchemyError, Exception) as e:
        session.rollback()
        logger.error(f"Failed to save orderbook snapshots for job {job_id}: {e}")
        return False
    finally:
        session.close()


def save_broker_summary_snapshots(
    job_id: int,
    df,  # pandas DataFrame
) -> bool:
    """
    Save broker summary snapshots to database in a transaction.
    Safely sanitizes and truncates string values to prevent MySQL DataError truncation crashes.
    """
    session = get_session()
    try:
        records = []
        for _, row in df.iterrows():
            emiten_str = str(row.get("emiten", "") or "")[:10]
            cap_ts = row.get("capture_timestamp") or now_local()
            raw_bc = row.get("broker_code")
            broker_c = str(raw_bc).strip()[:10] if raw_bc else None
            side_str = str(row.get("side", "buyer") or "buyer")[:10]
            v_status = str(row.get("validation_status", "valid") or "valid")[:20]

            record = BrokerSummarySnapshot(
                job_id=job_id,
                emiten=emiten_str,
                capture_timestamp=cap_ts,
                broker_code=broker_c,
                side=side_str,
                broker_order=_to_int_or_none(row.get("order")),
                lot=_to_int_or_none(row.get("lot")),
                val=_to_float_or_none(row.get("val")),
                avg_price=_to_float_or_none(row.get("avg_price")),
                validation_status=v_status,
            )
            records.append(record)
        
        session.add_all(records)
        session.commit()
        logger.info(f"Saved {len(records)} broker summary snapshots for job {job_id}")
        return True
    except (SQLAlchemyError, Exception) as e:
        session.rollback()
        logger.error(f"Failed to save broker summary snapshots for job {job_id}: {e}")
        return False
    finally:
        session.close()


def save_ocr_audit_logs(
    job_id: int,
    detections: List[Dict[str, Any]],
    processed_at: datetime,
) -> bool:
    """Save OCR audit logs for a job."""
    session = get_session()
    try:
        records = []
        for det in detections:
            field_name_str = str(det.get("field_name", "text") or "text")[:50]
            norm_val = str(det.get("normalized_value"))[:200] if det.get("normalized_value") is not None else None
            v_status = str(det.get("validation_status", "valid") or "valid")[:20]
            record = OcrAuditLog(
                job_id=job_id,
                field_name=field_name_str,
                raw_text=det.get("text"),
                normalized_value=norm_val,
                confidence_score=_to_float_or_none(det.get("confidence")),
                validation_status=v_status,
                processed_at=processed_at or now_local(),
            )
            records.append(record)
        
        session.add_all(records)
        session.commit()
        logger.info(f"Saved {len(records)} OCR audit logs for job {job_id}")
        return True
    except (SQLAlchemyError, Exception) as e:
        session.rollback()
        logger.error(f"Failed to save OCR audit logs: {e}")
        return False
    finally:
        session.close()
        session.close()


# --- Query Functions ---

def get_latest_orderbook(emiten: str, limit: int = 10):
    """Get the latest orderbook snapshots for an emiten."""
    session = get_session()
    try:
        results = (
            session.query(OrderbookSnapshot)
            .filter(OrderbookSnapshot.emiten == emiten)
            .order_by(OrderbookSnapshot.capture_timestamp.desc(), OrderbookSnapshot.level)
            .limit(limit * 10)  # Multiple levels per snapshot
            .all()
        )
        return results
    except Exception as e:
        logger.warning(f"Failed to query latest orderbook: {e}")
        return []
    finally:
        session.close()


def get_latest_broker_summary(emiten: str, limit: int = 10):
    """Get the latest broker summary snapshots for an emiten."""
    session = get_session()
    try:
        results = (
            session.query(BrokerSummarySnapshot)
            .filter(BrokerSummarySnapshot.emiten == emiten)
            .order_by(BrokerSummarySnapshot.capture_timestamp.desc())
            .limit(limit * 20)
            .all()
        )
        return results
    except Exception as e:
        logger.warning(f"Failed to query latest broker summary: {e}")
        return []
    finally:
        session.close()


def get_capture_history(limit: int = 50) -> List[Dict]:
    """Get recent capture jobs with session info and duration."""
    session = get_session()
    try:
        jobs = (
            session.query(CaptureJob)
            .order_by(CaptureJob.captured_at.desc())
            .limit(limit)
            .all()
        )
        history = []
        for j in jobs:
            duration = None
            if j.stored_at and j.captured_at:
                duration = round((j.stored_at - j.captured_at).total_seconds(), 2)
            elif j.ocr_processed_at and j.captured_at:
                duration = round((j.ocr_processed_at - j.captured_at).total_seconds(), 2)

            history.append({
                "id": j.id,
                "session_id": j.session_id,
                "emiten": j.emiten,
                "data_type": j.data_type,
                "captured_at": j.captured_at,
                "ocr_processed_at": j.ocr_processed_at,
                "stored_at": j.stored_at,
                "duration_seconds": duration,
                "status": j.status,
                "error_message": j.error_message,
                "raw_screenshot_path": j.raw_screenshot_path,
                "source_method": j.source_method,
                "source_trade_date": j.source_trade_date,
                "transaction_mode": j.transaction_mode,
                "content_hash": j.content_hash,
            })
        return history
    except Exception as e:
        logger.warning(f"Failed to query capture history: {e}")
        return []
    finally:
        session.close()


def cleanup_stuck_processing_jobs(max_age_minutes: int = 5) -> int:
    """
    Find jobs that have been stuck in 'processing' status longer than max_age_minutes,
    and mark them as 'failed' so they do not block UI stats or stay orphaned.
    """
    session = get_session()
    try:
        from datetime import timedelta
        cutoff = now_local() - timedelta(minutes=max_age_minutes)
        stuck_jobs = (
            session.query(CaptureJob)
            .filter(CaptureJob.status == "processing", CaptureJob.captured_at < cutoff)
            .all()
        )
        count = len(stuck_jobs)
        for job in stuck_jobs:
            job.status = "failed"
            job.error_message = "Capture process timed out or was interrupted"
        if count > 0:
            session.commit()
            logger.info(f"Cleaned up {count} stuck processing jobs.")
        return count
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to cleanup stuck jobs: {e}")
        return 0
    finally:
        session.close()


def delete_failed_jobs(before_date: Optional[datetime] = None) -> int:
    """
    Delete failed capture jobs and their cascaded audit/snapshot logs.
    Useful for purging historical test failures to reset clean metrics.
    """
    session = get_session()
    try:
        query = session.query(CaptureJob).filter(CaptureJob.status == "failed")
        if before_date:
            query = query.filter(CaptureJob.captured_at <= before_date)
        jobs_to_delete = query.all()
        count = len(jobs_to_delete)
        for j in jobs_to_delete:
            session.delete(j)
        session.commit()
        logger.info(f"Purged {count} failed capture jobs from database.")
        return count
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to delete failed jobs: {e}")
        return 0
    finally:
        session.close()


def get_distinct_job_emitens() -> List[str]:
    """Return sorted distinct emiten symbols present in capture_jobs."""
    session = get_session()
    try:
        rows = session.query(CaptureJob.emiten).distinct().all()
        return sorted([r[0] for r in rows if r[0]])
    except Exception as e:
        logger.warning(f"Failed to query distinct emitens: {e}")
        return []
    finally:
        session.close()


def get_session_history(limit: int = 25) -> List[Dict[str, Any]]:
    """Get capture sessions (including closing timestamp and per-session job counts)."""
    session = get_session()
    try:
        sessions = (
            session.query(CaptureSession)
            .order_by(CaptureSession.started_at.desc())
            .limit(limit)
            .all()
        )
        results: List[Dict[str, Any]] = []
        for s in sessions:
            jobs = s.jobs or []
            total_j = len(jobs)
            comp_j = sum(1 for j in jobs if j.status == "completed")
            fail_j = sum(1 for j in jobs if j.status == "failed")
            proc_j = sum(1 for j in jobs if j.status in ("processing", "pending"))
            duration = None
            if s.finished_at and s.started_at:
                duration = round((s.finished_at - s.started_at).total_seconds(), 2)
            results.append({
                "session_id": s.id,
                "started_at": s.started_at,
                "finished_at": s.finished_at,
                "duration_seconds": duration,
                "status": s.status,
                "total_jobs": total_j,
                "completed_jobs": comp_j,
                "failed_jobs": fail_j,
                "active_jobs": proc_j,
                "error_message": s.error_message,
            })
        return results
    except Exception as e:
        logger.warning(f"Failed to query session history: {e}")
        return []
    finally:
        session.close()


def get_job_audit_logs(job_id: int, limit: int = 100) -> List[Dict[str, Any]]:
    """Fetch OCR audit log entries for a specific capture job."""
    session = get_session()
    try:
        logs = (
            session.query(OcrAuditLog)
            .filter(OcrAuditLog.job_id == job_id)
            .order_by(OcrAuditLog.id.asc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": log.id,
                "field_name": log.field_name,
                "raw_text": log.raw_text,
                "normalized_value": log.normalized_value,
                "confidence_score": log.confidence_score,
                "validation_status": log.validation_status,
                "processed_at": log.processed_at,
            }
            for log in logs
        ]
    except Exception as e:
        logger.warning(f"Failed to query audit logs for job {job_id}: {e}")
        return []
    finally:
        session.close()


def get_capture_activity_data(limit: int = 100) -> pd.DataFrame:
    """Get chronological capture jobs (latest N jobs) for activity timeline charts."""
    session = get_session()
    try:
        jobs = (
            session.query(CaptureJob.captured_at, CaptureJob.status, CaptureJob.emiten, CaptureJob.data_type)
            .order_by(CaptureJob.captured_at.desc())
            .limit(limit)
            .all()
        )
        if not jobs:
            return pd.DataFrame()
        jobs_chronological = list(reversed(jobs))
        return pd.DataFrame([
            {
                "captured_at": j.captured_at,
                "status": j.status,
                "emiten": j.emiten,
                "data_type": j.data_type,
            }
            for j in jobs_chronological
        ])
    except Exception as e:
        logger.warning(f"Failed to query capture activity data: {e}")
        return pd.DataFrame()
    finally:
        session.close()


def get_overview_stats() -> Dict[str, Any]:
    """Get overview statistics for the dashboard."""
    session = get_session()
    try:
        total_jobs = session.query(CaptureJob).count()
        completed_jobs = session.query(CaptureJob).filter(CaptureJob.status == "completed").count()
        failed_jobs = session.query(CaptureJob).filter(CaptureJob.status == "failed").count()
        processing_jobs = session.query(CaptureJob).filter(CaptureJob.status.in_(["processing", "pending"])).count()

        distinct_emitens = session.query(CaptureJob.emiten).distinct().count()

        latest_job = (
            session.query(CaptureJob)
            .order_by(CaptureJob.captured_at.desc())
            .first()
        )
        latest_session = (
            session.query(CaptureSession)
            .order_by(CaptureSession.started_at.desc())
            .first()
        )

        total_orderbook = session.query(OrderbookSnapshot).count()
        total_broker = session.query(BrokerSummarySnapshot).count()

        valid_orderbook = (
            session.query(OrderbookSnapshot)
            .filter(OrderbookSnapshot.validation_status == "valid")
            .count()
        )
        review_orderbook = (
            session.query(OrderbookSnapshot)
            .filter(OrderbookSnapshot.validation_status == "needs_review")
            .count()
        )
        invalid_orderbook = (
            session.query(OrderbookSnapshot)
            .filter(OrderbookSnapshot.validation_status == "invalid")
            .count()
        )

        valid_broker = (
            session.query(BrokerSummarySnapshot)
            .filter(BrokerSummarySnapshot.validation_status == "valid")
            .count()
        )
        review_broker = (
            session.query(BrokerSummarySnapshot)
            .filter(BrokerSummarySnapshot.validation_status == "needs_review")
            .count()
        )
        invalid_broker = (
            session.query(BrokerSummarySnapshot)
            .filter(BrokerSummarySnapshot.validation_status == "invalid")
            .count()
        )

        uia_broker_total = (
            session.query(BrokerSummarySnapshot)
            .join(CaptureJob, BrokerSummarySnapshot.job_id == CaptureJob.id)
            .filter(CaptureJob.source_method == "uia")
            .count()
        )
        uia_broker_valid = (
            session.query(BrokerSummarySnapshot)
            .join(CaptureJob, BrokerSummarySnapshot.job_id == CaptureJob.id)
            .filter(CaptureJob.source_method == "uia", BrokerSummarySnapshot.validation_status == "valid")
            .count()
        )

        return {
            "total_jobs": total_jobs,
            "completed_jobs": completed_jobs,
            "failed_jobs": failed_jobs,
            "processing_jobs": processing_jobs,
            "distinct_emitens": distinct_emitens,
            "latest_capture": latest_job.captured_at if latest_job else None,
            "latest_job_status": latest_job.status if latest_job else None,
            "latest_job_emiten": latest_job.emiten if latest_job else None,
            "latest_job_type": latest_job.data_type if latest_job else None,
            "latest_session_id": latest_session.id if latest_session else None,
            "latest_session_status": latest_session.status if latest_session else None,
            "latest_session_started_at": latest_session.started_at if latest_session else None,
            "latest_session_finished_at": latest_session.finished_at if latest_session else None,
            "total_orderbook_records": total_orderbook,
            "total_broker_records": total_broker,
            "valid_orderbook": valid_orderbook,
            "review_orderbook": review_orderbook,
            "invalid_orderbook": invalid_orderbook,
            "valid_broker": valid_broker,
            "review_broker": review_broker,
            "invalid_broker": invalid_broker,
            "uia_broker_total": uia_broker_total,
            "uia_broker_valid": uia_broker_valid,
        }
    except Exception as e:
        logger.warning(f"Failed to query overview stats: {e}")
        return {
            "total_jobs": 0,
            "completed_jobs": 0,
            "failed_jobs": 0,
            "processing_jobs": 0,
            "distinct_emitens": 0,
            "latest_capture": None,
            "latest_job_status": None,
            "latest_job_emiten": None,
            "latest_job_type": None,
            "latest_session_id": None,
            "latest_session_status": None,
            "latest_session_started_at": None,
            "latest_session_finished_at": None,
            "total_orderbook_records": 0,
            "total_broker_records": 0,
            "valid_orderbook": 0,
            "review_orderbook": 0,
            "invalid_orderbook": 0,
            "valid_broker": 0,
            "review_broker": 0,
            "invalid_broker": 0,
        }
    finally:
        session.close()


def query_orderbook_range(
    emiten: str,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    limit: int = 1000,
):
    """Query orderbook snapshots within a time range."""
    session = get_session()
    try:
        query = session.query(OrderbookSnapshot).filter(OrderbookSnapshot.emiten == emiten)
        if start_time:
            query = query.filter(OrderbookSnapshot.capture_timestamp >= start_time)
        if end_time:
            query = query.filter(OrderbookSnapshot.capture_timestamp <= end_time)
        query = query.order_by(OrderbookSnapshot.capture_timestamp.desc(), OrderbookSnapshot.level)
        return query.limit(limit).all()
    except Exception as e:
        logger.warning(f"Failed to query orderbook range: {e}")
        return []
    finally:
        session.close()


def query_broker_summary_range(
    emiten: str,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    limit: int = 1000,
    transaction_mode: Optional[str] = None,
):
    """Query broker summary snapshots within a time range (optionally filtered by Net/Gross mode)."""
    session = get_session()
    try:
        query = session.query(BrokerSummarySnapshot).filter(BrokerSummarySnapshot.emiten == emiten)
        if transaction_mode and transaction_mode.lower() not in ("all", "semua"):
            query = query.join(CaptureJob, BrokerSummarySnapshot.job_id == CaptureJob.id).filter(
                CaptureJob.transaction_mode == transaction_mode.lower()
            )
        if start_time:
            query = query.filter(BrokerSummarySnapshot.capture_timestamp >= start_time)
        if end_time:
            query = query.filter(BrokerSummarySnapshot.capture_timestamp <= end_time)
        query = query.order_by(BrokerSummarySnapshot.capture_timestamp.desc())
        return query.limit(limit).all()
    except Exception as e:
        logger.warning(f"Failed to query broker summary range: {e}")
        return []
    finally:
        session.close()


def get_saved_broker_summary_jobs(
    emiten: Optional[str] = None,
    transaction_mode: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """
    List completed Broker Summary capture jobs with snapshot row counts and metadata.
    Powers the 'Saved Capture' selector on the Broker Summary dashboard.
    """
    session = get_session()
    try:
        query = (
            session.query(CaptureJob)
            .filter(
                CaptureJob.data_type == "broker_summary",
                CaptureJob.status == "completed",
            )
            .order_by(CaptureJob.captured_at.desc())
        )
        if emiten and emiten != "ALL":
            query = query.filter(CaptureJob.emiten == emiten.upper())
        if transaction_mode and transaction_mode.lower() not in ("all", "semua"):
            query = query.filter(CaptureJob.transaction_mode == transaction_mode.lower())

        jobs = query.limit(limit).all()
        results: List[Dict[str, Any]] = []
        for j in jobs:
            snaps = j.broker_summary_snapshots or []
            if not snaps:
                continue
            buyer_cnt = sum(1 for r in snaps if (r.side or "").lower() == "buyer")
            seller_cnt = sum(1 for r in snaps if (r.side or "").lower() == "seller")
            valid_cnt = sum(1 for r in snaps if r.validation_status == "valid")
            results.append({
                "job_id": j.id,
                "emiten": j.emiten,
                "captured_at": j.captured_at,
                "source_method": j.source_method or "legacy",
                "source_trade_date": j.source_trade_date,
                "transaction_mode": j.transaction_mode or "unknown",
                "total_rows": len(snaps),
                "buyer_rows": buyer_cnt,
                "seller_rows": seller_cnt,
                "valid_rows": valid_cnt,
            })
        return results
    except Exception as e:
        logger.warning(f"Failed to query saved broker summary jobs: {e}")
        return []
    finally:
        session.close()


def get_broker_summary_by_job(job_id: int) -> List[BrokerSummarySnapshot]:
    """Fetch all BrokerSummarySnapshot rows belonging to a specific CaptureJob."""
    session = get_session()
    try:
        return (
            session.query(BrokerSummarySnapshot)
            .filter(BrokerSummarySnapshot.job_id == job_id)
            .order_by(BrokerSummarySnapshot.side.asc(), BrokerSummarySnapshot.broker_order.asc())
            .all()
        )
    except Exception as e:
        logger.warning(f"Failed to query broker summary for job {job_id}: {e}")
        return []
    finally:
        session.close()


def get_table_row_counts() -> List[Dict[str, Any]]:
    """Return exact row counts for all 5 relational MySQL warehouse tables."""
    session = get_session()
    try:
        return [
            {"Tabel MySQL": "capture_sessions", "Peran": "Induk Sesi Eksekusi", "Jumlah Baris": session.query(CaptureSession).count()},
            {"Tabel MySQL": "capture_jobs", "Peran": "Metadata & Audit Job", "Jumlah Baris": session.query(CaptureJob).count()},
            {"Tabel MySQL": "broker_summary_snapshots", "Peran": "Detail Broker Summary", "Jumlah Baris": session.query(BrokerSummarySnapshot).count()},
            {"Tabel MySQL": "orderbook_snapshots", "Peran": "Detail Level Orderbook", "Jumlah Baris": session.query(OrderbookSnapshot).count()},
            {"Tabel MySQL": "ocr_audit_logs", "Peran": "Log Audit Ekstraksi", "Jumlah Baris": session.query(OcrAuditLog).count()},
        ]
    except Exception as e:
        logger.warning(f"Failed to query table row counts: {e}")
        return []
    finally:
        session.close()


def delete_legacy_non_uia_jobs() -> int:
    """Delete legacy (non-UIA) capture jobs and cascaded snapshots when explicitly confirmed."""
    session = get_session()
    try:
        legacy_jobs = (
            session.query(CaptureJob)
            .filter((CaptureJob.source_method.is_(None)) | (CaptureJob.source_method != "uia"))
            .all()
        )
        count = len(legacy_jobs)
        for job in legacy_jobs:
            session.delete(job)
        session.commit()
        logger.info(f"Deleted {count} legacy non-UIA jobs.")
        return count
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to delete legacy non-UIA jobs: {e}")
        return 0
    finally:
        session.close()


def get_stocks_captured_summary() -> List[Dict[str, Any]]:
    """
    Aggregate per-ticker warehouse statistics for the Overview 'Stocks Captured' table.
    """
    session = get_session()
    try:
        emitens = [
            r[0]
            for r in session.query(CaptureJob.emiten).distinct().order_by(CaptureJob.emiten.asc()).all()
            if r[0]
        ]
        summary: List[Dict[str, Any]] = []
        for sym in emitens:
            jobs_q = session.query(CaptureJob).filter(CaptureJob.emiten == sym)
            total_jobs = jobs_q.count()
            comp_jobs = jobs_q.filter(CaptureJob.status == "completed").count()
            latest_job = jobs_q.order_by(CaptureJob.captured_at.desc()).first()
            bs_count = session.query(BrokerSummarySnapshot).filter(BrokerSummarySnapshot.emiten == sym).count()
            ob_count = session.query(OrderbookSnapshot).filter(OrderbookSnapshot.emiten == sym).count()
            summary.append({
                "Stock": sym,
                "Broker Rows": bs_count,
                "Orderbook Rows": ob_count,
                "Jobs (OK/Total)": f"{comp_jobs}/{total_jobs}",
                "Latest Method": (latest_job.source_method or "legacy").upper() if latest_job else "—",
                "Latest Trade Date": str(latest_job.source_trade_date) if (latest_job and latest_job.source_trade_date) else "—",
                "Updated": latest_job.captured_at if latest_job else None,
            })
        return summary
    except Exception as e:
        logger.warning(f"Failed to query stocks captured summary: {e}")
        return []
    finally:
        session.close()


# --- Helpers ---

def _to_int_or_none(val) -> Optional[int]:
    """Convert to int, handling NaN/None gracefully."""
    if val is None:
        return None
    try:
        import pandas as pd
        if pd.isna(val):
            return None
    except (ImportError, TypeError, ValueError):
        pass
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


def _to_float_or_none(val) -> Optional[float]:
    """Convert to float, handling NaN/None gracefully."""
    if val is None:
        return None
    try:
        import pandas as pd
        if pd.isna(val):
            return None
    except (ImportError, TypeError, ValueError):
        pass
    try:
        return float(val)
    except (ValueError, TypeError):
        return None
