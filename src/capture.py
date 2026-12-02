"""
StockScope Screen Capture Module
Handles GUI automation with PyAutoGUI and screen capture with MSS.
"""

import ctypes
from ctypes import wintypes
import time
import logging
import os
from pathlib import Path
from typing import Optional, Tuple, Dict, Any, List

import pyautogui
import pygetwindow as gw
import mss
import mss.tools
import numpy as np
from PIL import Image

from src.config import (
    PYAUTOGUI_PAUSE,
    PYAUTOGUI_FAILSAFE,
    RAW_DIR,
    ORDERBOOK_ROI,
    BROKER_SUMMARY_ROI,
    STOCKBIT_WINDOW_TITLE,
    setup_logging,
)
from src.utils import timestamp_str, now_local

logger = setup_logging("stockscope.capture")

# Configure PyAutoGUI safety
pyautogui.PAUSE = PYAUTOGUI_PAUSE
pyautogui.FAILSAFE = PYAUTOGUI_FAILSAFE


class CaptureError(Exception):
    """Raised when screen capture fails."""
    pass


class WindowNotFoundError(CaptureError):
    """Raised when the target browser window is not found."""
    pass


class SafeWindow:
    """Safe, crash-proof wrapper for Windows desktop window handles."""
    def __init__(self, hwnd: int, title: str, left: int, top: int, width: int, height: int):
        self._hWnd = hwnd
        self.title = title
        self.left = int(left)
        self.top = int(top)
        self.width = int(width)
        self.height = int(height)

    @property
    def isMinimized(self) -> bool:
        try:
            return ctypes.windll.user32.IsIconic(self._hWnd) != 0
        except Exception:
            return False

    @property
    def hwnd(self) -> int:
        """Return the native window handle used for exact foreground checks."""
        return self._hWnd

    @property
    def client_bounds(self) -> Tuple[int, int, int, int]:
        """Return the visible browser content area in screen coordinates.

        Using the client area avoids capturing another application and avoids
        browser chrome (tabs/address bar) from polluting OCR when a full
        Stockbit window capture is requested.
        """
        if not self._hWnd or os.name != "nt":
            return self.left, self.top, self.width, self.height

        try:
            user32 = ctypes.windll.user32
            rect = wintypes.RECT()
            point = wintypes.POINT(0, 0)
            if user32.GetClientRect(self._hWnd, ctypes.byref(rect)) and user32.ClientToScreen(
                self._hWnd, ctypes.byref(point)
            ):
                width = rect.right - rect.left
                height = rect.bottom - rect.top
                if width > 10 and height > 10:
                    return point.x, point.y, width, height
        except Exception as exc:
            logger.debug("Could not resolve Stockbit client bounds: %s", exc)

        return self.left, self.top, self.width, self.height

    def restore(self):
        try:
            ctypes.windll.user32.ShowWindow(self._hWnd, 9)  # SW_RESTORE
            time.sleep(0.2)
        except Exception:
            pass

    def activate(self):
        try:
            if self.isMinimized:
                self.restore()
            ctypes.windll.user32.SetForegroundWindow(self._hWnd)
            time.sleep(0.2)
        except Exception:
            pass

    def __repr__(self):
        return f"<SafeWindow(title='{self.title}', rect=({self.left},{self.top},{self.width}x{self.height}))>"


def get_all_visible_windows() -> List[SafeWindow]:
    """
    Safely enumerate all visible desktop windows without PyGetWindowException crashes.
    Works natively via Win32 user32 APIs.
    """
    windows = []
    if os.name != "nt":
        logger.warning("Stockbit window detection is only supported on Windows.")
        return windows

    try:
        user32 = ctypes.windll.user32
    except Exception as exc:
        logger.warning("Windows window API is unavailable: %s", exc)
        return windows

    def enum_cb(hwnd, lParam):
        try:
            if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            title = buff.value.strip()
            if not title:
                return True
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)) == 0:
                return True
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            # Ignore hidden/minimized Chrome helper surfaces. Windows uses
            # -32000 coordinates for some of these; they can share the tab
            # title but cannot produce a useful screenshot.
            if width < 300 or height < 200:
                return True
            if rect.left <= -10000 or rect.top <= -10000:
                return True
            windows.append(SafeWindow(hwnd, title, rect.left, rect.top, width, height))
        except Exception:
            pass
        return True

    try:
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    except Exception as e:
        logger.warning(f"Error enumerating windows via ctypes: {e}")
        
    return windows


def find_stockbit_window(title_contains: Optional[str] = None) -> Optional[SafeWindow]:
    """
    Find the browser window containing Stockbit across all active applications.
    Searches safely without pygetwindow crashes.
    Matches 'stockbit', configured title from .env, or keywords like 'orderbook'/'broker summary'.
    """
    target_keyword = (title_contains or STOCKBIT_WINDOW_TITLE or "stockbit").strip().lower()
    target_terms = {
        term.strip().lower()
        for term in (target_keyword, "stockbit", "stockbit.com", "chartbit", "orderbook", "broker summary")
        if term.strip()
    }
    
    try:
        windows = get_all_visible_windows()
        # Prefer the foreground window when more than one browser window has
        # a matching title. This makes the lock deterministic for multi-window
        # Chrome/Edge sessions.
        foreground_hwnd = get_foreground_hwnd()
        candidates = [win for win in windows if any(term in win.title.lower() for term in target_terms)]
        candidates.sort(
            key=lambda win: (
                win.hwnd == foreground_hwnd,
                target_keyword in win.title.lower(),
                "stockbit" in win.title.lower(),
            ),
            reverse=True,
        )
        if candidates:
            win = candidates[0]
            logger.info(
                "Targeted Stockbit window: '%s' at (%s, %s) size %sx%s",
                win.title, win.left, win.top, win.width, win.height,
            )
            return win
    except Exception as e:
        logger.warning(f"Error in safe window lookup: {e}")

    # Fallback check via pygetwindow (wrapped in try/except)
    try:
        fallback = gw.getWindowsWithTitle(target_keyword)
        if fallback:
            f = fallback[0]
            if f.width >= 300 and f.height >= 200 and f.left > -10000 and f.top > -10000:
                return SafeWindow(getattr(f, "_hWnd", 0), f.title, f.left, f.top, f.width, f.height)
    except Exception:
        pass

    logger.debug(f"No window found matching title keyword: '{target_keyword}'")
    return None


def get_foreground_hwnd() -> int:
    """Get the active native window handle without relying on pygetwindow."""
    if os.name != "nt":
        return 0
    try:
        return int(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return 0


def get_foreground_window_title() -> str:
    """Return the active top-level window title for UI diagnostics."""
    hwnd = get_foreground_hwnd()
    if hwnd and os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            length = user32.GetWindowTextLengthW(hwnd)
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            return buff.value.strip()
        except Exception:
            return ""
    return ""


def focus_window(window) -> bool:
    """
    Bring the targeted Stockbit window to foreground safely.
    Handles minimized state and brings window above all other apps.
    """
    try:
        hwnd = int(getattr(window, "hwnd", getattr(window, "_hWnd", 0)) or 0)
        if hasattr(window, "activate"):
            window.activate()
        if hwnd and os.name == "nt":
            user32 = ctypes.windll.user32
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.35)
            focused = get_foreground_hwnd() == hwnd
            if not focused:
                logger.warning("Stockbit window could not be brought to foreground.")
            return focused
        return False
    except Exception as e:
        logger.warning(f"Focus window failed: {e}")
        return False


def verify_window_focused(expected_title: str = "Stockbit", hwnd: Optional[int] = None) -> bool:
    """Check that the exact Stockbit window is currently active."""
    if hwnd and get_foreground_hwnd() == int(hwnd):
        return True
    try:
        active_title = get_foreground_window_title()
        if not active_title:
            active = gw.getActiveWindow()
            active_title = active.title if active else ""
        if active_title and expected_title.lower() in active_title.lower():
            return True
        logger.warning("Active window '%s' does not match '%s'", active_title or "None", expected_title)
        return False
    except Exception as e:
        logger.error(f"Error verifying active window: {e}")
        return False


def capture_full_screen(save_path: Optional[Path] = None) -> np.ndarray:
    """
    Capture the full screen using MSS.
    Returns the screenshot as a numpy array (BGR format for OpenCV).
    """
    with mss.mss() as sct:
        monitor = sct.monitors[1]  # Primary monitor
        screenshot = sct.grab(monitor)
        
        # Convert to numpy array (BGRA)
        img = np.array(screenshot)
        # Convert BGRA to BGR for OpenCV
        img = img[:, :, :3]
        
        if save_path:
            save_path = Path(save_path)
            save_path.parent.mkdir(parents=True, exist_ok=True)
            # Save using PIL for compatibility
            pil_img = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")
            pil_img.save(str(save_path))
            logger.info(f"Full screen saved: {save_path}")
        
        return img


def capture_region(roi: Tuple[int, int, int, int], save_path: Optional[Path] = None) -> np.ndarray:
    """
    Capture a specific screen region. Window locking is handled by
    lock_and_capture_stockbit; this function never falls back to the desktop.
    roi: (left, top, width, height)
    Returns the screenshot as a numpy array (BGR).
    """
    left, top, width, height = roi
    
    # Auto-targeting belongs to lock_and_capture_stockbit. Never silently
    # capture the primary display when the Stockbit target is unavailable.
    if width <= 0 or height <= 0:
        raise WindowNotFoundError("Capture ROI is empty and no locked Stockbit window was provided.")
    
    with mss.mss() as sct:
        monitor = {"left": int(left), "top": int(top), "width": int(width), "height": int(height)}
        screenshot = sct.grab(monitor)
        
        img = np.array(screenshot)
        img = img[:, :, :3]  # BGRA -> BGR
        
        if save_path:
            save_path = Path(save_path)
            save_path.parent.mkdir(parents=True, exist_ok=True)
            pil_img = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")
            pil_img.save(str(save_path))
            logger.info(f"Region captured ({left},{top},{width},{height}) saved: {save_path}")
        
        return img


def lock_and_capture_stockbit(
    emiten: str,
    capture_type: str = "orderbook",
    roi: Optional[Tuple[int, int, int, int]] = None,
    save_raw: bool = True,
    auto_focus: bool = True,
) -> Dict[str, Any]:
    """
    Exclusively locks capture onto the active Stockbit browser window.
    Guarantees no unrelated applications or secondary displays are captured.
    
    1. Detects Stockbit browser window across Chrome, Edge, Brave, etc.
    2. Brings Stockbit to foreground (restores if minimized).
    3. Captures the window or specified table ROI.
    """
    win = find_stockbit_window()
    capture_time = now_local()
    ts = timestamp_str(capture_time)
    raw_path = RAW_DIR / f"{capture_type}_{emiten}_{ts}.png" if save_raw else None
    if win is None:
        raise WindowNotFoundError(
            "Stockbit window tidak ditemukan. Buka Stockbit di Chrome/Edge, "
            "pastikan judul tab memuat 'Stockbit', lalu tekan Refresh target."
        )

    if win.isMinimized:
        win.restore()
    if auto_focus and not focus_window(win):
        raise CaptureError(
            f"Stockbit terdeteksi ('{win.title}') tetapi tidak bisa difokuskan. "
            "Klik jendela Stockbit sekali lalu ulangi capture."
        )
    if not verify_window_focused(hwnd=win.hwnd):
        raise CaptureError(
            "Capture dibatalkan karena jendela aktif bukan Stockbit. "
            "Tidak ada layar lain yang akan dicapture."
        )

    client_roi = win.client_bounds
    left, top, width, height = client_roi
    requested = roi
    # 'full' and monitor-sized ROIs mean full Stockbit content, regardless of
    # the monitor resolution. This fixes the old 1920x1080-only special case.
    full_window = (
        not requested
        or requested == (0, 0, 0, 0)
        or (requested[0] == 0 and requested[1] == 0 and requested[2] >= win.width and requested[3] >= win.height)
    )
    target_roi = client_roi if full_window else requested

    if not full_window:
        r_left, r_top, r_width, r_height = target_roi
        inside = (
            r_left >= left and r_top >= top
            and r_left + r_width <= left + width
            and r_top + r_height <= top + height
        )
        if not inside:
            raise CaptureError(
                f"ROI {target_roi} berada di luar area konten Stockbit {client_roi}. "
                "Gunakan ORDERBOOK_ROI=full untuk capture full-window atau kalibrasikan ROI layar."
            )

    logger.info("Locked capture exclusively to Stockbit client area: %s", target_roi)
    img = capture_region(target_roi, save_path=raw_path)
    return {
        "image": img,
        "timestamp": capture_time,
        "raw_path": raw_path,
        "roi": target_roi,
        "emiten": emiten,
        "type": capture_type,
        "window_title": win.title,
        "locked_to_stockbit": True,
    }


def capture_orderbook(
    emiten: str,
    roi: Optional[Tuple[int, int, int, int]] = None,
    save_raw: bool = True
) -> Dict[str, Any]:
    """
    Capture the orderbook region locked to Stockbit for a given emiten.
    """
    return lock_and_capture_stockbit(
        emiten=emiten,
        capture_type="orderbook",
        roi=roi or ORDERBOOK_ROI,
        save_raw=save_raw,
        auto_focus=True,
    )


def capture_broker_summary(
    emiten: str,
    roi: Optional[Tuple[int, int, int, int]] = None,
    save_raw: bool = True
) -> Dict[str, Any]:
    """
    Capture the broker summary region locked to Stockbit for a given emiten.
    """
    return lock_and_capture_stockbit(
        emiten=emiten,
        capture_type="broker_summary",
        roi=roi or BROKER_SUMMARY_ROI,
        save_raw=save_raw,
        auto_focus=True,
    )


def navigate_to_emiten(emiten: str, search_box_coords: Optional[Tuple[int, int]] = None):
    """
    Type emiten code into Stockbit search.
    
    Requires the Stockbit window to be focused and the search box
    to be accessible. User must configure search_box_coords or
    use the default approach (Ctrl+K or clicking search area).
    
    Does NOT handle login, CAPTCHA, or any authentication.
    """
    if not verify_window_focused("Stockbit"):
        raise WindowNotFoundError(
            "Stockbit window is not focused. Please open Stockbit in your browser "
            "and ensure it is the active window before running capture."
        )
    
    if search_box_coords:
        x, y = search_box_coords
        pyautogui.click(x, y)
        time.sleep(0.5)
    
    # Clear existing text and type emiten code
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.2)
    pyautogui.typewrite(emiten, interval=0.05)
    time.sleep(0.5)
    pyautogui.press("enter")
    
    logger.info(f"Navigated to emiten: {emiten}")
    # Wait for page to load
    time.sleep(2)


def wait_for_load(seconds: float = 2.0):
    """Wait for the UI to finish loading."""
    logger.debug(f"Waiting {seconds}s for UI load...")
    time.sleep(seconds)


def manual_capture_mode(capture_type: str = "orderbook") -> Dict[str, Any]:
    """
    Manual capture mode for testing.
    Takes a screenshot of the full screen after a countdown.
    """
    print(f"\n{'='*50}")
    print(f"MANUAL CAPTURE MODE - {capture_type.upper()}")
    print(f"{'='*50}")
    print("Select the Stockbit tab and keep it visible in the foreground.")
    print("Screenshot will be taken in 5 seconds...")
    print("Move mouse to top-left corner to ABORT (failsafe).\n")
    
    for i in range(5, 0, -1):
        print(f"  {i}...")
        time.sleep(1)
    
    result = lock_and_capture_stockbit(
        emiten="MANUAL",
        capture_type=capture_type,
        roi=None,
        save_raw=True,
        auto_focus=True,
    )
    img = result["image"]
    raw_path = result["raw_path"]
    
    print(f"\n✓ Screenshot saved: {raw_path}")
    print(f"  Resolution: {img.shape[1]}x{img.shape[0]}")
    
    return {
        "image": img,
        "timestamp": result["timestamp"],
        "raw_path": raw_path,
        "roi": result["roi"],
        "emiten": "MANUAL",
        "type": capture_type,
        "window_title": result["window_title"],
        "locked_to_stockbit": True,
    }
