from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pywinauto import Desktop

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from storage import Storage

EXE = ROOT / "release" / "微软必应奖励每日任务程序.exe"
TEMP = ROOT / "tests" / "_temp" / "smoke-login"
STATE = {"signed_in": False, "paths": [], "post_login_checks": 0}


def payload() -> dict:
    if not STATE["signed_in"]:
        return {"isRewardsUser": False, "userInfo": {"errorCode": 1}}
    STATE["post_login_checks"] += 1
    if STATE["post_login_checks"] <= 2:
        return {"isRewardsUser": False, "userInfo": {"errorCode": 1}}
    return {
        "isRewardsUser": True,
        "userInfo": {
            "errorCode": 0,
            "balance": 8553,
            "promotions": [
                {"name": "level_info", "attributes": {"points_per_pc_search": 3, "todays_points": 57}},
                {"name": "PC_Search", "attributes": {"type": "search", "progress": 57, "max": 60, "complete": False}},
            ],
        },
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        STATE["paths"].append(self.path)
        if self.path.startswith("/rewards/panelflyout/getuserinfo"):
            body = json.dumps(payload()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/start"):
            target = f"http://127.0.0.1:{self.server.server_port}/signed-in"
            body = (
                "<!doctype html><html><body>mock login<script>"
                f"setTimeout(function(){{location.replace('{target}');}}, 1800);"
                "</script></body></html>"
            ).encode("utf-8")
        elif self.path.startswith("/signed-in"):
            STATE["signed_in"] = True
            body = b'<!doctype html><html><body><section id="dailyset">signed in</section></body></html>'
        else:
            body = b"<!doctype html><html><body>home</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        pass


def main() -> int:
    shutil.rmtree(TEMP, ignore_errors=True)
    storage = Storage(TEMP / "data")
    # Avoid real network/token refresh during this isolated packaged smoke test.
    storage.save_auth({"access_token": "smoke-token", "refresh_token": "smoke-refresh", "issued_at": int(time.time())})
    server = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    env = os.environ.copy()
    env.update({
        "BING_REWARDS_DATA_DIR": str(storage.root),
        "BING_REWARDS_STATUS_ORIGIN": f"http://127.0.0.1:{port}",
        "BING_REWARDS_LOGIN_URL": f"http://localhost:{port}/start",
    })
    process = subprocess.Popen([str(EXE)], env=env)
    try:
        win = Desktop(backend="uia").window(title="必应每日奖励")
        win.wait("visible", timeout=35)
        time.sleep(4)
        win.set_focus()
        login_btn = [item for item in win.descendants(control_type="Button") if item.window_text() == "登录账号"]
        assert login_btn, "登录账号 button not found"
        login_btn[0].click_input()

        deadline = time.monotonic() + 25
        states = {}
        while time.monotonic() < deadline:
            time.sleep(1)
            buttons = {item.window_text(): item for item in win.descendants(control_type="Button")}
            if "已登录" in buttons:
                states = {
                    "已登录": bool(buttons["已登录"].is_enabled()),
                    "检测连通性": bool(buttons["检测连通性"].is_enabled()),
                    "一键签到": bool(buttons.get("一键签到").is_enabled()) if buttons.get("一键签到") else None,
                }
                break
        assert states, f"login was not recognized; server paths={STATE['paths']}"
        texts = "\n".join(item.window_text() for item in win.descendants() if item.window_text())
        assert "待检测" in texts, texts[-800:]
        assert STATE["signed_in"] is True
        assert sum(1 for p in STATE["paths"] if p.startswith("/start")) == 1, STATE["paths"]
        assert STATE["paths"][0].startswith("/start"), STATE["paths"]
        assert "/" not in STATE["paths"], STATE["paths"]
        assert STATE["post_login_checks"] >= 3, STATE["post_login_checks"]
        assert states["已登录"] is False and states["检测连通性"] is True and states["一键签到"] is False, states
        print("PACKAGED_LOGIN_OK", {
            "buttons": states,
            "paths": STATE["paths"][:6],
            "post_login_checks": STATE["post_login_checks"],
        })
        ctypes.windll.user32.SendMessageW(win.handle, 0x0010, 0, 0)
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            pass
        return 0
    finally:
        if process.poll() is None:
            process.wait(timeout=8)
        server.shutdown()
        shutil.rmtree(TEMP, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())