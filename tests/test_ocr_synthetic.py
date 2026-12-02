"""
Synthetic Orderbook & Broker Summary Image Generator and OCR Integration Test.
Creates realistic test images with OpenCV and verifies PaddleOCR detection,
coordinate-based grouping, and table reconstruction.
"""

from pathlib import Path
import numpy as np
import cv2
import pytest

from src.ocr import (
    get_ocr_engine,
    detect_text,
    filter_by_confidence,
    group_into_rows,
    assign_columns,
    run_ocr_pipeline,
)
from src.parser import parse_orderbook, parse_broker_summary
from src.utils import now_local


def generate_synthetic_orderbook_image() -> np.ndarray:
    """
    Generate an image simulating a Stockbit orderbook table:
    Columns: Bid Lot | Bid Price | Offer Price | Offer Lot
    """
    img = np.full((300, 600, 3), 255, dtype=np.uint8)
    
    # Headers
    headers = [("Bid Lot", 40), ("Bid", 180), ("Offer", 330), ("Off Lot", 460)]
    for text, x in headers:
        cv2.putText(img, text, (x, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    
    cv2.line(img, (20, 55), (580, 55), (180, 180, 180), 2)
    
    # Rows
    rows_data = [
        ("12500", "9500", "9525", "18200"),
        ("8300", "9475", "9550", "14100"),
        ("21000", "9450", "9575", "9800"),
    ]
    
    y = 100
    for bid_lot, bid_price, offer_price, offer_lot in rows_data:
        cv2.putText(img, bid_lot, (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 150, 0), 2)
        cv2.putText(img, bid_price, (180, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 150, 0), 2)
        cv2.putText(img, offer_price, (330, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 200), 2)
        cv2.putText(img, offer_lot, (460, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 200), 2)
        y += 50
        
    return img


def test_paddleocr_engine_initialization():
    """Verify PaddleOCR engine can be loaded and initialized."""
    engine = get_ocr_engine()
    assert engine is not None


def test_synthetic_orderbook_ocr_pipeline(tmp_path):
    """Test full OCR detection and parsing on synthetic orderbook image."""
    img = generate_synthetic_orderbook_image()
    assert img.shape == (300, 600, 3)
    
    # Save fixture for audit
    fixture_path = tmp_path / "synthetic_orderbook.png"
    cv2.imwrite(str(fixture_path), img)
    assert fixture_path.exists()
    
    # Run OCR pipeline
    # Column boundaries corresponding to image width 600
    col_bounds = [0, 150, 280, 420, 600]
    result = run_ocr_pipeline(
        img,
        emiten="BBCA",
        capture_type="orderbook",
        column_boundaries=col_bounds,
        y_tolerance=20.0,
        save_results=False,
    )
    
    detections = result["detections"]
    assert len(detections) > 0
    
    texts = [d["text"] for d in detections]
    # Check that price numbers were recognized by PaddleOCR
    assert any("9500" in t for t in texts)
    assert any("9525" in t for t in texts)
    
    # Grouping test
    rows = result["rows"]
    assert len(rows) >= 3  # Header + at least 2 data rows
    
    # Check confidence values
    for d in detections:
        assert 0.0 <= d["confidence"] <= 1.0
        assert "bbox" in d


def test_anchor_isolation_on_full_screen():
    """Verify anchor-based table isolation on full-screen / full-window captures."""
    from src.ocr import isolate_table_detections

    synthetic_fullscreen_detections = [
        # Desktop / Browser noise outside orderbook
        {"text": "Google Chrome", "center_x": 100, "center_y": 20, "left": 50, "right": 150, "top": 10, "bottom": 30, "confidence": 0.95},
        {"text": "https://stockbit.com", "center_x": 400, "center_y": 50, "left": 300, "right": 500, "top": 40, "bottom": 60, "confidence": 0.96},
        {"text": "IHSG 7240.50 (+0.4%)", "center_x": 800, "center_y": 120, "left": 700, "right": 900, "top": 110, "bottom": 130, "confidence": 0.91},
        {"text": "Taskbar 14:30 WIB", "center_x": 1800, "center_y": 1050, "left": 1700, "right": 1900, "top": 1040, "bottom": 1060, "confidence": 0.99},

        # Orderbook table cluster located around x=1100..1500, y=250..600
        {"text": "BID", "center_x": 1200, "center_y": 260, "left": 1180, "right": 1220, "top": 250, "bottom": 270, "confidence": 0.99},
        {"text": "OFFER", "center_x": 1400, "center_y": 260, "left": 1370, "right": 1430, "top": 250, "bottom": 270, "confidence": 0.99},
        {"text": "15000", "center_x": 1150, "center_y": 300, "left": 1120, "right": 1180, "top": 290, "bottom": 310, "confidence": 0.97},
        {"text": "9850", "center_x": 1250, "center_y": 300, "left": 1230, "right": 1270, "top": 290, "bottom": 310, "confidence": 0.98},
        {"text": "9875", "center_x": 1350, "center_y": 300, "left": 1330, "right": 1370, "top": 290, "bottom": 310, "confidence": 0.98},
        {"text": "8500", "center_x": 1450, "center_y": 300, "left": 1420, "right": 1480, "top": 290, "bottom": 310, "confidence": 0.97},
        {"text": "24000", "center_x": 1150, "center_y": 340, "left": 1120, "right": 1180, "top": 330, "bottom": 350, "confidence": 0.97},
        {"text": "9825", "center_x": 1250, "center_y": 340, "left": 1230, "right": 1270, "top": 330, "bottom": 350, "confidence": 0.98},
        {"text": "9900", "center_x": 1350, "center_y": 340, "left": 1330, "right": 1370, "top": 330, "bottom": 350, "confidence": 0.98},
        {"text": "19000", "center_x": 1450, "center_y": 340, "left": 1420, "right": 1480, "top": 330, "bottom": 350, "confidence": 0.97},
    ]

    filtered, bounds = isolate_table_detections(
        synthetic_fullscreen_detections,
        capture_type="orderbook",
        image_width=1920,
    )

    assert filtered is not None
    assert bounds is not None
    assert len(bounds) == 5  # 4 columns = 5 boundary edges

    # Verify desktop noise was filtered out
    filtered_texts = [d["text"] for d in filtered]
    assert "Google Chrome" not in filtered_texts
    assert "Taskbar 14:30 WIB" not in filtered_texts
    assert "IHSG 7240.50 (+0.4%)" not in filtered_texts

    # Verify orderbook numbers were retained
    assert "9850" in filtered_texts
    assert "9875" in filtered_texts
    assert "15000" in filtered_texts

