from __future__ import annotations

# 多账号工作进程实现暂时停用，完整保留供后续恢复；主程序入口已注释停用。
# 以下原实现整体置于停用注释块，不执行。
"""

import logging
import threading
import time
from typing import Any

import webview

from accounts import AccountManager
from runner import TaskRunner

log = logging.getLogger("bing_rewards")


def run_worker(account_id: str, action: str, icon_path: str) -> int:
    manager = AccountManager()
    storage = manager.storage_for(account_id)
    runner = TaskRunner(storage)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    master = webview.create_window(
        f"必应账号工作窗口-{account_id}",
        html="<!doctype html><html><body></body></html>",
        width=900,
        height=700,
        hidden=True,
        focus=False,
    )
    if master is None:
        return 1
    started = time.time()
    finished = threading.Event()

    def control_loop() -> None:
        while not finished.wait(0.5):
            command = storage._read_json(storage.control_path, {})
            if command.get("command") == "stop" and float(command.get("ts") or 0) >= started:
                runner.stop()

    def execute() -> None:
        threading.Thread(target=control_loop, daemon=True).start()
        try:
            if action == "detect":
                runner.detect()
            else:
                runner.start()
            runner.wait()
        except Exception:
            log.exception("账号工作进程异常：%s", account_id)
        finally:
            finished.set()
            runner.shutdown()
            for window in list(webview.windows):
                try:
                    window.destroy()
                except Exception:
                    pass

    webview.start(
        func=execute,
        gui="edgechromium",
        private_mode=False,
        storage_path=str(storage.browser_dir),
        icon=icon_path,
    )
    return 0
"""
