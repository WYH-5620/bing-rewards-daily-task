from __future__ import annotations

import ctypes
import os
import time
from pathlib import Path
from PIL import ImageGrab
import webview

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "src"))
from api import AppApi
from runner import TaskRunner
from storage import Storage
from main import configure_windows


def main() -> int:
    configure_windows()
    data = ROOT / "tests" / "_temp" / "single-ui"
    storage = Storage(data)
    runner = TaskRunner(storage)
    api = AppApi(runner)
    window = webview.create_window(
        "必应每日奖励",
        url=(ROOT / "src" / "ui" / "index.html").as_uri(),
        js_api=api,
        width=960,
        height=790,
        min_size=(720, 600),
    )
    output = ROOT / "tests" / "_temp" / "ui-community-live.png"

    def capture() -> None:
        time.sleep(4)
        window.evaluate_js("document.getElementById('communityBtn').click()")
        time.sleep(1.5)
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
        handle = ctypes.windll.user32.FindWindowW(None, "必应每日奖励")
        rect = RECT()
        if handle and ctypes.windll.user32.GetWindowRect(handle, ctypes.byref(rect)):
            ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom), all_screens=True).save(output)
            print("COMMUNITY_CAPTURE", output)
        window.destroy()

    webview.start(func=capture, gui="edgechromium", private_mode=False, storage_path=str(storage.browser_dir))
    return 0 if output.exists() else 1


if __name__ == "__main__":
    raise SystemExit(main())
