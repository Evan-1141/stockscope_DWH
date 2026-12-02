"""Persist structurally verified Stockbit Broker Summary data read via UIA.

This module is intentionally separate from the legacy screen/OCR ETL path.
It only accepts rows emitted by :mod:`src.uia_stockbit`, never sends browser
input, and keeps unavailable cells as ``None`` instead of manufacturing zeroes.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd

from src.config import setup_logging
from src.database import (
    create_job_record,
    create_session_record,
    get_completed_job_by_content_hash,
    init_database,
    save_broker_summary_snapshots,
    update_job_status,
    update_session_status,
)
from src.validation import validate_broker_summary

logger = setup_logging("stockscope.uia_capture")

_DISPLAY_NUMBER = re.compile(r"^\s*(-?[\d,]+(?:\.\d+)?)\s*([KMBT]?)\s*$", re.I)
_MULTIPLIERS = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000, "T": 1_000_000_000_000}
_REQUIRED_FIELDS = ("broker_code", "value", "lot", "avg_price")


def parse_display_number(value: Any) -> Optional[float]:
    """Normalize Stockbit display notation (``371.9K``, ``224.8B``) exactly."""
    if value is None:
        return None
    match = _DISPLAY_NUMBER.match(str(value))
    if not match:
        return None
    return float(match.group(1).replace(",", "")) * _MULTIPLIERS[match.group(2).upper()]


def uia_rows_to_dataframe(
    rows: Iterable[Dict[str, Any]], emiten: str, capture_timestamp: datetime,
) -> pd.DataFrame:
    """Flatten paired UIA rows into warehouse records while retaining missing cells."""
    records: List[Dict[str, Any]] = []
    for ordinal, paired in enumerate(rows, start=1):
        for side_name, db_side in (("buy", "buyer"), ("sell", "seller")):
            side = paired.get(side_name) or {}
            code = side.get("broker_code")
            if not code:
                # A displayed dash is absence, not a broker row and not zero.
                continue
            field_status = side.get("field_status") or {}
            is_complete = all(field_status.get(field) == "value" for field in _REQUIRED_FIELDS)
            records.append({
                "emiten": emiten.upper(),
                "capture_timestamp": capture_timestamp,
                "broker_code": str(code).upper(),
                "side": db_side,
                "order": ordinal,
                "lot": parse_display_number(side.get("lot")),
                "val": parse_display_number(side.get("value")),
                "avg_price": parse_display_number(side.get("avg_price")),
                "validation_status": "valid" if is_complete else "needs_review",
            })
    columns = ["emiten", "capture_timestamp", "broker_code", "side", "order", "lot", "val", "avg_price", "validation_status"]
    return pd.DataFrame(records, columns=columns)


def _content_hash(
    emiten: str, source_trade_date: date, transaction_mode: str, df: pd.DataFrame,
) -> str:
    """Create a deterministic identity for a source snapshot, independent of capture time."""
    # ``capture_timestamp`` changes on every read and must never make the same
    # source table look new.  Only source values take part in de-duplication.
    identity_columns = ["broker_code", "side", "order", "lot", "val", "avg_price", "validation_status"]
    rows = (
        df.loc[:, identity_columns]
        .sort_values(["side", "order", "broker_code"], na_position="last")
        .where(pd.notna(df.loc[:, identity_columns]), None)
        .to_dict("records")
    )
    payload = {
        "emiten": emiten.upper(),
        "source_trade_date": source_trade_date.isoformat(),
        "transaction_mode": transaction_mode.lower(),
        "rows": rows,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def persist_uia_broker_summary(
    extraction: Dict[str, Any],
    emiten: str,
    source_trade_date: Optional[date] = None,
    transaction_mode: str = "net",
) -> Dict[str, Any]:
    """Validate and store one UIA Broker Summary capture transactionally.

    The ticker is deliberately an explicit user-confirmed value because UIA
    should not navigate Stockbit or infer a ticker from unrelated page text.
    """
    ticker = emiten.strip().upper()
    captured_at = datetime.now()
    result: Dict[str, Any] = {
        "success": False, "deduplicated": False, "job_id": None,
        "session_id": None, "records_saved": 0, "valid_records": 0,
        "review_records": 0, "error": None, "dataframe": pd.DataFrame(),
    }
    if not re.fullmatch(r"[A-Z]{2,10}", ticker):
        result["error"] = "Ticker wajib 2–10 huruf kapital, misalnya BBCA."
        return result
    rows = extraction.get("records") or extraction.get("rows") or []
    if extraction.get("error") or not rows:
        result["error"] = extraction.get("error") or "UIA tidak menghasilkan baris Broker Summary yang tervalidasi."
        return result

    # Existing student installations may predate the non-destructive UIA audit
    # columns.  This upgrade only adds nullable metadata and never drops data.
    if not init_database():
        result["error"] = "Skema MySQL tidak dapat diverifikasi untuk penyimpanan UIA."
        return result

    trade_date = source_trade_date or captured_at.date()
    df = validate_broker_summary(uia_rows_to_dataframe(rows, ticker, captured_at))
    result["dataframe"] = df
    if df.empty:
        result["error"] = "UIA tidak menyediakan kode broker yang dapat disimpan."
        return result

    fingerprint = _content_hash(ticker, trade_date, transaction_mode, df)
    existing_job = get_completed_job_by_content_hash(fingerprint)
    if existing_job:
        result.update({"success": True, "deduplicated": True, "job_id": existing_job})
        return result

    session_id = create_session_record(captured_at)
    if not session_id:
        result["error"] = "Gagal membuat sesi capture di MySQL."
        return result
    result["session_id"] = session_id
    job_id = create_job_record(
        session_id, ticker, "broker_summary", captured_at,
        source_method="uia", source_trade_date=trade_date,
        transaction_mode=transaction_mode.lower(), content_hash=fingerprint,
    )
    if not job_id:
        update_session_status(session_id, "failed", datetime.now(), "Gagal membuat job UIA")
        result["error"] = "Gagal membuat job UIA di MySQL."
        return result

    update_job_status(job_id, "processing")
    if not save_broker_summary_snapshots(job_id, df):
        message = "Penyimpanan snapshot UIA gagal dan transaksi dibatalkan."
        update_job_status(job_id, "failed", error_message=message)
        update_session_status(session_id, "failed", datetime.now(), message)
        result.update({"job_id": job_id, "error": message})
        return result

    stored_at = datetime.now()
    update_job_status(job_id, "completed", stored_at=stored_at)
    update_session_status(session_id, "completed", stored_at)
    valid = int((df["validation_status"] == "valid").sum())
    result.update({
        "success": True, "job_id": job_id, "records_saved": len(df),
        "valid_records": valid, "review_records": len(df) - valid,
    })
    logger.info("Stored UIA Broker Summary job %s: %s records", job_id, len(df))
    return result
