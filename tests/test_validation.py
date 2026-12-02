"""
Tests for StockScope Validation Module.
Verifies whitespace stripping, numeric type conversion, duplicate handling,
and business validation rules for orderbook and broker summary datasets.
"""

import pandas as pd
import numpy as np
import pytest

from src.validation import (
    clean_whitespace,
    normalize_numeric_columns,
    remove_duplicate_snapshots,
    validate_orderbook,
    validate_broker_summary,
    get_validation_summary,
)


def test_clean_whitespace():
    """Test whitespace removal from string columns."""
    df = pd.DataFrame({
        "emiten": ["  BBCA ", "BBRI  "],
        "broker_code": [" YP ", " CC"],
        "num": [100, 200],
    })
    cleaned = clean_whitespace(df)
    assert cleaned["emiten"].tolist() == ["BBCA", "BBRI"]
    assert cleaned["broker_code"].tolist() == ["YP", "CC"]
    assert cleaned["num"].tolist() == [100, 200]


def test_normalize_numeric_columns():
    """Test conversion of columns to nullable int and float types."""
    df = pd.DataFrame({
        "price": ["9500", "9525", "invalid"],
        "val": ["1000.5", "2000.75", "err"],
    })
    normalized = normalize_numeric_columns(
        df,
        int_columns=["price"],
        float_columns=["val"],
    )
    assert pd.isna(normalized.loc[2, "price"])
    assert normalized.loc[0, "price"] == 9500
    assert normalized.loc[1, "val"] == 2000.75
    assert pd.isna(normalized.loc[2, "val"])


def test_remove_duplicate_snapshots():
    """Test removal of duplicated rows."""
    df = pd.DataFrame({
        "emiten": ["BBCA", "BBCA", "BBCA"],
        "level": [1, 1, 2],
        "bid_price": [9500, 9500, 9475],
    })
    deduped = remove_duplicate_snapshots(df, subset=["emiten", "level"])
    assert len(deduped) == 2
    assert deduped["level"].tolist() == [1, 2]


def test_validate_orderbook_rules():
    """Test business validation rules for orderbook records."""
    df = pd.DataFrame([
        # Row 1: Valid
        {"level": 1, "bid_price": 9500, "bid_lot": 1000, "offer_price": 9525, "offer_lot": 1500},
        # Row 2: Crossed price (bid > offer) -> needs_review
        {"level": 2, "bid_price": 9600, "bid_lot": 500, "offer_price": 9500, "offer_lot": 800},
        # Row 3: Negative price -> needs_review
        {"level": 3, "bid_price": -100, "bid_lot": 500, "offer_price": 9500, "offer_lot": 800},
        # Row 4: Unreasonably large lot (> 1 billion) -> needs_review
        {"level": 4, "bid_price": 9400, "bid_lot": 2_000_000_000, "offer_price": 9550, "offer_lot": 500},
    ])
    
    validated = validate_orderbook(df)
    statuses = validated["validation_status"].tolist()
    
    assert statuses[0] == "valid"
    assert statuses[1] == "needs_review"
    assert statuses[2] == "needs_review"
    assert statuses[3] == "needs_review"


def test_validate_broker_summary_rules():
    """Test business validation rules for broker summary records."""
    df = pd.DataFrame([
        # Row 1: Valid
        {"broker_code": "YP", "side": "buyer", "lot": 5000, "val": 4.5e9, "avg_price": 9000.0},
        # Row 2: Invalid broker code format -> needs_review
        {"broker_code": "TOOLONGCODE", "side": "buyer", "lot": 5000, "val": 4.5e9, "avg_price": 9000.0},
        # Row 3: Negative lot -> needs_review
        {"broker_code": "CC", "side": "buyer", "lot": -100, "val": 100.0, "avg_price": 1000.0},
        # Row 4: Invalid side (neither buyer nor seller) -> needs_review
        {"broker_code": "AK", "side": "unknown_side", "lot": 100, "val": 100.0, "avg_price": 1000.0},
    ])
    
    validated = validate_broker_summary(df)
    statuses = validated["validation_status"].tolist()
    
    assert statuses[0] == "valid"
    assert statuses[1] == "needs_review"
    assert statuses[2] == "needs_review"
    assert statuses[3] == "needs_review"


def test_get_validation_summary():
    """Test summary dictionary counts."""
    df = pd.DataFrame({
        "validation_status": ["valid", "valid", "needs_review", "invalid"]
    })
    summary = get_validation_summary(df)
    assert summary["total"] == 4
    assert summary["valid"] == 2
    assert summary["needs_review"] == 1
    assert summary["invalid"] == 1
