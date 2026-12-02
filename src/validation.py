"""
StockScope Validation Module
Data cleaning, normalization, and validation for parsed OCR data.
"""

import logging
import re
from typing import Optional

import pandas as pd
import numpy as np

from src.config import setup_logging

logger = setup_logging("stockscope.validation")


def clean_whitespace(df: pd.DataFrame) -> pd.DataFrame:
    """Strip whitespace from all string columns."""
    df = df.copy()
    for col in df.select_dtypes(include=["object", "string"]).columns:
        df[col] = df[col].apply(lambda x: x.strip() if isinstance(x, str) else x)
    return df


def normalize_numeric_columns(
    df: pd.DataFrame,
    int_columns: Optional[list] = None,
    float_columns: Optional[list] = None,
) -> pd.DataFrame:
    """
    Convert specified columns to numeric types.
    Non-convertible values become NaN (not silently corrected).
    """
    df = df.copy()
    
    if int_columns:
        for col in int_columns:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").round().astype("Int64")
    
    if float_columns:
        for col in float_columns:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype("Float64")
    
    return df


def remove_duplicate_snapshots(
    df: pd.DataFrame,
    subset: Optional[list] = None,
    keep: str = "first",
) -> pd.DataFrame:
    """
    Remove duplicate rows based on specified columns.
    Logs how many duplicates were removed.
    """
    before = len(df)
    df = df.drop_duplicates(subset=subset, keep=keep)
    removed = before - len(df)
    if removed > 0:
        logger.info(f"Removed {removed} duplicate rows (kept '{keep}')")
    return df


def validate_orderbook(df: pd.DataFrame) -> pd.DataFrame:
    """
    Validate and clean orderbook DataFrame.
    Updates validation_status column based on data quality checks.
    """
    df = df.copy()
    
    # Ensure validation_status column exists
    if "validation_status" not in df.columns:
        df["validation_status"] = "valid"
    
    # Clean whitespace
    df = clean_whitespace(df)
    
    # Normalize numeric columns
    df = normalize_numeric_columns(
        df,
        int_columns=["bid_price", "bid_lot", "offer_price", "offer_lot", "level"],
    )
    
    # Rule 1: If bid_price > offer_price on same row, flag as needs_review
    mask_price_cross = (
        df["bid_price"].notna() & 
        df["offer_price"].notna() & 
        (df["bid_price"] > df["offer_price"])
    )
    df.loc[mask_price_cross, "validation_status"] = "needs_review"
    
    # Rule 2: Negative values flag
    for col in ["bid_price", "bid_lot", "offer_price", "offer_lot"]:
        if col in df.columns:
            mask_neg = df[col].notna() & (df[col] < 0)
            df.loc[mask_neg, "validation_status"] = "needs_review"
    
    # Rule 3: Unreasonably large values (>1B for a single lot) → needs_review
    for col in ["bid_lot", "offer_lot"]:
        if col in df.columns:
            mask_large = df[col].notna() & (df[col] > 1_000_000_000)
            df.loc[mask_large, "validation_status"] = "needs_review"
    
    valid = (df["validation_status"] == "valid").sum()
    review = (df["validation_status"] == "needs_review").sum()
    invalid = (df["validation_status"] == "invalid").sum()
    
    logger.info(
        f"Orderbook validation: {valid} valid, {review} needs_review, {invalid} invalid"
    )
    
    return df


def validate_broker_summary(df: pd.DataFrame) -> pd.DataFrame:
    """
    Validate and clean broker summary DataFrame.
    """
    df = df.copy()
    
    if "validation_status" not in df.columns:
        df["validation_status"] = "valid"
    
    df = clean_whitespace(df)
    
    df = normalize_numeric_columns(
        df,
        int_columns=["lot"],
        float_columns=["val", "avg_price"],
    )
    
    # Rule 1: Negative lot or val → needs_review
    for col in ["lot", "val"]:
        if col in df.columns:
            mask_neg = df[col].notna() & (df[col] < 0)
            df.loc[mask_neg, "validation_status"] = "needs_review"
    
    # Rule 2: Broker code should be 2-4 uppercase letters
    if "broker_code" in df.columns:
        def check_broker_code(code):
            if pd.isna(code) or code is None:
                return True  # Missing is ok (might be empty row)
            return bool(re.match(r'^[A-Z]{2,4}$', str(code)))
        
        mask_bad_code = ~df["broker_code"].apply(check_broker_code)
        df.loc[mask_bad_code, "validation_status"] = "needs_review"
    
    # Rule 3: Side must be 'buyer' or 'seller'
    if "side" in df.columns:
        mask_bad_side = ~df["side"].isin(["buyer", "seller"])
        df.loc[mask_bad_side, "validation_status"] = "needs_review"
    
    valid = (df["validation_status"] == "valid").sum()
    review = (df["validation_status"] == "needs_review").sum()
    invalid = (df["validation_status"] == "invalid").sum()
    
    logger.info(
        f"Broker summary validation: {valid} valid, {review} needs_review, {invalid} invalid"
    )
    
    return df


def get_validation_summary(df: pd.DataFrame) -> dict:
    """Get a summary of validation statuses in a DataFrame."""
    if "validation_status" not in df.columns:
        return {"total": len(df), "valid": len(df), "needs_review": 0, "invalid": 0}
    
    counts = df["validation_status"].value_counts()
    return {
        "total": len(df),
        "valid": int(counts.get("valid", 0)),
        "needs_review": int(counts.get("needs_review", 0)),
        "invalid": int(counts.get("invalid", 0)),
    }
