from __future__ import annotations

import shutil
import sys
import threading
import time
import traceback
import webview
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from automation import BrowserManager, RewardsTasks
from storage import Storage

TEMP = ROOT / "tests" / "_temp" / "e2e"
COMPLETED = {"daily": {"c"}, "earn": {"e0"}}
VISITS: list[tuple[str, str]] = []

TITLES = {
    "daily": {"a": "即将到来的喜剧活动", "b": "墨西哥城缤纷假日", "c": "羊驼奇观"},
    "earn": {"e1": "Complete this puzzle", "e2": "周中拼图", "e3": "你是否知道答案", "e0": "已完成任务"},
}


def page(stage: str) -> str:
    cards = []
    for task_id, title in TITLES[stage].items():
        done = task_id in COMPLETED[stage]
        status = '<span class="status-complete">已完成 ✓ +10</span>' if done else '<span class="incomplete">+10</span>'
        cards.append(
            f'<div class="card"><a href="/visit?stage={stage}&id={task_id}" target="_blank">'
            f'<h3>{title}</h3><span>{status}</span></a></div>'
        )
    container = '<section id="dailyset">' if stage == "daily" else '<section id="moreactivities">'
    return "<!doctype html><html><body>" + container + "".join(cards) + "</section></body></html>"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/dashboard", "/earn"}:
            stage = "daily" if parsed.path == "/dashboard" else "earn"
            content = page(stage)
        elif parsed.path == "/visit":
            query = parse_qs(parsed.query)
            stage, task_id = query["stage"][0], query["id"][0]
            COMPLETED[stage].add(task_id)
            VISITS.append((stage, task_id))
            content = "<!doctype html><html><body><h1>任务页面</h1></body></html>"
        else:
            self.send_response(404)
            self.end_headers()
            return
        payload = content.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args) -> None:
        pass


def main() -> int:
    shutil.rmtree(TEMP, ignore_errors=True)
    TEMP.mkdir(parents=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    import automation

    automation.DASHBOARD_URL = base + "/dashboard"
    automation.EARN_URL = base + "/earn"
    storage = Storage(TEMP / "data")
    stop_event = threading.Event()
    browser = BrowserManager(stop_event)
    rewards = RewardsTasks(browser, stop_event, dwell_getter=lambda: 1)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    master = webview.create_window("离线测试", html="<html><body>test</body></html>", hidden=True)
    result = {"code": 1}

    def run() -> None:
        try:
            progress = {"daily": [], "earn": []}
            rewards.run("daily", lambda **kw: progress["daily"].append(kw))
            assert len(VISITS) == 2, VISITS
            assert COMPLETED["daily"] == {"a", "b", "c"}
            assert progress["daily"][-1]["status"] == "done", progress["daily"][-1]
            assert progress["daily"][-1]["total"] == 3
            rewards.run("earn", lambda **kw: progress["earn"].append(kw))
            assert COMPLETED["earn"] == {"e0", "e1", "e2", "e3"}
            assert len([item for item in VISITS if item[0] == "earn"]) == 3, VISITS
            assert progress["earn"][-1]["status"] == "done", progress["earn"][-1]
            assert progress["earn"][-1]["total"] == 4
            print("OFFLINE_E2E_OK", {"visits": VISITS, "daily": progress["daily"][-1], "earn": progress["earn"][-1]})
            result["code"] = 0
        except Exception:
            traceback.print_exc()
        finally:
            browser.shutdown()
            time.sleep(0.3)
            for window in list(webview.windows):
                try:
                    window.destroy()
                except Exception:
                    pass

    threading.Thread(target=run, daemon=True).start()
    try:
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(storage.browser_dir))
    finally:
        server.shutdown()
        shutil.rmtree(TEMP, ignore_errors=True)
    return result["code"]


if __name__ == "__main__":
    raise SystemExit(main())
