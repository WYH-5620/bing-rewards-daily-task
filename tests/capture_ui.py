from __future__ import annotations

import time
import ctypes
from pathlib import Path
from PIL import ImageGrab
from pywinauto import Desktop, keyboard

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "_temp"
OUT.mkdir(parents=True, exist_ok=True)
win = Desktop(backend="uia").window(title="必应每日奖励")
win.wait("visible", timeout=25)
time.sleep(4)
win.set_focus()
rect = win.rectangle()
scale = rect.width() / 960
print("WINDOW", rect.left, rect.top, rect.width(), rect.height(), "SCALE", scale)
print("BUTTONS", [(item.window_text(), item.element_info.control_type) for item in win.descendants(control_type="Button")[:30]])

def capture(name: str) -> None:
    rect = win.rectangle()
    image = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom), all_screens=True)
    image.save(OUT / name)
    print("CAPTURE", name, image.size)

capture("ui-initial.png")
win.child_window(title="切换深浅色", control_type="Button").click_input()
time.sleep(1)
capture("ui-toggled.png")
win.child_window(title="设置", control_type="Button").click_input()
time.sleep(1)
combos = win.descendants(control_type="ComboBox")
print("COMBOS", [(item.window_text(), item.element_info.automation_id) for item in combos])
if combos:
    combos[0].click_input()
    keyboard.send_keys("{HOME}{DOWN 2}{ENTER}")
    time.sleep(2)
    capture("ui-settings-dark-preview.png")
    combos[0].click_input()
    keyboard.send_keys("{HOME}{DOWN}{ENTER}")
    time.sleep(2)
    capture("ui-settings-light-preview.png")
else:
    capture("ui-settings.png")
win.child_window(title="保存设置", control_type="Button").click_input()
time.sleep(2)
win = Desktop(backend="uia").window(title="必应每日奖励")
win.wait("exists", timeout=10)
if not win.is_visible():
    win.restore()
time.sleep(0.5)
win.set_focus()
keyboard.send_keys("^END")
time.sleep(1)
community_controls = [item for item in win.descendants() if item.window_text() == "学习交流"]
print("COMMUNITY_CONTROLS", [(item.element_info.control_type, item.rectangle()) for item in community_controls])
community_controls[0].click_input()
time.sleep(1)
capture("ui-community.png")
keyboard.send_keys("{ESC}")
time.sleep(0.7)
if not win.is_visible():
    win.restore()
    time.sleep(0.5)
ctypes.windll.user32.MoveWindow(win.handle, 80, 60, round(720 * scale), round(650 * scale), True)
time.sleep(1)
capture("ui-compact.png")
ctypes.windll.user32.SendMessageW(win.handle, 0x0010, 0, 0)
