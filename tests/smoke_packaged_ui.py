from __future__ import annotations
import ctypes
import time
from pathlib import Path
from PIL import ImageGrab
from pywinauto import Desktop

ROOT = Path(__file__).resolve().parents[1]
win = Desktop(backend="uia").window(title="必应每日奖励")
win.wait("visible", timeout=30)
time.sleep(5)
texts = [item.window_text() for item in win.descendants() if item.window_text()]
joined = "\n".join(texts)
for expected in ("我的账号", "检测连通性", "学习交流", "一键签到", "57/60"):
    assert expected in joined, expected
rect = win.rectangle()
out = ROOT / "tests" / "_temp" / "packaged-ui.png"
ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom), all_screens=True).save(out)
print("PACKAGED_UI_OK", out)
ctypes.windll.user32.SendMessageW(win.handle, 0x0010, 0, 0)
