"""
Tests for StockScope Parser Module.
Verifies number conversions, abbreviation parsing (K/M/B),
coordinate/table reconstruction, row parsing, and orderbook/broker data structures.
"""

from datetime import datetime
import pytest
import pandas as pd

from src.utils import (
    clean_numeric_string,
    parse_abbreviated_number,
    safe_int,
    safe_float,
    sanitize_emiten_code,
)
from src.parser import (
    parse_orderbook_row,
    parse_orderbook,
    parse_broker_row,
    parse_broker_summary,
    ORDERBOOK_COLUMNS,
    BROKER_SUMMARY_COLUMNS,
)


def test_clean_numeric_string():
    """Test space stripping and basic cleaning."""
    assert clean_numeric_string("  12,345  ") == "12,345"
    assert clean_numeric_string(" 9 5 0 0 ") == "9500"
    assert clean_numeric_string("") == ""
    assert clean_numeric_string(None) == ""


def test_parse_abbreviated_number():
    """Test parsing standard numbers and abbreviations with K, M, B multipliers."""
    # Plain integers and floats
    assert parse_abbreviated_number("9500") == 9500.0
    assert parse_abbreviated_number("9,500") == 9500.0
    assert parse_abbreviated_number("9.500") == 9.5
    
    # Indonesian dot thousands heuristic: 1.250.000 -> 1250000
    assert parse_abbreviated_number("1.250.000") == 1250000.0

    # Kilo (K)
    assert parse_abbreviated_number("10K") == 10000.0
    assert parse_abbreviated_number("1.5K") == 1500.0
    assert parse_abbreviated_number("2,5K") == 2500.0

    # Million (M)
    assert parse_abbreviated_number("2.5M") == 2500000.0
    assert parse_abbreviated_number("10M") == 10000000.0

    # Billion (B)
    assert parse_abbreviated_number("1B") == 1000000000.0
    assert parse_abbreviated_number("3.2B") == 3200000000.0

    # Invalid string should return None (never guess)
    assert parse_abbreviated_number("abc") is None
    assert parse_abbreviated_number("") is None
    assert parse_abbreviated_number("N/A") is None


def test_safe_conversions():
    """Test safe_int and safe_float."""
    assert safe_int("9500") == 9500
    assert safe_int("10.5K") == 10500
    assert safe_int("invalid") is None
    assert safe_int("") is None

    assert safe_float("123.45") == 123.45
    assert safe_float("1.2M") == 1200000.0
    assert safe_float("invalid") is None


def test_sanitize_emiten_code():
    """Test emiten code sanitation for 4-letter Indonesian stocks."""
    assert sanitize_emiten_code("bbca") == "BBCA"
    assert sanitize_emiten_code(" BBRI ") == "BBRI"
    assert sanitize_emiten_code("TLKM") == "TLKM"
    assert sanitize_emiten_code("B") is None
    assert sanitize_emiten_code("1234") is None
    assert sanitize_emiten_code("") is None


def test_parse_orderbook_row_valid():
    """Test parsing a single valid orderbook row."""
    # Columns: [bid_lot, bid_price, offer_price, offer_lot]
    row_values = ["15,200", "9500", "9525", "23,100"]
    parsed = parse_orderbook_row(row_values, level=1)
    
    assert parsed["level"] == 1
    assert parsed["bid_lot"] == 15200
    assert parsed["bid_price"] == 9500
    assert parsed["offer_price"] == 9525
    assert parsed["offer_lot"] == 23100
    assert parsed["validation_status"] == "valid"


def test_parse_orderbook_row_anomalies():
    """Test orderbook parsing flags anomalies appropriately."""
    # Case 1: Crossed prices (bid > offer) -> needs_review
    row_crossed = ["1000", "9600", "9500", "2000"]
    parsed_crossed = parse_orderbook_row(row_crossed, level=1)
    assert parsed_crossed["validation_status"] == "needs_review"

    # Case 2: Unparseable numeric text -> needs_review
    row_bad_num = ["ERR", "9500", "9525", "1000"]
    parsed_bad_num = parse_orderbook_row(row_bad_num, level=1)
    assert parsed_bad_num["bid_lot"] is None
    assert parsed_bad_num["validation_status"] == "needs_review"

    # Case 3: Empty queue level -> valid (no queue at this depth)
    row_empty = [None, None, None, None]
    parsed_empty = parse_orderbook_row(row_empty, level=10)
    assert parsed_empty["validation_status"] == "valid"


def test_parse_orderbook_table():
    """Test parsing a full multi-level orderbook table into a DataFrame."""
    mock_table = [
        ["10000", "9500", "9525", "8000"],
        ["15000", "9475", "9550", "12000"],
        ["5000", "9450", "9575", "14000"],
    ]
    ts = datetime(2026, 11, 18, 10, 0, 0)
    df = parse_orderbook(mock_table, emiten="BBCA", capture_timestamp=ts)
    
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 3
    assert list(df["level"]) == [1, 2, 3]
    assert list(df["emiten"]) == ["BBCA", "BBCA", "BBCA"]
    assert list(df["bid_price"]) == [9500, 9475, 9450]
    assert list(df["offer_price"]) == [9525, 9550, 9575]
    assert all(df["validation_status"] == "valid")


def test_parse_broker_row_valid():
    """Test parsing a single valid broker summary row."""
    # Columns: [broker_code, lot, val, avg_price]
    row_values = ["YP", "120,000", "114.5B", "9541"]
    parsed = parse_broker_row(row_values, order=1, side="buyer")
    
    assert parsed["order"] == 1
    assert parsed["side"] == "buyer"
    assert parsed["broker_code"] == "YP"
    assert parsed["lot"] == 120000
    assert parsed["val"] == 114500000000.0
    assert parsed["avg_price"] == 9541.0
    assert parsed["validation_status"] == "valid"


def test_parse_broker_summary_table():
    """Test parsing broker summary table into a DataFrame."""
    mock_table = [
        ["YP", "50000", "47.5B", "9500"],
        ["CC", "30000", "28.5B", "9510"],
    ]
    ts = datetime(2026, 11, 18, 10, 0, 0)
    df = parse_broker_summary(mock_table, emiten="BBRI", capture_timestamp=ts, side="buyer")
    
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 2
    assert list(df["broker_code"]) == ["YP", "CC"]
    assert list(df["side"]) == ["buyer", "buyer"]
    assert list(df["order"]) == [1, 2]
    assert all(df["validation_status"] == "valid")
