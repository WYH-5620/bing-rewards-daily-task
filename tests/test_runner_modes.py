from __future__ import annotations

import shutil
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from app_tasks import AppTaskService
from automation import LoginRequired
from rewards_status import RewardsStatusError
from runner import TaskRunner
from storage import Storage, new_state

TEMP = ROOT / "tests" / "_temp" / "runner-modes"


def snapshot(progress: int = 57) -> dict:
    return {
        "connected": True,
        "balance": 8553,
        "today_points": progress,
        "search": {
            "progress": progress,
            "max": 60,
            "per_search": 3,
            "current": progress // 3,
            "total": 20,
            "remaining": 1,
            "complete": False,
        },
    }


class FakeBrowser:
    def __init__(self) -> None:
        self.mode = "ok"
        self.calls: list[bool] = []

    def get_rewards_snapshot(self, interactive: bool = True) -> dict:
        self.calls.append(interactive)
        if self.mode == "nosession":
            raise RewardsStatusError("nosession", "微软账号尚未登录")
        return snapshot()

    def shutdown(self) -> None:
        pass


def main() -> int:
    shutil.rmtree(TEMP, ignore_errors=True)
    storage = Storage(TEMP)
    state = new_state()
    state["stages"]["search"].update({"current": 2, "total": 20, "status": "pending", "text": "原有进度"})
    storage.save_state(state)
    runner = TaskRunner(storage)
    fake = FakeBrowser()
    runner.browser = fake
    try:
        # Not logged in: neither detect nor start can run.
        assert runner.detect() is False
        assert runner.start() is False
        s = runner.get_state()
        assert s["can_login"] is True and s["can_detect"] is False and s["can_start"] is False, s
        assert fake.calls == [], fake.calls

        # Explicit login succeeds, but signing stays locked until a fresh detection.
        runner._run_login()
        assert fake.calls == [True], fake.calls
        s = runner.get_state()
        assert s["headline"] == "已登录", s["headline"]
        assert s["connectivity"]["logged_in"] is True
        assert s["connectivity"]["detected"] is False
        assert s["connectivity"]["connected"] is False
        assert s["can_detect"] is True and s["can_start"] is False, s
        assert runner.start() is False

        # Read-only detection unlocks signing and preserves task stage progress.
        assert runner.detect() is True
        runner.wait(5)
        assert fake.calls[-1] is False
        s = runner.get_state()
        assert s["connectivity"]["logged_in"] is True
        assert s["connectivity"]["detected"] is True
        assert s["connectivity"]["connected"] is True
        assert s["can_start"] is True, s
        assert s["stages"]["search"]["text"] == "原有进度", s["stages"]["search"]

        # Expired session during detection clears login and locks both buttons.
        fake.mode = "nosession"
        assert runner.detect() is True
        runner.wait(5)
        s = runner.get_state()
        assert s["headline"] == "尚未登录", s["headline"]
        assert s["connectivity"]["logged_in"] is False
        assert s["connectivity"]["detected"] is False
        assert "登录" in s["connectivity"]["error"]
        assert s["can_detect"] is False and s["can_start"] is False

        # A session loss during signing must abort without interactive login.
        storage2 = Storage(TEMP / "tasks")
        storage2.save_account_status({
            "logged_in": True, "detected": True, "connected": True,
            "balance": 100, "today_points": 0, "search": None,
            "checked_at": "2026-12-26T02:30:00", "error": "",
        })
        runner2 = TaskRunner(storage2)
        fake2 = FakeBrowser()

        class ExpiringRewards:
            def run(self, kind, progress):
                raise LoginRequired("登录状态已失效，请重新登录账号并检测连通性")

        runner2.browser = fake2
        runner2.rewards = ExpiringRewards()
        assert runner2.start() is True
        runner2.wait(5)
        s2 = runner2.get_state()
        assert s2["overall"] == "attention"
        assert s2["headline"] == "需要重新登录", s2["headline"]
        assert s2["connectivity"]["logged_in"] is False
        assert s2["connectivity"]["detected"] is False
        assert fake2.calls == [], fake2.calls  # no interactive login window during signing

        # Search must request the snapshot non-interactively; nosession aborts signing.
        storage3 = Storage(TEMP / "search")
        storage3.save_account_status({
            "logged_in": True, "detected": True, "connected": True,
            "balance": 100, "today_points": 0, "search": None,
            "checked_at": "2026-12-26T02:30:00", "error": "",
        })
        runner3 = TaskRunner(storage3)
        fake3 = FakeBrowser()
        fake3.mode = "nosession"
        runner3.browser = fake3
        try:
            runner3._run_search()
            raise AssertionError("search should stop when session is missing")
        except LoginRequired:
            pass
        assert fake3.calls == [False], fake3.calls

        # APP signing must not attempt interactive authorization either.
        class AuthBrowser:
            called = False

            def authorize_app(self, interactive: bool = False) -> str:
                self.called = True
                return "code"

        auth_browser = AuthBrowser()
        service = AppTaskService(Storage(TEMP / "app"), auth_browser, threading.Event())
        try:
            service.ensure_token()
            raise AssertionError("APP token acquisition should require explicit login")
        except LoginRequired:
            pass
        assert auth_browser.called is False

        print("RUNNER_MODES_OK")
        return 0
    finally:
        shutil.rmtree(TEMP, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())