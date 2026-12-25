"""Capture real frontend screenshots for README with isolated mock data.

Only renders local HTML inside a temporary WebView2 profile under tests/_temp.
Never touches the default %LOCALAPPDATA% data directory or performs network tasks.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import time
from pathlib import Path

import win32gui
import win32process
import webview
from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))  # tools is a namespace package when imported

from api import AppApi  # noqa: E402
from runner import TaskRunner  # noqa: E402
from storage import Storage, new_state, new_stages  # noqa: E402

TEMP = ROOT / "tests" / "_temp" / "docs-shots"
OUT = ROOT / "docs" / "images"


def find_own_window() -> int | None:
    pid = os.getpid()
    found: list[int] = []

    def visit(handle, _):
        if win32gui.GetWindowText(handle) != "必应每日奖励":
            return
        _, window_pid = win32process.GetWindowThreadProcessId(handle)
        if window_pid == pid:
            found.append(handle)

    win32gui.EnumWindows(visit, None)
    return found[0] if found else None


def grab_window(name: str) -> Path:
    hwnd = None
    for _ in range(30):
        hwnd = find_own_window()
        if hwnd:
            break
        time.sleep(0.2)
    if not hwnd:
        raise RuntimeError("找不到截图窗口句柄")
    win32gui.ShowWindow(hwnd, 9)  # SW_RESTORE
    icon_path = str(ROOT / "src" / "ui" / "assets" / "app-icon.ico")
    hicon = ctypes.windll.user32.LoadImageW(None, icon_path, 1, 0, 0, 0x0010)
    if hicon:
        ctypes.windll.user32.SendMessageW(hwnd, 0x0080, 0, hicon)  # ICON_SMALL
        ctypes.windll.user32.SendMessageW(hwnd, 0x0080, 1, hicon)  # ICON_BIG
    win32gui.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    # Keep physical pixels (1920x1520 on 200% DPI) for crisp README rendering.
    out_path = OUT / name
    image.save(out_path, optimize=True)
    print("SAVED", out_path.name, image.size)
    return out_path


def search_info(progress: int = 57) -> dict:
    return {
        "progress": progress,
        "max": 60,
        "per_search": 3,
        "current": progress // 3,
        "total": 20,
        "remaining": max(0, 20 - progress // 3),
        "complete": progress >= 60,
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(TEMP, ignore_errors=True)
    storage = Storage(TEMP)
    storage.save_account_status(
        {
            "logged_in": True,
            "detected": True,
            "connected": True,
            "balance": 8553,
            "today_points": 57,
            "search": search_info(57),
            "checked_at": "2026-12-26T10:30:00",
            "error": "",
        }
    )
    # Authentic state after a finished round where 4 stages completed and search
    # still has 3 points (57/60) pending.
    round_state = new_state()
    round_state["overall"] = "attention"
    round_state["headline"] = "本轮已结束"
    round_state["detail"] = "部分项目需要留意，具体原因见对应任务"
    round_state["stages"]["daily_activities"].update(
        {"status": "done", "current": 3, "total": 3, "text": "今日已全部完成"}
    )
    round_state["stages"]["daily_tasks"].update(
        {"status": "done", "current": 4, "total": 4, "text": "今日已全部完成"}
    )
    round_state["stages"]["app_checkin"].update(
        {"status": "done", "current": 1, "total": 1, "text": "签到成功 · +5 积分"}
    )
    round_state["stages"]["app_read"].update(
        {"status": "done", "current": 10, "total": 10, "text": "今日阅读已完成"}
    )
    round_state["stages"]["search"].update(
        {"status": "warning", "current": 19, "total": 20, "text": "已达本轮补跑上限，微软仍差 3 积分"}
    )
    storage.save_state(round_state)

    runner = TaskRunner(storage)
    api = AppApi(runner)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    window = webview.create_window(
        "必应每日奖励",
        url=(ROOT / "src" / "ui" / "index.html").as_uri(),
        js_api=api,
        width=960,
        height=760,
        x=40,
        y=20,
        min_size=(720, 600),
        background_color="#F5F3FA",
    )
    runner_ref = runner

    def make_dark_round() -> dict:
        runner_ref._state = json.loads(json.dumps(round_state))
        settings = storage.load_settings()
        settings["theme"] = "dark"
        storage.save_settings(settings)
        state = runner_ref.get_state()
        state["stages"]["search"]["text"] = "服务端确认 19/20 次 · 57/60 积分"
        return state

    def make_light_ready() -> dict:
        runner_ref._state = new_state()
        runner_ref._state["overall"] = "connected"
        runner_ref._state["headline"] = "账号连接正常"
        runner_ref._state["detail"] = "积分余额 8,553 · 搜索 57/60 积分"
        runner_ref._state["stages"] = new_stages()
        settings = storage.load_settings()
        settings["theme"] = "light"
        storage.save_settings(settings)
        return runner_ref.get_state()

    def capture_all() -> None:
        try:
            time.sleep(3.0)
            dark = make_dark_round()
            window.evaluate_js(f"render({json.dumps(dark, ensure_ascii=False)})")
            time.sleep(1.2)
            grab_window("screenshot-main-dark.png")

            light = make_light_ready()
            window.evaluate_js(f"render({json.dumps(light, ensure_ascii=False)})")
            time.sleep(1.2)
            grab_window("screenshot-main-light.png")

            window.evaluate_js("document.getElementById('settingsBtn').click(); if(document.activeElement) document.activeElement.blur();")
            time.sleep(1.0)
            grab_window("screenshot-settings-light.png")
        except Exception as exc:
            print("CAPTURE_ERROR", repr(exc))
        finally:
            for item in list(webview.windows):
                try:
                    item.destroy()
                except Exception:
                    pass

    try:
        webview.start(func=capture_all, gui="edgechromium", private_mode=False, storage_path=str(TEMP / "browser"))
    finally:
        shutil.rmtree(TEMP, ignore_errors=True)
    required = ["screenshot-main-dark.png", "screenshot-main-light.png", "screenshot-settings-light.png"]
    return 0 if all((OUT / name).exists() for name in required) else 1


if __name__ == "__main__":
    raise SystemExit(main())