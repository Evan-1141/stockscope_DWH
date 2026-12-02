"""
StockScope Utility Functions
Common helpers used across modules.
"""

import re
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional

from src.config import TIMEZONE


def now_local() -> datetime:
    """Return current time in the configured timezone."""
    return datetime.now(ZoneInfo(TIMEZONE))


def now_utc() -> datetime:
    """Return current time in UTC."""
    return datetime.now(ZoneInfo("UTC"))


def timestamp_str(dt: Optional[datetime] = None) -> str:
    """Generate a filename-safe timestamp string."""
    if dt is None:
        dt = now_local()
    return dt.strftime("%Y%m%d_%H%M%S")


def clean_numeric_string(text: str) -> str:
    """
    Clean OCR numeric text: remove spaces, normalize separators.
    Does NOT convert to number — that's the parser's job.
    """
    if not text:
        return ""
    # Remove leading/trailing whitespace
    text = text.strip()
    # Remove spaces within the number
    text = text.replace(" ", "")
    # Correct common OCR confusions only when the token already contains a
    # digit. This avoids turning an isolated letter into a false zero/one.
    if any(char.isdigit() for char in text):
        text = text.translate(str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "$": "5"}))
    return text


def parse_abbreviated_number(text: str) -> Optional[float]:
    """
    Parse numbers with K/M/B suffixes or standard formatting.
    Handles both English and Indonesian decimal/thousands conventions.
    Returns None if parsing fails (never guesses).
    
    Examples:
        "1.5K" -> 1500.0
        "2,5K" -> 2500.0
        "2.3M" -> 2300000.0
        "1B" -> 1000000000.0
        "1,234" -> 1234.0
        "1.250.000" -> 1250000.0
        "abc" -> None
    """
    text = clean_numeric_string(text)
    if not text:
        return None

    multipliers = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}

    # Check for suffix
    suffix = text[-1].upper()
    if suffix in multipliers:
        num_part = text[:-1]
        if not num_part:
            return None
        # Handle comma as decimal if followed by 1 or 2 digits (e.g. 2,5K)
        if "," in num_part and "." not in num_part:
            comma_idx = num_part.rfind(",")
            decimals = len(num_part) - 1 - comma_idx
            if decimals in (1, 2):
                num_part = num_part[:comma_idx] + "." + num_part[comma_idx + 1:]
            else:
                num_part = num_part.replace(",", "")
        else:
            num_part = num_part.replace(",", "")
        
        try:
            return float(num_part) * multipliers[suffix]
        except ValueError:
            return None

    # Regular number
    # If both dot and comma exist:
    if "," in text and "." in text:
        if text.rfind(".") > text.rfind(","):
            # 1,250.50 (English)
            text = text.replace(",", "")
        else:
            # 1.250,50 (Indonesian)
            text = text.replace(".", "").replace(",", ".")
    elif text.count(".") > 1:
        # Multiple dots -> thousands separators: 1.250.000
        text = text.replace(".", "")
    elif text.count(",") > 1:
        # Multiple commas -> thousands separators: 1,250,000
        text = text.replace(",", "")
    else:
        # Single separator: standard conversion
        # Check if single comma is thousands or decimal
        if "," in text:
            comma_idx = text.rfind(",")
            decimals = len(text) - 1 - comma_idx
            if decimals == 3:
                # Thousands separator e.g. 1,000
                text = text.replace(",", "")
            else:
                # Decimal separator e.g. 2,5
                text = text.replace(",", ".")

    try:
        return float(text)
    except ValueError:
        return None


def safe_int(value: str) -> Optional[int]:
    """Safely convert string to int, returning None on failure."""
    parsed = parse_abbreviated_number(value)
    if parsed is not None:
        return int(parsed)
    return None


def safe_float(value: str) -> Optional[float]:
    """Safely convert string to float, returning None on failure."""
    return parse_abbreviated_number(value)


def sanitize_emiten_code(code: str) -> Optional[str]:
    """
    Validate and sanitize stock code.
    Returns uppercase code or None if invalid.
    """
    if not code:
        return None
    code = code.strip().upper()
    # Indonesian stock codes: 4 uppercase letters
    if re.match(r'^[A-Z]{4}$', code):
        return code
    return None
