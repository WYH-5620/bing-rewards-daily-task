from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pywinauto import Desktop

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from storage import Storage  # noqa: E402

EXE = ROOT / "release" / "微软必应奖励每日任务程序.exe"
TEMP = ROOT / "tests" / "_temp" / "smoke-background-render"
GWL_EXSTYLE = -20


def raf_page(kind: str) -> str:
    """Next.js 流式渲染的替身：卡片只在 requestAnimationFrame 回调里出现。"""
    if kind == "daily":
        container = "dailyset"
        cards = [
            ("a", "将推荐转化为奖励"),
            ("b", "袋鼠岛野趣"),
            ("c", "古代航海"),
        ]
        points = "+10"
    else:
        container = "moreactivities"
        cards = [
            ("e0", "完成此拼图"),
            ("e1", "周中拼图"),
            ("e2", "你是否知道答案"),
            ("e3", "探索世界"),
        ]
        points = "+5"
    injected = "".join(
        f'<div class="card"><a href="/visit?stage={kind}&id={tid}" target="_blank"><h3>{title}</h3>'
        f'<span class="status-complete">已完成 ✓ {points}</span></a></div>'
        for tid, title in cards
    )
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>mock</title></head><body>"
        f'<section id="{container}"><div class="react-aria-DisclosurePanel" id="panel">'
        '<div class="animate-pulse skeleton">加载中</div></div></section>'
        "<script>requestAnimationFrame(function(){requestAnimationFrame(function(){"
        f"document.getElementById('panel').innerHTML = {json.dumps(injected, ensure_ascii=False)};"
        "document.documentElement.setAttribute('data-raf-rendered','yes');"
        "});});</script></body></html>"
    )


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path.startswith("/dashboard"):
            body = raf_page("daily").encode("utf-8")
        elif self.path.startswith("/earn"):
            body = raf_page("earn").encode("utf-8")
        elif self.path.startswith("/rewards/panelflyout/getuserinfo"):
            payload = {
                "isRewardsUser": True,
                "userInfo": {
                    "errorCode": 0,
                    "balance": 8683,
                    "promotions": [
                        {"name": "level_info", "attributes": {"points_per_pc_search": 3, "todays_points": 60}},
                        {"name": "PC_Search", "attributes": {"type": "search", "progress": 60, "max": 60, "complete": True}},
                    ],
                },
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        else:
            body = b"<!doctype html><html><body>mock</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        pass


def find_login_windows() -> list[dict]:
    import win32gui

    found: list[dict] = []

    def visit(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd) == "微软账号登录":
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
            rect = win32gui.GetWindowRect(hwnd)
            found.append({
                "hwnd": hwnd,
                "rect": list(rect),
                "tool": bool(ex & 0x80),
                "app": bool(ex & 0x40000),
                "foreground": ctypes.windll.user32.GetForegroundWindow() == hwnd,
            })

    win32gui.EnumWindows(visit, None)
    return found


def main() -> int:
    shutil.rmtree(TEMP, ignore_errors=True)
    storage = Storage(TEMP / "data")
    storage.save_account_status({
        "logged_in": True,
        "detected": True,
        "connected": True,
        "balance": 8683,
        "today_points": 130,
        "search": {"progress": 60, "max": 60, "per_search": 3, "current": 20, "total": 20, "remaining": 0, "complete": True},
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "error": "",
    })
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    env = os.environ.copy()
    env.update({
        "BING_REWARDS_DATA_DIR": str(storage.root),
        "BING_REWARDS_STATUS_ORIGIN": base,
        "BING_REWARDS_LOGIN_URL": base + "/dashboard",
        "BING_REWARDS_DASHBOARD_URL": base + "/dashboard",
        "BING_REWARDS_EARN_URL": base + "/earn",
    })
    process = subprocess.Popen([str(EXE)], env=env)
    try:
        win = Desktop(backend="uia").window(title="必应每日奖励")
        win.wait("visible", timeout=35)
        time.sleep(4)
        win.set_focus()
        buttons = {item.window_text(): item for item in win.descendants(control_type="Button")}
        assert "一键签到" in buttons and buttons["一键签到"].is_enabled(), list(buttons)
        # WebView2 内容在无前台焦点/锁屏会话里收不到物理鼠标点击，走 UIA Invoke 触发按钮。
        buttons["一键签到"].invoke()

        samples: list[dict] = []
        deadline = time.monotonic() + 60
        state_file = storage.root / "state.json"
        state: dict = {}
        while time.monotonic() < deadline:
            time.sleep(0.25)
            for info in find_login_windows():
                if not samples or all(item["hwnd"] != info["hwnd"] for item in samples):
                    samples.append(info)
            try:
                state = json.loads(state_file.read_text(encoding="utf-8"))
            except Exception:
                state = {}
            stages = state.get("stages") or {}
            daily = (stages.get("daily_activities") or {}).get("status")
            earn = (stages.get("daily_tasks") or {}).get("status")
            if daily == "done" and earn == "done":
                break
            if daily in {"error"} or earn in {"error"}:
                break
        stages = state.get("stages") or {}
        texts = json.dumps(stages, ensure_ascii=False)
        assert stages.get("daily_activities", {}).get("status") == "done", texts
        assert stages.get("daily_tasks", {}).get("status") == "done", texts
        assert "卡片未加载" not in texts, texts
        assert stages["daily_activities"].get("text") == "今日已全部完成", stages["daily_activities"]
        assert stages["daily_tasks"].get("text") == "今日已全部完成", stages["daily_tasks"]
        assert samples, "后台浏览器窗口未出现"
        for info in samples:
            assert info["rect"][0] <= -20000 and info["rect"][1] <= -20000, info
            assert info["tool"] and not info["app"], info
            assert not info["foreground"], info
        print("PACKAGED_BACKGROUND_RENDER_OK", {
            "samples": samples,
            "daily": stages["daily_activities"],
            "earn": stages["daily_tasks"],
        })
        ctypes.windll.user32.SendMessageW(win.handle, 0x0010, 0, 0)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return 0
    finally:
        if process.poll() is None:
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, timeout=15)
            except Exception:
                pass
            try:
                process.wait(timeout=8)
            except Exception:
                pass
        server.shutdown()
        shutil.rmtree(TEMP, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())