"""
StockScope Parser Module
Reconstructs structured orderbook and broker summary data
from raw OCR results using coordinate-based mapping.
"""

import re
import logging
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime

import pandas as pd

from src.config import setup_logging
from src.utils import safe_int, safe_float, clean_numeric_string, sanitize_emiten_code

logger = setup_logging("stockscope.parser")


class ParserError(Exception):
    """Raised when parsing structured data fails."""
    pass


# --- Orderbook Parser ---

# Default column layout for Stockbit orderbook
# These are approximate X-coordinate boundaries (after preprocessing/upscale)
# Users should calibrate these for their screen resolution
ORDERBOOK_COLUMNS = {
    "bid_lot": 0,
    "bid_price": 1,
    "offer_price": 2,
    "offer_lot": 3,
}


def parse_orderbook_row(
    row_values: List[Optional[str]],
    level: int,
    column_mapping: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """
    Parse a single orderbook row into structured data.
    
    Args:
        row_values: List of text values from OCR column assignment
        level: Queue level (1-based)
        column_mapping: Maps field name to column index
    
    Returns:
        Dict with bid_price, bid_lot, offer_price, offer_lot, level, validation_status
    """
    mapping = column_mapping or ORDERBOOK_COLUMNS
    
    def get_value(field: str) -> Optional[str]:
        idx = mapping.get(field)
        if idx is not None and idx < len(row_values):
            return row_values[idx]
        return None
    
    bid_price_raw = get_value("bid_price")
    bid_lot_raw = get_value("bid_lot")
    offer_price_raw = get_value("offer_price")
    offer_lot_raw = get_value("offer_lot")
    
    # Parse values — None means "not readable", not zero
    bid_price = safe_int(bid_price_raw) if bid_price_raw else None
    bid_lot = safe_int(bid_lot_raw) if bid_lot_raw else None
    offer_price = safe_int(offer_price_raw) if offer_price_raw else None
    offer_lot = safe_int(offer_lot_raw) if offer_lot_raw else None
    
    # Determine validation status
    validation_status = _validate_orderbook_row(
        bid_price, bid_lot, offer_price, offer_lot,
        bid_price_raw, bid_lot_raw, offer_price_raw, offer_lot_raw,
    )
    
    return {
        "level": level,
        "bid_price": bid_price,
        "bid_lot": bid_lot,
        "offer_price": offer_price,
        "offer_lot": offer_lot,
        "bid_price_raw": bid_price_raw,
        "bid_lot_raw": bid_lot_raw,
        "offer_price_raw": offer_price_raw,
        "offer_lot_raw": offer_lot_raw,
        "validation_status": validation_status,
    }


def _validate_orderbook_row(
    bid_price, bid_lot, offer_price, offer_lot,
    bid_price_raw, bid_lot_raw, offer_price_raw, offer_lot_raw,
) -> str:
    """
    Validate an orderbook row.
    Returns: 'valid', 'needs_review', or 'invalid'
    """
    # If raw text existed but parsing failed → needs_review
    has_parse_failure = False
    if bid_price_raw and bid_price is None:
        has_parse_failure = True
    if bid_lot_raw and bid_lot is None:
        has_parse_failure = True
    if offer_price_raw and offer_price is None:
        has_parse_failure = True
    if offer_lot_raw and offer_lot is None:
        has_parse_failure = True
    
    if has_parse_failure:
        return "needs_review"
    
    # Basic sanity: prices should be positive
    if bid_price is not None and bid_price <= 0:
        return "needs_review"
    if offer_price is not None and offer_price <= 0:
        return "needs_review"
    
    # Lots should be non-negative
    if bid_lot is not None and bid_lot < 0:
        return "needs_review"
    if offer_lot is not None and offer_lot < 0:
        return "needs_review"
    
    # If bid > offer and both exist, that's suspicious
    if bid_price is not None and offer_price is not None:
        if bid_price > offer_price:
            return "needs_review"
    
    # All fields empty is not necessarily invalid (might be fewer levels)
    if all(v is None for v in [bid_price, bid_lot, offer_price, offer_lot]):
        if any(r is not None for r in [bid_price_raw, bid_lot_raw, offer_price_raw, offer_lot_raw]):
            return "invalid"
        return "valid"  # Empty row is valid (no data at this level)
    
    return "valid"


def parse_orderbook(
    ocr_table: List[List[Optional[str]]],
    emiten: str,
    capture_timestamp: datetime,
    column_mapping: Optional[Dict[str, int]] = None,
    skip_header_rows: int = 0,
) -> pd.DataFrame:
    """
    Parse complete orderbook table from OCR results.
    
    Args:
        ocr_table: 2D table from OCR column assignment
        emiten: Stock code
        capture_timestamp: When the screenshot was taken
        column_mapping: Custom column index mapping
        skip_header_rows: Number of header rows to skip
    
    Returns:
        DataFrame with orderbook data
    """
    rows = []
    data_rows = ocr_table[skip_header_rows:]
    
    for i, row_values in enumerate(data_rows):
        try:
            parsed = parse_orderbook_row(row_values, level=i + 1, column_mapping=column_mapping)
            parsed["emiten"] = emiten
            parsed["capture_timestamp"] = capture_timestamp
            rows.append(parsed)
        except Exception as e:
            logger.warning(f"Failed to parse orderbook row {i+1}: {e}")
            rows.append({
                "emiten": emiten,
                "capture_timestamp": capture_timestamp,
                "level": i + 1,
                "bid_price": None,
                "bid_lot": None,
                "offer_price": None,
                "offer_lot": None,
                "bid_price_raw": str(row_values) if row_values else None,
                "validation_status": "invalid",
            })
    
    df = pd.DataFrame(rows)
    
    valid_count = len(df[df["validation_status"] == "valid"])
    review_count = len(df[df["validation_status"] == "needs_review"])
    invalid_count = len(df[df["validation_status"] == "invalid"])
    
    logger.info(
        f"Orderbook {emiten}: {len(df)} rows parsed — "
        f"{valid_count} valid, {review_count} needs_review, {invalid_count} invalid"
    )
    
    return df


# --- Broker Summary Parser ---

BROKER_SUMMARY_COLUMNS = {
    "broker_code": 0,
    "lot": 1,
    "val": 2,
    "avg_price": 3,
}


def parse_broker_row(
    row_values: List[Optional[str]],
    order: int,
    side: str,  # "buyer" or "seller"
    column_mapping: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """
    Parse a single broker summary row.
    
    Args:
        row_values: List of text values from OCR column assignment
        order: Row order (position in table)
        side: 'buyer' or 'seller'
        column_mapping: Maps field name to column index
    """
    mapping = column_mapping or BROKER_SUMMARY_COLUMNS
    
    def get_value(field: str) -> Optional[str]:
        idx = mapping.get(field)
        if idx is not None and idx < len(row_values):
            return row_values[idx]
        return None
    
    broker_code_raw = get_value("broker_code")
    lot_raw = get_value("lot")
    val_raw = get_value("val")
    avg_price_raw = get_value("avg_price")
    
    # Parse broker code — keep as uppercase string, max 4 letters for IDX broker codes
    broker_code = None
    if broker_code_raw:
        cleaned_bc = re.sub(r'[^A-Za-z]', '', broker_code_raw.strip()).upper()
        if cleaned_bc:
            broker_code = cleaned_bc[:4]
    
    # Parse numeric values
    lot = safe_int(lot_raw) if lot_raw else None
    val = safe_float(val_raw) if val_raw else None
    avg_price = safe_float(avg_price_raw) if avg_price_raw else None
    
    # Validation
    validation_status = _validate_broker_row(
        broker_code, lot, val, avg_price,
        broker_code_raw, lot_raw, val_raw, avg_price_raw,
    )
    
    return {
        "order": order,
        "side": side,
        "broker_code": broker_code,
        "lot": lot,
        "val": val,
        "avg_price": avg_price,
        "broker_code_raw": broker_code_raw,
        "lot_raw": lot_raw,
        "val_raw": val_raw,
        "avg_price_raw": avg_price_raw,
        "validation_status": validation_status,
    }


def _validate_broker_row(
    broker_code, lot, val, avg_price,
    broker_code_raw, lot_raw, val_raw, avg_price_raw,
) -> str:
    """Validate a broker summary row."""
    has_parse_failure = False
    
    if lot_raw and lot is None:
        has_parse_failure = True
    if val_raw and val is None:
        has_parse_failure = True
    if avg_price_raw and avg_price is None:
        has_parse_failure = True
    
    if has_parse_failure:
        return "needs_review"
    
    # Broker code should be non-empty if raw existed
    if broker_code_raw and not broker_code:
        return "needs_review"
    
    # Negative values are suspicious
    if lot is not None and lot < 0:
        return "needs_review"
    if val is not None and val < 0:
        return "needs_review"
    
    if all(v is None for v in [broker_code, lot, val, avg_price]):
        if any(r is not None for r in [broker_code_raw, lot_raw, val_raw, avg_price_raw]):
            return "invalid"
        return "valid"
    
    return "valid"


def parse_broker_summary(
    ocr_table: List[List[Optional[str]]],
    emiten: str,
    capture_timestamp: datetime,
    side: str = "buyer",
    column_mapping: Optional[Dict[str, int]] = None,
    skip_header_rows: int = 0,
) -> pd.DataFrame:
    """
    Parse broker summary table from OCR results.
    
    Args:
        ocr_table: 2D table from OCR column assignment
        emiten: Stock code
        capture_timestamp: When the screenshot was taken
        side: 'buyer' or 'seller'
        column_mapping: Custom column index mapping
        skip_header_rows: Number of header rows to skip
    """
    rows = []
    data_rows = ocr_table[skip_header_rows:]
    
    for i, row_values in enumerate(data_rows):
        try:
            parsed = parse_broker_row(
                row_values, order=i + 1, side=side,
                column_mapping=column_mapping
            )
            parsed["emiten"] = emiten
            parsed["capture_timestamp"] = capture_timestamp
            rows.append(parsed)
        except Exception as e:
            logger.warning(f"Failed to parse broker row {i+1}: {e}")
            rows.append({
                "emiten": emiten,
                "capture_timestamp": capture_timestamp,
                "order": i + 1,
                "side": side,
                "broker_code": None,
                "lot": None,
                "val": None,
                "avg_price": None,
                "validation_status": "invalid",
            })
    
    df = pd.DataFrame(rows)
    
    valid_count = len(df[df["validation_status"] == "valid"])
    review_count = len(df[df["validation_status"] == "needs_review"])
    
    logger.info(
        f"Broker summary {emiten} ({side}): {len(df)} rows — "
        f"{valid_count} valid, {review_count} needs_review"
    )
    
    return df
