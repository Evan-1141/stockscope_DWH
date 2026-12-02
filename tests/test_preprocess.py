"""
Tests for StockScope Image Preprocessing Module.
Verifies upscaling, grayscale conversion, contrast adjustment,
thresholding methods, color inversion, ROI cropping, and pipeline strategies.
"""

import pytest
import numpy as np
import cv2
from src.preprocess import (
    upscale,
    to_grayscale,
    adjust_contrast,
    apply_threshold,
    invert_image,
    crop_roi,
    get_strategy,
    preprocess_image,
    PreprocessingError,
)
from src.config import PREPROCESSING_STRATEGIES


@pytest.fixture
def sample_bgr_image():
    """Create a synthetic 100x200 BGR color test image with text-like contrast."""
    img = np.zeros((100, 200, 3), dtype=np.uint8)
    # Background light gray
    img[:] = (240, 240, 240)
    # Add dark shapes/lines simulating numbers
    cv2.rectangle(img, (20, 20), (80, 80), (10, 10, 10), -1)
    cv2.rectangle(img, (120, 20), (180, 80), (50, 150, 50), -1)
    return img


def test_upscale(sample_bgr_image):
    """Test image upscaling by factors."""
    h, w = sample_bgr_image.shape[:2]
    
    # Factor 1 should return original or same shape
    same = upscale(sample_bgr_image, factor=1)
    assert same.shape == sample_bgr_image.shape
    
    # Factor 2
    scaled2 = upscale(sample_bgr_image, factor=2)
    assert scaled2.shape[0] == h * 2
    assert scaled2.shape[1] == w * 2
    
    # Factor 3
    scaled3 = upscale(sample_bgr_image, factor=3)
    assert scaled3.shape[0] == h * 3
    assert scaled3.shape[1] == w * 3


def test_to_grayscale(sample_bgr_image):
    """Test conversion of BGR image to single-channel grayscale."""
    gray = to_grayscale(sample_bgr_image)
    assert len(gray.shape) == 2
    assert gray.shape == (100, 200)
    
    # Calling on already grayscale should return same
    gray2 = to_grayscale(gray)
    assert gray2.shape == (100, 200)


def test_adjust_contrast(sample_bgr_image):
    """Test contrast and brightness scaling."""
    adj = adjust_contrast(sample_bgr_image, alpha=1.5, beta=10)
    assert adj.shape == sample_bgr_image.shape
    assert adj.dtype == np.uint8


def test_apply_threshold_methods(sample_bgr_image):
    """Test various threshold methods: adaptive, otsu, global, none."""
    gray = to_grayscale(sample_bgr_image)
    
    # Adaptive threshold
    th_adapt = apply_threshold(gray, method="adaptive", block_size=11, c=2)
    assert th_adapt.shape == gray.shape
    assert set(np.unique(th_adapt)).issubset({0, 255})
    
    # Otsu threshold
    th_otsu = apply_threshold(gray, method="otsu")
    assert th_otsu.shape == gray.shape
    assert set(np.unique(th_otsu)).issubset({0, 255})
    
    # Global threshold
    th_global = apply_threshold(gray, method="global")
    assert th_global.shape == gray.shape
    assert set(np.unique(th_global)).issubset({0, 255})
    
    # None (pass-through)
    th_none = apply_threshold(gray, method="none")
    assert np.array_equal(th_none, gray)
    
    # Invalid method should raise PreprocessingError
    with pytest.raises(PreprocessingError):
        apply_threshold(gray, method="unknown_method")


def test_invert_image(sample_bgr_image):
    """Test color inversion."""
    inverted = invert_image(sample_bgr_image)
    assert inverted.shape == sample_bgr_image.shape
    # 240 inverted is 255 - 240 = 15
    assert inverted[0, 0, 0] == 15


def test_crop_roi(sample_bgr_image):
    """Test ROI cropping with valid and invalid bounds."""
    # Valid crop: left=10, top=20, width=50, height=40
    cropped = crop_roi(sample_bgr_image, (10, 20, 50, 40))
    assert cropped.shape == (40, 50, 3)
    
    # Out of bounds should raise PreprocessingError
    with pytest.raises(PreprocessingError):
        crop_roi(sample_bgr_image, (300, 300, 50, 50))


def test_get_strategy():
    """Test strategy configuration lookup and errors."""
    for name in PREPROCESSING_STRATEGIES:
        strat = get_strategy(name)
        assert isinstance(strat, dict)
        assert "upscale_factor" in strat
        
    with pytest.raises(PreprocessingError):
        get_strategy("non_existent_strategy_xyz")


def test_preprocess_image_pipeline(sample_bgr_image):
    """Test end-to-end preprocessing pipeline across different strategies."""
    # Test with default strategy
    res_default = preprocess_image(sample_bgr_image, strategy_name="default")
    assert res_default is not None
    assert len(res_default.shape) in (2, 3)
    
    # Test with dark_theme strategy (inverts and uses adaptive threshold)
    res_dark = preprocess_image(sample_bgr_image, strategy_name="dark_theme")
    assert res_dark is not None
    
    # Test with color_preserve strategy
    res_color = preprocess_image(sample_bgr_image, strategy_name="color_preserve")
    assert res_color is not None
    assert len(res_color.shape) == 3  # preserves channels
