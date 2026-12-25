from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMP = ROOT / "tests" / "_temp" / "workers"
ACTIVE = 0
MAX_ACTIVE = 0
LOCK = threading.Lock()


def payload() -> dict:
    return {
        "isRewardsUser": True,
        "userInfo": {
            "errorCode": 0,
            "balance": 1234,
            "promotions": [
                {"name": "level_info", "attributes": {"points_per_pc_search": 3, "todays_points": 57}},
                {"name": "PC_Search", "attributes": {"type": "search", "progress": 57, "max": 60, "complete": False}},
            ],
        },
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        global ACTIVE, MAX_ACTIVE
        if self.path.startswith("/rewards/panelflyout/getuserinfo"):
            with LOCK:
                ACTIVE += 1
                MAX_ACTIVE = max(MAX_ACTIVE, ACTIVE)
            time.sleep(2)
            body = json.dumps(payload()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            with LOCK:
                ACTIVE -= 1
        else:
            body = b"<!doctype html><html><body>mock</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, *_args) -> None:
        pass


def main() -> int:
    shutil.rmtree(TEMP, ignore_errors=True)
    data = TEMP / "data"
    data.mkdir(parents=True)
    (data / "accounts.json").write_text(json.dumps({
        "accounts": [
            {"id": "default", "name": "主账号", "enabled": True, "legacy": True},
            {"id": "acct_second", "name": "第二账号", "enabled": True, "legacy": False},
        ],
        "selected": "default",
    }), encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_port}"
    env = os.environ.copy()
    env.update({
        "BING_REWARDS_DATA_DIR": str(data),
        "BING_REWARDS_STATUS_ORIGIN": origin,
        "BING_REWARDS_ALLOW_MULTIPLE": "1",
    })
    processes = []
    logs = []
    try:
        for account_id in ("default", "acct_second"):
            log = (TEMP / f"{account_id}.log").open("w", encoding="utf-8")
            logs.append(log)
            packaged = os.environ.get("BING_REWARDS_TEST_EXECUTABLE", "")
            command = [packaged, "--worker", account_id, "--action", "detect"] if packaged else [
                sys.executable, str(ROOT / "src" / "main.py"), "--worker", account_id, "--action", "detect"
            ]
            processes.append((account_id, subprocess.Popen(
                command,
                env=env, stdout=log, stderr=subprocess.STDOUT,
            )))
        for account_id, process in processes:
            code = process.wait(timeout=50)
            if code != 0:
                raise RuntimeError(f"{account_id} exited {code}")
        for account_id, _ in processes:
            status_path = data / ("account_status.json" if account_id == "default" else f"accounts/{account_id}/account_status.json")
            status = json.loads(status_path.read_text(encoding="utf-8"))
            assert status["connected"] is True, status
            assert status["balance"] == 1234, status
            assert status["search"]["remaining"] == 1, status
        print("PARALLEL_WORKERS_OK", {"max_active": MAX_ACTIVE, "accounts": 2, "search": "57/60"})
        assert MAX_ACTIVE >= 2, f"workers did not overlap: {MAX_ACTIVE}"
        return 0
    finally:
        for _, process in processes:
            if process.poll() is None:
                process.terminate()
        for log in logs:
            log.close()
        server.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
