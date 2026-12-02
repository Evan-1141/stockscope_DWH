"""
StockScope OCR Module
Handles text detection and recognition using PaddleOCR,
with coordinate-based table reconstruction.
"""

import json
import logging
import re
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

import numpy as np
import cv2

from src.config import (
    CONFIDENCE_THRESHOLD,
    OCR_RESULTS_DIR,
    setup_logging,
)
from src.utils import timestamp_str, now_local

logger = setup_logging("stockscope.ocr")

# Lazy-load PaddleOCR to avoid import overhead at module level
_ocr_instance = None


class OCRError(Exception):
    """Raised when OCR processing fails."""
    pass


def get_ocr_engine():
    """
    Get or create the PaddleOCR instance (singleton).
    Lazy-loaded to avoid slow startup.
    Supports PaddleOCR v3.x and falls back to v2.x.
    """
    global _ocr_instance
    if _ocr_instance is None:
        try:
            from paddleocr import PaddleOCR
            try:
                _ocr_instance = PaddleOCR(
                    lang="en",
                    device="cpu",
                    enable_mkldnn=False,
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                )
            except (TypeError, ValueError):
                _ocr_instance = PaddleOCR(
                    use_angle_cls=False,
                    lang="en",
                    show_log=False,
                    use_gpu=False,
                )
            logger.info("PaddleOCR engine initialized successfully")
        except ImportError as e:
            raise OCRError(
                f"PaddleOCR is not installed or cannot be imported: {e}\n"
                "Install with: pip install paddleocr paddlepaddle"
            )
        except Exception as e:
            raise OCRError(f"Failed to initialize PaddleOCR: {e}")
    return _ocr_instance


def detect_text(image: np.ndarray) -> List[Dict[str, Any]]:
    """
    Run OCR on an image and return structured results.
    Compatible with PaddleOCR 3.x (predict) and 2.x (ocr).
    
    Each result contains:
        - 'text': recognized text string
        - 'confidence': recognition confidence (0-1)
        - 'bbox': bounding box coordinates [[x1,y1],[x2,y2],[x3,y3],[x4,y4]]
        - 'center_x': center X coordinate
        - 'center_y': center Y coordinate
        - 'top': top Y coordinate
        - 'left': left X coordinate
        - 'width': bounding box width
        - 'height': bounding box height
    """
    ocr = get_ocr_engine()
    detections = []
    
    try:
        # Normalize input to 3-channel BGR numpy array
        if not isinstance(image, np.ndarray):
            image = np.array(image)
        if len(image.shape) == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        elif len(image.shape) == 3:
            if image.shape[2] == 4:
                image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
            elif image.shape[2] == 1:
                image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

        # PaddleOCR 3.x uses predict()
        if hasattr(ocr, "predict"):
            pred_results = ocr.predict(image)
            for page in pred_results:
                texts = page.get("rec_texts", [])
                scores = page.get("rec_scores", [])
                polys = page.get("rec_polys", [])
                for text, score, poly in zip(texts, scores, polys):
                    pts = poly.tolist() if hasattr(poly, "tolist") else list(poly)
                    xs = [float(p[0]) for p in pts]
                    ys = [float(p[1]) for p in pts]
                    left, right = min(xs), max(xs)
                    top, bottom = min(ys), max(ys)
                    detections.append({
                        "text": str(text),
                        "confidence": float(score),
                        "bbox": pts,
                        "left": left,
                        "top": top,
                        "right": right,
                        "bottom": bottom,
                        "center_x": (left + right) / 2.0,
                        "center_y": (top + bottom) / 2.0,
                        "width": right - left,
                        "height": bottom - top,
                    })
        else:
            # PaddleOCR 2.x fallback
            try:
                results = ocr.ocr(image, cls=False)
            except TypeError:
                results = ocr.ocr(image)
            if results and results[0]:
                for line in results[0]:
                    bbox = line[0]
                    text = line[1][0]
                    confidence = line[1][1]
                    xs = [float(p[0]) for p in bbox]
                    ys = [float(p[1]) for p in bbox]
                    left, right = min(xs), max(xs)
                    top, bottom = min(ys), max(ys)
                    detections.append({
                        "text": str(text),
                        "confidence": float(confidence),
                        "bbox": bbox,
                        "left": left,
                        "top": top,
                        "right": right,
                        "bottom": bottom,
                        "center_x": (left + right) / 2.0,
                        "center_y": (top + bottom) / 2.0,
                        "width": right - left,
                        "height": bottom - top,
                    })
    except Exception as e:
        raise OCRError(f"OCR detection failed: {e}")
    
    if not detections:
        logger.warning("OCR returned no results")
        return []
    
    logger.info(f"OCR detected {len(detections)} text elements")
    return detections


def _is_numeric_like(text: str) -> bool:
    """Return whether a token looks like a market number, including K/M/B."""
    return bool(re.fullmatch(r"[0-9OolIlS$.,+\-\sKkMmBb]+", text or ""))


def _bbox_iou(first: Dict[str, Any], second: Dict[str, Any]) -> float:
    """Calculate overlap between two OCR boxes in the same image coordinates."""
    left = max(first["left"], second["left"])
    top = max(first["top"], second["top"])
    right = min(first["right"], second["right"])
    bottom = min(first["bottom"], second["bottom"])
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    first_area = max(1.0, first["width"] * first["height"])
    second_area = max(1.0, second["width"] * second["height"])
    return intersection / max(1.0, first_area + second_area - intersection)


def merge_ocr_detections(detection_sets: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Merge OCR passes while retaining the strongest spatially-consistent token.

    Stockbit uses small, coloured numbers on a dense dark UI. A single
    threshold choice can erase one side of the orderbook, so the pipeline runs
    a few lightweight image variants. This merge prevents duplicate rows while
    allowing a stronger recognition from another variant to win.
    """
    merged: List[Dict[str, Any]] = []
    for detections in detection_sets:
        for detection in detections:
            duplicate_index = None
            for index, existing in enumerate(merged):
                center_distance_x = abs(existing["center_x"] - detection["center_x"])
                center_distance_y = abs(existing["center_y"] - detection["center_y"])
                max_height = max(existing["height"], detection["height"], 1.0)
                horizontal_gap = max(
                    existing["left"] - detection["right"],
                    detection["left"] - existing["right"],
                    0.0,
                )
                same_position = (
                    _bbox_iou(existing, detection) >= 0.20
                    or (
                        center_distance_y <= max_height * 0.65
                        and center_distance_x <= max_height * 2.0
                        and horizontal_gap <= max_height * 0.35
                    )
                )
                if same_position:
                    duplicate_index = index
                    break

            if duplicate_index is None:
                merged.append(detection)
                continue

            existing = merged[duplicate_index]
            existing_score = existing["confidence"] + (0.03 if _is_numeric_like(existing["text"]) else 0)
            new_score = detection["confidence"] + (0.03 if _is_numeric_like(detection["text"]) else 0)
            if new_score > existing_score:
                merged[duplicate_index] = detection

    return sorted(merged, key=lambda item: (item["top"], item["left"]))


def detect_text_ensemble(image: np.ndarray) -> List[Dict[str, Any]]:
    """Run PaddleOCR on source, contrast-normalized and thresholded variants."""
    if not isinstance(image, np.ndarray):
        image = np.asarray(image)
    if image.ndim == 2:
        bgr = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    elif image.shape[2] == 4:
        bgr = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    else:
        bgr = image

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    block_size = max(11, min(31, (min(gray.shape[:2]) // 20) * 2 + 1))
    thresholded = cv2.adaptiveThreshold(
        clahe, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block_size, 3
    )

    variants = [
        bgr,
        cv2.cvtColor(clahe, cv2.COLOR_GRAY2BGR),
        cv2.cvtColor(thresholded, cv2.COLOR_GRAY2BGR),
    ]
    if float(np.mean(gray)) < 135:
        variants.append(cv2.cvtColor(cv2.bitwise_not(clahe), cv2.COLOR_GRAY2BGR))

    detection_sets = []
    for index, variant in enumerate(variants):
        try:
            current = detect_text(variant)
            for detection in current:
                detection["variant"] = index
            detection_sets.append(current)
        except OCRError as exc:
            logger.warning("OCR variant %s failed: %s", index, exc)

    merged = merge_ocr_detections(detection_sets)
    logger.info("OCR ensemble merged %s detections from %s variants", len(merged), len(detection_sets))
    return merged


def filter_by_confidence(
    detections: List[Dict[str, Any]],
    threshold: Optional[float] = None
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Split detections into high-confidence and low-confidence groups.
    
    Returns:
        (high_confidence, low_confidence) tuple
    """
    threshold = threshold or CONFIDENCE_THRESHOLD
    
    high = [d for d in detections if d["confidence"] >= threshold]
    low = [d for d in detections if d["confidence"] < threshold]
    
    logger.info(
        f"Confidence filter (threshold={threshold}): "
        f"{len(high)} high, {len(low)} low"
    )
    return high, low


def group_into_rows(
    detections: List[Dict[str, Any]],
    y_tolerance: float = 10.0
) -> List[List[Dict[str, Any]]]:
    """
    Group text elements into rows based on their Y coordinate.
    Elements within y_tolerance pixels of each other vertically
    are considered to be on the same row.
    
    Returns rows sorted from top to bottom, with elements
    within each row sorted left to right.
    """
    if not detections:
        return []
    
    # Sort by center_y
    sorted_detections = sorted(detections, key=lambda d: d["center_y"])
    
    rows = []
    current_row = [sorted_detections[0]]
    current_y = sorted_detections[0]["center_y"]
    
    for detection in sorted_detections[1:]:
        if abs(detection["center_y"] - current_y) <= y_tolerance:
            current_row.append(detection)
        else:
            # Sort current row left to right before adding
            current_row.sort(key=lambda d: d["center_x"])
            rows.append(current_row)
            current_row = [detection]
            current_y = detection["center_y"]
    
    # Don't forget the last row
    current_row.sort(key=lambda d: d["center_x"])
    rows.append(current_row)
    
    logger.debug(f"Grouped {len(detections)} detections into {len(rows)} rows")
    return rows


def assign_columns(
    rows: List[List[Dict[str, Any]]],
    column_boundaries: Optional[List[float]] = None,
    num_columns: Optional[int] = None,
    image_width: Optional[int] = None,
) -> List[List[Optional[str]]]:
    """
    Assign text elements to columns based on their X position.
    
    Args:
        rows: Grouped rows from group_into_rows()
        column_boundaries: Explicit X boundaries for column edges
            e.g., [0, 100, 200, 300, 400] defines 4 columns
        num_columns: If column_boundaries not provided, divide
            image_width into this many equal columns
        image_width: Width of the source image
    
    Returns:
        List of rows, each row being a list of column values (str or None)
    """
    if column_boundaries:
        n_cols = len(column_boundaries) - 1
    elif num_columns and image_width:
        col_width = image_width / num_columns
        column_boundaries = [col_width * i for i in range(num_columns + 1)]
        n_cols = num_columns
    else:
        # Fallback: return texts in left-to-right order per row
        return [[d["text"] for d in row] for row in rows]
    
    result = []
    for row in rows:
        col_values = [None] * n_cols
        for detection in row:
            cx = detection["center_x"]
            for i in range(n_cols):
                if column_boundaries[i] <= cx < column_boundaries[i + 1]:
                    # If column already has a value, append (handle multi-word)
                    if col_values[i] is None:
                        col_values[i] = detection["text"]
                    else:
                        col_values[i] += " " + detection["text"]
                    break
        result.append(col_values)
    
    return result


def save_ocr_results(
    detections: List[Dict[str, Any]],
    emiten: str,
    capture_type: str,
    extra_info: Optional[Dict] = None,
) -> Path:
    """
    Save raw OCR results to a JSON file for debugging and auditing.
    """
    ts = timestamp_str()
    filename = f"ocr_{capture_type}_{emiten}_{ts}.json"
    path = OCR_RESULTS_DIR / filename
    
    # Make bbox serializable (convert numpy if needed)
    serializable = []
    for d in detections:
        entry = {
            "text": d["text"],
            "confidence": float(d["confidence"]),
            "bbox": [[float(x) for x in p] for p in d["bbox"]],
            "center_x": float(d["center_x"]),
            "center_y": float(d["center_y"]),
            "left": float(d["left"]),
            "top": float(d["top"]),
            "width": float(d["width"]),
            "height": float(d["height"]),
        }
        serializable.append(entry)
    
    output = {
        "emiten": emiten,
        "capture_type": capture_type,
        "timestamp": ts,
        "num_detections": len(serializable),
        "detections": serializable,
    }
    if extra_info:
        output["extra"] = extra_info
    
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    
    logger.info(f"OCR results saved: {path}")
    return path


def isolate_table_detections(
    detections: List[Dict[str, Any]],
    capture_type: str = "orderbook",
    image_width: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], Optional[List[float]]]:
    """
    Intelligently isolate Orderbook or Broker Summary table tokens from a full-window
    or full-screen capture. Detects anchor keywords ('Bid', 'Offer', 'Buyer', 'Seller')
    and eliminates extraneous noise (browser tabs, navigation menus, desktop taskbars).
    
    Returns:
        (filtered_detections, calculated_column_boundaries)
    """
    if not detections:
        return detections, None
        
    # If image width is small (already a cropped ROI <= 800px) and detections are few, no isolation needed
    if image_width and image_width <= 800 and len(detections) <= 50:
        return detections, None

    type_lower = capture_type.lower()
    
    if "orderbook" in type_lower:
        # Search for Orderbook anchors
        anchors = [
            d for d in detections 
            if any(k in d["text"].upper() for k in ("BID", "OFFER", "ANTRIAN", "BELI", "JUAL"))
        ]
        if anchors:
            anchor_xs = [a["center_x"] for a in anchors]
            anchor_ys = [a["center_y"] for a in anchors]
            
            # Table horizontal span roughly 250px on each side of the central spine
            min_x = max(0, min(anchor_xs) - 200)
            max_x = max(anchor_xs) + 200
            min_y = max(0, min(anchor_ys) - 15)
            max_y = min_y + 800  # 10 rows + total
            
            filtered = [
                d for d in detections 
                if min_x <= d["center_x"] <= max_x and min_y <= d["center_y"] <= max_y
            ]
            
            if len(filtered) >= 8:
                actual_min_x = min(d["left"] for d in filtered)
                actual_max_x = max(d["right"] for d in filtered)
                span = actual_max_x - actual_min_x
                
                # Dynamic 4-column boundaries: Bid Lot, Bid Price, Offer Price, Offer Lot
                boundaries = [
                    actual_min_x - 5,
                    actual_min_x + span * 0.25,
                    actual_min_x + span * 0.50,
                    actual_min_x + span * 0.75,
                    actual_max_x + 5,
                ]
                logger.info(f"Anchor-isolated Orderbook region ({actual_min_x:.0f}..{actual_max_x:.0f}) with {len(filtered)} tokens")
                return filtered, boundaries

    elif "broker" in type_lower:
        anchors = [
            d for d in detections 
            if any(k in d["text"].upper() for k in ("BUYER", "SELLER", "BROKER", "AVG", "VAL"))
        ]
        if anchors:
            anchor_xs = [a["center_x"] for a in anchors]
            anchor_ys = [a["center_y"] for a in anchors]
            
            min_x = max(0, min(anchor_xs) - 220)
            max_x = max(anchor_xs) + 220
            min_y = max(0, min(anchor_ys) - 15)
            max_y = min_y + 800
            
            filtered = [
                d for d in detections 
                if min_x <= d["center_x"] <= max_x and min_y <= d["center_y"] <= max_y
            ]
            
            if len(filtered) >= 6:
                actual_min_x = min(d["left"] for d in filtered)
                actual_max_x = max(d["right"] for d in filtered)
                span = actual_max_x - actual_min_x
                
                boundaries = [
                    actual_min_x - 5,
                    actual_min_x + span * 0.25,
                    actual_min_x + span * 0.50,
                    actual_min_x + span * 0.75,
                    actual_max_x + 5,
                ]
                logger.info(f"Anchor-isolated Broker Summary region ({actual_min_x:.0f}..{actual_max_x:.0f}) with {len(filtered)} tokens")
                return filtered, boundaries

    return detections, None


def run_ocr_pipeline(
    image: np.ndarray,
    emiten: str = "UNKNOWN",
    capture_type: str = "unknown",
    confidence_threshold: Optional[float] = None,
    y_tolerance: float = 10.0,
    column_boundaries: Optional[List[float]] = None,
    save_results: bool = True,
) -> Dict[str, Any]:
    """
    Full OCR pipeline: detect → filter → group → assign columns.
    
    Returns:
        {
            'detections': all detections,
            'high_confidence': filtered detections,
            'low_confidence': below-threshold detections,
            'rows': grouped rows,
            'table': column-assigned table,
            'results_path': path to saved JSON (if save_results),
        }
    """
    # Step 1: Detect. Multiple lightweight variants are merged in the same
    # coordinate system to improve small coloured number recognition.
    detections = detect_text_ensemble(image)
    
    if not detections:
        logger.warning(f"No text detected for {emiten} ({capture_type})")
        return {
            "detections": [],
            "high_confidence": [],
            "low_confidence": [],
            "rows": [],
            "table": [],
            "results_path": None,
        }
    
    # Step 2: Filter by confidence
    high_conf, low_conf = filter_by_confidence(detections, confidence_threshold)
    
    # Step 2.5: Isolate table if capture was full-window or full-screen
    if not column_boundaries and image is not None:
        table_tokens, auto_bounds = isolate_table_detections(
            high_conf, capture_type=capture_type, image_width=image.shape[1]
        )
        if auto_bounds:
            high_conf = table_tokens
            column_boundaries = auto_bounds

    # Step 3: Group into rows
    rows = group_into_rows(high_conf, y_tolerance)
    
    # Step 4: Assign columns
    table = assign_columns(
        rows,
        column_boundaries=column_boundaries,
        image_width=image.shape[1] if image is not None else None,
    )
    
    # Save results
    results_path = None
    if save_results:
        results_path = save_ocr_results(
            detections, emiten, capture_type,
            extra_info={
                "confidence_threshold": confidence_threshold or CONFIDENCE_THRESHOLD,
                "y_tolerance": y_tolerance,
                "num_high_confidence": len(high_conf),
                "num_low_confidence": len(low_conf),
                "num_rows": len(rows),
            }
        )
    
    return {
        "detections": detections,
        "high_confidence": high_conf,
        "low_confidence": low_conf,
        "rows": rows,
        "table": table,
        "results_path": results_path,
    }
