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

TEMP = ROOT / "tests" / "_temp" / "status-request"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path.startswith("/rewards/panelflyout/getuserinfo"):
            payload = {
                "isRewardsUser": True,
                "userInfo": {"errorCode": 0, "balance": 8553, "promotions": [
                    {"name": "level_info", "attributes": {"points_per_pc_search": 3, "todays_points": 57}},
                    {"name": "PC_Search", "attributes": {"type": "search", "progress": 57, "max": 60, "complete": False}},
                ]},
            }
            body = json.dumps(payload).encode("utf-8")
            ctype = "application/json"
        else:
            body = b"<!doctype html><html><body>mock</body></html>"
            ctype = "text/html"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        pass


def main() -> int:
    shutil.rmtree(TEMP, ignore_errors=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_port}"
    os.environ["BING_REWARDS_STATUS_ORIGIN"] = origin
    stop_event = threading.Event()
    browser = BrowserManager(stop_event)
    webview.create_window("status-test", html="<html><body>test</body></html>", hidden=True)
    result = {"code": 1}

    def run() -> None:
        try:
            browser.navigate(origin + "/", timeout=20)
            snap = browser._fetch_rewards_snapshot_once()
            assert snap["balance"] == 8553, snap
            assert snap["search"]["current"] == 19 and snap["search"]["remaining"] == 1, snap
            print("STATUS_SNAPSHOT_OK", snap["search"])
            result["code"] = 0
        except Exception as exc:
            print("STATUS_SNAPSHOT_ERROR", repr(exc))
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