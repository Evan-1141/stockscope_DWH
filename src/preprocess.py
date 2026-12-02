"""
StockScope Image Preprocessing Module
Applies configurable image transformations to optimize OCR accuracy.
"""

import logging
from pathlib import Path
from typing import Optional, Dict, Any

import cv2
import numpy as np

from src.config import (
    PREPROCESSING_STRATEGIES,
    ACTIVE_PREPROCESSING_STRATEGY,
    PROCESSED_DIR,
    setup_logging,
)
from src.utils import timestamp_str, now_local

logger = setup_logging("stockscope.preprocess")


class PreprocessingError(Exception):
    """Raised when image preprocessing fails."""
    pass


def get_strategy(name: Optional[str] = None) -> Dict[str, Any]:
    """Get a preprocessing strategy by name."""
    name = name or ACTIVE_PREPROCESSING_STRATEGY
    if name not in PREPROCESSING_STRATEGIES:
        raise PreprocessingError(
            f"Unknown preprocessing strategy '{name}'. "
            f"Available: {list(PREPROCESSING_STRATEGIES.keys())}"
        )
    return PREPROCESSING_STRATEGIES[name]


def upscale(image: np.ndarray, factor: int = 2) -> np.ndarray:
    """Upscale image by a given factor using cubic interpolation."""
    if factor <= 1:
        return image
    h, w = image.shape[:2]
    new_size = (w * factor, h * factor)
    result = cv2.resize(image, new_size, interpolation=cv2.INTER_CUBIC)
    logger.debug(f"Upscaled {w}x{h} -> {new_size[0]}x{new_size[1]} (factor={factor})")
    return result


def to_grayscale(image: np.ndarray) -> np.ndarray:
    """Convert image to grayscale if it isn't already."""
    if len(image.shape) == 2:
        return image
    if image.shape[2] == 4:
        image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def adjust_contrast(image: np.ndarray, alpha: float = 1.5, beta: float = 0) -> np.ndarray:
    """
    Adjust contrast and brightness.
    result = alpha * image + beta
    alpha > 1 increases contrast, beta adjusts brightness.
    """
    result = cv2.convertScaleAbs(image, alpha=alpha, beta=beta)
    logger.debug(f"Contrast adjusted: alpha={alpha}, beta={beta}")
    return result


def apply_threshold(
    image: np.ndarray,
    method: str = "adaptive",
    block_size: int = 11,
    c: int = 2,
) -> np.ndarray:
    """
    Apply thresholding to image.
    
    Methods:
        - 'adaptive': Adaptive Gaussian thresholding
        - 'otsu': Otsu's binarization
        - 'global': Simple global threshold
        - 'none': No thresholding
    """
    if method == "none":
        return image
    
    # Ensure grayscale
    if len(image.shape) == 3:
        image = to_grayscale(image)
    
    if method == "adaptive":
        result = cv2.adaptiveThreshold(
            image, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            block_size, c
        )
    elif method == "otsu":
        _, result = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    elif method == "global":
        _, result = cv2.threshold(image, 127, 255, cv2.THRESH_BINARY)
    else:
        raise PreprocessingError(f"Unknown threshold method: {method}")
    
    logger.debug(f"Threshold applied: method={method}")
    return result


def invert_image(image: np.ndarray) -> np.ndarray:
    """Invert image colors (useful for dark backgrounds)."""
    return cv2.bitwise_not(image)


def crop_roi(image: np.ndarray, roi: tuple) -> np.ndarray:
    """
    Crop image to Region of Interest.
    roi: (left, top, width, height) relative to the image.
    """
    left, top, width, height = roi
    h, w = image.shape[:2]
    
    # Clamp to image boundaries
    left = max(0, min(left, w))
    top = max(0, min(top, h))
    right = min(left + width, w)
    bottom = min(top + height, h)
    
    if right <= left or bottom <= top:
        raise PreprocessingError(
            f"Invalid ROI ({left},{top},{width},{height}) for image {w}x{h}"
        )
    
    return image[top:bottom, left:right]


def preprocess_image(
    image: np.ndarray,
    strategy_name: Optional[str] = None,
    save_path: Optional[Path] = None,
    save_debug: bool = False,
    debug_prefix: str = "debug",
) -> np.ndarray:
    """
    Apply a full preprocessing pipeline to an image.
    
    Args:
        image: Input image (BGR numpy array)
        strategy_name: Name of the strategy to use (from config)
        save_path: Optional path to save the final preprocessed image
        save_debug: If True, save intermediate steps for debugging
        debug_prefix: Prefix for debug image filenames
    
    Returns:
        Preprocessed image as numpy array
    """
    strategy = get_strategy(strategy_name)
    logger.info(f"Preprocessing with strategy '{strategy_name or ACTIVE_PREPROCESSING_STRATEGY}'")
    
    result = image.copy()
    ts = timestamp_str()
    
    # Step 1: Upscale
    factor = strategy.get("upscale_factor", 1)
    if factor > 1:
        result = upscale(result, factor)
        if save_debug:
            _save_debug(result, debug_prefix, "01_upscaled", ts)
    
    # Step 2: Grayscale (optional)
    if strategy.get("grayscale", True):
        result = to_grayscale(result)
        if save_debug:
            _save_debug(result, debug_prefix, "02_grayscale", ts)
    
    # Step 3: Contrast adjustment
    alpha = strategy.get("contrast_alpha", 1.0)
    beta = strategy.get("contrast_beta", 0)
    if alpha != 1.0 or beta != 0:
        result = adjust_contrast(result, alpha, beta)
        if save_debug:
            _save_debug(result, debug_prefix, "03_contrast", ts)
    
    # Step 4: Thresholding
    threshold_method = strategy.get("threshold_method", "none")
    if threshold_method != "none":
        block_size = strategy.get("adaptive_block_size", 11)
        c = strategy.get("adaptive_c", 2)
        result = apply_threshold(result, threshold_method, block_size, c)
        if save_debug:
            _save_debug(result, debug_prefix, "04_threshold", ts)
    
    # Step 5: Inversion (optional)
    if strategy.get("invert", False):
        result = invert_image(result)
        if save_debug:
            _save_debug(result, debug_prefix, "05_inverted", ts)
    
    # Save final result
    if save_path:
        save_path = Path(save_path)
        save_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(save_path), result)
        logger.info(f"Preprocessed image saved: {save_path}")
    
    return result


def _save_debug(image: np.ndarray, prefix: str, step: str, ts: str):
    """Save a debug intermediate image."""
    path = PROCESSED_DIR / f"{prefix}_{step}_{ts}.png"
    cv2.imwrite(str(path), image)
    logger.debug(f"Debug image saved: {path}")


def preprocess_for_ocr(
    image: np.ndarray,
    strategy_name: Optional[str] = None,
    emiten: str = "UNKNOWN",
    capture_type: str = "unknown",
    save_debug: bool = False,
) -> np.ndarray:
    """
    Convenience wrapper: preprocess image and save to processed directory.
    """
    ts = timestamp_str()
    save_path = PROCESSED_DIR / f"{capture_type}_{emiten}_{ts}_preprocessed.png"
    
    processed = preprocess_image(
        image,
        strategy_name=strategy_name,
        save_path=save_path,
        save_debug=save_debug,
        debug_prefix=f"{capture_type}_{emiten}",
    )
    
    # Ensure image is 3-channel BGR for downstream OCR inference (PaddleOCR expects (H, W, 3))
    if len(processed.shape) == 2:
        processed = cv2.cvtColor(processed, cv2.COLOR_GRAY2BGR)
    elif len(processed.shape) == 3 and processed.shape[2] == 4:
        processed = cv2.cvtColor(processed, cv2.COLOR_BGRA2BGR)
        
    return processed
