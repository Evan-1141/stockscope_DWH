"""
StockScope Configuration Module
Loads settings from .env and provides typed access to all configuration values.
"""

import os
import logging
from pathlib import Path
from typing import Tuple, Optional
from dotenv import load_dotenv

# Project root directory
PROJECT_ROOT = Path(__file__).parent.parent.resolve()

# Set Paddle / PaddleX cache directories inside workspace to avoid permission issues
PADDLE_CACHE_DIR = PROJECT_ROOT / ".paddle_cache"
PADDLE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(PADDLE_CACHE_DIR))
os.environ.setdefault("PADDLE_HOME", str(PADDLE_CACHE_DIR))
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

# Load .env from project root
load_dotenv(PROJECT_ROOT / ".env")

# --- Logging Configuration ---
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()


def setup_logging(name: str = "stockscope") -> logging.Logger:
    """Configure and return a logger with consistent formatting."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT))
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))
    return logger


# --- Database Configuration ---
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_NAME = os.getenv("DB_NAME", "stockscope")
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

DATABASE_URL = (
    f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    "?charset=utf8mb4"
)

# URL without database name (for creating the database)
DATABASE_URL_NO_DB = (
    f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}"
    "?charset=utf8mb4"
)


# --- Timezone (WITA / GMT+8) ---
# Asia/Makassar is the IANA identifier for WITA and keeps timestamps DST-safe.
TIMEZONE = os.getenv("TIMEZONE", "Asia/Makassar")
TIMEZONE_LABEL = "WITA (GMT+8)"
STOCKBIT_WINDOW_TITLE = os.getenv("STOCKBIT_WINDOW_TITLE", "Stockbit")


# --- Capture Configuration ---
CAPTURE_INTERVAL_SECONDS = int(os.getenv("CAPTURE_INTERVAL_SECONDS", "60"))
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.7"))


def _parse_roi(env_key: str, default: str = "100,200,800,600") -> Tuple[int, int, int, int]:
    """
    Parse ROI from env var as (left, top, width, height).
    Supports:
      - 'full' / 'fullscreen': captures the entire locked Stockbit client area
      - 'auto' / '0,0,0,0': automatically targets the active Stockbit browser window
      - 'left,top,width,height': custom pixel coordinates
    """
    raw = os.getenv(env_key, default).strip().lower()
    if raw in ("auto", "0,0,0,0", "window"):
        return (0, 0, 0, 0)
    if raw in ("full", "fullscreen"):
        # Keep this symbolic instead of baking monitor dimensions at import
        # time. lock_and_capture_stockbit resolves it to the current Stockbit
        # client area after focus/foreground validation.
        return (0, 0, 0, 0)
    parts = [int(x.strip()) for x in raw.split(",")]
    if len(parts) != 4:
        raise ValueError(f"{env_key} must have exactly 4 comma-separated integers (left,top,width,height) or 'full'/'auto'")
    return tuple(parts)  # type: ignore


ORDERBOOK_ROI = _parse_roi("ORDERBOOK_ROI", "100,200,800,600")
BROKER_SUMMARY_ROI = _parse_roi("BROKER_SUMMARY_ROI", "100,200,800,600")


# --- Directories ---
CAPTURES_DIR = PROJECT_ROOT / "captures"
RAW_DIR = CAPTURES_DIR / "raw"
PROCESSED_DIR = CAPTURES_DIR / "processed"
OCR_RESULTS_DIR = CAPTURES_DIR / "ocr_results"

# Ensure directories exist
for d in [RAW_DIR, PROCESSED_DIR, OCR_RESULTS_DIR]:
    d.mkdir(parents=True, exist_ok=True)


# --- PyAutoGUI Safety ---
PYAUTOGUI_PAUSE = float(os.getenv("PYAUTOGUI_PAUSE", "0.5"))
PYAUTOGUI_FAILSAFE = True  # Always keep failsafe on (move mouse to corner to abort)


# --- Emiten List ---
def get_emiten_list() -> list:
    """Get list of stock codes from env or return default."""
    raw = os.getenv("EMITEN_LIST", "BBCA,BBRI,BMRI")
    return [e.strip().upper() for e in raw.split(",") if e.strip()]


# --- Preprocessing Strategies ---
PREPROCESSING_STRATEGIES = {
    "stockbit_robust": {
        # Keep the original coloured market text for one OCR pass; the OCR
        # ensemble creates grayscale/threshold variants without losing it.
        "upscale_factor": 2,
        "grayscale": False,
        "contrast_alpha": 1.15,
        "contrast_beta": 0,
        "threshold_method": "none",
        "invert": False,
    },
    "default": {
        "upscale_factor": 2,
        "grayscale": True,
        "contrast_alpha": 1.5,
        "contrast_beta": 0,
        "threshold_method": "adaptive",
        "adaptive_block_size": 11,
        "adaptive_c": 2,
        "invert": False,
    },
    "dark_theme": {
        "upscale_factor": 2,
        "grayscale": True,
        "contrast_alpha": 1.8,
        "contrast_beta": 10,
        "threshold_method": "adaptive",
        "adaptive_block_size": 15,
        "adaptive_c": 3,
        "invert": True,
    },
    "high_contrast": {
        "upscale_factor": 3,
        "grayscale": True,
        "contrast_alpha": 2.0,
        "contrast_beta": 0,
        "threshold_method": "otsu",
        "invert": False,
    },
    "color_preserve": {
        "upscale_factor": 2,
        "grayscale": False,
        "contrast_alpha": 1.3,
        "contrast_beta": 5,
        "threshold_method": "none",
        "invert": False,
    },
}

ACTIVE_PREPROCESSING_STRATEGY = os.getenv("PREPROCESSING_STRATEGY", "stockbit_robust")
