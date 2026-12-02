"""
StockScope ETL Pipeline Module
Orchestrates the full capture → preprocess → OCR → parse → validate → store pipeline.
"""

import logging
import traceback
from datetime import datetime
from typing import Optional, Dict, Any, List, Tuple

import pandas as pd

from src.config import setup_logging, CONFIDENCE_THRESHOLD
from src.utils import now_local
from src.capture import (
    capture_orderbook,
    capture_broker_summary,
    find_stockbit_window,
    focus_window,
    verify_window_focused,
    navigate_to_emiten,
    wait_for_load,
    CaptureError,
    WindowNotFoundError,
)
from src.preprocess import preprocess_for_ocr
from src.ocr import run_ocr_pipeline, OCRError
from src.parser import parse_orderbook, parse_broker_summary
from src.validation import validate_orderbook, validate_broker_summary, get_validation_summary
from src.database import (
    create_session_record,
    update_session_status,
    create_job_record,
    update_job_status,
    save_orderbook_snapshots,
    save_broker_summary_snapshots,
    save_ocr_audit_logs,
    init_database,
)

logger = setup_logging("stockscope.etl")


class ETLError(Exception):
    """Raised when ETL pipeline fails."""
    pass


def run_single_capture(
    emiten: str,
    data_type: str = "orderbook",
    session_id: Optional[int] = None,
    preprocessing_strategy: Optional[str] = None,
    column_boundaries: Optional[List[float]] = None,
    confidence_threshold: Optional[float] = None,
    skip_gui_navigation: bool = False,
    save_debug: bool = False,
    orderbook_roi: Optional[Tuple[int, int, int, int]] = None,
    broker_roi: Optional[Tuple[int, int, int, int]] = None,
) -> Dict[str, Any]:
    """
    Execute a single capture job for one emiten and data type.
    
    This is the core ETL function that orchestrates:
    1. Screen capture
    2. Image preprocessing
    3. OCR text detection
    4. Table reconstruction and parsing
    5. Data validation
    6. Database storage
    
    Args:
        emiten: Stock code (e.g., 'BBCA')
        data_type: 'orderbook' or 'broker_summary'
        session_id: Parent session ID (created if None)
        preprocessing_strategy: Name of preprocessing strategy
        column_boundaries: X-coordinate boundaries for column assignment
        confidence_threshold: OCR confidence threshold
        skip_gui_navigation: If True, skip window focus and navigation
        save_debug: Save intermediate images for debugging
        orderbook_roi: Custom ROI for orderbook
        broker_roi: Custom ROI for broker summary
    
    Returns:
        Dict with job results including status, metrics, and any errors
    """
    start_time = now_local()
    result = {
        "emiten": emiten,
        "data_type": data_type,
        "started_at": start_time,
        "status": "pending",
        "error": None,
        "metrics": {},
    }
    
    # Create session if not provided
    own_session = session_id is None
    if own_session:
        session_id = create_session_record(start_time)
        if session_id is None:
            result["status"] = "failed"
            result["error"] = "Failed to create database session"
            logger.error(result["error"])
            return result
    
    # Create job record
    job_id = create_job_record(
        session_id=session_id,
        emiten=emiten,
        data_type=data_type,
        captured_at=start_time,
    )
    
    if job_id is None:
        result["status"] = "failed"
        result["error"] = "Failed to create job record"
        if own_session:
            update_session_status(session_id, "failed", now_local(), result["error"])
        return result
    
    result["job_id"] = job_id
    result["session_id"] = session_id
    
    try:
        # --- Stage 1: Screen Capture ---
        logger.info(f"[Job {job_id}] Stage 1: Screen capture for {emiten}/{data_type}")
        update_job_status(job_id, "processing")
        
        if data_type == "orderbook":
            capture_result = capture_orderbook(emiten, roi=orderbook_roi)
        elif data_type == "broker_summary":
            capture_result = capture_broker_summary(emiten, roi=broker_roi)
        else:
            raise ETLError(f"Unknown data type: {data_type}")
        
        image = capture_result["image"]
        capture_time = capture_result["timestamp"]
        raw_path = capture_result.get("raw_path")
        
        if raw_path:
            update_job_status(job_id, "processing")
        
        result["capture_timestamp"] = capture_time
        result["raw_path"] = str(raw_path) if raw_path else None
        
        # --- Stage 2: Preprocessing ---
        logger.info(f"[Job {job_id}] Stage 2: Preprocessing")
        
        processed_image = preprocess_for_ocr(
            image,
            strategy_name=preprocessing_strategy,
            emiten=emiten,
            capture_type=data_type,
            save_debug=save_debug,
        )
        
        # --- Stage 3: OCR ---
        logger.info(f"[Job {job_id}] Stage 3: OCR")
        
        ocr_result = run_ocr_pipeline(
            processed_image,
            emiten=emiten,
            capture_type=data_type,
            confidence_threshold=confidence_threshold,
            column_boundaries=column_boundaries,
        )
        
        ocr_time = now_local()
        update_job_status(job_id, "processing", ocr_processed_at=ocr_time)
        
        detections = ocr_result["detections"]
        result["metrics"]["total_detections"] = len(detections)
        result["metrics"]["high_confidence"] = len(ocr_result["high_confidence"])
        result["metrics"]["low_confidence"] = len(ocr_result["low_confidence"])
        result["metrics"]["rows_detected"] = len(ocr_result["rows"])
        result["ocr_results_path"] = str(ocr_result.get("results_path"))
        
        if not detections:
            raise ETLError("OCR detected no text. The screen capture may be empty or the ROI is incorrect.")
        
        # --- Stage 4: Parsing ---
        logger.info(f"[Job {job_id}] Stage 4: Parsing")
        
        table = ocr_result["table"]
        
        if data_type == "orderbook":
            df = parse_orderbook(
                table, emiten=emiten, capture_timestamp=capture_time,
            )
        else:
            df = parse_broker_summary(
                table, emiten=emiten, capture_timestamp=capture_time,
                side="buyer",  # Default; actual buyer/seller split depends on UI layout
            )
        
        # --- Stage 5: Validation ---
        logger.info(f"[Job {job_id}] Stage 5: Validation")
        
        if data_type == "orderbook":
            df = validate_orderbook(df)
        else:
            df = validate_broker_summary(df)
        
        validation_summary = get_validation_summary(df)
        result["metrics"]["validation"] = validation_summary
        
        # --- Stage 6: Store to Database ---
        logger.info(f"[Job {job_id}] Stage 6: Storing to database")
        
        store_time = now_local()
        
        if data_type == "orderbook":
            success = save_orderbook_snapshots(job_id, df)
        else:
            success = save_broker_summary_snapshots(job_id, df)
        
        if not success:
            raise ETLError("Failed to save snapshots to database")
        
        # Save OCR audit logs
        audit_entries = []
        for det in detections:
            audit_entries.append({
                "field_name": "ocr_text",
                "text": det.get("text"),
                "normalized_value": None,
                "confidence": det.get("confidence"),
                "validation_status": "valid" if det.get("confidence", 0) >= (confidence_threshold or CONFIDENCE_THRESHOLD) else "needs_review",
            })
        save_ocr_audit_logs(job_id, audit_entries, ocr_time)
        
        # Update job as completed
        update_job_status(job_id, "completed", stored_at=store_time)
        
        result["status"] = "completed"
        result["finished_at"] = now_local()
        
        duration = (result["finished_at"] - start_time).total_seconds()
        result["metrics"]["duration_seconds"] = duration
        
        logger.info(
            f"[Job {job_id}] Completed in {duration:.1f}s — "
            f"{validation_summary['valid']} valid, "
            f"{validation_summary['needs_review']} needs_review, "
            f"{validation_summary['invalid']} invalid"
        )
        
    except (CaptureError, OCRError, ETLError) as e:
        result["status"] = "failed"
        result["error"] = str(e)
        logger.error(f"[Job {job_id}] Pipeline error: {e}")
        update_job_status(job_id, "failed", error_message=str(e))
    except Exception as e:
        result["status"] = "failed"
        result["error"] = f"Unexpected error: {e}"
        logger.error(f"[Job {job_id}] Unexpected error: {e}\n{traceback.format_exc()}")
        update_job_status(job_id, "failed", error_message=str(e))
    
    # Update session if we own it
    if own_session:
        final_status = "completed" if result["status"] == "completed" else "failed"
        update_session_status(
            session_id, final_status, now_local(),
            error_message=result.get("error"),
        )
    
    return result


def run_batch_capture(
    emiten_list: List[str],
    data_types: Optional[List[str]] = None,
    preprocessing_strategy: Optional[str] = None,
    skip_gui_navigation: bool = False,
    save_debug: bool = False,
) -> Dict[str, Any]:
    """
    Run capture for multiple emitens and data types.
    
    Args:
        emiten_list: List of stock codes
        data_types: List of data types to capture (default: both)
        preprocessing_strategy: Preprocessing strategy name
        skip_gui_navigation: Skip GUI navigation
        save_debug: Save debug images
    
    Returns:
        Batch result summary
    """
    if data_types is None:
        data_types = ["orderbook", "broker_summary"]
    
    batch_start = now_local()
    session_id = create_session_record(batch_start)
    
    if session_id is None:
        return {
            "status": "failed",
            "error": "Failed to create batch session",
            "results": [],
        }
    
    results = []
    
    for emiten in emiten_list:
        for data_type in data_types:
            logger.info(f"Batch capture: {emiten}/{data_type}")
            
            result = run_single_capture(
                emiten=emiten,
                data_type=data_type,
                session_id=session_id,
                preprocessing_strategy=preprocessing_strategy,
                skip_gui_navigation=skip_gui_navigation,
                save_debug=save_debug,
            )
            results.append(result)
    
    # Update session
    all_ok = all(r["status"] == "completed" for r in results)
    final_status = "completed" if all_ok else "failed"
    
    batch_end = now_local()
    update_session_status(
        session_id, final_status, batch_end,
        error_message=None if all_ok else "Some jobs failed",
    )
    
    completed = sum(1 for r in results if r["status"] == "completed")
    failed = sum(1 for r in results if r["status"] == "failed")
    
    logger.info(f"Batch complete: {completed} succeeded, {failed} failed")
    
    return {
        "status": final_status,
        "session_id": session_id,
        "started_at": batch_start,
        "finished_at": batch_end,
        "total": len(results),
        "completed": completed,
        "failed": failed,
        "results": results,
    }
