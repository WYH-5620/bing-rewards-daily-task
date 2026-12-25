from __future__ import annotations

import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import webview
from automation import BrowserManager
from main import configure_windows, destroy_all_windows


def main() -> int:
    configure_windows()
    data = ROOT / "tests" / "_temp" / "window-close"
    shutil.rmtree(data, ignore_errors=True)
    data.mkdir(parents=True)
    stop_event = threading.Event()
    browser = BrowserManager(stop_event)
    master = webview.create_window("必应每日奖励", html="<html><body>close-test</body></html>", width=800, height=600)
    result = {"code": 1}

    def run() -> None:
        try:
            browser._ensure_window()
            time.sleep(0.8)
            assert len(webview.windows) >= 2, webview.windows
            master.destroy()  # Simulate the main window being closed first.
            time.sleep(0.4)
            destroy_all_windows()  # The fix must also destroy the hidden login window.
            result["code"] = 0
        except Exception as exc:
            print("WINDOW_CLOSE_ERROR", repr(exc))
            destroy_all_windows()

    threading.Thread(target=run, daemon=True).start()
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(data / "browser"))
    shutil.rmtree(data, ignore_errors=True)
    if result["code"] == 0:
        print("WINDOW_CLOSE_OK: hidden browser does not outlive main window")
    return result["code"]


if __name__ == "__main__":
    raise SystemExit(main())
