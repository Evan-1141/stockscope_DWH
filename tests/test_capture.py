"""Regression tests for Stockbit-only capture locking."""

import pytest

import src.capture as capture


def test_empty_region_never_falls_back_to_desktop():
    with pytest.raises(capture.WindowNotFoundError):
        capture.capture_region((0, 0, 0, 0))


def test_capture_fails_closed_when_stockbit_is_not_detected(monkeypatch):
    monkeypatch.setattr(capture, "find_stockbit_window", lambda: None)

    with pytest.raises(capture.WindowNotFoundError, match="Stockbit window"):
        capture.lock_and_capture_stockbit("BBCA", save_raw=False)


def test_window_lookup_prefers_foreground_matching_window(monkeypatch):
    background = capture.SafeWindow(101, "Stockbit - background", 0, 0, 1200, 800)
    foreground = capture.SafeWindow(102, "Stockbit - active", 0, 0, 1400, 900)
    monkeypatch.setattr(capture, "get_all_visible_windows", lambda: [background, foreground])
    monkeypatch.setattr(capture, "get_foreground_hwnd", lambda: 102)

    assert capture.find_stockbit_window() is foreground
