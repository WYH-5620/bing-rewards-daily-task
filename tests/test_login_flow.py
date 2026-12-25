from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import webview

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from automation import BrowserManager

TEMP = ROOT / "tests" / "_temp" / "login-flow"
STATE = {"signed_in": False, "paths": [], "post_login_checks": 0}


def payload() -> dict:
    if not STATE["signed_in"]:
        return {"isRewardsUser": False, "userInfo": {"errorCode": 1}}
    STATE["post_login_checks"] += 1
    if STATE["post_login_checks"] <= 2:
        # Simulate cookies needing a few seconds to settle after login redirect.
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
    server = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    origin = f"http://127.0.0.1:{port}"
    login_origin = f"http://localhost:{port}"
    os.environ["BING_REWARDS_STATUS_ORIGIN"] = origin
    os.environ["BING_REWARDS_LOGIN_URL"] = login_origin + "/start"
    stop_event = threading.Event()
    browser = BrowserManager(stop_event)
    webview.create_window("login-flow-master", html="<html><body>test</body></html>", hidden=True)
    result = {"code": 1}

    def run() -> None:
        try:
            started = time.monotonic()
            snap = browser.get_rewards_snapshot(interactive=True)
            elapsed = time.monotonic() - started
            assert snap["balance"] == 8553 and snap["search"]["current"] == 19, snap
            assert STATE["signed_in"] is True
            assert sum(1 for path in STATE["paths"] if path.startswith("/start")) == 1, STATE["paths"]
            assert STATE["paths"][0].startswith("/start"), STATE["paths"]
            assert "/" not in STATE["paths"], STATE["paths"]  # never fell back to Bing homepage
            assert STATE["post_login_checks"] >= 3, STATE["post_login_checks"]
            assert elapsed >= 4.0, elapsed
            print("LOGIN_FLOW_OK", {
                "seconds": round(elapsed, 2),
                "first_path": STATE["paths"][0],
                "post_login_checks": STATE["post_login_checks"],
                "start_visits": sum(1 for p in STATE["paths"] if p.startswith("/start")),
            })
            result["code"] = 0
        except Exception as exc:
            print("LOGIN_FLOW_ERROR", repr(exc), STATE)
        finally:
            for item in list(webview.windows):
                try:
                    item.destroy()
                except Exception:
                    pass

    threading.Thread(target=run, daemon=True).start()
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(TEMP / "browser"))
    server.shutdown()
    shutil.rmtree(TEMP, ignore_errors=True)
    return result["code"]


if __name__ == "__main__":
    raise SystemExit(main())