from __future__ import annotations

import json
import sys
import time
import threading
from pathlib import Path

import webview

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "src" / "ui" / "index.html").as_uri()


def base_state(
    mode: str = "",
    running: bool = False,
    logged_in: bool = False,
    detected: bool = False,
    connected: bool = False,
    error: str = "",
) -> dict:
    can_detect = logged_in and not running
    can_start = logged_in and detected and connected and not running
    return {
        "version": "2.3.2",
        "running": running,
        "mode": mode,
        "overall": "running" if running else "idle",
        "headline": "测试",
        "detail": "测试详情",
        "login_required": False,
        "can_login": not running and not logged_in,
        "can_detect": can_detect,
        "can_start": can_start,
        "connectivity": {
            "logged_in": logged_in,
            "detected": detected,
            "connected": connected,
            "balance": 8553,
            "checked_at": "2026-12-26T02:30:00" if (detected or error) else "",
            "error": error,
        },
        "settings": {"theme": "light"},
        "stages": {
            "daily_activities": {"label": "每日活动", "status": "error", "current": 3, "total": 3, "text": "每日活动卡片未加载，请稍后重试"},
            "daily_tasks": {"label": "日常任务", "status": "error", "current": 4, "total": 4, "text": "日常任务卡片未加载，请稍后重试"},
            "app_checkin": {"label": "APP 签到", "status": "done", "current": 1, "total": 1, "text": "今日已签到"},
            "app_read": {"label": "APP 阅读", "status": "done", "current": 3, "total": 3, "text": "今日阅读已完成"},
            "search": {"label": "必应搜索", "status": "error", "current": 2, "total": 20, "text": "name 'window' is not defined"},
        },
    }


def main() -> int:
    window = webview.create_window("ui-state-test", html="<html><body>test</body></html>", width=900, height=700, hidden=True)
    result = {"code": 1}

    def run() -> None:
        try:
            time.sleep(1)
            window.load_url(INDEX)
            time.sleep(2.5)

            def render(state: dict) -> dict:
                script = f"render({json.dumps(state, ensure_ascii=False)}); JSON.stringify({{" \
                         f"start: document.getElementById('startText').textContent," \
                         f"startDisabled: document.getElementById('startBtn').disabled," \
                         f"stopHidden: document.getElementById('stopBtn').classList.contains('hidden')," \
                         f"detect: document.getElementById('detectBtn').textContent," \
                         f"detectDisabled: document.getElementById('detectBtn').disabled," \
                         f"login: document.getElementById('loginBtn').textContent," \
                         f"loginDisabled: document.getElementById('loginBtn').disabled," \
                         f"hint: document.getElementById('runHint').textContent," \
                         f"percent: document.getElementById('overallPercent').textContent," \
                         f"firstCount: document.querySelector('.stage-count').textContent," \
                         f"status: document.getElementById('accountStatus').textContent}})"
                return json.loads(window.evaluate_js(script))

            unlogged = render(base_state())
            assert unlogged["login"] == "登录账号" and unlogged["loginDisabled"] is False, unlogged
            assert unlogged["detectDisabled"] is True and unlogged["detect"] == "检测连通性", unlogged
            assert unlogged["startDisabled"] is True and unlogged["start"] == "一键签到", unlogged
            assert unlogged["hint"] == "请先登录账号", unlogged
            assert unlogged["status"] == "未登录", unlogged
            assert unlogged["percent"] == "40%" and unlogged["firstCount"] == "—", unlogged

            logging_in = render(base_state("login", True))
            assert logging_in["login"] == "登录中…" and logging_in["loginDisabled"] is True, logging_in
            assert logging_in["detectDisabled"] is True, logging_in
            assert logging_in["startDisabled"] is True and logging_in["start"] == "一键签到", logging_in
            assert logging_in["hint"] == "正在登录账号", logging_in

            pending = render(base_state(logged_in=True))
            assert pending["login"] == "已登录" and pending["loginDisabled"] is True, pending
            assert pending["detect"] == "检测连通性" and pending["detectDisabled"] is False, pending
            assert pending["startDisabled"] is True and pending["hint"] == "请先检测连通性", pending
            assert pending["status"] == "待检测", pending

            detecting = render(base_state("detect", True, logged_in=True))
            assert detecting["start"] == "一键签到" and detecting["startDisabled"] is True, detecting
            assert detecting["stopHidden"] is True, detecting
            assert detecting["detect"] == "检测中…" and detecting["detectDisabled"] is True, detecting
            assert detecting["login"] == "已登录" and detecting["loginDisabled"] is True, detecting
            assert detecting["hint"] == "正在检测账号" and detecting["status"] == "检测中", detecting

            ready = render(base_state(logged_in=True, detected=True, connected=True))
            assert ready["start"] == "一键签到" and ready["startDisabled"] is False, ready
            assert ready["detectDisabled"] is False and ready["loginDisabled"] is True, ready
            assert ready["hint"] == "任务在后台隐藏执行" and ready["status"] == "已连接", ready

            failed_detect = render(base_state(logged_in=True, error="账号状态接口连接失败"))
            assert failed_detect["status"] == "连接异常", failed_detect
            assert failed_detect["startDisabled"] is True and failed_detect["detectDisabled"] is False, failed_detect
            assert failed_detect["hint"] == "请先检测连通性", failed_detect

            task = render(base_state("tasks", True, logged_in=True, detected=True, connected=True))
            assert task["start"] == "签到进行中" and task["startDisabled"] is True, task
            assert task["stopHidden"] is False, task
            assert task["detectDisabled"] is True and task["loginDisabled"] is True, task

            result["code"] = 0
            print("UI_STATES_OK", {
                "unlogged_detect_disabled": unlogged["detectDisabled"],
                "unlogged_start_disabled": unlogged["startDisabled"],
                "pending_start_disabled": pending["startDisabled"],
                "ready_start_disabled": ready["startDisabled"],
                "detect_task_button": detecting["start"],
                "error_percent": unlogged["percent"],
            })
        except Exception as exc:
            print("UI_STATES_ERROR", repr(exc))
        finally:
            for item in list(webview.windows):
                try:
                    item.destroy()
                except Exception:
                    pass

    threading.Thread(target=run, daemon=True).start()
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(ROOT / "tests" / "_temp" / "ui-states"))
    return result["code"]


if __name__ == "__main__":
    raise SystemExit(main())