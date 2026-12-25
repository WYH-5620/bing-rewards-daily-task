from __future__ import annotations

import logging
from typing import Any

from runner import TaskRunner

log = logging.getLogger("bing_rewards")


class AppApi:
    """单账号 API；多账号管理方法在下方注释保留。"""

    def __init__(self, runner: TaskRunner) -> None:
        self.runner = runner
        self.storage = runner.storage

    def get_state(self) -> dict[str, Any]:
        return self.runner.get_state()

    def start_tasks(self) -> dict[str, Any]:
        self.runner.start()
        return self.get_state()

    def stop_tasks(self) -> dict[str, Any]:
        self.runner.stop()
        return self.get_state()

    def detect_account(self) -> dict[str, Any]:
        self.runner.detect()
        return self.get_state()

    def login_account(self) -> dict[str, Any]:
        self.runner.login()
        return self.get_state()

    def save_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        current = self.storage.load_settings()
        if self.runner.get_state()["running"]:
            requested = self.storage.validate_settings(settings)
            non_theme_changed = any(value != current[key] for key, value in requested.items() if key != "theme")
            if non_theme_changed:
                return {"ok": False, "message": "任务运行中只能切换外观，请停止后再修改任务设置"}
        saved = self.storage.save_settings(settings)
        return {"ok": True, "settings": saved}

    def open_data_folder(self) -> bool:
        try:
            self.storage.open_folder()
            return True
        except OSError:
            log.exception("打开数据目录失败")
            return False

    def shutdown(self) -> None:
        self.runner.shutdown()


# 多账号管理 API 暂时停用，原实现保留供后续恢复：
# def select_account(self, account_id: str) -> dict[str, Any]:
#     self.manager.select(account_id)
#     return self.get_state()
#
# def add_account(self, name: str) -> dict[str, Any]:
#     try:
#         account_id = self.manager.add_account(name)
#         return {"ok": True, "account_id": account_id}
#     except (ValueError, OSError) as exc:
#         return {"ok": False, "message": str(exc)}
#
# def rename_account(self, account_id: str, name: str) -> dict[str, Any]:
#     try:
#         self.manager.rename_account(account_id, name)
#         return {"ok": True}
#     except (ValueError, KeyError, OSError) as exc:
#         return {"ok": False, "message": str(exc)}
#
# def set_account_enabled(self, account_id: str, enabled: bool) -> dict[str, Any]:
#     try:
#         self.manager.set_enabled(account_id, enabled)
#         return {"ok": True}
#     except (KeyError, OSError) as exc:
#         return {"ok": False, "message": str(exc)}
#
# def remove_account(self, account_id: str) -> dict[str, Any]:
#     try:
#         self.manager.remove_account(account_id)
#         return {"ok": True}
#     except (ValueError, KeyError, OSError) as exc:
#         return {"ok": False, "message": str(exc)}
