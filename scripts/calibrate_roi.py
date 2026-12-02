"""
StockScope Visual ROI Calibration CLI Tool
Allows interactive visual selection of Orderbook and Broker Summary regions
from your Stockbit screen, with live coordinate calculation and .env updating.
"""

import sys
import time
import re
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2
import numpy as np
import mss
import pyautogui
from src.ocr import detect_text, run_ocr_pipeline
from src.preprocess import preprocess_for_ocr


def countdown(seconds: int = 5, message: str = "Switch to Stockbit window"):
    print(f"\n[!] {message}")
    for i in range(seconds, 0, -1):
        print(f"    Capturing in {i}...", end="\r", flush=True)
        time.sleep(1)
    print("\n[+] Capturing screen now!\n")


def capture_fullscreen():
    with mss.mss() as sct:
        monitor = sct.monitors[1]  # Primary monitor
        screenshot = sct.grab(monitor)
        img = np.array(screenshot)
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)


def update_env_file(key: str, value: str):
    env_path = PROJECT_ROOT / ".env"
    if not env_path.exists():
        print(f"[-] .env file not found at {env_path}")
        return False
    
    content = env_path.read_text(encoding="utf-8")
    pattern = rf"^{key}\s*=.*$"
    replacement = f"{key}={value}"
    
    if re.search(pattern, content, flags=re.MULTILINE):
        new_content = re.sub(pattern, replacement, content, flags=re.MULTILINE)
    else:
        new_content = content.rstrip() + f"\n{key}={value}\n"
        
    env_path.write_text(new_content, encoding="utf-8")
    print(f"[✓] Successfully updated {key}={value} in .env")
    return True


def interactive_select_roi(target_name: str = "ORDERBOOK"):
    print("=" * 65)
    print(f" INTERACTIVE ROI CALIBRATION — {target_name.upper()}")
    print("=" * 65)
    print("1. Please make sure your Stockbit browser window is visible.")
    print("2. In 4 seconds, a screenshot of your screen will be taken.")
    print("3. An OpenCV window will pop up:")
    print("   - DRAG your mouse to draw a box around the Orderbook / Broker Summary table.")
    print("   - Press SPACE or ENTER to confirm the selection.")
    print("   - Press 'c' to cancel.")
    print("=" * 65)
    
    countdown(4, f"Switch to Stockbit showing the {target_name}")
    
    img = capture_fullscreen()
    h, w = img.shape[:2]
    
    window_name = f"StockScope - Select {target_name} (Press SPACE/ENTER to Confirm, C to Cancel)"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(window_name, min(1400, w), min(900, h))
    
    r = cv2.selectROI(window_name, img, showCrosshair=True, fromCenter=False)
    cv2.destroyAllWindows()
    
    x, y, width, height = int(r[0]), int(r[1]), int(r[2]), int(r[3])
    
    if width == 0 or height == 0:
        print("[-] Selection cancelled or zero width/height.")
        return None
        
    roi_str = f"{x},{y},{width},{height}"
    print(f"\n[✓] Selected ROI: {roi_str}")
    print(f"    Left:   {x}")
    print(f"    Top:    {y}")
    print(f"    Width:  {width}")
    print(f"    Height: {height}")
    
    # Crop and test OCR
    cropped = img[y:y+height, x:x+width]
    print("\n[*] Running test OCR on selected region...")
    try:
        processed = preprocess_for_ocr(cropped, emiten="TEST", capture_type="calibrate")
        dets = detect_text(processed)
        print(f"[+] Text elements detected: {len(dets)}")
        for d in dets[:8]:
            print(f"    - '{d['text']}' (confidence: {d['confidence']:.2f})")
    except Exception as e:
        print(f"[-] OCR preview test warning: {e}")
        
    env_key = f"{target_name.upper()}_ROI"
    save_it = input(f"\nDo you want to save this to .env as {env_key}? (y/n) [y]: ").strip().lower()
    if save_it in ("", "y", "yes"):
        update_env_file(env_key, roi_str)
        
    return x, y, width, height


def hover_coordinate_inspector():
    print("=" * 65)
    print(" LIVE MOUSE COORDINATE INSPECTOR")
    print("=" * 65)
    print("Move your mouse cursor to locate coordinates on your screen.")
    print("Press Ctrl+C to exit.\n")
    try:
        while True:
            x, y = pyautogui.position()
            pos_str = f"X: {x:4d} | Y: {y:4d} (Screen: {pyautogui.size()[0]}x{pyautogui.size()[1]})"
            print(pos_str, end="\r", flush=True)
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\n\n[✓] Inspector stopped.")


if __name__ == "__main__":
    print("""
==================================================
           StockScope ROI Calibration Tool
==================================================
1. Calibrate ORDERBOOK_ROI (Interactive Box Selection)
2. Calibrate BROKER_SUMMARY_ROI (Interactive Box Selection)
3. Live Mouse Coordinate Inspector
4. Exit
==================================================
""")
    choice = input("Select option (1-4): ").strip()
    if choice == "1":
        interactive_select_roi("ORDERBOOK")
    elif choice == "2":
        interactive_select_roi("BROKER_SUMMARY")
    elif choice == "3":
        hover_coordinate_inspector()
    else:
        print("Exiting.")
